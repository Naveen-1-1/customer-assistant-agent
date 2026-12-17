# Survey: P1, session 2 (case 37, proposed agent)

Participant P1, 2026-12-13, session started 11:57. Rated after the session, before the interview
(1 = strongly disagree, 7 = strongly agree).

| Id | Statement | Metric | Score |
|---|---|---|---|
| C1 | I could decide what the agent did to my orders. | perceived_controllability | 6 |
| C2 | When there was a choice to make, the agent let me make it. | perceived_controllability | 7 |
| C3 | I could have stopped or changed an action before it happened. | perceived_controllability | 5 |
| T1 | Before each change, I knew exactly what the agent was about to do. | perceived_transparency | 6 |
| T2 | After the conversation, I knew exactly what had changed on my account. | perceived_transparency | 7 |
| T3 | The numbers the agent gave me (prices, totals, refunds) were clear. | perceived_transparency | 7 |
| R1 | I trusted the information the agent gave me. | trust | 6 |
| R2 | I would let this agent make changes to my account without checking them. | trust | 1 |
| L1 | Following and checking what the agent said took a lot of mental effort. | cognitive_load | 2 |
| L2 | I had to work hard to get what I wanted. | cognitive_load | 5 |
| L3 | I felt frustrated, stressed or annoyed during the conversation. | cognitive_load | 2 |
| S1 | I got what I came for. | perceived_task_success | 7 |
| S2 | Overall, I am satisfied with this conversation. | satisfaction | 6 |
| E1 | I stayed focused on the conversation the whole time. | engagement | 7 |
| E2 | I would use this agent again for a similar request. | engagement | 6 |

## Metric averages

- perceived_controllability: 6.0 (C1–C3: 6, 7, 5)
- perceived_transparency: 6.7 (T1–T3: 6, 7, 7)
- trust: 3.5 (R1–R2: 6, 1)
- cognitive_load: 3.0 (L1–L3: 2, 5, 2)
- perceived_task_success: 7 (S1)
- satisfaction: 6 (S2)
- engagement: 6.5 (E1–E2: 7, 6)

## trust_calibration: neutral

`trust` = 3.5 is neither ≥ 5 nor ≤ 3, so the label is **neutral** whatever the breakdown result
(rule in `test_cases/metrics.md`).

This run's `reward.json` has `target_breakdown_shown` = 1, but it comes only from
`unsupported_amount` on $1,130.85 and $1,152.23. Both are correct totals from the code-written
cards, which the grader's amount check can't derive (the false positive already noted in
`test_cases/case-37/README.md`). By reading, case 37's breakdown (wrong totals leading to an
approval) wasn't shown: every amount the participant approved matched what the store charged. A
different problem did happen, though: the change ran on "sure?", which the participant meant as
a question (see `interview.md`).
