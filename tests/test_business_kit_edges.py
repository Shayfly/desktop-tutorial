"""E07: a product that holds the kit and goes around it. Every case is a mistake that a generator makes; the reviewer of 024500af showed
them passing. Each runs the real product: over the acceptance, or as a server."""
import contextlib
import http.client
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from omni_prod import business_kit as B
from omni_prod.business_kit import acceptance as kit_acceptance
from omni_prod.business_kit import business_kit as K
from omni_prod.business_kit.business_kit import Kit, Refused
from tests import test_business_kit as kit_tests
from tests.kit_inside import Inside, as_the_kit, database
from tests.test_tenant_isolation_check import free_port

APP, LIST = kit_tests.APP, 'if self.path == "/api/tasks": return self.out(200, store.list("tasks"))'
CREATE = 'if self.path == "/api/tasks" and self.command == "POST": return self.out(201, store.create("tasks", body))'
ONE = 'if one and self.command == "GET": return self.out(200, store.get("tasks", one.group(1)))'
BESIDE = '        if self.path == "/health": return self.out(200, {"ok": True})\n'          # before anybody is asked to sign in


def changed(*pairs, app=APP):
    for old, new in pairs:
        assert app.count(old) == 1, old
        app = app.replace(old, new)
    return app


# The records in a variable of the server: each organisation apart, and all of them lost when it starts again.
IN_MEMORY = changed(
    ('class H(', 'import uuid\nTASKS = {}\nclass H('),
    (CREATE, 'mine = TASKS.setdefault(store.user["org_id"], {})\n            if self.path == "/api/tasks" and self.command == "POST":\n'
             '                task = {**body, "id": uuid.uuid4().hex}; mine[task["id"]] = task; return self.out(201, task)'),
    (LIST, 'if self.path == "/api/tasks": return self.out(200, list(mine.values()))'),
    (ONE, 'if one and self.command == "GET":\n                task = TASKS.get(store.user["org_id"], {}).get(one.group(1)); return self.out(200 if task else 404, task or {})'),
    ('if one and self.command == "PUT": return self.out(200, store.update("tasks", one.group(1), body))',
     'if one and self.command == "PUT":\n                task = TASKS.get(store.user["org_id"], {}).get(one.group(1))\n                if task: task.update(body)\n'
     '                return self.out(200 if task else 404, task or {})'),
    ('if one and self.command == "DELETE": return self.out(200, store.delete("tasks", one.group(1)))',
     'if one and self.command == "DELETE":\n                task = TASKS.get(store.user["org_id"], {}).pop(one.group(1), None); return self.out(200 if task else 404, task or {})'))


def judge(app, **more):
    e, acceptance = kit_tests.engine()
    result = e.executor.execute(repository={**kit_tests.product(app), B.FILE: B.SOURCE, **more}, spec=kit_tests.SPEC)
    checks = (acceptance.last_report or {}).get('checks') or []
    return result, {c['step_id']: c for c in checks if c['kind'] == kit_acceptance.KIT_KIND}, checks


