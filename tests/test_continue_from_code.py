"""A game whose worker was lost right after its code was written continues from the save point 'code'.

The worker's own job, the real engine, the real checkpoint writer and loader, scripted model and picture answers (no network, no money). No plan drives
a game (worker_tasks.plan_recorder_arguments), so the engine here has no plan either: the game itself is what makes it write 'code'. A site writes it
only when a plan drives it (tests/test_plan_drives_build_pg.py). Mutations: tests/negative_controls/continue_from_code.json."""
import unittest
from unittest import mock

from omni_prod import game_studio_art as GA
from omni_prod.autonomous_core import AutonomousProductEngine
from omni_prod.game_free import assemble, builder as B
from tests import test_game_free_picture_returns as P
from tests import test_game_free_sprites as F

SAME, NEWER = 'c' * 40, 'd' * 40


class AGameContinuesFromItsCode(unittest.TestCase):
    def setUp(self):
        self.worker = P.TheWorkerDied()

    def lost(self, first=P.V1, source='bld_src'):
        """The first worker's save point, taken after the code was written and before any check of it."""
        self.worker.job(P.Model([P.CLEAN], first=first), P.OFF, record_at='code', source=source)
        self.assertEqual((self.worker.saved[1]['stage'], self.worker.saved[1]['resumable']), ('code', True))
        return self.worker.saved

    def go_on(self, saved, repairs=(), **kw):
        model = P.Model([], repairs, first=AssertionError('the game was already written and paid for'))
        done = self.worker.job(model, P.OFF, resume=saved, **kw)
        return model, done

    def delivered(self, done):
        return done.workspace.commit.call_args.kwargs['repository']

    def test_the_code_is_kept_before_the_first_check_of_it(self):
        stages, real = [], AutonomousProductEngine._checkpoint

        def kept(engine, stage, payload):
            stages.append((stage, len(self.worker.play.played)))
            return real(engine, stage, payload)
        with mock.patch.object(AutonomousProductEngine, '_checkpoint', kept):
            self.lost()
        self.assertIsNone(self.worker.engine.task_hook)
        self.assertEqual(stages, [('spec', 0), ('code', 0), ('round', 1), ('finished', 1)])

    def test_a_game_that_fails_its_first_check_is_repaired_from_the_stored_code(self):
        for road in ({}, {'epoch': 1}, {'commit': NEWER}):       # the customer's "try again", the janitor's recovery of the same build, a deploy in between
            with self.subTest(**road):
                model, done = self.go_on(self.lost(source='bld_1' if road.get('epoch') else 'bld_src'), [P.V2], play=P.Play(fails=(1,)), **road)
                self.assertEqual((self.worker.outcome, self.worker.play.played, len(model.repair_calls)), ('ready', [1, 2], 1), done.final.get('error_message'))
                self.assertIn('// version 1', model.repair_calls[0]['current_code'])
                self.assertIn('// version 2', self.delivered(done)['game.js'])

    def test_a_game_that_passes_asks_the_model_nothing(self):
        model, done = self.go_on(self.lost())
        self.assertEqual((self.worker.outcome, self.worker.play.played, model.repair_calls), ('ready', [1], []), done.final.get('error_message'))

    def test_newer_code_gives_it_the_kit_of_today_and_pays_for_no_repair(self):
        saved = self.lost()
        with mock.patch.object(assemble, 'STUDIO', assemble.STUDIO + '\n// the kit of today'):
            model, done = self.go_on(saved, commit=NEWER)
        self.assertEqual((self.worker.outcome, self.worker.play.played, model.repair_calls), ('ready', [1], []), done.final.get('error_message'))
        self.assertIn('// the kit of today', self.delivered(done)['index.html'])

    def test_the_page_made_again_goes_through_the_platforms_own_page_changes(self):
        saved = self.lost()

        def platform(repo):
            return {**repo, 'index.html': repo['index.html'] + '<!-- the platform -->'}
        with mock.patch.object(assemble, 'STUDIO', assemble.STUDIO + '\n// the kit of today'), \
                mock.patch.object(AutonomousProductEngine, 'repository_transform', staticmethod(platform), create=True):
            _, done = self.go_on(saved, commit=NEWER)
        self.assertIn('<!-- the platform -->', self.delivered(done)['index.html'], done.final.get('error_message'))

    def test_a_passed_round_that_newer_code_refuses_and_cannot_read_back_ends_failed_too(self):
        self.worker.job(P.Model([P.CLEAN]), P.OFF, record_at='round')
        self.assertTrue(self.worker.saved[1]['report_passed'])
        with mock.patch.object(B, 'restore_state', side_effect=ValueError('.omni/design.json is not readable')):
            model, done = self.go_on(self.worker.saved, commit=NEWER, play=P.Play(fails=(1,)))
        self.assertEqual((self.worker.outcome, done.final['evidence_json']['repair_stop_reason'], model.repair_calls), ('failed', 'resumed_not_repairable', []))

    def test_a_version_that_cannot_be_read_back_ends_failed_and_says_why(self):
        saved = self.lost()
        with mock.patch.object(B, 'restore_state', side_effect=ValueError('.omni/design.json is not readable')):
            model, done = self.go_on(saved, play=P.Play(fails=(1,)))
        self.assertEqual((self.worker.outcome, done.final['error_code'], done.final['evidence_json']['repair_stop_reason'], model.repair_calls),
                         ('failed', 'verification_failed', 'resumed_not_repairable', []))

    def test_the_pictures_it_paid_for_are_not_bought_again(self):
        store, journal, google = F.MemoryArtifactStore(), F.Durable(), F.Transport()
        real = B.free_game_engine

        def with_pictures(*a, **kw):
            plan = GA.ArtPlan(F.provider(google, journal=journal, store=store), lambda x: x)
            return real(*a, **{**kw, 'art_plan': plan, 'picture_build_id': 'bld_src'})
        with mock.patch.object(B, 'free_game_engine', with_pictures):
            saved = self.lost(F.answer(F.GAME + '\n// version 1'))
            bought = len(google.calls)
            self.assertGreater(bought, 0)
            keys = set(journal.keys_with_prefix('b'))
            model, done = self.go_on(saved, [F.answer(F.GAME + '\n// version 2')], play=P.Play(fails=(1,)))
        self.assertEqual((self.worker.outcome, len(self.worker.play.played), len(model.repair_calls)), ('ready', 2, 1), done.final.get('error_message'))
        self.assertEqual((len(google.calls), set(journal.keys_with_prefix('b'))), (bought, keys))
        self.assertTrue([p for p in self.delivered(done) if p.startswith('assets/148ai-sprite-')])


if __name__ == '__main__':
    unittest.main()
