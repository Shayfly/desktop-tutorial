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
from datetime import datetime, timedelta, timezone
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

DRAFT, READY_SITE, READY_GAME, OWNER_GAME, BROKEN = 'v_draft_failed_build', 'v_ready_site', 'v_ready_game', 'v_owner_game_64k', 'v_ready_broken'
ALL_VERSIONS = (DRAFT, READY_SITE, READY_GAME, OWNER_GAME, BROKEN)          # newest first: the draft is the newest


def _says_ready_only(sql: str) -> bool:
    flat = ' '.join(sql.split())
    return bool(re.search(r"(?<!LEFT )JOIN LATERAL \(.* FROM build_jobs (\w+) .*WHERE \1\.result_version_id = v\.id AND \1\.status = 'ready' ORDER BY", flat))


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


OWNER_PROMPT = 'a football game with a big squad'


def owner_game_repository(chars: int = 64_058) -> dict:
    """The free-form game of the owner that was READY on 2026-12-17: 64,058 characters of code, over the 60,000 of every
    other account, written by the builder itself under the owner's ceiling."""
    from omni_prod.game_free import builder as B
    from tests.test_game_free import MINIMAL
    state = B.FreeState(build_id='bld_owner', owner=True)
    state.request = OWNER_PROMPT
    code = MINIMAL + '\n// ' + 'x' * (chars - len(MINIMAL) - 4)
    assert len(code) == chars
    return {f.path: f.content for f in B._patch(state, ('football', 'en', 'notes', code))}


def _replay(*, ready_only_rows, all_rows, created=None):
    """verify_versions over the doubles; `created`: {version: datetime} (default: a day ago)."""
    from omni_prod import gate_replay, investor_app
    from omni_prod.pricing import OWNER_ACCOUNT_ID
    from omni_prod.remote_sandbox import RemoteSandboxRepositoryExecutor
    from omni_prod.workspace import PostgresProjectWorkspace
    from tests.test_game_verification_chain import answering
    store = SimpleNamespace(objects={})
    store.get_bytes = lambda key, verify=True: store.objects[key]
    workspace = PostgresProjectWorkspace(None, store)
    game_repo, _ = game_repository()
    seen = []
    ok_free = 'OMNI_FREE_GAME_PROBE ' + json.dumps({'ok': True, 'findings': [], 'measures': {}})
    game_runner = answering(lambda name: {'game_probe.py': OK_PLAY, 'free_game_probe.py': ok_free, 'visual_qa.py': OK_VISUAL}.get(name, ''), seen)
    site_runner = R._SandboxRunner()

    def runner(req, timeout=None):
        payload = json.loads(req.data.decode())
        is_game = 'game.json' in payload['repository'] or 'game.js' in payload['repository'] or 'game_probe' in payload['argv'][-1]
        return (game_runner if is_game else site_runner)(req, timeout)

    def broken_site():
        repo = R._content_site()
        repo['tests/test_app.py'] = 'def test_it_is_broken():\n    assert False\n'
        return repo
    repos = {READY_GAME: game_repo, OWNER_GAME: owner_game_repository(), BROKEN: broken_site()}
    for vid in ALL_VERSIONS:
        store.objects[f'repositories/{vid}.zip'] = workspace._zip_repo(repos.get(vid) or R._content_site())
    when = datetime.now(timezone.utc) - timedelta(days=1)

    def row(vid):
        family = 'game' if vid in (READY_GAME, OWNER_GAME) else 'website'
        return (vid, 'tenant_x', f'repositories/{vid}.zip', family, OWNER_ACCOUNT_ID if vid == OWNER_GAME else 'usr_other',
                OWNER_PROMPT if vid == OWNER_GAME else 'a site', (created or {}).get(vid, when))
    rows = {vid: row(vid) for vid in ALL_VERSIONS}
    db = _Database([rows[v] for v in all_rows], [rows[v] for v in ready_only_rows],
                   {v: tuple(R.FIXTURE['row']) if v in (READY_SITE, BROKEN) else None for v in ALL_VERSIONS},
                   {READY_GAME: game_spec().to_dict(), OWNER_GAME: game_spec().to_dict(), READY_SITE: dict(R.SPEC),
                    DRAFT: dict(R.SPEC), BROKEN: dict(R.SPEC)})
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
        self.assertIn("WHERE b.result_version_id = v.id AND b.status = 'ready'", flat)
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


def _line(**kw):
    base = {'no_ready_versions': False, 'newest_ready_at': datetime.now(timezone.utc).isoformat()}
    return 'VERIFY_REPLAY ' + json.dumps({**base, **kw}, default=str)


def _rows(*statuses):
    return [{'version': f'v{i}', 'status': st, 'failing': [f'BEHAVIOR: gate {i} failed'] if st == 'FAIL' else []}
            for i, st in enumerate(statuses)]


