"""The model's accepted answer (the game's code and the list of what is in it), kept before its pictures and clips are made.

Those take minutes and most of the build's money, and until they are done the build had only the plan to continue from: a worker lost there, or a picture that
could not be drawn, paid for the code again and got ANOTHER game, whose list may name other characters than the ones already paid for. The answer is kept on the
save point of the plan (stage 'spec', `written`). A build that continues from it runs the same steps with the same answer in place of the model call: the answer is
checked again by today's checker, and pictures and clips are read back by their keys, as in every restart from the plan.

A build that fails leaves the answer for the customer's next try, unless the answer is what fails it: then it is let go, the next try writes the game anew, and the
customer is told so (`let_go`, build_announcement.py and app.js). Each build counts at most once, and only for a fault of the answer or of our code on it:
  * the same picture twice: Google said it drew nothing or drew it unusable, it is over our own limit, or its price is over the cap (OF_THE_PICTURE);
  * the same error twice, of the kind that text brings about (OF_THE_TEXT);
  * MAX_STOPS builds that ended for any other fault: an error of our code, a failure of a picture we do not know, checks that did not pass.
Not counted, however often: the owner's stop, a time limit, a lost worker, an outage, a refused key, spending switched off and a budget that ran out. A new game would
meet the same wall after its code was paid for again.

Not covered: an answer that the REPAIRER got accepted after the first ones were refused. A worker lost during the pictures of that round pays for that repair again."""
from __future__ import annotations

import copy
import logging

from .. import game_studio_art as GA

_LOG = logging.getLogger(__name__)
VERSION = 1
MAX_STOPS = 5
THE_SAME = 2
OF_THE_TEXT = (ValueError, TypeError, LookupError, AttributeError)          # UnicodeEncodeError is a ValueError
# In the reason of a failed picture (game_studio_art: '<type>: <text>'). The only failures that are about what was asked:
OF_THE_PICTURE = ('Google returned no image', GA.NOT_TRANSPARENT, ' does not fit ', ' USD cap of ', 'SubmissionCapReached: ')
# and the ones that say nothing about the game: an outage, a request of unknown outcome, a refused key, a limit of requests, spending switched off
OUTSIDE = ('CapabilityOutcomeUnknown: ', 'AmbiguousSubmission: ', 'ProviderRateLimited: ', 'ModelPolicyViolation: ', 'ModelGatewayError: ', 'ConnectionError: ', 'ConnectionResetError: ',
           'TimeoutError: ', 'URLError: ', 'OperationalError: ', 'refused the image request (HTTP 401)', 'refused the image request (HTTP 403)', 'refused the image request (HTTP 404)', 'refused the image request (HTTP 429)')
NOT_CHECKED = ('time_budget', 'repair_model_unavailable', 'needs_customer_input', 'resumed_check_not_run')          # a build that failed without a verdict on the game


class AnswerGateway:
    """The code writer's gateway: the kept answer first, when the build continues from one; every other call goes to the model. Everything else passes through."""

    def __init__(self, inner, state):
        self._inner, self._state = inner, state
        self.kept = None            # what a build that continues was given, until it is used
        self.last = None            # the latest answer as it came: before its form is repaired (game_studio_art.fit_answer)
        self.failed, self.stops = {}, 0         # of this answer, over all the builds that used it: what failed -> how often, and how many builds
        self.saved = None           # (the plan, the record) as it was kept: what the next try is given, whatever the repairer answered since
        self.counted = False        # this build was counted (or found not to count)
        self.let_go = False         # this build dropped the answer: the customer is told

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def complete_json(self, **kwargs):
        if self.kept is not None:
            kept, self.kept = self.kept, None
            self.failed, self.stops = dict(kept.get('failed') or {}), int(kept.get('stops') or 0)
            self._state.fight_said, self._state.fight_denied = bool(kept.get('fight_said')), bool(kept.get('fight_denied'))
            _LOG.info('GAME_ANSWER_CONTINUED build=%s: the code already written is used, the model is not asked', self._state.build_id)
            answer = kept['answer']
        else:
            answer = self._inner.complete_json(**kwargs)
            self.failed, self.stops = {}, 0
        self.last = copy.deepcopy(answer)
        return answer


