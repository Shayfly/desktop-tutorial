"""The model's accepted answer (the game's code and the list of what is in it), kept before its pictures and clips are made.

Those take minutes and most of the build's money, and until they are done the build had only the plan to continue from: a worker lost there, or a picture that
could not be drawn, paid for the code again and got ANOTHER game, whose list may name other characters than the ones already paid for. The answer is kept on the
save point of the plan (stage 'spec', `written`). A build that continues from it runs the same steps with the same answer in place of the model call: the answer is
checked again by today's checker, and pictures and clips are read back by their keys, as in every restart from the plan.

A picture that cannot be drawn stops the build (GameArtFailed), and the customer's next try asks for it again with the same answer. The failures are counted with the
answer, so that it does not hold the customer for ever: when Google said twice of the same picture that it drew nothing, or drew it unusable (THE_PICTURE), or after
MAX_STOPS stops, the answer is let go and the next try writes the game anew. A build that ends in an error after the pictures is counted too (count_error), and
the same error of the kind that text brings about counts like a picture: twice. The owner's stop, a time limit and a lost worker in the clips are not counted. Everything else (a lost worker, an outage, a refused key, spending switched
off, a reason nobody thought of) says nothing about the game and counts only as a stop: a new game would meet the same wall after its code was paid for again.

Not covered: an answer that the REPAIRER got accepted after the first ones were refused. A worker lost during the pictures of that round pays for that repair again."""
from __future__ import annotations

import copy
import logging

from .. import game_studio_art as GA

_LOG = logging.getLogger(__name__)
VERSION = 1
MAX_STOPS = 5
SAME_PICTURE = 2
OF_THE_ANSWER = (ValueError, TypeError, LookupError, AttributeError)          # errors that text brings about (UnicodeEncodeError is a ValueError): the same one twice is enough
THE_PICTURE = ('Google returned no image', GA.NOT_TRANSPARENT, ' does not fit ')          # in the reason of a failed picture: the only failures that are about what was asked


class AnswerGateway:
    """The code writer's gateway: the kept answer first, when the build continues from one; every other call goes to the model. Everything else passes through."""

    def __init__(self, inner, state):
        self._inner, self._state = inner, state
        self.kept = None            # what a build that continues was given, until it is used
        self.last = None            # the latest answer as it came: before its form is repaired (game_studio_art.fit_answer)
        self.saved = None           # the plan this answer was kept with: the answer is the one a next try would be given
        self.failed, self.stops = {}, 0         # of this answer, over all the builds that used it: picture -> lasting failures, and how often a picture stopped a build

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def complete_json(self, **kwargs):
        self.saved = None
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
        gateway.saved = spec
        generator.save_point({'spec': spec, 'written': {'version': VERSION, 'answer': gateway.last, 'fight_said': state.fight_said, 'fight_denied': state.fight_denied,
                                                        'failed': gateway.failed, 'stops': gateway.stops}})


def count_failures(generator, spec) -> None:
    """After the pictures: when one of them is about to stop the build (builder._stop_on_art_failure), write that down with the answer, or let the answer go."""
    gateway, state = generator.gateway, generator.state
    if not isinstance(gateway, AnswerGateway) or state.rejection is not None or state.art is None:
        return
    bad = [f for f in (state.art.report or {}).get('failed', []) if f.get('asked') and f.get('kind') != 'pose']
    if not bad:
        return
    gateway.stops += 1
    for role in sorted({str(f.get('role')) for f in bad if any(p in str(f.get('reason')).split(' (after one retry')[0] for p in THE_PICTURE)}):
        gateway.failed[role] = int(gateway.failed.get(role) or 0) + 1
    _keep_or_let_go(generator, spec)


def count_error(generator, exc: Exception) -> None:
    """The build ended in an error (autonomous_core.build). When this answer is still what the next try would be given, the error is counted with it: an answer that breaks every
    build after its pictures must not be given back for ever. Not counted: the owner's stop, a time limit (nothing is wrong with the answer) and a failed picture (counted above).
    A lost worker never gets here."""
    from ..build_control import BuildCancelled, BuildDeadline
    from ..verification_verdict import queue_timeouts
    from .builder import GameArtFailed
    gateway = generator.gateway
    if not isinstance(gateway, AnswerGateway) or gateway.saved is None or generator.later_point() or isinstance(exc, (BuildCancelled, BuildDeadline, GameArtFailed, *queue_timeouts())):
        return
    gateway.stops += 1
    if isinstance(exc, OF_THE_ANSWER):
        name = f'error {type(exc).__name__}'
        gateway.failed[name] = int(gateway.failed.get(name) or 0) + 1
    _keep_or_let_go(generator, gateway.saved)


def _keep_or_let_go(generator, spec) -> None:
    gateway, state = generator.gateway, generator.state
    if gateway.stops < MAX_STOPS and max(gateway.failed.values(), default=0) < SAME_PICTURE:
        keep(generator, spec)
        return
    _LOG.warning('GAME_ANSWER_LET_GO build=%s: failed=%s stops=%s, the next try writes the game again', state.build_id, gateway.failed, gateway.stops)
    generator.save_point({'spec': spec})


def continue_with(generator, written) -> bool:
    """Hand a build that continues the answer it was stopped with. False, and the model is asked: another version of the record, or no art in this build."""
    if not isinstance(generator.gateway, AnswerGateway) or not isinstance(written, dict) or written.get('version') != VERSION or not isinstance(written.get('answer'), dict):
        _LOG.warning('GAME_ANSWER_NOT_USED build=%s: the stored answer is not one this build can use', generator.state.build_id)
        return False
    generator.gateway.kept = copy.deepcopy(written)
    return True
