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
import pathlib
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
from omni_prod.pricing import OWNER_ACCOUNT_ID, codegen_tools, codegen_tools_compact
from omni_prod.provider_usage import ProviderUsage
from omni_prod.routed_gateway import RoutedModelGateway
from omni_prod.stage_routing import MEASUREMENT_PLAN, StagePlan
from omni_prod.model_gateway import ModelHTTPError
from omni_prod.vision_models import accepts_images
from tests.test_behavior_acceptance_in_build import NO_LOGIN_SCOPE, repository
from tests.test_m3_preview_logic import BuildHarness
from tests.test_sandbox_callers_real_policy import StubRunner, validate_command, validate_snapshot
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
    repo['app.py'] = repo['app.py'].replace(FORM, FORM.replace('name=n', 'name=n aria-label=Name') + ROWS)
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
    screenshot, and a page that says OVERFLOW gets the horizontal-overflow finding (each TINY: one that never blocks)."""
    down = False
    ran: dict = {}

    def _once(self, req, timeout):
        """The same command on the same files is a real process once in this module: its builds repeat a few
        products, and that took 261 s of the 570 s the whole regression suite has (CI, 2026-12-23). Every request still passes the
        runner's own checks."""
        sent = json.loads(req.data.decode())
        key = json.dumps([sent['argv'], sent.get('profile'), sent['repository']], sort_keys=True)
        if key not in self.ran:
            self.ran[key] = super().__call__(req, timeout).getvalue()
            return io.BytesIO(self.ran[key])
        validate_snapshot(sent['repository'])
        validate_command(sent['argv'], build_id=sent['build_id'], profile=sent.get('profile', 'default'), repository=sent['repository'])
        self.requests.append(sent)
        return io.BytesIO(self.ran[key])

    def __call__(self, req, timeout=None):
        if self.down:
            raise TimeoutError('sandbox down')
        response = self._once(req, timeout)
        sent = self.requests[-1]
        if not sent['build_id'].startswith('visual-'):
            return response
        viewport, repo = sent['argv'][-1], sent['repository']
        found = [{'kind': 'h_overflow', 'at': 'table', 'detail': '40px'}] if 'OVERFLOW' in repo['app.py'] else []
        found += [{'kind': 'text_small', 'at': f'p{i}', 'detail': '9px'} for i in range(repo['app.py'].count('TINY'))]   # never blocks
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
              used=0.0, transform=None, before=None, rounds=0, earlier=None, hook=None):
        """The real engine over the real chain, with the tools installed exactly as the worker installs them."""
        Provider.script(*steps, looks=looks, first=first, tokens=tokens)
        self.runner, self.jobs = Runner(), Jobs()
        clock = clock or Clock()
        with mock.patch.dict(os.environ, {**SANDBOX, 'OMNI_CODEGEN_TOOLS': flag}), \
                mock.patch('omni_prod.remote_sandbox.request.urlopen', self.runner):
            gw = self.gateway = gateway()
            control = self.control = BuildControl.owner_staged(self.jobs, 'bld_1', clock=clock, used_seconds=used)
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
                       earlier=earlier)
            engine.checkpoint_hook = hook and hook(engine)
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

    def test_more_layout_findings_than_the_list_holds_are_still_counted(self):
        first = product(bug=False)
        first['app.py'] = first['app.py'].replace('Bookings</h1>', 'Bookings</h1><p>' + 'TINY ' * 13 + '</p>')
        self.build(edit('TINY </p>', 'TINY ' * 50 + '</p>'), RUN, SUBMIT, first=first)
        self.assertEqual([t['layout_count'] for t in self.ev['tools']], [26, 124])
        self.assertEqual((self.ev['status'], self.result.status), ('KEPT_FIRST', 'ready'))
        told = json.loads(Provider.sent('step')[2]['user'])['history'][1]['result']
        self.assertEqual((told['layout_count'], len(told['layout_findings'])), (124, 12))

    def test_what_the_security_scan_refuses_is_fixed_in_the_first_write_too(self):
        first = product(bug=False)
        first['.env.example'] = 'STRIPE_SECRET_KEY=\n'
        self.build(edit('STRIPE_SECRET_KEY=\n', '# no keys here\n', '.env.example'), RUN, SUBMIT, first=first)
        self.assertIn('.env.example', json.loads(Provider.sent('step')[0]['user'])['failures'][0]['message'])
        self.assertEqual((self.ev['status'], self.ev['first_failures'], self.ev['best_failures']), ('IMPROVED', 1, 0))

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
        self.assertEqual(len(self.ev['put_back']), 1)                           # and the version that ran had them all
        self.assertEqual((self.ev['status'], self.result.status), ('KEPT_FIRST', 'failed'))

    def test_a_test_the_writer_added_is_guarded_from_then_on(self):
        """Its weakening is put back; a wrong expected value may be fixed, and is counted, as in a repair round."""
        path, line = 'tests/test_new.py', '        self.assertEqual(len("Bookings"), {})\n'
        body = TEST.replace('class T', 'class New').replace('        self.assertIn("Bookings", open("app.py").read())\n', line.format(7))
        right = edit(line.format(7), line.format(8), path)
        self.build({'action': 'edit', 'files': [{'path': path, 'content': body}]}, right, edit(line.format(8), '        pass\n', path),
                   FIX, SUBMIT)
        self.assertEqual(self.result.repository[path], body.replace(', 7)', ', 8)'))
        self.assertEqual((self.ev['test_edits']['counted'], len(self.ev['put_back'])), (1, 1))
        self.assertIn(path, self.ev['put_back'][0])

    def test_what_the_platform_redacts_reaches_the_writer_redacted(self):
        class Transform:
            def __call__(self, repo): return {**repo, 'logo.txt': 'BYTES-OF-THE-LOGO'}
            def redact(self, repo): return {**repo, 'logo.txt': '148ai-asset://logo'}
            def redact_text(self, text): return text.replace('HTTP 400', '<redacted>')
        self.build({'action': 'read', 'paths': ['logo.txt']}, FIX, SUBMIT, transform=Transform())
        said = [c['user'] for c in Provider.sent('step')]
        self.assertIn('148ai-asset://logo', said[1])
        self.assertNotIn('BYTES-OF-THE-LOGO', ''.join(said))
        self.assertIn('<redacted>', said[0])
        self.assertNotIn('HTTP 400', ''.join(said))
        self.assertEqual(self.result.repository['logo.txt'], 'BYTES-OF-THE-LOGO')

    def test_the_warnings_reach_the_writer_redacted(self):
        class Transform:
            def __call__(self, repo): return repo
            def redact(self, repo): return repo
            def redact_text(self, text): return text.replace('THE-LOGO-BYTES', '<redacted>')
        with mock.patch.object(CT, '_warnings', lambda copies, probe: (['SkillGate G11: a link to THE-LOGO-BYTES'], 1)):
            self.build(edit('booking 1<', 'booking one<'), RUN, SUBMIT, first=product(bug=False), transform=Transform())
        said = [c['user'] for c in Provider.sent('step')]
        self.assertIn('a link to <redacted>', said[0])                          # the first message
        self.assertIn('a link to <redacted>', json.loads(said[2])['history'][1]['result']['warnings'][0])
        self.assertNotIn('THE-LOGO-BYTES', ''.join(said))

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
            self.build(FIX, RUN, tokens=(70_000, 16_000))                       # 0.60 USD a step
        self.assertTrue(self.ev['stop'].startswith('money:'), self.ev['stop'])
        # 1.20 spent; the next call may cost 0.60, 0.60 and 0.80 on the plan's three models: together past 3.00
        self.assertEqual(len(Provider.sent('step')), 2)
        self.assertLessEqual(Decimal(self.ev['model_cost_usd']), CT.MAX_COST_USD)
        self.assertEqual((self.ev['status'], self.result.status), ('IMPROVED', 'ready'))

    def test_the_builds_budget_runs_low_mid_loop_and_the_repair_still_has_its_money(self):
        """The whole build has 9 USD: the loop stops at the remainder, and the repair round after it really runs."""
        breaks = edit('BUG = True', 'BUG = True  # tried')
        with self.assertLogs('omni_prod.codegen_tools', 'WARNING'):
            self.build(breaks, RUN, tokens=(100_000, 5_000), rounds=1,          # 0.5 USD a call
                       before=lambda case: case.bound(external_budget_usd=Decimal('9')))
        self.assertTrue(self.ev['stop'].startswith('build_budget:'), self.ev['stop'])
        steps = Provider.roles().index('repairer')
        spent = sum(r.metered_cost_usd for r in self.gateway.recorder.records if r.kind == 'provider_call'
                    and r.task_type != 'repair')
        self.assertGreaterEqual(Decimal('9') - spent, CT.KEEP_FOR_THE_BUILD_USD)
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
        self.assertEqual(len(Provider.sent('step')), 2)                         # 800 s used, and a third takes 400 more
        self.assertEqual((self.ev['tools'][-1]['by'], self.result.status), ('final', 'ready'))

    def test_a_run_is_held_to_the_limits_too(self):
        clock = Clock()

        def before(case):
            real = Provider.complete_json

            def slow(provider, **kw):
                clock.now += 350 if kw['system'] == CT.TOOLS_SYSTEM else 0       # at 700 s a step fits, a run does not
                return real(provider, **kw)
            case.enterContext(mock.patch.object(Provider, 'complete_json', slow))
        self.build(FIX, RUN, SUBMIT, clock=clock, before=before)
        self.assertEqual([t['by'] for t in self.ev['tools']], ['platform', 'final'])

    def test_the_last_run_does_not_start_without_the_builds_time(self):
        clock = Clock()

        def before(case):
            real = Provider.complete_json

            def slow(provider, **kw):
                clock.now += 3700 if kw['system'] == CT.TOOLS_SYSTEM and len(Provider.steps) == 1 else 0
                case.control.progress()                                         # a long answer streams
                return real(provider, **kw)
            case.enterContext(mock.patch.object(Provider, 'complete_json', slow))
        self.build(FIX, SUBMIT, clock=clock, before=before)
        self.assertTrue(self.ev['dropped_edits']['why'].startswith('build_time:'), self.ev['dropped_edits'])
        self.assertEqual([t['by'] for t in self.ev['tools']], ['platform'])

    def test_a_long_run_leaves_time_for_the_gates_and_a_repair_round(self):
        clock = Clock()

        def before(case):
            real = Runner.__call__

            def slow(runner, req, timeout=None):
                response = real(runner, req, timeout)
                clock.now += 700 if runner.requests[-1]['build_id'] == 't1' else 0
                return response
            case.enterContext(mock.patch.object(Runner, '__call__', slow))
        self.build(FIX, RUN, SUBMIT, clock=clock, used=3000, before=before)       # 1700 s left after the first run
        self.assertTrue(self.ev['stop'].startswith('build_time:'), self.ev['stop'])
        self.assertEqual(Provider.sent('step'), [])
        self.assertLess(3000 + clock.now, 4500)                                 # the gates ran and a round could start

    def test_every_fallback_model_is_in_the_reserve(self):
        """Two of the plan's three models fail after they were paid, late in the loop: the ceiling still holds."""
        search = {'action': 'search', 'pattern': 'nothing'}
        with self.assertLogs('omni_prod.codegen_tools', 'WARNING'):
            self.build(*[search] * 5, *[RuntimeError('bad answer')] * 2, search, tokens=(20_000, 16_000))
        self.assertTrue(self.ev['stop'].startswith('money:'), self.ev['stop'])
        self.assertLessEqual(Decimal(self.ev['model_cost_usd']), CT.MAX_COST_USD)
        self.assertEqual(len(Provider.sent('step')), 4)

    def failing(self, *steps, broken=9):
        """Answers that break off inside an accepted stream (HTTP 200, then an error): billed, and asked again."""
        sent = []

        def before(case):
            gw = case.gateway
            gw.transient_retries, gw.sleep = 2, lambda seconds: None
            real = gw._attempt

            def attempt(route, method, kwargs, *a, **k):
                sent.append((gw.stage_ceiling_usd, gw.state.external_spend_usd))
                return real(route, method, kwargs, *a, **k)
            gw._attempt = attempt

        def broke():
            return ModelHTTPError('stream broke', status=503, served=True)
        self.build(*steps, *[broke() for _ in range(broken)], tokens=(5_000, 16_000), before=before)        # 0.34 USD, inside each request's reserve
        return sent

    def test_a_step_that_keeps_breaking_off_cannot_pass_the_money_limit(self):
        """The orchestrator's question on #916: one step with its retries on every model took the stage to 4.66 USD."""
        search = {'action': 'search', 'pattern': 'nothing'}
        with self.assertLogs('omni_prod.codegen_tools', 'WARNING'):
            sent = self.failing(*[search] * 3)
        spent = Decimal(self.ev['model_cost_usd'])
        tried = [r for r in self.gateway.recorder.records if 'transient retry' in (r.selection_reason or '')]
        self.assertGreaterEqual(len(tried), 2)                                  # the retries ran and were billed
        self.assertGreater(spent, Decimal('2'))
        self.assertLessEqual(spent, CT.MAX_COST_USD)
        stage = [s for s in sent if s[0] is not None]
        self.assertTrue(stage)
        self.assertIsNone(self.gateway.stage_ceiling_usd)                       # the rest of the build is not held to it
        self.assertEqual((self.ev['status'], self.result.status), ('KEPT_FIRST', 'failed'))

    def test_the_ceiling_of_a_call_is_the_nearer_of_the_two_limits(self):
        gw = gateway()
        session = CT.Session(core=None, gateway=gw, control=None, prompt='', report={}, chain_factory=None, clock=Clock(), security_scan=None)
        gw.state.external_spend_usd = Decimal('4')
        self.assertEqual(session.ceiling(), Decimal('7'))                       # 25 USD for the build: this stage's 3 are nearer
        gw.policy = dataclasses.replace(gw.policy, external_budget_usd=Decimal('10'))
        self.assertEqual(session.ceiling(), Decimal('5'))                       # 10 USD: the 5 kept for the build are nearer
        session.earlier['cost_usd'] = Decimal('2.50')                           # what an earlier worker used counts
        self.assertEqual(session.ceiling(), Decimal('4.50'))

    def test_a_request_the_limit_refuses_ends_the_stage_and_not_the_build(self):
        with mock.patch.object(CT.Session, 'cannot_start', lambda self, action: ''), \
                mock.patch.object(CT.Session, 'spent', lambda self: Decimal('2.95')), \
                self.assertLogs('omni_prod.codegen_tools', 'WARNING'):
            self.build(FIX, first=product(bug=False))
        self.assertTrue(self.ev['stop'].startswith('money:'), self.ev['stop'])
        self.assertEqual((Provider.sent('step'), self.ev['status'], self.result.status), ([], 'KEPT_FIRST', 'ready'))

    def test_a_look_the_limit_refuses_is_said_to_the_writer(self):
        ceiling, asked = CT.Session.ceiling, []

        def none_left_for_the_look(session):
            asked.append(session.looks)
            return session.gateway.state.external_spend_usd if asked == [0, 1] else ceiling(session)
        with mock.patch.object(CT.Session, 'ceiling', none_left_for_the_look), \
                self.assertLogs('omni_prod.codegen_tools', 'WARNING'):
            self.build(LOOK, SUBMIT, first=product(bug=False), looks=[SEEN])
        self.assertEqual(Provider.sent('look'), [])
        self.assertIn('StageMoney', self.ev['tools'][-1]['detail'])
        told = json.loads(Provider.sent('step')[1]['user'])['history'][0]['result']['error']
        self.assertIn('the look did not start', told)
        self.assertEqual(self.result.status, 'ready')

    def test_a_continuation_is_held_to_the_limit_too(self):
        from omni_prod.output_continuation import ContinuationRefused
        from omni_prod.routed_gateway import _ContinuationLedger
        gw = gateway()
        route, kwargs, option = gw.ranked_routes({'system': '', 'user': 'x', 'max_tokens': 16_000, 'exact_cap': True}, 'codegen')[0]
        ledger = _ContinuationLedger(gw, None, route, 'complete_json', kwargs, 'r', task='codegen', option=option, rank=0,
                                     candidate_set=[], call_id='c')
        asked = dict(system='', user='x', so_far='y', max_tokens=16_000, images=())
        ledger.begin(1, **asked)
        gw.stage_ceiling_usd = gw.state.external_spend_usd + Decimal('0.01')
        with self.assertRaises(ContinuationRefused):
            ledger.begin(2, **asked)

    def test_a_request_that_does_not_fit_the_limit_is_cut_to_what_fits_it(self):
        """The build has 25 USD, the stage has room for 14,000 tokens of an answer: the same model is asked for fewer."""
        from omni_prod.routed_gateway import estimated_cost
        gw = gateway()
        route, kwargs, option = gw.ranked_routes({'system': '', 'user': 'x', 'max_tokens': 16_000, 'exact_cap': True}, 'codegen')[0]
        option = dataclasses.replace(option, quality=gw.task_quality_floor('codegen'))      # as the production catalog ranks it
        self.assertIsNone(gw.fit_to_budget(route, kwargs, option, 'codegen', requested=16_000))
        gw.stage_ceiling_usd = gw.state.external_spend_usd + estimated_cost(option, input_tokens=65, output_tokens=14_000)
        _, cut = gw.fit_to_budget(route, kwargs, option, 'codegen', requested=16_000)
        self.assertGreaterEqual(cut['max_tokens'], gw.MIN_FITTED_OUTPUT['codegen'])
        self.assertLessEqual(cut['max_tokens'], 14_000)

    def test_a_stage_limit_never_raises_the_builds_budget(self):
        gw = gateway()
        for ceiling, expected in ((None, '25'), (Decimal('99'), '25'), (Decimal('3'), '3'), (Decimal('-1'), '0')):
            gw.stage_ceiling_usd = ceiling
            self.assertEqual(gw._call_policy().external_budget_usd, Decimal(expected))
        self.assertEqual(gw.policy.external_budget_usd, Decimal('25'))

    def test_the_call_limit_counts_every_fallback_model_and_no_continuation(self):
        def limits(most, continued=0):
            def before(case):
                case.bound(max_external_calls_per_build=most)
                case.gateway.state.external_calls += continued
                case.gateway.state.continuation_calls += continued
            return before
        for most, continued, status in ((44, 0, 'NOT_RUN'), (45, 0, 'KEPT_FIRST'), (45, 5, 'KEPT_FIRST')):
            with self.subTest(most=most, continued=continued):                  # 2 calls were made before the tools
                self.build(SUBMIT, first=product(bug=False), before=limits(most, continued))
                self.assertEqual(self.ev['status'], status, self.ev)

    def test_the_builds_remainder_counts_the_transient_retries(self):
        def limits(**bounds):
            def before(case):
                case.bound(**bounds)
                case.gateway.transient_retries = 2                              # the router's default
            return before
        # three models, three tries each: 9 calls, and 4.80 USD, above what is kept (2 calls were made before the tools)
        for bounds, status in (({'max_external_calls_per_build': 50}, 'NOT_RUN'), ({'max_external_calls_per_build': 51}, 'KEPT_FIRST'),
                               ({'external_budget_usd': Decimal('9.5')}, 'NOT_RUN'),
                               ({'external_budget_usd': Decimal('11')}, 'KEPT_FIRST')):
            with self.subTest(str(bounds)):
                self.build(SUBMIT, first=product(bug=False), before=limits(**bounds))
                self.assertEqual(self.ev['status'], status, self.ev)

    def test_the_first_run_is_expected_to_be_a_long_one(self):
        for left, status in ((2290, 'NOT_RUN'), (2310, 'KEPT_FIRST')):          # 700 s, then 700 s of gates and 900 s for a repair
            with self.subTest(left=left):
                self.build(SUBMIT, first=product(bug=False), used=5400 - left)
                self.assertEqual(self.ev['status'], status, self.ev)

    def test_a_build_with_too_little_time_left_does_not_start_the_tools(self):
        self.build(FIX, used=5400 - CT.MIN_SECONDS_LEFT + 1, first=product(bug=False))
        self.assertEqual(self.ev['status'], 'NOT_RUN')
        self.assertTrue(self.ev['reason'].startswith('build_time:'), self.ev['reason'])
        self.assertEqual((Provider.roles(), self.runner.chains()), (['architect', 'generator'], 1))

    def test_a_model_that_fails_ends_the_loop_and_keeps_the_best(self):
        self.build(FIX, RUN, *[RuntimeError('provider down')] * 20)       # every route of the plan, however many it has
        self.assertTrue(self.ev['stop'].startswith('model:'), self.ev['stop'])
        self.assertEqual((self.ev['status'], self.result.status), ('IMPROVED', 'ready'))


