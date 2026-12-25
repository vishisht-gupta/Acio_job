"""What customers write, and what we must understand. Message by message, in four languages.

All messages here are made up (the 300 sample conversations of the pilot pack are run by eval/run_eval.py).
"All tests pass" says little about messages we have not seen, so that was measured too. SET_1 was used
while writing the rules. SET_2 and SET_3 were written first and then run once: 14 of 166 were wrong (8 %).
On 25 Dec came a check that was missing until then: 135 answers to "please confirm" that are NOT a yes,
like "ok let me check with my wife". 84 of them were read as YES, and each would have written to the TMS.
The rules for a YES were made strict after that. SET_5 and NOT_A_YES come from this check.
SET_6: customers who write English words in Hindi or Tamil letters ("संडे मॉर्निंग"), who are formal, or who
mention two days. None of the sets before had any of that, and 24 of 30 such chats went wrong.
SET_7: what went wrong in 277 whole chats that were written after the pilot pack's samples all passed, each group run
once before anything was changed: 24 of 123, then 15 of 98, then 2 of 56.
"""
import re
from datetime import date, timedelta

import pytest

from app.agent import lang, lexicon, rules, words

T = date(2026, 12, 23)  # a Wednesday


def D(n):
    return T + timedelta(days=n)


# (message, the question we had asked, what must be understood)
SET_1 = [
 # --- answers to "please confirm" that must NOT be read as yes
 ("not correct","confirm",dict(yes=False)), ("that's not right","confirm",dict(yes=False)), ("not ok","confirm",dict(yes=False)),
 ("சரியில்லை","confirm",dict(yes=False)), ("சரி இல்லை","confirm",dict(yes=False)), ("sahi nahi hai","confirm",dict(yes=False)), ("सही नहीं है","confirm",dict(yes=False)),
 # --- must be yes
 ("no problem, confirm","confirm",dict(yes=True)), ("perfect","confirm",dict(yes=True)), ("yesss","confirm",dict(yes=True)), ("sounds good","confirm",dict(yes=True)),
 ("ji haan","confirm",dict(yes=True)), ("ji","confirm",dict(yes=True)), ("जी","confirm",dict(yes=True)), ("ஆமாம்","confirm",dict(yes=True)), ("ok thanks","confirm",dict(yes=True)), ("koi baat nahi theek hai","confirm",dict(yes=True)),
 ("no changes needed","confirm",dict(yes=True)), ("haan bhai pakka","confirm",dict(yes=True)), ("great, thank you","confirm",dict(yes=True)),
 # --- negated dates and times
 ("not tomorrow, friday works","date",dict(date=D(2))), ("kal nahi parso","date",dict(date=D(2))), ("I won't be home tomorrow, come on friday","date",dict(date=D(2))),
 ("I am not home in the morning, come in the evening","window",dict(window="evening")), ("shaam nahi subah","window",dict(window="morning")), ("evening nahi, morning","window",dict(window="morning")),
 ("aaj mat bhejna, kal shaam ko bhejna","date",dict(date=D(1),window="evening")), ("இன்று வேண்டாம், நாளை அனுப்புங்க","date",dict(date=D(1),refuse=False)), ("कल नहीं, परसों आइए","date",dict(date=D(2))),
 # --- past, not future
 ("kal koi nahi aaya tha","date",dict(date=None)), ("कल कोई नहीं आया था","date",dict(date=None)),
 # --- words hidden inside other words
 ("ये नकली सामान है","date",dict(date=None)), ("मेरे पैसे निकल गए","date",dict(date=None)), ("आजकल मैं बाहर हूँ","date",dict(date_today=False)),
 # --- negated cancel
 ("don't cancel it","date",dict(refuse=False)), ("cancel mat karo","date",dict(refuse=False)), ("I don't want to cancel","date",dict(refuse=False)), ("ரத்து செய்ய வேண்டாம்","date",dict(refuse=False)), ("कैंसल मत करो","date",dict(refuse=False)),
 ("I don't want it today, send it tomorrow","date",dict(refuse=False,date=D(1))), ("nahi chahiye ab","date",dict(refuse=True)), ("cancel kar do","date",dict(refuse=True)),
 # --- someone else ordered it
 ("I didn't order this but my wife did, deliver tomorrow evening","not_ordered_check",dict(not_ordered=False,date=D(1))), ("maine order nahi kiya, bhai ne kiya hoga","not_ordered_check",dict(not_ordered=False)),
 # --- dates
 ("on 25th","date",dict(date=D(2))), ("25 tareekh ko","date",dict(date=D(2))), ("Dec 26","date",dict(date=D(3))), ("December 26th","date",dict(date=D(3))), ("after 2 days","date",dict(date=D(2))), ("2 din baad","date",dict(date=D(2))),
 ("दो दिन बाद","date",dict(date=D(2))), ("வெள்ளிக்கிழமை","date",dict(date=D(2))), ("nalla maalai","date",dict(date=None)), ("naalaiku kaalaila vaanga","date",dict(date=D(1),window="morning")),
 # --- times
 ("anytime","window",dict(window_any=True)), ("kabhi bhi","window",dict(window_any=True)), ("எப்போ வேணும்னாலும்","window",dict(window_any=True)), ("between 2 and 4","window",dict(window="afternoon")), ("2-4","window",dict(window="afternoon")),
 ("after 6","window",dict(window="evening")), ("6 baje ke baad","window",dict(window="evening")), ("before 12","window",dict(window="morning")), ("around 11","window",dict(window="morning")), ("5 to 7 pm","window",dict(window="evening")), ("10:30 am","window",dict(window="morning")),
 # --- address must be clean
 ("My address is Flat 302, Lake View Apartments, HSR Layout 560102 near BDA complex, deliver tomorrow evening","address",dict(address_line="Flat 302, Lake View Apartments, HSR Layout",pincode="560102",date=D(1),window="evening")),
 # --- questions
 ("how much do I have to pay?","date",dict(ask_amount=True)), ("kitna paisa dena hai","date",dict(ask_amount=True)), ("who are you?","date",dict(ask_who=True)), ("aap kaun","date",dict(ask_who=True)),
 ("nobody came to my house","date",dict(no_attempt=True)), ("koi aaya hi nahi","date",dict(no_attempt=True)), ("யாரும் வரவே இல்லை","date",dict(no_attempt=True)),
 # --- abuse with a usable answer
 ("idiots, deliver it tomorrow evening","date",dict(date=D(1),window="evening")),
]
SET_2 = [
 # days and times
 ("Thursday evening please", "date", dict(date=D(1), window="evening")),
 ("can you come on saturday after 5", "date", dict(date=D(3), window="evening")),
 ("deliver by tomorrow noon", "date", dict(date=D(1), window="afternoon")),
 ("kal dopahar 2 baje", "date", dict(date=D(1), window="afternoon")),
 ("shanivaar ko subah", "date", dict(date=D(3), window="morning")),
 ("28 tarikh ko bhej dena", "date", dict(date=D(5))),
 ("next monday", "date", dict(date=D(5))),
 ("parson sham 7 baje", "date", dict(date=D(2), window="evening")),
 ("naalaiku saayangaalam 6 manikku vaanga", "date", dict(date=D(1), window="evening")),
 ("சனிக்கிழமை காலை வாங்க", "date", dict(date=D(3), window="morning")),
 ("நாளை மறுநாள் மதியம்", "date", dict(date=D(2), window="afternoon")),
 ("कल दोपहर के बाद भेजना", "date", dict(date=D(1), window="afternoon")),
 ("शनिवार को भेज दीजिए", "date", dict(date=D(3))),
 ("26th dec morning between 10 to 12", "date", dict(date=D(3), window="morning")),
 ("I'm out of town till sunday, deliver on monday", "date", dict(date=D(5))),
 ("not available on friday and saturday, sunday is ok", "date", dict(date=D(4))),
 ("tomorrow is a holiday for me so any time is fine", "date", dict(date=D(1), window_any=True)),
 ("after office hours tomorrow", "date", dict(date=D(1), window="evening")),
 ("kal 11 baje se pehle", "date", dict(date=D(1), window="morning")),
 ("5 pm onwards tomorrow", "date", dict(date=D(1), window="evening")),
 ("come at 1pm tomorrow", "date", dict(date=D(1), window="afternoon")),
 ("tomorrow between 9-11", "date", dict(date=D(1), window="morning")),
 # yes
 *[(t, "confirm", dict(yes=True, no=False)) for t in (
   "Yes, that's correct", "yep go ahead", "haan theek hai", "bilkul sahi hai", "kar do confirm", "हाँ जी ठीक है", "सही है भेज दीजिए", "ஆமா சரி",
   "sari anna", "okay done", "Y", "👍🏻", "correct hai", "yes no changes", "I confirm", "ok bhai theek", "all correct, please proceed")],
 # not a yes
 ("no wrong address", "confirm", dict(yes=False, address_issue=True)),
 ("nahi, time badal do", "confirm", dict(yes=False, no=True)),
 ("இல்லை, நேரம் மாற்றணும்", "confirm", dict(yes=False)),
 ("wait, make it saturday", "confirm", dict(yes=False, date=D(3))),
 ("yes but in the evening", "confirm", dict(window="evening")),
 ("this is incorrect", "confirm", dict(yes=False)),
 ("that doesn't work for me", "confirm", dict(yes=False)),
 ("isn't correct", "confirm", dict(yes=False)),
 ("ठीक नहीं है", "confirm", dict(yes=False)),
 # doesn't want it
 *[(t, "refusal_reason", dict(refuse=True)) for t in (
   "please cancel my order", "mujhe ye order nahi chahiye", "ab zarurat nahi hai", "मुझे नहीं चाहिए, वापस ले जाओ", "எனக்கு இந்த ஆர்டர் வேண்டாம்", "return kar do",
   "changed my mind, don't need it")],
 ("I don't need it tomorrow, saturday is fine", "date", dict(refuse=False, date=D(3))),
 ("order cancel mat karna please", "date", dict(refuse=False, keep=True)),
 # not ordered
 *[(t, "not_ordered_check", dict(not_ordered=True)) for t in (
   "I never placed this order", "yeh mera order nahi hai", "मैंने कुछ ऑर्डर नहीं किया", "நான் எதுவும் ஆர்டர் பண்ணல", "naan order pannave illa", "wrong number, I'm not Rahul")],
 ("my son ordered it", "not_ordered_check", dict(family_ordered=True, not_ordered=False)),
 ("meri wife ne mangwaya hai", "not_ordered_check", dict(family_ordered=True, not_ordered=False)),
 # money
 ("cash nahi tha ghar pe", "refusal_reason", dict(no_cash=True)),
 ("can I pay by gpay?", "refusal_reason", dict(want_prepaid=True)),
 ("UPI kar sakta hu kya", "refusal_reason", dict(want_prepaid=True)),
 ("पैसे नहीं थे उस समय", "refusal_reason", dict(no_cash=True)),
 ("அப்போ காசு இல்ல", "refusal_reason", dict(no_cash=True)),
 ("online payment link bhejo", "refusal_reason", dict(want_prepaid=True)),
 ("I want to pay in cash only", "refusal_reason", dict(want_prepaid=False, no_cash=False)),
 # questions
 ("refund milega kya?", "date", dict(refund_q=True)),
 ("give me some discount then I'll take it", "date", dict(refund_q=True)),
 ("which product is this?", "date", dict(ask_what=True)),
 ("order kab tak aayega", "date", dict(ask_when=True)),
 ("delivery boy ne call nahi kiya", "date", dict(no_attempt=True)),
 ("he never called me", "date", dict(no_attempt=True)),
 ("please call me before coming tomorrow", "date", dict(call_first=True, human=False, date=D(1))),
 ("I want to talk to a real person", "date", dict(human=True)),
 ("evlo amount kudukkanum", "date", dict(ask_amount=True)),
 ("மொத்தம் எவ்வளவு?", "date", dict(ask_amount=True)),
 # addresses
 ("H No 45, Street 6, Laxmi Nagar, Delhi 110092", "address", dict(pincode="110092", address_line="H No 45, Street 6, Laxmi Nagar, Delhi", no=False)),
 ("Plot 17 Sector 22 Gurgaon 122015 near metro station", "address", dict(pincode="122015", landmark="metro station", address_line="Plot 17 Sector 22 Gurgaon")),
 ("मकान नंबर 12, गांधी नगर, लखनऊ 226010, हनुमान मंदिर के पास", "address", dict(pincode="226010", landmark="हनुमान मंदिर", address_line="मकान नंबर 12, गांधी नगर, लखनऊ")),
 ("எண் 5, அண்ணா சாலை, சென்னை 600002, பேருந்து நிலையம் அருகில்", "address", dict(pincode="600002", landmark="பேருந்து நிலையம்", address_line="எண் 5, அண்ணா சாலை, சென்னை")),
 ("new address: B-204 Green Park Extension, New Delhi - 110016", "address", dict(pincode="110016", address_line="B-204 Green Park Extension, New Delhi")),
 ("same address is correct, just come tomorrow", "address", dict(address_line=None, date=D(1))),
 ("pin code is 560 095", "pincode", dict(pincode="560095")),
 ("Flat no. 12, 2nd floor, Rose Villa, MG Road", "address", dict(address_line="Flat no. 12, 2nd floor, Rose Villa, MG Road", date=None, no=False)),
 ("12/4 Nehru street T nagar chennai 600017 kal shaam ko bhejna", "address", dict(pincode="600017", date=D(1), window="evening", address_line="12/4 Nehru street T nagar chennai")),
 # stop and abuse
 *[(t, "date", dict(stop=True)) for t in ("Stop", "STOP messaging me", "please stop", "don't send me messages", "mujhe message mat karo", "मुझे मैसेज मत करो")],
 ("near bus stop, come tomorrow", "date", dict(stop=False, date=D(1))),
 ("bloody idiots", "date", dict(abuse=True)),
 ("fuck off", "date", dict(abuse=True)),
 # neutral, today, past
 ("good evening", "window", dict(window=None)),
 ("hello", "date", dict(greeting=True, date=None)),
 ("I'm free today only", "date", dict(date_today=True, refund_q=False)),
 ("aaj hi bhej do", "date", dict(date_today=True)),
 ("kal main ghar par nahi tha", "date", dict(date=None)),
 ("yesterday nobody came", "date", dict(date=None, no_attempt=True)),
 ("kal aapka banda aaya tha par main bahar tha, aaj shaam ko bhejo", "date", dict(date_today=True, window="evening")),
]
SET_3 = [
 ("Hi, yes I missed the call because I was in a meeting. Could you please try again tomorrow between 4 and 6 pm?", "date", dict(date=D(1), window="evening")),
 ("Oh sorry about that! I'll be home all day on Friday, so any time works.", "date", dict(date=D(2), window_any=True)),
 ("I'd prefer Saturday morning if that's possible.", "date", dict(date=D(3), window="morning")),
 ("Can't do tomorrow. What about the 26th in the afternoon?", "date", dict(date=D(3), window="afternoon")),
 ("That works for me, thanks!", "confirm", dict(yes=True)),
 ("Yes please go ahead and schedule it.", "confirm", dict(yes=True)),
 ("No, that's the wrong time. I said morning.", "confirm", dict(window="morning", yes=False)),
 ("Actually, can we make it Sunday instead?", "confirm", dict(date=D(4), yes=False)),
 ("I never placed this order. Please don't send it again.", "not_ordered_check", dict(not_ordered=True)),
 ("I think there's some mistake, I haven't ordered anything from this brand.", "not_ordered_check", dict(not_ordered=True)),
 ("My daughter might have ordered it, let me check... yes she did. Please deliver it.", "not_ordered_check", dict(family_ordered=True, not_ordered=False)),
 ("I don't want this product anymore, the price is too high.", "refusal_reason", dict(refuse=True)),
 ("The delivery guy was rude so I refused. You can send it again tomorrow evening.", "refusal_reason", dict(date=D(1), window="evening", refuse=False)),
 ("I didn't have the exact cash. Can I pay online instead?", "refusal_reason", dict(want_prepaid=True)),
 ("My new address is 14B, Rose Garden Apartments, Sarjapur Road, Bangalore 560035. It's near the Decathlon store.", "address", dict(pincode="560035", landmark="Decathlon store", address_line="14B, Rose Garden Apartments, Sarjapur Road, Bangalore")),
 ("The landmark is Shiv Mandir, and the pincode is 110092", "address", dict(pincode="110092", landmark="Shiv Mandir")),
 ("Please stop sending me these messages.", "date", dict(stop=True)),
 ("Will you give me compensation for the delay?", "date", dict(refund_q=True)),
 ("Who is this? Is this a scam?", "date", dict(ask_who=True)),
 ("Haan bhai, kal main ghar pe hi rahunga, 11 baje ke baad kabhi bhi aa jao", "date", dict(date=D(1))),
 ("Kal nahi ho payega, Sunday ko bhej dena shaam mein", "date", dict(date=D(4), window="evening")),
 ("Maine toh kuch order hi nahi kiya tha bhaiya", "not_ordered_check", dict(not_ordered=True)),
 ("Arre woh meri behen ne mangwaya tha, kal bhej do", "not_ordered_check", dict(date=D(1), not_ordered=False)),
 ("Paisa ready nahi tha us din, ab hai. Parso bhej do", "refusal_reason", dict(date=D(2))),
 ("Nahi chahiye ab, maine dukaan se le liya", "refusal_reason", dict(refuse=True)),
 ("Theek hai, kar do schedule", "confirm", dict(yes=True)),
 ("Nahi nahi, shaam ko nahi subah mein", "confirm", dict(window="morning", yes=False)),
 ("Mera address hai: H-12, Sector 62, Noida 201309, Fortis hospital ke paas", "address", dict(pincode="201309", landmark="Fortis hospital", address_line="H-12, Sector 62, Noida")),
 ("Kitne paise dene padenge?", "date", dict(ask_amount=True)),
 ("Aap log roz roz message kyu karte ho, band karo ye sab", "date", dict(stop=True)),
 ("जी हाँ, मैंने ही ऑर्डर किया था। कल सुबह 10 बजे भेज दीजिए।", "not_ordered_check", dict(date=D(1), window="morning", not_ordered=False)),
 ("माफ कीजिए, मैं बाहर गया हुआ था। शुक्रवार शाम को आ सकते हैं?", "date", dict(date=D(2), window="evening")),
 ("नहीं, मुझे यह सामान नहीं चाहिए। वापस कर दीजिए।", "refusal_reason", dict(refuse=True)),
 ("मेरे पास उस समय पैसे नहीं थे", "refusal_reason", dict(no_cash=True)),
 ("हाँ, यह समय ठीक है", "confirm", dict(yes=True)),
 ("नहीं, सुबह नहीं, शाम को भेजिए", "confirm", dict(window="evening", yes=False)),
 ("मेरा नया पता है: फ्लैट 301, शांति अपार्टमेंट, मालवीय नगर, जयपुर 302017", "address", dict(pincode="302017", address_line="फ्लैट 301, शांति अपार्टमेंट, मालवीय नगर, जयपुर")),
 ("परसों दोपहर में कोई घर पर रहेगा", "date", dict(date=D(2), window="afternoon")),
 ("ये मैसेज भेजना बंद करो", "date", dict(stop=True)),
 ("மன்னிக்கவும், நான் வேலையில் இருந்தேன். நாளை மாலை 6 மணிக்கு பிறகு வரலாமா?", "date", dict(date=D(1), window="evening")),
 ("சனிக்கிழமை காலையில் வீட்டில் இருப்பேன்", "date", dict(date=D(3), window="morning")),
 ("நான் இந்த ஆர்டரை செய்யவே இல்லை", "not_ordered_check", dict(not_ordered=True)),
 ("என் மனைவி ஆர்டர் செய்திருக்கிறார், நாளை அனுப்புங்கள்", "not_ordered_check", dict(date=D(1), not_ordered=False)),
 ("எனக்கு இது வேண்டாம், திருப்பி அனுப்பிவிடுங்கள்", "refusal_reason", dict(refuse=True)),
 ("ஆமாம், சரியாக இருக்கிறது", "confirm", dict(yes=True)),
 ("இல்லை, காலை வேண்டாம், மாலை வாங்க", "confirm", dict(window="evening", yes=False)),
 ("அப்போது கையில் பணம் இல்லை", "refusal_reason", dict(no_cash=True)),
 ("புதிய முகவரி: 22/7, கிழக்கு தெரு, வேளச்சேரி, சென்னை 600042", "address", dict(pincode="600042", address_line="22/7, கிழக்கு தெரு, வேளச்சேரி, சென்னை")),
 ("எவ்வளவு பணம் கொடுக்க வேண்டும்?", "date", dict(ask_amount=True)),
 ("தயவுசெய்து எனக்கு செய்தி அனுப்ப வேண்டாம்", "date", dict(stop=True)),
 ("Naalaiku morning vaanga, evening veetla iruka maaten", "date", dict(date=D(1), window="morning")),
 ("ok done thanks", "confirm", dict(yes=True)),
 ("Sure, sounds great. See you then!", "confirm", dict(yes=True)),
 ("Not sure yet, will let you know", "confirm", dict(yes=False)),
 ("I'm not available tomorrow", "confirm", dict(yes=False, date_rejected=True)),
 ("Can you deliver it today itself?", "date", dict(date_today=True)),
 ("Tomorrow is fine but not before 5pm", "date", dict(date=D(1), window="evening")),
 ("Day after tomorrow, 2pm", "date", dict(date=D(2), window="afternoon")),
 ("Is it possible on 27th December, preferably in the evening?", "date", dict(date=D(4), window="evening")),
]
SET_4 = [  # bugs found while testing whole conversations
 ("Rahul here, call 9876543210, sometime once I am back home", "date", dict(address_line=None, date=None, window=None)),
 ("same address", "address", dict(address_line=None, address_ok=True)),
 ("address is correct only, your boy did not come", "address", dict(address_line=None, address_ok=True, no_attempt=True)),
 ("no my wife ordered it", "not_ordered_check", dict(family_ordered=True, not_ordered=False)),
 ("near Ganesh temple", "confirm", dict(landmark="Ganesh temple", yes=False, no=False)),
 ("the time", "change", dict(change="window")), ("address", "change", dict(change="address")), ("din", "change", dict(change="date")),
 ("time badalna hai", "confirm", dict(change="window", yes=False)), ("no change", "confirm", dict(yes=True, change=None)),
 ("९९९९९", "pincode", dict(pincode="99999")),  # digits in Hindi script; too short, so the agent asks again
 ("kal shaam", "address", dict(address_line=None, date=D(1), window="evening")),
 ("not before 5", "window", dict(window="evening")),
]


