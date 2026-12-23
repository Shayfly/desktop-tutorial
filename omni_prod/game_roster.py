"""A fighting game with a roster (the owner 2026-12-23: a full game is at least 8 fighters, and the player chooses one of them in a menu, like Mortal Kombat or Street Fighter).

Only a build that already buys Google's videos (OMNI_GAME_VIDEO=owner, the owner's account: game_studio_art.ArtPlan.video) and whose request plainly asks for a fighting game comes here; every other
request and every other account runs exactly as before. What is here:
- which request is a fighting game and how many fighters it asks for (`is_fight`, `choice`), the names of its fighters and what the model must answer (`problems`, `note`);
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

# ---- what the customer asked for ------------------------------------------------------------------------------------------------------------------------------
# Two readers. The words below are the narrow gate: only a request that plainly asks for a fighting game passes (what follows costs many clips), and every other request never hears of a roster.
# For one that passes, the model that writes the game reads the request too and answers "fighting_game" with the customer's own words as proof (`choice`): it can say that this is another game after
# all, and how many fighters there are to choose from. No list of words does that well, and it costs no call. A quote that is not in the request proves nothing: the words then decide alone.
_FIGHT = re.compile(r"\bfighting[ -]?games?\b|\bstreet ?fighter\b|\bmortal ?[kc]ombat\b|\btekken\b|משחקי? (?:ה)?מכות|מורטל קומב[אט]|סטריט ?פייטר|لعبة قتال"
                    r"|משחקי? (?:ה)?(?:לחימה|קרבות)(?=\s*(?:$|[.,!?:;\n]|מלא(?!\w))|\s+(?:עם|בין|כמו|שבו|של|אחד על אחד)(?!\w).*לוחמ)")
_WEAK = re.compile(r'קרב|מכות|לחימה')
_DUEL = re.compile(r'אחד על אחד|אחד נגד אחד')
_NOT = re.compile(r"(?<!\w)[ושכ]?(?:לא|אל|בלי|ללא|אין|אי אפשר|במקום)(?!\w)(?! רק(?!\w))|\b(?:no|not|never|without|instead of|don'?t|doesn'?t|cannot|can'?t)\b(?! (?:only|just)\b)|(?<!\w)(?:لا|ليس|بدون)(?!\w)")
_CLAUSE = re.compile(r"[.,!?;:\n]|(?<!\w)(?:אלא|אבל)(?!\w)|\bbut\b")
_ONE = re.compile(r'(?:גיבור|גיבורה|לוחם|לוחמת) (?:אחד|אחת)(?! (?:על|נגד) )|\b(?:one|a single|only one) (?:hero|fighter)\b|(?:مقاتل|بطل) واحد')
_CHOOSE = re.compile(r'בחיר|לבחור|בוחר|\b(?:choos|choice|pick|select)\w*|اختيار|اختر')

_UNITS = {'אחד': 1, 'אחת': 1, 'שני': 2, 'שתי': 2, 'שנים': 2, 'שניים': 2, 'שתים': 2, 'שתיים': 2, 'שלושה': 3, 'שלוש': 3, 'ארבעה': 4, 'ארבע': 4, 'חמישה': 5, 'חמש': 5, 'שישה': 6, 'שש': 6,
          'שבעה': 7, 'שבע': 7, 'שמונה': 8, 'תשעה': 9, 'תשע': 9}
_NUMBERS = {**{w: n for w, n in _UNITS.items() if n > 1}, **{f'{w} {ten}': n + 10 for w, n in _UNITS.items() for ten in ('עשר', 'עשרה')}, 'עשרה': 10, 'עשר': 10, 'עשרים': 20,
            'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10, 'eleven': 11, 'twelve': 12, 'sixteen': 16, 'twenty': 20}
_N = r'(?<![\w.])(?<!\d-)(\d{1,3}|' + '|'.join(sorted(_NUMBERS, key=len, reverse=True)) + r')(?![\w.]*\d)'
_WHO = r'(?:fighters|characters|warriors|לוחמים|לוחמות|דמויות|مقاتلين)'
_WHO_CHOSEN = r'(?:fighters|characters|warriors|heroes|players|לוחמים|לוחמות|דמויות|שחקנים|גיבורים|مقاتلين)'          # beside "to choose from" a player is a fighter; alone, "2 players" are people
_COUNT = re.compile(_N + r'\s+(?:[a-z]+(?<!s)\s+)?' + _WHO + r'(?!\w)')
# The number is the number to choose from only where the words say so next to it.
_TO_CHOOSE = (re.compile(_N + r'\s+(?:[a-z]+(?<!s)\s+)?' + _WHO_CHOSEN + r'\s+(?:שונים |שונות |different )?(?:לבחירה|לבחור|שאפשר לבחור|to choose|to pick|to select|للاختيار)'),
              re.compile(r'\b(?:choos|choice|pick|select)\w*\s+(?:\w+\s+){0,3}?(?:from|between|among|of)\s+(?:(?:the|all|about|a roster of|a list of)\s+)?' + _N + r'\s+(?:[a-z]+(?<!s)\s+)?' + _WHO_CHOSEN + r'\b'),
              re.compile(r'(?:בחיר\w*|לבחור|בוחר\w*)\s+(?:\w+\s+){0,3}?(?:מתוך|מבין|בין|מ-?)\s*' + _N + r'(?:\s+' + _WHO_CHOSEN + r'(?!\w)|\s*(?:$|[.,!?;\n]))'))
_AT_ONCE = re.compile(r'\b(?:each|every|per|team|at once|at a time)\b|(?<!\w)בכל(?!\w)|קבוצ|בו זמנית')


def _plain(text: str | None) -> str:
    return re.sub(r'\s+', ' ', (text or '').replace('’', "'").lower()).strip()


def _negated(t: str, at: int) -> bool:
    """True when a "not" stands before this place in its own clause ("I don't want a fighting game"); one after it, or in another clause, is about something else."""
    start = max((m.end() for m in _CLAUSE.finditer(t, 0, at)), default=0)
    return bool(_NOT.search(t, start, at))


def _clause(t: str, at: int) -> str:
    start = max((m.end() for m in _CLAUSE.finditer(t, 0, at)), default=0)
    end = _CLAUSE.search(t, at)
    return t[start:end.start() if end else len(t)]


def _value(word: str) -> int:
    return int(word) if word.isdigit() else _NUMBERS[word]


def to_choose_from(text: str | None) -> int | None:
    """The number written right beside "to choose from" ("10 לוחמים לבחירה", "choose from 12 characters"), 2 or more; None without one, or when two different ones are written."""
    t = _plain(text)
    found = {_value(m[1]) for rx in _TO_CHOOSE for m in rx.finditer(t) if not _negated(t, m.start())} - {0, 1}
    return found.pop() if len(found) == 1 else None


def fighters_asked(text: str | None) -> int | None:
    """How many fighters the customer wrote, by the words alone: the number to choose from, else the one number of fighters in the request. None when it is not clear: a 2 alone is what every fight
    has ("two fighters face off"), a number "in each match" or "per team" is not the roster, and two different numbers do not say which. None means at least ROSTER_MIN, never a guess."""
    t = _plain(text)
    n = to_choose_from(t)
    if n is not None:
        return n
    found = {_value(m[1]) for m in _COUNT.finditer(t) if not _negated(t, m.start()) and not _AT_ONCE.search(_clause(t, m.start()))} - {0, 1, 2}
    return found.pop() if len(found) == 1 else None


def is_fight(text: str | None) -> bool:
    """True when the request plainly asks for a fighting game whose fighter can be chosen. In doubt it is False, and the build is exactly the one it always was."""
    t = _plain(text)
    chosen = [_negated(t, m.start()) for m in _CHOOSE.finditer(t)]
    if chosen and all(chosen):
        return False                                              # "without character selection"
    if _ONE.search(t) and not chosen and fighters_asked(t) is None:
        return False                                              # one hero and nobody to choose
    if any(not _negated(t, m.start()) for m in _FIGHT.finditer(t)):
        return True
    return any(not _negated(t, m.start()) for m in _WEAK.finditer(t)) and bool(_DUEL.search(t)) and 'לוחמ' in t


def choice(text: str | None, answer=None) -> dict:
    """What this request, one that is_fight, is built as: {'roster', 'fighters': the number the customer wrote or None, 'basis': 'model' | 'words', 'quote'}. `answer`: the model's "fighting_game",
    {"roster", "fighters", "quote"}. It counts only with a quote that is in the request word for word; a number must be written in the quote too. The number the words find right beside "to choose
    from" is certain: the model can neither change it nor say that nobody chooses."""
    t, sure = _plain(text), to_choose_from(text)
    by_words = {'roster': True, 'fighters': fighters_asked(text), 'basis': 'words', 'quote': None}
    if not isinstance(answer, dict) or not isinstance(answer.get('roster'), bool):
        return by_words
    quote = _plain(answer.get('quote')) if isinstance(answer.get('quote'), str) else ''
    proven = len(quote) >= 5 and quote in t
    if not answer['roster']:
        return {'roster': False, 'fighters': None, 'basis': 'model', 'quote': quote[:200]} if proven and sure is None else by_words
    n = answer.get('fighters')
    if sure is not None:
        return dict(by_words, fighters=sure)
    if n is None:
        return {'roster': True, 'fighters': None, 'basis': 'model', 'quote': None}
    if type(n) is int and n >= 2 and proven and n in {_value(m[1]) for m in re.finditer(_N, quote)}:
        return {'roster': True, 'fighters': n, 'basis': 'model', 'quote': quote[:200]}
    return by_words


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


