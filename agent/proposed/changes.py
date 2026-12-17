"""Two-phase writes: preview a change on a copy of the store, show the customer an exact
summary, and make the change only after they confirm it.

The preview runs the store's own write methods (through `BaselineTools`, as the baseline's
calls do) on a throwaway copy of the current store. So the numbers on the card are the ones the
real write would produce, and the store's rules decide what's possible: nothing here restates
the policy. The card is written from those results by code, not by the model.

When the changes asked for can't all be made (each works alone, but one blocks another, e.g. a
return and an exchange on the same delivered order), the customer gets a **choice card**
instead: one option per largest set of the changes that can all run, each with its preview,
and picks one by number. The pick isn't a yes: the chosen option then goes on a confirmation
card, so every change runs only after the same clear yes.

When a change charges or refunds a payment method the customer hasn't named, and they have
another the store would accept for it, the card says which one it uses and lists the others
(`payment_notes`; policy: the customer provides the payment method).
"""

import re
from dataclasses import dataclass
from itertools import combinations

from agent.baseline.tools import WRITE_TOOLS, BaselineTools
from agent.store import InMemoryBackend, RetailStore, StoreError
from agent.store.schema import CreditCard, GiftCard, Order, PaymentMethod, User, UserAddress

# Every change to an order or a profile. The hand-off to a human isn't a change to confirm.
HELD_TOOLS = WRITE_TOOLS - {"transfer_to_human_agents"}
# Changes after which the order can't be changed in the same way again (policy: an item change
# on a pending order, and a return or exchange on a delivered one, happen once per order).
ONCE_PER_ORDER = {
    "modify_pending_order_items": "Items in a pending order can be changed only once, so make "
    "sure these are all the items you want to change.",
    "exchange_delivered_order_items": "A delivered order can have only one return or exchange, "
    "so make sure these are all the items you want to exchange.",
    "return_delivered_order_items": "A delivered order can have only one return or exchange, so "
    "make sure these are all the items you want to return.",
}

# An affirmative opening (after at most a few filler words). A stutter ("Y-yes", "U-um") counts
# as the word. Anything that isn't a clear yes is not a confirmation.
_STUTTER = r"(?:\w-)*"
YES = re.compile(
    rf"^\W*(?:{_STUTTER}(?:oh|um+|uh+|well|great|perfect|alright|ah|hmm+|okay so|thanks|"
    rf"thank you)\W+){{0,3}}"
    rf"{_STUTTER}(?:yes|yeah|yep|yup|sure|ok|okay|confirm(?:ed)?|correct|go ahead|proceed|"
    r"do it|please (?:do|proceed|go ahead)|absolutely|definitely|sounds good)\b",
    re.IGNORECASE,
)
# For a pick on the choice card: words that change or condition it count anywhere.
HEDGE = re.compile(
    r"\b(?:but|wait|instead|except|hold on|actually|rather|unless|if|as long as)\b",
    re.IGNORECASE,
)
# A negation counts in the sentence with the yes ("yes, don't...") or when it opens a later
# sentence ("Don't change the color."), not inside small talk ("I don't get out much").
NEGATION = re.compile(r"\b(?:not|don'?t|do not)\b", re.IGNORECASE)
OPENS_WITH_NEGATION = re.compile(r"^\W*(?:not|don'?t|do not)\b", re.IGNORECASE)
SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+|\n+")


def hedged(text: str) -> bool:
    if HEDGE.search(text):
        return True
    first, *rest = SENTENCE_BREAK.split(text.strip())
    return bool(NEGATION.search(first)) or any(OPENS_WITH_NEGATION.match(s) for s in rest)


# For the yes check (from the regression runs: "**yes**" in markdown, a stutter, or "but" in
# small talk kept a real yes from being read). The yes must still open the message: a yes later
# in a longer message was once read when it came with a condition the card didn't meet.
MARKDOWN = re.compile(r"[*_`#>~]+")
# These change the request: they count anywhere in the message.
CHANGE_WORDS = re.compile(r"\b(?:instead|rather|except|unless|as long as)\b", re.IGNORECASE)
# These are common in small talk too ("but I never did"), so, like a negation, they count in the
# yes sentence or when they open a later sentence ("But keep the color.").
SOFT_HEDGE = re.compile(r"\b(?:but|wait|if|actually|hold on)\b", re.IGNORECASE)
OPENS_WITH_SOFT_HEDGE = re.compile(r"^\W*(?:but|wait|if|actually|hold on)\b", re.IGNORECASE)


