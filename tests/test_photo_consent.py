"""The question about a photo of a person (the coordinator's decision of 2026-12-27 on docs/research/PHOTO_CONSENT_GOOGLE_VIDEO_HE.md, option A): asked on the screen before the photo is
drawn, clips only after a yes to clips, and a refused photo and what was drawn from it never in the game. The real recorder, preview, worker wiring, builder and video step run; only the HTTP
transport of the picture provider and the clip call are fakes."""
import hashlib
import json
import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from omni_prod import game_hero_preview as HP
from omni_prod import game_motion as GM
from omni_prod import game_studio_art as GA
from omni_prod import photo_consent as PC
from omni_prod.build_checkpoint import CheckpointUnusable
from omni_prod.game_free import builder as B
from omni_prod.memory_adapters import MemoryArtifactStore
from omni_prod.repository_assets import envelope
from test_game_free_art import GAME, OWNER, PHOTO, Transport, answered, binding, png, provider, worker_engine

PROJECT = 'prj_x'
SHA = hashlib.sha256(PHOTO[0]).hexdigest()
OTHER = png('blue', (90, 70))
WORDS = '336924f896e2e0ef22ff6b344f14697b4e4b5ef87cd351ce24a295b3c3a2adea'
ON = {'OMNI_GAME_FREE': 'owner', 'OMNI_GAME_FREE_ART': 'owner'}


def say(store, choice, *, confirmed=True, version=PC.VERSION, lang='he', sha=SHA, project=PROJECT):
    return PC.record(store, project_id=project, photo_sha=sha, account_id=OWNER, choice=choice, confirmed=confirmed, version=version, lang=lang)


def choice(store, sha=SHA, project=PROJECT):
    return PC.choice_of(store, project_id=project, photo_sha=sha)


# ---- the words and the record ----------------------------------------------------------------------------------------------------------
def test_the_words_name_google_the_clips_the_screenshots_and_the_refusal_in_three_languages():
    for lang, clip, shots in (('he', 'סרטוני תנועה', 'צילומי מסך'), ('en', 'motion clips', 'Screenshots'), ('ar', 'مقاطع حركة', 'لقطات شاشة')):
        q = PC.QUESTION[lang]
        said = ' '.join(q['lines'])
        assert said.count('Google') >= 3 and 'Venice' in said and clip in said and shots in said and q['choices'][PC.NONE] in said, lang
        assert set(q['choices']) == set(PC.CHOICES) and q['box'] and q['title'] and PC.NEEDED[lang]


def test_the_words_and_their_version_change_together():
    """New words with the old version would take an old yes for a yes to them. When this fails: raise photo_consent.VERSION and put the new digest here."""
    assert (PC.VERSION, hashlib.sha256(json.dumps(PC.QUESTION, ensure_ascii=False, sort_keys=True).encode()).hexdigest()) == ('v3', WORDS)


def test_an_answer_is_kept_with_the_words_the_photo_and_the_time_and_only_for_this_photo_in_this_game():
    store = MemoryArtifactStore()
    assert choice(store) is None
    say(store, 'video')
    kept = json.loads(store.get_bytes(PC.answer_key(PROJECT, SHA, 1, 'video')))
    assert kept['choice'] == 'video' and kept['confirmed'] is True and kept['version'] == 'v3' and kept['photo_sha256'] == SHA and kept['at'] and kept['words_sha256'] == PC._words_sha('he')
    assert choice(store) == 'video' and choice(store, project='prj_y') is None and choice(store, sha='0' * 64) is None


def test_a_yes_needs_the_box_and_the_words_of_today_and_a_refusal_needs_neither():
    store = MemoryArtifactStore()
    for kw, why in (({'confirmed': False}, 'not ticked'), ({'version': 'v1'}, 'changed')):
        for c in ('video', 'draw'):
            with pytest.raises(GA.ArtError, match=why):
                say(store, c, **kw)
    assert store.objects == {}
    say(store, 'none', confirmed=False, version='v1')
    assert choice(store) == 'none'


def test_the_last_answer_holds_and_every_earlier_one_stays_as_the_record():
    store = MemoryArtifactStore()
    for c in ('video', 'none', 'draw'):
        say(store, c)
        assert choice(store) == c
    assert [json.loads(store.get_bytes(PC.answer_key(PROJECT, SHA, n, c)))['choice'] for n, c in ((1, 'video'), (2, 'none'), (3, 'draw'))] == ['video', 'none', 'draw']


