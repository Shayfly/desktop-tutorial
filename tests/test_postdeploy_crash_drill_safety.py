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

from omni_prod import postdeploy_checks as p

BUILD = 'bld_drill'
SETTLE = 'crash: lost worker\'s calls are in the ledger and the settlement'
GUARD = 'crash: no other build is queued or running'


def at(m):
    return datetime(2026, 12, 4, 10, m, tzinfo=timezone.utc)


def guard(busy):
    asked = []

    def sql(query, params=()):
        asked.append((query, params))
        if query.startswith('SELECT id, status FROM build_jobs'):
            return list(busy)
        if query.startswith('SELECT status, recovery_attempts'):
            return [('running', 0, None, {'stage': 'round', 'round': 0})]
        raise AssertionError(query)
    state = {'crash_build': BUILD}
    p.RESULTS.clear()
    with mock.patch.object(p, 'sql', sql):
        p.stage_crash_guard(state)
    return state, {r['check']: r for r in p.RESULTS}, asked


def test_guard_refuses_when_a_customer_build_runs():
    state, results, asked = guard([('bld_customer', 'running'), ('bld_other', 'QUEUED')])
    assert results[GUARD]['ok'] is False
    assert 'NOT killing' in results[GUARD]['detail'] and 'bld_customer' in results[GUARD]['detail']
    assert any(q.startswith('SELECT id, status FROM build_jobs') and params == (BUILD,) for q, params in asked)
    assert "lower(status) IN ('queued', 'running')" in p.BUSY_SQL and 'id <> %s' in p.BUSY_SQL


def test_guard_passes_when_only_the_drill_build_is_active_and_records_the_row():
    state, results, _ = guard([])
    assert results[GUARD]['ok'] is True
    before = results['crash: state before the kill']
    assert before['ok'] is True and 'round 0' in before['detail'] and '"status": "running"' in before['detail']
    assert state['crash_row_before']['checkpoint'] == 'round 0'


def test_guard_failure_makes_the_stage_exit_nonzero(monkeypatch, tmp_path):
    monkeypatch.setattr(p, 'load_state', lambda: {'crash_build': BUILD})
    monkeypatch.setattr(p, 'save_state', lambda s: None)
    monkeypatch.setattr(p, 'store_results', lambda s: None)
    monkeypatch.setattr(p, 'start_api', lambda: None)
    monkeypatch.setattr(p, 'sql', lambda q, params=(): [('bld_customer', 'running')] if q.startswith('SELECT id') else
                        [('running', 0, None, None)])
    p.RESULTS.clear()
    with mock.patch('builtins.print'):
        assert p.main(['crash-guard']) == 1


def verify(ledger_authorized, settled):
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
            mock.patch.object(p, 'reservation', return_value={'status': 'SETTLED', 'settled': settled, 'estimated': '1.00'}), \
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
