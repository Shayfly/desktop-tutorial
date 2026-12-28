"""The owner's button (2026-12-28): the flag, the ticket file on the preview host's real filesystem, and the one change of
the workspace page's policy. No database: the route on the real app, queue and router is tests/test_owner_access_button_pg.py."""
from __future__ import annotations

import json
import os
import socket
import stat
import tempfile
import threading
import unittest
import uuid
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from omni_prod import owner_access, owner_entry, preview_inspector, pricing
from omni_prod.preview_runtime import PREVIEW_UID, project_data_dir
from omni_prod.web_security import configure_web_security

ROOT = Path(__file__).resolve().parents[1]
DIGEST = 'a' * 64
NOW = 1_900_000_000


class TheFlag(unittest.TestCase):
    def test_default_and_off_are_off_for_everyone(self):
        for env in ({}, {'OMNI_OWNER_ACCESS': 'off'}):
            with mock.patch.dict(os.environ, env, clear=True):
                self.assertFalse(owner_access.enabled(pricing.OWNER_ACCOUNT_ID))

    def test_owner_is_the_owners_account_only_and_on_is_everyone(self):
        other = f'usr_{uuid.uuid4().hex}'
        with mock.patch.dict(os.environ, {'OMNI_OWNER_ACCESS': 'owner'}):
            self.assertTrue(owner_access.enabled(pricing.OWNER_ACCOUNT_ID))
            self.assertFalse(owner_access.enabled(other))
            self.assertFalse(owner_access.enabled(None))
        with mock.patch.dict(os.environ, {'OMNI_OWNER_ACCESS': 'on'}):
            self.assertTrue(owner_access.enabled(other))

    def test_an_unknown_value_raises(self):
        with mock.patch.dict(os.environ, {'OMNI_OWNER_ACCESS': 'yes'}), self.assertRaises(ValueError):
            owner_access.enabled(pricing.OWNER_ACCOUNT_ID)

    def test_held_is_the_module_at_the_root(self):
        self.assertTrue(owner_access.held({'owner_access.py': 'x', 'app.py': ''}))
        self.assertFalse(owner_access.held({'lib/owner_access.py': 'x', 'app.py': ''}))
        self.assertFalse(owner_access.held(None))


class TheTicketFile(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / 'data'
        self.data.mkdir()
        self.tickets = self.data / 'owner-access' / 'tickets'

    def write(self, digest=DIGEST, expires=NOW + 600):
        owner_entry.write_ticket(str(self.data), digest, expires, now=NOW)

    def test_the_contract_file_modes_and_owners(self):
        self.write()
        path = self.tickets / f'{DIGEST}.json'
        self.assertEqual(json.loads(path.read_text()), {'v': 1, 'expires': NOW + 600})
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o644)
        self.assertEqual(stat.S_IMODE(self.tickets.stat().st_mode), 0o755)
        self.assertEqual(os.listdir(self.tickets), [f'{DIGEST}.json'])
        if os.geteuid() == 0:
            self.assertEqual((path.stat().st_uid, self.tickets.stat().st_uid), (0, 0))
            self.assertEqual((self.data / 'owner-access').stat().st_uid, PREVIEW_UID)

    def test_a_tickets_folder_the_product_made_is_taken_over(self):
        self.tickets.mkdir(parents=True, mode=0o777)
        os.chmod(self.tickets, 0o777)
        if os.geteuid() == 0:
            os.chown(self.tickets, PREVIEW_UID, PREVIEW_UID)
        self.write()
        self.assertEqual(stat.S_IMODE(self.tickets.stat().st_mode), 0o755)
        if os.geteuid() == 0:
            self.assertEqual(self.tickets.stat().st_uid, 0)

    def test_a_link_where_a_folder_belongs_is_refused_and_nothing_lands_outside(self):
        for link in ('owner-access', 'owner-access/tickets'):
            outside = self.root / f'outside-{uuid.uuid4().hex}'
            outside.mkdir()
            data = self.root / f'data-{uuid.uuid4().hex}'
            (data / link).parent.mkdir(parents=True, exist_ok=True)
            (data / link).symlink_to(outside, target_is_directory=True)
            with self.subTest(link=link):
                with self.assertRaises(OSError):
                    owner_entry.write_ticket(str(data), DIGEST, NOW + 600, now=NOW)
                self.assertEqual(os.listdir(outside), [])

    def test_a_data_folder_that_is_itself_a_link_is_refused(self):
        linked = self.root / 'linked'
        linked.symlink_to(self.data, target_is_directory=True)
        with self.assertRaises(OSError):
            owner_entry.write_ticket(str(linked), DIGEST, NOW + 600, now=NOW)

    def test_a_link_at_the_tickets_own_name_is_replaced_not_followed(self):
        victim = self.root / 'victim'
        victim.write_text('untouched')
        self.tickets.mkdir(parents=True)
        (self.tickets / f'{DIGEST}.json').symlink_to(victim)
        self.write()
        self.assertEqual(victim.read_text(), 'untouched')
        self.assertFalse((self.tickets / f'{DIGEST}.json').is_symlink())

    def test_the_expiry_is_at_most_900_seconds_ahead(self):
        for expires in (NOW, NOW - 1, NOW + 901, NOW + 10 ** 9, True, NOW + 600.5, str(NOW + 600)):
            with self.subTest(expires=expires), self.assertRaises(ValueError):
                self.write(expires=expires)
        self.assertFalse(self.tickets.exists())
        self.write(expires=NOW + 900)
        self.assertLessEqual(owner_entry.TICKET_TTL_SECONDS, 900)

    def test_a_hash_that_is_not_64_hex_is_refused(self):
        for digest in ('', 'a' * 63, 'A' * 64, '../' + 'a' * 61, 'a' * 64 + '\n'):
            with self.subTest(digest=digest), self.assertRaises(ValueError):
                self.write(digest=digest)
        self.assertFalse(self.tickets.exists())

    def test_cleanup_removes_at_most_50_expired_tickets_and_nothing_else(self):
        self.tickets.mkdir(parents=True)
        for n in range(60):
            (self.tickets / f'{n:064x}.json').write_text(json.dumps({'v': 1, 'expires': NOW - 1}))
        live, junk, keep = 'b' * 64 + '.json', 'c' * 64 + '.json', 'note.txt'
        (self.tickets / live).write_text(json.dumps({'v': 1, 'expires': NOW + 60}))
        (self.tickets / junk).write_text('[' * 200)                 # hostile content
        (self.tickets / keep).write_text(json.dumps({'expires': 0}))
        os.mkfifo(self.tickets / ('d' * 64 + '.json'))             # a read would hang
        (self.tickets / ('e' * 64 + '.json')).symlink_to(self.data)
        self.write()
        left = set(os.listdir(self.tickets))
        self.assertEqual(len([n for n in left if n.startswith('0' * 60)]), 10)
        self.assertTrue({live, junk, keep, f'{DIGEST}.json'} <= left)

    def test_only_a_running_persistent_preview_of_this_host_gets_a_file(self):
        rows = {'status': 'RUNNING', 'runtime_host': 'host-a', 'project_id': 'acc:prj', 'data_storage': 'persistent'}
        data = Path(project_data_dir(str(self.root), 'acc:prj'))
        data.mkdir()
        preview_id = 'prv_' + uuid.uuid4().hex

        class Repo:
            row = rows

            def owner_entry_target(self, _):
                return self.row

        def run(**change):
            repo = Repo()
            repo.row = {**rows, **change}
            import time
            owner_entry._write_for_preview(preview_id, DIGEST, int(time.time()) + 60, repo=repo,
                                           data_root=str(self.root), this_host='host-a')

        for change in ({'status': 'STOPPED'}, {'runtime_host': 'host-b'}, {'data_storage': 'temporary'}):
            with self.subTest(change=change), self.assertRaises(RuntimeError):
                run(**change)
        with self.assertRaises(ValueError):
            owner_entry._write_for_preview('prv_x/../..', DIGEST, 0, repo=Repo(), data_root=str(self.root), this_host='host-a')
        self.assertEqual(os.listdir(data), [])
        run()
        self.assertTrue((data / 'owner-access' / 'tickets' / f'{DIGEST}.json').is_file())


