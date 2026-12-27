"""The owner's uploaded picture, read once (2026-12-17, docs/design/model_led_phase2_2026-12-17.md section 9, P1 and P2).

The real code: the gate, the preparation (shot_fix.shrink + game_studio_art.strip_photo), the real B.quote, the real worker gate
(reservation_worker.execute_reservation) and the real attachment validation. The only doubles are the model (a scripted reader, as
tests/shot_fix_support.Reader) and, in the worker and the upload route, the reservation service and the repository. The same code
on real PostgreSQL, with the provider's transport as the only double, is tests/test_image_reading_pg.py. No call is made and nothing is spent."""
from __future__ import annotations

import io
import json
import os
import unittest
from decimal import Decimal
from unittest import mock

from PIL import Image

from omni_prod import attachments as A
from omni_prod import image_reading as IR
from omni_prod import shot_fix as SF
from omni_prod.intake import budget as B
from omni_prod.intake import reservation_worker as RW
from omni_prod.pricing import OWNER_ACCOUNT_ID
from tests.shot_fix_support import png

ANSWER = {'subject': 'a retro game box: a small figure in a red cap on a green hill', 'style': 'flat 8-bit pixel art',
          'colours': ['red', 'green', 'sky blue'], 'layout': 'title on top, the figure centred, a border around'}
OTHER = 'usr_someoneelse'


def on(**extra):
    return mock.patch.dict(os.environ, {'OMNI_IMAGE_READING': 'on', **extra})


def with_exif(width=64, height=48) -> bytes:
    img = Image.new('RGB', (width, height), (10, 120, 200))
    exif = Image.Exif()
    exif[0x010F] = 'ACME-CAMERA'                      # Make
    exif[0x0132] = '2026:12:17 10:00:00'               # DateTime
    out = io.BytesIO()
    img.save(out, 'JPEG', exif=exif)
    return out.getvalue()


class Scripted:
    """The model: keeps what it was given, answers what it is told to."""
    name, model, cost_state, reservation_id = 'scripted', 'test-vision-model', 'CONFIRMED', 'irs_test'
    actual_usd, quoted_usd = Decimal('0.0123'), Decimal('0.05')

    def __init__(self, answer=ANSWER, error=None, log=None):
        self.answer, self.error, self.calls, self.log = answer, error, [], log if log is not None else []

    def read(self, **kw):
        self.log.append('read')
        self.calls.append(kw)
        if self.error:
            raise self.error
        return json.loads(json.dumps(self.answer))


