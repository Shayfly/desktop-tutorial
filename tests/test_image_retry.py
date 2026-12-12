"""One second try for a generated image that does not match the request (the owner, 2026-11-30: "one extra paid image per
slot, about $0.04 on the Pro tier"; a second mismatch is reported loudly, never accepted).

The path under test is the real one: the capability stage (DurableCapabilityBuildStage + CapabilityExecutor + the memory
twin of the capability repository + the real assignments resolver) generates the image through a provider double; then
generated_images.install runs the real vision check (image_match) and, on a mismatch, the real ImageRetrier -- which
adds the `<slot>-retry` requirement, runs it through the same executor and reads the cost from the ledger. The only
stand-ins are the two boundaries that cost money or need a model: the image provider (it returns a PNG per call and says
what prompt it was sent) and the vision answer (a scripted list, one answer per question). The Postgres repository is
exercised with scripted cursors, like tests/test_worker_repository_parity.py."""
import json
import logging
import unittest
from decimal import Decimal
from types import SimpleNamespace

from omni_prod import generated_images as G
from omni_prod import image_match as M
from omni_prod import image_retry as R
from omni_prod.a4 import ITEM_PURPOSE
from omni_prod.capabilities import CapabilityPlan, CapabilityRequirement
from omni_prod.capability_executor import CapabilityExecutor
from omni_prod.capability_repository import MemoryCapabilityRepository, PostgresCapabilityRepository
from omni_prod.capability_worker import DurableCapabilityBuildStage
from omni_prod.provider_contracts import (
    ProviderArtifactPayload, ProviderCapability, ProviderExecutionResult, ProviderQuote, ProviderTaskHandle,
    ProviderTaskState)
from omni_prod.provider_registry import ProviderRegistry
from omni_prod.providers.image_provider import capability_assignments_resolver
from tests.test_generated_images_in_page import png
from tests.test_lens11_image_match import BEEF, EGGS, PROMPT, REQUEST, SUBJECT
from tests.test_m495_capability_executor import MemoryStore
from tests.test_m495_capability_repository import FakePool, ScriptedCursor
from tests.test_worker_repository_parity import _Cur, _Pool

ENGLISH = 'Fresh cuts of beef on butcher paper atop a marble counter, lit by cool morning light'
MAIN = 'cap-media-image-generate'
ITEM = 'cap-media-image-generate-item-1'
PRICE = Decimal('0.04')


class ImageProvider:
    """The paid boundary: one distinct PNG per request, at $0.04 a picture (flux-1.1-pro)."""
    name = 'media'
    durable_idempotency = True
    durable_result_retrieval = True
    paid_external = True

    def __init__(self):
        self.sent = []                      # (requirement id, the prompt that went to the model)
        self._requirements = {}

    def capabilities(self):
        return (ProviderCapability(G.IMAGE_CAPABILITY, ('image/png',), True),)

    def health(self):
        return 'HEALTHY'

    def quote(self, requirement):
        return ProviderQuote('media', G.IMAGE_CAPABILITY, PRICE, PRICE, 'flux-1.1-pro:0.04', 'image', Decimal('1'))

    def submit(self, requirement, *, idempotency_key):
        self.sent.append((requirement.id, requirement.constraints.get('prompt')))
        self._requirements[f'task-{len(self.sent)}'] = requirement
        return ProviderTaskHandle('media', f'task-{len(self.sent)}', requirement.id, idempotency_key)

    def poll(self, handle):
        return ProviderTaskState('SUCCEEDED', 1.0)

    def collect(self, handle):
        n = len(self.sent)
        return ProviderExecutionResult(
            artifacts=(), actual_cost_usd=PRICE, usage={'images': 1}, evidence={'provider_request': handle.provider_task_id},
            payloads=(ProviderArtifactPayload('image/png', png(64, 36, 10 * n), filename=f'image-{n}.png'),))

    def cancel(self, handle):
        return None


