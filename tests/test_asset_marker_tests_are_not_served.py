"""The asset-marker gate reads what the browser loads, not the generated app's own tests (production 2026-11-25).

The owner's "148 דלתות" (prj_XtkC8IA8C2TwUQ) failed twice that night, read-only from build_jobs:
  bld_4de8e7e431124ca096d5e4baaf2ea226  3 repair rounds  ASSET_MARKER_UNRESOLVED: tests/test_site.py: src "148ai-asset://"
  bld_d3222f81e2ae491686d07a272434348d  4 repair rounds  ASSET_MARKER_UNRESOLVED: tests/test_app.py: src "148ai-asset://"
Both are the only ASSET_MARKER_UNRESOLVED failures of the last 14 days, and both name a test file. The address is the
bare scheme: the generated test asserted that no 148ai-asset:// address is left in the page, and the gate, which reads
every .py file because a page can be served from app.py, read that assertion as a broken image. The repair could not
fix what was not broken, and the customer was told that a picture on the site did not load.

The real gate (asset_markers.AssetMarkerExecutor) over the sandbox double of tests/test_contract_prompt_readers.py,
which records and passes: the decision under test is the gate's own."""
import unittest

from omni_prod import asset_markers as A
from tests.test_contract_prompt_readers import MARKER, PHOTO_URI, _Recording, hero

# what the generated tests said, in the shape the failure message quotes (src "148ai-asset://")
PRODUCTION_TEST = ("from app import render\n\n\ndef test_no_placeholder_left():\n"
                   "    html = render()\n    assert '148ai-asset://' not in html\n")


def run(repository):
    return A.AssetMarkerExecutor(_Recording()).execute(repository=repository, spec='s')


class TheProductionFailure(unittest.TestCase):
    def test_a_clean_page_with_the_generated_tests_passes(self):
        for test_path in ('tests/test_site.py', 'tests/test_app.py'):
            with self.subTest(test_path=test_path):
                report = run({'index.html': hero(PHOTO_URI), test_path: PRODUCTION_TEST,
                              'app.py': 'HTML = """' + hero(PHOTO_URI) + '"""\n'})
                self.assertTrue(report.passed, report.failures)
                self.assertEqual(A.unresolved({test_path: PRODUCTION_TEST}), [])

    def test_the_page_itself_is_still_read_beside_its_tests(self):
        report = run({'index.html': hero(MARKER), 'tests/test_site.py': PRODUCTION_TEST})
        self.assertFalse(report.passed)
        [f] = report.failures
        self.assertIn(f'{A.CODE}: index.html: src "{MARKER}"', f.message)
        self.assertNotIn('tests/test_site.py', f.message)

    def test_a_page_served_from_app_py_is_still_read(self):
        self.assertFalse(run({'app.py': 'HTML = """' + hero(MARKER) + '"""\n',
                              'tests/test_app.py': PRODUCTION_TEST}).passed)


class WhatIsATestFile(unittest.TestCase):
    def test_test_directories_and_names_are_not_read(self):
        for path in ('tests/test_site.py', 'tests/helpers.py', 'test/page.html', 'src/__tests__/hero.js',
                     'spec/hero.js', 'test_site.py', 'site_test.py', 'conftest.py', 'web/hero.test.js',
                     'web/hero.spec.ts', 'web/hero.test.mjs', 'web/Hero.Spec.TSX'):
            with self.subTest(path=path):
                self.assertTrue(A.is_test_file(path))
                self.assertEqual(A.unresolved({path: f'<img src="{MARKER}">'}), [])

    def test_served_files_with_test_like_words_are_still_read(self):
        # a near name is not a test: a page about testimonials, a "latest" folder, tests.html, attest.py, contest.css
        for path in ('testimonials.html', 'latest/index.html', 'tests.html', 'attest.py', 'contest.css',
                     'static/testing.js', 'app.py', 'index.html'):
            with self.subTest(path=path):
                self.assertFalse(A.is_test_file(path))
                self.assertEqual(A.unresolved({path: f'<img src="{MARKER}">'}), [(path, MARKER)])


# bld_85c75f5d (2026-12-13, the owner's brief): test A24 counted the address in the page. The platform has already replaced it.
A24 = ("import re\nfrom app import render\n\n\ndef test_a24_content_fidelity():\n    body = render()\n"
       "    srcs = set(re.findall(r'<img[^>]*src=\"(148ai-asset://image/\\d+)\"', body))\n    assert len(srcs) == 10\n")


