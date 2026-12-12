"""The distinctness metric (omni_prod/distinctness.py; plan "natural agents" section 5, PR 1: measure before changing).

Two anchors calibrate it and are asserted here, not trusted: the section library's pages for ten different businesses
(must FAIL: the pages are one template with other words) and three pages written by hand
(must PASS; they are for the same three businesses as the library briefs roaster, carpenter and yoga, written from scratch). The metric also fails closed: a page it cannot read is a failure, a set with no pair is a failure."""
import json
import pathlib
import subprocess
import sys
import unittest

from omni_prod import distinctness as D

ROOT = pathlib.Path(__file__).resolve().parents[1]
FIX = ROOT / 'tests' / 'fixtures' / 'distinctness'
BRIEFS = json.loads((FIX / 'briefs_he.json').read_text(encoding='utf-8'))['briefs']
GOOD = {f.stem: f.read_text(encoding='utf-8') for f in sorted((FIX / 'good').glob('*.html'))}
S = '<style>p{margin:0}</style>'
BAD_PAGES = {'empty': '', 'blank': '   \n ', 'not a string': None, 'no body': '<html><head><title>x</title></head></html>',
             'no element in body': '<html><body>just some loose words in a body</body>%s</html>' % S,
             'no words': '<html><body><div class="a"><div class="b"></div></div></body>%s</html>' % S,
             'no css rule': '<html><body><p class="a">some visible words on a page</p></body></html>',
             'only a script': '<html><body><script>var a = "many words in a script that nobody sees";</script></body>%s</html>' % S}
LIBRARY = D.library_pages(BRIEFS)


def _dims(pairs):
    return {k: [p[k] for p in pairs] for k in ('skeleton', 'css', 'copy', 'palette_delta_e')}


class TheFixtures(unittest.TestCase):
    def test_ten_distinct_hebrew_briefs_and_three_hand_written_pages(self):
        self.assertEqual(len(BRIEFS), 10)
        self.assertEqual(len({b['id'] for b in BRIEFS}), 10)
        self.assertEqual(len({b['business_type'] for b in BRIEFS}), 10)
        for b in BRIEFS:
            self.assertRegex(b['brief'], r'[א-ת]{3}', b['id'])
            self.assertRegex(b['content']['hero']['title'], r'[א-ת]{3}', b['id'])
        self.assertEqual(sorted(GOOD), ['carpenter-workshop', 'coffee-roaster', 'yoga-studio'])
        self.assertEqual(sorted(LIBRARY), sorted(b['id'] for b in BRIEFS))


class TheAnchors(unittest.TestCase):
    def test_the_library_set_fails(self):
        r = D.score(LIBRARY)
        self.assertFalse(r['passed'])
        self.assertEqual((len(r['pairs']), len(r['failed']), r['unparseable']), (45, 45, {}))
        for p in r['pairs']:         # every pair of different businesses shares one skeleton AND one design code
            self.assertIn('skeleton', p['failed'], (p['a'], p['b']))
            self.assertIn('css', p['failed'], (p['a'], p['b']))
        self.assertTrue(all(p['copy'] > 0 for p in r['pairs']))   # copy is reported for every pair

    def test_copy_is_reported_but_never_decides(self):
        footer = '<p>כל הזכויות שמורות לבעלי האתר. האתר נבנה בפלטפורמה של 148AI.</p></body>'
        shared = {k: v.replace('</body>', footer) for k, v in GOOD.items()}
        r = D.score(shared)
        self.assertTrue(r['passed'], r['reasons'])                # one shared sentence does not make a template
        self.assertTrue(all(p['copy'] > 0.02 and 'copy' not in p['failed'] for p in r['pairs']))
        self.assertNotIn('copy_max', D.THRESHOLDS)

    def test_the_hand_written_pages_pass(self):
        r = D.score(GOOD)
        self.assertEqual(r['reasons'], [])
        self.assertTrue(r['passed'])
        self.assertEqual((len(r['pairs']), r['failed'], r['unparseable']), (3, [], {}))

    def test_each_threshold_sits_in_the_gap_between_the_two_anchors(self):
        good, lib, t = _dims(D.score(GOOD)['pairs']), _dims(D.score(LIBRARY)['pairs']), D.THRESHOLDS
        for dim, key in (('skeleton', 'skeleton_max'), ('css', 'css_max')):
            self.assertLess(max(good[dim]), t[key], dim)          # the worst hand-written pair passes
            self.assertLess(t[key], min(lib[dim]), dim)           # the best library pair fails
        self.assertGreater(min(good['palette_delta_e']), t['palette_close_delta_e'])
        self.assertGreater(D.score(LIBRARY)['close_palette_pairs'], D.score(LIBRARY)['close_palette_allowed'])

    def test_the_same_page_twice_is_the_same_page(self):
        page = GOOD['yoga-studio']
        r = D.score({'one': page, 'two': page})
        self.assertFalse(r['passed'])
        p = r['pairs'][0]
        self.assertEqual((p['skeleton'], p['css'], p['copy'], p['palette_delta_e']), (1.0, 1.0, 1.0, 0.0))