class Scripted:
    """The vision answer: one scripted answer per question, in order. The only model stand-in."""
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def complete_json(self, **kw):
        self.calls.append(kw)
        return self.answers.pop(0)


def image_plan(*extra, required=True):
    main = CapabilityRequirement(MAIN, G.IMAGE_CAPABILITY, 'hero/brand visual', required,
                                 constraints={'subject': SUBJECT, 'prompt': PROMPT, 'prompt_en': ENGLISH,
                                              'aspect_ratio': '16:9'})
    return CapabilityPlan((main,) + tuple(extra), ())


def item_requirement(subject='ענבים אדומים'):
    return CapabilityRequirement(ITEM, G.IMAGE_CAPABILITY, ITEM_PURPOSE, True,
                                 constraints={'subject': subject, 'prompt': 'Red grapes.',
                                              'prompt_en': 'Red grapes on a plate'})


class World:
    """A build that has been through the capability stage and is at the image check."""
    def __init__(self, plan, *, ceiling='0.50'):
        self.plan, self.provider, self.store = plan, ImageProvider(), MemoryStore()
        self.repo = MemoryCapabilityRepository()
        registry = ProviderRegistry((self.provider,))
        executor = CapabilityExecutor(provider_registry=registry, repository=self.repo, artifact_store=self.store,
                                      worker_id='w1', max_polls=3)
        self.stage = DurableCapabilityBuildStage(repository=self.repo, executor=executor,
                                                 assignments_resolver=capability_assignments_resolver(registry))
        self.ceiling = Decimal(ceiling)
        self.evidence = self.stage.prepare(build_id='b1', project_id='p1', plan=plan,
                                           authorized_maximum_usd=self.ceiling, now=1.0)
        self.engine = SimpleNamespace(core=SimpleNamespace(executor=SimpleNamespace(
            execute=lambda **kw: None), repository_transform=None))

    def retrier(self):
        return R.ImageRetrier(stage=self.stage, plan=self.plan, build_id='b1', project_id='p1', store=self.store,
                              authorized_maximum_usd=self.ceiling, prompt=REQUEST)

    def install(self, vision, *, retrier=True):
        return G.install(self.engine, prompt=REQUEST, plan=self.plan, evidence=self.evidence, store=self.store,
                         vision=vision, retrier=self.retrier() if retrier is True else retrier)


