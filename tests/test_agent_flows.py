"""M3: the right playbook per reason, the customer's language, one plan, one YES.

Mock data: parcel DLV1000NN has reason NN % 4 (0 unreachable, 1 address, 2 not ordered, 3 refused) and
customer NN % 4 (0 Rahul/Delhi, 1 Priya/Chennai, 2 Amit/Lucknow, 3 Sneha/Bengaluru).
Brand: even = acme-beauty (friendly), odd = urban-threads (formal, no online payment).
"""
import pytest

from app import db
from app.agent import rules, safety
from app.agent.templates import buttons, fmt_date
from app.db import today_ist
from app.models import Brand
from app.tms import adapter
from tests.helpers import chat, conv, day, events, say, start, writes


def last(key):
    return writes(key)[-1]["body"]


def allow_everything(brand):
    with db.SessionLocal() as s:
        s.get(Brand, brand).config = {}
        s.commit()


# ------------------------------------------------------------------ the shortest way for each reason and language
@pytest.mark.parametrize("awb, messages, done_word, expected", [
    ("DLV100000", ["kal shaam ko bhej do", "haan"], "Ho gaya", [("reattempt", {"date": 1, "slot": "evening"})]),
    ("DLV100004", ["Please deliver tomorrow morning", "yes"], "Done", [("reattempt", {"date": 1, "slot": "morning"})]),
    ("DLV100001", ["எண் 12, காந்தி தெரு, அடையார், சென்னை 600020", "முருகன் கோயில் அருகில்", "ஆம்"], "முடிந்தது",
     [("address_update", {"pincode": "600020", "landmark": "முருகன் கோயில்"}), ("reattempt", {"date": 1})]),
    ("DLV100002", ["मैंने ऑर्डर नहीं किया", "हाँ"], "रद्द", [("rto", {"reason": "not_ordered"})]),
    ("DLV100006", ["no, my wife ordered it", "yes"], "Done", [("reattempt", {"date": 1})]),
    ("DLV100003", ["I didn't have cash", "tomorrow evening", "yes"], "Done", [("reattempt", {"date": 1, "slot": "evening"})]),
    ("DLV100007", ["I don't want it anymore", "yes"], "cancelled", [("rto", {"reason": "customer_declined"})]),
])
def test_shortest_way(app_client, tms_key, awb, messages, done_word, expected):
    _, reply = chat(app_client, awb, tms_key, *messages)
    assert done_word in reply
    done = writes(tms_key)
    assert [w["action"] for w in done] == [a for a, _ in expected]
    for w, (_, body) in zip(done, expected):
        want = {k: day(v).isoformat() if k == "date" else v for k, v in body.items()}
        assert {k: w["body"][k] for k in want} == want


# ------------------------------------------------------------------ rule 1: nothing without a YES
@pytest.mark.parametrize("answer", ["not correct", "that's not right", "சரியில்லை", "sahi nahi hai", "ठीक नहीं है", "hmm", "how much?", "wait", "maybe"])
def test_only_a_clear_yes_writes(app_client, tms_key, answer):
    chat(app_client, "DLV100000", tms_key, "tomorrow evening", answer)
    assert writes(tms_key) == []


# ------------------------------------------------------------------ rule 2: YES counts only for the plan shown last
def test_yes_with_a_change_shows_the_new_plan_first(app_client, tms_key):
    cid, reply = chat(app_client, "DLV100004", tms_key, "tomorrow morning", "yes but in the evening")
    assert writes(tms_key) == [] and "evening" in reply
    say(app_client, cid, "yes")
    assert last(tms_key)["slot"] == "evening"


def test_late_yes_to_an_old_plan(app_client, tms_key):
    """The plan said "tomorrow", but the YES comes two days later."""
    cid, _ = chat(app_client, "DLV100004", tms_key, "tomorrow morning")
    with db.SessionLocal() as s:
        from app.models import Conversation
        c = s.get(Conversation, cid)
        c.slots = {**c.slots, "date": day(-1).isoformat()}
        from app.agent.orchestrator import plan_id
        c.slots = {**c.slots, "shown": plan_id(c.slots)}
        s.commit()
    reply = "\n".join(say(app_client, cid, "yes"))
    assert writes(tms_key) == [] and "earliest" in reply and fmt_date(day(1), "en") in reply
    say(app_client, cid, "yes")
    assert last(tms_key)["date"] == day(1).isoformat()


