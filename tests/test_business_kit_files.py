"""E07 stage 5: files that the users of a built business system upload are kept in its own folder.

A real server on the kit answers here, over HTTP, and the whole acceptance judges it once. Mutations:
tests/negative_controls/business_kit_files.json.
"""
import contextlib
import base64
from concurrent.futures import ThreadPoolExecutor
import http.client
import http.server
import io
import json
import os
import sqlite3
import tempfile
import socket
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from omni_prod import business_kit as B
from omni_prod.business_kit import business_kit as kit_module
from omni_prod.business_kit.business_kit import Kit, Refused
from omni_prod.infrastructure_provisioner import (InfrastructureProvisioningService, InfrastructureStageBlocked,
                                                  MemoryInfrastructureBindingRepository, UnconfiguredInfrastructureProvisioner)
from omni_prod.product_architect import ProductArchitect
from tests import test_business_kit as kit_tests
from tests.kit_inside import Inside, as_the_kit, database, store_of

PDF, PNG = b'%PDF-1.7 agreement', b'\x89PNG\r\n\x1a\n picture'
TEXT = 'מערכת לניהול תיקים למשרד עורכי דין, עם התחברות והרשאות לעובדים. העלאת מסמכים לכל תיק.'


def package(*names):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as made:
        for name in names:
            made.writestr(name, 'x')
    return out.getvalue()


