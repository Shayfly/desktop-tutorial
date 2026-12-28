"""The motion plan of a game with video: what each character is bought, decided before any of it is bought (the owner 2026-12-28: every character has a stated set of motions, so no video is paid
for a motion nobody asked for and the game never plays).

The customer's meaning is read by the MODEL, never by word lists: the code writer's answer (no extra call) lists per character the motions the request asks for, each with words copied from the
request, and how many stages the request states. Code only checks that the words are there. The other half of the plan is what the game really plays, read from the game's own code, which is what
the kit runs. A character the model says nothing verifiable about gets the base set of its role and the report says so: never nothing.
Planned: the people of the kinds hero, enemy and boss, in a game that buys from the capped video provider and is neither a fight with a roster nor a ball game. Everything else is bought as before.
Tests: tests/test_game_motion_plan.py. Mutations: tests/negative_controls/game_motion_plan.json."""
from __future__ import annotations

import logging
import re

from . import game_moves as MV

LOG = logging.getLogger('omni.game_motion_plan')
PLANNED = ('hero', 'enemy', 'boss')
BASE = ('idle', 'walk', 'hit', 'fall')
STRIKES = ('strike-a', 'strike-b')
# the words the model answers with, as the motions they are bought under (a move of the role is its own name)
ASKABLE = {**{m: m for m in ('idle', 'walk', 'run', 'jump', 'crouch', 'block', 'special', 'hit', 'fall', 'get-up', 'win', 'strike-a', 'strike-b')}, 'punch': 'strike-a', 'kick': 'strike-b'}
FOE_WORDS = ('punch', 'kick')          # Studio.foes(g) without `words` (game_free/physics.js FOES)
NAME_CHARS = 30

ASK = ('WHICH VIDEOS ARE MADE (this replaces what is said above of the motions a person gets): read customer_request. In EVERY sprite of a character with "human": true (the photo hero\'s '
       '"sprites" entry too) add "asked": [{"motion": "idle"|"walk"|"run"|"punch"|"kick"|"jump"|"crouch"|"block"|"special"|"hit"|"fall"|"get-up"|"win"|the name of one of its "moves", "quote": the '
       'words of customer_request that ask this character, or the group it is of, for that motion, copied letter for letter}], [] when the request asks it for none. List every motion the request '
       'asks of it and none it does not ask ("punch" for one plain blow). Add "name": what the request calls this character. A video is made of: what is listed; idle, walk, hit and fall; for the hero '
       'also every motion your code makes it do; for an enemy and a boss also the strikes your code gives them (Studio.foes "words"); and a boss\'s "moves". Every other motion DOES NOT EXIST for that '
       'character: your code never makes it do one (an enemy with no "jump" never jumps; give Studio.foes only the strikes its opponents have). When the request states how many stages or levels the '
       'game has, add to your JSON "stage_count": {"number": N, "quote": those words, letter for letter} and write that many; the studio draws one background for each.')


def _words(text) -> str:
    return ' '.join(str(text or '').split()).casefold()


def _quoted(quote, requests) -> bool:
    return isinstance(quote, str) and len(_words(quote)) >= 2 and any(_words(quote) in _words(r) for r in requests)


def read_asks(data, requests) -> dict:
    """{role: {'said': the answer holds a list for it, 'asked': {motion: quote}, 'refused': [why], 'name': str|None}} from the answer's `sprites` and `photo_hero`. `requests`: the texts a quote
    may be copied from. An entry whose quote is not in them, or whose motion is no motion of the character, is refused and said."""
    out: dict = {}
    data = data if isinstance(data, dict) else {}
    raw = data.get('sprites')
    for item in [*(raw if isinstance(raw, list) else []), data.get('photo_hero')]:
        if not isinstance(item, dict) or not isinstance(item.get('role'), str) or item.get('human') is not True:
            continue
        moves = [m.get('name') for m in item.get('moves') if isinstance(m, dict)] if isinstance(item.get('moves'), list) else []
        listed, name = item.get('asked'), item.get('name')
        row = {'said': isinstance(listed, list), 'asked': {}, 'refused': [], 'name': ' '.join(name.split())[:NAME_CHARS] if isinstance(name, str) and name.strip() else None}
        for entry in listed if isinstance(listed, list) else []:
            motion, quote = (entry.get('motion'), entry.get('quote')) if isinstance(entry, dict) else (None, None)
            known = ASKABLE.get(motion) if isinstance(motion, str) else None
            if known is None and isinstance(motion, str) and motion in moves:
                known = MV.MOVE_PREFIX + motion
            if known is None:
                row['refused'].append(f'{str(motion)[:30]!r} is no motion of this character')
            elif not _quoted(quote, requests):
                row['refused'].append(f'{motion}: its words are not in the request')
            else:
                row['asked'][known] = quote
        out[item['role']] = row
    return out