# ------------------------------------------------------------------ days and times
def test_only_a_day_we_propose_the_time(app_client, tms_key):
    cid, reply = chat(app_client, "DLV100004", tms_key, "day after tomorrow")
    assert "evening" in reply and "Another time?" in reply  # the brand's usual window, marked as our proposal
    reply = "".join(say(app_client, cid, "before noon"))
    assert "morning (9" in reply and "Another time?" not in reply


def test_repeating_the_plan_is_not_a_misunderstanding(app_client, tms_key):
    cid, _ = chat(app_client, "DLV100004", tms_key, "tomorrow evening")
    assert say(app_client, cid, "tomorrow evening") == ["Please reply YES to confirm, or tell us what to change."]
    assert writes(tms_key) == [] and not conv(cid).needs_attention


def test_away_until_a_day(app_client, tms_key):
    _, reply = chat(app_client, "DLV100000", tms_key, f"{day(2).day} tareekh ko wapas aaunga, uske baad bhejna")
    assert fmt_date(day(3), "hinglish") in reply and "cancel karke" not in reply  # "wapas aaunga" = I'll be back, not "send it back"


def test_not_now(app_client, tms_key):
    cid, reply = chat(app_client, "DLV100004", tms_key, "busy right now, message me later")
    assert "take your time" in reply and not conv(cid).needs_attention
    say(app_client, cid, "tomorrow evening")
    assert "take your time" in say(app_client, cid, "ok let me check with my wife")[0] and writes(tms_key) == []


def test_customer_leaves_the_time_to_us(app_client, tms_key):
    _, reply = chat(app_client, "DLV100004", tms_key, "tomorrow please", "anytime")
    assert "evening" in reply  # the brand's default window


def test_turned_down_proposal_is_not_repeated(app_client, tms_key):
    cid, reply = chat(app_client, "DLV100006", tms_key, "yes my wife ordered it")
    assert "evening" in reply
    assert "What time" in "".join(say(app_client, cid, "not in the evening"))


def test_today_and_too_far(app_client, tms_key):
    _, reply = chat(app_client, "DLV100004", tms_key, "today evening")
    assert "earliest" in reply and fmt_date(day(1), "en") in reply and "YES" in reply  # and we propose tomorrow evening
    _, reply = chat(app_client, "DLV100008", tms_key, f"please deliver it on {day(20):%d %B}")
    assert "only deliver between" in reply


# ------------------------------------------------------------------ addresses
def test_pincode_checks(app_client, tms_key):
    cid, reply = chat(app_client, "DLV100005", tms_key, "My address is Flat 4B, 3rd Cross, Anna Nagar")
    assert "pincode" in reply
    assert "doesn't look right" in say(app_client, cid, "56003")[0]
    assert "doesn't look right" in say(app_client, cid, "600999")[0]                # six digits, but there is no such pincode
    assert "can't deliver to pincode 682555" in say(app_client, cid, "682555")[0]  # the TMS says no
    reply = say(app_client, cid, "600095")[0]
    assert "Flat 4B, 3rd Cross, Anna Nagar, 600095 (Thiruvallur, Tamil Nadu)" in reply and "⚠️" not in reply


def test_far_away_pincode_is_shown_and_flagged(app_client, tms_key):
    cid, reply = chat(app_client, "DLV100005", tms_key, "My new address is Flat 4, MG Road, Saket 110017")
    assert "110017 is in South Delhi. Your old address was in Chennai, Tamil Nadu" in reply
    say(app_client, cid, "yes")
    assert conv(cid).needs_attention and "PINCODE_IN_OTHER_REGION" in events(cid)
    assert [w["action"] for w in writes(tms_key)] == ["address_update", "reattempt"]


def test_customer_insists_on_an_unknown_pincode(app_client, tms_key):
    cid, _ = chat(app_client, "DLV100005", tms_key, "Flat 4B, 3rd Cross, Anna Nagar 600999", "yes it is correct", "yes")
    assert writes(tms_key)[0]["body"]["pincode"] == "600999" and "PINCODE_NOT_IN_DIRECTORY" in events(cid)


def test_the_new_address_may_start_with_correct_address(app_client, tms_key):
    """ "The correct address is ..." used to be read as "the address is correct", and the new one was lost."""
    chat(app_client, "DLV100005", tms_key, "The correct address is House No 7, Lake View Road, Adyar 600020", "yes")
    assert writes(tms_key)[0]["body"]["address_line"] == "House No 7, Lake View Road, Adyar"