class AGameThatWasReadyIsReplayedWithTheStateItsBuildHad(unittest.TestCase):
    """S1: an owner game over 60,000 characters (a real one: 64,058) was READY under the owner's 120,000 ceiling. The replay
    built the free stage with no state, so the 60,000 of every other account applied and it failed."""

    @classmethod
    def setUpClass(cls):
        cls.out, cls.db, cls.chains, cls.seen = _replay(ready_only_rows=(OWNER_GAME,), all_rows=ALL_VERSIONS)

    def test_the_64k_owner_game_passes_the_replay(self):
        row = self.out['results'][0]
        self.assertEqual(row['version'], OWNER_GAME)
        self.assertEqual(row['status'], 'PASS', row)
        self.assertIn('free_game_probe.py', self.seen)

    def test_the_same_game_of_another_account_is_over_its_ceiling(self):
        # the control inside the test: without the owner's state the same repository is refused at 60,000
        from omni_prod import gate_replay
        env = {'OMNI_SANDBOX_RUNNER_URL': 'http://sandbox-runner:8010', 'OMNI_SANDBOX_SHARED_SECRET': 's' * 40}
        with mock.patch.dict(os.environ, env):
            stage = gate_replay.game_stage_for(owner_game_repository(), user_id='usr_other', request=OWNER_PROMPT).__self__
            report = stage.execute(repository=owner_game_repository(), spec=None)
        self.assertFalse(report.passed)
        self.assertIn('64,058 characters; at most 60,000', report.failures[0].message)

    def test_the_stage_carries_the_builds_account_and_request(self):
        from omni_prod import gate_replay
        from omni_prod.pricing import OWNER_ACCOUNT_ID
        env = {'OMNI_SANDBOX_RUNNER_URL': 'http://sandbox-runner:8010', 'OMNI_SANDBOX_SHARED_SECRET': 's' * 40}
        with mock.patch.dict(os.environ, env):
            owner = gate_replay.game_stage_for(owner_game_repository(), user_id=OWNER_ACCOUNT_ID, request='  the brief  ').__self__
            other = gate_replay.game_stage_for(owner_game_repository(), user_id='usr_other', request='x').__self__
        self.assertTrue(owner.state.owner)
        self.assertEqual(owner.state.request, 'the brief')
        self.assertFalse(other.state.owner)


class TheFreshnessRule(unittest.TestCase):
    """S2: the stage is red when (a) the newest READY version is older than 7 days, (b) the newest READY version does not
    PASS, (c) more than half of the replayed READY versions FAIL. Every FAIL is a ::warning."""

    def test_a_the_newest_ready_version_older_than_7_days_is_red(self):
        old = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
        with self.assertRaises(SystemExit) as caught:
            V.verdict(_line(newest_ready_at=old, results=_rows('PASS', 'PASS')))
        self.assertIn('no READY build in 7 days', str(caught.exception))
        V.verdict(_line(newest_ready_at=(datetime.now(timezone.utc) - timedelta(days=6)).isoformat(), results=_rows('PASS')))

    def test_a_end_to_end_a_replay_whose_newest_ready_version_is_8_days_old_is_red(self):
        eight = datetime.now(timezone.utc) - timedelta(days=8)
        out, _, _, _ = _replay(ready_only_rows=(READY_SITE,), all_rows=ALL_VERSIONS, created={READY_SITE: eight})
        self.assertEqual(out['results'][0]['status'], 'PASS')
        with self.assertRaises(SystemExit) as caught:
            V.verdict('VERIFY_REPLAY ' + json.dumps(out, default=str))
        self.assertIn('no READY build in 7 days', str(caught.exception))

    def test_a_an_unreadable_age_is_red_never_fresh(self):
        with self.assertRaises(SystemExit) as caught:
            V.verdict(_line(newest_ready_at='yesterday', results=_rows('PASS')))
        self.assertIn('newest_ready_at', str(caught.exception))

    def test_b_the_newest_ready_version_failing_is_red_although_older_ones_pass(self):
        with self.assertRaises(SystemExit) as caught:
            V.verdict(_line(results=_rows('FAIL', 'PASS', 'PASS', 'PASS')))
        self.assertIn('does not pass', str(caught.exception))
        self.assertIn('v0', str(caught.exception))

    def test_b_end_to_end_a_broken_newest_ready_site_is_red(self):
        out, _, _, _ = _replay(ready_only_rows=(BROKEN, READY_SITE, READY_GAME), all_rows=ALL_VERSIONS)
        self.assertEqual([r['status'] for r in out['results']], ['FAIL', 'PASS', 'PASS'])
        with self.assertRaises(SystemExit) as caught:
            V.verdict('VERIFY_REPLAY ' + json.dumps(out, default=str))
        self.assertIn(BROKEN, str(caught.exception))

    def test_c_more_than_half_failing_is_red_and_exactly_half_is_not(self):
        with self.assertRaises(SystemExit) as caught:
            V.verdict(_line(results=_rows('PASS', 'FAIL', 'FAIL')))
        self.assertIn('more than half', str(caught.exception))
        self.assertIn('2 of 3', str(caught.exception))
        self.assertIn('1 fail', V.verdict(_line(results=_rows('PASS', 'FAIL'))))

    def test_every_fail_is_a_warning_with_its_version_and_gate_in_a_red_and_in_a_green_stage(self):
        green = V.evaluate(_line(results=_rows('PASS', 'FAIL')))
        red = V.evaluate(_line(results=_rows('PASS', 'FAIL', 'FAIL')))
        self.assertIsNone(green[0])
        self.assertEqual(len(green[2]), 1)
        self.assertEqual(len(red[2]), 2)
        self.assertTrue(red[2][0].startswith('::warning title=verify replay FAIL v1::'), red[2])
        self.assertIn('BEHAVIOR: gate 1 failed', red[2][0])


