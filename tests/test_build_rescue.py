"""OMNI_BUILD_RESCUE=owner: the owner's build bld_590d9bc2 (2026-12-14), replayed on the real path.

What production did (tests/fixtures/build_rescue_bld_590d9bc2.json, from the build's evidence as the task brief records
it): 17 images were generated and verified, but the model wrote every image address in a helper of pages.py,
f'148ai-asset://image/{n}'. The transform replaces only a LITERAL marker, so the page served the raw address (404), the
static check said "Generated image 1 (hero) is not on the page", and the six repair rounds all repaired the same first
failure -- a generated test that read the date 2026-12-14 as a phone number -- and were discarded or cycled.

Real here: GeneratedImage, generated_images._Transform and GeneratedImagesExecutor, asset_markers' gate, the
AutonomousProductEngine repair loop with production's settings (6 rounds, one second chance), pricing.build_rescue,
build_announcement. The generated app's own tests RUN (pytest in a subprocess on the materialised repository, as the
sandbox does). Replaced: the model (a fixed script: the draft with the runtime helper and the relative-path logo, and a
repairer that escapes the date's hyphens every round, as production's did) and the sandbox transport (a local pytest run
stands in for the remote runner).
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from omni_prod import asset_markers, build_announcement, pricing
from omni_prod import generated_images as G
from omni_prod.autonomous_core import AcceptanceFailure, AutonomousProductEngine, ExecutionReport
from omni_prod.product_spec import AcceptanceCriterion, ProductSpec, Requirement
from omni_prod.repository_assets import materialize
from omni_prod.repository_patch import FilePatch

FIXTURES = Path(__file__).resolve().parent / 'fixtures'
EVIDENCE = json.loads((FIXTURES / 'build_rescue_bld_590d9bc2.json').read_text(encoding='utf-8'))
BRIEF = (FIXTURES / 'pilates_brief_owner_2026-12-14.txt').read_text(encoding='utf-8')
OWNER = pricing.OWNER_ACCOUNT_ID

SPEC = ProductSpec(title='נשימה', summary='Pilates studio site', stack=('python',),
                   requirements=(Requirement('R1', 'the home page shows the studio'),),
                   acceptance=(AcceptanceCriterion('A26', 'R1', 'copy quality'),))

# The model's draft, as production's: the image addresses come from a helper at run time, the header logo is a relative
# path, the page carries the date 2026-12-14 in its inline JSON, and an h3 comes before the h1 (gate-G3 heading order).
PAGES = '''"""Pages of the studio site."""
import json

PAGE_I18N = {"updated": "2026-12-14", "phone": "04-855-0148", "hours": "א׳–ה׳ 06:30–21:30"}


def img(n):
    return f'148ai-asset://image/{n}'


def render_home():
    return ('<header><img src="assets/148ai-image-8.webp" alt="הלוגו של נשימה"></header>'
            '<section class="hero"><h3>תנועה קטנה, שינוי גדול</h3>'
            f'<img src="{img(1)}" alt="חלל הסטודיו באור יום"><h1>נשימה</h1></section>'
            f'<section class="gallery"><img src="{img(2)}" alt="שיעור מט בסטודיו"></section>'
            f'<p class="hours">{PAGE_I18N["hours"]}</p>'
            '<script id="i18n" type="application/json">' + json.dumps(PAGE_I18N, ensure_ascii=False) + '</script>')
'''

# The model's tests. A26 reads any d-dd-dddd run as a phone, so the ISO date fails it (production's first failure).
TESTS = '''import os
import re

import pages

ALLOWED_PHONES = ('04-855-0148', '052-855-0148')


def test_a26_copy_quality():
    html = pages.render_home()
    for found in re.findall(r'\\b0?\\d{1,4}-\\d{2,3}-\\d{2,4}\\b', html):
        assert found in ALLOWED_PHONES, found


def test_a24_images_are_served():
    html = pages.render_home()
    for src in re.findall(r'<img[^>]*\\bsrc="([^"]+)"', html):
        assert os.path.isfile(src), src


def test_a27_hours_shown():
    html = pages.render_home()
    assert '06:30–21:30' in html, re.search(r'class="hours">([^<]*)', html).group(1)


def test_a13_heading_order():
    html = pages.render_home()
    assert html.index('<h1') < html.index('<h3'), 'an h3 comes before the h1'
'''

NOTES = {'NO_PROGRESS', 'REPAIR_REGRESSION', 'TEST_EDIT_REVERTED', 'TEST_EDIT_REFUSED', 'REPAIR_PLAN_WEAKENED',
         'ALSO_FAILING'}
# Production's repairs: "escape the hyphens" in the inline JSON (the date at run time stays the same), and each one
# slipped on the hours line (a new failure: discarded). Round 4 repeats round 1 (production: no_progress_repository_cycle).
DATE_VARIANTS = ['"2026\\u002d12\\u002d14"', '"2026\\x2d12\\x2d14"', '"2026\\N{HYPHEN-MINUS}12\\N{HYPHEN-MINUS}14"',
                 '"2026\\u002d12\\u002d14"', '"2026" "-12-14"', '"2026-" "12-14"']
HOURS_VARIANTS = ['06:30-21:30', '06.30–21.30', '0630–2130', '06:30-21:30', '06:30 עד 21:30', '6:30–21:30']


def webp(color) -> bytes:
    out = io.BytesIO()
    Image.new('RGB', (8, 6), color).save(out, 'WEBP', lossless=True)
    return out.getvalue()


def images():
    rows = [(1, 'cap-hero', 'hero', 'חלל הסטודיו באור יום', (200, 190, 160)),
            (2, 'cap-gallery', 'gallery', 'שיעור מט בסטודיו', (150, 170, 140)),
            (8, 'cap-logo', 'logo/icon', 'הלוגו של נשימה', (60, 60, 60))]
    out = []
    for index, req, purpose, alt, color in rows:
        data = webp(color)
        out.append(G.GeneratedImage(index, req, purpose, 'image/webp', 8, 6, hashlib.sha256(data).hexdigest(), alt,
                                    data))
    return out


class LocalSandbox:
    """The sandbox's verify step on this machine: the repository written to disk (image files decoded, as the runner
    does) and the generated app's own tests run. One failure per failing test, its id from the test's name."""

    def __init__(self):
        self.runs = 0

    def execute(self, *, repository, spec):
        self.runs += 1
        with tempfile.TemporaryDirectory() as root:
            materialize(Path(root), repository)
            env = {'PATH': os.environ.get('PATH', ''), 'PYTHONHASHSEED': '0', 'PYTHONPATH': root, 'COLUMNS': '400',
                   'PYTHONDONTWRITEBYTECODE': '1'}
            run = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-rf', '-p', 'no:cacheprovider', '-o',
                                  'addopts=', 'tests'], cwd=root, env=env, capture_output=True, text=True, timeout=120)
        failures = []
        for line in run.stdout.splitlines():
            m = re.match(r'FAILED tests/test_app\.py::test_a(\d+)\w* - (.*)$', line)
            if m:
                failures.append(AcceptanceFailure(f'A{m.group(1)}', line[len('FAILED '):]))
        if run.returncode not in (0, 1) or (run.returncode == 1 and not failures):
            raise AssertionError(f'the local test run did not finish: {run.returncode}\n{run.stdout}\n{run.stderr}')
        return ExecutionReport(not failures, tuple(failures), run.stdout[-2000:], tests_executed=4)


class Architect:
    def create_spec(self, prompt):
        return SPEC


class Generator:
    def generate(self, spec):
        return (FilePatch('pages.py', PAGES), FilePatch('tests/test_app.py', TESTS))


class ScriptedRepairer:
    """The repair model, scripted from production: it works on the FIRST failure it is given. On A26 it escapes the
    date's hyphens (and slips on the hours line); on the heading order it moves the h1 first. `stubborn`: it repairs
    A26 whatever it is given (the stop-early case)."""

    def __init__(self, stubborn: bool = False):
        self.stubborn, self.calls, self.firsts = stubborn, 0, []

    def repair(self, *, spec, repo_summary, failures):
        self.calls += 1
        first = next(f for f in failures if f.get('acceptance_id') not in NOTES)
        self.firsts.append(first['acceptance_id'])
        page = repo_summary['_repository']['pages.py']
        if first['acceptance_id'] == 'A13' and not self.stubborn:
            page = page.replace('<h3>תנועה קטנה, שינוי גדול</h3>', '').replace(
                '<h1>נשימה</h1></section>', '<h1>נשימה</h1><h3>תנועה קטנה, שינוי גדול</h3></section>')
        else:
            k = (self.calls - 1) % len(DATE_VARIANTS)
            page = page.replace('"2026-12-14"', DATE_VARIANTS[k]).replace('א׳–ה׳ 06:30–21:30',
                                                                          'א׳–ה׳ ' + HOURS_VARIANTS[k])
        return (FilePatch('pages.py', page),)


def scripted_build(*, rescue: bool, stubborn: bool = False, account: str = OWNER, hook=None):
    """The engine as the worker builds it for this route, with the scripted model. `rescue`: OMNI_BUILD_RESCUE=owner
    (else 'off'), installed by the worker's own install_build_rescue for `account` (main has no such function: off)."""
    sandbox, repairer = LocalSandbox(), ScriptedRepairer(stubborn)
    engine = AutonomousProductEngine(architect=Architect(), generator=Generator(), repairer=repairer, executor=sandbox,
                                     max_repair_rounds=6, repair_ceiling=6)
    engine.no_progress_retries = 1
    if hook is not None:
        engine.checkpoint_hook = hook
    imgs = images()
    engine.repository_transform = G._Transform(None, imgs)
    engine.executor = G.GeneratedImagesExecutor(engine.executor, imgs, frozenset({'cap-hero'}))
    asset_markers.install(engine)
    with mock.patch.dict(os.environ, {'OMNI_ROUND_PREFLIGHT': '0', 'OMNI_BUILD_RESCUE': 'owner' if rescue else 'off'}):
        from omni_prod import worker_tasks
        install = getattr(worker_tasks, 'install_build_rescue', None)
        if install is not None:
            install(engine, {'user_id': account})
        elif rescue:
            raise AssertionError('this checkout has no install_build_rescue')
        result = engine.build(BRIEF)
    return engine, result, repairer


