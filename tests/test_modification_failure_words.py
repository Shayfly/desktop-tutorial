"""Warehouse 70 (the owner, 2026-11-20): a failed change request tells the customer what really happened.

Root cause, read from the code: a build that fails has words by code (app.js errCodes, via friendlyError/failureView).
A change request (modification_requests) that fails did not use them: renderMod printed `error_message` raw -- the
engine's English ("quality score 61 below minimum 70 (...)", "ModelGatewayError: all model routes failed: gemini-...") --
and its code is the engine's gate name (worker_tasks.execute_modification_job: error_code = blocking_gate), one of
verification / quality / security / rights, which errCodes does not know. A queue failure of a change (worker_lost,
provider_liability_unknown, build_timeout, model_unavailable ...) was printed the same way.

On the real path: app.js is executed as shipped (its tables and functions, in node); the gate names are read from
modification_engine.py itself; failure_code is called with real exception types.
"""
import json
import logging
import re
import subprocess
import unittest
from pathlib import Path

from omni_prod.worker_tasks import NO_CHANGE_PRODUCED, failure_code
from tests.test_error_codes_tell_the_real_cause import OTHER_FAILED_CODES, worker_failed_codes

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'omni_prod' / 'assets' / 'app.js'
ENGINE = ROOT / 'omni_prod' / 'modification_engine.py'
RAW = 'ModelGatewayError: all model routes failed: gemini-3.8-flash: model did not return valid JSON; quality score 61'
LANGS = ('he', 'en', 'ar')


def _fn(source, name):
    found = re.search(r'^(?:async )?function ' + name + r'\(.*?\n\}', source, re.S | re.M)
    assert found, f'app.js has no function {name}'
    return found.group()


def _const(source, name):
    found = re.search(r'^const ' + name + r' = .*;$', source, re.M)
    assert found, f'app.js has no const {name}'
    return found.group()


def run_js(expression, *, lang='he', me=None):
    """(value, console.error lines) of `expression` against app.js's own tables and functions."""
    source = APP.read_text(encoding='utf-8')
    tables = source[source.index('const T ='):source.index('const S =')]
    assigns = '\n'.join(re.findall(r'^Object\.assign\(T\.(?:he|en), \{.*?\}\);$', source, re.S | re.M))
    parts = [tables, f'const S = {{lang: {json.dumps(lang)}, me: {json.dumps(me)}, signedIn: true}};', assigns,
             'function t(k) { return T[S.lang][k]; }',
             'const __errors = []; console.error = (m) => __errors.push(String(m));',
             *(_const(source, c) for c in ('NOT_CHARGED_BILLING', 'NOT_CHARGED_CODES', 'CHARGE_UNKNOWN_CODES', 'FAIL_ACTION',
                                           'MOD_GATE_CODES', 'MOD_WORDS_AS', 'MOD_FAIL_ACTION', 'LOGGED_NO_WORDS')),
             *(_fn(source, f) for f in ('notRunLine', 'stopReasonLine', 'noWordsFor', 'notChargedFor', 'friendlyError',
                                        'ownerView', 'failureView', 'modFailureView', 'modOutcomeView', 'requestEditLabel')),
             f'console.log(JSON.stringify([{expression}, __errors]));']
    done = subprocess.run(['node', '-'], input='\n'.join(parts), capture_output=True, text=True, timeout=50)
    assert done.returncode == 0, done.stderr[-1500:]
    return json.loads(done.stdout)


def failed_mod(code, **evidence):
    return {'status': 'FAILED', 'error_code': code, 'error_message': RAW, 'evidence': evidence}


# Codes a FAILED build can carry that a change request cannot: each is set only on the build route (the queue's
# build_not_found / preview_no_build_queue, the customer-input and dependency gates, the image checks, the site-content
# route, the build's release policy and preview, the build's capability and infrastructure checks). A new code in
# worker_tasks must be put here (a build code) or get words in modErrCodes (a change can carry it): the test below fails
# until one is done.
BUILD_ONLY = {'build_not_found', 'needs_customer_input', 'unsupported_dependency', 'image_mismatch', 'site_content_invalid',
              'site_render_defect', 'release_policy_failed', 'release_policy_unavailable', 'preview_not_ready',
              'capability_gate_failed', 'capability_not_configured', 'infrastructure_not_configured', 'site_request_not_read'}
