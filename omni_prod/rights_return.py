"""One return of a finished product whose text still holds a borrowed name (rights_product.Meaning.give_back). The road is the one the other reviewers of a finished
product use: the developer's answer passes the guards of a repair round and the whole chain, or the version that passed is delivered. A free game takes its own form of
that road, which also refuses a revision that lost something of the game."""
from __future__ import annotations

import dataclasses
import logging

from .game_free import picture_returns as X
from .site_content import crew_review as CR

_LOG = logging.getLogger(__name__)


class _Road(X.PictureReturns):
    """`_one_return` of a free game; `_return` of every other product. No model looks at anything: what was found is a word in the text."""

    def __init__(self, gateway, stage, meaning):
        super().__init__(gateway, stage)
        self.meaning = meaning
        self.failures_for = lambda verdict: meaning.failures(verdict['findings'])
        self.record = {'returns': [], 'result': 'unchanged'}

    def _look(self, sha: str, purpose: str) -> dict:
        return {'status': 'REVIEWED', 'findings': [], 'not_sure': []}

    def _look_is_not_a_gain(self, look: dict, agreed: list, known: list, entry: dict) -> str:
        return ''

    def _not_a_gain(self, repo: dict, candidate: dict, before: dict, chain: list, chain_after: list) -> str:
        return self.no_fewer_names(repo, candidate) or super()._not_a_gain(repo, candidate, before, chain, chain_after)

    def no_fewer_names(self, repo: dict, candidate: dict) -> str:
        was, now = self.meaning.borrowed_count(repo), self.meaning.borrowed_count(candidate)
        return '' if now < was else f'the revision does not have fewer borrowed names ({was} before, {now} now)'


def _why_not(road: _Road, core, result, *, resumed_stage, recovered: bool) -> str:
    from .agent_os.recorder import PlanAdmittedExecutor
    from .behavior_acceptance import find_in_chain
    if resumed_stage == 'finished':
        return 'the build only delivers a version that was finished before'
    if getattr(result, 'status', None) != 'ready' or not getattr(getattr(result, 'report', None), 'passed', False):
        return 'the build did not pass its checks'
    if recovered:
        return 'a worker of this build was lost once: a return would risk a version that passed'
    if find_in_chain(getattr(core, 'executor', None), PlanAdmittedExecutor) is not None:
        return 'a plan-governed build: a return is not in the approved plan and would fail the build'
    if int(getattr(result, 'repair_rounds', 0) or 0) >= int(core.max_repair_rounds):
        return 'the build used all its repair rounds'
    return road._no_time(core)


def _free_stage(executor):
    """The free game's own stage, wherever it stands: in the chain, or beside the others in the group that runs them together. None for every other product."""
    from .behavior_acceptance import MAX_CHAIN
    from .game_free.builder import FreeProbeExecutor
    for _ in range(MAX_CHAIN):
        if executor is None:
            return None
        for node in (executor, *(getattr(executor, '__dict__', {}).get('_stages') or ())):
            if isinstance(node, FreeProbeExecutor):
                return node
        executor = getattr(executor, '__dict__', {}).get('_inner')
    return None


def run(meaning, engine, result, found: list[dict], *, gateway, resumed_stage=None, recovered: bool = False):
    """(what happened, the result to deliver)."""
    core = getattr(engine, 'core', engine)
    stage = _free_stage(getattr(core, 'executor', None))
    road = _Road(gateway, stage, meaning)
    said = {'found': found, 'result': 'unchanged'}
    why = _why_not(road, core, result, resumed_stage=resumed_stage, recovered=recovered)
    if why:
        return {**said, 'status': 'not_run', 'reason': why}, result
    repository, adopted = dict(result.repository), None
    try:
        if stage is not None:
            taken = road._one_return(core, result, repository, found, [], road._measures())
            adopted = taken and (taken[0], taken[1])
        else:
            chain = CR._chain_state(core.executor)
            passed, candidate, report = road._return(core, result.spec, repository, {'findings': found}, result)
            if passed and (why := road.no_fewer_names(repository, candidate)):          # it passed, and did not do what it was returned for: the version before it stays
                CR._restore(chain)
                road.record['returns'][-1].update(rejected=why, evidence='restored to the version that ships')
                passed = False
            adopted = (candidate, report) if passed else None
    except Exception as exc:  # noqa: BLE001 -- the version that passed everything is delivered; the owner's stop goes up
        from .verification_verdict import reraise_control
        if not isinstance(exc, X._tolerated()):
            reraise_control(exc)
        reason = getattr(exc, 'reason', None) or type(exc).__name__
        _LOG.warning('RIGHTS_RETURN_FAILED %s: %s', reason, str(exc)[:200])
        return {**said, 'status': 'failed', 'reason': str(reason)[:200], 'returns': road.record['returns']}, result
    if adopted is None:
        return {**said, 'status': 'not_taken', 'returns': road.record['returns']}, result
    changes = {'repository': adopted[0], 'report': adopted[1], 'full_failures': (), 'repair_rounds': int(getattr(result, 'repair_rounds', 0) or 0) + 1}
    return {**said, 'status': 'taken', 'result': 'replaced', 'returns': road.record['returns']}, dataclasses.replace(result, **changes)