def outcome(engine, result) -> dict:
    """What a build leaves, without bytes or temp paths: the flag-off comparison with main."""
    def ids(fs):
        return sorted({f.acceptance_id for f in fs})
    return {'status': result.status, 'stop_reason': result.stop_reason, 'repair_rounds': result.repair_rounds,
            'final_failures': ids(result.report.failures),
            'rounds': {str(i): ids(fs) for i, fs in sorted(engine.round_failures.items())},
            'trace': [{k: v for k, v in t.items() if k in ('round', 'failing', 'changed', 'discarded', 'stopped')}
                      for t in engine.trace],
            'pages_sha256': hashlib.sha256(result.repository['pages.py'].encode()).hexdigest()}


class FlagIsStrict(unittest.TestCase):
    def test_off_is_the_default_and_owner_is_his_account_only(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('OMNI_BUILD_RESCUE', None)
            self.assertFalse(pricing.build_rescue(OWNER))
        with mock.patch.dict(os.environ, {'OMNI_BUILD_RESCUE': 'owner'}):
            self.assertTrue(pricing.build_rescue(OWNER))
            self.assertFalse(pricing.build_rescue('usr_someone_else'))
            self.assertFalse(pricing.build_rescue(None))
        with mock.patch.dict(os.environ, {'OMNI_BUILD_RESCUE': 'off'}):
            self.assertFalse(pricing.build_rescue(OWNER))

    def test_an_unknown_value_raises(self):
        for raw in ('on', '1', 'true', 'all', 'Owner'):
            with mock.patch.dict(os.environ, {'OMNI_BUILD_RESCUE': raw}), self.assertRaises(ValueError):
                pricing.build_rescue(OWNER)


class ProductionReplayFlagOff(unittest.TestCase):
    """Flag off: production's failure, as it happened, and byte-identical to main (fixture from main 618c0b8c)."""

    @classmethod
    def setUpClass(cls):
        cls.engine, cls.result, cls.repairer = scripted_build(rescue=False)

    def test_production_failure_reproduced(self):
        r0 = self.engine.round_failures[0]
        ids = {f.acceptance_id for f in r0}
        self.assertTrue({'A26', 'A24', 'A13', 'generated-image', 'asset-marker'} <= ids, ids)
        messages = [f.message for f in r0 if f.acceptance_id == 'generated-image']
        self.assertEqual([m.split('.')[0] for m in messages],
                         [m.split('.')[0] for m in EVIDENCE['round0_generated_image']])
        served = next(f.message for f in r0 if f.acceptance_id == 'A24')
        self.assertIn('148ai-asset://image/1', served)               # the raw address was served, as visual QA saw
        self.assertEqual(self.result.status, 'failed')
        self.assertEqual(self.result.repair_rounds, EVIDENCE['repair_rounds'])
        self.assertEqual(self.result.stop_reason, EVIDENCE['stop_reason'])
        self.assertEqual(set(self.repairer.firsts), {'A26'})          # every round repaired the same first failure

    def test_identical_to_main(self):
        main = json.loads((FIXTURES / 'build_rescue_flag_off_main_618c0b8c.json').read_text(encoding='utf-8'))
        self.assertEqual(outcome(self.engine, self.result), main)
        self.assertFalse(hasattr(self.engine, 'repair_strategy_events'))


class RescueOn(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine, cls.result, cls.repairer = scripted_build(rescue=True)

    def test_images_reach_the_page_in_round_0(self):
        ids = {f.acceptance_id for f in self.engine.round_failures[0]}
        self.assertFalse(ids & {'A24', 'generated-image', 'asset-marker'}, ids)
        page = self.result.repository['pages.py']
        self.assertIn("f'assets/148ai-image-{n}.webp'", page)
        self.assertNotIn('148ai-asset://', page)
        self.assertIn('<img src="assets/148ai-image-8.webp"', page)   # a given file path is never rewritten
        fixes = self.engine.build_rescue['images']['fixes']
        self.assertEqual(fixes, [{'file': 'pages.py', 'fix': 'runtime_marker_resolved', 'count': 1}])
        self.assertEqual(self.engine.build_rescue['images']['images'], 3)

    def test_the_repair_changes_target_and_fixes_the_other_gate(self):
        self.assertEqual(self.repairer.firsts[:3], ['A26', 'A26', 'A13'])
        events = self.engine.repair_strategy_events
        self.assertEqual(events[0]['event'], 'switched')
        self.assertEqual((events[0]['round'], events[0]['resisted']), (3, 'A26'))
        final = {f.acceptance_id for f in self.result.report.failures}
        self.assertEqual(final, {'A26'})                              # the heading order is fixed; the wrong test stays
        self.assertEqual(self.result.status, 'failed')


class StopsEarly(unittest.TestCase):
    """A repairer that never leaves the resisted failure: the loop stops two rounds after the switch."""

    def test_on_stops_after_four_rounds_on_its_best_version(self):
        engine, result, repairer = scripted_build(rescue=True, stubborn=True)
        self.assertEqual(result.repair_rounds, 4)
        self.assertEqual(result.stop_reason, 'no_progress_same_failure')
        self.assertEqual([e['event'] for e in engine.repair_strategy_events], ['switched', 'stopped'])
        self.assertIn('made no version better', engine.trace[-1]['stopped'])
        self.assertIn('"2026-12-14"', result.repository['pages.py'])   # the best version: round 0's page

    def test_off_pays_all_six_rounds(self):
        engine, result, _ = scripted_build(rescue=False, stubborn=True)
        self.assertEqual(result.repair_rounds, 6)


class CheckpointCarriesTheStrategy(unittest.TestCase):
    """A build that resumes after a lost worker continues the strategy (S4.2): its state is in the loop's notes, as
    JSON; with the flag off the notes are as before."""

    def notes(self, rescue):
        seen = []
        scripted_build(rescue=rescue, stubborn=True, hook=lambda stage, payload: seen.append(
            json.loads(json.dumps(payload['loop']['notes'])) if stage == 'round' else None))
        return [n for n in seen if n is not None]

    def test_on(self):
        last = self.notes(True)[-1]
        self.assertEqual((last['strategy']['switched'], last['strategy']['idle']), (3, 1))

    def test_off(self):
        self.assertTrue(all('strategy' not in n for n in self.notes(False)))


class NonOwnerUnchanged(unittest.TestCase):
    def test_another_account_with_the_flag_on_builds_exactly_as_main(self):
        engine, result, _ = scripted_build(rescue=True, account='usr_customer')
        main = json.loads((FIXTURES / 'build_rescue_flag_off_main_618c0b8c.json').read_text(encoding='utf-8'))
        self.assertEqual(outcome(engine, result), main)
        self.assertNotIn('repair_strategy', vars(engine))
        from omni_prod.worker_tasks import build_rescue_evidence
        self.assertIsNone(build_rescue_evidence(engine))

    def test_the_owner_gets_the_evidence(self):
        engine, _, _ = scripted_build(rescue=True, stubborn=True)
        from omni_prod.worker_tasks import build_rescue_evidence
        ev = build_rescue_evidence(engine)
        self.assertEqual((ev['flag'], ev['images']['images']), ('owner', 3))
        self.assertEqual([e['event'] for e in ev['repair_strategy']], ['switched', 'stopped'])
        json.dumps(ev)                                                # JSON only: it goes into evidence_json


class ResolveRules(unittest.TestCase):
    def setUp(self):
        self.imgs = images()

    def test_template_forms(self):
        repo = {'app.js': 'const img = (n) => `148ai-asset://image/${n}`;',
                'srv.py': "SRC = '148ai-asset://image/%d' % 3\nB = '148ai-asset://image/{}'.format(2)\n",
                'tests/test_x.py': "assert '148ai-asset://image/{n}'"}
        out, rows = G.resolve_runtime_markers(repo, self.imgs)
        self.assertEqual(out['app.js'], 'const img = (n) => `assets/148ai-image-${n}.webp`;')
        self.assertIn("'assets/148ai-image-%d.webp' % 3", out['srv.py'])
        self.assertIn("'assets/148ai-image-{}.webp'.format(2)", out['srv.py'])
        self.assertEqual(out['tests/test_x.py'], repo['tests/test_x.py'])     # a test file is not served
        self.assertEqual({r['file'] for r in rows}, {'app.js', 'srv.py'})

    def test_glued_address_is_not_rewritten_and_the_gate_still_fails(self):
        repo = {'pages.py': "def img(n):\n    return '148ai-asset://image/' + str(n)\n"}
        out, rows = G.resolve_runtime_markers(repo, self.imgs)
        self.assertEqual(out, repo)
        self.assertEqual(rows, [])
        self.assertTrue(asset_markers.unresolved(out))

    def test_mixed_file_types_are_recorded_not_guessed(self):
        jpeg = io.BytesIO()
        Image.new('RGB', (8, 6), (1, 2, 3)).save(jpeg, 'JPEG')
        imgs = self.imgs + [G.GeneratedImage(9, 'cap-p', 'product', 'image/jpeg', 8, 6, 'x', 'מוצר', jpeg.getvalue())]
        repo = {'pages.py': "def img(n):\n    return f'148ai-asset://image/{n}'\n"}
        out, rows = G.resolve_runtime_markers(repo, imgs)
        self.assertEqual(out, repo)
        self.assertEqual(rows[0]['fix'], 'runtime_marker_not_resolved')

    def test_wrong_extension_points_at_the_real_file_and_a_url_is_never_touched(self):
        repo = {'index.html': '<img src="assets/148ai-image-8.png" alt="l"><img src="https://cdn.example/a.png" alt="x">',
                'static/site.css': '.h{background:url(../assets/148ai-image-1.jpg)}'}
        out, rows = G.resolve_runtime_markers(repo, self.imgs)
        self.assertEqual(out['index.html'],
                         '<img src="assets/148ai-image-8.webp" alt="l"><img src="https://cdn.example/a.png" alt="x">')
        self.assertEqual(out['static/site.css'], '.h{background:url(../assets/148ai-image-1.webp)}')
        self.assertEqual(len(rows), 2)

    def test_a_tag_helper_names_the_image_and_its_alt_is_read(self):
        hero = self.imgs[0]
        good = {'pages.py': "def pic(n, alt):\n    return f'<img src=\"assets/148ai-image-{n}.webp\" alt=\"{alt}\">'\n"
                            "HTML = pic(1, 'חלל')\n"}
        self.assertEqual(G.rescued_placement(good, hero, G.runtime_helpers(good)), 'ok')
        self.assertEqual(G.placement(good, hero), 'missing')                    # flag off: as before
        no_alt = {'pages.py': "def pic(n):\n    return f'<img src=\"assets/148ai-image-{n}.webp\" alt=\"\">'\n"
                              "HTML = pic(1)\n"}
        self.assertEqual(G.rescued_placement(no_alt, hero, G.runtime_helpers(no_alt)), 'no_alt')
        other = {'pages.py': "def pic(n):\n    return f'<img src=\"assets/148ai-image-{n}.webp\" alt=\"a\">'\n"
                             "HTML = pic(2)\n"}
        self.assertEqual(G.rescued_placement(other, hero, G.runtime_helpers(other)), 'missing')


class CustomerText(unittest.TestCase):
    EVIDENCE = {'gates': {'verification': {'failures': [
        {'acceptance_id': 'A26', 'message': EVIDENCE['first_failure_every_round']},
        {'acceptance_id': 'generated-image', 'message': EVIDENCE['round0_generated_image'][0]},
        {'acceptance_id': 'gate-G3-a11y_heading_order', 'message': 'h3 before h1'}]}},
        'build_rescue': {'flag': 'owner', 'images': {'images': 17, 'fixes': []}}}

    def announce(self, account, flag):
        class Conversation:
            def __init__(self):
                self.messages = []

            def add_message(self, **kw):
                self.messages.append(kw)

        witness = build_announcement.FailureWitness(mock.Mock())
        witness.failed = {'error_code': 'verification_failed', 'evidence_json': self.EVIDENCE}
        conv = Conversation()
        with mock.patch.dict(os.environ, {'OMNI_BUILD_RESCUE': flag}):
            build_announcement.announce_if_failed(witness, conversation=conv, build_id='bld_x',
                                                  request={'public_project_id': 'p', 'user_id': account, 'lang': 'he'})
        return conv.messages[0]['content']

    def test_owner_reads_what_was_built_and_how_many_checks_failed(self):
        text = self.announce(OWNER, 'owner')
        self.assertTrue(text.startswith('האתר נבנה, אבל לא מסרנו אותו: 3 בדיקות שלנו לא עברו. התמונות לאתר הוכנו (17).'),
                        text)
        self.assertNotIn(EVIDENCE['customer_text'], text)
        self.assertIn('תמונה שהכנו לאתר לא מופיעה בעמוד', text)

    def test_off_and_other_accounts_keep_the_old_sentence(self):
        old = build_announcement.TEXT['he']['failed']
        self.assertTrue(self.announce(OWNER, 'off').startswith(old))
        self.assertTrue(self.announce('usr_customer', 'owner').startswith(old))
        self.assertEqual(self.announce(OWNER, 'off'), self.announce('usr_customer', 'owner'))

    def test_invalid_flag_keeps_the_announcement(self):
        with self.assertLogs('omni_prod.build_announcement', 'ERROR') as logs:
            text = self.announce(OWNER, 'yes')
        self.assertTrue(text.startswith(build_announcement.TEXT['he']['failed']))
        self.assertTrue(any('BUILD_RESCUE_FLAG_INVALID' in line for line in logs.output))


if __name__ == '__main__':
    unittest.main()
