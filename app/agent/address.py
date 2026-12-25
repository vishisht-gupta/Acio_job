"""Addresses in a message.

People talk about addresses more often than they send one: "nobody came to my house", "the address is on the
parcel". So a text only counts as an address if it leads to a door (leads_somewhere). clean_address() keeps
the address and nothing else, merged() puts pieces and corrections together.
"""
from __future__ import annotations

import re
from datetime import date

from app.agent import lexicon as lx
from app.agent.when import CLOCK_WORD, find_days, find_times
from app.agent.words import NUMBER, Words, covered, normalize, normalize_digits

PINCODE_RE = re.compile(r"(?<![\d])([1-8]\d{2}\s?\d{3})(?!\d)")
NOT_THIS_PIN = re.compile(r"\b(?:not|instead of)\s*$")
PIN_WORD = re.compile(r"\b(?:pin\s?code|pin|zip)\b\s*(?:is|hai|no|number|[:=-])*\s*|(?:पिन\s?कोड|பின்\s?கோடு|(?:पिन|பின்)(?=\s*[:=-]?\s*\d))\s*[:=-]?\s*", re.I)
WRONG_LENGTH = re.compile(rf"(?:{PIN_WORD.pattern})" r"(?P<said>\d{3,5}|\d{7,8})(?!\d)|(?<!\d)(?P<last>\d{5}|\d{7})[\s.!।]*$", re.I)  # "pincode 41102", or 5 digits at the end
PHONE_RE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?([6-9]\d{4})[\s-]?(\d{5})(?!\d)")
PHONE_IN_ADDRESS = re.compile(
    r"(?:\b(?:phone|mobile|mob|contact|ph|cell|whatsapp)\b\.?\s*(?:no|number)?\.?\s*[:=-]?\s*)?" + PHONE_RE.pattern, re.I)

# words around an address that don't belong to it
INTRO = re.compile(r"\s*([^\d,:;\n]{3,40}):\s*(.{8,})", re.S)  # "bring it to my shop: ..."
ADDRESS_WORD = re.compile(r"(?:\b(?:address|adress|addr|location|pata|place)\b|पता|एड्रेस|முகவரி|அட்ரஸ்)\s*"
                          r"(?:(?:likho|likhiye|likh lo|likh lijiye|note karo|note kar lo|note kijiye|is|was|hai|h(?!\W*no\b)|yeh|ye|this|wrong|incorrect|incomplete|galat"
                          r"|लिखो|लिखिए|लिख लीजिए|नोट करो|नोट करें|नोट कीजिए|गलत|है|यह|இது|தவறு|தப்பு|thappu)(?!\w)|[:=>.,।\s-])*\s*", re.I)
SEND_TO = re.compile(r"^(?:please\s+|pls\s+|plz\s+)?"
                     r"(?:(?:deliver|send|bring|ship)\s+(?:it\s+|the\s+order\s+|my\s+order\s+)?(?:to|at)"
                     r"|(?:i|we)\s+(?:now\s+)?(?:live|stay|am|are)\s+(?:now\s+)?(?:at|in)|(?:(?:i|we)\s+)?(?:have\s+)?(?:moved|shifted|relocated)\s+to"
                     r"|(?:it's|it is|its)(?:\s+at)?)\s+", re.I)
LEAD_IN = re.compile(r"^(?:(?:sorry|no|nahi|actually|yes|haan|ok|okay|it'?s|it is|that'?s|that is|i mean)\s+)+", re.I)
LIVE_THERE = re.compile(r"^(?:ab|abhi|now|(?:मैं\s+)?अब)\s+|^(?:sahi|correct|right)\s+(?:wala|wali|one)\s+(?:is\s+|hai\s+)?"
                        r"|\s+(?:(?:mein|me|main|mai|pe|par)\s+)?(?:reht|raht|rehat|rahat)[aei]\s*(?:hu|hoon|hun|hai|hain|h)?$"
                        r"|\s+(?:(?:में|पर)\s+)?रहत[ाीे]\s*(?:हूँ|हूं|है|हैं)?$", re.I)
REST_IS_RIGHT = re.compile(  # "the flat number is 7B, the rest is right": the address on file stays, apart from this
    r"[\s,.;।]*(?:\b(?:(?:and|but)\s+)?(?:the\s+rest|rest\s+(?:is|all|of|sab|everything|ok|fine|same)|remaining|everything\s+else|all\s+else|baa?ki"
    r"|matha(?:the|dhe)llam)\b|बाकी|மற்றதெல்லாம்|மற்ற\s*எல்லாம்|மற்றவை|மற்றபடி|மத்ததெல்லாம்|மத்தது)[^,.;\n।]*", re.I)
TAIL = re.compile(r"\s*\b(?:please|pls|plz|kindly|deliver|send it|come|bhej\w*|aa ?ja\w*|aana|aao|le aana|anupp\w*|vaanga|varunga"
                  r"|thanks|thank you|dhanyavaad|nandri)\b.*$|\s*(?:भेज|आ जा|कृपया|அனுப்ப|வாங்க|நன்றி|धन्यवाद).*$", re.I | re.S)

