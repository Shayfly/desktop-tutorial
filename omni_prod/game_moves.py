"""The motions a PERSON in a game has (the owner 2026-12-24: every game with people has at least walk, run, jump, crouch and the other basic movements; the role in the customer's request
decides the rest). The model that writes the game says, per sprite, "human": true|false and up to MAX_MOVES moves of that character's role; code checks the names and the number.
A sprite the model says nothing about keeps the motions its kind always had (game_motion.MOTIONS) and the build result says so. Nothing here is drawn or animated in code.
Videos are one set per sprite ROLE: players who look the same are one sprite drawn many times and share its set; another look (another team's colours) is another sprite with its own set
(tinting one set in code is NOT done: nothing shows it can be done well on Google's pictures).
Tests: tests/test_game_moves.py. Mutations: tests/negative_controls/game_moves.json."""
from __future__ import annotations

import re
import unicodedata

from . import game_motion_catalog as CAT

BASE = ('idle', 'walk', 'run', 'strike-a', 'strike-b', 'jump', 'crouch', 'hit', 'fall', 'get-up')
# the order clips are bought in when a person is in the game: the money and the room end somewhere, and what a game cannot do without comes first
PRIORITY = ('idle', 'walk', 'run', 'strike-a', 'hit', 'strike-b', 'attack', 'fall', 'special', 'jump', 'block', 'win', 'crouch', 'get-up')
SAID = {'strike-a': 'punch', 'strike-b': 'kick'}            # the names a game and a report use for the two strikes
MOVE_PREFIX = 'move-'                                        # a role's own move is motion "move-<name>": its file name stays unambiguous
MAX_MOVES = 3
# The owner 2026-12-27: many motions. A person who can fight or be fought also gets a heavy strike, a guard and a celebration: the kit plays all three (studio.js MOTION_STATES,
# physics.js PLAYS). They are bought after the hero's motions and everybody's walk and run, within the money of the build.
EXTRA, EXTRA_KINDS = ('special', 'block', 'win'), ('hero', 'enemy', 'boss')
MOVE_NAME = re.compile(r'[a-z]{2,16}')
RESERVED = frozenset(BASE) | frozenset(SAID.values()) | {'attack', 'special', 'win', 'block', 'action', 'move'}
WHAT_MIN, WHAT_MAX = 10, 160
PEOPLE_KINDS = ('hero', 'enemy', 'boss', 'npc')             # the kinds that are usually somebody: what an undeclared one is warned about

DESCRIBE = {
    'run': 'runs fast in place to the right, a full running cycle with long strides and pumping arms that ends exactly where it began',
    'strike-a': 'throws one fast straight punch with the right fist and draws it back',
    'strike-b': 'kicks with a full swing of the right leg and brings it back',
    'jump': 'crouches, jumps up, reaches the highest point and lands',
    'crouch': 'bends the knees and crouches down low, and stays crouched',
    'fall': 'is knocked down and falls onto the ground, and stays lying there',
    'get-up': 'is knocked down, lies on the ground, then gets up again and ends in exactly the first standing pose',
    'block': 'raises both arms in front of the face and the body in a tight guard and holds the guard',
}


def parse_characters(raw, *, capped: bool = False) -> dict:
    """{role: {'human': bool, 'alive': True (not a person, moves its own body), 'moves': [{'name', 'what'}], 'refused': [reason]}} from the model's `sprites`: only the sprites that say "human" true or false."""
    out: dict = {}
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict) or not isinstance(item.get('role'), str):
            continue
        if not isinstance(item.get('human'), bool):
            if item.get('alive') is not True:
                continue
            item = {**item, 'human': False, 'alive_only': True}          # "alive" alone says it: it moves and is nobody
        moves, refused, named = [], [], set()
        asked = item.get('moves') if item['human'] else []
        for m in asked if isinstance(asked, list) else []:
            name, what = (m.get('name'), m.get('what')) if isinstance(m, dict) else (None, None)
            if not isinstance(name, str) or not MOVE_NAME.fullmatch(name) or name in RESERVED or name in named:
                refused.append(f'move {str(name)[:30]!r}: a move name is one new lowercase word of 2 to 16 letters, not a base motion')
            elif capped and CAT.needs_engine(name):
                refused.append(f'move {name!r} is not made: it {CAT.needs_engine(name)}')
            elif not isinstance(what, str) or not WHAT_MIN <= len(what.strip()) <= WHAT_MAX:
                refused.append(f'move {name!r}: "what" is {WHAT_MIN} to {WHAT_MAX} characters describing the movement')
            elif len(moves) >= MAX_MOVES:
                refused.append(f'move {name!r}: a character has at most {MAX_MOVES} moves of its own')
            else:
                named.add(name)
                old = m.get('was')
                moves.append({'name': name, 'what': ' '.join(what.split()), **({'was': old} if isinstance(old, str) and MOVE_NAME.fullmatch(old) else {})})
        alive = not item['human'] and item.get('alive') is True
        out[item['role']] = {'human': item['human'], **({'alive': True} if alive else {}), **({'alive_only': True} if item.get('alive_only') and alive else {}), 'moves': moves, **({'refused': refused[:8]} if refused else {})}
    return out