class AProductTooLargeToEdit(Case):
    def test_no_step_is_paid_for_when_every_edit_would_be_refused(self):
        def platform_files(repo):
            return {**repo, 'assets/platform.txt': 'x' * 8_000_000}
        self.build(FIX, RUN, SUBMIT, first=product(bug=False), transform=platform_files)
        self.assertEqual((self.ev['status'], Provider.sent('step'), self.ev['runs'], self.ev['used']['cost_usd']), ('NOT_RUN', [], 0, '0'))
        self.assertTrue(self.ev['reason'].startswith('size: repository size limit exceeded'), self.ev['reason'])
        self.assertEqual(self.result.status, 'ready')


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

    def test_a_cancel_inside_a_look_is_not_a_failed_look(self):
        def before(case):
            real = BuildControl.before_model_call

            def only_in_the_look(control, task):
                case.jobs.cancel = task == 'review'
                try:
                    return real(control, task)
                finally:
                    case.jobs.cancel = False
            case.enterContext(mock.patch.object(BuildControl, 'before_model_call', only_in_the_look))
            case.gateway.before_call = lambda task: only_in_the_look(case.control, task)
        with self.assertRaises(BuildCancelled):
            self.build(FIX, RUN, LOOK, SUBMIT, looks=[SEEN], before=before)
        self.assertEqual(len(Provider.sent('step')), 3)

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


