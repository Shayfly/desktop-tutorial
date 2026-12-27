"""FLOW, the click-through gate (warehouse 148; the owner, 2026-11-28).

Real path, as game_runtime's tests: each fixture is a small product (app.py serving pages) that the gate's own script
starts and clicks in real Chromium, exactly as the sandbox's browser profile would; the request passes the real sandbox
request policy first (validate_snapshot, validate_command). Only the transport to the remote sandbox is replaced by a local
process. Without a local Chromium the browser cases are skipped, said ("NOT_RUN"); browser-python.yml runs them and fails
on a skip. The judging (judge_action, judge_facts, attribute, the executor in warn and block mode) is pure and needs none."""
import inspect
import json
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from omni_prod import click_flow as CF
from omni_prod.autonomous_core import ExecutionReport
from omni_prod.product_spec import AcceptanceCriterion
from omni_prod.sandbox_request_policy import validate_command, validate_snapshot
from omni_prod.skill_units import gate as G
from tests.worker_build_source import worker_build_source

def _free_port() -> int:
    """A port of this process's own. A fixed one made two controls run in parallel (NC_JOBS=2) collide: the second probe saw
    the first one's server answer, said "already answers" and turned NOT_RUN, the target test failed and the control passed
    whatever the mutation did (review of #664, B1)."""
    import socket
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]


PORT = _free_port()
CHROMIUM = os.environ.get('OMNI_CHROMIUM') or os.environ.get('CHROMIUM_PATH') or '/opt/pw-browsers/chromium'
try:
    import playwright  # noqa: F401
    if not Path(CHROMIUM).is_file():   # a CI runner: `playwright install` puts Chromium in its own cache, not in /opt
        from playwright.sync_api import sync_playwright as _sp
        with _sp() as _p:
            CHROMIUM = _p.chromium.executable_path
    HAVE_BROWSER = Path(CHROMIUM).is_file()
except ImportError:
    HAVE_BROWSER = False

BRIEF = ('שם העסק: קפה בוקר טוב. כתובת: רחוב הנביאים 12, חיפה. טלפון ו-WhatsApp: 050-1234567. '
         'מייל: hello@cafe.example. שעות: א-ה 07:00-19:00.')
PHONE = '+972501234567'
NOFACTS = 'דף נחיתה לקפה'              # a request that gives no phone: the page's contacts are not the subject
MANIFEST = json.dumps({'schema_version': 2, 'runtime': 'python:3.11-slim', 'start': ['python', 'app.py'],
                       'port': PORT, 'health_path': '/'})
_APP = '''
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
PAGES = %r
CODES = %r
ECHO = %r
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self): self.answer()
    def do_POST(self): self.answer()
    def answer(self):
        path = self.path.split("?")[0]
        body = PAGES.get(path)
        self.send_response(CODES.get(path, 200 if body is not None else 404))
        self.send_header("Content-Type", "text/html; charset=utf-8")
        if body is not None and path in ECHO and "?" in self.path:       # a search page that answers its query
            body = body + "<p>נמצאו תוצאות לחיפוש</p>"
        data = (body if body is not None else "<h1>404</h1>").encode()
        self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
ThreadingHTTPServer(("0.0.0.0", int(os.environ["PORT"])), H).serve_forever()
'''
_HEAD = ('<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8">'
         '<meta name="viewport" content="width=device-width, initial-scale=1"></head><body>')
ABOUT = _HEAD + '<h1>עלינו</h1><a href="/">חזרה</a></body></html>'


def product(page, codes=None, echo=(), **extra):
    """`extra` maps a path (as a dict key: product(page, **{'/p1': html})) to a page; `codes` a path to a status."""
    return {'app.py': _APP % ({'/': page, '/about': ABOUT, **extra}, dict(codes or {}), tuple(echo)),
            '.omni/project.json': MANIFEST}


GOOD = product(_HEAD + '''
<header><button id="menu" type="button" aria-expanded="false" aria-controls="nav" aria-label="תפריט">☰</button>
<nav id="nav" hidden><a href="#sec-menu">התפריט שלנו</a><a href="/about">עלינו</a></nav></header>
<a href="#contact">צרו קשר</a>
<section id="sec-menu"><h2>התפריט</h2><button id="more" type="button">עוד מנות</button><p id="extra" hidden>קפה, עוגה</p></section>
<section id="contact"><h2>צרו קשר</h2>
<a href="tel:+972501234567">050-1234567</a>
<a href="https://wa.me/972501234567?text=%D7%94%D7%99%D7%99">וואטסאפ</a>
<a href="mailto:hello@cafe.example">hello@cafe.example</a>
<form id="lead"><input name="name" placeholder="שם"><input name="phone" type="tel" placeholder="טלפון"><button>שלחו</button></form>
<p id="thanks" hidden>תודה, נחזור אליכם</p></section>
<script>
const btn = document.getElementById('menu'), nav = document.getElementById('nav');
btn.addEventListener('click', () => { const open = btn.getAttribute('aria-expanded') === 'true';
  btn.setAttribute('aria-expanded', String(!open)); nav.hidden = open; });
document.getElementById('more').addEventListener('click', () => { document.getElementById('extra').hidden = false; });
document.getElementById('lead').addEventListener('submit', (e) => { e.preventDefault(); document.getElementById('thanks').hidden = false; });
</script></body></html>''')

BAD = product(_HEAD + '''
<button id="menu" type="button" aria-controls="ghost" aria-label="תפריט">☰</button>
<a href="#">הזמינו עכשיו</a>
<a href="#nowhere">על המקום</a>
<a href="/missing">מבצעים</a>
<button id="dead" type="button">הזמינו שולחן</button>
<a href="tel:+972521111111">התקשרו</a>
<a href="https://wa.me/972521111111">וואטסאפ</a>
<p>hello@cafe.example</p>
<form id="q"><input name="q" placeholder="חיפוש"><button>שלחו</button></form>
</body></html>''')


# ---- the long pages and the pages that are not what they look like (the review of PR #579: B1, B2, I1-I4, I6) --------------
SPACER = '<div style="height:2500px">רווח</div>'
LONG = product(_HEAD + SPACER + """
<button id="dead" type="button">כפתור מת למטה</button>
<form id="deadform"><input name="n" placeholder="שם"><button>שלחו מת</button></form>
<button id="live" type="button">כפתור חי למטה</button><p id="msg" hidden>נפתח</p>
<a href="#">קישור ריק למטה</a>
<a href="#top">חזרה למעלה</a>
<script>
document.getElementById('live').addEventListener('click', () => { document.getElementById('msg').hidden = false; });
document.getElementById('deadform').addEventListener('submit', (e) => e.preventDefault());
</script></body></html>""")

STATIC = product(_HEAD + '<h1>עמוד בלי כפתורים</h1><p>רק טקסט</p></body></html>')

DELAYED = product(_HEAD + """<h1>אפליקציה</h1><div id="app"></div><script>
setTimeout(() => {
  const app = document.getElementById('app');
  const dead = document.createElement('button'); dead.textContent = 'כפתור מת מאוחר';
  const live = document.createElement('button'); live.textContent = 'כפתור חי מאוחר';
  const slow = document.createElement('button'); slow.textContent = 'כפתור איטי';
  const out = document.createElement('p'); out.id = 'o'; out.hidden = true; out.textContent = 'נפתח';
  const late = document.createElement('p'); late.id = 'l'; late.hidden = true; late.textContent = 'סוף';
  live.addEventListener('click', () => { out.hidden = false; });
  slow.addEventListener('click', () => { setTimeout(() => { late.hidden = false; }, 900); });
  app.append(dead, live, slow, out, late);
}, 1500);
</script></body></html>""")

TICKER = product(_HEAD + """<p id="clock">0</p>
<button id="dead" type="button">כפתור מת ליד שעון</button>
<button id="live" type="button">כפתור חי ליד שעון</button><p id="out" hidden>נפתח</p>
<script>let i = 0; setInterval(() => { document.getElementById('clock').textContent = String(++i); }, 40);
document.getElementById('live').addEventListener('click', () => { document.getElementById('out').hidden = false; });</script>
</body></html>""")

CAROUSEL = product(_HEAD + """<div id="slides"><div class="slide on">אחת</div><div class="slide">שתיים</div><div class="slide">שלוש</div></div>
<button id="dead" type="button">כפתור מת ליד קרוסלה</button>
<button id="live" type="button">כפתור חי ליד קרוסלה</button><p id="out" hidden>נפתח</p>
<script>const sl = [...document.querySelectorAll('.slide')]; let k = 0;
setInterval(() => { sl[k].classList.remove('on'); k = (k + 1) % sl.length; sl[k].classList.add('on'); }, 700);
document.getElementById('live').addEventListener('click', () => { document.getElementById('out').hidden = false; });</script>
</body></html>""")

SEARCH = _HEAD + '<h1>תוצאות חיפוש</h1><p>נמצאו שלוש מנות</p><a href="/">חזרה</a></body></html>'
LINKS = product((_HEAD + """
<a href="https://www.instagram.com/cafe">אינסטגרם</a>
<a href="http://localhost:PORTX/about">עלינו דרך localhost</a>
<a href="/missing" target="_blank">מבצעים בחלון חדש</a>
<a href="/boom">עמוד שמתרסק</a>
<form id="fa"><input name="n" placeholder="שם"><button>שלחו כשל</button></form>
<form id="fb"><input name="n" placeholder="שם"><button>שלחו תקין</button></form>
<form id="fc" method="get" action="/search"><input name="q" placeholder="חיפוש"><button>חפשו תוצאות</button></form>
<form id="fd" method="get"><input name="q" placeholder="חיפוש"><button>חפשו כאן</button></form>
<p id="ok" hidden>נשלח</p>
<script>
document.getElementById('fa').addEventListener('submit', (e) => { e.preventDefault(); fetch('/send-bad', {method: 'POST'}); });
document.getElementById('fb').addEventListener('submit', (e) => { e.preventDefault(); fetch('/send-ok', {method: 'POST'}).then(() => { document.getElementById('ok').hidden = false; }); });
undefinedThing.run();
</script></body></html>""").replace('PORTX', str(PORT)), codes={'/boom': 500}, **{'/search': SEARCH, '/send-ok': 'ok'})

FIND = product(_HEAD + '<a href="/find">חיפוש</a></body></html>', echo=('/find',),
               **{'/find': _HEAD + '<form method="get"><input name="q" placeholder="חיפוש"><button>חפשו בעמוד</button></form></body></html>'})

MANYPAGES = product(_HEAD + ''.join(f'<a href="/p{i}">עמוד {i}</a>' for i in range(1, 6)) + '</body></html>',
                    **{f'/p{i}': ABOUT for i in range(1, 6)})

MISC = product(_HEAD + """
<a href="#/menu">תפריט הנתב</a>
<a href="#/ghost">נתיב שלא קיים</a>
<button type="button">הזמינו</button>
<button type="button">הזמינו</button>
<button type="button" disabled>שלחו כבוי</button>
<button type="button" onclick="delete window.__omniFlow">מוחק את מצבו</button>
<div id="view"></div>
<script>window.addEventListener('hashchange', () => { if (location.hash === '#/menu') document.getElementById('view').textContent = 'התפריט'; });</script>
</body></html>""")

