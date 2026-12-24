"""A build that continues after an OPTIONAL picture failed must keep its finished product (the owner, 2026-12-23: every
product has a save point and can be continued).

Root cause: the first run lets a build go on without an optional picture that failed (CapabilityExecutor.execute_plan
writes FAILED and moves to the next requirement). The janitor's resume runs the same stage of the same build id again,
and execute_plan only knew one kind of FAILED row, the rate-limited one: any other raised "requirement
cap-media-image-generate cannot execute from FAILED", so the resumed build ended as failed and its product was lost.

The paths under test are the real ones: the real PredictionImageProvider behind a fake HTTP transport, the real
CapabilityExecutor and DurableCapabilityBuildStage on the memory twin of the repository, and the worker's own
_run_live_build_job, run twice for one build id. NOT proven here: the janitor's requeue itself and the PostgreSQL
repository (tests/test_crash_resume_pg.py runs those without a capability stage)."""
from __future__ import annotations

import unittest
from decimal import Decimal
from unittest.mock import patch

from omni_prod import generated_images as G
from omni_prod.capabilities import CapabilityPlan, CapabilityRequirement
from omni_prod.capability_executor import CapabilityExecutionError
from omni_prod.capability_worker import CapabilityStageBlocked
from omni_prod.model_policy import ModelPolicyViolation
from omni_prod.models import BuildStatus
from omni_prod.providers.image_provider import AmbiguousSubmission, MemorySubmissionJournal
from tests.test_image_rate_limit import MAIN, _plan, _stage, run_build
from tests.test_m5_media_provider_adapters import FakePredictionAPI

SECOND = 'cap-media-image-generate-2'


class FailingAPI(FakePredictionAPI):
    """The provider accepts the request and the picture then ends 'failed' (`posts` counts every paid request)."""

    def __init__(self):
        super().__init__(fail=True)

    @property
    def posts(self) -> int:
        return len(self.created)


def prepare(stage, plan):
    return stage.prepare(build_id='b1', project_id='p1', plan=plan, authorized_maximum_usd=Decimal('1'), now=1.0)


class TheStageContinues(unittest.TestCase):
    def test_the_first_run_goes_on_without_the_optional_picture(self):
        stage, _, _ = _stage(FailingAPI())
        evidence = prepare(stage, _plan(hero_required=False))
        self.assertEqual([r['status'] for r in evidence['requirements']], ['FAILED'])
        self.assertTrue(evidence['required_ready'])

    def test_a_resume_leaves_the_failed_optional_picture_out_and_never_pays_for_it_again(self):
        api = FailingAPI()
        stage, repo, _ = _stage(api)
        first = prepare(stage, _plan(hero_required=False))
        posts = api.posts
        again, _, _ = _stage(api, repo=repo)                    # a new worker, the same build id
        self.assertEqual(prepare(again, _plan(hero_required=False)), first)      # the same evidence, reason included
        self.assertEqual((posts, api.posts), (1, 1))

    def test_an_optional_picture_skipped_before_a_provider_was_configured_does_not_stop_the_resume(self):
        api = FailingAPI()
        stage, repo, _ = _stage(api)
        stage.assignments_resolver = lambda plan: {}            # the first worker had no image provider
        prepare(stage, _plan(hero_required=False))
        self.assertEqual(repo.requirements(build_id='b1')[0]['status'], 'SKIPPED')
        again, _, _ = _stage(api, repo=repo)
        evidence = prepare(again, _plan(hero_required=False))
        self.assertEqual([r['status'] for r in evidence['requirements']], ['SKIPPED'])
        self.assertEqual(api.posts, 0)

    def test_the_pictures_after_the_failed_one_are_still_made(self):
        good = FakePredictionAPI()
        stage, repo, _ = _stage(good)
        plan = CapabilityPlan(_plan(hero_required=False).requirements + (CapabilityRequirement(
            SECOND, G.IMAGE_CAPABILITY, 'gallery', True, constraints={'subject': 'x', 'prompt': 'A bowl.'}),), ())
        repo.create_plan(build_id='b1', plan=plan)              # the lost worker: one failed, the next not begun
        repo.transition(build_id='b1', requirement_id=MAIN, expected='PLANNED', target='FAILED',
                        verification={'failure_reason': 'FAILED: the picture could not be made'})
        evidence = prepare(stage, plan)
        self.assertEqual({r['requirement_id']: r['status'] for r in evidence['requirements']},
                         {MAIN: 'FAILED', SECOND: 'VERIFIED'})
        self.assertEqual(len(good.created), 1)

    def test_a_required_picture_that_failed_still_stops_the_resume(self):
        api = FailingAPI()
        stage, repo, _ = _stage(api)
        with self.assertRaises(CapabilityExecutionError):
            prepare(stage, _plan())
        again, _, _ = _stage(api, repo=repo)
        with self.assertRaisesRegex(CapabilityExecutionError, 'cannot execute from FAILED'):
            prepare(again, _plan())
        self.assertEqual(api.posts, 1)