class WorkerDied(BaseException):
    pass


class AWorkerThatDiesDoesNotRenewTheLimits(Case):
    def die_at_step(self, n):
        """A build whose worker dies inside its n-th step; returns the checkpoint record as the next worker reads it."""
        from omni_prod import build_checkpoint as C
        records = []

        class Writer(C.CheckpointWriter):                         # the real record; only its row in PostgreSQL is a list
            def __call__(writer, stage, payload):
                records.append(json.loads(json.dumps(writer.record(stage, payload))))

        def hook(engine):
            return Writer(pool=None, build_id='bld_1', epoch=0, store=SimpleNamespace(put_bytes=lambda k, d: None), zip_repo=None,
                          contract_fingerprint='c', prompt='bookings', engine=engine, round_snapshots=[])

        def before(case):
            real = Provider.complete_json

            def die(provider, **kw):
                if kw['system'] == CT.TOOLS_SYSTEM and len(Provider.sent('step')) == n - 1:
                    raise WorkerDied
                return real(provider, **kw)
            case.enterContext(mock.patch.object(C, 'completed_paid_calls', lambda *a: {}))
            case.patched = mock.patch.object(Provider, 'complete_json', die)
            case.patched.start()
        try:
            with self.assertRaises(WorkerDied):
                self.build(FIX, RUN, before=before, hook=hook)
        finally:
            self.patched.stop()
        return records

    def test_a_use_that_cannot_be_written_either_is_listed_and_the_build_goes_on(self):
        from omni_prod import build_checkpoint as C

        def writer(engine):
            return C.CheckpointWriter(pool=None, build_id='bld_1', epoch=0, store=None, zip_repo=None, contract_fingerprint='c',
                                      prompt='p', engine=engine, round_snapshots=[])
        for told, wrote in (('ConnectionError: gone', mock.Mock(side_effect=ConnectionError('gone'))),
                            ('no checkpoint', mock.Mock(return_value=False)), ('', mock.Mock(return_value=True))):
            with self.subTest(told), mock.patch.object(C.CheckpointWriter, 'record', side_effect=OSError('storage')), \
                    mock.patch.object(C, 'write_used', wrote), self.assertLogs('omni_prod.build_checkpoint', 'WARNING'):
                w = writer(SimpleNamespace(codegen_tools={'status': 'RUNNING', '_writer': 1}))
                w.last = {'stage': 'spec'}
                w('code', {})
                wrote.assert_called_once_with(None, 'bld_1', 0, {'status': 'RUNNING'})
                self.assertEqual([e['error'] for e in w.errors][:1], ['OSError: storage'])
                self.assertEqual(len(w.errors), 2 if told else 1)
                self.assertIn(told, w.errors[-1]['error'])
                self.assertEqual('codegen_tools' in w.last, not told)
        off = mock.Mock()
        with mock.patch.object(C.CheckpointWriter, 'record', side_effect=OSError('storage')), mock.patch.object(C, 'write_used', off):
            writer(SimpleNamespace())('code', {})
        off.assert_not_called()                                                 # the flag is off: as before

    def test_the_next_worker_goes_on_with_what_is_left(self):
        records = self.die_at_step(3)
        record = records[-2]            # the last one is this test's own unwinding: a killed worker writes no more
        used = record['codegen_tools']['used']
        self.assertEqual((record['stage'], used['steps'], used['runs']), ('spec', 3, 2))
        self.assertGreater(Decimal(used['in_flight_usd']), Decimal('1'))        # the call it died in, on every model
        self.build(FIX, first=product(bug=False), earlier=record['codegen_tools'])
        self.assertEqual((self.ev['status'], self.runner.chains()), ('NOT_RUN', 1))     # no step fits after it: no run is paid for
        with mock.patch.object(CT, 'MAX_COST_USD', Decimal('6')):               # room for a step after the counted call
            self.build(FIX, earlier=record['codegen_tools'])
        spent = Decimal(used['cost_usd']) + Decimal(used['in_flight_usd'])
        self.assertEqual(Decimal(self.ev['used']['cost_usd']), spent + Decimal(self.ev['model_cost_usd']))
        self.assertLessEqual(len(Provider.sent('step')), CT.MAX_STEPS - 3)
        self.assertEqual(self.ev['used']['runs'], 4)                            # the first, the final, and the lost worker's two
        self.assertEqual([w['status'] for w in self.ev['earlier_workers']], ['RUNNING'])
        self.assertEqual(self.result.status, 'ready')

    def test_each_limit_continues(self):
        def earlier(**used):
            return {'status': 'RUNNING', 'used': {'cost_usd': '0', 'in_flight_usd': '0', 'seconds': 0, 'steps': 0, 'runs': 0,
                                                  'looks': 0, **used}}
        # the last two would leave time and money for a run and for no step after it: the sandbox is not used for nothing
        for used, word in (({'steps': 12}, 'steps:'), ({'runs': 4}, 'runs:'), ({'cost_usd': '2'}, 'money:'),
                           ({'seconds': 500, 'longest_run': 20.0}, 'loop_time:')):
            with self.subTest(word):
                self.build(FIX, first=product(bug=False), earlier=earlier(**used))
                self.assertEqual((self.ev['status'], Provider.sent('step')), ('NOT_RUN', []))
                self.assertTrue(self.ev['reason'].startswith(word), self.ev['reason'])
                self.assertEqual(self.runner.chains(), 1)                       # the gates alone
                for key, value in used.items():                                 # and a third worker does not start afresh
                    self.assertEqual(float(self.ev['used'][key]), float(value))
        self.build(FIX, earlier=earlier(steps=11))
        self.assertEqual(len(Provider.sent('step')), 1)
        self.build(FIX, earlier=earlier(seconds=200, longest_run=20.0))         # a measured run of this build, not the estimate
        self.assertEqual(self.ev['status'], 'IMPROVED')
        self.build(FIX, RUN, LOOK, SUBMIT, looks=[SEEN], earlier=earlier(looks=3))
        self.assertEqual(Provider.sent('look'), [])

    def test_the_claim_gives_the_builds_own_earlier_record_only(self):
        from omni_prod.build_checkpoint import codegen_tools_of
        checkpoint = {'codegen_tools': {'used': {'steps': 3}}}
        for decision in ('resume', 'restart'):
            self.assertEqual(codegen_tools_of({'checkpoint': checkpoint, 'recovery': {'decision': decision}}), checkpoint['codegen_tools'])
        self.assertIsNone(codegen_tools_of({'checkpoint': checkpoint, 'recovery': {'decision': 'resume', 'manual': True}}))
        own = {'used': {'steps': 1}}                                              # its own lost worker's, beside the save point it was given
        self.assertEqual(codegen_tools_of({'checkpoint': checkpoint, 'own_codegen_tools': own, 'recovery': {'decision': 'resume', 'manual': True}}), own)
        self.assertIsNone(codegen_tools_of({'checkpoint': None, 'recovery': None}))
        self.assertIsNone(codegen_tools_of(None))


