"""V10 repair-quality map, task 1 (2026-12-20): the repair loop recognises "the same failure" and changes strategy. By the
owner's order of 2026-12-20 the default reach is the OWNER's account; OMNI_REPAIR_STRATEGY=all (explicit) reaches every
account, and the tests below run the loop under that value to prove the mechanism, not because it is the default (docs/v10/REPAIR_QUALITY_MAP_HE.md, section A1 items 1-4; STATUS.md:1283: 48 builds with
repair rounds in 30 days, 21 of them stopped on no_progress).

Real here: AutonomousProductEngine (the loop production runs), pricing.repair_strategy, worker_tasks.install_repair_strategy
and repair_strategy_evidence, the checkpoint round trip (ResumePoint). The replay of bld_590d9bc2 reuses tests/test_build_rescue
(the real gates G3/G10/G5, the real generated-image transform, the app's own tests run in a subprocess) with a CUSTOMER
account. RECONSTRUCTED, not production's: the scripted repair model and the loop scenarios (executor and repairer are
functions of the repository text); the replay's page text, as test_build_rescue says. What this proves is the loop's
decisions on those inputs; it does not prove what a production model would write, and no production build was read.
"""
from __future__ import annotations

import ast
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from omni_prod import asset_markers, generated_images as G, pricing, worker_tasks
from omni_prod.autonomous_core import (STRATEGY_IDLE_ROUNDS, STRATEGY_STUCK_ROUNDS, AcceptanceFailure,
                                       AutonomousProductEngine, ExecutionReport, ResumePoint, _other_failures_first,
                                       _strategy_step, stable_failure_key)
from omni_prod.product_spec import AcceptanceCriterion, ProductSpec, Requirement
from omni_prod.repository_patch import FilePatch
from omni_prod.skill_units import gate as skill_gate
from tests import test_build_rescue as R

OWNER = pricing.OWNER_ACCOUNT_ID
CUSTOMER = 'usr_customer_not_the_owner'
SPEC = ProductSpec(title='t', summary='s', stack=('python',), requirements=(Requirement('R1', 'x'),),
                   acceptance=(AcceptanceCriterion('A1', 'R1', 'one'), AcceptanceCriterion('A2', 'R1', 'two'),
                               AcceptanceCriterion('A3', 'R1', 'three')))


def env(flag):
    return mock.patch.dict(os.environ, {'OMNI_REPAIR_STRATEGY': flag, 'OMNI_BUILD_RESCUE': 'off'})


