"""HTTP client for Dellivery's TMS: 30 requests a minute, random 500s, lost answers.

Reads  (GET):  retried with exponential backoff + jitter on 5xx, 429 and timeouts.
Writes (POST): sent ONCE per call, never retried here. If we can't tell whether the write
               happened we raise AmbiguousWrite, and the outbox reads the shipment before it
               decides anything (app/outbox.py).
"""
import functools
import json
import logging
import random
import threading
import time
from typing import Any, Callable, Iterator

import httpx

from app.config import settings
from app.security import tenant_ref
from app.tms.ratelimit import get_limiter

log = logging.getLogger("tms")

RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class TMSError(Exception):
    def __init__(self, message: str, status: int | None = None, body: Any = None, retry_after: float | None = None):
        super().__init__(message)
        self.status, self.body, self.retry_after = status, body, retry_after


class TMSPermanentError(TMSError):
    """4xx: our request is wrong. Sending it again will not help."""


class TMSUnavailable(TMSError):
    """Nothing was processed: retries used up, rate limited, or the circuit breaker is open."""


class AmbiguousWrite(TMSError):
    """A write with no clear answer. It MAY have been applied."""


class CircuitBreaker:
    """After 8 failures in a row, stop calling for 20 seconds, then let one request test the water."""

    def __init__(self, threshold: int = 8, cooldown: float = 20.0, clock=time.monotonic):
        self.threshold, self.cooldown, self.clock = threshold, cooldown, clock
        self.failures = 0
        self.opened_at: float | None = None
        self.lock = threading.Lock()

    def allow(self) -> bool:
        with self.lock:
            if self.opened_at is None:
                return True
            if self.clock() - self.opened_at >= self.cooldown:
                self.opened_at = None
                self.failures = self.threshold - 1
                return True
            return False

    def success(self):
        with self.lock:
            self.failures = 0
            self.opened_at = None

    def failure(self):
        with self.lock:
            self.failures += 1
            if self.failures >= self.threshold:
                self.opened_at = self.clock()


_breakers: dict[str, CircuitBreaker] = {}
_breakers_lock = threading.Lock()


def get_breaker(key_ref: str) -> CircuitBreaker:
    with _breakers_lock:
        return _breakers.setdefault(key_ref, CircuitBreaker())


def any_breaker_open() -> bool:
    """For the console: is the TMS down right now?"""
    with _breakers_lock:
        return any(b.opened_at is not None and b.clock() - b.opened_at < b.cooldown for b in _breakers.values())


def reset_breakers():
    with _breakers_lock:
        _breakers.clear()


@functools.cache
def default_http_factory(base_url: str) -> httpx.Client:
    """One client for the whole app: it is thread-safe and keeps its connections open."""
    return httpx.Client(base_url=base_url, timeout=settings.tms_timeout)


http_factory: Callable[[str], httpx.Client] = default_http_factory  # tests plug the mock TMS in here
sleep_fn: Callable[[float], None] = time.sleep                      # tests make this a no-op


def backoff_delay(attempt: int, base: float = 0.5, cap: float = 8.0) -> float:
    """Exponential backoff with full jitter, so many waiting clients don't come back at the same moment."""
    return random.uniform(0, min(cap, base * (2 ** min(attempt, 10))))


def _retry_after(resp: httpx.Response) -> float | None:
    try:
        return min(max(float(resp.headers["retry-after"]), 0.0), 60.0)
    except (KeyError, ValueError):
        return None


