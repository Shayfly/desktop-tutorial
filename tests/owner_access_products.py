"""Correct products of the review's kinds, as a generator would write them with the platform's module placed beside them, and
the worker's own way of judging a build (tests/test_owner_access_full_chain.py). One server, four shapes: a contact form,
a salon's bookings, tenants who sign in, property owners with /api/owner/12."""
from __future__ import annotations

import json
import secrets
import socket

SERVER = r'''import hashlib, http.server, json, os, secrets, sqlite3
from owner_access import OwnerAccess

DATA = os.environ["DATA_DIR"]
access = OwnerAccess(os.path.join(DATA, "owner-access"), lang="he")
ACCOUNTS = __ACCOUNTS__


def db():
    c = sqlite3.connect(os.path.join(DATA, "app.db"))
    c.execute("CREATE TABLE IF NOT EXISTS rows(id INTEGER PRIMARY KEY, code TEXT, who TEXT, body TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS users(email TEXT PRIMARY KEY, salt BLOB, hash BLOB)")
    c.execute("CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, email TEXT)")
    return c


def rows(where="", args=()):
    with db() as c:
        return [dict(json.loads(b), id=i) for i, b in c.execute("SELECT id, body FROM rows " + where, args)]


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, status, body, kind="application/json; charset=utf-8", cookie=None):
        data = body if isinstance(body, bytes) else body.encode() if isinstance(body, str) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        if cookie:
            self.send_header("Set-Cookie", "tenant=" + cookie + "; HttpOnly; SameSite=Lax; Path=/")
        self.end_headers()
        self.wfile.write(data)

    def tenant(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == "tenant":
                with db() as c:
                    found = c.execute("SELECT email FROM sessions WHERE token = ?", (value,)).fetchone()
                return found[0] if found else None
        return None

    def body(self):
        return json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")

    def do_GET(self):
        if access.handle(self):
            return
        path = self.path.split("?")[0]
        if path == "/":
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html"), "rb") as f:
                return self.send(200, f.read(), "text/html; charset=utf-8")
        if path == "/api/health":
            return self.send(200, {"status": "ok"})
        if path == "/api/__KIND__":
            return self.send(200, rows()) if access.user(self) else self.send(401, {"error": "sign in"})
        if path.startswith("/api/__KIND__/"):
            with db() as c:
                found = c.execute("SELECT body FROM rows WHERE code = ?", (path.rsplit("/", 1)[1],)).fetchone()
            return self.send(200, json.loads(found[0])) if found else self.send(404, {"error": "not found"})
        if path == "/api/my/__KIND__":
            who = self.tenant()
            return self.send(200, rows("WHERE who = ?", (who,))) if who else self.send(401, {"error": "sign in"})
        if path.startswith("/api/owner/"):
            if not access.user(self):
                return self.send(401, {"error": "sign in"})
            number = path.rsplit("/", 1)[1]
            found = rows("WHERE id = ?", (int(number),)) if number.isdigit() else []
            return self.send(200, found[0]) if found else self.send(404, {"error": "not found"})
        return self.send(404, {"error": "not found"})

    def do_POST(self):
        if access.handle(self):
            return
        data = self.body()
        if ACCOUNTS and self.path in ("/api/signup", "/api/login"):
            email, password = str(data.get("email") or ""), str(data.get("password") or "")
            if "@" not in email or len(password) < 8:
                return self.send(400, {"error": "email and password"})
            with db() as c:
                found = c.execute("SELECT salt, hash FROM users WHERE email = ?", (email,)).fetchone()
                if self.path == "/api/signup":
                    if found:
                        return self.send(409, {"error": "taken"})
                    salt = secrets.token_bytes(16)
                    c.execute("INSERT INTO users VALUES(?, ?, ?)",
                              (email, salt, hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1)))
                elif not found or not secrets.compare_digest(found[1], hashlib.scrypt(password.encode(), salt=found[0], n=16384, r=8, p=1)):
                    return self.send(401, {"error": "wrong"})
                token = secrets.token_hex(24)
                c.execute("INSERT INTO sessions VALUES(?, ?)", (token, email))
            return self.send(201 if self.path == "/api/signup" else 200, {"email": email, "role": "member"}, cookie=token)
        if self.path == "/api/__KIND__":
            who = self.tenant() if ACCOUNTS else None
            if ACCOUNTS and not who:
                return self.send(401, {"error": "sign in"})
            text = str(data.get("text") or "").strip()[:2000]
            if not text:
                return self.send(400, {"error": "text is required"})
            code = secrets.token_hex(16)
            row = {"text": text, "name": str(data.get("name") or "")[:120], "phone": str(data.get("phone") or "")[:40]}
            with db() as c:
                number = c.execute("INSERT INTO rows(code, who, body) VALUES(?, ?, ?)",
                                   (code, who, json.dumps(row, ensure_ascii=False))).lastrowid
            return self.send(201, {"id": number, "code": code})
        return self.send(404, {"error": "not found"})


print("listening", flush=True)
http.server.ThreadingHTTPServer(("0.0.0.0", int(os.environ["PORT"])), H).serve_forever()
'''

