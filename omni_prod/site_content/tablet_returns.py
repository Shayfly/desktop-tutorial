"""The visual check at tablet size, after the build passed (track E08, OMNI_SITE_TABLET = off | owner, off by default).

visual_qa looks at a page at 1440x900 and 390x844. Between them a site often breaks: three columns that no longer fit, a menu that is neither the desktop's nor the
phone's. The owner's rule is that no new check stops a build, so this is not a gate of the chain. It runs when the build is over, on a version that passed every gate:

  1. one look (tablet_look: visual_qa's own script and audit at a third size, one browser run, no model);
  2. the layout findings (RETURN_KINDS, what the check already enforces at its two sizes) go back to the build's own developer on the site crew's return road
     (crew_review.ReviewStage._return: the repairer, the guards of a repair round, then the WHOLE chain), at most MAX_RETURNS times;
  3. a revision replaces the version before it only when the whole chain passed, no check of the chain says less than it said, and a second look shows fewer
     layout findings and more of no kind. Otherwise the version before it is delivered;
  4. what is left is recorded by name (site_route.tablet: `open_findings`), and the site is delivered.

Nothing here fails a build that passed: a look, a repair, a budget, a deadline or a defect of this stage ends the stage. Only the owner's stop, the queue's own time
limit and a lost claim go up. No return is started on a build that continued from a checkpoint or already used its one recovery (a second lost worker would fail a
site that passed), on a plan-governed build, or with less of the build's time left than a return needs. Those builds still get the look. The money of a return is the
build's own budget. One reserve and one comparison are shared with the free game's returns (game_free/picture_returns.py), which take the same road.

visual_qa.py is part of the gates' identity (pipeline_identity) and is not touched: its script is opened at TABLET here, so with the flag off every build is checked
by the very bytes of main.
"""
from __future__ import annotations

import copy
import dataclasses
import logging
from collections import Counter
from types import SimpleNamespace

from ..browser_probe import BROWSER_PROFILE
from ..sandbox_script import staged_script
from ..visual_qa import DEFAULT_ENFORCED, SCRIPT, VISUAL_FAILURE_ID, VisualQAExecutor, _counts, parse
from . import crew_review as CR

_LOG = logging.getLogger(__name__)
TABLET = {'width': 768, 'height': 1024, 'mobile': True}
MAX_RETURNS = 2                         # as the crew's reviewer and the page developer's rounds
MAX_SENT = 8                            # findings in one return, as visual_qa sends at its two sizes
MAX_KEPT = 40
RETURN_KINDS = DEFAULT_ENFORCED         # layout only; the other kinds are recorded, not returned
SIZE = f"{TABLET['width']}x{TABLET['height']}"


_SIZES = '"mobile": (390, 844, True)}[sys.argv[1]]'          # where visual_qa.SCRIPT names the sizes it opens


def tablet_script() -> str:
    """visual_qa.SCRIPT that also opens 'tablet'. Raises when the script no longer names its sizes there: never a look at another size."""
    if SCRIPT.count(_SIZES) != 1:
        raise ValueError('visual_qa.SCRIPT no longer names its sizes as tablet_returns._SIZES expects')
    return SCRIPT.replace(_SIZES, _SIZES.replace('}', f', "tablet": ({TABLET["width"]}, {TABLET["height"]}, {TABLET["mobile"]})}}'))


def tablet_look(repository, run) -> dict:
    """The audit of "/" at TABLET: {'status': PASS | FINDINGS, 'findings', 'counts', ...}, or NOT_RUN with its reason (never read as a pass)."""
    from ..verification_verdict import reraise_control
    try:
        staged, argv = staged_script(repository, 'visual_qa', tablet_script(), 'tablet')
        result = run(staged, argv, 'visual-tablet', profile=BROWSER_PROFILE)
    except Exception as exc:
        reraise_control(exc)
        return {'status': 'NOT_RUN', 'reason': f'{type(exc).__name__}: {exc}'[:200]}
    data, _ = parse(result.get('stdout', ''))
    if int(result.get('returncode', 0) or 0) != 0 or not isinstance(data, dict) or not isinstance(data.get('findings'), list):
        return {'status': 'NOT_RUN', 'reason': f"no usable visual report at tablet size (exit {result.get('returncode')})"}
    if not int(data.get('controls') or 0) + int(data.get('text_elements') or 0) and not data['findings']:
        return {'status': 'NOT_RUN', 'reason': 'no control and no text element was inspected'}
    return {'status': 'FINDINGS' if data['findings'] else 'PASS', 'findings': data['findings'], 'counts': _counts(data['findings']),
            'controls': data.get('controls'), 'text_elements': data.get('text_elements')}


