"""Production 2026-12-02 (bld_898aa3a7 and bld_d3f15032): the badge table failed two builds that asked for no badge.

 * "שלושה שלבים עם אייקונים (שיחת היכרות, תוכנית אישית, ליווי שבועי)": the brackets say what each step icon depicts. The table
   read "(שיחת" as a badge and "יווי שבועי)" as an item, and failed six repair rounds ($1.59) on 'the item "יווי שבועי)" is
   not on the page'.
 * the customer's answer "ח״כל הפריטים תזים תמונות" ("all the items ...") was recorded as the one item of the picture list;
   with no badge rule at all the table still demanded that item on the page."""
import types
import unittest

from omni_prod import badge_icons as B
from omni_prod.capability_planner import read_picture_answer

STEPS = ('3. \t"איך זה עובד": שלושה שלבים עם אייקונים (שיחת היכרות, תוכנית אישית, ליווי שבועי).\n'
         '4. \tשאלות נפוצות, 4 שאלות קצרות.')
DIETARY = 'אייקון טבעוני ללימון-נענע ולתות. אייקון ללא גלוטן לכל הטעמים חוץ מקרמל מלוח'     # the owner, 2026-11-30 (bld_28fdcdc4)
GARBAGE_ITEM = 'ח״כל הפריטים תזים תמונות'


class StepIconsAreNotBadges(unittest.TestCase):
    def test_a_bracketed_list_of_what_the_icons_depict_binds_nothing(self):
        table = B.badge_table(STEPS)
        self.assertEqual(table['rules'], [])
        self.assertEqual(table['rows'], [])

    def test_so_no_acceptance_check_is_installed(self):
        core = types.SimpleNamespace(executor=object())
        self.assertFalse(B.install_acceptance(types.SimpleNamespace(core=core), B.badge_table(STEPS)))

    def test_a_real_dietary_badge_still_binds(self):
        table = B.badge_table(DIETARY, items=('לימון-נענע', 'תות', 'קרמל מלוח'))
        self.assertEqual([r['label'] for r in table['rules']], ['טבעוני', 'ללא גלוטן'])


class NoRuleNoItemCheck(unittest.TestCase):
    def test_items_without_a_badge_rule_install_no_check(self):
        table = B.badge_table('בלי אייקונים מיוחדים', items=(GARBAGE_ITEM,))
        self.assertTrue(table['rows'])
        core = types.SimpleNamespace(executor=object())
        self.assertFalse(B.install_acceptance(types.SimpleNamespace(core=core), table))

    def test_a_rule_still_installs_it(self):
        table = B.badge_table(DIETARY, items=('לימון-נענע', 'תות', 'קרמל מלוח'))
        core = types.SimpleNamespace(executor=object())
        self.assertTrue(B.install_acceptance(types.SimpleNamespace(core=core), table))


class AllTheItemsIsNotAnItem(unittest.TestCase):
    def test_the_production_answer_is_not_recorded_as_a_list(self):
        self.assertEqual(read_picture_answer(GARBAGE_ITEM, 'image_items')[0], 'unread')

    def test_a_real_list_and_a_labelled_list_still_answer(self):
        self.assertEqual(read_picture_answer('שוקולד, וניל, פיסטוק', 'image_items')[0], 'answer')
        self.assertEqual(read_picture_answer('תמונה לכל אחד מאלה: שוקולד, וניל', 'image_items')[0], 'answer')


if __name__ == '__main__':
    unittest.main()
