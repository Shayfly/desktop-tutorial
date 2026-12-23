"""A fighting game with a roster (the owner 2026-12-23: a full game is at least 8 fighters, and the player chooses one of them in a menu, like Mortal Kombat or Street Fighter).

Only a build that already buys Google's videos (OMNI_GAME_VIDEO=owner, the owner's account: game_studio_art.ArtPlan.video) and whose request plainly asks for a fighting game comes here; every other
request and every other account runs exactly as before. What is here:
- which request is a fighting game (`is_fight`), the names of its fighters and what the model must answer (`problems`, `note`);
- the ONE set of motions every fighter gets, the player's and the opponents' alike (`fight_motions`: 7 or 10, a parameter);
- what is bought and in which order (`plan`): whole rounds, one motion for EVERY fighter in each round, so the fighters are always at one level; a round that does not fit is not begun;
- what each fighter has and misses, with the reason (`summary`).
The names of the fighters are fixed (fighter-1, fighter-2, ...): the provider's journal finds a paid picture or clip by its role, so a build that goes on after a stop finds what it paid for.
The choosing screen itself is the kit's (game_free/roster.js). Tests: tests/test_game_roster.py, tests/test_game_roster_browser.py. Mutations: tests/negative_controls/game_roster.json."""
from __future__ import annotations

import re
from decimal import Decimal

ROSTER_MIN, ROSTER_MAX = 8, 12
FIGHTER_KINDS = ('hero', 'enemy', 'boss')            # the kinds that get motions: in a fighting game each of them is a fighter with the same set
FIGHTER_RE = re.compile(r'fighter-([1-9][0-9]?)')

# The order is the order of the rounds: what a fight cannot do without comes first.
CORE = ('idle', 'walk', 'strike-a', 'hit', 'strike-b', 'fall', 'special')
MORE = ('jump', 'block', 'win')
SETS = {7: CORE, 10: CORE + MORE}
STRIKES = ('strike-a', 'strike-b', 'special')
FIGHT_SET = 7                                         # the owner was asked about 10 (2026-12-23); until he answers it is 7

DESCRIBE = {
    'idle': 'stands in a fighting stance with the fists up, breathing and shifting its weight a little, then returns to exactly the first pose',
    'walk': 'steps forward to the right in its fighting stance, walking in place, a full step cycle that ends exactly where it began',
    'strike-a': 'throws one fast straight punch to the right at full reach and returns to its fighting stance',
    'strike-b': 'throws one high kick to the right with the leg fully stretched and returns to its fighting stance',
    'special': 'performs its own big special strike: a clear wind-up, one powerful blow to the right with the whole body, and back to its fighting stance',
    'hit': 'is hit from the right, its head and body jerk back, and it recovers to its fighting stance',
    'fall': 'is knocked out: it falls backwards to the ground and stays lying there',
    'jump': 'crouches, jumps straight up, reaches the highest point and lands in its fighting stance',
    'block': 'raises both arms in front of its face and body in a tight guard and holds the guard',
    'win': 'celebrates the victory with both arms up',
}

# The motions of each genre that has a list of its own, one row a genre: which kinds of character get it, the sets by their size, and how each motion is told to Google. A genre with no row
# keeps game_motion.MOTIONS. The owner asked for more lists (boxing, football, basketball, golf, journeys): each will be a row here.
GENRES = {'fight': {'kinds': FIGHTER_KINDS, 'sets': SETS, 'describe': DESCRIBE}}

_FIGHT = re.compile(r"\bfighting[ -]?games?\b|\bstreet ?fighter\b|\bmortal ?[kc]ombat\b|\btekken\b|\b(?:choose|pick|select) (?:your|a) fighter\b"
                    r"|משחקי? (?:ה)?(?:מכות|לחימה|קרבות)|מורטל קומב[אט]|סטריט ?פייטר|(?:בחירת|לבחור|בוחרים|בוחר) (?:את |ב)?(?:ה)?לוחם|لعبة قتال")
_WEAK = re.compile(r'קרב|מכות|לחימה')
_DUEL = re.compile(r'אחד על אחד|אחד נגד אחד')
_NOT = re.compile(r"(?:\bnot an?|\bno|לא|בלי|ולא)\s*$")