def is_clear_yes(text: str) -> bool:
    """The message opens with an affirmative (markdown aside). Nothing changes the request: no
    word like instead, rather, except or unless anywhere, and no but, wait, if, actually or
    negation in the yes sentence or opening a later sentence."""
    plain = MARKDOWN.sub("", text).strip()
    m = YES.match(plain)
    if not m or CHANGE_WORDS.search(plain):
        return False
    brk = SENTENCE_BREAK.search(plain, m.end())
    head, rest = (plain[: brk.start()], plain[brk.end() :]) if brk else (plain, "")
    if SOFT_HEDGE.search(head) or NEGATION.search(head):
        return False
    return not any(
        OPENS_WITH_SOFT_HEDGE.match(s) or OPENS_WITH_NEGATION.match(s)
        for s in SENTENCE_BREAK.split(rest)
    )


# A clear no: the reply opens by declining. Anything that is neither a clear yes nor a clear no
# (a question, small talk, a yes the check can't read) leaves the changes waiting.
NO = re.compile(
    r"^\W*(?:no|nope|nah|don'?t|do not|never ?mind|cancel (?:that|it)|not now)\b", re.IGNORECASE
)


def is_clear_no(text: str) -> bool:
    return bool(NO.match(text))


# A clear pick on the choice card: just the number ("2", "2 please"), or one "option N".
JUST_NUMBER = re.compile(r"^\W*(?:option\s*)?([1-9])\W*(?:please|thanks|thank you)?\W*$", re.I)
OPTION_N = re.compile(r"\boption\s*#?\s*([1-9])\b", re.IGNORECASE)


def chosen_option(text: str, count: int) -> int | None:
    """The 0-based option the customer clearly picked, or None."""
    if hedged(text):
        return None
    m = JUST_NUMBER.match(text)
    picks = [m.group(1)] if m else OPTION_N.findall(text)
    if len(set(picks)) == 1 and 1 <= int(picks[0]) <= count:
        return int(picks[0]) - 1
    return None


@dataclass
class Change:
    name: str
    arguments: dict


@dataclass
class Outcome:
    """One change as the preview ran it: the record before, the tool's result and the record
    after (an `Order`, or a `User` for a profile change)."""

    change: Change
    result: str
    error: bool
    before: Order | User | None
    after: Order | User | None
    store: RetailStore  # the copy, as it stood after this change (for names and methods)


def _record(store: RetailStore, change: Change) -> Order | User | None:
    try:
        if change.name == "modify_user_address":
            return store.get_user(str(change.arguments.get("user_id")))
        return store.get_order(str(change.arguments.get("order_id")))
    except StoreError:
        return None


def preview(store: RetailStore, changes: list[Change]) -> list[Outcome]:
    """Apply `changes` in order to a copy of `store`; the real store is untouched."""
    copy = RetailStore(InMemoryBackend(store._db))
    tools = BaselineTools(copy)
    outcomes = []
    for change in changes:
        before = _record(copy, change)
        result = tools.call(change.name, dict(change.arguments))
        error = tools.calls[-1].error
        after = None if error else _record(copy, change)
        outcomes.append(Outcome(change, result, error, before, after, copy))
    return outcomes


MAX_OPTION_CHANGES = 5  # 2^5 previews at most


def options_for(store: RetailStore, changes: list[Change]) -> list[list[Outcome]]:
    """Each largest set of `changes` (in the order asked) that can all run, previewed. A set
    contained in one already found isn't an option of its own."""
    changes = changes[:MAX_OPTION_CHANGES]
    found: list[set[int]] = []
    out = []
    for size in range(len(changes), 0, -1):
        for combo in combinations(range(len(changes)), size):
            if any(set(combo) <= f for f in found):
                continue
            outcomes = preview(store, [changes[i] for i in combo])
            if not any(o.error for o in outcomes):
                found.append(set(combo))
                out.append(outcomes)
    return out


# --- the card ---------------------------------------------------------------------------------


def money(x: float) -> str:
    return f"${abs(x):,.2f}"


def method(store: RetailStore, user_id: str, pm_id: str) -> str:
    """A payment method as the customer knows it (never its internal id)."""
    try:
        pm = store.get_user(user_id).payment_methods[pm_id]
    except (StoreError, KeyError):
        return "the payment method you chose"
    if pm.source == "credit_card":
        return f"{pm.brand.title()} credit card ending in {pm.last_four}"
    if pm.source == "gift_card":
        return f"gift card (balance {money(pm.balance)})"
    return "PayPal"


