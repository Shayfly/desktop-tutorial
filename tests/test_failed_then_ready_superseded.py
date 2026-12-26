"""An old build failure is marked superseded once a newer build is ready (the owner's phone, 2026-11-29: "לא הצלחנו לבנות"
with no retry wanted, above "הבנייה הסתיימה בהצלחה.").

Real paths: the real build_announcement.message_for, the real MemoryConversationStore and the real investor_app
_conversation_message (what the screen receives), and the real renderChat and failureSuperseded of omni_prod/assets/app.js
executed under node (only the DOM seams are stubbed; actionButtons is a recorder of the actions it is given)."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_JS = (ROOT / 'omni_prod' / 'assets' / 'app.js').read_text(encoding='utf-8')
NODE = shutil.which('node')


def _fn(name: str) -> str:
    m = re.search(rf'^(?:async )?function {name}\(.*?^\}}', APP_JS, re.S | re.M)
    assert m, f'{name} not found in app.js'
    return m.group(0)


def _const(name: str) -> str:
    m = re.search(rf'^const {name} = \{{.*?\}};$', APP_JS, re.S | re.M)
    assert m, f'{name} not found in app.js'
    return m.group(0)


def screen_messages(build_ids, lang='he'):
    """The messages of failed builds as the customer's screen receives them (stored, then the conversation view)."""
    from omni_prod import build_announcement as ba
    from omni_prod.conversation.store import MemoryConversationStore
    import omni_prod.investor_app as ia
    s = MemoryConversationStore()
    for b in build_ids:
        msg = ba.message_for(build_id=b, error_code='build_failed', billing='released', lang=lang)
        s.add_message(project_id='p1', account_id='a', role='assistant', content=msg['content'],
                      interpretation=msg['interpretation'], request_key=f'build-failed:{b}')
    return [json.loads(json.dumps(ia._conversation_message(m), default=str)) for m in s.messages]


def render(messages, build):
    """Run the real renderChat; returns the bubble texts and the action types handed to the buttons."""
    prelude = '''
const S = { projectId: 'p1', lang: 'he', chat: { messages: MSGS, turn: null, history: {} }, build: BUILD, tasks: null, mod: null };
const T = { he: {}, en: {}, ar: {} }; const t = k => k;
const box = { scrollHeight: 0, scrollTop: 0, clientHeight: 0, kids: null, replaceChildren(...k) { this.kids = k; } };
const $ = id => id === 'thread' ? box : id === 'chatForm' ? { classList: { toggle() {} } } : null;
const h = (tag, attrs, ...kids) => ({ tag, attrs: attrs || {}, kids: kids.flat().filter(k => k != null),
  append(...k) { this.kids.push(...k.flat()); }, get lastChild() { return this.kids[this.kids.length - 1]; }, classList: { add() {} } });
const given = []; const actionButtons = list => { given.push(list.map(a => a.type)); return list.length ? { tag: 'div', attrs: {}, kids: [] } : null; };
const quickReplies = () => null, specCard = () => null, sketchCard = () => null, ensureSketch = () => {}, buildCard = () => null;
const friendlyError = () => 'failed', openTab = () => {}, loadEarlier = () => {}, restoreConversation = () => {}, autoGrow = () => {};
const pid = () => 'p1'; let olderBusy = false; const messageBody = text => String(text ?? ''), pickFocusKey = () => null, pickRestoreFocus = () => {};   // the line layout is not under test here
const renderChatStatus = () => {};      // the status line of a message on its way has its own browser check (chat_progress_browser.cjs)
'''
    body = '''
renderChat();
const text = n => typeof n === 'string' ? n : (n.kids || []).map(text).join('|');
console.log(JSON.stringify({ text: box.kids.map(text), given }));
'''
    src = (prelude.replace('MSGS', json.dumps(messages)).replace('BUILD', json.dumps(build))
           + _const('PHASE_STEP') + '\n' + _fn('phaseLabel') + '\n'      # the status line names the phase (2026-12-20)
           + _fn('failureSuperseded') + '\n' + _fn('renderChat') + '\n' + body)
    assert NODE, 'node is required to execute app.js (a missing node fails this test)'
    out = subprocess.run([NODE, '-e', src], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


class TheFailedBuildIsHistoryOnceANewerOneSucceeded(unittest.TestCase):
    def test_the_screen_receives_the_build_the_failure_belongs_to(self):
        m = screen_messages(['bld_X'])[0]
        self.assertEqual(m['intent'], 'build_failed')
        self.assertEqual([a['build_id'] for a in m['actions']], ['bld_X'])

    def test_failed_then_ready_marks_the_old_failure_and_offers_no_retry(self):
        r = render(screen_messages(['bld_X']), {'id': 'bld_Y', 'status': 'ready'})
        self.assertIn('buildSuperseded', '\n'.join(r['text']))
        self.assertEqual(r['given'], [], 'no button at all on a superseded failure: the retry is not even asked for')

    def test_failed_only_keeps_the_retry_and_says_nothing_of_a_newer_build(self):
        for build in ({'id': 'bld_X', 'status': 'failed'}, {'id': 'bld_Y', 'status': 'running'}, None):
            r = render(screen_messages(['bld_X']), build)
            self.assertNotIn('buildSuperseded', '\n'.join(r['text']), build)
            self.assertEqual(r['given'], [['retry_build']], build)

    def test_a_ready_build_that_is_the_failed_one_does_not_supersede_it(self):
        r = render(screen_messages(['bld_X']), {'id': 'bld_X', 'status': 'ready'})
        self.assertNotIn('buildSuperseded', '\n'.join(r['text']))

    def test_each_old_failure_is_marked_not_only_the_last(self):
        r = render(screen_messages(['bld_A', 'bld_B']), {'id': 'bld_C', 'status': 'ready'})
        self.assertEqual('\n'.join(r['text']).count('buildSuperseded'), 2)

    def test_the_stored_message_is_untouched_and_the_words_exist_in_every_language(self):
        m = screen_messages(['bld_X'])[0]
        render([m], {'id': 'bld_Y', 'status': 'ready'})
        self.assertEqual(m, screen_messages(['bld_X'])[0])
        for lang in ('he', 'en', 'ar'):
            self.assertRegex(APP_JS, rf'Object\.assign\(T\.{lang}, \{{ buildSuperseded:')


if __name__ == '__main__':
    unittest.main()
