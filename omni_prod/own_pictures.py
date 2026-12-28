"""The customer's own pictures, each at the place the customer named (the owner, 2026-12-28).

A PLACE is any named part of THIS site: a section or a category, a card or a row, a page, a post or an album, a person,
a project, a branch. Which places exist is read from the customer's own brief before the build and from the site's own
pages after it (own_pictures_page.page_places). No list of business types, trades or goods lives here.

This module is the words side: the flag, the places a brief holds, matching a message to places (exact and near-exact in
code; the rest by one small call of the conversation's model, which may only pick from the real list or quote a new
name from the customer's own words, and may say it is not sure), and the brief's record. Never a guess: when the place
is not certain the customer is asked one short question that lists the choices.

OMNI_OWN_PICTURES = off (default) | owner. `owner`: the owner's own account only (pricing.owner_account). Any other
value raises.
"""
from __future__ import annotations

import json
import logging
import os
import re
import unicodedata

_LOG = logging.getLogger(__name__)
FLAG = 'OMNI_OWN_PICTURES'
MODES = ('off', 'owner')
MAX_PICTURES = 20
MAX_PLACES = 80
MAX_NAME = 80
ASSET_KEY = 'place_pictures'                  # brief.assets: the pictures that have their place
PENDING_KEY = 'place_pictures_pending'        # brief.assets: the one question that is open
PROMPT_VERSION = 'own-pictures/1'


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
        out.add(w[w.index('ل') + 1:])
    elif len(w) > 3 and w[0] in 'لبو' and re.match('[\u0621-\u064a]', w):
        out.add(w[1:])
    elif len(w) > 3 and w.endswith('s') and w.isascii():
        out.add(w[:-1])
    return out


def _one_typo(a: str, b: str) -> bool:
    """One letter added, dropped, changed or swapped with its neighbour, in words of five letters or more."""
    if min(len(a), len(b)) < 5 or abs(len(a) - len(b)) > 1 or a == b:
        return False
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    if len(a) == len(b):
        return a[i + 1:] == b[i + 1:] or (a[i:i + 2] == b[i:i + 2][::-1] and a[i + 2:] == b[i + 2:])
    long, short = (a, b) if len(a) > len(b) else (b, a)
    return long[i + 1:] == short[i:]


def _has(word: str, line: list[set[str]]) -> int | None:
    """Position in the line of the first word that is this word (or one typo from it)."""
    mine = _variants(word)
    for i, theirs in enumerate(line):
        if mine & theirs:
            return i
    for i, theirs in enumerate(line):
        if any(_one_typo(a, b) for a in mine for b in theirs):
            return i
    return None


def key(name: str) -> str:
    return ' '.join(words(name))


def same_name(a: str, b: str) -> bool:
    """One place under two spellings: the same words, each the same word or one typo, a Hebrew prefix apart."""
    x, y = words(a), words(b)
    return bool(x) and len(x) == len(y) and all(_has(w, [_variants(v)]) is not None for w, v in zip(x, y))


def matches(line: str, places: list[dict]) -> list[dict]:
    """The places the line names, each under its whole name, in the order the line names them. A shorter name inside a
    longer matched one is not counted, and neither is a place that holds another matched place (the customer said
    "in the pasta area, on the aglio e olio": the dish)."""
    said = [_variants(w) for w in words(line)]
    found: dict[str, tuple[int, set[int], dict]] = {}
    for p in places:
        for name in (p['name'], *p.get('aliases', ())):
            at = [_has(w, said) for w in words(name)]
            if at and None not in at:
                found.setdefault(key(p['name']), (min(at), set(at), p))
                break
    items = list(found.values())
    keep = [(pos, at, p) for pos, at, p in items
            if not any(at < other for _, other, _ in items)]
    inside = {key(a) for _, _, p in keep for a in p.get('within', ())}
    keep = [x for x in keep if key(x[2]['name']) not in inside]
    return [p for _, _, p in sorted(keep, key=lambda x: x[0])]


