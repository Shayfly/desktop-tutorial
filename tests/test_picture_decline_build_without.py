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


class BuildWithoutOnlyWhenItEndsTheClause(unittest.TestCase):
    """Review of 81476d27 (S1): the first fix read every "<build> בלי" as a decline, so a subject that only says what to
    leave out of the picture was thrown away and the picture was silently dropped."""
    TABLE = (
        # (reply, image_subject, image_items)
        ('חוף ים בשקיעה, תעשה בלי אנשים', 'answer', 'unread'),
        ('מספרה מודרנית, תעשו בלי טקסט', 'answer', 'unread'),
        ('קפה לאטה על שולחן עץ, תבנו בלי רקע לבן', 'answer', 'unread'),
        ('כן, תבנו בלי מפה', 'unread', 'unread'),          # another question's answer, not the picture's
        ('לא העלתי תמונה , תבנה בלי', 'decline', 'decline'),
        ('תבנה בלי', 'decline', 'decline'),
        ('תבנו בלי תמונה', 'decline', 'decline'),
        ('תמשיכו בלי תמונות.', 'decline', 'decline'),
        ('תעשו בלי, תודה', 'decline', 'decline'),
    )

    def test_table(self):
        for reply, subject, items in self.TABLE:
            self.assertEqual(R(reply, 'image_subject')[0], subject, reply)
            self.assertEqual(R(reply, 'image_items')[0], items, reply)

    def test_the_subject_is_recorded_whole(self):
        self.assertEqual(R('חוף ים בשקיעה, תעשה בלי אנשים', 'image_subject'),
                         ('answer', 'חוף ים בשקיעה, תעשה בלי אנשים'))


if __name__ == '__main__':
    unittest.main()
