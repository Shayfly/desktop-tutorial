"""scripts/timed_unittest.py --workers N: AcceptanceW's modules run in parallel workers, with nothing lost (2026-11-29).

W re-ran 601 modules in ONE process and passed its 570 s deadline on CI at 532 modules (#606, tests-shard (3)). The modules are
now taken from one queue by several worker processes. These tests run the real runner on tiny modules: every module runs,
a failing module fails the run and is named, a module that cannot be imported fails, a dead worker fails and is named, the
deadline names the modules that are running, and the workers really run at the same time."""
import os
import subprocess
import sys
import textwrap
from pathlib import Path
from unittest import mock

import pytest

from tests import test_acceptance_w_slow_module as slow_w

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _no_notices_in_the_real_file(monkeypatch):
    # these tests drive the real AcceptanceW: its module-seconds notice must not go to the file of the CI job (10 become annotations)
    monkeypatch.setenv('OMNI_EVIDENCE_NOTICES', '')


def _mod(dirpath: Path, name: str, body: str) -> str:
    (dirpath / f'{name}.py').write_text(textwrap.dedent(body))
    return name


def _run(modules, tmp_path, workers=3, deadline=60, timeout=90):
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(tmp_path), os.environ.get('PYTHONPATH', '')]))
    return subprocess.run([sys.executable, 'scripts/timed_unittest.py', '--workers', str(workers), '--deadline', str(deadline), *modules],
                          cwd=ROOT, env=env, capture_output=True, text=True, timeout=timeout)


def test_every_module_runs_once_and_the_run_is_ok(tmp_path):
    marks = tmp_path / 'ran.txt'
    names = [_mod(tmp_path, f'par_m{i}', f'''
        import unittest
        class T(unittest.TestCase):
            def test_a(self): open({str(marks)!r}, 'a').write('par_m{i}\\n')
            def test_b(self): pass
    ''') for i in range(9)]
    done = _run(names, tmp_path)
    assert done.returncode == 0, done.stderr[-2000:]
    assert sorted(marks.read_text().split()) == sorted(names)
    assert 'Ran 18 tests' in done.stderr and done.stderr.rstrip().endswith('OK')
    for n in names:
        assert f'MODULE_SECONDS {n} ' in done.stderr


def test_a_failing_module_fails_the_run_and_is_named(tmp_path):
    good = _mod(tmp_path, 'par_good', 'import unittest\nclass T(unittest.TestCase):\n    def test_a(self): pass\n')
    bad = _mod(tmp_path, 'par_bad', 'import unittest\nclass T(unittest.TestCase):\n    def test_a(self): self.assertEqual(1, 2)\n')
    good2 = _mod(tmp_path, 'par_good_too', 'import unittest\nclass T(unittest.TestCase):\n    def test_a(self): pass\n')
    done = _run([good, bad, good2], tmp_path)
    assert done.returncode == 1
    assert 'par_bad' in done.stderr and 'FAILED (failures=1' in done.stderr


def test_a_module_that_cannot_be_imported_fails_the_run(tmp_path):
    good = _mod(tmp_path, 'par_good2', 'import unittest\nclass T(unittest.TestCase):\n    def test_a(self): pass\n')
    done = _run([good, 'par_no_such_module'], tmp_path)
    assert done.returncode == 1, done.stderr[-1500:]
    assert 'par_no_such_module' in done.stderr


def test_a_worker_that_dies_fails_the_run_and_names_its_module(tmp_path):
    dying = _mod(tmp_path, 'par_dies', 'import os, unittest\nclass T(unittest.TestCase):\n    def test_a(self): os._exit(9)\n')
    good = _mod(tmp_path, 'par_good3', 'import unittest\nclass T(unittest.TestCase):\n    def test_a(self): pass\n')
    done = _run([dying, good], tmp_path, deadline=30)
    assert done.returncode == 1, done.stderr[-1500:]
    assert 'WORKER_DIED' in done.stderr and 'par_dies' in done.stderr


def test_the_deadline_names_the_modules_that_are_running(tmp_path):
    fast = _mod(tmp_path, 'par_fast', 'import unittest\nclass T(unittest.TestCase):\n    def test_a(self): pass\n')
    slow = _mod(tmp_path, 'par_slow', 'import time, unittest\nclass T(unittest.TestCase):\n    def test_a(self): time.sleep(30)\n')
    done = _run([fast, slow], tmp_path, deadline=3)
    assert done.returncode == 124
    assert 'DEADLINE_EXCEEDED while running par_slow' in done.stderr


def test_the_workers_run_at_the_same_time(tmp_path):
    """Each module waits for the other's file: in one process (or one at a time) neither would ever see it."""
    a, b = tmp_path / 'a.flag', tmp_path / 'b.flag'
    body = '''
        import time, unittest, pathlib
        class T(unittest.TestCase):
            def test_a(self):
                pathlib.Path({mine!r}).write_text('x')
                end = time.time() + 20
                while not pathlib.Path({other!r}).exists():
                    assert time.time() < end, 'the other module never started: the modules are not running together'
                    time.sleep(0.05)
    '''
    m1 = _mod(tmp_path, 'par_pair1', body.format(mine=str(a), other=str(b)))
    m2 = _mod(tmp_path, 'par_pair2', body.format(mine=str(b), other=str(a)))
    done = _run([m1, m2], tmp_path, workers=2)
    assert done.returncode == 0, done.stderr[-1500:]


def test_the_worker_count_must_be_positive(tmp_path):
    assert _run(['x'], tmp_path, workers=0).returncode == 2


def test_w_itself_fails_on_a_failing_module_among_passing_ones_with_workers(tmp_path):
    names = [_mod(tmp_path, f'par_w{i}', 'import unittest\nclass T(unittest.TestCase):\n    def test_a(self): pass\n') for i in range(5)]
    bad = _mod(tmp_path, 'par_wbad', 'import unittest\nclass T(unittest.TestCase):\n    def test_a(self): self.assertTrue(False)\n')
    with pytest.raises(AssertionError, match='regression suite failed'):
        slow_w._run_w(names[:2] + [bad] + names[2:], deadline=60, env_path=tmp_path)


def test_w_runs_with_more_than_one_worker_on_a_multi_cpu_runner():
    from tests import test_m4_acceptance as acceptance
    with mock.patch('os.cpu_count', return_value=4):
        assert max(1, min(4, os.cpu_count() or 1)) == 4
    assert acceptance._W_WORKERS == max(1, min(4, os.cpu_count() or 1))
    assert "'--workers', str(_W_WORKERS)" in (ROOT / 'tests/test_m4_acceptance.py').read_text(encoding='utf-8')