def merge_asks(old: dict, new: dict) -> dict:
    """A later answer adds; it never takes back what an earlier one showed with the customer's words."""
    out = dict(old)
    for role, row in new.items():
        was = out.get(role)
        out[role] = row if was is None else {'said': was['said'] or row['said'], 'asked': {**was['asked'], **row['asked']}, 'refused': row['refused'] if row['said'] else was['refused'],
                                             'name': row['name'] or was['name']}
    return out


def read_stages(data, requests, most: int) -> int | None:
    """How many stages the request states, by the model's "stage_count" whose words are in the request, at most `most`; None: unknown."""
    from .game_free.buttons import _says
    stated = data.get('stage_count') if isinstance(data, dict) else None
    if stated is None:
        return None
    number, quote = (stated.get('number'), stated.get('quote')) if isinstance(stated, dict) else (None, None)
    if type(number) is not int or number < 1 or not _quoted(quote, requests) or not _says(number, quote):
        LOG.warning('game motion plan: the stated number of stages is not used (%r): its words are not in the request or say another number', number)
        return None
    return min(number, most)


# ---- what the game really plays: read from its own code, which is what the kit runs ----------------------------------------------------------------------------
_LITERAL = re.compile(r"""(['"`])(punch|kick|strike-a|strike-b|attack|action|throw|special|jump|crouch|block|win|run)\1""")
_PLAYED_AS = {'punch': 'strike-a', 'attack': 'strike-a', 'action': 'strike-a', 'kick': 'strike-b', 'throw': 'strike-b'}
_NOT_A_MOTION = re.compile(r"""\b(?:pressed|meter)\s*\(\s*['"][\w-]*['"]|\bname\s*:\s*['"][\w-]*['"]|\baudio\s*\.\s*\w+\s*\(\s*['"][\w-]*['"]""")
_FOE_WORDS = re.compile(r'\bwords\s*:\s*\[([^\]]*)\]')


def hero_plays(code: str) -> list:
    """The motions the code can make the player's character do beyond the base set: every motion it names (not the name of a button or of a sound), a jump it calls and a run speed it gives.
    Generous on purpose: a motion the kit will play is never missing without a word."""
    code = _NOT_A_MOTION.sub(' ', code or '')
    got = [_PLAYED_AS.get(m[2], m[2]) for m in _LITERAL.finditer(code)]
    got += ['jump'] if re.search(r'\.jump\s*\(', code) else []
    got += ['run'] if re.search(r'\brun\s*:', code) else []
    return list(dict.fromkeys(got))


def foe_words(code: str) -> list:
    """The strikes the kit's opponents choose from: the `words` lists of the code, else the kit's own two."""
    got = [w for m in _FOE_WORDS.finditer(code or '') for w in re.findall(r"""['"]([a-z-]+)['"]""", m[1])]
    return list(dict.fromkeys(got or FOE_WORDS))