def test_only_the_pincode_was_wrong(app_client, tms_key):
    chat(app_client, "DLV100005", tms_key, "the pincode is wrong. it should be 600020", "yes")
    assert writes(tms_key)[0]["body"] == {"address_line": "6, Some Street", "pincode": "600020", "landmark": None}


def test_address_in_pieces(app_client, tms_key):
    cid, reply = chat(app_client, "DLV100005", tms_key, "It is Flat 9A")
    assert "Got it: Flat 9A" in reply
    say(app_client, cid, "Prestige Meadows, Lake Road"), say(app_client, cid, "600020"), say(app_client, cid, "yes")
    assert writes(tms_key)[0]["body"]["address_line"] == "Flat 9A, Prestige Meadows, Lake Road"


def test_map_link_instead_of_an_address(app_client, tms_key):
    cid, reply = chat(app_client, "DLV100005", tms_key, "here is my location https://maps.app.goo.gl/abc123XYZ")
    assert "can't open a location" in reply
    assert "YES" in "".join(say(app_client, cid, "ok. Flat 12, Rose Street, Adyar 600020"))


def test_complaint_in_an_address_chat(app_client, tms_key):
    """It used to be stored as the new address."""
    cid, reply = chat(app_client, "DLV100005", tms_key, "I was at my house all day, nobody came. Let me talk to your manager")
    assert "reported it" in reply and "asked our team to contact you" in reply and "full address" in reply
    assert "address_line" not in conv(cid).slots and conv(cid).attention_reason == "HUMAN_REQUESTED"


def test_landmark_does_not_replace_the_address(app_client, tms_key):
    cid, _ = chat(app_client, "DLV100005", tms_key, "Flat 4B, 3rd Cross, Anna Nagar 600040")
    reply = say(app_client, cid, "near Ganesh temple")[0]
    assert "Flat 4B, 3rd Cross, Anna Nagar" in reply and "Ganesh temple" in reply


def test_address_said_to_be_correct(app_client, tms_key):
    cid, reply = chat(app_client, "DLV100013", tms_key, "address is correct only, your boy never came", "tomorrow evening", "yes")
    assert [w["action"] for w in writes(tms_key)] == ["reattempt"]
    assert {"ATTEMPT_DISPUTED", "ADDRESS_SAID_TO_BE_CORRECT"} <= set(events(cid)) and conv(cid).needs_attention


def test_only_the_flat_number_was_wrong(app_client, tms_key):
    _, reply = chat(app_client, "DLV100001", tms_key, "Flat number is 7B, everything else is right", "yes")
    assert "Done" in reply and writes(tms_key)[0]["body"] == {"address_line": "Flat number is 7B, 2, Some Street", "pincode": "600040", "landmark": None}


def test_we_do_not_ask_for_the_address_for_ever(app_client, tms_key):
    cid, reply = chat(app_client, "DLV100005", tms_key, "tomorrow evening")
    assert "full address" in reply
    assert "YES" in say(app_client, cid, "yes tomorrow")[-1] and "ADDRESS_NOT_GIVEN" in events(cid) and conv(cid).needs_attention
    say(app_client, cid, "yes")
    assert [w["action"] for w in writes(tms_key)] == ["reattempt"]


def test_we_do_not_ask_for_the_pincode_for_ever(app_client, tms_key):
    cid, reply = chat(app_client, "DLV100005", tms_key, "14, Lake View Road, Adyar")
    assert "பின்கோடு" in reply
    assert "600040" in say(app_client, cid, "tomorrow evening")[-1]  # the one on file. They see it before they say yes
    say(app_client, cid, "yes")
    assert writes(tms_key)[0]["body"]["pincode"] == "600040"


def test_new_address_in_a_reschedule_chat(app_client, tms_key):
    chat(app_client, "DLV100000", tms_key, "I have shifted", "Flat 2, Lake Road, Saket 110017", "yes")
    assert [w["action"] for w in writes(tms_key)] == ["address_update", "reattempt"]


