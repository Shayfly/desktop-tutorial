"""Owner 2026-12-20: Google draws the site's own visuals (a missing hero, the brand symbol of a site with no logo kit, the share scene), on the
owner's account only. No paid call and no network: only the HTTP transport (urlopen) is a fake; the Google provider, its journal and
idempotency key, the kill switch, check_image, the logo kit's icon code, the asset plan and the page transform are the real code."""
import base64
import io
import json
from decimal import Decimal
from types import SimpleNamespace

import pytest
from PIL import Image

from omni_prod import a4, site_art as SA
from omni_prod.generated_images import MARKER_PREFIX
from omni_prod.memory_adapters import MemoryArtifactStore
from omni_prod.providers.image_provider import MemorySubmissionJournal, build_image_provider
from omni_prod.site_content import facts as Fx

ENV = {'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': '0.12', 'OMNI_GOOGLE_IMAGE_PRICE_SOURCE': 'https://ai.google.dev/pricing', 'GEMINI_API_KEY': 'test-secret',
       'OMNI_GOOGLE_IMAGE_MODEL': 'gemini-nano-banana-2.1', 'OMNI_GOOGLE_IMAGE_COMMERCIAL_USE': 'true',
       'OMNI_ZERO_COST_MODE': '0', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '1'}
ON = {'OMNI_SITE_ART': 'owner'}
OWNER = 'usr_GCWlMxENgr9vpwph'
NO_PLANNER = lambda build: (0, SA.Decimal('0'))          # the planner spent nothing on this build: what every test before the shared cap assumed
CUSTOMER = 'usr_someone_else'
PROMPT = ('A website for a family bakery in Haifa that sells sourdough bread and cakes. Phone 050-1234567.\n\n'
          '--- Approved project brief\nProduct kind: CONTENT-ONLY website\n')
PAGE = '<!doctype html><html><head><title>Bakery</title></head><body><section class="hero"><h1>Bakery</h1></section></body></html>'


class Durable(MemorySubmissionJournal):
    durable = True


