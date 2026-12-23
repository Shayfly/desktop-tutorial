"""The code writer's tools (OMNI_CODEGEN_TOOLS, omni_prod/codegen_tools.py): run the product, read the errors, look at the
screenshots and edit, before the gates.

Everything on the path is real: the worker job (worker_tasks._run_live_build_job) or the AutonomousProductEngine, the
architect, generator and repairer agents, the routed gateway on the owner's stage plan (ranking, exact caps, the vision
filter, the attempt recorder), the production chain (investor_app._verification_executor) and the remote sandbox client
with its request policy. The stubs: the model provider (Provider, scripted by prompt), the sandbox's HTTP endpoint
(Runner: it validates the request like sandbox_service and really runs the product's tests, preview start and behavioural
plan; only the two browser scripts answer canned, with a picture made of the page's bytes) and the job's database.
"""
from __future__ import annotations

import base64
import copy
import dataclasses
import hashlib
import io
import json
import os
import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from omni_prod import autonomous_agents as AA
from omni_prod import codegen_tools as CT
from omni_prod import investor_app
from omni_prod.agentic_repair import ACTION_SCHEMA, AgenticRepairAgent
from omni_prod.attempt_ledger import TaskTaggedGateway
from omni_prod.autonomous_core import AutonomousProductEngine
from omni_prod.behavior_acceptance import BehaviorAcceptanceExecutor, find_in_chain
from omni_prod.build_control import BuildCancelled, BuildControl, BuildDeadline
from omni_prod.build_control import install as install_build_control
from omni_prod.model_policy import ModelUsePolicy
from omni_prod.model_router import RoutingPolicy
from omni_prod.pricing import OWNER_ACCOUNT_ID, codegen_tools
from omni_prod.provider_usage import ProviderUsage
from omni_prod.routed_gateway import RoutedModelGateway
from omni_prod.stage_routing import MEASUREMENT_PLAN, StagePlan
from omni_prod.vision_models import accepts_images
from tests.test_behavior_acceptance_in_build import NO_LOGIN_SCOPE, repository
from tests.test_m3_preview_logic import BuildHarness
from tests.test_sandbox_callers_real_policy import StubRunner
from tests.test_stage_routing import _catalog

SANDBOX = {'OMNI_SANDBOX_RUNNER_URL': 'http://sandbox.invalid', 'OMNI_SANDBOX_SHARED_SECRET': 'x' * 40,
           'OMNI_MIN_QUALITY_SCORE': '0'}
SPEC = {'title': 'Bookings', 'summary': 'add, list and cancel bookings', 'stack': ['python'],
        'requirements': [{'id': 'R1', 'text': 'bookings are kept', 'kind': 'functional', 'mandatory': True}],
        'acceptance': [{'id': f'A{i}', 'requirement_id': 'R1', 'text': f'criterion {i}'} for i in (1, 2, 3)]}
FORM = '<h1>Bookings</h1><form><input name=n><button>Add</button></form>'
ROWS = '<table>' + ''.join(f'<tr><td>booking {i}</td><td><button>cancel</button></td></tr>' for i in range(1, 12)) + '</table>'
TEST = ('import unittest\n\n\nclass T(unittest.TestCase):\n    def test_title(self):\n'
        '        self.assertIn("Bookings", open("app.py").read())\n')


def product(bug: bool) -> dict:
    repo = repository(bug)
    repo['app.py'] = repo['app.py'].replace(FORM, FORM + ROWS)
    manifest = json.loads(repo['.omni/project.json'])
    manifest['verify'] = [{'name': 'unit tests', 'argv': ['python', '-m', 'unittest', 'discover', '-s', 'tests'],
                           'acceptance_ids': ['A1', 'A2', 'A3']}]
    return {**repo, '.omni/project.json': json.dumps(manifest), 'tests/test_app.py': TEST}


def edit(old, new, path='app.py'):
    return {'action': 'edit', 'edits': [{'path': path, 'old': old, 'new': new}]}


FIX = edit('BUG = True', 'BUG = False')
RUN, LOOK, SUBMIT = {'action': 'run'}, {'action': 'look', 'question': 'is the list readable?'}, {'action': 'submit', 'note': 'fixed the date rule'}
SEEN = {'seen': {'desktop': ['booking 3'], 'mobile': ['Bookings']}, 'answer': 'yes',
        'findings': [{'picture': 'mobile', 'visible_text': 'booking 3', 'problem': 'the row touches the screen edge',
                      'change': 'add 16px of side padding to the table'}]}


