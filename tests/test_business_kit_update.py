"""E07 stage 6: a later version of a built business system works on the records that are already in it.

Two versions of a real server run one after the other on the same folder, as the preview host runs them. Mutations:
tests/negative_controls/business_kit_update.json.
"""
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

from omni_prod import business_kit as B
from omni_prod.autonomous_core import ExecutionReport
from omni_prod.business_kit.business_kit import Kit, Refused
from tests import test_business_kit as kit_tests
from tests.kit_inside import database, store_of

ROLES = {'admin': '*'}
V1 = {'orders': {'name': 'text required', 'amount': 'integer', 'price': 'real', 'done': 'bool', 'paper': 'file'}}
V2 = {'orders': {**V1['orders'], 'amount': 'real', 'price': 'text', 'status': 'text required', 'phone': 'text'},
      'visits': {'order_id': 'ref orders required'}}


class TheRecords(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = folder.name + '/app.db'
        kit = Kit(self.path, tables=V1, roles=ROLES)
        _, _, [(_, cookie)] = kit.auth('POST', '/auth/signup', {'email': 'a@x.example', 'password': 'long-enough', 'organization': 'A'}, {}, '')
        self.who = {'Cookie': cookie.split(';')[0]}
        self.old = store_of(kit, self.who).create('orders', {'name': 'Dana', 'amount': 3, 'price': 4.5, 'done': True})

    def version(self, tables, **more):
        return store_of(Kit(self.path, tables=tables, roles=ROLES, **more), self.who)          # still signed in

    def test_a_new_version_reads_the_old_records_and_writes_new_ones(self):
        store = self.version(V2, fill={'orders.status': 'new'})
        self.assertEqual(store.get('orders', self.old['id']), {**self.old, 'price': '4.5', 'status': 'new', 'phone': None})
        new = store.create('orders', {'name': 'Levi', 'amount': 2.5, 'price': 'by phone', 'status': 'open', 'phone': '050'})
        store.create('visits', {'order_id': self.old['id']})
        again = self.version(V2, fill={'orders.status': 'other'})                          # every start, and not only the first
        self.assertEqual([again.get('orders', i)['status'] for i in (self.old['id'], new['id'])], ['new', 'open'])

    def test_the_earlier_version_still_works_after_the_new_one(self):
        self.version(V2, fill={'orders.status': 'new'}).update('orders', self.old['id'], {'phone': '050'})
        back = self.version(V1)
        self.assertEqual({**back.get('orders', self.old['id']), 'updated_at': 0}, {**self.old, 'updated_at': 0})
        self.version(V2, fill={'orders.status': 'new'}).create('orders', {'name': 'Tal', 'amount': 2.0, 'price': '1', 'status': 'open'})
        self.assertEqual([r['amount'] for r in self.version({'orders': {**V1['orders'], 'price': 'text'}}).list('orders', {'name': 'Tal'})], [2])
        tal = self.version(V2, fill={'orders.status': 'new'}).list('orders', {'name': 'Tal'})[0]
        self.version({'orders': {**V1['orders'], 'price': 'text'}}).delete('orders', tal['id'])
        back.create('orders', {'name': 'Gadi'})
        store = self.version(V2, fill={'orders.status': 'new'})
        self.assertEqual({r['name']: (r['status'], r['phone']) for r in store.list('orders')}, {'Dana': ('new', '050'), 'Gadi': ('new', None)})

    def test_two_versions_that_run_at_once_do_not_spoil_the_records(self):
        first = Kit(self.path, tables=V1, roles=ROLES)
        second = Kit(self.path, tables=V2, roles=ROLES, fill={'orders.status': 'new'})
        v1, v2 = store_of(first, self.who), store_of(second, self.who)
        v1.create('orders', {'name': 'Gadi', 'price': 7.5})
        self.assertEqual({r['name']: (r['price'], r['status']) for r in v2.list('orders')}, {'Dana': ('4.5', 'new'), 'Gadi': ('7.5', 'new')})
        self.assertEqual(len(v2.list('orders', {'price': '7.5'})), 1)
        v2.create('orders', {'name': 'Levi', 'price': 'by phone', 'status': 'open'})
        with self.assertRaises(Refused) as no:                             # the first version cannot hold that price
            v1.create('orders', {'name': 'x'})
        self.assertEqual(no.exception.status, 409)
        self.assertEqual(len(v2.list('orders')), 3)

    def test_a_value_its_user_cleared_stays_empty(self):
        optional = {'orders': {**V1['orders'], 'amount': 'integer'}}
        self.version(optional).update('orders', self.old['id'], {'amount': None})
        self.assertIsNone(self.version(optional, fill={'orders.amount': 1}).get('orders', self.old['id'])['amount'])

    def test_a_table_the_kit_did_not_make_is_refused(self):
        with database(self.path) as db:
            db.execute('CREATE TABLE visits(id INTEGER PRIMARY KEY, day TEXT)')
        with self.assertRaisesRegex(RuntimeError, 'did not make'):
            self.version(V2, fill={'orders.status': 'new'})

    def test_what_does_not_fit_stops_the_start_and_changes_nothing(self):
        store = self.version(V2, fill={'orders.status': 'new'})
        store.create('orders', {'name': 'Levi', 'amount': 2.5, 'price': 'by phone', 'status': 'open'})
        db = database(self.path)
        self.addCleanup(db.close)
        before = list(db.iterdump())
        for tables in (V1, {'orders': {**V1['orders'], 'name': 'integer', 'extra': 'text'}}, {'orders': {'done': 'text'}}, {'orders': {'price': 'integer'}}, {'orders': {'name': 'ref orders'}}):
            with self.assertRaisesRegex(RuntimeError, 'Nothing was changed'):
                self.version(tables)
            self.assertEqual(list(db.iterdump()), before)
        self.assertEqual(store.get('orders', self.old['id'])['price'], '4.5')

    def test_the_value_that_old_records_get_takes_room(self):
        def used():
            with database(self.path) as db:
                return db.execute('SELECT used FROM kit_orgs').fetchone()[0]
        before = used()
        self.version(V2, fill={'orders.status': 'x' * 500})
        self.assertEqual(used(), before + 500)

    def test_a_number_too_big_for_the_earlier_version_is_a_refusal(self):
        first = Kit(self.path, tables=V1, roles=ROLES)
        self.version({'orders': {**V1['orders'], 'amount': 'real'}}).create('orders', {'name': 'x', 'amount': 1e19})
        with self.assertRaises(Refused) as no:
            store_of(first, self.who)
        self.assertEqual(no.exception.status, 409)

    def test_a_value_for_old_records_is_checked_like_any_other(self):
        for fill in ({'orders.nope': 'x'}, {'orders.amount': 'x'}, {'orders': 'x'}, {'orders.name': None}, {'orders.paper': 'x'}):
            with self.assertRaises((ValueError, Refused), msg=fill):
                self.version(V1, fill=fill)


class TheChange(unittest.TestCase):
    """What the repair round of a change is told, before the new version meets the records."""
    APP = kit_tests.APP
    FIELDS = '"title": "text required", "hours": "integer"'

    def why(self, fields, app=None, more=''):
        app = (app or self.APP).replace(self.FIELDS, fields).replace('roles={', more + 'roles={')
        inner = SimpleNamespace(execute=lambda **_: ExecutionReport(True, (), ''))
        guarded = B.guard_change(inner, {**kit_tests.product(self.APP), B.FILE: B.SOURCE})
        result = guarded.execute(repository={**kit_tests.product(app), B.FILE: B.SOURCE}, spec=None)
        self.assertEqual(result.passed, not result.failures)
        return [(f.acceptance_id.split(':')[1], f.message.split()[0]) for f in result.failures]

    def test_a_change_that_keeps_the_records_passes(self):
        for fields, more in ((self.FIELDS, ''), ('"title": "text", "hours": "real", "phone": "text"', ''),
                             ('"title": "text  required", "hours": "text required"', 'fill={"tasks.hours": "0"}, '),
                             (self.FIELDS + '}, "visits": {"at": "text required"', '')):
            self.assertEqual(self.why(fields, more=more), [], fields)

    def test_a_change_that_breaks_the_records_fails_with_the_reason(self):
        for fields, places in (('"title": "text required"', ['tasks.hours']), ('"name": "text", "hours": "integer"', ['tasks.title']),
                               ('"title": "integer required", "hours": "integer"', ['tasks.title']),
                               (self.FIELDS + ', "status": "text required"', ['tasks.status']),
                               ('"title": "text required", "hours": "integer required"', ['tasks.hours'])):
            self.assertEqual(self.why(fields), [('KIT_RECORDS_BROKEN', p) for p in places], fields)
        self.assertEqual(self.why('"other": "text"}, "jobs": {"a": "text"', self.APP.replace('tables={"tasks"', 'tables={"works"')),
                         [('KIT_RECORDS_BROKEN', 'tasks.title'), ('KIT_RECORDS_BROKEN', 'tasks.hours')])

    def test_a_change_that_leaves_people_or_the_database_behind_fails(self):
        for old, new, says in (('"app.db"', '"orders_v2.db"', 'the'), ('"member":', '"staff":', 'the'),
                               ('os.environ["DATA_DIR"]', '"/tmp"', 'the')):
            self.assertIn(old, self.APP)
            self.assertEqual(self.why(self.FIELDS, self.APP.replace(old, new)), [('KIT_PATH_UNREADABLE', 'the')] * (new == '"/tmp"') + [('KIT_RECORDS_BROKEN', says)], new)
        broken = {**kit_tests.product(self.APP.replace('tables={', 'tables=dict() or {')), B.FILE: B.SOURCE}
        self.assertEqual([f['code'] for f in B.check({**kit_tests.product(self.APP), B.FILE: B.SOURCE}, before=broken)], ['KIT_BEFORE_UNREADABLE'])

    def test_a_product_built_again_is_told_of_its_records_and_must_keep_them(self):
        built = {**kit_tests.product(self.APP), B.FILE: B.SOURCE}
        e, _ = kit_tests.engine()
        with kit_tests.flags(OMNI_BUSINESS_KIT='on'):
            B.install(e, contract=kit_tests.SCOPE, history=lambda: (SimpleNamespace(repository=lambda: built),))
        told = {r.id: r.text for r in e.architect.create_spec('x').requirements}
        self.assertIn('"tasks.hours": "integer"', told['BUSINESS-KIT-RECORDS'])
        e.executor._inner = SimpleNamespace(execute=lambda **_: ExecutionReport(True, (), ''))
        again = e.repository_transform(kit_tests.product(self.APP.replace(self.FIELDS, '"title": "text required"')))
        self.assertEqual([f.message.split()[0] for f in e.executor.execute(repository=again, spec=None).failures], ['tasks.hours'])
        e, _ = kit_tests.engine()
        with kit_tests.flags(OMNI_BUSINESS_KIT='on'):
            B.install(e, contract=kit_tests.SCOPE, history=lambda: ())
        self.assertNotIn('BUSINESS-KIT-RECORDS', [r.id for r in e.architect.create_spec('x').requirements])

    def built_again(self, *before, contract=kit_tests.SCOPE, **more):
        e, _ = kit_tests.engine()
        with kit_tests.flags(OMNI_BUSINESS_KIT='on'):
            answer = B.install(e, contract=contract, history=lambda: [SimpleNamespace(repository=lambda r=r: r) for r in before], **more)
        return answer, e

    def test_a_product_first_built_without_the_kit_gets_a_database_beside_the_old_one(self):
        _, e = self.built_again({'app.py': 'import sqlite3'})
        self.assertIn('"business_kit.db"', {r.id: r.text for r in e.architect.create_spec('x').requirements}['BUSINESS-KIT-RECORDS'])
        e.executor._inner = SimpleNamespace(execute=lambda **_: ExecutionReport(True, (), ''))
        for name, codes in (('app.db', ['business-kit:KIT_OLD_DATABASE']), ('business_kit.db', [])):
            repo = e.repository_transform(kit_tests.product(self.APP.replace('"app.db"', f'"{name}"')))
            self.assertEqual([f.acceptance_id for f in e.executor.execute(repository=repo, spec=None).failures], codes)

    def test_a_product_with_the_kit_keeps_it_when_the_new_text_does_not_ask_for_it(self):
        built, plain = {**kit_tests.product(self.APP), B.FILE: B.SOURCE}, {'prompt': 'יומן משימות עם התחברות', 'user_roles': ['admin']}
        self.assertFalse(B.applies(plain)[0])
        self.assertEqual(self.built_again(built, contract=plain)[0], 'on')
        self.assertEqual(self.built_again({'app.py': 'x'}, contract=plain)[0], 'not_applicable')
        for text in ('יומן משימות. Sign-in: NONE', ):                       # no users, so nothing of the kit can be used
            self.assertEqual(self.built_again(built, contract={'prompt': text, 'user_roles': []})[0], 'not_applicable')
        self.assertEqual(self.built_again(built, contract=plain, is_game=True)[0], 'not_applicable')

    def test_a_version_that_was_restored_does_not_hide_what_a_later_one_wrote(self):
        built = {**kit_tests.product(self.APP), B.FILE: B.SOURCE}
        _, e = self.built_again({'app.py': 'x'}, built, {'app.py': 'x'})
        self.assertIn('"tasks.hours"', {r.id: r.text for r in e.architect.create_spec('x').requirements}['BUSINESS-KIT-RECORDS'])
        e.executor._inner = SimpleNamespace(execute=lambda **_: ExecutionReport(True, (), ''))
        repo = e.repository_transform(kit_tests.product(self.APP.replace(self.FIELDS, '"title": "text required"')))
        self.assertEqual([f.message.split()[0] for f in e.executor.execute(repository=repo, spec=None).failures], ['tasks.hours'])
        plain = {'prompt': 'יומן משימות עם התחברות', 'user_roles': ['admin']}
        self.assertEqual(self.built_again(built, {'app.py': 'x'}, contract=plain)[0], 'not_applicable')

    def test_a_field_of_a_version_that_is_not_the_last_keeps_its_type(self):
        old, was = ({**kit_tests.product(self.APP.replace(self.FIELDS, f)), B.FILE: B.SOURCE} for f in (self.FIELDS + ', "due": "text"', self.FIELDS))
        broken = object()
        for restored, e in (('built again', self.built_again(old, was)[1]), ('changed', None)):
            inner = SimpleNamespace(execute=lambda **_: ExecutionReport(True, (), ''))
            if e:
                e.executor._inner = inner
                self.assertIn('{"tasks.due": ["text"]}', {r.id: r.text for r in e.architect.create_spec('x').requirements}['BUSINESS-KIT-RECORDS'])
                self.assertIn('os.path.join(os.environ["DATA_DIR"], "app.db")', {r.id: r.text for r in e.architect.create_spec('x').requirements}['BUSINESS-KIT-RECORDS'])
            versions = [broken, SimpleNamespace(repository=lambda: old), SimpleNamespace(repository=lambda: was)]
            guard = e.executor if e else B.guard_change(inner, was, history=lambda: versions)
            for due, code in (('"due": "integer"', ['tasks.due']), ('"due": "text"', []), ('"price": "real"', [])):
                app = {**kit_tests.product(self.APP.replace(self.FIELDS, self.FIELDS + ', ' + due)), B.FILE: B.SOURCE}
                self.assertEqual([f.message.split()[0] for f in guard.execute(repository=app, spec=None).failures], code, (restored, due))

    def version(self, *fields, path='app.db', tables=''):
        app = self.APP.replace(self.FIELDS, ', '.join([self.FIELDS, *fields])).replace('"app.db"', f'"{path}"')
        return {**kit_tests.product(app.replace('tables={', 'tables={' + tables)), B.FILE: B.SOURCE}

    def changed(self, new, was, *others):
        """What a change of `was` to `new` is refused for, when the project also had these versions, the oldest first."""
        inner = SimpleNamespace(execute=lambda **_: ExecutionReport(True, (), ''))
        guard = B.guard_change(inner, was, history=lambda: [SimpleNamespace(repository=lambda v=v: v) for v in (*others, was)])
        return [f.message.split()[0] for f in guard.execute(repository=new, spec=None).failures]

    def test_which_other_versions_count(self):
        was, due = self.version(), self.version('"due": "integer"')
        text, whole = self.version('"due": "text"'), self.version('"due": "integer"')
        self.assertEqual(self.changed(due, was, text), ['tasks.due'])
        self.assertEqual(self.changed(due, was, self.version('"due": "text"', path='other.db')), [])       # another database
        self.assertEqual(self.changed(text, was, whole), [])                                          # a wider type holds them
        self.assertEqual(self.changed(due, was, *[was] * B.MOST_VERSIONS, text), ['tasks.due'])         # the newest are looked at
        self.assertEqual(self.changed(due, was, text, *[was] * B.MOST_VERSIONS), [])
        with self.assertLogs('omni_prod.business_kit', 'WARNING') as said:
            B._older([object()])
        self.assertIn('BUSINESS_KIT_OLD_VERSION_UNREADABLE', said.output[0])

    def test_a_table_of_another_version_has_records_without_the_new_required_field(self):
        was, old = self.version(), self.version(tables='"orders": {"no": "integer required"}, ')
        for more, why in ((', "state": "text required"', ['orders.state']), (', "state": "text"', []), ('', [])):
            self.assertEqual(self.changed(self.version(tables='"orders": {"no": "integer required"%s}, ' % more), was, old), why, more)
        new = self.version(tables='"orders": {"no": "integer required", "state": "text required"}, ')
        self.assertEqual(self.changed(new, was, self.version(tables='"orders": {"no": "integer required"}, ', path='other.db')), [])
        filled = {**new, 'app.py': new['app.py'].replace('tables={', 'fill={"orders.state": "new"}, tables={')}
        self.assertEqual(self.changed(filled, was, old), [])
        self.assertEqual(self.changed(self.version(tables='"visits": {"no": "integer required"}, '), was, old), [])      # a new table

    def test_the_generator_is_told_of_a_wider_type_that_another_version_wrote(self):
        _, e = self.built_again(self.version('"due": "text"'), self.version('"due": "integer"'))
        told = {r.id: r.text for r in e.architect.create_spec('x').requirements}['BUSINESS-KIT-RECORDS']
        self.assertIn('Give them this type: {"tasks.due": "text"}', told)
        for others in (('real', 'text'), ('text', 'real')):
            _, e = self.built_again(*(self.version(f'"due": "{t}"') for t in (*others, 'integer')))
            self.assertIn('Give them this type: {"tasks.due": "text"}', {r.id: r.text for r in e.architect.create_spec('x').requirements}['BUSINESS-KIT-RECORDS'])
        _, e = self.built_again(self.version('"due": "text"'), *[self.version('"due": "integer"')] * B.MOST_VERSIONS)
        self.assertNotIn('Give them', {r.id: r.text for r in e.architect.create_spec('x').requirements}['BUSINESS-KIT-RECORDS'])
        _, e = self.built_again(self.version('"due": "integer"'), self.version('"due": "text"'))
        self.assertNotIn('Give them', {r.id: r.text for r in e.architect.create_spec('x').requirements}['BUSINESS-KIT-RECORDS'])

    def test_the_same_path_written_in_other_words_is_the_same_path(self):
        path, folder = 'os.path.join(os.environ["DATA_DIR"], "app.db")', 'D = os.environ.get("DATA_DIR") or os.path.dirname(__file__)\n'
        for say, before in (('os.path.join(os.environ.get("DATA_DIR", os.path.dirname(__file__)), "app.db")', ''), ('os.path.join(D, "app.db")', folder),
                            ('f"{D}/app.db"', folder), ('D + "/app.db"', folder), ('str(Path(D) / "app.db")', 'from pathlib import Path\n' + folder),
                            ('path.join(environ["DATA_DIR"], "app.db")', 'from os import environ, path\n'), ('os.path.abspath(os.getenv("DATA_DIR") + "/app.db")', ''),
                            ('Path(D).resolve() / "app.db"', 'from pathlib import Path\n' + folder)):
            app = self.APP.replace('kit = Kit(' + path, before + 'kit = Kit(' + say)
            self.assertEqual(self.why(self.FIELDS, app), [], say)
        for say in ('"$DATA_DIR/app.db"', 'os.path.join("$DATA_DIR", "app.db")', '"app.db"', '"/tmp/app.db"', 'os.path.join(os.environ["DATA_DIR"], "/tmp/app.db")', 'os.path.join(os.environ["DATA_DIR"], "..", "app.db")',
                    'os.path.join(os.environ["HOME"], "app.db")', 'os.path.dirname(os.environ["DATA_DIR"]) + "/app.db"', 'os.environ["DATA_DIR"]'):
            app = {**kit_tests.product(self.APP.replace(path, say)), B.FILE: B.SOURCE}
            self.assertEqual([f['code'] for f in B.check(app)], ['KIT_PATH_UNREADABLE'], say)

    def test_a_path_that_cannot_be_read_fails_and_says_how_to_write_it(self):
        path = 'os.path.join(os.environ["DATA_DIR"], "app.db")'
        self.assertIn(path, self.APP)
        for app, codes in ((self.APP.replace('kit = Kit(' + path, 'PATH = ' + path + '\nkit = Kit(PATH'), []),
                           ('from config import DB_NAME\n' + self.APP.replace('"app.db"', 'DB_NAME'), ['KIT_PATH_UNREADABLE']),
                           (self.APP.replace('kit = Kit(' + path, 'def where(): return ' + path + '\nkit = Kit(where()'), ['KIT_PATH_UNREADABLE'])):
            self.assertEqual([f['code'] for f in B.check({**kit_tests.product(app), B.FILE: B.SOURCE})], codes)

    def test_tables_that_cannot_be_read_from_the_code_fail_already_in_the_build(self):
        named = self.APP.replace('kit = Kit(', 'TABLES = {"tasks": {%s}}\nkit = Kit(' % self.FIELDS).replace('tables={"tasks": {%s}}' % self.FIELDS, 'tables=TABLES')
        self.assertIn('tables=TABLES', named)
        for app, codes in ((named, []), (named.replace('TABLES = {', 'TABLES = dict() or {'), ['KIT_TABLES_UNREADABLE']),
                           (named + '\nTABLES["tasks"]["n"] = "integer"\n', ['KIT_TABLES_UNREADABLE']),
                           (named + '\nTABLES["tasks"].update(n="integer")\n', ['KIT_TABLES_UNREADABLE']),
                           (named + '\nTABLES = {}\n', ['KIT_TABLES_UNREADABLE']),
                           (self.APP + '\nother = Kit("x", tables={}, roles={})\n', ['KIT_TABLES_UNREADABLE'])):
            self.assertEqual([f['code'] for f in B.check({**kit_tests.product(app), B.FILE: B.SOURCE})], codes)


class TheProduct(unittest.TestCase):
    def serve(self, app, folder, data):
        for name, text in {**kit_tests.product(app), B.FILE: B.SOURCE}.items():
            (Path(folder) / name).parent.mkdir(exist_ok=True)
            (Path(folder) / name).write_text(text, encoding='utf-8')
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            port = s.getsockname()[1]
        process = subprocess.Popen([sys.executable, 'app.py'], cwd=folder, env={**os.environ, 'PORT': str(port), 'DATA_DIR': data},
                                   stderr=subprocess.DEVNULL)

        def stop():
            process.kill()
            process.wait()

        def ask(method, path, body=None, cookie=''):
            request = urllib.request.Request(f'http://127.0.0.1:{port}{path}', method=method, headers={'Cookie': cookie, 'Content-Type': 'application/json'},
                                             data=json.dumps(body).encode() if body is not None else None)
            for _ in range(100):
                try:
                    with urllib.request.urlopen(request, timeout=10) as answer:
                        return json.loads(answer.read()), (answer.headers['Set-Cookie'] or '').split(';')[0]
                except urllib.error.HTTPError:
                    raise
                except urllib.error.URLError:
                    time.sleep(0.1)
            raise AssertionError('the server did not start')
        self.addCleanup(stop)
        return ask, stop

    def test_an_update_of_a_running_product_keeps_its_users_and_records(self):
        with tempfile.TemporaryDirectory() as one, tempfile.TemporaryDirectory() as two, tempfile.TemporaryDirectory() as data:
            ask, stop = self.serve(kit_tests.APP, one, data)
            _, cookie = ask('POST', '/auth/signup', {**kit_tests.ME, 'organization': 'Acme'})
            task, _ = ask('POST', '/api/tasks', {'title': 'Call Avi', 'hours': 2}, cookie)
            stop()
            changed = kit_tests.APP.replace('"hours": "integer"', '"hours": "integer", "status": "text required"').replace(
                'roles={', 'fill={"tasks.status": "open"}, roles={')
            ask, _ = self.serve(changed, two, data)
            self.assertEqual(ask('GET', '/api/tasks', None, cookie)[0], [{**task, 'status': 'open'}])
            self.assertEqual(ask('PUT', '/api/tasks/' + task['id'], {'status': 'done'}, cookie)[0]['status'], 'done')


if __name__ == '__main__':
    unittest.main()
