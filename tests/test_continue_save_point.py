"""The save point, part 1 (the owner 2026-12-23: every build has a save point and can be continued from it).

What a continued build does with the checkpoint of the build it continues: real AutonomousProductEngine, real checkpoint
writer and loader, scripted HTTP answers only (tests/test_crash_resume.py says how). Mutations: tests/negative_controls/crash_resume.json."""
from __future__ import annotations

import dataclasses
import json
import shutil
import subprocess
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest import mock

from omni_prod import build_checkpoint as C
from omni_prod.autonomous_core import AcceptanceFailure, ExecutionReport
from tests import test_crash_resume as T


def ran_out_of_rounds(rounds=2):
    """A build that ended FAILED after its repair rounds, and its last checkpoint."""
    saved = []
    e, _ = T.engine(T.Model(), hook=lambda stage, payload: saved.append((stage, payload)))
    e.max_repair_rounds = rounds
    result = e.build('a reading list')
    return result, saved


class ContinuingAFailedBuildRepairsIt(unittest.TestCase):
    def setUp(self):
        self.failed, self.saved = ran_out_of_rounds()
        self.assertEqual((self.failed.status, self.failed.stop_reason, self.saved[-1][0]), ('failed', 'max_repair_rounds', 'finished'))

    def resume(self, **kw):
        return dataclasses.replace(T.stored(*self.saved[-1]), **kw)

    def test_new_rounds_start_from_the_best_version_and_nothing_before_it_is_asked_again(self):
        model, written = T.Model(), []
        e, _ = T.engine(model, hook=lambda stage, payload: written.append((stage, payload['loop']['rounds'], payload['repository'])))
        result = e.build('a reading list', resume=self.resume(fresh_rounds=True))
        self.assertEqual((result.status, result.stop_reason), ('ready', 'passed'))
        self.assertEqual(set(model.calls), {'repair'})
        self.assertEqual(written[0], ('round', 0, self.failed.repository))         # its own save point, before the first repair

    def test_the_rounds_are_the_builds_own_cap_never_more(self):
        model = T.Model()
        e, _ = T.engine(model)
        e.max_repair_rounds = 2
        result = e.build('a reading list', resume=self.resume(fresh_rounds=True))
        self.assertEqual((result.status, result.repair_rounds, result.stop_reason, model.count()), ('failed', 2, 'max_repair_rounds', {'repair': 2}))

    def test_a_recovery_of_the_same_build_is_given_no_new_rounds(self):
        model = T.Model()
        e, _ = T.engine(model)
        result = e.build('a reading list', resume=self.resume())
        self.assertEqual((result.status, model.calls), ('failed', []))

    def test_a_check_that_did_not_run_is_run_again_before_anything_is_repaired(self):
        saved = []

        class Broken(T.Checks):
            def execute(self, *, repository, spec):
                return ExecutionReport(False, (AcceptanceFailure('BEHAVIOR_UNVERIFIED', 'no browser', ''),), '', 1)

        e, _ = T.engine(T.Model(), hook=lambda *a: saved.append(a), checks=Broken())
        e.max_repair_rounds = 0
        e.build('a reading list')

        class Works(T.Checks):
            def execute(self, *, repository, spec):
                return ExecutionReport(True, (), 'ok', 1)

        model = T.Model()
        e, _ = T.engine(model, checks=Works())
        result = e.build('a reading list', resume=dataclasses.replace(T.stored(*saved[-1]), fresh_rounds=True))
        self.assertEqual((result.status, model.calls), ('ready', []))

    def stopped_between_repairs(self, checks, **kw):
        """A build that was stopped in its repairs (a 'round' save point with a failure), continued with these checks."""
        saved = []
        e, _ = T.engine(T.Model(), hook=lambda *a: saved.append(a))
        e.build('a reading list')
        point = [s for s in saved if s[0] == 'round' and not s[1]['loop']['report']['passed']][0]
        self.assertFalse(point[1]['loop']['report']['passed'])
        model = T.Model()
        e, _ = T.engine(model, checks=checks)
        result = e.build('a reading list', resume=dataclasses.replace(T.stored(*point), verify_again=True, **kw))
        self.first_repair = repr(e.trace[len(point[1]['loop']['trace']):][:1])
        return result, model, point[1]['repository']

    def test_a_stopped_build_that_other_code_continues_is_checked_before_a_repair_is_paid_for(self):
        class Works(T.Checks):
            def execute(self, *, repository, spec):
                return ExecutionReport(True, (), 'ok', 1)

        result, model, kept = self.stopped_between_repairs(Works())
        self.assertEqual((result.status, result.stop_reason, model.calls), ('ready', 'passed', []))
        self.assertEqual(result.repository, kept)

    def test_a_stopped_build_that_still_fails_is_repaired_for_what_it_fails_now(self):
        result, model, _ = self.stopped_between_repairs(T.Checks())
        self.assertEqual((result.status, set(model.calls)), ('ready', {'repair'}))

    def test_a_new_fault_under_the_same_id_is_the_one_repaired(self):
        class OtherWords(T.Checks):
            ran = 0

            def execute(self, *, repository, spec):
                report = super().execute(repository=repository, spec=spec)
                OtherWords.ran += 1
                if OtherWords.ran == 1 and not report.passed:
                    return ExecutionReport(False, tuple(AcceptanceFailure(f.acceptance_id, 'THE FAULT OF TODAY', '') for f in report.failures), '', 1)
                return report

        saved, told = [], []
        e, _ = T.engine(T.Model(), hook=lambda *a: saved.append(a))
        e.build('a reading list')
        point = [s for s in saved if s[0] == 'round' and not s[1]['loop']['report']['passed']][0]
        e, _ = T.engine(T.Model(), checks=OtherWords())
        real = e.repairer.repair

        def heard(*a, **kw):
            told.append(repr((a, kw)))
            return real(*a, **kw)

        e.repairer.repair = heard
        e.build('a reading list', resume=dataclasses.replace(T.stored(*point), verify_again=True))
        self.assertIn('THE FAULT OF TODAY', told[0])

    def test_a_check_that_did_not_run_leaves_the_stored_failure_to_repair(self):
        class FirstBroken(T.Checks):
            ran = 0

            def execute(self, *, repository, spec):
                FirstBroken.ran += 1
                if FirstBroken.ran == 1:
                    return ExecutionReport(False, (AcceptanceFailure('BEHAVIOR_UNVERIFIED', 'no browser', ''),), '', 1)
                return super().execute(repository=repository, spec=spec)

        result, model, _ = self.stopped_between_repairs(FirstBroken())
        self.assertEqual((result.status, set(model.calls)), ('ready', {'repair'}))
        self.assertIn('needs 4', self.first_repair)
        self.assertNotIn('no browser', self.first_repair)

    def test_a_test_value_that_escalated_does_not_stop_the_new_rounds_by_itself(self):
        point = self.resume(fresh_rounds=True)
        point.loop['test_edits']['escalate'] = 'test_a.py: the same expected value was fixed twice'
        e, _ = T.engine(T.Model())
        self.assertEqual(e.build('a reading list', resume=point).status, 'ready')


