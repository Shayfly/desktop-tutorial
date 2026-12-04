"""The production crash-resume drill is safe and correct (2026-12-04).

The drill (postdeploy-checks.yml stage=crash, omni_prod/postdeploy_checks.py) SIGKILLs the worker host's build worker
and then runs the janitor's recover_now(1), which sweeps every running build. It had not run since checkpoint resume
(S4.2) landed, and four things were wrong before any run:
  1. nothing checked that a customer build was not running when the worker was killed (NC1: crash-guard);
  2. its settlement check compared the settled cost with the metered sum, but the settlement also adds the authorized
     amount of the call that was cut (STATUS 2026-11-26, build_checkpoint.recorded_spend) -- NC2;
  3. it could only kill at the second model call; crash_at=round kills only after a 'round' checkpoint, which is what
     proves the generator (the expensive call) is not called again -- NC3;
  4. the cap on the drill build's cost was only a shell check: crash_cap() now stops the stage in code.

Real path: the real stage_crash_guard, stage_crash_verify, crash_ready, crash_cap, resume_verdict. Only the database
seam (`sql`), the API and the reservation answer are replaced; the guard's own SQL text is asserted. Not run on a real
PostgreSQL (none in this container). Mutations: tests/negative_controls/crash_drill_safety.json.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from decimal import Decimal
from unittest import mock

import pytest

from omni_prod import active_jobs as A
from omni_prod import postdeploy_checks as p

BUILD = 'bld_drill'
SETTLE = 'crash: lost worker\'s calls are in the ledger and the settlement'
GUARD = p.GATE_CHECK


def at(m):
    return datetime(2026, 12, 4, 10, m, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def fast_waits(monkeypatch):
    monkeypatch.setattr(p, 'CRASH_RUNNING_WAIT_S', 0.05)
    monkeypatch.setattr(p, 'CRASH_RUNNING_POLL_S', 0.01)


def drill_world(monkeypatch, others=(), mods=(), started=None, workers=(), own_status='running', outbox=(), queued=None):
    """The real stage and the real active_jobs gate; only the connections and the RQ classes are stand-ins."""
    from test_active_jobs_exclude import FakeConn, world
    conn = FakeConn(builds=[(BUILD, own_status), *others], mods=list(mods), outbox=outbox)
    redis = world(monkeypatch, started=started, workers=workers, queued=queued)
    monkeypatch.setattr(A, 'check_once', lambda ack=(), exclude_build_ids=(): A.snapshot(
        conn, redis, ack, exclude_build_ids=exclude_build_ids))


def guard(monkeypatch, stage='stage_crash_guard', **kw):
    drill_world(monkeypatch, **kw)
    asked = []

    def sql(query, params=()):
        asked.append((query, params))
        if query.startswith('SELECT status, recovery_attempts'):
            return [(kw.get('own_status', 'running'), 0, None, {'stage': 'round', 'round': 0})]
        raise AssertionError(query)
    state = {'crash_build': BUILD}
    p.RESULTS.clear()
    with mock.patch.object(p, 'sql', sql):
        getattr(p, stage)(state)
    return state, {r['check']: r for r in p.RESULTS}, asked


def test_guard_refuses_when_a_customer_build_runs(monkeypatch):
    state, results, asked = guard(monkeypatch, others=[('bld_customer', 'running'), ('bld_other', 'queued')])
    assert results[GUARD]['ok'] is False
    assert 'NOT killing' in results[GUARD]['detail'] and 'bld_customer' in results[GUARD]['detail']
    assert not hasattr(p, 'BUSY_SQL') and not hasattr(p, 'other_active_builds')      # one gate, not a second query (law 9)


def test_guard_refuses_queued_work_too(monkeypatch):
    _, results, _ = guard(monkeypatch, others=[('bld_other', 'queued')])
    assert results[GUARD]['ok'] is False and 'bld_other' in results[GUARD]['detail']


def test_guard_refuses_when_a_customer_modification_runs(monkeypatch):
    _, results, _ = guard(monkeypatch, mods=[('mod_1', 'RUNNING')])
    assert results[GUARD]['ok'] is False and 'mod_1' in results[GUARD]['detail']


def test_guard_refuses_what_only_the_drain_gate_sees(monkeypatch):
    """SF3: an RQ job or a busy worker of someone else's is work the old build-and-modification query never saw."""
    _, results, _ = guard(monkeypatch, started={'omni-builds': [BUILD, 'bld_x']}, workers=[('w2', 'busy', 'bld_x')])
    assert results[GUARD]['ok'] is False and 'bld_x' in results[GUARD]['detail']


