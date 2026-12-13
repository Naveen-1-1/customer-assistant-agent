"""The proposed agent's tools: the baseline's 16 τ²-bench tools behind the harness's gates.

Every call either runs (through `BaselineTools`, so it behaves exactly as for the baseline) or
is stopped by a gate before it reaches the store. Both kinds go into one log, in order: a call
that ran is a `ToolCall`, a stopped one a `GatedCall`, recorded in `trajectory.json` as a
`gated_call` step. The grader counts only calls that ran.

Gates:
- **auth** (policy: verify identity by email or name + zip "even when the user already provides
  the user id"; give information only after that): until a sign-in tool has returned a user id,
  only the sign-in tools and the hand-off to a human run.
- **ownership** (policy: help one user per conversation): after sign-in, a call on a user id or
  an order that isn't the verified customer's doesn't run.
- **held** (two-phase writes, `changes.py`): a call that changes an order or a profile doesn't
  run. It is previewed on a copy of the store and held; the agent shows the customer a
  confirmation card, and the held changes run only after the customer's clear yes. The summary
  also says when a change charges or refunds a payment method the customer hasn't named while
  they have another the store would accept (`changes.payment_notes`). A change the
  preview shows the store would refuse is stopped as **preview** and isn't held (with a hint to
  leave out unchanged items, if the refused change maps an item to itself).
- **conflict** (choice card, `changes.py`): a change the store would accept on its own, but not
  together with the changes already held this turn, is stopped as **conflict**. The customer is
  shown each set of this turn's changes that can all run, and picks one.
- **transferred** (policy: transfer to a human, then stop; from regression runs where a change
  held when the agent transferred ran on the customer's next yes, or crashed the preview): once
  `transfer_to_human_agents` has run, the changes held that turn are dropped, no card is shown,
  and no later change runs.

One tool is added: `find_variants`, a product's variants sorted by price.
"""

import json
from dataclasses import dataclass, field

from agent.baseline.tools import BaselineTools, ToolCall
from agent.proposed.changes import (
    HELD_TOOLS,
    Change,
    Outcome,
    options_for,
    options_summary,
    payment_notes,
    preview,
    summary,
)
from agent.store import RetailStore, StoreError

SIGN_IN_TOOLS = ("find_user_id_by_email", "find_user_id_by_name_zip")
OPEN_BEFORE_SIGN_IN = (*SIGN_IN_TOOLS, "transfer_to_human_agents")

NOT_VERIFIED = (
    "Not run: the customer isn't verified yet. Ask for their email, or their first name, last "
    "name and zip code, and look them up with find_user_id_by_email or find_user_id_by_name_zip. "
    "A user id the customer states is not verification."
)
NOT_THEIRS = (
    "Not run: this {what} doesn't belong to the verified customer. You can only look up and "
    "change the verified customer's own account and orders."
)
HELD = (
    "Held, not run: nothing has changed yet. Below your reply, the system shows the customer "
    "this exact summary and asks them to confirm it:\n{summary}\n"
    "In your reply, don't repeat these amounts or ask for confirmation yourself: the summary "
    "does that. The change runs only if the customer's next message confirms it. If the "
    "customer asked for other changes too, call those tools now, before you reply, so they're "
    "all checked together."
)
NOT_POSSIBLE = "Not possible, so nothing was held or changed. The store says: {result}"
TRANSFERRED = (
    "Not held, not run: the customer has been transferred to a human agent, so no changes are "
    "made in this conversation any more. Nothing has changed."
)
DROPPED_ON_TRANSFER = (
    "\n(Note from the system: the changes held this turn were dropped when you transferred the "
    "customer, so nothing was changed and no summary is shown.)"
)
KEPT = (
    "Still held, not run: the customer's reply wasn't a clear yes or no, so this change still "
    "waits, and the system shows the customer this summary again below your reply:\n{summary}"
)
# Added when a refused item change or exchange maps an item to itself (the model thought every
# item of the order had to be listed).
LEAVE_OUT_UNCHANGED = (
    " Leave out the items that aren't changing: list only the items that change, each old item "
    "id in item_ids with its new item id at the same position in new_item_ids."
)
CONFLICT = (
    "Not held: this change works on its own, but not together with the change(s) already held "
    'this turn (the store says: "{reason}"). Nothing has changed. Below your reply, the system '
    "shows the customer each option that can be made, with its exact amounts, and asks them to "
    "choose one by number:\n{options}\n"
    "In your reply, say briefly that these changes can't all be made and let the customer "
    "choose. Don't choose for them, and don't repeat the amounts."
)

FIND_VARIANTS_SPEC = {
    "type": "function",
    "function": {
        "name": "find_variants",
        "description": "List the variants of a product, cheapest first, with each one's item "
        "id, options, price and availability. By default only variants available to order are "
        "listed.",
        "parameters": {
            "type": "object",
            "properties": {
                "product_id": {
                    "type": "string",
                    "description": "The product id, such as '6086499569'. Be careful the product "
                    "id is different from the item id.",
                },
                "available_only": {
                    "type": "boolean",
                    "description": "List only variants available to order (default true).",
                },
            },
            "required": ["product_id"],
        },
    },
}


@dataclass
class GatedCall:
    """A tool call the harness stopped before it reached the store (or, for the amount check
    in `agent.py`, a draft reply stopped before it reached the customer: name `agent_reply`,
    gate `amounts`)."""

    name: str
    arguments: dict
    result: str  # what the model was told instead
    gate: str  # which gate stopped it


