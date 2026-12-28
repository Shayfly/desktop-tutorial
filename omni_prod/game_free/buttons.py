"""The action buttons of a free-form game (OMNI_GAME_BUTTONS, the owner's account; off by default).

The owner, 2026-12-28: he asked a game for 3 action buttons, got 2, and both only punched. The kit had two names and nothing told the code writer what he asked, and no check counted.

  * asked(request): how many action buttons the request clearly asks for and what each does, read from its own words (Hebrew, English, Arabic). Unclear: nothing, never a guess.
  * note(): what the code writer is told. SYSTEM_BUTTONS: the kit's two more names.
  * needed(): the motions those buttons need, so that their clips are bought first (game_motion._trial_order).
  * findings(): the play of the probe with a real finger on every action button (probe._real_controls, measures['button_actions']): what the player's character was ASKED to play, not pixels.
  * ButtonsReturn: a finding goes back to the game's repairer ONCE, after every check passed (the road of size_return.py). What remains is said to the customer. Nothing here fails a build.
Tests: tests/test_game_buttons.py, tests/test_game_buttons_browser.py. Mutations: tests/negative_controls/game_buttons.json, game_buttons_browser.json."""
from __future__ import annotations

import dataclasses
import re

from . import picture_returns as X
from . import probe as P

ACCEPTANCE_ID = 'GAME-BUTTONS'
MOST = 4
NAMES = ('action', 'action2', 'action3', 'action4')

_HEB = '\u05d0-\u05ea'
_AR = '\u0621-\u064a'
_START = rf'(?<![\w{_HEB}{_AR}])'
_END = rf'(?![\w{_HEB}{_AR}])'
_HE_PRE = r'(?:[\u05d5\u05d4\u05d1\u05dc\u05db\u05de\u05e9]{0,2}-?)'          # ו ה ב ל כ מ ש
_AR_PRE = r'(?:[\u0648\u0641\u0628\u0644]?(?:\u0627\u0644|\u0644\u0644)?)'          # و ف ب ل + ال

# ---- what a button does: the customer's words for the actions the kit and Google's clips know -----------------------------------------------------------------
_WORDS = {
    'punch': (r'אגרוף|אגרופים|להרביץ|להכות|מכת\s+יד', r'punch(?:es|ing)?', r'لكم|لكمة|لكمات'),
    'kick': (r'בעיטה|בעיטות|לבעוט|בעוט', r'kick(?:s|ing)?', r'ركل|ركلة|ركلات'),
    'jump': (r'קפיצה|קפיצות|לקפוץ|קפוץ', r'jump(?:s|ing)?', r'قفز|قفزة|القفز|للقفز'),
    'block': (r'הגנה|להגן|חסימה|לחסום|להתגונן|מגן', r'block(?:ing)?|guard|defen[cs]e|defend|shield', r'دفاع|صد|حماية'),
    'special': (r'(?:מכה|מתקפה|התקפה|כוח|יכולת)\s+מיוחד[תה]?|מיוחד[תה]?', r'special(?:\s+(?:move|attack|power))?|super\s+(?:move|attack|power)', r'(?:ضربة|هجمة|حركة|قوة)\s+(?:ال)?خاصة|خاصة'),
    'shoot': (r'ירי|ירייה|יריה|לירות|יורה', r'shoot(?:ing)?|fire|gun', r'إطلاق(?:\s+(?:ال)?نار)?|اطلاق(?:\s+(?:ال)?نار)?|تصويب|رصاص'),
    'throw': (r'זריקה|לזרוק', r'throw(?:ing)?', r'رمي|رمية'),
    'sword': (r'חרב|מכת\s+חרב', r'sword|slash', r'سيف'),
    'dash': (r'ריצה|לרוץ|ספרינט|דאש', r'run|sprint|dash', r'جري|ركض|اندفاع'),
    'pass': (r'מסירה|למסור', r'pass(?:ing)?', r'تمرير|تمريرة'),
    'crouch': (r'התכופפות|להתכופף|כריעה', r'crouch|duck', r'انحناء|انخفاض'),
}
_ACTION = {key: re.compile(rf'{_START}(?:{_HE_PRE}(?:{he})|(?:{en})|{_AR_PRE}(?:{ar})){_END}', re.I) for key, (he, en, ar) in _WORDS.items()}

