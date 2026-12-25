"""The builder `canvas_game_v1` (warehouse 134, plan S12.1): a game built on the SAME engine as every other product.

`AutonomousProductEngine` (omni_prod/autonomous_core.py) takes four agents. For a game they are these:

  GameArchitect   the spec, deterministically from the customer's request: no model call
  GameGenerator   ONE model call writes the game DEFINITION (schema 148ai.game/1; the model never writes engine code), the
                  definition is validated (an invalid one gets exactly one corrective call naming every problem; a second
                  invalid answer fails the build out loud), the art layer attaches images (art.py), and the repository is
                  the page the tested runtime assembles from it (assemble.build_html) plus a static server for the preview
  GameRepairer    the probe's findings go back to the model with the definition it wrote; the answer takes the same road
  GameProbeExecutor  game_probe (probe.py) plays the page in a real Chromium at a computer's and a phone's width. A page that
                  is not byte for byte what the assembler makes from its own definition fails ("the page was edited by
                  hand"). No browser on this machine reads NOT_RUN as a FAILURE: a game that was not played is not ready.

Nothing here is reached unless the output rollout lets `game` through (feature_flags.output_rollout) and the build's family is
`game`: worker_tasks.execute_live_build_job asks `is_game_build` before it chooses the engine.
"""
from __future__ import annotations

import json
import logging
import os
import re

from ..autonomous_core import AcceptanceFailure, AutonomousProductEngine, ExecutionReport
from ..game_serve import SERVER_APP
from ..output_continuation import customer_text
from ..product_spec import ProductSpec
from ..repository_patch import parse_patch
from . import art as ART
from .assemble import build_html
from .quality import DESIGN_BRIEF, design_findings, palette_findings
from .schema import InvalidGame, KINDS, SCHEMA, SCHEMA_V3, validate

_LOG = logging.getLogger(__name__)
BUILDER_CANVAS_GAME_V1 = 'canvas_game_v1'
ART_MODES = ('procedural', 'provider', 'owner')
DEFINITION_FILE, PAGE_FILE, ART_FILE = 'game.json', 'index.html', '.omni/art.json'
DESIGN_FILE = '.omni/design.json'       # only when the design contract (quality.py) is on: what it found and what is still open

_SYSTEM = (
    'You design a small 2D browser game as ONE JSON object. You never write code: a tested engine plays what you describe. '
    'Reply with only JSON of this shape: {"definition": {...}, "art_theme": "one line of English describing the look of the art"}. '
    f'"definition" has EXACTLY these keys, no others: schema ("{SCHEMA}"), kind (one of {list(KINDS)}), title (1-60 characters), '
    'lang ("he", "ar" or "en": the language of the customer\'s request), texts {start, win, lose, score} (each 1-120 characters, '
    'in that language), palette {bg, player, enemy, item, ground, text} (each "#rrggbb"), player {speed 1-10, jump 1-10, lives 1-5}, '
    'time_limit_s (10-300), sound (true or false), seed (a whole number 1-2147483647), levels. '
    'levels by kind: platformer = 1 to 10 of {"rows": [6-13 strings of the SAME width 16-200, using only the tiles . # o E ^ P F]}, all levels together at most 600 columns wide '
    '(# solid, o coin, E enemy, ^ spike, P the one start tile with ground under it, F the one flag tile; the bottom row has ground); '
    'shooter = exactly 1 of {"waves": [1-20 of {"count": 1-30, "speed": 1-6}]}, all waves together at most 200 enemies; '
    'match = exactly 1 of {"cols": 5-8, "rows": 5-8, "colors": 3-6, "moves": 5-50, "target": 30-5000}; '
    'runner = exactly 1 of {"length_s": 10-120 (not longer than time_limit_s), "obstacle_rate": 1-10, "coin_rate": 0-10}. '
    'Choose the kind that fits the request. Make it winnable by a simple player in the time limit. Every value is checked; '
    'a wrong value is refused, never repaired.')


def art_mode(env=None) -> str:
    """OMNI_GAME_ART: 'procedural' (default: deterministic art, no model, no spend), 'provider' (the image provider asked
    for each image, falling back per image) or 'owner' (provider art for the owner's account only, pricing.owner_account;
    every other account procedural, as with the default; the owner 2026-12-14). Any other value raises (CLAUDE.md
    section 3)."""
    raw = ((os.environ if env is None else env).get('OMNI_GAME_ART') or 'procedural').strip().lower()
    if raw not in ART_MODES:
        raise ValueError(f"OMNI_GAME_ART must be one of {list(ART_MODES)}, not {raw!r}")
    return raw