class Provider:
    """The model provider, the only model double: the answer by system prompt, every call logged as it was sent."""
    steps: list = []
    looks: list = []
    log: list = []
    first: dict = {}
    tokens = (20_000, 1_000)

    def __init__(self, endpoint):
        self.endpoint, self.last_usage = endpoint, None
        self.last_response_model, self.last_finish_reason = endpoint.model, 'end_turn'

    @classmethod
    def script(cls, *steps, looks=(), first=None, tokens=(20_000, 1_000)):
        cls.steps, cls.looks, cls.log, cls.tokens = list(steps), list(looks), [], tokens
        cls.first = first if first is not None else product(bug=True)

    def complete_json(self, **kw):
        system = kw['system']
        if system.startswith(AA._ARCHITECT_BASE):
            role, answer = 'architect', SPEC
        elif system.startswith(AA._GENERATOR_BASE):
            role, answer = 'generator', {'files': [{'path': p, 'content': t} for p, t in self.first.items()]}
        elif system == CT.TOOLS_SYSTEM:
            role, answer = 'step', self.steps.pop(0) if self.steps else {'action': 'search', 'pattern': 'nothing'}
        elif system == CT.LOOK_SYSTEM:
            role, answer = 'look', self.looks.pop(0)
        elif system.startswith(AA._REPAIR_BASE):
            role, answer = 'repairer', {'files': [{'path': 'app.py', 'content': product(bug=False)['app.py']}]}
        else:
            role, answer = 'other', {'findings': [], 'score': 90, 'summary': 'fine', 'category_marks': []}
        self.log.append({'role': role, 'model': self.endpoint.model, 'effort': self.endpoint.effort, **kw})
        self.last_usage = ProviderUsage(provider='p', model=self.endpoint.model, external=True, request_id=None,
                                        request_id_source=None, response_id=None, input_tokens=self.tokens[0],
                                        output_tokens=self.tokens[1], cached_tokens=None, provider_reported_cost_usd=None,
                                        usage_reported=True)
        if isinstance(answer, BaseException):
            raise answer
        return copy.deepcopy(answer)

    @classmethod
    def roles(cls):
        return [c['role'] for c in cls.log]

    @classmethod
    def sent(cls, role):
        return [c for c in cls.log if c['role'] == role]


def shot(repo: dict, viewport: str) -> bytes:
    return b'\x89PNG\r\n\x1a\n' + hashlib.sha256((viewport + repo['app.py']).encode()).digest() * 8


class Runner(StubRunner):
    """The runner's endpoint (StubRunner: the real request policy, the real processes); the visual check also returns its
    screenshot, and a page that says OVERFLOW gets the horizontal-overflow finding."""
    down = False

    def __call__(self, req, timeout=None):
        if self.down:
            raise TimeoutError('sandbox down')
        response = super().__call__(req, timeout)
        sent = self.requests[-1]
        if not sent['build_id'].startswith('visual-'):
            return response
        viewport, repo = sent['argv'][-1], sent['repository']
        found = [{'kind': 'h_overflow', 'at': 'table', 'detail': '40px'}] if 'OVERFLOW' in repo['app.py'] else []
        out = ('OMNI_VISUAL_SHOT ' + base64.b64encode(shot(repo, viewport)).decode() + '\nOMNI_VISUAL_QA '
               + json.dumps({'findings': found, 'controls': 3, 'text_elements': 9}) + '\n')

        class Resp(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *a): return False
        return Resp(json.dumps({'returncode': 0, 'stdout': out, 'stderr': ''}).encode())

    def chains(self) -> int:
        """How many times a product entered the sandbox (each chain starts with its own tests, t1)."""
        return sum(1 for r in self.requests if r['build_id'] == 't1')


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


class Jobs:
    def __init__(self):
        self.events, self.cancel = [], False

    def add_event(self, build_id, kind, message):
        self.events.append(message)

    def checkpoint(self, build_id):
        return self.cancel


def gateway():
    gw = RoutedModelGateway(ranked=_catalog(), primary=None, fallback=(),
                            routing_policy=RoutingPolicy(minimum_quality=70, prefer_cost=True),
                            policy=ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True,
                                                  external_budget_usd=Decimal('25'), max_external_calls_per_build=100),
                            gateway_factory=Provider, transient_retries=0)
    gw.stage_plan = StagePlan(dict(MEASUREMENT_PLAN))
    return gw


OWNER_REQUEST = {'user_id': OWNER_ACCOUNT_ID, 'economics_quote': {'components': {'llm_maximum_usd': '25'}}}


