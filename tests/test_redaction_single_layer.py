"""C27: one redaction layer, and it knows Google keys (founder 2026-10-20).

C30: four separate redactors; omni_prod.secret_redaction (used by structured events, the acceptance pipeline and
training data) did not match AIza... keys, and no logging filter existed, so a Gemini key in a log line was printed.
"""
import io
import logging
import unittest

from omni_prod import secret_redaction
from omni_prod.secret_redaction import redact


def install_log_redaction():
    fn = getattr(secret_redaction, 'install_log_redaction', None)
    assert callable(fn), 'no install_log_redaction: there is no logging layer'
    fn()

GOOGLE = 'AIza' + 'SyD3m0x9Q7aB-cdEfGh_ijKLmnopQRstuv1'          # synthetic, the shape of a Google API key
SECRETS = {
    'google': f'request failed for key={GOOGLE[:4]}... full {GOOGLE} in url ?key={GOOGLE}',
    'github': 'push with ghp_' + 'a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8',
    'github_pat': 'token github_pat_' + '11ABCDEFG0abcdefghijklmnopqrstuvwxyz',
    'replicate': 'auth r8_' + 'AbCdEfGhIjKlMnOpQrStUvWxYz012345',
    'anthropic': 'x-api-key: sk-ant-api03-' + 'abcdefghijklmnopqrstuvwx',
    'redis_url': 'connect rediss://default:' + 'S3cretPassw0rd' + '@eu1.upstash.io:6379',
}
SECRETS.update({
    'stripe_live': 'charge failed sk_live_' + '51habcdefghijklmnopqrstuvwxyz',                  # invented, the Stripe shape
    'stripe_restricted': 'using rk_live_' + '51habcdefghijklmnopqrstuvwxyz' + ' for refunds',
    'slack_bot': 'post with xoxb-' + '123456789012-1234567890123-abcdefghijklmnopqrstuvwx',   # invented, the Slack shape
    'slack_user': 'oauth xoxp-' + '123456789012-1234567890123-abcdefghijklmnopqrstuvwx',
    'slack_other': 'xox' + 'a-2-123456789012-abcdefghijkl xox' + 'r-123456789012-abcdefghijkl xox' + 's-123456789012-abcdefghijkl',
    'stripe_test': 'sandbox sk_test_' + '51habcdefghijklmnopqrstuvwxyz',
    'stripe_restricted_test': 'rk_test_' + '51habcdefghijklmnopqrstuvwxyz',
    'stripe_webhook': 'whsec_' + 'abcdefghijklmnopqrstuvwxyz012345',
    'slack_config': 'xoxe-1-' + 'abcdefghijklmnopqrstuvwxyz0123',
    'slack_app': 'xapp-' + '1-A0123456789-' + '1234567890123-abcdefghijklmnopqrstuvwx',
})
LEAKS = {'google': GOOGLE, 'github': 'a1B2c3D4e5F6g7H8i9J0', 'github_pat': 'abcdefghijklmnopqrstuvwxyz',
         'replicate': 'AbCdEfGhIjKlMnOpQrSt', 'anthropic': 'abcdefghijklmnopqrstuvwx', 'redis_url': 'S3cretPassw0rd'}

LEAKS.update({'stripe_live': '51habcdefghijklmnopqrstuvwxyz', 'stripe_restricted': '51habcdefghijklmnopqrstuvwxyz',
              'slack_bot': '1234567890123-abcdefghijklmnopqrstuvwx', 'slack_user': '1234567890123-abcdefghijklmnopqrstuvwx',
              'slack_other': 'abcdefghijkl', 'stripe_test': '51habcdefghijklmnopqrstuvwxyz',
              'stripe_restricted_test': '51habcdefghijklmnopqrstuvwxyz', 'stripe_webhook': 'abcdefghijklmnopqrstuvwxyz012345',
              'slack_config': 'abcdefghijklmnopqrstuvwxyz0123', 'slack_app': '1234567890123-abcdefghijklmnopqrstuvwx'})


class TheLayerKnowsTheProviders(unittest.TestCase):
    def test_every_provider_secret_shape_is_removed(self):
        for name, text in SECRETS.items():
            self.assertNotIn(LEAKS[name], redact(text), name)

    def test_what_is_not_a_secret_survives(self):
        sha = 'f6152ea8c1d2e3f4a5b6c7d8e9f0a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8'
        text = f'deploy {sha} build bld_4f3b3514edd34776b096bf20fd66cc58 https://example.com/a?b=1'
        self.assertEqual(redact(text), text)


