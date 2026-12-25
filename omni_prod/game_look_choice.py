"""The look of a game's pictures as a field of the brief the customer approves (the owner, 2026-12-23: "מאשר מה שצריך העיקר להתקדם", of a list that held "מראה התמונות").

A list of words cannot read every phrasing of a look (#918 broke 26 sentences while it mended others). So the look is a value the customer SEES: one row of the summary of a game,
"מראה התמונות", with ארקייד / ריאליסטי / רגיל. The model that already leads the conversation says it with an exact quote of the message; when it names none, the look
stays; the first request, and a message no model read, are read by their words. A later message changes it. It is kept in `brief.assets`, which is part of the brief's fingerprint, so a look changed after the approval needs a new approval.

Only where the pictures are drawn for this account (game_studio_art.art_enabled: OMNI_GAME_FREE_ART=owner and the owner's own account). For everyone else nothing is stored, shown or sent.
"""
from __future__ import annotations

import re

from . import game_look
from .game_look import Asked, read

KEY = 'game_look'                                   # in Brief.assets: {'value', 'source': 'model' | 'words' | 'default', 'quote'?, 'undecided'?}
USUAL = 'usual'
# the value -> the look of the pictures (game_look.LOOKS). The names stored and written say no "3D": other readers of the approved text ask whether a 3D game was requested.
VALUES = {'arcade': 'arcade-90s', 'realistic': 'realistic-3d', USUAL: None}
_OF_LOOK = {look: value for value, look in VALUES.items()}
_SEED = {'arcade': '90s arcade graphics.', 'realistic': 'Realistic graphics.'}
UNDECIDED = ' (two looks were asked for, none was chosen)'
LINE = 'Look of the pictures (approved): '          # the line of the approved brief the worker reads
ROW = {'he': ('מראה התמונות', {'arcade': 'ארקייד', 'realistic': 'ריאליסטי', USUAL: 'רגיל'}),
       'en': ('Look of the pictures', {'arcade': 'Arcade', 'realistic': 'Realistic', USUAL: 'Usual'}),
       'ar': ('مظهر الصور', {'arcade': 'أركيد', 'realistic': 'واقعي', USUAL: 'عادي'})}
MAX_QUOTE_CHARS = 120

# added to the led rules (intake/model_led.system) only where `on` is true
MODEL_RULE = (
    ' 11. GAME PICTURES: only for a game, and only when the CURRENT message says how its pictures should LOOK, add the JSON key "game_look": {"value": "arcade" (the look of 1990s arcade '
    'machines) | "realistic" (realistic, photo-like or realistic 3D pictures) | "usual" (the customer takes such a look back, or asks for another drawn style), "evidence": an EXACT quote of the '
    'message}. The whole meaning decides: realistic physics, sounds or moves, or an arcade machine inside the game, are not a look of the pictures: leave the key out.')


def on(account_id) -> bool:
    from .game_studio_art import art_enabled
    from .pricing import owner_account
    return owner_account(account_id) and art_enabled(account_id)          # the owner first: an unknown value of the flag, which raises, never stops another account's conversation


def valid(raw, message: str) -> dict | None:
    """The model's `game_look`, exactly as specified and with evidence the message holds, else None (the caller logs it and the look stays as it is)."""
    from .intake.interpreter import normalize_for_evidence
    if not isinstance(raw, dict) or not isinstance(raw.get('value'), str) or raw['value'] not in VALUES or not isinstance(raw.get('evidence'), str):
        return None
    quote = normalize_for_evidence(raw['evidence'])
    if len(quote) < 3 or quote not in normalize_for_evidence(message):
        return None
    return {'value': raw['value'], 'evidence': ' '.join(raw['evidence'].split())[:MAX_QUOTE_CHARS]}


def held(brief) -> str | None:
    """The value stored in the brief, None when it has none (a brief of before this field, another account, not a game). An unknown value raises."""
    value = ((getattr(brief, 'assets', None) or {}).get(KEY) or {}).get('value')
    if value is not None and value not in VALUES:
        raise ValueError(f'unknown look of the pictures in the brief: {value!r}')
    return value


