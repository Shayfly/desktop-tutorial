"""Law 8: scripts/changed_files_sane.py reads every ADDED line of every changed file for credentials and, in the evidence
folders, for personal data. The real path: a real git repository, the real script as the `light` job runs it.
Every credential here is put together at run time, so this file holds none (the scan reads it too)."""
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / 'scripts' / 'changed_files_sane.py'
sys.path.insert(0, str(SCRIPT.parent))
import changed_files_sane as C  # noqa: E402

BODY = 'q7Rk2Zp9' + 'Lm4Xw8Tn3Vb6Yc1Hd5Gf0Js'
URL = 'postgresql://app:' + BODY[:14] + '@db.shop.co.il/main'
# one line for every pattern of omni_prod/secret_redaction.py: a pattern added there without a line here fails below
SECRETS = {
    '_BEARER': 'Authorization: Bearer ' + BODY,
    '_NAMED': 'password: ' + BODY,
    '_KEY_NAME': 'OMNI_SECRET_KEY=' + BODY,
    '_PGURL': URL,
    '_URL_CREDENTIALS': 'rediss://:' + BODY + '@cache.shop.co.il:6379',
    '_GENERIC_KEY': 'sk' + '-proj-' + BODY,
    '_GOOGLE_KEY': 'AI' + 'za' + BODY + 'k3Pq',
    '_PROVIDER_TOKEN': 'gh' + 'p_' + BODY,
    'STRIPE_KEY': 'sk' + '_live_' + BODY,
    'SLACK_TOKEN': 'xo' + 'xb-1234-' + BODY,
    '_PEM': '-----BEGIN ' + 'PRIVATE KEY-----\n' + BODY * 3 + '\n-----END ' + 'PRIVATE KEY-----',
    '_JWT': 'ey' + 'J' + BODY + '.' + BODY + '.' + BODY,
    '_AWS_KEY': 'AK' + 'IA' + 'Q7RK2ZP9LM4XW8TN',
    '_COOKIE': 'Set-Cookie: session=' + BODY,
    '_AUTH_OTHER': 'Authorization: Basic ' + BODY,
}


