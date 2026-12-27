"""E07 stage 2: products and plans of many shapes. Each leak is found, and its correct twin passes.

A product here is a few lines of routes over a real server, run by the same real chain as in test_tenant_isolation_check.
Most of these came from a review that built them and found that the check passed the leak or failed the correct one.
"""
import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from omni_prod import web_saas_tenant_isolation as tenants
from omni_prod.behavior_acceptance import BehaviorAcceptanceExecutor
from tests.test_sandbox_callers_real_policy import Inner, StubRunner
from tests.test_tenant_isolation_check import SCOPE, SPEC, STEPS, product

SERVER = r'''
import http.server, json, os, re, secrets, threading, time
from urllib.parse import urlparse, parse_qs, unquote
users, sess, orgs, projects, tasks, lock, last = {}, {}, {}, {}, {}, threading.RLock(), [0]
def new():
    last[0] += 1; return last[0]
def shown(r): return {k: v for k, v in r.items() if k != "org"}
class H(http.server.BaseHTTPRequestHandler):
    def out(s, code, obj, cookie=None):
        page = isinstance(obj, str); b = obj.encode() if page else json.dumps(obj).encode()
        s.send_response(code); s.send_header("Content-Type", "text/html" if page else "application/json")
        if cookie: s.send_header("Set-Cookie", "session=" + cookie + "; Path=/; HttpOnly")
        s.send_header("Content-Length", str(len(b))); s.end_headers(); s.wfile.write(b)
    def every(s):
        B = json.loads(s.rfile.read(int(s.headers.get("Content-Length") or 0)) or b"{}")
        with lock: s.route(s.command, B)
    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = every
    def log_message(s, *a): pass
    def kind(s, records, name, M, p, B, org, read, write, listed):
        if p == "/api/" + name and M == "POST":
            i = new(); records[i] = dict(B, id=i, org=org); return s.out(201, shown(records[i])) or True
        if p == "/api/" + name and M == "GET": return s.out(200, [shown(r) for r in records.values() if listed or r["org"] == org]) or True
        m = re.fullmatch("/api/" + name + "/([0-9]+)", p)
        if not m: return False
        i = int(m.group(1)); r = records.get(i)
        if r is None or not (r["org"] == org or (read if M == "GET" else write)): return s.out(404, {"error": "no"}) or True
        if M == "GET": return s.out(200, shown(r)) or True
        if M == "DELETE": del records[i]
        else: r.update(B)
        return s.out(200, {"ok": True}) or True
    def route(s, M, B):
        u = urlparse(s.path); p = unquote(u.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}
        E = lambda code: s.out(code, {"error": "no"})
        if p == "/health": return s.out(200, {"ok": True})
        if p == "/api/signup":
            if B["email"] in users: return E(409)
            o = new(); orgs[o] = B["organization"]; users[B["email"]] = {"password": B["password"], "org": o, "email": B["email"]}
            return s.out(201, {"org_id": o})
        if p == "/api/login":
            x = users.get(B["email"])
            if not x or x["password"] != B["password"]: return E(401)
            t = secrets.token_hex(8); sess[t] = x; return s.out(200, {"org_id": x["org"], "company": orgs[x["org"]], "token": t}, t)
        m = re.search("session=([0-9a-f]+)", s.headers.get("Cookie") or ""); me = sess.get(m.group(1)) if m else None
        org = me["org"] if me else None
        if p == "/api/me": return s.out(200, {"email": me["email"]}) if me else E(401)
%s
        if not me: return E(401)
%s
        E(404)
http.server.ThreadingHTTPServer(("127.0.0.1", int(os.environ["PORT"])), H).serve_forever()
'''
TASKS = 'if s.kind(tasks, "tasks", M, p, B, org, %s, %s, %s): return'
PROJECTS = 'if s.kind(projects, "projects", M, p, B, org, 0, 0, 0): return'
SAFE = TASKS % (0, 0, 0)
BY = {s['id']: s for s in STEPS}
START = [BY['health'], BY['page'], BY['signup'], BY['login'], {'id': 'who', 'kind': 'role', 'path': '/api/me'}]
CREATE, LIST, ONE, UPDATE, DELETE = (BY[i] for i in ('create', 'list', 'one', 'update', 'delete'))
PROJECT = {'id': 'project', 'kind': 'data_create', 'method': 'POST', 'path': '/api/projects', 'json': {'name': 'Site'}, 'expect_status': 201,
           'capture': {'project': 'id'}}
ONE_PROJECT = {'id': 'one_project', 'kind': 'data_read', 'path': '/api/projects/${project}'}
FULL = [*START, CREATE, LIST, ONE, UPDATE, DELETE]


def read(name, path, **more):
    return {'id': name, 'kind': 'data_read', 'path': path, **more}