def partial(line: str, places: list[dict]) -> tuple[dict | None, list[dict]]:
    """(the one place, all candidates) when the line says only part of a name. A word of four letters or more that one
    place alone holds names it, as do two or more words more than any other place shares; anything else is a choice."""
    said = [_variants(w) for w in words(line)]
    scored = []
    for p in places:
        hits = [w for w in words(p['name'])
                if len(w) >= 4 and not _PLACING.search(w) and _has(w, said) is not None]
        if hits:
            scored.append((len(hits), p))
    if not scored:
        return None, []
    best = max(n for n, _ in scored)
    top = [p for n, p in scored if n == best]
    certain = len(top) == 1 and (len(scored) == 1 or best >= 2)
    return (top[0] if certain else None), [p for _, p in scored]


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
        if name and key(name) and key(name) not in out and len(out) < MAX_PLACES and not _HERO_WORDS.search(name):
            out[key(name)] = {'name': name, 'within': within}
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
    return list(out.values())


# ---------------------------------------------------------------------------------------------- reading a message
_LOGO = re.compile(r'לוגו|\blogo\b|شعار', re.I)
_HERO_WORDS = re.compile(r'תמונה (?:ה)?ראשית|התמונה הראשית|\b(?:main|hero) (?:image|picture|photo)\b|الصورة الرئيسية', re.I)
_BACKGROUND = re.compile(r'(?<![א-ת])[בוהל]{0,2}רקע(?![א-ת])|\bbackground\b|خلفية', re.I)
_PLACING = re.compile(r'תמונה|תמונות|התמונ|צילום|שייך|שייכת|\b(?:picture|photo|image|pictures|photos|images|goes|put)\b|'
                      r'صورة|صور|(?<![א-ת])(?:זה|זו|זאת|אלה|אלו)(?![א-ת])|\b(?:this|these)\b|هذه|هذا', re.I)
# the customer asks for a part that is not there yet, in so many words; the name is theirs
_NEW = re.compile(
    r'(?<![א-ת])(?:אזור|איזור|קטגוריה|קטגורית|עמוד|אלבום|מדור|פינה|פינת)\s+(?:חדשה?\s+)?(?:בשם\s+|עבור\s+|ל(?=["״]?[^\s]))["״]?([^\n,.;"״]{2,40})'
    r'|\b(?:area|section|page|category|album)\s+(?:for|called|named)\s+["“]?([^\n,.;"”]{2,40})'
    r'|(?:قسم|صفحة|ألبوم)\s+(?:جديدة?\s+)?(?:باسم\s+|ل(?=\S))["“]?([^\n,.;،"”]{2,40})', re.I)
_NEW_TAIL = re.compile(r'\s+(?:עם|with|مع)\s.*$', re.I)
_ASKS_NEW = re.compile(r'תוסיף|תוסיפי|תוסיפו|להוסיף|תפתח|תיצור|צור|\badd\b|\bcreate\b|أضف|اضف|חדש|\bnew\b|جديد', re.I)
_NUMBERED = re.compile(r'^\s*(?:(?:תמונה|תמונות|picture|pictures|photo|photos|image|images|صورة|صور)\s*)?'
                       r'(\d{1,2})(?:\s*[-–]\s*(\d{1,2}))?\s*[:.)\-–—]\s*(.+)$', re.I)


def new_place(line: str, places: list[dict]) -> str | None:
    """The name of a part the customer asks to add, when no part of that name exists."""
    m = _NEW.search(line)
    if not m or not _ASKS_NEW.search(line):
        return None
    name = _NEW_TAIL.sub('', next(g for g in m.groups() if g)).strip(' -–—"״\'')
    if not name or any(same_name(name, p['name']) for p in places):
        return None
    return name[:MAX_NAME]


