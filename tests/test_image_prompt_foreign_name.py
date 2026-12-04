"""Production 2026-12-02 21:59 and 2026-12-03 09:31 (bld_c4c42fae, bld_528a4096): the game's picture subject said 'with the
name "מגיני הכוכבים" at the top of the picture'. The translation kept the name as written, validate_english refused it
('the translation is not English') and the whole build stopped before any check ran ('worker_exception: ImagePromptError').
The picture carries no text, so a name that is not English is taken out of the prompt; a translation that is only
Hebrew still stops the image."""
import unittest

from omni_prod import image_prompt as P

SUBJECT = ('חלל כהה עם כוכבים, החללית הקטנה בתחתית זוהרת בניאון כחול, מעליה גל חייזרים, '
           'עם השם "מגיני הכוכבים" בראש התמונה')
KEPT_NAME = ('A dark starry space, a small spaceship glowing neon blue at the bottom, a wave of aliens above it, '
             'with the name "מגיני הכוכבים" at the top of the picture')


class Store(dict):
    def get_bytes(self, key):
        return self[key]

    def put_bytes(self, key, data):
        self[key] = data


def english(answer):
    return P.english_for({'subject': SUBJECT}, translate=lambda text: answer, store=Store(), key='k')


class ForeignNameInTheTranslation(unittest.TestCase):
    def test_the_production_translation_no_longer_stops_the_build(self):
        line = english(KEPT_NAME)
        self.assertNotRegex(line, r'[֐-׿؀-ۿ]')
        self.assertIn('small spaceship glowing neon blue', line)

    def test_a_bare_foreign_word_is_taken_out_too(self):
        self.assertEqual(english('A red bicycle by the sea, סיפור'), 'A red bicycle by the sea,')

    def test_a_translation_that_is_only_hebrew_still_stops_the_image(self):
        with self.assertRaises(P.ImagePromptError):
            english('כוס קפה')

    def test_the_saved_translation_is_still_checked_strictly(self):
        store = Store(k='A cup of coffee "קפה"'.encode())
        with self.assertRaises(P.ImagePromptError):
            P.english_for({'subject': SUBJECT}, translate=lambda t: 'unused', store=store, key='k')

    def test_the_system_prompt_tells_the_model_to_leave_such_names_out(self):
        self.assertIn('is left out', P.SYSTEM)


if __name__ == '__main__':
    unittest.main()
