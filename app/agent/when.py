"""Days and times in a message.

find_days() and find_times() find everything that is mentioned. reject() then marks what the customer does not
want ("not tomorrow", "kal nahi") and drops the past ("kal koi nahi aaya tha" = nobody came yesterday).
"After the 28th" and "out of town till the 28th" become the 29th.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from app.agent import lexicon as lx
from app.agent.words import HOLIDAY, MONTH, NUMBER, Words, match_at, no_overlap

ANY = "any"


@dataclass
class Hit:
    kind: str           # day | time
    value: object       # a date, a window name, "any", or "out" (a time at which we don't deliver)
    start: int
    end: int
    rejected: bool = False
    fixed: bool = False  # "not in town till Sunday": the "not" is already used up
    vague: bool = False  # "at the weekend", "next week"


NUMERIC_DATE = re.compile(r"(?<![\d/.-])(\d{1,2})([/.-])(\d{1,2})(?:\2(\d{2,4}))?(?![\d/-])")
ORDINAL = re.compile(r"^(\d{1,2})(st|nd|rd|th)$")


def _next(day: int, month: int, today: date) -> date | None:
    """The next time this day comes. "24 Dec" on the 25th is next year, so we answer that it is too far away."""
    for year in (today.year, today.year + 1):
        try:
            if (d := date(year, month, day)) >= today:
                return d
        except ValueError:
            return None
    return None


def _number(tok: str) -> int | None:
    return int(tok) if tok.isdigit() and len(tok) <= 2 else NUMBER.get(tok)


def find_days(ws: Words, today: date, awaiting: str | None, numeric: bool, planned: date | None = None) -> list[Hit]:
    """Every day in the message. `numeric`: may bare numbers be dates? (not in an address)"""
    hits: list[Hit] = []
    w = ws.w

    def add(value, start, end, vague=False):
        if value:
            hits.append(Hit("day", value, start, end, vague=vague))

    for name, days in (("DAY_AFTER", 2), ("TOMORROW", 1), ("TODAY", 0), ("TONIGHT", 0)):
        for a, b in ws.find(name):
            add(planned + timedelta(days=1) if planned and w[a:b] == ["day", "after"] else today + timedelta(days=days), a, b)
    for a, b in ws.find("NEXT_DAY"):
        add((planned or today) + timedelta(days=1), a, b)
    monday = today + timedelta(days=7 - today.weekday())
    next_week = ws.find("NEXT_WEEK")
    for wd in range(7):
        for a, b in ws.find(f"WEEKDAY_{wd}"):
            add(monday + timedelta(days=wd) if next_week else today + timedelta(days=(wd - today.weekday()) % 7 or 7), a, b)
    if next_week and not hits:
        add(monday, *next_week[0], vague=True)
    for a, b in ws.find("WEEKEND"):
        add(next(d for k in range(1, 8) if (d := today + timedelta(days=k)).weekday() >= 5), a, b, vague=True)
    for i in range(len(w)):
        for (day, month), names in HOLIDAY.items():
            if n := match_at(w, i, names):
                add(_next(day, month, today), i, i + n)

    for i, tok in enumerate(w):
        # "2 din baad", "after 2 days", "two days from now", "2 நாள் கழித்து"
        n = _number(tok)
        if n and i + 1 < len(w) and ws.follows(i + 1, "DAY_UNIT"):
            j = i + 2 + (1 if i + 2 < len(w) and w[i + 2] in ("ke", "के") else 0)
            later = ws.follows(j, "LATER")
            first = i - 1 if i and w[i - 1] in ("in", "after", "within") else i
            if later or first < i:
                add(today + timedelta(days=n), first, j + later)
        # "25 dec", "dec 25", "25th", "25 tarikh", "25ஆம் தேதி"
        m = ORDINAL.match(tok)
        day = int(m.group(1)) if m else (int(tok) if tok.isdigit() and len(tok) <= 2 else None)
        if not day or not 1 <= day <= 31:
            continue
        end, ordinal = i + 1, bool(m)
        if m and end < len(w) and (ws.follows(end, "ADDRESS_HINTS") or w[end] in ("main", "stage", "time", "attempt", "one", "option", "wala")):
            continue  # "3rd floor", "2nd time"
        if end < len(w) and w[end] in ("th", "st", "nd", "rd", "ஆம்", "ம்"):
            ordinal, end = True, end + 1
        for month, names in MONTH.items():
            if end < len(w) and match_at(w, end, names):
                add(_next(day, month, today), i, end + 1)
            elif i and match_at(w, i - 1, names):
                add(_next(day, month, today), i - 1, end)
        if not numeric:
            continue
        word = ws.follows(end, "DATE_WORD")
        after = end + word
        only_number = awaiting == "date" and len(w) == 1
        # "28 ke baad" is a day, "6 ke baad" is a time
        big = day > 12 and any(ws.follows(after, name) for name in ("AFTER_LAST", "UNTIL_LAST", "BEFORE_LAST"))
        if ordinal or word or only_number or big or (after < len(w) and w[after] in ("ko", "को")):
            add(next((d for k in range(32) if (d := today + timedelta(days=k)).day == day), None), i, after)  # the next date with that number
    if numeric:
        for m in NUMERIC_DATE.finditer(ws.text):
            if awaiting == "window" and m.group(2) == "-" and not m.group(4):
                continue  # "2-4" is an answer about time
            d = _next(int(m.group(1)), int(m.group(3)), today) if 1 <= int(m.group(3)) <= 12 else None
            if d and (m.group(2) == "/" or m.group(4) or d <= today + timedelta(days=60)):  # "9-11" is more likely a time
                add(d, ws.index(m.start()), ws.index(m.end() - 1) + 1)
    keep = set(no_overlap([(h.start, h.end) for h in hits]))
    days = sorted((h for h in hits if (h.start, h.end) in keep), key=lambda h: h.start)
    _after_until_before(ws, days, today)
    return days


def _after_until_before(ws: Words, days: list[Hit], today: date) -> None:
    """ "after the 28th", "28 ke baad", "out of town till the 28th" -> the 29th.
    "before Monday", "at home till Monday" -> any day until then, so we can offer the first one."""
    for h in days:
        i = h.start - 1
        if i > 0 and ws.w[i] == "the":
            i -= 1
        first = ws.w[i] if i >= 0 else ""
        after = first in lx.AFTER_FIRST or ws.follows(h.end, "AFTER_LAST")
        until = first in lx.UNTIL_FIRST or ws.follows(h.end, "UNTIL_LAST")
        before = first in lx.BEFORE_FIRST or ws.follows(h.end, "BEFORE_LAST")
        here = [k for k in range(len(ws.w)) if ws.clause[k] == ws.clause[h.start]]
        away = any(ws.w[k] in lx.NOT_BEFORE or ws.w[k] in lx.AWAY or ws.follows(k, "NOT_AFTER") or ws.follows(k, "UNAVAILABLE") for k in here)
        away = away or (len(here) > 3 and not (ws.has("AT_HOME") or ws.has("SEND_IT")))  # "I am in Mumbai till the 28th"
        if after or (until and away):
            h.value, h.fixed = h.value + timedelta(days=1), True
        elif (until or before) and h.value > today + timedelta(days=1):
            h.value = ANY
    for a, _ in ws.find("AFTER_THAT"):  # "I'm back on the 28th, send it after that"
        that = [h for h in days if h.end <= a]
        if that and not that[-1].fixed:
            that[-1].value, that[-1].fixed = that[-1].value + timedelta(days=1), True


# ------------------------------------------------------------------ times
UNIT = r"(?:am|pm|baje|bje|o'?clock|बजे|mani|manikku|மணி[\u0b80-\u0bff]*(?!\s*நேர))"  # "ஒரு மணி நேரம்" is an hour, not one o'clock
RANGE = re.compile(rf"(?<![\d/])(\d{{1,2}})(?::\d{{2}})?\s*({UNIT})?\s*(?:to|till|until|-|–|se|and|से|முதல்|mudhal)\s*"
                   rf"(\d{{1,2}})(?::\d{{2}})?\s*({UNIT})?(?![\d/])(?!\s*(?:days?|din|दिन|naal|நாள்))")
CLOCK = re.compile(
    rf"(?<![\d/:.-])(?:\b(?P<rel>after|before|b4|around|by|at|about|past|post|till)\s+)?(?P<h>\d{{1,2}})(?:[:.](?P<m>\d{{2}}))?\s*(?P<u>{UNIT})?"
    r"(?:\s*(?P<post>ke baad|k baad|baad|se pehle|ke pehle|tak|के बाद|बाद|से पहले|तक|ku mela|mela|ku mel"
    r"|மேல்|க்கு மேல்|க்கு அப்புறம்|அப்புறம்|பிறகு|முன்|munnadi))?"
    r"(?!\s*(?:day|days|din|दिन|naal|நாள்|hour|hours|hrs|ghante|week|month|st\b|nd\b|rd\b|th\b|tarikh|tareekh|तारीख|தேதி|ஆம்|[/:-]?\d))")
BEFORE = {"before", "b4", "by", "till", "se pehle", "ke pehle", "tak", "से पहले", "तक", "முன்", "munnadi"}
AFTER = {"after", "post", "ke baad", "k baad", "baad", "के बाद", "बाद", "ku mela", "mela", "ku mel", "மேல்", "க்கு மேல்",
         "க்கு அப்புறம்", "அப்புறம்", "பிறகு"}
CLOCK_WORD = re.compile(rf"\d\s*{UNIT}")
HOURS = {"morning": (9, 12), "afternoon": (12, 16), "evening": (16, 20)}


def _window_at(h: int) -> str | None:
    return "morning" if 6 <= h < 12 else "afternoon" if 12 <= h < 16 else "evening" if 16 <= h <= 21 else None


def _window_between(start: int, end: int) -> str | None:
    """The delivery window that shares the most hours with "from 3 to 6". 6 hours or more: any window."""
    if end - start >= 6:
        return ANY
    shared = {name: min(end, b) - max(start, a) for name, (a, b) in HOURS.items()}
    best = max(shared, key=shared.get)
    return best if shared[best] > 0 else _window_at(start)


def _window_after(h: int) -> str | None:
    """ "after 3" is not our 12-4 window: three quarters of it are over by then. At least half has to be left."""
    return next((name for name, (a, b) in HOURS.items() if b - max(a, h) >= (b - a) / 2), _window_at(h))


def _window_before(h: int) -> str | None:
    """ "before 5" is our 12-4 window, not 4-8. At least three quarters have to be before that time."""
    return next((name for name, (a, b) in reversed(HOURS.items()) if min(b, h) - a >= 0.75 * (b - a)), _window_at(h - 1))


def _to_24h(h: int, unit: str | None) -> int:
    if unit == "pm":
        return h + 12 if h < 12 else h
    if unit == "am":
        return h % 12
    return h + 12 if 1 <= h <= 7 else h  # "5 baje" in delivery talk means 5 PM


def find_times(ws: Words, awaiting: str | None, numeric: bool, taken: set[int]) -> list[Hit]:
    """Every time of day in the message. `taken`: words that already belong to a day ("new year eve")."""
    hits: list[Hit] = []
    for name, value in [(f"WINDOW_{w}", w) for w in lx.WINDOWS] + [("TONIGHT", "evening"), ("ANY_TIME", ANY)]:
        hits += [Hit("time", value, a, b) for a, b in ws.find(name) if name == "TONIGHT" or not taken & set(range(a, b))]
    if not numeric:
        return hits
    in_words = {ws.clause[h.start]: h for h in hits}

    def add(value, m):
        a = ws.index(m.start())
        word = in_words.get(ws.clause[a])
        if word and (word.value, value) == ("afternoon", "evening"):
            word.value = value  # "after 4 in the afternoon", "late afternoon around 5"
        elif not word and a not in taken:  # "subah 7 baje": the word is clearer than the number
            hits.append(Hit("time", value or "out", a, ws.index(m.end() - 1) + 1))

    ranges = []
    for m in RANGE.finditer(ws.text):
        a, b, unit_a, unit_b = int(m.group(1)), int(m.group(3)), m.group(2), m.group(4)
        between = ws.text[:m.start()].rstrip().endswith(("between", "from")) or ws.text[m.end():].lstrip().startswith(lx.BETWEEN)
        if not (1 <= a <= 12 and 1 <= b <= 12) or not (unit_a or unit_b or between or awaiting == "window"):
            continue
        ranges.append(m.span())
        add(_window_between(a + 12 if not unit_a and unit_b == "pm" and a < b else _to_24h(a, unit_a), _to_24h(b, unit_b)), m)
    few = awaiting == "window" and len(re.findall(r"\d+", ws.text)) <= 2
    for m in CLOCK.finditer(ws.text):
        h, unit, rel, post = int(m.group("h")), m.group("u"), m.group("rel") or "", m.group("post") or ""
        i = ws.index(m.start("h"))
        alone = few or (taken and i not in taken and ws.clause.count(ws.clause[i]) == 1)  # "tomorrow. 11?"
        if any(a <= m.start("h") < b for a, b in ranges) or not 1 <= h <= 23 or not (unit or rel or post or m.group("m") or alone):
            continue
        h24 = _to_24h(h, unit) if h <= 12 else h
        near = [k for k in range(max(0, i - 3), min(len(ws.w), i + 4)) if ws.clause[k] == ws.clause[i]]
        nots = [k for k in range(max(0, i - 5), i) if ws.w[k] in ("not", "don't", "dont", "nahi", "नहीं")]
        if (rel in BEFORE or post in BEFORE) and nots:  # "not before 5" = after 5; the "not" is used up here
            hits.append(Hit("time", _window_after(h24) or "out", nots[0], ws.index(m.end() - 1) + 1, fixed=True))
        elif post not in BEFORE and any(ws.follows(k, "FROM_THEN_ON") for k in near):  # "back by 6"
            add(_window_after(h24), m)
        elif rel in BEFORE or post in BEFORE:
            add(_window_before(h24), m)
        elif rel in AFTER or post in AFTER:
            add(_window_after(h24), m)
        else:
            add(_window_at(h24), m)
    return hits


# ------------------------------------------------------------------ rejected and past
def reject(ws: Words, hits: list[Hit]) -> None:
    """Mark the days and times the customer said no to, and drop the ones in the past."""
    asks_politely = len(ws.w) > 1 and ws.w[0] in ("can't", "cant", "couldn't", "won't", "why") and ws.w[1] in ("you", "u", "we", "it", "they", "not")
    for c in set(ws.clause):
        idx = [i for i, x in enumerate(ws.clause) if x == c]
        here = sorted((h for h in hits if ws.clause[h.start] == c), key=lambda h: h.start)
        if not here:
            continue
        lo, hi = idx[0], idx[-1] + 1
        may_be_past = any(ws.w[h.start] in ("kal", "कल", "parso", "परसों", "परसो") for h in here if h.kind == "day")
        past = [k for k in range(lo, hi) if ws.follows(k, "PAST") and ws.w[k - 1] not in lx.SAID]  # not "maine kaha tha parso lana"
        if any(ws.follows(k, "YESTERDAY") for k in range(lo, hi)) or (may_be_past and past):
            for h in here:
                hits.remove(h)  # "kal koi nahi aaya tha": yesterday
            continue
        here = [h for h in here if not h.fixed]
        if asks_politely:
            continue
        # "at the office tomorrow, come on Sunday" and "kal office hai", but not "kal office hai, shaam ko aana"
        busy = any(h.kind == "day" and ws.clause[h.start] != c for h in hits) or not any(h.kind == "time" for h in hits)
        for k in range(lo, hi):
            target = None
            if ws.follows(k, "UNAVAILABLE") or (busy and ws.follows(k, "BUSY")):
                for h in here:
                    h.rejected = True
                continue
            after = [h for h in here if k < h.start <= k + 7]
            earlier = [h for h in here if h.end <= k and k - h.end <= 6]
            if ws.w[k] in lx.NOT_BEFORE:
                target = after[0] if after else (earlier[-1] if earlier else None)
            elif ws.follows(k, "NOT_AFTER"):
                target = earlier[-1] if earlier else (after[0] if after and ws.w[k] in ("mat", "मत") else None)
            if target:
                target.rejected = True
                rest = [h for h in here if h.kind == target.kind and h.start > target.start] if target.start > k else []
                for h in rest:  # "not on friday and saturday": both
                    if h.start - target.end > 1 or (h.start - target.end == 1 and ws.w[target.end] not in ("and", "or", "aur", "ya", "&", "और", "या")):
                        break
                    h.rejected, target = True, h
                for h in here:  # "tomorrow morning" is one thing: reject both halves
                    if h is not target and h.kind != target.kind and (abs(h.start - target.end) <= 1 or abs(target.start - h.end) <= 1):
                        h.rejected = True
