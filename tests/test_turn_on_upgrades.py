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

from tests.test_stage_routing import OWNER, FABLE, OPUS, OPUS_5_6, SONNET, SONNET_5_6, _Provider, _gw, _on
from tests.test_write_env_dedicated_secrets import run, values

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / 'infra' / 'worker-host' / 'model-catalog.json'
UPGRADES = {'OMNI_SITE_PAGES': 'on', 'OMNI_REVIEW_FULL_PAGE': 'on', 'OMNI_APPLE_COMPLETION': 'on', 'OMNI_PROMPT_CACHE': 'on',
            'OMNI_STAGE_ROUTING': 'owner', 'OMNI_SITE_CREW': 'owner', 'OMNI_SITE_CREW_CODE': 'owner',
            'OMNI_SITE_CREW_GAME': 'owner'}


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
            self.assertEqual(site_content.crew_mode(), 'owner')
            self.assertEqual(site_content.crew_code_mode(), 'owner')
            self.assertEqual(site_content.crew_game_mode(), 'owner')

    def test_the_website_crew_is_on_for_the_owner_account_alone_and_an_unknown_value_raises(self):
        """The owner, 2026-12-13 ("תמזג ותפעיל"): the crew is turned on by the value the real write-env.sh writes; CLAUDE.md
        section 6: only the owner's account (pricing.owner_account), never another, and no `all`."""
        from omni_prod import site_content
        code, out, dotenv = run()
        self.assertEqual(code, 0, out)
        (written,) = values(dotenv, 'OMNI_SITE_CREW')
        with mock.patch.dict(os.environ, {'OMNI_SITE_CREW': written}):
            self.assertTrue(site_content.crew_on(OWNER))
            for other in ('usr_someone_else', 'usr_0000000000000000', None, ''):
                self.assertFalse(site_content.crew_on(other), other)
        for bad in ('all', 'on', 'true', 'owners'):
            with mock.patch.dict(os.environ, {'OMNI_SITE_CREW': bad}), self.assertRaises(ValueError, msg=bad):
                site_content.crew_on(OWNER)
        with mock.patch.dict(os.environ, {'OMNI_SITE_CREW': 'off'}):
            self.assertFalse(site_content.crew_on(OWNER))

    def test_the_crew_on_the_code_builder_is_on_for_the_owner_account_alone_and_an_unknown_value_raises(self):
        """The owner, 2026-12-14 ("the design crew must be in EVERY build"): the value the real write-env.sh writes turns the
        crew on for the code builder, for the owner's account alone, and only with the crew's own flag on as well."""
        from omni_prod import site_content
        code, out, dotenv = run()
        self.assertEqual(code, 0, out)
        (written,) = values(dotenv, 'OMNI_SITE_CREW_CODE')
        crew = 'owner'           # the crew's own flag as the worker writes it (its own test above reads it from write-env.sh)
        with mock.patch.dict(os.environ, {'OMNI_SITE_CREW_CODE': written, 'OMNI_SITE_CREW': crew}):
            self.assertTrue(site_content.crew_code_on(OWNER))
            for other in ('usr_someone_else', 'usr_0000000000000000', None, ''):
                self.assertFalse(site_content.crew_code_on(other), other)
        with mock.patch.dict(os.environ, {'OMNI_SITE_CREW_CODE': written, 'OMNI_SITE_CREW': 'off'}):
            self.assertFalse(site_content.crew_code_on(OWNER))
        for bad in ('all', 'on', 'true', 'owners'):
            with mock.patch.dict(os.environ, {'OMNI_SITE_CREW_CODE': bad, 'OMNI_SITE_CREW': crew}), \
                    self.assertRaises(ValueError, msg=bad):
                site_content.crew_code_on(OWNER)
        with mock.patch.dict(os.environ, {'OMNI_SITE_CREW_CODE': 'off', 'OMNI_SITE_CREW': crew}):
            self.assertFalse(site_content.crew_code_on(OWNER))

    def test_the_crew_on_the_game_builder_is_on_for_the_owner_account_alone_and_an_unknown_value_raises(self):
        """The owner, 2026-12-14, of games ("צוות העיצוב יתחיל לעבוד על זה"): the value the real write-env.sh writes turns the
        crew on for the game builder, for the owner's account alone, and only with the crew's own flag on as well."""
        from omni_prod import site_content
        code, out, dotenv = run()
        self.assertEqual(code, 0, out)
        (written,) = values(dotenv, 'OMNI_SITE_CREW_GAME')
        crew = 'owner'           # the crew's own flag as the worker writes it (its own test above reads it from write-env.sh)
        with mock.patch.dict(os.environ, {'OMNI_SITE_CREW_GAME': written, 'OMNI_SITE_CREW': crew}):
            self.assertTrue(site_content.crew_game_on(OWNER))
            for other in ('usr_someone_else', 'usr_0000000000000000', None, ''):
                self.assertFalse(site_content.crew_game_on(other), other)
        with mock.patch.dict(os.environ, {'OMNI_SITE_CREW_GAME': written, 'OMNI_SITE_CREW': 'off'}):
            self.assertFalse(site_content.crew_game_on(OWNER))
        for bad in ('all', 'on', 'true', 'owners'):
            with mock.patch.dict(os.environ, {'OMNI_SITE_CREW_GAME': bad, 'OMNI_SITE_CREW': crew}), \
                    self.assertRaises(ValueError, msg=bad):
                site_content.crew_game_on(OWNER)
        with mock.patch.dict(os.environ, {'OMNI_SITE_CREW_GAME': 'off', 'OMNI_SITE_CREW': crew}):
            self.assertFalse(site_content.crew_game_on(OWNER))