SET_5 = [  # 25 Dec
 # --- back home is not "send it back"
 ("28 tareekh ko wapas aaunga","date",dict(refuse=False)), ("I'll return on 28th, deliver then","date",dict(refuse=False,date=D(5))), ("वापस ले जाओ","date",dict(refuse=True)), ("wapas bhej do kal","date",dict(refuse=False,date=D(1))),
 ("I don't want to pay in cash","refusal_reason",dict(refuse=False)), ("yes, no need to call before","confirm",dict(refuse=False)), ("stop the delivery","date",dict(refuse=True,stop=False)), ("maine cancel nahi kiya","refusal_reason",dict(refuse=False)),
 ("mehnga hai nahi lena","refusal_reason",dict(refuse=True)), ("I don't want to cancel it","confirm",dict(refuse=False)), ("too expensive, don't want it","refusal_reason",dict(refuse=True)),
 # --- they have it already, or not at all
 ("I already received it","date",dict(received=True)), ("parcel mil gaya","date",dict(received=True)), ("मुझे मिल गया","date",dict(received=True)), ("abhi tak nahi mila","date",dict(received=False)), ("when will I receive it","date",dict(received=False,ask_when=True)),
 # --- away until, not before, next week, holidays
 ("28 ke baad","date",dict(date=D(6))), ("out of station till 28th","date",dict(date=D(6))), ("I am not in town until Sunday","date",dict(date=D(5))), ("ஞாயிறு வரை ஊரில் இல்லை","date",dict(date=D(5))), ("28th onwards","date",dict(date=D(5))),
 ("this weekend","date",dict(date=D(3))), ("agle hafte","date",dict(date=D(5))), ("new year's eve","date",dict(date=D(8),window=None)), ("31 ko","date",dict(date=D(8))), ("yesterday evening","date",dict(date=None,window=None)),
 ("send it now","date",dict(date_today=True)), ("I'm busy right now","date",dict(date=None,date_today=False,later=True)), ("baad mein batata hu","date",dict(later=True)),
 ("back on sunday, monday works","date",dict(date=D(5))), ("somvar ko lautunga to mangalvar ko bhejna","date",dict(date=D(6))), ("tommorow aftrnoon","date",dict(date=D(1),window="afternoon")), ("tomorrow. 11?","date",dict(date=D(1),window="morning")),
 # --- times
 ("I'm usually back by 6","window",dict(window="evening")), ("not available in the morning, come after 5","window",dict(window="evening")), ("before 5 pm","window",dict(window="afternoon")), ("between 11 and 1","window",dict(window="morning")), ("10 am to 6 pm","window",dict(window_any=True)), ("koi bhi","window",dict(window_any=True)),
 # --- notes for the courier
 ("call me on 9812345678","date",dict(alt_phone="9812345678",human=False)), ("mera naya number 98123 45678 hai","date",dict(alt_phone="9812345678")), ("leave it with the security guard","date",dict(leave_with="security guard")), ("security guard didn't allow him","date",dict(leave_with=None)),
 # --- addresses
 ("The correct address is House No 7, Lake View Road, Jayanagar 560011","address",dict(address_ok=False,pincode="560011",address_line="House No 7, Lake View Road, Jayanagar")), ("the address is right","address",dict(address_ok=True)),
 ("address sahi nahi hai","address",dict(address_ok=False,address_issue=True)), ("the pincode is wrong. it should be 560037","address",dict(address_line=None,pincode="560037",pincode_only=True)),
 ("ghar ka pata: 7, Shanti Path, Jayanagar, pincode 560041 hai, kal shaam ko aana","address",dict(address_line="7, Shanti Path, Jayanagar",pincode="560041",date=D(1),window="evening")),
 # --- anger is not abuse, hidden letters are
 ("this is the worst service","date",dict(abuse=False,complaint=True)), ("bakwas service","date",dict(abuse=False,complaint=True)), ("you people are liars","date",dict(abuse=False,no_attempt=True)), ("f**k off","date",dict(abuse=True)), ("ch*tiya","date",dict(abuse=True)),
 # --- a "yes" about something else
 ("I already paid online","date",dict(says_paid=True,want_prepaid=False)), ("mera hi order hai","not_ordered_check",dict(ordered=True,not_ordered=False)), ("Change something","confirm",dict(change="something",yes=False)),
 ("yes but be on time","confirm",dict(yes=True)), ("yes, change it","confirm",dict(yes=False)),
]


