"""The owner's uploaded picture, read once, on REAL PostgreSQL (2026-12-17, P1 and P2 of docs/design/model_led_phase2_2026-12-17.md).

Real migrations, the real ReservationService, the real execute_reservation (claim -> EXECUTING -> one call -> meter -> settle), the real
RoutedModelGateway, the real attachment table and the real image_reading.read_attachment. The only doubles: the provider's HTTP transport
behind the gateway (it records what it was given and answers a description) and the object store's bytes (a dict). No paid call.
Skipped, reported, without PostgreSQL (M4D2_DATABASE_URL)."""
from __future__ import annotations

import hashlib
import io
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

    def test_a_failed_picture_is_read_again_on_the_next_upload_by_the_same_reservation(self):
        data = png(520, 410)
        self.transport = Transport(doc={'cannot_tell': 'too dark'})
        self.upload(data)
        self.transport = Transport(doc=ANSWER)
        n_before = self.sql('SELECT count(*) FROM intake_reservations WHERE account_id = %s AND project_id = %s', (OWNER_ACCOUNT_ID, self.project))[0][0]
        _, record, _ = self.upload(data)
        n_after = self.sql('SELECT count(*) FROM intake_reservations WHERE account_id = %s AND project_id = %s', (OWNER_ACCOUNT_ID, self.project))[0][0]
        self.assertEqual((n_before, n_after), (1, 1))                  # the key is the picture's sha256: the same reservation, never a second payment
        self.assertEqual(record['status'], 'failed')                   # and its settled answer stands: a retry does not buy a second opinion


if __name__ == '__main__':
    unittest.main()