def plan(characters: dict, kinds: dict, code: str, needed, asks: dict, before: dict | None = None) -> dict:
    """{role: {'kind', 'name', 'motions': [to be made], 'asked': [the ones the request asks], 'fallback': why only the base set of the role stands for the request, or None}} for every planned
    character. `needed`: the motions of the action buttons (buttons.needed). `before`: the plan of an earlier round: nothing in it is taken back."""
    out = {role: dict(row) for role, row in (before or {}).items()}
    words = foe_words(code)
    foe_plays = [ASKABLE.get(w, MV.MOVE_PREFIX + w) for w in words]
    for role, rec in (characters or {}).items():
        kind = kinds.get(role)
        if kind not in PLANNED or not rec.get('human'):
            continue
        said = asks.get(role)
        asked = list((said or {}).get('asked', {}))
        own = [MV.MOVE_PREFIX + m['name'] for m in rec.get('moves', [])]
        if kind == 'hero':
            more = [*hero_plays(code), *(needed or ()), *own]
        else:          # the strikes the request asks of him; asked none: the ones the code gives the opponents
            strikes = [] if any(m in STRIKES for m in asked) else [m for m in foe_plays if m in STRIKES]
            strikes += [m for m in foe_plays if m not in STRIKES and (not m.startswith(MV.MOVE_PREFIX) or m in own)]
            more = [*strikes, *(own if kind == 'boss' else ())]
        was = out.get(role) or {}
        motions = list(dict.fromkeys([*was.get('motions', []), *BASE, *asked, *more]))
        why = None
        if not was.get('asked'):
            if said is None or not said['said']:
                why = 'the model gave no list of what the request asks of this character'
            elif said['refused'] and not asked:
                why = 'nothing the model listed could be shown with the words of the request: ' + '; '.join(said['refused'][:3])
        for refused in (said or {}).get('refused', []):
            LOG.error('game motion plan: %s: not taken as asked: %s', role, refused)
        if why:
            LOG.error('game motion plan: %s (%s) gets the base set of its role: %s', role, kind, why)
        order = (*MV.BASE, 'special', 'block', 'win')
        out[role] = {'kind': kind, 'name': (said or {}).get('name') or was.get('name'), 'motions': sorted(motions, key=lambda m: order.index(m) if m in order else len(order)),
                     'asked': list(dict.fromkeys([*was.get('asked', []), *asked])), 'fallback': why}
    return out


def asked_first(jobs: list, planned: dict) -> list:
    """The character clips the request asks for before every one it does not; inside each group the order stands, and a moving background keeps its place."""
    asked = {(role, m) for role, row in (planned or {}).items() for m in row['asked']}
    motions = iter(sorted((j for j in jobs if j[0] == 'motion'), key=lambda j: (j[1], j[3]) not in asked))
    return [next(motions) if j[0] == 'motion' else j for j in jobs]


def early_moves(planned: dict) -> set:
    """(role, motion) of a boss's own moves that the request asks for: they are bought with everybody's walk, not last."""
    return {(role, m) for role, row in (planned or {}).items() if row['kind'] == 'boss' for m in row['asked'] if m.startswith(MV.MOVE_PREFIX)}


# ---- what is said: before the clips are bought, and after ----------------------------------------------------------------------------------------------------
# the names of assets/app.js characterMotionNames (tests/test_game_motion_plan.py holds the two together)
NAMES = {'he': {'idle': 'עמידה', 'walk': 'הליכה', 'run': 'ריצה', 'jump': 'קפיצה', 'crouch': 'התכופפות', 'block': 'חסימה', 'strike-a': 'מכה 1', 'strike-b': 'מכה 2', 'attack': 'תקיפה',
                'special': 'מהלך מיוחד', 'hit': 'ספיגת פגיעה', 'win': 'ניצחון', 'fall': 'נפילה', 'get-up': 'קימה'},
         'en': {'idle': 'standing', 'walk': 'walk', 'run': 'run', 'jump': 'jump', 'crouch': 'crouch', 'block': 'block', 'strike-a': 'strike 1', 'strike-b': 'strike 2', 'attack': 'attack',
                'special': 'special move', 'hit': 'taking a hit', 'win': 'win', 'fall': 'fall', 'get-up': 'getting up'},
         'ar': {'idle': 'وقوف', 'walk': 'مشي', 'run': 'ركض', 'jump': 'قفز', 'crouch': 'انحناء', 'block': 'صد', 'strike-a': 'ضربة 1', 'strike-b': 'ضربة 2', 'attack': 'هجوم',
                'special': 'حركة خاصة', 'hit': 'تلقي ضربة', 'win': 'فوز', 'fall': 'سقوط', 'get-up': 'نهوض'}}
