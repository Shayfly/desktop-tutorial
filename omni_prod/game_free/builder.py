"""The builder `free_game_v1`: a game the model WRITES, not one it fills in (2026-12-12, owner: "no templates, free language").

Same engine and same verification chain as every other build (AutonomousProductEngine, investor_app._verification_executor); the four
agents are these:

  GameArchitect (the four-kind builder's, reused)   the spec, deterministically from the customer's request: no model call
  FreeGenerator   ONE model call writes the game's code against the Studio kit (prompt.py); the code is checked by the guard and
                  assembled into a page (assemble.build_page). Code the guard refuses gets exactly one corrective call naming every
                  problem; a second refusal fails the build out loud.
  FreeRepairer    the probe's findings go back to the model with the code it wrote; the answer takes the same road
  FreeProbeExecutor  free_probe (probe.py) plays the page in a real Chromium on a computer, a phone and a phone sideways. A page that is not
                  byte for byte what the assembler makes from its own code fails ("edited by hand"). No browser = NOT_RUN = a failure.

Reached only through worker_tasks.game_engine_for, for a game build whose account OMNI_GAME_FREE allows (flag.py); otherwise the four-kind
builder runs exactly as before.
"""
from __future__ import annotations

import json
import os
import logging
import re

from ..autonomous_core import AutonomousProductEngine, AcceptanceFailure, ExecutionReport
from ..game_serve import SERVER_APP
from ..game_kit.builder import GAME_PROBE_FAILURE_ID, GameArchitect, GameProbeExecutor, GameState, _evidence, _probe_id
from ..product_spec import ProductSpec
from ..repository_patch import parse_patch
from . import probe as P
from .. import game_parts as GP
from .. import game_studio_art as GA
from .. import game_layers as GL
from .. import game_motion as GM
from .. import game_motion_catalog as CAT
from .. import game_moves as MV
from .. import game_roster as R
from ..outside_fault import outside
from ..game_lines import VIDEO_LIVE, customer_lines, no_key_line, no_kind, outcome_sentence, size_lines, unanimated, video_live_line, video_outcome
from .assemble import BUTTONS_MARK, PHONE_MARK, ROSTER_BLOCK, build_page, core
from . import buttons as BT
from .. import game_motion_plan as MP
from .assemble import KIT_RECORD, kit_record, stored_page_problem, with_kit_record
from .flag import clips_enabled
from . import kept_answer
from . import packs as PK
from .flag import depth_enabled
from .guard import MAX_CODE_CHARS, OWNER_MAX_CODE_CHARS, check_code
from .prompt import FIX, KEEP, PHONE_PLAY, SYSTEM

BUILDER_FREE_GAME_V1 = 'free_game_v1'
# The stage's layer in the verification group is the behaviour layer, as the four-kind game stage's is. Registered here and not in
# verification_group.py: that file's sha256 is pinned by committed evidence (tests/test_t4_verification_boundaries.py).
from ..verification_group import _LAYER_IDS
_LAYER_IDS['FreeProbeExecutor'] = 'BEHAVIOR'
PAGE_FILE, CODE_FILE, NOTES_FILE, ART_FILE = 'index.html', 'game.js', '.omni/design.json', '.omni/art.json'
LANGS = ('he', 'ar', 'en')


class InvalidFreeGame(ValueError):
    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__('invalid free game: ' + '; '.join(problems))


class GameArtFailed(RuntimeError):
    """Generated art was on and Google could not draw a picture of the game after one retry (owner 2026-12-21: no drawing in code instead). The build stops loudly;
    failure_code maps it to capability_gate_failed ("we could not prepare a part of it, so we did not deliver it") and the customer can try again."""
    def __init__(self, roles: list[str], reasons: list[str]):
        self.roles = roles
        super().__init__('generated art failed, nothing was drawn in code instead: ' + '; '.join(f'{r}: {why}' for r, why in zip(roles, reasons))[:900])


class GameCodeRejected(ValueError):
    """The model's game code was refused by the checker in every round this build allowed. failure_code maps it to model_game_rejected, not worker_exception."""


OUTPUT_TOKENS = 16000             # one answer is a whole game (a customer's build)
OWNER_OUTPUT_TOKENS = 40000       # the owner's account: room for a 120,000-character game (about 30,000 tokens at the 4+ characters per token seen on 2026-12-17: 64,058 characters fitted in 16,000); the gateway clamps it to each model's own maximum (model_catalog.floored_output_tokens)
REJECTED_ROUNDS = 3               # answers the checker may refuse, in a row, before the build stops with GameCodeRejected: each one goes back to the model as a repair round
UNCHECKED_PAGE = ('<!doctype html><html><head><meta charset="utf-8"></head><body><canvas id="game"></canvas>'
                  '<p>this game was refused by the checker and is not played</p></body></html>\n')


def unchecked_page(code: str) -> str:
    """The page of a game the checker refused. It is never served and never played (FreeProbeExecutor refuses it first), and it holds nothing that runs: the code
    is only TEXT of a script of type text/plain. It carries the code so that the sandbox's own test of the files (test_game.py: the page carries the code it plays)
    passes and the verification chain goes on to the stage that says WHY the checker refused (the production chain stops at its threshold otherwise: review of
    #793, S-1). A code with a script-closing tag cannot be held inside a script element: that one gets the page without it."""
    if re.search(r'</\s*script|<!--', code, re.I):
        return UNCHECKED_PAGE
    return ('<!doctype html><html><head><meta charset="utf-8"></head><body><canvas id="game"></canvas>'
            '<p>this game was refused by the checker and is not played</p>\n<script type="text/plain" id="refused-game">\n' + code + '\n</script></body></html>\n')


def limits_for(owner: bool) -> tuple[int, int]:
    """(the most characters of game code, the output tokens of one answer). The owner's account only (pricing.owner_account) gets the larger pair;
    every other account keeps 60,000 and 16,000, exactly as before."""
    return (OWNER_MAX_CODE_CHARS, OWNER_OUTPUT_TOKENS) if owner else (MAX_CODE_CHARS, OUTPUT_TOKENS)


class FreeState(GameState):
    def __init__(self, *, build_id: str, photos: tuple = (), art_plan=None, owner: bool = False, rejected_rounds: int = 0, picture_build_id: str | None = None):
        super().__init__(build_id=build_id)
        self.picture_build_id = picture_build_id or build_id      # whose id the pictures are kept and counted under (build_checkpoint.picture_build)
        self.owner = bool(owner)
        self.phone = None          # False on a change or a continuation of a version built without phone play (edit.py, reassemble): the flag of today does not put it there
        self.buttons = None        # the same for OMNI_GAME_BUTTONS
        self.buttons_asked = None          # what the customer asked of the action buttons, as the model read it and code verified (buttons.read)
        self.motion_asks, self.stage_count = {}, None          # game_motion_plan: the motions each character is asked for, and the number of stages the request states
        self.stages_due = self.restored = False          # the backgrounds wait for the answer that says how many; the art was read back from a stored version
        self.rejected_rounds = int(rejected_rounds)   # 0: a second refusal raises at once (the old behaviour); n > 0: it becomes a repair round, at most n in a row
        self.rejections = 0                            # refused answers in a row
        self.rejection = None                          # the problems of the code the repository holds when the checker refused it, else None
        self.photos = tuple((p[0], p[1], p[2]) for p in photos)          # the customer's own pictures: (bytes, mime, what it shows); the game sees them as g.photo(i)
        self.art_plan = art_plan             # game_studio_art.ArtPlan or None: generated hero and stage backgrounds (owner only, flagged)
        self.art = None                      # game_studio_art.ArtResult, made once at the first generation and reused by every repair round
        self.dropped = []                    # roles the planner cut (game_studio_art.prioritise) from the model's latest answer: [{'role', 'kind', 'reason'}]
        self.fight_said = False              # a refused answer of the model said that this is a fighting game with a roster (_read_fight)
        self.fight_denied = False            # the last answer was refused and said that this is NOT a fighting game with a roster (_read_fight)
        self.video_off_by_version = False    # this account buys videos, and the version being continued was made without any: none is added (restore_state)
        self.characters = {}         # which sprites are people and their own moves (game_moves.parse_characters), from the model's accepted answers
        self.backgrounds_asked = []          # state.backgrounds as the last video step had it: what the game was to have moving (game_lines.videos)
        self.backgrounds = []                # what moves in each stage's background, from the model's latest accepted answer (OMNI_GAME_VIDEO=owner only): [str or None per stage]
        self.progress = self.time_left = None          # set from the gateway before the sprite step (_watched)
        self.sprites = []                    # the sprites the model's latest accepted answer names ([{'role', 'kind', 'look'}], game_studio_art.parse_sprites)
        self.size_notes: list = []           # what the last play measured of the hero's size on a phone held sideways (FreeProbeExecutor._size_warnings)
        self.picture_return = False          # True only while a finding of the picture reviewer is being repaired (picture_returns.py): the repair may not name a new picture
        self.edit = False                    # True on the road of a change after the build (edit.py): the probe then blocks a role drawn with no picture and no kind
        self.fight_choice = None             # a request for a fighting game: what the accepted answer of the model settled (game_roster.choice); None before it, and in every other build
        self.code = ''
        self.title = ''
        self.lang = 'he'
        self.notes = ''


def _parse(data, max_chars: int = MAX_CODE_CHARS, *, sprites_known: set | None = None, heroes=(), fight: dict | None = None) -> tuple[str, str, str, str]:
    """(title, lang, notes, code) from the model's answer, or InvalidFreeGame naming what is wrong. Nothing is repaired."""
    if not isinstance(data, dict):
        raise InvalidFreeGame(['the answer must be a JSON object {"title", "lang", "design_notes", "code"}'])
    problems, title, lang, code = [], data.get('title'), data.get('lang'), data.get('code')
    if not isinstance(title, str) or not 1 <= len(title.strip()) <= 60:
        problems.append('title must be text of 1 to 60 characters')
    if lang not in LANGS:
        problems.append(f'lang must be one of {list(LANGS)}')
    if not isinstance(code, str):
        problems.append('code must be the game as one string')
    if problems:
        raise InvalidFreeGame(problems)
    problems = check_code(code, max_chars)
    if sprites_known is not None:
        # only for a build with an art plan (the review of #842, S5): without one the answer is judged exactly as on main. `sprites_known` are the roles
        # this build already decided (S6): a repair answer may draw them without naming them again
        sprites, sprite_problems = GA.parse_sprites(data.get('sprites'), heroes, plan=True)          # a plan over the cap is cut by prioritise (_take_sprites), not sent back
        problems += sprite_problems
        undeclared = sorted(GA.sprite_roles_in(code) - {x['role'] for x in sprites} - set(sprites_known))
        if undeclared:
            problems.append(f'the code draws the sprite role(s) {undeclared[:10]} that the answer\'s "sprites" list does not name: name each role the code draws')
        if fight is not None:                    # a fighting game with a roster (_fight): the fighters, their names and the kit's choosing screen
            problems += R.problems(sprites, code, known=sprites_known, **fight)
    m = re.search(r"\blang\s*:\s*['\"](he|ar|en)['\"]", code)
    if m and m.group(1) != lang:
        problems.append(f"the lang of the answer ({lang!r}) is not the lang in Studio.game ({m.group(1)!r})")
    if problems:
        raise InvalidFreeGame(problems)
    return title.strip(), lang, str(data.get('design_notes') or '')[:1200], code


def shorten_note(code: str, max_chars: int) -> str:
    """What the model is told when its game is over the limit: the real size, the target, how much to remove, and what to cut first. '' when the code fits."""
    n = len(code)
    if n <= max_chars:
        return ''
    target = int(max_chars * 0.85)          # 85% of THIS account's ceiling: 51,000 for a customer, 102,000 for the owner (his big game keeps its features; the prompt's 45,000 is the design target of a first answer, not what a repair cuts to)
    return (f' SIZE: your game code is {n:,} characters and the checker refuses more than {max_chars:,}. Return it at about {target:,} characters or fewer, '
            f'which means removing at least {n - target:,} characters ({(n - target) * 100 // n}%). First cut what the player never sees: dead and unused code, repeated blocks '
            'folded into one shared helper, long comments, duplicated drawing code. Keep every feature, every stage and the look. It is ONE file: do not split it, shorten it.')


def _lenient(data, state: FreeState):
    """(title, lang, notes, code) of a refused answer that still holds code text, so the repository can carry it into a repair round; None when it has none."""
    if not isinstance(data, dict) or not isinstance(data.get('code'), str) or not data['code'].strip():
        return None
    title = data.get('title') if isinstance(data.get('title'), str) and 1 <= len(data['title'].strip()) <= 60 else (state.title or 'game')
    lang = data.get('lang') if data.get('lang') in LANGS else (state.lang or 'he')
    return title.strip(), lang, str(data.get('design_notes') or '')[:1200], data['code']