CAPS = product(_HEAD + ''.join(f'<button type="button" onclick="this.textContent=\'נלחץ {i}\'">כפתור {i}</button>' for i in range(1, 7))
               + '<a href="/p1">א</a><a href="/p2">ב</a><a href="/p3">ג</a></body></html>',
               **{'/p1': ABOUT, '/p2': ABOUT, '/p3': ABOUT})

BLOCKED = product(_HEAD + """<script src="https://cdn.example.com/lib.js"></script>
<button id="b" type="button">כפתור שתלוי בספרייה</button>
<script>document.getElementById('b').addEventListener('click', () => { Lib.run(); });</script></body></html>""")


def stop_the_probe_group(proc, grace=10):
    """The runner's timeout path (review of #664, SF1): SIGTERM first, so the probe's own handler stops its server's group (the
    server sits in a session of its own, and SIGKILL gives the probe no handler: the kernel kills only the server, and a child
    of a forking server is orphaned); SIGKILL only if the probe has not ended after `grace` seconds."""
    os.killpg(proc.pid, signal.SIGTERM)
    try:
        proc.communicate(timeout=grace)
        return
    except subprocess.TimeoutExpired:
        pass
    os.killpg(proc.pid, signal.SIGKILL)
    proc.communicate()


class LocalBrowserSandbox:
    """The remote sandbox's transport replaced by a local process; the request policy is the real one."""

    def __init__(self):
        self.runs = []

    def execute(self, *, repository, spec):
        return ExecutionReport(True, (), 'ok')

    def _run(self, repository, argv, build_id, profile='default'):
        validate_snapshot(repository)
        validate_command(argv, build_id=build_id, profile=profile, repository=repository)
        self.runs.append((argv, profile))
        with tempfile.TemporaryDirectory() as root:
            for path, text in repository.items():
                target = Path(root) / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text, encoding='utf-8')
            env = dict(os.environ, OMNI_CHROMIUM=CHROMIUM)
            # Its own group: on a timeout the whole probe, and not only its first process, is taken down (review of #664, S1).
            proc = subprocess.Popen([sys.executable, *argv[1:]], cwd=root, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    text=True, env=env, start_new_session=True)
            try:
                stdout, stderr = proc.communicate(timeout=CF.WALL_SECONDS + 60)
            except subprocess.TimeoutExpired:
                stop_the_probe_group(proc)
                raise
        return {'returncode': proc.returncode, 'stdout': stdout, 'stderr': stderr}


def walk(repo, mode='warn', brief=BRIEF, criteria=()):
    gate = CF.ClickFlowExecutor(LocalBrowserSandbox(), mode, CF.Facts(brief))
    spec = SimpleNamespace(acceptance=tuple(criteria))
    return gate, gate.execute(repository=repo, spec=spec)


def codes(gate):
    return {f['code'] for f in gate.last_check['findings']}


_CACHE: dict = {}


CRITERIA = (AcceptanceCriterion('AC1', 'R1', 'כפתור "הזמינו שולחן" מזמין שולחן'),
            AcceptanceCriterion('AC2', 'R1', 'העמוד מציג את שעות הפתיחה'),
            AcceptanceCriterion('AC3', 'R1', 'אפשר להתקשר 050-1234567'))


def walked(name, repo, mode='warn', views=None, limits=None, brief=BRIEF):
    """One walk (a real browser run per viewport) per page, mode, viewports, limits and request. `views` names the viewports
    ('phone', 'desktop'); `limits` narrows CF.LIMITS (a small page, a small cap)."""
    key = (name, mode, tuple(views or ()), tuple(sorted((limits or {}).items())), brief)
    if key not in _CACHE:
        chosen = {v: CF.VIEWPORTS[v] for v in (views or CF.VIEWPORTS)}
        with mock.patch.object(CF, 'VIEWPORTS', chosen), mock.patch.dict(CF.LIMITS, limits or {}):
            _CACHE[key] = walk(repo, mode, brief=brief, criteria=CRITERIA)
    return _CACHE[key]


def promise(gate, pid):
    return next((p for p in gate.last_check['promises'] if p['promise'] == pid), None)


def finding_wheres(gate, code):
    return {f['where'] for f in gate.last_check['findings'] if f['code'] == code}


def not_run_whys(gate):
    return ' | '.join(str(n.get('why')) for n in gate.last_check['not_run'])


@unittest.skipUnless(HAVE_BROWSER, 'NOT_RUN: no local Chromium and Playwright')
@unittest.skipIf(os.environ.get('OMNI_M4_ACCEPTANCE_W_NESTED') == '1', 'real browser: run once in the main suite')
class RealClicksInARealBrowser(unittest.TestCase):
    def test_a_page_whose_every_action_works_passes_on_the_phone_and_the_computer(self):
        gate, report = walked('good', GOOD)
        self.assertEqual((gate.last_check['status'], gate.last_check['findings']), ('pass', []), gate.last_check)
        self.assertTrue(report.passed)
        self.assertEqual([p for _, p in gate._inner.runs], ['browser', 'browser'])
        counts = gate.last_check['counts']
        self.assertEqual(counts['fail'], 0)
        self.assertGreaterEqual(counts['pass'], 14)      # 2 widths: the menu, its two links, the anchors, 3 contacts, 2 buttons, the form

    def test_a_link_inside_a_menu_is_reached_through_its_button(self):
        gate, _ = walked('good', GOOD)
        passed = [p['promise'] for p in gate.last_check['promises'] if p['status'] == 'pass']
        self.assertIn('phone:a:עלינו:/about', passed)
        self.assertIn('phone:a:התפריט שלנו:#sec-menu', passed)

    def test_each_kind_of_effect_is_seen_on_the_working_page(self):
        gate, _ = walked('good', GOOD)
        effects = {p['promise']: set(p.get('effects') or ()) for p in gate.last_check['promises'] if p['status'] == 'pass'}
        self.assertIn('toggle', effects['desktop:button:תפריט:'])
        self.assertIn('hash', effects['desktop:a:צרו קשר:#contact'])
        self.assertIn('mutation', effects['desktop:button:עוד מנות:'])
        self.assertIn('external', effects['desktop:a:וואטסאפ:https://wa.me/972501234567?text=%D7%94%D7%99%D7%99'])
        self.assertIn('mutation', effects['desktop:form:שלחו:'])

    def test_every_fault_of_a_dead_page_is_found_with_its_code(self):
        gate, report = walked('bad', BAD)
        self.assertEqual(codes(gate), {'FLOW_DEAD_LINK', 'FLOW_ANCHOR_MISSING', 'FLOW_LINK_BROKEN', 'FLOW_DEAD_BUTTON',
                                       'FLOW_MENU_DEAD', 'FLOW_FORM_NO_ACTION', 'FLOW_CONTACT_MISMATCH',
                                       'FLOW_CONTACT_MISSING'})
        self.assertTrue(report.passed)                     # warn: the build goes on
        self.assertEqual((gate.last_check['status'], gate.last_check['mode']), ('fail', 'warn'))

    def test_each_finding_names_the_thing_it_is_about(self):
        gate, _ = walked('bad', BAD)
        by = {(f['code'], f['where']) for f in gate.last_check['findings']}
        self.assertIn(('FLOW_ANCHOR_MISSING', 'a "על המקום" (#nowhere)'), by)
        self.assertIn(('FLOW_LINK_BROKEN', 'a "מבצעים" (/missing)'), by)
        self.assertIn(('FLOW_DEAD_BUTTON', 'button "הזמינו שולחן"'), by)
        self.assertIn(('FLOW_DEAD_LINK', 'a "הזמינו עכשיו" (#)'), by)
        self.assertIn(('FLOW_MENU_DEAD', 'button "תפריט"'), by)
        mail = [f for f in gate.last_check['findings']
                if f['code'] == 'FLOW_CONTACT_MISSING' and 'hello@cafe.example' in f['where']]
        self.assertEqual(len(mail), 1)
        self.assertIn('wrote', mail[0]['source'])           # the customer's own words are the source

    def test_a_form_that_reloads_the_page_is_not_a_form_that_sends(self):
        gate, _ = walked('bad', BAD)
        [f] = [f for f in gate.last_check['findings'] if f['code'] == 'FLOW_FORM_NO_ACTION']
        self.assertIn('reloaded', f['why'])

    def test_a_wrong_phone_is_a_mismatch_and_the_approved_one_is_missing(self):
        gate, _ = walked('bad', BAD)
        mism = [f for f in gate.last_check['findings'] if f['code'] == 'FLOW_CONTACT_MISMATCH']
        self.assertEqual({f['where'] for f in mism},
                         {'a "התקשרו" (tel:+972521111111)', 'a "וואטסאפ" (https://wa.me/972521111111)'})
        missing = {f['where'] for f in gate.last_check['findings'] if f['code'] == 'FLOW_CONTACT_MISSING'}
        self.assertIn(f'phone {PHONE}', missing)
        self.assertIn('WhatsApp', missing)

    def test_block_mode_fails_the_round_with_one_failure_per_code_the_repairer_can_act_on(self):
        gate, report = walked('bad', BAD, 'block')
        self.assertFalse(report.passed)
        ids = {f.acceptance_id for f in report.failures}
        self.assertEqual(ids, {CF.ACCEPTANCE_PREFIX + c for c in codes(gate)})
        text = ' '.join(f.message for f in report.failures)
        self.assertIn('aria-controls', text)
        self.assertIn('href="#"', text)

    def test_a_finding_is_attributed_only_to_the_criterion_that_names_it(self):
        gate, _ = walked('bad', BAD)
        att = gate.last_check['attribution']
        findings = gate.last_check['findings']
        named = {cid: sorted({findings[i]['code'] for i in idx}) for cid, idx in att.items() if cid != 'unattributed'}
        self.assertEqual(named['AC1'], ['FLOW_DEAD_BUTTON'])
        self.assertEqual(named['AC3'], ['FLOW_CONTACT_MISSING'])
        self.assertNotIn('AC2', named)                      # a criterion nothing names is not charged with anything
        self.assertTrue(att['unattributed'])


def browser_case(cls):
    cls = unittest.skipUnless(HAVE_BROWSER, 'NOT_RUN: no local Chromium and Playwright')(cls)
    return unittest.skipIf(os.environ.get('OMNI_M4_ACCEPTANCE_W_NESTED') == '1', 'real browser: run once in the main suite')(cls)


@browser_case
class RealClicksInARealBrowserBelowTheFold(unittest.TestCase):
    """B1: Playwright scrolls an element into view before it clicks it; that scroll is the probe's, not the page's."""

    def test_a_dead_button_a_dead_form_and_a_hash_link_below_the_fold_are_found_at_both_widths(self):
        gate, _ = walked('long', LONG)
        self.assertEqual(finding_wheres(gate, 'FLOW_DEAD_BUTTON'), {'button "כפתור מת למטה"'})
        self.assertEqual(finding_wheres(gate, 'FLOW_FORM_NO_ACTION'), {'form "שלחו מת"'})
        self.assertEqual(finding_wheres(gate, 'FLOW_DEAD_LINK'), {'a "קישור ריק למטה" (#)'})
        for view in ('phone', 'desktop'):
            self.assertEqual(promise(gate, f'{view}:button:כפתור מת למטה:')['status'], 'fail', view)
            self.assertEqual(promise(gate, f'{view}:form:שלחו מת:')['status'], 'fail', view)
            self.assertEqual(promise(gate, f'{view}:a:קישור ריק למטה:#')['status'], 'fail', view)

    def test_a_working_action_below_the_fold_passes_for_its_own_effect_and_not_for_the_probes_scroll(self):
        gate, _ = walked('long', LONG)
        for view in ('phone', 'desktop'):
            live = promise(gate, f'{view}:button:כפתור חי למטה:')
            self.assertEqual(live['status'], 'pass', view)
            self.assertIn('mutation', live['effects'])
            self.assertNotIn('scroll', live['effects'], view)
            top = promise(gate, f'{view}:a:חזרה למעלה:#top')
            self.assertEqual(top['status'], 'pass', view)
            self.assertIn('hash', top['effects'])


