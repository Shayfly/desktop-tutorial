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
from omni_prod.models import BuildStatus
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