class StableKey(unittest.TestCase):
    NODE = 'tests/test_app.py::test_a26_copy_quality'

    def test_the_same_test_with_the_same_text_is_the_same_failure_whatever_the_prefix_or_spacing(self):
        a = stable_failure_key('A26', f"{self.NODE} - AssertionError: assert '2026-12-14' is None")
        b = stable_failure_key('A26', f"FAILED  {self.NODE}  -  AssertionError:   assert '2026-12-14'   is None")
        self.assertEqual(a, b)
        self.assertEqual(a, ('A26', f"test:{self.NODE}|AssertionError|assert '2026-12-14' is None"))

    def test_another_asserted_value_or_assertion_is_another_failure(self):
        """Review of #816, finding 1 (twice): 404 == 200, then 3 == 5, then 7 == 9 are three steps, not one failure; the
        strategy may never end a build that main would pass."""
        keys = [stable_failure_key('A26', f"{self.NODE} - AssertionError: assert {a} == {b}")
                for a, b in ((404, 200), (3, 5), (7, 9))]
        self.assertEqual(len(set(keys)), 3)
        self.assertNotEqual(keys[0], stable_failure_key('A26', f"{self.NODE} - AssertionError: assert 'ab' in 'xyz'"))

    def test_a_temp_path_a_timestamp_or_an_address_inside_a_test_failure_is_not_a_new_failure(self):
        a = stable_failure_key('A1', 'tests/t.py::test_x - OSError: no file at /tmp/run-ab/app.py on 2026-12-20T01:02:03Z 0xdeadbeef01')
        b = stable_failure_key('A1', 'tests/t.py::test_x - OSError: no file at /tmp/run-cd/app.py on 2026-12-20T09:59:59Z 0xcafebabe02')
        self.assertEqual(a, b)

    def test_another_exception_or_another_test_or_another_check_is_another_failure(self):
        base = stable_failure_key('A26', f'{self.NODE} - AssertionError: x')
        self.assertNotEqual(base, stable_failure_key('A26', f'{self.NODE} - KeyError: x'))
        self.assertNotEqual(base, stable_failure_key('A26', 'tests/test_app.py::test_a27_hours - AssertionError: x'))
        self.assertNotEqual(base, stable_failure_key('A27', f'{self.NODE} - AssertionError: x'))

    def test_only_run_to_run_noise_is_masked(self):
        a = stable_failure_key('preview', 'GET / returned 500 at /tmp/build-ab12/app.py:41 on 2026-12-20T01:02:03Z')
        b = stable_failure_key('preview', 'GET / returned 500 at /tmp/build-cd34/app.py:41 on 2026-12-20T07:08:09Z')
        self.assertEqual(a, b)
        self.assertNotEqual(a, stable_failure_key('preview', 'GET / returned 404 at /tmp/build-ab12/app.py:41'))
        total = lambda t: stable_failure_key('T', f'==== 1 failed, 2 passed in {t}s ====')
        self.assertEqual(total('1.20'), total('87.65'))                     # pytest's own total run time

    def test_what_the_repair_may_have_changed_is_never_masked(self):
        """Review of #816, round four: lint on other lines, a performance assert at 4.2s then 2.5s then 1.4s, hashes,
        line numbers in a traceback and ids described as content are steps of a repair, not one failure."""
        different = [
            [('lint', 'templates/index.html:12:5 unclosed tag'), ('lint', 'templates/index.html:40:3 unclosed tag'),
             ('lint', 'templates/index.html:77:1 unclosed tag')],
            [('A1', 'tests/t.py::test_perf - AssertionError: assert 4.2s<=1s'),
             ('A1', 'tests/t.py::test_perf - AssertionError: assert 2.5s<=1s'),
             ('A1', 'tests/t.py::test_perf - AssertionError: assert 1.4s<=1s')],
            [('A2', 'checksum 3f2a9c4e1b7d8a60 differs'), ('A2', 'checksum 9b1d2e3f4a5c6d70 differs')],
            [('A3', 'NameError: name x is not defined at app.py:12'), ('A3', 'NameError: name x is not defined at app.py:44')],
            [('A4', 'request bld_590d9bc2aa not found'), ('A4', 'request bld_77ee11cc00 not found')],
            [('A5', 'page took 4.2 seconds, wanted 1'), ('A5', 'page took 2.5 seconds, wanted 1')],
            # the app's own folder is not a temp path: three different missing files, one after another
            [('A6', "tests/t.py::test_x - FileNotFoundError: [Errno 2] No such file or directory: '/workspace/static/logo.png'"),
             ('A6', "tests/t.py::test_x - FileNotFoundError: [Errno 2] No such file or directory: '/workspace/templates/index.html'"),
             ('A6', "tests/t.py::test_x - FileNotFoundError: [Errno 2] No such file or directory: '/workspace/data/menu.json'")],
        ]
        for group in different:
            keys = {stable_failure_key(a, m) for a, m in group}
            self.assertEqual(len(keys), len(group), group)

    def test_idempotent(self):
        for aid, msg in (('A26', f'{self.NODE} - AssertionError: assert 1 == 2'),
                         ('preview', 'boom after 3.2s at /tmp/x/app.py:41 line 7 0xdeadbeef'), ('G3', 'plain message')):
            once = stable_failure_key(aid, msg)
            self.assertEqual(stable_failure_key(*once), once)

    def test_plain_messages_are_kept(self):
        self.assertEqual(stable_failure_key('A1', 'm'), ('A1', 'm'))        # test_repair_fingerprint's own example


