"""Negative-controls tooling, warehouse 139, 161, 162 (owner order 2026-11-29).

139: a control that expects a test which skips without Chromium, and names no environment, is "DID NOT RUN" in v24-ci (four
     times in two days: #558, #573, #569, #568). The set of such tests is derived from the test code.
161: /tmp/nc-* copies of a killed run stayed on the machine (the `finally` does not run on SIGKILL).
162: a control whose expected test already fails WITHOUT the mutation proved nothing and was shown as PASS.
"""
import importlib.util
import json
import os
import pathlib
import shutil
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('nc_tooling', ROOT / 'scripts' / 'run_negative_controls.py')
nc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(nc)

GATE_DECORATOR = textwrap.dedent('''
    import os, unittest
    HAVE_BROWSER = bool(os.environ.get('OMNI_CHROMIUM'))

    @unittest.skipUnless(HAVE_BROWSER, 'needs Chromium')
    class Browser(unittest.TestCase):
        def test_needs_chromium(self): pass

    class Plain(unittest.TestCase):
        def test_plain(self): pass
        def test_skips_inside(self):
            if not HAVE_BROWSER:
                self.skipTest('no browser')
''')


def control(targets, expect, **extra):
    return {'id': 'NC1', 'what': 'x', 'mutations': [{'file': 'lib.py', 'old': 'a', 'new': 'b'}],
            'targets': targets, 'expect_failed': expect, **extra}


class BrowserControlsAreMarked(unittest.TestCase):
    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp())
        (self.root / 'tests').mkdir()
        (self.root / 'tests' / 'test_b.py').write_text(GATE_DECORATOR)
        self.specs = self.root / 'specs'
        self.specs.mkdir()

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def check(self, c):
        (self.specs / 's.json').write_text(json.dumps({'pr': 's', 'controls': [c]}))
        return nc.check_browser_marked(self.specs, self.root)

    def test_the_gated_tests_are_derived_from_the_code(self):
        self.assertEqual(nc.browser_gated_tests(self.root / 'tests' / 'test_b.py'), {'test_needs_chromium', 'test_skips_inside'})

    def test_an_unmarked_control_on_a_gated_test_is_reported(self):
        found = self.check(control(['tests/test_b.py'], ['test_needs_chromium']))
        self.assertEqual(len(found), 1, found)
        self.assertIn('skip without Chromium', found[0])

    def test_a_skip_inside_the_test_counts(self):
        self.assertEqual(len(self.check(control(['tests/test_b.py'], ['test_skips_inside']))), 1)

    def test_a_test_that_never_skips_is_not_reported(self):
        self.assertEqual(self.check(control(['tests/test_b.py'], ['test_plain'])), [])

    def test_a_control_that_names_its_environment_is_not_reported(self):
        self.assertEqual(self.check(control(['tests/test_b.py'], ['test_needs_chromium'], envs=['browser'])), [])
        self.assertEqual(self.check(control(['tests/test_b.py'], ['test_needs_chromium'], expect_failed_browser=['test_needs_chromium'])), [])

    def test_a_module_that_collects_nothing_without_a_browser_is_gated_as_a_whole(self):
        (self.root / 'tests' / 'test_m.py').write_text('HAVE_BROWSER = False\nif not HAVE_BROWSER:\n    raise SystemExit\n')
        self.assertIsNone(nc.browser_gated_tests(self.root / 'tests' / 'test_m.py'))
        self.assertEqual(len(self.check(control(['tests/test_m.py'], ['test_anything']))), 1)

    def test_every_real_spec_is_marked(self):
        """The check on the repository itself: tests/negative_controls/hero_overlay_stacking.json NC2 was the one found."""
        self.assertEqual(nc.check_browser_marked(), [])


