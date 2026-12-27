"""The size of the hero on a phone held sideways goes back to the developer once, AFTER the game passed every check (OMNI_GAME_PHONE_PLAY, the owner's account).

The probe's floor and ceiling (probe.HERO_MIN_SHARE, HERO_MAX_SHARE) are estimates, so the size alone never fails a check: in every play, in a replay after a deploy too, it is a warning
(builder.FreeProbeExecutor._size_warnings). It used to fail the first play, and then any end of the repair loop (its time, a model that did not answer, a repair that broke the game) failed
a build that had a good game in hand (review of #942).

  * The return is the picture reviewer's own road (picture_returns._one_return: the repairer, the guards of a repair round, the whole chain, _not_a_gain). Only what is looked at differs:
    the probe's measure instead of a model's look, so nothing is paid but the repair's one answer.
  * ONE return, and only when the loop left a repair round unused, so a build pays for no more answers than its rounds.
  * Whatever goes wrong, the version that passed is delivered, with its warning and a line for the owner (game_lines.size_lines).
  * A change after the build (edit.py) gets the warning and no return."""
from __future__ import annotations

import dataclasses

from .. import game_lines
from . import picture_returns as X

ACCEPTANCE_ID = 'GAME-SIZE'


def failures_for(verdict: dict) -> list:
    from ..autonomous_core import AcceptanceFailure
    return [AcceptanceFailure(ACCEPTANCE_ID, f"{f['problem']}. Fix only this and keep everything else: the rules, the levels, the controls and the look. Name no new sprite.", '') for f in verdict['findings']]


class SizeReturn(X.PictureReturns):
    failures_for = staticmethod(failures_for)

    def __init__(self, gateway, stage):
        super().__init__(gateway, stage)
        self.record = {'status': 'installed', 'max_returns': 1, 'looks': [], 'returns': [], 'result': 'unchanged'}

    def _sizes(self) -> list[dict]:
        return [{'kind': k, 'picture': 'phone_sideways', 'problem': line, 'certainty': 'sure'} for k, line in game_lines.size_warnings(self._measures())]

    def _look(self, sha: str, purpose: str) -> dict:
        return {'status': 'REVIEWED', 'findings': self._sizes(), 'not_sure': []}

    def _look_is_not_a_gain(self, look: dict, agreed: list, known: list, entry: dict) -> str:
        return 'the size of the hero is still outside the range' if look['findings'] else ''

    def _report_only(self, result, why: str):
        self.record.update(status='not_run', reason=why)
        return result

    def run(self, core, result, *, resumed_stage: str | None, recovered: bool = False):
        if not self._sizes() and getattr(result, 'status', None) == 'ready':
            self.record['status'] = 'nothing_to_return'
            return result
        out = super().run(core, result, resumed_stage=resumed_stage, recovered=recovered)
        # the return was a repair round of the build: what comes after it (the picture reviewer) numbers its own rounds from here
        return dataclasses.replace(out, repair_rounds=int(out.repair_rounds or 0) + len(self.record['returns'])) if self.record['returns'] else out

    def _versions(self, core, result, repo: dict, report):
        if int(result.repair_rounds or 0) >= int(core.max_repair_rounds):
            self.record.update(status='stopped', reason='the build used all its repair rounds')
            return
        short = self._no_time(core)
        if short:
            self.record.update(status='stopped', reason=short)
            return
        adopted = self._one_return(core, result, repo, self._sizes(), [], self._measures())
        self.record['status'] = 'repaired' if adopted else 'revision_rejected'
        if adopted:
            yield adopted[0], adopted[1]


def install(engine, *, gateway, stage) -> None:
    getattr(engine, 'core', engine).game_size_return = SizeReturn(gateway, stage)


def run(engine, result, *, resumed_stage: str | None = None, recovered: bool = False):
    """The worker's call after engine.build, before the picture reviewer. The same object back when phone play is off for this build."""
    core = getattr(engine, 'core', engine)
    stage = getattr(core, 'game_size_return', None)
    return stage.run(core, result, resumed_stage=resumed_stage, recovered=recovered) if isinstance(stage, SizeReturn) else result


def evidence(engine) -> dict:
    stage = getattr(getattr(engine, 'core', engine), 'game_size_return', None)
    return {'game_size_return': dict(stage.record)} if isinstance(stage, SizeReturn) else {}
