"""The customer's own pictures, each at the place the customer named (the owner, 2026-12-28).

A PLACE is any named part of THIS site: a section or a category, a card or a row, a page, a post or an album, a person,
a project, a branch. Which places exist is read from the customer's own brief before the build and from the site's own
pages after it (own_pictures_page.page_places). No list of business types, trades or goods lives here.

UNDERSTANDING BELONGS TO THE MODEL; CODE ONLY VERIFIES. Code alone decides only when the message, apart from the
picture, is nothing but the exact full name of one place (or the customer clicked a listed choice). Everything else goes
to one small call of the conversation's model, which answers for EACH picture (a place of the real list, a new place,
not a placement, or unsure) with the customer's own words, and quotes what else the message asks. Code then checks what
can be checked: the place exists, every picture is answered once, the quote is whole words of the message and belongs to
one place, order words ("the first", "picture 2") are respected, nothing is placed out of a refusal. Unsure or a failed
check is one question; no model is a question. Never a guess.

This module is the words side: the flag, the places a brief holds, that reading and its checks, and the brief's record.

OMNI_OWN_PICTURES = off (default) | owner. `owner`: the owner's own account only (pricing.owner_account). Any other
value raises.
"""
from __future__ import annotations

import contextvars
import json
import logging
import os
import re
import time
import unicodedata

_LOG = logging.getLogger(__name__)
FLAG = 'OMNI_OWN_PICTURES'
MODES = ('off', 'owner')
MAX_PICTURES = 20
MAX_NAME = 80
ASSET_KEY = 'place_pictures'                  # brief.assets: the pictures that have their place
PENDING_KEY = 'place_pictures_pending'        # brief.assets: the one question that is open
PROMPT_VERSION = 'own-pictures/5'
READ_MAX = 12000                              # the change route's longest message: read whole, else asked, never cut
RETRIES = 10                                  # how many times one message is sent again after calls that failed
TURN_SECONDS = 115.0                          # one chat turn, reading and reply; the screen gives up at 125 s (app.js)
SHOWN = 40                                    # choices listed in a question; the rest are counted and can be typed
UNDER = ' › '                                 # one name in two places: "parent › name"


def mode(env=None) -> str:
    raw = (os.environ if env is None else env).get(FLAG, '') or ''
    value = raw.strip().lower() or 'off'
    if value not in MODES:
        raise ValueError(f'{FLAG}={raw!r} is not one of {MODES}')
    return value


def screen(account_id) -> dict:
    """What GET /api/v28/me adds: nothing at all when the flag is off for this account."""
    return {'own_pictures': True} if enabled(account_id) else {}


def enabled(account_id, env=None) -> bool:
    """The account is checked FIRST: the flag is read only for the owner, so a typo in it can fail only his request."""
    from .pricing import owner_account
    return owner_account(account_id) and mode(env) == 'owner'


# ---------------------------------------------------------------------------------------------- one turn, one deadline
_ENDS: contextvars.ContextVar = contextvars.ContextVar('own_pictures_turn_ends', default=None)
_now = time.monotonic


def turn_begins() -> None:
    _ENDS.set(_now() + TURN_SECONDS)


def turn_unbounded() -> None:
    _ENDS.set(None)


def reading_seconds() -> float:
    """What the reading may wait: what is left after keeping the reply's own wait."""
    from .intake import model_led as ML
    ends = _ENDS.get()
    return ML.LED_TURN_WAIT_SECONDS if ends is None else max(0.0, ends - _now() - ML.LED_TURN_WAIT_SECONDS)


def reply_seconds(normal: float) -> float:
    """The reply's wait, never past the turn's end. A turn with no reading keeps its own."""
    ends = _ENDS.get()
    return normal if ends is None else max(0.0, min(normal, ends - _now()))


# ---------------------------------------------------------------------------------------------- words
_FINALS = str.maketrans('ךםןףץأإآةى', 'כמנפצاااهي')
_WORD = re.compile(r'[^\W_]+')
_HE_PREFIX = 'והבלמשכ'


def words(text: str) -> list[str]:
    """Lower case, no niqqud or tashkeel, no geresh, Hebrew final letters and Arabic alef/ta forms folded."""
    t = unicodedata.normalize('NFKD', str(text or ''))
    t = ''.join(c for c in t if not unicodedata.combining(c) and c not in '\u05f3\u05f4\'"`\u2019')
    t = unicodedata.normalize('NFKC', t).casefold().translate(_FINALS)
    return _WORD.findall(t)


def _variants(w: str) -> set[str]:
    out = {w}
    if re.match('[א-ת]', w):
        cur = w
        for _ in range(2):
            if len(cur) > 2 and cur[0] in _HE_PREFIX:
                cur = cur[1:]
                out.add(cur)
    elif w.startswith(('ال', 'لل', 'بال', 'وال')) and len(w) > 4:
        out.add(w[2:] if w.startswith('لل') else w[w.index('ل') + 1:])
    elif len(w) > 3 and w[0] in 'لبو' and re.match('[\u0621-\u064a]', w):
        out.add(w[1:])
    elif len(w) > 3 and w.endswith('s') and w.isascii():
        out.add(w[:-1])
    return out


def key(name: str) -> str:
    return ' '.join(words(name))


def leaf(name: str) -> str:
    return name.split(UNDER)[-1]


