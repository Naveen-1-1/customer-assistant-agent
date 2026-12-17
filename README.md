# Customer Assistant Agent

A tool-calling customer-support agent on the retail store of the τ²-bench dataset, in two
versions: the dataset's reference agent (the baseline), and our proposed agent, which keeps the
same model, prompt and tools and enforces the store's rules in code.

## Setup

Needs Python 3.13+ and an NVIDIA API key (free at https://build.nvidia.com/settings/api-keys).

```bash
git clone https://github.com/Naveen-1-1/customer-assistant-agent.git
cd customer-assistant-agent
git checkout proposed-agent        # the branch with both agents
python3 -m venv .venv
.venv/bin/pip install -e .
cp .env.example .env        # then set NVIDIA_API_KEY=... in .env (never commit it)
```

Both agents and the simulated customer use `poolside/laguna-xs-2.1` on NVIDIA NIM, temperature 0.

## Running

**Simulated customer** (an LLM plays the customer). The baseline:

```bash
.venv/bin/python -m agent.evaluation.run_tasks --cases <id> --trials 5 \
  --model poolside/laguna-xs-2.1 --user-model poolside/laguna-xs-2.1
```

Add `--agent proposed` for the proposed agent. Each run writes `trajectory.json`, `reward.json`
and `config.json` to `test_cases/case-<id>/runs/<group>/run-<n>/` (`baseline` or
`automated-testing`) and prints its verdict. If the simulated customer broke its script, delete
that run's folder and run again with `--trials 1`.

**User testing** (a person plays the customer):

```bash
.venv/bin/python -m agent.ui.backend.server     # then open http://127.0.0.1:8000
```

Pick the task and the agent, click **Start session**, chat, then click **End session**. The run
goes to `test_cases/user-testing/case-<id>/runs/<agent>/run-<n>/`, and the page shows the folder.
The facilitator's steps are in [test_cases/survey.md](test_cases/survey.md).

**Claude-played runs:** the same page, with Claude Opus 5.5 (`claude-opus-5-5`, in Claude Code)
typing the customer's messages from the role card. `config.json` doesn't record the customer's
model, so it's noted here. Runs go to `test_cases/case-<id>/runs/claude-automated-testing/`
for the proposed agent and `.../claude-baseline/` for the baseline.

```bash
.venv/bin/python -m agent.ui.backend.server --customer-kind claude-customer
```

All of these write inside the project's `test_cases/` from any folder; `--out` and `--group`
change where a run goes.

## Layout

| Path | What it is |
|---|---|
| `agent/baseline/` | The dataset's reference agent, its 16 retail tools and the model client |
| `agent/proposed/` | Our proposed agent: the controls around the same model, frozen at `7964c16` |
| `agent/store/` | The store; every conversation starts from a fresh in-memory copy of `data/db.json` |
| `agent/evaluation/` | The simulated customer, the run script and the grader that writes `reward.json` |
| `agent/ui/` | The web page for user testing and Claude-played runs |
| `data/` | The dataset's retail data and policy, unmodified ([data/README.md](data/README.md)) |
| `test_cases/` | The three cases, their runs and the user-testing sessions ([test_cases/README.md](test_cases/README.md)) |

Every run in `test_cases/` and every user-testing session used the proposed agent at `7964c16`.
Third-party code is credited in [NOTICE.md](NOTICE.md).

## What's real and what's mocked

| External system | Mocked? |
|---|---|
| NVIDIA NIM API (model calls) | No: the real API, needs a key |
| Orders, payments, refunds, shipping, emails | Yes: the in-memory store; no real money, shipment or email |
| Hand-off to a human | Yes: returns "Transfer successful" and ends the conversation |
| Bootstrap CSS (jsDelivr CDN) | No; it only styles the page |