def address(a: UserAddress) -> str:
    line2 = f", {a.address2}" if a.address2 else ""
    return f"{a.address1}{line2}, {a.city}, {a.state} {a.zip}, {a.country}"


def options(o: dict[str, str]) -> str:
    return ", ".join(f"{k} {v}" for k, v in o.items())


def option_change(old: dict[str, str], new: dict[str, str]) -> str:
    diff = [f"{k} {old.get(k, '?')} → {v}" for k, v in new.items() if old.get(k) != v]
    return "; ".join(diff) or options(new)


def _lines(o: Outcome) -> list[str]:
    a, before, after, store = o.change.arguments, o.before, o.after, o.store
    name = o.change.name
    if name == "modify_user_address":
        assert isinstance(before, User) and isinstance(after, User)
        return [
            f"Change your default address from {address(before.address)} to "
            f"{address(after.address)}."
        ]
    assert isinstance(before, Order) and isinstance(after, Order)
    oid, uid = after.order_id, after.user_id
    if name == "cancel_pending_order":
        items = ", ".join(f"{i.name} ({money(i.price)})" for i in before.items)
        refunds = after.payment_history[len(before.payment_history) :]
        out = [
            f"Cancel the whole order {oid}, all {len(before.items)} items: {items}.",
            f"Reason: {a.get('reason')}.",
        ]
        for r in refunds:
            label = method(store, uid, r.payment_method_id)
            when = "right away" if label.startswith("gift card") else "in 5-7 business days"
            out.append(f"Refund: {money(r.amount)} back to your {label}, {when}.")
        return out
    if name == "modify_pending_order_items":
        out = [f"Change items in order {oid} (pending):"]
        for old, new in zip(before.items, after.items, strict=True):
            if old.item_id != new.item_id:
                out.append(
                    f"- {old.name}: {option_change(old.options, new.options)}; "
                    f"{money(old.price)} → {money(new.price)}"
                    + (" (more than now)" if new.price > old.price else "")
                )
        old_total = sum(i.price for i in before.items)
        new_total = sum(i.price for i in after.items)
        pay = after.payment_history[-1]
        label = method(store, uid, pay.payment_method_id)
        out.append(f"New order total: {money(new_total)} (was {money(old_total)}).")
        if pay.transaction_type == "refund":
            out.append(f"The {money(pay.amount)} difference is refunded to your {label}.")
        else:
            out.append(f"The {money(pay.amount)} difference is charged to your {label}.")
        return out
    if name == "exchange_delivered_order_items":
        out = [f"Exchange items in order {oid} (delivered):"]
        for old_id, new_id in zip(a.get("item_ids", []), a.get("new_item_ids", []), strict=False):
            old = next((i for i in before.items if i.item_id == old_id), None)
            try:
                _, new = store.get_item(new_id)
            except StoreError:
                continue
            if old:
                out.append(
                    f"- {old.name}: {option_change(old.options, new.options)}; "
                    f"{money(old.price)} → {money(new.price)}"
                )
        diff = after.exchange_price_difference or 0.0
        label = method(store, uid, after.exchange_payment_method_id or "")
        if diff < 0:
            out.append(f"You get the {money(diff)} difference back, refunded to your {label}.")
        elif diff > 0:
            out.append(f"You pay the {money(diff)} difference, charged to your {label}.")
        out.append("You'll get an email with how to send back the old items.")
        return out
    if name == "return_delivered_order_items":
        returned = []
        for item_id in a.get("item_ids", []):
            item = next((i for i in before.items if i.item_id == item_id), None)
            if item:
                returned.append(item)
        label = method(store, uid, after.return_payment_method_id or "")
        listed = ", ".join(f"{i.name} ({money(i.price)})" for i in returned)
        return [
            f"Return from order {oid} (delivered): {listed}.",
            f"Refund: {money(sum(i.price for i in returned))} back to your {label}.",
            "You'll get an email with how and where to return the items.",
        ]
    if name == "modify_pending_order_address":
        return [
            f"Change the shipping address of order {oid} from {address(before.address)} to "
            f"{address(after.address)}."
        ]
    if name == "modify_pending_order_payment":
        paid = before.payment_history[0]
        old = method(store, uid, paid.payment_method_id)
        new = method(store, uid, str(a.get("payment_method_id")))
        return [
            f"Pay for order {oid} ({money(paid.amount)}) with your {new} instead of your "
            f"{old}; the {old} gets the {money(paid.amount)} back."
        ]
    return [f"{name} on {oid}."]