def png(color='red', size=(160, 90), mark=False) -> bytes:
    """A flat picture; with `mark`, a red disc in the middle (a symbol on a plain background has drawn pixels for the kit's palette)."""
    from PIL import ImageDraw
    im = Image.new('RGB', size, color)
    if mark:
        w, h = size
        ImageDraw.Draw(im).ellipse((w // 3, h // 4, 2 * w // 3, 3 * h // 4), fill='#c0392b')
    out = io.BytesIO()
    im.save(out, format='PNG')
    return out.getvalue()


class Transport:
    """urlopen: records every request body and answers with a picture; `fail_on` makes one call (by position) raise."""

    def __init__(self, fail_on=(), color='white', clock=None, seconds=0.0):
        self.bodies, self.fail_on, self.color, self.clock, self.seconds = [], set(fail_on), color, clock, seconds

    def __call__(self, req, **kwargs):
        self.bodies.append(json.loads(req.data))
        if self.clock is not None:
            self.clock.now += self.seconds                       # a slow provider: each call takes `seconds` of the step's wall clock
        if len(self.bodies) in self.fail_on:
            raise OSError('boom')
        return io.BytesIO(json.dumps({'candidates': [{'content': {'parts': [{'inlineData': {
            'mimeType': 'image/png', 'data': base64.b64encode(png(self.color, (320, 180), mark=True)).decode()}}]}}]}).encode())


def make_provider(transport, env=ENV, store=None, journal=None):
    return build_image_provider(env, journal=journal or Durable(), artifact_store=store or MemoryArtifactStore(), urlopen=transport)


STORY_UPLOAD = SimpleNamespace(place='story', index=90, marker='148ai-asset://upload/story', data=b'')   # the customer's own photo already holds the story section


def engine(*, story_open=False, **core):
    """A site whose "our story" section already has the customer's picture (so the three older roles are what the older tests count), unless
    story_open: then the story role is wanted too."""
    base = {'repository_transform': None, 'generated_images': [], 'uploaded_images': [] if story_open else [STORY_UPLOAD]}
    return SimpleNamespace(core=SimpleNamespace(**{**base, **core}))


def install(eng, factory, *, user=OWNER, prompt=PROMPT, env=ON, build='b1', **kw):
    """SA.install, as it is: a hero that could not be made raises SiteArtHeroFailed here too (a test that expects the stop uses stopped())."""
    kw.setdefault('planner_spend', NO_PLANNER)
    return SA.install(eng, request={'user_id': user, 'prompt': prompt}, prompt=prompt, build_id=build, translate=lambda s: s,
                      provider_factory=factory, env=env, **kw)


def stopped(eng, factory, **kw):
    """The build the owner's account stops for lack of a hero: asserts the stop (SiteArtHeroFailed) and returns the report the failed step left."""
    with pytest.raises(SA.SiteArtHeroFailed):
        install(eng, factory, **kw)
    return eng.core.site_art


def install_strict(eng, factory, *, user=OWNER, prompt=PROMPT, env=ON, build='b1', **kw):
    kw.setdefault('planner_spend', NO_PLANNER)
    return SA.install(eng, request={'user_id': user, 'prompt': prompt}, prompt=prompt, build_id=build, translate=lambda s: s,
                      provider_factory=factory, env=env, **kw)


def prompts(t):
    return [b['contents'][0]['parts'][-1].get('text', '') if 'text' in b['contents'][0]['parts'][-1] else json.dumps(b) for b in t.bodies]


# ---- the owner's site gets the pictures ----------------------------------------------------------------------------------------
def test_a_site_with_no_hero_and_no_kit_gets_a_hero_a_symbol_and_a_share_scene():
    t = Transport()
    eng = engine()
    out = install(eng, lambda: make_provider(t))
    rep = eng.core.site_art
    assert len(t.bodies) == 3 and not rep['failed'] and not rep['fallbacks']
    assert [i['role'] for i in rep['images']] == ['hero', 'symbol', 'share']
    hero = eng.core.generated_images[-1]
    assert hero.requirement_id == SA.HERO_REQUIREMENT and hero.marker.startswith(MARKER_PREFIX) and hero.alt
    assert hero.marker in out and out.startswith(PROMPT)                       # the code model is given the picture, not asked to draw one
    files = eng.core.repository_transform({'public/index.html': PAGE})
    page = files['public/index.html']
    assert hero.uri in files                                                   # the generated image file is in the repository
    for path in (f'{SA.ART_DIR}/favicon-16.png', f'{SA.ART_DIR}/favicon-32.png', f'{SA.ART_DIR}/apple-touch-icon.png', SA.OG_PATH):
        assert path in files
    assert 'rel="icon"' in page and 'rel="apple-touch-icon"' in page and f'content="{SA.OG_PATH}"' in page
    assert page.index('og:image') < page.index('</head>')


def test_the_section_library_route_places_the_generated_hero_as_the_main_picture():
    eng = engine()
    install(eng, lambda: make_provider(Transport()))
    slots = a4.plan((), eng.core.generated_images)
    placed, problems = Fx._images(slots, eng.core.generated_images)
    assert not problems and placed['hero']['src'] == eng.core.generated_images[-1].marker
    from omni_prod import section_library as L
    content = {'hero': {'title': 't', 'lead': 'l', 'cta': 'c', 'image': placed['hero']}, 'phone': '050-1234567', 'name': 'n'}
    html = L.hero(content, 'warm', 'warm')
    assert 'panel-art' not in html and placed['hero']['src'] in html           # the picture, not the line-art panel


def test_a_repair_or_a_resumed_build_pays_nothing_again():
    t, store, journal = Transport(), MemoryArtifactStore(), Durable()
    install(engine(), lambda: make_provider(t, store=store, journal=journal))
    assert len(t.bodies) == 3
    install(engine(), lambda: make_provider(t, store=store, journal=journal))  # the same build id: the same idempotency keys
    assert len(t.bodies) == 3


def test_the_requests_ask_for_no_letters_and_each_role_its_own_shape():
    t = Transport()
    install(engine(), lambda: make_provider(t))
    for body in t.bodies:
        assert 'No text, no letters' in json.dumps(body)
    ratios = [b['generationConfig']['imageConfig']['aspectRatio'] for b in t.bodies]
    assert ratios == ['16:9', '1:1', '16:9']


# ---- the cap ---------------------------------------------------------------------------------------------------------------
def test_the_per_build_cap_refuses_the_fifth_picture_before_any_request(monkeypatch):
    monkeypatch.setattr(SA, 'MAX_SITE_IMAGES', 4)                          # the count cap is a constant; four keeps this test to the four roles there are
    t = Transport()
    p = make_provider(t)
    spend = {'quoted': SA.Decimal('0'), 'calls': 0}
    for role in SA.ROLES:
        SA.ask(p, build_id='b1', role=role, purpose='x', prompt='a bakery. ' + SA.NEGATIVE, ratio='1:1', spend=spend, note={})
    assert len(t.bodies) == SA.MAX_SITE_IMAGES == 4
    with pytest.raises(SA.SiteArtError, match='4 of 4 site pictures'):
        SA.ask(p, build_id='b2', role='hero', purpose='x', prompt='again. ' + SA.NEGATIVE, ratio='1:1', spend=spend, note={})
    assert len(t.bodies) == 4


def test_the_spend_cap_of_a_build_refuses_before_any_request():
    t = Transport()
    p = make_provider(t, env={**ENV, 'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': '0.12'})
    spend = {'quoted': SA.Decimal('0'), 'calls': 0, 'earlier': SA.Decimal('2.70')}      # pictures of an earlier attempt, counted at the picture cap
    SA.ask(p, build_id='b1', role='hero', purpose='x', prompt='a bakery. ' + SA.NEGATIVE, ratio='1:1', spend=spend, note={})
    SA.ask(p, build_id='b1', role='symbol', purpose='x', prompt='a bakery. ' + SA.NEGATIVE, ratio='1:1', spend=spend, note={})
    with pytest.raises(SA.SiteArtError, match='3.00 USD cap'):
        SA.ask(p, build_id='b1', role='share', purpose='x', prompt='a bakery. ' + SA.NEGATIVE, ratio='1:1', spend=spend, note={})
    assert len(t.bodies) == 2


def test_a_picture_quoted_over_the_image_cap_is_refused():
    t = Transport()
    p = make_provider(t, env={**ENV, 'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': '0.40'})
    with pytest.raises(SA.SiteArtError, match='0.35 USD cap of one picture'):
        SA.ask(p, build_id='b1', role='hero', purpose='x', prompt='a bakery. ' + SA.NEGATIVE, ratio='1:1', spend={'quoted': SA.Decimal('0'), 'calls': 0}, note={})
    assert t.bodies == []


# ---- a build never fails because of art -------------------------------------------------------------------------------------
def test_the_kill_switch_keeps_the_code_drawn_result_and_names_each_fallback():
    t = Transport()
    eng = engine()
    rep = stopped(eng, lambda: make_provider(t, env={**ENV, 'OMNI_ZERO_COST_MODE': '1'}))   # the owner's build stops: no hero, nothing drawn in its place
    assert t.bodies == [] and eng.core.repository_transform is None and eng.core.generated_images == []
    assert {f['role'] for f in rep['fallbacks']} == set(SA.ROLES) - {'story'}
    assert 'external spend disabled' in rep['fallbacks'][0]['reason'] and all(f['kept'] == SA.FALLBACK[f['role']] for f in rep['fallbacks'])
    assert all('the build stops with it' in f['reason'] for f in rep['fallbacks'][1:])           # the hero failed: the others are not even asked


def test_no_provider_configured_keeps_the_code_drawn_result():
    eng = engine()
    stopped(eng, lambda: None)
    assert {f['role'] for f in eng.core.site_art['fallbacks']} == set(SA.ROLES) - {'story'}
    assert all('no image provider is configured' in f['reason'] for f in eng.core.site_art['fallbacks'])


def test_a_call_with_an_unknown_outcome_stops_the_step_and_every_role_names_why():
    t = Transport(fail_on={1})
    eng = engine()
    rep = stopped(eng, lambda: make_provider(t))
    assert len(t.bodies) == 1 and eng.core.generated_images == []
    assert [f['role'] for f in rep['fallbacks']] == ['hero', 'symbol', 'share']
    assert all('unknown outcome' in f['reason'] for f in rep['fallbacks'][1:])


def test_a_hero_that_is_paid_and_then_refused_stops_the_build_and_no_other_picture_is_asked(monkeypatch):
    # the review of #887 (its P5b): the hero came back, was paid for and was refused by check_image; the old loop went on and paid for three more
    import omni_prod.game_kit.art as ART
    real, calls = ART.check_image, []

    def first_fails(role, data, mime):
        calls.append(role)
        return 'refused for the test' if len(calls) == 1 else real(role, data, mime)
    monkeypatch.setattr(ART, 'check_image', first_fails)
    t = Transport()
    eng = engine()
    rep = stopped(eng, lambda: make_provider(t))
    assert len(t.bodies) == 1 and len(calls) == 1 and eng.core.generated_images == [] and eng.core.repository_transform is None
    assert [f['role'] for f in rep['fallbacks']] == ['hero', 'symbol', 'share'] and rep['fallbacks'][0]['kept'] == SA.FALLBACK['hero']
    assert all('the build stops with it' in f['reason'] for f in rep['fallbacks'][1:])
    assert rep['failed'][0]['role'] == 'hero' and rep['failed'][0]['charged'] is True            # said openly: this hero was sent and counted
    assert rep['cost']['calls'] == 1 and rep['cost']['quoted_usd'] == '0.12' and rep['hero_failed']


def test_a_picture_that_fails_check_image_is_not_used():
    t = Transport()
    eng = engine()

    def tiny(*a, **k):
        return {'data': png('blue', (8, 8)), 'mime': 'image/png', 'width': 8, 'height': 8, 'over_budget': False}
    import omni_prod.web_rendition as WR
    orig = WR.rendition
    WR.rendition = tiny
    try:
        stopped(eng, lambda: make_provider(t))
    finally:
        WR.rendition = orig
    assert {f['role'] for f in eng.core.site_art['fallbacks']} == set(SA.ROLES) - {'story'} and len(t.bodies) == 1
    assert 'check_image' in eng.core.site_art['fallbacks'][0]['reason']


# ---- what is skipped ---------------------------------------------------------------------------------------------------------
def test_a_site_that_already_has_a_main_picture_gets_no_second_hero():
    t = Transport()
    have = SimpleNamespace(purpose='hero/brand visual', index=1)
    eng = engine(generated_images=[have])
    install(eng, lambda: make_provider(t))
    assert [i['role'] for i in eng.core.site_art['images']] == ['symbol', 'share'] and len(t.bodies) == 2
    assert [i for i in eng.core.generated_images if i.purpose != SA.HEADER_SYMBOL_PURPOSE] == [have]      # no second hero (the header logo is another kind)


def test_the_customers_no_pictures_is_respected():
    t = Transport()
    eng = engine()
    install(eng, lambda: make_provider(t), prompt=PROMPT.replace('Phone', 'No pictures please. Phone'))
    assert {'role': 'hero', 'reason': 'the customer asked for no pictures'} in eng.core.site_art['skipped']
    assert len(t.bodies) == 2


def test_a_site_with_the_logo_kit_keeps_its_icons_and_the_share_scene_carries_the_real_lockup():
    from omni_prod.brand_logo import kit as K
    symbol = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><circle cx="50" cy="50" r="40" fill="#aa2200"/></svg>')
    kit_files = {'brand/logo-light.svg': symbol.encode(),
                 'brand/palette.json': json.dumps({'light': {'background': '#fdf6ec'}}).encode()}
    t = Transport(color='#103050')
    eng = engine(logo_kit_files=kit_files)
    install(eng, lambda: make_provider(t))
    rep = eng.core.site_art
    assert [i['role'] for i in rep['images']] == ['hero', 'share'] and rep['images'][1]['mark'] == 'kit lockup'
    page = PAGE.replace('</head>', f'<meta property="og:image" content="{SA.KIT_OG}"></head>')
    out = eng.core.repository_transform({'public/index.html': page})
    assert f'content="{SA.OG_PATH}"' in out['public/index.html'] and SA.KIT_OG not in out['public/index.html']
    assert not any(p.startswith(f'{SA.ART_DIR}/favicon') for p in out)        # the kit's own favicons stay
    assert K.OG_SIZE == SA.OG_SIZE


def test_a_game_is_not_a_site():
    t = Transport()
    eng = engine()
    SA.install(eng, request={'user_id': OWNER, 'prompt': PROMPT, 'build_contract': {'output_family': 'game'}}, prompt=PROMPT, build_id='b1',
               translate=lambda s: s, provider_factory=lambda: make_provider(t), env=ON, planner_spend=NO_PLANNER)
    assert t.bodies == [] and eng.core.generated_images == []


# ---- the share picture -----------------------------------------------------------------------------------------------------
def test_the_share_picture_is_the_scene_with_the_real_mark_in_the_centre():
    mark = Image.new('RGBA', (200, 100), (200, 0, 0, 255))
    data = SA.share_image(png('#0000ff', (640, 360)), mark, '#ffffff')
    im = Image.open(io.BytesIO(data))
    assert im.format == 'JPEG' and im.size == SA.OG_SIZE
    r, g, b = im.getpixel((600, 315))
    assert r > 150 and g < 80 and b < 80                                       # the mark, composited in code
    r, g, b = im.getpixel((10, 10))
    assert b > 150 and r < 80                                                  # the scene around it


# ---- every other account is main ------------------------------------------------------------------------------------------
class TestOtherAccountsAreMain:
    def test_a_customer_account_runs_nothing_and_builds_no_provider(self):
        built = []
        eng = engine()
        out = install(eng, lambda: built.append(1), user=CUSTOMER)
        assert out == PROMPT and built == [] and not hasattr(eng.core, 'site_art')
        assert eng.core.repository_transform is None and eng.core.generated_images == []

    def test_the_owner_with_the_flag_off_is_main(self):
        built = []
        eng = engine()
        out = install(eng, lambda: built.append(1), env={})
        assert out == PROMPT and built == [] and not hasattr(eng.core, 'site_art')

    def test_the_flag_is_owner_only_and_an_unknown_value_raises(self):
        assert SA.site_art_enabled(OWNER, ON) and not SA.site_art_enabled(CUSTOMER, ON) and not SA.site_art_enabled(OWNER, {})
        with pytest.raises(ValueError, match='OMNI_SITE_ART'):
            SA.site_art_mode({'OMNI_SITE_ART': 'everyone'})

    def test_the_worker_calls_site_art_only_behind_the_owner_gate(self):
        import inspect
        from omni_prod import worker_tasks
        src = inspect.getsource(worker_tasks.BuildGates.install)          # main 6a5c20dd moved the gates into BuildGates.install
        at = src.index('site_art.install(')
        assert "if _site_build and site_art.site_art_enabled(request.get('user_id')):" in src[at - 900:at]
        assert src.index('site_art.install(') < src.index('install_asset_plan(engine')          # before the asset plan places the hero
        job = inspect.getsource(worker_tasks._run_live_build_job)
        assert job.index("site_art_build_id = pictures_of") < job.index('BuildGates.install(')      # the build id reaches it, no id: no run


def test_a_brief_that_cannot_be_read_keeps_todays_result_and_asks_nothing(monkeypatch):
    t = Transport()
    eng = engine()

    def broken(prompt):
        raise ValueError('a malformed photo line')
    monkeypatch.setattr('omni_prod.photo_picker.picks_from_prompt', broken)
    out = install(eng, lambda: make_provider(t))
    assert out == PROMPT and t.bodies == [] and {f['role'] for f in eng.core.site_art['fallbacks']} == set(SA.ROLES)


# ---- the worker host turns it on for the owner (the coordinator, relaying the owner's order of 2026-12-20) ----------------------------
def test_the_worker_host_writes_the_flag_for_the_owner_only_and_an_off_reverts_it():
    import yaml
    from pathlib import Path
    from tests.test_write_env_dedicated_secrets import run, values
    code, out, dotenv = run()
    assert code == 0, out
    assert values(dotenv, 'OMNI_SITE_ART') == ['owner']
    env = {'OMNI_SITE_ART': values(dotenv, 'OMNI_SITE_ART')[0]}
    assert SA.site_art_enabled(OWNER, env) and not SA.site_art_enabled(CUSTOMER, env)
    code, out, dotenv = run(overrides='OMNI_SITE_ART=off')
    assert code == 0, out
    assert values(dotenv, 'OMNI_SITE_ART') == ['off']
    compose = yaml.safe_load((Path(__file__).resolve().parents[1] / 'infra/worker-host/docker-compose.yml').read_text(encoding='utf-8'))
    worker = compose['services']['worker']
    assert '.env' in (worker['env_file'] if isinstance(worker['env_file'], list) else [worker['env_file']])   # the worker reads what write-env wrote
    assert 'OMNI_SITE_ART' not in (worker.get('environment') or {})                                          # nothing in compose widens or overrides it


# ---- review of 52651b99 (the coordinator, 2026-12-20) -----------------------------------------------------------------------------
class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_a_requeued_attempt_with_a_different_translation_pays_nothing_and_keeps_the_pictures():
    store, journal = MemoryArtifactStore(), Durable()
    t = Transport()
    prompt = 'אתר למאפייה משפחתית בחיפה. טלפון 050-1234567.\n\n--- Approved project brief\nProduct kind: CONTENT-ONLY website\n'   # a Hebrew category: translated
    first = engine()
    SA.install(first, request={'user_id': OWNER, 'prompt': prompt}, prompt=prompt, build_id='b1', translate=lambda s: 'a family bakery',
               provider_factory=lambda: make_provider(t, store=store, journal=journal), env=ON, store=store, planner_spend=NO_PLANNER)
    assert len(t.bodies) == 3 and not first.core.site_art['fallbacks']
    second, asked = engine(), []                                   # attempt 2, a fresh provider; its translator would answer differently
    SA.install(second, request={'user_id': OWNER, 'prompt': prompt}, prompt=prompt, build_id='b1',
               translate=lambda s: asked.append(s) or 'an artisan bread shop',
               provider_factory=lambda: make_provider(t, store=store, journal=journal), env=ON, store=store, planner_spend=NO_PLANNER)
    assert len(t.bodies) == 3 and not second.core.site_art['fallbacks']
    assert [i['source'] for i in second.core.site_art['images']] == ['stored', 'stored', 'stored']
    assert second.core.site_art['cost']['quoted_usd'] == '0' and second.core.site_art['cost']['calls'] == 0
    assert second.core.generated_images[-1].sha256 == first.core.generated_images[-1].sha256
    assert asked == []                                             # the English line of attempt 1 was kept in the durable store


def test_a_picture_the_key_already_holds_is_used_even_when_the_request_changed():
    store, journal = MemoryArtifactStore(), Durable()
    t = Transport()
    p = make_provider(t, store=store, journal=journal)
    spend = {'quoted': SA.Decimal('0'), 'calls': 0}
    SA.ask(p, build_id='b1', role='hero', purpose='x', prompt='a bakery. ' + SA.NEGATIVE, ratio='16:9', spend=spend, note={})
    note = {}
    data, mime = SA.ask(make_provider(t, store=store, journal=journal), build_id='b1', role='hero', purpose='x',
                        prompt='a different line. ' + SA.NEGATIVE, ratio='16:9', spend=spend, note=note)
    assert len(t.bodies) == 1 and note['source'] == 'stored' and spend['calls'] == 1 and data


def test_a_slow_provider_is_stopped_by_the_step_budget():
    clock = Clock()
    t = Transport(clock=clock, seconds=100.0)
    eng = engine()
    install(eng, lambda: make_provider(t), clock=clock)
    rep = eng.core.site_art
    assert len(t.bodies) == 2 and [i['role'] for i in rep['images']] == ['hero', 'symbol']
    assert rep['fallbacks'] == [{'role': 'share', 'kept': SA.FALLBACK['share'], 'reason': f'the step used its {SA.STEP_BUDGET_SECONDS:.0f} s budget before this picture was asked'}]


def test_an_unpriced_quote_is_refused_before_any_request():
    from omni_prod.provider_contracts import UNPRICED_PREFIX

    class Unpriced:
        name = 'unpriced'
        submitted = 0

        def quote(self, req):
            return SimpleNamespace(pricing_version=UNPRICED_PREFIX + 'x', maximum_cost_usd='0')

        def submit(self, *a, **k):
            self.submitted += 1
    p, note = Unpriced(), {}
    with pytest.raises(SA.SiteArtError, match='carries no price'):
        SA.ask(p, build_id='b1', role='hero', purpose='x', prompt='p', ratio='1:1', spend={'quoted': SA.Decimal('0'), 'calls': 0}, note=note)
    assert p.submitted == 0 and note['quote'] == 'unknown'


def test_the_idempotency_key_is_the_build_and_the_role_only():
    seen = []
    p = make_provider(Transport())
    real = p.submit
    p.submit = lambda req, idempotency_key: seen.append(idempotency_key) or real(req, idempotency_key=idempotency_key)
    install(engine(), lambda: p)
    assert seen == ['b1:site-art:hero', 'b1:site-art:symbol', 'b1:site-art:share']


def test_a_photo_the_customer_placed_as_the_hero_gets_no_generated_hero():
    t = Transport()
    eng = engine(uploaded_images=[SimpleNamespace(place='hero', index=1), STORY_UPLOAD])
    install(eng, lambda: make_provider(t))
    assert {'role': 'hero', 'reason': 'the page already has a main picture'} in eng.core.site_art['skipped'] and len(t.bodies) == 2


def test_tags_the_page_already_has_are_never_added_twice():
    eng = engine()
    install(eng, lambda: make_provider(Transport()))
    page = PAGE.replace('</head>', '<link rel=icon href=a.png><link rel="apple-touch-icon" href="b.png">'
                                   '<meta name="og:image" content="c.png"></head>')
    out = eng.core.repository_transform({'public/index.html': page})['public/index.html']
    assert out.count('og:image') == 1 and out.count('apple-touch-icon') == 1 and 'site-art/favicon' not in out
    alt = PAGE.replace('</head>', '<link rel="alternate icon" href="a.ico"></head>')
    assert SA.present(alt) == {'icon'}


def test_the_plans_logo_icon_is_the_symbol_and_no_second_mark_is_asked():
    t = Transport()
    icon = SimpleNamespace(purpose='product icon', index=1, data=png('white', (128, 128), mark=True))
    eng = engine(generated_images=[icon])
    install(eng, lambda: make_provider(t))
    rep = eng.core.site_art
    assert len(t.bodies) == 2 and [i['role'] for i in rep['images']] == ['symbol', 'hero', 'share']
    assert rep['images'][0]['source'] == 'capability plan icon' and rep['images'][2]['mark'] == 'generated symbol'
    assert f'{SA.ART_DIR}/favicon-32.png' in eng.core.repository_transform.files


def test_item_pictures_alone_are_not_a_main_picture():
    from omni_prod.a4 import ITEM_PURPOSE
    t = Transport()
    eng = engine(generated_images=[SimpleNamespace(purpose=ITEM_PURPOSE, index=1)])
    install(eng, lambda: make_provider(t))
    assert [i['role'] for i in eng.core.site_art['images']] == ['hero', 'symbol', 'share']


def test_the_customers_raw_sentence_is_never_the_subject():
    assert SA.subject_of('Call Dana at 050-1234567, 12 Herzl St.') == SA.GENERIC_SUBJECT


def test_only_real_new_requests_are_counted_in_the_quote():
    t, store, journal = Transport(), MemoryArtifactStore(), Durable()
    a = engine()
    install(a, lambda: make_provider(t, store=store, journal=journal))
    assert a.core.site_art['cost'] == {**a.core.site_art['cost'], 'quoted_usd': '0.36', 'calls': 3}
    b = engine()
    install(b, lambda: make_provider(t, store=store, journal=journal))
    assert b.core.site_art['cost']['quoted_usd'] == '0' and b.core.site_art['cost']['calls'] == 0


def test_a_typo_in_the_flag_never_reaches_a_customer_build():
    bad = {'OMNI_SITE_ART': 'everyone'}
    assert SA.site_art_enabled(CUSTOMER, bad) is False
    with pytest.raises(ValueError, match='OMNI_SITE_ART'):
        SA.site_art_enabled(OWNER, bad)


# ---- re-review of f8b68d2f (the coordinator, 2026-12-20) ----------------------------------------------------------------------------
def test_pictures_already_paid_for_are_used_even_after_an_unknown_outcome_stops_the_step():
    # the reviewer's probe: attempt 1 pays for the symbol and the share (the page had its hero then); attempt 2 has no hero, and its hero
    # request ends with an unknown outcome. The stop holds NEW requests only: the stored symbol and share are still used, at no cost.
    t, store, journal = Transport(fail_on={3}), MemoryArtifactStore(), Durable()
    install(engine(generated_images=[SimpleNamespace(purpose='hero/brand visual', index=1)]), lambda: make_provider(t, store=store, journal=journal))
    assert len(t.bodies) == 2
    eng = engine()
    rep = stopped(eng, lambda: make_provider(t, store=store, journal=journal))
    assert len(t.bodies) == 3                                        # only the hero was asked again
    assert [(i['role'], i['source']) for i in rep['images']] == [('symbol', 'stored'), ('share', 'stored')]
    assert [f['role'] for f in rep['fallbacks']] == ['hero'] and SA.OG_PATH in eng.core.repository_transform.files


def test_pictures_already_paid_for_are_used_even_when_the_budget_is_spent():
    t, store, journal = Transport(), MemoryArtifactStore(), Durable()
    install(engine(generated_images=[SimpleNamespace(purpose='hero/brand visual', index=1)]), lambda: make_provider(t, store=store, journal=journal))

    class Racing(Clock):
        def __call__(self):                                          # every reading is 200 s later: the budget is spent at the first check
            self.now += 200.0
            return self.now
    eng = engine()
    rep = stopped(eng, lambda: make_provider(t, store=store, journal=journal), clock=Racing())
    assert len(t.bodies) == 2 and [i['role'] for i in rep['images']] == ['symbol', 'share']
    assert rep['fallbacks'][0]['role'] == 'hero' and 'budget' in rep['fallbacks'][0]['reason']


BRIEFS = {'yoga studio': 'a website for our yoga studio with morning classes. phone 050-1234567',
          'dental clinic': 'a website for a dental clinic with three dentists. phone 050-1234567',
          'invoicing software': 'a website for a saas tool that sends invoices for small businesses. phone 050-1234567',
          'flower shop': 'a website for a flower shop with same day delivery. phone 050-1234567',
          'consulting firm': 'a website for our consulting practice. phone 050-1234567'}


@pytest.mark.parametrize('kind', sorted(BRIEFS))
def test_an_ordinary_brief_with_no_catalogue_category_gets_its_business_type(kind):
    from omni_prod.capability_planner import business_subject
    brief = BRIEFS[kind]
    assert business_subject(brief) is None                           # the catalogue names nothing: before, "a welcoming local business"
    t, eng = Transport(), engine()
    install(eng, lambda: make_provider(t), prompt=brief, classify=lambda text: kind.title() + '.')
    assert eng.core.site_art['subject'] == 'type' and not eng.core.site_art['fallbacks']
    assert all(kind in json.dumps(b) for b in t.bodies) and len(t.bodies) == 3


def test_a_business_type_that_carries_the_customers_name_is_refused_and_the_scene_pictures_fall_back():
    brief = 'A website for Zorblax Consulting, a management consultancy. Phone 050-1234567.'
    for answer in ('Zorblax consulting', 'zorblax'):                 # a name outside the closed vocabulary: refused, never guessed
        t, eng = Transport(), engine()
        install(eng, lambda: make_provider(t), prompt=brief, classify=lambda text, a=answer: a)
        rep = eng.core.site_art
        assert rep['subject'] == 'generic' and t.bodies == []          # nothing is asked: no hero, no share, no symbol of a generic business
        assert [(f['role'], f['reason']) for f in rep['fallbacks']] == [('hero', SA.NO_TYPE), ('symbol', SA.NO_TYPE), ('share', SA.NO_TYPE)]


@pytest.mark.parametrize('answer', ['Yoga studio 24/7', 'a b c d e f g', '', None, 'סטודיו ליוגה', 'yoga studio and pilates studio and gym'])
def test_a_business_type_that_is_not_a_few_plain_words_is_refused(answer):
    assert SA.valid_type(answer, BRIEFS['yoga studio']) is None


def test_a_classifier_that_fails_is_a_named_fallback_not_a_failed_build():
    def broken(text):
        raise RuntimeError('model down')
    t, eng = Transport(), engine()
    out = install(eng, lambda: make_provider(t), prompt=BRIEFS['flower shop'], classify=broken)
    assert out == BRIEFS['flower shop'] + '\n\n' + SA.OWNER_RULE and [f['role'] for f in eng.core.site_art['fallbacks']] == ['hero', 'symbol', 'share'] and t.bodies == []


def test_only_requests_actually_sent_are_counted():
    eng = engine()
    stopped(eng, lambda: make_provider(Transport(), env={**ENV, 'OMNI_ZERO_COST_MODE': '1'}))   # the kill switch refuses before sending
    assert eng.core.site_art['cost']['calls'] == 0 and eng.core.site_art['cost']['quoted_usd'] == '0'


def test_the_worker_gives_site_art_the_durable_store_and_the_classifier():
    import inspect
    from omni_prod import worker_tasks
    src = inspect.getsource(worker_tasks.BuildGates.install)
    call = src[src.index('site_art.install('):]
    call = call[:call.index('# A4 (the owner')]
    assert "store=getattr(workspace, 'storage', None)," in call
    assert 'classify=site_art.gateway_classifier(gateway))' in call


# ---- fourth review (7e9a77ff, the coordinator, 2026-12-20) ---------------------------------------------------------------------------
class WriteFailsAfterPayment(MemoryArtifactStore):
    """A store whose result write fails AFTER the provider answered (the request was sent and paid): the reviewer's probe p9."""
    def put_bytes(self, key, data, *a, **k):
        if key.endswith('/manifest.json'):
            raise RuntimeError('the store refused the write')
        return super().put_bytes(key, data, *a, **k)


def test_a_request_paid_and_then_failed_on_a_write_stays_counted_and_the_cap_holds():
    t = Transport()
    p = make_provider(t, env={**ENV, 'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': '0.12'}, store=WriteFailsAfterPayment())
    spend = {'quoted': SA.Decimal('0'), 'calls': 0, 'earlier': SA.Decimal('2.70')}      # pictures of an earlier attempt, counted at the picture cap
    for role in ('hero', 'symbol'):
        with pytest.raises(RuntimeError, match='refused the write'):
            SA.ask(p, build_id='b1', role=role, purpose='x', prompt='a bakery. ' + SA.NEGATIVE, ratio='1:1', spend=spend, note={})
    assert len(t.bodies) == 2 and spend['calls'] == 2 and spend['quoted'] == SA.Decimal('0.24')   # sent, paid, failed after: counted
    with pytest.raises(SA.SiteArtError, match='3.00 USD cap'):                                     # the third (2.70 + 0.24 + 0.12 = 3.06) is refused
        SA.ask(p, build_id='b1', role='share', purpose='x', prompt='a bakery. ' + SA.NEGATIVE, ratio='1:1', spend=spend, note={})
    assert len(t.bodies) == 2


def test_an_unknown_outcome_stays_counted():
    eng = engine()
    stopped(eng, lambda: make_provider(Transport(fail_on={1})))
    assert eng.core.site_art['cost']['calls'] == 1 and eng.core.site_art['cost']['quoted_usd'] == '0.12'


@pytest.mark.parametrize('make, refused', [
    (lambda: __import__('omni_prod.model_policy', fromlist=['x']).ModelPolicyViolation('off'), True),
    (lambda: __import__('omni_prod.providers.image_provider', fromlist=['x']).ProviderRateLimited('slow', retry_after_seconds=1), True),
    (lambda: __import__('omni_prod.providers.image_provider', fromlist=['x']).AmbiguousSubmission('?'), False),
    (lambda: __import__('omni_prod.capability_executor', fromlist=['x']).CapabilityProviderFailure('no'), True),
    (lambda: ValueError('Image idempotency key reused for a different request'), True),
    (lambda: __import__('omni_prod.capability_executor', fromlist=['x']).CapabilityOutcomeUnknown('?'), False),
    (lambda: RuntimeError('the store refused the write'), False),
    (lambda: ValueError('something else'), False)],
    ids=['kill-switch', 'rate-limit', 'ambiguous', 'definite-failure', 'key-reused', 'unknown-outcome', 'write-after-payment', 'other-value-error'])
def test_only_a_closed_list_of_refusals_gives_the_count_back(make, refused):
    assert SA.refused_before_sending(make()) is refused


class ReadFails(MemoryArtifactStore):
    def get_bytes(self, key, *a, **k):
        raise ConnectionError('the store is down')


def test_a_store_that_cannot_be_read_is_a_named_fallback_and_the_owner_build_stops():
    t, eng = Transport(), engine()
    rep = stopped(eng, lambda: make_provider(t, store=ReadFails()))    # (the owner's build stops: the hero could not be made)
    assert t.bodies == []
    assert [f['role'] for f in rep['fallbacks']] == ['hero', 'symbol', 'share']
    assert all('the stored picture could not be read: ConnectionError' in f['reason'] for f in rep['fallbacks'])


@pytest.mark.parametrize('answer', ['zorblax consulting', 'dana cohen yoga studio', 'shanti yoga'])
def test_a_name_in_lower_case_or_transliterated_never_passes_as_a_type(answer):
    assert SA.valid_type(answer, BRIEFS['yoga studio']) is None


def test_the_closed_vocabulary_takes_the_ordinary_types():
    for kind in BRIEFS:
        assert SA.valid_type(kind, 'a brief with no names') == kind


# ---- fifth review (24a97cd2, the coordinator, 2026-12-20): the cap is per BUILD ---------------------------------------------------------
def test_p13_roles_times_price_over_the_build_cap_asks_nothing(monkeypatch):
    monkeypatch.setattr(SA, 'MAX_BUILD_USD', SA.Decimal('0.50'))           # three roles at 0.19 are 0.57: over a build cap of 0.50
    t, eng = Transport(), engine()
    rep = stopped(eng, lambda: make_provider(t, env={**ENV, 'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': '0.19'}))
    assert t.bodies == [] and [f['role'] for f in rep['fallbacks']] == ['hero', 'symbol', 'share']
    assert all(f['reason'].startswith('price x roles exceeds the build cap') for f in rep['fallbacks'])


def test_the_pictures_of_earlier_attempts_count_in_the_build_total():
    t, store, journal = Transport(), MemoryArtifactStore(), Durable()
    install(engine(generated_images=[SimpleNamespace(purpose='hero/brand visual', index=1)]), lambda: make_provider(t, store=store, journal=journal))
    eng = engine()
    install(eng, lambda: make_provider(t, store=store, journal=journal))
    cost = eng.core.site_art['cost']
    assert cost['quoted_usd'] == '0.12' and cost['calls'] == 1          # this attempt: the hero only
    assert cost['build_upper_bound_usd'] == '0.82'                      # the build: the symbol and the share of attempt 1 at the 0.35 cap, + 0.12


def test_a_request_an_earlier_attempt_may_have_paid_counts_and_is_never_sent_again():
    t, store, journal = Transport(), MemoryArtifactStore(), Durable()
    p = make_provider(t, store=store, journal=journal)
    journal.begin('b1:site-art:hero:0', provider=p.name)                   # attempt 1 sent the hero and nothing came back
    eng = engine()
    rep = stopped(eng, lambda: p)
    assert t.bodies == []                                               # the hero is never sent again, and nothing else is asked (the build stops with it)
    assert [f['role'] for f in rep['fallbacks']] == ['hero', 'symbol', 'share'] and 'AmbiguousSubmission' in rep['fallbacks'][0]['reason']
    assert rep['cost']['build_upper_bound_usd'] == '0.35'               # the hero attempt 1 may have paid, at the 0.35 cap, counted once


def test_one_paid_request_per_role_even_when_the_first_attempt_could_not_save_its_result():
    class FailsOnce(MemoryArtifactStore):
        failed = False

        def put_bytes(self, key, data, *a, **k):
            if key.endswith('/manifest.json') and not FailsOnce.failed:
                FailsOnce.failed = True
                raise RuntimeError('the store refused the write')
            return super().put_bytes(key, data, *a, **k)
    t, store, journal = Transport(), FailsOnce(), Durable()
    stopped(engine(), lambda: make_provider(t, store=store, journal=journal))   # the hero was paid; its manifest could not be saved: the build stops
    first = len(t.bodies)
    assert first == 1
    install(engine(), lambda: make_provider(t, store=store, journal=journal))
    assert len(t.bodies) == first + 2                                   # the hero's result was saved before the manifest: reused, not paid again (symbol and share are new)


def test_a_classification_that_raises_keeps_the_request_counted(monkeypatch):
    def broken(exc):
        raise TypeError('classification failed')
    monkeypatch.setattr(SA, 'refused_before_sending', broken)
    t, eng = Transport(fail_on={1}), engine()                          # the hero ends with an unknown outcome, and its classification raises
    rep = stopped(eng, lambda: make_provider(t))
    assert rep['cost']['calls'] == 1 and len(t.bodies) == 1            # counted, and the step still stops (p14): the original error is kept
    assert all('unknown outcome' in f['reason'] for f in rep['fallbacks'][1:])


@pytest.mark.parametrize('kind', ['car wash', 'web design agency', 'bike shop', 'kids clothing store', 'car dealership', 'bookstore',
                                  'crm software', 'escape room', 'sushi restaurant', 'pet grooming', 'music teacher', 'event venue',
                                  'cosmetic clinic'])
def test_ordinary_business_types_are_in_the_vocabulary(kind):
    assert SA.valid_type(kind, 'a brief') == kind


def test_a_common_noun_in_the_customers_own_name_is_allowed():
    assert SA.valid_type('bakery', 'A website for Bakery Cohen in Haifa.') == 'bakery'
    assert SA.valid_type('spa', 'A website for Golden Spa.') == 'spa'


# ---- fifth independent review (383b5ce7, the coordinator, 2026-12-20): the cap per build, by construction --------------------------------
def test_the_build_cap_is_a_running_total_not_a_product():
    # the owner, 2026-12-21: 3.00 USD a build, 0.35 a picture, up to 40 pictures (the owner, 2026-12-22). 40 x 0.35 is 14, 30 x 0.35 was 10.5, so the cap cannot rest on a product any more
    assert SA.MAX_BUILD_USD == SA.Decimal('3.00') and SA.MAX_IMAGE_USD == SA.Decimal('0.35') and SA.MAX_SITE_IMAGES == 40
    assert SA.MAX_SITE_IMAGES * SA.MAX_IMAGE_USD > SA.MAX_BUILD_USD
    D = SA.Decimal
    assert SA.build_cap_allows(D('2.60'), D('0.05'), D('0.35')) and not SA.build_cap_allows(D('2.60'), D('0.06'), D('0.35'))
    assert SA.build_cap_allows(D('0'), D('0'), D('3.00')) and not SA.build_cap_allows(D('0'), D('0'), D('3.01'))


def test_the_build_stops_at_the_request_that_would_cross_the_cap_whatever_the_picture_count(monkeypatch):
    monkeypatch.setattr(SA, 'MAX_BUILD_USD', SA.Decimal('0.30'))           # a cap of 0.30 and a price of 0.12: two pictures fit, the third is refused
    t = Transport()
    p = make_provider(t)
    spend = {'quoted': SA.Decimal('0'), 'calls': 0, 'earlier': SA.Decimal('0')}
    for role in ('hero', 'symbol'):
        SA.ask(p, build_id='b1', role=role, purpose='x', prompt='a bakery. ' + SA.NEGATIVE, ratio='1:1', spend=spend, note={})
    with pytest.raises(SA.SiteArtError, match='0.30 USD cap'):
        SA.ask(p, build_id='b1', role='share', purpose='x', prompt='a bakery. ' + SA.NEGATIVE, ratio='1:1', spend=spend, note={})
    assert len(t.bodies) == 2 and spend['quoted'] == SA.Decimal('0.24')


def _paid(t, price):
    return len(t.bodies) * SA.Decimal(price)


def test_p16_the_roles_wanted_change_between_attempts_and_the_build_never_pays_over_the_cap():
    # attempt 1 wants the symbol and the share (the page has its hero); attempt 2 wants the hero and the share (the plan made the icon)
    store, journal, price = MemoryArtifactStore(), Durable(), '0.20'
    t1, t2 = Transport(), Transport()
    env = {**ENV, 'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': price}
    install(engine(generated_images=[SimpleNamespace(purpose='hero/brand visual', index=1)]), lambda: make_provider(t1, env=env, store=store, journal=journal))
    icon = SimpleNamespace(purpose='product icon', index=1, data=png('white', (128, 128), mark=True))
    install(engine(generated_images=[icon]), lambda: make_provider(t2, env=env, store=store, journal=journal))   # 0.20 is under the 0.35 picture cap: the hero is made
    assert _paid(t1, price) + _paid(t2, price) <= SA.MAX_BUILD_USD


def test_p17_the_price_drops_between_attempts_and_the_build_never_pays_over_the_cap():
    store, journal = MemoryArtifactStore(), Durable()
    t1, t2 = Transport(), Transport()
    install(engine(generated_images=[SimpleNamespace(purpose='hero/brand visual', index=1)]),
            lambda: make_provider(t1, env={**ENV, 'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': '0.20'}, store=store, journal=journal))
    install(engine(), lambda: make_provider(t2, env={**ENV, 'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': '0.12'}, store=store, journal=journal))
    assert _paid(t1, '0.20') + _paid(t2, '0.12') <= SA.MAX_BUILD_USD
    assert len(t2.bodies) == 1                                          # the symbol and the share are stored (paid by attempt 1): only the hero is asked


def test_a_journal_row_alone_counts_as_already_spent():
    store, journal = MemoryArtifactStore(), Durable()
    p = make_provider(Transport(), store=store, journal=journal)
    assert SA.already_spent(p, 'b1:site-art:symbol') is False
    journal.begin('b1:site-art:symbol:0', provider=p.name)              # sent, nothing stored: it may have been charged
    assert SA.already_spent(p, 'b1:site-art:symbol') is True



# ---- round 6 (3e4da529): the build total in the evidence is an upper bound over EVERY role an earlier attempt paid ------------------------
def test_p16_at_the_picture_cap_the_real_path_pays_three_pictures_once_and_the_evidence_says_so():
    store, journal, price = MemoryArtifactStore(), Durable(), '0.35'
    env = {**ENV, 'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': price}
    t1, t2 = Transport(), Transport()
    install(engine(generated_images=[SimpleNamespace(purpose='hero/brand visual', index=1)]), lambda: make_provider(t1, env=env, store=store, journal=journal))
    assert len(t1.bodies) == 2                                           # attempt 1 really pays for the symbol and the share
    icon = SimpleNamespace(purpose='product icon', index=1, data=png('white', (128, 128), mark=True))
    eng = engine(generated_images=[icon])                                # attempt 2 wants the hero and the share, not the symbol
    install(eng, lambda: make_provider(t2, env=env, store=store, journal=journal))
    paid = _paid(t1, price) + _paid(t2, price)
    assert len(t2.bodies) == 1 and paid == SA.Decimal('1.05') <= SA.MAX_BUILD_USD
    reported = SA.Decimal(eng.core.site_art['cost']['build_upper_bound_usd'])
    assert reported >= paid                                              # an upper bound: never less than what was paid (the symbol counts too)


# ---- the story role (PR1 of the site-visuals plan, owner 2026-12-21: Google draws the story section's picture) ----------------------
def test_story_an_empty_story_section_gets_a_google_picture_placed_in_the_story_section_not_the_hero():
    t, eng = Transport(), engine(story_open=True)
    out = install(eng, lambda: make_provider(t))
    rep = eng.core.site_art
    assert len(t.bodies) == 4 and not rep['failed'] and not rep['fallbacks']
    assert [i['role'] for i in rep['images']] == ['hero', 'symbol', 'share', 'story']
    story = [i for i in eng.core.generated_images if i.requirement_id == SA.STORY_REQUIREMENT]
    assert len(story) == 1 and story[0].purpose == a4.STORY_PURPOSE and story[0].marker in out
    slots = a4.plan((), eng.core.generated_images)
    hero = [i for i in eng.core.generated_images if i.requirement_id == SA.HERO_REQUIREMENT]
    logo = [i for i in eng.core.generated_images if i.requirement_id == 'site-art-header-logo']
    assert {s['marker']: s['place'] for s in slots} == {hero[0].marker: 'hero', story[0].marker: 'story', logo[0].marker: 'icon'}
    assert t.bodies[-1]['generationConfig']['imageConfig']['aspectRatio'] == '4:3'
    placed, problems = Fx._images(slots, eng.core.generated_images)
    assert not problems and set(placed) == {'hero', 'story', 'icon'}       # the section library renders every slot: the header logo too (2026-12-25)


def test_story_the_section_library_shows_the_story_picture_beside_the_about_text():
    eng = engine(story_open=True)
    install(eng, lambda: make_provider(Transport()))
    placed, _ = Fx._images(a4.plan((), eng.core.generated_images), eng.core.generated_images)
    from omni_prod import section_library as L
    html = L.about({'about': {'title': 'ab', 'paragraphs': ['p'], 'image': placed['story']}, 'name': 'n'}, '', [])
    assert placed['story']['src'] in html and 'about-photo' in html


def test_story_a_story_picture_is_never_taken_for_the_main_picture():
    eng = engine(story_open=True, generated_images=[SimpleNamespace(purpose=a4.STORY_PURPOSE, index=1)])
    needs = SA.needs_for(eng.core, prompt=PROMPT)
    assert needs.hero is True and needs.story is True                     # only a real main picture stops the hero


@pytest.mark.parametrize('core, reason', [
    ({'uploaded_images': [STORY_UPLOAD]}, 'the story section already has a picture'),
])
def test_story_a_picture_the_customer_placed_in_the_story_gets_no_second_one(core, reason):
    t, eng = Transport(), engine(**core)
    install(eng, lambda: make_provider(t))
    assert {'role': 'story', 'reason': reason} in eng.core.site_art['skipped'] and len(t.bodies) == 3


def test_story_an_unsplash_photo_the_customer_chose_for_the_story_gets_no_second_one():
    """The brief's line "Unsplash photo story: {...}" is the customer's choice for the story section: no Google picture is asked for it."""
    import json
    photo = {'id': 'p1', 'src': 'https://images.unsplash.com/photo-1?w=1200', 'alt': 'bread', 'width': 1200, 'height': 800, 'photographer': 'Dana',
             'photographer_url': 'https://unsplash.com/@dana', 'photo_url': 'https://unsplash.com/photos/p1'}
    brief = PROMPT + '\n--- Approved project brief (binding; fingerprint ' + 'a' * 16 + ') ---\nUnsplash photo story: ' + json.dumps(photo)
    t, eng = Transport(), engine(story_open=True)
    install(eng, lambda: make_provider(t), prompt=brief)
    assert {'role': 'story', 'reason': 'the story section already has a picture'} in eng.core.site_art['skipped'] and len(t.bodies) == 3
    assert [i['role'] for i in eng.core.site_art['images']] == ['hero', 'symbol', 'share']


def test_story_the_story_picture_asks_for_the_story_scene_and_is_checked_for_the_story_place(monkeypatch):
    places = []
    real = SA.checked
    monkeypatch.setattr(SA, 'checked', lambda data, mime, *, role, place: (places.append((role, place)), real(data, mime, role=role, place=place))[1])
    t, eng = Transport(), engine(story_open=True)
    install(eng, lambda: make_provider(t))
    assert ('story', 'story') in places
    texts = [part['text'] for body in t.bodies for c in body['contents'] for part in c['parts'] if 'text' in part]
    assert any('"our story" section' in x for x in texts)


def test_story_a_customer_who_asked_for_no_pictures_gets_none():
    t, eng = Transport(), engine(story_open=True)
    install(eng, lambda: make_provider(t), prompt=PROMPT.replace('Phone', 'No pictures please. Phone'))
    assert {'role': 'story', 'reason': 'the customer asked for no pictures'} in eng.core.site_art['skipped']
    assert [i['role'] for i in eng.core.site_art['images']] == ['symbol', 'share']          # as on main: no story, no hero


def test_story_a_failed_story_picture_is_a_named_fallback_and_the_other_pictures_stay(monkeypatch):
    import omni_prod.game_kit.art as ART
    real, calls = ART.check_image, []

    def last_fails(role, data, mime):
        calls.append(role)
        return 'refused for the test' if len(calls) == 4 else real(role, data, mime)     # the story is the fourth picture asked
    monkeypatch.setattr(ART, 'check_image', last_fails)
    t, eng = Transport(), engine(story_open=True)
    install(eng, lambda: make_provider(t))
    rep = eng.core.site_art
    assert [f['role'] for f in rep['fallbacks']] == ['story'] and rep['fallbacks'][0]['kept'] == SA.FALLBACK['story']
    assert [i['role'] for i in rep['images']] == ['hero', 'symbol', 'share']
    assert all(i.requirement_id != SA.STORY_REQUIREMENT for i in eng.core.generated_images)


def test_story_another_account_with_an_empty_story_asks_nothing():
    built, eng = [], engine(story_open=True)
    out = install(eng, lambda: built.append(1), user=CUSTOMER)
    assert out == PROMPT and built == [] and eng.core.generated_images == [] and not hasattr(eng.core, 'site_art')


def test_story_the_story_is_the_last_of_the_roles():
    assert SA.ROLES[-1] == 'story' and SA.MAX_SITE_IMAGES >= len(SA.ROLES)


def test_story_a_site_whose_only_missing_picture_is_the_story_still_gets_a_provider():
    """The provider was built only when the hero, the symbol or the share scene was wanted: a site with an uploaded hero and an uploaded logo
    asked for 0 requests, with a misleading reason (\"price or earlier spend could not be read: ... 'quote'\"). That state exists only inside this PR: main has no story role."""
    hero = SimpleNamespace(place='hero', index=91, marker='148ai-asset://upload/hero', data=b'')
    prompt = PROMPT + '\n148ai-asset://logo'
    eng = engine(story_open=True, uploaded_images=[hero])
    install(eng, lambda: make_provider(Transport()), prompt=prompt)
    assert [i['role'] for i in eng.core.site_art['images']] == ['story'] and not eng.core.site_art['failed']


# ---- PR2 (owner 2026-12-21: no picture is drawn in code): the hero fails loudly, one retry that pays once, no line-art, an explicit prompt rule ----
def test_pr2_a_hero_that_could_not_be_made_stops_the_build_with_a_named_code_and_the_other_pictures_stay_stored():
    from omni_prod.capability_executor import CapabilityProviderFailure
    from omni_prod.worker_tasks import failure_code
    t, store, journal, eng = Transport(), MemoryArtifactStore(), Durable(), engine()
    with pytest.raises(SA.SiteArtHeroFailed, match='the hero picture of the site could not be made') as caught:
        install_strict(eng, lambda: None)                                   # no provider configured, the flag on
    assert isinstance(caught.value, CapabilityProviderFailure) and failure_code(caught.value) == 'capability_gate_failed'
    assert eng.core.site_art['hero_failed'] and [f['role'] for f in eng.core.site_art['fallbacks']][0] == 'hero'


def test_pr2_a_site_with_a_hero_does_not_raise_and_the_prompt_carries_the_owner_rule():
    out = install_strict(engine(), lambda: make_provider(Transport()))
    assert out.endswith(SA.OWNER_RULE) and 'inline SVG' in SA.OWNER_RULE and 'UI icons, glyphs, badges and text stay in code' in SA.OWNER_RULE


def _fail_first_hero_with(p, exc_factory):
    real, seen = p.submit, []

    def submit(req, idempotency_key):
        seen.append(idempotency_key)
        if len(seen) == 1:
            raise exc_factory()
        return real(req, idempotency_key=idempotency_key)
    p.submit = submit
    return seen


def test_pr2_a_hero_the_provider_definitely_failed_is_asked_once_more_with_the_same_key_and_paid_once():
    from omni_prod.capability_executor import CapabilityProviderFailure
    t, eng = Transport(), engine()
    p = make_provider(t)
    seen = _fail_first_hero_with(p, lambda: CapabilityProviderFailure('the provider refused the request before it was sent'))
    install_strict(eng, lambda: p)
    rep = eng.core.site_art
    assert seen[:2] == ['b1:site-art:hero', 'b1:site-art:hero'] and not rep['fallbacks']
    assert [i['role'] for i in rep['images']][0] == 'hero' and rep['images'][0].get('retried') == 1
    assert rep['cost']['calls'] == 3 and rep['cost']['quoted_usd'] == '0.36'      # the failed try was given back: three pictures counted, not four


def test_pr2_a_hero_whose_outcome_is_unknown_is_never_asked_again_and_the_build_stops():
    from omni_prod.capability_executor import CapabilityOutcomeUnknown
    t, eng = Transport(), engine()
    p = make_provider(t)
    seen = _fail_first_hero_with(p, lambda: CapabilityOutcomeUnknown('lost response'))
    with pytest.raises(SA.SiteArtHeroFailed):
        install_strict(eng, lambda: p)
    assert seen == ['b1:site-art:hero']                                    # one request: a second would pay twice for what may have been drawn


def test_pr2_only_the_hero_is_retried():
    from omni_prod.capability_executor import CapabilityProviderFailure
    t, eng = Transport(), engine()
    p = make_provider(t)
    real, seen = p.submit, []

    def submit(req, idempotency_key):
        seen.append(idempotency_key)
        if idempotency_key.endswith(':symbol'):
            raise CapabilityProviderFailure('the provider refused the request before it was sent')
        return real(req, idempotency_key=idempotency_key)
    p.submit = submit
    install_strict(eng, lambda: p)
    assert seen.count('b1:site-art:symbol') == 1 and [f['role'] for f in eng.core.site_art['fallbacks']] == ['symbol']


def test_pr2_the_hero_of_a_business_no_type_could_name_is_not_a_failure():
    def none(text):
        return ''
    out = install_strict(engine(), lambda: make_provider(Transport()), prompt=BRIEFS['flower shop'], classify=none)
    assert out.endswith(SA.OWNER_RULE)                                     # the hero was never asked (NO_TYPE), so nothing failed


def test_pr2_the_owners_library_hero_has_no_line_art_and_every_other_site_keeps_its_drawing():
    from omni_prod import section_library as L
    from omni_prod.site_content import agents as AG
    owner = SimpleNamespace(no_line_art=True, hero_art='columns')
    other = SimpleNamespace(no_line_art=False, hero_art='columns')
    legacy = SimpleNamespace(hero_art=None)                                 # a route object without the field at all
    assert AG.hero_art_of(owner) == 'none' and AG.hero_art_of(other) == 'columns' and AG.hero_art_of(legacy) is None
    content = {'hero': {'title': 't', 'lead': 'l', 'cta': 'c', 'panel_figure': '12', 'art': AG.hero_art_of(owner)}, 'phone': '050-1234567', 'name': 'n'}
    assert 'panel-art' not in L.hero(content, 'warm', 'warm')
    content['hero']['art'] = AG.hero_art_of(other)
    assert 'panel-art' in L.hero(content, 'warm', 'warm')


def test_pr2_the_renderer_asks_hero_art_of_the_route_in_all_three_places():
    import pathlib
    src = pathlib.Path(__file__).resolve().parent.parent.joinpath('omni_prod', 'site_content', 'agents.py').read_text(encoding='utf-8')
    assert src.count('hero_art=hero_art_of(route)') == 3 and "getattr(route, 'hero_art', None)" in src.split('def hero_art_of')[1].split('\n\n')[0]
    assert src.count("hero_art=getattr(route, 'hero_art', None)") == 0


def test_pr2_the_hero_is_asked_exactly_twice_and_then_the_build_stops_with_no_other_picture_asked():
    # the retry is bounded (HERO_RETRIES = 1): a hero the provider always refuses before sending is requested twice, never more, and the symbol,
    # the share and the story are not requested at all (the review of #887: they were, and were paid for, for a build that stopped)
    from omni_prod.capability_executor import CapabilityProviderFailure
    t, eng = Transport(), engine(story_open=True)
    p = make_provider(t)
    seen = []

    def submit(req, idempotency_key):
        seen.append(idempotency_key)
        raise CapabilityProviderFailure('the provider refused the request before it was sent')
    p.submit = submit
    rep = stopped(eng, lambda: p)
    assert SA.HERO_RETRIES == 1 and seen == ['b1:site-art:hero', 'b1:site-art:hero'] and t.bodies == []
    assert [f['role'] for f in rep['fallbacks']] == ['hero', 'symbol', 'share', 'story']
    assert all('the build stops with it' in f['reason'] for f in rep['fallbacks'][1:]) and rep['cost']['calls'] == 0   # both tries were given back


def test_pr2_a_hero_with_no_picture_twice_pays_for_no_other_role():
    # the reviewer's probe P1, on the real provider over a transport that answers NO_IMAGE: the hero is requested, and no other role follows it
    class NoImage(Transport):
        def __call__(self, req, **kwargs):
            self.bodies.append(json.loads(req.data))
            return io.BytesIO(json.dumps({'candidates': [{'finishReason': 'NO_IMAGE', 'content': {'parts': []}}]}).encode())
    t, eng = NoImage(), engine(story_open=True)
    rep = stopped(eng, lambda: make_provider(t))
    sent = [b['generationConfig']['imageConfig']['aspectRatio'] for b in t.bodies]
    assert sent and set(sent) == {'16:9'} and len(t.bodies) <= 2          # only the hero (16:9) is ever requested: the symbol is 1:1, the story 4:3
    assert eng.core.site_art['images'] == [] and rep['hero_failed'] and eng.core.generated_images == []
    assert rep['cost']['calls'] <= 2 and Decimal(rep['cost']['quoted_usd']) <= Decimal('0.24')           # never the 0.36 of three more pictures


def test_pr2_the_route_decision_turns_the_line_art_off_for_the_owner_account_with_the_flag_on_and_for_nobody_else():
    import os
    from unittest import mock
    from omni_prod import site_content
    from omni_prod.autonomous_agents import ArchitectAgent, GeneratorAgent, RepairAgent
    from omni_prod.autonomous_core import AutonomousProductEngine
    from tests.test_site_content_engine import PROMPT as SITE_PROMPT, ScriptedGateway

    def decided(account, **env):
        gw = ScriptedGateway()
        eng = AutonomousProductEngine(architect=ArchitectAgent(gw), generator=GeneratorAgent(gw), repairer=RepairAgent(gw),
                                      executor=SimpleNamespace(execute=lambda **k: None), max_repair_rounds=3, repair_ceiling=3)
        with mock.patch.dict(os.environ, {'OMNI_SITE_LIBRARY': 'on', **env}):
            route = site_content.install(eng, prompt=SITE_PROMPT, gateway=gw, request={'user_id': account}, year='2026')
        assert route.route == 'section_library', route.reason
        return route
    owner_on, owner_off = decided(OWNER, OMNI_SITE_ART='owner'), decided(OWNER, OMNI_SITE_ART='off')
    customer = decided('usr_someone_else', OMNI_SITE_ART='owner')
    assert owner_on.no_line_art is True and owner_off.no_line_art is False and customer.no_line_art is False
    assert owner_on.to_dict().get('no_line_art') is True and 'no_line_art' not in customer.to_dict()


def test_pr2_a_build_the_hero_stopped_records_which_pictures_it_paid_for_in_its_evidence():
    # law 6 (the review of #887): the worker's failure path wrote site_route but not site_art, so a stopped build left only an error_message
    import pathlib
    import re
    from omni_prod import worker_tasks as W
    assert W._site_art_evidence(None) is None and W._site_art_evidence(SimpleNamespace(core=SimpleNamespace())) is None
    t, eng = Transport(), engine()
    with pytest.raises(SA.SiteArtHeroFailed):
        install_strict(eng, lambda: None)
    evidence = W._site_art_evidence(eng)
    assert evidence['hero_failed'] and evidence['fallbacks'][0]['role'] == 'hero' and evidence['cost']['calls'] == 0
    json.dumps(evidence)                                                   # it is stored as JSON
    src = pathlib.Path(__file__).resolve().parent.parent.joinpath('omni_prod', 'worker_tasks.py').read_text(encoding='utf-8')
    assert len(re.findall(r"'site_art': _site_art_evidence\(engine\)", src)) == 1       # the failure path


def test_pr2_a_hero_refused_before_sending_then_sent_and_refused_by_check_image_is_reported_charged(monkeypatch):
    # the review of dbdf2692 (its P6): the first try was given back (sent False) and the retry was sent and counted, but the report kept sent False
    from omni_prod.capability_executor import CapabilityProviderFailure
    import omni_prod.game_kit.art as ART
    monkeypatch.setattr(ART, 'check_image', lambda role, data, mime: 'refused for the test')
    t, eng = Transport(), engine()
    p = make_provider(t)
    _fail_first_hero_with(p, lambda: CapabilityProviderFailure('the provider refused the request before it was sent'))
    rep = stopped(eng, lambda: p)
    assert rep['cost']['calls'] == 1 and rep['cost']['quoted_usd'] == '0.12' and len(t.bodies) == 1
    assert rep['failed'][0]['role'] == 'hero' and rep['failed'][0].get('charged') is True


def test_pr2_a_hero_refused_before_sending_then_made_is_not_reported_as_not_sent():
    # the review of dbdf2692 (its P2): the picture came back on the second try, yet its note said sent False with retried 1
    from omni_prod.capability_executor import CapabilityProviderFailure
    t, eng = Transport(), engine()
    p = make_provider(t)
    _fail_first_hero_with(p, lambda: CapabilityProviderFailure('the provider refused the request before it was sent'))
    install_strict(eng, lambda: p)
    hero = eng.core.site_art['images'][0]
    assert hero['role'] == 'hero' and hero.get('retried') == 1 and hero.get('sent') is not False




# ---- PR4: one build cap across the planner's pictures and this module's (owner 2026-12-22: 3 USD a build, read only, no change to the planner) ----
def planner(images, usd):
    return lambda build: (images, SA.Decimal(str(usd)))


def test_pr4_a_spent_build_cap_refuses_the_hero_before_any_request_and_the_build_stops():
    t = Transport()
    rep = stopped(engine(), lambda: make_provider(t), planner_spend=planner(88, '2.95'))      # 2.95 + 0.12 for the hero = 3.07 > 3.00
    assert t.bodies == []
    assert rep['planner']['images'] == 88 and rep['planner']['usd'] == '2.95'
    assert 'planner pictures' in rep['fallbacks'][0]['reason'] and '3.00 USD' in rep['fallbacks'][0]['reason']


def test_pr4_the_hero_alone_is_enough_room_the_other_pictures_that_do_not_fit_are_skipped_and_the_build_goes_on():
    t = Transport()
    eng = engine()
    install(eng, lambda: make_provider(t), planner_spend=planner(80, '2.80'))     # hero 2.92 fits, the next one 3.04 does not
    rep = eng.core.site_art
    assert len(t.bodies) == 1 and [i['role'] for i in rep['images']] == ['hero']
    assert {f['role'] for f in rep['fallbacks']} == {'symbol', 'share'}
    assert all('planner pictures' in f['reason'] for f in rep['fallbacks'])
    assert SA.Decimal(rep['cost']['build_upper_bound_usd']) <= SA.MAX_BUILD_USD


def test_pr4_the_total_may_reach_the_cap_exactly_and_never_pass_it():
    t = Transport()
    eng = engine()
    install(eng, lambda: make_provider(t), planner_spend=planner(80, '2.88'))      # 2.88 + 0.12 = 3.00: the hero is allowed (<=)
    assert len(t.bodies) == 1 and eng.core.site_art['cost']['build_upper_bound_usd'] == '3.00'
    t2 = Transport()
    stopped(engine(), lambda: make_provider(t2), planner_spend=planner(80, '2.89'))     # 3.01: refused
    assert t2.bodies == []


def test_pr4_the_planner_spend_is_added_to_the_build_total_when_the_pictures_fit():
    t = Transport()
    eng = engine()
    install(eng, lambda: make_provider(t), planner_spend=planner(12, '2.00'))           # 2.00 + 0.36 = 2.36: all three pictures are asked
    rep = eng.core.site_art
    assert len(t.bodies) == 3 and rep['planner'] == {'images': 12, 'usd': '2.00', 'source': SA.PLANNER_SOURCE}
    assert rep['cost']['build_upper_bound_usd'] == '2.36' and not rep['fallbacks']


def test_pr4_the_planner_picture_count_is_reported_and_not_subtracted_from_the_thirty():
    t = Transport()
    eng = engine()
    install(eng, lambda: make_provider(t), planner_spend=planner(50, '1.68'))           # a gallery of 50 pictures, within the owner's own cap of 50
    assert len(t.bodies) == 3 and eng.core.site_art['planner']['images'] == 50 and not eng.core.site_art['fallbacks']


def test_pr4_a_planner_spend_that_cannot_be_read_stops_the_build_and_the_bound_is_unknown():
    def broken(build):
        raise RuntimeError('database is down')
    t = Transport()
    rep = stopped(engine(), lambda: make_provider(t), planner_spend=broken)
    assert t.bodies == [] and rep['planner']['read'] is False and 'RuntimeError' in rep['planner']['error']
    assert 'planner spend' in rep['fallbacks'][0]['reason'] and rep['cost']['build_upper_bound_usd'] == 'unknown'


@pytest.mark.parametrize('answer', [(-1, SA.Decimal('0')), (0, SA.Decimal('-0.01')), (0, SA.Decimal('NaN')), (0, SA.Decimal('Infinity')), (0, 0.5), (0, '0.5'),
                                     (True, SA.Decimal('0')), (1.0, SA.Decimal('0')), (None, SA.Decimal('0')), None, 5, (1,), (1, SA.Decimal('0'), 3), [0, SA.Decimal('0')]])
def test_pr4_an_unusable_planner_answer_fails_closed(answer):
    t = Transport()
    rep = stopped(engine(), lambda: make_provider(t), planner_spend=lambda build: answer)
    assert t.bodies == [] and 'planner spend' in rep['fallbacks'][0]['reason']


def test_pr4_another_account_and_the_flag_off_never_read_the_planner_spend():
    def forbidden(build):
        raise AssertionError('the capability repository was read')
    for user, env in ((CUSTOMER, ON), (OWNER, {}), (OWNER, {'OMNI_SITE_ART': 'off'})):
        t, eng = Transport(), engine()
        assert SA.install(eng, request={'user_id': user, 'prompt': PROMPT}, prompt=PROMPT, build_id='b1', translate=lambda s: s,
                          provider_factory=lambda: make_provider(t), env=env, planner_spend=forbidden) == PROMPT
        assert t.bodies == [] and not hasattr(eng.core, 'site_art')


def test_pr4_a_re_run_of_the_same_build_counts_the_planner_once_and_its_own_pictures_once():
    store, journal, t = MemoryArtifactStore(), Durable(), Transport()
    for attempt in (1, 2):
        eng = engine()
        install(eng, lambda: make_provider(t, store=store, journal=journal), planner_spend=planner(10, '1.00'))
        assert len(t.bodies) == 3                       # attempt 2 asks nothing new: the three pictures are stored
        rep = eng.core.site_art
    assert rep['planner']['usd'] == '1.00' and rep['cost']['build_upper_bound_usd'] == '2.05'   # 1.00 + three stored pictures at the 0.35 cap, not 1.00 twice


def test_pr4_the_worker_passes_the_planner_spend_after_the_owner_check_and_site_art_never_imports_the_repository():
    import inspect
    from omni_prod import worker_tasks
    src = inspect.getsource(worker_tasks.BuildGates.install)
    call = src[src.index('site_art.install('):]
    call = call[:call.index('# A4 (the owner')]
    assert 'planner_spend=lambda _bid: _site_planner_spend(_site_app, _own_build),' in call
    mod = inspect.getsource(SA)
    assert 'from .capability_repository' not in mod and 'import capability_repository' not in mod and 'PostgresCapabilityRepository' not in mod


# ---- the real worker helper on rows in the shape PostgreSQL returns (the production path; review of 3177e290, B1) ----
IMG = 'media.image.generate'


class RowsRepo:
    def __init__(self, rows):
        self.rows = rows

    def requirements(self, *, build_id):
        return self.rows


def row(status='VERIFIED', *, key=IMG, quantity=1, actual=None, maximum='0.0336', version='google-image-v1', verification=None, rid='r'):
    dec = lambda v: None if v is None else SA.Decimal(str(v))
    return {'build_id': 'b1', 'requirement_id': rid, 'capability_key': key, 'quantity': quantity, 'status': status, 'pricing_version': version,
            'estimated_cost_usd': dec(maximum), 'maximum_cost_usd': dec(maximum), 'actual_cost_usd': dec(actual), 'verification': verification or {}}


def helper(*rows):
    from omni_prod import worker_tasks
    return worker_tasks._site_planner_spend(object(), 'b1', repository=RowsRepo(list(rows)))


D = SA.Decimal


def test_pr4_a_saved_google_picture_counts_its_maximum_when_no_actual_cost_was_kept():
    assert helper(row('VERIFIED', actual=None, maximum='0.0336')) == (1, D('0.0336'))        # how every Google picture is stored


def test_pr4_the_actual_cost_wins_over_the_maximum():
    assert helper(row('VERIFIED', actual='0.0300', maximum='0.0336')) == (1, D('0.0300'))


def test_pr4_a_picture_in_flight_counts():
    assert helper(row('RUNNING', actual=None, maximum='0.0336')) == (1, D('0.0336'))


@pytest.mark.parametrize('status', ['PLANNED', 'QUOTED', 'BLOCKED', 'SKIPPED', 'NOT_CONFIGURED'])
def test_pr4_a_requirement_that_was_never_sent_does_not_count(status):
    assert helper(row(status, maximum='0.0336')) == (0, D('0'))


def test_pr4_another_capability_is_not_a_picture_even_when_it_was_sent():
    assert helper(row('VERIFIED', key='media.video.generate', maximum='0.50')) == (0, D('0'))


def test_pr4_a_requirement_of_three_with_no_cost_counts_three_at_the_picture_cap():
    assert helper(row('VERIFIED', quantity=3, actual=None, maximum=None)) == (3, D('1.05'))


@pytest.mark.parametrize('cost', ['-0.01', 'NaN', 'Infinity'])
def test_pr4_an_unusable_cost_is_an_error_not_a_number(cost):
    with pytest.raises(ValueError):
        helper(row('VERIFIED', actual=cost))


def test_pr4_a_picture_with_no_price_configured_counts_the_picture_cap_never_its_zero_placeholder():
    assert helper(row('VERIFIED', actual=None, maximum='0', version='unpriced:google-image')) == (1, D('0.35'))
    assert helper(*[row('VERIFIED', actual=None, maximum='0', version='unpriced:google-image', rid=f'r{i}') for i in range(50)]) == (50, D('17.50'))


def test_pr4_a_picture_that_the_provider_rate_limited_was_neither_made_nor_paid_and_does_not_count():
    degraded = {'degraded': 'provider_rate_limited', 'provider': 'google'}
    assert helper(*[row('FAILED', actual=None, maximum='0.0336', verification=degraded, rid=f'r{i}') for i in range(9)]) == (0, D('0'))
    assert helper(row('FAILED', actual=None, maximum=None, verification={'degraded': 'something_else'})) == (1, D('0.35'))   # any other mark counts
    assert helper(row('FAILED', actual=None, maximum=None)) == (1, D('0.35'))                  # a failure that may have been paid counts, at the cap


def test_pr4_a_rate_limited_requirement_of_several_pictures_counts_because_the_first_may_be_paid():
    degraded = {'degraded': 'provider_rate_limited', 'provider': 'google'}
    assert helper(row('FAILED', actual=None, maximum='0.1008', quantity=3, verification=degraded)) == (3, D('0.1008'))
    assert helper(row('FAILED', actual=None, maximum=None, quantity=3, verification=degraded)) == (3, D('1.05'))


def test_pr4_an_unknown_status_counts_and_a_retry_is_a_row_of_its_own():
    assert helper(row('SOMETHING_NEW', maximum='0.0336', rid='a'), row('VERIFIED', maximum='0.0336', rid='a-retry')) == (2, D('0.0672'))


def test_pr4_the_real_worker_helper_reads_the_pool_of_the_build(monkeypatch):
    from omni_prod import capability_repository, worker_tasks
    seen = []

    class Fake(RowsRepo):
        def __init__(self, pool):
            seen.append(pool)
            super().__init__([row('VERIFIED')])
    monkeypatch.setattr(capability_repository, 'PostgresCapabilityRepository', Fake)
    app = type('A', (), {'_v28_pool': 'the-pool'})()
    assert worker_tasks._site_planner_spend(app, 'b1') == (1, D('0.0336')) and seen == ['the-pool']


# ---- the build id crosses the worker seam (review of #843, 2026-12-21) ----------------------------------------------------------------
# The real BuildGates.install on the worker's own chain; only site_art.install, the callee, is replaced to see what it was given.
def _gates(core_build_id, user, env_extra, monkeypatch, prompt=PROMPT, request_extra=None, attrs=None):
    import os
    from unittest import mock
    from omni_prod import worker_tasks as W
    from omni_prod.consistency_gate import ConsistencyGateExecutor
    from omni_prod.dependency_policy import DependencyGateExecutor
    from omni_prod.preview_smoke import PreviewReadyExecutor
    from omni_prod.quality_gate import QualityAwareExecutor
    from omni_prod.verification_group import VerificationGroup
    threshold = DependencyGateExecutor(ConsistencyGateExecutor(SimpleNamespace(execute=None)))
    base = QualityAwareExecutor(VerificationGroup(threshold, (PreviewReadyExecutor(threshold),)), minimum_score=80)
    eng = SimpleNamespace(executor=base)
    if core_build_id is not None:
        eng.site_art_build_id = core_build_id
    for k, v in (attrs or {}).items():                 # an id under another key (review of #856): the worker reads only site_art_build_id
        setattr(eng, k, v)
    calls = []

    def seen(engine, **kw):
        calls.append(kw)
        return kw['prompt']
    monkeypatch.setattr(SA, 'install', seen)
    env = {k: v for k, v in os.environ.items() if not k.startswith('OMNI_')}
    env.update(env_extra)
    with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(W, 'carries_own_pictures', lambda e: True):
        W.install_build_gates(eng, build_prompt=prompt, prompt=prompt, request={'user_id': user, 'public_project_id': None, 'economics_quote': {'components': {'llm_maximum_usd': '2'}},
                                                                                      **(request_extra or {})},
                              attempt_pool=None, workspace=None, gateway=None)
    return eng, calls


def test_the_worker_hands_site_art_the_build_id_it_set(monkeypatch):
    eng, calls = _gates('build-843', OWNER, ON, monkeypatch)
    assert [c['build_id'] for c in calls] == ['build-843']               # exactly the id the job set, once
    assert not hasattr(eng, 'site_art')                                  # the callee writes the report, not the worker


def test_the_owners_build_without_an_id_asks_nothing_and_says_why(monkeypatch):
    eng, calls = _gates(None, OWNER, ON, monkeypatch)
    assert calls == []                                                   # no id: no picture can be keyed, nothing is asked
    assert eng.site_art['images'] == [] and eng.site_art['failed'] == []
    assert [(f['role'], f['reason']) for f in eng.site_art['fallbacks']] == [(r, SA.NO_BUILD_ID) for r in SA.ROLES]
    assert [f['kept'] for f in eng.site_art['fallbacks']] == [SA.FALLBACK[r] for r in SA.ROLES]


def test_no_id_on_a_build_that_is_not_a_site_says_so_and_writes_no_fallback(monkeypatch):
    eng, calls = _gates(None, OWNER, ON, monkeypatch, prompt='a command line tool that renames files')
    assert calls == [] and 'fallbacks' not in eng.site_art
    assert [(s['role'], s['reason']) for s in eng.site_art['skipped']] == [(r, 'not a website or landing page') for r in SA.ROLES]


@pytest.mark.parametrize('user, env_extra', [(CUSTOMER, ON), (OWNER, {}), (CUSTOMER, {'OMNI_SITE_ART': 'everyone'})])
def test_no_id_for_a_customer_or_with_the_flag_off_changes_nothing(monkeypatch, user, env_extra):
    eng, calls = _gates(None, user, env_extra, monkeypatch)
    assert calls == [] and not hasattr(eng, 'site_art')                  # as on main: no report, no call


def test_an_empty_id_is_no_id(monkeypatch):
    # The reviewer's note on #856 (2026-12-21): an id of '' keys nothing, so it is read as no id, not handed to site_art.install.
    eng, calls = _gates('', OWNER, ON, monkeypatch)
    assert calls == [] and [f['reason'] for f in eng.site_art['fallbacks']] == [SA.NO_BUILD_ID] * len(SA.ROLES)


def test_the_missing_id_is_logged_for_the_operator(monkeypatch, caplog):
    import logging
    with caplog.at_level(logging.WARNING, logger=SA._LOG.name):
        _gates(None, OWNER, ON, monkeypatch)
    assert [r.getMessage() for r in caplog.records if r.name == SA._LOG.name] == ['SITE_ART_FALLBACK build=None ' + SA.NO_BUILD_ID]



# ---- the review of #856 (2026-12-25): four notes on the no-id path ----------------------------------------------------------------------
def test_a_mistyped_flag_with_no_id_is_reported_and_the_build_goes_on(monkeypatch):
    # With an id the owner's build stops on a mistyped flag (site_art_enabled raises); with none it went on before the guard, and still does.
    eng, calls = _gates(None, OWNER, {'OMNI_SITE_ART': 'everyone'}, monkeypatch)
    assert calls == []
    assert [s['role'] for s in eng.site_art['skipped']] == list(SA.ROLES)
    assert all('flag is unreadable' in s['reason'] and 'OMNI_SITE_ART' in s['reason'] for s in eng.site_art['skipped'])
    assert 'fallbacks' not in eng.site_art


def test_no_id_with_no_pictures_lists_the_hero_as_skipped_not_as_a_fallback(monkeypatch):
    prompt = PROMPT.replace('A website for a family bakery', 'A website without pictures for a family bakery', 1)
    assert prompt != PROMPT
    eng, calls = _gates(None, OWNER, ON, monkeypatch, prompt=prompt)
    assert calls == []
    fallen = [f['role'] for f in eng.site_art['fallbacks']]
    assert 'hero' not in fallen and 'story' not in fallen
    assert {'role': 'hero', 'reason': 'the customer asked for no pictures'} in eng.site_art['skipped']
    assert all(f['reason'] == SA.NO_BUILD_ID for f in eng.site_art['fallbacks'])


def test_a_game_build_with_no_id_reads_as_not_a_site(monkeypatch):
    eng, calls = _gates(None, OWNER, ON, monkeypatch, request_extra={'build_contract': {'output_family': 'game'}})
    assert calls == [] and eng.site_art == {'skipped': [{'role': r, 'reason': 'not a website or landing page'} for r in SA.ROLES]}


def test_an_id_under_another_key_is_no_id(monkeypatch):
    eng, calls = _gates(None, OWNER, ON, monkeypatch, attrs={'build_id': 'build-856', 'site_art_build': 'build-856'})
    assert calls == [] and [f['reason'] for f in eng.site_art['fallbacks']] == [SA.NO_BUILD_ID] * len(SA.ROLES)



def test_no_id_with_an_unreadable_brief_reports_every_role_and_why(monkeypatch):
    # The review of #993: needs_for may raise (a malformed photo line in the brief); the no-id path then reports every role, with the reason.
    def broken(core, *, prompt):
        raise ValueError('a malformed photo line')
    monkeypatch.setattr(SA, 'needs_for', broken)
    eng, calls = _gates(None, OWNER, ON, monkeypatch)
    assert calls == [] and [f['role'] for f in eng.site_art['fallbacks']] == list(SA.ROLES)
    assert eng.site_art['needs'] == 'what the site lacks could not be read: ValueError: a malformed photo line'


def test_no_id_with_no_pictures_says_the_items_too(monkeypatch):
    prompt = PROMPT.replace('A website for a family bakery', 'A website without pictures for a family bakery', 1)
    eng, _calls = _gates(None, OWNER, ON, monkeypatch, prompt=prompt)
    assert {'role': 'items', 'reason': 'the customer asked for no pictures'} in eng.site_art['skipped']


def test_an_id_under_site_art_build_is_no_id_either(monkeypatch):
    eng, calls = _gates(None, OWNER, ON, monkeypatch, attrs={'site_art_build': 'build-993'})
    assert calls == [] and [f['reason'] for f in eng.site_art['fallbacks']] == [SA.NO_BUILD_ID] * len(SA.ROLES)
