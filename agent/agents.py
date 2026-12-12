"""The agents a conversation can use, by name: `baseline` and `proposed`.

Both modes create their agent here (`run_tasks.py` with the simulated customer, the user-testing
page with a person), and `outputs.py` reads each agent's description from here for
`config.json`. Every agent has the same interface: `reply(customer_text) -> (text, stuck)`,
`llm_calls`, and `tools.calls` (the log of its tool calls, in order).
"""

from langchain_core.rate_limiters import InMemoryRateLimiter

from agent.baseline.agent import AGENT_INSTRUCTION, BaselineAgent
from agent.baseline.tools import TOOL_SPECS
from agent.proposed.agent import ProposedAgent
from agent.settings import Settings
from agent.store import RetailStore

AGENTS = {"baseline": BaselineAgent, "proposed": ProposedAgent}


def make_agent(
    name: str, store: RetailStore, settings: Settings, limiter: InMemoryRateLimiter, model: str
):
    if name not in AGENTS:
        raise ValueError(f"unknown agent {name!r} (choose from {', '.join(AGENTS)})")
    return AGENTS[name](store, settings, limiter, model)


def describe(name: str) -> dict:
    """What `config.json` records about the agent, besides its model and endpoint."""
    if name == "proposed":
        return ProposedAgent.describe()
    return {
        "description": "τ²-bench reference LLM agent: instruction + retail policy in the "
        "system prompt, all tools, nothing enforced outside the prompt",
        "max_steps_per_turn": BaselineAgent.__dataclass_fields__["max_steps_per_turn"].default,
        "instruction": AGENT_INSTRUCTION,
        "tools": [t["function"]["name"] for t in TOOL_SPECS],
    }
