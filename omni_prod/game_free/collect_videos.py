"""A continued build that only delivers a finished version takes the clips the first build paid for and never received.

The build that is continued had passed every gate, so the engine returns its version as it is (autonomous_core, a `finished` save point) and no step asks for its videos. A clip that Google
was still making when that build ended is paid and in the journal, and would stay there. The owner's coordinator, 2026-12-23: 120 seconds for the whole collection, no paid request, the
version is checked again, and after any failure the version that was checked is delivered.

  * Only a clip with a row and an id in the journal is asked about (game_motion.draw_videos, collect_only). Nothing is bought, translated or drawn, and no model looks at the pictures.
  * The new version is the stored one with the builder's own files written again around the new clips. When the builder does not write the stored version letter for letter (other code made it),
    nothing is changed.
  * The whole verification chain runs on it once. Not passed, no time, an error: the version, the chain's evidence and the game's state are those from before.
  * Not run: a build whose worker was lost once (a second loss would fail a finished game), and a plan-governed build (a check of a new version is not in its approved plan)."""
from __future__ import annotations

import dataclasses
import logging
import time

from .. import game_motion as GM
from ..site_content import crew_review as CR
from .picture_returns import MIN_SECONDS_FOR_CHAIN, _tolerated

_LOG = logging.getLogger(__name__)
COLLECT_SECONDS = 120.0          # all of the collection: reading the game back, the waiting, the downloads and the cutting


def run(engine, result, *, resumed_stage: str | None, continues: bool, recovered: bool = False):
    """The worker's call after engine.build: the same object back unless clips came and the version with them passed."""
    core = getattr(engine, 'core', engine)
    state = getattr(core, 'game_state', None)
    if not continues or resumed_stage != 'finished' or getattr(getattr(state, 'art_plan', None), 'video', None) is None:
        return result
    if getattr(result, 'status', None) != 'ready' or not getattr(result.report, 'passed', False):
        return result
    record = core.paid_videos = {'status': 'not_run', 'limit_seconds': COLLECT_SECONDS, 'result': 'unchanged'}
    why = _not_now(core, recovered)
    if why:
        record['reason'] = why
        return result
    chain, game = CR._chain_state(core.executor), dict(vars(state))
    out = result
    try:
        out = _collect(core, state, result, record)
    except Exception as exc:        # noqa: BLE001 -- a version that passed everything is in hand: it is delivered, whatever broke here
        from ..verification_verdict import reraise_control
        if not isinstance(exc, _tolerated()):
            reraise_control(exc)      # the owner's stop, the queue's limit, a lost claim
        from ..secret_redaction import redact
        record.update(status='failed', reason=redact(f'{type(exc).__name__}: {str(exc)[:300]}'))
    finally:
        if out is result:
            CR._restore(chain)
            vars(state).clear()
            vars(state).update(game)
    record['result'] = 'unchanged' if out is result else 'replaced'
    _LOG.info('GAME_PAID_VIDEOS build=%s status=%s result=%s received=%s', state.build_id, record['status'], record['result'], len(record.get('received', [])))
    return out


def _not_now(core, recovered: bool) -> str:
    if recovered:
        return 'a worker of this build was lost once and the build has no recovery left: a second loss would fail a finished game'
    from ..agent_os.recorder import PlanAdmittedExecutor
    from ..behavior_acceptance import find_in_chain
    if find_in_chain(core.executor, PlanAdmittedExecutor) is not None:
        return 'a plan-governed build: a check of a new version is not in the approved plan and would fail the build'
    return _no_time(core, COLLECT_SECONDS + MIN_SECONDS_FOR_CHAIN)


def _no_time(core, needed: float) -> str:
    left = core.time_left() if callable(getattr(core, 'time_left', None)) else None
    return '' if left is not None and left >= needed else f'the build has {left if left is None else int(left)} s left, under the {int(needed)} s this needs'


def _collect(core, state, result, record):
    from . import builder as B
    started, repo = time.monotonic(), dict(result.repository)
    B.restore_state(state, repo)
    if state.art is None or getattr(state.art_plan, 'video', None) is None:
        record['reason'] = 'the version was made without generated art or without video'
        return result
    before, had = B._files(state), set(GM.asset_paths(GM.paths_of(state.art)))
    gateway = getattr(core.repairer, 'gateway', None)
    B._ensure_videos(state, progress=B._progress_of(gateway), stop=B._video_limits(gateway)['stop'], collect_only=started + COLLECT_SECONDS)
    received = sorted(set(GM.asset_paths(GM.paths_of(state.art))) - had)
    record.update(received=received, seconds=round(time.monotonic() - started, 1))
    if not received:
        record.update(status='nothing_received', reason=state.art.report['video'].get('error') or 'no clip that was paid for and is missing is ready')
        return result
    through = getattr(core, 'repository_transform', None) or (lambda files: files)
    if through({**repo, **before}) != repo:
        record.update(status='not_used', reason='the stored version is not the one the builder writes from it now: it is delivered as it is')
        return result
    late = _no_time(core, MIN_SECONDS_FOR_CHAIN)
    if late:
        record.update(status='not_used', reason=late)
        return result
    candidate = through({**repo, **B._files(state)})
    put_back = [_paid_look_off(core.executor), _failure_unsaid(core.executor)]
    state.repairs_over = True          # the size of the hero alone does not refuse the clips: no repair comes after this check (builder._rounds_left)
    try:
        report = core.executor.execute(repository=candidate, spec=result.spec)
    finally:
        state.repairs_over = False
        for step in put_back:
            step()
    observed = core._observed_failures(report)
    if not report.passed:
        record.update(status='rejected', reason='the version with the clips failed its checks: ' + '; '.join(f'{f.acceptance_id}: {f.message}'[:200] for f in observed[:8]))
        return result
    core._snapshot(int(result.repair_rounds or 0) + 1, candidate, report, 'passed', observed)
    record['status'] = 'collected'
    return dataclasses.replace(result, repository=candidate, report=report, full_failures=())


def _paid_look_off(executor):
    """The picture reviewer of the playtest is a paid model call and only informs: it does not run on this check. Answers what puts it back."""
    from ..behavior_acceptance import find_in_chain
    from .builder import FreeProbeExecutor
    probe = find_in_chain(executor, FreeProbeExecutor)
    if probe is None:
        return lambda: None
    kept, probe.review_gateway = probe.review_gateway, None
    return lambda: setattr(probe, 'review_gateway', kept)


def _failure_unsaid(executor):
    """The live log's line of a failed check ends with "repairing". Nothing is repaired here and the customer gets the version that was checked, so a failure is in the evidence only."""
    from ..behavior_acceptance import find_in_chain
    from ..build_control import ControlledExecutor
    said = find_in_chain(executor, ControlledExecutor)
    if said is None:
        return lambda: None
    said.failure_unsaid = True
    return lambda: setattr(said, 'failure_unsaid', False)


def evidence(engine) -> dict:
    """{'game_paid_videos': ...} for the build's evidence; {} on every build this stage was not asked about."""
    record = getattr(getattr(engine, 'core', engine), 'paid_videos', None)
    return {'game_paid_videos': dict(record)} if isinstance(record, dict) else {}