EDIT_CODES = {'rights_gate_not_clear', 'model_budget_exhausted', NO_CHANGE_PRODUCED}
GATE_CODES_WORDS = ('verification_failed', 'quality_gate_failed', 'security_gate_failed', 'rights_gate_not_clear', NO_CHANGE_PRODUCED)
MACHINERY = re.compile(r'שרת|server|redis|worker|queue|docker|sandbox|خادم|سيرفر|الخادم', re.IGNORECASE)
BUILT_AND_SAVED = re.compile(r'built|saved|נבנה|נשמר|بُني|حُفظ', re.IGNORECASE)


def mod_words(lang):
    source = APP.read_text(encoding='utf-8')
    translations = source[source.index('const T ='):source.index('const S =')]
    js = translations + f'\nconsole.log(JSON.stringify(T[{json.dumps(lang)}].modErrCodes));'
    return json.loads(subprocess.run(['node', '-e', js], capture_output=True, text=True, check=True).stdout)


def change_codes():
    queue = (worker_failed_codes() | set(OTHER_FAILED_CODES)) - {'preview_no_build_queue'}
    return engine_gate_names() | {NO_CHANGE_PRODUCED} | (queue - BUILD_ONLY)


def engine_gate_names():
    return set(re.findall(r"GateResult\(False, '([a-z_]+)'", ENGINE.read_text(encoding='utf-8')))


