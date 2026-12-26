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
from bisect import bisect_left, bisect_right
from functools import lru_cache
from itertools import islice
from decimal import Decimal

from . import game_moves as MV
from .game_moves import PRIORITY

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
# For one that passes, the model that writes the game reads the request too and answers "fighting_game" with the customer's own words as proof (`choice`). It can add what the words could not tell
# (which of two numbers is the roster, that this is another game after all); it can never take away in silence what the customer wrote.
_PLAIN_FIGHT = r"\bfighting[ -]?games?\b|\bstreet ?fighter\b|\bmortal ?[kc]ombat\b|\btekken\b|\b(?:2d|3d|versus|vs|arcade) fighters?\b(?! (?:jet|plane|pilot|aircraft|ship))|(?<!\w)טקן(?!\w)|משחקי? (?:ה)?מכות|מורטל קומב[אט]|סטריט ?פייטר|لعبة قتال"
_BATTLES = r'משחקי? (?:ה)?(?:לחימה|קרבות|קרב)(?: (?:רחוב|מלא|אמיתי|אגדי))?(?!\w)'
_FIGHT = re.compile(_PLAIN_FIGHT)
_FIGHT_ALONE = re.compile(_BATTLES.replace('|קרב)', ')') + r'(?=\s*(?:$|[.,!?:;\n]))')
_FIGHT_WITH = re.compile(_BATTLES + r'|משחק(?: \w+)? של (?:קרבות|לחימה)(?!\w)')                  # "battle game": a fighting game only where fighters or a choice of a character are written too, and nothing else that battles stands between the two
_PEOPLE = re.compile(r'לוחמ|דמו(?:ת|יות)|שחק[ןנ]|בחיר|לבחור|אחד על אחד')
_ELSE = re.compile(r'טנק|חלל|חייז|מטוס|אוויר|ספינ|צולל|(?<!\w)ימי|מכונ|רכב|כלי טיס|קלפים|כלב|חתול|פוקימון|מפלצ|צבא|אסטרטג|רובוט|דינוזאור|חרקים|כדורי|שלג|מגדל|ריקוד')
_WEAK = re.compile(r'קרב|מכות|לחימה')
_DUEL = re.compile(r'אחד על אחד|אחד נגד אחד')
_NOT = re.compile(r"(?<!\w)(?<!למה )[ושכ]?(?:לא|אל|בלי|ללא|אין|אי אפשר|במקום)(?!\w)(?! רק(?!\w))|(?<!why )\b(?:no|not|never|without|instead of|don'?t|doesn'?t|cannot|can'?t)\b(?! (?:only|just)\b)|(?<!\w)(?:لا|ليس|بدون)(?!\w)")
_WITHOUT_WITH = re.compile(r'(?:(?<!\w)(?:בלי|ללא)|\b(?:without|no))\s[^.,\n]*?(?:(?<!\w)ו?עם|\bwith)(?!\w)')
_CLAUSE = re.compile(r"[.,!?;:\n]|(?<!\w)(?:אלא|אבל)(?!\w)|\bbut\b|(?<!\w)(?=ו?(?:אני|אנחנו) (?:רוצ|צריכ?|מבקש|מחפש))|\b(?=(?:and|so) (?:i|we) (?:want|need|would)\b)")          # "I have no experience and I want ..."
_ONE = re.compile(r'(?:גיבור|גיבורה|לוחם|לוחמת) (?:אחד|אחת)(?! (?:על|נגד) )|\b(?:one|a single|only one) (?:hero|fighter)\b|(?:مقاتل|بطل) واحد')
_CHOOSE = re.compile(r'בחיר\w*|לבחור|בוחר\w*|\b(?:choos|choice|pick|select)\w*|اختيار|اختر')
_SOMEBODY = r'(?:לוחמ|לוחם|דמות|דמוי|שחקן|שחקנ|גיבור|fighter|character|warrior|hero|player|مقاتل|شخصي|بطل)\w*'
_CHOSEN_AFTER = re.compile(r'\s*$|\s+(?!(?:מספר|כמות|number|how many)\b)(?:(?!ו|and\b)\S+\s+){0,3}?[בהלמש]?' + _SOMEBODY)
_CHOSEN_BEFORE = re.compile(_SOMEBODY + r'\s+(?:(?:שונים|שונות|different|to|that|you|i|we|can|שאפשר|שאני|יכול|שיהיה|אפשר)\s+){0,4}[למ]?$')

REACH = 300                                          # characters: how far a "not", a choice or a "for each" may stand from the word it speaks of

