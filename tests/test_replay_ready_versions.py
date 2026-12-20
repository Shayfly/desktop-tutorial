"""verify-replay re-verifies only versions a build finished READY, and a game as it was built (a game_stage).

Post-deploy verify-replay was red from run 48073010801 (2026-12-08). No gate had changed. The replay took the 10 newest
stored versions whatever their build did (ORDER BY v.created_at DESC LIMIT 10) and needed one PASS. Most of those are
drafts of builds that failed, so once the two old PASS versions rolled out of the window every run was red, and the one
PASS of 12-07 had come from a draft that failed at build time: that green was no evidence. The replay also built its
chain with `_verification_executor(None)`, never passing game_stage (added in #646), so a game that was READY through
game_probe failed "the product has no behavioural acceptance plan" (behavior_acceptance.py).

What a PASS means now: a version that was good at build time still passes today's gates. With no READY version the
stage is red and says so (scripts/verify_replay_verdict.py), never green.

Real path: gate_replay.verify_versions itself, the production chain (investor_app._verification_executor), the real
remote sandbox executor and request policy. Doubles are the boundaries only: the database connection, object storage
(a dict) and the sandbox runner's HTTP endpoint. The database double answers the replay's selection statement by what
the statement SAYS (a filter on a READY build's result_version_id): a statement without it gets every stored version,
drafts included. The statement itself needs PostgreSQL; it is checked here as text and is not run (no PostgreSQL in this
container: not tested on a real database).
Mutations: tests/negative_controls/replay_ready_versions.json.
"""
import importlib.util
import json
import os
import re
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests import test_replay_scope_matches_production as R
from tests.test_game_probe_sandbox import game_repository, spec as game_spec
from tests.test_game_verification_chain import OK_PLAY, OK_VISUAL

ROOT = Path(__file__).resolve().parents[1]
_loaded = importlib.util.spec_from_file_location('verify_replay_verdict', ROOT / 'scripts' / 'verify_replay_verdict.py')
V = importlib.util.module_from_spec(_loaded)
_loaded.loader.exec_module(V)

DRAFT, READY_SITE, READY_GAME = 'v_draft_failed_build', 'v_ready_site', 'v_ready_game'
ALL_VERSIONS = (DRAFT, READY_SITE, READY_GAME)          # newest first: the draft is the newest


def _says_ready_only(sql: str) -> bool:
    flat = ' '.join(sql.split())
    return bool(re.search(r"WHERE EXISTS \(SELECT 1 FROM build_jobs (\w+) WHERE \1\.result_version_id = v\.id AND \1\.status = 'ready'\)", flat))


class _Cursor(R._ReplayCursor):
    def execute(self, sql, params=()):
        if 'FROM project_version_specs' in sql:
            self._row = (self._db.specs[params[0]],)
            return
        super().execute(sql, params)


class _Connection(R._ReplayConnection):
    def cursor(self):
        return _Cursor(self._db)

    def execute(self, sql, params=()):
        from omni_prod import gate_replay
        rows = self._db.ready_rows if _says_ready_only(sql) else self._db.all_rows
        self._db.statements.append(sql)
        return SimpleNamespace(fetchall=lambda: list(rows[:params[0]]))


class _Database(R._ReplayDatabase):
    def __init__(self, all_rows, ready_rows, contracts, specs):
        super().__init__([], contracts)
        self.all_rows, self.ready_rows, self.specs, self.statements = all_rows, ready_rows, specs, []

    def connection(self):
        return _Connection(self)


class _Chains:
    """The game_stage every chain of the replay was built with, in the order the versions were replayed."""

    def __init__(self):
        self.built = []


def _replay(*, ready_only_rows, all_rows, game_answer=True):
    from omni_prod import gate_replay, investor_app
    from omni_prod.remote_sandbox import RemoteSandboxRepositoryExecutor
    from omni_prod.workspace import PostgresProjectWorkspace
    from tests.test_game_verification_chain import answering, all_pass
    store = SimpleNamespace(objects={})
    store.get_bytes = lambda key, verify=True: store.objects[key]
    workspace = PostgresProjectWorkspace(None, store)
    game_repo, _ = game_repository()
    seen = []
    game_runner = answering(all_pass, seen)
    site_runner = R._SandboxRunner()

    def runner(req, timeout=None):
        payload = json.loads(req.data.decode())
        is_game = 'game.json' in payload['repository']
        return (game_runner if is_game else site_runner)(req, timeout)

    for vid in ALL_VERSIONS:
        store.objects[f'repositories/{vid}.zip'] = workspace._zip_repo(game_repo if vid == READY_GAME else R._content_site())
    rows = {vid: (vid, 'tenant_x', f'repositories/{vid}.zip', 'game' if vid == READY_GAME else 'website') for vid in ALL_VERSIONS}
    db = _Database([rows[v] for v in all_rows], [rows[v] for v in ready_only_rows],
                   {v: tuple(R.FIXTURE['row']) if v == READY_SITE else None for v in ALL_VERSIONS},
                   {READY_GAME: game_spec().to_dict(), READY_SITE: dict(R.SPEC), DRAFT: dict(R.SPEC)})
    chains = _Chains()
    env = dict(R.VerifyVersionsTests.ENV, OMNI_BROWSER_CHECK='0', OMNI_VISUAL_QA='0')
    real_chain = investor_app._verification_executor

    def tracked_chain(gateway=None, *, game_stage=None):
        chains.built.append(game_stage)
        return real_chain(gateway, game_stage=game_stage)
    real_exec = RemoteSandboxRepositoryExecutor
    with mock.patch.dict(os.environ, env), \
            mock.patch.object(investor_app, 'RemoteSandboxRepositoryExecutor', lambda config: real_exec(config, urlopen=runner)), \
            mock.patch('omni_prod.remote_sandbox.request.urlopen', runner), \
            mock.patch.object(investor_app, '_v28', SimpleNamespace(engine=SimpleNamespace(workspace=workspace))), \
            mock.patch.object(investor_app, '_v28_pool', db), \
            mock.patch.object(investor_app, '_verification_executor', tracked_chain):
        out = gate_replay.verify_versions(10)
    return out, db, chains, seen


