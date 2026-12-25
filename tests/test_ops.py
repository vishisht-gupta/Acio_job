"""M5: console login, live list and filters, conversation view, human takeover, metrics. Plus the test hooks' flag."""
import pytest

from app import db, jobs
from app.config import settings
from app.security import chat_token
from app.tms import adapter, demo
from app.tms.client import TMSClient
from tests.helpers import chat, conv, due_now, events, say, start, tms_down, tms_up, writes


@pytest.fixture
def ops(app_client):
    r = app_client.post("/api/ops/login", json={"username": settings.ops_username, "password": settings.ops_password})
    assert r.status_code == 200
    return app_client


def test_console_needs_a_login(app_client):
    assert app_client.get("/api/ops/conversations").status_code == 401
    assert app_client.post("/api/ops/login", json={"username": "x", "password": "y"}).status_code == 401
    app_client.cookies.set("ops_session", "ops@dellivery.test|9999999999|forged")
    assert app_client.get("/api/ops/metrics").status_code == 401


def test_list_filters_view_and_metrics(ops, tms_key):
    cid, _ = chat(ops, "DLV100004", tms_key, "tomorrow evening", "yes")
    start(ops, "DLV100001", tms_key)
    rows = ops.get("/api/ops/conversations").json()
    assert len(rows) == 2 and all("xxxxxx" in r["phone"] for r in rows)
    assert [r["id"] for r in ops.get("/api/ops/conversations?state=RESOLVED").json()] == [cid]
    assert len(ops.get("/api/ops/conversations?reason=ADDRESS&language=ta").json()) == 1
    view = ops.get(f"/api/ops/conversations/{cid}").json()
    steps = [e["type"] for e in view["timeline"]]
    for step in ("NDR_RECEIVED", "CONVERSATION_STARTED", "MSG_OUT", "MSG_IN", "OUTCOME_CONFIRMED", "TMS_WRITE_SENT", "TMS_WRITE_CONFIRMED", "RESOLVED"):
        assert step in steps
    assert view["writebacks"][0]["status"] == "confirmed"
    m = ops.get("/api/ops/metrics").json()
    assert (m["contacted"], m["rescued"], m["rescued_pct"]) == (2, 1, 50.0) and m["time_to_resolve_median_min"] is not None


def test_a_rescue_still_counts_while_we_talk_about_the_day(ops, tms_key):
    cid, _ = chat(ops, "DLV100001", tms_key, "Flat 9, Lake Road, Adyar 600020", "yes")
    view = lambda: ops.get(f"/api/ops/conversations/{cid}").json()
    assert view()["day_is_open"] is True and view()["state"] == "RESOLVED"
    say(ops, cid, "no, another day")
    assert conv(cid).state == "COLLECTING" and ops.get("/api/ops/metrics").json()["rescued"] == 1
    say(ops, cid, "tomorrow evening"), say(ops, cid, "yes")
    assert view()["day_is_open"] is False and ops.get("/api/ops/metrics").json()["rescued"] == 1


def test_a_person_is_needed_until_somebody_says_it_is_handled(ops, tms_key):
    cid, _ = chat(ops, "DLV100004", tms_key, "nobody came to my house, tomorrow evening", "yes")
    row = ops.get("/api/ops/conversations?attention=true&days=1").json()[0]
    assert (row["id"], row["attention_reason"]) == (cid, "ATTEMPT_DISPUTED")
    ops.post(f"/api/ops/conversations/{cid}/handled")
    assert ops.get("/api/ops/conversations?attention=true").json() == []
    m = ops.get("/api/ops/metrics").json()
    assert (m["needs_attention"], m["attempts_disputed"]) == (0, 1) and m["tms"]["down"] is False


def test_call_from_the_console(ops, tms_key):
    cid, _ = start(ops, "DLV100004", tms_key)
    link = f"/api/chat/{chat_token(cid)}"
    ops.post(f"/api/ops/conversations/{cid}/call")
    assert ops.get(link).json()["ringing"] is True
    ops.post(f"{link}/call", json={"event": "declined"})
    assert ops.get(link).json()["ringing"] is False
    ops.post(f"/api/ops/conversations/{cid}/takeover")
    assert ops.post(f"/api/ops/conversations/{cid}/call").status_code == 409  # the agent doesn't call while a person has the chat


