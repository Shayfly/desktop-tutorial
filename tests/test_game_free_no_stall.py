"""The owner 2026-12-23: no limit that gets a paid game stuck. Ordinary faults on the real free-game road (the real Google connector, its journal, the caps and the
builder; only urlopen is a stand-in) are asked again, bounded, or repaired in code, instead of stopping the build."""
import hashlib
import inspect
import io
import json
import time
import urllib.error
from decimal import Decimal

import pytest
from PIL import Image

from omni_prod import game_studio_art as GA
from omni_prod import image_prompt as IP
from omni_prod import photo_consent as PC
from omni_prod.attempt_ledger import AttemptLedgerUnavailable
from omni_prod.build_control import BuildCancelled, BuildDeadline
from omni_prod.game_free import builder as B
from omni_prod.model_policy import ModelPolicyViolation
from tests.test_game_free_sprites import CONSENT, PHOTO, Durable, Gateway, MemoryArtifactStore, Transport, answer, opaque, provider, sprites


@pytest.fixture(autouse=True)
def no_pause(monkeypatch):
    monkeypatch.setattr(GA, 'UNKNOWN_PAUSE_S', 0.0)


def http(code):
    return urllib.error.HTTPError('u', code, 'x', {}, io.BytesIO(b''))


class Faulty(Transport):
    """`faults`: request number (from 1) -> an exception to raise, or bytes to answer with."""

    def __init__(self, faults):
        super().__init__()
        self.faults = faults

    def __call__(self, req, **kw):
        fault = self.faults.get(len(self.calls) + 1)
        if fault is None:
            return super().__call__(req, **kw)
        self.calls.append({'url': req.full_url, 'body': json.loads(req.data)})
        if isinstance(fault, Exception):
            raise fault
        import base64
        return io.BytesIO(json.dumps({'candidates': [{'content': {'parts': [{'inlineData': {'mimeType': 'image/png', 'data': base64.b64encode(fault).decode()}}]}}]}).encode())


def draw(t, n=1, **kw):
    journal, store, slept = Durable(), MemoryArtifactStore(), []
    p = provider(t, journal=journal, store=store)
    p.sleep = slept.append
    art = GA.ArtResult(english='a game')
    GA.draw_sprites(p, art, build_id='b1', reference='off', parallel=1, sprites=sprites(n), **kw)
    return art, p, journal, store, slept


# ---- 1: a passing fault is asked again ---------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize('fault', [http(503), TimeoutError('t')], ids=['503', 'timeout'])
def test_an_unknown_outcome_is_asked_once_more_under_a_new_key_and_the_first_stays_counted(fault):
    t = Faulty({1: fault})
    art, p, journal, store, _ = draw(t)
    assert len(t.calls) == 2 and art.sprites and art.report['failed'] == []
    keys = sorted(journal.keys_with_prefix(GA.art_prefix('b1')))
    assert keys == ['b1:game-free-art:sprite-thing-0:0', 'b1:game-free-art:sprite-thing-0~2:0']
    assert art.spend['quoted'] == Decimal('0.0672') and GA.counted(art, p, 'b1') == 2          # the first may have been charged: its money and its slot stay
    again = GA.ArtResult(english='a game')                                                        # another attempt of the build reads the picture it paid for
    GA.draw_sprites(provider(t, journal=journal, store=store), again, build_id='b1', reference='off', sprites=sprites(1))
    assert len(t.calls) == 2 and again.sprites and again.report['roles'][0]['note'] == GA.STORED_NOTE


def test_a_second_unknown_outcome_ends_the_asking():
    t = Faulty({1: http(503), 2: http(503), 3: http(503)})
    art, *_ = draw(t)
    assert len(t.calls) == 2 and not art.sprites and 'after one retry' in art.report['failed'][0]['reason']


def test_a_picture_that_is_not_transparent_is_asked_once_more():
    t = Faulty({1: opaque(size=(128, 128))})
    art, *_ = draw(t)
    assert len(t.calls) == 2 and art.sprites


def test_a_429_that_outlasts_the_backoff_is_waited_for_and_asked_again_and_costs_nothing():
    from omni_prod.providers.image_provider import RATE_LIMIT_ATTEMPTS
    t = Faulty({i: http(429) for i in range(1, RATE_LIMIT_ATTEMPTS + 1)})
    art, p, journal, _, slept = draw(t)
    assert art.sprites and len(t.calls) == RATE_LIMIT_ATTEMPTS + 1
    assert GA.RATE_LIMIT_WAITS_S[0] in slept and art.spend['quoted'] == Decimal('0.0336')


