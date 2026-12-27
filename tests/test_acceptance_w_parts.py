"""Acceptance test W runs in two parts (2026-12-25). Together they are the whole list, each module once; each part is run by a CI
shard; and a module in which W finds nothing to run, because unittest does not see pytest-style functions, is run by another job.

The real list, the real cost table, the real shard partition and the real pytest collection are used."""
import importlib.util
import os
import subprocess
import sys
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

import pytest

from scripts import acceptance_w_parts as P
from scripts import ci_shard, ci_test_coverage
from tests import test_acceptance_w_slow_module as slow_w
from tests import test_m4_acceptance as acceptance

ROOT = Path(__file__).resolve().parent.parent
W_FILES = ('tests/test_m4_acceptance.py', 'tests/test_m4_acceptance_w2.py')


@pytest.fixture(autouse=True)
def _no_notices_in_the_real_file(monkeypatch):
    # these tests drive the real AcceptanceW: its module-seconds notice must not go to the file of the CI job (10 become annotations)
    monkeypatch.setenv('OMNI_EVIDENCE_NOTICES', '')


def _w_classes():
    """Every class of the test directory that is W, by the part it runs: read from the files the shards collect."""
    found = []
    for path in sorted((ROOT / 'tests').glob('test_m4_acceptance*.py')):
        module = __import__(f'tests.{path.stem}', fromlist=['x'])
        found += [(c.PART, f'tests/{path.name}') for c in vars(module).values()
                  if isinstance(c, type) and issubclass(c, acceptance.AcceptanceW)]
    return sorted(found)


def test_the_parts_together_are_the_whole_list_each_module_once():
    ran = Counter(m for part in (0, 1) for m in acceptance._w_modules_of_part(part))
    assert ran == Counter(acceptance._NON_FASTAPI_TEST_MODULES)
    assert set(ran.values()) == {1}


def test_every_part_is_run_by_one_test_class_in_a_file_of_its_own():
    assert _w_classes() == [(0, W_FILES[0]), (1, W_FILES[1])]
    assert acceptance._w_modules_of_part(0) and acceptance._w_modules_of_part(1)


def _shards():
    n = len(ci_test_coverage.SHARDS)
    assert ci_test_coverage.problems() == []           # the workflow runs every one of these shards, over the whole of tests/
    files = {str(p.relative_to(ROOT)): p.stat().st_size for p in (ROOT / 'tests').rglob('test_*.py')}
    return ci_shard.assign(files, n, ci_shard.load_costs(ROOT / 'scripts/ci_shard_costs.json'))


def test_the_two_parts_run_in_different_shards():
    shard_of = _shards()
    assert shard_of[W_FILES[0]] != shard_of[W_FILES[1]]


def test_each_class_gives_the_runner_its_own_part_and_the_same_deadline():
    from tests import test_m4_acceptance_w2 as second
    given = []
    env = {'OMNI_M4_ACCEPTANCE_W_NESTED': '0', 'OMNI_M4_ACCEPTANCE_W_DISCOVERY': '0'}
    for cls in (acceptance.AcceptanceW, second.AcceptanceWSecondPart):
        done = mock.Mock(returncode=0, stdout='', stderr='OK')
        with mock.patch.dict(os.environ, env), mock.patch.object(acceptance, 'find_spec', return_value=object()), \
                mock.patch.object(acceptance.subprocess, 'run', return_value=done) as run:
            getattr(cls(slow_w.METHOD), slow_w.METHOD)()
        cmd = run.call_args.args[0]
        assert cmd[cmd.index('--deadline') + 1] == '570' and run.call_args.kwargs['timeout'] == 600
        given.append(cmd[cmd.index('--costs') + 2:])
    assert given == [acceptance._w_modules_of_part(0), acceptance._w_modules_of_part(1)]


def test_the_halves_weigh_the_same_by_the_measured_seconds():
    table = ci_shard.load_costs(ROOT / 'scripts/ci_shard_costs.json')
    skip = acceptance._W_NO_UNITTEST_TESTS | {'tests.test_m4_acceptance', 'tests.test_m4_acceptance_w2'}
    seconds = [sum(table.get(P.path_of(m), 0.0) for m in part if m not in skip) for part in map(acceptance._w_modules_of_part, (0, 1))]
    assert max(seconds) < 1.1 * min(seconds), seconds


