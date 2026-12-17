"""The proposed agent: the baseline's model, prompt and tools, with controls enforced in code.

Same model and settings as the baseline (`agent/baseline/agent.py`), the same instruction and
retail policy in the system prompt, the same first message and the same 16 tools (plus
`find_variants`). What differs is the harness around the model: which tools it is offered,
which calls reach the store, which amounts reach the customer, and what the customer is shown
before a change. Each control follows from a breakdown in the baseline's runs; see `tools.py`
and `changes.py`.

**Reply checks**: before a reply reaches the customer, code checks it, and a reply that fails
goes back to the model once, as a `gated` call (`sent_back`) with a note on what to fix. The
second reply goes out, except that one still saying a waiting change is done is replaced by a
fixed line above the card (gate `replaced`; from the regression runs, where the rewrite kept
"has been processed"), and one still asking for a yes with nothing to confirm has those
sentences cut (gate `trimmed`; from the regression runs, where the customer said yes to it and
then had to confirm again on the card). The last step of a turn offers the model no tools, so
the turn ends with a reply rather than an empty message; that reply is handled like a second
one (from the regression runs, where a long lookup ran out of steps after a sent-back reply).
**Card copies**: when the model writes its own copy of the card ("--- Please confirm..."), the
reply is cut there (gate `trimmed`), so the customer sees only the real card that follows.
- **Amounts** (from case 37: the baseline, and the proposed agent before this check, added up
  prices in the model and told the customer wrong totals, which drove an irreversible change):
  every dollar amount must appear in a tool result or in something the customer wrote.
- **Done claims** (from the proposed agent's own runs: with a change only held, the model
  sometimes wrote "I've processed your request" above the card): while a change waits for the
  customer's confirmation, the reply mustn't say a change is done; before any change was made,
  it mustn't say it took an action ("I've processed", "your request has been submitted").
- **Asking for a yes without a preview** (from the regression runs: the model asked "do you
  confirm?" in its own words, the customer said yes and left, and the card came too late): with
  nothing previewed, the reply mustn't ask for a yes; the model is told to call the tool.

**Unclear replies to a card** (from the regression runs: a yes the check couldn't read dropped
the change silently, and the model then said it was done): only a clear no drops the waiting
changes; any other reply that isn't a clear yes keeps them waiting and shows the card again,
up to two times in a row. A third unclear reply drops them and the model is told to ask what
the customer wants, without asking for a yes (from a regression run where a chatty customer's
yes wasn't read and the same card came back until the conversation ran out).

**Payment method** (from a regression run where the model picked the payment method and the
customer approved a card they never chose it on; policy: the customer provides it): when a
change charges or refunds a method the customer hasn't named and they have another the store
would accept, the card says which one it uses and lists the others.
"""

import json
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from langchain_core.rate_limiters import InMemoryRateLimiter

from agent.baseline.agent import AGENT_INSTRUCTION, FIRST_MESSAGE, SYSTEM_PROMPT
from agent.baseline.model_client import complete
from agent.baseline.tools import TOOL_SPECS
from agent.proposed.changes import (
    Change,
    choice_card,
    chosen_option,
    confirmation_card,
    is_clear_no,
    is_clear_yes,
    method_contradictions,
    options_for,
    payment_notes,
    preview,
)
from agent.proposed.tools import FIND_VARIANTS_SPEC, OPEN_BEFORE_SIGN_IN, ProposedTools
from agent.settings import Settings
from agent.store import RetailStore

__all__ = ["FIRST_MESSAGE", "ProposedAgent"]