@browser_case
class RealClicksInARealBrowserWhenThePageSettles(unittest.TestCase):
    """B2 and I1: a page that renders its buttons late is waited for (bounded, recorded); one that shows nothing is NOT_RUN;
    one that changes by itself gives the same answer at every width, and never a pass for a dead button."""

    def test_a_page_with_no_action_at_all_is_not_run_and_never_a_pass(self):
        gate, report = walked('static', STATIC, views=['phone'], brief=NOFACTS)
        self.assertEqual(gate.last_check['status'], 'NOT_RUN')
        self.assertIn('nothing was clicked', gate.last_check['reason'])
        self.assertEqual(gate.last_check['counts'], {'pass': 0, 'fail': 0, 'not_run': 0, 'external': 0})
        self.assertEqual(gate.last_check['enumerated'], {'phone': 0})
        self.assertTrue(report.passed)

    def test_buttons_a_script_adds_after_the_load_are_waited_for_and_clicked(self):
        gate, _ = walked('delayed', DELAYED, views=['phone'], brief=NOFACTS)
        self.assertEqual(finding_wheres(gate, 'FLOW_DEAD_BUTTON'), {'button "כפתור מת מאוחר"'})
        self.assertEqual(promise(gate, 'phone:button:כפתור חי מאוחר:')['status'], 'pass')
        [page] = gate.last_check['walk']['phone']['pages']
        self.assertGreaterEqual(page['waited_for_actions_ms'], 1000)             # recorded, with the bound
        self.assertEqual(gate.last_check['walk']['phone']['settle_limit_ms'], CF.SETTLE_MAX_MS)
        self.assertGreaterEqual(gate.last_check['enumerated']['phone'], 3)

    def test_a_handler_slower_than_the_first_window_is_waited_for_up_to_its_bound(self):
        gate, _ = walked('delayed', DELAYED, views=['phone'], brief=NOFACTS)
        self.assertEqual(promise(gate, 'phone:button:כפתור איטי:')['status'], 'pass')

    def _same_answer_at_every_width(self, name, page, dead, live):
        gate, _ = walked(name, page, brief=NOFACTS)
        for view in ('phone', 'desktop'):
            self.assertEqual(promise(gate, f'{view}:button:{dead}:')['status'], 'not_run', view)
            self.assertEqual(promise(gate, f'{view}:button:{live}:')['status'], 'pass', view)
        self.assertEqual(gate.last_check['findings'], [])
        self.assertIn('changes by itself', not_run_whys(gate))

    def test_a_ticker_beside_a_dead_button_is_not_run_at_both_widths(self):
        self._same_answer_at_every_width('ticker', TICKER, 'כפתור מת ליד שעון', 'כפתור חי ליד שעון')

    def test_a_carousel_beside_a_dead_button_is_not_run_at_both_widths(self):
        self._same_answer_at_every_width('carousel', CAROUSEL, 'כפתור מת ליד קרוסלה', 'כפתור חי ליד קרוסלה')


@browser_case
class RealClicksInARealBrowserLinksAndForms(unittest.TestCase):
    """I2, I3, I4: what the click really led to, the pages beyond `/`, the page's own errors, the duplicates and the caps."""

    def test_a_link_that_leaves_the_product_is_external_not_followed_and_never_a_pass(self):
        gate, _ = walked('links', LINKS, views=['phone'])
        self.assertEqual(promise(gate, 'phone:a:אינסטגרם:https://www.instagram.com/cafe')['status'], 'external')
        self.assertEqual([e['action'] for e in gate.last_check['external_not_followed']], ['אינסטגרם'])
        self.assertGreaterEqual(gate.last_check['counts']['external'], 1)

    def test_the_products_own_server_under_another_name_is_not_external(self):
        gate, _ = walked('links', LINKS, views=['phone'])
        own = promise(gate, f'phone:a:עלינו דרך localhost:http://localhost:{PORT}/about')
        self.assertEqual(own['status'], 'pass')
        self.assertNotIn('external', own['effects'])

    def test_a_link_in_a_new_window_to_a_missing_page_and_a_page_that_crashes_are_broken_links(self):
        gate, _ = walked('links', LINKS, views=['phone'])
        self.assertEqual(finding_wheres(gate, 'FLOW_LINK_BROKEN'),
                         {'a "מבצעים בחלון חדש" (/missing)', 'a "עמוד שמתרסק" (/boom)'})
        why = {f['where']: f['why'] for f in gate.last_check['findings'] if f['code'] == 'FLOW_LINK_BROKEN'}
        self.assertIn('500', why['a "עמוד שמתרסק" (/boom)'])

    def test_a_form_whose_request_fails_is_not_a_form_that_sends(self):
        gate, _ = walked('links', LINKS, views=['phone'])
        [bad] = [f for f in gate.last_check['findings'] if f['where'] == 'form "שלחו כשל"']
        self.assertEqual(bad['code'], 'FLOW_FORM_NO_ACTION')
        self.assertIn('404', bad['why'])
        ok = promise(gate, 'phone:form:שלחו תקין:')
        self.assertEqual(ok['status'], 'pass')
        self.assertIn('request', ok['effects'])

    def test_a_get_form_that_reloads_the_same_page_is_dead_and_one_that_shows_results_is_not(self):
        gate, _ = walked('links', LINKS, views=['phone'])
        [dead] = [f for f in gate.last_check['findings'] if f['where'] == 'form "חפשו כאן"']
        self.assertIn('reloaded', dead['why'])
        self.assertEqual(promise(gate, 'phone:form:חפשו תוצאות:')['status'], 'pass')

    def test_the_pages_own_script_error_is_a_finding_about_the_product_not_a_probe_failure(self):
        gate, _ = walked('links', LINKS, views=['phone'])
        [f] = [f for f in gate.last_check['findings'] if f['code'] == 'FLOW_PAGE_ERROR']
        self.assertIn('undefinedThing', f['why'])
        self.assertNotIn('probe stopped', not_run_whys(gate))
        self.assertEqual(gate.last_check['status'], 'fail')

    def test_the_pages_the_home_page_links_to_are_walked_and_the_ones_that_answer_an_error_are_named(self):
        gate, _ = walked('links', LINKS, views=['phone'])
        self.assertEqual(promise(gate, 'phone:/about:a:חזרה:/')['status'], 'pass')
        left = {n['page']: n['why'] for n in gate.last_check['walk']['phone']['left_out']}
        self.assertIn('404', left['/missing'])
        self.assertIn('500', left['/boom'])

    def test_a_hash_router_link_that_changed_the_page_is_a_route_and_one_that_changed_only_the_hash_is_not(self):
        gate, _ = walked('misc', MISC, views=['phone'], brief=NOFACTS)
        self.assertEqual(promise(gate, 'phone:a:תפריט הנתב:#/menu')['status'], 'pass')
        self.assertEqual(finding_wheres(gate, 'FLOW_ANCHOR_MISSING'), {'a "נתיב שלא קיים" (#/ghost)'})

    def test_two_buttons_with_the_same_words_are_two_actions_and_a_disabled_one_is_named(self):
        gate, _ = walked('misc', MISC, views=['phone'], brief=NOFACTS)
        self.assertEqual(finding_wheres(gate, 'FLOW_DEAD_BUTTON'), {'button "הזמינו"', 'button "הזמינו" #2'})
        [off] = [n for n in gate.last_check['not_clicked'] if n['text'] == 'שלחו כבוי']
        self.assertIn('disabled', off['why'])
        self.assertIsNone(promise(gate, 'phone:button:שלחו כבוי:'))

    def test_a_get_form_on_a_page_that_answers_its_query_with_other_text_is_a_search_and_not_a_reload(self):
        gate, _ = walked('find', FIND, views=['phone'], brief=NOFACTS)          # same path, a query, other text
        self.assertEqual(promise(gate, 'phone:/find:form:חפשו בעמוד:')['status'], 'pass')
        self.assertEqual(gate.last_check['findings'], [])

    def test_at_the_default_cap_the_pages_left_out_are_named(self):
        gate, _ = walked('many', MANYPAGES, views=['phone'], brief=NOFACTS)     # no narrowed limits: the real cap
        left = {n['page']: n['why'] for n in gate.last_check['walk']['phone']['left_out']}
        self.assertEqual(set(left), {'/p4', '/p5'})
        self.assertIn(f'more than {CF.MAX_PAGES} pages', left['/p4'])
        self.assertEqual(promise(gate, 'phone:/p3:a:חזרה:/')['status'], 'pass')
        self.assertEqual(gate.last_check['status'], 'partial')

    def test_a_click_whose_result_cannot_be_read_is_not_run_and_never_assumed_to_be_a_navigation(self):
        gate, _ = walked('misc', MISC, views=['phone'], brief=NOFACTS)
        self.assertEqual(promise(gate, 'phone:button:מוחק את מצבו:')['status'], 'not_run')
        self.assertIn('could not be read', not_run_whys(gate))

    def test_what_a_cap_cut_and_the_pages_not_walked_are_named_never_dropped(self):
        gate, _ = walked('caps', CAPS, views=['phone'], limits={'max_enum': 3, 'max_actions': 2, 'max_pages': 2}, brief=NOFACTS)
        self.assertEqual(gate.last_check['status'], 'partial')
        why = not_run_whys(gate)
        self.assertIn('more than 3 elements', why)
        self.assertIn('action limit', why)
        self.assertIn('more than 2 pages', why)
        pages = {n['promise'] for n in gate.last_check['not_run'] if n['promise'].startswith('page ')}
        self.assertEqual(pages, {'page /p1', 'page /p2', 'page /p3'})

    def test_an_action_that_did_nothing_on_a_page_that_lost_a_script_is_not_run_and_the_script_is_named(self):
        gate, _ = walked('blocked', BLOCKED, views=['phone'], brief=NOFACTS)
        self.assertEqual(promise(gate, 'phone:button:כפתור שתלוי בספרייה:')['status'], 'not_run')
        self.assertEqual(gate.last_check['findings'], [])
        self.assertIn('cdn.example.com', not_run_whys(gate))
        [load] = gate.last_check['walk']['phone']['blocked_on_load']
        self.assertEqual((load['type'], load['url']), ('script', 'https://cdn.example.com/lib.js'))


