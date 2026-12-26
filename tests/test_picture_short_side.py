"""A generated website picture keeps its short side at 780 px (the owner, 2026-12-24: at least 780p), never enlarged,
loses quality before size when over its byte budget; icons and logos are not held to it."""
import io
import random

import pytest
from PIL import Image

from omni_prod import site_art as SA
from omni_prod import web_rendition as W


def png(size, noise=False):
    if noise:       # incompressible: no quality step fits a small byte budget
        img = Image.frombytes('RGB', size, random.Random(1).randbytes(size[0] * size[1] * 3))
    else:
        img = Image.linear_gradient('L').resize(size).convert('RGB')
    out = io.BytesIO()
    img.save(out, 'PNG')
    return out.getvalue()


def shape(size, place, **kw):
    r = W.rendition(png(size, kw.pop('noise', False)), 'image/png', place=place, **kw)
    return r, (r['width'], r['height'])


@pytest.mark.parametrize('source,place,want', [
    ((1376, 768), 'products', (1376, 768)),      # a 16:9 1K picture: under 780 at the source, kept whole
    ((1376, 768), 'story', (1376, 768)),
    ((1200, 896), 'products', (1045, 780)),      # 4:3: was 1024x765
    ((2048, 2048), 'products', (1024, 1024)),    # already above the floor: the place still sizes it
    ((2752, 1536), 'hero', (1398, 780)),
    ((640, 480), 'hero', (640, 480)),            # never enlarged
])
def test_the_short_side_is_kept(source, place, want):
    assert shape(source, place, min_short=W.MIN_SHORT_SIDE)[1] == want


def test_without_the_floor_the_place_alone_sizes_it():
    assert shape((1376, 768), 'products')[1] == (1024, 572)


def test_over_budget_neither_floor_is_crossed_and_the_picture_is_carried_heavier():
    r, size = shape((1600, 1600), 'hero', noise=True, max_bytes=1000, min_short=W.MIN_SHORT_SIDE)
    assert min(size) == 780 and r['over_budget'] and r['similarity'] >= W.THRESHOLD


def test_the_page_fit_keeps_the_floor():
    from omni_prod.generated_images import GeneratedImage
    data = png((1376, 768), noise=True)
    light = W.rendition(data, 'image/png', min_short=W.MIN_SHORT_SIDE)
    img = GeneratedImage(index=1, requirement_id='r', purpose='hero', mime=light['mime'], width=light['width'],
                         height=light['height'], sha256='0' * 64, alt='x', data=light['data'],
                         source=(data, 'image/png'), rendition=W.record(light))
    fit = W.fit_page([img], budget=1000)
    assert (img.width, img.height) == (1376, 768) and not fit['fits']


def test_site_art_keeps_the_floor_and_leaves_the_symbol_small():
    assert SA.checked(png((1200, 896)), 'image/png', role='story', place='products')[2:] == (1045, 780)
    assert SA.checked(png((1024, 1024)), 'image/png', role='symbol', place='icon')[2:] == (512, 512)


def test_site_art_still_holds_its_byte_bound(caplog):
    note = {}
    data, _, w, h = SA._checked_noted(note, png((1376, 768), noise=True), 'image/png', role='hero', place='hero')
    assert len(data) <= SA.MAX_IMAGE_BYTES and min(w, h) < 768
    assert 'SITE_ART_UNDER_MIN_SHORT' in caplog.text
    assert note['below_target']['size'] == [w, h] and note['below_target']['bytes'] == len(data)


def test_site_art_keeps_780_while_the_similarity_can_give_way_to_095(monkeypatch):
    buf = io.BytesIO()     # soft grain on a gradient: 0.98 needs a high quality, so a softer target is visibly lighter
    Image.blend(Image.linear_gradient('L').resize((1376, 1000)).convert('RGB'),
                Image.effect_noise((1376, 1000), 80).convert('RGB'), 0.3).save(buf, 'PNG')
    picture = buf.getvalue()
    held = W.rendition(picture, 'image/png', place='products', min_short=780, max_bytes=1)
    soft = W.rendition(picture, 'image/png', place='products', min_short=780, max_bytes=1, min_similarity=SA.SITE_ART_MIN_SIMILARITY)
    assert soft['height'] == held['height'] <= 781 and soft['bytes'] < held['bytes']
    assert SA.SITE_ART_MIN_SIMILARITY <= soft['similarity'] < W.THRESHOLD <= held['similarity']
    monkeypatch.setattr(SA, 'MAX_IMAGE_BYTES', soft['bytes'])      # fits only below 0.98, at 780
    note = {}
    data, _, w, h = SA._checked_noted(note, picture, 'image/png', role='story', place='products')
    assert h == soft['height'] and len(data) <= soft['bytes']
    assert note['below_target']['similarity'] < W.THRESHOLD


