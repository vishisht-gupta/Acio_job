"""Understanding a message without a model. Runs on every message, before any LLM call.

    words.py    the message as whole words and clauses, and the phrase lists from lexicon.py
    when.py     days and times
    address.py  addresses
    rules.py    puts it together: what do they want, what do they ask, is it a YES?

A YES makes us write to the TMS, so is_yes() is strict: in doubt it is not a yes and we ask again.
If the result stays unclear, `unsure` is set and nlu.py may ask the LLM.
The behaviour is pinned by tests/test_nlu_cases.py.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from app.agent import lang
from app.agent import lexicon as lx
from app.agent.address import (NOT_THIS_PIN, PHONE_RE, PINCODE_RE, REST_IS_RIGHT, clean_address, find_landmark, is_fragment,
                               leads_somewhere, looks_like_address, merged, wrong_pincode)
from app.agent.when import ANY, Hit, find_days, find_times, reject
from app.agent.words import LEX, Words, covered, match_any, normalize, normalize_digits


@dataclass
class Nlu:
    language: str | None = None
    # what they want
    stop: bool = False
    abuse: bool = False
    yes: bool = False
    no: bool = False
    later: bool = False            # "busy now, will tell you later"
    wait: bool = False             # contains "wait", "let me check", "if ...": never a YES, whatever else it says
    send_it: bool = False          # "send it again"
    refuse: bool = False           # doesn't want the order
    keep: bool = False             # "don't cancel it"
    received: bool = False         # "I already got it"
    damaged: bool = False          # "the box was open"
    pickup: bool = False           # "I'll collect it myself"
    not_ordered: bool = False
    ordered: bool = False          # "yes, that's my order"
    family_ordered: bool = False   # "I didn't, my wife did"
    no_cash: bool = False
    want_prepaid: bool = False
    says_paid: bool = False        # "I already paid online"
    address_issue: bool = False    # "my address has changed"
    address_ok: bool = False       # "the address is correct"
    change: str | None = None      # "change the time": date | window | address | something
    no_attempt: bool = False       # "nobody came": disputes the courier's reason
    complaint: bool = False        # angry, but not insulting
    human: bool = False
    greeting: bool = False
    thanks: bool = False
    # notes for the courier
    call_first: bool = False
    alt_phone: str | None = None
    leave_with: str | None = None  # "the security guard"
    # questions
    refund_q: bool = False
    ask_amount: bool = False
    ask_who: bool = False
    ask_what: bool = False
    ask_when: bool = False
    ask_address: bool = False
    location: bool = False         # a map link, or "can I share my location?"
    ask_team: bool = False         # about the parcel, but only a person knows the answer
    # day and time
    date: date | None = None
    date_today: bool = False
    any_day: bool = False
    date_rejected: bool = False
    days_rejected: list = field(default_factory=list)
    window: str | None = None
    window_any: bool = False
    window_rejected: bool = False
    # address
    pincode: str | None = None
    pincode_only: bool = False     # "the pincode is wrong, it's 560037": the rest of the address stays
    same_pincode: bool = False     # asked for the pincode: "same", "don't know"
    rest_right: bool = False       # "the flat number is 7B, everything else is right"
    address_line: str | None = None
    landmark: str | None = None
    # bookkeeping
    unsure: bool = False
    source: str = "rules"

    def actionable(self) -> bool:
        """Did we learn something that moves the conversation forward?"""
        return any([self.yes, self.no, self.send_it, self.refuse, self.keep, self.received, self.damaged, self.pickup, self.not_ordered,
                    self.ordered, self.family_ordered, self.no_cash, self.want_prepaid, self.address_issue, self.address_ok, self.change,
                    self.date, self.date_today, self.any_day, self.date_rejected, self.window, self.window_any, self.window_rejected,
                    self.pincode, self.address_line, self.same_pincode])

    def note(self) -> bool:
        """Something for the courier. It comes along with an answer, it isn't one."""
        return bool(self.call_first or self.alt_phone or self.leave_with or self.landmark)

    def question(self) -> bool:
        return any([self.refund_q, self.ask_amount, self.ask_who, self.ask_what, self.ask_when, self.ask_address, self.location,
                    self.ask_team, self.says_paid, self.human])


