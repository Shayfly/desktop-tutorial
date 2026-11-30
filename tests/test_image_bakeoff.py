"""The image bake-off (omni_prod.image_bakeoff) before it spends money (owner 2026-11-30: US$2 total, stop at US$1.90):
an unknown model is refused before any call, the ledger stops a call that would cross the cap and that call is never
made, a failed call stays charged, the cap cannot be raised, and the plan that ships fits the cap. No network: the
HTTP layer is a fake that counts requests."""
from __future__ import annotations

import email.message
import io
import json
import re
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from decimal import Decimal
from pathlib import Path
from urllib import error

from omni_prod import image_bakeoff as bo


TOKEN = 'r8_SECRET_TOKEN_VALUE'
GH_TOKEN = 'ghs_SECRET_GITHUB_TOKEN'
ROOT = Path(__file__).resolve().parents[1]
ZERO = Decimal('0')


class FakeHTTP:
    def __init__(self, fail_for=()):
        self.posts, self.gets, self.fail_for = [], [], tuple(fail_for)
        self.bodies, self.reads = [], []

    def __call__(self, req, timeout=None):
        url = req.full_url
        if url.startswith(bo.API) and req.get_method() == 'POST':
            self.posts.append(url)
            self.bodies.append(json.loads(req.data.decode()))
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


def run_quiet(models, out, cap, http, prior=ZERO, **kw):
    buf, err = io.StringIO(), io.StringIO()
    with redirect_stdout(buf), redirect_stderr(err):
        rc = bo.run(models, Path(out), cap, TOKEN, prior, urlopen=http, sleep=lambda s: None, **kw)
    return rc, buf.getvalue() + err.getvalue()


def http_error(code, body=b'', headers=None):
    msg = email.message.Message()
    for k, v in (headers or {}).items():
        msg[k] = v
    return error.HTTPError('https://api.replicate.com/v1/x', code, 'x', msg, io.BytesIO(body))


