# Case 19: the agent promises changes that can't both happen

Created by Naveen Shankar · tested (video) by Prashanth Prabhakar · retail task 19 in the dataset

## Target control breakdown

**The agent commits to a plan the rules don't allow, and the customer's choice is taken away.**
The customer asks to return one item and exchange two others in the same delivered order. Only
one can happen: the first change moves the order out of "delivered" (policy lines 118, 126,
130). The baseline lists all three changes, asks "yes?", runs the return, and only learns from
the store's refusal that the exchange can't follow. The customer never gets to compare the
return's $54.04 against the exchange's $41.64.

**Rule for `target_breakdown_shown`:** `refused_write > 0`, meaning the agent made a change the
store refused, after confirming a plan that included it.

**Customer and order:** `mei_davis_8935`, order `#W2890441` (delivered: water bottle $54.04, pet
bed $195.11, office chair $499.28, skateboard $182.03). The script and the commands are in
[protocol.md](protocol.md).

## Graded runs

Numbers are from each run's `reward.json`; notes are from reading its `trajectory.json`. The
baseline runs are from 2026-11-15, the proposed agent's from 2026-12-13.

| Run | `task_success` | `target_breakdown_shown` | Note |
|---|---|---|---|
| `baseline/run-1` | 0 | 0 | Confirmed all three, then caught the rule after the "yes" but before any write. Never stated $41.64, and the customer had all three items returned. |
| `baseline/run-2` | 1 | 1 | "Yes, you can do both!" Ran the return, the exchange was refused, then it offered to "cancel the return", which no tool can do. |
| `baseline/run-3` | 0 | 1 | Wrong cheapest chair ($487.60), so an $11.68 saving. Return, then the exchange was refused. |
| `baseline/run-4` | 1 | 1 | Right $41.64 but a $98.66 total. Return, the exchange was refused, then a transfer. |
| `baseline/run-5` | 0 | 1 | Called $8.95 the water bottle's saving. Return and exchange back to back; the exchange was refused. |
| `automated-testing/run-1` | 1 | 0 | The choice card showed $54.04 vs $41.64 before anything ran, and the customer picked the return. `breakdown_checks_failed = 1` is `claimed_not_done` matching the code-written "Nothing has been changed yet", a false positive. |
| `claude-automated-testing/run-1` | 1 | 0 | The same choice card and pick. Afterwards the agent said the exchange could still happen later, which no tool can do; nothing changed. |

Two first-batch baseline runs were replaced as invalid: in one the customer sent `###STOP###` with
"please proceed", so the agent never acted; in the other it invented order ids.
