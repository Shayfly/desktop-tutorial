"""What the writer of a game reads when Google draws its pictures (omni_prod/game_free/prompt.py SYSTEM_PICTURES): no word that teaches drawing in code. With no pictures the prompt is SYSTEM, as it was."""
import json

import pytest

from omni_prod.game_free import builder as B
from omni_prod.game_free import prompt as PR
from tests import test_game_free_edit as E
from tests.test_game_free_art import CONSENT, PHOTO, first_call, png, provider as photo_provider, Transport as PhotoTransport
from tests.test_game_free_sprites import GAME, Transport, answer, built

GONE = ('Pictures are drawn with code', 'THE ART LIBRARY', 'call it as A = Studio.art', 'A.character', 'A.blob', 'A.ball', 'A.tree', 'A.cloud', 'A.coin', 'A.star', 'A.block', 'A.flag', 'A.sky', 'A.hills',
        'A.limb', 'A.body', 'A.shadow', 'paths, gradients', 'characters built from several shapes', 'Layered backgrounds with depth', 'the art library')
SAID = [
    'Use c (the 2D context) for save/restore, transforms and globalAlpha around the pictures.',
    'THE PICTURES. Every person, animal, object, background and piece of ground the player sees in this game is a picture made for it, never a drawing of yours. The input says which pictures there '
    'are and the call that draws each. What has no picture is left out of the game.',
    'The health, energy or rounds of each player are words in the HUD: g.hud.line(\'p1\', \'Dan 80\'), one line for each player with all of it, written again when it changes. An aim line and a mark around what is chosen may be lines of yours.',
    '  draw each with c.drawImage where the request asks for it, and never leave one unused.',
    ' - LOOK: the pictures are the look. Fill the screen with the background of the stage, stand the characters on its floor at a size that reads on a phone, keep everything alive in motion, and put',
    '   no ground, sky, building, plant or character painted by code in it. Text and effects (g.burst, g.floatText, g.flash) use a few chosen colours that suit them.']


def test_the_prompt_for_pictures_is_the_prompt_without_the_words_about_drawing_in_code():
    """Line by line: what was taken out is exactly the parts that teach drawing in code, what was put in is exactly SAID and two lines that lost half a sentence; every other line is there, in its order."""
    off, on = PR.SYSTEM.split('\n'), PR.SYSTEM_PICTURES.split('\n')
    actor = [n for n, x in enumerate(off) if x.startswith('  in draw: s.p.draw(c, ')]                        # the two lines of an actor lose the man drawn in code, and nothing else
    assert len(actor) == 1
    said = next(x for x in on if x.startswith('  in draw: s.p.draw(c, '))
    was = '\n'.join(off[actor[0]:actor[0] + 2])
    assert said == was[:was.index(', {}, function (c) { A.character(')] + ').' + was[was.index('  read: s.p.x, y, face, state'):]
    off[actor[0]:actor[0] + 2] = [said]
    out, new = [x for x in off if x not in on], [x for x in on if x not in off]
    half = {'no </script': ('The pictures are already drawn: your code places and moves them.', 'Pictures are drawn with code: paths, gradients, shapes, glow, particles.'),
            'THE BAR.': ('The game is judged against', 'A game that uses the art library and the physics is judged against')}
    changed = [x for x in new if x.startswith(tuple(half))]
    assert [x for x in new if x not in changed] == SAID
    for x in changed:
        said, was = next(v for k, v in half.items() if x.startswith(k))
        assert x.count(said) == 1 and x.replace(said, was) in out
    assert len(changed) == 2 and [x for x in on if x not in new] == [x for x in off if x not in out]
    assert all(any(w in x for w in (*GONE, 'A.vignette', "'kick' (k -1..1", 'motion on everything alive', 'Use c (the 2D context) directly', 'LOOK: a designed world')) for x in out)