class Case(unittest.TestCase):
    def build(self, *steps, looks=(), first=None, flag='owner', request=OWNER_REQUEST, tokens=(20_000, 1_000), clock=None,
              used=0.0, transform=None, before=None, rounds=0, plan_governed=False):
        """The real engine over the real chain, with the tools installed exactly as the worker installs them."""
        Provider.script(*steps, looks=looks, first=first, tokens=tokens)
        self.runner, self.jobs = Runner(), Jobs()
        clock = clock or Clock()
        with mock.patch.dict(os.environ, {**SANDBOX, 'OMNI_CODEGEN_TOOLS': flag}), \
                mock.patch('omni_prod.remote_sandbox.request.urlopen', self.runner):
            gw = self.gateway = gateway()
            control = BuildControl.owner_staged(self.jobs, 'bld_1', clock=clock, used_seconds=used)
            chain = investor_app._verification_executor(None)
            find_in_chain(chain, BehaviorAcceptanceExecutor).scope = NO_LOGIN_SCOPE
            engine = self.engine = AutonomousProductEngine(
                architect=AA.ArchitectAgent(TaskTaggedGateway(gw, 'architecture')),
                generator=AA.GeneratorAgent(TaskTaggedGateway(gw, 'codegen')),
                repairer=AA.RepairAgent(TaskTaggedGateway(gw, 'repair')), executor=chain, max_repair_rounds=rounds)
            if transform:
                engine.repository_transform = transform
            install_build_control(engine, gw, control)
            CT.install(engine, request=request, gateway=gw, control=control, prompt='bookings', clock=clock,
                       plan_governed=plan_governed)
            if before:
                before(self)
            self.result = engine.build('bookings')
        self.ev = CT.evidence_of(engine).get('codegen_tools')
        return self.result

    def bound(self, **limits):
        self.gateway.policy = dataclasses.replace(self.gateway.policy, **limits)


class TheWriterRunsAndFixes(Case):
    def test_it_reads_the_failure_fixes_it_and_the_gates_pass_in_round_0(self):
        result = self.build(FIX, RUN, LOOK, SUBMIT, looks=[SEEN])
        self.assertEqual((result.status, result.repair_rounds), ('ready', 0))
        self.assertIn('BUG = False', result.repository['app.py'])
        first = json.loads(Provider.sent('step')[0]['user'])['failures']
        self.assertEqual(first[0]['acceptance_id'], 'BEHAVIOR')                # what the real behavioural plan said
        self.assertIn('HTTP 400', first[0]['evidence'])
        self.assertEqual((self.ev['status'], self.ev['stop'], self.ev['first_failures'], self.ev['best_failures']),
                         ('IMPROVED', 'submitted', 1, 0))
        self.assertEqual(self.runner.chains(), 3)       # the first version, the fixed one, and the gates from the start

    def test_without_the_tools_the_same_first_version_fails_round_0(self):
        result = self.build(flag='off')
        self.assertEqual(result.status, 'failed')
        self.assertIsNone(self.ev)

    def test_the_result_of_a_run_and_of_a_look_reach_the_writer(self):
        self.build(FIX, RUN, LOOK, SUBMIT, looks=[SEEN])
        history = json.loads(Provider.sent('step')[3]['user'])['history']
        ran, looked = history[1]['result'], history[2]['result']
        self.assertEqual((ran['passed'], ran['screenshots'], ran['runs_left']), (True, ['desktop', 'mobile'], 2))
        self.assertEqual(looked['findings'][0]['change'], 'add 16px of side padding to the table')

    def test_the_look_sends_this_versions_two_screenshots_to_a_vision_model_and_steps_go_to_the_code_writer(self):
        self.build(FIX, RUN, LOOK, SUBMIT, looks=[SEEN])
        (look,) = Provider.sent('look')
        self.assertTrue(accepts_images(look['model']))
        fixed = {'app.py': self.result.repository['app.py']}
        self.assertEqual(list(look['images']), [shot(fixed, 'desktop'), shot(fixed, 'mobile')])
        (written,) = Provider.sent('generator')
        for step in Provider.sent('step'):
            self.assertEqual((step['model'], step['effort']), (written['model'], written['effort']))
            self.assertEqual(step['max_tokens'], CT.STEP_MAX_TOKENS)
            self.assertNotIn('images', {k for k, v in step.items() if v})

    def test_every_step_and_tool_call_is_in_the_evidence_with_its_cost(self):
        self.build(FIX, RUN, LOOK, SUBMIT, looks=[SEEN])
        self.assertEqual([s['action'] for s in self.ev['steps']], ['edit', 'run', 'look', 'submit'])
        self.assertEqual([(t['tool'], t['by'], t['status']) for t in self.ev['tools']],
                         [('run', 'platform', 'FAIL'), ('run', 'writer', 'PASS'), ('look', 'writer', 'OK')])
        self.assertTrue(all(Decimal(s['cost_usd']) > 0 for s in self.ev['steps']))
        self.assertGreater(Decimal(self.ev['tools'][2]['cost_usd']), 0)
        records = [r for r in self.gateway.recorder.records if r.kind == 'provider_call']
        added = sum(r.metered_cost_usd for r in records[2:])                   # after the architect and the first write
        self.assertEqual(Decimal(self.ev['model_cost_usd']), added)
        json.dumps(self.ev)

    def test_a_first_version_that_stays_the_best_is_delivered_as_it_was_written(self):
        result = self.build(SUBMIT, first=product(bug=False))
        self.assertEqual((result.status, self.ev['status']), ('ready', 'KEPT_FIRST'))
        self.assertEqual(result.repository, product(bug=False))

    def test_the_tools_find_nothing_the_gates_then_skip(self):
        """The version that passed in the tools goes through every gate again, on the build's own chain."""
        self.build(FIX, RUN, SUBMIT)
        gates = [r['build_id'] for r in self.runner.requests][-6:]
        self.assertEqual(gates, ['t1', 'preview-smoke', 'behavior-acceptance', 'browser-probe', 'visual-desktop',
                                 'visual-mobile'])

    def test_the_transform_is_applied_to_what_is_run_and_what_is_delivered(self):
        def transform(repo):
            return {**repo, 'platform.txt': 'placed by the platform'}
        self.build(FIX, SUBMIT, transform=transform)
        self.assertEqual(self.ev['status'], 'IMPROVED')
        self.assertTrue(all('platform.txt' in r['repository'] for r in self.runner.requests))
        self.assertIn('platform.txt', self.result.repository)


