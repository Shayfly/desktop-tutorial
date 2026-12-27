"""E07 stage 2: the acceptance opens two organisations in the product and the second one attacks the first one's record.

The product here is a real server with sign-up, sign-in, sessions and a database, run by the real chain: the behavioural
acceptance, the real request policy of the sandbox and the script the sandbox runs. Each leak below is one line of the
product, as a generated product would have it.
"""
import json
import os
import socket
import unittest
from types import SimpleNamespace
from unittest import mock

from omni_prod import web_saas_tenant_isolation as tenants
from omni_prod.behavior_acceptance import BehaviorAcceptanceExecutor
from tests.test_behavior_acceptance_in_build import repository
from tests.test_sandbox_callers_real_policy import Inner, StubRunner

APP = r'''
import http.server, json, os, re, secrets, sqlite3, threading, time
LEAK, SHAPE = "%(leak)s", "%(shape)s"
notes = {}
db = sqlite3.connect(os.path.join(os.environ["DATA_DIR"], "p.db"), check_same_thread=False)
db.executescript("""create table users(email text unique, password text, org integer);
create table orgs(id integer primary key, name text unique);
create table sessions(token text, org integer);
create table tasks(id integer primary key, org integer, title text, hours integer);""")
lock = threading.Lock()
class H(http.server.BaseHTTPRequestHandler):
    def out(self, code, obj, token=None):
        if SHAPE == "clock": obj = {"rows": obj, "now": int(time.time()), "shown": secrets.token_hex(4)} if isinstance(obj, list) else {**obj, "now": int(time.time()), "shown": secrets.token_hex(4)}
        b = json.dumps(obj).encode(); self.send_response(code); self.send_header("Content-Type", "application/json")
        if token: self.send_header("Set-Cookie", "session=" + token + "; Path=/; HttpOnly")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def session(self):
        m = re.search("session=([0-9a-f]+)", self.headers.get("Cookie") or "")
        return m.group(1) if m else ""
    def org(self):
        row = db.execute("select org from sessions where token=?", (self.session(),)).fetchone()
        return row[0] if row else None
    def handle_any(self):
        n = int(self.headers.get("Content-Length") or 0); body = json.loads(self.rfile.read(n) or b"{}")
        with lock: self.route(self.command, self.path, body)
    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = handle_any
    def route(self, method, path, body):
        if path == "/health": return self.out(200, {"ok": True})
        if path in ("/api/signup", "/api/first-user"):
            try:
                org = None if SHAPE == "org_step" else db.execute("insert into orgs(name) values(?)", (body["organization"],)).lastrowid
                db.execute("insert into users values(?,?,?)", (body["email"], body["password"], org))
            except sqlite3.IntegrityError: return self.out(409, {"error": "taken"})
            return self.out(201, {"org_id": org})
        if path == "/api/login":
            row = db.execute("select org from users where email=? and password=?", (body.get("email") or body.get("login_name"), body["password"])).fetchone()
            if not row: return self.out(401, {"error": "wrong"})
            t = secrets.token_hex(8); db.execute("insert into sessions values(?,?)", (t, row[0]))
            return self.out(200, {"org_id": row[0]}, t)
        org = self.org()
        if SHAPE == "org_step" and self.session() and org is None:
            if path != "/api/orgs": return self.out(403, {"error": "open an organisation first"})
            try: org = db.execute("insert into orgs(name) values(?)", (body["name"],)).lastrowid
            except sqlite3.IntegrityError: return self.out(409, {"error": "taken"})
            db.execute("update sessions set org=? where token=?", (org, self.session())); return self.out(201, {"id": org})
        if LEAK == "nobody_writes" and method == "PUT" and org is None:
            db.execute("update tasks set title=? where id=?", (body.get("title"), path.split("/")[-1])); return self.out(200, {})
        if org is None and LEAK != "nobody": return self.out(401, {"error": "sign in"})
        if LEAK == "header": org = int(self.headers.get("X-Org") or org)
        if path == "/api/members" and method == "POST":
            try: db.execute("insert into users values(?,?,?)", (body["email"], body["password"], org))
            except sqlite3.IntegrityError: return self.out(409, {"error": "taken"})
            return self.out(201, {"id": body["email"]})
        if path == "/api/notes" and method == "POST":
            notes[len(notes) + 1] = {"org": org, "text": body["text"]}; return self.out(201, {"id": len(notes), "text": body["text"]})
        if path.startswith("/api/notes/") and method == "GET":
            note = notes.get(int(path.split("/")[-1]))
            return self.out(200, {"text": note["text"]}) if note and (note["org"] == org or LEAK == "notes") else self.out(404, {"error": "no"})
        if path.startswith("/api/search?q="):
            return self.out(200, [r[0] for r in db.execute("select title from tasks where title like ? and (org=? or ?)", ("%%" + path.split("=")[1] + "%%", org, LEAK == "search"))])
        if SHAPE == "write_only" or (SHAPE == "first_only" and org != 1 and db.execute("select count(*) from orgs").fetchone()[0] > 2 and org > 2):
            if method == "GET": return self.out(200, []) if path == "/api/tasks" else self.out(404, {"error": "no"})
        m = re.fullmatch("/api/orgs/([0-9]+)/tasks", path)
        if m:
            if int(m.group(1)) != org and LEAK != "org_path": return self.out(403, {"error": "no"})
            return self.out(200, [dict(id=r[0], title=r[1]) for r in db.execute("select id,title from tasks where org=?", (m.group(1),))])
        if path == "/api/tasks" and method == "POST":
            if SHAPE == "short_title" and len(body.get("title") or "") > 12: return self.out(400, {"error": "title is too long"})
            i = db.execute("insert into tasks(org,title,hours) values(?,?,?)", (org, body.get("title"), body.get("hours"))).lastrowid
            return self.out(201, {"id": i, "title": body.get("title"), "hours": body.get("hours")})
        if path == "/api/tasks":
            where = "1=1" if LEAK in ("list", "nobody") else "org=%%d" %% org
            return self.out(200, [dict(id=r[0], title=r[1], hours=r[2]) for r in db.execute("select id,title,hours from tasks where " + where)])
        m = re.fullmatch("/api/tasks/([0-9]+)", path)
        if not m: return self.out(404, {"error": "no such path"})
        i = int(m.group(1)); row = db.execute("select org,title,hours from tasks where id=?", (i,)).fetchone()
        if row is None: return self.out(404, {"error": "not found"})
        mine = row[0] == org
        if SHAPE == "drops" and not mine: return self.connection.close()
        if method == "GET":
            return self.out(200, {"id": i, "title": row[1], "hours": row[2]}) if mine or LEAK in ("read", "nobody") else self.out(404, {"error": "not found"})
        if method in ("PUT", "PATCH"):
            if mine or LEAK in ("update", "update_says_404"):
                db.execute("update tasks set title=? where id=?", (body.get("title"), i))
            return self.out(200, {"ok": True}) if mine or LEAK in ("update", "says_200") else self.out(404, {"error": "not found"})
        if method == "DELETE":
            if not mine and LEAK != "delete": return self.out(404, {"error": "not found"})
            db.execute("delete from tasks where id=?", (i,)); return self.out(200, {"ok": True})
    def log_message(self, *a): pass
http.server.ThreadingHTTPServer(("127.0.0.1", int(os.environ["PORT"])), H).serve_forever()
'''

