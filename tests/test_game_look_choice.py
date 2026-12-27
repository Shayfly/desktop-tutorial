"""The look of a game's pictures as a row of the summary the owner approves (omni_prod/game_look_choice.py).

The conversation tests drive the REAL ConversationSupervisor.turn and approve_spec; the only stand-in is the model's JSON, which goes through the real validator (tests/test_led_conversation.py)."""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
import intake_lead_cases as H  # noqa: E402
import test_free_conversation as T  # noqa: E402
import test_led_conversation as L  # noqa: E402

from omni_prod import discovery as d  # noqa: E402
from omni_prod import game_look_choice as GLC  # noqa: E402
from omni_prod import conversation_rehearsal as R  # noqa: E402
from omni_prod.intake import interpreter as I  # noqa: E402
from omni_prod.intake import model_led as ML  # noqa: E402
from omni_prod.pricing import OWNER_ACCOUNT_ID  # noqa: E402

ON = {**T.GAME_ENV, 'OMNI_GAME_FREE_ART': 'owner'}
GAME = L.STARS + '\nהגרפיקה בסגנון ארקייד של שנות ה-90.'
REALISTIC = {'value': 'realistic', 'evidence': 'גרפיקה ריאליסטית'}
PLAIN = 'משחק מכות דו ממדי לטלפון: השחקן מכה אויבים ומנצח בסוף שלושה שלבים, מפסיד כשנגמרים החיים, שולטים בכפתורים על המסך.'


def raw(text, *, ready=True, look=None, changes=()):
    return {**L.reply(text, ready=ready, changes=changes), **({'game_look': look} if look is not None else {})}


FAILED = object()                                     # the model's answer of this turn cannot be read: the words of the message are


def talk(lines, *looks, **env):
    """The lines through the led conversation; `looks[n]` is the model's game_look of turn n (None: it read the message and named no look; FAILED)."""
    def script(n, message, led, brief):
        if n < len(looks) and looks[n] is FAILED:
            return 'no json'
        return raw(f'הבנתי, עדכנתי ({n}).', look=looks[n] if n < len(looks) else None)
    turns, sup, _metas, model = L.drive(lines, script, **{**ON, **env})
    return turns, sup, model


def shown(turn):
    card = next(a['card'] for a in turn.actions if a['type'] == 'approve_spec')
    return [r['value'] for r in card['rows'] if r['label'] == 'מראה התמונות']


def fingerprint(turn):
    return next(a['brief_fingerprint'] for a in turn.actions if a['type'] == 'approve_spec')


def approve(sup, fp):
    with T._env('owner_led', **L.ENV, **ON):
        return sup.approve_spec(project_id=L.PROJECT, account_id=OWNER_ACCOUNT_ID, brief_fingerprint=fp, canon_ack=True)


def stored(sup):
    return sup.briefs.latest(L.PROJECT).brief


@pytest.mark.parametrize('first,want', [(GAME, 'ארקייד'), (PLAIN + ' גרפיקה ריאליסטית.', 'ריאליסטי'), (PLAIN, 'רגיל')], ids=['arcade', 'realistic', 'usual'])
def test_the_summary_of_a_game_shows_the_look_of_its_pictures(first, want):
    turns, _sup, _m = talk([first])
    assert shown(turns[0]) == [want]


def test_a_look_changed_after_the_approval_needs_a_new_approval_and_the_build_draws_the_new_one():
    turns, sup, _m = talk([GAME, 'בעצם אני רוצה גרפיקה ריאליסטית'], None, REALISTIC)
    assert (shown(turns[0]), shown(turns[1])) == (['ארקייד'], ['ריאליסטי'])
    assert fingerprint(turns[0]) != fingerprint(turns[1])
    old = approve(sup, fingerprint(turns[0]))
    assert old.plan is None and 'הבקשה השתנתה' in old.reply
    assert approve(sup, fingerprint(turns[1])).plan
    brief = stored(sup)
    assert GLC.of_request(brief.prompt + d.requirements_text(brief)).look == 'realistic-3d'


def test_the_models_quoted_reading_wins_where_the_words_are_not_enough():
    said = 'שייראה כאילו צילמו אותו באמת'
    assert GLC.read(said).look is None
    turns, sup, _m = talk([GAME, said], None, {'value': 'realistic', 'evidence': said})
    assert shown(turns[1]) == ['ריאליסטי']
    assert stored(sup).assets[GLC.KEY] == {'value': 'realistic', 'source': 'model', 'quote': said}