def claim(*, epoch, own, recovery, source):
    row = (epoch, own, recovery, source)
    conn = SimpleNamespace(execute=lambda *_: SimpleNamespace(fetchone=lambda: row))
    return C.read_claim(SimpleNamespace(connection=lambda: nullcontext(conn)), 'bld_b')


class ALostWorkerOfAContinuedBuild(unittest.TestCase):
    """bld_b continues bld_a; its worker dies."""

    def setUp(self):
        patcher = mock.patch.object(C, 'completed_paid_calls', return_value={'count': 0, 'calls': []})
        patcher.start()
        self.addCleanup(patcher.stop)
        e, _ = T.engine(T.Model())
        self.writer = T.Writer(T.MemoryStore(), e)
        e.checkpoint_hook = self.writer
        e.build('a reading list')
        self.a, self.b = self.writer.records[1], self.writer.records[3]
        self.source = {'build_id': 'bld_a', 'checkpoint': self.a}

    def test_it_continues_from_its_own_last_save_point(self):
        got = claim(epoch=1, own=self.b, recovery={'decision': 'resume', 'recovery_attempt': 1}, source=self.source)
        self.assertIs(C.resume_record(got), self.b)
        self.assertIsNone(got.get('checkpoint_build_id'))
        self.assertFalse(got['recovery'].get('manual'))

    def test_with_no_save_point_of_its_own_it_continues_from_the_one_it_was_given(self):
        for decision in ('resume', 'restart'):
            got = claim(epoch=1, own=None, recovery={'decision': decision, 'recovery_attempt': 1}, source=self.source)
            self.assertIs(C.resume_record(got), self.a)
            self.assertEqual((got['checkpoint_build_id'], got['epoch'], got['recovery']['manual']), ('bld_a', 1, True))

    def test_what_its_lost_worker_used_of_the_tools_is_read_from_either_place(self):
        used = {'used': {'steps': 4}}
        for own, source in (({'codegen_tools': used}, self.source), (None, {**self.source, 'codegen_tools': used})):      # a save point that cannot be used; none
            got = claim(epoch=1, own=own, recovery={'decision': 'resume', 'recovery_attempt': 1}, source=source)
            self.assertEqual(C.codegen_tools_of(got), used)


class ARoundThatCannotBeContinuedKeepsTheSpec(unittest.TestCase):
    def test_the_content_route_keeps_its_spec_save_point(self):
        stored = []

        def write(pool, build_id, epoch, record):
            stored.append(record)
            return record
        with mock.patch.object(C, 'write_record', write), mock.patch.object(C, 'completed_paid_calls', return_value={'count': 0, 'calls': []}):
            e, _ = T.engine(T.Model())
            writer = C.CheckpointWriter(pool=None, build_id='bld_unit', epoch=0, store=T.MemoryStore(), zip_repo=T.zip_repo, contract_fingerprint='cfp',
                                        prompt='a reading list', engine=e, round_snapshots=[], why_not='the content document is in memory')
            e.checkpoint_hook = writer
            e.build('a reading list')
        self.assertEqual([r['stage'] for r in stored], ['spec'])
        self.assertEqual((writer.last['stage'], C.usable(writer.last), writer.errors), ('spec', (True, ''), []))


SAVED = {'version': 1, 'stage': 'spec', 'round': None, 'resumable': True,
         'spec': {'key': 'build-checkpoints/bld_a/spec.json', 'sha256': 'a' * 64, 'fingerprint': 'b' * 64}}