ME = {'email': 'dana@acme.example', 'password': 'Correct-Horse-9'}
STEPS = [
    {'id': 'health', 'kind': 'api_smoke', 'path': '/health'},
    {'id': 'page', 'kind': 'responsive', 'path': '/health'},
    {'id': 'signup', 'kind': 'auth', 'method': 'POST', 'path': '/api/signup', 'json': {**ME, 'organization': 'Acme'},
     'expect_status': 201},
    {'id': 'login', 'kind': 'auth', 'method': 'POST', 'path': '/api/login', 'json': ME, 'capture': {'org': 'org_id'}},
    {'id': 'who', 'kind': 'role', 'path': '/api/tasks'},
    {'id': 'create', 'kind': 'data_create', 'method': 'POST', 'path': '/api/tasks', 'json': {'title': 'Call Avi', 'hours': 2},
     'expect_status': 201, 'capture': {'task': 'id'}},
    {'id': 'list', 'kind': 'data_read', 'path': '/api/tasks'},
    {'id': 'by_org', 'kind': 'data_read', 'path': '/api/orgs/${org}/tasks'},
    {'id': 'one', 'kind': 'data_read', 'path': '/api/tasks/${task}'},
    {'id': 'update', 'kind': 'data_update', 'method': 'PUT', 'path': '/api/tasks/${task}', 'json': {'title': 'Call Beni'}},
    {'id': 'delete', 'kind': 'data_delete', 'method': 'DELETE', 'path': '/api/tasks/${task}'},
]
SCOPE = {'prompt': 'ניהול משימות: כל ארגון רואה רק את המשימות שלו. עריכה ומחיקה של משימה.', 'user_roles': ['admin', 'member'],
         'infrastructure': [], 'required_integrations': []}
