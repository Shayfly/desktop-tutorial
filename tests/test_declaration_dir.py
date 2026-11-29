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
from unittest import mock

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
        other = dict(good, reason='the later twin')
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


class ARepeatedKeyInsideARecordIsRefused(unittest.TestCase):
    """Review of #578, B1: the legacy loader unions a repeated key at the top, in a section and on a path -- and it did the
    same INSIDE a record, so `"reviewer": "claude", "reviewer": "claude"` became a list, was stringified, and passed the
    not-the-author check in both scripts. main reads that file last-wins and refuses it."""
    ALLOWED = '{"allowed": {"t.py": {"reason": "x", "deleted_sha256": "%s", %s}}}'

    def deletion_repo(self, fields):
        repo = Repo()
        anchor = repo.commit({'t.py': 'a = 1\nb = 2\n'})
        repo.commit({'t.py': 'a = 1\nb = 20\n'})
        repo.decl.write_text(self.ALLOWED % (DD.digest(['b = 2']), fields))
        return repo, anchor

    def refused(self, repo, module, anchor):
        rc, out = repo.run(module, anchor)
        self.assertEqual(rc, 2, out)
        self.assertIn('never a pass', out)
        self.assertIn('appears twice inside one record', out)

    def test_a_reviewer_repeated_as_claude_is_refused(self):
        repo, anchor = self.deletion_repo('"author": "claude", "reviewer": "claude", "reviewer": "claude"')
        self.refused(repo, DD, anchor)

    def test_a_reviewer_repeated_as_pending_is_refused(self):
        repo, anchor = self.deletion_repo('"author": "claude", "reviewer": "pending", "reviewer": "pending"')
        self.refused(repo, DD, anchor)

    def test_an_author_repeated_with_the_same_name_as_reviewer_is_refused(self):
        repo, anchor = self.deletion_repo('"author": "codex", "author": "codex", "reviewer": "codex"')
        self.refused(repo, DD, anchor)

    def test_the_weakening_script_refuses_a_repeated_reviewer_too(self):
        repo = Repo()
        anchor = repo.commit({CI: WORKFLOW})
        repo.commit({CI: WORKFLOW + OR_TRUE + '\n'})
        rec = weakening(CI, OR_TRUE)
        rec.pop('reviewer')
        fields = json.dumps(rec)[1:-1]
        repo.decl.write_text('{"weakening": {"%s": {%s, "reviewer": "claude", "reviewer": "claude"}}}' % (CI, fields))
        self.refused(repo, W, anchor)

    def test_a_repeat_nested_deeper_in_a_record_is_refused(self):
        repo, anchor = self.deletion_repo('"author": "claude", "reviewer": "shai", "extra": {"k": 1, "k": 2}')
        self.refused(repo, DD, anchor)

    def test_the_repeats_that_are_meant_stay_unioned(self):
        repo, anchor = self.deletion_repo('"author": "claude", "reviewer": "shai"')
        text = repo.decl.read_text()
        repo.decl.write_text(text[:-1] + ', "allowed": {"u.py": {"reason": "y"}}}')       # the section twice: kept
        self.assertIn('u.py', DECL.parse_legacy(repo.decl.read_text())['allowed'])
        self.assertIn('t.py', DECL.parse_legacy(repo.decl.read_text())['allowed'])


class ANestedListIsNotARecord(unittest.TestCase):
    """Review of #578, N2: [[{record}]] was flattened and accepted; main ignores it (the change is undeclared there)."""

    def test_a_list_in_a_list_is_refused_not_flattened(self):
        repo = Repo()
        anchor = repo.commit({'t.py': 'a = 1\nb = 2\n'})
        repo.commit({'t.py': 'a = 1\nb = 20\n'})
        rec = {'reason': 'x', 'deleted_sha256': DD.digest(['b = 2']), 'author': 'claude', 'reviewer': 'shai'}
        repo.decl.write_text(json.dumps({'allowed': {'t.py': [[rec]]}}))
        rc, out = repo.run(DD, anchor)
        self.assertEqual(rc, 2, out)
        self.assertIn('is not a record or a list of records', out)
        self.assertEqual(repo.run(W, anchor)[0], 2)

    def test_a_repeated_path_of_lists_is_still_unioned(self):
        rec = {'reason': 'x', 'deleted_sha256': 'a' * 64, 'author': 'claude', 'reviewer': 'shai'}
        parsed = DECL.parse_legacy('{"allowed": {"t.py": [%s], "t.py": [%s]}}' % (json.dumps(rec), json.dumps(rec)))
        self.assertEqual(len(parsed['allowed']['t.py']), 2)


