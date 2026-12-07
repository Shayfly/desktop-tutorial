"""C3 (2026-10-27): Venice wired into the intake conversation.

Evidence test: a customer message the deterministic catalog does not understand ("משלוחים לאילת", "מזומן בלבד")
reaches Venice through the same reservation/ModelInterpreter path as any paid turn, and the answer the customer
reads -- reply, requirements and the `screens` decision in the saved brief -- is derived from the customer's own
words. The negative control runs the identical message without the model and shows none of it appears: the catalog
alone cannot produce that answer. No network: Venice is a fake transport speaking the real API shape.
"""
from __future__ import annotations

import json
import os
import unittest
from decimal import Decimal
from unittest import mock

from omni_prod.conversation.store import MemoryConversationStore
from omni_prod.conversation.supervisor import ConversationSupervisor
from omni_prod.intake import budget as B
from omni_prod.intake import provider_chain as PC
from omni_prod.intake import reservation_worker as W
from omni_prod.intake.interpreter import ModelInterpreter
from omni_prod.providers import venice_gateway as V
from omni_prod.providers.venice import VeniceBudgetExceeded, VeniceKeyMissing
from tests.test_conversation_os import MemoryBriefs

# 2026-10-28: the intake conversation runs only on OMNI_VENICE_ALLOWED_MODELS (fail closed without it)
# The worker host opens external spend explicitly (infra/worker-host/.env.example); #93 makes the intake honour it.
OPEN = {'OMNI_ZERO_COST_MODE': '0', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '1'}
KEY = {'VENICE_API_KEY1': 'test-key', 'OMNI_VENICE_ALLOWED_MODELS': 'private-e2ee', **OPEN}
VENICE_ENV = {'OMNI_INTAKE_PROVIDER': 'venice', 'OMNI_VENICE_PRICE_CEILING_USD_PER_M': '1,4',
              'OMNI_VENICE_ALLOWED_MODELS': 'private-e2ee'}
VQUOTE = {'provider': 'venice', 'venice_ceiling_usd_per_m': ['1', '4'], 'max_tokens': 500, 'task': 'conversation',
          'venice_allowed_models': ['private-e2ee']}
AUTH = {'OMNI_INTAKE_MODEL': '1', 'OMNI_INTAKE_VIA_WORKER': '1', 'OMNI_INTAKE_MODEL_BUDGET_USD': '0.05',
        'OMNI_INTAKE_DAILY_BUDGET_USD': '0.5'}
MSG = 'אתר לחנות פרחים עם משלוחים לאילת ותשלום במזומן בלבד'
SCREENS = 'קטלוג פרחים, טופס הזמנה עם כתובת למשלוח באילת, ותשלום במזומן בלבד בעת המסירה'
ANSWER = {'language': 'he', 'product_family': 'website',
          'proposals': [{'field': 'screens', 'value': SCREENS, 'confidence': 'high', 'evidence': 'משלוחים לאילת'}],
          'requirements': ['משלוחים לאילת', 'תשלום במזומן בלבד, ללא סליקה באתר'],
          'reply': 'הבנתי: חנות פרחים שמשלוחיה לאילת, והתשלום במזומן בלבד, כך שלא אוסיף סליקה באתר.'}
MODELS = {'data': [
    {'id': 'anon-cheap', 'model_spec': {'privacy': 'anonymized', 'pricing': {'input': {'usd': 0.01}, 'output': {'usd': 0.01}}}},
    {'id': 'private-e2ee', 'model_spec': {'privacy': 'private', 'capabilities': {'supportsE2EE': True},
                                          'pricing': {'input': {'usd': 0.5}, 'output': {'usd': 2}}}}]}


