"""AcceptanceW leaves a module to a browser CI job only when a machine check proves that job runs it (2026-11-29).

W re-ran every non-fastapi module, the browser ones too (test_rtl_verify alone 281-296 s), which browser-python.yml already
runs; the 524 s run timed out on a loaded runner (main f9a47d5 shard 1). scripts/browser_job_modules.py derives, from the
workflow itself, the modules a job runs whole with a skipped or failed test failing the job. W leaves out exactly those.
These tests fail if W leaves out anything else, and pin each condition of the derivation."""
import copy
import json
import pathlib

import yaml

from scripts import browser_job_modules as B
from tests import test_m4_acceptance as acceptance

ROOT = pathlib.Path(__file__).resolve().parent.parent
REAL = yaml.safe_load(B.WORKFLOW.read_text(encoding='utf-8'))


def test_W_leaves_out_only_modules_a_browser_job_proves():
    left_out = set(acceptance._W_ALL_NON_FASTAPI_MODULES) - set(acceptance._NON_FASTAPI_TEST_MODULES)
    assert left_out == set(B.proven_modules()), 'W must leave out exactly what the workflow proves, nothing else'
    unproven = sorted(left_out - set(B.proven_modules(REAL)))
    assert not unproven, f'W excludes modules no browser job runs: {unproven}'


def test_every_other_module_still_runs_in_W():
    kept = set(acceptance._NON_FASTAPI_TEST_MODULES)
    assert kept | set(B.proven_modules()) == set(acceptance._W_ALL_NON_FASTAPI_MODULES)
    assert not kept & set(B.proven_modules())
    assert 'tests.test_m4_acceptance' in kept           # W still runs itself nested-guarded, and the rest


def test_the_slow_browser_modules_are_the_ones_left_to_the_browser_jobs():
    proven = B.proven_modules()
    for m in ('tests.test_rtl_verify', 'tests.test_domain_legal_chain_127', 'tests.test_hero_overlay_stacking', 'tests.test_game_kit'):
        assert m in proven, m


def test_a_module_that_uses_playwright_but_no_browser_job_runs_stays_in_W():
    assert 'tests.test_a2_collect' not in B.proven_modules()
    assert 'tests.test_a2_collect' in acceptance._NON_FASTAPI_TEST_MODULES


def _job(wf, name='hero-overlay'):
    return wf['jobs'][name]


def _step(job, name):
    return next(s for s in job['steps'] if s.get('name') == name)


def _only(wf):
    return set(B.proven_modules(wf, ROOT))


def test_the_real_workflow_proves_the_hero_module():
    assert 'tests.test_hero_overlay_stacking' in _only(REAL)


def _mutated(fn):
    wf = copy.deepcopy(REAL)
    fn(wf)
    return _only(wf)


def test_a_job_without_the_skip_guard_proves_nothing():
    def f(wf):
        j = _job(wf)
        j['steps'] = [s for s in j['steps'] if s.get('name') != 'No test may be skipped']
    assert 'tests.test_hero_overlay_stacking' not in _mutated(f)


def test_a_guard_that_does_not_run_always_proves_nothing():
    def f(wf):
        del _step(_job(wf), 'No test may be skipped')['if']
    assert 'tests.test_hero_overlay_stacking' not in _mutated(f)


def test_a_guard_that_does_not_fail_on_a_skip_proves_nothing():
    def f(wf):
        s = _step(_job(wf), 'No test may be skipped')
        s['run'] = s['run'].replace('skipped or failed or not cases', 'failed or not cases')
    assert 'tests.test_hero_overlay_stacking' not in _mutated(f)


def test_a_guard_that_reads_another_report_proves_nothing():
    def f(wf):
        s = _step(_job(wf), 'No test may be skipped')
        s['run'] = s['run'].replace("ET.parse('hero.xml')", "ET.parse('other.xml')")
    assert 'tests.test_hero_overlay_stacking' not in _mutated(f)


def test_a_guard_that_may_fail_silently_proves_nothing():
    def f(wf):
        _step(_job(wf), 'No test may be skipped')['continue-on-error'] = True
    assert 'tests.test_hero_overlay_stacking' not in _mutated(f)


def test_a_pytest_step_that_selects_part_of_the_file_proves_nothing():
    for old_new in (('test_hero_overlay_stacking.py', 'test_hero_overlay_stacking.py::TestX'),
                    ('test_hero_overlay_stacking.py', 'test_hero_overlay_stacking.py -k one')):
        def f(wf, old_new=old_new):
            s = _step(_job(wf), 'Hero overlay tests')
            s['run'] = s['run'].replace(*old_new)
        assert 'tests.test_hero_overlay_stacking' not in _mutated(f), old_new


def test_a_pytest_step_that_deselects_ignores_or_swallows_failure_proves_nothing():
    for extra in (' --deselect tests/x.py::T', ' --ignore=tests/test_rtl_verify.py', ' || true', ' -m "not slow"'):
        def f(wf, extra=extra):
            _step(_job(wf), 'Hero overlay tests')['run'] += extra
        assert 'tests.test_hero_overlay_stacking' not in _mutated(f), extra


def test_a_pytest_step_that_may_fail_or_is_conditional_proves_nothing():
    for key, value in (('continue-on-error', True), ('if', "github.event_name == 'push'")):
        def f(wf, key=key, value=value):
            _step(_job(wf), 'Hero overlay tests')[key] = value
        assert 'tests.test_hero_overlay_stacking' not in _mutated(f), key


def test_a_job_without_chromium_or_that_is_conditional_proves_nothing():
    def no_install(wf):
        j = _job(wf)
        j['steps'] = [s for s in j['steps'] if 'playwright install' not in str(s.get('run', ''))]
    def conditional(wf):
        _job(wf)['if'] = "github.ref == 'refs/heads/main'"
    assert 'tests.test_hero_overlay_stacking' not in _mutated(no_install)
    assert 'tests.test_hero_overlay_stacking' not in _mutated(conditional)


def test_a_workflow_that_does_not_run_on_every_pull_request_proves_nothing():
    for on in ({'push': {'branches': ['main']}}, {'pull_request': {'paths': ['docs/**']}}, {'pull_request': {'branches': ['x']}}):
        wf = copy.deepcopy(REAL)
        wf.pop('on', None)
        wf.pop(True, None)
        wf['on'] = on
        assert _only(wf) == set(), on


def test_a_missing_test_file_is_not_proven():
    wf = copy.deepcopy(REAL)
    s = _step(_job(wf), 'Hero overlay tests')
    s['run'] = s['run'].replace('test_hero_overlay_stacking', 'test_no_such_module_wh166')
    s2 = _step(_job(wf), 'No test may be skipped')
    assert not any('no_such_module' in m for m in _only(wf))
    assert s2


def test_the_script_prints_one_line_per_proven_module():
    import subprocess, sys
    out = subprocess.run([sys.executable, 'scripts/browser_job_modules.py'], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0
    assert len(out.stdout.splitlines()) == len(B.proven_modules())
    assert json.dumps(sorted(B.proven_modules()))
