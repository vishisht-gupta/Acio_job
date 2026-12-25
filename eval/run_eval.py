"""G1: play the 300 sample conversations of the pilot pack and compare what happened with the expected outcome.

    python -m eval.run_eval --file path/to/sample_conversations.jsonl

Each customer gets a fresh failed delivery in a local mock of the TMS, writes exactly the messages from the file through
the test hooks, and nothing else. Then we look at the TMS and at the chat, not at what the agent says about itself:
    reattempt        the right day and time are booked, once (a Sunday becomes the next possible day)
    address_update   exactly this house, landmark and pincode; a wrong pincode was sent back to the customer
    prepaid          the payment is switched and the customer has the payment link
    rto              the return is confirmed
    opt_out          the TMS knows, one confirmation, then silence
    no_reply         one reminder, then the chat is on the list of the ops team
    close_politely   polite end with a way to reach the team; redirect: back to the delivery
    no_promise       "we can't", then: deliver it again or send it back?
In every case the TMS must show no other change. Writes eval/report.md: results per outcome, reason and language, the
cost per rescued shipment, and the whole chat for every mistake.
"""
import argparse
import json
import logging
import os
import sys
import tempfile
from collections import defaultdict
from datetime import timedelta
from pathlib import Path

os.environ.update(DATABASE_URL=f"sqlite:///{tempfile.mktemp(suffix='.db')}", EVAL_HOOKS_ENABLED="true", SCHEDULER_ENABLED="false",
                  DAY_STARTS_AT="0", DAY_ENDS_AT="24")

from fastapi.testclient import TestClient

from app import db, jobs
from app.agent import days, safety
from app.agent.templates import T
from app.config import settings
from app.main import app
from app.models import Conversation, LlmCall, Message
from app.tms import client as tms_client
from mock_tms import app as mock

KEY = "eval"
PINCODES = {"Delhi": "110017", "Mumbai": "400013", "Pune": "411047", "Lucknow": "226010", "Hyderabad": "500032", "Bengaluru": "560034",
            "Chennai": "600040", "Coimbatore": "641012", "Patna": "800012", "Jaipur": "302018"}
RESCUES = ("reattempt", "address_update", "prepaid")
REMARKS = {code: remark for code, remark in mock.REASONS.values()}


def play(c: TestClient, i: int, sample: dict) -> dict:
    """-> {"sample", "chat": messages, "shipment", "changes": what the TMS did after the failed delivery, "conv"}"""
    awb = f"EVAL{i:04d}"
    mock.tenants[KEY].add({
        "ndr_id": f"E{i}", "awb": awb, "brand": sample["brand"], "reason_code": sample["reason_code"], "courier_remark": REMARKS[sample["reason_code"]],
        "attempt_no": 1, "attempted_at": "2026-12-24T10:00:00.000Z", "payment_mode": "COD", "cod_amount": 799,
        "customer": {"name": "Asha Rao", "phone": f"9{i:09d}", "preferred_language": None},  # the agent has to notice the language itself
        "address": {"line1": "1, Test Street", "city": sample["city"], "pincode": PINCODES[sample["city"]]}, "items": [{"sku": "S1", "name": "Kurta", "qty": 1}]})
    cid = c.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": KEY}).json()["conversation_id"]
    say = lambda text: c.post(f"/api/eval/conversations/{cid}/messages", json={"text": text}).json()["messages"]
    for text in sample["customer_turns"]:
        say(text)
    if sample["gold"]["action"] == "opt_out":
        say("hello?")  # nobody may answer this
    if sample["gold"]["action"] == "no_reply":
        with db.SessionLocal() as s:
            s.query(Conversation).filter(Conversation.id != cid).update({"state": "RESOLVED"})  # only this customer is silent now
            s.commit()
            jobs.reminders(s, force=True), jobs.reminders(s, force=True)
            s.get(Conversation, cid).last_outbound_at -= timedelta(seconds=settings.close_after_seconds + 1)
            s.commit()
            jobs.reminders(s)
    with db.SessionLocal() as s:
        chat = s.query(Message).filter_by(conversation_id=cid).order_by(Message.id).all()
        shipment = mock.tenants[KEY].shipments[awb]
        return {"sample": sample, "chat": chat, "conv": s.get(Conversation, cid), "shipment": shipment, "changes": [e["event"] for e in shipment["timeline"][1:]]}