class OnlyTheBestVersionThatWasRunIsDelivered(Case):
    def test_a_worse_version_is_not_delivered(self):
        self.build(edit('Bookings</h1>', 'Bookings</h1><p>OVERFLOW</p>'), RUN, SUBMIT, first=product(bug=False))
        self.assertEqual(self.ev['status'], 'KEPT_FIRST')
        self.assertNotIn('OVERFLOW', self.result.repository['app.py'])
        self.assertEqual(self.result.status, 'ready')

    def test_the_last_edits_are_run_once_after_the_submit(self):
        self.build(FIX, SUBMIT)
        self.assertEqual([t['by'] for t in self.ev['tools']], ['platform', 'final'])
        self.assertEqual((self.ev['status'], self.result.status), ('IMPROVED', 'ready'))

    def test_an_edit_that_could_not_be_run_is_dropped_by_name(self):
        def before(case):
            chains = CT.Session.run

            def run(session, work, by):
                case.runner.down = by == 'final'
                try:
                    return chains(session, work, by)
                finally:
                    case.runner.down = False
            case.enterContext(mock.patch.object(CT.Session, 'run', run))
        with self.assertLogs('omni_prod.codegen_tools', 'ERROR') as logs:
            self.build(FIX, SUBMIT, before=before)
        self.assertEqual(self.ev['status'], 'KEPT_FIRST')
        self.assertEqual(self.ev['dropped_edits']['files'], ['app.py'])
        self.assertIn('CODEGEN_TOOLS_EDITS_DROPPED', '\n'.join(logs.output))
        self.assertIn('BUG = True', self.result.repository['app.py'])

    def test_a_later_edit_that_was_never_run_is_not_delivered_with_the_best_version(self):
        def before(case):
            real = CT.Session.run

            def run(session, work, by):
                case.runner.down = by == 'final'
                try:
                    return real(session, work, by)
                finally:
                    case.runner.down = False
            case.enterContext(mock.patch.object(CT.Session, 'run', run))
        self.build(FIX, RUN, edit('<td>booking 1</td>', '<td>never run</td>'), SUBMIT, before=before)
        self.assertEqual((self.ev['status'], self.result.status), ('IMPROVED', 'ready'))
        self.assertIn('BUG = False', self.result.repository['app.py'])
        self.assertNotIn('never run', self.result.repository['app.py'])
        self.assertIn(self.ev['delivered'], [t['version'] for t in self.ev['tools'] if t['status'] == 'PASS'])

    def test_a_version_worse_than_a_failing_first_write_does_not_replace_it(self):
        self.build(edit('Bookings</h1>', 'Bookings</h1><p>OVERFLOW</p>'), RUN, SUBMIT)
        self.assertEqual((self.ev['first_failures'], self.ev['tools'][1]['failure_count']), (1, 3))   # the overflow, once a viewport
        self.assertEqual((self.ev['status'], self.result.repository), ('KEPT_FIRST', product(bug=True)))

    def test_a_sandbox_that_is_down_at_the_start_leaves_the_first_version_and_says_so(self):
        def before(case):
            real = CT.Session.refine

            def refine(session, spec, initial):
                case.runner.down = True
                try:
                    return real(session, spec, initial)
                finally:
                    case.runner.down = False
            case.enterContext(mock.patch.object(CT.Session, 'refine', refine))
        with self.assertLogs('omni_prod.codegen_tools', 'ERROR'):
            self.build(FIX, SUBMIT, first=product(bug=False), before=before)
        self.assertEqual((self.ev['status'], self.ev['kept'], self.result.status), ('FAILED', 'KEPT_FIRST', 'ready'))
        self.assertEqual(Provider.sent('step'), [])