# ------------------------------------------------------------------ the whole message
LINK = re.compile(r"https?://\S+|\b(?:maps\.app\.goo\.gl|goo\.gl)/\S+", re.I)
MAP_LINK = re.compile(r"goo\.gl/|google\.[a-z.]+/maps|maps\.google|maps\.apple|geo:-?\d", re.I)


def understand(text: str, today: date, awaiting: str | None = None, planned: date | None = None,
               address: str | None = None) -> Nlu:
    """One customer message, step by step. The order matters.
    `awaiting` is the question we asked last, `planned` and `address` the day and the new address agreed so far."""
    raw = LINK.sub(" ", text).strip()
    n = Nlu(language=lang.detect(raw), location=bool(MAP_LINK.search(text)))
    ws = Words(normalize(raw))
    _greeting(ws, n)                               # first: "good morning" is not a delivery time
    if not ws.w:
        return n
    if _off_topic(ws):
        _stop_and_abuse(raw, ws, n, talks_delivery=False)
        return n
    is_address = _numbers(raw, ws, n, today, awaiting)    # before days: "12/4 Nehru Street" is not the 12th of April
    hits = _days_and_times(ws, n, today, awaiting, is_address, planned)
    _notes(ws, n)
    if n.date_rejected and _somebody_is_home(ws):  # "I'm out tomorrow, but my mother is at home"
        n.date, n.date_rejected, n.days_rejected = max(n.days_rejected), False, []
    _stop_and_abuse(raw, ws, n, talks_delivery=bool(hits or is_address))
    if n.stop:                                     # nothing else counts any more, but "send it back" is for our team
        _wishes(ws, n, hits, awaiting)
        return n
    _wishes(ws, n, hits, awaiting)
    _money(ws, n, awaiting)
    _questions(ws, n, hits, awaiting)
    _yes_no_later(ws, n, hits)
    _place(raw, ws, n, hits, is_address, today, awaiting, address)
    if not (n.actionable() or n.note() or n.question() or n.later or n.greeting or n.thanks or n.no_attempt or n.complaint):
        n.ask_team = (bool(ws.asked) or ws.has("ASKING") or ws.w[0] in lx.ASKS_FIRST) and ws.has("ORDER_WORD")
    n.ask_team = n.ask_team or ws.has("OPEN_BOX")
    return n


def _greeting(ws: Words, n: Nlu) -> None:
    """Note greetings and thanks, and take "good morning" out of the message."""
    used = covered(ws.find("GREETING_TIMES"))
    ws.drop(used)
    n.greeting = bool(used) or (len(ws.w) <= 3 and ws.has("GREETING"))
    n.thanks = len(ws.w) <= 4 and ws.has("THANKS")


def _off_topic(ws: Words) -> bool:
    """ "What is the cricket score today?" But not "I was in a movie. Can you come tomorrow?"."""
    asks = ws.asked | {ws.clause[a] for a, _ in ws.find("ASKING")} | ({ws.clause[0]} if ws.w[0] in lx.ASKS_FIRST else set())
    return any(ws.clause[a] in asks for a, _ in ws.find("OFF_TOPIC")) and not any(ws.has(name) for name in ("SEND_IT", "COME", "ORDER_WORD", "ADDRESS_HINTS"))


def _numbers(raw: str, ws: Words, n: Nlu, today: date, awaiting: str | None) -> bool:
    """Phone number and pincode. -> does the message look like an address?"""
    if m := PHONE_RE.search(ws.text):
        n.alt_phone = m.group(1) + m.group(2)
    text = PHONE_RE.sub(" ", ws.text)
    pins = [m.group(1) for m in PINCODE_RE.finditer(text) if not NOT_THIS_PIN.search(text[:m.start()])]  # "560029, not 560034"
    if pins:
        n.pincode = pins[-1].replace(" ", "")
        n.pincode_only = ws.has("PINCODE_FIX")
    elif awaiting == "pincode" and (bad := re.search(r"(?<!\d)\d{4,8}(?!\d)", text)):
        n.pincode = bad.group(0)  # wrong length: keep it, the agent will say that it isn't right
    n.same_pincode = awaiting == "pincode" and not n.pincode and ws.has("SAME_PINCODE")
    is_address = looks_like_address(raw, ws, today)
    if not n.pincode and (is_address or awaiting == "address"):
        n.pincode = wrong_pincode(text)
    return is_address


