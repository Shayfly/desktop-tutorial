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
    '  draw each with c.drawImage where the request asks for it, and never leave one unused.',
    ' - LOOK: the pictures are the look. Fill the screen with the background of the stage, stand the characters on its floor at a size that reads on a phone, keep everything alive in motion, and put',
    '   no shape painted by code in that world. Text and effects (g.burst, g.floatText, g.flash) use a few chosen colours that suit them.']


def test_the_prompt_for_pictures_is_the_prompt_without_the_words_about_drawing_in_code():
    """Line by line: what was taken out is exactly the parts that teach drawing in code, what was put in is exactly SAID and two lines that lost half a sentence; every other line is there, in its order."""
    off, on = PR.SYSTEM.split('\n'), PR.SYSTEM_PICTURES.split('\n')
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
    assert 'Studio.art.sprite(c, g.photo(0)' in on['customer_photos'][0]['use'] and 'Studio.art.character' not in json.dumps(on)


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
    assert plain.calls and {c['system'] for c in plain.calls} == {PR.SYSTEM}