def test_takeover_and_handback(ops, tms_key):
    cid, _ = start(ops, "DLV100004", tms_key)
    assert ops.post(f"/api/ops/conversations/{cid}/messages", json={"text": "hi"}).status_code == 409  # take over first
    ops.post(f"/api/ops/conversations/{cid}/takeover")
    assert say(ops, cid, "tomorrow evening") == []  # the agent is silent
    assert ops.post(f"/api/ops/conversations/{cid}/messages", json={"text": "Hi, Neha from support here"}).status_code == 200
    assert "unsubscribe" in "".join(say(ops, cid, "STOP")).lower()  # STOP works even now
    assert say(ops, cid, "STOP") == [] and [w["action"] for w in writes(tms_key)] == ["opt_out"]  # and it counts once
    assert ops.post(f"/api/ops/conversations/{cid}/messages", json={"text": "one more thing"}).status_code == 409


def test_write_that_finishes_during_a_takeover_is_still_finished(ops, tms_key, monkeypatch):
    monkeypatch.setattr(settings, "eval_patience", 0)
    cid, _ = start(ops, "DLV100004", tms_key)
    say(ops, cid, "tomorrow evening")
    tms_down()
    say(ops, cid, "yes")
    tms_up()
    ops.post(f"/api/ops/conversations/{cid}/takeover")
    due_now(cid)
    ops.post("/api/ops/tick")
    assert conv(cid).state == "RESOLVED" and len(writes(tms_key)) == 1


def test_start_chat_replaces_the_open_one(ops, monkeypatch):
    monkeypatch.setattr(settings, "tms_api_key", "sk_ops")
    first = ops.post("/api/ops/start", json={"awb": "DLV100004"}).json()["conversation_id"]
    ops.post("/api/ops/start", json={"awb": "DLV100004"})
    assert conv(first).state == "SUPERSEDED"


@pytest.mark.parametrize("code, playbook", [("CUSTOMER_NOT_REACHABLE", "UNREACHABLE"), ("ADDRESS_ISSUE", "ADDRESS"), ("COD_NOT_READY", "NO_CASH"),
                                            ("CUSTOMER_REFUSED", "REFUSED"), ("FUTURE_DELIVERY_REQUESTED", "LATER")])
def test_every_reason_the_sandbox_can_create(ops, tms_key, code, playbook):
    """The courier's remark of a test parcel is always "Phone switched off", so the code has to be enough."""
    cid, _ = start(ops, adapter.create_test_parcel(TMSClient(tms_key), code, "en"), tms_key)
    assert conv(cid).reason_category == playbook


def test_new_parcel_in_the_sandbox(ops, monkeypatch):
    assert ops.post("/api/ops/test-parcel", json={"reason_code": "COD_NOT_READY"}).status_code == 400  # no sandbox key
    monkeypatch.setattr(settings, "tms_api_key", "sk_ops")
    awb = ops.post("/api/ops/test-parcel", json={"reason_code": "COD_NOT_READY", "language": "ta"}).json()["awb"]
    cid = ops.post("/api/ops/start", json={"awb": awb}).json()["conversation_id"]
    assert (conv(cid).reason_category, conv(cid).language) == ("NO_CASH", "ta")
    with db.SessionLocal() as s:  # the webhook for the same parcel arrives a moment later: it has a chat already
        assert jobs.ingest_event(s, "sk_ops", adapter.get_event(TMSClient("sk_ops"), awb)) is False
    assert conv(cid).state == "AWAITING_REPLY"


def test_sync_now_reads_new_failed_deliveries(ops, monkeypatch):
    monkeypatch.setattr(settings, "tms_api_key", "sk_ops")
    monkeypatch.setattr(settings, "poll_enabled", True)
    monkeypatch.setattr(settings, "poll_max_total", 3)
    assert ops.post("/api/ops/tick").json()["ndr_events_new"] == 3


@pytest.fixture
def demo_tms(monkeypatch):
    """The live link as long as we have no key for the sandbox."""
    monkeypatch.setattr(settings, "demo_tms", True)
    demo.switch_on()


