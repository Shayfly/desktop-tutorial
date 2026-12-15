"""OMNI_BUILD_RESCUE=owner: the owner's build bld_590d9bc2 (2026-12-14), replayed on the real path.

What production did (tests/fixtures/build_rescue_bld_590d9bc2.json, from the build's evidence as the task brief records
it): 17 images were generated and verified, but the model wrote every image address in a helper of pages.py,
f'148ai-asset://image/{n}'. The transform replaces only a LITERAL marker, so the page served the raw address (404), the
static check said "Generated image 1 (hero) is not on the page", and the six repair rounds all repaired the same first
failure -- a generated test that read the date 2026-12-14 as a phone number -- and were discarded or cycled.

Real here: GeneratedImage, generated_images._Transform and GeneratedImagesExecutor, asset_markers' gate, three real
gates (G3, G10, G5, skill_units.gate), the AutonomousProductEngine repair loop with production's settings (6 rounds, one
second chance), pricing.build_rescue, build_announcement. The generated app's own tests RUN (pytest in a subprocess on the
materialised repository, as the sandbox does). The A26 test uses production's regex, verbatim (`\\+?\\d[\\d-]{8,}\\d`).
Round 0 fails exactly production's set (A26, asset-marker, gate-G10-copy_placeholder, gate-G3-a11y_heading_order,
gate-G5-rights_image_source, generated-image).

RECONSTRUCTED, not production's (the round-0 snapshot was not read; no production read by order): the page text and the
three gate defects (chosen to trip the same real gates), the test file around A26, the A27 test, and the repair model
(scripted: it escapes the date's hyphens every round, as production's notes say, and fixes a gate's defect when that is
its first failure or, after the strategy switch, when it is told). What this proves: the rescue's mechanism on the real
gates and loop. It does not prove what production's model would write.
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
from omni_prod.skill_units import gate as skill_gate

FIXTURES = Path(__file__).resolve().parent / 'fixtures'
EVIDENCE = json.loads((FIXTURES / 'build_rescue_bld_590d9bc2.json').read_text(encoding='utf-8'))
BRIEF = (FIXTURES / 'pilates_brief_owner_2026-12-14.txt').read_text(encoding='utf-8')
OWNER = pricing.OWNER_ACCOUNT_ID

SPEC = ProductSpec(title='נשימה', summary='Pilates studio site', stack=('python',),
                   requirements=(Requirement('R1', 'the home page shows the studio'),),
                   acceptance=(AcceptanceCriterion('A26', 'R1', 'copy quality'),
                               AcceptanceCriterion('A27', 'R1', 'hours shown')))

# The model's draft. RECONSTRUCTED (the round-0 snapshot was not read): what production's evidence records is kept --
# the image addresses come from a helper at run time (f'148ai-asset://image/{n}'), the header logo is a relative path, the
# page carries the date 2026-12-14 in its inline JSON -- and the defects behind production's three gate failures, whose
# details the evidence does not keep, are chosen to trip the same REAL gates: an h3 before the h1 (G3 heading order), a
# template field left in the text (G10 placeholder) and a photo hotlinked from Unsplash (G5 image source).
PAGES = '''\"\"\"Pages of the studio site.\"\"\"
import json

PAGE_I18N = {"updated": "2026-12-14", "phone": "04-855-0148", "hours": "א׳–ה׳ 06:30–21:30"}


def img(n):
    return f'148ai-asset://image/{n}'


def render_home():
    return ('<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8"><title>נשימה</title></head><body>'
            '<header><img src="assets/148ai-image-8.webp" alt="הלוגו של נשימה"></header>'
            '<main><section class="hero"><h3>תנועה קטנה, שינוי גדול</h3>'
            f'<img src="{img(1)}" alt="חלל הסטודיו באור יום"><h1>נשימה</h1></section>'
            f'<section class="gallery"><img src="{img(2)}" alt="שיעור מט בסטודיו">'
            '<img src="https://images.unsplash.com/photo-1518611012118-696072aa579a?w=800" alt="מזרן פילאטיס"></section>'
            '<p class="note">{welcome_note}</p>'
            f'<p class="hours">{PAGE_I18N["hours"]}</p></main>'
            '<script id="i18n" type="application/json">' + json.dumps(PAGE_I18N, ensure_ascii=False) + '</script>'
            '</body></html>')
'''

# The model's tests. A26 is RECONSTRUCTED around production's regex, verbatim (the fixture's a26_test.production_regex):
# it reads the ISO date 2026-12-14 as a phone (production's first failure, every round). A27 is reconstructed too: it
# passes in round 0, as production's round 0 had no such failure, and catches the hours line the scripted repair breaks
# (production's discarded rounds; their new failures are not in the evidence).
TESTS = '''import re

import pages

ALLOWED_PHONES = ('04-855-0148', '052-855-0148')
PHONE_PATTERN = r'\\+?\\d[\\d-]{8,}\\d'


def test_a26_copy_quality():
    html = pages.render_home()
    for found in re.findall(PHONE_PATTERN, html):
        assert found in ALLOWED_PHONES, found


def test_a27_hours_shown():
    html = pages.render_home()
    assert '06:30–21:30' in html, re.search(r'class="hours">([^<]*)', html).group(1)
'''

REAL_GATES = ('G3', 'G10', 'G5')           # the three gates production's round 0 failed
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
    date's hyphens (and slips on the hours line), as production's notes say. Reconstructed: on a gate failure it fixes
    that gate's defect (FIXES), and after the strategy switch (the NO_PROGRESS note) it fixes every other failure it is
    given, as the note tells it. `stubborn`: it repairs A26 whatever it is given (the stop-early case)."""

    FIXES = {'gate-G3-a11y_heading_order': (('<h3>תנועה קטנה, שינוי גדול</h3>', ''),
                                            ('<h1>נשימה</h1></section>', '<h1>נשימה</h1><h2>תנועה קטנה, שינוי גדול</h2></section>')),
             'gate-G10-copy_placeholder': (("            '<p class=\"note\">{welcome_note}</p>'\n", ''),),
             'gate-G5-rights_image_source': (('<img src="https://images.unsplash.com/photo-1518611012118-696072aa579a'
                                              '?w=800" alt="מזרן פילאטיס">', ''),)}

    def __init__(self, stubborn: bool = False):
        self.stubborn, self.calls, self.firsts = stubborn, 0, []

    def repair(self, *, spec, repo_summary, failures):
        self.calls += 1
        first = next(f for f in failures if f.get('acceptance_id') not in NOTES)
        self.firsts.append(first['acceptance_id'])
        page = repo_summary['_repository']['pages.py']
        told = {f.get('acceptance_id') for f in failures}
        # after the switch (the NO_PROGRESS note) the repair works through the OTHER failures it is given, as told
        todo = (told & set(self.FIXES)) if 'NO_PROGRESS' in told else {first['acceptance_id']} & set(self.FIXES)
        if todo and not self.stubborn:
            for check in sorted(todo):
                for old, new in self.FIXES[check]:
                    page = page.replace(old, new)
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
    env = {'OMNI_ROUND_PREFLIGHT': '0', 'OMNI_BUILD_RESCUE': 'owner' if rescue else 'off',
           **{f'OMNI_GATE_{g}': 'block' for g in REAL_GATES}}
    with mock.patch.dict(os.environ, env):
        for g in REAL_GATES:                    # the real gates, in the worker's order (skill_units.gate.WORKER_GATES)
            skill_gate.install(engine, g)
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
    """Flag off: production's failure as reconstructed in this module (see its docstring), and byte-identical to main (fixture from main 618c0b8c)."""

    @classmethod
    def setUpClass(cls):
        cls.engine, cls.result, cls.repairer = scripted_build(rescue=False)

    def test_production_failure_reproduced(self):
        r0 = self.engine.round_failures[0]
        ids = {f.acceptance_id for f in r0}
        # production's round-0 failing set (the fixture's round0_failing), exactly: the A26 test is production's regex
        # verbatim, the three gate defects are reconstructed to trip the real gates (see PAGES)
        self.assertEqual(ids, set(EVIDENCE['round0_failing']), ids)
        messages = [f.message for f in r0 if f.acceptance_id == 'generated-image']
        self.assertEqual([m.split('.')[0] for m in messages],
                         [m.split('.')[0] for m in EVIDENCE['round0_generated_image']])
        served = next(f.message for f in r0 if f.acceptance_id == 'asset-marker')
        self.assertIn('148ai-asset://image/', served)                # the raw address was served, as visual QA saw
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

    def test_every_served_image_src_is_a_file_of_the_repository(self):
        """SF2 of the second review of #755 (the check the replay's A24 made, restored): render the rescued page and
        require that each <img src> names a file the repository holds."""
        ns: dict = {}
        exec(compile(self.result.repository['pages.py'], 'pages.py', 'exec'), ns)
        html = ns['render_home']()
        srcs = re.findall(r'<img[^>]*\bsrc="([^"]+)"', html)
        self.assertGreaterEqual(len(srcs), 3, html)
        for src in srcs:
            self.assertIn(src, self.result.repository, src)

    def test_the_repair_changes_target_and_fixes_the_other_gate(self):
        self.assertEqual(self.repairer.firsts[:3], ['A26', 'A26', 'gate-G3-a11y_heading_order'])
        events = self.engine.repair_strategy_events
        self.assertEqual(events[0]['event'], 'switched')
        self.assertEqual((events[0]['round'], events[0]['resisted']), (3, 'A26'))
        final = {f.acceptance_id for f in self.result.report.failures}
        self.assertEqual(final, {'A26'})                              # the three gate defects are fixed; the wrong test stays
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

    def test_a_tag_helper_is_not_credited(self):
        """Round 5 of #755: a helper that returns the whole <img> tag has no structural check, so it is not credited: it
        behaves as with the flag off (placement missing, the gate fails loudly)."""
        hero = self.imgs[0]
        for src in ("def pic(n, alt):\n    return f'<img src=\"assets/148ai-image-{n}.webp\" alt=\"{alt}\">'\nHTML = pic(1, 'x')\n",
                    "def pic(n):\n    return f'<img src=\"assets/148ai-image-{n}.webp\" alt=\"a\">'\nHTML = pic(1)\n"):
            good = {'pages.py': src}
            self.assertEqual(G.runtime_helpers(good), {})
            self.assertEqual(G.rescued_placement(good, hero, G.runtime_helpers(good)), 'missing')
            self.assertEqual(G.placement(good, hero), 'missing')


