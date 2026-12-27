"""E05 step 1: the preview jobs live in preview_jobs.py and answer under their old names too."""
import builtins
import pathlib
import re
import symtable
import unittest
from unittest import mock

from omni_prod import preview_jobs, worker_tasks
from omni_prod.agent_os.meta import required_layers

PACKAGE = pathlib.Path(worker_tasks.__file__).parent
HOST = PACKAGE.parent / 'infra' / 'worker-host'


def undefined_names(path) -> set[str]:
    """Names a function reads from its module that the module never defines: a NameError waiting for the first call."""
    top = symtable.symtable(path.read_text(encoding='utf-8'), path.name, 'exec')
    known = {s.get_name() for s in top.get_symbols() if s.is_assigned() or s.is_imported() or s.is_namespace()}
    known |= set(dir(builtins)) | {'__file__', '__name__'}
    missing, tables = set(), [top]
    while tables:
        table = tables.pop()
        tables += table.get_children()
        missing |= {s.get_name() for s in table.get_symbols() if s.is_referenced() and s.is_global() and s.get_name() not in known}
    return missing


class TheSplit(unittest.TestCase):
    def test_no_module_of_the_split_reads_a_name_it_does_not_have(self):
        """A moved function leaves its imports behind, or takes one too many along; most of these lines run only in a live
        build. Every step of docs/design/build-file-split.md adds its new module here."""
        for name in ('worker_tasks.py', 'preview_jobs.py'):
            self.assertEqual(undefined_names(PACKAGE / name), set(), name)

    def test_a_rollback_image_is_checked_for_every_module_of_the_split(self):
        """A module left out here could differ in the rollback image and still be accepted. Add a new module one release after it ships:
        the container that runs during its first deploy does not have the file."""
        for script in ('drain.sh', 'snapshot-rollback.sh'):
            listed, = re.findall(r'^VERIFY_FILES=\((.*)\)$', (HOST / script).read_text(encoding='utf-8'), re.M)
            self.assertLessEqual({'omni_prod/worker_tasks.py', 'omni_prod/preview_jobs.py'}, set(listed.split()), script)
            for path in listed.split():
                self.assertTrue((PACKAGE.parent / path).is_file(), path)


class PreviewJobs(unittest.TestCase):
    def test_the_names_waiting_in_the_queue_reach_the_moved_functions(self):
        """investor_app enqueues by text; a job queued before a deploy is run by the worker after it."""
        for name in ('execute_preview_launch', 'stop_preview_task'):
            self.assertIs(getattr(worker_tasks, name), getattr(preview_jobs, name))
            self.assertEqual(getattr(preview_jobs, name).__module__, 'omni_prod.preview_jobs')

    def test_the_acceptance_scope_is_the_workers_own_lookup(self):
        """No scope means the strict floor, so an answer lost on the way would fail approved content sites quietly."""
        with mock.patch.object(worker_tasks, 'contract_scope_for_version', return_value={'infrastructure': []}) as read:
            self.assertEqual(preview_jobs.contract_scope_for_version('pool', project_id='p', version_id='v'), {'infrastructure': []})
        read.assert_called_once_with('pool', project_id='p', version_id='v')

    def test_a_change_here_asks_for_every_check_it_asked_for_in_worker_tasks(self):
        self.assertLessEqual(set(required_layers(['omni_prod/worker_tasks.py'])), set(required_layers(['omni_prod/preview_jobs.py'])))


if __name__ == '__main__':
    unittest.main()