@pytest.mark.parametrize('look', [{'value': 'realistic', 'evidence': 'גרפיקה כמו בסרט'}, {'value': 'noir', 'evidence': 'תודה רבה'}, 'realistic', {'value': ['realistic'], 'evidence': 'תודה רבה'}],
                         ids=['quote-not-in-message', 'unknown-value', 'not-an-object', 'value-not-text'])
def test_a_look_the_model_cannot_quote_changes_nothing(look):
    turns, sup, _m = talk([GAME, 'תודה רבה'], None, look)
    assert stored(sup).assets[GLC.KEY]['value'] == 'arcade'
    assert fingerprint(turns[0]) == fingerprint(turns[1])


@pytest.mark.parametrize('said,want', [('בלי ארקייד', 'usual'), ('not arcade please', 'usual'), ('תחליף את ציור הארקייד של שנות ה-90 בתלת ממד ריאליסטי', 'realistic'),
                                       ('תוסיף עוד שלב', 'arcade'), ('שהפיזיקה תהיה ריאליסטית', 'arcade'),
                                       ('גרפיקה ריאליסטית', 'realistic'), ('תחזור למראה הרגיל', 'usual')],
                         ids=['no-arcade', 'not-arcade', 'swap', 'other-change', 'physics', 'plain-realistic', 'back-to-usual'])
def test_a_later_message_with_no_reading_of_the_model_is_read_by_its_words(said, want):
    _turns, sup, _m = talk([GAME, said], None, FAILED)
    assert stored(sup).assets[GLC.KEY]['value'] == want


def test_the_model_is_told_the_rule_and_sees_the_look_only_where_it_is_on():
    with T._env('owner_led', **L.ENV, **ON):
        token = I_scope(OWNER_ACCOUNT_ID)
        try:
            assert I.system_for() == I.SYSTEM + ML.LED_SYSTEM + GLC.MODEL_RULE
            assert I.prompt_version_for() == ML.LED_PROMPT_VERSION + '+look'
        finally:
            token()
    with T._env('owner_led', **L.ENV, **T.GAME_ENV):          # the pictures are not drawn: the prompt and the keys are as before
        token = I_scope(OWNER_ACCOUNT_ID)
        try:
            assert I.system_for() == I.SYSTEM + ML.LED_SYSTEM and I.prompt_version_for() == ML.LED_PROMPT_VERSION
            got, dropped = I.validate_model_output(raw('הבנתי', look={'value': 'arcade', 'evidence': 'ארקייד'}), 'ארקייד')
            assert got.game_look is None and "unknown key 'game_look'" in dropped
        finally:
            token()


def I_scope(account):
    from omni_prod.intake import conversation_agent as agent
    scope, token = L._Scope(account), agent.for_account(account)
    scope.__enter__()

    def leave():
        scope.__exit__()
        agent.release(token)
    return leave


def test_with_the_pictures_off_the_summary_and_the_request_are_as_before():
    turns, sup, _m = talk([GAME, 'בעצם אני רוצה גרפיקה ריאליסטית'], OMNI_GAME_FREE_ART='off')
    assert GLC.KEY not in stored(sup).assets and GLC.LINE not in d.requirements_text(stored(sup))
    assert all(shown(t) == [] for t in turns)


def test_another_account_is_byte_for_byte_as_before():
    def digest(**env):
        with T._env('owner_led', OMNI_INTAKE_AGENT='1', **T.GAME_ENV, **env):
            snap = H.snapshot([GAME, 'גרפיקה ריאליסטית'], H.ScriptedModel(), account_id=H.OTHER, max_turns=3)
            assert 'מראה התמונות' not in json.dumps(snap, ensure_ascii=False, default=str)
            return snap['digest']
    assert digest() == digest(OMNI_GAME_FREE_ART='owner')


def test_a_site_has_no_such_row():
    turns, sup, _m = talk([L.SITE])
    assert GLC.KEY not in stored(sup).assets and shown(turns[0]) == []


