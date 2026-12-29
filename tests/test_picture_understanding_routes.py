"""The routes of the pictures' understanding (omni_prod/picture_understanding.py): the upload with the customer's words, the correction, the refusal, and GET /me.

investor_app's own functions; the account, the repository and the supervisor are the doubles (as in tests/test_image_reading_upload.TheUploadRoute), so no database, no model and
no spend. The SQL is proved in tests/test_image_reading_pg.py and another account's project in tests/test_tenant_isolation_pg.py."""
from __future__ import annotations

import base64
import os
import unittest
from unittest import mock

from fastapi import HTTPException

from omni_prod import image_reading as IR
from omni_prod import investor_app as app
from omni_prod import picture_understanding as PU
from omni_prod.pricing import OWNER_ACCOUNT_ID
from tests.shot_fix_support import png

OTHER = 'usr_someoneelse'
ON = {'OMNI_IMAGE_READING': 'on', 'OMNI_PICTURE_UNDERSTANDING': 'owner'}
ATT = 'att_' + '0' * 32
ANSWER = {'kind': 'product', 'what': 'צלחת פלאפל', 'role': 'products', 'words': '', 'safe': True}


def understanding(**changes):
    return PU.Ask('', lang='he').understood({**ANSWER, **changes})


def stored(u=None, **row):
    reading = {'schema': IR.SCHEMA, 'status': 'read', 'description': {'subject': 's'}, **({'understanding': u} if u else {})}
    return {'id': ATT, 'kind': 'image', 'mime': 'image/png', 'size_bytes': 9, 'width': 300, 'height': 200, 'sha256': 'a' * 64, 'annotation': {'reading': reading},
            'analysis_state': 'ANALYZED', 'created_at': 'now', **row}


class Case(unittest.TestCase):
    def setUp(self):
        self.repo, self.supervisor, self.request = mock.Mock(), mock.Mock(), mock.Mock(query_params={'lang': 'he'})
        self.briefs = mock.Mock()
        self.briefs.latest.return_value = None
        self.account = OWNER_ACCOUNT_ID
        self.store = mock.Mock()
        self.store.find_reply.return_value = None
        for name, value in (('_attachments', self.repo), ('_supervisor', self.supervisor), ('_brief_repo', self.briefs), ('_conversation_store', self.store),
                            ('_conversation_view', {'view': True})):
            patch = mock.patch.object(app, name, return_value=value)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.object(app, '_owner', side_effect=lambda *_a: (mock.Mock(id=self.account), 'key'))
        patch.start()
        self.addCleanup(patch.stop)


class TheUpload(Case):
    def upload(self, env, kind='image'):
        self.repo.create.return_value = stored(kind=kind)
        self.repo.get.return_value = stored(understanding(), kind=kind)
        req = app.V28AttachmentUpload(kind=kind, data_base64=base64.b64encode(png(300, 200)).decode(), said='זה הפלאפל שלנו', picture=2, of=3)
        with mock.patch.object(IR, 'understand_attachment', return_value={'status': 'read'}) as asked, mock.patch.object(IR, 'read_attachment', return_value=None) as plain, \
                mock.patch.dict(os.environ, env):
            return app.v28_attachment_upload('prj_1', req, self.request), asked, plain

    def test_the_owners_picture_is_read_once_with_his_words(self):
        out, asked, plain = self.upload(ON)
        plain.assert_not_called()                                                  # one reading, never both
        asked.assert_called_once()
        ask = asked.call_args.kwargs['ask']
        self.assertEqual((ask.message, ask.lang), ('זה הפלאפל שלנו', 'he'))
        self.assertIn('2 of 3', ask.user)
        self.assertEqual(out['annotation']['reading']['understanding']['what'], 'צלחת פלאפל')

    def test_off_another_account_and_a_screenshot_are_what_they_were(self):
        _out, asked, plain = self.upload({'OMNI_IMAGE_READING': 'on', 'OMNI_PICTURE_UNDERSTANDING': 'off'})
        asked.assert_not_called()
        plain.assert_called_once()
        _out, asked, _plain = self.upload(ON, kind='screenshot')
        asked.assert_not_called()
        self.account = OTHER
        _out, asked, plain = self.upload(ON)
        asked.assert_not_called()
        plain.assert_not_called()

    def test_an_unknown_value_is_loud_before_anything_is_stored(self):
        with self.assertRaises(ValueError):
            self.upload({'OMNI_IMAGE_READING': 'on', 'OMNI_PICTURE_UNDERSTANDING': 'on'})
        self.repo.create.assert_not_called()


