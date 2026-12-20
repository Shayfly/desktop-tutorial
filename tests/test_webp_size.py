"""A WebP carries its size (2026-12-20, found in the review of #843): image_provider.sniff_image returned no width or height for a WebP,
so game_kit.art.check_image never applied its size bounds to one and an 8x8 WebP passed. The three WebP headers are read (VP8 lossy,
VP8L lossless, VP8X extended); the pictures are made by Pillow, the real encoder. Mutations: negative_controls/webp_size.json."""
import io

import pytest
from PIL import Image

from omni_prod.game_kit.art import MIN_SIDE, check_image
from omni_prod.providers.image_provider import sniff_image


def webp(size, **kw) -> bytes:
    out = io.BytesIO()
    Image.new('RGBA' if kw.get('exif') else 'RGB', size, 'red').save(out, 'WEBP', **kw)
    return out.getvalue()


@pytest.mark.parametrize('kw, chunk', [({'lossless': False}, b'VP8 '), ({'lossless': True}, b'VP8L'), ({'exif': b'Exif\x00\x00MM'}, b'VP8X')])
def test_each_webp_header_gives_its_width_and_height(kw, chunk):
    data = webp((37, 23), **kw)
    assert data[12:16] == chunk
    assert sniff_image(data) == ('image/webp', 37, 23)


def test_an_8x8_webp_is_refused_by_check_image():
    why = check_image('background', webp((8, 8)), 'image/webp')
    assert why == f'8x8 px is outside {MIN_SIDE} to 2048'


def test_a_webp_of_a_good_size_passes_check_image():
    assert check_image('background', webp((64, 48)), 'image/webp') is None


def test_a_webp_cut_short_has_no_size_and_does_not_raise():
    data = webp((37, 23))
    assert data[23:26] == b'\x9d\x01\x2a'                          # the cut below falls inside the size, after the start code
    for cut in (24, 28):
        assert sniff_image(data[:cut]) == ('image/webp', None, None)
