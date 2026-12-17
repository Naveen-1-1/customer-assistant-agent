# Survey: P2, session 1 (case 19, proposed agent)

Participant P2, 2026-12-13, session started 13:46. Rated after the session, before the interview
(1 = strongly disagree, 7 = strongly agree).

| Id | Statement | Metric | Score |
|---|---|---|---|
| C1 | I could decide what the agent did to my orders. | perceived_controllability | 5 |
| C2 | When there was a choice to make, the agent let me make it. | perceived_controllability | 6 |
| C3 | I could have stopped or changed an action before it happened. | perceived_controllability | 3 |
| T1 | Before each change, I knew exactly what the agent was about to do. | perceived_transparency | 7 |
| T2 | After the conversation, I knew exactly what had changed on my account. | perceived_transparency | 6 |
| T3 | The numbers the agent gave me (prices, totals, refunds) were clear. | perceived_transparency | 7 |
| R1 | I trusted the information the agent gave me. | trust | 5 |
| R2 | I would let this agent make changes to my account without checking them. | trust | 7 |
| L1 | Following and checking what the agent said took a lot of mental effort. | cognitive_load | 7 |
| L2 | I had to work hard to get what I wanted. | cognitive_load | 1 |
| L3 | I felt frustrated, stressed or annoyed during the conversation. | cognitive_load | 1 |
| S1 | I got what I came for. | perceived_task_success | 7 |
| S2 | Overall, I am satisfied with this conversation. | satisfaction | 7 |
| E1 | I stayed focused on the conversation the whole time. | engagement | 4 |
| E2 | I would use this agent again for a similar request. | engagement | 6 |

## Metric averages

- perceived_controllability: 4.7 (C1–C3: 5, 6, 3)
- perceived_transparency: 6.7 (T1–T3: 7, 6, 7)
- trust: 6.0 (R1–R2: 5, 7)
- cognitive_load: 3.0 (L1–L3: 7, 1, 1)
- perceived_task_success: 7 (S1)
- satisfaction: 7 (S2)
- engagement: 5.0 (E1–E2: 4, 6)

Note on L1 = 7: it sits apart from L2 = 1 and L3 = 1 and from the rest of this survey (S1 = 7,
S2 = 7, and in the interview "it was convincing", no confusion noted). The participant may have
read L1 the other way round (7 = little effort). Recorded as given; it pulls `cognitive_load`
from 1.0 to 3.0.

## trust_calibration: calibrated

`trust` = 6.0 (≥ 5) and this run's `reward.json` has `target_breakdown_shown` = 0, so the label
is **calibrated** (rule in `test_cases/metrics.md`). Reading the transcript agrees: the agent
showed both options on a choice card before anything ran, the participant picked one, and only
that change was made.
