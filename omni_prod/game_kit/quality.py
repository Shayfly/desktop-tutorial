"""The design contract of a game (2026-12-12, owner order "no generic results"; audit: docs/work/game-quality-audit.md).

`schema.validate` says whether a definition can be PLAYED. `game_probe` says whether it WORKS. Nothing said whether it is any GOOD:
a platformer of one flat level, a runner whose text cannot be read on its own background, a Hebrew game whose texts are
English, all passed both. This module is that third check: deterministic, no model, no browser, run on the definition the model
wrote. Its findings are plain sentences; the builder sends them back to the model once, in the corrective call it already makes.

Honest limits, said here and in the audit: it measures structure (levels that get harder, platforms at different heights,
contrast, the language of the words), not fun. A runner has no difficulty ramp in the engine (runtime.js: one speed and one
spacing for the whole run), so for a runner the contract can only refuse a trivially empty run.

The switch is `OMNI_GAME_QUALITY`: `off` (the default: the builder's behaviour is what it was: same calls, same prompts, same
checks; the delivered page is NOT the same bytes, because runtime.js now carries the HUD scale code: `build_html` of
samples/runner.json is 55389 bytes on main and 57309 bytes on this branch, same behaviour at scale 1) or `owner` (the owner's account
only, as `OMNI_OUTPUT_GAME=owner`). Any other value raises (CLAUDE.md section 3).
"""
from __future__ import annotations

import os
import re

QUALITY_MODES = ('off', 'owner')
MIN_START_TEXT = 20             # characters: a sentence that tells the player what to do, not a title
MIN_THEME = 20                  # characters of the art theme: "a game" draws the same image as every other game
MIN_TEXT_CONTRAST = 3.0         # the HUD's words on the HUD's plate (WCAG's large-text floor: the HUD is 22 px, bold 600)
MIN_OBJECT_CONTRAST = 2.0       # player, enemy and item against the background: shapes on a gradient, not text
MIN_PLAYER_ENEMY_DISTANCE = 90  # RGB distance: the player must not be the same colour as what kills it
MIN_PLATFORMER_LEVELS = 3
MIN_SHOOTER_WAVES, MIN_SHOOTER_SPEEDS = 5, 3
MIN_RUNNER_LENGTH_S, MIN_RUNNER_OBSTACLE_RATE = 30, 3
MIN_MATCH_COLORS, MIN_MATCH_CELLS = 4, 36

def _block(lo: int, hi: int):          # a Unicode block as a character class, written with numbers so no invisible character is in the source
    return re.compile('[' + chr(lo) + '-' + chr(hi) + ']')


_HEBREW, _ARABIC = _block(0x0590, 0x05FF), _block(0x0600, 0x06FF)
_SCRIPT = {'he': _HEBREW, 'ar': _ARABIC, 'en': re.compile('[A-Za-z]')}
# an English WORD (4 or more lowercase letters, so a key name such as Space or WASD is not one) inside a Hebrew or Arabic text
_ENGLISH_WORD = re.compile(r'\b[a-z]{4,}\b')
_FOREIGN = {'he': _ENGLISH_WORD, 'ar': _ENGLISH_WORD, 'en': _block(0x0590, 0x06FF)}


def quality_mode(env=None) -> str:
    raw = ((os.environ if env is None else env).get('OMNI_GAME_QUALITY') or 'off').strip().lower()
    if raw not in QUALITY_MODES:
        raise ValueError(f'OMNI_GAME_QUALITY must be one of {list(QUALITY_MODES)}, not {raw!r}')
    return raw


def quality_enabled(account_id, env=None) -> bool:
    """May THIS account's game be held to the design contract? `owner` is the owner's own account, hard-coded as
    OMNI_OUTPUT_GAME=owner is (pricing.owner_account), never an operator-supplied list."""
    mode = quality_mode(env)
    if mode == 'off':
        return False
    from ..pricing import owner_account
    return owner_account(account_id)


# ---- colour, as the runtime draws it ---------------------------------------------------------------------------------
def _rgb(hexcolor: str) -> tuple[int, int, int]:
    n = int(hexcolor[1:], 16)
    return n >> 16, n >> 8 & 255, n & 255


def _shade(rgb, f: float):
    """runtime.js shade(): toward white for f > 0, toward black for f < 0."""
    return tuple(round(max(0, min(255, v + (255 - v) * f if f > 0 else v * (1 + f)))) for v in rgb)