class TheWorkspacePolicy(unittest.TestCase):
    """The new tab is about:blank: it inherits the workspace page's policy, so form-action must name the preview hosts."""

    def policy(self, path: str, **env) -> str:
        app = FastAPI()
        app.get(path)(lambda: 'x')
        configure_web_security(app, raw_origins='http://127.0.0.1:8000', production=False)
        with mock.patch.dict(os.environ, {'PREVIEW_DOMAIN_TEMPLATE': 'https://{preview_id}.preview.example.test', **env}):
            return TestClient(app).get(path).headers['content-security-policy']

    def test_form_action_names_the_preview_hosts_only_on_the_page_and_only_while_the_flag_is_on(self):
        wide = "form-action 'self' https://*.preview.example.test;"
        for value in ('owner', 'on'):
            self.assertIn(wide, self.policy('/', OMNI_OWNER_ACCESS=value))
        for value in ('off', '', 'yes'):
            self.assertIn("form-action 'self';", self.policy('/', OMNI_OWNER_ACCESS=value))
        self.assertIn("form-action 'self';", self.policy('/api/x', OMNI_OWNER_ACCESS='on'))


class ThePage(unittest.TestCase):
    def test_the_button_is_hidden_until_the_server_says_otherwise(self):
        html = (ROOT / 'omni_prod' / 'assets' / 'index.html').read_text(encoding='utf-8')
        tag = next(line for line in html.splitlines() if 'id="ownerEntryBtn"' in line)
        self.assertIn(' hidden ', tag)


if __name__ == '__main__':
    unittest.main()


def test_a_header_with_a_line_break_in_it_is_never_sent():
    """The inspector's one place for every header: the product's own answer included (a folded header holds a CR LF)."""
    upstream = socket.socket()
    upstream.bind(('127.0.0.1', 0))
    upstream.listen(1)

    def answer():
        conn, _ = upstream.accept()
        with conn:
            conn.recv(65536)
            conn.sendall(b'HTTP/1.1 200 OK\r\nX-Folded: a\r\n X-Injected: 1\r\nX-Kept: yes\r\nContent-Length: 2\r\n\r\nok')
    threading.Thread(target=answer, daemon=True).start()

    class Routes:
        def port_for(self, preview_id):
            return upstream.getsockname()[1]
    router = ThreadingHTTPServer(('127.0.0.1', 0), preview_inspector.make_inspecting_handler(Routes(), 'preview.test'))
    threading.Thread(target=router.serve_forever, daemon=True).start()
    with socket.create_connection(('127.0.0.1', router.server_address[1]), timeout=20) as sock:
        sock.sendall(b'GET / HTTP/1.1\r\nHost: prv-0123456789abcdef.preview.test\r\nConnection: close\r\n\r\n')
        said = b''
        while b'\r\n\r\nok' not in said:
            piece = sock.recv(65536)
            assert piece, said
            said += piece
    router.shutdown()
    upstream.close()
    assert b'X-Kept: yes' in said and b'X-Folded' not in said and b'X-Injected' not in said, said
