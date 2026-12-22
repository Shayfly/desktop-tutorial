"""Warehouse 166: AcceptanceW names the module that passed its deadline, and every module is run.

AcceptanceW re-runs every test module. Measured on main 6b21021 (non-browser suite, one process, load 5 on 4 cores): 758 s
for 6405 tests, no module dominating. It used to give the whole run one 600 s number and a timeout said nothing about where
it was. The real runner (scripts/timed_unittest.py) and the real test body are used; only the module list and the deadline
are made small."""
import os
import subprocess
import sys
import textwrap
from pathlib import Path
from unittest import mock

import pytest

from tests import test_m4_acceptance as acceptance

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _no_notices_in_the_real_file(monkeypatch):
    # these tests drive the real AcceptanceW: its module-seconds notice must not go to the file of the CI job (10 become annotations)
    monkeypatch.setenv('OMNI_EVIDENCE_NOTICES', '')
METHOD = 'test_W_every_non_fastapi_test_module_passes'


def _write(dirpath: Path, name: str, body: str) -> str:
    (dirpath / f'{name}.py').write_text(textwrap.dedent(body))
    return name


def _run_w(modules: list[str], deadline: int, env_path: Path):
    env = {'OMNI_M4_ACCEPTANCE_W_NESTED': '0', 'OMNI_M4_ACCEPTANCE_W_DISCOVERY': '0',
           'PYTHONPATH': os.pathsep.join([str(env_path), os.environ.get('PYTHONPATH', '')])}
    with mock.patch.dict(os.environ, env):
        with mock.patch.object(acceptance, 'find_spec', return_value=object()):
            with mock.patch.object(acceptance, '_NON_FASTAPI_TEST_MODULES', modules):
                with mock.patch.object(acceptance, '_W_DEADLINE', deadline):
                    case = acceptance.AcceptanceW(METHOD)
                    getattr(case, METHOD)()


def test_a_module_past_the_deadline_is_named(tmp_path):
    fast = _write(tmp_path, 'wh166_fast', '''
        import unittest
        class T(unittest.TestCase):
            def test_a(self): pass
    ''')
    slow = _write(tmp_path, 'wh166_slow', '''
        import time, unittest
        class T(unittest.TestCase):
            def test_a(self): time.sleep(30)
    ''')
    with pytest.raises(AssertionError) as caught:
        _run_w([fast, slow], deadline=2, env_path=tmp_path)
    assert 'DEADLINE_EXCEEDED while running wh166_slow' in str(caught.value)


def test_every_module_runs(tmp_path):
    marks = tmp_path / 'ran.txt'
    names = []
    for i in range(7):
        names.append(_write(tmp_path, f'wh166_m{i}', f'''
            import unittest
            class T(unittest.TestCase):
                def test_a(self):
                    open({str(marks)!r}, 'a').write('wh166_m{i}\\n')
        '''))
    _run_w(names, deadline=60, env_path=tmp_path)
    assert sorted(marks.read_text().split()) == sorted(names)


def test_a_failing_module_fails_w(tmp_path):
    bad = _write(tmp_path, 'wh166_bad', '''
        import unittest
        class T(unittest.TestCase):
            def test_a(self): self.assertEqual(1, 2)
    ''')
    with pytest.raises(AssertionError, match='regression suite failed'):
        _run_w([bad], deadline=60, env_path=tmp_path)


def test_the_runner_imports_the_repositorys_own_modules_from_the_working_directory():
    """The first run of this change failed on every module: `python scripts/x.py` puts scripts/ on the path, not the working
    directory, so `tests.test_x` could not be imported. Run it for real, from the repository root."""
    done = subprocess.run([sys.executable, 'scripts/timed_unittest.py', '--deadline', '120', 'tests.test_acceptance_w_discovery'],
                          cwd=ROOT, capture_output=True, text=True, timeout=150,
                          env={k: v for k, v in os.environ.items() if k != 'PYTHONPATH'})   # the path must come from the runner itself
    assert done.returncode == 0, done.stderr[-2000:]
    assert 'ModuleNotFoundError' not in done.stderr
    assert 'MODULE_SECONDS tests.test_acceptance_w_discovery' in done.stderr