class WhichBuildTryAgainContinues(unittest.TestCase):
    def source(self, evidence, status='FAILED', code='verification_failed'):
        return C.continue_from(evidence, build_id='bld_b', status=status, error_code=code)

    def test_the_build_that_wrote_the_save_point_or_the_one_it_was_given(self):
        given = {'build_id': 'bld_a', 'checkpoint': SAVED}
        for evidence, expected in (({'checkpoint': SAVED}, 'bld_b'), ({'checkpoint': SAVED, 'checkpoint_build_id': 'bld_a'}, 'bld_a'),
                                   ({'resume_from': given}, 'bld_a'), ({}, None), (None, None), ({'checkpoint': {**SAVED, 'resumable': False}}, None)):
            self.assertEqual(self.source(evidence), expected, evidence)

    def test_a_stopped_build_is_continued_and_a_running_ready_or_gate_stopped_one_is_not(self):
        for status, code, expected in (('CANCELLED', 'cancelled_by_user', 'bld_b'), ('cancelled', 'gate_escalation', None), ('RUNNING', None, None),
                                       ('READY', None, None), ('failed', None, 'bld_b')):
            self.assertEqual(self.source({'checkpoint': SAVED}, status, code), expected, (status, code))

    def test_a_save_point_that_was_refused_is_not_offered_again(self):
        from unittest import mock
        from omni_prod import build_announcement as BA
        for evidence in ({'checkpoint': SAVED}, {'checkpoint': SAVED, 'checkpoint_build_id': 'bld_a'}, {'resume_from': {'build_id': 'bld_a', 'checkpoint': SAVED}}):
            self.assertIsNotNone(self.source(evidence, 'failed', 'verification_failed'))
            self.assertIsNone(self.source(evidence, 'failed', 'checkpoint_unusable'))
            for code, offered in (('checkpoint_unusable', False), ('verification_failed', True)):          # and in the chat
                said, witness = mock.Mock(), mock.Mock(failed={'error_code': code, 'error_message': 'x', 'evidence_json': evidence})
                self.assertTrue(BA.announce_if_failed(witness, conversation=said, request={'public_project_id': 'p', 'user_id': 'u'}, build_id='bld_b'))
                (action,) = said.add_message.call_args.kwargs['interpretation']['actions']
                self.assertEqual(bool(action.get('resume_from_build_id')), offered, (code, action))