class TMSClient:
    def __init__(self, api_key: str, base_url: str | None = None, http: httpx.Client | None = None,
                 rpm: int | None = None, max_retries: int | None = None,
                 sleep: Callable[[float], None] | None = None, recorder: Callable[..., None] | None = None):
        self.api_key = api_key
        self.key_ref = tenant_ref(api_key)
        self.http = http or http_factory(base_url or settings.tms_base_url)
        self.limiter = get_limiter(self.key_ref, rpm or settings.tms_rpm)
        self.breaker = get_breaker(self.key_ref)
        self.max_retries = settings.tms_max_retries if max_retries is None else max_retries
        self.sleep = sleep or (lambda d: sleep_fn(d))
        self.recorder = recorder
        self.give_up_at: float | None = None  # monotonic time; set when a customer is waiting for the answer

    def _time_left(self) -> float:
        return 90.0 if self.give_up_at is None else self.give_up_at - time.monotonic()

    def _headers(self, idempotency_key: str | None) -> dict:
        h = {"X-API-Key": self.api_key, "Authorization": f"Bearer {self.api_key}", "Accept": "application/json",
             "Cache-Control": "no-cache"}  # the sandbox sits behind a CDN, and an old copy of a shipment would mislead us
        if idempotency_key:
            h["Idempotency-Key"] = idempotency_key
        return h

    def _send(self, method: str, path: str, *, params=None, body=None, idem=None, attempt=0) -> httpx.Response:
        if not self.breaker.allow():
            raise TMSUnavailable("circuit breaker open", retry_after=self.breaker.cooldown)
        if not self.limiter.acquire(self._time_left(), self.sleep):
            raise TMSUnavailable("rate limit: the wait would be too long", retry_after=5.0)
        started = time.monotonic()
        status, error = None, None
        try:
            resp = self.http.request(method, path, params=params, json=body, headers=self._headers(idem))
            status = resp.status_code
            if status == 429:
                self.limiter.pause(_retry_after(resp) or 5.0)
            return resp
        except httpx.HTTPError as e:
            error = type(e).__name__
            raise
        finally:
            if status is None or status >= 500:
                self.breaker.failure()
            else:
                self.breaker.success()
            if self.recorder:
                try:
                    self.recorder(tenant_ref=self.key_ref, method=method, path=path, status_code=status,
                                  latency_ms=int((time.monotonic() - started) * 1000), attempt=attempt, error=error,
                                  idempotency_key=idem)
                except Exception:  # keeping the log must never break the call
                    log.exception("could not record a TMS call")

    @staticmethod
    def _json(resp: httpx.Response) -> Any:
        return resp.json() if resp.content else {}  # ValueError on a broken body

    # ------------------------------------------------------------------ reads
    def get(self, path: str, params: dict | None = None) -> Any:
        last_error = "unknown"
        for attempt in range(self.max_retries + 1):
            pause = backoff_delay(attempt)
            try:
                resp = self._send("GET", path, params=params, attempt=attempt)
                if 400 <= resp.status_code < 500 and resp.status_code != 429:
                    raise TMSPermanentError(f"GET {path} -> {resp.status_code}", resp.status_code, resp.text[:500])
                if resp.status_code not in RETRYABLE_STATUS:
                    return self._json(resp)
                last_error = f"HTTP {resp.status_code}"
                if resp.status_code == 429:
                    pause = 0  # the limiter already waits as long as the server asked
            except httpx.HTTPError as e:
                last_error = type(e).__name__
            except ValueError:
                last_error = "invalid JSON body"
            if attempt == self.max_retries or pause > self._time_left():
                break
            self.sleep(pause)
        raise TMSUnavailable(f"GET {path} failed after {attempt + 1} attempts: {last_error}")

    def paginate(self, path: str, params: dict | None = None, page_size: int = 100, start_cursor: str | None = None,
                 on_page: Callable[[str | None], None] | None = None) -> Iterator[dict]:
        """Yield items across pages, for cursor-style and page-number-style APIs.

        `on_page(next_cursor)` runs after each page, so the caller can save its place.
        """
        from app.tms import adapter  # local import: adapter imports this module
        cursor, page = start_cursor, 1
        for _ in range(10_000):
            q = {"limit": page_size, **(params or {})}
            if cursor is not None:
                q[adapter.CURSOR_PARAM] = cursor
            else:
                q["page"] = page
            items, next_cursor, has_more = adapter.parse_page(self.get(path, q), page)
            yield from items
            if on_page:
                on_page(next_cursor)
            if next_cursor is not None and next_cursor != cursor:
                cursor = next_cursor
            elif has_more and items:
                page += 1
            else:
                return

    # ------------------------------------------------------------------ writes
    def write(self, method: str, path: str, body: dict, idempotency_key: str) -> Any:
        """Send one write, once. What the caller learns:
        returned -> it worked | TMSPermanentError -> refused | TMSUnavailable -> not processed | AmbiguousWrite -> unknown
        """
        try:
            resp = self._send(method, path, body=body, idem=idempotency_key)
        except httpx.HTTPError as e:
            raise AmbiguousWrite(f"{method} {path}: {type(e).__name__}")
        if resp.status_code == 429:
            raise TMSUnavailable(f"{method} {path} -> 429", 429, retry_after=_retry_after(resp))
        if resp.status_code >= 500 or resp.status_code == 409:  # 409: "already exists" may be our own lost write
            raise AmbiguousWrite(f"{method} {path} -> {resp.status_code}", resp.status_code)
        if resp.status_code >= 400:
            raise TMSPermanentError(f"{method} {path} -> {resp.status_code}", resp.status_code, resp.text[:500])
        try:
            return self._json(resp)
        except ValueError:
            raise AmbiguousWrite(f"{method} {path} -> {resp.status_code} with an unreadable body")


def record_call_to_db(**kw):
    """Default recorder: every TMS attempt goes to tms_calls (the audit trail)."""
    from app import db
    from app.models import TmsCall
    with db.SessionLocal() as s:
        s.add(TmsCall(**kw))
        s.commit()


def json_dumps_canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