class FlagIsStrict(unittest.TestCase):
    def test_owner_is_the_default_and_no_customer_account_is_reached(self):
        with mock.patch.dict(os.environ, {}):
            os.environ.pop('OMNI_REPAIR_STRATEGY', None)
            self.assertTrue(pricing.repair_strategy(OWNER))
            self.assertFalse(pricing.repair_strategy(CUSTOMER))
            self.assertFalse(pricing.repair_strategy(None))
            engine = bare_engine()
            self.assertFalse(worker_tasks.install_repair_strategy(engine, {'user_id': CUSTOMER}))
            self.assertNotIn('repair_strategy', vars(engine))
            self.assertTrue(worker_tasks.install_repair_strategy(bare_engine(), {'user_id': OWNER}))

    def test_all_reaches_every_account_only_when_the_owner_turns_it_on(self):
        with env('all'):
            self.assertTrue(pricing.repair_strategy(CUSTOMER))
            self.assertTrue(pricing.repair_strategy(None))

    def test_owner_and_off(self):
        with env('owner'):
            self.assertTrue(pricing.repair_strategy(OWNER))
            self.assertFalse(pricing.repair_strategy(CUSTOMER))
        with env('off'):
            self.assertFalse(pricing.repair_strategy(OWNER))
            self.assertFalse(pricing.repair_strategy(CUSTOMER))

    def test_an_unknown_value_raises(self):
        for raw in ('on', '1', 'true', 'ALL', 'founder', ''):
            with env(raw), self.assertRaises(ValueError):
                pricing.repair_strategy(OWNER)


def bare_engine(**kw):
    return AutonomousProductEngine(architect=mock.Mock(), generator=mock.Mock(), repairer=mock.Mock(),
                                   executor=mock.Mock(), **kw)


class Installer(unittest.TestCase):
    def test_a_customer_gets_the_loop_switch_and_nothing_of_the_owner_rescue(self):
        engine = bare_engine()
        with env('all'):
            self.assertTrue(worker_tasks.install_repair_strategy(engine, {'user_id': CUSTOMER}))
            self.assertFalse(worker_tasks.install_build_rescue(engine, {'user_id': CUSTOMER}))
        self.assertIs(engine.repair_strategy, True)
        self.assertNotIn('build_rescue', vars(engine))                  # images and phone-pattern stay the owner's
        self.assertEqual(worker_tasks.repair_strategy_evidence(engine), {'events': []})

    def test_off_installs_nothing_and_leaves_no_evidence(self):
        engine = bare_engine()
        with env('off'):
            self.assertFalse(worker_tasks.install_repair_strategy(engine, {'user_id': CUSTOMER}))
        self.assertNotIn('repair_strategy', vars(engine))
        self.assertIsNone(worker_tasks.repair_strategy_evidence(engine))

    def test_off_is_a_real_kill_switch_even_with_the_owner_rescue_on(self):
        """Review of #816, finding 3: install_build_rescue sets the loop switch; the flag's 'off' must clear it."""
        engine = bare_engine()
        with mock.patch.dict(os.environ, {'OMNI_BUILD_RESCUE': 'owner', 'OMNI_REPAIR_STRATEGY': 'off'}):
            self.assertTrue(worker_tasks.install_build_rescue(engine, {'user_id': OWNER}))
            self.assertIs(engine.repair_strategy, True)
            self.assertFalse(worker_tasks.install_repair_strategy(engine, {'user_id': OWNER}))
        self.assertFalse(getattr(engine, 'repair_strategy', False))
        self.assertIsNone(worker_tasks.repair_strategy_evidence(engine))
        self.assertEqual(engine._failure_key('A1', 'x after 3s'), ('A1', 'x after 3s'))      # the old exact identity

    def test_an_unknown_flag_fails_the_build_loudly(self):
        with env('maybe'), self.assertRaises(ValueError):
            worker_tasks.install_repair_strategy(bare_engine(), {'user_id': CUSTOMER})

    def test_the_real_build_path_installs_it(self):
        """The worker's build function calls install_repair_strategy next to install_build_rescue (a source check: the
        build function itself needs a database and a sandbox, which this test does not have)."""
        tree = ast.parse(Path(worker_tasks.__file__).read_text(encoding='utf-8'))
        homes = {}
        for fn in (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)):
            names = {c.func.id for c in ast.walk(fn) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)}
            for wanted in ('install_build_rescue', 'install_repair_strategy'):
                if wanted in names and fn.name != wanted:
                    homes.setdefault(wanted, set()).add(fn.name)
        self.assertTrue(homes.get('install_repair_strategy'), homes)
        self.assertEqual(homes['install_repair_strategy'], homes['install_build_rescue'])

    def test_the_evidence_is_json(self):
        engine = bare_engine()
        engine.repair_strategy = True
        engine.repair_strategy_events = [{'round': 3, 'event': 'switched', 'resisted': 'A1', 'why': 'x'}]
        json.dumps(worker_tasks.repair_strategy_evidence(engine))