def test_a_yes_to_older_words_is_no_answer_and_a_refusal_of_older_words_holds():
    for old, now in (('video', None), ('draw', None), ('none', 'none')):
        store = MemoryArtifactStore()
        store.put_bytes(PC.answer_key(PROJECT, SHA, 1, old), json.dumps({'choice': old, 'confirmed': True, 'version': 'v1', 'photo_sha256': SHA}).encode())
        assert choice(store) == now, old


def test_the_older_refusal_of_the_preview_card_is_a_refusal_and_no_yes_goes_over_it():
    store = answered(project=PROJECT)
    HP.reject(store, project_id=PROJECT, photo_sha=SHA)
    assert choice(store) == 'none'
    with pytest.raises(GA.ArtError, match='rejected'):
        say(store, 'video')


def test_an_answer_that_cannot_be_read_raises_and_is_not_taken_for_a_yes_or_for_no_answer():
    for raw in (b'{"choice": "maybe"}', b'[]', b'not json', json.dumps({'choice': 'none', 'photo_sha256': SHA}).encode(), json.dumps({'choice': 'video', 'confirmed': True, 'version': 'v3', 'photo_sha256': 'f' * 64}).encode()):
        store = MemoryArtifactStore()
        store.put_bytes(PC.answer_key(PROJECT, SHA, 1, 'video'), raw)
        with pytest.raises(GA.ArtError, match='not readable'):
            choice(store)


def test_two_answers_of_the_same_moment_are_both_kept_and_the_stricter_holds():
    class Overwrites(MemoryArtifactStore):                          # as the production store does (omni_prod/storage.py)
        def put_bytes(self, key, data):
            self.objects.pop(key, None)
            return super().put_bytes(key, data)
    for first, second, holds in (('none', 'video', 'none'), ('video', 'none', 'none'), ('video', 'draw', 'draw')):
        store = Overwrites()
        say(store, first)
        late = store.objects.pop(PC.answer_key(PROJECT, SHA, 1, first))          # the second tab read the store before the first answer arrived
        say(store, second)
        store.objects[PC.answer_key(PROJECT, SHA, 1, first)] = late
        assert choice(store) == holds and len(store.objects) == 2, (first, second)


def test_the_limit_of_answers_never_stops_a_refusal(monkeypatch):
    monkeypatch.setattr(PC, 'MAX_ANSWERS', 2)
    store = MemoryArtifactStore()
    say(store, 'video'), say(store, 'draw')
    with pytest.raises(GA.ArtError, match='no more are taken'):
        say(store, 'video')
    say(store, 'none'), say(store, 'none')
    assert choice(store) == 'none' and len(store.objects) == 3
    with pytest.raises(GA.ArtError, match='no more are taken'):
        say(store, 'draw')


# ---- the preview -----------------------------------------------------------------------------------------------------------------------
def preview(store, t):
    return HP.preview(provider(t), store=store, translate=lambda s: s, account_id=OWNER, project_id=PROJECT, build_id='pv', description='a karate game', photo=PHOTO)


def test_the_preview_sends_nothing_before_an_answer_and_nothing_after_a_refusal():
    t, store = Transport(), MemoryArtifactStore()
    with pytest.raises(PC.ConsentNeeded):
        preview(store, t)
    say(store, 'none')
    with pytest.raises(GA.ArtError, match='chose no character'):
        preview(store, t)
    assert t.bodies == []
    say(store, 'draw')
    assert preview(store, t)['reused'] is False and len(t.bodies) == 1


def test_a_hero_kept_from_before_the_question_is_neither_shown_nor_approved_without_an_answer():
    store = MemoryArtifactStore()
    store.put_bytes(HP.hero_key(PROJECT, SHA), b'kept')
    with pytest.raises(PC.ConsentNeeded):
        preview(store, Transport())
    with pytest.raises(PC.ConsentNeeded):
        HP.approve(store, project_id=PROJECT, photo_sha=SHA, hero_sha=hashlib.sha256(b'kept').hexdigest())


def test_the_record_beside_a_request_says_which_answer_was_given():
    assert 'agreed on screen (v3: drawing and video clips), this game only' in GA.consent_text(OWNER, video=True)[:300]
    assert 'agreed on screen (v3: drawing only, no clips), this game only' in GA.consent_text(OWNER)[:300]


