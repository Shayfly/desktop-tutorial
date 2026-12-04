"""Production 2026-12-02 (bld_898aa3a7 and bld_d3f15032): the badge table failed two builds that asked for no badge.

 * "שלושה שלבים עם אייקונים (שיחת היכרות, תוכנית אישית, ליווי שבועי)": the brackets say what each step icon depicts. The table
   read "(שיחת" as a badge and "יווי שבועי)" as an item, and failed six repair rounds ($1.59) on 'the item "יווי שבועי)" is
   not on the page'.
 * the customer's answer "ח״כל הפריטים תזים תמונות" ("all the items ...") was recorded as the one item of the picture list;
   with no badge rule at all the table still demanded that item on the page.

Review of 81476d27: N1 (a badge label in brackets, "אייקון (טבעוני) ללימון-נענע ולתות", lost its rule: the brackets go, the rule
stays), N2 (the generator was told "the finished page is compared to it" when no check was installed: one predicate,
B.binds, for both) and N4 ("all the items" after two asks became "items as text, no pictures": it now means a picture for
each item the customer listed). The production rows are tests/fixtures/template_slots_2026_12_02.json (md5-checked in
tests/test_template_slot_is_missing_input.py).
"""
import json
from pathlib import Path
import types
import unittest

from omni_prod import badge_icons as B
from omni_prod.capability_planner import read_picture_answer

STEPS = ('3. \t"איך זה עובד": שלושה שלבים עם אייקונים (שיחת היכרות, תוכנית אישית, ליווי שבועי).\n'
         '4. \tשאלות נפוצות, 4 שאלות קצרות.')
DIETARY = 'אייקון טבעוני ללימון-נענע ולתות. אייקון ללא גלוטן לכל הטעמים חוץ מקרמל מלוח'     # the owner, 2026-11-30 (bld_28fdcdc4)
GARBAGE_ITEM = 'ח״כל הפריטים תזים תמונות'
ROWS = {b['build_id'][:12]: b['prompt'] for b in json.loads(
    (Path(__file__).parent / 'fixtures' / 'template_slots_2026_12_02.json').read_text('utf-8'))['builds']}
ITEMS = ('לימון-נענע', 'תות', 'קרמל מלוח', 'וניל')


class StepIconsAreNotBadges(unittest.TestCase):
    def test_a_bracketed_list_of_what_the_icons_depict_binds_nothing(self):
        table = B.badge_table(STEPS)
        self.assertEqual(table['rules'], [])
        self.assertEqual(table['rows'], [])

    def test_so_no_acceptance_check_is_installed(self):
        core = types.SimpleNamespace(executor=object())
        self.assertFalse(B.install_acceptance(types.SimpleNamespace(core=core), B.badge_table(STEPS)))

    def test_the_production_requests_bind_nothing(self):
        # bld_898aa3a7: "(שיחת היכרות, ...)"; bld_d3f15032: "שלוש נקודות עם אייקונים: פולי קפה מגידול אחראי, ..." (a colon list
        # of what the icons depict, which the first fix still read as the badge "פולי" on four "items")
        for build, prompt in ROWS.items():
            table = B.badge_table(prompt)
            self.assertEqual(table['rules'], [], build)
            self.assertFalse(B.binds(table), build)
            self.assertNotIn('Badge table', B.install(prompt, source=prompt)[0], build)

    def test_a_bracketed_badge_label_keeps_its_rule(self):
        table = B.badge_table('אייקון (טבעוני) ללימון-נענע ולתות', items=ITEMS)
        self.assertEqual([(r['label'], r['items']) for r in table['rules']], [('טבעוני', ['לימון-נענע', 'תות'])])
        rows = {r['item']: r for r in table['rows']}
        self.assertEqual(rows['תות']['badges'], ['טבעוני'])
        self.assertEqual(rows['וניל']['forbidden'], ['טבעוני'])           # the vegan claim is bound, not dropped
        table = B.badge_table('אייקון [ללא גלוטן] לכל הטעמים חוץ מקרמל מלוח', items=ITEMS)
        self.assertEqual([(r['label'], r['scope'], r['except']) for r in table['rules']],
                         [('ללא גלוטן', 'all', ['קרמל מלוח'])])

    def test_a_real_dietary_badge_still_binds(self):
        table = B.badge_table(DIETARY, items=('לימון-נענע', 'תות', 'קרמל מלוח'))
        self.assertEqual([r['label'] for r in table['rules']], ['טבעוני', 'ללא גלוטן'])


class WhatTheGeneratorIsToldIsWhatIsChecked(unittest.TestCase):
    def test_no_comparison_no_claim_of_one(self):
        table = B.badge_table('בלי אייקונים מיוחדים', items=(GARBAGE_ITEM,))
        self.assertTrue(table['rows'])
        self.assertEqual(B.table_block(table), '')                       # never "the finished page is compared to it"

    def test_a_comparison_is_never_said_without_being_installed(self):
        for text in (DIETARY, 'אייקון (טבעוני) ללימון-נענע ולתות', STEPS, 'בלי אייקונים מיוחדים'):
            table = B.badge_table(text, items=ITEMS)
            core = types.SimpleNamespace(executor=object())
            installed = B.install_acceptance(types.SimpleNamespace(core=core), table)
            if 'the finished page is compared to it' in B.table_block(table):
                self.assertTrue(installed, text)