SET_6 = [
 # --- English words in other letters
 ("संडे मॉर्निंग","date",dict(date=D(4),window="morning")), ("कल इवनिंग में भेज दो","date",dict(date=D(1),window="evening")), ("टुमारो आफ्टरनून","date",dict(date=D(1),window="afternoon")), ("डे आफ्टर टुमारो","date",dict(date=D(2))),
 ("सैटरडे को","date",dict(date=D(3))), ("यस","confirm",dict(yes=True)), ("नो","confirm",dict(no=True,yes=False)), ("नो प्रॉब्लम","confirm",dict(yes=True,no=False)), ("वेट करो","confirm",dict(yes=False,wait=True)), ("टाइम चेंज करना है","confirm",dict(yes=False,change="window")),
 ("ऑर्डर कैन्सल कर दो","date",dict(refuse=True)), ("कस्टमर केयर से बात करनी है","date",dict(human=True)), ("गुड मॉर्निंग","date",dict(greeting=True,window=None)), ("थैंक यू","date",dict(thanks=True)), ("एड्रेस रॉन्ग है","date",dict(address_issue=True)),
 ("சண்டேக்கு மார்னிங்","date",dict(date=D(4),window="morning")), ("நாளைக்கு ஈவினிங் வாங்க","date",dict(date=D(1),window="evening")), ("மண்டே","date",dict(date=D(5))), ("யெஸ்","confirm",dict(yes=True)), ("ஆர்டர் கான்சல் பண்ணுங்க","date",dict(refuse=True)),
 # --- hours as words
 ("कल ग्यारह बजे","date",dict(date=D(1),window="morning")), ("kal saat baje ke baad","date",dict(date=D(1),window="evening")), ("நாளை பத்து மணிக்கு","date",dict(date=D(1),window="morning")), ("tomorrow between two and four","date",dict(date=D(1),window="afternoon")),
 ("Saturday at half past five","date",dict(date=D(3),window="evening")), ("after two days","date",dict(date=D(2),window=None)), ("tomorrow after 4 in the afternoon","date",dict(date=D(1),window="evening")), ("ஒரு மணி நேரத்தில் வாங்க","date",dict(window=None)),
 # --- formal
 ("कृपया कल प्रातः 10 बजे डिलीवरी करें","date",dict(date=D(1),window="morning")), ("कल अपराह्न में","date",dict(date=D(1),window="afternoon")), ("நாளை முற்பகல்","date",dict(date=D(1),window="morning")), ("मुझे अब इसकी आवश्यकता नहीं है","date",dict(refuse=True)),
 ("I'd rather not take it","date",dict(refuse=True)), ("I've changed my mind about this","date",dict(refuse=True)), ("I changed my mind, make it Monday","confirm",dict(refuse=False,date=D(5))), ("I'd like to speak with a representative","date",dict(human=True)),
 ("I need to talk to my husband first","confirm",dict(human=False,wait=True,yes=False)), ("என் கணவரிடம் பேசணும்","confirm",dict(human=False,wait=True,yes=False)), ("क्या मुझे धनवापसी मिलेगी?","date",dict(refund_q=True)),
 # --- two days in one message: which one do they want?
 ("I'm away until Sunday, please come on Tuesday","date",dict(date=D(6))), ("I'm only home at weekends. Can you come on Sunday around 11?","date",dict(date=D(4),window="morning")),
 ("I have an exam tomorrow, send it on Saturday","date",dict(date=D(3))), ("Kal mat bhejna, kal shaadi hai. Monday subah bhejo.","date",dict(date=D(5),window="morning")), ("நாளைக்கு வேலை இருக்கு, ஞாயிறு காலை வர முடியுமா?","date",dict(date=D(4),window="morning")),
 ("I'm at work tomorrow","date",dict(date=None,date_rejected=True)), ("kal office hai, shaam ko aana","date",dict(date=D(1),window="evening")), ("mornings are difficult, tomorrow evening","date",dict(date=D(1),window="evening")), ("send it tomorrow, sorry, Friday","date",dict(date=D(2))),
 # --- addresses
 ("My address hasn't changed","address",dict(address_line=None,address_ok=True)), ("Only the pincode was wrong, it should have been 560095","address",dict(address_line=None,pincode="560095",pincode_only=True)), ("address galat nahi hai","address",dict(address_issue=False)),
 ("Flat number is 7B. Everything else is right.","address",dict(address_line="Flat number is 7B",rest_right=True)), ("पता तो पूरा लिखा हुआ है","address",dict(address_line=None,address_ok=True)), ("Yes, please update it","confirm",dict(yes=True,change=None)), ("please update my address","confirm",dict(yes=False,address_issue=True)),
 # --- the rest
 ("I've already purchased it elsewhere","refusal_reason",dict(refuse=True,received=False)), ("order kiya hi nahi maine","not_ordered_check",dict(not_ordered=True)), ("இது எங்களோடது இல்லை","not_ordered_check",dict(not_ordered=True)), ("पड़ोसी को दे देना","date",dict(leave_with="पड़ोसी")),
]


