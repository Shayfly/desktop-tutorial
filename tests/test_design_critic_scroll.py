"""The design critic sees the site as a visitor who scrolls does, and a must_fix needs a measurement (2026-12-30).

The owner's finished one-page site got 42/38/34 for an empty gallery and missing menu photos that his phone showed in
place: the reviewers' picture was one full-page screenshot taken without scrolling, so sections revealed on scroll were
invisible and lazy images were never asked for, in an 8,000 px page shrunk to a third.

  the capture   real Chromium (skipped without playwright; the browser job refuses a skip), on a page whose gallery is
                revealed on scroll, with lazy images, a turning tray and a menu button
  the evidence  the same browser measures each claim of a must_fix
  the loop      no browser: the real VisualQAExecutor and the real engine, a scripted sandbox and models
"""
import base64
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import zlib
import struct
from types import SimpleNamespace
from unittest import mock

from omni_prod import visual_qa as VQ
from omni_prod.autonomous_core import AcceptanceFailure, AutonomousProductEngine, ExecutionReport
from omni_prod.design_review import DesignCritic
from omni_prod.repository_patch import FilePatch
from tests.sandbox_double import PassedInner
from tests.test_repair_converge import SPEC


def _png(w, h, rgb):
    raw = b''.join(b'\0' + bytes(rgb) * w for _ in range(h))

    def chunk(t, d):
        return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))


ORANGE = base64.b64encode(_png(200, 150, (230, 120, 20))).decode()
PAGE = '''<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>המגש</title><style>
body{margin:0;font:16px sans-serif;background:#111;color:#eee}section{min-height:900px;padding:20px}
img{max-width:100%;height:auto}.rv{opacity:0;transition:opacity .3s}.rv.in{opacity:1}.ghost{opacity:0}
.tray{width:200px;height:200px;border-radius:50%;background:conic-gradient(red,yellow,blue,red);animation:spin 2s linear infinite}
.plate{width:100px;height:100px;background:#e67814}@keyframes spin{to{transform:rotate(1turn)}}</style></head><body>
<header><button aria-expanded="false" aria-controls="m" class="burger">תפריט</button><nav id="m" hidden><a href="#g">גלריה</a></nav></header>
<section><h1>המגש המסתובב</h1><div class="tray"></div><p class="ghost">מוסתר תמיד</p>
<div class="broken"><img src="/nothing.gif" width="50" height="50" alt="חסר"></div></section>
<div class="gallery" id="g">''' + ''.join(
    f'<section class="rv"><h2>מדור {i} בגלריה</h2><img loading="lazy" src="/i{i}.png" width="400" height="300" alt="מנה {i}">'
    f'</section>' for i in range(8)) + '''<div class="plate"></div></div><script>
const io = new IntersectionObserver(es => es.forEach(e => { if (e.isIntersecting) e.target.classList.add('in'); }), {threshold: .1});
document.querySelectorAll('.rv').forEach(s => io.observe(s));
document.querySelector('.burger').onclick = e => { const n = document.getElementById('m'); n.hidden = !n.hidden;
  e.target.setAttribute('aria-expanded', String(!n.hidden)); };
</script></body></html>'''
APP = '''import base64, http.server, os
HTML = open('page.html', 'rb').read()
IMG = base64.b64decode('%s')
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path.endswith('.gif'):
            self.send_response(404); self.send_header('Content-Length', '0'); self.end_headers(); return
        body, kind = (IMG, 'image/png') if self.path.endswith('.png') else (HTML, 'text/html; charset=utf-8')
        self.send_response(200); self.send_header('Content-Type', kind); self.send_header('Content-Length', str(len(body)))
        self.end_headers(); self.wfile.write(body)
http.server.ThreadingHTTPServer(('127.0.0.1', int(os.environ['PORT'])), H).serve_forever()
''' % ORANGE
# how much of a picture is the gallery's orange, counted by the browser itself
ORANGE_SHARE = '''async (data) => { const i = new Image(); i.src = 'data:image/jpeg;base64,' + data; await i.decode();
  const c = document.createElement('canvas'); c.width = i.width; c.height = i.height; const x = c.getContext('2d'); x.drawImage(i, 0, 0);
  const d = x.getImageData(0, 0, c.width, c.height).data; let n = 0;
  for (let p = 0; p < d.length; p += 4) if (d[p] > 190 && d[p + 1] > 80 && d[p + 1] < 160 && d[p + 2] < 70) n++;
  return n / (d.length / 4); }'''


