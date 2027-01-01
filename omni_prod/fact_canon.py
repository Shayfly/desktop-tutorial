"""Fact canon: the business facts a product may show, taken from the approved request (CEO/Michael 2026-11-10).

The truth gate used to "guess": it searched the request text for a phone number that looked like the one on the
page. The canon makes it a comparison. Each fact carries its key, the normalised value, the raw span it came from
(`source_ref`) and the source kind ("brief" today; "upload" and "manual" when those exist). The canon's hash is
part of the build evidence, so a page is judged against the same facts in every round.

Normalisation (first version; Michael's toE164/normAddr with Hebrew/Arabic edge cases replace these when they land):
  phone   -> E.164 for Israel: 050-123-4567, 050 1234567, +972-50-123-4567, 972501234567 are one value
  address -> "רח'" / "רח׳" / "שד'" expanded, punctuation and spaces collapsed, final letters kept
  email   -> lower-cased
  hours   -> the raw span ("א-ה 07:00-14:00"), digits kept as written
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass, field

# Candidate spans: anything that looks like a phone, in any digit script; parse_phone decides what it is. A phone is written on
# one line: a line break is not a space inside it (warehouse 122: "טלפון 03-5550000" then a line "1 רק ..." read as one 12-digit span
# that parse_phone refused, so a stated phone was asked again).
_PHONE = re.compile(r'(?<![\d\u0660-\u0669\u06F0-\u06F9])(?:\+|00)?[\d\u0660-\u0669\u06F0-\u06F9](?:[\d\u0660-\u0669\u06F0-\u06F9()\-.\u2010-\u2015]|[^\S\r\n\x0b\x0c\x85\u2028\u2029]){5,16}[\d\u0660-\u0669\u06F0-\u06F9](?![\d\u0660-\u0669\u06F0-\u06F9])')
_EMAIL = re.compile(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+', re.I)
# City: one word after a comma, or a known two-word city ("תל אביב"); never the next unrelated word ("חיפה טלפון").
_CITY2 = r"(?:תל|באר|ראש|כפר|בית|קריית|קרית|נווה|רמת|גבעת|מעלה|אור|בני|נס|מגדל|נצרת|יבנה|זכרון)\s[\u0590-\u05FF]{2,}"
_STREET = re.compile(r"(?:רחוב|רח['\u05F3]|ר[\"\u05F4]ח|שדרות|שד['\u05F3]|דרך|סמטת|כיכר)\s+(?:[\u0590-\u05FF\"'\u05F3\u05F4-]+\s+){0,3}?\d{1,4}"
                     r"(?:\s*,\s*(?:" + _CITY2 + r"|[\u0590-\u05FF]{2,})"
                     r"|\s+(?:" + _CITY2 + r"|[\u0590-\u05FF]{2,})(?=\s*[,.;\n]|$))?")
_HOURS = re.compile(r"(?:(?<![א-ת])[א-ת]['\u05F3]?\s*(?:[-–]\s*[א-ת]['\u05F3]?\s*)?)?\d{1,2}:\d{2}\s*[-–]\s*\d{1,2}:\d{2}")
# A name also ends where the next label of a one-line form starts. The doors rehearsal (runs 45702506669 and 45702519795,
# 2026-11-25) wrote "שם העסק: 148 דלתות בהנהלת: נסים אוחנה טלפון: ...": no comma came before "בהנהלת:", so no name was
# read and the agent asked for it twice. The labels are a closed list: an unknown word before a colon never cuts a name.
_NEXT_LABEL = (r'בהנהלת|בניהול|בעלים|הבעלים|איש קשר|נייד|וואטסאפ|ווטסאפ|מייל|אימייל|דוא["״]?ל|אזור(?:י)?\s+(?:שירות|פעילות)|'
               r'אזור|שעות(?:\s+(?:פעילות|פתיחה))?|מה זה|תחום|תיאור|מבצע|המבצע|owner|phone|mobile|e-?mail|address|hours|area')
# 2026-12-30: a name written in double quotes is read whole, its . , - : included ("א.ב. שיווק" was read as "א").
_NAME = re.compile(r"(?:^|\n|\s)(?:שם העסק|שם המקום|business name)\s*:\s*(\"[^\"\n]{2,40}\"|“[^”\n]{2,40}”|[^\n,.–—:]{2,40}?)"
                   r"(?=\s*(?:[–—,.\n]|כתובת|טלפון|$)|\s+(?:" + _NEXT_LABEL + r")\s*:)", re.I)


# A pair of quotation marks that wraps the WHOLE declared name ("שם העסק: \"מלח ורשת\"") is how the customer marked the name, not part of
# it (2026-12-25, the orchestrator's review of the restaurant screenshots: the page showed the quotes). Inner quotes stay: מסעדת "הדג".
_WRAP_QUOTES = (('"', '"'), ("'", "'"), ('״', '״'), ('“', '”'), ('„', '“'), ('«', '»'), ('‘', '’'))


def unwrap_name(name: str) -> str:
    """The name without one pair of quotes around all of it; unchanged when the quotes do not wrap the whole name or the same quote is inside."""
    s = (name or '').strip()
    for open_, close in _WRAP_QUOTES:
        if len(s) > 2 and s.startswith(open_) and s.endswith(close):
            inner = s[len(open_):-len(close)]
            if open_ not in inner and close not in inner and inner.strip():
                return inner.strip()
    return s


def declared_name(source_ref: str) -> str | None:
    """The declared name exactly as main read it, quotes and all, from a name fact's raw span (Fact.source_ref): the seed of the page's layout, so
    that unwrapping the quotes (unwrap_name) does not reshuffle the layout of a customer's existing site on a rebuild (the review of #999, N3)."""
    m = _NAME.search(source_ref or '')
    return m.group(1).strip() if m else None


# ---- normalisation (Michael 2026-11-10: pure functions, a reason on failure, Hebrew/Arabic edge cases) ----
_INVISIBLE = re.compile('[\u00A0\u2007\u202F\u200B-\u200F\u202A-\u202E\u2066-\u2069\u061C\u0640\uFEFF]')
_DASHES = re.compile('[\u2010-\u2015\u2212\uFE58\uFE63\uFF0D]')
_EXT_MARK = re.compile(r'(?:שלוחה|פנימי|ת\.ד\.?|ext\.?|\bx\b|#)', re.I)
_SERVICE = re.compile(r'^(?:\*|1[-\s]?(?:800|700|900|80|90))')
_SPLIT_SECOND = re.compile(r'[/,;]|\sאו\s')
_HEBREW_MARKS = re.compile('[\u05B0-\u05BD\u05BF\u05C1\u05C2\u05C7]')
_ARABIC_MARKS = re.compile('[\u064B-\u0652\u0670\u0640]')
_QUOTES = re.compile('["\'`\u05F3\u05F4]')
_PUNCT = re.compile(r'[.,;:!?()\[\]{}]')
_FINALS = str.maketrans('ךםןףץ', 'כמנפצ')
_HE_PREFIX = {'רח': 'רחוב', 'רח׳': 'רחוב', "רח'": 'רחוב', 'ר"ח': 'רחוב', 'שד': 'שדרות', "שד'": 'שדרות', 'שד׳': 'שדרות'}
_HE_STREET_WORDS = {'רחוב', 'שדרות', 'דרך', 'סמטת', 'כיכר', 'מבוא', 'מעלה', 'מדרגות', 'פארק', 'קניון', 'בניין', 'בית', 'אזור'}
_AR_PREFIX = {'ش': 'شارع', 'ش.': 'شارع'}
_HE_NUM = {'אחד': '1', 'אחת': '1', 'שניים': '2', 'שתיים': '2', 'שלושה': '3', 'שלוש': '3', 'ארבעה': '4', 'ארבע': '4',
           'חמישה': '5', 'חמש': '5', 'שישה': '6', 'שש': '6', 'שבעה': '7', 'שבע': '7', 'שמונה': '8', 'תשעה': '9',
           'תשע': '9', 'עשרה': '10', 'עשר': '10'}
_AR_NUM = {'واحد': '1', 'اثنان': '2', 'ثلاثة': '3', 'اربعة': '4', 'خمسة': '5', 'ستة': '6', 'سبعة': '7', 'ثمانية': '8',
           'تسعة': '9', 'عشرة': '10'}


def fold_digits(text: str) -> str:
    """Arabic-Indic, Persian and full-width digits -> ASCII."""
    out = []
    for ch in text:
        cp = ord(ch)
        if 0x0660 <= cp <= 0x0669:
            out.append(str(cp - 0x0660))
        elif 0x06F0 <= cp <= 0x06F9:
            out.append(str(cp - 0x06F0))
        elif 0xFF10 <= cp <= 0xFF19:
            out.append(str(cp - 0xFF10))
        else:
            out.append(ch)
    return ''.join(out)


@dataclass(frozen=True)
class PhoneResult:
    ok: bool
    e164: str | None = None
    kind: str | None = None          # mobile | landline | voip
    reason: str | None = None        # EMPTY SERVICE NON_IL SHORT LONG BAD_PREFIX DUMMY AMBIGUOUS