class TheGuardsOfARepairRoundHold(Case):
    def test_a_weakened_test_is_put_back_and_the_writer_is_told(self):
        self.build(edit('        self.assertIn("Bookings", open("app.py").read())\n', '        pass\n', 'tests/test_app.py'), FIX,
                   SUBMIT)
        self.assertEqual(self.result.repository['tests/test_app.py'], TEST)
        told = json.loads(Provider.sent('step')[1]['user'])['history'][0]['result']
        self.assertEqual(told['applied'], [])
        self.assertIn('tests/test_app.py', told['put_back'][0])
        self.assertEqual(len(self.ev['put_back']), 1)

    def test_a_step_removed_from_the_acceptance_plan_is_put_back(self):
        manifest = json.loads(product(True)['.omni/project.json'])
        manifest['web_saas_acceptance']['personas'][0]['steps'].pop(2)          # the step that fails
        self.build({'action': 'edit', 'files': [{'path': '.omni/project.json', 'content': json.dumps(manifest)}]}, SUBMIT)
        steps = json.loads(self.result.repository['.omni/project.json'])['web_saas_acceptance']['personas'][0]['steps']
        self.assertEqual(len(steps), 5)
        self.assertEqual((self.ev['status'], self.result.status), ('KEPT_FIRST', 'failed'))

    def test_a_path_outside_the_repository_is_refused(self):
        self.build({'action': 'edit', 'files': [{'path': '../evil.py', 'content': 'x = 1\n'}]}, FIX, SUBMIT)
        told = json.loads(Provider.sent('step')[1]['user'])['history'][0]['result']
        self.assertEqual(told['edit_misses'][0]['code'], 'UNSAFE_PATH')
        self.assertEqual(self.result.status, 'ready')


class EveryLimitStopsLoudlyAndKeepsTheBest(Case):
    def test_the_numbers(self):
        self.assertEqual((CT.MAX_STEPS, CT.MAX_RUNS, CT.MAX_LOOKS, CT.LOOP_SECONDS, CT.MIN_SECONDS_LEFT, CT.MAX_COST_USD),
                         (12, 4, 3, 900, 1500, Decimal('3.00')))
        self.assertEqual((CT.KEEP_FOR_THE_BUILD_USD, CT.KEEP_FOR_THE_BUILD_CALLS), (Decimal('5.00'), 40))

    def test_steps(self):
        with self.assertLogs('omni_prod.codegen_tools', 'WARNING') as logs:
            self.build(FIX, RUN)                                                # then it searches for ever
        self.assertEqual(len(Provider.sent('step')), CT.MAX_STEPS)
        self.assertTrue(self.ev['stop'].startswith('steps:'), self.ev['stop'])
        self.assertIn('CODEGEN_TOOLS_STOPPED steps', '\n'.join(logs.output))
        self.assertEqual((self.ev['status'], self.result.status), ('IMPROVED', 'ready'))

    def test_runs(self):
        edits = [edit(f'<td>booking {i}</td>', f'<td>Booking no {i}</td>') for i in range(1, 6)]
        self.build(*[a for e in edits for a in (e, RUN)], SUBMIT, first=product(bug=False))
        by = [t['by'] for t in self.ev['tools']]
        self.assertEqual(by, ['platform', 'writer', 'writer', 'writer', 'final'])
        self.assertIn('Booking no 5', self.result.repository['app.py'])

    def test_looks(self):
        turns = [a for i in range(1, 4) for a in (edit(f'<td>booking {i}</td>', f'<td>Booking no {i}</td>'), RUN, LOOK)]
        seen = {**SEEN, 'seen': {'desktop': ['booking 9'], 'mobile': ['Bookings']}, 'findings': []}
        with mock.patch.object(CT, 'MAX_LOOKS', 2):
            self.build(*turns, SUBMIT, first=product(bug=False), looks=[seen] * 3)
        self.assertEqual((len(Provider.sent('look')), self.ev['looks']), (2, 2))

    def test_money_is_checked_before_the_call_that_would_pass_the_limit(self):
        with self.assertLogs('omni_prod.codegen_tools', 'WARNING'):
            self.build(FIX, RUN, tokens=(100_000, 16_000))                      # 0.72 USD a step
        self.assertTrue(self.ev['stop'].startswith('money:'), self.ev['stop'])
        self.assertEqual(len(Provider.sent('step')), 4)                         # 2.88: a fifth would pass 3.00
        self.assertLessEqual(Decimal(self.ev['model_cost_usd']), CT.MAX_COST_USD)
        self.assertEqual((self.ev['status'], self.result.status), ('IMPROVED', 'ready'))

    def test_the_builds_budget_runs_low_mid_loop_and_the_repair_still_has_its_money(self):
        """The whole build has 7 USD: the loop stops at the remainder, and the repair round after it really runs."""
        breaks = edit('BUG = True', 'BUG = True  # tried')
        with self.assertLogs('omni_prod.codegen_tools', 'WARNING'):
            self.build(breaks, RUN, tokens=(100_000, 5_000), rounds=1,          # 0.5 USD a call
                       before=lambda case: case.bound(external_budget_usd=Decimal('7')))
        self.assertTrue(self.ev['stop'].startswith('build_budget:'), self.ev['stop'])
        steps = Provider.roles().index('repairer')
        spent = sum(r.metered_cost_usd for r in self.gateway.recorder.records if r.kind == 'provider_call'
                    and r.task_type != 'repair')
        self.assertGreaterEqual(Decimal('7') - spent, CT.KEEP_FOR_THE_BUILD_USD)
        self.assertLess(len(Provider.sent('step')), CT.MAX_STEPS)
        self.assertGreater(steps, 2)
        self.assertEqual((self.result.status, self.result.repair_rounds), ('ready', 1))

    def test_a_build_that_starts_with_less_than_the_remainder_gets_no_tools(self):
        for limits, word in (({'external_budget_usd': Decimal('5')}, 'build_budget:'),
                             ({'max_external_calls_per_build': 40}, 'build_calls:')):
            with self.subTest(word):
                self.build(FIX, first=product(bug=False), before=lambda case, limits=limits: case.bound(**limits))
                self.assertEqual(self.ev['status'], 'NOT_RUN')
                self.assertTrue(self.ev['reason'].startswith(word), self.ev['reason'])
                self.assertEqual((Provider.sent('step'), self.result.status), ([], 'ready'))

    def test_loop_time(self):
        clock = Clock()

        def before(case):
            real = Provider.complete_json

            def slow(provider, **kw):
                clock.now += 400 if kw['system'] == CT.TOOLS_SYSTEM else 0
                return real(provider, **kw)
            case.enterContext(mock.patch.object(Provider, 'complete_json', slow))
        self.build(FIX, clock=clock, before=before)
        self.assertTrue(self.ev['stop'].startswith('loop_time:'), self.ev['stop'])
        self.assertEqual(len(Provider.sent('step')), 3)
        self.assertEqual((self.ev['tools'][-1]['by'], self.result.status), ('final', 'ready'))

    def test_a_build_with_too_little_time_left_does_not_start_the_tools(self):
        self.build(FIX, used=5400 - CT.MIN_SECONDS_LEFT + 1, first=product(bug=False))
        self.assertEqual(self.ev['status'], 'NOT_RUN')
        self.assertTrue(self.ev['reason'].startswith('build_time:'), self.ev['reason'])
        self.assertEqual((Provider.roles(), self.runner.chains()), (['architect', 'generator'], 1))

    def test_a_model_that_fails_ends_the_loop_and_keeps_the_best(self):
        self.build(FIX, RUN, *[RuntimeError('provider down')] * 20)       # every route of the plan, however many it has
        self.assertTrue(self.ev['stop'].startswith('model:'), self.ev['stop'])
        self.assertEqual((self.ev['status'], self.result.status), ('IMPROVED', 'ready'))


