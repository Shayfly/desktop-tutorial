"""E07 stage 3: users, organisations and permissions of a built business system come from a tested file of the platform.

The product here is a real server that uses the kit, judged by the real chain: the behavioural acceptance, the sign-in
checks of site_auth_v2 (switched on as that flag does it), the two-organisation check, and the real request policy of the sandbox. Mutations:
tests/negative_controls/business_kit.json.
"""
import ast
from concurrent.futures import ThreadPoolExecutor
import csv
import http.client
import http.server
import io
import json
import os
import random
import socket
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from omni_prod import behavior_acceptance as behavior
from omni_prod import business_kit as B
from omni_prod import web_saas_tenant_isolation as tenants
from omni_prod.autonomous_core import AutonomousProductEngine, ExecutionReport
from omni_prod.behavior_acceptance import BehaviorAcceptanceExecutor
from omni_prod.business_kit import business_kit as kit_module
from omni_prod.business_kit.business_kit import Kit, Refused, Store
from omni_prod.product_spec import ProductSpec
from tests.test_behavior_acceptance_in_build import repository
from tests.test_sandbox_callers_real_policy import Inner, StubRunner
from tests.test_tenant_isolation_check import product as product_without_the_kit
from tests.kit_inside import Inside, as_the_kit, database, store_of

ROOT = Path(__file__).resolve().parent.parent
APP = r'''
import http.server, json, os, re
from business_kit import Kit, Refused
kit = Kit(os.path.join(os.environ["DATA_DIR"], "app.db"), tables={"tasks": {"title": "text required", "hours": "integer"}},
          roles={"admin": "*", "member": {"tasks": "read"}})
class H(http.server.BaseHTTPRequestHandler):
    def out(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def handle_any(self):
        if kit.handle(self): return
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if self.path == "/health": return self.out(200, {"ok": True})
        if self.path == "/activity": return self.out(200, {"reads": "/auth/activity", "file": "/auth/activity.csv"})
        try:
            store, one = kit.store(self.headers), re.fullmatch("/api/tasks/([0-9a-f]+)", self.path)
            if one and self.command == "GET": return self.out(200, store.get("tasks", one.group(1)))
            if one and self.command == "PUT": return self.out(200, store.update("tasks", one.group(1), body))
            if one and self.command == "DELETE": return self.out(200, store.delete("tasks", one.group(1)))
            if self.path == "/api/tasks" and self.command == "POST": return self.out(201, store.create("tasks", body))
            if self.path == "/api/tasks": return self.out(200, store.list("tasks"))
            self.out(404, {"error": "no such address"})
        except Refused as no: self.out(no.status, {"error": str(no)})
    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = handle_any
    def log_message(self, *a): pass
http.server.ThreadingHTTPServer(("127.0.0.1", int(os.environ["PORT"])), H).serve_forever()
'''
ME = {'email': 'dana@acme.example', 'password': 'Correct-Horse-9'}
STEPS = [
    {'id': 'health', 'kind': 'api_smoke', 'path': '/health'},
    {'id': 'page', 'kind': 'responsive', 'path': '/health'},
    {'id': 'signup', 'kind': 'auth', 'method': 'POST', 'path': '/auth/signup', 'json': {**ME, 'organization': 'Acme'}, 'expect_status': 201},
    {'id': 'login', 'kind': 'auth', 'method': 'POST', 'path': '/auth/login', 'json': ME},
    {'id': 'who', 'kind': 'role', 'path': '/auth/me'},
    {'id': 'create', 'kind': 'data_create', 'method': 'POST', 'path': '/api/tasks', 'json': {'title': 'Call Avi', 'hours': 2},
     'expect_status': 201, 'capture': {'task': 'id'}},
    {'id': 'list', 'kind': 'data_read', 'path': '/api/tasks'},
    {'id': 'one', 'kind': 'data_read', 'path': '/api/tasks/${task}'},
    {'id': 'update', 'kind': 'data_update', 'method': 'PUT', 'path': '/api/tasks/${task}', 'json': {'title': 'Call Beni'}},
    {'id': 'delete', 'kind': 'data_delete', 'method': 'DELETE', 'path': '/api/tasks/${task}'},
]
SCOPE = {'prompt': 'ניהול משימות: כל ארגון רואה רק את המשימות שלו. עריכה ומחיקה של משימה.', 'user_roles': ['admin', 'member'],
         'infrastructure': [], 'required_integrations': []}
ACCEPTANCE = [{'id': 'A1', 'requirement_id': 'R1', 'text': 'works'}]
SPEC = ProductSpec.from_dict({'title': 'T', 'summary': 'S', 'stack': ['python'], 'requirements': [{'id': 'R1', 'text': 'tasks'}],
                              'acceptance': ACCEPTANCE})


def free_port():
    """Not one that the system gives out by itself (32768 and up): another test took such a port before the product started."""
    for port in random.SystemRandom().sample(range(20000, 32000), 50):
        with socket.socket() as s:
            try:
                s.bind(('127.0.0.1', port))
                return port
            except OSError:
                continue
    raise RuntimeError('no free port')


def product(app=APP):
    repo = repository(bug=False, plan_steps=[{'method': 'GET', 'expect_status': 200, 'acceptance_ids': ['A1'], **s} for s in STEPS])
    manifest = json.loads(repo['.omni/project.json'])
    manifest.update(port=free_port(), health_path='/health')
    manifest['web_saas_acceptance']['required_kinds'] = ['api_smoke']
    return {'app.py': app, '.omni/project.json': json.dumps(manifest)}