class ASquatterOnTheProductsPortIsNotTheProduct(unittest.TestCase):
    """2026-12-04: a page with no action at all read 'partial' instead of NOT_RUN. Root cause: an app.py left behind by an
    earlier run (parent gone, cwd deleted, pid 19565 with PORT=18491, three hours old) still listened on the fixture's port.
    The probe started its own server, which failed to bind, and its readiness check passed against the OLD server, so the walk
    judged another page (the ticker page's two buttons: one pass, one not_run) and the verdict leaned to a pass. The probe
    now looks before it starts: a port that already answers is not the product's, said, and the viewport is NOT_RUN.
    Runs the real probe script with no browser: it must stop before it needs one."""

    def _run_probe(self, listener_on_port):
        import socket
        import threading
        import http.server
        probe_dir = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__('shutil').rmtree(probe_dir, ignore_errors=True))
        with socket.socket() as probe_socket:
            probe_socket.bind(('127.0.0.1', 0))
            port = probe_socket.getsockname()[1]
        (probe_dir / '.omni').mkdir()
        # The product the probe would start, if it were let to: it answers with a page that has a button.
        (probe_dir / 'app.py').write_text(
            'import os\nfrom http.server import BaseHTTPRequestHandler, HTTPServer\n'
            'class H(BaseHTTPRequestHandler):\n'
            '    def do_GET(self):\n'
            '        self.send_response(200); self.end_headers(); self.wfile.write(b"<button>x</button>")\n'
            'HTTPServer(("127.0.0.1", int(os.environ["PORT"])), H).serve_forever()\n')
        (probe_dir / '.omni' / 'project.json').write_text(json.dumps(
            {'schema_version': 2, 'runtime': 'python:3.11-slim', 'start': [sys.executable, 'app.py'], 'port': port, 'health_path': '/'}))
        squatter = None
        if listener_on_port:
            squatter = http.server.HTTPServer(('127.0.0.1', port), http.server.SimpleHTTPRequestHandler)
            threading.Thread(target=squatter.serve_forever, daemon=True).start()
            self.addCleanup(squatter.server_close)
            self.addCleanup(squatter.shutdown)
        done = subprocess.run([sys.executable, '-c', CF._probe_source(), 'phone'], cwd=probe_dir, capture_output=True,
                              text=True, timeout=120, env={**os.environ, 'OMNI_SCRATCH_DIR': str(probe_dir), 'OMNI_CHROMIUM': CHROMIUM})
        measurement = CF.parse(done.stdout)
        self.assertIsNotNone(measurement, done.stdout[-500:] + done.stderr[-500:])
        return measurement

    def test_a_port_that_already_answers_is_not_started_over_and_not_judged(self):
        m = self._run_probe(listener_on_port=True)
        self.assertFalse(m['started'])
        self.assertEqual(m['actions'], [])
        self.assertTrue(any('already answers' in e for e in m['errors']), m['errors'])
        verdict = CF.judge({'phone': m}, CF.Facts('x'))
        self.assertEqual(verdict['status'], 'NOT_RUN')
        self.assertIn('already answers', json.dumps(verdict['not_run']))

    def _probe_with_a_forking_server(self):
        """A probe in its own group, started and left running: its server forks a child. Returns (probe, server pid, child pid)."""
        import socket
        import time
        probe_dir = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__('shutil').rmtree(probe_dir, ignore_errors=True))
        with socket.socket() as probe_socket:
            probe_socket.bind(('127.0.0.1', 0))
            port = probe_socket.getsockname()[1]
        (probe_dir / '.omni').mkdir()
        (probe_dir / 'app.py').write_text(
            'import os, subprocess, sys\nfrom http.server import BaseHTTPRequestHandler, HTTPServer\n'
            'child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])\n'
            'open(os.path.join(os.environ["DATA_DIR"], "pids"), "w").write("%d %d" % (os.getpid(), child.pid))\n'
            'class H(BaseHTTPRequestHandler):\n'
            '    def do_GET(self):\n'
            '        self.send_response(200); self.end_headers(); self.wfile.write(b"<button>x</button>")\n'
            'HTTPServer(("127.0.0.1", int(os.environ["PORT"])), H).serve_forever()\n')
        (probe_dir / '.omni' / 'project.json').write_text(json.dumps(
            {'schema_version': 2, 'runtime': 'python:3.11-slim', 'start': [sys.executable, 'app.py'], 'port': port, 'health_path': '/'}))
        probe = subprocess.Popen([sys.executable, '-c', CF._probe_source(), 'phone'], cwd=probe_dir, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, start_new_session=True,
                                 env={**os.environ, 'OMNI_SCRATCH_DIR': str(probe_dir), 'OMNI_CHROMIUM': CHROMIUM})

        def reap():
            try:
                os.killpg(probe.pid, signal.SIGKILL)
            except OSError:
                pass
            probe.communicate()
        self.addCleanup(reap)
        pids_file = probe_dir / 'pids'
        for _ in range(120):
            if pids_file.exists() and len(pids_file.read_text().split()) == 2:
                break
            time.sleep(0.25)
        else:
            self.fail('the probe never started its server')
        server, child = (int(x) for x in pids_file.read_text().split())
        self.addCleanup(lambda: [self._kill(p) for p in (server, child)])
        return probe, server, child

    @staticmethod
    def _kill(pid):
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass

    def _gone(self, pid, seconds=10):
        import time
        # A file of this very process, not just a directory: an empty /proc (procfs not mounted) would read every live process as
        # gone (review of #664, F2).
        self.assertTrue(Path(f'/proc/{os.getpid()}/stat').is_file(),
                        'this check reads /proc/<pid>/stat: without it a live process would read as gone')
        for _ in range(int(seconds * 4)):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return True
            try:                                   # a zombie of this test's own child is not alive either
                if Path(f'/proc/{pid}/stat').read_text().split(')')[-1].split()[0] == 'Z':
                    return True
            except (FileNotFoundError, ProcessLookupError):
                return True                        # only these mean "gone"; any other error fails the test loudly (review of #664, SF2)
            time.sleep(0.25)
        return False

    def test_a_signal_to_the_probes_group_takes_its_server_and_the_servers_child_with_it(self):
        """S1 of the review of #664: the server runs in its own session, so `kill -TERM -- -pgid` of the probe's group
        never reached it. The probe's own handler now stops the server's group first."""
        probe, server, child = self._probe_with_a_forking_server()
        os.killpg(probe.pid, signal.SIGTERM)
        self.assertTrue(self._gone(server), f'server pid {server} still alive after the probe was signalled')
        self.assertTrue(self._gone(child), f'the server\'s child pid {child} still alive')

    def test_a_probe_that_is_killed_outright_does_not_leave_its_server(self):
        """SIGKILL gives the probe no handler: the kernel ends the server (PR_SET_PDEATHSIG; the sandbox and CI are Linux). Only the
        server itself: its child is NOT covered on this path (the runner's timeout path sends SIGTERM first, see the next test)."""
        probe, server, child = self._probe_with_a_forking_server()
        os.kill(probe.pid, signal.SIGKILL)
        self.assertTrue(self._gone(server), f'server pid {server} outlived a killed probe')

    def test_the_runners_timeout_path_takes_the_probes_server_and_the_servers_child_with_it(self):
        """SF1 of the review of #664: the runner used to SIGKILL the probe's group, which left a forking server's child running
        (a reloader's serving child holds the port). It now sends SIGTERM first so the probe's handler cleans the server's group."""
        probe, server, child = self._probe_with_a_forking_server()
        stop_the_probe_group(probe)
        self.assertTrue(self._gone(server), f'server pid {server} outlived the runner\'s timeout path')
        self.assertTrue(self._gone(child), f'the server\'s child pid {child} outlived the runner\'s timeout path')

    def test_the_real_runner_takes_a_forking_server_down_when_its_wall_clock_runs_out(self):
        """F1 of the delta review of #664: the call site of the timeout path (`LocalBrowserSandbox._run`, the `except
        TimeoutExpired` branch) is walked end to end with a short wall: a probe whose server never answers (and forked a child)
        is still running when `communicate` times out, and the runner must leave neither the server nor its child behind. No
        browser is needed: the probe waits for a health answer that never comes."""
        import shutil
        scratch = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(scratch, ignore_errors=True))
        app = ('import os, subprocess, sys, time\n'
               'child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])\n'
               'open(os.path.join(os.environ["DATA_DIR"], "pids"), "w").write("%d %d" % (os.getpid(), child.pid))\n'
               'time.sleep(600)\n')
        repo = {'app.py': app, '.omni/project.json': json.dumps(
            {'schema_version': 2, 'runtime': 'python:3.11-slim', 'start': [sys.executable, 'app.py'], 'port': _free_port(),
             'health_path': '/'})}
        staged, argv = CF.staged_script(repo, 'click_flow', CF._probe_source(), 'phone')
        self.addCleanup(lambda: [self._kill(int(p)) for p in (scratch / 'pids').read_text().split()]
                        if (scratch / 'pids').exists() else None)
        with mock.patch.object(CF, 'WALL_SECONDS', -55), mock.patch.dict(os.environ, {'OMNI_SCRATCH_DIR': str(scratch)}):
            with self.assertRaises(subprocess.TimeoutExpired):        # the wall is 5 s: the probe is still waiting for its server
                LocalBrowserSandbox()._run(staged, argv, 'click-flow-phone', profile='browser')
        pids = (scratch / 'pids').read_text().split()
        self.assertEqual(len(pids), 2, 'the probe never started its server before the wall ran out')
        server, child = (int(x) for x in pids)
        self.assertTrue(self._gone(server), f'server pid {server} outlived the runner\'s wall-clock kill')
        self.assertTrue(self._gone(child), f'the server\'s child pid {child} outlived the runner\'s wall-clock kill')

    @browser_case
    def test_a_server_that_forked_leaves_no_process_behind(self):
        """N3 of the review of #664: the probe started the server in its own process but not its own group, so a server that
        forked (a worker, a reloader) outlived the run: the source of the leftover app.py that held port 18491 for hours."""
        import socket
        import time
        probe_dir = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__('shutil').rmtree(probe_dir, ignore_errors=True))
        with socket.socket() as probe_socket:
            probe_socket.bind(('127.0.0.1', 0))
            port = probe_socket.getsockname()[1]
        (probe_dir / '.omni').mkdir()
        (probe_dir / 'app.py').write_text(
            'import os, subprocess, sys\nfrom http.server import BaseHTTPRequestHandler, HTTPServer\n'
            'child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])\n'
            'open(os.path.join(os.environ["DATA_DIR"], "grandchild.pid"), "w").write(str(child.pid))\n'
            'class H(BaseHTTPRequestHandler):\n'
            '    def do_GET(self):\n'
            '        self.send_response(200); self.end_headers(); self.wfile.write(b"<button>x</button>")\n'
            'HTTPServer(("127.0.0.1", int(os.environ["PORT"])), H).serve_forever()\n')
        (probe_dir / '.omni' / 'project.json').write_text(json.dumps(
            {'schema_version': 2, 'runtime': 'python:3.11-slim', 'start': [sys.executable, 'app.py'], 'port': port, 'health_path': '/'}))
        subprocess.run([sys.executable, '-c', CF._probe_source(), 'phone'], cwd=probe_dir, capture_output=True, text=True,
                       timeout=120, env={**os.environ, 'OMNI_SCRATCH_DIR': str(probe_dir), 'OMNI_CHROMIUM': CHROMIUM})
        pid = int((probe_dir / 'grandchild.pid').read_text())
        for _ in range(20):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            time.sleep(0.25)
        else:
            os.kill(pid, 9)
            self.fail(f'the server forked a process (pid {pid}) and it outlived the probe')

    @browser_case
    def test_a_free_port_starts_the_product_as_before(self):
        m = self._run_probe(listener_on_port=False)
        self.assertTrue(m['started'], m['errors'])


