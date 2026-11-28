"""Owner 2026-11-28: a declaration may be stored as its own file in docs/identity/declarations/ instead of a line in the
1000-line allowed-deletions.json that every open pull request appended to (each merge conflicted all the others). The
rules are unchanged; only the storage grew. Real path: a real git repository in a temp dir, and the real scripts
(scripts/deletions_declared.py, scripts/weakening_declared.py, scripts/declare.py, the code the light job runs); the
legacy file is decl.json beside a `declarations/` directory, as docs/identity/ holds both.

Every fixture line is a string literal, so none of this file is itself a weakening."""
import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import declare as DCL  # noqa: E402
import declarations as DECL  # noqa: E402
import deletions_declared as DD  # noqa: E402
import weakening_declared as W  # noqa: E402

SIGNED = {'author': 'claude', 'reviewer': 'shai', 'reviewed_at': '2026-11-28', 'pr': '1', 'reason': 'a test fixture',
          'signature_note': 'the owner instructed this signature on 2026-11-28'}
WORKFLOW = 'name: ci\non: push\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n'
OR_TRUE = '        run: docker rm -f old || true'
CI = '.github/workflows/ci.yml'


def git(cwd, *args):
    return subprocess.run(['git', *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


class Repo:
    def __init__(self):
        self.dir = tempfile.mkdtemp()
        git(self.dir, 'init', '-q', '-b', 'main')
        git(self.dir, 'config', 'user.email', 't@example.com')
        git(self.dir, 'config', 'user.name', 't')
        (Path(self.dir) / '.git' / 'info' / 'exclude').write_text('decl.json\n')    # the legacy file is never committed
        self.decl = Path(self.dir) / 'decl.json'
        self.decl.write_text(json.dumps({'allowed': {}, 'weakening': {}}))
        self.folder = Path(self.dir) / 'declarations'

    def commit(self, files=None, remove=()) -> str:
        for name, text in (files or {}).items():
            p = Path(self.dir) / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        for name in remove:
            git(self.dir, 'rm', '-q', name)
        git(self.dir, 'add', '-A')
        git(self.dir, 'commit', '-q', '-m', 'c')
        return git(self.dir, 'rev-parse', 'HEAD')

    def declare(self, record: dict, name: str | None = None, commit=False) -> str:
        """Write one declaration file (under its right name unless `name` is given)."""
        name = name or DECL.file_name(record['kind'], record['path'], DECL.digest_of(record))
        self.folder.mkdir(exist_ok=True)
        (self.folder / name).write_text(json.dumps(record, indent=1) + '\n')
        return f'declarations/{name}'

    def run(self, module, anchor):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = module.main([anchor], cwd=self.dir, declarations=self.decl)
        return rc, out.getvalue()


def deletion(path, lines, **over):
    return {'kind': 'deletion', 'path': path, 'deleted_sha256': DD.digest(lines), **SIGNED, **over}


def weakening(path, line, count=1, **over):
    return {'kind': 'weakening', 'path': path, 'line_sha256': W.line_digest(path, line), 'count': count, **SIGNED, **over}


class DeletionsFromTheDirectory(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()
        self.anchor = self.repo.commit({'t.py': 'a = 1\nb = 2\nc = 3\n', 'u.py': 'x = 1\n'})

    def test_a_declaration_file_covers_exactly_its_change(self):
        self.repo.commit({'t.py': 'a = 1\nb = 20\nc = 3\n'})
        self.assertEqual(self.repo.run(DD, self.anchor)[0], 1)                      # undeclared
        self.repo.declare(deletion('t.py', ['b = 2']))
        rc, out = self.repo.run(DD, self.anchor)
        self.assertEqual(rc, 0, out)
        self.assertIn('t.py: a test fixture', out)

    def test_a_declaration_file_for_another_change_covers_nothing(self):
        self.repo.commit({'t.py': 'a = 1\nb = 2\nc = 30\n'})
        self.repo.declare(deletion('t.py', ['b = 2']))
        rc, out = self.repo.run(DD, self.anchor)
        self.assertEqual(rc, 1, out)
        self.assertIn('none matches', out)

    def test_the_directory_and_the_legacy_file_are_one_union(self):
        self.repo.commit({'t.py': 'a = 1\nb = 20\nc = 3\n', 'u.py': 'x = 10\n'})
        self.repo.declare(deletion('t.py', ['b = 2']))
        self.repo.decl.write_text(json.dumps({'allowed': {'u.py': {'reason': 'legacy', 'deleted_sha256': DD.digest(['x = 1']),
                                                                   'author': 'claude', 'reviewer': 'shai'}}}))
        rc, out = self.repo.run(DD, self.anchor)
        self.assertEqual(rc, 0, out)
        self.assertEqual(out.count('::notice title=deletion::'), 2)

    def test_a_file_without_a_reviewer_who_is_not_the_author_is_refused(self):
        self.repo.commit({'t.py': 'a = 1\nb = 20\nc = 3\n'})
        for reviewer in ('claude', 'pending', ''):
            with self.subTest(reviewer=reviewer):
                self.repo.declare(deletion('t.py', ['b = 2'], reviewer=reviewer))
                rc, out = self.repo.run(DD, self.anchor)
                self.assertEqual(rc, 1, out)
                self.assertIn('no reviewer note', out)

    def test_a_binary_is_declared_by_blob_in_a_file_too(self):
        png = Path(self.repo.dir) / 'docs' / 'evidence' / 'p.png'
        png.parent.mkdir(parents=True)
        png.write_bytes(b'\x89PNG\x00\x00')
        git(self.repo.dir, 'add', '-A')
        git(self.repo.dir, 'commit', '-q', '-m', 'add')
        anchor = git(self.repo.dir, 'rev-parse', 'HEAD')
        png.write_bytes(b'\x89PNG\x00\x01')
        git(self.repo.dir, 'commit', '-qam', 'rewrite')
        blob = git(self.repo.dir, 'rev-parse', f'{anchor}:docs/evidence/p.png')
        record = {k: v for k, v in deletion('docs/evidence/p.png', ['']).items() if k != 'deleted_sha256'}
        record['deleted_blob'] = blob
        self.assertEqual(self.repo.run(DD, anchor)[0], 1)
        self.repo.declare(record)
        rc, out = self.repo.run(DD, anchor)
        self.assertEqual(rc, 0, out)


class TheDirectoryIsStrict(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()
        self.anchor = self.repo.commit({'t.py': 'a = 1\nb = 2\n'})
        self.repo.commit({'t.py': 'a = 1\nb = 20\n'})
        self.record = deletion('t.py', ['b = 2'])

    def refused(self, why):
        rc, out = self.repo.run(DD, self.anchor)
        self.assertEqual(rc, 2, out)
        self.assertIn('never a pass', out)
        self.assertIn(why, out)
        rc, out = self.repo.run(W, self.anchor)                                    # the other script reads the same store
        self.assertEqual(rc, 2, out)

    def test_a_name_that_is_not_its_content_is_refused(self):
        self.repo.declare(self.record, name='deletion-0000000000000000.json')
        self.refused('the name does not match the content')

    def test_a_copy_under_another_name_is_a_duplicate_and_is_refused(self):
        self.repo.declare(self.record)
        self.repo.declare(dict(self.record, reason='the same change again'), name='deletion-aaaaaaaaaaaaaaaa.json')
        self.refused('the name does not match the content')

    def test_an_unknown_key_is_refused(self):
        self.repo.declare(dict(self.record, note_to_self='x'))
        self.refused('unknown key(s) note_to_self')

    def test_an_unknown_kind_is_refused(self):
        self.repo.declare(dict(self.record, kind='waiver'), name='waiver-0000000000000000.json')
        self.refused('is not one of')

    def test_invalid_json_is_refused(self):
        self.repo.folder.mkdir()
        (self.repo.folder / 'deletion-0123456789abcdef.json').write_text('{"kind": ')
        self.refused('is not valid JSON')

    def test_a_repeated_key_is_refused(self):
        text = json.dumps(self.record)[:-1] + ', "reason": "again"}'
        self.repo.folder.mkdir()
        name = DECL.file_name('deletion', 't.py', DECL.digest_of(self.record))
        (self.repo.folder / name).write_text(text)
        self.refused('appears twice')

    def test_a_missing_signature_field_is_refused(self):
        self.repo.declare({k: v for k, v in self.record.items() if k != 'reviewer'})
        self.refused('missing key(s) reviewer')

    def test_a_stray_file_is_refused(self):
        self.repo.folder.mkdir()
        (self.repo.folder / 'notes.txt').write_text('x')
        self.refused('only <kind>-<hash>.json files')

    def test_a_path_that_leaves_the_repository_is_refused(self):
        self.repo.declare(dict(self.record, path='../t.py'))
        self.refused('not a repository-relative path')


class ASignedDeclarationIsNeverSilentlyRemoved(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()
        self.repo.commit({'t.py': 'a = 1\nb = 2\n'})
        self.kept = self.repo.declare(deletion('t.py', ['b = 2']))
        self.anchor = self.repo.commit()                                             # main holds the declaration file

    def test_deleting_the_file_deletes_its_lines_and_fails_undeclared(self):
        self.repo.commit(remove=[self.kept])
        rc, out = self.repo.run(DD, self.anchor)
        self.assertEqual(rc, 1, out)
        self.assertIn(self.kept, out)
        self.assertIn('without a declared reason', out)

    def test_editing_the_file_fails_undeclared_too(self):
        path = Path(self.repo.dir) / self.kept
        path.write_text(path.read_text().replace('a test fixture', 'a softer reason'))
        git(self.repo.dir, 'commit', '-qam', 'edit')
        rc, out = self.repo.run(DD, self.anchor)
        self.assertEqual(rc, 1, out)
        self.assertIn(self.kept, out)

    def test_removing_it_with_a_signed_declaration_of_the_removal_passes(self):
        lines = (Path(self.repo.dir) / self.kept).read_text().splitlines()
        self.repo.commit(remove=[self.kept])
        self.repo.declare(deletion(self.kept, lines, reason='withdrawn on purpose'))
        rc, out = self.repo.run(DD, self.anchor)
        self.assertEqual(rc, 0, out)
        self.assertIn('withdrawn on purpose', out)


class WeakeningsFromTheDirectory(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()
        self.anchor = self.repo.commit({CI: WORKFLOW})
        self.repo.commit({CI: WORKFLOW + OR_TRUE + '\n'})

    def test_undeclared_is_refused_and_a_file_declares_it(self):
        self.assertEqual(self.repo.run(W, self.anchor)[0], 1)
        self.repo.declare(weakening(CI, OR_TRUE))
        rc, out = self.repo.run(W, self.anchor)
        self.assertEqual(rc, 0, out)
        self.assertIn('weakening declared', out)

    def test_the_count_must_equal_the_net_new_occurrences(self):
        self.repo.declare(weakening(CI, OR_TRUE, count=2))
        rc, out = self.repo.run(W, self.anchor)
        self.assertEqual(rc, 1, out)
        self.assertIn('declare count 2', out)

    def test_an_unsigned_file_is_refused(self):
        self.repo.declare(weakening(CI, OR_TRUE, reviewer='claude'))
        rc, out = self.repo.run(W, self.anchor)
        self.assertEqual(rc, 1, out)
        self.assertIn('declared but not signed', out)

    def test_a_person_name_with_no_signature_note_is_refused(self):
        self.repo.declare(weakening(CI, OR_TRUE, signature_note=''))
        rc, out = self.repo.run(W, self.anchor)
        self.assertEqual(rc, 1, out)
        self.assertIn('signature_note', out)

    def test_a_file_that_covers_no_weakening_of_this_change_is_an_error(self):
        self.repo.declare(weakening(CI, OR_TRUE))
        self.repo.declare(weakening(CI, '        run: something || true'))
        rc, out = self.repo.run(W, self.anchor)
        self.assertEqual(rc, 1, out)
        self.assertIn('covers no weakening this change adds', out)

    def test_a_file_already_on_main_covers_nothing_new(self):
        self.repo.declare(weakening(CI, OR_TRUE))
        main = self.repo.commit()                                                    # the declaration is now on "main"
        self.repo.commit({CI: WORKFLOW + OR_TRUE + '\n' + OR_TRUE + '\n'})           # a second occurrence of the line
        rc, out = self.repo.run(W, main)
        self.assertEqual(rc, 1, out)
        self.assertIn('not declared for this change', out)

    def test_the_directory_and_the_legacy_file_add_up(self):
        self.repo.commit({CI: WORKFLOW + OR_TRUE + '\n' + OR_TRUE + '\n'})
        self.repo.declare(weakening(CI, OR_TRUE, count=1))
        self.repo.decl.write_text(json.dumps({'allowed': {}, 'weakening': {CI: [weakening(CI, OR_TRUE, count=1)]}}))
        rc, out = self.repo.run(W, self.anchor)
        self.assertEqual(rc, 0, out)


class DuplicateKeysInTheLegacyFileAreUnioned(unittest.TestCase):
    """Warehouse 138: JSON last-wins dropped the records of an earlier twin key without a word."""

    def record(self, text):
        return {'reason': text, 'deleted_sha256': DD.digest(['b = 2']), 'author': 'claude', 'reviewer': 'shai'}

    def test_two_allowed_sections_and_a_repeated_path_keep_every_record(self):
        first, second, third = (self.record(t) for t in ('first', 'second', 'third'))
        text = ('{"allowed": {"a.py": %s, "b.py": [%s]}, "allowed": {"a.py": %s}, "weakening": {"w.py": %s}, '
                '"weakening": {"w.py": %s}}' % (json.dumps(first), json.dumps(second), json.dumps(third),
                                                json.dumps({'line_sha256': 'x'}), json.dumps({'line_sha256': 'y'})))
        parsed = DECL.parse_legacy(text)
        self.assertEqual([r['reason'] for r in parsed['allowed']['a.py']], ['first', 'third'])
        self.assertEqual([r['reason'] for r in parsed['allowed']['b.py']], ['second'])
        self.assertEqual([r['line_sha256'] for r in parsed['weakening']['w.py']], ['x', 'y'])
        self.assertEqual(json.loads(text)['allowed'], {'a.py': third})                  # what last-wins would have kept

    def test_the_script_judges_with_the_earlier_twin(self):
        repo = Repo()
        anchor = repo.commit({'t.py': 'a = 1\nb = 2\n'})
        repo.commit({'t.py': 'a = 1\nb = 20\n'})
        good = self.record('the earlier twin')
        other = dict(good, deleted_sha256='0' * 64)
        repo.decl.write_text('{"allowed": {"t.py": %s}, "allowed": {"t.py": %s}}' % (json.dumps(good), json.dumps(other)))
        rc, out = repo.run(DD, anchor)
        self.assertEqual(rc, 0, out)

    def test_the_weakening_script_unions_a_repeated_section(self):
        repo = Repo()
        anchor = repo.commit({CI: WORKFLOW})
        repo.commit({CI: WORKFLOW + OR_TRUE + '\n'})
        rec = weakening(CI, OR_TRUE)
        repo.decl.write_text('{"weakening": {"%s": [%s]}, "weakening": {"x": []}}' % (CI, json.dumps(rec)))
        rc, out = repo.run(W, anchor)
        self.assertEqual(rc, 0, out)

    def test_an_unreadable_legacy_file_is_not_a_pass(self):
        repo = Repo()
        anchor = repo.commit({'t.py': 'a = 1\n'})
        repo.decl.write_text('{"allowed": ')
        self.assertEqual(repo.run(DD, anchor)[0], 2)
        self.assertEqual(repo.run(W, anchor)[0], 2)


class DeclarePyWritesTheFile(unittest.TestCase):
    ARGS = ['--reason', 'because', '--pr', '7', '--author', 'claude', '--reviewer', 'shai', '--reviewed-at', '2026-11-28',
            '--signature-note', 'the owner instructed this on 2026-11-28']

    def declare(self, repo, anchor, kind, path, *extra):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = DCL.main([anchor, kind, '--path', path, '--dir', str(repo.folder), *self.ARGS, *extra], cwd=repo.dir)
        return rc, out.getvalue()

    def test_a_deletion_declared_by_the_tool_passes_the_check(self):
        repo = Repo()
        anchor = repo.commit({'t.py': 'a = 1\nb = 2\n'})
        repo.commit({'t.py': 'a = 1\nb = 20\n'})
        rc, out = self.declare(repo, anchor, 'deletion', 't.py')
        self.assertEqual(rc, 0, out)
        written = sorted(repo.folder.iterdir())
        self.assertEqual(len(written), 1)
        self.assertEqual(json.loads(written[0].read_text())['deleted_sha256'], DD.digest(['b = 2']))
        self.assertEqual(repo.run(DD, anchor)[0], 0)
        rc, out = self.declare(repo, anchor, 'deletion', 't.py')                      # the same change twice
        self.assertEqual(rc, 1, out)
        self.assertIn('already declared', out)

    def test_a_weakening_declared_by_the_tool_passes_the_check(self):
        repo = Repo()
        anchor = repo.commit({CI: WORKFLOW})
        repo.commit({CI: WORKFLOW + OR_TRUE + '\n'})
        rc, out = self.declare(repo, anchor, 'weakening', CI)
        self.assertEqual(rc, 0, out)
        self.assertEqual(repo.run(W, anchor)[0], 0)

    def test_nothing_to_declare_is_not_a_file(self):
        repo = Repo()
        anchor = repo.commit({'t.py': 'a = 1\n'})
        repo.commit({'t.py': 'a = 1\nb = 2\n'})
        rc, out = self.declare(repo, anchor, 'deletion', 't.py')
        self.assertEqual(rc, 1, out)
        self.assertFalse(repo.folder.exists())

    def test_nothing_is_signed_by_default(self):
        for missing in ('--reviewer', '--signature-note', '--reason', '--pr', '--author', '--reviewed-at'):
            with self.subTest(missing=missing):
                args = list(self.ARGS)
                i = args.index(missing)
                del args[i:i + 2]
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
                    DCL.main(['HEAD', 'deletion', '--path', 't.py', *args])
                self.assertEqual(caught.exception.code, 2)


class TheRealDirectory(unittest.TestCase):
    def test_every_file_in_the_repository_directory_is_a_valid_declaration(self):
        parsed = DECL.read_dir(DECL.DIR)
        self.assertEqual(set(parsed), {'allowed', 'weakening'})

    def test_the_real_legacy_file_loses_no_record_to_the_union(self):
        legacy = ROOT / 'docs' / 'identity' / 'allowed-deletions.json'
        raw = json.loads(legacy.read_text(encoding='utf-8'))
        parsed = DECL.parse_legacy(legacy.read_text(encoding='utf-8'))
        for section in ('allowed', 'weakening'):
            want = sum(len(v) if isinstance(v, list) else 1 for v in raw[section].values())
            self.assertEqual(sum(len(v) for v in parsed[section].values()), want, section)


if __name__ == '__main__':
    unittest.main()