class FakeVenice:
    """The real Venice API shape; records every request so tests can see what was (not) sent."""
    def __init__(self, content=None, *, cost='0.0007', usage=True, chat_status=200, models_status=200):
        self.content = json.dumps(ANSWER, ensure_ascii=False) if content is None else content
        self.cost, self.usage, self.chat_status, self.models_status = cost, usage, chat_status, models_status
        self.calls = []

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append((method, url.rsplit('/api/v1', 1)[-1], body))
        if method == 'GET':
            return self.models_status, (MODELS if self.models_status == 200 else {})
        if self.chat_status != 200:
            return self.chat_status, {}
        out = {'choices': [{'message': {'content': self.content}}]}
        if self.usage:
            out['usage'] = {'prompt_tokens': 900, 'completion_tokens': 120}
        if self.cost is not None:
            out['cost'] = {'usd': self.cost}
        return 200, out

    @property
    def chats(self):
        return [c for c in self.calls if c[0] == 'POST']


def gateway(fake, quoted='0.05', env=KEY):
    return V.VeniceIntakeGateway(Decimal(quoted), env=env, transport=fake)


class GatewayTests(unittest.TestCase):
    def test_selected_only_by_env(self):
        self.assertTrue(V.selected({'OMNI_INTAKE_PROVIDER': 'venice'}))
        for env in ({}, {'OMNI_INTAKE_PROVIDER': ''}, {'OMNI_INTAKE_PROVIDER': 'routed'}):
            self.assertFalse(V.selected(env))
        # 2026-12-07: an unknown value is an error, never read as "not Venice" (CLAUDE.md section 3)
        with self.assertRaises(ValueError):
            V.selected({'OMNI_INTAKE_PROVIDER': 'openrouter'})

    def test_worker_uses_the_provider_the_reservation_was_quoted_for(self):
        with mock.patch.dict(os.environ, KEY):
            self.assertIsInstance(W.build_gateway(Decimal('0.05'), (), quote=VQUOTE), V.VeniceIntakeGateway)
        # a Gemini-quoted reservation never runs on Venice, even with the worker env set to venice
        with mock.patch.dict(os.environ, {**KEY, **VENICE_ENV}), \
                mock.patch('omni_prod.routed_gateway.RoutedModelGateway', lambda **kw: 'routed'):
            self.assertEqual(W.build_gateway(Decimal('0.05'), (), quote={'max_tokens': 500}), 'routed')

    def test_missing_key_fails_when_built_so_the_reservation_is_released(self):
        with self.assertRaises(VeniceKeyMissing):
            gateway(FakeVenice(), env={})
        with mock.patch.dict(os.environ, OPEN, clear=True):
            # 2026-12-07: the Venice leg of the chain is left out and, with no other provider configured, no leg is left
            with self.assertRaises(PC.IntakeProvidersExhausted) as ctx:
                W.build_gateway(Decimal('0.05'), (), quote=VQUOTE)
            self.assertIn('venice=VeniceKeyMissing', str(ctx.exception))

    def test_the_kill_switch_also_stops_a_venice_reservation(self):
        # #93: a Venice-quoted intake call is paid external spend too -- closed switches refuse it before any contact
        from omni_prod.model_policy import ModelPolicyViolation
        for closed in ({'OMNI_ZERO_COST_MODE': '1', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '1'},
                       {'OMNI_ZERO_COST_MODE': '0', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '0'}):
            with mock.patch.dict(os.environ, {**KEY, **closed}):
                with self.assertRaises(ModelPolicyViolation):
                    W.build_gateway(Decimal('0.05'), (), quote=VQUOTE)

    def test_quote_is_priced_at_the_venice_ceiling_and_covers_the_call(self):
        from omni_prod.intake.interpreter import MAX_OUTPUT_TOKENS, SYSTEM
        with mock.patch.dict(os.environ, VENICE_ENV):
            q = B.quote(system=SYSTEM, user=MSG, max_tokens=MAX_OUTPUT_TOKENS)
        self.assertEqual((q.envelope['provider'], q.envelope['venice_ceiling_usd_per_m']), ('venice', ['1', '4']))
        n_in = len((SYSTEM + MSG).encode()) + 64
        self.assertGreaterEqual(q.amount_usd, (Decimal(n_in) * 1 + Decimal(MAX_OUTPUT_TOKENS) * 4) / 1_000_000)
        # the gateway's own worst case at the same ceiling fits inside the reservation: the call is made
        fake = FakeVenice()
        g = V.VeniceIntakeGateway(q.amount_usd, ceiling=(Decimal('1'), Decimal('4')), env=KEY, transport=fake)
        g.complete_json(system=SYSTEM, user=MSG, max_tokens=MAX_OUTPUT_TOKENS, call_id='c1')
        self.assertEqual(len(fake.chats), 1)
        for bad in ('', 'x', '1', '0,4', '1,-1', 'nan,1'):
            with self.subTest(ceiling=bad), mock.patch.dict(os.environ, {**VENICE_ENV,
                                                                         'OMNI_VENICE_PRICE_CEILING_USD_PER_M': bad}):
                with self.assertRaises(B.QuoteUnavailable):
                    B.quote(system=SYSTEM, user=MSG, max_tokens=MAX_OUTPUT_TOKENS)

    def test_negative_control_gemini_quote_cannot_pay_for_venice(self):
        """The hole this PR closes: a reservation priced on the Gemini catalog is too small for a Venice model,
        so every call was refused before contact and the conversation silently stayed deterministic."""
        from omni_prod.intake.interpreter import SYSTEM
        tokens = 700   # pinned: the control is about catalogs, not the output limit (raised to 1400 on 2026-11-08)
        q = B.quote(system=SYSTEM, user=MSG, max_tokens=tokens)                  # no venice env: Gemini catalog
        fake = FakeVenice()
        g = V.VeniceIntakeGateway(q.amount_usd, env=KEY, transport=fake)
        with self.assertRaises(VeniceBudgetExceeded):
            g.complete_json(system=SYSTEM, user=MSG, max_tokens=tokens, call_id='c1')
        self.assertEqual(fake.chats, [])

    def test_models_over_the_ceiling_are_never_selected(self):
        fake = FakeVenice()
        g = V.VeniceIntakeGateway(Decimal('1'), ceiling=(Decimal('0.4'), Decimal('4')), env=KEY, transport=fake)
        with self.assertRaises(Exception):                                   # private model costs 0.5 > 0.4
            g.complete_json(system='S', user=MSG, max_tokens=100, call_id='c1')
        self.assertEqual(fake.chats, [])

    def test_call_shape_private_model_no_venice_prompt_no_retries(self):
        fake = FakeVenice()
        out = gateway(fake).complete_json(system='SYS', user=MSG, max_tokens=500, task='conversation', call_id='c1')
        self.assertEqual(out, ANSWER)
        (_, path, body), = fake.chats
        self.assertEqual(path, '/chat/completions')
        self.assertEqual(body['model'], 'private-e2ee')                     # never the cheaper non-private one
        self.assertEqual(body['venice_parameters'], {'include_venice_system_prompt': False,
                                                     'strip_thinking_response': True,
                                                     'disable_thinking': True})
        self.assertEqual([m['content'] for m in body['messages'][1:]], ['SYS', MSG])
        self.assertEqual(body['max_tokens'], 500)
        fake503 = FakeVenice(chat_status=503)
        with self.assertRaises(Exception):
            gateway(fake503).complete_json(system='S', user=MSG, max_tokens=100, call_id='c1')
        self.assertEqual(len(fake503.chats), 1)                             # one paid attempt, never a second

    def test_metering_states(self):
        g = gateway(FakeVenice())
        g.complete_json(system='S', user=MSG, max_tokens=500, call_id='c1')
        m = W.meter(g, {'max_tokens': 500}, call_id='c1')
        self.assertEqual((m['cost_state'], m['actual_usd'], m['provider'], m['model']),
                         (B.CONFIRMED, Decimal('0.0007'), 'venice', 'private-e2ee'))
        g = gateway(FakeVenice(cost=None))                                  # usage but no cost.usd
        g.complete_json(system='S', user=MSG, max_tokens=500, call_id='c1')
        self.assertEqual(W.meter(g, {'max_tokens': 500}, call_id='c1')['cost_state'], B.COST_UNKNOWN)
        g = gateway(FakeVenice(chat_status=500))                            # contacted, then failed
        with self.assertRaises(Exception):
            g.complete_json(system='S', user=MSG, max_tokens=500, call_id='c1')
        self.assertEqual(W.meter(g, {'max_tokens': 500}, call_id='c1')['cost_state'], B.COST_UNKNOWN)   # never "free"

    def test_quote_too_small_is_refused_before_the_prompt_leaves(self):
        fake = FakeVenice()
        g = gateway(fake, quoted='0.0001')
        with self.assertRaises(VeniceBudgetExceeded):
            g.complete_json(system='S' * 2000, user=MSG, max_tokens=800, call_id='c1')
        self.assertEqual(fake.chats, [])
        m = W.meter(g, {'max_tokens': 800}, call_id='c1')
        self.assertEqual((m['contacted'], m['cost_state']), (False, B.CONFIRMED_ZERO))

    def test_models_list_failure_is_not_a_paid_contact(self):
        g = gateway(FakeVenice(models_status=503))
        with self.assertRaises(Exception):
            g.complete_json(system='S', user=MSG, max_tokens=100, call_id='c1')
        self.assertFalse(W.meter(g, {'max_tokens': 100}, call_id='c1')['contacted'])

    def test_the_json_object_is_found_and_plain_text_is_kept(self):
        # 2026-11-08: Claude Haiku via Venice put text around the JSON. The object is the answer; text without
        # any object is not JSON, and it is kept on the error for the log only: since 2026-11-29 it is never the
        # customer's reply (tests/test_long_brief_gets_a_real_answer.py).
        body = json.dumps(ANSWER, ensure_ascii=False)
        self.assertEqual(V.parse_json_object('```json\n' + body + '\n```'), ANSWER)
        for ok in (body + '\nאגב, הוספתי גם סליקה.', 'הנה: ' + body):
            with self.subTest(ok=ok[:30]):
                self.assertEqual(V.parse_json_object(ok), ANSWER)
        for bad in ('[1, 2]', ''):
            with self.subTest(bad=bad[:30]):
                with self.assertRaises(V.VeniceOutputInvalid):
                    V.parse_json_object(bad)
        with self.assertRaises(V.VeniceOutputInvalid) as caught:
            V.parse_json_object('שלום! לכמה מתאמנות יש מקום בכל שיעור?')
        self.assertEqual(caught.exception.text, 'שלום! לכמה מתאמנות יש מקום בכל שיעור?')

    def test_each_call_is_metered_alone(self):
        # 2026-11-18: by its call id, not by emptying the ledger before each call. The ledger keeps all three.
        g = gateway(FakeVenice())
        for i in range(3):
            g.complete_json(system='S', user=MSG, max_tokens=500, call_id=f'c{i}')
        self.assertEqual(len(g.recorder.records), 3)
        for i in range(3):
            self.assertEqual(W.meter(g, {'max_tokens': 500}, call_id=f'c{i}')['actual_usd'], Decimal('0.0007'))

    def test_a_call_without_an_id_is_refused_before_contact(self):
        fake = FakeVenice()
        with self.assertRaises(ValueError):
            gateway(fake).complete_json(system='S', user=MSG, max_tokens=500, call_id='')
        self.assertEqual(fake.chats, [])

    def test_worker_executes_a_reservation_on_venice(self):
        """execute_reservation is unchanged; only the factory differs."""
        fake, real = FakeVenice(), V.VeniceIntakeGateway
        calls = {}

        class Svc:
            def __init__(self, pool): pass
            def claim(self, rid, **kw):
                return mock.Mock(id=rid, quote={**VQUOTE, 'allowed_models': ['venice:private']},
                                 quoted_usd=Decimal('0.05'))
            def payload(self, rid): return {'system': 'S', 'user': MSG, 'max_tokens': 500, 'task': 'conversation'}
            def mark_executing(self, r, **kw): return True
            def release(self, rid, **kw): calls['released'] = kw
            def settle(self, r, **kw):
                calls.update(kw)
                return mock.Mock(state='SETTLED', cost_state=kw['cost_state'], actual_usd=kw['actual_usd'],
                                 model=kw['model'])
        with mock.patch.object(B, 'ReservationService', Svc), \
                mock.patch.object(W, '_reserved_task', lambda payload, quote: 'conversation'), \
                mock.patch.dict(os.environ, KEY), \
                mock.patch.object(V, 'VeniceIntakeGateway', lambda q, **kw: real(q, env=KEY, transport=fake, **kw)):
            out = W.execute_reservation(None, 'irs_1', worker_id='w')
        self.assertTrue(out['ok'])
        self.assertEqual((calls['cost_state'], calls['actual_usd'], calls['provider'], calls['model']),
                         (B.CONFIRMED, Decimal('0.0007'), 'venice', 'private-e2ee'))
        self.assertEqual(calls['result']['raw'], ANSWER)