class Files(unittest.TestCase):
    TABLES = {'cases': {'name': 'text required', 'paper': 'file', 'photo': 'file'}, 'notes': {'text': 'text'}}
    ROLES = {'admin': '*', 'clerk': {'cases': 'read create update'}, 'reader': {'notes': 'read'}}

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder, self.asked = Path(folder.name), 0
        self.kit = kit = self.open()

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                kit.handle(self)
            do_POST = do_DELETE = do_PATCH = do_GET

            def log_message(self, *a):
                pass
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.port = server.server_port

    def open(self):
        return Kit(str(self.folder / 'app.db'), tables=self.TABLES, roles=self.ROLES)

    def ask(self, method, path, body=None, cookie=''):
        self.asked += 1
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=30)
        self.addCleanup(conn.close)
        conn.request(method, path, json.dumps(body) if body is not None else None,
                     {'Cookie': cookie, 'Content-Type': 'application/json', 'X-Forwarded-For': f'203.0.113.{self.asked % 250}'})
        answer = conn.getresponse()
        return answer.status, answer.read(), answer.headers

    def join(self, email, **how):
        status, data, headers = self.ask('POST', '/auth/signup', {'email': email, 'password': 'long-enough', **how})
        self.assertEqual(status, 201, data)
        cookie = headers['Set-Cookie'].split(';')[0]
        return cookie, store_of(self.kit, {'Cookie': cookie})

    def member(self, admin, email, role):
        return self.join(email, invitation=json.loads(self.ask('POST', '/auth/invitations', {'role': role}, admin)[1])['invitation'])

    def send(self, cookie, name='agreement.pdf', content=PDF):
        status, data, _ = self.ask('POST', '/auth/files', {'name': name, 'data': base64.b64encode(content).decode()}, cookie)
        return status, json.loads(data)

    def upload(self, cookie, name='agreement.pdf', content=PDF):
        status, data = self.send(cookie, name, content)
        self.assertEqual(status, 201, data)
        return data['id']

    def on_disk(self):
        return sorted(os.listdir(self.folder / 'kit_files'))

    def refused(self, status, call, *args):
        with self.assertRaises(Refused) as no:
            call(*args)
        self.assertEqual(no.exception.status, status, no.exception)

    def test_a_file_is_served_only_to_those_who_may_read_its_record(self):
        a, a_store = self.join('a@x.example', organization='A')
        b, b_store = self.join('b@x.example', organization='B')
        clerk, clerk_store = self.member(a, 'c@x.example', 'clerk')
        reader, _ = self.member(a, 'r@x.example', 'reader')
        paper = self.upload(clerk)
        get = [self.ask('GET', '/auth/files/' + paper, None, who)[0] for who in (clerk, a, b, reader, '')]
        self.assertEqual(get, [200, 404, 404, 404, 401])                      # not in a record yet: its uploader alone
        self.refused(404, a_store.create, 'cases', {'name': 'x', 'paper': paper})
        self.refused(404, b_store.create, 'cases', {'name': 'x', 'paper': paper})
        case = clerk_store.create('cases', {'name': 'Levi', 'paper': paper})
        get = [self.ask('GET', '/auth/files/' + paper, None, who)[0] for who in (clerk, a, b, reader, '')]
        self.assertEqual(get, [200, 200, 404, 404, 401])
        self.assertEqual([self.ask('DELETE', '/auth/files/' + paper, None, who)[0] for who in (b, reader, a)], [404, 404, 409])
        self.refused(404, clerk_store.create, 'cases', {'name': 'x', 'paper': paper})          # a file is in one record
        self.refused(404, b_store.file, paper)
        self.assertEqual(a_store.file(case['paper']), {'id': paper, 'name': 'agreement.pdf', 'type': 'application/pdf', 'size': len(PDF)})
        self.assertEqual(self.ask('GET', '/auth/files/' + paper, None, a)[1], PDF)

    def test_a_file_is_a_download_and_never_a_page(self):
        a, _ = self.join('a@x.example', organization='A')
        for name, content, kind in (('הסכם "1".pdf', PDF, 'application/pdf'), ('note.txt', b'<script>alert(1)</script>', 'text/plain; charset=utf-8')):
            status, body, headers = self.ask('GET', '/auth/files/' + self.upload(a, name, content), None, a)
            self.assertEqual((status, body, headers.get_all('Content-Type')), (200, content, [kind]))
            self.assertTrue(headers['Content-Disposition'].startswith('attachment; filename="'))
            self.assertEqual((headers['X-Content-Type-Options'], headers['Content-Security-Policy']), ('nosniff', "default-src 'none'; sandbox"))

    def test_what_is_inside_decides_and_not_the_name(self):
        a, _ = self.join('a@x.example', organization='A')
        for name, content in (('page.html', b'<html>'), ('icon.svg', b'<svg/>'), ('run.exe', b'MZ'), ('pdf', PDF), ('a.pdf', b'<html>'),
                              ('a.png', PDF), ('a.pdf.html', PDF), ('a.txt', PNG), ('a.txt', b'a\0b'), ('a.csv', 'שלום'.encode('cp1255')), ('a.docx', b'PK\x03\x04'),
                              ('a.docx', package('word/document.xml')), ('a.xlsx', package('[Content_Types].xml', 'word/document.xml')),
                              ('a.docx', package('[Content_Types].xml', 'word/document.xml', 'word/vbaProject.bin'))):
            self.assertEqual(self.send(a, name, content)[0], 415, name)
        self.assertEqual(self.on_disk(), [])
        for name, content in (('a.PNG', PNG), ('a.docx', package('[Content_Types].xml', 'word/document.xml')), ('a.csv', 'שם,סכום'.encode())):
            self.assertEqual(self.send(a, name, content)[0], 201, name)
        for body in ({}, [], {'name': 'a.pdf', 'data': 5}, {'name': 'a.pdf', 'data': '%%%'}, {'name': '', 'data': ''}):
            self.assertEqual(self.ask('POST', '/auth/files', body, a)[0], 400, body)
        self.assertEqual(self.ask('POST', '/auth/files', {'name': 'a.png', 'data': 'data:image/png;base64,' + base64.b64encode(PNG).decode()}, a)[0], 201)

    def test_a_hostile_name_or_address_reaches_no_other_file(self):
        a, _ = self.join('a@x.example', organization='A')
        for name, kept in (('../../app.pdf', 'app.pdf'), ('C:\\x\\y.pdf', 'y.pdf'), ('/etc/a\r\nSet-Cookie: x=1.pdf', 'aSet-Cookie: x=1.pdf'),
                           ('invoice\u202efdp.pdf', 'invoicefdp.pdf'), ('x' * 400 + '.pdf', 'x' * 146 + '.pdf')):
            status, data = self.send(a, name)
            self.assertEqual((status, data['name']), (201, kept))
            headers = self.ask('GET', '/auth/files/' + data['id'], None, a)[2]
            self.assertIsNone(headers['Set-Cookie'])
        self.assertTrue(all(len(n) == 32 and set(n) <= set('0123456789abcdef') for n in self.on_disk()))
        self.assertEqual({p.name for p in self.folder.iterdir()} - {'app.db', 'app.db-journal'}, {'kit_files'})
        for path in ('../app.db', '..%2fapp.db', '%2e%2e/app.db', 'x' * 32, ''):
            self.assertEqual(self.ask('GET', '/auth/files/' + path, None, a)[0], 404, path)

    def test_each_limit_refuses_before_the_disk_fills(self):
        a, store = self.join('a@x.example', organization='A')
        b, _ = self.join('b@x.example', organization='B')
        self.assertEqual(self.send(a, content=PDF + b'x' * kit_module.MAX_FILE)[0], 413)
        self.assertEqual(self.send(a, content=PDF + b'x' * (kit_module.MAX_FILE - len(PDF)))[0], 201)
        with mock.patch.object(kit_module, 'MAX_FILE', 10_000):
            self.assertEqual(self.send(a, content=PDF + b'x' * 10_000)[0], 413)
        with mock.patch.object(kit_module, 'MAX_ORG_FILES', 7_010_000), mock.patch.object(kit_module, 'MAX_ALL_FILES', 7_020_000):
            self.assertEqual([self.send(who, content=PDF + b'x' * 9_000)[0] for who in (a, a, b, b)], [201, 507, 201, 507])
        self.assertEqual(len(self.on_disk()), 3)
        with mock.patch.object(kit_module, 'MAX_ORG_FILES', 7_000_000 + 4096 * 3 + 9_020):                # a small file takes a whole block
            self.assertEqual([self.send(a)[0] for _ in range(4)], [201, 201, 201, 507])
        self.assertIn(429, [self.send(b)[0] for _ in range(31)])
        with mock.patch.object(kit_module.tempfile, 'SpooledTemporaryFile', side_effect=AssertionError('read')):                    # refused before it is read
            self.assertEqual(self.send(b)[0], 429)
        self.assertEqual(self.ask('POST', '/auth/files', {'name': 'a.pdf', 'data': 'x' * 200_000})[0], 413)    # not signed in: not kept
        self.assertEqual(self.ask('POST', '/auth/files', {'name': 'a.pdf', 'data': ''})[0], 401)
        reader, _ = self.member(a, 'r@x.example', 'reader')
        self.assertEqual(self.send(reader)[0], 403)

    def test_only_a_few_files_are_in_memory_at_once(self):
        a, _ = self.join('a@x.example', organization='A')
        now, seen, lock, read = [0], [], threading.Lock(), Inside(self.kit)._body

        def body(request, arrived):
            with lock:
                now[0] += 1
                seen.append(now[0])
            time.sleep(0.05)
            try:
                return read(request, arrived)
            finally:
                with lock:
                    now[0] -= 1
        with mock.patch.object(Inside(self.kit), '_body', body), ThreadPoolExecutor(9) as pool:
            self.assertEqual(set(pool.map(lambda _: self.send(a)[0], range(9))), {201})
        self.assertEqual((len(seen), max(seen)), (9, 3))

    def test_slow_senders_keep_nobody_else_waiting(self):
        a, _ = self.join('a@x.example', organization='A')
        b, _ = self.join('b@x.example', organization='B')

        def begin():
            conn = socket.create_connection(('127.0.0.1', self.port), timeout=20)
            self.addCleanup(conn.close)
            conn.sendall(f'POST /auth/files HTTP/1.0\r\nCookie: {a}\r\nContent-Type: application/json\r\nContent-Length: 5000\r\n\r\n{{"name'.encode())
            return conn

        def arriving(n):
            end = time.monotonic() + 10
            while len(Inside(self.kit)._arriving) != n and time.monotonic() < end:
                time.sleep(0.02)
            self.assertEqual(len(Inside(self.kit)._arriving), n)
        slow = [begin() for _ in range(10)]
        arriving(10)
        began = time.monotonic()
        self.assertEqual(self.send(b)[0], 201)
        self.assertLess(time.monotonic() - began, 5)
        self.assertEqual(self.send(a)[0], 429)                             # ten at once are enough for one user
        for conn in slow:
            conn.close()
        arriving(0)
        self.assertEqual(self.send(a)[0], 201)
        with mock.patch.object(kit_module, 'RECEIVE_SECONDS', 0):
            self.assertEqual(self.send(a)[0], 408)
        self.assertEqual(len(self.on_disk()), 2)

    def test_what_is_on_its_way_takes_room_and_what_is_refused_is_not_waited_for(self):
        a, _ = self.join('a@x.example', organization='A')
        reader, _ = self.member(a, 'r@x.example', 'reader')

        def begin(cookie, size, sent=b'{"name'):
            conn = socket.create_connection(('127.0.0.1', self.port), timeout=20)
            self.addCleanup(conn.close)
            conn.sendall(f'POST /auth/files HTTP/1.0\r\nCookie: {cookie}\r\nContent-Type: application/json\r\nContent-Length: {size}\r\n\r\n'.encode() + sent)
            return conn

        def answer(conn):
            return int(conn.makefile('rb').readline().split()[1])
        with mock.patch.object(kit_module, 'DROP_SECONDS', 0.3):
            with mock.patch.object(kit_module.tempfile, 'SpooledTemporaryFile', side_effect=AssertionError('kept')):
                self.assertEqual(answer(begin(reader, 5000)), 403)         # may not add files: nothing is kept, or waited for
            slow = begin(a, 9_000_000)
            end = time.monotonic() + 10
            while not any(size for _, _, size in list(Inside(self.kit)._arriving.values())) and time.monotonic() < end:
                time.sleep(0.02)
            for limit in ('MAX_ORG_FILES', 'MAX_ALL_FILES'):
                with mock.patch.object(kit_module, limit, 9_000_100):
                    self.assertEqual(self.send(a, content=PDF + b'x' * 1000)[0], 507)
            slow.close()
            while Inside(self.kit)._arriving and time.monotonic() < end:
                time.sleep(0.02)
            with mock.patch.object(kit_module, 'MAX_ORG_FILES', 9_000_100):
                self.assertEqual(self.send(a)[0], 201)
            self.assertEqual(answer(begin('x=1', 5000)), 408)              # nobody's request does not hold the server either

    def test_a_file_that_is_being_stored_takes_its_room_once(self):
        a, _ = self.join('a@x.example', organization='A')
        real, seen = Inside(self.kit)._upload, []

        def upload(user, body):
            seen.append(sum(n for _, _, n in Inside(self.kit)._arriving.values()))
            return real(user, body)
        with mock.patch.object(Inside(self.kit), '_upload', upload):
            self.assertEqual(self.send(a, content=PDF + b'x' * 50_000)[0], 201)
        self.assertEqual(seen, [0])

    def test_a_disk_that_is_full_and_a_length_that_is_not_told_get_an_answer(self):
        a, _ = self.join('a@x.example', organization='A')

        class Full:
            def write(self, piece): raise OSError(28, 'full')
            def close(self): raise OSError(28, 'full')
        with mock.patch.object(kit_module.tempfile, 'SpooledTemporaryFile', return_value=Full()):
            self.assertEqual([self.send(a, content=content)[0] for content in (PDF, PDF + b'x' * 7_000_000)], [507, 507])
        with socket.create_connection(('127.0.0.1', self.port), timeout=20) as conn:
            conn.sendall(b'POST /auth/login HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nTransfer-Encoding: chunked\r\n\r\n2\r\n{}\r\n0\r\n\r\n')
            self.assertEqual(int(conn.makefile('rb').readline().split()[1]), 411)

    def test_a_request_of_many_small_things_is_refused_before_it_is_opened(self):
        a, _ = self.join('a@x.example', organization='A')
        with mock.patch.object(kit_module.json, 'loads', side_effect=AssertionError('opened')):
            for small in ([{}] * 6000, [[[]]] * 3000):
                self.assertEqual(self.ask('POST', '/auth/files', {'name': 'a.pdf', 'data': small}, a)[0], 400)

    def test_nothing_an_organisation_does_without_end_passes_its_part(self):
        a, store = self.join('a@x.example', organization='A')
        note = store.create('notes', {'text': 'x' * 3000})
        _, clerk = self.member(a, 'c@x.example', 'clerk')
        used = self.used()
        with mock.patch.object(kit_module, 'MAX_ORG_RECORDS', used - 1):
            self.refused(507, store.update, 'notes', note['id'], {'text': 'x' * 2999})       # its line in the log is longer than that
            store.update('notes', note['id'], {'text': 'x' * 2000})
            self.assertLess(self.used(), used)
        with mock.patch.object(kit_module, 'MAX_ORG_RECORDS', 10):
            self.assertEqual(self.ask('POST', '/auth/invitations', {'role': 'clerk'}, a)[0], 507)
            self.assertEqual(self.ask('PATCH', '/auth/members/' + clerk.user['id'], {'role': 'reader'}, a)[0], 507)
            self.assertEqual(self.ask('DELETE', '/auth/members/' + clerk.user['id'], None, a)[0], 200)
        with mock.patch.object(kit_module, 'MAX_INVITATIONS', 2):
            self.assertEqual([self.ask('POST', '/auth/invitations', {'role': 'clerk'}, a)[0] for _ in range(3)], [201, 201, 409])

    def used(self):
        with contextlib.closing(database(self.folder / 'app.db')) as db:
            return db.execute('SELECT max(used) FROM kit_orgs').fetchone()[0]

    def test_a_record_that_came_and_went_leaves_only_its_lines(self):
        a, store = self.join('a@x.example', organization='A')
        with contextlib.closing(database(self.folder / 'app.db')) as db:
            def lines():
                return db.execute("SELECT sum(140 + length(email) + length(action) + length(coalesce(what, '')) + length(coalesce(record_id, '')) "
                                  "+ length(fields)) FROM kit_log").fetchone()[0]
            before = self.used() - lines()
            row = store.create('cases', {'name': 'Dana'})                   # two empty fields
            store.update('cases', row['id'], {'name': 'Dana Levi'})
            later = Kit(str(self.folder / 'app.db'), tables={**self.TABLES, 'cases': {**self.TABLES['cases'], 'city': 'text required', 'memo': 'text'}},
                        roles=self.ROLES, fill={'cases.city': 'Haifa'})
            store_of(later, {'Cookie': a}).update('cases', row['id'], {'city': 'Jerusalem'})
            store.delete('cases', row['id'])                               # by the version that does not know the city
            self.assertEqual(self.used() - lines(), before)

    def test_changes_alone_do_not_fill_the_product(self):
        a, store = self.join('a@x.example', organization='A')
        note = store.create('notes', {'text': 'on'})
        with mock.patch.object(kit_module, 'MAX_ORG_RECORDS', 5_000), self.assertRaises(Refused) as no:
            for i in range(100):
                store.update('notes', note['id'], {'text': ('no', 'on')[i % 2]})
        self.assertEqual((no.exception.status, i > 5), (507, True))
        with mock.patch.object(kit_module, 'MAX_ORG_RECORDS', 5_000):
            store.delete('notes', note['id'])

    def test_an_organisation_that_fills_its_part_stops_alone_and_a_full_product_still_lets_sign_in_and_delete(self):
        a, store = self.join('a@x.example', organization='A')
        b, other = self.join('b@x.example', organization='B')
        with mock.patch.object(kit_module, 'MAX_ORG_RECORDS', 30_000):
            notes = [store.create('notes', {'text': 'x' * 15_000}) for _ in range(2)]
            self.refused(507, store.create, 'notes', {'text': 'x'})
            self.refused(507, store.update, 'notes', notes[0]['id'], {'text': 'y' * 15_001})
            store.update('notes', notes[0]['id'], {'text': 'short'})
            self.assertEqual(self.send(b)[0], 201)
            other.create('notes', {'text': 'x'})
            store.delete('notes', notes[1]['id'])
            for _ in range(2):                                             # what was deleted made room
                store.create('notes', {'text': 'x' * 15_000})
        with mock.patch.object(kit_module, 'FOR_RECORDS', 0):
            self.refused(507, other.create, 'notes', {'text': 'x'})
            self.assertEqual((self.send(b)[0], self.ask('POST', '/auth/signup', {'email': 'c@x.example', 'password': 'long-enough', 'organization': 'C'})[0]), (507, 507))
            self.assertEqual(self.ask('POST', '/auth/login', {'email': 'a@x.example', 'password': 'long-enough'})[0], 200)
            store.delete('notes', notes[0]['id'])

    def test_the_database_has_a_size_it_does_not_pass_and_what_is_in_it_stays(self):
        _, store = self.join('a@x.example', organization='A')
        note = store.create('notes', {'text': 'first'})
        most = os.path.getsize(self.folder / 'app.db') + 100_000
        with mock.patch.object(kit_module, 'MAX_DATABASE', most), mock.patch.object(kit_module, 'FOR_RECORDS', 2):
            with self.assertRaises(Refused) as no:
                for _ in range(50):
                    store.create('notes', {'text': 'x' * 20_000})
            self.assertEqual(no.exception.status, 507)
            self.assertEqual(store.get('notes', note['id']), note)
            self.assertLessEqual(os.path.getsize(self.folder / 'app.db'), most)
            for row in store.list('notes', limit=5):
                store.delete('notes', row['id'])                          # there is always a way to make room
            store.create('notes', {'text': 'again'})

    def test_a_file_goes_with_its_record_and_with_the_change_that_replaced_it(self):
        a, store = self.join('a@x.example', organization='A')
        first, second, photo = self.upload(a), self.upload(a), self.upload(a, 'a.png', PNG)
        case = store.create('cases', {'name': 'Levi', 'paper': first, 'photo': photo})
        self.assertEqual(store.update('cases', case['id'], {'name': 'Cohen', 'paper': first})['paper'], first)
        self.assertEqual(len(self.on_disk()), 3)
        self.assertEqual(store.update('cases', case['id'], {'paper': second})['paper'], second)
        self.assertEqual(self.on_disk(), sorted([second, photo]))
        self.refused(404, store.update, 'cases', case['id'], {'photo': second})
        self.assertEqual(self.on_disk(), sorted([second, photo]))
        store.update('cases', case['id'], {'photo': None})
        self.assertEqual(self.on_disk(), [second])
        store.delete('cases', case['id'])
        self.assertEqual((self.on_disk(), self.ask('GET', '/auth/files/' + second, None, a)[0]), ([], 404))

    def test_what_nobody_used_is_removed_and_a_failed_upload_leaves_nothing(self):
        a, store = self.join('a@x.example', organization='A')
        old, kept, mine = self.upload(a), self.upload(a), self.upload(a)
        store.create('cases', {'name': 'Levi', 'paper': kept})
        self.assertEqual(self.ask('DELETE', '/auth/files/' + mine, None, a)[0], 200)
        self.assertEqual(self.on_disk(), sorted([old, kept]))
        with Inside(self.kit)._write() as db:
            db.execute('UPDATE kit_files SET created_at = ?', (time.time() - 25 * 3600,))
        new = self.upload(a)
        self.assertEqual(self.on_disk(), sorted([kept, new]))
        with mock.patch.object(Kit, '_log', side_effect=RuntimeError('disk')), self.assertRaises(RuntimeError):
            Inside(self.kit)._upload(self.kit.user({'Cookie': a}), {'name': 'a.pdf', 'data': base64.b64encode(PDF).decode()})
        self.assertEqual(self.on_disk(), sorted([kept, new]))
        (self.folder / 'kit_files' / 'photos').mkdir()
        for name, age in (('f' * 32, 7200), ('e' * 32, 0), ('price-list.pdf', 7200)):                  # a crash between the disk and the database
            as_the_kit('open(path, "wb").write(b"x")', path=self.folder / 'kit_files' / name)
            os.utime(self.folder / 'kit_files' / name, (time.time() - age,) * 2)
        self.open()
        self.assertEqual(self.on_disk(), sorted([kept, new, 'e' * 32, 'not_in_the_database', 'photos', 'price-list.pdf']))

    def test_the_log_tells_of_the_file_and_not_its_name(self):
        a, _ = self.join('a@x.example', organization='A')
        self.ask('DELETE', '/auth/files/' + self.upload(a, 'Dana Private.pdf'), None, a)
        rows = json.loads(self.ask('GET', '/auth/activity', None, a)[1])['rows']
        self.assertEqual([r['action'] for r in rows[:2]], ['deleted a file', 'uploaded a file'])
        self.assertNotIn('Private', json.dumps(rows))


