# Architecture: Dellivery NDR Rescue

A cash-on-delivery parcel could not be delivered. This service writes to the customer on a WhatsApp-style chat, in their language, agrees on a fix, writes the fix to Dellivery's TMS, and shows every step to the ops team.

Everything is built around three rules:

1. **Rules decide, the model only helps to read.** No language model chooses an action, writes to a customer or triggers a TMS write.
2. **Nothing is written without a YES to a summary.** And a YES only counts for the summary the customer saw last.
3. **Every decision reaches the TMS exactly once**, even when the TMS loses its own answers.

Contents: [1 System](#1-the-system) · [2 One parcel](#2-one-parcel-from-start-to-finish) · [3 The agent](#3-the-agent) · [4 Exactly-once writes](#4-writing-to-the-tms-exactly-once) · [5 TMS client](#5-the-tms-client) · [6 Data](#6-data-model) · [7 Safety](#7-safety-and-privacy) · [8 Running until 31 January](#8-running-on-free-hosting-until-31-january) · [9 What if](#9-what-happens-if) · [10 Evidence](#10-how-we-know-it-works) · [11 Trade-offs](#11-trade-offs) · [12 AI](#12-where-ai-is-used-and-where-it-is-not) · [13 Open points](#13-open-points)

---

## 1. The system

One FastAPI process, one Postgres database, one background thread.

```mermaid
flowchart TB
    WHO["<b>Customer chat</b> /c/token<br/><b>Test hooks</b> /api/eval<br/><b>Ops console</b> /console"] --> AG
    subgraph APP["One FastAPI service, one Postgres database"]
        AG["<b>Agent</b><br/>state machine, fixed texts in 4 languages"]
        RU["<b>Rules</b><br/>read every message"]
        LLM["<b>LLM</b>, optional<br/>reads unclear messages only"]
        OB["<b>Outbox</b><br/>claim, send, look, confirm"]
        IN["<b>Ingest</b><br/>one chat per NDR event"]
        SC["<b>Scheduler</b><br/>sleeps until something is due"]
        CL["<b>TMS client</b><br/>rate limit, retries, circuit breaker"]
        AG --> RU
        RU -. "personal data masked" .-> LLM
        IN -- "first message" --> AG
        AG -- "customer said YES" --> OB
        SC -. "reminder, voice call" .-> AG
        SC -. "unfinished writes" .-> OB
        SC -. "poll every 15 minutes" .-> IN
        OB --> CL
        IN --> CL
    end
    CL <--> TMS[("<b>Dellivery TMS</b><br/>30 calls a minute, random 500s, lost answers")]
    TMS -. "webhook: ndr.created" .-> IN
```

| Part | File | Job |
|---|---|---|
| Ingest | `app/jobs.py`, `app/api/webhooks.py` | New NDR events in, by webhook and by polling. A unique key makes sure one event opens one chat |
| Agent | `app/agent/orchestrator.py`, `days.py` | What to ask, what to do, when to stop. Which days we can offer |
| Rules | `app/agent/rules.py` with `words.py`, `when.py`, `address.py` | Read a message: what do they want, which day, which address, is it a YES? The word lists for 4 languages are in `lexicon.py` |
| Pincodes | `app/agent/pincode.py`, `data/pincodes.txt` | Do we deliver there, does it exist, is it far from the old address |
| LLM helper | `app/agent/nlu.py` | Second reader for messages the rules can't read |
| Outbox | `app/outbox.py` | Exactly-once writes |
| TMS client and adapter | `app/tms/` | Limits and retries. `adapter.py` is the only file that knows TMS paths and field names |
| Demo TMS | `app/tms/demo.py`, `mock_tms/` | Optional: our mock, inside the live app, for the key `demo` only. The whole flow can be tried even while the sandbox is down |
| Console, chat, voice call, test hooks | `app/api/`, `app/static/` | Thin. All of them use the same agent |

The test hooks and the live chat call the same function, `orchestrator.handle_inbound()`. What the tests see is what customers get.

---

## 2. One parcel, from start to finish

The difficult case: the TMS does the reschedule, but its answer never arrives.

```mermaid
sequenceDiagram
    participant C as Customer
    participant A as Agent
    participant D as Database
    participant T as TMS
    T->>A: NDR event: customer unreachable
    A->>C: When should we deliver it again?
    C->>A: kal shaam ko bhej do
    A->>C: Please check: Thu, 24 Dec, evening. Reply YES
    C->>A: haan
    A->>D: decision + wanted write, one transaction
    A->>D: claim the write, count the send
    A->>T: POST reschedule, Idempotency-Key
    T--xA: 504, the answer is lost
    Note over A,T: wait 2 seconds, then look
    A->>T: GET shipment
    T->>A: it shows Thu, 24 Dec, evening
    A->>D: confirmed, not sent again
    A->>C: Done
```

---

## 3. The agent

### States

```mermaid
stateDiagram-v2
    [*] --> AWAITING_REPLY: first message sent
    AWAITING_REPLY --> COLLECTING: customer answers
    COLLECTING --> CONFIRMING: everything known, plan shown
    CONFIRMING --> COLLECTING: customer changes something
    CONFIRMING --> WRITING_BACK: YES to the plan shown last
    WRITING_BACK --> RESOLVED: TMS confirmed
    WRITING_BACK --> RTO_CONFIRMED: TMS confirmed the return
    RESOLVED --> COLLECTING: the day is still open, or a new decision
    AWAITING_REPLY --> CLOSED_NO_REPLY: one reminder, one call, then silence
    COLLECTING --> CLOSED_ABUSE: only insults, polite close
    AWAITING_REPLY --> SUPERSEDED: next failed attempt, new chat
    COLLECTING --> OPTED_OUT: STOP, from any state
```

`CLOSED_NO_REPLY` puts the chat on the list of the NDR desk: one reminder, then it is theirs. Closed chats (no reply, abuse, superseded) open again if the customer writes something useful. Human takeover is a separate switch, `mode`: while a person has the chat the agent is silent, except for STOP. After a STOP the agent never writes again, and the TMS gets the opt-out for every open parcel of this customer. What was agreed before stays agreed, and still counts as a rescue.

### One playbook per failure reason

| Reason in the TMS | First question | Written to the TMS |
|---|---|---|
| `CUSTOMER_NOT_REACHABLE` | When should we come again? | re-attempt |
| `FUTURE_DELIVERY_REQUESTED` | You asked for a later day. Which one? | re-attempt |
| `ADDRESS_ISSUE` | House number, landmark, pincode? | address, then the re-attempt |
| `COD_NOT_READY` | Pay online, or another day? | payment mode, then the re-attempt. The TMS makes the payment link, the agent passes it on |
| `CUSTOMER_REFUSED`, remark "not ordered" | Did you or someone at home order it? | RTO, or re-attempt |
| `CUSTOMER_REFUSED` | What went wrong? | RTO, or re-attempt |

**One YES, one thing.** The plan contains what the customer talked about, and nothing else. A new address is written after the YES to the address. Then the agent asks "How about tomorrow evening?", and only another YES books that. If the customer names address and day in one message, one YES is enough for both. Whoever doesn't answer the question about the day lands on the desk's list after 2 hours, because in the TMS such a case stays open.

**Short chats win.** Every extra question loses customers, so what we can propose, we don't ask. "Tomorrow" is enough: the agent proposes the brand's usual time and says how to change it. If they turn a proposal down, we ask instead.

**Days we can offer:** today to 3 days ahead, never a Sunday, and today only while a time of day is left. A Sunday becomes the Monday after it, or the Saturday before if Monday is too far away. The agent says so, and the customer has to agree.

**Some things only a person can solve.** "I already got it", "nobody came", "I paid already", "the box was open", "connect me to someone": the agent says that it has told the team, and the chat gets a yellow mark with the reason in the console. "I already got it" also stops the agent, because the parcel must not be booked again.

### The harness around one message

```
message
  → rules read it (always)
  → LLM reads it, only if the rules are unsure, and not if they see an address, STOP or an insult
  → STOP and insults first
  → short answers to questions (amount, who are you, when, which address, refunds)
  → what do they want?  deliver / return / other address / pay online / not now
  → check what they gave us (day possible? pincode served?)
  → YES? only if plan_id(now) == plan_id(shown to the customer)
  → otherwise ask the next missing thing, or show the plan
```

- **`plan_id`** is a hash of what the customer says YES to: day, time, address, payment, return. "Yes, but in the evening" changes the plan, so the agent shows the new one first. A YES two days later to "tomorrow" doesn't count either. Notes for the courier are not part of it: "yes, and please call me first" is a YES.
- **After one message we can't use** the agent says so. After the second it asks a person to look and stops insisting: it proposes a time, or tries the address on file.
- **No question comes for ever.** Whoever answers "which address?" twice with "tomorrow evening" gets a plan with the address on file, and ops get a mark. A pincode that never comes is taken from the file too. The customer sees both before the YES.
- **Limits on the model:** at most 4 calls per chat, two models in order, a rest period after an error or a 429, 6 seconds per call. Without any model the agent still works.
- **The model can't confirm,** whatever word it uses. Only a YES that the rules found counts.

### Which day do they mean?

Hindi and Tamil customers write English words in their own letters: "संडे मॉर्निंग", "சண்டே மார்னிங்". Voice typing does the same. One table (`OTHER_LETTERS` in `lexicon.py`) reads them as the English word, so every English phrase works in all three alphabets. Hours in words ("gyarah baje", "பத்து மணிக்கு") become digits.

Many messages name two days, and only one of them is wanted:

| Message | Wanted | Rule |
|---|---|---|
| "I'm away until Sunday, please come on Tuesday" | Tuesday | A day they name beats a day we worked out |
| "I have an exam tomorrow, send it on Saturday" | Saturday | The day next to "send it" or "come" |
| "Kal mat bhejna, kal shaadi hai. Monday subah" | Monday | A day they turned down stays turned down |

### What is a YES?

A YES starts a TMS write, so this is the strictest rule in the project: **in doubt it is not a YES, and we ask again.**

| | Counts | Doesn't count |
|---|---|---|
| A clear word at the start | "yes, I'll be home", "haan bhej do", "ஆமாம் சரி" | "yes what do you want", "haan ruko", "yes but my address is different" |
| A weak word | "fine", "sahi hai", if nothing else is in the message | "good for nothing service", "are you sure", "I'm done with you" |
| A condition or a question | | "ok let me check with my wife", "ok if you come before 10", "is this correct?" |
| The same wish again | "I said cancel it", "send it", if it fits the plan | |

### Is it an address?

In an address chat people also complain. "Nobody came to my **house**" has a street word in it, but it is no address. A text only counts if it leads to a door: a number, two names, or a name with a street word, and no words that people use for talking. Pieces are collected ("Flat 9A", then the street, then the pincode), and corrections change only their part ("210, not 201"). A map link gets the answer that we need the address in words.

A new **pincode** has to pass three questions:

1. **Do we deliver there?** Only the TMS knows (`GET /v1/pincodes/…`), and it refuses an address with any other pincode. We ask before the customer says YES, not after.
2. **Does it exist?** `data/pincodes.txt` has all 19,586 pincodes of India Post. This tells a typo ("that doesn't look right") from an area that isn't served ("we can't deliver there yet"), and it has to do when the TMS is down.
3. **Is it far from the old one?** If the first three digits (the sorting district) differ, the plan shows both places, and ops get a mark after the YES.

Five digits instead of six are noticed too, and the rest of the address is kept while the agent asks for the right number.

### The voice call

A customer who answers neither the first message nor the reminder is called once, if the brand wants that. **The chat page rings** (`app/static/call.js`), reads the open question out in the customer's language and listens. The words go through the same `handle_inbound()` as a typed message, so the same rules, the same YES and the same outbox apply. The customer can also type or tap. The browser does the speaking and the listening.

No real phone is dialled, on purpose: we don't know whom the phone numbers in the sandbox belong to. For real calls, a phone provider replaces `ring()` in the orchestrator and the browser's voice. Nothing behind it changes.

---

## 4. Writing to the TMS exactly once

"We send it, the TMS does it, and the answer never arrives." Sending again would reschedule twice. Giving up would leave the customer waiting. `app/outbox.py` solves it in four steps.

**1. Store before sending.** The YES stores the decision and the wanted writes in one transaction. A crash after that loses nothing.

**2. Claim before sending.** One `UPDATE … WHERE status = 'pending' OR the old claim has run out` decides which worker may send. The send is counted *before* it goes out, in a second `UPDATE` that also checks that the claim is still ours. Two workers can't send the same write, even if one was paused for minutes.

**3. No clear answer? Wait a moment, then look.** `adapter.is_applied()` compares the shipment with what we wanted:

| The shipment… | Meaning | We |
|---|---|---|
| shows what we asked for | it worked, only the answer was lost | confirm, send nothing |
| doesn't show it | it probably didn't happen | send again with the **same** Idempotency-Key. 5 sends at most, then a person |

Two nets, on purpose. The TMS does nothing for a key that it knows already (tried on 25 December: same key, same answer, one entry in the timeline; new key, two entries). Looking first saves the second call, and it would protect us from a TMS that ignores keys. Our mock does ignore them, so the tests prove the harder case. The limit of 5 is for a shipment that never changes: the sandbox sits behind a CDN, and an old copy would look like "nothing happened" for ever.

**4. The newest decision wins.** A write that is still waiting is dropped when the customer decides something newer, and so is one whose worker died. Writes for one parcel never overlap. An address goes out before the new date that needs it, and a change of the payment goes last: if the TMS refuses it, the new date is booked anyway and a person sorts out the payment. An opt-out waits for everything that was agreed before it, because after it the TMS refuses all writes (409).

If the TMS already shows what the customer wants, for example because the same slot was agreed in an earlier chat, nothing is written at all.

**A refusal is an answer.** The TMS explains a 4xx with a code (`SUNDAY`, `BAD_DATE`, `NOT_SERVICEABLE`, `OPTED_OUT`). Sending the same thing again won't help, so a person gets the chat, with the code.

**What this can't promise:** a TMS that ignores idempotency keys *and* never shows a write in the shipment could receive up to 5 copies. Dellivery's does neither. `scripts/tms_doctor.py --write` checks that again at any time.

---

## 5. The TMS client

| Problem | Answer |
|---|---|
| 30 requests a minute per key | At most 25 in any minute, first come first served. The first half goes at once, the rest is spread out, so nobody stands still for a whole minute after a burst. We leave 5 for others with the same key. If several chats together need more than 25 a minute, somebody has to wait: 73 seconds at worst in the rehearsal, where 4 customers at once answer instantly |
| 429 | Everybody with this key waits as long as the server says |
| Random 500s, timeouts | Reads: retries with exponential backoff and jitter. Writes: never retried here, only by the outbox |
| TMS down | Circuit breaker: after 8 failures in a row, 20 seconds of silence, then one try |
| Pagination, 50 a page | New events are added at the end of the list, so we read it from the last page backwards. Page numbers can't be saved for the next time: closed events leave the list, and the others move up |
| The webhook drops events | We poll as well. One event that we know is no reason to stop reading, because the webhook may have brought it and dropped the one before. 50 in a row are |
| Few calls to spend | A reschedule costs 3 calls, an address with a day 5. The shipment read at the start of the chat, or returned by a write, is used again |
| Thin docs | Every call was tried by hand first. What we learned is in `adapter.py`, and the mock behaves the same way, down to the error codes |

---

## 6. Data model

```mermaid
erDiagram
    shipments ||--o{ ndr_events : "failed attempts"
    shipments ||--o{ conversations : ""
    shipments ||--o{ timeline_events : "everything that happened"
    conversations ||--o{ messages : ""
    conversations ||--o{ outcomes : "decisions, versioned"
    outcomes ||--o{ tms_outbox : "writes"
    conversations ||--o{ llm_calls : "tokens, cost"
    brands ||--o{ conversations : "tone, allowed actions"
```

| Table | Worth knowing |
|---|---|
| `shipments` | Key is `tenant:awb`. The same AWB exists in every sandbox account, and the graders bring their own |
| `conversations` | `state`, `mode`, `slots` (what we know), `version` (a changed decision), `dedupe_key` UNIQUE (one event, one chat), `send_after` (first message waits for the morning), `desk_at` (no day agreed: hand it over then), `attention_reason` (why a person should look), `call_at` and `call_status` (the voice call) |
| `tms_outbox` | `idempotency_key` UNIQUE, `status`, `locked_until` (the claim), `sends`, `last_error` |
| `opt_outs` | Hash of the phone number, per TMS account. The TMS knows opt-outs per parcel, we keep them per person |
| `timeline_events` | Only ever added to. It says *that* the customer sent an address, never which one |
| `tms_calls`, `llm_calls` | Every call with status, time and cost |

The idempotency key is `sha256(tenant, awb, conversation, version, action, payload)`. The same decision always gives the same key; a changed decision gets a new version and so a new key.

---

## 7. Safety and privacy

| Risk | What stops it |
|---|---|
| A promise of money back | Fixed texts, checked by a test in all 4 languages, plus a filter on everything the agent sends |
| Writing to someone who said STOP | STOP is read before anything else, in many forms and all 4 languages. It ends all open chats of that customer. The opt-out list is checked before every single message |
| Personal data in LLM prompts | The customer's name, phones, emails, order numbers, house numbers and long numbers are replaced by tokens. Messages in which the rules see an address, and all answers to our address questions, are not sent at all |
| Personal data in logs | Masked in every line, stack traces included. We log route patterns, not URLs. Database errors hide their values |
| Prompt injection | The model has no tools and returns three fields that are checked. The worst case is a wrong proposal, which the customer sees before anything happens |
| Someone sends us fake NDR events | A webhook call is only a doorbell: we take the AWB from it and read the event from the TMS. The TMS sends no signature, so the address contains a secret |
| Wrong region in a new address | The customer sees both places before the YES, and ops get a mark |
| Asking which address we have | The agent names only district and pincode. Anybody could have opened the chat link |
| Messages or calls at night | We only write first, and only call, between 9:00 and 21:00 India time |
| Calling strangers | The voice call stays in the browser, see [section 3](#the-voice-call) |

**Where personal data is:** `shipments`, `ndr_events`, `messages`, and the agreed address in `conversations.slots`, `outcomes` and `tms_outbox`, because we need it for the write. TMS keys are encrypted. There is no automatic deletion yet; a real pilot needs one.

---

## 8. Running on free hosting until 31 January

| Limit | What it means | Design |
|---|---|---|
| **Neon free: 100 compute hours a month**, about 400 hours of a small database. It sleeps after 5 minutes without a query and is stopped when the hours are used up | A scheduler that checks the database every 15 seconds keeps it awake all day. The live link would die after about 17 days | The scheduler works out when the next thing is due and sleeps until then (6 hours at most). A new message wakes it. `/healthz` doesn't touch the database. Open pages stop asking when nobody is looking. Idle cost: about 10 hours a month |
| **Render free: sleeps after 15 minutes without a visit**, about a minute to wake | The first test call could time out | An uptime monitor calls `/healthz` every 5 minutes. One service all month fits into the 750 free hours |
| **Groq free: 100 requests a day per model** (December 2026) | Gone after a few test runs if every message used it | The model only reads what the rules can't |

Limits checked on 23 December 2026: [Neon](https://neon.com/faqs/free-plan-limits-and-quotas), [Render](https://render.com/docs/free), [Groq](https://console.groq.com/docs/rate-limits).

---

## 9. What happens if…

| …this happens | Then | Test |
|---|---|---|
| the answer to a write is lost | found by reading the shipment, sent once | `test_lost_answer_is_found_by_reading_the_shipment` |
| two workers pick up the same write | one wins the claim | `test_second_worker_arrives_during_a_slow_write` |
| the server crashes right after sending | the next worker looks first | `test_crash_after_the_write_landed_does_not_send_again` |
| the TMS shows an old copy of the shipment | 5 sends with one key, then a person | `test_tms_that_shows_an_old_copy` |
| the TMS is down when the customer says YES | "we're updating the courier", finished later, "Done" once | `test_outage_the_customer_hears_twice_not_more` |
| the TMS refuses the write | a person takes over, the customer is told | `test_refused_write_goes_to_a_person_and_can_come_back` |
| the customer says STOP while a booking is still waiting | the booking goes out first, then the opt-out | `test_stop_waits_for_what_was_agreed_before` |
| they said STOP somewhere else before | the TMS knows it, we stay silent | `test_the_tms_knows_about_a_stop_that_we_never_heard` |
| "come on Sunday" | "no deliveries on Sundays", and a proposal for the day after or before | `test_never_on_a_sunday` |
| the address is fixed, but nobody answers "how about tomorrow?" | the desk gets the parcel after 2 hours | `test_no_day_agreed_goes_to_the_desk` |
| "give me a discount and I'll take it" | we can't. Deliver it or send it back? | `test_discount_or_i_do_not_take_it` |
| the same slot is agreed in two chats | written once | `test_same_slot_agreed_in_two_chats_is_written_once` |
| an old write is still waiting when the customer decides again | the old one is dropped | `test_newest_decision_wins` |
| that old write belongs to a worker that died | dropped too, it can't arrive last | `test_new_decision_while_the_old_one_is_being_sent` |
| the TMS can't change the payment | the new date is booked, a person does the rest | `test_new_date_is_booked_even_if_the_payment_cannot_be_changed` |
| "yes, but in the evening" | new plan first, no write yet | `test_yes_with_a_change_shows_the_new_plan_first` |
| "ok let me check with my wife" | not a yes | `test_this_is_not_a_yes` |
| a complaint instead of an address | "reported to our team", not stored as the address | `test_complaint_in_an_address_chat` |
| the customer never sends the address | asked twice, then the one on file, and ops get a mark | `test_we_do_not_ask_for_the_address_for_ever` |
| "don't write to me again, just send it back" | silence, and ops get a mark for the return | `test_stop_and_send_it_back` |
| the customer already has the parcel | nothing is booked, a person looks | `test_already_received` |
| nobody picks up the call | "missed" after 45 seconds, no second call | `test_nobody_picks_up` |
| the webhook delivers an event twice | one chat, one message | `test_the_same_event_twice_at_the_same_moment` |
| the webhook drops an event | the next poll finds it, also between two that arrived | `test_what_the_webhook_drops_the_poll_finds` |
| the LLM is slow, broken or used up | next model, then rules only | `test_busy_model_is_rested_and_the_next_one_is_used` |
| the sandbox is gone when somebody opens the live link | demo parcels work, with the same client and outbox. Chats with a sandbox key get a clear error | `test_only_the_key_demo_goes_to_the_demo_tms` |
| two people try the same demo parcel, one after the other | the second one finds it as new, also after a STOP | `test_demo_parcel_is_as_good_as_new_for_every_visitor` |
| nobody uses the site for a week | the scheduler looks four times a day, otherwise the database sleeps | `test_idle_scheduler_does_not_touch_the_database` |

---

## 10. How we know it works

| Check | Result |
|---|---|
| Automatic tests, on SQLite **and** Postgres 16 | 865 pass on both |
| Sabotage: remove one safeguard at a time and see if a test fails | 47 of 48 noticed. The missing one, "STOP overtakes the booking", got a sharper test. Now 48 of 48 |
| Every call of the sandbox, tried by hand on 25 December | paths, fields, limits, error codes and idempotency keys as written in `adapter.py`. `scripts/tms_doctor.py --write` repeats it |
| **The 300 sample conversations of the pilot pack**, compared with the TMS and the chat, not with what the agent says about itself | first run **236 right (79 %)**, now all 300 |
| **277 new chats**, written after that with other wording, in three groups. Each group was played once before anything was changed | 99 of 123, then 83 of 98, then 54 of 56: together **236 right (85 %)**. Now 276 |
| 236 answers to "please confirm" that are **not** a yes | 4 are a yes with a change in it ("yes, change the date to monday"): the agent changes the plan first and asks again. The version of 23 December read 103 of them as YES |
| Rehearsal: 30 simulated customers over real HTTP, 30 calls a minute, 15 % errors, 30 % lost answers, 4 at a time | 30 of 30 got what they asked for, each exactly once and in the right order |
| 30,000 random messages and 250 random chats | no crash, slowest message 35 ms. This found one real bug: a second STOP while a person has the chat ended in an error |

**What to expect from real customers: 8 to 9 of 10 at first sight, without a model.** Only first runs count. A miss was fixed afterwards, so running the same chats again proves nothing about the next customer. Of the 41 misses, 23 were a question too much or the wrong kind of answer. 16 had a mistake in the plan: 11 addresses with an extra or a missing word ("new one: No. 8, MG Road"), 4 wrong days or times ("three days from now" was read as tomorrow), and one online payment that the customer had turned down. The script said yes to them anyway; a real customer sees the plan before the YES. The last two were a STOP in unusual words ("Do not text me again").

What nobody writes into a test, no test finds. More than 500 chats had been played before the first one with "यस" in it. That is why the first week of a pilot starts with reading chats, not with counting rescues.

**What this doesn't show.** The mock behaves like the sandbox did on 25 December, it is not the sandbox. No real model was connected while testing. The voice call was tested in a browser with a simulated voice and microphone. See [13](#13-open-points).

---

## 11. Trade-offs

| Decision | Why | The price | At 2,000 brands |
|---|---|---|---|
| Fixed texts instead of LLM replies | Can be approved, can't promise anything, free | Sounds less personal | LLM may rephrase, behind the same filter, tested on rescue rate |
| Rules first, LLM second | Fast, free, testable; STOP and YES must never depend on a model | The word lists are long and need care | Learn new words from chats that people took over |
| Strict YES | A wrong reschedule costs a delivery and trust | Now and then we ask a customer again who had already agreed | Count how often, and relax word by word |
| One process, one thread, in-memory rate limit | One thing to deploy and to explain | Can't run several copies: two would share the 30 calls without knowing it. Writes would still be safe, the claim is in the database | Worker process, rate limit in Redis |
| Look at the shipment after an unclear answer, although the TMS honours Idempotency-Keys | Safe even if that changes, and the console can say what really happened | One extra call when an answer is lost | The same |
| One YES for the address, another one for the day | The address is safe even if the customer stops answering, and nobody gets a day they didn't choose | One more tap | Let brands switch to "address and tomorrow evening" in one step, and measure |
| Web chat instead of WhatsApp | Business approval takes weeks | Not the customer's own app | A WhatsApp adapter: one inbound route, one sender |
| A mock TMS inside the live app | The sandbox was gone for a while on 25 December, and a live link that can't start a chat shows nothing | Test code runs in production. It is off without `DEMO_TMS`, and only the key `demo` reaches it | Remove it |
| Voice call in the browser | Works without a phone provider, can't ring a stranger, shows the whole flow | Reaches only customers who have the page open; where the browser has no Tamil voice, they read the text | Phone provider behind `ring()` |
| Tables created at start, no migrations | Five-day build. New columns are added at the next start | A renamed or changed column needs a hand | Alembic |
| Left out | Taking payments, refunds, choosing couriers | | |

---

## 12. Where AI is used, and where it is not

| | AI? | Why |
|---|---|---|
| Reading a message the rules can't read | yes, optional | Free text in four languages never fits into rules completely |
| Reading STOP, YES, addresses | no | Safety, consent and privacy |
| Deciding the next step | no | The ops head has to be able to follow it |
| Writing to the TMS | no | A wrong write costs a delivery |
| Text for customers | no | No promises, no surprises |
| Judging the tests | no | Compared with the TMS and with fixed answers |

Machine learning beyond that would need labelled data. The 300 sample conversations are enough to measure with, not to train on. After some weeks of pilot data, a small model that predicts *who will answer at what time* would be the first one worth building.

---

## 13. Open points

1. **The webhook format** is not in the docs, and we could not watch a call. We only need the AWB from it. If even that is missing, polling has to do.
2. **After an address fix or a payment switch** the case stays open in the TMS. Whether the courier comes again on his own is a question for the client, see [docs/discovery.md](docs/discovery.md).
3. **The LLM** has only been tested with a stand-in. `python scripts/llm_check.py` tries a real one.
4. **"Delivered"** never appears in the sandbox, so the success of the re-attempts can't be measured here.
5. **Hindi and Tamil texts** should be read by a native speaker before real customers see them.