def failures_for(verdict: dict) -> list:
    """VISUAL is the id each builder's repairer already knows (owners.DESIGN_OWNED on the library route)."""
    from ..autonomous_core import AcceptanceFailure
    return [AcceptanceFailure(VISUAL_FAILURE_ID, f"visual (tablet {SIZE}) {f['kind']}: {f['at']} {f['detail']}".strip(),
                              f'Fix the layout at tablet width ({SIZE}). Desktop (1440x900) and mobile (390x844) already pass: keep them, and every word, as they are.')
            for f in verdict['findings'][:MAX_SENT]]


def _layout(findings: list) -> list:
    return [f for f in findings if f['kind'] in RETURN_KINDS]


def _not_better(before: list, after: list) -> str:
    """Why a revision's look is not a clear gain; '' = it is."""
    old, new = Counter(f['kind'] for f in before), Counter(f['kind'] for f in after)
    more = sorted(k for k in new if new[k] > old[k])
    if more:
        return 'the look at the revision found more: ' + ', '.join(f'{k} {old[k]} -> {new[k]}' for k in more)
    if len(_layout(after)) >= len(_layout(before)):
        return 'the look at the revision still shows every layout finding'
    return ''


_COPIED = ('site_report', 'site_feedback', 'site_legal_written')      # what the library route's repairer edits in place


def _route_state(core) -> dict:
    """What the library route keeps on the core about the version it wrote (its stylesheet, render and report): the evidence reads it after the loop."""
    return {k: copy.deepcopy(v) if k in _COPIED else v for k, v in vars(core).items() if k.startswith('site_')}


def _restore_route(core, state: dict) -> None:
    for key in [k for k in vars(core) if k.startswith('site_') and k not in state]:
        delattr(core, key)
    vars(core).update(state)


