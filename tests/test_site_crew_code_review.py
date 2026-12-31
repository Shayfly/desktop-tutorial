"""The website crew's reviewer on the code builder: the crew LOOKS at what was built (the owner, 2026-12-14: "the design crew
must be in EVERY build ... Unify the routes into ONE route, done properly. High level"; one-route PR 2).

The REAL worker job (worker_tasks._run_live_build_job with every install it makes: the crew's director, G-APPLE, the
design critic, click flow, the skill gates...), a REAL AutonomousProductEngine running its REAL generate-verify-repair loop
(autonomous_core._build) with the real ArchitectAgent, GeneratorAgent and RepairAgent, each behind TaskTaggedGateway over
the REAL RoutedModelGateway (ranking, the vision filter for calls with images, budget authorization, the attempt recorder).
The real VisualQAExecutor takes the screenshots and the real G-APPLE gate judges them.

What is stubbed, and only that:
  * the model provider (Provider: the answer, by system prompt; it records every call, its stage and its images);
  * the sandbox (Sandbox: the inner executor's build/behaviour verdict, and `_run`, the sandbox browser that prints visual
    QA's report and screenshot -- a PNG made from the repository's bytes, so a revised page is a new picture);
  * the database (BuildHarness / ClaimPool, as in tests/test_site_crew_code.py).

The prompt is the owner's real brief (tests/fixtures/image_subject_bld_85c75f5d.json): an app the library refuses.

  1  flag on: one look at the two screenshots visual QA took of the version that passed, against the brief, by a vision
     model on the review stage; a pass ships the version unchanged
  2  a fix is returned to the developer; the revision re-passes the WHOLE chain (sandbox, visual QA, G-APPLE) and replaces
     the result; the reviewer looks again at the new screenshots
  3  at most two returns; a revision that fails a gate is not adopted (the version that passed ships)
  4  the wrong-answer guard: a review that quotes text not on the product, names no picture, is generic, or only repeats
     the request is corrected once and then fails loudly; the build ships the version that passed
  5  the ceilings: six calls, 1.50 USD
  6  flag off, another account, a raw request: zero reviewer calls and byte-identical to main (the four #748 hashes)
  7  a build resumed after its loop ended: zero reviewer calls
"""
from __future__ import annotations

import base64
import copy
import hashlib
import json
import os
import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from omni_prod import autonomous_agents as AA
from omni_prod import design_review as DR
from omni_prod import site_content as SC
from omni_prod import worker_tasks as W
from omni_prod.attempt_ledger import TaskTaggedGateway
from omni_prod.autonomous_core import AcceptanceFailure, AutonomousProductEngine, ExecutionReport
from omni_prod.g_apple import reviewers as GR
from omni_prod.model_policy import ModelUsePolicy
from omni_prod.model_router import RoutingPolicy
from omni_prod.routed_gateway import RoutedModelGateway
from omni_prod.site_content import art_director as AD
from omni_prod.site_content import crew_review as CR
from omni_prod.site_content import page_reviewer as PR
from omni_prod.visual_qa import VisualQAExecutor
from tests.test_m3_preview_logic import BuildHarness
from tests.test_site_crew_code import (ARCHITECT_SPEC, CREW_ON, MAIN_ARCHITECT_INPUT, MAIN_GENERATOR_INPUT, MAIN_SITE_ROUTE,
                                       MAIN_SPEC, OWNER_ID, PROMPT, code_brief, sha)
from tests.test_stage_routing import _catalog

REVIEW_ON = {**CREW_ON, 'OMNI_SITE_CREW_CODE_REVIEW': 'owner'}
PAGE_V1 = ('<!doctype html><html lang="he" dir="rtl"><head><meta name="viewport" content="width=device-width">'
           '<title>קמח וחמאה</title></head><body><header><h1>קמח וחמאה</h1><nav><a href="#menu">תפריט המסעדה</a>'
           '<a href="#book">הזמנת שולחן</a></nav><p>תפריט המבורגר בפינה העליונה</p></header><main><section id="menu"><h2>גבינות מהגליל</h2>'
           '<p>לחם מחמצת אפוי כל בוקר</p></section><section id="book"><button>להזמין שולחן לערב</button></section></main>'
           '</body></html>\n')
PAGE_V2 = PAGE_V1.replace('<body>', '<body class="wood">')
PAGE_V3 = PAGE_V2.replace('<body class="wood">', '<body class="wood grain">')
BROKEN = PAGE_V1.replace('<body>', '<body class="BROKEN">')


def review(verdict='pass', findings=(), seen=None, scores=None, **extra) -> dict:
    out = {'schema': CR.SCHEMA, 'verdict': verdict,
           'scores': scores or ({'identity': 8, 'hierarchy': 7, 'not_a_template': 8} if verdict == 'pass'
                                else {'identity': 4, 'hierarchy': 5, 'not_a_template': 3}),
           'seen': seen if seen is not None else {'desktop': ['לחם מחמצת אפוי כל בוקר', 'קמח וחמאה'],
                                                  'mobile': ['להזמין שולחן לערב']},
           'findings': list(findings)}
    out.update(extra)
    return out


FINDING = {'picture': 'desktop', 'visible_text': 'לחם מחמצת אפוי כל בוקר', 'brief_point': 'signature',
           'problem': 'the wood strip the brief names under every dish is nowhere on the first screen',
           'change': 'draw a thin wood-grain strip under the bread line, in the accent colour, as the brief signature says'}


class Provider:
    """The provider's answer (the only model double), by system prompt; every call logged with its stage and images."""
    log: list = []
    reviews: list = []
    repairs: list = []

    def __init__(self, endpoint):
        self.endpoint = endpoint
        self.last_usage = None
        self.last_response_model = endpoint.model
        self.last_finish_reason = 'end_turn'

    @classmethod
    def reset(cls, reviews=(), repairs=()):
        cls.log, cls.reviews, cls.repairs = [], [copy.deepcopy(r) for r in reviews], list(repairs)

    def complete_json(self, **kw):
        system = kw['system']
        images = kw.get('images') or ()
        if system == AD.CODE_SYSTEM:
            role, answer = 'art_director', code_brief()
        elif system.startswith(AA._ARCHITECT_BASE):   # the prompt of a build is the base + the skills chosen for its kind (skill_selection)
            role, answer = 'architect', copy.deepcopy(ARCHITECT_SPEC)
        elif system.startswith(AA._GENERATOR_BASE):
            role, answer = 'generator', {'files': [{'path': 'index.html', 'content': PAGE_V1}]}
        elif system.startswith(AA._REPAIR_BASE):
            if not self.repairs:
                raise AssertionError('no scripted revision')
            role, answer = 'developer', {'files': [{'path': 'index.html', 'content': self.repairs.pop(0)}]}
        elif system == CR.SYSTEM:
            role = 'reviewer_correction' if 'instruction' in kw['user'] else 'reviewer'
            if not self.reviews:
                raise AssertionError(f'no scripted answer for {role}')
            answer = copy.deepcopy(self.reviews.pop(0))
        elif system.startswith(DR._SYSTEM[:60]):
            role, answer = 'design_critic', {'score': 80, 'summary': 'fine', 'findings': []}
        elif system in GR.SYSTEM.values() or any(system.startswith(v[:60]) for v in GR.SYSTEM.values()):
            role, answer = 'apple_reviewer', {'findings': [], 'category_marks': ['קמח וחמאה']}
        else:
            raise AssertionError(f'an unexpected model call: {system[:80]!r}')
        self.log.append({'role': role, 'user': kw['user'], 'endpoint': self.endpoint.name, 'model': self.endpoint.model,
                         'images': [hashlib.sha256(i).hexdigest() for i in images]})
        return answer