class ErrorsOfTheProviderItself(unittest.TestCase):
    """An error the provider raises (not its answer "failed"): an optional picture is left out, a required one stops the build."""

    def broken(self, step, error, *, required=False, repo=None):
        api = FakePredictionAPI()
        stage, repo, _ = _stage(api, repo=repo)
        provider = stage.executor.provider_registry.get(stage.assignments_resolver(_plan())[MAIN].provider)

        def fail(*a, **k):
            raise error
        with patch.object(provider, step, fail):
            return api, repo, prepare(stage, _plan(hero_required=required))

    def test_an_optional_picture_is_left_out_and_never_asked_again(self):
        for step, error in (('submit', RuntimeError('rejected submit: HTTP 403')), ('submit', AmbiguousSubmission('may have been charged')),
                            ('submit', ConnectionResetError('lost')), ('poll', RuntimeError('incomplete')), ('collect', RuntimeError('unreadable'))):
            with self.subTest(step=step, error=type(error).__name__):
                _, repo, evidence = self.broken(step, error)
                (row,) = evidence['requirements']
                self.assertEqual((row['status'], evidence['required_ready']), ('FAILED', True))
                self.assertIn(type(error).__name__, row['verification']['failure_reason'])
                good = FakePredictionAPI()
                stage, _, _ = _stage(good, repo=repo)
                prepare(stage, _plan(hero_required=False))
                self.assertEqual(good.created, [])

    def test_a_required_picture_and_the_spend_switch_still_stop_the_build(self):
        for error, required in ((RuntimeError('rejected submit: HTTP 403'), True), (AmbiguousSubmission('may have been charged'), True),
                                (ModelPolicyViolation('external spend is off'), False)):
            with self.subTest(error=type(error).__name__), self.assertRaises(type(error)):
                self.broken('submit', error, required=required)

    def test_a_lost_workers_request_that_may_have_been_charged_does_not_stop_the_resumed_build(self):
        api, journal = FakePredictionAPI(), MemorySubmissionJournal()
        stage, repo, _ = _stage(api)
        provider = stage.executor.provider_registry.get(stage.assignments_resolver(_plan())[MAIN].provider)
        provider.journal = journal
        real = journal.begin

        class Died(BaseException):
            pass

        def begin(key, **kw):                       # the worker dies after the journal's row and before an answer
            real(key, **kw)
            raise Died
        with patch.object(journal, 'begin', begin), self.assertRaises(Died):
            prepare(stage, _plan(hero_required=False))
        self.assertEqual(repo.requirements(build_id='b1')[0]['status'], 'RUNNING')
        evidence = stage.prepare(build_id='b1', project_id='p1', plan=_plan(hero_required=False), authorized_maximum_usd=Decimal('1'), now=10_000.0)
        self.assertEqual(([r['status'] for r in evidence['requirements']], evidence['required_ready'], api.created), (['FAILED'], True, []))
        self.assertIn('AmbiguousSubmission', evidence['requirements'][0]['verification']['failure_reason'])


class EveryStatusThatWasLeftOutStaysOut(unittest.TestCase):
    def test_each_one_is_left_out_said_so_and_asks_nothing(self):
        for status in ('FAILED', 'CANCELLED', 'BLOCKED', 'SKIPPED', 'NOT_CONFIGURED'):
            with self.subTest(status=status):
                api, plan = FakePredictionAPI(), _plan(hero_required=False)
                stage, repo, _ = _stage(api)
                repo.create_plan(build_id='b1', plan=plan)
                repo.transition(build_id='b1', requirement_id=MAIN, expected='PLANNED', target=status, verification={'failure_reason': 'why'})
                before = repo.requirements(build_id='b1')
                summary = stage.executor.execute_plan(build_id='b1', project_id='p1', plan=plan, assignments=stage.assignments_resolver(plan), now=1.0)
                self.assertEqual((summary.status, summary.failed_requirements, api.created), ('PARTIAL', (MAIN,), []))
                stage.assignments_resolver = lambda plan: {}            # and where no provider is configured any more
                prepare(stage, plan)
                self.assertEqual(repo.requirements(build_id='b1'), before)

    def test_what_an_earlier_run_made_is_used_when_the_provider_is_gone(self):
        for required in (False, True):
            with self.subTest(required=required):
                stage, repo, _ = _stage(FakePredictionAPI())
                made = prepare(stage, _plan(hero_required=required))
                stage.assignments_resolver = lambda plan: {}
                self.assertEqual(prepare(stage, _plan(hero_required=required)), made)
                self.assertEqual(made['requirements'][0]['status'], 'VERIFIED')

    def test_a_required_picture_that_failed_or_was_never_made_still_stops_it(self):
        for status, words in (('FAILED', 'FAILED in an earlier run'), ('PLANNED', 'NOT_CONFIGURED')):
            with self.subTest(status=status):
                stage, repo, _ = _stage(FakePredictionAPI())
                repo.create_plan(build_id='b1', plan=_plan())
                if status != 'PLANNED':
                    repo.transition(build_id='b1', requirement_id=MAIN, expected='PLANNED', target=status)
                stage.assignments_resolver = lambda plan: {}
                with self.assertRaisesRegex(CapabilityStageBlocked, words):
                    prepare(stage, _plan())
                self.assertEqual(repo.requirements(build_id='b1')[0]['status'], 'FAILED' if status == 'FAILED' else 'NOT_CONFIGURED')


class TheResumedBuildKeepsItsProduct(unittest.TestCase):
    def test_the_workers_second_run_of_the_same_build_is_ready(self):
        api, plan = FailingAPI(), _plan(hero_required=False)
        shared = _stage(api)
        with patch('tests.test_image_rate_limit._stage', lambda _api: shared):
            first, second = run_build(api, plan=plan), run_build(api, plan=plan)
        self.assertEqual(first.final['target'], BuildStatus.READY)
        self.assertIsNone(second.error)
        self.assertEqual(second.final['target'], BuildStatus.READY)
        self.assertEqual(len(second.built), 1)
        self.assertEqual(api.posts, 1)


if __name__ == '__main__':
    unittest.main()