SET_7 = [
 # --- days and times
 ("three days from now, morning slot","date",dict(date=D(3),window="morning")), ("in 3 days please, late afternoon around 5","date",dict(date=D(3),window="evening")),
 ("मैंने कहा था परसों दोपहर में लाना","date",dict(date=D(2),window="afternoon")), ("Mera parcel bhej do yaar kal, 12 se 2 ke beech","date",dict(date=D(1),window="afternoon")),
 ("நாளைக்கு லன்ச் டைம்ல வாங்க","date",dict(date=D(1),window="afternoon")), ("I missed the call, was in a movie. Would tomorrow at 5:30 pm be possible?","date",dict(date=D(1),window="evening")),
 # --- the same words, but not about our delivery
 ("aaj mausam kaisa hai delhi mein","date",dict(date_today=False)), ("சென்னையில் இன்று வெயில் எப்படி இருக்கு?","date",dict(date_today=False)), ("petrol ka rate kya hai aaj","date",dict(date_today=False)),
 ("भारत का प्रधानमंत्री कौन है?","date",dict(ask_who=False)), ("will it rain in Mumbai tomorrow","date",dict(date=None)),
 # --- a lower price is a discount
 ("If you knock off 100 rupees I'll take it","refusal_reason",dict(refund_q=True,later=False)), ("50 rupay kam karo tab lunga","refusal_reason",dict(refund_q=True)), ("thoda sasta karo to le lu","refusal_reason",dict(refund_q=True)),
 ("थोड़े पैसे कम कर दो तो ले लूँगा","refusal_reason",dict(refund_q=True,no_cash=False)), ("கொஞ்சம் விலை குறைச்சா எடுத்துக்கறேன்","refusal_reason",dict(refund_q=True)), ("என் பணத்தை திருப்பி கொடுங்க","date",dict(refund_q=True)),
 ("Will you waive the delivery charge if I take it?","prepaid_offer",dict(refund_q=True)),
 # --- paying online
 ("पैसे नहीं थे घर पर, फोन पे से दे सकते हैं?","prepaid_offer",dict(want_prepaid=True)), ("नकद नहीं है, कार्ड से दूँगा","prepaid_offer",dict(want_prepaid=True)), ("லிங்க் அனுப்புங்க, பே பண்றேன்","prepaid_offer",dict(want_prepaid=True,send_it=False)),
 ("send me the link","prepaid_offer",dict(want_prepaid=True,send_it=False)), ("phone pe baat karo","date",dict(want_prepaid=False)),
 ("no, I don't want to pay online. I'll have cash tomorrow evening","prepaid_offer",dict(want_prepaid=False,date=D(1))), ("I don't have cash can I pay online","prepaid_offer",dict(want_prepaid=True)),
 # --- insults and STOP
 ("what a pathetic bunch of fools you are","refusal_reason",dict(abuse=True)), ("tum log kisi kaam ke nahi ho, faltu log","refusal_reason",dict(abuse=True)), ("घटिया लोग, गधे हो तुम","date",dict(abuse=True)), ("நீங்க எல்லாம் திருடனுங்க","date",dict(abuse=True)),
 ("don't bother me again","date",dict(stop=True)), ("don't bother me, you idiots","date",dict(stop=False,abuse=True)), ("I don't understand your message","date",dict(stop=False)), ("I did not get any text","date",dict(stop=False)),
 ("ok stop calling me again and again, just deliver tomorrow morning","date",dict(stop=False,date=D(1),window="morning")), ("अब नहीं लूँगा","refusal_reason",dict(refuse=True)),
 # --- addresses
 ("wrong address, new one: No. 8, 3rd floor, Kaveri Nilaya, MG Road, behind Metro Station - 560042","address",dict(address_line="No. 8, 3rd floor, Kaveri Nilaya, MG Road",landmark="Metro Station",pincode="560042")),
 ("Please note the landmark also, it is near Lake View Hospital. Flat 5A, Palm Grove, Kothrud, pin code 411038","address",dict(address_line="Flat 5A, Palm Grove, Kothrud",landmark="Lake View Hospital")),
 ("My address is H No 22, Gandhi Road, near City Bank, pincode 99999","address",dict(address_line="H No 22, Gandhi Road",landmark="City Bank",pincode="99999")),
 ("The courier went to the wrong lane. We are at Villa 27, Phase 2, Jubilee Enclave, near Heritage Fresh, 500081","address",dict(address_line="Villa 27, Phase 2, Jubilee Enclave",landmark="Heritage Fresh")),
 ("You have my old address. I moved to Tower 4, Flat 1102, Blue Ridge. Landmark is Xion Mall. 411057","address",dict(address_line="Tower 4, Flat 1102, Blue Ridge",landmark="Xion Mall")),
 ("सही पता: फ्लैट 9, गंगा अपार्टमेंट, बोरिंग रोड, पिन 800013, पंचमुखी मंदिर के सामने","address",dict(address_line="फ्लैट 9, गंगा अपार्टमेंट, बोरिंग रोड",landmark="पंचमुखी मंदिर",pincode="800013")),
 ("नया पता लिखिए, 5 विवेक विहार, सेक्टर 3, स्टेट बैंक के बगल में, पिनकोड 226022","address",dict(address_line="5 विवेक विहार, सेक्टर 3",landmark="स्टेट बैंक")),
 ("வீட்டு எண் விட்டுப்போச்சு. 12/3, காமராஜர் தெரு, பிள்ளையார் கோவில் எதிரில், 600017","address",dict(address_line="12/3, காமராஜர் தெரு",landmark="பிள்ளையார் கோவில்")),
 ("புது முகவரி எண் 40, நேரு வீதி, ஆர்.எஸ்.புரம், பஸ் ஸ்டாண்ட் பக்கத்தில், பின்கோடு 641012","address",dict(address_line="எண் 40, நேரு வீதி, ஆர்.எஸ்.புரம்",landmark="பஸ் ஸ்டாண்ட்")),
 ("Flat 12, Rose Street, 60002","address",dict(address_line="Flat 12, Rose Street",pincode="60002")),
]