class ThePicturesOfTheBuildBefore(unittest.TestCase):
    """bld_b continues bld_a: what bld_a paid for is used, never bought again, and the caps go on under the first build of the chain."""

    def plan(self):
        from omni_prod.capabilities import CapabilityPlan, CapabilityRequirement
        from omni_prod.generated_images import IMAGE_CAPABILITY
        from tests.test_image_rate_limit import _plan
        return CapabilityPlan(_plan(hero_required=False).requirements + (CapabilityRequirement(
            'cap-media-image-generate-2', IMAGE_CAPABILITY, 'gallery', True, constraints={'subject': 'x', 'prompt': 'A bowl.'}),), ())

    def prepare(self, api, repo, build, continues=None, plan=None):
        from decimal import Decimal
        from tests.test_image_rate_limit import _stage
        stage, repo, _ = _stage(api, repo=repo)
        return repo, stage.prepare(build_id=build, project_id='p1', plan=plan or self.plan(), authorized_maximum_usd=Decimal('1'), now=1.0, continues=continues)

    def rows(self, repo, build):
        return {r['requirement_id'][-1]: (r['status'], r['artifact_key'], (r.get('evidence') or {}).get('taken_over_from')) for r in repo.requirements(build_id=build)}

    def test_a_picture_that_was_made_is_taken_over_and_asks_the_provider_nothing(self):
        from tests.test_m5_media_provider_adapters import FakePredictionAPI
        api = FakePredictionAPI()
        repo, first = self.prepare(api, None, 'bld_a')
        self.assertEqual((len(api.created), {r['status'] for r in first['requirements']}), (2, {'VERIFIED'}))
        for build, source in (('bld_b', 'bld_a'), ('bld_b', 'bld_a'), ('bld_c', 'bld_b')):          # again: a lost worker of bld_b
            self.prepare(api, repo, build, continues=source)
            a, b = self.rows(repo, 'bld_a'), self.rows(repo, build)
            self.assertEqual({k: v[:2] for k, v in b.items()}, {k: v[:2] for k, v in a.items()})
            self.assertEqual({v[2] for v in b.values()}, {source})
        self.assertEqual((len(api.created), repo.usage_for_build(build_id='bld_b')), (2, []))      # and nothing to settle

    def test_an_optional_one_that_was_left_out_stays_out_and_an_other_request_is_not_this_picture(self):
        import dataclasses as D
        from omni_prod.capabilities import CapabilityPlan
        from omni_prod.capability_repository import MemoryCapabilityRepository
        from tests.test_image_rate_limit import MAIN
        from tests.test_m5_media_provider_adapters import FakePredictionAPI
        repo, api = MemoryCapabilityRepository(), FakePredictionAPI()
        repo.create_plan(build_id='bld_a', plan=self.plan())
        repo.transition(build_id='bld_a', requirement_id=MAIN, expected='PLANNED', target='FAILED', verification={'failure_reason': 'no picture'})
        self.prepare(api, repo, 'bld_a')
        self.assertEqual(len(api.created), 1)
        self.prepare(api, repo, 'bld_b', continues='bld_a')
        self.assertEqual((sorted(r['status'] for r in repo.requirements(build_id='bld_b')), len(api.created)), (['FAILED', 'VERIFIED'], 1))
        first, second = self.plan().requirements
        other = CapabilityPlan((first, D.replace(second, constraints={'subject': 'x', 'prompt': 'A plate.'})), ())
        self.prepare(api, repo, 'bld_c', continues='bld_a', plan=other)
        self.assertEqual(len(api.created), 2)

    def test_the_first_build_of_the_chain_keeps_the_pictures(self):
        self.assertEqual(C.picture_build(None, 'bld_a'), 'bld_a')
        self.assertEqual(C.picture_build({'build_id': 'bld_a', 'checkpoint': SAVED}, 'bld_b'), 'bld_a')      # a save point of before this field
        self.assertEqual(C.picture_build({'build_id': 'bld_b', 'checkpoint': {**SAVED, 'picture_build_id': 'bld_a'}}, 'bld_c'), 'bld_a')
        self.assertEqual(C.picture_build_of(None, 'bld_a'), 'bld_a')
        given = {'build_id': 'bld_b', 'checkpoint': {**SAVED, 'picture_build_id': 'bld_a'}}
        self.assertEqual(claim(epoch=0, own=None, recovery=None, source=given)['picture_build_id'], 'bld_a')
        self.assertEqual(claim(epoch=1, own=SAVED, recovery={'decision': 'resume', 'recovery_attempt': 1}, source=given)['picture_build_id'], 'bld_a')
        e, _ = T.engine(T.Model())
        with mock.patch.object(C, 'completed_paid_calls', return_value={'count': 0, 'calls': []}):
            for kw, expected in (({}, 'bld_c'), ({'picture_build_id': 'bld_a'}, 'bld_a')):
                writer = C.CheckpointWriter(pool=None, build_id='bld_c', epoch=0, store=T.MemoryStore(), zip_repo=T.zip_repo, contract_fingerprint='cfp', prompt='p', engine=e, round_snapshots=[], **kw)
                self.assertEqual(writer.record('spec', {'spec': T.stored(*ran_out_of_rounds()[1][-1]).spec})['picture_build_id'], expected)

    def test_the_worker_reads_them_under_that_build(self):
        from tests import test_game_free_picture_returns as P
        w, told = P.TheWorkerDied(), []
        w.job(P.Model([P.CLEAN], [P.V2]), P.OFF, record_at='round', play=P.Play(fails=(1,)))
        saved = w.saved

        class Told(Exception):
            pass

        class Stage:
            def prepare(self, **kw):
                told.append((kw['build_id'], kw.get('continues'), getattr(self, 'only_delivering', False)))
                raise Told
        with self.assertRaises(Told):
            w.job(P.Model(), P.OFF, resume=saved, capability_stage=Stage())
        with self.assertRaises(Told):
            w.job(P.Model(), P.OFF, capability_stage=Stage())
        self.assertEqual(told, [('bld_1', 'bld_src', True), ('bld_1', None, False)])
        w.job(P.Model([], [P.V2]), P.OFF, resume=saved, play=P.Play(fails=(1,)))
        core = getattr(w.engine, 'core', w.engine)
        self.assertEqual((core.site_art_build_id, core.site_art_own_build_id), ('bld_src', 'bld_1'))

    def test_an_optional_picture_of_unknown_outcome_is_asked_once_more_by_each_build_that_continues_and_never_twice_in_one(self):
        from omni_prod.providers.image_provider import asked_again, continued_journal
        from tests import test_site_art as S
        store, rows, t = S.MemoryArtifactStore(), S.Durable(), S.Transport(fail_on=(2, 4))
        # the first build's symbol ended with an unknown outcome; its own recovery asks only the share scene, which was never asked; the build that continues
        # it asks the symbol once more (it fails again), its recovery asks nothing; the next one that continues asks it once more and has it
        for build, sent, again in (('b1', 2, []), ('b1', 3, []), ('b2', 4, ['symbol']), ('b2', 4, ['symbol']), ('b3', 5, ['symbol'])):
            journal = continued_journal(rows, build_id=build, picture_build_id='b1', prefixes=('b1:site-art:',))
            e = S.engine()
            S.install(e, lambda: S.make_provider(t, store=store, journal=journal), store=store)
            self.assertEqual((build, len(t.bodies)), (build, sent))
            self.assertEqual({f['role'] for f in e.core.site_art['failed']} - {'share'}, set() if build == 'b3' else {'symbol'})
            self.assertEqual(asked_again(rows, build_id=build, picture_build_id='b1'), [f'b1:site-art:{r}:0' for r in again])

    def chain(self, **caps):
        """A site of 11 pictures, two of them (service1, service3) of an unknown outcome, continued twice; the provider fails those two each time.
        [(requests of the build, its report)] for the first build, the two that continue it, and a recovery of the last."""
        from unittest import mock
        from omni_prod import site_art as SA
        from omni_prod.providers.image_provider import continued_journal
        from tests import test_site_art_items as I
        store, rows, out = I.MemoryArtifactStore(), I.Durable(), []

        class Lost(I.Transport):
            def __call__(self, req, **kw):
                self.fail_on = {len(self.bodies) + 1} if any(x in req.data.decode() for x in ('Sourdough bread', 'Pastries')) else set()
                return super().__call__(req, **kw)
        with mock.patch.multiple(SA, ITEM_WORKERS=1, **caps):
            for build in ('b1', 'b2', 'b3', 'b3'):
                t = Lost()
                journal = continued_journal(rows, build_id=build, picture_build_id='b1', prefixes=('b1:site-art:',))
                r = I.run(t=t, store=store, journal=journal, eng=I.engine(story_open=True))
                out.append((len(t.bodies), r.rep))
        self.rows_written = len(rows.keys_with_prefix('b1:site-art:'))
        return out

    def test_a_sites_request_sent_once_more_is_counted_and_priced(self):
        ran = self.chain()
        self.assertEqual([n for n, _ in ran], [11, 2, 2, 0])
        self.assertEqual([r['cost']['build_upper_bound_usd'] for _, r in ran], ['0.3696', '0.4368', '0.5040', '0.5040'])
        self.assertEqual([(r['cost']['calls'], r['cost']['quoted_usd']) for _, r in ran], [(11, '0.3696'), (2, '0.0672'), (2, '0.0672'), (0, '0')])
        self.assertEqual(self.rows_written, 15)

    def test_a_sites_caps_are_the_whole_chains_and_a_full_one_leaves_the_picture_out_and_says_why(self):
        from decimal import Decimal
        for caps in ({'MAX_BUILD_USD': Decimal('0.4032')}, {'MAX_SITE_IMAGES': 12}):              # room for one more request, in money or in number
            with self.subTest(cap=next(iter(caps))):
                ran = self.chain(**caps)
                self.assertEqual([n for n, _ in ran], [11, 1, 0, 0])
                self.assertEqual(self.rows_written, 12)
                for _, report in ran[1:]:
                    self.assertEqual({f['role'] for f in report['failed']}, {'feature1', 'feature3'})
                    self.assertTrue([f for f in report['failed'] if 'would pass a cap of the build' in f['reason']], report['failed'])

    def test_each_request_keeps_its_own_price(self):
        from decimal import Decimal
        from unittest import mock
        from omni_prod import site_art as SA
        from omni_prod.providers.image_provider import continued_journal
        from tests import test_site_art_items as I
        store, rows = I.MemoryArtifactStore(), I.Durable()
        for build, price in (('b1', '0.1'), ('b2', '0.3')):
            journal = continued_journal(rows, build_id=build, picture_build_id='b1', prefixes=('b1:site-art:',))
            SA.price_recorder(store, None, 'b1', SA.asker_of(mock.Mock(journal=journal, spec=['journal'])))('hero', Decimal(price))
            journal.begin('b1:site-art:hero:0', provider='g')
        for build, again in (('b1', False), ('b2', False), ('b3', True)):
            provider = I.make_provider(I.Transport(), env=I.REAL, store=store, journal=continued_journal(rows, build_id=build, picture_build_id='b1', prefixes=('b1:site-art:',)))
            if build != 'b1':
                self.assertEqual(SA.earlier_requests(provider, 'b1', ['hero', 'symbol']), {'hero': (['', 'b2'], again)})
                self.assertEqual(SA.earlier_spend(provider, store, None, 'b1', ['hero']), ({'hero'}, Decimal('0.4')))

    def test_a_game_whose_required_picture_had_an_unknown_outcome_can_be_continued(self):
        from omni_prod.game_free import builder as B
        from omni_prod.providers.image_provider import CappedJournal, continued_journal
        from tests import test_game_free_art as F
        store, rows = F.MemoryArtifactStore(), F.Durable()
        GA = F.GA

        def build(build_id, t, cap=GA.MAX_IMAGES):
            journal = CappedJournal(continued_journal(rows, build_id=build_id, picture_build_id='b9', prefixes=(GA.art_prefix('b9'),)), prefix=GA.art_prefix('b9'), cap=cap)
            s = B.FreeState(build_id=build_id, picture_build_id='b9', art_plan=GA.ArtPlan(
                F.build_image_provider(F.ENV, journal=journal, artifact_store=store, urlopen=t), lambda x: x, F.PHOTO, F.CONSENT), photos=((*F.PHOTO, 'a boy of six'),))
            s.request = 'a football game with my son'
            try:
                B.FreeGenerator(F.Gateway(), s).generate(None)
            except B.GameArtFailed:
                return 'stopped', len(t.bodies)
            return 'built', len(t.bodies)
        first = build('b9', F.Transport(fail_on=(1,)))
        self.assertEqual(first[0], 'stopped')
        made = len(rows.keys_with_prefix('b9:'))
        lost = {k for k in rows.keys_with_prefix('b9:') if rows.find(k).provider_task_id is None}
        self.assertEqual(len(lost), 1)
        self.assertEqual(build('b9', F.Transport())[0], 'stopped')                           # the same build, recovered: never sent again
        self.assertEqual(build('b10', F.Transport(), cap=made)[0], 'stopped')                # a continuing build is under the same cap
        self.assertFalse([k for k in rows.keys_with_prefix('b9:') if '|build=b10' in k])
        self.assertEqual(build('b11', F.Transport(fail_on=(1,)))[0], 'stopped')              # sent once more, and it failed again: required, so it stops
        self.assertEqual(build('b11', F.Transport()), ('stopped', 0))
        done = build('b12', F.Transport())
        self.assertEqual(done, ('built', 1 + 0))
        self.assertEqual({k.split('|build=')[0] for k in rows.keys_with_prefix('b9:') if k.endswith('|build=b12')}, lost)

    def test_a_request_sent_once_more_counts_under_the_same_cap(self):
        from omni_prod.providers.image_provider import BuildBudgetJournal, CappedJournal, SubmissionCapReached, continued_journal
        from tests import test_site_art as S
        for budget in (False, True):               # a game's pictures alone, and with its video under one cap of money
            with self.subTest(budget=budget):
                rows = S.Durable()

                def of(build, cap):
                    inner = continued_journal(rows, build_id=build, picture_build_id='b1', prefixes=('b1:art:',))
                    return (BuildBudgetJournal(inner, build_prefix='b1:', picture_prefix='b1:art:', picture_cap=cap, picture_usd='0.1', video_prefix='b1:video:', cap_usd='20')
                            if budget else CappedJournal(inner, prefix='b1:art:', cap=cap))
                for key in ('b1:art:hero', 'b1:art:stage'):
                    of('b1', 2).begin(key, provider='g')
                with self.assertRaises(SubmissionCapReached):
                    of('b2', 2).begin('b1:art:hero', provider='g')
                self.assertEqual(len(rows.keys_with_prefix('b1:')), 2)
                self.assertFalse(of('b2', 3).begin('b1:art:hero', provider='g').preexisting)
                self.assertTrue(of('b2', 3).begin('b1:art:hero', provider='g').preexisting)
                self.assertEqual(rows.keys_with_prefix('b1:'), {'b1:art:hero', 'b1:art:stage', 'b1:art:hero|build=b2'})

    def test_the_evidence_says_which_pictures_were_asked_again(self):
        from unittest import mock
        from omni_prod import worker_tasks as W
        from omni_prod.providers.image_provider import MemorySubmissionJournal
        rows = MemorySubmissionJournal()
        for key in ('b1:site-art:hero:0', 'b1:site-art:symbol:0', 'b1:site-art:symbol:0|build=b2', 'b1:site-art:share:0|build=b2'):
            rows.begin(key, provider='p')
        with mock.patch('omni_prod.providers.image_provider.PostgresSubmissionJournal', return_value=rows):
            for build, first, expected in (('b2', 'b1', {'pictures_asked_again': ['b1:site-art:symbol:0']}), ('b1', 'b1', {}), ('b3', 'b1', {})):
                with mock.patch('omni_prod.build_checkpoint.picture_build_of', return_value=first):
                    self.assertEqual(W._asked_again_evidence(object(), build), expected)
            with mock.patch('omni_prod.build_checkpoint.picture_build_of', side_effect=OSError('x')):
                self.assertEqual(W._asked_again_evidence(object(), 'b2'), {'pictures_asked_again': 'not read: OSError'})
        self.assertEqual(W._asked_again_evidence(None, 'b2'), {})

    def test_the_game_builder_of_the_worker_keeps_and_caps_them_under_the_first_build(self):
        import functools
        import pytest
        from omni_prod import game_studio_art as GA, worker_tasks as W
        from omni_prod.providers.image_provider import ContinuedJournal
        from tests.test_game_free_sprites import _worker_journal
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(W, 'game_engine_for', functools.partial(W.game_engine_for, picture_build_id='bld_first'))
            journal = _worker_journal(mp, approved=False)
        self.assertEqual((journal.prefix, journal.cap), (GA.art_prefix('bld_first'), GA.MAX_IMAGES))
        self.assertIsInstance(journal.inner, ContinuedJournal)
        self.assertEqual(journal.inner.prefixes, (GA.art_prefix('bld_first'),))