def _days_and_times(ws: Words, n: Nlu, today: date, awaiting: str | None, is_address: bool, planned: date | None) -> list[Hit]:
    """Day and time the customer wants. -> all days and times that were mentioned, wanted or not."""
    numeric = awaiting not in ("address", "pincode") and not is_address  # may bare numbers be dates?
    found = find_days(ws, today, awaiting, numeric, planned)
    hits = found + find_times(ws, awaiting, not is_address, covered((h.start, h.end) for h in found))
    reject(ws, hits)
    days, times = ([h for h in hits if h.kind == kind and not h.rejected] for kind in ("day", "time"))
    no_days, no_times = ([h for h in hits if h.kind == kind and h.rejected] for kind in ("day", "time"))
    if days and no_days and not no_times:  # "not tomorrow, tomorrow is the wedding. Monday morning"
        days = [h for h in days if h.value not in {x.value for x in no_days}] or days
    if times and no_times and no_days and not days:
        days, no_days = no_days[-1:], []  # "tomorrow morning no, evening is fine": the day still stands
    pick = -1 if ws.has("CORRECTION") else 0  # "tomorrow, sorry, friday": the last one counts
    exact = [h for h in days if h.value != ANY]
    if len(exact) > 1:
        exact = _only_the_wanted(ws, exact)
    if exact:
        chosen = ([h for h in exact if h.value > today] or exact)[pick].value
        n.date, n.date_today = (chosen, False) if chosen > today else (None, True)
    elif days or (ws.has("ANY_DAY") and not is_address):
        n.any_day = True
    n.date_rejected = bool(no_days) and not days
    n.days_rejected = [h.value for h in no_days]
    if times:
        wanted = times[pick].value
        n.window_any, n.window_rejected = wanted == ANY, wanted == "out"
        n.window = wanted if wanted in lx.WINDOWS else None
    else:
        n.window_rejected = bool(no_times)
        n.window_any = awaiting == "window" and len(ws.w) <= 2 and ws.has("ANY_SHORT")
    if not found and any(not ws.negated(h, 3) for h in ws.find("AT_HOME") + _send_it(ws)) and ws.has("NOW"):
        n.date_today = True  # "send it now", "right now I am home"
    several = len({h.value for h in days}) > 1 or len({h.value for h in times}) > 1
    n.unsure = several or (n.date_rejected and len(ws.w) > 6)
    return hits


def _send_it(ws: Words) -> list[tuple[int, int]]:
    """Every "send it" that means the parcel, and not "send me the payment link"."""
    link = {ws.clause[a] for a, _ in ws.find("LINK_WORD")}
    return [h for h in ws.find("SEND_IT") if ws.clause[h[0]] not in link]


def _only_the_wanted(ws: Words, days: list[Hit]) -> list[Hit]:
    """Several days in one message: leave out the ones the customer only mentions."""
    back = lambda h: any(ws.clause[k] == ws.clause[h.start]
                         and (ws.w[k] in ("back", "return", "returning", "reach", "reaching") or k >= h.end and ws.follows(k, "BACK"))
                         for k in range(max(0, h.start - 3), min(len(ws.w), h.end + 3)))
    days = [h for h in days if not back(h)] or days[-1:]           # "back on Sunday, Monday works"
    days = [h for h in days if not (h.fixed or h.vague)] or days   # "away until Sunday, come on Tuesday"
    if not ws.has("CORRECTION"):                                   # "I have an exam tomorrow, send it on Sunday"
        come = {ws.clause[a] for a, _ in ws.find("SEND_IT") + ws.find("COME")}
        days = [h for h in days if ws.clause[h.start] in come] or days
    return days


