"""The game builder on the REAL worker path (the owner, 2026-11-27, answer 11; warehouse 134, plan S12.1).

What is real: worker_tasks._run_live_build_job and worker_tasks.game_engine_for (the function execute_live_build_job's
components factory calls to choose the engine), the AutonomousProductEngine with the game agents, the real RoutedModelGateway
over loopback HTTP, PostgresBuildRepository, PostgresSubscriptionService, PostgresProjectWorkspace, the attempt ledger, the
spend and billing tail, and game_probe in a REAL Chromium (the game is played at a computer's width and a phone's).
What stands in: the model (a scripted OpenAI-compatible server answering the game definition from the request alone), object
storage (DirectoryArtifactStore, the S3 contract), the quality and security scores (they judge a web page and are not what is
tested here). The build contract is REAL since the pre-merge review of 2026-11-28 (F2): compiled by ProductArchitect from the
approved prompt of a game brief, saved by PostgresBuildContractRepository, joined to the request by build_requests, and read
back by PostgresBuildRepository.get_request -- the very dict the worker's engine choice reads. (It used to be a hand-built
`product_family: game`, which the m5 contract never says: its product_family is a web profile key.) What is not here: the
conversation's own questions and the approval route that compiles the contract in production (tests/test_game_planner_rollout.py
runs admission on the same contract objects).

Needs M4D2_DATABASE_URL, playwright and the sandbox runner (OMNI_SANDBOX_RUNNER_URL, OMNI_SANDBOX_SHARED_SECRET): since #646 the
game is verified by the production chain, every stage of it in the runner (the game is played in its browser image); otherwise
NOT_RUN, said.
"""
from __future__ import annotations

import copy
import json
import os
import tempfile
import threading
import time
import unittest
import uuid
from unittest import mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
DATABASE_URL = os.getenv('M4D2_DATABASE_URL', '').strip()
PROMPT = 'משחק פלטפורמות קטן לילדים: קופצים על פלטפורמות, אוספים מטבעות ומגיעים לדגל'


def _problem():
    if not DATABASE_URL:
        return 'NOT_RUN: needs M4D2_DATABASE_URL (runs in browser-python game-build)'
    try:
        import fastapi  # noqa: F401
        import playwright  # noqa: F401
        import psycopg
    except ImportError as exc:
        return f'NOT_RUN: {exc.name} is not installed'
    try:
        psycopg.connect(DATABASE_URL, connect_timeout=5).close()
    except Exception as exc:
        return f'NOT_RUN: PostgreSQL unreachable ({type(exc).__name__})'
    return _runner_problem()


def _runner_problem():
    """A game build verifies in the sandbox runner, as in production (review of #646, B1): without one these tests say NOT_RUN
    (a skip, which fails the game-build job) instead of falling back to a docker image the machine may not have."""
    url = os.getenv('OMNI_SANDBOX_RUNNER_URL', '').strip()
    if not url:
        return 'NOT_RUN: needs the sandbox runner (OMNI_SANDBOX_RUNNER_URL; browser-python game-build starts one)'
    if len(os.getenv('OMNI_SANDBOX_SHARED_SECRET', '')) < 32:
        return 'NOT_RUN: OMNI_SANDBOX_SHARED_SECRET is not set (the runner refuses a secret under 32 characters)'
    import time as _time
    import urllib.request
    why = ''
    for attempt in range(3):          # bounded: a runner busy with another run's containers may answer late
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url.rstrip('/') + '/health', timeout=15) as r:
                if r.status == 200:
                    return None
                why = f'answered /health with {r.status}'
        except Exception as exc:
            why = f'is unreachable ({type(exc).__name__})'
        _time.sleep(2 * (attempt + 1))
    return f'NOT_RUN: the sandbox runner {why} after 3 tries'


PROBLEM = _problem()


def record_time(what, seconds, rounds):
    """The browser-python game-build job prints these as notices (GAME_BUILD_TIMES names the file); elsewhere nothing is written."""
    target = os.getenv('GAME_BUILD_TIMES', '').strip()
    if target:
        with open(target, 'a', encoding='utf-8') as f:
            f.write(json.dumps({'what': what, 'seconds': round(seconds, 1), 'chain_rounds': [round(x, 1) for x in rounds]}) + '\n')