class AGameThatContinuesIsRepaired(unittest.TestCase):
    """Free-form and kit games: the repairer's memory is read back from the stored version, and no picture is paid for twice."""

    def free(self, transport, store, journal, build_id='b9'):
        from omni_prod import game_studio_art as GA
        from omni_prod.game_free import builder as B
        from tests.test_game_free_sprites import provider
        state = B.FreeState(build_id=build_id, picture_build_id='b9', art_plan=GA.ArtPlan(provider(transport, journal=journal, store=store), lambda x: x), owner=True)
        state.request = 'a space courier game'
        return state

    def made(self, answers=None, env=None, transport=None):
        from omni_prod.game_free import builder as B
        from tests import test_game_free_sprites as F
        store, journal, t = F.MemoryArtifactStore(), F.Durable(), transport or F.Transport()
        state = self.free(t, store, journal)
        with mock.patch.dict('os.environ', env or {}):
            files = {f.path: f.content for f in B.FreeGenerator(F.Gateway(answers or [F.answer()]), state).generate(None)}
        return state, files, store, journal, t

    def test_the_state_read_back_writes_the_same_files_and_knows_what_was_decided(self):
        from omni_prod.game_free import builder as B
        from tests import test_game_free_sheets as H, test_game_free_sprites as F
        for env, transport in (({}, F.Transport()), ({'OMNI_GAME_SHEETS': 'on'}, H.SheetTransport())):
            with self.subTest(env=env):
                state, files, store, journal, t = self.made(env=env, transport=transport)
                again = self.free(t, store, journal, build_id='b10')
                B.FreeRepairer(None, again).restore(files)
                self.assertTrue(B.FreeRepairer(None, again).can_repair())
                self.assertEqual(B._files(again), files)
                self.assertEqual((again.art.decided, again.art.spend, again.art.local), (state.art.decided, state.art.spend, state.art.local))

    def test_a_repair_after_it_pays_only_for_a_new_role(self):
        from omni_prod.game_free import builder as B
        from tests import test_game_free_sprites as F
        _, files, store, journal, t = self.made()
        asked = len(t.calls)
        again = self.free(t, store, journal, build_id='b10')
        repairer = B.FreeRepairer(F.Gateway([F.answer()]), again)
        repairer.restore(files)
        fixed = {f.path: f.content for f in repairer.repair(spec=None, repo_summary={}, failures=[{'acceptance_id': 'X', 'message': 'm'}])}
        self.assertEqual((len(t.calls), {p for p in files if p.startswith('assets/')} - set(fixed)), (asked, set()))
        repairer.gateway = F.Gateway([F.answer(sprites_=[*F.SPRITES, {'role': 'new-one', 'kind': 'enemy', 'look': 'a green slime'}])])
        repairer.repair(spec=None, repo_summary={}, failures=[{'acceptance_id': 'X', 'message': 'm'}])
        self.assertEqual(len(t.calls), asked + 1)
        self.assertIn('a space courier game', t.prompts()[-1])            # the style line of every picture of this game
        self.assertTrue(all(k.startswith('b9:') for k in journal.keys_with_prefix('b')))

    def test_a_role_that_was_late_is_not_decided_and_a_dropped_one_stays_dropped(self):
        from omni_prod.game_free import builder as B
        _, files, store, journal, t = self.made()
        notes, art = json.loads(files[B.NOTES_FILE]), json.loads(files[B.ART_FILE])
        rock = next(r for r in notes['generated_art']['roles'] if r['role'] == 'rock')
        rock.update(source='fallback', path=None, reason='not done within the art budget of 240 s of this round: drawn in code')
        art['roles'].append({'role': 'fox', 'kind': 'enemy', 'source': 'dropped', 'reason': 'over the plan', 'quoted_usd': None, 'path': None})
        again = self.free(t, store, journal)
        B.restore_state(again, {**files, B.NOTES_FILE: json.dumps(notes), B.ART_FILE: json.dumps(art)})
        self.assertEqual((again.art.decided, again.dropped), ({'pilot'}, [{'role': 'fox', 'kind': 'enemy', 'reason': 'over the plan'}]))

    def test_a_game_made_without_generated_art_is_given_none(self):
        from omni_prod.game_free import builder as B
        from tests import test_game_free_sprites as F
        plain = B.FreeState(build_id='b9')
        plain.request = 'a game'
        files = {f.path: f.content for f in B.FreeGenerator(F.Gateway([F.answer()]), plain).generate(None)}
        t = F.Transport()
        again = self.free(t, F.MemoryArtifactStore(), F.Durable())
        repairer = B.FreeRepairer(F.Gateway([F.answer()]), again)
        repairer.restore(files)
        repairer.repair(spec=None, repo_summary={}, failures=[])
        self.assertEqual((t.calls, again.art), ([], None))

    def test_a_version_the_checker_refused_says_so_to_the_repairer(self):
        from omni_prod.game_free import builder as B
        code = "Studio.game({}); fetch('x')"
        again = B.FreeState(build_id='b10')
        B.restore_state(again, {B.CODE_FILE: code, B.PAGE_FILE: B.unchecked_page(code), B.NOTES_FILE: '{"title": "t", "lang": "en"}'})
        self.assertEqual((again.code, again.rejections, bool(again.rejection)), (code, 1, True))

    def test_a_version_that_cannot_be_read_leaves_nothing_to_repair(self):
        from omni_prod.game_free import builder as B
        _, files, store, journal, t = self.made()
        for broken in ({B.NOTES_FILE: '{'}, {B.ART_FILE: '{"roles": 1}'}, {'assets/148ai-sprite-rock.png': 'x'}):
            again = self.free(t, store, journal)
            with self.assertLogs('omni_prod.game_free.builder', 'WARNING') as said:
                B.FreeRepairer(None, again).restore({**files, **broken})
            self.assertEqual((B.FreeRepairer(None, again).can_repair(), again.art), (False, None))
            self.assertIn('GAME_STATE_NOT_RESTORED', said.output[0])

    def kit(self, made, build_id, pictures='bld_a', **kw):
        from omni_prod.game_kit import art as ART, builder as K
        return K.GameState(build_id=build_id, art_source=ART.ProviderImageSource(made, build_id=pictures) if made else None, **kw)

    def test_a_kit_game_with_paid_pictures(self):
        from omni_prod.game_kit import art as ART, builder as K
        from tests import test_game_art_google_transparent as G
        made, transport = G.provider()
        first = self.kit(made, 'bld_a', quality=True)
        spec = K.GameArchitect(first).create_spec('a platformer in a forest')
        files = {f.path: f.content for f in K.GameGenerator(G.ScriptedModel(*['green forest'] * 2), first).generate(spec)}
        self.assertEqual(len(transport.calls), 5)
        second = self.kit(made, 'bld_b', quality=True)
        repairer = K.GameRepairer(G.ScriptedModel(*['dark crystal cave'] * 2), second)
        repairer.restore(files)
        self.assertEqual(second.definition, first.definition)
        repairer.repair(spec=spec, repo_summary={}, failures=[{'acceptance_id': 'A1', 'message': 'stuck'}])
        self.assertEqual((second.art_report.sources, second.art_report.dropped, len(transport.calls)), ({r: 'provider' for r in ART.ART_ROLES}, [], 5))

    def test_a_kit_game_that_cannot_be_read_back(self):
        from omni_prod.game_kit import builder as K
        for repository in ({}, {K.DEFINITION_FILE: '{}'}, {K.DEFINITION_FILE: '[]'}):
            state = self.kit(None, 'bld_b')
            with self.assertLogs('omni_prod.game_kit.builder', 'WARNING'):
                K.GameRepairer(None, state).restore(repository)
            self.assertFalse(K.GameRepairer(None, state).can_repair())