def routed_gateway():
    return RoutedModelGateway(ranked=_catalog(), primary=None, fallback=(),
                              routing_policy=RoutingPolicy(minimum_quality=70, prefer_cost=True),
                              policy=ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True,
                                                    external_budget_usd=Decimal('50'), max_external_calls_per_build=100),
                              gateway_factory=Provider, transient_retries=0)


def shot(repository: dict, viewport: str) -> bytes:
    """The sandbox browser's screenshot: a PNG header and the page's bytes (a revised page is a different picture)."""
    page = repository.get('index.html', '')
    return b'\x89PNG\r\n\x1a\n' + hashlib.sha256((viewport + page).encode('utf-8')).digest() * 8


class Sandbox:
    """The sandbox (stubbed): the build/behaviour verdict of the chain's inner executor, and the browser runner `_run`."""

    def __init__(self, broken: bool = False):
        self.executions = []
        self.runs = []
        self.broken = broken

    def execute(self, *, repository, spec):
        self.executions.append(hashlib.sha256(json.dumps(sorted(repository.items())).encode()).hexdigest()[:12])
        if self.broken or 'BROKEN' in repository.get('index.html', ''):
            return ExecutionReport(False, (AcceptanceFailure('AC-BEHAVIOUR', 'POST /reserve returned 500', 'E'),), 'log')
        return ExecutionReport(True, (), 'log', tests_executed=3)

    def _run(self, staged, argv, label, profile=None):
        self.runs.append(label)
        if label.startswith('visual-'):
            viewport = label.split('-', 1)[1]
            report = {'findings': [], 'controls': 3, 'text_elements': 6}
            repository = staged
            return {'returncode': 0, 'stdout': 'OMNI_VISUAL_QA ' + json.dumps(report) + '\nOMNI_VISUAL_SHOT '
                    + base64.b64encode(shot(repository, viewport)).decode() + '\n', 'stderr': ''}
        return {'returncode': 0, 'stdout': '', 'stderr': ''}


class ReviewEngine(AutonomousProductEngine):
    """The real engine and its real loop; it keeps a copy of every checkpoint payload it hands to its hook, so a test can
    write the 'finished' checkpoint with the REAL CheckpointWriter and resume from it."""

    def build(self, prompt, resume=None):
        self.seen_prompt = prompt
        return super().build(prompt, resume)

    def _checkpoint(self, stage, payload):
        self.payloads = getattr(self, 'payloads', {})
        self.payloads[stage] = copy.deepcopy(payload)
        super()._checkpoint(stage, payload)


class Store:
    def __init__(self):
        self.objects = {}

    def put_bytes(self, key, data):
        self.objects[key] = bytes(data)

    def get_bytes(self, key):
        return self.objects[key]


def _zip(repo):
    from omni_prod.workspace import PostgresProjectWorkspace
    return PostgresProjectWorkspace._zip_repo(None, repo)


def _unzip(data):
    from omni_prod.workspace import PostgresProjectWorkspace
    return PostgresProjectWorkspace._unzip_repo(None, data)


# The release policy is shadowed in these runs: it requires the consistency gate, the preview start, the behavioural plan
# and the browser click-through, which run in the real sandbox (stubbed here). Everything the reviewer touches is real.
ENV_BASE = {'OMNI_RELEASE_POLICY': 'shadow'}


def run_worker(*, account=OWNER_ID, env=REVIEW_ON, reviews=(review(),), repairs=(), prompt=None, resume_from=None,
               broken=False):
    """The production worker job on the owner's brief: (harness, engine, outcome, sandbox). `resume_from=(store, record)`:
    the worker continues from that checkpoint through its own claim path (ClaimPool, the real loader)."""
    from tests.test_site_crew_code import ClaimPool
    Provider.reset(reviews, repairs)
    h = BuildHarness()
    gw = routed_gateway()
    sandbox = Sandbox(broken)
    engine = ReviewEngine(architect=AA.ArchitectAgent(TaskTaggedGateway(gw, 'architecture')),
                          generator=AA.GeneratorAgent(TaskTaggedGateway(gw, 'codegen')),
                          repairer=AA.RepairAgent(TaskTaggedGateway(gw, 'repair')),
                          executor=VisualQAExecutor(sandbox), max_repair_rounds=1, repair_ceiling=1)
    h.engine, h.gateway = engine, gw
    h.jobs.request = {**h.jobs.request, 'user_id': account, 'prompt': prompt or PROMPT,
                      'economics_quote': {'components': {'llm_maximum_usd': '20.00'}}}
    clean = {k: v for k, v in os.environ.items() if not k.startswith(('OMNI_SITE_', 'OMNI_APPLE_', 'OMNI_GATE_'))}
    run = h.run
    if resume_from is not None:
        store, record = resume_from
        h.workspace.storage, h.workspace._zip_repo, h.workspace._unzip_repo = store, _zip, _unzip
        h.pool = ClaimPool(record)
        run = lambda: W._run_live_build_job(                                          # noqa: E731
            'bld_1', jobs=h.jobs, platform=h.platform, workspace=h.workspace, components_factory=h.factory,
            quality_fn=lambda **kw: h.quality, security_fn=lambda repo: h.security, attempt_pool=h.pool)
    from contextlib import ExitStack
    with ExitStack() as stack:
        stack.enter_context(mock.patch.dict(os.environ, {**clean, **ENV_BASE, **env}, clear=True))
        if resume_from is not None:       # the attempt ledger's tables are PostgreSQL's (test_crash_resume_pg), not this seam
            stack.enter_context(mock.patch.object(W, '_persist_build_attempts', lambda *a, **k: None))
        outcome = run()
    return h, engine, outcome, sandbox


def checkpoint(engine, stage):
    """The checkpoint the REAL writer (build_checkpoint.CheckpointWriter) records from the engine's own payload."""
    from omni_prod import build_checkpoint as C
    store = Store()
    writer = C.CheckpointWriter(pool=None, build_id='bld_src', epoch=0, store=store, zip_repo=_zip, contract_fingerprint=None,
                                prompt=engine.seen_prompt, engine=engine, round_snapshots=[])
    with mock.patch.object(C, 'completed_paid_calls', return_value={'count': 1, 'calls': []}):
        return store, writer.record(stage, engine.payloads[stage])


def roles():
    return [c['role'] for c in Provider.log]


def calls(role):
    return [c for c in Provider.log if c['role'] == role]


def evidence(h):
    return h.final['evidence_json']['site_route']['crew']['review']


def committed(h):
    return h.workspace.commit.call_args.kwargs['repository']


def shots_of(page):
    """The two pictures the sandbox browser printed for a page as it was verified (after the platform's transforms)."""
    repo = {'index.html': page}
    return [hashlib.sha256(shot(repo, v)).hexdigest() for v in ('desktop', 'mobile')]


