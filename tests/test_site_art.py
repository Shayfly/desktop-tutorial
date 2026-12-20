"""Owner 2026-12-20: Google draws the site's own visuals (a missing hero, the brand symbol of a site with no logo kit, the share scene), on the
owner's account only. No paid call and no network: only the HTTP transport (urlopen) is a fake; the Google provider, its journal and
idempotency key, the kill switch, check_image, the logo kit's icon code, the asset plan and the page transform are the real code."""
import base64
import io
import json
from types import SimpleNamespace

import pytest
from PIL import Image

from omni_prod import a4, site_art as SA
from omni_prod.generated_images import MARKER_PREFIX
from omni_prod.memory_adapters import MemoryArtifactStore
from omni_prod.providers.image_provider import MemorySubmissionJournal, build_image_provider
from omni_prod.site_content import facts as Fx

ENV = {'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': '0.15', 'OMNI_GOOGLE_IMAGE_PRICE_SOURCE': 'https://ai.google.dev/pricing', 'GEMINI_API_KEY': 'test-secret',
       'OMNI_GOOGLE_IMAGE_MODEL': 'gemini-nano-banana-2.1', 'OMNI_GOOGLE_IMAGE_COMMERCIAL_USE': 'true',
       'OMNI_ZERO_COST_MODE': '0', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '1'}
ON = {'OMNI_SITE_ART': 'owner'}
OWNER = 'usr_GCWlMxENgr9vpwph'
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

    def __init__(self, fail_on=(), color='white'):
        self.bodies, self.fail_on, self.color = [], set(fail_on), color

    def __call__(self, req, **kwargs):
        self.bodies.append(json.loads(req.data))
        if len(self.bodies) in self.fail_on:
            raise OSError('boom')
        return io.BytesIO(json.dumps({'candidates': [{'content': {'parts': [{'inlineData': {
            'mimeType': 'image/png', 'data': base64.b64encode(png(self.color, (320, 180), mark=True)).decode()}}]}}]}).encode())


def make_provider(transport, env=ENV, store=None, journal=None):
    return build_image_provider(env, journal=journal or Durable(), artifact_store=store or MemoryArtifactStore(), urlopen=transport)


def engine(**core):
    return SimpleNamespace(core=SimpleNamespace(**{'repository_transform': None, 'generated_images': [], 'uploaded_images': [], **core}))


def install(eng, factory, *, user=OWNER, prompt=PROMPT, env=ON, build='b1'):
    return SA.install(eng, request={'user_id': user, 'prompt': prompt}, prompt=prompt, build_id=build, translate=lambda s: s,
                      provider_factory=factory, env=env)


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
def test_the_per_build_cap_refuses_the_fourth_picture_before_any_request():
    t = Transport()
    p = make_provider(t)
    spend = {'quoted': SA.Decimal('0'), 'calls': 0}
    for role in SA.ROLES:
        SA.ask(p, build_id='b1', role=role, purpose='x', prompt='a bakery. ' + SA.NEGATIVE, ratio='1:1', spend=spend, note={})
    assert len(t.bodies) == SA.MAX_SITE_IMAGES == 3
    with pytest.raises(SA.SiteArtError, match='3 of 3 site pictures'):
        SA.ask(p, build_id='b1', role='hero', purpose='x', prompt='again. ' + SA.NEGATIVE, ratio='1:1', spend=spend, note={})
    assert len(t.bodies) == 3


def test_the_spend_cap_of_a_build_refuses_before_any_request():
    t = Transport()
    p = make_provider(t, env={**ENV, 'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': '0.19'})
    spend = {'quoted': SA.Decimal('0'), 'calls': 0}
    SA.ask(p, build_id='b1', role='hero', purpose='x', prompt='a bakery. ' + SA.NEGATIVE, ratio='1:1', spend=spend, note={})
    SA.ask(p, build_id='b1', role='symbol', purpose='x', prompt='a bakery. ' + SA.NEGATIVE, ratio='1:1', spend=spend, note={})
    with pytest.raises(SA.SiteArtError, match='0.50 USD cap'):
        SA.ask(p, build_id='b1', role='share', purpose='x', prompt='a bakery. ' + SA.NEGATIVE, ratio='1:1', spend=spend, note={})
    assert len(t.bodies) == 2


def test_a_picture_quoted_over_the_image_cap_is_refused():
    t = Transport()
    eng = engine()
    install(eng, lambda: make_provider(t, env={**ENV, 'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': '0.25'}))
    assert t.bodies == [] and len(eng.core.site_art['fallbacks']) == 3
    assert all('0.20 USD cap of one picture' in f['reason'] for f in eng.core.site_art['fallbacks'])


# ---- a build never fails because of art -------------------------------------------------------------------------------------
def test_the_kill_switch_keeps_the_code_drawn_result_and_names_each_fallback():
    t = Transport()
    eng = engine()
    out = install(eng, lambda: make_provider(t, env={**ENV, 'OMNI_ZERO_COST_MODE': '1'}))
    rep = eng.core.site_art
    assert out == PROMPT and t.bodies == [] and eng.core.repository_transform is None and eng.core.generated_images == []
    assert {f['role'] for f in rep['fallbacks']} == set(SA.ROLES)
    assert all('external spend disabled' in f['reason'] and f['kept'] == SA.FALLBACK[f['role']] for f in rep['fallbacks'])


def test_no_provider_configured_keeps_the_code_drawn_result():
    eng = engine()
    out = install(eng, lambda: None)
    assert out == PROMPT and {f['role'] for f in eng.core.site_art['fallbacks']} == set(SA.ROLES)
    assert all('no image provider is configured' in f['reason'] for f in eng.core.site_art['fallbacks'])


def test_a_failed_hero_keeps_todays_hero_and_the_rest_is_made():
    t = Transport(fail_on={1})
    eng = engine()
    out = install(eng, lambda: make_provider(t))
    rep = eng.core.site_art
    assert out == PROMPT and eng.core.generated_images == []
    assert [f['role'] for f in rep['fallbacks']] == ['hero'] and rep['fallbacks'][0]['kept'] == SA.FALLBACK['hero']
    assert SA.OG_PATH in eng.core.repository_transform.files


def test_a_picture_that_fails_check_image_is_not_used():
    t = Transport()
    eng = engine()

    def tiny(*a, **k):
        return {'data': png('blue', (8, 8)), 'mime': 'image/png', 'width': 8, 'height': 8, 'over_budget': False}
    import omni_prod.web_rendition as WR
    orig = WR.rendition
    WR.rendition = tiny
    try:
        install(eng, lambda: make_provider(t))
    finally:
        WR.rendition = orig
    assert {f['role'] for f in eng.core.site_art['fallbacks']} == set(SA.ROLES)
    assert all('check_image' in f['reason'] for f in eng.core.site_art['fallbacks'])


# ---- what is skipped ---------------------------------------------------------------------------------------------------------
def test_a_site_that_already_has_a_main_picture_gets_no_second_hero():
    t = Transport()
    have = SimpleNamespace(purpose='hero/brand visual', index=1)
    eng = engine(generated_images=[have])
    install(eng, lambda: make_provider(t))
    assert [i['role'] for i in eng.core.site_art['images']] == ['symbol', 'share'] and len(t.bodies) == 2
    assert eng.core.generated_images == [have]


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
               translate=lambda s: s, provider_factory=lambda: make_provider(t), env=ON)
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
        src = inspect.getsource(worker_tasks._run_live_build_job)
        at = src.index('site_art.install(')
        assert "if site_art.site_art_enabled(request.get('user_id')):" in src[at - 700:at]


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
