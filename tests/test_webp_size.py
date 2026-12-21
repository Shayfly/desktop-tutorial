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


# ---- review of ced09a42 (the coordinator, 2026-12-20): the masks, the signatures and the length guards ---------------------------------
def test_the_vp8_scale_bits_are_not_part_of_the_size():
    data = bytearray(webp((37, 23), lossless=False))
    assert data[12:16] == b'VP8 '
    data[27] |= 0xC0                                                  # width's 2 scale bits set by hand (bytes 26-27: width, little-endian)
    data[29] |= 0x40                                                  # and one of the height's (bytes 28-29)
    assert sniff_image(bytes(data)) == ('image/webp', 37, 23)


def test_a_corrupted_vp8_start_code_gives_no_size():
    data = bytearray(webp((37, 23), lossless=False))
    data[24] ^= 0xFF                                                  # 9d 01 2a starts at byte 23
    assert sniff_image(bytes(data)) == ('image/webp', None, None)


def test_a_corrupted_vp8l_signature_gives_no_size():
    data = bytearray(webp((37, 23), lossless=True))
    assert data[12:16] == b'VP8L' and data[20] == 0x2F
    data[20] = 0x2E
    assert sniff_image(bytes(data)) == ('image/webp', None, None)


@pytest.mark.parametrize('cut', [27, 28, 29])
def test_a_vp8x_header_cut_inside_its_canvas_size_gives_no_size(cut):
    data = webp((37, 23), exif=b'Exif\x00\x00MM')
    assert data[12:16] == b'VP8X'
    assert sniff_image(data[:cut]) == ('image/webp', None, None)