class CustomerWordsEvidence(unittest.TestCase):
    """The answer comes from what the customer wrote, not from the catalog."""

    def run_turn(self, interpreter):
        briefs = MemoryBriefs()
        s = ConversationSupervisor(briefs=briefs, store=MemoryConversationStore(), worker_interpreter=interpreter)
        with mock.patch.dict(os.environ, AUTH):
            t = s.turn(project_id='p', account_id='a', message=MSG, lang='he')
        return t, briefs.latest('p').brief

    def test_venice_answer_is_derived_from_the_customer_words(self):
        fake = FakeVenice()
        t, brief = self.run_turn(ModelInterpreter(gateway(fake)))
        self.assertEqual(len(fake.chats), 1)
        self.assertIn(MSG, fake.chats[0][2]['messages'][-1]['content'])     # Venice saw the customer's words
        self.assertEqual(t.interpretation['interpreter'], 'model+deterministic')
        self.assertEqual((t.interpretation['cost_state'], t.interpretation['cost_usd']), (B.CONFIRMED, '0.0007'))
        self.assertTrue(t.reply.startswith(ANSWER['reply']))   # CEO 2026-11-08: Venice's reply IS the answer ...
        # ... and no quick-reply buttons while Venice leads -- except the next question for a field only the customer
        # may set (#330, Michael 2026-11-12), shown as its card. Kept narrow (Michael 19:45): at most ONE question,
        # only delegable=False. Since Michael 2026-11-13 the card asks it and the text does not repeat it.
        self.assertLessEqual(len(t.questions), 1)
        self.assertTrue(all(q.delegable is False for q in t.questions))
        self.assertEqual(t.reply, ANSWER['reply'])
        for words in ('אילת', 'מזומן'):
            self.assertIn(words, t.reply)
        self.assertEqual(t.interpretation['requirements'], ANSWER['requirements'])
        self.assertEqual(brief.fields['screens']['value'], SCREENS)         # a decision in the saved brief

    def test_negative_control_catalog_alone_cannot_produce_it(self):
        t, brief = self.run_turn(None)                                       # same message, no model route
        self.assertNotEqual(t.interpretation['interpreter'], 'model+deterministic')
        for words in ('אילת', 'מזומן'):
            self.assertNotIn(words, t.reply)
        self.assertNotEqual(brief.fields['screens']['value'], SCREENS)

    def test_ungrounded_model_claims_do_not_reach_the_brief(self):
        bad = dict(ANSWER, proposals=[{'field': 'screens', 'value': 'מערכת CRM מלאה', 'confidence': 'high',
                                       'evidence': 'מערכת CRM'}])
        t, brief = self.run_turn(ModelInterpreter(gateway(FakeVenice(json.dumps(bad, ensure_ascii=False)))))
        self.assertNotEqual(brief.fields['screens']['value'], 'מערכת CRM מלאה')
        self.assertIn('screens: evidence not found in the message', t.interpretation['dropped'])

    def test_venice_down_the_conversation_continues_deterministically(self):
        t, brief = self.run_turn(ModelInterpreter(gateway(FakeVenice(chat_status=500))))
        self.assertEqual(t.interpretation['interpreter'], 'deterministic (model call failed)')
        self.assertEqual(t.interpretation['cost_state'], B.COST_UNKNOWN)
        self.assertTrue(t.reply)


