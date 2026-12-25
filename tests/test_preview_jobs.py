"""E05 step 1: the preview jobs live in preview_jobs.py and answer under their old names too."""
import unittest
from unittest import mock

from omni_prod import preview_jobs, worker_tasks
from omni_prod.agent_os.meta import required_layers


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