# ---- the worker: what a build may use ------------------------------------------------------------------------------------------------
def plan_for(monkeypatch, store, photos):
    from omni_prod import investor_app
    monkeypatch.setattr(investor_app, '_v28', SimpleNamespace(engine=SimpleNamespace(workspace=SimpleNamespace(storage=store))), raising=False)
    monkeypatch.setattr(investor_app, '_v28_pool', object(), raising=False)
    _, seen = worker_engine(monkeypatch, dict(GAME, prompt='a game ' + binding(), public_project_id=PROJECT), ON, image_provider=object(), photos=photos)
    return seen['art_plan'], seen['photos']


BOY, BALL = (PHOTO[0], 'image/png', 'a boy', 'person'), (OTHER, 'image/png', 'a ball', 'product')


def test_the_build_uses_the_photo_only_as_far_as_the_answer_goes(monkeypatch):
    for c, drawn, clips in ((None, False, False), ('none', False, False), ('draw', True, False), ('video', True, True)):
        store = MemoryArtifactStore()
        if c:
            say(store, c)
        plan, photos = plan_for(monkeypatch, store, (BOY, BALL))
        assert (plan.photo is not None, plan.consent is not None, plan.video_consent is not None) == (drawn, drawn, clips), c
        assert [p[0] for p in photos] == ([PHOTO[0], OTHER] if drawn else [OTHER]), c          # the photo itself is out too; the ball stays
        assert plan.photo_note == {None: PC.UNANSWERED, 'none': PC.REFUSED}.get(c), c


def test_an_approved_hero_is_not_used_after_the_owner_changed_the_answer_to_no(monkeypatch):
    store = MemoryArtifactStore()
    say(store, 'video')
    out = preview(store, Transport())
    HP.approve(store, project_id=PROJECT, photo_sha=SHA, hero_sha=out['hero_sha256'])
    assert plan_for(monkeypatch, store, (BOY,))[0].ready_hero is not None
    say(store, 'none')
    plan, photos = plan_for(monkeypatch, store, (BOY,))
    assert plan.ready_hero is None and plan.photo is None and photos == ()


def test_a_refused_picture_is_out_whatever_its_role_and_the_picture_left_does_not_become_the_person(monkeypatch):
    store = MemoryArtifactStore()
    say(store, 'none')
    plan, photos = plan_for(monkeypatch, store, ((PHOTO[0], 'image/png', 'a', 'other'), (OTHER, 'image/png', 'b', 'other')))
    assert plan.photo is None and [p[0] for p in photos] == [OTHER] and 'which one shows the person is not known' in plan.photo_note


def test_a_build_with_photos_and_no_store_to_read_the_answers_from_does_not_start():
    with pytest.raises(GA.ArtError, match='cannot be read'):
        PC.for_build([BOY], (PHOTO[0], 'image/png'), store=None, project_id=PROJECT)


# ---- the clips -----------------------------------------------------------------------------------------------------------------------
@pytest.fixture
def clips(monkeypatch):
    """The video step up to the clip call: what would be sent is recorded and refused, so nothing is cut."""
    asked = []

    def refuse(studio, *, role, shows_person, consent=None, **kw):
        asked.append((role, shows_person, consent))
        raise GM.ProviderError('refused', 'recorded by the test') if hasattr(GM, 'ProviderError') else RuntimeError('recorded')
    monkeypatch.setattr('omni_prod.game_video.make_clip', refuse)
    monkeypatch.setattr(GM, 'make_clip', refuse, raising=False)
    monkeypatch.setattr(GM, '_ffmpeg', lambda: 'ffmpeg')
    monkeypatch.setattr(GM, '_ffmpeg_version', lambda exe: 'test')
    return asked


def art_of_a_photo():
    out = GA.generate(provider(Transport()), build_id='b', description='a karate game', translate=lambda s: s, photo=PHOTO, consent=GA.consent_text(OWNER), stages=0)
    assert out.hero
    from PIL import Image
    import io
    im = Image.new('RGBA', (120, 200), (0, 0, 0, 0))
    im.paste((90, 60, 200, 255), (30, 20, 90, 190))
    raw = io.BytesIO()
    im.save(raw, format='PNG')
    out.files['assets/148ai-sprite-bat.png'], out.sprites['bat'] = (raw.getvalue(), 'image/png'), 'assets/148ai-sprite-bat.png'
    out.report.setdefault('roles', []).append({'role': 'bat', 'kind': 'enemy', 'from_photo': False})          # draw_sprites marks every picture
    hero = Image.new('RGB', (150, 200), (0, 255, 0))
    hero.paste((200, 60, 60), (50, 20, 100, 190))
    raw = io.BytesIO()
    hero.save(raw, format='PNG')
    out.files[out.hero] = (raw.getvalue(), 'image/png')
    return out