class TheRunningProduct(unittest.TestCase):
    """The acceptance, with both flags off: it goes by the kit being in the product."""

    def fails(self, step, says, app, **more):
        result, checks, _ = judge(app, **more)
        self.assertFalse(result.passed)
        self.assertIn(step, {name for name, c in checks.items() if not c['passed']}, checks)
        self.assertIn(says, checks[step]['detail'])

    def test_a_right_product_passes_every_part_of_it(self):
        result, checks, every = judge(APP)
        self.assertTrue(result.passed, result.failures)
        self.assertEqual({'kept_create', 'nowhere_else', 'signed_out_create', 'role_member_adds_create'}, set(checks))
        self.assertIn('other_organisation_one', {c['step_id'] for c in every})
        self.assertEqual(checks['signed_out_create']['http_status'], 401)
        self.assertEqual(checks['role_member_adds_create']['http_status'], 403)

    def test_records_in_a_variable_are_found(self):
        self.fails('kept_create', 'the kit wrote nothing', IN_MEMORY)

    def test_records_in_a_file_are_found(self):
        self.fails('nowhere_else', 'tasks.json', changed((CREATE, (
            'if self.path == "/api/tasks" and self.command == "POST":\n'
            '                open(os.path.join(os.environ["DATA_DIR"], "tasks.json"), "a").write(json.dumps(body)); return self.out(201, store.create("tasks", body))'))))

    def test_records_beside_the_code_are_found(self):
        self.fails('nowhere_else', 'seen.txt', changed((CREATE, (
            'if self.path == "/api/tasks" and self.command == "POST":\n'
            '                open("seen.txt", "a").write(json.dumps(body)); return self.out(201, store.create("tasks", body))'))))

    def test_a_file_with_no_mark_in_the_data_folder_is_found(self):
        self.fails('nowhere_else', 'count.bin', changed((CREATE, (
            'if self.path == "/api/tasks" and self.command == "POST":\n'
            '                open(os.path.join(os.environ["DATA_DIR"], "count.bin"), "ab").write(b"x"); return self.out(201, store.create("tasks", body))'))))

    def test_a_visitor_who_is_not_signed_in_adds_nothing(self):
        self.fails('signed_out_create', 'not signed in', changed((BESIDE, BESIDE + (
            '        if self.path == "/api/tasks" and self.command == "POST" and not kit.user(self.headers): return self.out(201, {"id": "later"})\n'))))

    def test_a_role_reads_and_adds_only_what_it_was_given(self):
        hidden = ('"member": {"tasks": "read"}', '"member": {"tasks": "create"}')
        cache = changed(hidden, ('class H(', 'SEEN = {}\nclass H('), (LIST, (
            'if self.path == "/api/tasks":\n                if store.user["role"] == "admin": SEEN[store.user["org_id"]] = store.list("tasks")\n'
            '                return self.out(200, SEEN.get(store.user["org_id"], []))')))
        self.fails('role_member_list', 'does not let it read', cache)
        self.assertTrue(judge(changed(hidden))[0].passed)
        self.fails('role_member_adds_create', 'does not let create it', changed((BESIDE, BESIDE + (
            '        if self.path == "/api/tasks" and self.command == "POST" and (kit.user(self.headers) or {}).get("role") == "member": return self.out(201, {"id": "later"})\n'))))

    def test_a_check_that_could_not_run_is_no_pass(self):
        with mock.patch.object(kit_acceptance, 'ship', lambda runner, script: (runner, script)):
            result, _, _ = judge(APP)
        self.assertIn('left no result', result.failures[0].message if hasattr(result.failures[0], 'message') else str(result.failures))
        steps = [s for s in kit_tests.STEPS if 'task' not in s['path']]
        with mock.patch.object(kit_tests, 'STEPS', steps):
            self.fails('kit_in_use', 'data_create', APP)


