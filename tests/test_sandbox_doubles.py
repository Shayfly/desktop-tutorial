"""AGENTS.md rule 2, the seam rule (2026-12-25): tests/sandbox_double.py crosses the real request policy, and
scripts/sandbox_doubles.py, which the light job runs, fails a change that adds a double that does not. Real path: the
real executor and policy for the double; a real git repository in a temp dir and the real script for the check."""
import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

from omni_prod.remote_sandbox import RemoteSandboxConfig, RemoteSandboxError, RemoteSandboxRepositoryExecutor
from omni_prod.sandbox_request_policy import SandboxRequestRejected
from tests.sandbox_double import PassedInner, RealPolicySandbox, Transport, printed

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import sandbox_doubles as D  # noqa: E402

REPO = {'a.py': 'print("ran")\n'}
FAKE = '''class Fake:
    def _run(self, repository, argv, build_id, profile='default'):
        return {'returncode': 0, 'stdout': 'ok', 'stderr': ''}
'''
OTHER = FAKE.replace('Fake', 'Other')
WITH_POLICY = '''class Checked:
    def _run(self, repository, argv, build_id):
        validate_snapshot(repository)
        validate_command(argv, build_id=build_id)
        return {'returncode': 0, 'stdout': 'ok', 'stderr': ''}
'''
THROUGH_A_HELPER = '''def check(repository, argv, build_id):
    policy.validate_snapshot(repository); policy.validate_command(argv, build_id=build_id)

class Checked:
    def _run(self, repository, argv, build_id):
        check(repository, argv, build_id)
        return {'returncode': 0}
'''


class TheDouble(unittest.TestCase):
    def test_a_command_the_sandbox_refuses_is_refused_before_the_transport(self):
        for double in (PassedInner(), RealPolicySandbox(printed('ok'))):
            with self.assertRaisesRegex(SandboxRequestRejected, 'invalid command arguments'):
                double._run(REPO, ('python', '-c', 'print(1)\nprint(2)'), 'b1')
            with self.assertRaisesRegex(SandboxRequestRejected, 'private or generated files'):
                double._run({'server.key': 'x'}, ('python', 'a.py'), 'b1')
            self.assertEqual(double.requests, [])

    def test_the_transport_validates_again_as_the_service_does(self):
        class Unchecked(RemoteSandboxRepositoryExecutor):
            """A client that lost its own validation."""
        transport = Transport(printed('ok'))
        client = Unchecked(RemoteSandboxConfig('http://sandbox.invalid', 'x' * 40), urlopen=transport)
        from unittest import mock
        with mock.patch('omni_prod.remote_sandbox.validate_command'), \
                mock.patch('omni_prod.remote_sandbox.validate_snapshot'):
            with self.assertRaisesRegex(SandboxRequestRejected, 'invalid command arguments'):
                client._run(REPO, ('python', '-c', 'a\nb'), 'b1')
            with self.assertRaisesRegex(SandboxRequestRejected, 'private or generated files'):
                client._run({'server.key': 'x'}, ('python', 'a.py'), 'b1')
        self.assertEqual(transport.requests, [])

    def test_a_request_signed_with_another_secret_is_refused(self):
        client = RemoteSandboxRepositoryExecutor(RemoteSandboxConfig('http://sandbox.invalid', 'y' * 40),
                                                 urlopen=Transport(printed('ok')))
        with self.assertRaisesRegex(AssertionError, 'not signed with the shared secret'):
            client._run(REPO, ('python', 'a.py'), 'b1')

    def test_the_command_really_runs_and_its_answer_is_checked(self):
        self.assertEqual(PassedInner()._run(REPO, ('python', 'a.py'), 'b1'),
                         {'returncode': 0, 'stdout': 'ran\n', 'stderr': ''})
        with self.assertRaisesRegex(RemoteSandboxError, 'invalid sandbox response'):
            PassedInner(lambda payload: {'stdout': 'ok'})._run(REPO, ('python', 'a.py'), 'b1')