# The game's own unit test, shipped in its repository: the sandbox runs it as the manifest's verify command. It is a real test
# (unittest, which the sandbox counts: sandbox_build_and_tests reads "Ran N tests"), where a `python -c` json.load read as
# "no tests executed" the moment the game went through the production chain.
_TEST = '''import json
import re
import unittest


class TheGameFiles(unittest.TestCase):
    def setUp(self):
        with open('game.json', encoding='utf-8') as f:
            self.defn = json.load(f)
        with open('index.html', encoding='utf-8') as f:
            self.page = f.read()

    def test_the_definition_has_its_schema_kind_title_and_levels(self):
        for key in ('schema', 'kind', 'title', 'levels'):
            self.assertIn(key, self.defn)
        self.assertTrue(self.defn['levels'])

    def test_the_page_carries_the_definition_it_plays(self):
        m = re.search(r'<script id="game-def" type="application/json">(.*?)</script>', self.page, re.S)
        self.assertIsNotNone(m, 'the page has no game definition')
        embedded = json.loads(m.group(1))
        for key in ('kind', 'title', 'levels'):
            self.assertEqual(embedded[key], self.defn[key])

    def test_the_page_has_its_canvas(self):
        self.assertIn('<canvas id="game"', self.page)


if __name__ == '__main__':
    unittest.main()
'''


def _files(definition: dict, images: dict, report: ART.ArtReport, design: dict | None = None) -> dict[str, str]:
    from ..repository_assets import envelope
    html = build_html(definition)
    server = SERVER_APP
    manifest = {'schema_version': 2, 'runtime': 'python:3.11-slim', 'start': ['python', 'app.py'], 'port': 8000,
                'health_path': '/', 'build': [],
                'verify': [{'name': 'the game files agree', 'argv': ['python', '-m', 'unittest', 'test_game'],
                            'acceptance_ids': ['A1', 'A2']}]}
    carried = {path: envelope(data, mime) for path, (data, mime) in images.items()}     # an image is a file, as every image is
    return {**carried, PAGE_FILE: html, DEFINITION_FILE: json.dumps(definition, ensure_ascii=False, indent=1) + '\n', 'app.py': server, 'test_game.py': _TEST,
            '.omni/project.json': json.dumps(manifest, indent=1) + '\n',
            ART_FILE: json.dumps(report.to_dict(), indent=1) + '\n',
            **({DESIGN_FILE: json.dumps(design, ensure_ascii=False, indent=1) + '\n'} if design is not None else {})}


class GameState:
    """What the generator and the repairer share across rounds of one build."""
    def __init__(self, *, build_id: str, art_source=None, quality: bool = False):
        self.build_id, self.art_source = build_id, art_source
        self.quality = quality                       # the design contract (quality.py) holds this game: the owner's, flag on
        self.design_found: list[str] = []            # what the contract found in the model's answer to the last call
        self.design_open: list[str] = []             # what it still found in the answer that was taken
        self.request = ''
        self.request_cut: dict | None = None        # the CUSTOMER_TEXT_CUT note when the spec summary was cut
        self.definition: dict | None = None          # the model's version 1 definition
        self.theme = ''
        self.art_report: ART.ArtReport | None = None
        self.model_calls = 0
        self.crew = None              # the design crew's brief (site_content/crew_game.GameCrew), set only when it is on


# What the probe's solver can PROVE inside its 45 s wall-clock cap, measured in a real Chromium on a loaded 4-core machine (review
# of #653, S2; the table is in docs/plans/ENTERPRISE_MEDIA_PLAN_S9_S16.md S12.9). The engine's schema allows more (10 platformer
# levels of 200 columns, shooter waves of speed 10); the builder asks the model for what the solver can prove and refuses the rest
# as a problem the model is told, so a customer's game is not failed for a size or a difficulty the probe cannot search.
# The schema itself is unchanged: a hand-made definition of any size the schema allows still plays.
PLATFORMER_MAX_COLS = 600       # all levels together: ten levels of 60 won in 9.4 s (1,357,000 steps), two of 200 in 12.5 s
SHOOTER_MAX_SPEED = 6           # speed 8 and 10 with 20 or 30 enemies a wave: every path of the search ended in wave 1
SHOOTER_MAX_ENEMIES = 200       # 10 waves of 15 won (1.1 M steps, 3.6 s), 20 of 10 won (1.7 M, 3.5 s); 20 of 30 (600): wave 5 of 20