def version(page: str) -> str:
    """Which of the scripted pages a verified (transformed) page is."""
    for name, marker in (('BROKEN', 'BROKEN'), ('V3', 'class="wood grain"'), ('V2', 'class="wood"')):
        if marker in page:
            return name
    return 'V1' if 'לחם מחמצת אפוי כל בוקר' in page else '?'


class OneLookAtTheScreenshots(unittest.TestCase):
    """Acceptance 1."""

    def test_a_pass_looks_once_at_visual_qas_two_screenshots_and_ships_the_version_unchanged(self):
        h, engine, outcome, sandbox = run_worker()
        self.assertEqual(outcome, 'ready')
        # after every gate: the reviewer is the last model call, after G-APPLE's two reviewers and the design critic
        self.assertEqual(roles()[-1], 'reviewer')
        self.assertEqual(roles().count('reviewer'), 1)
        self.assertIn('apple_reviewer', roles()[:-1])
        (call,) = calls('reviewer')
        self.assertEqual(call['images'], shots_of(committed(h)['index.html']))           # the two pictures visual QA took of that version
        said = json.loads(call['user'])
        self.assertEqual(said['design_brief']['idea'], code_brief()['idea'])
        self.assertIn('signature', said['brief_points'])
        self.assertIn('screen:הזמנת שולחן', said['brief_points'])
        self.assertEqual([p['picture'] for p in said['pictures']], ['desktop', 'mobile'])
        ev = evidence(h)
        self.assertEqual((ev['status'], ev['result'], ev['calls'], ev['screenshots_taken']), ('passed', 'unchanged', 1, 2))
        self.assertEqual([s['sha256'] for s in ev['screenshots']], shots_of(committed(h)['index.html']))
        self.assertEqual([(s['viewport'], s['size']) for s in ev['screenshots']], [('desktop', '1440x900'), ('mobile', '390x844')])
        self.assertTrue(all(s['key'].startswith('build-visual/bld_1/') for s in ev['screenshots']))
        self.assertEqual(ev['looks'][0]['verdict'], 'pass')
        self.assertEqual(ev['shipped'], ev['shipped_before'])
        self.assertEqual(version(committed(h)['index.html']), 'V1')

    def test_the_reviewer_is_a_vision_model_on_the_review_stage(self):
        from omni_prod.vision_models import accepts_images
        h, engine, _, _ = run_worker()
        stage = engine.site_crew_review
        self.assertEqual(stage.reviewer.gateway.task, 'review')
        records = [r for r in stage.routed.recorder.records if r.kind == 'provider_call' and r.task_type == 'review']
        self.assertTrue(records)
        ev = evidence(h)
        models = ev['looks'][0]['models']
        self.assertTrue(models and all(accepts_images(m) for m in models), models)
        self.assertEqual(ev['usage'][0]['max_tokens'], CR.MAX_TOKENS)
        self.assertEqual(Decimal(ev['cost_usd']), stage.reviewer.spent())
        self.assertGreater(Decimal(ev['cost_usd']), 0)


class AFixIsReturnedAndEveryGateRunsAgain(unittest.TestCase):
    """Acceptance 2 and 3."""

    def test_a_fix_returns_to_the_developer_and_the_revision_that_passes_every_gate_replaces_the_result(self):
        h, engine, outcome, sandbox = run_worker(reviews=(review('fix', [FINDING]), review()), repairs=(PAGE_V2,))
        self.assertEqual(outcome, 'ready')
        tail = roles()[roles().index('reviewer'):]
        self.assertEqual(tail[0], 'reviewer')
        self.assertEqual(tail[1], 'developer')
        self.assertIn('apple_reviewer', tail[2:-1])          # the revision went through G-APPLE again ...
        self.assertEqual(tail[-1], 'reviewer')                # ... and was looked at again
        self.assertEqual(len(sandbox.executions), 2)          # ... and through the sandbox's build and behaviour again
        self.assertEqual(sandbox.runs.count('visual-desktop'), 2)
        told = json.loads(calls('developer')[0]['user'])['failures']
        self.assertEqual(told[0]['acceptance_id'], CR.ACCEPTANCE_ID)
        self.assertIn(FINDING['problem'], told[0]['message'])
        self.assertIn(FINDING['visible_text'], told[0]['message'])
        self.assertIn(FINDING['change'], told[0]['evidence'])
        self.assertEqual(calls('reviewer')[1]['images'], shots_of(committed(h)['index.html']))   # the new screenshots of the revision
        ev = evidence(h)
        self.assertEqual((ev['status'], ev['result'], ev['calls']), ('passed', 'replaced', 2))
        (ret,) = ev['returns']
        self.assertTrue(ret['gates_passed'])
        self.assertEqual(ret['changed'], ['index.html'])
        self.assertEqual(ret['to_sha256'], ev['shipped'])
        self.assertNotEqual(ev['shipped'], ev['shipped_before'])
        self.assertEqual(ret['spent']['measured'], True)
        self.assertGreaterEqual(ret['spent']['provider_calls'], 1)
        self.assertEqual(version(committed(h)['index.html']), 'V2')
        # the round evidence pairs the shipped version with its own round
        kept = h.final['evidence_json']['kept_round']
        self.assertEqual(kept['round'], ret['round_index'])

    def test_at_most_two_returns(self):
        h, _, outcome, sandbox = run_worker(reviews=(review('fix', [FINDING]),) * 3 + (review(),), repairs=(PAGE_V2, PAGE_V3))
        self.assertEqual(outcome, 'ready')
        self.assertEqual(roles().count('developer'), 2)
        self.assertEqual(roles().count('reviewer'), 3)
        self.assertEqual(len(sandbox.executions), 3)          # round 0 and each revision, every gate again
        ev = evidence(h)
        self.assertEqual((ev['status'], ev['result'], len(ev['returns']), ev['calls']), ('returns_exhausted', 'replaced', 2, 3))
        self.assertEqual(version(committed(h)['index.html']), 'V3')
        self.assertEqual(len(Provider.reviews), 1)            # the fourth scripted answer was never asked for
        self.assertEqual(h.gateway.repair_round, 2)          # each return is a repair round of its own (stage_routing)

    def test_a_revision_that_fails_a_gate_is_not_adopted(self):
        h, _, outcome, sandbox = run_worker(reviews=(review('fix', [FINDING]),), repairs=(BROKEN,))
        self.assertEqual(outcome, 'ready')
        ev = evidence(h)
        self.assertEqual((ev['status'], ev['result'], ev['calls']), ('revision_rejected', 'unchanged', 1))
        (ret,) = ev['returns']
        self.assertFalse(ret['gates_passed'])
        self.assertEqual(ret['gate_failures'], ['AC-BEHAVIOUR'])
        self.assertIn('POST /reserve returned 500', ret['rejected'])
        self.assertEqual(ev['shipped'], ev['shipped_before'])
        self.assertEqual(version(committed(h)['index.html']), 'V1')
        self.assertEqual(len(sandbox.executions), 2)          # the revision did run through the chain


BAD_SEEN = review(seen={'desktop': ['ברוכים הבאים לאתר שלנו'], 'mobile': ['להזמין שולחן לערב']})