def _one(line: str, places: list[dict]) -> dict | None:
    """The one place this line names (a new one asked in words, or exactly one that exists), else None."""
    new = new_place(line, places)
    if new:
        return {'place': new, 'new': True}
    found = matches(line, places)
    if not found:
        only = partial(line, places)[0]
        found = [only] if only else []
    return {'place': found[0]['name'], 'new': False} if len(found) == 1 else None


def _group(pictures, hit: dict, quote: str) -> dict:
    return {'pictures': list(pictures), 'place': hit['place'], 'new': bool(hit.get('new')),
            'mode': 'background' if _BACKGROUND.search(quote) else 'picture', 'quote': ' '.join(quote.split())[:200]}


def read_code(message: str, count: int, places: list[dict]) -> list[dict] | None:
    """The groups code alone is certain of, covering every picture, else None."""
    lines = [ln.strip() for ln in (message or '').splitlines() if ln.strip()]
    if not lines or not 0 < count <= MAX_PICTURES:
        return None
    numbered = [_NUMBERED.match(ln) for ln in lines]
    if any(numbered) and count > 1:
        groups, seen = [], []
        for ln, m in zip(lines, numbered):
            if m is None:
                continue
            a, b = int(m[1]), int(m[2] or m[1])
            hit = _one(m[3], places)
            if hit is None or not 1 <= a <= b <= count:
                return None
            seen += range(a, b + 1)
            groups.append(_group(range(a, b + 1), hit, ln))
        return groups if sorted(seen) == list(range(1, count + 1)) else None
    # a whole request may come with the picture: only its lines about pictures say where this one goes
    about = [ln for ln in lines if _PLACING.search(ln) or _BACKGROUND.search(ln) or _NEW.search(ln)]
    if about and len(lines) != count:
        lines = about
    if count > 1:
        parts = lines if len(lines) == count else []
        if not parts and len(lines) == 1:
            parts = [x for x in re.split(r'\s*[,;،؛]\s*', lines[0]) if x.strip()]
            parts = parts if len(parts) == count else []
        hits = [_one(p, places) for p in parts]
        if parts and all(hits):
            return [_group([i], h, p) for i, (h, p) in enumerate(zip(hits, parts), 1)]
    # one place for all of them ("these ten are Taiwan")
    whole = ' '.join(lines)
    hit = _one(whole, places)
    return [_group(range(1, count + 1), hit, whole)] if hit else None


SYSTEM = (
    "A customer of a website builder uploaded numbered pictures and wrote where they belong. PLACES is the list of the "
    "places that really exist on THIS customer's site. Answer with JSON only: {\"groups\": [{\"pictures\": [numbers], "
    "\"place\": <number in PLACES or null>, \"new_place\": <a name copied EXACTLY from MESSAGE, only when the customer "
    "asks for a place that is not in PLACES, else null>, \"quote\": <the words copied exactly from MESSAGE>, "
    "\"mode\": \"picture\" or \"background\", \"sure\": true or false}], \"not_placement\": true or false}. "
    "Match by meaning, another language or a spelling mistake. If two places fit, or none, set place null and sure "
    "false; never guess. Do not judge what a picture shows. not_placement is true only when the message is not about "
    "where the pictures go at all.")


def _payload(message: str, count: int, places: list[dict]) -> str:
    return json.dumps({'MESSAGE': message[:2000], 'PICTURES': count,
                       'PLACES': [{'n': i, 'name': p['name'], **({'under': p['within'][0]} if p.get('within') else {})}
                                  for i, p in enumerate(places[:MAX_PLACES], 1)]}, ensure_ascii=False)


