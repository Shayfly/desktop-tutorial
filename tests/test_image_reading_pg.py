"""The owner's uploaded picture, read once, on REAL PostgreSQL (2026-12-17, P1 and P2 of docs/design/model_led_phase2_2026-12-17.md).

Real migrations, the real ReservationService, the real execute_reservation (claim -> EXECUTING -> one call -> meter -> settle), the real
RoutedModelGateway, the real attachment table and the real image_reading.read_attachment. The only doubles: the provider's HTTP transport
behind the gateway (it records what it was given and answers a description) and the object store's bytes (a dict). No paid call.
Skipped, reported, without PostgreSQL (M4D2_DATABASE_URL)."""
from __future__ import annotations

import hashlib
import io
import json
import os
import unittest
import uuid
from types import SimpleNamespace
from unittest import mock

from PIL import Image

from omni_prod import attachments as A
from omni_prod import image_reading as IR
from omni_prod import shot_fix as SF
from omni_prod.intake import budget as B
from omni_prod.intake import reservation_worker as RW
from omni_prod.pricing import OWNER_ACCOUNT_ID
from tests.shot_fix_support import png
from tests.test_image_reading import ANSWER, with_exif
from tests.test_shot_fix_pg import DATABASE_URL, ROOT, Objects, Transport, gateway_with

ENV = {'OMNI_INTAKE_MODEL': '1', 'OMNI_INTAKE_VIA_WORKER': '1', 'OMNI_ZERO_COST_MODE': '0', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '1',
       'OMNI_INTAKE_MODEL_BUDGET_USD': '0.15', 'OMNI_INTAKE_DAILY_BUDGET_USD': '5', 'GEMINI_API_KEY': 'test-only-not-a-key',
       'OMNI_IMAGE_READING': 'on', 'OMNI_IMAGE_READING_PROJECT_USD': '1.00', 'OMNI_IMAGE_READING_WAIT_SECONDS': '5'}