def test_the_page_fit_says_how_far_over_the_floors_left_it():
    from omni_prod.generated_images import GeneratedImage
    images = []
    for i in (1, 2):
        data = png((1376, 768), noise=True)
        light = W.rendition(data, 'image/png', min_short=W.MIN_SHORT_SIDE)
        images.append(GeneratedImage(index=i, requirement_id='r', purpose='hero', mime=light['mime'], width=light['width'],
                                     height=light['height'], sha256='0' * 64, alt='x', data=light['data'],
                                     source=(data, 'image/png'), rendition=W.record(light)))
    fit = W.fit_page(images, budget=1000)
    assert fit['held_at_floor'] == 2 and fit['over_bytes'] == fit['bytes_after'] - 1000 and not fit['fits']
    assert all((i.width, i.height) == (1376, 768) and i.rendition['similarity'] >= W.THRESHOLD for i in images)


@pytest.mark.parametrize('purpose,source,want', [
    ('hero/brand visual', (2752, 1536), (1398, 780)),     # a 2K source: delivered at the floor
    ('hero/brand visual', (1800, 1200), (1600, 1067)),
    ('hero/brand visual', (2400, 900), (2080, 780)),     # wider than 2:1: the floor wins over the hero's long side
    ('Product icon / logo', (1024, 1024), (512, 512)),
])
def test_a_collected_picture_has_the_floor_and_a_logo_does_not(purpose, source, want):
    import hashlib
    from types import SimpleNamespace

    from omni_prod import generated_images as G
    from tests.test_web_rendition import evidence, plan
    data = png(source)
    (img,) = G.collect(plan=plan(purpose), evidence=evidence(hashlib.sha256(data).hexdigest()),
                       store=SimpleNamespace(get_bytes=lambda k: data), prompt='x')
    assert (img.width, img.height) == want


def test_site_art_lowers_the_floor_only_as_far_as_the_side_bound_forces():
    assert SA.checked(png((2400, 900)), 'image/png', role='hero', place='hero')[2:] == (2048, 768)


def test_the_floor_has_a_top_and_the_quality_is_measured_at_that_size():
    assert shape((12000, 700), 'hero', min_short=W.MIN_SHORT_SIDE)[1] == (4096, 239)
    assert W.SSIM_MAX_SIDE >= W.MAX_FLOOR_SIDE


def test_site_art_steps_the_floor_down_and_never_repeats_a_conversion(monkeypatch):
    real, floors = W.rendition, []

    def spy(*a, **kw):
        floors.append(kw.get('min_short'))
        r = real(*a, **kw)
        return {**r, 'over_budget': kw.get('min_short', 0) > 600}

    monkeypatch.setattr(W, 'rendition', spy)
    SA.checked(png((1376, 768)), 'image/png', role='hero', place='hero')
    assert floors == [780, 702, 585]


def google(**env):
    from omni_prod.providers import google_image as GI
    p = GI.GoogleImageProvider.__new__(GI.GoogleImageProvider)
    p.env = {'OMNI_GOOGLE_IMAGE_MODEL': 'gemini-nano-banana-2.1', 'GEMINI_API_KEY': 'x', **env}
    p.model, p.name, p.price_source = p.env['OMNI_GOOGLE_IMAGE_MODEL'], 'g', 'https://p'
    p.maximum, p.transparent_model = GI.Decimal('0.0336'), ''
    p._validate = lambda requirement: None
    return GI, p


@pytest.mark.parametrize('setting,ratio,size,price', [
    ('', '16:9', '1K', '0.0336'), ('1K', '16:9', '1K', '0.0336'),
    ('2K', '16:9', '2K', '0.0504'), ('2K', '4:3', '1K', '0.0336'),
])
def test_one_setting_asks_2k_for_wide_pictures_only_and_quotes_its_price(setting, ratio, size, price):
    from types import SimpleNamespace
    _, p = google(OMNI_GOOGLE_IMAGE_SIZE=setting)
    req = SimpleNamespace(key='media.image.generate', quantity=2, constraints={'aspect_ratio': ratio})
    q = p.quote(req)
    assert p._size(req) == size
    assert f':{size}:' in repr(q) and str(2 * p.maximum.__class__(price)) in repr(q)


