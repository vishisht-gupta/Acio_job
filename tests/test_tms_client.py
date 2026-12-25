"""M2: retries with backoff, rate limit, circuit breaker, reading the list of failed deliveries, and the doctor."""
import random
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from app.tms import adapter
from app.tms.client import AmbiguousWrite, CircuitBreaker, TMSClient, TMSPermanentError, TMSUnavailable
from app.tms.ratelimit import PacedLimiter, get_limiter
from mock_tms import app as mock
from tests.helpers import start


def scripted(*responses):
    """An httpx client that answers from a list of (status, json, headers) or raises what is in the list."""
    calls = []

    def handler(request):
        calls.append(request)
        answer = responses[min(len(calls), len(responses)) - 1]
        if isinstance(answer, Exception):
            raise answer
        return httpx.Response(answer[0], json=answer[1], headers=answer[2] if len(answer) > 2 else {})
    return httpx.Client(transport=httpx.MockTransport(handler), base_url="http://tms"), calls


# ------------------------------------------------------------------ reads
def test_get_retries_until_it_works():
    http, calls = scripted((500, {}), httpx.ReadTimeout("slow"), (503, {}), (200, {"awb": "A1"}))
    assert TMSClient("k1", http=http).get("/v1/shipments/A1") == {"awb": "A1"}
    assert len(calls) == 4


def test_a_429_makes_everybody_with_this_key_wait():
    now, http = [0.0], scripted((429, {}, {"Retry-After": "7"}), (200, {"ok": 1}))[0]
    client = TMSClient("k2", http=http, sleep=lambda d: now.__setitem__(0, now[0] + d))
    client.limiter.clock = other_clock = lambda: now[0]
    assert client.get("/x") == {"ok": 1} and 7 <= now[0] < 8
    client.limiter.pause(9)
    assert get_limiter(client.key_ref, 25).book(timeout=60) == pytest.approx(9) and other_clock() < 8


def test_a_waiting_customer_limits_the_patience():
    now = [0.0]
    http, calls = scripted((500, {}))
    client = TMSClient("k2b", http=http, sleep=lambda d: None, max_retries=50)
    client.give_up_at = time.monotonic()  # no time left
    with pytest.raises(TMSUnavailable):
        client.get("/x")
    assert len(calls) <= 1 and now == [0.0]


def test_get_does_not_retry_our_own_mistakes():
    http, calls = scripted((404, {"error": "nope"}))
    with pytest.raises(TMSPermanentError):
        TMSClient("k3", http=http).get("/v1/shipments/missing")
    assert len(calls) == 1


def test_get_gives_up():
    http, calls = scripted((500, {}))
    with pytest.raises(TMSUnavailable):
        TMSClient("k4", http=http, max_retries=3).get("/x")
    assert len(calls) == 4


# ------------------------------------------------------------------ writes
@pytest.mark.parametrize("answer, error", [
    ((504, {}), AmbiguousWrite), ((500, {}), AmbiguousWrite), (httpx.ReadTimeout("lost"), AmbiguousWrite),
    ((429, {}), TMSUnavailable), ((422, {}), TMSPermanentError), ((409, {}), TMSPermanentError)])
def test_a_write_goes_out_once_and_tells_us_what_we_know(answer, error):
    http, calls = scripted(answer)
    with pytest.raises(error):
        TMSClient(f"k5{answer}", http=http).write("/p", {"date": "x"}, "idem-1")
    assert len(calls) == 1 and calls[0].headers["Idempotency-Key"] == "idem-1"


def test_we_know_why_the_tms_refuses():
    http, _ = scripted((422, {"error": {"code": "SUNDAY", "message": "No deliveries on Sunday"}}), (400, ["odd"]))
    client = TMSClient("k6", http=http)
    for code, text in (("SUNDAY", "No deliveries on Sunday"), ("", "400")):
        with pytest.raises(TMSPermanentError, match=text) as e:
            client.write("/p", {}, "idem-1")
        assert e.value.code == code


# ------------------------------------------------------------------ reading the list of failed deliveries
def test_every_event_once_despite_random_500s(monkeypatch):
    random.seed(3)
    mock.CHAOS["error_rate"] = 0.3
    monkeypatch.setattr(adapter, "PER_PAGE", 7)
    ids = [e["event_id"] for e in adapter.list_ndr_events(TMSClient("sk_page"))]
    assert len(ids) == len(set(ids)) == 72


def new_events(key, known, limit=1000):
    return [e["event_id"] for e in adapter.new_ndr_events(TMSClient(key), lambda ids: known & set(ids), limit)]


def test_new_events_are_read_from_the_end():
    everything = [f"NDR-{i:05d}" for i in range(1, 73)]
    assert new_events("sk_new", set()) == everything
    assert new_events("sk_new", set(), limit=5) == everything[-5:]                                    # the newest five, the oldest first
    assert new_events("sk_new", set(everything[:-2])) == everything[-2:]
    assert new_events("sk_new", set(everything) - {"NDR-00060"}) == ["NDR-00060"]                     # the webhook dropped one and brought the next ones
    mock.tenants["sk_new"].shipments["DLV100000"]["status"] = "RTO_CONFIRMED"                         # closed events leave the list, the others move up
    assert new_events("sk_new", set(everything[:-1])) == everything[-1:]


def test_nothing_new_in_a_long_list_costs_three_calls_at_most():
    mock.tenants["sk_cheap"].events = mock.tenants["sk_cheap"].events * 30  # 2,160 events
    calls = []
    client = TMSClient("sk_cheap", recorder=lambda **call: calls.append(call))
    assert adapter.new_ndr_events(client, set, 1000) == [] and len(calls) <= 3


