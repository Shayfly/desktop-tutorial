"""The test files that drive the real AcceptanceW write nothing into the CI notice file (CI performance, 2026-12-21).

AcceptanceW writes an `acceptance-W` evidence notice (tests/test_m4_acceptance.py::_w_record_module_seconds). A check run keeps
only 10 notice annotations, so a test that runs W with a stub must not add one: a run of `0 of 833 modules reported` would
look like a real W that reported nothing. Each such test file therefore sets OMNI_EVIDENCE_NOTICES to '' in an autouse
fixture. Two checks, kept cheap because every control of this file runs them again:
1. every file that drives W (it names `AcceptanceW(` or `_run_w(`) has that autouse fixture;
2. the fixture works: the stubbed W of tests/test_acceptance_w_discovery.py, run in its own pytest with a real notice file
   set, leaves that file empty (the heavier driver files are covered by check 1)."""
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ME = Path(__file__).name
DRIVER = re.compile(r'(?<!class )AcceptanceW\(|_run_w\(')
FIXTURE = re.compile(r"@pytest\.fixture\(autouse=True\)\ndef \w+\(monkeypatch\):\n(?:    #[^\n]*\n)*    monkeypatch\.setenv\('OMNI_EVIDENCE_NOTICES', ''\)")


def _drivers():
    return sorted(p for p in (ROOT / 'tests').glob('test_*.py')
                  if p.name != ME and DRIVER.search(p.read_text(encoding='utf-8')))


def test_the_known_drivers_of_w_are_found():
    names = [p.name for p in _drivers()]
    for name in ('test_acceptance_w_discovery.py', 'test_acceptance_w_offline.py', 'test_acceptance_w_slow_module.py',
                 'test_timed_unittest_order.py', 'test_timed_unittest_parallel.py'):
        assert name in names, names


def test_every_file_that_drives_w_keeps_its_notices_out_of_the_ci_file():
    missing = [p.name for p in _drivers() if not FIXTURE.search(p.read_text(encoding='utf-8'))]
    assert not missing, f'no autouse fixture that empties OMNI_EVIDENCE_NOTICES in: {missing}'


def test_the_stubbed_w_of_the_discovery_file_writes_nothing_into_a_real_notice_file(tmp_path):
    notices = tmp_path / 'notices.txt'
    notices.write_text('')
    done = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider',
                           str(ROOT / 'tests' / 'test_acceptance_w_discovery.py')], cwd=ROOT,
                          env=dict(os.environ, OMNI_EVIDENCE_NOTICES=str(notices)), capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stdout[-1500:] + done.stderr[-500:]
    assert notices.read_text() == '', notices.read_text()
