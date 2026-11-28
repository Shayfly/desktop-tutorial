"""The legacy SITE route is deleted (the owner, 2026-11-28: "אם לא קורה כלום לפלטפורמה אז אפשר למחוק את הישן").

A content-only site has one route (site_content). A request that route cannot serve is refused out loud by install(),
before any model call: SiteUnsupported -> error_code 'site_unsupported', credits released, the reason in the evidence
and in the customer's words. Only a request that is not a content-only site (an app, a game, a SaaS) stays on the
general path, whatever the flag says. An edit request on a site built on the deleted route fails loudly
(LegacySiteNotEditable) and rebuilds nothing; apps and new-route sites are edited as before.

The base prompt is the owner's law-firm brief (a production row, tests/fixtures/site_content_bld_b0eb47a5.json). The
legacy-built project is the owner's bld_ab78f528 (tests/fixtures/owner_build_ab78f528: app.py and project.json as
production wrote them, 2026-11-22; it went to the old path as 'approved_windows'). Mutations:
tests/negative_controls/drop_legacy_site.json.
"""
import json
import os
import unittest
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from unittest.mock import MagicMock

from omni_prod import site_content as SC
from omni_prod import worker_tasks
from omni_prod.section_library import DIRECTIONS

ROOT = Path(__file__).resolve().parent.parent
PROMPT = json.loads((ROOT / 'tests' / 'fixtures' / 'site_content_bld_b0eb47a5.json').read_text(encoding='utf-8'))['prompt']
OWNER = {'user_id': 'usr_owner_test'}
APP = 'אפליקציה לניהול משמרות לעובדים: התחברות, טבלת משמרות, החלפות בין עובדים ואישור מנהל.'
LEGACY_APP = (ROOT / 'tests' / 'fixtures' / 'owner_build_ab78f528' / 'app.py').read_text(encoding='utf-8')
LEGACY_MANIFEST = (ROOT / 'tests' / 'fixtures' / 'owner_build_ab78f528' / 'project.json').read_text(encoding='utf-8')


def with_request(text: str, prompt: str = PROMPT) -> str:
    end = prompt.index('--- Approved project brief')
    return prompt[:end] + text + '\n' + prompt[end:]


def cases() -> dict:
    """reason -> a content-only request that decide() sends off the route for that reason."""
    from omni_prod.window_catalog import prompt_lines
    logo = 'Uploaded logo attachment: att_' + 'a' * 32 + '; sha256=' + 'b' * 64 + '.'
    gallery = ('Uploaded image 1 attachment: att_' + 'c' * 32 + '; sha256=' + 'd' * 64
               + '; src="148ai-asset://upload/1"; placement: gallery; role place: "המשרד".')
    return {
        'not_hebrew': ('A website for my law firm Cohen and Co. Phone 03-5551234.\n--- Approved project brief '
                       '(binding; fingerprint 0123456789abcdef) ---\nSign-in: NONE. Do not add login.\n'
                       'Do not store personal or contact details of people.\nProduct kind: CONTENT-ONLY website.'),
        'uploaded_logo': PROMPT + '\n' + logo,
        'approved_windows': PROMPT + '\n' + '\n'.join(prompt_lines(['mega_menu'])),
        'image_place_gallery': PROMPT + '\n' + gallery,
        'icon_image': with_request('אני רוצה גם לוגו למשרד.'),
        'several_pictures': with_request('אני רוצה 3 תמונות של המשרד.'),
        'beyond_one_page': with_request('אני רוצה תמונה לכל שירות ועמוד נפרד לכל נושא.'),
        'phone_not_one': with_request('טלפון נוסף: 04-8123456.'),
        'address_not_one': with_request('סניף נוסף: רחוב הרצל 12, חיפה.'),
        'email_not_one': with_request('מייל נוסף: info@cohen-law.co.il'),
        'whatsapp_negated': with_request('בלי כפתור וואטסאפ בראש העמוד.'),
        'outline_unmapped': PROMPT.replace('4. איך זה עובד:', '4. הצוות שלנו:', 1),
        'name_not_declared': PROMPT.replace('"כהן ושות׳ – דיני עבודה"', 'כהן ושות׳ – דיני עבודה'),
    }


def on(**extra):
    return mock.patch.dict(os.environ, {'OMNI_SITE_LIBRARY': 'on', **extra})