class TheRealCapture(unittest.TestCase):
    """One capture and one round of claims, shared by the tests (about a minute of Chromium)."""

    @classmethod
    def find_chromium(cls):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:  # pragma: no cover
            raise unittest.SkipTest('playwright is required to open the page')
        with sync_playwright() as p:
            TheRealCapture.chromium = p.chromium.executable_path

    CLAIMS = (('empty', '.gallery', 'desktop'), ('hidden', '.tray', 'both'), ('not_moving', '.tray', 'desktop'),
              ('broken_image', '.gallery', 'mobile'), ('hidden', '.ghost', 'desktop'), ('broken_image', '.broken', 'desktop'),
              ('not_moving', '.plate', 'desktop'), ('hidden', '.no-such-thing', 'desktop'))
    REPO = {'app.py': APP, 'page.html': PAGE}
    done = {}

    @classmethod
    def setUpClass(cls):
        cls.find_chromium()

    # the capture and the claims are each made once, when a test first asks: a negative control runs only what it needs
    def capture(self):
        if 'capture' not in self.done:
            shots, evidence = VQ.full_page_shots(self.REPO, self.run_in_sandbox)
            self.done['capture'] = ([s for s in shots if not s.get('overview')], [s for s in shots if s.get('overview')],
                                    evidence)
        return self.done['capture']

    def claimed(self):
        if 'claims' not in self.done:
            got = {}
            for at in range(0, len(self.CLAIMS), VQ.MAX_CLAIMS):
                asked = [{'n': at + i, 'claim': c, 'selector': s, 'viewport': v} for i, (c, s, v) in
                         enumerate(self.CLAIMS[at:at + VQ.MAX_CLAIMS])]
                for r in VQ.verify_claims(self.REPO, self.run_in_sandbox, asked):
                    got[self.CLAIMS[r['n']][:2]] = r
            self.done['claims'] = got
        return self.done['claims']

    def orange(self):
        from playwright.sync_api import sync_playwright
        shots = self.capture()[0]
        with sync_playwright() as p:
            browser = p.chromium.launch()
            tab = browser.new_page()
            out = {(s['viewport'], s['part']): tab.evaluate(ORANGE_SHARE, base64.b64encode(s['image']).decode())
                   for s in shots}
            browser.close()
        return out

    @classmethod
    def run_in_sandbox(cls, repository, argv, label, profile=None):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        files = dict(repository)
        files['.omni/project.json'] = json.dumps({'port': port, 'start': [sys.executable, 'app.py'], 'health_path': '/'})
        with tempfile.TemporaryDirectory() as d:
            for path, text in files.items():
                os.makedirs(os.path.dirname(os.path.join(d, path)), exist_ok=True)
                with open(os.path.join(d, path), 'w', encoding='utf-8') as fh:
                    fh.write(text)
            run = subprocess.run([sys.executable, *argv[1:]], cwd=d, capture_output=True, text=True, timeout=150,
                                 env={**os.environ, 'OMNI_CHROMIUM': cls.chromium})
        assert len(run.stdout) < 100000, 'the sandbox returns the last 100,000 characters only'
        return {'returncode': run.returncode, 'stdout': run.stdout, 'stderr': run.stderr}

    def test_every_viewport_is_photographed_screen_by_screen_within_its_bound(self):
        shots, _, evidence = self.capture()
        self.assertEqual((evidence['status'], evidence['not_captured']), ('CAPTURED', []), evidence)
        parts = {v: [s['screens'] for s in shots if s['viewport'] == v] for v in VQ.CAPTURE_VIEWS}
        self.assertEqual(parts['desktop'], [[1, 2], [3, 4], [5, 6], [7, 8], [9, 10]])
        self.assertEqual((len(parts['tablet']), len(parts['mobile'])), (2, 3))
        for view, groups in parts.items():      # a long page takes more screens into a picture: none is left out
            total = next(s['total_screens'] for s in shots if s['viewport'] == view)
            self.assertEqual([n for g in groups for n in g], list(range(1, total + 1)), view)
        self.assertNotIn('screens_not_shown', evidence)

    def test_the_gallery_revealed_on_scroll_and_its_lazy_photos_are_in_the_pictures(self):
        orange = self.orange()
        for key, share in orange.items():
            self.assertGreater(share, 0.03, f'{key}: no gallery photo in this picture ({orange})')

    def test_what_a_picture_cannot_show_is_measured(self):
        for shot in (s for s in self.capture()[0] if s['part'] == 0):
            measured = shot['measured']
            self.assertIn(1, measured['moving_screens'], shot['viewport'])
            self.assertEqual(measured['controls'], [{'control': 'תפריט', 'changed': True}], shot['viewport'])
            self.assertEqual(measured['hidden_in_view'], ['p.ghost'], shot['viewport'])
            self.assertEqual(measured['broken_images'], ['img'], shot['viewport'])

    def test_the_false_findings_of_the_owners_build_are_refuted_by_measurement(self):
        for key in (('empty', '.gallery'), ('hidden', '.tray'), ('not_moving', '.tray'), ('broken_image', '.gallery')):
            self.assertEqual(self.claimed()[key]['state'], 'refuted', (key, self.claimed()[key]))

    def test_a_real_defect_is_confirmed_with_a_focused_picture(self):
        for key in (('hidden', '.ghost'), ('broken_image', '.broken'), ('not_moving', '.plate')):
            self.assertEqual(self.claimed()[key]['state'], 'confirmed', (key, self.claimed()[key]))
        self.assertEqual(self.claimed()[('broken_image', '.broken')]['shot'][:2], b'\xff\xd8')
        # an invented class name is no proof that something is missing
        self.assertEqual(self.claimed()[('hidden', '.no-such-thing')]['state'], 'unverifiable')


