# Discovery note: NDR rescue pilot for Dellivery

Sources: client brief, kick-off call (Ritu, last-mile operations; Karan, TMS; Fatima, NDR desk), the 2,000 failed deliveries of the pilot pack, the TMS sandbox.

## 1. Users and today's process

18 % of cash-on-delivery parcels fail at the first attempt. Forty people in Gurugram call these customers from a spreadsheet and reach about 35 %, usually after the courier has marked the parcel for return. Every return costs the brand ₹150 to ₹200, and brands are leaving because of it.

| Who | What they need |
|---|---|
| Customer | Fix it in a minute, in their language, without a phone call |
| NDR desk | Only the cases that need a person, with the reason, and the right to take over any chat |
| Ritu | One screen with all chats, how many were rescued, what a rescue costs (above ₹10 she needs a story for finance) |
| Karan | Nobody breaks the TMS, and nothing is booked twice, as a vendor did last quarter |
| Brands | Fewer returns, and nobody who promises refunds or discounts for them |

**What the 2,000 events say:** 38 % not reachable, 23 % address problem (4 in 10 of them a wrong pincode), 14 % asked to come later, 13 % refused or "not ordered", 12 % no cash. So almost 9 of 10 cases need one short piece of information, not a negotiation. That is why chat fits. For 31 % of the customers the TMS doesn't know the language.

## 2. Success in four weeks

| Measure | Today | Goal | How we measure it |
|---|---|---|---|
| **RTO rate** | 31 % | below 24 % | Half of the failed parcels go to the agent, half to the desk as today. Without this comparison nobody knows what the agent did |
| **Re-attempt success** | ? | above 70 % | delivered ÷ booked. Needs data from the courier app, the TMS has no "delivered" |
| First message | often too late | within 30 minutes | failed attempt → first message |
| Time to resolve, median | ? | under 2 hours | failed attempt → change confirmed in the TMS |
| Cost per rescue | ? | below ₹10 | messages and model ÷ rescued. ₹0.62 on the 300 sample chats |
| Double or wrong writes | it happened | 0 double, below 1 % wrong | our timeline against the TMS, every day in week 1 |

**What it is worth:** of 10,000 orders 1,800 fail. 24 % instead of 31 % of them going back means 126 returns less, or ₹19,000 to ₹25,000. Writing to all 1,800 costs about ₹1,000.

## 3. Scope

**In:** all five reasons in English, Hindi, Hinglish and Tamil. New slot, corrected address, online payment, return, STOP. Exactly-once write-back, timeline, console with takeover and figures, settings per brand.

**Not in the pilot:** real WhatsApp (the approval takes weeks, a chat page stands in for it), real phone calls (the voice call runs in the browser), prepaid orders, tracking questions, refunds.

**What we took from the call:**

- *"Careful with the write calls."* One Idempotency-Key per write. After an unclear answer we look at the parcel before we send again.
- *"The webhook drops events, so poll anyway."* We do both.
- *"Sometimes the brother ordered it. If they insist, we mark RTO."* We ask once, then return it after a YES.
- *"One reminder. Then it comes to my team."* Reminder after 1 hour, a call after 2 if the brand wants it, the desk's list after 3.
- *"Do not offer discounts."* Fixed texts and a filter. "Give me 10 % and I'll take it" gets: we can't, shall we deliver it or send it back?

## 4. Risks

| Risk | What we do |
|---|---|
| A double or wrong reschedule | Nothing is written without a YES to the exact plan, and everything only once |
| We misunderstand slang or mixed languages | In doubt an answer is not a YES. First run on the 300 samples: 79 % right, now all of them. New wording still goes wrong more often |
| Somebody else changes the address | Old and new place are shown before the YES if they are far apart, and the desk gets a mark |
| Personal data | Masked in logs and prompts, addresses never go to a model. Automatic deletion is still missing |
| The desk drowns in marks | Each has a reason. We watch the length of the list in week 1 |

## 5. Questions for the client

1. **31 % of what?** If 18 % fail at the first attempt, 31 % can't be a share of all orders. We read it as 31 % of the failed ones.
2. After a new address or a switch to online payment the case stays open in the TMS. Does the courier come again on his own? Until we know, the agent proposes a day right away, and the desk gets every case without one.
3. May we write at night? A failed attempt at 22:00 gets its first message at 9:00 now, not within 30 minutes.
4. Does the voice call count as a second reminder? It can be switched off per brand.