_NUMBER_WORDS = {
    1: 'אחד אחת one واحد واحدة', 2: 'שני שתי שניים שתיים two اثنين اثنان زرين زرّين', 3: 'שלושה שלוש שלושת three ثلاثة ثلاث', 4: 'ארבעה ארבע ארבעת four أربعة أربع اربعة اربع',
    5: 'חמישה חמש חמשת five خمسة خمس', 6: 'שישה שש ששת six ستة ست', 7: 'שבעה שבע seven سبعة سبع', 8: 'שמונה eight ثمانية ثمان',
}
_NUMBER_OF = {w: n for n, words in _NUMBER_WORDS.items() for w in words.split()}
_NUM = r'(?:\d{1,2}|' + '|'.join(sorted((w for w in _NUMBER_OF if w not in ('زرين', 'زرّين')), key=len, reverse=True)) + ')'
_NOUN = rf'(?:{_HE_PRE}כפתור(?:ים|י)?|(?:touch\s+)?buttons?|{_AR_PRE}(?:أزرار|ازرار|زرّين|زرين|زرّ|زر))'
_QUALIFIER_EN = r'(?:(?:action|attack|fight|fighting|combat|separate|different|distinct|big|large|touch|on-screen)[\s\-]+){0,3}'
_MENTION = re.compile(rf'{_START}(?:(?:{_HE_PRE}|{_AR_PRE})?(?P<num>{_NUM})[\s\-]*(?P<mid>{_QUALIFIER_EN}))?(?<![a-z])(?P<noun>{_NOUN}){_END}', re.I)
_ACTION_MID = re.compile(r'\b(?:action|attack|fight|fighting|combat)\b', re.I)
_AFTER_ONE = re.compile(rf'\s+(?:{_HE_PRE}(?:פעולה)\s+)?(?:אחד|واحد){_END}')          # "כפתור אחד", "زر واحد": the number follows
_ACTION_KIND = re.compile(rf'{_START}(?:{_HE_PRE}(?:פעולה|פעולות|תקיפה|התקפה|לחימה|קרב|מכות)|actions?|attacks?|fight(?:ing)?|combat|{_AR_PRE}(?:حركة|حركات|هجوم|قتال|أكشن|اكشن|أفعال|افعال)){_END}', re.I)
_OTHER_KIND = re.compile(rf'{_START}(?:{_HE_PRE}(?:כיוון|כיוונים|חצים|חיצים|תנועה|ניווט|תפריט|שפה|שפות|צבע|צבעים|בחירה|תשובה|תשובות)|direction(?:al|s)?|arrows?|movement|menu|navigation|language|colou?r(?:ed|s)?|answers?|choices?|difficulty|'
                         rf'{_AR_PRE}(?:اتجاه|اتجاهات|أسهم|اسهم|قائمة|لغة|ألوان|الوان)){_END}', re.I)