class TheMeasure(unittest.TestCase):
    def test_compare_reads_the_css_not_only_the_markup(self):
        a = GOOD['coffee-roaster']
        b = a.replace('#ff6b3d', '#3df08a').replace('ul.beans{', 'ul.beans{outline:1px solid red;')
        m = D.compare(D.signature(a), D.signature(b))
        self.assertEqual(m['skeleton'], 1.0)                      # same markup
        self.assertGreater(m['css'], 0.5)                         # most rules are shared ...
        self.assertLess(m['css'], 1.0)                            # ... and not the same stylesheet
        self.assertGreater(m['palette_delta_e'], 0)               # not the same colours

    def test_a_pair_that_differs_only_in_colour_fails_on_the_palette_alone(self):
        recoloured = (GOOD['coffee-roaster'].replace('#0f1720', '#33261a').replace('#ff6b3d', '#b07a3c')
                      .replace('#24384a', '#f3e7d3'))
        r = D.score({'carpenter': GOOD['carpenter-workshop'], 'roaster': recoloured})
        p = r['pairs'][0]
        self.assertEqual(p['failed'], [])                         # skeleton, css and words are still apart
        self.assertTrue(p['close_palette'])
        self.assertFalse(r['passed'])
        self.assertIn('close palette', ' '.join(r['reasons']))

    def test_a_page_with_no_colour_of_its_own_is_not_distinct_in_colour(self):
        plain = '<html><body><p class="x">alpha beta gamma delta</p></body><style>p{margin:0}</style></html>'
        self.assertEqual(D.signature(plain)['colours'], [])
        self.assertEqual(D.compare(D.signature(plain), D.signature(GOOD['yoga-studio']))['palette_delta_e'], 0.0)

    def test_the_signature_holds_the_parts_the_plan_names(self):
        s = D.signature(GOOD['carpenter-workshop'])
        self.assertEqual(sorted(s), ['classes', 'colours', 'css_rules', 'fonts', 'skeleton', 'words'])
        self.assertIn('ol.steps', s['skeleton'])
        self.assertNotIn('script', ' '.join(s['skeleton']))
        self.assertEqual(s['fonts'], ['alef'])
        self.assertIn('#b07a3c', s['colours'])

    def test_the_same_rule_at_two_breakpoints_is_two_rules(self):
        html = ('<html><body><p class="a">one two three four</p></body><style>p{margin:0}'
                '@media(max-width:600px){p{margin:0}}</style></html>')
        self.assertEqual(len(D.signature(html)['css_rules']), 2)

    def test_words_inside_an_svg_are_not_page_copy(self):
        html = ('<html><body><p>alpha beta gamma</p><svg><text>hidden words inside drawing</text></svg></body>'
                '<style>p{margin:0}</style></html>')
        self.assertEqual(D.signature(html)['words'], ['alpha', 'beta', 'gamma'])

    def test_paper_is_not_a_dominant_colour(self):
        html = ('<html><body><p>one two three four</p></body><style>body{background:#fff;color:#ffffff}'
                'p{background:#fefefe;border:1px solid #ffffff}a{color:#b91c1c}</style></html>')
        self.assertEqual(D.signature(html)['colours'], ['#b91c1c'])

    def test_a_custom_property_colour_counts_through_the_var_that_reads_it(self):
        html = ('<html><body><p class="a">one two three four</p></body><style>:root{--brand:#b91c1c}'
                '.a{color:var(--brand);border:1px solid var(--brand)}</style></html>')
        self.assertEqual(D.signature(html)['colours'], ['#b91c1c'])