def with_real_contract(pool, build_id, message=None):
    """Give the build the contract production gives it: the approved prompt of a brief -> ProductArchitect.compile ->
    PostgresBuildContractRepository.save -> build_requests.build_contract_id. Returns the compiled BuildContract."""
    from omni_prod import discovery
    from omni_prod.build_contract_repository import PostgresBuildContractRepository
    from omni_prod.job_repository import PostgresBuildRepository
    from omni_prod.product_architect import ProductArchitect
    from tests.test_game_planner_rollout import brief_of
    from tests.test_output_profile_router import GAME
    request = PostgresBuildRepository(pool).get_request(build_id)
    project, owner = request['public_project_id'], request['user_id']      # a contract is the PUBLIC project's (migration 020)
    import os
    from unittest import mock
    with mock.patch.dict(os.environ, {'OMNI_OUTPUT_GAME': 'all'}):    # the rollout is open: with it off the prompt carries no Output type line
        prompt, _ = discovery.build_prompt(brief_of(message or GAME))
        contract = ProductArchitect().compile(prompt, project_id=project, contract_version=1)
    with pool.connection() as conn, conn.transaction():
        conn.execute("INSERT INTO creator_projects (id, owner_id, title) VALUES (%s, %s, 'game')", (project, owner))
    PostgresBuildContractRepository(pool).save(contract)
    with pool.connection() as conn, conn.transaction():
        conn.execute('UPDATE build_requests SET build_contract_id = %s WHERE build_id = %s', (contract.id, build_id))
    return contract


def jobs_account(run):
    from omni_prod.job_repository import PostgresBuildRepository
    return PostgresBuildRepository(TheGameBuild.pool).get_request(run.build_id)['user_id']


def sample(kind='platformer'):
    return json.loads((ROOT / 'omni_prod/game_kit/samples' / f'{kind}.json').read_text(encoding='utf-8'))