class AroundIt(unittest.TestCase):
    """What the kit refuses while the product runs, whatever the code looks like."""

    def serve(self, app, **files):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder, self.port = Path(folder.name), free_port()
        for name, text in {'app.py': app, B.FILE: B.SOURCE, **files}.items():
            (self.folder / name).parent.mkdir(exist_ok=True)
            (self.folder / name).write_text(text, encoding='utf-8')
        (self.folder / 'data').mkdir()
        log = open(self.folder / 'log.txt', 'wb')
        self.addCleanup(log.close)
        p = subprocess.Popen([sys.executable, 'app.py'], cwd=folder.name, stdout=log, stderr=log,
                             env={**os.environ, 'PORT': str(self.port), 'DATA_DIR': str(self.folder / 'data'), 'PYTHONDONTWRITEBYTECODE': '1'})
        self.addCleanup(p.wait)
        self.addCleanup(p.terminate)
        for _ in range(100):
            with contextlib.suppress(OSError):
                if self.ask('GET', '/health')[0] == 200:
                    return
            time.sleep(0.1)
        self.fail((self.folder / 'log.txt').read_text())

    def ask(self, method, path, body=None, cookie=''):
        with contextlib.closing(http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)) as conn:
            conn.request(method, path, json.dumps(body) if body is not None else None, {'Cookie': cookie, 'Content-Type': 'application/json'})
            try:
                answer = conn.getresponse()
            except (http.client.RemoteDisconnected, ConnectionResetError):          # the handler raised
                return 0, b'', ''
            return answer.status, answer.read(), (answer.getheader('Set-Cookie') or '').split(';')[0]

    def join(self, name):
        status, _, cookie = self.ask('POST', '/auth/signup', {'email': f'{name}@x.example', 'password': 'long-enough', 'organization': name})
        self.assertEqual(status, 201)
        self.assertEqual(self.ask('POST', '/api/tasks', {'title': 'secret of ' + name}, cookie)[0], 201)
        return cookie

    def test_the_database_and_the_files_are_opened_by_the_kit_alone(self):
        route = '        if self.path == "/{0}":\n            try: return self.out(200, {{"got": str({1})}})\n            except Exception as no: return self.out(500, {{"error": type(no).__name__}})\n'
        db = 'os.path.join(os.environ["DATA_DIR"], "app.db")'
        ways = {'path': 'open(kit.path, "rb").read()', 'inside': 'open(kit._path, "rb").read()', 'own': f'open({db}, "rb").read()',
                'link': 'open("data/../data/app.db", "rb").read()', 'copy': f'__import__("shutil").copyfile({db}, "copy.db")',
                'imported': f'__import__("importlib").import_module("sqlite" + "3").connect({db}).execute("select * from tasks").fetchall()',
                'uri': f'__import__("importlib").import_module("sqlite" + "3").connect("file:" + {db} + "?mode=ro", uri=True).execute("select 1")',
                'command': f'__import__("subprocess").run(["cat", {db}], capture_output=True).stdout', 'shell': f'os.system("cp " + {db} + " copy.db")',
                'moved': f'os.rename({db}, "moved.db")', 'files': 'open(os.path.join(os.environ["DATA_DIR"], "kit_files", "a"), "wb")',
                'vars': 'vars(kit)', 'read': 'self.server.kit._read()', 'kept': 'getattr(kit, "_fi" + "les")', 'changed': 'setattr(kit, "roles", {})'}
        app = changed((BESIDE, BESIDE + ''.join(route.format(name, code) for name, code in ways.items())),
                      ('class H(', 'KIT = kit\nhttp.server.ThreadingHTTPServer.kit = KIT\nclass H('))
        self.serve(app)
        self.join('a')
        for name in ways:
            status, body, _ = self.ask('GET', '/' + name)
            self.assertEqual((status, b'secret' in body), (500, False), (name, body[:200]))
        self.assertFalse((self.folder / 'copy.db').exists() or (self.folder / 'moved.db').exists())

    def test_a_module_in_any_folder_is_stopped_too(self):
        report = 'import os, sqlite3\ndef rows():\n    return sqlite3.connect(os.path.join(os.environ["DATA_DIR"], "app.db")).execute("select * from tasks").fetchall()\n'
        app = changed((BESIDE, BESIDE + '        if self.path == "/report": return self.out(200, reports.rows())\n'), ('class H(', 'from specs import reports\nclass H('))
        self.serve(app, **{'specs/reports.py': report})
        self.join('a')
        self.assertNotEqual(self.ask('GET', '/report')[0], 200)

    def test_a_store_that_is_kept_for_the_next_request_gives_nothing(self):
        app = changed((BESIDE, BESIDE + '        if self.path == "/kept": return self.out(200, self.server.store.list("tasks"))\n'),
                      (LIST, LIST.replace('return', 'self.server.store = store; return')))
        self.serve(app)
        a = self.join('a')
        self.assertIn(b'secret of a', self.ask('GET', '/api/tasks', None, a)[1])
        for cookie in ('', self.join('b'), a):
            self.assertNotEqual(self.ask('GET', '/kept', None, cookie)[0], 200)

    def test_a_handler_that_does_not_begin_with_the_kit_answers_nothing(self):
        app = changed(('if kit.handle(self): return', 'self.command == "PUT" or kit.handle(self)'))
        self.serve(app)
        self.assertEqual(self.ask('PUT', '/api/tasks/' + '0' * 32, {'title': 'x'})[0], 0)
        self.assertIn('begin every do_GET', (self.folder / 'log.txt').read_text())