SPEC = SimpleNamespace(acceptance=[SimpleNamespace(id='A1')])


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def product(leak='', steps=STEPS, shape=''):
    repo = repository(bug=False, plan_steps=[{'method': 'GET', 'expect_status': 200, 'acceptance_ids': ['A1'], **s} for s in steps])
    manifest = json.loads(repo['.omni/project.json'])
    manifest.update(port=free_port(), health_path='/health')
    manifest['web_saas_acceptance']['required_kinds'] = ['api_smoke']
    return {'app.py': APP % {'leak': leak, 'shape': shape}, '.omni/project.json': json.dumps(manifest)}


def build(leak='', *, flag='on', steps=STEPS, scope=SCOPE, shape=''):
    """(what the build's behavioural acceptance decided, its stored report, what the sandbox was asked to run)."""
    runner = StubRunner()
    executor = BehaviorAcceptanceExecutor(Inner(runner))
    executor.scope = scope
    with mock.patch.dict(os.environ, {tenants.TENANT_FLAG: flag}):
        result = executor.execute(repository=product(leak, steps, shape), spec=SPEC)
    return result, executor.last_report, runner.requests


def found(report):
    return {c['step_id'] for c in report['checks'] if c['kind'] == tenants.TENANT_KIND and not c['passed']}


def without(*ids, **changes):
    return [{**s, **changes.get(s['id'], {})} for s in STEPS if s['id'] not in ids]