class WhatIsABypass(unittest.TestCase):
    def names(self, source):
        return [name for name, _ in D.bypasses(source, 'tests/test_x.py')]

    def test_a_run_of_its_own_is_one_at_any_depth(self):
        self.assertEqual(self.names(FAKE), ['Fake._run'])
        nested = 'def helper():\n' + ''.join('    ' + line + '\n' for line in FAKE.splitlines())
        self.assertEqual(self.names(nested), ['helper.Fake._run'])

    def test_one_validator_of_the_two_is_not_enough(self):
        for line in ('        validate_snapshot(repository)\n', '        validate_command(argv, build_id=build_id)\n'):
            self.assertEqual(self.names(WITH_POLICY.replace(line, '')), ['Checked._run'])

    def test_the_policy_itself_a_helper_or_the_real_run_is_none(self):
        real = FAKE.replace("return {'returncode': 0, 'stdout': 'ok', 'stderr': ''}", 'return super()._run(repository, argv, build_id)')
        for source in (WITH_POLICY, THROUGH_A_HELPER, real):
            self.assertEqual(self.names(source), [], source)

    def test_a_run_replaced_from_outside_is_one(self):
        self.assertEqual(self.names("ex._run = lambda *a, **k: {'returncode': 0}\n"), [': ex._run ='])
        self.assertEqual(self.names("ex._run = lambda repo, argv, tag: CANNED\n"), [': ex._run ='])
        self.assertEqual(self.names("with mock.patch.object(ex, '_run', return_value={'returncode': 0}):\n    pass\n"),
                         [': mock.patch.object(ex, _run)'])

    CANNED = ("OK = {'returncode': 0}\ndef canned(repository, argv, build_id):\n    return OK\n"
              "def kept(repository, argv, build_id):\n    check(argv)\n    return real._run(repository, argv, build_id)\n")

    def test_each_listed_way_to_replace_a_run_is_read(self):
        for line, name in (("ex._run = canned", ': ex._run ='), ("ex._run = lambda *a, **k: OK", ': ex._run ='),
                           ("mock.patch.object(E, '_run', canned)", ': mock.patch.object(E, _run)'),
                           ("patch('a.b.E._run', return_value={'returncode': 0})", ": patch('a.b.E._run')"),
                           ("monkeypatch.setattr(E, '_run', canned)", ': monkeypatch.setattr(E, _run)'),
                           ("monkeypatch.setattr('a.b.E._run', canned)", ": monkeypatch.setattr('a.b.E._run')"),
                           ("setattr(E, '_run', lambda *a: OK)", ': setattr(E, _run)'),
                           ("ex._run.return_value = OK", ': ex._run.return_value ='),
                           ("ex._run.side_effect = canned", ': ex._run.side_effect ='),
                           ("class Fake:\n    _run = lambda self, repo, argv, tag: OK", 'Fake: _run =')):
            with self.subTest(line=line):
                self.assertEqual(self.names(self.CANNED + line + '\n'), [name])

    def test_a_name_means_the_nearest_definition(self):
        fake = "    def fake(repository, argv, t):\n        return {'returncode': 0}\n"
        real = "    def fake(repository, argv, t):\n        return real._run(repository, argv, t)\n"
        other = "    def fake():\n        return 1\n"
        self.assertEqual(self.names(f"def a():\n{fake}    ex._run = fake\ndef b():\n{real}    ex._run = fake\n"), ['a: ex._run ='])
        self.assertEqual(self.names(f"def a():\n{other}    probe._run = fake\ndef b():\n{fake}    fake(1, 2, 3)\n"), [])

    def test_a_named_replacement_that_hands_the_request_on_is_none(self):
        for line in ("ex._run = kept", "mock.patch.object(E, '_run', kept)", "setattr(E, '_run', PassedInner()._run)"):
            self.assertEqual(self.names(self.CANNED + line + '\n'), [], line)

    def test_another_kind_of_run_is_none(self):
        for source in ('ex._run = PassedInner()._run\n', 'P._run = lambda browser, url: None\n',
                       "mock.patch.object(ItemArt, '_run', side_effect=RuntimeError('x'))\n",
                       'def _run(self, page, images):\n    return page\n', 'def _run(argv):\n    return main(argv)\n'):
            self.assertEqual(self.names(source), [], source)