def _notes(ws: Words, n: Nlu) -> None:
    """What the courier should know: call first, or give it to somebody."""
    n.call_first = bool(ws.said("CALL_FIRST"))
    keepers = ws.find("KEEPER")
    near = [i for h in ws.said("HAND_OVER") for i in range(*h)]
    if keepers and any(abs(i - a) <= 6 for i in near for a, _ in keepers):
        n.leave_with = ws.original(*keepers[0])


def _somebody_is_home(ws: Words) -> bool:
    there = [a for a, _ in ws.said("AT_HOME") + ws.said("HAND_OVER")]
    return any(0 < a - b <= 6 for a in there for b, _ in ws.find("HOUSEHOLD") + ws.find("SOMEBODY"))


def _asks_at_home(ws: Words) -> bool:
    """ "Need to talk to my husband first": not now, and not a wish for a person from our team."""
    return any(ws.clause[a] == ws.clause[b] and abs(a - b) <= 4 for a, _ in ws.find("TALK_TO") for b, _ in ws.find("HOUSEHOLD"))


MASKED_ABUSE = re.compile(r"\b(?:f[*@#$!]+(?:u|c|k|ck)*(?:ing)?|f[u*]c?k\w*|sh[*!@]t|b[*!@]tch\w*|a[*@$]{2}\w*|ch[*@#]+t?\w*"
                          r"|m[*@]+d\w*|b[*@]+nch\w*|b[*@]stard\w*|[bm]\.\s?c\.)(?!\w)", re.I)


NO_MORE = re.compile(r"\b(?:don'?t|do not|never|stop|quit)\s+(?:(?:ever|even|keep)\s+)?(?:text|messag|msg|sms|whatsapp|writ|contact|spam)"
                     r"|\b(?:don'?t|do not|never|stop|quit)\s+(?:(?:ever|even|keep)\s+)?send\w*\s+(?:\w+\s+){0,4}(?:text|messag|msg|sms|whatsapp)", re.I)


def _stop_and_abuse(raw: str, ws: Words, n: Nlu, talks_delivery: bool) -> None:
    about_parcel = {"order", "delivery", "parcel", "near", "opp", "ke", "paas", "pass", "ऑर्डर", "ஆர்டர்"} & set(ws.w)
    command = ws.has("STOP") and len(ws.w) <= 4 and not about_parcel and not ws.has("ADDRESS_HINTS")
    no_messages = not talks_delivery and any(  # a word for "message" close to "stop", "don't" or "not wanted"
        abs(a - b) <= 6 for a, _ in ws.find("MESSAGE_WORD") for b, _ in ws.find("STOP_WORD") + [h for h in ws.find("NOT_WANTED") if ws.w[h[0]] != "no"])
    no_calls = ws.has("STOP_CALLS") and not (talks_delivery or n.call_first or ws.has("SEND_IT") or ws.has("YES"))
    short_word = ws.has("ABUSE_SHORT") and (len(ws.w) <= 2 or n.language == "hinglish")
    n.abuse = not ws.has("ADDRESS_HINTS") and (ws.has("ABUSE") or short_word or bool(MASKED_ABUSE.search(raw)))
    n.stop = (command or no_messages or no_calls or ws.has("STOP_PHRASES") or bool(NO_MORE.search(ws.text)) or (ws.has("DISTURB") and not n.abuse)) and not ws.has("NOT_STOP")