_QUALIFIER = re.compile(rf'\s*(?:(?:של|ל)\s+)?{_ACTION_KIND.pattern}', re.I)          # "כפתורי פעולה", "أزرار حركة": the word right after the noun
_DIRECTION = re.compile(rf'{_START}(?:{_HE_PRE}(?:ימינה|שמאלה|למעלה|למטה|קדימה|אחורה|ימין|שמאל)|left|right|up|down|forward|back(?:ward)?|{_AR_PRE}(?:يمين|يسار|أعلى|أسفل|فوق|تحت)){_END}', re.I)
_VAGUE_BEFORE = re.compile(r'(?:לפחות|עד|בין|מינימום|מקסימום|מקס\'?|לכל\s+היותר|כמה|יותר\s+מ-?|פחות\s+מ-?|at\s+least|up\s+to|at\s+most|between|minimum|max(?:imum)?|(?:no\s+)?more\s+than|fewer\s+than|less\s+than|على\s+الأقل|حتى|بين|أكثر\s+من|أقل\s+من)(?:\s+(?:of|של))?\s*$', re.I)
_VAGUE_AFTER = re.compile(rf'^\s*(?:(?:או|or|أو)\s+(?:{_NUM}|יותר|more|أكثر)|לפחות|לכל\s+היותר|at\s+(?:least|most)|max(?:imum)?\b|على\s+الأقل)', re.I)
_RANGE_BEFORE = re.compile(rf'{_NUM}\s*(?:-|–|עד|או|or|to|أو|إلى)\s*$', re.I)
_SENTENCE = re.compile(r'[.!?\n;؛؟]')
_SPLIT = re.compile(r'\s*(?:,|،|/|\+|&|\band\b|\bor\b|(?<=\s)ו(?=(?:ל|אחד\s|כפתור\s))|(?<=\s)ו-?(?=\S{3,})|(?<=\s)و(?=\S{3,}))\s*'
                    r'|\s+(?=(?:אחד|אחת)\s+ל|one\s+(?:for|to)\s|واحد\s+ل)', re.I)          # "אחד לאגרוף אחד לבעיטה": no comma between them
_ITEM_LEAD = re.compile(rf'^(?:(?:{_HE_PRE}?(?:אחד|אחת)|one|واحد)\s+)?(?:(?:{_HE_PRE}?כפתור|(?:a|the)\s+button|button|زر)\s+)?(?:(?:ל|של|עבור|for|to|ل)\s+|ל-)?', re.I)
_ITEM_TAIL = re.compile(r'\s*(?:button|)\s*[)\]]?\s*$', re.I)
_SINGLE = re.compile(rf'{_START}(?:{_HE_PRE}כפתור\s+(?:של\s+)?(?P<he>[^\s,.!?;:()]+(?:\s+מיוחד[תה]?)?)|(?P<en>[a-z]+)[\s-]+button(?!s)|{_AR_PRE}(?:زرّ|زر)\s+(?P<ar>[^\s،,.!?;:()]+)){_END}', re.I)
_ANY_ACTION = '|'.join(f'(?:{_HE_PRE}(?:{he})|(?:{en})|{_AR_PRE}(?:{ar}))' for he, en, ar in _WORDS.values())
_ADDED = re.compile(rf'(?:\band\b|\bplus\b|\balso\b|\+|(?<=\s)ו(?:עוד\s+|גם\s+)?(?=\d|כפתור)|(?<=\s)و(?=زر))\s*(?:(?:a|an|another|{_NUM})[\s\-]*)?'          # a second group of buttons beside the counted one
                    rf'(?:(?P<en>{_ANY_ACTION})[\s\-]+buttons?|(?:כפתור(?:י|ים)?|{_AR_PRE}(?:زر|أزرار))\s+(?P<he>{_ANY_ACTION})){_END}', re.I)


def _what(item: str) -> str | None:
    """The action this item of a list names: the FIRST action word of it, or None."""
    found = sorted((m.start(), key) for key, pattern in _ACTION.items() for m in [pattern.search(item)] if m and m.start() <= 14)
    return found[0][1] if found else None


def _negated(text: str, start: int) -> bool:
    head = text[:start]
    return P._negated_before(head[max((b.end() for b in P._CLAUSE_BREAK.finditer(head)), default=0):])


