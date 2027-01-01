"""The website crew on the code builder: one pipeline, the crew as its first stage (the owner, 2026-12-14: "the design crew
must be in EVERY build ... Unify the routes into ONE route, done properly"; PR 1 of the chief architect's Option C).

The REAL worker job (worker_tasks._run_live_build_job, every install between site_content.install and g_apple.install,
the real G-APPLE gate and its ContractArchitect), a REAL AutonomousProductEngine whose architect and generator are the real
ArchitectAgent and GeneratorAgent, each behind TaskTaggedGateway over the REAL RoutedModelGateway (its ranking, budget
authorization, attempt recorder and `validate` hook: the seam rule). The only double is the provider's answer, scripted by
system prompt, and the engine's verification loop: the engine writes the spec and generates the code, then returns a
canned result (no sandbox here) -- what is asserted is what the architect and the generator were given.

The prompt is the owner's real brief (tests/fixtures/image_subject_bld_85c75f5d.json, prompt_sha256 16a5cb13...): an app
(stored reservations, three forms, a language switch) that the content route refuses as `not_content_only`.

  1  the route stays legacy / not_content_only and exactly ONE director call happens, before the architect's
  2  the spec carries DESIGN-BRIEF and a DESIGN-CONTRACT whose fingerprint is the gate's and the crew's (the relock reaches
     the spec through every architect wrapper the worker installs)
  3  the generator's input holds the brief's idea and not the old contract's rules block; the architect's prompt neither
  4  another account, or the flag off: no director call, and the spec, the architect's input and the generator's input are
     byte-identical to origin/main 21c86859's (MAIN_*: computed by this same harness on that commit)
  5  a brief refused twice fails the build as site_content_invalid with the reason; no architect call, no fallback
  6  a resumed build: zero director calls, the gate holds the stored brief's contract
  7  a game gets no crew
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import unittest
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from omni_prod import autonomous_agents as AA
from omni_prod import site_content as SC
from omni_prod import worker_tasks as W
from omni_prod.attempt_ledger import TaskTaggedGateway
from omni_prod.autonomous_core import AutonomousProductEngine, ExecutionReport
from omni_prod.g_apple import contract as GC
from omni_prod.model_policy import ModelUsePolicy
from omni_prod.model_router import RoutingPolicy
from omni_prod.routed_gateway import RoutedModelGateway
from omni_prod.site_content import art_director as AD
from omni_prod.site_content import crew_stage as CS
from omni_prod.site_content import design_brief as DB
from omni_prod.site_content import free_page_skills as FPK
from omni_prod.site_content.agents import BRIEF_REQUIREMENT as CONTENT_BRIEF     # the content route's (DESIGN-BRIEF)
from tests.test_m3_preview_logic import BuildHarness
from tests.test_stage_routing import _catalog

BRIEF_REQUIREMENT = CS.REQUIREMENT        # the code crew's own id in the spec (DESIGN-BRIEF-CODE): review B1 of a76040ab
ROOT = Path(__file__).resolve().parent.parent
FIXTURE = json.loads((ROOT / 'tests' / 'fixtures' / 'image_subject_bld_85c75f5d.json').read_text(encoding='utf-8'))
PROMPT = FIXTURE['prompt']
OWNER_ID = 'usr_GCWlMxENgr9vpwph'           # pricing.owner_account (CLAUDE.md section 6)
CREW_ON = {'OMNI_SITE_LIBRARY': 'on', 'OMNI_SITE_CREW': 'owner', 'OMNI_SITE_CREW_CODE': 'owner',
           'OMNI_APPLE_COMPLETION': 'on'}
# The same harness run on origin/main 21c86859 (no crew_stage; OMNI_SITE_CREW_CODE is unknown there), with the crew's env
# set, unset, off and for another account (all five runs gave the same four values): sha256 of the canonical JSON of the
# spec the engine built, of the architect's model input, of the generator's model input, and of the site_route evidence.
MAIN_SPEC = 'b4a82acd18de3b6076ea189a25945c4dbf457006ca7423aa7826891440c6cfd9'
MAIN_ARCHITECT_INPUT = '266cea828e66ce326b1107a665ce7feb4e49d044bc2957c9e67d1690ad1fd5b0'
MAIN_GENERATOR_INPUT = '713582a87dbe961273d5752f996d98706cddcdf5f11b1e57bc3e0cb690c6e288'
MAIN_SITE_ROUTE = '92412f54884d630e23255388db006dc0ff4d44abebae8ee3c2491053145819f3'
# the architect chain the worker builds for the owner's brief, outermost first: the design contract's (g_apple.install,
# last), the app states rule, the gates' rules, the customer's facts, then the crew's around the model architect
WRAPPERS = ['ContractArchitect', 'AppStatesArchitect', 'GateRulesArchitect', 'FactsArchitect', 'CrewSpecArchitect',
            'ArchitectAgent']

SCREENS = ['עמוד ראשי', 'תפריט המסעדה', 'הזמנת שולחן', 'אירועים וקבוצות', 'גלריה', 'הסיפור והכשרות', 'צור קשר', 'נגישות',
           'פרטיות']
IDEA = 'הדף נראה כמו לוח עץ של מאפייה בבוקר, כי גבינות ממחלבות בוטיק בגליל הן הסיבה שבאים לכאן'


def code_brief(**changes) -> dict:
    """A brief the code profile accepts for the owner's brief: the colours the customer stated (the Design line's whole
    palette, as the contract uses it) are kept; the accent and the fonts are the director's."""
    brief = {'schema': DB.SCHEMA, 'idea': IDEA, 'quote': 'גבינות ממחלבות בוטיק בגליל', 'direction': 'warm',
             'palette': {'primary': '#fffdd0', 'accent': '#f4c27a', 'background': '#6b4226', 'ink': '#fce9e9'},
             'fonts': {'display': 'Frank Ruhl Libre', 'body': 'Assistant'},
             'sections': [{'key': k, 'goal': f'המבקר מבין מה יש בדף {k} תוך שנייה'} for k in SCREENS],
             'signature': 'פס עץ דק עם שם המחלבה מתחת לכל מנה מהגליל',
             'voice': 'משפחה שמבשלת בבית ומדברת אל האורחים בגובה העיניים, חם וקצר',
             'not': ['לא אתר של רשת מזון מהיר', 'לא דף קר של מספרים בלבד']}
    brief.update(changes)
    return brief