def builder_validate(defn) -> dict:
    """validate(), and the builder's own door.
      - The rider kind (schema 148ai.game/3, G4a) is played and proven by the probe but is not a kind the model is asked for
        (the prompt names four), and the builder does not take it until G4b opens it.
      - A game bigger or harder than the solver can prove inside its wall-clock cap is refused (the three limits above).
    Each is a problem the model is told, never a build."""
    if isinstance(defn, dict) and (defn.get('schema') == SCHEMA_V3 or defn.get('kind') == 'rider'):
        raise InvalidGame([f'the builder does not take schema {SCHEMA_V3} or the rider kind yet (game plan G4b opens it): '
                           f'use schema {SCHEMA} and one of the kinds {list(KINDS)}'])
    validate(defn)
    problems = []
    if defn['kind'] == 'platformer':
        cols = sum(len(lv['rows'][0]) for lv in defn['levels'])
        if cols > PLATFORMER_MAX_COLS:
            problems.append(f'the levels are {cols} columns wide together; at most {PLATFORMER_MAX_COLS} (fewer or narrower levels) '
                            f'so that the game can be proven winnable')
    if defn['kind'] == 'shooter':
        waves = defn['levels'][0]['waves']
        fast = max(w['speed'] for w in waves)
        total = sum(w['count'] for w in waves)
        if fast > SHOOTER_MAX_SPEED:
            problems.append(f'a wave has speed {fast}; at most {SHOOTER_MAX_SPEED} so that the game can be proven winnable')
        if total > SHOOTER_MAX_ENEMIES:
            problems.append(f'the waves hold {total} enemies together; at most {SHOOTER_MAX_ENEMIES} so that the game can be proven winnable')
    if problems:
        raise InvalidGame(problems)
    return defn


def _parse(data) -> tuple[dict, str]:
    if not isinstance(data, dict) or not isinstance(data.get('definition'), dict):
        raise InvalidGame(['the answer must be {"definition": {...}, "art_theme": "..."}'])
    return data['definition'], str(data.get('art_theme') or '')[:200]


def _checked(data, state: GameState) -> tuple[dict, str]:
    """The answer's definition, valid, and -- with the design crew on -- holding its brief (crew_game.GameCrew.check)."""
    defn, theme, problems = _hard(data, state)
    if problems:
        raise InvalidGame(problems)
    return defn, theme


def _hard(data, state: GameState) -> tuple[dict | None, str, list[str]]:
    """(definition, theme, problems): the schema problems and, with the design crew on, its drifts. [] = the answer can be taken."""
    try:
        defn, theme = _parse(data)
    except InvalidGame as bad:
        return None, '', list(bad.problems)
    problems: list[str] = []
    try:
        builder_validate(defn)
    except InvalidGame as bad:
        problems.extend(bad.problems)
    if state.crew is not None:
        # a drift is reported even when the schema is also invalid, so that ONE corrective call names both
        problems.extend(state.crew.check(defn, theme))
    return defn, theme, problems


