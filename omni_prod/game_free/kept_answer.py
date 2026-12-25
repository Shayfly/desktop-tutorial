"""The model's accepted answer (the game's code and the list of what is in it), kept before its pictures and clips are made.

Those take minutes and most of the build's money, and until they are done the build had only the plan to continue from: a worker lost there, or a picture that
could not be drawn, paid for the code again and got ANOTHER game, whose list may name other characters than the ones already paid for. The answer is kept on the
save point of the plan (stage 'spec', `written`). A build that continues from it runs the same steps with the same answer in place of the model call: the answer is
checked again by today's checker, and pictures and clips are read back by their keys, as in every restart from the plan.

An answer is given back once per build. When a picture of it cannot be drawn the second time too, it is let go: the next try writes the game anew, so a look that
Google never draws does not hold the customer on the same failure."""
from __future__ import annotations

import copy
import logging

_LOG = logging.getLogger(__name__)
VERSION = 1


class AnswerGateway:
    """The code writer's gateway: the kept answer first, when the build continues from one; every other call goes to the model. Everything else passes through."""

    def __init__(self, inner, state):
        self._inner, self._state = inner, state
        self.kept = None            # what a build that continues was given, until it is used
        self.last = None            # the latest answer as it came: before its form is repaired (game_studio_art.fit_answer)
        self.replayed = False       # this build used a kept answer, and no other since

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def complete_json(self, **kwargs):
        if self.kept is not None:
            kept, self.kept, self.replayed = self.kept, None, True
            self._state.fight_said, self._state.fight_denied = bool(kept.get('fight_said')), bool(kept.get('fight_denied'))
            _LOG.info('GAME_ANSWER_CONTINUED build=%s: the code already written is used, the model is not asked', self._state.build_id)
            answer = kept['answer']
        else:
            answer, self.replayed = self._inner.complete_json(**kwargs), False
        self.last = copy.deepcopy(answer)
        return answer


def install(engine) -> None:
    """Only a game with generated art has something to lose between its code and its first save point."""
    if engine.game_state.art_plan is not None:
        engine.generator.gateway = AnswerGateway(engine.generator.gateway, engine.game_state)
        engine.generator.save_point = lambda payload: engine._checkpoint('spec', payload)


def keep(generator, spec) -> None:
    """After the model's answer was accepted, before its pictures. A refused answer (the build then repairs it) is not kept."""
    gateway, state = generator.gateway, generator.state
    if isinstance(gateway, AnswerGateway) and state.rejection is None and isinstance(gateway.last, dict):
        generator.save_point({'spec': spec, 'written': {'version': VERSION, 'answer': gateway.last, 'fight_said': state.fight_said, 'fight_denied': state.fight_denied}})


def let_go(generator, spec) -> None:
    """A picture of the kept answer failed in the build that continued it too: the save point is the plan alone again."""
    if isinstance(generator.gateway, AnswerGateway) and generator.gateway.replayed:
        _LOG.warning('GAME_ANSWER_LET_GO build=%s: its pictures failed twice, the next try writes the game again', generator.state.build_id)
        generator.save_point({'spec': spec})


def continue_with(generator, written) -> bool:
    """Hand a build that continues the answer it was stopped with. False, and the model is asked: another version of the record, or no art in this build."""
    if not isinstance(generator.gateway, AnswerGateway) or not isinstance(written, dict) or written.get('version') != VERSION or not isinstance(written.get('answer'), dict):
        _LOG.warning('GAME_ANSWER_NOT_USED build=%s: the stored answer is not one this build can use', generator.state.build_id)
        return False
    generator.gateway.kept = copy.deepcopy(written)
    return True
