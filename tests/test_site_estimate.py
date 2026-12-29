"""The website engine's estimate, trial record and effects (docs/design/site-engine.md, package P4).

The estimate line is read off the REAL conversation: the card is approved (approve_spec) and the reply before the build button
is the supervisor's own. The trial script runs its real code on rows of the shape the build writes; no database, no paid call.
"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import intake_lead_cases as H  # noqa: E402
import site_engine_trial as TRIAL  # noqa: E402
import test_led_conversation as L  # noqa: E402
import test_site_reading as S  # noqa: E402

from omni_prod import site_content as SC  # noqa: E402
from omni_prod.pricing import OWNER_ACCOUNT_ID  # noqa: E402
from omni_prod.site_content import estimate as E  # noqa: E402

CAPS_LINE = ('גבול עליון: עד 28 דולר ועד 90 דקות. אלה התקרות שעוצרות בנייה (מודלים עד 25 דולר, תמונות עד 3 דולר), לא המחיר. '
             'טווח צפוי: 3 עד 9 דולר ו-20 עד 45 דקות. זו הערכה מהתכנון ולא מדידה: עדיין לא נמדדו 3 בניות כאלה.')


def measured(*pairs):
    return [{'build_id': f'b{i}', 'cost_usd': Decimal(c), 'minutes': Decimal(m)} for i, (c, m) in enumerate(pairs)]


def ledger_file(*rows):
    fh = tempfile.NamedTemporaryFile('w', suffix='.jsonl', delete=False, encoding='utf-8')
    fh.write(''.join(json.dumps(r) + '\n' for r in rows))
    fh.close()
    return Path(fh.name)


class TheEstimate(unittest.TestCase):
    def test_before_three_builds_the_line_is_the_caps_and_says_so(self):
        for history in ([], measured(('4', '30'), ('5', '31'))):
            found = E.estimate(history)
            self.assertEqual(found['basis'], 'caps')
            self.assertEqual(E.line(found, 'he'), CAPS_LINE)

    def test_from_three_builds_the_median_and_the_maximum(self):
        found = E.estimate(measured(('4', '30'), ('5.5', '44.2'), ('9', '31')))
        self.assertEqual(E.line(found, 'he'),
                         'הערכה: בין 5.5 ל-9 דולר ובין 31 ל-45 דקות (החציון והמקסימום של 3 בניות שנמדדו).')

    def test_an_unknown_price_is_no_measurement_and_never_a_zero(self):
        row = {'build_id': 'b', 'status': 'succeeded', 'cost_usd': '4', 'minutes': 30}
        path = ledger_file(row, {**row, 'build_id': 'c', 'cost_usd': None}, {**row, 'build_id': 'd', 'cost_usd': '0'},
                           {**row, 'build_id': 'e', 'minutes': None}, {**row, 'build_id': 'f', 'status': 'failed'}, row)
        self.assertEqual([m['build_id'] for m in E.history(path)], ['b'])
        self.assertNotIn(' 0 ', E.line(E.estimate(E.history(path)), 'he'))
        with self.assertRaises(ValueError):
            E.history(ledger_file({'no': 'id'}))

    def test_the_owner_reads_it_before_the_build_button_and_nobody_else_does(self):
        turns, brief = S.run(S.ONE, [S.dec('site.pages.several', 'not_required', 'עמוד אחד')])
        self.assertEqual(E.line_for(brief, OWNER_ACCOUNT_ID, 'he'), None)           # the flag is off outside the conversation
        with S.env():
            self.assertEqual(E.line_for(brief, OWNER_ACCOUNT_ID, 'he'), CAPS_LINE)
            self.assertIsNone(E.line_for(brief, H.OTHER, 'he'))
        for flag, want in (('ON', True), ('off', False)):
            by_message = {S.ONE: [S.dec('site.pages.several', 'not_required', 'עמוד אחד')]}

            def script(n, message, led, b):
                out = L.natural(n, message, led, b)
                out['asks_shop'] = out['asks_booking'] = 'not_asked'
                if by_message.get(message):
                    out['semantic_decisions'] = by_message[message]
                return out
            flags = S.ON if flag == 'ON' else {}
            turns, sup, _, _ = L.drive([S.ONE, *S.ANSWERS], script, **flags)
            after = L.approve(sup, L.summary_turns(turns)[-1], **flags)
            self.assertIn('approve_build', [a['type'] for a in after.actions], flag)
            self.assertEqual(CAPS_LINE in after.reply, want, (flag, after.reply))

    def test_a_library_or_code_build_shows_no_engine_estimate(self):
        _, brief = S.run(S.ONE.replace('עמוד אחד', 'ארבעה עמודים'), [S.dec('site.pages.several', 'required', 'ארבעה עמודים')])
        with S.env():
            self.assertIsNone(E.line_for(brief, OWNER_ACCOUNT_ID, 'he'))


CREW = {'contract': 'table1', 'crew': {'status': 'applied', 'gate_relocked': True, 'contract': 'brief1'}}
F1 = {'brief_point': 'p1', 'visible_text': 'כותרת', 'problem': 'too small'}


def review(*looks, returns=()):
    return {'status': 'passed', 'looks': [{'findings': list(f)} for f in looks], 'returns': list(returns)}


def run_row(version, failures):
    return {'tool': 'run', 'version': version, 'failure_count': failures}


def by_who(rows):
    return {r['who']: (r['ran'], r['changed']) for r in rows}


class TheEffects(unittest.TestCase):
    def effects(self, route=CREW, art=None, tools=None, reviews=()):
        return by_who(E.effects(route, art=art, tools=tools, reviews=reviews))

    def test_nothing_recorded_is_nothing_run(self):
        self.assertEqual(self.effects({}), {k: (False, False) for k in
                                            ('art_director', 'picture_plan', 'writer_tools', 'crew_reviewer')})

    def test_the_director_changed_the_result_only_through_a_locked_contract_of_its_own(self):
        self.assertEqual(self.effects()['art_director'], (True, True))
        for change in ({'gate_relocked': False}, {'contract': 'table1'}):
            self.assertEqual(self.effects({**CREW, 'crew': {**CREW['crew'], **change}})['art_director'], (True, False), change)

    def test_a_reviewer_without_an_adopted_change_has_no_effect(self):
        def got(rv):
            return self.effects({'crew': {'review': rv}})['crew_reviewer']
        adopted, refused = {'gates_passed': True}, {'gates_passed': False}
        self.assertEqual(got(review([F1])), (True, False))
        self.assertEqual(got(review([F1], [], returns=[refused])), (True, False))
        self.assertEqual(got(review([F1], [F1], returns=[adopted])), (True, False))           # the finding is still there
        self.assertEqual(got(review([F1], returns=[adopted])), (True, False))                 # nobody looked again
        self.assertEqual(got(review([F1], [], returns=[adopted])), (True, True))

    def test_the_writer_tools_need_a_later_version_with_fewer_findings(self):
        def got(*rows):
            return self.effects(tools={'tools': list(rows)})['writer_tools']
        self.assertEqual(got(run_row('a', 3)), (True, False))
        self.assertEqual(got(run_row('a', 3), run_row('b', 3)), (True, False))
        self.assertEqual(got(run_row('a', 3), run_row('b', 1)), (True, True))

    def test_pictures_and_skills(self):
        self.assertEqual(self.effects(art={'images': [{}]})['picture_plan'], (True, None))
        def rounds(*statuses):
            return [{'round': i, 'skill_execution': [{'key': 'seo', 'status': 'STATIC_CHECKS_COMPLETED',
                                                      'checks': [{'probe': 'p', 'status': s}]}],
                     'findings': [{'skill': 'seo', 'source': 'static'}] if s == 'FINDINGS' else []}
                    for i, s in enumerate(statuses)]
        clean = self.effects(reviews=rounds('NO_FINDINGS'))['skill:seo']
        self.assertEqual(clean, (True, False))

    def test_the_picture_effect_is_what_the_per_picture_check_saw_on_the_page(self):
        records = [{'id': f'p{n}', 'source': 'generated', 'marker': f'148ai-asset://image/{n}'} for n in range(1, 4)]

        def pictures(problems):
            route = SC.Route(SC.LEGACY, 'owner_full_page')
            route.reading = {'mechanism': 'free_page'}
            checker = None if problems is None else SimpleNamespace(last_check={'status': 'x', 'problems': problems})
            core = SimpleNamespace(site_route=route, site_art={'images': [{}, {}, {}]}, site_assets=records, asset_id_check=checker)
            row = next(r for r in SC.report(core)['effects'] if r['who'] == 'picture_plan')
            return row['changed'], row['basis']

        self.assertEqual(pictures([{'id': 'p1', 'state': 'missing'}])[0], True)
        self.assertIn('2 of 3', pictures([{'id': 'p1', 'state': 'missing'}])[1])
        self.assertEqual(pictures([{'id': f'p{n}', 'state': 'missing'} for n in (1, 2, 3)])[0], False)   # none on the page: no effect
        self.assertIsNone(pictures(None)[0])                                                             # no check ran: unknown

    def test_the_build_evidence_carries_them_for_a_read_request_only(self):
        route = SC.Route(SC.LEGACY, 'owner_full_page')
        core = SimpleNamespace(site_route=route)
        self.assertNotIn('effects', SC.report(core))
        route.reading = {'mechanism': 'free_page'}
        self.assertEqual([r['who'] for r in SC.report(core)['effects']],
                         ['art_director', 'picture_plan', 'writer_tools', 'crew_reviewer'])
        with mock.patch.object(E, 'effects_of', side_effect=KeyError('x')):
            self.assertEqual(SC.report(core)['effects'], {'error': "KeyError: 'x'"})


def build(**evidence):
    return {'id': 'bld_1', 'status': 'succeeded', 'started_at': '2026-12-28T10:00:00+00:00',
            'finished_at': '2026-12-28T10:30:00+00:00',
            'evidence_json': {'site_route': {'reading': {'mechanism': 'free_page'}, 'effects': [],
                                             'full_page': {'rounds': 2, 'findings': ['h1 missing']}}, **evidence}}


def attempt(cost, seq=1):
    return {'attempt_seq': seq, 'kind': 'llm', 'task_type': 'codegen', 'model': 'm', 'outcome': 'ok',
            'provider_reported_cost_usd': cost, 'input_tokens': 1, 'output_tokens': 1, 'latency_ms': 1}


class TheTrialLine(unittest.TestCase):
    def line(self, attempts, ledger=None, **evidence):
        src = tempfile.NamedTemporaryFile('w', suffix='.json', delete=False, encoding='utf-8')
        json.dump({'build': build(**evidence), 'attempts': attempts}, src)
        src.close()
        out = io.StringIO()
        ledger = ledger or ledger_file()
        self.assertEqual(TRIAL.run(['--input', src.name, '--score', '4', '--append'], out=out, ledger=ledger), 0)
        return json.loads(out.getvalue()), ledger

    def test_one_line_of_estimate_cost_time_gates_findings_effects_and_score(self):
        row, ledger = self.line([attempt('2.5')], site_art={'cost': {'quoted_usd': '1.2'}})
        self.assertEqual((row['cost_usd'], row['minutes'], row['score'], row['estimate']['basis']), ('3.7', 30.0, 4, 'caps'))
        self.assertEqual(row['open_findings'], ['h1 missing'])
        self.assertEqual(row['gates']['page_gate_rounds'], 2)
        self.assertEqual(row['effects'], [])
        self.assertEqual([m['cost_usd'] for m in E.history(ledger)], [Decimal('3.7')])

    def test_a_cost_that_is_not_recorded_is_null_never_zero(self):
        for attempts, art in (([attempt(None)], None), ([attempt('2'), attempt(None, 2)], None),
                              ([attempt('2')], {'cost': {}}), ([], None)):
            row, ledger = self.line(attempts, **({'site_art': art} if art else {}))
            self.assertIsNone(row['cost_usd'], (attempts, art))
            self.assertEqual(E.history(ledger), [])

    def test_a_build_that_was_not_read_and_an_unapproved_read_are_refused(self):
        with self.assertRaises(SystemExit):
            TRIAL.record({'id': 'b', 'evidence_json': {'site_route': {}}}, [], [], score=None, measured=[])
        self.assertEqual(TRIAL.run(['--build-id', 'b'], out=io.StringIO(), environ={'OMNI_DATABASE_URL': 'x'},
                                   connect=mock.Mock(side_effect=AssertionError('nothing is read'))), 2)


if __name__ == '__main__':
    unittest.main()
