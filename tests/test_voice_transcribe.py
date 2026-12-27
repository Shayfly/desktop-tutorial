"""Speech to words (omni_prod/intake/voice.py), without a database: the flag, the call to OpenAI, the price and the route. The money path on
real PostgreSQL and real Redis is tests/test_voice_transcribe_pg.py. No paid call: the provider's HTTP is the double."""
from __future__ import annotations

import base64
import json
import os
import struct
import threading
import unittest
import zlib
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from fastapi.testclient import TestClient

from omni_prod import investor_app as IA
from omni_prod.intake import audio_length as L
from omni_prod.intake import voice as V
from omni_prod.pricing import OWNER_ACCOUNT_ID

MP4 = b'\x00\x00\x00\x1cftypiso5' + b'a' * 100
WEBM = b'\x1aE\xdf\xa3' + b'a' * 100
GOOD = (200, {'text': ' אתר למאפייה ', 'usage': {'type': 'duration', 'seconds': 90}})


def flag(value):
    return mock.patch.dict(os.environ, {'OMNI_VOICE_TRANSCRIBE': value})


class TheFlag(unittest.TestCase):
    def test_off_is_the_default_and_owner_is_his_account_only(self):
        with mock.patch.dict(os.environ):
            os.environ.pop('OMNI_VOICE_TRANSCRIBE', None)
            self.assertFalse(V.allowed(OWNER_ACCOUNT_ID))
            self.assertEqual(V.screen(OWNER_ACCOUNT_ID), {})
        with flag('owner'):
            self.assertTrue(V.allowed(OWNER_ACCOUNT_ID))
            self.assertFalse(V.allowed('usr_other'))
            self.assertEqual(V.screen('usr_other'), {})
            self.assertEqual(V.screen(OWNER_ACCOUNT_ID), {'voice': {'max_seconds': 600, 'max_bytes': 4_000_000}})

    def test_an_unknown_value_raises_and_sign_in_survives_it_with_a_log_line(self):
        with flag('on'):
            with self.assertRaises(ValueError):
                V.allowed('usr_other')
            with self.assertLogs(V._LOG, 'ERROR'):
                self.assertEqual(V.screen(OWNER_ACCOUNT_ID), {})