class Raising:
    """A urlopen whose every call raises (or returns) what `make` says."""

    def __init__(self, make):
        self.make, self.calls = make, []

    def __call__(self, req, timeout=None):
        self.calls.append(req)
        return self.make(req)


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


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

    def test_a_plan_over_the_cap_is_refused_before_any_call(self):
        http = FakeHTTP()
        with tempfile.TemporaryDirectory() as d:
            # cap 0.20 holds ONE model (4 x 0.04 = 0.16) but not two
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

    # ---- review round 2026-11-30 ---------------------------------------------------------------------------------
    def test_ledger_allows_a_charge_that_lands_exactly_on_the_cap(self):
        led = bo.Ledger(Decimal('0.08'))
        led.charge(Decimal('0.04'), 'a'); led.charge(Decimal('0.04'), 'b')
        self.assertEqual(led.spent, Decimal('0.08'))
        with self.assertRaises(bo.BudgetExceeded):
            led.charge(Decimal('0.001'), 'c')

    def test_a_plan_that_costs_exactly_the_cap_runs(self):
        with tempfile.TemporaryDirectory() as d:
            rc, _ = run_quiet(['recraft-ai/recraft-v3'], d, Decimal('0.16'), FakeHTTP())
        self.assertEqual(rc, 0)

    def test_prior_spend_counts_against_the_cap(self):
        http = FakeHTTP()
        with tempfile.TemporaryDirectory() as d, self.assertRaises(bo.BudgetExceeded):
            run_quiet(['recraft-ai/recraft-v3'], d, bo.HARD_CAP_USD, http, prior=Decimal('1.75'))   # 1.75 + 0.16 > 1.90
        self.assertEqual(http.posts, [])
        with tempfile.TemporaryDirectory() as d:
            rc, _ = run_quiet(['recraft-ai/recraft-v3'], d, bo.HARD_CAP_USD, FakeHTTP(), prior=Decimal('1.74'))
            res = json.loads((Path(d) / 'results.json').read_text())
            led = json.loads((Path(d) / 'ledger.json').read_text())
        self.assertEqual(rc, 0)                                   # 1.74 + 0.16 == 1.90 exactly
        self.assertEqual((res['spent_usd'], res['total_usd'], led['run_spend_usd']), ('0.16', '1.90', '0.16'))

    def test_every_request_asks_for_exactly_one_image(self):
        http = FakeHTTP()
        with tempfile.TemporaryDirectory() as d:
            run_quiet(list(bo.MODELS), d, bo.HARD_CAP_USD, http)
        self.assertEqual(len(http.bodies), 20)                    # one call per (model, prompt), no retry
        for body in http.bodies:
            self.assertEqual(body['input'].get('num_outputs', 1), 1)
        schnell = [b for u, b in zip(http.posts, http.bodies) if 'flux-schnell' in u]
        self.assertTrue(all(b['input']['num_outputs'] == 1 for b in schnell))

    def test_run_one_checks_the_output_host_before_downloading(self):
        def make(req):
            if req.get_method() == 'POST':
                return _Resp(json.dumps({'id': 'p', 'status': 'succeeded', 'output': ['https://evil.example/x.jpg']}).encode())
            raise AssertionError('the image was downloaded from a host that is not on the allow-list')
        http = Raising(make)
        with self.assertRaises(RuntimeError) as cm:
            bo.run_one(bo.MODELS['recraft-ai/recraft-v3'], bo.PROMPTS[0], TOKEN, urlopen=http)
        self.assertIn('allow-list', str(cm.exception))
        self.assertEqual(len(http.calls), 1)

    def test_polling_is_bounded_when_the_prediction_never_finishes(self):
        clk, polls = Clock(), []

        def make(req):
            if req.get_method() == 'GET':
                polls.append(1)
                if len(polls) > 50:
                    raise AssertionError('polling never stopped')
            return _Resp(json.dumps({'id': 'p', 'status': 'processing', 'urls': {'get': bo.API + '/predictions/p'}}).encode())

        def sleep(_):
            clk.t += 60
        with self.assertRaises(RuntimeError) as cm:
            bo.run_one(bo.MODELS['recraft-ai/recraft-v3'], bo.PROMPTS[0], TOKEN, urlopen=Raising(make), sleep=sleep, clock=clk)
        self.assertIn('still processing', str(cm.exception))
        self.assertLessEqual(len(polls), bo.POLL_LIMIT_S // 60 + 1)

    def test_image_size_cap_is_enforced_and_the_read_is_bounded(self):
        wanted = []

        def make(req):
            if req.get_method() == 'POST':
                return _Resp(json.dumps({'id': 'p', 'status': 'succeeded', 'output': 'https://replicate.delivery/a.jpg'}).encode())
            resp = _Resp(b'x' * 50)
            real = resp.read
            resp.read = lambda n=-1: (wanted.append(n), real(n))[1]
            return resp
        old, bo.MAX_IMAGE_BYTES = bo.MAX_IMAGE_BYTES, 10
        try:
            with self.assertRaises(RuntimeError) as cm:
                bo.run_one(bo.MODELS['recraft-ai/recraft-v3'], bo.PROMPTS[0], TOKEN, urlopen=Raising(make))
        finally:
            bo.MAX_IMAGE_BYTES = old
        self.assertIn('larger than the cap', str(cm.exception))
        self.assertEqual(wanted, [11])        # never reads more than cap + 1 byte

    def test_http_error_leaks_no_headers_no_token_no_newline(self):
        hdrs = {'Authorization': 'Bearer ' + TOKEN, 'X-Debug': 'secret-header-value'}
        body = f'bad token {TOKEN}\n::error title=pwned::now'.encode()
        with self.assertRaises(RuntimeError) as cm:
            bo._api('POST', bo.API + '/x', TOKEN, {}, urlopen=Raising(lambda r: (_ for _ in ()).throw(http_error(401, body, hdrs))))
        text = str(cm.exception)
        for bad in (TOKEN, 'Authorization', 'secret-header-value', '\n', '::'):
            self.assertNotIn(bad, text)
        self.assertIn('HTTP 401', text)

    def test_the_token_appears_nowhere_after_a_failing_run(self):
        def make(req):
            if req.get_method() == 'POST':
                raise http_error(500, f'oops {TOKEN} echoed <script>alert(1)</script>\n::error::x'.encode(), {'Authorization': TOKEN})
            raise AssertionError
        with tempfile.TemporaryDirectory() as d:
            rc, out = run_quiet(['recraft-ai/recraft-v3'], d, bo.HARD_CAP_USD, Raising(make))
            seen = {'output': out}
            for name in ('results.json', 'index.html', 'ledger.json'):
                seen[name] = (Path(d) / name).read_text(encoding='utf-8')
        self.assertEqual(rc, 1)
        for name, text in seen.items():
            self.assertNotIn(TOKEN, text, name)
        self.assertNotIn('title=pwned', out)
        self.assertNotIn('\n::error::x', out)

    def test_a_token_inside_any_other_failure_is_scrubbed_from_every_output(self):
        def make(req):
            if req.get_method() == 'POST':
                return _Resp(json.dumps({'id': 'p', 'status': 'succeeded', 'output': 'https://replicate.delivery/a.jpg'}).encode())
            raise OSError(f'disk said {TOKEN}')
        with tempfile.TemporaryDirectory() as d:
            rc, out = run_quiet(['recraft-ai/recraft-v3'], d, bo.HARD_CAP_USD, Raising(make))
            res = (Path(d) / 'results.json').read_text(encoding='utf-8') + (Path(d) / 'index.html').read_text(encoding='utf-8')
        self.assertEqual(rc, 1)
        self.assertNotIn(TOKEN, out + res)
        self.assertIn('[redacted]', res)

    def test_error_text_is_escaped_in_the_contact_sheet(self):
        row = [{'model': 'recraft-ai/recraft-v3', 'prompt': 'hero', 'status': 'failed', 'error': '<script>alert(1)</script>'}]
        sheet = bo.contact_sheet(row, [bo.MODELS['recraft-ai/recraft-v3']], ZERO, bo.HARD_CAP_USD)
        self.assertNotIn('<script>alert', sheet)
        self.assertIn('&lt;script&gt;', sheet)

    def test_provider_text_is_cleaned_for_workflow_commands(self):
        self.assertEqual(bo._clean('a\nb\r::error::c ' + TOKEN, (TOKEN,)), 'a b  error c [redacted]')

    def test_each_typed_price_is_tied_to_its_quoted_text(self):
        for m in bo.MODELS.values():
            with self.subTest(model=m.slug):
                amount = Decimal(re.search(r'\$(\d+(?:\.\d+)?)', m.price_quote).group(1))
                if 'thousand' in m.price_quote:
                    amount /= 1000
                self.assertEqual(m.price_usd, amount)

    def test_authenticated_calls_use_an_opener_that_refuses_redirects(self):
        h = bo._NoRedirect()
        self.assertIsNone(h.redirect_request(None, None, 302, 'Found', {}, 'https://evil.example/'))
        opener_handlers = [type(x).__name__ for x in bo._OPEN.__self__.handlers]
        self.assertIn('_NoRedirect', opener_handlers)
        self.assertNotIn('HTTPRedirectHandler', opener_handlers)

    def test_image_redirect_to_another_host_is_refused_and_carries_no_token(self):
        seen = []

        def make(req):
            seen.append(req)
            raise http_error(302, b'', {'Location': 'https://evil.example/x.jpg'})
        with self.assertRaises(RuntimeError) as cm:
            bo._download('https://replicate.delivery/a.jpg', Raising(make))
        self.assertIn('allow-list', str(cm.exception))
        self.assertEqual(len(seen), 1)
        self.assertIsNone(seen[0].get_header('Authorization'))

    def test_duplicate_models_are_refused(self):
        with self.assertRaises(bo.DuplicateModel):
            bo.plan(['recraft-ai/recraft-v3', 'recraft-ai/recraft-v3'])

    def test_results_are_written_after_every_charge_and_image(self):
        count = []

        def make(req):
            if req.get_method() == 'POST':
                count.append(1)
                if len(count) == 3:
                    raise SystemExit('killed')            # not an Exception: nothing after it runs
            return FakeHTTP()(req)
        http = Raising(make)
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(SystemExit):
                run_quiet(['recraft-ai/recraft-v3'], d, bo.HARD_CAP_USD, http)
            res = json.loads((Path(d) / 'results.json').read_text())
            led = json.loads((Path(d) / 'ledger.json').read_text())
        self.assertEqual(len([r for r in res['rows'] if r['status'] == 'ok']), 2)
        self.assertEqual(res['spent_usd'], '0.12')            # the killed third call was already charged
        self.assertEqual(led['run_spend_usd'], '0.12')

    def test_the_run_stops_starting_images_after_the_time_budget(self):
        clk, http = Clock(), FakeHTTP()
        inner = http.__call__

        def jump(req, timeout=None):
            if req.get_method() == 'POST':
                clk.t += bo.RUN_BUDGET_S + 1
            return inner(req, timeout)
        with tempfile.TemporaryDirectory() as d:
            rc, out = run_quiet(['recraft-ai/recraft-v3'], d, bo.HARD_CAP_USD, jump, clock=clk)
        self.assertEqual(rc, 1)
        self.assertEqual(len(http.posts), 1)
        self.assertIn('time stop', out)

    def test_the_time_bounds_fit_the_job_timeout(self):
        import yaml
        wf = yaml.safe_load((ROOT / '.github' / 'workflows' / 'image-bakeoff.yml').read_text())
        minutes = wf['jobs']['bakeoff']['timeout-minutes']
        self.assertLessEqual(bo.RUN_BUDGET_S + bo.PER_IMAGE_WORST_S + bo.PRIOR_WORST_S, minutes * 60)
        self.assertEqual(wf['permissions'].get('actions'), 'read')

    # ---- the cross-run total ----------------------------------------------------------------------------------
    def _zip(self, amount):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as z:
            z.writestr('ledger.json', json.dumps({'run_spend_usd': amount}))
        return buf.getvalue()

    def _gh(self, ledgers, expired=False, total=None):
        calls = []
        arts = [{'id': i, 'name': bo.LEDGER_ARTIFACT, 'expired': expired,
                 'archive_download_url': f'{bo.GITHUB_API}/repos/o/r/actions/artifacts/{i}/zip'} for i in range(len(ledgers))]

        def make(req):
            calls.append(req)
            url = req.full_url
            if '/actions/artifacts?' in url:
                page = arts if url.endswith('&page=1') else []
                return _Resp(json.dumps({'total_count': len(arts) if total is None else total, 'artifacts': page}).encode())
            if url.startswith(bo.GITHUB_API):
                i = int(url.split('/artifacts/')[1].split('/')[0])
                raise http_error(302, b'', {'Location': f'https://blob.example/{i}'})
            return _Resp(self._zip(ledgers[int(url.rsplit('/', 1)[1])]))
        return Raising(make), calls

    def test_prior_spend_sums_every_earlier_ledger_and_never_sends_the_token_to_the_blob_host(self):
        http, calls = self._gh(['0.692', '0.5'])
        self.assertEqual(bo.prior_spend('o/r', GH_TOKEN, http), Decimal('1.192'))
        blob = [c for c in calls if c.full_url.startswith('https://blob.example')]
        self.assertEqual(len(blob), 2)
        self.assertTrue(all(c.get_header('Authorization') is None for c in blob))
        self.assertTrue(all(c.get_header('Authorization') == 'Bearer ' + GH_TOKEN
                            for c in calls if c.full_url.startswith(bo.GITHUB_API)))

    def test_no_earlier_run_is_a_prior_spend_of_zero(self):
        http, _ = self._gh([])
        self.assertEqual(bo.prior_spend('o/r', GH_TOKEN, http), ZERO)

    def test_prior_spend_fails_closed(self):
        cases = {
            'expired artifact': self._gh(['0.1'], expired=True)[0],
            'listing shows more than was read': self._gh(['0.1'], total=3)[0],
            'api error': Raising(lambda r: (_ for _ in ()).throw(http_error(403))),
            'impossible ledger': self._gh(['-1'])[0],
        }
        for name, http in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(bo.PriorSpendUnreadable) as cm:
                    bo.prior_spend('o/r', GH_TOKEN, http)
                self.assertNotIn(GH_TOKEN, str(cm.exception))
        with self.assertRaises(bo.PriorSpendUnreadable):
            bo.prior_spend('', GH_TOKEN, Raising(lambda r: None))
        with self.assertRaises(bo.PriorSpendUnreadable):
            bo.prior_spend('o/r', '', Raising(lambda r: None))

    def test_main_refuses_when_the_prior_spend_cannot_be_read(self):
        import os
        from unittest import mock
        env = {'REPLICATE_API_TOKEN': TOKEN, 'GITHUB_TOKEN': GH_TOKEN, 'GITHUB_REPOSITORY': 'o/r'}
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, env), \
                mock.patch.object(bo, 'prior_spend', side_effect=bo.PriorSpendUnreadable('x')), \
                mock.patch.object(bo, 'run') as run, redirect_stdout(io.StringIO()):
            rc = bo.main(['--out', d, '--prior-spend', 'github'])
        self.assertEqual(rc, 2)
        run.assert_not_called()

    def test_main_rejects_duplicate_models(self):
        import os
        from unittest import mock
        buf = io.StringIO()
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {'REPLICATE_API_TOKEN': TOKEN}), \
                mock.patch.object(bo, 'run_one') as one, redirect_stdout(buf):
            rc = bo.main(['--out', d, '--prior-spend', '0', '--models', 'recraft-ai/recraft-v3,recraft-ai/recraft-v3'])
        self.assertEqual(rc, 2)
        one.assert_not_called()
        self.assertIn('duplicate', buf.getvalue())


if __name__ == '__main__':
    unittest.main()