class AFileMovedOutIsADeletion(unittest.TestCase):
    """Review of #578, I1: `git diff --numstat` follows renames, so a 100% rename showed "0 0" and the file left the place
    where it counted without a word -- a declaration file moved out of the directory, a test moved to attic/."""

    def test_a_declaration_file_renamed_out_of_the_directory_is_undeclared(self):
        repo = Repo()
        repo.commit({'t.py': 'a = 1\nb = 2\n'})
        kept = repo.declare(deletion('t.py', ['b = 2']))
        anchor = repo.commit()
        git(repo.dir, 'mv', kept, 'attic.json.txt')
        repo.commit()
        rc, out = repo.run(DD, anchor)
        self.assertEqual(rc, 1, out)
        self.assertIn(kept, out)
        self.assertIn('without a declared reason', out)

    def test_a_test_file_renamed_out_is_undeclared(self):
        repo = Repo()
        anchor = repo.commit({'tests/test_a.py': 'def test_a():\n    assert 1\n', 'u.py': 'x = 1\n'})
        Path(repo.dir, 'attic').mkdir()
        git(repo.dir, 'mv', 'tests/test_a.py', 'attic/test_a.py.txt')
        repo.commit()
        rc, out = repo.run(DD, anchor)
        self.assertEqual(rc, 1, out)
        self.assertIn('tests/test_a.py', out)

    def test_the_rename_passes_once_declared_for_exactly_the_lines_it_removes(self):
        repo = Repo()
        anchor = repo.commit({'tests/test_a.py': 'def test_a():\n    assert 1\n'})
        Path(repo.dir, 'attic').mkdir()
        git(repo.dir, 'mv', 'tests/test_a.py', 'attic/test_a.py.txt')
        repo.commit()
        repo.declare(deletion('tests/test_a.py', ['def test_a():', '    assert 1']))
        rc, out = repo.run(DD, anchor)
        self.assertEqual(rc, 0, out)