# ---------------------------------------------------------------- the loop, on scripted executor and repairer

class Gen:
    def __init__(self, first):
        self.first = first

    def generate(self, spec):
        return (FilePatch('app.py', self.first),)


class Architect:
    def create_spec(self, prompt):
        return SPEC


class Exec:
    """The sandbox's verdict as a function of app.py's text: states[text] -> [(acceptance_id, message), ...]."""

    def __init__(self, table):
        self.table, self.runs = table, 0

    def execute(self, *, repository, spec):
        self.runs += 1
        rows = self.table[repository['app.py']]
        return ExecutionReport(not rows, tuple(AcceptanceFailure(a, m) for a, m in rows), '')


class Repairer:
    """The repair model: the next text after the current one (a function of app.py), and what it was told."""

    def __init__(self, nxt):
        self.nxt, self.calls, self.told = nxt, 0, []

    def repair(self, *, spec, repo_summary, failures):
        self.calls += 1
        self.told.append([f['acceptance_id'] for f in failures])
        if isinstance(self.nxt, (list, tuple)):          # a model that answers with a new version each time, from any state
            return (FilePatch('app.py', self.nxt[self.calls - 1]),)
        return (FilePatch('app.py', self.nxt[repo_summary['_repository']['app.py']]),)


def run_loop(table, nxt, *, strategy, first='v0', retries=0, hook=None, resume=None, rounds=6):
    exe, rep = Exec(table), Repairer(nxt)
    engine = AutonomousProductEngine(architect=Architect(), generator=Gen(first), repairer=rep, executor=exe,
                                     max_repair_rounds=rounds, repair_ceiling=rounds)
    engine.no_progress_retries = retries
    if hook is not None:
        engine.checkpoint_hook = hook
    with env('all' if strategy else 'off'):
        worker_tasks.install_repair_strategy(engine, {'user_id': CUSTOMER})
        result = engine.build('x', resume=resume)
    return engine, result, rep, exe


def a1(n):
    return ('A1', f'tests/test_app.py::test_a1 - AssertionError: assert {n} == 5')


# one failing test whose assertion VALUE changes with every repair: not "the same failure" (it may be progress), so the
# strategy pays exactly what main pays
SAME_TEST = {f'v{i}': [a1(i)] for i in range(8)}
SAME_TEST_NEXT = {f'v{i}': f'v{i + 1}' for i in range(8)}
# one failing test whose text differs only by run-to-run noise (a temp path, a timestamp)
SAME_FAILURE = {f'v{i}': [('A1', f'tests/test_app.py::test_a1 - OSError: no file at /tmp/run{i}/app.py:41 on 2026-12-20T01:0{i}:00Z')]
                for i in range(8)}
# three asserts of one shape, each fixed in turn (the review's case): progress, the build passes
SAME_SHAPE = {'v0': [a1(404)], 'v1': [a1(3)], 'v2': [a1(7)], 'v3': []}
# a candidate that always breaks a lower stage as well (worse than the kept version) with the same message save the temp path
DISCARDS = {'v0': [('A1', 'unit tests failed')], **{f'v{i}': [('A1', 'unit tests failed'), ('B1', f'build failed at /tmp/run{i}/x')]
                                                  for i in range(1, 8)}}

# A, B, A, B ... and then it passes: an oscillation that ends in success (review of #816: the strategy may not end it)
def _a(i):
    return ('A1', f'GET / failed after {i}.5s')


