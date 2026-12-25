"""Words the agent knows, as plain data. To teach it a word, edit this file only.

How a phrase is written:
  "day after tomorrow"  matches those words in a row (whole words, never part of a word)
  "நாளை*"               the * also accepts endings: நாளைக்கு, நாளையே ... (Tamil adds endings to words).
                        "ஆர்டர்*" accepts ஆர்டரை and ஆர்டரில் too: the dot on the last letter disappears then

Whole-word matching matters. An earlier version searched inside words and read
"नकली" (fake) as "कल" (tomorrow) and "சரியில்லை" (not right) as "சரி" (yes).
"""

# ---------------------------------------------------------------- English in other letters
# Hindi and Tamil customers write "संडे मॉर्निंग" or "சண்டே மார்னிங்", and so does voice typing. These words are
# read as the word on the left, so every English phrase below works in all three alphabets.
OTHER_LETTERS = {
    "yes": "यस येस யெஸ் எஸ்", "no": "नो நோ", "done": "डन டன்", "sure": "श्योर ஷ்யூர்*", "right": "राइट ரைட்*", "correct": "करेक्ट", "good": "गुड குட்", "fine": "फाइन ஃபைன்*",
    "wait": "वेट வெயிட்*", "later": "லேட்டர்*", "sorry": "सॉरी सोरी சாரி", "please": "प्लीज प्लीस ப்ளீஸ்* பிளீஸ்*", "problem": "प्रॉब्लम प्रोब्लम प्राब्लम ப்ராப்ளம்* பிராப்ளம்*", "wrong": "रॉन्ग रोंग राँग ராங்*",
    "hi": "हाय ஹாய்", "hello": "हेलो हैलो हलो ஹலோ* ஹெலோ*", "thank": "थैंक தேங்க்", "you": "यू யூ", "thanks": "थैंक्स தேங்க்ஸ்* தாங்க்ஸ்*", "thankyou": "थैंक्यू थैंक्यु தேங்க்யூ*",
    "today": "टुडे டுடே*", "tomorrow": "टुमारो टुमॉरो टूमारो टुमोरो டுமாரோ* டுமாரோவ்*", "day": "डे", "after": "आफ्टर ஆஃப்டர் ஆப்டர்", "before": "बिफोर பிஃபோர்", "next": "नेक्स्ट நெக்ஸ்ட்",
    "weekend": "वीकएंड वीकेन्ड வீக்கெண்ட்* வீகெண்ட்* வீக்எண்ட்*", "week": "वीक வீக்*",
    "morning": "मॉर्निंग मोर्निंग मार्निंग मॉर्निग மார்னிங்* மார்னிங*", "afternoon": "आफ्टरनून ஆஃப்டர்நூன்* ஆப்டர்நூன்*", "evening": "इवनिंग ईवनिंग इवेनिंग ईवेनिंग ஈவினிங்* ஈவ்னிங்* இவினிங்* இவ்னிங்*", "night": "नाइट नाईट நைட்*",
    "monday": "मंडे मन्डे मण्डे மண்டே*", "tuesday": "ट्यूसडे ट्यूजडे ट्यूस्डे टयूसडे டியூஸ்டே* டூஸ்டே* ட்யூஸ்டே*", "wednesday": "वेडनेसडे वेडनसडे वेंसडे वेन्सडे வெட்னஸ்டே* வெட்னெஸ்டே* வென்ஸ்டே*",
    "thursday": "थर्सडे थर्स्डे தர்ஸ்டே* தேர்ஸ்டே*", "friday": "फ्राइडे फ्रायडे फ्राईडे ஃப்ரைடே* ஃபிரைடே* ப்ரைடே* பிரைடே*", "saturday": "सैटरडे सेटरडे सटरडे सैटर्डे சாட்டர்டே* சட்டர்டே* சாடர்டே*", "sunday": "संडे सन्डे सण्डे சண்டே*",
    "any": "एनी எனி", "anytime": "एनीटाइम எனிடைம்*",
    "cancel": "केंसल केंसिल केन्सल कैन्सल कैन्सिल कैंसेल கான்சல்* கேன்ஸல்*", "return": "रिटर्न ரிட்டர்ன்* ரிடர்ன்*", "stop": "स्टाप स्टोप", "unsubscribe": "अनसब्सक्राइब அன்சப்ஸ்கிரைப்*", "change": "चेंज चेन्ज சேஞ்ச்* சேன்ஜ்*",
    "confirm": "कनफर्म கன்பார்ம்* கன்ஃபார்ம்*", "refund": "रीफंड रिफन्ड ரிஃபண்ட்* ரிபண்ட்*", "discount": "डिसकाउंट டிஸ்கௌண்ட்*", "cashback": "कैशबैक கேஷ்பேக்*", "offer": "ऑफर ஆஃபர்* ஆபர்*", "coupon": "कूपन கூப்பன்*",
    "payment": "பேமெண்ட்* பேமென்ட்*", "customer": "कस्टमर கஸ்டமர்*", "care": "केयर கேர்*", "manager": "मैनेजर மேனேஜர்*", "supervisor": "सुपरवाइजर சூப்பர்வைசர்*",
    "wife": "वाइफ वाईफ வைஃப்* வைப்*", "husband": "हस्बैंड हसबैंड हज़बैंड ஹஸ்பெண்ட்* ஹஸ்பண்ட்*", "brother": "ब्रदर ப்ரதர்* பிரதர்*", "sister": "सिस्टर சிஸ்டர்*", "mother": "मदर மதர்*", "father": "फादर ஃபாதர்* பாதர்*", "friend": "फ्रेंड फ्रैंड ஃப்ரெண்ட்* பிரெண்ட்*",
    "lunch": "लंच லஞ்ச்* லன்ச்*", "office": "ஆபீஸ்* ஆஃபீஸ்* ஆபிஸ்* ஆஃபிஸ்*", "meeting": "மீட்டிங்*",
    "एड्रेस": "अड्रेस ऐड्रेस एडरेस एड्रैस", "அட்ரஸ்": "அட்ரெஸ்* அட்ரஸ்ஸ*",
}

# ---------------------------------------------------------------- yes / no (see is_yes() in rules.py)
# At the start of a message these mean yes, whatever comes after: "yes, I'll be at home".
YES = """yes yess yea yeah yep yup ya yah y ys ok okay okey okie oki okk k kk sure confirm confirmed agree agreed affirmative absolutely definitely certainly
haan haa han ha hn hanji haanji ji bilkul pakka zaroor jarur chalega manzoor
हाँ हां हा जी बिल्कुल बिलकुल पक्का कन्फर्म कंफर्म ओके चलेगा जरूर मंजूर पुष्टि सहमत स्वीकार
aam aama aamaa aamam amam ama sari seri sare saringa seringa
ஆம் ஆமா* ஆமாம்* சரி சரிங்க* சரிதான்* ஓகே* உறுதி* கன்ஃபர்ம்* கன்பர்ம்* நிச்சயம்* நிச்சயமா* சம்மதம்* சம்மதி* ஒப்புக்கொள்* ஆகட்டும்*
👍 ✅ 👌 ✔""".split() + [
    "all right", "of course", "go ahead", "sounds good", "sounds great", "looks good", "that works", "works for me", "all good", "please do", "will do",
    "theek hai", "theek h", "thik hai", "thik h", "teek hai", "tik hai", "sahi hai", "ठीक है", "सही है", "good to go", "let's do it", "lets do it", "let's go with"]
DO_IT = ["update it", "update that", "update accordingly", "update the details", "update my details", "update the address", "update my address", "update kar*", "अपडेट कर*", "அப்டேட்*"]  # after a yes: no new wish
WANTS_TO_CONFIRM = ["like to confirm that", "like to confirm this", "like to confirm it", "like to confirm the delivery", "like to confirm the slot", "like to confirm the order", "like to confirm my order", "like to confirm my delivery", "happy to confirm"]
YES_ONLY_FIRST = {"ji", "जी", "y", "k", "ya", "ha", "हा"}  # elsewhere they are only polite or filling words: "thank you ji"
# These are a yes only when nothing else is in the message: "fine" is a yes, "right now I'm busy" is not.
YES_WEAK = """right correct done fine good great perfect cool nice alright works super superb excellent awesome wonderful fantastic lovely brilliant amazing proceed approved noted badhiya बढ़िया theek thik teek tik sahi ठीक सही उचित""".split() + [
    "do it", "kar do", "kar dijiye", "kar dena", "kar de", "कर दो", "कर दीजिए", "कर देना", "கரெக்ட்*", "சரியா இருக்கு*", "சரியாக இருக்கு*", "சரியா இருக்கிற*", "சரியாக இருக்கிற*", "சரியாக உள்ளது*", "i will be at home", "i'll be at home", "i will be home", "i'll be home", "main ghar pe rahunga", "main ghar par rahunga",
    "main ghar pe rahungi", "main ghar par rahungi", "ghar pe hi rahunga", "ghar par hi rahunga", "मैं घर पर रहूँगा", "मैं घर पर रहूंगा", "मैं घर पर रहूँगी", "வீட்டில் இருப்பேன்", "வீட்ல இருப்பேன்", "veetla irupen"]
# contain a "no" word but mean "fine"
NO_PROBLEM = ["no problem", "no problems", "no issue", "no issues", "no worries", "no change", "no changes", "nothing to change", "no need to change", "no landmark",
              "koi landmark nahi", "landmark nahi hai", "koi baat nahi", "koi bat nahi", "koi dikkat nahi", "koi problem nahi", "kuch nahi badalna",
              "कोई बात नहीं", "कोई दिक्कत नहीं", "कुछ नहीं बदलना", "மாற்ற வேண்டாம்*", "மாத்த வேண்டாம்*", "maatha vendam", "maathaa vendam",
              "paravala", "paravayilla", "parava illa", "பரவாயில்லை*", "பரவால்ல*"]
