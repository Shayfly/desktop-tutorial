"""Order dependence through sys.modules (2026-11-30, main e05ecb8, v24-ci `tests-shard (3)`).

Root cause: tests/test_worker_entrypoint.py ran worker.main() inside `mock.patch.dict(sys.modules, {...})`. worker.main()
imports omni_prod.build_incidents for the first time, and patch.dict restores the WHOLE dict on exit, so the module left
sys.modules while `omni_prod.build_incidents` stayed an attribute of the package. test_build_incidents.WorkerEntry then
patched the attribute's module, and worker_tasks (`from .build_incidents import ...`) imported a fresh copy: three tests
failed in test_m4_acceptance's one-process run of every module. Each file alone passed.

These tests run the polluter and the victim in ONE process (as the nested run does) and pin the helper that replaces
patch.dict, and no test file may use patch.dict on sys.modules again.
"""
import re
import subprocess
import sys
import unittest
from pathlib import Path

from tests.fake_modules import fake_modules

ROOT = Path(__file__).resolve().parent.parent
_PATCH_DICT_ON_SYS_MODULES = re.compile(r"""patch\.dict\(\s*(sys\.modules|['"]sys\.modules['"])""")


class Helper(unittest.TestCase):
    def test_it_restores_only_the_keys_it_set_and_keeps_modules_imported_meanwhile(self):
        sentinel = object()
        sys.modules.pop('_fm_new', None)
        sys.modules['_fm_existing'] = sentinel
        try:
            with fake_modules({'_fm_existing': 'fake', '_fm_absent': 'fake'}):
                self.assertEqual((sys.modules['_fm_existing'], sys.modules['_fm_absent']), ('fake', 'fake'))
                sys.modules['_fm_new'] = 'imported inside the block'
            self.assertIs(sys.modules['_fm_existing'], sentinel)
            self.assertNotIn('_fm_absent', sys.modules)
            self.assertEqual(sys.modules['_fm_new'], 'imported inside the block')
        finally:
            for name in ('_fm_existing', '_fm_absent', '_fm_new'):
                sys.modules.pop(name, None)

    def test_it_restores_when_the_block_raises(self):
        sys.modules.pop('_fm_raise', None)
        with self.assertRaises(ZeroDivisionError):
            with fake_modules({'_fm_raise': 'fake'}):
                1 / 0
        self.assertNotIn('_fm_raise', sys.modules)


class OrderDependence(unittest.TestCase):
    def test_the_worker_entrypoint_tests_then_the_worker_entry_tests_pass_in_one_process(self):
        proc = subprocess.run(
            [sys.executable, 'scripts/timed_unittest.py', 'tests.test_worker_entrypoint', 'tests.test_game_loud_failures',
             'tests.test_build_incidents'],   # timed_unittest loads each module just before it runs it, as the nested run does
            cwd=ROOT, capture_output=True, text=True, timeout=300)
        self.assertEqual(proc.returncode, 0, proc.stderr[-3000:])

    def test_no_test_file_uses_patch_dict_on_sys_modules(self):
        offenders = [f'{p.relative_to(ROOT)}:{n}' for p in sorted((ROOT / 'tests').rglob('*.py')) if p != Path(__file__)
                     for n, line in enumerate(p.read_text(encoding='utf-8', errors='replace').splitlines(), 1)
                     if _PATCH_DICT_ON_SYS_MODULES.search(line)]
        self.assertEqual(offenders, [], 'use tests.fake_modules.fake_modules: patch.dict(sys.modules) drops every module '
                                        'first imported inside the block')


if __name__ == '__main__':
    unittest.main()