def test_a_summary_shown_before_the_field_existed_keeps_its_fingerprint_until_the_look_changes():
    model = L.LedModel(lambda n, message, led, brief: raw(f'הבנתי ({n}).', look={'value': 'realistic', 'evidence': message} if 'ריאליסטית' in message else None))
    sup = R._Supervisor(model)
    def turn(message, **env):
        with T._env('owner_led', **L.ENV, **T.GAME_ENV, **env):
            return sup.turn(project_id=L.PROJECT, account_id=OWNER_ACCOUNT_ID, message=message, lang='he')
    before = fingerprint(turn(GAME))
    assert fingerprint(turn('תודה רבה', OMNI_GAME_FREE_ART='owner')) == before
    assert GLC.KEY not in stored(sup).assets
    after = turn('בעצם גרפיקה ריאליסטית', OMNI_GAME_FREE_ART='owner')
    assert fingerprint(after) != before and shown(after) == ['ריאליסטי']


def test_an_answer_to_a_game_question_that_names_a_look_is_read_too():
    brief = d.Brief(prompt=PLAIN)
    assert GLC.settle(brief, PLAIN) is False
    assert GLC.settle(brief, 'מנצחים בשלושה שלבים, גרפיקה ריאליסטית') is True
    assert GLC.held(brief) == 'realistic'


def test_the_approved_line_wins_over_the_words_and_a_request_without_it_is_read_by_its_words():
    words = 'Fighting game with 90s arcade graphics.'
    assert GLC.of_request(words).look == 'arcade-90s'
    block = '\n' + d.BRIEF_MARKER + ' (binding; fingerprint 0123456789abcdef) ---\n'
    assert GLC.of_request(words + block + GLC.LINE + 'usual.').look is None
    assert GLC.of_request(words + block + GLC.LINE + 'realistic.').look == 'realistic-3d'
    assert GLC.of_request(GLC.LINE + 'usual.\n' + words).look == 'arcade-90s'          # a customer's text that imitates the line is only words
    with pytest.raises(ValueError):
        GLC.of_request(words + block + GLC.LINE + 'noir.')
    with pytest.raises(ValueError):
        GLC.held(d.Brief(prompt='x', assets={GLC.KEY: {'value': 'noir'}}))


def test_two_looks_in_the_first_message_choose_none_and_the_build_still_says_so():
    from test_game_look import TWO
    brief = d.Brief(prompt=TWO[0])
    GLC.settle(brief, TWO[0])
    assert GLC.held(brief) == GLC.USUAL
    got = GLC.of_request(TWO[0] + '\n' + d.BRIEF_MARKER + ' (binding; fingerprint 0123456789abcdef) ---\n' + GLC.line(brief))
    assert got.look is None and 'asks for 2 looks' in got.note


def test_the_worker_and_the_hero_preview_draw_the_approved_look(monkeypatch):
    from test_game_look import plan_of
    from omni_prod import investor_app as IA
    block = '\n' + d.BRIEF_MARKER + ' (binding; fingerprint 0123456789abcdef) ---\n'
    assert plan_of(monkeypatch, 'משחק קרב בציור ארקייד של שנות ה-90' + block + GLC.LINE + 'realistic.').look == 'realistic-3d'
    brief = d.Brief(prompt='Fighting game with 90s arcade graphics.', assets={GLC.KEY: {'value': 'realistic'}})
    monkeypatch.setattr(IA, '_brief_repo', lambda: type('Repo', (), {'latest': lambda self, pid: type('Row', (), {'brief': brief})()})())
    assert IA._hero_look('prj_x', 'Fighting game with 90s arcade graphics.') == ('realistic-3d', None)


def test_the_line_in_the_approved_text_does_not_ask_for_a_3d_game():
    from omni_prod.intake.families import asks_for_3d_game
    for value in GLC.VALUES:
        assert not asks_for_3d_game(PLAIN + '\n' + GLC.LINE + value + '.')


@pytest.mark.parametrize('lang', ['he', 'en', 'ar'])
def test_every_value_has_a_name_in_every_language(lang):
    assert set(GLC.ROW[lang][1]) == set(GLC.VALUES)


# ---- words of another look that stayed in the request do not decide ------------------------------------------------------------------------------------------------------
ARCADE_THEN_REALISTIC = [PLAIN + ' גרפיקה בסגנון ארקייד של שנות ה-90.', 'בעצם אני רוצה גרפיקה ריאליסטית']
STUCK = 'A street fighter in 90s arcade style'            # the translation keeps the old look all the same


