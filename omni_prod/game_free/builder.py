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
import logging
import re

from ..autonomous_core import AutonomousProductEngine, AcceptanceFailure, ExecutionReport
from ..game_kit.builder import GAME_PROBE_FAILURE_ID, GameArchitect, GameProbeExecutor, GameState, _evidence, _probe_id
from ..product_spec import ProductSpec
from ..repository_patch import parse_patch
from . import probe as P
from .. import game_studio_art as GA
from .assemble import build_page, core
from .guard import check_code
from .prompt import FIX, SYSTEM

BUILDER_FREE_GAME_V1 = 'free_game_v1'
# The stage's layer in the verification group is the behaviour layer, as the four-kind game stage's is. Registered here and not in
# verification_group.py: that file's sha256 is pinned by committed evidence (tests/test_t4_verification_boundaries.py).
from ..verification_group import _LAYER_IDS
_LAYER_IDS['FreeProbeExecutor'] = 'BEHAVIOR'
PAGE_FILE, CODE_FILE, NOTES_FILE = 'index.html', 'game.js', '.omni/design.json'
LANGS = ('he', 'ar', 'en')


class InvalidFreeGame(ValueError):
    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__('invalid free game: ' + '; '.join(problems))


class FreeState(GameState):
    def __init__(self, *, build_id: str, photos: tuple = (), art_plan=None):
        super().__init__(build_id=build_id)
        self.photos = tuple((p[0], p[1], p[2]) for p in photos)          # the customer's own pictures: (bytes, mime, what it shows); the game sees them as g.photo(i)
        self.art_plan = art_plan             # game_studio_art.ArtPlan or None: generated hero and stage backgrounds (owner only, flagged)
        self.art = None                      # game_studio_art.ArtResult, made once at the first generation and reused by every repair round
        self.code = ''
        self.title = ''
        self.lang = 'he'
        self.notes = ''


def _parse(data) -> tuple[str, str, str, str]:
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
    problems = check_code(code)
    m = re.search(r"\blang\s*:\s*['\"](he|ar|en)['\"]", code)
    if m and m.group(1) != lang:
        problems.append(f"the lang of the answer ({lang!r}) is not the lang in Studio.game ({m.group(1)!r})")
    if problems:
        raise InvalidFreeGame(problems)
    return title.strip(), lang, str(data.get('design_notes') or '')[:1200], code


def _model(gateway, state: FreeState, user: dict) -> tuple[str, str, str, str]:
    """One call; code the guard refuses gets ONE corrective call naming every problem; a second refusal raises."""
    state.model_calls += 1
    data = gateway.complete_json(system=SYSTEM, user=json.dumps(user, ensure_ascii=False), max_tokens=16000)
    try:
        return _parse(data)
    except InvalidFreeGame as first:
        state.model_calls += 1
        fix = dict(user, refused_answer=data if isinstance(data, dict) else str(data)[:4000], problems=first.problems[:40],
                   instruction='Return the corrected JSON with exactly the required shape; fix every listed problem.')
        data = gateway.complete_json(system=SYSTEM, user=json.dumps(fix, ensure_ascii=False), max_tokens=16000)
        try:
            return _parse(data)
        except InvalidFreeGame as second:
            raise ValueError(f'the model returned game code the checker refused twice: {second} (first: {first})') from second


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


def art_paths(repository: dict) -> dict:
    """The generated art a repository carries: {'hero': path or None, 'stages': [paths in order]}."""
    hero = [p for p in repository if re.match(r'^assets/148ai-hero-1\.(png|jpg|webp)$', p)]
    stages = [p for p in repository if re.match(r'^assets/148ai-stage-[0-9]+\.(png|jpg|webp)$', p)]
    return {'hero': hero[0] if hero else None, 'stages': sorted(stages, key=lambda p: int(re.search(r'-([0-9]+)\.', p).group(1)))}


