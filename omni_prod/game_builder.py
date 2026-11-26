"""canvas_game_v1: the builder of a 2D browser game (warehouse 134, released by the owner 2026-11-23).

The model never writes engine code. It writes ONE game definition (omni_prod/game_kit/schema, `148ai.game/1`) for the
approved game brief; the definition is checked against the kit's schema BEFORE anything runs, assembled with the
tested runtime into one page (game_kit.assemble), and played by game_probe in a real Chromium at a computer's and a
phone's width (game_kit.probe). Only a page that passes is a build that may be shown:

  definition rejected   the model's definition is not a valid game, or not the game the customer approved (another
                        kind, another language): refused out loud with every problem, never repaired here, never
                        defaulted. The model is told the problems and may answer again GAME_CORRECTIONS times; each
                        answer and each rejection is kept in the evidence. None valid: the build fails
                        (`game_definition_invalid`) and nothing is assembled or played.
  probe failed          the page did not play (blank canvas, keys or taps ignored, no on-screen buttons on a phone, no
                        score, no end, a page error, too slow): the build fails (`game_probe_failed`) and is not shown.
  probe not run         the browser could not be started here: the build fails (`game_probe_not_run`); a check that
                        did not run is never a pass.

Every failure carries the probe's findings as `game-probe:<kind>` checks, which omni_prod/gate_words says to the
customer in plain words with the next action (warehouse 132).
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from .game_kit import InvalidGame, build_html, validate
from .game_kit.schema import KINDS, SCHEMA

BUILDER = 'canvas_game_v1'
GAME_BRIEF_MARKER = '--- Approved game brief (148ai.game-brief/1) ---'
GAME_CORRECTIONS = 1                 # corrective calls after a rejected definition (the profile's repair_rounds_max)
MAX_DEFINITION_TOKENS = 6000
DEFINITION_CHECK = 'game-definition'
PROBE_CHECK = 'game-probe'
PROBE_NOT_RUN = 'game-probe-not-run'
_BRIEF_KEYS = ('kind', 'win', 'audience', 'lang', 'request')
_AUDIENCES = ('kids', 'family', 'adults')


class ProbeNotRun(RuntimeError):
    """The browser that plays the game could not be started: the game was not checked."""


class AdmissionRefused(RuntimeError):
    """An approved game's build was not admitted (no credits left, not in the plan, no build backend): nothing was
    reserved or queued. `code` is the same code a site's admission answers with."""

    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


def is_game_request(prompt: str | None) -> bool:
    return (prompt or '').startswith(GAME_BRIEF_MARKER)


def request_text(brief) -> str:
    """The build request of an approved game brief (discovery.is_game): the marker line and the brief as JSON. The
    customer's own words go in as data; the builder reads them back with parse_request."""
    from .discovery import is_game
    if not is_game(brief):
        raise ValueError('not a game brief')
    v = brief.values()
    data = {'kind': v.get('game_play'), 'win': v.get('game_win'), 'audience': v.get('game_audience'),
            'lang': v.get('game_lang'), 'request': brief.prompt}
    parse_request(GAME_BRIEF_MARKER + '\n' + json.dumps(data, ensure_ascii=False))     # never a request we cannot read
    return GAME_BRIEF_MARKER + '\n' + json.dumps(data, ensure_ascii=False, sort_keys=True)


def parse_request(prompt: str) -> dict:
    """The game brief of a build request. A request that is not a whole, known game brief raises: nothing defaulted."""
    if not is_game_request(prompt):
        raise ValueError('not a game build request')
    body = prompt.split(GAME_BRIEF_MARKER, 1)[1].strip()
    try:
        data = json.loads(body)
    except json.JSONDecodeError as exc:
        raise ValueError(f'the game brief is not JSON: {exc}') from exc
    if not isinstance(data, dict) or set(data) != set(_BRIEF_KEYS):
        raise ValueError(f'the game brief must have exactly {list(_BRIEF_KEYS)}')
    if data['kind'] not in KINDS:
        raise ValueError(f'the game brief names no kind of game the kit builds: {data["kind"]!r}')
    if data['audience'] not in _AUDIENCES:
        raise ValueError(f'the game brief names no known audience: {data["audience"]!r}')
    if data['lang'] not in ('he', 'ar', 'en'):
        raise ValueError(f'the game brief names no known language: {data["lang"]!r}')
    if not isinstance(data['win'], str) or not data['win'].strip():
        raise ValueError('the game brief does not say how one wins')
    return data


