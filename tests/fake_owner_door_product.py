"""A small product with visitors' records, right or wrong one way per mode, for the gate's tests over real HTTP. Its
administrator door is the real omni_prod/owner_access/owner_access.py; only the modes that break the door itself answer
it by hand. State lives in the data folder, so a restart keeps it and an empty folder has none."""
from __future__ import annotations

import hashlib
import http.server
import json
import os
import re
import secrets
import sys
import time

from omni_prod.owner_access.owner_access import OwnerAccess

BROKEN_DOOR = ('no_door', 'any_ticket', 'reusable', 'forgets', 'account_is_staff', 'prints_ticket')


def handler(mode: str, data_dir, log=None):
    """data_dir: a callable that says where the product keeps its data now."""
    said = log if log is not None else []

    def load():
        try:
            with open(os.path.join(data_dir(), 'db.json'), encoding='utf-8') as f:
                return json.load(f)
        except OSError:
            return {'admin': None, 'owner_sessions': [], 'used': [], 'users': {}, 'sessions': {}, 'records': []}

    def save(db):
        with open(os.path.join(data_dir(), 'db.json'), 'w', encoding='utf-8') as f:
            json.dump(db, f)

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def answer(self, status, data, cookie=None, kind='application/json', location=None):
            body = data.encode() if isinstance(data, str) else json.dumps(data).encode()
            self.send_response(status)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(body)))
            if cookie:
                self.send_header('Set-Cookie', cookie + '; Path=/; HttpOnly; Secure; SameSite=Lax')
            self.end_headers()
            self.wfile.write(body)

        def cookie(self, name):
            found = re.search(name + r'=([\w\-]+)', self.headers.get('Cookie') or '')
            return found.group(1) if found else None

        def access(self):
            return OwnerAccess(os.path.join(data_dir(), 'owner-access'), lang='en')

        def real_door(self):
            return mode not in BROKEN_DOOR and self.access().handle(self)

        def owner(self, db):
            if mode not in BROKEN_DOOR:
                return self.access().user(self) is not None
            return self.cookie('owner_access') in db['owner_sessions']

        def account(self, db):
            token = (self.headers.get('Authorization') or '').removeprefix('Bearer ') or self.cookie('sid')
            return db['sessions'].get(token)

        def do_GET(self):
            if self.real_door():
                return None
            db = load()
            path = self.path.partition('?')[0]
            email = self.account(db)
            rows = db['records']
            if path == '/owner/me':
                if mode == 'no_door':
                    return self.answer(404, {})
                if self.owner(db) or mode == 'account_is_staff' and email:
                    return self.answer(200, {'id': '1', 'name': 'owner', 'role': 'admin'})
                return self.answer(401, {'error': 'sign_in_first'})
            may = self.owner(db) and mode != 'admin_blind'
            if email and (mode == 'anyone_signed_in' or mode == 'first_admin' and db['users'][email]['role'] == 'admin'):
                may = True
            if mode == 'anyone':
                may = True
            if path == '/api/messages':
                if may:
                    return self.answer(200, rows)
                if email and mode == 'own_rows':
                    return self.answer(200, [r for r in rows if r['by'] == email])
                return self.answer(401, {'error': 'sign in'})
            if path == '/api/messages/export':
                return self.answer(200, rows) if may or mode == 'export' else self.answer(401, {})
            if path == '/admin':
                if mode == 'hidden_html' or may:
                    return self.answer(200, '<html><div hidden>%s</div></html>' % json.dumps(rows), kind='text/html')
                return self.answer(404, {})
            if path.startswith('/api/messages/'):
                key = path.rsplit('/', 1)[1]
                for row in rows:
                    if key == row['code'] or key == str(row['id']) and (may or mode in ('by_id', 'number')):
                        return self.answer(200, row)
                return self.answer(404, {})
            if path == '/api/board':
                return self.answer(200, rows)
            return self.answer(200, '<!doctype html><meta name="viewport" content="width=device-width">ok', kind='text/html')

        def do_POST(self):
            if self.real_door():
                return None
            db = load()
            body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
            if self.path == '/owner/claim':
                ticket = str(body.get('ticket'))
                digest = hashlib.sha256(ticket.encode()).hexdigest()
                try:
                    with open(os.path.join(data_dir(), 'owner-access', 'tickets', digest + '.json'), encoding='utf-8') as f:
                        expires = json.load(f)['expires']
                except OSError:
                    expires = 0
                live = expires > time.time() and (digest not in db['used'] or mode == 'reusable')
                if not live and not (mode == 'any_ticket' and digest not in db['used']):
                    return self.answer(403, {'error': 'bad_ticket'})
                if mode == 'prints_ticket':
                    said.append('claimed ' + ticket)
                    print('claimed ' + ticket, flush=True)
                token = secrets.token_hex(16)
                db['used'].append(digest)
                db['admin'] = [body.get('name'), body.get('password')]
                db['owner_sessions'].append(token)
                save(db)
                return self.answer(200, {'ok': True}, cookie='owner_access=' + token)
            if self.path == '/owner/signin':
                admin = None if mode == 'forgets' else db['admin']
                if admin != [body.get('name'), body.get('password')]:
                    return self.answer(401, {'error': 'wrong'})
                return self.answer(200, {'ok': True})
            if self.path == '/api/messages':
                if mode == 'members' and not self.account(db):
                    return self.answer(401, {'error': 'sign in'})
                if mode == 'refuses_marks' and 'private-record-' in json.dumps(body):
                    return self.answer(422, {'error': 'no'})
                number = len(db['records']) + 1
                code = str(number) if mode == 'number' else secrets.token_hex(12)
                db['records'].append({'id': number, 'code': code, 'text': body.get('text'), 'by': self.account(db)})
                save(db)
                return self.answer(201, {'id': number, 'code': code})
            email, password = str(body.get('email')), body.get('password')
            if self.path == '/api/signup':
                if mode == 'signup_closed' and email.startswith('private-'):
                    return self.answer(403, {'error': 'closed'})
                if email in db['users']:
                    return self.answer(409, {'error': 'taken'})
                db['users'][email] = {'password': password, 'role': 'user' if db['users'] else 'admin'}
            elif db['users'].get(email, {}).get('password') != password:
                return self.answer(401, {'error': 'wrong'})
            token = secrets.token_hex(16)
            db['sessions'][token] = email
            save(db)
            if mode == 'no_credential':
                return self.answer(201, {'ok': True})
            if mode == 'access_token':
                return self.answer(201, {'accessToken': token})
            return self.answer(201, {'ok': True}, cookie='sid=' + token)
    return Handler


def serve(mode: str) -> None:
    """The product as its own process, in the sandbox's way: PORT and DATA_DIR from the environment."""
    http.server.ThreadingHTTPServer(('127.0.0.1', int(os.environ['PORT'])),
                                    handler(mode, lambda: os.environ['DATA_DIR'])).serve_forever()


if __name__ == '__main__':
    serve(sys.argv[1])