SHIP, WAIT = tenants.ship, 'time.sleep(1.1) '


def ship_without_the_wait(*args):
    """The check as it runs, with a short wait between the owner's two first reads: only a page that shows a clock needs a second."""
    source, script = SHIP(*args)
    assert source.count(WAIT) == 1
    return source.replace(WAIT, 'time.sleep(0.05)'), script


def run(routes, steps, before='', personas=None):
    """The step ids of the check that failed ({} when the build passed), and the report."""
    def lines(text):
        return '\n'.join('        ' + line for line in text.strip('\n').split('\n')) if text else ''
    repo = product(steps=steps)
    repo['app.py'] = SERVER % (lines(before), lines(routes))
    if personas:
        plan = json.loads(repo['.omni/project.json'])
        plan['web_saas_acceptance']['personas'] = [{'id': i, 'steps': [{'method': 'GET', 'expect_status': 200, 'acceptance_ids': ['A1'], **s}
                                                                        for s in some]} for i, some in personas]
        repo['.omni/project.json'] = json.dumps(plan)
    executor = BehaviorAcceptanceExecutor(Inner(StubRunner()))
    kinds = {s['kind'] for _, some in personas or [('', steps)] for s in some}
    executor.scope = SCOPE if {'data_update', 'data_delete'} <= kinds else {**SCOPE, 'prompt': 'כל ארגון רואה רק את המשימות שלו.'}
    result = executor.execute(repository=repo, spec=SPEC)
    report = executor.last_report
    failed = {c['step_id'] for c in report['checks'] if not c['passed']}
    assert result.passed == (not failed), (result.failures, failed)
    return failed, report


class Shapes(unittest.TestCase):
    def setUp(self):
        self.wait = mock.patch.object(tenants, 'ship', ship_without_the_wait)
        for patch in (mock.patch.dict(os.environ, {tenants.TENANT_FLAG: 'on'}), self.wait):
            patch.start()
            self.addCleanup(patch.stop)

    def check(self, *cases):
        """(name, step ids that must fail or none, the arguments of run)."""
        with ThreadPoolExecutor(4) as pool:
            for (name, wanted, *_), (failed, report) in zip(cases, pool.map(lambda c: run(*c[2:]), cases), strict=True):
                with self.subTest(name):
                    said = [(c['step_id'], c['request'], c['http_status'], c['detail']) for c in report['checks'] if not c['passed']]
                    self.assertLessEqual(set(wanted), failed, said) if wanted else self.assertEqual(failed, set(), said)


