# Dellivery NDR Rescue

A cash-on-delivery parcel could not be delivered (an "NDR"). This agent writes to the customer on a WhatsApp-style chat in **English, Hindi, Hinglish or Tamil**, agrees on a fix (new time, corrected address, online payment, or a return), and writes it to Dellivery's TMS **exactly once**, even when the TMS loses its answers. Ops watch everything live and can take over any chat.

![Ops console: the TMS lost its answer, the agent looked at the shipment and did not write twice](docs/screenshots/console.png)

| Customer chat | Voice call for customers who don't reply |
|---|---|
| ![Tamil chat](docs/screenshots/chat.png) | ![Voice call](docs/screenshots/call.png) |

**Live link:** _add your Render URL_ · **Architecture and trade-offs:** [ARCHITECTURE.md](ARCHITECTURE.md) · **Discovery note:** [docs/discovery.md](docs/discovery.md)

**Test login** for `/console`: `ops@dellivery.test` / `rescue-demo-2026`. It is public on purpose: the console only holds sandbox data. The customer side is the "Open customer chat" button on any conversation.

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

For a demo that is the same every time, use `python scripts/run_local.py --demo`: a fresh database, no random errors, and scripted customers who answer the first twelve chats. It says "Ready" after about two minutes. The TMS then loses its answer to the first write for parcel `DLV100012`: type that number into "Start chat", say yes in the chat, and read the timeline.

To try the **voice call**, open a customer chat, click **Call customer** in the console and pick up in the chat window. The browser does the speaking and the listening: use Chrome and allow the microphone. Where a browser can't do one of the two, you read, type or tap instead.

## Test hooks

On with `EVAL_HOOKS_ENABLED=true`. Paths and fields exactly as in the brief.

```bash
curl -X POST $URL/api/eval/conversations -H "content-type: application/json" -d '{"awb":"<AWB>","tms_api_key":"<KEY>"}'
# {"conversation_id": "...", "messages": [{"text": "..."}]}

curl -X POST $URL/api/eval/conversations/<id>/messages -H "content-type: application/json" -d '{"text":"kal shaam"}'
# {"messages": [{"text": "..."}]}      returns when the agent is finished, TMS write included
```

## Tests and checks

| Command | What it does |
|---|---|
| `pytest` | 784 tests, about a minute. With `TEST_DATABASE_URL=postgresql://…` the same tests run on Postgres; GitHub Actions runs both |
| `python -m eval.rehearsal` | 27 simulated customers over real HTTP against the hostile mock, then a look into the TMS: did the right change arrive, exactly once? |
| `python -m eval.rehearsal --url <live link> --tms-key <key>` | The same against the live link and the real sandbox |
| `python -m eval.run_eval --file sample_conversations.json` | Plays the 300 sample conversations and compares with the expected outcomes: accuracy per language and reason, ₹ per rescued parcel, and the whole chat for every mistake |
| `python scripts/tms_doctor.py --write` | Reads the TMS docs, compares them with our adapter, and tries every call. Prints PASS or FAIL and what to change |
| `python scripts/llm_check.py` | Messages the rules can't read, sent to the configured model |

**Result on the 300 samples:** _run it and paste the summary here_

## Connect the real TMS

The paths and field names in `app/tms/adapter.py` were written **before the sandbox docs could be read**. Before you rely on them:

1. `python scripts/tms_doctor.py --write` creates a sandbox key, reads the docs, and tests every assumption. The report and the docs are saved to `tms_report.txt`.
2. Correct what is marked FAIL in `app/tms/adapter.py`. The report names the path from the docs. Nothing else knows the TMS.
3. Put `TMS_BASE_URL` and `TMS_API_KEY` into `.env` (copy `.env.example`) and run `uvicorn app.main:app`.

## Deploy (free)

1. **Database: [Neon](https://neon.com).** Create a project in Singapore and copy the **pooled** connection string. Don't use Render's free Postgres: it is deleted after 30 days.
2. **App: [Render](https://render.com).** New → Blueprint → this repo. Fill in `DATABASE_URL`, `TMS_API_KEY`, `PUBLIC_BASE_URL` (your Render address, without a slash at the end) and, if you want a model, the three `LLM_…` values.
3. **Keep it awake.** Free Render services sleep after 15 minutes. Create a free monitor at [UptimeRobot](https://uptimerobot.com) for `https://<your app>/healthz`, every 5 minutes. As a backup, set the GitHub repository variable `LIVE_URL`; the `keepalive` workflow uses it.
   Never point a monitor at `/readyz` or `/console`: they use the database, and Neon's free hours would run out in the middle of January.
4. **Fill the console:** `python scripts/seed_demo.py https://<your app>` lets scripted customers answer the chats that came in from the TMS.
5. **Check in a private window:** log in, open a customer chat, call both test hooks.

## Feature status

| | Status | Where |
|---|---|---|
| M1 Discovery note | written from the brief, **[verify]** marks open | `docs/discovery.md` |
| M2 TMS client: retries, rate limit, pagination, idempotent writes | done, **paths to be checked** | `app/tms/`, `app/outbox.py` |
| M3 Agent: opening per reason, 4 languages, time, address, pincode check, landmark, prepaid, confirmation, one reminder, polite end | done | `app/agent/` |
| M4 Write-back and timeline per parcel | done | `app/outbox.py`, `app/timeline.py` |
| M5 Console: live list, filters, chat view, takeover, metrics, "needs a person" with the reason | done | `app/api/ops.py`, `app/static/` |
| M6 Safety: masking, no promises, STOP | done | `app/agent/pii.py`, `safety.py` |
| G1 Eval on the samples, ₹ per rescue | done, **to be run on the 300** | `eval/run_eval.py` |
| G2 Per-brand tone, actions, languages, voice call on or off | done | console → Brands |
| Bonus: Tamil and Hindi script | done | `app/agent/templates.py` |
| Bonus: pincode check and serviceability | done: does it exist (19,586 India Post pincodes), is it far away, do we deliver there (the TMS, else a local list) | `app/agent/pincode.py` |
| Bonus: voice call for customers who don't reply | done **in the browser**: the chat page rings, talks and listens. No real phone is dialled, the numbers in the sandbox may belong to strangers | `app/static/call.js` |

## Known limits

- The TMS adapter is a guess until the doctor says PASS.
- Of 232 test chats it had never seen, 213 ended with the right change in the TMS (92 %): 97 % of the everyday ones, 88 % of the harder ones. These chats were made up, so real customers may do worse at first. How it was measured: [ARCHITECTURE.md, section 10](ARCHITECTURE.md#10-how-we-know-it-works).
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
| | _add a line for every further use_ | |

Data that isn't ours: the pincode list comes from India Post, taken from the npm package `india-post-pincode` (MIT).

Where the **product** uses AI, and where it deliberately doesn't: [ARCHITECTURE.md, section 12](ARCHITECTURE.md#12-where-ai-is-used-and-where-it-is-not).