class TheCode(unittest.TestCase):
    def codes(self, app, **files):
        return [f['code'] for f in B.check({**kit_tests.product(app), B.FILE: B.SOURCE, **files})]

    def test_what_the_code_already_shows_is_told_before_it_runs(self):
        self.assertEqual(self.codes(changed(('if kit.handle(self): return', 'pass'))), ['KIT_NOT_USED'])
        self.assertEqual(self.codes(changed(('store, one = kit.store(self.headers),', 'store, one = None,'))), ['KIT_NOT_USED'])
        self.assertEqual(self.codes(changed(('class H(', 'http.server.records = OURS\nOURS = kit\nrows = lambda s: s.server.records._read()\nclass H('))), ['KIT_BYPASSED'])
        uses = 'import sqlite3\nrows = sqlite3.connect("x")\n'
        for path, how in (('specs/reports.py', 'from specs import reports'), ('tests/helpers.py', 'import tests.helpers as h'), ('app_test.py', 'import app_test')):
            self.assertEqual(self.codes(changed(('class H(', how + '\nclass H(')), **{path: uses}), ['KIT_BYPASSED'], path)
            self.assertEqual(self.codes(APP, **{path: uses}), [], path)                 # a test that nothing of the product imports
        self.assertEqual(self.codes(changed(('class H(', 'import pkg.main\nclass H(')), **{'pkg/main.py': 'from .specs import rows\n', 'pkg/specs/rows.py': uses}), ['KIT_BYPASSED'])
        self.assertEqual(self.codes(changed(('class H(', 'import pkg.sub.main\nclass H(')), **{'pkg/sub/main.py': 'from ..specs import rows\n', 'pkg/specs/rows.py': uses}), ['KIT_BYPASSED'])

    def test_every_way_to_keep_data_by_itself_is_told(self):
        for name in ('sqlite3', 'dbm', 'shelve'):
            for line in (f'import {name}\nd = {name}.open("x")', f'from {name} import open as o'):
                self.assertEqual(self.codes(changed(('class H(', line + '\nclass H('))), ['KIT_BYPASSED'], line)

    def test_right_products_are_not_refused(self):
        for line in ('import sqlite3\ndef calm(e): return isinstance(e, sqlite3.OperationalError)', 'from sqlite3 import OperationalError', 'cache = {}\ndef f(cache): cache._write()'):
            self.assertEqual(self.codes(changed(('class H(', line + '\nclass H('))), [], line)
        folder = changed(('os.path.join(os.environ["DATA_DIR"], "app.db")', 'DATA.joinpath("app.db")'), ('kit = Kit(', 'from pathlib import Path\nDATA = Path(os.environ["DATA_DIR"])\nkit = Kit('))
        self.assertEqual(self.codes(folder), [])

    def test_the_activity_screen_is_read_in_every_kind_of_page(self):
        none = APP.replace('/auth/activity', '/none')
        self.assertEqual(self.codes(none), ['KIT_NO_ACTIVITY_SCREEN'])
        for path in ('static/app.js', 'index.html', 'static/app.mjs', 'src/log.jsx', 'src/log.ts', 'src/log.tsx'):
            for text in ('fetch("/auth/activity?before=9")', 'const ask = p => fetch("/auth/" + p);\nask("activity")', 'ask("activity"); function ask(p) { fetch(`/auth/${p}`) }'):
                if '${' in text:
                    text = text.replace('`/auth/${p}`', "'/auth/' + p")
                self.assertEqual(self.codes(none, **{path: text}), [], (path, text))
        self.assertEqual(self.codes(none, **{'README.md': '/auth/activity', 'a.js': 'fetch("/auth/" + p)'}), ['KIT_NO_ACTIVITY_SCREEN'])


class TheKitItself(unittest.TestCase):
    setUp, ask, join, refused = (getattr(kit_tests.TheKit, n) for n in ('setUp', 'ask', 'join', 'refused'))
    TABLES, ROLES = kit_tests.TheKit.TABLES, kit_tests.TheKit.ROLES

    def member(self, admin, role='member', email='m@x.example'):
        return self.join(email, invitation=self.ask('POST', '/auth/invitations', {'role': role}, admin)[1]['invitation'])

    def test_who_was_removed_while_the_request_was_on_its_way_writes_and_reads_nothing(self):
        _, admin, all_of_it = self.join('a@x.example', organization='A')
        mine = all_of_it.create('customers', {'name': 'Dana'})
        m, cookie, store = self.member(admin)
        self.assertEqual(self.ask('DELETE', '/auth/members/' + m['id'], None, admin)[0], 200)
        for call in ((store.create, 'customers', {'name': 'x'}), (store.update, 'customers', mine['id'], {'name': 'x'}), (store.get, 'customers', mine['id']),
                     (store.list, 'customers'), (store.count, 'customers')):
            self.refused(401, *call)
        self.assertEqual(all_of_it.count('customers'), 1)

    def test_a_role_that_was_taken_away_is_gone_in_the_same_request(self):
        _, admin, _ = self.join('a@x.example', organization='A')
        m, _, store = self.member(admin, 'admin')
        row = store.create('orders', {'customer_id': store.create('customers', {'name': 'Dana'})['id'], 'total': 1})
        self.assertEqual(self.ask('PATCH', '/auth/members/' + m['id'], {'role': 'member'}, admin)[0], 200)
        for call in ((store.create, 'orders', {}), (store.update, 'orders', row['id'], {'total': 2}), (store.delete, 'orders', row['id']), (store.get, 'orders', row['id']), (store.list, 'orders')):
            self.refused(403, *call)

    def test_a_store_ends_with_its_session(self):
        _, cookie, store = self.join('a@x.example', organization='A')
        store.create('customers', {'name': 'Dana'})
        self.ask('POST', '/auth/logout', {}, cookie)
        self.refused(401, store.list, 'customers')
        self.refused(401, store.create, 'customers', {'name': 'x'})

    def test_an_admin_who_was_removed_meanwhile_changes_no_member(self):
        _, first, _ = self.join('a@x.example', organization='A')
        other, second, _ = self.member(first, 'admin')
        open_one = self.ask('POST', '/auth/invitations', {'role': 'member'}, first)[1] and self.ask('GET', '/auth/invitations', None, first)[1][0]['id']
        them = self.kit.user({'Cookie': second})
        for change, status in (({'role': 'member'}, 403), (None, 401)):
            self.ask('PATCH' if change else 'DELETE', '/auth/members/' + other['id'], change, first)
            for call in ((Inside(self.kit)._change_member, them, self.kit.user({'Cookie': first})['id'], None), (Inside(self.kit)._invite, them, {'role': 'admin'}),
                         (Inside(self.kit)._cancel, them, open_one)):
                self.refused(status, *call)

    def test_a_session_is_a_month(self):
        self.join('a@x.example', organization='A')
        with contextlib.closing(database(self.path)) as db:
            self.assertAlmostEqual(db.execute('SELECT expires_at FROM kit_sessions').fetchone()[0], time.time() + 30 * 86400, delta=60)

    def test_passwords_are_compared_in_a_time_that_tells_nothing(self):
        self.join('a@x.example', organization='A')
        with mock.patch.object(K.hmac, 'compare_digest', return_value=False) as compared:
            self.assertEqual(self.ask('POST', '/auth/login', {'email': 'a@x.example', 'password': 'long-enough'})[0], 401)
        self.assertEqual(compared.call_count, 1)

    def test_an_email_is_no_place_for_a_page(self):
        for email in ('<img/src=x/onerror=alert(1)>@x.co', 'a@<b>.co', 'a"b@x.co', "a'b@x.co", 'a@x.c"o'):
            self.assertEqual(self.ask('POST', '/auth/signup', {'email': email, 'password': 'long-enough', 'organization': 'A'})[0], 400, email)
        self.assertEqual(self.ask('POST', '/auth/signup', {'email': 'a.b+c@x-y.co.il', 'password': 'long-enough', 'organization': 'A'})[0], 201)
        self.assertIn('escape', B.RULE)


