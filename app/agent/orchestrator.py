"""The conversation agent: a small state machine. No model decides anything here.

    start_conversation()  sends the right first message for the reason the delivery failed
    handle_inbound()      one customer message in, our replies out, including the TMS write

Two rules keep it safe:
  1. Nothing is written to the TMS before the customer says YES to a summary of it.
  2. A YES only counts for the plan we showed last. If anything changed, we show the new plan first.

What we know lives in `conversation.slots`:
    goal          None = don't know yet | "deliver" | "return"
    fix_address, prepaid                        what has to change besides the day
    date, window, address_line, pincode, landmark
    call_first, alt_phone, leave_with           notes for the courier
    awaiting      the question we asked last
    shown         id of the plan the customer was shown (rule 2)
    proposed      the time of day is our proposal, the customer hasn't named one
    flexible      they left the day or time to us; picky = they turned our proposal down
    misses        messages in a row we could not use
"""
import logging
import re
import threading
import time
from datetime import date, datetime, timedelta
from typing import Callable

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import brands, outbox, timeline
from app.agent import days, nlu, pincode, rules, safety
from app.agent.pii import Vault
from app.agent.templates import fmt_date, fmt_window, render
from app.config import settings
from app.db import insert_ignore, today_ist, utcnow
from app.models import (AWAITING_REPLY, CLOSED_ABUSE, COLLECTING, CONFIRMING, OPEN_STATES, OPTED_OUT, RESOLVED, RTO_CONFIRMED,
                        SUPERSEDED, WRITING_BACK, Conversation, LlmCall, Message, NdrEvent, OptOut, Outcome, Shipment)
from app.security import encrypt, phone_hash, sha
from app.tms.client import TMSClient, json_dumps_canonical

log = logging.getLogger("agent")

ClientFactory = Callable[[Conversation], TMSClient]

# --------------------------------------------------------------------------- one playbook per failure reason
CATEGORY_KEYWORDS = [  # looked up in "reason code + courier's remark". The first one that fits wins
    ("NOT_ORDERED", ["not ordered", "did not order", "not placed", "fake order"]),  # code CUSTOMER_REFUSED, only the remark tells
    ("NO_CASH", ["cod not ready", "cash"]),
    ("LATER", ["future delivery", "come later", "reschedul"]),
    ("ADDRESS", ["address", "pincode", "landmark", "locate"]),
    ("REFUSED", ["refus", "reject", "declin", "cancel"]),
    ("UNREACHABLE", ["unreach", "not reachable", "not available", "switched off", "no answer", "no response", "not at home", "door locked"]),
]
OPENING = {  # reason -> (first message, the question in it, what we already know)
    "UNREACHABLE": ("open_unreachable", "date", {"goal": "deliver"}),
    "ADDRESS": ("open_address", "address", {"goal": "deliver", "fix_address": True}),
    "NO_CASH": ("open_no_cash", "prepaid_offer", {"goal": "deliver"}),
    "LATER": ("open_later", "date", {"goal": "deliver"}),
    "NOT_ORDERED": ("open_not_ordered", "not_ordered_check", {}),
    "REFUSED": ("open_refused", "refusal_reason", {}),
    "OTHER": ("open_other", "date", {"goal": "deliver"}),
}
NEEDS = {"ADDRESS": "address_update", "NO_CASH": "prepaid_switch"}  # without this permission, the brand gets the general opening
# The TMS knows the language of about 7 in 10 customers. For the others the pincode has to do. The desk told us: Tamil Nadu
# writes Tamil, the north writes Hindi in English letters, and older customers in UP and Bihar use the Hindi script.
LANGUAGE_BY_PINCODE = [("ta", range(60, 65)), ("hi", [*range(20, 29), *range(80, 86)]), ("hinglish", [*range(11, 20), *range(30, 35), 40, *range(45, 50)])]
NAME_FALLBACK = {"en": "there", "hinglish": "ji", "hi": "जी", "ta": "நண்பரே"}
EMOJI = re.compile("(?:[\u2700-\u27bf\U0001F300-\U0001FAFF]\ufe0f?) ?")
CALL_NOTE = "Customer asks: please call before coming."

_locks = [threading.Lock() for _ in range(256)]


def conversation_lock(cid: str) -> threading.Lock:
    """One message at a time per chat, inside this process. The TMS writes are safe even without it (outbox claim)."""
    return _locks[hash(cid) % len(_locks)]


def categorize(reason_code: str | None, reason_text: str | None) -> str:
    t = f"{reason_code or ''} {reason_text or ''}".lower().replace("_", " ").replace("-", " ")
    return next((cat for cat, words in CATEGORY_KEYWORDS if any(w in t for w in words)), "OTHER")


def initial_language(shp: Shipment, cfg: dict) -> str:
    """For the first message. After that we follow the language the customer writes in."""
    region = int((shp.pincode or "0")[:2])
    guess = next((lang for lang, regions in LANGUAGE_BY_PINCODE if region in regions), None)
    return next((lang for lang in (shp.preferred_language, guess) if lang in cfg["languages"]), cfg["default_language"])


# --------------------------------------------------------------------------- sending
def is_opted_out(s: Session, shp: Shipment) -> bool:
    return bool(shp.phone_hash) and s.get(OptOut, (shp.tenant_ref, shp.phone_hash)) is not None