class Gateway:
    def __init__(self):
        self.calls = []

    def complete(self, **kw):
        self.calls.append(kw)
        return STUCK


def drawn(monkeypatch, request, photos=()):
    """(the prompts that reach Google's address, the calls of the translation) of a build of `request`: the real worker wiring, the real pictures and the real connector; only the network is a stand-in."""
    import contextlib
    from unittest import mock

    import test_game_free_art as FA
    from omni_prod import game_studio_art as GA
    from omni_prod import image_prompt as IP
    transport, gateway, real = FA.Transport(), Gateway(), IP.gateway_translator
    with contextlib.ExitStack() as stack:
        stack.enter_context(mock.patch.object(IP, 'gateway_translator', lambda _g, *a, **k: real(gateway, *a, **k)))
        plan = FA.worker_engine(monkeypatch, dict(FA.GAME, prompt=request, user_id=FA.OWNER), {**ON}, image_provider=FA.provider(transport), photos=photos)[1]['art_plan']
    art = GA.run_plan(plan, build_id='b1', description=GA.art_description(request))
    GA.draw_sprites(plan.provider, art, build_id='b1', sprites=[{'role': 'enemy1', 'kind': 'enemy', 'look': 'a masked fighter'}])
    return [b['contents'][0]['parts'][0]['text'] for b in transport.bodies], gateway.calls


def request_of(lines, *looks):
    _turns, sup, _m = talk(lines, *looks)
    brief = stored(sup)
    return brief.prompt + d.requirements_text(brief)


def test_after_a_change_of_look_every_picture_says_the_approved_look_decides(monkeypatch):
    from omni_prod.game_look import LOOKS
    from omni_prod.image_prompt import SYSTEM
    request = request_of(ARCADE_THEN_REALISTIC, None, REALISTIC)
    prompts, calls = drawn(monkeypatch, request)
    assert 'ארקייד' in calls[0]['user'] and calls[0]['system'] == SYSTEM + GLC.GAME_RULE + GLC.TRANSLATOR_RULE          # the old words are in what is translated: the translation is told to leave the style out
    assert len(prompts) > 2
    for p in prompts:
        assert STUCK in p and LOOKS['realistic-3d']['style'] in p.splitlines()[0]
        assert p.splitlines()[-1] == GLC.STYLE_WINS


def test_a_usual_look_after_an_arcade_one_refuses_the_arcade_drawing(monkeypatch):
    prompts, calls = drawn(monkeypatch, request_of([ARCADE_THEN_REALISTIC[0], 'בלי ארקייד'], None, {'value': 'usual', 'evidence': 'בלי ארקייד'}))
    assert prompts and all(p.splitlines()[-1] == 'Draw it not in the style of a 1990s arcade game, whatever the description of the game says.' for p in prompts)
    from omni_prod.image_prompt import SYSTEM
    assert calls[0]['system'] == SYSTEM + GLC.GAME_RULE


def test_with_no_other_look_or_no_approved_line_the_prompts_are_as_before(monkeypatch):
    from omni_prod.image_prompt import SYSTEM
    for request in (request_of([PLAIN]), PLAIN + ' גרפיקה ריאליסטית.'):          # a usual game; a request of before the field
        prompts, calls = drawn(monkeypatch, request)
        assert prompts and calls[0]['system'] == SYSTEM + GLC.GAME_RULE
        assert not any('Draw it not' in p or GLC.STYLE_WINS in p for p in prompts)
    assert GLC.last_line('usual', 'watercolour pictures') is None


def test_the_quote_and_the_picture_are_of_the_same_text():
    from omni_prod.capabilities import CapabilityRequirement
    seen = []

    class Provider:
        journal = 'kept'

        def quote(self, req):
            seen.append(req.constraints['prompt'])

        def submit(self, req, *, idempotency_key):
            seen.append(req.constraints['prompt'])
    p, req = GLC.closing(Provider(), 'LAST'), CapabilityRequirement(id='x', key='k', purpose='p', required=False, constraints={'prompt': 'FIRST'})
    p.quote(req), p.submit(req, idempotency_key='k')
    assert seen == ['FIRST\nLAST'] * 2 and p.journal == 'kept' and req.constraints['prompt'] == 'FIRST'


