"""OMNI_VISUAL_REVIEW_GEMINI is read strictly (CLAUDE.md section 3: an unknown flag value raises, never a silent off).

Real path: omni_prod/visual_review_route.py, the only reader of the flag, with the process environment patched.
It is off by default: nothing here turns the A7 route on anywhere but inside the test.
Mutations: tests/negative_controls/a7_port.json (NC-D1, NC-D2)."""
import os
import unittest
from unittest import mock

from omni_prod import visual_review_route as V


def read(value):
    env = dict(os.environ)
    env.pop(V.FLAG, None)
    if value is not None:
        env[V.FLAG] = value
    with mock.patch.dict(os.environ, env, clear=True):
        return V.enabled(), V.visual_review_task()


class TheFlagIsReadStrictly(unittest.TestCase):
    def test_unset_and_empty_are_off_and_keep_the_review_task(self):
        for value in (None, '', '   '):
            with self.subTest(value=value):
                self.assertEqual(read(value), (False, 'review'))

    def test_every_known_value_is_read(self):
        for value in ('1', 'true', 'on', 'yes', 'TRUE', ' On ', 'Yes'):
            with self.subTest(value=value):
                self.assertEqual(read(value), (True, 'visual_review'))
        for value in ('0', 'false', 'off', 'no', 'FALSE', ' Off ', 'No'):
            with self.subTest(value=value):
                self.assertEqual(read(value), (False, 'review'))

    def test_an_unknown_value_raises_and_names_the_value(self):
        for value in ('2', 'enabled', 'tru', 'y', 'onn', '1.0', 'gemini'):
            with self.subTest(value=value):
                with self.assertRaises(ValueError) as caught:
                    read(value)
                self.assertIn(repr(value), str(caught.exception))
                self.assertIn(V.FLAG, str(caught.exception))

    def test_the_flag_is_not_read_in_the_site_auth_identity_file(self):
        # feature_flags.py is in SITE_AUTH_FILES (.github/workflows/identity.yml): a change there makes the
        # site_auth_v2 identity gate blocking, and its import is stripped by the identity tool in every file using it
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent
        self.assertIn('omni_prod/feature_flags.py', (root / '.github' / 'workflows' / 'identity.yml').read_text())
        self.assertNotIn(V.FLAG, (root / 'omni_prod' / 'feature_flags.py').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