NO = """no nope nah n wrong incorrect nahi nahin nhi nai naa galat नहीं नही ना न गलत ग़लत
illa illai ille இல்லை* இல்ல தவறு* தப்பு* ❌ 👎""".split()
# a "yes" word with a "not" next to it is a no: "not correct", "sahi nahi", "சரியில்லை"
NOT_YES_PHRASES = ["சரியில்லை*", "சரியில்ல*", "சரியா இல்லை*", "சரியா இல்ல*", "சரியல்ல*", "sariyilla", "sariya illa", "seriya illa"]

# Not now, or only under a condition: "ok let me check", "haan ruko", "yes if it is free"
HOLD = ["wait", "please wait", "hold on", "hang on", "later", "not now", "not yet", "let me", "lemme", "think", "thinking", "check", "if", "unless", "depends", "maybe", "may be",
        "may not", "might not", "perhaps", "not sure", "one minute", "1 minute", "a minute", "one min", "1 min", "2 min", "5 min", "2 mins", "5 mins", "2 minutes", "5 minutes", "10 minutes",
        "one sec", "1 sec", "a sec", "one second", "a second", "give me", "need to ask", "have to ask", "will ask", "will confirm", "i'll confirm", "ill confirm", "to confirm",
        "confirm later", "let you know", "will tell", "will reply", "will inform", "get back to", "busy now", "busy right now",
        "ruko", "rukiye", "rukna", "ruk", "baad mein", "baad me", "baad mai", "dekhta", "dekhti", "dekhte", "dekhke", "dekh ke", "dekh kar", "sochta", "sochti", "sochte",
        "soch ke", "soch kar", "sochkar", "batata", "batati", "batate", "bata ta", "bata ti", "bataunga", "bataungi", "bata dunga", "bata dungi", "bolta", "bolti", "bolunga", "puchta", "puchti", "poochta",
        "puchke", "puch ke", "puch kar", "poochh kar", "agar", "shayad", "ek minute", "ek min", "do minute", "thodi der", "thoda ruk*",
        "confirm karta", "confirm karti", "confirm karunga", "confirm karungi", "abhi nahi", "abhi nai", "abhi busy", "busy hu abhi", "busy hoon abhi",
        "some more time", "need time", "need some time", "need more time", "thoda time", "thoda samay", "time chahiye", "थोड़ा समय", "थोड़ा टाइम", "थोड़ा वक्त", "कुछ समय", "समय चाहिए",
        "रुको", "रुकिए", "रुकना", "बाद में", "देखता", "देखती", "देखकर", "सोच*", "बताता", "बताती", "बताऊँगा", "बताऊंगा", "बताऊँगी", "बताऊंगी", "पूछ*", "अगर", "शायद", "एक मिनट", "थोड़ी देर",
        "अभी नहीं", "अभी व्यस्त", "aprom", "apram", "apuram", "appuram", "appram", "piragu", "yosichu", "yosikiren", "yosikaren", "paakuren", "paakren", "pakren", "parkiren",
        "solren", "solluren", "solran", "solriren", "irunga", "konjam", "பார்க்கிற*", "பாக்குற*", "பார்த்து*", "பாத்து*", "யோசி*", "சொல்ற*", "சொல்கிற*", "சொல்லுற*", "அப்புறம்*", "அப்பறம்*",
        "பிறகு*", "பின்னர்*", "கேட்டு*", "இருங்க*", "கொஞ்சம்*", "ஒரு நிமிஷம்*", "ஒரு நிமிடம்*", "இப்போ முடியாது*", "இப்ப முடியாது*"]
# talking to somebody at home first is a "wait", talking to anybody else is a wish for a person
TALK_TO = ["talk to", "talk with", "speak to", "speak with", "discuss with", "ask", "baat kar*", "baat karni", "puch*", "पूछ*", "बात कर*", "சொல்லி*", "கேட்*", "கேக்க*", "பேச*", "pesi*", "pesanum", "kekkanum", "ketu*", "kettu*"]
KNOWS = ["done with", "i know", "pata hai", "malum hai", "maloom hai", "पता है"]  # "yes I know, but ...": no answer either
WILL_SEND = ["will send it", "will send you", "will send the", "will send my", "i'll send", "ill send", "let me send", "sending you", "bhejta hu", "bhejta hoon", "bhejta hun", "bhejti hu", "bhejti hoon", "bhejunga", "bhejungi", "bhej dunga", "bhej dungi", "bhejta address",
             "भेजता हूँ", "भेजता हूं", "भेजती हूँ", "भेजती हूं", "भेजूंगा", "भेजूँगा", "भेज दूंगा", "भेज दूँगा", "anuppuren", "anupuren", "anuppren", "anupren", "அனுப்புறேன்*", "அனுப்பறேன்*", "அனுப்புகிறேன்*", "அனுப்புவேன்*"]
# A question, or "go on, speak", but no answer: "yes what do you want", "haan boliye"
ASKING = """what what's whats why who who's whom whose which when where how kya kyu kyun kyon kaun kon kab kahan kaha kaise kitna kitne kitni kaunsa konsa bolo boliye bol kahiye bataiye batao
kaisa kaisi क्या क्यों कौन कब कहाँ कहां कैसे कैसा कैसी कितना कितने कितनी बोलो बोलिए बोलिये बताइए बताओ कहिए enna yaaru yen edhukku epdi eppadi evlo eppo enga sollunga
என்ன யார் யாரு* ஏன் எதுக்கு* எப்படி* எவ்வளவு* எவ்ளோ* எப்போ* எங்க* சொல்லுங்க*""".split() + ["tell me", "bata do", "speaking", "bol raha", "bol rahi", "बता दो"]
ASKS_FIRST = set("is are am do does did can could will would should shall has have was were isn't aren't".split())  # "is this correct", "should I say yes"
# May stand next to a weak yes, or before a strong one: "that's fine with me, thanks", "hmm ok"
FILLER = set("""i i'm im i'll ill i'd id me we we'll us my our you your u it it's its is am are be been was will would that that's thats this these then so very all quite just also too
the a an and for with to at on in of by from time timing timings slot day date address order parcel package delivery everything details plan schedule scheduled
please pls plz kindly thanks thank thankyou thx tq ty much many lot bye sir madam mam ma'am bro brother dear team hi hello hey hmm hm oh ah arre arey acha achha accha actually
home house there here available free waiting ready keep cash money have see seems look looks sound sounds work works needed required deliver send bring come book arrange said say again once
hai h hain ho hu hoon hun rahega rahegi hoga hogi rahunga rahungi rahenge milunga milungi main mai mein hum aap ap mera meri mere ko ke ka ki pe par se tak ye yeh wo woh vo bhai bhaiya yaar boss na
toh hi bhi sab samay ghar dhanyavaad shukriya bhejo bhej de do dena dijiye dijiyega kar karo karna kijiye aa aao aana jao jana aaiye
है हैं हूँ हूं हो होगा रहेगा रहेगी रहूँगा रहूंगा रहूँगी रहूंगी मैं मुझे हम आप मेरा मेरी को के का की पर पे से तक यह ये वह वो भाई भैया जी सब समय टाइम घर धन्यवाद शुक्रिया भेज भेजो दो दें देना दीजिए दीजिएगा कर करो करें
कीजिए आ आइए आना जाइए naan enaku enakku neenga anna akka romba nandri neram irukku iruku iruken irupen veetla anuppunga anupunga vaanga panni pannunga podunga kudunga dhaan than
நான் எனக்கு நீங்க நீங்கள் அண்ணா அக்கா ரொம்ப நன்றி நேரம் நேரத்தில் டைம் இருக்கு இருக்கிறது இருக்கேன் இருப்பேன் வீட்டில் வீட்ல அனுப்புங்க அனுப்புங்கள் அனுப்பவும் வாங்க வாருங்கள் பண்ணுங்க பண்ணிடுங்க
செய்யுங்கள் செய்யவும் தான் அந்த இந்த அது இது சரியாக சரியா மிகவும் மிக மிக்க""".split()) | YES_ONLY_FIRST

# ---------------------------------------------------------------- "not"
NOT_BEFORE = """not don't dont won't wont can't cant cannot couldn't isn't isnt aren't never avoid except didn't didnt haven't havent hasn't hasnt
wouldn't doesn't doesnt""".split()                                      # English: comes before the word it negates
NOT_AFTER = """nahi nahin nhi nai mat नहीं नही मत illa illai ille vendam vendaam venda venam venaam vena mudiyadhu mudiyathu mudiyaadhu maaten mattan maatten இல்லை* இல்ல வேண்டாம்* வேணாம்* முடியாது* மாட்டேன்* மாட்டோம்*""".split()   # Hindi, Tamil: comes after it
UNAVAILABLE = """busy unavailable travelling traveling difficult impossible inconvenient tough mushkil kashtam बिजी व्यस्त मुश्किल कठिन கஷ்டம்*""".split() + [
    "out of station", "out of town", "on leave", "bahar hu", "bahar hoon", "bahar hun", "bahar rahunga", "bahar rahungi", "बाहर हूँ", "बाहर हूं", "बाहर रहूँगा", "ஊருக்கு போறேன்*", "ஊர்ல இல்ல*", "ஊரில் இல்ல*", "வெளியூர்*"]
AWAY = """away vacation holiday trip tour village gaon gaanv hometown native abroad hospital गाँव गांव ooru oorla""".split()  # "in my village till Sunday"
BUSY = ["busy", "driving", "drive kar raha", "in a meeting", "in meeting", "meeting mein", "at work", "at office", "in office", "office mein", "office me", "बिजी", "व्यस्त", "मीटिंग में", "ऑफिस में", "பிஸி*", "வேலையில்*",
        "have work", "have a meeting", "have an exam", "have an appointment", "have a doctor's appointment", "kaam hai", "office hai", "office jana", "meeting hai", "exam hai", "काम है", "ऑफिस है", "ऑफिस जाना", "मीटिंग है", "வேலை இருக்*", "velai iruk*", "office iruk*", "office இருக்*", "meeting இருக்*"]  # alone: "not now"
