"""The brief judge is given the customer's words as his request: no line the platform wrote into the approved prompt (the site
reading's JSON, the brief's own instructions) can be quoted back as something he asked for. No network, no paid call."""
from __future__ import annotations

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))

from test_brief_judge import ASite, ask, look  # noqa: E402

PROMPT = ('אתר למסעדת דגים בנמל\n\n--- Approved project brief (binding; fingerprint aaaaaaaaaaaaaaaa) ---\n'
          'Language: Hebrew, right-to-left; dates shown as DD/MM/YYYY.\nSite reading v1: {"version":1,"decisions":[]}')


class TheRequest(unittest.TestCase):
    def test_the_platforms_lines_are_not_his_request(self):
        site = ASite('test_one_look_and_a_second_for_a_no_on_a_single_request_task_with_the_names_and_the_sentence')
        quoted = 'Site reading v1'
        record = site.build(look(ask(quoted, 'yes')), request=PROMPT)
        sent = json.loads(site.gw.calls[0]['user'])['customer_request']
        self.assertIn('אתר למסעדת דגים בנמל', sent)
        self.assertNotIn('Site reading v1', sent)
        self.assertNotIn('Language:', sent)
        self.assertEqual(record['asked'], [], 'a platform line is never quoted back as something he asked for')

if __name__ == '__main__':
    unittest.main()