class AStopOfTheBuildIsNeverSwallowed(Case):
    def test_a_cancel_between_steps_ends_the_build_and_the_evidence_survives(self):
        def before(case):
            real = Provider.complete_json

            def then_cancel(provider, **kw):
                case.jobs.cancel = kw['system'] == CT.TOOLS_SYSTEM
                return real(provider, **kw)
            case.enterContext(mock.patch.object(Provider, 'complete_json', then_cancel))
        with self.assertRaises(BuildCancelled):
            self.build(FIX, RUN, before=before)
        ev = CT.evidence_of(self.engine)['codegen_tools']
        self.assertEqual((ev['status'], len(ev['steps'])), ('STOPPED', 1))
        self.assertIn('BuildCancelled', ev['stop'])

    def test_a_deadline_inside_a_model_call(self):
        clock = Clock()

        def before(case):
            real = Provider.complete_json

            def cut(provider, **kw):
                if kw['system'] == CT.TOOLS_SYSTEM:
                    clock.now += 5400                                           # the build's hard stop passes mid-answer
                    raise TimeoutError('the stream was cut')
                return real(provider, **kw)
            case.enterContext(mock.patch.object(Provider, 'complete_json', cut))
        with self.assertRaises(BuildDeadline):
            self.build(FIX, clock=clock, before=before)
        self.assertEqual(CT.evidence_of(self.engine)['codegen_tools']['status'], 'STOPPED')

    def test_the_builds_own_budget_stop_is_raised_after_the_loop_swallowed_it(self):
        from omni_prod.model_policy import ModelPolicyViolation
        with self.assertRaises(ModelPolicyViolation):
            # the loop's own remainder is set aside here: this is the stop behind it
            with mock.patch.object(CT, 'KEEP_FOR_THE_BUILD_CALLS', -100):
                self.build(FIX, before=lambda case: case.bound(max_external_calls_per_build=2))