class ADeclarationFieldIsExactlyWhatItShouldBe(unittest.TestCase):
    """Review of #578, I2: the checks of check_file that no test reached. Each case is a file with the RIGHT name, so only
    the check under test can refuse it."""

    def setUp(self):
        self.repo = Repo()
        self.anchor = self.repo.commit({'t.py': 'a = 1\nb = 2\n'})
        self.repo.commit({'t.py': 'a = 1\nb = 20\n'})
        self.record = deletion('t.py', ['b = 2'])

    def refused_with(self, record, why):
        digest = DECL.digest_of(record) or 'a' * 40
        name = DECL.file_name(record['kind'], record['path'], digest if isinstance(digest, str) else 'a' * 40)
        self.clear()
        self.repo.declare(record, name=name)
        rc, out = self.repo.run(DD, self.anchor)
        self.assertEqual(rc, 2, out)
        self.assertIn(why, out)

    def clear(self):
        """One file at a time: an earlier case's file would make every later run exit 2 on its own."""
        for entry in self.repo.folder.glob('*') if self.repo.folder.exists() else ():
            entry.unlink()

    def test_a_field_that_is_not_a_string_is_refused(self):
        for key, value in (('reviewer', ['shai']), ('author', ['claude']), ('reason', 7), ('reviewer', None),
                           ('signature_note', {'a': 1}), ('reviewed_at', 20261128)):
            with self.subTest(key=key):
                self.refused_with(dict(self.record, **{key: value}), f'{key} is not a string')

    def test_a_pr_may_be_a_number_or_a_string(self):
        for pr in (578, '578', '#578'):
            with self.subTest(pr=pr):
                self.clear()
                self.repo.declare(dict(self.record, pr=pr))
                self.assertEqual(self.repo.run(DD, self.anchor)[0], 0)

    def test_both_digest_keys_are_refused(self):
        self.refused_with(dict(self.record, deleted_blob='b' * 40), 'names exactly one of')

    def test_no_digest_key_is_refused(self):
        record = {k: v for k, v in self.record.items() if k != 'deleted_sha256'}
        self.clear()
        self.repo.declare(record, name='deletion-0123456789abcdef.json')
        rc, out = self.repo.run(DD, self.anchor)
        self.assertEqual(rc, 2, out)
        self.assertIn('names exactly one of', out)

    def test_a_digest_that_is_not_hex_of_the_right_length_is_refused(self):
        for bad in ('xyz', 'a' * 39, 'a' * 41, 'A' * 40, 'a' * 63, 'a' * 65, 'a' * 40 + '\n', 'g' * 64):
            with self.subTest(digest=bad):
                self.refused_with(dict(self.record, deleted_sha256=bad), 'is not a hex digest')

    def test_a_date_that_is_not_yyyy_mm_dd_is_refused(self):
        for bad in ('28-11-2026', '2026-1-28', '2026-11-28\n', '2026-11-28T10:00', 'yesterday', '2026/11/28'):
            with self.subTest(date=bad):
                self.refused_with(dict(self.record, reviewed_at=bad), 'is not YYYY-MM-DD')

    def test_a_count_that_is_not_a_whole_number_of_at_least_one_is_refused(self):
        weak = weakening(CI, OR_TRUE)
        for bad in (0, -1, True, 1.5, '2', None):
            with self.subTest(count=bad):
                self.refused_with(dict(weak, count=bad), 'is not a whole number of at least 1')

    def test_a_subdirectory_is_refused_by_name(self):
        self.repo.folder.mkdir()
        (self.repo.folder / 'nested').mkdir()
        rc, out = self.repo.run(DD, self.anchor)
        self.assertEqual(rc, 2, out)
        self.assertIn('holds a directory (nested)', out)


class AnUnreadableStoreExitsTwoNotWithATraceback(unittest.TestCase):
    """Review of #578, N1: a non-UTF-8 file or a dangling symlink in the directory crashed deletions_declared (exit 1,
    a traceback) instead of the documented exit 2."""

    def setUp(self):
        self.repo = Repo()
        self.anchor = self.repo.commit({'t.py': 'a = 1\n'})
        self.repo.folder.mkdir()

    def both_exit_two(self, why):
        for module in (DD, W):
            rc, out = self.repo.run(module, self.anchor)
            self.assertEqual(rc, 2, out)
            self.assertIn('never a pass', out)
            self.assertIn(why, out)

    def test_a_file_that_is_not_utf8_exits_two(self):
        (self.repo.folder / 'deletion-0123456789abcdef.json').write_bytes(b'{"kind": "\xff\xfe"}')
        self.both_exit_two('cannot be read')

    def test_a_dangling_symlink_exits_two(self):
        (self.repo.folder / 'deletion-0123456789abcdef.json').symlink_to(Path(self.repo.dir) / 'nowhere.json')
        self.both_exit_two('cannot be read')

    def test_a_legacy_file_that_is_not_utf8_exits_two(self):
        self.repo.decl.write_bytes(b'{"allowed": {"\xff": 1}}')
        self.both_exit_two('cannot be read')

    def test_declare_py_with_a_path_it_cannot_measure_exits_cleanly(self):
        out = io.StringIO()
        args = DeclarePyWritesTheFile.ARGS
        for path in ('no/such/file.py', '../outside.py', ''):
            with self.subTest(path=path), contextlib.redirect_stdout(out):
                rc = DCL.main([self.anchor, 'deletion', '--path', path, '--dir', str(self.repo.folder), *args],
                              cwd=self.repo.dir)
                self.assertIn(rc, (1, 2))
        self.assertEqual(list(self.repo.folder.iterdir()), [])


