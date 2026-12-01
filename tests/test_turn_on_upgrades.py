"""The upgrades the owner turned on (2026-12-01): the worker defaults and the model catalog.

Real code throughout: the real infra/worker-host/write-env.sh on a copy (as test_write_env_dedicated_secrets), the real
shipped model-catalog.json through the real parser and the real RoutedModelGateway, the real SketchSession and the real
investor_app functions; only the provider's answer and the object store are doubles. The site-pages gate that goes with
them (a catalogue or several pages, else one page) is in tests/test_site_pages_route.py; the logo spend log is in
tests/test_logo_spend_log.py and the credit alert in tests/test_credit_alert.py.
"""
from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest import mock

from tests.test_stage_routing import OWNER, FABLE, OPUS, SONNET, _Provider, _gw, _on
from tests.test_write_env_dedicated_secrets import run, values

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / 'infra' / 'worker-host' / 'model-catalog.json'
UPGRADES = {'OMNI_SITE_PAGES': 'on', 'OMNI_REVIEW_FULL_PAGE': 'on', 'OMNI_APPLE_COMPLETION': 'on', 'OMNI_PROMPT_CACHE': 'on',
            'OMNI_STAGE_ROUTING': 'owner'}


class TheWorkerDefaults(unittest.TestCase):
    def test_every_upgrade_is_on_when_the_worker_secret_says_nothing(self):
        code, out, dotenv = run()
        self.assertEqual(code, 0, out)
        for name, value in UPGRADES.items():
            self.assertEqual(values(dotenv, name), [value], name)

    def test_an_explicit_value_wins_so_each_one_can_be_turned_off_without_a_code_change(self):
        code, out, dotenv = run(overrides='\n'.join(f'{n}=off' for n in UPGRADES if n != 'OMNI_STAGE_ROUTING'))
        self.assertEqual(code, 0, out)
        for name in UPGRADES:
            if name != 'OMNI_STAGE_ROUTING':
                self.assertEqual(values(dotenv, name), ['off'], name)
        self.assertEqual(values(dotenv, 'OMNI_STAGE_ROUTING'), ['owner'])

    def test_the_written_values_are_values_the_code_accepts(self):
        from omni_prod import site_content
        from omni_prod.g_apple import completion_mode
        from omni_prod.model_gateway import prompt_cache_on
        from omni_prod.stage_routing import stage_routing_mode
        from omni_prod.visual_qa import full_page_mode
        with mock.patch.dict(os.environ, UPGRADES):
            self.assertEqual(site_content.site_pages_mode(), 'on')
            self.assertEqual(full_page_mode(), 'on')
            self.assertEqual(completion_mode(), 'on')
            self.assertTrue(prompt_cache_on())
            self.assertEqual(stage_routing_mode(), 'owner')


class TheModelCatalog(unittest.TestCase):
    """Opus and Fable are enrolled but were disabled, so the owner's stage plan (which refuses a model that is not enabled with a
    key) could not bind on the real worker. They are enabled at quality 1: below every floor, so nothing routes to them
    without the plan."""

    @classmethod
    def setUpClass(cls):
        from omni_prod.model_catalog import parse_model_catalog
        env = {'ANTHROPIC_API_KEY': 'sk-ant-' + 'x' * 30}
        cls.catalog = parse_model_catalog(CATALOG.read_text(encoding='utf-8'), env)

    def by_name(self):
        return {m.endpoint.name: m for m in self.catalog if m.endpoint is not None}

    def test_the_shipped_catalog_routes_opus_and_fable_when_the_anthropic_key_is_there(self):
        have = self.by_name()
        for name in (OPUS, FABLE, SONNET):
            self.assertIn(name, have)
            self.assertTrue(have[name].option.enabled, name)
        self.assertEqual((have[OPUS].option.quality, have[FABLE].option.quality), (1, 1))

    def test_without_the_anthropic_key_they_stay_unrouted_and_the_plan_refuses_to_bind(self):
        from omni_prod.model_catalog import parse_model_catalog
        from omni_prod.model_gateway import ModelGatewayError
        from omni_prod import stage_routing as S
        text = CATALOG.read_text(encoding='utf-8')
        keyless = parse_model_catalog(text, {'ANTHROPIC_API_KEY': ''})
        self.assertFalse({m.option.model: m.option.enabled for m in keyless}['claude-opus-5-5'])
        # a worker that has the other providers' keys but not Anthropic's: the plan names models it cannot reach
        others = parse_model_catalog(text, {'GEMINI_API_KEY': 'g' * 30, 'OPENAI_API_KEY': 'o' * 30, 'ANTHROPIC_API_KEY': ''})
        gw = _gw(others)
        with _on(), self.assertRaises(ModelGatewayError) as ctx:
            S.bind(gw, OWNER)
        self.assertIn(OPUS, str(ctx.exception))

    def test_without_the_plan_no_task_ever_goes_to_opus_or_fable(self):
        gw = _gw(self.catalog)
        for task in ('architecture', 'codegen', 'review', 'repair', 'general', 'qa'):
            try:
                gw.complete_json(system='s', user='u', max_tokens=2000, task=task)
            except Exception:
                pass          # a task the three catalog models cannot serve is not what this asks
        self.assertTrue(_Provider.calls)
        self.assertFalse({n for n, _ in _Provider.calls} & {OPUS, FABLE}, _Provider.calls)

    def test_with_the_plan_the_owner_gets_fable_for_the_architecture_and_opus_for_the_code_on_the_real_catalog(self):
        from omni_prod import stage_routing as S
        gw = _gw(self.catalog)
        with _on():
            S.bind(gw, OWNER)
        for task in ('architecture', 'codegen', 'review', 'repair'):
            gw.complete_json(system='s', user='u', max_tokens=2000, task=task)
        self.assertEqual([n for n, _ in _Provider.calls], [FABLE, OPUS, OPUS, SONNET])


if __name__ == '__main__':
    unittest.main()
