"""Generated art (hero cartoon, stage backgrounds) in a real Chromium: the kit keys the green out of the hero and draws the sprite and the
backdrop, and the probe reports art that does not load or is never drawn. Browser-only: runs in browser-python's `game-free` job."""
from __future__ import annotations

import io
import json
import unittest

from PIL import Image

from omni_prod.game_free import assemble
from omni_prod.game_free import probe as P
from tests.test_game_free_browser import HAVE_BROWSER, kinds
from tests.test_game_free_browser import declared


def png(bg, fg, size=(120, 160)):
    img = Image.new('RGB', size, bg)
    img.paste(fg, (30, 30, 90, 150))
    out = io.BytesIO()
    img.save(out, format='PNG')
    return out.getvalue()


HERO, STAGE = png((0, 255, 0), (200, 40, 40)), png((60, 120, 200), (250, 220, 90), (320, 180))
FILES = {'assets/148ai-hero-1.png': HERO, 'assets/148ai-stage-1.png': STAGE, 'assets/148ai-stage-2.png': STAGE}
ART = {'hero': 'assets/148ai-hero-1.png', 'stages': ['assets/148ai-stage-1.png', 'assets/148ai-stage-2.png']}


def game(draw):
    return ("Studio.game({ title: 't', lang: 'en', texts: { start: 'Press space or tap to play this test game', win: 'won', lose: 'lost' }, "
            "theme: { bg: '#123456', text: '#ffffff', accent: '#ffcc00' }, controls: { pointer: 'drag' }, init: function (g) { g.state.x = 50; }, "
            "update: function (g, dt, input) { g.state.x += input.dx || 0; }, "
            "draw: function (g, c) { c.fillStyle = '#204060'; c.fillRect(0, 0, g.W, g.H); " + draw + " c.fillStyle = '#ffcc00'; c.fillRect(g.state.x, 100, 60, 60); } });")


USING = "Studio.art.backdrop(c, g, g.stage(0), { parallax: 0.2 }); Studio.art.sprite(c, g.hero(), g.W / 2, g.H * 0.8, g.H * 0.3, { face: 1 });"


def run(code, files=FILES, art=ART):
    code = declared(code).replace('input.dx || 0', 'input.pointer.dx')       # the fixture declares its playing area and moves with the finger, as a game written for the prompt does
    return P.probe_html(assemble.build_page(code, title='t', lang='en', art=art), files=files, passes=('computer', 'phone'))


PIC, FILL = "Studio.art.backdrop(c, g, g.stage(0), { parallax: 0.2 }); ", "c.fillStyle = '#204060'; c.fillRect(0, 0, g.W, g.H); "


def rect(style, x, y, w, h):
    return f"c.fillStyle = '{style}'; c.fillRect(g.W * {x}, g.H * {y}, g.W * {w}, g.H * {h}); "


def spin(angle, x, y, w, h):
    return f"c.save(); c.translate(g.W / 2, g.H / 2); c.rotate({angle}); c.fillStyle = '#884400'; c.fillRect({x}, {y}, {w}, {h}); c.restore(); "


def holed(box):
    """The stage picture with one see-through box."""
    img, out = Image.new('RGBA', (320, 180), (60, 120, 200, 255)), io.BytesIO()
    img.paste((0, 0, 0, 0), box)
    img.save(out, format='PNG')
    return out.getvalue()