# ------------------------------------------------------------------ rate limit and circuit breaker
@pytest.mark.parametrize("pauses", [[0], [0, 0, 0.1, 2, 5], [1.5]])
def test_never_more_than_the_limit_in_any_minute(pauses):
    now, sent, longest = [0.0], [], 0.0
    limiter = PacedLimiter(25, clock=lambda: now[0])
    rnd = random.Random(1)
    for _ in range(300):
        asked = now[0]
        assert limiter.acquire(90, sleep=lambda d: now.__setitem__(0, now[0] + d))
        longest = max(longest, now[0] - asked)
        sent.append(now[0])
        now[0] += rnd.choice(pauses)
    assert max(sum(0 <= u - t < 60 for u in sent) for t in sent) <= 25
    assert sent[11] - sent[0] < 12 * max(pauses) + 1  # a short burst is not slowed down
    assert longest < 6                                # and nobody stands still for a minute


def test_limiter_is_first_come_first_served():
    limiter = PacedLimiter(25, clock=lambda: 0.0)
    waits = [limiter.book(timeout=90) for _ in range(40)]  # 40 calls at the same moment
    assert waits == sorted(waits) and waits[12] == 0 and waits[24] < 60 <= waits[25] < 61
    assert limiter.book(timeout=5) is None


def test_limiter_refuses_to_wait_too_long():
    limiter = PacedLimiter(25, clock=lambda: 0.0)
    limiter.pause(30)
    assert not limiter.acquire(timeout=5, sleep=lambda d: None)
    assert not limiter.booked  # a refused call takes nobody's place


def test_circuit_breaker_opens_and_recovers():
    now = [0.0]
    breaker = CircuitBreaker(threshold=3, cooldown=10, clock=lambda: now[0])
    [breaker.failure() for _ in range(3)]
    assert not breaker.allow()
    now[0] = 11
    assert breaker.allow()


# ------------------------------------------------------------------ the shipment and its NDR event
def test_shipment_without_an_ndr_event_still_gets_help(app_client, tms_key):
    mock.tenants[tms_key].events.clear()
    _, opening = start(app_client, "DLV100003", tms_key)
    assert "couldn't complete delivery" in opening[0]


def test_unknown_awb_is_a_404(app_client, tms_key):
    r = app_client.post("/api/eval/conversations", json={"awb": "NOPE", "tms_api_key": tms_key})
    assert r.status_code == 404


def test_the_latest_failed_attempt_counts(tms_key):
    t = mock.tenants[tms_key]
    first = next(e for e in t.events if e["awb"] == "DLV100004")
    t.events.insert(0, {**first, "ndr_id": "NDR-2", "attempt_no": 2, "reason_code": "CUSTOMER_REFUSED", "courier_remark": "Refused at door"})
    assert adapter.get_event(TMSClient(tms_key), "DLV100004")["event_id"] == "NDR-2"


def test_the_customer_comes_from_the_event_and_the_rest_from_the_shipment(tms_key):
    client = TMSClient(tms_key)
    adapter.write_action(client, "address_update", "DLV100001", {"address_line": "Flat 9", "pincode": "600020"}, "k1")
    adapter.write_action(client, "opt_out", "DLV100001", {}, "k2")
    shp, event = adapter.get_ndr_for_awb(client, "DLV100001")
    assert (shp["customer_name"], shp["language"], shp["item"], shp["brand_id"], shp["brand_name"]) == ("Priya Iyer", "ta", "Face wash", "urban-threads", "Urban Threads")
    assert (shp["pincode"], shp["city"], shp["opted_out"], shp["payment_mode"]) == ("600020", "Chennai", True, "COD")
    assert (event["reason_code"], event["reason_text"]) == ("ADDRESS_ISSUE", "Address incomplete, house number missing")


# ------------------------------------------------------------------ scripts/tms_doctor.py
def run_doctor(monkeypatch, tmp_path, http, *args) -> str:
    from scripts import tms_doctor
    monkeypatch.setattr(httpx, "Client", lambda **kw: http)
    monkeypatch.setattr(tms_doctor, "report", [])
    monkeypatch.setattr("sys.argv", ["tms_doctor.py", *args])
    monkeypatch.chdir(tmp_path)
    tms_doctor.main()
    return (tmp_path / "tms_report.txt").read_text(encoding="utf-8")


def test_doctor_finds_that_the_adapter_fits(monkeypatch, tmp_path, capsys):
    mock.CHAOS["honour_keys"] = True  # like the real sandbox
    report = run_doctor(monkeypatch, tmp_path, TestClient(mock.app, base_url="http://tms"), "--write")
    assert "0 FAIL. The adapter fits." in report and "WARN" not in report and report.count("PASS") > 30
    assert "TMS_API_KEY=tms_" in capsys.readouterr().out and "tms_" not in report.replace("tms_doctor", "")  # the key is for the screen only


def test_doctor_notices_another_path(monkeypatch, tmp_path):
    monkeypatch.setitem(adapter.WRITE_PATHS, "rto", "/v1/shipments/{awb}/return")
    assert "FAIL  POST /v1/shipments/{awb}/return is in the docs" in run_doctor(monkeypatch, tmp_path, TestClient(mock.app, base_url="http://tms"))


@pytest.mark.parametrize("error, advice", [
    ("[Errno 11001] getaddrinfo failed", "does not exist in DNS"), ("certificate verify failed: self-signed certificate", "antivirus"), ("timed out", "hotspot")])
def test_doctor_says_why_it_can_not_reach_the_tms(monkeypatch, tmp_path, error, advice):
    report = run_doctor(monkeypatch, tmp_path, scripted(httpx.ConnectError(error))[0], "--write")
    assert advice in report and error in report and "could not finish" in report