def same_name(a: str, b: str) -> bool:
    """One name under two spellings: the same words, a Hebrew prefix or an article apart. No typos are forgiven."""
    x, y = words(a), words(b)
    return bool(x) and len(x) == len(y) and all(_variants(w) & _variants(v) for w, v in zip(x, y))


def _span(needle: str, hay: list[str], *, loose: bool = False) -> int | None:
    """Where the words of `needle` stand, whole and in order, in the message's words; None when they do not."""
    want = words(needle)
    for i in range(len(hay) - len(want) + 1 if want else 0):
        if all(w == h or loose and _variants(w) & _variants(h) for w, h in zip(want, hay[i:i + len(want)])):
            return i
    return None


# ---------------------------------------------------------------------------------------------- the brief's places
_HEADED = re.compile(r'(?:^|(?<=[.!?\n;]))\s*([^\n:.!?;,]{2,40}):[ \t]*([^\n.!?;:]{2,400})')
_BULLET = re.compile(r'^\s*(?:[-•*]|\d{1,2}[.)])\s+(.{2,60}?)\s*$', re.M)
_QUOTED = re.compile(r'["״“]([^"״“”\n]{2,40})["״”]')
_JOINED = re.compile(r'\s+(?:and\s+|ו(?=[א-ת]{3})|و(?=[\u0621-\u064a]{3}))')


def _entry(text: str) -> str:
    text = ' '.join(text.split()).strip(' -–—.,:')
    text = re.sub(r'\s*\d[\d,.]*\s*(?:₪|ש"ח|ש״ח|\$|€|£|NIS|ILS|USD|EUR)?\s*$', '', text).strip(' -–—')
    if not (2 <= len(text) <= MAX_NAME) or len(text.split()) > 6 or re.search(r'\d{3}|@|https?:', text):
        return ''
    return text


def brief_places(text: str) -> list[dict]:
    """The places the customer's own words hold: the names beside their prices, the entries of a list they wrote after
    a heading ("...: a, b, c") or as bullets, and names they put in quotes."""
    from .site_content import facts as Fx
    out: dict[str, dict] = {}

    def add(name: str, within: tuple = ()) -> None:
        name = _entry(name)
        if not (name and key(name)) or _HERO_WORDS.search(name):
            return
        there = out.get(key(name))
        if there is None:
            out[key(name)] = {'name': name, 'within': within}
        elif within and there['within'] and key(within[0]) != key(there['within'][0]):
            # one name under two headings: each is named with its parent
            for parent in (there['within'][0], within[0]):
                full = f'{parent}{UNDER}{name}'
                out.setdefault(key(full), {'name': full, 'within': (parent,)})
            there['twice'] = True
    for p in Fx._prices(text or '')[0]:
        add(p['label'])
    for m in _HEADED.finditer(text or ''):
        heading, body = m.group(1), m.group(2)
        parts = [x for x in re.split(r'\s*[,،|]\s*', body) if x.strip()]
        if len(parts) < 2:
            parts = _JOINED.split(body)
            if len(parts) < 2:
                continue
        else:
            parts = parts[:-1] + _JOINED.split(parts[-1])
        head = _entry(heading)
        add(heading)
        for part in parts:
            add(part, (head,) if head else ())
    for rx in (_BULLET, _QUOTED):
        for m in rx.finditer(text or ''):
            add(m.group(1))
    return [p for p in out.values() if not p.get('twice')]


# ---------------------------------------------------------------------------------------------- reading a message
_HERO_WORDS = re.compile(r'תמונה (?:ה)?ראשית|התמונה הראשית|\b(?:main|hero) (?:image|picture|photo)\b|الصورة الرئيسية', re.I)
_BACKGROUND = re.compile(r'(?<![א-ת])[בוהל]{0,2}רקע(?![א-ת])|\bbackground\b|خلفية', re.I)
_PICTURE_WORDS = frozenset(words('תמונה התמונה תמונות התמונות צילום picture pictures photo photos image images صورة الصورة صور الصور'))
# a part of the message that forbids is never a placement, whatever was answered
_REFUSALS = frozenset(words('אל לא בלי אסור dont not never without no لا لن ليس بدون'))
_SENTENCE = re.compile(r'[^.,;:!?\n،؛؟]+')
_AND = frozenset(words('and but אבל'))
_KINDS = ('courtesy', 'order', 'other')
POLITE_WORDS = 4                              # the longest piece that can be a greeting or thanks
# the whole message, and nothing else, as the reply to "is it this one?"
_YES = frozenset(('כן', 'נכון', 'בדיוק', 'yes', 'yep', 'yeah', 'نعم', 'ايوه', 'اجل'))
_NO = frozenset(('לא', 'no', 'nope', 'لا', 'كلا'))
# words of a place's name that say nothing by themselves
_SMALL = frozenset(words('a an the of our for to in and של את'))
_TITLES = frozenset(words('עו״ד ד״ר רו״ח פרופ אדריכל אינג Dr Mr Mrs Ms Prof Adv'))
_QUESTION = re.compile(r'[?؟？]')


def _count_words(table: str) -> dict:
    return {w: n for n, line in enumerate(table.split('|'), 1) for w in words(line)}