class TheMainOfTheVerdictScript(unittest.TestCase):
    """SF1 and SF2, on the script as the step runs it (a file in, stdout and the exit code out)."""

    def run_main(self, text):
        import contextlib
        import io
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'verify.txt'
            path.write_text(text + '\n', encoding='utf-8')
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = V.main(['verify_replay_verdict.py', str(path)])
        return code, out.getvalue().splitlines()

    def test_sf1_every_fail_is_printed_as_a_warning_in_a_green_run(self):
        code, lines = self.run_main(_line(results=_rows('PASS', 'FAIL')))
        self.assertEqual(code, 0)
        warnings = [x for x in lines if x.startswith('::warning ')]
        self.assertEqual(len(warnings), 1, lines)
        self.assertIn('verify replay FAIL v1', warnings[0])
        self.assertIn('BEHAVIOR: gate 1 failed', warnings[0])
        self.assertTrue(any(x.startswith('::notice title=verify replay evidence') for x in lines), lines)

    def test_sf1_every_fail_is_printed_as_a_warning_in_a_red_run(self):
        code, lines = self.run_main(_line(results=_rows('PASS', 'FAIL', 'FAIL')))
        self.assertEqual(code, 1)
        warnings = [x for x in lines if x.startswith('::warning ')]
        self.assertEqual(len(warnings), 2, lines)
        self.assertTrue(any(x.startswith('::error title=verify replay::') and 'more than half' in x for x in lines), lines)

    def test_sf2_the_seven_day_threshold_is_pinned(self):
        now = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)

        def at(age):
            return V.evaluate(_line(newest_ready_at=(now - age).isoformat(), results=_rows('PASS')), now)[0]
        self.assertIn('no READY build in 7 days', at(timedelta(days=7, hours=12)))      # 7.5 days: red
        self.assertIsNone(at(timedelta(days=7)))                                          # exactly 7 days: green
        self.assertIn('no READY build in 7 days', at(timedelta(days=7, seconds=1)))      # one second over: red
        self.assertIsNone(at(timedelta(days=6, hours=12)))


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
        self.assertIn('READY versions replayed', V.verdict('VERIFY_REPLAY ' + json.dumps(out, default=str)))

    def test_the_verdict_still_refuses_what_it_refused_before(self):
        def refused(text, *words):
            with self.assertRaises(SystemExit) as caught:
                V.verdict(text)
            for w in words:
                self.assertIn(w, str(caught.exception))
        refused(_line(results=_rows('FAIL')), 'does not pass')
        refused(_line(results=_rows('PASS', 'ERROR')), 'did not finish')
        refused(_line(results=[]), 'no READY version')
        refused('{}', 'Expected one verification replay report')
        refused(_line(results=None), 'no results list')                          # not a list: refused, not a crash
        refused(_line(results='PASS'), 'no results list')
        refused('VERIFY_REPLAY ' + json.dumps({'results': _rows('PASS')}), 'no no_ready_versions field, old image?')

    def test_the_workflow_runs_the_verdict_script_and_its_path_resolves_from_the_jobs_directory(self):
        import posixpath
        import yaml
        text = (ROOT / '.github' / 'workflows' / 'postdeploy-checks.yml').read_text('utf-8')
        self.assertIn('verify_replay_verdict.py "$RUNNER_TEMP/verify.txt"', text)
        self.assertNotIn('lacks positive version evidence or did not finish', text)
        doc = yaml.safe_load(text)
        job = doc['jobs']['checks']
        step = next(s for s in job['steps'] if s.get('name', '').startswith('Confirm replay completed'))
        wd = job['defaults']['run']['working-directory']
        self.assertTrue(wd.endswith('/infra/worker-host'), wd)
        relative = re.search(r'python3 (\S+verify_replay_verdict\.py)', step['run']).group(1)
        self.assertEqual(posixpath.normpath(posixpath.join(wd, relative)), wd[:-len('/infra/worker-host')] + '/scripts/verify_replay_verdict.py')
        self.assertTrue((ROOT / 'scripts' / 'verify_replay_verdict.py').is_file())

    def test_the_selection_orders_newest_first_and_picks_its_build_deterministically(self):
        from omni_prod import gate_replay
        flat = ' '.join(gate_replay._READY_VERSIONS_SQL.split())
        self.assertTrue(flat.endswith('ORDER BY v.created_at DESC LIMIT %s'), flat)
        self.assertIn('ORDER BY b.finished_at DESC NULLS LAST, b.id DESC LIMIT 1) rb ON TRUE', flat)
        self.assertNotIn('LEFT JOIN LATERAL', flat)


if __name__ == '__main__':
    unittest.main()
