"""Production 2026-12-01 (bld_0637acc5, bld_40a6bd0c): the customer answered the picture question with "לא העלתי תמונה ,
תבנה בלי" ("I did not upload a picture, build without"). The answer was recorded as the picture's SUBJECT, a valley was
generated and the build died at image_match with 'asked "לא העלתי תמונה , תבנה בלי"'. A "build without" reply is a decline."""
import unittest

from omni_prod.capability_planner import read_picture_answer as R

PRODUCTION_REPLY = 'לא העלתי תמונה , תבנה בלי'      # intake_messages, prj_n8dCDrelcOshVg, 2026-12-01 23:03:05 (customer)


class BuildWithoutIsDecline(unittest.TestCase):
    def test_the_production_reply_declines_the_subject_question(self):
        self.assertEqual(R(PRODUCTION_REPLY, 'image_subject'), ('decline', None))

    def test_and_the_items_question(self):
        self.assertEqual(R(PRODUCTION_REPLY, 'image_items'), ('decline', None))

    def test_other_phrasings_of_build_without(self):
        for text in ('תבנה בלי', 'בנו בלי', 'לא העליתי תמונה', 'לא העלינו תמונה, תמשיכו בלי'):
            self.assertEqual(R(text, 'image_subject'), ('decline', None), text)

    def test_a_real_subject_that_says_without_is_still_a_subject(self):
        self.assertEqual(R('קוף אוסף בננות מהעצים', 'image_subject')[0], 'answer')
        self.assertEqual(R('תמונה של קוף בלי כובע', 'image_subject')[0], 'answer')


if __name__ == '__main__':
    unittest.main()