_ORDINALS = _count_words('ראשונה ראשון first الأولى الأول|שניה שנייה השני והשני second الثانية الثاني|שלישית שלישי third الثالثة الثالث|'
                         'רביעית רביעי fourth الرابعة الرابع|חמישית חמישי fifth الخامسة|שישית שישי sixth السادسة|'
                         'שביעית seventh السابعة|שמינית eighth الثامنة|תשיעית ninth التاسعة|עשירית tenth العاشرة')
_LAST = frozenset(words('אחרונה אחרון האחרונה האחרון last الأخيرة الأخير'))
_FIRSTS = frozenset(words('ראשונות ראשונים הראשונות הראשונים'))
_LASTS = frozenset(words('אחרונות אחרונים האחרונות האחרונים'))
_SEVERAL = _count_words('|שתי שתיים שני two 2|שלוש שלושת שלושה three 3|ארבע ארבעת four 4|חמש חמשת five 5')


def _forms(table, word: str):
    every = _variants(word) | (_variants(word[1:]) if word[:1] == 'و' and len(word) > 3 else set())
    return next((f for f in (word, *sorted(every - {word}, key=len, reverse=True)) if f in table), None)


def _references(tokens: list[str], count: int) -> list[tuple[int, set[int]]]:
    """(position, pictures) for each way these words point at pictures by their order or number."""
    out, i = [], 0
    if count == 1:
        return out                   # one picture: an order word is about something else ("open Sunday first to Thursday")
    while i < len(tokens):
        w, after = tokens[i], tokens[i + 1] if i + 1 < len(tokens) else ''
        many, group = _forms(_SEVERAL, w), None
        if many and _SEVERAL[many] > 1 and (_forms(_FIRSTS, after) or _forms(_LASTS, after)):       # "שתי הראשונות"
            k = _SEVERAL[many]
            group = set(range(1, k + 1)) if _forms(_FIRSTS, after) else set(range(count - k + 1, count + 1))
            step = 2
        elif w in ('first', 'last') and _forms(_SEVERAL, after):                                     # "the last two"
            k = _SEVERAL[_forms(_SEVERAL, after)]
            group = set(range(1, k + 1)) if w == 'first' else set(range(count - k + 1, count + 1))
            step = 2
        elif _forms(_ORDINALS, w) and _ORDINALS[_forms(_ORDINALS, w)] <= count:
            group, step = {_ORDINALS[_forms(_ORDINALS, w)]}, 1
        elif _forms(_LAST, w):
            group, step = {count}, 1
        elif _forms(_PICTURE_WORDS, w) and after.isdigit():                                          # "picture 2", "תמונה 1-3"
            end = i + 2
            while end < len(tokens) and tokens[end].isdigit():
                end += 1
            numbers = [int(x) for x in tokens[i + 1:end]]
            group = set(range(numbers[0], numbers[-1] + 1)) if len(numbers) == 2 else set(numbers)
            step = end - i
        elif w.isdigit() and i == 0 and len(tokens) > 1:                                             # "2: shoes", "1-2 …"
            end = 1
            while end < len(tokens) - 1 and tokens[end].isdigit():
                end += 1
            numbers = [int(x) for x in tokens[:end]]
            group = set(range(numbers[0], numbers[-1] + 1)) if len(numbers) == 2 else set(numbers)
            step = end
        else:
            step = 1
        if group:
            out.append((i, {n for n in group if 1 <= n <= count}))
        i += step
    return out


def _conjunction(word: str) -> bool:
    return word in _AND or len(word) > 2 and word[0] in 'וو'


def _uncovered(message: str, quotes: list[str]) -> bool:
    """A word of the message that no quote holds. Each quote accounts for one place where it stands."""
    hay = words(message)
    left = set(range(len(hay)))
    for quote in quotes:
        want = words(quote)
        for i in range(len(hay) - len(want) + 1 if want else 0):
            if hay[i:i + len(want)] == want and left & set(range(i, i + len(want))):
                left -= set(range(i, i + len(want)))
                break
    return bool(left)


def clauses(message: str, count: int) -> list[dict]:
    """The message cut where the customer's own punctuation cuts it, and where one sentence points at several pictures:
    {'tokens', 'at' (its place among all the words), 'pictures' (pointed at by order or number; empty when none)}."""
    out, at = [], 0
    for m in _SENTENCE.finditer(message):
        tokens = words(m[0])
        refs = _references(tokens, count)
        cuts = [0]
        if len(refs) > 1:                                  # "the first to X and the second to Y"
            cuts += [i for i, w in enumerate(tokens) if i > refs[0][0] and _conjunction(w)]
        for a, b in zip(cuts, [*cuts[1:], len(tokens)]):
            inside = set().union(*[g for i, g in refs if a <= i < b]) if refs else set()
            if out and a > 0 and not inside:
                out[-1]['tokens'] += tokens[a:b]           # a piece that points at nothing stays with the one before
            elif tokens[a:b]:
                out.append({'tokens': tokens[a:b], 'at': at + a, 'pictures': inside})
        at += len(tokens)
    return out


