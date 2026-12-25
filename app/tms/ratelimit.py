"""Rate limiter for the TMS, one per API key.

The sandbox allows 30 requests a minute. We use at most TMS_RPM (25) in any 60 seconds and leave the
rest for others with the same key: the people who test us check the TMS with it too.

- First come, first served: every call books the next free moment, so nobody waits for ever.
- The first half of the minute's calls goes out at once. The rest is spread out. Otherwise a burst
  would use everything up and the next customer would wait for up to a minute.
"""
import threading
import time
from collections import deque

WINDOW_S = 60.5  # a little over a minute: requests need different times to arrive


class PacedLimiter:
    def __init__(self, limit: int, clock=time.monotonic):
        self.limit = max(2, int(limit))
        self.clock = clock
        self.booked: deque[float] = deque()  # the moments of the last calls, some of them still ahead of us
        self.paused_until = 0.0
        self.lock = threading.Lock()

    def pause(self, seconds: float):
        """The server said 429: nobody with this key calls before then."""
        with self.lock:
            self.paused_until = max(self.paused_until, self.clock() + seconds)

    def book(self, timeout: float) -> float | None:
        """Book the next free moment. -> seconds until then, or None if that is later than `timeout`."""
        with self.lock:
            now = self.clock()
            last = self.booked[-1] if self.booked else now
            t = max(now, last)
            while self.booked and t - self.booked[0] >= WINDOW_S:
                self.booked.popleft()
            free = self.limit - len(self.booked)
            if free == 0:
                t = self.booked[0] + WINDOW_S
            elif free <= self.limit // 2:
                t = max(now, last + (self.booked[0] + WINDOW_S - t) / (free + 1))  # spread what is left
            t = max(t, self.paused_until)
            if t - now > timeout:
                return None
            if free == 0:
                self.booked.popleft()  # its minute is over at t
            self.booked.append(t)
            return t - now

    def acquire(self, timeout: float, sleep=time.sleep) -> bool:
        wait = self.book(timeout)
        if wait is None:
            return False
        while wait > 0:
            sleep(wait)
            wait = self.paused_until - self.clock()  # a 429 may have arrived while we were waiting
        return True


_limiters: dict[str, PacedLimiter] = {}
_lock = threading.Lock()


def get_limiter(key_ref: str, rpm: int) -> PacedLimiter:
    with _lock:
        return _limiters.setdefault(key_ref, PacedLimiter(rpm))


def reset_limiters():
    with _lock:
        _limiters.clear()