class ScriptedGameModel:
    """An OpenAI-compatible model on 127.0.0.1 that answers the game builder's calls from a script: each entry is the JSON the
    n-th call returns. Every request is recorded (its user message), so a test can see what the repairer was told."""

    def __init__(self, answers: list):
        from omni_prod.game_kit.builder import _SYSTEM
        self.answers, self.requests, self.lock = list(answers), [], threading.Lock()
        model = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                messages = body.get('messages') or []
                system = next((m['content'] for m in messages if m.get('role') == 'system'), '')
                user = next((m['content'] for m in messages if m.get('role') == 'user'), '')
                with model.lock:
                    model.requests.append((system == _SYSTEM, user))
                    n = len(model.requests) - 1
                if system != _SYSTEM or n >= len(model.answers):
                    self.send_response(500)
                    self.end_headers()
                    return
                text = json.dumps(model.answers[n], ensure_ascii=False)
                payload = json.dumps({'id': f'resp_{uuid.uuid4().hex[:12]}', 'model': 'scripted-model',
                                      'choices': [{'index': 0, 'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': text}}],
                                      'usage': {'prompt_tokens': len(user) // 4 + 10, 'completion_tokens': len(text) // 4 + 5}}).encode('utf-8')
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def url(self):
        return f'http://127.0.0.1:{self.server.server_port}/v1'

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def answer(defn, theme='bright friendly pixel art'):
    return {'definition': defn, 'art_theme': theme}


class Tap:
    """Passes every verification through and keeps (repository, report, wall seconds) per round. It is transparent as the
    worker's own wrapper is (attempt_ledger.RecordingExecutor: `_inner` and attribute pass-through), so the stages the worker
    installs on top of the chain (FLOW, G8, RTL) find the sandbox's `_run` through it exactly as in production. (It used to
    hide `_run`: those stages then said NOT_RUN here while in production they run on every game round.)"""
    def __init__(self, inner):
        self._inner = self.inner = inner
        self.rounds = []

    def __getattr__(self, item):
        inner = self.__dict__.get('_inner')
        if item.startswith('__') or inner is None:
            raise AttributeError(item)
        return getattr(inner, item)

    def execute(self, *, repository, spec):
        started = time.monotonic()
        report = self.inner.execute(repository=repository, spec=spec)
        self.rounds.append((dict(repository), report, time.monotonic() - started))
        return report


@unittest.skipIf(PROBLEM, PROBLEM or '')
class TheGameBuild(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg
        from omni_prod.db import DatabasePool
        from omni_prod.migration_runner import apply_migrations
        from omni_prod.migrations import discover_migrations
        cls.admin = psycopg.connect(DATABASE_URL, autocommit=True, connect_timeout=5)
        cls.dbname = f'game_{uuid.uuid4().hex[:10]}'
        cls.admin.execute(f'CREATE DATABASE {cls.dbname}')
        cls.url = DATABASE_URL.rsplit('/', 1)[0] + '/' + cls.dbname
        with psycopg.connect(cls.url) as conn:
            apply_migrations(conn, discover_migrations(ROOT / 'infra' / 'postgres'))
        cls.pool = DatabasePool(cls.url, min_size=1, max_size=4).open()

    @classmethod
    def tearDownClass(cls):
        cls.pool.close()
        cls.admin.execute(f'DROP DATABASE IF EXISTS {cls.dbname} WITH (FORCE)')
        cls.admin.close()

    def build(self, answers, *, art=None, env=None):
        """One game build through the worker's own code. Returns (build_id, model, the evidence row)."""
        from omni_prod.attempt_ledger import RecordingExecutor  # noqa: F401  (the real ledger is installed by the worker)
        from omni_prod.job_repository import PostgresBuildRepository
        from omni_prod.subscription_store import PostgresSubscriptionService
        from omni_prod.v28_platform import V28Platform
        from omni_prod.worker_tasks import _persist_build_attempts, _run_live_build_job, game_engine_for
        from omni_prod.workspace import PostgresProjectWorkspace
        from tests.crash_resume_harness import DirectoryArtifactStore, _passing, create_build, scripted_gateway
        model = ScriptedGameModel(answers)
        self.addCleanup(model.close)
        build_id = create_build(self.pool, prompt=PROMPT)
        jobs = PostgresBuildRepository(self.pool)
        account = jobs.get_request(build_id)['user_id']
        gateway = scripted_gateway(model.url)
        with_real_contract(self.pool, build_id)             # the contract the worker reads is the repository's, not a dict

        keep = {k: os.environ.get(k) for k in ('OMNI_OUTPUT_GAME', 'OMNI_GAME_ART', 'OMNI_FOUNDER_ACCOUNT_IDS', 'OMNI_RELEASE_POLICY', 'OMNI_MAX_REPAIR_ROUNDS')}
        os.environ.update({'OMNI_OUTPUT_GAME': 'owner', 'OMNI_FOUNDER_ACCOUNT_IDS': account, 'OMNI_RELEASE_POLICY': 'shadow', **(env or {})})
        self.make_owner(account)
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v) for k, v in keep.items()])
        platform = V28Platform(token_secret='game-build-test-' + 'x' * 32, subscription_service=PostgresSubscriptionService(pool=self.pool))
        started = time.monotonic()
        with tempfile.TemporaryDirectory() as store:
            engine = game_engine_for(jobs, build_id, SimpleNamespace(web=True), gateway)
            if art is not None:
                engine.game_state.art_source = art
            tap = Tap(engine.executor)                      # what the engine verified in each round, to read back below
            engine.executor = tap
            workspace = PostgresProjectWorkspace(self.pool, DirectoryArtifactStore(store))
            raised = None
            try:
                outcome = _run_live_build_job(
                    build_id, jobs=jobs, platform=platform, workspace=workspace, components_factory=lambda: (engine, gateway),
                    quality_fn=lambda **kw: _passing(score=100, minimum_score=80, blockers=()),
                    security_fn=lambda repo: _passing(findings=()), attempt_pool=self.pool)
            except Exception as exc:        # the worker marks the build failed and re-raises: the job itself fails, loudly
                outcome, raised = None, exc
            _persist_build_attempts(self.pool, jobs, build_id, gateway)
        seconds = time.monotonic() - started
        with self.pool.connection() as conn:
            row = conn.execute('SELECT status, evidence_json, error_code FROM build_jobs WHERE id = %s', (build_id,)).fetchone()
        return SimpleNamespace(build_id=build_id, model=model, outcome=outcome, status=row[0], evidence=row[1] or {}, error=row[2],
                               engine=engine, rounds=tap.rounds, raised=raised, tap=tap, seconds=seconds)

    def make_owner(self, account):
        """`OMNI_OUTPUT_GAME=owner` is the hard-coded owner account (pricing.OWNER_ACCOUNT_ID, #613): the fixture account stands in
        for it by patching that constant, so the real `owner` branch of output_rollout runs and decides; the flag is not widened."""
        patcher = mock.patch('omni_prod.pricing.OWNER_ACCOUNT_ID', account)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_family_the_customer_approved_reaches_the_worker_through_the_real_repository(self):
        """F2: brief -> approved prompt -> m5 contract -> m5_build_contracts.contract_json -> get_request -> the worker's
        engine choice. Every hop is the production object; nothing here writes `game` by hand."""
        from omni_prod.game_kit.builder import GameArchitect, is_game_build
        from omni_prod.job_repository import PostgresBuildRepository
        from omni_prod.worker_tasks import game_engine_for
        from tests.crash_resume_harness import create_build, scripted_gateway
        build_id = create_build(self.pool, prompt=PROMPT)
        contract = with_real_contract(self.pool, build_id)
        jobs = PostgresBuildRepository(self.pool)
        request = jobs.get_request(build_id)
        self.assertEqual(request['build_contract_id'], contract.id)
        self.assertNotEqual(request['build_contract']['product_family'], 'game', 'the web infrastructure profile, as in production')
        self.assertEqual(request['build_contract']['output_family'], 'game')
        self.assertTrue(is_game_build(request))
        account = request['user_id']
        keep = os.environ.get('OMNI_OUTPUT_GAME'), os.environ.get('OMNI_FOUNDER_ACCOUNT_IDS')
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
                                 for k, v in zip(('OMNI_OUTPUT_GAME', 'OMNI_FOUNDER_ACCOUNT_IDS'), keep)])
        os.environ.update({'OMNI_OUTPUT_GAME': 'owner', 'OMNI_FOUNDER_ACCOUNT_IDS': account})
        self.make_owner(account)
        engine = game_engine_for(jobs, build_id, object(), scripted_gateway('http://127.0.0.1:1/v1'))
        self.assertIsInstance(engine.architect, GameArchitect)         # the game engine, not the web engine passed in

    def test_the_dispatch_gives_a_game_its_own_engine_and_any_other_build_the_web_engine(self):
        from omni_prod.game_kit.builder import is_game_build
        from omni_prod.job_repository import PostgresBuildRepository
        from omni_prod.worker_tasks import game_engine_for
        from tests.crash_resume_harness import create_build
        from tests.test_output_profile_router import SITE
        build_id = create_build(self.pool, prompt='אתר לעסק')
        with_real_contract(self.pool, build_id, SITE)                   # a real WEBSITE contract, saved and read the same way
        jobs, web = PostgresBuildRepository(self.pool), object()
        self.assertFalse(is_game_build(jobs.get_request(build_id)))
        self.assertIs(game_engine_for(jobs, build_id, web, gateway=None), web)
        legacy = create_build(self.pool, prompt='אתר לעסק')              # a build with no contract at all (an earlier build)
        self.assertIs(game_engine_for(jobs, legacy, web, gateway=None), web)

    def test_a_game_is_refused_by_the_worker_for_an_account_the_rollout_does_not_allow(self):
        from omni_prod.job_repository import PostgresBuildRepository
        from omni_prod.worker_tasks import game_engine_for
        from tests.crash_resume_harness import create_build
        build_id = create_build(self.pool, prompt=PROMPT)
        with_real_contract(self.pool, build_id)
        jobs = PostgresBuildRepository(self.pool)
        for mode in ('off', 'owner'):          # `owner`: this account is not the owner's
            with self.subTest(mode):
                os.environ['OMNI_OUTPUT_GAME'] = mode
                self.addCleanup(os.environ.pop, 'OMNI_OUTPUT_GAME', None)
                with self.assertRaises(PermissionError):
                    game_engine_for(jobs, build_id, object(), gateway=None)

    def test_a_game_is_written_validated_played_and_released(self):
        # the strictest settings production can have: the design review for every account and the whole-page review on
        run = self.build([answer(sample())], env={'OMNI_DESIGN_REVIEW': 'all', 'OMNI_REVIEW_FULL_PAGE': 'on'})
        self.assertEqual(run.status, 'ready', (run.status, run.error, run.evidence.get('build_log_tail')))
        self.assertEqual(len(run.model.requests), 1, 'one model call writes the whole game')
        self.assertTrue(run.evidence['skill_gates']['G5']['status'] == 'pass', run.evidence['skill_gates']['G5'])
        art = json.loads(self.repo_file(run, '.omni/art.json'))
        self.assertEqual(set(art['sources'].values()), {'procedural'})
        self.assertEqual(art['dropped'], [])
        defn = json.loads(self.repo_file(run, 'game.json'))
        self.assertEqual(defn['schema'], '148ai.game/2')
        for role, path in defn['art'].items():                       # the images are files of the build, carried as the platform carries every image
            self.assertTrue(self.repo_file(run, path).startswith('148ai-binary:v1;mime=image/png;sha256='), path)
            self.assertIn(path, self.repo_file(run, 'index.html'))
        self.assertEqual(len(run.rounds), 1)
        self.assertTrue(run.rounds[0][1].passed)
        # in the production chain the round's report is the threshold's (the game's own unittest ran: "Ran N tests"); the play's
        # measures are the game_probe stage's, read from the stage itself
        self.assertIn('Ran 3 tests', run.rounds[0][1].build_log)
        from omni_prod.behavior_acceptance import find_in_chain
        from omni_prod.game_kit.builder import GameProbeExecutor
        stage = find_in_chain(run.tap.inner, GameProbeExecutor)        # the chain the engine verified with (Tap keeps it as .inner)
        self.assertEqual(stage.last_probe['status'], 'passed', stage.last_probe)
        probe = stage.last_probe['measures']
        self.assertGreaterEqual(probe['computer']['fps'], 30)
        self.assertGreater(probe['phone']['score'], 0)
        # The stages the worker installs on top of the chain run on a passing game round, as in production (review of #646, S1):
        # G8 loads the served game and RTL measures its Hebrew page in a real browser. FLOW is not applicable to a game (review of
        # #646, S-C): it clicks the links and forms of a site, and a game's touch buttons are a canvas's, so it would call them
        # dead; game_probe plays the game instead.
        ev = run.evidence
        self.assertEqual((ev['runtime_load']['mode'], ev['runtime_load']['last']['status']), ('warn', 'pass'), ev['runtime_load'])
        self.assertEqual((ev['rtl_verify']['mode'], ev['rtl_verify']['last']['status']), ('warn', 'pass'), ev['rtl_verify'])
        self.assertTrue(ev['rtl_verify']['last']['browser_started'], ev['rtl_verify'])
        self.assertEqual((ev['click_flow']['mode'], ev['click_flow']['last']), ('not_applicable', None), ev['click_flow'])
        # The design critic (paid, vision) is not installed on a game, though this owner is a founder account as production
        # resolves one and the review is on for every account (review of #646, B-NEW); the whole-page review does not run either.
        from omni_prod.pricing import m5_founder_account
        self.assertTrue(m5_founder_account(jobs_account(run)), 'the build is the owner\'s: a founder account')
        self.assertEqual(ev['design_review']['enabled'], False, ev['design_review'])
        self.assertEqual(ev['design_review']['reviews'], [])
        self.assertNotIn('full_page', ev['visual_qa'], 'OMNI_REVIEW_FULL_PAGE=on took a whole-page browser run on a game')
        # A full game round against the build's hard stop (queueing.BUILD_STOP_AT_SECONDS): the whole build, measured here
        from omni_prod.queueing import BUILD_STOP_AT_SECONDS
        self.assertLess(run.seconds, BUILD_STOP_AT_SECONDS)
        record_time('one passing game build (every stage, one round)', run.seconds, [r[2] for r in run.rounds])

    def test_an_invalid_definition_gets_one_corrective_call_that_names_every_problem(self):
        bad = sample()
        bad['palette']['bg'] = 'red'
        bad['player']['lives'] = 9
        run = self.build([answer(bad), answer(sample())])
        self.assertEqual(run.status, 'ready', (run.status, run.error))
        self.assertEqual(len(run.model.requests), 2)
        correction = json.loads(run.model.requests[1][1])
        self.assertIn('palette.bg must be a colour', ' '.join(correction['problems']))
        self.assertIn('player.lives must be', ' '.join(correction['problems']))

    def test_a_definition_invalid_twice_fails_the_build_before_anything_is_played(self):
        bad = sample()
        bad['kind'] = 'rpg'
        run = self.build([answer(bad), answer(bad)])
        self.assertEqual(run.status, 'failed')
        self.assertIn('invalid game definition twice', str(run.raised))
        self.assertEqual(run.rounds, [], 'an invalid game must never reach the browser')
        self.assertEqual(len(run.model.requests), 2)

    def test_a_game_the_probe_cannot_win_is_repaired_with_the_probes_findings_and_then_played_again(self):
        weak = sample()
        for lv in weak['levels']:
            lv['rows'] = [r.replace('o', '.').replace('E', '.') for r in lv['rows']]         # nothing to score on
        run = self.build([answer(weak), answer(sample())])
        self.assertEqual(run.status, 'ready', (run.status, run.error))
        self.assertEqual([r[1].passed for r in run.rounds], [False, True])
        self.assertIn('score_never_rose', run.rounds[0][1].failures[0].message)
        told = json.loads(run.model.requests[1][1])
        self.assertIn('score_never_rose', json.dumps(told['probe_findings']))
        self.assertEqual(told['current_definition']['levels'], weak['levels'], 'the repairer is shown the definition it wrote')

    def test_a_game_that_is_never_playable_never_shows_as_ready(self):
        weak = sample()
        for lv in weak['levels']:
            lv['rows'] = [r.replace('o', '.').replace('E', '.') for r in lv['rows']]
        run = self.build([answer(weak)] * 8, env={'OMNI_MAX_REPAIR_ROUNDS': '1'})
        self.assertNotEqual(run.status, 'ready')
        self.assertTrue(all(not r[1].passed for r in run.rounds))

    def test_with_the_release_policy_enforcing_a_game_that_passed_its_probe_is_released(self):
        """The release policy (release_policy.build_report) judges a game by the web profile's mandatory rows, and since #646 each
        row comes from a stage that really ran on the game: preview_starts from the preview start in the sandbox runner,
        behavioural_acceptance from game_probe's play (builder._behavior_row), browser_flow from game_probe's last play in the
        browser image. (Until #646 this test pinned the opposite, `release_policy_failed`: its Tap hid the chain's attributes,
        which the worker's own wrapper does not, so the rows read NOT_RUN here only. STATUS 2026-11-27 open item 2.)"""
        run = self.build([answer(sample())], env={'OMNI_RELEASE_POLICY': 'enforce'})
        self.assertEqual((run.status, run.error), ('ready', None))
        self.assertTrue(run.rounds[-1][1].passed)
        rows = {c['check']: c for c in run.evidence['quality_report']['checks']}
        self.assertEqual(run.evidence['quality_report']['blocking'], [])
        for check in ('preview_starts', 'behavioural_acceptance', 'browser_flow', 'sandbox_build_and_tests'):
            self.assertEqual(rows[check]['status'], 'PASS', rows[check])
        self.assertIn('game_probe played the game', rows['behavioural_acceptance']['detail'])

    def repo_file(self, run, path):
        return run.rounds[-1][0][path]


if __name__ == '__main__':
    unittest.main()
