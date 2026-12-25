"""The owner's phone fixes stay tested in CI (2026-11-23): tests/phone_chat_browser.cjs plants the six faults no other
test plants (Enter sends on a phone, the page left pushed up, the height not measured, the card cut inside the chat,
the conversation far from the message box, a sheet that covers the bottom tabs),
and this file keeps it in the browser job with its faults."""
from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CI = (ROOT / '.github' / 'workflows' / 'v24-ci.yml').read_text(encoding='utf-8')
CHECK = (ROOT / 'tests' / 'phone_chat_browser.cjs').read_text(encoding='utf-8')


class ThePhoneCheckRuns(unittest.TestCase):
    def test_the_browser_job_runs_it(self):
        self.assertIn('      - run: node tests/phone_chat_browser.cjs\n', CI)
        self.assertIn('node --check tests/phone_chat_browser.cjs', CI)

    def test_it_plants_its_faults_and_fails_on_a_miss(self):
        for fault in ('enter_sends_on_phone', 'page_left_pushed_up', 'height_not_measured', 'card_cut_inside_chat',
                      'conversation_far_from_the_box', 'sheet_covers_the_bottom_tabs',
                      # the owner, 2026-12-11: "כן, זה נכון" did nothing (a silent busy return; a busy flag left set)
                      'busy_click_is_silent', 'pending_drawn_outside_the_try',
                      # the review of #724: a busy send is no approval; the notice lasts until the answer and no longer;
                      # a second drawing error is still said
                      'busy_click_returns_true', 'busy_notice_erased_early', 'busy_notice_left_after_answer',
                      'catch_render_unguarded',
                      # 2026-12-25: the next message survives the answer, and the notice ends in whatever language it was said
                      'next_message_erased', 'failed_words_lost', 'failed_words_in_another_project', 'busy_notice_in_the_old_language',
                      'answering_never_said', 'answering_said_on_every_redraw', 'answering_left_after_the_answer',
                      'answering_in_another_project', 'next_picture_erased', 'short_failed_words_lost',
                      'answering_behind_the_wide_box', 'pictures_sent_in_another_project', 'slow_picture_lost',
                      'first_picture_lost_with_the_new_project', 'picture_skipped_after_a_removal',
                      'continued_line_doubled', 'line_continued_with_a_comma_doubled', 'first_words_sent_in_another_project', 'picture_lands_in_another_project',
                      'empty_message_after_a_removal'):
            self.assertIn(f"id: '{fault}'", CHECK)
        self.assertIn('was NOT caught', CHECK)


class TheCheckRunsInPartsAndLosesNothing(unittest.TestCase):
    """2026-12-25: the check runs in four processes at once (184 s one after another, and the step stops at 3 minutes).
    A part that fails, or that ends quietly before its work is done, must fail the whole check. The real script runs here
    with a stand-in for the browser library that ends the process at once: with 1, and with 0."""

    def outcome(self, code: int) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as folder:
            module = Path(folder) / 'node_modules' / 'playwright'
            module.mkdir(parents=True)
            (module / 'index.js').write_text(
                f"if (process.env.PHONE_CHAT_PART !== undefined) process.exit({code});\nmodule.exports = {{ chromium: {{}} }};\n",
                encoding='utf-8')
            script = Path(folder) / 'tests' / 'phone_chat_browser.cjs'
            script.parent.mkdir()
            script.write_text(CHECK, encoding='utf-8')
            return subprocess.run(['node', str(script)], capture_output=True, text=True, timeout=60, cwd=folder)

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
