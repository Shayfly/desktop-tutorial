"""A report of what the site does with people's details, against what the customer decided. It never changes a verdict."""
import json
import socket
import sys
import unittest
from types import SimpleNamespace

from omni_prod import behavior_acceptance as BA
from omni_prod import discovery as D
from omni_prod import privacy_report as PR
from omni_prod.intake.lead import ACCESS_DEFAULT_EN
from omni_prod.intake.model_led import ACCESS_SAID as LED_DEFAULT
from tests.sandbox_double import PassedInner

APP = r'''
import json, os, sqlite3, http.server
MODE = %r
DB = os.path.join(os.environ["DATA_DIR"], "site.db")
def con():
    c = sqlite3.connect(DB); c.execute("create table if not exists asks (id integer primary key, body text)"); return c
class H(http.server.BaseHTTPRequestHandler):
    def _a(self, code, text, kind="application/json"):
        b = text.encode(); self.send_response(code); self.send_header("Content-Type", kind); self.send_header("Content-Length", str(len(b)))
        self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        if self.path == "/api/asks":
            if MODE != "shows": return self._a(403, "{}")
            with con() as c: return self._a(200, json.dumps([json.loads(r[0]) for r in c.execute("select body from asks")]))
        self._a(200, "<!doctype html><h1>Barber</h1><p>03-5551234</p>", "text/html")
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if MODE != "forgets":
            with con() as c: c.execute("insert into asks (body) values (?)", (json.dumps(body, ensure_ascii=False),))
        self._a(201, json.dumps({"ok": True}))
    def do_DELETE(self):
        with con() as c: c.execute("delete from asks"); c.commit()
        self._a(200, "{}")
    def log_message(self, *a): pass
http.server.ThreadingHTTPServer(("127.0.0.1", int(os.environ["PORT"])), H).serve_forever()
'''
PERSON = {'name': 'דנה לוי', 'phone': '052-7654321', 'note': 'תספורת'}
SPEC = SimpleNamespace(acceptance=[SimpleNamespace(id='A1')], requirements=[])
STATUS = ('status', 'summary', 'checks', 'missing_acceptance_ids', 'missing_kinds', 'not_required_kinds', 'covered_kinds')


def approved(personal, default=None, login='none', prompt='אתר למספרה עם טופס יצירת קשר'):
    b = D.Brief(prompt=prompt, fields={'personal_data': {'value': personal, 'source': 'answer'}, 'login': {'value': login, 'source': 'answer'}})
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
                  'expect_status': expect},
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
        self.assertEqual(last['privacy']['stored'], [{'file': 'site.db', 'fields': ['name', 'phone']}])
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
            self.assertEqual(last['privacy']['shown'], [{'path': '/api/asks', 'fields': ['name', 'phone']}])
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
            self.assertEqual(PR.record(PR.NOT_KEPT, broken)['status'], 'NOT_CHECKED')

    def test_a_look_that_breaks_changes_nothing(self):
        real = PR.config
        PR.config = lambda which: {'mode': which, 'source': 'raise RuntimeError("x")'}
        try:
            last, report = self.run_site('stores', approved('no'))
        finally:
            PR.config = real
        self.assertTrue(report.passed, last)
        self.assertEqual((last['privacy']['status'], last['privacy']['why']), ('NOT_CHECKED', 'RuntimeError'))
        self.assertIsNone(PR.ship('another script'))

    def test_only_the_approved_block_decides(self):
        self.assertEqual(PR.mode({'prompt': approved('no')}), PR.NOT_KEPT)
        self.assertIsNone(PR.mode({'prompt': approved('yes', prompt='אתר. Do not store personal or contact details of people. Sign-in: NONE')}))
        self.assertIsNone(PR.mode({'prompt': 'Do not store personal or contact details of people. Sign-in: NONE'}))
        self.assertIsNone(PR.mode({'prompt': approved('no', login='simple')}))                # an account is a stored detail by its nature
        self.assertIsNone(PR.mode(None))


if __name__ == '__main__':
    unittest.main()