def _wishes(ws: Words, n: Nlu, hits: list[Hit], awaiting: str | None) -> None:
    """Send it back, keep it, never ordered it, somebody at home ordered it, send it again, already got it."""
    w, wants_a_day = ws.w, n.date is not None or n.date_today
    not_a_return = covered(ws.find("COMING_BACK") + ws.find("WHO_CANCELLED"))  # "28 ko wapas aaunga", "who cancelled it?"
    cancel = [h for h in ws.find("CANCEL") if not set(range(*h)) & not_a_return]
    not_cancel = [h for h in cancel if ws.negated(h, 4)]
    clear = len(not_cancel) < len(cancel)
    n.keep = bool(not_cancel) and not clear
    # "vendam", "nahi chahiye": about the parcel, unless it is about a day, about a call, or part of "no change needed"
    day_clauses = {ws.clause[h.start] for h in hits}
    ignore = not_a_return | covered(ws.find("NO_PROBLEM"))
    not_wanted = [h for h in ws.find("NOT_WANTED")
                  if ws.clause[h[0]] not in day_clauses and not set(range(*h)) & ignore and _about_the_parcel(w, h[1])]
    no_use = any(not set(w[max(0, a - 2):a]) & set(lx.NOT_BEFORE) for a, _ in ws.find("NO_USE")) and not ws.said("SEND_IT")
    if awaiting == "prepaid_offer" and not_wanted and not clear:
        not_wanted, n.no = [], True  # turns down paying online, not the parcel
    n.refuse = clear or (bool(not_wanted or no_use) and not n.keep and not wants_a_day)

    family = any(x in lx.FAMILY_EN for x in w) or any(  # "bhai ne", but not "bhai," which only means "bro"
        ws.follows(i, "FAMILY") and ws.follows(i + 1, "FAMILY_LINK") for i in range(len(w) - 1))
    said_not = ws.has("NOT_ORDERED") or (awaiting == "not_ordered_check" and ws.has("NOT_ORDERED_SHORT"))
    only_checking = ws.has("HOLD") and not (wants_a_day or ws.has("SEND_IT"))  # "let me ask my wife"
    n.family_ordered = family and not only_checking and (said_not or awaiting == "not_ordered_check" or bool({"order", "ordered"} & set(w)))
    who = only_checking and bool(ws.asked or ws.has("ASKING"))  # "who ordered this? let me ask my wife"
    n.not_ordered = said_not and not (n.family_ordered or wants_a_day or who)
    if n.not_ordered or n.family_ordered:
        n.refuse = clear
    n.ordered = awaiting == "not_ordered_check" and not (said_not or n.refuse) and bool(ws.said("ORDERED"))

    something_else = {ws.clause[i] for i in range(len(w)) if ws.follows(i, "NOT_THE_PARCEL")}  # "I got your message"
    elsewhere = covered(ws.find("NO_USE"))  # "I bought it in a shop"
    got_it = [h for h in ws.said("RECEIVED") if ws.clause[h[0]] not in something_else and not set(range(*h)) & elsewhere]
    n.received = bool(got_it) and not (wants_a_day or n.window or ws.has("ASK_WHEN") or ws.has("NO_ATTEMPT"))
    if n.received:
        n.refuse = n.not_ordered = False
    n.damaged = bool(ws.said("DAMAGED"))
    n.pickup = ws.has("PICKUP")
    n.send_it = any(not ws.negated(h) for h in _send_it(ws)) and not (n.refuse or n.not_ordered or n.received)


def _about_the_parcel(w: list[str], end: int) -> bool:
    """What follows "I don't want" or "no need"? "to take it" is about the parcel, "to call" isn't."""
    if end < len(w) and w[end] == "to":
        return end + 1 < len(w) and w[end + 1] in lx.TAKE_IT
    return not lx.OTHER_NEED & set(w[end:end + 3])


def _money(ws: Words, n: Nlu, awaiting: str | None) -> None:
    w = ws.w
    n.refund_q = ws.has("REFUND")
    n.says_paid = bool(ws.said("PAID"))
    pays_cash = ws.has("PAY_CASH")
    cash = [i for i in range(len(w)) if ws.follows(i, "CASH")]
    missing = [i for i in range(len(w)) if ws.follows(i, "CASH_MISSING")]
    n.no_cash = not (n.refund_q or n.says_paid or pays_cash) and (
        ws.has("NO_CASH") or any(i != j and abs(i - j) <= 4 and ws.clause[i] == ws.clause[j] for i in cash for j in missing))
    # "I don't want to pay online", but not "I don't have cash can I pay online"
    turned_down = lambda h: ws.negated(h, 2, ["no"]) or ws.negated(h, 2 if set(cash) & set(range(h[0] - 4, h[0])) else 4)
    online = [h for h in ws.find("PREPAID") if not turned_down(h) and not lx.NOT_A_PAYMENT & set(w[h[1]:h[1] + 2])]
    n.want_prepaid = not n.says_paid and bool(online or (awaiting == "prepaid_offer" and ws.has("LINK_WORD")))
    if awaiting == "prepaid_offer" and pays_cash and not n.want_prepaid:
        n.no = True