@pytest.mark.parametrize("text, awaiting, expected", SET_1 + SET_2 + SET_3 + SET_4 + SET_5 + SET_6 + SET_7)
def test_understand(text, awaiting, expected):
    n = rules.understand(text, T, awaiting)
    assert {k: getattr(n, k) for k in expected} == expected


NOT_A_YES = [  # to "please confirm". Each of these would write to the TMS if we got it wrong
    "ok let me check with my wife first", "ok wait", "ok one minute", "ok give me 5 minutes", "I'll confirm later", "will confirm tomorrow", "don't confirm yet",
    "is it confirmed?", "is this correct?", "are you sure?", "what should I confirm?", "what happens if I say ok", "yes or no?", "if I say yes will I get a discount",
    "yes only if it is free", "ok only if you come before 10", "sure if you can come in the morning", "yes but I don't want it anymore", "yes but my address is different",
    "yes? who is this", "ok but what is the price", "I am done with this company", "good for nothing service", "very good, you people are useless", "ok ok stop it", "not right now",
    "abhi busy hu baad mein confirm karta hu", "theek hai dekhta hu", "theek hai baad mein batata hu", "theek se bolo", "sahi se baat karo", "haan ruko ek minute", "haan bolo", "haan kaun",
    "haan par address galat hai", "haan par kal nahi", "haan lekin mujhe nahi chahiye", "confirm mat karo", "kya ye sahi hai", "kal confirm karta hu",
    "हाँ रुको", "हाँ बोलिए", "हाँ लेकिन कल नहीं", "जी कौन", "क्या यह सही है", "अभी कन्फर्म मत करो", "सोच कर बताता हूँ", "ठीक से बात करो",
    "சரி பார்க்கிறேன்", "சரி அப்புறம் சொல்றேன்", "சரி யோசிச்சு சொல்றேன்", "ஆமா யாரு", "ஆமா ஆனா முகவரி தப்பு", "உறுதி செய்ய வேண்டாம்", "இது சரியா", "sari aprom solren", "aama yaaru",
    "thanks", "hmm", "🙏", "lol", "maybe", "hello?",
    "ok, need to talk to my husband first", "haan, wife se baat karke batata hu", "सहमत नहीं हूँ", "मैं बाद में पुष्टि करूँगा", "பிறகு உறுதி செய்கிறேன்", "I need to confirm with my wife", "I don't agree", "not confirmed", "यस, वेट करो",
]
A_YES = ["मैं पुष्टि करता हूँ", "जी हाँ, यह सही है", "मुझे स्वीकार है", "मंज़ूर है", "ஆம், உறுதிப்படுத்துகிறேன்", "சம்மதம்", "ஒப்புக்கொள்கிறேன்", "I'd like to confirm that", "I agree", "Affirmative", "Wonderful, yes, thank you so much!", "Yes, please go ahead and schedule it."]


