"""KNOWN LIMIT: this is a line-based check. It cannot see a call that bash never runs (`if false; then` / CALL / `fi`, CALL
inside a heredoc, `(exit 0;` CALL `)`): catching deliberate sabotage would need a bash parser.

Every CI step that runs `playwright install --with-deps` (and the one `apt-get update` of the neon bootstrap) first drops the
apt source of packages.microsoft.com (CI, 2026-12-21). Run ubuntu-26.04 (image 20261214.36) answered `403 Forbidden` for that source
("is no longer signed"); `apt-get update` fails on any broken source, so the install died with exit 100 three times in 25 seconds
(run 50795780648 job 156757220853; run 50797232798). No network, no root: the script takes the directory as an argument."""
import os
import pathlib
import re
import subprocess
import tempfile
import unittest

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts' / 'ci_drop_broken_apt_sources.sh'
CALL = 'sudo bash scripts/ci_drop_broken_apt_sources.sh'
MS = 'deb [signed-by=/usr/share/keyrings/microsoft-prod.gpg] https://packages.microsoft.com/ubuntu/26.04/prod resolute main\n'


def run(*args):
    return subprocess.run(['bash', str(SCRIPT), *args], capture_output=True, text=True)


class Script(unittest.TestCase):
    def test_it_deletes_only_the_files_that_name_the_microsoft_source_and_nothing_else(self):
        with tempfile.TemporaryDirectory() as base:
            base = pathlib.Path(base)
            d = base / 'sources.list.d'
            d.mkdir()
            (d / 'microsoft-prod.list').write_text(MS, encoding='utf-8')
            (d / 'microsoft.sources').write_text('Types: deb\nURIs: https://packages.microsoft.com/ubuntu/26.04/prod\n', encoding='utf-8')
            keep = {'ubuntu.list': 'deb http://archive.ubuntu.com/ubuntu resolute main\n',
                    'ppa.sources': 'Types: deb\nURIs: https://ppa.launchpadcontent.net/x/y/ubuntu\n',
                    'notes.txt': 'packages.microsoft.com in a file the script does not read\n'}
            (base / 'sources.list').write_text(MS, encoding='utf-8')     # beside DIR, like /etc/apt/sources.list
            for name, text in keep.items():
                (d / name).write_text(text, encoding='utf-8')
            r = run(str(d), str(base))
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout.count('::notice title=apt source dropped::'), 2)   # one notice per deleted file
            self.assertIn(str(d / 'microsoft-prod.list'), r.stdout)
            self.assertEqual(sorted(p.name for p in d.iterdir()), sorted(keep))
            for name, text in keep.items():
                self.assertEqual((d / name).read_text(encoding='utf-8'), text)
            self.assertIn('apt sources dropped: 2', r.stdout)
            self.assertEqual((base / 'sources.list').read_text(encoding='utf-8'), MS)
            # the source beside DIR is not deleted, and it is named in a warning: the exit status stays 0 on purpose (an
            # intermittent failure must not become a permanent one)
            warn = [ln for ln in r.stdout.splitlines() if ln.startswith('::warning title=apt source still present::')]
            self.assertEqual(len(warn), 1, r.stdout)
            # the paths ON the warning line, whole: `base/sources.list` is also a prefix of `base/sources.list.d/...`
            self.assertEqual(sorted(warn[0].split('::', 2)[2].split()),      # notes.txt is left too: the loop reads only *.list/*.sources
                             sorted([str(base / 'sources.list'), str(d / 'notes.txt')]))

    def test_no_warning_when_the_source_is_gone_everywhere(self):
        with tempfile.TemporaryDirectory() as base:
            d = pathlib.Path(base) / 'sources.list.d'
            d.mkdir()
            (d / 'microsoft-prod.list').write_text(MS, encoding='utf-8')
            r = run(str(d), base)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertNotIn('::warning', r.stdout)

    def test_a_file_that_names_the_host_only_in_a_comment_is_deleted_whole_with_its_other_source(self):
        with tempfile.TemporaryDirectory() as base:
            d = pathlib.Path(base) / 'sources.list.d'
            d.mkdir()
            (d / 'mixed.list').write_text('# was packages.microsoft.com\ndeb http://archive.ubuntu.com/ubuntu resolute main\n',
                                          encoding='utf-8')
            self.assertEqual(run(str(d), base).returncode, 0)
            self.assertFalse((d / 'mixed.list').exists())
            self.assertIn('EVEN', SCRIPT.read_text(encoding='utf-8'))        # the header says so

    def test_a_search_root_that_cannot_be_searched_is_an_error_not_no_match(self):
        with tempfile.TemporaryDirectory() as base:
            r = run(base, str(pathlib.Path(base) / 'no-such-apt-root'))      # DIR is empty and fine, APT_ROOT does not exist
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
            self.assertIn('grep could not search', r.stderr)

    def test_a_grep_that_cannot_read_a_file_is_an_error_not_no_match(self):
        # a stub grep that exits 2 (as grep does for an unreadable file; root could read any real file)
        with tempfile.TemporaryDirectory() as base:
            base = pathlib.Path(base)
            d = base / 'sources.list.d'
            d.mkdir()
            (d / 'locked.list').write_text(MS, encoding='utf-8')
            bindir = base / 'bin'
            bindir.mkdir()
            (bindir / 'grep').write_text('#!/bin/sh\nexit 2\n', encoding='utf-8')
            (bindir / 'grep').chmod(0o755)
            r = subprocess.run(['bash', str(SCRIPT), str(d), str(base)], capture_output=True, text=True,
                               env={**os.environ, 'PATH': f'{bindir}:{os.environ["PATH"]}'})
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
            self.assertIn('grep could not read', r.stderr)
            self.assertTrue((d / 'locked.list').exists())

    def test_the_default_directory_is_the_real_apt_directory(self):
        # no test may touch /etc/apt, so the default is pinned by text
        self.assertRegex(SCRIPT.read_text(encoding='utf-8'), r'(?m)^dir="\$\{1:-/etc/apt/sources\.list\.d\}"$')
        self.assertRegex(SCRIPT.read_text(encoding='utf-8'), r'(?m)^root="\$\{2:-/etc/apt\}"$')

    def test_a_second_run_and_an_empty_directory_change_nothing_and_succeed(self):
        with tempfile.TemporaryDirectory() as d:
            (pathlib.Path(d) / 'microsoft-prod.list').write_text(MS, encoding='utf-8')
            self.assertEqual(run(d, d).returncode, 0)
            again = run(d, d)
            self.assertEqual(again.returncode, 0, again.stderr)
            self.assertIn('apt sources dropped: 0', again.stdout)
        with tempfile.TemporaryDirectory() as empty:
            self.assertEqual(run(empty, empty).returncode, 0)

    def test_a_directory_that_does_not_exist_is_an_error_not_nothing_to_drop(self):
        r = run('/no/such/dir/for/apt/sources')
        self.assertEqual(r.returncode, 2)
        self.assertIn('is not a directory', r.stderr)