@pytest.mark.parametrize('env', [{'OMNI_GOOGLE_IMAGE_SIZE': '4K'},
                                 {'OMNI_GOOGLE_IMAGE_SIZE': '2K', 'OMNI_GOOGLE_IMAGE_MODEL': 'gemini-nano-banana-3'}])
def test_an_unknown_size_or_an_unpriced_2k_is_refused(env):
    GI, p = google(**env)
    assert GI.readiness(p.env)['status'] == 'BLOCKED'


def test_the_request_to_google_carries_the_size_of_the_setting():
    import json

    GI, p = google(OMNI_GOOGLE_IMAGE_SIZE='2K', OMNI_EXTERNAL_SPEND='1')
    sent = []

    def urlopen(request, timeout=None):
        sent.append(json.loads(request.data)['generationConfig']['imageConfig'])
        raise KeyboardInterrupt                     # the request body is all this reads: nothing is sent anywhere

    p.urlopen = urlopen
    GI_spend, GI.external_spend_enabled = GI.external_spend_enabled, lambda env: True
    try:
        with pytest.raises(KeyboardInterrupt):
            p._generate('a shop', '16:9')
    finally:
        GI.external_spend_enabled = GI_spend
    assert sent == [{'imageSize': '2K', 'aspectRatio': '16:9'}]


def test_a_transparent_wide_picture_stays_1k_under_the_2k_setting():
    from omni_prod.providers import google_image as GI
    provider = GI.GoogleImageProvider.__new__(GI.GoogleImageProvider)
    provider.env = {'OMNI_GOOGLE_IMAGE_SIZE': '2K'}
    assert provider._size_for('16:9', None) == '2K'
    assert provider._size_for('16:9', 'transparent') == '1K'


def test_every_site_picture_is_written_on_its_report_row_with_size_similarity_and_bytes():
    from tests.test_site_art import Transport, engine, install, make_provider
    from tests.test_site_art_items import run
    eng = engine()
    install(eng, lambda: make_provider(Transport()))
    for rep in (eng.core.site_art, run().rep):      # the site roles, then the item pictures of the second pass
        assert rep['images'] and all(set(row['picture']) == {'size', 'similarity', 'bytes'} for row in rep['images'])


def test_the_build_warning_says_how_far_over_and_how_many_pictures_stayed():
    from types import SimpleNamespace
    from omni_prod import a4
    from omni_prod.generated_images import GeneratedImage
    data = png((1376, 768), noise=True)
    light = W.rendition(data, 'image/png', min_short=W.MIN_SHORT_SIDE)
    images = [GeneratedImage(index=i, requirement_id='r', purpose='hero', mime=light['mime'], width=light['width'],
                             height=light['height'], sha256='0' * 64, alt='x', data=light['data'],
                             source=(data, 'image/png'), rendition=W.record(light)) for i in range(1, 2 + 1_500_000 // light['bytes'] + 1)]
    out = a4._fit_page(SimpleNamespace(), [], images)
    assert not out['fits'] and f'The page is {out["over_bytes"] / 1000:,.0f} KB over' in out['warning']


def test_a_page_of_site_pictures_over_budget_is_recorded_as_not_refitted_not_as_a_failure():
    from types import SimpleNamespace
    from omni_prod import a4
    from omni_prod.generated_images import GeneratedImage
    images = [GeneratedImage(index=i, requirement_id=f'site-art-{i}', purpose='main', mime='image/webp', width=1045, height=780,
                             sha256='0' * 64, alt='x', data=bytes(n)) for i, n in enumerate((900_000, 700_000, 100_000), 1)]
    out = a4._fit_page(SimpleNamespace(), [], images)
    assert out['note'].startswith('not refitted') and 'error' not in out and not out['fits']
    assert (out['count'], out['bytes_after'], out['budget'], out['above_share']) == (3, 1_700_000, a4.PAGE_IMAGE_BUDGET_BYTES, 2)
    assert out['warning'].startswith(a4.PAGE_WEIGHT_WARNING) and [len(g.data) for g in images] == [900_000, 700_000, 100_000]
