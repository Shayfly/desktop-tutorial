"""A hero drawn as an inline SVG where the planned image belongs fails the build (production bld_28fdcdc4, 2026-11-30).

The skill allowed "an inline SVG / CSS background"; the code model drew a vector hero and the blocks_empty / design_minimum probes
count <svg> as media. The real GeneratedImagesExecutor is the check; only the code model's executor is a stub that passes."""
from __future__ import annotations

import unittest

from omni_prod import generated_images as G
from omni_prod import skills_runtime
from omni_prod.autonomous_core import ExecutionReport

HERO_IMAGE = G.GeneratedImage(index=1, requirement_id='cap-media-image-generate', purpose='hero/brand visual',
                              mime='image/png', width=64, height=36, sha256='a' * 64, alt='גביעי גלידה', data=b'x')
BIG_SVG = '<svg viewBox="0 0 800 400" width="800" height="400"><circle cx="400" cy="200" r="150"/></svg>'
SVG_HERO = f'<html><body><section class="hero"><h1>גלידה</h1>{BIG_SVG}</section><section><p>עוד</p></section></body></html>'
IMG_HERO = ('<html><body><section class="hero"><h1>גלידה</h1><img src="148ai-asset://image/1" alt="גביעי גלידה">'
            '</section></body></html>')


class Passing:
    def execute(self, *, repository, spec):
        return ExecutionReport(True, (), 'ok')


class AHeroDrawnAsAnSvgFailsTheBuild(unittest.TestCase):
    def run_executor(self, html, main=('cap-media-image-generate',)):
        return G.GeneratedImagesExecutor(Passing(), [HERO_IMAGE], frozenset(main)).execute(
            repository={'index.html': html}, spec=None)

    def test_a_vector_hero_without_the_image_fails_and_says_why(self):
        report = self.run_executor(SVG_HERO)
        self.assertFalse(report.passed)
        self.assertEqual([f.acceptance_id for f in report.failures], [G.ACCEPTANCE_ID])
        self.assertIn('inline <svg>', report.failures[0].message)
        self.assertIn('148ai-asset://image/1', report.failures[0].message)

    def test_the_image_in_the_hero_passes(self):
        self.assertTrue(self.run_executor(IMG_HERO).passed)

    def test_a_small_glyph_in_the_hero_is_not_a_drawing(self):
        glyph = '<svg width="24" height="24" viewBox="0 0 24 24"><path d="M1 1"/></svg>'
        html = f'<section class="hero"><h1>גלידה</h1>{glyph}</section>'
        self.assertFalse(G.hero_svg_stands_in({'index.html': html}))
        self.assertTrue(G.hero_svg_stands_in({'index.html': SVG_HERO}))
        self.assertFalse(G.hero_svg_stands_in({'index.html': IMG_HERO}))

    def test_a_missing_image_with_no_drawing_keeps_its_own_message(self):
        report = self.run_executor('<html><body><section class="hero"><h1>גלידה</h1></section></body></html>')
        self.assertFalse(report.passed)
        self.assertNotIn('inline <svg>', report.failures[0].message)

    def test_the_skill_no_longer_allows_a_vector_hero_beside_a_provided_image(self):
        guidance = skills_runtime.LANDING_CONVERSION.guidance
        self.assertNotIn('the provided image, or an inline SVG / CSS background', guidance)
        self.assertIn('never an inline SVG', guidance)


if __name__ == '__main__':
    unittest.main()
