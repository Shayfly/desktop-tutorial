"""B1 (review of d445ec50): the Replicate test page asked the owner to consent to "up to $0.003" while the
default model costs $0.04 (13 times more). The price is the server's `maximum_usd`; the page carries no literal."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from omni_prod.providers.image_provider import MemorySubmissionJournal

ASSETS = Path(__file__).resolve().parent.parent / 'omni_prod' / 'assets'
PAGE_FILES = ('replicate-test.html', 'replicate-test.js')
PRICE_LITERAL = re.compile(r'\$\s*\d')   # "$0.003", "$ 0.04", "$3" -- the sign is added from a variable only


def service(env=None):
    from omni_prod.providers.replicate_image_test import ReplicateImageTest
    base = {'REPLICATE_API_TOKEN': 'test-only', 'OMNI_ZERO_COST_MODE': '0', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '1'}
    return ReplicateImageTest(env=base if env is None else env, journal=MemorySubmissionJournal(), store=None,
                              urlopen=lambda req, timeout: None)


class ThePageCarriesNoPrice(unittest.TestCase):
    def test_no_price_literal_in_the_page_or_its_script(self):
        for name in PAGE_FILES:
            text = (ASSETS / name).read_text(encoding='utf-8')
            self.assertEqual(PRICE_LITERAL.findall(text), [], f'{name} hardcodes a price')

    def test_no_model_name_that_can_go_stale(self):
        for name in PAGE_FILES:
            text = (ASSETS / name).read_text(encoding='utf-8').lower()
            self.assertNotIn('schnell', text, name)

    def test_the_script_reads_the_price_from_the_response(self):
        self.assertIn('data.maximum_usd', (ASSETS / 'replicate-test.js').read_text(encoding='utf-8'))

    def test_the_consent_is_closed_until_a_price_is_known(self):
        self.assertRegex((ASSETS / 'replicate-test.html').read_text(encoding='utf-8'),
                         r'<input type="checkbox" id="confirm" disabled>')


class TheApiAlwaysStatesTheCeiling(unittest.TestCase):
    def test_not_started_carries_maximum_usd_from_the_configured_provider(self):
        t = service()
        self.assertEqual(t.status('acct')['status'], 'NOT_STARTED')
        self.assertEqual(t.status('acct')['maximum_usd'], '0.04')

    def test_unknown_submission_carries_it_too(self):
        t = service()
        t.journal.find = lambda key: type('R', (), {'provider_task_id': None})()
        out = t.status('acct')
        self.assertEqual((out['status'], out['maximum_usd']), ('UNKNOWN_SUBMISSION', '0.04'))

    def test_without_a_token_there_is_no_price_not_a_made_up_one(self):
        out = service(env={}).status('acct')
        self.assertIsNone(out['maximum_usd'])


@unittest.skipUnless(shutil.which('node'), 'node is required to execute replicate-test.js')
class ThePageShowsWhatTheServerSays(unittest.TestCase):
    HARNESS = r"""
const fs = require('fs');
const nodes = {};
const priceNodes = [{textContent: ''}, {textContent: ''}];
const mk = id => nodes[id] = nodes[id] || {id, textContent: '', disabled: false, checked: false, hidden: false, listeners: {}, addEventListener(t, f) { this.listeners[t] = f; }};
global.document = {getElementById: mk, querySelectorAll: () => priceNodes};
const reply = JSON.parse(process.argv[1]);
global.fetch = async () => ({ok: true, status: 200, json: async () => reply});
global.clearTimeout = () => {}; global.setTimeout = () => 0;
eval(fs.readFileSync(process.argv[2], 'utf8'));
setImmediate(() => { console.log(JSON.stringify({prices: priceNodes.map(n => n.textContent), consentDisabled: mk('confirm').disabled, startDisabled: mk('start').disabled})); });
"""

    def run_page(self, reply):
        p = subprocess.run(['node', '-e', self.HARNESS, json.dumps(reply), str(ASSETS / 'replicate-test.js')],
                           capture_output=True, text=True, check=True)
        return json.loads(p.stdout)

    def test_the_label_shows_the_servers_price_whatever_it_is(self):
        out = self.run_page({'status': 'NOT_STARTED', 'generation_verified': False, 'maximum_usd': '0.07'})
        self.assertEqual(out['prices'], ['$0.07', '$0.07'])
        self.assertFalse(out['consentDisabled'])

    def test_no_price_keeps_consent_closed(self):
        out = self.run_page({'status': 'NOT_STARTED', 'generation_verified': False, 'maximum_usd': None})
        self.assertEqual(out['prices'], ['…', '…'])
        self.assertTrue(out['consentDisabled'])
        self.assertTrue(out['startDisabled'])


if __name__ == '__main__':
    unittest.main()