def test_a_429_that_never_ends_is_bounded():
    from omni_prod.providers.image_provider import RATE_LIMIT_ATTEMPTS
    t = Faulty({i: http(429) for i in range(1, 100)})
    art, p, journal, _, slept = draw(t)
    assert len(t.calls) == RATE_LIMIT_ATTEMPTS * (1 + len(GA.RATE_LIMIT_WAITS_S)) and not art.sprites
    assert art.spend['quoted'] == 0 and journal.keys_with_prefix(GA.art_prefix('b1')) == set()


def test_the_new_ask_is_held_by_the_cap_of_pictures_and_by_the_money_cap(monkeypatch):
    monkeypatch.setattr(GA, 'MAX_IMAGES', 1)
    t = Faulty({1: http(503)})
    art, *_ = draw(t)
    assert len(t.calls) == 1 and 'HTTP 503' in art.report['failed'][0]['reason']
    monkeypatch.setattr(GA, 'MAX_IMAGES', 40)
    monkeypatch.setattr(GA, 'MAX_BUILD_USD', Decimal('0.05'))
    t = Faulty({1: http(503)})
    art, *_ = draw(t)
    assert len(t.calls) == 1 and 'cap of the art of one build' in art.report['failed'][0]['reason']


def test_the_customers_photo_is_never_sent_again_after_an_unknown_outcome():
    t = Faulty({1: http(503)})
    art = GA.generate(provider(t), build_id='b1', description='a game', translate=lambda s: s, photo=PHOTO, consent=CONSENT, stages=0)
    assert len(t.calls) == 1 and art.report['photo']['sent'] == 'unknown'


# ---- 2: a fault of form is repaired in code ----------------------------------------------------------------------------------------------------------------
def game(*roles, extra=''):
    draws = ' '.join(f"g.drawSprite(c, '{r}', 10, 10, 20, {{}});" for r in roles)
    return ("Studio.game({ title: 't', lang: 'en', texts: { start: 'Tap to play it now', win: 'w', lose: 'l' }, init: function (g) {}, update: function (g, dt, i) {}, "
            "draw: function (g, c) { " + draws + extra + " } });")


def built(*answers, photo=False, t=None):
    kw = dict(photo=PHOTO, consent=CONSENT) if photo else {}
    s = B.FreeState(build_id='b1', art_plan=GA.ArtPlan(provider(t or Transport()), lambda x: x, **kw), owner=True, rejected_rounds=3)
    s.request = 'a space courier game'
    gw = Gateway(list(answers))
    B.FreeGenerator(gw, s).generate(None)
    return s, gw


def thing(role, kind='enemy', look='a small creature'):
    return {'role': role, 'kind': kind, 'look': look}


def test_a_long_look_and_a_long_title_are_cut_at_a_word():
    look = 'a creature with many small spikes ' * 12
    s, gw = built(dict(answer(code=game('bat'), sprites_=[thing('bat', look=look)]), title='the very long name of this game ' * 3))
    assert len(gw.calls) == 1 and s.rejection is None
    assert len(s.sprites[0]['look']) <= GA.MAX_LOOK_CHARS and s.sprites[0]['look'].endswith(('spikes', 'small', 'with', 'many', 'creature', 'a'))
    assert len(s.title) <= 60 and ('the very long name of this game ' * 3).startswith(s.title + ' ')


def test_a_long_role_is_shortened_in_the_list_and_in_the_code_together():
    long = 'skinny-green-hoodie-thug-1'
    code = game(long, extra=f' g.sprite("{long}");')
    s, gw = built(answer(code=code, sprites_=[thing(long)]))
    short = s.sprites[0]['role']
    assert len(gw.calls) == 1 and short != long and len(short) <= GA.MAX_ROLE_CHARS
    assert long not in s.code and s.code.count(short) == 2 and short in s.art.sprites
    assert GA.fit_answer({'code': code, 'sprites': [thing(long)]}, art=True)['sprites'][0]['role'] == short          # every round makes the same name


