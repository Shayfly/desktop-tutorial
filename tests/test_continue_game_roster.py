"""A fighting game with a roster that continues from a saved point (#923 with #933): the number of fighters, who they are, their motions and every picture stay, nothing is paid twice, and the model is
not asked again whether it is a fighting game. The real builder, video provider and budget journal against the local server of tests/test_google_video.py; no Google call, no money.
Mutations: tests/negative_controls/game_roster.json (CONTINUE)."""
import base64
import hashlib
import io
import json
from dataclasses import replace

import pytest
from PIL import Image

from omni_prod import game_motion as GM
from omni_prod import game_roster as R
from omni_prod.game_free import builder as B
from omni_prod.game_kit.builder import resume_request
from tests import test_continue_collects_paid_videos as TC
from tests.test_continue_game_video import Game, videos
from tests.test_game_free_sprites import Gateway
from tests.test_game_roster import FIGHT_GAME, FIGHT_SPRITES, OK, REQUEST, ROLES, SPRITES, fight_answer, late, lines_of, png, refuse, worst_cut
from tests.test_game_free_sprites import Transport
from tests.test_google_video import google  # noqa: F401  -- a fixture

CLIPS = 8 * 7 + 5
NOT_A_FIGHT = {'roster': False, 'fighters': None, 'quote': REQUEST}


class PerRole(Transport):
    """The fake drawer, giving each asked picture a mark of its own (the same words, the same picture), on the transparent sprites."""

    def __call__(self, req, **kwargs):
        said = json.load(super().__call__(req, **kwargs))
        part = said['candidates'][0]['content']['parts'][0]['inlineData']
        body = self.calls[-1]['body']
        if body['generationConfig']['imageConfig'].get('background') == 'TRANSPARENT':
            shade = hashlib.sha256(body['contents'][0]['parts'][0]['text'].encode()).digest()
            picture = Image.open(io.BytesIO(base64.b64decode(part['data']))).convert('RGBA')
            x, y = picture.width // 2, picture.height // 2
            picture.paste((shade[0], shade[1] % 100, shade[2], 255), (x - 4, y - 4, x + 4, y + 4))
            out = io.BytesIO()
            picture.save(out, format='PNG')
            part['data'] = base64.b64encode(out.getvalue()).decode()
        return io.BytesIO(json.dumps(said).encode())


class Fight(Game):
    def state(self, build, *, video=True, request=REQUEST):
        state = super().state(build, video=video)
        state.request = request
        state.art_plan = replace(state.art_plan, translate=lambda x: x if x.isascii() else 'a fighting game')
        return state

    def make(self, state, said=None):
        return {f.path: f.content for f in B.FreeGenerator(Gateway([said or fight_answer()] * 2), state).generate(None)}

    def go_on(self, state, files, *said):
        """As the worker does for a build that continues: the state is read back from the files and the model repairs the game."""
        repairer = B.FreeRepairer(Gateway(list(said) or [fight_answer()]), state)
        repairer.restore(files)
        assert repairer.can_repair()
        return {f.path: f.content for f in repairer.repair(spec=None, repo_summary={}, failures=[{'acceptance_id': 'X', 'message': 'm'}])}

    def bought(self):
        return self.paid(), len(self.pictures.calls)


@pytest.fixture
def game(google, monkeypatch):  # noqa: F811
    worst_cut(monkeypatch, strip=png('WEBP'), loop_mp4=OK)
    game = Fight(google)
    game.pictures = PerRole()          # two roles never share a picture, as real drawn pictures do not: the motion library takes equal bytes as one character
    return game


def on_page(files):
    art = json.loads(files['index.html'].split('window.__art = ')[1].split(';</script>')[0])
    return art.get('roster'), {r: set(m) for r, m in art['motions'].items()}