ARCHITECT_SPEC = {'title': 'קמח וחמאה', 'summary': 'אתר מסעדה עם הזמנת שולחן', 'stack': ['python', 'fastapi'],
                  'requirements': [{'id': 'R1', 'text': 'הזמנת שולחן נשמרת', 'kind': 'functional', 'mandatory': True}],
                  'acceptance': [{'id': 'A1', 'requirement_id': 'R1', 'text': 'POST /reserve returns 201'}]}


class Provider:
    """The provider's answer (the only double), by system prompt. Every call is logged with its role and its input."""
    log: list = []
    briefs: list = []

    def __init__(self, endpoint):
        self.endpoint = endpoint
        self.last_usage = None
        self.last_response_model = endpoint.model
        self.last_finish_reason = 'end_turn'

    @classmethod
    def reset(cls, briefs=()):
        cls.log, cls.briefs = [], [copy.deepcopy(b) for b in briefs]

    def complete_json(self, **kw):
        system = kw['system']
        if system == AD.CODE_SYSTEM:
            role = 'art_director_correction' if 'instruction' in kw['user'] else 'art_director'
        elif system.startswith(AA._ARCHITECT_BASE):   # the prompt of a build is the base + the skills chosen for its kind (skill_selection)
            role = 'architect'
        elif system.startswith(AA._GENERATOR_BASE) or system == FPK.writer_prompt():      # the free page's writer has its own prompt
            role = 'generator'
        else:
            raise AssertionError(f'an unexpected model call: {system[:80]!r}')
        self.log.append({'role': role, 'user': kw['user'], 'endpoint': self.endpoint.name})
        if role == 'architect':
            return copy.deepcopy(ARCHITECT_SPEC)
        if role == 'generator':
            return {'files': [{'path': 'app.py', 'content': 'print(1)\n'}]}
        if not self.briefs:
            raise AssertionError(f'no scripted answer for {role}')
        return copy.deepcopy(self.briefs.pop(0) if len(self.briefs) > 1 else self.briefs[0])


def routed_gateway():
    return RoutedModelGateway(ranked=_catalog(), primary=None, fallback=(),
                              routing_policy=RoutingPolicy(minimum_quality=70, prefer_cost=True),
                              policy=ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True,
                                                    external_budget_usd=Decimal('50'), max_external_calls_per_build=100),
                              gateway_factory=Provider, transient_retries=0)


class SpecEngine(AutonomousProductEngine):
    """The real engine; its build writes the spec (the architect chain the worker installed) and generates the code (the
    generator chain), then stops: what follows is the sandbox's, not this test's."""

    def build(self, prompt, resume=None):
        self.seen_prompt = prompt
        self.resumed = resume
        if resume is not None:                 # the engine's own resume skips the architect (autonomous_core._build)
            if resume.stage != 'spec':
                raise AssertionError('only a spec checkpoint is resumed here')
            self.spec = resume.spec
        else:
            self.spec = self.architect.create_spec(prompt)
        self.generator.generate(self.spec)
        report = ExecutionReport(passed=True, failures=(), build_log='log', tests_executed=1)
        return SimpleNamespace(status='ready', spec=self.spec, repository={'app.py': 'print(1)\n'}, repair_rounds=0,
                               report=report)


class Store:
    """Object storage as the worker reads it (put_bytes / get_bytes)."""

    def __init__(self):
        self.objects = {}

    def put_bytes(self, key, data):
        self.objects[key] = bytes(data)

    def get_bytes(self, key):
        return self.objects[key]


class ClaimPool:
    """The database as the worker's resume path reads it: the build_jobs row of a build the owner retries from a source
    build's spec checkpoint (evidence_json.resume_from, the manual claim: build_checkpoint.read_claim). Every other query
    (the attempt ledger, the earlier workers' cost, the execution plan) reads an empty table."""

    def __init__(self, checkpoint, source='bld_src'):
        self.row = (0, None, None, {'build_id': source, 'checkpoint': checkpoint})
        self.queries = []

    def connection(self):
        from contextlib import nullcontext
        return nullcontext(self)

    def transaction(self):
        from contextlib import nullcontext
        return nullcontext(self)

    def cursor(self):
        from contextlib import nullcontext
        return nullcontext(self)

    def execute(self, sql, params=None):
        self.queries.append(sql)
        row = self.row if 'resume_from' in sql else None
        return SimpleNamespace(fetchone=lambda: row, fetchall=lambda: [], rowcount=0)