class TheBuildsOwnGatesAreInTheRun(unittest.TestCase):
    def gate(self, cls, **fields):
        made = object.__new__(cls)
        vars(made).update(fields)
        return made

    def test_which_gates_run_here_and_which_are_named(self):
        from omni_prod.build_control import ControlledExecutor
        from omni_prod.click_flow import ClickFlowExecutor
        from omni_prod.g_apple import AppleGateExecutor
        from omni_prod.rtl_verify import RtlVerifyExecutor
        from omni_prod.skill_units.gate import SkillGateExecutor

        class Base:
            pass

        class NewGateExecutor:
            pass
        paid = object()
        inner = self.gate(ControlledExecutor, _inner=Base())
        g10 = self.gate(SkillGateExecutor, _inner=inner, gate='G10', mode='block', last_gate=None)
        rtl = self.gate(RtlVerifyExecutor, _inner=g10, mode='block', last_rtl=None)
        flow = self.gate(ClickFlowExecutor, _inner=rtl, mode='warn', last_check=None)
        new = self.gate(NewGateExecutor, _inner=flow)
        apple = self.gate(AppleGateExecutor, _inner=new, mode='block', gateway=paid, last_apple=None)
        fresh = Base()
        with self.assertLogs('omni_prod.codegen_tools', 'ERROR'):
            chain, copies, not_run = CT._on_top(apple, fresh)
        self.assertEqual([type(c).__name__ for c in copies], ['SkillGateExecutor', 'RtlVerifyExecutor', 'AppleGateExecutor'])
        self.assertIs(chain, copies[-1])
        self.assertIs(vars(copies[0])['_inner'], fresh)
        self.assertIsNone(chain.gateway)                                        # its reviewers are paid calls
        self.assertIs(apple.gateway, paid)                                      # the build's own gate is untouched
        self.assertIs(vars(g10)['_inner'], inner)
        said = '\n'.join(not_run)
        for word in ('model reviews', 'ClickFlow', 'NewGate', 'AppleGate: its two model reviewers'):
            self.assertIn(word, said)
        copies[0].last_gate = {'status': 'NOT_RUN', 'reason': 'no page'}
        self.assertEqual(CT._said_not_run(copies[:2]), ['SkillGate G10: no page',
                                                        'RtlVerify: it starts only on a version with no failure before it'])

    def test_what_each_kind_of_warning_says_and_how_many_there_are(self):
        from omni_prod.a4 import AssetPlanExecutor
        from omni_prod.app_design import AppDesignExecutor
        from omni_prod.platform_icons import PlatformIconsExecutor
        from omni_prod.skill_units.gate import SkillGateExecutor
        failed = {'code': 'LINK_DEAD', 'page': 'app.py#1', 'findings': [{'where': '#a', 'why': 'no such id'}], 'found': 9}
        copies = [
            self.gate(SkillGateExecutor, gate='G11', mode='warn', last_gate={'status': 'fail', 'failures': [failed]}),
            self.gate(SkillGateExecutor, gate='G10', mode='block', last_gate={'status': 'fail', 'failures': [failed]}),
            self.gate(AssetPlanExecutor, mode='warn', last_check={'status': 'fail', 'problems': [
                {'marker': 'img1', 'state': 'not_first', 'why': 'another picture comes first'}]}),
            self.gate(AppDesignExecutor, mode='warn', last_check={'status': 'fail', 'findings_omitted': 3, 'findings': [
                {'code': 'NO_FOCUS', 'where': 'a', 'why': 'no focus state'}]}),
            self.gate(PlatformIconsExecutor, _state=SimpleNamespace(rows=[{'status': 'NO_LINK', 'platform': 'waze'}, {'status': 'OK'}])),
        ]
        probe = {'findings': [{'kind': 'broken_image', 'message': 'hero.jpg'}, {'kind': 'dead_form', 'message': 'a failure, not a warning'}]}
        said, count = CT._warnings(copies, probe)
        self.assertEqual(said, ['SkillGate G11: LINK_DEAD on app.py#1: #a: no such id', 'AssetPlan: not_first img1: another picture comes first',
                                'AppDesign: NO_FOCUS a: no focus state', 'PlatformIcons: the page has no link to waze',
                                'browser: broken_image: hero.jpg'])
        self.assertEqual(count, 9 + 1 + 4 + 1 + 1)

    def test_the_count_before_the_cut_never_reaches_the_builds_gate_evidence(self):
        """The flag off is main: the number a gate keeps for the tools is not in what the build stores."""
        from omni_prod.skill_units import gate as G
        page = {'index.html': '<!doctype html><html><body><h1>Shop</h1>' + '<a href="#no">x</a>' * 7 + '</body></html>'}
        result = G.check('G11', page)
        self.assertEqual([len(f['findings']) < f['found'] for f in result['failures']], [True])
        made = self.gate(G.SkillGateExecutor, _inner=None, gate='G11', mode='warn', last_gate=result)
        kept = G.report(SimpleNamespace(executor=made, gate_modes={'G11': 'warn'}))
        self.assertEqual(kept['G11']['status'], 'fail')
        self.assertNotIn('found', json.dumps(kept))

    def test_an_equal_rank_keeps_the_earlier_failed_version_and_a_clean_one_may_be_improved(self):
        from omni_prod.autonomous_core import AcceptanceFailure as F
        v = lambda *messages, layout=0, warned=0, security=0: {
            'failures': [F(CT.SECURITY_FAILURE_ID, 's')] * security + [F('gate-G10-x', m) for m in messages],
            'layout_count': layout, 'warning_count': warned, 'security': security}
        self.assertFalse(CT.Session._better(v('b'), v('a')))
        self.assertTrue(CT.Session._better(v('a'), v('a', 'b')))
        self.assertTrue(CT.Session._better(v(), v('a')))
        self.assertFalse(CT.Session._better(v('a'), v()))
        self.assertTrue(CT.Session._better(v(), v()))
        self.assertFalse(CT.Session._better(v(layout=1), v()))
        self.assertFalse(CT.Session._better(v(warned=1), v()))
        # the repair rounds never see the security scan: what it refuses is lost, what another gate refuses may be repaired
        self.assertFalse(CT.Session._better(v(security=1), v('a', 'b')))
        self.assertTrue(CT.Session._better(v('a', 'b'), v(security=1)))
        self.assertTrue(CT.Session._better(v(security=1), v('a', security=1)))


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

    def run_worker(self, *steps, flag='owner', account=OWNER_ACCOUNT_ID, cancel=False, first=None, setup=None,
                   compact=None, maximum='20.00'):
        Provider.script(*steps, first=first or product(bug=True))
        runner, h = Runner(), BuildHarness()
        clean = {k: v for k, v in os.environ.items() if not k.startswith('OMNI_')}
        env = {**clean, **SANDBOX, 'OMNI_RELEASE_POLICY': 'shadow', 'OMNI_STAGE_ROUTING': 'owner'}
        if flag is not None:
            env['OMNI_CODEGEN_TOOLS'] = flag
        if compact is not None:
            env['OMNI_CODEGEN_TOOLS_COMPACT'] = compact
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
                              'economics_quote': {'components': {'llm_maximum_usd': maximum}}}
            h.jobs.seconds_since_first_start = lambda build_id: 0.0
            h.jobs.cancel_requested = lambda build_id: cancel and 'step' in Provider.roles()
            if setup:
                setup(h)
            outcome = h.run()
        return h.final['evidence_json'], outcome, runner, engine

    def test_the_worker_installs_them_and_keeps_the_evidence(self):
        ev, outcome, runner, engine = self.run_worker(FIX, RUN, SUBMIT)
        self.assertIs(type(engine.generator), CT.ToolUsingGenerator)
        self.assertEqual((ev['codegen_tools']['status'], ev['codegen_tools']['best_failures']), ('IMPROVED', 0))
        self.assertEqual([s['action'] for s in ev['codegen_tools']['steps']], ['edit', 'run', 'submit'])

    def test_a_run_has_the_gates_the_build_installs_so_a_clean_first_write_is_not_replaced(self):
        """The review of #916, S1: the writer was told `passed` on a version the build then failed on gate-G10-copy_placeholder."""
        spoil = edit('<h1>Bookings</h1>', '<h1>Bookings</h1><p>Lorem ipsum dolor sit amet</p>')
        ev, outcome, _, _ = self.run_worker(spoil, RUN, SUBMIT, first=product(bug=False))
        told = json.loads(Provider.sent('step')[2]['user'])['history'][1]['result']
        self.assertFalse(told['passed'])
        self.assertIn('gate-G10-copy_placeholder', [f['acceptance_id'] for f in told['failures']])
        self.assertTrue(any(t.startswith('ClickFlow') for t in told['not_checked_here']), told['not_checked_here'])
        self.assertEqual((ev['codegen_tools']['status'], ev['codegen_tools']['first_failures'], outcome), ('KEPT_FIRST', 0, 'ready'))
        self.assertEqual(ev['gates']['verification']['failures'], [])

    @staticmethod
    def real_scan(h):
        from omni_prod import worker_tasks
        from omni_prod.security_testing import hostile_repository_scan
        h.run = lambda: worker_tasks._run_live_build_job(
            'bld_1', jobs=h.jobs, platform=h.platform, workspace=h.workspace, components_factory=h.factory,
            quality_fn=lambda **kw: h.quality, security_fn=hostile_repository_scan)

    def test_the_security_scan_after_the_engine_is_in_a_run(self):
        """The delta review of #916, F1: the writer was told `passed`, and the job failed on SECRET_LITERAL app.py."""
        spoil = edit('BUG = False', 'BUG = False\nSTRIPE_SECRET_KEY = os.environ.get("STRIPE_SECRET_KEY", "")')
        ev, outcome, _, _ = self.run_worker(spoil, RUN, SUBMIT, first=product(bug=False), setup=self.real_scan)
        told = json.loads(Provider.sent('step')[2]['user'])['history'][1]['result']
        self.assertEqual((told['passed'], told['is_best_so_far'], told['failures'][0]['acceptance_id']), (False, False, CT.SECURITY_FAILURE_ID))
        self.assertIn('SECRET_LITERAL): app.py', told['failures'][0]['message'])
        self.assertEqual((ev['codegen_tools']['status'], outcome), ('KEPT_FIRST', 'ready'))

    def test_the_scan_in_a_run_is_the_builds_own(self):
        from omni_prod.security_testing import SecurityFinding
        def setup(h):
            h.security = SimpleNamespace(passed=False, findings=(SecurityFinding('NEW_RULE', 'high', 'x.py'),), to_dict=dict)
        ev, _, _, _ = self.run_worker(SUBMIT, first=product(bug=False), setup=setup)
        self.assertEqual(ev['codegen_tools']['tools'][0]['failures'][0]['acceptance_id'], CT.SECURITY_FAILURE_ID)

    def test_a_scan_that_refuses_and_names_nothing_is_still_a_failure(self):
        def setup(h):
            h.security = SimpleNamespace(passed=False, findings=(), to_dict=dict)
        ev, _, _, _ = self.run_worker(SUBMIT, first=product(bug=False), setup=setup)
        first = ev['codegen_tools']['tools'][0]
        self.assertEqual((first['status'], [f['acceptance_id'] for f in first['failures']]), ('FAIL', [CT.SECURITY_FAILURE_ID]))

    def test_more_warnings_do_not_replace_a_clean_first_write_and_the_writer_reads_them(self):
        """The delta review of #916, F2: dead links failed G11 and PRO, which only warn, and the version was delivered."""
        spoil = edit('Bookings</h1>', "Bookings</h1><a href='tel:'>Call</a><a href='#nowhere'>More</a>")
        ev, outcome, _, _ = self.run_worker(spoil, RUN, SUBMIT, first=product(bug=False))
        first = json.loads(Provider.sent('step')[0]['user'])['failures'][-1]
        self.assertNotIn('every check', first['message'])
        self.assertIn('warning(s)', first['message'])
        self.assertIn('SkillGate SHARE', first['evidence'])                     # what the first write itself lacks
        told = json.loads(Provider.sent('step')[2]['user'])['history'][1]['result']
        self.assertTrue(told['passed'])
        self.assertFalse(told['is_best_so_far'])
        self.assertTrue(any(w.startswith('SkillGate G11') for w in told['warnings']), told['warnings'])
        runs = ev['codegen_tools']['tools']
        self.assertGreater(runs[1]['warning_count'], runs[0]['warning_count'])
        self.assertEqual((ev['codegen_tools']['status'], outcome), ('KEPT_FIRST', 'ready'))

    def test_a_warning_past_the_five_a_gate_keeps_is_counted(self):
        dead = ''.join(f"<a href='#no{i}'>More {i}</a>" for i in range(6))
        first = product(bug=False)
        first['app.py'] = first['app.py'].replace('Bookings</h1>', 'Bookings</h1>' + dead)
        ev, _, _, _ = self.run_worker(edit(dead, dead + "<a href='#no6'>More 6</a>"), RUN, SUBMIT, first=first)
        runs = ev['codegen_tools']['tools']
        self.assertEqual([t['status'] for t in runs], ['PASS', 'PASS'])
        self.assertGreater(runs[1]['warning_count'], runs[0]['warning_count'])
        self.assertEqual(ev['codegen_tools']['status'], 'KEPT_FIRST')

    def test_a_gate_that_could_not_run_is_named_to_the_writer(self):
        first = product(bug=False)
        first['app.py'] = first['app.py'].replace('<html', '<HTML_').replace('</html', '</HTML_')
        self.run_worker(SUBMIT, first=first)
        self.assertIn('SkillGate G10: no HTML page', json.loads(Provider.sent('step')[0]['user'])['failures'][-1]['message'])

    def test_an_edit_that_trades_one_failure_for_another_does_not_replace_the_first_write(self):
        first = product(bug=False)
        first['app.py'] = first['app.py'].replace('<h1>Bookings</h1>', '<h1>Bookings</h1><p>Lorem ipsum one</p>')
        ev, _, _, _ = self.run_worker(edit('<p>Lorem ipsum one</p>', '<p>Lorem ipsum two</p>'), RUN, SUBMIT, first=first)
        runs = ev['codegen_tools']['tools']
        self.assertEqual([t['failure_count'] for t in runs], [1, 1])
        self.assertEqual(ev['codegen_tools']['status'], 'KEPT_FIRST')

    def test_a_build_that_ends_before_the_tools_keeps_the_lost_workers_record(self):
        from omni_prod import build_checkpoint
        lost = {'status': 'RUNNING', 'used': {'steps': 3}}
        claim = {'epoch': 1, 'checkpoint': {'codegen_tools': lost}, 'recovery': {'decision': 'restart', 'recovery_attempt': 1}}

        def setup(h):
            h.jobs.fence = lambda *a: None
            h.platform.brain.decide.side_effect = RuntimeError('ends here')
            h.run = lambda: worker_run(h)

        def worker_run(h):
            from omni_prod import worker_tasks
            with mock.patch.object(build_checkpoint, 'read_claim', lambda *a: claim), \
                    mock.patch.object(build_checkpoint, 'FencedBilling', lambda subs, epoch: subs):
                with self.assertRaisesRegex(RuntimeError, 'ends here'):
                    worker_tasks._run_live_build_job('bld_1', jobs=h.jobs, platform=h.platform, workspace=h.workspace,
                                                     components_factory=h.factory, quality_fn=None, security_fn=None,
                                                     attempt_pool=mock.MagicMock())
        ev, _, _, _ = self.run_worker(setup=setup)
        self.assertEqual(ev['codegen_tools'], lost)

    def test_the_worker_hands_the_lost_workers_record_to_the_tools(self):
        from omni_prod import build_checkpoint
        with mock.patch.object(build_checkpoint, 'codegen_tools_of', lambda claim: {'status': 'RUNNING', 'used': {'steps': 12}}):
            ev, _, _, _ = self.run_worker(FIX)
        self.assertEqual(ev['codegen_tools']['status'], 'NOT_RUN')
        self.assertTrue(ev['codegen_tools']['reason'].startswith('steps:'))

    def test_a_cancelled_build_keeps_the_evidence(self):
        ev, outcome, _, _ = self.run_worker(FIX, RUN, cancel=True)
        self.assertEqual(outcome, 'cancelled')
        self.assertEqual((ev['codegen_tools']['status'], len(ev['codegen_tools']['steps'])), ('STOPPED', 1))

    def test_the_admitted_3_usd_budget_takes_the_compact_mode(self):
        ev, _, _, _ = self.run_worker(FIX, RUN, SUBMIT, compact='owner', maximum='3.00')
        self.assertEqual((ev['codegen_tools']['mode'], ev['codegen_tools']['status']), ('compact', 'IMPROVED'))
        self.assertEqual(ev['codegen_tools']['limits']['build_budget_usd'], '3.00')

    def test_an_unknown_compact_value_fails_before_a_paid_call(self):
        with self.assertRaises(ValueError) as caught:
            self.run_worker(compact='all')
        self.assertIn('OMNI_CODEGEN_TOOLS_COMPACT', str(caught.exception))
        self.assertEqual(Provider.log, [])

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