class TheClickFlowControlsRunTheSquatterSpecToo(unittest.TestCase):
    """S2 of the review of #664: run_negative_controls.py selects specs by file-name prefix, so the click-flow controls step of
    browser-python.yml already runs click_flow_port_squatter.json; a step of its own ran NC2 twice. This holds the selection."""

    def test_the_click_flow_step_selects_the_squatter_spec_and_its_browser_control(self):
        import yaml
        root = Path(__file__).resolve().parents[1]
        wf = yaml.safe_load((root / '.github/workflows/browser-python.yml').read_text(encoding='utf-8'))
        runs = [s.get('run', '') for s in wf['jobs']['click-flow-controls']['steps']]
        step = [r for r in runs if 'run_negative_controls.py click_flow' in r]
        self.assertEqual(len(step), 1, runs)
        prefix = step[0].split('run_negative_controls.py')[1].split()[0]
        self.assertEqual(prefix, 'click_flow')
        names = sorted(p.name for p in (root / 'tests/negative_controls').glob('*.json') if p.name.startswith(prefix))
        self.assertIn('click_flow_port_squatter.json', names)
        spec = json.loads((root / 'tests/negative_controls/click_flow_port_squatter.json').read_text(encoding='utf-8'))
        nc2 = next(c for c in spec['controls'] if c['id'] == 'NC2')
        self.assertEqual(nc2.get('envs'), ['browser'])
        for job in wf['jobs'].values():                       # and no second step runs the same spec by its own name
            for s in job['steps']:
                self.assertNotIn('click_flow_port_squatter', s.get('run', ''))


class WithoutABrowser(unittest.TestCase):
    """The judging, on the records the probe produces."""
    FACTS = CF.Facts(BRIEF)

    def judge(self, **r):
        return CF.judge_action({'tag': 'a', 'text': 'x', 'effects': [], **r}, self.FACTS, 'desktop')

    def code(self, **r):
        out = self.judge(**r)
        return out['finding']['code'] if out['status'] == 'fail' else out['status']

    def test_the_facts_are_read_from_the_approved_request(self):
        self.assertEqual(self.FACTS.phones.keys(), {PHONE})
        self.assertEqual(self.FACTS.emails.keys(), {'hello@cafe.example'})
        self.assertTrue(self.FACTS.whatsapp)
        self.assertFalse(CF.Facts('דף נחיתה לקפה').whatsapp)

    def test_a_link_that_changes_nothing_is_dead(self):
        self.assertEqual(self.code(href='#'), 'FLOW_DEAD_LINK')
        self.assertEqual(self.code(href='javascript:void(0)'), 'FLOW_DEAD_LINK')
        self.assertEqual(self.code(href='#', effects=['mutation']), 'pass')

    def test_anchors(self):
        missing, hidden = {'exists': False, 'visible': False}, {'exists': True, 'visible': False}
        shown = {'exists': True, 'visible': True}
        self.assertEqual(self.code(href='#a', anchor='a', anchor_state=missing), 'FLOW_ANCHOR_MISSING')
        self.assertEqual(self.code(href='#a', anchor='a', anchor_state=hidden), 'FLOW_ANCHOR_MISSING')
        self.assertEqual(self.code(href='#a', anchor='a', anchor_state=shown, effects=['hash']), 'pass')
        self.assertEqual(self.code(href='#a', anchor='a', anchor_state=shown, prevented=True), 'FLOW_DEAD_LINK')

    def test_internal_links(self):
        gone, fine = [{'path': '/x', 'status': 404}], [{'path': '/x', 'status': 200}]
        self.assertEqual(self.code(href='/x', same_origin=True, effects=['navigation'], navs=gone), 'FLOW_LINK_BROKEN')
        self.assertEqual(self.code(href='/x', same_origin=True, effects=['navigation'], navs=fine), 'pass')
        self.assertEqual(self.code(href='/x', same_origin=True), 'FLOW_DEAD_LINK')

    def test_contacts_are_compared_with_the_approved_facts(self):
        self.assertEqual(self.code(href='tel:050-123-4567'), 'pass')
        self.assertEqual(self.code(href='tel:0521111111'), 'FLOW_CONTACT_MISMATCH')
        self.assertEqual(self.code(href='https://wa.me/972501234567', effects=['external']), 'pass')
        self.assertEqual(self.code(href='https://wa.me/972529999999', effects=['external']), 'FLOW_CONTACT_MISMATCH')
        self.assertEqual(self.code(href='mailto:hello@cafe.example'), 'pass')
        self.assertEqual(self.code(href='mailto:other@x.co'), 'FLOW_CONTACT_MISMATCH')
        self.assertEqual(self.code(href='tel:050-123-4567', prevented=True), 'FLOW_DEAD_LINK')

    def test_a_contact_link_the_request_never_gave_is_a_mismatch_with_no_approved_fact_at_all(self):
        facts = CF.Facts('דף נחיתה לקפה')                       # the module's rule: every tel:, mailto: and WhatsApp link
        for href in ('tel:0501234567', 'mailto:me@x.co', 'https://wa.me/972501234567'):    # must point at an approved fact
            out = CF.judge_action({'tag': 'a', 'text': 'x', 'href': href, 'effects': []}, facts, 'phone')
            self.assertEqual((out['status'], out['finding']['code']), ('fail', 'FLOW_CONTACT_MISMATCH'), href)
            self.assertIn('none', out['finding']['why'])

    def test_a_whatsapp_link_that_names_no_phone_is_not_run_and_never_a_pass(self):
        for href in ('https://wa.me/?text=hi', 'https://api.whatsapp.com/send?text=hi'):
            out = CF.judge_action({'tag': 'a', 'text': 'x', 'href': href, 'effects': ['external']}, self.FACTS, 'phone')
            self.assertEqual(out['status'], 'not_run', href)

    def test_whatsapp_is_asked_for_only_when_the_request_does_not_refuse_it(self):
        for text in ('טלפון ו-WhatsApp: 050-1234567', 'נא להוסיף כפתור וואטסאפ', 'Contact us on WhatsApp'):
            self.assertTrue(CF.Facts(text).whatsapp, text)
        for text in ('בלי וואטסאפ', 'אנחנו לא עובדים עם וואטסאפ', 'ללא כפתור וואטסאפ בבקשה', 'no WhatsApp please', 'بدون واتساب'):
            self.assertFalse(CF.Facts(text).whatsapp, text)
        self.assertTrue(CF.Facts('בלי וואטסאפ. אבל כן: וואטסאפ ל-050-1234567').whatsapp)   # a later, affirmative mention

    def test_buttons_and_menus(self):
        self.assertEqual(self.code(tag='button'), 'FLOW_DEAD_BUTTON')
        self.assertEqual(self.code(tag='button', effects=['mutation']), 'pass')
        self.assertEqual(self.code(tag='button', unclickable='a banner covers it', covered=True), 'FLOW_DEAD_BUTTON')
        self.assertEqual(self.code(tag='button', toggle=True), 'FLOW_MENU_DEAD')
        self.assertEqual(self.code(tag='button', toggle=True, ctl_exists=False, effects=['mutation']), 'FLOW_MENU_DEAD')
        self.assertEqual(self.code(tag='button', toggle=True, ctl_exists=True, effects=['toggle']), 'pass')

    def test_forms(self):
        self.assertEqual(self.code(tag='form', effects=['reload']), 'FLOW_FORM_NO_ACTION')
        self.assertEqual(self.code(tag='form'), 'FLOW_FORM_NO_ACTION')
        self.assertEqual(self.code(tag='form', effects=['mutation']), 'pass')
        self.assertEqual(self.code(tag='form', effects=['navigation'], navs=[{'path': '/send', 'status': 405}]),
                         'FLOW_FORM_NO_ACTION')
        self.assertEqual(self.code(tag='form', action='mailto:other@x.co'), 'FLOW_CONTACT_MISMATCH')
        self.assertEqual(self.code(tag='form', action='mailto:hello@cafe.example'), 'pass')

    def test_an_action_that_could_not_be_told_apart_or_found_is_not_run_never_passed(self):
        self.assertEqual(self.code(tag='button', noisy=True), 'not_run')
        self.assertEqual(self.code(tag='button', gone='gone'), 'not_run')
        self.assertEqual(self.code(tag='button', noisy=True, effects=['request']), 'pass')

    def test_the_promises_of_the_request_itself(self):
        none = CF.judge_facts(self.FACTS, ['/about', '#a'], 'hello@cafe.example')
        self.assertEqual({p['promise'] for p in none if p['status'] == 'fail'},
                         {f'call:{PHONE}', 'whatsapp', 'mail:hello@cafe.example'})
        links = ['tel:0501234567', 'https://wa.me/972501234567', 'mailto:hello@cafe.example']
        ok = CF.judge_facts(self.FACTS, links, 'hello@cafe.example')
        self.assertEqual({p['status'] for p in ok}, {'pass'})
        hidden_mail = CF.judge_facts(self.FACTS, links[:2], 'no address here')
        self.assertEqual({p['status'] for p in hidden_mail}, {'pass'})     # an address the page does not show is not promised here

    def test_a_wrong_number_in_a_link_does_not_count_as_the_approved_one(self):
        out = CF.judge_facts(self.FACTS, ['tel:0521111111'], '')
        self.assertIn(f'call:{PHONE}', {p['promise'] for p in out if p['status'] == 'fail'})

    def test_attribution_never_spreads_a_finding_to_every_criterion(self):
        findings = [{'tokens': ['050-1234567', '+972501234567']}, {'tokens': ['הזמינו שולחן']}, {'tokens': ['zzz']}]
        crit = [SimpleNamespace(id='A', text='להתקשר 050-1234567'), SimpleNamespace(id='B', text='כפתור הזמינו שולחן'),
                SimpleNamespace(id='C', text='שעות פתיחה')]
        self.assertEqual(CF.attribute(findings, crit), {'A': [0], 'B': [1], 'unattributed': [2]})

    def test_the_viewports_are_merged_and_a_server_that_did_not_answer_is_not_a_pass(self):
        bad = {'started': False, 'actions': [], 'links': [], 'not_run': [], 'viewport': 'phone'}
        self.assertEqual(CF.judge({'phone': bad, 'desktop': bad}, self.FACTS)['status'], 'NOT_RUN')
        act = {'tag': 'button', 'text': 'x', 'effects': []}
        ok = {'started': True, 'actions': [act], 'links': [], 'not_run': [], 'viewport': 'x', 'text': ''}
        merged = CF.judge({'phone': ok, 'desktop': ok}, CF.Facts('x'))
        self.assertEqual([f['code'] for f in merged['findings']], ['FLOW_DEAD_BUTTON'])      # once, not once per width
        works = {'tag': 'button', 'text': 'y', 'effects': ['mutation']}
        capped = CF.judge({'desktop': {**ok, 'actions': [works], 'not_run': [{'key': 'k', 'why': 'cap'}]}}, CF.Facts('x'))
        self.assertEqual(capped['status'], 'partial')

    def test_parse_takes_the_marker_line_and_refuses_the_malformed(self):
        good = {'viewport': 'x', 'actions': [], 'links': [], 'not_run': []}
        self.assertEqual(CF.parse('noise\nCLICK-FLOW ' + json.dumps(good)), good)
        self.assertIsNone(CF.parse('CLICK-FLOW {broken'))
        self.assertIsNone(CF.parse('CLICK-FLOW {"viewport": "x"}'))
        self.assertIsNone(CF.parse(''))