class LeaksAreFound(Shapes):
    def test_a_list_by_a_date_every_plan_may_use(self):
        dated = {**CREATE, 'json': {'title': 'Call Avi', 'date': '${date_plus_3}'}}
        by_date = {**LIST, 'path': '/api/tasks?date=${date_plus_3}'}
        route = 'if q.get("date"): return s.out(200, [shown(t) for t in tasks.values() if t["date"] == q["date"] and (t["org"] == org or %s)])\n' + SAFE
        steps = [*START, dated, by_date, ONE, UPDATE, DELETE]
        self.check(('leak', ['other_organisation_list'], route % 1, steps), ('correct', [], route % 0, steps))

    def test_the_people_of_another_organisation(self):
        route = 'if p == "/api/team": return s.out(200, [u["email"] for u in users.values() if u["org"] == org or %s])\n' + SAFE
        steps = [*FULL[:-1], read('team', '/api/team'), DELETE]
        self.check(('leak', ['other_organisation_team'], route % 1, steps), ('correct', [], route % 0, steps))

    def test_a_change_of_a_record_that_only_a_list_shows(self):
        no_page = 'if M == "GET" and re.fullmatch("/api/tasks/[0-9]+", p): return E(405)\n' + PROJECTS + '\n'
        steps = [*START, PROJECT, ONE_PROJECT, CREATE, LIST, DELETE]
        silent = no_page + '''
if M == "DELETE":
    t = tasks.get(int(p.split("/")[-1])); tasks.pop(int(p.split("/")[-1]), None); return s.out(200, {}) if t and t["org"] == org else E(404)
'''
        self.check(('update', ['other_organisation_put_create'], no_page + TASKS % (0, 1, 0), steps),
                   ('deletes and says 404', ['other_organisation_delete_create'], silent + SAFE, steps),
                   ('correct', [], no_page + SAFE, steps))

    def test_records_that_are_called_companies(self):
        route = 'if s.kind(projects, "companies", M, p, B, org, %s, %s, %s): return'
        company = {**PROJECT, 'id': 'company', 'path': '/api/companies', 'json': {'name': 'Globex'}, 'capture': {'company': 'id'}}
        steps = [*START, company, read('companies', '/api/companies'), read('one', '/api/companies/${company}'),
                 {**UPDATE, 'path': '/api/companies/${company}', 'json': {'name': 'Initech'}}, {**DELETE, 'path': '/api/companies/${company}'}]
        self.check(('read', ['other_organisation_one'], route % (1, 0, 0), steps), ('write', ['other_organisation_update'], route % (0, 1, 0), steps),
                   ('list', ['other_organisation_companies'], route % (0, 0, 1), steps), ('correct', [], route % (0, 0, 0), steps))

    def test_records_of_a_member_who_signs_in_later(self):
        route = '''
if p == "/api/employees" and M == "POST":
    users[B["email"]] = {"password": B["password"], "org": org, "email": B["email"]}; return s.out(201, {"id": new()})
if p == "/api/employees": return s.out(200, [u["email"] for u in users.values() if u["org"] == org])
''' + PROJECTS + '\n'
        ron = {'email': 'ron@acme.example', 'password': 'Ninth-Horse-9'}
        manager = [*START, PROJECT, ONE_PROJECT, {'id': 'add', 'kind': 'data_create', 'method': 'POST', 'path': '/api/employees',
                                                  'json': {'name': 'Ron', **ron}, 'expect_status': 201}, read('employees', '/api/employees')]
        people = [('manager', manager), ('employee', [{**BY['login'], 'id': 'login_2', 'json': ron}, CREATE, LIST, ONE, UPDATE, DELETE])]
        self.check(('leak', ['user_2_other_organisation_one'], route + TASKS % (1, 0, 0), [], '', people), ('correct', [], route + SAFE, [], '', people))

    def test_a_list_without_the_marked_field_and_a_list_of_numbers(self):
        visit = {**CREATE, 'json': {'notes': 'first visit', 'patient': 'Dana Levi'}}
        route = 'if p == "/api/tasks" and M == "GET": return s.out(200, [{"patient": t["patient"]} for t in tasks.values() if t["org"] == org or %s])\n'
        steps = [*START, visit, LIST, ONE, {**UPDATE, 'json': {'notes': 'second'}}, DELETE]
        hours = [*START, {**CREATE, 'json': {'date': '${today}', 'hours': 7}}, LIST, ONE, {**UPDATE, 'json': {'hours': 5}}, DELETE]
        self.check(('field', ['other_organisation_adds_to_list'], route % 1 + SAFE, steps), ('field, correct', [], route % 0 + SAFE, steps),
                   ('numbers', ['other_organisation_adds_to_list'], TASKS % (0, 0, 1), hours), ('numbers, correct', [], SAFE, hours))

    def test_a_write_that_names_only_the_organisation(self):
        route = '''
m = re.fullmatch("/api/orgs/([0-9]+)/(tasks|settings)", p)
if m and M != "GET" and int(m.group(1)) != org and not %s: return E(403)
if m and m.group(2) == "tasks" and M == "POST":
    i = new(); tasks[i] = dict(B, id=i, org=int(m.group(1))); return s.out(201, shown(tasks[i]))
if m and M == "PUT": return s.out(200, {"ok": 1})
''' + SAFE
        inside = [*START, {**CREATE, 'path': '/api/orgs/${org}/tasks'}, LIST, ONE, UPDATE, DELETE]
        settings = [*FULL[:-1], {'id': 'set', 'kind': 'data_update', 'method': 'PUT', 'path': '/api/orgs/${org}/settings', 'json': {'phone': '1'}}, DELETE]
        self.check(('create', ['other_organisation_create'], route % 1, inside), ('settings', ['other_organisation_set'], route % 1, settings),
                   ('create, correct', [], route % 0, inside), ('settings, correct', [], route % 0, settings))

    def test_a_record_whose_id_has_a_name_like_a_secret(self):
        cancel = 'm = re.fullmatch("/api/tasks/([0-9]+)/cancel", p)\nif m:\n    tasks[int(m.group(1))]["title"] = "x"; return s.out(200, {})\n' + SAFE
        steps = [*START, {**CREATE, 'capture': {'session_id': 'id'}}, LIST, {'id': 'cancel', 'kind': 'data_delete', 'method': 'POST',
                                                                           'path': '/api/tasks/${session_id}/cancel'}]
        self.check(('leak', ['other_organisation_cancel'], cancel, [*steps[:-1], {**UPDATE, 'path': '/api/tasks/${session_id}'}, steps[-1]]))

    def test_a_visitor_who_moves_an_appointment_or_marks_it_done(self):
        open_put = 'if not me and M == "PUT": tasks[int(p.split("/")[-1])].update(B); return s.out(200, {})'
        booked = [*START, {**CREATE, 'json': {'customer_name': 'Avi', 'start': '10:00'}}, LIST, ONE, {**UPDATE, 'json': {'start': '11:00'}}, DELETE]
        open_done = 'm = re.fullmatch("/api/tasks/([0-9]+)/done", p)\nif m and (not me or tasks[int(m.group(1))]["org"] == org): return s.out(200, {})'
        done = {'id': 'done', 'kind': 'data_update', 'method': 'POST', 'path': '/api/tasks/${task}/done', 'json': {'done': True}}
        page = open_done.replace('s.out(200, {})', 's.out(200, {} if me else "<html>Sign in</html>")')
        steps = [*START, CREATE, LIST, ONE, done, UPDATE, PROJECT, DELETE]
        self.check(('moved', ['no_sign_in_update'], SAFE, booked, open_put), ('done', ['no_sign_in_done'], PROJECTS + '\n' + SAFE, steps, open_done),
                   ('sent to the sign-in page', [], PROJECTS + '\n' + SAFE, steps, page))

    def test_a_record_of_numbers_beside_one_with_text(self):
        steps = [*START, PROJECT, ONE_PROJECT, {**CREATE, 'json': {'hours': 7}}, LIST, ONE, DELETE]
        says_yes = 'if M in ("PUT", "PATCH") and p.startswith("/api/tasks/"): return s.out(200, {})\n' + PROJECTS + '\n' + SAFE
        self.check(('leak', ['other_organisation_put_create'], says_yes, steps), ('correct', [], PROJECTS + '\n' + SAFE, steps))

    def test_a_search_or_a_printout_that_is_a_post(self):
        search = 'if p == "/api/search": return s.out(200, [t["title"] for t in tasks.values() if B["q"] in t["title"] and (%s or t["org"] == org)])\n' + SAFE
        steps = [*FULL[:-1], read('search', '/api/search', method='POST', json={'q': 'Avi'}), DELETE]
        printout = '''m = re.fullmatch("/api/tasks/([0-9]+)/print", p)
if m: return s.out(200, {"text": tasks[int(m.group(1))]["title"]}) if not me or tasks[int(m.group(1))]["org"] == org else E(404)'''
        printed = [*FULL[:-1], read('print', '/api/tasks/${task}/print', method='POST'), DELETE]
        self.check(('search', ['other_organisation_search'], search % 1, steps), ('search, correct', [], search % 0, steps),
                   ('print', ['no_sign_in_print'], SAFE, printed, printout))

    def test_the_last_of_many_records(self):
        many = [{**PROJECT, 'id': f'p{i}', 'capture': {}, 'json': {'name': f'Site {i}'}} for i in range(9)]
        nested = [*START, {**CREATE, 'capture': {}}, LIST]                            # the id is inside: {"task": {"id": 1}}
        inner = 'if p == "/api/tasks" and M == "POST": i = new(); tasks[i] = dict(B, id=i, org=org); return s.out(201, {"task": shown(tasks[i])})\n'
        self.check(('leak', ['other_organisation_get_create'], PROJECTS + '\n' + TASKS % (1, 0, 0), [*START, *many, CREATE, LIST]),
                   ('id inside', ['other_organisation_get_create'], inner + TASKS % (1, 0, 0), nested))

    def test_a_deleted_record_is_noticed_also_where_the_page_goes_on_changing(self):
        no_page = 'if M == "GET" and re.fullmatch("/api/tasks/[0-9]+", p): return E(405)\n'
        trash = no_page + '''
if M == "DELETE" and me:
    t = tasks.get(int(p.split("/")[-1]))
    if t and (t["org"] == org or %s): t.update(title="", state="deleted"); return s.out(202, {"ok": True})
    return E(404)
if M == "GET" and p == "/api/tasks" and me:
    rows = [shown(t) for t in tasks.values() if t["org"] == org]
    for i in [i for i, t in tasks.items() if t["org"] == org and t.get("state") == "deleted"]: del tasks[i]
    return s.out(200, rows)
''' + SAFE
        tip = '''
if p == "/api/tasks" and M == "GET" and me:
    return s.out(200, "<p>Tip " + ("A" if len(orgs) < 3 else str(new())) + "</p><ul>" + "".join("<li>" + t["title"] + "</li>" for t in tasks.values() if t["org"] == org) + "</ul>")
''' + no_page + TASKS
        steps, found = [*START, CREATE, LIST], ['other_organisation_delete_create']
        self.check(('trash', found, trash % 1, steps), ('trash, correct', [], trash % 0, steps),
                   ('tip', ['other_organisation_put_create'], tip % (0, 1, 0), steps), ('tip, correct', [], tip % (0, 0, 0), steps))

    def test_an_organisation_that_is_named_in_the_request(self):
        team = '''
want = s.headers.get("X-Organization")
if p == "/api/team" and me:
    if want != orgs[org] and not %d: return E(403)
    return s.out(200, {"asked_by": me, "team": [u["email"] for u in users.values() if orgs[u["org"]] == want]})
if want and me and want != orgs[org]: return E(403)
''' + SAFE
        login = {**START[3], 'capture': {**START[3].get('capture', {}), 'company': 'company'}}
        steps = [*START[:3], login, *START[4:], *({**s, 'headers': {'X-Organization': '${company}'}}
                                                 for s in (CREATE, LIST, ONE, read('team', '/api/team'), UPDATE, DELETE))]
        self.check(('leak', ['other_organisation_team'], team % 1, steps), ('correct', [], team % 0, steps))

    def test_a_company_that_its_short_name_opens(self):
        company = '''
sl = lambda n: n.lower().replace(" ", "-")
if me and p == "/api/companies" and M == "POST": i = new(); projects[i] = dict(B, id=i, org=org); return s.out(201, {"slug": sl(B["name"])})
if me and p == "/api/companies": return s.out(200, [shown(r) for r in projects.values() if r["org"] == org])
if me and p.startswith("/api/companies/") and M == "GET":
    r = next((r for r in projects.values() if sl(r["name"]) == p.split("/")[-1]), None)
    return s.out(200, dict(shown(r), asked_by=me["email"])) if r and (r["org"] == org or %d) else E(404)
'''
        steps = [*START, {**PROJECT, 'id': 'company', 'path': '/api/companies', 'json': {'name': 'Globex Ltd', 'tax_number': '514000000'},
                          'capture': {'company': 'slug'}}, read('companies', '/api/companies'), read('one', '/api/companies/${company}')]
        self.check(('leak', ['other_organisation_one'], company % 1, steps), ('correct', [], company % 0, steps))

    def test_a_profile_of_an_organisation_that_a_header_names(self):
        profile = '''
want = s.headers.get("X-Organization")
if p == "/api/company" and me:
    if want != orgs[org] and not %d: return E(403)
    return s.out(200, {"company": want, "bank_account": 5550000 + next(i for i, n in orgs.items() if n == want)})
if want and me and want != orgs[org]: return E(403)
''' + SAFE
        login = {**START[3], 'capture': {**START[3].get('capture', {}), 'company': 'company'}}
        steps = [*START[:3], login, *START[4:], *({**s, 'headers': {'X-Organization': '${company}'}}
                                                 for s in (CREATE, LIST, ONE, read('company', '/api/company'), UPDATE, DELETE))]
        self.check(('leak', ['other_organisation_company'], profile % 1, steps), ('correct', [], profile % 0, steps))

    def test_a_refusal_that_tells_the_record(self):
        refusal = 't = tasks.get(int(p.split("/")[-1])) if M == "GET" and re.fullmatch("/api/tasks/[0-9]+", p) else None\nif t and t["org"] != org: return s.out(%s)\n' + SAFE
        self.check(('403', ['other_organisation_one'], refusal % '403, {"error": t["title"] + " is not yours"}', FULL),
                   ('404', ['other_organisation_one'], refusal % '404, shown(t)', FULL), ('correct', [], refusal % '403, {"error": "not yours"}', FULL))