def spec_checkpoint(engine, store, source='bld_src'):
    """The spec checkpoint the REAL writer (build_checkpoint.CheckpointWriter) records for a build that wrote its spec."""
    from omni_prod import build_checkpoint as C
    writer = C.CheckpointWriter(pool=None, build_id=source, epoch=0, store=store, zip_repo=None, contract_fingerprint=None,
                                prompt=engine.seen_prompt, engine=engine, round_snapshots=[])
    with mock.patch.object(C, 'completed_paid_calls', return_value={'count': 1, 'calls': []}):
        return writer.record('spec', {'spec': engine.spec})


def run_worker(*, account=OWNER_ID, env=CREW_ON, briefs=(code_brief(),), request=None, raises=None, resume_from=None,
               prompt=None):
    """The production worker job on the owner's brief; returns (harness, engine, outcome). The build's model budget is the
    owner's real ceiling's order (20 USD; the harness's own 1 USD does not hold a 16,000-token director reservation).
    `resume_from=(store, checkpoint)`: the worker resumes from that spec checkpoint through its own claim path."""
    Provider.reset(briefs)
    h = BuildHarness()
    gw = routed_gateway()
    engine = SpecEngine(architect=AA.ArchitectAgent(TaskTaggedGateway(gw, 'architecture')),
                        generator=AA.GeneratorAgent(TaskTaggedGateway(gw, 'codegen')),
                        repairer=AA.RepairAgent(TaskTaggedGateway(gw, 'repair')),
                        executor=h.engine.executor, max_repair_rounds=1, repair_ceiling=1)
    h.engine, h.gateway = engine, gw
    h.jobs.request = {**h.jobs.request, 'user_id': account, 'prompt': prompt or PROMPT,
                      'economics_quote': {'components': {'llm_maximum_usd': '20.00'}}, **(request or {})}
    clean = {k: v for k, v in os.environ.items() if not k.startswith(('OMNI_SITE_', 'OMNI_APPLE_', 'OMNI_GATE_'))}
    run = h.run
    if resume_from is not None:
        store, checkpoint = resume_from
        h.workspace.storage = store
        h.pool = ClaimPool(checkpoint)
        run = lambda: W._run_live_build_job(                                          # noqa: E731
            'bld_1', jobs=h.jobs, platform=h.platform, workspace=h.workspace, components_factory=h.factory,
            quality_fn=lambda **kw: h.quality, security_fn=lambda repo: h.security, attempt_pool=h.pool)
    from contextlib import ExitStack
    with ExitStack() as stack:
        stack.enter_context(mock.patch.dict(os.environ, {**clean, **env}, clear=True))
        if resume_from is not None:       # the attempt ledger's tables are PostgreSQL's (test_crash_resume_pg), not this seam
            stack.enter_context(mock.patch.object(W, '_persist_build_attempts', lambda *a, **k: None))
        if raises is None:
            outcome = run()
        else:
            outcome = None
            with unittest.TestCase().assertRaises(raises):
                run()
    return h, engine, outcome


