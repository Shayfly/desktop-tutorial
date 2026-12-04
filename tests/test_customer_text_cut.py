"""Review of #639, finding F4: the customer's text over the 60,000-character ceiling was cut silently, and the game spec
carried the whole request twice (summary and R1). Each place that bounds customer text now says so in a
CUSTOMER_TEXT_CUT error line naming the original and the kept length, and keeps the same note for its evidence. The real
code of each place runs; only the model is a recording double (the boundary here is the prompt, not the provider)."""
import json
import logging

import pytest

from omni_prod.design_review import DesignCritic
from omni_prod.g_apple import reviewers
from omni_prod.game_kit.builder import GameArchitect, GameState
from omni_prod.output_continuation import CUSTOMER_TEXT_CHARS, customer_text

LONG = 'ab' * 35_000                     # 70,000 characters
SHORT = 'A bakery in Haifa with fresh bread'


def _cut_lines(caplog):
    return [r.getMessage() for r in caplog.records if 'CUSTOMER_TEXT_CUT' in r.getMessage()]


def test_the_helper_cuts_loudly_and_keeps_short_text_whole(caplog):
    caplog.set_level(logging.ERROR)
    assert customer_text(SHORT, where='x') == (SHORT, None)
    assert customer_text(None, where='x') == ('', None)
    assert not _cut_lines(caplog)
    text, note = customer_text(LONG, where='here')
    assert text == LONG[:CUSTOMER_TEXT_CHARS]
    assert note == {'where': 'here', 'original_chars': 70_000, 'kept_chars': CUSTOMER_TEXT_CHARS}
    assert _cut_lines(caplog) == ['CUSTOMER_TEXT_CUT where=here original_chars=70000 kept_chars=60000']


def test_the_design_critic_says_the_request_was_cut(caplog):
    caplog.set_level(logging.ERROR)
    critic = DesignCritic(None, request_text=LONG)
    assert len(critic.request_text) == CUSTOMER_TEXT_CHARS
    assert critic.request_text_cut == {'where': 'design_review.request_text', 'original_chars': 70_000,
                                       'kept_chars': CUSTOMER_TEXT_CHARS}
    assert _cut_lines(caplog) == ['CUSTOMER_TEXT_CUT where=design_review.request_text original_chars=70000 '
                                  'kept_chars=60000']
    assert DesignCritic(None, request_text=SHORT).request_text_cut is None


class Recorder:
    def __init__(self):
        self.users = []

    def complete_json(self, **kwargs):
        self.users.append(json.loads(kwargs['user']))
        return {'findings': []}


def test_the_brand_reviewer_verdict_says_the_business_text_was_cut(caplog):
    caplog.set_level(logging.ERROR)
    gateway = Recorder()
    verdict = reviewers.review(gateway, 'brand_category', {'desktop': b'png'}, business=LONG)
    assert len(gateway.users[0]['business']) == CUSTOMER_TEXT_CHARS
    assert verdict['input_cut'] == {'where': 'g_apple.reviewers.brand_category.business', 'original_chars': 70_000,
                                    'kept_chars': CUSTOMER_TEXT_CHARS}
    assert len(_cut_lines(caplog)) == 1
    assert 'input_cut' not in reviewers.review(Recorder(), 'brand_category', {'desktop': b'png'}, business=SHORT)


def test_the_game_spec_holds_the_request_once_and_says_when_it_was_cut(caplog):
    caplog.set_level(logging.ERROR)
    state = GameState(build_id='b1')
    request = SHORT + ' ' + 'jump and run ' * 10
    spec = GameArchitect(state).create_spec(request)
    stored = json.dumps(spec.to_dict())
    assert stored.count(request.strip()) == 1            # the request is in the spec once (summary), not twice
    assert state.request_cut is None and not _cut_lines(caplog)
    state = GameState(build_id='b2')
    spec = GameArchitect(state).create_spec(LONG)
    assert len(spec.summary) == CUSTOMER_TEXT_CHARS
    assert state.request_cut == {'where': 'game_kit.spec.summary', 'original_chars': 70_000,
                                 'kept_chars': CUSTOMER_TEXT_CHARS}
    assert len(_cut_lines(caplog)) == 1
    assert len(json.dumps(spec.to_dict())) < CUSTOMER_TEXT_CHARS + 2_000   # one copy, not two


@pytest.mark.parametrize('where', ['', None])
def test_a_cut_without_a_place_is_refused(where):
    with pytest.raises(ValueError):
        customer_text(LONG, where=where)