SYSTEM = (
    "A customer of a website builder uploaded PICTURES, numbered 1..n in the order attached, and wrote MESSAGE. PLACES is "
    "the list of the places that really exist on THIS customer's site. Answer with JSON only: {\"pictures\": [one entry "
    "for EACH picture number: {\"n\": number, \"answer\": \"place\" | \"new\" | \"none\" | \"unsure\", \"place\": <number "
    "in PLACES when answer is place>, \"new_name\": <when answer is new: the new place's title copied EXACTLY from MESSAGE, "
    "without words about the picture>, \"candidates\": [when unsure between places: their numbers], \"quote\": <the words "
    "about this picture copied exactly from MESSAGE>, \"mode\": \"picture\" or \"background\", \"action\": \"replace\" (the customer asks for this picture to take the place of "
    "one that is there) or \"add\" (to add it beside), left out when they ask neither, \"action_quote\": the words that ask it, "
    "copied exactly}], \"outside\": [every "
    "other part of MESSAGE, each as {\"quote\": copied exactly, \"kind\": \"courtesy\" (a greeting, thanks, please) | "
    "\"order\" (asks for something to be done) | \"other\"}; with the pictures' quotes they hold every word of MESSAGE; "
    "[] when there is nothing else], \"cancel\": true only when the customer says not to use the pictures at all}. place: the customer says this "
    "picture belongs there (by meaning, another language or a spelling mistake). new: they ask for a place that is not in "
    "PLACES. none: they do not say where to put it -- a question, a refusal, a complaint, a reference to the picture as an "
    "example, a logo or the main picture. unsure: two places fit, or none does and they did not ask for a new one. A "
    "different product, country or person that only shares a word with a place is unsure (coffee machines are not washing "
    "machines). An order about the place itself (its title overlaps, use these colours for it, delete something there and "
    "put this instead) is none, or goes in outside as an order. ASKED, when given, is the one place the customer was asked "
    "to confirm: agreement in any words is place with that number. Never guess. Do not judge what a picture shows.")


FILES_SYSTEM = (
    " The customer also has FILES (their own PDF and video, numbered; on_site says whether the site shows it now). Add "
    "\"files\": [one entry for EACH file number: {\"file\": number, \"action\": \"place\" | \"remove\" | \"none\" | \"unsure\", "
    "\"quote\": the words of MESSAGE that ask this, copied exactly}]. place: MESSAGE asks to put this file in the site or "
    "show it. remove: asks to take it off the site or delete it. none: MESSAGE asks nothing of this file (quote \"\"); a "
    "question about it, or other work near it, is none and goes in outside. unsure: a refusal about it, moving it or "
    "changing what is in it, or you cannot tell which file is meant. Words quoted for a file are not repeated in outside; "
    "PICTURES may be 0, then \"pictures\" is [].")
_FILE_ACTIONS = ('place', 'remove', 'none', 'unsure')


def _files_read(answers, count: int, message: str, parts: list[dict], asking: bool) -> list[dict] | None:
    """The model's word on each file, verified; None when it cannot be used."""
    if not (isinstance(answers, list) and all(isinstance(a, dict) and type(a.get('file')) is int
                                              and a.get('action') in _FILE_ACTIONS for a in answers)
            and sorted(a['file'] for a in answers) == list(range(1, count + 1))):
        return None
    hay, out = words(message), []
    for a in sorted(answers, key=lambda a: a['file']):
        action, quote = a['action'], a.get('quote')
        if action in ('place', 'remove'):
            said = _span(quote, hay) if isinstance(quote, str) else None
            end = said + len(words(quote)) if said is not None else 0
            mine = [c for c in parts if said is not None and c['at'] < end and said < c['at'] + len(c['tokens'])]
            # words that are not there, a question, or a sentence that forbids: asked, never done
            if said is None or asking or any(w in _REFUSALS or w[:1] in 'וש' and w[1:] in _REFUSALS
                                             for c in mine for w in c['tokens']):
                action = 'unsure'
        out.append({'file': a['file'], 'action': action, 'quote': quote if isinstance(quote, str) else ''})
    return out


def _only(places: list[dict], chosen: dict, quote: str) -> bool:
    """Whether no other place could be meant by these words; a title before a name says nothing about which."""
    said = ' '.join(w for w in words(quote) if w not in _TITLES)
    return [p['name'] for p in places if _said(p, said) != 'nothing'] == [chosen['name']]


def _said(place: dict, quote: str) -> str:
    """How much of the place's name the quote holds: 'whole' (the name, one of its other names, or one half of
    "X and Y"), 'part' or 'nothing'. It reads no meaning: it only says when to ask."""
    hay = set().union(*[_variants(w) for w in words(quote)])

    def held(ws) -> list[bool]:
        return [bool(_variants(w) & hay) for w in ws if w not in _SMALL]
    shared = False
    for name in (leaf(place['name']), *place.get('aliases', ())):
        for half in (name, *re.split(r'\s*[&/+,]\s*|\s+(?:and\s+|ו(?=[א-ת]{3})|و(?=[\u0621-\u064a]{3}))', name)):
            found = held(words(half))
            if found and all(found):
                return 'whole'
            shared = shared or any(found)
    return 'part' if shared else 'nothing'


def _polite(quote: str, places: list[dict]) -> bool:
    """Whether a piece the model calls courtesy may really be nothing more: short, no number, no place of the site."""
    hay = words(quote)
    return len(hay) <= POLITE_WORDS and not any(c.isdigit() for c in quote) and all(
        _span(name, hay, loose=True) is None for p in places for name in (leaf(p['name']), *p.get('aliases', ())))


