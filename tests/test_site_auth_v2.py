"""Work order 001 (Michael 2026-11-10), mapped to 148AI: hardened sign-in in built products, behind site_auth_v2.

1. IDENTITY (blocking): with the flag off, every instruction, prompt, probe, sandbox script and arm-brief derivation
   hashes to the digest recorded at baseline 2c1d6cb. Model output is not hashed -- it is not deterministic.
2. The hardened acceptance against a REAL stdlib app: a correct sign-in passes; each broken variant fails exactly on
   its defect (cookie without HttpOnly, no rotation, different errors, no 429 on the 6th login).
3. The source probe: plain hashes, credentials in logs and in URLs block; scrypt passes.
"""
import hashlib
import hmac
import json
from pathlib import Path
import os
import secrets
import subprocess
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASELINE_SHA = '2c1d6cb4cb0565df8f6fc0634218c1f98ea7fb49'
# #335 part 1 (2026-11-13): the only change vs 728eb139... is in `arms`: build_canon now records the opening hours
# of the arm briefs as `hours_day` facts. No prompt, instruction, probe or script changed (component diff checked).
# 2026-11-15 (rtl-time-ranges-bdi, declared in docs/identity/allowed-identity-changes.json, signed by Michael's
# instruction): the text_locale probe _time_ranges_isolated and its guidance sentence.
# 2026-11-15 21:07 (bdi-in-the-prompt, declared in docs/identity/allowed-identity-changes.json): the hidden wrap is
# removed from page_locale; the bdi rule and the visible-text test helper are in the prompt.
# 2026-11-20 (design-minimum-pro, declared in docs/identity/allowed-identity-changes.json, signed by the owner's
# instruction): the PRO gate's unit and LANDING_CONVERSION's professional-shape guidance.
# 2026-11-21 (testimonials-one-rule, declared in docs/identity/allowed-identity-changes.json, signed by the owner's
# instruction): skill.copy_quality's testimonial guidance and checklist say the same rule.
# #525: intentional role-guidance change, exact identity declaration prepared; independent signature still pending.
# 2026-11-26 (repair-converge, declared in docs/identity/allowed-identity-changes.json, prepared; the owner's signature
# is pending): the visual QA script reads the meta viewport and names the overflowing element; ACCESSIBILITY carries
# the platform's visually-hidden rule (omni_prod/offscreen.py).
# 2026-11-30 (repair-test-deadend, declared in docs/identity/allowed-identity-changes.json, signed under the owner's
# standing approval): GENERATION_CONSTRAINTS gains three test-writing rules; the repair-loop code around it changed.
# 2026-11-30 (library-for-all-business-sites-2026-11-30, declared in docs/identity/allowed-identity-changes.json, signed under
# the owner's standing approval): skill.visual_design's guidance (omni_prod/skills_runtime.py) first asks the model
# whether it builds an app or a business site, and gives the business site its own rules. The only text that moved.
# 2026-11-30 (hero-badges-rtl, declared in docs/identity/allowed-identity-changes.json, signed under the owner's standing
# approval): the landing skill's hero line, the locale rule's handle/email/URL sentence, the per-kind image plan and the
# badge table that goes to the generator.
# 2026-12-06 (path-keys-and-regression-evidence, declared in docs/identity/allowed-identity-changes.json, signed under the
# owner's standing approval): expect_json_contains resolves path-shaped keys (web_saas_acceptance) and the REPAIR_REGRESSION
# note carries evidence (autonomous_core).
# 2026-12-13 (float-overlap-visual-qa, declared in docs/identity/allowed-identity-changes.json, signed under the owner's
# standing approval): visual_qa gains the advisory rule float_overlap (the script shipped to the sandbox).
# 2026-12-14 (acceptance-no-foreign-redirect, declared in docs/identity/allowed-identity-changes.json, signed by Claude
# Code on the owner's explicit order of 2026-12-14): the acceptance client and the preview health probe refuse a redirect
# that leaves the origin they asked (web_saas_acceptance and preview_runtime; both files are in the gates' closure).
# 2026-12-17 (prompt-gate-contradiction-fixes; its identity entry is in the pull request, unsigned: the owner signs and adds it
# to docs/identity/allowed-identity-changes.json): the prompts of the generator, the repairer, the art director and the page developer state what their gates check,
# plan_floor keeps a date corrected to a placeholder, quality_gate names the file of a secret blocker, and a refused sandbox
# file is a repairable failure (ten files of the gates' closure).
# 2026-12-26 (games-bundle-preview-reads-the-whole-page, declared in docs/identity/allowed-identity-changes.json, prepared for
# the owner's signature): the preview check shipped to the sandbox (omni_prod/preview_smoke.py) reads a page, a script and a
# stylesheet whole, and checks every picture a page names. Was 8dbd7594.
# 2026-12-27 (contract-does-not-demand-what-was-withdrawn, declared in docs/identity/allowed-identity-changes.json, prepared for
# the owner's signature): a customer who took back the keeping of people's details is not held to a step that saves, changes or
# deletes a record (web_saas_acceptance.acceptance_scope). Was cf746976.
# 2026-12-27 (preview-looks-at-every-file-of-a-page, declared in docs/identity/allowed-identity-changes.json, prepared for the
# owner's signature): the preview check looks at every script and stylesheet a page names, not the first six. Was 95c2ba32.
# 2026-12-30 (header-covered-visual-qa, declared in docs/identity/allowed-identity-changes.json, prepared for the owner's
# signature): the visual QA script also finds content painted over a sticky or fixed top bar. Was 96a7ba82.
# 2027-01-01 (free-page-false-blocks; its identity entry is unsigned and not in the file: the owner signs and adds it): the free
# design route's swipe strips, claims reading and not-verified stop (ten files of the gates' closure and app.js). Was 904527e1.
BASELINE_DIGEST = '7ad01ca5f1495f3c097612c85d64ff93c62569d3a0e44e35606ae87180754c0e'