def _listed(tail: str) -> list:
    """[(the customer's words, the action or None)] of a list written right after the buttons: "...: punch, kick, jump", "(אגרוף, בעיטה)", "for punching and kicking". An item the kit has no
    word for stays, in the customer's words. [] when no list follows or none of it is an action."""
    m = re.match(r'[^:()\-–—.!?\n;,]{0,30}?(?:[:(\-–—]|,\s*(?=(?:אחד|אחת|one|واحد)\s)|(?<=\s)(?=(?:אחד|אחת)\s+ל|one\s+(?:for|to)\s)|(?<=\s)(?=ל[^\s,]+\s*(?:,|ו))|(?<=\s)for\s)', tail, re.I)
    if not m:
        return []
    body = tail[m.end():]
    cut = _SENTENCE.search(body)
    body = (body[:cut.start()] if cut else body).split(')')[0]
    out = []
    for raw in _SPLIT.split(body.strip()):
        item = _ITEM_TAIL.sub('', _ITEM_LEAD.sub('', raw.strip())).strip()
        if not item or len(item.split()) > 4:
            break
        out.append((item, _what(item)))
    return out if any(k for _w, k in out) else []


def asked(request: str) -> dict | None:
    """{'count': the number of buttons to build or None, 'asked': the customer's number (over 4 too) or None, 'words': what each does, in the customer's words, 'kinds': the actions known among them},
    or None when the request says nothing clear about action buttons.

    A number is taken ONLY when it plainly belongs to in-game action buttons: it stands right on "action / attack / fight buttons", or on "buttons" followed by a list of that length whose items
    are all actions. Everything else gives no number: a wrong one makes a correct game lose a button in a paid repair, and the code writer reads the whole request itself."""
    text = (request or '').replace('’', "'")
    counts, unclear, listed, singles = set(), False, [], []
    for m in _MENTION.finditer(text):
        before, after = text[:m.start('noun')], text[m.end():]
        clause_start = max((b.end() for b in P._CLAUSE_BREAK.finditer(text[:m.start()])), default=0)
        qualifier = _QUALIFIER.match(after)
        rest = after[qualifier.end():] if qualifier else after
        around = (m.group('mid') or '') + ' ' + ' '.join(after.split()[:2]).split(':')[0].split('(')[0]
        if _negated(text, m.start()) or _OTHER_KIND.search(around) or re.search(r'תפריט|menu|القائمة', text[clause_start:m.start()], re.I):
            continue
        is_action = bool(qualifier) or bool(_ACTION_MID.search(m.group('mid') or before[-20:]))
        items = _listed(rest)
        num = m.group('num')
        value = (int(num) if num.isdigit() else _NUMBER_OF.get(num.lower())) if num else None
        if value is None and re.search(r'زر[ّ]?ين$', m.group('noun')):
            value = 2
        if value is None and _AFTER_ONE.match(after):
            value = 1
        acts = [(w, k) for w, k in items if not _DIRECTION.search(w)]
        if value is not None and len(acts) > value and sum(1 for _w, k in acts if k) <= value:
            acts = acts[:value]          # "3 action buttons: punch, kick, jump, with 5 enemies": the rest is the sentence going on
        if acts:
            listed.append(acts)
        if value is None:
            continue
        all_actions = len(items) == value and all(k for _w, k in items)
        if not (is_action or all_actions):          # "3 buttons" alone may be a menu, a puzzle, a piano
            continue
        head = text[:m.start('num')] if num else before
        if _VAGUE_BEFORE.search(head) or _RANGE_BEFORE.search(head) or _VAGUE_AFTER.match(rest):
            unclear = True
        elif value > 0:
            counts.add(value)
    for m in _SINGLE.finditer(text):
        word = m.group('he') or m.group('en') or m.group('ar')
        what = _what(word)
        if what and not _negated(text, m.start()) and what not in [k for _w, k in singles]:
            singles.append((word, what))
    items = max(listed, key=len) if listed else []
    count = next(iter(counts)) if len(counts) == 1 and not unclear else None
    if count is not None:
        named = [k for _w, k in items if k]
        added = [_what(m.group('en') or m.group('he')) for m in _ADDED.finditer(text) if not _negated(text, m.start())]
        if len(items) > count or any(k not in named for k in added):
            count = None
    if not items:
        items = singles
    if count is None and not items:
        return None
    return {'count': min(count, MOST) if count else None, 'asked': count, 'words': [w for w, _k in items][:MOST], 'kinds': [k for _w, k in items if k][:MOST]}