class TheRealSiteOfPages(unittest.TestCase):
    """Two long pages, one picture each: a fault on any screen of either is measured, and a claim is read on its page."""

    @classmethod
    def setUpClass(cls):
        TheRealCapture.find_chromium()
        app = APP.replace("HTML = open('page.html', 'rb').read()", "P = {'/': 'page.html', '/menu.html': 'menu.html'}")
        app = app.replace("(HTML, 'text/html; charset=utf-8')",
                          "(open(P.get(self.path, 'page.html'), 'rb').read(), 'text/html; charset=utf-8')")

        def page(hidden, extra=''):
            return ('<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><style>body{margin:0}'
                    'section{min-height:900px}</style><header><nav><a href="/menu.html">menu</a></nav></header>' + extra
                    + ''.join(f'<section><h2>part {i}</h2>' + ('<p class="low" style="opacity:0">prices</p>' if i == hidden else '')
                              + '</section>' for i in range(6)))
        cls.repo = {'app.py': app, 'page.html': page(4, '<p class="card">fine</p>'),
                    'menu.html': page(3, '<p class="card" style="opacity:0">gone</p>')}

    def test_every_screen_of_every_page_is_photographed_and_read(self):
        shots, evidence = VQ.full_page_shots(self.repo, TheRealCapture.run_in_sandbox)
        self.assertNotIn('screens_not_shown', evidence)
        for shot in shots:
            self.assertEqual(shot['screens'], list(range(1, shot['total_screens'] + 1)))
            self.assertIn('p.low', shot['measured']['hidden_in_view'], (shot['page'], shot['viewport']))

    def test_a_claim_about_another_page_is_read_there(self):
        claim = {'claim': 'hidden', 'selector': '.card', 'viewport': 'desktop'}
        got = VQ.verify_claims(self.repo, TheRealCapture.run_in_sandbox,
                               [dict(claim, n=0, page='menu.html'), dict(claim, n=1)], ['/', '/menu.html'])
        self.assertEqual([r['state'] for r in sorted(got, key=lambda r: r['n'])], ['confirmed', 'refuted'])