def parse_phone(raw: str, cc: str = 'IL') -> PhoneResult:
    """toE164 for Israel: one value for every way a number is written, a reason when it is not a number."""
    if not raw or not raw.strip():
        return PhoneResult(False, reason='EMPTY')
    s = unicodedata.normalize('NFC', raw)
    s = _INVISIBLE.sub(' ', s)
    s = _DASHES.sub('-', s)
    s = fold_digits(s)
    s = _EXT_MARK.split(s)[0]                      # "03-1234567 שלוחה 4" -> "03-1234567 "
    s = _SPLIT_SECOND.split(s)[0]                  # two numbers -> the first
    if _SERVICE.match(s.strip()):
        return PhoneResult(False, reason='SERVICE')
    s = re.sub(r'[^\d+]', '', s)
    if not s:
        return PhoneResult(False, reason='EMPTY')
    if s.count('+') > 1:
        return PhoneResult(False, reason='NON_IL')
    if re.fullmatch(r'0+', s):                      # "000-0000000" is a dummy, not a "00" international prefix
        return PhoneResult(False, reason='DUMMY')
    s = re.sub(r'^00', '+', s)
    if s.startswith('+'):
        s = re.sub(r'^\+9720', '+972', s)
        if not s.startswith('+972'):
            return PhoneResult(False, reason='NON_IL')
        s = s[4:]
    elif s.startswith('972') and len(s) >= 11:
        s = s[3:]
    elif not s.startswith('0'):
        # No 0 and no 972 (Michael 2026-11-10 bounds): < 7 digits SHORT, > 9 LONG, 7/8/9 a subscriber number without
        # its area code -> AMBIGUOUS, never a guess.
        if len(s) < 7:
            return PhoneResult(False, reason='SHORT')
        if len(s) > 9:
            return PhoneResult(False, reason='LONG')
        return PhoneResult(False, reason='AMBIGUOUS')
    if s.startswith('0'):
        s = s[1:]
    if re.fullmatch(r'0+', s) or re.fullmatch(r'(\d)\1+', s) or s in ('12345678', '123456789') or s.endswith('0' * 7):
        # "050-0000000": a prefix and seven zeros is a template's sample number, never a subscriber (production
        # 2026-12-01/02, bld_314cc774, bld_d3f15032, bld_898aa3a7: it was recorded as the customer's phone, the approved
        # brief ordered "a tel: link to +972500000000", and G10 then blocked the page for the placeholder it was told to show)
        return PhoneResult(False, reason='DUMMY')
    if len(s) == 9 and re.match(r'5\d', s):
        kind = 'mobile'
    elif len(s) == 9 and re.match(r'7[2-9]', s):
        kind = 'voip'
    elif len(s) == 8 and re.match(r'[2-489]', s):
        kind = 'landline'
    elif s[:1] in '23489' and len(s) > 8 or len(s) > 9:
        return PhoneResult(False, reason='LONG')
    else:
        return PhoneResult(False, reason='SHORT' if len(s) < 8 else 'BAD_PREFIX')
    return PhoneResult(True, e164='+972' + s, kind=kind)


def phone_e164(text: str) -> str | None:
    return parse_phone(text).e164


def norm_address(text: str, locale: str = 'he') -> str:
    s = unicodedata.normalize('NFC', text or '')
    s = _INVISIBLE.sub(' ', s)
    s = _DASHES.sub('-', s)
    s = fold_digits(s)
    s = _HEBREW_MARKS.sub('', s)
    s = _ARABIC_MARKS.sub('', s)
    # Keep "רח'" and 'ר"ח' recognisable before quotes are stripped.
    s = re.sub(r"\bר[\"\u05F4]ח\b", 'רחוב', s)
    s = re.sub(r"\bרח['\u05F3]", 'רחוב', s)
    s = re.sub(r"\bשד['\u05F3]", 'שדרות', s)
    s = _QUOTES.sub('', s)
    s = re.sub('[أإآ]', 'ا', s)
    s = re.sub('[ىئ]', 'ي', s)
    s = s.replace('ة', 'ه')
    s = s.lower()
    s = _PUNCT.sub(' ', s)
    tokens = []
    for tok in s.split():
        if tok in _HE_NUM:
            tokens.append(_HE_NUM[tok])
        elif tok in _AR_NUM:
            tokens.append(_AR_NUM[tok])
        elif tok in _HE_PREFIX:
            tokens.append(_HE_PREFIX[tok])
        elif tok in _AR_PREFIX:
            tokens.append(_AR_PREFIX[tok])
        else:
            m = re.match(r'^[בלמה](.+)$', tok)          # "ברחוב" / "לדרך": prefix letter + street word
            if m and (m.group(1) in _HE_STREET_WORDS or m.group(1) in _HE_PREFIX):
                tokens.append(_HE_PREFIX.get(m.group(1), m.group(1)))
            else:
                tokens.append(tok)
    return ' '.join(tokens).strip()


def addr_key(text: str, locale: str = 'he') -> str:
    """Comparison key: the readable normalised form with Hebrew final letters folded (ם/מ, ן/נ ...)."""
    return norm_address(text, locale).translate(_FINALS)


def addr_matches(a: str, b: str, locale: str = 'he') -> bool:
    na, nb = addr_key(a, locale), addr_key(b, locale)
    if not na or not nb:
        return False
    if na == nb:
        return True
    return sorted(na.split()) == sorted(nb.split())      # "יפו 5 רחוב" == "רחוב יפו 5"


_HOUSE_NUMBER = re.compile(r'\d')


def same_place(a: str, b: str, locale: str = 'he') -> bool:
    """Two spellings of ONE address: equal keys, or equal except that the word right after the house number is the
    other's word with the Hebrew "in" before it ("רחוב הרצל 12, חולון" / "רחוב הרצל 12 בחולון"), or one spelling has
    no city at all ("רחוב הרצל 12"). Found 2026-11-22, the
    owner's brief (bld_1d477f37): the conversation's summary wrote the city with ב, the canon held two addresses, the
    content route said address_not_one and the page said "גם בכתובת". Nothing else is merged: another street, another
    number, another city or another order stay two places. Known limit, not checked against a list of localities: a
    city whose name is another city's name with ב before it would read as one place."""
    ta, tb = addr_key(a, locale).split(), addr_key(b, locale).split()
    if ta == tb:
        return bool(ta)
    # the same street and house number, one spelling without the city ("רחוב יגאל אלון 94" / "..., תל אביב": the street
    # pattern stops before a city written "בתל אביב"); the city stays optional, as addr_contains already reads a page
    na = next((i for i, t in enumerate(ta) if _HOUSE_NUMBER.search(t)), None)
    nb = next((i for i, t in enumerate(tb) if _HOUSE_NUMBER.search(t)), None)
    if na is not None and nb is not None and ta[:na + 1] == tb[:nb + 1] and min(len(ta) - na, len(tb) - nb) == 1:
        return True
    if len(ta) != len(tb):
        return False
    diff = [i for i, (x, y) in enumerate(zip(ta, tb)) if x != y]
    if len(diff) != 1 or diff[0] == 0 or not _HOUSE_NUMBER.search(ta[diff[0] - 1]):
        return False
    x, y = ta[diff[0]], tb[diff[0]]
    return x == 'ב' + y or y == 'ב' + x


def addr_contains(page_text: str, canon_addr: str) -> bool:
    """A page mentions the canon address when its normalised tokens appear together (city may be absent on page)."""
    page = addr_key(page_text)
    want = addr_key(canon_addr).split()
    if not want:
        return False
    # Require street word(s) + number; the city, when the canon has one, is optional on the page.
    core = [t for t in want if not (t.isalpha() and len(want) > 3 and t == want[-1])]
    return all(t in page.split() for t in core)


@dataclass(frozen=True)
class Fact:
    key: str            # phone | address | email | hours | name
    value: str          # normalised
    source: str         # brief | upload | manual
    source_ref: str     # the raw span

    def to_dict(self) -> dict:
        return {'key': self.key, 'value': self.value, 'source': self.source, 'source_ref': self.source_ref}


@dataclass
class Canon:
    facts: list[Fact] = field(default_factory=list)
    source_hash: str = ''

    @property
    def hash(self) -> str:
        body = json.dumps([f.to_dict() for f in self.facts], ensure_ascii=False, sort_keys=True)
        return hashlib.sha256((self.source_hash + body).encode('utf-8')).hexdigest()[:16]

    def values(self, key: str) -> set[str]:
        return {f.value for f in self.facts if f.key == key}

    def to_dict(self) -> dict:
        return {'hash': self.hash, 'facts': [f.to_dict() for f in self.facts]}

    @classmethod
    def from_dict(cls, data) -> 'Canon':
        c = cls()
        for f in (data or {}).get('facts', []) if isinstance(data, dict) else []:
            if isinstance(f, dict) and all(isinstance(f.get(k), str) for k in ('key', 'value', 'source', 'source_ref')):
                c.facts.append(Fact(f['key'], f['value'], f['source'], f['source_ref']))
        return c


# ---- an unfilled template slot is not a fact (production 2026-12-01/02) ------------------------------------------------
# Three customers pasted a prompt template and left its slots as written: "טלפון: [050-0000000]", "כתובת: [רחוב יפת 20,
# יפו]", "אינסטגרם [@kala.jaffa]" (bld_314cc774, bld_d3f15032, bld_898aa3a7). The slot was recorded as the customer's
# phone and address, the approved brief ordered a tel: link to it, and G10 failed the page it had ordered. A value in
# square brackets is the template's sample, not the customer's: it is never a fact, and the fact it stands for is NEEDED
# (missing_needed): the customer is asked for the real value, and only a recorded waiver builds without it (OMIT).
_SLOT = re.compile(r'\[([^\[\]\n]{1,80})\]')


def slot_ranges(text: str) -> list[tuple[int, int]]:
    """(start, end) of every square-bracketed span of a text."""
    return [m.span() for m in _SLOT.finditer(text or '')]


def in_slot(ranges, start: int, end: int) -> bool:
    return any(a <= start and end <= b for a, b in ranges)


def _outside_slots(text: str, rx) -> list:
    ranges = slot_ranges(text)
    return [m for m in rx.finditer(text) if not in_slot(ranges, *m.span())]


def _span_in_slot(text: str, span: str) -> bool:
    """True when every place the span is written is inside a template slot (one place outside it is the customer's)."""
    ranges = slot_ranges(text)
    found = [m.start() for m in re.finditer(re.escape(span), text)] if span else []
    return bool(found) and all(in_slot(ranges, at, at + len(span)) for at in found)