# ------------------------------------------------------------------ real reservation route (PostgreSQL) --
from tests.evidence_notice import notice                      # noqa: E402
from tests.test_intake_budget_pg import PG                    # noqa: E402  (skips without M4D2_DATABASE_URL)


class VeniceThroughTheReservationRoute(PG):
    """The production route, end to end: supervisor -> ReservedWorkerInterpreter -> reservation in REAL PostgreSQL
    (quoted at the Venice ceiling) -> worker execute_reservation -> build_gateway (no gateway_factory) ->
    VeniceIntakeGateway -> settle -> the reply the customer reads. Only the HTTP transport is fake."""
    pool_size = 10
    AUTH = {**AUTH, 'OMNI_INTAKE_DAILY_BUDGET_USD': '0.50', 'OMNI_INTAKE_WAIT_SECONDS': '15', **KEY, **VENICE_ENV}

    def turn(self, fake, env, project):
        import threading
        from omni_prod.conversation.store import MemoryConversationStore
        from omni_prod.conversation.supervisor import ConversationSupervisor
        real = V.VeniceIntakeGateway

        def enqueue(rid):                                     # stands in for RQ: a worker thread, no factory
            threading.Thread(target=W.execute_reservation, args=(self.pool, rid), daemon=True).start()
        sup = ConversationSupervisor(briefs=MemoryBriefs(), store=MemoryConversationStore(),
                                     reservations=self.svc, enqueue=enqueue)
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(V, 'VeniceIntakeGateway', lambda q, **kw: real(q, transport=fake, **kw)):
            return sup.turn(project_id=project, account_id='tenantV', message=MSG, request_key='rk-' + project,
                            lang='he')

    def test_conversation_reaches_venice_through_the_reservation(self):
        fake = FakeVenice()
        t = self.turn(fake, self.AUTH, 'venice-e2e')
        self.assertEqual(len(fake.chats), 1, 'Venice was called exactly once')
        self.assertIn(MSG, fake.chats[0][2]['messages'][-1]['content'])
        r = self.svc.get(t.reservation_id, account_id='tenantV')
        self.assertEqual(r.quote['provider'], 'venice')
        self.assertEqual((r.state, r.cost_state, r.actual_usd, r.model),
                         (B.SETTLED, B.CONFIRMED, Decimal('0.0007'), 'private-e2ee'))
        self.assertLessEqual(r.actual_usd, r.quoted_usd)
        self.assertEqual(t.interpretation['interpreter'], 'model:private-e2ee+deterministic')
        self.assertTrue(t.reply.startswith(ANSWER['reply']))
        for words in ('אילת', 'מזומן'):
            self.assertIn(words, t.reply)
        notice('venice-e2e PASS', f'reservation {r.id} quoted {r.quoted_usd} provider venice -> 1 Venice call model '
                                  f'{r.model} settled {r.cost_state} {r.actual_usd} interpreter '
                                  f'{t.interpretation["interpreter"]} reply derived from the customer words')

    def test_negative_control_without_the_model_the_answer_disappears(self):
        fake = FakeVenice()
        t = self.turn(fake, {**self.AUTH, 'OMNI_INTAKE_MODEL': '0'}, 'venice-off')
        self.assertEqual(fake.chats, [])
        self.assertIsNone(t.reservation_id)
        self.assertEqual(t.interpretation['interpreter'], 'deterministic')
        for words in ('אילת', 'מזומן'):
            self.assertNotIn(words, t.reply)
        notice('venice-e2e negative control PASS', 'OMNI_INTAKE_MODEL=0 -> 0 Venice calls and no reservation and '
                                                   'interpreter deterministic and the customer-word answer is absent')


if __name__ == '__main__':
    unittest.main()


class ReasoningModelOutputTests(unittest.TestCase):
    def test_visible_thinking_before_the_json_is_not_the_answer(self):
        from omni_prod.providers.venice_gateway import parse_json_object
        self.assertEqual(parse_json_object('<think>\nweighing {options}\n</think>\n{"reply": "שלום"}'), {'reply': 'שלום'})
        self.assertEqual(parse_json_object('```json\n{"a": 1}\n```'), {'a': 1})
