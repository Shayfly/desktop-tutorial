"""A 429 from the image provider must not end a build (production 2026-12-02: "worker_exception: ProviderRateLimited:
replicate rate limited submit" stopped the owner's build before any test, with $9.92 of credit on the account).

Root cause, in two places:
  1. PredictionImageProvider.submit raised ProviderRateLimited on the first 429; nothing asked again.
  2. ProviderRateLimited is a RuntimeError, not a CapabilityExecutionError: CapabilityExecutor.execute_plan only handles
     the latter, so it escaped the stage (even for an optional image) and the worker's catch-all wrote worker_exception.

The paths under test are the real ones: the real PredictionImageProvider (its journal, idempotency key, kill switches)
behind a fake HTTP transport that answers 429 then 200, or 429 every time; the real CapabilityExecutor and
DurableCapabilityBuildStage on the memory twin of the repository; and the worker's own _run_live_build_job. The only
stand-ins are the transport (no network) and the sleep (recorded, not slept). What this does NOT prove: how Replicate
answers a real 429 (the Retry-After header it sends, how long its window is)."""
from __future__ import annotations

import logging
import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock

from omni_prod import generated_images as G
from omni_prod.capabilities import CapabilityPlan, CapabilityRequirement
from omni_prod.capability_executor import CapabilityExecutor
from omni_prod.capability_repository import MemoryCapabilityRepository
from omni_prod.capability_worker import DurableCapabilityBuildStage
from omni_prod.models import BuildStatus
from omni_prod.provider_registry import ProviderRegistry
from omni_prod.providers.image_provider import (
    MemorySubmissionJournal, PredictionImageProvider, ProviderRateLimited, capability_assignments_resolver)
from tests.test_lens11_image_match import PROMPT, REQUEST, SUBJECT, FOUNDER, Vision
from tests.test_m495_capability_executor import MemoryStore
from tests.test_m495_worker_capabilities import FakeJobs, passing_engine, platform_for
from tests.test_m5_media_provider_adapters import ENV, REQ, FakePredictionAPI, _fetcher, _provider, _Resp

MAIN = 'cap-media-image-generate'
ICON = 'cap-media-image-generate-icon'


class RateLimitedAPI(FakePredictionAPI):
    """The submit endpoint answers each POST from `script` (a Retry-After value, or None for a 429 with no header), then
    behaves as the normal prediction API; `always` keeps answering 429 for ever. `posts` counts every submit."""

    def __init__(self, script=(), *, always=False, retry_after=None):
        super().__init__()
        self.script, self.always, self.retry_after, self.posts = list(script), always, retry_after, 0

    def __call__(self, req, timeout):
        if req.full_url.endswith('/predictions') and req.get_method() == 'POST':
            self.posts += 1
            if self.always or self.script:
                value = self.retry_after if self.always else self.script.pop(0)
                headers = {} if value is None else {'Retry-After': str(value)}
                return _Resp({'detail': 'Request was throttled.'}, status=429, headers=headers)
        return super().__call__(req, timeout)


