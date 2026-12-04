"""Prompt cache for the repair loop (2026-12-01).

Production, 14 days to 2026-12-01 (task_attempts, read only): 182 repair calls to claude-sonnet-5-5 carried 17,919 input
tokens on average and 0 cached tokens -- $7.09, the largest cost line of the builds. A repair round is up to ten calls
that repeat the system prompt, the spec and the failures and add one step each; the step prompt put what changes at
every step (`repository`, `steps_left`) BEFORE the steps so far, so no two calls shared more than the spec and the
failures. Three parts, each crossing the real code (the real AgenticRepairAgent, the real RoutedModelGateway and the real
OpenAICompatibleGateway; only `urlopen` is replaced):

  1. the step prompt is ordered so that every step starts with the previous step's text (agentic_repair.step_prompt);
  2. with OMNI_PROMPT_CACHE=on the native Anthropic request marks cache breakpoints at the caller's breaks
     (model_gateway.cache_blocks); off, the request is byte-identical to a request without them;
  3. a cached prompt is metered at what it costs: a written token at 1.25 x input, a read token at 0.1 x, and the whole
     prompt is recorded as input (provider_usage, attempt_ledger.metered_cost).
"""
import io
import json
import os
import unittest
from decimal import Decimal
from unittest import mock

from omni_prod.agentic_repair import ACTION_SCHEMA, AgenticRepairAgent, step_prompt
from omni_prod.attempt_ledger import CACHE_READ_RATE, CACHE_WRITE_RATE, metered_cost
from omni_prod.model_gateway import (MAX_CACHE_BLOCKS, PROMPT_CACHE_FLAG, ModelEndpoint, OpenAICompatibleGateway,
                                     cache_blocks, prompt_cache_on)
from omni_prod.provider_usage import parse_openai_compatible_usage