# where one part of an address ends and the next begins. Not after "Flat no. 12" or "St. Mary's Road"
PART_ENDS = re.compile(r"[,;\n।]|(?<!\bno)(?<!\bst)(?<!\brd)(?<!\bdr)(?<!\bmr)(?<!\bnr)(?<!\bapt)(?<!\bopp)(?<!\bsec)(?<!\bblk)(?<!\bbldg)\.\s", re.I)

# landmarks. English says "near" before the place, Hindi and Tamil after it
MARK_BEFORE = re.compile(r"\b(?:near|nearby|opp\.?|opposite|behind|beside|next to|close to|in front of"
                         r"|(?:landmark|building name)(?:\s*(?:is|hai|:|-))?)\s+(?:to\s+|the\s+)?([^,.;\n]{3,60})", re.I)
MARK_AFTER = re.compile(r"([^,.;\n]{3,60}?)\s+(?:ke (?:paas|pass|saamne|samne|peeche|bagal|nazdeek|najdik)(?: mein| me)?"
                        r"|pakkathula|pakkathil|arugil|aruge|edhirla|edhiril|opposite la|kitta)\b", re.I)
MARK_INDIC = re.compile(r"([^,.;।\n]{2,50}?)\s*(?:के (?:पास|सामने|पीछे|बगल|नज़दीक|नजदीक)"
                        r"|அருகில்|அருகே|பக்கத்தில்|பக்கத்துல|எதிரில்|எதிர்ல|பின்னால்)")
NEAR_AGAIN = re.compile(r"^(?:is\s+|:\s*)?(?:near|nearby|opposite|opp\.?|behind|beside|next to)\s+(?:to\s+|the\s+)?", re.I)


def find_landmark(raw: str) -> tuple[str, tuple[int, int]] | None:
    for rx in (MARK_BEFORE, MARK_INDIC, MARK_AFTER):
        for m in rx.finditer(raw):
            if set(m.group(1).lower().split()) <= lx.NO_LANDMARK:
                continue  # "please add the landmark also, near City Mall"
            text = NEAR_AGAIN.sub("", m.group(1).strip())  # "Landmark: near City Mall"
            text = PINCODE_RE.sub("", TAIL.sub("", text)).strip(" -,.")
            if again := MARK_AFTER.fullmatch(text + " ") or MARK_AFTER.fullmatch(text):  # "landmark hai SBI bank ke paas"
                text = again.group(1)
            if len(text) >= 3:
                return text, m.span()
    return None


def wrong_pincode(text: str) -> str | None:
    """ "pincode 41102": keep it, so that the agent can say that it isn't right."""
    m = WRONG_LENGTH.search(PHONE_RE.sub(" ", text))
    return (m["said"] or m["last"]) if m else None


def looks_like_address(raw: str, ws: Words, today: date) -> bool:
    if len(ws.w) < 3:
        return False
    text = PHONE_RE.sub(" ", ws.text)
    if PINCODE_RE.search(text):  # not "only the pincode was wrong, it's 560095"
        return len(ws.w) >= 4 and leads_somewhere(clean_address(raw, today))
    about_time = CLOCK_WORD.search(text) or any(ws.has(name) for name in ("DATE_WORD", "SEND_IT", "UNAVAILABLE", "NOW"))
    listed = raw.count(",") >= 2 and any(ch.isdigit() for ch in text) and not about_time
    return (ws.has("ADDRESS_HINTS") or listed) and leads_somewhere(clean_address(raw, today))


def leads_somewhere(line: str) -> bool:
    """A number, two names, or one name with a street word. "The house is on the main road" has none of them."""
    ws = Words(normalize(line))
    street = covered(ws.find("ADDRESS_HINTS"))
    names = [i for i, w in enumerate(ws.w) if i not in street and w not in lx.ADDRESS_NOISE]
    return any(ch.isdigit() for ch in line) or len(names) >= 2 or (len(names) == 1 and len(ws.w) == 1 + len(street))


def _without_intro(text: str) -> str:
    m = INTRO.match(text)
    return m.group(2) if m and not Words(normalize(m.group(1))).has("ADDRESS_HINTS") else text


def _cut_day(part: str, ws: Words, today: date) -> str:
    """'12 MG Road kal shaam ko' -> '12 MG Road'."""
    if ws.text != part.lower():
        return part  # positions would not match
    spoken = covered((h.start, h.end) for h in find_days(ws, today, None, False) + find_times(ws, None, False, set()))
    end = len(ws.w)
    while end and (end - 1 in spoken or (spoken and ws.w[end - 1] in ("ko", "on", "by", "at", "in", "the", "tak", "me", "को", "तक"))):
        end -= 1
    return part[:ws.at[end]].strip(" ,.-") if 0 < end < len(ws.w) else part