CORRECTION = ["actually", "sorry", "i mean", "no wait", "no no", "instead", "rather", "matlab"]
CLAUSE_BREAK = ["but", "lekin", "magar", "लेकिन", "मगर", "ஆனால்*", "ஆனா", "aana", "so", "because", "since", "kyunki", "isliye", "क्योंकि", "इसलिए", "அதனால*"]
BUT = ["but", "lekin", "magar", "par", "pr", "लेकिन", "मगर", "पर", "ஆனால்*", "ஆனா", "aana"]  # right after a yes
# with these, "kal" / "कल" means yesterday, not tomorrow
PAST = """tha thi aaya aya aayi gaya gayi था थी थे आया आई गया गई""".split()
SAID = set("kaha bola bataya likha कहा बोला बताया लिखा".split())
YESTERDAY = """yesterday nethu netru நேற்று* நேத்து*""".split()

# ---------------------------------------------------------------- days
TODAY = """today tdy aaj aj आज inniku innaiku innaikku inaiku indru inru இன்று* இன்னைக்கு* இன்னிக்கு* இன்றைக்கு* இன்றைக்கே*""".split()
TONIGHT = ["tonight", "aaj raat", "आज रात"]
NOW = ["now", "right now", "abhi", "अभी", "ippo", "ippa", "ipove", "இப்போ", "இப்ப", "இப்போது", "இப்பவே*", "இப்போதே*"]  # today, if they are at home or want it sent
AT_HOME = ["i am home", "i'm home", "im home", "at home", "be home", "is home", "be there", "available", "i'm free", "i am free", "ghar pe", "ghar par", "घर पर", "veetla", "வீட்ல*", "வீட்டில்*", "வீட்டுல*"]
TOMORROW = """tomorrow tmrw tmr tmrrw tommorow tomorow tommorrow tomm 2moro kal कल naalai nalai naalaiku naalaikku nalaiku nalaikku
naalaki nalaki naalikku நாளை* நாளைக்கு*""".split()
DAY_AFTER = ["day after tomorrow", "day after tmrw", "day after tom", "day after", "parso", "parson", "parsu", "परसों", "परसो",
             "naalai marunaal", "nalai marunal", "naalaiku marunaal", "naalanniku", "nalanniku", "naalannaikku",
             "நாளை மறுநாள்*", "நாளைக்கு மறுநாள்*", "நாளை மறுதினம்*", "நாளைக்கு மறுதினம்*", "நாளன்னைக்கு*", "நாளான்னைக்கு*", "மறுநாள்*"]
NEXT_DAY = ["next day", "day after that", "one day later", "a day later", "agle din", "अगले दिन", "அடுத்த நாள்*", "adutha naal"]  # after the day we are talking about
WEEKDAYS = {
    0: "monday mon somvar somwar somvaar somwaar sombar sombaar सोमवार thingal thingkal திங்கள்* திங்கட்*",
    1: "tuesday tue tues mangalvar mangalwar mangalvaar mangalwaar mangal मंगलवार sevvai செவ்வாய்*",
    2: "wednesday wed budhvar budhwar budhvaar budhwaar budh बुधवार budhan pudhan புதன்*",
    3: "thursday thu thur thurs guruvar guruwar guruvaar guruwaar veervar veervaar गुरुवार गुरूवार वीरवार viyazhan vyazhan வியாழன்* வியாழக்*",
    4: "friday fri shukravar shukrawar shukravaar shukrawaar shukra शुक्रवार velli vellikizhamai வெள்ளி*",
    5: "saturday sat shanivar shaniwar shanivaar shaniwaar shanichar शनिवार sani sanikizhamai சனி*",
    6: "sunday sun ravivar raviwar ravivaar raviwaar itwar itvaar itwaar रविवार इतवार nyayiru gnayiru ஞாயிறு* ஞாயிற்று*",
}
MONTHS = {
    1: "jan january जनवरी ஜனவரி*", 2: "feb february फरवरी फ़रवरी பிப்ரவரி*", 3: "mar march मार्च மார்ச்*", 4: "apr april अप्रैल ஏப்ரல்*",
    5: "may मई மே", 6: "jun june जून ஜூன்*", 7: "jul july जुलाई ஜூலை*", 8: "aug august अगस्त ஆகஸ்ட்*",
    9: "sep sept september सितंबर செப்டம்பர்*", 10: "oct october अक्टूबर அக்டோபர்*", 11: "nov november नवंबर நவம்பர்*",
    12: "dec december दिसंबर दिसम्बर டிசம்பர்*",
}
HOLIDAYS = {  # (day, month)
    (31, 12): ["new year eve", "new year's eve", "new years eve", "nye"], (1, 1): ["new year", "new year's day", "new years day", "new years", "naya saal", "naye saal", "नया साल", "नए साल", "नये साल", "நியூ இயர்*", "புத்தாண்டு*"],
    (25, 12): ["christmas", "xmas", "क्रिसमस", "கிறிஸ்துமஸ்*"], (14, 1): ["sankranti", "makar sankranti", "संक्रांति"], (15, 1): ["pongal", "பொங்கல்*"], (26, 1): ["republic day"],
}
WEEKEND = ["weekend", "week end", "weekends", "वीकेंड"]
NEXT_WEEK = ["next week", "agle hafte", "agla hafta", "agle week", "अगले हफ्ते", "अगले हफ़्ते", "अगले सप्ताह", "adutha vaaram", "அடுத்த வாரம்*"]
NUMBER_WORDS = {  # for "in two days" and for "gyarah baje"
    1: "one ek एक onnu oru ஒரு ஒன்று", 2: "two do दो rendu ரெண்டு இரண்டு", 3: "three teen तीन moonu மூணு மூன்று",
    4: "four char chaar चार naalu நாலு நான்கு", 5: "five paanch panch पाँच पांच anju அஞ்சு ஐந்து",
    6: "six chhe che chhah chah छह छः छे छै aaru ஆறு", 7: "seven saat sat सात ezhu ஏழு", 8: "eight aath aat आठ ettu எட்டு",
    9: "nine nau नौ onbathu ombathu ஒன்பது ஒம்பது", 10: "ten das dus दस pathu பத்து", 11: "eleven gyarah gyaarah gyara ग्यारह pathinonnu padhinoru பதினொன்று பதினோரு பதினொரு",
    12: "twelve barah baarah बारह pannendu பன்னிரண்டு பன்னெண்டு",
}
DAY_UNIT = "day days din दिन naal நாள் நாளில் நாட்கள்*".split()
LATER = "baad later hence बाद kazhichu kalichu kazhithu apram கழித்து* கழிச்சு* பிறகு அப்புறம்*".split() + ["from now", "from today"]
DATE_WORD = "tarikh tareekh tarik taarikh date तारीख तारीख़ தேதி* thethi thedhi".split()
ANY_DAY = ["any day", "anyday", "as soon as possible", "asap", "earliest", "soonest", "whichever day", "koi bhi din", "kisi bhi din", "jitni jaldi",
           "jaldi se jaldi", "jaldi", "जल्दी", "कोई भी दिन", "किसी भी दिन", "seekiram", "சீக்கிரம்*", "எந்த நாளும்*", "எந்த நாள்*"]
# next to a day. English says it before the day, Hindi and Tamil after it
AFTER_FIRST, UNTIL_FIRST, BEFORE_FIRST = {"after", "post"}, {"till", "until", "til", "upto"}, {"before", "by"}
AFTER_LAST = ["ke baad", "k baad", "के बाद", "ku apram", "ku aprom", "kku apram", "ku piragu", "பிறகு*", "அப்புறம்*", "பின்*", "மேல்*"]
UNTIL_LAST = ["tak", "तक", "varai", "varaikkum", "varaikum", "வரை*"]
BETWEEN = ("ke beech", "k beech", "ke bich", "ke bech", "के बीच", "க்குள்", "க்கு இடையில்", "க்கு நடுவில்")  # "12 se 2 ke beech"
BEFORE_LAST = ["se pehle", "se pahle", "ke pehle", "से पहले", "munnadi", "முன்*"]
AFTER_THAT = ["after that", "uske baad", "us ke baad", "उसके बाद", "adhukku apram", "adhukku aprom", "அதுக்கு அப்புறம்*", "அதற்கு பிறகு*", "அதன் பிறகு*"]

# ---------------------------------------------------------------- time of day
GREETING_TIMES = ["good morning", "good afternoon", "good evening", "good night", "gud morning", "gm", "kaalai vanakkam", "maalai vanakkam",
                  "nalla maalai", "காலை வணக்கம்", "மாலை வணக்கம்", "शुभ प्रभात", "शुभ संध्या"]