def _payload(message: str, count: int, places: list[dict], *, open_question: bool = False, asked: str | None = None,
             files: list[dict] | None = None) -> str:
    return json.dumps({**{'ASKED': n for n, p in enumerate(places, 1) if p['name'] == asked},
                       'MESSAGE': message, 'PICTURES': count,
                       **({'FILES': [{'n': i, 'kind': f['kind'], 'name': f['name'], 'on_site': f['on_site'],
                                      **({'place': f['place']} if f['place'] else {})} for i, f in enumerate(files, 1)]}
                          if files else {}),
                       **({'ANSWERING': 'the customer was asked where these pictures go; MESSAGE may be the answer'}
                          if open_question else {}),
                       'PLACES': [{'n': i, 'name': leaf(p['name']), **({'under': p['within'][0]} if p.get('within') else {})}
                                  for i, p in enumerate(places, 1)]}, ensure_ascii=False)


def _checked(entry: dict, n: int, message: str, hay: list[str], parts: list[dict], places: list[dict],
             asked: str | None = None) -> dict | None:
    """The place this picture's answer names, only as far as it can be verified; None is 'ask'."""
    quote = entry.get('quote')
    at = _span(quote, hay) if isinstance(quote, str) else None
    if at is None:
        return None
    end = at + len(words(quote))
    mine = [c for c in parts if c['at'] < end and at < c['at'] + len(c['tokens'])]
    if any(w in _REFUSALS or w[:1] in 'וש' and w[1:] in _REFUSALS for c in mine for w in c['tokens']):
        return None
    pointed = [c['pictures'] for c in parts if c['pictures']]
    if pointed and len(mine) > 1 and len({frozenset(c['pictures']) for c in mine}) > 1:
        return None
    if any(c['pictures'] and n not in c['pictures'] for c in mine) \
            or (not any(c['pictures'] for c in mine) and any(n in p for p in pointed)):
        return None
    if entry.get('answer') == 'place':
        i = entry.get('place')
        if type(i) is not int or not 1 <= i <= len(places):
            return None
        chosen = places[i - 1]['name']
        family = {key(chosen), *(key(a) for a in places[i - 1].get('within', ()))}
        others = [p['name'] for p in places
                  if key(p['name']) not in family and _span(leaf(p['name']), words(leaf(chosen)), loose=True) is None]
        if any(_span(leaf(o), words(quote), loose=True) is not None for o in others):
            return None                                   # the words name another place
        twins = [p for p in places if p['name'] != chosen and key(leaf(p['name'])) == key(leaf(chosen))]
        if twins and UNDER in chosen and _span(chosen.split(UNDER)[0], hay, loose=True) is None:
            return None                                   # one name in two places: the parent decides
        held = 'whole' if chosen == asked else _said(places[i - 1], quote)    # confirming what was asked needs no name
        if held == 'part' and not _only(places, places[i - 1], quote):
            return None                                   # only a part of the name, and it fits others too: asked
        if held != 'whole':
            return {'confirm': places[i - 1]}             # the name was not written, one place fits: "is it this one?"
        return {'place': chosen, 'new': False}
    new = entry.get('new_name')
    if not (isinstance(new, str) and key(new) and len(new.strip()) <= MAX_NAME and _span(new, hay, loose=True) is not None):
        return None
    if _PICTURE_WORDS & set(words(new)) or any(same_name(new, p['name']) for p in places):
        return None
    return {'place': new.strip(), 'new': True}


def read_model(raw, message: str, count: int, places: list[dict], asked: str | None = None, files: int = 0) -> dict | None:
    """The model's answer, verified: {'groups', 'unsure': [picture numbers], 'candidates': [places], 'rest': [quotes],
    'cancel'}; None when the answer as a whole cannot be used."""
    if not isinstance(raw, dict):
        return None
    entries, outside = raw.get('pictures'), raw.get('outside')
    if not (isinstance(entries, list) and isinstance(outside, list)
            and all(isinstance(o, dict) and isinstance(o.get('quote'), str) and o.get('kind') in _KINDS for o in outside)
            and all(isinstance(e, dict) and type(e.get('n')) is int for e in entries)
            and sorted(e['n'] for e in entries) == list(range(1, count + 1))):
        return None
    hay, parts = words(message), clauses(message, count)
    asking = bool(_QUESTION.search(message))                # a question is never an order to place
    placed, unsure, candidates, confirms = [], [], [], {}
    for e in sorted(entries, key=lambda e: e['n']):
        if e.get('answer') == 'none':
            continue
        hit = _checked(e, e['n'], message, hay, parts, places, asked) if e.get('answer') in ('place', 'new') else None
        if hit is not None and 'confirm' in hit:
            unsure.append(e['n'])
            confirms[e['n']] = hit['confirm']
        elif hit is None or asking:
            unsure.append(e['n'])
            candidates += [places[i - 1] for i in e.get('candidates') or () if type(i) is int and 1 <= i <= len(places)]
        else:
            placed.append((e['n'], hit, e))
    for n, hit, e in list(placed):                       # one quote, two places: neither is believed
        if any(key(x[2]['quote']) == key(e['quote']) and x[1]['place'] != hit['place'] for x in placed):
            unsure.append(n)
    groups: list[dict] = []
    for n, hit, e in placed:
        if n in unsure:
            continue
        mode = 'background' if e.get('mode') == 'background' and _BACKGROUND.search(message) else 'picture'
        same = next((g for g in groups if (g['place'], g['new'], g['mode']) == (hit['place'], hit['new'], mode)), None)
        if same:
            same['pictures'].append(n)
        else:
            groups.append({'pictures': [n], **hit, 'mode': mode, 'quote': ' '.join(e['quote'].split())[:200]})
    unique = list({p['name']: p for p in [*confirms.values(), *candidates]}.values())
    one = len(unique) == 1 and set(unsure) == set(confirms)          # one place to confirm: one button, not the list
    quotes = [e['quote'] for e in entries if isinstance(e.get('quote'), str)]
    of_files = _files_read(raw.get('files'), files, message, parts, asking) if files else []
    if of_files is None:
        return None
    quotes += [f['quote'] for f in of_files if f['action'] in ('place', 'remove')]
    actions = {}
    for e in entries:                # replace or add is the model's reading; a replace counts only with the customer's words
        said_ = e.get('action_quote')
        theirs = isinstance(said_, str) and _span(said_, hay) is not None
        if theirs:
            quotes.append(said_)
        if e.get('action') == 'add' or e.get('action') == 'replace' and theirs:
            actions[e['n']] = e['action']
    return {'files': of_files, 'groups': groups, 'unsure': sorted(unsure), 'candidates': unique if len(unique) > 1 or one else [],
            'rest': [o['quote'] for o in outside
                     if (o['kind'] != 'courtesy' or not _polite(o['quote'], places)) and o['quote'].strip()],
            'actions': actions,
            'cancel': raw.get('cancel') is True,
            'loose': _uncovered(message, [*dict.fromkeys(quotes), *(o['quote'] for o in outside)])}