class TheSecondTry(unittest.TestCase):
    def test_a_mismatch_is_made_once_more_with_the_subject_clarified_and_the_second_is_used(self):
        w = World(image_plan())
        vision = Scripted(EGGS, BEEF)
        built = w.install(vision)
        self.assertIn('148ai-asset://image/1', built)
        # one extra paid image, with a clarified prompt that keeps the saved English description
        self.assertEqual([rid for rid, _ in w.provider.sent], [MAIN, MAIN + '-retry'])
        first, second = (p for _, p in w.provider.sent)
        self.assertEqual(first, PROMPT)
        self.assertIn(f'Main subject, large and centred in the frame: {ENGLISH}.', second)
        self.assertIn('exactly this subject', second)
        self.assertIn('No text, no letters, no logos', second)
        # the vision model is asked twice: the first picture, then the new one (never the same picture twice)
        self.assertEqual(len(vision.calls), 2)
        self.assertNotEqual(vision.calls[0]['images'], vision.calls[1]['images'])
        # the slot now holds the second picture, under the same marker and alt
        (image,) = w.engine.core.generated_images
        self.assertEqual((image.index, image.requirement_id, image.alt), (1, MAIN, SUBJECT))
        # evidence: the retry, and the verdict that came after it
        (row,) = w.engine.core.image_retry
        self.assertEqual((row['status'], row['requirement_id'], row['retry_requirement_id']),
                         ('REGENERATED', MAIN, MAIN + '-retry'))
        self.assertEqual(row['first_shows'], 'ביצים בקערה')
        self.assertEqual(row['retry_sha256'], image.sha256)
        self.assertNotEqual(row['first_sha256'], row['retry_sha256'])
        self.assertEqual(row['second_status'], 'MATCH')
        (verdict,) = w.engine.core.image_match
        self.assertEqual((verdict['status'], verdict['after_retry'], verdict['sha256']),
                         ('MATCH', True, image.sha256))

    def test_the_retry_is_in_the_cost_ledger_at_its_actual_price(self):
        w = World(image_plan())
        w.install(Scripted(EGGS, BEEF))
        events = {e['requirement_id']: e for e in w.repo.usage_for_build(build_id='b1')}
        self.assertEqual(set(events), {MAIN, MAIN + '-retry'})
        retry = events[MAIN + '-retry']
        self.assertEqual((retry['status'], retry['actual_cost_usd'], retry['maximum_cost_usd']),
                         ('SUCCEEDED', PRICE, PRICE))
        self.assertIn(':collect:', retry['event_key'])
        # the same ledger row is the evidence of the retry
        (row,) = w.engine.core.image_retry
        self.assertEqual(row['ledger']['event_key'], retry['event_key'])
        self.assertEqual(row['ledger']['actual_cost_usd'], '0.04')
        spend = sum((Decimal(str(e['actual_cost_usd'])) for e in w.repo.usage_for_build(build_id='b1')), Decimal('0'))
        self.assertEqual(spend, Decimal('0.08'))
        rows = {r['requirement_id']: r for r in w.repo.requirements(build_id='b1')}
        self.assertEqual(rows[MAIN + '-retry']['status'], 'VERIFIED')
        self.assertEqual(rows[MAIN + '-retry']['constraints']['retry_of'], MAIN)

    def test_a_picture_that_matches_costs_nothing_more(self):
        w = World(image_plan())
        vision = Scripted(BEEF)
        w.install(vision)
        self.assertEqual(len(w.provider.sent), 1)
        self.assertEqual(len(vision.calls), 1)                               # judged once, not twice
        self.assertEqual(w.engine.core.image_retry, [])
        self.assertEqual(len(w.repo.usage_for_build(build_id='b1')), 1)

    def test_a_second_mismatch_of_the_main_picture_stops_the_build_loudly(self):
        w = World(image_plan())
        with self.assertLogs('omni_prod.image_retry', level='ERROR') as logs:
            with self.assertRaises(M.ImageDoesNotMatch) as caught:
                w.install(Scripted(EGGS, EGGS))
        error = caught.exception
        self.assertIn('image_mismatch', str(error))
        self.assertIn('after one retry', str(error))
        self.assertIn(SUBJECT, str(error))
        self.assertTrue(any('IMAGE_MISMATCH_AFTER_RETRY' in line for line in logs.output))
        self.assertEqual(error.error_code, 'image_mismatch')
        (row,) = error.evidence['image_retry']
        self.assertEqual((row['status'], row['second_status']), ('REGENERATED', 'MISMATCH'))
        (verdict,) = error.evidence['image_match']
        self.assertEqual((verdict['status'], verdict['after_retry']), ('MISMATCH', True))
        self.assertEqual(len(w.provider.sent), 2)                            # never a third picture

    def test_a_slot_is_retried_once_ever(self):
        w = World(image_plan())
        w.install(Scripted(EGGS, BEEF))
        again = w.retrier()
        image = w.engine.core.generated_images[0]
        new, row = again.retry(image, shows='x')                            # a resumed build asks again: no new spend
        self.assertEqual(len(w.provider.sent), 2)
        self.assertTrue(row['reused'])
        self.assertEqual(new.sha256, image.sha256)
        self.assertEqual(len(w.repo.usage_for_build(build_id='b1')), 2)

    def test_the_retry_must_fit_the_capability_ceiling(self):
        w = World(image_plan(), ceiling='0.04')                              # the one image was all it could spend
        with self.assertRaises(M.ImageDoesNotMatch) as caught:
            w.install(Scripted(EGGS))
        (row,) = caught.exception.evidence['image_retry']
        self.assertEqual(row['status'], 'NOT_RETRIED')
        self.assertIn('ceiling', row['reason'])
        self.assertEqual(len(w.provider.sent), 1)
        self.assertNotIn('after one retry', str(caught.exception))          # it was not retried, and does not say so

    def test_a_retry_that_fails_leaves_the_first_mismatch_to_stop_the_build(self):
        w = World(image_plan())

        def collect(handle):
            raise RuntimeError('provider down')
        w.provider.collect = collect
        # the first image was generated before the patch; only the retry meets the broken provider
        with self.assertLogs('omni_prod.image_retry', level='ERROR'):
            with self.assertRaises(M.ImageDoesNotMatch) as caught:
                w.install(Scripted(EGGS))
        (row,) = caught.exception.evidence['image_retry']
        self.assertEqual(row['status'], 'NOT_RETRIED')
        self.assertIn('provider down', row['reason'])

    def test_only_what_the_customer_asked_for_is_retried(self):
        optional = World(image_plan(required=False))
        optional.install(Scripted(EGGS))                                     # the default hero: dropped, as before
        self.assertEqual(len(optional.provider.sent), 1)
        self.assertEqual(optional.engine.core.image_retry, [])
        self.assertEqual(optional.engine.core.image_match[0]['status'], 'DROPPED')

    def test_a_secondary_picture_is_retried_and_left_out_loudly_after_a_second_mismatch(self):
        w = World(image_plan(item_requirement()))
        grapes = {'matches': False, 'shows': 'עלים', 'reason': 'leaves, not grapes'}
        with self.assertLogs('omni_prod.image_retry', level='ERROR'):
            w.install(Scripted(BEEF, grapes, grapes))
        self.assertEqual([rid for rid, _ in w.provider.sent], [MAIN, ITEM, ITEM + '-retry'])
        (row,) = w.engine.core.image_retry
        self.assertEqual((row['requirement_id'], row['status'], row['second_status']), (ITEM, 'REGENERATED', 'DROPPED'))
        verdicts = {v['requirement_id']: v for v in w.engine.core.image_match}
        self.assertEqual(verdicts[MAIN]['status'], 'MATCH')
        self.assertEqual((verdicts[ITEM]['status'], verdicts[ITEM]['left_out'], verdicts[ITEM]['after_retry']),
                         ('DROPPED', True, True))
        self.assertEqual([i.requirement_id for i in w.engine.core.generated_images], [MAIN])

    def test_without_a_retrier_nothing_changes(self):
        w = World(image_plan())
        with self.assertRaises(M.ImageDoesNotMatch):
            w.install(Scripted(EGGS), retrier=None)
        self.assertEqual(len(w.provider.sent), 1)

    def test_a_malformed_vision_answer_is_not_paid_for_twice_by_the_final_verification(self):
        from omni_prod.model_gateway import ModelGatewayError, ModelJSONRejected
        w = World(image_plan())

        class ProseVision:
            def __init__(self):
                self.calls = []

            def complete_json(self, **kwargs):
                self.calls.append(kwargs)
                error = ModelGatewayError('all model routes failed: model did not return valid JSON')
                error.route_failures = (ModelJSONRejected,)
                raise error

        vision = ProseVision()
        with self.assertRaises(M.ImageDoesNotMatch):
            w.install(vision)
        self.assertEqual(len(vision.calls), 1)

    def test_a_transient_vision_error_is_asked_again_and_the_build_continues(self):
        from omni_prod.model_gateway import ModelGatewayError
        w = World(image_plan())

        class OverloadedOnce:
            def __init__(self):
                self.calls = 0

            def complete_json(self, **kwargs):
                self.calls += 1
                if self.calls == 1:
                    error = ModelGatewayError('all model routes failed: HTTP 529 overloaded')
                    error.route_failures = (RuntimeError,)
                    raise error
                return dict(BEEF)

        vision = OverloadedOnce()
        w.install(vision)
        self.assertEqual(vision.calls, 2)
        self.assertEqual(w.engine.core.image_match[0]['status'], 'MATCH')

    def test_a_mixed_failure_of_one_malformed_answer_and_one_http_error_is_asked_again(self):
        from omni_prod.model_gateway import ModelGatewayError, ModelJSONRejected
        calls = []

        class Mixed:
            def complete_json(self, **kwargs):
                calls.append(kwargs)
                error = ModelGatewayError('all model routes failed: prose from Sonnet; HTTP 529 from Gemini')
                error.route_failures = (ModelJSONRejected, RuntimeError)
                raise error

        memo = R._Memo(Mixed())
        for _ in range(2):
            with self.assertRaises(ModelGatewayError):
                memo.complete_json(task='review', system='s', user='u', images=(b'x',))
        self.assertEqual(len(calls), 2)

    def test_the_memo_key_holds_the_task_and_the_system_prompt(self):
        calls = []

        class Counting:
            def complete_json(self, **kwargs):
                calls.append(kwargs)
                return {'matches': True}

        memo = R._Memo(Counting())
        memo.complete_json(task='review', system='a', user='u', images=(b'x',))
        memo.complete_json(task='review', system='b', user='u', images=(b'x',))
        memo.complete_json(task='general', system='a', user='u', images=(b'x',))
        memo.complete_json(task='review', system='a', user='u', images=(b'x',))
        self.assertEqual(len(calls), 3)