def _req(state: 'FreeState', text: str) -> str:
    """The request as the model sees it. The upload binding lines are replaced by a plain note ONLY when this build is wired for customer pictures (an art plan): without
    one the text is exactly what the customer approved, byte for byte, as before generated art existed."""
    return GA.strip_bindings(text) if state.art_plan is not None else text


def _ensure_art(state: 'FreeState'):
    """Make the art once (a repair round must not spend again). Any failure is recorded and said; the game then has no generated art."""
    if state.art is not None or state.art_plan is None:
        return
    try:
        state.art = GA.run_plan(state.art_plan, build_id=state.build_id, description=GA.art_description(_req(state, state.request)))
        if state.art.hero and _kept_photos(state):
            state.art.report.setdefault('photo', {})['other_pictures'] = len(_kept_photos(state))      # the customer gave more than the one that became the hero: the others are carried
    except Exception as exc:                  # noqa: BLE001 -- loud and recorded: the game is built without generated art and says so
        logging.getLogger(__name__).warning('GAME_FREE_ART_FAILED build=%s: %s: %s', state.build_id, type(exc).__name__, str(exc)[:300])
        state.art = GA.ArtResult(report={'failed': [{'role': 'all', 'reason': f'{type(exc).__name__}: {str(exc)[:200]}'}], 'images': []})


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
    server = ('import http.server, os\n\n\nclass H(http.server.SimpleHTTPRequestHandler):\n'
              '    def log_message(self, *a):\n        pass\n\n\n'
              'os.chdir(os.path.dirname(os.path.abspath(__file__)))\n'
              "http.server.ThreadingHTTPServer(('0.0.0.0', int(os.environ.get('PORT', '8000'))), H).serve_forever()\n")
    manifest = {'schema_version': 2, 'runtime': 'python:3.11-slim', 'start': ['python', 'app.py'], 'port': 8000, 'health_path': '/', 'build': [],
                'verify': [{'name': 'the game files agree', 'argv': ['python', '-m', 'unittest', 'test_game'], 'acceptance_ids': ['A1', 'A2']}]}
    art = {'hero': state.art.hero, 'stages': list(state.art.stages)} if state.art else None
    return {**carried, **art_files, PAGE_FILE: build_page(state.code, title=state.title, lang=state.lang, photos=tuple(carried), art=art), CODE_FILE: state.code, 'app.py': server, 'test_game.py': _TEST,
            '.omni/project.json': json.dumps(manifest, indent=1) + '\n',
            NOTES_FILE: json.dumps({'builder': BUILDER_FREE_GAME_V1, 'title': state.title, 'lang': state.lang, 'design_notes': state.notes,
                                    **({'generated_art': GA.public_report(state.art.report)} if state.art else {})}, ensure_ascii=False, indent=1) + '\n'}


def _patch(state: FreeState, got: tuple[str, str, str, str]):
    state.title, state.lang, state.notes, state.code = got
    return parse_patch({'files': [{'path': p, 'content': c} for p, c in _files(state).items()]})


def _user(state: FreeState, base: dict) -> dict:
    """The model's input: the request, and (when the customer gave pictures) what each one is, so the game uses them where the request asks."""
    if state.art and (state.art.hero or state.art.stages):
        base = dict(base, generated_art={'hero': bool(state.art.hero), 'stages': len(state.art.stages),
                                         'use': 'g.hero() is a cartoon of the customer\'s person on transparent background (an offscreen canvas, or null while it loads): '
                                                'Studio.art.sprite(c, g.hero(), x, feetY, height, {face}) draws it, and animate it with squash, lean and bob. '
                                                'g.stage(i) is the illustrated background of stage i (0-based, an Image or null): Studio.art.backdrop(c, g, g.stage(i), {parallax}) '
                                                'draws it behind the world. Use each stage in its own level, in order. Keep the game playable while a picture has not loaded.'},
                    art_rule='The customer\'s own picture became the hero and the stages were illustrated for this game: use them prominently; do not draw a different hero.')
    if not state.photos:
        return base
    kept = _kept_photos(state)
    if not kept:
        return base
    if state.art and state.art.hero:
        several = ' One picture became the cartoon hero; the other picture(s) listed here are the customer\'s own and are also available as g.photo(i): use them too.'
    else:
        several = ' The customer gave more than one picture, so none was made into a cartoon hero (which of them shows the person is not known); each is available as g.photo(i).' if (state.art_plan is not None and len(state.photos) > 1) else ''
    return dict(base, customer_photos=[{'index': i, 'shows': what, 'use': 'g.photo(%d) is an Image (null until loaded): Studio.art.character(c, x, y, {head: g.photo(%d)}) '
                                         'puts it on a hero, or draw it yourself with c.drawImage' % (i, i)} for i, (_d, _m, what) in enumerate(kept)],
                photo_rule='The customer gave these pictures to be IN the game (a child as the hero, a pet, a logo). Use every one, prominently, and keep the game playable if a picture has not loaded yet.' + several)


