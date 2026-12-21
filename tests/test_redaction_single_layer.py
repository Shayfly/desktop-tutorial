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
    'slack_app': 'xapp-1-A0123456789-' + '1234567890123-abcdefghijklmnopqrstuvwx',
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
    NOT_KEYS = ['task_live_value = 3', 'risk_live_abcdefghijklmnopqrstuvwxyz', 'sk_live_short', 'desk_test_abcdefghijklmnopqrstuvwxyz',
                'mark_live_abcdefghijklmnopqrstuvwxyz', 'pk_live_51habcdefghijklmnopqrstuvwxyz', 'the sk_live_ prefix of a Stripe key',
                'xoxo-hugs-and-kisses-forever-friends', 'xoxb-short', 'box-123456789012-1234567890123',
                'xoxz-123456789012-1234567890123-abcdefghijklmnop', 'whsec_short']
    # the text around a key that `\b` did not treat as a boundary (a word character on both sides)
    AROUND = {'json_newline': 'boom\\n{k}', 'json_tab': 'a\\t{k}', 'ansi': '\x1b[32m{k}\x1b[0m', 'ansi_two_codes': '\x1b[0;32m{k}',
              'ansi_json': '\\u001b[32m{k}', 'percent20': 'q=Bearer%20{k}', 'after_underscore': 'KEY_{k}', 'before_underscore': '{k}_old',
              'before_accent': '{k}\u00e9', 'quoted': '"{k}"'}
    # a template a customer may publish in a .env.example: the site gate must not block it
    TEMPLATES = ['SLACK_BOT_TOKEN=xoxb-your-bot-token', 'xoxp-xxxxxxxxxxxx', 'paste your xoxb-token-from-the-app page',
                 'STRIPE_SECRET=sk_test_' + 'X' * 24, 'def sk_test_paymentintentflow(): pass',
                 'WEBHOOK=whsec_' + 'x' * 28, 'xoxb-' + '0' * 12 + '-' + '0' * 13 + '-' + 'a' * 24]

    def test_each_shape_becomes_the_marker(self):
        for name in ('stripe_live', 'stripe_restricted', 'slack_bot', 'slack_user', 'stripe_test', 'stripe_restricted_test',
                     'stripe_webhook', 'slack_config', 'slack_app'):
            self.assertIn('[REDACTED]', redact(SECRETS[name]), name)

    def test_a_key_is_removed_wherever_a_word_boundary_does_not_see_it(self):
        from omni_prod.evidence_export import redact as export_redact
        for where, shape in self.AROUND.items():
            text = shape.format(k=self.FAKE)
            self.assertNotIn(self.FAKE, redact(text), where)
            self.assertNotIn(self.FAKE, export_redact(text), where)

    def test_text_that_only_looks_similar_is_untouched(self):
        from omni_prod.evidence_export import redact as export_redact
        for text in self.NOT_KEYS:
            self.assertEqual(redact(text), text, text)
        self.assertEqual(export_redact('desk_test_abcdefghijklmnopqrstuvwxyz'), 'desk_test_abcdefghijklmnopqrstuvwxyz')

    def test_the_tree_scan_finds_a_key_and_lets_a_template_through(self):
        from omni_prod import secret_scan
        for name in ('stripe_live', 'stripe_test', 'stripe_restricted_test', 'stripe_webhook', 'slack_bot', 'slack_user',
                     'slack_config', 'slack_app'):
            self.assertTrue(secret_scan.scan_text(SECRETS[name], path='a.py'), name)
        for text in self.NOT_KEYS + self.TEMPLATES:
            self.assertEqual(secret_scan.scan_text(text, path='a.py'), [], text)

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
