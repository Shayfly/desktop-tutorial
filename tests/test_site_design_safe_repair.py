"""A repair of a free design page never flattens the design (the owner, 2027-01-01): the repairer is told so and can
read a long page in parts; what the shipping version lost of the first version is measured; and with
OMNI_SITE_DESIGN_SAFE_REPAIR=owner (the owner's account, default off) the first repair round is the stronger model, the
repairer's model is shown the screenshots, a lost design goes back once and a refused design return is corrected once."""
from __future__ import annotations

import json
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from omni_prod import site_content as SC
from omni_prod import stage_routing as SR
from omni_prod import worker_tasks as W
from omni_prod.agentic_repair import AgenticRepairAgent
from omni_prod.attempt_ledger import TaskTaggedGateway
from omni_prod.autonomous_core import AcceptanceFailure, ExecutionReport
from omni_prod.brief_judge import web_files
from omni_prod.site_content import crew_review as CR
from omni_prod.site_content import design_loss as DL
from omni_prod.site_content import full_page as FP
from omni_prod.visual_qa import VisualQAExecutor
from tests.test_agentic_repair import _Fallback, _Gw, _Spec
from tests.test_site_crew_code_review import (FINDING, OWNER_ID, PAGE_V1, PAGE_V2, Developer, Recording, ReviewEngine,
                                              committed, core_for, evidence, review, routed_gateway, run_worker, version)

FLAG = 'OMNI_SITE_DESIGN_SAFE_REPAIR'

RICH = ('<!doctype html><html lang="he"><head><style>@keyframes rise{from{opacity:0}to{opacity:1}} '
        'h1{font-size:64px;animation:rise 1s} .card{transition:transform .3s;color:#777} p{font-size:1rem}'
        '</style></head><body><section id="hero"><h1>א</h1><img src="assets/a.jpg"></section>'
        '<section id="menu"><p class="card">ב</p><svg></svg></section></body></html>')
FLAT = ('<!doctype html><html lang="he"><head><style>h1{font-size:24px} .card{color:#222} p{font-size:1rem}</style></head>'
        '<body><section id="hero"><h1>א</h1></section></body></html>')


def repo(page):
    return {'public/index.html': page}


class TheLossIsMeasured(unittest.TestCase):
    def test_a_flattened_page_is_named_thing_by_thing(self):
        lost = '\n'.join(DL.losses(DL.measure(repo(RICH)), DL.measure(repo(FLAT)), ''))
        for word in ('section "menu"', 'picture a.jpg', 'svg', '@keyframes rise', 'animation on h1',
                     'transition on .card', 'largest type was 64px and is now 24px'):
            self.assertIn(word, lost)

    def test_the_same_design_and_a_transition_switched_off_for_reduced_motion_lose_nothing(self):
        same = RICH.replace('</style>', '@media (prefers-reduced-motion: reduce){h1{animation: none}}</style>')
        self.assertEqual(DL.losses(DL.measure(repo(RICH)), DL.measure(repo(same)), ''), [])
        self.assertNotIn('animation on x', DL.measure(repo('<style>x{animation: none}</style>'))['moving'])

    def test_what_a_finding_names_is_explained(self):
        without = RICH.replace('<img src="assets/a.jpg">', '')
        self.assertTrue(DL.losses(DL.measure(repo(RICH)), DL.measure(repo(without)), 'too dark'))
        self.assertEqual(DL.losses(DL.measure(repo(RICH)), DL.measure(repo(without)), 'broken picture a.jpg'), [])

    def test_the_gate_keeps_the_first_version_it_saw(self):
        inner = SimpleNamespace(execute=lambda **kw: ExecutionReport(True, (), 'log'))
        record = {}
        gate = FP.FullPageGate(inner, {'prompt': ''}, record)
        with mock.patch.object(FP, 'check', return_value=[]), mock.patch.object(FP, 'name_findings', return_value=[]), \
                mock.patch.object(FP, 'advice', return_value=[]), mock.patch.object(gate, 'tried', return_value=[]), \
                mock.patch.object(gate, 'claimed', return_value=[]):
            gate.weak = []
            gate.execute(repository=repo(RICH), spec=None)
            gate.execute(repository=repo(FLAT), spec=None)
        self.assertEqual(record['design_first'], DL.measure(repo(RICH)))


