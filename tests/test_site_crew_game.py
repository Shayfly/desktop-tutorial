"""The design crew on the 2D game builder (the owner, 2026-12-14: "the design crew must be in EVERY build ... Unify the
routes", and of games: "צוות העיצוב יתחיל לעבוד על זה"; site_content/crew_game.py).

The REAL worker job (worker_tasks._run_live_build_job: its claim, its installs, its resume step, its evidence and its
failure codes), the REAL engine choice (worker_tasks.game_engine_for: the AutonomousProductEngine with the game agents),
the REAL game builder (GameArchitect, GameGenerator, GameRepairer, the definition validator and the art layer, procedural),
the REAL RoutedModelGateway behind TaskTaggedGateway (ranking, budget authorization, the attempt recorder, the `validate`
hook and the exact cap: the seam rule), and the REAL production verification chain with game_probe in it. What stands in,
and only this:
  - the model provider's answer (Provider below, scripted by system prompt);
  - the sandbox runner's HTTP endpoint (tests/test_game_verification_chain.answering: the manifest's verify command is really
    run on the repository sent; the preview, game_probe and visual scripts answer a canned pass -- the browser runs are
    tests/test_game_kit.py's);
  - the database: BuildHarness's jobs and MagicMock platform (tests/test_m3_preview_logic), and on resume ClaimPool
    (tests/test_site_crew_code: the build_jobs row of a manual resume_from claim) with the attempt ledger's writes off;
  - the build contract: the request carries `build_contract.output_family = 'game'`, the one key the engine choice reads
    (the contract's compilation is tests/test_game_planner_rollout.py's and tests/test_game_build_pg.py's);
  - quality and security scores (they judge a web page; the harness's).

The prompt is tests/fixtures/game_crew_prompt_618c0b8c.json: discovery.requirements_text's approved game prompt, with two
colours the customer stated in words (purple and yellow).

  1  one director call on the architecture stage, 16,000 tokens exact, before the definition call; the build is READY and
     the game's gates ran on the result (the sandbox's verify command, preview, game_probe, visual check)
  2  the definition call carries the brief and its rule; the game's palette is the brief's six colours, its sound and its
     art theme the brief's; the system prompt is main's
  3  a definition that drifts from the brief is refused with the reason in the corrective call; twice fails the build
  4  the customer's stated colours are locked in the brief; a brief refused twice fails as site_content_invalid
  5  the model's own failures end as model_unavailable / model_bad_output, with the calls in the evidence
  6  a resumed build (the worker's own resume path) asks the director nothing and the definition still carries the brief;
     a code-crew or content-route brief is never the game crew's, and the reverse
  7  another account, the flag off or unset, the crew flag off: no director call, and the spec, the definition request,
     the definition and the site_route evidence are byte-identical to origin/main 618c0b8c's (MAIN_*)
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import unittest
from contextlib import ExitStack
from decimal import Decimal
from pathlib import Path
from unittest import mock

from omni_prod import site_content as SC
from omni_prod import worker_tasks as W
from omni_prod.game_kit import builder as GB
from omni_prod.model_gateway import ModelGatewayError
from omni_prod.model_policy import ModelUsePolicy
from omni_prod.model_router import RoutingPolicy
from omni_prod.provider_usage import ProviderUsage
from omni_prod.routed_gateway import RoutedModelGateway
from omni_prod.site_content import art_director as AD
from omni_prod.site_content import crew_game as CG
from omni_prod.site_content import design_brief as DB
from tests.test_game_verification_chain import RUNNER, all_pass, answering
from tests.test_m3_preview_logic import BuildHarness
from tests.test_site_crew_code import ClaimPool, Store
from tests.test_stage_routing import _catalog

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = json.loads((ROOT / 'tests' / 'fixtures' / 'game_crew_prompt_618c0b8c.json').read_text(encoding='utf-8'))
PROMPT = FIXTURE['prompt']
OWNER_ID = 'usr_GCWlMxENgr9vpwph'           # pricing.owner_account (CLAUDE.md section 6)
CREW_ON = {'OMNI_SITE_CREW': 'owner', 'OMNI_SITE_CREW_GAME': 'owner'}
# The same harness run on origin/main 618c0b8c (no crew_game; OMNI_SITE_CREW_GAME is unknown there) with the crew's env
# unset, set, off, the crew flag alone or off, the code crew on, and for another account: all seven runs gave these. sha256 of the canonical JSON of the spec the engine
# built, of the definition call's system prompt and user input, of the definition the game plays, and of site_route.
MAIN_SPEC = '9eea19385f94afba6c3fe11aaaf9c0c1ef470bd192ed7767f327556bf5c2c3c0'
MAIN_SYSTEM = '9cff02002fac7a9f5037ce895c7e0cd8b7ea96cac07861077a53bbe802227c52'
MAIN_USER = 'b753265d8ea02597a51a3f36e530400b0a0dd04c2004c6a28de3c5f293d7f526'
MAIN_DEFINITION = 'd9e16d096f03239ce97b6d5cd6f10944f8ed2cec0f02e3c08407f812dfaef8ac'
MAIN_SITE_ROUTE = '74234e98afe7498fb5daf1f36ac2d78acc339464f950703b8c019892f982b90b'      # sha256('null'): no site_route
SAMPLE = json.loads((ROOT / 'omni_prod' / 'game_kit' / 'samples' / 'runner.json').read_text(encoding='utf-8'))
STATED = ['#7c3aed', '#facc15']             # the Design line's palette, with the customer's words 'סגול, צהוב'
PALETTE = {'bg': '#7c3aed', 'player': '#fed7aa', 'enemy': '#0f172a', 'item': '#facc15', 'ground': '#1a0b2e',
           'text': '#ffffff'}
# the character bible's anchor (the owner, 2026-12-14: consistency of the characters): every role's prompt begins with it
ANCHOR = 'flat 2D vector cartoon, thick clean ink outline, soft night lamplight, side view, low detail, violet and warm yellow'
SUBJECTS = {'background': 'old Jaffa rooftops and the port at night under a violet sky',
            'player': 'a scrappy orange street cat with a striped scarf, mid-leap',
            'enemy': 'a dented black garbage bin with its lid half open',
            'item': 'a small golden fish glowing like a street lamp',
            'ground': 'a tile of worn clay roof tiles seen from above'}
ART = {role: f'{ANCHOR}: {subject}' for role, subject in SUBJECTS.items()}
QUOTE = 'חתול רחוב בתל אביב'


def game_brief(**changes) -> dict:
    brief = {'schema': DB.SCHEMA,
             'idea': 'חתול רחוב בתל אביב רץ על גגות יפו בלילה סגול, והפנסים הצהובים הם הדגים שהוא רודף אחריהם',
             'quote': QUOTE, 'world': 'גגות יפו אחרי חצות: שמיים סגולים, פנסי רחוב צהובים ופחים שחורים בסמטאות',
             'palette': dict(PALETTE), 'style_anchor': ANCHOR, 'art': dict(ART),
             'voice': 'קצר ושובב, כמו חבר מהשכונה שצועק עידוד מהמרפסת, בלי מילים גבוהות',
             'sound': True, 'signature': 'זנב החתול משאיר פס צהוב קצר מאחוריו בכל קפיצה',
             'not': ['לא משחק חלל קר וכחול', 'לא דמויות מצוירות מתוקות לפעוטות']}
    brief.update(changes)
    return brief


def definition(**changes) -> dict:
    return {**copy.deepcopy(SAMPLE), 'palette': dict(PALETTE), 'sound': True, **changes}


def answer(defn=None, theme=ANCHOR) -> dict:
    return {'definition': definition() if defn is None else defn, 'art_theme': theme}


class Provider:
    """The provider's answer (the only model double), by system prompt. Every call is logged with its role and input."""
    log: list = []
    briefs: list = []
    definitions: list = []
    fail_director = None             # an exception class the director's every route raises

    def __init__(self, endpoint):
        self.endpoint = endpoint
        self.last_usage = None
        self.last_response_model = endpoint.model
        self.last_finish_reason = 'end_turn'

    @classmethod
    def reset(cls, briefs=(), definitions=(), fail_director=None):
        cls.log, cls.fail_director = [], fail_director
        cls.briefs, cls.definitions = [copy.deepcopy(b) for b in briefs], [copy.deepcopy(d) for d in definitions]

    @staticmethod
    def _next(queue, role):
        if not queue:
            raise AssertionError(f'no scripted answer for {role}')
        return copy.deepcopy(queue.pop(0) if len(queue) > 1 else queue[0])

    def complete_json(self, **kw):
        system, user = kw['system'], kw['user']
        if system == GB._SYSTEM:
            role = ('repair' if 'probe_findings' in user else 'definition_correction' if 'invalid_definition' in user
                    else 'definition')
        elif system == AD.GAME_SYSTEM:
            role = 'art_director_correction' if '"instruction"' in user else 'art_director'
        elif system.startswith('You are a game developer and designer.'):
            role = 'free_code'               # the free game's writer (game_free/builder.py)
        else:
            raise AssertionError(f'an unexpected model call: {system[:80]!r}')
        self.log.append({'role': role, 'system': system, 'user': user, 'model': self.endpoint.model,
                         'max_tokens': kw.get('max_tokens')})
        if role.startswith('art_director'):
            if self.fail_director is not None:
                raise self.fail_director(f'{self.endpoint.model}: scripted failure')
            # the usage a provider reports, so the router meters the call's cost (the evidence's cost_usd)
            self.last_usage = ProviderUsage(self.endpoint.name, self.endpoint.model, True, 'req', 'header:x', 'resp',
                                            3000, 1200, None, None, True)
            return self._next(self.briefs, role)
        return self._next(self.definitions, role)


