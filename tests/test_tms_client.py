"""M2: retries with backoff, rate limit, pagination, circuit breaker, and finding the NDR event."""
import random
import time

import httpx
import pytest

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
    ((504, {}), AmbiguousWrite), ((500, {}), AmbiguousWrite), ((409, {}), AmbiguousWrite), (httpx.ReadTimeout("lost"), AmbiguousWrite),
    ((429, {}), TMSUnavailable), ((422, {}), TMSPermanentError)])
def test_a_write_goes_out_once_and_tells_us_what_we_know(answer, error):
    http, calls = scripted(answer)
    with pytest.raises(error):
        TMSClient(f"k5{answer}", http=http).write("POST", "/p", {"date": "x"}, "idem-1")
    assert len(calls) == 1 and calls[0].headers["Idempotency-Key"] == "idem-1"


# ------------------------------------------------------------------ pagination
def test_pagination_collects_everything_despite_random_500s():
    random.seed(3)
    mock.CHAOS["error_rate"] = 0.3
    pages = []
    events = list(adapter.list_ndr_events(TMSClient("sk_page"), on_page=pages.append, params={"limit": 7}))
    ids = [e["event_id"] for e in events]
    assert len(ids) == len(set(ids)) == 60
    assert len(pages) == 9 and pages[-1] is None  # we can save our place after every page


def test_pagination_resumes():
    events = list(adapter.list_ndr_events(TMSClient("sk_resume"), start_cursor="50", params={"limit": 7}))
    assert events[0]["event_id"] == "NDR-00051" and len(events) == 10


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


# ------------------------------------------------------------------ which NDR event belongs to this AWB?
def test_event_is_found_when_the_tms_ignores_the_awb_filter(app_client, tms_key):
    mock.CHAOS["ignore_awb_filter"] = True
    calls_before = len(mock.tenants[tms_key].calls)
    _, opening = start(app_client, "DLV100058", tms_key)  # reason: not ordered; far down the list
    assert "नहीं किया" in opening[0]
    start(app_client, "DLV100057", tms_key)
    assert calls_before == 0


def test_shipment_without_an_ndr_event_still_gets_help(app_client, tms_key):
    mock.tenants[tms_key].events.clear()
    _, opening = start(app_client, "DLV100003", tms_key)
    assert "couldn't complete delivery" in opening[0]


def test_unknown_awb_is_a_404(app_client, tms_key):
    r = app_client.post("/api/eval/conversations", json={"awb": "NOPE", "tms_api_key": tms_key})
    assert r.status_code == 404


def test_latest_event_wins_whatever_the_order():
    events = [adapter.normalize_event({"awb": "A", "event_id": i, "attempt_no": n, "reason_code": r})
              for i, n, r in ((2, 2, "REFUSED"), (1, 1, "UNREACHABLE"))]
    assert adapter.latest(events)["reason_code"] == adapter.latest(events[::-1])["reason_code"] == "REFUSED"


@pytest.mark.parametrize("page, expected", [
    ({"data": [1], "next_cursor": "abc"}, ([1], "abc", False)),
    ({"items": [1], "pagination": {"next": "https://tms/x?cursor=zz&limit=5"}}, ([1], "zz", False)),
    ({"results": [1], "meta": {"total_pages": 3}}, ([1], None, True)),
    ([1, 2], ([1, 2], None, False))])
def test_page_shapes(page, expected):
    assert adapter.parse_page(page, 1) == expected


def test_brand_can_be_an_object():
    shp = adapter.normalize_shipment({"awb": "A", "brand": {"id": "b1", "name": "Glow Co"}, "customer": {"name": "R"}})
    assert (shp["brand_id"], shp["brand_name"]) == ("b1", "Glow Co")


# ------------------------------------------------------------------ scripts/tms_doctor.py
def test_doctor_reads_the_right_paths_from_the_docs(monkeypatch):
    from scripts import tms_doctor
    for name in tms_doctor.PATHS:
        monkeypatch.setattr(adapter, name, getattr(adapter, name))  # the doctor changes them; put them back afterwards
    tms_doctor.compare_paths("GET /v1/ndr?cursor= lists them. GET /v1/shipments/:awb and POST /v1/shipments/<awb>/reschedule, PATCH `/v1/shipments/{id}/address`.")
    assert adapter.NDR_EVENTS_PATH == "/v1/ndr" and adapter.SHIPMENT_PATH == "/v1/shipments/{awb}"
    assert adapter.REATTEMPT_PATH == "/v1/shipments/{awb}/reschedule"
    assert any("use PATCH" in line for line in tms_doctor.report)
