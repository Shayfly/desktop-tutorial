"""A hero picture whose outcome is unknown (the provider answered 503) and the customer's "try again".

The production worker job twice (tests.test_site_engine_joined.World: the model provider and the image provider's urlopen are
the only doubles; the journal wrapper is the worker's own). The retry is the second build the customer approved: it reads the
first one's save point through the worker's own claim path, so THAT picture is sent once more under a new journal row and the
earlier possible charge stays counted. The same build queued again after a lost worker buys nothing."""
from __future__ import annotations

import io
import json
import os
import unittest
import urllib.error
from decimal import Decimal
from unittest import mock

from omni_prod import build_checkpoint as BC
from omni_prod import worker_tasks as W
from tests import test_m3_preview_logic as M3
from tests import test_site_engine_joined as J
from tests.test_site_crew_code import ClaimPool

NO_BROWSER = os.environ.get('OMNI_TESTS_NO_BROWSER') == '1'
HERO = 'a wooden pier in Jaffa'


class HeroUnknown(J.Picture):
    """The provider answers the hero with 503: nothing says whether a picture was made and charged."""

    def __call__(self, req, **kw):
        if HERO in req.data.decode():
            self.bodies.append(json.loads(req.data))
            raise urllib.error.HTTPError(req.full_url, 503, 'unavailable', {}, io.BytesIO(b'{}'))
        return super().__call__(req, **kw)


class Claim(ClaimPool):
    def executemany(self, sql, rows):          # the stage evidence rows of the release policy
        self.queries.append(sql)


class OwnRow(Claim):
    """The build's own row: claimed `attempts` times, continuing no other build."""

    def __init__(self, attempts=0):
        super().__init__(None)
        self.row = (attempts, None, None, None)


def heroes(transport) -> int:
    return sum(HERO in json.dumps(b) for b in transport.bodies)


@unittest.skipIf(NO_BROWSER, 'NOT_RUN: OMNI_TESTS_NO_BROWSER=1')
class TheUnknownHero(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not J.F.CHROMIUM:
            raise unittest.SkipTest('chromium is not installed')
        unittest.enterModuleContext(mock.patch.dict(os.environ, J.F.NO_WAY_OUT))
        _, _, cls.prompt = J.approved()

    def job(self, world, build_id, pool):
        saved = []

        def run(harness):
            return W._run_live_build_job(build_id, jobs=harness.jobs, platform=harness.platform, workspace=harness.workspace,
                                         components_factory=harness.factory, quality_fn=lambda **kw: harness.quality,
                                         security_fn=lambda repo: harness.security, preflight=harness.preflight, attempt_pool=pool)

        def keep(_pool, _build, _epoch, record):
            saved.append(record)
            return record
        with mock.patch.object(M3.BuildHarness, 'run', run), mock.patch.object(BC, 'write_record', keep), \
                mock.patch.object(W, '_persist_build_attempts', lambda *a, **k: None), \
                mock.patch.object(BC, 'completed_paid_calls', return_value={'count': 0, 'calls': []}), \
                mock.patch.object(BC, 'recorded_spend', return_value=dict.fromkeys(
                    ('external_calls', 'metered_usd', 'unanswered_authorized_usd', 'calls', 'unknown_calls'), 0)):
            h, engine, outcome, raised = world.build(self.prompt)
        self.art = getattr(getattr(engine, 'core', engine), 'site_art', None)
        return h, outcome, raised, saved

    def first(self):
        world = J.World()
        world.transport = HeroUnknown()
        h, outcome, raised, saved = self.job(world, 'bld_1', OwnRow())
        self.assertNotEqual(outcome, 'ready')
        self.assertEqual(heroes(world.transport), 1, 'an unknown outcome is not sent twice by one build')
        self.assertEqual([r['stage'] for r in saved], ['pictures'], (h.final.get('error_text'), raised))
        return world, saved[-1], len(world.transport.bodies) - 1

    def test_the_customers_retry_asks_that_picture_again_and_reuses_what_arrived(self):
        world, record, arrived = self.first()
        world.transport, J.Model.log = J.Picture(), []
        h, outcome, raised, _ = self.job(world, 'bld_2', Claim(record, source='bld_1'))
        self.assertIsNone(raised)
        self.assertEqual(outcome, 'ready', h.final.get('error_text'))
        self.assertEqual(heroes(world.transport), 1)
        self.assertEqual(len(world.transport.bodies), len(J.plan()) - arrived, 'what arrived is read back, not bought again')
        cost = self.art['cost']
        self.assertEqual(Decimal(cost['build_upper_bound_usd']) - Decimal(cost['quoted_usd']), Decimal('0.0504'),     # one 2K picture
                                'the earlier possible charge is counted: ' + str(cost))

    def test_the_same_build_queued_again_after_a_lost_worker_never_buys_the_unknown_picture(self):
        world, _, _ = self.first()
        world.transport, J.Model.log = J.Picture(), []
        h, outcome, _, _ = self.job(world, 'bld_1', OwnRow(attempts=1))
        self.assertNotEqual(outcome, 'ready')
        self.assertEqual(heroes(world.transport), 0, h.final.get('error_text'))


if __name__ == '__main__':
    unittest.main()
