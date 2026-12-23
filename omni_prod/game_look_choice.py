"""The look of a game's pictures as a field of the brief the customer approves (the owner, 2026-12-23: "מאשר מה שצריך העיקר להתקדם", of a list that held "מראה התמונות").

A list of words cannot read every phrasing of a look (#918 broke 26 sentences while it mended others). So the look is a value the customer SEES: one row of the summary of a game,
"מראה התמונות", with ארקייד / ריאליסטי / רגיל. The model that already leads the conversation says it with an exact quote of the message; when it says nothing, the words are read as before
(game_look.read). A later message changes it. It is kept in `brief.assets`, which is part of the brief's fingerprint, so a look changed after the approval needs a new approval.

Only where the pictures are drawn for this account (game_studio_art.art_enabled: OMNI_GAME_FREE_ART=owner and the owner's own account). For everyone else nothing is stored, shown or sent.
"""
from __future__ import annotations

from . import game_look
from .game_look import Asked, read

KEY = 'game_look'                                   # in Brief.assets: {'value', 'source': 'model' | 'words' | 'default', 'quote'?}
USUAL = 'usual'
# the value -> the look of the pictures (game_look.LOOKS). The names stored and written say no "3D": other readers of the approved text ask whether a 3D game was requested.
VALUES = {'arcade': 'arcade-90s', 'realistic': 'realistic-3d', USUAL: None}
_OF_LOOK = {look: value for value, look in VALUES.items()}
_SEED = {'arcade': '90s arcade graphics.', 'realistic': 'Realistic graphics.'}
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
    return art_enabled(account_id)


def valid(raw, message: str) -> dict | None:
    """The model's `game_look`, exactly as specified and with evidence the message holds, else None (the caller logs it; the words are then read)."""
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


def _by_words(current: str, message: str) -> str | None:
    """What this message's own words do to the look: a value, or None when they say nothing about it. Two looks at once say nothing: none is chosen for the customer."""
    said = read(message)
    if said.look:
        return _OF_LOOK[said.look]
    others = [look for look in said.wanted if look != VALUES[current]]
    if len(said.wanted) == 2 and len(others) == 1:
        return _OF_LOOK[others[0]]                 # the look they see beside another one: "realistic instead of the arcade look" names the new one
    if said.wanted or current not in _SEED:
        return None
    return USUAL if not read(_SEED[current] + '\n' + message).wanted else None          # "not arcade" after an arcade look takes it back


def settle(brief, message: str, model: dict | None = None) -> bool:
    """Record the look of a game's brief from the message just read; True when the CUSTOMER's words changed the look shown. The model's quoted reading wins, then the words of the message,
    then what is held; a brief with no value yet reads the whole request."""
    before = held(brief)
    current = before if before is not None else _OF_LOOK[read(brief.prompt).look]
    if model is not None:
        value, source, quote = model['value'], 'model', model['evidence']
    else:
        value, source, quote = _by_words(current, message), 'words', None
    if value is None or (value == before):
        if before is None:
            brief.assets[KEY] = {'value': current, 'source': 'default' if current == USUAL else 'words'}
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
    return None if value is None else LINE + value + '.'


def of_request(full_prompt: str) -> Asked:
    """The look of the pictures of a build: the approved line, else (a request with no such line: a direct brief, a conversation of before the field) the words, as always."""
    from .capability_planner import _approved_lines
    found = [x[len(LINE):].strip().rstrip('.') for x in _approved_lines(full_prompt) if x.startswith(LINE)]
    if not found:
        return game_look.asked(full_prompt)
    if found[-1] not in VALUES:
        raise ValueError(f'unknown look of the pictures in the approved brief: {found[-1]!r}')
    look = VALUES[found[-1]]
    if look is None:
        return Asked(None, game_look.asked(full_prompt).note, ())          # two looks in the words, none chosen: the build's report still says so
    return Asked(look, None, (look,))