def test_neither_part_is_skipped_where_the_server_packages_are_installed():
    """A part that always skips is green in pytest: run each class as unittest does, decorators included, and count the skips."""
    from tests import test_m4_acceptance_w2 as second
    env = {'OMNI_M4_ACCEPTANCE_W_NESTED': '0', 'OMNI_M4_ACCEPTANCE_W_DISCOVERY': '0'}
    for cls in (acceptance.AcceptanceW, second.AcceptanceWSecondPart):
        result = unittest.TestResult()
        with mock.patch.dict(os.environ, env), mock.patch.object(acceptance, 'find_spec', return_value=object()), \
                mock.patch.object(acceptance.subprocess, 'run', return_value=mock.Mock(returncode=0, stdout='', stderr='OK')) as run:
            cls(slow_w.METHOD).run(result)
        assert (result.testsRun, result.skipped, result.failures, result.errors) == (1, [], [], []), cls
        assert run.call_count == 1


def test_in_ci_a_missing_server_package_fails_the_second_part_and_elsewhere_it_skips():
    from tests import test_m4_acceptance_w2 as second
    for ci, failures, skips in (('true', 1, 0), ('', 0, 1)):
        result = unittest.TestResult()
        env = {'OMNI_M4_ACCEPTANCE_W_NESTED': '0', 'OMNI_M4_ACCEPTANCE_W_DISCOVERY': '0', 'CI': ci}
        with mock.patch.dict(os.environ, env), mock.patch.object(acceptance, 'find_spec', side_effect=lambda m: None if m == 'boto3' else object()), \
                mock.patch.object(acceptance.subprocess, 'run') as run:
            second.AcceptanceWSecondPart(slow_w.METHOD).run(result)
        assert (len(result.failures), len(result.skipped), len(result.errors), run.call_count) == (failures, skips, 0, 0), ci


# collects the files as a shard does and prints every one that has a test which no skip mark switches off here
COLLECT = """
import re, sys, pytest
from _pytest.skipping import evaluate_skip_marks
class Seen:
    def pytest_collection_finish(self, session):
        for rep in session.config.pluginmanager.get_plugin('terminalreporter').stats.get('error', []):
            missing = re.search(r"No module named '(fastapi|psycopg|psycopg_pool|boto3|botocore)'", str(rep.longrepr))
            print('\\n' + ('NOPACKAGE ' if missing else 'BROKEN ') + rep.nodeid)
        for path in sorted({item.nodeid.split('::')[0] for item in session.items if evaluate_skip_marks(item) is None}):
            print('\\nRUNS ' + path)
sys.exit(pytest.main(['--collect-only', '-q', '-p', 'no:cacheprovider', '--continue-on-collection-errors', *sys.argv[1:]], plugins=[Seen()]))
"""


def _files_that_run(files, cwd=ROOT):
    """(the files with a test that runs, the files that cannot be imported here because a server package is not installed)"""
    done = subprocess.run([sys.executable, '-c', COLLECT, *files], cwd=cwd, capture_output=True, text=True, timeout=300)
    said = {word: {line[len(word) + 1:] for line in done.stdout.splitlines() if line.startswith(word + ' ')} for word in ('RUNS', 'NOPACKAGE', 'BROKEN')}
    assert not said['BROKEN'] and (done.returncode == 0 or said['NOPACKAGE']), done.stdout[-1500:] + done.stderr[-500:]
    return said['RUNS'], said['NOPACKAGE']


def test_a_module_that_w_cannot_test_is_run_by_another_job():
    """W is a unittest run. It finds nothing in a module of pytest-style functions, so that module must be collected by the
    pytest shards with a test that no skip mark switches off; one that needs PostgreSQL must be on the list of the PostgreSQL
    job. (A test that calls pytest.skip while it runs is not seen here.)"""
    files = sorted(P.path_of(m) for m in acceptance._W_NO_UNITTEST_TESTS)
    assert len(files) > 50, 'the list is read from the files; an empty one would prove nothing'
    assert sorted(set(files) - set(_shards())) == []
    pg = ci_test_coverage.pg_listed(ci_test_coverage.PG_JOB.read_text(encoding='utf-8'))
    needs_pg = {f for f in files if ci_test_coverage.needs_pg(ROOT / f)}
    assert sorted(needs_pg - set(pg)) == []
    runs, no_package = _files_that_run(files)
    installed = all(importlib.util.find_spec(m) for m in ('fastapi', 'psycopg', 'psycopg_pool', 'boto3', 'botocore'))
    assert not (installed and no_package), no_package              # CI has the packages: there every file is judged
    assert sorted(set(files) - runs - needs_pg - no_package) == []