class TheGateIsWiredLikeTheOthers(unittest.TestCase):
    def test_it_is_a_calibrating_gate_that_warns_by_default(self):
        self.assertIn('FLOW', G.CALIBRATING)
        with mock.patch.dict(os.environ, {}):
            os.environ.pop('OMNI_GATE_FLOW', None)
            self.assertEqual(CF.mode(), 'warn')

    def test_an_unknown_value_raises_and_off_and_block_are_read(self):
        for raw, want in (('block', 'block'), ('1', 'block'), ('off', 'off'), ('0', 'off'), ('warn', 'warn')):
            with mock.patch.dict(os.environ, {'OMNI_GATE_FLOW': raw}):
                self.assertEqual(CF.mode(), want)
        with mock.patch.dict(os.environ, {'OMNI_GATE_FLOW': 'blok'}), self.assertRaises(ValueError):
            CF.mode()

    def test_install_says_the_mode_on_every_build_and_off_installs_nothing(self):
        for raw, wrapped in (('warn', True), ('block', True), ('off', False)):
            core = SimpleNamespace(executor=object())
            with mock.patch.dict(os.environ, {'OMNI_GATE_FLOW': raw}), self.assertLogs(CF.__name__, level='INFO') as logs:
                self.assertEqual(CF.install(core, prompt=BRIEF), raw)
            self.assertEqual(core.gate_modes, {'FLOW': raw})
            self.assertEqual(isinstance(core.executor, CF.ClickFlowExecutor), wrapped)
            self.assertTrue(any('gate=FLOW' in line for line in logs.output))
            self.assertEqual(CF.report(core)['mode'], raw)

    def test_a_check_that_could_not_run_is_said_and_never_blocks(self):
        inner = SimpleNamespace(execute=lambda **k: ExecutionReport(True, (), 'ok'))
        gate = CF.ClickFlowExecutor(inner, 'block', CF.Facts(BRIEF))
        with self.assertLogs(CF.__name__, level='WARNING'):
            report = gate.execute(repository={'index.html': '<p>x</p>'}, spec=None)
        self.assertTrue(report.passed)
        self.assertEqual(gate.last_check['status'], 'NOT_RUN')
        self.assertIn('preview contract', gate.last_check['reason'])

    def test_a_failed_inner_report_is_returned_untouched(self):
        failed = ExecutionReport(False, (), 'x')
        gate = CF.ClickFlowExecutor(SimpleNamespace(execute=lambda **k: failed), 'block', CF.Facts(BRIEF))
        self.assertIs(gate.execute(repository={}, spec=None), failed)
        self.assertIsNone(gate.last_check)

    def test_the_probe_is_valid_python_and_carries_its_limits(self):
        import ast
        source = CF._probe_source()
        ast.parse(source)
        for marker in ('#LIMITS#', '#VIEWPORTS#', '#OWN#'):
            self.assertNotIn(marker, source)
        self.assertIn('def is_own_origin(', source)                      # the probe runs the module's own origin rule

    def test_every_code_has_a_repair_instruction(self):
        self.assertEqual(set(CF._FIX), set(CF.CODES))


class CannedSandbox:
    """Answers the probe with a fixed measurement, through the real request policy (no browser needed)."""

    def __init__(self, measurement):
        self.measurement, self.runs = measurement, []

    def execute(self, *, repository, spec):
        return ExecutionReport(True, (), 'ok')

    def _run(self, repository, argv, build_id, profile='default'):
        validate_snapshot(repository)
        validate_command(argv, build_id=build_id, profile=profile, repository=repository)
        self.runs.append((argv[-1], profile))
        return {'returncode': 0, 'stderr': '', 'stdout': 'CLICK-FLOW ' + json.dumps({**self.measurement, 'viewport': argv[-1]})}


DEAD = {'started': True, 'errors': [], 'links': ['tel:0501234567', 'https://wa.me/972501234567'], 'text': '', 'not_run': [],
        'actions': [{'tag': 'button', 'text': 'הזמינו שולחן', 'effects': []}]}


class TheExecutorOnCannedMeasurements(unittest.TestCase):
    """Warn and block mode, the evidence and the repair message, through the real executor and the real request policy."""

    def run_gate(self, measurement, mode, criteria=()):
        gate = CF.ClickFlowExecutor(CannedSandbox(measurement), mode, CF.Facts(BRIEF))
        report = gate.execute(repository=GOOD, spec=SimpleNamespace(acceptance=tuple(criteria)))
        return gate, report

    def test_warn_records_the_finding_and_the_build_goes_on(self):
        with self.assertLogs(CF.__name__, level='INFO') as logs:
            gate, report = self.run_gate(DEAD, 'warn')
        self.assertTrue(report.passed)
        self.assertEqual((gate.last_check['status'], gate.last_check['mode']), ('fail', 'warn'))
        self.assertEqual([f['code'] for f in gate.last_check['findings']], ['FLOW_DEAD_BUTTON'])
        self.assertEqual(gate._inner.runs, [('phone', 'browser'), ('desktop', 'browser')])
        self.assertTrue(any('CLICK_FLOW mode=warn status=fail' in line for line in logs.output))

    def test_block_fails_the_round_with_the_repair_instruction_and_the_gate_prefix(self):
        gate, report = self.run_gate(DEAD, 'block')
        self.assertFalse(report.passed)
        [failure] = report.failures
        self.assertEqual(failure.acceptance_id, 'gate-FLOW-FLOW_DEAD_BUTTON')
        self.assertIn('הזמינו שולחן', failure.message)
        self.assertIn(CF._FIX['FLOW_DEAD_BUTTON'], failure.message)

    def test_a_page_that_passes_blocks_nothing_in_either_mode(self):
        fine = {**DEAD, 'actions': [{'tag': 'button', 'text': 'עוד', 'effects': ['mutation']}]}
        for mode in ('warn', 'block'):
            gate, report = self.run_gate(fine, mode)
            self.assertTrue(report.passed, mode)
            self.assertEqual(gate.last_check['status'], 'pass')

    def test_a_walk_that_only_got_part_of_the_page_is_partial_and_said_never_pass(self):
        part = {**DEAD, 'actions': [{'tag': 'button', 'text': 'עוד', 'effects': ['mutation']}],
                'not_run': [{'key': 'k', 'why': 'the action limit or the time limit was reached'}]}
        gate, report = self.run_gate(part, 'block')
        self.assertEqual(gate.last_check['status'], 'partial')
        self.assertTrue(report.passed)                                       # not judged is reported, never a failed build
        self.assertIn('limit', gate.last_check['not_run'][0]['why'])

    def test_a_server_that_did_not_answer_is_not_run_and_never_blocks(self):
        gate, report = self.run_gate({**DEAD, 'started': False, 'actions': []}, 'block')
        self.assertEqual(gate.last_check['status'], 'NOT_RUN')
        self.assertTrue(report.passed)

    def test_the_evidence_carries_the_attribution_and_the_facts_it_judged_against(self):
        crit = [AcceptanceCriterion('AC1', 'R1', 'הכפתור הזמינו שולחן עובד'), AcceptanceCriterion('AC2', 'R1', 'שעות פתיחה')]
        gate, _ = self.run_gate(DEAD, 'warn', crit)
        self.assertEqual(gate.last_check['attribution'], {'AC1': [0], 'unattributed': []})
        self.assertEqual(gate.last_check['facts']['phones'], [PHONE])
        self.assertEqual(len(gate.last_check['facts']['canon_hash']), 16)

    def test_a_probe_that_printed_nothing_or_crashed_is_not_run(self):
        gate = CF.ClickFlowExecutor(CannedSandbox(DEAD), 'block', CF.Facts(BRIEF))
        gate._inner._run = lambda *a, **k: {'returncode': 1, 'stdout': 'Traceback', 'stderr': ''}
        with self.assertLogs(CF.__name__, level='WARNING'):
            report = gate.execute(repository=GOOD, spec=None)
        self.assertTrue(report.passed)
        self.assertIn('printed no measurement', gate.last_check['reason'])