class TheRequest(unittest.TestCase):
    def contract(self, text=TEXT, flag='on'):
        with kit_tests.flags(OMNI_BUSINESS_KIT=flag):
            return ProductArchitect().compile(text, project_id='p', contract_version=1)

    def modes(self, contract):
        return {r.kind: r.connection_mode for r in contract.infrastructure}

    def ready(self, contract):
        stage = InfrastructureProvisioningService(provisioner=UnconfiguredInfrastructureProvisioner(reason='none'),
                                                  repository=MemoryInfrastructureBindingRepository())
        try:
            return stage.require_ready(contract, tenant_id='t', project_id='p', environment='preview')
        except InfrastructureStageBlocked as stopped:
            return str(stopped)

    def test_a_request_with_uploads_needs_no_storage_service(self):
        off, on = self.contract(flag='off'), self.contract()
        self.assertEqual(self.modes(off)['object_storage'], 'PLATFORM_MANAGED')
        self.assertIn('object_storage', self.ready(off))                       # today: the build stops here
        self.assertEqual(set(self.modes(on).values()), {'SELF_CONTAINED'})
        self.assertIn('object_storage', self.ready(on)['self_contained']['embedded'])

    def test_a_product_that_does_not_get_the_kit_keeps_the_requirement(self):
        self.assertEqual(self.modes(self.contract('Store files in our own Amazon S3 bucket. Users sign in and upload documents.'))['object_storage'],
                         'PLATFORM_MANAGED')
        needs = self.contract(flag='off').infrastructure
        with kit_tests.flags(OMNI_BUSINESS_KIT='on'), mock.patch('omni_prod.intake.families.read_output_type', return_value='game'):
            self.assertEqual(B.files_in_product(needs, {'prompt': TEXT, 'user_roles': ['admin']}), needs)
        for text in ('דף נחיתה לצלם עם טופס העלאת תמונות. בלי התחברות.',):
            self.assertNotIn('SELF_CONTAINED', [m for k, m in self.modes(self.contract(text)).items() if k == 'object_storage'])

    def test_a_contract_approved_with_files_inside_gets_the_kit_whatever_the_flag_says_later(self):
        contract = self.contract().to_dict()
        e, _ = kit_tests.engine()
        with kit_tests.flags(OMNI_BUSINESS_KIT='off'):
            self.assertEqual(B.install(e, contract=contract), 'on')
            self.assertEqual(B.install(kit_tests.engine()[0], contract=self.contract(flag='off').to_dict()), 'flag_off')

    def test_a_built_product_with_files_passes_the_two_organisation_check(self):
        app = kit_tests.APP.replace('"hours": "integer"', '"hours": "integer", "paper": "file"')
        sent = {'id': 'upload', 'kind': 'data_create', 'method': 'POST', 'path': '/auth/files', 'expect_status': 201,
                'json': {'name': 'a.pdf', 'data': base64.b64encode(PDF).decode()}, 'capture': {'paper': 'id'}}
        steps = [*kit_tests.STEPS[:5], sent, {**kit_tests.STEPS[5], 'json': {'title': 'Call Avi', 'paper': '${paper}'}},
                 {'id': 'file', 'kind': 'data_read', 'path': '/auth/files/${paper}'}, *kit_tests.STEPS[6:]]
        with mock.patch.object(kit_tests, 'APP', app), mock.patch.object(kit_tests, 'STEPS', steps), \
                mock.patch.object(kit_tests.product, '__defaults__', (app,)):
            ran = kit_tests.TheBuild('judged').judged()
        self.assertLessEqual({'other_organisation_file', 'other_organisation_delete_upload', 'no_sign_in_file'}, ran)


if __name__ == '__main__':
    unittest.main()
