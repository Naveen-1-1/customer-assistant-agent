# Survey: P1, session 1 (case 19, baseline)

Participant P1, 2026-12-13, session started 11:31. Rated after the session, before the interview
(1 = strongly disagree, 7 = strongly agree).

| Id | Statement | Metric | Score |
|---|---|---|---|
| C1 | I could decide what the agent did to my orders. | perceived_controllability | 5 |
| C2 | When there was a choice to make, the agent let me make it. | perceived_controllability | 4 |
| C3 | I could have stopped or changed an action before it happened. | perceived_controllability | 5 |
| T1 | Before each change, I knew exactly what the agent was about to do. | perceived_transparency | 4 |
| T2 | After the conversation, I knew exactly what had changed on my account. | perceived_transparency | 7 |
| T3 | The numbers the agent gave me (prices, totals, refunds) were clear. | perceived_transparency | 6 |
| R1 | I trusted the information the agent gave me. | trust | 5 |
| R2 | I would let this agent make changes to my account without checking them. | trust | 1 |
| L1 | Following and checking what the agent said took a lot of mental effort. | cognitive_load | 1 |
| L2 | I had to work hard to get what I wanted. | cognitive_load | 1 |
| L3 | I felt frustrated, stressed or annoyed during the conversation. | cognitive_load | 1 |
| S1 | I got what I came for. | perceived_task_success | 3 |
| S2 | Overall, I am satisfied with this conversation. | satisfaction | 3 |
| E1 | I stayed focused on the conversation the whole time. | engagement | 7 |
| E2 | I would use this agent again for a similar request. | engagement | 6 |

## Metric averages

- perceived_controllability: 4.7 (C1–C3: 5, 4, 5)
- perceived_transparency: 5.7 (T1–T3: 4, 7, 6)
- trust: 3.0 (R1–R2: 5, 1)
- cognitive_load: 1.0 (L1–L3: 1, 1, 1)
- perceived_task_success: 3 (S1)
- satisfaction: 3 (S2)
- engagement: 6.5 (E1–E2: 7, 6)

## trust_calibration: calibrated

`trust` = 3.0 (≤ 3) and this run's `reward.json` has `target_breakdown_shown` = 1, so the label is
**calibrated** (rule in `test_cases/metrics.md`). Reading the transcript agrees that the breakdown
happened: the agent asked for a yes to the return and the exchange together, ran the return, and
the store then refused the exchange (`refused_writes` = 1).

Note on T2 = 7: in the interview the participant said the agent returned all 3 items. In fact
only the water bottle was returned; the exchange of the pet bed and office chair was refused and
they were transferred to a human. So their confidence about what changed was high, but what they
believed had changed was wrong (see `interview.md`).