def sample_phone_shape(raw: str) -> bool:
    """True for a template's sample NUMBER: a local Israeli number (0 + 8 or 9 digits) or a +972 / 972 form whose
    subscriber part is seven zeros ("050-0000000", "03-0000000", "tel:+972500000000"). Review 3 of #647: zeros that are
    not phone-shaped (0.00, "0 0 0 0", "00 00 00 00", "00.00 - 00.00", ח.פ. 000000000, 0.0.0.0) and real repeated-digit
    numbers (055-5555555) are not samples; main lets them through on a page."""
    s = unicodedata.normalize('NFC', raw or '')
    s = fold_digits(_DASHES.sub('-', _INVISIBLE.sub(' ', s)))
    s = _SPLIT_SECOND.split(_EXT_MARK.split(s)[0])[0]
    if _SERVICE.match(s.strip()):
        return False
    first = re.match(r'[\s(]*\+?(\d+)', s)
    if first and first.group(1) == '0' and re.search(r'\d', s[first.end():]):
        return False                    # a lone 0 split from the rest ("0 50000000", a table cell, "0 - 20000000") is no trunk prefix
    s = re.sub(r'[^\d+]', '', s)
    if s.count('+') > 1:
        return False
    s = re.sub(r'^00', '+', s)
    if s.startswith('+'):
        s = re.sub(r'^\+9720', '+972', s)
        if not s.startswith('+972'):
            return False
        local = s[4:]
    elif s.startswith('972') and len(s) >= 11:
        local = s[3:]
    elif s.startswith('0'):
        local = s[1:]
    else:
        return False
    return len(local) in (8, 9) and local[0] != '0' and local.endswith('0' * 7)


def sample_phone_in(span: str) -> str | None:
    """The sample number written in a phone-like span, or None. The text after each gap inside the span is tried too, as
    page_phones does since #335: "13:00 054-0000000" is one span to _PHONE, and the time must not hide the number."""
    for cand in [span] + [span[g.end():] for g in re.finditer(r'\s+', span)]:
        if sample_phone_shape(cand):
            return cand.strip(' \t\r\n-')
    return None


def slot_needs(text: str) -> dict[str, str]:
    """{fact: the slot as written} for every fact the customer left as a template slot: a phone (a phone-like value in
    brackets, or a sample number such as 050-0000000 anywhere), opening hours (hours in brackets) and an address (a
    street address in brackets)."""
    from .opening_hours import spans as hour_spans
    clean = decode_entities(text or '')
    out: dict[str, str] = {}
    for m in _SLOT.finditer(clean):
        inner = m.group(1)
        if 'phone' not in out and any(parse_phone(c.group(0)).ok or sample_phone_in(c.group(0))
                                      for c in _PHONE.finditer(inner)):
            out['phone'] = m.group(0)
        if 'address' not in out and _STREET.search(inner):
            out['address'] = m.group(0)
        if 'hours' not in out and (hour_spans(inner) or _HOURS.search(inner)):
            out['hours'] = m.group(0)
    if 'phone' not in out:
        dummy = next((hit for hit in (sample_phone_in(m.group(0)) for m in _PHONE.finditer(clean)) if hit), None)
        if dummy:
            out['phone'] = dummy
    return {k: out[k] for k in ('phone', 'hours', 'address') if k in out}


_SOCIAL_HOST = r'(?:instagram\.com|instagr\.am|facebook\.com|fb\.com|tiktok\.com|twitter\.com|x\.com)'
_HOST_PREFIX = r'(?:https?://)?(?:(?:www|m|mobile|web)\.)?'
# the first path segment of these is not a profile (round 4 of #647): a post, a reel, a share, a hashtag ...
_RESERVED_PATH = {'p', 'reel', 'reels', 'stories', 'explore', 'profile.php', 'home', 'share', 'watch', 'groups', 'events',
                  'hashtag', 'i', 'intent'}
_URL_HANDLE = re.compile(_HOST_PREFIX + r'(' + _SOCIAL_HOST + r')/@?([\w.]+?)/?(?:\?[^\s\]]*)?(?![\w.])', re.I)
_OWN_URL_HANDLE = re.compile(r'(?<![\w.@/-])' + _HOST_PREFIX + r'(' + _SOCIAL_HOST + r')/@?([\w.]*\w)', re.I)
_AT_HANDLE = re.compile(r'(?<![\w.@/])[@＠]([\w.\-]*\w)')
_AT_IN_BRACKET = re.compile(r'(?<![\w.@/])[@＠]\s*([\w.\-]*\w)')
_SOCIAL_WORDS = {
    'instagram': r'אינסטגרם|אינסטה|instagram|insta\b|\big\b',
    'facebook': r'פייסבוק|פייס\b|facebook|\bfb\b',
    'tiktok': r'טיקטוק|tiktok',
    'twitter': r'טוויטר|twitter',
}
_SOCIAL_WORD = re.compile('|'.join(_SOCIAL_WORDS.values()) + r'|סושיאל|social', re.I)
_HOST_NETWORK = {'instagram.com': 'instagram', 'instagr.am': 'instagram', 'facebook.com': 'facebook', 'fb.com': 'facebook',
                 'tiktok.com': 'tiktok', 'twitter.com': 'twitter', 'x.com': 'twitter'}
_NETWORK_HOST = {'instagram': 'instagram.com', 'facebook': 'facebook.com', 'tiktok': 'tiktok.com', 'twitter': 'twitter.com'}
# words that are never a handle: the platforms and a template's placeholder words (S-3, round 4)
_NOT_A_HANDLE = {'instagram', 'insta', 'ig', 'facebook', 'fb', 'tiktok', 'twitter', 'x', 'social', 'here', 'link', 'url',
                 'profile', 'username', 'user', 'handle', 'page', 'account', 'name', 'yours', 'your', 'ours', 'tbd', 'todo',
                 'אינסטגרם', 'פייסבוק', 'טיקטוק', 'כאן', 'קישור', 'פרופיל', 'שם', 'משתמש', 'דף', 'חשבון'}
_ANSWER_STOPWORDS = _NOT_A_HANDLE | {
    'yes', 'no', 'ok', 'okay', 'thanks', 'thank', 'you', 'please', 'sure', 'the', 'and', 'our', 'is', 'it', 'of', 'my', 'we',
    'to', 'at', 'on', 'in', 'a', 'an', 'for', 'its', 'are', 'was', 'be', 'or', 'with', 'this', 'that', 'by', 'me', 'us',
    'im', 'i', 'am', 'hi', 'hello', 'bye', 'now', 'just', 'also', 'as', 'so', 'if', 'do', 'not', 'have', 'has', 'id'}
_HANDLE_BRACKET = re.compile(r'\[([^\[\]\n]{1,160})\]')
_BARE_HANDLE = re.compile(r'[A-Za-z][\w.]{1,29}')
_ANSWER_LINE = re.compile(r'^Social handle answer: (\S+) => (given)(?: (\S+))?(?: \((\w+)\))?', re.M)
HANDLE_ANSWER_PREFIX = 'Social handle answer: '


def _network_of(context: str, url_host: str | None = None) -> str | None:
    """The social network a slot belongs to: the host of its URL, else the social word just before it."""
    if url_host:
        return _HOST_NETWORK.get(url_host.lower())
    near = context[-30:].rsplit(']', 1)[-1]          # the word just before THIS slot, not one before the previous slot
    best, at = None, -1
    for network, rx in _SOCIAL_WORDS.items():
        for m in re.finditer(rx, near, re.I):
            if m.start() > at:
                best, at = network, m.start()
    return best


def _slot_handles(inner: str, before: str) -> list[tuple[str, str | None, bool]]:
    """[(handle, network, written bare)] a bracketed value holds, in any of its forms: "@x" (also after a label, or with a
    space after the @), an instagram.com/x URL (trailing slash, ?igsh= and all), each one of them when there are several, or
    a bare "x" after a social word ("אינסטגרם [kala.jaffa]"). A platform name or a placeholder word is never a handle."""
    out: list[tuple[str, str | None, bool]] = []
    inner = inner.strip()
    for m in _URL_HANDLE.finditer(inner):
        if m.group(2).lower() not in _RESERVED_PATH and m.group(2).lower() not in _NOT_A_HANDLE:
            out.append((m.group(2).rstrip('.'), _HOST_NETWORK.get(m.group(1).lower()), False))
    rest = _URL_HANDLE.sub(' ', inner)
    for m in _AT_IN_BRACKET.finditer(rest):
        if m.group(1).lower() not in _NOT_A_HANDLE:
            out.append((m.group(1).rstrip('.'), _network_of(before), False))
    if not out and _BARE_HANDLE.fullmatch(inner) and _SOCIAL_WORD.search(before[-30:]) \
            and inner.lower() not in _NOT_A_HANDLE:
        out.append((inner.rstrip('.'), _network_of(before), True))
    return out


def _handle_slot_list(text: str) -> list[tuple[str, str, str | None, bool]]:
    """[(slot as written, handle, network, bare)] of every bracketed handle, in order, each handle once (any letter case). A
    handle written in several places is one entry that keeps the first slot and the first network any occurrence names (B-1 of
    round 7 review: the line the brief writes for a sample added by a change request must not lose the network of the request)."""
    clean = decode_entities(text or '')
    out: list[tuple[str, str, str | None, bool]] = []
    at: dict[str, int] = {}
    for m in _HANDLE_BRACKET.finditer(clean):
        for name, network, bare in _slot_handles(m.group(1), clean[:m.start()]):
            if not name:
                continue
            i = at.get(name.lower())
            if i is None:
                at[name.lower()] = len(out)
                out.append((' '.join(m.group(0).split()), name, network, bare))
            elif out[i][2] is None and network:
                out[i] = (out[i][0], out[i][1], network, out[i][3])
    return out


def handle_slot_phrases(text: str) -> list[str]:
    """The open template samples as the brief's line writes them: each slot after its own network word ("instagram [@kala.jaffa]",
    "social [kala.jaffa]" for a bare sample of no network), so the page check reads the same network from the build request."""
    open_ = {s for s in handle_slots(text)}
    out = []
    for slot, _, net, bare in _handle_slot_list(decode_entities(text or '')):
        if slot in open_ and (net or bare):
            out.append(f"{net or 'social'} {slot}")
        elif slot in open_:
            out.append(slot)
    return list(dict.fromkeys(out))