class TheWrongAnswerGuardInTheBuild(unittest.TestCase):
    """Acceptance 4, through the worker: one correction, then a loud failure; the version that passed ships."""

    def test_a_review_that_quotes_text_not_on_the_product_is_corrected_once_then_fails_loudly(self):
        with self.assertLogs('omni_prod.site_content.crew_review', level='ERROR') as logs:
            h, _, outcome, _ = run_worker(reviews=(BAD_SEEN, BAD_SEEN))
        self.assertEqual(outcome, 'ready')
        self.assertEqual(roles()[-2:], ['reviewer', 'reviewer_correction'])
        ev = evidence(h)
        self.assertEqual((ev['status'], ev['reason'], ev['result'], ev['calls']), ('failed', 'schema', 'unchanged', 2))
        self.assertIn('SEEN_NOT_ON_PAGE', ev['detail'])
        self.assertIn('SITE_CREW_REVIEW_FAILED schema', '\n'.join(logs.output))
        self.assertEqual(version(committed(h)['index.html']), 'V1')

    def test_a_corrected_review_is_used(self):
        h, _, _, _ = run_worker(reviews=(BAD_SEEN, review()))
        ev = evidence(h)
        self.assertEqual((ev['status'], ev['calls']), ('passed', 2))
        self.assertEqual(ev['looks'][0]['corrections'][0]['asked'][0]['code'], 'SEEN_NOT_ON_PAGE')
        correction = json.loads(calls('reviewer_correction')[0]['user'])
        self.assertEqual(correction['problems'][0]['code'], 'SEEN_NOT_ON_PAGE')
        self.assertEqual(calls('reviewer_correction')[0]['images'], shots_of(committed(h)['index.html']))


SOURCE = CR.product_text({'index.html': PAGE_V1})
SENT = ' ' + CR.norm(json.dumps({'design_brief': code_brief()}, ensure_ascii=False)) + ' '
POINTS = CR.points_of(code_brief())


def codes(data, pictures=('desktop', 'mobile')):
    verdict, problems = CR.validate(data, pictures=list(pictures), points=POINTS, source=SOURCE, sent=SENT)
    return verdict, sorted({p['code'] for p in problems})


class TheWrongAnswerGuard(unittest.TestCase):
    """Acceptance 4: each refusal of crew_review.validate."""

    def test_a_valid_fix_and_a_valid_pass(self):
        self.assertEqual(codes(review('fix', [FINDING]))[1], [])
        self.assertEqual(codes(review())[1], [])
        verdict, _ = codes(review('fix', [FINDING]))
        self.assertEqual(verdict['findings'], [FINDING])

    def test_text_that_is_not_on_the_product(self):
        self.assertEqual(codes(BAD_SEEN)[1], ['SEEN_NOT_ON_PAGE'])
        self.assertEqual(codes(review('fix', [{**FINDING, 'visible_text': 'כפתור כחול גדול'}]))[1], ['FINDING_NOT_VISIBLE'])

    def test_only_what_the_request_said_is_not_a_reading_of_the_pictures(self):
        # 'קמח וחמאה' is the business name: it is on the page AND in what the reviewer was sent
        sent = ' ' + CR.norm('קמח וחמאה להזמין שולחן לערב') + ' '
        data = review(seen={'desktop': ['קמח וחמאה'], 'mobile': ['להזמין שולחן לערב']})
        _, problems = CR.validate(data, pictures=['desktop', 'mobile'], points=POINTS, source=SOURCE, sent=sent)
        self.assertEqual([p['code'] for p in problems], ['SEEN_NOT_FROM_PICTURES'])

    def test_a_picture_or_a_brief_point_it_was_not_given(self):
        self.assertEqual(codes(review('fix', [{**FINDING, 'picture': 'tablet'}]))[1], ['FINDING_PICTURE'])
        self.assertEqual(codes(review('fix', [{**FINDING, 'brief_point': 'everything'}]))[1], ['FINDING_BRIEF_POINT'])
        self.assertEqual(codes(review(seen={'desktop': ['קמח וחמאה']}))[1], ['SEEN_PICTURES'])

    def test_a_generic_or_repeated_finding(self):
        self.assertEqual(codes(review('fix', [{**FINDING, 'problem': 'Improve the design.'}]))[1], ['GENERIC'])
        self.assertEqual(codes(review('fix', [{**FINDING, 'problem': 'too plain'}]))[1], ['GENERIC'])
        self.assertEqual(codes(review('fix', [{**FINDING, 'change': 'make it more modern'}]))[1], ['GENERIC'])
        self.assertEqual(codes(review('fix', [FINDING, FINDING]))[1], ['REPEATED'])

    def test_the_verdict_and_its_findings_agree(self):
        self.assertEqual(codes(review('pass', [FINDING]))[1], ['PASS_WITH_FINDINGS'])
        self.assertEqual(codes(review('fix', []))[1], ['FIX_WITHOUT_FINDINGS'])
        self.assertEqual(codes(review('pass', scores={'identity': 5, 'hierarchy': 9, 'not_a_template': 9}))[1],
                         ['PASS_WITH_LOW_SCORE'])
        self.assertEqual(codes(review(extra_key=1))[1], ['UNKNOWN_KEY'])
        self.assertEqual(codes(review('fix', [FINDING] * 7))[1], ['TOO_MANY'])
        self.assertEqual(codes({**review(), 'schema': PR.SCHEMA})[1], ['SCHEMA'])
        self.assertEqual(codes(review('fix', [{**FINDING, 'problem': 'a <b>bold</b> claim about the hero'}]))[1],
                         ['NOT_PROSE'])


class TheCeilings(unittest.TestCase):
    """Acceptance 5: six calls, 1.50 USD, two returns; a model with no evidence that it reads images is refused."""

    def test_the_numbers(self):
        self.assertEqual((CR.MAX_RETURNS, CR.MAX_CALLS, CR.MAX_COST_USD), (2, 6, Decimal('1.50')))

    def reviewer(self):
        Provider.reset([review()])
        return CR.ShotReviewer(TaskTaggedGateway(routed_gateway(), 'review'))

    def ask(self, reviewer):
        repo_shots = (shot({'index.html': PAGE_V1}, 'desktop'), shot({'index.html': PAGE_V1}, 'mobile'))
        return reviewer.review({'design_brief': code_brief()}, repo_shots, pictures_=['desktop', 'mobile'], points=POINTS,
                               source=SOURCE, look=1)

    def test_the_call_ceiling_stops_before_the_call(self):
        reviewer = self.reviewer()
        reviewer.calls = CR.MAX_CALLS
        with self.assertRaises(PR.ReviewFailed) as caught:
            self.ask(reviewer)
        self.assertEqual(caught.exception.reason, 'ceiling')
        self.assertEqual(Provider.log, [])

    def test_the_cost_ceiling_stops_before_the_call(self):
        reviewer = self.reviewer()
        reviewer.usage = [{'measured': True, 'attempts': [{'model': 'gemini-3.8-flash', 'outcome': 'ok',
                                                           'metered_cost_usd': '1.51'}]}]
        with self.assertRaises(PR.ReviewFailed) as caught:
            self.ask(reviewer)
        self.assertEqual(caught.exception.reason, 'ceiling')
        self.assertEqual(Provider.log, [])

    def test_a_reviewer_within_its_ceilings_answers(self):
        verdict, corrections = self.ask(self.reviewer())
        self.assertEqual((verdict['verdict'], corrections), ('pass', []))

    def test_an_answer_from_a_model_with_no_vision_evidence_is_refused(self):
        reviewer = self.reviewer()
        for usage in ([{'measured': True, 'attempts': [{'model': 'claude-opus-5-5', 'outcome': 'ok'}]}],
                      [{'measured': False}], [{'measured': True, 'attempts': [{'model': 'x', 'outcome': 'error'}]}]):
            reviewer.usage = usage
            with self.subTest(usage=usage), self.assertRaises(PR.ReviewFailed) as caught:
                reviewer._read_images()
            self.assertEqual(caught.exception.reason, 'not_vision')
        reviewer.usage = [{'measured': True, 'attempts': [{'model': 'gemini-3.8-flash', 'outcome': 'ok'}]}]
        reviewer._read_images()

    def test_an_answer_whose_model_is_not_known_is_refused(self):
        """A gateway that records no attempt (not the routed one): the answer arrives, and is still not accepted."""
        class Plain:
            def complete_json(self, **kw):
                Provider.log.append({'role': 'reviewer', 'images': kw.get('images')})
                return review()
        Provider.reset()
        reviewer = CR.ShotReviewer(Plain())
        with self.assertRaises(PR.ReviewFailed) as caught:
            self.ask(reviewer)
        self.assertEqual((caught.exception.reason, reviewer.calls, len(Provider.log)), ('not_vision', 1, 1))

    def test_a_routed_call_with_images_never_reaches_a_model_without_vision_evidence(self):
        reviewer = self.reviewer()
        with mock.patch.dict('omni_prod.vision_models.VISION_MODELS', {}, clear=True), \
                self.assertRaises(PR.ReviewFailed) as caught:
            self.ask(reviewer)
        self.assertEqual(caught.exception.reason, 'model_error')
        self.assertEqual(Provider.log, [])