class CorrectOnesPass(Shapes):
    def test_a_page_with_a_tip_that_changes(self):
        tip = 'if p == "/api/home": last.append(0); return s.out(200, {"tip": "A" if len(orgs) < 3 else str(len(last)), "tasks": [t["title"] for t in tasks.values() if t["org"] == org%s]})\n' + SAFE
        steps = [*FULL[:-1], read('home', '/api/home'), DELETE]
        self.check(('correct', [], tip % '', steps), ('leak', ['other_organisation_home'], tip % ' or 1', steps))

    def test_a_refusal_that_repeats_what_it_was_sent(self):
        route = '''
want = s.headers.get("X-Organization")
if want and me and want != orgs[org]: return s.out(403, {"error": "אינך חבר ב-" + want})
if me and M == "PUT" and tasks[int(p.split("/")[-1])]["org"] != org: return s.out(403, {"error": "not yours", "you_sent": B})
''' + SAFE
        login = {**START[3], 'capture': {**START[3].get('capture', {}), 'company': 'company'}}
        steps = [*({**s, 'headers': {'X-Organization': '${company}'}} for s in (CREATE, LIST, ONE)), {**UPDATE, 'json': {'about': 'x' * 400, 'title': '${company}'}}, DELETE]
        self.check(('correct', [], route, [*START[:3], login, *START[4:], *steps]))

    def test_a_catalogue_that_all_share_where_a_header_names_the_organisation(self):
        plans = 'if p == "/api/plans" and me: return s.out(200, [{"plan": "basic", "price": 49}, {"plan": "pro", "price": 99}])\n' + SAFE
        login = {**START[3], 'capture': {**START[3].get('capture', {}), 'company': 'company'}}
        self.check(('correct', [], plans, [*START[:3], login, *START[4:], *(
            {**s, 'headers': {'X-Organization': '${company}'}} for s in (CREATE, LIST, ONE, read('plans', '/api/plans'), UPDATE, DELETE))]))

    def test_a_page_that_shows_one_record_at_a_time(self):
        page = '''
if p == "/api/home" and me:
    last.append(org); mine = [t["title"] for t in tasks.values() if t["org"] == org]
    return s.out(200, {"idea": mine[0] if mine and last.count(org) %% 4 != %d else "Plan your week"})
''' + SAFE
        steps = [*FULL[:-1], read('home', '/api/home'), DELETE]
        self.check(*((f'at read {n}', [], page % n, steps) for n in range(4)))

    def test_a_page_that_shows_a_record_seldom(self):
        page = '''
if p == "/api/home" and me:
    last.append(org); n = last.count(org); mine = [t["title"] for t in tasks.values() if t["org"] == org]
    return s.out(200, {"idea": mine[0] if mine and (n < 4 or n %% 20 == %d) else "Plan your week"})
''' + SAFE
        steps = [*FULL[:-1], read('home', '/api/home'), DELETE]
        self.check(*((f'at read {n}', [], page % n, steps) for n in (0, 12)))

    PAGE = '''
if M == "GET" and re.fullmatch("/api/tasks/[0-9]+", p): return E(405)
if M == "PUT" and p.endswith("/note"):
    t = tasks.get(int(p.split("/")[-2])); own = t and t["org"] == org
    if t and (own or %d): t.update(B)
    return s.out(200, {"ok": True}) if own else E(404)
if p == "/api/tasks" and M == "GET" and me:
    last.append(org); n = last.count(org)
    rows = [x for t in tasks.values() if t["org"] == org for x in (t["title"], t.get("about"))]
    return s.out(200, "<html>\\n" + (%s) + "".join("<p>%%s</p>\\n" %% x for x in rows) + "</html>")
''' + SAFE
    NOTES = [*START, {**CREATE, 'json': {'title': 'Call Avi', 'about': 'Now'}}, LIST, {**UPDATE, 'path': '/api/tasks/${task}/note', 'json': {'about': 'Later'}}, DELETE]

    WRITTEN = 'if M != "GET": last[:] = [last[0]]'

    def test_a_line_that_comes_and_goes_hides_no_change(self):
        # n: the reads of the page since the last write. The line moves all that is under it to another place
        for shown in ('n == 2', 'n in (3, 11)', 'n % 9 == 4'):
            line = '"<p>Drink water</p>\\n" * (len(orgs) > 2 and (' + shown + '))'
            self.check((f'leak {shown}', ['other_organisation_update'], self.PAGE % (1, line), self.NOTES, self.WRITTEN),
                       (f'correct {shown}', [], self.PAGE % (0, line), self.NOTES, self.WRITTEN))

    def test_a_list_of_what_its_owner_opened_is_no_change(self):
        # opening a record writes a line into the list; the list is read first, so the line of the last round shows only at the next reading
        opened = '''
if p == "/api/tasks" and M == "GET" and me:
    return s.out(200, [*(t for t in tasks.values() if t["org"] == org), *reversed([x for x in last[1:] if x["org"] == org])])
one = re.fullmatch("/api/tasks/([0-9]+)", p)
if M == "GET" and one and tasks.get(int(one[1]), {}).get("org") == org: last.append({"org": org, "opened": len(last)})
''' + SAFE
        self.check(('correct', [], opened, FULL), ('leak', ['other_organisation_update'], opened.replace(SAFE, TASKS % (0, 1, 0)), FULL))

    def test_a_line_that_comes_back_late_is_no_change(self):
        line = '"<p>" + ("Rest" if n < %d and len(orgs) > 2 else "Drink water") + "</p>\\n"'
        self.check(*((f'after {n}', [], self.PAGE % (0, line % n), self.NOTES, self.WRITTEN) for n in (12, 25)))

    def test_a_page_that_counts_the_seconds(self):
        self.wait.stop()
        page = 'if M != "GET": time.sleep(1.1)\nif p == "/api/home": return s.out(200, {"up": int(time.monotonic()) % 1000, "tasks": [t["title"] for t in tasks.values() if t["org"] == org]})\n' + SAFE
        self.check(('correct', [], page, [*FULL[:-1], read('home', '/api/home'), DELETE]))

    def test_a_freed_hour_that_is_booked_again_and_two_bookings_at_once(self):
        taken = 'if M == "POST" and any(t["org"] == org and t["slot"] == B["slot"] for t in tasks.values()): return E(409)\n' + SAFE
        book = {**CREATE, 'json': {'customer_name': 'Avi', 'slot': '${date_plus_2} 10:00'}}
        rest = [LIST, ONE, {**UPDATE, 'json': {'customer_name': 'Beni'}}, DELETE]
        self.check(('again', [], taken, [*START, book, *rest, {**book, 'id': 'again', 'capture': {}}]),
                   ('at once', [], taken, [*START, {**book, 'concurrent': 2, 'expect_accepted': 1}, *rest]))

    def test_an_empty_list_and_an_empty_page_for_a_stranger(self):
        route = '''
if p == "/api/tasks" and M == "POST" and (projects.get(int(B["project_id"])) or {}).get("org") != org: return E(404)
if q.get("project_id"): return s.out(200, [shown(t) for t in tasks.values() if t["org"] == org and str(t["project_id"]) == q["project_id"]])
if p.startswith("/projects/"): return s.out(200, "<div id=app></div><script src=/app.js></script>")
''' + PROJECTS + '\n' + SAFE
        steps = [*START, PROJECT, ONE_PROJECT, {'id': 'frame', 'kind': 'responsive', 'path': '/projects/${project}'},
                 {**CREATE, 'json': {'title': 'Call Avi', 'project_id': '${project}'}}, {**LIST, 'path': '/api/tasks?project_id=${project}'}, ONE, UPDATE, DELETE]
        self.check(('correct', [], route, steps))

    def test_records_that_every_organisation_numbers_from_one(self):
        route = '''
mine = {t["number"]: t for t in tasks.values() if t["org"] == org}
if p == "/api/tasks" and M == "POST": i = new(); tasks[i] = dict(B, id=i, org=org, number=1001 + len(mine)); return s.out(201, {"number": tasks[i]["number"]})
if p == "/api/tasks": return s.out(200, [{"number": n, "title": t.get("title")} for n, t in mine.items()])
t = mine.get(int(p.split("/")[-1])) if re.fullmatch("/api/tasks/[0-9]+", p) else None
if not t: return E(404)
if M == "GET": return s.out(200, {"number": t["number"], "title": t.get("title"), "hours": t.get("hours")})
if M == "DELETE": del tasks[t["id"]]
else: t.update(B)
return s.out(200, {})'''
        create = {**CREATE, 'capture': {'task': 'number'}}
        self.check(('text', [], route, [*START, create, LIST, ONE, UPDATE, DELETE]),
                   ('numbers', [], route, [*START, {**create, 'json': {'hours': 7}}, LIST, ONE, {**UPDATE, 'json': {'hours': 5}}, DELETE]))

    def test_a_key_that_opens_the_record_to_whoever_has_it(self):
        booked = 'if p == "/api/tasks" and M == "POST" and me: i = new(); tasks[i] = dict(B, id=i, org=org, cancel_code="a1" + secrets.token_hex(6)); return s.out(201, shown(tasks[i]))'
        cancel = booked + '''
if p == "/api/cancel":
    k = next((k for k, t in tasks.items() if t["cancel_code"] == B["code"]), None)
    if k is None: return E(404)
    del tasks[k]; return s.out(200, {})'''
        for name in ('cancel_code', 'code'):
            steps = [*START, {**CREATE, 'capture': {'task': 'id', name: 'cancel_code'}}, LIST, ONE, UPDATE,
                     {'id': 'cancel', 'kind': 'data_delete', 'method': 'POST', 'path': '/api/cancel', 'json': {'code': '${%s}' % name}}]
            self.check((name, [], SAFE, steps, cancel))
        key = 'me = sess.get(s.headers.get("X-Api-Key")); org = me["org"] if me else None'
        steps = [*START[:3], {**BY['login'], 'capture': {'api_key': 'token'}}, START[4],
                 *({**x, 'headers': {'X-Api-Key': '${api_key}'}} for x in (CREATE, LIST, ONE, UPDATE, DELETE))]
        self.check(('header', [], SAFE, steps, key))

    def test_a_catalogue_that_all_share_and_a_public_booking_form(self):
        catalogue = 'if p == "/api/templates": return s.out(200, [{"id": 1}])\nif p == "/api/from" and M == "POST": i = new(); tasks[i] = dict(title="t", id=i, org=org); return s.out(201, {"id": i})\n'
        use = [read('templates', '/api/templates', capture={'template': '[0].id'}),
               {**CREATE, 'id': 'from', 'path': '/api/from', 'json': {'template': '${template}'}, 'capture': {}}]
        form = 'm = re.fullmatch("/api/book/([0-9]+)", p)\nif m and M == "POST": i = new(); tasks[i] = dict(B, id=i, org=int(m.group(1))); return s.out(201, {})'
        booking = {**CREATE, 'id': 'book', 'path': '/api/book/${org}', 'json': {'customer_name': 'Gadi'}, 'capture': {}}
        self.check(('catalogue', [], catalogue + SAFE, [*START, CREATE, LIST, ONE, *use, UPDATE, DELETE]),
                   ('form', [], SAFE, [*START, CREATE, booking, LIST, ONE, UPDATE, DELETE], form))