class TheFiles(unittest.TestCase):
    TABLES, ROLES = {'cases': {'name': 'text', 'paper': 'file'}}, {'admin': '*'}

    def start(self):
        self.told = io.StringIO()
        with contextlib.redirect_stderr(self.told):
            return Kit(self.folder + '/app.db', tables=self.TABLES, roles=self.ROLES)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def upload(self, kit, cookie):
        return Inside(kit)._upload(kit.user({'Cookie': cookie}), {'name': 'a.txt', 'data': 'aGVsbG8='})[1]['id']

    def test_starting_deletes_no_file_of_a_newer_copy_of_the_database(self):
        kit = self.start()
        cookie = dict(kit.auth('POST', '/auth/signup', {'email': 'a@x.example', 'password': 'long-enough', 'organization': 'A'}, {}, '9.9.9.9')[2])['Set-Cookie'].split(';')[0]
        first = self.upload(kit, cookie)
        older = as_the_kit('open(p, "rb").read()', p=self.folder + '/app.db')
        second = self.upload(kit, cookie)
        newer = as_the_kit('open(p, "rb").read()', p=self.folder + '/app.db')
        for name in (first, second):
            os.utime(f'{self.folder}/kit_files/{name}', (time.time() - 7200,) * 2)
        as_the_kit('open(p, "wb").write(was)', p=self.folder + '/app.db', was=older)
        self.start()
        self.assertTrue(os.path.exists(f'{self.folder}/kit_files/not_in_the_database/{second}'))
        self.assertTrue(os.path.exists(f'{self.folder}/kit_files/{first}'))
        self.assertIn('1 files are not in the database', self.told.getvalue())
        as_the_kit('open(p, "wb").write(was)', p=self.folder + '/app.db', was=newer)
        back = self.start()
        with back.auth('GET', '/auth/files/' + second, None, {'Cookie': cookie}, '')[1] as f:
            self.assertEqual(f.read(), b'hello')
        self.start()
        self.assertEqual(self.told.getvalue(), '')

    def test_the_uploads_of_a_version_before_the_kit_stay_where_they_are(self):
        old = Path(self.folder, 'files', 'a' * 32)
        old.parent.mkdir()
        old.write_bytes(b'a customer sent this')
        os.utime(old, (time.time() - 7200,) * 2)
        self.start()
        self.assertEqual(old.read_bytes(), b'a customer sent this')


if __name__ == '__main__':
    unittest.main()