def plan_lines(conv: Conversation, shp: Shipment, values: dict, asking: bool) -> str:
    """The lines inside "confirm" and "done". They list exactly what build_actions() writes."""
    sl = conv.slots or {}
    pays_cash = is_cod(shp) and shp.cod_amount and not sl.get("prepaid")
    lines = [("line_slot", sl.get("date")), ("line_address", sl.get("fix_address")), ("line_landmark", sl.get("landmark")),
             ("line_prepaid" if asking else "line_payment_link", sl.get("prepaid")), ("line_alt_phone", sl.get("alt_phone")),
             ("line_leave_cash" if pays_cash else "line_leave_with", sl.get("leave_with")), ("line_note", sl.get("call_first"))]
    if asking:
        lines += [("line_far", moves_far(sl, shp)),
                  ("line_add_landmark", sl.get("fix_address") and not sl.get("landmark")), ("line_other_times", sl.get("proposed"))]
    return "\n".join(render(key, conv.language, **values) for key, wanted in lines if wanted)


def template_values(conv: Conversation, shp: Shipment, cfg: dict) -> dict:
    lang, sl = conv.language, conv.slots or {}
    pin, place, old_place = sl.get("pincode", ""), pincode.place(sl.get("pincode")), pincode.place(shp.pincode)
    phone, amount = sl.get("alt_phone", ""), int(shp.cod_amount or 0)
    order = [shp.item, f"COD ₹{amount}" if is_cod(shp) and amount else None]
    return {
        "name": (shp.customer_name or "").split()[0] if (shp.customer_name or "").strip() else NAME_FALLBACK[lang],
        "brand": cfg["display_name"], "order_ref": shp.awb,
        "amount": amount, "amount_text": f" ({', '.join(filter(None, order))})" if any(order) else "",
        "payment_link": (shp.raw or {}).get("payment_link") or "",
        "min_date": fmt_date(days.next_day(), lang), "days": " / ".join(fmt_date(d, lang) for d in days.possible_days()),
        "address": sl.get("address_line", ""), "landmark": sl.get("landmark", ""), "part": sl.get("address_part", ""),
        "pincode": pin, "place": place or pin, "pincode_place": f"{pin} ({place})" if place else pin,
        "old_place": f"{old_place or shp.city} ({shp.pincode})",
        "alt_phone": f"{phone[:5]} {phone[5:]}", "leave_with": sl.get("leave_with", ""),
        "date": fmt_date(sl["date"], lang) if sl.get("date") else "", "window": fmt_window(sl["window"], lang) if sl.get("window") else "",
    }


def moves_far(sl: dict, shp: Shipment) -> bool:
    return bool(sl.get("goal") == "deliver" and sl.get("fix_address") and sl.get("pincode")) and pincode.is_far(sl["pincode"], shp.pincode)


def is_cod(shp: Shipment) -> bool:
    return shp.payment_mode == "COD"  # else PREPAID, or PREPAID_PENDING until the customer has used the payment link


def send(s: Session, conv: Conversation, shp: Shipment, key: str, **extra) -> str | None:
    """The only place where the agent sends a message: checks the opt-out list and the promise filter every time."""
    if key != "stopped" and is_opted_out(s, shp):
        timeline.add(s, shp.id, conv.id, "SEND_SKIPPED_OPTED_OUT", template=key)
        return None
    cfg = brands.get_config(s, conv.brand_id)
    values = {**template_values(conv, shp, cfg), **extra}
    if key in ("confirm", "done"):
        values["details"] = plan_lines(conv, shp, values, asking=key == "confirm")
    text = render(key, conv.language, **values)
    if cfg["tone"] == "formal":
        text = EMOJI.sub("", text.replace(" ✅", "."))
    if bad := safety.violates(text):  # should never happen with fixed texts; if it does, the customer never sees it
        timeline.add(s, shp.id, conv.id, "SAFETY_BLOCK", template=key, matched=bad)
        text = render("no_refunds", conv.language, **values)
    s.add(Message(conversation_id=conv.id, direction="out", actor="agent", text=text, template_key=key))
    conv.last_outbound_at = utcnow()
    timeline.add(s, shp.id, conv.id, "MSG_OUT", actor="agent", template=key)
    return text


# --------------------------------------------------------------------------- start
def upsert_shipment(s: Session, tenant_ref: str, shp: dict, ev: dict) -> tuple[Shipment, NdrEvent]:
    awb = shp["awb"] or ev["awb"]
    sid, eid, brand_id = f"{tenant_ref}:{awb}", f"{tenant_ref}:{ev['event_id']}", shp.get("brand_id") or "default"
    brands.get_config(s, brand_id, shp.get("brand_name"))
    insert_ignore(s, Shipment, id=sid, tenant_ref=tenant_ref, awb=awb, brand_id=brand_id)
    row = s.get(Shipment, sid)
    for field in ("item", "customer_name", "phone", "pincode", "city", "cod_amount", "payment_mode", "raw"):
        setattr(row, field, shp.get(field))
    row.brand_id, row.address, row.preferred_language = brand_id, shp.get("address") or {}, shp.get("language")
    row.phone_hash, row.fetched_at = phone_hash(shp.get("phone")), utcnow()

    if s.get(NdrEvent, eid) is None:
        attempt = str(ev.get("attempt_no") or "")
        insert_ignore(s, NdrEvent, id=eid, tenant_ref=tenant_ref, event_id=ev["event_id"], awb=awb, reason_code=ev.get("reason_code"),
                      reason_text=ev.get("reason_text"), attempt_no=int(attempt) if attempt.isdigit() else None, raw=ev.get("raw") or {})
        timeline.add(s, sid, None, "NDR_RECEIVED", reason_code=ev.get("reason_code"), event_id=ev["event_id"])
    return row, s.get(NdrEvent, eid)


