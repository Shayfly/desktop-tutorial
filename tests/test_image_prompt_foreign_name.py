"""Production 2026-12-02 21:59 and 2026-12-03 09:31 (bld_c4c42fae, bld_528a4096): the game's picture subject said 'with the
name "מגיני הכוכבים" at the top of the picture'. The translation kept the name as written, validate_english refused it
('the translation is not English') and the whole build stopped before any check ran ('worker_exception: ImagePromptError').
The picture carries no text, so a QUOTED or bracketed name that is not English is taken out of the prompt, logged and kept
in the build's evidence (constraints.prompt_stripped). Nothing else is taken out (review of 81476d27, S2): a bare Hebrew
word, or a quotation that was the whole description, still stops the image, an apostrophe is English's own, and a stub
is never saved as the translation."""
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
        store = Store()
        line = P.english_for({'subject': SUBJECT}, translate=lambda text: KEPT_NAME, store=store, key='k')
        self.assertEqual(line, KEPT_NAME.replace(' "מגיני הכוכבים"', ''))
        self.assertEqual(store['k'].decode(), line)                              # the saved translation is the clean one

    def test_review_cases_still_stop_the_image(self):
        # each of these became a stub ('A', 'Translation:', 'Logo:') under the first fix
        for answer in ('A חלל כהה עם כוכבים וחללית', 'Translation: "כוס קפה על שולחן עץ"', 'Logo: מגיני הכוכבים',
                       'A red bicycle by the sea, סיפור', 'כוס קפה'):
            store = Store()
            with self.assertRaises(P.ImagePromptError, msg=answer):
                P.english_for({'subject': SUBJECT}, translate=lambda text, a=answer: a, store=store, key='k')
            self.assertEqual(store, {}, answer)                                 # never cached

    def test_an_apostrophe_is_english_not_a_quotation(self):
        self.assertEqual(english("The shop's \"קפה\" sign and the owner's small dog"),
                         "The shop's sign and the owner's small dog")
        with self.assertRaises(P.ImagePromptError):                            # an unquoted Hebrew word is not taken out
            english("The shop's קפה sign and the owner's small dog")

    def test_what_was_taken_out_is_in_the_evidence_and_the_log(self):
        from omni_prod.capabilities import CapabilityPlan, CapabilityRequirement
        req = CapabilityRequirement(id='hero', key=P.IMAGE_CAPABILITY, purpose='hero image', required=True,
                                    constraints={'subject': SUBJECT})
        plan = CapabilityPlan(requirements=(req,), target_keys=(P.IMAGE_CAPABILITY,))
        with self.assertLogs('omni_prod.image_prompt', 'WARNING') as logs:
            out = P.prepare_image_prompts(plan, translate=lambda t: KEPT_NAME, store=Store(), build_id='bld_x',
                                          project_id='prj_x')
        self.assertEqual(out.requirements[0].constraints['prompt_stripped'], ['"מגיני הכוכבים"'])
        self.assertIn('IMAGE_PROMPT_STRIPPED', logs.output[0])

    def test_the_saved_translation_is_still_checked_strictly(self):
        store = Store(k='A cup of coffee "קפה"'.encode())
        with self.assertRaises(P.ImagePromptError):
            P.english_for({'subject': SUBJECT}, translate=lambda t: 'unused', store=store, key='k')

    def test_the_system_prompt_tells_the_model_to_leave_such_names_out(self):
        self.assertIn('is left out', P.SYSTEM)


if __name__ == '__main__':
    unittest.main()