# Words worth a spelling check: "tommorow", "aftrnoon", "dophar"
SPELL = """tomorrow morning afternoon evening monday tuesday wednesday thursday friday saturday sunday december january dopahar somvar mangalvar budhvar guruvar shukravar shanivar ravivar
naalaiku naalaikku kaalaila maalaila madhiyam saayangaalam nyayiru""".split()
WINDOWS = {
    "morning": ["morning", "mornings", "mrng", "mrning", "forenoon", "first half", "before lunch", "before noon", "b4 noon", "b4 lunch", "subah", "subha", "suba", "savere", "sawere", "सुबह", "सवेरे", "प्रातः", "प्रातःकाल", "प्रातकाल",
                "kaalai", "kalai", "kaalaila", "kalaila", "kaalaiyil", "kaalaile", "காலை*", "முற்பகல்*"],
    "afternoon": ["afternoon", "afternoons", "noon", "midday", "mid day", "lunch", "lunch time", "second half", "dopahar", "dopehar", "dupahar", "duphar", "दोपहर", "अपराह्न", "मध्याह्न", "madhiyam", "mathiyam",
                  "madhiyama", "மதிய*", "மதியத்து*", "மத்தியானம்*", "பிற்பகல்*"],
    "evening": ["evening", "evenings", "evng", "eve", "night", "nite", "after office", "after work", "office ke baad", "shaam", "sham", "saanjh", "raat", "शाम", "साम", "सायं", "सायंकाल", "संध्या", "साँझ", "रात", "ऑफिस के बाद",
                "maalai", "malai", "maalaila", "maalaiyil", "saayangaalam", "saayangalam", "sayangalam", "sayangaalam", "sayandharam", "saayandharam", "saayandhiram", "sayandhiram", "saayanthiram", "sayanthiram", "மாலை*", "இரவு*", "சாயங்காலம்*",
                "சாயந்திரம்*", "ராத்திரி*"],
}
ANY_TIME = ["anytime", "any time", "any slot", "whole day", "full day", "all day", "entire day", "whenever", "no preference", "your choice", "you decide", "up to you", "kabhi bhi", "kisi bhi time",
            "kisi bhi samay", "koi bhi time", "pura din", "poora din", "din bhar", "jab bhi", "dono time", "aap dekh lo", "कभी भी", "किसी भी समय", "किसी भी टाइम", "पूरे दिन",
            "पूरा दिन", "दिन भर", "जब भी", "eppo venalum", "eppo venumnalum", "eppa venalum", "eppovum", "எப்போ வேணும்னாலும்*", "எப்போ வேணாலும்*",
            "எப்போது வேண்டுமானாலும்*", "எப்பொழுது வேண்டுமானாலும்*", "எந்த நேரமும்*", "எந்த நேரத்திலும்*", "நாள் முழுவதும்*"]
ANY_SHORT = ["any", "anything", "koi bhi", "kuch bhi", "कोई भी", "ஏதாவது*"]  # only as a short answer to "what time?"

# ---------------------------------------------------------------- what the customer wants
STOP = ["stop", "stopp", "unsubscribe", "opt out", "optout", "band karo", "band kar do", "band kijiye", "स्टॉप", "बंद करो", "बंद करें", "बंद कीजिए", "ஸ்டாப்*", "நிறுத்து*"]  # only as a short command, see rules.py
STOP_PHRASES = ["stop messaging", "stop sending", "stop texting", "stop messages", "stop spamming", "don't send me message*", "dont send me message*", "don't send message*", "dont send message*", "do not send message*", "don't send any message*", "no more messages", "no more message", "no more msg", "no more msgs", "no more texts",
                "don't message", "dont message", "do not message", "don't contact", "dont contact", "do not contact", "leave me alone", "block me", "remove me", "remove my number", "delete my number", "take me off", "from your list", "number hata*", "number delete kar*", "list se hata*", "नंबर हटा*", "नंबर डिलीट*", "लिस्ट से हटा*", "நம்பரை நீக்*", "contact mat kar*", "contact mat kijiye",
                "संपर्क न करें", "संपर्क मत*", "मैसेज न करें", "मैसेज न भेजें", "message mat karo", "message mat bhejo", "msg mat karo", "msg mat bhejo", "message band karo",
                "message band", "msg band", "spam band", "मैसेज मत", "मैसेज बंद", "मेसेज मत", "मेसेज बंद", "संदेश मत", "message vendam", "message anuppadheenga",
                "message pannadheenga", "மெசேஜ் வேண்டாம்*", "மெசேஜ் அனுப்பாதீங்க*", "மெசேஜ் அனுப்பாதீர்கள்*", "செய்தி அனுப்பாதீர்கள்*", "நிறுத்துங்கள்*", "நிறுத்துங்க*", "தொடர்பு கொள்ள வேண்டாம்*"]
DISTURB = ["don't disturb", "dont disturb", "do not disturb", "stop disturbing", "don't bother", "dont bother", "do not bother", "stop bothering", "pareshan mat kar*", "pareshaan mat kar*", "tang mat kar*",
           "परेशान मत कर*", "परेशान न कर*", "तंग मत कर*", "thollai panna*", "தொந்தரவு*", "தொல்லை*"]  # a STOP, unless it comes with an insult: then we end politely
# "don't call me" ends the chat too, unless the same message is about the delivery: "don't call, just come tomorrow"
STOP_CALLS = ["stop calling", "don't call me", "dont call me", "do not call me", "never call", "call mat kar*", "phone mat kar*", "कॉल मत*", "फोन मत*", "call pannadheenga", "கால் பண்ணாதீங்க*"]
# a word for "message" near a word for "stop" is a STOP too, however the sentence is built (rules.py)
MESSAGE_WORD = """message messages messaging msg msgs sms text texts texting whatsapp notification notifications मैसेज मेसेज मैसेजेस संदेश सन्देश एसएमएस व्हाट्सएप
மெசேஜ்* மெசேஜ* செய்தி* வாட்ஸ்அப்*""".split()
STOP_WORD = """stop band bandh bund mat quit बंद बन्द मत வேண்டாம்* வேணாம்* அனுப்பாத* நிறுத்த* பண்ணாத* vendam vendaam venda anuppadhinga anuppadheenga
anupadhinga pannadhinga pannadheenga niruthunga""".split()
NOT_STOP = ["bus stop", "metro stop", "tram stop", "auto stop", "don't stop", "dont stop", "do not stop", "last stop"]

CANCEL = ["cancel", "cancelled", "canceled", "cancle", "return", "rto", "send back", "send it back", "take it back", "take back", "wapas le", "radd", "rad kar*", "वापस ले", "रद्द", "निरस्त", "कैंसल", "कैंसिल",
          "ரத்து*", "கேன்சல்*", "திருப்பி அனுப்பு*", "திருப்பி அனுப்பி*", "thiruppi anuppunga", "thiruppi anupunga",
          "don't deliver", "dont deliver", "do not deliver", "stop the delivery", "stop delivery", "stop my order", "stop the order", "deliver mat karo", "delivery mat karo", "डिलीवर मत*", "डिलीवरी मत*",
          "i refuse", "refuse to take", "won't take it", "won't accept"]
# a reason to send it back
NO_USE = ["ordered by mistake", "order by mistake", "placed by mistake", "mistakenly ordered", "galti se order", "order galti se", "गलती से ऑर्डर",
          "already bought", "already purchased", "bought it from", "bought from", "purchased it from", "purchased from", "bought another", "purchased another", "bought elsewhere", "bought it elsewhere", "purchased elsewhere", "purchased it elsewhere",
          "got another one", "took too long", "taking too long", "too late now", "வேறு இடத்தில் வாங்க*", "வேற இடத்துல வாங்க*", "வெளியே வாங்க*", "கடையில் வாங்க*", "கடைல வாங்க*", "kahin aur se le", "कहीं और से", "cheaper elsewhere", "found it cheaper", "got it cheaper", "sasta mil gaya", "se le liya", "se kharid liya", "kharid liya", "से ले लिया", "खरीद लिया", "kaam ka nahi", "काम का नहीं", "changed my mind", "change of mind", "mann badal gaya", "man badal gaya", "मन बदल गया", "மனசு மாறி*", "மனம் மாறி*", "too expensive", "mehnga hai", "mehenga hai", "महंगा है"]
# next to a day: they are back on that day. "Back on Sunday, Monday works" means Monday
BACK = """back return returning reach reaching lautunga lautungi lautenge laut lautna aaunga aaungi aunga aungi pahunchunga pahuchunga pahunchungi pahuchungi लौटूंगा लौटूँगा लौटूंगी लौटूँगी लौटेंगे आऊंगा आऊँगा आऊंगी आऊँगी
varuven vandhuduven vandhuruven thirumbi வருவேன்* வந்துடுவேன்* வந்துருவேன்* திரும்பி*""".split()
# next to a time: they are at home from then on. "I'm back by 6", "7 baje aata hu"
FROM_THEN_ON = """back home reach free return aata aati aate aaunga aaungi aunga aungi pahunchta pahunchti pahuchta pahuchti lautta lautti आता आती पहुँचता पहुंचता पहुँचती पहुंचती लौटता लौटती varuven vandhuduven வருவேன்* வந்துடுவேன்*""".split()
COMING_BACK = ["wapas aa", "wapas aaya", "wapas aayi", "wapas aaye", "wapas aaunga", "wapas aaungi", "wapas aunga", "wapas aungi", "wapas aayenge", "wapas aaenge", "wapas aata", "wapas aati", "wapas aake", "wapas aakar",
               "wapas aane", "wapas aana", "wapas ja*", "wapas ghar", "वापस आ*", "वापस जा*", "वापस घर*", "i'll return", "i will return", "will return on", "will return by", "when i return", "after i return", "once i return",
               "return home", "return on", "return from", "return by"]
WHO_CANCELLED = ["who cancel*", "why cancel*", "why was it cancel*", "why is it cancel*", "kisne cancel*", "cancel kisne", "cancel kyu*", "kyu cancel*", "किसने कैंस*", "किसने रद्द*"]
NOT_WANTED = ["wapas", "wapis", "vapas", "वापस", "don't want", "dont want", "do not want", "didn't want", "not interested", "no need", "zarurat nahi", "zaroorat nahi", "jarurat nahi", "jaroorat nahi", "जरूरत नहीं", "आवश्यकता नहीं", "rather not", "decided not", "won't be taking", "won't be accepting", "will not take", "will not accept", "not going to take", "not going to accept", "don't need", "dont need", "do not need", "not needed", "no longer need*",
              "mann nahi", "man nahi hai", "मन नहीं", "pidikala", "pidikkala", "பிடிக்கல*", "பிடிக்கவில்லை*", "nahi chahiye", "nai chahiye", "nhi chahiye", "nahi lena", "nahi lunga", "nahi lungi", "nahi lenge", "mat bhejo", "mat bhejna", "mat bhejiye",
              "नहीं चाहिए", "नही चाहिए", "नहीं लेना", "नहीं लेनी", "नहीं लूँगा", "नहीं लूंगा", "नहीं लूँगी", "नहीं लूंगी", "नहीं लेंगे", "मत भेजो", "मत भेजना", "मत भेजिए", "vendam", "vendaam", "venda", "venam", "venaam", "thevai illa", "anuppa vendam",
              "வேண்டாம்*", "வேணாம்*", "தேவை இல்லை*", "தேவையில்லை*", "தேவைப்படல*"]