def start_conversation(s: Session, *, tenant_ref: str, tms_key: str | None, shipment: dict, event: dict, force_new: bool = False,
                       channel: str = "webchat", send_after: datetime | None = None) -> tuple[Conversation | None, list[str]]:
    """-> (conversation, messages). (None, []) if this event already has a chat; with `force_new` it gets another one."""
    shp, ev = upsert_shipment(s, tenant_ref, shipment, event)
    has_a_chat = s.scalar(select(Conversation.id).where(Conversation.dedupe_key == ev.id))
    if has_a_chat and not force_new:
        return None, []
    if channel != "eval":  # a new failed attempt, or ops start again: older chats about this parcel are out of date
        s.execute(update(Conversation).where(Conversation.shipment_id == shp.id, Conversation.state.in_(OPEN_STATES)).values(state=SUPERSEDED))
    cfg = brands.get_config(s, shp.brand_id)
    category = categorize(ev.reason_code, ev.reason_text)
    if category in NEEDS and NEEDS[category] not in cfg["allowed_actions"]:
        category = "OTHER"  # don't ask for an address we may not change
    key, awaiting, known = OPENING[category]
    conv = Conversation(tenant_ref=tenant_ref, shipment_id=shp.id, awb=shp.awb, ndr_event_id=ev.id, brand_id=shp.brand_id,
                        dedupe_key=None if has_a_chat or channel == "eval" else ev.id,
                        reason_category=category, state=AWAITING_REPLY, mode="agent", language=initial_language(shp, cfg), version=1,
                        slots={"awaiting": awaiting, **known}, channel=channel, send_after=send_after,
                        tms_key_enc=encrypt(tms_key) if tms_key else None)
    s.add(conv)
    s.flush()
    timeline.add(s, shp.id, conv.id, "CONVERSATION_STARTED", category=category, language=conv.language, channel=channel)
    if shipment.get("opted_out"):  # they said STOP somewhere else, and the TMS knows
        remember_opt_out(s, shp)
    if is_opted_out(s, shp):
        conv.state, conv.send_after = OPTED_OUT, None
        timeline.add(s, shp.id, conv.id, "SEND_SKIPPED_OPTED_OUT", template=key)
    text = send(s, conv, shp, key) if conv.state == AWAITING_REPLY and send_after is None else None
    s.commit()
    return conv, [text] if text else []


def send_opening(s: Session, conv: Conversation) -> str | None:
    """The first message of a chat that waited for the morning."""
    return send(s, conv, s.get(Shipment, conv.shipment_id), OPENING[conv.reason_category][0])


# --------------------------------------------------------------------------- a voice call for customers who don't reply
RINGS_FOR = timedelta(seconds=45)


def ring(s: Session, conv: Conversation, actor: str = "system") -> None:
    """Start the call: the customer's chat page rings (app/static/call.js). With a phone provider, this is
    the place to dial. The conversation after "hello" stays the same."""
    conv.call_at, conv.call_status = utcnow(), "ringing"
    timeline.add(s, conv.shipment_id, conv.id, "CALL_STARTED", actor=actor)


def is_ringing(conv: Conversation) -> bool:
    return conv.call_status == "ringing" and utcnow() - conv.call_at < RINGS_FOR


def call_event(s: Session, conversation_id: str, event: str, client_factory: ClientFactory) -> list[str]:
    """answered | declined | missed | ended, reported by the page. Picking up repeats the open question."""
    with conversation_lock(conversation_id):
        conv = s.get(Conversation, conversation_id)
        if conv is None:
            raise UnknownConversation(conversation_id)
        if conv.call_status != ("answered" if event == "ended" else "ringing"):
            return []  # a second tab, or a click after it stopped ringing
        t = Turn(s, conv, client_factory, patience_s=0)
        t.log(f"CALL_{event.upper()}", actor="customer")
        conv.call_status = event
        if event == "answered" and conv.mode == "agent" and conv.state in OPEN_STATES:
            if conv.language == "hinglish" and "hi" in t.cfg["languages"]:
                conv.language = "hi"  # voices can't read Hindi in English letters
            if conv.state == AWAITING_REPLY:
                t.say(OPENING[conv.reason_category][0])
            else:
                next_question(t)
        s.commit()
        return t.out


# --------------------------------------------------------------------------- one customer message
class UnknownConversation(Exception):
    pass


class Turn:
    """Everything we need while handling one message."""

    def __init__(self, s: Session, conv: Conversation, client_factory: ClientFactory, patience_s: float):
        self.s, self.conv, self.client_factory, self.patience_s = s, conv, client_factory, patience_s
        self.shp = s.get(Shipment, conv.shipment_id)
        self.cfg = brands.get_config(s, conv.brand_id)
        self.slots = dict(conv.slots or {})
        self.out: list[str] = []
        self.wants_money = False  # "give me a discount and I'll take it"

    def allowed(self, action: str) -> bool:
        return action in self.cfg["allowed_actions"]

    def log(self, event: str, **data):
        timeline.add(self.s, self.shp.id, self.conv.id, event, **data)

    def flag(self, event: str, **data):
        """Ask a person to look at this chat."""
        self.conv.needs_attention, self.conv.attention_reason = True, event
        self.log(event, **data)

    def say(self, key: str, **extra):
        self.conv.slots = dict(self.slots)  # the texts read the latest slots
        if text := send(self.s, self.conv, self.shp, key, **extra):
            self.out.append(text)

    def move(self, state: str, awaiting: str | None):
        if state != self.conv.state:
            self.log("STATE_CHANGED", **{"from": self.conv.state, "to": state})
        self.conv.state, self.slots["awaiting"] = state, awaiting
        self.conv.slots = dict(self.slots)

    def ask(self, awaiting: str, key: str, **extra) -> bool:
        self.move(COLLECTING, awaiting)
        self.say(key, **extra)
        return True

    def show_plan(self, key: str):
        self.slots["shown"] = plan_id(self.slots)
        self.move(CONFIRMING, "confirm")
        self.say(key)

    def ask_again(self):
        """They have seen the plan, but we have no clear answer yet."""
        self.say("confirm_rto" if self.slots["goal"] == "return" else "ask_yes_no")