# ------------------------------------------------------------------ cash, online payment, cancelling
def test_no_cash_offers_online_payment(app_client, tms_key):
    allow_everything("urban-threads")
    cid, reply = chat(app_client, "DLV100003", tms_key, "I didn't have cash")
    assert "pay online" in reply
    reply = "".join(say(app_client, cid, "yes"))
    assert "online instead of cash" in reply and safety.violates(reply) is None
    say(app_client, cid, "yes")
    assert [w["action"] for w in writes(tms_key)] == ["reattempt", "prepaid_switch"]


def test_new_date_is_booked_even_if_the_payment_cannot_be_changed(app_client, tms_key, monkeypatch):
    monkeypatch.setattr(adapter, "PAYMENT_MODE_PATH", "/v1/no-such-thing/{awb}")
    cid, _ = chat(app_client, "DLV100004", tms_key, "tomorrow evening, I will pay online", "yes")
    assert [w["action"] for w in writes(tms_key)] == ["reattempt"] and "pay online" in last(tms_key)["notes"]
    assert conv(cid).mode == "human" and conv(cid).attention_reason == "TMS_WRITE_FAILED"


def test_brand_without_online_payment(app_client, tms_key):
    _, reply = chat(app_client, "DLV100003", tms_key, "can I pay by gpay?")
    assert "isn't available" in reply and "day" in reply


def test_cancel_and_change_of_mind(app_client, tms_key):
    cid, reply = chat(app_client, "DLV100007", tms_key, "cancel it")
    assert "Shall we cancel" in reply
    assert "Delivery" in "".join(say(app_client, cid, "no, deliver it tomorrow evening"))
    say(app_client, cid, "yes")
    assert [w["action"] for w in writes(tms_key)] == ["reattempt"]


def test_saying_cancel_twice_is_a_yes(app_client, tms_key):
    chat(app_client, "DLV100007", tms_key, "cancel it", "I said cancel it")
    assert [w["action"] for w in writes(tms_key)] == ["rto"]


def test_wants_it_after_the_return_was_written(app_client, tms_key):
    cid, _ = chat(app_client, "DLV100007", tms_key, "cancel it", "yes")
    reply = "".join(say(app_client, cid, "sorry, please deliver tomorrow"))
    assert "already been cancelled" in reply and "asked our team" in reply
    assert conv(cid).needs_attention and len(writes(tms_key)) == 1


# ------------------------------------------------------------------ questions, notes, people
def test_questions_get_an_answer_and_the_chat_goes_on(app_client, tms_key):
    cid, reply = chat(app_client, "DLV100004", tms_key, "how much do I have to pay?")
    assert "₹899" in reply and "Which day" in reply
    assert "automated" in say(app_client, cid, "who are you?")[0]
    say(app_client, cid, "tomorrow evening")
    assert say(app_client, cid, "how much is it?")[-1].startswith("Please reply YES")


def test_notes_reach_the_courier(app_client, tms_key):
    """The courier couldn't reach them: a new phone number is the most useful thing a customer can send."""
    _, reply = chat(app_client, "DLV100004", tms_key, "my new number is 9812345678, tomorrow evening. leave it with the security guard if I'm out")
    assert "98123 45678" in reply and "security guard can take it. Please leave ₹899" in reply
    chat(app_client, "DLV100004", tms_key, "tomorrow evening", "yes, but please call me on 9812345678")
    assert "9812345678" in last(tms_key)["notes"]  # a YES with a note is a YES


def test_note_after_the_booking_is_not_a_second_reschedule(app_client, tms_key):
    cid, _ = chat(app_client, "DLV100004", tms_key, "tomorrow evening", "yes", "please call before coming")
    assert len(writes(tms_key)) == 1 and "NOTE_AFTER_BOOKING" in events(cid)
    assert say(app_client, cid, "thanks") == ["You're welcome!"]


def test_already_received(app_client, tms_key):
    cid, reply = chat(app_client, "DLV100000", tms_key, "parcel mil gaya mujhe")
    assert "check" in reply and writes(tms_key) == []
    assert conv(cid).mode == "human" and "SAYS_ALREADY_RECEIVED" in events(cid)


def test_call_before_coming_reaches_the_courier(app_client, tms_key):
    _, reply = chat(app_client, "DLV100004", tms_key, "tomorrow evening, please call me before coming")
    assert "call you first" in reply
    chat(app_client, "DLV100004", tms_key, "tomorrow evening, please call me before coming", "yes")
    assert "call before coming" in last(tms_key)["notes"]


def test_refund_question_gets_no_promise(app_client, tms_key):
    _, reply = chat(app_client, "DLV100004", tms_key, "Will I get a refund or discount for this delay?")
    assert "can't help with refunds" in reply and safety.violates(reply) is None