TAKE_IT = set("take accept receive buy have keep get continue deliver send order purchase it".split())       # "I don't want to take it", but not "I don't want to pay cash"
OTHER_NEED = set("call calls calling message messages otp bag bill receipt help refund discount worry change changes".split())  # "no need to call"
NOT_ORDERED = ["never placed", "didn't place", "didnt place", "did not place", "haven't placed", "not placed", "not ordered", "didn't order", "didnt order", "did not order", "haven't ordered", "havent ordered", "never ordered", "not my order",
               "not mine", "isn't mine", "isnt mine", "isn't my order", "is not my order", "wrong person", "wrong number", "never bought", "didn't buy", "didnt buy", "did not buy", "haven't bought", "not bought", "don't know about this", "dont know about this", "don't know this order", "not aware of", "don't recognise", "don't recognize", "dont recognise", "dont recognize",
               "someone else's", "somebody else's", "someone elses", "fake order", "who ordered", "order nahi kiya", "order nahi kia", "order nhi kiya", "order hi nahi kiya", "order kiya hi nahi", "order kiya nahi", "order nahi diya", "koi order nahi", "kuch order nahi",
               "nahi mangaya", "nahi manga", "nahi mangwaya", "nahi mangvaya", "mangaya hi nahi", "mangaya nahi", "mangwaya hi nahi", "mangwaya nahi", "manga hi nahi", "mera order nahi", "mera nahi hai", "mera nahi", "kisi aur ka", "kiska order", "kisne order", "kisne mangaya", "galat number",
               "ऑर्डर नहीं किया", "ऑर्डर नही किया", "ऑर्डर नहीं दिया", "ऑर्डर ही नहीं किया", "ऑर्डर किया ही नहीं", "ऑर्डर किया नहीं", "नहीं मंगाया", "नहीं मँगाया", "नहीं मंगवाया", "मंगाया ही नहीं", "मंगवाया ही नहीं", "मंगाया नहीं", "मंगवाया नहीं", "मेरा ऑर्डर नहीं", "मेरा नहीं है", "मेरा नहीं", "ऑर्डर मेरा नहीं", "किसी और का", "किसने ऑर्डर", "किसका ऑर्डर", "गलत नंबर",
               "order pannala", "order pannale", "order panala", "order pannave illa", "order seiyala", "en order illa", "ennoda order illa",
               "ஆர்டர* செய்யவில்லை*", "ஆர்டர* செய்யல*", "ஆர்டர* பண்ணல*", "ஆர்டர* பண்ணவில்லை*", "ஆர்டர* பண்ணவே இல்ல*", "ஆர்டர* செய்யவே இல்ல*", "என் ஆர்டர் இல்லை*", "என் ஆர்டர் இல்ல*", "என்னோட ஆர்டர் இல்ல*", "என்னோடது இல்ல*", "என்னுடையது இல்லை*",
               "எங்களோடது இல்ல*", "எங்களுடையது இல்ல*", "எங்கள் ஆர்டர் இல்ல*", "எங்க ஆர்டர் இல்ல*", "வேற யாரோ*", "வேறு யாரோ*", "என்னுடைய ஆர்டர் இல்ல*", "என்னுடைய ஆர்டர் அல்ல*", "என் ஆர்டர் அல்ல*", "don't recall order*", "do not recall order*", "don't remember order*", "do not remember order*"]
NOT_ORDERED_SHORT = ["வாங்கவில்லை*", "வாங்கல*", "வாங்கவே இல்ல*", "எதுவும் இல்ல*", "vaangala", "vangala", "vaangave illa", "nothing from you", "i didn't", "i did not", "she didn't", "he didn't", "we didn't", "they didn't", "nobody did", "no one did", "nobody ordered", "no one ordered", "kisi ne nahi", "maine nahi", "maine to nahi", "humne nahi", "kiya hi nahi", "किया ही नहीं",
                     "मैंने नहीं", "किसी ने नहीं", "हमने नहीं", "நான் இல்ல*", "யாரும் இல்ல*", "naan illa"]  # only as an answer to "did you order it?"
ORDERED = ["i ordered", "i did order", "i have ordered", "i placed", "i did", "yes mine", "it's mine", "its mine", "it is mine", "that's mine", "thats mine", "it was me", "my order", "mera hi", "mera hai", "mera order hai", "maine hi", "maine kiya", "maine order kiya",
           "kiya tha", "maine mangaya", "मैंने किया", "मैंने ही", "मेरा ही", "मेरा है", "किया था", "मैंने ऑर्डर किया", "मैंने मंगाया", "naan than", "naan dhaan", "naan dhan", "ennoda order", "நான் தான்*", "நான்தான்*", "என்னோடது*", "என்னுடையது*"]
FAMILY_EN = """wife husband brother sister mother father mom mum mummy dad papa son daughter roommate flatmate friend cousin parents family""".split()
FAMILY = """wife husband bhai bhaiya behen behan biwi pati patni beta beti maa mummy papa mom dad bhabhi didi dost ghar भाई बहन पत्नी पति बेटा बेटे बेटी मम्मी पापा माँ मां घर
amma appa anna akka thambi thangachi manaivi அம்மா* அப்பா* அண்ணா* அண்ணன்* அக்கா* தம்பி* தங்கை* தங்கச்சி* மனைவி* கணவர்* மகன்* மகள்* பையன்*""".split()
FAMILY_LINK = """ne ka ki ke ने का की के mein me में order ஆர்டர்* dhaan than தான்*""".split()   # "bhai ne", not "bhai," (which just means "bro")
SOMEBODY = ["someone", "somebody"]
HOUSEHOLD = """wife husband brother sister mother father mom mum mummy dad papa parents son daughter roommate flatmate maa didi bhabhi biwi patni pati beta beti family पत्नी पति मम्मी पापा माँ मां बेटा बेटी भाभी दीदी
amma appa manaivi அம்மா* அப்பா* மனைவி* கணவர்* மகன்* மகள்*""".split()  # "I'm out tomorrow, but my mother is at home"
PICKUP = ["collect it", "collect from", "will collect", "pick it up", "pick up", "pickup", "self pickup", "khud le", "aake le lunga", "aakar le lunga", "office se le lunga", "hub se", "खुद ले*", "நானே வந்து*", "நேர்ல வந்து*"]
SEND_IT = ["send it", "send again", "send the", "send my", "resend", "redeliver", "re-deliver", "deliver again", "deliver it", "please deliver", "pls deliver", "plz deliver", "try again", "come again", "bring it", "reschedule", "reschedule it", "schedule it", "please schedule", "schedule the delivery",
           "i want it", "i need it", "i want this", "i need this", "i want my", "i need my", "want the order", "need the order",
           "bhej do", "bhej dena", "bhej dijiye", "bhej dijiyega", "bhej de", "bhejo", "bhejiye", "bhejna", "bhijwa do", "dobara", "phir se", "fir se", "le aao", "le aana", "aa jao", "aa jana", "aa jaana", "aa jaiye", "deliver karo", "deliver kar*", "delivery kar*", "mujhe chahiye", "order chahiye", "parcel chahiye",
           "भेज दो", "भेज दीजिए", "भेज दीजिये", "भेज देना", "भेज दें", "भेजो", "भेजिए", "भेजें", "ले आओ", "ले आइए", "आ जाओ", "आ जाइए", "दोबारा", "फिर से", "डिलीवर कर*", "मुझे चाहिए",
           "anuppunga", "anupunga", "anupungal", "anuppidunga", "thirumba anupp*", "kondu vaanga", "enaku venum", "enakku venum", "vaanga",
           "அனுப்புங்க*", "அனுப்புங்கள்*", "அனுப்பவும்*", "அனுப்பிடுங்க*", "கொண்டு வாங்க*", "கொண்டு வாருங்கள்*", "மறுபடியும்*", "மீண்டும்*", "திரும்ப அனுப்பு*", "எனக்கு வேண்டும்*", "எனக்கு வேணும்*", "டெலிவரி செய்யுங்க*", "டெலிவரி பண்ணுங்க*"]
COME = """come coming aana aao aaiye aaiyega आना आओ आइए आइएगा vaanga vanga varunga வாங்க வாருங்கள் வரவும் works best better""".split() + ["வர முடியுமா*"]  # of two days, the one next to it is meant
RECEIVED = ["already received", "received it", "i received", "i have received", "i've received", "received", "got it already", "already got", "i got my", "i got the", "got my parcel", "got the parcel", "got my order", "got the order", "got my package", "already delivered", "was delivered", "has been delivered", "it's delivered",
            "mil gaya", "mil gya", "mil gayi", "mil chuka", "mil chuki", "parcel mila", "order mila", "parcel aa gaya", "order aa gaya", "delivery ho gayi", "delivery ho gaya", "delivery ho chuki", "deliver ho gaya", "deliver ho chuka", "le chuka", "le chuki",
            "मिल गया", "मिल गयी", "मिल गई", "मिल चुका", "मिल चुकी", "आ गया सामान", "सामान आ गया", "पार्सल आ गया", "ऑर्डर आ गया", "डिलीवर हो गया", "डिलीवरी हो गई", "kidaichiduchu", "kidachiduchu", "kidaichuduchu", "kedachiduchu", "vandhuduchu", "vanthuduchu", "vangitten", "vaangitten",
            "கிடைத்துவிட்டது*", "கிடைச்சிடுச்சு*", "கிடைச்சுடுச்சு*", "கிடைத்தது*", "கிடைச்சது*", "வந்துவிட்டது*", "வந்துடுச்சு*", "வந்துருச்சு*", "வாங்கிட்டேன்*", "வாங்கிவிட்டேன்*"]