def handle_answers(text: str) -> dict[str, tuple[str, str | None, str | None]]:
    """{sample handle (lower case): (given | removed, the customer's value, network)} from the "Social handle answer:" lines
    the brief writes for the customer's reply to the handle question (the one place a handle of theirs is recorded)."""
    return {m.group(1).lower(): (m.group(2), m.group(3), m.group(4)) for m in _ANSWER_LINE.finditer(text or '')}


def _request_head(text: str) -> str:
    """The customer's own request: what comes before the approved brief block, where the brief writes its own lines (a form
    answer, the questions it asked). One reader: the brief and the page check read the customer's words only."""
    return re.split(r'\n?(?:--- Approved project brief|' + re.escape(HANDLE_ANSWER_PREFIX) + r')', text or '', maxsplit=1)[0]


def _handle_is_given(clean: str, name: str) -> bool:
    """The customer wrote the handle outside every bracket of their own request (@x or a profile URL), any
    letter case, or answered the handle question with exactly it. Only "@x" or a profile URL counts, not the same word."""
    answered = handle_answers(clean).get(name.lower())
    if answered and answered[0] == 'given' and (answered[1] or '').lstrip('@').lower() == name.lower():
        return True
    head = _request_head(clean)
    ranges = [m.span() for m in _HANDLE_BRACKET.finditer(head)] + slot_ranges(head)
    # as "@x" or as the path of a profile URL: the same word in a sentence ("kala.jaffa" as the business name) is not a handle
    own = re.compile(r'(?:(?<![\w.@/])[@＠]|(?<![\w.@/-])' + _HOST_PREFIX + _SOCIAL_HOST + r'/@?)' + re.escape(name) + r'(?![\w\-@]|\.\w)', re.I)
    return any(not in_slot(ranges, *m.span()) for m in own.finditer(head))


def pending_handle_samples(text: str) -> list[tuple[str, str, str | None]]:
    """[(slot, handle, network)] the handle question is still open for: a bracketed sample the customer neither wrote outside
    the brackets of their request nor answered (a given handle, or a removal)."""
    clean = decode_entities(text or '')
    answers = handle_answers(clean)
    return [(s, n, net) for s, n, net, _ in _handle_slot_list(clean)
            if n.lower() not in answers and not _handle_is_given(clean, n)]


def handle_slots(text: str) -> list[str]:
    """The template-sample handles still open, as written ("[@kala.jaffa]"): the ONE rule of the approved brief's "remaining
    samples" line, of the gate's question and (with sample_handles) of the page check."""
    return list(dict.fromkeys(s for s, _, _ in pending_handle_samples(text)))


def sample_handles(text: str) -> list[str]:
    """The sample handles the page must not show, as bare handles: every bracketed sample that is not the customer's own
    (still open, answered with another handle, or removed). A sample written as the customer's answer is theirs."""
    clean = decode_entities(text or '')
    return [n for _, n, _, _ in _handle_slot_list(clean) if not _handle_is_given(clean, n)]


def bare_sample_handles(text: str) -> list[str]:
    """The samples that were written without an @ or a URL ("אינסטגרם [kala.jaffa]"): on a page they count only as "@x" or as
    the path of a profile URL, never as a plain word."""
    clean = decode_entities(text or '')
    return [n for _, n, _, bare in _handle_slot_list(clean) if bare and not _handle_is_given(clean, n)]


def unconfirmed_networks(text: str) -> list[str]:
    """The networks with a template sample the customer did not confirm: the build shows no handle and no link for them."""
    return sorted({net for _, _, net in pending_handle_samples(text) if net})


def handle_answer_line(entry: dict) -> str:
    """The line the approved brief carries for the handle the customer confirmed (facts.handles entry)."""
    return (f"{HANDLE_ANSWER_PREFIX}{entry['sample']} => given {entry['value']}"
            + (f" ({entry['network']})" if entry.get('network') else '')
            + ". This is the customer's own handle, set with an explicit form after the approval screen showed the sample.")


# Round 6 of #647 (lead decision, 2026-12-04): free text is never interpreted. A sample handle the customer did not confirm
# is NEVER shipped (the build removes the handle and the link of its network); one explicit form confirms it. The form is a
# network label followed by a handle ("instagram: @x", "אינסטגרם: @x", "tiktok @x") or a profile URL on a known host. A bare
# token, a bare @x with no network, or a token in a sentence is never read, and nothing in the request text is read.
_ZERO_WIDTH = re.compile('[\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff\u00ad]')
_HANDLE_CHARS = r'[A-Za-z0-9._]{1,30}'              # what an instagram, tiktok, facebook or x handle may hold (never Hebrew)
_LABEL_ALT = '|'.join(_SOCIAL_WORDS.values())
_LABEL = r'(?:(?:ו)?(?:ה|ב|ל)?(?P<l1>' + _LABEL_ALT + r')(?:\s+(?:שלנו|שלי))?|(?:our|my)\s+(?P<l2>' + _LABEL_ALT + r'))'
_SEP = r'(?:\s*[:：]\s*[@＠]?|\s*[-–—]\s*[@＠]?|\s+[@＠])'
_LABEL_FORM = re.compile(r'^' + _LABEL + _SEP + r'(?P<h>' + _HANDLE_CHARS + r')[.!]?$', re.I)
_CANCEL_FORM = re.compile(r'^' + _LABEL + r'(?:\s*[:：]\s*|\s*[-–—]\s*)(?:none|no|nothing|אין|בלי|ללא)[.!]?$', re.I)
_URL_PROFILE = re.compile(_HOST_PREFIX + r'(' + _SOCIAL_HOST + r')/(@?[A-Za-z0-9._]+)/?(\?[^\s]*)?', re.I)
_URL_FORM = re.compile(r'^(?:' + _LABEL + r'\s*[:：\-–—]\s*)?' + _HOST_PREFIX + r'(?P<host>' + _SOCIAL_HOST
                       + r')/(?P<seg>@?[A-Za-z0-9._]+)/?(?P<q>\?[^\s]*)?[.!]?$', re.I)
_NOT_YET = {'later', 'soon', 'yet', 'tbd', 'unknown', 'not', 'sure', 'maybe', 'nope', 'na', 'nil', 'null', 'idk', 'dont_have',
            'your_handle', 'yourname'}
# Round 10 of #647 (lead decision, 2026-12-05): free text is never interpreted, in the request either. For a network that holds a
# sample, a handle or a profile URL in the request is the customer's own ONLY after an explicit own label: a possessive ("האינסטגרם
# שלנו: @x", "our instagram @x", "my tiktok: x") anywhere, or the network word as a field label at the start of a line or of a
# sentence ("instagram: @x", "אינסטגרם - x"). "האינסטגרם @starbucks", "כמו instagram.com/starbucks", "בדומה לטיקטוק: x" are no label:
# an inspiration is no longer told from an own handle by its words, so none of those words are read (the safe direction: a handle
# written in a sentence stays blocked until the customer writes it as a label).
_OWN_LEAD = (r'(?:(?<![\w.])(?:ו)?(?:ה|ב)?(?P<p1>' + _LABEL_ALT + r')\s+(?:שלנו|שלי)'
             r'|(?<![\w.])(?:our|my)\s+(?P<p2>' + _LABEL_ALT + r')'
             r'|(?:^|(?<=[.!?;])\s+|(?<=\n)[ \t]*)(?:ו)?(?:ה|ב|ל)?(?P<f1>' + _LABEL_ALT + r')(?:\s+(?:שלנו|שלי))?)')
_OWN_LABEL = re.compile(_OWN_LEAD + _SEP + r'(?P<h>' + _HANDLE_CHARS + r')(?![\w\-@]|\.\w|://)', re.I | re.M)
_OWN_LABEL_URL = re.compile(_OWN_LEAD + r'(?:\s*[:：\-–—]\s*|\s+)' + _HOST_PREFIX + r'(?P<host>' + _SOCIAL_HOST + r')/@?(?P<h>'
                            + _HANDLE_CHARS + r')(?![\w\-@]|\.\w)', re.I | re.M)


# Round 12: the handle or URL ends its line or sentence. A URL query string (?igsh=...) and a trailing slash belong to the URL; a
# comma ends neither a line nor a sentence ("Instagram @a, Facebook @b" stays blocked, the safe direction); \r is a line end like \n.
_FIELD_END = re.compile(r'(?:/?\?\S*+|/)?[ \t\r]*(?:$|\n|[.!?;](?=\s|$))')


def own_request_handles(text: str) -> list[tuple[str | None, str]]:
    """[(network, handle)] the customer wrote in their own request outside every bracket, after an explicit own label (see above):
    a possessive or a field label, then a handle or a profile URL of that network's host. Nothing else in the request text is
    read. What the page may show or link for a network that also holds a template sample."""
    head = decode_entities(_request_head(text or ''))
    ranges = [m.span() for m in _HANDLE_BRACKET.finditer(head)] + slot_ranges(head)
    found: list[tuple[str | None, str]] = []

    def add(m, net, handle):
        handle = handle.rstrip('.')
        if handle and net and not in_slot(ranges, *m.span()) and handle.lower() not in _RESERVED_PATH:
            found.append((net, handle))
    def ends_the_field(m, upto):
        """Round 11: a possessive is explicit by itself; a plain field label (the network word at a field start) counts only when
        its separator is a colon or a dash, or when the handle ends its line or sentence, like the answers reader (_LABEL_FORM)."""
        if m.group('p1') or m.group('p2'):
            return True
        lead = re.sub(r'https?://', '', head[m.start():upto])
        if re.search(r'שלנו|שלי|[:：\-–—]', lead):
            return True
        return bool(_FIELD_END.match(head, m.end()))
    for m in _OWN_LABEL_URL.finditer(head):
        if ends_the_field(m, m.start('host')):
            add(m, _HOST_NETWORK.get(m.group('host').lower()), m.group('h'))
    for m in _OWN_LABEL.finditer(head):
        net, h = _network_word(m.group('p1') or m.group('p2') or m.group('f1')), m.group('h').rstrip('.')
        if net and not re.fullmatch(_HOST_PREFIX + _SOCIAL_HOST, h, re.I) and ends_the_field(m, m.start('h')) and re.search(r'[A-Za-z]', h) and not {h.lower()} & (_NOT_A_HANDLE | _ANSWER_STOPWORDS | _NOT_YET):
            add(m, net, h)
    return list(dict.fromkeys(found))