# ---- a message with no reading of the model (its call failed): only a plain request about the whole drawing changes the look -----------------------------------------------
# "the crowd should be realistic" names a look and asks for one thing, so a clause counts only when EVERY word of it is in this short vocabulary; anything else leaves the look as it is, and the
# customer sees the row. This does not touch game_look's own word lists, which read a whole request.
_ARC, _REA = r"[והבלמכש]{0,3}ארקייד\w*|arcade|(?:ال)?[أا]ركيد", r"[והבלמכש]{0,3}(?:פוטו)?ריאליסט\w*|(?:photo)?realis(?:tic|m)|(?:ال)?واقعي\w*"
_MENTION = {'arcade': re.compile(rf"(?i){_ARC}"), 'realistic': re.compile(rf"(?i){_REA}")}
_NINETIES = r"שנות|שנים|ה|90|ה90|90s|90's|1990s|nineties|תשעים|התשעים"
_WHOLE = re.compile(r"(?i)[והבלמש]{0,2}(?:גרפיק\S*|ציור|ציורים|איורים|סגנון|מראה|תמונות)|graphics|art|visuals|style|look|pictures|images|drawings|(?:و|ب|ل)?(?:ال)?(?:رسوم|رسومات|جرافيك|مظهر|أسلوب|صور)")
_USUAL = re.compile(r"(?i)[הל]?רגיל(?:ה|ים|ות)?|usual|normal|regular|(?:ال)?عادي\S*")
_NEG = re.compile(r"(?i)ו?לא|ו?בלי|ללא|not|no|without|don't|بدون|ليس|لا")
_INSTEAD = re.compile(r"(?i)במקום|instead|بدل|بدلا")
_REPLACE = re.compile(r"(?i)(?:תחליפ\S*|תחליף|להחליף|החליפו|תעבור|תעברו|לעבור|תשנה|תשנו|לשנות|replace|change|switch|move)")
_OTHER = re.compile(r"(?i)אני|אנחנו|רוצה|רוצים|רציתי|בעצם|עדיף|אפשר|תעשה|תעשו|יהיה|תהיה|יהיו|שיהיה|שתהיה|שיהיו|עם|את|של|כל|אל|בבקשה|כן|עכשיו|דווקא|פשוט|יותר|תחזור|תחזרו|תחזיר|תחזירו|לחזור|נחזור|"
                    r"תודה|אבל|אלא|ו?תלת|בתלת|לתלת|ממד|מימד|ממדי|משחק|המשחק|למשחק|ו?ב|ל|i|we|want|wanted|would|like|prefer|actually|please|make|use|with|the|a|an|in|of|to|from|back|go|return|all|be|should|"
                    r"now|but|more|yes|thanks|3d|game|أريد|نريد|في|من|إلى|اللعبة|لعبة|فضلك")
_NINE = re.compile(rf"(?i){_NINETIES}")


def _words(text: str) -> list:
    return [w for w in re.sub(r"[-\u05be–—_/,:;.!?\"()«»]", ' ', re.sub('[’‘`׳]', "'", text)).split()]


def _plain(words: list) -> bool:
    return all(any(p.fullmatch(w) for p in (*_MENTION.values(), _WHOLE, _USUAL, _NEG, _INSTEAD, _REPLACE, _OTHER, _NINE)) for w in words)


def _named(words: list) -> list:
    """(place, value) of every look named, in order."""
    return [(i, v) for i, w in enumerate(words) for v, p in _MENTION.items() if p.fullmatch(w)]


def _swapped_to(words: list) -> str | None:
    """"X instead of Y", "replace Y with X": X. None when the words are not such a swap of the two looks."""
    named = _named(words)
    if len(named) != 2 or named[0][1] == named[1][1]:
        return None
    at = next((i for i, w in enumerate(words) if _INSTEAD.fullmatch(w)), None)
    if at is not None:
        refused = next((v for i, v in named if i > at), None)
        return next(v for _i, v in named if v != refused) if refused else None
    at = next((i for i, w in enumerate(words) if _REPLACE.fullmatch(w)), None)
    if at is None or named[0][0] < at:
        return None
    into = [v for i, v in named if words[i - 1].lower() in ('to', 'with', 'into', 'ל', 'ב', 'إلى')]
    return into[0] if len(into) == 1 else named[1][1]