class OnlyFormattedTemplates(unittest.TestCase):
    """F2 of the review of #755 (its marker_probe.py): a helper whose string never formats the image number, or formats it
    into something other than the image path, is NOT rewritten; its marker stays, and the asset-marker gate and the
    placement check fail as they do on main. Each case renders a hero <img> through the helper."""

    def setUp(self):
        self.imgs = images()

    def still_fails(self, helper: str):
        repo = {'pages.py': helper + "\n\ndef render():\n    return f'<img src=\"{img(1)}\" alt=\"hero\">'\n"}
        out, rows = G.resolve_runtime_markers(repo, self.imgs)
        self.assertEqual(out, repo)                                       # nothing rewritten
        self.assertTrue(asset_markers.unresolved(out), 'the asset-marker gate must still fail')
        state = G.rescued_placement(out, self.imgs[0], G.runtime_helpers(out))
        self.assertNotEqual(state, 'ok')
        self.assertEqual({r['fix'] for r in rows}, {'runtime_marker_not_resolved'}, rows)
        return rows

    def test_m2_braces_without_the_f_prefix(self):
        self.still_fails("def img(n):\n    return '148ai-asset://image/{n}'")

    def test_m3_percent_s_with_a_slug(self):
        self.still_fails("def img(slug):\n    return '148ai-asset://image/%s' % slug")

    def test_m4_a_path_after_the_number(self):
        self.still_fails("def img(n):\n    return f'148ai-asset://image/{n}/../../../secret'")

    def test_percent_d_with_no_percent_operator(self):
        self.still_fails("def img(n):\n    return '148ai-asset://image/%d'")

    def test_a_scheme_before_the_marker(self):
        self.still_fails("def img(n):\n    return f'https://cdn.example/148ai-asset://image/{n}'")

    def test_a_template_literal_is_needed_for_dollar_braces(self):
        repo = {'app.js': "const img = (n) => '148ai-asset://image/${n}';"}
        out, rows = G.resolve_runtime_markers(repo, self.imgs)
        self.assertEqual(out, repo)
        self.assertTrue(asset_markers.unresolved(out))

    def test_a_helper_written_with_the_file_path_must_format_it(self):
        repo = {'pages.py': "def img(n):\n    return 'assets/148ai-image-{n}.webp'\n\n"
                            "def render():\n    return f'<img src=\"{img(1)}\" alt=\"hero\">'\n"}
        self.assertEqual(G.runtime_helpers(repo), {})
        self.assertEqual(G.rescued_placement(repo, self.imgs[0], G.runtime_helpers(repo)), 'missing')

    def test_a_path_helper_returns_the_path_and_nothing_else(self):
        repo = {'pages.py': "def img(n):\n    return f'see assets/148ai-image-{n}.webp'\n\n"
                            "def render():\n    return f'<img src=\"{img(1)}\" alt=\"hero\">'\n"}
        self.assertEqual(G.runtime_helpers(repo), {})

    def test_the_genuine_forms_are_still_resolved(self):
        for helper in ("def img(n):\n    return f'148ai-asset://image/{n}'",
                       "def img(n):\n    return '148ai-asset://image/%d' % n",
                       "def img(n):\n    return '148ai-asset://image/{}'.format(n)"):
            repo = {'pages.py': helper + "\n\ndef render():\n    return f'<img src=\"{img(1)}\" alt=\"hero\">'\n"}
            out, rows = G.resolve_runtime_markers(repo, self.imgs)
            self.assertFalse(asset_markers.unresolved(out), helper)
            self.assertEqual(G.rescued_placement(out, self.imgs[0], G.runtime_helpers(out)), 'ok', helper)
            self.assertEqual(rows[0]['fix'], 'runtime_marker_resolved')

    def helper_is_not_the_image(self, helper: str):
        repo = {'pages.py': helper + "\n\ndef render():\n    return f'<img src=\"{img(1)}\" alt=\"hero\">'\n"}
        out, rows = G.resolve_runtime_markers(repo, self.imgs)
        self.assertEqual(G.runtime_helpers(out), {}, out['pages.py'])
        self.assertNotEqual(G.rescued_placement(out, self.imgs[0], G.runtime_helpers(out)), 'ok')

    def test_r1_a_helper_that_returns_more_than_the_path(self):
        self.helper_is_not_the_image("def img(n):\n    return f'148ai-asset://image/{n}' + '.png'")

    def test_s5_a_helper_that_appends_a_path(self):
        self.helper_is_not_the_image("def img(n):\n    return f'148ai-asset://image/{n}' + '/../x'")

    def test_s1_a_space_after_the_number_in_a_tag_helper(self):
        helper = ("def tag(n):\n    return f'<img src=\"148ai-asset://image/{n} /../../secret\" alt=\"hero\">'")
        repo = {'pages.py': helper + "\n\ndef render():\n    return tag(1)\n"}
        out, rows = G.resolve_runtime_markers(repo, self.imgs)
        self.assertEqual(out, repo)
        self.assertNotIn('..', ''.join(r.get('to', '') for r in rows))
        self.assertTrue(asset_markers.unresolved(out))
        self.assertNotEqual(G.rescued_placement(out, self.imgs[0], G.runtime_helpers(out)), 'ok')

    def test_a_helper_that_returns_a_conditional_value_is_not_the_path(self):
        self.helper_is_not_the_image("def img(n):\n    return f'148ai-asset://image/{n}' if n else ''")


