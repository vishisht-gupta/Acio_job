"""A message as whole words, and the word lists of lexicon.py ready for searching.

Whole words, because "kal" (tomorrow) is also inside "nikal", and "no" inside "now".
Phrases can end with "*": then the last word may have any ending, which Tamil needs.
"""
from __future__ import annotations

import difflib
import functools
import re
import unicodedata
from collections import defaultdict

from app.agent import lexicon as lx

HOUSE_NO = re.compile(r"\b(?:h|house|flat|plot|door|shop|room|block|apt|building|bldg|ward|street|gali|lane|sector|road|quarter|qtr)[.\s]*no\b\.?")
OTHER_NO = re.compile(r"\b(order|phone|mobile|contact|ph|whatsapp|pin|awb|tracking|old|new)[.\s]*no\b\.?")
TOKEN = re.compile(r"[a-z0-9']+|[\u0900-\u0963\u0966-\u097f]+|[\u0b80-\u0bff]+|[,;!?\n।|]|\.(?=\s|$)|[👍✅👌✔❌👎]")
PUNCT = set(",;!?\n।|.")


NUKTA = "\u093c"  # the dot below a Hindi letter: ज़रूरत. Many people leave it out, so we ignore it


def normalize_digits(text: str) -> str:
    """Devanagari and Tamil digits -> 0-9."""
    return "".join(str(unicodedata.digit(ch)) if ch.isdigit() and not ch.isascii() and unicodedata.digit(ch, None) is not None
                   else ch for ch in text)


NUMBER = {unicodedata.normalize("NFC", w): n for n, v in lx.NUMBER_WORDS.items() for w in v.split()}
_n = "(?P<n>" + "|".join(sorted(NUMBER, key=len, reverse=True)) + ")"
HOURS_IN_WORDS = [re.compile(rx) for rx in (
    rf"(?P<before>^|[\s,.;:(]){_n}(?=\s*(?:baje?y?\b|bje\b|bajkar|o'?clock|[ap]m\b|बज|mani|மணி(?!\s*நேர)))",         # gyarah baje, பத்து மணிக்கு
    rf"(?P<before>\b(?:at|by|after|past|before|around|about|till|until|from|between)\s+){_n}(?!\w)"
    r"(?!\s+(?:day|week|month|hour|hr|minute|min|more|of|or|other|another|time|person))",                          # at eleven
    rf"(?P<before>\d\s*(?:to|and|se|से|-)\s*){_n}(?!\w)", rf"(?P<before>^|\s){_n}(?=\s*(?:to|and|se|से|-)\s*\d)")]  # between two and four


def normalize(text: str) -> str:
    t = unicodedata.normalize("NFC", text).replace("\u200c", "").replace("\u200d", "")
    t = normalize_digits(t.replace("’", "'").replace("‘", "'").replace("`", "'")).lower()
    for rx in HOURS_IN_WORDS:
        t = rx.sub(lambda m: (m["before"] or "") + str(NUMBER[m["n"]]), t)
    return re.sub(r"([a-z])\1{2,}", r"\1", t)  # yesss -> yes


@functools.lru_cache(maxsize=4096)
def spell(word: str) -> str:
    """ "aftrnoon" -> "afternoon". Only words about time, and only small slips."""
    if len(word) < 6 or not (word.isascii() and word.isalpha()) or word in KNOWN:
        return word
    return next(iter(difflib.get_close_matches(word, lx.SPELL, n=1, cutoff=0.85)), word)


@functools.lru_cache(maxsize=4096)
def english(word: str) -> str:
    """ "संडे" and "சண்டேக்கு" -> "sunday". See OTHER_LETTERS in lexicon.py."""
    if word.isascii() or word in KNOWN:
        return word
    return next((name for name, forms in OTHER_LETTERS.items() if match_at([word], 0, forms)), word)