class AFailedChangeIsSaidInTheCustomersWords(unittest.TestCase):
    def test_the_gate_names_the_engine_can_fail_a_change_with_are_all_mapped_to_words(self):
        gates = engine_gate_names()
        self.assertEqual(gates, {'verification', 'quality', 'security', 'rights'})
        mapped, _ = run_js('MOD_GATE_CODES')
        self.assertEqual(set(mapped), gates)
        for lang in LANGS:
            words = set(mod_words(lang))
            for gate, code in mapped.items():
                with self.subTest(lang=lang, gate=gate):
                    self.assertIn(code, words)

    def test_the_build_only_list_names_real_codes_and_every_other_code_has_change_words_in_all_languages(self):
        queue = (worker_failed_codes() | set(OTHER_FAILED_CODES)) - {'preview_no_build_queue'}
        self.assertEqual(BUILD_ONLY - queue, set(), 'BUILD_ONLY names a code no build route sets any more')
        aliases, _ = run_js('MOD_WORDS_AS')
        gates, _ = run_js('MOD_GATE_CODES')
        for lang in LANGS:
            words = mod_words(lang)
            for code in sorted(change_codes()):
                with self.subTest(lang=lang, code=code):
                    key = aliases.get(gates.get(code, code), gates.get(code, code))
                    self.assertIn(key, words, f'a change failing with {code} has no words in {lang}')

    def test_every_change_code_reads_its_own_words_in_every_language_never_the_raw_text(self):
        gates, _ = run_js('MOD_GATE_CODES')
        aliases, _ = run_js('MOD_WORDS_AS')
        for lang in LANGS:
            words = mod_words(lang)
            stayed, _ = run_js('t("modStayed")', lang=lang)
            for code in sorted(change_codes()):
                with self.subTest(lang=lang, code=code):
                    view, errors = run_js(f'modFailureView({json.dumps(failed_mod(code))})', lang=lang)
                    self.assertEqual(errors, [], f'{code} has no words')
                    for leak in ('ModelGatewayError', 'gemini', 'quality score', 'routes failed', 'valid JSON', code):
                        self.assertNotIn(leak, view['text'])
                    self.assertTrue(view['text'].rstrip().endswith('".'), view['text'])
                    mapped = gates.get(code, code)
                    self.assertIn(words[aliases.get(mapped, mapped)], view['text'])
                    self.assertIn(stayed, view['text'])      # the site stayed as it was, nothing saved: true for every FAILED change

    def test_the_words_of_a_change_name_no_machinery_and_never_say_the_site_was_built_or_saved(self):
        for lang in LANGS:
            for code, text in mod_words(lang).items():
                with self.subTest(lang=lang, code=code):
                    self.assertIsNone(MACHINERY.search(text), text)
                    if code in GATE_CODES_WORDS:
                        # the build's gate sentences say "the site was built (and saved)": false for a change, whose
                        # candidate is stored only when it is ready for review
                        self.assertIsNone(BUILT_AND_SAVED.search(text), text)

    def test_a_rights_failure_tells_the_customer_to_edit_the_request_not_to_resend_it(self):
        # the same words fail the same rights check again (modification_engine._evaluate_gates), so "try again" is wrong
        for code in EDIT_CODES:
            for lang, tail in (('he', 'שנו את הניסוח ולחצו על "שליחת שינוי".'), ('en', 'change it and press "Send change".'),
                               ('ar', 'عدّلوه واضغطوا على "إرسال التغيير".')):
                with self.subTest(code=code, lang=lang):
                    view, _ = run_js(f'modFailureView({json.dumps(failed_mod(code))})', lang=lang)
                    self.assertTrue(view['text'].endswith(tail), view['text'])
        view, _ = run_js(f'modFailureView({json.dumps(failed_mod("rights"))})')
        self.assertTrue(view['text'].endswith('שנו את הניסוח ולחצו על "שליחת שינוי".'), view['text'])
        for code in sorted(change_codes() - EDIT_CODES - {'rights'}):
            view, _ = run_js(f'modFailureView({json.dumps(failed_mod(code))})')
            self.assertTrue(view['text'].endswith('כתבו את השינוי ולחצו על "שליחת שינוי".'), (code, view['text']))

    def test_a_failed_change_names_the_button_it_has_not_the_builds(self):
        view, _ = run_js(f'modFailureView({json.dumps(failed_mod("worker_lost"))})')
        self.assertTrue(view['text'].endswith('לחצו על "שליחת שינוי".'), view['text'])
        self.assertNotIn('לנסות לבנות שוב', view['text'])
        view, _ = run_js(f'modFailureView({json.dumps(failed_mod("worker_lost"))})', lang='en')
        self.assertTrue(view['text'].endswith('press "Send change".'), view['text'])

    def test_not_charged_is_said_only_when_the_record_says_so(self):
        released, _ = run_js(f'modFailureView({json.dumps(failed_mod("worker_lost", billing="released"))})')
        self.assertIn('הטיפול בשינוי נתקע ועצרנו אותו.', released['text'])
        self.assertIn('לא חויבתם.', released['text'])
        unknown, _ = run_js(
            f'modFailureView({json.dumps(failed_mod("provider_liability_unknown", billing="released"))})')
        self.assertNotIn('לא חויבתם.', unknown['text'])
        self.assertIn('עוד לא ידוע אם חויבתם', unknown['text'])

    def test_an_unknown_code_fails_loudly_once_and_still_never_shows_the_raw_text(self):
        for code in ('a_code_nobody_wrote_words_for', None, 'quality ', *sorted(BUILD_ONLY)):
            with self.subTest(code=code):
                view, errors = run_js(f'modFailureView({json.dumps(failed_mod(code))})')
                self.assertEqual(len(errors), 1, errors)
                self.assertIn('no customer words for failure code', errors[0])
                self.assertIn('השינוי לא הצליח בגלל תקלה אצלנו.', view['text'])
                self.assertIn('האתר נשאר כמו שהיה', view['text'])
                self.assertNotIn('ModelGatewayError', view['text'])

    def test_the_same_unknown_code_is_logged_once_not_on_every_render(self):
        bad = json.dumps(failed_mod('a_code_nobody_wrote_words_for'))
        _, errors = run_js(f'[modFailureView({bad}), modFailureView({bad}), modFailureView({bad})]')
        self.assertEqual(len(errors), 1, errors)
        other = json.dumps(failed_mod('another_code_nobody_wrote_words_for'))
        _, errors = run_js(f'[modFailureView({bad}), modFailureView({other}), modFailureView({bad})]')
        self.assertEqual(len(errors), 2, errors)
        build = json.dumps({'status': 'failed', 'error_code': 'a_code_nobody_wrote_words_for', 'error_message': 'x'})
        _, errors = run_js(f'[friendlyError({build}), friendlyError({build})]')
        self.assertEqual(len(errors), 1, errors)

    def test_a_failed_build_with_an_unknown_code_is_loud_too(self):
        text, errors = run_js(
            'friendlyError({status: "failed", error_code: "a_code_nobody_wrote_words_for", error_message: "x"})')
        self.assertIn('הבנייה לא הצליחה בגלל תקלה אצלנו.', text)
        self.assertEqual(len(errors), 1)
        _, errors = run_js('friendlyError({status: "failed", error_code: "worker_lost", error_message: "x"})')
        self.assertEqual(errors, [])

    def test_a_clarification_or_a_conflict_reads_fixed_words_and_the_classifiers_reason_is_the_owners(self):
        # ChangeClassifierAgent's reason is a model's free text (autonomous_agents._CHANGE_SYSTEM asks for "reason" and
        # nothing about who reads it): it can name acceptance ids and category names
        reason = 'category ambiguous: acceptance_ids A3, R7 conflict with system_bug'
        for status in ('NEEDS_CLARIFICATION', 'CLARIFICATION_REQUIRED', 'CONFLICT'):
            for lang in LANGS:
                with self.subTest(status=status, lang=lang):
                    view, errors = run_js(
                        f'modOutcomeView({json.dumps({"status": status, "classification_reason": reason})})', lang=lang)
                    self.assertEqual(errors, [])
                    for leak in ('acceptance_ids', 'A3', 'system_bug', 'ambiguous'):
                        self.assertNotIn(leak, view['text'])
                    self.assertIn(reason, view['raw'])
                    self.assertTrue(view['text'].rstrip().endswith('".'), view['text'])
        view, _ = run_js('modOutcomeView({status: "ERROR"})')
        self.assertNotIn('ERROR', view['text'])

    def test_renderMod_and_the_visual_editor_use_it_and_only_the_owner_sees_the_raw_text(self):
        source = APP.read_text(encoding='utf-8')
        body = source[source.index('function renderMod'):]
        body = body[:body.index('box.replaceChildren(...kids)')]
        self.assertRegex(body, r"const mv = modOutcomeView\(m\)")
        self.assertRegex(body, r"ownerView\(\) && mv\.raw")
        self.assertNotIn('m.classification_reason', body)
        self.assertNotRegex(body, r"error_message \|\|")
        edit = (ROOT / 'omni_prod' / 'assets' / 'visual-edit.js').read_text(encoding='utf-8')
        self.assertIn('modOutcomeView(m)', edit)
        self.assertNotIn('m.classification_reason', edit)
        self.assertNotRegex(edit, r"m\.error_message \|\|")


