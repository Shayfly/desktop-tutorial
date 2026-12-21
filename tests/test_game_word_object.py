"""The coordinator's fixes after the review of #840 and of #863 (2026-12-21). Kept in its own file so the exact failure sets of the
star-courier-intake controls do not change.

The rule under test: a play word ("game", "משחק", "shooter") always names a game; a genre word ("chess", "snake", "מירוץ") names the
product unless a model / viewer / configurator / scene head stands right next to it (at most three words between, in one clause, no
connector such as with / where / about / עם between them)."""
import unittest

from omni_prod.intake.families import (_PlaysProduct, asks_for_3d_game, classify_family, is_a_game, plans_3d)


class GameWordIsTheProduct(unittest.TestCase):
    # a model, viewer, configurator or scene OF a genre thing: a 3D experience, never rewritten into a 2D game
    OBJECTS = ('3D model of a snake skeleton', 'a 3D configurator for chess sets', 'a 3D trivia trophy viewer',
               'a 3D viewer for puzzle pieces', 'מציג תלת מימד של שחמט עתיק', '3D chess viewer', 'a 3D model of a chess board',
               'מודל תלת מימד של מכונית מירוץ', 'מציג תלת מימד למכוניות מירוץ', 'קונפיגורטור תלת מימד לאופני מירוץ',
               'סצנה תלת מימדית של מסלול מירוץ', 'קטלוג תלת מימד של פאזלים', 'a 3D scene of a sudoku grid', 'a 3D render of a tetris block', 'a 3D catalog of chess sets', 'a 3D visualization of a sudoku solution')
    # a genre game that only MENTIONS a head further away, behind a connector or a break, or a head that is no head
    GAMES = ('3D chess', '3D snake', 'a 3D quiz', 'פאזל תלת מימדי', 'a 3D chess game with a viewer for replays',
             '3D chess with a replay viewer', '3D chess where you can rotate the scene', 'a 3D puzzle with a catalog of levels',
             'a 3D sudoku where you render the cube in neon', 'a 3D trivia quiz with a scene for each question',
             'a 3D snake on a cube, with models of fruit', 'build a 3D jigsaw puzzle from a photo of my family model',
             'a 3D role model quiz', 'a 3D quiz about fashion models', 'a 3D puzzle for kids; scenes from the zoo',
             'שחמט תלת מימדי עם סצנה של טירה', 'פאזל תלת מימדי עם מודל של המגדל',
             'בנה לי מירוץ מכוניות בתלת מימד', 'בנה לי מרוץ מכוניות בתלת מימד', 'בנה לי מרוצי מכוניות בתלת מימד',
             'מרוצי מכוניות תלת מימד', 'מירוצים תלת מימד')

    def test_g1_a_genre_word_that_is_the_object_of_a_head_is_no_game(self):
        for text in self.OBJECTS:
            with self.subTest(text=text):
                self.assertFalse(is_a_game(text))
                self.assertEqual(classify_family(text), '3d_experience')
                self.assertTrue(plans_3d(text))                  # still a 3D experience, not rewritten into a 2D game

    def test_g1b_a_genre_that_is_the_product_stays_a_game_and_is_never_planned_3d(self):
        for text in self.GAMES:
            with self.subTest(text=text):
                self.assertTrue(is_a_game(text))
                self.assertEqual(classify_family(text), 'game')
                self.assertFalse(plans_3d(text))                 # nothing that is a game is routed to a 3D build

    def test_g1c_a_play_word_beats_a_head(self):
        for text in ('a 3D viewer game of racing', 'a 3D model viewer for my racing game', 'משחק עם מציג מודלים של שחמט',
                     'a 3D shooter with a scene editor'):
            with self.subTest(text=text):
                self.assertTrue(is_a_game(text))
                self.assertFalse(plans_3d(text))

    def test_g1d_the_window_is_a_few_words_and_a_connector_ends_it(self):
        self.assertFalse(is_a_game('3D viewer of an old chess'))                                # 3 words between: still one phrase
        self.assertTrue(is_a_game('3D viewer of an old wooden chess'))                         # 4 words between: two things
        self.assertTrue(is_a_game('3D chess about the viewer'))
        self.assertTrue(is_a_game('3D chess and a viewer'))

    def test_g1e_arabic_and_english_heads_are_read_by_the_matcher(self):
        # an Arabic request is classified web_app today (a separate task), so the matcher is locked directly
        for text in ('نموذج ثلاثي الأبعاد لشطرنج', 'عارض لغز', 'عارض ثلاثي الأبعاد لسودوكو'):
            with self.subTest(text=text):
                self.assertIsNone(_PlaysProduct.search(text))
        for text in ('شطرنج ثلاثي الأبعاد', 'لغز', 'شطرنج مع عارض'):
            with self.subTest(text=text):
                self.assertIsNotNone(_PlaysProduct.search(text))

    def test_g2_a_race_is_a_game_and_satisfied_customers_are_not(self):
        for text in ('בנה לי מירוץ מכוניות בתלת מימד', 'מירוץ תלת מימד', 'מרוץ תלת מימד', 'מרוצי מכוניות תלת מימד', 'מירוצים תלת מימד'):
            with self.subTest(text=text):
                self.assertTrue(is_a_game(text))
        for text in ('אתר עם ביקורות של לקוחות מרוצים בתלת מימד', 'a 3D viewer: לקוחות מרוצים', 'מרוצים תלת מימד'):
            with self.subTest(text=text):
                self.assertFalse(is_a_game(text))

    def test_g3_an_arabic_appearance_word_stops_the_3d_token(self):
        for word in ('تبدو', 'يبدو'):
            with self.subTest(word=word):
                self.assertFalse(asks_for_3d_game(f'ابنِ لي لعبة سباق {word} ثلاثية الأبعاد'))
        self.assertTrue(asks_for_3d_game('ابنِ لي لعبة سباق ثلاثية الأبعاد'))


if __name__ == "__main__":
    unittest.main()