def _digest(flag: str) -> str:
    env = dict(os.environ, OMNI_SITE_AUTH_V2=flag)
    out = subprocess.run([sys.executable, '-m', 'omni_prod.pipeline_identity'], env=env, capture_output=True,
                         text=True, check=True)
    return out.stdout.strip()


class Identity(unittest.TestCase):
    def test_flag_off_is_the_baseline_byte_for_byte(self):
        got = _digest('0')
        if os.getenv('GITHUB_ACTIONS'):
            print(f'::notice title=site_auth_v2 identity::flag off digest {got} (baseline {BASELINE_SHA[:7]}: '
                  f'{BASELINE_DIGEST})')
        self.assertEqual(got, BASELINE_DIGEST, 'with site_auth_v2 off the pipeline must be the baseline')

    def test_flag_on_changes_the_pipeline(self):
        self.assertNotEqual(_digest('1'), BASELINE_DIGEST)

    def test_default_is_off(self):
        env = {k: v for k, v in os.environ.items() if k != 'OMNI_SITE_AUTH_V2'}
        out = subprocess.run([sys.executable, '-c', 'from omni_prod import feature_flags as f; print(f.SITE_AUTH_V2)'],
                             env=env, capture_output=True, text=True, check=True)
        self.assertEqual(out.stdout.strip(), 'False')

    def test_the_flag_is_read_in_one_place(self):
        hits = []
        for root, _, files in os.walk('omni_prod'):
            for f in files:
                if f.endswith('.py'):
                    p = os.path.join(root, f)
                    if 'OMNI_SITE_AUTH_V2' in open(p, encoding='utf-8').read():
                        hits.append(p)
        self.assertEqual(hits, [os.path.join('omni_prod', 'feature_flags.py')])


# ------------------------------------------------------------------ a real product with sign-in (stdlib only)
# The sign-in product of these tests hashes with the production strength (n=2**16, what the skill tells the generator to write)
# unless a test asks for less: 12 hashes cost 1.7 s of one test, and a test of the runner's checks (cookie flags, rate limit,
# forwarded address) says nothing about the strength. ONE test keeps the real cost: test_the_stored_password_string_carries_its_parameters.
FAST_SCRYPT_N = 2 ** 10