_UNITS = {'אחד': 1, 'אחת': 1, 'שני': 2, 'שתי': 2, 'שנים': 2, 'שניים': 2, 'שתים': 2, 'שתיים': 2, 'שלושה': 3, 'שלוש': 3, 'ארבעה': 4, 'ארבע': 4, 'חמישה': 5, 'חמש': 5, 'שישה': 6, 'שש': 6,
          'שבעה': 7, 'שבע': 7, 'שמונה': 8, 'תשעה': 9, 'תשע': 9}
_TENS = {'עשרים': 20, 'שלושים': 30, 'ארבעים': 40, 'חמישים': 50, 'שישים': 60, 'שבעים': 70, 'שמונים': 80, 'תשעים': 90}
_EN_UNITS = {w: n for n, w in enumerate('one two three four five six seven eight nine'.split(), 1)}
_EN_TENS = {w: n for n, w in zip(range(20, 100, 10), 'twenty thirty forty fifty sixty seventy eighty ninety'.split())}
_NUMBERS = {**{w: n for w, n in _UNITS.items() if n > 1}, **{f'{w} {ten}': n + 10 for w, n in _UNITS.items() for ten in ('עשר', 'עשרה')}, 'עשרה': 10, 'עשר': 10, 'תריסר': 12, 'מאה': 100,
            **_TENS, **{f'{t} ו{w}': n + m for t, n in _TENS.items() for w, m in _UNITS.items()},
            **{w: n for w, n in _EN_UNITS.items() if n > 1}, **{w: n for n, w in enumerate('ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen'.split(), 10)},
            **_EN_TENS, **{f'{t} {w}': n + m for t, n in _EN_TENS.items() for w, m in _EN_UNITS.items()}, 'dozen': 12, 'a hundred': 100, 'one hundred': 100}
_WORDS = '|'.join(w.replace(' ', '[ -]') for w in sorted(_NUMBERS, key=len, reverse=True))
_N = r'(?<![\w.])(\d{1,3}|' + _WORDS + r')(?![\w.]*\d)'
_WHO = r'(?:fighters|characters|warriors|לוחמים|לוחמות|דמויות|مقاتلين)'
_WHO_CHOSEN = r'(?:fighters|characters|warriors|heroes|players|לוחמים|לוחמות|דמויות|שחקנים|גיבורים|مقاتلين)'          # beside "to choose from" a player is a fighter; alone, "2 players" are people
_COUNT = re.compile(_N + r'\s+(?:[a-z]+(?<!s)\s+)?' + _WHO + r'(?!\w)')
# The number is the number to choose from only where the words say so next to it.
_TO_CHOOSE = (re.compile(_N + r'\s+(?:[a-z]+(?<!s)\s+)?' + _WHO_CHOSEN + r'\s+(?:שונים |שונות |different )?(?:לבחירה|לבחור|שאפשר לבחור|to choose|to pick|to select|للاختيار)'),
              re.compile(r'\b(?:choos|choice|pick|select)\w*\s+(?:\w+\s+){0,3}?(?:from|between|among|of)\s+(?:(?:the|all|about|a roster of|a list of)\s+)?' + _N + r'\s+(?:[a-z]+(?<!s)\s+)?' + _WHO_CHOSEN + r'\b'),
              re.compile(r'(?:בחיר\w*|לבחור|בוחר\w*)\s+(?:\w+\s+){0,3}?(?:מתוך|מבין|בין|מ-?)\s*' + _N + r'(?:\s+' + _WHO_CHOSEN + r'(?!\w)|\s*(?:$|[.,!?;\n]))'))
_AT_ONCE = re.compile(r'\b(?:each|every|per|team|at once|at a time|in a row|on (?:the )?screen|in the ring)\b|(?<!\w)(?:בכל|ברצף|בזירה|על המסך|בזה אחר זה)(?!\w)|קבוצ|בו[ -]זמנית')
# What shows that another game is asked for, in the words the model quotes.
_KIND = (r'(?:מרוצ|מירוצ|כדור|פאזל|חידו|יריות|יורים|פלטפורמ|אסטרטגי|קלפים|שחמט|טנק|חלל|מטוס|ספינ|דיג|חווה|בישול|טריוויה|מבוך|זיכרון|ריקוד)', r'(?:rac(?:e|ing)|puzzle|football|soccer|basketball|tennis|golf|'
         r'shoot\w*|platform\w*|strategy|card|chess|tank|space|plane|jet|ship|farm\w*|cook\w*|quiz|trivia|maze|memory|danc(?:e|ing)|rhythm)', r'(?:سباق|كرة|ألغاز)')
