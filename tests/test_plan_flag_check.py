"""The deploy stops before the drain when the worker secret holds an unknown OMNI_PLAN_DRIVEN: it would end every build.

Real path: the real write-env.sh writes the .env from a worker secret (as on the host) and the real module runs in its own
process with that environment, as the deploy step runs it in the new image.
"""
import os
import subprocess
import sys
import unittest
from pathlib import Path

import yaml

from tests.test_write_env_dedicated_secrets import run

ROOT = Path(__file__).resolve().parents[1]


def check(overrides=None):
    code, out, dotenv = run({'ANTHROPIC_API_KEY': 'secret-a-value'}, overrides=overrides)
    assert code == 0, out
    env = dict(line.split('=', 1) for line in dotenv.splitlines() if '=' in line and not line.startswith('#'))
    env.update(PATH=os.environ['PATH'], PYTHONPATH=str(ROOT))
    p = subprocess.run([sys.executable, '-m', 'omni_prod.plan_flag_check'], env=env, cwd=ROOT, capture_output=True, text=True,
                       timeout=60)
    return p.returncode, p.stdout + p.stderr, env


class ThePlanFlagCheck(unittest.TestCase):
    def test_the_environment_the_repository_writes_leaves_the_flag_off(self):
        code, out, env = check()
        self.assertEqual((code, 'OMNI_PLAN_DRIVEN' in env), (0, False), out)
        self.assertIn('PASS OMNI_PLAN_DRIVEN is off', out)

    def test_off_and_owner_pass_and_say_which(self):
        for value, said in (('off', 'is off'), ('owner', 'is owner')):
            code, out, _ = check(f'OMNI_PLAN_DRIVEN={value}')
            self.assertEqual(code, 0, out)
            self.assertIn(said, out)

    def test_an_unknown_value_in_the_secret_stops_the_deploy_and_is_not_printed(self):
        for value in ('1', 'ownr', 'secretlooking-value'):
            with self.subTest(value):
                code, out, env = check(f'OMNI_PLAN_DRIVEN={value}')
                self.assertEqual((code, env['OMNI_PLAN_DRIVEN']), (1, value), out)
                [line] = out.splitlines()
                self.assertTrue(line.startswith('::error title=plan flag::OMNI_PLAN_DRIVEN is neither'), line)
                self.assertNotIn(value, line)

    def test_the_code_writers_tools_flag_is_read_too(self):
        for value, said in (('off', 'is off'), ('owner', 'is owner')):
            code, out, _ = check(f'OMNI_CODEGEN_TOOLS={value}')
            self.assertEqual(code, 0, out)
            self.assertIn(f'PASS OMNI_CODEGEN_TOOLS {said}', out)
        for value in ('1', 'ownr', 'secretlooking-value'):
            with self.subTest(value):
                code, out, env = check(f'OMNI_CODEGEN_TOOLS={value}')
                self.assertEqual((code, env['OMNI_CODEGEN_TOOLS']), (1, value), out)
                [line] = out.splitlines()
                self.assertTrue(line.startswith('::error title=code tools flag::OMNI_CODEGEN_TOOLS is neither'), line)
                self.assertNotIn(value, line)

    def test_the_compact_tools_flag_is_read_too(self):
        for value, said in (('off', 'is off'), ('owner', 'is owner')):
            code, out, _ = check(f'OMNI_CODEGEN_TOOLS_COMPACT={value}')
            self.assertEqual(code, 0, out)
            self.assertIn(f'PASS OMNI_CODEGEN_TOOLS_COMPACT {said}', out)
        code, out, _ = check('OMNI_CODEGEN_TOOLS_COMPACT=secretlooking-value')
        [line] = out.splitlines()
        self.assertEqual((code, line.startswith('::error title=compact code tools flag::OMNI_CODEGEN_TOOLS_COMPACT is neither')),
                         (1, True), out)
        self.assertNotIn('secretlooking-value', line)

    def test_the_organisations_flag_is_read_too(self):
        for value, said in (('off', 'is off'), ('on', 'is on'), ('owner', "is owner: the owner's account only")):
            code, out, _ = check(f'OMNI_TENANT_ISOLATION_CHECK={value}')
            self.assertEqual(code, 0, out)
            self.assertIn(f'PASS OMNI_TENANT_ISOLATION_CHECK {said}', out)
        code, out, _ = check('OMNI_TENANT_ISOLATION_CHECK=secretlooking-value')
        [line] = out.splitlines()
        self.assertEqual((code, line.startswith('::error title=organisations flag::')), (1, True), out)
        self.assertNotIn('secretlooking-value', line)

    def test_the_business_kit_flag_is_read_too(self):
        for value, code in (('off', 0), ('on', 0), ('owner', 0), ('secretlooking-value', 1)):
            got, out, _ = check(f'OMNI_BUSINESS_KIT={value}')
            self.assertEqual(got, code, out)
            self.assertIn('::error title=business kit flag::' if code else f'PASS OMNI_BUSINESS_KIT is {value}', out)
            self.assertNotIn('secretlooking-value', out)

    def test_two_unknown_values_are_both_named(self):
        code, out, _ = check('OMNI_PLAN_DRIVEN=1\nOMNI_CODEGEN_TOOLS=1')
        self.assertEqual((code, [line.split('::')[1] for line in out.splitlines()]),
                         (1, ['error title=plan flag', 'error title=code tools flag']), out)

    def test_the_deploy_runs_it_in_the_new_image_before_the_drain_and_nothing_softens_it(self):
        steps = yaml.safe_load((ROOT / '.github/workflows/deploy-worker.yml').read_text(encoding='utf-8'))['jobs']['deploy']['steps']
        [at] = [i for i, s in enumerate(steps) if 'omni_prod.plan_flag_check' in s.get('run', '')]
        names, ids = [s.get('name') for s in steps], [s.get('id') for s in steps]
        self.assertLess(names.index('Build images'), at)
        self.assertLess(at, ids.index('drain'))
        self.assertEqual(steps[at]['run'], 'docker compose run --rm --no-deps -T worker python -m omni_prod.plan_flag_check')
        self.assertFalse({'continue-on-error', 'if'} & set(steps[at]))


if __name__ == '__main__':
    unittest.main()
