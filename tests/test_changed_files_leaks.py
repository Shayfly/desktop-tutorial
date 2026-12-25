"""Law 8: scripts/changed_files_sane.py reads every ADDED line of every changed file for credentials and, in the evidence
folders, for personal data. The real path: a real git repository, the real script as the `light` job runs it.
Every credential here is put together at run time, so this file holds none (the scan reads it too)."""
import subprocess
import sys
import tempfile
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

    def test_what_cannot_be_a_credential(self):
        for path, text in (('a.py', 'token = request.headers2.authorization'), ('a.py', 'secret = secrets.token_hex(32)'),
                           ('a.yml', 'API_KEY: ${{ secrets.API_KEY_2026_LONG }}'), ('a.sh', 'password=$DB_PASSWORD_2026_X'),
                           ('a.md', 'password: example-' + BODY), ('a.md', 'the token: ' + 'x1' + 'x' * 30),
                           ('a.md', 'postgresql://postgres:postgres@localhost/db'), ('a.md', 'Authorization: Bearer <token>'),
                           ('a.md', 'the header -----BEGIN ' + 'PRIVATE KEY----- starts a key'), ('a.css', '.sk-button-primary-large {}')):
            self.assertEqual(self.kinds(text, path), set(), text)

    def test_personal_shapes(self):
        card, ident = '4539 5787 ' + '6362 1486', '31827' + '4651'
        self.assertEqual(self.personal('call +44 20 7946' + ' 0958'), ['phone'])
        self.assertEqual(self.personal(f'card {card}'), ['payment card'])
        self.assertEqual(self.personal(f'ת.ז. {ident}'), ['identity number'])

    def test_what_is_not_personal(self):
        for text in ('noreply@anthropic.com', 'a@shop.example', 'x@demo.test', 'logo@2x.png', 'git@github.com', '050-0000000',
                     'sha a05212' + '34567b', 'build 1766187800', 'card 4539 5787 6362 1487', '318274651', '2026-12-25T10:20:30'):
            self.assertEqual(self.personal(text), [], text)


if __name__ == '__main__':
    unittest.main()
