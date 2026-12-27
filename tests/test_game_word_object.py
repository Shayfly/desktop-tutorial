"""The coordinator's narrowed fix after the reviews of #840 and #863 (2026-12-21).

What changes, and nothing else: (a) the Hebrew race words ("מירוץ", "מרוץ", "מרוצי...", "מירוצים"; never "מרוצים" or "מרוצה", which is "satisfied");
(b) the Arabic appearance words "تبدو" and "يبدو" next to a 3D word; (c) a race word names no game when the request also names a 3D object (a model,
viewer, configurator, scene, render or catalog) anywhere in it. Every other input is classified exactly as in main.

SAME_AS_MAIN is data, computed once with main's families.py (eb6abf3f) and fixed here without importing main: (text, family, is_a_game, plans_3d,
asks_for_3d_game). It includes the inputs that broke the first two rounds of this PR, so a later change that routes a game to the 3D refusal, or a 3D
viewer to a game, fails here."""
import unittest

from omni_prod.intake.families import _3D_OBJECT, asks_for_3d_game, classify_family, is_a_game, plans_3d

SAME_AS_MAIN = (
    ('a 3D scene to play chess', 'game', True, False, True),
    ('a 3D viewer for playing chess', 'game', True, False, True),
    ('a 3D model to learn chess', 'game', True, False, True),
    ('מודל תלת מימד לפתור סודוקו', 'game', True, False, True),
    ('סצנה תלת מימדית לשחק שחמט', 'game', True, False, True),
    ('a 3D scene to play snake', 'game', True, False, True),
    ('a 3D viewer to practice chess', 'game', True, False, True),
    ('a 3D model for learning tetris', 'game', True, False, True),
    ('מציג תלת מימד לשחק שחמט', 'game', True, False, True),
    ('קונפיגורטור תלת מימד לפתור פאזל', 'game', True, False, True),
    ('סצנה תלת מימדית ללמוד שחמט', 'game', True, False, True),
    ('a 3D scene for playing sudoku', 'game', True, False, True),
    ('3D chess scene', 'game', True, False, True),
    ('3D snake scene with apples and a score', 'game', True, False, True),
    ('3D tetris scenes', 'game', True, False, True),
    ('3D puzzle levels viewer', 'game', True, False, True),
    ('3D chess AI model', 'game', True, False, True),
    ('a 3D sudoku viewer app', 'game', True, False, True),
    ('3D snake models', 'game', True, False, True),
    ('3D chess viewer app', 'game', True, False, True),
    ('3D quiz scene', 'game', True, False, True),
    ('3D chess model', 'game', True, False, True),
    ('3D puzzle scenes', 'game', True, False, True),
    ('3D sudoku scene', 'game', True, False, True),
    ('3D trivia viewer', 'game', True, False, True),
    ('3D chess viewer', 'game', True, False, True),
    ('3D chess set viewer', 'game', True, False, True),
    ('3D sudoku in a neon scene', 'game', True, False, True),
    ('3D tetris inside a scene', 'game', True, False, True),
    ('3D chess against a model', 'game', True, False, True),
    ('3D chess vs an AI model', 'game', True, False, True),
    ('a 3D quiz on heart models', 'game', True, False, True),
    ('a 3D quiz showing a heart model', 'game', True, False, True),
    ('שחמט תלת מימד בסצנה של טירה', 'game', True, False, True),
    ('שחמט תלת מימדי שרץ בסצנה של חלל', 'game', True, False, True),
    ('פאזל תלת מימדי שמסתובב בתוך סצנה', 'game', True, False, True),
    ('חידון תלת מימדי שמציג מודל של הלב', 'game', True, False, True),
    ('שחמט תלת מימדי מול מודל בינה מלאכותית', 'game', True, False, True),
    ('שחמט תלת מימדי שמוצג במודל', 'game', True, False, True),
    ('3D model of a snake skeleton', 'game', True, False, True),
    ('a 3D configurator for chess sets', 'game', True, False, True),
    ('a 3D trivia trophy viewer', 'game', True, False, True),
    ('a 3D viewer for puzzle pieces', 'game', True, False, True),
    ('מציג תלת מימד של שחמט עתיק', 'game', True, False, True),
    ('a 3D model of a chess board', 'game', True, False, True),
    ('a 3D catalog of chess sets', 'game', True, False, True),
    ('a 3D visualization of a sudoku solution', 'game', True, False, True),
    ('a 3D scene of a sudoku grid', 'game', True, False, True),
    ('a 3D render of a tetris block', 'game', True, False, True),
    ('מודל תלת מימד של לוח שחמט', 'game', True, False, True),
    ('a 3D viewer of an old chess', 'game', True, False, True),
    ('3D scene of a chess board', 'game', True, False, True),
    ('render a 3D chess set', 'game', True, False, True),
    ('בנה לי 3D chess viewer', 'game', True, False, True),
    ('3D chess board model', 'game', True, False, True),
    ('3D chess with a replay viewer', 'game', True, False, True),
    ('3D chess where you can rotate the scene', 'game', True, False, True),
    ('a 3D puzzle with a catalog of levels', 'game', True, False, True),
    ('a 3D sudoku where you render the cube in neon', 'game', True, False, True),
    ('a 3D trivia quiz with a scene for each question', 'game', True, False, True),
    ('a 3D snake on a cube, with models of fruit', 'game', True, False, True),
    ('build a 3D jigsaw puzzle from a photo of my family model', 'game', True, False, True),
    ('a 3D role model quiz', 'game', True, False, True),
    ('a 3D quiz about fashion models', 'game', True, False, True),
    ('a 3D puzzle for kids; scenes from the zoo', 'game', True, False, True),
    ('שחמט תלת מימדי עם סצנה של טירה', 'game', True, False, True),
    ('פאזל תלת מימדי עם מודל של המגדל', 'game', True, False, True),
    ('a 3D quiz for model students', 'game', True, False, True),
    ('3D model railway puzzle', 'game', True, False, True),
    ('a 3D chess game for role-model kids', 'game', True, False, True),
    ('3D chess & viewer', 'game', True, False, True),
    ('3D chess/viewer', 'game', True, False, True),
    ('3D chess—viewer', 'game', True, False, True),
    ('3D model - chess', 'game', True, False, True),
    ('מודל תלת מימד ושחמט', 'game', True, False, True),
    ('מודל תלת מימד של שחמט שבו מזיזים כלים', 'game', True, False, True),
    ('3D chess', 'game', True, False, True),
    ('3D snake', 'game', True, False, True),
    ('a 3D quiz', 'game', True, False, True),
    ('פאזל תלת מימדי', 'game', True, False, True),
    ('3D Tetris', 'game', True, False, True),
    ('3D puzzle', 'game', True, False, True),
    ('3D trivia', 'game', True, False, True),
    ('3D sudoku', 'game', True, False, True),
    ('a 3D shooter', 'game', True, False, True),
    ('a 3D platformer', 'game', True, False, True),
    ('Build me a three-dimensional racing game', 'game', True, False, True),
    ('בנה לי משחק מרוצים תלת-ממדי', 'game', True, False, True),
    ('בנה לי משחק יריות בגוף ראשון', 'game', True, False, True),
    ('Build me a racing game where everything is in 3D', 'game', True, False, True),
    ('ابنِ لي لعبة سباق ثلاثية الأبعاد', 'web_app', False, False, True),
    ('ابنِ لي لعبة بدون ثلاثية الأبعاد', 'web_app', False, False, False),
    ('Build me a game where asteroids look 3D', 'game', True, False, False),
    ('a game studio website', 'game', True, False, False),
    ('a quiz website for my school', 'website', False, False, False),
    ('a chess club website', 'website', False, False, False),
    ('אתר למועדון שחמט', 'website', False, False, False),
    ('אפליקציית חידון לילדים', 'web_app', False, False, False),
    ('a snake handler portfolio site', 'website', False, False, False),
    ('a 3D model viewer for my furniture shop', '3d_experience', False, True, True),
    ('a 3D solar system', '3d_experience', False, True, True),
    ('a 3D product configurator for sofas', '3d_experience', False, True, True),
    ('a 3D model of a house', '3d_experience', False, True, True),
    ('a 3D scene of a forest', '3d_experience', False, True, True),
    ('a 3D room configurator', '3d_experience', False, True, True),
    ('build a puzzle game', 'game', True, False, False),
    ('בנה לי משחק פאזל', 'game', True, False, False),
    ('אתר לחנות פיצה', 'website', False, False, False),
    ('a landing page for a yoga studio', 'website', False, False, False),
    ('a mobile app for dog walking', 'mobile_app', False, False, False),
    ('an online store for shoes', 'web_app', False, False, False),
    ('בנה לי אפליקציה למעקב הוצאות', 'web_app', False, False, False),
    ('a dashboard for my sales', 'web_app', False, False, False),
    ('a blog about cooking', 'website', False, False, False),
    ('a booking system for a barbershop', 'web_app', False, False, False),
    ('a 2D platformer with a jumping fox', 'game', True, False, False),
    ('game about a snake that eats apples', 'game', True, False, False),
    ('an educational trivia game for kids', 'game', True, False, False),
    ('a 3D flight simulator', '3d_experience', False, True, True),
    ('a virtual tour of a museum in 3D', '3d_experience', False, True, True),
    ('a 3D avatar creator', '3d_experience', False, True, True),
    ('a 3D product viewer for jewelry', '3d_experience', False, True, True),
    ('אתר עם ביקורות של לקוחות מרוצים בתלת מימד', 'website', False, False, True),
    ('תמרוץ עובדים תלת מימד', '3d_experience', False, True, True),
    ('בנה לי מרוצי מכוניות בתלת מימד', 'game', True, False, True),
    ('מרוצי מכוניות תלת מימד', 'game', True, False, True),
    ('מודל תלת מימד של מכונית מירוץ', '3d_experience', False, True, True),
    ('מציג תלת מימד למכוניות מירוץ', '3d_experience', False, True, True),
    ('קונפיגורטור תלת מימד לאופני מירוץ', '3d_experience', False, True, True),
    ('סצנה תלת מימדית של מסלול מירוץ', '3d_experience', False, True, True),
    ('אתר מרוצים', 'website', False, False, False),
    ('בנה לי משחק מרוצים', 'game', True, False, False),
)