def test_a_fighting_game_read_back_is_the_same_game(game):
    first, second = game.state('first'), game.state('second')
    files = game.make(first)
    B.restore_state(second, files)
    assert game.paid() == CLIPS and B._files(second) == files
    assert second.art.roster is True and {**second.fight_choice, 'quote': None} == {**first.fight_choice, 'quote': None}
    assert (second.art.motions, second.art.live, second.art.video_done) == (first.art.motions, first.art.live, first.art.video_done)
    assert lines_of(second) == lines_of(first) == []


@pytest.mark.parametrize('said', [{}, {'fighting_game': NOT_A_FIGHT}, {'fighting_game': {'roster': True, 'fighters': 12, 'quote': REQUEST}}, {'sprites': []}], ids=['the-same', 'no-roster', 'twelve', 'names-nobody'])
def test_a_build_that_continues_keeps_the_fighters_and_pays_for_nothing_again(game, said):
    first, second = game.state('first'), game.state('second')
    files = game.make(first)
    before = game.bought()
    fixed = game.go_on(second, files, {**fight_answer(), **said})
    assert game.bought() == before and videos(fixed) == videos(files)
    assert on_page(fixed) == on_page(files) == (ROLES, {r: set(R.CORE) for r in ROLES})


def test_another_game_the_model_told_apart_stays_another_game(game):
    request = 'a trivia game about Street Fighter characters'
    other = {**fight_answer(), 'fighting_game': {'roster': False, 'fighters': None, 'quote': 'a trivia game about Street Fighter'}}
    first, second = game.state('first', request=request), game.state('second', request=request)
    files = game.make(first, other)
    before = game.bought()
    fixed = game.go_on(second, files, fight_answer())
    assert first.fight_choice['roster'] is False is second.fight_choice['roster'] and game.bought() == before
    assert on_page(files)[0] is None is on_page(fixed)[0]