class ANewDeclarationThatCoversNothingIsRefused(unittest.TestCase):
    """Second review of #578, S1: a deletion record that matches no deletion was accepted, so a signed file added now
    pre-authorised somebody's later deletion of those lines. weakening_declared already refused the same for a weakening."""

    def setUp(self):
        self.repo = Repo()
        self.repo.commit({'t.py': 'a = 1\nb = 2\n', 'u.py': 'x = 1\n'})
        self.change = self.repo.commit({'t.py': 'a = 1\nb = 20\n'})

    def test_a_new_directory_file_for_lines_this_change_does_not_delete_is_refused(self):
        anchor = self.change
        self.repo.commit({'t.py': 'a = 1\nb = 200\n'})
        self.repo.declare(deletion('t.py', ['b = 20']))                     # covers the change
        self.repo.declare(deletion('u.py', ['x = 1']))                      # pre-authorises a later deletion
        rc, out = self.repo.run(DD, anchor)
        self.assertEqual(rc, 1, out)
        self.assertIn('covers no deletion this change makes', out)
        self.assertIn('u.py', out)

    def test_a_new_legacy_record_that_covers_nothing_is_refused(self):
        anchor = self.change
        self.repo.commit({'t.py': 'a = 1\nb = 200\n'})
        good = {'reason': 'ok', 'deleted_sha256': DD.digest(['b = 20']), 'author': 'claude', 'reviewer': 'shai'}
        spare = dict(good, deleted_sha256=DD.digest(['x = 1']))
        self.repo.decl.write_text(json.dumps({'allowed': {'t.py': good, 'u.py': spare}}))
        rc, out = self.repo.run(DD, anchor)
        self.assertEqual(rc, 1, out)
        self.assertIn('covers no deletion this change makes', out)

    def test_a_declaration_already_on_main_may_cover_nothing_now(self):
        self.repo.declare(deletion('u.py', ['x = 1']))
        anchor = self.repo.commit()                                          # it is on "main"
        self.repo.commit({'t.py': 'a = 1\nb = 200\n'})
        self.repo.declare(deletion('t.py', ['b = 20']))
        rc, out = self.repo.run(DD, anchor)
        self.assertEqual(rc, 0, out)

    def test_an_edited_record_with_a_digest_main_already_holds_grants_nothing_new(self):
        record = {'path': 't.py', 'deleted_sha256': 'a' * 64}
        self.assertEqual(DD.unused_new_records({'t.py': [record]}, {}, {}, {('t.py', 'a' * 64)}), [])
        self.assertEqual(len(DD.unused_new_records({'t.py': [record]}, {}, {}, set())), 1)
        self.assertEqual(DD.unused_new_records({'t.py': [record]}, {'t.py': 'a' * 64}, {}, set()), [])
        self.assertEqual(DD.unused_new_records({'t.py': [{'path': 't.py', 'reason': 'x'}]}, {}, {}, set()), [])  # no digest
        blob = {'path': 'p.png', 'deleted_blob': 'b' * 40}
        self.assertEqual(DD.unused_new_records({'p.png': [blob]}, {}, {'p.png': 'b' * 40}, set()), [])
        self.assertEqual(len(DD.unused_new_records({'p.png': [blob]}, {}, {'p.png': 'c' * 40}, set())), 1)


class ARenameIntoAFamilyIsAnAddition(unittest.TestCase):
    """Second review of #578, S2: -M paired a file renamed INTO a family law 5 reads with its old self and showed no added
    line, so `git mv tests/fixtures/data.txt tests/conftest.py` (collect_ignore = [...]) passed."""
    CONFTEST_BODY = 'collect_ignore = ["test_x.py"]\n'

    def rename(self, old):
        repo = Repo()
        anchor = repo.commit({old: self.CONFTEST_BODY})
        git(repo.dir, 'mv', old, 'tests/conftest.py')
        repo.commit()
        return repo, anchor

    def test_a_data_file_renamed_into_conftest_is_refused(self):
        repo, anchor = self.rename('tests/fixtures/data.txt')
        rc, out = repo.run(W, anchor)
        self.assertEqual(rc, 1, out)
        self.assertIn('tests/conftest.py', out)
        self.assertIn('a line of conftest.py', out)

    def test_a_negative_control_spec_renamed_into_conftest_is_refused(self):
        repo, anchor = self.rename('tests/negative_controls/x.json')
        rc, out = repo.run(W, anchor)
        self.assertEqual(rc, 1, out)
        self.assertIn('a line of conftest.py', out)

    def test_a_rename_inside_one_family_still_adds_nothing(self):
        repo = Repo()
        anchor = repo.commit({'tests/test_a.py': 'import pytest\n\n@pytest.mark.skip\ndef test_a():\n    assert 1\n'})
        git(repo.dir, 'mv', 'tests/test_a.py', 'tests/test_b.py')
        repo.commit()
        rc, out = repo.run(W, anchor)
        self.assertEqual(rc, 0, out)

    def test_the_renamed_in_lines_can_be_declared(self):
        repo, anchor = self.rename('tests/fixtures/data.txt')
        repo.declare(weakening('tests/conftest.py', self.CONFTEST_BODY.rstrip('\n')))
        rc, out = repo.run(W, anchor)
        self.assertEqual(rc, 0, out)