class TheJudgmentKeepsItsRule(unittest.TestCase):
    """Something that was not observed is NOT_RUN with its reason, never a pass; an action that is not judged is named."""
    FACTS = CF.Facts(BRIEF)

    def act(self, **r):
        return {'tag': 'button', 'text': 'x', 'effects': [], **r}

    def measurement(self, actions, **over):
        return {'viewport': 'phone', 'started': True, 'errors': [], 'links': [], 'not_run': [], 'text': '', 'actions': actions, **over}

    def code(self, **r):
        out = CF.judge_action(self.act(**r), self.FACTS, 'phone')
        return out['finding']['code'] if out['status'] == 'fail' else out['status']

    def test_a_page_where_nothing_was_clicked_is_not_run_with_its_reason(self):
        m = self.measurement([], enumerated=0, settle_limit_ms=4000)
        out = CF.judge({'phone': m, 'desktop': {**m, 'viewport': 'desktop'}}, CF.Facts('x'))
        self.assertEqual(out['status'], 'NOT_RUN')
        self.assertIn('nothing was clicked', out['reason'])
        self.assertIn('4000 ms', out['reason'])
        self.assertEqual(out['counts'], {'pass': 0, 'fail': 0, 'not_run': 0, 'external': 0})

    def test_every_action_gone_is_not_run_and_one_width_that_clicked_nothing_makes_the_walk_partial(self):
        gone = self.act(gone='the element was not found on a fresh load')
        self.assertEqual(CF.judge({'phone': self.measurement([gone])}, CF.Facts('x'))['status'], 'NOT_RUN')
        works = self.act(effects=['mutation'])
        out = CF.judge({'phone': self.measurement([works]), 'desktop': self.measurement([], viewport='desktop')}, CF.Facts('x'))
        self.assertEqual(out['status'], 'partial')
        self.assertEqual([n['viewport'] for n in out['not_run']], ['desktop'])

    def test_a_link_to_a_hash_is_not_made_alive_by_the_scroll_to_the_top(self):
        self.assertEqual(self.code(tag='a', href='#', effects=['scroll']), 'FLOW_DEAD_LINK')
        self.assertEqual(self.code(tag='a', href='javascript:void(0)', effects=['scroll']), 'FLOW_DEAD_LINK')
        self.assertEqual(self.code(tag='a', href='#', effects=['scroll', 'mutation']), 'pass')
        self.assertEqual(self.code(tag='a', href='#a', anchor='a', anchor_state={'exists': True, 'visible': True},
                                   effects=['hash', 'scroll']), 'pass')

    def test_a_click_that_only_tried_to_leave_the_product_is_external_not_followed_and_not_a_pass(self):
        ext = {'effects': ['navigation', 'external'], 'ext': ['https://www.instagram.com/x']}
        out = CF.judge_action(self.act(tag='a', href='https://www.instagram.com/x', **ext), self.FACTS, 'phone')
        self.assertEqual(out['status'], 'external')
        self.assertIn('not followed', out['why'])
        self.assertEqual(CF.judge_action(self.act(tag='button', **ext), self.FACTS, 'phone')['status'], 'external')
        wa = CF.judge_action(self.act(tag='a', href='https://wa.me/972501234567', **ext), self.FACTS, 'phone')
        self.assertEqual(wa['status'], 'pass')                      # its address was compared with the approved phone
        both = CF.judge_action(self.act(tag='button', effects=['external', 'mutation'], ext=['https://x.co']), self.FACTS, 'phone')
        self.assertEqual(both['status'], 'pass')
        m = self.measurement([self.act(tag='a', href='https://www.instagram.com/x', page='/', **ext)])
        out = CF.judge({'phone': m}, CF.Facts('x'))
        self.assertEqual((out['status'], out['counts']['external'], out['counts']['pass']), ('NOT_RUN', 1, 0))
        self.assertEqual(out['external_not_followed'][0]['action'], 'x')

    def test_a_request_that_failed_is_not_an_effect(self):
        failed = [{'path': '/send', 'status': 404}]
        form = CF.judge_action(self.act(tag='form', effects=[], failed_requests=failed), self.FACTS, 'phone')
        self.assertEqual((form['status'], form['finding']['code']), ('fail', 'FLOW_FORM_NO_ACTION'))
        self.assertIn('404', form['finding']['why'])
        button = CF.judge_action(self.act(effects=[], failed_requests=[{'path': '/x', 'status': 500}]), self.FACTS, 'phone')
        self.assertIn('500', button['finding']['why'])
        self.assertEqual(self.code(tag='form', effects=['mutation'], failed_requests=failed), 'pass')   # the page showed something

    def test_a_click_whose_result_could_not_be_read_is_not_run_never_assumed_to_be_a_navigation(self):
        out = CF.judge_action(self.act(unobserved='the page state could not be read'), self.FACTS, 'phone')
        self.assertEqual((out['status'], out['why']), ('not_run', 'the page state could not be read'))

    def test_the_pages_own_error_is_a_finding_and_the_probes_own_failure_is_not(self):
        works = self.act(effects=['mutation'])
        page = CF.judge({'phone': self.measurement([works], page_errors=['ReferenceError: boom is not defined'])}, CF.Facts('x'))
        self.assertEqual(page['status'], 'fail')
        [f] = page['findings']
        self.assertEqual(f['code'], 'FLOW_PAGE_ERROR')
        self.assertIn('boom', f['why'])
        self.assertFalse([n for n in page['not_run'] if 'probe stopped' in str(n['why'])])
        probe = CF.judge({'phone': self.measurement([works], errors=['probe: the browser died'])}, CF.Facts('x'))
        self.assertEqual((probe['status'], probe['findings']), ('partial', []))
        self.assertIn('the probe stopped: probe: the browser died', [n['why'] for n in probe['not_run']])

    def test_an_error_on_a_page_that_lost_a_script_to_the_blocking_is_not_run_and_not_a_finding(self):
        m = self.measurement([self.act(effects=['mutation'])], page_errors=['ReferenceError: Lib is not defined'],
                             blocked_scripts={'/': ['cdn.example.com']})
        out = CF.judge({'phone': m}, CF.Facts('x'))
        self.assertEqual((out['status'], out['findings']), ('partial', []))
        self.assertIn('cdn.example.com', out['not_run'][0]['why'])

    def test_what_did_nothing_on_a_page_that_lost_a_script_is_not_run_and_what_is_static_still_fails(self):
        lost = {'ext_scripts': ['cdn.example.com']}
        for r in ({'tag': 'button'}, {'tag': 'form'}, {'tag': 'a', 'href': '#'}, {'tag': 'button', 'toggle': True, 'ctl_exists': True}):
            out = CF.judge_action(self.act(**r, **lost), self.FACTS, 'phone')
            self.assertEqual(out['status'], 'not_run', r)
            self.assertIn('cdn.example.com', out['why'])
        self.assertEqual(self.code(tag='a', href='#a', anchor='a', anchor_state={'exists': False}, **lost), 'FLOW_ANCHOR_MISSING')
        self.assertEqual(self.code(tag='button', toggle=True, ctl_exists=False, **lost), 'FLOW_MENU_DEAD')
        self.assertEqual(self.code(tag='a', href='/x', navs=[{'path': '/x', 'status': 404}], effects=['navigation'], **lost),
                         'FLOW_LINK_BROKEN')

    def test_a_hash_that_changed_with_the_page_is_a_route_and_a_hash_alone_is_not(self):
        base = {'tag': 'a', 'href': '#/menu', 'anchor': '/menu', 'anchor_state': {'exists': False, 'visible': False}}
        self.assertEqual(self.code(**base, effects=['hash', 'mutation']), 'pass')
        self.assertEqual(self.code(**base, effects=['hash', 'request']), 'pass')
        self.assertEqual(self.code(**base, effects=['hash']), 'FLOW_ANCHOR_MISSING')
        self.assertEqual(self.code(**base, effects=['mutation']), 'FLOW_ANCHOR_MISSING')

    def test_two_actions_with_the_same_words_are_two_findings_and_two_promises(self):
        one, two = self.act(text='הזמינו', nth=1), self.act(text='הזמינו', nth=2)
        out = CF.judge({'phone': self.measurement([one, two])}, CF.Facts('x'))
        self.assertEqual(sorted(f['where'] for f in out['findings']), ['button "הזמינו"', 'button "הזמינו" #2'])
        self.assertEqual(len({p['promise'] for p in out['promises']}), 2)

    def test_what_a_cap_or_a_page_not_walked_cut_is_named_in_the_verdict(self):
        works = self.act(effects=['mutation'])
        m = self.measurement([works], not_run=[{'key': 'button "x"', 'page': '/', 'why': 'more than 80 elements'}],
                             left_out=[{'page': '/p2', 'why': 'more than 4 pages'}],
                             not_clicked=[{'page': '/', 'tag': 'button', 'text': 'שלחו', 'why': 'disabled: a state of the page'}])
        out = CF.judge({'phone': m}, CF.Facts('x'))
        self.assertEqual(out['status'], 'partial')
        self.assertEqual({n['promise'] for n in out['not_run']}, {'/ button "x"', 'page /p2'})
        self.assertEqual(out['not_clicked'][0]['text'], 'שלחו')            # named, and not a gap: it does not make the walk partial

    def test_a_probe_that_raised_on_an_action_names_it_and_the_walk_is_not_a_pass(self):
        gone = self.act(gone='the probe failed on this action: boom')
        out = CF.judge({'phone': self.measurement([self.act(effects=['mutation']), gone])}, CF.Facts('x'))
        self.assertEqual(out['status'], 'partial')
        self.assertIn('boom', out['not_run'][0]['why'])


class TheReviewOfRound2(unittest.TestCase):
    """I2 to I5 of the review of 228fe89."""
    FACTS = CF.Facts(BRIEF)

    def measurement(self, actions, **over):
        return {'viewport': 'phone', 'started': True, 'errors': [], 'links': [], 'not_run': [], 'text': '', 'actions': actions, **over}

    def test_a_promise_read_from_the_links_alone_is_not_a_page_that_passed(self):          # I2
        noisy = {'tag': 'button', 'text': 'x', 'effects': [], 'noisy': True}
        m = self.measurement([noisy], links=['tel:0501234567', 'https://wa.me/972501234567'], text='')
        out = CF.judge({'phone': m}, self.FACTS)
        self.assertEqual({p['status'] for p in out['promises'] if p['promise'].startswith(('call:', 'whatsapp'))}, {'pass'})
        self.assertEqual((out['status'], out['findings']), ('NOT_RUN', []))
        self.assertIn('nothing was clicked and judged', out['reason'])
        works = {'tag': 'button', 'text': 'y', 'effects': ['mutation']}
        self.assertEqual(CF.judge({'phone': self.measurement([noisy, works], links=m['links'])}, self.FACTS)['status'], 'partial')

    def test_a_click_the_probe_could_not_make_is_not_run_unless_something_covers_it(self):   # I5
        base = {'tag': 'button', 'text': 'x', 'effects': [], 'unclickable': 'Timeout 2500ms exceeded waiting for element to be stable'}
        out = CF.judge_action(base, self.FACTS, 'phone')
        self.assertEqual(out['status'], 'not_run')
        self.assertIn('nothing covers it', out['why'])
        covered = CF.judge_action({**base, 'covered': True, 'unclickable': '<div> intercepts pointer events'}, self.FACTS, 'phone')
        self.assertEqual((covered['status'], covered['finding']['code']), ('fail', 'FLOW_DEAD_BUTTON'))
        for r in ({'tag': 'a', 'href': '#'}, {'tag': 'form'}, {'tag': 'a', 'href': 'tel:0501234567'}):
            self.assertEqual(CF.judge_action({**base, **r}, self.FACTS, 'phone')['status'], 'not_run', r)

    def _emit(self, measurement):
        import contextlib
        import io
        src = CF._probe_source()
        ns = {'json': json, 'LIM': dict(CF.LIMITS)}
        exec(src[src.index('def emit(o):'):src.index('emit(out)\n', src.index('def emit(o):'))], ns)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            ns['emit'](measurement)
        return buf.getvalue()

    def _big(self, **over):
        base = {'viewport': 'phone', 'started': True, 'errors': [], 'page_errors': [], 'links': ['/a' * 150] * 600, 'text': 'ט' * 80000,
                'actions': [], 'not_run': [{'key': 'k%d' % i, 'page': '/', 'why': 'the action limit'} for i in range(300)],
                'not_clicked': [], 'left_out': [], 'pages': [], 'blocked_on_load': [], 'enumerated': 300}
        return {**base, **over}

    def test_the_probe_output_stays_under_the_tail_the_sandbox_keeps_and_says_what_it_cut(self):   # I3
        line = self._emit(self._big())
        self.assertLess(len(line), CF.MAX_OUTPUT)
        data = CF.parse(line)
        self.assertEqual((len(data['not_run']), data['not_run_total']), (CF.MAX_NOT_RUN, 300))
        out = CF.judge({'phone': {**data, 'actions': [{'tag': 'button', 'text': 'y', 'effects': ['mutation']}]}}, CF.Facts('x'))
        self.assertIn('260 more actions', ' '.join(n['why'] for n in out['not_run']))

    def test_an_output_that_still_does_not_fit_is_a_size_line_never_a_cut_prefix(self):            # I3
        huge = self._big(actions=[{'tag': 'button', 'text': 'x' * 400, 'effects': [], 'label': 'y' * 90000}] * 5)
        line = self._emit(huge)
        self.assertTrue(line.startswith('CLICK-FLOW-TOO-LARGE'))
        self.assertIsNone(CF.parse(line))
        sandbox = CannedSandbox(DEAD)
        sandbox._run = lambda *a, **k: {'returncode': 0, 'stderr': '', 'stdout': line}
        gate = CF.ClickFlowExecutor(sandbox, 'block', CF.Facts(BRIEF))
        with self.assertLogs(CF.__name__, level='WARNING'):
            report = gate.execute(repository=GOOD, spec=None)
        self.assertTrue(report.passed)
        self.assertIn('too large', gate.last_check['reason'])

    def test_it_is_not_started_with_less_than_300_s_before_the_hard_stop(self):                 # I4
        sandbox = CannedSandbox(DEAD)
        for left, started in ((299.0, False), (300.0, True), (1000.0, True)):
            sandbox.runs.clear()
            gate = CF.ClickFlowExecutor(sandbox, 'warn', CF.Facts(BRIEF), SimpleNamespace(time_left=lambda left=left: left))
            with self.assertLogs(CF.__name__, level='INFO'):
                gate.execute(repository=GOOD, spec=SimpleNamespace(acceptance=()))
            self.assertEqual(bool(sandbox.runs), started, left)
            if not started:
                self.assertIn('hard stop', gate.last_check['reason'])

    def test_the_build_control_gives_the_engine_the_seconds_left_before_its_hard_stop(self):     # I4
        from omni_prod.build_control import BuildControl, install
        now = [0.0]
        control = BuildControl(SimpleNamespace(), 'b', repair_until_seconds=780, stop_at_seconds=1020, clock=lambda: now[0])
        core = SimpleNamespace(executor=None)
        install(SimpleNamespace(core=core, executor=None), SimpleNamespace(), control)
        self.assertEqual(core.time_left(), 1020)
        now[0] = 800.0
        self.assertEqual(core.time_left(), 220)
        self.assertTrue(core.out_of_time())