def make_app(*, httponly=True, rotate=True, uniform=True, rate_limit=True, trust_xff=True, server_logout=True,
             xff_leftmost=False, scrypt_n=2 ** 16):
    import ipaddress
    users, sessions, hits = {}, {}, {}
    trusted = [ipaddress.ip_network('127.0.0.1/32'), ipaddress.ip_network('::1/128')]

    def is_trusted(ip):
        try:
            return any(ipaddress.ip_address(ip) in net for net in trusted)
        except ValueError:
            return False

    def hash_password(pw):
        salt = os.urandom(16)
        h = hashlib.scrypt(pw.encode(), salt=salt, n=scrypt_n, r=8, p=1, dklen=64, maxmem=128 * 1024 * 1024)
        return f'scrypt${scrypt_n}$8$1${salt.hex()}${h.hex()}'

    def verify(pw, stored):
        # the parameters are read FROM the stored string, never from the code (Michael fix 5)
        algo, n, r, p, salt, h = stored.split('$')
        got = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p),
                             dklen=len(bytes.fromhex(h)), maxmem=128 * 1024 * 1024)
        return algo == 'scrypt' and hmac.compare_digest(got, bytes.fromhex(h))

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _json(self, status, body, cookie=None):
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            if cookie:
                self.send_header('Set-Cookie', cookie)
            if status == 429:
                self.send_header('Retry-After', '60')
            self.end_headers()
            self.wfile.write(data)

        def _body(self):
            n = int(self.headers.get('Content-Length') or 0)
            return json.loads(self.rfile.read(n) or b'{}')

        def _client(self):
            peer = self.client_address[0]
            if not trust_xff or not is_trusted(peer):            # deny by default: XFF only from a trusted peer
                return peer
            hops = [h.strip() for h in (self.headers.get('X-Forwarded-For') or '').split(',') if h.strip()]
            if xff_leftmost:                                     # the classic hole: the forgeable left-most entry
                return hops[0] if hops else peer
            for hop in reversed(hops):                           # right-most untrusted hop
                if not is_trusted(hop):
                    return hop
            return peer

        def _limited(self):
            if not rate_limit:
                return False
            ip = self._client()
            now = time.time()
            hits[ip] = [t for t in hits.get(ip, []) if now - t < 60] + [now]
            return len(hits[ip]) > 5

        def _session(self, user):
            token = secrets.token_urlsafe(32) if rotate or user not in [u for u, _ in sessions.values()] else \
                next(t for t, (u, _) in sessions.items() if u == user)
            sessions[token] = (user, time.time())
            flags = '; HttpOnly' if httponly else ''
            return f'__Host-sid={token}; Path=/; Secure{flags}; SameSite=Lax; Max-Age=2592000'

        def do_POST(self):
            body = self._body()
            if self.path == '/auth/signup':
                email = str(body.get('email', '')).lower()
                if email in users:
                    return self._json(409, {'error': 'exists'})
                users[email] = hash_password(str(body.get('password', '')))
                return self._json(201, {'ok': True}, self._session(email))
            if self.path == '/auth/login':
                if self._limited():
                    return self._json(429, {'error': 'יותר מדי ניסיונות'})
                email = str(body.get('email', '')).lower()
                rec = users.get(email)
                if rec is None:
                    return self._json(401, {'error': 'אימייל או סיסמה שגויים' if uniform else 'אין משתמש כזה'})
                if not verify(str(body.get('password', '')), rec):
                    return self._json(401, {'error': 'אימייל או סיסמה שגויים'})
                return self._json(200, {'ok': True}, self._session(email))
            if self.path == '/auth/logout':
                sid = self._sid()
                if server_logout:
                    sessions.pop(sid, None)
                self.send_response(204)
                self.send_header('Set-Cookie', '__Host-sid=; Path=/; Secure; HttpOnly; SameSite=Lax; Max-Age=0')
                self.end_headers()
                return
            self._json(404, {'error': 'not found'})

        def _sid(self):
            for part in (self.headers.get('Cookie') or '').split(';'):
                k, _, v = part.strip().partition('=')
                if k == '__Host-sid':
                    return v
            return None

        def do_GET(self):
            sid = None
            for part in (self.headers.get('Cookie') or '').split(';'):
                k, _, v = part.strip().partition('=')
                if k == '__Host-sid':
                    sid = v
            if self.path == '/auth/me':
                return self._json(200, {'user': sessions[sid][0]}) if sid in sessions else self._json(401, {})
            self._json(200, {'ok': True})

    server = ThreadingHTTPServer(('127.0.0.1', 0), H)
    server.users, server.verify = users, verify
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


PLAN = [{'id': 'visitor', 'steps': [
    {'id': 's1', 'kind': 'auth', 'acceptance_ids': ['A1'], 'method': 'POST', 'path': '/auth/signup',
     'json': {'email': 'dana@example.com', 'password': 'Correct-Horse-9'}, 'expect_status': 201},
    {'id': 's2', 'kind': 'auth', 'acceptance_ids': ['A1'], 'method': 'POST', 'path': '/auth/login',
     'json': {'email': 'dana@example.com', 'password': 'Correct-Horse-9'}, 'expect_status': 200},
    {'id': 's3', 'kind': 'auth', 'acceptance_ids': ['A1'], 'method': 'GET', 'path': '/auth/me', 'expect_status': 200},
]}]
CONTRACT = {'acceptance': [{'id': 'A1', 'text': 'sign-in'}]}


