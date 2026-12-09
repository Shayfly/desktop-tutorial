from tests.test_path_ownership import P
import unittest
from unittest import mock


class OwnerSpecificException(unittest.TestCase):
    def test_exact_owner_authorized_file_is_allowed(self):
        with mock.patch.object(P.subprocess, 'check_output', return_value=b'authorized git blob'), mock.patch.object(P.hashlib, 'sha256') as digest:
            digest.return_value.hexdigest.return_value = '87c67cbe0ba41b63d1fc35477b88007fe2e5a8a1b29f02f98a7dea1ee4186f27'
            self.assertTrue(P.owner_authorized_change('codex/699-pending-proposal-ack', 'omni_prod/conversation/supervisor.py'))
            self.assertEqual(P.judge('codex/699-pending-proposal-ack', ['omni_prod/conversation/supervisor.py']), ([], ['owner-authorized exact conversation fix (inbox/014)']))

    def test_other_branches_paths_and_modified_content_still_fail(self):
        branch = 'codex/699-pending-proposal-ack'
        for other, path in [(branch, 'omni_prod/assets/app.js'), ('codex/other', 'omni_prod/conversation/supervisor.py')]:
            self.assertTrue(P.judge(other, [path])[0])
        with mock.patch.object(P.subprocess, 'check_output', return_value=b'changed implementation'):
            self.assertTrue(P.judge(branch, ['omni_prod/conversation/supervisor.py'])[0])
        with mock.patch.object(P.subprocess, 'check_output', side_effect=OSError('unavailable')):
            self.assertTrue(P.judge(branch, ['omni_prod/conversation/supervisor.py'])[0])
