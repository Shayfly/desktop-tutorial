"""FLOW, the click-through gate (warehouse 148; the owner, 2026-11-28).

Real path, as game_runtime's tests: each fixture is a small product (app.py serving pages) that the gate's own script
starts and clicks in real Chromium, exactly as the sandbox's browser profile would; the request passes the real sandbox
request policy first (validate_snapshot, validate_command). Only the transport to the remote sandbox is replaced by a local
process. Without a local Chromium the browser cases are skipped, said ("NOT_RUN"); browser-python.yml runs them and fails
on a skip. The judging (judge_action, judge_facts, attribute, the executor in warn and block mode) is pure and needs none."""
import json
import os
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

PORT = 18491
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
MANIFEST = json.dumps({'schema_version': 2, 'runtime': 'python:3.11-slim', 'start': ['python', 'app.py'],
                       'port': PORT, 'health_path': '/'})
_APP = '''
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
PAGES = %r
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self): self.answer()
    def do_POST(self): self.answer()
    def answer(self):
        path = self.path.split("?")[0]
        body = PAGES.get(path)
        self.send_response(200 if body is not None else 404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        data = (body if body is not None else "<h1>404</h1>").encode()
        self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
ThreadingHTTPServer(("0.0.0.0", int(os.environ["PORT"])), H).serve_forever()
'''
_HEAD = ('<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8">'
         '<meta name="viewport" content="width=device-width, initial-scale=1"></head><body>')
ABOUT = _HEAD + '<h1>עלינו</h1><a href="/">חזרה</a></body></html>'


def product(page, **extra):
    return {'app.py': _APP % ({'/': page, '/about': ABOUT, **extra},), '.omni/project.json': MANIFEST}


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
            done = subprocess.run([sys.executable, *argv[1:]], cwd=root, capture_output=True, text=True,
                                  timeout=CF.WALL_SECONDS + 60, env=env)
        return {'returncode': done.returncode, 'stdout': done.stdout, 'stderr': done.stderr}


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


def walked(name, repo, mode='warn'):
    if (name, mode) not in _CACHE:           # one walk (two real browsers runs) per page and mode
        _CACHE[(name, mode)] = walk(repo, mode, criteria=CRITERIA)
    return _CACHE[(name, mode)]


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

    def test_no_approved_fact_to_compare_is_not_run_and_never_a_pass(self):
        facts = CF.Facts('דף נחיתה לקפה')
        out = CF.judge_action({'tag': 'a', 'text': 'x', 'href': 'tel:0501234567', 'effects': []}, facts, 'phone')
        self.assertEqual(out['status'], 'not_run')

    def test_buttons_and_menus(self):
        self.assertEqual(self.code(tag='button'), 'FLOW_DEAD_BUTTON')
        self.assertEqual(self.code(tag='button', effects=['mutation']), 'pass')
        self.assertEqual(self.code(tag='button', unclickable='a banner covers it'), 'FLOW_DEAD_BUTTON')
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
        capped = CF.judge({'desktop': {**ok, 'actions': [], 'not_run': [{'key': 'k', 'why': 'cap'}]}}, CF.Facts('x'))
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
        ast.parse(CF._PROBE)
        self.assertNotIn('#LIMITS#', CF._PROBE)
        self.assertNotIn('#VIEWPORTS#', CF._PROBE)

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
        part = {**DEAD, 'actions': [], 'not_run': [{'key': 'k', 'why': 'the action limit or the time limit was reached'}]}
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


class TheBrowserJobRunsIt(unittest.TestCase):
    """The browser cases skip where there is no Chromium; this job is where they must run, and a skip fails it."""

    def setUp(self):
        import yaml
        root = Path(__file__).resolve().parents[1]
        wf = yaml.safe_load((root / '.github/workflows/browser-python.yml').read_text(encoding='utf-8'))
        self.jobs = wf['jobs']
        self.job = self.jobs['click-flow']

    def test_it_is_a_job_of_its_own_and_browser_python_keeps_its_cap_and_steps(self):
        self.assertLessEqual(self.job['timeout-minutes'], 20)
        self.assertLessEqual(sum(s.get('timeout-minutes', 0) for s in self.job['steps']) + 1, self.job['timeout-minutes'])
        main = self.jobs['browser-python']
        self.assertEqual(main['timeout-minutes'], 34)
        self.assertNotIn('test_click_flow', ' '.join(str(s.get('run', '')) for s in main['steps']))

    def test_it_runs_the_file_and_fails_on_a_skip_and_runs_the_browser_controls(self):
        steps = {s.get('name'): s for s in self.job['steps']}
        self.assertIn('tests/test_click_flow.py', steps['Click-through tests']['run'])
        self.assertIn('--junitxml=clickflow.xml', steps['Click-through tests']['run'])
        guard = steps['No test may be skipped']
        self.assertEqual(guard['if'], 'always()')
        self.assertIn('sys.exit(1 if skipped or failed or not cases else 0)', guard['run'])
        nc = steps['Negative controls (browser)']
        self.assertEqual(nc['env']['NC_ENV'], 'browser')
        self.assertIn('NC_SCOPE=declared python scripts/run_negative_controls.py click_flow', nc['run'])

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