def merge(old: dict, new: dict) -> dict:
    """The characters after another answer of the model (a repair round). A character who was declared a person with moves stays that: its clips are bought under those names and the game may
    already call them, so a later answer never loses one. A move the later answer adds is taken while there is room for it (MAX_MOVES); one there is no room for is reported as refused."""
    out = dict(old)
    for role, rec in new.items():
        was = old.get(role) or {}
        if was.get('human') and rec.get('alive_only'):          # an answer that only says "alive" does not say this person is none: it keeps the ten motions
            continue
        if not was.get('moves'):
            out[role] = {**rec, 'moves': [{'name': m['name'], 'what': m['what']} for m in rec['moves']]} if rec.get('moves') else rec
            continue
        moves, refused, renamed = list(was['moves']), list(was.get('refused', [])), dict(was.get('renamed', {}))
        said_now = {m['name'] for m in rec.get('moves', [])}
        for m in rec.get('moves', []):
            said, m = m.get('was'), {'name': m['name'], 'what': m['what']}
            name = m['name']
            alias, mine = renamed.get(name), next((x for x in moves if x['name'] == name), None)
            if alias and (_same_move(alias['what'], m['what']) or said and said == alias['was']):
                continue
            renamed.pop(name, None)          # an old second name that now means something else
            if mine:
                if said and said != name:
                    refused.append(f'move {name!r}: "was" is ignored, the character already has a move of this name')
                given = any(x['move'] == name for x in renamed.values())
                if not given or _same_move(mine['what'], m['what']):
                    continue
                # the clip bought under this name is another name's now: the new movement gets its own, under a new file name, and the page plays it under this one
                taken = {x['name'] for x in moves} | set(renamed)
                fresh = next((name[:15] + c for c in 'xyzqvw' if name[:15] + c not in taken and name[:15] + c not in said_now), None)
                if fresh and len(moves) < MAX_MOVES:
                    moves.append({'name': fresh, 'what': m['what']})
                else:          # no clip of its own: the page shows the standing picture, never the movement this name no longer means
                    refused.append(f'move {name!r}: it now means another movement, and a character has at most {MAX_MOVES} moves of its own')
                    fresh = ''
                renamed[name] = {'move': fresh, 'what': m['what'], 'was': None}
                continue
            origin = _renamed_from({**m, 'was': said}, moves, renamed, said_now)
            if origin:          # the same movement under a new name: its clip is not bought again, the page plays it under both names (aliased)
                renamed[name] = {'move': origin, 'what': m['what'], 'was': said or origin}
                continue
            if len(moves) < MAX_MOVES:
                moves.append(m)
            else:
                refused.append(f'move {m["name"]!r}: added in a later answer, and a character has at most {MAX_MOVES} moves of its own')
        refused = list(dict.fromkeys(refused + rec.get('refused', [])))[:8]
        out[role] = {'human': True, 'moves': moves, **({'renamed': renamed} if renamed else {}), **({'refused': refused} if refused else {})}
    return out


def _norm(what: str) -> str:
    """A description for comparing: case, spaces and punctuation do not count, every letter of every script does, the order is kept."""
    text = unicodedata.normalize('NFKC', what).casefold()
    text = re.sub(r'[-\u2013\u2212](?=\d)', ' minus ', text)          # a sign changes the movement; so do the other symbols and arrows, which stay
    return ' '.join(''.join(' ' if unicodedata.category(c)[0] in 'PZC' else c for c in text).split())