class TwoOrganisations(unittest.TestCase):
    def test_a_product_that_separates_them_passes_every_attack(self):
        result, report, _ = build()
        self.assertTrue(result.passed, result.failures)
        ran = {c['step_id'] for c in report['checks'] if c['kind'] == tenants.TENANT_KIND}
        self.assertEqual(ran, {f'other_organisation_{x}' for x in
                               ('who', 'list', 'by_org', 'by_org_own_path', 'one', 'update', 'delete', 'patch_create')}
                         | {f'no_sign_in_{x}' for x in ('who', 'list', 'by_org', 'one', 'update', 'delete', 'patch_create')})

    def test_every_leak_fails_the_build_and_names_the_request(self):
        for leak, step, said in (
                ('list', 'other_organisation_list', 'GET /api/tasks '),
                ('org_path', 'other_organisation_by_org', '/tasks ->'),
                ('read', 'other_organisation_one', 'GET /api/tasks/'),
                ('update', 'other_organisation_update', 'changed or removed the record'),
                ('update_says_404', 'other_organisation_update', 'changed or removed the record'),
                ('says_200', 'other_organisation_update', 'must answer 403 or 404'),
                ('delete', 'other_organisation_delete', 'changed or removed the record'),
                ('nobody', 'no_sign_in_list', 'not signed in')):
            with self.subTest(leak):
                result, report, _ = build(leak)
                self.assertFalse(result.passed)
                self.assertIn(step, found(report))
                [failure] = result.failures
                self.assertIn('organisations are not separated', failure.message)
                self.assertIn(said, failure.evidence)
                self.assertIn('fix the app', failure.evidence)

    def test_a_leak_the_plan_never_asks_about_is_found_at_the_usual_address(self):
        for leak, step in (('read', 'get_create'), ('update', 'put_create'), ('delete', 'delete_create')):
            with self.subTest(leak):
                _, report, _ = build(leak, steps=without('one', 'update', 'delete'),
                                     scope={**SCOPE, 'prompt': 'כל ארגון רואה רק את המשימות שלו.'})
                self.assertIn(f'other_organisation_{step}', found(report))

    def test_a_record_without_a_text_field_is_told_by_the_owners_own_answer(self):
        steps = without('update', create={'json': {'hours': 7}})
        scope = {**SCOPE, 'prompt': 'כל ארגון רואה רק את השעות שלו. מחיקה.'}
        self.assertTrue(build(steps=steps, scope=scope)[0].passed)
        self.assertIn('other_organisation_one', found(build('read', steps=steps, scope=scope)[1]))


    def test_the_attacker_has_an_organisation_of_its_own_when_that_is_a_step_after_sign_up(self):
        steps = without('by_org', login={'capture': {}})
        steps.insert(4, {'id': 'open', 'kind': 'data_create', 'method': 'POST', 'path': '/api/orgs', 'json': {'name': 'Acme'}, 'expect_status': 201})
        steps = [s for s in steps if s['id'] != 'who']
        self.assertEqual(found(build(steps=steps, shape='org_step')[1]), set())
        self.assertIn('other_organisation_one', found(build('read', steps=steps, shape='org_step')[1]))

    def test_every_kind_of_record_is_attacked_and_under_every_id_that_was_captured(self):
        note = {'id': 'note', 'kind': 'data_create', 'method': 'POST', 'path': '/api/notes', 'json': {'text': 'Hello'}, 'expect_status': 201}
        steps = [*STEPS[:6], note, *STEPS[6:]]
        self.assertEqual(found(build(steps=steps)[1]), set())
        self.assertEqual(found(build('notes', steps=steps)[1]), {'other_organisation_get_note'})
        hours = {**note, 'id': 'hours', 'json': {'text': '', 'hours': 7}}                 # nothing in it can carry a mark
        self.assertIn('other_organisation_get_hours', found(build('notes', steps=[*STEPS[:6], hours, *STEPS[6:]])[1]))
        steps = without('one', create={'capture': {'code': 'title', 'task': 'id'}})
        self.assertIn('other_organisation_get_create', found(build('read', steps=steps)[1]))

    def test_the_organisation_named_in_a_header_and_a_search_are_tried(self):
        steps = [{**s, 'headers': {'X-Org': '${org}'}} if s['id'] in ('list', 'one') else s for s in STEPS]
        self.assertEqual(found(build(steps=steps)[1]), set())
        self.assertLessEqual({'other_organisation_list', 'other_organisation_one'}, found(build('header', steps=steps)[1]))
        steps = [*STEPS[:-1], {'id': 'search', 'kind': 'data_read', 'path': '/api/search?q=Avi'}, STEPS[-1]]
        self.assertEqual(found(build('search', steps=steps)[1]), {'other_organisation_search', 'other_organisation_adds_to_search'})

    def test_the_visitor_does_not_carry_a_token(self):
        sender = tenants._Organisation(SimpleNamespace(transport=mock.Mock(), timeout_seconds=1), 'http://x', float('inf'))
        sender.transport = mock.Mock()
        for signed_in in (True, False):
            sender.send({'path': '/', 'headers': {'Authorization': 'Bearer t', 'X-Org': '7'}}, signed_in=signed_in)
            headers = sender.transport.request.call_args.kwargs['headers']
            self.assertEqual(('Authorization' in headers, headers['X-Org']), (signed_in, '7'))

    def test_a_visitor_who_is_not_signed_in_may_not_write(self):
        self.assertIn('no_sign_in_update', found(build('nobody_writes')[1]))

    def test_a_change_that_leaves_no_mark_is_found_by_the_answer(self):
        steps = without('update', create={'json': {'hours': 7}})
        scope = {**SCOPE, 'prompt': 'כל ארגון רואה רק את השעות שלו. מחיקה.'}
        self.assertIn('other_organisation_put_create', found(build('says_200', steps=steps, scope=scope)[1]))

    def test_a_dropped_connection_is_not_a_refusal_and_keeps_the_other_results(self):
        report = build(shape='drops')[1]
        self.assertIn('other_organisation_one', found(report))
        self.assertIn('other_organisation_list', {c['step_id'] for c in report['checks']})