class AFailureOfTheStageIsLoudAndAControlStopIsNeverSwallowed(unittest.TestCase):
    def test_a_defect_of_the_stage_is_recorded_and_the_version_that_passed_ships(self):
        with mock.patch.object(CR, 'validate', side_effect=RuntimeError('boom')), \
                self.assertLogs('omni_prod.site_content.crew_review', level='ERROR') as logs:
            h, _, outcome, _ = run_worker()
        self.assertEqual(outcome, 'ready')
        ev = evidence(h)
        self.assertEqual((ev['status'], ev['reason'], ev['result']), ('failed', 'stage_error', 'unchanged'))
        self.assertIn('RuntimeError: boom', ev['detail'])
        self.assertIn('SITE_CREW_REVIEW_FAILED stage_error', '\n'.join(logs.output))

    def test_a_deadline_during_the_review_ends_the_build(self):
        from omni_prod.build_control import BuildDeadline
        with mock.patch.object(CR, 'validate', side_effect=BuildDeadline('the build ran past its time')), \
                self.assertRaises(BuildDeadline):
            run_worker()                                  # out of the stage and out of the job: never a 'failed' review
        self.assertEqual(roles()[-1], 'reviewer')

    def test_a_budget_stop_in_the_reviewers_call_is_not_read_as_a_model_error(self):
        from omni_prod.model_policy import ModelPolicyViolation
        reviewer = CR.ShotReviewer(TaskTaggedGateway(routed_gateway(), 'review'))
        with mock.patch.object(CR, '_complete', side_effect=ModelPolicyViolation('external call budget exhausted')), \
                self.assertRaises(ModelPolicyViolation):
            reviewer.review({'design_brief': code_brief()}, (b'x',), pictures_=['desktop'], points=POINTS, source=SOURCE,
                            look=1)


class OnlyAPassedBuildIsReviewed(unittest.TestCase):
    def test_a_build_that_failed_its_gates_is_not_reviewed(self):
        h, _, outcome, _ = run_worker(repairs=(PAGE_V2,), broken=True)
        self.assertEqual(outcome, 'failed')
        self.assertNotIn('reviewer', roles())
        ev = evidence(h)
        self.assertEqual((ev['status'], ev['calls'], ev['result']), ('not_run', 0, 'unchanged'))
        self.assertTrue(ev['reason'].startswith("the build did not pass its gates (status 'failed')"), ev['reason'])


class NothingWithoutTheFlag(unittest.TestCase):
    """Acceptance 6: off, unset, another account, the crew off: zero reviewer calls; main's bytes."""

    def test_the_flag_off_or_unset_changes_nothing_from_the_crew_without_its_reviewer(self):
        results = []
        for env in ({**CREW_ON, 'OMNI_SITE_CREW_CODE_REVIEW': 'off'}, CREW_ON):
            with self.subTest(env=env):
                h, engine, outcome, _ = run_worker(env=env)
                self.assertNotIn('reviewer', roles())
                self.assertNotIn('review', h.final['evidence_json']['site_route']['crew'])
                self.assertFalse(hasattr(engine, 'site_crew_review'))
                results.append((roles(), sha(h.final['evidence_json']['site_route']), committed(h)))
        self.assertEqual(results[0], results[1])

    def test_main_bytes_with_the_reviewer_on_for_another_account_or_without_the_crew(self):
        from tests import test_site_crew_code as P1
        for account, env in (('usr_someone_else', REVIEW_ON),
                             (OWNER_ID, {**REVIEW_ON, 'OMNI_SITE_CREW_CODE': 'off'}),
                             (OWNER_ID, {k: v for k, v in REVIEW_ON.items() if k != 'OMNI_SITE_CREW'})):
            with self.subTest(account=account, env=env):
                h, engine, _ = P1.run_worker(account=account, env=env)
                self.assertEqual(P1.roles(), ['architect', 'generator'])
                got = (sha(engine.spec.to_dict()), sha(P1.calls('architect')[0]['user']),
                       sha(P1.calls('generator')[0]['user']), sha(SC.report(engine)))
                self.assertEqual(got, (MAIN_SPEC, MAIN_ARCHITECT_INPUT, MAIN_GENERATOR_INPUT, MAIN_SITE_ROUTE))
                self.assertFalse(hasattr(engine, 'site_crew_review'))

    def test_a_raw_request_has_no_brief_and_no_reviewer(self):
        h, engine, _, _ = run_worker(prompt='אתר למסעדה קמח וחמאה עם הזמנת שולחן')
        self.assertNotIn('reviewer', roles())
        self.assertFalse(hasattr(engine, 'site_crew_review'))

    def test_an_unknown_value_raises(self):
        for bad in ('all', 'on', 'true', 'owners'):
            with mock.patch.dict(os.environ, {'OMNI_SITE_CREW_CODE_REVIEW': bad}), self.assertRaises(ValueError, msg=bad):
                SC.crew_code_review_mode()
        with mock.patch.dict(os.environ, {'OMNI_SITE_CREW_CODE_REVIEW': ' Owner '}):
            self.assertEqual(SC.crew_code_review_mode(), 'owner')
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(SC.crew_code_review_mode(), 'off')

    def test_an_unknown_value_fails_the_build_before_anything_is_installed(self):
        with self.assertRaises(ValueError) as caught:
            run_worker(env={**CREW_ON, 'OMNI_SITE_CREW_CODE_REVIEW': 'all'})
        self.assertIn('OMNI_SITE_CREW_CODE_REVIEW', str(caught.exception))
        self.assertEqual(roles(), [])                    # not even the art director: nothing was installed

    def test_the_worker_writes_owner(self):
        from tests.test_write_env_dedicated_secrets import run, values
        code, out, dotenv = run()
        self.assertEqual(code, 0, out)
        (written,) = values(dotenv, 'OMNI_SITE_CREW_CODE_REVIEW')
        self.assertEqual(written, 'owner')
        with mock.patch.dict(os.environ, {'OMNI_SITE_CREW_CODE_REVIEW': written}):
            self.assertEqual(SC.crew_code_review_mode(), 'owner')