def refused(prompt, **kw):
    engine = SimpleNamespace(architect='a', generator='g', repairer='r', executor='e')
    try:
        SC.install(engine, prompt=prompt, gateway=None, request=OWNER, **kw)
    except SC.SiteUnsupported as exc:
        return engine, exc
    raise AssertionError('install() did not refuse')


class EveryContentSiteReasonRefusesOutLoud(unittest.TestCase):
    def test_each_reason_raises_before_any_model_call_with_the_reason_and_the_customers_words(self):
        with on():
            for reason, prompt in cases().items():
                with self.subTest(reason=reason):
                    self.assertTrue(SC.decide(prompt, OWNER).reason.startswith(reason))
                    engine, exc = refused(prompt)
                    self.assertTrue(exc.reason.startswith(reason), exc.reason)
                    self.assertIn('לא בנינו את האתר ולא חויבתם', str(exc))
                    self.assertNotIn('legacy', str(exc))
                    # the engine is exactly as it was: no part replaced, and the decision is kept for the evidence
                    self.assertEqual((engine.architect, engine.generator, engine.repairer, engine.executor),
                                     ('a', 'g', 'r', 'e'))
                    self.assertEqual(SC.report(engine)['reason'], exc.reason)
                    self.assertEqual(worker_tasks.failure_code(exc), 'site_unsupported')

    def test_the_flag_and_the_account_list_are_stops_not_fallbacks(self):
        with mock.patch.dict(os.environ, {'OMNI_SITE_LIBRARY': 'off'}):
            self.assertEqual(refused(PROMPT)[1].reason, 'flag_off')
        with mock.patch.dict(os.environ, {'OMNI_SITE_LIBRARY': 'accounts', 'OMNI_SITE_LIBRARY_ACCOUNTS': 'usr_a'}):
            self.assertEqual(refused(PROMPT)[1].reason, 'account_not_listed')

    def test_plan_governed_and_a_missing_palette_refuse_too(self):
        with on():
            self.assertEqual(refused(PROMPT, plan_governed=True)[1].reason, 'plan_governed')
            with mock.patch.dict(DIRECTIONS['palettes'], {}, clear=True):
                self.assertTrue(refused(PROMPT)[1].reason.startswith('palette_not_in_library'))

    def test_a_reason_with_no_words_still_refuses_and_names_itself(self):
        with on(), mock.patch.object(SC, 'decide', return_value=SC.Route(SC.LEGACY, 'brand_new_reason')):
            _, exc = refused(PROMPT)
        self.assertIn('brand_new_reason', str(exc))
        self.assertIn('לא בנינו', str(exc))

    def test_the_refusal_is_logged_as_a_warning_and_the_decision_as_info(self):
        engine = SimpleNamespace()
        with on(), self.assertLogs('omni_prod.site_content', level='INFO') as logs, self.assertRaises(SC.SiteUnsupported):
            SC.install(engine, prompt=with_request('אני רוצה 3 תמונות של המשרד.'), gateway=None, request=OWNER)
        text = '\n'.join(logs.output)
        self.assertIn('SITE_ROUTE route=legacy reason=several_pictures', text)
        self.assertIn('SITE_UNSUPPORTED reason=several_pictures', text)

    def test_the_customer_sees_it_in_all_three_languages(self):
        app_js = (ROOT / 'omni_prod' / 'assets' / 'app.js').read_text(encoding='utf-8')
        for code in ('site_unsupported', 'legacy_site_not_editable'):
            self.assertEqual(app_js.count(code), 3 + (1 if code == 'site_unsupported' else 0), code)   # he, en, ar (+ the branch)


class AnAppKeepsTheGeneralPath(unittest.TestCase):
    def test_whatever_the_flag_says_an_app_is_untouched(self):
        for env in ({'OMNI_SITE_LIBRARY': 'off'}, {'OMNI_SITE_LIBRARY': 'on'},
                    {'OMNI_SITE_LIBRARY': 'accounts', 'OMNI_SITE_LIBRARY_ACCOUNTS': 'usr_a'}):
            with self.subTest(env), mock.patch.dict(os.environ, env):
                engine = SimpleNamespace(architect='a', generator='g', repairer='r', executor='e')
                route = SC.install(engine, prompt=APP, gateway=None, request=OWNER)
                self.assertEqual((route.route, route.reason), (SC.LEGACY, 'not_content_only'))
                self.assertEqual((engine.architect, engine.generator, engine.repairer, engine.executor),
                                 ('a', 'g', 'r', 'e'))

    def test_an_unknown_flag_value_still_raises_and_the_default_is_on(self):
        with mock.patch.dict(os.environ, {'OMNI_SITE_LIBRARY': 'yes'}):
            with self.assertRaises(ValueError):
                SC.decide(PROMPT, OWNER)
        env = {k: v for k, v in os.environ.items() if k != 'OMNI_SITE_LIBRARY'}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(SC.mode(), 'on')
            self.assertEqual(SC.decide(PROMPT, OWNER, year='2026').route, SC.ROUTE)