def _same_move(a: str, b: str) -> bool:
    return bool(_norm(a)) and _norm(a) == _norm(b)          # nothing left to compare is never the same


def _renamed_from(m: dict, moves: list, renamed: dict, said_now: set) -> str | None:
    """The move this new name is another name of, or None (it is a movement of its own and gets its own clip): the model says so ("was": a name the character had, that this answer no longer
    uses and that no other name has taken), or the description is that of exactly one move."""
    was = m.get('was')
    if was:
        origin = (renamed.get(was) or {}).get('move') or (was if was in {x['name'] for x in moves} else None)
        return origin if origin and was not in said_now and not any(x['was'] == was for x in renamed.values()) else None
    same = [x['name'] for x in moves if _same_move(x['what'], m['what'])]
    return same[0] if len(same) == 1 else None


def aliased(motions: dict, report: dict) -> dict:
    """The motions of the page: a renamed move (merge) is also found under its new name, with the clip that was bought under the old one. The files and the report are not changed."""
    out = dict(motions)
    for role, rec in (report.get('characters') or {}).items():
        bought, by = motions.get(role) or {}, dict(motions.get(role) or {})
        own = {m['name'] for m in rec.get('moves', [])}
        for new, alias in (rec.get('renamed') or {}).items():
            key, target = MOVE_PREFIX + new, MOVE_PREFIX + alias['move']
            if new in own:          # the name means another movement than the clip bought under it
                by.pop(key, None)
            if target in bought:
                by[key] = dict(bought[target])
        if role in out:
            out[role] = by
    return out


def record(report: dict, role: str) -> dict | None:
    """What was declared about this role (the builder declares the cartoon of the customer's photo, 'hero', a person: it has no sprite entry of its own)."""
    return (report.get('characters') or {}).get(role)


def is_person(report: dict, role: str) -> bool:
    return bool((record(report, role) or {}).get('human'))


def is_alive(report: dict, role: str) -> bool:
    return bool((record(report, role) or {}).get('alive'))


def wanted(report: dict, role: str, kind, genre: str) -> tuple:
    """Every motion this character is to have. Not a person: what its kind always had. A person: BASE, what its kind had besides (a fighter's special, a boss's special, the hero's win) and its moves.
    A person's "attack" is the punch: it is not bought twice."""
    from .game_motion import ALIVE, MOTIONS, motions_for
    old = motions_for(kind, genre)
    rec = record(report, role)
    if planned := (report.get('motion_plan') or {}).get(role):          # game_motion_plan: what the request asks and the game plays, and nothing else
        return tuple(planned['motions'])
    if kind == 'pose':
        return old
    if not (rec or {}).get('human'):
        return ALIVE if (rec or {}).get('alive') and kind not in MOTIONS else old
    if kind not in PEOPLE_KINDS:
        return old
    more = tuple(m for m in old if m not in BASE and m != 'attack')
    from .game_roster import GENRES
    states = BASE + more
    kind_of_game = (report.get('video') or {}).get('motion_set')          # game_motion_catalog: the build says it; this kind of game buys only its own
    if genre not in GENRES and kind_of_game is not None:          # a fighting game with a roster has its own list (game_roster), asked about with the owner
        if kind in EXTRA_KINDS:
            states += tuple(m for m in EXTRA if m not in states)
        states = tuple(m for m in states if m in CAT.GENRES[kind_of_game]['states'])
    if role == 'hero' or kind == 'hero' and genre not in GENRES:          # OMNI_GAME_BUTTONS: what the customer's buttons do is bought also when the kind of game would not ask it
        states += tuple(m for m in report.get('button_motions') or () if m not in states)
    return states + tuple(MOVE_PREFIX + m['name'] for m in rec['moves'])


def describe(report: dict, role: str, motion: str, genre: str = '') -> str | None:
    """The words Google is asked with for this person's motion, or None: the ones of the genre (a fighting genre's own words for its strikes, jump and fall stay: they say what a fighter does)."""
    rec = record(report, role)
    if not (rec or {}).get('human'):
        return None
    if motion.startswith(MOVE_PREFIX):
        return next((m['what'] for m in rec['moves'] if MOVE_PREFIX + m['name'] == motion), None)
    from .game_roster import GENRES
    return None if motion in GENRES.get(genre, {}).get('describe', {}) else DESCRIBE.get(motion)


