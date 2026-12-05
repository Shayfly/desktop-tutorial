"""scripts/run_negative_controls.py main(argv) reads EVERY argument (2026-12-05). It used to read argv[0] and drop the
rest without a word: two reviewers named four specs and got one. Now the specs run are the union of the prefixes, each
once, in file-name order; a prefix that matches nothing is a FAIL that names it, and nothing runs."""
import importlib.util
import io
import json
import pathlib
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location('nc_args', ROOT / 'scripts' / 'run_negative_controls.py')
nc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(nc)


class SpecNamesOnTheCommandLine(unittest.TestCase):
    def setUp(self):
        self.d = pathlib.Path(tempfile.mkdtemp())
        for name in ('alpha_one.json', 'alpha_two.json', 'beta.json', 'gamma.json'):
            (self.d / name).write_text(json.dumps({'pr': name[:-5], 'controls': [
                {'id': 'NC1', 'what': 'w', 'mutations': [], 'targets': [], 'expect_failed': []}]}))

    def run_main(self, argv):
        ran, out = [], io.StringIO()

        def fake(control, cid, **_kw):
            ran.append(cid)
            return True, 'x'
        with mock.patch.object(nc, 'SPECS', self.d), mock.patch.object(nc, 'ROOT', self.d.parent), mock.patch.object(nc, 'ENV', ''), \
                mock.patch.object(nc, 'SHARD', None), \
                mock.patch.object(nc, 'JOBS', 1), mock.patch.object(nc, 'run_control', fake), redirect_stdout(out):
            code = nc.main(argv)
        return code, out.getvalue()

    @staticmethod
    def specs_run(text):
        return [l.split('title=SPEC ')[1].split('::')[0] for l in text.splitlines() if l.startswith('::notice title=SPEC ')]

    def test_several_names_run_the_union_each_spec_once_in_file_name_order(self):
        code, text = self.run_main(['gamma', 'alpha', 'alpha_two'])
        self.assertEqual(code, 0)
        self.assertEqual(self.specs_run(text), ['alpha_one', 'alpha_two', 'gamma'])

    def test_no_argument_and_one_argument_select_what_they_always_did(self):
        self.assertEqual(self.specs_run(self.run_main([])[1]), ['alpha_one', 'alpha_two', 'beta', 'gamma'])
        self.assertEqual(self.specs_run(self.run_main(['alpha'])[1]), ['alpha_one', 'alpha_two'])

    def test_a_name_that_matches_nothing_fails_loudly_and_runs_nothing(self):
        code, text = self.run_main(['beta', 'betta'])
        self.assertEqual(code, 1)
        self.assertIn("FAIL no spec matched 'betta'", text)
        self.assertEqual(self.specs_run(text), [])
        self.assertEqual(self.run_main(['nothing'])[0], 1)

    def test_an_empty_prefix_beside_others_is_refused_not_widened_to_every_spec(self):
        code, text = self.run_main(['beta', ''])
        self.assertEqual(code, 1)
        self.assertEqual(self.specs_run(text), [])


if __name__ == '__main__':
    unittest.main()