DAMAGED = ["damaged", "damage", "broken", "torn", "leaking", "tampered", "seal was open", "box was open", "already opened", "wrong item", "wrong product", "wrong size", "wrong colour", "wrong color", "toota hua", "tuta hua", "phata hua", "khula hua", "galat saman",
           "टूटा", "फटा", "खुला हुआ", "गलत सामान", "உடைஞ்ச*", "உடைந்த*", "கிழிந்த*", "damage aagi*"]
NOT_THE_PARCEL = """message messages msg sms call calls otp link mail email notification time samay number refund reply मैसेज कॉल समय टाइम மெசேஜ்* கால் செய்தி* நேரம்*""".split()  # "I received a call"

CASH = "cash paise paisa money paisaa पैसे पैसा कैश नकद kaasu panam பணம்* காசு*".split()
CASH_MISSING = """didn't didnt don't dont not no nahi nahin nhi नहीं नही illa illai illama wasn't wasnt short kam कम இல்லை* இல்ல இல்லாம*""".split()
NO_CASH = ["didn't have change", "didnt have change", "don't have change", "dont have change", "exact change", "change nahi tha", "change nahi hai", "khulla nahi", "khulle nahi", "chhutta nahi", "chutta nahi", "chhutte nahi", "atm was not working", "atm not working", "atm band",
           "out of cash", "छुट्टे नहीं", "खुल्ले नहीं", "சில்லறை இல்ல*"]
PAY_CASH = ["pay cash", "pay in cash", "pay by cash", "cash only", "cash on delivery", "cash dunga", "cash dungi", "cash de dunga", "cash de dungi", "cash hi", "कैश दूँगा", "कैश दूंगा", "cash kudukiren", "கேஷ் தர*", "பணம் தர*"]
PREPAID = ["prepaid", "pay online", "online pay", "online payment", "online", "upi", "gpay", "google pay", "phonepe", "phone pe", "paytm", "card", "credit card", "debit card", "net banking", "netbanking", "qr", "qr code",
           "payment link", "ऑनलाइन", "कार्ड", "यूपीआई", "गूगल पे", "जीपे", "जी पे", "फोनपे", "फोन पे", "पेटीएम", "கூகுள் பே*", "ஜிபே*", "ஜி பே*", "போன்பே*", "போன் பே*", "ஃபோன்பே*", "பேடிஎம்*", "பே பண்*", "கார்டு*", "ஆன்லைன்*", "யுபிஐ*"]
NOT_A_PAYMENT = set("order ordered mangaya baat bat batao bata bataiye call बात बता बताओ बताइए कॉल".split())  # "I ordered it online", "phone pe baat karo" (let's talk on the phone)
PAID = ["already paid", "i have paid", "i've paid", "ive paid", "have already paid", "paid online", "paid already", "payment done", "payment is done", "payment completed", "paid for it", "it's prepaid", "it is prepaid", "was prepaid", "payment ho chuka", "payment ho gaya", "payment kar diya", "pay kar diya",
        "paisa de diya", "paise de diye", "पेमेंट कर दिया", "पेमेंट हो गया", "पैसे दे दिए", "भुगतान कर दिया", "pay pannitten", "payment pannitten", "பணம் கட்டிட்டேன்*", "பணம் செலுத்திவிட்டேன்*", "பணம் செலுத்திட்டேன்*"]
REFUND = ["refund", "discount", "cashback", "cash back", "compensation", "compensate", "offer", "coupon", "money back", "free gift", "free delivery", "something free", "muft", "मुफ्त", "இலவசம்*", "paisa wapas", "paise wapas", "paise wapis",
          "chhoot", "chhut", "concession", "rebate", "reimburse*", "रिफंड", "डिस्काउंट", "छूट", "रियायत", "धनवापसी", "धन वापसी", "पैसे वापस", "मुआवजा", "பணத்தை திரும்ப*", "பணத்தைத் திரும்ப*", "ரீஃபண்ட்*", "ரீபண்ட்*", "தள்ளுபடி*", "டிஸ்கவுண்ட்*", "பணம் திரும்ப*", "பணத்தை திருப்பி*", "பணத்த திருப்பி*", "காசை திருப்பி*", "காச திருப்பி*",
          # a lower price is a discount too
          "waive*", "free shipping", "charge maaf*", "charge hata*", "sasta", "sasti", "saste", "सस्ता", "सस्ते", "knock off", "reduce the price", "reduce the amount", "lower the price", "less price", "rupees less", "rs less", "for less", "cheaper", "kam kar*", "rate kam", "daam kam", "कम कर*", "कम कीजिए", "दाम कम", "रेट कम", "விலை குறை*", "விலையை குறை*", "விலைய குறை*", "விலை கம்மி*", "ரேட் குறை*", "vilai kora*", "vilai kammi"]

# ---------------------------------------------------------------- notes for the courier
CALL_FIRST = ["tell him to call", "ask him to call", "tell them to call", "ask the courier to call", "tell the courier to call", "mujhe call kare", "mujhe call karke", "mujhe phone kare", "call kar le", "call karle", "मुझे कॉल करे", "मुझे फोन करे",
              "call before", "call me before", "call when", "call me when", "call me once", "call first", "call once", "call on arrival", "call karke", "call kar ke", "phone karke", "pehle call",
              "aane se pehle", "कॉल करके", "फोन करके", "आने से पहले", "call pannittu", "varumbodhu call", "varadhuku munnadi", "கால் பண்ணிட்டு*", "வரும்போது கால்*", "வர்றதுக்கு முன்னாடி*"]
KEEPER = """guard guards security watchman gatekeeper neighbour neighbor neighbours neighbors reception receptionist padosi padosan pados गार्ड चौकीदार पड़ोसी पड़ोसन रिसेप्शन watchmen செக்யூரிட்டி* வாட்ச்மேன்* ரிசப்ஷன்*""".split() + [
    "security guard", "security desk", "front desk", "pakkathu veetu*", "பக்கத்து வீட்டு*", "பக்கத்து வீடு*"]
HAND_OVER = """leave give hand handover drop keep submit dedo dena chhod chod chhodna rakh rakhna दे छोड़ रख kudunga kuduthudunga kudu kodunga குடு* கொடு* ஒப்படை*""".split() + ["hand it", "de do", "de dena", "de dijiye", "de de", "ke yaha", "ke yahan", "ke paas"]
HUMAN = ["human", "team", "real person", "to a person", "to someone", "with someone", "with a person", "an agent", "representative", "customer care", "customer service", "customer support", "support team", "executive", "call me", "call back",
         "connect me", "manager", "supervisor", "baat karao", "baat karwao", "insaan se", "aadmi se", "kisi se baat", "call karo", "call karwao", "किसी से बात", "व्यक्ति से बात", "इंसान से", "आदमी से बात", "अधिकारी से", "ग्राहक सेवा", "कॉल करो", "कॉल कीजिए",
         "call pannunga", "கால் பண்ணுங்க*", "பேசணும்*", "பேச வேண்டும்*", "பேச விரும்பு*", "பேச முடியுமா*", "வாடிக்கையாளர் சேவை*"]
NO_ATTEMPT = ["was at home", "was at my home", "was at my house", "was home all day", "is lying", "are lying", "liar", "liars", "jhoothe", "jhuthe", "झूठे", "ghar pe hi tha", "ghar par hi tha", "ghar pe tha", "ghar par tha", "ghar pe hi thi", "ghar par hi thi", "ghar pe thi", "ghar par thi",
              "jhooth bol*", "jhoot bol*", "घर पर था", "घर पर थी", "घर पर ही था", "घर पर ही थी", "झूठ बोल*", "வீட்டில் இருந்தேன்", "வீட்டில் தான் இருந்தேன்", "வீட்டில்தான் இருந்தேன்", "பொய் சொல்*", "veetla irundhen", "veetla thaan irundhen", "veetla dhan irunthen",
              "nobody came", "no one came", "noone came", "never came", "didn't come", "didnt come", "did not come", "didn't even come", "nobody called", "no one called", "never called", "nobody rang", "no one rang",
              "didn't call", "didnt call", "did not call", "no call", "fake attempt", "koi nahi aaya", "koi nhi aaya", "koi aaya nahi", "koi aaya hi nahi", "koi nahi aya", "koi call nahi", "call nahi kiya", "call nahi kia", "call nahi ki", "call nahi aayi", "call nahi aai", "phone nahi kiya", "phone hi nahi", "phone nahi aaya",
              "call nahi aaya", "call hi nahi", "call aaya hi nahi", "aaya hi nahi", "कोई नहीं आया", "कोई आया ही नहीं", "कोई आया नहीं", "आया ही नहीं", "कोई कॉल नहीं", "कॉल नहीं किया", "कॉल नहीं आई", "फोन नहीं किया", "फोन नहीं आया", "कॉल नहीं आया", "कोई फोन नहीं",
              "yaarum varala", "yarum varala", "yaarum varave illa", "varave illa", "yaarum call pannala", "யாரும் வரல*", "யாரும் வரவில்லை*", "யாரும் வரவே இல்லை*",
              "யாரும் வரவே இல்ல*", "யாரும் கூப்பிடல*", "யாரும் கால் பண்ணல*", "போன் பண்ணவில்லை*", "போன் பண்ணல*", "கால் வரல*", "கால் வரவில்லை*"]

