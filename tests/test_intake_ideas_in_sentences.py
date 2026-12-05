"""Production 2026-12-02/03 (five customer turns on prj__ngOLP, prj_M-kmL, prj_oOV6c): "יש לך רעיונות למשחק תן לי 3" was answered
by the model with "הנה כמה רעיונות: 1. ... 2. ... 3. ...". reply_problem refuses a numbered list (a questionnaire the model wrote
itself leaked once, 2026-11-29), the whole answer was thrown away and the customer read "הסוכן ענה, אבל לא הצלחנו לקרוא את
התשובה שלו" ($0.005-0.04 each, interpretation.dropped: 'reply rejected: list_or_reasoning_marker').
The refusal stays; the model is told, in the system prompt, to give ideas in running sentences, the system prompt no longer
asks for "ONE numbered message (1. 2. 3.)" itself. A reply that still holds a list keeps the loud failure and is never
flattened into prose. A retry (one more call) is NOT here: the reservation is quoted for one call, so it could never run in
production; it needs a reservation quoted for two calls, a follow-up PR and a money change (review of #647, 2026-12-04).
The test runs execute_reservation on the real Venice gateway, parser and meter, built from the real quote (only HTTP is scripted)."""
import json
import os
import sys
import unittest
from decimal import ROUND_CEILING, Decimal
from unittest import mock

from omni_prod.intake import reservation_worker as W
from omni_prod.intake.interpreter import SYSTEM, reply_problem, validate_model_output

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


class ANumberedListFailsLoudlyOnTheRealQuotedPath(unittest.TestCase):
    """A reply refused for a list is NOT asked for again: the reservation is quoted for ONE call (VeniceBudget gets
    per_conversation = total = the quote, max_external_calls_per_build = 1), so a second call can never run in production
    (review of #647, 2026-12-04; a retry needs a reservation quoted for two calls: a follow-up PR, a money change). The
    gateway here is the production one, built from r.quoted_usd by execute_reservation; only the HTTP is scripted."""

    def run_worker(self, texts):
        from omni_prod import conversation_rehearsal as R
        from omni_prod.intake import budget as B
        from omni_prod.providers import venice_gateway as V
        from test_conversation_agent_sonnet import KEY, TheRehearsalMeasuresTheAgent
        quote = R.agent_quote(TheRehearsalMeasuresTheAgent.PROD)
        quote['max_tokens'] = 500
        user = 'Current customer message:\nיש לך רעיונות למשחק תן לי 3'
        cin, cout = (Decimal(x) for x in quote['venice_ceiling_usd_per_m'])
        quoted = ((Decimal(len((SYSTEM + user).encode()) + 64) * cin + 500 * cout) / Decimal(1_000_000)
                  ).quantize(Decimal('0.00000001'), rounding=ROUND_CEILING)
        settled = {}

        class Svc:
            def __init__(self, pool): pass
            def claim(self, rid, **kw): return mock.Mock(id=rid, quote=quote, quoted_usd=quoted)
            def payload(self, rid): return {'system': SYSTEM, 'user': user, 'max_tokens': 500, 'task': 'conversation'}
            def mark_executing(self, r, **kw): return True
            def release(self, rid, **kw): settled['released'] = kw
            def settle(self, r, **kw):
                settled.update(kw)
                return mock.Mock(state='SETTLED', cost_state=kw['cost_state'], actual_usd=kw['actual_usd'], model=kw.get('model'))
        venice = Scripted(texts)
        real = V.VeniceIntakeGateway
        with mock.patch.dict(os.environ, KEY), mock.patch.object(B, 'ReservationService', Svc), \
                mock.patch.object(V, 'VeniceIntakeGateway', lambda q, **kw: real(q, env=KEY, transport=venice, **kw)):
            W.execute_reservation(None, 'irs_l', worker_id='w')        # no gateway_factory: the production gateway
        return settled, venice

    def test_one_provider_call_and_the_numbered_reply_fails_loudly(self):
        settled, venice = self.run_worker([envelope(NUMBERED), envelope(RUNNING)])
        self.assertEqual(len(venice.calls), 1)                                   # the quote pays for one call
        self.assertEqual(settled['result']['raw']['reply'], NUMBERED)           # not retried, not flattened into prose
        model, why = validate_model_output(settled['result']['raw'], 'יש לך רעיונות למשחק תן לי 3')
        self.assertIsNone(model)
        self.assertIn('reply rejected: list_or_reasoning_marker', why)

    def test_the_interpreter_module_has_no_retry_path(self):
        import omni_prod.intake.interpreter as I
        self.assertFalse(hasattr(I, 'retry_once_for_list'))
        self.assertFalse(hasattr(I, 'LIST_RETRY_RULE'))


if __name__ == '__main__':
    unittest.main()