def test_the_hero_preview_ends_with_who_decides_only_when_the_brief_holds_a_look(monkeypatch):
    from types import SimpleNamespace

    import test_game_hero_preview as HT
    from omni_prod import investor_app as IA
    for assets, last in (({GLC.KEY: {'value': 'arcade'}}, GLC.STYLE_WINS), ({}, None)):
        client, _store, transport = HT._client(monkeypatch)
        systems = []
        monkeypatch.setattr(IA, '_routed_gateway', lambda **k: SimpleNamespace(complete=lambda **kw: (systems.append(kw['system']), STUCK)[1]))
        monkeypatch.setattr(IA, '_brief_repo', lambda: SimpleNamespace(latest=lambda pid: SimpleNamespace(brief=d.Brief(prompt='משחק קרב', assets=assets))))
        assert client.post(HT.URL, json={**HT.BODY, 'description': 'משחק קרב עם אבא שלי'}).status_code == 200
        text = transport.bodies[0]['contents'][0]['parts'][0]['text']
        assert (text.splitlines()[-1] == last) if last else GLC.STYLE_WINS not in text
        assert (GLC.TRANSLATOR_RULE in systems[0]) is bool(last)


# ---- the review of #926 --------------------------------------------------------------------------------------------------------------------------------------------------
ONE_THING = ['תשאיר ארקייד, אבל שהקהל יהיה ריאליסטי', 'שהרקע יהיה ריאליסטי והדמויות נשארות ארקייד', 'make the crowd realistic but keep the arcade look',
             'הנה תמונה ריאליסטית של אבא שלי, תעשה ממנו את הגיבור', 'שהבוס יחייך חיוך ריאליסטי']


@pytest.mark.parametrize('model', [None, FAILED], ids=['model-read-it', 'model-failed'])
@pytest.mark.parametrize('said', ONE_THING, ids=['keep-arcade', 'background', 'crowd', 'photo', 'smile'])
def test_a_look_of_one_thing_does_not_turn_the_whole_game(said, model):
    turns, sup, _m = talk([GAME, said], None, model)
    assert stored(sup).assets[GLC.KEY]['value'] == 'arcade'
    assert GLC.held(stored(sup)) == 'arcade' and turns[1].look_changed is False


def test_what_the_model_read_and_did_not_name_is_not_decided_by_words():
    brief = d.Brief(prompt=PLAIN, assets={GLC.KEY: {'value': 'arcade', 'source': 'model'}})
    assert GLC.settle(brief, 'גרפיקה ריאליסטית', model_read=True) is False and GLC.held(brief) == 'arcade'
    assert GLC.settle(brief, 'גרפיקה ריאליסטית') is True and GLC.held(brief) == 'realistic'
    _turns, sup, _m = talk([GAME, 'גרפיקה ריאליסטית'])
    assert GLC.held(stored(sup)) == 'arcade'


@pytest.mark.parametrize('now,said,want', [
    ('arcade', 'ריאליסטי במקום ארקייד', 'realistic'), ('arcade', 'במקום ארקייד, ריאליסטי', 'realistic'), ('arcade', 'realistic instead of the arcade look', 'realistic'),
    ('arcade', 'keep arcade instead of realistic', 'arcade'), ('realistic', 'switch from realistic to arcade graphics', 'arcade'), ('arcade', 'לא ארקייד, גרפיקה ריאליסטית', 'realistic'),
    ('arcade', 'הקהל ריאליסטי במקום ארקייד', 'arcade'), ('arcade', 'הגרפיקה של הקהל ריאליסטית', 'arcade'), ('arcade', 'הקהל משעמם, תעשה אותו ריאליסטי', 'arcade'),
    ('arcade', 'הקהל משעמם, שיהיה ריאליסטי', 'arcade'), ('arcade', 'גרפיקה ריאליסטית, הדמויות נשארות ארקייד', 'arcade'), ('arcade', 'رسومات واقعية', 'realistic'), ('realistic', 'רמת קושי רגילה', 'realistic'), ('realistic', 'back to the usual look', 'usual')],
    ids=['instead', 'instead-first', 'instead-en', 'keep', 'switch', 'not-arcade', 'crowd-instead', 'graphics-of-crowd', 'pronoun', 'bare-beside-one-thing', 'characters-stay', 'arabic', 'difficulty', 'usual-en'])