class TheRepairerKeepsTheDesign(unittest.TestCase):
    LONG = repo('<style>.lead{color:#999}</style>' + 'x' * 70_000 + 'THE-END')

    def run_agent(self, answers, *, keep=True, shots=None, files=None):
        gw = _Gw(answers)
        calls = []
        real = gw.complete_json

        def complete_json(**kw):
            calls.append(kw)
            return real(**kw)
        gw.complete_json = complete_json
        agent = AgenticRepairAgent(gw, fallback=_Fallback(), max_steps=4)
        agent.preserve_design, agent.screenshots = keep, shots
        agent.repair(spec=_Spec(), repo_summary={'_repository': dict(files or self.LONG)},
                     failures=[{'acceptance_id': 'VISUAL', 'message': 'visual (mobile) low_contrast: p.lead 2.1:1',
                                'evidence': ''}])
        return calls, gw, agent

    def test_it_is_told_to_keep_the_design_and_given_the_rule_of_the_finding(self):
        calls, gw, _ = self.run_agent([{'action': 'submit'}])
        self.assertIn('must not flatten it', calls[0]['system'])
        self.assertEqual(gw.prompts[0]['failures'][0]['css_rules'],
                         [{'path': 'public/index.html', 'offset': 7, 'rule': '.lead{color:#999}'}])

    def test_it_reads_past_sixty_thousand_characters(self):
        calls, gw, _ = self.run_agent([{'action': 'read', 'paths': ['public/index.html']},
                                       {'action': 'read', 'paths': ['public/index.html'], 'offset': 60_000},
                                       {'action': 'submit'}])
        first, second = [h['result']['files']['public/index.html'] for h in gw.prompts[2]['history']]
        self.assertIn('"offset": 60000', first)
        self.assertTrue(second.endswith('THE-END'))
        self.assertIn('offset', calls[0]['schema']['anyOf'][0]['properties'])

    def test_another_route_is_as_it_was(self):
        calls, gw, _ = self.run_agent([{'action': 'read', 'paths': ['public/index.html'], 'offset': 60_000},
                                       {'action': 'submit'}], keep=False)
        self.assertNotIn('flatten', calls[0]['system'])
        self.assertNotIn('offset', calls[0]['schema']['anyOf'][0]['properties'])
        self.assertNotIn('css_rules', gw.prompts[0]['failures'][0])
        self.assertNotIn('THE-END', gw.prompts[1]['history'][0]['result']['files']['public/index.html'])

    def test_the_screenshots_are_looked_at_once_and_what_to_keep_is_told(self):
        calls, gw, agent = self.run_agent([{'keep': ['the wood texture']}, {'action': 'submit'}],
                                          shots=lambda base: (b'd', b'm'))
        self.assertEqual(calls[0]['images'], (b'd', b'm'))
        self.assertNotIn('images', calls[1])
        self.assertIn('the wood texture', gw.prompts[1]['failures'][-1]['message'])
        self.assertIsNone(agent.screenshots)


