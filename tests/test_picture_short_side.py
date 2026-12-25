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
    ((2752, 1536), 'gallery', (1398, 780)),
    ((640, 480), 'hero', (640, 480)),            # never enlarged
])
def test_the_short_side_is_kept(source, place, want):
    assert shape(source, place, min_short=W.MIN_SHORT_SIDE)[1] == want


def test_without_the_floor_the_place_alone_sizes_it():
    assert shape((1376, 768), 'products')[1] == (1024, 572)


def test_over_budget_the_quality_drops_first_and_the_size_stops_at_780():
    r, size = shape((1600, 1600), 'hero', noise=True, max_bytes=1000, min_short=W.MIN_SHORT_SIDE)
    assert size == (780, 780) and r['over_budget']
    r_rungs = len(W._floored([(max(1, round(1600 * s)), q) for s, q in W.STEPS], 1600, 780))
    tried = [(tuple(c['size']), c['quality']) for c in r['candidates'][-r_rungs:]]
    assert tried[:4] == [((1600, 1600), 80), ((1600, 1600), 75), ((1600, 1600), 70), ((1600, 1600), 65)]
    assert all(q == W.QUALITY_FLOOR for s, q in tried if s != (1600, 1600))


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
    data, _, w, h = SA.checked(png((1376, 768), noise=True), 'image/png', role='hero', place='hero')
    assert len(data) <= SA.MAX_IMAGE_BYTES and min(w, h) < 768
    assert 'SITE_ART_UNDER_MIN_SHORT' in caplog.text


@pytest.mark.parametrize('purpose,source,want', [
    ('hero/brand visual', (2752, 1536), (1600, 893)),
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