OSC_AB = {'v0': [_a(0)], 'v1': [('A2', 'form does not save')], 'v2': [_a(2)], 'v3': [('A2', 'form does not save')], 'v4': []}
OSC_ABC = {'v0': [_a(0)], 'v1': [('A2', 'form does not save')], 'v2': [_a(2)], 'v3': [('A3', 'other')], 'v4': []}
# the known price of the idle stop (it is main's own rule with OMNI_BUILD_RESCUE=owner): the kept version's failing set
# never improves, every candidate is discarded for a different reason, and the fifth candidate would have passed
IDLE_PRICE = {'v0': [('A1', 'stuck'), ('A2', 'x')],
              **{f'v{i}': [('A1', 'stuck'), ('A2', 'x'), ('B1', f'build failed value {i}')] for i in range(1, 5)}, 'v5': []}
# the known price of the same-failure stop: the same failure three times, text differing only by temp path and timestamp
SAME_THEN_PASS = {'v0': SAME_FAILURE['v0'], 'v1': SAME_FAILURE['v1'], 'v2': SAME_FAILURE['v2'], 'v3': []}

# real progress: one more check fixed every round
PROGRESS = {'v0': [('A1', 'a after 1.1s'), ('A2', 'b after 1.2s'), ('A3', 'c after 1.3s')],
            'v1': [('A2', 'b after 2.2s'), ('A3', 'c after 2.3s')], 'v2': [('A3', 'c after 3.3s')], 'v3': []}


class SameFailureWithVolatileText(unittest.TestCase):
    def test_on_stops_at_once_off_pays_every_round(self):
        _, on, rep_on, _ = run_loop(SAME_FAILURE, SAME_TEST_NEXT, strategy=True)
        _, off, rep_off, _ = run_loop(SAME_FAILURE, SAME_TEST_NEXT, strategy=False)
        self.assertEqual((on.status, on.stop_reason, rep_on.calls), ('failed', 'no_progress_same_failure', 1))
        self.assertEqual((off.stop_reason, rep_off.calls), ('max_repair_rounds', 6))      # the old loop, unchanged
        self.assertLessEqual(rep_on.calls, rep_off.calls)                                 # never more model calls

    def test_the_second_chance_stays_the_same_ceiling(self):
        _, on, rep_on, _ = run_loop(SAME_FAILURE, SAME_TEST_NEXT, strategy=True, retries=1)
        self.assertEqual((on.stop_reason, rep_on.calls), ('no_progress_same_failure', 2))  # one extra round, as before

    def test_a_changing_value_is_paid_exactly_as_main_pays(self):
        _, on, rep_on, _ = run_loop(SAME_TEST, SAME_TEST_NEXT, strategy=True)
        _, off, rep_off, _ = run_loop(SAME_TEST, SAME_TEST_NEXT, strategy=False)
        self.assertEqual((on.stop_reason, rep_on.calls), (off.stop_reason, rep_off.calls))


class IdenticalDiscardsStopAsMainDoes(unittest.TestCase):
    """Review of #816, finding 2: two discarded candidates that fail the same way end the loop (main's rule, 2 calls); the
    strategy never defers that stop, so it never pays more than main."""

    def test_two_identical_discards_stop_at_two_calls(self):
        fresh = [f'v{i}' for i in range(1, 8)]
        engine, result, rep, _ = run_loop(DISCARDS, fresh, strategy=True)
        _, off, rep_off, _ = run_loop(DISCARDS, fresh, strategy=False)
        self.assertEqual((result.stop_reason, rep.calls), ('no_progress_same_failure', 2))
        self.assertIn('exactly the same way', engine.trace[-1]['stopped'])
        self.assertLessEqual(rep.calls, rep_off.calls)
        self.assertEqual(off.stop_reason, 'max_repair_rounds')              # without the strategy the temp paths differ


# fixing one assert of a test reaches the NEXT assert of the same test (the review's case): progress, not the same failure
NEXT_ASSERT = {'v0': [('A1', 'tests/test_app.py::test_a1 - AssertionError: assert 5 == 6')],
               'v1': [('A1', "tests/test_app.py::test_a1 - AssertionError: assert 'ab' in 'xyz'")], 'v2': []}