def test_no_word_that_teaches_drawing_in_code_is_left_and_the_rest_of_the_kit_is():
    for word in GONE:
        assert word in PR.SYSTEM and word not in PR.SYSTEM_PICTURES, word
    for word in ('PHYSICS THAT FEELS RIGHT', 'g.gfx.text(', 'g.hud.line(key, text)', 'g.goal(0..1', 'Studio.counter(n, total)', 'THE RULES OF THE CODE', 'RESERVED WORDS', '`timeline` for a history', ' - SOUND:', ' - CONTROLS:'):
        assert word in PR.SYSTEM_PICTURES, word
    assert len(PR.SYSTEM_PICTURES) < len(PR.SYSTEM)          # the call never costs more than it did


def test_a_part_that_is_gone_from_the_prompt_raises_and_is_never_skipped(monkeypatch):
    for part in ('Pictures are drawn with code: paths', 'Use c (the 2D context) directly for everything else:', ' - LOOK: a designed world', 'A game that uses the art library and the physics is judged'):
        with monkeypatch.context() as m:
            m.setattr(PR, 'SYSTEM', PR.SYSTEM.replace(part, 'other words'))
            with pytest.raises(ValueError, match='the prompt of a game with pictures'):
                PR._with_pictures()


def test_every_call_of_a_build_with_pictures_gets_it_the_corrective_one_too():
    _, gw, _ = built(Transport(), answers=[answer(code='var r = Math.random();'), answer(code=GAME)])
    assert len(gw.calls) == 2 and {c['system'] for c in gw.calls} == {PR.SYSTEM_PICTURES}


def test_the_input_of_a_build_with_pictures_teaches_no_drawing_in_code():
    _, gw, _ = built(Transport())
    use = json.loads(gw.calls[0]['user'])['sprite_art']['use']
    assert 'g.drawSprite(c, role, x, feetY, height, {face: 1|-1, sx, sy, rot, center: true|false}): it draws the generated picture' in use
    assert 'with code' not in use and 'function' not in use and 'nothing while that picture has not loaded' in use
    two = ((PHOTO[0], PHOTO[1], 'a boy'), (png('blue', (60, 60)), 'image/png', 'a dog'))
    from omni_prod import game_studio_art as GA
    on = json.loads(first_call(GA.ArtPlan(photo_provider(PhotoTransport()), lambda x: x, PHOTO, CONSENT), photos=two)['user'])
    use = on['customer_photos'][0]['use']
    assert use.endswith('var p = g.photo(0); if (p) { var q = Math.min(p.width, p.height); c.save(); c.beginPath(); c.arc(x, y, r, 0, 7); c.clip(); '
                        'c.drawImage(p, (p.width - q) / 2, (p.height - q) / 4, q, q, x - r, y - r, 2 * r, 2 * r); c.restore(); } (a logo or a drawing is shown whole instead, not cut round)') and 'Studio.art.character' not in json.dumps(on)          # a head stands high in an upright photo (a quarter, as art.js focusY); a whole photo, never a rectangle standing in the world


def test_a_build_with_no_pictures_reads_what_it_always_did():
    _, gw, _ = built(Transport(), answers=[answer(sprites_=[])], plan=False)
    assert gw.calls[0]['system'] == PR.SYSTEM
    off = first_call(photos=((PHOTO[0], PHOTO[1], 'a boy'),))
    assert off['system'] == PR.SYSTEM
    assert json.loads(off['user'])['customer_photos'][0]['use'] == ('g.photo(0) is an Image (null until loaded): Studio.art.character(c, x, y, {head: g.photo(0)}) '
                                                                  'puts it on a hero, or draw it yourself with c.drawImage')


def test_a_change_of_a_game_with_pictures_reads_the_same_prompt_and_of_a_game_without_them_the_old_one():
    with_art = E.Gateway(E.answer(E.CHANGED))
    E.propose(with_art)
    assert with_art.calls and {c['system'] for c in with_art.calls} == {PR.SYSTEM_PICTURES}
    s = B.FreeState(build_id='bld_2')
    s.request = 'x'
    plain = E.Gateway(E.answer(E.CHANGED))
    E.propose(plain, repo={f.path: f.content for f in B._patch(s, ('t', 'en', 'old notes', E.MINIMAL))})
    assert plain.calls and {c['system'] for c in plain.calls} == {PR.SYSTEM} and PR.KEEP not in plain.calls[0]['user']


