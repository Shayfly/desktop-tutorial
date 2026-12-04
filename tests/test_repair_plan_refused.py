"""PR-A1 (2026-12-04): a repair whose ONLY change is to the acceptance plan is refused by name, and the repairer hears it.

Found in production (9 builds, 2026-11-08..17, "missing required behavior kinds: data_delete" on a content site): the
repairer's whole answer cut required kinds from .omni/project.json; plan_floor.enforce put the plan back, the candidate
equalled the repository, and the loop stopped as `no_progress_repository_unchanged` before the line that writes the
note to the repairer -- so it was never told its plan edit was refused, and the trace said `changed: []`. The loop's
own trace was not in the build's final evidence either (only the agentic repairer's steps were).

Real path: the real AutonomousProductEngine loop with the real plan_floor guard, on the real round-0 manifest of
bld_99ea49dfc6c843aabc90bb8cccbcc1d7 (tests/fixtures/plan_floor); the real worker job through the BuildHarness; the real
AgenticRepairAgent; the real owner cost report assembly; the real rehearsal trace reader.
"""
import json
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from omni_prod import plan_floor
from omni_prod.autonomous_core import AcceptanceFailure, AutonomousProductEngine, ExecutionReport
from omni_prod.repository_patch import parse_patch

FIX = Path(__file__).parent / 'fixtures' / 'plan_floor'
ROUND0 = (FIX / 'bld_99ea49df_round0_project.json').read_text()
FLOOR = json.loads(ROUND0)['web_saas_acceptance']
# the production shape: the repairer drops required kinds instead of building the missing behaviour
WEAKER = json.dumps(dict(json.loads(ROUND0), web_saas_acceptance=dict(FLOOR, required_kinds=['data_read'])))
PLAN_ONLY = [{'path': '.omni/project.json', 'content': WEAKER}]
FIXED = [{'path': 'app.py', 'content': "STATE = 'fixed'\n"}]


class _Spec:
    def to_dict(self):
        return {}


def engine(repairs, *, rounds=6, retries=1):
    """retries=1 is production's OMNI_NO_PROGRESS_RETRIES default (investor_app)."""
    told, runs = [], []

    class Arch:
        def create_spec(self, prompt):
            return _Spec()

    class Gen:
        def generate(self, spec):
            return parse_patch({'files': [{'path': 'app.py', 'content': "STATE = 'broken'\n"},
                                          {'path': '.omni/project.json', 'content': ROUND0}]})

    class Rep:
        def repair(self, *, spec, repo_summary, failures):
            told.append([f['acceptance_id'] for f in failures])
            return parse_patch({'files': repairs[len(told) - 1]})

    class Exe:
        def execute(self, *, repository, spec):
            runs.append(plan_floor.plan_block(repository))
            if 'fixed' in repository['app.py'] and plan_floor.plan_block(repository) == FLOOR:
                return ExecutionReport(True)
            return ExecutionReport(False, (AcceptanceFailure('BEHAVIOR', 'missing required behavior kinds: data_delete', ''),), '')

    e = AutonomousProductEngine(architect=Arch(), generator=Gen(), repairer=Rep(), executor=Exe(),
                                max_repair_rounds=rounds, repair_ceiling=rounds)
    e.no_progress_retries = retries
    return e, told, runs


