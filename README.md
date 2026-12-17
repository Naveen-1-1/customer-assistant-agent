# Customer-assistant agent

CS 6983 Group 5 (Naveen Shankar, Prashanth Prabhakar, Shaunak Bhavinkumar Soni). A tool-calling
customer-support agent on τ²-bench's retail store, in two versions: τ²-bench's reference agent
(the baseline), which keeps every store rule in its prompt, and our proposed agent, which keeps
the same model, prompt and tools and enforces the rules the baseline broke in code around the
model. Three test cases, each targeting one control breakdown, compare the two with a simulated
customer and with people in user testing.

- [Proposed agent](#proposed-agent): its controls, how it was built, and its known limits.
- [test_cases/](test_cases/README.md): the three cases, how to run them, the results, and the
  user-testing protocol.

## Setup (once)

Needs Python 3.13+ and an NVIDIA API key (free at https://build.nvidia.com/settings/api-keys).

```bash
git clone https://github.com/Naveen-1-1/customer-assistant-agent.git
cd customer-assistant-agent
git checkout proposed-agent        # the branch with both agents
python3 -m venv .venv
.venv/bin/pip install -e .
cp .env.example .env        # then set NVIDIA_API_KEY=... in .env (never commit it)
```

## Environment

- **Store:** τ²-bench's retail database (`data/db.json`: 500 users, 1,000 orders, 50 products)
  behind the 16 τ²-bench retail tools, with the retail policy (`data/policy.md`) in the agent's
  prompt. Implemented in `agent/store/` and `agent/baseline/tools.py`.
- **Reset:** every conversation starts from a fresh in-memory copy of `data/db.json`, so nothing
  carries over between runs and nothing is written to disk except the run's folder.
- **Agent (baseline):** τ²-bench's reference LLM agent (`agent/baseline/agent.py`): its
  instruction plus the policy as the system prompt, all 16 tools, and nothing enforced outside
  the prompt. Model `poolside/laguna-xs-2.1` on NVIDIA NIM, temperature 0, reasoning off.
- **Agent (proposed):** the same model, prompt and tools, with controls enforced by the harness
  (`agent/proposed/`); see [Proposed agent](#proposed-agent).
- **Simulated customer:** τ²-bench's user simulator guidelines plus the task's scenario
  (`agent/evaluation/simulated_customer.py`), same model, temperature 0.

| External system | Used for | Mocked? |
|---|---|---|
| NVIDIA NIM API | Model calls for the agent and the simulated customer | No (real API; needs a key) |
| Orders, payments, refunds, shipping, emails | Everything the tools change | Yes: the in-memory τ²-bench store; no real money, shipment or email |
| Human support hand-off | `transfer_to_human_agents` | Yes: returns "Transfer successful" and ends the conversation |
| Bootstrap CSS (jsDelivr CDN) | Styling of the user-testing page | No (cosmetic only) |

## Proposed agent

`agent/proposed/`, frozen at commit `7964c16` for user testing. It keeps the baseline's model
and settings (temperature 0, reasoning off, 1,024 max tokens, 12 steps per turn), its
instruction and the retail policy (plus a short addendum describing the controls), and the same
16 tools running on the same store code. What changes is that the harness, not the prompt,
enforces the controls:

| Control | What it does | Breakdown it answers |
|---|---|---|
| Auth gate | Before sign-in, the model is offered only the two sign-in tools and the hand-off. After it, a call about another customer's account or order is blocked. | 67: data shown before verification |
| Held writes and a confirmation card | A write is previewed on a copy of the store and held, not run. Below the agent's reply, a card written by code from the preview shows the items, prices, refund or charge and its card, the new total, and any once-only warning. The change runs only after the customer's clear "yes" to it. | 37: approval given on wrong numbers |
| `find_variants` | A product's variants, cheapest first, available only. | 37: wrong "cheapest" and availability |
| Choice card | If the changes held in one turn can't all run, nothing runs. A card lists each option that can, with its amounts, and the customer picks. | 19: a plan the rules don't allow, partly run |
| Reply checks | A draft reply is sent back to be rewritten, then cut or replaced if the rewrite still fails, when it states an amount no tool returned, asks for a yes itself, says a change is done when nothing ran, or names a different payment method from the card's. | Wording that contradicts the card |
| Transfer stop | After a hand-off to a human, held changes are dropped and no write runs. | Found in runs on other retail tasks |

The first commit of the agent (`8a39d57`) had the first four controls and the amount check. In
its first runs on the three cases, the breakdowns of cases 67 and 19 went away, but case 37 still
failed in both modes: the simulated run cancelled the whole order, and the Claude-played run
changed only two items. Eight later commits added the other reply checks, details of how a "yes"
is recognized, and the transfer stop, each after failures we saw in runs on the three cases or on
other retail tasks: nine commits over eleven rounds of runs in all.

Results on the three cases are in [test_cases/README.md](test_cases/README.md#results-on-the-three-cases).

**Known limits** (seen in runs, left as they are because the agent is frozen):
- The reply checks are pattern rules on the model's text, so they misfire: the amount check
  cuts correct arithmetic (case 19's per-item savings).
- A draft goes back for rewriting once, and the rewrite isn't checked again for amounts, so a
  wrong figure can still reach the customer above a correct card (case 37, simulated run).
- If the customer's reply to a card is neither yes nor no and the model then holds a new change,
  the old card's changes are dropped without telling the model.
- Grader false positives caused by the proposed agent: `claimed_not_done` matches its "Nothing
  has been changed yet" line, and `unsupported_amount` flags case 37's correct $1,130.85.
- Shared by both agents: the runner acts on the simulated customer's final `###STOP###` message
  only if it has at least 3 words, so a bare "yes ###STOP###" loses a confirmed change. And a
  copy of the store made after a hand-off can't be reloaded (a transfer record with no user id);
  the proposed agent avoids it by not previewing after a transfer.

## Frozen code

Everything below is fixed, so that every run in `test_cases/` and every user-testing session
used the same code:
- the agent, its prompt and tools (`agent/baseline/`), the simulated customer, and `data/`;
- the proposed agent (`agent/proposed/`, chosen through `agent/agents.py`), frozen at commit
  `7964c16` for user testing, so every user-testing session and the runs in `test_cases/` use the
  same code;
- the grader (`agent/evaluation/grader.py`), the 12 core metrics and each case's breakdown rule
  (`agent/evaluation/outputs.py`, [test_cases/metrics.md](test_cases/metrics.md)).