class TheModelCatalog(unittest.TestCase):
    """Opus and Fable are enrolled but disabled (PENDING_LIVE_VERIFICATION, quality 0), and a disabled model has no endpoint, so
    the owner's stage plan (which names them) could not bind on the real worker. They are `stage_only` in the shipped catalog:
    still disabled for every normal route, the probe and the matrix, and reachable ONLY through the plan."""

    @classmethod
    def setUpClass(cls):
        from omni_prod.model_catalog import parse_model_catalog
        cls.text = CATALOG.read_text(encoding='utf-8')
        cls.catalog = parse_model_catalog(cls.text, {'ANTHROPIC_API_KEY': 'sk-ant-' + 'x' * 30})

    def row(self, catalog, model):
        return next(m for m in catalog if m.option.model == model)

    def test_with_the_anthropic_key_opus_and_fable_are_stage_endpoints_and_nothing_else_about_them_changed(self):
        for model, name in (('claude-opus-5-5', OPUS), ('claude-fable-5-2', FABLE), ('claude-opus-5-6', OPUS_5_6),
                            ('claude-sonnet-5-6', SONNET_5_6)):
            m = self.row(self.catalog, model)
            self.assertIsNone(m.endpoint, model)                  # no normal route
            self.assertFalse(m.option.enabled, model)
            self.assertEqual(m.option.quality, 0)
            self.assertEqual(m.stage_endpoint.name, name)
            self.assertEqual(m.status, 'NOT_CONFIGURED')
        self.assertEqual({m.endpoint.name for m in self.catalog if m.endpoint is not None}, {SONNET})

    def test_without_the_anthropic_key_there_is_no_stage_endpoint_and_the_plan_refuses_to_bind(self):
        from omni_prod.model_catalog import parse_model_catalog
        from omni_prod.model_gateway import ModelGatewayError
        from omni_prod import stage_routing as S
        keyless = parse_model_catalog(self.text, {'ANTHROPIC_API_KEY': ''})
        self.assertIsNone(self.row(keyless, 'claude-opus-5-5').stage_endpoint)
        # a worker that has the other providers' keys but not Anthropic's: the plan names models it cannot reach
        others = parse_model_catalog(self.text, {'GEMINI_API_KEY': 'g' * 30, 'OPENAI_API_KEY': 'o' * 30, 'ANTHROPIC_API_KEY': ''})
        gw = _gw(others)
        with _on(), self.assertRaises(ModelGatewayError) as ctx:
            S.bind(gw, OWNER, {})
        self.assertIn(OPUS, str(ctx.exception))

    def test_a_stage_only_entry_must_be_a_real_boolean_and_an_enabled_one_routes_normally_with_no_second_endpoint(self):
        import json as _json
        from omni_prod.model_catalog import ModelCatalogError, parse_model_catalog
        rows = _json.loads(self.text)
        opus = next(r for r in rows if r['model'] == 'claude-opus-5-5')
        keys = {'ANTHROPIC_API_KEY': 'k' * 20}
        for bad in ('yes', 1, None):
            with self.assertRaises(ModelCatalogError, msg=repr(bad)):
                parse_model_catalog(_json.dumps([{**opus, 'stage_only': bad}]), keys)
        # the day the owner measures Opus and enables it (explicit quality), it is an ordinary route and has no stage copy
        enabled = parse_model_catalog(_json.dumps([{**opus, 'enabled': True, 'quality': 85}]), keys)[0]
        self.assertIsNotNone(enabled.endpoint)
        self.assertIsNone(enabled.stage_endpoint)

    def test_the_gateway_never_ranks_a_stage_model_and_no_task_goes_to_it_without_the_plan(self):
        gw = _gw(self.catalog)
        self.assertEqual({m.endpoint.name for m in gw.ranked}, {SONNET})
        self.assertEqual(set(gw.stage_models), {OPUS, FABLE, OPUS_5_6, SONNET_5_6})
        for task in ('codegen', 'review', 'repair', 'general', 'qa'):
            try:
                gw.complete_json(system='s', user='u', max_tokens=2000, task=task)
            except Exception:
                pass          # a task the one catalog model cannot serve is not what this asks
        self.assertTrue(_Provider.calls)
        self.assertFalse({n for n, _ in _Provider.calls} & {OPUS, FABLE, OPUS_5_6, SONNET_5_6}, _Provider.calls)
        # the owner, 2026-12-07: the architecture alone is led by Opus for every account, with no plan (and never Fable)
        _Provider.calls.clear()
        gw.complete_json(system='s', user='u', max_tokens=2000, task='architecture')
        self.assertEqual([n for n, _ in _Provider.calls], [OPUS])

    def test_with_the_plan_the_owner_gets_fable_for_the_architecture_and_opus_for_the_code_on_the_real_catalog(self):
        from omni_prod import stage_routing as S
        from omni_prod.model_catalog import parse_model_catalog
        catalog = parse_model_catalog(self.text, {'ANTHROPIC_API_KEY': 'sk-ant-' + 'x' * 30,
                                                  'GEMINI_API_KEY': 'gemini-' + 'x' * 30})
        gw = _gw(catalog)
        with _on():
            S.bind(gw, OWNER, {})
        for task in ('architecture', 'codegen', 'review', 'repair'):
            gw.complete_json(system='s', user='u', max_tokens=2000, task=task)
        self.assertEqual([n for n, _ in _Provider.calls], [FABLE, OPUS_5_6, OPUS, SONNET_5_6])

    def test_another_account_with_the_flag_on_gets_no_plan_and_no_stage_model(self):
        from omni_prod import stage_routing as S
        gw = _gw(self.catalog)
        with _on():
            self.assertIsNone(S.bind(gw, 'usr_someone_else', {}))
        gw.complete_json(system='s', user='u', max_tokens=2000, task='codegen')
        self.assertEqual([n for n, _ in _Provider.calls], [SONNET])


if __name__ == '__main__':
    unittest.main()