def test_guard_passes_with_the_drill_running_on_its_own_rq_job_and_worker(monkeypatch):
    _, results, _ = guard(monkeypatch, started={'omni-builds': [BUILD]}, workers=[('w1', 'busy', BUILD)])
    assert results[GUARD]['ok'] is True


def test_guard_fails_closed_when_the_gate_cannot_be_read(monkeypatch):
    def boom(ack=(), exclude_build_ids=()):
        raise RuntimeError('db down')
    monkeypatch.setattr(A, 'check_once', boom)
    assert p.other_active_work(BUILD) == ['unverified:gate RuntimeError']
    monkeypatch.setattr(A, 'check_once', lambda ack=(), exclude_build_ids=(): {'blocking': [], 'errors': ['redis: x']})
    assert p.other_active_work(BUILD) == ['unverified:redis: x']


RUNNING = 'crash: the drill build is running'


def test_guard_refuses_when_the_drill_build_is_not_running_yet(monkeypatch):
    """S2: queued, or already finished, is not a build to kill a worker under: bounded wait, then a loud failure."""
    for status in ('queued', 'ready'):
        _, results, _ = guard(monkeypatch, own_status=status)
        assert results[RUNNING]['ok'] is False and 'NOT killing' in results[RUNNING]['detail'], status
        assert GUARD not in results                     # it never got as far as the busy check


def test_a_finished_drill_build_fails_fast_without_the_wait(monkeypatch):
    """N2: ready / failed / cancelled / no row cannot become running: one read, no sleeping, no second read per round."""
    monkeypatch.setattr(p, 'CRASH_RUNNING_WAIT_S', 60.0)
    for status in ('ready', 'failed', 'cancelled'):
        reads = []
        monkeypatch.setattr(p, 'build_row', lambda b, st=status: reads.append(1) or {'status': st})
        with mock.patch.object(p.time, 'sleep', side_effect=AssertionError('slept')):
            assert p.wait_drill_running(BUILD, 60.0, 3.0)['status'] == status
        assert len(reads) == 1


def test_the_wait_reads_the_row_once_per_round(monkeypatch):
    reads = []
    monkeypatch.setattr(p, 'build_row', lambda b: reads.append(1) or {'status': 'queued' if len(reads) < 3 else 'running'})
    monkeypatch.setattr(p.time, 'sleep', lambda s: None)
    assert p.wait_drill_running(BUILD, 60.0, 0.0)['status'] == 'running' and len(reads) == 3


def test_guard_waits_for_the_drill_build_to_start_running(monkeypatch):
    """No wall clock: time.monotonic and time.sleep are fakes, so a loaded machine cannot change the outcome."""
    drill_world(monkeypatch)
    seen = iter(['queued', 'queued', 'running', 'running', 'running'])
    now = [0.0]
    monkeypatch.setattr(p.time, 'monotonic', lambda: now[0])
    monkeypatch.setattr(p.time, 'sleep', lambda s: now.__setitem__(0, now[0] + s))
    monkeypatch.setattr(p, 'CRASH_RUNNING_WAIT_S', 60.0)

    def sql(query, params=()):
        if query.startswith('SELECT status, recovery_attempts'):
            return [(next(seen, 'running'), 0, None, None)]
        raise AssertionError(query)
    p.RESULTS.clear()
    with mock.patch.object(p, 'sql', sql):
        p.stage_crash_guard({'crash_build': BUILD})
    assert {r['check']: r['ok'] for r in p.RESULTS}[RUNNING] is True and GUARD in {r['check'] for r in p.RESULTS}
    assert 0 < now[0] < 60.0