_NUMBERS = {'שני': 2, 'שתי': 2, 'שלושה': 3, 'שלוש': 3, 'ארבעה': 4, 'ארבע': 4, 'חמישה': 5, 'חמש': 5, 'שישה': 6, 'שש': 6, 'שבעה': 7, 'שבע': 7, 'שמונה': 8, 'תשעה': 9, 'תשע': 9, 'עשרה': 10, 'עשר': 10,
            'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10, 'eleven': 11, 'twelve': 12}
_COUNT = re.compile(r'(?<![\w.])(\d{1,3}|' + '|'.join(sorted(_NUMBERS, key=len, reverse=True)) + r")\s+(?:different |שונים )?(?:fighters|characters|לוחמים|לוחמות|דמויות|مقاتلين)")
_ONE = re.compile(r'(?:גיבור|גיבורה|לוחם|לוחמת) (?:אחד|אחת)(?! (?:על|נגד) )|\b(?:one|a single|only one) (?:hero|fighter)\b|(?:مقاتل|بطل) واحد')
_CHOOSE = re.compile(r'בחיר|לבחור|בוחר|\b(?:choose|pick|select)\b|اختيار|اختر')


def fighters_asked(text: str | None) -> int | None:
    """How many fighters the customer wrote ("4 fighters", "ארבעה לוחמים"), 2 or more; None when no number is written. The number of the customer decides, also 2 or 4."""
    m = _COUNT.search((text or '').lower())
    n = None if m is None else int(m[1]) if m[1].isdigit() else _NUMBERS[m[1]]
    return n if n is not None and n >= 2 else None


def is_fight(text: str | None) -> bool:
    """True when the request plainly asks for a one-on-one fighting game. A keyword rule on purpose narrow (a space battle, a war of tanks and a football match are not one): what follows costs
    many clips. A phrase right after "not" does not count."""
    t = (text or '').lower()
    if _ONE.search(t) and not _CHOOSE.search(t) and fighters_asked(t) is None:
        return False                                              # one hero and nobody to choose: the game it always was
    if any(not _NOT.search(t[max(0, m.start() - 8):m.start()]) for m in _FIGHT.finditer(t)):
        return True
    return bool(_WEAK.search(t) and _DUEL.search(t) and 'לוחמ' in t)


def fight_motions(count: int | None = None) -> tuple:
    """The motions of every fighter: 7 (stance, walk, punch, taking a hit, kick, fall, special strike) or 10 (a jump, a guard and a win too). Another number raises."""
    count = FIGHT_SET if count is None else count
    if count not in SETS:
        raise ValueError(f'a fighter has {" or ".join(str(n) for n in SETS)} motions, not {count!r}')
    return SETS[count]


def is_fighter(role) -> bool:
    return isinstance(role, str) and bool(FIGHTER_RE.fullmatch(role))


def _order(role: str) -> tuple:
    m = FIGHTER_RE.fullmatch(role)
    return (1, int(m[1]), role) if m else (0, 0, role)            # the cartoon of the customer's photo ('hero') stands first


def roster_of(rows) -> list:
    """The fighters of a game, in order, from its art rows ([{'role', 'kind'}]): fighter-<n>, and 'hero' when it is the cartoon of the customer's photo."""
    return sorted({r['role'] for r in rows or () if isinstance(r, dict) and r.get('kind') in FIGHTER_KINDS and (is_fighter(r.get('role')) or r.get('role') == 'hero')}, key=_order)


def _bounds(count: int | None) -> tuple:
    """(the fewest, the most) fighters: exactly what the customer wrote, at most ROSTER_MAX; 8 or more when no number is written."""
    return (ROSTER_MIN, ROSTER_MAX) if count is None else (min(count, ROSTER_MAX),) * 2


def problems(sprites: list, code: str, *, known=(), hero_given: bool = False, count: int | None = None) -> list:
    """What is wrong with the model's answer for a fighting game (nothing is repaired; the checker's corrective call names each): the number of fighters the customer wrote (`count`) or at least ROSTER_MIN, each named fighter-<n>, no other
    character that fights, and the kit's choosing screen."""
    out = []
    roles = {x['role'] for x in sprites if x['kind'] in FIGHTER_KINDS} | {r for r in known if is_fighter(r)}
    wrong = sorted(r for r in roles if not is_fighter(r))
    if wrong:
        out.append(f'this is a fighting game: every character that fights is a sprite of kind "hero" named fighter-1, fighter-2, ...; not {wrong[:6]}')
    have = len(roles) - len(wrong)
    least, most = (n - (1 if hero_given else 0) for n in _bounds(count))
    need = least
    if have < need:
        out.append(f'a fighting game has at least {need} fighters in "sprites" (fighter-1 to fighter-{need}), each with its own look' + (' beside g.hero()' if hero_given else '') + f'; this answer has {have}')
    if have > most:
        out.append(f'this fighting game has at most {most} fighters in "sprites"' + (' beside g.hero()' if hero_given else '') + f'; this answer has {have}')
    if not re.search(r'\.\s*roster\s*\(', code or ''):
        out.append('a fighting game opens on the kit\'s choosing screen: call g.roster([{role, name}, ...], {onFight}) in init, and its update and draw')
    return out


def picture_look(look: str) -> str:
    return f'a fighter of a one-on-one fighting game, standing in its fighting stance facing right with the fists up, the whole body from head to feet, empty hands: {look}'


# ---- what is bought ----------------------------------------------------------------------------------------------------------------------------------------
def plan(jobs: list, *, room: int, chars, money: Decimal | None, usd, paid) -> tuple:
    """(jobs in the order they are asked, jobs left out as [(job, reason)], characters used). `jobs`: ('motion', role, kind, motion) and ('live', n, 'stage', moving), without the ones already made.
    The groups: the seven core rounds, then the arenas one by one, then the three more rounds. A round is one motion for every fighter that still misses it and is taken WHOLE or not at all; after
    a round that does not fit no later round is taken, so no fighter is ahead of another. `room`: characters left in the repository, `chars(job)` the most a job may take of them. `money`: what is
    left under the build's cap (None: not known here, the journal's own cap still holds), `usd(job)` its price (None: unknown), `paid(job)`: bought by an earlier attempt of this build, costs nothing now."""
    motions = [j for j in jobs if j[0] == 'motion']
    order = {m: i for i, m in enumerate(CORE + MORE)}
    by_motion: dict = {}
    for j in sorted(motions, key=lambda j: (order[j[3]], _order(j[1]))):
        by_motion.setdefault(j[3], []).append(j)
    rounds = list(by_motion.values())
    groups = [('round', g) for g in rounds if g[0][3] in CORE] + [('arena', [j]) for j in jobs if j[0] == 'live'] + [('round', g) for g in rounds if g[0][3] not in CORE]
    kept, left, used, closed = [], [], 0, None
    for what, group in groups:
        size = sum(chars(j) for j in group)
        prices = [Decimal('0') if paid(j) else usd(j) for j in group]
        cost = sum((p for p in prices if p is not None), Decimal('0'))
        why = closed if what == 'round' else None
        if why is None and used + size > room:
            why = f'no room in the repository: {size:,} characters are needed and {max(0, room - used):,} are left'
        if why is None and money is not None and cost > money:
            why = f'the spend cap of the build: {cost} USD are needed and {max(Decimal("0"), money)} USD are left'
        if why is not None:
            left += [(j, why) for j in group]
            if what == 'round' and closed is None:
                closed = f'the round before it was not taken ({why})'
            continue
        kept += group
        used += size
        if money is not None:
            money -= cost
    return kept, left, used


def money_left(studio, reserve_pictures: int) -> Decimal | None:
    """What the build may still spend on clips: its cap minus what its journal holds minus the pictures a repair round may still add. None when the studio has no journal with a cap."""
    journal = getattr(getattr(studio, 'provider', None), 'journal', None)
    try:
        return Decimal(journal.cap_usd) - Decimal(journal.spent_usd()) - reserve_pictures * Decimal(journal.picture_usd)
    except AttributeError:
        return None


def clip_usd(studio, seconds: int) -> Decimal | None:
    """The quote of one clip (providers/google_video: the price of a second and the overhead), or None when the resolution has no price (the provider then refuses it by itself)."""
    from .providers.google_video import DEFAULT_RESOLUTION, OVERHEAD_USD, PRICES
    price = PRICES.get(getattr(studio, 'resolution', DEFAULT_RESOLUTION))
    return None if price is None else price.usd_per_second * seconds + OVERHEAD_USD


def is_paid(studio, role_name: str) -> bool:
    """True when the journal of this build already holds the clip of this role: an earlier attempt paid for it and it is only received."""
    from .game_video import video_prefix
    journal = getattr(getattr(studio, 'provider', None), 'journal', None)
    at = getattr(journal, 'priced_at', None)
    return callable(at) and at(video_prefix(studio.build_id) + role_name) is not None


# ---- what is said about it ---------------------------------------------------------------------------------------------------------------------------------
def summary(art) -> dict:
    """What every fighter has and what it misses, each with its reason, from the report of the video step: {'motions', 'fighters': {role: {'has', 'missing': {motion: reason}}}, 'least', 'most'}."""
    rep, motions = art.report, fight_motions()
    why = {(x.get('role'), x.get('motion')): x.get('reason') for x in (rep.get('video') or {}).get('not_asked', []) if 'role' in x}
    why.update({(x.get('role'), x.get('motion')): x.get('reason') for x in rep.get('motions_failed', [])})
    fighters = {}
    for role in roster_of(rep.get('roles')):
        has = [m for m in motions if m in art.motions.get(role, {})]
        fighters[role] = {'has': has, 'missing': {m: str(why.get((role, m)) or 'not made: no reason was recorded')[:200] for m in motions if m not in has}}
    counts = [len(f['has']) for f in fighters.values()]
    return {'motions': list(motions), 'fighters': fighters, 'least': min(counts, default=0), 'most': max(counts, default=0)}


def sentence(art) -> str:
    """One line for the build's summary when a fighter misses a motion; '' when every fighter has the whole set."""
    s = summary(art)
    short = {r: f['missing'] for r, f in s['fighters'].items() if f['missing']}
    if not short:
        return ''
    parts = [f'{r}: {", ".join(m)}' for r, m in list(short.items())[:ROSTER_MAX]]
    return f'{len(short)} of {len(s["fighters"])} fighters miss some of their {len(s["motions"])} motions (between {s["least"]} and {s["most"]} each): ' + '; '.join(parts)


# ---- what the model is told --------------------------------------------------------------------------------------------------------------------------------
def note(hero_given: bool, count: int | None = None) -> dict:
    """The part of the sprite note a fighting game gets (and only it)."""
    motions, (least, most) = fight_motions(), _bounds(count)
    how_many = f'at least {least} fighters (at most {most}, only when the customer asks for more)' if least != most else f'exactly {least} fighters, the number the customer asked for' if count == least else f'exactly {least} fighters (the customer asked for {count}; {least} is the most a game can have)'
    states = ' | '.join(f'"{m}"' for m in motions)
    named = (f'g.hero(), the cartoon of the customer, is one fighter: its role is "hero". Name the other fighters fighter-1 to fighter-{least - 1}' if hero_given else f'Name them fighter-1 to fighter-{least}')
    return {
        'rule': (f'THIS IS A FIGHTING GAME WITH A ROSTER of {how_many}. {named}, every one of kind "hero", each a clearly different person: '
                 'another body, face, outfit, colours and way of fighting. No other sprite is of kind hero, enemy or boss, and there are no poses. The player chooses one; the others are the opponents, one fight after '
                 'another, and the last one in your list is the champion: list them from the easiest to the hardest.'),
        'screen': ('The kit has the choosing screen (touch and keyboard), the "versus" screen between fights and the order of the fights: do not write your own. In init: '
                   'g.state.roster = g.roster([{role: "fighter-1", name: "..."}, ... every fighter], {onFight: function (m) { ... }}); a name is 1 to 14 characters in the language of the game. '
                   'First line of update: if (g.state.roster.update(dt, input)) return;  First line of draw: if (g.state.roster.draw(c)) return;  They return true while the kit\'s screen is on. '
                   'onFight(m) is called when a fight begins, m = {player, rival (roles), playerName, rivalName, number (1..total), total, champion (true in the last fight), arena (the index for g.stage and g.groundY)}: '
                   'set both fighters\' places, health and timers there, and make the opponent stronger as m.number grows. When the opponent is knocked out and its fall was seen, call g.state.roster.won(): the next '
                   'fight, or g.win() by itself after the champion. When the player is knocked out call g.lose(). Create the two fighters\' objects in init too (each with x and y; g.track the player there) so that they exist before the first fight. '
                   'Never draw a fighter who is not in this fight: only the two of the fight are loaded on a phone.'),
        'motions': (f'Every fighter has the same motions, as the player and as the opponent. g.poseRole(role, state, g.time) with state one of {states}: "strike-a" is the punch, "strike-b" the kick, "special" the special strike, '
                    '"hit" taking a blow, "fall" the knockout (it plays once and the fighter stays down)'
                    + (', "block" the guard, "jump" a jump, "win" the victory' if 'block' in motions else '. There is no jump, guard or victory motion: do not give the fighters a jump or a block') + '. '
                    'A strike lands at g.motionInfo(role, state).hitAt seconds after it began (null or no hitAt: use 0.25) and is over after .seconds; the other fighter reacts at that moment and not before. The two fighters '
                    'always face each other: face: 1 looks right, -1 looks left. On a phone: a stick or direction buttons to move, action = punch, action2 = kick, and down + action (or both buttons together) = the special.'),
    }