@pytest.mark.parametrize("text", A_YES)
def test_this_is_a_yes(text):
    assert rules.understand(text, T, "confirm").yes


def test_word_list_has_no_slips():
    """A Tamil word with one Hindi letter in it looks right and never matches."""
    source = open(lexicon.__file__, encoding="utf-8").read()
    assert not re.findall(r"[\u0900-\u097f][\u0b80-\u0bff]|[\u0b80-\u0bff][\u0900-\u097f]", source)
    for name, forms in lexicon.OTHER_LETTERS.items():
        for form in forms.split():
            assert words.Words(words.normalize(form.rstrip("*"))).w == [name], form


@pytest.mark.parametrize("text", NOT_A_YES)
def test_this_is_not_a_yes(text):
    assert rules.understand(text, T, "confirm").yes is False


NOT_AN_ADDRESS = [  # to "please send your full address". Many of them have a street word in them
    "Nobody came to my house! I want to talk to a real person", "I was at my house the whole day", "my house is easy to find, everyone knows it", "the house is on the main road, how can he not find it",
    "it is a big house, he should ask someone", "the address is there on the parcel", "same as last time", "what is wrong with my address?", "which part of the address is missing?",
    "I am outside right now, will send it tonight", "can I share my location?", "https://maps.app.goo.gl/abc123XYZ", "google map pe dekh lo", "ghar pe hi tha main pura din", "mera ghar main road pe hi hai",
    "courier wala jhooth bol raha hai, main ghar par hi tha", "address pehle se diya hua hai", "मैं पूरा दिन घर पर था", "पता बाद में भेजता हूँ", "வீட்டில் தான் இருந்தேன் முழு நாளும்", "முகவரி அப்புறம் அனுப்புறேன்", "veetla thaan irundhen full day",
]
AN_ADDRESS = ["12 MG Road, Indiranagar", "I don't know the exact pincode. It's 22, Rainbow Drive Layout, Sarjapur Road", "my house is number 14, Rose Street, behind the church", "Shanti Kunj behind the old mill", "gali no 5, ram mandir ke peeche, shahdara", "Village Rampur, Post Office Barhaj, District Deoria",
              "मकान नंबर 15, शांति नगर", "எண் 5, பாரதி தெரு, அடையார்", "C-404 Purva Heights Bilekahalli"]