# the inputs whose answer differs from main, by (a), (b) or (c): (text, family, is_a_game, plans_3d, asks_for_3d_game)
INTENDED = (
    # (c) the guard takes the plural race word too: main classified these three as a game, and 'מירוץ'/'מרוץ' beside a 3D object were never one
    ('מרוצי מכוניות תלת מימד עם סצנה של לילה', '3d_experience', False, True, True),
    ('מרוצי מכוניות תלת מימד. בסוף יש קטלוג של מכוניות', '3d_experience', False, True, True),
    ('מרוצי סוסים תלת מימד, models of horses', '3d_experience', False, True, True),
    ('ابنِ لي لعبة سباق تبدو ثلاثية الأبعاد', 'web_app', False, False, False),
    ('ابنِ لي لعبة سباق يبدو ثلاثية الأبعاد', 'web_app', False, False, False),
    ('לקוחות מרוצים תלת מימד', '3d_experience', False, True, True),
    ('a 3D viewer: לקוחות מרוצים', '3d_experience', False, True, True),
    ('מרוצים תלת מימד', '3d_experience', False, True, True),
    ('בנה לי מירוץ מכוניות בתלת מימד', 'game', True, False, True),
    ('בנה לי מרוץ מכוניות בתלת מימד', 'game', True, False, True),
    ('מירוצים תלת מימד', 'game', True, False, True),
    ('מירוץ תלת מימד', 'game', True, False, True),
    ('תכנית תמרוץ עובדים עם מירוץ תלת מימד', 'game', True, False, True),
)