def videos(art, video_consent, plan_photo=PHOTO):
    plan = GA.ArtPlan(None, lambda s: s, plan_photo, GA.consent_text(OWNER), video=object(), video_consent=video_consent)
    state = B.FreeState(build_id='b', art_plan=plan, owner=True)
    state.request, state.art = 'a game', art
    B._ensure_videos(state)
    return state


def test_without_a_yes_to_clips_the_hero_of_the_photo_has_none_and_the_others_still_do(clips):
    art = art_of_a_photo()
    videos(art, None)
    assert clips and all(role.startswith('bat') and not person for role, person, _c in clips)
    row = [x for x in art.report['motions_failed'] if x['role'] == 'hero']
    assert row == [{'role': 'hero', 'motion': None, 'reason': GM.NO_CLIPS_AGREED, 'asked': False}]
    outcome = GM.video_outcome(art) if hasattr(GM, 'video_outcome') else __import__('omni_prod.game_lines', fromlist=['x']).video_outcome(art)
    assert {x['reason'] for x in outcome['not_asked'] if x['clip'].startswith('hero ')} == {GM.NO_CLIPS_AGREED[:200]} and not [x for x in outcome['failed'] if x['clip'].startswith('hero ')]


def test_a_picture_without_the_mark_counts_as_drawn_from_the_photo_and_has_no_clip_without_a_yes(clips):
    """What decides who shows the person is one rule: asked without a consent, Venice and Google both refuse the request out loud."""
    art = art_of_a_photo()
    del art.report['roles'][-1]['from_photo']
    videos(art, None)
    assert clips == [] and {x['role'] for x in art.report['motions_failed']} == {'hero', 'bat'}


def test_with_a_yes_the_clips_of_the_hero_are_asked_with_that_consent(clips):
    text = GA.consent_text(OWNER, video=True)
    videos(art_of_a_photo(), text)
    hero = [(p, c) for role, p, c in clips if role.startswith('hero')]
    assert hero and set(hero) == {(True, text)}


def test_a_character_drawn_with_the_hero_as_its_example_has_no_clip_without_a_yes(clips):
    art = art_of_a_photo()
    art.report['images'].append({'role': 'bat', 'kind': 'enemy', 'reference': 'hero', 'from_photo': True})
    videos(art, None)
    assert clips == [] and {x['role'] for x in art.report['motions_failed']} == {'hero', 'bat'}


def test_the_real_drawing_step_marks_what_was_drawn_with_the_person_as_its_example():
    from test_game_free_sprites import Transport as Pictures, provider as transparent, sprites
    p = transparent(Pictures())
    art = GA.generate(p, build_id='b1', description='a game', translate=lambda s: s, photo=PHOTO, consent='x', stages=0)
    GA.draw_sprites(p, art, build_id='b1', sprites=sprites(1), reference='player', consent='x')
    assert set(art.sprites) == {'thing-0'}, art.report['failed']
    assert GA.drawn_from_photo(art) == {'hero', 'thing-0'}
    GA.draw_sprites(p, art, build_id='b1', sprites=sprites(1, start=1), reference='off', consent='x')
    assert GA.drawn_from_photo(art) == {'hero', 'thing-0'} and 'thing-1' in art.sprites


# ---- a build that continues from a saved version --------------------------------------------------------------------------------------
def saved(hero=True, photos=(), clips=False, from_photo=()):
    files = {'.omni/art.json': json.dumps({'roles': []}), '.omni/design.json': json.dumps({'generated_art': {'images': [{'role': r, 'from_photo': True} for r in from_photo]}})}
    if hero:
        files['assets/148ai-hero-1.png'] = envelope(PHOTO[0], 'image/png')
    for i, data in enumerate(photos):
        files[f'assets/148ai-photo-{i + 1}.png'] = envelope(GA.strip_photo(data, 'image/png')[0], 'image/png')
    if clips:
        files['assets/m.png'] = envelope(PHOTO[0], 'image/png')
        files['.omni/art.json'] = json.dumps({'roles': [], 'video': {'genre': 'action'}, 'motions': [
            {'role': r, 'motion': 'walk', 'path': 'assets/m.png', 'frames': 1, 'fw': 1, 'fh': 1, 'fps': 1, 'src_h': 1} for r in (from_photo or ('hero',))]})
    return files