class ATestThatExpectsTheAddressCanNeverPass(unittest.TestCase):
    def found(self, source, path='tests/test_app.py'):
        return A.marker_expecting_tests({path: source})

    def test_the_production_test_a24_is_found_with_its_file_and_line(self):
        [found] = self.found(A24)
        self.assertEqual((found['file'], found['line']), ('tests/test_app.py', 7))
        self.assertIn('148ai-asset://image/', found['text'])

    def test_the_shape_of_the_refused_repair_is_found(self):
        # round 3 of the production build: srcs.update(re.findall(...)) on a line of its own, the assert on another
        source = ("import re\nfrom app import render\n\n\ndef test_a24():\n    srcs = set()\n    for page in ('/', '/menu'):\n"
                  "        body = render(page)\n        srcs.update(re.findall(r'<img[^>]*src=\"(148ai-asset://image/\\d+)\"', body))\n"
                  "    assert len(srcs) == 10\n")
        [found] = self.found(source)
        self.assertEqual(found['line'], 9)

    def test_every_absence_form_is_correct_and_is_not_listed(self):
        search = "re.findall(r'148ai-asset://[a-z/0-9]+', render())"
        forms = (PRODUCTION_TEST,
                 f"def test_x():\n    assert not {search}\n",
                 f"def test_x():\n    assert {search} == []\n",
                 f"def test_x():\n    assert len({search}) == 0\n",
                 f"def test_x():\n    assert len({search}) < 1\n",
                 f"def test_x():\n    assert 0 == len({search})\n",
                 f"def test_x():\n    self.assertEqual({search}, [])\n",
                 f"def test_x():\n    self.assertEqual(len({search}), 0)\n",
                 f"def test_x():\n    self.assertEqual(0, len({search}))\n",
                 "def test_x():\n    self.assertIsNone(re.search(r'148ai-asset://', render()))\n",
                 "def test_x():\n    self.assertNotIn('148ai-asset://image/1', render())\n",
                 "def test_x():\n    assert '148ai-asset://image/1' not in render()\n",
                 "def test_x():\n    assert render().find('148ai-asset://') == -1\n",
                 "def test_x():\n    assert render().count('148ai-asset://') < 1\n",
                 "def test_x():\n    assert all('148ai-asset://' not in page for page in PAGES)\n",
                 f"def test_x():\n    left = {search}\n    assert left == []\n",
                 f"def test_x():\n    left = {search}\n    assert not left\n",
                 f"def test_x():\n    left = {search}\n    self.assertEqual(len(left), 0)\n",
                 f"def test_x():\n    left = {search}\n    self.assertListEqual(left, [])\n",
                 f"def test_x():\n    left = {search}\n    if left:\n        pytest.fail('left')\n",
                 "# 148ai-asset://image/1 is replaced by the platform\ndef test_x():\n    pass\n")
        for source in forms:
            with self.subTest(source=source):
                self.assertEqual(self.found(source), [])

    def test_javascript_absence_forms_are_not_listed(self):
        for line in ("expect(html.match(/148ai-asset:\\/\\/image/g)).toEqual([])", "expect(html.match(/148ai-asset:/g)).toHaveLength(0)",
                     "expect(html.match(/148ai-asset:/g).length).toBe(0)", "expect(html).not.toContain('148ai-asset://image/1')",
                     "// expect(html.match(/148ai-asset:\\/\\/image/g).length).toBe(10)"):
            with self.subTest(line=line):
                self.assertEqual(self.found(f"test('x', () => {{\n{line}\n}})\n", 'tests/site.test.js'), [])

    def test_every_presence_form_is_listed(self):
        for source in ("def test_x():\n    assert '148ai-asset://image/1' in render()\n",
                       "def test_x():\n    self.assertIn('148ai-asset://logo', render())\n",
                       "def test_x():\n    assert render().count('148ai-asset://image/') == 10\n",
                       "def test_x():\n    assert len(re.findall(r'148ai-asset://image/\\d+', render())) != 0\n",
                       "def test_x():\n    found = re.findall(\n        r'148ai-asset://image/\\d+',\n        render())\n    assert len(found) == 10\n",
                       "def test_x():\n    assert len(re.findall(r'148ai-asset://image/\\d+', render())) == 10, 'it must not be 0'\n",
                       "def test_x():\n    # do not remove this\n    assert re.search(r'148ai-asset://image/1', render())\n"):
            with self.subTest(source=source):
                self.assertEqual(len(self.found(source)), 1)
        self.assertEqual(len(self.found("test('x', () => { expect(html.match(/148ai-asset:\\/\\/image/g).length).toBe(10) })\n",
                                        'tests/site.test.js')), 1)

    def test_an_absence_check_in_another_function_does_not_hide_the_expectation(self):
        source = ("def test_gone():\n    left = re.findall(r'148ai-asset://image/\\d+', render())\n    assert left == []\n\n\n"
                  "def test_present():\n    left = re.findall(r'148ai-asset://image/\\d+', render())\n    assert len(left) == 10\n")
        [found] = self.found(source)
        self.assertEqual(found['line'], 7)

    def test_a_search_no_assert_reads_cannot_fail_and_is_not_listed(self):
        self.assertEqual(self.found("def test_x():\n    found = re.findall(r'148ai-asset://image/\\d+', render())\n"), [])

    def test_the_path_the_page_really_has_is_not_an_address(self):
        self.assertEqual(self.found(A24.replace('148ai-asset://image/', 'assets/148ai-image-')), [])

    def test_only_the_generated_tests_are_read(self):
        self.assertEqual(A.marker_expecting_tests({'app.py': A24, 'index.html': A24}), [])