def _known(state: FreeState):
    """None without an art plan (the answer is parsed as on main); else the sprite roles this build already decided."""
    if state.art_plan is None:
        return None
    if state.art is None:
        return set()
    return set(state.art.decided) | ({'hero'} if state.art.hero else set())          # the cartoon of the customer's photo is drawn as the role 'hero' too (studio.js drawSprite)


def _fitted(data, state: FreeState):
    """The answer with its faults of form repaired (game_studio_art.fit_answer), before anything reads it."""
    if isinstance(data, dict):          # half a character in a title or a picture's words breaks the build after its pictures were paid for; in the code the checker names it
        data = {k: v if k == 'code' else _encodable(v) for k, v in data.items()}
    return GA.fit_answer(data, art=state.art_plan is not None, heroes=_known_heroes(state), known=_known(state) or set(), photo_hero=bool(state.art and state.art.hero))


def _known_heroes(state: FreeState) -> tuple:
    """The hero roles this build already decided (a pose of a later round belongs to one of them)."""
    return tuple(r['role'] for r in (state.art.report.get('roles', []) if state.art else []) if r.get('kind') == 'hero')


def _said_roster(data) -> bool | None:
    """What an answer of the model says of the roster: True, False, or None when it does not say."""
    said = data.get('fighting_game') if isinstance(data, dict) else None
    return said['roster'] if isinstance(said, dict) and isinstance(said.get('roster'), bool) else None


def _refused_fight(state: FreeState, data) -> None:
    """Remember what a refused answer said of the roster, for the answer that comes after it (_read_fight)."""
    state.fight_said = state.fight_said or _said_roster(data) is True
    state.fight_denied = _said_roster(data) is False


def _read_fight(state: FreeState, data) -> dict:
    """R.choice of this answer, with two rules for the answer after a refused one. When a refused answer said that this is a fighting game with a roster (state.fight_said), the corrected one cannot call
    it another game to get through. When no answer ever said so and two in a row say "no roster" (state.fight_denied), it is another game also when the quote does not show it: the words know only some
    kinds of games, and a paid build must not end on that. The customer reads that the game has no choosing screen (game_lines)."""
    text = _req(state, state.request)
    got = R.choice(text, data.get('fighting_game') if isinstance(data, dict) else None)
    if state.fight_said:
        return got if got['roster'] else R.choice(text)
    if got['roster'] and state.fight_denied and _said_roster(data) is False:
        return {'roster': False, 'fighters': None, 'basis': 'model-twice', 'quote': str(data['fighting_game'].get('quote') or '')[:200] or None}
    return got


def _fight(state: FreeState, data=None) -> dict | None:
    """None, or for a fighting game of a build that buys Google's videos (the owner's account): what R.problems needs to know. Every other build is exactly as before. `data`: the model's answer, whose
    "fighting_game" is read (R.choice) until one answer was accepted (state.fight_choice); from then on that one holds for every later round."""
    if getattr(state.art_plan, 'video', None) is None or not R.is_fight(state.request):
        return None
    decided = state.fight_choice or _read_fight(state, data)
    return {'hero_given': bool(state.art and state.art.hero), 'count': decided['fighters']} if decided['roster'] else None


def _system(state: FreeState) -> str:
    """The system prompt of every call that writes this game: with Google's pictures (a plan for them, or a change of a game that has them) the one that never teaches drawing in code; else SYSTEM, unchanged."""
    from .prompt import SYSTEM_PICTURES
    system = SYSTEM_PICTURES if state.art_plan is not None or getattr(state, 'has_pictures', False) or _drawn(state) else SYSTEM
    return system + BT.SYSTEM_BUTTONS if _buttons(state) else system


def _drawn(state: FreeState) -> bool:
    """True when this build holds a picture of Google (one that continues after the flag of the pictures went off has no plan, and has them)."""
    return state.art is not None and bool(state.art.hero or state.art.stages or state.art.sprites)


def _capped(state) -> bool:
    """The build's video route is the capped one (venice_video): the only one with the motion catalogue, the wider set and its refusals."""
    provider = getattr(getattr(state.art_plan, 'video', None), 'provider', None)
    return bool(getattr(provider, 'trial_motions', None))


def _take_buttons(state: FreeState, data) -> None:
    """OMNI_GAME_BUTTONS: the action buttons the model read in the request, from the first accepted answer whose list holds (buttons.read). Before _take_sprites: the clips are ordered by it."""
    if _buttons(state) and state.buttons_asked is None:
        state.buttons_asked = BT.read(data, state.request or '') or BT.read(data, _req(state, state.request or ''))


def _take_sprites(state: FreeState, data) -> None:
    """The sprites of an accepted answer (only with an art plan; without one `sprites` is ignored, as on main)."""
    if state.art_plan is None:
        state.sprites, state.dropped = [], []
        return
    if state.fight_choice is None and getattr(state.art_plan, 'video', None) is not None and R.is_fight(state.request):
        state.fight_choice = _read_fight(state, data)
    named = GA.parse_sprites(data.get('sprites'), _known_heroes(state), plan=True)[0]
    if getattr(state.art_plan, 'video', None) is not None:          # a build with Google video on (OMNI_GAME_VIDEO=owner, the owner's build)
        state.backgrounds = GM.parse_backgrounds(data.get('backgrounds')) or state.backgrounds
        state.characters = MV.merge(state.characters, MV.parse_characters([*(data['sprites'] if isinstance(data.get('sprites'), list) else []), data.get('photo_hero')], capped=_capped(state)))          # photo_hero: game_studio_art.fit_answer
        if _planning(state):
            texts = (state.request or '', _req(state, state.request or ''))
            state.motion_asks = MP.merge_asks(state.motion_asks, MP.read_asks(data, texts))
            state.stage_count = state.stage_count or MP.read_stages(data, texts, GA.STAGES)
    decided = set(state.art.decided) if state.art else set()
    fresh = [x for x in named if x['role'] not in decided]              # a role decided in an earlier round keeps its picture (or its fallback) and takes no new slot
    used = GA.counted(state.art, state.art_plan.provider, state.picture_build_id) if state.art else None       # the slots the earlier rounds hold: the cap is for the whole build, not for one answer
    cut_fresh, cut = GA.prioritise(fresh, stages=len(state.art.stages) if state.art and state.art.stages else GA.STAGES, hero_given=bool(state.art and state.art.hero), used=used)
    paid = GA.paid_sprites(state.art, state.art_plan.provider, state.picture_build_id) if cut and state.art else set()          # read only when the plan would leave something out
    if held := {x['role'] for x in fresh if x['role'] in paid}:          # a restart from the spec checkpoint: what was paid for keeps its slot and is read back
        cut_fresh, cut = GA.prioritise([x for x in fresh if x['role'] not in held], used=used, stages=len(state.art.stages) or GA.STAGES, hero_given=bool(state.art.hero))
    keep = {x['role'] for x in cut_fresh} | decided | held
    state.sprites = [x for x in named if x['role'] in keep]
    state.dropped = state.dropped + [d for d in cut if d['role'] not in {x['role'] for x in state.dropped}]       # a cut role stays cut in every later round


def _encodable(value):
    """The same JSON value with '?' for half a character (a lone surrogate): what the model reads back and what a refused game is stored as must be text that can be sent."""
    return json.loads(json.dumps(value, ensure_ascii=False).encode('utf-8', 'replace').decode('utf-8'))


def _phone_play(state) -> bool:
    """OMNI_GAME_PHONE_PLAY for this build's account (flag.py). An unknown value raises; free_game_engine and the change engine read it first, before anything is paid for."""
    from .flag import phone_play_enabled
    return phone_play_enabled(bool(getattr(state, 'owner', False))) and getattr(state, 'phone', None) is not False


def _buttons(state) -> bool:
    """OMNI_GAME_BUTTONS for this build's account (flag.py). An unknown value raises, as _phone_play."""
    from .flag import buttons_enabled
    return buttons_enabled(bool(getattr(state, 'owner', False))) and getattr(state, 'buttons', None) is not False


def _model(gateway, state: FreeState, user: dict) -> tuple[str, str, str, str]:
    """One call; code the checker refuses gets ONE corrective call naming every problem and, for a size, the numbers. A second refusal raises
    (rejected_rounds = 0) or goes on as a repair round: the repository carries the refused code, the build's verification fails with the checker's words
    and the engine's repair round calls this again; GameCodeRejected after REJECTED_ROUNDS refused answers in a row."""
    limit, tokens = limits_for(state.owner)
    if _phone_play(state):
        user = dict(user, phone_play=PHONE_PLAY)
    state.model_calls += 1
    data = _fitted(gateway.complete_json(system=_system(state), user=json.dumps(user, ensure_ascii=False), max_tokens=tokens), state)
    try:
        got = _parse(data, limit, sprites_known=_known(state), heroes=_known_heroes(state), fight=_fight(state, data))
        state.rejections, state.rejection = 0, None
        _take_buttons(state, data)
        _take_sprites(state, data)
        return got
    except InvalidFreeGame as first:
        state.model_calls += 1
        _refused_fight(state, data)
        note = shorten_note(data.get('code'), limit) if isinstance(data, dict) and isinstance(data.get('code'), str) else ''
        fix = dict(user, refused_answer=data if isinstance(data, dict) else str(data)[:4000], problems=first.problems[:40],
                   instruction='Return the corrected JSON with exactly the required shape; fix every listed problem.' + note)
        fix = _encodable(fix)
        data = _fitted(gateway.complete_json(system=_system(state), user=json.dumps(fix, ensure_ascii=False), max_tokens=tokens), state)
        try:
            got = _parse(data, limit, sprites_known=_known(state), heroes=_known_heroes(state), fight=_fight(state, data))
            state.rejections, state.rejection = 0, None
            _take_buttons(state, data)
            _take_sprites(state, data)
            return got
        except InvalidFreeGame as second:
            _refused_fight(state, data)
            message = f'the model returned game code the checker refused twice: {second} (first: {first})'
            data = _encodable(data)
            lenient = _lenient(data, state)
            if state.rejected_rounds <= 0:
                raise ValueError(message) from second
            state.rejections += 1
            if state.rejections > state.rejected_rounds or lenient is None:
                raise GameCodeRejected(f'{message}; {state.rejections} refused answer(s) in a row') from second
            state.rejection = list(second.problems)
            return lenient


_TEST = '''import re
import unittest


class TheGameFiles(unittest.TestCase):
    def setUp(self):
        with open('game.js', encoding='utf-8') as f:
            self.code = f.read()
        with open('index.html', encoding='utf-8') as f:
            self.page = f.read()

    def test_the_game_calls_the_kit_once(self):
        self.assertEqual(len(re.findall(r'Studio\\s*\\.\\s*game\\s*\\(', self.code)), 1)

    def test_the_page_carries_the_code_it_plays(self):
        self.assertIn(self.code.strip(), self.page)

    def test_the_page_has_its_canvas(self):
        self.assertIn('<canvas id="game"', self.page)


if __name__ == '__main__':
    unittest.main()
'''


# The line the model is told to stand on a touch screen (the model writes its own i and yourLine). The floor decides: never above the far edge of the band, never below the near edge; between them the
# line of the on-screen buttons (g.H - g.safe.bottom) when it is above the near edge. tests/test_game_free_rotate_zoom_browser.py runs THIS text in a browser.
GROUND_FORMULA = 'Math.max(g.groundY(i, 0, yourLine), Math.min(g.groundY(i, 1, yourLine), g.H - g.safe.bottom))'