class TheCall(unittest.TestCase):
    def post(self, *answers):
        self.sent, left = [], list(answers)

        def post(url, headers, body, timeout):
            self.sent.append((url, headers, body, timeout))
            return left.pop(0)
        return post

    def test_the_request_names_the_model_the_format_and_the_languages(self):
        out = V.call(MP4, 'he', 'k', post=self.post(GOOD))
        self.assertEqual(out, {'text': 'אתר למאפייה', 'seconds': 90, 'calls': 1, 'hint': 'he,en'})
        url, headers, body, timeout = self.sent[0]
        self.assertEqual(url, 'https://api.openai.com/v1/audio/transcriptions')
        self.assertEqual(headers['Authorization'], 'Bearer k')
        for part in (b'name="model"\r\n\r\ngpt-transcribe\r\n', b'name="response_format"\r\n\r\njson\r\n', b'name="languages[]"\r\n\r\nhe\r\n',
                     b'filename="speech.mp4"\r\nContent-Type: audio/mp4\r\n\r\n' + MP4):
            self.assertIn(part, body)
        self.assertLessEqual(timeout, 70)
        V.call(WEBM, 'he', 'k', post=self.post(GOOD))
        self.assertIn(b'filename="speech.webm"', self.sent[0][2])

    def test_a_refused_language_hint_is_dropped_once(self):
        refused = (400, {'error': {'code': 'invalid_value', 'param': 'languages[0]', 'message': 'x'}})
        out = V.call(MP4, 'he', 'k', post=self.post(refused, GOOD))
        self.assertEqual((out['text'], out['calls'], out['hint']), ('אתר למאפייה', 2, 'none'))
        self.assertNotIn(b'languages', self.sent[1][2])
        self.assertIn('error', V.call(MP4, 'he', 'k', post=self.post(refused, refused)))

    def test_another_refusal_is_not_repeated_and_quotes_nothing(self):
        out = V.call(MP4, 'he', 'k', post=self.post((400, {'error': {'code': 'bad', 'param': 'file', 'message': 'מה שנאמר'}})))
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(out, {'error': 'HTTP 400 bad file', 'refused': True, 'calls': 1, 'hint': 'he,en'})

    def test_only_a_request_that_was_turned_away_is_a_refusal(self):
        for status, refused in ((401, True), (429, True), (408, False), (500, False), (200, False)):
            self.assertIs(V.call(MP4, 'he', 'k', post=self.post((status, {})))['refused'], refused, status)

    def test_an_answer_that_never_ends_is_cut_at_the_bound_of_the_attempt(self):
        with mock.patch.object(V, 'CALL_SECONDS', 0.0), self.assertRaises(TimeoutError):
            V.call(MP4, 'he', 'k', post=lambda *a: threading.Event().wait(5))

    def test_no_duration_is_an_unknown_cost_never_zero(self):
        for usage in (None, {'type': 'tokens', 'seconds': 3}, {'type': 'duration'}):
            self.assertIsNone(V.call(MP4, 'he', 'k', post=self.post((200, {'text': 'x', 'usage': usage})))['seconds'])

    def test_the_price_is_the_tables_rate(self):
        self.assertEqual(V.PROJECT_USD, Decimal('2'))
        self.assertEqual(V.cost(60), Decimal('0.0045'))
        self.assertEqual(V.quote().amount_usd, Decimal('0.0990'))      # both forms of the longest recording


class TheDaysBudget(unittest.TestCase):
    def test_every_voice_reservation_counts_against_two_dollars_a_day_and_nothing_else_does(self):
        from omni_prod.intake import budget as B
        caps = B.Caps(project_usd=V.PROJECT_USD, daily_usd=B.OWNER_INTAKE_SAFETY_USD)
        voice = B.scopes_for('usr_1', 'prj_1', B.PRODUCTION, None, caps, V.PURPOSE)
        self.assertIn(('daily:voice', 'daily', Decimal('2')), voice)
        self.assertIn(('daily:global', 'daily', Decimal('50')), voice)
        self.assertIn(('voice:usr_1:prj_1', 'project', V.PROJECT_USD), voice)
        for purpose in set(B.PURPOSES) - {V.PURPOSE}:
            self.assertNotIn('daily:voice', [s for s, _, _ in B.scopes_for('usr_1', 'prj_1', B.PRODUCTION, None, caps, purpose)])
        refusal = B.BudgetExceeded('daily:voice', Decimal('2'), Decimal('2'), Decimal('0.099'))
        self.assertEqual(refusal.kind, 'daily')                    # the words the customer reads: voiceErrDay