class AKilledRunLeavesNothingBehind(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def dead_pid(self):
        p = subprocess.Popen([sys.executable, '-c', 'pass'])
        p.wait()
        return p.pid

    def test_a_copy_of_a_dead_runner_is_removed_and_a_live_one_kept(self):
        dead, live = self.tmp / 'nc-dead', self.tmp / 'nc-live'
        for d, pid in ((dead, self.dead_pid()), (live, os.getpid())):
            d.mkdir()
            (d / '.nc-pid').write_text(str(pid))
        removed = nc.sweep_stale(str(self.tmp))
        self.assertEqual(removed, ['nc-dead'])
        self.assertFalse(dead.exists())
        self.assertTrue(live.exists())

    def test_a_copy_without_a_pid_is_removed_only_when_old(self):
        old, new = self.tmp / 'nc-old', self.tmp / 'nc-new'
        old.mkdir()
        new.mkdir()
        os.utime(old, (time.time() - 7200, time.time() - 7200))
        self.assertEqual(nc.sweep_stale(str(self.tmp)), ['nc-old'])
        self.assertTrue(new.exists())

    def test_a_copy_removed_by_a_sibling_during_the_sweep_is_skipped_not_a_crash(self):
        """CI runs NC_JOBS workers in one /tmp: a sibling that finishes removes its copy between the glob and the stat.
        (PR #597, nc-shards NC8: FileNotFoundError '/tmp/nc-...' out of sweep_stale.)"""
        ghost = self.tmp / 'nc-vanished'          # listed by the glob, gone by the time it is read
        with mock.patch.object(pathlib.Path, 'glob', lambda self, pat: [ghost]), \
                mock.patch.object(pathlib.Path, 'is_dir', lambda self: True):
            removed = nc.sweep_stale(str(self.tmp))
        self.assertEqual(removed, [])             # skipped: nothing was there to remove, and no exception

    def test_a_mutation_whose_old_equals_new_is_refused_loudly(self):
        repo = self.tmp / 'noop'
        repo.mkdir()
        (repo / 'lib.py').write_text('def gate(x):\n    return x > 0\n')
        (repo / 'test_lib.py').write_text('from lib import gate\n\ndef test_refuses():\n    assert not gate(-1)\n')
        old_root = nc.ROOT
        nc.ROOT = repo
        try:
            ok, detail = nc.run_control({'mutations': [{'file': 'lib.py', 'old': 'return x > 0', 'new': 'return x > 0'}],
                                         'targets': ['test_lib.py'], 'expect_failed': ['test_refuses']})
        finally:
            nc.ROOT = old_root
        self.assertFalse(ok)
        self.assertIn('the mutation changed nothing', detail)
        self.assertIn('old == new', detail)

    def test_something_that_is_not_a_copy_is_never_touched(self):
        other = self.tmp / 'other-dir'
        other.mkdir()
        os.utime(other, (0, 0))
        nc.sweep_stale(str(self.tmp))
        self.assertTrue(other.exists())

    def test_a_run_ended_by_sigterm_removes_its_own_copy(self):
        """The real runner on a tiny repository whose test sleeps; SIGTERM mid-run; no nc-* is left in TMPDIR."""
        repo = self.tmp / 'repo'
        (repo / 'scripts').mkdir(parents=True)
        (repo / 'tests' / 'negative_controls').mkdir(parents=True)
        shutil.copy(ROOT / 'scripts' / 'run_negative_controls.py', repo / 'scripts')
        (repo / 'scripts' / 'nc_spec_costs.json').write_text(json.dumps({'costs': {}}))
        (repo / 'lib.py').write_text('X = 1\n')
        (repo / 'tests' / 'test_slow.py').write_text('import time\n\ndef test_slow():\n    time.sleep(60)\n')
        (repo / 'tests' / 'negative_controls' / 's.json').write_text(json.dumps({'pr': 's', 'sha256': [], 'controls': [{
            'id': 'NC1', 'what': 'x', 'mutations': [{'file': 'lib.py', 'old': 'X = 1', 'new': 'X = 2'}],
            'targets': ['tests/test_slow.py'], 'expect_failed': ['test_slow']}]}))
        tmpdir = self.tmp / 'tmpdir'
        tmpdir.mkdir()
        proc = subprocess.Popen([sys.executable, str(repo / 'scripts' / 'run_negative_controls.py')], cwd=repo,
                                env={**os.environ, 'TMPDIR': str(tmpdir)}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        deadline = time.time() + 40
        while time.time() < deadline and not list(tmpdir.glob('nc-*/repo')):
            time.sleep(0.2)
        self.assertTrue(list(tmpdir.glob('nc-*')), 'the run never made its copy')
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=60)
        self.assertEqual(list(tmpdir.glob('nc-*')), [])


class ABaselineThatFailsProvesNothing(unittest.TestCase):
    def setUp(self):
        self.repo = pathlib.Path(tempfile.mkdtemp())
        (self.repo / 'lib.py').write_text('def gate(x):\n    return x > 0\n')
        (self.repo / 'test_lib.py').write_text(textwrap.dedent('''
            import unittest
            from lib import gate
            class T(unittest.TestCase):
                def test_refuses(self): self.assertFalse(gate(-1))
                def test_always_red(self): self.assertTrue(False)
        '''))
        self.old, nc.ROOT = nc.ROOT, self.repo

    def tearDown(self):
        nc.ROOT = self.old
        shutil.rmtree(self.repo, ignore_errors=True)

    def run_it(self, expect):
        return nc.run_control({'mutations': [{'file': 'lib.py', 'old': 'return x > 0', 'new': 'return True'}],
                               'targets': ['test_lib.py'], 'expect_failed': expect})

    def test_a_test_that_fails_without_the_mutation_is_a_loud_fail(self):
        ok, detail = self.run_it(['test_always_red'])
        self.assertFalse(ok)
        self.assertIn('BASELINE FAILS', detail)
        self.assertIn('test_always_red', detail)

    def test_a_test_that_passes_without_the_mutation_and_fails_with_it_still_passes(self):
        ok, detail = self.run_it(['test_refuses'])
        self.assertFalse(ok, detail)     # test_always_red also fails: an extra failure outside pg is a FAIL, as before
        self.assertNotIn('BASELINE FAILS', detail)

    def test_the_baseline_is_run_once_per_target_list(self):
        self.run_it(['test_refuses'])
        self.assertEqual(len([k for k in nc._BASELINES if k[0] == str(self.repo)]), 1)
        self.run_it(['test_refuses'])
        self.assertEqual(len([k for k in nc._BASELINES if k[0] == str(self.repo)]), 1)


if __name__ == '__main__':
    unittest.main()