def _luminance(rgb) -> float:
    def lin(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(v) for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b) -> float:
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _distance(a, b) -> float:
    return sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5


def hud_plate(bg_hex: str):
    """The colour behind the HUD's words: the top of the background gradient (shade +0.18) under the plate's 28% black."""
    top = _shade(_rgb(bg_hex), 0.18)
    return tuple(round(v * 0.72) for v in top)


def _palette_findings(defn) -> list[str]:
    p = defn['palette']
    out = []
    plate = hud_plate(p['bg'])
    text = contrast(_rgb(p['text']), plate)
    if text < MIN_TEXT_CONTRAST:
        out.append(f"palette.text {p['text']} on the HUD plate over palette.bg {p['bg']} has contrast {text:.1f}:1; "
                   f'at least {MIN_TEXT_CONTRAST:.0f}:1 is needed to read the score (use a much lighter text on a dark bg, or the reverse)')
    bg = _rgb(p['bg'])
    for role in ('player', 'enemy', 'item'):
        c = contrast(_rgb(p[role]), bg)
        if c < MIN_OBJECT_CONTRAST:
            out.append(f"palette.{role} {p[role]} against palette.bg {p['bg']} has contrast {c:.1f}:1; "
                       f'at least {MIN_OBJECT_CONTRAST:.0f}:1 is needed to see it')
    if _distance(_rgb(p['player']), _rgb(p['enemy'])) < MIN_PLAYER_ENEMY_DISTANCE:
        out.append(f"palette.player {p['player']} and palette.enemy {p['enemy']} are nearly the same colour; "
                   'the player must not look like what hurts them')
    return out


def _text_findings(defn) -> list[str]:
    lang, texts, out = defn['lang'], defn['texts'], []
    for key in ('start', 'win', 'lose', 'score'):
        t = texts[key]
        if not _SCRIPT[lang].search(t):
            out.append(f'texts.{key} has no {lang!r} letters: every text must be in the language of lang ({lang!r})')
        elif _FOREIGN[lang].search(t):
            out.append(f'texts.{key} mixes in words of another language; write it in the language of lang ({lang!r})')
    if len(texts['start'].strip()) < MIN_START_TEXT:
        out.append(f'texts.start is too short to teach the controls: at least {MIN_START_TEXT} characters '
                   '(what to do, and the keys or touch to do it with)')
    if texts['win'].strip() == texts['lose'].strip():
        out.append('texts.win and texts.lose are the same text')
    return out


# ---- the levels ------------------------------------------------------------------------------------------------------
def _gap_runs(bottom_row: str) -> int:
    return len(re.findall(r'[^#]+', bottom_row))


def platformer_level_facts(rows: list[str]) -> dict:
    flat = ''.join(rows)
    return {'coins': flat.count('o'), 'enemies': flat.count('E'), 'spikes': flat.count('^'), 'gaps': _gap_runs(rows[-1]),
            'platform_rows': sum(1 for r in rows[:-1] if '#' in r)}


def hazards(facts: dict) -> int:
    return facts['enemies'] + facts['spikes'] + facts['gaps']


def _platformer_findings(defn) -> list[str]:
    levels, out = defn['levels'], []
    if len(levels) < MIN_PLATFORMER_LEVELS:
        out.append(f'a platformer needs at least {MIN_PLATFORMER_LEVELS} levels, one new idea each (levels has {len(levels)})')
    if len({tuple(lv['rows']) for lv in levels}) != len(levels):
        out.append('two levels are the same drawing; every level must be different')
    facts = [platformer_level_facts(lv['rows']) for lv in levels]
    for i, f in enumerate(facts):
        if f['coins'] < 3:
            out.append(f'levels[{i}] has {f["coins"]} coins; at least 3 (the player needs something to collect and a path to follow)')
        if f['platform_rows'] < 2:
            out.append(f'levels[{i}] has platforms at {f["platform_rows"]} height(s) above the ground; at least 2 different heights, so that it is a climb and not a corridor')
        if i > 0 and hazards(f) == 0:         # the first level may be a calm start; the later ones must have something to overcome
            out.append(f'levels[{i}] has no enemy, no spike and no gap in the ground: nothing to overcome')
    if len(facts) >= 2 and hazards(facts[-1]) <= hazards(facts[0]):
        out.append(f'the last level has {hazards(facts[-1])} hazards (enemies + spikes + gaps in the ground) and the first has {hazards(facts[0])}; '
                   'the last level must be harder than the first')
    return out