@pytest.mark.parametrize("text, expected", [(t, False) for t in NOT_AN_ADDRESS] + [(t, True) for t in AN_ADDRESS])
def test_talking_about_an_address_is_not_an_address(text, expected):
    assert bool(rules.understand(text, T, "address").address_line) is expected


@pytest.mark.parametrize("text, expected", [
    ("நாளை மாலை வாங்க", "ta"), ("naalai kaalai vaanga", "ta"), ("कल शाम को भेज दो", "hi"), ("kal shaam bhej dena bhai", "hinglish"),
    ("please deliver tomorrow", "en"), ("Monday afternoon", "en"), ("ok", None), ("600020", None)])
def test_language(text, expected):
    assert lang.detect(text) == expected


STOP = [
    'stop', 'STOP.', 'Stop!!', 'stop please',
    'pls stop', 'unsubscribe', 'Unsubscribe me', 'opt out',
    'stop it', 'stop sending me messages', "I don't want these messages", "don't text me again",
    'no more messages please', 'never message me again', 'leave me alone', 'remove my number from your list',
    'do not contact me', 'stop spamming me', 'message karna band karo', 'msg mat bhejo yaar',
    'mujhe aur message nahi chahiye', 'ye message band kar do', 'whatsapp mat karo', 'pareshan mat karo',
    'मुझे मैसेज मत भेजो', 'संदेश भेजना बंद करें', 'मैसेज नहीं चाहिए', 'स्टॉप',
    'मुझे परेशान मत करो', 'மெசேஜ் அனுப்ப வேண்டாம்', 'எனக்கு மெசேஜ் அனுப்பாதீங்க', 'செய்திகளை நிறுத்தவும்',
    'இனி செய்தி வேண்டாம்', 'ஸ்டாப்', 'message pannadhinga', 'message anupa vendam',
]
NOT_STOP = [
    "I didn't get any message", 'please message me before coming', 'stop at the main gate and call', 'near bus stop',
    "don't stop, deliver it tomorrow", 'I got your message, deliver tomorrow', 'message mila, kal bhej do', 'cancel mat karo',
    "don't send it today", 'kal mat bhejo', 'aapka message mila', 'மெசேஜ் கிடைத்தது, நாளை வாங்க',
    'text me when you arrive', 'I will not be available, message me first', 'mujhe message kar dena jab aao', "don't cancel",
]