class TheResumedBuild(unittest.TestCase):
    """Acceptance 7: the worker's real resume path (its claim, the real CheckpointWriter record and loader)."""

    def setUp(self):       # the deploy names its commit: both workers run the same code, so what the checks said is believed (build_checkpoint.same_code)
        patcher = mock.patch.dict(os.environ, {'OMNI_SOURCE_COMMIT': 'c' * 40})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_build_resumed_after_its_loop_ended_makes_no_reviewer_call(self):
        _, first, _, _ = run_worker(reviews=(review('fix', [FINDING]), review()), repairs=(PAGE_V2,))
        resume_from = checkpoint(first, 'finished')
        h, _, outcome, sandbox = run_worker(reviews=(), resume_from=resume_from)
        self.assertEqual(outcome, 'ready')
        self.assertEqual(roles(), [])                    # no director, no architect, no developer, no reviewer
        ev = evidence(h)
        self.assertEqual((ev['status'], ev['reason'], ev['calls'], ev['result']),
                         ('not_run', CR.RESUMED_FINISHED, 0, 'unchanged'))
        self.assertEqual(version(committed(h)['index.html']), 'V1')      # the version the checkpoint holds

    def test_a_build_resumed_before_its_loop_ended_is_reviewed(self):
        _, first, _, _ = run_worker()
        resume_from = checkpoint(first, 'spec')
        h, _, outcome, _ = run_worker(resume_from=resume_from)
        self.assertEqual(outcome, 'ready')
        self.assertNotIn('art_director', roles())
        self.assertEqual(roles()[-1], 'reviewer')
        self.assertEqual(evidence(h)['status'], 'passed')



# ---- the return path (review S1, S2, N2 of #750) ----------------------------------------------------------------------
PLAN = {'product_family': 'web', 'required_kinds': ['read'], 'personas': [{'steps': [
    {'id': 's1', 'method': 'POST', 'path': '/reserve', 'expect_status': 201},
    {'id': 's2', 'method': 'POST', 'path': '/reserve', 'expect_status': 400}]}]}
CUT_PLAN = {**PLAN, 'personas': [{'steps': PLAN['personas'][0]['steps'][:1]}]}     # the 400 step removed
TEST_PATH = 'tests/test_page.py'
TEST_V1 = 'def test_total():\n    total = 10\n    assert total == 10\n'


def plan_json(plan) -> str:
    return json.dumps({'web_saas_acceptance': plan})


def plan_repo(page=PAGE_V1, **extra) -> dict:
    return {'index.html': page, '.omni/project.json': plan_json(PLAN), **extra}


def steps(repo) -> list:
    return [s['id'] for s in json.loads(repo['.omni/project.json'])['web_saas_acceptance']['personas'][0]['steps']]


class Recording(Sandbox):
    """The stubbed sandbox, also keeping every repository the chain verified."""

    def __init__(self):
        super().__init__()
        self.verified = []

    def execute(self, *, repository, spec):
        self.verified.append(dict(repository))
        return super().execute(repository=repository, spec=spec)


class Developer:
    """The developer's answer (the model double): each call returns the next scripted {path: content}."""

    def __init__(self, *changes):
        self.changes, self.told = list(changes), []

    def repair(self, *, spec, repo_summary, failures):
        from omni_prod.repository_patch import FilePatch
        self.told.append(failures)
        return tuple(FilePatch(path, content) for path, content in self.changes.pop(0).items())


class Transform:
    """A repository transform (as repository_assets / generated_images install): it rewrites the candidate and redacts
    what the developer is told."""

    def __init__(self):
        self.calls = 0

    def __call__(self, repo):
        self.calls += 1
        return {**repo, 'index.html': repo['index.html'].replace('</body>', '<!--transformed--></body>')}

    def redact_text(self, text):
        return text.replace('לחם מחמצת', '[redacted]')


def return_once(core, repo, stage=None):
    """The REAL ReviewStage._return on a REAL engine core (its fingerprint, repair summary, snapshot, failure reading) and
    the real verification chain (VisualQAExecutor over the stubbed sandbox); real plan_floor, test-edit guard, apply_patch."""
    if stage is None:
        stage = CR.ReviewStage(routed_gateway())
        stage.record.update(returns=[])
    adopted, candidate, report = stage._return(core, None, repo, review('fix', [FINDING]), SimpleNamespace(repair_rounds=0))
    return stage, adopted, candidate, report


def core_for(developer, sandbox=None, *, preflight=None, transform=None, ledger=None):
    from omni_prod.test_edit_guard import CustomerFacts, TestEditLedger
    core = AutonomousProductEngine(architect=None, generator=None, repairer=developer,
                                   executor=VisualQAExecutor(sandbox or Recording()))
    core._preflight = preflight or (lambda candidate, spec, index: candidate)
    core.test_edits = ledger if ledger is not None else TestEditLedger(frozenset(), CustomerFacts())
    if transform is not None:
        core.repository_transform = transform
    return core