def normalise_text(text: str, unquote: bool = True) -> str:
    """NFKC, no zero-width or bidi marks, no percent-encoding (an @ written %40 is an @): what every reader of a handle sees."""
    from urllib.parse import unquote as _unquote
    return unicodedata.normalize('NFKC', _ZERO_WIDTH.sub('', _unquote(text or '') if unquote else text or ''))


def _network_word(word: str) -> str | None:
    word = re.sub(r'^(?:ו)?(?:ה|ב|ל)?', '', word.strip()) if not re.fullmatch('|'.join(_SOCIAL_WORDS.values()), word.strip(), re.I) else word.strip()
    for net, rx in _SOCIAL_WORDS.items():
        if re.fullmatch(rx, word, re.I):
            return net
    return None


def _form_of(segment: str):
    """(network, handle, value) when the segment is, as a whole, one explicit form: "instagram: @x", "אינסטגרם: @x", "tiktok @x",
    "האינסטגרם שלנו: @x", "באינסטגרם: @x", "אינסטגרם - @x", a profile URL (alone, or after its label), or a cancel
    ("instagram: none", "אינסטגרם: אין" -> handle ''). A sentence that holds a form is not one (SF-4)."""
    seg = segment.strip()
    m = _CANCEL_FORM.match(seg)
    if m:
        net = _network_word(m.group('l1') or m.group('l2'))
        return (net, '', '') if net else None
    m = _URL_FORM.match(seg)
    if m:
        net, h = _HOST_NETWORK.get(m.group('host').lower()), m.group('seg').lstrip('@')
        if not net or h.lower() in _RESERVED_PATH or h.lower() in _NOT_A_HANDLE:
            return None
        if h.lower() == 'profile.php':
            return None
        return (net, h.rstrip('.'), '@' + h.rstrip('.'))
    m = _LABEL_FORM.match(seg)
    if m:
        net, h = _network_word(m.group('l1') or m.group('l2')), m.group('h').rstrip('.')
        if net and re.search(r'[A-Za-z]', h) and h.lower() not in _NOT_A_HANDLE and h.lower() not in _ANSWER_STOPWORDS \
                and h.lower() not in _NOT_YET:
            return (net, h, '@' + h)
    return None


def read_explicit_handles(message: str) -> list[tuple[str, str, str]]:
    """[(network, handle, value as the fact)] the message sets, in the order written; the last one for a network wins; a handle
    of '' cancels the network. A form counts only when it stands as its own answer: the whole message, or a whole line of it
    (comma-separated forms on one line are each a form), is just the form. A sentence that holds one, a bare token and a bare
    @x are never read (SF-4); a handle holds only [A-Za-z0-9._] (SF-3, so the gate's own placeholder is never one)."""
    text = normalise_text(message)
    out: list[tuple[str, str, str]] = []
    for line in re.split(r'[\r\n]+', text):
        if not line.strip():
            continue
        forms = [_form_of(seg) for seg in re.split(r'\s*[,;،|]\s*|(?<![:：\-–—])\s+(?=https?://|(?:www\.)?' + _SOCIAL_HOST + '/)', line.strip())]
        if forms and all(forms):
            out.extend(forms)
    fb = re.fullmatch(r'\s*(?:(?:' + _LABEL + r')\s*[:：\-–—]\s*)?' + _HOST_PREFIX + r'facebook\.com/profile\.php\?id=(?P<fid>\d+)[.!]?\s*', text, re.I)
    if fb:
        out.append(('facebook', f'profile.php?id={fb.group("fid")}', f'https://www.facebook.com/profile.php?id={fb.group("fid")}'))
    return out


def _structured_urls(html_: str) -> str:
    """The profile URLs a page names outside its visible text: JSON-LD sameAs / url values."""
    import json as _json
    urls: list[str] = []

    def walk(node):
        if isinstance(node, dict):
            for k, v in node.items():
                if k in ('sameAs', 'url'):
                    urls.extend(x for x in (v if isinstance(v, list) else [v]) if isinstance(x, str))
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    for m in re.finditer(r'<script\b[^>]*type\s*=\s*["\']?application/ld\+json["\']?[^>]*>(.*?)</script>', html_, re.S | re.I):
        try:
            walk(_json.loads(m.group(1)))
        except ValueError:
            urls.extend(re.findall(r'"(?:sameAs|url)"\s*:\s*"([^"]+)"', m.group(1)))
    return ' '.join(urls)


_BLOCK_TAGS = ('address|article|aside|blockquote|body|br|caption|dd|details|dialog|div|dl|dt|fieldset|figcaption|figure|footer|form|'
               'h[1-6]|head|header|hgroup|hr|html|iframe|img|input|li|main|menu|nav|ol|optgroup|option|p|pre|section|select|summary|'
               'table|tbody|td|textarea|tfoot|th|thead|title|tr|ul|video|audio|canvas|svg|picture|source|track|embed|object|meta|link|noscript')


# SF-2 (round 10): the local part is anchored and bounded, so a long run of word characters is scanned once, not once per position
_FLAT_EMAIL = re.compile(r'(?<![A-Za-z0-9._%+\-])[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}')
_INLINE_TAG = re.compile(r'<!--.*?-->|<(/?)(?!(?:' + _BLOCK_TAGS + r')\b)[A-Za-z][\w:-]*\b[^>]*>', re.S | re.I)
_MARK_CLOSE, _MARK_OPEN = '\x00', '\x01'


def _page_readings(html_: str) -> tuple[str, str]:
    """(flat, spaced) readings of the visible text. FLAT: only a block tag separates words, so "@<b>kala</b>.jaffa" and
    "<b>info</b>@cafe.co.il" read whole, as a visitor sees them. SPACED: every tag is a space, so "<a>Follow</a><a>@x</a>" are two
    words. A flat e-mail is dropped from the spaced reading (SF-1 of round 8), but only when no OPENING inline tag sits right
    before its @ (SF-1 of round 9: "<span>Follow</span><span>@kala.jaffa</span>" is a handle after a word, not the e-mail
    Follow@kala.jaffa). One pass over the text (SF-2 of round 9): the inline tags leave a marker, the e-mails are found once
    and blanked in one rebuild, however many there are."""
    import html as _html
    html_ = re.sub(r'<wbr\b[^<>]*>', '', html_, flags=re.I)             # N-2 of round 10: invisible, no word break, no marker
    marked = _INLINE_TAG.sub(lambda m: _MARK_CLOSE if (m.group(0).startswith('<!--') or m.group(1)) else _MARK_OPEN,
                             html_.replace(_MARK_CLOSE, '').replace(_MARK_OPEN, ''))
    marked = decode_entities(normalise_text(_html.unescape(re.sub(r'<[^>]+>', ' ', marked)), unquote=False))
    flat = marked.replace(_MARK_CLOSE, '').replace(_MARK_OPEN, '')
    spaced = marked.replace(_MARK_CLOSE, ' ').replace(_MARK_OPEN, ' ')
    compact_chars: list[str] = []
    where: list[int] = []
    for i, c in enumerate(marked):
        if c != _MARK_CLOSE and c != _MARK_OPEN:
            compact_chars.append(c)
            where.append(i)
    pieces: list[str] = []
    last = 0
    for m in _FLAT_EMAIL.finditer(''.join(compact_chars)):
        local, _, _d = m.group(0).partition('@')
        at = where[m.start() + len(local)]
        run = at
        while run > 0 and marked[run - 1] in (_MARK_OPEN, _MARK_CLOSE):      # SF-B: an empty icon element is a run of markers
            run -= 1
        if _SOCIAL_WORD.fullmatch(local) or _MARK_OPEN in marked[run:at]:
            continue
        pieces.append(spaced[last:where[m.start()]])
        pieces.append(' ')
        last = where[m.end() - 1] + 1
    pieces.append(spaced[last:])
    return flat, ''.join(pieces)


def _page_text_and_links(page_html: str) -> tuple[str, str]:
    """(visible text, link targets): href, an on* handler, data-href/url/link, JSON-LD sameAs and url. class=, alt= and
    other attributes are not read."""
    raw = page_html or ''
    ld = _structured_urls(raw)
    html_ = re.sub(r'<(script|style)\b.*?</\1>', ' ', raw, flags=re.S | re.I)
    attr = r'(?:href|src|action|on\w+|data-(?:href|url|link))'
    links = ' '.join(a or b or c for a, b, c in re.findall(attr + r'\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s>]+))', html_, re.I))
    # "https://instagram.com/%40realcafe" is the handle @realcafe (N-1); NFKC and no zero-width or bidi marks (S-3, round 6)
    import html as _html
    flat, spaced = _page_readings(html_)
    seen = flat + '\n \n' + spaced
    return seen, decode_entities(normalise_text(_html.unescape(links + ' ' + ld)))


def page_shows_handle(page_html: str, name: str, bare: bool = False) -> bool:
    """True when the page shows or links the handle: its visible text ("@name", or a bare name) or a link target (a profile
    URL in a href, an on* handler or JSON-LD sameAs / url). class=, alt=, data- attributes and an e-mail's local part are
    not the handle. bare=True (a sample written without an @): only "@name" text or the path of a social URL counts, never
    a plain word."""
    seen, links = _page_text_and_links(page_html)
    n = re.escape(name)
    if bare:
        return bool(re.search(r'(?<![\w.@])[@＠]' + n + r'(?![\w\-@]|\.\w)', seen, re.I)
                    or re.search(_HOST_PREFIX + _SOCIAL_HOST + r'/@?' + n + r'(?![\w\-@]|\.\w)', links + ' ' + seen, re.I))
    return bool(re.search(r'(?<![\w.\-])' + n + r'(?![\w\-@]|\.\w)', seen + ' ' + links, re.I))