class TheRealOnePage(unittest.TestCase):
    def test_a_one_page_site_is_also_one_whole_picture_per_viewport(self):
        TheRealCapture.find_chromium()
        page = ('<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">'
                '<section style="height:1500px">one page</section>')
        shots, _ = VQ.full_page_shots({'app.py': APP, 'page.html': page}, TheRealCapture.run_in_sandbox)
        overview = [s for s in shots if s.get('overview')]
        self.assertEqual([s['viewport'] for s in overview], ['desktop', 'mobile'])
        self.assertFalse(any(s['cut'] for s in overview))


class TheRealWait(unittest.TestCase):
    def test_a_video_that_never_loads_is_waited_for_once(self):
        TheRealCapture.find_chromium()
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch()
            tab = browser.new_page()
            tab.set_content('<video src="data:video/mp4;base64,AAAA"></video>')
            settle = VQ.FULL_SCRIPT.split("SETTLE = '''")[1].split("'''")[0]      # the capture's own wait
            first = tab.evaluate(settle)
            began = time.time()
            second = tab.evaluate(settle)
            took = time.time() - began
            browser.close()
        self.assertEqual((first['videos_pending'], second['videos_pending']), (1, 1))
        self.assertLess(took, 1.5)


class _Critic:
    accepts_task_tag = True
    last_usage = None

    def __init__(self, finding):
        self.finding, self.calls = finding, []

    def complete_json(self, **kw):
        self.calls.append(kw)
        return {'score': 40, 'summary': 'x', 'findings': [dict(self.finding)]}


FINDING = {'severity': 'must_fix', 'area': 'content', 'viewport': 'desktop', 'problem': 'The gallery is empty',
           'fix': 'add the photos', 'claim': 'empty', 'selector': '.gallery'}


class _Sandbox(PassedInner):
    """Below visual QA: the real remote sandbox client and its request policy over a canned transport; `claim` and
    `findings` say what the browser measures on each version of page.py."""

    def __init__(self, claim, findings=None):
        self.claim, self.findings = claim, findings or {}
        super().__init__(self.printed)

    def printed(self, payload):
        repository, script = payload['repository'], payload['argv']
        version = repository['page.py'].strip()
        if payload['build_id'].startswith('visual-verify-'):
            asked = json.loads(repository[VQ.CLAIMS_FILE])
            out = 'OMNI_VISUAL_VERIFY ' + json.dumps(
                [{'n': c['n'], 'state': self.claim.get(version, 'refuted'), 'measured': 'measured'} for c in asked])
        else:
            out = 'OMNI_VISUAL_SHOT ' + base64.b64encode(b'\xff\xd8' + script[-1].encode()).decode() + '\n'
            out += 'OMNI_VISUAL_QA ' + json.dumps({'viewport': script[-1], 'findings': self.findings.get(version, []),
                                                  'controls': 3, 'text_elements': 5})
        return {'returncode': 0, 'stdout': out, 'stderr': ''}


class _Repairer:
    def __init__(self):
        self.received = []

    def repair(self, *, spec, repo_summary, failures):
        self.received.append([dict(f) for f in failures])
        return (FilePatch('page.py', 'v1\n'),)


def build(sandbox, finding=FINDING):
    visual = VQ.VisualQAExecutor(sandbox)
    visual.design_critic = DesignCritic(_Critic(finding), request_text='a page with a gallery of our dishes')
    repairer = _Repairer()
    engine = AutonomousProductEngine(architect=SimpleNamespace(create_spec=lambda p: SPEC),
                                     generator=SimpleNamespace(generate=lambda s: (FilePatch('page.py', 'v0\n'),)),
                                     repairer=repairer, executor=visual, max_repair_rounds=3)
    with mock.patch.dict(os.environ, {'OMNI_VISUAL_QA_ENFORCE': '', 'OMNI_REVIEW_FULL_PAGE': 'off',
                                      'OMNI_VISUAL_MOTION': 'off'}):
        result = engine.build('a page with a gallery of our dishes')
    return result, engine, visual, repairer