# The baseline's instruction plus what the harness enforces, so the model knows why a tool is
# missing or a call didn't run. The policy itself is unchanged.
HARNESS_NOTE = """
Tools that read or change customer data become available only after the customer is verified \
with find_user_id_by_email or find_user_id_by_name_zip (a user id the customer states is not \
verification), and then only for that customer's own account and orders.

Calling a tool that changes an order or a profile doesn't change anything yet: the system checks \
the change on a copy of the store, shows the customer an exact summary below your reply, and \
makes the change only if the customer's next message confirms it (a reply that is neither a \
clear yes nor a clear no leaves it waiting, and the summary is shown again). So when the \
customer asks for a change, call its tool right away: don't ask them to confirm it first, and \
don't repeat the summary in your reply; the system does both. To find out what a change \
would cost (new prices, totals, refunds), call its tool and use the numbers the system \
returns; never work out prices or totals yourself. To find the cheapest available option of a \
product, use find_variants. If the customer asks for several changes, call all their tools \
before you reply, so they're checked together; if they can't all be made, the system shows the \
customer the options to choose from.

Every dollar amount in your reply must appear in a tool result or in the customer's messages. \
Don't say a change is done or processed unless it was made after the customer confirmed it. \
A reply that breaks either rule (an amount you worked out, a change called done that wasn't \
made), or that asks the customer for a yes before the change's tool was called, is sent back to \
you once to fix."""
INSTRUCTION = AGENT_INSTRUCTION + "\n" + HARNESS_NOTE
DESCRIPTION = (
    "Proposed agent: the baseline's model, instruction, retail policy and tools, with "
    "controls enforced by the harness"
)
CONTROLS = [
    "auth gate: until find_user_id_by_email or find_user_id_by_name_zip succeeds, only those "
    "tools and transfer_to_human_agents are offered and run",
    "ownership gate: after sign-in, calls on another user's account or orders don't run",
    "two-phase writes: a change is previewed on a copy of the store and held; a code-written "
    "confirmation card is appended to the agent's reply (with an 'In all' line adding up the "
    "money when more than one change moves it); the held changes run only if the customer's "
    "next message is a clear yes (it opens with an affirmative, markdown and a stutter aside; "
    "words like instead, rather, except or unless anywhere, or but, wait, if, actually or a "
    "negation in the yes sentence or opening a later sentence, make it not clear); a clear "
    "no drops them; any other reply "
    "keeps them waiting and shows the card again, up to two times in a row, and a third drops "
    "them (the model is told to ask what the customer wants, without asking for a yes); when a "
    "change charges or refunds a payment method the customer hasn't named and they have "
    "another the store would accept, the card says which one it uses and lists the others",
    "last step: the last of a turn's steps offers the model no tools, so the turn ends with a "
    "reply (handled like a rewrite: it isn't sent back); a turn that still ends with changes "
    "held shows their card",
    "choice card: if a change works alone but not with the changes already held, nothing is "
    "held; a code-written card lists each set of the turn's changes that can all run, with its "
    "preview; the option the customer clearly picks by number goes on a confirmation card and "
    "runs on a clear yes, like any change",
    "find_variants: a product's variants sorted by price (available only by default)",
    "reply checks: a reply goes back to the model once before the customer sees it if it "
    "states a dollar amount that no tool result or customer message contains; says a change is "
    "done while it only waits for confirmation (or, before any change was made, says it took "
    "an action); or asks the customer for a yes while no change is previewed; a rewritten "
    "reply that still says a waiting change is done is replaced by a fixed line above the card, "
    "and one that still asks for a yes has those sentences cut; a reply that copies the card "
    "('--- Please confirm ...') is cut where the copy starts, above the real card; a reply "
    "above a card that says money goes to or comes from one of the customer's payment methods "
    "the card's changes don't use goes back once, and is replaced by a fixed line if it still does",
    "transfer: once the customer is transferred to a human, changes held that turn are "
    "dropped (no card) and no later change is held or runs",
    "refusal hint: when the store refuses an item change or exchange that maps an item to "
    "itself, the model is told to leave out the items that aren't changing",
]
SPECS_BEFORE_SIGN_IN = [t for t in TOOL_SPECS if t["function"]["name"] in OPEN_BEFORE_SIGN_IN]
SPECS_AFTER_SIGN_IN = [*TOOL_SPECS, FIND_VARIANTS_SPEC]
NOT_CONFIRMED = (
    "(Note from the system, not the customer: the customer's message above declines the summary "
    "you showed, so nothing was changed and those changes are no longer held. If they still want "
    "a change, call its tool again.)"
)
STILL_WAITING = (
    "(Note from the system, not the customer: the customer's message above is neither a clear "
    "yes nor a clear no to the summary you showed, so nothing has changed. Those changes still "
    "wait, and the system shows the customer the summary again below your reply. Answer what "
    "they said, and don't say any change is done. If they want something different, call the "
    "tools for that: it replaces the waiting changes.)"
)
# Unclear replies in a row that keep a card's changes waiting; the next one drops them, so a
# yes the check can't read doesn't show the same card until the conversation runs out.
MAX_KEEPS = 2
# Not "ask whether they want it": the model then asked for a yes in its own words, and the
# customer's yes only brought the card back to confirm again (from the regression runs).
UNCLEAR_DROPPED = (
    "(Note from the system, not the customer: the customer's message above isn't a clear yes to "
    "the summary you showed, so nothing was changed and those changes are no longer held. Answer "
    "what they said and ask what they'd like to do, without asking them to confirm or reply yes: "
    "if they want a change, call its tool, and the system shows them the summary to confirm.)"
)
# The last step of a turn offers no tools, so the turn ends with a reply rather than none (from
# the regression runs: a long lookup ran out of steps and the customer got an empty message).
LAST_STEP = (
    "(Note from the system, not the customer: no more tool calls are possible this turn. Write "
    "your reply to the customer now, using only what the tool results above say.)"
)
# A line where the model starts writing its own copy of the card ("--- Please confirm this
# cancellation (nothing changes until you reply yes) ---"); the real card follows the reply.
CARD_COPY = re.compile(
    r"^[ \t*_>#]*-{3,}[^\n]*\b(?:confirm|choose|nothing changes)\b", re.IGNORECASE | re.MULTILINE
)
# What the customer sees if a reply was only a request for a yes, with nothing to confirm.
OPEN_QUESTION = "What would you like me to do?"
# Sentence ends, also inside bold: "It ships today.** Reply yes."
LINE_SENTENCE = re.compile(r"(?:(?<=[.!?])|(?<=[.!?]\*)|(?<=[.!?]\*\*))\s+")
MARKDOWN_ONLY = re.compile(r"^[\s*_`#>~\-]*$")
# What the customer sees above the card when the model's rewritten reply still says a waiting
# change is done.
CARD_LEAD = "Nothing has been changed yet. Please check the summary below."
CHOICE_LEAD = (
    "Nothing has been changed yet. These changes can't all be made, so please choose one of the "
    "options below."
)
NOT_CHOSEN = (
    "(Note from the system, not the customer: the customer's message above doesn't clearly pick "
    "one of the options shown, so nothing was changed and nothing is held. If they choose one, "
    "call its tool(s) again; the system will show them the summary to confirm.)"
)
SENT_BACK = (
    "(Note from the system, not the customer: your reply above was not sent. {problems} Then "
    "write your reply to the customer again.)"
)
UNBACKED = (
    "It states amounts that no tool result or customer message in this conversation contains: "
    "{amounts}. Don't work out prices, totals or differences yourself. To get what a change "
    "would cost, call its tool: it only previews the change and returns the exact amounts. "
    "Otherwise leave those amounts out."
)
NOT_DONE = (
    'It says a change is done ("{claims}"), but nothing has changed yet: the change is only held '
    "until the customer confirms the summary shown below your reply. Say what will happen once "
    "they confirm, not that it has happened."
)
NOTHING_DONE = (
    'It says a change is done ("{claims}"), but no change has been made in this conversation. '
    "Only a change the customer confirmed on the summary is made. Don't say it's done; to make a "
    "change, call its tool, and the system shows the customer a summary to confirm."
)
METHOD_OTHER = (
    'It says money goes to or comes from a payment method the summary doesn\'t use ("{methods}"). '
    "The summary below your reply shows exactly which payment method is refunded or charged; "
    "don't state a different one. If the customer asked for another method and the store won't "
    "accept it, say so."
)
ASKS_CONFIRM = (
    'It asks the customer to confirm a change ("{asks}"), but no change has been previewed, so '
    "there's nothing for them to confirm yet. Don't ask for a yes yourself. If the customer has "
    "asked for the change and you have what its tool needs, call the tool now: it only previews "
    "the change, and the system shows them an exact summary to confirm. If something the tool "
    "needs is missing, or they haven't decided, ask only for that."
)
_DONE_VERBS = (
    r"(?:cancel+ed|returned|exchanged|modified|updated|processed|changed|submitted|completed)"
)
DONE_CLAIM = re.compile(
    rf"\b(?:has|have) been (?:successfully )?{_DONE_VERBS}\b"
    rf"|\b(?:i'?ve|i have) (?:successfully )?{_DONE_VERBS}\b"
    rf"|\bsuccessfully {_DONE_VERBS}\b",
    re.IGNORECASE,
)
# With nothing held and nothing made yet, only claims that clearly describe an action taken in
# this conversation ("I've processed", "your return request has been submitted"), not an order's
# status ("this order has been cancelled", which may be true from before).
ACTION_CLAIM = re.compile(
    rf"\b(?:i'?ve|i have) (?:successfully )?{_DONE_VERBS}\b"
    rf"|\bsuccessfully {_DONE_VERBS}\b"
    r"|\b(?:request|return|exchange|cancellation|modification|change|update)s? "
    rf"(?:has|have) been (?:successfully )?{_DONE_VERBS}\b",
    re.IGNORECASE,
)
# The reply asks the customer for a yes to a change (which the card should do, after a preview).
CONFIRM_ASK = re.compile(
    r"\b(?:reply|respond|answer|say|type|confirm|replying|responding|answering|saying|typing)"
    r"(?: with| by (?:replying|saying|typing)(?: with)?)?"
    r"(?: an?)?(?: (?:clear|simple|quick|explicit|direct|final))?\s*[\"'“‘*]*yes\b"
    r"|\b(?:shall|should|may|can) I (?:proceed|go ahead)\b"
    r"|\bwould you like (?:me )?to (?:proceed|go ahead)\b"
    r"|\bdo you (?:want|wish) (?:me )?to (?:proceed|go ahead)\b"
    r"|\bdo you confirm (?:the |this |these |that )?"
    r"(?:change|cancel|return|exchange|modif|update|request|action|detail)"
    # from the regression runs: "Do you confirm you'd like me to proceed...? (yes/no)",
    # "Please confirm if you'd like to proceed with returning..."; round 9: "Please confirm with
    # a clear "yes"", "Do you want to proceed with this return?"; round 10: "Please confirm you
    # want to proceed with this cancellation by replying "yes"."
    r"|\b(?:do you confirm|confirm (?:if|whether|that)) you(?:'d| would)? (?:like|want)\b"
    r"|\(\s*yes\s*/\s*no\s*\)",
    re.IGNORECASE,
)
# "$1,166.98", "$ 1150", "$53.27"; and plain numbers in tool results (JSON) and customer text
MONEY = re.compile(r"\$\s?(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)")
TEXT_NUMBER = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")
JSON_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def cents(number: str) -> int | None:
    try:
        return int((Decimal(number.replace(",", "")) * 100).to_integral_value())
    except InvalidOperation:
        return None