def flags(**values):
    return mock.patch.dict(os.environ, values)


class Architect:
    def create_spec(self, prompt):
        return SPEC


def engine():
    acceptance = BehaviorAcceptanceExecutor(Inner(StubRunner()))
    acceptance.scope = SCOPE
    return AutonomousProductEngine(architect=Architect(), generator=None, executor=acceptance, repairer=None), acceptance


class TheBuild(unittest.TestCase):
    def judged(self):
        e, acceptance = engine()
        with flags(OMNI_BUSINESS_KIT='on', OMNI_TENANT_ISOLATION_CHECK='on'):
            self.assertEqual(B.install(e, contract=SCOPE), 'on')
            result = e.executor.execute(repository=e.repository_transform(product()), spec=SPEC)
        self.assertTrue(result.passed, result.failures)
        self.assertEqual(B.report(e), {'applies': True, 'why': 'separate organisations', 'status': 'pass', 'findings': []})
        return {c['step_id'] for c in acceptance.last_report['checks']}

    def test_a_product_on_the_kit_passes_the_two_organisation_check(self):
        self.assertLessEqual({'other_organisation_one', 'other_organisation_update', 'other_organisation_delete',
                              'no_sign_in_one'}, self.judged())

    def test_the_kit_passes_the_sign_in_checks_of_site_auth_v2(self):
        source = (ROOT / 'omni_prod/web_saas_auth_hardening.py').read_text(encoding='utf-8')
        script = behavior._SCRIPT.replace('mod.WebSaaSAcceptanceRunner(', 'mod.HardenedAcceptanceRunner(')     # as the flag does
        with mock.patch.object(behavior, '_RUNNER_SOURCE', behavior._RUNNER_SOURCE + '\n\n' + source), \
                mock.patch.object(behavior, '_SCRIPT', script):
            ran = self.judged()
        self.assertEqual({r for r in ran if r.startswith('auth_')}, {
            'auth_cookie_set', 'auth_cookie_flags', 'auth_token_rotation', 'auth_logout_server_side', 'auth_uniform_error',
            'auth_rate_limit', 'auth_rate_limit_per_client'})

    def test_a_product_that_leaves_the_kit_aside_fails_with_the_reason(self):
        around = APP.replace('import http.server', 'import sqlite3, http.server').replace('class H(', 'sqlite3.connect("x")\nclass H(')
        for app, code in ((around, 'KIT_BYPASSED'), ('ACTIVITY = "/auth/activity"\n', 'KIT_NOT_USED'),
                          (APP.replace('/auth/activity', '/none'), 'KIT_NO_ACTIVITY_SCREEN')):
            self.assertEqual([f['code'] for f in B.check({**product(app), B.FILE: B.SOURCE})], [code])
        self.assertEqual([f['code'] for f in B.check({**product(), B.FILE: B.SOURCE + '\n'})], ['KIT_CHANGED'])
        self.assertEqual(B.check({**product(), B.FILE: B.SOURCE, 'tests/test_app.py': 'import sqlite3\nsqlite3.connect("x")\n'}), [])
        inner = SimpleNamespace(execute=lambda **_: ExecutionReport(True, (), ''))
        report = B.BusinessKitExecutor(inner).execute(repository={**product(around), B.FILE: B.SOURCE}, spec=SPEC)
        self.assertFalse(report.passed)
        self.assertEqual([f.acceptance_id for f in report.failures], ['business-kit:KIT_BYPASSED'])

    def test_a_product_that_reads_inside_the_kit_fails(self):
        for old, new in (('return self.out(200, store.list("tasks"))', 'db = kit._read(); return self.out(200, [])'),
                         ('return self.out(200, store.list("tasks"))', 'store._kit; return self.out(200, [])'),
                         ('import Kit, Refused', 'import Kit, Refused, sqlite3'),
                         ('return self.out(200, store.list("tasks"))', 'return self.out(200, kit._activity({"org_id": self.path}, "", 9))'),
                         ('return self.out(200, store.list("tasks"))', 'store._user["org_id"] = self.path; return self.out(200, store.list("tasks"))'),
                         ('return self.out(200, store.list("tasks"))', 'mine = kit.store(self.headers); mine._user = {}; return self.out(200, [])'),
                         ('class H(', 'def rows(): return Kit._read(kit)\nclass H('),
                         ('class H(', 'class My(Kit): pass\nclass H('),
                         ('import Kit, Refused', 'import Kit, Refused, Store as S\ndef of(k, o): return S(k, {"org_id": o})'),
                         ('class H(', 'import business_kit\nclass My(business_kit.Kit): pass\nclass H('),
                         ('class H(', 'kit.tables["x"] = {}\nclass H('),
                         ('class H(', 'self = object\nself.kit.roles = {}\nclass H('),
                         ('class H(', 'from . import business_kit as b\nclass Store: pass\ndef of(o): return b.Store(kit, {"org_id": o})\nclass H('),
                         ('class H(', 'import app.business_kit\nclass Store: pass\ndef of(o): return app.business_kit.Store(kit, {"org_id": o})\nclass H('),
                         ('import Kit, Refused', 'import Kit, Refused, Store\ndef of(k, o): return Store(k, {"org_id": o})'),
                         ('import Kit, Refused', 'import Kit, Refused\nimport business_kit as b\nq = b.sqlite3')):
            self.assertIn(old, APP)
            self.assertEqual([f['code'] for f in B.check({**product(APP.replace(old, new)), B.FILE: B.SOURCE})], ['KIT_BYPASSED'], new)
        own = APP.replace('    def handle_any(self):', '    def _read(self): return 1\n    def handle_any(self):\n        self._read(); self.server._kit = kit; self.server._kit.store(self.headers); self.server.cache._read(); helpers._write(1)')
        own += '''
class Store:
    pass
def branches(headers):
    records = kit.store(headers)
    out = [Store(), models.Store(1), Shops(1)] and records.list("tasks")
    for store in out:
        store["total"] = records.sum("tasks", "hours")
        store.total = 1
    store = Store()
    store.total += 1
    return out
'''
        own = own.replace('import Kit, Refused', 'import Kit, Refused\nfrom business_kit import Store as Records\nimport helpers, models\nfrom models import Shop as Shops')
        self.assertEqual(B.check({**product(own), B.FILE: B.SOURCE, 'helpers.py': 'def _write(x): pass\n'}), [])

    def test_the_platform_puts_its_own_file_back_after_every_step(self):
        e, _ = engine()
        with flags(OMNI_BUSINESS_KIT='on'):
            B.install(e, contract=SCOPE)
        self.assertEqual(e.repository_transform({'app.py': APP, B.FILE: 'def store(): pass\n'})[B.FILE], B.SOURCE)

    def test_the_generator_is_told_once_and_gets_the_manual(self):
        e, _ = engine()
        with flags(OMNI_BUSINESS_KIT='on'):
            B.install(e, contract=SCOPE)
            B.install(e, contract=SCOPE)
        told = [r.text for r in e.architect.create_spec('x').requirements if r.id == B.REQUIREMENT]
        self.assertEqual(len(told), 1)
        self.assertIn('kit = Kit(os.path.join(os.environ["DATA_DIR"], "app.db")', told[0])

    def test_off_by_default_and_then_nothing_is_touched(self):
        for value, install in ((None, 'flag_off'), ('off', 'flag_off')):
            e, _ = engine()
            before = (e.architect, e.executor, getattr(e, 'repository_transform', None))
            with flags(**({} if value is None else {B.FLAG: value})):
                if value is None:
                    os.environ.pop(B.FLAG, None)
                self.assertEqual(B.install(e, contract=SCOPE), install)
            self.assertEqual((e.architect, e.executor, getattr(e, 'repository_transform', None)), before)
            self.assertIsNone(B.report(e))
        with flags(OMNI_BUSINESS_KIT='yes'), self.assertRaises(ValueError):
            B.install(engine()[0], contract=SCOPE)

    def test_which_builds_get_it(self):
        def contract(prompt, roles=('admin',), **more):
            return {'prompt': prompt, 'user_roles': list(roles), **more}
        for no in ('Users sign in. No attachments.', 'יומן אישי עם התחברות, ללא הרשאות מיוחדות', 'יומן אישי עם התחברות. בלי העלאת קבצים'):
            self.assertIs(B.applies(contract(no))[0], False, no)
        for want, given in ((True, SCOPE), (True, contract('מערכת למרפאה עם הרשאות לרופא ולמזכירה')),
                            (True, contract('A CRM with permissions per employee')),
                            (False, contract('רשימת קניות אישית')), (False, None), (False, {}),
                            (False, contract('ניהול הרשאות. Sign-in: NONE', roles=()))):
            self.assertIs(B.applies(given)[0], want, given)
        with flags(OMNI_BUSINESS_KIT='on'):
            self.assertEqual(B.install(engine()[0], contract=SCOPE, is_game=True), 'not_applicable')

    def test_a_later_change_keeps_the_kit_the_product_was_built_with(self):
        inner = SimpleNamespace(execute=lambda **_: ExecutionReport(True, (), ''))
        self.assertIs(B.guard_change(inner, {'app.py': APP}), inner)
        old = {'app.py': APP, B.FILE: f'"""{B.TITLE} An older kit."""\n'}
        guard = B.guard_change(inner, old)
        self.assertTrue(guard.execute(repository=old, spec=SPEC).passed)
        self.assertFalse(guard.execute(repository={**old, B.FILE: ''}, spec=SPEC).passed)

    def test_a_file_of_the_products_own_with_that_name_is_not_the_kit(self):
        inner, own = SimpleNamespace(execute=lambda **_: ExecutionReport(True, (), '')), {'app.py': 'import business_kit\n', B.FILE: 'PRICES = {}\n'}
        self.assertTrue(B.held({B.FILE: B.SOURCE}))
        self.assertFalse(B.held(own))
        self.assertIs(B.guard_change(inner, own), inner)
        plain = {**product_without_the_kit(), B.FILE: 'PRICES = {}\n'}
        with flags(OMNI_BUSINESS_KIT='off', OMNI_TENANT_ISOLATION_CHECK='off'):
            e, acceptance = engine()
            result = e.executor.execute(repository=plain, spec=SPEC)
        self.assertTrue(result.passed, result.failures)
        self.assertEqual([], [c['step_id'] for c in acceptance.last_report['checks'] if c['kind'] in ('tenant_isolation', 'business_kit')])

    def test_the_worker_installs_it_guards_changes_and_keeps_the_evidence(self):
        from tests.worker_build_source import worker_build_source
        source = worker_build_source()
        self.assertIn("install_business_kit(engine, contract=request.get('build_contract')", source)
        self.assertIn("evidence['business_kit'] = _business_kit", source)
        self.assertIn('executor = guard_change(executor, repository, history=lambda: workspace.history(project_id))', (ROOT / 'omni_prod/worker_tasks.py').read_text(encoding='utf-8'))


