"""P2 of the owner's picture reading (2026-12-17): the reading stored on the attachment he uploads, once per picture, and the upload route.

The real image_reading.read_attachment, attachments.validate_annotation and investor_app.v28_attachment_upload. The doubles: the model
(tests/test_image_reading.Scripted) and the repository (a dict; the SQL is proved on real PostgreSQL in tests/test_image_reading_pg.py).
No call is made and nothing is spent."""
from __future__ import annotations

import os
import unittest
from unittest import mock

from omni_prod import attachments as A
from omni_prod import image_reading as IR
from omni_prod import shot_fix as SF
from omni_prod.pricing import OWNER_ACCOUNT_ID
from tests.shot_fix_support import png
from tests.test_image_reading import ANSWER, OTHER, Scripted, on


class MemoryRepo:
    """The attachment repository with SQL replaced by a dict (the SQL is proved in the PostgreSQL test)."""

    def __init__(self):
        self.rows = {}

    def add(self, data, account=OWNER_ACCOUNT_ID, project='prj_1'):
        import hashlib
        row = {'id': f'att_{len(self.rows):032x}', 'kind': 'image', 'sha256': hashlib.sha256(data).hexdigest(), 'annotation': {},
               'project_id': project, 'account_id': account}
        self.rows[row['id']] = row
        return row

    def set_reading(self, *, project_id, account_id, attachment_id, reading):
        self.rows[attachment_id]['annotation'] = {**self.rows[attachment_id]['annotation'], 'reading': reading}

    def reading_for_sha(self, *, project_id, account_id, sha256):
        for row in self.rows.values():
            r = row['annotation'].get('reading')
            if row['sha256'] == sha256 and r and r.get('status') == 'read':
                return r
        return None


class OneReadingPerPicture(unittest.TestCase):
    def read(self, repo, row, data, reader, account=OWNER_ACCOUNT_ID):
        with on(OMNI_IMAGE_READING_PROJECT_USD='1'), mock.patch.object(IR, 'reader_for', return_value=reader):
            return IR.read_attachment(repo, row, data, account_id=account, project_id='prj_1', supervisor=object())

    def test_the_reading_is_stored_on_the_attachment_pending_first_then_read(self):
        repo, data, seen = MemoryRepo(), png(300, 200), []
        row = repo.add(data)
        orig = repo.set_reading
        repo.set_reading = lambda **kw: (seen.append(kw['reading']['status']), orig(**kw))[1]
        out = self.read(repo, row, data, Scripted())
        self.assertEqual(seen, ['pending', 'read'])
        self.assertTrue(IR.saw(repo.rows[row['id']]['annotation']['reading']))
        self.assertEqual(out['description'], IR.description_of(ANSWER))

    def test_the_same_bytes_uploaded_again_are_not_read_again(self):
        repo, data = MemoryRepo(), png(300, 200)
        first, second = repo.add(data), repo.add(data)
        self.read(repo, first, data, Scripted())
        reader = Scripted()
        out = self.read(repo, second, data, reader)
        self.assertEqual(reader.calls, [])
        self.assertTrue(out['reused'])
        self.assertTrue(IR.saw(repo.rows[second['id']]['annotation']['reading']))

    def test_a_failed_reading_is_stored_with_its_code_and_is_tried_again_on_the_next_upload(self):
        repo, data = MemoryRepo(), png(300, 200)
        first, second = repo.add(data), repo.add(data)
        out = self.read(repo, first, data, Scripted(error=SF.ShotReadFailed('cap', 'budget project reached')))
        self.assertEqual((out['status'], out['code']), ('failed', 'cap'))
        self.assertEqual(repo.rows[first['id']]['annotation']['reading']['code'], 'cap')
        retry = Scripted()
        self.read(repo, second, data, retry)
        self.assertEqual(len(retry.calls), 1)

    def test_another_account_gets_no_reading_and_no_record(self):
        repo, data = MemoryRepo(), png(300, 200)
        row = repo.add(data, account=OTHER)
        reader = Scripted()
        self.assertIsNone(self.read(repo, row, data, reader, account=OTHER))
        self.assertEqual((reader.calls, repo.rows[row['id']]['annotation']), ([], {}))

    def test_a_client_cannot_write_a_reading_through_the_annotation(self):
        forged = {'note': 'x', 'reading': {'schema': IR.SCHEMA, 'status': 'read', 'description': {'subject': 'forged'}}}
        self.assertEqual(A.validate_annotation(forged, 100, 100), {'note': 'x'})