def test_demo_parcel_is_as_good_as_new_for_every_visitor(ops, demo_tms):
    assert "DLV100012" in ops.get("/api/ops/me").json()["demo_parcels"]
    for start_here in ("ops/start", "ops/start", "eval/conversations"):
        cid = ops.post(f"/api/{start_here}", json={"awb": "DLV100012", "tms_api_key": "demo"}).json()["conversation_id"]
        say(ops, cid, "tomorrow evening"), say(ops, cid, "yes")
        assert "TMS_READBACK" in events(cid) and len(writes("demo", "DLV100012")) == 1  # its answer got lost, and we found out
        assert ops.get(f"/api/ops/conversations/{cid}").json()["demo"] is True
        say(ops, cid, "STOP")  # must not silence the next visitor


def test_only_the_key_demo_goes_to_the_demo_tms(ops, demo_tms, monkeypatch):
    assert ops.post("/api/ops/start", json={"awb": "DLV100015"}).json()["messages"][0].startswith("Hi Sneha")  # no key: demo
    assert ops.post("/api/ops/start", json={"awb": "X1"}).json() == {"detail": "The TMS has no parcel X1"}
    assert ops.post("/api/ops/start", json={"awb": "DLV100015", "tms_api_key": "sk_real"}).status_code == 502  # not 401: that would log ops out
    assert TMSClient("demo").http is demo.http() and TMSClient("sk_real").http is not demo.http()
    assert [demo.http().get(f"/_ledger?api_key={key}").status_code for key in ("demo", "sk_real")] == [200, 401]
    monkeypatch.setattr(settings, "tms_api_key", "sk_real")
    assert demo.console_key() == "sk_real" and ops.get("/api/ops/me").json()["only_demo"] is False
    monkeypatch.setattr(settings, "demo_tms", False)
    assert TMSClient("demo").http is not demo.http() and ops.get("/api/ops/me").json()["demo_parcels"] == {}


def test_handback_after_a_failed_write_starts_a_new_decision(ops, tms_key, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(adapter, "build_write", lambda a, awb, p: (f"/v1/shipments/{awb}/reattempt", {}))  # the TMS answers 422
        cid, _ = chat(ops, "DLV100004", tms_key, "tomorrow evening", "yes")
    assert conv(cid).mode == "human"
    ops.post(f"/api/ops/conversations/{cid}/handback")
    say(ops, cid, "tomorrow evening"), say(ops, cid, "yes")
    assert len(writes(tms_key)) == 1 and conv(cid).state == "RESOLVED"


@pytest.mark.parametrize("config, status", [
    ({"allowed_actions": ["refund"]}, 400), ({"languages": ["fr"]}, 400), ({"tone": "rude"}, 400), ({"default_window": "night"}, 400),
    ({"max_reschedule_days": 90}, 400), ({"tone": "formal", "allowed_actions": ["reattempt", "rto"]}, 200)])
def test_brand_config_is_checked(ops, config, status):
    assert ops.put("/api/ops/brands/acme-beauty", json={"config": config}).status_code == status


def test_brand_config_changes_behaviour(ops, tms_key):
    ops.put("/api/ops/brands/acme-beauty", json={"config": {"languages": ["en"], "allowed_actions": ["reattempt"]}})
    cid, opening = start(ops, "DLV100000", tms_key)
    assert opening[0].startswith("Hi Rahul")  # Hinglish is off
    assert "team" in "".join(say(ops, cid, "cancel it")) and conv(cid).needs_attention  # returns need a person here


def test_eval_hooks_can_be_switched_off(app_client, tms_key, monkeypatch):
    monkeypatch.setattr(settings, "eval_hooks_enabled", False)
    assert app_client.post("/api/eval/conversations", json={"awb": "DLV100004", "tms_api_key": tms_key}).status_code == 404


def test_customer_chat_link(app_client, tms_key):
    cid, _ = start(app_client, "DLV100004", tms_key)
    link = chat_token(cid)
    assert app_client.get(f"/c/{link}").status_code == 200
    assert app_client.get(f"/c/{cid}.forged").status_code == 404
    r = app_client.post(f"/api/chat/{link}/messages", json={"text": "kal shaam"})
    assert "YES" in r.json()["messages"][0]["text"]
    messages = app_client.get(f"/api/chat/{link}/messages").json()
    assert len(messages) == 3 and messages[-1]["buttons"] == ["YES", "Kuch badalna hai"]


def test_readyz_checks_the_database(app_client):
    assert app_client.get("/readyz").json()["ok"] is True
