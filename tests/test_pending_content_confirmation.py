"""A complete free-text brief reaches spec review through the signed-in conversation route."""

import os
import unittest
from copy import deepcopy
from unittest import mock

from omni_prod.brief_repository import BriefRow
from tests.test_brief_already_answered import HE
from tests.test_conversation_os import MemoryBriefs


class ApiBriefs(MemoryBriefs):
    def save(self, *, project_id, **kwargs):
        saved = super().save(project_id=project_id, **kwargs)
        row = BriefRow(f'{project_id}-{saved.revision}', project_id, saved.revision, saved.brief,
                       saved.complete, saved.fingerprint)
        self.rows[project_id][-1] = row
        return row


class PendingContentConfirmation(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient

        from omni_prod import investor_app as api
        from omni_prod.conversation.store import MemoryConversationStore
        from omni_prod.v28_platform import V28Platform

        self.enterContext(mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': '1', 'OMNI_INTAKE_MODEL': '0'}))
        self.platform = V28Platform(token_secret='local-content-confirmation-fixture')
        account = self.platform.register(email='bakery@example.test', password='local-fixture-password')
        self.token, self.account_id = account['token'], account['user']['id']
        self.store, self.briefs = MemoryConversationStore(), ApiBriefs()
        self.enterContext(mock.patch.multiple(api, _v28=self.platform, _v28_pool=None,
                                              _conversation_store=lambda: self.store, _brief_repo=lambda: self.briefs,
                                              _project_context=lambda key: lambda project_id: {}))
        self.client = TestClient(api.app)

    def project(self):
        return self.platform.create_project(token=self.token, title='Bakery fixture')['id']

    def say(self, project, message):
        response = self.client.post(f'/api/v28/projects/{project}/conversation',
                                    headers={'Authorization': f'Bearer {self.token}'}, json={'message': message})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def action_types(self, turn):
        return [action['type'] for action in turn['actions']]

    def propose_content_site(self, project):
        turn = self.say(project, HE)['turn']
        self.assertEqual(turn['interpretation']['confirm'], {
            'field': 'personal_data', 'value': 'no', 'also': [{'field': 'content_only', 'value': 'yes'}],
        })
        self.assertNotIn('approve_spec', self.action_types(turn))
        self.assert_content_unconfirmed(project)

    def assert_content_unconfirmed(self, project):
        fields = self.briefs.latest(project).brief.fields
        for field in ('personal_data', 'content_only'):
            self.assertNotEqual(fields.get(field, {}).get('source'), 'answer')

    def test_acknowledgment_of_the_live_proposal_reaches_spec_review_without_approving_it(self):
        for reply in ('כן', 'מעולה', 'מעולה, קדימה', 'מעולה, קדימה!'):
            with self.subTest(reply=reply):
                project = self.project()
                self.propose_content_site(project)
                view = self.say(project, reply)
                self.assertEqual(self.action_types(view['turn']), ['approve_spec'], view['turn']['reply'])
                fields = self.briefs.latest(project).brief.fields
                self.assertEqual((fields['personal_data']['value'], fields['personal_data']['source']), ('no', 'answer'))
                self.assertEqual((fields['content_only']['value'], fields['content_only']['source']), ('yes', 'answer'))
                self.assertIsNone(view['plan'])
                self.assertEqual(self.store.conversation_cost(project), 0)
                _, key = self.platform.resolve_project_key(token=self.token, project_id=project)
                self.assertIsNone(self.platform.engine.workspace.current(key))

    def test_refusal_uncertainty_questions_and_mixed_text_do_not_accept_the_proposal(self):
        for reply in ('לא', 'מעולה, לא', 'מעולה, אולי', 'מעולה, קדימה?', 'מעולה, קדימה؟',
                      'מעולה, קדימה אבל עם חשבונות'):
            with self.subTest(reply=reply):
                project = self.project()
                self.propose_content_site(project)
                view = self.say(project, reply)
                self.assertNotIn('approve_spec', self.action_types(view['turn']), view['turn']['reply'])
                self.assert_content_unconfirmed(project)

    def test_acknowledgment_does_not_confirm_an_older_revision(self):
        project = self.project()
        self.propose_content_site(project)
        row = self.briefs.latest(project)
        edited = deepcopy(row.brief)
        edited.prompt += '\nכותרת ראשית חדשה: לחם ואנשים'
        self.briefs.save(project_id=project, account_id=self.account_id, brief=edited,
                         expected_revision=row.revision)
        self.assertNotIn('approve_spec', self.action_types(self.say(project, 'מעולה')['turn']))
        self.assert_content_unconfirmed(project)

    def test_acknowledgment_does_not_attach_to_a_nonadjacent_proposal(self):
        project = self.project()
        self.propose_content_site(project)
        self.store.add_message(project_id=project, account_id=self.account_id, role='customer', content='רגע')
        self.assertNotIn('approve_spec', self.action_types(self.say(project, 'מעולה')['turn']))
        self.assert_content_unconfirmed(project)

    def test_acknowledgment_without_a_proposal_sets_no_sensitive_fields(self):
        project = self.project()
        self.assertNotIn('approve_spec', self.action_types(self.say(project, 'מעולה')['turn']))
        self.assert_content_unconfirmed(project)

    def test_acknowledgment_does_not_confirm_a_proposal_to_keep_records(self):
        project = self.project()
        turn = self.say(project, 'אני רוצה אתר למאפייה. האתר שומר שם וטלפון של המבקרים בטופס.')['turn']
        self.assertEqual(turn['interpretation']['confirm'], {'field': 'content_only', 'value': 'no'})
        self.say(project, 'מעולה')
        self.assert_content_unconfirmed(project)

    def test_acknowledgment_does_not_confirm_a_privacy_only_proposal(self):
        project = self.project()
        brief = HE.replace('האתר הוא אתר תוכן בלבד: רק מציג מידע, בלי טופס ובלי הזמנות באתר.',
                           'האתר בלי טופס. טופס הזמנה שנשמר אצלנו.')
        turn = self.say(project, brief)['turn']
        self.assertEqual(turn['interpretation']['confirm'], {'field': 'personal_data', 'value': 'no'})
        self.say(project, 'מעולה')
        self.assert_content_unconfirmed(project)