class Words:
    """The message as whole words, each with its position in the text and its clause."""

    def __init__(self, text: str):
        text = OTHER_NO.sub(r"\1 number", HOUSE_NO.sub("housenumber", text))  # so "H.No 12" is not a "no"
        self.text, self.w, self.at, self.clause = text, [], [], []
        self.asked: set[int] = set()  # clauses that end with a question mark
        c = 0
        for m in TOKEN.finditer(text):
            tok = m.group(0).strip("'") or "'"
            if tok in PUNCT:
                if tok == "?":
                    self.asked.add(c)
                c += 1
                continue
            if self.w and match_at([tok], 0, LEX["CLAUSE_BREAK"]):
                c += 1
            self.w.append(spell(english(tok.replace(NUKTA, ""))))
            self.at.append(m.start())
            self.clause.append(c)

    def index(self, pos: int) -> int:
        """Word index at a character position of the text."""
        return max(0, sum(1 for a in self.at if a <= pos) - 1)

    def original(self, a: int, b: int) -> str:
        """Words a to b as the customer wrote them."""
        return self.text[self.at[a]:self.at[b] if b < len(self.at) else None].strip(" ,.;:!?।\n")

    def drop(self, gone: set[int]) -> None:
        kept = [i for i in range(len(self.w)) if i not in gone]
        self.w, self.at, self.clause = ([values[i] for i in kept] for values in (self.w, self.at, self.clause))

    def find(self, name: str) -> list[tuple[int, int]]:
        """Non-overlapping [start, end) matches of a word list, longest first."""
        hits = [(i, i + n) for i in range(len(self.w)) if (n := match_at(self.w, i, LEX[name]))]
        return no_overlap(hits)

    def has(self, name: str) -> bool:
        return match_any(self.w, LEX[name])

    def follows(self, i: int, name: str) -> int:
        """Does a phrase of this list start at word i? -> its length, or 0"""
        return match_at(self.w, i, LEX[name]) if i < len(self.w) else 0

    def negated(self, hit: tuple[int, int], reach: int = 2, before=lx.NOT_BEFORE) -> bool:
        """English "not" stands before the phrase, Hindi and Tamil "nahi / வேண்டாம்" after it."""
        a, b = hit
        c = self.clause[a]
        if any(self.w[i] in before for i in range(max(0, a - reach), a) if self.clause[i] == c):
            return True
        return any(self.clause[i] == c and self.follows(i, "NOT_AFTER") for i in range(b, min(len(self.w), b + reach)))

    def said(self, name: str) -> list[tuple[int, int]]:
        """Like find(), without the phrases the customer negated."""
        return [h for h in self.find(name) if not self.negated(h)]


class Phrases:
    """One word list, indexed by first word, so we don't compare every phrase with every word."""

    def __init__(self, phrases):
        self.exact, self.prefix = defaultdict(list), []
        for p in phrases:
            words = [(w.rstrip("*"), w.endswith("*")) for w in normalize(p).replace(NUKTA, "").split()]
            (self.prefix if words[0][1] else self.exact[words[0][0]]).append(words)


PULLI = "\u0bcd"  # the dot that ends a Tamil word on a consonant. Before an ending it disappears: ஆர்டர், ஆர்டரை
VOWEL_SIGN = tuple(map(chr, range(0x0bbe, 0x0bcd)))


def _same_word(word: str, wanted: str, prefix: bool) -> bool:
    if not prefix:
        return word == wanted
    stem = wanted.removesuffix(PULLI)
    return word.startswith(wanted) or (stem != wanted and word.startswith(stem) and word[len(stem):].startswith(VOWEL_SIGN))


def match_at(words: list[str], i: int, phrases: Phrases) -> int:
    """Length of the longest phrase that starts at word i, or 0."""
    best = 0
    for ph in [*phrases.exact.get(words[i], ()), *phrases.prefix]:
        if best < len(ph) <= len(words) - i and all(_same_word(words[i + k], w, prefix) for k, (w, prefix) in enumerate(ph)):
            best = len(ph)
    return best


def match_any(words: list[str], phrases: Phrases) -> bool:
    return any(match_at(words, i, phrases) for i in range(len(words)))


def no_overlap(hits):
    taken, out = set(), []
    for h in sorted(hits, key=lambda h: (-(h[1] - h[0]), h[0])):
        if not taken & set(range(h[0], h[1])):
            taken |= set(range(h[0], h[1]))
            out.append(h)
    return sorted(out)


def covered(hits) -> set[int]:
    """The word positions inside these [start, end) matches."""
    return {i for a, b in hits for i in range(a, b)}


LEX = {k: Phrases(v) for k, v in vars(lx).items() if k.isupper() and isinstance(v, list)}
LEX |= {f"WEEKDAY_{d}": Phrases(v.split()) for d, v in lx.WEEKDAYS.items()}
LEX |= {f"WINDOW_{k}": Phrases(v) for k, v in lx.WINDOWS.items()}
LEX |= {f"CHANGE_{k}": Phrases(v.split()) for k, v in lx.CHANGE_WHAT.items()}
KNOWN = {word for phrases in LEX.values() for first in phrases.exact.values() for phrase in first for word, _ in phrase} | lx.FILLER
MONTH = {d: Phrases(v.split()) for d, v in lx.MONTHS.items()}
HOLIDAY = {d: Phrases(v) for d, v in lx.HOLIDAYS.items()}
OTHER_LETTERS = {name: Phrases(v.split()) for name, v in lx.OTHER_LETTERS.items()}
