"""G1: replay sample conversations through the real agent and score the outcome.

Usage:
    python -m eval.run_eval --file path/to/sample_conversations.json [--limit 50] [--no-auto-confirm]

For each sample conversation we:
  1. create a shipment + NDR event in an in-process mock TMS (same reason, same language),
  2. play ONLY the customer's turns into /api/eval (the same code path the graders use),
  3. if the agent is waiting for a final YES, send one (unless --no-auto-confirm), because the
     sample transcripts were written against a different agent and may not confirm at the same moment,
  4. compare the outcome with the gold label.

Outputs eval/report.md + eval/report.json: accuracy overall / per language / per reason, a confusion
matrix, Rs. cost per rescued shipment, and the whole conversation for every mistake.

The loader accepts several common field names. If it can't find the fields, it prints the keys of
the first record so you can map them in FIELD_* below.
"""
import argparse
import json
import logging
import os
import sys
import tempfile
from collections import Counter, defaultdict

os.environ.setdefault("DATABASE_URL", f"sqlite:///{tempfile.mktemp(suffix='.db')}")
os.environ["EVAL_HOOKS_ENABLED"] = "true"
os.environ["SCHEDULER_ENABLED"] = "false"

FIELD_ID = ("id", "conversation_id", "sample_id", "conv_id")
FIELD_LANG = ("language", "lang", "customer_language", "locale")
FIELD_REASON = ("ndr_reason", "reason", "reason_code", "failure_reason", "ndr_reason_code", "ndr_type")
FIELD_TURNS = ("messages", "turns", "conversation", "transcript", "dialogue", "chat")
FIELD_GOLD = ("gold_outcome", "expected_outcome", "gold", "outcome", "label", "expected", "resolution")
CUSTOMER_ROLES = {"customer", "user", "human", "buyer", "client", "consignee", "cust"}
ROLE_KEYS = ("role", "speaker", "from", "sender", "author", "who")
TEXT_KEYS = ("text", "message", "content", "body", "utterance")

YES_BY_LANG = {"en": "yes", "hinglish": "haan", "hi": "हाँ", "ta": "ஆம்"}
LANG_NORMALISE = {"english": "en", "en": "en", "hindi": "hi", "hi": "hi", "hinglish": "hinglish", "tamil": "ta",
                  "ta": "ta", "hi-latn": "hinglish", "tanglish": "ta"}
PEOPLE = {"en": ("Sneha Rao", "Karnataka", "560034"), "hinglish": ("Rahul Sharma", "Delhi", "110017"),
          "hi": ("Amit Verma", "Uttar Pradesh", "226010"), "ta": ("Priya Iyer", "Tamil Nadu", "600040")}


def first(d: dict, keys, default=None):
    for k in keys:
        if isinstance(d, dict) and d.get(k) not in (None, ""):
            return d[k]
    return default


def normalise_gold(g) -> str:
    if isinstance(g, dict):
        g = first(g, ("type", "outcome", "action", "label", "result", "status"), "")
    t = str(g or "").lower()
    if any(w in t for w in ("opt", "stop", "unsubscribe")):
        return "OPTED_OUT"
    if "prepaid" in t or "online" in t:
        return "PREPAID_SWITCH"
    if "address" in t:
        return "ADDRESS_UPDATED"
    if any(w in t for w in ("rto", "return", "cancel")):
        return "RTO_CONFIRMED"
    if any(w in t for w in ("reschedul", "reattempt", "re-attempt", "slot", "redeliver")):
        return "REATTEMPT_SCHEDULED"
    return "NO_OUTCOME"


def predicted(conv) -> str:
    if conv.state == "OPTED_OUT":
        return "OPTED_OUT"
    if conv.state in ("RESOLVED", "RTO_CONFIRMED", "WRITING_BACK") and conv.outcome_type:
        return conv.outcome_type
    return "NO_OUTCOME"


def customer_turns(rec) -> list[str]:
    turns = first(rec, FIELD_TURNS, [])
    out = []
    for t in turns:
        if isinstance(t, str):
            continue
        role = str(first(t, ROLE_KEYS, "")).lower()
        if role in CUSTOMER_ROLES:
            text = first(t, TEXT_KEYS)
            if text:
                out.append(str(text))
    return out


