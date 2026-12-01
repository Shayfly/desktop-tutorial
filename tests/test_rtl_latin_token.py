"""A handle, an email and a URL on a right-to-left page are isolated (production bld_28fdcdc4: "@maya.gelato" was drawn "maya.gelato@").

The browser measurements (the real audit script in Chromium) are in tests/test_rtl_verify.py; here the code, its fix text, the
customer's words and the generator's instruction."""
from __future__ import annotations

import unittest

from omni_prod import gate_words
from omni_prod import rtl_verify as R
from omni_prod import skills_runtime

class AnIsolatedLatinTokenIsTheRule(unittest.TestCase):
    """The browser measurements are in tests/test_rtl_verify.py (a handle, an email and a URL in a Hebrew sentence)."""

    def test_the_code_is_declared_and_has_a_fix_and_the_customers_words(self):
        self.assertIn('RTL_LATIN_TOKEN', R.CODES)
        self.assertIn('<bdi dir="ltr">', R._FIX['RTL_LATIN_TOKEN'])
        self.assertGreaterEqual(R.MAX_FAILURES, len(R.CODES))
        for lang in ('he', 'ar', 'en'):
            self.assertTrue(gate_words.words('gate-RTL-verify:RTL_LATIN_TOKEN', lang)['what'])

    def test_a_finding_of_the_code_fails_the_run(self):
        data = {'pages': [{'path': '/', 'applicable': True, 'checked': {}, 'finding_count': 1,
                           'findings': [{'kind': 'RTL_LATIN_TOKEN', 'at': 'p', 'detail': '"@maya.gelato" is not in dir="ltr"'}]}]}
        self.assertEqual(R.judge(data)['status'], 'fail')

    def test_the_generator_is_told_in_the_rule_where_the_time_range_rule_lives(self):
        locale = [s for s in vars(skills_runtime).values() if 'wrap every time range' in getattr(s, 'guidance', '')]
        self.assertEqual(len(locale), 1)
        self.assertIn('<bdi dir="ltr">@maya.gelato</bdi>', locale[0].guidance)
        self.assertIn('maya.gelato@', locale[0].guidance)             # the way it breaks, said to the generator


if __name__ == '__main__':
    unittest.main()