class TheLength(unittest.TestCase):
    """Real files (tests/fixtures/voice_lengths.json), as a file and as a recorder writes it: no length in the header."""

    def test_the_files_a_browser_records(self):
        files = json.loads((Path(__file__).parent / 'fixtures/voice_lengths.json').read_text())['files']
        self.assertEqual(len(files), 5)
        for name, f in files.items():
            with self.subTest(name=name):
                self.assertAlmostEqual(L.seconds(zlib.decompress(base64.b64decode(f['zlib_base64'])), f['mime']), 3, delta=0.1)

    @staticmethod
    def mp4(seconds):
        box = lambda kind, body: struct.pack('>I4s', len(body) + 8, kind) + body
        return box(b'ftyp', b'iso5') + box(b'moov', box(b'mvhd', bytes(12) + struct.pack('>II', 1000, seconds * 1000)))

    def test_what_cannot_be_read_is_none_and_never_an_endless_walk(self):
        self.assertEqual(L.seconds(self.mp4(5000), 'audio/mp4'), 5000)
        for data, mime in ((MP4, 'audio/mp4'), (WEBM, 'audio/webm'), (b'OggS' + bytes(40), 'audio/ogg'), (b'RIFF', 'audio/wav'), (b'', 'audio/webm')):
            self.assertIsNone(L.seconds(data, mime), mime)

    def test_more_than_the_reserved_length_is_refused_before_any_money_and_an_unread_length_is_said(self):
        with self.assertRaises(V.VoiceFailed) as got:          # no service: nothing may be asked of it
            V.transcribe(None, None, None, account_id='a', project_id='p', data=self.mp4(661), lang='he')
        self.assertEqual((got.exception.code, got.exception.detail), ('too_large', '661 seconds'))
        for data, unread in ((self.mp4(660), False), (MP4, True)):
            with mock.patch.object(V._LOG, 'warning') as said, self.assertRaises(V.VoiceFailed) as got:
                V.transcribe(None, None, None, account_id='a', project_id='p', data=data, lang='he')
            self.assertEqual((got.exception.code, said.called), ('not_connected', unread))