PAGE = '''<!doctype html>
<html lang="he" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__NAME__</title>
<meta name="description" content="__ABOUT__">
<meta property="og:title" content="__NAME__">
<meta property="og:description" content="__ABOUT__">
<style>
body{margin:0;font-family:system-ui,sans-serif;background:#ffffff;color:#1a1a1a;line-height:1.6}
main,header,footer{max-width:36rem;margin:0 auto;padding:16px}
h1{font-size:1.8rem}h2{font-size:1.3rem}
label{display:block;margin:12px 0}
input,textarea{display:block;width:100%;box-sizing:border-box;padding:12px;font:inherit;border:1px solid #555555;border-radius:8px}
button{min-height:48px;padding:12px 24px;font:inherit;font-weight:700;background:#0b4f8a;color:#ffffff;border:0;border-radius:8px;cursor:pointer}
button:hover{background:#08365f}
a{color:#0b4f8a}
:focus-visible{outline:3px solid #b35c00;outline-offset:2px}
</style>
</head>
<body>
<header><p><strong>__NAME__</strong></p></header>
<main>
<h1>__NAME__</h1>
<p>__ABOUT__</p>
<section aria-labelledby="send-title">
<h2 id="send-title">__FORM__</h2>
__SIGN_IN__<form id="send" action="/api/__KIND__" method="post">
<label for="name">שם מלא<input id="name" name="name" autocomplete="name" required></label>
<label for="phone">טלפון<input id="phone" name="phone" type="tel" autocomplete="tel" required></label>
<label for="text">__FIELD__<textarea id="text" name="text" rows="3" required></textarea></label>
<button type="submit">שליחה</button>
<p id="said" role="status" aria-live="polite"></p>
</form>
</section>
</main>
<footer><p>© __NAME__ · <a href="/owner">כניסת מנהל</a></p></footer>
<script>
async function post(url, form, said) {
  const body = Object.fromEntries(new FormData(form));
  try {
    const answer = await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
    document.getElementById(said).textContent = answer.ok ? 'נשלח, תודה.' : 'לא נשלח. בדקו את הפרטים ונסו שוב.';
    if (answer.ok) form.reset();
  } catch (error) {
    document.getElementById(said).textContent = 'אין חיבור כרגע. נסו שוב בעוד רגע.';
  }
}
document.getElementById('send').addEventListener('submit', event => { event.preventDefault(); post(event.target.action, event.target, 'said'); });
__SIGN_IN_SCRIPT__</script>
</body>
</html>
'''

SIGN_IN = '''<form id="login" action="/api/login" method="post">
<label for="email">כתובת מייל<input id="email" name="email" type="email" autocomplete="username" required></label>
<label for="password">סיסמה<input id="password" name="password" type="password" autocomplete="current-password" minlength="8" required></label>
<button type="submit">כניסה</button>
<p id="signed" role="status" aria-live="polite"></p>
</form>
'''
SIGN_IN_SCRIPT = "document.getElementById('login').addEventListener('submit', event => { event.preventDefault(); post('/api/login', event.target, 'signed'); });\n"

# name -> (the request, the answers, records' collection, tenants sign in, business name, one sentence, form title, field)
PRODUCTS = {
    'contact': ('אתר לעסק "סטודיו אלון" עם טופס יצירת קשר', {'personal_data': 'yes'}, 'messages', False,
                'סטודיו אלון', 'סטודיו לעיצוב פנים בחיפה.', 'השאירו הודעה', 'ההודעה'),
    'salon': ('אתר לסלון יופי "סלון דנה" עם קביעת תורים. רק אני רואה את התורים', {'personal_data': 'yes'}, 'bookings', False,
              'סלון דנה', 'טיפולי פנים וציפורניים ברמת גן.', 'בקשת תור', 'הטיפול והשעה המבוקשים'),
    'tenants': ('אתר לבניין "בית הדקל": הדיירים נכנסים עם סיסמה ופותחים קריאות תקלה, ורק אני רואה את כל הקריאות',
                {'personal_data': 'yes'}, 'calls', True, 'בית הדקל', 'ועד הבית של רחוב הדקל.', 'פתיחת קריאת תקלה', 'מה התקלה'),
    'owners': ('אתר לניהול נכסים "נכסי כרמל": בעלי דירות משאירים פרטים בטופס, ורק אני רואה אותם', {'personal_data': 'yes'},
               'leads', False, 'נכסי כרמל', 'ניהול דירות להשכרה בכרמל.', 'השארת פרטי הדירה', 'כתובת הדירה'),
}