class Echo(unittest.TestCase):
    def test_what_was_sent_and_is_repeated_is_an_echo(self):
        for sent, answer, left in (('Acme bcdf', 'you are not in Acme bcdf.', False), ('Acme bcdf', 'אינך חבר ב-Acme bcdf', False),
                                   ('Acmebcdf', 'אין גישה לAcmebcdf', False), ("Dana's bcdf", 'not in Dana&#x27;s bcdf', False),
                                   ('Acme bcdf', r'{"error": "not in:\nacme-bcdf"}', False), ('a.bcdf@x.example', 'no a.bcdf@x.example.', False),
                                   ('Call Avi', 'Call Avi bcdf', True), ('bcdf', '["dana.bcdf@acme.example"]', True), ('Acme bcdf', 'dana@bcdf', True)):
            self.assertEqual('bcdf' in tenants._without(answer, ['/x', {'H': sent}, None], ('bcdf',), True), left, (sent, answer))
        for sent, answer, left in (('Acme bcdf', '{"name": "Acme bcdf"}', False), ('כהן "bcdf"', json.dumps({'name': 'כהן "bcdf"'}), False),
                                   ('acme-bcdf', '{"slug": "acme-bcdf", "name": "Acme bcdf"}', True), ('Acme bcdf', '["dana.bcdf"]', True),
                                   ('bcdf', '["dana.bcdf"]', True)):
            self.assertEqual('bcdf' in tenants._without(answer, ['/x', {'H': sent}, None], ('bcdf',), False), left, (sent, answer))