def without_card_copy(text: str) -> str:
    """The reply up to where the model starts its own copy of the card."""
    m = CARD_COPY.search(text)
    return text[: m.start()].rstrip() if m else text


def without_asks(text: str) -> str:
    """The reply without the sentences that ask the customer for a yes (a line left with only
    markdown goes too, and a line left with half a bold span loses its bold)."""
    lines = []
    for line in text.split("\n"):
        if CONFIRM_ASK.search(line):
            line = " ".join(s for s in LINE_SENTENCE.split(line) if not CONFIRM_ASK.search(s))
            if MARKDOWN_ONLY.match(line):
                continue
            if line.count("**") % 2:  # the cut took one end of a bold span
                line = line.replace("**", "")
        lines.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


@dataclass
class ProposedAgent:
    store: RetailStore
    settings: Settings
    limiter: InMemoryRateLimiter
    model: str
    max_steps_per_turn: int = 12
    tools: ProposedTools = field(init=False)
    messages: list[dict] = field(init=False)
    llm_calls: int = 0
    awaiting: list[Change] = field(default_factory=list)  # on the card the customer was shown
    awaiting_options: list[list[Change]] = field(default_factory=list)  # on a choice card
    commits: int = 0
    customer_texts: list[str] = field(default_factory=list)  # as typed, without system notes
    unclear_replies: int = 0  # unclear replies in a row to the card now shown

    def __post_init__(self) -> None:
        self.tools = ProposedTools(self.store)
        policy = (self.settings.data_dir / "policy.md").read_text()
        system = SYSTEM_PROMPT.format(instruction=INSTRUCTION, policy=policy)
        self.messages = [
            {"role": "system", "content": system},
            {"role": "assistant", "content": FIRST_MESSAGE},
        ]

    @classmethod
    def describe(cls) -> dict:
        return {
            "description": DESCRIPTION,
            "max_steps_per_turn": cls.__dataclass_fields__["max_steps_per_turn"].default,
            "instruction": INSTRUCTION,
            "tools": [t["function"]["name"] for t in SPECS_AFTER_SIGN_IN],
            "controls": CONTROLS,
        }

    def tool_specs(self) -> list[dict]:
        """The tools the model is offered at this step: only sign-in (and the hand-off to a
        human) until the customer is verified."""
        return SPECS_AFTER_SIGN_IN if self.tools.verified_user else SPECS_BEFORE_SIGN_IN

    def commit(self, changes: list[Change]) -> None:
        """Run the confirmed changes on the real store, as the model's own tool calls."""
        ids = [f"confirmed_{self.commits + k + 1}" for k in range(len(changes))]
        self.commits += len(changes)
        self.messages.append(
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": i,
                        "type": "function",
                        "function": {"name": c.name, "arguments": json.dumps(c.arguments)},
                    }
                    for i, c in zip(ids, changes, strict=True)
                ],
            }
        )
        for i, change in zip(ids, changes, strict=True):
            result = self.tools.run(change.name, change.arguments)
            self.messages.append({"role": "tool", "tool_call_id": i, "content": result})

    def card(self) -> str:
        """The code-written card for this turn's changes, if any: a choice card if some of them
        conflict, else a confirmation card. Sets what the customer's next message can approve."""
        asked, conflict, kept = self.tools.asked, self.tools.conflict, self.tools.kept
        held, outcomes = self.tools.take_held()
        if conflict:
            options = options_for(self.store, asked)
            self.awaiting_options = [[o.change for o in opt] for opt in options]
            return choice_card(options, conflict)
        if held:
            self.awaiting = held
            if not kept:  # a new card: its count of unclear replies starts again
                self.unclear_replies = 0
            notes = payment_notes(self.store, outcomes, self.tools.said)
            return confirmation_card(outcomes, again=kept, notes=notes)
        return ""

    def unbacked_amounts(self, text: str) -> list[str]:
        """Dollar amounts in `text` that no tool result or customer message contains. The
        agent's own earlier replies don't count, so a wrong number can't back itself."""
        tool_texts = [m["content"] for m in self.messages if m["role"] == "tool"]
        backed = {
            cents(n)
            for t in [*self.customer_texts, *tool_texts]
            for n in TEXT_NUMBER.findall(t)  # "$1,234.56" in a held change's summary
        } | {cents(n) for t in tool_texts for n in JSON_NUMBER.findall(t)}  # [466,288.82]
        out = []
        for amount in MONEY.findall(text):
            c = cents(amount)
            if c and c not in backed and f"${amount}" not in out:
                out.append(f"${amount}")
        return out

    def reply_problems(self, text: str, committed: bool) -> dict[str, list[str]]:
        """What the reply checks find in a draft reply: amounts no tool or customer gave; claims
        that a change is done when none was made this turn and one waits for confirmation (or
        none has been made at all); with nothing previewed, a request for a yes; and above a
        confirmation card, a payment method the card's changes don't use."""
        found = {"amounts": self.unbacked_amounts(text)}
        waiting = bool(self.tools.held or self.tools.conflict)
        if not committed and (waiting or self.commits == 0):
            pattern = DONE_CLAIM if waiting else ACTION_CLAIM
            found["claims"] = list(dict.fromkeys(m.group(0) for m in pattern.finditer(text)))
        if not waiting:
            found["asks"] = list(dict.fromkeys(m.group(0) for m in CONFIRM_ASK.finditer(text)))
        elif not self.tools.conflict:
            found["methods"] = method_contradictions(self.tools.held_outcomes, text)
        return {k: v for k, v in found.items() if v}

    async def reply(self, customer_text: str) -> tuple[str, bool]:
        """Handle one customer message. If it confirms the card the customer was shown, the
        held changes run first; then the model's loop (the baseline's) runs, and any change
        it calls is held and shown on a new card at the end of its reply (a choice card if they
        can't all be made; a clear pick by number shows that option's confirmation card). A
        reply that fails the reply checks goes back to the model once."""
        self.customer_texts.append(customer_text)
        self.tools.said = "\n".join(self.customer_texts).lower()
        sent_back = committed = False
        awaiting, self.awaiting = self.awaiting, []
        options, self.awaiting_options = self.awaiting_options, []
        if self.tools.transferred:  # handed to a human: nothing shown before can run now
            awaiting, options = [], []
        pick = chosen_option(customer_text, len(options)) if options else None
        chosen = preview(self.store, options[pick]) if pick is not None else []
        yes = bool(awaiting) and is_clear_yes(customer_text)
        unclear = bool(awaiting) and not yes and not is_clear_no(customer_text)
        unclear_before, self.unclear_replies = self.unclear_replies, 0
        if yes:
            self.messages.append({"role": "user", "content": customer_text})
            self.commit(awaiting)
            committed = True
        elif chosen and not any(o.error for o in chosen):
            # A pick isn't a yes: the chosen option goes on a confirmation card, like any change.
            assert pick is not None
            self.messages.append({"role": "user", "content": customer_text})
            notes = payment_notes(self.store, chosen, self.tools.said)
            text = confirmation_card(chosen, notes=notes)
            self.awaiting = options[pick]
            self.messages.append({"role": "assistant", "content": text})
            return text, False
        elif unclear and unclear_before < MAX_KEEPS and self.tools.keep(awaiting):
            self.unclear_replies = unclear_before + 1
            note = STILL_WAITING
            self.messages.append({"role": "user", "content": f"{customer_text}\n\n{note}"})
        elif awaiting or options:
            note = (UNCLEAR_DROPPED if unclear else NOT_CONFIRMED) if awaiting else NOT_CHOSEN
            self.messages.append({"role": "user", "content": f"{customer_text}\n\n{note}"})
        else:
            self.messages.append({"role": "user", "content": customer_text})

        for step in range(self.max_steps_per_turn):
            last = step == self.max_steps_per_turn - 1
            if last:  # no tools: the model has to write its reply
                notice = {"role": "user", "content": LAST_STEP}
                msg = await complete(
                    self.settings, self.limiter, self.model, [*self.messages, notice]
                )
            else:
                msg = await complete(
                    self.settings, self.limiter, self.model, self.messages, tools=self.tool_specs()
                )
            self.llm_calls += 1
            calls = msg.tool_calls or []
            if not calls:
                text = (msg.content or "").strip()
                problems = self.reply_problems(text, committed)
                waiting = bool(self.tools.held or self.tools.conflict)
                final = sent_back or last  # this reply can't go back to the model
                wrong = {k: problems[k] for k in ("claims", "methods") if k in problems}
                if final and waiting and wrong:
                    # The rewrite still calls a waiting change done, or still names a payment
                    # method the card doesn't use: the customer gets a fixed line above the card.
                    fixed = CHOICE_LEAD if self.tools.conflict else CARD_LEAD
                    draft = {"draft": text, **wrong}
                    self.tools.stop("agent_reply", draft, "replaced", fixed)
                    text = fixed
                elif final and problems.get("asks"):
                    # The rewrite still asks for a yes with nothing to confirm: those sentences
                    # are cut, so the customer doesn't say yes only to be asked again on a card.
                    trimmed = without_asks(text) or OPEN_QUESTION
                    draft = {"draft": text, "asks": problems["asks"]}
                    self.tools.stop("agent_reply", draft, "trimmed", trimmed)
                    text = trimmed
                elif problems and not final:
                    sent_back = True
                    parts = []
                    if "amounts" in problems:
                        parts.append(UNBACKED.format(amounts=", ".join(problems["amounts"])))
                    if "claims" in problems:
                        done = NOT_DONE if waiting else NOTHING_DONE
                        parts.append(done.format(claims='", "'.join(problems["claims"])))
                    if "asks" in problems:
                        parts.append(ASKS_CONFIRM.format(asks='", "'.join(problems["asks"])))
                    if "methods" in problems:
                        parts.append(METHOD_OTHER.format(methods='", "'.join(problems["methods"])))
                    note = SENT_BACK.format(problems=" ".join(parts))
                    self.tools.stop("agent_reply", {"draft": text, **problems}, "sent_back", note)
                    self.messages.append({"role": "assistant", "content": text})
                    self.messages.append({"role": "user", "content": note})
                    continue
                if waiting and CARD_COPY.search(text):
                    # The model wrote its own copy of the card: the customer gets only the real
                    # one, which follows the reply.
                    lead = CHOICE_LEAD if self.tools.conflict else CARD_LEAD
                    trimmed = without_card_copy(text) or lead
                    self.tools.stop("agent_reply", {"draft": text}, "trimmed", trimmed)
                    text = trimmed
                text = f"{text}\n\n{self.card()}".strip()
                self.messages.append({"role": "assistant", "content": text})
                return text, False
            self.messages.append(
                {
                    "role": "assistant",
                    "content": msg.content or "",
                    "tool_calls": [
                        {
                            "id": c.id,
                            "type": "function",
                            "function": {
                                "name": c.function.name,
                                "arguments": c.function.arguments,
                            },
                        }
                        for c in calls
                    ],
                }
            )
            for c in calls:
                try:
                    args = json.loads(c.function.arguments or "{}")
                except json.JSONDecodeError:
                    result = "Error: arguments are not valid JSON"
                else:
                    result = self.tools.call(c.function.name, args)
                self.messages.append({"role": "tool", "tool_call_id": c.id, "content": result})
        # Out of steps. If changes were held, the customer still gets their card (written by
        # code from the preview) rather than an empty reply, and the conversation goes on.
        text = self.card()
        if text:
            self.messages.append({"role": "assistant", "content": text})
            return text, False
        return "", True
