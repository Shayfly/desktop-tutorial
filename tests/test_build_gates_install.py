"""The worker's gate install is one callable step (tool engine PR 1, docs/design/tool-engine.md section 4).

`worker_tasks.BuildGates.install` (alias `install_build_gates`) is the body that was inline in `_run_live_build_job`,
moved unchanged. These tests pin what it installs and in which order, on the worker's own chain (the real stage
executors and the real install functions), and that the worker runs exactly this step: a gate dropped, reordered or
installed somewhere else fails here (tests/negative_controls/build_gates_install.json)."""
import ast
import inspect
import os
import textwrap
import unittest
from types import SimpleNamespace
from unittest import mock

from omni_prod import worker_tasks as W
from omni_prod.consistency_gate import ConsistencyGateExecutor
from omni_prod.dependency_policy import DependencyGateExecutor
from omni_prod.preview_smoke import PreviewReadyExecutor
from omni_prod.quality_gate import QualityAwareExecutor
from omni_prod.skill_units.gate import WORKER_GATES
from omni_prod.verification_group import VerificationGroup


class Sandbox:
    def execute(self, *, repository, spec):
        raise AssertionError('not reached: the install only wraps the chain')


PROMPT = 'אתר לבית קפה'

# Outermost first. G-APPLE is installed last, so it wraps everything; the skill-unit gates sit right above the
# investor_app chain, the last installed (PRO) outermost.
EXPECTED_WRAPPERS = ['AppleGateExecutor', 'ClickFlowExecutor', 'AssetMarkerExecutor', 'AppStatesExecutor',
                     'RtlVerifyExecutor', 'RuntimeLoadExecutor'] + ['SkillGateExecutor'] * len(WORKER_GATES)


def installed(prompt=PROMPT):
    threshold = DependencyGateExecutor(ConsistencyGateExecutor(Sandbox()))
    base = QualityAwareExecutor(VerificationGroup(threshold, (PreviewReadyExecutor(threshold),)), minimum_score=80)
    engine = SimpleNamespace(executor=base)
    env = {k: v for k, v in os.environ.items() if not k.startswith('OMNI_')}   # every gate at its default mode
    with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(W, 'carries_own_pictures', lambda e: True):
        out = W.install_build_gates(engine, build_prompt=prompt, prompt=prompt,
                                    request={'user_id': 'u1', 'public_project_id': None},
                                    attempt_pool=None, workspace=None, gateway=None)
    chain, e = [], engine.executor
    while e is not base:
        chain.append(e)
        e = e._inner
    return engine, chain, out


class BuildGatesInstall(unittest.TestCase):
    def test_every_gate_in_the_worker_order(self):
        _, chain, _ = installed()
        self.assertEqual([type(e).__name__ for e in chain], EXPECTED_WRAPPERS)

    def test_the_skill_unit_gates_are_worker_gates_in_their_order(self):
        _, chain, _ = installed()
        gates = [e.gate for e in chain if type(e).__name__ == 'SkillGateExecutor']
        self.assertEqual(gates[::-1], list(WORKER_GATES))     # installed in WORKER_GATES order, the last outermost

    def test_the_worker_gates_rules_are_carried_to_the_generator(self):
        calls = []
        with mock.patch('omni_prod.skill_units.gate.carry_rules', lambda engine, gates: calls.append(tuple(gates))):
            installed()
        self.assertEqual(calls, [tuple(WORKER_GATES)])

    def test_the_prompt_each_install_extends_is_the_one_that_comes_back(self):
        # A4 and G-APPLE return the build prompt with their rules added; the next install and the build must get it.
        # Here each marks the prompt it returns, so a dropped assignment or a wrong return shows as a missing mark.
        from omni_prod import a4, g_apple
        real_a4, real_apple = a4.install, g_apple.install
        seen = {}

        def a4_marks(engine, *, prompt):
            return real_a4(engine, prompt=prompt) + ' [A4]'

        def apple_marks(engine, *, prompt, **kw):
            seen['apple_got'] = prompt
            return real_apple(engine, prompt=prompt, **kw) + ' [APPLE]'

        with mock.patch.object(a4, 'install', a4_marks), mock.patch.object(g_apple, 'install', apple_marks):
            _, _, out = installed()
        self.assertTrue(seen['apple_got'].endswith(' [A4]'), seen['apple_got'][-40:])
        self.assertTrue(out.endswith(' [A4] [APPLE]'), out[-40:])

    def test_the_worker_passes_its_own_values_to_the_step(self):
        tree = ast.parse(textwrap.dedent(inspect.getsource(W._run_live_build_job)))
        calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                 and n.func.attr == 'install' and isinstance(n.func.value, ast.Name) and n.func.value.id == 'BuildGates']
        self.assertEqual(len(calls), 1)
        call = calls[0]
        self.assertEqual([a.id for a in call.args if isinstance(a, ast.Name)], ['engine'])
        self.assertEqual({k.arg: getattr(k.value, 'id', None) for k in call.keywords},
                         {'build_prompt': 'build_prompt', 'prompt': 'prompt', 'request': 'request',
                          'attempt_pool': 'attempt_pool', 'workspace': 'workspace', 'gateway': 'gateway'})

    def test_the_worker_runs_this_step_and_installs_no_gate_itself(self):
        src = inspect.getsource(W._run_live_build_job)
        self.assertEqual(src.count('BuildGates.install('), 1)
        for name in ('install_skill_gate', 'install_window_gate', 'install_runtime_load', 'install_rtl_verify',
                     'install_app_states', 'install_app_design', 'install_asset_plan', 'install_asset_marker_gate',
                     'install_click_flow', 'install_apple_gate', 'carry_rules('):
            self.assertNotIn(name, src, name)


if __name__ == '__main__':
    unittest.main()