class Workflows(unittest.TestCase):
    def test_every_install_step_drops_the_broken_source_before_it_installs(self):
        seen = 0
        for path in sorted((ROOT / '.github/workflows').glob('*.yml')):
            wf = yaml.safe_load(path.read_text(encoding='utf-8'))
            for job_id, job in (wf.get('jobs') or {}).items():
                for step in job.get('steps', []):
                    run_text = str(step.get('run', ''))
                    # a backslash continuation is one command line; echo lines and comments only MENTION an install
                    lines = [re.sub(r'\s+', ' ', ln).strip() for ln in run_text.replace('\\\n', ' ').splitlines()]   # the indentation of the next line is no part of the command
                    hit_at = next((i for i, ln in enumerate(lines)
                                   if not ln.startswith(('#', 'echo ')) and re.search(r'playwright install|apt-get update', ln)),
                                  None)
                    if hit_at is None:
                        continue
                    seen += 1
                    with self.subTest(workflow=path.name, job=job_id, step=step.get('name', run_text[:40])):
                        # a LINE that is exactly the call: no argument, not commented out, no `||` or `&&` before it
                        calls = [i for i, ln in enumerate(lines) if ln == CALL]
                        self.assertEqual(len(calls), 1, lines)
                        self.assertLess(calls[0], hit_at, 'the call must come first')
        self.assertGreaterEqual(seen, 28, 'the 22 playwright install steps (the free-game playtest job is the 22nd), the 3 more of the game-free split (its 4 parts install Chromium each, instead of its one job), the neon bootstrap apt-get update and the ffmpeg installs of google-video-sample and google-music-sample')

    def test_the_frozen_files_are_not_touched(self):
        for name in ('148ai-rebuild-safe-rollback-images.yml', 'deploy-worker.yml'):
            self.assertNotIn('ci_drop_broken_apt_sources', (ROOT / '.github/workflows' / name).read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