class TheCorrection(Case):
    def fix(self, env=None, **body):
        with mock.patch.dict(os.environ, env or ON):
            return app.v28_picture_fix('prj_1', ATT, app.V28PictureFix(**body), self.request)

    def test_it_is_kept_with_the_picture_and_the_request_follows(self):
        self.repo.get.return_value = stored(understanding())
        self.assertEqual(self.fix(role='gallery', words='המנה של סבתא'), {'view': True})
        kept = self.repo.correct_understanding.call_args.kwargs
        self.assertEqual((kept['project_id'], kept['account_id'], kept['sha256']), ('prj_1', OWNER_ACCOUNT_ID, 'a' * 64))
        self.assertEqual((kept['understanding']['role'], kept['understanding']['words'], kept['understanding']['source']), ('gallery', 'המנה של סבתא', 'customer'))
        self.assertEqual(self.supervisor.correct_picture.call_args.kwargs['understanding'], kept['understanding'])

    def test_what_is_refused(self):
        self.repo.get.return_value = stored(understanding())
        cases = [(422, {'role': 'root'}), (422, {})]
        for status, body in cases:
            with self.subTest(body=body), self.assertRaises(HTTPException) as caught:
                self.fix(**body)
            self.assertEqual(caught.exception.status_code, status)
        self.repo.get.return_value = stored()
        with self.assertRaises(HTTPException) as caught:
            self.fix(role='gallery')
        self.assertEqual(caught.exception.status_code, 409)
        self.repo.get.side_effect = KeyError(ATT)
        with self.assertRaises(HTTPException) as caught:
            self.fix(role='gallery')
        self.assertEqual(caught.exception.status_code, 404)
        self.account = OTHER
        with self.assertRaises(HTTPException) as caught:
            self.fix(role='gallery')
        self.assertEqual(caught.exception.status_code, 404)
        self.repo.correct_understanding.assert_not_called()

    def test_a_retried_click_is_answered_and_not_done_again(self):
        self.store.find_reply.return_value = {'id': 1}
        self.assertEqual(self.fix(role='gallery', request_key='k'), {'view': True})
        self.repo.correct_understanding.assert_not_called()

    def test_a_typed_correction_is_kept_with_the_picture_too(self):
        fixed = PU.fix(understanding(), role='gallery')
        self.supervisor.turn.return_value = mock.Mock(language='he', picture_fixes=[{'sha256': 'a' * 64, 'understanding': fixed}])
        with mock.patch.object(app, '_v28_bearer', return_value='t'), mock.patch.object(app, '_v28') as platform:
            platform.resolve_project_key.return_value = (mock.Mock(id=OWNER_ACCOUNT_ID), 'key')
            app.v28_conversation_turn('prj_1', app.V28ConversationMessage(message='זה לגלריה'), self.request)
        self.assertEqual(self.repo.correct_understanding.call_args.kwargs['understanding'], fixed)


class ARefusedPicture(Case):
    BAD = {'kind': 'person', 'safe': False, 'unsafe': 'private_document'}

    def test_it_is_not_drawn_and_not_sent_with_a_change(self):
        self.repo.get.return_value = stored(understanding(**self.BAD))
        self.repo.read.return_value = b'x'
        with self.assertRaises(HTTPException) as caught:
            app._hero_photo('prj_1', mock.Mock(id=OWNER_ACCOUNT_ID), ATT)
        self.assertEqual((caught.exception.status_code, caught.exception.detail['error']), (422, 'picture_refused'))
        self.assertIn('מסמך אישי', caught.exception.detail['messages']['he'])
        self.repo.many.return_value = [stored(understanding(**self.BAD))]
        with self.assertRaises(HTTPException) as caught:
            app._visual_followup('prj_1', OWNER_ACCOUNT_ID, 'key', 'ver_1', mock.Mock(target=None, attachment_ids=[ATT], followup='שים את זה'))
        self.assertEqual(caught.exception.detail['error'], 'picture_refused')

    def test_a_picture_that_may_be_used_goes_on(self):
        self.repo.get.return_value = stored(understanding())
        self.repo.read.return_value = b'x'
        self.assertEqual(app._hero_photo('prj_1', mock.Mock(id=OWNER_ACCOUNT_ID), ATT)[1], b'x')


if __name__ == '__main__':
    unittest.main()