def test_a_long_hero_takes_its_poses_with_it():
    hero = 'brave-space-courier-nachman'
    raw = [thing(hero, 'hero'), thing(hero + '-walk-a', 'pose'), thing(hero + '-walk-b', 'pose')]
    out = GA.fit_answer({'code': game(extra=f" g.drawSprite(c, g.poseRole('{hero}', 'walk', g.time), 1, 1, 2, {{}});"), 'sprites': raw}, art=True)
    names = [x['role'] for x in out['sprites']]
    assert names[1] == names[0] + '-walk-a' and names[2] == names[0] + '-walk-b' and all(len(n) <= GA.MAX_ROLE_CHARS for n in names)
    assert f"'{names[0]}'" in out['code'] and GA.parse_sprites(out['sprites'])[1] == []


LONG = 'skinny-green-hoodie-thug-1'


@pytest.mark.parametrize('code', [game(extra=f" var r = '{LONG[:-1]}' + 1;"), game(LONG, extra=f" var r = 'x {LONG}';"), game()], ids=['built', 'inside', 'not-drawn'])
def test_a_long_role_that_cannot_be_renamed_safely_goes_back_to_the_model(code):
    out = GA.fit_answer({'code': code, 'sprites': [thing(LONG)]}, art=True)
    assert out['sprites'][0]['role'] == LONG and out['code'] == code and GA.parse_sprites(out['sprites'])[1]


def test_a_fifth_pose_is_dropped_and_the_code_draws_the_standing_figure():
    named = [thing('pilot', 'hero'), *[thing(f'pilot-{x}', 'pose') for x in GA.POSE_SUFFIXES], thing('pilot-kick', 'pose')]
    s, gw = built(answer(code=game('pilot', 'pilot-kick'), sprites_=named))
    assert len(gw.calls) == 1 and s.rejection is None
    assert 'pilot-kick' not in [x['role'] for x in s.sprites] and "'pilot-kick'" not in s.code and s.code.count("'pilot'") == 2


def test_a_dropped_pose_of_the_photo_hero_is_drawn_as_the_cartoon():
    s, gw = built(answer(code=game('hero-punch'), sprites_=[thing('hero-punch', 'pose')]), photo=True)
    assert len(gw.calls) == 1 and s.rejection is None and "drawSprite(c, 'hero'," in s.code


def test_a_pose_with_no_figure_to_stand_in_for_it_is_still_refused():
    out = GA.fit_answer({'code': game(), 'sprites': [thing('kid-kick', 'pose')]}, art=True, photo_hero=True)
    assert [x['role'] for x in out['sprites']] == ['kid-kick'] and GA.parse_sprites(out['sprites'])[1]


def test_a_plan_over_the_cap_is_prioritised_and_not_sent_back():
    named = sprites(GA.MAX_IMAGES + 1)
    s, gw = built(answer(code=game('thing-0'), sprites_=named))
    assert len(gw.calls) == 1 and s.rejection is None and s.dropped


# ---- 3: the time of a round ----------------------------------------------------------------------------------------------------------------------------------
def test_the_budget_grows_with_the_round_and_is_held_by_the_time_of_the_build():
    assert GA.sprite_budget(4) == GA.ART_BUDGET_S and GA.sprite_budget(40) == 10 * GA.ART_SECONDS_PER_PICTURE
    assert GA.sprite_budget(40, room=400.0) == 400.0 and GA.sprite_budget(40, room=-100.0) == GA.ART_BUDGET_S


def test_a_round_takes_its_budget_from_its_size_and_the_time_of_the_build(monkeypatch):
    asked = []
    monkeypatch.setattr(GA, 'sprite_budget', lambda n, parallel, room: asked.append((n, parallel, room)) or 100.0)
    draw(Transport(), 3, time_left=lambda: 321.0)
    assert asked == [(3, 1, 321.0)]


class Slow(Transport):
    def __call__(self, req, **kw):
        time.sleep(0.3)
        return super().__call__(req, **kw)


def test_a_request_already_sent_is_collected_and_a_role_not_sent_is_said_in_the_warning():
    art, p, *_ = draw(Slow(), 3, budget_s=0.1)
    assert list(art.sprites) == ['thing-0']                       # sent before the time ended: paid, so it is in the game
    assert [f['role'] for f in art.report['failed']] == ['thing-1', 'thing-2'] and not any(f.get('asked') for f in art.report['failed'])
    state = B.FreeState(build_id='b1')
    state.art = art
    assert 'thing-2: not done within the art budget' in B._art_warning(state)
    GA.draw_sprites(p, art, build_id='b1', reference='off', sprites=sprites(3))
    assert len(art.sprites) == 3 and art.report['failed'] == []


