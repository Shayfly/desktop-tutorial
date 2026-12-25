"""The phone copy of a generated picture: its own file, offered with srcset, and what the page budgets count."""
from __future__ import annotations

import base64
import io

from PIL import Image

from omni_prod import web_rendition as W
from omni_prod.generated_images import GeneratedImage, _Transform
from omni_prod.providers.google_image import GoogleImageProvider

LARGE = 'assets/148ai-image-1.webp'
SMALL = 'assets/148ai-image-1-small.webp'


def _picture(size=(1376, 768), purpose='main image') -> GeneratedImage:
    noise = Image.effect_noise(size, 40).convert('RGB')
    buf = io.BytesIO()
    noise.save(buf, 'PNG')
    source = (buf.getvalue(), 'image/png')
    r = W.rendition(*source, min_short=W.MIN_SHORT_SIDE)
    return GeneratedImage(index=1, requirement_id='r', purpose=purpose, mime=r['mime'], width=r['width'],
                          height=r['height'], sha256='0' * 64, alt='a', data=r['data'], source=source,
                          rendition=W.record(r))


def test_each_img_is_offered_both_files_and_the_redaction_takes_them_back():
    img = _picture()
    repo = {'public/index.html': '<img src="148ai-asset://image/1" alt="a">',
            'src/App.jsx': '<img src="148ai-asset://image/1" alt="a" />',
            'server.py': "PAGE = '<img src=\\'148ai-asset://image/1\\' alt=\\'a\\'>'",
            'own.html': '<img src="148ai-asset://image/1" srcset="x.webp 1x">'}
    transform = _Transform(None, [img])
    placed = transform(repo)
    assert f'src="{LARGE}" srcset="{SMALL} 800w, {LARGE} {img.width}w" sizes=' in placed['public/index.html']
    assert f'srcSet="{SMALL} 800w' in placed['src/App.jsx']
    assert f"srcset=\\'{SMALL} 800w" in placed['server.py']
    assert placed['own.html'].count('srcset') == 1
    assert {LARGE, SMALL} <= set(placed)
    assert transform(placed) == placed
    assert transform.redact(placed) == repo
    assert SMALL not in transform.redact_text(placed['public/index.html'])


def test_no_phone_copy_for_an_icon_or_a_narrow_picture():
    assert _picture(purpose='app icon').small == {}
    assert _picture(size=(960, 800)).small == {}
    assert _picture().small['width'] == W.PHONE_SIDE


def test_the_page_budget_counts_the_phone_and_the_large_files_have_their_own():
    img = _picture()
    large, phone = len(img.data), len(img.small['data'])
    out = W.fit_page([img], budget=large - 1, full_budget=large * 2)
    assert out['images'] == [] and out['fits'] and out['bytes_after'] == large and out['phone_bytes'] == phone
    assert out['full_budget'] == large * 2
    out = W.fit_page([img], budget=phone - 1, full_budget=large * 2)
    assert [row['place'] for row in out['images']].count('phone') == 1
    assert out['phone_bytes'] < phone
    assert base64.b64decode(img.carried.small[1].split(',', 1)[1]) == img.small['data']


def test_a_transparent_wide_picture_stays_1k_under_the_2k_setting():
    provider = GoogleImageProvider.__new__(GoogleImageProvider)
    provider.env = {'OMNI_GOOGLE_IMAGE_SIZE': '2K'}
    assert provider._size_for('16:9', None) == '2K'
    assert provider._size_for('16:9', 'transparent') == '1K'


def test_the_part_ledger_claims_the_phone_copy_on_the_large_files_entry():
    from omni_prod import part_ledger as PL
    assert PL._SMALL_PATH.fullmatch(SMALL) and not PL._IMAGE_PATH.fullmatch(SMALL)