def test_words_change_the_look_only_when_they_plainly_ask_about_the_whole_drawing(now, said, want):
    brief = d.Brief(prompt=PLAIN, assets={GLC.KEY: {'value': now, 'source': 'model'}})
    GLC.settle(brief, said)
    assert GLC.held(brief) == want


def test_the_whole_row_typed_back_changes_the_look_also_when_the_model_named_none():
    for said, want in (('מראה התמונות: רגיל', 'usual'), ('מראה התמונות: ריאליסטי', 'realistic')):
        _turns, sup, _m = talk([GAME, said])
        assert GLC.held(stored(sup)) == want


@pytest.mark.parametrize('model', [None, FAILED], ids=['model-read-it', 'model-failed'])
@pytest.mark.parametrize('said', ['רגיל', 'ריאליסטי', 'Realistic.'], ids=['usual', 'realistic', 'realistic-en'])
def test_one_word_may_answer_another_question_and_changes_no_look(said, model):
    """"Difficulty: easy, רגיל or hard?" after the card was shown."""
    turns, sup, _m = talk([GAME, said], None, model)
    assert GLC.held(stored(sup)) == 'arcade' and turns[1].look_changed is False


@pytest.mark.parametrize('said,want', [
    ("don't change from arcade to realistic", 'arcade'), ('לא רוצה להחליף מארקייד לריאליסטי', 'arcade'), ('לא ריאליסטי במקום ארקייד', 'arcade'),
    ('אל תחליף את הארקייד בריאליסטי', 'arcade'), ('תעבור מהארקייד אל ריאליסטי', 'realistic'), ('change from arcade to realistic', 'realistic'),
    ('לא ארקייד, גרפיקה ריאליסטית', 'realistic')], ids=['dont-change', 'no-wish', 'not-instead', 'al', 'to', 'change', 'not-arcade'])
def test_a_refused_swap_changes_nothing_also_when_it_is_sent_again(said, want):
    brief = d.Brief(prompt=PLAIN, assets={GLC.KEY: {'value': 'arcade', 'source': 'model'}})
    for _ in range(2):
        GLC.settle(brief, said)
        assert GLC.held(brief) == want


def test_usual_that_the_customer_chose_is_not_reported_as_not_chosen():
    from test_game_look import TWO
    block = '\n' + d.BRIEF_MARKER + ' (binding; fingerprint 0123456789abcdef) ---\n'
    brief = d.Brief(prompt=TWO[0])
    GLC.settle(brief, TWO[0], model_read=True)
    assert GLC.UNDECIDED in GLC.line(brief) and GLC.of_request(TWO[0] + block + GLC.line(brief)).note
    assert GLC.settle(brief, 'מראה התמונות: רגיל', model_read=True) is True
    assert GLC.line(brief) == GLC.LINE + 'usual.' and GLC.of_request(TWO[0] + block + GLC.line(brief)).note is None


def test_a_wrong_value_of_the_flag_does_not_stop_a_site_or_another_account():
    from omni_prod import game_studio_art as GA
    with T._env('owner_led', **L.ENV, **T.GAME_ENV, OMNI_GAME_FREE_ART='ownr'):
        with pytest.raises(ValueError):
            GA.art_enabled(OWNER_ACCOUNT_ID)
        assert GLC.on(H.OTHER) is False
        for account, message, flag in ((H.OTHER, L.SITE, 'owner_led'), (H.OTHER, GAME, 'owner_led'), (OWNER_ACCOUNT_ID, L.SITE, 'off')):
            with T._env(flag, **L.ENV, **T.GAME_ENV, OMNI_GAME_FREE_ART='ownr'):
                sup = R._Supervisor(L.LedModel(lambda n, m, led, b: raw('הבנתי.')))
                assert sup.turn(project_id=L.PROJECT, account_id=account, message=message, lang='he').reply