class NarrowedGameWordFix(unittest.TestCase):
    def test_a_every_other_input_is_classified_exactly_as_in_main(self):
        self.assertGreaterEqual(len(SAME_AS_MAIN), 100)
        for text, family, game, plans, asks in SAME_AS_MAIN:
            with self.subTest(text=text):
                self.assertEqual((classify_family(text), is_a_game(text), plans_3d(text), asks_for_3d_game(text)), (family, game, plans, asks))

    def test_b_the_race_words_and_the_arabic_appearance_words_are_the_intended_change(self):
        for text, family, game, plans, asks in INTENDED:
            with self.subTest(text=text):
                self.assertEqual((classify_family(text), is_a_game(text), plans_3d(text), asks_for_3d_game(text)), (family, game, plans, asks))

    def test_c_a_race_is_a_game_and_satisfied_customers_are_not(self):
        for text in ('בנה לי מירוץ מכוניות בתלת מימד', 'בנה לי מרוץ מכוניות בתלת מימד', 'בנה לי מרוצי מכוניות בתלת מימד', 'מירוצים תלת מימד'):
            with self.subTest(text=text):
                self.assertTrue(is_a_game(text))
                self.assertFalse(plans_3d(text))                 # a game is never planned as 3D
        for text in ('לקוחות מרוצים תלת מימד', 'מרוצים תלת מימד', 'תמרוץ עובדים תלת מימד'):
            with self.subTest(text=text):
                self.assertFalse(is_a_game(text))

    def test_d_a_race_word_next_to_a_3d_object_stays_a_3d_experience(self):
        for text in ('מודל תלת מימד של מכונית מירוץ', 'מציג תלת מימד למכוניות מירוץ', 'קונפיגורטור תלת מימד לאופני מירוץ',
                     'סצנה תלת מימדית של מסלול מירוץ', 'a 3D viewer for מירוץ cars'):
            with self.subTest(text=text):
                self.assertFalse(is_a_game(text))
                self.assertEqual(classify_family(text), '3d_experience')
        self.assertTrue(is_a_game('בנה לי משחק מירוץ עם מציג תלת מימד'))   # a word of play still wins

    def test_d2_every_3d_object_word_is_read(self):
        for word in ('model', 'models', 'viewer', 'configurator', 'scene', 'render', 'catalog', 'מודל', 'מציג', 'קונפיגורטור', 'סצנה', 'רנדר', 'קטלוג',
                     'למודל', 'המציג', 'نموذج', 'عارض'):
            with self.subTest(word=word):
                self.assertIsNotNone(_3D_OBJECT.search(f'3D {word} of a car'))
        for word in ('מודלים', 'מציגים', 'הקטלוגים', 'קונפיגורטורים'):     # the Hebrew plural
            with self.subTest(plural=word):
                self.assertIsNotNone(_3D_OBJECT.search(f'3D {word} של מכוניות'))
        for text in ('modeling clay', 'a 3D mobile app', 'מודלה', 'a 3D game', 'שמודל', 'תמציג', 'אסצנה'):   # a head inside a longer word is no head
            with self.subTest(text=text):
                self.assertIsNone(_3D_OBJECT.search(text))

    def test_e_an_arabic_appearance_word_stops_the_3d_token(self):
        for word in ('تبدو', 'يبدو'):
            with self.subTest(word=word):
                self.assertFalse(asks_for_3d_game(f'ابنِ لي لعبة سباق {word} ثلاثية الأبعاد'))
        self.assertTrue(asks_for_3d_game('ابنِ لي لعبة سباق ثلاثية الأبعاد'))


if __name__ == "__main__":
    unittest.main()