class TheRetryIsAPlanRowNotAMigration(unittest.TestCase):
    def requirement(self, base=MAIN, rid=None, key=G.IMAGE_CAPABILITY, **extra):
        return CapabilityRequirement(rid or base + '-retry', key, 'hero/brand visual', False,
                                     constraints={'retry_of': base, **extra})

    def test_a_retry_of_a_retry_is_refused(self):
        repo = MemoryCapabilityRepository()
        repo.create_plan(build_id='b1', plan=image_plan())
        self.assertTrue(repo.add_retry_requirement(build_id='b1', requirement=self.requirement()))
        with self.assertRaisesRegex(ValueError, 'retried once'):
            repo.add_retry_requirement(build_id='b1', requirement=self.requirement(MAIN + '-retry'))

    def test_a_retry_names_an_existing_slot_of_the_same_capability(self):
        repo = MemoryCapabilityRepository()
        repo.create_plan(build_id='b1', plan=image_plan())
        for bad in (self.requirement('cap-nothing'), self.requirement(rid='cap-other'),
                    self.requirement(key='media.audio.generate')):
            with self.assertRaises(ValueError):
                repo.add_retry_requirement(build_id='b1', requirement=bad)

    def test_the_same_retry_twice_is_one_row_and_a_different_one_is_drift(self):
        repo = MemoryCapabilityRepository()
        repo.create_plan(build_id='b1', plan=image_plan())
        self.assertTrue(repo.add_retry_requirement(build_id='b1', requirement=self.requirement(prompt='a')))
        self.assertFalse(repo.add_retry_requirement(build_id='b1', requirement=self.requirement(prompt='a')))
        with self.assertRaisesRegex(ValueError, 'drift'):
            repo.add_retry_requirement(build_id='b1', requirement=self.requirement(prompt='b'))
        repo.create_plan(build_id='b1', plan=image_plan())                   # a resumed build re-creates its own plan

    def test_postgres_plan_drift_check_does_not_count_the_retry_row(self):
        plan = image_plan()
        main = plan.requirements[0]
        retry = self.requirement(prompt='again')
        stored = [(main.id, main.key, main.purpose, main.required, main.quantity, json.dumps(dict(main.constraints)),
                   json.dumps([])),
                  (retry.id, retry.key, retry.purpose, retry.required, retry.quantity, json.dumps(dict(retry.constraints)),
                   json.dumps([]))]
        PostgresCapabilityRepository(_Pool(_Cur([[], stored]))).create_plan(build_id='b1', plan=plan)   # no drift
        with self.assertRaises(ValueError):                                   # a real drift is still found
            PostgresCapabilityRepository(_Pool(_Cur([stored]))).create_plan(build_id='b1', plan=image_plan(item_requirement()))

    def test_postgres_adds_the_retry_as_one_row_of_the_existing_table(self):
        retry = self.requirement(prompt='again')
        original = (MAIN, G.IMAGE_CAPABILITY, json.dumps({'subject': 's'}))
        cur = ScriptedCursor(fetch=[original], rowcounts=[1, 1])
        added = PostgresCapabilityRepository(FakePool(cur)).add_retry_requirement(build_id='b1', requirement=retry)
        self.assertTrue(added)
        statements = [sql for sql, _ in cur.executed]
        self.assertTrue(statements[0].startswith('SELECT requirement_id, capability_key, constraints_json'))
        self.assertIn('INSERT INTO build_capability_requirements', statements[1])
        self.assertIn('ON CONFLICT (build_id, requirement_id) DO NOTHING', statements[1])
        self.assertEqual(len(statements), 2)                                  # no other table, no schema statement
        refused = ScriptedCursor(fetch=[(MAIN, G.IMAGE_CAPABILITY, json.dumps({'retry_of': 'x'}))])
        with self.assertRaisesRegex(ValueError, 'retried once'):
            PostgresCapabilityRepository(FakePool(refused)).add_retry_requirement(build_id='b1', requirement=retry)