SYSTEM = f"""You write ONE 2D browser game for 148AI as a JSON definition for a tested game runtime. You never write
code. Return exactly one JSON object with these keys and no others:
  "schema": "{SCHEMA}"
  "kind": the kind given in the brief, unchanged (one of {list(KINDS)})
  "title": the game's name, 1-60 characters, in the brief's language
  "lang": the brief's language, unchanged ("he", "ar" or "en")
  "texts": {{"start": how to play and how to win (1-120 chars), "win": the winning line, "lose": the losing line,
            "score": the word for points}} -- all in the brief's language, written for the brief's audience
  "palette": {{"bg", "player", "enemy", "item", "ground", "text"}}: colours like "#1a2b3c"; text must read on bg
  "player": {{"speed": 1-10, "jump": 1-10, "lives": 1-5}} (whole numbers)
  "time_limit_s": 10-300 (whole number), "sound": true or false, "seed": a whole number 1-2147483647
  "levels": by kind --
    platformer: 1-10 levels, each {{"rows": [6-13 strings of equal width 16-200]}} of tiles: "." air, "#" ground,
                "o" coin, "E" enemy, "^" spikes, "P" the start (exactly one, with ground somewhere below it),
                "F" the flag (exactly one). The bottom row has ground. Every gap must be jumpable.
    shooter:    exactly 1 level {{"waves": [1-20 of {{"count": 1-30, "speed": 1-10}}]}}
    match:      exactly 1 level {{"cols": 5-8, "rows": 5-8, "colors": 3-6, "target": 30-5000, "moves": 5-50}}
    runner:     exactly 1 level {{"length_s": 10-120, "obstacle_rate": 1-10, "coin_rate": 0-10}};
                length_s must not exceed time_limit_s.
Children: slow, forgiving (more lives, lower speed, a short level). Adults: harder. No violence words for children.
The win line and the start text follow the customer's own words about how one wins, within what the kind can do.
"""


def _user(brief: dict, problems: list[str] | None = None, previous: dict | None = None) -> str:
    payload = {'brief': {'kind': brief['kind'], 'language': brief['lang'], 'audience': brief['audience'],
                         'how_to_win_in_the_customers_words': brief['win'],
                         'the_customers_request': brief['request'][:2000]}}
    if problems:
        payload['your_previous_definition'] = previous
        payload['problems_a_program_found'] = problems
        payload['instruction'] = 'Return the WHOLE corrected definition, changing only what the problems require.'
    return json.dumps(payload, ensure_ascii=False)


def check_definition(defn, brief: dict) -> dict:
    """The kit's schema, then the brief: the definition must be the game the customer approved. Raises InvalidGame
    with every problem; returns the definition unchanged."""
    validate(defn)
    problems = []
    if defn['kind'] != brief['kind']:
        problems.append(f"kind must be {brief['kind']!r} (the approved game), got {defn['kind']!r}")
    if defn['lang'] != brief['lang']:
        problems.append(f"lang must be {brief['lang']!r} (the customer's language), got {defn['lang']!r}")
    if problems:
        raise InvalidGame(problems)
    return defn


def _shape_guard(data) -> None:
    from .model_gateway import ModelJSONRejected
    if not isinstance(data, dict):
        raise ModelJSONRejected('not a game definition: not a JSON object', raw='', diagnostic={'reason': 'game_shape'})


def _ask(gateway, user: str) -> dict:
    kwargs = dict(system=SYSTEM, user=user, max_tokens=MAX_DEFINITION_TOKENS)
    if getattr(gateway, 'accepts_task_tag', False):
        kwargs['validate'] = _shape_guard
    data = gateway.complete_json(**kwargs)
    _shape_guard(data)
    return data