def go_on(repository, best=None, **plan):
    plan = {'photo': None, 'consent': None, **plan}
    engine = SimpleNamespace(core=SimpleNamespace(game_state=SimpleNamespace(art_plan=GA.ArtPlan(None, None, **plan))))
    PC.check_continued(engine, SimpleNamespace(repository=repository, best_repository=best))


def test_a_saved_version_with_what_the_owner_has_since_refused_is_not_continued():
    with pytest.raises(CheckpointUnusable, match='character drawn from a photo'):
        go_on(saved(), photo_note=PC.REFUSED)
    with pytest.raises(CheckpointUnusable, match='character drawn from a photo'):
        go_on(saved(hero=False), best=saved(), photo_note=PC.REFUSED)                    # the best version is delivered too
    with pytest.raises(CheckpointUnusable, match='carries a photo'):
        go_on(saved(hero=False, photos=(PHOTO[0], OTHER)), photos_allowed=(BALL,), photo_note=PC.REFUSED)
    with pytest.raises(CheckpointUnusable, match='carries a photo'):
        go_on(saved(hero=False, photos=(OTHER,)), photo=PHOTO, photos_allowed=(BOY,))          # as many pictures as are allowed, and not the same one
    with pytest.raises(CheckpointUnusable, match='motion clips'):
        go_on(saved(clips=True), photo=PHOTO)
    with pytest.raises(CheckpointUnusable, match='motion clips'):
        go_on(saved(clips=True, from_photo=('bat',)), photo=PHOTO)


def test_a_saved_version_within_the_answer_goes_on():
    go_on(saved(clips=True), photo=PHOTO, video_consent='yes')
    go_on(saved(), photo=PHOTO)
    go_on(saved(hero=False, photos=(OTHER,)), photos_allowed=(BALL,))
    go_on(saved(hero=False, photos=(PHOTO[0], OTHER)))
    go_on(None)
    PC.check_continued(SimpleNamespace(core=SimpleNamespace()), SimpleNamespace(repository=saved(), best_repository=None))          # not a free-form game with generated art


def test_the_worker_checks_the_saved_version_before_it_builds():
    import inspect
    from omni_prod import worker_tasks as W
    text = inspect.getsource(W)
    assert 0 < text.index('check_continued(engine, loaded.resume)') < text.index('result = engine.build(build_prompt, resume=resume)')


# ---- the approval of the build -------------------------------------------------------------------------------------------------------
def test_the_build_waits_for_the_answer_about_the_photo_that_would_become_the_hero():
    a, b = 'att_' + 'a' * 32, 'att_' + 'c' * 32
    one = 'a game ' + binding(sha=SHA)
    waits = lambda prompt, store: PC.waiting_photo(prompt, store=store, project_id=PROJECT)   # noqa: E731
    empty = MemoryArtifactStore()
    assert waits(one, empty) == a and waits('a game', empty) is None
    assert waits('a game ' + binding(sha=SHA, role='product'), empty) is None
    assert waits('a game ' + binding(sha=SHA, role='product') + ' ' + binding(n=2, att='c' * 32, sha='d' * 64), empty) == b
    for c in PC.CHOICES:
        store = MemoryArtifactStore()
        say(store, c)
        assert waits(one, store) is None, c


# ---- the routes ----------------------------------------------------------------------------------------------------------------------
URL = '/api/v28/projects/prj_x/game-hero-preview'
ATT = 'att_' + '1' * 32


def client(monkeypatch, account=OWNER, flag='owner'):
    from test_game_hero_preview import _client
    return _client(monkeypatch, account, flag, ask=False)


def body(**kw):
    return {'attachment_id': ATT, 'choice': 'video', 'confirmed': True, 'version': 'v3', 'lang': 'he', **kw}