def hardening(**app_kwargs) -> dict:
    from omni_prod.web_saas_auth_hardening import HardenedAcceptanceRunner
    server = make_app(**{'scrypt_n': FAST_SCRYPT_N, **app_kwargs})
    try:
        runner = HardenedAcceptanceRunner(required_kinds=('auth',), build_contract=None)
        report = runner.verify({'preview_url': f'http://127.0.0.1:{server.server_port}'}, CONTRACT, PLAN)
    finally:
        server.shutdown()
    return {c.step_id: (c.passed, c.detail) for c in report.checks if c.kind == 'auth_hardening'} | \
        {'_status': report.status, '_summary': report.summary}


class HardenedAcceptance(unittest.TestCase):
    def test_a_correct_sign_in_passes_every_check(self):
        r = hardening()
        failed = {k: v for k, v in r.items() if not k.startswith('_') and not v[0]}
        self.assertEqual(failed, {})
        self.assertTrue({'auth_cookie_set', 'auth_cookie_flags', 'auth_token_rotation', 'auth_uniform_error',
                         'auth_rate_limit'} <= set(r))
        # (the rest of the floor -- data_create etc. -- is the base runner's business; this plan only signs in)
        self.assertNotIn('sign-in hardening failed', r['_summary'])

    def test_cookie_without_httponly_fails(self):
        r = hardening(httponly=False)
        self.assertFalse(r['auth_cookie_flags'][0])
        self.assertIn('httponly', r['auth_cookie_flags'][1])
        self.assertEqual(r['_status'], 'FAIL')
        self.assertIn('sign-in hardening failed', r['_summary'])

    def test_no_rotation_fails(self):
        r = hardening(rotate=False)
        self.assertFalse(r['auth_token_rotation'][0])

    def test_different_errors_for_unknown_email_fail(self):
        r = hardening(uniform=False)
        self.assertFalse(r['auth_uniform_error'][0])

    def test_logout_that_only_clears_the_cookie_fails(self):
        r = hardening(server_logout=False)
        self.assertFalse(r['auth_logout_server_side'][0])
        self.assertIn('401', r['auth_logout_server_side'][1])

    def test_counting_the_proxy_instead_of_the_client_fails(self):
        r = hardening(trust_xff=False)
        self.assertFalse(r['auth_rate_limit_per_client'][0])

    def test_trusting_the_left_most_forwarded_entry_fails(self):
        # Michael fix 1: a forged X-Forwarded-For: 1.2.3.x on every attempt must not escape the limit
        r = hardening(xff_leftmost=True)
        self.assertFalse(r['auth_rate_limit'][0])
        self.assertIn('right-most untrusted hop', r['auth_rate_limit'][1])

    def test_a_peer_that_is_not_a_trusted_proxy_cannot_choose_its_address(self):
        import types
        server = make_app(scrypt_n=FAST_SCRYPT_N)
        try:
            handler = server.RequestHandlerClass
            fake = types.SimpleNamespace(client_address=('203.0.113.9', 1), headers={'X-Forwarded-For': '1.2.3.4'})
            self.assertEqual(handler._client(fake), '203.0.113.9')          # deny by default
            fake = types.SimpleNamespace(client_address=('127.0.0.1', 1),
                                         headers={'X-Forwarded-For': '1.2.3.4, 198.51.100.7, 127.0.0.1'})
            self.assertEqual(handler._client(fake), '198.51.100.7')         # right-most untrusted
        finally:
            server.shutdown()

    def test_the_stored_password_string_carries_its_parameters(self):
        import re as _re
        app = make_app()
        try:
            from omni_prod.web_saas_auth_hardening import HardenedSessionTransport
            HardenedSessionTransport().request(method='POST', url=f'http://127.0.0.1:{app.server_port}/auth/signup',
                                               json_body={'email': 'x@example.com', 'password': 'Correct-Horse-9'})
            stored = app.users['x@example.com']
            self.assertRegex(stored, r'^scrypt\$65536\$8\$1\$[0-9a-f]{32}\$[0-9a-f]{128}$')
            self.assertTrue(app.verify('Correct-Horse-9', stored))
            # verification follows the string: an older, weaker record still verifies with ITS parameters
            salt = os.urandom(16)
            old = 'scrypt$16384$8$1$' + salt.hex() + '$' + hashlib.scrypt(b'pw', salt=salt, n=16384, r=8, p=1, dklen=32).hex()
            self.assertTrue(app.verify('pw', old))
            self.assertFalse(app.verify('wrong', old))
        finally:
            app.shutdown()
        from omni_prod.skills_runtime import SITE_AUTH
        self.assertIn('scrypt$65536$8$1$<salt hex>$<hash hex>', SITE_AUTH.guidance)
        self.assertTrue(_re.search(r'n=2\*\*16, r=8, p=1, dklen=64', SITE_AUTH.guidance))

    def test_the_hardened_runner_keeps_the_base_floor(self):
        """Michael fix 6: hardening adds checks, it never replaces the base runner's floor."""
        from omni_prod.web_saas_acceptance import WebSaaSAcceptanceRunner
        from omni_prod.web_saas_auth_hardening import HardenedAcceptanceRunner
        contract = {'prompt': 'מערכת תורים עם התחברות ללקוחות ולמנהלת, לקוחה מבטלת ומעדכנת תור', 'roles': ['user', 'admin'],
                    'infrastructure': []}
        server = make_app(scrypt_n=FAST_SCRYPT_N)
        try:
            url = {'preview_url': f'http://127.0.0.1:{server.server_port}'}
            base = WebSaaSAcceptanceRunner(build_contract=contract).verify(url, CONTRACT, PLAN)
            hard = HardenedAcceptanceRunner(build_contract=contract).verify(url, CONTRACT, PLAN)
        finally:
            server.shutdown()
        self.assertEqual(hard.missing_kinds, base.missing_kinds)
        self.assertTrue(base.missing_kinds)                 # this plan only signs in: the floor still asks for more
        self.assertEqual(hard.status, 'FAIL')
        self.assertTrue(set(c.step_id for c in base.checks) <= set(c.step_id for c in hard.checks))

    def test_secure_host_cookie_is_returned_on_loopback(self):
        """__Host-/Secure on http://127.0.0.1: browsers treat loopback as secure; the checker does the same, so a
        correct product does not fail on environment."""
        app = make_app(scrypt_n=FAST_SCRYPT_N)
        try:
            from omni_prod.web_saas_auth_hardening import HardenedSessionTransport
            t = HardenedSessionTransport()
            base = f'http://127.0.0.1:{app.server_port}'
            t.request(method='POST', url=base + '/auth/signup', json_body={'email': 'l@example.com', 'password': 'Pw-123456'})
            self.assertEqual(t.request(method='GET', url=base + '/auth/me').status, 200)
        finally:
            app.shutdown()

    def test_no_rate_limit_fails(self):
        r = hardening(rate_limit=False)
        self.assertFalse(r['auth_rate_limit'][0])
        self.assertIn('the 6th must answer 429', r['auth_rate_limit'][1])

    def test_a_plan_without_a_login_step_cannot_pass(self):
        from omni_prod.web_saas_auth_hardening import HardenedAcceptanceRunner
        server = make_app(scrypt_n=FAST_SCRYPT_N)
        try:
            plan = [{'id': 'v', 'steps': [PLAN[0]['steps'][0]]}]
            report = HardenedAcceptanceRunner(required_kinds=('auth',)).verify(
                {'preview_url': f'http://127.0.0.1:{server.server_port}'}, CONTRACT, plan)
        finally:
            server.shutdown()
        self.assertEqual(report.status, 'FAIL')
        self.assertIn('auth_login_found', report.summary)

    def test_hardening_runs_inside_the_shipped_runner_source(self):
        # the sandbox execs web_saas_acceptance.py + this module as ONE source with no omni_prod imports
        import types
        src = open('omni_prod/web_saas_acceptance.py', encoding='utf-8').read() + '\n\n' + \
            open('omni_prod/web_saas_auth_hardening.py', encoding='utf-8').read()
        mod = types.ModuleType('wsa')
        mod.__dict__['__name__'] = 'wsa'
        sys.modules['wsa'] = mod
        exec(compile(src, 'web_saas_acceptance.py', 'exec'), mod.__dict__)
        server = make_app(rate_limit=False, scrypt_n=FAST_SCRYPT_N)
        try:
            report = mod.HardenedAcceptanceRunner(required_kinds=('auth',)).verify(
                {'preview_url': f'http://127.0.0.1:{server.server_port}'}, CONTRACT, PLAN)
        finally:
            server.shutdown()
        self.assertEqual(report.status, 'FAIL')
        self.assertIn('auth_rate_limit', report.summary)

    def test_content_only_products_are_not_attacked(self):
        from omni_prod.web_saas_auth_hardening import HardenedAcceptanceRunner
        runner = HardenedAcceptanceRunner(build_contract={'prompt': 'Sign-in: NONE', 'roles': ['user']})
        self.assertIn('auth', runner.not_required_kinds)