def test_the_collection_of_paid_pictures_ends_inside_the_time_of_the_build():
    started = time.monotonic()
    art, *_ = draw(Slow(), 1, budget_s=0.05, drain_s=30.0, time_left=lambda: 0.0)          # no time left: nothing is waited for
    assert not art.sprites and 'not done within the art budget' in art.report['failed'][0]['reason'] and time.monotonic() - started < 0.25
    art, *_ = draw(Slow(), 1, budget_s=0.05, drain_s=30.0, time_left=lambda: 60.0)
    assert list(art.sprites) == ['thing-0']


def test_the_characters_are_asked_first_and_the_report_keeps_the_games_order():
    t = Transport()
    p = provider(t)
    art = GA.ArtResult(english='a game')
    named = [thing('rock', 'prop', 'the rock'), thing('coin', 'collectible', 'the coin'), thing('bat', 'enemy', 'the bat')]
    GA.draw_sprites(p, art, build_id='b1', reference='off', parallel=1, sprites=named)
    assert [next(w for w in ('the rock', 'the coin', 'the bat') if w in q) for q in t.prompts()] == ['the bat', 'the coin', 'the rock']
    assert [r['role'] for r in art.report['roles']] == ['rock', 'coin', 'bat']


def test_a_long_round_tells_the_build_it_moves(monkeypatch):
    monkeypatch.setattr(GA, 'ART_PROGRESS_EVERY_S', 0.0)
    ticks = []
    draw(Transport(), 3, progress=lambda: ticks.append(1))
    assert ticks


# ---- 4: the English line is the customer's brief and is in no file of the game --------------------------------------------------------------------------------
def test_no_file_of_the_game_holds_the_english_line_and_a_continued_build_translates_again():
    line = 'a courier named Zorblax delivers to the planet Quennix'
    s = B.FreeState(build_id='b1', art_plan=GA.ArtPlan(provider(Transport()), lambda x: line), owner=True, rejected_rounds=3)
    s.request = 'משחק של שליח בחלל'
    B.FreeGenerator(Gateway([answer(code=game('bat'), sprites_=[thing('bat')])]), s).generate(None)
    repo = B._files(s)
    assert s.art.english == line and B.ART_FILE in repo                                     # the files the product serves and exports
    assert not [path for path, text in repo.items() if 'Zorblax' in text or 'Quennix' in text]
    asked = []
    again = B.FreeState(build_id='b1', art_plan=GA.ArtPlan(provider(Transport()), lambda x: asked.append(x) or line))
    again.request = 'משחק של שליח בחלל'
    B.restore_state(again, repo)
    B._name_the_game(again)
    assert again.art.english == line and len(asked) == 1


# ---- 6: a phone photo is sent upright ------------------------------------------------------------------------------------------------------------------------
def test_a_phone_photo_is_sent_upright():
    im = Image.new('RGB', (80, 60), 'red')
    exif = im.getexif()
    exif[0x0112] = 6
    out = io.BytesIO()
    im.save(out, format='JPEG', exif=exif)
    sent = Image.open(io.BytesIO(GA.strip_photo(out.getvalue(), 'image/jpeg')[0]))
    assert sent.size == (60, 80) and not sent.getexif().get(0x0112)


# ---- 7, 8, 9: the translation ----------------------------------------------------------------------------------------------------------------------------------
class Says:
    def __init__(self, *out):
        self.out, self.tokens = list(out), []

    def complete(self, **kw):
        self.tokens.append(kw['max_tokens'])
        out = self.out.pop(0)
        if isinstance(out, BaseException):
            raise out
        return out


@pytest.mark.parametrize('stop', [BuildCancelled('stop'), BuildDeadline('late')], ids=['cancelled', 'deadline'])
def test_a_stop_during_the_translation_ends_the_build_as_what_it_is(stop):
    s = B.FreeState(build_id='b1', art_plan=GA.ArtPlan(provider(Transport()), IP.gateway_translator(Says(stop))))
    s.request = 'משחק חלל'
    with pytest.raises(type(stop)):
        B.FreeGenerator(Gateway([answer()]), s).generate(None)


def test_a_stop_during_the_sprite_step_is_not_recorded_as_failed_art(monkeypatch):
    monkeypatch.setattr(GA, 'run_sprites', lambda *a, **k: (_ for _ in ()).throw(BuildCancelled('stop')))
    with pytest.raises(BuildCancelled):
        built(answer(code=game('bat'), sprites_=[thing('bat')]))


FIRST = 'a space courier flies between bright planets עם חתול'


