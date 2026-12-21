"""AcceptanceW starts its longest modules first, and records the seconds of every module when it passes (CI performance, 2026-12-21).

W failed three times at its 570 s deadline (#852, #840, #862) naming the same module, tests.test_led_conversation (53 s in the
cost table), the 826th of 826: modules were queued in directory order, so a slow module could start at second 520. The real
log line of that failure: `DEADLINE_EXCEEDED while running tests.test_led_conversation (825 of 826 modules finished in 570 s
of 570 s; 4 workers)`. The runner is real here (tiny modules, `--workers 1` so that the run order is the order the lines
appear in); the deadline is not changed and no module is skipped. Not measured: the seconds this saves on a CI runner."""
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path
from subprocess import CompletedProcess
from unittest import mock

import pytest

from scripts import timed_unittest
from tests import test_acceptance_w_slow_module as slow_w
from tests import test_m4_acceptance as acceptance

ROOT = Path(__file__).resolve().parent.parent
PASS = 'import unittest\nclass T(unittest.TestCase):\n    def test_a(self): pass\n'


def _mods(tmp_path, *names):
    for n in names:
        (tmp_path / f'{n}.py').write_text(PASS)
    return list(names)


def _table(tmp_path, costs):
    p = tmp_path / 'costs.json'
    p.write_text(json.dumps({'costs': costs}))
    return str(p)


def _run(tmp_path, table, modules, workers=1):
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(tmp_path), os.environ.get('PYTHONPATH', '')]))
    return subprocess.run([sys.executable, 'scripts/timed_unittest.py', '--workers', str(workers), '--deadline', '60',
                           '--costs', table, *modules], cwd=ROOT, env=env, capture_output=True, text=True, timeout=90)


def test_the_order_is_unknown_first_then_longest_first_ties_by_name():
    costs = {'tests/test_a.py': 5.0, 'tests/test_b.py': 9.0, 'tests/test_c.py': 5.0}
    order, unknown = timed_unittest.order_longest_first(
        ['tests.test_a', 'tests.test_new_z', 'tests.test_b', 'tests.test_c', 'tests.test_new_a'], costs)
    assert order == ['tests.test_new_a', 'tests.test_new_z', 'tests.test_b', 'tests.test_a', 'tests.test_c']
    assert unknown == 2


def test_the_real_runner_runs_the_modules_in_that_order_and_runs_them_all(tmp_path):
    names = _mods(tmp_path, 'ord_fast', 'ord_slow', 'ord_mid', 'ord_new')
    table = _table(tmp_path, {'ord_fast.py': 1, 'ord_slow.py': 90, 'ord_mid.py': 20})
    done = _run(tmp_path, table, names)
    assert done.returncode == 0, done.stderr[-1500:]
    ran = [ln.split('MODULE_SECONDS ')[1].split()[0] for ln in done.stderr.splitlines() if 'MODULE_SECONDS ' in ln]   # one process: a progress dot may precede it
    assert ran == ['ord_new', 'ord_slow', 'ord_mid', 'ord_fast']       # one worker: the order of the lines is the order of the runs
    assert 'MODULE_ORDER 4 modules; unknown first: 1; first: ord_new, ord_slow, ord_mid, ord_fast' in done.stderr
    assert 'Ran 4 tests' in done.stderr and done.stderr.rstrip().endswith('OK')


def test_a_table_that_cannot_be_read_fails_the_run_before_any_module_runs(tmp_path):
    names = _mods(tmp_path, 'ord_x')
    for name, content in (('missing', None), ('malformed', '{not json'), ('empty', '{"costs": {}}')):
        table = tmp_path / f'{name}.json'
        if content is not None:
            table.write_text(content)
        done = _run(tmp_path, str(table), names)
        assert done.returncode != 0, name
        assert 'ci shard cost table' in done.stderr, done.stderr[-600:]
        assert 'MODULE_SECONDS' not in done.stderr


def _w_with_a_stubbed_runner(tmp_path, stderr, returncode=0):
    notices = tmp_path / 'notices.txt'
    env = {'OMNI_M4_ACCEPTANCE_W_NESTED': '0', 'OMNI_M4_ACCEPTANCE_W_DISCOVERY': '0', 'OMNI_EVIDENCE_NOTICES': str(notices)}
    seen = {}

    def fake(cmd, **kw):
        seen['cmd'] = cmd
        return CompletedProcess(cmd, returncode, stdout='', stderr=stderr)

    with mock.patch.dict(os.environ, env), mock.patch.object(acceptance, 'find_spec', return_value=object()), \
            mock.patch.object(acceptance.subprocess, 'run', side_effect=fake):
        case = acceptance.AcceptanceW(slow_w.METHOD)
        getattr(case, slow_w.METHOD)()
    return seen['cmd'], notices.read_text() if notices.exists() else ''


def test_w_gives_the_runner_the_committed_table_and_records_the_seconds_when_it_passes(tmp_path):
    stderr = ('MODULE_ORDER 3 modules; unknown first: 0; first: tests.test_a, tests.test_b, tests.test_c\n'
              'MODULE_SECONDS tests.test_a 12.5\nMODULE_SECONDS tests.test_b 3.0\nMODULE_SECONDS tests.test_c 40.2\n'
              '\nRan 7 tests in 41.000s\n\nOK\n')
    cmd, notices = _w_with_a_stubbed_runner(tmp_path, stderr)
    assert cmd[cmd.index('--costs') + 1] == 'scripts/ci_shard_costs.json'
    assert (ROOT / 'scripts/ci_shard_costs.json').is_file()
    assert notices.startswith('::notice title=acceptance W module seconds::3 of ')
    assert 'sum 56 s' in notices and 'slowest tests.test_c 40s | tests.test_a 12s | tests.test_b 3s' in notices


def test_the_real_runner_through_w_leaves_its_seconds_in_the_notice_file_on_success(tmp_path):
    names = _mods(tmp_path, 'wrec_a', 'wrec_b')
    notices = tmp_path / 'notices.txt'
    with mock.patch.dict(os.environ, {'OMNI_EVIDENCE_NOTICES': str(notices)}):
        slow_w._run_w(names, deadline=60, env_path=tmp_path)            # passes: no assertion error
    text = notices.read_text()
    assert '::notice title=acceptance W module seconds::2 of 2 modules reported' in text
    assert 'wrec_a' in text and 'wrec_b' in text
