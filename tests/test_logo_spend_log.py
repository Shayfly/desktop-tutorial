"""The logo sketches' usage ledger is a log (the owner, 2026-12-01: "לא צריך לאשר רק לחשב עלויות כרגע").

Real SketchSession, real logo picker and real investor_app; the Replicate transport and the object store are the doubles of
tests/test_brand_logo.py and tests/test_logo_picker.py. No table and no migration: the spend is a log line and an entry in the brief.
"""
from __future__ import annotations

import inspect
import json
import unittest
from decimal import Decimal
from types import SimpleNamespace

from omni_prod.capability_repository import PostgresCapabilityRepository as CapabilityRepository


class TheLogoSpendLog(unittest.TestCase):
    def test_the_log_ledger_has_the_usage_ledgers_signature(self):
        from omni_prod.brand_logo.spend_log import LogLedger
        real = inspect.signature(CapabilityRepository.record_usage_event).parameters
        mine = inspect.signature(LogLedger.record_usage_event).parameters
        self.assertEqual([p for p in real if p != 'self'], [p for p in mine if p != 'self'])

    def test_the_route_ledger_is_wired_now_and_is_the_log(self):
        from omni_prod import investor_app
        from omni_prod.brand_logo.spend_log import LogLedger
        self.assertIsInstance(investor_app._logo_ledger(), LogLedger)
        self.assertIsNot(investor_app._logo_ledger(), investor_app._logo_ledger())      # one per request

    def test_three_sketches_are_three_log_lines_and_three_events_in_the_brief_with_no_table(self):
        from omni_prod import discovery as d
        from omni_prod import logo_picker as LP
        from omni_prod.brand_logo.spend_log import LogLedger
        from omni_prod.brand_logo.sketcher import build_provider
        from omni_prod.providers.image_provider import MemorySubmissionJournal
        from tests.test_brand_logo import ENV, FakeReplicate
        from tests.test_logo_picker import BRIEF_TEXT, MemStore, translate
        fake, ledger = FakeReplicate(), LogLedger()
        provider = build_provider(ENV, journal=MemorySubmissionJournal(), urlopen=fake.urlopen, fetcher=fake, sleep=lambda s: None)
        store = LP.LogoStore(MemStore(), 'usr_1', 'prj_1')
        brief = d.start(BRIEF_TEXT)
        with self.assertLogs('omni_prod.brand_logo.spend_log', level='INFO') as logs:
            LP.offer(brief, project_id='prj_1', provider=provider, ledger=ledger, store=store, translate=translate)
        lines = [r for r in logs.output if 'logo_sketch_spend' in r]
        self.assertEqual(len(lines), 3)
        logged = json.loads(lines[0].split('logo_sketch_spend ', 1)[1])
        self.assertEqual(logged['build_id'], 'logo_prj_1')
        self.assertEqual(logged['evidence']['stage'], 'brand_logo.sketch')
        self.assertGreater(Decimal(logged['estimated_cost_usd']), 0)
        self.assertEqual(ledger.attach(brief, LP.KEY), 3)
        rec = brief.assets[LP.KEY]
        self.assertEqual([e['event_key'] for e in rec['spend_events']], [e['event_key'] for e in ledger.events])
        json.dumps(brief.to_dict())                        # the brief still serialises (no Decimal left in it)

    def test_a_repeated_event_key_is_not_counted_twice(self):
        from omni_prod.brand_logo.spend_log import LogLedger
        ledger = LogLedger()
        kw = dict(event_key='k', build_id='b', requirement_id='r', provider='p', pricing_version='v',
                  estimated_cost_usd=Decimal('0.003'), maximum_cost_usd=Decimal('0.003'), actual_cost_usd=None, usage={})
        self.assertTrue(ledger.record_usage_event(**kw))
        self.assertFalse(ledger.record_usage_event(**kw))
        self.assertEqual(len(ledger.events), 1)

    def test_the_events_kept_in_a_brief_are_bounded(self):
        from omni_prod.brand_logo.spend_log import KEEP, LogLedger
        ledger = LogLedger()
        for n in range(KEEP + 10):
            ledger.record_usage_event(event_key=f'k{n}', build_id='b', requirement_id='r', provider='p', pricing_version='v',
                                      estimated_cost_usd=Decimal('0.003'), maximum_cost_usd=Decimal('0.003'),
                                      actual_cost_usd=None, usage={})
        brief = SimpleNamespace(assets={'brand_logo_x': {}})
        ledger.attach(brief, 'brand_logo_x')
        self.assertEqual(len(brief.assets['brand_logo_x']['spend_events']), KEEP)
        self.assertEqual(brief.assets['brand_logo_x']['spend_events'][-1]['event_key'], f'k{KEEP + 9}')

    def test_a_brief_with_no_logo_record_takes_nothing(self):
        from omni_prod.brand_logo.spend_log import LogLedger
        ledger = LogLedger()
        ledger.record_usage_event(event_key='k', build_id='b', requirement_id='r', provider='p', pricing_version='v',
                                  estimated_cost_usd=Decimal('1'), maximum_cost_usd=Decimal('1'), actual_cost_usd=None, usage={})
        brief = SimpleNamespace(assets={})
        self.assertEqual(ledger.attach(brief, 'x'), 0)
        self.assertEqual(brief.assets, {})


if __name__ == '__main__':
    unittest.main()