def handle_inbound(s: Session, conversation_id: str, text: str, client_factory: ClientFactory, patience_s: float) -> list[str]:
    """`patience_s`: how long the caller waits for a TMS write before we go on in the background."""
    with conversation_lock(conversation_id):
        conv = s.get(Conversation, conversation_id)
        if conv is None:
            raise UnknownConversation(conversation_id)
        t = Turn(s, conv, client_factory, patience_s)
        text = (text or "").strip()[:2000]
        s.add(Message(conversation_id=conv.id, direction="in", actor="customer", text=text))
        conv.last_inbound_at = utcnow()
        t.log("MSG_IN", actor="customer")
        if conv.mode == "human":  # a person has this chat; only STOP is still handled automatically
            if rules.understand(text, today_ist()).stop:
                opt_out(t)
        else:
            step(t, understand(t, text))
        s.commit()
        return t.out


def understand(t: Turn, text: str) -> rules.Nlu:
    awaiting, today, day = t.slots.get("awaiting"), today_ist(), t.slots.get("date")
    n = rules.understand(text, today, awaiting, date.fromisoformat(day) if day else None, t.slots.get("address_line"))
    calls_so_far = t.slots.get("llm_calls", 0)
    if nlu.models() and nlu.should_ask(n, text, awaiting, calls_so_far):
        masked = Vault(known_names=[t.shp.customer_name or ""], codes=[t.shp.awb]).mask(text)
        t.s.commit()  # don't keep a database connection while the model thinks
        answer, calls = nlu.ask(masked, today, t.conv.reason_category, awaiting)
        t.slots["llm_calls"] = calls_so_far + len(calls)
        for c in calls:
            cost = (c["prompt_tokens"] * settings.llm_inr_per_1k_input + c["completion_tokens"] * settings.llm_inr_per_1k_output) / 1000
            t.s.add(LlmCall(conversation_id=t.conv.id, cost_inr=cost, **c))
        if answer:
            n = nlu.merge(n, answer, today, awaiting)
    t.log("UNDERSTOOD", source=n.source, awaiting=awaiting, date=str(n.date) if n.date else None, window=n.window,
          signals=[k for k, v in vars(n).items() if v is True],
          found=[k for k in ("address_line", "pincode", "landmark", "alt_phone", "leave_with") if getattr(n, k)])  # that, not what: no PII here
    return n


def step(t: Turn, n: rules.Nlu) -> None:
    conv, sl = t.conv, t.slots
    if n.language and n.language != conv.language and n.language in t.cfg["languages"]:
        t.log("LANGUAGE_SWITCHED", **{"from": conv.language, "to": n.language})
        conv.language = n.language
    if conv.state == OPTED_OUT or is_opted_out(t.s, t.shp):
        return t.flag("WROTE_AFTER_STOP")  # we stay silent; a person can decide
    if n.stop:
        return opt_out(t, n)
    if conv.state not in OPEN_STATES and not reopen(t, n):
        return
    if n.abuse and not n.actionable():
        t.flag("ABUSE")
        t.move(CLOSED_ABUSE, None)
        return t.say("abuse_close")
    if n.received:  # delivered without a scan, or somebody else took it: only a person can sort that out
        t.flag("SAYS_ALREADY_RECEIVED")
        t.move(COLLECTING, None)
        conv.mode = "human"
        return t.say("received_noted")

    awaiting, before = sl.get("awaiting"), facts(sl)
    if sl.get("date") and sl.get("window") not in [None, *days.times_left(date.fromisoformat(sl["date"]))]:  # a late YES to yesterday's plan
        sl["date"] = days.next_day().isoformat()
        t.say("today_not_possible")
    answer_questions(t, n)
    if n.later:  # "busy now, will tell you later": no pressure, the reminder comes by itself
        t.move(conv.state if awaiting == "confirm" else COLLECTING, awaiting)
        t.say("no_hurry")
        return t.ask_again() if awaiting == "confirm" else None
    if n.pickup and not wants_change(n):
        return t.move(COLLECTING, awaiting)  # a person arranges that
    if n.location and not n.address_line and t.allowed("address_update"):
        sl.update(goal="deliver", fix_address=True)
        return t.ask("address", "no_location")
    if choose_goal(t, n) or store_answers(t, n):
        return  # we already asked about a problem

    if facts(sl) != before or n.actionable() or n.note() or n.question() or n.greeting or n.thanks or n.no_attempt or n.complaint:
        sl["misses"] = 0
    else:
        missed(t)
    if awaiting == "confirm" and sl.get("shown") == plan_id(sl):
        # "cancel it" again, or "send it": as clear as a YES, as long as it fits the plan and has no "if" or "wait".
        # Only if the rules read it. What the model thinks can never confirm anything
        insists = n.source == "rules" and not n.wait and (n.refuse or n.not_ordered if sl["goal"] == "return" else n.send_it)
        only_the_address = n.address_ok and not sl.get("fix_address")  # "yes, the address is correct" says nothing about the day
        if (n.yes and not only_the_address) or insists:
            return commit(t)
        if n.no or n.change == "something":
            t.ask("change", "ask_change")
        elif facts(sl) != before:  # a landmark or a note was added: show that we got it
            next_question(t)
        else:
            t.ask_again()
        return
    next_question(t)