def _definition_from_model(gateway, state: GameState, user: dict) -> tuple[dict, str]:
    """One call; an invalid answer gets ONE corrective call that names every problem; a second invalid answer raises.
    With the design crew on, every call carries its brief and a definition that drifts from it is invalid.
    With the design contract on (state.quality, OMNI_GAME_QUALITY), the brief is added to the system prompt and a VALID answer
    that fails the contract (quality.design_findings) gets the same one corrective call, with the findings as its problems;
    when the crew check fails too, the crew's problems and the findings go in that same single call.
    A contract finding never fails a build: what is still found in the answer taken is kept in state.design_open and in the
    repository (.omni/design.json), said out loud. When the corrective answer is invalid but the first answer was valid (and
    held the crew's brief), the first answer is taken, as it is with the contract off. With a crew the customer's brief owns the
    palette: the colour findings are kept as open findings and are not sent to the model (they would contradict the crew's
    check). A schema problem in both answers still raises as it always did."""
    if state.crew is not None:
        user = state.crew.payload(user)
    system = _SYSTEM + (DESIGN_BRIEF if state.quality else '')
    state.model_calls += 1
    data = gateway.complete_json(system=system, user=json.dumps(user, ensure_ascii=False), max_tokens=8000)
    state.design_found = []

    def look(data):
        """(defn, theme, hard, found, advisory): found goes to the model, advisory (the crew-owned palette) is only recorded."""
        defn, theme, hard = _hard(data, state)
        if not state.quality or defn is None:
            return defn, theme, hard, [], []
        try:
            builder_validate(defn)               # the contract reads a valid definition only
        except InvalidGame:
            return defn, theme, hard, [], []
        crewed = state.crew is not None
        return (defn, theme, hard, design_findings(defn, theme, palette=not crewed),
                palette_findings(defn) if crewed else [])

    def open_(found, advisory, why=''):
        state.design_open = found + advisory
        if state.design_open:
            _LOG.warning('GAME_DESIGN_OPEN build=%s: the contract still finds %d problem(s)%s: %s',
                         state.build_id, len(state.design_open), why, '; '.join(state.design_open)[:600])

    defn, theme, hard, found, advisory = look(data)
    state.design_found = found
    if not hard and not found:
        open_([], advisory, ' (the brief owns the palette)')
        return defn, theme
    first = (defn, theme, found, advisory) if not hard else None       # a first answer that can be taken as it is
    state.model_calls += 1
    fix = dict(user, invalid_definition=data, problems=(hard + found)[:40],
               instruction='Return the corrected JSON with exactly the required shape; fix every listed problem.')
    data = gateway.complete_json(system=system, user=json.dumps(fix, ensure_ascii=False), max_tokens=8000)
    defn2, theme2, hard2, found2, advisory2 = look(data)
    if not hard2:
        open_(found2, advisory2, ' after the corrective call')
        return defn2, theme2
    if first is not None:                          # the first answer was valid: a contract finding never fails a build
        defn, theme, found, advisory = first
        _LOG.warning('GAME_DESIGN_KEPT_FIRST build=%s: the corrective answer was invalid (%s); the first, valid answer is taken',
                     state.build_id, '; '.join(hard2)[:300])
        open_(found, advisory, ' in the first answer, which is taken')
        return defn, theme
    raise ValueError(f'the model returned an invalid game definition twice: {InvalidGame(hard2)} (first: {InvalidGame(hard)})')


def _patch(state: GameState, defn: dict, theme: str):
    full, images, report = ART.attach(defn, source=state.art_source, theme=theme)
    state.definition, state.theme, state.art_report = defn, theme, report
    design = None
    if state.quality:
        full = validate({**full, 'polish': True})        # the runtime's legible HUD and the runner's own art (runtime.js, DEF.polish)
        design = {'contract': 'omni_prod/game_kit/quality.py', 'found_in_first_answer': state.design_found,
                  'still_open_in_the_game': state.design_open}
    return parse_patch({'files': [{'path': p, 'content': c} for p, c in _files(full, images, report, design).items()]})


class GameArchitect:
    def __init__(self, state: GameState):
        self.state = state

    def create_spec(self, prompt: str, **_ignored) -> ProductSpec:
        if not prompt.strip():
            raise ValueError('prompt cannot be empty')
        self.state.request = prompt.strip()
        title = ' '.join(prompt.split())[:60]
        # The customer's request is in the spec ONCE, as its summary (review of #639, F4: R1 carried a second full copy
        # of it, up to 60,000 characters twice in every stored spec and checkpoint). A request over the ceiling is cut
        # loudly (CUSTOMER_TEXT_CUT) and the note is kept on the state for the evidence.
        summary, self.state.request_cut = customer_text(prompt.strip(), where='game_kit.spec.summary')
        return ProductSpec.from_dict({
            'title': title, 'summary': summary, 'stack': ['html', 'canvas', 'javascript'],
            'requirements': [
                {'id': 'R1', 'text': "A 2D game the customer plays in the browser: the game the customer's request (the "
                                     'summary) describes', 'kind': 'functional'},
                {'id': 'R2', 'text': 'It is playable on a phone with on-screen buttons and on a computer with the keyboard', 'kind': 'quality'}],
            'acceptance': [
                {'id': 'A1', 'requirement_id': 'R1', 'text': 'game_probe plays it: it starts, answers input, scores and ends with its end screen'},
                {'id': 'A2', 'requirement_id': 'R2', 'text': 'at phone width every control is on screen and at least 44 px'}]})


class GameGenerator:
    def __init__(self, gateway, state: GameState):
        self.gateway, self.state = gateway, state

    def generate(self, spec: ProductSpec) -> tuple:
        defn, theme = _definition_from_model(self.gateway, self.state, {'customer_request': self.state.request or spec.summary})
        return _patch(self.state, defn, theme)