@pytest.mark.parametrize('second', [RuntimeError('503'), ModelPolicyViolation('budget'), ''], ids=['outage', 'budget', 'empty'])
def test_a_second_ask_that_fails_leaves_the_first_answer_less_its_foreign_words(second):
    line = GA.game_english('משחק חלל', translate=IP.gateway_translator(Says(FIRST, second)))
    assert line == 'a space courier flies between bright planets'


@pytest.mark.parametrize('stop', [BuildCancelled('stop'), BuildDeadline('late')], ids=['cancelled', 'deadline'])
def test_a_stop_on_the_second_ask_is_never_answered_by_the_first(stop):
    with pytest.raises(type(stop)):
        GA.game_english('משחק חלל', translate=IP.gateway_translator(Says(FIRST, stop)))


def test_a_games_translator_asks_for_room_for_its_line_and_other_pictures_do_not():
    from omni_prod import game_look_choice as GLC
    game_says, other = Says('one line'), Says('one line')
    IP.gateway_translator(game_says, max_tokens=GLC.GAME_TRANSLATION_TOKENS)('x')
    IP.gateway_translator(other)('x')
    assert game_says.tokens == [500] and other.tokens == [200]
    from omni_prod import investor_app, worker_tasks
    for module in (investor_app, worker_tasks):          # both roads of a game's translation
        assert 'max_tokens=game_look_choice.GAME_TRANSLATION_TOKENS' in inspect.getsource(module) or 'max_tokens=GLC.GAME_TRANSLATION_TOKENS' in inspect.getsource(module)


def site_plan():
    from omni_prod.a4 import GALLERY_PURPOSE
    from omni_prod.capabilities import CapabilityPlan, CapabilityRequirement
    req = CapabilityRequirement(id='g1', key=IP.IMAGE_CAPABILITY, purpose=GALLERY_PURPOSE, required=True, constraints={'subject': 'כוס קפה'})
    return CapabilityPlan(requirements=(req,), target_keys=(IP.IMAGE_CAPABILITY,))


class Store(dict):
    def get_bytes(self, key):
        return self[key]

    def put_bytes(self, key, data, **kw):
        self[key] = data


def test_a_refused_model_policy_drops_a_sites_picture_and_the_site_goes_on():
    out = IP.prepare_image_prompts(site_plan(), translate=IP.gateway_translator(Says(ModelPolicyViolation('budget'))), store=Store(), build_id='b1', project_id='p1')
    assert out.requirements == () and out.notes


@pytest.mark.parametrize('stop', [BuildCancelled('stop'), BuildDeadline('late'), AttemptLedgerUnavailable('ledger')], ids=['cancelled', 'deadline', 'ledger'])
def test_a_stop_goes_up_from_the_sites_translator(stop):
    with pytest.raises(type(stop)):
        IP.prepare_image_prompts(site_plan(), translate=IP.gateway_translator(Says(stop)), store=Store(), build_id='b1', project_id='p1')


def test_a_refused_model_policy_goes_up_from_a_games_build_translator():
    with pytest.raises(ModelPolicyViolation):
        GA.game_english('משחק חלל', translate=IP.gateway_translator(Says(ModelPolicyViolation('budget')), policy_goes_up=True))
    from omni_prod import worker_tasks
    assert 'GAME_TRANSLATION_TOKENS, policy_goes_up=True)' in inspect.getsource(worker_tasks)          # the worker's road of a game


# ---- the hero preview answers inside a web request -----------------------------------------------------------------------------------------------------------
def test_the_hero_preview_waits_no_longer_than_the_connector_and_asks_once():
    from omni_prod import game_hero_preview as HP
    from omni_prod.providers.image_provider import RATE_LIMIT_ATTEMPTS
    t = Faulty({i: http(429) for i in range(1, 100)})
    store, slept = MemoryArtifactStore(), []
    p = provider(t, journal=Durable(), store=store)
    p.sleep = slept.append
    with pytest.raises(GA.ArtError, match='no hero preview was made'):
        PC.record(store, project_id='prj_1', photo_sha=hashlib.sha256(PHOTO[0]).hexdigest(), account_id='usr_1', choice='draw', confirmed=True, version=PC.VERSION, lang='he')
        HP.preview(p, store=store, translate=lambda s: s, account_id='usr_1', project_id='prj_1', build_id='preview-1', description='a game', photo=PHOTO)
    assert len(t.calls) == RATE_LIMIT_ATTEMPTS and not set(slept) & set(GA.RATE_LIMIT_WAITS_S) and sum(slept) < 30