class CorrectProductsPass(unittest.TestCase):
    def passes(self, steps=STEPS, shape=''):
        result, report, _ = build(steps=steps, shape=shape)
        self.assertTrue(result.passed, result.failures)
        self.assertIn(tenants.TENANT_KIND, {c['kind'] for c in report['checks']})

    def test_a_sign_in_field_with_another_name_than_the_sign_up_field(self):
        self.passes(without(login={'json': {'login_name': ME['email'], 'password': ME['password']}}))

    def test_a_clock_in_the_answers_is_not_a_change_of_the_record(self):
        steps = without('by_org')
        self.passes(steps, 'clock')
        self.assertIn('other_organisation_update', found(build('update', steps=steps, shape='clock')[1]))

    def test_a_product_that_refuses_the_marked_text_gets_the_plans_own(self):
        self.passes(shape='short_title')

    def test_a_plan_that_opens_two_organisations_itself(self):
        second = {**STEPS[2], 'id': 'signup2', 'json': {'email': 'beni@other.example', 'password': 'Another-Horse-9', 'organization': 'Other'}}
        again = {**STEPS[3], 'id': 'login2', 'json': {'email': 'beni@other.example', 'password': 'Another-Horse-9'}}
        self.passes([*STEPS[:2], STEPS[2], second, *STEPS[3:]])
        self.passes([*STEPS, second, again])
        more = {**STEPS[5], 'id': 'create2', 'json': {'title': 'Call Gadi'}, 'capture': {}}
        steps = [*STEPS[:3], second, *STEPS[3:], again, more]
        self.passes(steps)
        self.assertIn('other_organisation_update', found(build('update_says_404', steps=steps)[1]))

    def test_a_member_added_by_an_e_mail_that_only_one_user_may_have(self):
        member = {'id': 'member', 'kind': 'data_create', 'method': 'POST', 'path': '/api/members', 'expect_status': 201,
                  'json': {'email': 'gadi@acme.example', 'password': 'Third-Horse-9'}}
        self.passes([*STEPS[:5], member, *STEPS[5:]])


class NotCheckedIsNotIsolated(unittest.TestCase):
    def refused(self, steps, reason, scope=SCOPE, shape=''):
        result, report, _ = build(steps=steps, scope=scope, shape=shape)
        self.assertFalse(result.passed)
        self.assertEqual(found(report), {'two_organisations'})
        self.assertIn(reason, result.failures[0].evidence)

    def test_a_plan_in_which_no_second_organisation_can_be_opened_fails_with_the_reason(self):
        steps = without(signup={'path': '/api/first-user'})
        self.refused(steps, 'no sign-up step')

    def test_a_record_its_owner_cannot_read_back_fails_with_the_reason(self):
        steps = without('list', 'by_org', 'one', 'who')
        self.refused(steps, 'cannot read it back', shape='write_only')
        self.refused(STEPS, 'cannot read its own record back', shape='first_only')
        self.refused(without(create={'path': '/api/tasks?new=1'}), 'answered 404')

    def test_a_check_that_ran_out_of_time_is_not_a_pass(self):
        source = open('omni_prod/web_saas_tenant_isolation.py', encoding='utf-8').read().replace('_MAX_SECONDS = 90', '_MAX_SECONDS = 0')
        from pathlib import Path
        with mock.patch.object(Path, 'read_text', lambda self, **k: source):
            report = build()[1]
        self.assertEqual(found(report), {'two_organisations'})

    def test_a_crash_of_the_check_keeps_the_results_of_the_plan(self):
        own = SimpleNamespace(checks=('the plan',), status='PASS')
        with mock.patch.object(tenants, '_attack', side_effect=TypeError('odd')), \
                mock.patch.object(tenants, 'replace', lambda report, **changes: changes):
            checks = tenants.check_organisations(None, own, 'http://x', [])['checks']
        self.assertEqual(checks[0], 'the plan')
        self.assertIn('TypeError: odd', checks[1].detail)

    def test_a_run_that_left_no_result_of_this_check_is_not_a_pass(self):
        with mock.patch.object(tenants, 'ship', lambda runner, script: (runner, script)):
            result, report, _ = build()
        self.assertFalse(result.passed)
        self.assertEqual(report['status'], 'NOT_RUN')
        self.assertIn('left no result', result.failures[0].message)


