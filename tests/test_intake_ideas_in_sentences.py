"""Production 2026-12-02/03 (five customer turns on prj__ngOLP, prj_M-kmL, prj_oOV6c): "יש לך רעיונות למשחק תן לי 3" was answered
by the model with "הנה כמה רעיונות: 1. ... 2. ... 3. ...". reply_problem refuses a numbered list (a questionnaire the model wrote
itself leaked once, 2026-11-29), the whole answer was thrown away and the customer read "הסוכן ענה, אבל לא הצלחנו לקרוא את
התשובה שלו" ($0.005-0.04 each, interpretation.dropped: 'reply rejected: list_or_reasoning_marker').
The refusal stays; the model is told, in the system prompt, to give ideas in running sentences, the system prompt no longer
asks for "ONE numbered message (1. 2. 3.)" itself, and a reply refused for a list is asked for ONCE more with the rule said
outright (the owner's decision, 2026-12-04). A second list keeps the loud failure; a list is never flattened into prose.
The retry runs in execute_reservation itself, on the real Venice gateway, parser and meter (only HTTP is scripted)."""
import json
import os
import sys
import unittest
from decimal import Decimal
from unittest import mock

from omni_prod.intake import reservation_worker as W
from omni_prod.intake.interpreter import LIST_RETRY_RULE, SYSTEM, reply_problem, validate_model_output

sys.path.insert(0, os.path.dirname(__file__))
from test_long_brief_gets_a_real_answer import Said, gateway, models   # noqa: E402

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

    def test_the_system_prompt_no_longer_asks_for_a_numbered_message_itself(self):
        self.assertNotIn('numbered message (1. 2. 3.)', SYSTEM)
        self.assertIn('as plain running sentences with no digit, bullet or dash in front', SYSTEM)
        self.assertIn('never number anything yourself', SYSTEM)
        self.assertNotIn('1... 2... 3...', SYSTEM)

    def test_the_system_prompt_puts_no_text_inside_a_picture(self):
        # production 2026-12-02 21:54:37 (intake_messages 2625, prj__ngOLP): the agent proposed a picture 'עם השם
        # "מגיני הכוכבים" בראש התמונה'; the customer took it, and the image prompt died on the Hebrew name (S2)
        self.assertIn('never put words, a name, a title or a logo inside it', SYSTEM)


def envelope(reply):
    return json.dumps({'language': 'he', 'proposals': [], 'requirements': [], 'reply': reply}, ensure_ascii=False)


class Scripted(Said):
    """Venice's HTTP, answering each call with the next text."""
    def __init__(self, texts):
        super().__init__(models('claude-sonnet-5-5', 'openai-gpt-6-luna'), texts[0])
        self.texts = list(texts)

    def __call__(self, method, url, headers, body, timeout):
        if method == 'POST':
            self.text = self.texts[min(len(self.calls), len(self.texts) - 1)]
        return super().__call__(method, url, headers, body, timeout)


class AListIsAskedForOnceMore(unittest.TestCase):
    def run_worker(self, texts):
        from omni_prod.intake import budget as B
        settled = {}

        class Svc:
            def __init__(self, pool): pass
            def claim(self, rid, **kw):
                return mock.Mock(id=rid, quote={'task': 'conversation', 'max_tokens': 500}, quoted_usd=Decimal('0.05'))
            def payload(self, rid):
                return {'system': SYSTEM, 'user': 'Current customer message:\nיש לך רעיונות למשחק תן לי 3',
                        'max_tokens': 500, 'task': 'conversation'}
            def mark_executing(self, r, **kw): return True
            def release(self, rid, **kw): settled['released'] = kw
            def settle(self, r, **kw):
                settled.update(kw)
                return mock.Mock(state='SETTLED', cost_state=kw['cost_state'], actual_usd=kw['actual_usd'], model=kw.get('model'))
        venice = Scripted(texts)
        gw = gateway(venice)
        with mock.patch.object(B, 'ReservationService', Svc), \
                self.assertLogs('omni_prod.intake.interpreter', 'WARNING') as logs:
            W.execute_reservation(None, 'irs_l', worker_id='w', gateway_factory=lambda quoted, models: gw)
        return settled, venice, '\n'.join(logs.output)

    def test_the_second_answer_in_sentences_reaches_the_customer(self):
        settled, venice, log = self.run_worker([envelope(NUMBERED), envelope(RUNNING)])
        self.assertEqual(len(venice.calls), 2)                                   # bounded: one retry
        said = lambda call: ' '.join(m['content'] for m in call[1]['messages'])
        self.assertIn(LIST_RETRY_RULE, said(venice.calls[1]))
        self.assertNotIn(LIST_RETRY_RULE, said(venice.calls[0]))
        self.assertTrue(settled['result']['ok'])
        self.assertEqual(settled['result']['raw']['reply'], RUNNING)
        model, _ = validate_model_output(settled['result']['raw'], 'יש לך רעיונות למשחק תן לי 3')
        self.assertEqual(model.reply, RUNNING)
        self.assertEqual(settled['metering']['attempts'], 2)                     # both calls metered on the reservation
        self.assertIn('INTAKE_REPLY_LIST_RETRY_OK', log)

    def test_a_second_list_keeps_the_loud_failure(self):
        settled, venice, log = self.run_worker([envelope(NUMBERED), envelope(NUMBERED)])
        self.assertEqual(len(venice.calls), 2)                                   # never a third call
        self.assertEqual(settled['result']['raw']['reply'], NUMBERED)           # not flattened into prose
        model, why = validate_model_output(settled['result']['raw'], 'יש לך רעיונות למשחק תן לי 3')
        self.assertIsNone(model)
        self.assertIn('reply rejected: list_or_reasoning_marker', why)
        self.assertIn('INTAKE_REPLY_LIST_RETRY_REFUSED', log)

    def test_an_acceptable_reply_is_not_asked_again(self):
        from omni_prod.intake.interpreter import retry_once_for_list
        calls = []
        raw = json.loads(envelope(RUNNING))
        self.assertIs(retry_once_for_list(lambda s: calls.append(s), SYSTEM, raw, 'x', where='t'), raw)
        self.assertEqual(calls, [])


if __name__ == '__main__':
    unittest.main()