class TheAnalysisBlockDoesNotContradictTheState(unittest.TestCase):
    def test_not_analyzed_keeps_the_note_and_every_other_state_carries_the_state_alone(self):
        row = {'id': 'att_x', 'kind': 'image', 'mime': 'image/png', 'size_bytes': 1, 'width': 1, 'height': 1, 'annotation': {},
               'created_at': 'now', 'sha256': 'a' * 64}
        self.assertEqual(A.public({**row, 'analysis_state': 'NOT_ANALYZED'})['analysis'], {**A.VISION_NOTE, 'state': 'NOT_ANALYZED'})
        for state in ('PENDING', 'ANALYZED', 'FAILED'):
            with self.subTest(state=state):
                self.assertEqual(A.public({**row, 'analysis_state': state})['analysis'], {'state': state})


class TheUploadRoute(unittest.TestCase):
    """investor_app.v28_attachment_upload itself: the account, the repository and the supervisor are the doubles."""

    def call(self, account_id, env, reading=None, kind='image'):
        from omni_prod import investor_app as app
        data = png(300, 200)
        repo = mock.Mock()
        row = {'id': 'att_' + '0' * 32, 'kind': kind, 'mime': 'image/png', 'size_bytes': len(data), 'width': 300, 'height': 200,
               'sha256': 'a' * 64, 'annotation': {}, 'analysis_state': 'NOT_ANALYZED', 'created_at': 'now'}
        repo.create.return_value = row
        repo.get.return_value = {**row, 'annotation': {'reading': reading} if reading else {}}
        req = app.V28AttachmentUpload(kind=kind, data_base64=__import__('base64').b64encode(data).decode())
        with mock.patch.object(app, '_owner', return_value=(mock.Mock(id=account_id), 'key')), \
                mock.patch.object(app, '_attachments', return_value=repo), mock.patch.object(app, '_supervisor', return_value=object()), \
                mock.patch.object(IR, 'read_attachment', return_value={'status': 'read'}) as read, \
                mock.patch.dict(os.environ, env, clear=True):
            out = app.v28_attachment_upload('prj_1', req, mock.Mock())
        return out, repo, read

    def test_flag_off_is_the_old_upload_exactly(self):
        out, repo, read = self.call(OWNER_ACCOUNT_ID, {})
        read.assert_not_called()
        repo.get.assert_not_called()
        self.assertEqual(out['annotation'], {})

    def test_another_account_with_the_flag_on_is_the_old_upload(self):
        _, _, read = self.call(OTHER, {'OMNI_IMAGE_READING': 'on'})
        read.assert_not_called()

    def test_the_owner_with_the_flag_on_has_the_picture_read_and_the_reading_returned(self):
        reading = {'schema': IR.SCHEMA, 'status': 'read', 'description': {'subject': 's'}}
        out, _, read = self.call(OWNER_ACCOUNT_ID, {'OMNI_IMAGE_READING': 'on'}, reading=reading)
        read.assert_called_once()
        self.assertEqual(out['annotation']['reading'], reading)

    def test_a_screenshot_kind_is_not_read(self):
        _, _, read = self.call(OWNER_ACCOUNT_ID, {'OMNI_IMAGE_READING': 'on'}, kind='screenshot')
        read.assert_not_called()

    def test_an_unknown_flag_value_refuses_the_upload_before_anything_is_stored(self):
        from omni_prod import investor_app as app
        repo = mock.Mock()
        req = app.V28AttachmentUpload(kind='image', data_base64=__import__('base64').b64encode(png(300, 200)).decode())
        with mock.patch.object(app, '_owner', return_value=(mock.Mock(id=OWNER_ACCOUNT_ID), 'key')), \
                mock.patch.object(app, '_attachments', return_value=repo), mock.patch.dict(os.environ, {'OMNI_IMAGE_READING': 'maybe'}):
            with self.assertRaises(ValueError):
                app.v28_attachment_upload('prj_1', req, mock.Mock())
        repo.create.assert_not_called()


if __name__ == '__main__':
    unittest.main()