class TheOriginIsDecidedByTheOriginRule(unittest.TestCase):
    PORT = 18491

    def test_the_products_own_server_and_the_inline_schemes_are_its_own(self):
        for u in (f'http://127.0.0.1:{self.PORT}/x', f'http://localhost:{self.PORT}/', f'http://127.0.0.1:{self.PORT}',
                  'data:text/plain,x', 'blob:http://x/1', 'about:blank'):
            self.assertTrue(CF.is_own_origin(u, self.PORT), u)

    def test_a_prefix_of_the_text_is_not_an_origin(self):
        for u in ('http://127.0.0.1:1849/', f'http://127.0.0.1:{self.PORT}0/', f'http://127.0.0.1:{self.PORT}@evil.example/',
                  f'http://user:pw@127.0.0.1:{self.PORT}/', f'https://127.0.0.1:{self.PORT}/', f'http://127.0.0.1.evil.example:{self.PORT}/',
                  f'http://127.0.0.1:{self.PORT}.evil.example/', 'http://example.com/', 'ftp://127.0.0.1:18491/', ''):
            self.assertFalse(CF.is_own_origin(u, self.PORT), u)


class TheGateDoesNotSpendABudgetThatIsGone(unittest.TestCase):
    def test_it_is_not_started_when_the_build_has_no_time_left(self):
        sandbox = CannedSandbox(DEAD)
        for left, started in ((True, False), (False, True)):
            core = SimpleNamespace(out_of_time=lambda left=left: left)
            gate = CF.ClickFlowExecutor(sandbox, 'warn', CF.Facts(BRIEF), core)
            sandbox.runs.clear()
            with self.assertLogs(CF.__name__, level='INFO'):
                report = gate.execute(repository=GOOD, spec=SimpleNamespace(acceptance=()))
            self.assertTrue(report.passed)
            self.assertEqual(bool(sandbox.runs), started)
            if not started:
                self.assertEqual(gate.last_check['status'], 'NOT_RUN')
                self.assertIn('time budget', gate.last_check['reason'])


class TheInstallGivesTheGateItsBuild(unittest.TestCase):
    def test_a_gate_installed_on_an_engine_sees_that_engines_time_budget(self):
        core = SimpleNamespace(executor=CannedSandbox(DEAD), out_of_time=lambda: True)
        with mock.patch.dict(os.environ, {'OMNI_GATE_FLOW': 'warn'}), self.assertLogs(CF.__name__, level='INFO'):
            CF.install(core, prompt=BRIEF)
            report = core.executor.execute(repository=GOOD, spec=SimpleNamespace(acceptance=()))
        self.assertTrue(report.passed)
        self.assertEqual(core.click_flow_check.last_check['status'], 'NOT_RUN')
        self.assertEqual(core.executor._inner.runs, [])


class TheWiringIsTested(unittest.TestCase):
    """The gate does nothing if the worker or the rehearsal never installs it, or never records it (as test_app_states)."""

    def test_the_worker_installs_it_after_every_gate_that_can_fail_a_build_and_before_the_build(self):
        from omni_prod import worker_tasks
        src = worker_build_source()
        at = src.index('install_click_flow(engine, prompt=prompt)')
        for other in ('install_asset_marker_gate(engine)', 'install_app_states(engine, prompt=prompt)',
                      "install_skill_gate(engine, 'G11')"):
            self.assertGreater(at, src.index(other), other)           # after every gate that can fail a build
        self.assertLess(at, src.index('install_apple_gate(engine, prompt=build_prompt'))   # G-APPLE warns and stays last
        self.assertLess(at, src.index('engine.build(build_prompt)'))

    def test_the_worker_puts_what_the_gate_saw_into_the_evidence(self):
        from omni_prod import worker_tasks
        self.assertIn("evidence['click_flow'] = click_flow_report(engine)", inspect.getsource(worker_tasks))

    def test_the_rehearsal_installs_it_before_the_build_and_reports_it(self):
        from omni_prod import rehearsal
        rsrc = inspect.getsource(rehearsal.run)
        self.assertLess(rsrc.index('install_click_flow(engine, prompt=request_prompt)'), rsrc.index('result = engine.build(prompt)'))
        self.assertLess(rsrc.index('install_click_flow(engine, prompt=request_prompt)'), rsrc.index('install_apple_gate(engine'))
        self.assertIn("report['click_flow'] = click_flow_report(engine)", rsrc)

    def test_a_production_worker_build_carries_the_gate_in_its_chain_and_its_mode_in_the_evidence(self):
        from tests.test_m3_preview_logic import BuildHarness
        with mock.patch.dict(os.environ, {}):
            os.environ.pop('OMNI_GATE_FLOW', None)
            h = BuildHarness()
            h.jobs.request['prompt'] = BRIEF
            self.assertEqual(h.run(), 'ready')
        flow = h.final['evidence_json']['click_flow']
        self.assertEqual((flow['gate'], flow['mode']), ('FLOW', 'warn'))
        from omni_prod.behavior_acceptance import find_in_chain
        self.assertIsNotNone(find_in_chain(h.engine.core.executor, CF.ClickFlowExecutor))
        self.assertEqual(h.engine.core.gate_modes['FLOW'], 'warn')


class TheBrowserJobRunsIt(unittest.TestCase):
    """The browser cases skip where there is no Chromium; these jobs are where they must run, and a skip fails them."""

    def setUp(self):
        import yaml
        root = Path(__file__).resolve().parents[1]
        wf = yaml.safe_load((root / '.github/workflows/browser-python.yml').read_text(encoding='utf-8'))
        self.jobs = wf['jobs']
        self.job = self.jobs['click-flow']
        self.controls = self.jobs['click-flow-controls']

    def test_each_is_a_job_of_its_own_inside_the_cap_and_browser_python_keeps_its_cap_and_steps(self):
        for job in (self.job, self.controls):
            self.assertLessEqual(job['timeout-minutes'], 20)               # no job may pass 20 minutes (test_ci_workflow_concurrency)
            self.assertLessEqual(sum(s.get('timeout-minutes', 0) for s in job['steps']) + 1, job['timeout-minutes'])
        main = self.jobs['browser-python']
        self.assertEqual(main['timeout-minutes'], 34)
        self.assertNotIn('test_click_flow', ' '.join(str(s.get('run', '')) for s in main['steps']))

    def test_it_runs_the_file_and_fails_on_a_skip(self):
        steps = {s.get('name'): s for s in self.job['steps']}
        self.assertIn('tests/test_click_flow.py', steps['Click-through tests']['run'])
        self.assertIn('--junitxml=clickflow.xml', steps['Click-through tests']['run'])
        guard = steps['No test may be skipped']
        self.assertEqual(guard['if'], 'always()')
        self.assertIn('sys.exit(1 if skipped or failed or not cases else 0)', guard['run'])

    def test_the_browser_controls_run_in_their_own_job_with_a_browser(self):
        steps = {s.get('name'): s for s in self.controls['steps']}
        nc = steps['Negative controls (browser)']
        self.assertEqual(nc['env']['NC_ENV'], 'browser')
        self.assertIn('NC_SCOPE=declared python scripts/run_negative_controls.py click_flow', nc['run'])
        self.assertIn('Install Chromium (bounded attempts, retried)', steps)

    def test_the_controls_that_need_a_browser_say_so_and_only_those(self):
        spec = json.loads((Path(__file__).resolve().parent / 'negative_controls' / 'click_flow.json').read_text(encoding='utf-8'))
        for c in spec['controls']:
            real = all(t.startswith('tests/test_click_flow.py::RealClicksInARealBrowser') for t in c['targets'])
            self.assertEqual(c.get('envs') == ['browser'], real, c['id'])


class TheReleasePolicyReportsIt(unittest.TestCase):
    """Warehouse 104: a check that did not judge is listed, never a pass; a warning gate never blocks READY."""

    def check(self, flow):
        from tests.test_release_policy import _evidence, _report
        r = _report(_evidence(click_flow=flow) if flow is not None else _evidence())
        return r, [c for c in r.checks if c.check == 'click_through_actions']

    def test_a_gate_that_was_not_installed_adds_no_row_and_one_that_is_off_none_either(self):
        self.assertEqual(self.check(None)[1], [])
        self.assertEqual(self.check({'mode': 'off', 'last': None})[1], [])

    def test_a_failed_click_through_in_warn_mode_is_a_failed_advisory_row_that_does_not_block(self):
        r, [row] = self.check({'mode': 'warn', 'last': {'status': 'fail', 'findings': [{}], 'findings_total': 3}})
        self.assertEqual((row.status, row.required), ('FAIL', False))
        self.assertEqual(r.decision, 'READY')
        self.assertIn('3 action(s) do nothing', row.detail)

    def test_the_same_failure_in_block_mode_blocks_READY(self):
        r, [row] = self.check({'mode': 'block', 'last': {'status': 'fail', 'findings': [{}]}})
        self.assertEqual((row.status, row.required, r.decision), ('FAIL', True, 'FAILED'))

    def test_a_partial_walk_and_a_walk_that_never_ran_are_NOT_RUN_and_listed(self):
        r, [row] = self.check({'mode': 'warn', 'last': {'status': 'partial', 'not_run': [{'why': 'the cap was reached'}]}})
        self.assertEqual(row.status, 'NOT_RUN')
        self.assertIn('the cap was reached', row.detail)
        self.assertIn('click_through_actions', [n['check'] for n in r.not_run])
        r, [row] = self.check({'mode': 'block', 'last': None})
        self.assertEqual((row.status, row.required, r.decision), ('NOT_RUN', True, 'FAILED'))   # block: not judged is not READY
        r, [row] = self.check({'mode': 'warn', 'last': {'status': 'NOT_RUN', 'reason': 'no preview contract'}})
        self.assertEqual((row.status, row.detail), ('NOT_RUN', 'no preview contract'))

    def test_a_pass_is_a_pass(self):
        r, [row] = self.check({'mode': 'warn', 'last': {'status': 'pass'}})
        self.assertEqual(row.status, 'PASS')


if __name__ == '__main__':
    unittest.main()