class TheReturnPathGuards(unittest.TestCase):
    """Review S1, S2 and N2 of #750: a return passes the same guards as the engine's repair round, in its order."""

    def setUp(self):
        Provider.reset()

    def test_a_return_tells_the_router_the_round_its_evidence_records(self):
        """The result says one repair round was done, so this return is round 2 for the evidence and for the router alike,
        whatever the router counted itself (here: nothing)."""
        gateway = routed_gateway()
        developer = Developer({'index.html': PAGE_V2})
        developer.gateway = TaskTaggedGateway(gateway, 'repair')
        stage = CR.ReviewStage(gateway)
        stage.record.update(returns=[])
        stage._return(core_for(developer), None, plan_repo(), review('fix', [FINDING]), SimpleNamespace(repair_rounds=1))
        self.assertEqual((stage.record['returns'][0]['round_index'], gateway.repair_round), (2, 2))

    def test_the_plan_floor_holds_after_the_pre_flight(self):
        """S1: the pre-flight may edit the plan (round_preflight PLAN_PATH); the floor is enforced again after it."""
        def preflight(candidate, spec, index):
            return {**candidate, '.omni/project.json': plan_json(CUT_PLAN)}
        sandbox = Recording()
        core = core_for(Developer({'index.html': PAGE_V2}), sandbox, preflight=preflight)
        stage, adopted, candidate, _ = return_once(core, plan_repo())
        self.assertTrue(adopted)
        self.assertEqual(steps(sandbox.verified[-1]), ['s1', 's2'])     # the chain verified the full plan
        self.assertEqual(steps(candidate), ['s1', 's2'])
        self.assertTrue(stage.record['returns'][0]['plan_restored'])

    def test_the_plan_floor_holds_against_the_developer(self):
        sandbox = Recording()
        core = core_for(Developer({'index.html': PAGE_V2, '.omni/project.json': plan_json(CUT_PLAN)}), sandbox)
        stage, adopted, _, _ = return_once(core, plan_repo())
        self.assertTrue(adopted)
        self.assertEqual(steps(sandbox.verified[-1]), ['s1', 's2'])
        self.assertIn('s2', ' '.join(stage.record['returns'][0]['plan_restored']))

    def test_a_revision_that_only_cuts_the_plan_is_not_verified(self):
        """The engine enforces the floor BEFORE the fingerprint: a repair that only cut the plan is then unchanged."""
        sandbox = Recording()
        core = core_for(Developer({'.omni/project.json': plan_json(CUT_PLAN)}), sandbox)
        stage, adopted, _, _ = return_once(core, plan_repo())
        self.assertFalse(adopted)
        self.assertEqual(sandbox.verified, [])
        entry = stage.record['returns'][0]
        self.assertEqual(entry['rejected'], 'the revision changed nothing once the guards ran')
        self.assertIn('s2', ' '.join(entry['plan_restored']))

    def test_the_pre_flight_runs_on_the_revision(self):
        sandbox = Recording()
        seen = []

        def preflight(candidate, spec, index):
            seen.append(index)
            return {**candidate, 'index.html': candidate['index.html'].replace('</html>', '<!--preflight--></html>')}
        core = core_for(Developer({'index.html': PAGE_V2}), sandbox, preflight=preflight)
        return_once(core, plan_repo())
        self.assertEqual(seen, [1])                                      # round index repair_rounds + 1
        self.assertIn('<!--preflight-->', sandbox.verified[-1]['index.html'])

    def test_the_repository_transform_runs_on_the_revision(self):
        sandbox, transform = Recording(), Transform()
        core = core_for(Developer({'index.html': PAGE_V2}), sandbox, transform=transform)
        _, adopted, candidate, _ = return_once(core, plan_repo())
        self.assertTrue(adopted)
        self.assertEqual(transform.calls, 1)
        self.assertIn('<!--transformed-->', sandbox.verified[-1]['index.html'])
        self.assertIn('<!--transformed-->', candidate['index.html'])

    def test_the_developer_is_told_the_findings_through_the_transforms_redaction(self):
        """N2: the engine's repair round passes the failures through redact_text (autonomous_core, before repair())."""
        developer = Developer({'index.html': PAGE_V2})
        return_once(core_for(developer, transform=Transform()), plan_repo())
        (told,) = developer.told
        self.assertIn('[redacted]', told[0]['message'])
        self.assertNotIn('לחם מחמצת', json.dumps(told, ensure_ascii=False))

    def test_the_test_edit_guard_reverts_an_edit_to_a_test_the_builder_did_not_write(self):
        sandbox = Recording()
        edited = TEST_V1.replace('assert total == 10', 'assert True')
        core = core_for(Developer({'index.html': PAGE_V2, TEST_PATH: edited}), sandbox)
        stage, adopted, candidate, _ = return_once(core, plan_repo(**{TEST_PATH: TEST_V1}))
        self.assertTrue(adopted)
        self.assertEqual(sandbox.verified[-1][TEST_PATH], TEST_V1)
        self.assertEqual(candidate[TEST_PATH], TEST_V1)
        self.assertIn(TEST_PATH, stage.record['returns'][0]['test_edits_reverted'][0])

    def test_the_same_expected_value_fixed_twice_stops_the_return(self):
        """N2: the engine stops on test_edits.escalate (test_value_fixed_twice); so does a return, and verifies nothing."""
        from omni_prod.test_edit_guard import CustomerFacts, TestEditLedger
        fixed = TEST_V1.replace('assert total == 10', 'assert total == 11')
        ledger = TestEditLedger(frozenset({TEST_PATH}), CustomerFacts())
        ledger.review({TEST_PATH: TEST_V1}, {TEST_PATH: fixed})          # the engine's loop fixed this value once
        self.assertEqual(ledger.escalate, '')
        sandbox = Recording()
        core = core_for(Developer({'index.html': PAGE_V2, TEST_PATH: fixed}), sandbox, ledger=ledger)
        stage, adopted, _, _ = return_once(core, plan_repo(**{TEST_PATH: TEST_V1}))
        self.assertFalse(adopted)
        self.assertEqual(sandbox.verified, [])
        entry = stage.record['returns'][0]
        self.assertIn('fixed twice', entry['escalated'])
        self.assertTrue(entry['rejected'].startswith('the test-edit guard escalated'))

    def test_a_revision_that_changes_nothing_is_not_verified(self):
        sandbox = Recording()
        stage, adopted, _, _ = return_once(core_for(Developer({'index.html': PAGE_V1}), sandbox), plan_repo())
        self.assertFalse(adopted)
        self.assertEqual(sandbox.verified, [])
        self.assertEqual(stage.record['returns'][0]['rejected'], 'the revision changed nothing once the guards ran')

    def test_a_revision_back_to_a_version_already_verified_is_not_verified_again(self):
        """N2: the engine's fingerprint check (a cycle stops: no_progress_repository_cycle)."""
        sandbox = Recording()
        core = core_for(Developer({'index.html': PAGE_V2}, {'index.html': PAGE_V1}), sandbox)
        stage, adopted, v2, _ = return_once(core, plan_repo())
        self.assertTrue(adopted)
        _, adopted_again, _, _ = return_once(core, v2, stage)
        self.assertFalse(adopted_again)
        self.assertEqual(len(sandbox.verified), 1)                       # only V2 was verified
        self.assertIn('already verified', stage.record['returns'][1]['rejected'])