def routed_gateway():
    return RoutedModelGateway(ranked=_catalog(), primary=None, fallback=(),
                              routing_policy=RoutingPolicy(minimum_quality=70, prefer_cost=True),
                              policy=ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True,
                                                    external_budget_usd=Decimal('50'), max_external_calls_per_build=100),
                              gateway_factory=Provider, transient_retries=0)


class GameJobs:
    """The engine choice's view of the build request: the stored contract's output family (is_game_build reads only it)."""

    def __init__(self, jobs):
        self.jobs = jobs

    def get_request(self, build_id):
        return {**self.jobs.get_request(build_id), 'build_contract': {'output_family': 'game'}}


class Run:
    def __init__(self, h, engine, outcome, built, seen):
        self.h, self.engine, self.outcome, self.seen = h, engine, outcome, seen
        self.result, self.prompt, self.resumed = built.get('result'), built.get('prompt'), built.get('resumed')

    @property
    def final(self):
        return self.h.final

    @property
    def crew(self):
        return (self.final['evidence_json'].get('site_route') or {}).get('crew')


def run_worker(*, account=OWNER_ID, env=CREW_ON, briefs=(None,), definitions=(None,), raises=None, resume_from=None,
               fail_director=None) -> Run:
    """The production worker job on the game prompt. `resume_from=(store, checkpoint)`: the worker resumes from that spec
    checkpoint through its own claim path."""
    Provider.reset([game_brief() if b is None else b for b in briefs],
                   [answer() if d is None else d for d in definitions], fail_director)
    h = BuildHarness()
    gw = routed_gateway()
    h.jobs.request = {**h.jobs.request, 'user_id': account, 'prompt': PROMPT,
                      'economics_quote': {'components': {'llm_maximum_usd': '20.00'}}}
    built, seen = {}, []

    def factory():                            # execute_live_build_job's components factory, for a game
        engine = built['engine'] = W.game_engine_for(GameJobs(h.jobs), 'bld_1', None, gw)
        real = engine.build

        def build(prompt, resume=None):
            built['prompt'], built['resumed'] = prompt, resume
            built['result'] = real(prompt) if resume is None else real(prompt, resume=resume)
            return built['result']
        engine.build = build
        return engine, gw
    h.factory = factory
    run = h.run
    if resume_from is not None:
        store, checkpoint = resume_from
        h.workspace.storage = store
        h.pool = ClaimPool(checkpoint)
        run = lambda: W._run_live_build_job(                                          # noqa: E731
            'bld_1', jobs=h.jobs, platform=h.platform, workspace=h.workspace, components_factory=h.factory,
            quality_fn=lambda **kw: h.quality, security_fn=lambda repo: h.security, attempt_pool=h.pool)
    clean = {k: v for k, v in os.environ.items()
             if not k.startswith(('OMNI_SITE_', 'OMNI_APPLE_', 'OMNI_GATE_', 'OMNI_OUTPUT_', 'OMNI_GAME_', 'OMNI_SANDBOX'))}
    rollout = {'OMNI_OUTPUT_GAME': 'all'} if account != OWNER_ID else {}
    with ExitStack() as stack:
        stack.enter_context(mock.patch.dict(os.environ, {**clean, **RUNNER, **rollout, **env}, clear=True))
        stack.enter_context(mock.patch('omni_prod.remote_sandbox.request.urlopen', answering(all_pass, seen)))
        if resume_from is not None:       # the attempt ledger's tables are PostgreSQL's (test_crash_resume_pg), not this seam
            stack.enter_context(mock.patch.object(W, '_persist_build_attempts', lambda *a, **k: None))
        if raises is None:
            outcome = run()
        else:
            outcome = None
            with unittest.TestCase().assertRaises(raises):
                run()
    return Run(h, built.get('engine'), outcome, built, seen)