def _address_is_fine(ws: Words) -> bool:
    """ "The address is correct", "pata to bilkul sahi hai", "I already gave the address". Not "address sahi karo"."""
    for a, b in ws.find("ADDRESS_NAME"):
        for i in range(b, min(b + 5, len(ws.w))):
            end = i + ws.follows(i, "RIGHT")
            if end > i and ws.clause[i] == ws.clause[a] and not ws.negated((i, end)) and not (end < len(ws.w) and ws.w[end] in lx.RIGHT_WHERE):
                return True
    return bool(ws.said("ADDRESS_FINE"))


def _questions(ws: Words, n: Nlu, hits: list[Hit], awaiting: str | None) -> None:
    n.address_issue = any(not ws.negated(h, 1) for h in ws.find("ADDRESS_WRONG"))  # "address galat nahi hai"
    n.address_ok = _address_is_fine(ws) and not n.address_issue
    n.no_attempt = ws.has("NO_ATTEMPT")
    n.complaint = ws.has("COMPLAINT")
    nobody = covered(ws.find("NO_ATTEMPT"))  # "nobody called me" doesn't ask for a call
    n.human = any(not set(range(*h)) & nobody for h in ws.find("HUMAN")) and not (n.call_first or n.alt_phone or _asks_at_home(ws))
    n.ask_what = ws.has("ASK_WHAT")
    n.ask_when = ws.has("ASK_WHEN") and not (n.date or n.date_today)
    n.ask_who = ws.has("ASK_WHO") and not n.ask_what
    n.ask_address = ws.has("ASK_ADDRESS")
    n.address_issue = n.address_issue and not n.ask_address  # "what is wrong with my address?"
    n.location = n.location or ws.has("LOCATION")
    n.ask_amount = ws.has("ASK_AMOUNT") and not (n.ask_when or n.no_cash or n.complaint)
    if not (hits or n.refuse) and (awaiting == "change" or ws.has("CHANGE")) and not ws.has("NO_PROBLEM"):  # "the time"
        what = [k for k in lx.CHANGE_WHAT if match_any(ws.w, LEX[f"CHANGE_{k}"]) and not (k == "address" and n.address_ok)]
        n.change = what[0] if what else "something" if ws.has("CHANGE") else None


# ------------------------------------------------------------------ yes, no, not now
def _yes_no_later(ws: Words, n: Nlu, hits: list[Hit]) -> None:
    about_time = covered((h.start, h.end) for h in hits)
    fine = covered(ws.find("NO_PROBLEM"))
    wants_to = covered(ws.find("WANTS_TO_CONFIRM"))  # "I'd like to confirm that", but not "I need to confirm with my wife"
    hold = [h for h in ws.find("HOLD") if not set(range(*h)) & (about_time | wants_to)]
    n.wait = bool(hold) or ws.has("KNOWS") or _asks_at_home(ws)
    decided = n.refuse or n.not_ordered or n.no_cash or n.no_attempt or n.received
    if not decided:
        # a "nahi" that belongs to a day ("kal nahi") is not an answer, except at the very beginning
        has_time = n.date or n.window or n.date_rejected or n.window_rejected
        no = [h for h in ws.find("NO") if not set(range(*h)) & (about_time | fine | covered(hold)) and (not has_time or h[0] == 0)]
        turned = ws.has("NOT_YES_PHRASES") or any(  # "not correct", "sahi nahi hai"
            ws.negated(h, 2, lx.NOT_BEFORE + ["no"]) for h in ws.find("YES") + ws.find("YES_WEAK") if not set(range(*h)) & (about_time | fine))
        if turned:
            n.no = True
        elif no and is_yes(ws, about_time | fine | covered(no), False):
            n.unsure = True  # "no, it's fine": ask again rather than guess
        elif no and (no[0][0] == 0 or len(ws.w) <= 4):
            n.no = True
        elif no:
            n.unsure = True  # "we don't live there any more" has a "not", but it isn't a no to our question
        else:
            changes = (n.change or n.address_issue) and not ws.has("DO_IT")  # "yes, change it" asks for something, "yes, update it" doesn't
            n.yes = not (n.wait or changes) and is_yes(ws, about_time | fine, bool(n.call_first or n.leave_with or n.alt_phone or ws.has("ON_TIME")))
    if n.yes:
        n.change, n.address_issue = None, False
    if ws.has("WILL_SEND") and not n.pickup:  # "will send it tonight": tonight we get an answer, not a visit
        n.date, n.date_today, n.window, n.send_it, n.yes = None, False, None, False, False
    if not (n.yes or n.no or n.actionable() or n.question()):
        n.later = bool(hold) or _asks_at_home(ws) or ws.has("BUSY") or ws.has("WILL_SEND")