def background(message: str) -> bool:
    return bool(_BACKGROUND.search(message or ''))


def website(brief=None, message: str = '') -> bool:
    """The feature is for websites: a game (or a 3D experience) keeps its own road for the pictures."""
    from .intake.families import brief_family, classify_family
    family = brief_family(brief) if brief is not None else classify_family(message or '')
    return family not in ('game', '3d_experience')


def exact(message: str, places: list[dict]) -> str | None:
    """The one place whose full name the whole message is."""
    text = '' if _QUESTION.search(message or '') else key(message)
    hits = {p['name'] for p in places if text and text in {key(n) for n in (p['name'], *p.get('aliases', ()))}}
    return hits.pop() if len(hits) == 1 else None


def read(message: str, count: int, places: list[dict], choose=None, *, open_question: bool = False,
         asked: str | None = None, files: list[dict] | None = None) -> dict:
    """What the message says about these pictures: {'groups', 'unsure', 'candidates', 'rest' (None: not read),
    'cancel', 'loose' (something stands outside every quote)}. `choose(system, user, max_tokens) -> dict | None` is the
    one model call. Pictures in neither list are not a placement."""
    message = (message or '').strip()
    everything = list(range(1, count + 1))
    ask = {'groups': [], 'unsure': everything, 'candidates': [], 'rest': None, 'cancel': False, 'loose': False, 'actions': {},
           'files': None if files else []}
    if not (0 < count <= MAX_PICTURES or count == 0 and files):
        return {**ask, 'unsure': [], 'rest': []}
    if not message:
        return {**ask, 'rest': []}
    name = exact(message, places) if count else None
    if name:
        return {**ask, 'unsure': [], 'rest': [], 'files': [], 'groups': [
            {'pictures': everything, 'place': name, 'new': False, 'mode': 'picture', 'quote': message}]}
    if choose is None or len(message) > READ_MAX:
        return ask
    got = read_model(choose(SYSTEM + (FILES_SYSTEM if files else ''),
                            _payload(message, count, places, open_question=open_question, asked=asked, files=files),
                            300 + 90 * (count + len(files or ()))), message, count, places, asked, len(files or ()))
    return got or ask


def answer_of(message: str, choices: list[str], places: list[dict]) -> dict | None:
    """What code alone reads as the reply to the open question: a click or a name (exact), a listed number, the cancel
    button, and to a one-button question a bare yes or no. Everything else is for the model."""
    text = (message or '').strip()
    if len(choices) == 1 and not _QUESTION.search(text):
        if key(text) in {key(w) for w in _YES}:
            return {'place': choices[0], 'new': False}
        if key(text) in {key(w) for w in _NO}:
            return {'no': True}
    if text in {t['cancel'] for t in TEXT.values()}:
        return {'cancel': True}
    if text in choices:
        return {'place': text, 'new': False}
    m = re.fullmatch(r'\s*(\d{1,3})\s*[.)]?\s*', text)
    if m and 1 <= int(m[1]) <= len(choices[:SHOWN]):
        return {'place': choices[int(m[1]) - 1], 'new': False}
    name = exact(text, places)
    return {'place': name, 'new': False} if name else None