class APlanOnlyRepairIsRefusedByName(unittest.TestCase):
    def test_the_repairer_is_told_its_plan_edit_was_refused_and_why(self):
        e, told, runs = engine([PLAN_ONLY, FIXED])
        result = e.build('p')
        print('\n[plan-only, then a fix]', result.stop_reason, told, e.trace[0])
        self.assertEqual(told[0], ['BEHAVIOR'])
        self.assertEqual(told[1], ['BEHAVIOR', plan_floor.PLAN_EDIT_REFUSED_ID])
        self.assertEqual((result.status, result.stop_reason, result.repair_rounds), ('ready', 'passed', 2))
        self.assertEqual(runs, [FLOOR, FLOOR])            # the refused state was not sent to the sandbox again
        self.assertEqual(result.repository['.omni/project.json'], ROUND0)

    def test_the_trace_names_what_was_proposed_and_put_back(self):
        e, _, _ = engine([PLAN_ONLY, FIXED])
        e.build('p')
        first = e.trace[0]
        self.assertEqual(first['changed'], [])           # the truth after the guard
        self.assertEqual(first['plan_edit_refused'], ['.omni/project.json'])
        self.assertEqual(first['plan_restored'],
                         ['required kind data_create', 'required kind responsive', 'required kind api_smoke'])

    def test_a_second_plan_only_answer_stops_by_its_own_name(self):
        e, told, runs = engine([PLAN_ONLY] * 6)
        result = e.build('p')
        print('[plan-only twice]', result.stop_reason, result.repair_rounds, told)
        self.assertEqual((result.status, result.stop_reason, result.repair_rounds), ('failed', 'plan_edit_refused', 2))
        self.assertEqual(len(told), 2)                    # no third paid repair
        self.assertEqual(len(runs), 1)                    # and no paid check of a restored, unchanged state

    def test_a_first_refusal_on_the_last_round_is_not_called_a_second_one(self):
        # review of #659 (S1): max_rounds=1, the only round is plan-only. ONE refusal happened and the repairer was never
        # told (there is no round left to tell it in), so the stop must not claim "refused twice" -- it ran out of rounds.
        e, told, runs = engine([PLAN_ONLY] * 6, rounds=1)
        result = e.build('p')
        print('[plan-only on the only round]', result.stop_reason, result.repair_rounds, told)
        self.assertEqual((result.status, result.stop_reason, result.repair_rounds), ('failed', 'max_repair_rounds', 1))
        self.assertEqual(len(told), 1)
        self.assertEqual(sum('plan_edit_refused' in t for t in e.trace), 1)   # the refusal itself is still in the trace

    def test_a_code_round_then_a_first_plan_only_answer_on_the_last_round(self):
        # review of #659 (S1), probe 2: retries=1, rounds=2: a code round, then plan-only on round 2 = the last round
        e, told, runs = engine([[{'path': 'app.py', 'content': "STATE = 'x1'\n"}], PLAN_ONLY], rounds=2, retries=1)
        result = e.build('p')
        print('[code round, then plan-only on the last]', result.stop_reason, result.repair_rounds, told)
        self.assertEqual((result.status, result.stop_reason, result.repair_rounds), ('failed', 'max_repair_rounds', 2))
        self.assertEqual(len(told), 2)
        self.assertNotIn(plan_floor.PLAN_EDIT_REFUSED_ID, told[1])           # it really was never told
        self.assertEqual(sum('plan_edit_refused' in t for t in e.trace), 1)

    def test_plan_edit_refused_is_only_ever_a_second_refusal(self):
        # the customer text says "twice": whenever the stop is plan_edit_refused, the trace holds two refusals
        for rounds in (1, 2, 3, 6):
            for retries in (0, 1):
                e, told, _ = engine([PLAN_ONLY] * 8, rounds=rounds, retries=retries)
                result = e.build('p')
                refusals = sum('plan_edit_refused' in t for t in e.trace)
                if result.stop_reason == 'plan_edit_refused':
                    self.assertEqual(refusals, 2, (rounds, retries))
                self.assertLessEqual(refusals, 2)

    def test_the_note_says_which_plan_edit_was_refused(self):
        e, _, _ = engine([PLAN_ONLY, FIXED])
        seen = []
        original = e.repairer.repair
        e.repairer.repair = lambda **kw: (seen.append(kw['failures']), original(**kw))[1]
        e.build('p')
        note = next(f for f in seen[1] if f['acceptance_id'] == plan_floor.PLAN_EDIT_REFUSED_ID)
        self.assertIn('refused', note['message'])
        self.assertIn('required kind data_create', note['evidence'])

    def test_a_plan_cut_together_with_a_code_change_is_not_a_refusal(self):
        mixed = PLAN_ONLY + [{'path': 'app.py', 'content': "STATE = 'still broken'\n"}]
        e, told, _ = engine([mixed, FIXED])
        e.build('p')
        self.assertNotIn(plan_floor.PLAN_EDIT_REFUSED_ID, told[1])
        self.assertIn(plan_floor.PLAN_WEAKENED_ID, told[1])   # the old note: weakened, restored, the rest checked
        self.assertNotIn('plan_edit_refused', e.trace[0])

    def test_the_refusal_count_survives_a_checkpoint(self):
        saved = []
        e, _, _ = engine([PLAN_ONLY] * 6)
        e.checkpoint_hook = lambda stage, payload: saved.append((stage, json.loads(json.dumps(payload['loop']))))
        e.build('p')
        notes = [loop['notes'] for s, loop in saved if s == 'round']
        self.assertEqual(notes[-1]['plan_refusals'], 1)