class SourceProbe(unittest.TestCase):
    APP = ('from http.server import BaseHTTPRequestHandler\nimport hashlib, os\n'
           'ROUTES = ["/auth/login", "/auth/signup"]\n')

    def found(self, code):
        from omni_prod.skills_runtime import _auth_source_rules
        return [f.problem for f in _auth_source_rules({'app.py': self.APP + code}, {})]

    def test_scrypt_passes(self):
        self.assertEqual(self.found('h = hashlib.scrypt(password.encode(), salt=s, n=2**14, r=8, p=5)\n'), [])

    def test_plain_hash_blocks(self):
        self.assertTrue(any('memory-hard' in p for p in self.found('h = hashlib.sha256(password.encode()).hexdigest()\n')))

    def test_credentials_in_logs_and_urls_block(self):
        found = self.found('h = hashlib.scrypt(password.encode(), salt=s, n=2**14, r=8, p=5)\n'
                           'print("login", email, password)\nurl = "/reset?token=" + t\n')
        self.assertTrue(any('log' in p for p in found))
        self.assertTrue(any('URL' in p for p in found))

    def test_products_without_sign_in_are_not_judged(self):
        from omni_prod.skills_runtime import _auth_source_rules
        self.assertEqual(_auth_source_rules({'app.py': 'print("hello")'}, {}), [])