class TheLoop(unittest.TestCase):
    def test_a_must_fix_the_browser_refutes_is_a_suggestion_and_repairs_nothing(self):
        result, _, visual, repairer = build(_Sandbox({'v0': 'refuted'}))
        self.assertEqual((result.status, result.repair_rounds, repairer.received), ('ready', 0, []))
        finding = visual.design_critic.reviews[0]['findings'][0]
        self.assertEqual((finding['severity'], finding['was'], finding['evidence']['state']),
                         ('suggestion', 'must_fix', 'refuted'))

    def test_an_opinion_with_nothing_to_measure_repairs_nothing(self):
        opinion = {'severity': 'must_fix', 'area': 'colour', 'problem': 'The dark background feels heavy', 'fix': 'lighten'}
        result, _, visual, repairer = build(_Sandbox({'v0': 'confirmed'}), opinion)
        self.assertEqual((result.repair_rounds, repairer.received), (0, []))
        self.assertEqual(visual.design_critic.reviews[0]['findings'][0]['severity'], 'suggestion')

    def test_words_the_customer_never_asked_for_are_not_a_missing_text(self):
        critic = DesignCritic(_Critic({}), request_text='a page with a gallery of our dishes')
        review = {'findings': [{'severity': 'must_fix', 'claim': 'missing_text', 'text': 'Book a table'},
                               {'severity': 'must_fix', 'claim': 'missing_text', 'text': 'gallery of our dishes'}]}
        self.assertEqual([c['n'] for c in critic.claims(review)], [1])

    def test_a_confirmed_defect_gets_one_repair_and_the_fixed_version_ships(self):
        result, engine, visual, repairer = build(_Sandbox({'v0': 'confirmed', 'v1': 'refuted'}))
        self.assertEqual((result.status, result.repair_rounds, result.repository['page.py']), ('ready', 1, 'v1\n'))
        self.assertIn('measured: measured (.gallery)', repairer.received[0][0]['evidence']
                      + repairer.received[0][0]['message'] + str(repairer.received[0][0]))
        self.assertEqual(visual.design_critic.polish_compare,
                         {'before': 1, 'after': 0, 'still_confirmed': 0, 'worse': False, 'compared': True, 'not_compared': [],
                          'pairs': ['visual|desktop', 'visual|mobile'], 'repository': AutonomousProductEngine._fingerprint({'page.py': 'v1\n'})})

    def test_a_polish_that_measures_worse_gives_way_to_the_version_before_it(self):
        worse = [{'kind': 'tiny_text', 'at': 'p', 'detail': '9px'}]
        sandbox = _Sandbox({'v0': 'confirmed', 'v1': 'confirmed'}, {'v1': worse})
        result, engine, visual, _ = build(sandbox)
        self.assertEqual((result.status, result.repository['page.py'], result.report.passed), ('ready', 'v0\n', True))
        reverted = engine.trace[-1]['polish_reverted']
        self.assertEqual({k: reverted[k] for k in ('before', 'after', 'still_confirmed', 'worse')},
                         {'before': 1, 'after': 3, 'still_confirmed': 1, 'worse': True})
        # the evidence describes the version that ships
        self.assertEqual(visual.last_visual['viewports']['desktop']['findings'], [])


class _OuterGate:
    """The shape of every gate installed around the visual check (QualityAware, G-APPLE): it returns early when what is
    below it failed, so it has never judged a version whose design critic failed it."""

    def __init__(self, inner, refused):
        self._inner, self.refused, self.judged = inner, refused, []

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def execute(self, *, repository, spec):
        report = self._inner.execute(repository=repository, spec=spec)
        if not report.passed:
            return report
        version = repository['page.py'].strip()
        self.judged.append(version)
        if version in self.refused:
            return ExecutionReport(False, (AcceptanceFailure('gate-x', f'{version} breaks a blocking gate'),), report.build_log)
        return report


