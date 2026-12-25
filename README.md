# Dellivery NDR Rescue

A cash-on-delivery parcel could not be delivered (an "NDR"). This agent writes to the customer on a WhatsApp-style chat in **English, Hindi, Hinglish or Tamil**, agrees on a fix (new time, corrected address, online payment, or a return), and writes it to Dellivery's TMS **exactly once**, even when the TMS loses its answers. Ops watch everything live and can take over any chat.

![Ops console: the TMS lost its answer, the agent looked at the shipment and did not write twice](docs/screenshots/console.png)

| Customer chat | Voice call for customers who don't reply |
|---|---|
| ![Tamil chat](docs/screenshots/chat.png) | ![Voice call](docs/screenshots/call.png) |

**Live link:** https://dellivery-ndr-rescue-7wsm.onrender.com · **Architecture and trade-offs:** [ARCHITECTURE.md](ARCHITECTURE.md) · **Discovery note:** [docs/discovery.md](docs/discovery.md)

**Test login** for `/console`: `ops@dellivery.test` / `rescue-demo-2026`. It is public on purpose: the console only holds sandbox and demo data. Please don't type real names or addresses.

**Try it in two minutes:** sign in, let the TMS sandbox create a new parcel or take a demo parcel, press **Open customer chat** and answer as the customer, in any of the four languages. For the demo parcel `DLV100012` the TMS loses every answer: watch in the timeline how the agent finds out that its write worked and doesn't send it again.

---

## Run it on your computer

You need Python 3.11, 3.12, 3.13 or 3.14 (3.15 is too new for one of the packages). No other accounts or keys.

```bash
python -m venv .venv
.venv\Scripts\activate             # Windows.   Mac / Linux: source .venv/bin/activate
pip install -r requirements-dev.txt

python scripts/run_local.py        # starts a mock TMS and the app, connected to each other
```

Open <http://127.0.0.1:8000/console> and sign in. Twelve failed deliveries come in from the mock TMS. Pick one, click **Open customer chat**, and play the customer. The mock is hostile on purpose: 30 calls a minute, random 500s, lost answers.

For a demo that is the same every time, use `python scripts/run_local.py --demo`: a fresh database, no random errors, and scripted customers who answer the first twelve chats. It says "Ready" after about two minutes. The TMS then loses its answer to every write for parcel `DLV100012`: type that number into "Start chat", say yes in the chat, and read the timeline.

To try the **voice call**, open a customer chat, click **Call customer** in the console and pick up in the chat window. The browser does the speaking and the listening: use Chrome and allow the microphone. Where a browser can't do one of the two, you read, type or tap instead.

## Test hooks

On with `EVAL_HOOKS_ENABLED=true`. Paths and fields exactly as in the brief.

```bash
curl -X POST $URL/api/eval/conversations -H "content-type: application/json" -d '{"awb":"<AWB>","tms_api_key":"<KEY>"}'
# {"conversation_id": "...", "messages": [{"text": "..."}]}

curl -X POST $URL/api/eval/conversations/<id>/messages -H "content-type: application/json" -d '{"text":"kal shaam"}'
# {"messages": [{"text": "..."}]}      returns when the agent is finished, TMS write included
```

## The TMS sandbox and the demo TMS

`TMS_BASE_URL` is the sandbox from the brief. `python scripts/tms_doctor.py` creates a key for it (or takes yours from `TMS_API_KEY`) and checks that our adapter still fits: every path, every field we read, and with `--write` every write, on test parcels that it creates for this. All paths and field names are in one file, [app/tms/adapter.py](app/tms/adapter.py).

The sandbox was gone for a while on 25 December 2026. So that the live link works even then, a small demo TMS runs inside the app (`DEMO_TMS=true`, [app/tms/demo.py](app/tms/demo.py)). It is the mock from `mock_tms/`, behind the same TMS client, rate limit and outbox as the real one.

- It belongs to the key `demo`. **Every other key goes to the real sandbox**, so the organisers' tests never touch the demo.
- The test hooks know it too: `{"awb":"DLV100012","tms_api_key":"demo"}`. There are 72 parcels, `DLV100000` to `DLV100071`. A parcel is as good as new whenever somebody starts a chat about it.
- What was really written: `<live link>/demo-tms/_ledger?api_key=demo`
- Without a `TMS_API_KEY`, the console works with the demo TMS only.

## Tests and checks

| Command | What it does |
|---|---|
| `pytest` | 865 tests, about a minute and a half. With `TEST_DATABASE_URL=postgresql://…` the same tests run on Postgres; GitHub Actions runs both |
| `python -m eval.run_eval --file sample_conversations.jsonl` | Plays the 300 sample conversations of the pilot pack and compares the TMS and the chat with the expected outcome. Writes `eval/report.md`: accuracy per outcome, language and reason, ₹ per rescue, and the whole chat for every mistake. The samples are not in this repository |
| `python -m eval.rehearsal` | 30 simulated customers over real HTTP against a hostile mock (30 calls a minute, random 500s, lost answers), then a look into the TMS: did the right changes arrive, in the right order, exactly once? About 6 minutes |
| `python -m eval.rehearsal --sandbox` | The same against the real sandbox. With `--url <live link>` against the live link too |
| `python scripts/tms_doctor.py --write` | Does the adapter fit the sandbox? PASS or FAIL for every call |
| `python scripts/llm_check.py` | Messages the rules can't read, sent to the configured model |

**Result on the 300 samples**, without a language model:

| | First run, before anything was changed | Now |
|---|---|---|
| Right outcome | 236 of 300 (79 %) | 300 of 300 |
| Cost per rescued shipment | | ₹0.62 (183 rescues, 991 messages at ₹0.115) |