class NextAssertOfTheSameTestIsProgress(unittest.TestCase):
    def test_the_build_goes_on_and_passes_with_the_strategy_on_and_off(self):
        nxt = {'v0': 'v1', 'v1': 'v2'}
        for strategy in (True, False):
            _, result, rep, _ = run_loop(NEXT_ASSERT, nxt, strategy=strategy)
            self.assertEqual((result.status, rep.calls), ('ready', 2), strategy)

    def test_asserts_of_one_shape_with_other_values_are_steps_not_one_failure(self):
        """The review's case (404 == 200, then 3 == 5, then 7 == 9): main passes in 3 calls, so must the strategy, even
        with no second chance (retries=0) and with one (retries=1, production's value)."""
        nxt = {'v0': 'v1', 'v1': 'v2', 'v2': 'v3'}
        for retries in (0, 1):
            _, on, rep_on, _ = run_loop(SAME_SHAPE, nxt, strategy=True, retries=retries)
            _, off, rep_off, _ = run_loop(SAME_SHAPE, nxt, strategy=False, retries=retries)
            self.assertEqual((on.status, rep_on.calls), ('ready', 3), retries)
            self.assertEqual((off.status, rep_off.calls), ('ready', 3), retries)


# round four of the review: lint errors that move from line to line, and a performance assert that improves each round
WORKSPACE = {'v0': [('A1', "tests/t.py::test_x - FileNotFoundError: No such file or directory: '/workspace/static/logo.png'")],
             'v1': [('A1', "tests/t.py::test_x - FileNotFoundError: No such file or directory: '/workspace/templates/index.html'")],
             'v2': [('A1', "tests/t.py::test_x - FileNotFoundError: No such file or directory: '/workspace/data/menu.json'")],
             'v3': []}
LINT = {'v0': [('lint', 'templates/index.html:12:5 unclosed tag')], 'v1': [('lint', 'templates/index.html:40:3 unclosed tag')],
        'v2': [('lint', 'templates/index.html:77:1 unclosed tag')], 'v3': []}
PERF = {'v0': [('A1', 'tests/t.py::test_perf - AssertionError: assert 4.2s<=1s')],
        'v1': [('A1', 'tests/t.py::test_perf - AssertionError: assert 2.5s<=1s')],
        'v2': [('A1', 'tests/t.py::test_perf - AssertionError: assert 1.4s<=1s')], 'v3': []}


class ProgressThatLooksLikeTheSameFailure(unittest.TestCase):
    def test_lint_on_other_lines_and_a_better_timing_are_paid_as_main_pays_them(self):
        nxt = {'v0': 'v1', 'v1': 'v2', 'v2': 'v3'}
        for name, table in (('lint', LINT), ('perf', PERF), ('workspace', WORKSPACE)):
            for retries in (0, 1):
                _, on, rep_on, _ = run_loop(table, nxt, strategy=True, retries=retries)
                _, off, rep_off, _ = run_loop(table, nxt, strategy=False, retries=retries)
                self.assertEqual((on.status, rep_on.calls), ('ready', 3), (name, retries))
                self.assertEqual((off.status, rep_off.calls), ('ready', 3), (name, retries))


class OscillationEndingInSuccess(unittest.TestCase):
    """Review of #816, round three: a failure set that returns after another round is NOT a stop (main passes these)."""

    def test_the_strategy_pays_what_main_pays_and_passes(self):
        nxt = {f'v{i}': f'v{i + 1}' for i in range(6)}
        for name, table in (('A,B,A,B,pass', OSC_AB), ('A,B,A,C,pass', OSC_ABC)):
            for retries in (0, 1):
                _, on, rep_on, _ = run_loop(table, nxt, strategy=True, retries=retries)
                _, off, rep_off, _ = run_loop(table, nxt, strategy=False, retries=retries)
                self.assertEqual((on.status, rep_on.calls), ('ready', 4), (name, retries))
                self.assertEqual((off.status, rep_off.calls), ('ready', 4), (name, retries))

    def test_real_progress_is_never_stopped(self):
        nxt = {'v0': 'v1', 'v1': 'v2', 'v2': 'v3'}
        engine, result, rep, _ = run_loop(PROGRESS, nxt, strategy=True)
        self.assertEqual((result.status, result.stop_reason, result.repair_rounds), ('ready', 'passed', 3))
        self.assertEqual(getattr(engine, 'repair_strategy_events', []), [])