class ItemsWithoutARuleStillMustBeOnThePage(unittest.TestCase):
    """Review 2 of #647 (S-2): the first fix required a badge rule before installing the check, so a table with items and
    no rule no longer checked "every item of the request is on the page" (as main does). Restored: the picture-answer
    garbage that failed bld_d3f15032 is fixed where it came from (ALL_THE_ITEMS is read as unread), not by dropping the check."""
    def test_items_without_a_badge_rule_install_the_item_check(self):
        table = B.badge_table('בלי אייקונים מיוחדים', items=ITEMS)
        self.assertEqual(table['rules'], [])
        self.assertTrue(table['rows'])
        core = types.SimpleNamespace(executor=object())
        self.assertTrue(B.install_acceptance(types.SimpleNamespace(core=core), table))
        self.assertIs(core.badge_table, table)

    def test_and_a_page_without_the_items_fails_it(self):
        table = B.badge_table('בלי אייקונים מיוחדים', items=('אספרסו', 'קרואסון'))
        page = [('index.html', '<html><body><h1>קפה</h1></body></html>')]
        problems = B.check_page(page, table)['problems']
        self.assertEqual(len(problems), 2)
        self.assertIn('the item "אספרסו" is not on the page', problems[0])
        ok = [('index.html', '<html><body><h1>קפה</h1><p>אספרסו</p><p>קרואסון</p></body></html>')]
        self.assertEqual(B.check_page(ok, table)['problems'], [])

    def test_a_rule_still_installs_it(self):
        table = B.badge_table(DIETARY, items=('לימון-נענע', 'תות', 'קרמל מלוח'))
        core = types.SimpleNamespace(executor=object())
        self.assertTrue(B.install_acceptance(types.SimpleNamespace(core=core), table))


class AllTheItemsIsNotAnItem(unittest.TestCase):
    def test_the_production_answer_is_not_recorded_as_a_list(self):
        self.assertEqual(read_picture_answer(GARBAGE_ITEM, 'image_items')[0], 'unread')

    def test_all_the_items_means_a_picture_for_each_item_the_customer_listed(self):
        # N4: on the supervisor's own reader, the production answer to the items question on the production request
        from omni_prod import conversation_rehearsal as Rh
        from omni_prod import discovery as d
        sup = Rh._Supervisor(None)
        sup._contract_asked = lambda pid: 'image_items'
        sup._times_contract_asked = lambda pid, q: 2                    # the second ask: no default for "all of them"
        brief = d.start(ROWS['bld_d3f15032'].split('\n--- Approved project brief', 1)[0])
        sup._picture_answer('p', brief, GARBAGE_ITEM)
        self.assertEqual(brief.assets['pictures'],
                         {'image_items': {'answer': 'אספרסו, פלאט וייט, קרואסון חמאה, שקשוקה, קערת אסאי, עוגת גזר'}})
        from omni_prod.capability_planner import item_pictures
        full = brief.prompt + '\n' + d.requirements_text(brief)
        self.assertEqual(item_pictures(full)['generated'],
                         ('אספרסו', 'פלאט וייט', 'קרואסון חמאה', 'שקשוקה', 'קערת אסאי', 'עוגת גזר'))

    def test_all_the_items_with_no_list_in_the_request_is_not_a_guess(self):
        from omni_prod import conversation_rehearsal as Rh
        from omni_prod import discovery as d
        sup = Rh._Supervisor(None)
        sup._contract_asked = lambda pid: 'image_items'
        sup._times_contract_asked = lambda pid, q: 1
        brief = d.start('אתר למסעדה עם תמונה לכל מנה')
        sup._picture_answer('p', brief, 'כל המנות')
        self.assertIsNone(brief.assets.get('pictures'))                  # asked again, as before

    def test_a_real_list_and_a_labelled_list_still_answer(self):
        self.assertEqual(read_picture_answer('שוקולד, וניל, פיסטוק', 'image_items')[0], 'answer')
        self.assertEqual(read_picture_answer('תמונה לכל אחד מאלה: שוקולד, וניל', 'image_items')[0], 'answer')


class AllTheItemsThroughTheConversation(unittest.TestCase):
    """N4 on the real supervisor (tests.test_picture_questions_answered.Conversation: the production ConversationSupervisor,
    the real ModelInterpreter with a model double) and the compile gate 2 runs."""
    REQUEST = ('תבנה לי אתר למסעדה שלי "השף הקטן". תפריט עם תמונה לכל מנה:\n• שקשוקה 52 ₪\n• חומוס 38 ₪\n• פלאפל 30 ₪\n'
               'אתר תוכן בלבד, לא שומרים כלום. טלפון 03-5551234')

    def test_all_the_dishes_is_a_picture_of_each_dish(self):
        import os
        from unittest import mock
        from tests.test_picture_questions_answered import Conversation, compile_brief, item_subjects
        with mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': '1'}):
            c = Conversation(self.REQUEST, ['כל המנות'])
        self.assertEqual(c.picture_asks, 1, c.replies)
        self.assertEqual(c.brief.assets['pictures'], {'image_items': {'answer': 'שקשוקה, חומוס, פלאפל'}})
        self.assertEqual(item_subjects(compile_brief(c.brief)), ['שקשוקה', 'חומוס', 'פלאפל'])


if __name__ == '__main__':
    unittest.main()