class ALookThatDidNotReadThePictures(Case):
    def refused(self, answer):
        with self.assertLogs('omni_prod.codegen_tools', 'ERROR'):
            self.build(FIX, RUN, LOOK, SUBMIT, looks=[answer])
        self.assertEqual(self.ev['tools'][2]['status'], 'REFUSED')
        told = json.loads(Provider.sent('step')[3]['user'])['history'][2]['result']
        self.assertNotIn('findings', told)
        self.assertEqual(self.result.status, 'ready')

    def test_text_that_is_not_on_the_product(self):
        self.refused({**SEEN, 'seen': {'desktop': ['Welcome to our shop'], 'mobile': ['Bookings']}})

    def test_a_picture_it_was_not_given(self):
        self.refused({**SEEN, 'seen': {'desktop': ['booking 3']}})

    def test_only_words_of_the_request(self):
        self.refused({**SEEN, 'seen': {'desktop': ['list'], 'mobile': ['bookings']}, 'findings': []})

    def test_a_finding_tied_to_nothing(self):
        self.refused({**SEEN, 'findings': [{**SEEN['findings'][0], 'visible_text': 'a blue banner'}]})

    def test_a_version_that_was_not_run_is_not_looked_at(self):
        self.build(FIX, LOOK, SUBMIT)
        self.assertEqual(Provider.sent('look'), [])


class WhoGetsTheTools(Case):
    def test_the_flag(self):
        for value, expected in (('owner', True), (' owner ', True), ('off', False)):
            with mock.patch.dict(os.environ, {'OMNI_CODEGEN_TOOLS': value}):
                self.assertIs(codegen_tools(OWNER_ACCOUNT_ID), expected)
                self.assertIs(codegen_tools('usr_someone_else'), False)
        with mock.patch.dict(os.environ, clear=True):
            self.assertIs(codegen_tools(OWNER_ACCOUNT_ID), False)
        for bad in ('all', '1', 'on', 'Owner', ''):
            with mock.patch.dict(os.environ, {'OMNI_CODEGEN_TOOLS': bad}), self.assertRaises(ValueError, msg=bad):
                codegen_tools('usr_someone_else')

    def test_the_founder_list_does_not_widen_it(self):
        with mock.patch.dict(os.environ, {'OMNI_CODEGEN_TOOLS': 'owner', 'OMNI_FOUNDER_ACCOUNT_IDS': 'usr_x'}):
            self.assertIs(codegen_tools('usr_x'), False)

    def not_run(self, words, **kw):
        self.build(first=product(bug=False), **kw)
        self.assertEqual(self.ev['status'], 'NOT_RUN')
        self.assertIn(words, self.ev['reason'])
        self.assertEqual(Provider.roles(), ['architect', 'generator'])

    def test_a_nightly_self_test_and_a_build_without_a_quote(self):
        quote = {'components': {'llm_maximum_usd': '2', 'nightly_selftest': True}}
        self.not_run('nightly self-test', request={**OWNER_REQUEST, 'economics_quote': quote})
        self.not_run('no admission quote', request={'user_id': OWNER_ACCOUNT_ID})

    def test_a_plan_governed_build(self):
        self.not_run('plan-governed', plan_governed=True)

    def install_on(self, core, gw=None):
        with mock.patch.dict(os.environ, {'OMNI_CODEGEN_TOOLS': 'owner'}):
            installed = CT.install(core, request=OWNER_REQUEST, gateway=gw or gateway(), control=None, prompt='')
        self.assertIs(installed, False)
        return core.codegen_tools['reason']

    def test_a_game_a_library_site_and_an_unmeasured_gateway(self):
        from omni_prod import site_content as SC
        core = AutonomousProductEngine(architect=None, generator=None, repairer=None, executor=None)
        core.game_state = {}
        self.assertIn('a game', self.install_on(core))
        del core.game_state
        self.assertIn('no attempt records', self.install_on(core, SimpleNamespace()))
        with mock.patch.object(SC, 'on_route', return_value=True):
            self.assertIn('section library', self.install_on(core))


class TheFlagOff(Case):
    # sha256 of everything the repair loop sent for this scripted round, taken on main 0f6181a3 before the seams were added
    MAIN_REPAIR_ROUND = '32e0c45f3e9e55e001a655ddca385d4685d7bef034defe502810aa7d3c896d35'

    def test_the_repairers_own_round_is_byte_identical_to_main(self):
        self.assertEqual(repair_round_sha(), self.MAIN_REPAIR_ROUND)

    def test_the_engine_and_every_call_are_the_same_with_the_flag_unset_off_or_on_for_another_account(self):
        def sent(**kw):
            self.build(rounds=1, **kw)
            self.assertIs(type(self.engine.generator), AA.GeneratorAgent)
            self.assertNotIn('codegen_tools', vars(self.engine))
            self.assertIsNone(self.ev)
            return ([(c['role'], c['system'], c['user'], c['max_tokens']) for c in Provider.log], self.result.repository,
                    [r['build_id'] for r in self.runner.requests])
        with mock.patch.object(CT, 'install', lambda *a, **k: False):           # the worker of main: no such call
            main = sent()
        self.assertEqual(sent(flag='off'), main)
        self.assertEqual(sent(request={**OWNER_REQUEST, 'user_id': 'usr_someone_else'}), main)
        self.assertEqual([c[0] for c in main[0]], ['architect', 'generator', 'repairer'])