def sha(value) -> str:
    text = value if isinstance(value, str) else json.dumps(value, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def chain(engine) -> list:
    out, node = [], engine.architect
    while node is not None:
        out.append(node)
        node = node.__dict__.get('_inner')
    return out


def roles():
    return [c['role'] for c in Provider.log]


def calls(role):
    return [c for c in Provider.log if c['role'] == role]


class TheFixtureIsTheOwnersBrief(unittest.TestCase):
    def test_the_prompt_is_the_recorded_one(self):
        self.assertEqual(sha(PROMPT), FIXTURE['prompt_sha256'])
        self.assertTrue(FIXTURE['prompt_sha256'].startswith('16a5cb13'))


class OneDirectorCallBeforeTheArchitect(unittest.TestCase):
    """Acceptance 1."""

    def test_the_route_is_the_code_builder_and_the_director_runs_once_first(self):
        h, engine, _ = run_worker()
        self.assertEqual((engine.site_route.route, engine.site_route.reason), ('legacy', 'not_content_only'))
        self.assertEqual(roles(), ['art_director', 'architect', 'generator'])
        crew = SC.report(engine)['crew']
        self.assertEqual((crew['builder'], crew['status'], crew['calls']), ('code', 'applied', 1))
        self.assertEqual(crew['brief'], code_brief())
        self.assertEqual(crew['fingerprint'], DB.fingerprint(code_brief()))
        self.assertTrue(crew['gate_relocked'])
        self.assertEqual(crew['replaced']['rules_block'], True)
        self.assertEqual(crew['screens'], SCREENS)
        self.assertEqual(crew['locked_colours'], {'primary': '#fffdd0', 'background': '#6b4226', 'ink': '#fce9e9'})
        # the director read the customer's words, not their facts, and the approved screens
        said = json.loads(calls('art_director')[0]['user'])
        self.assertIn('גבינות ממחלבות בוטיק בגליל', json.dumps(said, ensure_ascii=False))
        self.assertNotIn('03-555-0100', json.dumps(said, ensure_ascii=False))
        self.assertEqual(said['screens_fixed_order'], SCREENS)
        # the evidence the worker writes carries it
        evidence = h.final['evidence_json']['site_route']
        self.assertEqual(evidence['crew']['contract'], crew['contract'])

    def test_the_director_was_served_on_the_architecture_stage(self):
        _, engine, _ = run_worker()
        director = engine.site_crew_director
        self.assertEqual((director.gateway.task, director.profile, director.system), ('architecture', DB.CODE, AD.CODE_SYSTEM))
        # the seam: the real router recorded the director's call on the architecture stage, with its own cap
        first = [r for r in director.gateway._inner.recorder.records if r.kind == 'provider_call'][0]
        self.assertEqual(first.task_type, 'architecture')
        self.assertEqual(director.usage[0]['max_tokens'], AD.MAX_TOKENS)


class TheSpecNamesTheBriefsContract(unittest.TestCase):
    """Acceptance 2: one contract, from the brief, in the spec, on the gate and in the crew's evidence."""

    def test_the_relock_reaches_the_spec_through_every_wrapper(self):
        _, engine, _ = run_worker()
        spec = engine.spec
        ids = [r.id for r in spec.requirements]
        self.assertIn(BRIEF_REQUIREMENT, ids)
        self.assertNotIn(CONTENT_BRIEF, ids)                    # never the content route's id: its resume reads that
        self.assertIn('DESIGN-CONTRACT', ids)
        crew = SC.report(engine)['crew']
        gate_fp = engine.apple_gate.contract['fingerprint']
        self.assertEqual(gate_fp, crew['contract'])
        self.assertEqual(engine.apple_gate.contract_source, 'art_director')
        self.assertEqual(engine.design_contract['fingerprint'], gate_fp)
        contract = [r for r in spec.requirements if r.id == 'DESIGN-CONTRACT'][0]
        self.assertEqual(contract.text, GC.rules(engine.apple_gate.contract))
        criterion = [a for a in spec.acceptance if a.id == 'DESIGN-CONTRACT'][0]
        self.assertIn(gate_fp, criterion.text)
        self.assertIn('--color-primary: #fffdd0', criterion.text)
        brief = json.loads([r for r in spec.requirements if r.id == BRIEF_REQUIREMENT][0].text.split('\n', 1)[1])
        self.assertEqual(brief, code_brief())
        # every wrapper the worker installed between site_content.install and g_apple.install sits between the
        # contract's architect (outermost) and the crew's (innermost): the relock reached the spec through all of them
        names = [type(n).__name__ for n in chain(engine)]
        self.assertEqual(names, WRAPPERS)

    def test_the_wrappers_this_brief_does_not_install_carry_it_too(self):
        """The customer's outline (page_outline) and a plan's approved criteria (worker_tasks) wrap the architect on other
        briefs: with both added inside the worker's chain, the spec still names the brief's contract and carries the brief."""
        from omni_prod.g_apple import ContractArchitect
        from omni_prod.page_outline import OutlineArchitect
        from omni_prod.worker_tasks import ApprovedCriteriaArchitect
        _, engine, _ = run_worker()
        new = engine.apple_gate.contract
        old = GC.build(PROMPT)
        from omni_prod import g_apple
        g_apple.relock(engine, old, None)                        # the gate as g_apple.install left it, before the crew
        crew = [n for n in chain(engine) if isinstance(n, CS.CrewSpecArchitect)][0]
        crew.applied = None                                      # a build that has not met its director yet
        inner = engine.architect._inner
        engine.architect = ContractArchitect(ApprovedCriteriaArchitect(OutlineArchitect(
            inner, [('תפריט', 'כל המנות')]), [{'id': 'AC1', 'given_when_then': 'GET / returns 200'}]), old)
        Provider.reset([code_brief()])
        spec = engine.architect.create_spec(PROMPT + '\n\n' + GC.rules(old))
        self.assertEqual(roles(), ['art_director', 'architect'])
        self.assertEqual(engine.apple_gate.contract['fingerprint'], new['fingerprint'])
        self.assertEqual([r.text for r in spec.requirements if r.id == 'DESIGN-CONTRACT'], [GC.rules(new)])
        ids = [r.id for r in spec.requirements]
        for rid in (BRIEF_REQUIREMENT, 'CUSTOMER-PAGE-STRUCTURE', 'APPROVED-AC1'):
            self.assertIn(rid, ids)
        self.assertNotIn(old['fingerprint'], json.dumps(spec.to_dict(), ensure_ascii=False))
        self.assertNotIn(GC.rules(old), calls('architect')[0]['user'])

    def test_a_second_spec_asks_the_director_nothing_more(self):
        _, engine, _ = run_worker()
        first = engine.spec
        again = engine.architect.create_spec(engine.seen_prompt)
        self.assertEqual(roles(), ['art_director', 'architect', 'generator', 'architect'])
        self.assertEqual([r.text for r in again.requirements if r.id in (BRIEF_REQUIREMENT, 'DESIGN-CONTRACT')],
                         [r.text for r in first.requirements if r.id in (BRIEF_REQUIREMENT, 'DESIGN-CONTRACT')])

    def test_the_old_contract_is_nowhere_in_the_spec(self):
        h, engine, _ = run_worker()
        old = SC.report(engine)['crew']['replaced']['contract']
        self.assertIsNotNone(old)
        self.assertNotEqual(old, engine.apple_gate.contract['fingerprint'])
        self.assertNotIn(old, json.dumps(engine.spec.to_dict(), ensure_ascii=False))


class TheGeneratorReadsTheBrief(unittest.TestCase):
    """Acceptance 3."""

    def test_the_generator_and_the_architect_read_the_brief_and_not_the_old_rules_block(self):
        _, engine, _ = run_worker()
        old = GC.build(PROMPT)                                       # the contract g_apple locked from the Design line
        self.assertEqual(SC.report(engine)['crew']['replaced']['contract'], old['fingerprint'])
        generator_input = json.loads(calls('generator')[0]['user'])          # the generator reads the spec as JSON
        architect_input = calls('architect')[0]['user']
        texts = {r['id']: r['text'] for r in generator_input['requirements']}
        brief = json.loads(texts[BRIEF_REQUIREMENT].split('\n', 1)[1])
        self.assertEqual((brief['idea'], brief['quote']), (IDEA, 'גבינות ממחלבות בוטיק בגליל'))
        self.assertEqual([s['key'] for s in brief['sections']], SCREENS)
        self.assertEqual(texts['DESIGN-CONTRACT'], GC.rules(engine.apple_gate.contract))
        whole = json.dumps(generator_input, ensure_ascii=False)
        self.assertNotIn(old['fingerprint'], whole)
        self.assertNotIn(GC.rules(old), '\n'.join(texts.values()))
        self.assertNotIn(GC.rules(old), architect_input)
        self.assertNotIn(old['fingerprint'], architect_input)
        self.assertIn(GC.rules(engine.apple_gate.contract), architect_input)
        self.assertIn(engine.apple_gate.contract['fingerprint'], architect_input)


class WithoutTheCrewNothingChanges(unittest.TestCase):
    """Acceptance 4: another account, the code flag off, the crew flag off -- no director call, and main's bytes."""

    def check_main(self, engine):
        self.assertEqual(roles(), ['architect', 'generator'])
        self.assertNotIn('crew', SC.report(engine))
        got = (sha(engine.spec.to_dict()), sha(calls('architect')[0]['user']), sha(calls('generator')[0]['user']),
               sha(SC.report(engine)))
        self.assertEqual(got, (MAIN_SPEC, MAIN_ARCHITECT_INPUT, MAIN_GENERATOR_INPUT, MAIN_SITE_ROUTE))
        self.assertFalse(any(isinstance(n, CS.CrewSpecArchitect) for n in chain(engine)))

    def test_another_account(self):
        # even one an operator listed as a founder (OMNI_FOUNDER_ACCOUNT_IDS): the crew is the owner's alone (CLAUDE.md s.6)
        _, engine, _ = run_worker(account='usr_someone_else',
                                  env={**CREW_ON, 'OMNI_FOUNDER_ACCOUNT_IDS': f'{OWNER_ID},usr_someone_else'})
        self.check_main(engine)

    def test_the_code_flag_off_or_unset(self):
        for env in ({**CREW_ON, 'OMNI_SITE_CREW_CODE': 'off'},
                    {k: v for k, v in CREW_ON.items() if k != 'OMNI_SITE_CREW_CODE'}):
            with self.subTest(env=env):
                _, engine, _ = run_worker(env=env)
                self.check_main(engine)

    def test_the_crew_flag_off(self):
        _, engine, _ = run_worker(env={**CREW_ON, 'OMNI_SITE_CREW': 'off'})
        self.check_main(engine)

    def test_the_flag_defaults_off_and_an_unknown_value_raises_before_the_engine_is_touched(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('OMNI_SITE_CREW_CODE', None)
            self.assertEqual(SC.crew_code_mode(), 'off')
        for bad in ('all', 'on', 'yes', 'owners'):
            with mock.patch.dict(os.environ, {**CREW_ON, 'OMNI_SITE_CREW_CODE': bad}):
                with self.assertRaises(ValueError, msg=bad):
                    SC.crew_code_mode()
                engine = SpecEngine(architect=object(), generator=object(), repairer=object(), executor=object())
                before = engine.architect
                with self.assertRaises(ValueError, msg=bad):
                    SC.install(engine, prompt=PROMPT, gateway=routed_gateway(), request={'user_id': OWNER_ID})
                self.assertIs(engine.architect, before)
                self.assertNotIn('site_crew_code', vars(engine))


class ARefusedBriefFailsTheBuild(unittest.TestCase):
    """Acceptance 5: one correction, then site_content_invalid with the reason; no architect call, no fallback."""

    def test_a_brief_refused_twice_fails_as_site_content_invalid(self):
        bad = code_brief(quote='משהו שהלקוח לא כתב אף פעם')
        h, engine, _ = run_worker(briefs=[bad], raises=AD.DesignBriefInvalid)
        self.assertEqual(roles(), ['art_director', 'art_director_correction'])        # never a third, never the architect
        self.assertEqual((h.final['target'].name, h.final['error_code']), ('FAILED', 'site_content_invalid'))
        self.assertIn('IDEA_NO_QUOTE', h.final['error_message'])
        crew = h.final['evidence_json']['site_route']['crew']
        self.assertEqual((crew['status'], crew['calls']), ('failed', 2))
        self.assertEqual([p['code'] for p in crew['problems']], ['IDEA_NO_QUOTE'])
        # no fallback: the gate still holds the Design line's contract, nothing of the brief was applied
        self.assertEqual(engine.apple_gate.contract['fingerprint'], GC.build(PROMPT)['fingerprint'])
        self.assertIsNone(getattr(engine, 'site_brief', None))

    def test_one_correction_fixes_a_brief(self):
        bad = code_brief(sections=[{'key': k, 'goal': f'המבקר מבין מה יש בדף {k} תוך שנייה'} for k in reversed(SCREENS)])
        _, engine, _ = run_worker(briefs=[bad, code_brief()])
        self.assertEqual(roles(), ['art_director', 'art_director_correction', 'architect', 'generator'])
        self.assertIn('SECTION_ORDER', calls('art_director_correction')[0]['user'])
        self.assertEqual(SC.report(engine)['crew']['calls'], 2)


class APlatformDefectIsLoud(unittest.TestCase):
    def test_a_brief_the_platform_cannot_read_stops_as_a_render_defect_with_no_call(self):
        from omni_prod.site_content.agents import SiteRenderDefect
        with mock.patch.object(CS, 'stated_colours', side_effect=ValueError('no variant for the word')):
            h, engine, _ = run_worker(raises=SiteRenderDefect)
        self.assertEqual(roles(), [])
        self.assertEqual(h.final['error_code'], 'site_render_defect')
        crew = h.final['evidence_json']['site_route']['crew']
        self.assertEqual((crew['status'], crew['calls']), ('failed', 0))
        self.assertIn('no variant for the word', crew['defect'])

    def test_a_brief_whose_contract_cannot_be_locked_stops_as_a_render_defect(self):
        from omni_prod.g_apple.contract import ContractError
        from omni_prod.site_content.agents import SiteRenderDefect
        with mock.patch.object(DB, 'compile_contract', side_effect=ContractError('moved the primary')):
            h, engine, _ = run_worker(raises=SiteRenderDefect)
        self.assertEqual(roles(), ['art_director'])
        self.assertEqual(h.final['error_code'], 'site_render_defect')
        self.assertEqual(engine.apple_gate.contract['fingerprint'], GC.build(PROMPT)['fingerprint'])


class AResumedBuildAsksNoDirector(unittest.TestCase):
    """Acceptance 6: worker_tasks calls site_content.resume_crew(engine, resume.spec) when it resumes; zero director calls,
    the gate holds the stored brief's contract."""

    def test_the_stored_brief_is_applied_again_with_no_call(self):
        _, first, _ = run_worker()
        spec, fp = first.spec, first.apple_gate.contract['fingerprint']
        Provider.reset([code_brief(fonts={'display': 'Rubik', 'body': 'Heebo'})])      # a second ask would differ
        h = BuildHarness()
        # a fresh worker: the real install chain on a fresh engine, then the resume step the worker runs
        gw = routed_gateway()
        engine = SpecEngine(architect=AA.ArchitectAgent(TaskTaggedGateway(gw, 'architecture')),
                            generator=AA.GeneratorAgent(TaskTaggedGateway(gw, 'codegen')),
                            repairer=AA.RepairAgent(TaskTaggedGateway(gw, 'repair')), executor=h.engine.executor)
        with mock.patch.dict(os.environ, CREW_ON):
            SC.install(engine, prompt=PROMPT, gateway=gw, request={'user_id': OWNER_ID})
            from omni_prod import g_apple
            g_apple.install(engine, prompt=PROMPT, gateway=gw)
        self.assertNotEqual(engine.apple_gate.contract['fingerprint'], fp)          # the Design line's, before the resume
        self.assertTrue(SC.resume_crew(engine, spec))
        self.assertEqual(roles(), [])
        self.assertEqual((engine.apple_gate.contract['fingerprint'], engine.design_contract['fingerprint']), (fp, fp))
        crew = SC.report(engine)['crew']
        self.assertEqual((crew['restored_from_spec'], crew['calls'], crew['contract']), (True, 0, fp))

    def test_the_worker_restores_the_crew_where_it_resumes(self):
        source = (ROOT / 'omni_prod' / 'worker_tasks.py').read_text(encoding='utf-8')
        at = source.index('            resume = loaded.resume\n')
        self.assertIn('site_content.resume_crew(engine, resume.spec, prompt=prompt)', source[at:at + 400])
        self.assertLess(at, source.index('result = engine.build(build_prompt, resume=resume)'))

    def resumed(self, env=CREW_ON):
        """The owner's build wrote its spec (the crew applied), then the worker resumes it from that spec checkpoint: the
        REAL worker job, its claim, the real checkpoint loader, then the resume step at worker_tasks' `resume = loaded.resume`."""
        _, first, _ = run_worker()
        store = Store()
        checkpoint = spec_checkpoint(first, store)
        fp = first.apple_gate.contract['fingerprint']
        h, engine, outcome = run_worker(env=env, briefs=[code_brief(fonts={'display': 'Rubik', 'body': 'Heebo'})],
                                        resume_from=(store, checkpoint))
        self.assertIsNotNone(engine.resumed)                                 # the worker resumed: the engine was told
        self.assertEqual(engine.resumed.stage, 'spec')
        return h, engine, outcome, fp

    def test_the_worker_resumes_with_no_director_call_and_the_gate_relocked(self):
        h, engine, outcome, fp = self.resumed()
        self.assertEqual(outcome, 'ready')
        self.assertEqual(roles(), ['generator'])                             # no director, no architect
        self.assertEqual((engine.apple_gate.contract['fingerprint'], engine.design_contract['fingerprint']), (fp, fp))
        self.assertEqual(engine.apple_gate.contract_source, 'art_director')
        crew = h.final['evidence_json']['site_route']['crew']
        self.assertEqual((crew['status'], crew['restored_from_spec'], crew['calls'], crew['contract'], crew['gate_relocked']),
                         ('applied', True, 0, fp, True))
        self.assertEqual(h.final['evidence_json']['recovery']['manual'], True)

    def test_the_flag_turned_off_in_between_the_spec_still_decides(self):
        h, engine, outcome, fp = self.resumed(env={**CREW_ON, 'OMNI_SITE_CREW_CODE': 'off'})
        self.assertEqual(outcome, 'ready')
        self.assertEqual(roles(), ['generator'])
        self.assertFalse(any(isinstance(n, CS.CrewSpecArchitect) for n in chain(engine)))
        self.assertEqual(engine.apple_gate.contract['fingerprint'], fp)       # the contract the stored spec names
        crew = h.final['evidence_json']['site_route']['crew']
        self.assertEqual((crew['installed'], crew['restored_from_spec'], crew['calls'], crew['gate_relocked']),
                         (False, True, 0, True))

    def test_a_spec_without_a_brief_says_what_the_gate_keeps(self):
        _, engine, _ = run_worker()
        spec = engine.spec
        bare = type(spec).from_dict({**spec.to_dict(), 'requirements': [
            r for r in spec.to_dict()['requirements'] if r['id'] != BRIEF_REQUIREMENT]})
        self.assertFalse(SC.resume_crew(engine, bare))
        crew = SC.report(engine)['crew']
        self.assertEqual((crew['status'], crew['restored_from_spec']), ('resumed_without_brief', False))
        self.assertIn('the gate keeps the contract this run locked from the Design line', crew['note'])
        self.assertIn(engine.design_contract['fingerprint'], crew['note'])

    def test_a_malformed_stored_brief_fails_with_its_reason(self):
        from omni_prod.site_content.agents import SiteRenderDefect
        _, engine, _ = run_worker()
        data = engine.spec.to_dict()
        for r in data['requirements']:
            if r['id'] == BRIEF_REQUIREMENT:
                r['text'] = r['text'].split('\n', 1)[0] + '\n{"idea": '
        with self.assertRaisesRegex(SiteRenderDefect, 'the design brief stored in the spec cannot be read'):
            SC.resume_crew(engine, type(engine.spec).from_dict(data))
        self.assertEqual(SC.report(engine)['crew']['status'], 'failed')

    def test_a_spec_naming_another_contract_is_loud(self):
        from omni_prod.site_content.agents import SiteRenderDefect
        _, engine, _ = run_worker()
        data = engine.spec.to_dict()
        for r in data['requirements']:
            if r['id'] == 'DESIGN-CONTRACT':
                r['text'] = GC.rules(GC.build(PROMPT))
        with self.assertRaisesRegex(SiteRenderDefect, 'names another design contract'):
            SC.resume_crew(engine, type(engine.spec).from_dict(data))

    def test_a_stored_spec_without_a_design_contract_does_not_relock_the_gate(self):
        _, engine, _ = run_worker()
        data = engine.spec.to_dict()
        data['requirements'] = [r for r in data['requirements'] if r['id'] != 'DESIGN-CONTRACT']
        data['acceptance'] = [a for a in data['acceptance'] if a['requirement_id'] != 'DESIGN-CONTRACT']
        before = engine.apple_gate.contract
        from omni_prod import g_apple
        g_apple.relock(engine, GC.build(PROMPT), None)                   # as this run's g_apple.install left it
        held = engine.apple_gate.contract
        with mock.patch.object(CS, 'relock_gate', wraps=CS.relock_gate) as relock:
            self.assertTrue(SC.resume_crew(engine, type(engine.spec).from_dict(data)))
        relock.assert_not_called()
        self.assertIs(engine.apple_gate.contract, held)
        self.assertNotEqual(held['fingerprint'], before['fingerprint'])
        crew = SC.report(engine)['crew']
        self.assertEqual((crew['status'], crew['gate_relocked']), ('applied', False))
        self.assertIn('the stored spec carries no design contract', crew['relock_skipped'])

    def test_a_build_without_the_crew_is_untouched(self):
        engine = SimpleNamespace()
        self.assertFalse(SC.resume_crew(engine, SimpleNamespace(requirements=())))
        self.assertEqual(vars(engine), {})


class AContentRouteResumeIsNotTheCodeCrews(unittest.TestCase):
    """Review B1 of a76040ab (the reviewer's probe, made a test): the content route writes its own brief into its spec
    (agents.BRIEF_REQUIREMENT, DESIGN-BRIEF) and its spec checkpoint is resumable. The worker calls site_content.resume_crew
    on EVERY resume (worker_tasks, `resume = loaded.resume`), so a content-route spec must be left to the content route:
    False, and the engine, the core and the gate untouched -- never validated on the code profile ("unknown key
    'hero_art'"). The content route's own S5 resume (generate(spec)) then restores its brief with no second director."""

    def snapshot(self, engine):
        core = getattr(engine, 'core', engine)
        return ({k: id(v) for k, v in vars(engine).items()}, {k: id(v) for k, v in vars(core).items()},
                {k: id(v) for k, v in vars(core.apple_gate).items()}, dict(core.design_contract))

    def test_a_content_route_spec_resumed_as_the_worker_does(self):
        from tests import test_site_crew_route as CR
        other = CR.brief_for(CR.PROMPT, fonts={'display': 'Frank Ruhl Libre', 'body': 'Heebo'})
        CR.Provider.reset(art_director=[CR.brief_for(CR.PROMPT)], content=[CR.content_for(CR.PROMPT)])
        first, _ = CR.crew_engine(gate=True)
        spec = first.architect.create_spec(CR.PROMPT)
        fp = first.site_route.contract_fp
        ids = [r.id for r in spec.requirements]
        self.assertIn(CONTENT_BRIEF, ids)
        self.assertNotIn(CS.REQUIREMENT, ids)
        for env in ({}, {'OMNI_SITE_CREW_CODE': 'owner'}, {'OMNI_SITE_CREW_CODE': 'off'}):
            with self.subTest(env=env):
                CR.Provider.reset(art_director=[other], content=[CR.content_for(CR.PROMPT)])
                second, _ = CR.crew_engine(gate=True, **env)
                core = getattr(second, 'core', second)
                before = self.snapshot(second)
                with mock.patch.dict(os.environ, {'OMNI_SITE_LIBRARY': 'on', 'OMNI_SITE_CREW': 'owner', **env}):
                    self.assertFalse(SC.resume_crew(second, spec, prompt=CR.PROMPT))      # as worker_tasks calls it
                self.assertEqual(self.snapshot(second), before)
                self.assertNotIn('site_crew_code', vars(core))
                files = {f.path: f.content for f in second.generator.generate(spec)}     # the content route's own resume
                self.assertEqual([c['role'] for c in CR.Provider.log], ['content'])
                self.assertEqual((second.site_route.contract_fp, core.design_contract['fingerprint']), (fp, fp))
                self.assertIn("'Assistant'", files[CR.R.PAGE])


class NoContractCarriedNoRelock(unittest.TestCase):
    """The reviewer's S2: G-APPLE locked no contract (OMNI_APPLE_COMPLETION=off and a Design line of two colours), so no
    ContractArchitect carries one into the spec. The crew's brief must not re-lock the gate to a contract the generator was
    never given: the gate stays as g_apple left it, and the evidence says why."""

    def test_the_gate_is_not_relocked_and_the_evidence_names_the_reason(self):
        import re
        prompt = re.sub(r"palette #fffdd0, #15803d, #6b4226, #dc2626, #7c3aed; requested colour description '[^']*';",
                        'palette #fffdd0, #6b4226;', PROMPT)
        self.assertNotEqual(prompt, PROMPT)
        brief = code_brief(palette={'primary': '#6b4226', 'accent': '#15803d', 'background': '#fffdd0', 'ink': '#2b1a0e'})
        with mock.patch.object(CS, 'relock_gate', wraps=CS.relock_gate) as relock:
            h, engine, outcome = run_worker(env={**CREW_ON, 'OMNI_APPLE_COMPLETION': 'off'}, briefs=[brief], prompt=prompt)
        self.assertEqual(outcome, 'ready')
        self.assertEqual(roles(), ['art_director', 'architect', 'generator'])
        self.assertFalse(engine.design_contract_carried)
        self.assertNotIn('DESIGN-CONTRACT', [r.id for r in engine.spec.requirements])
        relock.assert_not_called()
        self.assertIsNone(engine.apple_gate.contract)                    # the gate judges no tokens it never gave
        self.assertIsNone(engine.design_contract)
        crew = h.final['evidence_json']['site_route']['crew']
        self.assertEqual((crew['status'], crew['gate_relocked']), ('applied', False))
        self.assertEqual(crew['relock_skipped'], CS.NOT_CARRIED)


class AGameGetsNoCrew(unittest.TestCase):
    """Acceptance 7."""

    def test_a_game_build(self):
        engine = SpecEngine(architect=object(), generator=object(), repairer=object(), executor=object())
        engine.game_state = {}
        with mock.patch.dict(os.environ, CREW_ON):
            route = SC.install(engine, prompt=PROMPT, gateway=routed_gateway(), request={'user_id': OWNER_ID})
        self.assertEqual((route.route, route.reason), ('legacy', 'game'))
        self.assertNotIn('site_crew_code', vars(engine))
        self.assertFalse(isinstance(engine.architect, CS.CrewSpecArchitect))


class ARawRequestIsSaid(unittest.TestCase):
    def test_no_approved_brief_no_call_and_the_reason(self):
        engine = SpecEngine(architect=object(), generator=object(), repairer=object(), executor=object())
        with mock.patch.dict(os.environ, CREW_ON):
            SC.install(engine, prompt='אתר למסעדה', gateway=routed_gateway(), request={'user_id': OWNER_ID})
        self.assertEqual(SC.report(engine)['crew']['status'], 'not_run')
        self.assertFalse(isinstance(engine.architect, CS.CrewSpecArchitect))


class TheBriefHasAnOwner(unittest.TestCase):
    def test_the_brief_requirement_is_owned_and_has_no_criterion_to_fail(self):
        from omni_prod.site_content.owners import owner_of
        self.assertEqual(owner_of(BRIEF_REQUIREMENT), 'platform')
        _, engine, _ = run_worker()
        brief = [r for r in engine.spec.requirements if r.id == BRIEF_REQUIREMENT][0]
        self.assertFalse(brief.mandatory)
        self.assertEqual([a.id for a in engine.spec.acceptance if a.requirement_id == BRIEF_REQUIREMENT], [])


class TheCodeProfile(unittest.TestCase):
    def check(self, brief):
        from omni_prod.site_content import facts as Fx
        return DB.validate(brief, sheet=Fx.fact_sheet(PROMPT), offered={k: 'required' for k in SCREENS}, script='hebrew',
                           fixed_order=SCREENS, locked=CS.stated_colours(PROMPT), profile=DB.CODE)

    def test_the_fixture_brief_is_valid_and_the_renderer_switches_are_not_part_of_it(self):
        self.assertEqual(self.check(code_brief()), [])
        for key in ('layout', 'hero_art', 'placement'):
            self.assertIn('SCHEMA_SHAPE', {p['code'] for p in self.check(code_brief(**{key: 'x'}))})

    def test_the_customers_colours_stay(self):
        problems = self.check(code_brief(palette={**code_brief()['palette'], 'background': '#ffffff'}))
        self.assertIn('CUSTOMER_COLOUR_CHANGED', {p['code'] for p in problems})

    def test_every_approved_screen_in_its_order(self):
        problems = self.check(code_brief(sections=code_brief()['sections'][:-1]))
        self.assertIn('SECTION_MISSING', {p['code'] for p in problems})

    def test_an_unknown_profile_raises(self):
        with self.assertRaises(ValueError):
            DB.validate(code_brief(), sheet=None, offered=None, script='hebrew', profile='all')
        with self.assertRaises(ValueError):
            AD.ArtDirector(None, profile='all')


if __name__ == '__main__':
    unittest.main()