# ---------------------------------------------------------------------------------------------- what is said
TEXT = {
    'he': {'ask': 'איפה לשים את {n}? כתבו שם או מספר:', 'confirm': 'לשים את {n} ב"{place}"?', 'where': 'איפה לשים את {n}? כתבו את שם המקום.', 'pictures': lambda n: 'התמונה' if n == 1 else f'{n} התמונות',
           'none': 'אפשר לכתוב גם "אזור חדש ל..." עם שם.', 'placed': '{n} — "{place}"', 'done': 'קיבלתי. ',
           'new': ' (אזור חדש)', 'bg': ' (ברקע)', 'left': 'לא הצלחתי להבין לאן התמונות שייכות. הן שמורות וממתינות: '
           'כתבו את שם המקום או לחצו על כפתור.', 'one': 'תמונה {i}', 'many': 'תמונות {i}', 'more': 'ועוד {n} מקומות — אפשר לכתוב את השם.',
           'cancel': 'לא לשבץ את התמונה', 'cancelled': 'בסדר, לא שיבצתי את התמונה.'},
    'en': {'ask': 'Where should {n} go? Write a name or a number:', 'confirm': 'Should {n} go to "{place}"?', 'where': 'Where should {n} go? Write the name of the place.', 'pictures': lambda n: 'the picture' if n == 1 else f'these {n} pictures',
           'none': 'You can also write "a new area for ..." with a name.', 'placed': '{n} — "{place}"', 'done': 'Got it. ',
           'new': ' (new area)', 'bg': ' (as background)', 'left': 'I could not tell where the pictures belong. They are kept '
           'and waiting: write the name of the place or press a button.', 'one': 'picture {i}', 'many': 'pictures {i}', 'more': 'and {n} more places — you can write the name.',
           'cancel': 'Do not place the picture', 'cancelled': 'All right, the picture was not placed.'},
    'ar': {'ask': 'أين نضع {n}؟ اكتبوا اسمًا أو رقمًا:', 'confirm': 'هل نضع {n} في "{place}"؟', 'where': 'أين نضع {n}؟ اكتبوا اسم المكان.', 'pictures': lambda n: 'الصورة' if n == 1 else f'الصور الـ{n}',
           'none': 'يمكن أيضًا كتابة "قسم جديد باسم ..." مع اسم.', 'placed': '{n} — "{place}"', 'done': 'وصلني. ',
           'new': ' (قسم جديد)', 'bg': ' (كخلفية)', 'left': 'لم أعرف أين مكان الصور. إنها محفوظة وتنتظر: '
           'اكتبوا اسم المكان أو اضغطوا على زر.', 'one': 'صورة {i}', 'many': 'صور {i}', 'more': 'و{n} أماكن أخرى — يمكن كتابة الاسم.',
           'cancel': 'لا تضعوا الصورة', 'cancelled': 'حسنًا، لم أضع الصورة.'},
}


def _t(lang: str) -> dict:
    return TEXT.get(lang, TEXT['en'])


def cancel_words(lang: str) -> str:
    return _t(lang)['cancel']


def question(lang: str, count: int, choices: list[str], numbers: list[int] | None = None) -> str:
    """`numbers`: which of the message's pictures are asked about, when the others already have their place."""
    T = _t(lang)
    listed = '\n'.join(f'{i}. {name}' for i, name in enumerate(choices[:SHOWN], 1))
    if len(choices) > SHOWN:
        listed += '\n' + T['more'].format(n=len(choices) - SHOWN)
    what = T['many' if len(numbers) > 1 else 'one'].format(i=', '.join(map(str, numbers))) if numbers else T['pictures'](count)
    if not choices:                                  # nothing left to list: asked in open words
        return T['where'].format(n=what) + '\n' + T['none']
    if len(choices) == 1:
        return T['confirm'].format(n=what, place=choices[0]) + '\n' + T['none']
    return T['ask'].format(n=what) + ('\n' + listed if listed else '') + '\n' + T['none']


def said(lang: str, groups: list[dict]) -> str:
    T = _t(lang)
    out = []
    for g in groups:
        i = g['pictures'][-1:] if g['mode'] == 'background' else g['pictures']     # the last background is the one
        label = T['one' if len(i) == 1 else 'many'].format(i=', '.join(map(str, i)))
        out.append(T['placed'].format(n=label, place=g['place']) + (T['new'] if g['new'] else '')
                   + (T['bg'] if g['mode'] == 'background' else ''))
    return T['done'] + '; '.join(out) + '.'


# ---------------------------------------------------------------------------------------------- the brief
META = ('id', 'sha256', 'mime', 'size_bytes', 'width', 'height')


def record(assets: dict, metas: list[dict], groups: list[dict]) -> None:
    """Keep the pictures with their places, in order. A picture given a new place leaves its old one."""
    chosen = []
    for g in groups:
        for i in g['pictures']:
            chosen.append({**{k: metas[i - 1].get(k) for k in META}, 'place': g['place'], 'new': g['new'],
                           'mode': g['mode'], 'quote': g['quote']})
    behind = {key(c['place']): c['id'] for c in chosen if c['mode'] == 'background'}     # a place has one background
    chosen = [c for c in chosen if c['mode'] != 'background' or behind[key(c['place'])] == c['id']]
    ids = {c['id'] for c in chosen}
    kept = [c for c in assets.get(ASSET_KEY) or ()
            if c['id'] not in ids and not (c.get('mode') == 'background' and key(c['place']) in behind)]
    if kept or chosen:
        assets[ASSET_KEY] = (kept + chosen)[-MAX_PICTURES * 3:]


def _q(text: str) -> str:
    return ' '.join(str(text).replace('"', '״').split())[:200]