class Time(unittest.TestCase):
    def test_a_slow_product_ends_the_check_and_keeps_the_results_of_the_plan(self):
        from pathlib import Path
        source = open('omni_prod/web_saas_tenant_isolation.py', encoding='utf-8').read().replace('_MAX_SECONDS = 90', '_MAX_SECONDS = 2')
        late = open('omni_prod/web_saas_tenant_isolation.py', encoding='utf-8').read().replace('time.monotonic(), 150', 'time.monotonic(), 0')
        slow = 'time.sleep(0.4 if M == "GET" else 0)\n' + SAFE
        lists = [read(f'list_{i}', f'/api/tasks?page={i}') for i in range(8)]
        with mock.patch.object(Path, 'read_text', lambda self, **k: source), mock.patch.dict(os.environ, {tenants.TENANT_FLAG: 'on'}):
            failed, report = run(slow, [*START, CREATE, *lists, ONE, UPDATE, DELETE])
        self.assertEqual(failed, {'two_organisations'})
        self.assertIn('more than 2 seconds', next(c['detail'] for c in report['checks'] if not c['passed']))
        self.assertGreater(len([c for c in report['checks'] if c['passed']]), 10)
        with mock.patch.object(Path, 'read_text', lambda self, **k: late), mock.patch.dict(os.environ, {tenants.TENANT_FLAG: 'on'}):
            self.assertEqual(run(SAFE, FULL)[0], {'two_organisations'})          # the plan took the time of the whole run

    def test_which_difference_between_two_answers_is_a_clock(self):
        for was, now, same in (('10:00', '11:00', False), ('10:00', '10:01', True), ('10:01', '10:00', False), (1766640000, 1766640030, True),
                               (1766640000, 1766650000, False), ('2026-12-25T10:00:00Z', '2026-12-25T10:00:20Z', True), (3, 4, False),
                               ('2026-12-25T10:00:00Z', '2026-12-26T10:00:00Z', False), ('a', 'b', False), (1766640000000, 1766640009000, True)):
            self.assertIs(tenants._same({'x': was}, {'x': now}), same, (was, now))
        self.assertFalse(tenants._same({'x': 1}, {'x': 1, 'y': 2}))


class Words(unittest.TestCase):
    def test_a_site_of_one_business_is_not_a_product_for_many(self):
        for text, wanted in (('אתר לרשת מסעדות: לכל סניף עמוד משלו עם שעות פתיחה', False), ('Each team has its own page with results', False),
                             ('אתר למוסך, לא כמו מוסך אחר', False), ('Import customers from another company', False),
                             ('Every branch has its own calendar', False), ('Each team has its own data', True),
                             ('SaaS platform where businesses sign up and manage their own clients', True),
                             ('Staff cannot open files of a different clinic', True), ('אין גישה לנתונים של סניף אחר', True)):
            self.assertIs(tenants.organisations_required({'prompt': text, 'user_roles': ['admin']}), wanted, text)


if __name__ == '__main__':
    unittest.main()