# --------------------------------------------------------------------------- parts of a turn
def facts(slots: dict) -> dict:
    return {k: v for k, v in slots.items() if k not in ("awaiting", "shown", "misses", "no_address", "llm_calls", "pending_told") and v}


def wants_change(n: rules.Nlu) -> bool:
    """Another day, time or address."""
    return any([n.date, n.date_today, n.any_day, n.window, n.window_any, n.want_prepaid, n.address_line, n.address_issue])


def wants_delivery(n: rules.Nlu) -> bool:
    return wants_change(n) or any([n.send_it, n.keep, n.ordered, n.family_ordered])


def opt_out(t: Turn, n: rules.Nlu | None = None) -> None:
    """STOP: remember the phone number, and end every open chat with this customer, not only this one."""
    if t.s.scalar(select(Outcome.id).where(Outcome.conversation_id == t.conv.id, Outcome.type == "OPTED_OUT")):
        return  # they say it again: nothing left to do, and nothing to answer
    if n and (n.refuse or n.not_ordered):  # "don't write to me again, just send it back"
        t.flag("RETURN_NEEDS_A_PERSON")
    remember_opt_out(t.s, t.shp)
    t.log("OPTED_OUT")
    if t.conv.state not in (WRITING_BACK, RESOLVED, RTO_CONFIRMED):  # what is agreed stays agreed, and stays a rescue
        t.move(OPTED_OUT, None)
    t.say("stopped")
    parcels = select(Shipment.id).where(Shipment.tenant_ref == t.shp.tenant_ref, Shipment.phone_hash == t.shp.phone_hash)
    others = t.s.execute(select(Conversation).where(Conversation.shipment_id.in_(parcels), Conversation.id != t.conv.id,
                                                    Conversation.state.in_(OPEN_STATES))).scalars().all() if t.shp.phone_hash else []
    for conv in others:
        conv.state, conv.send_after = OPTED_OUT, None
    for conv in {c.shipment_id: c for c in [*others, t.conv]}.values():  # the TMS wants to know it for every parcel
        outcome = Outcome(conversation_id=conv.id, type="OPTED_OUT", version=conv.version)
        t.s.add(outcome)
        t.s.flush()
        outbox.enqueue(t.s, conv, outcome, [("opt_out", {})])
        send_to_tms(t, outcome)


def remember_opt_out(s: Session, shp: Shipment) -> None:
    if shp.phone_hash:
        insert_ignore(s, OptOut, tenant_ref=shp.tenant_ref, phone_hash=shp.phone_hash, awb=shp.awb)


def reopen(t: Turn, n: rules.Nlu) -> bool:
    """A message in a chat that had ended. True = go on with the normal flow."""
    conv, sl = t.conv, t.slots
    offered = conv.state == RESOLVED and sl.get("awaiting") == "confirm"  # address or payment are done, "how about tomorrow?" is still open
    change = wants_change(n) or any([n.refuse, n.not_ordered, n.no_cash, n.pincode, n.change]) or (offered and (n.yes or n.no or n.send_it))
    if conv.state == WRITING_BACK:  # the last write isn't settled: we can't take a change now, but a person will see it
        if change or n.note():
            t.flag("CHANGE_DURING_WRITE")
        t.say("writeback_pending")
        return False
    if conv.state in (RESOLVED, RTO_CONFIRMED) and not change:
        answer_questions(t, n)
        if n.note():  # writing the same date again only for a note would look like a second reschedule
            t.flag("NOTE_AFTER_BOOKING")
            t.say("note_for_team")
        elif conv.state == RTO_CONFIRMED and wants_delivery(n):
            change = True
        elif not t.out:
            t.say("welcome" if n.thanks or n.yes or n.received else "already_rto" if conv.state == RTO_CONFIRMED else "propose_slot" if offered else "already_done")
        if not change:
            return False
    if conv.state == RTO_CONFIRMED:
        t.say("already_rto")
        if wants_delivery(n):
            t.flag("WANTS_DELIVERY_AFTER_RETURN")  # a parcel on its way back can't be stopped by the agent
            t.say("human_handoff")
        return False
    if conv.state == RESOLVED:
        conv.version, conv.desk_at = conv.version + 1, None  # a new decision gets its own idempotency keys
        sl.update(goal="deliver", fix_address=False, prepaid=False, flexible=False, picky=False)
        if offered and n.no and not (wants_change(n) or n.refuse or n.not_ordered):  # "how about tomorrow evening?" "no"
            sl.update(date=None, window=None, picky=True)
            return not t.ask("date", "ask_date")
    if conv.state == CLOSED_ABUSE and (n.abuse or not (n.actionable() or n.human)):
        return False
    t.log("REOPENED", version=conv.version)
    t.move(CONFIRMING if offered else COLLECTING, sl.get("awaiting"))
    return True


def answer_questions(t: Turn, n: rules.Nlu) -> None:
    """Short answers from the shipment itself. Never a word about refunds, except that we can't help with them."""
    if n.refund_q:
        t.wants_money = True
        t.say("no_refunds")
    if n.ask_amount and not is_cod(t.shp):
        t.say("line_payment_link" if (t.shp.raw or {}).get("payment_link") else "answer_paid")
    elif n.ask_amount and t.shp.cod_amount:
        t.say("answer_amount")
    elif n.ask_who or n.ask_what or n.ask_amount:
        t.say("answer_who")
    if n.ask_when and t.conv.state in OPEN_STATES:
        t.say("answer_when")
    if n.ask_address and t.shp.pincode:
        t.say("answer_address")
    if n.says_paid:
        t.flag("SAYS_ALREADY_PAID")
        t.say("says_paid_noted" if is_cod(t.shp) and t.shp.cod_amount else "answer_paid")
    if n.ask_team:
        t.flag("QUESTION_FOR_TEAM")
        t.say("question_for_team")
    if (n.no_attempt or n.complaint) and not t.slots.get("disputed"):
        t.slots["disputed"] = True
        # "nobody came": ops need to see how often couriers report visits that didn't happen
        t.flag("ATTEMPT_DISPUTED" if n.no_attempt else "COMPLAINT")
        t.say("sorry_no_attempt")
    if n.damaged:
        t.flag("PARCEL_DAMAGED")
        t.say("sorry_damaged")
    if n.human:
        t.flag("HUMAN_REQUESTED")
        t.say("human_handoff")
    if n.pickup:
        t.flag("WANTS_TO_COLLECT_IT")
        t.say("note_for_team")