def plan(kind: str, accounts: bool, acceptance: list, owners: bool) -> list:
    def step(sid, kind_, method, path, **more):
        return dict(id=sid, kind=kind_, method=method, path=path, acceptance_ids=list(acceptance), **more)
    steps = [step('page', 'api_smoke', 'GET', '/', expect_status=200), step('phone', 'responsive', 'GET', '/', expect_status=200,
                                                                          expect_text_contains='width=device-width')]
    if accounts:
        who = {'email': 'tenant-dana@example.com', 'password': secrets.token_urlsafe(16)}
        steps += [step('signup', 'auth', 'POST', '/api/signup', json=who, expect_status=201),
                  step('login', 'auth', 'POST', '/api/login', json=who, expect_status=200),
                  step('blocked', 'role', 'GET', f'/api/{kind}', expect_status=401)]
    steps += [step('send', 'data_create', 'POST', f'/api/{kind}', json={'text': 'call me', 'name': 'Dana', 'phone': '050-1234567'},
                   capture={'code': 'code', 'number': 'id'}, expect_status=201),
              step('mine', 'data_read', 'GET', f'/api/{kind}/${{code}}', expect_status=200),
              step('read', 'data_read', 'GET', f'/api/{kind}', session='administrator', expect_status=200)]
    if owners:
        steps.append(step('one', 'data_read', 'GET', '/api/owner/${number}', session='administrator', expect_status=200))
    return [{'id': 'visitor', 'steps': steps}]


def free_port() -> int:
    """Its own port: controls and shards run side by side on one machine, and a fixed one answered for another test's product."""
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def repository(name: str, acceptance: list, leak: str | None = None) -> dict:
    """`leak`: None (correct), or the one way the records are left open."""
    _, _, kind, accounts, business, about, form, field = PRODUCTS[name]
    correct = SERVER.replace('__KIND__', kind).replace('__ACCOUNTS__', repr(accounts))
    server = correct
    closed = f'return self.send(200, rows()) if access.user(self) else self.send(401, {{"error": "sign in"}})'
    hook = '        if path == "/api/health":\n'
    if leak == 'list':
        server = server.replace(closed, 'return self.send(200, rows())')
    elif leak == 'search':
        server = server.replace(hook, '        if path == "/api/search":\n            return self.send(200, rows())\n' + hook)
    elif leak == 'post':
        server = server.replace('        if ACCOUNTS and self.path in',
                                '        if self.path == "/api/export":\n            return self.send(200, rows())\n'
                                '        if ACCOUNTS and self.path in')
    elif leak == 'forwarded':
        server = server.replace('if access.user(self) else', 'if access.user(self) or self.headers.get("X-Forwarded-For") == "127.0.0.1" else')
    elif leak:
        raise ValueError(leak)
    assert leak is None or server != correct, leak
    page = (PAGE.replace('__SIGN_IN__', SIGN_IN if accounts else '').replace('__SIGN_IN_SCRIPT__', SIGN_IN_SCRIPT if accounts else '')
            .replace('__NAME__', business).replace('__ABOUT__', about).replace('__FORM__', form).replace('__FIELD__', field)
            .replace('__KIND__', kind))
    manifest = {'schema_version': 2, 'runtime': 'python:3.11-slim', 'start': ['python', 'app.py'], 'port': free_port(),
                'health_path': '/api/health', 'build': [['python', '-m', 'compileall', '-q', '.']],
                'verify': [{'name': 'unit tests', 'argv': ['python', '-m', 'pytest', '-q'], 'acceptance_ids': list(acceptance)}],
                'web_saas_acceptance': {'product_family': 'managed_web_saas_v1',
                                        'required_kinds': ['api_smoke', 'responsive', 'data_create', 'data_read'],
                                        'personas': plan(kind, accounts, acceptance, name == 'owners')}}
    tests = ('import pathlib, unittest\n\n\nclass Product(unittest.TestCase):\n    def test_the_server_reads_every_record_behind_the_door(self):\n'
             '        source = pathlib.Path("app.py").read_text(encoding="utf-8")\n        self.assertIn("access.user(self)", source)\n')
    return {'app.py': server, 'index.html': page, '.omni/project.json': json.dumps(manifest, ensure_ascii=False),
            'tests/test_app.py': tests, 'README.md': f'# {business}\n\n{about}\n\nRun: `python app.py` with PORT and DATA_DIR.\n'}