class ARepairThatChangedNothingIsSaidWithItsOwnCode(unittest.TestCase):
    """Review of #574 (S2): the engine fails a free repair whose candidate is the unchanged original while every gate
    passed (modification_engine.propose). The worker wrote error_code and error_message as None."""

    def run_unchanged(self):
        from tests.test_m4_worker import ModHarness
        h = ModHarness(category='missing_requirement', acceptance_ids=('A1',), repo={'app.py': 'WORKING'})
        return h, h.run()

    def test_the_real_engine_path_writes_a_code_and_a_message(self):
        h, status = self.run_unchanged()
        self.assertEqual(status, 'FAILED')
        f = h.jobs.final
        self.assertEqual(f['error_code'], NO_CHANGE_PRODUCED)
        self.assertIn('unchanged', f['error_message'])
        self.assertIsNone(f['candidate_repository'])

    def test_the_code_has_words_in_every_language_and_the_customer_reads_them(self):
        for lang, word in (('he', 'שום הבדל'), ('en', 'no difference'), ('ar', 'أي فرق')):
            view, errors = run_js(f'modFailureView({json.dumps(failed_mod(NO_CHANGE_PRODUCED))})', lang=lang)
            self.assertEqual(errors, [])
            self.assertIn(word, view['text'])

    def test_a_gate_failure_still_carries_its_gate_name(self):
        from tests.test_m4_worker import ModHarness
        h = ModHarness(category='missing_requirement', quality_ok=False)
        self.assertEqual(h.run(), 'FAILED')
        self.assertEqual(h.jobs.final['error_code'], 'quality')


class TheCatchAllIsNotSilent(unittest.TestCase):
    def test_an_exception_with_no_code_of_its_own_is_named_in_the_log(self):
        class SomethingNew(Exception):
            pass
        with self.assertLogs('omni_prod.worker_tasks', level=logging.ERROR) as cm:
            self.assertEqual(failure_code(SomethingNew('x')), 'worker_exception')
        self.assertIn('SomethingNew', cm.output[0])

    def test_an_exception_with_a_code_of_its_own_logs_nothing(self):
        from omni_prod.build_control import BuildDeadline
        with self.assertNoLogs('omni_prod.worker_tasks', level=logging.ERROR):
            self.assertEqual(failure_code(BuildDeadline('late')), 'build_timeout')


if __name__ == '__main__':
    unittest.main()