def rank(motion: str) -> int:
    return PRIORITY.index(motion) if motion in PRIORITY else len(PRIORITY)


def move_names(report: dict) -> list:
    """The names of every role move of the game: the page needs them, so that a move whose video did not come is drawn standing and is never an error."""
    return sorted({n for r in (report.get('characters') or {}).values() for n in [*(m['name'] for m in r.get('moves', [])), *(r.get('renamed') or {})]})


def said(motion: str) -> str:
    return SAID.get(motion, motion.removeprefix(MOVE_PREFIX))


_BUTTON = re.compile(r"""\bname\s*:\s*['"]action[234]?['"]""")
_NOT_A_PRESS = ('idle', 'walk', 'run', 'win', 'hit', 'fall', 'get-up')      # motions no button of a player asks for: they do not make a button visible
_PLAYS = re.compile(r"""['"](punch|kick|strike-a|strike-b|attack|special|action|jump|crouch)['"]""")


def slides(art) -> bool:
    """A declared person with a picture and neither a walk nor a run video: the game will move that picture over the ground (the page plays one of the two for the other)."""
    pictured = set(art.sprites) | ({'hero'} if art.hero else set())
    kinds = {r['role']: r.get('kind') for r in art.report.get('roles') or ()} | ({'hero': 'hero'} if art.hero else {})
    return any(is_person(art.report, r) and kinds.get(r) in PEOPLE_KINDS and not {'walk', 'run'} & set(art.motions.get(r, {})) for r in pictured)


def dead_button(art, code: str) -> bool:
    """The game has an action button and the player's character has no video of any action."""
    players = [r['role'] for r in art.report.get('roles') or () if r.get('kind') == 'hero'] + (['hero'] if art.hero else [])
    return bool(_BUTTON.search(code or '')) and not any(m not in _NOT_A_PRESS for r in players for m in art.motions.get(r, {}))


def gaps(art, code: str) -> list:
    """What the owner is told, loudly, about characters and buttons that will look broken: a person without a walk or a run video (it slides), a person without another base motion, a character nobody
    declared that has no walk, and a button with no visible movement. A static reading of the art and the code, not a play of the game. [] when the video step never ran."""
    if not art.report.get('video'):
        return []
    genre = art.report['video'].get('genre') or 'action'
    kinds = {r['role']: r.get('kind') for r in art.report.get('roles') or ()} | ({'hero': 'hero'} if art.hero else {})
    pictured = set(art.sprites) | ({'hero'} if art.hero else set())
    out = []
    for role in sorted(pictured):
        kind, has = kinds.get(role), set(art.motions.get(role, {}))
        rec = record(art.report, role)
        for why in (rec or {}).get('refused', []):
            out.append(f'{role}: {why}')
        if rec and rec.get('human') and kind in PEOPLE_KINDS:
            missing = [m for m in wanted(art.report, role, kind, genre) if m not in has]
            if missing:
                slides = [m for m in ('walk', 'run') if m in missing]
                out.append(f'{role} is a person and has no video for: {", ".join(said(m) for m in missing)}' + (' (it will SLIDE: no walk and no run)' if len(slides) == 2 else ''))
        elif rec and rec.get('human') and kind and kind not in PEOPLE_KINDS and kind != 'pose':
            out.append(f'{role} is declared a person and is of the kind {kind}: it gets no person motions (no walk, no run). If it should move, the game has to name it npc or enemy')
        elif rec is None and kind in PEOPLE_KINDS and not {'walk', 'run'} & has:
            out.append(f'{role} has no walk video and was not declared a person or not: if it is a person it will SLIDE')
    if _BUTTON.search(code or ''):
        if dead_button(art, code):
            out.append('the game has an action button and the player\'s character has no video of any action: a press shows NO movement')
        elif not _PLAYS.search(_BUTTON.sub('', code)) and not any(f"'{n}'" in code or f'"{n}"' in code for n in move_names(art.report)):
            out.append('the game has an action button and its code never names an action motion (punch, kick, jump, ...): a press may show NO movement')
    return out
