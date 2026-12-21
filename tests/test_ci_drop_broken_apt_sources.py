"""Every CI step that runs `playwright install --with-deps` (and the one `apt-get update` of the neon bootstrap) first drops the
apt source of packages.microsoft.com (CI, 2026-12-21). Run ubuntu-26.04 (image 20261214.36) answered `403 Forbidden` for that source
("is no longer signed"); `apt-get update` fails on any broken source, so the install died with exit 100 three times in 25 seconds
(run 50795780648 job 156757220853; run 50797232798). No network, no root: the script takes the directory as an argument."""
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
            r = run(str(d))
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(sorted(p.name for p in d.iterdir()), sorted(keep))
            for name, text in keep.items():
                self.assertEqual((d / name).read_text(encoding='utf-8'), text)
            self.assertIn('apt sources dropped: 2', r.stdout)
            self.assertEqual((base / 'sources.list').read_text(encoding='utf-8'), MS)

    def test_a_second_run_and_an_empty_directory_change_nothing_and_succeed(self):
        with tempfile.TemporaryDirectory() as d:
            (pathlib.Path(d) / 'microsoft-prod.list').write_text(MS, encoding='utf-8')
            self.assertEqual(run(d).returncode, 0)
            again = run(d)
            self.assertEqual(again.returncode, 0, again.stderr)
            self.assertIn('apt sources dropped: 0', again.stdout)
        with tempfile.TemporaryDirectory() as empty:
            self.assertEqual(run(empty).returncode, 0)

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
                    hit = re.search(r'playwright install|apt-get update', run_text)
                    if not hit:
                        continue
                    seen += 1
                    with self.subTest(workflow=path.name, job=job_id, step=step.get('name', run_text[:40])):
                        self.assertIn(CALL, run_text)
                        self.assertLess(run_text.index(CALL), hit.start(), 'the call must come first')
        self.assertGreaterEqual(seen, 22, 'the 21 playwright install steps and the neon bootstrap apt-get update')

    def test_the_frozen_files_are_not_touched(self):
        for name in ('148ai-rebuild-safe-rollback-images.yml', 'deploy-worker.yml'):
            self.assertNotIn('ci_drop_broken_apt_sources', (ROOT / '.github/workflows' / name).read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