def is_yes(ws: Words, known: set[int], adds_a_note: bool) -> bool:
    """Is this message a clear YES? `known`: words that belong to a day, a time or "no problem".

    A strong yes at the start is enough ("yes, I'll be at home"). A weak one ("fine", "right") only counts
    when there is nothing else in the message. A question, a condition or a "but" is never a yes.
    """
    strong, weak = sorted(ws.find("WANTS_TO_CONFIRM") + ws.find("YES")), ws.find("YES_WEAK") + ws.find("NO_PROBLEM")
    known = known | covered(h for name in ("YES", "YES_WEAK", "SEND_IT", "CALL_FIRST", "ON_TIME", "THANKS", "GREETING") for h in ws.find(name))
    small_talk = lambda i: i in known or ws.w[i] in lx.FILLER
    first = next((h for h in strong if all(map(small_talk, range(h[0]))) and (h[0] == 0 or ws.w[h[0]] not in lx.YES_ONLY_FIRST)), None)
    if first is None:
        if not weak or not all(map(small_talk, range(len(ws.w)))):
            return False
        first = weak[0]

    clause = ws.clause[first[0]]
    words = [i for i in range(len(ws.w)) if ws.clause[i] == clause and i not in known]
    if ws.asked & set(range(clause + 1)):  # "is this correct?", "which order? ok"
        return False
    if words and (ws.w[words[0]] in lx.ASKS_FIRST and words[0] <= first[0] or any(ws.follows(i, "ASKING") for i in words)):
        return False  # "are you sure", "yes what do you want"
    if ws.follows(first[1], "BUT") and not adds_a_note:
        return False  # "yes but call me first" only adds a note
    return True


def _place(raw: str, ws: Words, n: Nlu, hits: list[Hit], is_address: bool, today: date, awaiting: str | None,
           address: str | None) -> None:
    """The address line and the landmark."""
    adds = (address and not hits and awaiting in ("confirm", "pincode", "change")
            and (ws.has("ADDRESS_HINTS") or re.search(r"(?<!\d)\d{1,4}(?!\d)", ws.text)))
    if (awaiting == "address" or adds) and not is_address:  # we talk about it, so take shorter texts too, if they are nothing else
        something_else = any([n.yes, n.no and not adds, n.later, n.send_it, n.refuse, n.not_ordered, n.received, n.no_attempt, n.greeting,
                              n.address_issue, n.address_ok, n.alt_phone, n.question()])
        only_time = sum(h.end - h.start for h in hits) >= len(ws.w) - 1
        is_address = len(ws.w) >= 2 and not something_else and not only_time and leads_somewhere(clean_address(raw, today))
    if (is_address or awaiting in ("address", "pincode", "confirm", "change")) and (mark := find_landmark(normalize_digits(raw))):
        n.landmark = mark[0]
    line = clean_address(raw, today) if is_address else ""
    n.rest_right = bool(line and REST_IS_RIGHT.search(ws.text)) and not n.pincode
    if len(line) >= 4 and not (n.address_ok and not n.pincode):  # "address is correct, flat 301 only" is no new address
        n.address_line = merged(address, line, raw, bool(n.pincode) and not is_fragment(line)) if address else line
        n.yes = n.no = n.address_ok = n.pincode_only = n.later = False
    elif n.pincode_only:
        n.yes = n.no = False