def write_definition(gateway, brief: dict) -> tuple[dict | None, list[dict]]:
    """(the first definition that passes check_definition or None, every attempt with its problems)."""
    attempts: list[dict] = []
    previous, problems = None, None
    for _ in range(1 + GAME_CORRECTIONS):
        defn = _ask(gateway, _user(brief, problems, previous))
        try:
            check_definition(defn, brief)
        except InvalidGame as exc:
            problems, previous = list(exc.problems), defn
            attempts.append({'accepted': False, 'problems': problems})
            continue
        attempts.append({'accepted': True, 'problems': []})
        return defn, attempts
    return None, attempts


def default_probe(html: str, defn: dict) -> dict:
    """game_probe in a real Chromium. No browser here raises ProbeNotRun: never a pass."""
    try:
        from .game_kit.probe import probe_html
        return probe_html(html, defn)
    except ImportError as exc:
        raise ProbeNotRun(f'the browser that plays the game is not installed here: {exc}') from exc


# game_probe inside the existing browser sandbox (infra/browser-sandbox: Debian chromium + Playwright, run by the
# sandbox runner with no network, a read-only source and dropped capabilities -- the same isolation as every browser
# check of a site). The probe module travels with the page as a file; the runner script prints one verdict line.
SANDBOX_PROBE_MODULE = '.omni/_sandbox/omni_game_probe.py'
VERDICT = 'GAME-PROBE '
_SANDBOX_RUNNER = (
    "import json, sys\n"
    "sys.path.insert(0, '.omni/_sandbox')\n"
    "from omni_game_probe import probe_html\n"
    "defn = json.load(open('game.json', encoding='utf-8'))\n"
    "html = open('index.html', encoding='utf-8').read()\n"
    "print('" + VERDICT + "' + json.dumps(probe_html(html, defn), ensure_ascii=False))\n"
)


def sandbox_repository(html: str, defn: dict) -> tuple[dict, tuple]:
    """(the snapshot the browser sandbox runs, its single-line argv): the page, the definition, the probe module and
    the runner script (sandbox_script.staged_script, the way every sandbox probe travels)."""
    from .sandbox_script import staged_script
    repository = {'index.html': html, 'game.json': json.dumps(defn, ensure_ascii=False),
                  SANDBOX_PROBE_MODULE: (Path(__file__).parent / 'game_kit' / 'probe.py').read_text(encoding='utf-8')}
    return staged_script(repository, 'game_probe', _SANDBOX_RUNNER)


def parse_verdict(stdout: str) -> dict | None:
    for line in reversed((stdout or '').splitlines()):
        if line.startswith(VERDICT):
            try:
                report = json.loads(line[len(VERDICT):])
            except json.JSONDecodeError:
                return None
            return report if isinstance(report, dict) and isinstance(report.get('findings'), list) else None
    return None


def sandbox_probe(run, label: str):
    """A probe that plays the game in the browser sandbox through `run` (RemoteSandboxRepositoryExecutor._run:
    repository, argv, build id, profile). A run that fails, or prints no verdict, raises ProbeNotRun: never a pass."""
    def probe(html: str, defn: dict) -> dict:
        staged, argv = sandbox_repository(html, defn)
        try:
            result = run(staged, argv, label, profile='browser')
        except Exception as exc:
            raise ProbeNotRun(f'the browser sandbox could not play the game: {type(exc).__name__}: {exc}') from exc
        report = parse_verdict((result or {}).get('stdout', ''))
        if report is None:
            tail = ((result or {}).get('stderr') or (result or {}).get('stdout') or '')[-400:]
            raise ProbeNotRun(f'the browser sandbox printed no verdict (exit {(result or {}).get("returncode")}): {tail}')
        return report
    return probe