def install(engine) -> None:
    """Only a game with generated art has something to lose between its code and its first save point."""
    if engine.game_state.art_plan is not None:
        engine.generator.gateway = AnswerGateway(engine.generator.gateway, engine.game_state)
        engine.generator.save_point = lambda payload: engine._checkpoint('spec', payload)
        engine.generator.later_point = lambda: ((getattr(engine.checkpoint_hook, 'last', None) or {}).get('stage') or 'spec') != 'spec'          # what was really stored, not what was tried


def keep(generator, spec) -> None:
    """After the model's answer was accepted, before its pictures. A refused answer (the build then repairs it) is not kept."""
    gateway, state = generator.gateway, generator.state
    if isinstance(gateway, AnswerGateway) and state.rejection is None and isinstance(gateway.last, dict):
        gateway.saved = spec, {'version': VERSION, 'answer': gateway.last, 'fight_said': state.fight_said, 'fight_denied': state.fight_denied,
                               'failed': gateway.failed, 'stops': gateway.stops}
        generator.save_point({'spec': spec, 'written': gateway.saved[1]})


def _head(failed: dict) -> str:
    """The reason that decided: the last one, not the one of the first try."""
    return str(failed.get('reason')).split(' (after one retry')[0]


def count_failures(generator) -> None:
    """After the pictures: one of them is about to stop the build (builder._stop_on_art_failure)."""
    art = generator.state.art
    bad = [f for f in ((art.report if art is not None else None) or {}).get('failed', []) if f.get('asked') and f.get('kind') != 'pose']
    if bad:
        of_it = sorted({str(f.get('role')) for f in bad if any(p in _head(f) for p in OF_THE_PICTURE)})
        _count(generator, of_it, fault=bool(of_it) or any(not any(p in _head(f) for p in OUTSIDE) for f in bad))


def count_end(generator, exc: Exception | None = None, stop_reason: str | None = None) -> None:
    """The build failed (autonomous_core.build): with this error, or, without one, because its checks did not pass. A lost worker never gets here."""
    from ..model_gateway import ModelGatewayError
    from ..verification_verdict import control_exceptions
    from .builder import GameArtFailed
    if exc is None:
        _count(generator, [], fault=stop_reason not in NOT_CHECKED)
    elif isinstance(exc, GameArtFailed):          # of a repair round: the first round was counted when it failed
        count_failures(generator)
    else:
        outside = isinstance(exc, (*control_exceptions(), ModelGatewayError)) or f'{type(exc).__name__}: ' in OUTSIDE
        _count(generator, [f'error {type(exc).__name__}'] if isinstance(exc, OF_THE_TEXT) else [], fault=not outside)


def _count(generator, names, *, fault: bool) -> None:
    """Once in a build, and only while the kept answer is what the next try would be given: write the count down with it, or let it go."""
    gateway = generator.gateway
    if not isinstance(gateway, AnswerGateway) or gateway.saved is None or gateway.counted or generator.later_point():
        return
    gateway.counted = True
    if not fault:
        return
    spec, record = gateway.saved
    failed = {**record['failed'], **{n: int(record['failed'].get(n) or 0) + 1 for n in names}}
    record = {**record, 'failed': failed, 'stops': record['stops'] + 1}
    if record['stops'] < MAX_STOPS and max(failed.values(), default=0) < THE_SAME:
        generator.save_point({'spec': spec, 'written': record})
        return
    _LOG.warning('GAME_ANSWER_LET_GO build=%s: failed=%s stops=%s, the next try writes the game again', generator.state.build_id, failed, record['stops'])
    gateway.let_go = True
    generator.save_point({'spec': spec})


def evidence(engine) -> dict:
    """{'game_written_anew': True} for a failed build that dropped the kept answer; {} for every other build."""
    gateway = getattr(getattr(getattr(engine, 'core', engine), 'generator', None), 'gateway', None)
    return {'game_written_anew': True} if isinstance(gateway, AnswerGateway) and gateway.let_go else {}


def continue_with(generator, written) -> bool:
    """Hand a build that continues the answer it was stopped with. False, and the model is asked: another version of the record, or no art in this build."""
    if not isinstance(generator.gateway, AnswerGateway) or not isinstance(written, dict) or written.get('version') != VERSION or not isinstance(written.get('answer'), dict):
        _LOG.warning('GAME_ANSWER_NOT_USED build=%s: the stored answer is not one this build can use', generator.state.build_id)
        return False
    generator.gateway.kept = copy.deepcopy(written)
    return True