def test_the_screen_gets_the_question_answers_it_and_only_then_the_photo_is_sent(monkeypatch):
    c, store, t = client(monkeypatch)
    first = c.get(URL, params={'attachment_id': ATT}).json()
    assert first['enabled'] is True and first['choice'] is None and first['question'] == json.loads(json.dumps(PC.question()))
    early = c.post(URL, json={'attachment_id': ATT, 'description': 'a game'})
    assert early.status_code == 409 and early.json()['detail']['error'] == 'photo_consent_needed' and set(early.json()['detail']['messages']) == {'he', 'en', 'ar'} and t.bodies == []
    for bad in (body(confirmed=False), body(version='v1')):
        assert c.post(URL + '/consent', json=bad).status_code == 409
    assert c.post(URL + '/consent', json=body(choice='maybe')).status_code == 422 and store.objects == {}
    assert c.post(URL + '/consent', json=body(choice='draw')).json() == {'choice': 'draw', 'version': 'v3', 'build': None}
    assert c.get(URL, params={'attachment_id': ATT}).json()['choice'] == 'draw'
    assert c.post(URL, json={'attachment_id': ATT, 'description': 'a game'}).status_code == 200 and len(t.bodies) == 1


def test_the_answer_route_is_the_owners_only_and_off_with_the_flag(monkeypatch):
    for account, flag in ((OWNER, 'off'), ('usr_someone_else', 'owner')):
        c, store, _t = client(monkeypatch, account, flag)
        assert c.post(URL + '/consent', json=body()).status_code == 404 and store.objects == {}
        assert c.get(URL, params={'attachment_id': ATT}).json() == {'enabled': False}


def built(monkeypatch, store, *, said=None, family='game', account=OWNER, kind='person'):
    """The real build route with a brief that the real discovery wrote. The screen sends the brief's own words (`said`), which hold no picture; the contract holds the lines that bind them.
    Returns 'reserved' when the route went on to the plan and the price, else the refusal's detail."""
    from fastapi import HTTPException
    from omni_prod import discovery as D
    from omni_prod import investor_app as IA

    class Past(Exception):
        pass

    def past(*_a):
        raise Past
    for k, v in ON.items():
        monkeypatch.setenv(k, v)
    brief = D.Brief('a football game for my son', D.GUIDED, {}, [])
    brief.assets['images'] = [{'id': 'att_' + 'a' * 32, 'sha256': SHA, 'use': 'as_is', 'place': 'hero', 'kind': kind, 'alt': 'my son'}]
    monkeypatch.setattr(IA, '_require_durable_backend', lambda *a: None)
    monkeypatch.setattr(IA, '_v28_bearer', lambda r: 't')
    monkeypatch.setattr(IA, '_v28_pool', None, raising=False)
    monkeypatch.setattr(IA, '_v28', SimpleNamespace(engine=SimpleNamespace(workspace=SimpleNamespace(storage=store)), resolve_project_key=lambda **k: (SimpleNamespace(id=account), 'k'),
                                                    subscriptions=SimpleNamespace(plan_for=past)), raising=False)
    monkeypatch.setattr(IA, 'PostgresBuildContractRepository', lambda p: None)
    monkeypatch.setattr(IA, '_m5_resolve_build_contract', lambda **k: SimpleNamespace(prompt=D.build_prompt(brief)[0], output_family=family, id='c'))
    try:
        IA.v28_build_async(PROJECT, IA.V27BuildRequest(prompt=said or brief.prompt, build_contract_id='c'), None)
    except Past:
        return 'reserved'
    except HTTPException as exc:
        return {'status': exc.status_code, **exc.detail}


def test_the_build_route_stops_for_the_question_with_the_text_the_screen_really_sends(monkeypatch):
    for said in (None, 'build'):
        store = MemoryArtifactStore()
        out = built(monkeypatch, store, said=said)
        assert out['status'] == 409 and out['error'] == 'photo_consent_needed' and out['attachment_id'] == 'att_' + 'a' * 32 and set(out['messages']) == {'he', 'en', 'ar'}
        say(store, 'none')
        assert built(monkeypatch, store, said=said) == 'reserved'
    assert built(monkeypatch, MemoryArtifactStore(), family='') == 'reserved'
    assert built(monkeypatch, MemoryArtifactStore(), account='usr_someone_else') == 'reserved'
    assert built(monkeypatch, MemoryArtifactStore(), kind='product') == 'reserved'
    out = built(monkeypatch, SimpleNamespace(get_bytes=lambda k: 1 / 0))
    assert out['status'] == 502