def load(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        text = f.read().strip()
    if text.startswith("["):
        return json.loads(text)
    if text.startswith("{"):
        try:
            data = json.loads(text)
            for k in ("conversations", "data", "items", "samples"):
                if isinstance(data.get(k), list):
                    return data[k]
        except json.JSONDecodeError:
            pass
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=os.path.join(os.path.dirname(__file__), "sample_conversations.example.json"))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--no-auto-confirm", action="store_true")
    args = ap.parse_args()

    records = load(args.file)
    if args.limit:
        records = records[:args.limit]
    if not records or not customer_turns(records[0]):
        print("Could not find customer turns. First record keys:", list(records[0].keys()) if records else "none")
        sys.exit(1)

    from fastapi.testclient import TestClient

    from app import db
    from app.config import settings
    from app.main import app
    from app.models import Conversation, LlmCall, Message
    from app.tms import client as tms_client
    from mock_tms import app as mock

    settings.tms_rpm = 100_000
    mock.reset()
    tms_client.http_factory = lambda base: TestClient(mock.app, base_url="http://tms")
    tms_client.sleep_fn = lambda d: None
    key = "sk_eval_harness"
    tenant = mock.tenants[key]

    results = []
    with TestClient(app) as c:
        logging.getLogger("access").disabled = True
        for i, rec in enumerate(records):
            rid = str(first(rec, FIELD_ID, i))
            lang = LANG_NORMALISE.get(str(first(rec, FIELD_LANG, "en")).lower(), "en")
            reason = str(first(rec, FIELD_REASON, "CUSTOMER_UNREACHABLE"))
            gold = normalise_gold(first(rec, FIELD_GOLD))
            name, state, pin = PEOPLE[lang]
            awb = f"EVAL{i:05d}"
            tenant.shipments[awb] = {
                "awb": awb, "order_id": f"ORD-E{i}", "brand_id": "default", "customer": {"name": name, "phone": f"9{i:09d}"},
                "address": {"line1": "1, Test Street", "state": state, "pincode": pin}, "payment_mode": "COD",
                "cod_amount": 799, "status": "NDR", "preferred_language": lang, "reattempt": None}
            tenant.events.append({"event_id": f"E-{i}", "awb": awb, "reason_code": reason, "reason_text": reason})
            r = c.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": key}).json()
            cid = r["conversation_id"]
            for turn in customer_turns(rec):
                c.post(f"/api/eval/conversations/{cid}/messages", json={"text": turn})
            with db.SessionLocal() as s:
                conv = s.get(Conversation, cid)
                if not args.no_auto_confirm and conv.state == "CONFIRMING":
                    c.post(f"/api/eval/conversations/{cid}/messages", json={"text": YES_BY_LANG.get(conv.language, "yes")})
            with db.SessionLocal() as s:
                conv = s.get(Conversation, cid)
                chat = [f"{'customer' if m.direction == 'in' else 'agent'}: {m.text}" for m in s.query(Message).filter_by(conversation_id=cid).order_by(Message.id)]
                results.append({"id": rid, "language": lang, "reason": conv.reason_category, "gold": gold,
                                "predicted": predicted(conv), "final_state": conv.state, "chat": chat})

        with db.SessionLocal() as s:
            llm_cost = sum(x.cost_inr or 0 for x in s.query(LlmCall).all())
            llm_calls = s.query(LlmCall).count()
            msg_cost = s.query(Message).filter_by(direction="out").count() * settings.msg_cost_inr

    n = len(results)
    correct = sum(r["gold"] == r["predicted"] for r in results)
    by = lambda field: {k: {"n": len(v), "accuracy": round(100 * sum(x["gold"] == x["predicted"] for x in v) / len(v), 1)}
                        for k, v in _group(results, field).items()}
    confusion = Counter((r["gold"], r["predicted"]) for r in results)
    rescued = sum(r["predicted"] in ("REATTEMPT_SCHEDULED", "ADDRESS_UPDATED", "PREPAID_SWITCH") for r in results)
    report = {
        "file": os.path.basename(args.file), "conversations": n, "outcome_accuracy_pct": round(100 * correct / n, 1) if n else 0,
        "auto_confirm": not args.no_auto_confirm, "by_language": by("language"), "by_reason": by("reason"),
        "confusion": {f"{g} -> {p}": k for (g, p), k in sorted(confusion.items())},
        "rescued": rescued, "llm_calls": llm_calls, "llm_cost_inr": round(llm_cost, 2), "message_cost_inr": round(msg_cost, 2),
        "cost_per_rescued_inr": round((llm_cost + msg_cost) / rescued, 2) if rescued else None,
        "mistakes": [r for r in results if r["gold"] != r["predicted"]][:50],
    }
    out_dir = os.path.dirname(__file__)
    with open(os.path.join(out_dir, "report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)
    with open(os.path.join(out_dir, "report.md"), "w", encoding="utf-8") as f:
        f.write(render_md(report))
    print(render_md(report))


def _group(rows, field):
    g = defaultdict(list)
    for r in rows:
        g[r[field]].append(r)
    return g


def render_md(r: dict) -> str:
    lines = ["# Eval report\n", f"- File: `{r['file']}`", f"- Conversations: **{r['conversations']}**",
             f"- Outcome accuracy: **{r['outcome_accuracy_pct']}%** (auto-confirm: {r['auto_confirm']})",
             f"- Rescued: {r['rescued']}. Messages at WhatsApp prices: ₹{r['message_cost_inr']}. {r['llm_calls']} LLM calls: ₹{r['llm_cost_inr']}",
             f"- Cost per rescued shipment: **₹{r['cost_per_rescued_inr']}**", "", "## By language", "", "| language | n | accuracy |",
             "|---|---|---|"]
    lines += [f"| {k} | {v['n']} | {v['accuracy']}% |" for k, v in sorted(r["by_language"].items())]
    lines += ["", "## By reason", "", "| reason | n | accuracy |", "|---|---|---|"]
    lines += [f"| {k} | {v['n']} | {v['accuracy']}% |" for k, v in sorted(r["by_reason"].items())]
    lines += ["", "## Confusion (gold -> predicted)", "", "| pair | count |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in r["confusion"].items()]
    for m in r["mistakes"]:
        lines += ["", f"## Mistake `{m['id']}` ({m['language']}, {m['reason']}): gold {m['gold']}, got {m['predicted']}", "", *[f"> {line}  ".replace("\n", "  \n> ") for line in m["chat"]]]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