class TheSubmitRetries(unittest.TestCase):
    def test_a_429_then_a_200_is_one_image_after_the_wait_the_provider_asked_for(self):
        api, sleeps = RateLimitedAPI([2]), []
        provider = _provider(api, sleeps=sleeps)
        handle = provider.submit(REQ, idempotency_key='cap_retry')
        self.assertEqual(handle.provider_task_id, 'pred_1')
        self.assertEqual(api.posts, 2)                      # asked twice ...
        self.assertEqual(len(api.created), 1)               # ... one prediction made (one image paid for)
        self.assertEqual(sleeps, [2.0])                     # Retry-After honoured

    def test_without_retry_after_the_wait_doubles(self):
        api, sleeps = RateLimitedAPI([None, None, None]), []
        handle = _provider(api, sleeps=sleeps).submit(REQ, idempotency_key='cap_backoff')
        self.assertEqual(handle.provider_task_id, 'pred_1')
        self.assertEqual(api.posts, 4)
        self.assertEqual(sleeps, [2.0, 4.0, 8.0])

    def test_every_attempt_is_logged(self):
        api = RateLimitedAPI([3, None])
        with self.assertLogs('omni_prod.providers.image_provider', level='WARNING') as logs:
            _provider(api, sleeps=[]).submit(REQ, idempotency_key='cap_log')
        lines = [line for line in logs.output if 'IMAGE_PROVIDER_RATE_LIMITED ' in line]
        self.assertEqual(len(lines), 2)
        self.assertIn('attempt=1/4', lines[0])
        self.assertIn('retry_after=3', lines[0])
        self.assertIn('attempt=2/4', lines[1])

    def test_a_limit_that_never_lifts_gives_up_after_four_tries_within_the_budget(self):
        api, sleeps = RateLimitedAPI(always=True), []
        journal = MemorySubmissionJournal()
        provider = _provider(api, sleeps=sleeps, journal=journal)
        with self.assertLogs('omni_prod.providers.image_provider', level='ERROR') as logs:
            with self.assertRaises(ProviderRateLimited) as caught:
                provider.submit(REQ, idempotency_key='cap_always')
        self.assertEqual(api.posts, 4)                      # bounded: 4 tries, never more
        self.assertEqual(sleeps, [2.0, 4.0, 8.0])
        self.assertLessEqual(sum(sleeps), 60.0)
        self.assertEqual(api.created, [])                   # nothing created, nothing paid
        self.assertIn('rate limited submit', str(caught.exception))
        self.assertTrue(any('IMAGE_PROVIDER_RATE_LIMITED_GIVING_UP' in line for line in logs.output))
        # the journal was cleared: a later submit of the same key is not an "ambiguous" one
        self.assertEqual(_provider(RateLimitedAPI(), journal=journal).submit(
            REQ, idempotency_key='cap_always').provider_task_id, 'pred_1')

    def test_a_retry_after_longer_than_the_budget_is_not_waited_for(self):
        api, sleeps = RateLimitedAPI(always=True, retry_after=120), []
        with self.assertRaises(ProviderRateLimited) as caught:
            _provider(api, sleeps=sleeps).submit(REQ, idempotency_key='cap_long')
        self.assertEqual((api.posts, sleeps), (1, []))
        self.assertEqual(caught.exception.retry_after_seconds, 120)

    def test_the_total_wait_never_passes_sixty_seconds_whatever_retry_after_says(self):
        api, sleeps = RateLimitedAPI(always=True, retry_after=25), []
        with self.assertRaises(ProviderRateLimited):
            _provider(api, sleeps=sleeps).submit(REQ, idempotency_key='cap_budget')
        self.assertEqual(sleeps, [25.0, 25.0])              # a third wait of 25 would make 75
        self.assertLessEqual(sum(sleeps), 60.0)

    def test_another_client_error_is_not_retried(self):
        class Forbidden(RateLimitedAPI):
            def __call__(self, req, timeout):
                if req.full_url.endswith('/predictions') and req.get_method() == 'POST':
                    self.posts += 1
                    return _Resp({'detail': 'no'}, status=403)
                return super().__call__(req, timeout)
        api = Forbidden()
        with self.assertRaisesRegex(RuntimeError, 'rejected submit: HTTP 403'):
            _provider(api, sleeps=[]).submit(REQ, idempotency_key='cap_403')
        self.assertEqual(api.posts, 1)

    def test_a_setting_that_makes_no_sense_raises(self):
        for bad in ({'rate_limit_attempts': 0}, {'rate_limit_budget_seconds': -1}, {'rate_limit_backoff_seconds': 0}):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    PredictionImageProvider(config=_provider().config, resolve_reference=lambda r: 'k',
                                            journal=MemorySubmissionJournal(), spend_env=ENV, **bad)


