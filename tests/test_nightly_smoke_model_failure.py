"""The closed code the nightly smoke check prints when a turn got no model answer (2026-12-27): it is read from the
supervisor's notes and never carries their text, because the workflow log is public. The real conversation route is in
tests/test_nightly_spec_approval_pg.py. Mutations: tests/negative_controls/nightly_smoke_model_failure.json."""
import unittest
from types import SimpleNamespace

from omni_prod import nightly_smoke
from omni_prod.conversation.supervisor import MODEL_FAILURE_CODES, model_failure_code
from omni_prod.intake.worker_route import NOT_TAKEN

SECRET = 'provider words that must never be printed'


class TheCode(unittest.TestCase):
    def test_every_note_of_the_worker_route_has_its_code(self):
        for note, code in (('model reply not available in time; cost settles on the reservation', 'not_in_time'),
                           ('model reply not available: ' + SECRET, 'provider_error'),
                           ('model unavailable: TimeoutError', 'model_exception'),
                           ('model not used: ' + NOT_TAKEN, 'not_taken'),
                           ('model not used: intake queue unavailable', 'queue_unavailable'),
                           ('model not used: quote 1 is above the bound 0.5', 'quote_refused'),
                           ('model not used: budget daily exhausted', 'budget_exhausted'),
                           ('model not used: turns (turn cap 30)', 'turn_cap'),
                           ('model not used: KeyError', 'not_used'),
                           ('model reply not available: insufficient credit', 'refused'),
                           ('model unavailable: VeniceOutputTruncated', 'cut'),
                           ('model output malformed; deterministic result used', 'garbled'),
                           ('something else', 'no_note')):
            got = model_failure_code(SimpleNamespace(dropped=[note]))
            self.assertEqual(got, code, note)
            self.assertIn(got, MODEL_FAILURE_CODES)


class TheSmokeLine(unittest.TestCase):
    def check(self, code, content='1. a\n2. b'):
        view = {'messages': [{'role': 'assistant', 'content': content}], 'turn': {'interpretation': {'model_failure': code}}}
        probe = nightly_smoke.Probe(token='t', owner_id='o', api=lambda *a: (200, view), get_page=None,
                                    smoke_project=lambda: 'prj', build_workers=None, sandbox_health='', launch_preview=None,
                                    sql=None, founder_guards=None)
        return nightly_smoke.check_conversation(probe)

    def test_a_value_outside_the_closed_set_is_never_printed(self):
        ok, reason = self.check(SECRET)
        self.assertFalse(ok)
        self.assertIn('unknown_code', reason)
        self.assertNotIn(SECRET, reason)

    def test_a_reply_that_is_not_the_platforms_own_line_is_not_quoted(self):
        ok, reason = self.check('not_in_time', content=SECRET)
        self.assertFalse(ok)
        self.assertIn('(model_failure, סוג: not_in_time)', reason)
        self.assertNotIn(SECRET, reason)


if __name__ == '__main__':
    unittest.main()
