"""Warehouse 142 (found 2026-11-28): a 409 refusal reached the customer as the server's English sentence, and one of them
carried a technical id.

Root cause: `app.js explain()` answers a 409 by its code from `serverSaid` (and `b_<code>` for the approval gates) and, for
any other code, shows `detail.message` -- the server's own English. The codes of `brief_repository.ApprovalError`
(approval_not_found, approval_used, approval_stale, approval_expired, brief_incomplete) had no words, so the customer read
"this approval already started build bld_..." (the build id inside the sentence), "some questions are still open", and so on.

Real path: app.js as shipped (its own tables and `explain`, run by node), and the real `PostgresBriefRepository.consume`
raising the real `ApprovalError` against a scripted cursor. The words are in Hebrew, Arabic and English."""
import json
import re
import unittest
from pathlib import Path

from omni_prod import brief_repository as BR
from tests.test_plain_words_failure_and_approval import offences

ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / 'omni_prod' / 'assets' / 'app.js').read_text(encoding='utf-8')
CODES = ('approval_not_found', 'approval_used', 'approval_stale', 'approval_expired', 'brief_incomplete',
         'requirements_invalid')


def run_js(expression: str, lang: str):
    import subprocess
    tables = APP[APP.index('const T ='):APP.index('const S =')]
    assigns = '\n'.join(re.findall(r'^Object\.assign\(T\.(?:he|en|ar), \{.*?\}\);$', APP, re.S | re.M))
    parts = [tables, f'const S = {{lang: {json.dumps(lang)}, me: null, signedIn: true}};', assigns,
             'function t(k) { return T[S.lang][k]; }',
             re.search(r'^class ApiError extends Error \{.*?\n\}', APP, re.S | re.M).group(),
             re.search(r'^function explain\(.*?\n\}', APP, re.S | re.M).group(),
             f'console.log(JSON.stringify({expression}));']
    done = subprocess.run(['node', '-'], input='\n'.join(parts), capture_output=True, text=True, timeout=50)
    assert done.returncode == 0, done.stderr[-1500:]
    return json.loads(done.stdout)


class TheCustomerReadsWordsNotTheServersEnglish(unittest.TestCase):
    def test_every_409_code_of_the_approval_has_words_in_the_three_languages(self):
        for lang in ('he', 'ar', 'en'):
            for code in CODES:
                english = f'English sentence for {code} with bld_9f8e7d6c'
                shown = run_js(f'explain(new ApiError(409, {json.dumps({"error": code, "message": english})}))', lang)
                with self.subTest(lang=lang, code=code):
                    self.assertNotIn(english, shown)
                    self.assertNotIn('bld_', shown)
                    self.assertEqual(offences(shown, 'he' if lang == 'he' else 'en'), [], shown)
                    if lang != 'en':
                        self.assertRegex(shown, r'[֐-׿]' if lang == 'he' else r'[؀-ۿ]')
                    self.assertEqual(shown, run_js(f't("conflictSaid")[{json.dumps(code)}]', lang))

    def test_not_ready_is_not_told_as_no_request_yet(self):
        # review of #719 (S2): only POST /sketches raises 409 not_ready (reasons already_built, not_a_site, flag_off, ...), at
        # a point where the customer already has a request; "there is no request to confirm yet" would be false there.
        for lang in ('he', 'ar', 'en'):
            for reason in ('already_built', 'not_a_site', 'flag_off'):
                shown = run_js(f'explain(new ApiError(409, {json.dumps({"error": "not_ready", "reason": reason})}))', lang)
                with self.subTest(lang=lang, reason=reason):
                    self.assertEqual(shown, run_js('t("err409")', lang))
        self.assertNotIn('not_ready', run_js('Object.keys(t("conflictSaid"))', 'he'))

    def test_every_error_code_the_repository_can_raise_is_in_the_table(self):
        source = (ROOT / 'omni_prod' / 'brief_repository.py').read_text(encoding='utf-8')
        raised = set(re.findall(r"ApprovalError\('([a-z_]+)'", source))
        self.assertTrue(raised, 'the repository raises approval errors')
        for lang in ('he', 'ar', 'en'):
            table = run_js('Object.keys(t("conflictSaid"))', lang)
            with self.subTest(lang=lang):
                self.assertEqual(sorted(raised - set(table)), [])


class TheTechnicalIdStaysInTheLog(unittest.TestCase):
    class Cur:
        def __init__(self, row):
            self.row = row

        def execute(self, *a, **k):
            pass

        def fetchone(self):
            return self.row

    def test_a_used_approval_says_no_build_id_to_the_client_and_logs_it(self):
        row = ('p', 'a', 1, 'fp', 'bc', 'cf', 'bf', 'USED', None, 'bld_9f8e7d6c')
        repo = BR.PostgresBriefRepository(pool=None)
        with self.assertLogs('omni_prod.brief_repository', 'INFO') as logs, self.assertRaises(BR.ApprovalError) as ctx:
            repo.consume(self.Cur(row), approval_id='apr_1', project_id='p', account_id='a', build_contract_id='bc',
                         contract_fingerprint='cf', budget_fingerprint='bf', build_id='bld_new')
        self.assertEqual(ctx.exception.code, 'approval_used')
        self.assertNotIn('bld_', str(ctx.exception))
        self.assertTrue(any('bld_9f8e7d6c' in line for line in logs.output))


if __name__ == '__main__':
    unittest.main()
