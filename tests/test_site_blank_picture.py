"""A blank or one-colour picture is never delivered (site_art.checked): measured on the picture itself, no model asked."""
from __future__ import annotations

import io
import unittest

from PIL import Image, ImageDraw

from omni_prod import site_art as SA


def png(image) -> bytes:
    out = io.BytesIO()
    image.save(out, 'PNG')
    return out.getvalue()


def flat(colour, mode='RGB', size=(1024, 1024)):
    return Image.new(mode, size, colour)


class Blank(unittest.TestCase):
    def refused(self, image, place='gallery') -> bool:
        try:
            SA.checked(png(image), 'image/png', role='dish-1', place=place)
        except SA.SiteArtError as exc:
            self.assertIn('blank or one colour', str(exc))
            return True
        return False

    def test_a_blank_or_one_colour_picture_is_refused(self):
        grain = Image.effect_noise((1024, 1024), 3).convert('RGB')                  # a grey fill with faint grain
        for image in (flat('white'), flat('black'), flat((184, 60, 20)), grain):
            self.assertTrue(self.refused(image), image.getextrema())
        self.assertTrue(self.refused(flat((0, 0, 0, 0), 'RGBA'), place='icon'))      # nothing but transparency

    def test_a_minimal_picture_is_kept(self):
        line = flat('white')
        ImageDraw.Draw(line).line((112, 512, 912, 512), fill=(120, 120, 120), width=6)
        dot = flat((245, 240, 230))
        ImageDraw.Draw(dot).ellipse((462, 462, 562, 562), fill=(150, 40, 30))
        for image in (line, dot, Image.linear_gradient('L').resize((1024, 1024)).convert('RGB')):
            self.assertFalse(self.refused(image), image.getextrema())
        for ink in ('white', 'black'):                                               # a mark on a transparent ground
            mark = flat((0, 0, 0, 0), 'RGBA')
            ImageDraw.Draw(mark).ellipse((312, 312, 712, 712), outline=ink, width=40)
            self.assertFalse(self.refused(mark, place='icon'), ink)


if __name__ == '__main__':
    unittest.main()