The first number is the honest one for sentences the agent has never seen. What it does with new ones is in [ARCHITECTURE.md, section 10](ARCHITECTURE.md#10-how-we-know-it-works).

## Deploy (free)

1. **Sandbox key:** `python scripts/tms_doctor.py` prints one.
2. **Database: [Neon](https://neon.com).** Create a project in Singapore and copy the **pooled** connection string. Don't use Render's free Postgres: it is deleted after 30 days. For a first try, `sqlite:///./ndr_rescue.db` works too, but every restart empties it.
3. **App: [Render](https://render.com).** New → Blueprint → this repo. It asks for `DATABASE_URL` and `TMS_API_KEY`, everything else is set. At the first start the app tells the TMS where to send its webhook, and opens chats for the newest 40 failed deliveries. That takes about two minutes, because of the 30 calls a minute. Later, under Environment, you can add the three `LLM_…` values if you want a model.
4. **Keep it awake.** Free Render services sleep after 15 minutes. Create a free monitor at [UptimeRobot](https://uptimerobot.com) for `https://<your app>/healthz`, every 5 minutes. As a backup, set the GitHub repository variable `LIVE_URL`; the `keepalive` workflow uses it.
   Never point a monitor at `/readyz` or `/console`: they use the database, and Neon's free hours would run out in the middle of January.
5. **Fill the console:** `python scripts/seed_demo.py https://<your app>` lets scripted customers answer these chats. A few minutes.
6. **Check it:** `python -m eval.rehearsal --url https://<your app>` plays 30 customers through the test hooks, with a sandbox key of their own. Then log in and open a customer chat in a private window.

## Feature status

| | Status | Where |
|---|---|---|
| M1 Discovery note | done | `docs/discovery.md` |
| M2 TMS: webhook and polling, retries, rate limit, pagination, idempotent writes | done | `app/tms/`, `app/outbox.py`, `app/jobs.py` |
| M3 Agent: opening per reason, 4 languages, slot, address, pincode check, landmark, prepaid with payment link, confirmation, one reminder, polite end | done | `app/agent/` |
| M4 Write-back (re-attempt, address, payment mode, RTO, opt-out) and timeline per parcel | done | `app/outbox.py`, `app/timeline.py` |
| M5 Console: live list, filters, chat view, takeover, metrics, "needs a person" with the reason | done | `app/api/ops.py`, `app/static/` |
| M6 Safety: masking, no promises, STOP (also in the TMS) | done | `app/agent/pii.py`, `safety.py` |
| G1 Eval on the samples, ₹ per rescue | done | `eval/run_eval.py` |
| G2 Per-brand tone, actions, languages, voice call on or off | done | console → Brands |
| Bonus: Tamil and Hindi script | done | `app/agent/templates.py` |
| Bonus: pincode serviceability | done: do we deliver there (the TMS), does it exist (19,586 India Post pincodes), is it far from the old one | `app/agent/pincode.py` |
| Bonus: voice call for customers who don't reply | done **in the browser**: the chat page rings, talks and listens. No real phone is dialled, the numbers in the sandbox may belong to strangers | `app/static/call.js` |

## Known limits

- The word lists need care. In the first run on 277 new chats, written after the 300 samples all passed, 236 ended right (85 %). Real customers may do worse at first.
- The format of the TMS webhook is not in its docs and could not be watched. We only take the AWB from it, wherever it is, and polling finds what the webhook drops.
- No real language model was connected while testing.
- A YES is read strictly. Now and then a customer who had already agreed is asked again.
- The voice call needs the chat page to be open. Where the browser has no voice for a language (Tamil on many computers), the text is shown instead.
- One process only. Two would share the TMS rate limit without knowing it.
- No automatic deletion of personal data yet.
- STOP can't be undone in the chat. A person has to do it.

## AI usage log

| When | What AI did | How I checked it |
|---|---|---|
| 21 Dec | Claude wrote the first version: architecture, code, tests, docs | _what you read, ran and changed_ |
| 23 Dec | Claude attacked that version and found serious bugs: "not correct" was read as YES, two workers wrote the same reschedule twice, and the scheduler would have used up the free database in 17 days. It redesigned the write-back, the message rules and the scheduler, and wrote this documentation | _what you read, ran and changed_ |
| 25 Dec | Claude played about 700 made-up chats and 1,250 single messages against the agent. It found that answers like "ok let me check with my wife" were read as YES, that complaints were stored as addresses, and that English words in Hindi or Tamil letters ("संडे") were not read at all, and rewrote the message rules. It also rebuilt the console and the chat page, added the voice call, the pincode list, the demo mode and the path check in the TMS doctor, and updated tests and docs | _what you read, ran and changed_ |
| 25 Dec, evening | The first run of the TMS doctor on my computer failed: the sandbox had no DNS entry, and the script crashed on top of it. Claude fixed the crash, made the doctor say what is wrong, and built the demo TMS into the live link | _what you read, ran and changed_ |
| 25 Dec, night | The brief got new links. Claude read the docs of the sandbox, tried every call by hand, and rewrote the adapter, the mock, the write-back check and the doctor for it. It read the client brief and the call, fitted the agent to their rules (no Sundays, 3 days ahead, payment link, opt-out endpoint, one reminder), ran the 300 samples (first 236 right, then all), wrote 277 new chats to find more mistakes, and rewrote the discovery note | _what you read, ran and changed_ |
| | _add a line for every further use_ | |

Data that isn't ours: the pincode list comes from India Post, taken from the npm package `india-post-pincode` (MIT).

Where the **product** uses AI, and where it deliberately doesn't: [ARCHITECTURE.md, section 12](ARCHITECTURE.md#12-where-ai-is-used-and-where-it-is-not).