class Builds:
    """The build jobs of one project: the active one, and what was asked to stop."""

    def __init__(self, status='running', prompt='a game ' + binding(sha=SHA), broken=False, family='game'):
        self.status, self.prompt, self.broken, self.family, self.stopped, self.released = status, prompt, broken, family, [], []

    def latest_for_project(self, key):
        if self.broken:
            raise RuntimeError('database')
        return {'build_id': 'bld_1', 'status': self.status}

    def get_request(self, build_id):
        return {'prompt': self.prompt, 'build_contract': {'output_family': self.family}}

    def request_cancel(self, build_id, key, *, requested_by):
        self.stopped.append((build_id, key, requested_by))
        return 'cancelled' if self.status == 'queued' else 'cancel_requested'


def answer_during(monkeypatch, builds, *choices, reject=False):
    from omni_prod import investor_app as IA
    c, store, _t = client(monkeypatch)
    monkeypatch.setenv('OMNI_GAME_FREE', 'owner')
    monkeypatch.setattr(IA, 'PostgresBuildRepository', lambda pool: builds)
    monkeypatch.setattr(IA, '_owner', lambda project_id, request: (SimpleNamespace(id=OWNER), 'key_1'))
    IA._v28.subscriptions = SimpleNamespace(release=lambda *, build_id: builds.released.append(build_id))
    out = [c.post(URL + '/consent', json=body(choice=x)).json()['build'] for x in choices]
    if reject:
        out.append(c.post(URL + '/reject', json={'photo_sha256': SHA}).json()['build'])
    return out, store


def test_an_answer_that_allows_less_stops_the_build_that_runs_with_the_photo(monkeypatch):
    for status, said in (('running', 'cancel_requested'), ('queued', 'cancelled')):
        for choices in (('video', 'none'), ('video', 'draw'), ('draw', 'none')):
            b = Builds(status)
            assert answer_during(monkeypatch, b, *choices)[0] == [None, said] and b.stopped == [('bld_1', 'key_1', OWNER)] and b.released == (['bld_1'] if status == 'queued' else [])
    b = Builds()          # a picture nobody was asked about is carried; a refusal of it stops the build too
    assert answer_during(monkeypatch, b, 'none')[0] == ['cancel_requested'] and len(b.stopped) == 1
    b = Builds()
    assert answer_during(monkeypatch, b, 'video', reject=True)[0] == [None, 'cancel_requested']          # the older button of the preview card too


def test_a_build_is_not_stopped_for_an_answer_that_allows_as_much_or_for_another_photo_or_when_none_runs(monkeypatch):
    for b, choices in ((Builds(), ('draw', 'video')), (Builds(prompt='a game'), ('video', 'none')), (Builds(family=''), ('video', 'draw', 'none')), (Builds('ready'), ('video', 'none'))):
        assert answer_during(monkeypatch, b, *choices)[0] == [None] * len(choices) and b.stopped == []


def test_the_same_refusal_again_does_not_stop_a_build_that_started_after_it(monkeypatch):
    b = Builds()
    assert answer_during(monkeypatch, b, 'none', 'none')[0] == ['cancel_requested', None] and len(b.stopped) == 1


def test_a_stopped_build_whose_credits_were_not_released_is_still_said_to_be_stopped(monkeypatch, caplog):
    b = Builds('queued')
    b.released = SimpleNamespace(append=lambda x: 1 / 0)
    assert answer_during(monkeypatch, b, 'video', 'none')[0] == [None, 'cancelled'] and 'PHOTO_CONSENT_RESERVATION_NOT_RELEASED build=bld_1' in caplog.text


def test_a_build_that_could_not_be_stopped_is_said_and_the_answer_is_kept(monkeypatch):
    out, store = answer_during(monkeypatch, Builds(broken=True), 'video', 'none')
    assert out == [None, 'not_stopped'] and choice(store) == 'none'


def test_the_older_refusal_is_final_and_its_reason_is_in_the_language_of_the_screen(monkeypatch):
    c, store, _t = client(monkeypatch)
    assert c.get(URL, params={'attachment_id': ATT}).json()['final'] is False
    old = c.post(URL + '/consent', json=body(version='v1')).json()['detail']
    HP.reject(store, project_id=PROJECT, photo_sha=SHA)
    assert c.get(URL, params={'attachment_id': ATT}).json()['final'] is True
    no = c.post(URL + '/consent', json=body()).json()['detail']
    assert old['messages'] == PC.SAID['words'] and no['messages'] == PC.SAID['rejected'] and all(set(m) == {'he', 'en', 'ar'} for m in PC.SAID.values())