# ---- what the code writer is told ---------------------------------------------------------------------------------------------------------------------------
SYSTEM_BUTTONS = """
ACTION BUTTONS: a game may have UP TO FOUR. controls.buttons names them 'action', 'action2', 'action3', 'action4', each with a short label and an aria. The new ones are read as the first two are
(input.action3, input.action4, input.pressed('action3'), g.meter('action3', v)); on a computer they are the keys C and V. The kit lays them out under the right thumb.
EVERY BUTTON DOES ITS OWN THING WITH ITS OWN MOTION, never two buttons with one motion: a punch is s.p.act('punch'), a kick s.p.act('kick'), a jump s.p.jump(), a guard s.p.hold('block') in every step the
button is held, a heavy strike s.p.act('special'); anything else (a shot, a slash, a throw) is a move of the hero you name in "sprites" "moves" and play with s.p.act(its name).
When the request carries "action_buttons" it decides how many buttons there are and what each does, also where another note names a different mapping."""


def note(reading: dict) -> dict:
    """The request's `action_buttons` for the code writer."""
    count, what = reading['count'], reading['words']
    rule = []
    if count:
        rule.append(f'Declare EXACTLY {count} action buttons in controls.buttons ({", ".join(NAMES[:count])}); direction controls are apart and do not count.')
    if what:
        rule.append(f'The customer asked for these actions, one button each, in this order: {", ".join(what)}.')
    if count and reading['asked'] > MOST:
        rule.append(f'The customer asked for {reading["asked"]} buttons and a game has at most {MOST}: build {MOST}, the most important ones.')
    rule.append('Each button plays a different motion of the player.')
    return {'count': count, 'customer_asked_for': reading['asked'], 'does': what, 'rule': ' '.join(rule)}


# ---- the motions they need ------------------------------------------------------------------------------------------------------------------------------------
_MOTION = {'punch': 'strike-a', 'kick': 'strike-b', 'jump': 'jump', 'block': 'block', 'special': 'special', 'crouch': 'crouch', 'dash': 'run'}
_SPORT_MOTION = {'kick': 'strike-a', 'throw': 'strike-b'}          # game_motion.SPORT_STRIKES


def needed(reading: dict | None, genre: str) -> list:
    """The motions the asked buttons need, in the order asked. An action Google's clips have no state for is a move of the role, which the code writer names."""
    out = []
    for kind in (reading or {}).get('kinds', []):
        motion = (_SPORT_MOTION if genre == 'sport' else {}).get(kind) or _MOTION.get(kind)
        if motion and motion not in out:
            out.append(motion)
    return out


# ---- what the play showed -------------------------------------------------------------------------------------------------------------------------------------
_SAME = {'strike-a': 'punch', 'action': 'punch', 'strike-b': 'kick'}
_STANDING = ('idle', 'walk', 'run', 'hit', 'fall', 'get-up', 'win', 'strike', 'hurt', 'down', 'up')
_NO_MOTION_OF_ITS_OWN = ('pass', 'shoot')          # a ball game has no clip of these: the kick is what the character can show


def _words_of(rows: list, idle: set) -> set:
    """What one press asked of the player: what the actor was told (by='actor'); only a game without an actor is judged by the states it posed."""
    real = [r for r in rows if r['w'] not in _STANDING and (r['by'], r['w']) not in idle]
    return {_SAME.get(r['w'], r['w']) for r in ([r for r in real if r['by'] == 'actor'] or real)}