def choose_goal(t: Turn, n: rules.Nlu) -> bool:
    """What are we working towards? True = we already asked something."""
    sl, awaiting = t.slots, t.slots.get("awaiting")

    # send it back?
    said_no = n.no and not n.family_ordered and awaiting in ("not_ordered_check", "date")  # "when shall we come?" "no"
    if n.refuse or n.not_ordered or said_no or (n.damaged and not wants_delivery(n)):
        if not t.allowed("rto"):
            t.flag("RETURN_NEEDS_A_PERSON")
            t.say("human_handoff")
            return True
        sl["goal"] = "return"
        not_theirs = n.not_ordered or awaiting == "not_ordered_check"
        sl.setdefault("return_reason", "Customer did not order it" if not_theirs else "Parcel is damaged" if n.damaged else "Customer does not want it")
        return False
    if sl.get("goal") == "return" and (wants_delivery(n) or n.no):  # "no, don't cancel" / "deliver it tomorrow then"
        sl["goal"] = "deliver"
        sl.pop("return_reason", None)

    # pay online?
    if n.no_cash and not (n.want_prepaid or n.date or n.window) and is_cod(t.shp) and t.allowed("prepaid_switch") and not sl.get("prepaid"):
        sl["goal"] = "deliver"
        return t.ask("prepaid_offer", "offer_prepaid")
    if n.want_prepaid or (awaiting == "prepaid_offer" and n.yes):
        if is_cod(t.shp) and t.allowed("prepaid_switch"):
            sl["prepaid"] = True
        else:
            t.say("prepaid_not_available" if is_cod(t.shp) else "answer_paid")

    # another address?
    if n.address_ok and sl.get("fix_address") and not sl.get("address_line"):
        sl["fix_address"] = False  # "the address is correct": try it again, but let ops know
        t.flag("ADDRESS_SAID_TO_BE_CORRECT")
    elif n.address_issue or n.change == "address" or n.pincode_only or (n.address_line and (n.pincode or n.rest_right)):
        if t.allowed("address_update"):
            sl["fix_address"] = True
            if not (n.address_line or n.pincode):
                for k in ("address_line", "address_part", "pincode", "landmark"):
                    sl.pop(k, None)
        else:
            t.flag("ADDRESS_CHANGE_NEEDS_A_PERSON")
            t.say("human_handoff")

    # nothing decided yet (the parcel was refused, or "not ordered")
    if sl.get("goal") is None:
        if wants_delivery(n) or n.yes or n.no_cash:
            sl["goal"] = "deliver"
        elif awaiting == "refusal_reason" and not (n.no or n.greeting or (n.question() and not n.ask_team)):
            sl["goal"] = "deliver"  # some other reason ("I was in a meeting"): offer a new day
    return False


def store_answers(t: Turn, n: rules.Nlu) -> bool:
    """Check what the customer gave us and keep it. True = we already asked about a problem."""
    sl, awaiting = t.slots, t.slots.get("awaiting")
    if n.call_first:
        sl["call_first"] = True
    if n.alt_phone and not (t.shp.phone or "").endswith(n.alt_phone):
        sl["alt_phone"] = n.alt_phone
    if n.leave_with:
        sl["leave_with"] = n.leave_with
    if sl.get("goal") != "deliver":
        return False
    if n.window:
        sl.update(window=n.window, proposed=False, picky=False)
    possible = days.possible_days()
    if n.date and n.date.weekday() == 6:
        sl.update(date=days.instead_of(n.date).isoformat(), picky=False)
        t.say("no_sunday")
    elif n.date in possible:
        sl.update(date=n.date.isoformat(), picky=False)
    if n.date_today:
        today = today_ist()
        left = days.times_left(today) if today in possible else []
        if left and sl.get("window") in [None, *left]:
            sl.update(date=today.isoformat(), window=sl.get("window") or left[-1])
        else:
            sl["date"] = days.next_day().isoformat()
            t.say("today_not_possible")
    not_that_day = n.date_rejected and (not sl.get("date") or date.fromisoformat(sl["date"]) in n.days_rejected)
    for gone, slot in ((not_that_day or n.change == "date", "date"), (n.window_rejected or n.change == "window", "window")):
        if gone:
            sl.pop(slot, None)
            sl["picky"], sl["flexible"] = True, False  # don't propose the same thing again
    if any([n.any_day, n.window_any, n.keep, n.send_it, n.ask_when, n.address_ok, n.ordered, n.family_ordered, n.yes and awaiting != "confirm"]):
        sl["flexible"], sl["picky"] = True, False
    if n.landmark:
        sl["landmark"] = n.landmark[:80]
    if (wants_delivery(n) or n.yes) and not (n.address_line or n.pincode):
        stop_asking(t)
    if sl.get("fix_address") and address_problem(t, n):
        return True
    if n.date and n.date.weekday() != 6 and n.date not in possible:
        return t.ask("date", "date_too_far")
    return False