class TheSwitchAndThePrompt(unittest.TestCase):
    def test_the_switch_is_on_or_off_and_anything_else_fails_loudly(self):
        self.assertTrue(R.image_retry_enabled({}))
        self.assertTrue(R.image_retry_enabled({'OMNI_IMAGE_RETRY': 'ON'}))
        self.assertFalse(R.image_retry_enabled({'OMNI_IMAGE_RETRY': '0'}))
        with self.assertRaisesRegex(ValueError, 'OMNI_IMAGE_RETRY'):
            R.image_retry_enabled({'OMNI_IMAGE_RETRY': 'yes'})

    def test_the_clarified_prompt_never_carries_the_vision_models_hebrew(self):
        constraints = {'prompt_en': ENGLISH + '.'}
        hebrew = R.clarified_prompt(constraints, 'hero/brand visual', 'ביצים בקערה')
        self.assertNotIn('It is not', hebrew)
        self.assertNotRegex(hebrew, '[֐-׿]')
        english = R.clarified_prompt(constraints, 'hero/brand visual', 'a bowl of eggs')
        self.assertIn('It is not: a bowl of eggs.', english)
        with self.assertRaisesRegex(ValueError, 'English description'):
            R.clarified_prompt({}, 'hero/brand visual', 'eggs')