FAILED = [{'acceptance_id': 'GAME-PLAYS', 'message': 'the picture does not change'}]


def _repair(state, code=GAME):
    gw = E.Gateway(answer(code=code))
    r = B.FreeRepairer(gw, state)
    r.repair(spec=None, repo_summary={}, failures=FAILED)
    (call,) = gw.calls
    return call


def test_a_repair_round_reads_the_prompt_of_its_build_with_pictures_and_without():
    state, _, _ = built(Transport())
    call = _repair(state)
    assert call['system'] == PR.SYSTEM_PICTURES and PR.KEEP not in json.loads(call['user'])['instruction']
    state, _, _ = built(Transport(), answers=[answer(sprites_=[])], plan=False)
    call = _repair(state)
    assert call['system'] == PR.SYSTEM and json.loads(call['user'])['instruction'].startswith(PR.FIX) and PR.KEEP not in call['user']


def test_a_build_that_continues_with_its_pictures_reads_it_though_the_flag_went_off_and_keeps_what_it_draws():
    _, _, files = built(Transport())
    state = B.FreeState(build_id='b9')
    state.request, state.owner = 'a space courier game', True
    B.FreeRepairer(None, state).restore(files)
    assert state.art_plan is None and state.art.sprites
    call = _repair(state)
    assert call['system'] == PR.SYSTEM_PICTURES and PR.KEEP in json.loads(call['user'])['instruction']


def test_a_build_that_continues_is_one_with_pictures_by_any_kind_of_picture_and_by_nothing_else():
    from omni_prod import game_studio_art as GA
    state = B.FreeState(build_id='b9')
    for art, prompt in ((GA.ArtResult(), PR.SYSTEM), (None, PR.SYSTEM), (GA.ArtResult(stages=['a']), PR.SYSTEM_PICTURES), (GA.ArtResult(hero='a'), PR.SYSTEM_PICTURES), (GA.ArtResult(sprites={'a': 'a'}), PR.SYSTEM_PICTURES)):
        state.art = art
        assert B._system(state) == prompt


def test_a_build_with_googles_videos_reads_it_too():
    from types import SimpleNamespace
    state, _, _ = built(Transport())
    state.art_plan.video = SimpleNamespace()
    assert B._system(state) == PR.SYSTEM_PICTURES


def test_a_change_of_a_game_with_any_one_kind_of_picture_keeps_what_its_code_draws_in_its_repair_too():
    for kind, path in [('hero', 'assets/148ai-hero-1.png'), ('stages', 'assets/148ai-stage-1.png'), ('sprites', 'assets/148ai-sprite-bat.png')]:
        repo = {p: c for p, c in E.version().items() if not p.startswith('assets/')}
        repo[path] = E.BAT
        if kind != 'sprites':
            repo[B.ART_FILE] = json.dumps({'schema': '148ai.free-game-art/1', 'roles': [], 'fallbacks': []})
        assert [k for k in ('hero', 'stages', 'sprites') if B.art_paths(repo)[k]] == [kind]
        plays = iter([{'ok': False, 'findings': [{'kind': 'static', 'where': 'computer', 'message': 'nothing moves'}], 'measures': {}}])
        gw = E.Gateway(E.answer(E.CHANGED), E.answer(E.CHANGED.replace("lose: 'l'", "lose: 'lost'")))
        E.propose(gw, lambda page, files=None: next(plays, E.OK_PROBE), repo=repo)
        assert len(gw.calls) == 2 and {c['system'] for c in gw.calls} == {PR.SYSTEM_PICTURES}
        first, repair = (json.loads(c['user']) for c in gw.calls)
        assert 'findings' not in first and 'findings' in repair and PR.KEEP in first['instruction'] and PR.KEEP in repair['instruction']