@pytest.mark.parametrize("text, stop", [(t, True) for t in STOP] + [(t, False) for t in NOT_STOP])
@pytest.mark.parametrize("awaiting", ["date", "confirm"])
def test_stop_in_many_words(text, stop, awaiting):
    assert rules.understand(text, T, awaiting).stop is stop


# ------------------------------------------------------------------ messages that only make sense together with the plan
PLANNED = dict(awaiting="confirm", planned=D(5), address="Flat 12, Rose Street, Adyar")


@pytest.mark.parametrize("text, address", [
    ("flat 14 not 12", "Flat 14, Rose Street, Adyar"), ("sorry, it is flat 14", "Flat 14, Rose Street, Adyar"), ("sorry, 5 Rose Street", "Flat 12, 5 Rose Street, Adyar"),
    ("3rd floor", "Flat 12, Rose Street, Adyar, 3rd floor"), ("flat 12 is right", "Flat 12, Rose Street, Adyar"),
    ("Flat 3, Lily Road, Besant Nagar", "Flat 3, Lily Road, Besant Nagar"), ("my number is 9876543210", None), ("come at 5", None)])
def test_a_new_piece_of_the_address(text, address):
    assert rules.understand(text, T, **PLANNED).address_line == address


def test_the_next_day_is_counted_from_the_plan():
    assert rules.understand("no wait, next day same time", T, **PLANNED).date == D(6)
    assert rules.understand("3rd floor", T, **PLANNED).date is None  # not the 3rd of January