def art_paths(repository: dict) -> dict:
    """The generated art a repository carries: {'hero': path or None, 'stages': [paths in order], 'sprites': {role: path}, 'kinds': {role: kind} read from .omni/art.json, 'sheets': {role: {action: [four paths]}}, 'walk': [the declared band of each stage, see stage_walk]}. Raises ValueError when that file exists and cannot be read (callers fail the step with it)."""
    hero = [p for p in repository if re.match(r'^assets/148ai-hero-1\.(png|jpg|webp)$', p)]
    stages = [p for p in repository if re.match(r'^assets/148ai-stage-[0-9]+\.(png|jpg|webp)$', p)]
    sprites = {m[1]: p for p in sorted(repository) if (m := re.fullmatch(r'assets/148ai-sprite-([a-z][a-z0-9]*(?:-[a-z0-9]+)*)\.png', p))}
    try:
        doc = json.loads(repository['.omni/art.json']) if '.omni/art.json' in repository else {}
        rows = doc['roles'] if '.omni/art.json' in repository else []
        if not isinstance(rows, list):
            raise TypeError('roles is not a list')
    except (ValueError, KeyError, TypeError) as exc:
        # no silent default (CLAUDE.md section 3): empty kinds would turn every critical role into a warning. The page is not rebuilt; the probe step fails and says why.
        raise ValueError(f'.omni/art.json is not readable ({type(exc).__name__}: {str(exc)[:120]}): the kind of every role is unknown') from exc
    kinds = {r['role']: r['kind'] for r in rows if isinstance(r, dict) and r.get('role') and r.get('kind')}
    sheets = {}
    for p in sorted(repository):
        m = re.fullmatch(r'assets/148ai-sheet-([a-z][a-z0-9]*(?:-[a-z0-9]+)*)-(walk|action)-([0-3])\.png', p)
        if m:
            sheets.setdefault(m[1], {}).setdefault(m[2], []).append(p)
    ordered = sorted(stages, key=lambda p: int(re.search(r'-([0-9]+)\.', p).group(1)))
    found = {'hero': hero[0] if hero else None, 'stages': ordered, 'sprites': sprites, 'kinds': kinds, 'sheets': sheets}
    if isinstance(doc, dict) and (doc.get('motions') or doc.get('live') or doc.get('video')):          # only a build that asked for video (OMNI_GAME_VIDEO=owner) carries these keys
        found.update(GM.paths_from_file(doc, repository))
    if isinstance(doc, dict) and doc.get('ui'):          # the frames of the score and of a health bar (game_parts)
        ui = doc['ui'].get('parts') if isinstance(doc['ui'], dict) else None
        if not (isinstance(ui, dict) and ui and all(isinstance(d, dict) and d.get('path') in repository for d in ui.values())):
            raise ValueError('.omni/art.json names frames of the score and of the health bars whose files are not there')
        found['ui'] = ui
    if isinstance(doc, dict) and doc.get('layers'):          # only a build that asked for depth layers (OMNI_GAME_DEPTH=owner) carries the key
        found['layers'] = GL.page_layers(doc['layers'], repository)
    found['walk'] = stage_walk(ordered, doc.get('stages') if isinstance(doc, dict) else None)
    if (packs := PK.page_list(repository)) is not None:          # a continued game (packs.py)
        found['packs'] = packs
    return found


def stage_walk(stage_paths: list, entries) -> list:
    """The band of each stage picture, as .omni/art.json declares it (stages: [{path, walk_top, walk_bottom, ...}]): one entry per path in order, None where the file declares nothing for that path; [] when it declares nothing
    for any (a game without generated stages, or an older art file). The page carries it as window.__art.walk and the kit's g.groundY reads it. The band is declared by the request to Google, not measured (GA.WALK_BASIS)."""
    if entries is not None and not isinstance(entries, list):
        raise ValueError(f'.omni/art.json stages is a list of {{path, walk_top, walk_bottom, ...}}, not {type(entries).__name__}')
    declared = {e['path']: e for e in (entries or []) if isinstance(e, dict) and isinstance(e.get('path'), str)}
    walk = [({'walk_top': declared[p]['walk_top'], 'walk_bottom': declared[p]['walk_bottom']} if p in declared and 'walk_top' in declared[p] and 'walk_bottom' in declared[p] else None) for p in stage_paths]
    return walk if any(walk) else []


def _req(state: 'FreeState', text: str) -> str:
    """The request as the model sees it. The upload binding lines are replaced by a plain note ONLY when this build is wired for customer pictures (an art plan): without
    one the text is exactly what the customer approved, byte for byte, as before generated art existed."""
    return GA.strip_bindings(text) if state.art_plan is not None else text


def _repo_chars(state: 'FreeState') -> int:
    """The one ceiling of the game's files (OMNI_GAME_REPO_CHARS), the same number the engine holds every patch to."""
    from .flag import repo_chars
    return repo_chars(state.owner)


def _picture_room(state: 'FreeState') -> int:
    """What of the ceiling may hold art: less the page, the server, the tests and the report (game_motion.RESERVE_CHARS) and the customer's own pictures."""
    return _repo_chars(state) - GM.RESERVE_CHARS - _photo_chars(state)


def _ensure_art(state: 'FreeState'):
    """Make the art once (a repair round must not spend again). Any failure is recorded and said; the game then has no generated art."""
    if state.art is not None or state.art_plan is None:
        return
    try:
        later = _planning(state)          # the backgrounds are asked after the answer that says how many stages the game has (_ensure_stages)
        state.art = GA.run_plan(state.art_plan, build_id=state.picture_build_id, description=GA.art_description(_req(state, state.request)), char_room=_picture_room(state),
                                **({'stages': 0} if later else {}))
        state.stages_due = later
        if state.art.hero and _kept_photos(state):
            state.art.report.setdefault('photo', {})['other_pictures'] = len(_kept_photos(state))      # the customer gave more than the one that became the hero: the others are carried
        GP.attach(state.art)
    except Exception as exc:                  # noqa: BLE001 -- loud and recorded: the game is built without generated art and says so
        from ..verification_verdict import reraise_control
        reraise_control(exc)                  # the owner's stop and the build's time limit end the build as what they are
        logging.getLogger(__name__).warning('GAME_FREE_ART_FAILED build=%s: %s: %s', state.build_id, type(exc).__name__, str(exc)[:300])
        state.art = GA.ArtResult(report={'failed': [{'role': 'all', 'asked': True, 'outside': outside(exc), 'reason': f'{type(exc).__name__}: {str(exc)[:200]}'}], 'images': []})


def _planning(state: 'FreeState') -> bool:
    """Is this a build whose clips follow a motion plan (game_motion_plan)? One that buys its videos from the capped provider (the route the money is paid on; Google's video keeps the words and
    the clips of tests/test_game_motion_route.py) and is neither a fighting game nor a ball game; a version made before the plan keeps its road."""
    provider = getattr(getattr(state.art_plan, 'video', None), 'provider', None)
    if not getattr(provider, 'trial_motions', None) or R.is_fight(state.request) or GM.genre_of(state.request or '', fight=False) == 'sport':
        return False
    return not getattr(state, 'restored', False) or 'motion_plan' in ((state.art.report if state.art else None) or {})


def _ensure_stages(state: 'FreeState') -> None:
    """The backgrounds of a planned game, once: as many as the request states, else as before."""
    if not getattr(state, 'stages_due', False) or state.art is None:
        return
    state.stages_due = False
    try:
        state.art.char_room = _picture_room(state)
        GA.add_stages(state.art_plan, state.art, build_id=state.picture_build_id, stages=state.stage_count or GA.STAGES)
    except Exception as exc:                  # noqa: BLE001 -- loud and recorded, as _ensure_art
        from ..verification_verdict import reraise_control
        reraise_control(exc)
        row = {'role': 'stages', 'asked': True, 'outside': outside(exc), 'reason': f'{type(exc).__name__}: {str(exc)[:200]}'}
        logging.getLogger(__name__).warning('GAME_FREE_STAGES_FAILED build=%s: %s', state.build_id, row['reason'])
        state.art.report.setdefault('failed', []).append(row)


def _motion_plan(state: 'FreeState', characters: dict, kinds: dict, before: dict | None) -> dict:
    needed = BT.needed(getattr(state, 'buttons_asked', None), GM.genre_of(state.request or '', fight=False)) if _buttons(state) else ()
    return MP.plan(characters, kinds, state.code, needed, getattr(state, 'motion_asks', {}), before)


def _say_plan(state: 'FreeState', got, note) -> None:
    """Before any clip is bought: what each character is to get, and about what it costs, in the live log. The owner can stop the build there."""
    if not callable(note) or not _planning(state):
        return
    state.code = got[3]
    hero = {'hero'} if state.art is not None and state.art.hero else set()
    characters = {**state.characters, **{r: {'moves': [], **(state.characters.get(r) or {}), 'human': True} for r in hero}}
    planned = _motion_plan(state, characters, {**{x['role']: x['kind'] for x in state.sprites}, **{r: 'hero' for r in hero}}, None)
    if planned:
        lang = got[1] if got[1] in MP.SAY else 'en'
        for line in MP.plan_lines(planned, lang, clip_usd=GM.clip_price(state.art_plan.video), stages=state.stage_count or GA.STAGES):
            note('info', line)


def _report_motions(state: 'FreeState', note) -> None:
    """Per planned character: asked, bought, arrived, failed. On the report, and in the live log once per change."""
    planned = (getattr(state.art, 'report', None) or {}).get('motion_plan')
    if not planned:
        return
    paid = lambda role, motion: R.is_paid(state.art_plan.video, GM._role_name(role, motion))          # noqa: E731
    rows = state.art.report['motion_report'] = MP.outcome(planned, state.art.report, state.art.motions, paid)
    lines = MP.outcome_lines(rows, state.lang if state.lang in MP.SAY else 'en')
    if callable(note) and lines != getattr(state, 'motions_said', None):
        state.motions_said = lines
        for line in lines:
            note('info', line)


def _name_the_game(state: 'FreeState') -> None:
    """The game's English line, which starts every request for a picture or a clip. It is not stored, so a game read back from its files makes it again."""
    if not state.art.english:
        state.art.english = GA.game_english(GA.art_description(_req(state, state.request)), translate=state.art_plan.translate)
        if state.art_plan.line is not None:
            state.art.english = state.art_plan.line(state.art.english)


def _watched(state: 'FreeState', gateway) -> None:
    """The build's progress call and the time it has for optional work (build_control.install), for the sprite step."""
    state.progress, state.time_left = _progress_of(gateway), getattr(gateway, 'optional_time_left', None)


def _ensure_sprites(state: 'FreeState'):
    """Google draws every sprite the model's answer names that this build has not decided yet (game_studio_art.draw_sprites: transparent, one style, at most
    MAX_IMAGES pictures in the game, idempotency key = build + role). Without an art plan nothing is asked; a role that fell back is drawn by the game's own code."""
    if state.art_plan is None or not state.sprites:
        return
    if state.art is None:
        _ensure_art(state)
    try:
        if any(x['role'] not in state.art.decided for x in state.sprites):
            _name_the_game(state)
        state.art.char_room = _picture_room(state)          # a repair round counts what the game holds by now, clips included
        sprites = state.sprites
        if _fight(state) is not None:
            state.art.roster = True
            sprites = [dict(x, look=R.picture_look(x['look'])) if R.is_fighter(x['role']) else x for x in sprites]
        GA.run_sprites(state.art_plan, state.art, build_id=state.picture_build_id, sprites=sprites, progress=state.progress, time_left=state.time_left)
        if state.fight_choice is not None:
            state.art.report['roster_choice'] = {k: v for k, v in state.fight_choice.items() if k != 'quote'}      # this report is served with the game: the customer's words stay in the build's evidence (check)
        waiting = [x for x in sprites if state.art.roster and R.is_fighter(x['role']) and x['role'] not in state.art.decided]
        if waiting:                              # the time of the pictures ended before these fighters had theirs: once more, for them alone (one that landed meanwhile is read from the journal, not bought)
            GA.run_sprites(state.art_plan, state.art, build_id=state.picture_build_id, sprites=waiting, progress=state.progress, time_left=state.time_left)
    except Exception as exc:                  # noqa: BLE001 -- loud and recorded: every role not drawn is a fallback with this reason
        from ..verification_verdict import reraise_control
        reraise_control(exc)
        logging.getLogger(__name__).warning('GAME_FREE_SPRITES_FAILED build=%s: %s: %s', state.build_id, type(exc).__name__, str(exc)[:300])
        for x in state.sprites:
            if x['role'] not in state.art.decided:
                state.art.decided.add(x['role'])
                GA._role(state.art, x['role'], x['kind'], reason=f'{type(exc).__name__}: {str(exc)[:200]}')
                state.art.report.setdefault('failed', []).append({'role': x['role'], 'kind': x['kind'], 'asked': True, 'outside': outside(exc), 'reason': f'{type(exc).__name__}: {str(exc)[:200]}'})