def _refused_swap(words: list) -> bool:
    """A swap ("change", "instead") with a refusal anywhere in its sentence; "אל" refuses only right before the verb ("אל תחליף"), and is "to" elsewhere."""
    swap = [i for i, w in enumerate(words) if _INSTEAD.fullmatch(w) or _REPLACE.fullmatch(w)]
    return bool(swap) and (any(_NEG.fullmatch(w) for w in words) or any(i and words[i - 1] in ('אל', 'ואל') for i in swap))


def _typed_value(message: str) -> str | None:
    """The whole row typed back: "מראה התמונות: רגיל". Its value alone ("רגיל") may answer another question ("easy, normal or hard?"), so it is never read here."""
    said = ' '.join(_words(message)).lower()
    for label, names in ROW.values():
        for value, name in names.items():
            if said == f'{label} {name}'.lower():
                return value
    return None


def _by_words(current: str, message: str) -> str | None:
    """What this message's own words do to the look: a value, or None when they do not plainly ask about the whole drawing."""
    sentences = [_words(x) for x in re.split(r'[.!?;\n]+', message)]
    if len(_words(message)) == 1:
        return None                                # one word may answer another question
    if any(_named(words) and _refused_swap(words) for words in sentences):
        return None                                # "don't change from arcade to realistic", "not realistic instead of arcade"
    for words in sentences:
        to = _swapped_to(words) if _plain(words) else None
        if to:
            return to
    if current in _SEED:
        words = _words(message)
        if any(v == current and not any(_NEG.fullmatch(w) for w in words[max(0, i - 3):i]) for i, v in _named(words)):
            return None                            # the look they see is named, and not refused: it stays
    clauses = [c for c in re.split(r'[.!?;,\n]+|\s-\s|\sאבל\s|\sbut\s', message) if c.strip()]
    alone = all(_plain(_words(c)) for c in clauses)
    found = set()
    for clause in clauses:
        words = _words(clause)
        whole = any(_WHOLE.fullmatch(w) for w in words)
        if not _plain(words) or not (whole or alone):
            continue
        said = read(clause).look
        if said:
            found.add(_OF_LOOK[said])
        elif whole and any(_USUAL.fullmatch(w) for w in words) and not any(_NEG.fullmatch(w) for w in words):
            found.add(USUAL)
        elif current in _SEED and _named(words) and not read(_SEED[current] + '\n' + clause).wanted:
            found.add(USUAL)                       # "not arcade" after an arcade look takes it back
    if len(found) == 2 and USUAL in found:
        found.discard(USUAL)                       # "not arcade, realistic graphics"
    return found.pop() if len(found) == 1 else None


def settle(brief, message: str, model: dict | None = None, *, model_read: bool = False) -> bool:
    """Record the look of a game's brief from the message just read; True when the CUSTOMER's words changed the look shown. The model's quoted reading wins. When the model read the message
    (`model_read`) and named no look, nothing changes: a word in it is about one thing in the game, not about the drawing. Only a message no model read is read by its words. The whole row
    typed back counts in any case. A brief with no value yet reads the whole request, as a build of it always did."""
    before = held(brief)
    asked_first = read(brief.prompt)
    current = before if before is not None else _OF_LOOK[asked_first.look]
    typed = _typed_value(message)
    if model is not None:
        value, source, quote = model['value'], 'model', model['evidence']
    elif typed is not None:
        value, source, quote = typed, 'words', None
    else:
        first = before is None and message.strip() in (brief.prompt or '')
        value, source, quote = (None if model_read or first else _by_words(current, message)), 'words', None
    undecided = bool((brief.assets.get(KEY) or {}).get('undecided'))
    if value is None or (value == before and not undecided):
        if before is None:
            brief.assets[KEY] = {'value': current, 'source': 'default' if current == USUAL else 'words', **({'undecided': True} if len(asked_first.wanted) > 1 else {})}
        return False
    brief.assets[KEY] = {'value': value, 'source': source, **({'quote': quote} if quote else {})}
    return before is not None or value != current


def row(brief, lang: str) -> tuple[str, str, bool]:
    """(label, value, False): the row of the summary: exactly what a build of this brief draws, also for a brief with no value of its own."""
    from .discovery import requirements_text
    label, names = ROW[lang if lang in ROW else 'en']
    return label, names[held(brief) or _OF_LOOK[of_request((brief.prompt or '') + requirements_text(brief)).look]], False