class TheWorkerPath(unittest.TestCase):
    """worker_tasks._run_live_build_job with the real capability stage: the retry is built there, from the build's own stage."""
    def run_build(self, answers, *, plan=None):
        from unittest.mock import MagicMock
        from omni_prod import worker_tasks
        from tests.test_lens11_image_match import FOUNDER
        from tests.test_m495_worker_capabilities import FakeJobs, passing_engine, platform_for
        plan = plan or image_plan()
        provider, store, repo = ImageProvider(), MemoryStore(), MemoryCapabilityRepository()
        registry = ProviderRegistry((provider,))
        stage = DurableCapabilityBuildStage(
            repository=repo, assignments_resolver=capability_assignments_resolver(registry),
            executor=CapabilityExecutor(provider_registry=registry, repository=repo, artifact_store=store,
                                        worker_id='w1', max_polls=3))
        vision = Scripted(*answers)
        engine = passing_engine()
        built = []
        build = engine.build
        engine.build = lambda prompt: (built.append(prompt), build(prompt))[1]
        gateway = SimpleNamespace(state=SimpleNamespace(external_spend_usd=Decimal('0'), external_calls=0), events=[],
                                  bind_budget=lambda ceiling: {'effective_budget_usd': str(ceiling)},
                                  complete_json=vision.complete_json)
        jobs = FakeJobs(plan)
        jobs.request.update(prompt=REQUEST, user_id=FOUNDER)
        workspace = MagicMock()
        workspace.commit.return_value = SimpleNamespace(id='v1', artifact_key='a.zip')
        error = None
        try:
            worker_tasks._run_live_build_job(
                'b1', jobs=jobs, platform=platform_for(plan), workspace=workspace,
                components_factory=lambda: (engine, gateway),
                quality_fn=lambda **kw: SimpleNamespace(passed=True, score=100, minimum_score=80, blockers=(),
                                                        to_dict=lambda: {}),
                security_fn=lambda repo: SimpleNamespace(passed=True, findings=(), to_dict=lambda: {}),
                capability_stage=stage)
        except Exception as exc:
            error = exc
        return SimpleNamespace(final=jobs.transitions[-1], built=built, error=error, provider=provider, repo=repo,
                               vision=vision)

    def test_the_second_picture_goes_into_the_page_and_the_retry_is_in_the_build_evidence(self):
        r = self.run_build([EGGS, BEEF])
        self.assertIsNone(r.error)
        self.assertEqual(len(r.built), 1)
        self.assertEqual([rid for rid, _ in r.provider.sent], [MAIN, MAIN + '-retry'])
        caps = r.final['evidence_json']['capabilities']
        self.assertEqual([x['status'] for x in caps['image_retry']], ['REGENERATED'])
        self.assertEqual(caps['image_match'][0]['status'], 'MATCH')
        self.assertTrue(caps['image_match'][0]['after_retry'])
        self.assertEqual({u['requirement_id'] for u in caps['usage']}, {MAIN, MAIN + '-retry'})
        from tests.evidence_notice import notice
        notice('image retry', f"first {caps['image_retry'][0]['first_sha256'][:12]} -> retry "
                              f"{caps['image_retry'][0]['retry_sha256'][:12]}, ledger "
                              f"{caps['image_retry'][0]['ledger']['actual_cost_usd']} USD")

    def test_a_second_mismatch_fails_the_build_with_both_verdicts_and_the_retry_in_the_evidence(self):
        with self.assertLogs('omni_prod.image_retry', level='ERROR'):
            r = self.run_build([EGGS, EGGS])
        self.assertIsInstance(r.error, M.ImageDoesNotMatch)
        self.assertEqual(r.built, [])                                         # no code was generated
        self.assertEqual(r.final['error_code'], 'image_mismatch')
        self.assertIn('after one retry', r.final['error_message'])
        caps = r.final['evidence_json']['capabilities']
        self.assertEqual(caps['image_retry'][0]['second_status'], 'MISMATCH')
        self.assertEqual(caps['image_match'][0]['status'], 'MISMATCH')
        self.assertEqual(len(r.provider.sent), 2)
        from tests.evidence_notice import notice
        notice('image retry', f"two eggs: {r.final['error_code']}: {r.final['error_message'][:120]}")

    def test_the_switch_off_is_said_and_nothing_is_retried(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {'OMNI_IMAGE_RETRY': '0'}):
            with self.assertLogs('omni_prod.worker_tasks', level='WARNING') as logs:
                r = self.run_build([EGGS])
        self.assertIsInstance(r.error, M.ImageDoesNotMatch)
        self.assertEqual(len(r.provider.sent), 1)
        self.assertTrue(any('IMAGE_RETRY_OFF' in line for line in logs.output))


if __name__ == '__main__':
    unittest.main()
