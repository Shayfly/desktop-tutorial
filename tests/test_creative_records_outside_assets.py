"""The platform's creative records stay out of assets/ (postdeploy verify-replay, content-site versions, 2026-12).

The build adds them AFTER its checks passed. A content site's own test requests every file under assets/, and the site serves only
pictures and video there, so a stored version that had passed then failed its own test (tests/test_site.py:84, :90 on a multi-page site)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from omni_prod import part_ledger as PL
from omni_prod.media_pipeline import CreativeDirector
from omni_prod.site_content import render as R

LEGACY = ('assets/148ai-asset-manifest.json', 'assets/omni-asset-manifest.json', 'assets/README.md')


def records() -> dict:
    director = CreativeDirector()
    return director.repository_files(director.plan('אתר תדמית למשרד עורכי דין'), capability_evidence={})


class TheCreativeRecords(unittest.TestCase):
    def test_none_of_them_is_under_assets(self):
        self.assertEqual([p for p in records() if p.startswith('assets/')], [])

    def test_a_built_site_still_passes_its_own_asset_test_with_them(self):
        files = {'app.py': R.APP_PY, 'tests/test_site.py': R.TEST_SITE, 'assets/logo.svg': '<svg/>',
                 'public/index.html': '<html><head></head><body><main>x</main></body></html>',
                 'content/facts.json': json.dumps({'spans': [], 'order': [], 'contract_token': ''}), **records()}
        with tempfile.TemporaryDirectory() as root:
            for path, content in files.items():
                (Path(root) / path).parent.mkdir(parents=True, exist_ok=True)
                (Path(root) / path).write_text(content, encoding='utf-8')
            env = {k: v for k, v in os.environ.items() if k != 'PYTHONPATH'}
            run = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', 'tests', '-k', 'files_the_build_carries'],
                                 cwd=root, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stdout[-2000:])
        self.assertIn('1 passed', run.stdout)

    def test_the_part_ledger_reads_the_manifest_where_it_is_written_and_where_it_was(self):
        self.assertIn(PL.ASSET_MANIFEST, records())
        self.assertIn(PL.ASSET_MANIFEST_ALIAS, records())
        for path in (*records(), *LEGACY):
            self.assertIn(path, PL.RECORD_FILES)
        for manifest in (PL.ASSET_MANIFEST, PL.ASSET_MANIFEST_LEGACY):
            ledger = PL._Ledger({manifest: json.dumps({'materialized': []})})
            self.assertEqual(PL._manifest_artifacts(ledger), [], manifest)
        self.assertIsNone(PL._manifest_artifacts(PL._Ledger({})))


if __name__ == '__main__':
    unittest.main()