def resume_request(engine, prompt: str) -> None:
    """A game that continues from its checkpoint skips the architect, which is where the request is kept for the checks that read it (a joystick,
    a save) and for the picture reviewer. The same words again; anything that is not a game is left alone."""
    state = vars(getattr(engine, 'core', engine)).get('game_state')
    if state is not None:
        state.request = prompt.strip()


class GameRepairer:
    def __init__(self, gateway, state: GameState):
        self.gateway, self.state = gateway, state

    def restore(self, repository: dict) -> None:
        """A build that continues: the model's own definition (version 1) read back from the stored version. Its theme is not stored, so with an art source
        the pictures already made are read by their keys, whatever words asked for them (ProviderImageSource.reuse_stored): none is paid for twice."""
        if self.state.definition is not None:
            return
        try:
            full = json.loads(repository[DEFINITION_FILE])
            self.state.definition = builder_validate({**{k: v for k, v in full.items() if k not in ('art', 'polish')}, 'schema': SCHEMA})
        except (KeyError, TypeError, ValueError, AttributeError) as exc:      # InvalidGame is a ValueError
            _LOG.warning('GAME_STATE_NOT_RESTORED build=%s: %s: %s', self.state.build_id, type(exc).__name__, str(exc)[:300])
            return
        if self.state.art_source is not None:
            self.state.art_source.reuse_stored = True

    def can_repair(self) -> bool:
        """False when there is no definition to repair: a build that continues, from a version whose definition could not be read back (restore)."""
        return self.state.definition is not None

    def repair(self, *, spec: ProductSpec, repo_summary: dict, failures: list[dict]) -> tuple:
        if self.state.definition is None:
            raise ValueError('nothing to repair: no game was generated in this build')
        findings = [{'id': f.get('acceptance_id'), 'message': str(f.get('message', ''))[:600]} for f in failures[:12]]
        defn, theme = _definition_from_model(self.gateway, self.state, {
            'customer_request': self.state.request, 'current_definition': self.state.definition, 'probe_findings': findings,
            'instruction': 'The game was played by a probe and failed as listed. Return the whole corrected definition.'})
        # With an art source the stored theme is kept: it is the style anchor of every paid image prompt, the prompt is part of
        # the request hash, and a new theme made every role's idempotency key 'reused for a different request', so a repair
        # round dropped all the paid art to procedural (review of #751, S1). Procedural art keeps main's behaviour.
        if self.state.art_source is not None:
            theme = self.state.theme or theme      # '' only after restore(): the stored version does not name its theme
        return _patch(self.state, defn, theme or self.state.theme)


# What game_probe's failures are called. It is the BEHAVIOR check of a game (it plays the page where a site's plan calls it), so the
# release policy reads it as the behaviour stage and the repair loop ranks it as one. It used to say A1 / A2 (the spec's own
# criteria): the policy then read every id outside the post-test stages as a failed unit-test run, and a game whose tests passed
# was reported FAIL on the tests row (review of #646, S-A).
from ..behavior_acceptance import BEHAVIOR_FAILURE_ID as GAME_PROBE_FAILURE_ID
from ..verification_verdict import UNVERIFIED as _UNVERIFIED
GAME_PROBE_UNVERIFIED_ID = f'{GAME_PROBE_FAILURE_ID}_{_UNVERIFIED}'     # a play that did not happen (NOT_RUN): the site's own id for it


def _probe_id(message: str) -> str:
    return GAME_PROBE_UNVERIFIED_ID if message.startswith('NOT_RUN') else GAME_PROBE_FAILURE_ID
# The platform's own transforms add to the page (a share meta, the brand part); what must be exactly the engine's is the
# definition the page plays and the tested runtime that plays it.
_CORE = re.compile(r'<script id="game-def" type="application/json">.*?</script>\n<script>.*?</script>', re.S)


def _core(page: str) -> str | None:
    m = _CORE.search(page)
    return m.group(0) if m else None


EVIDENCE_CHARS = 8000          # the longest build log a probe report may have; past it the report says it was cut


