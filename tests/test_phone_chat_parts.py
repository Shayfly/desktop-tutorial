"""tests/phone_chat_browser.cjs runs in four processes at once; no part may lose work without failing the check.
Its own file because it starts node: tests/test_phone_chat_in_ci.py belongs to the fast suite, which starts nothing."""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECK = (ROOT / 'tests' / 'phone_chat_browser.cjs').read_text(encoding='utf-8')


class TheCheckRunsInPartsAndLosesNothing(unittest.TestCase):
    """2026-12-25: the check runs in four processes at once (184 s one after another, and the step stops at 3 minutes).
    A part that fails, or that ends quietly before its work is done, must fail the whole check. The real script runs here
    with a stand-in for the browser library that ends the process at once: with 1, and with 0."""

    def run_script(self, script_text: str, library: str, **env: str) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as folder:
            module = Path(folder) / 'node_modules' / 'playwright'
            module.mkdir(parents=True)
            (module / 'index.js').write_text(library, encoding='utf-8')
            script = Path(folder) / 'tests' / 'phone_chat_browser.cjs'
            script.parent.mkdir()
            script.write_text(script_text, encoding='utf-8')
            shutil.copytree(ROOT / 'omni_prod' / 'assets', Path(folder) / 'omni_prod' / 'assets',
                            ignore=lambda d, names: [n for n in names if n not in ('app.js', 'app.css', 'visual-edit.js')])
            clean = {k: v for k, v in os.environ.items() if not k.startswith('PHONE_CHAT_')}
            return subprocess.run(['node', str(script)], capture_output=True, text=True, timeout=60, cwd=folder,
                                  env={**clean, **env})

    def outcome(self, code: int) -> subprocess.CompletedProcess:
        return self.run_script(CHECK, f"if (process.env.PHONE_CHAT_PART !== undefined) process.exit({code});\n"
                                      "module.exports = { chromium: {} };\n")

    def test_a_part_reports_what_it_did_not_what_it_was_given(self):
        """The two loops skip everything, as a wrong share would: no part may report its work as done."""
        broken = CHECK.replace("if (!mine.has(`${name}/${phone}`)) continue;", 'continue;').replace(
            'if (!myFaults.has(f.id)) continue;', 'continue;')
        self.assertEqual(broken.count('      continue;'), 2)
        done = self.run_script(broken, 'const browser = { close: async () => {} };\n'
                                       'module.exports = { chromium: { launch: async () => browser } };\n')
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn('0 of 4 parts failed; ran 0/', done.stdout)

    def without_a_page(self, *changes: tuple[str, str]) -> subprocess.CompletedProcess:
        """The real parent and the real shares; only the work on the page is replaced (every check holds, every fault is caught)."""
        text = CHECK
        for old, new in (('const page = await open(browser, real, phone);', 'const page = nowhere;'),
                         ('const page = await open(browser, served(f), true);', 'const page = nowhere;'),
                         ('const problem = await check(page, phone);', 'const problem = null;'),
                         ('const problem = await CHECKS[f.check](page, true);', "const problem = 'caught';"),
                         ('  const failures = [];\n', '  const failures = [];\n  const nowhere = { context: () => ({ close: async () => {} }) };\n'),
                         *changes):
            self.assertEqual(text.count(old), 1, old)
            text = text.replace(old, new)
        return self.run_script(text, 'module.exports = { chromium: { launch: async () => ({ close: async () => {} }) } };\n')

    def test_when_every_part_does_its_own_share_the_check_passes(self):
        done = self.without_a_page()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn('in 4 parts', done.stdout)

    def test_work_done_twice_does_not_hide_work_not_done(self):
        """The last part is given the share of the one before it: the totals are right, and a quarter of the work never ran."""
        done = self.without_a_page(('PHONE_CHAT_PART: String(part),', 'PHONE_CHAT_PART: String(part === 3 ? 2 : part),'))
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn('every check and fault must run exactly once', done.stdout)
        self.assertIn(' ran 0 times', done.stdout)
        self.assertIn(' ran 2 times', done.stdout)

    def test_one_part_alone_is_refused(self):
        done = self.run_script(CHECK, 'module.exports = { chromium: {} };\n', PHONE_CHAT_PART='1')
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('is set by the check itself', done.stderr)

    def test_a_part_that_fails_fails_the_check(self):
        done = self.outcome(1)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn('4 of 4 parts failed', done.stdout)

    def test_a_part_that_ends_quietly_without_its_work_fails_the_check(self):
        done = self.outcome(0)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn('0 of 4 parts failed; ran 0/', done.stdout)


if __name__ == '__main__':
    unittest.main()