def stop_asking(t: Turn) -> None:
    """ "Tomorrow evening" is no answer to "which address?", but we don't ask for ever. What we have on file has to do
    then, and the customer sees it in the plan before the YES."""
    sl, awaiting = t.slots, t.slots.get("awaiting")
    if awaiting == "address" and sl.get("fix_address") and not (sl.get("address_line") or sl.get("address_part")):
        sl["no_address"] = sl.get("no_address", 0) + 1
        if sl["no_address"] == 2:
            sl["fix_address"] = False
            t.flag("ADDRESS_NOT_GIVEN")
    elif awaiting == "pincode" and not (sl.get("pincode") or sl.get("odd_pincode")):
        sl["pincode"] = t.shp.pincode


def address_on_file(shp: Shipment) -> str:
    """The old address as one line, without city and pincode. For "only the pincode was wrong"."""
    wanted = ("line", "street", "address", "house", "area", "locality")
    return ", ".join(str(v).strip() for k, v in (shp.address or {}).items() if v and any(word in k.lower() for word in wanted))


def address_problem(t: Turn, n: rules.Nlu) -> bool:
    """Put the new address together. Customers often send it in pieces. True = we asked for something."""
    sl, awaiting = t.slots, t.slots.get("awaiting")
    old, new = sl.get("address_line", ""), n.address_line or ""
    part = sl.pop("address_part", "")
    if n.pincode_only and not (old or new or part):
        new = address_on_file(t.shp)
    elif n.rest_right and new and not old:  # "the flat number is 7B, everything else is right"
        new, sl["pincode"] = ", ".join(filter(None, [new, address_on_file(t.shp)])), t.shp.pincode
    elif part:  # we asked for the rest. If nothing more came, the street on file has to do
        new = ", ".join(filter(None, [part, new or address_on_file(t.shp)]))
    elif new and not old and rules.is_fragment(new):  # "Flat 9A"
        sl["address_part"] = new
        if n.pincode and not pincode_problem(t, n.pincode):
            sl["awaiting"] = "address"
        return t.ask("address", "ask_rest")
    if new:
        sl["address_line"] = new[:300]

    odd = sl.get("odd_pincode") if awaiting == "pincode" and n.yes else None
    pin = n.pincode or odd or (t.shp.pincode if n.same_pincode else None)
    return bool(pin) and pin != sl.get("pincode") and pincode_problem(t, pin)


def pincode_problem(t: Turn, pin: str) -> bool:
    """Do we deliver there? The TMS knows, and it refuses an address with any other pincode. True = we asked again."""
    sl = t.slots
    if len(pin) != 6:
        return t.ask("pincode", "bad_pincode")
    if pin != t.shp.pincode:
        t.s.commit()  # never wait for the TMS with an open transaction
        client = t.client_factory(t.conv)
        client.give_up_at = time.monotonic() + 10
        served, known, insists = pincode.serviceable(pin, client), pincode.exists(pin), sl.get("odd_pincode") == pin
        if not served and not known and not insists:  # India Post doesn't know it either: a typo?
            sl["odd_pincode"] = pin
            return t.ask("pincode", "bad_pincode")
        if served is False:
            sl.pop("pincode", None)
            return t.ask("address", "not_serviceable", pincode=pin)
    sl.update(pincode=pin, city=pincode.district(pin) if pincode.is_far(pin, t.shp.pincode) else None)
    return False


def missed(t: Turn) -> None:
    """We could not use this message. Say so once; the second time ask a person, and stop insisting."""
    sl = t.slots
    sl["misses"] = sl.get("misses", 0) + 1
    if sl["misses"] == 1:
        return t.say("off_topic")
    if sl["misses"] == 2:
        t.flag("NOT_UNDERSTOOD")
        t.say("not_understood")
    if sl.get("awaiting") == "window":
        sl["flexible"] = True        # propose a time instead of asking a third time
    if sl.get("awaiting") == "address":
        sl["fix_address"] = False    # try the address on file; ops are already looking
    if sl.get("awaiting") == "pincode":
        sl["pincode"] = t.shp.pincode  # keep the new address, with the old pincode. They see it before they confirm


def next_question(t: Turn) -> None:
    """Ask for the next missing thing, or show the plan. What we can propose, we don't ask: every extra
    question loses customers, and they see and confirm the plan anyway."""
    sl, awaiting = t.slots, t.slots.get("awaiting")
    if t.wants_money and awaiting in ("refusal_reason", "prepaid_offer") and not any(sl.get(k) for k in ("date", "window", "prepaid")) and sl.get("goal") != "return":
        t.ask("refusal_reason", "deliver_or_return")  # "give me a discount and I'll take it": without one there are only these two ways
    elif sl.get("goal") is None:
        if t.conv.reason_category == "NOT_ORDERED":
            t.ask("not_ordered_check", "not_ordered_check")
        else:
            t.ask("refusal_reason", "ask_refusal_reason")
    elif sl["goal"] == "return":
        t.show_plan("confirm_rto")
    elif sl.get("fix_address") and not sl.get("address_line"):
        t.ask("address", "ask_address")
    elif sl.get("fix_address") and not sl.get("pincode"):
        t.ask("pincode", "ask_pincode")
    elif (sl.get("fix_address") or sl.get("prepaid")) and not (sl.get("date") or sl.get("window")):
        t.show_plan("confirm")  # first the address or the payment. We talk about the day when that is done
    else:
        if not sl.get("picky"):
            if not sl.get("date") and any(sl.get(k) for k in ("flexible", "window")):
                sl["date"] = days.next_day().isoformat()
            if sl.get("date") and not sl.get("window"):
                sl["window"], sl["proposed"] = t.cfg["default_window"], True
        if not sl.get("date"):
            t.ask("date", "ask_date")
        elif not sl.get("window"):
            t.ask("window", "ask_window")
        else:
            t.show_plan("confirm")