def _shown(rows: list, idle: set) -> set:
    """What the player SEES for one press: the motion whose video the kit chose (physics.js find(), 'm'), else the word asked. Two words that play one clip are one motion."""
    real = [r for r in rows if r['w'] not in _STANDING and (r['by'], r['w']) not in idle]
    return {_SAME.get(r.get('m') or r['w'], r.get('m') or r['w']) for r in ([r for r in real if r['by'] == 'actor'] or real)}


def presses(measures: dict) -> dict | None:
    """probe._real_controls's measures['button_actions'] of the pass that made it: {'idle': [...], 'buttons': [{'button', 'asked': [...]}]}, or None when nothing was measured."""
    for m in (measures or {}).values():
        if isinstance(m, dict) and m.get('button_actions'):
            return m['button_actions']
    return None


def _read_by_the_code(name: str, code: str) -> bool:
    return bool(re.search(rf"""(?:pressed\s*\(\s*|\[\s*)['"]{name}['"]|\.{name}(?![\w'"])""", code))


def findings(measures: dict, code: str, reading: dict | None) -> list:
    got = presses(measures)
    if got is None:
        return []
    buttons = got['buttons']
    idle = {(r['by'], r['w']) for r in got['idle']}
    out = []

    def say(kind: str, problem: str, **more) -> None:
        out.append({'kind': kind, 'picture': 'phone_sideways', 'certainty': 'sure', 'problem': problem, **more})
    count, kinds = (reading or {}).get('count'), (reading or {}).get('kinds', [])
    ball = bool(re.search(r'\bsport\s*:\s*true', code or '')) and any(k in _NO_MOTION_OF_ITS_OWN for k in kinds)
    if count and len(buttons) != count:
        say('button_count', f'the customer asked for {count} action buttons and the phone shows {len(buttons)}: declare exactly {count} in controls.buttons ({", ".join(NAMES[:count])}), each with its own action', want=count, have=len(buttons))
    dead = [b['button'] for b in buttons if b['button'] and not _words_of(b['asked'], idle) and not _read_by_the_code(b['button'], code)]
    if dead:
        say('button_dead', f'the game never reads {", ".join(dead)}: a press does nothing. Read input.pressed(...) for every button and give it its own action')
    seen: dict = {}
    for b in buttons:
        words = frozenset(_shown(b['asked'], idle))
        if words:
            seen.setdefault(words, []).append(b['button'])
    for words, names in seen.items():
        if len(names) > 1 and not (ball and words <= {'kick', 'punch'} and len(names) == 2):
            say('buttons_same_motion', f'the buttons {" and ".join(names)} play the same motion ({", ".join(sorted(words))}): give each button its own action and motion')
    return out