class TheGate(unittest.TestCase):
    def test_off_is_the_default_and_a_wrong_value_raises_for_everyone(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(IR.mode(), 'off')
            self.assertFalse(IR.allowed(OWNER_ACCOUNT_ID))
        for value in ('yes', '1', 'owner', ''.join(['O', 'N', 'N'])):
            with self.subTest(value=value), mock.patch.dict(os.environ, {'OMNI_IMAGE_READING': value}):
                with self.assertRaises(ValueError):
                    IR.mode()
                with self.assertRaises(ValueError):
                    IR.allowed(OTHER)

    def test_on_is_the_owners_account_only(self):
        with on():
            self.assertTrue(IR.allowed(OWNER_ACCOUNT_ID))
            self.assertFalse(IR.allowed(OTHER))
            self.assertFalse(IR.allowed(None))

    def test_a_picture_of_another_account_is_not_read_sent_or_recorded(self):
        reader, registered = Scripted(), []
        with on():
            out = IR.read_picture(data=png(200, 100), account_id=OTHER, project_id='prj_1', reader=reader, register=registered.append)
        self.assertIsNone(out)
        self.assertEqual((reader.calls, registered), ([], []))

    def test_the_flag_off_reads_nothing_even_for_the_owner(self):
        reader = Scripted()
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(IR.read_picture(data=png(200, 100), account_id=OWNER_ACCOUNT_ID, project_id='prj_1', reader=reader,
                                              register=lambda r: None))
        self.assertEqual(reader.calls, [])

    def test_the_owner_has_no_project_or_daily_limit_on_reading_his_pictures(self):
        from omni_prod.pricing import FOUNDER_SAFETY_BUILD_USD
        sup = mock.Mock(reservations=object(), enqueue=lambda rid: None)
        with on(OMNI_IMAGE_READING_PROJECT_USD='0.50', OMNI_INTAKE_DAILY_BUDGET_USD='5'):
            r = IR.reader_for(sup, account_id=OWNER_ACCOUNT_ID, project_id='p', sha256='a' * 64)
            self.assertEqual((r.caps.project_usd, r.caps.daily_usd), (FOUNDER_SAFETY_BUILD_USD, FOUNDER_SAFETY_BUILD_USD))
            other = IR.reader_for(sup, account_id='usr_somebody_else', project_id='p', sha256='a' * 64)
            self.assertEqual((other.caps.project_usd, other.caps.daily_usd), (Decimal('0.50'), Decimal('5')))

    def test_the_reader_of_a_host_with_the_flag_off_or_no_cap_says_not_connected(self):
        sup = mock.Mock(reservations=object(), enqueue=lambda rid: None)
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertIsInstance(IR.reader_for(sup, account_id=OWNER_ACCOUNT_ID, project_id='p', sha256='a' * 64), IR.NotConnected)
        with on():                                                   # on, but the owner set no cap: spend has no default
            os.environ.pop('OMNI_IMAGE_READING_PROJECT_USD', None)
            self.assertIsInstance(IR.reader_for(sup, account_id=OWNER_ACCOUNT_ID, project_id='p', sha256='a' * 64), IR.NotConnected)
        with on(OMNI_IMAGE_READING_PROJECT_USD='0.50'):
            r = IR.reader_for(sup, account_id=OWNER_ACCOUNT_ID, project_id='p', sha256='a' * 64)
            self.assertIsInstance(r, IR.Reader)
            self.assertEqual((r.task, r.purpose, r.request_key), ('image_reading', 'image-read', 'a' * 64))
        for bad in ('abc', '-1', 'nan'):
            with self.subTest(cap=bad), on(OMNI_IMAGE_READING_PROJECT_USD=bad), self.assertRaises(ValueError):
                IR.reader_for(sup, account_id=OWNER_ACCOUNT_ID, project_id='p', sha256='a' * 64)
        with on(OMNI_IMAGE_READING_PROJECT_USD='0.50', OMNI_IMAGE_READING_WAIT_SECONDS='soon'), self.assertRaises(ValueError):
            IR.reader_for(sup, account_id=OWNER_ACCOUNT_ID, project_id='p', sha256='a' * 64)


class WhatLeavesTheMachine(unittest.TestCase):
    def read(self, data, **kw):
        log, reader = [], Scripted(log=kw.pop('log', None) or [])
        with on():
            out = IR.read_picture(data=data, account_id=OWNER_ACCOUNT_ID, project_id='prj_1', reader=reader,
                                  register=kw.get('register', lambda r: reader.log.append('register')))
        return out, reader

    def test_the_consent_is_registered_before_the_picture_is_sent(self):
        out, reader = self.read(png(200, 100))
        self.assertEqual(reader.log, ['register', 'read'])
        self.assertEqual(out['status'], 'read')
        self.assertIn(OWNER_ACCOUNT_ID, out['consent'])

    def test_a_consent_that_cannot_be_registered_stops_the_read(self):
        def refuse(_):
            raise RuntimeError('database down')
        out, reader = self.read(png(200, 100), register=refuse)
        self.assertEqual(reader.calls, [])
        self.assertEqual((out['status'], out['code']), ('failed', 'not_connected'))

    def test_the_metadata_is_gone_from_what_is_sent_and_the_digests_say_so(self):
        original = with_exif()
        self.assertIn(b'ACME-CAMERA', original)
        out, reader = self.read(original)
        sent = reader.calls[0]['image']
        self.assertNotIn(b'ACME-CAMERA', sent)
        with Image.open(io.BytesIO(sent)) as im:
            self.assertEqual(dict(im.getexif()), {})
            self.assertEqual(im.format, 'PNG')
        import hashlib
        self.assertEqual(out['sent_sha256'], hashlib.sha256(sent).hexdigest())
        self.assertEqual(out['sha256'], hashlib.sha256(original).hexdigest())
        self.assertNotEqual(out['sha256'], out['sent_sha256'])

    def test_a_large_picture_is_bounded_before_it_is_sent(self):
        out, reader = self.read(png(3000, 1800))
        with Image.open(io.BytesIO(reader.calls[0]['image'])) as im:
            self.assertLessEqual(max(im.size), SF.MAX_SIDE)

    def test_what_is_not_a_picture_is_not_sent_and_says_why(self):
        out, reader = self.read(b'not an image at all, just bytes' * 20)
        self.assertEqual(reader.calls, [])
        self.assertEqual((out['status'], out['code']), ('failed', 'unreadable'))

    def test_the_instruction_forbids_names_and_the_user_text_carries_no_customer_words(self):
        out, reader = self.read(png(200, 100))
        call = reader.calls[0]
        self.assertIn('never identify', call['system'].replace('describe, never identify', 'never identify'))
        self.assertIn('brand', call['system'])
        self.assertEqual(call['user'], IR.USER)
        self.assertEqual(call['max_tokens'], IR.MAX_TOKENS)


class TheAnswerIsBounded(unittest.TestCase):
    def test_only_the_four_fields_survive_each_clipped(self):
        d = IR.description_of({**ANSWER, 'subject': 'x ' * 900, 'colours': ['c' * 99] * 30, 'name': 'Mario', 'brand': 'Nintendo'})
        self.assertEqual(set(d), {'subject', 'style', 'colours', 'layout'})
        self.assertLessEqual(len(d['subject']), IR.MAX_SUBJECT)
        self.assertEqual(len(d['colours']), IR.MAX_COLOURS)
        self.assertTrue(all(len(c) <= IR.MAX_COLOUR for c in d['colours']))

    def test_an_answer_without_a_subject_or_not_an_object_or_cannot_tell_is_a_failure_not_an_empty_reading(self):
        for raw in ({}, {'subject': '   '}, {'subject': 5}, [], 'a long text', None, {'cannot_tell': 'too dark'}):
            with self.subTest(raw=raw):
                with self.assertRaises(SF.ShotReadFailed) as ctx:
                    IR.description_of(raw)
                self.assertEqual(ctx.exception.code, 'unreadable')

    def test_a_description_that_names_a_protected_work_or_character_is_refused_with_its_code(self):
        for subject in ('a retro game box: Mario and Luigi jump over a green pipe', 'Pikachu from Pokemon on a yellow background'):
            with self.subTest(subject=subject):
                with self.assertRaises(SF.ShotReadFailed) as ctx:
                    IR.description_of({**ANSWER, 'subject': subject})
                self.assertEqual(ctx.exception.code, 'protected')
                reader = Scripted(answer={**ANSWER, 'subject': subject})
                with on():
                    out = IR.read_picture(data=png(200, 100), account_id=OWNER_ACCOUNT_ID, project_id='p', reader=reader,
                                          register=lambda r: None)
                self.assertEqual((out['status'], out['code']), ('failed', 'protected'))
                self.assertFalse(IR.saw(out))
                self.assertNotIn('description', out)
        # review of 6aa259e: ordinary descriptions that hold a request-like phrase are NOT refused (only names are)
        for subject in ('a small plumber-like figure in a red cap on a green hill', 'a smiling cartoon face of a cat', 'a logo of a coffee cup',
                        'a copy of an old book', 'the voice of the crowd as speech bubbles', 'a superhero in a red cape'):
            with self.subTest(ordinary=subject):
                self.assertEqual(IR.description_of({**ANSWER, 'subject': subject})['subject'], subject)
        with self.assertRaises(SF.ShotReadFailed) as ctx:
            IR.description_of({**ANSWER, 'subject': 'a game screen showing Mario jumping'})
        self.assertEqual(ctx.exception.code, 'protected')
        self.assertIn('mario', ctx.exception.detail)
        self.assertNotIn('names a protected work', ctx.exception.detail)

    def test_the_reader_counts_released_reservations_into_its_key_and_stops_at_the_bound(self):
        svc = mock.Mock()
        svc.released_with_prefix.return_value = IR.MAX_RELEASED
        reader = IR.Reader(svc, lambda rid: None, account_id='usr_a', project_id='prj_1', request_key='a' * 64, caps=mock.Mock(), wait_seconds=1)
        with self.assertRaises(SF.ShotReadFailed) as ctx:
            reader.read(system='s', user='u', image=b'x')
        self.assertEqual(ctx.exception.code, 'busy')
        self.assertEqual(svc.released_with_prefix.call_args.args[0], 'image_reading:usr_a:prj_1:' + 'a' * 64 + ':')
        svc.released_with_prefix.side_effect = RuntimeError('db down')
        with self.assertRaises(SF.ShotReadFailed) as ctx:
            reader.read(system='s', user='u', image=b'x')
        self.assertEqual(ctx.exception.code, 'not_connected')

    def test_a_failure_is_a_named_code_and_never_a_sight(self):
        wanted = {'not_connected': 'not_connected', 'protected': 'protected', 'cap': 'cap', 'daily': 'cap', 'busy': 'busy', 'late': 'busy', 'unreadable': 'unreadable',
                  'invalid_answer': 'unreadable', 'something_new': 'unreadable'}
        for raised, code in wanted.items():
            with self.subTest(raised=raised):
                reader = Scripted(error=SF.ShotReadFailed(raised, 'why'))
                with on():
                    out = IR.read_picture(data=png(200, 100), account_id=OWNER_ACCOUNT_ID, project_id='p', reader=reader,
                                          register=lambda r: None)
                self.assertEqual((out['status'], out['code']), ('failed', code))
                self.assertIn(code, IR.CODES)
                self.assertFalse(IR.saw(out))
                self.assertNotIn('description', out)

    def test_an_unexpected_error_is_a_failure_with_its_type(self):
        with on():
            out = IR.read_picture(data=png(200, 100), account_id=OWNER_ACCOUNT_ID, project_id='p', reader=Scripted(error=KeyError('x')),
                                  register=lambda r: None)
        self.assertEqual((out['status'], out['code'], out['detail']), ('failed', 'unreadable', 'KeyError'))

    def test_saw_is_true_for_a_read_record_with_a_description_and_nothing_else(self):
        with on():
            ok = IR.read_picture(data=png(200, 100), account_id=OWNER_ACCOUNT_ID, project_id='p', reader=Scripted(), register=lambda r: None)
        self.assertTrue(IR.saw(ok))
        for bad in (None, {}, 'saw it', {**ok, 'status': 'pending'}, {**ok, 'status': 'failed'}, {**ok, 'schema': 'other/1'},
                    {**ok, 'description': {}}, {**ok, 'description': None}, {**ok, 'description': {'subject': ''}}):
            with self.subTest(bad=bad):
                self.assertFalse(IR.saw(bad))

    def test_the_cost_is_the_measured_one_or_none_never_zero(self):
        with on():
            out = IR.read_picture(data=png(200, 100), account_id=OWNER_ACCOUNT_ID, project_id='p', reader=Scripted(), register=lambda r: None)
            blank = Scripted()
            blank.actual_usd = blank.quoted_usd = blank.cost_state = None
            unknown = IR.read_picture(data=png(200, 100), account_id=OWNER_ACCOUNT_ID, project_id='p', reader=blank, register=lambda r: None)
        self.assertEqual((out['cost_measured'], out['provider_cost_usd']), (True, '0.0123'))
        self.assertEqual((unknown['cost_measured'], unknown['provider_cost_usd']), (False, None))


class TheTaskIsWiredLikeTheScreenshotFix(unittest.TestCase):
    def test_a_task_a_class_a_scope_and_a_cost_action_of_its_own(self):
        from omni_prod import owner_costs
        from omni_prod.intelligence.task_policy import TASK_CLASSES, VISION_FIX_DENY, VISION_FIX_STATION, eligible
        self.assertEqual(IR.TASK, 'image_reading')
        self.assertIn(IR.TASK, RW.RESERVED_TASKS)
        self.assertIn(IR.TASK, RW.IMAGE_TASKS)
        self.assertIn(IR.PURPOSE, B.PURPOSES)
        self.assertIn(IR.TASK, owner_costs.ACTION_TYPES)
        self.assertIn(IR.TASK, owner_costs.INTAKE_TASK_ACTIONS)
        tc = TASK_CLASSES[IR.TASK]
        self.assertEqual((tc.prefer_models, tc.deny_models, tc.preferred_floor, tc.mandatory_floor),
                         (VISION_FIX_STATION, VISION_FIX_DENY, 85, 70))
        for model in VISION_FIX_DENY:
            self.assertFalse(eligible(IR.TASK, model_id=model, quality=100))

    def test_the_screenshot_fix_reader_is_unchanged(self):
        self.assertEqual((SF.ReservedShotReader.task, SF.ReservedShotReader.purpose), ('screenshot_fix', 'shot-fix'))
        self.assertEqual((IR.Reader.task, IR.Reader.purpose), ('image_reading', 'image-read'))

    def test_the_real_quote_prices_one_image_on_the_vision_station_only(self):
        env = {k: v for k, v in os.environ.items() if k not in ('OMNI_INTAKE_ALLOWED_MODELS', 'OMNI_INTAKE_PROVIDER', 'OMNI_MODEL_CATALOG_JSON')}
        env['OMNI_INTAKE_ALLOWED_MODELS'] = 'gpt-6.1-sol,gemini-3.8-flash,claude-sonnet-5-5'
        with mock.patch.dict(os.environ, env, clear=True):
            quote = B.quote(system=IR.SYSTEM, user=IR.USER, max_tokens=IR.MAX_TOKENS, task=IR.TASK, images=1, routed_only=True)
        models = sorted(m['model'] for m in quote.envelope['models'])
        self.assertEqual(models, ['gemini-3.8-flash', 'gpt-6.1-sol'])           # never the conversation agent's model
        self.assertEqual(quote.envelope['task'], 'image_reading')
        self.assertGreater(quote.amount_usd, Decimal(0))
        self.assertTrue(all(m['input_tokens_bound'] >= 3000 for m in quote.envelope['models']))      # the image is in the bound


class TheWorkerGate(unittest.TestCase):
    """The real execute_reservation up to the point where the provider would be called: only the reservation service is a double
    (the real one is in the PostgreSQL test)."""

    def run_worker(self, payload, env, task='image_reading'):
        r = mock.Mock(id='rsv_1', quoted_usd=Decimal('0.05'), quote={'task': task, 'allowed_models': ['gpt-6.1-sol']})
        svc = mock.Mock()
        svc.claim.return_value, svc.payload.return_value = r, payload
        with mock.patch.object(B, 'ReservationService', return_value=svc), mock.patch.dict(os.environ, env, clear=True):
            try:
                out = RW.execute_reservation(object(), 'rsv_1', gateway_factory=mock.Mock(side_effect=AssertionError('no provider here')))
                error = None
            except ValueError as exc:
                out, error = None, exc
        return out, error, svc

    PAYLOAD = {'system': 's', 'user': 'u', 'max_tokens': 700, 'task': 'image_reading', 'images_b64': ['aGk=']}

    def test_a_host_with_the_flag_off_gives_the_money_back_before_any_call(self):
        out, _, svc = self.run_worker(self.PAYLOAD, {})
        self.assertEqual(out['state'], B.RELEASED)
        self.assertIn('OMNI_IMAGE_READING is off', svc.release.call_args.kwargs['reason'])
        self.assertTrue(svc.release.call_args.kwargs['reason'].startswith('blocked by policy'))
        svc.mark_executing.assert_not_called()

    def test_an_unknown_flag_value_is_loud_and_the_money_is_given_back_first(self):
        out, error, svc = self.run_worker(self.PAYLOAD, {'OMNI_IMAGE_READING': 'maybe'})
        self.assertIsNotNone(error)
        svc.release.assert_called_once()
        svc.mark_executing.assert_not_called()

    def test_a_reading_with_no_image_is_released_not_sent(self):
        out, _, svc = self.run_worker({**self.PAYLOAD, 'images_b64': None}, {'OMNI_IMAGE_READING': 'on'})
        self.assertEqual((out['state'], out['error']), (B.RELEASED, 'image missing'))
        svc.mark_executing.assert_not_called()

    def test_two_images_or_an_undecodable_one_are_released(self):
        for images in (['aGk=', 'aGk='], ['***not base64***']):
            with self.subTest(images=images):
                out, _, svc = self.run_worker({**self.PAYLOAD, 'images_b64': images}, {'OMNI_IMAGE_READING': 'on'})
                self.assertEqual(out['state'], B.RELEASED)
                svc.mark_executing.assert_not_called()

    def test_images_on_a_task_that_was_not_quoted_for_them_are_still_released(self):
        out, _, svc = self.run_worker({**self.PAYLOAD, 'task': 'conversation'}, {}, task='conversation')
        self.assertEqual((out['state'], out['error']), (B.RELEASED, 'images not quoted'))


if __name__ == '__main__':
    unittest.main()
