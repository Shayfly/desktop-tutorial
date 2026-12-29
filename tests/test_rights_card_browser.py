"""The rights card (omni_prod/rights_meaning.py) in a real browser at a phone's width, in the three languages: the shipped index.html and app.js run, the API is answered by the
test. Runs in browser-python's `Change screen tests` step (the card stops a build or a change), where a skip fails; v24-ci has no Python playwright and skips it."""
from __future__ import annotations

import unittest

from omni_prod import rights_meaning as RM
from tests.test_game_hero_preview_browser import HAVE_BROWSER, SHOT, _launch, _open

if HAVE_BROWSER:
    from playwright.sync_api import sync_playwright

TEXT = 'שימו את פיקאצ׳ו עצמו על החולצה ועם הלוגו של העסק שלי'


def the_card(basis='model', can_retry=False):
    items = [('exact_use', 'שימו את פיקאצ׳ו עצמו על החולצה', 'פיקאצ׳ו'), ('own_asset', 'הלוגו של העסק שלי', '')]
    return {'digest': RM.digest(TEXT), 'basis': basis, 'version': RM.WORDS_VERSION, 'can_retry': can_retry, 'text': RM.QUESTION,
            'items': [{'i': i, 'kind': k, 'quote': q, 'name': n} for i, (k, q, n) in enumerate(items)]}


SETUP = """([card, messages, change]) => {
    window.answers = []; window.doors = 0; window.requestBriefPlan = async () => {};
    if (!change) { S.build = null; S.plan = { can_build: true, build_contract_id: 'c1', blockers: [], capabilities: [], infrastructure: [], product: { title: 'Game', summary: 's', user_roles: [], data_requirements: [], required_integrations: [] }, dismissed_capabilities: [], clarification_questions: [], phases: [], requirements: [], unavailable_requirements: [] }; }
    else { S.build = { id: 'b0', status: 'ready', evidence: { rights_meaning: { lines: { he: ['נוצרו דמויות מקוריות'], en: ['original made'], ar: ['أصلية'] } } } }; }
    const real = api;
    api = async (path, o) => {
        if (path.endsWith('/rights-answer')) { window.answers.push(o.body); if (window.refuse) { window.refuse = false; throw new ApiError(409, { error: 'rights_answer_refused' }); } return { recorded: {} }; }
        if (o && o.method === 'POST' && (path.endsWith('/builds') || path.includes('/modifications') || path.includes('/modify'))) {
            window.doors += 1; if (window.doors === 1) throw new ApiError(409, { error: 'rights_question', messages, rights: card }); throw new ApiError(400, { error: 'x', message: 'x' }); }
        return real(path, o); };
}"""


@unittest.skipUnless(HAVE_BROWSER, 'Python playwright is required')
class TheRightsCard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = _launch(cls.pw)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def stopped(self, lang='he', **card):
        page, _ = _open(self.browser, lang=lang, width=375)
        page.evaluate(SETUP, [the_card(**card), {k: RM.QUESTION[k]['title'] for k in RM.QUESTION}, False])
        page.evaluate('() => startBuild()')
        page.locator('.rightsCard').first.wait_for()
        return page

    def test_it_is_readable_at_a_phones_width_and_the_build_goes_on_by_itself_after_the_last_answer(self):
        for lang in ('he', 'en', 'ar'):
            with self.subTest(lang):
                page = self.stopped(lang)
                card = page.locator('.rightsCard')
                self.assertEqual(card.count(), 1)
                said = card.inner_text()
                self.assertIn(RM.QUESTION[lang]['title'], said)
                self.assertIn('שימו את פיקאצ׳ו עצמו על החולצה', said)
                self.assertEqual(page.evaluate('() => document.documentElement.scrollWidth - innerWidth'), 0)
                boxes = [b.bounding_box() for b in card.locator('button').all()]
                self.assertEqual(len(boxes), 4)
                self.assertTrue(all(b['height'] >= 44 and b['x'] >= 0 and b['x'] + b['width'] <= 375 for b in boxes), boxes)
                self.assertEqual(card.locator('button', has_text='pressed').count(), 0)
                if SHOT:
                    card.screenshot(path=f'{SHOT}/rights-{lang}.png')
                page.locator('[data-rights="0:original"]').click()
                self.assertEqual((page.evaluate('() => window.answers.length'), page.locator('[data-rights="0:original"]').get_attribute('aria-pressed')), (0, 'true'))
                page.locator('[data-rights="1:holds_right"]').click()
                page.wait_for_function('() => window.doors === 2')
                sent = page.evaluate('() => window.answers')
                self.assertEqual([{k: a[k] for k in ('answers', 'basis', 'lang', 'digest')} for a in sent],
                                 [{'answers': {'0': 'original', '1': 'holds_right'}, 'basis': 'model', 'lang': lang, 'digest': RM.digest(TEXT)}])
                self.assertEqual(page.locator('.rightsCard').count(), 0)
                page.close()

    def test_a_refused_answer_is_said_and_can_be_given_again_and_a_reading_that_failed_can_be_tried_again(self):
        page = self.stopped('he', basis='floor', can_retry=True)
        self.assertIn(RM.QUESTION['he']['failed'], page.locator('.rightsCard').inner_text())
        page.evaluate('() => { window.refuse = true; }')
        for i in (0, 1):
            page.locator(f'[data-rights="{i}:original"]').click()
        page.locator('.rightsCard [role=alert]').wait_for()
        self.assertEqual((page.evaluate('() => window.doors'), page.locator('[data-rights]:disabled').count()), (1, 0))
        page.locator('.rightsCard button', has_text=RM.QUESTION['he']['again']).click()
        page.wait_for_function('() => window.doors === 2')
        page.close()

    def test_the_card_leaves_the_screen_and_says_the_answer_was_kept_when_nothing_can_start_now(self):
        """The plan was asked for again, or the change box was emptied, while the card was open: the card stayed locked with its buttons off."""
        kept = RM.QUESTION['he']['kept']
        page = self.stopped('he')
        page.evaluate('() => { S.plan = { ...S.plan, can_build: false }; }')
        page.locator('[data-rights="0:original"]').click()
        page.locator('[data-rights="1:original"]').click()
        page.wait_for_function('() => !document.querySelector(".rightsCard")')
        self.assertEqual((page.locator('#planMsg').inner_text(), page.evaluate('() => window.doors')), (kept, 1))
        page.close()
        page, _ = _open(self.browser, lang='he', width=375)
        page.evaluate(SETUP, [the_card(), {k: RM.QUESTION[k]['title'] for k in RM.QUESTION}, True])
        page.evaluate("""card => { $('modifyPanel').hidden = false; $('followup').value = ''; S.rightsWaiting = { project: S.projectId, change: true, extra: null, card, picked: {}, error: '' };
                               S.mod = { status: 'RIGHTS' }; renderMod(); }""", the_card())
        for i in (0, 1):
            page.evaluate('i => document.querySelector(`#modifyState [data-rights="${i}:original"]`).click()', i)
        page.wait_for_function('() => !document.querySelector("#modifyState .rightsCard")')
        self.assertEqual((page.evaluate("() => $('modifyState').textContent"), page.evaluate('() => window.doors')), (kept, 0))
        page.close()

    def test_the_result_says_that_original_ones_were_made(self):
        page, _ = _open(self.browser, lang='he', width=375)
        self.assertEqual(page.evaluate("() => [rightsLines({ rights_meaning: { lines: { he: ['א'], en: ['b'] } } }), rightsLines({}), rightsLines(null)]"), [['א'], [], []])
        page.close()


if __name__ == '__main__':
    unittest.main()
