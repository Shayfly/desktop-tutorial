"""bld_c64120ec (the owner's bakery site, 2026-11-30): a repair dead end, fixed at six places.

The model's own tests/test_site.py had three wrong assertions (a short-substring "absent" check that matched inside
"אספרסו", a run "מחמצת כפרית 24 ₪" that the page shows as two elements, a CSS regex that rejects var()). Round 3 tried to
fix the test; the guard refused the tuple edit, reverted it, and the loop reported "the model changed nothing".

Real paths: the real guard (judge / TestEditLedger), the real AutonomousProductEngine loop, the real
RemoteSandboxRepositoryExecutor (validate_snapshot, validate_command, a real pytest run of the real failing test file),
the real ControlledExecutor log and the real pre-flight."""
import unittest

from omni_prod.autonomous_core import AcceptanceFailure, AutonomousProductEngine, ExecutionReport
from omni_prod.product_spec import AcceptanceCriterion, ProductSpec, Requirement
from omni_prod.repository_patch import parse_patch
from omni_prod.test_edit_guard import customer_facts, judge

FACTS = customer_facts('מאפייה "שיפון" ברחוב הרצל 12, חיפה. טלפון 04-8123456. פתוח 07:00–19:00. מחמצת כפרית 24 ₪.')

# the round-3 line of the build, and the repair the model wrote
HEAD = ('def test_a3_absent():\n    t = visible_text(PAGE)\n')
LOOP = '    for s in ("פרס", "מבצע", "משלוח חינם"):\n'
BODY = '        assert s not in t\n'
OLD = HEAD + LOOP + BODY
NEW = HEAD + '    for s in ("מבצע", "משלוח חינם"):\n' + BODY


class LoopLiteralsAllowed(unittest.TestCase):
    def test_removing_a_literal_that_matches_inside_another_word_is_allowed_and_counted(self):
        v = judge(OLD, NEW, FACTS)
        self.assertTrue(v.allowed, v.reason)
        self.assertEqual(v.edits[0][1], ('"פרס"', '"מבצע"', '"משלוח חינם"'))
        self.assertEqual(v.edits[0][2], ('"מבצע"', '"משלוח חינם"'))

    def test_adding_a_literal_is_allowed(self):
        self.assertTrue(judge(OLD, OLD.replace('"משלוח חינם"', '"משלוח חינם", "קופון"'), FACTS).allowed)

    def test_emptying_the_tuple_is_refused(self):
        for empty in ('()', '(,)', '[]'):
            v = judge(OLD, OLD.replace('("פרס", "מבצע", "משלוח חינם")', empty), FACTS)
            self.assertFalse(v.allowed, empty)

    def test_a_tuple_that_is_no_longer_literals_is_refused(self):
        for code in ('tuple()', '(x for x in ())', '("מבצע", str())', 'range(0)'):
            v = judge(OLD, OLD.replace('("פרס", "מבצע", "משלוח חינם")', code), FACTS)
            self.assertFalse(v.allowed, code)

    def test_a_loop_whose_assert_is_gone_or_neutralised_is_refused(self):
        self.assertFalse(judge(OLD, NEW.replace(BODY, ''), FACTS).allowed)              # assert removed
        self.assertFalse(judge(OLD, NEW.replace(BODY, '        pass\n'), FACTS).allowed)  # replaced by a no-op
        self.assertFalse(judge(OLD, NEW.replace('assert s not in t', 'assert t'), FACTS).allowed)

    def test_a_loop_that_never_asserts_on_its_variable_is_refused(self):
        was = OLD.replace('assert s not in t', 'assert t')
        self.assertFalse(judge(was, was.replace('"פרס", ', ''), FACTS).allowed)

    def test_another_loop_variable_or_container_is_refused(self):
        self.assertFalse(judge(OLD, NEW.replace('for s in', 'for u in'), FACTS).allowed)

    def test_a_customer_fact_in_the_loop_is_never_edited(self):
        was = OLD.replace('"פרס"', '"04-8123456"')
        self.assertFalse(judge(was, was.replace('"04-8123456", ', ''), FACTS).allowed)

    def test_a_body_edit_next_to_the_loop_edit_is_still_refused(self):
        self.assertFalse(judge(OLD, NEW.replace('assert s not in t', 'assert s not in t or True'), FACTS).allowed)


SPEC = ProductSpec(title='Bakery', summary='a bakery site', stack=('python',),
                   requirements=(Requirement('R1', 'the page'),),
                   acceptance=(AcceptanceCriterion('A1', 'R1', 'opens'),))
APP = 'TITLE = "x"\n'


def _engine(repairs, passing):
    class Architect:
        def create_spec(self, prompt): return SPEC

    class Generator:
        def generate(self, spec):
            return parse_patch({'files': [{'path': 'app.py', 'content': APP}, {'path': 'tests/test_site.py', 'content': OLD}]})

    class Repairer:
        def __init__(self): self.seen = []
        def repair(self, *, spec, repo_summary, failures):
            self.seen.append(failures)
            return parse_patch({'files': repairs.pop(0)})

    class Executor:
        def __init__(self): self.runs = []
        def execute(self, *, repository, spec):
            self.runs.append(dict(repository))
            if passing(repository):
                return ExecutionReport(True)
            return ExecutionReport(False, (AcceptanceFailure('A1', f'fail {len(self.runs)}'),))

    rep, ex = Repairer(), Executor()
    return AutonomousProductEngine(architect=Architect(), generator=Generator(), repairer=rep, executor=ex,
                                   max_repair_rounds=4), rep, ex


EMPTIED = OLD.replace('("פרס", "מבצע", "משלוח חינם")', '()')


class RefusedTestEditIsNamedAndGetsOneMoreRound(unittest.TestCase):
    def test_a_loop_edit_that_is_allowed_passes_the_build(self):
        eng, _, ex = _engine([[{'path': 'tests/test_site.py', 'content': NEW}]], lambda r: r['tests/test_site.py'] == NEW)
        result = eng.build('מאפייה')
        self.assertEqual(result.status, 'ready')
        self.assertEqual(eng.test_edits.evidence()['counted'], 1)

    def test_a_refused_only_change_is_not_reported_as_unchanged(self):
        eng, rep, _ = _engine([[{'path': 'tests/test_site.py', 'content': EMPTIED}],
                               [{'path': 'tests/test_site.py', 'content': EMPTIED}]], lambda r: False)
        result = eng.build('מאפייה')
        self.assertEqual(result.stop_reason, 'test_edit_refused')
        self.assertEqual(len(rep.seen), 2)                  # bounded: one more round, then it stops by its own name
        told = [f for f in rep.seen[1] if f['acceptance_id'] == 'TEST_EDIT_REFUSED']
        self.assertEqual(len(told), 1)
        self.assertIn('the loop of the test was emptied', told[0]['message'])
        self.assertIn('for s in', told[0]['message'])

    def test_the_extra_round_can_fix_the_product_and_pass(self):
        fixed_app = APP + '# fixed\n'
        eng, rep, _ = _engine([[{'path': 'tests/test_site.py', 'content': EMPTIED}],
                               [{'path': 'app.py', 'content': fixed_app}]], lambda r: r['app.py'] == fixed_app)
        result = eng.build('מאפייה')
        self.assertEqual(result.status, 'ready')
        self.assertEqual(len(rep.seen), 2)


if __name__ == "__main__":
    unittest.main()