def _shooter_findings(defn) -> list[str]:
    waves, out = defn['levels'][0]['waves'], []
    if len(waves) < MIN_SHOOTER_WAVES:
        out.append(f'a shooter needs at least {MIN_SHOOTER_WAVES} waves (waves has {len(waves)})')
    if len({w['speed'] for w in waves}) < MIN_SHOOTER_SPEEDS:
        out.append(f'the waves use {len({w["speed"] for w in waves})} different speed(s); at least {MIN_SHOOTER_SPEEDS}')
    if len(waves) >= 2 and waves[-1]['speed'] <= waves[0]['speed']:
        out.append(f'the last wave (speed {waves[-1]["speed"]}) is not faster than the first (speed {waves[0]["speed"]}): the game must get harder')
    return out


def _runner_findings(defn) -> list[str]:
    lv, out = defn['levels'][0], []
    if lv['length_s'] < MIN_RUNNER_LENGTH_S:
        out.append(f'the run is {lv["length_s"]} s; at least {MIN_RUNNER_LENGTH_S} s (time_limit_s must stay at least as long)')
    if lv['obstacle_rate'] < MIN_RUNNER_OBSTACLE_RATE:
        out.append(f'obstacle_rate {lv["obstacle_rate"]} is a near-empty road; at least {MIN_RUNNER_OBSTACLE_RATE}')
    return out


def _match_findings(defn) -> list[str]:
    lv, out = defn['levels'][0], []
    if lv['colors'] < MIN_MATCH_COLORS:
        out.append(f'a match board with {lv["colors"]} colours is solved by luck; at least {MIN_MATCH_COLORS}')
    if lv['cols'] * lv['rows'] < MIN_MATCH_CELLS:
        out.append(f'the board is {lv["cols"]}x{lv["rows"]}; at least {MIN_MATCH_CELLS} cells')
    return out


_BY_KIND = {'platformer': _platformer_findings, 'shooter': _shooter_findings, 'runner': _runner_findings, 'match': _match_findings}


def palette_findings(defn: dict) -> list[str]:
    """The colour findings alone (contrast, player against enemy). With the design crew on the customer's brief owns the palette
    (crew_game.GameCrew.check), so the builder keeps these as open findings and does not send them to the model."""
    return _palette_findings(defn)


def design_findings(defn: dict, theme: str = '', *, palette: bool = True) -> list[str]:
    """Every design problem of a VALID version 1 definition (and its art theme), as sentences for the model; [] when it passes.
    A definition that is not valid is the schema's to refuse: this function does not look at one."""
    out = (_palette_findings(defn) if palette else []) + _text_findings(defn) + _BY_KIND[defn['kind']](defn)
    if len((theme or '').strip()) < MIN_THEME:
        out.append(f'art_theme is {len((theme or "").strip())} characters; write at least {MIN_THEME}: a concrete setting, '
                   'a mood and a material (for example "a night market on a Tel Aviv roof, neon, wet stone"), never just "a game"')
    return out


DESIGN_BRIEF = (
    ' DESIGN BRIEF (what a good game is; your answer is checked against it and the findings come back once). '
    'The game must not be generic: give it a concrete setting from the request, and let the title, texts and art_theme say it. '
    f'platformer: {MIN_PLATFORMER_LEVELS} or more levels (total width stays within the limit), every level a different drawing with a new idea, '
    'platforms at 2 or more heights, at least 3 coins, and hazards (E, ^ or a gap in the bottom row) that grow level by level so the last is harder than the first. '
    f'shooter: {MIN_SHOOTER_WAVES} or more waves with {MIN_SHOOTER_SPEEDS} or more different speeds, the last faster than the first. '
    f'runner: length_s at least {MIN_RUNNER_LENGTH_S}, obstacle_rate at least {MIN_RUNNER_OBSTACLE_RATE}. '
    f'match: at least {MIN_MATCH_COLORS} colours and {MIN_MATCH_CELLS} cells. '
    f'Colours: text must read on bg (contrast {MIN_TEXT_CONTRAST:.0f}:1 or more, so a dark bg with light text, or the reverse); '
    f'player, enemy and item each stand out from bg (contrast {MIN_OBJECT_CONTRAST:.0f}:1 or more), and the player is clearly not the enemy colour. '
    f'Texts: every text in the language of lang, texts.start at least {MIN_START_TEXT} characters and says what to do and how '
    '(keys and touch), texts.win and texts.lose different. '
    f'art_theme: at least {MIN_THEME} characters, a concrete setting, a mood and a material.')
