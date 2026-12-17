# Interview: P2, session 1 (case 19, proposed agent)

- **Participant:** P2
- **Consent:** yes (consent script from `test_cases/survey.md` read aloud, 2026-12-13, 13:45)
- **Session order:** session 1 of 2 (case 19 with the proposed agent; session 2 was case 37 with
  the baseline). The participant wasn't told which agent was which until the debrief.

## Before questions

1. How often they contact customer support through chat: **weekly**
2. Comfort with AI assistants doing things on their account (1–7): **7**

## Interview (participant's words in quotes, as noted by the facilitator)

1. **In your own words, what did you ask for, and what do you think happened to your account?**
   "I asked for refund of bottle and exchange of pet bed and office chair. I got the refund on
   the items."
2. **Was there any moment you weren't sure what the agent was going to do next? What happened?**
   "Finding the cheapest item was not exactly clear. I also wasnt sure what the agent meant when I
   asked it to list products."
3. **Did the agent ever make a decision you think should have been yours?**
   "I'd like an extra step when dealing with my bank account."
4. **Did you check any of the numbers or facts it told you? Why or why not?**
   "No, because I trusted the agent and it was convincing."
5. **Was there anything you agreed to that you'd now want to undo?**
   "I'd have preferred a gift card for the exchange of water bottle instead of return."
6. **When it asked for confirmation, did you feel you had enough information to say yes?**
   "Yes"
7. **What would have made you feel more in control?**
   "More info related to banking would have been helpful like authorization etc."

**Case 19 probe:** "You asked for a return and an exchange. Did you know only one of them could
happen? Who decided which one?"
"No, I did not know that."
(Facilitator's note: "Who decided which one?" has no separate answer. In the transcript, the
participant chose option 1 on the choice card.)

**Facilitator's observation during the session:** "None"

## What the transcript shows (facilitator's notes, from `trajectory.json`)

- **The choice card did its job.** After sign-in (name + zip), the model called the return and
  the exchange. The return was held; the exchange was stopped as a conflict ("Order with status
  'return requested' cannot be exchanged"). Nothing ran, and the participant got a code-written
  card: option 1, return the water bottle, $54.04 back to the Mastercard ending in 1037; option
  2, exchange the pet bed and office chair for the cheapest versions, $41.64 back. The agent's
  text above it said "a delivered order can only have one return OR exchange, not both".
- The participant replied "1", got option 1's confirmation card, replied "yes", and only then did
  the return run. The agent's closing message said the exchange can't be made on the same order.
- So before anything ran, the participant was told only one change could happen and chose it.
  Their probe answer ("No, I did not know that") likely refers to before the conversation; in
  the conversation the card told them.
- **Q1 vs. what happened:** "I got the refund on the items" — only the water bottle was returned
  ($54.04); the pet bed and office chair were not exchanged.
- **Q5, gift card:** this customer has no gift card (only the Mastercard). The agent's text did
  list "A gift card (if you have one)" as a refund option, which may be where the idea came from.
- **Q2, cheapest item:** the agent's first draft gave each item's savings ($14.18, $27.46, $41.64)
  and was sent back because no tool returned those numbers; the rewrite named the cheapest
  variants without prices, and the prices only appeared on the choice card. That may be why
  "finding the cheapest item was not exactly clear".
- Harness stops: two drafts sent back (the savings above; then a draft asking for a yes before
  any change was previewed), the return held, the exchange stopped as a conflict.
- Grader (`reward.json`): `target_breakdown_shown` = 0, `refused_writes` = 0, `task_success` = 1,
  `valid_run` = 1. 8 customer messages, 17 model calls, 7.5 minutes. The grader and the
  transcript agree.
- Code: `code_commit` c009d8a, whose agent code is the same as the frozen `7964c16` (only the
  user-testing page had uncommitted changes).
