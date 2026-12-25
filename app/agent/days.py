"""Which days can we offer? Dellivery's rule: today to 3 days ahead, never on a Sunday. The TMS refuses anything else."""
from datetime import date, timedelta

from app import db

DAYS_AHEAD = 3
STARTS = {"morning": 9, "afternoon": 12, "evening": 16}  # when each time of day begins (India time)


def times_left(day: date) -> list[str]:
    """Today, only what hasn't begun yet can still be planned."""
    now = db.now_ist()
    return [name for name, hour in STARTS.items() if day > now.date() or now.hour < hour]


def possible_days() -> list[date]:
    days = [db.today_ist() + timedelta(days=n) for n in range(DAYS_AHEAD + 1)]
    return [d for d in days if d.weekday() != 6 and times_left(d)]


def next_day() -> date:
    """What we propose ourselves: the first possible day after today."""
    return next(d for d in possible_days() if d > db.today_ist())


def instead_of(sunday: date) -> date:
    """They want a Sunday: the day after it, if that isn't too far ahead, or else the last possible day before it."""
    days = possible_days()
    return next((d for d in days if d > sunday), days[-1])