def _photo_chars(state: 'FreeState') -> int:
    """The characters the customer's pictures take in the repository (as _files carries them: re-encoded to at most 1024 px, in base64), counted before the first clip is bought."""
    total = 0
    for data, mime, _what in _kept_photos(state):
        data, _mime = GA.strip_photo(data, mime)
        total += -(-len(data) * 4 // 3) + 120
    return total


def _progress_of(gateway):
    """The build's progress call (BuildControl.progress, set on the gateway by build_control.install), or a no-op: the art and video steps are long, and the progress window of the owner's build is 900 s."""
    call = getattr(gateway, 'on_progress', None)
    return call if callable(call) else (lambda: None)


def _video_limits(gateway) -> dict:
    """What holds the video step inside the build: its stop check and the time it may take (set on the gateway by build_control.install)."""
    limits = {'time_left': getattr(gateway, 'optional_time_left', None), 'stop': getattr(gateway, 'stop_check', None)}
    note = getattr(gateway, 'on_note', None)          # the live log, when the build has one
    return {**limits, 'note': note} if callable(note) else limits


def _say_videos(state: 'FreeState', note) -> None:
    """The video step's outcome in the live log, once per change."""
    outcome = video_outcome(state.art, getattr(state, 'backgrounds_asked', ()))
    if not outcome or not callable(note):
        return
    lang = state.lang if state.lang in VIDEO_LIVE else 'en'
    line = video_live_line(outcome, lang)
    if (state.art.report.get('video') or {}).get('character_key_missing'):
        line = f'{no_key_line(state.art, lang)} {line}'
    if line != getattr(state, 'video_said', None):
        state.video_said = line
        note('info', line)


def _ensure_videos(state: 'FreeState', progress=None, time_left=None, stop=None, collect_only=None, note=None):
    """OMNI_GAME_VIDEO=owner: Google's videos of the characters and the stage backgrounds, once per motion and per stage of the build (art.video_done). Without an art plan, or with the flag off,
    nothing is asked. A motion or a loop that fails is reported and the character keeps its picture; nothing is drawn or animated in code in its place."""
    if collect_only is None:
        _check_facing(state)          # with videos or without: a clip continues its picture, so this is before the first one
    if state.art_plan is None or state.art is None or getattr(state.art_plan, 'video', None) is None:
        return
    looks = {x['role']: x.get('look') for x in (state.sprites or [])}
    plan = state.art_plan
    state.backgrounds_asked = list(state.backgrounds)
    declared = {**(getattr(state, 'characters', None) or {}), **({'hero': {'moves': [], **((getattr(state, 'characters', None) or {}).get('hero') or {}), 'human': True}} if getattr(state.art, 'hero', None) else {})}          # g.hero() is drawn from a photo of a person
    from_photo = GA.drawn_from_photo(state.art)
    if declared:          # kept on the report: it travels with the game, so a build that continues knows who is a person
        state.art.report['characters'] = {**(state.art.report.get('characters') or {}), **declared}
    GA.reread_characters(state.art, getattr(plan, 'characters', None))
    if _planning(state):
        kinds = {**{x['role']: x['kind'] for x in (state.sprites or [])}, **{r['role']: r.get('kind') for r in state.art.report.get('roles', [])}, **({'hero': 'hero'} if getattr(state.art, 'hero', None) else {})}
        state.art.report['motion_plan'] = _motion_plan(state, state.art.report.get('characters') or {}, kinds, state.art.report.get('motion_plan'))
    if _buttons(state):          # OMNI_GAME_BUTTONS: the clips the customer's buttons need are bought first (game_motion._trial_order), under the same cap
        state.art.report['button_motions'] = BT.needed(getattr(state, 'buttons_asked', None), GM.genre_of(state.request or '', fight=_fight(state) is not None))
    try:
        GM.draw_videos(plan.video, state.art, looks=looks, genre=GM.genre_of(state.request or '', fight=_fight(state) is not None), motion_set=CAT.set_of(state.request or ''), backgrounds=list(getattr(state, 'backgrounds', None) or []),
                       shows_person=lambda role, kind: role in from_photo or (bool(plan.photo) and kind == 'hero' and not (state.art.roster and role != 'hero')), consent=getattr(plan, 'video_consent', None), held_chars=_photo_chars(state), progress=progress, time_left=time_left, stop=stop,
                       before_asking=lambda: _name_the_game(state),
                       collect_only=collect_only,
                       clips=clips_enabled(state.owner),
                       chars_limit=_repo_chars(state))
    except Exception as exc:                  # noqa: BLE001 -- clips already paid for and cut are on state.art; a failure of the step never takes the build with it, and is on the report
        from ..verification_verdict import reraise_control
        reraise_control(exc)                  # the owner's stop and the build's time limit are the build's, not the step's
        import logging
        logging.getLogger('omni.game_motion').exception('game video step failed: what came back is kept')
        state.art.report.setdefault('video', {})['error'] = f'{type(exc).__name__}: {str(exc)[:300]}'
    _say_videos(state, note)
    _report_motions(state, note)


def _ensure_layers(state: 'FreeState', gateway) -> None:
    """OMNI_GAME_DEPTH=owner: the two depth layers of every stage (game_layers), once, after the pictures and the motion clips and only in what they left. Never stops a build."""
    if state.art_plan is None or state.art is None or not depth_enabled(state.owner):
        return
    try:
        limits = _video_limits(gateway)
        GL.draw_layers(state.art_plan.provider, state.art, build_id=state.picture_build_id, chars_limit=_repo_chars(state), held_chars=_photo_chars(state), progress=_progress_of(gateway),
                       time_left=limits['time_left'], stop=limits['stop'], studio=getattr(state.art_plan, 'video', None))
    except Exception as exc:                  # noqa: BLE001 -- loud and recorded: the stages stay as they are
        from ..verification_verdict import reraise_control
        reraise_control(exc)                  # the owner's stop and the time limit end the build
        logging.getLogger(__name__).exception('GAME_LAYERS_FAILED build=%s', state.build_id)
        state.art.report.setdefault('layers', [])
        state.art.report.setdefault('layers_failed', []).append({'stage': None, 'layer': None, 'reason': f'{type(exc).__name__}: {str(exc)[:240]}', 'asked': None})


def _check_facing(state: 'FreeState') -> None:
    """Before any clip is bought: a character picture that faces left is mirrored (facing.py). The gate is the picture reviewer's; a build without it says in its report it was not checked."""
    if state.art_plan is None or state.art is None:
        return
    from . import facing
    from .flag import playtest_review_enabled
    executor = getattr(state, 'reviewing', None)
    gateway = getattr(executor, 'review_gateway', None)
    if gateway is None or not playtest_review_enabled(state.owner):
        return facing.check(state.art, why_not='the picture reviewer is not on for this build')
    facing.check(state.art, lambda cells: facing.FacingReviewer(gateway, cells=cells, journal=executor.review_journal or _review_journal(),
                                                               build_id=state.build_id, time_left=getattr(gateway, 'time_left', None)))


def _check_flags(state: 'FreeState') -> None:
    """With generated art on, read the flags the art code reads, HERE, outside the broad `except` of _ensure_sprites: a value it does not know (OMNI_GAME_SHEETS=yes) stops the
    build with the ValueError instead of being logged as a failed sprite step and ignored (review of #888, B2)."""
    if state.art_plan is not None:
        GA.sheets_mode()
        clips_enabled(state.owner)
        depth_enabled(state.owner)


def _stop_on_art_failure(state: 'FreeState') -> None:
    """With generated art on, a picture Google could not draw (after one retry) stops the build with GameArtFailed: nothing is drawn in code in its place. A pose is the one
    exception: with no picture it shows the standing hero (g.poseRole), which is a picture, not a drawing in code. Not a failure: a role cut by the planner, a role over the cap,
    a role still in flight or late (a later round reuses its picture)."""
    if state.art_plan is None or state.art is None:
        return
    bad = [f for f in (state.art.report or {}).get('failed', []) if f.get('asked') and f.get('kind') != 'pose']
    if bad:
        raise GameArtFailed([str(f.get('role')) for f in bad], [str(f.get('reason'))[:200] for f in bad])


def photo_paths(repository: dict) -> tuple[str, ...]:
    """The customer's pictures a repository carries, in order: assets/148ai-photo-<n>.<ext>."""
    found = [p for p in repository if re.match(r'^assets/148ai-photo-[0-9]+\.(png|jpg|webp)$', p)]
    return tuple(sorted(found, key=lambda p: int(re.search(r'-([0-9]+)\.', p).group(1))))


def _kept_photos(state: FreeState) -> tuple:
    """The customer's pictures the game carries: all of them, unless one became the cartoon hero (that one is replaced by the cartoon and is not carried; the others still are)."""
    if not (state.art and state.art.hero):
        return tuple(state.photos)
    plan = state.art_plan.photo[0] if state.art_plan is not None and state.art_plan.photo else None
    return tuple(p for p in state.photos if p[0] != plan)


def _files(state: FreeState) -> dict[str, str]:
    from ..repository_assets import asset_path, envelope
    carried, art_files = {}, {}
    for i, (data, mime, _what) in enumerate(_kept_photos(state), 1):
        data, mime = GA.strip_photo(data, mime)             # whatever picture reaches the repository (and the public game) is re-encoded: no EXIF, no GPS, at most 1024 px
        carried[asset_path('photo', i, mime)] = envelope(data, mime)
    if state.art:
        art_files = {path: envelope(data, mime) for path, (data, mime) in state.art.files.items()}
    server = SERVER_APP
    manifest = {'schema_version': 2, 'runtime': 'python:3.11-slim', 'start': ['python', 'app.py'], 'port': 8000, 'health_path': '/', 'build': [],
                'verify': [{'name': 'the game files agree', 'argv': ['python', '-m', 'unittest', 'test_game'], 'acceptance_ids': ['A1', 'A2']}]}
    art = {'hero': state.art.hero, 'stages': list(state.art.stages), 'sprites': dict(state.art.sprites), 'sheets': {r: dict(a) for r, a in state.art.sheets.items()}, 'kinds': {r['role']: r['kind'] for r in art_rows(state) if r.get('kind')}} if state.art else None
    if art:
        art['walk'] = stage_walk(list(state.art.stages), art_file(state)['stages'])
        if 'video' in state.art.report:                       # the build asked for Google video (even when nothing came back: the page then knows the states are legal)
            art.update(GM.paths_of(state.art))
        if state.art.ui:
            art['ui'] = dict(state.art.ui)
        if state.art.report.get('layers'):
            art['layers'] = GL.page_layers(state.art.report['layers'], state.art.files)
    return {**carried, **art_files, PAGE_FILE: (unchecked_page(state.code) if state.rejection else build_page(state.code, title=state.title, lang=state.lang, photos=tuple(carried), art=art, max_chars=limits_for(state.owner)[0], phone=_phone_play(state), buttons=_buttons(state))), CODE_FILE: state.code, 'app.py': server, 'test_game.py': _TEST,
            '.omni/project.json': json.dumps(manifest, indent=1) + '\n',
            NOTES_FILE: json.dumps({'builder': BUILDER_FREE_GAME_V1, 'title': state.title, 'lang': state.lang, 'design_notes': state.notes,
                                    **({'backgrounds': state.backgrounds} if state.backgrounds else {}), **({'action_buttons': state.buttons_asked} if getattr(state, 'buttons_asked', None) else {}),          # what moves in each stage: a build that continues asks for the loops still missing
                                    **({} if state.rejection else {KIT_RECORD: kit_record(roster=bool(art and art.get('roster')))}),
                                    **({'generated_art': GA.public_report(state.art.report)} if state.art else {})}, ensure_ascii=False, indent=1) + '\n',
            **({ART_FILE: json.dumps(art_file(state), ensure_ascii=False, indent=1) + '\n'} if state.art else {})}


def art_rows(state: FreeState) -> list[dict]:
    """Every role of the game's art, one row each: the report's roles, and any role the CURRENT code draws that nobody decided (a fallback). The one
    source of .omni/art.json and of the build evidence's art_roles / art_fallbacks, so the two always list the same roles."""
    rows = [dict(r) for r in (state.art.report.get('roles', []) if state.art else [])]
    for r in rows:      # a pose that failed or was refused does not stop the build (g.poseRole shows the standing hero): it is a role DROPPED, with its reason, never a code drawing
        if r.get('kind') == 'pose' and r.get('source') == 'fallback':
            r['source'], r['reason'] = 'dropped', 'role dropped: ' + str(r.get('reason') or 'no reason recorded')
    named = {r['role'] for r in rows}
    cut = {d['role']: d for d in state.dropped}
    in_code = GA.sprite_roles_in(state.code)
    for role in sorted(in_code - named):
        why = ('dropped by the planner but the code still draws it: ' + cut[role]['reason']) if role in cut else 'not asked: no answer of this build named it in "sprites"'
        rows.append({'role': role, 'kind': cut[role]['kind'] if role in cut else None, 'source': 'fallback', 'reason': why, 'quoted_usd': None, 'path': None})
    for role, d in sorted(cut.items()):
        if role not in in_code and role not in named:
            rows.append({'role': role, 'kind': d['kind'], 'source': 'dropped', 'reason': d['reason'], 'quoted_usd': None, 'path': None})
    return rows


def art_file(state: FreeState) -> dict:
    """.omni/art.json of a free game with generated art: per role, its source (google, or fallback = drawn by the game's code), the reason of a fallback and
    the quote it was asked at; the cap and the quoted total. Public (served with the game): no account id, no photo digest. The roles the CURRENT code names
    and nobody decided (no art plan for them) are listed as fallbacks too, so the file names every sprite the game draws."""
    rep = GA.public_report(state.art.report)
    rows = art_rows(state)
    out = {'schema': '148ai.free-game-art/1', 'roles': rows, 'cap': rep.get('cap'), 'quoted_usd': (rep.get('cost') or {}).get('quoted_usd'),
            'provider': rep.get('provider'), 'fallbacks': [r['role'] for r in rows if r['source'] == 'fallback'], 'dropped': [r['role'] for r in rows if r['source'] == 'dropped'],
            'stages': [{'path': p, 'walk_top': GA.WALK_TOP, 'walk_bottom': GA.WALK_BOTTOM, 'walk_basis': GA.WALK_BASIS, 'stage_ratio': GA.STAGE_RATIO} for p in state.art.stages]}
    if 'sheets' in state.art.report or 'sheets_failed' in state.art.report:       # only a build that ASKED for sheets (OMNI_GAME_SHEETS=on) says so: with the flag off the file is the one main writes, letter for letter
        out['sheets'] = [{k: v for k, v in s.items() if k != 'sha256'} for s in (rep.get('sheets') or [])]
        out['sheets_failed'] = list(rep.get('sheets_failed') or [])
        out['sheet_numbers'] = {'foot_tolerance': GA.SHEET_FOOT_TOLERANCE, 'min_difference': GA.SHEET_MIN_DIFFERENCE, 'min_figure': GA.SHEET_MIN_FIGURE, 'edge': GA.SHEET_EDGE, 'grid': list(GA.SHEET_GRID), 'ratio': GA.SHEET_RATIO, 'basis': GA.SHEET_BASIS}
    if 'video' in state.art.report:                                                 # only a build that asked for video says so: with the flag off the file is main's, letter for letter
        out.update(GM.file_entries(state.art))
    if state.art.ui:
        out['ui'] = {'set': 'shared', 'parts': dict(state.art.ui)}
    if rep.get('character_library'):                                                # only a build with the character library says which were reused and which drawn
        out['character_library'] = rep['character_library']
    out.update(GL.file_entries(rep))          # only a build that asked for depth layers says so
    return out




def restore_state(state: FreeState, repository: dict) -> None:
    """What a repair round needs, from the files _files wrote: the game, and its generated art with every picture, every role already decided and what
    was quoted, so that nothing drawn is asked for again and the caps go on from where they were. Raises when a file cannot be read; `state` is then unchanged.
    A version made without generated art stays without it (its art plan is dropped), and one made without Google's video stays without video: continuing a
    build adds neither to it."""
    from dataclasses import replace
    from decimal import Decimal
    from ..repository_assets import EXT_MIME, decode
    code, notes = repository[CODE_FILE], json.loads(repository[NOTES_FILE])
    if not isinstance(code, str) or not code.strip():
        raise ValueError(f'{CODE_FILE} holds no code')
    refused = repository.get(PAGE_FILE) == unchecked_page(code)
    report, art, dropped, choice = notes.get('generated_art'), None, [], None
    if report is not None:
        at = art_paths(repository)
        paths = [*([at['hero']] if at['hero'] else []), *at['stages'], *at['sprites'].values(), *(p for by in at['sheets'].values() for ps in by.values() for p in ps), *(d['path'] for d in at.get('ui', {}).values()), *GM.asset_paths(at)]
        paths += GL.asset_paths(at)
        rows = [r for r in report.get('roles', []) if r.get('kind') != 'background' and not (at['hero'] and r.get('path') == at['hero'])]
        pending = lambda r: str(r.get('reason') or '').startswith(GA.ART_NOT_DONE)
        art = GA.ArtResult(files={p: (decode(p, repository[p]), EXT_MIME['.' + p.rsplit('.', 1)[1]]) for p in paths}, hero=at['hero'], stages=list(at['stages']), report=report,
                           sprites=dict(at['sprites']), sheets={r: {a: by[a] for a in GA.SHEET_ACTIONS if a in by} for r, by in at['sheets'].items()}, look=(report.get('look') or {}).get('look'),
                           extra=sum(1 for i in report.get('images', []) if i.get('source') == 'approved-preview'))
        art.decided = {r['role'] for r in rows if not pending(r)} | {f"sheet-{s['role']}-{s['action']}" for s in [*report.get('sheets', []), *report.get('sheets_failed', [])] if not pending(s)}
        art.ui = dict(at.get('ui', {}))
        art.spend['quoted'] = Decimal(str((report.get('cost') or {}).get('quoted_usd') or '0'))
        # the count of a provider that keeps no journal (with one, the journal is counted: game_studio_art._used)
        art.local = {('sprite-' if 'kind' in i else '') + i['role'] for i in report.get('images', []) if i.get('source') != 'approved-preview'}      # only a sprite's row names its kind
        art.local |= {f"sheet-{s['role']}-{s['action']}" for s in report.get('sheets', [])}
        GM.restore(art, at)
        # a fighting game: what the first build settled holds, and the model is not asked again. A game made before there was a roster (video, and no choice in its report) stays without one;
        # when no answer was accepted yet (a refused code and nobody drawn) the question is still open.
        choice = report.get('roster_choice') or ({'roster': False, 'fighters': None, 'basis': 'continued'} if 'video' in report and (rows or not refused) else None)
        art.roster = bool(choice and choice['roster'])
        named = {r['role'] for r in report.get('roles', [])}
        cut = 'dropped by the planner but the code still draws it: '
        dropped = [{'role': r['role'], 'kind': r.get('kind'), 'reason': str(r.get('reason') or '').removeprefix(cut)} for r in json.loads(repository[ART_FILE])['roles']
                   if r['role'] not in named and (r.get('source') == 'dropped' or str(r.get('reason') or '').startswith(cut))]
    state.code, state.title, state.lang, state.notes = code, str(notes.get('title') or 'game'), str(notes.get('lang') or 'he'), str(notes.get('design_notes') or '')
    state.art, state.dropped, state.backgrounds = art, dropped, GM.parse_backgrounds(notes.get('backgrounds'))
    state.restored = art is not None
    state.characters = dict((report or {}).get('characters') or {})
    state.buttons_asked = notes.get('action_buttons') if isinstance(notes.get('action_buttons'), dict) else None
    state.fight_choice = {**choice, 'quote': None} if choice and R.is_fight(state.request) else None          # the quote is only in the evidence of the first build
    state.backgrounds_asked = list(state.backgrounds)
    state.video_off_by_version = art is None and getattr(state.art_plan, 'video', None) is not None
    if art is None:
        state.art_plan = None
    elif getattr(state.art_plan, 'video', None) is not None and 'video' not in report:
        state.art_plan = replace(state.art_plan, video=None)
        state.video_off_by_version = True
    if refused:
        state.rejections, state.rejection = 1, check_code(code, limits_for(state.owner)[0]) or ['the answer that carried this code was not in the required shape']


def _patch(state: FreeState, got: tuple[str, str, str, str]):
    state.title, state.lang, state.notes, state.code = got
    return parse_patch({'files': [{'path': p, 'content': c} for p, c in _files(state).items()]})


def _user(state: FreeState, base: dict) -> dict:
    """The model's input: the request, and (when the customer gave pictures) what each one is, so the game uses them where the request asks."""
    due = getattr(state, 'stages_due', False)
    if state.art and (state.art.hero or state.art.stages or due):
        base = dict(base, generated_art={'hero': bool(state.art.hero), 'stages': len(state.art.stages) or (GA.STAGES if due else 0),          # due: at most; drawn after the answer
                                         'use': 'g.hero() is a cartoon of the customer\'s person on transparent background (an offscreen canvas, or null while it loads): '
                                                'Studio.art.sprite(c, g.hero(), x, feetY, height, {face}) draws it, and animate it with squash, lean and bob. '
                                                'g.stage(i) is the illustrated background of stage i (0-based, an Image or null): Studio.art.backdrop(c, g, g.stage(i), {parallax}) '
                                                'draws it behind the world. Use each stage in its own level, in order. Keep the game playable while a picture has not loaded.'},
                    art_rule='The customer\'s own picture became the hero and the stages were illustrated for this game: use them prominently; do not draw a different hero.')
    if state.art_plan is not None:
        base = dict(base, sprite_art=_sprite_note(state))
    if not state.photos:
        return base
    kept = _kept_photos(state)
    if not kept:
        return base
    if state.art and state.art.hero:
        several = ' One picture became the cartoon hero; the other picture(s) listed here are the customer\'s own and are also available as g.photo(i): use them too.'
    else:
        several = ' The customer gave more than one picture, so none was made into a cartoon hero (which of them shows the person is not known); each is available as g.photo(i).' if (state.art_plan is not None and len(state.photos) > 1) else ''
    return dict(base, customer_photos=[{'index': i, 'shows': what, 'use': ('g.photo(%d) is an Image (null until loaded): it is a whole photo with its background, so show a square of it, cut round: '
                                         'var p = g.photo(%d); if (p) { var q = Math.min(p.width, p.height); c.save(); c.beginPath(); c.arc(x, y, r, 0, 7); c.clip(); '
                                         'c.drawImage(p, (p.width - q) / 2, (p.height - q) / 4, q, q, x - r, y - r, 2 * r, 2 * r); c.restore(); } (a logo or a drawing is shown whole instead, not cut round)' if state.art_plan is not None else
                                         'g.photo(%d) is an Image (null until loaded): Studio.art.character(c, x, y, {head: g.photo(%d)}) '
                                         'puts it on a hero, or draw it yourself with c.drawImage') % (i, i)} for i, (_d, _m, what) in enumerate(kept)],
                photo_rule='The customer gave these pictures to be IN the game (a child as the hero, a pet, a logo). Use every one, prominently, and keep the game playable if a picture has not loaded yet.' + several)


def _sprite_note(state: FreeState) -> dict:
    """What the model is told about the sprites Google draws for it (only with an art plan)."""
    used = GA.counted(state.art, state.art_plan.provider, state.picture_build_id) if state.art else 0
    left = max(0, GA.MAX_IMAGES - used - (GA.STAGES if getattr(state, 'stages_due', False) else 0))          # the backgrounds still to come hold their places
    made = [{'role': r['role'], 'kind': r.get('kind'), 'source': r['source']} for r in (state.art.report.get('roles', []) if state.art else [])
            if r['role'] in (state.art.decided if state.art else ())]
    note = {'answer': ('Add "sprites" to your JSON: [{"role": "bat", "kind": "enemy", "look": "a purple bat with big ears and tiny fangs"}, ...]. Name EVERY character, enemy, '
                       'obstacle, collectible, power-up and prop the game shows, the hero too (kind "hero") unless g.hero() exists. role: lowercase letters and digits '
                       f'joined by hyphens (at most {GA.MAX_ROLE_CHARS} characters); kind: one of {list(GA.SPRITE_KINDS)}; look: what the picture shows, one line '
                       f'(at most {GA.MAX_LOOK_CHARS} characters). At most {left} NEW sprites' + (' beyond the roles in already_decided' if made else '') +
                       ': Google draws each one as a transparent picture, all in one art style.'),
            'use': ('Draw every one with g.drawSprite(c, role, x, feetY, height, {face: 1|-1, sx, sy, rot, center: true|false}): it '
                    'draws the generated picture of that role standing at (x, feetY), `height` units tall (with center: true, '
                    '(x, feetY) is its centre), and nothing while that picture has not loaded. '
                    'Animate a sprite with sx/sy squash, rot and a bob. g.sprite(role) is the Image or null. Every role the code draws must be named in "sprites".'),
            'max_sprites': left,
            'poses': (f'The hero may have a pose series, so it looks like a real game and not a still picture: name up to {GA.MAX_POSES} sprites of kind "pose" whose role is '
                      f'<hero role>-<one of {list(GA.POSE_SUFFIXES)}>, where <hero role> is the role of your sprite of kind "hero" (or "hero" when g.hero() is the hero) (look: the same character mid-walk with the other foot forward / mid-jump, arms up / mid-action: a kick, '
                      f'a swing or a throw that fits this game). Google draws them as the same character as the hero (it sees the hero picture). The hero picture is the standing '
                      f'pose. Draw the hero with g.drawSprite(c, g.poseRole(heroRole, state, t), x, feetY, h, {{face}}, fallback): state is "idle" | "walk" | "jump" | "action" '
                      f'(walk alternates the two walk pictures by t: pass g.time); a pose with no picture shows the standing hero, never nothing. Pose pictures count inside the '
                      f'{GA.MAX_IMAGES} of the game; in a game with ONE sprite of kind "hero" enemies, obstacles and items keep at least {GA.OTHER_FLOOR} of them; with two or more heroes no pose is asked at all (a walk, walk-a and walk-b, is taken whole or not at all)')}
    if state.art and state.art.ui:
        note['bars'] = GP.NOTE
    if getattr(state.art_plan, 'video', None) is not None:          # only a build that asks for Google's videos is told this
        note['video'] = GM.model_note(CAT.set_of(state.request or '') if _capped(state) and _fight(state) is None else None)
        if _planning(state):
            note['video'] = {**note['video'], 'which': MP.ASK}
    if (os.environ.get('OMNI_GAME_SHEETS') or '').strip().lower() == 'on':          # only a build that asks for animation sheets is told this: with the flag off the note is the one main writes, letter for letter; an unknown value is _check_flags' to refuse, not this line's
        note['poses'] += (' Give the answer of g.poseRole straight to g.drawSprite and nothing else: never compare it, print it or use it as a key (it can carry the state the hero is in).')
    fight = _fight(state)
    if fight is not None:                    # a fighting game with a roster: its own names, screen and motions, in place of the lines about one hero
        told = R.note(**fight, open_question=state.fight_choice is None)
        if state.fight_choice is None:       # the model may still answer that it is another game: it then needs the lines this block replaces
            told['if_not_a_fighting_game'] = {'poses': note['poses'], 'video': note['video']}
        note['fighting_game'] = told
        note['poses'] = 'No poses in a fighting game: every fighter has its own video motions.'
        note['video'] = dict(note['video'], use=told['motions'] + ' A fighter you mark "human": true also has "run", "jump", "crouch" and "get-up". A character with motions is drawn by its frames only: no sx, sy, rot or bob on it. A second strike in a row starts again only when you pass {since: g.time of its start} in the options of g.drawSprite.')
    if state.art and state.art.hero and getattr(state.art_plan, 'video', None) is not None:
        note['video'] = dict(note['video'], photo_hero='g.hero() is a person and already has a picture: to give it moves of its own add {"role": "hero", "human": true, "moves": [...]} to "sprites", with no "kind" and no "look".')
    note['world_rule'] = ('GENERATED ART IS ON: every thing the player sees in the world is a picture from the art studio, not a drawing of yours. The ground is part of each stage background (g.stage(i): a continuous '
                          f'walkway in the band from {GA.WALK_TOP:.0%} to {GA.WALK_BOTTOM:.0%} of its height, from the top): stand the characters on that band. Do NOT draw the ground, a wall, a post, a pillar, a prop or any scenery with fillRect, arc or path, '
                          'and do not pass a drawing function as the fallback of g.drawSprite (the fallback argument is optional: omit it, or pass null; where "use" or "poses" show a fallback, ignore that part while this rule is on): a role with no picture is simply not shown. If the game needs something that has no sprite role, leave it out. '
                          'A ball, a hoop or a goal, a vehicle or a weapon that the game moves is its own sprite (a ball is a collectible or a projectile of its own), never part of a character. Text, the HUD and the buttons stay the kit\'s.')
    note['ground_rule'] = ('Stand every character on the drawn floor: its feet y is g.groundY(i, frac, yourLine), the world y of the walkway band of stage i (frac 0 = the far edge of the band, the top of the floor; frac 1 = the near edge, the bottom of it; '
                           'a missing frac means 1; yourLine is the number your game uses until the picture has loaded or when that stage has no band). Call it in every update or draw and never store the value: the picture can arrive late and the screen can turn (a Studio.actor keeps the y it was given, so set it to this line again in every update). '
                           f'On a touch screen the near edge can lie under the on-screen buttons: stand on {GROUND_FORMULA} (the floor decides, never above the floor; where the buttons reach higher than the floor, Studio.art.backdrop raises the picture and g.groundY with it, so draw the stage with backdrop). '
                           'It ignores the camera: keep g.cam.y at 0 and g.cam.zoom at 1 when standing on a stage picture. '
                           'Never a fixed number for the ground: after the screen turns or at another size a fixed number floats in the air or sinks into the floor.')
    note['priority'] = (f'At most {GA.MAX_IMAGES} pictures per game. The hero, the {GA.STAGES} backgrounds, then enemies, bosses, items (collectible, powerup), then objects (obstacle, prop, npc, projectile) are kept first; '
                        f'what is left goes to the hero\'s poses (at least {GA.MIN_POSES}). A plan over that is cut in this order, and the cut roles are reported as dropped: they are not drawn at all.')
    if state.dropped:
        note['dropped'] = [{'role': d['role'], 'kind': d['kind']} for d in state.dropped]
        note['dropped_rule'] = 'These roles were cut by the planner: do not draw them in any way (no g.drawSprite, no code drawing of them).'
    if state.art and state.art.look is not None:          # only a build whose customer asked for a look is told this: with none the note is the one main writes, letter for letter
        from ..game_look import LOOKS
        note['look_rule'] = (f'The customer asked for this look: {LOOKS[state.art.look]["style"]} The studio adds it to every picture by itself, so "look" says only WHAT the thing is (its shape, clothes and colours): '
                             'no style word in it (cartoon, cute, realistic, 3D, pixel art), and what you write on the screen never calls the pictures by another style.')
    if made:
        note['already_decided'] = made
        note['keep'] = ('Keep these role names: their pictures are made once per build, and the code may draw them without naming them again in "sprites". '
                        'Only a NEW role takes one of the remaining pictures.')
    return note


class FreeGenerator:
    def __init__(self, gateway, state: FreeState):
        self.gateway, self.state = gateway, state

    def continue_with(self, written: dict) -> bool:
        return kept_answer.continue_with(self, written)

    def build_failed(self, exc: Exception | None = None, stop_reason: str | None = None) -> None:
        kept_answer.count_end(self, exc, stop_reason)

    def generate(self, spec: ProductSpec) -> tuple:
        _check_flags(self.state)
        _ensure_art(self.state)
        _progress_of(self.gateway)()          # the pictures are drawn: something moved (the progress window of the owner's build is 900 s)
        _stop_on_art_failure(self.state)
        got = _model(self.gateway, self.state, _user(self.state, {'customer_request': _req(self.state, self.state.request or spec.summary)}))
        kept_answer.keep(self, spec)          # before the pictures and the clips: a build that is stopped there goes on with this code
        _watched(self.state, self.gateway)
        _say_plan(self.state, got, getattr(self.gateway, 'on_note', None))          # before the pictures and the clips it names
        _ensure_stages(self.state)
        _ensure_sprites(self.state)
        kept_answer.count_failures(self)
        _progress_of(self.gateway)()
        _stop_on_art_failure(self.state)
        _ensure_videos(self.state, _progress_of(self.gateway), **_video_limits(self.gateway))
        _ensure_layers(self.state, self.gateway)          # last: motion clips come before depth
        return _patch(self.state, got)


class FreeRepairer:
    def __init__(self, gateway, state: FreeState):
        self.gateway, self.state = gateway, state

    def restore(self, repository: dict) -> None:
        """A build that continues: the code, the texts and the generated art read back from the stored version (restore_state)."""
        if self.state.code:
            return
        try:
            restore_state(self.state, repository)
            self.state.continued = True
        except (KeyError, TypeError, ValueError, AttributeError, ArithmeticError) as exc:
            logging.getLogger(__name__).warning('GAME_STATE_NOT_RESTORED build=%s: %s: %s', self.state.build_id, type(exc).__name__, str(exc)[:300])

    def reassemble(self, repository: dict) -> dict:
        """A build that other code continues: the page made again from the game's own code and pictures, with the kit of today. The page holds the kit it was built with, and the
        check refuses a page whose kit is not today's ("edited by hand"): a finished game would then pay for a repair of nothing. A page the checker refused, or
        a version that cannot be read, is returned as it is: the check says what is wrong with it."""
        code = repository.get(CODE_FILE) or ''
        try:
            if not code or repository.get(PAGE_FILE) == unchecked_page(code):
                return repository
            notes = json.loads(repository[NOTES_FILE])
            self.state.phone = PHONE_MARK in (repository.get(PAGE_FILE) or '')          # as a change does (edit.py): the flag of today does not add phone play to a game built without it
            self.state.buttons = BUTTONS_MARK in (repository.get(PAGE_FILE) or '')
            page = build_page(code, title=notes['title'], lang=notes['lang'], photos=photo_paths(repository), art=art_paths(repository), max_chars=limits_for(self.state.owner)[0], phone=_phone_play(self.state), buttons=_buttons(self.state))
            notes = with_kit_record(notes, roster=bool((art_paths(repository) or {}).get('roster')))
            repository = {**repository, NOTES_FILE: json.dumps(notes, ensure_ascii=False, indent=1) + '\n'}
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            logging.getLogger(__name__).warning('GAME_PAGE_NOT_REASSEMBLED build=%s: %s: %s', self.state.build_id, type(exc).__name__, str(exc)[:300])
            return repository
        return {**repository, PAGE_FILE: page}

    def can_repair(self) -> bool:
        """False when there is no code to repair: a build that continues, from a version that could not be read back (restore)."""
        return bool(self.state.code)

    def repair(self, *, spec: ProductSpec, repo_summary: dict, failures: list[dict]) -> tuple:
        if not self.state.code:
            raise ValueError('nothing to repair: no game was written in this build')
        _check_flags(self.state)
        findings = [{'id': f.get('acceptance_id'), 'message': str(f.get('message', ''))[:700]} for f in failures[:14]]
        if self.state.rejection:
            # the checker's own words first, whichever stage of the chain failed (the production chain's threshold fails on the files test before the stage that
            # says why, and its failure is the same every round): the size, the handle, the line (review of #793, S-1)
            findings.insert(0, {'id': 'GAME_CODE_REFUSED', 'message': ('the checker refused your game code: ' + '; '.join(self.state.rejection))[:1400]})
        if not self.state.picture_return:         # the round is for something else: the size goes with it
            findings += [{'id': 'GAME-SIZE', 'message': n[:700]} for n in self.state.size_notes]
        dropped_before = list(self.state.dropped)
        got = _model(self.gateway, self.state, _user(self.state, {
            'customer_request': _req(self.state, self.state.request), 'current_code': self.state.code, 'title': self.state.title, 'lang': self.state.lang,
            'findings': findings, 'instruction': FIX + shorten_note(self.state.code, limits_for(self.state.owner)[0]) + (KEEP if getattr(self.state, 'continued', False) and _drawn(self.state) else '')}))
        if self.state.picture_return:         # a return of the picture reviewer (picture_returns.py): no picture is bought
            from .picture_returns import refuse_new_pictures
            refuse_new_pictures(self.state, dropped_before)
            return _patch(self.state, got)
        _watched(self.state, self.gateway)
        _ensure_sprites(self.state)          # a role this build already decided is never asked again: a repair round pays only for a NEW role
        _stop_on_art_failure(self.state)
        _ensure_videos(self.state, _progress_of(self.gateway), **_video_limits(self.gateway))
        return _patch(self.state, got)


NO_VIDEO_VERSION = 'this version was made without video and continuing it adds none: nothing in it moves by video'


def _art_warning(state) -> str:
    """One sentence for the build's evidence when generated art was asked for and some of it is missing, or the photo was not used; '' otherwise."""
    art = getattr(state, 'art', None)
    if art is None:
        return 'VIDEO WARNING: ' + NO_VIDEO_VERSION + '.' if getattr(state, 'video_off_by_version', False) else ''
    rep = art.report or {}
    parts = [f"{f.get('role')}: {str(f.get('reason'))[:120]}" for f in rep.get('failed', [])]
    photo = rep.get('photo') or {}
    if photo.get('reason'):
        parts.append(str(photo['reason'])[:160])
    text = ('GENERATED ART WARNING: the game was built without some of its generated art (' + '; '.join(parts) + ').') if parts else ''
    video = rep.get('video') or {}
    missing = outcome_sentence(video_outcome(art, getattr(state, 'backgrounds_asked', ())))
    text = ' '.join(x for x in (text, missing) if x)
    notes = [str(video[k])[:240] for k in ('blocked', 'error', 'not_asked_reason') if video.get(k)]
    failed = len(rep.get('motions_failed', [])) + len(rep.get('live_failed', []))
    caps = [str(x.get('reason')) for x in rep.get('motions_failed', []) + rep.get('live_failed', []) if str(x.get('reason')).startswith('cap')]
    if caps:
        notes.append('the spend cap of the build stopped the video step: ' + caps[0][:120])
    if failed:
        notes.append(f'{failed} motion(s) or live background(s) are not in the game: they did not come back, were refused or were not asked (the report lists each with its reason)')
    if video.get('genre') == 'fight' and not video.get('blocked') and R.sentence(art):
        notes.append(R.sentence(art))
    notes += MV.gaps(art, getattr(state, 'code', '') or '')[:12]
    if stills := unanimated(art):
        notes.append('no video was asked for any character: none is of a kind that gets one (' + ', '.join(stills[:12]) + ')')
    elif lost := no_kind(art):
        notes += [f'{role} has a picture and no kind: no video was asked for it' for role in lost[:12]]
    if getattr(state, 'video_off_by_version', False):
        notes.append(NO_VIDEO_VERSION)
    if notes:           # the customer reads this line in the build summary: a video step that was refused or cut short is said there, not only in a log
        text = (text + ' ' if text else '') + 'VIDEO WARNING: ' + '; '.join(notes) + '.'
    if video.get('character_key_missing'):          # the one thing to do about this build comes first
        text = f"{no_key_line(art, 'en')} {text}".strip()
    return text


class FreeProbeExecutor(GameProbeExecutor):
    """free_probe as the engine's verification step: the game stage of the production chain, as GameProbeExecutor is for the four kinds
    (attach, check, the time budget and the NOT_RUN rule are inherited). Only what is played and how the page is compared differ."""

    recorded_kit = False       # the daily replay only (gate_replay): the STORED page is played, held to the kit its own build recorded

    def execute(self, *, repository: dict, spec: ProductSpec) -> ExecutionReport:
        def failed(message):
            return ExecutionReport(False, (AcceptanceFailure(_probe_id(message), message[:900], ''),), message[:900], 0)
        if self.picture_returns is not None:
            self._in_play = repository
        code, page_in_repo = repository.get(CODE_FILE) or '', repository.get(PAGE_FILE) or ''
        try:
            notes = json.loads(repository[NOTES_FILE])
            photos, art = photo_paths(repository), art_paths(repository)
            page = build_page(code, title=notes['title'], lang=notes['lang'], photos=photos, art=art, phone=_phone_play(getattr(self, 'state', None)), buttons=_buttons(getattr(self, 'state', None)), max_chars=limits_for(getattr(getattr(self, 'state', None), 'owner', False))[0])
            assets = (*photos, *([art['hero']] if art['hero'] else []), *art['stages'], *art['sprites'].values(), *(p for by in art['sheets'].values() for ps in by.values() for p in ps), *GM.asset_paths(art), *(d['path'] for d in art.get('ui', {}).values()))
            assets += tuple(GL.asset_paths(art))
            assets += tuple(path for path, _count in art.get('packs', []))          # a continued game: its stages' files, which the page loads
        except (KeyError, ValueError, TypeError) as exc:
            return failed(f'the game code is missing or refused: {exc}'[:900])
        if self.recorded_kit:
            problem = stored_page_problem(page_in_repo, code, notes.get(KIT_RECORD), roster=bool(art.get('roster')))
            if problem:
                return failed(problem)
            page = page_in_repo
        elif core(page_in_repo) is None or core(page_in_repo) != core(page):
            return failed('index.html does not carry the kit and the game.js code that game.js assembles: the page was edited by hand')
        elif (PHONE_MARK in page_in_repo) != (PHONE_MARK in page):          # never in the daily replay: recorded_kit plays the stored page, whatever the flag says today
            return failed('index.html was assembled with the other value of OMNI_GAME_PHONE_PLAY: it is not the page that game.js assembles now')
        elif (BUTTONS_MARK in page_in_repo) != (BUTTONS_MARK in page):
            return failed('index.html was assembled with the other value of OMNI_GAME_BUTTONS: it is not the page that game.js assembles now')
        elif art.get('roster') and ROSTER_BLOCK not in page_in_repo:
            return failed('index.html does not carry the kit\'s choosing screen as the assembler writes it: the page was edited by hand')
        if self.judging:          # OMNI_BRIEF_JUDGE: what the judge plays at the end, if this version ships (a `last_*`: a refused revision puts the earlier one back)
            from .judge import files_sha
            paths = (CODE_FILE, PAGE_FILE, NOTES_FILE, *assets)
            self.last_judge = {'page': page, 'files': {p: repository[p] for p in assets}, 'paths': paths, 'sha256': files_sha(repository, paths), 'shots': {}}
        probe = self._probe
        if probe is None and self._sandbox is not None:
            return self._play_in_sandbox(page, {**{p: repository[p] for p in assets}, **({ART_FILE: repository[ART_FILE]} if ART_FILE in repository and self._art_for_playtest() else {})})        # .omni/art.json: the playtest measures feet against its declared floor band
        stage_files = {p: repository[p].encode('utf-8') for p in assets if p.startswith('packs/')}          # text files of a continued game, not pictures to decode
        assets = tuple(p for p in assets if p not in stage_files)
        if probe is None:
            try:
                probe = P.probe_html
                import playwright  # noqa: F401
            except ImportError:
                self.last_probe = {'status': 'unavailable', 'reason': 'no browser on this machine'}
                return failed('NOT_RUN: this machine has no browser to play the game in; a game that was not played is not ready')
        try:
            from ..repository_assets import AssetCarryError, decode
            try:
                files = {p: decode(p, repository[p]) for p in assets}
                files.update(stage_files)
                if ART_FILE in repository and self._art_for_playtest():
                    files[ART_FILE] = repository[ART_FILE].encode('utf-8')            # the playtest reads it (probe._read_art); the page itself does not
            except AssetCarryError as exc:
                return failed(f'a customer picture is not what it says: {exc}')
            extra = {'play': True} if self._playtest_on() else {}          # OMNI_GAME_PLAYTEST: information only (probe.playtest)
            result = probe(page, files=files, **extra) if files else probe(page, **extra)
        except Exception as exc:       # noqa: BLE001 -- a probe that could not run is a failed probe, never a pass
            self.last_probe = {'status': 'unavailable', 'reason': f'{type(exc).__name__}: {exc}'[:300]}
            return failed(f'NOT_RUN: the game could not be played ({type(exc).__name__}): {str(exc)[:300]}')
        return self._report(result)

    def _art_for_playtest(self) -> bool:
        """The art file travels only when the playtest is on, so a build with the flag off sends exactly what it sent before. A bad flag value is not raised here: it raises where the pass is asked for."""
        try:
            return self._playtest_on()
        except ValueError:
            return False

    def _playtest_on(self) -> bool:
        """OMNI_GAME_PLAYTEST=owner and this build is the owner's (FreeState.owner). A bad value raises, here and now."""
        from .flag import playtest_enabled
        return playtest_enabled(bool(getattr(getattr(self, 'state', None), 'owner', False)))

    def check(self, *, repository, spec, report):
        out = super().check(repository=repository, spec=spec, report=report)
        row = self.last_behavior
        if row and row.get('status') == 'PASS':
            # the parent's summary says the game "scores and ends": free_probe measures that and does not require it (probe.py)
            self.last_behavior = dict(row, summary='free_probe played the game on a computer and a phone both ways: no page error, the same play twice gives the same '
                                                    'picture, input changes the picture, phone controls and HUD, end screen where the bot reached an end')
        warning = _art_warning(getattr(self, 'state', None))
        art = getattr(getattr(self, 'state', None), 'art', None)
        rows = art_rows(self.state) if art is not None else []
        if self.last_behavior and rows:
            # every role, where its picture came from and why it fell back, in the build's evidence (the behaviour row): the same rows as .omni/art.json
            self.last_behavior = dict(self.last_behavior, art_roles=[{k: r.get(k) for k in ('role', 'kind', 'source', 'reason', 'quoted_usd')} for r in rows],
                                      art_fallbacks=GA.fallbacks({'roles': rows}))
        lines = customer_lines(art, lang=self.state.lang, code=self.state.code, video_off=self.state.video_off_by_version, backgrounds=self.state.backgrounds_asked) if art is not None or getattr(getattr(self, 'state', None), 'video_off_by_version', False) else []
        lines = lines + size_lines((getattr(self, 'last_probe', None) or {}).get('measures'), lang=getattr(getattr(self, 'state', None), 'lang', 'he'))
        outcome = video_outcome(art, self.state.backgrounds_asked) if art is not None else None
        if self.last_behavior and outcome:
            self.last_behavior = dict(self.last_behavior, video_outcome=outcome)          # asked, received, failed and not asked, each with its reason: the build's evidence
        if self.last_behavior and art is not None and 'layers' in art.report:
            self.last_behavior = dict(self.last_behavior, depth_layers=GL.file_entries(art.report))          # which stages have depth, and why the others stayed flat
        if self.last_behavior and art is not None and self.state.fight_choice is not None:
            self.last_behavior = dict(self.last_behavior, roster_choice=dict(self.state.fight_choice))          # with the quoted words of the request: the build's evidence only, never a file of the game
        if self.last_behavior and lines:
            self.last_behavior = dict(self.last_behavior, customer_lines=lines)      # the "ready" message of the build shows them (assets/app.js gameLines)
        if self.last_behavior and warning:
            # a provider failure is in the build's evidence (the behaviour row), not only in a log line: the game shipped without that art (nothing is added without art)
            self.last_behavior = dict(self.last_behavior, art_warning=warning, summary=str(self.last_behavior.get('summary', '')) + ' ' + warning)
        return out

    _kept_shots: dict | None = None        # {name: JPEG bytes} of the playtest's pictures (sandbox: parsed from stdout)

    def _keep_shots(self, result: dict) -> None:
        """The playtest's pictures go to the build's evidence through visual QA's own sink (worker_tasks.install_visual_sink: object storage, never a third party), and
        only their keys stay in the measures. Evidence only: whatever goes wrong here is written in measures['playtest'] and never decides the build."""
        try:
            self._keep_shots_unsafe(result)
        except Exception as exc:        # noqa: BLE001 -- evidence only: a shape that is not understood is written down, never raised into the build
            from ..verification_verdict import reraise_control
            reraise_control(exc)        # the owner's stop, the build's time limit and the job timeout are not a shape error (the review of #900, S2)
            self._kept_shots = None
            pt = (result.get('measures') or {}).get('playtest') if isinstance(result.get('measures'), dict) else None
            if isinstance(pt, dict):
                pt['shots_error'] = f'{type(exc).__name__}: {str(exc)[:120]}'

    def _keep_shots_unsafe(self, result: dict) -> None:
        import base64
        import hashlib
        pt = (result.get('measures') or {}).get('playtest')
        local = pt.pop('shots', None) if isinstance(pt, dict) else None
        if not isinstance(local, dict):
            local = None
        shots, self._kept_shots = dict(self._kept_shots or {}), None
        for name, text in (local or {}).items():                  # the browser ran on this machine: the pictures came in the result itself
            try:
                shots.setdefault(name, base64.b64decode(text, validate=True))
            except ValueError:
                pass
        if not isinstance(pt, dict) or not shots:
            return
        try:
            from ..behavior_acceptance import find_in_chain
            from ..visual_qa import VisualQAExecutor
            chain = getattr(getattr(self, 'core', None), 'executor', None)
            visual = find_in_chain(chain, VisualQAExecutor) if chain is not None else None
            sink = getattr(visual, 'screenshot_sink', None)
        except Exception as exc:        # noqa: BLE001
            sink, pt['shots_error'] = None, f'{type(exc).__name__}: {str(exc)[:120]}'
        rows = {}
        for name in P.PLAYTEST_SHOTS:
            data = shots.get(name)
            if data is None:
                continue
            rows[name] = {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()[:16]}
            if sink is None:
                continue
            try:
                rows[name]['key'] = sink(f'playtest-{name}', data)
            except Exception as exc:        # noqa: BLE001 -- storage must not change the outcome
                rows[name]['error'] = type(exc).__name__
        pt['shots'] = rows
        if self.judging and self.last_judge is not None:
            self.last_judge['shots'] = dict(shots)
        if sink is None:
            pt.setdefault('shots_error', 'no screenshot sink on this build: the pictures were taken and not kept')
        self._review_shots(pt, shots)

    judging = False                # OMNI_BRIEF_JUDGE=owner on the owner's own build, not a nightly one (free_game_engine)
    last_judge = None              # {'page', 'files', 'paths', 'sha256', 'shots'} of the last play, kept only when judging
    judge_runner = None            # tests only: stands for the run without a model

    picture_returns = None         # OMNI_GAME_PLAYTEST_RETURNS (picture_returns.PictureReturns, set by free_game_engine): the look is then made once, by that stage, on the version that passed every gate
    last_playtest_shots = None     # {name: JPEG bytes} of the last play, kept for that stage only (a `last_*` name: put back with the chain's evidence when a revision is not adopted)

    last_played_sha = None         # the version those pictures are of: on a build that failed it is not always the version that is kept
    _in_play = None

    review_journal = None          # the durable journal of the call slots (playtest_review): None means the worker's own pool, taken when the review runs
    review_gateway = None          # a gateway tagged game_playtest: set by free_game_engine for the owner's build ONLY (None: no picture is ever sent to a model)
    _reviewer = None

    def _review_shots(self, pt: dict, shots: dict) -> None:
        """The owner, 2026-12-21: one vision look at the three pictures, information only (playtest_review). It runs only with the flag on AND a gateway that
        free_game_engine gave the owner's build; whatever happens is written in pt['review'] and never reaches a finding, a failure or a repair round."""
        if self.review_gateway is None or not self._playtest_on():
            return
        if self.picture_returns is not None:
            self.last_playtest_shots, self.last_played_sha = dict(shots), self.picture_returns.sha_of(self._in_play)
            pt['review'] = {'status': 'DEFERRED', 'reason': 'OMNI_GAME_PLAYTEST_RETURNS is on: the pictures are looked at after the build passed every gate (game_picture_returns in the evidence)', 'information_only': True}
            return
        try:
            from .flag import playtest_review_enabled
            if not playtest_review_enabled(bool(getattr(getattr(self, 'state', None), 'owner', False))):        # OMNI_GAME_PLAYTEST_REVIEW, its own flag, off by default (a bad value is NOT_RUN below)
                return
            from .playtest_review import PlaytestReviewer
            if self._reviewer is None:
                state = getattr(self, 'state', None)
                request = getattr(state, 'request', '') or ''
                if state is not None and hasattr(state, 'art_plan'):
                    request = _req(state, request)           # the same text the model that wrote the game saw: the upload binding lines are a plain note, not the customer's file names
                self._reviewer = PlaytestReviewer(self.review_gateway, request_text=request, journal=self.review_journal or _review_journal(),
                                                  build_id=getattr(state, 'build_id', '') or '', time_left=getattr(self.review_gateway, 'time_left', None))
            pt['review'] = self._reviewer.review(shots)
        except Exception as exc:        # noqa: BLE001 -- the review never decides the build, but a stop of the owner or a time limit of the build is not the review's to swallow
            from .playtest_review import reraise_control_but_budget
            reraise_control_but_budget(exc)       # a refused model budget is "the review did not run", not a failed game (review of #900, F1)
            from ..secret_redaction import redact
            pt['review'] = {'status': 'NOT_RUN', 'reason': redact(f'{type(exc).__name__}: {str(exc)[:200]}'), 'information_only': True}

    def _size_warnings(self, result: dict) -> dict:
        """The hero's size sideways (probe.SIZE_KINDS, phone play only) is a warning in the measures and never refuses a version: the floor and the ceiling are estimates. A build whose loop goes
        on for another reason tells the developer in the same round (FreeRepairer); a game that passed gets one return for it (size_return.py)."""
        sizes = [f for f in result.get('findings') or [] if f['kind'] in P.SIZE_KINDS]
        if getattr(self, 'state', None) is not None:
            self.state.size_notes = [f"{f['kind']} ({f['where']}): {f['message']}" for f in sizes]
        if not sizes:
            return result
        measures = dict(result.get('measures') or {})
        for f in sizes:
            row = dict(measures.get(f['where']) or {})
            row['layout_warnings'] = [*(row.get('layout_warnings') or []), f"{f['kind']}: {f['message']}"]
            measures[f['where']] = row
        rest = [f for f in result['findings'] if f['kind'] not in P.SIZE_KINDS]
        return dict(result, ok=not rest, findings=rest, measures=measures)

    def _report(self, result: dict) -> ExecutionReport:
        if self.picture_returns is not None:
            self.last_playtest_shots = None               # a play that gave no pictures never leaves the pictures of an earlier version
        self._keep_shots(result)
        extra = P.missing_move_control(getattr(getattr(self, 'state', None), 'request', '') or '', result)      # the brief's own words against what a phone shows
        extra = extra + P.missing_save(getattr(getattr(self, 'state', None), 'request', '') or '', result)       # and against what the game saves
        if getattr(getattr(self, 'state', None), 'edit', False):                                                   # a change after the build (edit.py): a role with no picture and no kind is invisible
            extra = extra + P.unknown_art_roles(result)
        if extra:
            result = dict(result, ok=False, findings=[*result['findings'], *extra])
        result = self._size_warnings(result)
        self.last_probe = {'status': 'passed' if result['ok'] else 'failed', 'findings': result['findings'], 'measures': result.get('measures')}
        if result['ok']:
            return ExecutionReport(True, (), _evidence('free_probe', result['measures']), 1)
        failures = tuple(AcceptanceFailure(GAME_PROBE_FAILURE_ID, f"{f['kind']} ({f['where']}): {f['message']}") for f in result['findings'])
        return ExecutionReport(False, failures, _evidence(None, result['findings']), 1)

    def _play_in_sandbox(self, page: str, assets: dict | None = None) -> ExecutionReport:
        import time
        from ..browser_probe import BROWSER_PROFILE, PROBE_ATTEMPTS, RETRY_PAUSE_SECONDS, describe_exit, probe_tail
        from ..sandbox_script import staged_script

        def failed(message):
            return ExecutionReport(False, (AcceptanceFailure(_probe_id(message), message[:900], ''),), message[:900], 0)
        try:
            files, argv = staged_script({PAGE_FILE: page, **(assets or {})}, 'free_game_probe', P.sandbox_script(), *(('playtest',) if self._playtest_on() else ()))
            result, out, notes = {}, None, []
            for attempt in range(1, PROBE_ATTEMPTS + 1):
                why = self._no_time_for_a_probe()
                if why:
                    notes.append(f'attempt {attempt}/{PROBE_ATTEMPTS} not started: {why}')
                    break
                result = self._sandbox._run(files, argv, 'free-game-probe', profile=BROWSER_PROFILE)
                out = P.parse_result(str(result.get('stdout', '')))
                if out is not None:
                    break
                notes.append(f"attempt {attempt}/{PROBE_ATTEMPTS}: no result ({describe_exit(result.get('returncode'))}); {probe_tail(result, 600)}")
                if attempt < PROBE_ATTEMPTS:
                    time.sleep(attempt * RETRY_PAUSE_SECONDS)
        except Exception as exc:       # noqa: BLE001
            from ..verification_verdict import reraise_control
            reraise_control(exc)
            self.last_probe = {'status': 'unavailable', 'reason': f'{type(exc).__name__}: {exc}'[:300]}
            return failed(f'NOT_RUN: the game could not be played in the browser sandbox ({type(exc).__name__}): {str(exc)[:300]}')
        if out is None:
            self.last_probe = {'status': 'unavailable', 'reason': 'probe produced no result', 'attempts': PROBE_ATTEMPTS}
            return failed('NOT_RUN: the browser sandbox returned no result for the game (' + '; '.join(notes)[-700:] + ')')
        stdout, code = str(result.get('stdout', '')), int(result.get('returncode', 0) or 0)
        playtest = self._playtest_on()
        # With the pass on, the measurement's result line is printed before the pass starts (probe.sandbox_main): a process that was killed or died WHILE the pass ran
        # (exit 124, exit 1, no pass line) hands over that result and the pass is NOT_RUN with the reason; a process that failed before the pass began fails the probe as it always did.
        pass_ran_alone = playtest and code != 0 and P.playtest_started(stdout)
        if code != 0 and not pass_ran_alone:
            self.last_probe = {'status': 'unavailable', 'reason': f"probe exited {result.get('returncode')}"}
            return failed(f"NOT_RUN: the game probe exited {result.get('returncode')} (a result line does not override a failed process)")
        if playtest:
            pt = P.parse_playtest(stdout)
            if pt is None:
                pt = {'status': 'NOT_RUN', 'info': [], 'measures': {},
                      'reason': (f'the sandbox process ended ({describe_exit(code)}) while the pass was running' if pass_ran_alone
                                 else 'the sandbox returned no result line for the pass')}
            out.setdefault('measures', {})['playtest'] = pt
        self._kept_shots = P.parse_shots(stdout) if playtest else {}
        return self._report(out)


def _review_journal():
    """The submission journal on the worker's pool (the one site_art's pictures use), or None when this process has no database pool: then the picture review makes no call."""
    import sys
    app = sys.modules.get('omni_prod.investor_app')
    pool = getattr(app, '_v28_pool', None)
    if pool is None:
        return None
    from ..providers.image_provider import PostgresSubmissionJournal
    return PostgresSubmissionJournal(pool)


def free_game_engine(gateway, *, build_id: str, executor_wrapper=None, max_repair_rounds: int = 3, probe=None, sandbox=None,
                     verification=None, photos: tuple = (), art_plan=None, owner: bool = False, nightly: bool | None = None,
                     picture_build_id: str | None = None) -> AutonomousProductEngine:
    """The engine of a free-form game build; the same shape as game_kit.builder.game_engine. A game with a sandbox and no verification chain
    RAISES: that is the road on which stages were silently skipped (bld_9f402362)."""
    from ..attempt_ledger import TaskTaggedGateway
    from ..intelligence.task_policy import GAME_PLAYTEST_TASK
    from .flag import phone_play_enabled, repo_chars
    phone_play = phone_play_enabled(owner)             # an unknown value raises here, before anything is paid for
    from .flag import buttons_enabled
    buttons = buttons_enabled(owner)                   # the same: an unknown value raises here
    state = FreeState(build_id=build_id, photos=photos, art_plan=art_plan, owner=owner, rejected_rounds=min(REJECTED_ROUNDS, max(1, int(max_repair_rounds))), picture_build_id=picture_build_id)
    executor = FreeProbeExecutor(probe, sandbox)
    executor.state = state
    state.reviewing = executor
    from ..brief_judge import mode as judge_mode
    executor.judging = judge_mode() == 'owner' and bool(owner) and nightly is False          # an unknown value raises here, before anything is paid for
    # nightly: the build's quote says the nightly self-test admitted it (stage_routing.quote_nightly_selftest). None = the caller did not say: no picture review (fail closed, S4 of the review of #900)
    if owner and nightly is False and gateway is not None:        # the owner's build only (OMNI_GAME_PLAYTEST=owner is read again where the pictures are taken): the one gateway the picture review may use
        executor.review_gateway = TaskTaggedGateway(gateway, GAME_PLAYTEST_TASK)
    if verification is None and sandbox is not None:
        raise ValueError('a game build needs its verification chain (verification=...): the probe alone leaves the other stages unrun')
    chain = verification(executor.attach) if verification is not None else executor
    engine = AutonomousProductEngine(
        architect=GameArchitect(state), generator=FreeGenerator(TaskTaggedGateway(gateway, 'codegen'), state),
        repairer=FreeRepairer(TaskTaggedGateway(gateway, 'repair'), state),
        executor=executor_wrapper(chain) if executor_wrapper else chain,
        max_repair_rounds=max_repair_rounds, repair_ceiling=max(3, max_repair_rounds))
    engine.no_progress_retries = 1
    engine.max_repo_chars = repo_chars(state.owner)
    engine.game_state = state
    engine.handles_uploaded_photos = art_plan is not None        # (only with generated art wired) the worker must not wrap this build in the website's "every photo is a visible <img>" acceptance (uploaded_assets)
    executor.core = engine
    kept_answer.install(engine)
    if owner and nightly is False and art_plan is not None:
        from .flag import drawn_return_enabled
        if drawn_return_enabled(owner):                 # an unknown value raises here, before anything is paid for
            from .drawn_return import install as install_drawn_return
            install_drawn_return(engine, gateway=gateway, stage=executor)
    if buttons and nightly is False:
        BT.install(engine, gateway=gateway, stage=executor)
    if phone_play:
        from .size_return import install as install_size_return
        install_size_return(engine, gateway=gateway, stage=executor)
    if executor.review_gateway is not None:
        from .flag import playtest_returns_enabled, playtest_returns_mode
        if playtest_returns_enabled(owner):             # an unknown value raises here, before anything is paid for
            from .picture_returns import install
            install(engine, gateway=gateway, stage=executor)
        elif playtest_returns_mode() != 'off':
            logging.getLogger(__name__).warning('GAME_PICTURE_RETURNS_NOT_INSTALLED build=%s: it needs OMNI_GAME_PLAYTEST=owner and OMNI_GAME_PLAYTEST_REVIEW=owner', build_id)
    return engine
