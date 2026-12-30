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
import unittest
import zlib
import struct
from types import SimpleNamespace
from unittest import mock

from omni_prod import visual_qa as VQ
from omni_prod.autonomous_core import AutonomousProductEngine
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
    def setUpClass(cls):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:  # pragma: no cover
            raise unittest.SkipTest('playwright is required to open the page')
        with sync_playwright() as p:
            cls.chromium = p.chromium.executable_path
        repo = {'app.py': APP, 'page.html': PAGE}
        cls.shots, cls.evidence = VQ.full_page_shots(repo, cls.run_in_sandbox)
        claims = [('empty', '.gallery', 'desktop'), ('hidden', '.tray', 'both'), ('not_moving', '.tray', 'desktop'),
                  ('broken_image', '.gallery', 'mobile'), ('hidden', '.ghost', 'desktop'), ('broken_image', '.broken', 'desktop'),
                  ('not_moving', '.plate', 'desktop'), ('hidden', '.no-such-thing', 'desktop')]
        cls.claims = {}
        for at in range(0, len(claims), VQ.MAX_CLAIMS):
            asked = [{'n': at + i, 'claim': c, 'selector': s, 'viewport': v} for i, (c, s, v) in
                     enumerate(claims[at:at + VQ.MAX_CLAIMS])]
            for r in VQ.verify_claims(repo, cls.run_in_sandbox, asked):
                cls.claims[claims[r['n']][:2]] = r
        with sync_playwright() as p:
            browser = p.chromium.launch()
            tab = browser.new_page()
            cls.orange = {(s['viewport'], s['part']): tab.evaluate(ORANGE_SHARE, base64.b64encode(s['image']).decode())
                          for s in cls.shots}
            browser.close()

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
        self.assertEqual((self.evidence['status'], self.evidence['not_captured']), ('CAPTURED', []), self.evidence)
        parts = {v: [s['screens'] for s in self.shots if s['viewport'] == v] for v in VQ.CAPTURE_VIEWS}
        self.assertEqual(parts['desktop'], [[1, 2], [3, 4], [5, 6], [7, 8], [9, 10]])
        self.assertEqual((len(parts['tablet']), len(parts['mobile'])), (2, 3))
        self.assertEqual(sorted({x['viewport'] for x in self.evidence['screens_not_shown']}), ['mobile', 'tablet'])

    def test_the_gallery_revealed_on_scroll_and_its_lazy_photos_are_in_the_pictures(self):
        for key, share in self.orange.items():
            self.assertGreater(share, 0.03, f'{key}: no gallery photo in this picture ({self.orange})')

    def test_what_a_picture_cannot_show_is_measured(self):
        for shot in (s for s in self.shots if s['part'] == 0):
            measured = shot['measured']
            self.assertIn(1, measured['moving_screens'], shot['viewport'])
            self.assertEqual(measured['controls'], [{'control': 'תפריט', 'changed': True}], shot['viewport'])
            self.assertEqual(measured['hidden_in_view'], ['p.ghost'], shot['viewport'])
            self.assertEqual(measured['broken_images'], ['img'], shot['viewport'])

    def test_the_false_findings_of_the_owners_build_are_refuted_by_measurement(self):
        for key in (('empty', '.gallery'), ('hidden', '.tray'), ('not_moving', '.tray'), ('broken_image', '.gallery')):
            self.assertEqual(self.claims[key]['state'], 'refuted', (key, self.claims[key]))

    def test_a_real_defect_is_confirmed_with_a_focused_picture(self):
        for key in (('hidden', '.ghost'), ('broken_image', '.broken'), ('not_moving', '.plate')):
            self.assertEqual(self.claims[key]['state'], 'confirmed', (key, self.claims[key]))
        self.assertEqual(self.claims[('broken_image', '.broken')]['shot'][:2], b'\xff\xd8')
        # an invented class name is no proof that something is missing
        self.assertEqual(self.claims[('hidden', '.no-such-thing')]['state'], 'unverifiable')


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
                         {'before': 1, 'after': 0, 'still_confirmed': 0, 'worse': False})

    def test_a_polish_that_measures_worse_gives_way_to_the_version_before_it(self):
        worse = [{'kind': 'tiny_text', 'at': 'p', 'detail': '9px'}]
        sandbox = _Sandbox({'v0': 'confirmed', 'v1': 'confirmed'}, {'v1': worse})
        result, engine, visual, _ = build(sandbox)
        self.assertEqual((result.status, result.repository['page.py'], result.report.passed), ('ready', 'v0\n', True))
        self.assertEqual(engine.trace[-1]['polish_reverted'], {'before': 1, 'after': 3, 'still_confirmed': 1, 'worse': True})
        # the evidence describes the version that ships
        self.assertEqual(visual.last_visual['viewports']['desktop']['findings'], [])


if __name__ == '__main__':
    unittest.main()