class _Versions:
    def __init__(self):
        self.n = 0

    def repair(self, **kw):
        self.n += 1
        return (FilePatch('page.py', f'v{self.n}\n'),)


WORSE = [{'kind': 'tiny_text', 'at': 'p', 'detail': '9px'}]
ENV = {'OMNI_VISUAL_QA_ENFORCE': '', 'OMNI_REVIEW_FULL_PAGE': 'off', 'OMNI_VISUAL_MOTION': 'off'}


def build_behind_gate(sandbox, refused):
    visual = VQ.VisualQAExecutor(sandbox)
    visual.design_critic = DesignCritic(_Critic(FINDING), request_text='a page with a gallery of our dishes')
    gate = _OuterGate(visual, refused)
    engine = AutonomousProductEngine(architect=SimpleNamespace(create_spec=lambda p: SPEC),
                                     generator=SimpleNamespace(generate=lambda s: (FilePatch('page.py', 'v0\n'),)),
                                     repairer=_Versions(), executor=gate, max_repair_rounds=4)
    with mock.patch.dict(os.environ, ENV):
        result = engine.build('a page with a gallery of our dishes')
    return result, engine, visual, gate


class TheRevert(unittest.TestCase):
    def test_the_version_before_the_polish_ships_only_when_the_whole_chain_passes_it(self):
        sandbox = _Sandbox({'v0': 'confirmed', 'v1': 'confirmed'}, {'v1': WORSE})
        result, engine, visual, gate = build_behind_gate(sandbox, {'v0'})
        self.assertEqual(gate.judged, ['v1', 'v0'])          # the older version was put before the outer gate
        self.assertEqual((result.status, result.repository['page.py'], result.report.passed), ('ready', 'v1\n', True))
        self.assertEqual(engine.trace[-1]['polish_revert_refused'], ['gate-x'])
        self.assertEqual(visual.last_visual['viewports']['desktop']['findings'], WORSE)      # v1's own evidence

    def test_a_comparison_of_an_earlier_version_never_reverts_a_later_one(self):
        result, engine, visual, _ = build_behind_gate(_Sandbox({'v0': 'confirmed'}), set())
        critic = visual.design_critic
        critic.polish_compare = {'worse': True, 'repository': engine._fingerprint({'page.py': 'v1\n'})}
        later, report = {'page.py': 'v2\n'}, result.report
        with mock.patch.dict(os.environ, ENV):
            kept, _ = engine._keep_better({'page.py': 'v0\n'}, later, report, SPEC, 2)
        self.assertEqual(kept, later)


class TheComparison(unittest.TestCase):
    def test_only_what_both_runs_measured_is_compared(self):
        visual = VQ.VisualQAExecutor(None)
        visual.last_visual = {}
        critic = SimpleNamespace(polish_rounds_used=1, polish_before={
            'claims': [], 'repository': 'the version before', 'measured': {'visual|desktop': 1}})
        # the tablet and the home page's capture were measured only after the polish (before, those runs failed)
        visual._compare_polish(critic, {'page.py': 'v1\n'}, None, {'visual|desktop': 1, 'capture|/|desktop': 2})
        self.assertEqual((critic.polish_compare['worse'], critic.polish_compare['not_compared']),
                         (False, ['capture|/|desktop']))
        visual._compare_polish(critic, {'page.py': 'v2\n'}, None, {'capture|/|desktop': 2})
        self.assertFalse(critic.polish_compare['compared'])
        half = {'screens_measured': 4, 'total_screens': 9, 'hidden_in_view': ['p'], 'broken_images': []}
        self.assertEqual(VQ._measured({}, [{'page': '/', 'viewport': 'desktop', 'measured': half}]), {})

    def test_what_the_polish_is_compared_with_survives_a_checkpoint(self):
        from omni_prod import build_checkpoint as C
        visual = VQ.VisualQAExecutor(None)
        visual.design_critic = DesignCritic(None)
        visual.design_critic.polish_before = {'claims': [{'n': 0}], 'measured': {'visual|desktop': 1}, 'repository': 'v0',
                                              'review': {'status': 'REVIEWED'}}
        saved = json.loads(C.canonical(C.capture_executors(SimpleNamespace(executor=visual))))
        again = VQ.VisualQAExecutor(None)
        again.design_critic = DesignCritic(None)
        C.restore_executors(SimpleNamespace(executor=again), saved)
        self.assertEqual(again.design_critic.polish_before, visual.design_critic.polish_before)