def _stage(api, *, repo=None):
    provider = _provider(api, sleeps=[])
    repo = repo or MemoryCapabilityRepository()
    registry = ProviderRegistry((provider,))
    store = MemoryStore()
    executor = CapabilityExecutor(provider_registry=registry, repository=repo, artifact_store=store, worker_id='w1',
                                  max_polls=3)
    return DurableCapabilityBuildStage(repository=repo, executor=executor,
                                       assignments_resolver=capability_assignments_resolver(registry)), repo, store


def _plan(*, hero_required=True, icon=False):
    reqs = [CapabilityRequirement(MAIN, G.IMAGE_CAPABILITY, 'hero/brand visual', hero_required,
                                  constraints={'subject': SUBJECT, 'prompt': PROMPT, 'aspect_ratio': '16:9'})]
    if icon:
        reqs.append(CapabilityRequirement(ICON, G.IMAGE_CAPABILITY, 'product icon', True,
                                          constraints={'subject': 'סמל', 'prompt': 'A simple icon.'}))
    return CapabilityPlan(tuple(reqs), ())


class TheStageDoesNotCrash(unittest.TestCase):
    def prepare(self, stage, plan):
        return stage.prepare(build_id='b1', project_id='p1', plan=plan, authorized_maximum_usd=Decimal('1'), now=1.0)

    def test_a_429_then_a_200_makes_the_image_as_if_nothing_happened(self):
        stage, repo, _ = _stage(RateLimitedAPI([1]))
        evidence = self.prepare(stage, _plan())
        self.assertEqual(evidence['status'], 'READY_FOR_BUILD')
        self.assertEqual([r['status'] for r in evidence['requirements']], ['VERIFIED'])

    def test_an_optional_hero_that_stays_limited_is_left_out_and_the_stage_goes_on(self):
        stage, repo, _ = _stage(RateLimitedAPI(always=True))
        evidence = self.prepare(stage, _plan(hero_required=False))       # the default hero nobody asked for
        (row,) = evidence['requirements']
        self.assertEqual(row['status'], 'FAILED')
        self.assertEqual(row['verification']['degraded'], 'provider_rate_limited')
        self.assertEqual(evidence['status'], 'PARTIAL')
        self.assertTrue(evidence['required_ready'])
        self.assertEqual(repo.usage_for_build(build_id='b1'), [])        # nothing was paid

    def test_a_required_picture_that_stays_limited_is_reported_not_a_crash(self):
        stage, _, _ = _stage(RateLimitedAPI(always=True))
        evidence = self.prepare(stage, _plan(icon=True))                 # raised ProviderRateLimited before
        self.assertEqual({r['requirement_id']: r['status'] for r in evidence['requirements']},
                         {MAIN: 'FAILED', ICON: 'FAILED'})
        self.assertTrue(evidence['required_ready'])
        rows = G.rate_limited_rows(_plan(icon=True), evidence)
        self.assertEqual({r['requirement_id'] for r in rows}, {MAIN, ICON})
        by_id = {r['requirement_id']: r for r in rows}
        self.assertTrue(by_id[MAIN]['left_out'])                         # the customer is told (app.js leftOutImageLines)
        self.assertEqual(by_id[MAIN]['subject'], SUBJECT)
        self.assertEqual(by_id[ICON]['picture'], 'logo')
        self.assertEqual(by_id[MAIN]['named_by'], 'rate_limit')          # kept out of the checkpoint's vision replay

    def test_an_optional_picture_is_in_the_evidence_but_not_told_to_the_customer(self):
        stage, _, _ = _stage(RateLimitedAPI(always=True))
        plan = _plan(hero_required=False)
        (row,) = G.rate_limited_rows(plan, self.prepare(stage, plan))
        self.assertFalse(row['required'])
        self.assertNotIn('left_out', row)

    def test_the_degraded_image_is_not_asked_again_on_a_resumed_build(self):
        api = RateLimitedAPI(always=True)
        stage, repo, store = _stage(api)
        self.prepare(stage, _plan())
        posts = api.posts
        again, _, _ = _stage(api, repo=repo)
        evidence = self.prepare_again(again, _plan())
        self.assertEqual(api.posts, posts)
        self.assertTrue(evidence['required_ready'])

    def prepare_again(self, stage, plan):
        rows = stage.repository.requirements(build_id='b1')
        summary = stage.executor.execute_plan(
            build_id='b1', project_id='p1', plan=plan, now=2.0,
            assignments=stage.assignments_resolver(plan))
        self.assertEqual(summary.degraded_requirements, (MAIN,))
        self.assertEqual(rows[0]['status'], 'FAILED')
        return stage._snapshot('b1')

    def test_finalize_native_keeps_the_build_ready_without_the_image(self):
        stage, _, _ = _stage(RateLimitedAPI(always=True))
        plan = CapabilityPlan(_plan().requirements + (CapabilityRequirement('cap-plan', 'software.plan', 'plan', True),), ())
        self.prepare(stage, plan)
        final = stage.finalize_native(build_id='b1', plan=plan, core_ready=True)
        self.assertTrue(final['required_ready'])
        self.assertEqual(final['status'], 'VERIFIED')

    def test_a_failure_that_is_not_a_rate_limit_still_blocks_a_required_image(self):
        class Forbidden(RateLimitedAPI):
            def __call__(self, req, timeout):
                if req.full_url.endswith('/predictions') and req.get_method() == 'POST':
                    return _Resp({'detail': 'no'}, status=403)
                return super().__call__(req, timeout)
        stage, _, _ = _stage(Forbidden())
        from omni_prod.capability_worker import CapabilityStageBlocked
        from omni_prod.capability_executor import CapabilityExecutionError
        with self.assertRaises((CapabilityStageBlocked, CapabilityExecutionError, RuntimeError)):
            self.prepare(stage, _plan())