def _evidence(key: str | None, payload) -> str:
    """The probe's result as the build log, as JSON that always parses. Never cut silently (review of #653, N3: the log was
    cut at 3000 characters and a solver report of several levels lost its tail). Over the bound the solver's levels are
    summarised one line each, and if that is still too long the log is the head of the full text with `truncated` and
    `full_chars` saying so."""
    text = json.dumps({key: payload} if key else payload, ensure_ascii=False)
    if len(text) <= EVIDENCE_CHARS:
        return text
    if key and isinstance(payload, dict):
        slim = {}
        for where, m in payload.items():
            slim[where] = m
            if isinstance(m, dict) and isinstance(m.get('solver'), dict):
                sv = dict(m['solver'])
                sv['levels'] = [{k: lv.get(k) for k in ('level', 'won_by_solver', 'steps', 'furthest', 'idle_wins', 'loss_reachable',
                                                       'budget_exhausted', 'wall_capped') if k in lv} for lv in sv.get('levels', ())]
                slim[where] = dict(m, solver=sv)
        slim['truncated'] = {'full_chars': len(text), 'what': 'solver levels summarised'}
        text2 = json.dumps({key: slim}, ensure_ascii=False)
        if len(text2) <= EVIDENCE_CHARS:
            return text2
    keep = EVIDENCE_CHARS - 300
    while True:          # the head is JSON-escaped (every quote costs two characters): shrink it until the whole line fits
        out = json.dumps({'truncated': True, 'full_chars': len(text), 'head': text[:keep]}, ensure_ascii=False)
        if len(out) <= EVIDENCE_CHARS or keep <= 0:
            return out
        keep -= max(50, len(out) - EVIDENCE_CHARS)


BROWSER_PROBE_SECONDS = 150    # one sandbox attempt's limit: the browser profile in sandbox_service (a test pins the two together)


def _behavior_row(played: ExecutionReport, last_probe: dict | None) -> dict:
    """The game's behavioural verdict, said in the words of the release policy (behavior_acceptance.last): game_probe
    starts the game, answers input, scores and ends it, which is what a game's acceptance is. A play that could not run
    is NOT_RUN, never PASS."""
    if played.passed:
        return {'status': 'PASS', 'summary': 'game_probe played the game: it starts, answers input, scores and ends', 'source': 'game_probe'}
    not_run = bool(last_probe and last_probe.get('status') == 'unavailable') or any(
        f.message.startswith('NOT_RUN') for f in played.failures)
    first = played.failures[0].message if played.failures else ''
    return {'status': 'NOT_RUN' if not_run else 'FAIL', 'summary': first[:300], 'source': 'game_probe'}