class ARepeatedDeclarationIsSaidTruthfully(unittest.TestCase):
    """Second review of #578, S3: a second weakening of the same line cannot be a second file (the name is the content's),
    and declare.py said "this exact change is already declared" when an EARLIER change had declared it."""
    ARGS = DeclarePyWritesTheFile.ARGS

    def test_a_line_an_earlier_change_declared_points_to_the_legacy_file(self):
        repo = Repo()
        anchor = repo.commit({CI: WORKFLOW})
        repo.commit({CI: WORKFLOW + OR_TRUE + '\n'})
        repo.declare(weakening(CI, OR_TRUE))
        main = repo.commit()                                                 # the declaration is on "main"
        repo.commit({CI: WORKFLOW + OR_TRUE + '\n' + OR_TRUE + '\n'})
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = DCL.main([main, 'weakening', '--path', CI, '--dir', str(repo.folder), *self.ARGS], cwd=repo.dir)
        self.assertEqual(rc, 1, out.getvalue())
        self.assertIn('EARLIER change', out.getvalue())
        self.assertIn('legacy file', out.getvalue())
        self.assertNotIn('this exact change is already declared', out.getvalue())

    def test_the_same_change_declared_twice_still_says_so(self):
        repo = Repo()
        anchor = repo.commit({CI: WORKFLOW})
        repo.commit({CI: WORKFLOW + OR_TRUE + '\n'})
        for expected, word in ((0, 'declared'), (1, 'already declared')):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = DCL.main([anchor, 'weakening', '--path', CI, '--dir', str(repo.folder), *self.ARGS], cwd=repo.dir)
            self.assertEqual(rc, expected, out.getvalue())
            self.assertIn(word, out.getvalue())

    def test_the_undeclared_message_names_the_directory_too(self):
        repo = Repo()
        anchor = repo.commit({CI: WORKFLOW})
        repo.commit({CI: WORKFLOW + OR_TRUE + '\n'})
        rc, out = repo.run(W, anchor)
        self.assertEqual(rc, 1, out)
        self.assertIn('scripts/declare.py', out)
        self.assertIn('docs/identity/declarations/', out)