class TheFlag(unittest.TestCase):
    def test_off_by_default_owner_only_and_an_unknown_value_raises(self):
        with mock.patch.dict(os.environ, {'OMNI_FOUNDER_ACCOUNT_IDS': 'usr_f'}):
            os.environ.pop(FLAG, None)
            self.assertFalse(SC.design_safe_repair_on(OWNER_ID))
            os.environ[FLAG] = 'owner'
            self.assertTrue(SC.design_safe_repair_on(OWNER_ID))
            self.assertFalse(SC.design_safe_repair_on('usr_f'))
            os.environ[FLAG] = 'on'
            with self.assertRaises(ValueError):
                SC.design_safe_repair_on(OWNER_ID)

    def test_the_host_does_not_switch_it_on(self):
        path = os.path.join(os.path.dirname(__file__), '..', 'infra', 'worker-host', 'write-env.sh')
        with open(path, encoding='utf-8') as handle:
            self.assertNotIn(FLAG, handle.read())

    def install(self, **core):
        gateway = routed_gateway()
        gateway.stage_plan = SR.StagePlan(dict(SR.MEASUREMENT_PLAN))
        visual = VisualQAExecutor(Recording())
        engine = SimpleNamespace(repairer=SimpleNamespace(gateway=TaskTaggedGateway(gateway, 'repair')), executor=visual,
                                 **core)
        with mock.patch.dict(os.environ, {'OMNI_AGENTIC_REPAIR': 'all'}):
            self.assertTrue(W._install_agentic_repair(engine, {'user_id': OWNER_ID}))
        return engine, gateway, visual

    def test_the_worker_installs_it_on_a_free_page_only(self):
        engine, gateway, visual = self.install(full_page=SimpleNamespace(record={}), design_safe_repair=True)
        agent = engine.repairer
        self.assertTrue(agent.preserve_design)
        plan = gateway.stage_plan
        self.assertEqual(plan.models_for('repair', 0), (SR.OPUS, SR.SONNET_5_6, SR.SONNET))
        self.assertEqual(plan.models_for('repair', 0, has_images=True), (SR.SONNET, SR.GEMINI_FLASH))
        visual.last_shots = {'desktop': b'd', 'mobile': b'm'}
        visual.last_shots_repository = web_files(repo(RICH))
        self.assertEqual(agent.screenshots(repo(RICH)), (b'd', b'm'))
        self.assertEqual(agent.screenshots(repo(FLAT)), ())          # pictures of another version are never shown

        engine, gateway, _ = self.install(full_page=SimpleNamespace(record={}), design_safe_repair=False)
        self.assertTrue(engine.repairer.preserve_design)
        self.assertIsNone(engine.repairer.screenshots)
        self.assertEqual(gateway.stage_plan.models_for('repair', 0)[0], SR.SONNET_5_6)

        engine, gateway, _ = self.install()
        self.assertFalse(engine.repairer.preserve_design)
        self.assertEqual(gateway.stage_plan.models_for('repair', 0)[0], SR.SONNET_5_6)


def free_core(developer, *, on):
    core = core_for(developer)
    core.site_route = SC.Route('legacy', FP.REASON)
    core.full_page = SimpleNamespace(record={'design_first': DL.measure(repo(RICH))})
    core.design_safe_repair = on
    return core


def result_of(page):
    return SimpleNamespace(status='ready', report=SimpleNamespace(passed=True), repository=repo(page), spec=None,
                           repair_rounds=0)


class ALostDesignGoesBackOnce(unittest.TestCase):
    def stage(self):
        stage = CR.ReviewStage(routed_gateway())
        stage.record.update(returns=[], looks=[])
        return stage

    def test_it_is_sent_back_once_and_adopted_when_it_restores(self):
        developer = Developer(repo(RICH))
        stage = self.stage()
        out = stage.restore_design(free_core(developer, on=True), result_of(FLAT))
        self.assertEqual(out.repository['public/index.html'], RICH)
        self.assertEqual(len(developer.told), 1)
        self.assertIn('the section "menu" was removed', developer.told[0][0]['message'])
        self.assertTrue(stage.record['design_loss']['sent_back'])

    def test_an_answer_that_restores_nothing_is_not_adopted(self):
        stage = self.stage()
        before = result_of(FLAT)
        out = stage.restore_design(free_core(Developer(repo(FLAT + ' ')), on=True), before)
        self.assertIs(out, before)
        self.assertIn('restored nothing', stage.record['returns'][0]['rejected'])

    def test_an_answer_the_gates_refuse_is_not_adopted(self):
        stage = self.stage()
        before = result_of(FLAT)
        core = free_core(Developer(repo(RICH)), on=True)
        core.executor = SimpleNamespace(execute=lambda **kw: report(False))
        self.assertIs(stage.restore_design(core, before), before)

    def test_without_the_flag_the_loss_is_only_recorded(self):
        developer, stage = Developer(), self.stage()
        before = result_of(FLAT)
        self.assertIs(stage.restore_design(free_core(developer, on=False), before), before)
        self.assertEqual(developer.told, [])
        self.assertTrue(stage.record['design_loss']['lost'])


