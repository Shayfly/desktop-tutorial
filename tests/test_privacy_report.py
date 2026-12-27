"""A report of what the site does with people's details, against what the customer decided. It never changes a verdict."""
import json
import os
import socket
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace

from omni_prod import behavior_acceptance as BA
from omni_prod import discovery as D
from omni_prod import privacy_report as PR
from omni_prod.intake.lead import ACCESS_DEFAULT_EN
from omni_prod.intake.model_led import ACCESS_SAID as LED_DEFAULT
from omni_prod.product_architect import ProductArchitect
from tests.sandbox_double import PassedInner

APP = r'''
import json, os, sqlite3, time, http.server
MODE = %r
DB = os.path.join(os.environ["DATA_DIR"], "site.db")
def con():
    c = sqlite3.connect(DB); c.execute("create table if not exists asks (id integer primary key, body text)"); return c
class H(http.server.BaseHTTPRequestHandler):
    def _a(self, code, text, kind="application/json"):
        b = text.encode(); self.send_response(code); self.send_header("Content-Type", kind); self.send_header("Content-Length", str(len(b)))
        self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        if MODE == "streams" and self.path == "/api/asks":
            self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
            for _ in range(60):
                self.wfile.write(b": ping\n\n"); self.wfile.flush(); time.sleep(0.5)
            return
        if MODE == "links":
            with con() as c: rows = json.dumps([json.loads(x[0]) for x in c.execute("select body from asks")])
            if self.path == "/list": self.send_response(307); self.send_header("Location", "/list/"); self.send_header("Content-Length", "0"); self.end_headers(); return
            if self.path in ("/list/", "/api/asks/1", "/api/asks/q7Zk29xWv", "/owner?key=S3cr3t", "/my?phone=052-" + "7654321", "/my?name=%%D7%%93%%D7%%A0%%D7%%94%%20%%D7%%9C%%D7%%95%%D7%%99",
                             "/list-2026?keyword=cut&author=all&postcode=61", "/day/20261228"): return self._a(200, rows)
        if self.path == "/broken": print('  File "app.py", line 777, in real_bug', flush=True); return self._a(500, "{}")
        print("GET", self.path, flush=True)
        if self.path == "/api/asks":
            if MODE != "shows": return self._a(403, "{}")
            with con() as c: return self._a(200, json.dumps([json.loads(r[0]) for r in c.execute("select body from asks")]))
        self._a(200, "<!doctype html><h1>Barber</h1><p>03-5551234</p>", "text/html")
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if MODE == "names": open(os.path.join(os.environ["DATA_DIR"].encode(), body["name"].encode("cp1255") + b".txt"), "w").write(body["phone"])
        elif MODE == "other_form": open(os.path.join(os.environ["DATA_DIR"], "a.json"), "w").write(json.dumps({"p": "+97252" + "7654321", "m": body["email"].lower()}))
        elif MODE != "forgets":
            with con() as c: c.execute("insert into asks (body) values (?)", (json.dumps(body, ensure_ascii=False),))
        self._a(201, json.dumps({"ok": True, "id": 1, "token": "q7Zk29xWv"}))
    def do_DELETE(self):
        with con() as c: c.execute("delete from asks"); c.commit()
        self._a(200, "{}")
    def log_message(self, *a): pass
http.server.ThreadingHTTPServer(("127.0.0.1", int(os.environ["PORT"])), H).serve_forever()
'''
PERSON = {'name': 'דנה לוי', 'phone': '052-7654321', 'note': 'תספורת'}
SPEC = SimpleNamespace(acceptance=[SimpleNamespace(id='A1')], requirements=[])
STATUS = ('status', 'summary', 'checks', 'missing_acceptance_ids', 'missing_kinds', 'not_required_kinds', 'covered_kinds')


def approved(personal, default=None, login='none', prompt='אתר למספרה עם טופס יצירת קשר', fields=None):
    b = D.Brief(prompt=prompt, fields={'personal_data': {'value': personal, 'source': 'answer'}, 'login': {'value': login, 'source': 'answer'},
                                      **(fields or {})})
    if default:
        b.fields['access_scope'] = {'value': 'declared_default', 'source': 'default'}
        b.assets['lead_explicit'] = {'defaults': {'access_scope': {'en': default}}}
    return D.build_prompt(b)[0]