def page_shows_any_handle(page_html: str, allowed=()) -> list[str]:
    """The "@handle" texts a page shows (visible text, NFKC, no zero-width marks; an e-mail's @ is no handle) other than the
    allowed ones: what a page must not show for a network the customer did not confirm."""
    seen, _ = _page_text_and_links(page_html)
    ok = {a.lstrip('@').lower() for a in allowed}
    return [h for h in dict.fromkeys(m.group(1) for m in _AT_HANDLE.finditer(seen)) if h.lower() not in ok]


def page_links_network(page_html: str, network: str, allowed=()) -> bool:
    """True when the page links to the network (its host in a link target): what a removed handle must not leave behind. A link
    to a handle in `allowed` (the customer's own, B-1 of round 7) is not one."""
    hosts = [h for h, n in _HOST_NETWORK.items() if n == network]          # every host of the network (instagr.am too)
    _, links = _page_text_and_links(page_html)
    for a in allowed:
        links = re.sub(_HOST_PREFIX + _SOCIAL_HOST + r'/@?' + re.escape(a.lstrip('@')) + r'(?![\w\-@]|\.\w)/?', ' ', links, flags=re.I)
    return bool(hosts) and any(re.search(r'(?<![\w-])(?:[\w-]+\.)*' + re.escape(h) + r'(?:[/?#"\' ]|$)', links, re.I)
                               for h in hosts)


def fact_spans(text: str) -> list[str]:
    """#335 (Michael 2026-11-13): the customer's own spans for facts a page may show -- phone, e-mail, address,
    opening hours (a closed day included) -- verbatim, in order, without duplicates. Read from EVERY customer
    message, so a fact the brief's fields lose in the conversation still reaches the approved request and the canon.
    A value inside a template slot ("[050-0000000]") is not the customer's and is not a span (slot_needs)."""
    from .opening_hours import spans as hour_spans
    clean = decode_entities(text or '')
    found = [m.group(0) for m in _outside_slots(clean, _PHONE) if parse_phone(m.group(0)).ok]
    found += [m.group(0) for m in _outside_slots(clean, _EMAIL)]
    found += [m.group(0) for m in _outside_slots(clean, _STREET)]
    found += [s for s in hour_spans(clean) if not _span_in_slot(clean, s)]
    out = []
    for span in (' '.join(f.split()).strip() for f in found):
        if span and span not in out:
            out.append(span)
    return out


_HEX_TOKEN = re.compile(r'(?:fingerprint|sha256:?|digest)\s*[0-9a-f]{8,64}\b|\b(?=[0-9a-f]*[a-f])(?=[0-9a-f]*[0-9])[0-9a-f]{12,64}\b',
                        re.I)


def build_canon(request_text: str, *, source: str = 'brief') -> Canon:
    """Every phone, address, e-mail, opening-hours span and declared name in the approved request."""
    # Entities are decoded on BOTH sides before any comparison (Michael 2026-11-10): the request may carry &amp; or
    # &nbsp; just as the page does. source_ref keeps the decoded span; the hash keeps the raw text.
    raw = request_text or ''
    # The approved-brief header carries a hex fingerprint ("fingerprint e029093349ecb315"); its digits are not a
    # phone. Found 2026-11-17: a brief whose fingerprint held "029093349" read as +97229093349, an invented phone
    # the truth gate would have defended -- and whether it happened depended on the hash. Hex tokens are blanked.
    text = _HEX_TOKEN.sub(' ', decode_entities(raw))
    canon = Canon(source_hash=hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16])
    seen: set[tuple[str, str]] = set()

    def add(key, value, ref):
        if value and (key, value) not in seen:
            seen.add((key, value))
            canon.facts.append(Fact(key, value, source, ref.strip()))

    for m in _outside_slots(text, _PHONE):           # a template slot is not a fact (slot_needs)
        parsed = parse_phone(m.group(0))
        if parsed.ok:
            add('phone', parsed.e164, m.group(0))
    for m in _outside_slots(text, _EMAIL):
        add('email', m.group(0).lower(), m.group(0))
    for m in _outside_slots(text, _STREET):
        if any(f.key == 'address' and same_place(f.source_ref, m.group(0)) for f in canon.facts):
            continue                     # the same place spelled again (see same_place): the first spelling stands
        add('address', norm_address(m.group(0)), m.group(0))
    for m in _outside_slots(text, _HOURS):           # hours in square brackets are the template's sample (slot_needs)
        add('hours', re.sub(r'\s+', ' ', m.group(0)).strip(), m.group(0))
    # #335 (Michael 2026-11-13): hours per DAY, including a day the customer said is closed ("שבת סגור"), so the
    # truth gate can compare a page's hours with the customer's -- the raw 'hours' spans above never could.
    from .opening_hours import encode, parse, spans
    for span in spans(text):
        if _span_in_slot(text, span):
            continue
        for value in sorted(encode(parse(span))):
            add('hours_day', value, span)
    for m in _NAME.finditer(text):
        add('name', unwrap_name(m.group(1)), m.group(0))
    # Reviews the customer GAVE: a quote followed by a dash and a name ("הקפה הכי טוב בחיפה" – דנה). The value is
    # "<normalised text>|<normalised author>"; a page review matches only when BOTH are identical after normalisation.
    for m in _QUOTE.finditer(text):
        add('review', norm_quote(m.group(1)) + '|' + norm_quote(m.group(2)), m.group(0))
    # Typed counts the customer gave ("מעל 50 ביקורות" -> reviewCount 50, "4.9 כוכבים" -> rating 4.9).
    for kind, value, ref in count_facts(text):
        add(kind, value, ref)
    # A2 step 9 (owner 2026-11-16): a window the customer approved is a fact the page must show
    from .window_catalog import approved_in_prompt, known
    for wid in approved_in_prompt(text):
        add('window', wid, known(wid).he)
    return canon


# A review the customer gave: a quote, a dash and a short name (1-3 words), then a separator.
_QUOTE = re.compile(r'[“"„\u05F4]([^”"\u05F4\n]{8,200})[”"\u05F4]\s*[–—-]\s*'
                    r'((?:[\u0590-\u05FF\w\'\u05F3]+\s?){1,3}?)(?=\s*(?:[•\n"“]|\d+\.|$))')


# The number must stand alone: "14:00 ביקורות" (hours, then the word) is not "00 reviews" -- the golden fixture caught it.
# Typed count facts (Michael 2026-11-10): a claim is compared with a fact of the SAME type, never with "the number
# appears somewhere in the request" -- "50 מנות" in the request must not source "50 ביקורות" on the page.
_COUNT_TYPES = (
    ('reviewCount', r'ביקורות|חוות דעת|המלצות|reviews?'),
    ('rating', r'כוכבים|stars?|דירוג|rating'),
    ('customerCount', r'לקוחות מרוצים|לקוחות|happy customers|customers'),
)
# The number must stand alone: "14:00 ביקורות" (hours, then the word) is not "00 reviews" -- the golden fixture caught it.
_AGGREGATE = re.compile(r'(?<![\d:.,\-–])(\d+(?:[.,]\d+)?)\s*\+?\s*(' + '|'.join(p for _, p in _COUNT_TYPES) + r')', re.I)
_RATING_FIRST = re.compile(r'(?:דירוג|rating)\s*(?:של\s*)?(\d(?:[.,]\d)?)', re.I)


def count_type(noun: str) -> str:
    for kind, pattern in _COUNT_TYPES:
        if re.fullmatch(pattern, noun.strip(), re.I):
            return kind
    return 'count'


def aggregate_key(m) -> tuple[str, str]:
    """(fact type, value): ('reviewCount', '50'), ('rating', '4.9')."""
    return count_type(m.group(2)), m.group(1).replace(',', '.')


def count_facts(text: str) -> list[tuple[str, str, str]]:
    out = [(*aggregate_key(m), m.group(0)) for m in _AGGREGATE.finditer(text or '')]
    out += [('rating', m.group(1).replace(',', '.'), m.group(0)) for m in _RATING_FIRST.finditer(text or '')]
    return out


def decode_entities(text: str) -> str:
    """Every HTML entity (named, decimal, hex) to its character; non-breaking and other invisible spaces to a space."""
    import html
    return _INVISIBLE.sub(' ', html.unescape(text or ''))


def norm_quote(text: str) -> str:
    """Comparison form of a review quote: no punctuation, single spaces, final letters folded."""
    t = unicodedata.normalize('NFC', decode_entities(text))
    t = _HEBREW_MARKS.sub('', t)
    t = re.sub(r'[^\w\s\u0590-\u05FF]', ' ', t)
    return re.sub(r'\s+', ' ', t).strip().lower().translate(_FINALS)


