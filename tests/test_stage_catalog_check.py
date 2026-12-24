"""The deploy stops before the drain when the worker's catalog cannot serve the owner's stage plan (review of #906, F1).

Real path: the real write-env.sh writes the .env from a worker secret (as on the host) and the real module runs in its own
process with that environment, as the deploy step runs it in the new image. Mutations: tests/negative_controls/models_5_6.json.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

import yaml

from tests.test_write_env_dedicated_secrets import run

ROOT = Path(__file__).resolve().parents[1]
CATALOG = json.loads((ROOT / 'infra/worker-host/model-catalog.json').read_text(encoding='utf-8'))
NEW = ('anthropic-claude-opus-5-6', 'anthropic-claude-sonnet-5-6')
KEYS = {'ANTHROPIC_API_KEY': 'secret-a-value', 'GEMINI_API_KEY': 'secret-g-value'}


def check(*, overrides=None, keys=KEYS):
    code, out, dotenv = run(dict(keys), overrides=overrides, OMNI_MODEL_CATALOG_JSON=None)      # not in the secret: the repository's
    assert code == 0, out
    env = dict(line.split('=', 1) for line in dotenv.splitlines() if '=' in line and not line.startswith('#'))
    env.update(PATH=os.environ['PATH'], PYTHONPATH=str(ROOT))
    p = subprocess.run([sys.executable, '-m', 'omni_prod.stage_catalog_check'], env=env, cwd=ROOT, capture_output=True,
                       text=True, timeout=60)
    return p.returncode, p.stdout + p.stderr


def _pinned(rows):
    return 'OMNI_MODEL_CATALOG_JSON=' + json.dumps(rows, separators=(',', ':'))


OLD = _pinned([row for row in CATALOG if row['name'] not in NEW])


class TheStageCatalogCheck(unittest.TestCase):
    def test_the_repository_catalog_passes(self):
        code, out = check()
        self.assertEqual(code, 0, out)
        self.assertIn('::notice title=stage catalog::PASS every model', out)

    def test_an_older_catalog_kept_in_the_secret_fails_and_names_the_missing_models_only(self):
        code, out = check(overrides=OLD)
        self.assertEqual(code, 1, out)
        [line] = out.splitlines()
        self.assertIn('remove OMNI_MODEL_CATALOG_JSON', line)
        self.assertNotIn('without a key', line)
        self.assertIn('on the worker: ' + ', '.join(NEW) + '. ', line)
        for hidden in (*KEYS.values(), 'https://', 'anthropic-claude-opus-5-5', '_per_million'):
            self.assertNotIn(hidden, line)

    def test_a_model_without_its_key_fails(self):
        code, out = check(keys={'GEMINI_API_KEY': 'secret-g-value'})
        self.assertEqual(code, 1, out)
        self.assertIn('anthropic-claude-opus-5-6', out)
        self.assertNotIn('gemini-3-8-flash', out)
        self.assertIn('In the catalog without a key: set the secret ANTHROPIC_API_KEY. Then deploy again', out)
        self.assertNotIn('OMNI_MODEL_CATALOG_JSON', out)      # the catalog is fine: do not send the owner to remove it

    def test_an_older_catalog_passes_when_stage_routing_is_off(self):
        code, out = check(overrides=OLD + '\nOMNI_STAGE_ROUTING=off')
        self.assertEqual(code, 0, out)

    def test_an_unknown_mode_or_a_broken_catalog_fails_without_quoting_it(self):
        for bad in ('OMNI_STAGE_ROUTING=ownr', 'OMNI_MODEL_CATALOG_JSON={brokenvalue'):
            code, out = check(overrides=bad)
            self.assertEqual(code, 1, out)
            self.assertNotIn(bad.split('=')[1], out)

    def test_the_deploy_runs_it_in_the_new_image_before_the_drain_and_nothing_softens_it(self):
        steps = yaml.safe_load((ROOT / '.github/workflows/deploy-worker.yml').read_text(encoding='utf-8'))['jobs']['deploy']['steps']
        at = [i for i, s in enumerate(steps) if 'omni_prod.stage_catalog_check' in s.get('run', '')]
        names, ids = [s.get('name') for s in steps], [s.get('id') for s in steps]
        self.assertEqual(len(at), 1)
        self.assertLess(names.index('Build images'), at[0])
        self.assertLess(at[0], ids.index('drain'))
        self.assertEqual(steps[at[0]]['run'], 'docker compose run --rm --no-deps -T worker python -m omni_prod.stage_catalog_check')
        self.assertNotIn('continue-on-error', steps[at[0]])


if __name__ == '__main__':
    unittest.main()