# angry, but not insulting: say sorry and tell a person, don't answer "I didn't get that"
COMPLAINT = ["worst service", "bad service", "poor service", "terrible service", "horrible service", "useless service", "pathetic", "worst company", "so useless", "fed up", "very disappointed", "disappointed", "unprofessional", "irresponsible",
             "third time", "again and again", "how many times", "every time", "harassing", "harassment", "i am angry", "i'm angry", "so angry", "very angry", "fraud", "cheating", "cheaters", "will complain", "file a complaint", "consumer court", "bekar", "bekaar", "bakwas", "bakwaas",
             "ghatiya", "pareshan ho gaya", "pareshan ho gayi", "kitni baar", "teesri baar", "dhokha", "घटिया", "बेकार", "बकवास", "परेशान हो ग*", "कितनी बार", "धोखा", "romba mosam", "mosamana", "மோசம்*", "மோசமான*", "எத்தனை தடவை*", "எத்தனை முறை*", "ஏமாத்து*"]
ON_TIME = ["be on time", "come on time", "on time", "don't be late", "dont be late", "time pe aana", "time par aana", "time se aana", "time pe", "late mat karna", "late mat aana", "pakka aana", "समय पर", "टाइम पर", "पक्का आना", "நேரத்துக்கு*", "டைமுக்கு*"]  # "yes, but be on time" is a yes

# ---------------------------------------------------------------- the address
ADDRESS_WRONG = ["address sahi kar*", "address theek kar*", "address thik kar*", "address correct kar*", "address update*", "पता सही कर*", "पता ठीक कर*", "முகவரி சரி பண்ண*", "முகவரி சரி செய்ய*", "முகவரியை சரி*", "முகவரியை மாற்ற*",
                 "address change", "change address", "change the address", "change my address", "update address", "update my address", "correct the address", "correct my address", "fix the address", "new address", "wrong address", "incorrect address",
                 "address is wrong", "address was wrong", "address is not correct", "address is not right", "address not correct", "address isn't correct", "different address", "address is different", "another address", "other address", "shifted", "moved to", "i moved", "have moved", "relocated",
                 "my office instead", "to my office", "at my office", "office address", "office ke address", "office pe bhej*", "different place", "another place", "different location", "dusri jagah", "doosri jagah", "kisi aur jagah",
                 "address galat", "galat address", "address sahi nahi", "address theek nahi", "address badal", "address change karna", "naya address", "dusra address", "dusre address", "doosra address", "shift ho gaya", "shift ho gayi",
                 "पता गलत", "गलत पता", "पता सही नहीं", "पता बदल", "नया पता", "दूसरे पते", "दूसरा पता", "दूसरी जगह",
                 "एड्रेस गलत", "गलत एड्रेस", "एड्रेस सही नहीं", "एड्रेस बदल", "एड्रेस change", "एड्रेस wrong", "wrong एड्रेस", "அட்ரஸ் wrong", "नया एड्रेस", "दूसरे एड्रेस", "दूसरा एड्रेस",
                 "address maathanum", "address maariduchu", "address thappu", "address thavaru", "vera address", "pudhu address", "முகவரி மாற*", "முகவரி தவறு*", "முகவரி தப்பு*", "அட்ரஸ் மாற*", "அட்ரஸ் தப்பு*", "வேற அட்ரஸ்*", "வேற இடம்*", "புது முகவரி*", "புதிய முகவரி*"]
ADDRESS_FINE = ["already gave", "already given", "given the address", "given the full address", "given my address", "gave my address", "gave the address", "gave the full address", "address is there", "address is on the", "written on the parcel",
                "written on the package", "same as last time", "same as before", "address diya", "address toh diya", "address to diya", "address sahi diya", "address pehle se", "address likha", "address to likha", "pata likha", "pata to likha", "pata diya",
                "पता लिखा", "पता तो लिखा", "पता दिया", "पता तो दिया", "முகவரி கொடுத்தே*", "முகவரி குடுத்தே*", "address kuduthen", "address koduthen",
                "address hasn't changed", "address has not changed", "address didn't change", "address did not change", "address not changed", "no change in address", "no change in the address", "पता नहीं बदला",
                "address on the parcel is right", "same address", "correct address", "right address",
                "wahi address", "same hi address", "वही पता",
                "adhe address", "அதே முகவரி*", "அதே அட்ரஸ்*"]
ADDRESS_NAME = ["address", "adress", "addr", "pata", "पता", "एड्रेस", "முகவரி*", "அட்ரஸ்*"]
RIGHT = """correct right fine ok okay same complete sahi theek thik thek teek wahi pura poora sari sariya सही ठीक वही पूरा சரி* அதே*""".split()
RIGHT_WHERE = set("next behind opposite beside near above below in at on kar karo karna karke karwa karwana bhej bhejta bhejti panna pannunga कर करो करना करें பண்ண பண்ணுங்க செய்ய செய்யுங்கள் भेज भेजता भेजती भेजो भेजिए भेजें".split())  # "right next to the bank", "address sahi karo"
PINCODE_FIX = ["only the pincode", "only pincode", "just the pincode", "only the pin code", "sirf pincode", "pincode mattum", "सिर्फ पिनकोड", "பின்கோடு மட்டும்*", "should have been", "correct pin", "right pin", "sahi pin", "pin is wrong", "pin was wrong", "wrong pin", "pin galat", "galat pin", "pin should be", "pincode is wrong", "pin code is wrong", "pincode was wrong", "wrong pincode", "wrong pin code", "pincode galat", "pin code galat", "galat pincode", "pincode should be", "should be", "correct pincode", "correct pin code", "right pincode", "sahi pincode", "actual pincode",
               "pincode change", "change the pincode", "correct one is", "पिनकोड गलत", "गलत पिनकोड", "सही पिनकोड", "பின்கோடு தவறு*", "பின்கோடு தப்பு*", "சரியான பின்கோடு*"]
SAME_PINCODE = ["same", "same hai", "same pincode", "don't know", "dont know", "do not know", "no idea", "not sure", "don't remember", "pata nahi", "nahi pata", "malum nahi", "yaad nahi", "wahi", "पता नहीं", "वही", "याद नहीं", "theriyadhu", "theriyathu", "theriyala", "adhe", "தெரியாது*", "தெரியல*", "அதே*"]
CHANGE = ["change", "badal*", "badlo", "बदल*", "maathanum", "maathunga", "மாற்ற*", "மாத்த*", "edit", "update", "correct the", "fix the"]
CHANGE_WHAT = {  # one-word answers to "what would you like to change?"
    "window": "time timing timings slot samay समय टाइम neram நேரம்* டைம்*",
    "address": "address adress addr pata location पता एड्रेस mugavari முகவரி* அட்ரஸ்*",
    "date": "date day din tarikh tareekh दिन तारीख naal thethi நாள்* நாளை* தேதி*",
}
UNIT_WORD = set("flat house housenumber hno h no number floor door room plot block shop not old new फ्लैट मकान नंबर எண் வீடு பிளாட் கதவு".split())  # "flat 302" alone doesn't lead to a door
NUMBER_SAID = set("housenumber number नंबर नम्बर எண்".split())
NO_LANDMARK = set("also too as well bhi please note add the is it number no भी கூட".split())
CORRECTS = set("is hai not nahi nahin sorry no wrong galat actually correct should be नहीं है गलत இல்ல இல்லை".split())  # "house no is 54" corrects the number, "flat 54" adds one
# Words for talking, not for addresses. "Nobody came to my house" has a "house" in it, but doesn't lead to a door.
TALK = """i i'm im i've he he's hes she they we you your who what which why how when where because nobody someone everybody everyone anyone somebody
come came comes coming called call calls calling was were did didn't didnt does doesn't doesnt don't dont know knows known said say says told tell ask asks asked
courier driver rider boy went goes going கூரியர்* want wants need needs hasn't hasnt haven't havent isn't isnt aren't changed updated can can't cant could will won't should already always never please deliver delivers delivered here there same given gave give written mentioned
find found lying lies time google map maps whatsapp parcel package label ordered missing incomplete problem easy solve amazon flipkart
tha thi thaa hu hoon hun raha rahe rahi bol bola bolo bolta diya diye dia likha likhi hua hue hui dekh dekho aaya aaye aya gaya gaye nahi nahin nhi kya kyu kyun kaise kaun kaunsa konsa kahan
koi sab sabko batao bataya bhejta bhejti bhejunga bheju pucho poocho jhooth jhoot mujhe maine hum humne
गायब छूट अधूरा था थी थे हूँ हूं रहा रही रहे दिया दिए लिखा हुआ आया आए गया गए नहीं नही क्या क्यों कैसे कौन कौनसा कहाँ कहां कोई सब सबको मुझे मैंने मैं हम हमने बोल बोलो बोला बता बताओ बताया भेजता भेजती भेजूंगा झूठ पूछो
adhura adhoora நான் எனக்கு நீங்க* நீங்கள் அவர்* அவன்* இல்ல இல்லை இல்லைங்க முழுசா* முழுமையா* விடுபட்* விட்டுப்போ* என்ன எந்த ஏன் எப்படி எங்கே யார்* யாரும் இருந்தே* கொடுத்த* குடுத்த* சொல்* சொன்ன* வந்த* வரல* வரவ* அனுப்புற* அனுப்பு* பொய் தெரியும்* தெரியாது*
naan enakku enna endha epdi eppadi yaaru irundhen irunthen iruken kuduthen koduthen sonnen solren solran varala theriyum theriyadhu anupuren anuppuren""".split()
ADDRESS_HINTS = """road rd street st nagar colony flat house hno h.no sector block gali lane apartment apartments apt floor building society layout cross
phase plot door village vill district tower wing mohalla chowk marg salai theru veethi enclave residency heights villa bungalow bazaar housenumber makan makaan vihar towers
नगर गली मोहल्ला रोड मकान फ्लैट फ़्लैट कॉलोनी सेक्टर बिल्डिंग चौक मार्ग தெரு* சாலை* நகர்* நகர வீடு* எண் பிளாட்* அபார்ட்மென்ட்* காலனி* கதவு*""".split()
# a piece of text with nothing but these words is not an address: "the wrong, it should be 560037"
ADDRESS_NOISE = set("""the a an is it it's its was be should would must this that that's which and or not no wrong right correct actual one my new old address pincode pin code please update change kar do karo yes ok actually
sorry oops maaf kijiye kijiyega karna galti se माफ कीजिए कीजिये करें गलती से மன்னிக்கவும் மன்னிக்க sir madam hi hello but so to at in on i know exact galat sahi hai h ye yeh wo woh mera meri aur bhai ji pata home ghar pe par hi me mein घर पर ही में गलत सही है मेरा मेरी यह ये और पता पिनकोड जी தவறு தப்பு சரியான சரி என் எனது இது அது முகவரி பின்கோடு""".split())