def spec_checkpoint(run: Run, store, source='bld_src'):
    """The spec checkpoint the REAL writer (build_checkpoint.CheckpointWriter) records for a game that wrote its spec."""
    from omni_prod import build_checkpoint as C
    writer = C.CheckpointWriter(pool=None, build_id=source, epoch=0, store=store, zip_repo=None, contract_fingerprint=None,
                                prompt=run.prompt, engine=run.engine, round_snapshots=[])
    with mock.patch.object(C, 'completed_paid_calls', return_value={'count': 1, 'calls': []}):
        return writer.record('spec', {'spec': run.result.spec})


def sha(value) -> str:
    text = value if isinstance(value, str) else json.dumps(value, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def roles():
    return [c['role'] for c in Provider.log]


def calls(role):
    return [c for c in Provider.log if c['role'] == role]


def played(run: Run) -> dict:
    """The definition the game plays: game.json of the repository the engine built."""
    return json.loads(run.result.repository[GB.DEFINITION_FILE])


class TheFixtureIsTheRecordedPrompt(unittest.TestCase):
    def test_the_prompt_is_the_recorded_one_and_states_two_colours(self):
        self.assertEqual(sha(PROMPT), FIXTURE['prompt_sha256'])
        self.assertEqual(CG.stated_colours(PROMPT), (STATED, 'סגול, צהוב'))
        self.assertIn(QUOTE, CG.customer_words(PROMPT))
        self.assertEqual(DB.validate_game(game_brief(), customer=CG.customer_words(PROMPT), script='hebrew', locked=STATED), [])


class OneDirectorCallBeforeTheDefinition(unittest.TestCase):
    """Acceptance 1."""

    def test_the_director_runs_once_first_and_the_game_is_built_and_played(self):
        run = run_worker()
        self.assertEqual(run.outcome, 'ready')
        self.assertEqual(roles(), ['art_director', 'definition'])
        crew = run.crew
        self.assertEqual((crew['builder'], crew['status'], crew['calls']), ('game', 'applied', 1))
        self.assertEqual(crew['brief'], game_brief())
        self.assertEqual(crew['fingerprint'], DB.fingerprint(game_brief()))
        self.assertEqual(crew['contract'], CG.game_contract(game_brief())['fingerprint'])
        self.assertEqual((crew['locked_colours'], crew['colour_words']), (STATED, 'סגול, צהוב'))
        self.assertEqual(crew['palette'], PALETTE)
        self.assertEqual(crew['art_prompts'], ART)                       # the evidence record (nothing reads it yet): anchor first, always
        self.assertEqual(crew['character_bible'], {'style_anchor': ANCHOR,
                                                   'anchor_fingerprint': DB.fingerprint({'style_anchor': ANCHOR}),
                                                   'fingerprint': DB.fingerprint({'style_anchor': ANCHOR, 'art': ART})})
        self.assertEqual(crew['definitions_refused'], [])
        # every call's model and cost, from the router's own records
        self.assertEqual([m['role'] for m in crew['models']], ['art_director'])
        self.assertEqual(crew['models'][0]['models'], [calls('art_director')[0]['model']])
        self.assertIsNotNone(crew['cost_usd'])
        self.assertEqual(Decimal(crew['cost_usd']), sum(Decimal(a['metered_cost_usd'])
                                                          for u in crew['usage'] for a in u['attempts']))
        # the director read the customer's words and the stated colours
        said = json.loads(calls('art_director')[0]['user'])
        self.assertIn(QUOTE, said['customer_text'])
        self.assertIn('גגות יפו', said['customer_text'])               # the game answer is the customer's words too
        self.assertEqual((said['locked_colours'], said['colour_words']), (STATED, 'סגול, צהוב'))
        # the game's gates ran on the result, unchanged: the sandbox's verify command, then the chain's scripts
        self.assertEqual(run.seen[0], 'test_game')
        self.assertEqual([s for s in dict.fromkeys(run.seen) if s.endswith('.py')][:3],
                         ['preview_smoke.py', 'game_probe.py', 'visual_qa.py'])       # then the worker's own gates' runs
        self.assertEqual(run.final['target'].name, 'READY')

    def test_the_director_was_served_on_the_architecture_stage_with_its_exact_cap(self):
        sent = []
        real = RoutedModelGateway.complete_json

        def spy(gateway, **kw):
            sent.append({k: kw.get(k) for k in ('task', 'max_tokens', 'exact_cap')})
            return real(gateway, **kw)
        with mock.patch.object(RoutedModelGateway, 'complete_json', spy):
            run = run_worker()
        # the router was told to keep the director's cap (no stage floor, no widening to the model's maximum)
        self.assertEqual(sent[0], {'task': 'architecture', 'max_tokens': AD.MAX_TOKENS, 'exact_cap': True})
        self.assertNotEqual(sent[1].get('exact_cap'), True)                    # the definition call is main's
        director = run.engine.site_crew_game_director
        self.assertEqual((director.gateway.task, director.profile, director.system), ('architecture', DB.GAME, AD.GAME_SYSTEM))
        first = [r for r in director.gateway._inner.recorder.records if r.kind == 'provider_call'][0]
        self.assertEqual(first.task_type, 'architecture')
        self.assertEqual(director.usage[0]['max_tokens'], AD.MAX_TOKENS)
        self.assertEqual(calls('art_director')[0]['max_tokens'], AD.MAX_TOKENS)      # exact_cap: never widened
        self.assertNotEqual(calls('definition')[0]['max_tokens'], AD.MAX_TOKENS)    # (the definition's own cap is widened)

    def test_the_crew_wraps_the_games_own_architect_first(self):
        run = run_worker()
        node, names = run.engine.architect, []
        while node is not None:
            names.append(type(node).__name__)
            node = node.__dict__.get('_inner')
        self.assertEqual(names[-2:], ['GameCrewArchitect', 'GameArchitect'])


class TheDefinitionHoldsTheBrief(unittest.TestCase):
    """Acceptance 2."""

    def test_the_definition_call_carries_the_brief_and_the_game_plays_its_colours(self):
        run = run_worker()
        first = calls('definition')[0]
        self.assertEqual(sha(first['system']), MAIN_SYSTEM)                   # the builder's instructions are main's
        user = json.loads(first['user'])
        self.assertEqual(user['design_brief']['palette'], PALETTE)
        self.assertEqual(user['design_brief']['style_anchor'], ANCHOR)
        self.assertEqual(user['design_rule'], CG.RULE)
        self.assertNotIn('art', user['design_brief'])                       # the per-role prompts are the art path's
        defn = played(run)
        self.assertEqual(defn['palette'], PALETTE)
        self.assertEqual(defn['sound'], True)
        self.assertEqual(run.engine.game_state.theme, ANCHOR)
        # the spec carries the brief under the game crew's own id, never another crew's
        ids = [r.id for r in run.result.spec.requirements]
        self.assertIn(CG.REQUIREMENT, ids)
        self.assertNotIn('DESIGN-BRIEF', ids)
        self.assertNotIn('DESIGN-BRIEF-CODE', ids)
        stored = [r for r in run.result.spec.requirements if r.id == CG.REQUIREMENT][0]
        self.assertFalse(stored.mandatory)
        self.assertEqual(json.loads(stored.text.split('\n', 1)[1]), game_brief())
        self.assertEqual([a.id for a in run.result.spec.acceptance if a.requirement_id == CG.REQUIREMENT], [])

    def test_the_brief_requirement_is_owned(self):
        from omni_prod.site_content.owners import owner_of
        self.assertEqual(owner_of(CG.REQUIREMENT), 'platform')


class ADriftingDefinitionIsRefused(unittest.TestCase):
    """Acceptance 3: the definition's palette, sound and art theme are the brief's; a drift is a problem the builder's own
    corrective call names, and a second drift fails the build as every invalid definition does."""

    def test_a_drifting_palette_is_corrected_once(self):
        drift = answer(definition(palette={**PALETTE, 'bg': '#000000'}))
        run = run_worker(definitions=[drift, answer()])
        self.assertEqual(run.outcome, 'ready')
        self.assertEqual(roles(), ['art_director', 'definition', 'definition_correction'])
        fix = json.loads(calls('definition_correction')[0]['user'])
        self.assertTrue(any('palette.bg' in p and '#7c3aed' in p for p in fix['problems']), fix['problems'])
        self.assertEqual(fix['design_brief']['palette'], PALETTE)              # the correction carries the brief too
        self.assertEqual(played(run)['palette'], PALETTE)
        self.assertEqual(len(run.crew['definitions_refused']), 1)

    def test_a_drift_beside_a_schema_problem_is_named_in_the_one_corrective_call(self):
        """Review of #752 S1: a first answer that is schema-invalid AND drifting used to tell the model only the schema
        problem; the fixed answer that kept the drift then failed the build with the model never told of it."""
        import copy
        drifting = copy.deepcopy(definition())
        drifting['palette']['bg'] = '#123456'
        both = copy.deepcopy(drifting)
        both['kind'] = 'nonsense'
        told = []

        class Gateway:
            answers = [answer(both), answer(definition())]

            def complete_json(self, **kw):
                told.append(json.loads(kw['user']))
                return self.answers.pop(0)
        state = GB.GameState(build_id='bld_p')
        state.crew = CG.GameCrew(game_brief())
        GB._definition_from_model(Gateway(), state, {'customer_request': 'x'})
        problems = told[1]['problems']
        self.assertTrue(any(p.startswith('kind must be one of') for p in problems), problems)
        self.assertTrue(any('palette.bg' in p and '#7c3aed' in p for p in problems), problems)

    def test_a_malformed_palette_is_a_named_problem_not_a_crash(self):
        """_checked now runs the drift check beside the schema check: a palette that is not an object must come back as
        problems (the schema's and the drift's), never an AttributeError."""
        bad = definition()
        bad['palette'] = ['#7c3aed']
        state = GB.GameState(build_id='bld_p')
        state.crew = CG.GameCrew(game_brief())
        with self.assertRaises(GB.InvalidGame) as raised:
            GB._checked(answer(bad), state)
        self.assertTrue(any('palette.bg' in p for p in raised.exception.problems), raised.exception.problems)

    def test_a_definition_drifting_twice_fails_the_build(self):
        drift = answer(definition(sound=False), theme='bright cartoon')
        run = run_worker(definitions=[drift], raises=ValueError)
        self.assertEqual(roles(), ['art_director', 'definition', 'definition_correction'])
        self.assertEqual(run.final['target'].name, 'FAILED')
        self.assertIn('invalid game definition twice', run.final['error_message'])
        self.assertIn('sound is False', run.final['error_message'])
        self.assertIn("art_theme must be the design brief's style_anchor", run.final['error_message'])
        self.assertEqual(run.crew['status'], 'applied')

    def test_the_check_names_every_drift(self):
        crew = CG.GameCrew(game_brief())
        self.assertEqual(crew.check(definition(), ANCHOR), [])
        self.assertEqual(crew.check(definition(palette={**PALETTE, 'bg': PALETTE['bg'].upper()}), f'  {ANCHOR} '), [])
        problems = crew.check(definition(palette={**PALETTE, 'text': '#eeeeee', 'item': '#ffff00'}, sound=False), 'other')
        self.assertEqual([p.split(' ', 1)[0] for p in problems], ['palette.item', 'palette.text', 'sound', 'art_theme'])

    def test_a_repair_carries_the_brief_and_is_checked(self):
        state = GB.GameState(build_id='bld_x')
        state.crew = CG.GameCrew(game_brief())
        state.request, state.definition = 'משחק', definition()
        log = []

        class Gateway:
            def complete_json(self, **kw):
                log.append(json.loads(kw['user']))
                return answer(definition(palette={**PALETTE, 'enemy': '#ff0000'})) if len(log) == 1 else answer()
        GB.GameRepairer(Gateway(), state).repair(spec=None, repo_summary={}, failures=[{'acceptance_id': 'x', 'message': 'm'}])
        self.assertEqual([('design_brief' in u, 'probe_findings' in u) for u in log], [(True, True), (True, True)])
        self.assertTrue(any('palette.enemy' in p for p in log[1]['problems']))
        self.assertEqual(state.definition['palette'], PALETTE)


FREE = {**CREW_ON, 'OMNI_GAME_FREE': 'owner', 'OMNI_OUTPUT_GAME': 'owner'}
FREE_CODE = ("Studio.game({ title: 't', lang: 'he', texts: { start: 's', win: 'w', lose: 'l' }, controls: { move: 'lr' }, "
             "init: function (g) {}, update: function (g) {}, draw: function (g, c) {} });")


class AFreeGameIsNeverStoppedByTheBrief(unittest.TestCase):
    """Production 2026-12-23, "נחמן נגד כולם": the hero's blue jacket and a rival's green hoodie, pink hair and gold medal were read as the
    colours of the page; the director could not hold them all and the game stopped, though nothing in a free game reads this brief."""

    def free(self, **kw):
        return run_worker(env=FREE, definitions=[{'title': 'נחמן', 'lang': 'he', 'code': FREE_CODE}], **kw)

    def test_a_refused_brief_is_recorded_and_the_game_is_written(self):
        run = self.free(briefs=[game_brief(palette={**PALETTE, 'text': '#a78bfa'})])
        self.assertEqual(roles()[:3], ['art_director', 'art_director_correction', 'free_code'])      # the writer is reached (whether this bare
        self.assertNotIn('art_director', roles()[3:])                                                  # game passes the probe is not this test's)
        self.assertNotEqual(run.final['error_code'], 'site_content_invalid')
        self.assertEqual(run.crew['status'], 'not_applied')
        self.assertIn('DesignBriefInvalid', run.crew['went_on'])
        self.assertEqual([p['code'] for p in run.crew['problems']], ['CONTRAST'])

    def test_the_colours_of_clothes_are_not_colours_the_brief_must_hold(self):
        run = self.free(briefs=[game_brief(palette={**PALETTE, 'item': '#fde68a'})])
        self.assertEqual((roles()[:2], run.crew['status']), (['art_director', 'free_code'], 'applied'))

    def test_a_model_that_never_answers_the_director_does_not_stop_the_game(self):
        run = self.free(fail_director=ModelGatewayError)
        self.assertIn('free_code', roles())
        self.assertEqual(run.crew['status'], 'not_applied')

    def test_the_owners_stop_still_stops(self):
        from omni_prod.verification_verdict import control_exceptions
        for stop in control_exceptions():
            crew = CG.GameCrewArchitect(None, mock.Mock(site_crew_game={}), None)
            with mock.patch.object(crew, '_direct', side_effect=stop.__new__(stop)), self.assertRaises(stop):
                crew._direct_free()

    def test_a_free_game_that_continues_reads_no_stored_brief(self):
        from omni_prod.game_free.builder import FreeState
        from types import SimpleNamespace as NS
        engine = NS(game_state=FreeState(build_id='bld_1'))
        spec = NS(requirements=[NS(id=CG.REQUIREMENT, text='not a brief')])
        self.assertFalse(CG.resume(engine, spec, prompt=PROMPT))
        with self.assertRaises(Exception):                                    # the other builder's game still refuses it
            CG.resume(NS(game_state=GB.GameState(build_id='bld_1')), spec, prompt=PROMPT)


class TheCustomersColoursAreLocked(unittest.TestCase):
    """Acceptance 4."""

    def check(self, brief):
        return {p['code'] for p in DB.validate_game(brief, customer=CG.customer_words(PROMPT), script='hebrew', locked=STATED)}

    def test_a_brief_that_drops_a_stated_colour_is_refused_twice_and_fails_the_build(self):
        bad = game_brief(palette={**PALETTE, 'item': '#fde68a'})          # the customer's yellow is gone
        self.assertIn('CUSTOMER_COLOUR_CHANGED', self.check(bad))
        run = run_worker(briefs=[bad], raises=AD.DesignBriefInvalid)
        self.assertEqual(roles(), ['art_director', 'art_director_correction'])     # never a third, never the definition
        self.assertEqual((run.final['target'].name, run.final['error_code']), ('FAILED', 'site_content_invalid'))
        self.assertIn('CUSTOMER_COLOUR_CHANGED', run.final['error_message'])
        crew = run.crew
        self.assertEqual((crew['status'], crew['calls']), ('failed', 2))
        self.assertEqual([p['code'] for p in crew['problems']], ['CUSTOMER_COLOUR_CHANGED'])
        self.assertIsNone(run.engine.game_state.crew)
        self.assertIn('CUSTOMER_COLOUR_CHANGED', calls('art_director_correction')[0]['user'])

    def test_one_correction_fixes_a_brief(self):
        bad = game_brief(palette={**PALETTE, 'text': '#a78bfa'})          # light violet text on violet
        run = run_worker(briefs=[bad, game_brief()])
        self.assertEqual(run.outcome, 'ready')
        self.assertEqual(roles(), ['art_director', 'art_director_correction', 'definition'])
        self.assertIn('CONTRAST', calls('art_director_correction')[0]['user'])
        self.assertEqual(run.crew['calls'], 2)

    def test_a_platform_palette_locks_nothing(self):
        import re
        prompt = re.sub(r"Design: .*", "Design: style clean; primary colour #1e3a5f; palette #1e3a5f, #b45309, #f8fafc, "
                        "#0f172a (primary, accent, background, text: the neutral \"counsel\" palette -- the customer stated "
                        "no colour and no category is near this business); font 'Heebo'.", PROMPT)
        self.assertEqual(CG.stated_colours(prompt), ([], None))


class TheGameProfile(unittest.TestCase):
    def codes(self, brief, locked=STATED):
        return {p['code'] for p in DB.validate_game(brief, customer=CG.customer_words(PROMPT), script='hebrew', locked=locked)}

    def test_each_rule(self):
        cases = {
            'CONTRAST': game_brief(palette={**PALETTE, 'ground': '#5b21b6'}),
            'PALETTE_REPEATED': game_brief(palette={**PALETTE, 'enemy': '#1a0b2e'}),
            'IDEA_NO_QUOTE': game_brief(quote='חתול שחור בחיפה'),
            'IDEA_IGNORES_QUOTE': game_brief(idea='גגות בלילה סגול עם פנסים צהובים שמאירים את כל הדרך עד לנמל'),
            'NOT_HEBREW': game_brief(world='Jaffa rooftops after midnight under a violet sky'),
            'STOCK_PHRASE': game_brief(signature='חוויה ייחודית לכל המשפחה בכל קפיצה'),
            'FACT_IN_BRIEF': game_brief(voice='התקשרו אלינו 03-555-0100 וספרו לנו מה דעתכם על המשחק'),
        }
        for code, brief in cases.items():
            with self.subTest(code):
                self.assertIn(code, self.codes(brief))

    def test_the_character_bible(self):
        """The owner, 2026-12-14: "חשוב מאוד שהסוכן ידע לייצר מצב של עקביות בדמויות". One rule each."""
        cases = {
            'ART_NO_ANCHOR': [game_brief(art={**ART, 'enemy': 'a dented black garbage bin, watercolour, top view'}),
                              game_brief(art={**ART, 'enemy': f"{ANCHOR.replace('thick', 'thin')}: {SUBJECTS['enemy']}"})],
            'ART_NO_SUBJECT': [game_brief(art={**ART, 'item': f'{ANCHOR}.'})],
            'ART_REPEATED': [game_brief(art={**ART, 'enemy': ART['player']}),
                             game_brief(art={**ART, 'item': f"{ANCHOR} - {SUBJECTS['player'].upper()}"})],
            'ART_COLOUR_OUTSIDE': [game_brief(art={**ART, 'player': f'{ANCHOR}: a scrappy green street cat, mid-leap'}),
                                   game_brief(art={**ART, 'item': f'{ANCHOR}: a small fish the colour #00ff00'}),
                                   game_brief(style_anchor=ANCHOR + ' and teal',
                                              art={r: f'{ANCHOR} and teal: {s}' for r, s in SUBJECTS.items()})],
            'ART_NOT_ENGLISH': [game_brief(art={**ART, 'item': f'{ANCHOR}: דג זהב קטן שזוהר כמו פנס'})],
        }
        for code, briefs in cases.items():
            for i, brief in enumerate(briefs):
                with self.subTest(code=code, case=i):
                    self.assertIn(code, self.codes(brief))
        # a colour of the palette, by word or by code, is the bible's to use
        self.assertEqual(self.codes(game_brief(art={**ART, 'item': f'{ANCHOR}: a small #facc15 fish, yellow and gold'})), set())

    def test_no_font_and_no_interface_block_without_a_schema_decision(self):
        for key, value in (('fonts', {'display': 'Rubik', 'body': 'Heebo'}), ('ui', {'buttons': 'round'})):
            with self.subTest(key):
                self.assertIn('SCHEMA_SHAPE', self.codes(game_brief(**{key: value})))
        self.assertIn('SCHEMA_SHAPE', self.codes(game_brief(sound='yes')))
        self.assertIn('SCHEMA_SHAPE', self.codes(game_brief(palette={**PALETTE, 'accent': '#ffffff'})))

    def test_an_unknown_profile_still_raises(self):
        with self.assertRaises(ValueError):
            AD.ArtDirector(None, profile='games')


class TheModelsOwnFailuresAreNamed(unittest.TestCase):
    """Acceptance 5: the director's call goes through the router; when every route fails the build ends with the router's
    own failure code, and the evidence holds the calls made."""

    def test_no_model_answers(self):
        run = run_worker(fail_director=ModelGatewayError, raises=ModelGatewayError)
        self.assertEqual(run.final['error_code'], 'model_unavailable')
        self.assertTrue(roles())
        self.assertEqual(set(roles()), {'art_director'})                  # no definition call
        crew = run.crew
        self.assertEqual((crew['status'], crew['error'], crew['calls']), ('failed', 'ModelGatewayError', 1))
        self.assertEqual(len(crew['models'][0]['models']), len(roles()))     # every route tried, named

    def test_every_model_answers_out_of_shape(self):
        run = run_worker(briefs=[{'palette': PALETTE}], raises=ModelGatewayError)
        self.assertEqual(run.final['error_code'], 'model_bad_output')
        self.assertEqual(set(roles()), {'art_director'})
        self.assertEqual((run.crew['status'], run.crew['calls']), ('failed', 1))

    def test_a_prompt_the_platform_cannot_read_is_a_render_defect_with_no_call(self):
        from omni_prod.site_content.agents import SiteRenderDefect
        with mock.patch.object(CG, 'customer_words', side_effect=ValueError('unreadable')):
            run = run_worker(raises=SiteRenderDefect)
        self.assertEqual(roles(), [])
        self.assertEqual(run.final['error_code'], 'site_render_defect')
        self.assertEqual((run.crew['status'], run.crew['calls']), ('failed', 0))
        self.assertIn('unreadable', run.crew['defect'])


class AResumedGameAsksNoDirector(unittest.TestCase):
    """Acceptance 6: the worker's own resume path (its claim, the real checkpoint loader, worker_tasks' `resume =
    loaded.resume` and site_content.resume_crew) restores the brief from the stored spec with no call."""

    def resumed(self, env=CREW_ON):
        first = run_worker()
        store = Store()
        checkpoint = spec_checkpoint(first, store)
        other = game_brief(palette={**PALETTE, 'player': '#fdba74'})        # a second ask would differ
        run = run_worker(env=env, briefs=[other], resume_from=(store, checkpoint))
        self.assertIsNotNone(run.resumed)                                    # the worker resumed: the engine was told
        self.assertEqual(run.resumed.stage, 'spec')
        return run

    def test_the_worker_resumes_with_no_director_call_and_the_definition_holds_the_brief(self):
        run = self.resumed()
        self.assertEqual(run.outcome, 'ready')
        self.assertEqual(roles(), ['definition'])                            # no director
        self.assertEqual(json.loads(calls('definition')[0]['user'])['design_brief']['palette'], PALETTE)
        self.assertEqual(played(run)['palette'], PALETTE)
        crew = run.crew
        self.assertEqual((crew['status'], crew['restored_from_spec'], crew['calls'], crew['fingerprint']),
                         ('applied', True, 0, DB.fingerprint(game_brief())))
        self.assertEqual(run.final['evidence_json']['recovery']['manual'], True)

    def test_the_flag_turned_off_in_between_the_spec_still_decides(self):
        run = self.resumed(env={**CREW_ON, 'OMNI_SITE_CREW_GAME': 'off'})
        self.assertEqual(run.outcome, 'ready')
        self.assertEqual(roles(), ['definition'])
        self.assertEqual(json.loads(calls('definition')[0]['user'])['design_brief']['palette'], PALETTE)
        self.assertEqual(played(run)['palette'], PALETTE)
        crew = run.crew
        self.assertEqual((crew['installed'], crew['restored_from_spec'], crew['calls']), (False, True, 0))

    def test_a_spec_without_a_brief_says_so(self):
        run = run_worker()
        spec = run.result.spec
        bare = type(spec).from_dict({**spec.to_dict(), 'requirements': [
            r for r in spec.to_dict()['requirements'] if r['id'] != CG.REQUIREMENT]})
        run.engine.game_state.crew = None
        self.assertFalse(SC.resume_crew(run.engine, bare, prompt=PROMPT))
        crew = SC.report(run.engine)['crew']
        self.assertEqual((crew['status'], crew['restored_from_spec']), ('resumed_without_brief', False))
        self.assertIsNone(run.engine.game_state.crew)

    def test_a_malformed_or_stale_stored_brief_fails_with_its_reason(self):
        from omni_prod.site_content.agents import SiteRenderDefect
        run = run_worker()
        for text, why in (('\n{"idea": ', 'cannot be read'),
                          ('\n' + json.dumps(game_brief(palette={**PALETTE, 'item': '#fde68a'})), 'no longer validates')):
            with self.subTest(why):
                data = run.result.spec.to_dict()
                for r in data['requirements']:
                    if r['id'] == CG.REQUIREMENT:
                        r['text'] = r['text'].split('\n', 1)[0] + text
                with self.assertRaisesRegex(SiteRenderDefect, why):
                    SC.resume_crew(run.engine, type(run.result.spec).from_dict(data), prompt=PROMPT)
                self.assertEqual(SC.report(run.engine)['crew']['status'], 'failed')


class EachCrewReadsOnlyItsOwnBrief(unittest.TestCase):
    """The B1 lesson of #748: the worker calls site_content.resume_crew on EVERY resume. A code-builder or content-route brief
    in a spec is never the game crew's, and a game brief is never the code crew's."""

    def test_a_code_crew_or_content_route_brief_on_a_game_is_not_restored(self):
        from omni_prod.site_content import crew_stage as CS
        from omni_prod.site_content.agents import BRIEF_REQUIREMENT as CONTENT_BRIEF
        from tests.test_site_crew_code import code_brief
        run = run_worker()
        state = run.engine.game_state
        for rid, brief in ((CS.REQUIREMENT, code_brief()), (CONTENT_BRIEF, code_brief())):
            with self.subTest(rid):
                data = run.result.spec.to_dict()
                data['requirements'] = [r for r in data['requirements'] if r['id'] != CG.REQUIREMENT]
                data['requirements'].append({'id': rid, 'kind': 'quality', 'mandatory': False,
                                             'text': 'brief (JSON):\n' + json.dumps(brief, ensure_ascii=False)})
                state.crew = None
                before = {k: id(v) for k, v in vars(run.engine).items()}
                self.assertFalse(SC.resume_crew(run.engine, type(run.result.spec).from_dict(data), prompt=PROMPT))
                self.assertIsNone(state.crew)
                self.assertNotIn('site_crew_code', vars(run.engine))
                self.assertEqual({k: id(v) for k, v in vars(run.engine).items()}, before)

    def test_a_game_brief_on_the_code_builder_is_not_the_code_crews(self):
        from omni_prod.site_content import crew_stage as CS
        from tests import test_site_crew_code as T
        _, engine, _ = T.run_worker()
        data = engine.spec.to_dict()
        data['requirements'] = [r for r in data['requirements'] if r['id'] != CS.REQUIREMENT]
        data['requirements'].append({'id': CG.REQUIREMENT, 'kind': 'quality', 'mandatory': False,
                                     'text': 'brief (JSON):\n' + json.dumps(game_brief(), ensure_ascii=False)})
        fp = engine.apple_gate.contract['fingerprint']
        self.assertFalse(SC.resume_crew(engine, type(engine.spec).from_dict(data)))
        self.assertEqual(engine.apple_gate.contract['fingerprint'], fp)
        self.assertNotIn('site_crew_game', vars(engine))
        self.assertEqual(SC.report(engine)['crew']['status'], 'resumed_without_brief')

    def test_a_game_brief_on_an_engine_that_is_not_a_game_is_loud_when_asked_directly(self):
        from types import SimpleNamespace
        from omni_prod.site_content.agents import SiteRenderDefect
        spec = SimpleNamespace(requirements=[SimpleNamespace(id=CG.REQUIREMENT, text='x\n{}')])
        with self.assertRaisesRegex(SiteRenderDefect, 'not a game'):
            CG.resume(SimpleNamespace(), spec, prompt=PROMPT)


class WithoutTheCrewNothingChanges(unittest.TestCase):
    """Acceptance 7: another account, the game flag off or unset, the crew flag off -- no director call, and main's bytes."""

    def check_main(self, run):
        self.assertEqual(run.outcome, 'ready')
        self.assertEqual(roles(), ['definition'])
        first = calls('definition')[0]
        got = (sha(run.result.spec.to_dict()), sha(first['system']), sha(first['user']),
               sha(run.engine.game_state.definition), sha(run.final['evidence_json'].get('site_route')))
        self.assertEqual(got, (MAIN_SPEC, MAIN_SYSTEM, MAIN_USER, MAIN_DEFINITION, MAIN_SITE_ROUTE))
        self.assertIsNone(run.engine.game_state.crew)
        self.assertNotIn('site_crew_game', vars(run.engine))

    def test_another_account(self):
        # even one an operator listed as a founder (OMNI_FOUNDER_ACCOUNT_IDS): the crew is the owner's alone (CLAUDE.md s.6)
        self.check_main(run_worker(account='usr_someone_else',
                                   env={**CREW_ON, 'OMNI_FOUNDER_ACCOUNT_IDS': f'{OWNER_ID},usr_someone_else'}))

    def test_the_game_flag_off_or_unset(self):
        for env in ({**CREW_ON, 'OMNI_SITE_CREW_GAME': 'off'}, {'OMNI_SITE_CREW': 'owner'}, {}):
            with self.subTest(env=env):
                self.check_main(run_worker(env=env))

    def test_the_crew_flag_off(self):
        self.check_main(run_worker(env={**CREW_ON, 'OMNI_SITE_CREW': 'off'}))

    def test_the_code_crew_alone_does_not_brief_a_game(self):
        self.check_main(run_worker(env={'OMNI_SITE_CREW': 'owner', 'OMNI_SITE_CREW_CODE': 'owner'}))

    def test_an_unknown_value_raises_before_the_engine_is_touched(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('OMNI_SITE_CREW_GAME', None)
            self.assertEqual(SC.crew_game_mode(), 'off')
        for bad in ('all', 'on', 'yes', 'owners'):
            with self.subTest(bad), mock.patch.dict(os.environ, {**CREW_ON, 'OMNI_SITE_CREW_GAME': bad}):
                engine = GB.game_engine(routed_gateway(), build_id='bld_x')
                before = engine.architect
                with self.assertRaises(ValueError):
                    SC.install(engine, prompt=PROMPT, gateway=routed_gateway(), request={'user_id': OWNER_ID})
                self.assertIs(engine.architect, before)
                self.assertNotIn('site_crew_game', vars(engine))


class ARawRequestIsSaid(unittest.TestCase):
    def test_no_approved_brief_no_call_and_the_reason(self):
        engine = GB.game_engine(routed_gateway(), build_id='bld_x')
        before = engine.architect
        with mock.patch.dict(os.environ, CREW_ON):
            SC.install(engine, prompt='משחק ריצה על חתול', gateway=routed_gateway(), request={'user_id': OWNER_ID})
        self.assertEqual(SC.report(engine)['crew']['status'], 'not_run')
        self.assertIs(engine.architect, before)


class TheArtPathsField(unittest.TestCase):
    def test_art_prompts_is_none_without_the_crew_and_one_prompt_per_role_with_it(self):
        state = GB.GameState(build_id='bld_x')
        self.assertIsNone(CG.art_prompts(state))
        state.crew = CG.GameCrew(game_brief())
        from omni_prod.game_kit.schema import ART_ROLES
        prompts = CG.art_prompts(state)
        self.assertEqual(sorted(prompts), sorted(ART_ROLES))
        self.assertEqual(prompts, ART)
        self.assertTrue(all(p.startswith(ANCHOR) for p in prompts.values()))


if __name__ == '__main__':
    unittest.main()