class TheClaimedPage(unittest.TestCase):
    def test_a_page_named_in_the_selector_is_the_page_of_the_claim(self):
        critic = DesignCritic(_Critic({}), request_text='')
        review = {'findings': [{'severity': 'must_fix', 'claim': 'hidden', 'selector': 'menu.html .card'},
                               {'severity': 'must_fix', 'claim': 'hidden', 'selector': '.card', 'page': '/menu.html'},
                               {'severity': 'must_fix', 'claim': 'hidden', 'selector': 'section .card'}]}
        self.assertEqual([(c['selector'], c.get('page')) for c in critic.claims(review)],
                         [('.card', 'menu.html'), ('.card', '/menu.html'), ('section .card', None)])

    def test_on_a_site_of_pages_nothing_is_missing_on_the_word_of_the_home_page_alone(self):
        def run(repository, argv, label, profile=None):
            path, asked = argv[-1], json.loads(repository[VQ.CLAIMS_FILE])
            out = [{'n': c['n'], 'state': 'refuted' if (c['claim'] == 'missing_text' and path == '/menu.html') else 'confirmed',
                    'measured': 'x', 'absent': c['claim'] == 'hidden'} for c in asked]
            return {'stdout': 'OMNI_VISUAL_VERIFY ' + json.dumps(out)}
        claims = [{'n': 0, 'claim': 'missing_text', 'text': 'prices', 'viewport': 'desktop'},
                  {'n': 1, 'claim': 'hidden', 'selector': 'video', 'viewport': 'desktop'}]
        got = VQ.verify_claims({'index.html': ''}, run, claims, ['/', '/menu.html'])
        self.assertEqual([r['state'] for r in sorted(got, key=lambda r: r['n'])], ['refuted', 'unverifiable'])


class TheStops(unittest.TestCase):
    def test_a_cancel_or_a_deadline_in_the_critics_evidence_ends_the_build(self):
        from omni_prod.build_control import BuildCancelled, BuildDeadline
        for name, control in (('verify_claims', BuildCancelled), ('_compare_polish', BuildDeadline)):
            where = VQ if name == 'verify_claims' else VQ.VisualQAExecutor
            visual = VQ.VisualQAExecutor(_Sandbox({'v0': 'confirmed'}))
            visual.design_critic = DesignCritic(_Critic(FINDING), request_text='a page with a gallery of our dishes')
            with self.subTest(name), mock.patch.dict(os.environ, ENV), \
                    mock.patch.object(where, name, side_effect=control('stop')), self.assertRaises(control):
                visual.execute(repository={'page.py': 'v0\n'}, spec=SPEC)

    def test_words_are_not_missing_while_pages_of_the_site_were_never_opened(self):
        def run(repository, argv, label, profile=None):
            asked = json.loads(repository[VQ.CLAIMS_FILE])
            return {'stdout': 'OMNI_VISUAL_VERIFY ' + json.dumps(
                [{'n': c['n'], 'state': 'confirmed', 'measured': 'x'} for c in asked])}
        claims = [{'n': 0, 'claim': 'missing_text', 'text': 'prices', 'viewport': 'desktop'}]
        visual = VQ.VisualQAExecutor(None)
        for more, state in ((0, 'confirmed'), (3, 'unverifiable')):
            visual.last_visual = {'full_page': {'pages': ['/', '/menu.html'], 'more_pages': more}}
            self.assertEqual(visual._claim_results({'index.html': ''}, run, claims)[0]['state'], state, more)