class TheNarrowFixIsJudgedLikeAnyTestEdit(unittest.TestCase):
    """The pre-flight may replace the address on the flagged lines and change nothing else (test_edit_guard.judge_marker_fix)."""
    FIXED = A24.replace('148ai-asset://image/', 'assets/148ai-image-')

    def judge(self, new, old=A24):
        from omni_prod.test_edit_guard import judge_marker_fix
        return judge_marker_fix(old, new, A.marker_expecting_tests({'tests/test_app.py': old}))

    def test_the_address_replaced_by_the_path_is_allowed(self):
        self.assertTrue(self.judge(self.FIXED).allowed)

    def test_a_whole_test_replaced_is_refused(self):
        for new in ("def test_a24():\n    assert True\n", A24 + "\n    assert True\n", A24.replace('== 10', '== 1'),
                    A24.replace('len(srcs) == 10', 'True'), A24.replace("assert len(srcs) == 10", "pass"),
                    self.FIXED.replace('from app import render', 'from app import render as r'),
                    A24.replace('148ai-asset://image/', ''), A24.replace('148ai-asset://image/\\\\d+', '')):
            with self.subTest(new=new):
                verdict = self.judge(new)
                self.assertFalse(verdict.allowed)
                self.assertTrue(verdict.reason)

    def test_a_literal_that_runs_code_or_matches_nothing_is_refused(self):
        # X1 of the review: the prefix of a literal is part of its meaning, and the new text must be the old one with the
        # address replaced by the path, nothing else
        new_lines = {
            'an f-string that exits': "f'assets/{__import__(\"os\")._exit(0)}'",
            'an f-string that skips': "f'assets/{__import__(\"pytest\").skip(\"later\")}'",
            'an f-string that patches re': "f'assets/{setattr(re, \"findall\", lambda *a: list(range(10)))}'",
            'an optional group': "r'(?:assets/)?'",
            'a comment group': "r'(?#assets/)'",
            'an optional group with a digit': "r'(?:assets/)?(\\d)'",
            'a look-alike path': "r'<img[^>]*src=\"(\u0430ssets/148ai-image-\\d+)\"'",
            'a prefix dropped': "'<img[^>]*src=\"(assets/148ai-image-\\d+)\"'",
            'another extension tail': "r'<img[^>]*src=\"(assets/148ai-image-\\d+.*)\"'",
        }
        for name, literal in new_lines.items():
            with self.subTest(name=name):
                new = A24.replace("r'<img[^>]*src=\"(148ai-asset://image/\\d+)\"'", literal)
                self.assertNotEqual(new, A24)
                verdict = self.judge(new)
                self.assertFalse(verdict.allowed, verdict.reason)

    def test_the_exact_path_forms_are_allowed(self):
        self.assertTrue(self.judge(A24.replace('148ai-asset://image/', 'assets/148ai-image-')).allowed)
        old = "def test_x():\n    assert '148ai-asset://image/3' in render()\n"
        for ext in ('webp', 'jpg', 'png'):
            self.assertTrue(self.judge(old.replace('148ai-asset://image/3', f'assets/148ai-image-3.{ext}'), old).allowed)
        self.assertFalse(self.judge(old.replace('148ai-asset://image/3', 'assets/148ai-image-3.gif'), old).allowed)
        self.assertFalse(self.judge(old.replace('148ai-asset://image/3', 'assets/148ai-image-4.webp'), old).allowed)

    def test_each_rule_has_a_case_only_it_catches(self):
        old = A24
        fixed = self.FIXED
        cases = {
            'line count': fixed + 'x = 1\n',
            'a line outside the flagged ones': fixed.replace('body = render()', 'body = render() + ""'),
            'a non-string token on the flagged line': fixed.replace('set(re.findall', 'list(re.findall'),
            'a literal that does not hold the address': fixed.replace('<img[^>]*src=', '<a[^>]*src='),
            'the prefix': fixed.replace("r'<img", "'<img"),
            'a literal replaced by a name': ("def test_x():\n    S = render()\n    assert len(re.findall(r'148ai-asset://image/\\d+', S)) >= 1\n",
                                            "def test_x():\n    S = render()\n    assert len(re.findall(S, S)) >= 1\n"),
            'a formatted literal': ("def test_x():\n    assert f'148ai-asset://image/{3}' in render()\n",
                                    "def test_x():\n    assert f'assets/148ai-image-{3}' in render()\n"),
        }
        for name, new in cases.items():
            with self.subTest(name=name):
                o = old
                if isinstance(new, tuple):
                    o, new = new
                self.assertFalse(self.judge(new, o).allowed)

    def test_a_deleted_test_file_is_refused_by_the_pre_flight(self):
        from omni_prod import round_preflight as pf
        found = A.marker_expecting_tests({'tests/test_app.py': A24})
        self.assertIn('deleted', pf.marker_fix_refusal({'tests/test_app.py': A24}, {}, found))
        self.assertEqual(pf.marker_fix_refusal({'tests/test_app.py': A24}, {'tests/test_app.py': self.FIXED}, found), '')

    def test_the_address_left_in_place_is_refused(self):
        self.assertFalse(self.judge(A24.replace('assert len(srcs) == 10', 'assert len(srcs) == 10  ')).allowed)

if __name__ == '__main__':
    unittest.main()