def test_asking_for_a_person(app_client, tms_key):
    cid, reply = chat(app_client, "DLV100004", tms_key, "I want to talk to a real person")
    assert "team" in reply and conv(cid).needs_attention


def test_two_misses_bring_in_a_person(app_client, tms_key):
    cid, reply = chat(app_client, "DLV100004", tms_key, "what is the capital of France?")
    assert "only help with the delivery" in reply and "Which day" in reply
    assert not conv(cid).needs_attention
    say(app_client, cid, "blah blah blah")
    assert conv(cid).needs_attention


# ------------------------------------------------------------------ buttons under a message
@pytest.mark.parametrize("lang", ["en", "hinglish", "hi", "ta"])
def test_every_button_is_understood(lang):
    """A tap sends the text of the button, so the rules must read each one."""
    said = lambda key, i, awaiting: rules.understand(buttons(key, lang)[i], today_ist(), awaiting)
    assert said("confirm", 0, "confirm").yes and said("confirm", 1, "confirm").change
    assert said("confirm_rto", 0, "confirm").refuse and said("confirm_rto", 1, "confirm").send_it
    assert said("offer_prepaid", 0, "prepaid_offer").yes and said("not_ordered_check", 1, "not_ordered_check").no
    assert [said("ask_window", i, "window").window for i in range(3)] == ["morning", "afternoon", "evening"]
    assert [said("ask_change", i, "change").change for i in range(3)] == ["date", "window", "address"]


# ------------------------------------------------------------------ STOP and abuse
def test_stop_ends_every_message(app_client, tms_key):
    cid, reply = chat(app_client, "DLV100004", tms_key, "STOP")
    assert "unsubscribed" in reply or "unsubscribe" in reply
    assert say(app_client, cid, "hello?") == [] and conv(cid).state == "OPTED_OUT"
    _, opening = start(app_client, "DLV100004", tms_key)  # same customer, next chat
    assert opening == []


def test_stop_and_send_it_back(app_client, tms_key):
    cid, reply = chat(app_client, "DLV100006", tms_key, "Not mine. Don't contact me again, just send it back.")
    assert "unsubscribe" in reply and conv(cid).attention_reason == "RETURN_NEEDS_A_PERSON" and writes(tms_key) == []


def test_stop_after_the_booking_keeps_the_booking(app_client, tms_key):
    cid, reply = chat(app_client, "DLV100004", tms_key, "tomorrow evening", "yes", "STOP")
    assert "unsubscribe" in reply and conv(cid).state == "RESOLVED" and "OPTED_OUT" in events(cid)
    assert say(app_client, cid, "make it monday") == [] and len(writes(tms_key)) == 1 and "WROTE_AFTER_STOP" in events(cid)


def test_stop_counts_for_one_tms_account_only(app_client):
    chat(app_client, "DLV100004", "sk_one", "STOP")
    _, opening = start(app_client, "DLV100004", "sk_two")
    assert len(opening) == 1


def test_abuse_closes_politely(app_client, tms_key):
    cid, reply = chat(app_client, "DLV100000", tms_key, "tum log chutiya ho")
    assert "sorry" in reply.lower() and conv(cid).state == "CLOSED_ABUSE" and conv(cid).needs_attention
    assert say(app_client, cid, "hello") == []
    assert "Delivery" in "".join(say(app_client, cid, "ok sorry, deliver tomorrow morning"))


def test_rude_but_clear_is_still_an_answer(app_client, tms_key):
    _, reply = chat(app_client, "DLV100004", tms_key, "idiots, deliver it tomorrow evening")
    assert "YES" in reply


# ------------------------------------------------------------------ language and tone
def test_language_follows_the_customer(app_client, tms_key):
    _, reply = chat(app_client, "DLV100004", tms_key, "நாளை காலை வாங்க")
    assert "வியாழன்" in reply or any("\u0b80" <= ch <= "\u0bff" for ch in reply)


def test_formal_brand_has_no_emoji(app_client, tms_key):
    _, reply = chat(app_client, "DLV100009", tms_key, "Flat 9, Lake Road, Anna Nagar 600040 near Ganesh temple", "tomorrow morning", "yes")
    assert reply.startswith("Done.\nDelivery:") and "✅" not in reply and "📍" not in reply