class TheKit(unittest.TestCase):
    TABLES = {'customers': {'name': 'text required', 'phone': 'text'},
              'orders': {'customer_id': 'ref customers required', 'total': 'real', 'done': 'bool'}}
    ROLES = {'admin': '*', 'member': {'customers': 'read create update'}}

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path, self.asked = folder.name + '/app.db', 0
        self.kit = Kit(self.path, tables=self.TABLES, roles=self.ROLES)

    def ask(self, method, path, body=None, cookie='', peer=None):
        self.asked += 1
        status, data, extra = self.kit.auth(method, path, body, {'cookie': cookie}, peer or f'10.0.0.{self.asked}')
        return status, data, dict(extra).get('Set-Cookie', '').split(';')[0]

    def join(self, email, **how):
        status, data, cookie = self.ask('POST', '/auth/signup', {'email': email, 'password': 'long-enough', **how})
        self.assertEqual(status, 201, data)
        return data, cookie, store_of(self.kit, {'Cookie': cookie})

    def refused(self, status, call, *args, **kwargs):
        with self.assertRaises(Refused) as no:
            call(*args, **kwargs)
        self.assertEqual(no.exception.status, status, no.exception)

    def two(self):
        return self.join('a@x.example', organization='A'), self.join('b@x.example', organization='B')

    def test_another_organisation_never_reaches_a_record_even_with_its_id(self):
        (_, _, a), (_, _, b) = self.two()
        mine = a.create('customers', {'name': 'Dana'})
        self.refused(404, b.get, 'customers', mine['id'])
        self.refused(404, b.update, 'customers', mine['id'], {'name': 'x'})
        self.refused(404, b.delete, 'customers', mine['id'])
        self.assertEqual(b.list('customers'), [])
        self.refused(404, b.create, 'orders', {'customer_id': mine['id']})
        self.refused(400, b.create, 'customers', {'name': 'x', 'org_id': a.user['org_id']})
        self.assertEqual(a.get('customers', mine['id']), mine)

    def test_what_a_role_was_not_given_is_refused(self):
        _, cookie, admin = self.join('a@x.example', organization='A')
        code = self.ask('POST', '/auth/invitations', {'role': 'member'}, cookie)[1]['invitation']
        _, member_cookie, member = self.join('m@x.example', invitation=code)
        dana = member.create('customers', {'name': 'Dana'})
        self.assertEqual(admin.get('customers', dana['id'])['name'], 'Dana')          # the same organisation
        self.refused(403, member.delete, 'customers', dana['id'])
        for call in (lambda: member.list('orders'), lambda: member.create('orders', {})):
            self.refused(403, call)
        for method, path in (('GET', '/auth/members'), ('POST', '/auth/invitations'), ('DELETE', '/auth/members/' + admin.user['id'])):
            self.assertEqual(self.ask(method, path, {'role': 'admin'}, member_cookie)[0], 403)
        self.assertEqual(self.ask('POST', '/auth/signup', {'email': 'c@x.example', 'password': 'long-enough', 'invitation': code})[0], 400)

    def test_a_store_is_made_only_for_the_user_who_is_signed_in(self):
        a = self.join('a@x.example', organization='a')[2]
        for make in (Store, type(a)):
            with self.assertRaisesRegex(TypeError, 'kit.store'):
                make(self.kit, {'org_id': a.user['org_id'], 'role': 'admin', 'id': ''})

    def test_no_class_is_made_from_the_kit(self):
        for base in (Kit, Store):
            with self.assertRaisesRegex(TypeError, 'no class is made from the kit'):
                type('Report', (base,), {'__module__': 'app'})

    def test_what_a_product_does_to_the_user_it_shows_opens_nothing(self):
        a, b = (self.join(f'{x}@x.example', organization=x)[2] for x in 'ab')
        secret = b.create('customers', {'name': 'secret of b'})
        a.user.update(org_id=b.user['org_id'])
        shown = a.user
        shown['org_id'], shown['role'] = b.user['org_id'], 'admin'
        self.assertEqual((a.list('customers'), a.count('customers')), ([], 0))
        self.refused(404, a.get, 'customers', secret['id'])
        self.assertEqual(b.list('customers')[0]['name'], a.create('customers', {'name': 'x'}) and 'secret of b')

    def test_totals_are_of_one_organisation_and_need_the_permission_to_read(self):
        (_, cookie, a), (_, _, b) = self.two()
        dana = a.create('customers', {'name': 'Dana'})
        for total, done in ((90, True), (10.5, True), (7, False)):
            a.create('orders', {'customer_id': dana['id'], 'total': total, 'done': done})
        self.assertEqual((a.count('orders'), a.count('orders', {'done': True}), a.sum('orders', 'total', {'done': True})), (3, 2, 100.5))
        self.assertEqual((b.count('orders'), b.sum('orders', 'total')), (0, 0))
        self.refused(400, a.count, 'orders', {'org_id': 'x'})
        for field in ('done', 'nope', 'org_id'):
            self.assertRaises(ValueError, a.sum, 'orders', field)
        kit = Kit(self.path + '3', tables={'visits': {'n': 'integer'}}, roles={'admin': '*'})
        _, _, [(_, c)] = kit.auth('POST', '/auth/signup', {'email': 'a@x.example', 'password': 'long-enough', 'organization': 'A'}, {}, '')
        visits = store_of(kit, {'Cookie': c.split(';')[0]})
        for _ in range(2):
            visits.create('visits', {'n': 2 ** 63 - 1})
        self.assertAlmostEqual(visits.sum('visits', 'n') / 2 ** 64, 1)
        code = self.ask('POST', '/auth/invitations', {'role': 'member'}, cookie)[1]['invitation']
        member = self.join('m@x.example', invitation=code)[2]
        self.refused(403, member.count, 'orders')
        self.refused(403, member.sum, 'orders', 'total')

    def test_a_change_that_changes_nothing_writes_nothing(self):
        a = self.join('a@x.example', organization='A')
        dana = a[2].create('customers', {'name': 'Dana', 'phone': '1'})
        self.assertEqual(a[2].update('customers', dana['id'], {'name': 'Dana'}), dana)
        self.assertEqual(len(self.ask('GET', '/auth/activity', None, a[1])[1]['rows']), 2)
        a[2].update('customers', dana['id'], {'name': 'Dan'})
        self.assertEqual(len(self.ask('GET', '/auth/activity', None, a[1])[1]['rows']), 3)

    def test_a_long_email_is_not_kept_in_memory(self):
        self.assertEqual(self.ask('POST', '/auth/login', {'email': 'x' * 90_000, 'password': 'long-enough'})[0], 401)
        self.assertLess(max(len(str(key)) for key in Inside(self.kit)._limits), 400)

    def test_a_database_that_is_held_is_a_busy_answer(self):
        _, cookie, a = self.join('a@x.example', organization='A')
        connect = Inside(self.kit)._connect

        def impatient():
            db = connect()
            db.execute('PRAGMA busy_timeout=50')
            return db
        db = database(self.path, isolation_level=None)
        self.addCleanup(db.close)
        db.execute('BEGIN IMMEDIATE')
        with mock.patch.object(Inside(self.kit), '_connect', impatient):
            self.assertEqual(self.ask('POST', '/auth/invitations', {'role': 'member'}, cookie)[0], 503)
            self.refused(503, a.create, 'customers', {'name': 'x'})
        db.execute('ROLLBACK')
        a.create('customers', {'name': 'x'})

    def test_a_member_removed_before_the_password_is_looked_up_is_signed_out(self):
        _, cookie, _ = self.join('a@x.example', organization='A')
        code = self.ask('POST', '/auth/invitations', {'role': 'member'}, cookie)[1]['invitation']
        member, member_cookie, _ = self.join('m@x.example', invitation=code)
        limit = Inside(self.kit)._limit

        def removed_meanwhile(key, *rest):
            if key[0] == 'account':
                self.assertEqual(self.ask('DELETE', '/auth/members/' + member['id'], None, cookie)[0], 200)
            return limit(key, *rest)
        with mock.patch.object(Inside(self.kit), '_limit', removed_meanwhile):
            self.assertEqual(self.ask('POST', '/auth/password', {'password': 'long-enough', 'new_password': 'another-one'}, member_cookie)[0], 401)

    def test_a_member_removed_while_changing_the_password_is_signed_out(self):
        _, cookie, _ = self.join('a@x.example', organization='A')
        code = self.ask('POST', '/auth/invitations', {'role': 'member'}, cookie)[1]['invitation']
        member, member_cookie, _ = self.join('m@x.example', invitation=code)
        matches = Inside(self.kit)._matches

        def removed_meanwhile(password, stored):
            self.assertEqual(self.ask('DELETE', '/auth/members/' + member['id'], None, cookie)[0], 200)
            return matches(password, stored)
        with mock.patch.object(Inside(self.kit), '_matches', removed_meanwhile):
            self.assertEqual(self.ask('POST', '/auth/password', {'password': 'long-enough', 'new_password': 'another-one'}, member_cookie)[0], 401)

    def test_an_admin_rules_only_their_own_organisation_and_one_admin_stays(self):
        (a, a_cookie, _), (b, b_cookie, _) = self.two()
        self.assertEqual(self.ask('DELETE', '/auth/members/' + a['id'], None, b_cookie)[0], 404)
        self.assertEqual(self.ask('PATCH', '/auth/members/' + a['id'], {'role': 'member'}, a_cookie)[0], 409)
        self.assertEqual([m['email'] for m in self.ask('GET', '/auth/members', None, b_cookie)[1]], ['b@x.example'])

    def test_each_action_needs_its_own_permission(self):
        roles = {'admin': '*', **{a: {'customers': a} for a in kit_module.ACTIONS}, 'orders_only': {'orders': '*'}}
        kit = Kit(self.path + '2', tables=self.TABLES, roles=roles)
        self.kit = kit
        _, cookie, admin = self.join('a@x.example', organization='A')
        for role in list(roles)[1:]:
            dana = admin.create('customers', {'name': 'Dana'})
            code = self.ask('POST', '/auth/invitations', {'role': role}, cookie)[1]['invitation']
            store = self.join(role + '@x.example', invitation=code)[2]
            for action, call in (('read', lambda: store.get('customers', dana['id'])), ('read', lambda: store.list('customers')),
                                 ('create', lambda: store.create('customers', {'name': 'x'})),
                                 ('update', lambda: self.assertEqual(store.update('customers', dana['id'], {}), {'id': dana['id']})),
                                 ('delete', lambda: self.assertEqual(store.delete('customers', dana['id']), {'id': dana['id']}))):
                if role == action:
                    call()
                else:
                    self.refused(403, call)

    def test_an_invitation_ends_with_the_right_to_give_it(self):
        def invite(cookie, role='admin'):
            return self.ask('POST', '/auth/invitations', {'role': role}, cookie)[1]['invitation']
        a, cookie, _ = self.join('a@x.example', organization='A')
        for change in (('DELETE', None), ('PATCH', {'role': 'member'})):
            other, other_cookie, _ = self.join('b%s@x.example' % change[0].lower(), invitation=invite(cookie))
            code = invite(other_cookie)
            self.assertEqual(self.ask(change[0], '/auth/members/' + other['id'], change[1], cookie)[0], 200)
            self.assertEqual(self.ask('POST', '/auth/signup', {'email': 'c@x.example', 'password': 'long-enough', 'invitation': code})[0], 400)
        code, _, (_, stranger, _) = invite(cookie, 'member'), None, self.join('s@x.example', organization='S')
        (listed,) = self.ask('GET', '/auth/invitations', None, cookie)[1]
        self.assertEqual((listed['role'], listed['by'], code in json.dumps(listed)), ('member', 'a@x.example', False))
        self.assertEqual((self.ask('GET', '/auth/invitations', None, stranger)[1],
                          self.ask('DELETE', '/auth/invitations/' + listed['id'], None, stranger)[0]), ([], 404))
        self.assertEqual(self.ask('DELETE', '/auth/invitations/' + listed['id'], None, cookie)[0], 200)
        with mock.patch.object(kit_module, 'INVITATION_SECONDS', -1):
            late = invite(cookie)
        for dead in (code, late):
            self.assertEqual(self.ask('POST', '/auth/signup', {'email': 'c@x.example', 'password': 'long-enough', 'invitation': dead})[0], 400)
        self.assertEqual(self.ask('POST', '/auth/invitations', {'role': 'owner'}, cookie)[0], 400)

    def test_a_page_of_another_site_acts_for_nobody(self):
        _, cookie, _ = self.join('a@x.example', organization='A')

        def status(method, path, **headers):
            headers = {k.replace('_', '-'): v for k, v in headers.items()}
            return self.kit.auth(method, path, {'role': 'member', 'email': 'a@x.example', 'password': 'long-enough'}, {'Cookie': cookie, **headers}, 'p')[0]
        for site in ('cross-site', 'same-site'):
            form = {'Sec_Fetch_Site': site, 'Sec_Fetch_Mode': 'navigate', 'Origin': 'https://evil.example'}
            self.assertEqual([status('POST', p, **form) for p in ('/auth/invitations', '/auth/login', '/auth/logout')], [403] * 3)
            self.assertEqual(status('GET', '/auth/me', Sec_Fetch_Site=site, Sec_Fetch_Mode='no-cors'), 401)
            self.assertEqual(status('GET', '/auth/me', Sec_Fetch_Site=site, Sec_Fetch_Mode='navigate'), 200)     # a link that was followed
            with self.assertRaises(Refused):                               # the addresses of the product itself
                store_of(self.kit, {'Cookie': cookie, **{k.replace('_', '-'): v for k, v in form.items()}})
        self.assertEqual(status('POST', '/auth/invitations', Sec_Fetch_Site='same-origin', Origin='https://it.example'), 201)

    def test_signing_in_again_ends_the_session_before_and_a_new_password_a_check_that_was_running(self):
        _, first, _ = self.join('a@x.example', organization='A')
        who = {'email': 'a@x.example', 'password': 'long-enough'}
        second = self.ask('POST', '/auth/login', who, first)[2]
        self.assertEqual([self.ask('GET', '/auth/me', None, c)[0] for c in (first, second)], [401, 200])
        checked = Inside(self.kit)._matches

        def slow(password, stored):
            good = checked(password, stored)
            with mock.patch.object(Inside(self.kit), '_matches', checked):
                self.assertEqual(self.ask('POST', '/auth/password', {'password': 'long-enough', 'new_password': 'another-one'}, second)[0], 200)
            return good
        with mock.patch.object(Inside(self.kit), '_matches', slow):
            self.assertEqual(self.ask('POST', '/auth/login', who)[0], 401)

    def test_a_removed_member_is_signed_out_at_once(self):
        _, cookie, _ = self.join('a@x.example', organization='A')
        code = self.ask('POST', '/auth/invitations', {'role': 'member'}, cookie)[1]['invitation']
        member, member_cookie, _ = self.join('m@x.example', invitation=code)
        self.assertEqual(self.ask('DELETE', '/auth/members/' + member['id'], None, cookie)[0], 200)
        self.refused(401, self.kit.store, {'Cookie': member_cookie})

    def test_guesses_of_a_password_are_limited_for_each_account(self):
        _, cookie, _ = self.join('a@x.example', organization='A')
        with mock.patch.object(Inside(self.kit), '_matches', lambda *_: False):
            change = [self.ask('POST', '/auth/password', {'password': 'wrong-one', 'new_password': 'another-one'}, cookie)[0] for _ in range(21)]
            self.assertEqual(change, [403] * 20 + [429])
            self.assertEqual(self.ask('POST', '/auth/login', {'email': 'a@x.example', 'password': 'wrong-one'})[0], 429)

    def test_a_new_password_ends_every_other_session(self):
        _, first, _ = self.join('a@x.example', organization='A')
        change = {'password': 'long-enough', 'new_password': 'another-one'}
        self.assertEqual(self.ask('POST', '/auth/password', {**change, 'password': 'wrong-one'}, first)[0], 403)
        status, _, second = self.ask('POST', '/auth/password', change, first)
        self.assertEqual((status, self.ask('GET', '/auth/me', None, first)[0], self.ask('GET', '/auth/me', None, second)[0]), (200, 401, 200))

    def test_nothing_secret_is_stored_as_it_is(self):
        _, cookie, _ = self.join('a@x.example', organization='A')
        code = self.ask('POST', '/auth/invitations', {'role': 'member'}, cookie)[1]['invitation']
        stored = as_the_kit('open(path, "rb").read()', path=self.path)
        for secret in ('long-enough', cookie.split('=')[1], code):
            self.assertNotIn(secret.encode(), stored)
        self.assertIn(b'scrypt$65536$8$1$', stored)

    def test_every_change_is_in_the_activity_log_and_no_value_is(self):
        _, cookie, a = self.join('a@x.example', organization='A')
        code = self.ask('POST', '/auth/invitations', {'role': 'member'}, cookie)[1]['invitation']
        member, member_cookie, m = self.join('m@x.example', invitation=code)
        dana = m.create('customers', {'name': 'Dana Private', 'phone': '050-1234567'})
        a.update('customers', dana['id'], {'name': 'Dana Private', 'phone': '052-7654321'})
        a.delete('customers', dana['id'])
        self.ask('POST', '/auth/login', {'email': 'm@x.example', 'password': 'not-this-one'})
        self.ask('POST', '/auth/login', {'email': 'm@x.example', 'password': 'long-enough'})
        self.ask('POST', '/auth/password', {'password': 'long-enough', 'new_password': 'another-one'}, member_cookie)
        self.ask('PATCH', '/auth/members/' + member['id'], {'role': 'admin'}, cookie)
        self.ask('DELETE', '/auth/members/' + member['id'], None, cookie)
        b_cookie = self.join('b@x.example', organization='B')[1]
        self.assertEqual([r['n'] for r in self.ask('GET', '/auth/activity', None, b_cookie)[1]['rows']], [1])    # nothing of A's
        rows = self.ask('GET', '/auth/activity', None, cookie)[1]['rows']
        self.assertEqual([(r['email'][0], r['action'], r['what'], r['fields']) for r in reversed(rows)], [
            ('a', 'opened the organisation', None, ''), ('a', 'invited', 'member', ''), ('m', 'joined', None, ''),
            ('m', 'created', 'customers', 'name, phone'), ('a', 'changed', 'customers', 'phone'), ('a', 'deleted', 'customers', ''),
            ('m', 'failed to sign in', None, ''), ('m', 'signed in', None, ''), ('m', 'changed their password', None, ''),
            ('a', 'gave the role admin', 'm@x.example', ''), ('a', 'removed a member', 'm@x.example', '')])
        self.assertEqual({r['record_id'] for r in rows if r['what'] == 'customers'}, {dana['id']})
        shown = json.dumps([{**r, 'record_id': '', 'at': 0} for r in rows])       # random digits may hold any short text
        for secret in ('Private', '050', '052', 'long-enough', 'another-one', 'not-this-one', code, cookie.split('=')[1]):
            self.assertNotIn(secret, shown)

    def test_a_change_that_failed_leaves_no_line_and_a_line_that_failed_leaves_no_change(self):
        _, cookie, a = self.join('a@x.example', organization='A')
        self.refused(400, a.create, 'customers', {})
        self.assertEqual(len(self.ask('GET', '/auth/activity', None, cookie)[1]['rows']), 1)
        with mock.patch.object(Kit, '_log', side_effect=RuntimeError('disk')), self.assertRaises(RuntimeError):
            a.create('customers', {'name': 'Dana'})
        self.assertEqual(a.list('customers'), [])

    def test_a_line_of_the_log_is_never_changed_or_deleted(self):
        self.join('a@x.example', organization='A')
        for change in ("UPDATE kit_log SET email = 'x'", 'DELETE FROM kit_log'):
            with self.assertRaises(sqlite3.IntegrityError), Inside(self.kit)._write() as db:
                db.execute(change)

    def test_the_log_is_read_by_an_admin_in_parts_and_as_a_file(self):
        _, cookie, a = self.join('=cmd@x.example', organization='A')
        code = self.ask('POST', '/auth/invitations', {'role': 'member'}, cookie)[1]['invitation']
        _, member_cookie, _ = self.join('m@x.example', invitation=code)
        self.assertEqual([self.ask('GET', p, None, member_cookie)[0] for p in ('/auth/activity', '/auth/activity.csv')], [403, 403])
        seen, before = [], ''
        for _ in range(3):
            page = self.ask('GET', f'/auth/activity?limit=1{before}', None, cookie)[1]
            seen += [r['action'] for r in page['rows']]
            before = f'&before={page["before"]}'
        self.assertEqual((seen, page['before']), (['joined', 'invited', 'opened the organisation'], None))
        self.assertEqual(self.ask('GET', '/auth/activity?before=x', None, cookie)[0], 400)
        status, text, _ = self.ask('GET', '/auth/activity.csv', None, cookie)
        lines = list(csv.reader(io.StringIO(text.lstrip('\ufeff'))))
        self.assertEqual((status, len(lines), lines[-1][1:3]), (200, 4, ["'=cmd@x.example", 'opened the organisation']))
        with mock.patch.object(kit_module, 'MAX_EXPORT', 2):
            self.assertIn('there are older lines', self.ask('GET', '/auth/activity.csv', None, cookie)[1])

    def test_bad_data_is_refused_before_it_is_stored(self):
        _, _, a = self.join('a@x.example', organization='A')
        dana = a.create('customers', {'name': 'Dana'})
        for data in ({}, {'name': ''}, {'name': 5}, {'name': 'x' * 20001}, {'name': 'x', 'nope': 1}, []):
            self.refused(400, a.create, 'customers', data)
        for data in ({'total': 'many'}, {'total': True}, {'done': 1}, {'total': float('nan')}, {'total': float('inf')}):
            self.refused(400, a.create, 'orders', {'customer_id': dana['id'], **data})
        self.refused(400, a.list, 'customers', {'name"=1 OR 1=1 --': 'x'})
        self.refused(400, a.create, 'customers', {'name': '\ud800'})
        self.refused(400, a.list, 'customers', {'name': '\ud800'})
        self.assertEqual(a.create('orders', {'customer_id': dana['id'], 'done': True, 'total': 10 ** 20})['total'], 1e20)
        a.create('orders', {'customer_id': dana['id'], 'done': False})
        self.refused(409, a.delete, 'customers', dana['id'])
        self.assertEqual([o['done'] for o in a.list('orders', {'done': False})], [False])
        for tables in ({'t': {'a': 'money'}}, {'t': {'org_id': 'text'}}, {'t"': {'a': 'text'}}, {'t': {'a': 'ref none'}},
                       {'kit_users': {'a': 'text'}}, {'t': {}}):
            with self.assertRaises(ValueError, msg=tables):
                Kit(self.path + 'x', tables=tables, roles={'admin': '*'})

    def test_limits_count_the_visitor_and_not_the_proxy(self):
        def login(forwarded, peer):
            return self.kit.auth('POST', '/auth/login', {'email': 'n@x.example', 'password': 'wrong'},
                                 {'X-Forwarded-For': forwarded}, peer)[0]
        with mock.patch.object(kit_module, '_gateways', lambda: ['172.30.0.1']):
            self.assertEqual([login(f'1.2.3.{i}, 203.0.113.7', '172.30.0.1') for i in range(6)], [401] * 5 + [429])
            self.assertEqual(login('203.0.113.8', '172.30.0.1'), 401)       # another visitor through the same proxy
            self.assertEqual([login(f'203.0.114.{i}', '198.51.100.9') for i in range(6)], [401] * 5 + [429])   # no proxy of ours
        table = Path(self.path + '.route')
        table.write_text('Iface\tDestination\tGateway\neth0\t00000000\t01001EAC\neth0\t00001EAC\t00000000\n', encoding='ascii')
        self.assertEqual(kit_module._gateways(str(table)), ['172.30.0.1'])
        self.assertEqual(kit_module._gateways(str(table) + '.none'), [])

    def test_many_people_at_once_lose_nothing(self):
        _, _, a = self.join('a@x.example', organization='A')
        with ThreadPoolExecutor(12) as pool:
            list(pool.map(lambda i: a.create('customers', {'name': str(i)}), range(120)))
        self.assertEqual(len({r['name'] for r in a.list('customers', limit=1000)}), 120)

    def test_a_request_it_cannot_read_gets_an_answer(self):
        kit = self.kit

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                kit.handle(self)

            def do_POST(self):
                if not kit.handle(self):
                    self.send_response(204)
                    self.end_headers()

            def log_message(self, *a):
                pass
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def post(path, body, **headers):
            conn = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=10)
            conn.request('POST', path, body, {'Content-Type': 'application/json', **headers})
            answer = conn.getresponse()
            conn.close()
            return answer.status
        for body, headers in ((b'{', {}), (b'\xff', {}), (b'{}', {'Content-Length': '-1'}), (b'{}', {'Content-Length': 'x'}),
                              (b'[' * 90_000, {}), (b'{"email": "\\ud800"}', {}), (b'[1]', {}), (b'{"email": {"a": 1}}', {})):
            self.assertEqual(post('/auth/login' if body[:1] != b'[' else '/auth/signup', body, **headers),
                             401 if b'"a"' in body else 400, (body[:20], headers))
        self.assertEqual(post('/auth/login', b' ' * 100_001), 413)
        self.assertEqual(post('/auth/signup', b'{"email": "z@x.example", "organization": "Z", "password": "fake-long-enough\\ud800"}'), 400)
        self.assertEqual(post('/auth/login', b'{}', **{'Content-Type': 'text/plain'}), 415)       # what a form of another site can send
        self.assertEqual(post('/other', b'{'), 204)
        _, cookie, _ = self.join('a@x.example', organization='א')
        with urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{server.server_port}/auth/activity.csv',
                                                           headers={'Cookie': cookie}), timeout=10) as answer:
            self.assertEqual(answer.headers.get_all('Content-Type'), ['text/csv; charset=utf-8'])
            self.assertTrue(answer.read().decode().startswith('\ufefftime (UTC),who,'))

    def test_it_needs_nothing_but_the_standard_library(self):
        self.assertLessEqual({name.split('/')[0] for name in B._modules(ast.parse(B.SOURCE), '')}, sys.stdlib_module_names)
        self.assertIsNone(self.kit.auth('GET', '/', {}, {}, ''))


if __name__ == '__main__':
    unittest.main()