class StripeAndSlackShapes(unittest.TestCase):
    FAKE = 'sk_live_' + 'FAKEfakeFAKEfake0123456789'
    FAKE_SLACK = 'xox' + 'b-123456789012-1234567890123-FAKEfakeFAKEfake01234567'      # built, never a literal
    # text that only looks like a key: the log filter keeps it, and so does the publish gate
    NOT_KEYS = ['task_live_value = 3', 'sk_live_short', 'pk_live_51habcdefghijklmnopqrstuvwxyz', 'the sk_live_ prefix of a Stripe key',
                'xoxo-hugs-and-kisses-forever-friends', 'xoxb-short', 'box-123456789012-1234567890123',
                'xoxz-123456789012-1234567890123-abcdefghijklmnop', 'whsec_short']
    # words that END in a key prefix: the log filter has no left boundary and may redact them (an over-redacted log line
    # does no harm), but the publish gate (scan_text) has one and must not block a site over them
    WORDS = [w + '_abcdefghijklmnopqrstuvwxyz' for w in ('de' + 'sk_test', 'ri' + 'sk_live', 'mar' + 'k_live')]   # built, never a literal
    # what a log can put in front of or behind a key; every one of them kept a key visible when a word boundary was used
    AROUND = {'json_newline': 'boom\\n{k}', 'json_tab': 'a\\t{k}', 'json_formfeed': 'a\\f{k}', 'ansi': '\x1b[32m{k}\x1b[0m',
              'ansi_two_codes': '\x1b[0;32m{k}', 'ansi_24bit': '\x1b[38;2;255;0;0m{k}', 'ansi_erase_line': '\x1b[K{k}',
              'ansi_repr': '\\x1b[32m{k}', 'ansi_octal': '\\033[32m{k}', 'ansi_json': '\\u001b[32m{k}',
              'json_lt': '\\u003c{k}', 'json_quote': '\\u0022{k}\\u0022', 'percent20': 'q=Bearer%20{k}',
              'percent2520': 'q=Bearer%2520{k}', 'after_underscore': 'KEY_{k}', 'before_underscore': '{k}_old',
              'before_accent': '{k}\u00e9', 'quoted': '"{k}"'}
    # a template a customer may publish in a .env.example: the site gate must not block it
    TEMPLATES = ['SLACK_BOT_TOKEN=xoxb-your-bot-token', 'xoxp-xxxxxxxxxxxx', 'paste your xoxb-token-from-the-app page',
                 'STRIPE_SECRET=sk_test_' + 'X' * 24, 'def sk_test_paymentintentflow(): pass',
                 'WEBHOOK=whsec_' + 'x' * 28, 'xoxb-' + '0' * 12 + '-' + '0' * 13 + '-' + 'a' * 24]

    def test_each_shape_becomes_the_marker(self):
        for name in ('stripe_live', 'stripe_restricted', 'slack_bot', 'slack_user', 'stripe_test', 'stripe_restricted_test',
                     'stripe_webhook', 'slack_config', 'slack_app'):
            self.assertIn('[REDACTED]', redact(SECRETS[name]), name)

    def test_a_key_is_removed_wherever_the_log_puts_it(self):
        from omni_prod.evidence_export import redact as export_redact
        for kind, fake in (('stripe', self.FAKE), ('slack', self.FAKE_SLACK)):       # each kind alone: one boundary on Slack only must fail
            for where, shape in self.AROUND.items():
                text = shape.format(k=fake)
                self.assertNotIn(fake, redact(text), (kind, where))
                self.assertNotIn(fake, export_redact(text), (kind, where))

    def test_text_that_only_looks_similar_is_untouched(self):
        from omni_prod.evidence_export import redact as export_redact
        for text in self.NOT_KEYS:
            self.assertEqual(redact(text), text, text)
            if len(text) < 48:                                    # the export has its own rule for 48+ characters of anything
                self.assertEqual(export_redact(text), text, text)

    def test_the_tree_scan_finds_a_key_and_lets_a_template_through(self):
        from omni_prod import secret_scan
        for name in ('stripe_live', 'stripe_test', 'stripe_restricted_test', 'stripe_webhook', 'slack_bot', 'slack_user',
                     'slack_config', 'slack_app'):
            self.assertTrue(secret_scan.scan_text(SECRETS[name], path='a.py'), name)
        for text in self.NOT_KEYS + self.WORDS + self.TEMPLATES:
            self.assertEqual(secret_scan.scan_text(text, path='a.py'), [], text)

    def test_a_template_does_not_hide_a_real_key_on_the_same_line(self):
        from omni_prod import secret_scan
        template = 'sk_test_' + 'X' * 24
        real = SECRETS['stripe_live']
        slack_template, slack_real = 'xoxp-xxxxxxxxxxxx', SECRETS['slack_bot']
        for line in (f'var a = "{template}", b = "{real}";', f'var a = "{real}", b = "{template}";',
                     f'{slack_template} then {slack_real}'):
            self.assertTrue(secret_scan.scan_text(line, path='a.js'), line)
        self.assertEqual(secret_scan.scan_text(f'a = "{template}", b = "{template}"', path='a.js'), [])

    def test_every_strict_scan_match_is_also_redacted(self):
        from omni_prod import secret_scan
        for name, text in SECRETS.items():
            if secret_scan.scan_text(text, path='a.py'):
                self.assertNotEqual(redact(text), text, name)

    def test_the_copies_equal_the_source_pattern_and_flags(self):
        from omni_prod import evidence_export as ex, secret_scan
        for source, copy in ((secret_redaction.STRIPE_KEY, ex._STRIPE_KEY), (secret_redaction.SLACK_TOKEN, ex._SLACK_TOKEN)):
            self.assertEqual((copy.pattern, copy.flags), (source.pattern, source.flags))
        scan = dict(secret_scan._PATTERNS)
        for kind in ('stripe_key', 'slack_token'):
            self.assertEqual(scan[kind].flags, secret_redaction.STRIPE_KEY.flags, kind)      # no re.I: sk_LIVE_ is not a key