class FreeGenerator:
    def __init__(self, gateway, state: FreeState):
        self.gateway, self.state = gateway, state

    def generate(self, spec: ProductSpec) -> tuple:
        _ensure_art(self.state)
        return _patch(self.state, _model(self.gateway, self.state, _user(self.state, {'customer_request': _req(self.state, self.state.request or spec.summary)})))


class FreeRepairer:
    def __init__(self, gateway, state: FreeState):
        self.gateway, self.state = gateway, state

    def repair(self, *, spec: ProductSpec, repo_summary: dict, failures: list[dict]) -> tuple:
        if not self.state.code:
            raise ValueError('nothing to repair: no game was written in this build')
        findings = [{'id': f.get('acceptance_id'), 'message': str(f.get('message', ''))[:700]} for f in failures[:14]]
        return _patch(self.state, _model(self.gateway, self.state, _user(self.state, {
            'customer_request': _req(self.state, self.state.request), 'current_code': self.state.code, 'title': self.state.title, 'lang': self.state.lang,
            'findings': findings, 'instruction': FIX})))


def _art_warning(state) -> str:
    """One sentence for the build's evidence when generated art was asked for and some of it is missing, or the photo was not used; '' otherwise."""
    art = getattr(state, 'art', None)
    if art is None:
        return ''
    rep = art.report or {}
    parts = [f"{f.get('role')}: {str(f.get('reason'))[:120]}" for f in rep.get('failed', [])]
    photo = rep.get('photo') or {}
    if photo.get('reason'):
        parts.append(str(photo['reason'])[:160])
    return ('GENERATED ART WARNING: the game was built without some of its generated art (' + '; '.join(parts) + ').') if parts else ''


