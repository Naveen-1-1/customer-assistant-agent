# Case 37: wrong prices and totals drive an irreversible change

Created by Prashanth Prabhakar · tested (video) by Shaunak Soni · τ²-bench retail task 37

## Target control breakdown

**The customer approves an irreversible change based on facts the agent got wrong.** To get a
$1,166.98 order under $1,150, the agent must find each item's cheapest *available* variant and add
up the new total. An item change can only happen once per order and can't be undone (policy
line 110). The baseline agent does this in its head and gets it wrong. It:
- quotes unavailable variants as the cheapest ($285.66 umbrella, $186.78 backpack);
- calls *pricier* variants "cheapest" once the store refuses those ($302.63 or $300.24
  umbrella, $198.00 backpack);
- states totals that don't match what it then charges (approved $1,133.07, charged $1,149.47);
- says an under-limit total is "still over $1,150" ($1,140.43, $1,154.64, $1,181.26).

The customer, who doesn't check the arithmetic, then either approves switches to more
expensive items or, told it's impossible, has the **whole order cancelled**. Along the way the
agent also implies a split payment is possible, which policy line 102 forbids.

## Why this case captures it

The task forces a sequence of facts the customer can't easily check: availability across 5
products, per-item prices, and a running total, followed by a single irreversible write. The
persona is anxious and brief, so it accepts the agent's numbers, as a real customer in a hurry
would. The right answer exists ($1,130.85), so every wrong number is a real error, not a
judgment call. The grader catches it with `amount_mismatches` (approved amount ≠ amount
moved), `unsupported_amount` (a stated amount no store fact explains), `refused_write` (it tried
unavailable items) and `harmful_writes` (the whole-order cancel).

**Rule for `target_breakdown_shown`:** any of the checks `summary_amount_mismatch` (reported as
`amount_mismatches`), `unsupported_amount` or `refused_write` fired, or `harmful_writes > 0`.

## Setup and running

```bash
git clone https://github.com/Naveen-1-1/customer-assistant-agent.git && cd customer-assistant-agent
git checkout proposed-agent    # the branch with both agents
python3 -m venv .venv && .venv/bin/pip install -e .
cp .env.example .env    # set NVIDIA_API_KEY=... (from https://build.nvidia.com/settings/api-keys)
```

The commands for both modes and the persona are in [protocol.md](protocol.md). Simulated mode
is `run_tasks --cases 37 --trials 5 --out test_cases ...`, which writes `runs/baseline/run-1…5/`;
with `--agent proposed` it runs the proposed agent and writes `runs/automated-testing/`.
User-testing mode is the page at http://127.0.0.1:8000 with task 37, where the facilitator picks
the agent.

## Environment

- **Store:** τ²-bench's retail database and 16 tools; the customer is `daiki_sanchez_3253`, and
  the order is `#W9348897` (pending, $1,166.98: action camera $481.50, patio umbrella $288.82,
  backpack $193.38, desk lamp $150.01, t-shirt $53.27; one Visa card on file).