def line(brief) -> str | None:
    value = held(brief)
    if value is None:
        return None
    return LINE + value + (UNDECIDED if brief.assets[KEY].get('undecided') else '') + '.'


def _approved(full_prompt: str) -> str | None:
    from .capability_planner import _approved_lines
    found = [x[len(LINE):].strip().rstrip('.') for x in _approved_lines(full_prompt) if x.startswith(LINE)]
    if found and found[-1].removesuffix(UNDECIDED) not in VALUES:
        raise ValueError(f'unknown look of the pictures in the approved brief: {found[-1]!r}')
    return found[-1] if found else None


def of_request(full_prompt: str) -> Asked:
    """The look of the pictures of a build: the approved line, else (a request with no such line: a direct brief, a conversation of before the field) the words, as always."""
    value = _approved(full_prompt)
    if value is None:
        return game_look.asked(full_prompt)
    look = VALUES[value.removesuffix(UNDECIDED)]
    if look is None:          # two looks in the words and none chosen: the build's report says so; "usual" that the customer chose is a choice
        return Asked(None, game_look.asked(full_prompt).note if value.endswith(UNDECIDED) else None, ())
    return Asked(look, None, (look,))


# ---- the approved look wins over the words of another look that stayed in the request ------------------------------------------------------------------------------------
# The description of the game opens every picture's prompt, and it is made from the customer's whole request: "90s arcade" of the first message is still there after they moved to realistic.
# Two places, because each alone leaves a gap: the translation is told to leave the style out (a request with no Hebrew or Arabic is not translated), and every prompt ends with who decides.
TRANSLATOR_RULE = (' The art style of the picture is decided elsewhere: say nothing about a drawing style, a rendering technique, a degree of realism or a graphics era, even when the description '
                   'names one.')
# Said to the translator of every game: its description is the whole request, and the English line is for the pictures alone.
GAME_TRANSLATION_TOKENS = 500      # room for GAME_RULE's 1,200 characters in one answer (an estimate: about 4 characters a token)
GAME_RULE = (' The description is the whole request for a game. Write what the pictures need, in at most 1,200 characters: what kind of game it is, every place it goes through, and who the '
             'characters are and how each one looks. Leave out the rules, the controls, the screens, the score and the device.')
STYLE_WINS = 'The art style in the first line decides. Any other art style, graphics era or degree of realism named in the description of the game is an earlier wish: do not draw it.'
_NOT = {'arcade': 'not in the style of a 1990s arcade game', 'realistic': 'not photorealistic and not a realistic 3D render'}


def last_line(value: str | None, words: str) -> str | None:
    """The line that closes every picture's prompt, or None (no approved look, or a usual one that nothing in the request contradicts: the prompt is as before). `words`: the customer's own.
    A usual look refuses only the looks the words name: another drawn style the customer described (watercolour) is still theirs."""
    if value is None:
        return None
    if VALUES[value] is not None:
        return STYLE_WINS
    named = [_NOT[v] for v, look in VALUES.items() if look and any(look in read(line).wanted for line in (words or '').splitlines())]
    return f'Draw it {" and ".join(named)}, whatever the description of the game says.' if named else None


def last_line_of_request(full_prompt: str) -> str | None:
    from .capability_planner import recorded_picture_answer
    from .site_content.facts import request_text
    value = _approved(full_prompt)
    return last_line(value.removesuffix(UNDECIDED) if value else None, '\n'.join(t for t in (request_text(full_prompt), recorded_picture_answer(full_prompt or '')) if t))


def translator_rule(line: str | None) -> str:
    return GAME_RULE + (TRANSLATOR_RULE if line == STYLE_WINS else '')


class _Closing:
    """An image provider that ends every prompt with one line; the quote and the request are of the same text, everything else is the provider's own."""

    def __init__(self, inner, line: str):
        self._inner, self._line = inner, line

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def _with(self, req):
        import dataclasses
        return dataclasses.replace(req, constraints={**req.constraints, 'prompt': req.constraints['prompt'] + '\n' + self._line})

    def quote(self, req):
        return self._inner.quote(self._with(req))

    def submit(self, req, *, idempotency_key):
        return self._inner.submit(self._with(req), idempotency_key=idempotency_key)


def closing(provider, line: str | None):
    return _Closing(provider, line) if line else provider