def _money_moves(o: Outcome) -> list[tuple[float, str]]:
    """The money a previewed change moves, as (amount, payment method): positive comes back to
    the customer, negative is charged. A switch of payment method moves nothing net."""
    a, before, after, store = o.change.arguments, o.before, o.after, o.store
    if not isinstance(before, Order) or not isinstance(after, Order):
        return []
    uid = after.user_id
    if o.change.name == "cancel_pending_order":
        new = after.payment_history[len(before.payment_history) :]
        return [(r.amount, method(store, uid, r.payment_method_id)) for r in new]
    if o.change.name == "modify_pending_order_items":
        pay = after.payment_history[-1]
        sign = 1 if pay.transaction_type == "refund" else -1
        return [(sign * pay.amount, method(store, uid, pay.payment_method_id))]
    if o.change.name == "exchange_delivered_order_items":
        diff = after.exchange_price_difference or 0.0
        return [(-diff, method(store, uid, after.exchange_payment_method_id or ""))] if diff else []
    if o.change.name == "return_delivered_order_items":
        ids = a.get("item_ids", [])
        amount = sum(i.price for i in before.items if i.item_id in ids)
        return [(amount, method(store, uid, after.return_payment_method_id or ""))]
    return []


def _total_line(outcomes: list[Outcome]) -> str | None:
    """One line adding up the money when more than one change moves it."""
    moving = [m for m in (_money_moves(o) for o in outcomes) if m]
    if len(moving) < 2:
        return None
    back: dict[str, float] = {}
    charged: dict[str, float] = {}
    for amount, label in (m for moves in moving for m in moves):
        side = back if amount > 0 else charged
        side[label] = side.get(label, 0.0) + abs(amount)

    def part(side: dict[str, float], verb: str) -> str:
        total = money(round(sum(side.values()), 2))
        if len(side) == 1:
            return f"{total} {verb} your {next(iter(side))}"
        each = ", ".join(f"{money(round(v, 2))} to your {k}" for k, v in side.items())
        return f"{total} {verb} you ({each})"

    parts = [part(back, "back to") if back else "", part(charged, "charged to") if charged else ""]
    return "In all: " + " and ".join(p for p in parts if p) + "."


def summary(outcomes: list[Outcome]) -> str:
    """What each previewed change will do, exactly, in the customer's terms."""
    out = []
    for o in outcomes:
        out += _lines(o)
        if o.change.name in ONCE_PER_ORDER:
            out.append(ONCE_PER_ORDER[o.change.name])
    total = _total_line(outcomes)
    if total:
        out.append(total)
    return "\n".join(out)


# Changes that charge or refund a payment method named in the call. Policy: the customer provides
# the payment method for a price difference or a refund, so the card says when they haven't.
PAYMENT_TOOLS = {
    "modify_pending_order_items",
    "exchange_delivered_order_items",
    "return_delivered_order_items",
    "modify_pending_order_payment",
}
SAME_AS_BEFORE = re.compile(r"\boriginal\b|\bsame (?:payment|card|method)\b")


def _named(pm: PaymentMethod, methods: dict[str, PaymentMethod], said: str, original: bool) -> bool:
    """Whether the customer's messages (`said`, lowercased) name this payment method: its brand
    or last four digits (or "credit" if it's their only credit card), "paypal" or "gift"; or
    "original" / "same card" when it's the order's original method."""
    if isinstance(pm, CreditCard):
        words = [pm.brand.lower(), pm.last_four]
        if sum(isinstance(m, CreditCard) for m in methods.values()) == 1:
            words.append("credit")
    else:
        words = ["gift"] if isinstance(pm, GiftCard) else ["paypal"]
    if any(re.search(rf"\b{re.escape(w)}", said) for w in words if w):
        return True
    return original and bool(SAME_AS_BEFORE.search(said))


def payment_notes(store: RetailStore, outcomes: list[Outcome], said: str) -> list[str]:
    """A line for each change that charges or refunds a payment method the customer hasn't
    named (`said`: their messages, lowercased), when the store would accept another of theirs
    for it: which one it uses and which others they have. From a regression run where the model
    picked the method and the customer approved a card they never chose it on."""
    out = []
    for o in outcomes:
        a = o.change.arguments
        pm_id = str(a.get("payment_method_id") or "")
        if o.change.name not in PAYMENT_TOOLS or not pm_id or not isinstance(o.before, Order):
            continue
        uid = o.before.user_id
        try:
            methods = store.get_user(uid).payment_methods
        except StoreError:
            continue
        pm = methods.get(pm_id)
        if pm is None or len(methods) < 2:
            continue
        history = o.before.payment_history
        if _named(pm, methods, said, bool(history) and history[0].payment_method_id == pm_id):
            continue
        others = [
            other
            for other in methods
            if other != pm_id
            and not preview(store, [Change(o.change.name, {**a, "payment_method_id": other})])[
                -1
            ].error
        ]
        if others:
            labels = ", ".join(method(store, uid, other) for other in others)
            out.append(
                f"You didn't say which payment method to use for order {o.before.order_id}, so "
                f"this uses your {method(store, uid, pm_id)}. You also have: {labels}. To use one "
                "of those instead, tell me which."
            )
    return out


