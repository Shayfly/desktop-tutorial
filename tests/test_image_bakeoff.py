"""The image bake-off (omni_prod.image_bakeoff) before it spends money (owner 2026-11-30: US$2 total, stop at US$1.90):
an unknown model is refused before any call, the ledger stops a call that would cross the cap and that call is never
made, a failed call stays charged, the cap cannot be raised, and the plan that ships fits the cap. No network: the
HTTP layer is a fake that counts requests."""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from decimal import Decimal
from pathlib import Path

from omni_prod import image_bakeoff as bo


TOKEN = 'r8_SECRET_TOKEN_VALUE'


class FakeHTTP:
    def __init__(self, fail_for=()):
        self.posts, self.gets, self.fail_for = [], [], tuple(fail_for)

    def __call__(self, req, timeout=None):
        url = req.full_url
        if url.startswith(bo.API) and req.get_method() == 'POST':
            self.posts.append(url)
            ok = not any(f in url for f in self.fail_for)
            body = {'id': 'p1', 'status': 'succeeded' if ok else 'failed', 'error': None if ok else 'boom',
                    'output': 'https://replicate.delivery/x/out.jpg', 'metrics': {'predict_time': 1.5}}
            return _Resp(json.dumps(body).encode())
        self.gets.append(url)
        return _Resp(b'\xff\xd8\xff fake jpeg bytes')


class _Resp:
    def __init__(self, data):
        self._b = io.BytesIO(data)

    def read(self, n=-1):
        return self._b.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def run_quiet(models, out, cap, http):
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = bo.run(models, Path(out), cap, TOKEN, urlopen=http, sleep=lambda s: None)
    return rc, buf.getvalue()


class ImageBakeoffTests(unittest.TestCase):
    def test_unknown_model_refused_before_any_call(self):
        http = FakeHTTP()
        with tempfile.TemporaryDirectory() as d, self.assertRaises(bo.UnknownModel):
            run_quiet(['black-forest-labs/flux-schnell', 'nobody/not-a-model'], d, bo.HARD_CAP_USD, http)
        self.assertEqual(http.posts, [])   # not even the known model before it was run

    def test_imagen_is_named_as_not_tested_not_guessed(self):
        with self.assertRaises(bo.UnknownModel) as cm:
            bo.plan(['google/imagen-4'])
        self.assertIn('not tested', str(cm.exception))

    def test_ledger_stops_the_call_that_would_cross_the_cap(self):
        led = bo.Ledger(Decimal('0.10'))
        led.charge(Decimal('0.04'), 'a'); led.charge(Decimal('0.04'), 'b')
        with self.assertRaises(bo.BudgetExceeded):
            led.charge(Decimal('0.04'), 'c')
        self.assertEqual(led.spent, Decimal('0.08'))   # the refused charge is not added

    def test_cap_cannot_be_raised_above_the_hard_stop(self):
        with self.assertRaises(ValueError):
            bo.Ledger(Decimal('2.00'))
        with self.assertRaises(ValueError):
            bo.Ledger(Decimal('0'))

    def test_run_stops_mid_run_and_the_next_call_is_never_made(self):
        http = FakeHTTP()
        with tempfile.TemporaryDirectory() as d:
            # cap 0.20 passes the whole-plan check for ONE model (4 x 0.04 = 0.16) but not for two
            with self.assertRaises(bo.BudgetExceeded):
                run_quiet(['recraft-ai/recraft-v3', 'black-forest-labs/flux-1.1-pro'], d, Decimal('0.20'), http)
        self.assertEqual(http.posts, [])   # the plan did not fit: nothing was called

    def test_mid_run_stop_when_a_failure_keeps_its_charge(self):
        # plan of 4 images at 0.04 = 0.16 fits a 0.16 cap; shrink the ledger under the planned cost by pre-charging
        http = FakeHTTP()
        led_calls = []
        orig = bo.Ledger.charge

        def charge(self, amount, label):
            led_calls.append(label)
            if len(led_calls) == 3:
                self.spent = self.cap - Decimal('0.01')   # the account moved: only 0.01 left
            return orig(self, amount, label)
        bo.Ledger.charge = charge
        try:
            with tempfile.TemporaryDirectory() as d:
                rc, out = run_quiet(['recraft-ai/recraft-v3'], d, Decimal('0.16'), http)
        finally:
            bo.Ledger.charge = orig
        self.assertEqual(rc, 1)
        self.assertEqual(len(http.posts), 2)          # the third call was refused and never sent
        self.assertIn('budget stop', out)

    def test_failed_call_stays_charged_and_exit_is_red(self):
        http = FakeHTTP(fail_for=['recraft-v3'])
        with tempfile.TemporaryDirectory() as d:
            rc, out = run_quiet(['recraft-ai/recraft-v3'], d, bo.HARD_CAP_USD, http)
            res = json.loads((Path(d) / 'results.json').read_text(encoding='utf-8'))
        self.assertEqual(rc, 1)
        self.assertEqual(res['spent_usd'], '0.16')   # 4 x 0.04, failures included
        self.assertTrue(all(r['status'] == 'failed' for r in res['rows']))

    def test_good_run_writes_images_results_and_contact_sheet(self):
        http = FakeHTTP()
        with tempfile.TemporaryDirectory() as d:
            rc, out = run_quiet(['black-forest-labs/flux-schnell'], d, bo.HARD_CAP_USD, http)
            files = sorted(p.name for p in (Path(d) / 'images').iterdir())
            sheet = (Path(d) / 'index.html').read_text(encoding='utf-8')
        self.assertEqual(rc, 0)
        self.assertEqual(len(files), 4)
        self.assertIn('dir="rtl"', sheet)
        self.assertIn('$3.00/ thousand output images', sheet)   # the quoted price is on the sheet
        self.assertNotIn(TOKEN, out)    # the token never reaches the output

    def test_output_host_allow_list(self):
        self.assertTrue(bo._host_ok('https://replicate.delivery/a/b.jpg'))
        self.assertFalse(bo._host_ok('http://replicate.delivery/a.jpg'))
        self.assertFalse(bo._host_ok('https://evilreplicate.delivery/a.jpg'))
        self.assertFalse(bo._host_ok('https://r2.cloudflarestorage.com/a.jpg'))

    def test_the_shipped_plan_fits_the_hard_stop_with_room(self):
        total = bo.plan_cost(bo.plan(list(bo.MODELS)))
        self.assertLessEqual(total, bo.HARD_CAP_USD)
        self.assertEqual(total, Decimal('0.692'))
        for m in bo.MODELS.values():
            self.assertTrue(m.price_quote)
            self.assertTrue(m.price_source.startswith('https://replicate.com/'))

    def test_request_outside_replicate_is_refused(self):
        with self.assertRaises(RuntimeError):
            bo._api('GET', 'https://example.com/v1/x', 'tok', urlopen=FakeHTTP())


if __name__ == '__main__':
    unittest.main()