# The kind must be said of the GAME ("משחק מרוצים", "a trivia game"): an arena in space or a boss that throws fire balls is a part of a fighting game.
_OTHER_GAME = re.compile(r'משחקי? (?:ה)?(?:(?:קרבות|קרב|לחימה|של) )?' + _KIND[0] + r'|\b' + _KIND[1] + r' (?:(?!fight)\w+ )?games?\b|(?<!fighting )\bgames? of ' + _KIND[1] + r'\b|لعبة ' + _KIND[2])
# The words that ASK for a fighting game, and not only name one ("I like fighting games", "about Street Fighter").
_ASKED = re.compile(r'משחק (?:ה)?(?:מכות|קרב|קרבות|לחימה|אגרוף)(?!\w)|\bfighting game\b|\b(?:2d|3d|versus|vs|arcade) fighter\b|(?:(?<!\w)(?:כמו|בסגנון)|\b(?:like|style of)) (?:ה)?(?:מורטל|סטריט|טקן|mortal|street|tekken)')
_WANT = re.compile(r"(?<!\w)ו?(?:אני|אנחנו) (?:רוצ|צריכ?|מבקש|מחפש)|\b(?:want|need|would like|make|build)\b|(?<!\w)(?:أريد|بدي)(?!\w)")


# "Instead of a race make a fighting game": what stands after the verb is asked for.
_INSTEAD = re.compile(r'((?:(?<!\w)במקום|\binstead of) [^.,!?;:\n]{1,60}?)(?= (?:תבנה|תבנו|תעשה|תעשו|תכין|תיצור|(?:אני|אנחנו) רוצ|build|make|create|i want)(?:\w*)(?!\w))')


def _plain(text: str | None) -> str:
    """Small letters and single spaces; a line break stays a line break, because it ends a sentence."""
    t = re.sub(r'[^\S\n]+', ' ', (text or '').replace('’', "'").lower())
    t = _INSTEAD.sub(r'\1,', t)
    return re.sub(r' ?\n[ \n]*', '\n', t).strip()


@lru_cache(maxsize=8)
def _ends(t: str) -> tuple:
    """Where the clauses of a request end and begin, found once for the whole text."""
    found = [(m.start(), m.end()) for m in _CLAUSE.finditer(t)]
    return [a for a, _b in found], [b for _a, b in found]


def _start(t: str, at: int) -> int:
    """Where the clause of this place begins, at most REACH characters back: a request can be a long text with no punctuation, and a word that far away says nothing about this one."""
    begins = _ends(t)[1]
    n = bisect_right(begins, at)
    start = begins[n - 1] if n else 0
    return start if at - start <= REACH else t.find(' ', at - REACH, at) + 1 or at


def _end(t: str, at: int) -> int:
    ends = _ends(t)[0]
    n = bisect_left(ends, at)
    return min(ends[n] if n < len(ends) else len(t), at + REACH)


def _negated(t: str, at: int) -> bool:
    """True when a "not" stands before this place in its own clause ("I don't want a fighting game"); one after it, or in another clause, is about something else."""
    return bool(_NOT.search(t[_start(t, at):at]))


def _refused(t: str, at: int) -> bool:
    """_negated, for a number: "without blood, with 8 fighters" is written without the comma too, and there the "without" ends at the "with"."""
    return _negated(t[:at] if not (w := _WITHOUT_WITH.search(t, _start(t, at), at)) else ' ' * w.end() + t[w.end():at], at)


def _clause(t: str, at: int) -> str:
    return t[_start(t, at):_end(t, at)]


def _value(word: str) -> int:
    return int(word) if word.isdigit() else _NUMBERS[word.replace('-', ' ')]


@lru_cache(maxsize=8)
def _chosen(t: str) -> list:
    """The places where the request speaks of choosing WHO to play: a choice of a level, of a difficulty or of how many players is about something else."""
    return [m for m in _CHOOSE.finditer(t) if _CHOSEN_AFTER.match(t[m.end():_end(t, m.end())]) or _CHOSEN_BEFORE.search(t[_start(t, m.start()):m.start()])]


@lru_cache(maxsize=8)
def _counts(t: str) -> list:
    """The numbers written right beside fighters, without the ones of one match or one team: [(match, number)]. The first 200 of a request: no request a person writes has more."""
    return [(m, _value(m[1])) for m in islice(_COUNT.finditer(t), 200) if not _refused(t, m.start()) and not _AT_ONCE.search(_clause(t, m.start()))]


