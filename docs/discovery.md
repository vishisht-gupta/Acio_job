# Discovery note: Dellivery NDR Rescue

> Written from the problem statement. Items marked **[verify]** have to be checked against the client brief and the kick-off transcript in the pilot pack.

## 1. Users

| User | What they need |
|---|---|
| **Customer** whose cash-on-delivery parcel failed | Fix it in a minute, in their own language, without a phone call |
| **Ops agent** who calls customers today | Only the cases that need a person, with the reason, and the right to take over any chat |
| **Ops head** | Fewer returns, and an answer to "what happened to this parcel?" without asking anybody |
| **Brand** (2,000 of them) | Fewer returns at ₹150 to ₹200 each, in a tone and with actions that fit the brand |

## 2. Today's process

1. The courier marks a failed delivery with a reason: unreachable, wrong address, "not ordered", refused.
2. Ops call the customer by hand. **[verify: calls per person and day, attempts per parcel]**
3. They type the result into the TMS: new date, new address, or return.
4. If nobody is reached, the parcel goes back to the brand (RTO).

Where it hurts: unanswered calls, the wrong language, typing errors in addresses, two people working on the same parcel, no record of what was promised, and couriers who report "unreachable" without having been there. The agent counts how often customers say so. **[verify: is this in the transcript?]**

## 3. How big is it?

Per 10,000 cash-on-delivery orders: 18 % fail at first, so **1,800 parcels** need help. If half of them go back **[verify]**, that is 900 returns or **₹1.35 to 1.8 lakh**. Every further 10 % of the 1,800 that we save is worth ₹27,000 to ₹36,000. Writing to all of them costs about ₹1,000 (5 WhatsApp messages each, at ₹0.115).

## 4. How we measure success

Half of the failed parcels of the pilot brands go to the agent, half to the ops team as today, chosen by chance. About 1,100 parcels in each half are enough to see a difference of 6 points in the return rate (50 % to 44 %).

| Metric | Definition | Proposed target **[agree with the client]** |
|---|---|---|
| **Return rate after a failed delivery** (main metric) | returned ÷ failed at first, agent half against ops half | 6 points lower |
| **Re-attempt success** | delivered ÷ new attempts we booked | at least as good as after a phone call |
| Rescued | new date, address or payment confirmed in the TMS ÷ contacted | 35 % |
| Reply rate | answered ÷ contacted | 50 % |
| Time to resolve | failed delivery to confirmed in the TMS, median | under 4 hours |
| Wrong writes | TMS changes that ops had to correct ÷ all | under 1 %, each one looked at |
| Cost per rescue | messages and model ÷ rescued | under ₹5 |

**Week 1, every day:** wrong writes and double writes first (compare our timeline with the TMS). Then reply rate per language and reason, how long the "needs a person" list is and how fast it gets shorter, and STOP rate. The return rate itself needs two to three weeks.

## 5. Scope

**In the pilot:** cash-on-delivery parcels, the four reasons, WhatsApp-style web chat in English, Hindi, Hinglish and Tamil. Results: new time, corrected address with pincode check and landmark, online payment, return. One reminder, then one voice call in the browser. STOP. Exactly-once write-back, full timeline, console with takeover, settings per brand.

**Not in the pilot, and why:**

- **Real WhatsApp:** business approval takes weeks. The chat page stands in for it.
- **Real phone calls:** need a provider and checked numbers. The call runs in the browser.
- **Taking payments:** we record the wish, the brand sends its own link.
- **Refunds and discounts:** the agent never promises them and names the brand's support.
- **Prepaid orders, tracking questions:** another problem with other risks.

## 6. Risks

| Risk | What we do |
|---|---|
| **Wrong or double reschedule**, because the TMS loses answers to writes that worked | Nothing is written without a YES to the exact plan. After a lost answer we look at the parcel before we send again |
| The TMS allows 30 calls a minute and fails at random | 25 at most, fair queue, retries, circuit breaker, saved position |
| We misunderstand slang or mixed languages | The customer sees a summary first. In doubt it is not a YES. 92 % of 232 unseen test chats ended right, but they were made up |
| Promises about money | Fixed texts in all languages, plus a filter on everything we send |
| Personal data at a model vendor or in logs | Masked. Messages with an address are never sent to a model |
| Annoying customers | One reminder, one call, nothing at night. STOP ends everything for that number |
| Somebody else changes the address | Both places are shown before the YES, and ops get a mark. **[verify: does the client want a one-time code?]** |

## 7. Questions for the client **[look for answers in the transcript]**

1. How early can a new attempt be, and until when can it be booked? Which time windows do couriers really keep?
2. Who may change an address: anybody with the link, or only the registered number?
3. Does "not ordered" go straight back, or to a fraud check first?
4. Which brands allow online payment, and who sends the link?
5. Which pincodes are not served?