class WhenItRuns(unittest.TestCase):
    def test_off_the_sandbox_is_asked_exactly_what_it_was(self):
        from omni_prod.behavior_acceptance import _RUNNER_SOURCE, _SCRIPT
        result, report, [sent] = build('read', flag='off')
        self.assertTrue(result.passed)                       # today: the leak is delivered
        self.assertNotIn('organisations', report)
        self.assertEqual(json.loads(sent['repository']['.omni/_behavior_run.json'])['runner'], _RUNNER_SOURCE)
        self.assertIn(_SCRIPT, ''.join(sent['repository'].values()))

    def test_a_product_that_was_not_approved_with_organisations_is_not_attacked(self):
        result, report, _ = build('read', scope={**SCOPE, 'prompt': 'ניהול משימות לצוות שלי. עריכה ומחיקה של משימה.'})
        self.assertTrue(result.passed)
        self.assertEqual(report['organisations'], 'NOT_REQUIRED')

    def test_what_the_approved_text_asks_for(self):
        for text, wanted in (
                ('מערכת ריבוי ארגונים לניהול לידים', True), ('כל עסק רואה רק את הלקוחות שלו', True),
                ('A multi-tenant CRM', True), ('Each organisation sees its own invoices', True),
                ('ארגון אירועים וחתונות, עם התחברות', False), ('CRM for my team', False),
                ('ניהול משימות, בלי ריבוי ארגונים', False), ('a CRM without workspaces', False),
                ('Multi tenant invoicing', True), ('Each company sees only its own data', True),
                ('users must never see data of another organization', True), ('each gym only sees its own members', True),
                ('כל סניף רואה רק את הנתונים שלו', True), ('כל מרפאה רואה רק את המטופלים שלה', True),
                ('חברה לא יכולה לראות לקוחות של חברה אחרת', True), ('מערכת רב ארגונית', True), ('הפרדה בין ארגונים', True),
                ('Property management: tenants, leases and rent', False), ('אתר לחברה שלי, מתאים לכל עסק', False),
                ('We help organizations grow. Admin login', False), ('אין צורך בריבוי ארגונים', False),
                ('Multi-tenancy is not needed', False), ('כל לקוח רואה רק את התורים שלו', False)):
            with self.subTest(text):
                self.assertIs(tenants.organisations_required({'prompt': text, 'user_roles': ['admin']}), wanted)
        self.assertTrue(tenants.organisations_required(None))
        self.assertTrue(tenants.organisations_required({'prompt': None, 'user_roles': ['admin']}))
        self.assertFalse(tenants.organisations_required({'prompt': 'כל ארגון. Sign-in: NONE', 'user_roles': ['user']}))

    def test_an_unknown_value_of_the_flag_raises(self):
        for value in ('1', 'true', 'owner'):
            with mock.patch.dict(os.environ, {tenants.TENANT_FLAG: value}), self.assertRaises(ValueError):
                tenants.tenant_check_enabled()
        with mock.patch.dict(os.environ, clear=True):
            self.assertFalse(tenants.tenant_check_enabled())

    def test_with_the_hardened_sign_in_checks_both_run(self):
        from omni_prod.behavior_acceptance import _RUNNER_SOURCE, _SCRIPT
        hardening = open('omni_prod/web_saas_auth_hardening.py', encoding='utf-8').read()
        with mock.patch('omni_prod.behavior_acceptance._RUNNER_SOURCE', _RUNNER_SOURCE + '\n\n' + hardening), \
                mock.patch('omni_prod.behavior_acceptance._SCRIPT',
                           _SCRIPT.replace('mod.WebSaaSAcceptanceRunner(', 'mod.HardenedAcceptanceRunner(')):
            _, report, _ = build('read')
        self.assertEqual({'auth_hardening', tenants.TENANT_KIND} & {c['kind'] for c in report['checks']},
                         {'auth_hardening', tenants.TENANT_KIND})
        self.assertIn('other_organisation_one', found(report))


if __name__ == '__main__':
    unittest.main()