def to_choose_from(text: str | None) -> int | None:
    """The number written right beside "to choose from" ("10 לוחמים לבחירה", "choose from 12 characters"), 2 or more; None without one, or when two different ones are written."""
    t = _plain(text)
    found = {_value(m[1]) for rx in _TO_CHOOSE for m in rx.finditer(t) if not _refused(t, m.start())} - {0, 1}
    return found.pop() if len(found) == 1 else None


def fighters_asked(text: str | None) -> int | None:
    """How many fighters the customer wrote, by the words alone: the number to choose from, else the one number of fighters in the request. None when it is not clear: a 2 alone is what every fight
    has ("two fighters face off"), a number "in each match" or "per team" is not the roster, and two different numbers do not say which. None means at least ROSTER_MIN, never a guess."""
    t = _plain(text)
    n = to_choose_from(t)
    if n is not None:
        return n
    found = {n for _m, n in _counts(t)} - {0, 1, 2}
    return found.pop() if len(found) == 1 else None


def _between_people(t: str, at: int) -> bool:
    """Whether the battles named just before `at` are between people: "battles with 8 fighters", not "tank battles with 8 characters". The words up to the first person decide."""
    people = _PEOPLE.search(t, at, at + 4 * REACH)
    return bool(people) and not _ELSE.search(t, at, people.start())


def is_fight(text: str | None) -> bool:
    """True when the request plainly asks for a fighting game whose fighter can be chosen. In doubt it is False, and the build is exactly the one it always was."""
    t = _plain(text)
    chosen = [_negated(t, m.start()) for m in _chosen(t)]
    if chosen and all(chosen):
        return False                                              # "without character selection"
    if _ONE.search(t) and not chosen and fighters_asked(t) is None:
        return False                                              # one hero and nobody to choose
    fighters = 'לוחמ' in t or fighters_asked(t) is not None or bool(chosen)
    for rx in (_FIGHT, _FIGHT_ALONE) + ((_FIGHT_WITH,) if fighters else ()):
        if any(not _negated(t, m.start()) and (rx is not _FIGHT_WITH or _between_people(t, m.end())) for m in rx.finditer(t)):
            return True
    return any(not _negated(t, m.start()) for m in _WEAK.finditer(t)) and bool(_DUEL.search(t)) and 'לוחמ' in t


def _quoted(t: str, quote: str) -> list:
    """Where the quote stands in the request, word for word: [(from, to)]; [] for words the customer never wrote, and for a few letters that prove nothing."""
    quote = quote.replace('\n', ' ')
    return [(m.start(), m.end()) for m in islice(re.finditer(re.escape(quote), t.replace('\n', ' ')), 50)] if len(quote) >= 5 else []


@lru_cache(maxsize=8)
def _first_asked(t: str) -> int:
    """Where the request first asks for a fighting game: another game named after it (a bonus race, an arena from a card game) is a part of it, not what is asked for."""
    named = (m.start() for m in islice(_FIGHT.finditer(t), 200) if _COUNT.search(t, _start(t, m.start()), _end(t, m.end())))      # "Mortal Kombat with 8 fighters"
    return min([next((m.start() for m in _ASKED.finditer(t) if not _negated(t, m.start())), len(t)), next((x for x in named if not _negated(t, x)), len(t))])


def _another_game(t: str, at: int, to: int, *, strict: bool) -> bool:
    """Whether the quoted words, read with the whole of their clauses, show that no fighter is to be chosen: another kind of game is asked for, or a "not" stands before the fighting game. Other
    words of the fighting game show nothing. `strict`: the customer wrote a number of fighters or a choice of one; then "I want ..." with no kind of game in it is not enough."""
    a, b = _start(t, at), _end(t, to)
    if any(m.start() <= _first_asked(t) and not _negated(t, m.start()) for m in _OTHER_GAME.finditer(t, a, b)):
        return True                                               # "a trivia game about Street Fighter": the name of a fighting game stands beside it
    said = [m.start() for rx in (_FIGHT, _WEAK) for m in rx.finditer(t, a, b)]
    if said:
        return all(_negated(t, x) for x in said)                  # every mention of a fight in these words is a "not"
    return not strict and any(not _negated(t, m.start()) for rx in (_WANT, _ONE) for m in rx.finditer(t, a, b))