class KnownPrice(unittest.TestCase):
    """What the strategy costs, pinned and said (review of #816, round three): two cases where it ends a build that main
    (without the owner rescue) would have passed later. The first is main's own rule when OMNI_BUILD_RESCUE=owner is on;
    which value production has is not known to this task."""

    def test_the_idle_stop_ends_a_build_main_passes_on_the_fifth_call(self):
        fresh = [f'v{i}' for i in range(1, 8)]
        engine, on, rep_on, _ = run_loop(IDLE_PRICE, fresh, strategy=True)
        _, off, rep_off, _ = run_loop(IDLE_PRICE, fresh, strategy=False)
        self.assertEqual((on.status, on.stop_reason, rep_on.calls), ('failed', 'no_progress_same_failure', 4))
        self.assertEqual([e['event'] for e in engine.repair_strategy_events], ['switched', 'stopped'])
        self.assertEqual((off.status, rep_off.calls), ('ready', 5))

    def test_the_same_failure_with_only_a_temp_path_changed_stops_where_main_goes_on_and_passes(self):
        nxt = {f'v{i}': f'v{i + 1}' for i in range(6)}
        _, on, rep_on, _ = run_loop(SAME_THEN_PASS, nxt, strategy=True)
        _, off, rep_off, _ = run_loop(SAME_THEN_PASS, nxt, strategy=False)
        self.assertEqual((on.status, on.stop_reason, rep_on.calls), ('failed', 'no_progress_same_failure', 1))
        self.assertEqual((off.status, rep_off.calls), ('ready', 3))


class Resume(unittest.TestCase):
    def test_a_resumed_build_stops_where_the_whole_one_does(self):
        seen = []
        _, whole, rep_whole, _ = run_loop(SAME_FAILURE, SAME_TEST_NEXT, strategy=True, retries=1,
                                          hook=lambda stage, payload: seen.append((stage, payload)))
        payload = [p for s, p in seen if s == 'round'][1]                  # after repair round 1
        loop = json.loads(json.dumps(payload['loop']))                     # JSON only
        point = ResumePoint('round', payload['spec'], 1, json.loads(json.dumps(payload['repository'])), loop)
        _, result, rep, _ = run_loop(SAME_FAILURE, SAME_TEST_NEXT, strategy=True, retries=1, resume=point)
        self.assertEqual((whole.stop_reason, rep_whole.calls), ('no_progress_same_failure', 2))
        self.assertEqual((result.stop_reason, rep.calls), ('no_progress_same_failure', 1))     # the second call only

    def test_a_strategy_state_stored_with_raw_keys_is_read_through_the_stable_key(self):
        engine = bare_engine()
        engine.trace = []
        stale = AcceptanceFailure('A1', 'tests/test_app.py::test_a1 - OSError: no file at /tmp/run1/app.py')
        strat = {'stuck': 0, 'idle': 0, 'switched': None, 'last': [['A1', stale.message]], 'head': ['A1', stale.message]}
        now = AcceptanceFailure('A1', 'tests/test_app.py::test_a1 - OSError: no file at /tmp/run9/app.py')
        report = ExecutionReport(False, (now,))
        _strategy_step(engine, strat, 1, [now], report)
        self.assertEqual(strat['stuck'], 1)                                  # the same failure, not a "new best version"