def on_screen(rows, pictured) -> dict:
    """{'roster': the fighters the player can choose, 'roster_gone': the ones whose picture did not come (only when there are any)}. The game's code names every fighter, so the page says which of
    them the kit leaves out: a card with no picture is not a fighter anybody can choose. A later round that gets the picture brings the fighter back."""
    everybody = roster_of(rows)
    gone = [r for r in everybody if r not in pictured]
    return {'roster': [r for r in everybody if r not in gone], **({'roster_gone': gone} if gone else {})}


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
    fighters, rows = {}, {r.get('role'): r for r in rep.get('roles') or ()}
    gone = on_screen(rep.get('roles'), pictured(art)).get('roster_gone', [])
    for role in roster_of(rep.get('roles')):
        if role in gone:                                 # no picture, so no clip was asked: the reason is the picture's
            why.update({(role, m): f'no picture of this fighter: {rows[role].get("reason") or "no reason was recorded"}' for m in motions})
        has = [m for m in motions if m in art.motions.get(role, {})]
        fighters[role] = {'has': has, 'missing': {m: str(why.get((role, m)) or 'not made: no reason was recorded')[:200] for m in motions if m not in has}}
    counts = [len(f['has']) for f in fighters.values()]
    return {'motions': list(motions), 'fighters': fighters, 'least': min(counts, default=0), 'most': max(counts, default=0), 'not_offered': gone}


