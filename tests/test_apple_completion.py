"""G-APPLE runs for a brief whose palette has under four colours (the owner's build "גלידה של מאיה", 2026-11-30:
the design gate said NOT_RUN, "the Design line has no four-colour palette", and nobody judged the page).

OMNI_APPLE_COMPLETION = off | on, default off (as it was), any other value raises. On, the palette is completed with no
model -- the colours the customer stated keep their roles, the rest come from the business category's catalogue palette
(site_content.render.render_contract, the completion the content route already renders with) -- the gate holds that
contract, carries it to the generator, and its evidence says where the contract came from.

The Design lines are written by the real brief writer (discovery.requirements_text) for a customer's colour answer."""
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.test_colour_roles import OWNER, prompt_with
from tests.test_g_apple import CLEAN, _Inner, _Vision, page

from omni_prod import g_apple as A
from omni_prod import site_content as SC
from omni_prod import vertical_palettes as VP
from omni_prod.g_apple import contract as C

ONE_COLOUR = prompt_with('כחול')                       # the customer named one colour
ON = {'OMNI_APPLE_COMPLETION': 'on'}


def installed(prompt, env, engine=None):
    engine = engine or SimpleNamespace(executor=_Inner())
    with mock.patch.dict(os.environ, env, clear=False):
        os.environ.pop('OMNI_GATE_APPLE', None)
        if 'OMNI_APPLE_COMPLETION' not in env:
            os.environ.pop('OMNI_APPLE_COMPLETION', None)
        built = A.install(engine, prompt=prompt, gateway=_Vision(list(CLEAN)))
    return engine, built


class TheBrief(unittest.TestCase):
    def test_the_brief_has_no_four_colour_palette(self):
        with self.assertRaises(C.ContractError) as caught:
            C.build(ONE_COLOUR)
        self.assertIn('no four-colour palette', str(caught.exception))


class TheFlag(unittest.TestCase):
    def test_default_off_and_any_other_value_raises(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('OMNI_APPLE_COMPLETION', None)
            self.assertEqual(A.completion_mode(), 'off')
        engine = SimpleNamespace(executor=_Inner())
        before = engine.executor
        with self.assertRaises(ValueError):
            installed(ONE_COLOUR, {'OMNI_APPLE_COMPLETION': 'yes'}, engine)
        self.assertIs(engine.executor, before)                     # the engine is not touched by a bad value

    def test_off_the_gate_says_not_run_as_it_did(self):
        engine, built = installed(ONE_COLOUR, {})
        self.assertEqual(built, ONE_COLOUR)                        # nothing added to the prompt
        with self.assertLogs(A.__name__, level='WARNING'):
            engine.executor.execute(repository={'index.html': page()}, spec=None)
        report = A.report(engine)
        self.assertEqual(report['last']['status'], 'NOT_RUN')
        self.assertIn('no four-colour palette', report['last']['reason'])
        self.assertIsNone(report['contract'])
        self.assertNotIn('contract_source', report)


class Completed(unittest.TestCase):
    def test_on_the_gate_holds_a_completed_contract_and_runs(self):
        with self.assertLogs(A.__name__, level='INFO') as logs:
            engine, built = installed(ONE_COLOUR, ON)
        self.assertTrue(any('APPLE_CONTRACT_COMPLETED' in line for line in logs.output))
        contract = engine.design_contract
        self.assertIsNotNone(contract)
        self.assertIn(f"Design contract {contract['fingerprint']}", built)       # carried to the generator, as written
        palette, colours = VP.palette_for('lawyers')
        self.assertEqual(contract['tokens']['--color-bg'], colours['background'])  # the roles nobody stated: the category's
        self.assertNotEqual(contract['tokens']['--color-primary'], colours['primary'])   # the stated colour keeps its role
        clean = page(root=contract['css'])
        engine.executor.execute(repository={'index.html': clean}, spec=None)
        last = A.report(engine)['last']
        self.assertNotEqual(last.get('reason'), 'no design contract')
        self.assertEqual(last['contract'], contract['fingerprint'])
        self.assertEqual(last['static'], [])
        self.assertEqual([r['status'] for r in last['reviewers']], ['REVIEWED', 'REVIEWED'])
        self.assertIn('completed: ', last['contract_source'])
        self.assertIn(f'palette {palette}', last['contract_source'])
        self.assertEqual(A.report(engine)['contract_source'], last['contract_source'])

    def test_a_page_that_ignores_the_completed_contract_is_found(self):
        engine, _ = installed(ONE_COLOUR, ON)
        engine.executor.execute(repository={'index.html': page()}, spec=None)     # another contract's :root block
        last = A.report(engine)['last']
        self.assertEqual(last['status'], 'fail')
        self.assertIn('CONTRACT_MISSING', {f['code'] for f in last['static']})

    def test_the_completion_is_the_same_every_time(self):
        first, _ = installed(ONE_COLOUR, ON)
        second, _ = installed(ONE_COLOUR, ON)
        self.assertEqual(first.design_contract, second.design_contract)
        self.assertEqual(first.design_contract_source, second.design_contract_source)

    def test_a_brief_with_four_colours_is_locked_from_the_brief_as_before(self):
        from tests.test_g_apple import CONTRACT, PROMPT
        engine, _ = installed(PROMPT, ON)
        self.assertEqual(engine.design_contract['fingerprint'], CONTRACT['fingerprint'])
        self.assertIsNone(engine.design_contract_source)
        self.assertNotIn('contract_source', A.report(engine))

    def test_a_raw_request_is_still_not_run_and_says_why_twice(self):
        engine, built = installed('אתר לבית קפה', ON)
        self.assertEqual(built, 'אתר לבית קפה')
        with self.assertLogs(A.__name__, level='WARNING'):
            engine.executor.execute(repository={'index.html': page()}, spec=None)
        reason = A.report(engine)['last']['reason']
        self.assertIn('no Design line', reason)
        self.assertIn('cannot be completed: a raw request has no approved brief', reason)

    def test_on_the_content_route_the_gate_holds_the_contract_the_page_is_rendered_with(self):
        with mock.patch.dict(os.environ, {'OMNI_SITE_LIBRARY': 'on'}):
            route = SC.decide(ONE_COLOUR, OWNER)
        self.assertEqual(route.route, 'section_library', route.reason)
        self.assertNotEqual(route.contract_source, 'brief')
        engine = SimpleNamespace(executor=_Inner(), site_route=route)
        engine, _ = installed(ONE_COLOUR, ON, engine)
        self.assertEqual(engine.design_contract['fingerprint'], route.contract_fp)   # the generator's own check passes
        self.assertEqual(engine.design_contract_source, f'content route: {route.contract_source}')

    def test_a_palette_that_cannot_be_completed_is_not_run_with_both_reasons(self):
        from omni_prod.site_content import render as R
        with mock.patch.object(R, 'render_contract', side_effect=C.ContractError('the palette cannot be made readable')):
            engine, _ = installed(ONE_COLOUR, ON)
        self.assertIsNone(engine.design_contract)
        self.assertIn('no four-colour palette', engine.apple_gate.not_run)
        self.assertIn('cannot be completed', engine.apple_gate.not_run)


if __name__ == '__main__':
    unittest.main()
