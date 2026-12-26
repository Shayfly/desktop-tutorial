"""A change asked of a content site stored with the creative records under assets/ (real engine, the site's own tests, no model)."""
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from omni_prod.autonomous_core import AcceptanceFailure, ExecutionReport
from omni_prod.media_pipeline import CREATIVE_README, CreativeDirector, move_creative_records
from omni_prod.modification_engine import CandidateModificationEngine
from omni_prod import shot_fix as SF
from omni_prod.repository_patch import FilePatch
from omni_prod.site_content import render as R
from test_m4_modification_engine import _spec
sys.path.insert(0, os.path.dirname(__file__))
from test_site_content_render import PROMPT, fixed_repository, run_fixed_tests
from test_site_pages_route import generate

NAMES = ('148ai-asset-manifest.json', 'omni-asset-manifest.json', 'README.md')
OLD = tuple('assets/' + n for n in NAMES)
NEW = tuple('docs/creative/' + n for n in NAMES)


def records() -> dict:
    director = CreativeDirector()
    return director.repository_files(director.plan(PROMPT), capability_evidence={})


def stored(files: dict) -> dict:
    """As a version stored before the move: the records under assets/."""
    return {**files, **{p.replace('docs/creative/', 'assets/'): c for p, c in records().items()}}


def sites() -> dict:
    return {'one page': fixed_repository(), 'several pages': dict(generate()[2])}


class SiteTests:
    def execute(self, *, repository, spec):
        run = run_fixed_tests(repository)
        failures = () if run.returncode == 0 else (AcceptanceFailure('accept-site', 'site tests failed', run.stdout[-500:]),)
        return ExecutionReport(run.returncode == 0, failures, '')


class NoRepair:
    def repair(self, *, spec, repo_summary, failures):
        return []


class ReadmeOnly:
    def evolve(self, *, spec, repo_summary, followup):
        return spec, [FilePatch(path='README.md', content='changed by the person\n')]


class Classifier:
    def __init__(self, category):
        self.category = category

    def classify(self, *, spec, followup):
        from omni_prod.change_policy import ChangeAssessment
        return ChangeAssessment(self.category, 'a change', (), self.category == 'change_request')


def engine(category='change_request'):
    one = CandidateModificationEngine(classifier=Classifier(category), repairer=NoRepair(), executor=SiteTests(), evolver=ReadmeOnly(),
                                      quality_fn=None, security_fn=None, rights_engine=None)
    one._evaluate_gates = lambda **kw: _Gates(kw['report'].passed)
    return one


class _Gates:
    def __init__(self, passed):
        self.passed, self.blocking_gate, self.detail = passed, None, None

    def to_dict(self):
        return {'passed': self.passed}


class AChangeOfAStoredSite(unittest.TestCase):
    def change(self, repository, category='change_request', followup='change the readme'):
        return engine(category).propose(spec=_spec(), repository=repository, followup=followup)

    def test_the_record_of_the_change_names_what_the_platform_moved(self):
        outcome = self.change(stored(fixed_repository()))
        self.assertEqual(outcome.to_evidence_dict()['platform_moved'], dict(zip(OLD, NEW)))
        self.assertNotIn('platform_moved', self.change({**fixed_repository(), **records()}).to_evidence_dict())

    def test_a_free_repair_that_changes_nothing_is_still_failed_and_runs_on_the_moved_site(self):
        outcome = self.change(stored(fixed_repository()), category='missing_requirement')
        self.assertTrue(outcome.report.passed, outcome.report.failures)
        self.assertEqual(outcome.status, 'failed')
        self.assertFalse(set(OLD) & set(outcome.candidate_repository))

    def test_a_screenshot_fix_starts_from_the_moved_site(self):
        outcome = self.change(stored(fixed_repository()), followup=SF.REF_MARK + '\nprj:' + '0' * 64)
        self.assertEqual(outcome.kind, 'shot_fix')
        self.assertFalse(set(OLD) & set(outcome.candidate_repository))

    def test_a_readme_change_passes_with_no_repair_round_and_moves_only_the_records(self):
        for name, files in sites().items():
            with self.subTest(name):
                repository = stored(files)
                outcome = self.change(repository)
                self.assertEqual((outcome.status, outcome.repair_rounds), ('ready_for_review', 0))
                expected = {p: c for p, c in repository.items() if p not in OLD}
                expected.update(records())
                expected['README.md'] = 'changed by the person\n'
                self.assertEqual(outcome.candidate_repository, expected)

    def test_a_version_that_is_already_new_is_left_as_it_is(self):
        for name, files in sites().items():
            with self.subTest(name):
                repository = {**files, **records()}
                outcome = self.change(repository)
                self.assertEqual((outcome.status, outcome.repair_rounds), ('ready_for_review', 0))
                self.assertEqual(outcome.candidate_repository, {**repository, 'README.md': 'changed by the person\n'})

    def test_a_file_of_the_persons_own_is_never_overwritten(self):
        repository = stored({'docs/creative/README.md': 'mine'})
        moved = move_creative_records(repository)
        self.assertEqual(moved['docs/creative/README.md'], 'mine')
        self.assertEqual(moved['docs/creative/stored-README.md'], CREATIVE_README)
        self.assertNotIn('assets/README.md', moved)
        own = {'assets/README.md': 'my own notes', 'assets/148ai-asset-manifest.json': '{"mine": 1}',
               'assets/omni-asset-manifest.json': 'not json'}
        self.assertEqual(move_creative_records(own), own)


class TheSiteServesNoneOfThem(unittest.TestCase):
    def test_every_record_is_not_found_at_the_old_and_the_new_path(self):
        files = {'app.py': R.APP_PY, 'public/index.html': '<html><body>x</body></html>',
                 **records(), **{p.replace('docs/creative/', 'assets/'): c for p, c in records().items()}}
        with tempfile.TemporaryDirectory() as root:
            for path, content in files.items():
                (Path(root) / path).parent.mkdir(parents=True, exist_ok=True)
                (Path(root) / path).write_text(content, encoding='utf-8')
            probe = ('import app,sys,threading,urllib.request,urllib.error\n'
                     's=app.make_server(0); threading.Thread(target=s.serve_forever,daemon=True).start()\n'
                     'for p in ["/"]+sys.argv[1:]:\n'
                     '    try: print(urllib.request.urlopen("http://127.0.0.1:%d/%s"%(s.server_address[1],p.lstrip("/")),timeout=10).status)\n'
                     '    except urllib.error.HTTPError as e: print(e.code)\n'
                     's.shutdown()\n')
            env = {k: v for k, v in os.environ.items() if k != 'PYTHONPATH'}
            run = subprocess.run([sys.executable, '-c', probe, *OLD, *NEW], cwd=root, env=env, capture_output=True, text=True,
                                 timeout=60)
        self.assertEqual(run.stdout.split(), ['200'] + ['404'] * 6, run.stderr[-1000:])


if __name__ == '__main__':
    unittest.main()