def production_floors(gw) -> None:
    """The test catalog with each model's own output floor, read from the catalog the worker host ships."""
    path = pathlib.Path(CT.__file__).resolve().parents[1] / 'infra/worker-host/model-catalog.json'
    floors = {m['name']: m.get('min_output_tokens', 0) for m in json.loads(path.read_text(encoding='utf-8'))}
    gw.ranked = tuple(dataclasses.replace(m, min_output_tokens=floors[m.endpoint.name]) for m in gw.ranked)


class ABuildOfThreeDollarsGetsTheCompactTools(Case):
    """OMNI_CODEGEN_TOOLS_COMPACT=owner on a build of 3 USD or less: the real engine, gateway budget code and checks."""

    def small(self, *steps, usd='3', compact='owner', before=None, **kw):
        def bind(case):
            case.gateway.bind_budget(Decimal(usd))
            if before:
                before(case)
        flags = {} if compact is None else {'OMNI_CODEGEN_TOOLS_COMPACT': compact}
        with mock.patch.dict(os.environ, flags):
            return self.build(*steps, before=bind, **kw)

    def spent_outside_the_repair(self) -> Decimal:
        return sum((r.metered_cost_usd for r in self.gateway.recorder.records if r.kind == 'provider_call'
                    and r.task_type != 'repair'), Decimal('0'))

    def test_without_the_compact_mode_no_tool_starts(self):
        for compact in (None, 'off'):
            with self.subTest(compact=compact):
                self.small(FIX, compact=compact, first=product(bug=False))
                self.assertEqual(self.ev['status'], 'NOT_RUN')
                self.assertTrue(self.ev['reason'].startswith('build_budget:'), self.ev['reason'])
                self.assertIn('5.00 USD are kept', self.ev['reason'])
                self.assertNotIn('mode', self.ev)

    def test_it_runs_looks_and_fixes_inside_its_limits_and_says_the_mode(self):
        result = self.small(FIX, RUN, LOOK, SUBMIT, looks=[SEEN])
        self.assertEqual((result.status, self.ev['status'], self.ev['mode']), ('ready', 'IMPROVED', 'compact'))
        limits = self.ev['limits']
        self.assertEqual({k: limits[k] for k in ('steps', 'runs', 'looks', 'cost_usd', 'kept_usd', 'step_max_tokens',
                                                 'build_budget_usd')},
                         {'steps': 4, 'runs': 2, 'looks': 1, 'cost_usd': '0.60', 'kept_usd': '1.35',
                          'step_max_tokens': 8000, 'build_budget_usd': '3'})
        self.assertEqual({c['max_tokens'] for c in Provider.sent('step')}, {8000})
        self.assertEqual((len(Provider.sent('look')), self.ev['stop']), (1, 'submitted'))

    def test_four_steps_two_runs_and_one_look(self):
        edits = [edit(f'<td>booking {i}</td>', f'<td>Booking no {i}</td>') for i in (1, 2)]
        search = {'action': 'search', 'pattern': 'nothing'}
        with self.assertLogs('omni_prod.codegen_tools', 'WARNING'):
            self.small(edits[0], RUN, edits[1], RUN, search, first=product(bug=False), tokens=(5_000, 500))
        self.assertEqual(len(Provider.sent('step')), 4)
        self.assertEqual([t['by'] for t in self.ev['tools']], ['platform', 'writer', 'final'])
        self.assertTrue(self.ev['stop'].startswith('steps: 4'), self.ev['stop'])
        self.assertIn('Booking no 2', self.result.repository['app.py'])
        seen = {**SEEN, 'seen': {'desktop': ['booking 9'], 'mobile': ['Bookings']}, 'findings': []}
        self.small(LOOK, edits[0], RUN, LOOK, first=product(bug=False), looks=[seen] * 2, tokens=(5_000, 500))
        self.assertEqual((len(Provider.sent('look')), self.ev['looks']), (1, 1))

    def test_the_stage_stops_at_its_limit_and_the_repair_after_it_still_runs(self):
        breaks = edit('BUG = True', 'BUG = True  # tried')
        search = {'action': 'search', 'pattern': 'nothing'}
        with self.assertLogs('omni_prod.codegen_tools', 'WARNING'):
            result = self.small(breaks, search, search, tokens=(20_000, 6_000), rounds=1)      # 0.20 USD a step
        self.assertTrue(self.ev['stop'].startswith('money:'), self.ev['stop'])
        self.assertIn('the limit of 0.60 USD', self.ev['stop'])
        self.assertEqual(len(Provider.sent('step')), 2)
        self.assertLessEqual(Decimal(self.ev['model_cost_usd']), Decimal('0.60'))
        self.assertIn('repairer', Provider.roles())
        self.assertGreaterEqual(Decimal('3') - self.spent_outside_the_repair(), Decimal('1.35'))
        self.assertEqual((result.status, result.repair_rounds), ('ready', 1))

    def test_the_per_request_ceiling_still_refuses_what_does_not_fit(self):
        """One try of one route is reserved; billed retries and the other routes are held by the ceiling alone."""
        def before(case):
            case.gateway.transient_retries, case.gateway.sleep = 2, lambda seconds: None
        broken = [ModelHTTPError('stream broke', status=503, served=True) for _ in range(9)]
        with self.assertLogs('omni_prod.codegen_tools', 'WARNING'):
            self.small({'action': 'search', 'pattern': 'x'}, *broken, tokens=(5_000, 8_000), before=before)   # 0.18 USD a try
        tried = [r for r in self.gateway.recorder.records if 'transient retry' in (r.selection_reason or '')]
        self.assertGreaterEqual(len(tried), 1)
        self.assertLessEqual(Decimal(self.ev['model_cost_usd']), Decimal('0.60'))
        self.assertGreater(Decimal(self.ev['model_cost_usd']), Decimal('0.30'))
        self.assertIsNone(self.gateway.stage_ceiling_usd)

    def test_only_one_try_of_the_first_route_is_reserved(self):
        """With the router's 2 retries, one try (0.24) fits what is left above the 1.35 kept; three (0.72) would not."""
        def before(case):
            case.gateway.transient_retries = 2
            case.gateway.state.external_spend_usd = Decimal('1.00')     # spec and first write of a real build, and more
        self.small(SUBMIT, first=product(bug=False), before=before)
        self.assertEqual((self.ev['status'], len(Provider.sent('step'))), ('KEPT_FIRST', 1))
        gw = gateway()
        gw.bind_budget(Decimal('3'))
        session = CT.Session(core=None, gateway=gw, control=None, prompt='', report={}, chain_factory=None, clock=Clock(),
                             security_scan=None, compact=True)
        self.assertEqual([r.endpoint.name for r in session.routes('step')], ['anthropic-claude-opus-5-6'])
        self.assertEqual(session.reserve('step'), Decimal('0.240256'))         # 20,064 x 4 + 8,000 x 20, per million
        self.assertEqual(session.reserve_with_retries('step'), Decimal('0.240256'))
        self.assertEqual(session.ceiling(), Decimal('0.60'))
        gw.state.external_spend_usd = Decimal('1.40')
        self.assertEqual(session.ceiling(), Decimal('1.65'))                   # the 1.35 kept is nearer than 1.40 + 0.60

    def test_the_catalogs_own_floor_raises_the_8000(self):
        """The shipped catalog gives the code writer's first model a floor of 12,000 output tokens: it is what a step costs."""
        for usd, fits in (('3', True), ('1.65', True), ('1.60', False)):
            with self.subTest(usd=usd):
                gw = gateway()
                production_floors(gw)
                gw.bind_budget(Decimal(usd))
                session = CT.Session(core=None, gateway=gw, control=None, prompt='', report={}, chain_factory=None,
                                     clock=Clock(), security_scan=None, compact=True)
                self.assertEqual(session.reserve('step'), Decimal('0.320256'))
                self.assertIs(session.reserve('step') <= session.limits.cost_usd, fits)
        self.small(FIX, RUN, SUBMIT, before=lambda case: production_floors(case.gateway))
        self.assertEqual({c['max_tokens'] for c in Provider.sent('step')}, {12000})
        self.assertEqual((self.result.status, self.ev['status']), ('ready', 'IMPROVED'))

    def test_above_3_usd_and_with_a_large_budget_nothing_changes(self):
        self.small(FIX, usd='3.01', first=product(bug=False))
        self.assertEqual(self.ev['status'], 'NOT_RUN')
        self.assertIn('5.00 USD are kept', self.ev['reason'])

        def sent(compact):
            self.small(FIX, RUN, LOOK, SUBMIT, usd='25', compact=compact, looks=[SEEN])
            ev = {k: v for k, v in self.ev.items() if k not in ('seconds', 'used', 'tools', 'steps')}
            return ([(c['role'], c['system'], c['user'], c['max_tokens']) for c in Provider.log], ev, self.result.repository)
        self.assertEqual(sent('owner'), sent(None))

    def test_a_large_build_that_continues_nearly_spent_stays_large(self):
        from omni_prod.build_checkpoint import carry_budget
        for total, spent, compact in (('25', '22.50', False), ('3', '1.20', True)):
            with self.subTest(total=total):
                gw = gateway()
                gw.bind_budget(Decimal(total))
                gw.prior_metered = {'calls': 4, 'metered_usd': Decimal(spent), 'unknown_calls': 0, 'unknown_exposure_usd': Decimal('0')}
                carry_budget(gw, {'external_calls': 4, 'metered_usd': Decimal(spent)})
                self.assertEqual(CT.build_budget_usd(gw), Decimal(total))
                self.assertIs(CT.limits_for(gw, True).compact, compact)

    def test_the_flag(self):
        for value, expected in (('owner', True), ('off', False)):
            with mock.patch.dict(os.environ, {'OMNI_CODEGEN_TOOLS_COMPACT': value}):
                self.assertIs(codegen_tools_compact(OWNER_ACCOUNT_ID), expected)
                self.assertIs(codegen_tools_compact('usr_someone_else'), False)
        with mock.patch.dict(os.environ, clear=True):
            self.assertIs(codegen_tools_compact(OWNER_ACCOUNT_ID), False)
        for bad in ('all', '1', 'on', ''):
            with mock.patch.dict(os.environ, {'OMNI_CODEGEN_TOOLS_COMPACT': bad}), self.assertRaises(ValueError, msg=bad):
                codegen_tools_compact('usr_someone_else')


class TheFlagIsTurnedOnInOnePlace(unittest.TestCase):
    def test_only_the_worker_host_turns_it_on(self):
        # The owner 2026-12-23: on for his account, in infra/worker-host/write-env.sh (tests/test_game_worker_host.py holds its value).
        root = pathlib.Path(CT.__file__).resolve().parents[1]
        for path in ('infra/worker-host/docker-compose.yml', '.github/workflows/deploy-worker.yml'):
            self.assertNotIn('OMNI_CODEGEN_TOOLS', (root / path).read_text(encoding='utf-8'), path)
        # the compact mode is turned on nowhere: it is the owner's step
        self.assertNotIn('OMNI_CODEGEN_TOOLS_COMPACT', (root / 'infra/worker-host/write-env.sh').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
