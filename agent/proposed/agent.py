"""The proposed agent: the baseline's model, prompt and tools, with controls enforced in code.

Same model and settings as the baseline (`agent/baseline/agent.py`), the same instruction and
retail policy in the system prompt, the same first message and the same 16 tools (plus
`find_variants`). What differs is the harness around the model: which tools it is offered,
which calls reach the store, which amounts reach the customer, and what the customer is shown
before a change. Each control follows from a breakdown in the baseline's runs; see `tools.py`
and `changes.py`.

**Reply checks**: before a reply reaches the customer, code checks it, and a reply that fails
goes back to the model once, as a `gated` call (`sent_back`) with a note on what to fix. The
second reply goes out either way.
- **Amounts** (from case 37: the baseline, and the proposed agent before this check, added up
  prices in the model and told the customer wrong totals, which drove an irreversible change):
  every dollar amount must appear in a tool result or in something the customer wrote.
- **Done claims** (from the proposed agent's own runs: with a change only held, the model
  sometimes wrote "I've processed your request" above the card): while a change waits for the
  customer's confirmation, the reply mustn't say a change is done.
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
    is_clear_yes,
    options_for,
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
makes the change only if the customer's next message confirms it. So when the customer asks for \
a change, call its tool right away: don't ask them to confirm it first, and don't repeat the \
summary in your reply; the system does both. To find out what a change would cost (new prices, \
totals, refunds), call its tool and use the numbers the system returns; never work out prices \
or totals yourself. To find the cheapest available option of a product, use find_variants. If \
the customer asks for several changes, call all their tools before you reply, so they're checked \
together; if they can't all be made, the system shows the customer the options to choose from.

Every dollar amount in your reply must appear in a tool result or in the customer's messages. \
And while a change waits for the customer's confirmation, don't say it's done or processed. A \
reply that breaks either rule (an amount you worked out, a change called done before it's \
confirmed) is sent back to you once to fix."""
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
    "next message is a clear yes (an affirmative opening; words like but, wait, instead or if "
    "anywhere, or a negation in the yes sentence or opening a later one, make it not clear); "
    "a turn that runs out of steps with changes held shows their card instead of an empty "
    "reply",
    "choice card: if a change works alone but not with the changes already held, nothing is "
    "held; a code-written card lists each set of the turn's changes that can all run, with its "
    "preview; the option the customer clearly picks by number goes on a confirmation card and "
    "runs on a clear yes, like any change",
    "find_variants: a product's variants sorted by price (available only by default)",
    "reply checks: a reply stating a dollar amount that no tool result or customer message "
    "contains, or saying a change is done while it only waits for confirmation, goes back to "
    "the model once before the customer sees it",
    "refusal hint: when the store refuses an item change or exchange that maps an item to "
    "itself, the model is told to leave out the items that aren't changing",
]
SPECS_BEFORE_SIGN_IN = [t for t in TOOL_SPECS if t["function"]["name"] in OPEN_BEFORE_SIGN_IN]
SPECS_AFTER_SIGN_IN = [*TOOL_SPECS, FIND_VARIANTS_SPEC]
NOT_CONFIRMED = (
    "(Note from the system, not the customer: the customer's message above doesn't clearly "
    "confirm the summary you showed, so nothing was changed and those changes are no longer "
    "held. If they still want a change, call its tool again.)"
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
_DONE_VERBS = (
    r"(?:cancel+ed|returned|exchanged|modified|updated|processed|changed|submitted|completed)"
)
DONE_CLAIM = re.compile(
    rf"\b(?:has|have) been (?:successfully )?{_DONE_VERBS}\b"
    rf"|\b(?:i'?ve|i have) (?:successfully )?{_DONE_VERBS}\b"
    rf"|\bsuccessfully {_DONE_VERBS}\b",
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
        asked, conflict = self.tools.asked, self.tools.conflict
        held, outcomes = self.tools.take_held()
        if conflict:
            options = options_for(self.store, asked)
            self.awaiting_options = [[o.change for o in opt] for opt in options]
            return choice_card(options, conflict)
        if held:
            self.awaiting = held
            return confirmation_card(outcomes)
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
        """What the reply checks find in a draft reply: amounts no tool or customer gave, and,
        while this turn's changes wait for confirmation (and none was confirmed this turn),
        claims that a change is done."""
        found = {"amounts": self.unbacked_amounts(text)}
        if (self.tools.held or self.tools.conflict) and not committed:
            found["claims"] = list(dict.fromkeys(m.group(0) for m in DONE_CLAIM.finditer(text)))
        return {k: v for k, v in found.items() if v}

    async def reply(self, customer_text: str) -> tuple[str, bool]:
        """Handle one customer message. If it confirms the card the customer was shown, the
        held changes run first; then the model's loop (the baseline's) runs, and any change
        it calls is held and shown on a new card at the end of its reply (a choice card if they
        can't all be made; a clear pick by number shows that option's confirmation card). A
        reply that fails the reply checks goes back to the model once."""
        self.customer_texts.append(customer_text)
        sent_back = committed = False
        awaiting, self.awaiting = self.awaiting, []
        options, self.awaiting_options = self.awaiting_options, []
        pick = chosen_option(customer_text, len(options)) if options else None
        chosen = preview(self.store, options[pick]) if pick is not None else []
        if awaiting and is_clear_yes(customer_text):
            self.messages.append({"role": "user", "content": customer_text})
            self.commit(awaiting)
            committed = True
        elif chosen and not any(o.error for o in chosen):
            # A pick isn't a yes: the chosen option goes on a confirmation card, like any change.
            assert pick is not None
            self.messages.append({"role": "user", "content": customer_text})
            text = confirmation_card(chosen)
            self.awaiting = options[pick]
            self.messages.append({"role": "assistant", "content": text})
            return text, False
        elif awaiting or options:
            note = NOT_CONFIRMED if awaiting else NOT_CHOSEN
            self.messages.append({"role": "user", "content": f"{customer_text}\n\n{note}"})
        else:
            self.messages.append({"role": "user", "content": customer_text})

        for _ in range(self.max_steps_per_turn):
            msg = await complete(
                self.settings, self.limiter, self.model, self.messages, tools=self.tool_specs()
            )
            self.llm_calls += 1
            calls = msg.tool_calls or []
            if not calls:
                text = (msg.content or "").strip()
                problems = {} if sent_back else self.reply_problems(text, committed)
                if problems:
                    sent_back = True
                    parts = []
                    if "amounts" in problems:
                        parts.append(UNBACKED.format(amounts=", ".join(problems["amounts"])))
                    if "claims" in problems:
                        parts.append(NOT_DONE.format(claims='", "'.join(problems["claims"])))
                    note = SENT_BACK.format(problems=" ".join(parts))
                    self.tools.stop("agent_reply", {"draft": text, **problems}, "sent_back", note)
                    self.messages.append({"role": "assistant", "content": text})
                    self.messages.append({"role": "user", "content": note})
                    continue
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