# A sentence that says where money goes or comes from, and one that only explains, offers or
# asks (those may name other methods: "Refunds can't go to your gift card", "or PayPal?").
MONEY_CUE = re.compile(r"\b(?:refund\w*|back to|charg\w*|paid|pay|credited)\b")
NOT_A_STATEMENT = re.compile(
    r"\b(?:not|no|never|cannot|instead|rather|prefer|if you|would you|could)\b|n't\b|\?\s*$"
)


def moved_method_ids(o: Outcome) -> set[str]:
    """The payment method ids a previewed change refunds or charges (both ends of a switch)."""
    a, before, after = o.change.arguments, o.before, o.after
    if not isinstance(before, Order) or not isinstance(after, Order):
        return set()
    name = o.change.name
    if name == "cancel_pending_order":
        return {r.payment_method_id for r in after.payment_history[len(before.payment_history) :]}
    if name == "modify_pending_order_items" and after.payment_history:
        return {after.payment_history[-1].payment_method_id}
    if name == "exchange_delivered_order_items" and after.exchange_payment_method_id:
        return {after.exchange_payment_method_id}
    if name == "return_delivered_order_items" and after.return_payment_method_id:
        return {after.return_payment_method_id}
    if name == "modify_pending_order_payment":
        original = before.payment_history[:1]
        return {str(a.get("payment_method_id")), *(r.payment_method_id for r in original)}
    return set()


def method_contradictions(outcomes: list[Outcome], text: str) -> list[str]:
    """Sentences of `text` (the reply shown above the card) that say money goes to or comes from
    one of the customer's payment methods that the card's changes don't use, naming none they
    do. From a regression run where the reply said "back to your gift card, immediately" above
    a card refunding a credit card, and the customer's yes quoted the reply."""
    ids: set[str] = set()
    originals: set[str] = set()
    user = None
    for o in outcomes:
        ids |= moved_method_ids(o)
        if isinstance(o.before, Order):
            user = user or o.before.user_id
            originals |= {r.payment_method_id for r in o.before.payment_history[:1]}
    if not ids or user is None:
        return []
    try:
        methods = outcomes[-1].store.get_user(user).payment_methods
    except StoreError:
        return []
    out = []
    for sentence in SENTENCE_BREAK.split(text):
        low = MARKDOWN.sub("", sentence).lower().strip()
        if not MONEY_CUE.search(low) or NOT_A_STATEMENT.search(low):
            continue
        named = {i for i, pm in methods.items() if _named(pm, methods, low, i in originals)}
        if named and not named & ids:
            out.append(MARKDOWN.sub("", sentence).strip())
    return out


def confirmation_card(
    outcomes: list[Outcome], again: bool = False, notes: list[str] | None = None
) -> str:
    """The card; `again` when it repeats a card the customer hasn't clearly answered; `notes`
    (from `payment_notes`) go below the summary."""
    head = "Please confirm this change" if len(outcomes) == 1 else "Please confirm these changes"
    if again:
        head = "Still waiting for a clear yes: " + head[0].lower() + head[1:]
    body = "\n".join([summary(outcomes), *(notes or [])])
    return (
        f"--- {head} (nothing changes until you reply yes) ---\n{body}\n"
        'Reply "yes" to confirm, or tell me what you\'d like to change.'
    )


def options_summary(options: list[list[Outcome]]) -> str:
    return "\n".join(f"Option {k}:\n{summary(opt)}" for k, opt in enumerate(options, 1))


def choice_card(options: list[list[Outcome]], reason: str) -> str:
    other = "the other" if len(options) == 2 else "the others"
    return (
        "--- These changes can't all be made: please choose one option (nothing changes until "
        "you choose) ---\n"
        f'Why: once one option is made, the store won\'t accept {other} (it says: "{reason}").\n'
        f"{options_summary(options)}\n"
        'Reply with the option number (for example "1") to choose it; you\'ll then see its '
        "summary to confirm. Or tell me what you'd like instead."
    )