class TheWholeRoadOfAContinuedGame(unittest.TestCase):
    """The worker's job and the real engine: a game whose loop ended failed is continued by another build and is repaired from its best version."""

    def test_new_rounds_repair_the_stored_game(self):
        from tests import test_game_free_picture_returns as P
        w = P.TheWorkerDied()
        w.job(P.Model([P.CLEAN], [P.V2]), P.OFF, record_at='finished', play=P.Play(fails=(1, 2)))
        self.assertEqual((w.outcome, w.saved[1]['report_passed']), ('failed', False))
        model = P.Model([], [P.V3])
        h = w.job(model, P.OFF, resume=w.saved, play=P.Play(fails=(1, 2)))
        self.assertEqual((w.outcome, w.play.played, len(model.repair_calls)), ('ready', [3], 1), h.final.get('error_message'))
        self.assertIn('// version 3', h.workspace.commit.call_args.kwargs['repository']['game.js'])
        self.assertIs(h.final['evidence_json']['recovery']['resumed_from'].get('stored_checks_believed'), True)

    def continued_by_a_newer_kit(self, stage):
        """The game's page was written with the kit of before; the code that continues it carries another one, and the game now passes."""
        from omni_prod.game_free import assemble
        from tests import test_game_free_picture_returns as P
        w = P.TheWorkerDied()
        w.job(P.Model([P.CLEAN], [P.V2]), P.OFF, record_at=stage, play=P.Play(fails=(1, 2)))
        self.assertFalse(w.saved[1]['report_passed'])
        model = P.Model()                                                          # any model call at all fails: it has no answers
        with mock.patch.object(assemble, 'STUDIO', assemble.STUDIO + '\n// the kit of today'):
            h = w.job(model, P.OFF, resume=w.saved, commit='d' * 40)
        self.assertEqual((w.outcome, model.repair_calls, len(w.play.played)), ('ready', [], 1), h.final.get('error_message'))
        self.assertIn('// the kit of today', h.workspace.commit.call_args.kwargs['repository']['index.html'])

    def test_a_failed_game_that_newer_code_continues_gets_the_new_kit_and_pays_for_no_repair(self):
        self.continued_by_a_newer_kit('finished')

    def test_a_stopped_game_that_newer_code_continues_gets_the_new_kit_and_pays_for_no_repair(self):
        self.continued_by_a_newer_kit('round')

    def test_a_worker_lost_between_rounds_goes_on_repairing(self):
        from tests import test_game_free_picture_returns as P
        w = P.TheWorkerDied()
        w.job(P.Model([P.CLEAN], [P.V2]), P.OFF, record_at='round', play=P.Play(fails=(1,)), source='bld_1')
        model = P.Model([], [P.V3])
        h = w.job(model, P.OFF, resume=w.saved, epoch=1, play=P.Play(fails=(1,)))
        self.assertEqual((w.outcome, w.play.played, len(model.repair_calls)), ('ready', [3], 1), h.final.get('error_message'))