class PG(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not DATABASE_URL:
            raise unittest.SkipTest('BLOCKED: M4D2_DATABASE_URL (real PostgreSQL) not configured')
        try:
            import psycopg
            cls.admin = psycopg.connect(DATABASE_URL, autocommit=True, connect_timeout=5)
        except Exception as exc:
            raise unittest.SkipTest(f'BLOCKED: PostgreSQL unreachable ({type(exc).__name__})')
        from omni_prod.db import DatabasePool
        from omni_prod.migration_runner import apply_migrations
        from omni_prod.migrations import discover_migrations
        cls.dbname = f'ir_{uuid.uuid4().hex[:10]}'
        cls.admin.execute(f'CREATE DATABASE {cls.dbname}')
        cls.url = DATABASE_URL.rsplit('/', 1)[0] + '/' + cls.dbname
        with psycopg.connect(cls.url) as conn:
            apply_migrations(conn, discover_migrations(ROOT / 'infra' / 'postgres'))
        cls.pool = DatabasePool(cls.url, max_size=20, timeout_seconds=30)
        cls.svc = B.ReservationService(cls.pool)

    @classmethod
    def tearDownClass(cls):
        cls.pool.close()
        cls.admin.execute(f'DROP DATABASE IF EXISTS {cls.dbname} WITH (FORCE)')
        cls.admin.close()

    def setUp(self):
        patcher = mock.patch.dict(os.environ, ENV)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.project = f'prj_{uuid.uuid4().hex[:8]}'
        self.objects, self.transport = Objects(), Transport(doc=ANSWER)
        Transport.calls = []
        self.repo = A.AttachmentRepository(self.pool, self.objects)
        self.sup = SimpleNamespace(reservations=self.svc, enqueue=self.enqueue)

    def sql(self, q, args=()):
        with self.pool.connection() as conn:
            with conn.transaction():
                cur = conn.execute(q, args)
                return cur.fetchall() if cur.description else None

    def enqueue(self, reservation_id):
        RW.execute_reservation(self.pool, reservation_id, gateway_factory=gateway_with(self.transport))

    def upload(self, data, account=OWNER_ACCOUNT_ID, project=None, kind='image'):
        project = project or self.project
        row = self.repo.create(project_id=project, account_id=account, kind=kind, data=data)
        record = IR.read_attachment(self.repo, row, data, account_id=account, project_id=project, supervisor=self.sup)
        return row, record, self.repo.get(project_id=project, account_id=account, attachment_id=row['id'])

    # ------------------------------------------------------------------------------------------------------------
    def test_the_owners_picture_is_read_once_stored_on_the_attachment_and_sent_without_its_metadata(self):
        data = with_exif(1800, 1200)
        row, record, stored = self.upload(data)
        self.assertTrue(IR.saw(record), record)
        self.assertEqual(len(Transport.calls), 1)                                         # one call: the reservation IS the call
        sent = Transport.calls[0]['images']
        self.assertEqual(len(sent), 1)
        self.assertNotIn(b'ACME-CAMERA', sent[0])
        with Image.open(io.BytesIO(sent[0])) as im:
            self.assertEqual((dict(im.getexif()), im.format), ({}, 'PNG'))
        self.assertEqual(hashlib.sha256(sent[0]).hexdigest(), record['sent_sha256'])
        self.assertEqual((stored['analysis_state'], stored['annotation']['reading']), ('ANALYZED', record))
        self.assertEqual(record['description'], IR.description_of(ANSWER))
        self.assertEqual(record['sha256'], row['sha256'])
        self.assertIn(record['model'], ('gemini-3.1-flash-lite', 'gemini-3.5-flash-lite'))

    def test_the_reading_is_reserved_under_its_own_scope_and_task_and_is_not_a_turn(self):
        _, record, _ = self.upload(png(900, 600))
        rid = record['reservation_id']
        scopes = [r[0] for r in self.sql('SELECT scope FROM intake_reservation_scopes WHERE reservation_id = %s', (rid,))]
        self.assertIn(f'image-read:{OWNER_ACCOUNT_ID}:{self.project}', scopes)
        self.assertNotIn(f'project:{OWNER_ACCOUNT_ID}:{self.project}', scopes)
        state, task, quote = self.sql('SELECT state, quote->>\'task\', quote FROM intake_reservations WHERE id = %s', (rid,))[0]
        self.assertEqual((state, task), ('SETTLED', 'image_reading'))
        self.assertNotIn('turn_cap', quote)
        usage = self.svc.conversation_usage(f'project:{OWNER_ACCOUNT_ID}:{self.project}')
        self.assertEqual((usage['settled_usd'], usage['held_usd'], usage['turns']), ('0', '0', 0))
        self.assertEqual(self.svc.conversation_usage(f'image-read:{OWNER_ACCOUNT_ID}:{self.project}')['turns'], 1)
        self.assertEqual(Transport.calls[0]['user'], IR.USER)

    def test_the_same_picture_uploaded_again_is_one_reservation_and_one_call(self):
        data = png(700, 500)
        _, first, _ = self.upload(data)
        _, second, stored = self.upload(data)
        self.assertEqual(len(Transport.calls), 1)
        self.assertTrue(second['reused'])
        self.assertTrue(IR.saw(stored['annotation']['reading']))
        n = self.sql('SELECT count(*) FROM intake_reservations WHERE account_id = %s AND project_id = %s', (OWNER_ACCOUNT_ID, self.project))[0][0]
        self.assertEqual(n, 1)

    def test_a_reading_is_not_reused_across_projects_or_accounts(self):
        data = png(640, 480)
        self.upload(data)
        self.upload(data, project=f'prj_{uuid.uuid4().hex[:8]}')
        self.assertEqual(len(Transport.calls), 2)
        self.assertIsNone(self.repo.reading_for_sha(project_id=self.project, account_id='usr_other', sha256=hashlib.sha256(data).hexdigest()))

    def test_another_account_reads_nothing_and_reserves_nothing(self):
        other = f'usr_{uuid.uuid4().hex[:8]}'
        _, record, stored = self.upload(png(500, 400), account=other)
        self.assertIsNone(record)
        self.assertEqual(Transport.calls, [])
        self.assertEqual((stored['analysis_state'], stored['annotation']), ('NOT_ANALYZED', {}))
        self.assertEqual(self.sql('SELECT count(*) FROM intake_reservations WHERE account_id = %s', (other,))[0][0], 0)

    # the owner 2026-12-24: the host's caps no longer stop HIS reading; the one money limit left for him is the runaway brake, spent here
    @mock.patch('omni_prod.pricing.FOUNDER_SAFETY_BUILD_USD', __import__('decimal').Decimal('0.000001'))
    def test_a_spent_budget_is_a_failure_with_its_code_on_the_attachment_and_nothing_was_sent(self):
        with mock.patch.dict(os.environ, {'OMNI_IMAGE_READING_PROJECT_USD': '0.000001'}):
            _, record, stored = self.upload(png(500, 400))
        self.assertEqual((record['status'], record['code']), ('failed', 'cap'))
        self.assertFalse(IR.saw(record))
        self.assertEqual(Transport.calls, [])
        self.assertEqual((stored['analysis_state'], stored['annotation']['reading']['code']), ('FAILED', 'cap'))

    def test_a_worker_with_the_flag_off_does_not_make_the_paid_read(self):
        """The API host may have the flag on and this host off: the reservation is released before the provider is contacted."""
        real = RW.execute_reservation

        def worker_off(pool, rid, **kw):
            with mock.patch.dict(os.environ, {'OMNI_IMAGE_READING': 'off'}):
                return real(pool, rid, **kw)
        with mock.patch.object(RW, 'execute_reservation', worker_off):
            _, record, stored = self.upload(png(500, 400))
        self.assertEqual((record['status'], record['code']), ('failed', 'not_connected'))
        self.assertEqual(Transport.calls, [])
        self.assertEqual(self.sql('SELECT state FROM intake_reservations WHERE id = %s', (record['reservation_id'],))[0][0], 'RELEASED')
        self.assertEqual(stored['analysis_state'], 'FAILED')

    def test_an_answer_that_is_not_a_description_is_unreadable_never_a_sight(self):
        self.transport = Transport(doc={'cannot_tell': 'the picture is black'})
        _, record, stored = self.upload(png(500, 400))
        self.assertEqual((record['status'], record['code']), ('failed', 'unreadable'))
        self.assertFalse(IR.saw(stored['annotation']['reading']))
        self.assertEqual(stored['analysis_state'], 'FAILED')

    def count(self, state=None):
        q = 'SELECT count(*) FROM intake_reservations WHERE account_id = %s AND project_id = %s' + (' AND state = %s' if state else '')
        return self.sql(q, (OWNER_ACCOUNT_ID, self.project) + ((state,) if state else ()))[0][0]

    def test_a_picture_the_model_could_not_make_out_is_not_paid_for_twice(self):
        """A settled answer stands: the same bytes uploaded again are the same reservation, and the retry buys no second opinion."""
        data = png(520, 410)
        self.transport = Transport(doc={'cannot_tell': 'too dark'})
        self.upload(data)
        self.transport = Transport(doc=ANSWER)
        _, record, _ = self.upload(data)
        self.assertEqual(self.count(), 1)
        self.assertEqual(record['status'], 'failed')

    def worker_off(self):
        real = RW.execute_reservation

        def off(pool, rid, **kw):
            with mock.patch.dict(os.environ, {'OMNI_IMAGE_READING': 'off'}):
                return real(pool, rid, **kw)
        return mock.patch.object(RW, 'execute_reservation', off)

    def test_a_picture_whose_reservation_was_released_is_read_on_the_next_upload(self):
        """S-1 of the review of d792ff7: a reservation released (the flag off on the worker, the queue down) sent nothing and cost nothing;
        its key must not pin the picture to RELEASED for good."""
        data = png(530, 420)
        with self.worker_off():
            _, first, _ = self.upload(data)
        self.assertEqual((first['status'], first['code']), ('failed', 'not_connected'))
        self.assertEqual(Transport.calls, [])
        _, second, stored = self.upload(data)
        self.assertTrue(IR.saw(second), second)
        self.assertEqual(len(Transport.calls), 1)
        self.assertEqual((self.count(), self.count('RELEASED'), self.count('SETTLED')), (2, 1, 1))
        self.assertEqual(stored['analysis_state'], 'ANALYZED')
        again = self.upload(data)[1]                                   # and now it is read: a third upload makes no call and no reservation
        self.assertTrue(again['reused'])
        self.assertEqual((len(Transport.calls), self.count()), (1, 2))

    def test_a_picture_released_five_times_is_not_tried_again(self):
        data = png(540, 430)
        with self.worker_off():
            for _ in range(IR.MAX_RELEASED):
                self.upload(data)
        self.assertEqual(self.count('RELEASED'), IR.MAX_RELEASED)
        _, record, _ = self.upload(data)
        self.assertEqual((record['status'], record['code']), ('failed', 'busy'))
        self.assertEqual((self.count(), Transport.calls), (IR.MAX_RELEASED, []))

    def test_a_description_that_names_a_protected_character_is_not_stored(self):
        """S-2: the instruction says no names; this is the check on the answer."""
        self.transport = Transport(doc={**ANSWER, 'subject': 'a retro game box: Mario and Luigi jump over a green pipe'})
        _, record, stored = self.upload(png(550, 440))
        self.assertEqual((record['status'], record['code']), ('failed', 'protected'))
        self.assertNotIn('description', record)
        self.assertNotIn('Mario', json.dumps(stored['annotation']))
        self.assertEqual(stored['analysis_state'], 'FAILED')

    def test_the_stored_reading_reaches_the_led_models_context_through_the_real_attachment_rows(self):
        """P3 on the real path: the reading the upload stored in PostgreSQL (JSONB, read back by the repository and shown by public()) is what the
        led conversation hands the model, and the picture's bytes are not read in the turn."""
        import sys
        sys.path.insert(0, os.path.dirname(__file__))
        import test_free_conversation as T
        import test_led_conversation as L
        from omni_prod import conversation_rehearsal as R
        data = png(560, 450)
        row, record, _ = self.upload(data)
        self.assertTrue(IR.saw(record))
        shown = [A.public(r) for r in self.repo.many(project_id=self.project, account_id=OWNER_ACCOUNT_ID, ids=[row['id']])]
        self.objects.data.clear()                                  # the bytes are gone: the turn must not need them
        model = L.LedModel(lambda n, m, led, b: L.reply('אני רואה כריכה של משחק וינטג׳ בפיקסלים.' if led['attachments'][0].get('reading') else 'לא ראיתי כלום.'))
        with T._env('owner_led', **L.ENV):
            turn = R._Supervisor(model).turn(project_id=self.project, account_id=OWNER_ACCOUNT_ID, message=L.SITE + ' בסגנון של התמונה', lang='he',
                                             attachments=shown)
        self.assertEqual(model.leds[0]['attachments'][0]['reading'], IR.description_of(ANSWER))
        self.assertTrue(turn.reply.startswith('אני רואה כריכה של משחק'), turn.reply)
        self.assertNotIn('לא הצלחתי לקרוא', turn.reply)

    # ---- the understanding of the picture: the same one reservation, with the customer's words (omni_prod/picture_understanding.py)
    def understand(self, data, said, project=None):
        from omni_prod import picture_understanding as PU
        project = project or self.project
        row = self.repo.create(project_id=project, account_id=OWNER_ACCOUNT_ID, kind='image', data=data)
        record = IR.understand_attachment(self.repo, row, data, account_id=OWNER_ACCOUNT_ID, project_id=project, supervisor=self.sup, ask=PU.Ask(said, lang='he'))
        return record, self.repo.get(project_id=project, account_id=OWNER_ACCOUNT_ID, attachment_id=row['id'])

    def test_what_was_understood_is_one_reservation_and_the_customers_correction_wins(self):
        from omni_prod import picture_understanding as PU
        self.transport = Transport(doc={**ANSWER, 'kind': 'product', 'what': 'קופסה ישנה', 'role': 'products', 'words': '', 'safe': True})
        data, other = png(710, 500), f'prj_{uuid.uuid4().hex[:8]}'
        record, stored = self.understand(data, 'זאת הקופסה')
        self.understand(data, 'זאת הקופסה', project=other)
        self.assertEqual(len(Transport.calls), 2)                                          # one for each project
        self.assertIn('זאת הקופסה', Transport.calls[0]['user'])
        self.assertEqual(PU.of(A.public(stored))['what'], 'קופסה ישנה')
        self.assertEqual(self.sql('SELECT state, quote->>\'task\' FROM intake_reservations WHERE id = %s', (record['reservation_id'],))[0], ('SETTLED', 'image_reading'))
        fixed = PU.fix(record['understanding'], role='gallery', words='הקופסה של סבא')
        ids = {'project_id': self.project, 'account_id': OWNER_ACCOUNT_ID, 'sha256': stored['sha256'], 'understanding': fixed}
        self.assertEqual(self.repo.correct_understanding(**{**ids, 'account_id': 'usr_other'}), 0)      # another account's click changes nothing
        self.assertEqual(self.repo.correct_understanding(**ids), 1)
        again, copy = self.understand(data, 'מילים אחרות')
        self.assertEqual(len(Transport.calls), 2)                                          # never paid for again, whatever is written beside it
        self.assertEqual((again['understanding'], PU.of(A.public(copy))), (fixed, fixed))
        elsewhere = self.repo.reading_for_sha(project_id=other, account_id=OWNER_ACCOUNT_ID, sha256=stored['sha256'])
        self.assertEqual(elsewhere['understanding']['role'], 'products')                   # and the other project is not changed

    def test_the_words_do_not_make_a_second_payment_even_when_nothing_was_stored(self):
        """The reservation settled and the reading was lost before it was stored: the next upload, with other words, is the same reservation."""
        self.transport = Transport(doc={**ANSWER, 'kind': 'product', 'what': 'קופסה', 'role': 'products', 'words': '', 'safe': True})
        data = png(720, 500)
        self.understand(data, 'זאת הקופסה')
        self.sql("UPDATE conversation_attachments SET annotation = '{}'::jsonb WHERE project_id = %s", (self.project,))
        record, _ = self.understand(data, 'מילים אחרות לגמרי')
        self.assertEqual(len(Transport.calls), 1)
        self.assertEqual(record['understanding']['role'], 'products')


if __name__ == '__main__':
    unittest.main()