def run_build(api, *, plan):
    """The worker's own _run_live_build_job with the real stage; the vision gateway must never be asked."""
    from omni_prod import worker_tasks
    stage, repo, store = _stage(api)
    stage.executor.artifact_store = store
    engine = passing_engine()
    built = []
    build = engine.build
    engine.build = lambda prompt: (built.append(prompt), build(prompt))[1]
    vision = Vision(AssertionError('no picture exists: the vision model must not be asked'))
    gateway = SimpleNamespace(state=SimpleNamespace(external_spend_usd=Decimal('0'), external_calls=0), events=[],
                              bind_budget=lambda ceiling: {'effective_budget_usd': str(ceiling)},
                              complete_json=vision.complete_json)
    jobs = FakeJobs(plan)
    jobs.request['prompt'] = REQUEST
    jobs.request['user_id'] = FOUNDER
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
    return SimpleNamespace(jobs=jobs, final=jobs.transitions[-1], built=built, error=error, vision=vision)


class TheBuildDoesNotCrash(unittest.TestCase):
    def test_the_owners_build_with_a_provider_that_stays_limited_is_built_without_the_picture(self):
        r = run_build(RateLimitedAPI(always=True), plan=_plan())
        self.assertIsNone(r.error)                                       # was ProviderRateLimited -> worker_exception
        self.assertEqual(r.final['target'], BuildStatus.READY)
        self.assertNotEqual(r.final.get('error_code'), 'worker_exception')
        self.assertEqual(len(r.built), 1)                                # the page was built ...
        self.assertNotIn('148ai-asset://image/', r.built[0])             # ... with its own non-image hero
        self.assertEqual(r.vision.calls, [])
        caps = r.final['evidence_json']['capabilities']
        self.assertTrue(caps['required_ready'])
        (row,) = caps['image_match']
        self.assertEqual((row['status'], row['why'], row['left_out'], row['subject']),
                         ('DROPPED', 'provider_rate_limited', True, SUBJECT))      # said to the customer
        from tests.evidence_notice import notice
        notice('image 429', f"always 429: {r.final['target'].value}, image_match {row['status']}/{row['why']}")


if __name__ == '__main__':
    unittest.main()