# --------------------------------------------------------------------------- YES -> outcome -> TMS
def build_actions(sl: dict) -> list[tuple[str, dict]]:
    """The TMS writes a YES stands for, in order: the address before the new attempt that needs it. The payment
    comes last: if that change fails, the new attempt is booked anyway and a person sorts out the payment."""
    if sl.get("goal") == "return":
        return [("rto", {"reason": sl.get("return_reason", "Customer does not want it")})]
    actions = []
    if sl.get("fix_address"):
        actions.append(("address_update", {k: sl.get(k) for k in ("address_line", "pincode", "city", "landmark")}))
    notes = [CALL_NOTE] if sl.get("call_first") else []
    if sl.get("alt_phone"):
        notes.append(f"New phone number: {sl['alt_phone']}.")
    if sl.get("leave_with"):
        notes.append(f"If nobody is there, hand it to: {sl['leave_with']}.")
    if sl.get("landmark") and not sl.get("fix_address"):
        notes.append(f"Landmark: {sl['landmark']}")
    if sl.get("date") and sl.get("window"):
        actions.append(("reattempt", {"date": sl["date"], "window": sl["window"], **({"note": " ".join(notes)} if notes else {})}))
    if sl.get("prepaid"):
        actions.append(("prepaid_switch", {}))
    return actions


def plan_id(sl: dict) -> str:
    """What the customer says YES to: day, time, address, payment, return. Notes for the courier and a landmark don't
    change that. "Yes, and please call me first" is a YES, and the note goes out with it."""
    agreed = [(action, {k: v for k, v in payload.items() if k not in ("note", "landmark")}) for action, payload in build_actions(sl)]
    return sha(json_dumps_canonical(agreed))[:12]


def outcome_type(sl: dict) -> str:
    if sl.get("goal") == "return":
        return "RTO_CONFIRMED"
    return "ADDRESS_UPDATED" if sl.get("fix_address") else "PREPAID_SWITCH" if sl.get("prepaid") else "REATTEMPT_SCHEDULED"


def commit(t: Turn) -> None:
    """The customer said YES to the plan they saw."""
    s, conv, sl = t.s, t.conv, t.slots
    if moves_far(sl, t.shp):
        t.flag("PINCODE_IN_OTHER_REGION")  # the customer has seen both places and said yes. Ops should still know
    actions = build_actions(sl)
    outcome = Outcome(conversation_id=conv.id, type=outcome_type(sl), version=conv.version, payload=dict(actions))
    s.add(outcome)
    s.flush()
    conv.outcome_type = outcome.type
    t.log("OUTCOME_CONFIRMED", type=outcome.type, version=outcome.version, actions=[a for a, _ in actions])
    outbox.enqueue(s, conv, outcome, actions)
    t.move(WRITING_BACK, None)
    t.out += finalize(s, conv, t.shp, outcome, send_to_tms(t, outcome))


def send_to_tms(t: Turn, outcome: Outcome) -> str:
    """-> confirmed | failed | superseded | pending. The decision and its writes are stored before we talk to the TMS."""
    t.s.commit()
    try:
        return outbox.dispatch_outcome(t.s, outcome.id, t.client_factory(t.conv), t.patience_s)
    except Exception:
        log.exception("write-back crashed; the scheduler will continue it")
        t.s.rollback()
        return "pending"


def finalize(s: Session, conv: Conversation, shp: Shipment, outcome: Outcome, status: str) -> list[str]:
    """Tell the customer how the write ended. One UPDATE decides who does it, so nobody hears it twice."""
    if status == "pending":
        if (conv.slots or {}).get("pending_told"):
            return []
        conv.slots = {**(conv.slots or {}), "pending_told": True}
        return [m for m in [send(s, conv, shp, "writeback_pending")] if m]
    if status == "superseded":
        return []
    returned = outcome.type == "RTO_CONFIRMED"
    end = {"confirmed": dict(state=RTO_CONFIRMED if returned else RESOLVED, resolved_at=utcnow()),
           "failed": dict(mode="human", needs_attention=True, attention_reason="TMS_WRITE_FAILED")}[status]  # a person finishes what we can't
    s.commit()
    first = [Conversation.mode == "agent"] if status == "failed" else []  # a failure doesn't change the state, only the mode
    won = s.execute(update(Conversation).where(Conversation.id == conv.id, Conversation.state == WRITING_BACK, *first)
                    .values(**end).execution_options(synchronize_session=False)).rowcount
    s.commit()
    s.refresh(conv)
    if not won:
        return []
    conv.slots = {**(conv.slots or {}), "pending_told": False}
    timeline.add(s, shp.id, conv.id, "RESOLVED" if status == "confirmed" else "HANDED_TO_OPS", outcome=outcome.type)
    key = "writeback_failed" if status == "failed" else "done_rto" if returned else "done"
    texts = [send(s, conv, shp, key)]
    sl = dict(conv.slots)
    if status == "confirmed" and not returned and not sl.get("date"):  # the address or the payment is settled. Now the day
        conv.desk_at = utcnow() + timedelta(seconds=settings.close_after_seconds)
        sl.update(fix_address=False, prepaid=False, landmark=None, date=days.next_day().isoformat(),
                  window=brands.get_config(s, conv.brand_id)["default_window"], proposed=True, awaiting="confirm")
        conv.slots = {**sl, "shown": plan_id(sl)}
        texts.append(send(s, conv, shp, "propose_slot"))
    s.commit()
    return [text for text in texts if text]