# ---- what the customer reads ----------------------------------------------------------------------------------------------------------------------------------
LINES = {
    'he': {'button_count': 'כפתורי פעולה שביקשתם: {want}. במשחק: {have}.', 'button_dead': 'יש במשחק כפתור פעולה שלא עושה כלום.', 'buttons_same_motion': 'שני כפתורים במשחק מפעילים אצל הדמות את אותה תנועה.',
           'more': 'ביקשתם {want} כפתורי פעולה; במשחק יש מקום ל־4 לכל היותר.', 'no_clip': 'אין עדיין סרטון תנועה של {what}: בלחיצה הדמות נשארת בתמונת העמידה, ולא עושה תנועה אחרת במקומה.'},
    'en': {'button_count': 'Action buttons you asked for: {want}. In the game: {have}.', 'button_dead': 'The game has an action button that does nothing.', 'buttons_same_motion': 'Two buttons of the game give the character the same motion.',
           'more': 'You asked for {want} action buttons; a game has room for 4 at most.', 'no_clip': 'There is no motion video for {what} yet: on a press the character stays in its standing picture and no other motion is played instead.'},
    'ar': {'button_count': 'أزرار الحركة المطلوبة: {want}. في اللعبة: {have}.', 'button_dead': 'في اللعبة زر حركة لا يفعل شيئًا.', 'buttons_same_motion': 'زرّان في اللعبة يشغّلان الحركة نفسها للشخصية.',
           'more': 'طلبتم {want} أزرار حركة؛ في اللعبة مكان لأربعة على الأكثر.', 'no_clip': 'لا يوجد بعد فيديو لحركة {what}: عند الضغط تبقى الشخصية في صورة الوقوف، ولا تُشغَّل حركة أخرى بدلها.'},
}
_SAID = {'he': {'punch': 'אגרוף', 'kick': 'בעיטה', 'jump': 'קפיצה', 'block': 'הגנה', 'special': 'מכה מיוחדת', 'crouch': 'התכופפות', 'throw': 'זריקה', 'attack': 'מתקפה', None: 'אחת מפעולות הכפתורים'},
         'en': {'punch': 'a punch', 'kick': 'a kick', 'jump': 'a jump', 'block': 'a guard', 'special': 'the special strike', 'crouch': 'a crouch', 'throw': 'a throw', 'attack': 'an attack', None: 'one of the button actions'},
         'ar': {'punch': 'اللكمة', 'kick': 'الركلة', 'jump': 'القفزة', 'block': 'الدفاع', 'special': 'الضربة الخاصة', 'crouch': 'الانحناء', 'throw': 'الرمية', 'attack': 'الهجوم', None: 'إحدى حركات الأزرار'}}


def without_clip(measures: dict) -> list:
    """The motions a button asked for that the character has no video of (the actor's own answer): [word]."""
    got = presses(measures)
    return sorted({_SAME.get(r['w'], r['w']) for b in (got or {}).get('buttons', []) for r in b['asked'] if r['by'] == 'actor' and r.get('own') is False})


def lines(measures: dict, code: str, reading: dict | None, *, lang: str, video: bool) -> list:
    """The customer's lines about the buttons of the version that ships; [] when all is as asked. `video`: the game's characters move by video (without it "no video" is said elsewhere)."""
    said = LINES.get(lang, LINES['he'])
    out = []
    if reading and reading.get('asked') and reading['asked'] > MOST:
        out.append(said['more'].format(want=reading['asked']))
    out += [said[f['kind']].format(want=f.get('want'), have=f.get('have')) for f in findings(measures, code, reading)]
    if video:
        names = _SAID.get(lang, _SAID['he'])          # a move of the role has an English name of the code writer's: never shown to the customer
        out += [said['no_clip'].format(what=names.get(w, names[None])) for w in without_clip(measures)]
    return list(dict.fromkeys(out))


# ---- one return to the repairer -------------------------------------------------------------------------------------------------------------------------------
def failures_for(verdict: dict) -> list:
    from ..autonomous_core import AcceptanceFailure
    return [AcceptanceFailure(ACCEPTANCE_ID, f"{f['problem']}. Fix only this and keep everything else: the rules, the levels, the look. Name no new sprite. A button that acts only near the ball or with a pickup is fine as it is.", '') for f in verdict['findings']]