def pictured(art) -> set:
    """The roles that have a picture: the sprites that came back, and 'hero' when the cartoon of the customer's photo was made."""
    return set(art.sprites) | ({'hero'} if art.hero else set())


def sentence(art) -> str:
    """One line for the build's summary when a fighter misses a motion; '' when every fighter has the whole set."""
    s = summary(art)
    short = {r: f['missing'] for r, f in s['fighters'].items() if f['missing']}
    if not short:
        return ''
    parts = [f'{r}: {", ".join(m)}' for r, m in list(short.items())[:ROSTER_MAX]]
    return f'{len(short)} of {len(s["fighters"])} fighters miss some of their {len(s["motions"])} motions (between {s["least"]} and {s["most"]} each): ' + '; '.join(parts)


# ---- what the model is told --------------------------------------------------------------------------------------------------------------------------------
def note(hero_given: bool, count: int | None = None, *, open_question: bool = False) -> dict:
    """The part of the sprite note a fighting game gets (and only it). `open_question`: no answer of the model was accepted yet, so it is asked what the customer wrote (`choice`)."""
    motions, (least, most) = fight_motions(), _bounds(count)
    how_many = f'at least {least} fighters (at most {most}, only when the customer asks for more)' if least != most else f'exactly {least} fighters, the number the customer asked for' if count == least else f'exactly {least} fighters (the customer asked for {count}; {least} is the most a game can have)'
    states = ' | '.join(f'"{m}"' for m in motions)
    named = (f'g.hero(), the cartoon of the customer, is one fighter: its role is "hero". Name the other fighters fighter-1 to fighter-{least - 1}' if hero_given else f'Name them fighter-1 to fighter-{least}')
    ask = {'read_the_request_first': (
        'Add "fighting_game" to your JSON: {"roster": true, "fighters": <number or null>, "quote": "<the words of the customer_request that say the number, copied exactly>"}. "fighters" is how many fighters the '
        'customer wants to CHOOSE FROM; not how many fight at once ("two fighters in each match"), not a number of players, stages or rounds; null (and quote null) when the request does not say. When it is a number, '
        f'the game has exactly that many fighters, at most {ROSTER_MAX}, whatever the number below. If the customer really asks for ANOTHER kind of game, or for a game where no fighter is chosen, answer '
        '{"roster": false, "fighters": null, "quote": "<the exact words that say so>"}, ignore everything else under fighting_game, follow if_not_a_fighting_game, and build the game the customer asked for.')} if open_question else {}
    return {
        **ask,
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