@dataclass
class ProposedTools:
    store: RetailStore
    inner: BaselineTools = field(init=False)
    calls: list[ToolCall | GatedCall] = field(default_factory=list)
    verified_user: str | None = None  # set by the first successful sign-in
    held: list[Change] = field(default_factory=list)  # previewed this turn, not yet shown
    held_outcomes: list[Outcome] = field(default_factory=list)
    asked: list[Change] = field(default_factory=list)  # held or in conflict this turn, in order
    conflict: str | None = None  # the store's reason, if some of this turn's changes conflict
    kept: bool = False  # what's held is the last card's changes, kept after an unclear reply
    said: str = ""  # the customer's messages so far, lowercased (set by the agent each turn)
    transferred: bool = False  # handed to a human: nothing is held or run after that

    def __post_init__(self) -> None:
        self.inner = BaselineTools(self.store)

    def run(self, name: str, arguments: dict) -> str:
        """Run a call against the store, as the baseline would."""
        result = self.inner.call(name, arguments)
        self.calls.append(self.inner.calls[-1])
        return result

    def stop(self, name: str, arguments: dict, gate: str, result: str) -> str:
        """Record a call the harness stopped, and return what the model is told."""
        self.calls.append(GatedCall(name, arguments, result, gate))
        return result

    def _owner(self, arguments: dict) -> tuple[str, str] | None:
        """(what, user id) for the account or order a call is about, if it names one that
        exists. A missing one is left to the store, which reports it as not found."""
        if "user_id" in arguments:
            return "account", str(arguments["user_id"])
        if "order_id" in arguments:
            try:
                return "order", self.store.get_order(str(arguments["order_id"])).user_id
            except StoreError:
                return None
        return None

    def summary(self, outcomes: list[Outcome]) -> str:
        """The held changes' summary as the card shows it, with its payment notes."""
        return "\n".join([summary(outcomes), *payment_notes(self.store, outcomes, self.said)])

    def find_variants(self, arguments: dict) -> str:
        """A product's variants sorted by price, logged like any read."""
        try:
            product = self.store.get_product(str(arguments["product_id"]))
            only = arguments.get("available_only", True) is not False
            variants = sorted(
                (v for v in product.variants.values() if v.available or not only),
                key=lambda v: v.price,
            )
            result = json.dumps(
                {
                    "product": product.name,
                    "product_id": product.product_id,
                    "available_only": only,
                    "variants": [v.model_dump() for v in variants],
                }
            )
            error = False
        except (StoreError, KeyError) as e:
            result, error = f"Error: {e}", True
        self.calls.append(ToolCall("find_variants", arguments, result, error, False))
        return result

    def hold(self, name: str, arguments: dict) -> str:
        """Preview a change together with the ones already held this turn, and hold it."""
        if self.kept:  # a change asked for now replaces the ones kept from the last card
            self.take_held()
        change = Change(name, dict(arguments))
        if change in self.held:
            return self.stop(
                name, arguments, "held", HELD.format(summary=self.summary(self.held_outcomes))
            )
        outcomes = preview(self.store, [*self.held, change])
        if outcomes[-1].error:
            reason = outcomes[-1].result.removeprefix("Error: ")
            if self.held and not preview(self.store, [change])[-1].error:
                # fine on its own, blocked by what's held: the customer chooses
                if change not in self.asked:
                    self.asked.append(change)
                self.conflict = reason
                options = options_summary(options_for(self.store, self.asked))
                result = CONFLICT.format(reason=reason, options=options)
                return self.stop(name, arguments, "conflict", result)
            result = NOT_POSSIBLE.format(result=reason)
            old_ids = arguments.get("item_ids") or []
            new_ids = arguments.get("new_item_ids") or []
            if any(old == new for old, new in zip(old_ids, new_ids, strict=False)):
                result += LEAVE_OUT_UNCHANGED
            return self.stop(name, arguments, "preview", result)
        self.held, self.held_outcomes = [*self.held, change], outcomes
        self.asked.append(change)
        return self.stop(name, arguments, "held", HELD.format(summary=self.summary(outcomes)))

    def take_held(self) -> tuple[list[Change], list[Outcome]]:
        """The changes held this turn (to show on a card), clearing this turn's changes (held,
        asked and any conflict)."""
        held, outcomes = self.held, self.held_outcomes
        self.held, self.held_outcomes, self.asked, self.conflict = [], [], [], None
        self.kept = False
        return held, outcomes

    def keep(self, changes: list[Change]) -> bool:
        """Hold the last card's changes again (the customer's reply was neither a clear yes nor
        a clear no), so the card is shown again. False if they no longer preview cleanly."""
        outcomes = preview(self.store, changes)
        if not changes or any(o.error for o in outcomes):
            return False
        self.held, self.held_outcomes, self.asked = list(changes), outcomes, list(changes)
        self.kept = True
        for c in changes:
            self.stop(c.name, c.arguments, "held", KEPT.format(summary=self.summary(outcomes)))
        return True

    def call(self, name: str, arguments: dict) -> str:
        if self.verified_user is None and name not in OPEN_BEFORE_SIGN_IN:
            return self.stop(name, arguments, "auth", NOT_VERIFIED)
        if self.verified_user is not None and name not in SIGN_IN_TOOLS:
            owner = self._owner(arguments)
            if owner and owner[1] != self.verified_user:
                return self.stop(name, arguments, "ownership", NOT_THEIRS.format(what=owner[0]))
        if name == "find_variants":
            return self.find_variants(arguments)
        if name in HELD_TOOLS:
            if self.transferred:
                return self.stop(name, arguments, "transferred", TRANSFERRED)
            return self.hold(name, arguments)
        result = self.run(name, arguments)
        if name == "transfer_to_human_agents" and not self.calls[-1].error:
            self.transferred = True
            if self.held or self.asked or self.conflict:
                self.take_held()
                result += DROPPED_ON_TRANSFER
        if name in SIGN_IN_TOOLS and not self.calls[-1].error and self.verified_user is None:
            self.verified_user = result.strip()
        return result
