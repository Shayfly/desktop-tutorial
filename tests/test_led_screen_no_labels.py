"""The owner's led conversation shows no mode label and no "built from fixed rules" line (the owner, 2026-12-17, with his screenshot of 17:09: "בכלל לא
מחובר מודל לשיחה", over a reply the model had written and been paid for; "תמיד המודל צריך להיות פעיל, אין מצב כזה שלא!!!").

Root cause (said before the fix): the line at the top of the chat ("מצב שאלון מובנה — שיחת AI אינה פעילה כרגע", app.js `guidedMode`) is chosen by the screen from
`chat.interpreter`, which the server fills from `_intake_mode(project_id).mode`, a pre-check of the environment and the spend (the model switch, the budgets, the worker
route of THIS process), not from what answered; and `ai_status` 'fallback' put "built from fixed rules" under any reply the model did not write. Neither is the truth of
an owner_led turn. Every test below drives the real code; the screen's own rendering (a browser) is NOT run here."""
from __future__ import annotations

import os
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
import test_free_conversation as T  # noqa: E402
import test_led_conversation as L  # noqa: E402

from omni_prod import investor_app as A  # noqa: E402
from omni_prod.pricing import OWNER_ACCOUNT_ID  # noqa: E402

APP_JS = (Path(__file__).resolve().parents[1] / 'omni_prod' / 'assets' / 'app.js').read_text(encoding='utf-8')


class A_TheServerSaysWhenTheScreenIsTheLedConversation(unittest.TestCase):
    def test_a_every_message_of_a_led_conversation_carries_the_mark_and_no_other_conversation_does(self):
        turns, sup, _m, _model = L.drive([L.SITE, 'כן'], lambda n, message, led, brief: L.reply('הבנתי, מסעדה. איזה סגנון תרצו?'))
        shaped = [A._conversation_message(m) for m in sup.store.messages_for(L.PROJECT, limit=20) if m['role'] == 'assistant']
        self.assertTrue(shaped and all(m['led'] is True for m in shaped), shaped)
        plain = {'id': 1, 'role': 'assistant', 'content': 'x', 'brief_revision': 1, 'interpretation': {'lane': {'lane': 'standard'}}, 'interpreter': 'deterministic'}
        self.assertIs(A._conversation_message(plain)['led'], False)                      # every other conversation: unchanged
        self.assertIs(A._conversation_message({**plain, 'interpretation': {}})['led'], False)

    def test_c_a_led_turn_is_never_labelled_built_from_fixed_rules(self):
        led = {'interpretation': {'lane': {'lane': 'standard'}, 'led': {'failed': 'unavailable'}}, 'interpreter': 'deterministic'}
        plain = {'interpretation': {'lane': {'lane': 'standard'}}, 'interpreter': 'deterministic'}
        self.assertEqual(A._conversation_message_status(led), 'led')
        self.assertEqual(A._conversation_message_status(plain), 'fallback')             # every other conversation: unchanged
        self.assertEqual(A._conversation_message_status({**led, 'interpreter': 'model:x+deterministic'}), 'model')


class B_TheScreenFollowsIt(unittest.TestCase):
    """app.js is a script of the page; a browser is not run here: the two places that print a mode say they are skipped when `chat.led` is set."""

    def test_d_the_mode_line_and_the_interpreter_note_are_skipped_in_the_led_conversation(self):
        self.assertRegex(APP_JS, r"if\(S\.chat && S\.chat\.interpreter && !ledChat\(\)\) kids\.push\(h\('p',\{class:'chatMode hint'\}")
        self.assertIn("S.chat.interpreter === 'deterministic' && !ledChat()) ? h('p', { class: 'hint' }, t('interpreterNote'))", APP_JS)
        self.assertIn("function ledChat() { return Boolean(S.chat && (S.chat.messages || []).some(m => m && m.led)); }", APP_JS)
        self.assertNotIn("m.ai_status === 'led'", APP_JS)                              # the 'led' status prints nothing; only 'fallback' prints the line
        self.assertEqual(len(re.findall(r"ai_status === 'fallback'", APP_JS)), 1)


if __name__ == '__main__':
    unittest.main()