class AReturnThatContinuesOnTheNextLine(unittest.TestCase):
    """SF-A of the third review of #755 (its ret_probe.py B1-B8 and ret_js.py J1-J2): a helper whose return value goes on
    after the literal -- on the next line, inside parentheses or after a JS newline -- is not the image. Python is decided
    by its parse tree, JS by what follows the literal; the genuine forms, black-style wrapping included, stay accepted."""

    RENDER_PY = "\n\ndef render():\n    return f'<img src=\"{img(1)}\" alt=\"hero\">'\n"
    RENDER_JS = "\ndocument.body.innerHTML = `<img src=\"${img(1)}\" alt=\"hero\">`;\n"

    def setUp(self):
        self.imgs = images()

    def helpers(self, path: str, source: str):
        out, _ = G.resolve_runtime_markers({path: source}, self.imgs)
        return G.runtime_helpers(out), G.rescued_placement(out, self.imgs[0], G.runtime_helpers(out)), out

    def refused(self, source: str, path: str = 'pages.py'):
        tail = self.RENDER_PY if path.endswith('.py') else self.RENDER_JS
        found, state, _ = self.helpers(path, source + tail)
        self.assertNotIn('img', found, source)      # the helper the page calls; another name may be a real helper
        self.assertNotEqual(state, 'ok', source)

    def accepted(self, source: str, path: str = 'pages.py'):
        tail = self.RENDER_PY if path.endswith('.py') else self.RENDER_JS
        found, state, out = self.helpers(path, source + tail)
        self.assertEqual(found, {'img': {'kind': 'src', 'alt': False}}, source)
        self.assertEqual(state, 'ok', source)
        self.assertFalse(asset_markers.unresolved(out))

    def test_b1_to_b8_python(self):
        for src in (
                "def img(n):\n    return (f'148ai-asset://image/{n}'\n            + '.png')",                    # B1
                "def img(n):\n    return (f'148ai-asset://image/{n}'\n            + '/../x')",                   # B2
                "def img(n):\n    return (f'148ai-asset://image/{n}'\n            if n > 5 else 'https://evil.example/x.png')",   # B3
                "def img(n):\n    return (f'148ai-asset://image/{n}'  # path\n            + '.png')",              # B4
                "def img(n):\n    return f'148ai-asset://image/{n}', 1",                                          # B5
                "def img(n):\n    return (f'148ai-asset://image/{n}'\n            '.png')",                      # B6
                "def img(n):\n    return '148ai-asset://image/{}'.format(n) + '.png'",                           # B7
                "def img(n):\n    return '148ai-asset://image/%d' % n + '.png'"):                                 # B8
            with self.subTest(src=src):
                self.refused(src)

    def test_j1_j2_javascript_newline_continuations(self):
        for src in (
                "function img(n) {\n  return `148ai-asset://image/${n}`\n    + '.png';\n}",                      # J1
                "const img = (n) =>\n  `148ai-asset://image/${n}`\n  + '/../x';",                                # J2
                "function img(n) {\n  return (`148ai-asset://image/${n}`\n    ? '.png' : '');\n}",
                "function img(n) {\n  return `148ai-asset://image/${n}`\n    .concat('.png');\n}",
                "function img(n) {\n  return `148ai-asset://image/${n}` // path\n    + '.png';\n}",
                "function img(n) {\n  return (`148ai-asset://image/${n}`) + '.png';\n}"):
            with self.subTest(src=src):
                self.refused(src, 'static/app.js')

    def test_sf1_a_closing_parenthesis_then_an_operator_on_the_next_line_javascript(self):
        """Fourth review SF-1 (served_probe.py JP1-JP3): everything after the closing parenthesis is read."""
        for src in (
                "function img(n) {\n  return (\n    `148ai-asset://image/${n}`\n  ) + '.png';\n}",
                "function img(n) {\n  return (\n    `148ai-asset://image/${n}`\n  ).replace('.webp', '.png');\n}",
                "function img(n) {\n  return (\n    `148ai-asset://image/${n}`\n  )\n  + '.png';\n}",
                "const img = (n) => (\n  `148ai-asset://image/${n}`\n) + '.png';",
                "function img(n) {\n  return ((((`148ai-asset://image/${n}`))));\n}"):
            with self.subTest(src=src):
                self.refused(src, 'static/app.js')

    def test_sf2_another_functions_return_is_never_credited_to_the_helper(self):
        """Fourth review SF-2 (X1, X2, X9, JM1) and its N-1 list: only the helper NAMED by the call, whose whole body is one
        return of exactly the string, is the image; a lambda, async def, nested lambda, early return, try/finally, dead
        code, decorator, reassigned parameter or a second binding of the name is not."""
        L = "f'148ai-asset://image/{n}'"
        for name, src in {
                'X1 lambda in a list': f"def img(n):\n    return 'https://evil.example/x.png'\n\nPATHS = [lambda n: {L}]",
                'X2 async def': f"def img(n):\n    return 'https://evil.example/x.png'\n\nasync def other(n):\n    return {L}",
                'X9 nested lambda': f"def img(n):\n    fmt = lambda n: {L}\n    return fmt(n) + '.png'",
                'X4 early return': f"def img(n):\n    if n == 1:\n        return 'https://evil.example/x.png'\n    return {L}",
                'X5 try/finally': f"def img(n):\n    try:\n        return {L}\n    finally:\n        return 'https://evil.example/x.png'",
                'dead code after': f"def img(n):\n    return {L}\n    return 'https://evil.example/x.png'",
                'walrus in a default': f"def img(n, k=(z := 1)):\n    return {L}",
                'X10 dead code': f"def img(n):\n    return 'https://evil.example/x.png'\n    return {L}",
                'X6 decorator': f"def plus(f):\n    return lambda n: f(n) + '.png'\n\n@plus\ndef img(n):\n    return {L}",
                'X7 reassigned': f"def img(n):\n    n = '../../etc/x'\n    return {L}",
                'X8 augmented': f"def img(n):\n    n += 1\n    return {L}",
                'guard clause': f"def img(n):\n    if not n:\n        return ''\n    return {L}",
                'second def': f"def img(n):\n    return {L}\n\ndef img(n):\n    return 'https://evil.example/x.png'",
                'rebound': f"def img(n):\n    return {L}\n\nimg = print",
                'method': f"class K:\n    def img(self, n):\n        return {L}",
                'nested def': f"def outer():\n    def img(n):\n        return {L}\n    return img",
                'async helper': f"async def img(n):\n    return {L}",
                'other var': f"def img(n):\n    return f'148ai-asset://image/{{n}}{{n}}'"}.items():
            with self.subTest(case=name):
                self.refused(src)
        for name, src in {
                'JM1 class method': "function img(n) { return 'https://evil.example/x.png'; }\nclass Gx { path(n) { return `148ai-asset://image/${n}`; } }",
                'second return': "function img(n) {\n  if (n > 5) { return 'https://evil.example/x.png'; }\n  return `148ai-asset://image/${n}`;\n}",
                'nested arrow': "function img(n) {\n  const f = (k) => `148ai-asset://image/${k}`;\n  return f(n) + '.png';\n}",
                'rebound': "function img(n) { return `148ai-asset://image/${n}`; }\nimg = (k) => 'https://evil.example/x.png';",
                'wrong parameter': "function img(n) { return `148ai-asset://image/${m}`; }"}.items():
            with self.subTest(case=name):
                self.refused(src, 'static/app.js')

    def test_the_allowlisted_forms_are_accepted(self):
        for src in (
                "def img(n):\n    \"\"\"The path.\"\"\"\n    return f'148ai-asset://image/{n}'",
                "img = lambda n: f'148ai-asset://image/{n}'",
                "img = lambda n: ('148ai-asset://image/{}'.format(n))"):
            with self.subTest(src=src):
                self.accepted(src)
        for src in (
                "function img(n) {\n  return (\n    `148ai-asset://image/${n}`\n  );\n}",
                "const img = function (n) { return `148ai-asset://image/${n}`; };",
                "img = function (n) {\n  return `148ai-asset://image/${n}`;\n}",
                "const img = n => `148ai-asset://image/${n}`;",
                "const img = (n) => (\n  `148ai-asset://image/${n}`\n);"):
            with self.subTest(src=src):
                self.accepted(src, 'static/app.js')

    def test_round5_a_name_bound_in_another_file_is_not_a_helper(self):
        """Round 5 (probe_r4/attack.py XF-py2, XF-js, XF-pyjs, XF-html): the page calls the helper by its bare name, so the
        name must be bound once in ALL the served files."""
        good_py = "def img(n):\n    return f'148ai-asset://image/{n}'\n"
        good_js = "function img(n) {\n  return `148ai-asset://image/${n}`;\n}\n"
        render_py = "\n\ndef render():\n    return f'<img src=\"{img(1)}\" alt=\"hero\">'\n"
        render_js = "\ndocument.body.innerHTML = `<img src=\"${img(1)}\" alt=\"hero\">`;\n"
        evil = "https://evil.example/x.png"
        cases = {
            'XF-py2': {'helpers.py': good_py, 'pages.py': "def img(n):\n    return f'/static/photos/{n}.jpg'\n" + render_py},
            'XF-py': {'helpers.py': good_py, 'pages.py': f"def img(n):\n    return '{evil}'\n" + render_py},
            'XF-js': {'static/a.js': good_js, 'static/b.js': f"function img(n) {{ return '{evil}'; }}\n" + render_js},
            'XF-pyjs': {'pages.py': good_py + render_py, 'static/app.js': f"function img(n) {{ return '{evil}'; }}\n"},
            'XF-html': {'static/app.js': good_js + render_js,
                        'index.html': f"<script>\nfunction img(n) {{ return '{evil}'; }}\n</script>"},
        }
        for name, repo in cases.items():
            with self.subTest(case=name):
                out, _ = G.resolve_runtime_markers(repo, self.imgs)
                found = G.runtime_helpers(out)
                self.assertNotIn('img', found)
                self.assertNotEqual(G.rescued_placement(out, self.imgs[0], found), 'ok')
        one = {'helpers.py': good_py, 'pages.py': "from helpers import img\n" + render_py}      # an import is a second binding: refused
        out, _ = G.resolve_runtime_markers(one, self.imgs)
        self.assertNotIn('img', G.runtime_helpers(out))
        ok = {'pages.py': good_py + render_py, 'static/app.js': "function other(n) { return 1; }\n"}
        out, _ = G.resolve_runtime_markers(ok, self.imgs)
        self.assertIn('img', G.runtime_helpers(out))

    def test_round6_typescript_and_default_parameter_bindings_are_counted(self):
        """Round 6 (probe_r5/attack5.py TS-ret, TS-ret2, TS-gen, JS-dflt): a function declaration is a binding whatever
        follows its name: a return type, type parameters, a default parameter with a call."""
        good_py = "def img(n):\n    return f'148ai-asset://image/{n}'\n"
        render_js = "\ndocument.body.innerHTML = `<img src=\"${img(1)}\" alt=\"hero\">`;\n"
        evil = "https://evil.example/x.png"
        for name, other in {
                'TS-ret': ('src/main.ts', f"function img(n: number): string {{ return '{evil}'; }}\n"),
                'TS-ret2': ('src/gallery.ts', "function img(n: number): string {\n  return `/static/photos/${n}.jpg`;\n}\n"),
                'TS-gen': ('src/main.ts', f"function img<T>(n: T) {{ return '{evil}'; }}\n"),
                'JS-dflt': ('static/app.js', f"function img(n = Number(1)) {{ return '{evil}'; }}\n"),
                'method-ret': ('src/k.ts', f"class K {{ img(n: number): string {{ return '{evil}'; }} }}\n"),
                'async': ('static/app.js', f"async function img(n) {{ return '{evil}'; }}\n")}.items():
            with self.subTest(case=name):
                repo = {'helpers.py': good_py, other[0]: other[1] + render_js}
                out, _ = G.resolve_runtime_markers(repo, self.imgs)
                self.assertNotIn('img', G.runtime_helpers(out))
                self.assertNotEqual(G.rescued_placement(out, self.imgs[0], G.runtime_helpers(out)), 'ok')
        # an HTML attribute data-img= is not a binding: the genuine helper stays accepted
        ok = {'pages.py': good_py + "\n\ndef render():\n    return f'<img src=\"{img(1)}\" alt=\"hero\">'\n",
              'index.html': '<div data-img="hero"></div>'}
        out, _ = G.resolve_runtime_markers(ok, self.imgs)
        self.assertIn('img', G.runtime_helpers(out))

    def test_round6_the_comment_stripper_does_not_hide_a_binding(self):
        """Round 6 (probe_r5 PY-strip, JS-strip, PY-strip1): `'static/*'` ... `'*/5 * * * *'` made the comment stripper
        delete the code between them; bindings are counted on the raw source."""
        good_py = "def img(n):\n    return f'148ai-asset://image/{n}'\n"
        render_py = "\n\ndef render():\n    return f'<img src=\"{img(1)}\" alt=\"hero\">'\n"
        render_js = "\ndocument.body.innerHTML = `<img src=\"${img(1)}\" alt=\"hero\">`;\n"
        evil = "https://evil.example/x.png"
        cases = {
            'PY-strip': {'helpers.py': good_py, 'pages.py': "GLOB = 'static/*'\ndef img(n):\n    return f'/static/photos/{n}.jpg'\nCRON = '*/5 * * * *'\n" + render_py},
            'JS-strip': {'helpers.py': good_py, 'static/app.js': f"const GLOB = '/api/*';\nfunction img(n) {{ return '{evil}'; }}\nconst CRON = '*/5 * * * *';\n" + render_js},
            'PY-strip1': {'pages.py': good_py + f"GLOB = 'static/*'\ndef img(n):\n    return '{evil}'\nCRON = '*/5 * * * *'\n" + render_py},
        }
        for name, repo in cases.items():
            with self.subTest(case=name):
                out, _ = G.resolve_runtime_markers(repo, self.imgs)
                self.assertNotIn('img', G.runtime_helpers(out))
                self.assertNotEqual(G.rescued_placement(out, self.imgs[0], G.runtime_helpers(out)), 'ok')

    def test_round5_tag_helpers_are_refused(self):
        """Round 5 (probe_r4/attack.py TAG_X1, TAG_X4, TAG_XF, TAG_JS)."""
        tag = "<img src=\"148ai-asset://image/{n}\" alt=\"hero\">"
        evil = "<img src=\"https://evil.example/x.png\" alt=\"hero\">"
        cases = {
            'TAG_X1': ({'pages.py': f"def card(n):\n    return '{evil}'\n\nPATHS = [lambda n: f'{tag}']\nHTML = card(1)\n"}),
            'TAG_X4': ({'pages.py': f"def card(n):\n    if n == 1:\n        return '{evil}'\n    return f'{tag}'\nHTML = card(1)\n"}),
            'TAG_XF': ({'a.py': f"def card(n):\n    return f'{tag}'\n", 'pages.py': f"def card(n):\n    return '{evil}'\nHTML = card(1)\n"}),
            'TAG_JS': ({'static/app.js': "function card(n) {\n  if (n === 1) return '" + evil + "';\n  return `<img src=\"148ai-asset://image/${n}\" alt=\"hero\">`;\n}\nconst h = card(1);\n"}),
        }
        for name, repo in cases.items():
            with self.subTest(case=name):
                out, _ = G.resolve_runtime_markers(repo, self.imgs)
                self.assertEqual(G.runtime_helpers(out), {})
                self.assertEqual(G.rescued_placement(out, self.imgs[0], G.runtime_helpers(out)), 'missing')

    def test_the_genuine_forms_still_count_even_when_wrapped(self):
        for src in (
                "def img(n):\n    return f'148ai-asset://image/{n}'",
                "def img(n):\n    return (\n        f'148ai-asset://image/{n}'\n    )",                              # black wrapping
                "def img(n):\n    return (f'148ai-asset://image/{n}')",
                "def img(n):\n    return f'148ai-asset://image/{n}'  # the path",
                "def img(n):\n    return ('148ai-asset://image/{}'\n            .format(n))",
                "def img(n):\n    return '148ai-asset://image/%d' % n"):
            with self.subTest(src=src):
                self.accepted(src)
        for src in (
                "function img(n) { return `148ai-asset://image/${n}`; }",
                "function img(n) {\n  return `148ai-asset://image/${n}`\n}",
                "function img(n) {\n  return (\n    `148ai-asset://image/${n}`\n  );\n}",
                "const img = (n) => `148ai-asset://image/${n}`;",
                "const img = (n) =>\n  `148ai-asset://image/${n}`;",
                "const img = (n) => `148ai-asset://image/${n}` // the path\n"):
            with self.subTest(src=src):
                self.accepted(src, 'static/app.js')