@unittest.skipUnless(shutil.which('node'), 'node is required to execute app.js')
class TheBuildScreensButtonCarriesTheSavePoint(unittest.TestCase):
    def press(self, build):
        from tests.test_plain_words_failure_and_approval import _const, _fn, _source
        source = _source()
        code = '\n'.join([
            "const S = {plan: {}, projectId: 'prj_1', resumeFromBuildId: 'stale', resumeForProjectId: 'stale'}; const pid = () => S.projectId;",
            "const t = k => k === 'failNext' ? {retry: () => '', edit: () => '', input: () => ''} : k;",
            "const h = (tag, props, ...kids) => ({tag, props, kids}); const openTab = () => {}; const $ = () => null; const friendlyError = () => 'what';",
            *(_const(source, c) for c in ('NOT_CHARGED_BILLING', 'NOT_CHARGED_CODES', 'CHARGE_UNKNOWN_CODES', 'FAIL_ACTION')),
            *(_fn(source, f) for f in ('failureView', 'retryBuildButton', 'cancelledView', 'failureButton')),
            source[source.index('async function retryBuild('):source.index('function retryBuildButton(')],
            f'const b = {json.dumps(build)};',
            "const button = b.status === 'cancelled' ? (cancelledView(b)[1] || {kids: [null]}).kids[0] : failureButton(failureView(b));",
            "(async () => { if (button) await button.props.onclick(); console.log(JSON.stringify([!!button, S.resumeFromBuildId, S.resumeForProjectId])); })();"])
        done = subprocess.run(['node', '-'], input=code, capture_output=True, text=True, timeout=50)
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])
        return json.loads(done.stdout)

    def test_a_failed_build(self):
        self.assertEqual(self.press({'status': 'failed', 'error_code': 'verification_failed', 'resume_from_build_id': 'bld_a'}), [True, 'bld_a', 'prj_1'])

    def test_with_nothing_saved_an_older_choice_is_dropped(self):
        self.assertEqual(self.press({'status': 'failed', 'error_code': 'verification_failed'}), [True, None, None])

    def test_a_stopped_build_has_the_button_only_when_there_is_something_to_continue(self):
        self.assertEqual(self.press({'status': 'cancelled', 'resume_from_build_id': 'bld_a'}), [True, 'bld_a', 'prj_1'])
        self.assertEqual(self.press({'status': 'cancelled'})[0], False)


if __name__ == '__main__':
    unittest.main()