class _Resp(io.BytesIO):
    headers = {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _http(style, usage=None, answer='{"action": "submit"}'):
    """A real OpenAICompatibleGateway whose transport records the request body and answers `answer`."""
    sent = []

    def urlopen(req, timeout=None):
        sent.append(json.loads(req.data.decode('utf-8')))
        if style == 'anthropic':
            body = {'id': f'msg_{len(sent)}', 'content': [{'type': 'text', 'text': answer}], 'stop_reason': 'end_turn',
                    'usage': usage or {'input_tokens': 1, 'output_tokens': 1}}
        else:
            body = {'id': f'c_{len(sent)}', 'choices': [{'message': {'content': answer}, 'finish_reason': 'stop'}],
                    'usage': usage or {'prompt_tokens': 1, 'completion_tokens': 1}}
        return _Resp(json.dumps(body).encode())

    def factory(endpoint=None):
        ep = endpoint or ModelEndpoint(name='m', base_url='https://example.invalid/v1', model='claude-sonnet-5-5',
                                       api_style=style)
        return OpenAICompatibleGateway(ep, urlopen=urlopen)
    return factory, sent


def _flag(value):
    return mock.patch.dict(os.environ, {PROMPT_CACHE_FLAG: value})


class _Spec:
    def to_dict(self):
        return {'title': 'מסגריית הצפון', 'acceptance': [{'id': 'A1', 'text': 'הטלפון מוצג'}]}


class _Fallback:
    def repair(self, **kw):
        raise AssertionError('the agentic round answers in these tests')


BASE = {'api.py': 'def handle():\n    return 1\n', 'static/index.html': '<h1>x</h1>\n'}
FAILURES = [{'acceptance_id': 'A1', 'message': 'boom', 'evidence': 'api.py:2'}]
ANSWERS = [{'action': 'read', 'paths': ['api.py']},
           {'action': 'search', 'pattern': 'handle'},
           {'action': 'edit', 'files': [{'path': 'api.py', 'content': 'def handle():\n    return 2\n'}]},
           {'action': 'submit', 'note': 'wrong value'}]


class _Recorder:
    """A gateway that takes cache breaks: records each step's text and breaks, answers in order."""
    accepts_cache_breaks = True

    def __init__(self, answers):
        self.answers, self.calls = list(answers), []

    def complete_json(self, **kw):
        self.calls.append(kw)
        return self.answers.pop(0)


def _round(gateway):
    agent = AgenticRepairAgent(gateway, fallback=_Fallback(), max_steps=6)
    return agent.repair(spec=_Spec(), repo_summary={'_repository': dict(BASE), 'candidate_files': ['api.py']},
                        failures=FAILURES)


class TheStepPromptStartsWithThePreviousStep(unittest.TestCase):
    def setUp(self):
        self.gw = _Recorder(ANSWERS)
        self.patch = _round(self.gw)

    def test_the_round_still_repairs(self):
        self.assertEqual([p.path for p in self.patch], ['api.py'])
        self.assertEqual(len(self.gw.calls), 4)

    def test_every_step_is_one_json_object_with_the_same_keys_and_values_as_before(self):
        for n, call in enumerate(self.gw.calls):
            payload = json.loads(call['user'])
            self.assertEqual(set(payload), {'spec', 'failures', 'repository', 'candidate_files', 'edited',
                                            'steps_left', 'history'})
            self.assertEqual(payload['spec'], _Spec().to_dict())
            self.assertEqual(payload['failures'], FAILURES)
            self.assertEqual(payload['steps_left'], 6 - n)
            self.assertEqual(len(payload['history']), n)
        self.assertEqual(json.loads(self.gw.calls[3]['user'])['edited'], ['api.py'])

    def test_each_step_starts_with_everything_the_previous_step_marked_stable(self):
        calls = self.gw.calls
        for before, after in zip(calls, calls[1:]):
            stable = before['user'][:before['cache_breaks'][-1]]
            self.assertTrue(after['user'].startswith(stable), 'a step must start with the previous step\'s stable text')
            # and the previous step's last break is a block boundary of this step: the entry it wrote can be found
            self.assertIn(before['cache_breaks'][-1], after['cache_breaks'])
            self.assertGreater(after['cache_breaks'][-1], before['cache_breaks'][-1])   # one more step is stable now

    def test_what_changes_every_step_comes_after_the_last_break(self):
        for call in self.gw.calls:
            tail = call['user'][call['cache_breaks'][-1]:]
            for key in ('"repository"', '"edited"', '"steps_left"'):
                self.assertIn(key, tail)
                self.assertNotIn(key, call['user'][:call['cache_breaks'][-1]].replace(json.dumps(FAILURES), ''))

    def test_the_first_break_ends_the_spec_and_is_the_same_in_every_step(self):
        firsts = {call['cache_breaks'][0] for call in self.gw.calls}
        self.assertEqual(len(firsts), 1)
        first = firsts.pop()
        self.assertEqual(json.loads(self.gw.calls[0]['user'][:first] + '}'), {'spec': _Spec().to_dict()})

    def test_a_gateway_that_does_not_take_breaks_gets_no_new_keyword(self):
        class Plain(_Recorder):
            accepts_cache_breaks = False
        gw = Plain(ANSWERS)
        _round(gw)
        self.assertTrue(all('cache_breaks' not in c for c in gw.calls))
        self.assertTrue(all(c['schema'] is ACTION_SCHEMA for c in gw.calls))

    def test_a_payload_with_an_unknown_key_is_refused(self):
        payload = json.loads(self.gw.calls[0]['user'])
        with self.assertRaises(ValueError):
            step_prompt({**payload, 'extra': 1})
        with self.assertRaises(ValueError):
            step_prompt({k: v for k, v in payload.items() if k != 'edited'})


USER, BREAKS = 'AAAA-spec|BBBB-round|CCCC-step0|DDDD-tail', (10, 21, 32)


class TheAnthropicRequestMarksTheBreaks(unittest.TestCase):
    def test_flag_on_the_text_is_blocks_with_breakpoints_on_the_first_and_the_last_before_the_tail(self):
        factory, sent = _http('anthropic')
        with _flag('on'):
            factory().complete_json(system='s', user=USER, schema=ACTION_SCHEMA, cache_breaks=BREAKS)
        blocks = sent[0]['messages'][0]['content']
        self.assertEqual([b['text'] for b in blocks], ['AAAA-spec|', 'BBBB-round|', 'CCCC-step0|', 'DDDD-tail'])
        self.assertEqual([b.get('cache_control') for b in blocks],
                         [{'type': 'ephemeral'}, None, {'type': 'ephemeral'}, None])
        self.assertEqual(''.join(b['text'] for b in blocks), USER)
        self.assertEqual(sent[0]['output_config'], {'format': {'type': 'json_schema', 'schema': ACTION_SCHEMA}})

    def test_flag_off_the_request_is_byte_identical_to_a_request_without_breaks(self):
        factory, sent = _http('anthropic')
        with _flag('off'):
            factory().complete_json(system='s', user=USER, schema=ACTION_SCHEMA, cache_breaks=BREAKS)
            factory().complete_json(system='s', user=USER, schema=ACTION_SCHEMA)
        self.assertEqual(sent[0], sent[1])
        self.assertEqual(sent[0]['messages'][0]['content'], USER)
        self.assertNotIn('cache_control', json.dumps(sent[0]))

    def test_the_flag_is_off_by_default(self):
        factory, sent = _http('anthropic')
        env = {k: v for k, v in os.environ.items() if k != PROMPT_CACHE_FLAG}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertFalse(prompt_cache_on())
            factory().complete_json(system='s', user=USER, cache_breaks=BREAKS)
        self.assertEqual(sent[0]['messages'][0]['content'], USER)

    def test_an_unknown_flag_value_raises(self):
        factory, sent = _http('anthropic')
        with _flag('yes'):
            with self.assertRaises(ValueError):
                factory().complete_json(system='s', user=USER, cache_breaks=BREAKS)
        self.assertEqual(sent, [])                       # nothing was sent

    def test_no_breaks_no_blocks_even_with_the_flag_on(self):
        factory, sent = _http('anthropic')
        with _flag('on'):
            factory().complete_json(system='s', user=USER)
        self.assertEqual(sent[0]['messages'][0]['content'], USER)

    def test_other_styles_never_carry_cache_control(self):
        for style in ('openai', 'openai_reasoning'):
            factory, sent = _http(style)
            with _flag('on'):
                factory().complete_json(system='s', user=USER, cache_breaks=BREAKS)
            self.assertEqual(sent[0]['messages'][1]['content'], USER)
            self.assertNotIn('cache_control', json.dumps(sent[0]))

    def test_images_stay_first_and_the_text_blocks_follow(self):
        factory, sent = _http('anthropic')
        with _flag('on'):
            factory().complete_json(system='s', user=USER, images=(b'\x89PNG\r\n\x1a\n0000',), cache_breaks=BREAKS)
        content = sent[0]['messages'][0]['content']
        self.assertEqual([b['type'] for b in content], ['image', 'text', 'text', 'text', 'text'])
        self.assertEqual(''.join(b['text'] for b in content[1:]), USER)


class CacheBlocks(unittest.TestCase):
    def test_breaks_must_be_strictly_increasing_offsets_inside_the_text(self):
        for bad in ((), (0, 5), (5, 5), (7, 5), (5, len(USER)), (5, 999), (-1,)):
            with self.assertRaises(ValueError, msg=str(bad)):
                cache_blocks(USER, bad)

    def test_no_block_is_empty(self):
        self.assertTrue(all(b['text'] for b in cache_blocks(USER, BREAKS)))

    def test_too_many_breaks_keep_the_first_and_the_newest(self):
        text = 'x' * 400
        breaks = tuple(range(10, 10 + 10 * (MAX_CACHE_BLOCKS + 9), 10))
        blocks = cache_blocks(text, breaks)
        self.assertEqual(len(blocks), MAX_CACHE_BLOCKS + 1)
        self.assertEqual(''.join(b['text'] for b in blocks), text)
        self.assertEqual(blocks[0]['text'], 'x' * 10)                               # the build's part is kept
        self.assertEqual(sum('cache_control' in b for b in blocks), 2)
        self.assertEqual(len(''.join(b['text'] for b in blocks[:-1])), breaks[-1])  # the newest break is kept


SONNET = type('Option', (), {'input_per_million': Decimal('2'), 'output_per_million': Decimal('10'),
                             'price_known': True})()


class ACachedPromptIsMeteredAtWhatItCosts(unittest.TestCase):
    def usage(self, block):
        return parse_openai_compatible_usage({'id': 'msg_1', 'usage': block}, {}, provider='anthropic', model='m',
                                             external=True)

    def test_anthropic_cache_parts_are_added_into_the_whole_prompt(self):
        u = self.usage({'input_tokens': 2000, 'cache_read_input_tokens': 6000, 'cache_creation_input_tokens': 2000,
                        'output_tokens': 100})
        self.assertEqual((u.input_tokens, u.cached_tokens, u.cache_write_tokens, u.cache_priced),
                         (10000, 6000, 2000, True))
        self.assertEqual(u.to_dict()['cache_write_tokens'], 2000)

    def test_the_metered_cost_prices_each_part_at_its_rate(self):
        u = self.usage({'input_tokens': 2000, 'cache_read_input_tokens': 6000, 'cache_creation_input_tokens': 2000,
                        'output_tokens': 100})
        self.assertEqual((CACHE_WRITE_RATE, CACHE_READ_RATE), (Decimal('1.25'), Decimal('0.1')))
        # (2000 plain + 2000 x 1.25 written + 6000 x 0.1 read) x $2/M + 100 x $10/M
        self.assertEqual(metered_cost(SONNET, u.input_tokens, u.output_tokens, usage=u), Decimal('0.0112'))
        # the same prompt with nothing cached costs more, and a first call (all written) costs more than plain
        self.assertEqual(metered_cost(SONNET, 10000, 100), Decimal('0.021'))
        first = self.usage({'input_tokens': 0, 'cache_read_input_tokens': 0, 'cache_creation_input_tokens': 10000,
                            'output_tokens': 100})
        self.assertEqual(metered_cost(SONNET, first.input_tokens, first.output_tokens, usage=first), Decimal('0.026'))

    def test_an_anthropic_answer_without_cache_fields_is_read_as_before(self):
        u = self.usage({'input_tokens': 1200, 'output_tokens': 50})
        self.assertEqual((u.input_tokens, u.cached_tokens, u.cache_write_tokens, u.cache_priced),
                         (1200, None, None, False))
        self.assertEqual(metered_cost(SONNET, u.input_tokens, u.output_tokens, usage=u),
                         metered_cost(SONNET, 1200, 50))

    def test_zero_cache_fields_change_nothing_in_the_cost(self):
        u = self.usage({'input_tokens': 1200, 'cache_read_input_tokens': 0, 'cache_creation_input_tokens': 0,
                        'output_tokens': 50})
        self.assertEqual(u.input_tokens, 1200)
        self.assertEqual(metered_cost(SONNET, u.input_tokens, u.output_tokens, usage=u), metered_cost(SONNET, 1200, 50))

    def test_openai_style_cached_tokens_stay_at_the_full_input_price(self):
        u = self.usage({'prompt_tokens': 10000, 'completion_tokens': 100,
                        'prompt_tokens_details': {'cached_tokens': 6000}})
        self.assertEqual((u.input_tokens, u.cached_tokens, u.cache_priced), (10000, 6000, False))
        self.assertEqual(metered_cost(SONNET, u.input_tokens, u.output_tokens, usage=u), Decimal('0.021'))

    def test_a_malformed_cache_field_leaves_the_usage_unpriced_by_cache(self):
        u = self.usage({'input_tokens': 1200, 'cache_read_input_tokens': 'many', 'output_tokens': 50})
        self.assertEqual((u.input_tokens, u.cache_priced), (1200, False))

    def test_parts_larger_than_the_prompt_are_refused(self):
        u = self.usage({'input_tokens': 10, 'cache_read_input_tokens': 5, 'cache_creation_input_tokens': 5,
                        'output_tokens': 1})
        with self.assertRaises(ValueError):
            metered_cost(SONNET, 5, 1, usage=u)


class TheRouterCarriesBreaksAndRecordsTheCachedCost(unittest.TestCase):
    def router(self, factory):
        from omni_prod.model_catalog import parse_model_catalog
        from omni_prod.model_policy import ModelUsePolicy
        from omni_prod.model_router import RoutingPolicy
        from omni_prod.routed_gateway import RoutedModelGateway
        catalog = [{'name': 'sonnet', 'provider': 'anthropic', 'base_url': 'https://a.example/v1',
                    'model': 'claude-sonnet-5-5', 'api': 'anthropic', 'api_key_env': 'KEY_ONE', 'quality': 90,
                    'input_per_million': '2', 'output_per_million': '10'}]
        return RoutedModelGateway(ranked=parse_model_catalog(json.dumps(catalog), {'KEY_ONE': 'x'}),
                                  routing_policy=RoutingPolicy(minimum_quality=0),
                                  policy=ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True,
                                                        external_budget_usd=Decimal('5'),
                                                        max_external_calls_per_build=20),
                                  gateway_factory=factory)

    def test_a_whole_round_through_the_real_router_and_the_real_http_gateway(self):
        usage = {'input_tokens': 2000, 'cache_read_input_tokens': 6000, 'cache_creation_input_tokens': 2000,
                 'output_tokens': 100}
        answers = [json.dumps(a) for a in ANSWERS]
        sent = []

        def urlopen(req, timeout=None):
            sent.append(json.loads(req.data.decode('utf-8')))
            body = {'id': f'msg_{len(sent)}', 'content': [{'type': 'text', 'text': answers[len(sent) - 1]}],
                    'stop_reason': 'end_turn', 'usage': usage}
            return _Resp(json.dumps(body).encode())
        gw = self.router(lambda endpoint: OpenAICompatibleGateway(endpoint, urlopen=urlopen))
        from omni_prod.attempt_ledger import TaskTaggedGateway
        with _flag('on'):
            patch = _round(TaskTaggedGateway(gw, 'repair'))
        self.assertEqual([p.path for p in patch], ['api.py'])
        self.assertEqual(len(sent), 4)
        for n, body in enumerate(sent):
            blocks = body['messages'][0]['content']
            self.assertIsInstance(blocks, list)
            self.assertEqual(len(blocks), 3 + n)                      # spec, round, one per earlier step, tail
            self.assertEqual([i for i, b in enumerate(blocks) if 'cache_control' in b], [0, len(blocks) - 2])
        # the entry step n wrote ends where a block of step n+1 ends
        for before, after in zip(sent, sent[1:]):
            wrote = ''.join(b['text'] for b in before['messages'][0]['content'][:-1])
            reads = [''.join(b['text'] for b in after['messages'][0]['content'][:k])
                     for k in range(1, len(after['messages'][0]['content']))]
            self.assertIn(wrote, reads)
        records = [r for r in gw.recorder.records if r.kind == 'provider_call']
        self.assertEqual(len(records), 4)
        for r in records:
            self.assertEqual((r.task_type, r.input_tokens, r.cached_tokens), ('repair', 10000, 6000))
            self.assertEqual(r.metered_cost_usd, Decimal('0.0112'))

    def test_a_provider_gateway_without_breaks_sees_no_new_keyword(self):
        seen = []

        class Old:
            def __init__(self, endpoint):
                self.endpoint, self.last_usage = endpoint, None

            def complete_json(self, *, system, user, max_tokens=4096, schema=None):
                seen.append(user)
                return {'action': 'submit'}
        gw = self.router(Old)
        self.assertTrue(gw.accepts_cache_breaks)
        gw.complete_json(system='s', user=USER, schema=ACTION_SCHEMA, cache_breaks=BREAKS)
        self.assertEqual(seen, [USER])


if __name__ == '__main__':
    unittest.main()