class QuotedNamesAndTheKeyFamily(unittest.TestCase):
    VALUE = 'Made' + 'Up7value' + 'q2Rk9'                          # built, never a literal
    SHAPES = ['{"password": "%s"}', '{"db.password":"%s","port":5432}', "{'client_secret': '%s'}", '{"access_token" : "%s"}',
              'body={\\"api_key\\": \\"%s\\"}', '{"password": "%s', 'OMNI_SECRET_KEY=%s', 'signing-key: %s', 'RSA_PRIVATE_KEY=%s next',
              '{"SECRET_KEY": "%s"}', '{"password": "two words %s"}', '{"password": "a\\"b %s"}',
              '{"passwd": "%s"}', 'PASSWD=%s', '{"authorization": "Bearer %s"}', "{'cookie': 'sid=%s'}", 'VENICE_API_KEY2=%s',
              '{"API_KEY2": "%s"}', 'SECRET_KEY_BASE=%s', 'MASTER_KEY="ab cd %s"', 'PASSWD="it\'s %s"', '{"password": "the password is %s"}'] + [
              name + '_KEY=%s' for name in ('SECRET', 'PRIVATE', 'SIGNING', 'ENCRYPTION', 'SESSION', 'SERVICE', 'MASTER', 'AUTH',
                                            'SERVICE_ROLE', 'ADMIN', 'ANON', 'REVIEW')]
    # ordinary log and evidence lines: not one character may change
    ORDINARY = ['{"tokens": 1234, "max_tokens": 8000, "token": null, "password": true}', '{"token_count": "12", "passwords": "none"}',
                'primary_key=customer_id cache_key=abc idempotency_key: build-1', '{"key": "value", "keyboard": "he", "status": "ok"}',
                'input_tokens=512 output_tokens=77', 'the secret key is read from the environment', '{"password": ""}',
                'BUILD_DONE build=bld_4f3b3514edd34776 rounds=3 cost_usd=0.41', '{"has_password": false, "id": "prj_1"}',
                '10:20:30 GET /api/v28/projects/prj_1/export 200 in 41 ms', 'KeyError: "monkey"',
                'OMNI_S3_SECRET_KEY: ok', 'SESSION_KEY=missing', 'GATE_WARN gate=G6 secrets_private_key:PRIVATE_KEY_IN_SOURCE@index.html',
                "t(showing ? 'hidePassword' : 'showPassword')", '{"forgot_password": "Forgot your password?"}',
                "AssertionError: {'password': 'Password must be at least 8 characters'} != {'password': 'Choose a longer password'}"]

    def test_the_value_is_removed_and_the_rest_stays(self):
        for shape in self.SHAPES:
            out = redact(shape % self.VALUE)
            self.assertNotIn(self.VALUE, out, shape)
            self.assertIn('[REDACTED]', out, shape)
        self.assertEqual(redact('{"db.password":"%s","port":5432}' % self.VALUE), '{"db.password":"[REDACTED]","port":5432}')

    def test_json_stays_json(self):
        """At every depth, whatever the value holds: a quote first, inside or last, and backslashes."""
        import json
        for value in (self.VALUE, self.VALUE + '"' + self.VALUE, '"' + self.VALUE, self.VALUE + '"', self.VALUE + '\\', '\\"' + self.VALUE,
                      "it's " + self.VALUE, self.VALUE + '\n' + self.VALUE):
            text = json.dumps({'a': 1, 'password': value, 'n': 2, 'z': 'kept'})
            for depth in range(4):
                out = redact(text)
                self.assertNotIn(self.VALUE, out, (depth, value))
                for _ in range(depth):
                    out = json.loads(out)
                self.assertEqual(json.loads(out), {'a': 1, 'password': '[REDACTED]', 'n': 2, 'z': 'kept'}, (depth, value))
                text = json.dumps(text)

    def test_a_name_inside_a_json_string_keeps_the_json(self):
        import json
        line = json.dumps({'msg': 'SIGNING_KEY=' + self.VALUE, 'n': 2})
        self.assertEqual(json.loads(redact(line)), {'msg': 'SIGNING_KEY=[REDACTED]', 'n': 2})

    def test_a_name_at_the_end_of_a_json_string_keeps_the_json(self):
        import json
        for msg in ('"token":', "SESSION_KEY':", 'MASTER_KEY=', "bad SESSION_KEY='" + self.VALUE, 'MASTER_KEY="' + self.VALUE + '"'):
            line = json.dumps({'msg': msg, 'n': '= long enough to be a value', 'z': 'kept'})
            out = redact(line)
            self.assertNotIn(self.VALUE, out)
            self.assertEqual((json.loads(out)['n'], json.loads(out)['z']), ('= long enough to be a value', 'kept'), msg)

    def test_every_way_a_named_value_is_written(self):
        """Container x name x value x nesting: the value never stays, whole JSON stays JSON, a second pass changes nothing."""
        import json
        v = self.VALUE
        values = (v, "it's " + v, 'a"b ' + v, v + '"', v + "'", "'" + v, 'ab\\' + v, v + '\\', 'a\\"b' + v, "a\\'b" + v, '{' + v,
                  json.dumps({'kty': 'oct', 'k': v, 'alg': 'x'}), json.dumps(['old', v]), 'prefs={"a":"1","b":"2"}; sid=' + v,
                  "ab'}" + v, "p://u:ab'," + v + '@h/d')
        texts = {'json': lambda n, x: json.dumps({'a': 1, n: x, 'z': 'kept'}), 'repr': lambda n, x: str({'a': 1, n: x, 'z': 'kept'}),
                 'error': lambda n, x: repr(ValueError(str({n: x}))), 'shell': lambda n, x: f'export {n}={x!r}',
                 'double': lambda n, x: n + '="' + x.replace('\\', '\\\\').replace('"', '\\"') + '" next'}
        nest = {'none': str, 'json': lambda x: json.dumps({'msg': x, 'n': 'x'}), 'repr': repr, 'repr in json': lambda x: json.dumps([repr(x)]),
                'json in json': lambda x: json.dumps({'m': json.dumps({'msg': x, 'n': 'x'}), 'q': 3}), 'cut': lambda x: json.dumps({'t': x[:-3], 'n': 1})}
        for value in values:
            for text, write in texts.items():
                for name in (('SECRET_KEY', 'PASSWD') if text in ('shell', 'double') else ('db.password', 'SECRET_KEY', 'Authorization')):
                    for how, wrap in nest.items():
                        line = wrap(write(name, value))
                        out = redact(line)
                        self.assertNotIn(v, out, (value, text, how))
                        self.assertEqual(redact(out), out, (value, text, how))
                        # four encodings, or a cut right after a backslash: removed, but not whole JSON
                        broken = (text, how) == ('error', 'repr in json') or how == 'cut' and out.endswith('\\", "n": 1}')
                        if how not in ('none', 'repr') and not broken:
                            json.loads(out)

    def test_a_second_value_on_the_line(self):
        import json
        first = 'SERVICE_KEY="C:\\\\keys\\\\"'
        for between in (' ', ' && export ', '; ', ' -e ', '\n', '\nexport '):
            line = first + between + f'PASSWD="{self.VALUE}"'
            for text in (line, repr(line), json.dumps(line)):
                self.assertNotIn(self.VALUE, redact(text), text)
        for line in ("{'SERVICE_KEY': 'C:\\\\keys\\\\', 'password': \"it's %s\"}", '{service_key: "C:\\\\k\\\\", passwd: "%s"}'):
            for text in (line % self.VALUE, repr(line % self.VALUE)):
                self.assertNotIn(self.VALUE, redact(text), text)

    def test_a_cut_assignment_at_the_end_keeps_the_json(self):
        import json
        self.assertEqual(json.loads(redact(json.dumps("bad SESSION_KEY='" + self.VALUE))), "bad SESSION_KEY='[REDACTED]")

    def test_a_cut_value_in_a_list_keeps_the_next_item(self):
        import json
        out = redact(json.dumps([json.dumps({'password': self.VALUE})[:-4], 'kept']))
        self.assertEqual(json.loads(out), ['{"password": "[REDACTED]', 'kept'])

    def test_what_a_form_says_stays(self):
        for text in ('Password must be between 8 and 64 characters', 'Password must be 8-64 characters', "Passwords don't match",
                     "Password can't be empty", 'Your token has expired', 'This password is too common',
                     'Password must contain at least 1 number and 1 symbol'):
            line = '{"password": "%s"}' % text
            self.assertEqual(redact(line), line)

    def test_a_value_is_not_taken_for_a_message(self):
        """Only a sentence a form says about the field stays: not a passphrase, not `the password is ...`."""
        for value in ('tulip mango river stone key 42', 'secret-tulip-mango-river-stone-42', 'the password is ' + 'QwRtYpSd' + 'FgHjKl',
                      'my secret pin is 48 21 07', 'password must be 482 107', 'enter token 482-107', 'the key is empty tulip mango river', 'password must be a1b2c3', 'password must be ' + 'qwrtypsd' * 2,
                      'you must be tulip mango river', 'key ' + 'tulip mango river stone ' * 3 + 'x'):
            for name in ('password', 'client_secret'):
                self.assertEqual(redact('{"%s": "%s"}' % (name, value)), '{"%s": "[REDACTED]"}' % name, value)

    def test_a_url_under_a_key_name_is_removed_whole(self):
        self.assertEqual(redact('MASTER_KEY=postgres://app:Ab1,' + self.VALUE + '@h/db next'), 'MASTER_KEY=[REDACTED] next')

    def test_eight_characters_is_a_value(self):
        self.assertEqual((redact('MASTER_KEY=' + 'a1' * 4), redact('MASTER_KEY=' + 'a' * 7)), ('MASTER_KEY=[REDACTED]', 'MASTER_KEY=' + 'a' * 7))

    def test_an_ordinary_line_is_unchanged(self):
        for line in self.ORDINARY:
            self.assertEqual(redact(line), line)

    def test_twice_is_once(self):
        for shape in self.SHAPES:
            once = redact(shape % self.VALUE)
            self.assertEqual(redact(once), once, shape)

    def test_a_long_line_is_read_quickly(self):
        import time
        started = time.monotonic()
        for unit in ('a1b2c3', '\\', '"', '"a', '{"password":', 'secret_key', '{"password": "', '{"password": "a ', 'MASTER_KEY="\\'):
            redact(unit * (200_000 // len(unit)))
        self.assertLess(time.monotonic() - started, 10)


class EveryLoggerGoesThroughIt(unittest.TestCase):
    def setUp(self):
        self.factory = logging.getLogRecordFactory()
        self.addCleanup(logging.setLogRecordFactory, self.factory)

    def capture(self, name):
        buf = io.StringIO()
        handler = logging.StreamHandler(buf)
        log = logging.getLogger(name)
        log.addHandler(handler)
        log.setLevel(logging.INFO)
        log.propagate = False
        self.addCleanup(log.removeHandler, handler)
        return log, buf

    def test_a_key_passed_as_an_argument_to_any_logger_is_redacted(self):
        install_log_redaction()
        install_log_redaction()                                         # idempotent
        log, buf = self.capture('omni_prod.some.module.created.later')
        log.warning('model call failed for %s with %s', 'gemini', GOOGLE)
        log.info(SECRETS['redis_url'])
        out = buf.getvalue()
        self.assertNotIn(GOOGLE, out)
        self.assertNotIn('S3cretPassw0rd', out)
        self.assertIn('model call failed for gemini with [REDACTED]', out)

    def test_the_worker_and_the_api_install_it(self):
        import inspect
        from omni_prod import worker
        self.assertIn('install_log_redaction()', inspect.getsource(worker.main))
        src = open(secret_redaction.__file__.replace('secret_redaction.py', 'investor_app.py'), encoding='utf-8').read()
        self.assertIn('install_log_redaction()', src)

    def test_evidence_export_parity_with_the_layer(self):
        # evidence_export runs as a single file (no package import), so it keeps its own redactor: it must remove every
        # secret shape the layer removes.
        from omni_prod.evidence_export import redact as export_redact
        for name, text in SECRETS.items():
            self.assertNotIn(LEAKS[name], export_redact(text), name)
            self.assertNotIn(LEAKS[name], redact(text), name)


if __name__ == '__main__':
    unittest.main()