class TheLengthOfACraftedFile(unittest.TestCase):
    """A recording made by hand, not by a browser: read in time that grows with its size only, or not at all. Never an exception."""

    @staticmethod
    def box(kind, body):
        return struct.pack('>I4s', len(body) + 8, kind) + body

    def fragments(self, runs):
        """moof/traf holding the trun boxes given, after a header that says 1,000 ticks a second."""
        return (self.box(b'moov', self.box(b'mdhd', bytes(12) + struct.pack('>II', 1000, 0)))
                + self.box(b'moof', self.box(b'traf', b''.join(runs))))

    def test_runs_that_each_claim_the_rest_of_the_file_are_not_each_walked_to_its_end(self):
        start, n = len(self.fragments([])), 1000
        total = start + 16 * n                             # each run claims every byte after it as its samples
        data = self.fragments([self.box(b'trun', struct.pack('>II', 0x100, (total - (start + 16 * i + 16)) // 4)) for i in range(n)])
        self.assertEqual(len(data), total)
        read = []

        def unpack_from(*args):
            read.append(1)
            return struct.unpack_from(*args)
        with mock.patch.object(L, 'struct', SimpleNamespace(unpack_from=unpack_from, unpack=struct.unpack, error=struct.error)):
            found = L.seconds(data, 'audio/mp4')
        self.assertIsNone(found)
        self.assertLess(len(read), len(data))              # without the bound: about two million reads for these 16,000 bytes

    def test_runs_whose_samples_are_inside_them_are_still_summed(self):
        run = self.box(b'trun', struct.pack('>II', 0x300, 2) + struct.pack('>IIII', 1500, 7, 2500, 7))
        self.assertEqual(L.seconds(self.fragments([run, run]), 'audio/mp4'), 8)
        short = self.box(b'trun', struct.pack('>II', 0x300, 3) + struct.pack('>IIII', 1500, 7, 2500, 7))
        self.assertIsNone(L.seconds(self.fragments([short, run]), 'audio/mp4'))     # three claimed, two inside

    @staticmethod
    def element(kind, body):
        return kind + (0x4000 | len(body)).to_bytes(2, 'big') + body

    def webm(self, scale=(1_000_000).to_bytes(3, 'big'), cluster=(3000).to_bytes(2, 'big')):
        return (self.element(b'\x1a\x45\xdf\xa3', b'') + b'\x18\x53\x80\x67\x01\xff\xff\xff\xff\xff\xff\xff'
                + self.element(b'\x15\x49\xa9\x66', self.element(b'\x2a\xd7\xb1', scale))
                + self.element(b'\x1f\x43\xb6\x75', self.element(b'\xe7', cluster) + self.element(b'\xa3', b'\x81\x00\x00\x80')))

    def test_a_time_scale_too_long_for_a_number_is_none(self):
        self.assertEqual(L.seconds(self.webm(), 'audio/webm'), 3)
        self.assertEqual(L.seconds(self.webm(scale=(1_000_000).to_bytes(8, 'big')), 'audio/webm'), 3)   # 8 bytes is a number
        self.assertIsNone(L.seconds(self.webm(scale=b'\xff' * 200), 'audio/webm'))

    def test_a_cluster_time_too_long_for_a_number_is_none(self):
        self.assertIsNone(L.seconds(self.webm(cluster=b'\xff' * 200), 'audio/webm'))

    def test_the_request_says_unread_instead_of_failing_on_such_a_file(self):
        for data in (self.webm(scale=b'\xff' * 200), self.webm(cluster=b'\xff' * 200)):
            with mock.patch.object(V._LOG, 'warning') as said, self.assertRaises(V.VoiceFailed) as got:
                V.transcribe(None, None, None, account_id='a', project_id='p', data=data, lang='he')
            self.assertEqual((got.exception.code, said.call_args.args[0].split()[0]), ('not_connected', 'VOICE_LENGTH_UNREAD'))


class TheRoute(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(IA.app, raise_server_exceptions=False)
        self.asked = []

    def send(self, data=MP4, account=OWNER_ACCOUNT_ID, project='', words='שלום', wired=True):
        def transcribe(svc, store, enqueue, **kw):
            self.asked.append(kw)
            if isinstance(words, Exception):
                raise words
            return words
        fake = SimpleNamespace(account=lambda token: SimpleNamespace(id=account), resolve_project_key=self.refuse)
        with mock.patch.object(IA, '_v28', fake), mock.patch.object(IA, '_v28_bearer', lambda request: 't'), \
                mock.patch.object(IA, '_sketch_reservations', lambda: (object(), object()) if wired else (None, None)), \
                mock.patch.dict(os.environ, {'OMNI_REDIS_URL': 'redis://127.0.0.1:1/0'}), mock.patch.object(V, 'transcribe', transcribe):
            return self.client.post(f'/api/v28/voice?project_id={project}&lang=he', content=data, headers={'Content-Type': 'audio/mp4'})

    @staticmethod
    def refuse(token, project_id):
        raise PermissionError('not yours')

    def test_the_words_come_back_and_the_recording_goes_in_whole(self):
        with flag('owner'):
            res = self.send()
        self.assertEqual((res.status_code, res.json()), (200, {'text': 'שלום'}))
        self.assertTrue(0 < self.asked[0]['wait'] < V.WAIT_SECONDS)      # the upload is counted
        self.assertEqual((self.asked[0]['data'], self.asked[0]['project_id'], self.asked[0]['account_id']), (MP4, V.NO_PROJECT, OWNER_ACCOUNT_ID))

    def test_nobody_else_and_nothing_when_off(self):
        with flag('owner'):
            self.assertEqual(self.send(account='usr_other').status_code, 403)
            self.assertEqual(self.send(project='prj_of_another').status_code, 403)
        with flag('off'):
            self.assertEqual(self.send().json()['detail'], {'error': 'voice_not_enabled'})
        with flag('yes'):
            self.assertEqual(self.send().status_code, 500)
        self.assertEqual(self.asked, [])

    def test_a_body_over_the_bound_and_a_host_without_the_queue_are_named(self):
        with flag('owner'):
            big = self.send(data=b'x' * (V.MAX_BYTES + 1))
            self.assertEqual((big.status_code, big.json()['detail']['error']), (413, 'voice_too_large'))
            self.assertEqual(self.send(wired=False).json()['detail']['error'], 'voice_not_connected')
            self.assertEqual(self.send(words=V.VoiceFailed('late', 'irs_1')).status_code, 504)

    def test_signed_out_is_401(self):
        with flag('owner'):
            self.assertEqual(self.client.post('/api/v28/voice', content=MP4).status_code, 401)


if __name__ == '__main__':
    unittest.main()