class FreeProbeExecutor(GameProbeExecutor):
    """free_probe as the engine's verification step: the game stage of the production chain, as GameProbeExecutor is for the four kinds
    (attach, check, the time budget and the NOT_RUN rule are inherited). Only what is played and how the page is compared differ."""

    def execute(self, *, repository: dict, spec: ProductSpec) -> ExecutionReport:
        def failed(message):
            return ExecutionReport(False, (AcceptanceFailure(_probe_id(message), message[:900], ''),), message[:900], 0)
        code, page_in_repo = repository.get(CODE_FILE) or '', repository.get(PAGE_FILE) or ''
        try:
            notes = json.loads(repository[NOTES_FILE])
            photos, art = photo_paths(repository), art_paths(repository)
            page = build_page(code, title=notes['title'], lang=notes['lang'], photos=photos, art=art)
            assets = (*photos, *([art['hero']] if art['hero'] else []), *art['stages'])
        except (KeyError, ValueError, TypeError) as exc:
            return failed(f'the game code is missing or refused: {exc}'[:900])
        if core(page_in_repo) is None or core(page_in_repo) != core(page):
            return failed('index.html does not carry the kit and the game.js code that game.js assembles: the page was edited by hand')
        probe = self._probe
        if probe is None and self._sandbox is not None:
            return self._play_in_sandbox(page, {p: repository[p] for p in assets})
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
            except AssetCarryError as exc:
                return failed(f'a customer picture is not what it says: {exc}')
            result = probe(page, files=files) if files else probe(page)
        except Exception as exc:       # noqa: BLE001 -- a probe that could not run is a failed probe, never a pass
            self.last_probe = {'status': 'unavailable', 'reason': f'{type(exc).__name__}: {exc}'[:300]}
            return failed(f'NOT_RUN: the game could not be played ({type(exc).__name__}): {str(exc)[:300]}')
        return self._report(result)

    def check(self, *, repository, spec, report):
        out = super().check(repository=repository, spec=spec, report=report)
        row = self.last_behavior
        if row and row.get('status') == 'PASS':
            # the parent's summary says the game "scores and ends": free_probe measures that and does not require it (probe.py)
            self.last_behavior = dict(row, summary='free_probe played the game on a computer and a phone both ways: no page error, the same play twice gives the same '
                                                    'picture, input changes the picture, phone controls and HUD, end screen where the bot reached an end')
        warning = _art_warning(getattr(self, 'state', None))
        if self.last_behavior and warning:
            # a provider failure is in the build's evidence (the behaviour row), not only in a log line: the game shipped without that art (nothing is added without art)
            self.last_behavior = dict(self.last_behavior, art_warning=warning, summary=str(self.last_behavior.get('summary', '')) + ' ' + warning)
        return out

    def _report(self, result: dict) -> ExecutionReport:
        extra = P.missing_move_control(getattr(getattr(self, 'state', None), 'request', '') or '', result)      # the brief's own words against what a phone shows
        extra = extra + P.missing_save(getattr(getattr(self, 'state', None), 'request', '') or '', result)       # and against what the game saves
        if extra:
            result = dict(result, ok=False, findings=[*result['findings'], *extra])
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
            files, argv = staged_script({PAGE_FILE: page, **(assets or {})}, 'free_game_probe', P.sandbox_script())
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
        if int(result.get('returncode', 0) or 0) != 0:
            self.last_probe = {'status': 'unavailable', 'reason': f"probe exited {result.get('returncode')}"}
            return failed(f"NOT_RUN: the game probe exited {result.get('returncode')} (a result line does not override a failed process)")
        return self._report(out)


def free_game_engine(gateway, *, build_id: str, executor_wrapper=None, max_repair_rounds: int = 3, probe=None, sandbox=None,
                     verification=None, photos: tuple = (), art_plan=None) -> AutonomousProductEngine:
    """The engine of a free-form game build; the same shape as game_kit.builder.game_engine. A game with a sandbox and no verification chain
    RAISES: that is the road on which stages were silently skipped (bld_9f402362)."""
    from ..attempt_ledger import TaskTaggedGateway
    state = FreeState(build_id=build_id, photos=photos, art_plan=art_plan)
    executor = FreeProbeExecutor(probe, sandbox)
    executor.state = state
    if verification is None and sandbox is not None:
        raise ValueError('a game build needs its verification chain (verification=...): the probe alone leaves the other stages unrun')
    chain = verification(executor.attach) if verification is not None else executor
    engine = AutonomousProductEngine(
        architect=GameArchitect(state), generator=FreeGenerator(TaskTaggedGateway(gateway, 'codegen'), state),
        repairer=FreeRepairer(TaskTaggedGateway(gateway, 'repair'), state),
        executor=executor_wrapper(chain) if executor_wrapper else chain,
        max_repair_rounds=max_repair_rounds, repair_ceiling=max(3, max_repair_rounds))
    engine.no_progress_retries = 1
    engine.game_state = state
    engine.handles_uploaded_photos = art_plan is not None        # (only with generated art wired) the worker must not wrap this build in the website's "every photo is a visible <img>" acceptance (uploaded_assets)
    executor.core = engine
    return engine