class FormCheckUnits(unittest.TestCase):
    def test_parse_and_applicability(self):
        from omni_prod.auth_form_check import has_sign_in, parse
        self.assertTrue(has_sign_in({'page.py': '<input type="password" name="pw">'}))
        self.assertFalse(has_sign_in({'page.py': '<input type="email">'}))
        self.assertEqual(parse('x\nOMNI_AUTH_FORM {"page": "/login", "findings": []}')['page'], '/login')
        self.assertIsNone(parse('nothing'))


if __name__ == '__main__':
    unittest.main()


class SourceIdentity(unittest.TestCase):
    """Michael 2026-11-10 fix 1: the RUNNER and GATE CODE, not only what the pipeline says. The whole import closure of
    the gates, as ASTs, equals the baseline after removing only declared flag additions.

    The baseline manifest is computed by the SAME interpreter from a worktree of 2c1d6cb (.github/workflows/
    identity.yml passes it in BASELINE_SOURCE_MANIFEST): an AST dump differs between Python versions, so a stored hash
    from another machine would compare interpreters, not code (first CI run: all 205 files "differed" on 3.12 vs 3.13).
    The mutation tests below compare the tool with itself on one interpreter."""

    @unittest.skipUnless(os.getenv('BASELINE_SOURCE_MANIFEST'), 'runs in the identity workflow against a baseline worktree')
    def test_the_gate_code_is_the_baseline_with_the_flag_off(self):
        from omni_prod.pipeline_identity import source_manifest
        base = json.load(open(os.environ['BASELINE_SOURCE_MANIFEST'], encoding='utf-8'))
        got = source_manifest()
        self.assertEqual(got['leaked_flag_only'], [], 'a flag-only name is used outside a flag block')
        # Michael 2026-11-13: an intended change passes only with one signed declaration matching it exactly
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'scripts'))
        import identity_declared as D
        change = D.diff(base, got)
        if any(change.values()):
            change['content'] = D.content_hashes(change)       # a source_only entry binds the bytes (F4, review of #570)
            base_digest = Path(os.environ['BASELINE_DIGEST_FILE']).read_text().strip()
            entry, why = D.match(D.load(), base_digest, _digest('0'), change)
            self.assertIsNotNone(entry, f'gate code differs from the anchor and no signed declaration matches: {why}')
            print(f"::notice title=source identity::declared change {entry['id']} (reviewer {entry['reviewer']})")
            return
        self.assertEqual(set(got['files']), set(base['files']), 'the gate import closure changed')
        self.assertEqual(set(got['data']), set(base['data']), 'the set of non-Python gate inputs changed')
        changed = sorted(p for p in got['files'] if got['files'][p] != base['files'][p])
        changed_data = sorted(p for p in got['data'] if got['data'][p] != base['data'][p])
        t = got['stripped_total']
        print(f"::notice title=source identity::{len(got['files'])} Python files (AST) + {len(got['data'])} data inputs "
              f"(bytes); changed vs {BASELINE_SHA[:7]} with the flag off: {len(changed)} + {len(changed_data)}")
        print(f"::{'warning' if t['needs_human_review'] else 'notice'} title=stripped for the flag::{t['names']} "
              f"flag-only names, {t['blocks']} blocks, {t['lines']} lines in {t['files']} files"
              + (' -- large: review the flag-only code by eye' if t['needs_human_review'] else ''))
        self.assertEqual(changed, [], 'gate code differs from the baseline with the flag off')
        self.assertEqual(changed_data, [], 'a non-Python gate input differs from the baseline')

    def test_the_closure_is_computed_not_listed(self):
        from omni_prod.pipeline_identity import closure
        files = closure()
        self.assertIn('omni_prod/web_saas_acceptance.py', files)
        self.assertIn('omni_prod/fact_canon.py', files)              # imported by the gates, not listed anywhere
        self.assertGreater(len(files), 20)

    # ---- the tool catches what it must (mutations of the identity check itself, one interpreter)
    @classmethod
    def setUpClass(cls):
        # Every test below recomputes the manifest of the whole closure (about 6 s each) with ONE file changed. `_imports` and
        # `named_files` are pure functions of (source text, path) while the repository files stay as they are (`stripped`
        # is already kept per text by the module itself), so they are kept per (text, path) for this class only: an
        # unchanged file is analysed once, a changed byte is a different key and is analysed again by the real function.
        from omni_prod import pipeline_identity as pi
        cls._real = {name: getattr(pi, name) for name in ('_imports', 'named_files')}
        for name, real in cls._real.items():
            seen: dict = {}

            def kept(source, path, _real=real, _seen=seen):
                key = (source, path)
                if key not in _seen:
                    _seen[key] = _real(source, path)
                return set(_seen[key])        # a copy: no caller can change what is kept
            setattr(pi, name, kept)
        cls.addClassCleanup(lambda: [setattr(pi, n, f) for n, f in cls._real.items()])
        cls.BASE = pi.source_manifest()

    def test_no_flag_only_name_leaks_today(self):
        self.assertEqual(self.BASE['leaked_flag_only'], [])

    def test_the_two_checks_cover_every_gate_input(self):
        """Michael fix 1: the union of the AST identity and the byte identity covers every input of the gates."""
        from omni_prod.pipeline_identity import ROOT, named_files
        covered = set(self.BASE['files']) | set(self.BASE['data'])
        uncovered = set()
        for p in self.BASE['files']:
            # every repo file named in a literal, ANY suffix (Michael fix 5), on the flag-stripped tree
            uncovered |= named_files((ROOT / p).read_text(encoding='utf-8'), p) - covered
        self.assertEqual(sorted(uncovered), [], 'a gate input is covered by neither identity check')
        self.assertIn('.env.example', self.BASE['data'])            # found only once the scan knew every suffix
        self.assertIn('omni_prod/assets/app.js', self.BASE['data'])
        self.assertIn('.github/workflows/gate-regression.yml', self.BASE['data'])

    def test_flag_only_modules_are_outside_the_flag_off_closure(self):
        # 2026-11-10: a file NAME inside a flag block pulled the flag-only module into the closure; it must not.
        for module in ('omni_prod/web_saas_auth_hardening.py', 'omni_prod/auth_form_check.py', 'omni_prod/feature_flags.py'):
            self.assertNotIn(module, self.BASE['files'])

    def test_stripping_is_reported_per_file(self):
        t = self.BASE['stripped_total']
        self.assertEqual(t['names'], 2)
        # Michael fix 3: 5 names / 120 lines total or 60 lines in ONE file asks for a human -- skills_runtime holds the
        # whole flag-only skill (~67 lines), so this change is flagged for review by eye, as it should be.
        self.assertEqual(t['heavy_files'], ['omni_prod/skills_runtime.py'])
        self.assertTrue(t['needs_human_review'])
        # S12 (2D games, 2026-11-27): the output rollout (feature_flags.output_rollout, OMNI_OUTPUT_GAME, off by default) is read in
        # two places of the pipeline, one line each: the router's refusal and the worker's engine choice
        self.assertEqual(set(self.BASE['stripped']), {'omni_prod/skills_runtime.py', 'omni_prod/behavior_acceptance.py',
                                                      'omni_prod/investor_app.py', 'omni_prod/probe_manifest.py',
                                                      'omni_prod/output_profile/__init__.py', 'omni_prod/worker_tasks.py',
                                                      'omni_prod/discovery.py',      # the approved prompt's Output type line, one line
                                                      # 2026-12-26 (E07): feature_flags.owner_or_all, off by default, read once in each
                                                      'omni_prod/business_kit/__init__.py', 'omni_prod/web_saas_tenant_isolation.py',
                                                      'omni_prod/planning/architect.py',   # 2026-12-24: OMNI_PLAN_DRIVEN, one import line
                                                      'omni_prod/app_design.py'})    # 2026-12-12: OMNI_WEBAPP_QUALITY, read once, in install()
        for one_line in ('omni_prod/output_profile/__init__.py', 'omni_prod/discovery.py', 'omni_prod/planning/architect.py'):
            self.assertEqual(self.BASE['stripped'][one_line], {'blocks': 1, 'lines': 1, 'names': 0}, one_line)
        # 2026-12-23: the worker reads a second flag of feature_flags, OMNI_PLAN_DRIVEN (plan_driven), one more import line
        self.assertEqual(self.BASE['stripped']['omni_prod/worker_tasks.py'], {'blocks': 2, 'lines': 2, 'names': 0})

    def test_a_large_flag_only_rewrite_asks_for_a_human(self):
        from omni_prod import pipeline_identity as pi
        saved = pi.REVIEW_LINES
        try:
            pi.REVIEW_LINES = 10
            self.assertTrue(pi.source_manifest()['stripped_total']['needs_human_review'])
        finally:
            pi.REVIEW_LINES = saved

    def test_any_suffix_named_in_a_literal_is_an_input(self):
        from omni_prod.pipeline_identity import named_files
        src = "A = 'omni_prod/agent_os/skills_taxonomy.json'\nB = '.env.example'\nC = 'https://x.y/z.json'\n"
        self.assertEqual(named_files(src, 'omni_prod/x.py'), {'omni_prod/agent_os/skills_taxonomy.json', '.env.example'})
        flag = "from .feature_flags import SITE_AUTH_V2\nif SITE_AUTH_V2:\n    A = '.env.example'\n"
        self.assertEqual(named_files(flag, 'omni_prod/x.py'), set())

    def test_a_data_input_change_is_caught(self):
        from omni_prod.pipeline_identity import ROOT, source_manifest
        got = source_manifest(read_bytes=lambda p: (ROOT / p).read_bytes() + (b'x' if p.endswith('app.js') else b''))
        self.assertNotEqual(got['data']['omni_prod/assets/app.js'], self.BASE['data']['omni_prod/assets/app.js'])

    def mutated(self, path, change):
        from omni_prod.pipeline_identity import ROOT, source_manifest

        def read(p):
            text = (ROOT / p).read_text(encoding='utf-8')
            return change(text) if p == path else text
        return source_manifest(read)

    def test_a_live_change_outside_a_flag_is_caught(self):
        got = self.mutated('omni_prod/web_saas_acceptance.py',
                           lambda t: t.replace("float(timeout_seconds)", "float(timeout_seconds) * 2", 1))
        self.assertNotEqual(got['files']['omni_prod/web_saas_acceptance.py'],
                            self.BASE['files']['omni_prod/web_saas_acceptance.py'])

    def test_a_change_inside_a_flag_block_is_not_counted(self):
        got = self.mutated('omni_prod/skills_runtime.py',
                           lambda t: t.replace("    WEB_SKILLS = WEB_SKILLS + (SITE_AUTH,)",
                                               "    WEB_SKILLS = WEB_SKILLS + (SITE_AUTH, SITE_AUTH)", 1))
        self.assertEqual(got['files']['omni_prod/skills_runtime.py'], self.BASE['files']['omni_prod/skills_runtime.py'])

    def test_comments_and_formatting_do_not_count(self):
        got = self.mutated('omni_prod/fact_canon.py', lambda t: t.replace('\n\n\ndef ', '\n\n\n# note\ndef ', 1))
        self.assertEqual(got['files']['omni_prod/fact_canon.py'], self.BASE['files']['omni_prod/fact_canon.py'])

    def test_a_flag_only_name_used_outside_a_flag_block_is_caught(self):
        got = self.mutated('omni_prod/skills_runtime.py',
                           lambda t: t.replace("def guidance_for(role: str) -> str:\n",
                                               "def guidance_for(role: str) -> str:\n    _ = SITE_AUTH\n", 1))
        self.assertIn('SITE_AUTH', got['leaked_flag_only'])

    def test_declaring_a_live_name_flag_only_does_not_hide_its_change(self):
        # hiding web_saas_acceptance's runner behind _FLAG_ONLY: its uses elsewhere expose it
        got = self.mutated('omni_prod/web_saas_acceptance.py',
                           lambda t: t + "\n_FLAG_ONLY = {'site_auth_v2': ('acceptance_scope',)}\n")
        self.assertIn('acceptance_scope', got['leaked_flag_only'])