class AReviewerIsCompareByIdentityNotBySpelling(unittest.TestCase):
    """Second review of #578, S5: "Claude Code", "claude-code", "pending review" or a zero-width character let the author
    sign as itself. Both scripts compare identities (declarations.identity). This catches spellings, not people: a name
    another person can type is still a name; a real identity needs a signed identity (the owner's decision)."""
    VARIANTS = ('Claude Code', 'claude-code', 'CLAUDE', 'claude\u200b', ' claude ', 'Claude_Code', 'claude\ufeff',
                '\uff43laude', 'pending review', 'Pending', 'author', 'AUTHOR', '')

    def test_identity_collapses_the_spellings(self):
        for name in ('Claude Code', 'claude-code', 'CLAUDE', 'claude\u200b', ' claude ', 'Claude_Code', '\uff43laude'):
            self.assertEqual(DECL.identity(name), 'claude', repr(name))
        self.assertEqual(DECL.identity('pending review'), 'pending')
        self.assertEqual(DECL.identity(None), '')
        self.assertEqual(DECL.identity('shai'), 'shai')
        self.assertNotEqual(DECL.identity('shai'), DECL.identity('claude'))

    def test_deletions_refuse_every_spelling_of_the_author_or_of_nobody(self):
        repo = Repo()
        anchor = repo.commit({'t.py': 'a = 1\nb = 2\n'})
        repo.commit({'t.py': 'a = 1\nb = 20\n'})
        for reviewer in self.VARIANTS:
            with self.subTest(reviewer=reviewer):
                for entry in list(repo.folder.glob('*')) if repo.folder.exists() else ():
                    entry.unlink()
                repo.declare(deletion('t.py', ['b = 2'], reviewer=reviewer))
                rc, out = repo.run(DD, anchor)
                self.assertEqual(rc, 1, out)
                self.assertIn('no reviewer note', out)

    def test_deletions_refuse_the_author_under_another_spelling(self):
        repo = Repo()
        anchor = repo.commit({'t.py': 'a = 1\nb = 2\n'})
        repo.commit({'t.py': 'a = 1\nb = 20\n'})
        repo.declare(deletion('t.py', ['b = 2'], author='Codex ', reviewer='codex'))
        rc, out = repo.run(DD, anchor)
        self.assertEqual(rc, 1, out)

    def test_weakenings_refuse_every_spelling_too(self):
        repo = Repo()
        anchor = repo.commit({CI: WORKFLOW})
        repo.commit({CI: WORKFLOW + OR_TRUE + '\n'})
        for reviewer in self.VARIANTS:
            with self.subTest(reviewer=reviewer):
                for entry in list(repo.folder.glob('*')) if repo.folder.exists() else ():
                    entry.unlink()
                repo.declare(weakening(CI, OR_TRUE, reviewer=reviewer))
                rc, out = repo.run(W, anchor)
                self.assertEqual(rc, 1, out)
                self.assertIn('declared but not signed', out)

    def test_a_real_other_reviewer_still_signs(self):
        repo = Repo()
        anchor = repo.commit({'t.py': 'a = 1\nb = 2\n'})
        repo.commit({'t.py': 'a = 1\nb = 20\n'})
        repo.declare(deletion('t.py', ['b = 2'], reviewer='Shai'))
        self.assertEqual(repo.run(DD, anchor)[0], 0)


class TheLastGapsOfTheLoader(unittest.TestCase):
    """Second review of #578, S4 and the nits."""

    def setUp(self):
        self.repo = Repo()
        self.anchor = self.repo.commit({'t.py': 'a = 1\nb = 2\n'})
        self.repo.commit({'t.py': 'a = 1\nb = 20\n'})
        self.record = deletion('t.py', ['b = 2'])

    def exit_two(self, why):
        rc, out = self.repo.run(DD, self.anchor)
        self.assertEqual(rc, 2, out)
        self.assertIn(why, out)

    def test_an_empty_or_blank_field_is_refused(self):
        for key in ('reason', 'author', 'pr', 'path'):
            for blank in ('', '   '):
                with self.subTest(key=key, blank=blank):
                    for entry in list(self.repo.folder.glob('*')) if self.repo.folder.exists() else ():
                        entry.unlink()
                    record = dict(self.record, **{key: blank})
                    self.repo.declare(record, name=DECL.file_name('deletion', record['path'], DECL.digest_of(record)))
                    self.exit_two(f'{key} is empty')

    def test_a_pr_that_is_a_bool_is_refused_but_a_number_is_not(self):
        self.repo.declare(dict(self.record, pr=True))
        self.exit_two('pr is not a string')

    def test_a_directory_that_cannot_be_listed_is_refused_not_a_traceback(self):
        self.repo.declare(self.record)
        with mock.patch.object(Path, 'iterdir', side_effect=PermissionError('denied')):
            self.exit_two('cannot be listed')

    def test_a_file_nested_too_deep_for_json_is_refused_not_a_traceback(self):
        self.repo.folder.mkdir()
        (self.repo.folder / 'deletion-0123456789abcdef.json').write_text('[' * 200000)
        self.exit_two('nested too deep')

    def test_a_legacy_file_nested_too_deep_is_refused_not_a_traceback(self):
        self.repo.decl.write_text('{"allowed": ' + '[' * 200000)
        self.exit_two('nested too deep')
        self.assertEqual(self.repo.run(W, self.anchor)[0], 2)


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