class FailClosed(unittest.TestCase):
    def test_a_page_that_cannot_be_read_is_an_error(self):
        for name, bad in BAD_PAGES.items():
            with self.subTest(name), self.assertRaises(D.DistinctnessError):
                D.signature(bad)

    def test_an_unreadable_page_in_a_set_fails_the_set_and_is_named(self):
        for name, bad in BAD_PAGES.items():
            with self.subTest(name):
                r = D.score({**GOOD, 'broken': bad})
                self.assertFalse(r['passed'])                     # the three good pages alone would pass
                self.assertEqual(list(r['unparseable']), ['broken'])
                self.assertIn('cannot be measured', ' '.join(r['reasons']))

    def test_no_pair_is_not_a_pass(self):
        for pages in ({}, {'only': GOOD['yoga-studio']}, {'a': '', 'b': ''}):
            with self.subTest(pages=sorted(pages)):
                r = D.score(pages)
                self.assertFalse(r['passed'])
                self.assertEqual(r['pairs'], [])
                self.assertTrue(r['reasons'])

    def test_a_threshold_that_is_unknown_missing_or_not_a_number_raises(self):
        base = dict(D.THRESHOLDS)
        nan, inf = float('nan'), float('inf')
        for bad in ({**base, 'typo_max': 0.5}, {k: v for k, v in base.items() if k != 'css_max'},
                    {**base, 'css_max': '0.35'}, {**base, 'css_max': True}, {**base, 'css_max': -1}, [], 'x',
                    {**base, 'css_max': nan}, {**base, 'skeleton_max': nan}, {**base, 'skeleton_max': inf},
                    {**base, 'palette_close_delta_e': nan}, {**base, 'css_max': 1.01}, {**base, 'palette_close_share': 2}):
            with self.subTest(bad=bad), self.assertRaises(D.DistinctnessError):
                D.score(GOOD, bad)

    def test_page_names_must_be_strings(self):
        with self.assertRaises(D.DistinctnessError):
            D.score({1: GOOD['yoga-studio'], 'x': GOOD['coffee-roaster']})

    def test_compare_refuses_something_that_is_not_a_signature(self):
        with self.assertRaises(D.DistinctnessError):
            D.compare({'skeleton': []}, D.signature(GOOD['yoga-studio']))


class TheReport(unittest.TestCase):
    def _run(self, *args):
        return subprocess.run([sys.executable, str(ROOT / 'scripts' / 'distinctness_report.py'), *args],
                              capture_output=True, text=True, cwd=ROOT)

    def test_it_prints_one_table_and_the_exit_code_is_the_verdict(self):
        ok = self._run(str(FIX / 'good'))
        self.assertEqual((ok.returncode, ok.stdout.strip().splitlines()[-1]), (0, 'RESULT: PASS'), ok.stderr)
        lib = self._run('--library')
        self.assertEqual(lib.returncode, 1, lib.stderr)
        self.assertIn('pairs 45, too alike 45', lib.stdout)
        self.assertIn('RESULT: FAIL', lib.stdout)

    def test_an_empty_or_missing_folder_is_an_error_not_a_pass(self):
        self.assertEqual(self._run(str(FIX)).returncode, 2)       # briefs_he.json is there, no .html page
        self.assertEqual(self._run(str(FIX / 'nowhere')).returncode, 2)
        self.assertNotEqual(self._run().returncode, 0)


if __name__ == '__main__':
    unittest.main()