class TheReviewStageRunsThem(unittest.TestCase):
    """The real wiring: crew_review.run after the engine's loop, on the real worker job for the correction."""

    def test_the_design_check_runs_after_the_review_on_a_free_page(self):
        developer = Developer(repo(RICH))
        core = free_core(developer, on=True)
        core.site_crew_review = CR.ReviewStage(routed_gateway())
        out = CR.run(core, result_of(FLAT))
        self.assertEqual(out.repository['public/index.html'], RICH)
        self.assertEqual(core.site_crew_review.record['result'], 'replaced')

    def test_a_refused_design_return_is_corrected_in_the_worker_job_before_it_is_dropped(self):
        broken = PAGE_V2.replace('<body class="wood">', '<body class="wood BROKEN">')
        with mock.patch.object(ReviewEngine, 'design_safe_repair', True, create=True):
            h, _, outcome, _ = run_worker(reviews=(review('fix', [FINDING]), review()), repairs=(broken, PAGE_V2))
        self.assertEqual(outcome, 'ready')
        self.assertEqual(version(committed(h)['index.html']), 'V2')
        returns = evidence(h)['returns']
        self.assertTrue(returns[0]['rejected'])
        self.assertTrue(returns[1]['correction'])


def report(passed, *failures):
    return ExecutionReport(passed, failures, 'log')


class ARefusedReturnIsCorrectedOnce(unittest.TestCase):
    def refused_then(self, on, *answers):
        developer = Developer(*answers)
        core = core_for(developer)
        core.design_safe_repair = on
        core.executor = SimpleNamespace(execute=lambda *, repository, spec: report(
            'BROKEN' not in repository['index.html'], *(() if 'BROKEN' not in repository['index.html'] else
                                                        (AcceptanceFailure('AC-X', 'the menu link is dead', ''),))))
        stage = CR.ReviewStage(routed_gateway())
        stage.record.update(returns=[])
        verdict, result = review('fix', [FINDING]), SimpleNamespace(repair_rounds=0)
        adopted, _, _ = stage._return(core, None, {'index.html': PAGE_V1}, verdict, result)
        self.assertFalse(adopted)
        return stage, developer, stage._correct(core, None, verdict, result)

    BROKEN = {'index.html': PAGE_V2.replace('wood', 'BROKEN')}

    def test_the_developer_gets_its_version_back_with_what_the_gates_said(self):
        stage, developer, (adopted, candidate, _) = self.refused_then(True, self.BROKEN, {'index.html': PAGE_V2})
        self.assertTrue(adopted)
        self.assertEqual(candidate['index.html'], PAGE_V2)
        told = ' '.join(f['message'] for f in developer.told[1])
        self.assertIn('the menu link is dead', told)
        self.assertTrue(stage.record['returns'][1]['correction'])

    def test_a_correction_the_gates_refuse_changes_nothing_and_there_is_no_second(self):
        second = {'index.html': self.BROKEN['index.html'] + ' '}
        stage, developer, (adopted, _, _) = self.refused_then(True, self.BROKEN, second)
        self.assertFalse(adopted)
        self.assertEqual(stage._correct(SimpleNamespace(design_safe_repair=True), None, {}, None), (False, None, None))

    def test_without_the_flag_there_is_no_correction(self):
        _, developer, (adopted, _, _) = self.refused_then(False, self.BROKEN)
        self.assertFalse(adopted)
        self.assertEqual(len(developer.told), 1)


if __name__ == '__main__':
    unittest.main()