def read_model(raw, message: str, count: int, places: list[dict]) -> list[dict] | str | None:
    """The model's answer, believed only as far as it can be checked: groups, 'pass' (not about places), or None (ask)."""
    if not isinstance(raw, dict):
        return None
    if raw.get('not_placement') is True:
        return 'pass'
    said = ' '.join(words(message))
    out, seen = [], []
    for g in raw.get('groups') or ():
        if not isinstance(g, dict) or g.get('sure') is not True:
            return None
        pics = g.get('pictures')
        quote = str(g.get('quote') or '')
        if not (isinstance(pics, list) and pics and all(type(n) is int and 1 <= n <= count for n in pics)):
            return None
        if not key(quote) or key(quote) not in said:
            return None
        n, new = g.get('place'), g.get('new_place')
        if type(n) is int and 1 <= n <= len(places[:MAX_PLACES]):
            hit = {'place': places[n - 1]['name'], 'new': False}
        elif n is None and isinstance(new, str) and key(new) and key(new) in said:
            hit = {'place': new.strip()[:MAX_NAME], 'new': True}
        else:
            return None
        seen += pics
        group = _group(sorted(pics), hit, quote)
        if g.get('mode') == 'background' and _BACKGROUND.search(message):
            group['mode'] = 'background'
        out.append(group)
    return out if out and sorted(seen) == list(range(1, count + 1)) else None


def resolve(message: str, count: int, places: list[dict], choose=None) -> tuple[str, list]:
    """('ok', groups) | ('ask', the places to choose from) | ('pass', []) -- 'pass': not this feature's message.
    `choose(system, user) -> dict | None` is the one model call."""
    message = (message or '').strip()
    if not 0 < count <= MAX_PICTURES or _LOGO.search(message) or _HERO_WORDS.search(message):
        return 'pass', []
    if not message:
        return 'ask', places
    groups = read_code(message, count, places)
    if groups:
        return 'ok', groups
    named = matches(message, places) or partial(message, places)[1]
    placing = bool(named or _PLACING.search(message) or _BACKGROUND.search(message))
    if not placing:
        return 'pass', []
    if choose is not None:
        got = read_model(choose(SYSTEM, _payload(message, count, places)), message, count, places)
        if got == 'pass':
            return 'pass', []
        if got:
            return 'ok', got
    return 'ask', (named if len(named) > 1 else places)


def answer_of(message: str, choices: list[str], places: list[dict]) -> dict | None:
    """The customer's reply to the question: a listed name or its number, or a new name asked in words."""
    text = (message or '').strip()
    if text in choices:                                             # a button sends the listed name itself
        return {'place': text, 'new': False}
    m = re.fullmatch(r'\s*(\d{1,2})\s*[.)]?\s*', text)
    if m and 1 <= int(m[1]) <= len(choices):
        return {'place': choices[int(m[1]) - 1], 'new': False}
    new = new_place(text, places)
    if new:
        return {'place': new, 'new': True}
    found = matches(text, places)
    return {'place': found[0]['name'], 'new': False} if len(found) == 1 else None


# ---------------------------------------------------------------------------------------------- what is said
TEXT = {
    'he': {'ask': 'איפה לשים את {n}? כתבו שם או מספר:', 'pictures': lambda n: 'התמונה' if n == 1 else f'{n} התמונות',
           'none': 'אפשר לכתוב גם "אזור חדש ל..." עם שם.', 'placed': '{n} — "{place}"', 'done': 'קיבלתי. ',
           'new': ' (אזור חדש)', 'bg': ' (ברקע)', 'left': 'לא הצלחתי להבין לאן התמונות שייכות, ולכן לא שיבצתי אותן. '
           'צרפו אותן שוב וכתבו את שם המקום.', 'one': 'תמונה {i}', 'many': 'תמונות {i}'},
    'en': {'ask': 'Where should {n} go? Write a name or a number:', 'pictures': lambda n: 'the picture' if n == 1 else f'these {n} pictures',
           'none': 'You can also write "a new area for ..." with a name.', 'placed': '{n} — "{place}"', 'done': 'Got it. ',
           'new': ' (new area)', 'bg': ' (as background)', 'left': 'I could not tell where the pictures belong, so I did not '
           'place them. Attach them again and write the name of the place.', 'one': 'picture {i}', 'many': 'pictures {i}'},
    'ar': {'ask': 'أين نضع {n}؟ اكتبوا اسمًا أو رقمًا:', 'pictures': lambda n: 'الصورة' if n == 1 else f'الصور الـ{n}',
           'none': 'يمكن أيضًا كتابة "قسم جديد باسم ..." مع اسم.', 'placed': '{n} — "{place}"', 'done': 'وصلني. ',
           'new': ' (قسم جديد)', 'bg': ' (كخلفية)', 'left': 'لم أعرف أين مكان الصور، لذلك لم أضعها. أرفقوها من جديد '
           'واكتبوا اسم المكان.', 'one': 'صورة {i}', 'many': 'صور {i}'},
}