SAY = {'he': {'head': 'תוכנית התנועות, לפני שנקנה סרטון: עד {n} סרטוני דמויות{usd}, ו-{s} רקעים. תנועה שמורה של דמות שמורה לא נקנית שוב. כדי להוסיף או להוריד: עצרו את הבנייה וכתבו מה.',
              'usd': ' (הערכת עלות {usd} דולר)', 'base': 'לא נקראה בקשה מאומתת: נקנה סט הבסיס לפי התפקיד', 'line': '{name}: {motions} ({n})',
              'after': '{name}: ביקשתם {asked}, נקנו {bought}, הגיעו {arrived}', 'failed': '. חסרים: {what}'},
       'en': {'head': 'The motion plan, before any clip is bought: up to {n} character clips{usd}, and {s} backgrounds. A saved motion of a saved character is not bought again. To add or drop: stop the build and write what.',
              'usd': ' (estimated cost {usd} USD)', 'base': 'no verified request was read: the base set of the role is bought', 'line': '{name}: {motions} ({n})',
              'after': '{name}: asked {asked}, bought {bought}, arrived {arrived}', 'failed': '. Missing: {what}'},
       'ar': {'head': 'خطة الحركات قبل شراء أي مقطع: حتى {n} مقطع شخصيات{usd}، و{s} خلفيات. الحركة المحفوظة لشخصية محفوظة لا تُشترى مرة أخرى. للإضافة أو الحذف: أوقفوا البناء واكتبوا ماذا.',
              'usd': ' (التكلفة التقديرية {usd} دولار)', 'base': 'لم يُقرأ طلب مُتحقَّق منه: تُشترى المجموعة الأساسية حسب الدور', 'line': '{name}: {motions} ({n})',
              'after': '{name}: طلبتم {asked}، اشتُري {bought}، وصل {arrived}', 'failed': '. الناقص: {what}'}}


def said(motion: str, lang: str) -> str:
    return NAMES[lang].get(motion, motion.removeprefix(MV.MOVE_PREFIX))


def plan_lines(planned: dict, lang: str, *, clip_usd, stages: int) -> list:
    """The list the owner reads before the clips are bought: a head, then one line per character (each within the 600 characters of a live-log line)."""
    words = SAY[lang]
    n = sum(len(row['motions']) for row in planned.values())
    usd = '' if clip_usd is None else words['usd'].format(usd=f'{clip_usd * n:.2f}')
    out = [words['head'].format(n=n, usd=usd, s=stages)]
    for role, row in planned.items():
        line = words['line'].format(name=row.get('name') or role, motions=', '.join(said(m, lang) for m in row['motions']), n=len(row['motions']))
        out.append((line + (f" [{words['base']}]" if row.get('fallback') else ''))[:600])
    return out


def outcome(planned: dict, report: dict, motions: dict, paid) -> list:
    """Per character: {'role', 'name', 'asked', 'planned', 'bought', 'arrived', 'failed': [{'motion', 'reason'}]}. `paid(role, motion)`: this build's journal holds a paid clip of it."""
    video = report.get('video') or {}
    why = {(x.get('role'), x.get('motion')): x.get('reason') for x in video.get('not_asked', []) if 'role' in x}
    why.update({(x.get('role'), x.get('motion')): x.get('reason') for x in report.get('motions_failed', [])})
    out = []
    for role, row in planned.items():
        arrived = [m for m in row['motions'] if m in motions.get(role, {})]
        failed = [{'motion': m, 'reason': str(why.get((role, m)) or why.get((role, None)) or video.get('blocked') or video.get('error') or video.get('not_asked_reason') or 'no video came back')[:200]}
                  for m in row['motions'] if m not in arrived]
        out.append({'role': role, 'name': row.get('name'), 'asked': list(row['asked']), 'planned': list(row['motions']), 'bought': [m for m in row['motions'] if paid(role, m)],
                    'arrived': arrived, 'failed': failed})
    return out


def outcome_lines(rows: list, lang: str) -> list:
    words = SAY[lang]
    out = []
    for r in rows:
        line = words['after'].format(name=r['name'] or r['role'], asked=len(r['asked']), bought=len(r['bought']), arrived=len(r['arrived']))
        if r['failed']:
            line += words['failed'].format(what='; '.join(f"{said(f['motion'], lang)} ({f['reason'][:80]})" for f in r['failed']))
        out.append(line[:600])
    return out