def test_a_game_made_before_there_was_a_roster_gets_none_when_it_continues(game):
    """Its files say nothing of a choice: asking for 8 fighters now would refuse the game it has and buy a cast nobody approved in that build."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(R, 'is_fight', lambda text: False)
        files = game.make(game.state('first'))
    before, second = game.bought(), game.state('second')
    fixed = game.go_on(second, files)
    assert on_page(fixed)[0] is None and game.bought() == before and second.fight_choice['roster'] is False


def test_a_fighter_whose_picture_was_late_comes_back_in_the_build_that_continues(game):
    first, second = game.state('first'), game.state('second')
    with pytest.MonkeyPatch.context() as mp:
        late(mp, 2)
        files = game.make(first)
    assert on_page(files)[0] == ROLES[:7] and game.paid() == CLIPS - 7
    fixed = game.go_on(second, files)
    assert on_page(fixed) == (ROLES, {r: set(R.CORE) for r in ROLES}) and game.paid() == CLIPS and lines_of(second) == []


def test_a_late_fighter_that_was_paid_for_is_read_back_by_the_second_try(game):
    """The first build paid for his picture. The build that continues from the plan does not get him in time and asks once more: from the journal of the first build, not from Google."""
    game.make(game.state('first'))
    before = game.bought()
    with pytest.MonkeyPatch.context() as mp:
        late(mp, 1)
        files = game.make(game.state('second'))
    assert on_page(files)[0] == ROLES and game.bought() == before


def test_a_strike_that_was_refused_for_good_is_not_asked_again_and_its_stand_in_is_not_a_clip(game, monkeypatch):
    monkeypatch.setattr(GM, 'AFTER_REFUSAL', 'other-strike')
    first, second = game.state('first'), game.state('second')
    with pytest.MonkeyPatch.context() as mp:
        refuse(mp, motions=[('fighter-3', 'strike-b')])
        files = game.make(first)
    assert 'strike-b' in on_page(files)[1]['fighter-3'] and 'strike-b' not in first.art.motions['fighter-3']
    fixed = game.go_on(second, files)
    assert second.art.motions['fighter-3'] == first.art.motions['fighter-3'] and game.paid() == CLIPS and on_page(fixed) == on_page(files)


def test_the_lines_the_customer_reads_are_the_same_when_no_round_runs(game):
    first, second = game.state('first'), game.state('second')
    with pytest.MonkeyPatch.context() as mp:
        refuse(mp, stages=(0,))
        files = game.make(first)
    B.restore_state(second, files)
    assert lines_of(second) == lines_of(first) == ['One background stayed a picture without movement.']


def test_from_the_plan_the_model_writes_again_and_the_same_fighters_cost_nothing(game):
    """The point saved before the first picture holds the spec only: the model writes the game again. Pictures and clips are kept by role, so the ones paid for are collected."""
    files = game.make(game.state('first'))
    before = game.bought()
    again = game.make(game.state('second'), {**fight_answer(), 'sprites': [dict(s, look='another look ' + s['role']) for s in FIGHT_SPRITES] + [s for s in SPRITES if s['kind'] not in R.FIGHTER_KINDS]})
    assert game.bought() == before and videos(again) == videos(files) and on_page(again) == on_page(files)
    assert all(again[f'assets/148ai-sprite-{r}.png'] == files[f'assets/148ai-sprite-{r}.png'] for r in ROLES)


def test_from_the_plan_more_fighters_pay_only_for_the_new_ones_and_a_round_that_does_not_fit_is_left_out(game):
    """What happens when the second writing of the game names more fighters than the first: nothing is paid twice, and although the 20 USD no longer hold a whole round of 9, every motion that
    was already paid for is in the game (the new fighter has one motion less than the others)."""
    nine = FIGHT_GAME.replace('], {onFight', ", {role: 'fighter-9', name: 'F8'}], {onFight")
    extra = {**fight_answer(code=nine), 'sprites': [*fight_answer()['sprites'], {'role': 'fighter-9', 'kind': 'hero', 'look': 'one more'}]}
    game.make(game.state('first'))
    paid, drawn = game.bought()
    second = game.state('second', request='משחק מכות')
    roster, motions = on_page(game.make(second, extra))
    assert roster == [*ROLES, 'fighter-9'] and game.bought() == (paid + 6, drawn + 1)
    assert {len(m) for r, m in motions.items() if r != 'fighter-9'} == {7} and len(motions['fighter-9']) == 6 and all('spend cap' in x['reason'] for x in second.art.report['video']['not_asked'])


def test_a_first_answer_that_was_refused_leaves_the_question_open(game):
    first, second = game.state('first'), game.state('second')
    first.rejected_rounds = 3
    files = game.make(first, {**fight_answer(), 'sprites': FIGHT_SPRITES[:3]})
    assert first.rejection and first.fight_choice is None
    fixed = game.go_on(second, files)
    assert on_page(fixed)[0] == ROLES and second.fight_choice['roster'] is True


def test_a_finished_fight_that_continues_gets_the_paid_strike_and_the_line_to_the_customer_goes(game, monkeypatch):
    """#939: a build that continues a finished game collects what was paid for and was not back. No round of the roster is bought, and what the customer reads is counted again."""
    monkeypatch.setattr(TC, 'REQUEST', REQUEST)
    monkeypatch.setattr(TC, 'answer', fight_answer)
    monkeypatch.setattr(TC, 'STAGES', fight_answer()['backgrounds'])
    chain = TC.Chain(game, late=(':fighter-3-strike-a',))
    assert on_page(chain.first.repository)[1]['fighter-3'] == set(R.CORE) - {'strike-a'} and chain.paid == CLIPS
    before = game.state('look')
    B.restore_state(before, chain.first.repository)
    assert lines_of(before) == ['One movement of a character is missing from the game.']
    result = chain.second(before=lambda engine, _play: resume_request(engine, REQUEST))          # as the worker does before the engine runs: without the words the game is not known as a fight
    assert chain.said['status'] == 'collected' and len(chain.said['received']) == 1, chain.said
    assert on_page(result.repository) == (ROLES, {r: set(R.CORE) for r in ROLES}) and 'customer_lines' not in chain.now.executor._stages[0].last_behavior
