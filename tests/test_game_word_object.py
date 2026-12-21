"""The coordinator's three fixes after the review of #840 (2026-12-21). Kept in its own file so the exact failure sets of the
star-courier-intake controls do not change."""
import unittest


class GameWordIsTheProduct(unittest.TestCase):
    """The coordinator's three fixes after the review of #840 (2026-12-21): a genre word is the product, not the object of a model, viewer or
    configurator; "מרוצ" is a race (מירוץ), not "מרוצים" (satisfied); "تبدو" is an appearance word."""

    OBJECTS = ('3D model of a snake skeleton', 'a 3D configurator for chess sets', 'a 3D trivia trophy viewer',
               'a 3D viewer for puzzle pieces', 'מציג תלת מימד של שחמט עתיק')

    def test_g1_a_genre_word_that_is_the_object_of_a_model_or_viewer_is_no_game(self):
        from omni_prod.intake.families import classify_family, is_a_game, plans_3d
        for text in self.OBJECTS:
            with self.subTest(text=text):
                self.assertFalse(is_a_game(text))
                self.assertNotEqual(classify_family(text), 'game')
                self.assertTrue(plans_3d(text))                  # still a 3D experience, not rewritten into a 2D game

    def test_g1b_a_genre_that_is_the_product_stays_a_game(self):
        from omni_prod.intake.families import is_a_game
        for text in ('3D chess', '3D snake', 'a 3D quiz', 'פאזל תלת מימדי', 'a 3D chess game with a viewer for replays'):
            with self.subTest(text=text):
                self.assertTrue(is_a_game(text))

    def test_g2_a_race_is_a_game_and_satisfied_customers_are_not(self):
        from omni_prod.intake.families import is_a_game
        for text in ('בנה לי מירוץ מכוניות בתלת מימד', 'מירוץ תלת מימד'):
            with self.subTest(text=text):
                self.assertTrue(is_a_game(text))
        for text in ('אתר עם ביקורות של לקוחות מרוצים בתלת מימד', 'a 3D viewer: לקוחות מרוצים'):
            with self.subTest(text=text):
                self.assertFalse(is_a_game(text))

    def test_g3_an_arabic_appearance_word_stops_the_3d_token(self):
        from omni_prod.intake.families import asks_for_3d_game
        self.assertFalse(asks_for_3d_game('ابنِ لي لعبة سباق تبدو ثلاثية الأبعاد'))
        self.assertTrue(asks_for_3d_game('ابنِ لي لعبة سباق ثلاثية الأبعاد'))


if __name__ == "__main__":
    unittest.main()