def worker_probe(build_id: str, env=None):
    """The probe of a build on this worker: the browser sandbox through the sandbox runner (OMNI_SANDBOX_RUNNER_URL, the
    runner every site build already uses; no network, read-only source). No runner configured fails closed: the probe
    raises ProbeNotRun and the build fails as game_probe_not_run -- never a browser in this process (review of 1585fd1,
    should-fix 5: no --no-sandbox Chromium with network on the worker)."""
    env = os.environ if env is None else env
    url = (env.get('OMNI_SANDBOX_RUNNER_URL') or '').strip()
    if not url:
        def no_runner(html, defn):
            raise ProbeNotRun('no browser sandbox on this worker: OMNI_SANDBOX_RUNNER_URL is not set')
        return no_runner
    try:
        from .remote_sandbox import RemoteSandboxConfig, RemoteSandboxRepositoryExecutor
        executor = RemoteSandboxRepositoryExecutor(RemoteSandboxConfig(url, env.get('OMNI_SANDBOX_SHARED_SECRET', '')))
    except Exception as exc:
        reason = f'the browser sandbox is not configured: {type(exc).__name__}: {exc}'

        def not_run(html, defn):
            raise ProbeNotRun(reason)
        return not_run
    return sandbox_probe(executor._run, f'{build_id}-game')


def _preview_contract() -> str:
    """The page is static: the preview serves it as it is (preview_runtime's schema 2 contract)."""
    return json.dumps({'schema_version': 2, 'runtime': 'python:3.11-slim',
                       'start': ['python', '-m', 'http.server', '8000'], 'port': 8000, 'health_path': '/'}) + '\n'


@dataclass
class GameBuild:
    status: str                                    # 'ready' | 'failed'
    error_code: str | None = None
    error_message: str | None = None
    failures: list[dict] = field(default_factory=list)      # gate_words reads these (acceptance_id, message)
    repository: dict = field(default_factory=dict)
    definition: dict | None = None
    attempts: list[dict] = field(default_factory=list)
    probe: dict | None = None

    @property
    def ready(self) -> bool:
        return self.status == 'ready'

    def evidence(self) -> dict:
        return {'builder': BUILDER, 'status': self.status, 'error_code': self.error_code,
                'definition_attempts': self.attempts, 'definition': self.definition,
                'probe': self.probe, 'failures': self.failures}


def build(prompt: str, *, gateway, probe=None) -> GameBuild:
    """Build one approved game: definition -> schema -> page -> game_probe. Ready only when the probe found nothing."""
    brief = parse_request(prompt)
    defn, attempts = write_definition(gateway, brief)
    if defn is None:
        last = attempts[-1]['problems'] if attempts else []
        return GameBuild('failed', 'game_definition_invalid',
                         'the game definition was rejected: ' + '; '.join(last)[:1500],
                         [{'acceptance_id': DEFINITION_CHECK, 'message': '; '.join(last)[:1500], 'evidence': ''}],
                         attempts=attempts)
    html = build_html(defn)
    try:
        report = (probe or default_probe)(html, defn)
    except ProbeNotRun as exc:
        return GameBuild('failed', 'game_probe_not_run', str(exc)[:1500],
                         [{'acceptance_id': PROBE_NOT_RUN, 'message': str(exc)[:500], 'evidence': ''}],
                         definition=defn, attempts=attempts)
    findings = list(report.get('findings') or [])
    ready = bool(report.get('ok')) and not findings
    repository = {'index.html': html, 'game.json': json.dumps(defn, ensure_ascii=False, indent=1) + '\n',
                  '.omni/project.json': _preview_contract()}
    if ready:
        return GameBuild('ready', repository=repository, definition=defn, attempts=attempts, probe=report)
    failures = [{'acceptance_id': f"{PROBE_CHECK}:{f.get('kind')}", 'message': f"{f.get('where')}: {f.get('message')}",
                 'evidence': ''} for f in findings] or [
        {'acceptance_id': PROBE_CHECK, 'message': 'the probe did not pass the game and named no finding', 'evidence': ''}]
    return GameBuild('failed', 'game_probe_failed',
                     'game_probe: ' + '; '.join(f['acceptance_id'] + ' ' + f['message'] for f in failures)[:1500],
                     failures, repository=repository, definition=defn, attempts=attempts, probe=report)