@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheGeneratedArt(unittest.TestCase):
    def test_a_game_that_draws_its_hero_and_backdrop_has_no_art_finding(self):
        r = run(game(USING))
        self.assertFalse({'art_not_loaded', 'art_unused'} & kinds(r), r['findings'])
        art = r['measures']['computer']['art']
        self.assertTrue(art['hero']['loaded'] and art['hero']['draws'] > 0, art)
        self.assertEqual(art['stages']['loaded'], 2)
        self.assertGreater(art['stages']['draws'], 0)

    def test_a_world_filled_with_code_while_generated_art_is_on_is_warned_never_refused(self):
        """Owner 2026-12-21: with generated art on, a big fillRect in the game's own draw() (a floor, a wall, a backdrop) is warned as world_drawn_in_code."""
        r = run(game(USING + " c.fillStyle = '#884400'; c.fillRect(0, g.H * 0.7, g.W, g.H * 0.3);"))          # over the picture: the fill below it is covered, and nobody sees it
        warned = r['measures']['computer'].get('art_warnings') or []
        self.assertTrue(any(w.startswith('world_drawn_in_code') for w in warned), r['measures']['computer'])
        self.assertGreaterEqual(r['measures']['computer']['world_code']['big_rects'], 1)
        self.assertNotIn('world_drawn_in_code', kinds(r))          # a warning in the measures, not a finding: the build goes on

    def test_a_game_that_draws_only_pictures_has_no_world_warning(self):
        only_pictures = ("Studio.game({ title: 't', lang: 'en', texts: { start: 'Press space or tap to play this test game', win: 'won', lose: 'lost' }, "
                         "theme: { bg: '#123456', text: '#ffffff', accent: '#ffcc00' }, controls: { pointer: 'drag' }, init: function (g) { g.state.x = 50; }, "
                         "update: function (g, dt, input) { g.state.x += input.dx || 0; }, "
                         "draw: function (g, c) { " + USING + " c.fillStyle = '#ffcc00'; c.fillRect(g.state.x, 100, 60, 60); } });")
        r = run(only_pictures)
        self.assertFalse(r['measures']['computer'].get('art_warnings'), r['measures']['computer'])
        self.assertEqual(r['measures']['computer']['world_code']['big_rects'], 0)

    def test_a_game_with_no_generated_art_gets_no_world_warning(self):
        r = P.probe_html(assemble.build_page(declared(game('')).replace('input.dx || 0', 'input.pointer.dx'), title='t', lang='en'), passes=('computer',))
        self.assertFalse(r['measures']['computer'].get('art_warnings'))

    def test_a_game_with_no_generated_art_is_not_wrapped_even_when_it_fills_the_whole_canvas(self):
        """A game without generated art is the same game as before this task: its canvas fillRect is the browser's own (no own property), and a game with art has the wrapper."""
        from playwright.sync_api import sync_playwright
        big = declared(game("c.fillStyle = '#336699'; c.fillRect(0, 0, 960, 540);")).replace('input.dx || 0', 'input.pointer.dx')
        out = {}
        for name, art in (('plain', None), ('art', ART)):
            html = assemble.build_page(big, title='t', lang='en', art=art) if art else assemble.build_page(big, title='t', lang='en')
            with sync_playwright() as p:
                b = P._launch(p)
                try:
                    page = b.new_page()
                    page.set_content(html)
                    page.wait_for_function('() => window.__studio !== undefined', timeout=10000)
                    out[name] = page.evaluate("() => Object.prototype.hasOwnProperty.call(document.getElementById('game').getContext('2d'), 'fillRect')")
                finally:
                    b.close()
        self.assertEqual(out, {'plain': False, 'art': True})

    def test_a_game_that_never_draws_the_generated_art_is_reported(self):
        self.assertIn('art_unused', kinds(run(game(''))))

    def test_art_that_does_not_load_is_reported(self):
        self.assertIn('art_not_loaded', kinds(run(game(USING), files={**FILES, 'assets/148ai-hero-1.png': b'not an image'})))

    def test_a_hero_drawn_one_unit_tall_far_off_the_canvas_does_not_count_as_used(self):
        """What is enforced: the hero's draw counts only when its centre is on the canvas and it is at least 5% of the canvas height; a backdrop at least half the width.
        What is NOT: that the hero is the player or fits the story; that stays for the visual reviewer."""
        r = run(game("Studio.art.backdrop(c, g, g.stage(0), { parallax: 0.2 }); Studio.art.sprite(c, g.hero(), -5000, -5000, 1, { face: 1 });"))
        self.assertIn('art_unused', kinds(r), r['findings'])

    def test_a_tiny_backdrop_does_not_count_as_used_and_a_real_one_does(self):
        r = run(game("c.drawImage(g.stage(0), 0, 0, 4, 4); Studio.art.sprite(c, g.hero(), g.W / 2, g.H * 0.8, g.H * 0.3, { face: 1 });"))
        self.assertIn('art_unused', kinds(r), r['findings'])
        self.assertNotIn('art_unused', kinds(run(game(USING))))

    # 2026-12-25: the kit counts what the player still sees of the game's own fills when draw() ends. One page plays every case, one after the other.
    def warned(self, cases, files=FILES):
        """The names of the cases that the probe would warn about (world_code.big_rects grew while they were drawn)."""
        from playwright.sync_api import sync_playwright
        draws = '{' + ', '.join(f'{json.dumps(n)}: function (g, c) {{ {d} }}' for n, d in cases.items()) + '}'
        code = declared(game('').replace(FILL, f"var D = {draws}; if ('the case') D['the case'](g, c); ")).replace('input.dx || 0', 'input.pointer.dx')
        html, out, errors = assemble.build_page(code, title='t', lang='en', art=ART).replace("'the case'", 'window.__case'), [], []          # chosen by the test; the drawing itself passed the guard

        def serve(route):
            name = route.request.url.split('game.test/', 1)[1]
            route.fulfill(body=files[name], content_type='image/png') if name in files else route.fulfill(body=html, content_type='text/html') if not name else route.fulfill(status=404, body='')
        with sync_playwright() as p:
            b = p.chromium.launch()
            page = b.new_page(viewport={'width': 1280, 'height': 720})
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.route('**/*', serve)
            page.goto('http://game.test/', wait_until='load')
            page.wait_for_timeout(300)
            page.keyboard.press('Space')
            page.wait_for_function("() => window.__studio.stats().status === 'playing'")
            for name in cases:
                page.evaluate("""n => new Promise(ok => { window.__case = n; let k = 0; const f = () => ++k < 4 ? requestAnimationFrame(f) : ok(); requestAnimationFrame(f); })""", name)          # the frame that was under way is over
                before = page.evaluate("() => window.__studio.worldCode().big_rects")
                page.evaluate("() => new Promise(ok => { let k = 0; const f = () => ++k < 6 ? requestAnimationFrame(f) : ok(); requestAnimationFrame(f); })")
                if page.evaluate("() => window.__studio.worldCode().big_rects") > before:
                    out.append(name)
            b.close()
        self.assertEqual(errors, [])
        return out

    def test_what_is_covered_and_what_only_tints_is_not_warned(self):
        """A safety fill under the picture (all seven false alarms E03 measured) and Studio.art.vignette, which the prompt recommends."""
        cases = {'covered': FILL + PIC, 'covered by a plain picture': FILL + "c.drawImage(g.stage(0), 0, 0, g.W, g.H); ", 'covered by a part of a picture': FILL + "c.drawImage(g.stage(0), 5, 5, 20, 20, 0, 0, g.W, g.H); ",
                 'covered by a mirrored picture': FILL + "c.save(); c.translate(g.W, 0); c.scale(-1, 1); c.drawImage(g.stage(0), 0, 0, g.W, g.H); c.restore(); ", 'covered from the right corner': FILL + "c.drawImage(g.stage(0), g.W, g.H, -g.W, -g.H); ",
                 'vignette': PIC + 'Studio.art.vignette(c, g, 0.6); ', 'night': PIC + rect('rgba(0, 0, 40, 0.4)', 0, 0, 1, 1), 'faint': PIC + "c.save(); c.globalAlpha = 0.3; " + FILL + "c.restore(); ",
                 'light': PIC + "c.save(); c.globalCompositeOperation = 'lighter'; " + rect('#222200', 0, 0, 1, 1) + "c.restore(); ", 'glow': PIC + "var q = c.createRadialGradient(g.W / 2, g.H / 2, 0, g.W / 2, g.H / 2, 200); q.addColorStop(0, '#ffdd88'); q.addColorStop(1, 'rgba(255, 221, 136, 0)'); c.fillStyle = q; c.fillRect(g.W / 2 - 200, g.H / 2 - 200, 400, 400); ",
                 'small': PIC + rect('#884400', 0.4, 0.4, 0.2, 0.2), 'nothing': PIC}
        self.assertEqual(self.warned(cases), [])

    def test_what_the_player_sees_drawn_in_code_is_warned(self):
        lamps = "for (var i = 0; i < 3; i++) { var x = g.W * (i + 0.5) / 3, q = c.createRadialGradient(x, g.H * 0.8, 0, x, g.H * 0.8, 170); q.addColorStop(0, 'rgba(255,220,120,.4)'); q.addColorStop(1, 'rgba(255,220,120,0)'); c.fillStyle = q; c.fillRect(x - 170, g.H * 0.8 - 170, 340, 340); } "
        beams = ''.join(rect('rgba(255, 220, 120, 0.2)', k / 4, 0, 0.25, 1) for k in range(4))
        soft = "var q = c.createLinearGradient(0, g.H * 0.5, 0, g.H); q.addColorStop(0, 'rgba(90,50,20,0)'); q.addColorStop(0.1, '#5a3214'); q.addColorStop(1, '#2a1204'); c.fillStyle = q; c.fillRect(0, g.H * 0.5, g.W, g.H * 0.5); "
        tiles = ''.join(rect('#884400', (k % 4) / 4, k // 4 / 3, 0.25, 0.34) for k in range(12)) + "for (var i = 0; i < 12; i++) c.drawImage(g.stage(0), (i % 4) * g.W / 4 + 20, Math.floor(i / 4) * g.H / 3 + 20, 90, 60); "
        cases = {'a world': FILL, 'over the picture': PIC + FILL, 'a thin floor': PIC + rect('#884400', 0, 0.6, 1, 0.085), 'a tiny picture over it': FILL + "c.drawImage(g.stage(0), 0, 0, 4, 4); ",
                 'a faint picture over it': FILL + "c.save(); c.globalAlpha = 0.2; " + PIC + "c.restore(); ", 'a picture beside it': FILL + "c.save(); c.translate(g.W * 0.7, 0); c.drawImage(g.stage(0), 0, 0, g.W, g.H); c.restore(); ",
                 'only see-through': rect('rgba(0, 80, 120, 0.5)', 0, 0, 1, 1), 'the sky of the kit': "Studio.art.sky(c, g, 'day', g.time); ", 'a floor under lamps': PIC + rect('#884400', 0, 0.8, 1, 0.2) + lamps, 'a floor under beams': PIC + rect('#884400', 0, 0.7, 1, 0.3) + beams,
                 'a floor under the vignette': PIC + rect('#884400', 0, 0.59, 1, 0.1) + 'Studio.art.vignette(c, g, 0.4); ', 'a floor in two halves': PIC + rect('#884400', -0.5, 0.85, 1, 0.15) + rect('#884400', 0.5, 0.85, 1, 0.15), 'a wall of tiles': tiles,
                 'almost opaque': PIC + rect('rgba(40, 30, 60, 0.85)', 0, 0, 1, 1), 'almost opaque by alpha': PIC + "c.save(); c.globalAlpha = 0.9; " + FILL + "c.restore(); ", 'a floor with a soft edge': PIC + soft}
        self.assertEqual(self.warned(cases), list(cases))

    def test_a_turned_fill_counts_as_it_did(self):
        """Main measured a fill by the straight part of its transform. A quarter turn was never counted; that is not a new warning today either."""
        self.assertEqual(self.warned({'a quarter': PIC + spin('Math.PI / 2', 0, '-g.W / 2', 'g.H / 2', 'g.W'), 'a little': PIC + spin(0.1, '-g.W / 2', 0, 'g.W', 'g.H / 2')}), ['a little'])

    def test_a_bar_for_the_score_and_a_picture_that_nearly_covers_are_not_warned(self):
        """Three of the false alarms that were left, found by the review of 2026-12-25."""
        bar = rect('#101820', 0, 0, 1, 0.12) + "c.fillStyle = '#ffffff'; c.fillText('Score 10', g.W * 0.1, g.H * 0.08); "
        cases = {'a bar with the score': PIC + bar, 'a picture at 0.9': FILL + "c.save(); c.globalAlpha = 0.9; " + PIC + "c.restore(); ", 'a picture with a clear corner': FILL + "if (g.stage(1)) c.drawImage(g.stage(1), 0, 0, g.W, g.H); "}
        self.assertEqual(self.warned(cases, {**FILES, 'assets/148ai-stage-2.png': holed((0, 0, 30, 20))}), [])
        self.assertEqual(self.warned({'the solid part of a picture with a hole': FILL + "if (g.stage(1)) c.drawImage(g.stage(1), 160, 0, 160, 180, 0, 0, g.W, g.H); "}, {**FILES, 'assets/148ai-stage-2.png': holed((0, 0, 110, 180))}), [])

    def test_what_only_looks_like_a_bar_a_tint_or_a_picture_is_warned(self):
        sky = "var q = c.createRadialGradient(g.W / 2, g.H / 2, 0, g.W / 2, g.H / 2, g.W); q.addColorStop(0, '#88aaff'); q.addColorStop(0.5, 'rgba(60, 90, 180, 0.6)'); q.addColorStop(1, '#203060'); c.fillStyle = q; c.fillRect(0, 0, g.W, g.H); "
        word = "c.fillStyle = '#ffffff'; c.fillText('Level 1', g.W * 0.1, g.H * {}); "
        cases = {'a floor by source-atop': PIC + "c.save(); c.globalCompositeOperation = 'source-atop'; " + rect('#884400', 0, 0.7, 1, 0.3) + "c.restore(); ", 'a round sky with one thinner stop': PIC + sky,
                 'a strip without a text': PIC + rect('#101820', 0, 0, 1, 0.12), 'a floor with a text': PIC + rect('#884400', 0, 0.85, 1, 0.15) + word.format(0.95), 'half the screen with a text': PIC + rect('#335577', 0, 0, 1, 0.5) + word.format(0.1),
                 'a text beside the strip': PIC + rect('#101820', 0, 0, 1, 0.12) + word.format(0.5), 'a picture with a large hole': FILL + "if (g.stage(1)) c.drawImage(g.stage(1), 0, 0, g.W, g.H); ", 'its clear part, enlarged': FILL + "if (g.stage(1)) c.drawImage(g.stage(1), 0, 0, 100, 170, 0, 0, g.W, g.H); ",
                 'its hole over the left half, by a negative width': rect('#884400', 0, 0, 0.34, 1) + "if (g.stage(1)) c.drawImage(g.stage(1), g.W, 0, -g.W, g.H); ", 'the same by a negative cut': rect('#884400', 0, 0, 0.34, 1) + "if (g.stage(1)) c.drawImage(g.stage(1), 320, 0, -320, 180, 0, 0, g.W, g.H); ",
                 'a strip that ends before the text': PIC + rect('#101820', 0, 0, 0.8, 0.12) + "c.fillStyle = '#ffffff'; c.fillText('Level 1', g.W * 0.95, g.H * 0.08); ", 'a strip with an empty text': PIC + rect('#101820', 0, 0, 1, 0.12) + "c.fillText(' ', g.W * 0.1, g.H * 0.08); ",
                 'a high wall with a text': PIC + rect('#335577', 0, 0, 1, 0.2) + word.format(0.1), 'by copy': PIC + "c.save(); c.globalCompositeOperation = 'copy'; " + FILL + "c.restore(); ", 'a picture at 0.6': FILL + "c.save(); c.globalAlpha = 0.6; " + PIC + "c.restore(); "}
        self.assertEqual(self.warned(cases, {**FILES, 'assets/148ai-stage-2.png': holed((0, 0, 110, 180))}), list(cases))
        top = {'its hole at the top, by a negative height': rect('#884400', 0, 0, 1, 0.34) + "if (g.stage(1)) c.drawImage(g.stage(1), 0, g.H, g.W, -g.H); "}
        self.assertEqual(self.warned(top, {**FILES, 'assets/148ai-stage-2.png': holed((0, 0, 320, 70))}), list(top))

    def test_a_picture_that_does_not_load_or_has_holes_covers_nothing(self):
        name, cases = 'assets/148ai-stage-1.png', {'fill, then the picture': FILL + "if (g.stage(0)) { " + PIC + "} "}
        self.assertEqual(self.warned(cases, {**FILES, name: b'not a picture'}), list(cases))
        self.assertEqual(self.warned(cases, {**FILES, name: holed((0, 0, 160, 180))}), list(cases))

    def test_nothing_is_counted_while_the_picture_is_on_its_way(self):
        """The first frames of every game: the fill is there for a moment before its picture is. The server keeps the pictures back until many frames were drawn, so that it does not hang on how fast this machine loads them."""
        from playwright.sync_api import sync_playwright
        code = declared(game('').replace(FILL, FILL + PIC)).replace('input.dx || 0', 'input.pointer.dx')
        html, late = assemble.build_page(code, title='t', lang='en', art=ART), []

        def serve(route):
            name = route.request.url.split('game.test/', 1)[1]
            late.append((route, name)) if name in FILES else route.fulfill(body=html, content_type='text/html') if not name else route.fulfill(status=404, body='')
        with sync_playwright() as p:
            b = p.chromium.launch()
            page = b.new_page(viewport={'width': 1280, 'height': 720})
            page.route('**/*', serve)
            page.goto('http://game.test/', wait_until='commit')
            frames = "n => { const s = window.__studio && window.__studio.stats(); return s && s.frames > n; }"
            page.wait_for_function(frames, arg=20)
            waiting = page.evaluate('() => window.__studio.worldCode().big_rects')
            self.assertEqual(len(late), 3)          # they were asked for, and are still on their way
            for route, name in late:
                route.fulfill(body=FILES[name], content_type='image/png')
            page.wait_for_function("() => window.__studio.worldCode && performance.getEntriesByType('navigation')[0].loadEventEnd > 0")
            page.wait_for_function(frames, arg=page.evaluate('() => window.__studio.stats().frames') + 20)
            there = page.evaluate('() => window.__studio.worldCode().big_rects')
            b.close()
        self.assertEqual((waiting, there), (0, 0))