class ButtonsReturn(X.PictureReturns):
    failures_for = staticmethod(failures_for)

    def __init__(self, gateway, stage):
        super().__init__(gateway, stage)
        self.record = {'status': 'installed', 'flag': 'owner', 'max_returns': 1, 'looks': [], 'returns': [], 'result': 'unchanged'}
        self.code = ''

    def _reading(self) -> dict | None:
        return asked(self.stage.state.request or '')

    def _found(self) -> list:
        return findings(self._measures(), self.code, self._reading())

    def _look(self, sha: str, purpose: str) -> dict:
        return {'status': 'REVIEWED', 'findings': self._found(), 'not_sure': []}

    def _return(self, core, spec, repo, verdict, result):
        from .builder import CODE_FILE
        passed, candidate, report = super()._return(core, spec, repo, verdict, result)
        if passed:
            self.code = candidate[CODE_FILE]          # what the look after it is of
        return passed, candidate, report

    def _look_is_not_a_gain(self, look: dict, agreed: list, known: list, entry: dict) -> str:
        now, before = [f['kind'] for f in look['findings']], [f['kind'] for f in agreed]
        if presses(self._measures()) is None:
            return 'the buttons of the revision were not measured'
        if set(now) - set(before):
            return 'the revision has a new fault of its buttons: ' + ', '.join(sorted(set(now) - set(before)))
        entry['fixed'] = [k for k in before if k not in now]
        return '' if len(now) < len(before) else 'the buttons are as they were'

    def _report_only(self, result, why: str):
        self.record.update(status='not_run', reason=why)
        return result

    def run(self, core, result, *, resumed_stage: str | None, recovered: bool = False):
        from .builder import CODE_FILE
        self.code = (getattr(result, 'repository', None) or {}).get(CODE_FILE) or ''
        try:
            if getattr(result, 'status', None) == 'ready' and not self._found():
                self.record['status'] = 'nothing_to_return'
                return result
        except Exception as exc:        # noqa: BLE001 -- the game passed and is delivered; a control exception goes up from _failed
            self._failed(exc)
            return result
        out = super().run(core, result, resumed_stage=resumed_stage, recovered=recovered)
        if not self.record['returns']:
            return out
        self.code = out.repository.get(CODE_FILE) or ''
        return dataclasses.replace(out, repair_rounds=int(out.repair_rounds or 0) + len(self.record['returns']))          # the return was a repair round of the build

    def _versions(self, core, result, repo: dict, report):
        if int(result.repair_rounds or 0) >= int(core.max_repair_rounds):
            self.record.update(status='stopped', reason='the build used all its repair rounds')
            return
        short = self._no_time(core)
        if short:
            self.record.update(status='stopped', reason=short)
            return
        found = self._found()
        adopted = self._one_return(core, result, repo, found, [], self._measures())
        self.record['status'] = 'repaired' if adopted else 'revision_rejected'
        if adopted:
            yield adopted[0], adopted[1]

    def say(self, repo: dict) -> None:
        """The customer's lines, on the behaviour row the "ready" message reads, about the version that ships (self._measures() are its chain's)."""
        from .builder import CODE_FILE
        state, row = self.stage.state, self.stage.last_behavior
        art = getattr(state, 'art', None)
        said = lines(self._measures(), repo.get(CODE_FILE) or '', self._reading(), lang=state.lang, video=bool(art is not None and getattr(art, 'motions', None)))
        self.record['reading'] = self._reading()
        self.record['said'] = said
        if row and said:
            self.stage.last_behavior = dict(row, customer_lines=[*(row.get('customer_lines') or []), *(x for x in said if x not in (row.get('customer_lines') or []))])


def install(engine, *, gateway, stage) -> None:
    getattr(engine, 'core', engine).game_buttons_return = ButtonsReturn(gateway, stage)


def _stage(engine) -> ButtonsReturn | None:
    stage = getattr(getattr(engine, 'core', engine), 'game_buttons_return', None)
    return stage if isinstance(stage, ButtonsReturn) else None


def run(engine, result, *, resumed_stage: str | None = None, recovered: bool = False):
    """The worker's call after engine.build. The same object back when the flag is off for this build."""
    stage = _stage(engine)
    return stage.run(getattr(engine, 'core', engine), result, resumed_stage=resumed_stage, recovered=recovered) if stage else result


def say(engine, result) -> None:
    """Called last, when nothing changes the version any more. Never stops a delivery."""
    stage = _stage(engine)
    if stage:
        try:
            stage.say(result.repository)
        except Exception as exc:        # noqa: BLE001 -- the game passed and is delivered; a control exception goes up from _failed
            stage._failed(exc)


def evidence(engine) -> dict:
    stage = _stage(engine)
    return {'game_buttons': dict(stage.record)} if stage else {}
