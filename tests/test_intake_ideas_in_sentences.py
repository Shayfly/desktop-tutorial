"""Production 2026-12-02/03 (five customer turns on prj__ngOLP, prj_M-kmL, prj_oOV6c): "יש לך רעיונות למשחק תן לי 3" was answered
by the model with "הנה כמה רעיונות: 1. ... 2. ... 3. ...". reply_problem refuses a numbered list (a questionnaire the model wrote
itself leaked once, 2026-11-29), the whole answer was thrown away and the customer read "הסוכן ענה, אבל לא הצלחנו לקרוא את
התשובה שלו" ($0.005-0.04 each, interpretation.dropped: 'reply rejected: list_or_reasoning_marker').
The refusal stays; the model is told, in the system prompt, to give ideas in running sentences."""
import unittest

from omni_prod.intake.interpreter import SYSTEM, reply_problem

# intake_reservations.result.raw.reply, 2026-12-03 10:45:39 (the first turn of that conversation)
NUMBERED = ('בטח, הנה כמה רעיונות שמתאימים לטלפון ולמחשב: 1. משחק קפיצות אינסופי, רצים קדימה ואוספים מטבעות. '
            '2. משחק זיכרון עם קלפים שמתהפכים. 3. חידות של התאמת צבעים או צורות. איזה מהם הכי מדבר אליכם?')
RUNNING = ('בטח, הנה כמה רעיונות שמתאימים לטלפון ולמחשב: ראשית משחק קפיצות אינסופי, רצים קדימה ואוספים מטבעות. '
           'שנית משחק זיכרון עם קלפים שמתהפכים. ושלישית חידות של התאמת צבעים או צורות. איזה מהם הכי מדבר אליכם?')


class IdeasAreAskedForInSentences(unittest.TestCase):
    def test_the_numbered_production_reply_is_still_refused(self):
        self.assertEqual(reply_problem(NUMBERED, 'he'), 'list_or_reasoning_marker')

    def test_the_same_ideas_in_running_sentences_are_accepted(self):
        self.assertIsNone(reply_problem(RUNNING, 'he'))

    def test_the_system_prompt_tells_the_model_to_write_ideas_in_running_sentences(self):
        self.assertIn('when the customer asks for ideas or options, give them in running sentences', SYSTEM)
        self.assertIn('never with digits or bullets', SYSTEM)


if __name__ == '__main__':
    unittest.main()