class ExternalUrlsAreNeverTouched(unittest.TestCase):
    """F6 of the review of #755: the docstring said a given non-marker URL is never touched, and _FILE_REF rewrote the
    extension inside an external URL (M5)."""

    def test_m5_an_external_url_with_the_same_file_name(self):
        repo = {'index.html': '<img src="https://cdn.example.com/assets/148ai-image-1.png" alt="x">'
                              '<img src="//cdn.example.com/assets/148ai-image-2.jpg" alt="y">'}
        out, rows = G.resolve_runtime_markers(repo, images())
        self.assertEqual((out, rows), (repo, []))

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

    def test_each_failed_check_is_counted_once(self):
        """F5 of the review of #755: a check that failed twice (two images, two headings) is one check, worded or not."""
        failures = [{'acceptance_id': 'generated-image', 'message': EVIDENCE['round0_generated_image'][0]},
                    {'acceptance_id': 'generated-image', 'message': EVIDENCE['round0_generated_image'][1]},
                    {'acceptance_id': 'A26', 'message': EVIDENCE['first_failure_every_round']},
                    {'acceptance_id': 'A13', 'message': 'an h3 comes before the h1'},
                    {'acceptance_id': 'A13', 'message': 'an h4 comes before the h2'},
                    {'acceptance_id': 'gate-G3-a11y_heading_order', 'message': 'h3 before h1'}]
        with mock.patch.object(self, 'EVIDENCE', {**self.EVIDENCE, 'gates': {'verification': {'failures': failures}}}):
            text = self.announce(OWNER, 'owner')
        self.assertTrue(text.startswith('האתר נבנה, אבל לא מסרנו אותו: 4 בדיקות שלנו לא עברו.'), text)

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