class GameProbeExecutor:
    """game_probe as the engine's verification step. Where it plays the page, in this order:
      `probe`    probe.probe_html, injectable only for a test that must not start a browser; production never passes one;
      `sandbox`  the worker's sandbox runner (RemoteSandboxRepositoryExecutor): the probe's own source runs in the BROWSER
                 profile, the road the site's BrowserFlowExecutor takes (no network, read-only source, caps dropped), because
                 the worker host has no browser of its own;
      neither    a Chromium on this machine (a developer's, or CI's browser job); none at all is NOT_RUN, a failure."""

    def __init__(self, probe=None, sandbox=None):
        self._probe = probe
        self._sandbox = sandbox
        self._inner = None             # the stage before this one, once attach() put it in a chain
        self.last_probe: dict | None = None
        self.last_behavior: dict | None = None     # one NEW dict per play: the release policy's behavioural row (RoundEvidence compares identity)
        self.core = None      # the engine, set by game_engine: build_control installs out_of_time / time_left on it (as click_flow)

    def __getattr__(self, item):
        inner = self.__dict__.get('_inner')
        if item.startswith('__') or inner is None:
            raise AttributeError(item)
        return getattr(inner, item)                 # `_run`, the threshold's attributes: as every stage of the chain

    def attach(self, inner):
        """Make this the game's stage of the production verification chain (investor_app._verification_executor): `inner` is
        the stage before it, so the chain walkers (find_in_chain) and attribute lookups pass through as for every stage."""
        self._inner = inner
        return self

    def check(self, *, repository, spec, report):
        """This stage's own check on a report in which the threshold passed (VerificationGroup runs it directly)."""
        played = self.execute(repository=repository, spec=spec)
        self.last_behavior = _behavior_row(played, self.last_probe)
        if not played.passed:
            return ExecutionReport(False, played.failures, played.build_log, tests_executed=getattr(report, 'tests_executed', None))
        return report

    def _no_time_for_a_probe(self) -> str:
        """Why a sandbox probe attempt must not start now, or '' when it may. One attempt runs up to the browser profile's
        timeout (sandbox_service, 150 s); the hard stop ends a build whatever it is doing (click_flow.check asks the same)."""
        out_of_time = getattr(self.core, 'out_of_time', None)
        if callable(out_of_time) and out_of_time():
            return "the build's time budget is used up"
        time_left = getattr(self.core, 'time_left', None)
        need = BROWSER_PROBE_SECONDS
        if callable(time_left) and time_left() < need:
            return f'less than {need} s remain before the build\'s hard stop'
        return ''

    def execute(self, *, repository: dict, spec: ProductSpec) -> ExecutionReport:
        def failed(aid, message, evidence=''):
            return ExecutionReport(False, (AcceptanceFailure(_probe_id(message), message, evidence[:2000]),), message, 0)
        try:
            defn = json.loads(repository[DEFINITION_FILE])
            builder_validate(defn)
            page = build_html(defn)
        except (KeyError, ValueError) as exc:        # json errors and InvalidGame are ValueErrors
            return failed(GAME_PROBE_FAILURE_ID, f'the game definition is missing or invalid: {exc}'[:900])
        if _core(repository.get(PAGE_FILE) or '') != _core(page):
            return failed(GAME_PROBE_FAILURE_ID, 'index.html does not carry the definition and the runtime that game.json assembles: the page was edited by hand')
        from ..repository_assets import AssetCarryError, decode
        try:
            images = {path: decode(path, repository[path]) for path in (defn.get('art') or {}).values()}
        except KeyError as exc:
            return failed(GAME_PROBE_FAILURE_ID, f'the game names an image that is not in the repository: {exc}')
        except AssetCarryError as exc:
            return failed(GAME_PROBE_FAILURE_ID, f'a game image is not what it says: {exc}')
        probe = self._probe
        if probe is None and self._sandbox is not None:
            return self._play_in_sandbox(defn, page, repository)
        if probe is None:
            try:
                from .probe import probe_html as probe
                import playwright  # noqa: F401
            except ImportError:
                self.last_probe = {'status': 'unavailable', 'reason': 'no browser on this machine'}
                return failed(GAME_PROBE_FAILURE_ID, 'NOT_RUN: this machine has no browser to play the game in; a game that was not played is not ready')
        try:
            result = probe(page, defn, files=images)
        except Exception as exc:       # noqa: BLE001 -- a probe that could not run is a failed probe, never a pass
            self.last_probe = {'status': 'unavailable', 'reason': f'{type(exc).__name__}: {exc}'[:300]}
            return failed(GAME_PROBE_FAILURE_ID, f'NOT_RUN: the game could not be played ({type(exc).__name__}): {str(exc)[:300]}')
        self.last_probe = {'status': 'passed' if result['ok'] else 'failed', 'findings': result['findings'],
                           'measures': result.get('measures')}     # in the chain the round's report is the threshold's: the play is read here
        if result['ok']:
            return ExecutionReport(True, (), _evidence('game_probe', result['measures']), 1)
        failures = tuple(AcceptanceFailure(GAME_PROBE_FAILURE_ID, f"{f['kind']} ({f['where']}): {f['message']}")
                         for f in result['findings'])
        return ExecutionReport(False, failures, _evidence(None, result['findings']), 1)

    def _play_in_sandbox(self, defn: dict, page: str, repository: dict) -> ExecutionReport:
        """The same probe code, run by the sandbox runner in the browser image. Only the game goes in: the assembled page, its
        definition and its images. No result after PROBE_ATTEMPTS is NOT_RUN (a failure, never a pass), as on the site path."""
        import time
        from ..browser_probe import BROWSER_PROFILE, PROBE_ATTEMPTS, RETRY_PAUSE_SECONDS, describe_exit, probe_tail
        from ..sandbox_script import staged_script
        from . import probe as P

        def failed(message):
            return ExecutionReport(False, (AcceptanceFailure(_probe_id(message), message[:900], ''),), message[:900], 0)
        staged = {PAGE_FILE: page, DEFINITION_FILE: json.dumps(defn, ensure_ascii=False)}
        staged.update({path: repository[path] for path in (defn.get('art') or {}).values()})
        try:
            files, argv = staged_script(staged, 'game_probe', P.sandbox_script())
            result, out, notes = {}, None, []
            for attempt in range(1, PROBE_ATTEMPTS + 1):
                why = self._no_time_for_a_probe()
                if why:
                    notes.append(f'attempt {attempt}/{PROBE_ATTEMPTS} not started: {why}')
                    break
                result = self._sandbox._run(files, argv, 'game-probe', profile=BROWSER_PROFILE)
                out = P.parse_result(str(result.get('stdout', '')))
                if out is not None:
                    break
                notes.append(f"attempt {attempt}/{PROBE_ATTEMPTS}: no result ({describe_exit(result.get('returncode'))}); {probe_tail(result, 600)}")
                if attempt < PROBE_ATTEMPTS:
                    time.sleep(attempt * RETRY_PAUSE_SECONDS)
        except Exception as exc:       # noqa: BLE001 -- a sandbox probe that could not run fails the game (NOT_RUN), never passes it
            from ..verification_verdict import reraise_control
            reraise_control(exc)       # cancel / ledger / budget stop the build, as on the site path
            self.last_probe = {'status': 'unavailable', 'reason': f'{type(exc).__name__}: {exc}'[:300]}
            return failed(f'NOT_RUN: the game could not be played in the browser sandbox ({type(exc).__name__}): {str(exc)[:300]}')
        if out is None:
            self.last_probe = {'status': 'unavailable', 'reason': 'probe produced no result', 'attempts': PROBE_ATTEMPTS}
            return failed('NOT_RUN: the browser sandbox returned no result for the game (' + '; '.join(notes)[-700:] + ')')
        if int(result.get('returncode', 0) or 0) != 0:
            self.last_probe = {'status': 'unavailable', 'reason': f"probe exited {result.get('returncode')}"}
            return failed(f"NOT_RUN: the game probe exited {result.get('returncode')} (a result line does not override a failed process)")
        self.last_probe = {'status': 'passed' if out['ok'] else 'failed', 'findings': out['findings'], 'measures': out.get('measures')}
        if out['ok']:
            return ExecutionReport(True, (), _evidence('game_probe', out['measures']), 1)
        failures = tuple(AcceptanceFailure(GAME_PROBE_FAILURE_ID, f"{f.get('kind')} ({f.get('where')}): {f.get('message')}")
                         for f in out['findings'])
        return ExecutionReport(False, failures, _evidence(None, out['findings']), 1)