def brief_lines(assets: dict) -> list[str]:
    """The approved request's lines, one per picture (binding: they carry the digest the worker checks)."""
    return [f'Place picture {n} attachment: {p["id"]}; sha256={p["sha256"]}; area: "{_q(p["place"])}"; '
            f'new: {"yes" if p.get("new") else "no"}; mode: {p.get("mode", "picture")}. The customer\'s own words: '
            f'"{_q(p.get("quote", ""))}". The platform puts this picture there after the page is written: keep a heading '
            f'or an entry named exactly "{_q(leaf(p["place"]))}", and write no img for it.'
            for n, p in enumerate(assets.get(ASSET_KEY) or (), 1)]


def canon_lines(assets: dict, lang: str = 'he') -> list[str]:
    """What the approval card shows: each picture's place, in the customer's language."""
    out = []
    for n, p in enumerate(assets.get(ASSET_KEY) or (), 1):
        T = _t(lang)
        label = T['one'].format(i=n)
        out.append(T['placed'].format(n=label[:1].upper() + label[1:], place=p['place'])
                   + (T['new'] if p.get('new') else '') + (T['bg'] if p.get('mode') == 'background' else '') + '.')
    return out


BINDING = re.compile(r'(?<!\S)Place picture (\d{1,3}) attachment: (att_[a-f0-9]{32}); sha256=([a-f0-9]{64}); '
                     r'area: "([^"\n]{1,200})"; new: (yes|no); mode: (picture|background)\.')


def bindings(prompt: str) -> list[dict]:
    return [{'n': int(m[1]), 'id': m[2], 'sha256': m[3], 'place': m[4], 'new': m[5] == 'yes', 'mode': m[6]}
            for m in BINDING.finditer(prompt or '')]


# ---------------------------------------------------------------------------------------------- the one model call
def chooser(interpreter, *, account_id: str, project_id: str, spent: dict, wait_seconds: float | None = None):
    """One small call through the same durable reservation every conversation call takes (quote, reserve, the worker
    calls, settle). None when this host has no such route: the customer is then asked. `spent` receives the call's
    reservation and cost."""
    if not (hasattr(interpreter, 'svc') and hasattr(interpreter, 'enqueue')) or wait_seconds == 0:
        return None

    def choose(system: str, user: str, max_tokens: int):
        import hashlib
        from .intake import budget as B
        from .intake import model_led as ML
        from .intake import worker_route as WR

        def failed(r) -> bool:
            return r.state in (B.RELEASED, B.UNKNOWN) or r.state == B.SETTLED \
                and not ((r.result or {}).get('ok') and isinstance((r.result or {}).get('raw'), dict))
        try:
            quote = B.quote(system=system, user=user, max_tokens=max_tokens, task='conversation',
                            venice_profile=interpreter.venice_profile)
            digest = hashlib.sha256(user.encode('utf-8')).hexdigest()[:24]
            # the same words about the same places are the same reservation (a retry, a click on its question, a message
            # sent again after its reading came late): paid once. One that failed is not an answer: a new call.
            first = f'own-pictures:{account_id}:{project_id}:{digest}'[:290]
            for attempt in range(RETRIES):
                r = interpreter.svc.reserve(
                    idempotency_key=f'{first}:retry{attempt}' if attempt else first,
                    account_id=account_id, project_id=project_id, quote_=quote, caps=interpreter.caps,
                    lane=interpreter.lane, campaign_id=interpreter.campaign_id,
                    payload={'system': system, 'user': user, 'max_tokens': max_tokens, 'task': 'conversation',
                             'prompt_version': PROMPT_VERSION})
                if not failed(r):
                    break
        except Exception as exc:  # noqa: BLE001 -- no budget or no quote: no call, the customer is asked
            _LOG.warning('OWN_PICTURES_MODEL_NOT_USED project=%s %s: %s', project_id, type(exc).__name__, str(exc)[:200])
            return None
        if r.state == B.RESERVED:
            try:
                interpreter.enqueue(r.id)
                interpreter.svc.mark_enqueued(r.id)
            except Exception as exc:  # noqa: BLE001 -- nothing was sent: the money is given back
                interpreter.svc.release(r.id, reason=f'enqueue failed: {type(exc).__name__}')
                return None
        # waited for as long as the turn allows; given up at once when no worker is there to take it
        current = B.wait_until_final(interpreter.svc, r.id, account_id=account_id, seconds=ML.LED_TURN_WAIT_SECONDS if wait_seconds is None else wait_seconds,
                                     sleep=interpreter.sleep, clock=interpreter.clock,
                                     give_up=interpreter._nobody_there())
        if current is not None and current.state in (B.RESERVED, B.CLAIMED) \
                and interpreter.svc.release(r.id, reason=WR.NOT_TAKEN):
            return None                                        # nobody took it: nothing was spent
        spent['reservation_id'] = r.id
        if current is None or current.state != B.SETTLED:
            spent.update(cost_usd=None, cost_state='PENDING')
            _LOG.warning('OWN_PICTURES_MODEL_NOT_IN_TIME reservation=%s', r.id)
            return None
        spent.update(cost_usd=current.actual_usd, cost_state=current.cost_state)
        result = current.result or {}
        return result.get('raw') if result.get('ok') else None
    return choose