class TabletReturns(CR.ReviewStage):
    """ReviewStage's return road with a measurement in the place of a reviewer; `run` is this module's."""
    failures_for = staticmethod(failures_for)

    def __init__(self, gateway):
        self.routed = gateway
        self.record = {'status': 'installed', 'flag': 'owner', 'size': SIZE, 'max_returns': MAX_RETURNS, 'looks': [], 'returns': [], 'result': 'unchanged'}

    def no_room_for_the_chain(self, core) -> str:
        from ..game_free.picture_returns import PictureReturns
        return PictureReturns.no_room_for_the_chain(self, core)

    def _may_not_return(self, core, resumed_stage) -> str:
        """Why no return may start now; '' = it may."""
        from ..agent_os.recorder import PlanAdmittedExecutor
        from ..behavior_acceptance import find_in_chain
        from ..game_free.picture_returns import PictureReturns
        if resumed_stage is not None or getattr(getattr(core, 'checkpoint_hook', None), 'epoch', 0):
            return 'this build continued from a checkpoint or lost a worker once: a return would risk a site that passed'
        if find_in_chain(core.executor, PlanAdmittedExecutor) is not None:
            return 'a plan-governed build: a return is not in the approved plan and would fail the build'
        if len(self.record['returns']) >= MAX_RETURNS:
            return f'{MAX_RETURNS} returns made'
        return PictureReturns._no_time(self, core)

    def _look(self, run, repo: dict) -> dict:
        look = tablet_look(repo, run)
        self.record['looks'].append({'look': len(self.record['looks']) + 1, 'repository_sha256': CR._sha(repo),
                                     **{k: v for k, v in look.items() if k != 'findings'}})
        return look

    def _open(self, findings: list) -> None:
        self.record['open_findings'] = [dict(f, returned_for_repair=f['kind'] in RETURN_KINDS) for f in findings[:MAX_KEPT]]
        self.record['open_total'] = len(findings)

    def run(self, core, result, *, resumed_stage: str | None):
        from ..behavior_acceptance import find_in_chain
        from ..game_free.picture_returns import _tolerated
        from ..verification_verdict import reraise_control
        record, report = self.record, getattr(result, 'report', None)
        if getattr(result, 'status', None) != 'ready' or not getattr(report, 'passed', False):
            record.update(status='not_run', reason='the build did not pass its gates')
            return result
        kept = (dict(result.repository), report)
        try:
            visual = find_in_chain(core.executor, VisualQAExecutor)
            run = getattr(getattr(visual, '_inner', None), '_run', None)
            if visual is None or not visual._enabled or not callable(run):
                record.update(status='not_run', reason='the visual check of this build has no browser to run')
                return result
            for kept in self._versions(core, result, run, *kept, resumed_stage):
                pass
        except Exception as exc:        # noqa: BLE001 -- the last version that passed everything is delivered, whatever broke here
            if not isinstance(exc, _tolerated()):
                reraise_control(exc)
            record.update(status='failed', reason=getattr(exc, 'reason', 'stage_error'), detail=f'{type(exc).__name__}: {exc}'[:500])
            _LOG.error('SITE_TABLET_FAILED %s: %s', record['reason'], record['detail'][:300])
        repo, new_report = kept
        replaced = new_report is not report
        record.update(result='replaced' if replaced else 'unchanged', shipped=CR._sha(repo))
        _LOG.info('SITE_TABLET status=%s looks=%s returns=%s open=%s result=%s', record['status'], len(record['looks']), len(record['returns']),
                  record.get('open_total'), record['result'])
        return dataclasses.replace(result, repository=repo, report=new_report, full_failures=()) if replaced else result

    def _versions(self, core, result, run, repo: dict, report, resumed_stage):
        """Yields every version that may be delivered, the best last. Stops at the first return that is not a clear gain."""
        record = self.record
        record['status'] = 'running'
        look = self._look(run, repo)
        if look['status'] == 'NOT_RUN':
            record.update(status='not_run', reason=look['reason'])
            return
        while True:
            self._open(look['findings'])
            if not _layout(look['findings']):
                record['status'] = 'repaired' if record['returns'] else 'passed'
                return
            short = self._may_not_return(core, resumed_stage)
            if short:
                record.update(status='open', reason=short)
                _LOG.warning('SITE_TABLET_OPEN %s: %s', short, '; '.join(f"{f['kind']} {f['at']}" for f in _layout(look['findings'])[:MAX_SENT]))
                return
            adopted = self._one_return(core, result, run, repo, look)
            if adopted is None:
                record.update(status='open', reason='the revision was not taken: ' + str(record['returns'][-1].get('rejected')))
                return
            repo, report, look = adopted
            yield repo, report

    def _one_return(self, core, result, run, repo: dict, look: dict):
        """(repository, report, its look) of a revision that is a clear gain, or None: then the evidence is that of the version before it."""
        from ..game_free.picture_returns import chain_worse
        chain, route, taken = CR._chain_state(core.executor), _route_state(core), False
        # the crew reviewer's returns came first and are not in result.repair_rounds: the round index of this one follows them
        earlier = len((getattr(getattr(core, 'site_crew_review', None), 'record', None) or {}).get('returns') or ())
        try:
            passed, candidate, report = self._return(core, result.spec, repo, {'findings': _layout(look['findings'])},
                                                     SimpleNamespace(repair_rounds=int(result.repair_rounds or 0) + earlier))
            if not passed:
                return None
            entry = self.record['returns'][-1]
            worse = chain_worse(chain, CR._chain_state(core.executor))
            why = 'a check of the chain says less of the revision: ' + '; '.join(worse[:6]) if worse else ''
            if not why:
                after = self._look(run, candidate)
                why = after['reason'] if after['status'] == 'NOT_RUN' else _not_better(look['findings'], after['findings'])
            if why:
                entry.update(rejected=why[:400], evidence='restored to the version that ships')
                return None
            entry['adopted'] = taken = True
            return candidate, report, after
        finally:
            if not taken:
                CR._restore(chain)
                _restore_route(core, route)


def install(core, *, gateway) -> None:
    core.site_tablet = TabletReturns(gateway)


def after_the_reviewer(engine, result, *, resumed_stage: str | None = None):
    """The crew's reviewer first (the same object back when it is not installed), then this stage on the version it left."""
    core = getattr(engine, 'core', engine)
    return core.site_tablet.run(core, CR.run(engine, result, resumed_stage=resumed_stage), resumed_stage=resumed_stage)


def report(core) -> dict | None:
    stage = getattr(core, 'site_tablet', None)
    return dict(stage.record) if isinstance(stage, TabletReturns) else None