def _t(lang: str) -> dict:
    return TEXT.get(lang, TEXT['en'])


def question(lang: str, count: int, choices: list[str]) -> str:
    T = _t(lang)
    listed = '\n'.join(f'{i}. {name}' for i, name in enumerate(choices, 1))
    return T['ask'].format(n=T['pictures'](count)) + ('\n' + listed if listed else '') + '\n' + T['none']


def said(lang: str, groups: list[dict]) -> str:
    T = _t(lang)
    out = []
    for g in groups:
        i = g['pictures']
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
    ids = {c['id'] for c in chosen}
    kept = [c for c in assets.get(ASSET_KEY) or () if c['id'] not in ids]
    assets[ASSET_KEY] = (kept + chosen)[-MAX_PICTURES * 3:]
    assets.pop(PENDING_KEY, None)


def _q(text: str) -> str:
    return ' '.join(str(text).replace('"', '״').split())[:200]


def brief_lines(assets: dict) -> list[str]:
    """The approved request's lines, one per picture (binding: they carry the digest the worker checks)."""
    return [f'Place picture {n} attachment: {p["id"]}; sha256={p["sha256"]}; area: "{_q(p["place"])}"; '
            f'new: {"yes" if p.get("new") else "no"}; mode: {p.get("mode", "picture")}. The customer\'s own words: '
            f'"{_q(p.get("quote", ""))}". The platform puts this picture there after the page is written: keep a heading '
            f'or an entry named exactly "{_q(p["place"])}", and write no img for it.'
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
def chooser(interpreter, *, account_id: str, project_id: str, request_key, spent: dict):
    """One small call through the same durable reservation every conversation call takes (quote, reserve, the worker
    calls, settle). None when this host has no such route: the customer is then asked. `spent` receives the call's
    reservation and cost."""
    if not (hasattr(interpreter, 'svc') and hasattr(interpreter, 'enqueue')):
        return None

    def choose(system: str, user: str):
        import hashlib
        import uuid
        from .intake import budget as B
        try:
            quote = B.quote(system=system, user=user, max_tokens=700, task='conversation',
                            venice_profile=interpreter.venice_profile)
            digest = hashlib.sha256(user.encode('utf-8')).hexdigest()[:24]
            r = interpreter.svc.reserve(
                idempotency_key=f'own-pictures:{account_id}:{project_id}:{request_key or uuid.uuid4().hex}:{digest}'[:300],
                account_id=account_id, project_id=project_id, quote_=quote, caps=interpreter.caps,
                lane=interpreter.lane, campaign_id=interpreter.campaign_id,
                payload={'system': system, 'user': user, 'max_tokens': 700, 'task': 'conversation',
                         'prompt_version': PROMPT_VERSION})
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
        current = B.wait_until_final(interpreter.svc, r.id, account_id=account_id, seconds=interpreter.wait,
                                     sleep=interpreter.sleep, clock=interpreter.clock)
        spent['reservation_id'] = r.id
        if current is None or current.state != B.SETTLED:
            spent.update(cost_usd=None, cost_state='PENDING')
            _LOG.warning('OWN_PICTURES_MODEL_NOT_IN_TIME reservation=%s', r.id)
            return None
        spent.update(cost_usd=current.actual_usd, cost_state=current.cost_state)
        result = current.result or {}
        return result.get('raw') if result.get('ok') else None
    return choose