def game_engine(gateway, *, build_id: str, executor_wrapper=None, art_source=None, max_repair_rounds: int = 3,
                probe=None, sandbox=None, verification=None, quality: bool = False) -> AutonomousProductEngine:
    """The engine of a game build. `gateway` is the build's own routed gateway (the build's budget and ledger apply).
    `sandbox` is the worker's sandbox runner; the game is then played in its browser profile (GameProbeExecutor).
    `verification` is the production verification chain (investor_app._verification_executor) as a function of the game_probe
    stage: consistency, dependencies, sandbox build and verify, the preview start, game_probe and the visual check run together
    in one group, so a stage that cannot run is named in the report (NOT_RUN), never left out. A game with a sandbox and no
    chain RAISES: that is the road on which the stages were silently skipped (bld_9f402362)."""
    from ..attempt_ledger import TaskTaggedGateway
    state = GameState(build_id=build_id, art_source=art_source, quality=quality)
    executor = GameProbeExecutor(probe, sandbox)       # the game_probe stage
    if verification is None and sandbox is not None:
        raise ValueError('a game build needs its verification chain (verification=...): game_probe alone leaves the consistency, '
                         'dependency, sandbox, preview and visual checks unrun')
    chain = verification(executor.attach) if verification is not None else executor
    engine = AutonomousProductEngine(
        architect=GameArchitect(state), generator=GameGenerator(TaskTaggedGateway(gateway, 'codegen'), state),
        repairer=GameRepairer(TaskTaggedGateway(gateway, 'repair'), state),
        executor=executor_wrapper(chain) if executor_wrapper else chain,
        max_repair_rounds=max_repair_rounds, repair_ceiling=max(3, max_repair_rounds))
    engine.no_progress_retries = 1
    engine.game_state = state
    executor.core = engine
    return engine


def is_game_build(request: dict) -> bool:
    """True when a build request's approved contract says the product is a game (the worker's engine choice).

    The key is `output_family`, NOT `product_family`: the m5 contract's `product_family` is the WEB infrastructure profile
    (product_architect: `profile.key`, always self_contained_web_v1 or managed_web_saas_v1), so a game never says `game`
    there. `output_family` is read from the approved prompt's own block (families.read_output_type) when the contract is
    compiled, and build admission refuses a contract whose output_family is not the family the approved brief classifies
    to (investor_app._require_output_family)."""
    return ((request or {}).get('build_contract') or {}).get('output_family') == 'game'