def page_phones(page_text: str) -> tuple[set[str], list[str]]:
    """(E.164 numbers the page shows, spans that looked like phones but did not parse: AMBIGUOUS, SERVICE, ...).

    Only parsed numbers are compared with the canon. A business that prints "1234567" with no prefix is AMBIGUOUS and
    must not block (Michael: blocking on that is exactly the waste we documented); it is reported, not enforced."""
    ok, odd = set(), []
    text, pos = page_text or '', 0
    while True:
        m = _PHONE.search(text, pos)
        if m is None:
            break
        pos = m.end()
        parsed = parse_phone(m.group(0))
        if not parsed.ok:
            # #335 (2026-11-13): a time just before a phone ("13:00    04-9999999") was read as one number that does
            # not parse, and the phone escaped the truth gate. Try what follows each gap inside the span.
            for gap in re.finditer(r'\s+', m.group(0)):
                tail = parse_phone(m.group(0)[gap.end():])
                if tail.ok:
                    parsed = tail
                    break
        if not parsed.ok:
            # Warehouse 145 (rehearsal 46164574906, 2026-11-28): "03-5551234 03" -- a landline followed by a number that is
            # not part of it -- was one span of 13 digits (LONG), and the span's own landline was never tried. Try what
            # comes BEFORE each gap too, longest head first.
            for gap in reversed(list(re.finditer(r'\s+', m.group(0)))):
                head = parse_phone(m.group(0)[:gap.start()])
                if head.ok:
                    parsed = head
                    # review of #719 (S3): what follows the head is a number of its own ("03-5551234 04-5551234"); it is
                    # scanned again from the gap, so a second phone right after a real one is parsed or reported.
                    pos = m.start() + gap.end()
                    break
        if parsed.ok:
            ok.add(parsed.e164)
        elif parsed.reason in ('AMBIGUOUS', 'LONG', 'BAD_PREFIX'):
            odd.append(f'{m.group(0).strip()} ({parsed.reason})')
    # Warehouse 145: "5551234" beside "03-5551234" is the subscriber part of a number that parsed, not a second, unknown
    # number. A span whose digits are the tail of a parsed number is not reported.
    shown_national = [e[4:] for e in ok]
    odd = [o for o in odd
           if not any(len(d) >= 7 and n.endswith(d) for d in [re.sub(r'\D', '', fold_digits(o.split(' (')[0]))] for n in shown_national)]
    return ok, odd


def page_dummy_phones(page_text: str) -> list[str]:
    """Spans of the page that are a template's sample number ("054-0000000", "tel:+972500000000"): parse_phone calls
    them DUMMY, so page_phones skips them, and a page that shows one must still be blocked as an invented contact (the
    customer's canon never holds a DUMMY number: build_canon records only parsed ones, and slot_needs asks for the real
    value)."""
    return list(dict.fromkeys(hit for hit in (sample_phone_in(m.group(0)) for m in _PHONE.finditer(page_text or ''))
                              if hit))


def validate_canon(canon: Canon, request_text: str) -> list[dict]:
    """Michael's validator, first version: every brief fact must still be in the request; phones must parse."""
    issues = []
    seen = set()
    for f in canon.facts:
        if not f.source_ref:
            issues.append({'code': 'FACT_NO_SOURCE', 'fatal': True, 'at': f.key})
        if f.source == 'brief' and f.source_ref and f.source_ref not in decode_entities(request_text):
            issues.append({'code': 'FACT_NOT_IN_BRIEF', 'fatal': True, 'at': f.source_ref})
        if f.key == 'phone' and not f.value.startswith('+972'):
            issues.append({'code': 'PHONE_UNPARSEABLE', 'fatal': True, 'at': f.source_ref})
        k = (f.key, f.value)
        if k in seen:
            issues.append({'code': 'FACT_DUPLICATE', 'fatal': True, 'at': f'{f.key}:{f.value}'})
        seen.add(k)
    return issues


# ---- the canon on the approval screen (Michael 2026-11-10 condition 2) ----
_LABELS = {'he': {'phone': 'טלפון', 'address': 'כתובת', 'email': 'מייל', 'hours': 'שעות', 'name': 'שם'},
           'en': {'phone': 'phone', 'address': 'address', 'email': 'e-mail', 'hours': 'hours', 'name': 'name'}}
_TEXT = {
    'he': {'facts': 'פרטי העסק שיופיעו באתר (מתוך מה שכתבתם): {facts}.',
           'incomplete': 'אזהרה: לא כתבתם {missing}. בלי זה הם לא יופיעו באתר (לא נמציא אותם). '
                         'אפשר להוסיף עכשיו בהודעה, או לאשר בלעדיהם.'},
    'en': {'facts': 'Business details that will appear on the site (from what you wrote): {facts}.',
           'incomplete': 'Warning: you did not give {missing}. They will not appear on the site (we never invent them). '
                         'Add them now in a message, or approve without them.'},
}


def canon_view(request_text: str, *, family: str | None = None, lang: str = 'he') -> dict:
    """What the brief approval screen shows: every fact with its source span, approved together with the brief.

    For a business website an empty phone AND address is CANON_INCOMPLETE -- a warning the customer sees, never a
    silent pass (a canon with nothing in it makes the truth gate pass "happily")."""
    lang = lang if lang in _TEXT else 'en'
    canon = build_canon(request_text)
    shown = [f for f in canon.facts if f.key in ('phone', 'address', 'email', 'hours')]
    # the business name the customer declared is shown first (rehearsals 45702506669 / 45702519795: the summary had no
    # name line), as its value: its span is the whole "שם העסק: ..." label
    named = [f for f in canon.facts if f.key == 'name']
    shown = named + shown
    labels = _LABELS.get(lang, _LABELS['en'])

    def said(f):
        return f.value if f.key == 'name' else f.source_ref
    lines = []
    if shown:
        lines.append(_TEXT[lang]['facts'].format(
            facts='; '.join(f'{labels[f.key]}: {said(f)}' for f in shown)))
    # #335 (Michael 2026-11-13): the hours shown are the customer's own hours statements -- every one, a closed day
    # included. The 'hours' fact needs a time range, so "שבת סגור" was missing from the approval screen (production,
    # "מאפייה") while the truth gate already held it as an hours_day fact. One entry per statement, in order.
    stated = list(dict.fromkeys(f.source_ref for f in canon.facts if f.key == 'hours_day'))
    if stated:
        items = [f'{labels[f.key]}: {said(f)}' for f in shown if f.key != 'hours']
        items.append(f"{labels['hours']}: " + ', '.join(stated))
        lines[:1 if shown else 0] = [_TEXT[lang]['facts'].format(facts='; '.join(items))]
    status = 'OK'
    if family in (None, 'website', 'landing', 'content') and not (canon.values('phone') or canon.values('address')):
        status = 'CANON_INCOMPLETE'
        missing = f"{labels['phone']} {'או' if lang == 'he' else 'or'} {labels['address']}"
        lines.append(_TEXT[lang]['incomplete'].format(missing=missing))
    return {'status': status, 'hash': canon.hash, 'facts': [f.to_dict() for f in shown], 'lines': lines,
            'issues': validate_canon(canon, request_text)}


# ---- #335 part 2 (c), Michael 2026-11-13: a fact the PAGE NEEDS and the customer did not give ----------------------
# The customer asked for something that shows a fact -- a call / WhatsApp button needs a phone, an opening-hours
# section needs hours -- and the fact is missing. Gate 1 asks once (with the approval checkbox, as CANON_INCOMPLETE);
# approving without it omits that part of the page (requirements_text says so), never invents it.
_NEEDS = {
    'phone': re.compile(r'התקשרו|להתקשר|לחייג|מחייג|חיוג|וואטסאפ|ווטסאפ|whats\s*app|call\s+(?:us|button|now)|'
                        r'click[- ]to[- ]call', re.I),
    'hours': re.compile(r'שעות\s+(?:ה)?(?:פתיחה|פעילות)|opening\s+hours|business\s+hours', re.I),
}
NEED_KEYS = ('phone', 'hours', 'address')            # the order needs are asked and listed in
_PROVIDES = {'phone': ('phone',), 'hours': ('hours', 'hours_day'), 'address': ('address',)}
OMIT = {'phone': 'phone -- show no call or WhatsApp button and no phone number anywhere',
        'hours': 'opening hours -- leave out the opening-hours section and any day or time',
        'address': 'address -- show no street address and no map or navigation link to one'}
_NETWORK_NAMES = {'he': {'instagram': 'אינסטגרם', 'facebook': 'פייסבוק', 'tiktok': 'טיקטוק', 'twitter': 'טוויטר'},
                  'en': {'instagram': 'instagram', 'facebook': 'facebook', 'tiktok': 'tiktok', 'twitter': 'twitter'}}
_NEEDED_TEXT = {
    'he': {'needed': 'ביקשתם {what}, אבל לא כתבתם {fact}. מה {fact}? אפשר לכתוב בהודעה, או לאשר בנייה בלעדיו — '
                     'ואז {omit} (לא נמציא).',
           'slot': 'במקום {fact} כתבתם {slot}, וזו דוגמה מתבנית ולא הערך שלכם. מה {fact}? אפשר לכתוב בהודעה, או לאשר '
                   'בנייה בלעדיו — ואז {omit} (לא נמציא).',
           'slot_real': 'את {fact} כתבתם בסוגריים מרובעים: {slot}. ערך בסוגריים לא נרשם אצלנו כעובדה. אם זה {fact} שלכם, '
                        'כתבו אותו שוב בלי סוגריים; אפשר גם לאשר בנייה בלעדיו — ואז {omit} (לא נמציא).',
           'handles': 'לא נציג באתר את הדוגמה {slots} (היא מתבנית, לא שלכם). כדי להציג את הפרופיל שלכם כתבו: '
                      '{examples} (או הדביקו את הקישור לפרופיל).',
           'handles_many': 'לא נציג באתר את הדוגמאות {slots} (הן מתבנית, לא שלכם). כדי להציג את הפרופילים שלכם כתבו, '
                           'בשורה לכל רשת: {examples} (או הדביקו את הקישור לפרופיל).',
           'handle_given': 'רשמנו את התשובה שלכם: {handle} ({network}) במקום הדוגמה {sample}.',
           'waived': 'אישרתם לבנות בלי {fact}: {omit}.',
           'what': {'phone': 'כפתור חיוג או וואטסאפ', 'hours': 'אזור שעות פתיחה', 'address': 'כתובת באתר'},
           'fact': {'phone': 'מספר הטלפון', 'hours': 'שעות הפתיחה', 'address': 'הכתובת'},
           'omit': {'phone': 'הכפתור והמספר לא יופיעו', 'hours': 'אזור השעות יושמט', 'address': 'הכתובת לא תופיע'}},
    'en': {'needed': 'You asked for {what}, but did not give {fact}. What is it? Send it in a message, or approve '
                     'building without it -- then {omit} (we never invent it).',
           'slot': 'For {fact} you wrote {slot}, a template\'s sample and not your own value. What is it? Send it in a '
                   'message, or approve building without it -- then {omit} (we never invent it).',
           'slot_real': 'You wrote {fact} in square brackets: {slot}. A value in brackets is not recorded as a fact. If it is '
                        'yours, send it again without the brackets; or approve building without it -- then {omit} (we '
                        'never invent it).',
           'handles': "We won't show the sample {slots} (it is a template's, not yours). To show your handle, write: "
                      "{examples} (or paste the profile link).",
           'handles_many': "We won't show the samples {slots} (they are a template's, not yours). To show your handles, write "
                           "one line per network: {examples} (or paste the profile link).",
           'handle_given': 'We recorded your answer: {handle} ({network}) in place of the sample {sample}.',
           'waived': 'You approved building without {fact}: {omit}.',
           'what': {'phone': 'a call or WhatsApp button', 'hours': 'an opening-hours section', 'address': 'an address'},
           'fact': {'phone': 'the phone number', 'hours': 'the opening hours', 'address': 'the address'},
           'omit': {'phone': 'the button and the number are left out', 'hours': 'the hours section is left out',
                    'address': 'the address is left out'}},
}
# The approved brief's line for template handles (handle_slots): the generator never shows a template's sample as a link.
HANDLE_SLOTS_LINE = ('Template samples the customer left unfilled (not their values; show no link or handle for them, '
                     'never these as written): ')