# ---- an edit request on a site built on the deleted route ---------------------------------------------------------
SPEC = {'title': 'Studio', 'summary': 's', 'stack': ['python'],
        'requirements': [{'id': 'R1', 'text': 'show the page', 'kind': 'functional', 'mandatory': True}],
        'acceptance': [{'id': 'A1', 'requirement_id': 'R1', 'text': 'home shows the page'}]}


def repository(*, brief: str, site_route: bool = False) -> dict:
    """The owner's production legacy build (app.py, project.json) with the rights manifest the platform stores next to it."""
    manifest = json.loads(LEGACY_MANIFEST)
    if site_route:
        manifest['site_route'] = 'section_library/1'
    return {'app.py': LEGACY_APP, '.omni/project.json': json.dumps(manifest),
            'rights/rights-manifest.json': json.dumps({'original_prompt': brief})}


class Jobs:
    def __init__(self):
        self.completions = []

    def get_request(self, _id):
        return {'project_id': 'p1', 'user_id': 'u1', 'source_version_id': 'v1', 'followup': 'change the phone',
                'target_markets': ('IL',), 'rights_evidence': []}

    def transition_running(self, _id):
        return True

    def complete(self, _id, **kw):
        self.completions.append(kw)
        return True


def edit(repo: dict):
    from omni_prod.product_spec import ProductSpec
    jobs, subs, classifier_calls = Jobs(), MagicMock(), []
    workspace = MagicMock()
    workspace.get.return_value = SimpleNamespace(repository=lambda: dict(repo))
    spec_repo = SimpleNamespace(get=lambda version_id, project_id: ProductSpec.from_dict(SPEC))

    def factory():
        classifier_calls.append('components built')
        raise RuntimeError('the edit pipeline was reached')
    try:
        worker_tasks._run_modification_job(
            'mod_1', jobs=jobs, spec_repo=spec_repo, workspace=workspace, subscriptions=subs,
            components_factory=factory, quality_fn=None, security_fn=None, rights_engine=None)
        error = None
    except Exception as exc:  # the job records its terminal state and re-raises
        error = exc
    return jobs, subs, classifier_calls, error


class AnEditOfALegacySiteFailsLoudly(unittest.TestCase):
    def test_the_owners_real_legacy_build_is_recognised_and_stops_before_any_model_call(self):
        repo = repository(brief=PROMPT)
        self.assertEqual(SC.legacy_site_reason(repo), 'legacy_site')
        jobs, subs, reached, error = edit(repo)
        self.assertIsInstance(error, SC.LegacySiteNotEditable)
        self.assertEqual(reached, [])                         # no components built: nothing was rebuilt
        final = jobs.completions[-1]
        self.assertEqual((final['status'], final['error_code']), ('FAILED', 'legacy_site_not_editable'))
        self.assertIn('לא שינינו אותו ולא חויבתם', final['error_message'])
        subs.release.assert_called_once_with(build_id='mod_1')   # nothing was spent: the credits are released
        subs.settle.assert_not_called()

    def test_an_app_and_a_new_route_site_are_edited_as_before(self):
        for label, repo in (('app', repository(brief=APP)), ('section_library site', repository(brief=PROMPT, site_route=True))):
            with self.subTest(label):
                self.assertIsNone(SC.legacy_site_reason(repo))
                _, _, reached, error = edit(repo)
                self.assertEqual(reached, ['components built'])
                self.assertEqual(str(error), 'the edit pipeline was reached')

    def test_an_unreadable_project_is_not_guessed(self):
        for repo in ({}, {'app.py': 'x'}, {'.omni/project.json': '{', 'rights/rights-manifest.json': '{}'},
                     {'.omni/project.json': '{}', 'rights/rights-manifest.json': '{"original_prompt": 5}'}):
            self.assertIsNone(SC.legacy_site_reason(repo))


if __name__ == '__main__':
    unittest.main()