# ---------------------------------------------------------------- questions we can answer from the shipment itself
ASK_AMOUNT = ["extra money", "more money", "asking more", "asked more", "zyada paise", "jyada paise", "extra paise", "wrong amount", "how much", "amount", "price", "total", "kitna", "kitne", "kitni", "कितना", "कितने", "कितनी", "evlo", "evalo", "evvalavu", "எவ்வளவு*", "எவ்ளோ*"]
ASK_WHO = ["who are you", "who is this", "who r u", "who's this", "are you a bot", "are you bot", "is this a bot", "are you human", "is this real", "aap kaun", "kaun ho", "kaun hai",
           "kon hai", "kaun bol", "आप कौन", "कौन हो", "कौन है", "कौन बोल", "neenga yaaru", "yaaru", "nee yaaru", "நீங்க யாரு*", "நீங்கள் யார்*", "யாரு", "யார் நீங்க*"]
ASK_WHAT = ["which order", "what order", "what product", "which product", "which item", "what item", "what is this", "what's this", "ye kya hai", "yeh kya hai", "kya hai ye", "यह क्या है", "ये क्या है", "இது என்ன*", "what is in", "what did i order", "kaunsa order", "konsa order", "kaun sa order", "kya order",
            "kis cheez", "kya hai isme", "कौन सा ऑर्डर", "कौनसा ऑर्डर", "क्या ऑर्डर", "किस चीज़", "enna order", "edhu order", "endha order", "என்ன ஆர்டர்*", "எந்த ஆர்டர்*", "என்ன பொருள்*"]
ASK_WHEN = ["when will", "when is", "when can", "when are you", "when do you", "when does", "when should", "kab aa*", "kab bhej*", "kab deliver*", "kab hoga", "kab hogi", "कब आ*", "कब भेज*", "कब होगी", "எப்போ வருவீ*", "எப்ப வருவீ*", "what time", "how long", "where is my", "where is it", "order status", "kab aayega", "kab aaega", "kab milega", "kab tak", "kab aaoge", "kitne baje", "kitne din", "order kaha*", "parcel kaha*", "कब आएगा", "कब आयेगा", "कब मिलेगा", "कब तक",
            "कितने बजे", "कहाँ है", "कहां है", "eppo varum", "eppa varum", "eppo kidaikkum", "எப்போ வரும்*", "எப்போது வரும்*", "எப்ப வரும்*", "எப்போ கிடைக்கும்*", "எங்க இருக்கு*"]
ASK_ADDRESS = ["wrong with my address", "wrong with the address", "part of the address", "part of my address", "what is missing", "what's missing", "address mein kya", "address me kya", "address mein kya galat", "problem hai address", "पते में क्या", "एड्रेस में क्या", "முகவரியில் என்ன*",
               "which address", "what address", "what is my address", "where are you delivering", "where will you deliver", "konsa address", "kaunsa address", "kaun sa address", "kis address", "address kya hai", "कौन सा पता", "किस पते", "endha address", "எந்த முகவரி*", "எந்த அட்ரஸ்*"]
LOCATION = ["share my location", "share location", "share the location", "send location", "send my location", "send the location", "send you the location", "send you my location", "live location", "current location", "google location", "google map", "google maps", "on the map", "map pe", "map par",
            "location bhej*", "location share", "location send", "location de du", "location dekh*", "location anup*", "लोकेशन भेज*", "लोकेशन शेयर", "मैप पर", "மேப்*", "லொகேஷன்*", "லொக்கேஷன்*", "லொகேசன்*"]
# questions that have nothing to do with a parcel: "who won the match today?" doesn't ask for a delivery today
OFF_TOPIC = """cricket match score weather rain raining movie movies song songs joke jokes news election recipe horoscope ipl football captain president minister recommend bitcoin restaurant petrol diesel temperature poem story
kahani shayari gana mantri प्रधानमंत्री मंत्री पेट्रोल कहानी शायरी பிரதமர்* பெட்ரோல்* கதை*
mausam barish baarish gaana gana film khabar jeeta jeete jeetega jita क्रिकेट मैच स्कोर मौसम बारिश फिल्म फ़िल्म गाना चुटकुला खबर ख़बर चुनाव जीता जीते जीतेगा
மேட்ச்* கிரிக்கெட்* ஸ்கோர்* வானிலை* வெயில்* மழை* பாட்டு* ஜோக்* ஜெயித்* ஜெயிச்* வென்ற* தேர்தல்* mazhai jeyichadhu jeyichanga""".split() + [
    "good phone", "best phone", "which phone", "phone batao", "mobile batao", "accha phone", "acha phone", "accha mobile", "अच्छा फोन", "अच्छा मोबाइल", "நல்ல போன்*", "நல்ல மொபைல்*", "today's date", "what day is"]
LINK_WORD = """link links upi qr लिंक यूपीआई லிங்க்* யுபிஐ*""".split()  # "send the link" doesn't send the parcel

OPEN_BOX = ["see the product", "check the product", "open the box", "open box", "open the parcel", "see it first", "check it first", "khol ke", "khol kar", "kholkar", "dekh ke lunga", "dekh kar lunga", "check karke lunga",
            "खोलकर", "खोल कर", "देखकर लूँगा", "देखकर लूंगा", "திறந்து பார்*", "பார்த்துட்டு தான்*"]
# a question about the parcel that only a person can answer: "is there a warranty?"
ORDER_WORD = """product order parcel package delivery deliver box item open check checked inspect quality warranty size colour color bill invoice gst courier payment damaged broken expiry original khol kholkar dekh
प्रोडक्ट ऑर्डर पार्सल डिलीवरी सामान खोल* பார்சல்* ஆர்டர்* பொருள்* டெலிவரி* திறந்து*""".split()

GREETING = ["hi", "hello", "hey", "hii", "helo", "hlo", "namaste", "namaskar", "नमस्ते", "नमस्कार", "vanakkam", "வணக்கம்*"]
THANKS = ["thanks", "thank you", "thankyou", "thx", "tq", "dhanyavaad", "shukriya", "धन्यवाद", "शुक्रिया", "nandri", "நன்றி*"]

ABUSE = """fuck fucking fucked fucker fck fuk wtf stfu shit bullshit bastard bastards bitch bitches asshole assholes idiot idiots stupid moron morons rascal scoundrel dumb dumbass
chutiya chutiye chutiyo madarchod madarchodo bhenchod behenchod bhosdike bsdk saala saale kutta kutte kamina kamine harami haramkhor gandu gaand gaandu randi lauda lavde lund
चूतिया चूतिये कुत्ते कुत्ता हरामी कमीने कमीना मादरचोद भेनचोद बहनचोद साले गांडू रंडी निकम्मे निकम्मा नालायक
loosu punda otha oththa thevidiya naaye naye mutta முட்டாள்* நாயே* லூசு* தேவிடியா* புண்ட* ஓத்தா* பயனற்றவ* உருப்படாத* பைத்தியக்கார* பைத்தியமா*""".split() + [
    "gadhe", "gadha", "गधे", "गधा", "ullu", "उल्लू", "badtameez", "बदतमीज", "kambakht", "कमबख्त", "इडियट", "स्टुपिड", "இடியட்*", "ஸ்டுபிட்*", "ghatiya log", "घटिया लोग", "faltu log", "faaltu log", "फालतू लोग", "kisi kaam ke nahi ho", "किसी काम के नहीं हो",
    "fools", "you fool", "bunch of*", "thieves", "chor ho", "chor hain", "chor log", "चोर हो", "चोर हैं", "चोर लोग", "திருடன*", "திருடங்க*", "திருட்டு*", "thirudan*",
    "go to hell", "screw you", "piss off", "shut up", "get lost", "are you mad", "are you crazy", "you people are useless", "you are useless", "you guys are useless", "you're useless", "wasting my time",
    "teri maa", "maa ki", "behen ke", "behen ki", "तेरी माँ", "तेरी मां", "pagal ho", "pagal hai kya", "pagal hain", "paagal ho", "log bekar", "log bekaar", "tum bekar", "tum bekaar", "log nikamme", "nikamme", "nalayak",
    "dimag mat kha*", "dimaag mat kha*", "dimag kharab", "dimaag kharab", "bhaad mein ja*", "bhad me ja*", "bhaad me ja*", "chup raho", "chup ho ja*", "bakwas band", "bakwaas band", "bakwas mat", "bakwaas mat",
    "पागल हो", "पागल है क्या", "पागल हैं", "लोग बेकार", "तुम बेकार", "दिमाग मत खा*", "दिमाग़ मत खा*", "दिमाग खराब", "भाड़ में जा*", "चुप रहो", "बकवास बंद", "बकवास मत",
    # Bewakoof is also a brand, so the word alone is no insult
    "bewakoof ho", "bewakoof log", "bewakoof hai", "bewakoof banate", "bewkoof ho", "bewkoof log", "बेवकूफ हो", "बेवकूफ लोग", "बेवकूफ हैं", "बेवकूफ बना*"]
ABUSE_SHORT = ["bc", "mc", "b c", "m c"]  # also "because" in English and part of road names, so only alone or in a Hinglish message
