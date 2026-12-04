"""bld_c64120ec: test-writing rules reach the model; a product module named like a standard module is seen before any
check runs (the real pre-flight inside the real engine loop)."""
import json
import unittest

from omni_prod.autonomous_core import AutonomousProductEngine, ExecutionReport
from omni_prod.build_control import BuildControl, ControlledExecutor
from omni_prod.product_spec import AcceptanceCriterion, ProductSpec, Requirement
from omni_prod.remote_sandbox import RemoteSandboxConfig, RemoteSandboxRepositoryExecutor
from omni_prod.repository_patch import parse_patch
from omni_prod.round_preflight import stdlib_shadows
from tests.test_sandbox_callers_real_policy import StubRunner

SPEC = ProductSpec(title='Bakery', summary='a bakery site', stack=('python',),
                   requirements=(Requirement('R1', 'the page'),),
                   acceptance=(AcceptanceCriterion('A1', 'R1', 'opens'),))


class TestWritingRulesReachTheModel(unittest.TestCase):
    def test_the_generation_constraints_carry_the_three_rules(self):
        from omni_prod.dependency_policy import GENERATION_CONSTRAINTS as G
        self.assertIn('whole word or a whole phrase', G)
        self.assertIn('whitespace-normalised', G)
        self.assertIn('var(--token)', G)
        self.assertIn('font-weight: var(--weight-bold)', G)


class StdlibShadowIsSeen(unittest.TestCase):
    def test_site_py_is_named_in_plain_words(self):
        repo = {'app.py': 'from site import render_page\n', 'site.py': 'def render_page(): return ""\n',
                'tests/test_site.py': 'x = 1\n', 'site_page.py': ''}
        found = stdlib_shadows(repo)
        self.assertEqual(found, [{'file': 'site.py', 'module': 'site'}])
        from omni_prod.round_preflight import shadow_failure
        self.assertIn('standard module', shadow_failure(found)['message'])

    def test_a_package_and_a_tests_module_also_shadow(self):
        repo = {'types/__init__.py': '', 'tests/string.py': '', 'tests/test_types.py': '', 'app.py': ''}
        self.assertEqual({e['module'] for e in stdlib_shadows(repo)}, {'types', 'string'})

    def test_a_tests_package_makes_its_modules_package_local_not_shadows(self):
        repo = {'tests/__init__.py': '', 'tests/string.py': '', 'tests/test_types.py': '', 'app.py': '', 'types.py': ''}
        self.assertEqual([e['file'] for e in stdlib_shadows(repo)], ['types.py'])      # the root module still shadows

    def test_the_engine_asks_the_repairer_before_the_first_check(self):
        calls = []

        class Architect:
            def create_spec(self, prompt): return SPEC

        class Generator:
            def generate(self, spec):
                return parse_patch({'files': [{'path': 'app.py', 'content': 'from site import render_page\n'},
                                              {'path': 'site.py', 'content': 'def render_page(): pass\n'}]})

        class Repairer:
            def repair(self, *, spec, repo_summary, failures):
                calls.append(failures[0]['message'])
                return parse_patch({'files': [{'path': 'site.py', 'content': None},
                                              {'path': 'site_page.py', 'content': 'def render_page(): pass\n'},
                                              {'path': 'app.py', 'content': 'from site_page import render_page\n'}]})

        class Executor:
            def __init__(self): self.seen = []
            def execute(self, *, repository, spec):
                self.seen.append(sorted(repository))
                return ExecutionReport(True)

        ex = Executor()
        eng = AutonomousProductEngine(architect=Architect(), generator=Generator(), repairer=Repairer(), executor=ex,
                                      max_repair_rounds=2)
        eng.build('x')
        self.assertTrue(calls and 'standard module' in calls[0])
        self.assertEqual(ex.seen[0], ['app.py', 'site_page.py'])


if __name__ == '__main__':
    unittest.main()
