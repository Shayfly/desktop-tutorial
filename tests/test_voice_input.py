"""The microphone beside the chat box (the owner, 2026-12-23). The browser behaviour is tests/voice_input_browser.cjs;
here: the real app's Permissions-Policy header opens the microphone to the chat page only, and CI runs the check."""
from __future__ import annotations

import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from omni_prod.investor_app import app

ROOT = Path(__file__).resolve().parents[1]
CI = (ROOT / '.github' / 'workflows' / 'v24-ci.yml').read_text(encoding='utf-8')
CLOSED = 'camera=(), microphone=(), geolocation=()'


class TheMicrophoneHeader(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def policy(self, path: str) -> str:
        return self.client.get(path).headers['Permissions-Policy']

    def test_the_chat_page_may_use_the_microphone_and_nothing_else(self):
        self.assertEqual(self.policy('/'), 'camera=(), microphone=(self), geolocation=()')

    def test_every_other_route_keeps_it_closed(self):
        for path in ('/api/status', '/assets/app.js', '/sw.js', '/replicate-test', '/r2-diagnostics', '/no-such-page'):
            with self.subTest(path=path):
                self.assertEqual(self.policy(path), CLOSED)


class TheVoiceCheckRuns(unittest.TestCase):
    def test_the_browser_job_checks_and_runs_it(self):
        self.assertIn('node --check tests/voice_input_browser.cjs', CI)
        self.assertIn('      - run: node tests/voice_input_browser.cjs\n', CI)


if __name__ == '__main__':
    unittest.main()