class TheReplayTakesOnlyVersionsAGoodBuildMade(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out, cls.db, cls.chains, cls.seen = _replay(ready_only_rows=(READY_SITE, READY_GAME), all_rows=ALL_VERSIONS)
        cls.by_version = {r['version']: r for r in cls.out['results']}

    def test_the_selection_statement_joins_a_build_that_finished_ready(self):
        from omni_prod import gate_replay
        flat = ' '.join(gate_replay._READY_VERSIONS_SQL.split())
        self.assertIn("b.result_version_id = v.id AND b.status = 'ready'", flat)
        self.assertIn('LIMIT %s', flat)
        self.assertTrue(_says_ready_only(gate_replay._READY_VERSIONS_SQL))
        self.assertEqual(self.db.statements, [gate_replay._READY_VERSIONS_SQL])

    def test_a_draft_of_a_failed_build_is_never_replayed(self):
        self.assertNotIn(DRAFT, self.by_version)
        self.assertEqual(set(self.by_version), {READY_SITE, READY_GAME})
        self.assertFalse(self.out['no_ready_versions'])

    def test_a_ready_site_still_passes_todays_gates(self):
        self.assertEqual(self.by_version[READY_SITE]['status'], 'PASS', self.by_version[READY_SITE])


class TheReplayJudgesAGameAsItWasBuilt(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out, cls.db, cls.chains, cls.seen = _replay(ready_only_rows=(READY_SITE, READY_GAME), all_rows=ALL_VERSIONS)
        cls.by_version = {r['version']: r for r in cls.out['results']}

    def test_a_game_gets_its_game_stage_and_a_site_does_not(self):
        site_stage, game_stage = self.chains.built          # replayed in the order of the rows: the site, then the game
        self.assertIsNone(site_stage)
        self.assertIsNotNone(game_stage)

    def test_a_game_that_was_ready_through_game_probe_passes_and_is_played(self):
        result = self.by_version[READY_GAME]
        self.assertNotIn('behavioural acceptance plan', json.dumps(result))
        self.assertEqual(result['status'], 'PASS', result)
        self.assertIn('game_probe.py', self.seen)

    def test_the_stage_is_the_one_the_repository_was_built_with(self):
        from omni_prod import gate_replay
        from omni_prod.game_free.builder import CODE_FILE, NOTES_FILE
        from omni_prod.game_kit.builder import DEFINITION_FILE
        with mock.patch.dict(os.environ, {'OMNI_SANDBOX_RUNNER_URL': 'http://sandbox-runner:8010', 'OMNI_SANDBOX_SHARED_SECRET': 's' * 40}):
            four = gate_replay.game_stage_for({DEFINITION_FILE: '{}'})(object())
            free = gate_replay.game_stage_for({CODE_FILE: '', NOTES_FILE: '{}'})(object())
            self.assertEqual(type(four).__name__, 'GameProbeExecutor')
            self.assertEqual(type(free).__name__, 'FreeProbeExecutor')
            with self.assertRaises(ValueError):
                gate_replay.game_stage_for({'index.html': ''})


class NoReadyVersionIsRedAndNamesWhy(unittest.TestCase):
    def test_an_empty_ready_set_is_reported_as_such(self):
        out, db, _, _ = _replay(ready_only_rows=(), all_rows=ALL_VERSIONS)
        self.assertEqual(out['results'], [])
        self.assertTrue(out['no_ready_versions'])
        self.assertEqual(out['versions'], 0)

    def test_the_stage_fails_loudly_with_that_cause_and_does_not_pass(self):
        out, _, _, _ = _replay(ready_only_rows=(), all_rows=ALL_VERSIONS)
        with self.assertRaises(SystemExit) as caught:
            V.verdict('VERIFY_REPLAY ' + json.dumps(out, default=str))
        self.assertIn('no READY version', str(caught.exception))

    def test_a_replay_of_ready_versions_passes_and_says_so(self):
        out, _, _, _ = _replay(ready_only_rows=(READY_SITE, READY_GAME), all_rows=ALL_VERSIONS)
        self.assertIn('READY versions completed', V.verdict('VERIFY_REPLAY ' + json.dumps(out, default=str)))

    def test_the_verdict_still_refuses_what_it_refused_before(self):
        def line(**kw):
            return 'VERIFY_REPLAY ' + json.dumps({'no_ready_versions': False, **kw})
        with self.assertRaises(SystemExit):
            V.verdict(line(results=[{'status': 'FAIL'}]))                         # no PASS
        with self.assertRaises(SystemExit):
            V.verdict(line(results=[{'status': 'PASS'}, {'status': 'ERROR'}]))    # a row did not finish
        with self.assertRaises(SystemExit):
            V.verdict(line(results=[]))
        with self.assertRaises(SystemExit):
            V.verdict('{}')
        with self.assertRaises(SystemExit):                                       # a report from before the field existed
            V.verdict('VERIFY_REPLAY ' + json.dumps({'results': [{'status': 'PASS'}]}))

    def test_the_workflow_runs_the_verdict_script(self):
        text = (ROOT / '.github' / 'workflows' / 'postdeploy-checks.yml').read_text('utf-8')
        self.assertIn('verify_replay_verdict.py "$RUNNER_TEMP/verify.txt"', text)
        self.assertNotIn('lacks positive version evidence or did not finish', text)


if __name__ == '__main__':
    unittest.main()