def choice(text: str | None, answer=None) -> dict:
    """What this request, one that is_fight, is built as: {'roster', 'fighters': the number the customer wrote or None, 'basis': 'model' | 'words', 'quote'}. `answer`: the model's "fighting_game",
    {"roster", "fighters", "quote"}. What the words found stands: a number the customer wrote is never dropped or changed by the model, and "no roster" counts only with a quote that shows another
    game. A number the words could not settle (two are written) is the model's to settle, with a quote where it stands beside the fighters."""
    t, number = _plain(text), fighters_asked(text)
    by_words = {'roster': True, 'fighters': number, 'basis': 'words', 'quote': None}
    if not isinstance(answer, dict) or not isinstance(answer.get('roster'), bool):
        return by_words
    quote = _plain(answer.get('quote')) if isinstance(answer.get('quote'), str) else ''
    places = _quoted(t, quote)
    if not answer['roster']:
        strict = number is not None or any(not _negated(t, m.start()) for m in _chosen(t))
        shown = any(_another_game(t, at, to, strict=strict) for at, to in places)
        return {'roster': False, 'fighters': None, 'basis': 'model', 'quote': quote[:200]} if shown else by_words
    n = answer.get('fighters')
    if number is None and type(n) is int and n >= 2 and any(n == v and at <= m.start() and m.end() <= to for m, v in _counts(t) for at, to in places):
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
def plan(jobs: list, *, room: int, chars, money: Decimal | None, usd, paid, later=lambda j: False, keep=lambda jobs: 0) -> tuple:
    """(jobs in the order they are asked, jobs left out as [(job, reason)], characters used). `jobs`: ('motion', role, kind, motion) and ('live', n, 'stage', moving), without the ones already made.
    The groups: the seven core rounds, then the arenas one by one, then the three more rounds, then the clips `later` names, one by one. A round is one motion for every fighter that still misses it and is taken WHOLE or not at all; after
    a round that does not fit no later round is taken, so no fighter is ahead of another. `room`: characters left in the repository, `chars(job)` the most a job may take of them. `money`: what is
    left under the build's cap (None: not known here, the journal's own cap still holds), `usd(job)` its price (None: unknown), `paid(job)`: bought by an earlier attempt of this build, costs nothing now."""
    have, held = [], 0
    for j in jobs:          # what is already bought is collected first, also alone out of its round: the rules of the room only stop purchases
        if held + chars(j) <= room and paid(j):
            have.append(j)
            held += chars(j)
    jobs = [j for j in jobs if j not in have]
    motions = [j for j in jobs if j[0] == 'motion' and not later(j)]
    order = {m: i for i, m in enumerate(PRIORITY)}          # without a declared person this is CORE then MORE, as ever
    by_motion: dict = {}
    for j in sorted(motions, key=lambda j: (order.get(j[3], len(order)), j[3], _order(j[1]))):
        by_motion.setdefault(j[3], []).append(j)
    rounds = list(by_motion.values())
    first = (*CORE, 'run')
    groups = [('round', g) for g in rounds if g[0][3] in first] + [('arena', [j]) for j in jobs if j[0] == 'live'] + [('round', g) for g in rounds if g[0][3] not in first] + [('later', [j]) for j in jobs if later(j)]
    kept, left, used, closed, short = have, [], held, None, False
    for what, group in groups:
        size = sum(chars(j) for j in group)
        prices = [Decimal('0') if paid(j) else usd(j) for j in group]
        cost = sum((p for p in prices if p is not None), Decimal('0'))
        why = closed if what == 'round' else None
        if what == 'later' and short:          # no room is given to a later clip while one of higher priority is left out for it: the next repair round needs it
            why = 'no room in the repository: a clip of higher priority was left out for it'
        if why is None and used + size + (keep(kept) if what == 'later' else 0) > room:          # `keep`: the room the clips already taken still need
            why = f'no room in the repository: {size:,} characters are needed and {max(0, room - used):,} are left'
            short = short or (what != 'later' and size <= room)          # one that could never fit keeps nothing from the others
        if why is None and money is not None and cost > max(Decimal('0'), money):          # what is paid costs 0 and is taken also when less than nothing is left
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
        mine = MV.wanted(rep, role, (rows.get(role) or {}).get('kind') or 'hero', 'fight')
        has = [m for m in mine if m in art.motions.get(role, {})]
        fighters[role] = {'has': has, 'missing': {m: str(why.get((role, m)) or 'not made: no reason was recorded')[:200] for m in mine if m not in has}}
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
        'customer wants to CHOOSE FROM; not how many fight at once ("two fighters in each match"), not a number of players, stages or rounds; null (and quote null) when the request does not say; when the request writes one number of fighters, that number holds whatever you answer. When it is a number, '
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