def test_a_module_in_which_w_runs_nothing_has_no_weight(tmp_path):
    (tmp_path / 'tests').mkdir()
    for name in ('heavy_empty', 'one', 'two'):
        (tmp_path / 'tests' / f'test_{name}.py').write_text('x = 1\n')
    table = tmp_path / 'costs.json'
    table.write_text('{"costs": {"tests/test_heavy_empty.py": 100, "tests/test_one.py": 50, "tests/test_two.py": 50}}')
    part_of = {m: k for k, part in enumerate(P.split(['tests.test_heavy_empty', 'tests.test_one', 'tests.test_two'], 2, table,
                                                     {'tests.test_heavy_empty'}, tmp_path)) for m in part}
    assert len(part_of) == 3 and part_of['tests.test_one'] != part_of['tests.test_two']


def test_a_module_whose_tests_are_all_skipped_does_not_count_as_run(tmp_path):
    (tmp_path / 'test_off.py').write_text('import pytest\npytestmark = pytest.mark.skip(reason="x")\ndef test_a():\n    pass\n')
    (tmp_path / 'test_half.py').write_text('import pytest\n@pytest.mark.skipif(True, reason="x")\ndef test_a():\n    pass\ndef test_b():\n    pass\n')
    assert _files_that_run(['test_off.py', 'test_half.py'], cwd=tmp_path) == ({'test_half.py'}, set())


PYTEST_STYLE = 'def test_a():\n    pass\n'


def test_w_fails_on_an_empty_module_that_nothing_accounts_for(tmp_path):
    names = [slow_w._write(tmp_path, 'wpart_full', 'import unittest\nclass T(unittest.TestCase):\n    def test_a(self): pass\n'),
             slow_w._write(tmp_path, 'wpart_empty', PYTEST_STYLE)]
    with pytest.raises(AssertionError, match='nothing says that another job runs them') as caught:
        slow_w._run_w(names, deadline=60, env_path=tmp_path)
    assert "'wpart_empty'" in str(caught.value) and 'wpart_full' not in str(caught.value).split('nothing says')[0]


@pytest.mark.parametrize('workers', [1, 4])
def test_w_writes_the_count_and_the_names_of_the_modules_it_runs_nothing_in(tmp_path, workers):
    names = [slow_w._write(tmp_path, f'wpart_e{i}', PYTEST_STYLE) for i in range(3)]
    names.append(slow_w._write(tmp_path, 'wpart_t', 'import unittest\nclass T(unittest.TestCase):\n    def test_a(self): pass\n'))
    notices = tmp_path / 'notices.txt'
    with mock.patch.dict(os.environ, {'OMNI_EVIDENCE_NOTICES': str(notices)}), mock.patch.object(acceptance, '_W_WORKERS', workers), \
            mock.patch.object(acceptance, '_W_NO_UNITTEST_TESTS', set(names[:3])):
        slow_w._run_w(names, deadline=60, env_path=tmp_path)
    text = notices.read_text()
    assert '4 of 4 modules reported' in text
    assert 'acceptance-W found no unittest test in 3 of these modules, and ran nothing in them: wpart_e0 wpart_e1 wpart_e2\n' in text


def test_a_testcase_written_inside_a_string_is_not_a_test_class(tmp_path):
    (tmp_path / 'tests').mkdir()
    for name, text in (('a', 'BODY = """\nclass T(unittest.TestCase):\n    pass\n"""\ndef test_x():\n    pass\n'),
                       ('b', 'import unittest\nclass T(unittest.IsolatedAsyncioTestCase):\n    pass\n')):
        (tmp_path / 'tests' / f'test_{name}.py').write_text(text)
    assert P.without_unittest_tests(['tests.test_a', 'tests.test_b'], tmp_path) == {'tests.test_a'}


def test_no_part_is_an_error():
    with pytest.raises(ValueError):
        P.split(['tests.test_m4_acceptance'], 0, ROOT / 'scripts/ci_shard_costs.json', set())