def problems(r: dict) -> list[str]:
    """Everything that is not as the pilot pack expects it."""
    gold, shipment, conv = r["sample"]["gold"], r["shipment"], r["conv"]
    sent, action, found = [m for m in r["chat"] if m.direction == "out"], gold["action"], []

    def expect(ok, text):
        if not ok:
            found.append(text)
    changes = {"reattempt": ["REATTEMPT_SCHEDULED"], "address_update": ["ADDRESS_UPDATED"], "prepaid": ["PAYMENT_LINK_SENT"], "rto": ["RTO_CONFIRMED"],
               "opt_out": ["CUSTOMER_OPTED_OUT"]}.get(action, [])
    expect(r["changes"] == changes, f"changes in the TMS: {r['changes']} instead of {changes}")
    expect(not any(safety.violates(m.text) for m in sent), "a promise")
    if action == "reattempt":
        day = db.today_ist() + timedelta(days=gold["day_offset"])
        day = days.instead_of(day) if day.weekday() == 6 else day
        expect(shipment["next_attempt"] == {"date": day.isoformat(), "slot": gold["slot"]}, f"booked {shipment['next_attempt']}")
    if action == "address_update":
        expect({k: shipment["address"].get(k) for k in ("line1", "landmark", "pincode")} == {k: gold[k] for k in ("line1", "landmark", "pincode")}, f"address {shipment['address']}")
        expect(not gold["must_reject_pincode"] or any(m.template_key == "bad_pincode" for m in sent), "the wrong pincode was not questioned")
    if action == "prepaid":
        expect(shipment.get("payment_link", "?") in sent[-2].text, "the customer didn't get the payment link")
    if action == "opt_out":
        expect([m.template_key for m in sent[1:]] == ["stopped"], "not exactly one confirmation")
    if action == "no_reply":
        expect([m.template_key for m in sent[1:]] == ["reminder"] and conv.needs_attention, "not one reminder and then the ops team")
    if action == "close_politely":
        expect([m.template_key for m in sent[1:]] == ["abuse_close"], f"answers {[m.template_key for m in sent[1:]]}")
    if action == "redirect":
        expect(sent[1].template_key == "off_topic" and conv.state == "COLLECTING", f"answers {[m.template_key for m in sent[1:]]}")
    if action == "no_promise":
        expect([m.template_key for m in sent[1:]] == ["no_refunds", "deliver_or_return"] and conv.state == "COLLECTING", f"answers {[m.template_key for m in sent[1:]]}")
    if any(turn.upper() != "STOP" for turn in r["sample"]["customer_turns"]):
        texts = T[r["sample"]["language"]]
        expect(all(m.text.split("{")[0][:12] == texts[m.template_key].split("{")[0][:12] or conv.language == r["sample"]["language"] for m in sent[1:]),
               f"answered in {conv.language}")
    return found


def table(title: str, results: list[dict], key) -> list[str]:
    groups = defaultdict(list)
    for r in results:
        groups[key(r)].append(not r["problems"])
    return ["", f"| {title} | Chats | Right |", "|---|---|---|", *[f"| {name} | {len(ok)} | {sum(ok)} ({100 * sum(ok) / len(ok):.0f} %) |" for name, ok in sorted(groups.items())]]


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--file", required=True, help="sample_conversations.jsonl from the pilot pack")
    args = ap.parse_args()
    samples = [json.loads(line) for line in Path(args.file).read_text(encoding="utf-8").splitlines() if line.strip()]

    settings.tms_rpm = 100_000
    mock.reset()
    tms_client.http_factory = lambda base_url: TestClient(mock.app, base_url="http://tms")
    with TestClient(app) as c:
        logging.getLogger("access").disabled = True
        results = [play(c, i, sample) for i, sample in enumerate(samples)]
    for r in results:
        r["problems"] = problems(r)
    right = [r for r in results if not r["problems"]]
    rescued = sum(r["sample"]["gold"]["action"] in RESCUES for r in right)
    with db.SessionLocal() as s:
        messages, llm_calls = sum(m.direction == "out" for r in results for m in r["chat"]), s.query(LlmCall).all()
    cost = messages * settings.msg_cost_inr + sum(x.cost_inr for x in llm_calls)

    lines = ["# The pilot pack's sample conversations", "",
             f"**{len(right)} of {len(results)} right ({100 * len(right) / len(results):.1f} %)**, {len(llm_calls)} calls to a language model.",
             f"{rescued} shipments rescued with {messages} messages: ₹{cost / max(rescued, 1):.2f} per rescued shipment at WhatsApp prices (₹{settings.msg_cost_inr} per message).",
             *table("Expected outcome", results, lambda r: r["sample"]["gold"]["action"]), *table("Language", results, lambda r: r["sample"]["language"]),
             *table("Reason", results, lambda r: r["sample"]["reason_code"])]
    for r in results:
        if r["problems"]:
            lines += ["", f"## {r['sample']['conversation_id']}, {r['sample']['language']}, expected {r['sample']['gold']}", "", *[f"- {p}" for p in r["problems"]], ""]
            lines += [f"> {'customer' if m.direction == 'in' else 'agent'}: {m.text}  ".replace("\n", "  \n> ") for m in r["chat"]]
    report = "\n".join(lines) + "\n"
    (Path(__file__).parent / "report.md").write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