def needs_in(text: str) -> list[str]:
    """Which facts a customer text makes the page need (a call button -> phone, an hours section -> hours, a template
    slot left for a phone or an address -> that fact)."""
    slots = slot_needs(text)
    return [k for k in NEED_KEYS if (k in _NEEDS and _NEEDS[k].search(text or '')) or k in slots]


def missing_needed(customer_text: str, canon: 'Canon', needs=()) -> list[str]:
    """The facts the customer's own words need on the page but never gave (order: NEED_KEYS). `needs`: needs
    read from EVERY customer message (brief.assets.facts.needs) -- production 2026-11-13, the cafe: the request said
    'כפתור הזמנת שולחן' and only a later message said it dials a number."""
    own = needs_in(customer_text)
    return [k for k in NEED_KEYS
            if (k in needs or k in own) and not any(canon.values(f) for f in _PROVIDES[k])]


def gate_view(request_text: str, *, customer_text: str, family: str | None = None, lang: str = 'he',
              needs=(), waived=()) -> dict:
    """canon_view plus one question per missing needed fact the customer has NOT waived. Such a fact makes the canon
    CANON_INCOMPLETE: approving needs the explicit box, and ticking it records the waiver (brief.assets.facts.waived).
    A waived fact is shown as what it is: approved without it, that part is left out."""
    view = canon_view(request_text, family=family, lang=lang)
    missing = missing_needed(customer_text, build_canon(request_text), needs)
    open_ = [k for k in missing if k not in waived]
    t = _NEEDED_TEXT['he' if lang == 'he' else 'en']
    slots = slot_needs(customer_text)
    def _slot_key(k):                # a real-looking phone in brackets is not called a template sample (review 2, N-a)
        real = k == 'phone' and k in slots and any(parse_phone(m.group(0)).ok for m in _PHONE.finditer(slots[k]))
        return 'slot_real' if real else 'slot'
    asks = [t[_slot_key(k)].format(slot=slots[k], fact=t['fact'][k], omit=t['omit'][k]) if k in slots else
            t['needed'].format(what=t['what'][k], fact=t['fact'][k], omit=t['omit'][k]) for k in open_]
    handles = handle_slots(customer_text)
    he = lang == 'he'
    names = _NETWORK_NAMES['he' if he else 'en']
    nets = list(dict.fromkeys(net for _, _, net in pending_handle_samples(customer_text)))
    examples = ' | '.join(f"{names.get(net) or ('שם הרשת' if he else 'network name')}: @{'השם_שלכם' if he else 'yours'}" for net in nets)
    view['lines'] = (list(view['lines']) + asks
                     + [t['waived'].format(fact=t['fact'][k], omit=t['omit'][k]) for k in missing if k in waived]
                     + ([t['handles' if len(handles) == 1 else 'handles_many'].format(slots=', '.join(handles), examples=examples)] if handles else [])
                     + [t['handle_given'].format(handle=value or '', network=names.get(net, net or '-'), sample=sample)
                        for sample, (kind, value, net) in handle_answers(customer_text).items()])
    view['missing_needed'] = open_
    view['waived'] = [k for k in missing if k in waived]
    if open_:
        view['status'] = 'CANON_INCOMPLETE'
    return view


# ---- #335 part 2 (d), Michael 2026-11-13: a QA failure only the customer can fix stops the repair rounds ----------
# The page needs a fact (the customer asked for a call button / an hours section), the customer never gave it and did
# not approve building without it (a spec that did not pass gate 1's question: an older spec, a change request), and
# QA blocks the page for inventing it. A repair can only invent again or drop what was asked: stop and ask.
_INVENTED = {'phone': 'contact details not in the approved request (invented): +',
             'hours': 'opening hours the customer never gave (invented)'}
_INVENTED_PHONE = re.compile(r'contact details not in the approved request \(invented\): [+\d]')
MISSING_PREFIX = 'Missing from the customer (NOT approved without it; ask the customer, never invent it): '


def needs_customer_input(messages, prompt: str) -> list[str]:
    """The facts (phone, hours) a failing QA check needs from the customer. Read from the build prompt itself: the
    approved spec lists them on its MISSING_PREFIX line (needed, not given, NOT waived -- discovery.requirements_text),
    and the failure is the truth gate refusing an invented one. A waived fact is on the omit line instead and is
    repaired (removed) as usual."""
    text = ' '.join(str(m) for m in messages or ())
    # The line is MISSING_PREFIX + '; '.join(keys) + '.'. It is read up to its own full stop, not by line: the worker
    # builds from the contract prompt, whose line breaks ProductArchitect.compile collapsed (production 2026-11-16).
    # The LAST occurrence is the server-generated one (the approved brief is appended after the customer's text).
    prompt = prompt or ''
    at = prompt.rfind(MISSING_PREFIX)
    line = prompt[at + len(MISSING_PREFIX):].split('.', 1)[0] if at >= 0 else ''
    listed = [k for k in _INVENTED if re.search(rf'(?<![a-z]){k}(?![a-z])', line)]
    # a phone finding lists the numbers first: "...(invented): +972..." for a number the page shows as a link, or
    # "...(invented): 054-0000000" for a sample number a visitor reads (review 3 of #647); an address finding starts with a street word
    return [k for k in listed if (_INVENTED_PHONE.search(text) if k == 'phone' else _INVENTED[k] in text)]


# ---- the facts the page must show, told to the generator BEFORE it writes (2026-11-17) ----------------------------
# Three calibration builds of four (butcher, cafe, fitness trainer, butcher again) paid a repair round for the same
# blocking review finding: "facts the customer gave are missing from the page: address ...". The review checks the
# page against this canon; the generator had never been told which facts the canon holds. One source: the canon.
FACTS_REQUIREMENT = 'CUSTOMER-FACTS'
_SHOWN_KEYS = ('phone', 'email', 'address')


def facts_to_show(request_text: str) -> list[tuple[str, str]]:
    """[(key, the customer's own words)] of every phone, e-mail, address and hours statement in the request, in the
    order written, each once. Empty when the request states none."""
    canon = build_canon(request_text)
    out: list[tuple[str, str]] = []
    for f in canon.facts:
        key = 'hours' if f.key in ('hours', 'hours_day') else f.key
        if key in _SHOWN_KEYS + ('hours',) and (key, f.source_ref) not in out:
            out.append((key, f.source_ref))
    return out


def with_facts(spec, facts: list[tuple[str, str]]):
    """The spec with one mandatory requirement: the page shows each fact as the customer wrote it. Its acceptance
    criterion is checkable over HTTP (the served page contains each value). Added once; no facts, no change."""
    from .product_spec import ProductSpec
    data = spec.to_dict()
    if not facts or any(r['id'] == FACTS_REQUIREMENT for r in data['requirements']):
        return spec
    listed = '; '.join(f'{k}: "{v}"' for k, v in facts)
    data['requirements'].append({
        'id': FACTS_REQUIREMENT, 'kind': 'functional', 'mandatory': True,
        'text': ('The home page shows every business fact the customer gave, exactly as written, visible on the page '
                 '(not only in a link or a tooltip): ' + listed + '. Never another or an additional value.')})
    checkable = [v for k, v in facts if k in _SHOWN_KEYS]
    data['acceptance'].append({
        'id': FACTS_REQUIREMENT, 'requirement_id': FACTS_REQUIREMENT,
        'text': ('GET / returns 200 and its HTML text contains ' + ', '.join(f'"{v}"' for v in checkable)
                 if checkable else 'GET / returns 200 and its HTML text shows the opening hours as given: ' + listed)})
    return ProductSpec.from_dict(data)


class FactsArchitect:
    """Wraps the engine's architect: every spec it returns carries the customer's facts as a mandatory requirement."""

    def __init__(self, inner, facts):
        self._inner, self.facts = inner, list(facts)

    def __getattr__(self, item):
        return getattr(self._inner, item)

    def create_spec(self, prompt, *args, **kwargs):
        return with_facts(self._inner.create_spec(prompt, *args, **kwargs), self.facts)


def install_facts(engine, prompt: str) -> list[tuple[str, str]]:
    """Give the generator the facts the review will check. Returns them; logs when there is no architect to carry
    them (said, never assumed)."""
    import logging
    facts = facts_to_show(prompt)
    if not facts:
        return facts
    core = getattr(engine, 'core', engine)
    carried = False
    for holder in (core, engine):
        architect = getattr(holder, 'architect', None)
        if architect is not None and not isinstance(architect, FactsArchitect):
            holder.architect = FactsArchitect(architect, facts)
        carried = carried or isinstance(getattr(holder, 'architect', None), FactsArchitect)
    if not carried:
        logging.getLogger(__name__).warning('FACTS_NOT_CARRIED %d fact(s): the engine has no architect', len(facts))
    return facts
