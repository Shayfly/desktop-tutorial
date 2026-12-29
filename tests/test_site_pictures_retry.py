"""A must picture (the hero, the logo) that fails: the customer is offered "try again", and trying again pays for nothing twice.

The record it leaves (build_checkpoint.PICTURES_STAGE) is read by the real functions of the retry road: what the build screen and
the chat offer, what the server accepts as the build to continue, and what the worker does with it. The pictures themselves are
read back in tests/test_site_engine_joined.py::TheRetryKeepsWhatWasBought. No network, no database, no paid call.
"""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest import mock

from omni_prod import build_announcement as BA
from omni_prod import build_checkpoint as BC
from omni_prod.job_repository import PostgresBuildRepository

PICTURES = {'version': BC.CHECKPOINT_VERSION, 'stage': BC.PICTURES_STAGE, 'picture_build_id': 'bld_first', 'resumable': False}
FAILED = {'checkpoint': PICTURES}


def writer(**over):
    return BC.CheckpointWriter(pool=None, build_id='bld_second', epoch=0, store=None, zip_repo=None, contract_fingerprint='f' * 64,
                               prompt='p', engine=SimpleNamespace(), round_snapshots=[], picture_build_id='bld_first',
                               why_not='the content route keeps its document in memory', **over)


class TheOffer(unittest.TestCase):
    def test_a_build_that_stopped_on_its_picture_can_be_tried_again_and_keeps_what_it_bought(self):
        self.assertEqual(BC.continue_from(FAILED, build_id='bld_first', status='failed', error_code='capability_gate_failed'), 'bld_first')
        self.assertTrue(BC.keeps_pictures(FAILED))
        self.assertFalse(BC.keeps_pictures({}))
        self.assertIsNone(BC.continue_from({}, build_id='bld_first', status='failed', error_code='capability_gate_failed'))

    def test_a_second_failure_that_wrote_nothing_still_offers_the_first_builds_pictures(self):
        evidence = {'resume_from': {'build_id': 'bld_first', 'checkpoint': PICTURES}}
        self.assertEqual(BC.continue_from(evidence, build_id='bld_second', status='failed', error_code='capability_gate_failed'), 'bld_first')
        self.assertTrue(BC.keeps_pictures(evidence))

    def test_the_chat_says_it_will_not_be_paid_again(self):
        msg = BA.message_for(build_id='bld_first', error_code='capability_gate_failed', billing='released', lang='he',
                             resume_available=True, resume_from_build_id='bld_first', keeps_pictures=True)
        self.assertIn('בניסיון חוזר לא ישולם עליו שוב', msg['content'])
        self.assertEqual(msg['interpretation']['actions'], [{'type': 'retry_build', 'build_id': 'bld_first',
                                                             'resume_from_build_id': 'bld_first'}])
        plain = BA.message_for(build_id='b', error_code='capability_gate_failed', billing='released', lang='he', resume_available=True)
        self.assertNotIn('לא ישולם עליו שוב', plain['content'])


class TheRecord(unittest.TestCase):
    def write(self, checkpoints):
        stored = []
        with mock.patch.object(BC, 'write_record', lambda pool, build, epoch, record: stored.append(record) or record), \
                mock.patch.object(BC, 'completed_paid_calls', lambda pool, build: {'count': 2}):
            checkpoints(BC.PICTURES_STAGE, {})
        return stored

    def test_it_is_written_under_the_first_builds_pictures_also_on_a_route_that_cannot_resume(self):
        stored = self.write(writer())
        self.assertEqual([(r['stage'], r['picture_build_id']) for r in stored], [('pictures', 'bld_first')])
        self.assertTrue(BC.pictures_only(stored[0]))

    def test_it_never_replaces_a_save_point_a_build_can_go_on_from(self):
        checkpoints = writer()
        checkpoints.last = {'stage': 'spec'}
        self.assertEqual(self.write(checkpoints), [])


class TheNextBuild(unittest.TestCase):
    def test_the_server_accepts_it_as_the_build_to_try_again(self):
        row = ('contract', 'fp', 'failed', PICTURES, 'capability_gate_failed')
        cur = SimpleNamespace(execute=lambda *a: None, fetchone=lambda: row)
        found = PostgresBuildRepository.resume_checkpoint(None, cur, build_id='bld_first', user_id='u', internal_project_id='i',
                                                          public_project_id='p', build_contract_id='contract',
                                                          contract_fingerprint='fp')
        self.assertEqual(found, PICTURES)

    def test_the_worker_builds_anew_under_the_first_builds_picture_keys(self):
        given = {'build_id': 'bld_first', 'checkpoint': PICTURES}
        claim = {'epoch': 0, 'checkpoint': PICTURES, 'picture_build_id': BC.picture_build(given, 'bld_second'),
                 'recovery': {'decision': 'resume', 'recovery_attempt': 0, 'manual': True}}
        self.assertEqual(claim['picture_build_id'], 'bld_first')
        self.assertIsNone(BC.resume_record(claim))

    def test_a_lost_worker_is_never_requeued_on_it(self):
        self.assertFalse(BC.usable(PICTURES)[0])
        with self.assertRaises(BC.CheckpointUnusable):
            BC.resume_record({'epoch': 1, 'checkpoint': PICTURES, 'recovery': {'decision': 'resume', 'recovery_attempt': 1}})


if __name__ == '__main__':
    unittest.main()