class BoundedAndSaid(unittest.TestCase):
    def test_a_loop_whose_failures_keep_changing_is_still_bounded_by_the_round_ceiling(self):
        # the failing check's text changes in a way no key may ignore (a different value each round): not "the same
        # failure", so only the plan's ceiling ends it -- the strategy never adds a round, and the result says why
        table = {f'v{i}': [('A1', 'stuck'), ('A2', f'other {i}')] for i in range(8)}
        _, result, rep, _ = run_loop(table, SAME_TEST_NEXT, strategy=True)
        self.assertEqual((result.status, result.stop_reason, rep.calls), ('failed', 'max_repair_rounds', 6))

    def test_the_single_resisted_failure_is_told_to_look_for_another_cause(self):
        failures = [{'acceptance_id': 'A1', 'message': 'tests/test_app.py::test_a1 - AssertionError: assert 3 == 5',
                     'evidence': ''}]
        strat = {'stuck': 2, 'idle': 0, 'switched': 3, 'last': [], 'head': list(stable_failure_key('A1', failures[0]['message']))}
        out = _other_failures_first(failures, strat)
        self.assertEqual([f['acceptance_id'] for f in out], ['A1', 'NO_PROGRESS'])
        self.assertIn('different cause', out[-1]['message'])

    def test_the_bounds_are_the_ones_the_owner_rescue_had(self):
        self.assertEqual((STRATEGY_STUCK_ROUNDS, STRATEGY_IDLE_ROUNDS), (2, 2))


# ---------------------------------------------------------------- the owner's build, replayed for a customer

def customer_replay(*, strategy: bool, stubborn: bool):
    sandbox, repairer = R.LocalSandbox(), R.ScriptedRepairer(stubborn)
    engine = AutonomousProductEngine(architect=R.Architect(), generator=R.Generator(), repairer=repairer,
                                     executor=sandbox, max_repair_rounds=6, repair_ceiling=6)
    engine.no_progress_retries = 1
    imgs = R.images()
    engine.repository_transform = G._Transform(None, imgs)
    engine.executor = G.GeneratedImagesExecutor(engine.executor, imgs, frozenset({'cap-hero'}))
    asset_markers.install(engine)
    flags = {'OMNI_ROUND_PREFLIGHT': '0', 'OMNI_BUILD_RESCUE': 'off', 'OMNI_REPAIR_STRATEGY': 'all' if strategy else 'off',
             **{f'OMNI_GATE_{g}': 'block' for g in R.REAL_GATES}}
    with mock.patch.dict(os.environ, flags):
        for g in R.REAL_GATES:
            skill_gate.install(engine, g)
        worker_tasks.install_build_rescue(engine, {'user_id': CUSTOMER})
        worker_tasks.install_repair_strategy(engine, {'user_id': CUSTOMER})
        result = engine.build(R.BRIEF)
    return engine, result, repairer


class CustomerReplayOfBld590d9bc2(unittest.TestCase):
    """production's symptom for a customer (STATUS.md:267): every round repairs the same first failure."""

    def test_off_repairs_the_same_first_failure_six_times(self):
        _, result, repairer = customer_replay(strategy=False, stubborn=False)
        self.assertEqual(set(repairer.firsts), {'A26'})
        self.assertEqual((result.stop_reason, repairer.calls), ('max_repair_rounds', 6))

    def test_on_changes_target_for_a_customer_and_never_calls_more(self):
        engine, result, repairer = customer_replay(strategy=True, stubborn=False)
        _, _, off = customer_replay(strategy=False, stubborn=False)
        self.assertGreater(len(set(repairer.firsts)), 1, repairer.firsts)      # it stopped repairing only A26
        self.assertEqual(engine.repair_strategy_events[0]['event'], 'switched')
        self.assertEqual(engine.repair_strategy_events[0]['resisted'], 'A26')
        self.assertLessEqual(repairer.calls, off.calls)
        self.assertLessEqual(result.repair_rounds, 6)

    def test_on_ends_a_stubborn_customer_build_sooner_on_its_best_version(self):
        engine, result, repairer = customer_replay(strategy=True, stubborn=True)
        _, _, off = customer_replay(strategy=False, stubborn=True)
        self.assertEqual([e['event'] for e in engine.repair_strategy_events], ['switched', 'stopped'])
        self.assertEqual(result.stop_reason, 'no_progress_same_failure')
        self.assertLess(repairer.calls, off.calls)
        # 4 calls: the same as main with the owner switch (test_build_rescue pins 4 rounds), 6 with the switch off
        self.assertEqual((repairer.calls, off.calls), (4, 6))
        self.assertEqual(worker_tasks.repair_strategy_evidence(engine)['events'][0]['event'], 'switched')
        self.assertIn('"2026-12-14"', result.repository['pages.py'])           # the best version, round 0's page


if __name__ == '__main__':
    unittest.main()