class Repository(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.git('init', '-q')
        self.commit({'README.md': 'hello\n'})

    def git(self, *args):
        return subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t.test', '-c', 'commit.gpgsign=false', *args],
                              cwd=self.root, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, files):
        for name, data in files.items():
            f = self.root / name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(data if isinstance(data, bytes) else data.encode())
        self.git('add', '-A')
        self.git('commit', '-qm', 'x')
        self.base, self.head = getattr(self, 'head', None), self.git('rev-parse', 'HEAD')

    def scan(self):
        """The script as v24-ci.yml runs it -> (exit code, the output)."""
        r = subprocess.run([sys.executable, str(SCRIPT), self.base], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(r.stderr, '')
        return r.returncode, r.stdout

    def test_every_suffix_and_folder_is_read_and_the_value_is_never_printed(self):
        names = ['notes.md', 'tests/test_x.py', 'Dockerfile', 'deep/.hidden', 'a b/קובץ.txt', 'x.env.example', 'page.html']
        line = SECRETS['_GOOGLE_KEY']
        self.commit({n: f'first\nx = "{line}"\n' for n in names})
        code, out = self.scan()
        self.assertEqual(code, 1)
        for n in names:
            self.assertIn(f'{n}:2: a credential (google_key)', out)
        self.assertNotIn(BODY[:8], out)

    def test_text_inside_a_binary_and_utf16_are_read(self):
        line = SECRETS['_PROVIDER_TOKEN']
        self.commit({'pic.png': b'\x89PNG\r\n\x00\x00' + line.encode() + b'\x00\xff', 'w.txt': ('a\n' + line).encode('utf-16')})
        code, out = self.scan()
        self.assertEqual(code, 1)
        self.assertIn('pic.png:2: a credential', out)
        self.assertIn('w.txt:2: a credential', out)

    def test_only_added_lines_count(self):
        old = f'password: {BODY}\n'
        self.commit({'a.md': old, 'gone.md': old})
        (self.root / 'gone.md').unlink()
        self.commit({'a.md': old + 'a new harmless line\n'})
        code, out = self.scan()
        self.assertEqual((code, '2 changed, 0 problem(s)' in out), (0, True), out)
        self.commit({'a.md': old + 'a new harmless line\n' + SECRETS['_AWS_KEY'] + '\n'})
        self.assertIn('a.md:3: a credential (aws_key)', self.scan()[1])

    def test_personal_data_only_in_the_evidence_folders(self):
        person = 'dana.' + 'levi@' + 'gmail.com'
        phone = '052-' + '738' + '4916'
        self.commit({p: f'{person}\n{phone}\n' for p in ('docs/evidence/run.md', 'smoke/last.txt', 'docs/guide.md')})
        code, out = self.scan()
        self.assertEqual(code, 1)
        for p in ('docs/evidence/run.md', 'smoke/last.txt'):
            self.assertIn(f'{p}:1: personal data (email)', out)
            self.assertIn(f'{p}:2: personal data (phone)', out)
        self.assertNotIn('docs/guide.md', out)
        self.assertNotIn(person, out)
        self.assertNotIn(phone, out)

    def test_a_file_name_is_read_and_withheld(self):
        key, person = SECRETS['_GOOGLE_KEY'], 'dana.' + 'levi@' + 'gmail.com'
        self.commit({f'{key}.json': '{', f'docs/evidence/{person}.txt': 'x'})
        code, out = self.scan()
        self.assertEqual(code, 1)
        self.assertEqual(out.count('name withheld'), 3, out)          # the broken json, the key, the person
        self.assertNotIn(BODY[:8], out)
        self.assertNotIn(person, out)

    def test_a_long_name_and_a_name_after_the_last_dot_are_withheld(self):
        key, person = SECRETS['_GOOGLE_KEY'], 'dana.' + 'levi@' + 'gmail.com'
        self.commit({'/'.join(['d' * 90, 'e' * 90, key, 'x.json']): '{', f'v1.2/{key}': '<<<<<<< HEAD\n', f'smoke/{person}': '<<<<<<< HEAD\n'})
        code, out = self.scan()
        self.assertEqual((code, out.count('name withheld')), (1, 6), out)
        self.assertNotIn(BODY[:8], out)
        self.assertNotIn(person, out)

    def test_json_too_deep_to_parse_is_reported(self):
        self.commit({'deep.json': '[' * 200_000})
        code, out = self.scan()
        self.assertEqual((code, 'deep.json: invalid json' in out), (1, True), out)

    def test_a_nul_byte_does_not_hide_personal_data(self):
        self.commit({'smoke/l.log': b'a\x00b\n' + b'dana.' + b'levi@' + b'gmail.com\n'})
        self.assertIn('smoke/l.log:2: personal data (email)', self.scan()[1])


class Shapes(unittest.TestCase):
    def kinds(self, text, path='x.md'):
        return {k for _, k in C.secrets_in(list(enumerate(text.split('\n'), 1)), path)}

    def personal(self, text):
        return [k for _, k in C.personal_in([(1, text)])]

    def test_every_pattern_of_the_redactor_is_used(self):
        self.assertEqual(set(C._PATTERNS), set(SECRETS))
        for name, text in SECRETS.items():
            self.assertIn(name.strip('_').lower(), self.kinds(text), name)

    def test_a_json_key_and_a_quoted_literal_in_code(self):
        for text in ('{"password": "%s"}', '{\\"api_key\\": \\"%s\\"}', "token = '%s'"):
            self.assertEqual(self.kinds(text % BODY, 'a.py'), {'named'}, text)

    def test_a_quoted_header_and_a_value_before_markup(self):
        for text, kind in (('{"Authorization": "Bearer %s"}', 'bearer'), ("'Authorization': 'Basic %s'", 'auth_other'),
                           ('<code>password: %s</code>', 'named'), ('Cookie: lang=he; sid=%s', 'cookie')):
            self.assertEqual(self.kinds(text % BODY, 'a.html'), {kind}, text)

    def test_a_literal_in_code_that_is_not_plainly_quoted(self):
        for text in ('# password: %s', 'u = "https://a.co/?token=%s"', 'TOKEN = b"%s"', 'os.environ["API_KEY"] = "%s"'):
            self.assertEqual(self.kinds(text % BODY, 'a.py'), {'named'}, text)

    def test_a_header_set_in_code_and_a_name_with_a_space_or_a_slash(self):
        for text, kind in (('h["Authorization"] = "Bearer %s"', 'bearer'), ('h.set("Authorization", "Bearer %s")', 'bearer'),
                           ('{"Authorization": b"Bearer %s"}', 'bearer'), ('{"db password": "%s"}', 'named'), ('{"prod/api_key": "%s"}', 'named'),
                           ('password: str = "%s"', 'named'), ('password: Union[str, None] = "%s"', 'named'), ('t = process.env.TOKEN || "%s"', 'named'), ('<p>password: %s</p>', 'named')):
            self.assertEqual(self.kinds(text % BODY, 'a.tsx'), {kind}, text)
        for text in ('**password:** %s', 'password: <code class="x">%s</code>'):
            self.assertEqual(self.kinds(text % BODY), {'named'}, text)

    def test_a_colon_or_a_quoted_name_before_it_does_not_hide_a_name(self):
        for text in ('def connect(host: str, password="%s")', 'if True: token = "%s"', '- run: export API_KEY="%s"', "{'db password': 'DB_PASSWORD = \"%s\"'}"):
            self.assertEqual(self.kinds(text % BODY, 'a.py'), {'named'}, text)

    def test_a_name_of_many_words_is_read_quickly(self):
        started = time.monotonic()
        self.assertEqual(self.kinds('token: color-' + 'a1-' * 25 + 'Z' + 'z'), {'named'})          # doubled in time with every word
        self.assertLess(time.monotonic() - started, 3)

    def test_a_harmless_name_before_it_does_not_hide_a_quoted_one(self):
        for text, kind in (('call(token=None, headers={"Authorization": "Basic %s"})', 'auth_other'), ('{"note": "password: none", "SECRET_KEY": "%s"}', 'key_name'),
                           ('| token: see vault | "private_key": "%s" |', 'key_name')):
            self.assertEqual(self.kinds(text % BODY), {kind}, text)

    def test_every_name_of_the_key_family(self):
        for name in ('SESSION_KEY', 'MASTER_KEY', 'PASSWD', 'VENICE_API_KEY2', 'SECRET_KEY_BASE', 'SERVICE_ROLE_KEY',
                     'SERVICE_KEY', 'ADMIN_KEY', 'REVIEW_KEY', 'AUTH_KEY'):
            self.assertEqual(self.kinds(f'{name}={BODY}'), {'key_name'}, name)

    def test_a_key_name_that_is_the_value_of_another(self):
        self.assertEqual(self.kinds(f'session_key = private_key = "{BODY}"'), {'key_name'})
        started = time.monotonic()
        self.kinds('session_key=' * 14_000)                              # without the length bound: about 15 s, not 4 (with 7000 a fast runner finished under 3)
        self.assertLess(time.monotonic() - started, 3)

    def test_the_word_password_excuses_a_named_sample_only(self):
        self.assertEqual(self.kinds('password: Tk7' + 'passwordQz9Lm4'), {'named'})
        self.assertIn('pgurl', self.kinds('postgres://app:my' + 'password123@db.shop.co.il/main'))

    def test_what_a_person_types_as_a_password(self):
        for value in ('Xk7' + '?mQ2)vL9:rT4|wZ8a', 'tulip-mango' + '-river-stone-42', 'xk4f-9q2m' + '-7hd3-p8wz'):
            self.assertEqual(self.kinds('"password": "%s"' % value), {'named'}, value)

    def test_every_url_on_a_line_is_read(self):
        self.assertEqual(self.kinds('redis://u:p@h amqp://app:%s@h2' % BODY), {'url_credentials'})

    def test_an_id_of_letters_only(self):
        self.assertEqual(self.kinds('AK' + 'IA' + 'QWRTYPSDFGHJKLZX'), {'aws_key'})

    def test_one_very_long_line_is_read_quickly(self):
        started = time.monotonic()
        for unit in ('a1b2c3d4-e5_f6', 'a.b-', 'deadbeef01', 'postgres://a:', 'x://a:', '"password": "', 'a: b |'):
            line = unit * (100_000 // len(unit))
            self.assertEqual((self.kinds(line), self.personal(line)), (set(), []))
        self.assertLess(time.monotonic() - started, 20)

    def test_what_cannot_be_a_credential(self):
        for path, text in (('a.py', 'token = request.' + 'headers2.authorizationValue'), ('a.py', 'secret = secrets.token_hex(32)'),
                           ('a.yml', 'API_KEY: ${{ secrets.API_KEY_2026_LONG }}'), ('a.sh', 'password=$DB_PASSWORD_2026_X'),
                           ('a.md', 'password: example-' + BODY), ('a.md', 'the token: ' + 'x1' + 'x' * 30),
                           ('a.md', 'postgresql://postgres:postgres@localhost/db'), ('a.md', 'Authorization: Bearer <token>'),
                           ('a.md', 'the header -----BEGIN ' + 'PRIVATE KEY----- starts a key'), ('a.css', '.sk-button-primary-2xl {}'),
                           ('a.json', '{"token": "color-primary-500-dark"}'), ('a.md', 'token: tests/test_x2_long_name.py'),
                           ('a.md', 'password: Short1pass'), ('a.py', 'password="a-long-password-123"'), ('a.py', 'def f(token: str, model="gemini-2.5-flash-image-preview")'), ('a.py', 'secret = make2secretValue(x)'), ('a.py', 'token = f"{prefix2}{make_a_token}"'),
                           ('a.html', '<p>token: "${user.token2.value}"</p>'),
                           ('a.py', '"session_token": base64.b64encode((x).encode())')):
            self.assertEqual(self.kinds(text, path), set(), text)

    def test_personal_shapes(self):
        card, ident = '4539 5787 ' + '6362 1486', '31827' + '4651'
        self.assertEqual(self.personal('call +44 20 7946' + ' 0958'), ['phone'])
        self.assertEqual(self.personal(f'card {card}'), ['payment card'])
        self.assertEqual(self.personal(f'ת.ז. {ident}'), ['identity number'])

    def test_other_ways_to_write_a_phone_and_an_id(self):
        local, ident = '738' + '4916', '31827' + '4651'
        for text in ('wa.me/97252' + local, '(052) 738-' + '4916'):
            self.assertEqual(self.personal(text), ['phone'], text)
        self.assertEqual(self.personal(f'ת"ז {ident}'), ['identity number'])

    def test_what_is_not_personal(self):
        for text in ('noreply@anthropic.com', 'a@shop.example', 'x@demo.test', 'logo@2x.png', 'git@github.com', '050-0000000', '0.031234567', 'a@2x.avif',
                     'sha a05212' + '34567b', 'build 1766187800', 'card 4539 5787 6362 1487', '318274651', '2026-12-25T10:20:30'):
            self.assertEqual(self.personal(text), [], text)


if __name__ == '__main__':
    unittest.main()