class TheCheck(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.git('init', '-q', '-b', 'main')
        self.git('config', 'user.email', 't@example.com')
        self.git('config', 'user.name', 't')

    def git(self, *args):
        subprocess.run(['git', *args], cwd=self.dir, check=True, capture_output=True)

    def commit(self, **files):
        for name, text in files.items():
            path = Path(self.dir) / 'tests' / f'{name}.py'
            path.parent.mkdir(exist_ok=True)
            path.write_text(text, encoding='utf-8')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'c')

    def check(self, anchor='main'):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = D.main([anchor], cwd=self.dir)
        return rc, out.getvalue()

    def branch(self, **files):
        self.commit(test_a=FAKE, test_b='x = 1\n')
        self.git('checkout', '-q', '-b', 'pr')
        self.commit(**files)
        return self.check()

    def test_a_new_double_fails_and_says_what_to_use(self):
        rc, out = self.branch(test_b=OTHER)
        self.assertEqual(rc, 1, out)
        self.assertIn('::error file=tests/test_b.py,line=2,', out)
        self.assertIn('tests/sandbox_double.py', out)
        self.assertNotIn('tests/test_a.py', out)

    def test_the_doubles_main_holds_are_not_failed(self):
        rc, out = self.branch(test_b='x = 2\n', test_a='# moved down\n' + FAKE)
        self.assertEqual(rc, 0, out)
        self.assertIn('1 older ones are left', out)

    def test_a_second_one_of_the_same_name_is_new(self):
        rc, out = self.branch(test_a=FAKE + '\n\n' + FAKE)
        self.assertEqual(rc, 1, out)
        self.assertIn('has 1 of it', out)

    def test_main_is_read_and_not_the_branch(self):
        """The double arrives in one commit of the branch and is still there in the next: main never had it."""
        self.branch(test_b=OTHER)
        self.commit(test_c='y = 1\n')
        rc, out = self.check()
        self.assertEqual(rc, 1, out)

    def test_nothing_measured_is_never_a_pass(self):
        self.commit(test_a='x = 1\n')
        self.assertEqual(self.check('no-such-ref')[0], 2)
        self.commit(test_a='def _run(:\n')
        rc, out = self.check()
        self.assertEqual(rc, 2, out)
        self.assertIn('does not parse', out)


class TheRepository(unittest.TestCase):
    FORMER = ('test_preview_smoke', 'test_browser_probe', 'test_visual_qa', 'test_behavior_acceptance_in_build',
              'test_acceptance_coverage')

    def test_the_five_fakes_of_rule_2_are_gone(self):
        for name in self.FORMER + ('sandbox_double', 'test_sandbox_callers_real_policy'):
            path = f'tests/{name}.py'
            self.assertEqual(D.bypasses((ROOT / path).read_text(encoding='utf-8'), path), [], path)
        for name in self.FORMER:
            self.assertIn('from tests.sandbox_double import', (ROOT / f'tests/{name}.py').read_text(encoding='utf-8'), name)

    def test_the_light_job_runs_the_check_and_its_exit_code_decides(self):
        light = yaml.safe_load((ROOT / '.github/workflows/v24-ci.yml').read_text(encoding='utf-8'))['jobs']['light']
        [step] = [s for s in light['steps'] if 'scripts/sandbox_doubles.py' in s.get('run', '')]
        self.assertNotIn('continue-on-error', step)
        self.assertEqual(step['if'], '${{ !cancelled() }}')
        self.assertEqual(step['run'].strip().splitlines(), [
            'set -euo pipefail', 'anchor="$(python3 scripts/deletions_declared.py --anchor "${PR_BASE:-}")"',
            'python3 scripts/sandbox_doubles.py "$anchor"'])


if __name__ == '__main__':
    unittest.main()