class TheReturnPathInTheBuild(unittest.TestCase):
    """Review S2, S3 and N3 of #750, through the worker job."""

    def test_no_return_when_the_builds_time_is_spent(self):
        original = CR.run

        def run(engine, result, **kw):
            getattr(engine, 'core', engine).out_of_time = lambda: True    # the build's time limit is reached now
            return original(engine, result, **kw)
        with mock.patch.object(CR, 'run', run):
            h, _, outcome, sandbox = run_worker(reviews=(review('fix', [FINDING]),), repairs=(PAGE_V2,))
        self.assertEqual(outcome, 'ready')
        self.assertNotIn('developer', roles())
        self.assertEqual(len(sandbox.executions), 1)
        ev = evidence(h)
        self.assertEqual((ev['status'], ev['reason'], ev['returns']), ('stopped', 'time_budget', []))
        self.assertEqual(version(committed(h)['index.html']), 'V1')

    def test_the_spend_of_a_return_is_what_the_gateway_recorded_during_it(self):
        h, engine, _, _ = run_worker(reviews=(review('fix', [FINDING]), review()), repairs=(PAGE_V2,))
        records = [r for r in engine.site_crew_review.routed.recorder.records if r.kind == 'provider_call']
        # G-APPLE's reviewers and the design critic share the task 'review'; the developer's call opens the return and
        # the crew reviewer's second look (the last call of the build) closes it
        start = next(i for i, r in enumerate(records) if r.task_type == 'repair')
        during = records[start:-1]
        self.assertEqual(roles()[-1], 'reviewer')
        self.assertEqual([r.task_type for r in records].count('repair'), [r.task_type for r in during].count('repair'))
        spent = evidence(h)['returns'][0]['spent']
        self.assertEqual(spent['provider_calls'], len(during))
        self.assertEqual(Decimal(spent['metered_usd']),
                         sum((Decimal(str(r.metered_cost_usd)) for r in during if r.metered_cost_usd is not None),
                             Decimal('0')))
        self.assertEqual(spent['models'], sorted({str(r.model) for r in during}))

    def test_a_deadline_during_a_revisions_verification_ends_the_build(self):
        from omni_prod.build_control import BuildDeadline
        original = Sandbox.execute

        def execute(self, *, repository, spec):
            if 'class="wood"' in repository.get('index.html', ''):
                raise BuildDeadline('the build ran past its time during the revision')
            return original(self, repository=repository, spec=spec)
        with mock.patch.object(Sandbox, 'execute', execute), self.assertRaises(BuildDeadline):
            run_worker(reviews=(review('fix', [FINDING]),), repairs=(PAGE_V2,))
        self.assertEqual(roles()[-1], 'developer')

    def test_a_stop_during_the_developers_call_of_a_return_ends_the_build(self):
        """F1 (review of #750, head f685b55a): the owner's stop (router.before_call raises BuildCancelled) during the
        developer's paid call is never read as a failed return that ships V1 as ready."""
        from omni_prod.autonomous_agents import RepairAgent
        from omni_prod.build_control import BuildCancelled

        def repair(self, **kw):
            raise BuildCancelled('the owner pressed stop during the return')
        with mock.patch.object(RepairAgent, 'repair', repair):
            h, _, outcome, _ = run_worker(reviews=(review('fix', [FINDING]),), repairs=(PAGE_V2,))
        self.assertEqual(outcome, 'cancelled')
        self.assertNotEqual(h.final['evidence_json'].get('site_route', {}).get('crew', {}).get('review', {}).get('reason'),
                            'developer_error')

    def test_a_verification_error_puts_the_chains_evidence_back_to_the_version_that_ships(self):
        """F2 (S3 on the exception path): the real ConsistencyGateExecutor sets last_consistency before it calls the
        sandbox; the sandbox raises on the revision; the return fails and the gate's evidence is V1's again."""
        from omni_prod.consistency_gate import ConsistencyGateExecutor

        class Failing:
            def execute(self, *, repository, spec):
                if 'V2' in repository['index.html']:
                    raise RuntimeError('sandbox transport lost')
                return ExecutionReport(True, (), 'log')
        gate = ConsistencyGateExecutor(Failing())
        v1 = {'index.html': '<!doctype html><html lang="he" dir="rtl"><head><title>V1</title></head><body><h1>V1</h1></body></html>'}
        gate.execute(repository=v1, spec=None)
        before = gate.last_consistency
        core = core_for(Developer({'index.html': v1['index.html'].replace('V1', 'V2')}))
        core.executor = gate
        stage = CR.ReviewStage(routed_gateway())
        stage.record.update(returns=[])
        with self.assertRaises(CR.ReturnFailed) as caught:
            stage._return(core, None, v1, review('fix', [FINDING]), SimpleNamespace(repair_rounds=0))
        self.assertEqual(caught.exception.reason, 'verification_error')
        self.assertIs(gate.last_consistency, before)

    def test_a_rejected_revision_leaves_the_evidence_of_the_version_that_ships(self):
        """S3: the revision passes the sandbox but its visual QA run returns no report; V1 ships, and the build's
        evidence (visual_qa) is V1's: it passed, with V1's screenshots."""
        original = Sandbox._run

        def _run(self, staged, argv, label, profile=None):
            if label.startswith('visual-') and 'VQFAIL' in staged.get('index.html', ''):
                self.runs.append(label)
                return {'returncode': 0, 'stdout': '', 'stderr': 'browser crashed'}
            return original(self, staged, argv, label, profile)
        with mock.patch.object(Sandbox, '_run', _run):
            h, engine, outcome, sandbox = run_worker(
                reviews=(review('fix', [FINDING]),),
                repairs=(PAGE_V2.replace('<body class="wood">', '<body class="wood VQFAIL">'),))
        self.assertEqual(outcome, 'ready')
        ev = h.final['evidence_json']
        r = ev['site_route']['crew']['review']
        self.assertEqual(r['status'], 'revision_rejected')
        self.assertTrue(any(g.startswith('VISUAL') for g in r['returns'][0]['gate_failures']))
        self.assertEqual(r['returns'][0]['evidence'], 'restored to the version that ships')
        self.assertEqual(version(committed(h)['index.html']), 'V1')
        self.assertEqual(len(sandbox.executions), 2)                     # the revision did run through the chain
        visual = ev['visual_qa']
        self.assertEqual(visual['status'], 'PASS')
        self.assertEqual([visual['viewports'][v]['screenshot_key'] for v in ('desktop', 'mobile')],
                         [s['key'] for s in r['screenshots']])           # the pictures of V1, the version that ships
        shots = find_visual(engine).last_shots
        self.assertEqual([hashlib.sha256(shots[v]).hexdigest() for v in ('desktop', 'mobile')],
                         shots_of(committed(h)['index.html']))

    def test_the_production_picture_path_whole_pages(self):
        """N3: production writes OMNI_REVIEW_FULL_PAGE=on (infra/worker-host/write-env.sh): the reviewer is shown visual
        QA's whole-page pictures (last_full_shots, g_apple.reviewers.full_pictures)."""
        original_run, original_answer = Sandbox._run, Provider.complete_json

        def _run(self, staged, argv, label, profile=None):
            if label.startswith('visual-full-'):
                self.runs.append(label)
                image = b'\x89PNG\r\n\x1a\n' + hashlib.sha256((label + staged.get('index.html', '')).encode()).digest() * 8
                report = {'pages': ['index.html'], 'page': 'index.html', 'sheet': {'cut': False}}
                return {'returncode': 0, 'stdout': 'OMNI_VISUAL_FULL ' + json.dumps(report) + '\nOMNI_VISUAL_FULL_SHOT '
                        + base64.b64encode(image).decode() + '\n', 'stderr': ''}
            return original_run(self, staged, argv, label, profile)

        def complete_json(self, **kw):
            if kw['system'] == CR.SYSTEM:      # a pass that reads every picture it was sent, by its label
                labels = [p['picture'] for p in json.loads(kw['user'])['pictures']]
                Provider.reviews = [review(seen={label: ['קמח וחמאה'] if i else ['לחם מחמצת אפוי כל בוקר']
                                                 for i, label in enumerate(labels)})]
            return original_answer(self, **kw)
        with mock.patch.object(Sandbox, '_run', _run), mock.patch.object(Provider, 'complete_json', complete_json):
            h, _, outcome, sandbox = run_worker(env={**REVIEW_ON, 'OMNI_REVIEW_FULL_PAGE': 'on'})
        self.assertEqual(outcome, 'ready')
        self.assertTrue([r for r in sandbox.runs if r.startswith('visual-full-')])
        ev = evidence(h)
        self.assertEqual((ev['status'], ev['calls']), ('passed', 1))
        self.assertEqual([s['picture'] for s in ev['screenshots']],          # 2026-12-30: a tablet too
                         ['index.html desktop', 'index.html tablet', 'index.html mobile'])
        self.assertTrue(all(s['whole_page'] for s in ev['screenshots']))
        (call,) = calls('reviewer')
        self.assertEqual(call['images'], [s['sha256'] for s in ev['screenshots']])


def find_visual(engine):
    from omni_prod.behavior_acceptance import find_in_chain
    return find_in_chain(engine.executor, VisualQAExecutor)

if __name__ == '__main__':
    unittest.main()