class AResumedBuildRemembersItsFirstRefusal(unittest.TestCase):
    """review of #659 (S2): the counter is in the checkpoint (notes.plan_refusals); a worker that dies after the first
    refusal and resumes must stop at the SECOND one, not grant a fresh second chance."""

    def _checkpoint_after_the_first_refusal(self):
        from omni_prod.autonomous_core import ResumePoint
        saved = []
        e, _, _ = engine([PLAN_ONLY] * 6)
        e.checkpoint_hook = lambda stage, p: saved.append((stage, json.loads(json.dumps(p['loop'])),
                                                           dict(p['repository']), p['spec']))
        e.build('p')
        _, loop, repo, spec = [x for x in saved if x[0] == 'round'][-1]
        self.assertEqual((loop['rounds'], loop['notes']['plan_refusals']), (1, 1))
        return ResumePoint, loop, repo, spec

    def test_a_resumed_build_makes_one_more_repair_and_stops_at_the_second_refusal(self):
        ResumePoint, loop, repo, spec = self._checkpoint_after_the_first_refusal()
        e2, told2, runs2 = engine([PLAN_ONLY] * 6)
        result = e2.build('p', resume=ResumePoint('round', spec, round=loop['rounds'], repository=repo, loop=loop))
        print('[resumed after the first refusal]', result.stop_reason, result.repair_rounds, told2)
        self.assertEqual(len(told2), 1)                  # exactly one repair call after the resume
        self.assertEqual(told2[0], ['BEHAVIOR', plan_floor.PLAN_EDIT_REFUSED_ID])   # and it carries the stored note
        self.assertEqual((result.status, result.stop_reason, result.repair_rounds), ('failed', 'plan_edit_refused', 2))

    def test_a_checkpoint_from_before_this_change_starts_the_count_at_zero(self):
        ResumePoint, loop, repo, spec = self._checkpoint_after_the_first_refusal()
        old = json.loads(json.dumps(loop))
        old['notes'].pop('plan_refusals')
        old['notes']['plan'] = None
        e3, told3, _ = engine([PLAN_ONLY] * 6)
        result = e3.build('p', resume=ResumePoint('round', spec, round=old['rounds'], repository=repo, loop=old))
        self.assertEqual(len(told3), 2)                  # no counter stored: the first refusal of this run, then the second
        self.assertEqual(result.stop_reason, 'plan_edit_refused')


class TheLoopsTraceIsInTheBuildsEvidence(unittest.TestCase):
    def test_the_worker_writes_the_repair_loops_trace(self):
        from tests.test_m3_preview_logic import BuildHarness
        e, _, _ = engine([PLAN_ONLY] * 6)
        result = e.build('p')
        h = BuildHarness(verified=False)
        h.result.stop_reason = result.stop_reason
        h.engine.core.trace = e.trace                     # the real engine's own trace
        self.assertEqual(h.run(), 'failed')
        ev = h.final['evidence_json']
        self.assertEqual(ev['repair_stop_reason'], 'plan_edit_refused')
        self.assertEqual([t['round'] for t in ev['repair_trace']], [1, 2])
        self.assertEqual(ev['repair_trace'][0]['plan_edit_refused'], ['.omni/project.json'])

    def test_only_the_last_40_entries_are_kept(self):
        from tests.test_m3_preview_logic import BuildHarness
        h = BuildHarness(verified=False)
        h.engine.core.trace = [{'round': i, 'failing': ['A1'], 'changed': []} for i in range(55)]
        h.run()
        self.assertEqual([t['round'] for t in h.final['evidence_json']['repair_trace']], list(range(15, 55)))


