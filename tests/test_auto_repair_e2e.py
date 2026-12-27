"""The workflow's real pack, tarcheck, rsync, path guard, commit, format-patch and secret-scan steps (bash, as the
runner runs them) on a copy of the real tree. An unchanged tree must give an empty patch: it was once refused as a whole
because the tar held tests/negative_controls/ (third review of #680). Kept apart from tests/test_auto_repair.py because
it copies the tree and is slow."""
import json
import re
import tempfile
import unittest
from pathlib import Path

import yaml

WORKFLOW = Path(__file__).resolve().parent.parent / '.github' / 'workflows' / 'auto-repair.yml'


class EndToEnd(unittest.TestCase):
    """The real pack, tarcheck, rsync, paths, commit, format-patch and secret-scan steps of the workflow, run as bash on
    a copy of the real tree. An unchanged tree must give an empty patch (it once was refused as a whole)."""

    ROOT = Path(__file__).resolve().parent.parent

    @classmethod
    def setUpClass(cls):
        import os
        import shutil
        import subprocess
        cls.sh, cls.os, cls.shutil = subprocess, os, shutil
        cls.tmp = Path(tempfile.mkdtemp(prefix='auto-repair-e2e-'))
        cls.addClassCleanup(shutil.rmtree, cls.tmp, True)
        files = [str(p.relative_to(cls.ROOT)) for top in ('omni_prod', 'tests') for p in (cls.ROOT / top).rglob('*')
                 if p.is_file() and not p.is_symlink() and '__pycache__' not in p.parts and '.git' not in p.parts]
        cls.base = cls.tmp / 'base'
        for f in filter(None, files):
            src = cls.ROOT / f
            if src.is_file():
                (cls.base / f).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, cls.base / f)
        g = ['git', '-c', 'user.name=t', '-c', 'user.email=t@t', '-c', 'core.hooksPath=/dev/null']
        subprocess.run(['git', 'init', '-q'], cwd=cls.base, check=True)
        subprocess.run([*g, 'add', '-A'], cwd=cls.base, check=True)
        subprocess.run([*g, 'commit', '-q', '-m', 'base'], cwd=cls.base, check=True)
        cls.wf = yaml.safe_load(WORKFLOW.read_text(encoding='utf-8'))['jobs']
        cls.n = 0

    def step(self, job, prefix):
        return next(s['run'] for s in self.wf[job]['steps'] if str(s.get('name', '')).startswith(prefix))

    def bash(self, text, cwd, env):
        base = {'PATH': self.os.environ['PATH'], 'HOME': str(self.tmp), 'LC_ALL': 'C.UTF-8'}
        return self.sh.run(['bash', '-c', text], cwd=cwd, env={**base, **env}, capture_output=True, text=True)

    def fresh_rt(self):
        type(self).n += 1
        rt = self.tmp / f'rt{self.n}'
        (rt / 'dl').mkdir(parents=True)
        return rt

    def pack(self, rt, tree, exec_file=''):
        self.rt = rt
        self.packed = self.bash(self.step('agent', 'Pack'), tree, {'RUNNER_TEMP': str(rt), 'EXEC_FILE': exec_file})
        self.assertEqual(self.packed.returncode, 0, self.packed.stderr)

    def pack_only(self, exec_file):
        """The agent job's real Pack step on the unedited tree, for the tests that read only what leaves that job. It writes
        nothing in the tree, so it runs in the base itself (checked below); each of these 13 runs copied the whole tree
        twice and unpacked it once more for a publish job nobody looked at (2026-12-25: over half of this file's time,
        paid again by every negative control that targets it)."""
        self.pack(self.fresh_rt(), self.base, exec_file)
        left = self.sh.run(['git', 'status', '--porcelain', '--untracked-files=all'], cwd=self.base, capture_output=True, text=True)
        self.assertEqual((left.returncode, left.stdout), (0, ''), 'Pack changed the tree it packs')

    def run_sequence(self, edit=None):
        rt = self.fresh_rt()
        agent, publish = self.tmp / f'agent{self.n}', self.tmp / f'publish{self.n}'
        self.shutil.copytree(self.base, agent)
        if edit:
            edit(agent)
        self.pack(rt, agent)
        self.shutil.copy2(rt / 'out' / 'result.tar', rt / 'dl' / 'result.tar')
        self.shutil.copy2(rt / 'out' / 'dropped.txt', rt / 'dl' / 'dropped.txt')
        self.shutil.copy2(self.ROOT / 'scripts' / 'auto_repair.py', rt / 'auto_repair.py')
        self.shutil.copy2(self.ROOT / 'omni_prod' / 'secret_scan.py', rt / 'secret_scan.py')
        self.shutil.copytree(self.base, publish)
        env = {'RUNNER_TEMP': str(rt), 'GITHUB_OUTPUT': str(rt / 'out.txt'), 'BID': 'task-1'}
        applied = self.bash(self.step('publish', 'Check and apply'), publish, env)
        built = self.bash(self.step('publish', 'Build the patch'), publish, env)
        out = dict(l.split('=', 1) for l in (rt / 'out.txt').read_text().splitlines())
        patch = rt / 'patch' / 'task-1.patch'
        return applied, built, out.get('state'), patch.read_text() if patch.exists() else ''

    def test_an_unchanged_tree_gives_an_empty_patch(self):
        applied, built, state, patch = self.run_sequence()
        self.assertEqual((applied.returncode, built.returncode), (0, 0), applied.stdout + applied.stderr + built.stdout + built.stderr)
        self.assertEqual(state, 'none')
        self.assertEqual(patch, '')

    def test_one_edited_file_gives_exactly_that_file(self):
        def edit(root):
            f = root / 'omni_prod' / '__init__.py'
            f.write_text(f.read_text() + '\n# edited by the agent\n')
        applied, built, state, patch = self.run_sequence(edit)
        self.assertEqual((applied.returncode, built.returncode), (0, 0), applied.stdout + applied.stderr + built.stdout + built.stderr)
        self.assertEqual(state, 'patch')
        self.assertEqual(re.findall(r'^diff --git (.+)$', patch, re.M), ['a/omni_prod/__init__.py b/omni_prod/__init__.py'])

    def test_a_symlink_in_the_result_refuses_it_whole(self):
        applied, built, state, patch = self.run_sequence(lambda root: (root / 'omni_prod' / 'link').symlink_to('/etc/passwd'))
        self.assertNotEqual(applied.returncode, 0)
        self.assertEqual(state, 'refused')
        self.assertEqual(patch, '')

    def test_a_git_named_file_the_agent_adds_never_reaches_the_patch(self):
        applied, built, state, patch = self.run_sequence(lambda root: (root / 'tests' / '.gitattributes').write_text('* -diff\n'))
        self.assertEqual(state, 'none')

    def test_a_secret_in_the_note_is_replaced(self):
        key = 'sk-' + 'A1b2C3d4' * 4
        applied, built, state, patch = self.run_sequence(lambda root: (root / 'REPAIR_NOTE.md').write_text('key ' + key))
        self.assertEqual(applied.returncode, 0, applied.stderr)
        note = (self.tmp / f'rt{self.n}' / 'note.md').read_text()
        self.assertNotIn(key, note)
        self.assertIn('refused', note)


    def test_the_transcript_does_not_leave_the_agent_job(self):
        execution = self.tmp / 'execution-in.json'
        execution.write_text(json.dumps([{'type': 'assistant', 'message': 'TRANSCRIPT-SECRET'},
                                         {'type': 'result', 'total_cost_usd': 0.5, 'result': 'TRANSCRIPT-SECRET'}]))
        self.pack_only(str(execution))
        out = (self.rt / 'out' / 'execution.json').read_text()
        self.assertEqual(json.loads(out), {'type': 'result', 'total_cost_usd': 0.5})
        self.assertNotIn('TRANSCRIPT-SECRET', out)
        for f in (self.rt / 'out').iterdir():
            if f.name != 'result.tar':
                self.assertNotIn('TRANSCRIPT-SECRET', f.read_text(), f.name)

    def test_the_error_leaves_only_when_no_model_ran(self):
        execution = self.tmp / 'execution-err.json'
        execution.write_text(json.dumps([{'type': 'system'},
                                         {'type': 'result', 'is_error': True, 'total_cost_usd': 0, 'modelUsage': {},
                                          'result': 'API Error: 404 model: claude-x'}]))
        self.pack_only(str(execution))
        out = json.loads((self.rt / 'out' / 'execution.json').read_text())
        self.assertEqual(out['error'], 'API Error: 404 model: claude-x')

    def _packed(self, result):
        self.n_exec = getattr(self, 'n_exec', 0) + 1
        execution = self.tmp / f'execution-{self.n_exec}.json'
        execution.write_text(json.dumps([result]))
        self.pack_only(str(execution))
        return (self.rt / 'out' / 'execution.json').read_text()

    def test_the_text_stays_when_a_model_ran(self):
        base = {'type': 'result', 'is_error': True, 'total_cost_usd': 0, 'modelUsage': {}, 'result': 'TRANSCRIPT-SECRET'}
        for change in ({'modelUsage': {'m': {}}}, {'total_cost_usd': 0.2}, {'is_error': False}, {'modelUsage': None},
                       {'total_cost_usd': None}, {'total_cost_usd': False}, {'modelUsage': 0}):
            out = self._packed({**base, **change})
            self.assertNotIn('TRANSCRIPT-SECRET', out, change)
            self.assertNotIn('error', json.loads(out), change)
        missing = {k: v for k, v in base.items() if k != 'modelUsage'}
        self.assertNotIn('TRANSCRIPT-SECRET', self._packed(missing))

    def test_a_startup_failure_shows_its_errors_or_its_subtype(self):
        start = {'type': 'result', 'subtype': 'error_during_execution', 'is_error': True, 'total_cost_usd': 0,
                 'modelUsage': {}, 'startup_failure_reason': 'x', 'errors': ['bad flag --foo']}
        self.assertEqual(json.loads(self._packed(start))['error'], 'bad flag --foo')
        crash = {**start}; del crash['startup_failure_reason']
        out = json.loads(self._packed(crash))
        self.assertNotIn('error', out)
        self.assertEqual(out['error_subtype'], 'error_during_execution')

    def test_the_kept_text_is_cut(self):
        out = json.loads(self._packed({'type': 'result', 'is_error': True, 'total_cost_usd': 0, 'modelUsage': {},
                                       'result': 'x' * 1000}))
        self.assertEqual(len(out['error']), 300)

    def test_what_is_dropped_is_listed_and_not_silent(self):
        def edit(root):
            (root / 'tests' / 'test_evidence_export.py').write_text('# changed\n')
            (root / 'tests' / 'test_auto_repair_e2e.py').write_text('# changed\n')
            (root / 'tests' / '.gitattributes').write_text('* -diff\n')
            for d in ('omni_prod/.github', 'tests/.gitfoo'):                 # a whole directory named .git*
                (root / d).mkdir()
                (root / d / 'x.py').write_text('x = 1\n')
        applied, built, state, patch = self.run_sequence(edit)
        self.assertEqual(applied.returncode, 0, applied.stderr)
        self.assertEqual(state, 'none')                                    # dropped, not applied
        dropped = (self.rt / 'out' / 'dropped.txt').read_text()
        names = ('tests/test_evidence_export.py', 'tests/test_auto_repair_e2e.py', 'tests/.gitattributes',
                 'omni_prod/.github/x.py', 'tests/.gitfoo/y.py')
        for name in names[:4] + ('tests/.gitfoo/x.py',):
            self.assertIn(name, dropped)
            self.assertIn(name, applied.stdout)
        self.assertEqual(applied.stdout.count('::warning title=repair::dropped, not allowed for the agent: '), 5)
        self.assertNotIn('::warning', self.packed.stdout)                  # the agent job prints no unscanned names

    def test_a_secret_shaped_dropped_name_is_not_printed(self):
        key = 'sk-' + 'A1b2C3d4' * 4
        def edit(root):
            (root / 'tests' / '.gitx').mkdir()
            (root / 'tests' / '.gitx' / f'{key}.py').write_text('x = 1\n')
        applied, built, state, patch = self.run_sequence(edit)
        self.assertEqual(applied.returncode, 0, applied.stderr)
        self.assertNotIn(key, applied.stdout + applied.stderr)
        self.assertNotIn(key, (self.rt / 'dl' / 'dropped.txt').read_text())
        self.assertIn('not shown', (self.rt / 'dl' / 'dropped.txt').read_text())

    def test_a_key_named_file_is_not_published(self):
        key = 'sk-' + 'A1b2C3d4' * 4
        applied, built, state, patch = self.run_sequence(lambda root: (root / 'omni_prod' / f'{key}.py').write_text('x = 1\n'))
        self.assertEqual(state, 'refused')
        self.assertEqual(patch, '')

    def test_the_excludes_are_anchored_a_same_named_file_deeper_is_kept(self):
        applied, built, state, patch = self.run_sequence(
            lambda root: (root / 'omni_prod' / 'tests').mkdir() or (root / 'omni_prod' / 'tests' / 'test_auto_repair.py').write_text('x = 1\n'))
        self.assertEqual(state, 'patch')
        self.assertEqual(re.findall(r'^diff --git (.+)$', patch, re.M), ['a/omni_prod/tests/test_auto_repair.py b/omni_prod/tests/test_auto_repair.py'])


if __name__ == '__main__':
    unittest.main()