def test_guard_gives_up_after_the_bounded_wait_on_a_fake_clock(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(p.time, 'monotonic', lambda: now[0])
    monkeypatch.setattr(p.time, 'sleep', lambda s: now.__setitem__(0, now[0] + s))
    monkeypatch.setattr(p, 'CRASH_RUNNING_WAIT_S', 60.0)
    _, results, _ = guard(monkeypatch, own_status='queued')
    assert results[RUNNING]['ok'] is False and 60.0 <= now[0] < 70.0


def test_rq_queue_length_and_undelivered_intake_outbox_refuse_the_kill(monkeypatch):
    """N2: work that has no build row yet still waits for the worker the kill will restart."""
    _, results, _ = guard(monkeypatch, queued={'omni-builds': 2}, started={'omni-builds': [BUILD]},
                          workers=[('w1', 'busy', BUILD)])
    assert results[GUARD]['ok'] is False and 'rq_queued:omni-builds:2' in results[GUARD]['detail']
    _, results, _ = guard(monkeypatch, outbox=['res_1'])
    assert results[GUARD]['ok'] is False and 'undelivered_intake_outbox:res_1' in results[GUARD]['detail']
    assert p.gate_problems({'rq': {'omni-builds': {'started': 0, 'queued': 0}}}) == []


def test_guard_passes_when_only_the_drill_build_is_active_and_records_the_row(monkeypatch):
    state, results, _ = guard(monkeypatch)
    assert results[GUARD]['ok'] is True
    before = results['crash: state before the kill']
    assert before['ok'] is True and 'round 0' in before['detail'] and '"status": "running"' in before['detail']
    assert state['crash_row_before']['checkpoint'] == 'round 0'


def test_the_recheck_is_the_same_gate_without_a_wait(monkeypatch):
    """SF1a: stage crash-recheck (run by the workflow right before the kill) refuses on new work, and does not wait."""
    _, results, _ = guard(monkeypatch, stage='stage_crash_recheck', others=[('bld_late', 'queued')])
    assert results[GUARD]['ok'] is False and 'bld_late' in results[GUARD]['detail']
    with mock.patch.object(p.time, 'sleep', side_effect=AssertionError('the recheck waited')):
        _, results, _ = guard(monkeypatch, stage='stage_crash_recheck', own_status='queued')
    assert results[RUNNING]['ok'] is False


COLLATERAL = 'crash: no other work was running when the worker was killed'


def collateral(monkeypatch, capsys, **kw):
    drill_world(monkeypatch, **kw)
    p.RESULTS.clear()
    p.stage_crash_collateral({'crash_build': BUILD})
    return {r['check']: r for r in p.RESULTS}, capsys.readouterr().out


def test_collateral_names_a_customer_build_hit_by_the_kill(monkeypatch, capsys):
    results, out = collateral(monkeypatch, capsys, others=[('bld_victim', 'running')])
    assert results[COLLATERAL]['ok'] is False and 'bld_victim' in results[COLLATERAL]['detail']
    assert '::error title=postdeploy crash collateral::' in out and 'bld_victim' in out


def test_collateral_passes_when_only_the_drill_build_was_running_and_ignores_queued_work(monkeypatch, capsys):
    results, out = collateral(monkeypatch, capsys, others=[('bld_waiting', 'queued')], started={'omni-builds': [BUILD]},
                              workers=[('w1', 'busy', BUILD)])
    assert results[COLLATERAL]['ok'] is True and '::error' not in out


def test_collateral_failure_makes_the_stage_exit_nonzero(monkeypatch):
    drill_world(monkeypatch, others=[('bld_victim', 'running')])
    monkeypatch.setattr(p, 'load_state', lambda: {'crash_build': BUILD})
    monkeypatch.setattr(p, 'save_state', lambda s: None)
    monkeypatch.setattr(p, 'store_results', lambda s: None)
    monkeypatch.setattr(p, 'start_api', lambda: None)
    p.RESULTS.clear()
    with mock.patch('builtins.print'):
        assert p.main(['crash-collateral']) == 1


def test_guard_failure_makes_the_stage_exit_nonzero(monkeypatch):
    drill_world(monkeypatch, others=[('bld_customer', 'running')])
    monkeypatch.setattr(p, 'load_state', lambda: {'crash_build': BUILD})
    monkeypatch.setattr(p, 'save_state', lambda s: None)
    monkeypatch.setattr(p, 'store_results', lambda s: None)
    monkeypatch.setattr(p, 'start_api', lambda: None)
    monkeypatch.setattr(p, 'sql', lambda q, params=(): [('running', 0, None, None)])
    p.RESULTS.clear()
    with mock.patch('builtins.print'):
        assert p.main(['crash-guard']) == 1


def test_the_gate_version_is_an_integer_line_the_workflow_can_read():
    import pathlib
    import re
    text = pathlib.Path(p.__file__).read_text(encoding='utf-8')
    assert re.search(r'^CRASH_GATE_VERSION = \d+$', text, re.M) and p.CRASH_GATE_VERSION >= 2


def verify(ledger_authorized, settled, estimated='1.00'):
    attempts = [('t1', 0, 'architecture', 'ok', at(1)), ('t1', 1, 'codegen', 'ok', at(2)), ('t2', 0, 'repair', 'ok', at(9))]

    def sql(query, params=()):
        if query.startswith('SELECT recovery_attempts'):
            return [(1, '0.5')]
        if query.startswith('SELECT count(*), COALESCE(sum(metered_cost_usd)'):
            assert "metered_cost_usd IS NULL AND outcome IN ('ok', 'unknown')" in query
            return [(3, Decimal('0.0066'), 2, Decimal(ledger_authorized))]
        if "economics_settlement'->'cost_basis'" in query:
            return [({'earlier_workers': {'calls': '2'}},)]
        if query.startswith('SELECT trace_id'):
            return attempts
        if query.startswith("SELECT evidence_json->'recovery'"):
            return [({'resumed_from': {'checkpoint': 'round 0'}},)]
        if query.startswith('SELECT status, recovery_attempts, evidence_json'):
            return [('ready', 1, {'resumed_from': {'checkpoint': 'round 0'}}, {'stage': 'finished', 'round': 1})]
        raise AssertionError(query)

    def api(method, path, body=None, token=None, timeout=60.0):
        return 200, ({'events': [{'kind': 'info', 'message': 'x'}]} if 'events' in path else {'status': 'ready'})
    state = {'token': 't', 'crash_project': 'prj', 'crash_build': BUILD, 'crash_at': 'round'}
    p.RESULTS.clear()
    with mock.patch.object(p, 'sql', sql), mock.patch.object(p, 'api', api), \
            mock.patch.object(p, 'reservation', return_value={'status': 'SETTLED', 'settled': settled, 'estimated': estimated}), \
            mock.patch.object(p, 'record_agent_graph'), mock.patch('builtins.print'):
        p.stage_crash_verify(state)
    return {r['check']: r for r in p.RESULTS}


def test_settlement_equals_metered_plus_the_authorized_amount_of_the_cut_call():
    results = verify('0.11227', '0.11887')               # STATUS 2026-11-26 shape: metered 0.0066 + the cut call's 0.11227
    assert results[SETTLE]['ok'] is True, results[SETTLE]
    assert 'authorized_without_response=0.11227' in results[SETTLE]['detail']
    assert results['crash: state after recovery']['ok'] and 'before=' in results['crash: state after recovery']['detail']


def test_a_settlement_that_is_only_the_metered_sum_fails_when_a_call_was_cut():
    assert verify('0.11227', '0.0066')[SETTLE]['ok'] is False


def test_crash_at_round_needs_a_finished_generator_call():
    ok, detail = p.resume_verdict([('a', 0, 'architecture', 'ok', at(1)), ('b', 0, 'repair', 'ok', at(5))],
                                  {'resumed_from': {'checkpoint': 'spec'}}, 'round')
    assert ok is False and 'crash_at=round' in detail


def test_crash_ready_round_waits_for_a_round_checkpoint():
    for stage, ready in (('spec', None), ('round', True)):
        with mock.patch.object(p, 'sql', lambda q, params=(), s=stage: [(s,)]):
            assert p.crash_ready(BUILD, 'round', 'prj', 't') is ready, stage
    with mock.patch.object(p, 'sql', lambda q, params=(): []):
        assert p.crash_ready(BUILD, 'round', 'prj', 't') is None


def test_crash_ready_spec_waits_for_the_second_model_call():
    for n, ready in ((1, None), (2, True)):
        with mock.patch.object(p, 'api', lambda *a, n=n, **k: (200, {'events': [{'kind': 'model'}] * n})):
            assert p.crash_ready(BUILD, 'spec', 'prj', 't') is ready


def test_crash_at_rejects_an_unknown_value(monkeypatch):
    monkeypatch.delenv('POSTDEPLOY_CRASH_AT', raising=False)
    assert p.crash_at() == 'spec'
    monkeypatch.setenv('POSTDEPLOY_CRASH_AT', 'round')
    assert p.crash_at() == 'round'
    monkeypatch.setenv('POSTDEPLOY_CRASH_AT', 'later')
    with pytest.raises(RuntimeError):
        p.crash_at()


@pytest.mark.parametrize('value,ok', [('2.00', True), ('0.50', True), ('2.01', False), ('0', False), ('', False), ('abc', False)])
def test_the_hard_cap_is_enforced_in_code(monkeypatch, value, ok):
    monkeypatch.setenv('OMNI_QA_BUILD_MAX_USD', value)
    if ok:
        assert p.crash_cap() == Decimal(value)
    else:
        with pytest.raises(RuntimeError):
            p.crash_cap()


def test_create_stops_before_any_build_when_the_cap_is_wrong(monkeypatch):
    monkeypatch.setenv('OMNI_QA_BUILD_MAX_USD', '9')
    with mock.patch.object(p, 'new_account', side_effect=AssertionError('an account was created')):
        with pytest.raises(RuntimeError):
            p.stage_crash_create({})


CAP = 'crash: reservation within the hard cap'


def test_the_reservation_above_the_hard_cap_fails_the_check():
    assert verify('0.11227', '0.11887', estimated='2.00')[CAP]['ok'] is True
    assert verify('0.11227', '0.11887', estimated='2.01')[CAP]['ok'] is False
    assert verify('0.11227', '0.11887', estimated=None)[CAP]['ok'] is False


def test_a_cap_above_two_dollars_is_refused(monkeypatch):
    monkeypatch.setenv('OMNI_QA_BUILD_MAX_USD', '2.01')
    with pytest.raises(RuntimeError):
        p.crash_cap()
    monkeypatch.delenv('OMNI_QA_BUILD_MAX_USD')
    with pytest.raises(RuntimeError):                    # unset is not a default
        p.crash_cap()


def test_an_unknown_crash_at_is_never_replaced_by_a_default(monkeypatch):
    monkeypatch.setenv('POSTDEPLOY_CRASH_AT', 'sometime')
    with pytest.raises(RuntimeError, match='sometime'):
        p.crash_at()


def test_the_round_clause_only_applies_to_crash_at_round():
    spec_only = [('a', 0, 'architecture', 'ok', at(1)), ('b', 0, 'repair', 'ok', at(5))]
    rec = {'resumed_from': {'checkpoint': 'spec'}}
    assert p.resume_verdict(spec_only, rec, 'spec')[0] is True
    assert p.resume_verdict(spec_only, rec, 'round')[0] is False
    done = spec_only[:1] + [('a', 1, 'codegen', 'ok', at(2))] + spec_only[1:]
    assert p.resume_verdict(done, rec, 'round')[0] is True