def repair_round_sha() -> str:
    sent = []

    class Gateway:
        accepts_task_tag = accepts_cache_breaks = True
        answers = [{'action': 'read', 'paths': ['a.py']}, {'action': 'dance'}, edit('x = 1', 'x = 2', 'a.py'), SUBMIT]

        def complete_json(self, **kw):
            kw.pop('validate')
            sent.append(kw)
            return self.answers[len(sent) - 1]
    agent = AgenticRepairAgent(Gateway(), fallback=None, max_steps=6)
    out = agent.repair(spec=SimpleNamespace(to_dict=lambda: SPEC), repo_summary={'_repository': {'a.py': 'x = 1\n'}},
                       failures=[{'acceptance_id': 'A1', 'message': 'boom', 'evidence': ''}])
    text = json.dumps([sent, agent.trace, [(p.path, p.content) for p in out]], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()


class TheWorker(unittest.TestCase):
    """The production job installs the tools, and writes their evidence on success and on a failure exit."""

    def run_worker(self, *steps, flag='owner', account=OWNER_ACCOUNT_ID, cancel=False):
        Provider.script(*steps, first=product(bug=True))
        runner, h = Runner(), BuildHarness()
        clean = {k: v for k, v in os.environ.items() if not k.startswith('OMNI_')}
        env = {**clean, **SANDBOX, 'OMNI_RELEASE_POLICY': 'shadow', 'OMNI_STAGE_ROUTING': 'owner', 'OMNI_SKILL_GATES': '0'}
        if flag is not None:
            env['OMNI_CODEGEN_TOOLS'] = flag
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch('omni_prod.remote_sandbox.request.urlopen', runner):
            gw = gateway()
            chain = investor_app._verification_executor(None)
            find_in_chain(chain, BehaviorAcceptanceExecutor).scope = NO_LOGIN_SCOPE
            engine = AutonomousProductEngine(
                architect=AA.ArchitectAgent(TaskTaggedGateway(gw, 'architecture')),
                generator=AA.GeneratorAgent(TaskTaggedGateway(gw, 'codegen')),
                repairer=AA.RepairAgent(TaskTaggedGateway(gw, 'repair')), executor=chain, max_repair_rounds=0)
            h.engine, h.gateway = engine, gw
            h.jobs.request = {**h.jobs.request, 'user_id': account,
                              'economics_quote': {'components': {'llm_maximum_usd': '20.00'}}}
            h.jobs.seconds_since_first_start = lambda build_id: 0.0
            h.jobs.cancel_requested = lambda build_id: cancel and 'step' in Provider.roles()
            outcome = h.run()
        return h.final['evidence_json'], outcome, runner, engine

    def test_the_worker_installs_them_and_keeps_the_evidence(self):
        ev, outcome, runner, engine = self.run_worker(FIX, RUN, SUBMIT)
        self.assertIs(type(engine.generator), CT.ToolUsingGenerator)
        self.assertEqual((ev['codegen_tools']['status'], ev['codegen_tools']['best_failures']), ('IMPROVED', 0))
        self.assertEqual([s['action'] for s in ev['codegen_tools']['steps']], ['edit', 'run', 'submit'])

    def test_a_cancelled_build_keeps_the_evidence(self):
        ev, outcome, _, _ = self.run_worker(FIX, RUN, cancel=True)
        self.assertEqual(outcome, 'cancelled')
        self.assertEqual((ev['codegen_tools']['status'], len(ev['codegen_tools']['steps'])), ('STOPPED', 1))

    def test_off_unset_and_another_account_leave_the_evidence_and_the_calls_alone(self):
        seen = []
        for kw in ({'flag': None}, {'flag': 'off'}):
            ev, _, runner, engine = self.run_worker(**kw)
            self.assertNotIn('codegen_tools', ev)
            self.assertIs(type(engine.generator), AA.GeneratorAgent)
            self.assertNotIn('step', Provider.roles())
            seen.append((sorted(ev), Provider.roles(), [r['build_id'] for r in runner.requests]))
        self.assertEqual(seen[0], seen[1])
        ev, _, _, _ = self.run_worker(account='usr_someone_else')
        self.assertNotIn('codegen_tools', ev)

    def test_an_unknown_value_fails_the_build_loudly(self):
        with self.assertRaises(ValueError) as caught:
            self.run_worker(flag='all')
        self.assertIn('OMNI_CODEGEN_TOOLS', str(caught.exception))
        self.assertEqual(Provider.log, [])


class TheFlagIsNotTurnedOnHere(unittest.TestCase):
    def test_no_worker_file_writes_it(self):
        import pathlib
        root = pathlib.Path(CT.__file__).resolve().parents[1]
        for path in ('infra/worker-host/write-env.sh', 'infra/worker-host/docker-compose.yml', '.github/workflows/deploy-worker.yml'):
            self.assertNotIn('OMNI_CODEGEN_TOOLS', (root / path).read_text(encoding='utf-8'), path)


if __name__ == '__main__':
    unittest.main()