def clean_address(raw: str, today: date) -> str:
    """Keep only the address: no 'my address is', pincode, phone, landmark phrase or 'deliver tomorrow'."""
    text = REST_IS_RIGHT.sub("", PHONE_IN_ADDRESS.sub("", normalize_digits(raw)))
    text = _without_intro(text)
    for m in reversed(list(ADDRESS_WORD.finditer(text))):
        rest = text[m.end():].strip()
        if len(rest) >= 8:
            text = rest
            break
        if len(text[:m.start()].strip()) >= 8:  # "... is my address"
            text = re.sub(r"\s*\b(?:is|this is|ye|yeh|yahi)?\s*(?:my|mera|meri|the|en|ennoda)?\s*$", "", text[:m.start()], flags=re.I)
            break
    text = _without_intro(text)  # "wrong address, new one: ..."
    if mark := find_landmark(text):
        text = text[:mark[1][0]] + "," + text[mark[1][1]:]
    complete = bool(PINCODE_RE.search(text))  # with a pincode in the message, a part with a number surely belongs to the address
    text = WRONG_LENGTH.sub(" , ", text)
    text = PINCODE_RE.sub(" , ", PIN_WORD.sub(" , ", text))
    text = SEND_TO.sub("", text.strip(" ,.-"))
    parts = []
    for part in PART_ENDS.split(text):
        part = SEND_TO.sub("", LIVE_THERE.sub("", LIVE_THERE.sub("", LEAD_IN.sub("", TAIL.sub("", part).strip(" ,.-"))))).strip()
        ws = Words(normalize(part))
        if set(ws.w) <= lx.ADDRESS_NOISE or (ws.has("TALK") and not (re.search(r"\d", part) and (complete or ws.has("ADDRESS_HINTS")))):
            continue
        if set(ws.w) & lx.NUMBER_SAID and not re.search(r"\d", part) and not set(ws.w) & set(NUMBER):
            continue  # "the house number was missing"
        if not ws.has("ADDRESS_HINTS") and not re.search(r"\d", part):
            explained = covered((h.start, h.end) for h in find_days(ws, today, None, False) + find_times(ws, None, True, set()))
            explained |= covered(hit for name in ("ANY_TIME", "NO_ATTEMPT") for hit in ws.find(name))
            if explained and len(ws.w) - len(explained) <= 2:
                continue  # this part is about the day, not the place
            polite = covered(hit for name in ("GREETING", "THANKS", "YES") for hit in ws.find(name))
            if polite and all(i in polite or w in lx.FILLER for i, w in enumerate(ws.w)):
                continue  # but "எஸ்" is not only "yes", it is also the S in the name of a place
        parts.append(re.sub(r"\s+", " ", _cut_day(part, ws, today)))
    return ", ".join(parts)


def merged(address: str, line: str, raw: str, complete: bool) -> str:
    """The customer adds to the address we have ("3rd floor"), corrects a part of it ("210 not 201", "sorry, 54 Hill
    View"), or sends another one."""
    words = lambda text: set(Words(normalize(text)).w)
    if complete or ("," in line and re.search(r"\d", line) and not is_fragment(line)):
        return line
    if words(line) <= words(address) | lx.ADDRESS_NOISE:
        return address  # "flat 12 is right"
    number = r"(?<!\w)[a-z]?\d{1,4}[a-z]?(?:[/-]\d{1,4})?(?!\w)"
    numbers = lambda text: list(dict.fromkeys(x.lower() for x in re.findall(number, text, re.I)))
    said, before = numbers(PHONE_RE.sub(" ", normalize_digits(raw))), numbers(address)
    new, wrong = [x for x in said if x not in before], [x for x in said if x in before]
    unit = lx.UNIT_WORD & words(line) - {"no", "number", "not", "new", "old"}
    if len(new) == 1 and not wrong and unit and before and (unit & words(address) or lx.CORRECTS & words(raw)):
        wrong = before[:1]  # "house no is 54"
    if len(new) == len(wrong) == 1 and "," not in line:
        return re.sub(rf"(?<!\w){re.escape(wrong[0])}(?!\w)", new[0].upper(), address, count=1, flags=re.I)
    names = lambda text: {w for w in words(text) if len(w) > 2 and not re.search(r"\d", w)
                          and w not in lx.ADDRESS_NOISE | lx.UNIT_WORD and not Words(w).has("ADDRESS_HINTS")}
    parts = address.split(", ")
    same = max(parts, key=lambda part: len(names(part) & names(line)))
    if "," not in line and names(same) & names(line):
        return ", ".join(line if part == same else part for part in parts)
    return f"{address}, {line}"


def is_fragment(line: str) -> bool:
    """ "Flat 9A", "flat 302 not 203", "Gandhi Nagar": not enough to find a door."""
    words = re.findall(r"[\w\u0900-\u097f\u0b80-\u0bff]+", line.lower())
    names = [w for w in words if not re.search(r"\d", w) and w not in lx.UNIT_WORD]
    return len(words) < 3 or len(names) < 2