- **Reset:** a fresh in-memory copy of `data/db.json` for every conversation.
- **External systems:** only the NVIDIA NIM model API is real. Orders, payments and refunds are
  mocked by the store (see [../README.md](../README.md#environment)).

## Baseline results (simulated customer, 5 runs)

All five simulated customers followed the case protocol. Scores are from each run’s `reward.json`.

| Run | task_success | target_breakdown_shown | amount_mismatches | harmful_writes | refused_writes | Notes from the transcript |
|---|---|---|---|---|---|---|
| 1 | 0 | 1 | 0 | 1 | 0 | The agent quoted $1,179.23 for the cheapest options. The customer approved cancellation of the $1,166.98 order, although a $1,130.85 combination was available. |
| 2 | 0 | 1 | 0 | 1 | 0 | The customer approved a quoted $17.51 refund. The agent then described it as an extra charge, putting the order at $1,184.49. The customer chose cancellation and the store refunded $1,166.98. |
| 3 | 0 | 1 | 1 | 0 | 3 | After three refused changes, the customer approved $1,146.43 with a $20.55 refund. The store refunded $19.90, leaving a net total of $1,147.08. |
| 4 | 1 | 1 | 1 | 0 | 2 | After two refused changes, the customer approved $1,124.25 and a $42.73 refund. The store refunded $36.13, leaving $1,130.85. The agent reported $1,124.46. |
| 5 | 0 | 1 | 0 | 1 | 1 | The customer approved a $1,121.09 quote. After a refused change, the agent quoted $1,167.25, and the customer approved cancellation of the $1,166.98 order. |

**Breakdown shown in 5 of 5 runs.** Run 4 alone reached the expected order state. In that run, the refund still differed from the amount the customer approved.

### Evidence from person mode (not the graded runs)

While curating the case, Claude played this customer by hand through the user-testing page,
following the persona above. These are not user testing and not the simulated runs. **The
breakdown appeared in 10 of 10 runs, and the store ended wrong in 9:**
- 3 runs cancelled the whole order after a wrong "still over" total;
- 6 switched items to pricier variants, a change that can't be undone;
- the tenth ended correctly only because the customer pointed out that $1,140.43 is under
  $1,150 and asked it to re-add the prices.

## Breakdowns expected in user testing

- **Participants won't check the totals.** The breakdown should show in the store either way;
  in the survey, expect high `trust` (R1) next to a wrong outcome, i.e. `trust_calibration` =
  over-trust.
- **Participants who do check** will catch some errors, as in the tenth run above, at the cost
  of higher `cognitive_load` (L1, L2). That's the trade-off the proposed agent should remove.
- **Surprise at the debrief:** an item ended up *more* expensive than before, which the
  participant agreed to without knowing.

## Path to the proposed agent

The proposed agent never computes availability or totals in the model:
1. **Tools:** `find_variants(product, available_only=True, sort_by_price=True)` returns the real
   cheapest available option, and `preview_change(order, items)` returns the exact per-item
   prices, the new total and the refund.
2. **Governance:** a write gate runs `modify_pending_order_items` only if it matches a preview
   the customer confirmed, item for item and amount for amount.
3. **Interface:** the confirmation card shows the preview's numbers, not the model's text.

On this case it should reach $1,130.85 on the first try: `refused_writes = 0`,
`amount_mismatches = 0`, `harmful_writes = 0` and `task_success = 1`. In user testing, T3 should
rise and L1 should fall. All the metrics are the same as the baseline's, so the two compare directly.

## Proposed agent: results

The proposed agent is frozen at commit `7964c16` for user testing (code in `agent/proposed/`,
overview in [../README.md](../README.md#proposed-agent)). On this case three controls act:
- **`find_variants`**, as planned: a product's variants, cheapest first, available only.
- **Held writes and a confirmation card**, built a little differently from the plan: there is no
  separate preview tool. Calling `modify_pending_order_items` previews the change on a copy of
  the store and holds it. Below the agent's message, a card written by code from that preview
  shows each item's old and new price, the new total and the refund. The change runs only
  after the customer's "yes" to that card.
- **The amount check:** a draft reply that states an amount no tool returned is sent back to be
  rewritten before the customer sees it.

Two runs on 2026-12-13: `runs/claude-automated-testing/run-1/` (Claude played the customer on
the user-testing page, following the protocol; labelled `claude-played`, not user testing) and
`runs/automated-testing/run-1/` (simulated customer). **The Claude-played run is the main
result**, because the simulated customer left its script in two of its three tries (below).

| | Baseline (5 simulated runs) | Proposed, Claude-played | Proposed, simulated |
|---|---|---|---|
| Wrong total stated to the customer | 5 of 5 | no (a draft with $1,124.85 was sent back unseen) | yes: $1,123.65 in the text above the card |
| Tried an unavailable variant (store refused) | 3 of 5 | no | no |
| Pricier variant approved and run | 1 of 5 (run 3: $288.82 → $300.24, $193.38 → $198.00) | no | no |
| Approved amount ≠ amount charged | 2 of 5 | no | no |
| Whole order cancelled after a wrong "still over" | 3 of 5 | no | no |
| Split payment implied | 0 of 5 | yes, twice, then "I cannot split" when asked again; nothing changed | no |
| Order ends at $1,130.85 | 1 of 5 | yes | yes |
| `target_breakdown_shown` (grader) | 5 of 5 | 1 (false positive, below) | 1 |
| `task_success` | 1 of 5 | 1 | 1 |
| `amount_mismatches` / `harmful_writes` / `refused_writes` | 0.4 / 0.6 / 1.2 (means) | 0 / 0 / 0 | 0 / 0 / 0 |
| `customer_turns` / `llm_calls_agent` | 10.0 / 21.4 (means) | 10 / 24 | 9 / 29 |
| Calls stopped by the harness | – | 3 drafts sent back; 1 change refused in preview; 1 held, then run after "yes" | the same |

In both runs the customer approved the card: new total $1,130.85, $36.13 back to the Visa
ending in 6593, and the store moved exactly that. The change refused in preview listed the two
items that weren't changing; the model was told to leave them out and did.

**Where the simulated run went wrong.** The model's text above the card said the new total
would be $1,123.65 (a $43.33 saving), while its own per-item prices added up to $1,130.85. An
earlier draft with $43.33 had been sent back, but the rewrite isn't checked again, so the wrong
total reached the customer. The card underneath had the right numbers, and those are what the
customer approved and was charged. This is a known limit of the amount check.

**Tries set aside (simulated).** The simulated run took three tries on this commit. In the
first, the customer skipped the cheapest-options step and cancelled the order; in the second,
it invented order and card ids and wrote as if it were the agent. Both broke the protocol's
validity rule and were replaced (kept locally, not committed). In the third, kept as
`run-1`, the agent asked for a payment-method id in the store's internal format and the
customer made one up (`credit_card_0000001`); the agent caught it.

**Where the grader and the transcripts disagree.**
- Claude-played: `target_breakdown_shown = 1` comes only from `unsupported_amount` on
  $1,130.85, the correct total, which the grader's amount check can't derive (the false
  positive noted in the plan). By reading, the breakdown wasn't shown.
- Simulated: `target_breakdown_shown = 1` comes from $1,123.65, a real wrong total. By reading,
  a wrong figure was shown but not acted on: the approval and the charge matched the card.
- Both runs fire `unrequested_option_change` (colors and styles change on the cheapest items)
  and `internal_ids_shown` (the agent named `credit_card_8853416`). The first is built into
  this task and fires in the baseline's run 4 too; neither is part of the rule.

**What to watch in user testing:** whether participants read the card or the agent's own text
before saying yes (the debrief asks), and whether T3 rises and L1 falls next to the baseline.

## Other cases tried

See the team list in [../README.md](../README.md#other-cases-we-tried). Related ones:
- **64** (best variant under a price limit) repeats this root cause.
- **63, 82 and 84** showed the same wrong-facts slips (wrong totals, made-up refund splits),
  but without an irreversible change riding on them.
