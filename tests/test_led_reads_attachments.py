"""P3 of the owner's picture reading (2026-12-19, relayed by the orchestrating session): the led conversation reads what the customer attaches.

The owner: "הוא בכלל לא קורא את התמונה ומה יש בה ... לא ממוקד לדמות או למשהו, זה צריך להיות פתוח. פשוט שהמודל יקרא את זה, וזהו."

Every test drives the REAL ConversationSupervisor.turn with the model as the only stand-in (tests/test_led_conversation.LedModel: its raw JSON goes through
the real parser and validator, and the context it is given is the real `contextual_user`). The readings are the real records of image_reading.read_picture
(scripted vision reader); the attachment rows are what attachments.public() returns for them. The picture's bytes are never read in the turn, so no object
store is involved (the upload route that stores the reading is tests/test_image_reading_upload.py and, on PostgreSQL, tests/test_image_reading_pg.py).

  A  an attachment no longer drops the led turn to the old `owner` path: the model is called once, with the reading in its context
  B  a picture with no reading is said so by the platform, in the customer's language, whatever the model wrote; a read one adds nothing
  C  the section is bounded and a forged reading is not a reading
  D  every other flag and account is unchanged
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
import test_free_conversation as T  # noqa: E402
import test_led_conversation as L  # noqa: E402

from omni_prod import conversation_rehearsal as R  # noqa: E402
from omni_prod import image_reading as IR  # noqa: E402
from omni_prod.intake import model_led as ML  # noqa: E402
from omni_prod.pricing import OWNER_ACCOUNT_ID  # noqa: E402
from tests.shot_fix_support import png  # noqa: E402
from tests.test_image_reading import ANSWER, Scripted  # noqa: E402

PROJECT = 'prj_att'
OTHER = 'usr_notTheOwner0000000'
MESSAGE = L.SITE + ' בסגנון של התמונה הזאת'          # the owner's own words were "תבנה לי משהו בסגנון של המשחק הזה"; a site, so the led turn is not a game's


def reading_of(answer=ANSWER, error=None) -> dict:
    with mock.patch.dict(os.environ, {'OMNI_IMAGE_READING': 'on'}):
        return IR.read_picture(data=png(300, 200), account_id=OWNER_ACCOUNT_ID, project_id=PROJECT, reader=Scripted(answer=answer, error=error),
                               register=lambda r: None)


def attachment(reading=None, n=0, kind='image') -> dict:
    data = png(300 + n, 200)
    row = {'id': f'att_{n:032x}', 'kind': kind, 'mime': 'image/png', 'size_bytes': len(data), 'width': 300 + n, 'height': 200,
           'sha256': hashlib.sha256(data).hexdigest(), 'annotation': {'reading': reading} if reading else {},
           'analysis_state': 'ANALYZED' if reading else 'NOT_ANALYZED', 'created_at': 'now'}
    return {k: row[k] for k in ('id', 'kind', 'mime', 'size_bytes', 'width', 'height', 'sha256', 'annotation')}


def failed(code):
    from omni_prod import shot_fix as SF
    return reading_of(error=SF.ShotReadFailed(code, 'why'))


def turn(attachments, *, message=MESSAGE, account=OWNER_ACCOUNT_ID, flag='owner_led', lang='he', script=None):
    model = L.LedModel(script or (lambda n, m, led, b: L.reply('אני רואה כריכה של משחק וינטג׳ בפיקסלים. איזה סגנון תרצו לשמר?')))
    with T._env(flag, **L.ENV):
        sup = R._Supervisor(model)
        t = sup.turn(project_id=PROJECT, account_id=account, message=message, lang=lang, attachments=attachments)
    return t, model


class A_TheModelReadsIt(unittest.TestCase):
    def test_a_an_attachment_keeps_the_turn_led_and_the_reading_is_in_the_models_context(self):
        t, model = turn([attachment(reading_of())])
        self.assertEqual(len(model.calls), 1)                                   # the model was called: no fall through to the owner path
        self.assertTrue(getattr(t, 'led', False))
        led = model.leds[0]
        self.assertEqual([a['id'] for a in led['attachments']], [f'att_{0:032x}'])
        self.assertEqual(led['attachments'][0]['reading']['subject'], ANSWER['subject'])
        self.assertNotIn('not_read', led['attachments'][0])
        self.assertIn(ANSWER['subject'], model.calls[0])                        # and it is in the text the model reads, not only in a side channel
        self.assertEqual(t.questions, [])                                       # no catalog question about what the picture is

    def test_b_the_models_words_stand_and_the_platform_adds_only_the_note_of_the_save(self):
        t, _m = turn([attachment(reading_of())])
        self.assertTrue(t.reply.startswith('אני רואה כריכה של משחק וינטג׳'), t.reply)
        self.assertNotIn('לא הצלחתי לקרוא', t.reply)
        self.assertNotIn('מה יש בה', t.reply)                                    # the catalog's image_kind question is not asked

    def test_c_the_instruction_to_the_model_is_rule_10(self):
        self.assertIn(' 10. ATTACHMENTS', ML.LED_SYSTEM)
        self.assertIn('never pretend', ML.LED_SYSTEM)
        self.assertEqual(ML.LED_PROMPT_VERSION, 'intake-prompt/9-led-d')      # rule 11 came after rule 10 (9-led-c)

    def test_d_a_card_answer_still_falls_through(self):
        model = L.LedModel(lambda n, m, led, b: L.reply('x'))
        with T._env('owner_led', **L.ENV):
            sup = R._Supervisor(model)
            sup.turn(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, message=MESSAGE, lang='he')
            with self.assertLogs(level='WARNING') as logs:
                sup.turn(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, message='כן', answers={'image_use': 'as_is'}, lang='he',
                         attachments=[attachment(reading_of())])
        self.assertTrue(any('LED_FALLTHROUGH' in line and 'answers' in line for line in logs.output))


class A2_APictureAlone(unittest.TestCase):
    def test_m_a_picture_with_no_text_is_read_by_the_model_not_answered_with_the_fixed_text(self):
        t, model = turn([attachment(reading_of())], message='')
        self.assertEqual(len(model.calls), 1)
        self.assertTrue(getattr(t, 'led', False))
        self.assertEqual(model.leds[0]['attachments'][0]['reading']['subject'], ANSWER['subject'])
        self.assertTrue(t.reply.startswith('אני רואה כריכה של משחק וינטג׳'), t.reply)
        self.assertNotIn('עדיין אין ניתוח תמונה אוטומטי', t.reply)

    def test_n_a_picture_with_no_text_after_the_first_message_is_read_too(self):
        model = L.LedModel(lambda n, m, led, b: L.reply('הבנתי את הבקשה.') if n == 0 else L.reply('אני רואה כריכה של משחק וינטג׳ בפיקסלים.'))
        with T._env('owner_led', **L.ENV):
            sup = R._Supervisor(model)
            sup.turn(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, message=MESSAGE, lang='he')
            t = sup.turn(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, message='', lang='he', attachments=[attachment(reading_of())])
        self.assertEqual(len(model.calls), 2)
        self.assertNotIn('עדיין אין ניתוח תמונה אוטומטי', t.reply)
        self.assertEqual(model.leds[1]['attachments'][0]['reading']['subject'], ANSWER['subject'])

    def test_n2_the_picture_alone_is_still_bound_to_the_brief_as_before(self):
        row_image = attachment(reading_of())
        model = L.LedModel(lambda n, m, led, b: L.reply('הבנתי את הבקשה.') if n == 0 else L.reply('אני רואה כריכה של משחק וינטג׳.'))
        with T._env('owner_led', **L.ENV):
            sup = R._Supervisor(model)
            sup.turn(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, message=MESSAGE, lang='he')
            t = sup.turn(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, message='', lang='he', attachments=[row_image])
            brief = sup.briefs.latest(PROJECT).brief
        self.assertEqual(brief.assets['image']['sha256'], row_image['sha256'])
        self.assertEqual(t.brief_row.brief.assets['image']['id'], row_image['id'])

    def test_o_a_picture_alone_whose_reading_failed_says_so_in_the_platforms_words(self):
        t, model = turn([attachment(failed('cap'))], message='')
        self.assertEqual(len(model.calls), 1)
        self.assertIn('לא הצלחתי לקרוא את התמונה', t.reply)

    def alone_with(self, during=None):
        model = L.LedModel(lambda n, m, led, b: L.reply('אני רואה כריכה של משחק וינטג׳.'))
        with T._env('owner_led', **L.ENV):
            sup = R._Supervisor(model)
            sup.turn(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, message=MESSAGE, lang='he')
            before = len(model.calls)
            with (during(sup) if during else mock.MagicMock()):
                t = sup.turn(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, message='', lang='he', attachments=[attachment(reading_of())])
            stored = [m for m in sup.store.messages_for(PROJECT, limit=50) if m['role'] == 'assistant'][-1]
        return t, model, before, stored

    def test_p0_at_the_conversations_cost_cap_a_picture_alone_says_the_cap_and_calls_nothing(self):
        from omni_prod.intake import free_conversation as FC

        t, model, before, stored = self.alone_with(lambda sup: mock.patch.object(ML, 'led_bound', side_effect=FC.CallBoundExceeded('led cap')))
        self.assertEqual(len(model.calls), before)                                 # no call was made
        self.assertNotIn('המודל לא ענה', t.reply)
        self.assertTrue(ML.say(ML.CAP_SAID, 'he') in t.reply or ML.say(ML.CAP_NO_SUMMARY, 'he') in t.reply, t.reply)    # as a text turn: the summary when the request names one
        self.assertTrue(((stored.get('interpretation') or {}).get('led') or {}).get('capped'))
        self.assertEqual((stored.get('interpretation') or {}).get('limit'), {'kind': 'budget', 'source': 'led_cap'})       # stored: the conversation is closed

    def test_p1_a_closed_conversation_says_so_and_stores_the_limit(self):
        t, model, before, stored = self.alone_with(lambda sup: mock.patch.object(type(sup), '_closed', lambda self_, project_id: 'turns'))
        self.assertEqual(len(model.calls), before)
        self.assertNotIn('המודל לא ענה', t.reply)
        self.assertEqual(((stored.get('interpretation') or {}).get('limit') or {}).get('kind'), 'turns')

    def test_p2_a_daily_pause_is_said_and_stored_the_same_way(self):
        t, model, before, stored = self.alone_with(lambda sup: mock.patch.object(type(sup), '_closed', lambda self_, project_id: 'daily'))
        self.assertEqual(len(model.calls), before)
        self.assertNotIn('המודל לא ענה', t.reply)
        self.assertEqual(((stored.get('interpretation') or {}).get('limit') or {}).get('kind'), 'daily')

    def test_p3_more_than_one_picture_is_said_in_the_plural(self):
        note = ML.unread_note([attachment(reading_of(), n=0), attachment(failed('cap'), n=1)], 'he')
        self.assertIn('לא הצלחתי לקרוא את כל התמונות', note)
        self.assertNotIn('את התמונה (', note)
        self.assertIn('לא הצלחתי לקרוא את התמונה (', ML.unread_note([attachment(failed('cap'))], 'he'))
        for lang in ('he', 'en', 'ar'):
            self.assertTrue(ML.UNREAD_NOTE_MANY[lang] and '{why}' in ML.UNREAD_NOTE_MANY[lang])

    def test_p_a_picture_alone_in_the_other_flags_is_the_old_fixed_text(self):
        for flag, account in (('owner', OWNER_ACCOUNT_ID), ('owner_led', OTHER)):
            with self.subTest(flag=flag):
                t, model = turn([attachment(reading_of())], message='', flag=flag, account=account)
                self.assertEqual(model.calls, [])
                self.assertIn('עדיין אין ניתוח תמונה אוטומטי', t.reply)


class B_APictureThatWasNotReadIsSaidSo(unittest.TestCase):
    CLAIMS = staticmethod(lambda n, m, led, b: L.reply('כן, אני רואה את התמונה: דמות בכובע אדום על גבעה ירוקה.'))    # a model that pretends

    def test_e_each_reason_is_said_in_the_customers_words_after_the_models_reply(self):
        for code in ('not_connected', 'cap', 'busy', 'unreadable', 'protected'):
            with self.subTest(code=code):
                t, model = turn([attachment(failed(code))], script=self.CLAIMS)
                self.assertEqual(model.leds[0]['attachments'][0]['not_read'], code)
                self.assertTrue(t.reply.startswith('כן, אני רואה את התמונה'))
                self.assertIn('לא הצלחתי לקרוא את התמונה', t.reply)            # whatever the model claimed, the platform says it was not read
                self.assertIn(ML.UNREAD_WHY['he'][code], t.reply)

    def test_f_no_reading_at_all_and_a_reading_still_pending_are_not_a_look(self):
        for row, why in ((attachment(None), 'no_reading'), (attachment({**reading_of(), 'status': 'pending'}), 'pending')):
            with self.subTest(why=why):
                t, model = turn([row], script=self.CLAIMS)
                self.assertEqual(model.leds[0]['attachments'][0]['not_read'], why)
                self.assertIn('לא הצלחתי לקרוא את התמונה', t.reply)

    def test_g_every_language_has_its_sentence(self):
        for lang, words in (('en', 'I could not read the picture'), ('ar', 'لم أتمكن من قراءة الصورة'), ('he', 'לא הצלחתי לקרוא את התמונה')):
            with self.subTest(lang=lang):
                t, _m = turn([attachment(failed('cap'))], lang=lang, script=self.CLAIMS)
                self.assertIn(words, t.reply)
        self.assertEqual(set(ML.UNREAD_NOTE), {'he', 'en', 'ar'})
        for lang in ML.UNREAD_WHY:
            self.assertEqual(set(ML.UNREAD_WHY[lang]), {'no_reading', 'pending', 'not_connected', 'cap', 'busy', 'unreadable', 'protected', 'unknown', 'over_limit'})

    def test_h_two_pictures_one_read_and_one_not_say_so_for_the_one_that_was_not(self):
        t, model = turn([attachment(reading_of(), n=0), attachment(failed('busy'), n=1)], script=self.CLAIMS)
        facts = model.leds[0]['attachments']
        self.assertEqual(['reading' in f for f in facts], [True, False])
        self.assertIn(ML.UNREAD_WHY['he']['busy'], t.reply)


class C_BoundedAndHonest(unittest.TestCase):
    def test_i_at_most_three_pictures_and_a_long_description_is_cut(self):
        rows = [attachment(reading_of(), n=i) for i in range(5)]
        long = reading_of()
        long['description'] = {**long['description'], 'subject': 'x' * 400, 'style': 'y' * 300, 'layout': 'z' * 400}
        fact = ML.attachment_facts([attachment(long)])[0]
        self.assertLessEqual(len(json.dumps(fact['reading'], ensure_ascii=False)), ML.ATTACH_FIELD_CHARS)

    def test_i2_pictures_beyond_the_bound_are_listed_as_not_read_and_the_note_says_so(self):
        rows = [attachment(reading_of(), n=i) for i in range(5)]
        facts = ML.attachment_facts(rows)
        self.assertEqual(len(facts), 5)
        self.assertEqual(['reading' in f for f in facts], [True, True, True, False, False])
        self.assertEqual([f.get('not_read') for f in facts[3:]], ['over_limit', 'over_limit'])
        self.assertEqual(len(ML.attachment_facts([attachment(reading_of(), n=i) for i in range(25)])), ML.ATTACH_LISTED)
        t, model = turn(rows)
        self.assertEqual([f.get('not_read') for f in model.leds[0]['attachments'][3:]], ['over_limit', 'over_limit'])
        self.assertIn(ML.UNREAD_WHY['he']['over_limit'], t.reply)
        self.assertEqual(ML.unread_note([attachment(failed('cap'), n=0), attachment(failed('cap'), n=1), attachment(failed('busy'), n=2)], 'en').count(';'), 1)

    def test_j_a_forged_or_empty_reading_is_not_a_reading(self):
        for forged in ({'schema': IR.SCHEMA, 'status': 'read'}, {'schema': IR.SCHEMA, 'status': 'read', 'description': {}},
                       {'schema': 'other/1', 'status': 'read', 'description': {'subject': 'a cat'}}, 'a long text', 5):
            with self.subTest(forged=forged):
                row = attachment(None)
                row['annotation'] = {'reading': forged}
                fact = ML.attachment_facts([row])[0]
                self.assertNotIn('reading', fact)
                self.assertIn('not_read', fact)
        self.assertEqual(ML.unread_note([], 'he'), '')
        self.assertEqual(ML.unread_note([attachment(reading_of())], 'he'), '')


class D_NothingElseMoves(unittest.TestCase):
    def test_k_another_account_and_the_other_flags_get_no_attachments_section_and_no_note(self):
        for flag, account in (('owner_led', OTHER), ('owner', OWNER_ACCOUNT_ID), ('off', OWNER_ACCOUNT_ID)):
            with self.subTest(flag=flag, account=account):
                t, model = turn([attachment(failed('cap'))], flag=flag, account=account)
                self.assertFalse(getattr(t, 'led', False))
                self.assertNotIn('לא הצלחתי לקרוא את התמונה', t.reply)
                self.assertTrue(all(led is None or 'attachments' not in led for led in model.leds))

    def test_l_a_turn_with_no_attachment_has_no_attachments_key(self):
        t, model = turn([])
        self.assertNotIn('attachments', model.leds[0])


if __name__ == '__main__':
    unittest.main()