class TheStopIsReported(unittest.TestCase):
    def test_the_rehearsal_log_shows_the_refusal(self):
        from omni_prod.rehearsal import trace_line
        e, _, _ = engine([PLAN_ONLY] * 6)
        e.build('p')
        line = trace_line(e.trace[0])
        self.assertIn('plan_edit_refused=[".omni/project.json"]', line)

    def test_the_owner_cost_report_groups_builds_by_stop_reason(self):
        from omni_prod.owner_costs import _assemble, render_html
        now = datetime(2026, 12, 4, tzinfo=timezone.utc)
        created = now - timedelta(days=1)

        def build(bid, status, reason):
            ev = {'repair_stop_reason': reason} if reason else {}
            return (bid, status, None, created, None, None, 2, None, None, ev, True, None, None, None, None, None)

        def call(bid, seq, task, cost):
            return (bid, seq, 'model', task, 'm', '', 10, 10, Decimal(cost), None, None, 'ok', created)
        builds = [build('b1', 'failed', 'plan_edit_refused'), build('b2', 'failed', 'plan_edit_refused'),
                  build('b3', 'ready', 'passed'), build('b4', 'failed', None), build('b5', 'failed', {'x': 1})]
        attempts = [call('b1', 1, 'repair', '0.30'), call('b1', 2, 'codegen', '0.50'), call('b2', 1, 'repair', '0.20'),
                    call('b3', 1, 'repair', '0.10')]
        report = _assemble(builds, attempts, [], [], [], [], [], days=14, scope='owner', since=now - timedelta(days=14),
                           now=now)
        by = report['per_repair_stop_reason']
        self.assertEqual(by['plan_edit_refused'], {'builds': 2, 'ready': 0, 'known_cost_usd': '1.000000',
                                                   'repair_cost_usd': '0.500000', 'repair_calls': 2})
        self.assertEqual(by['passed']['ready'], 1)
        self.assertEqual(by['not_recorded']['builds'], 1)    # never folded into another reason
        self.assertEqual({b['build_id']: b['repair_stop_reason'] for b in report['builds']}['b4'], 'not_recorded')
        self.assertEqual(by['not_text']['builds'], 1)         # a non-string reason: its own bucket, not 'not_recorded'
        self.assertEqual(by['not_recorded']['builds'], 1)
        self.assertEqual(sum(v['builds'] for v in by.values()), len(report['builds']))   # every build counted once
        self.assertIn('plan_edit_refused', render_html(report))


@unittest.skipUnless(__import__('shutil').which('node'), 'node is required to execute app.js stopReasonLine()')
class TheCustomerReadsTheNewStop(unittest.TestCase):
    """The words exist in all three languages (the regex test of test_repair_stop_reason_ui.py covers he and en only), say
    "twice" only for the stop that is a real second refusal, and the first-refusal-on-the-last-round stop says rounds."""

    def _line(self, reason, lang):
        from tests.test_repair_stop_reason_ui import failed_build, js_stop_reason_line
        return js_stop_reason_line(failed_build(reason), lang)

    def test_plan_edit_refused_has_words_in_he_en_and_ar(self):
        for lang in ('he', 'en', 'ar'):
            line = self._line('plan_edit_refused', lang)
            self.assertTrue(line and 'plan_edit_refused' not in line, (lang, line))
        self.assertIn('twice', self._line('plan_edit_refused', 'en'))

    def test_the_engines_label_for_a_first_refusal_on_the_last_round_does_not_say_twice(self):
        e, _, _ = engine([PLAN_ONLY] * 6, rounds=1)
        reason = e.build('p').stop_reason                  # the engine's own string
        for lang, twice in (('en', 'twice'), ('he', 'פעמיים'), ('ar', 'مرتين')):
            self.assertNotIn(twice, self._line(reason, lang), (lang, reason))


class ANoChangeSubmitIsRecorded(unittest.TestCase):
    def test_the_repairers_reason_is_kept(self):
        from tests.test_agentic_repair import BASE, _Fallback, _Gw, _Spec as Spec
        from omni_prod.agentic_repair import AgenticRepairAgent
        why = 'no change needed: the failures stem from the check heuristics, not the code'
        fb = _Fallback()
        agent = AgenticRepairAgent(_Gw([{'action': 'submit', 'note': why}]), fallback=fb, max_steps=4)
        out = agent.repair(spec=Spec(), repo_summary={'_repository': dict(BASE), 'candidate_files': []}, failures=[])
        self.assertEqual((out, fb.calls), (('fallback',), 1))          # the round is still answered, as before
        self.assertEqual(agent.trace[-1], {'result': 'no_change', 'reason': why, 'then': 'fallback'})


if __name__ == '__main__':
    unittest.main()