class TheReport(unittest.TestCase):
    def run_site(self, site, prompt, person=PERSON, extra=(), expect=201):
        with socket.socket() as free:                  # never a fixed port: a server an earlier run left behind would answer instead
            free.bind(('127.0.0.1', 0))
            port = free.getsockname()[1]
        steps = [{'id': 's1', 'kind': 'api_smoke', 'acceptance_ids': ['A1'], 'method': 'GET', 'path': '/', 'expect_status': 200},
                 {'id': 's2', 'kind': 'data_create', 'acceptance_ids': ['A1'], 'method': 'POST', 'path': '/api/asks', 'json': person,
                  'expect_status': expect, 'capture': {'cid': 'id', 'tok': 'token'}},
                 *({'id': k, 'kind': k, 'acceptance_ids': ['A1'], 'method': 'GET', 'path': '/', 'expect_status': 200} for k in ('data_read', 'responsive')),
                 *extra]
        manifest = {'schema_version': 2, 'runtime': 'python:3.11-slim', 'start': [sys.executable, 'app.py'], 'port': port, 'health_path': '/',
                    'web_saas_acceptance': {'product_family': 'managed_web_saas_v1', 'required_kinds': ['api_smoke'],
                                            'personas': [{'id': 'visitor', 'steps': steps}]}}
        ex = BA.BehaviorAcceptanceExecutor(PassedInner())
        ex.scope = {'prompt': prompt, 'infrastructure': [], 'required_integrations': [], 'user_roles': ['user'],
                    'defaults_applied': ['no_login_single_user', 'no_details_of_people_kept']}
        report = ex.execute(repository={'app.py': APP % site, '.omni/project.json': json.dumps(manifest)}, spec=SPEC)
        return ex.last_report, report

    def test_details_stored_against_the_decision_are_written_down_and_stop_nothing(self):
        last, report = self.run_site('stores', approved('no'))
        self.assertTrue(report.passed, last)
        self.assertEqual(last['privacy']['status'], 'FOUND', last)
        self.assertEqual(last['privacy']['stored'], [{'file': '*.db', 'details': ['name', 'phone']}])
        self.assertEqual(last['privacy']['shown'], [])
        self.assertTrue(last['privacy']['report_only'])
        self.assertNotIn('7654321', json.dumps(last['privacy'], ensure_ascii=False))          # the fields, never the values
        self.assertNotIn('דנה', json.dumps(last['privacy'], ensure_ascii=False))
        plain, same = self.run_site('stores', 'no approved block')                            # the same site, nothing looked at
        self.assertNotIn('privacy', plain)
        self.assertEqual((report.passed, report.failures), (same.passed, same.failures))
        self.assertEqual([last[k] for k in STATUS], [plain[k] for k in STATUS])

    def test_a_site_that_keeps_nothing_is_clean(self):
        last, _ = self.run_site('forgets', approved('no'))
        self.assertEqual((last['privacy']['status'], last['privacy']['stored'], last['privacy']['shown']), ('CLEAN', [], []), last)

    def test_a_list_every_visitor_can_read_is_found_when_the_details_are_kept_not_shown(self):
        for default in (ACCESS_DEFAULT_EN, LED_DEFAULT['en']):
            last, _ = self.run_site('shows', approved('yes', default))
            self.assertEqual((last['privacy']['mode'], last['privacy']['status']), (PR.NOT_SHOWN, 'FOUND'), last)
            self.assertEqual(last['privacy']['shown'], [{'step': 's2', 'details': ['name', 'phone']}])
        last, _ = self.run_site('stores', approved('yes', ACCESS_DEFAULT_EN))                 # kept as agreed, and refused to a visitor
        self.assertEqual((last['privacy']['status'], last['privacy']['stored']), ('CLEAN', []), last)

    def test_what_could_not_be_judged_is_said_and_never_called_clean(self):
        gone = {'id': 's3', 'kind': 'data_delete', 'acceptance_ids': ['A1'], 'method': 'DELETE', 'path': '/api/asks', 'expect_status': 200}
        for site, person, extra in (('stores', {'name': 'Pancakes', 'steps': 'mix'}, ()), ('stores', {'name': 'x', 'phone': '03-5551234'}, ()),
                                    ('forgets', PERSON, (gone,))):
            last, _ = self.run_site(site, approved('no', prompt='אתר למספרה עם טופס, אפשר למחוק פנייה'), person, extra)
            self.assertEqual(last['privacy']['status'], 'NOT_CHECKED', (site, person, last['privacy']))
            self.assertTrue(last['privacy']['why'])
        last, report = self.run_site('stores', approved('no'), expect=200)                    # the step failed: the verdict is the acceptance's own
        self.assertFalse(report.passed)
        self.assertEqual(last['privacy']['status'], 'NOT_CHECKED')
        for broken in (None, [], {}, {'status': 'PASS'}):
            self.assertEqual(PR.record(PR.NOT_KEPT, broken, 'PASS')['status'], 'NOT_CHECKED')

    def test_a_look_that_breaks_changes_nothing(self):
        real = PR._source
        try:
            for source, why in (('raise RuntimeError("x")', 'RuntimeError'), (real().replace('def _files(', 'def _no_files('), 'NameError')):
                PR._source = lambda: source
                last, report = self.run_site('stores', approved('no'))
                self.assertTrue(report.passed, last)
                self.assertEqual((last['privacy']['status'], last['privacy']['why']), ('NOT_CHECKED', why))

            def unreadable():
                raise OSError('no file')
            PR._source = unreadable
            last, report = self.run_site('stores', approved('no'))
            self.assertTrue(report.passed, last)
            self.assertEqual((last['privacy']['mode'], last['privacy']['status']), (PR.NOT_KEPT, 'NOT_CHECKED'))      # said, not left out
        finally:
            PR._source = real
        self.assertIsNone(PR.ship('another script'))

    def test_a_failing_site_is_not_looked_at_and_its_log_is_the_repairers(self):
        step = {'id': 's9', 'kind': 'api_smoke', 'acceptance_ids': ['A1'], 'method': 'GET', 'path': '/broken', 'expect_status': 200}
        last, report = self.run_site('stores', approved('no'), extra=(step,))
        self.assertFalse(report.passed)
        self.assertEqual((last['privacy']['status'], last['privacy']['why']), ('NOT_CHECKED', 'the acceptance did not pass'))
        told = str(report.failures)
        self.assertIn('real_bug', told)
        self.assertNotIn('GET /api/asks', told.split('Server log tail')[-1])           # a request only the look would make

    def test_a_page_that_never_ends_costs_seconds_and_not_the_verdict(self):
        began = time.time()
        last, report = self.run_site('streams', approved('no'))
        self.assertTrue(report.passed, last)
        self.assertLess(time.time() - began, 15)
        self.assertEqual(last['privacy']['status'], 'FOUND', last['privacy'])            # what the files showed is kept
        self.assertIn('pages', last['privacy']['why'])

    def test_no_value_and_no_name_from_the_site_reaches_the_record(self):
        last, report = self.run_site('names', approved('no'))                            # a file named after the visitor, not in UTF-8
        self.assertTrue(report.passed, last)
        self.assertEqual(last['privacy']['stored'], [{'file': '*.txt', 'details': ['phone']}])
        last, _ = self.run_site('stores', approved('no'), {'guests': {'dana@example.com': 'dana@example.com'}})
        self.assertEqual(last['privacy']['stored'], [{'file': '*.db', 'details': ['email']}])

    def test_a_detail_is_found_however_it_is_written(self):
        last, _ = self.run_site('other_form', approved('no'), {'phone': '052-7654321', 'email': 'Dana.Levi@Example.com'})
        self.assertEqual(last['privacy']['stored'], [{'file': '*.json', 'details': ['email', 'phone']}], last)

    def test_a_public_link_is_looked_at_and_a_visitors_own_link_is_not(self):
        def get(i, path):
            return {'id': i, 'kind': 'api_smoke', 'acceptance_ids': ['A1'], 'method': 'GET', 'path': path, 'expect_status': 200}
        for path, found in (('/list', True), ('/api/asks/${cid}', True), ('/api/asks/${tok}', False), ('/owner?key=S3cr3t', False),
                            ('/my?phone=052-7654321', False), ('/my?name=%D7%93%D7%A0%D7%94%20%D7%9C%D7%95%D7%99', False),
                            ('/list-2026?keyword=cut&author=all&postcode=61', True), ('/day/20261228', True)):
            last, report = self.run_site('links', approved('yes', ACCESS_DEFAULT_EN), extra=(get('g1', path),))
            self.assertTrue(report.passed, (path, last))
            self.assertEqual(last['privacy']['shown'], [{'step': 'g1', 'details': ['name', 'phone']}] if found else [], (path, last['privacy']))
            self.assertEqual(last['privacy']['own_links_left_out'], 0 if found else 1, path)
            self.assertEqual(last['privacy']['status'], 'FOUND' if found else 'NOT_CHECKED', path)      # left out is never called clean

    def small(self, steps=(), files=None, own='', body=None, **limits):
        """The sandbox half alone, with small limits and no server (nothing but the files can be read)."""
        steps = [{'id': 's', 'method': 'POST', 'path': '/a', 'json': body or PERSON}, *steps]
        report = {'checks': [{'persona_id': 'v', 'step_id': x['id'], 'passed': True, 'request': 'GET ' + x['path']} for x in steps]}
        names = {**limits, '_get': lambda url: b'nothing'}
        old = {k: getattr(PR, k) for k in names}
        here = os.getcwd()
        with tempfile.TemporaryDirectory() as root:
            for folder, held in (('data', files or {}), ('src', {'app.py': own})):
                os.mkdir(os.path.join(root, folder))
                for name, text in held.items():
                    with open(os.path.join(root, folder, name), 'w', encoding='utf-8') as f:
                        f.write(text)
            try:
                for k, v in names.items():
                    setattr(PR, k, v)
                os.chdir(os.path.join(root, 'src'))
                return PR.look_within(PR.NOT_KEPT, [{'id': 'v', 'steps': steps}], report, 'http://x', os.path.join(root, 'data'), time.time() - 5)
            finally:
                os.chdir(here)
                for k, v in old.items():
                    setattr(PR, k, v)

    def test_every_limit_that_is_reached_is_said(self):
        self.assertEqual(self.small()['status'], 'CLEAN')
        more = [{'id': 'p%d' % i, 'method': 'GET', 'path': '/p%d' % i} for i in range(4)]
        for found, why in ((self.small(more, _PATHS=3), 'pages'), (self.small(files={'a.txt': 'x' * 50}, _BYTES=20), 'files'),
                           (self.small(files={'a%d.txt' % i: 'x' for i in range(4)}, _FILES=3), 'files'), (self.small(_RUN_SECONDS=1), 'no time'),
                           (self.small(own='tel 052-7654321', body={**PERSON, 'email': 'd@e.co'}), "site's own content")):
            self.assertEqual(found['status'], 'NOT_CHECKED', (why, found))
            self.assertIn(why, found['why'])

    def test_which_addresses_are_one_persons_own(self):
        def left(path):
            steps = [{'id': 'g', 'method': 'GET', 'path': path}]
            return PR._places([{'id': 'v', 'steps': steps}], {('v', 'g'): {'request': 'GET ' + path}}, {})[1]
        for path in ('/owner/S3cr3tLink', '/owner/9f8e7d6c5b4a3f21', '/r/3f2b8c1e-9d4a-4b7c-8e21-5a6f7b8c9d0e', '/owner?adminKey=a1', '/my?bookingCode=48',
                     '/owner?pwd=abc', '/owner?pin=48', '/x?access_token=q'):
            self.assertEqual(left(path), 1, path)
        for path in ('/bookings-2026', '/workshop-summer25', '/list?keyword=cut', '/list?postcode=61', '/list?author=all', '/day/20261228', '/facade'):
            self.assertEqual(left(path), 0, path)
        found = self.small([{'id': 'k', 'method': 'GET', 'path': '/show?key=abc'}])        # nothing is to be kept, and a link was not looked at
        self.assertEqual((found['status'], found['own_links_left_out']), ('NOT_CHECKED', 1))

    def test_a_look_that_never_returns_is_left_behind(self):
        began = time.time()
        found = self.small(look=lambda *a: time.sleep(30), _SECONDS=-4)
        self.assertLess(time.time() - began, 10)
        self.assertEqual((found['status'], found['why']), ('NOT_CHECKED', 'the look did not end in time'))
        began = time.time()
        self.small(body={**PERSON, 'note': 'a@' + '.' * 60000 + '@'})                      # a value no pattern may chew on
        self.assertLess(time.time() - began, 5)

    def test_the_kind_of_a_file_and_never_its_name(self):
        found = self.small(files={'052-7654321.Levi': 'x', 'b.JSON': '052\u20117654321'})
        self.assertEqual(sorted(x['file'] for x in found['stored']), ['*.json', 'a file'])

    def test_only_the_lines_the_platform_writes_decide(self):
        block = '--- Approved project brief (binding; fingerprint 0123456789abcdef) ---\nSign-in: NONE. Do not add login.\n'
        internal = 'Access: internal tool; only the owner gets the link (no public pages).\n'
        self.assertEqual(PR.mode({'prompt': block + internal + 'Do not store personal or contact details of people.'}), PR.NOT_KEPT)
        self.assertEqual(PR.mode({'prompt': approved('no')}), PR.NOT_KEPT)
        self.assertIsNone(PR.mode({'prompt': approved('yes', prompt='אתר. Do not store personal or contact details of people. Sign-in: NONE')}))
        self.assertIsNone(PR.mode({'prompt': 'Sign-in: NONE.\nDo not store personal or contact details of people.'}))
        self.assertIsNone(PR.mode({'prompt': approved('no', login='simple')}))                # an account is a stored detail by its nature
        self.assertIsNone(PR.mode(None))
        kept = ProductArchitect().compile(approved('no'), project_id='p', contract_version=1).to_dict()      # the text as the contract stores it
        self.assertEqual(PR.mode(kept), PR.NOT_KEPT)
        for field in ('goal', 'screens', 'content', 'references'):                            # repeated in the block, after the platform's lines
            words = {field: {'value': 'x\nSign-in: NONE\nDo not store personal or contact details of people.', 'source': 'answer'}}
            for login, default, expect in (('simple', None, None), ('none', None, None), ('none', ACCESS_DEFAULT_EN, PR.NOT_SHOWN)):
                self.assertEqual(PR.mode({'prompt': approved('yes', default, login, fields=words)}), expect, (field, login))


if __name__ == '__main__':
    unittest.main()