def test_a_long_brief_is_shortened_and_its_pictures_are_drawn(monkeypatch):
    """Production 2026-12-23 ("IRON FIGHTERS"): the translation of a long brief passed 400 characters and the build stopped before the first picture."""
    from omni_prod import image_prompt as IP
    told = ('A 2D street fighting game. ' + 'It goes through a neon street, a market at sunset and a roof above the city. '
            + ' '.join(f'Enemy number {n} wears a different coat and moves in its own way.' for n in range(40)))
    from omni_prod.game_studio_art import GAME_ENGLISH_CHARS
    assert len(told) > GAME_ENGLISH_CHARS
    monkeypatch.setattr(sys.modules[__name__], 'STUCK', told)
    prompts, calls = drawn(monkeypatch, PLAIN)
    assert len(prompts) > 2 and len(calls) == 1                        # the pictures were asked, and the translation was paid for once
    said = IP.shortened(told, GAME_ENGLISH_CHARS)
    assert IP.MAX_CHARS < len(said) <= GAME_ENGLISH_CHARS and said.startswith('A 2D street fighting game. It goes through a neon street, a market at sunset') and said.endswith('.') is False
    assert told[len(said)] == '.'                                      # cut where a sentence ends
    assert all(said in p and told not in p for p in prompts)


def test_a_long_english_brief_is_shortened_too(monkeypatch):
    from omni_prod import image_prompt as IP
    from omni_prod.game_studio_art import GAME_ENGLISH_CHARS
    brief = 'IRON FIGHTERS, a fighting game of one against one ' + 'with a strong hero and a tall rival, ' * 40
    line = GA_ENGLISH(brief, translate=lambda text: pytest.fail('an English brief is not translated'))
    assert GAME_ENGLISH_CHARS // 2 <= len(line) <= GAME_ENGLISH_CHARS and brief.startswith(line) and line.endswith('rival')
    with pytest.raises(IP.ImagePromptError):                            # what is not a description is still refused
        GA_ENGLISH('משחק', translate=lambda text: 'חרב ' * 200)


def test_a_line_with_no_mark_is_cut_at_a_word():
    from omni_prod.image_prompt import MAX_CHARS, shortened
    words = 'fighter ' * 100
    assert shortened(words).endswith('fighter') and MAX_CHARS - 8 <= len(shortened(words)) <= MAX_CHARS
    assert len(shortened('Hi. ' + words)) > MAX_CHARS // 2              # one early full stop does not leave two letters
    assert len(shortened('x' * 900)) == MAX_CHARS and shortened('a short line') == 'a short line'


def test_a_whole_brief_of_a_thousand_characters_is_not_cut():
    told = 'A street fighting game. ' + 'Each rival has a coat of another colour. ' * 24
    assert 900 < len(told) and GA_ENGLISH('משחק', translate=lambda text: told) == told.strip()


def _answers(*said):
    left = list(said)
    asked = []

    def translate(text):
        asked.append(text)
        return left.pop(0)
    return translate, asked


def test_a_hebrew_word_in_the_answer_is_asked_again_and_then_taken_out():
    """Nachman's brief names a falafel with no quotes: one word the model kept in Hebrew stopped the whole game."""
    good = 'A street fighting game at night with a falafel to pick up.'
    translate, asked = _answers('A street fighting game with a פלאפל to pick up.', good)
    assert GA_ENGLISH('משחק מכות', translate=translate) == good and len(asked) == 2
    translate, asked = _answers('A street fighting game with a פלאפל to pick up.', 'A night street game with a פלאפל to pick up.')
    assert GA_ENGLISH('משחק מכות', translate=translate) == 'A night street game with a to pick up.' and len(asked) == 2


def test_an_answer_that_describes_nothing_still_stops_and_a_model_that_failed_is_not_asked_again():
    from omni_prod.image_prompt import ImagePromptError
    for said in ('משחק מכות ברחוב', ''):
        translate, asked = _answers(said, said)
        with pytest.raises(ImagePromptError):
            GA_ENGLISH('משחק מכות', translate=translate)
        assert len(asked) == 2
    calls = []

    def down(text):
        calls.append(text)
        exc = ImagePromptError('the image prompt could not be translated: ModelProviderError')
        exc.translation_failed = True
        raise exc
    with pytest.raises(ImagePromptError, match='could not be translated'):
        GA_ENGLISH('משחק מכות', translate=down)
    assert len(calls) == 1


def GA_ENGLISH(description, *, translate):
    from omni_prod.game_studio_art import game_english
    return game_english(description, translate=translate)