class TheLostMeasuringRun(unittest.TestCase):
    def test_a_first_run_that_times_out_still_photographs_the_viewport(self):
        def run(repository, argv, label, profile=None):
            if argv[-1] not in ('pictures', 'overview'):
                raise TimeoutError('the sandbox stopped the run')
            data = {'pages': ['/'], 'page': '/', 'parts': 1, 'sheet': {'screens': [1], 'total_screens': 1}}
            return {'stdout': 'OMNI_VISUAL_FULL ' + json.dumps(data) + '\nOMNI_VISUAL_FULL_SHOT ' + ORANGE}
        shots, evidence = VQ.full_page_shots({'index.html': ''}, run)
        self.assertEqual([s['viewport'] for s in shots if not s.get('overview')], list(VQ.CAPTURE_VIEWS))
        self.assertEqual({m['reason'] for m in evidence['not_captured']}, {'not measured: the measuring run failed'})


class TheOtherReviewers(unittest.TestCase):
    def test_the_site_judge_is_told_how_the_screens_are_laid_out(self):
        from omni_prod import brief_judge as B
        self.assertIn('row by row', B.SITE_SYSTEM)
        self.assertNotIn('columns', B.SITE_SYSTEM)

    def test_the_site_judge_is_given_no_more_pictures_than_its_cap_pays_for(self):
        from omni_prod import brief_judge as B
        from omni_prod.game_free.judge import GameJudge
        repo = {'index.html': '<p>x</p>'}

        def shot(viewport, part=0, **more):
            return {'page': '/', 'viewport': viewport, 'image': f'{viewport}{part}'.encode(), 'cut': False, 'part': part,
                    **more}
        visual = VQ.VisualQAExecutor(None)
        visual.last_shots_repository = B.web_files(repo)
        visual.last_visual = {'full_page': {'status': 'CAPTURED', 'more_pages': 0}}
        visual.last_full_shots = [shot(v, i) for v, n in (('desktop', 5), ('tablet', 2), ('mobile', 3)) for i in range(n)]
        visual.last_overview_shots = [shot('desktop', overview=True), shot('mobile', overview=True)]
        stage = object.__new__(B.SiteJudge)
        _, names, _, whole = stage._pictures(SimpleNamespace(executor=visual), SimpleNamespace(repository=repo))
        self.assertEqual((names, whole), (['/ desktop', '/ mobile'], True))
        both = sum(GameJudge.worst_of(system, 'א' * 1500, (b'',) * len(names), tokens) for system, tokens in (
            (B.SITE_SYSTEM, B.SITE_MAX_TOKENS), (B.SECOND_SYSTEM + B.SITE_RULES + B.CONTENT_RULE, B.SECOND_MAX_TOKENS)))
        self.assertLessEqual(both, B.SITE_CAP_USD)          # so a "no" still gets its second look

    def test_a_picture_of_photographs_needs_no_text_but_every_page_and_screen_size_is_read(self):
        from omni_prod.site_content import crew_review as CR
        from tests import test_site_crew_code_review as T
        labels = ['index.html desktop', 'index.html desktop 2', 'index.html mobile']
        records = [{'picture': label, 'page': 'index.html', 'viewport': view, 'whole_page': True}
                   for label, view in zip(labels, ('desktop', 'desktop', 'mobile'))]

        def codes(seen, groups):
            _, problems = CR.validate(T.review(seen=dict(zip(labels, seen))), pictures=labels, points=T.POINTS,
                                      source=T.SOURCE, sent=T.SENT, groups=groups)
            return sorted({p['code'] for p in problems})
        text = ['לחם מחמצת אפוי כל בוקר']
        self.assertEqual(codes([text, [], text], CR.page_groups(records)), [])
        self.assertEqual(codes([text, [], []], CR.page_groups(records)), ['SEEN_PAGE_UNREAD'])   # the phone never read
        self.assertEqual(codes([text, [], text], None), ['SEEN_COUNT'])      # a first-screen picture always holds text


if __name__ == '__main__':
    unittest.main()
