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
ATTEMPT = '1'             # GITHUB_RUN_ATTEMPT of the asking run
RUN_ID = '900000'          # the run that asks (GITHUB_RUN_ID); never one of the earlier runs the fakes list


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
        # The worst cases are MEASURED by running the code with a clock that charges every request its full timeout,
        # not restated: a change to HTTP_TIMEOUT_S, the redirect count or the hops moves the measurement.
        wf = self._wf()
        minutes = wf['jobs']['bakeoff']['timeout-minutes']
        worst_image, worst_prior = self._measure_image_worst(), self._measure_prior_worst()
        self.assertEqual(bo.PER_IMAGE_WORST_S, worst_image)
        self.assertEqual(bo.PRIOR_WORST_S, worst_prior)
        # the other steps of the job (checkout, write-env, compose start, uploads) need room too
        steps_s = 5 * 60
        self.assertLessEqual(bo.RUN_BUDGET_S + worst_image + worst_prior + steps_s, minutes * 60)
        self.assertEqual(wf['permissions'].get('actions'), 'read')

    def _measure_image_worst(self):
        """One image at its slowest: the last poll starts at the poll limit and takes the full timeout, the prediction
        succeeds, the download redirects (allowed host) as often as the code allows and every request takes its full timeout."""
        clk, timeouts = Clock(), []
        step = {'n': 0}

        def make(req):
            url, step['n'] = req.full_url, step['n'] + 1
            if url.startswith(bo.API):
                if req.get_method() == 'POST':
                    clk.t += bo.HTTP_TIMEOUT_S
                    return _Resp(json.dumps({'id': 'p', 'status': 'processing', 'urls': {'get': bo.API + '/p'}}).encode())
                first = not step.get('polled')
                step['polled'] = True
                # the first poll ends exactly at the limit, so the loop still starts one more poll (after POLL_EVERY_S)
                clk.t += bo.POLL_LIMIT_S - clk.t if first else bo.HTTP_TIMEOUT_S
                body = {'id': 'p', 'status': 'processing' if first else 'succeeded', 'urls': {'get': bo.API + '/p'},
                        'output': 'https://replicate.delivery/x/o.jpg'}
                return _Resp(json.dumps(body).encode())
            clk.t += bo.HTTP_TIMEOUT_S                                   # a download request: always a redirect
            step.setdefault('dl', []).append(url)
            raise http_error(302, b'', {'Location': 'https://replicate.delivery/x/next.jpg'})

        def http(req, timeout=None):
            timeouts.append(timeout)
            return make(req)
        with self.assertRaises(RuntimeError) as cm:     # the code gives up on its own after as many requests as it allows
            bo.run_one(bo.MODELS['recraft-ai/recraft-v3'], bo.PROMPTS[0], TOKEN, urlopen=http,
                       sleep=lambda s: setattr(clk, 't', clk.t + bo.POLL_EVERY_S), clock=clk)
        self.assertIn('too many redirects', str(cm.exception))
        self.assertEqual(set(timeouts), {bo.HTTP_TIMEOUT_S})
        self.assertEqual(len(step['dl']), bo.DOWNLOAD_ATTEMPTS)
        return clk.t

    def _measure_prior_worst(self):
        """The ledger read at its slowest: the last request starts just inside PRIOR_FETCH_LIMIT_S and both of its hops
        (the API call and the artifact redirect) take the full timeout."""
        clk, timeouts = Clock(), []
        inner, _ = self._gh(['0.1'])

        def http(req, timeout=None):
            timeouts.append(timeout)
            url = req.full_url
            before = clk.t
            if '/actions/runs/' in url and '/artifacts?' in url:
                clk.t = bo.PRIOR_FETCH_LIMIT_S                           # the listings used up the time, up to the limit
            elif url.startswith(bo.GITHUB_API) or url.startswith('https://blob.example'):
                clk.t += bo.HTTP_TIMEOUT_S
            self.assertGreaterEqual(clk.t, before)
            return inner.make(req)
        self.assertEqual(bo.prior_spend('o/r', GH_TOKEN, http, clock=clk, run_id=RUN_ID, run_attempt=ATTEMPT), Decimal('0.1'))
        self.assertEqual(set(timeouts), {bo.HTTP_TIMEOUT_S})
        return clk.t

    # ---- the cross-run total ----------------------------------------------------------------------------------
    def _zip(self, amount):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as z:
            z.writestr('ledger.json', json.dumps({'run_spend_usd': amount}))
        return buf.getvalue()

    def _art(self, i, name=None, expired=False, url=None, run=1, attempt=1):
        return {'id': i, 'name': name or f'{bo.LEDGER_PREFIX}{run}-{attempt}', 'expired': expired,
                'archive_download_url': url or f'{bo.GITHUB_API}/repos/o/r/actions/artifacts/{i}/zip'}

    def _gh(self, ledgers, expired=False, extra=(), run_pages=None, run_arts=None, zips=None, jump=None, run_status=None,
            run_attempt=None, jobs=None, run_conclusion=None, me_listed=True):
        """A fake GitHub. The workflow's runs (paged), each run's artifacts (paged), a 302 on the archive and a blob host.
        The REPO-WIDE artifact listing is also served, as 65 full pages of other artifacts: the real repo has ~6500."""
        calls, run_status = [], run_status or {}
        arts = [self._art(i, expired=expired, attempt=i + 1) for i in range(len(ledgers))] + list(extra)
        run_attempt, jobs = run_attempt or {}, jobs or {}
        run_arts = run_arts if run_arts is not None else {1: arts}
        run_pages = run_pages if run_pages is not None else [list(run_arts)]
        run_conclusion = run_conclusion or {}
        me = int(RUN_ID)
        if me_listed and not any(me in pg for pg in run_pages):      # the asking run is always in the real listing (S-c)
            run_pages = [list(pg) for pg in run_pages]
            run_pages[-1].append(me)
            run_status = {**run_status, me: 'in_progress'}
        raw = zips or {i: self._zip(a) for i, a in enumerate(ledgers)}

        def make(req):
            calls.append(req)
            url = req.full_url
            if jump:
                jump(url)
            page = int(url.rsplit('page=', 1)[1]) if 'page=' in url else 1
            if '/actions/workflows/' in url:
                ids = run_pages[page - 1] if page <= len(run_pages) else []
                def latest(i):      # the attempts the fake run's ledgers name, unless the test says otherwise
                    named = [int(m2.group(1)) for a in run_arts.get(i, []) if (m2 := re.fullmatch(rf'{bo.LEDGER_PREFIX}{i}-(\d+)', a['name']))]
                    return run_attempt.get(i, max(named, default=1))
                return _Resp(json.dumps({'total_count': 9999, 'workflow_runs': [
                    {'id': i, 'status': run_status.get(i, 'completed'), 'run_attempt': latest(i),
                     'conclusion': run_conclusion.get(i)} for i in ids]}).encode())
            m = re.search(r'/actions/runs/(\d+)/attempts/(\d+)/jobs\?', url)
            if m:
                return _Resp(json.dumps({'total_count': 1, 'jobs': jobs.get((int(m.group(1)), int(m.group(2))), [])}).encode())
            m = re.search(r'/actions/runs/(\d+)/artifacts\?', url)
            if m:
                body = run_arts.get(int(m.group(1)), [])
                return _Resp(json.dumps({'artifacts': body[(page - 1) * bo.LIST_PER_PAGE:page * bo.LIST_PER_PAGE]}).encode())
            if '/actions/artifacts?' in url:                            # the repo-wide listing: far more than 20 pages
                other = [self._art(k, name=f'other-{k}', url='https://never.example/z') for k in range(bo.LIST_PER_PAGE)]
                return _Resp(json.dumps({'total_count': 6500, 'artifacts': other}).encode())
            if url.startswith(bo.GITHUB_API):
                i = int(url.split('/artifacts/')[1].split('/')[0])
                raise http_error(302, b'', {'Location': f'https://blob.example/{i}'})
            return _Resp(raw[int(url.rsplit('/', 1)[1])])
        return Raising(make), calls

    def _runs_urls(self, calls):
        return [c.full_url for c in calls if '/actions/workflows/' in c.full_url]

    def test_prior_spend_sums_every_earlier_ledger_and_never_sends_the_token_to_the_blob_host(self):
        http, calls = self._gh(['0.692', '0.5'])
        self.assertEqual(bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT), Decimal('1.192'))
        blob = [c for c in calls if c.full_url.startswith('https://blob.example')]
        self.assertEqual(len(blob), 2)
        self.assertTrue(all(c.get_header('Authorization') is None for c in blob))
        self.assertTrue(all(c.get_header('Authorization') == 'Bearer ' + GH_TOKEN
                            for c in calls if c.full_url.startswith(bo.GITHUB_API)))

    def test_the_repo_wide_listing_is_never_used(self):
        # the repo has ~6500 artifacts (65 pages): reading the runs of THIS workflow is what keeps the answer small
        http, calls = self._gh(['0.25'])
        self.assertEqual(bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT), Decimal('0.25'))
        self.assertFalse([c for c in calls if '/actions/artifacts?' in c.full_url])
        self.assertTrue(all(f'/actions/workflows/{bo.WORKFLOW_FILE}/runs?' in u for u in self._runs_urls(calls)))
        self.assertLessEqual(len(calls), 5)
        self.assertTrue((ROOT / '.github' / 'workflows' / bo.WORKFLOW_FILE).is_file())   # the file the listing names exists

    def test_every_run_of_the_workflow_is_read_for_its_ledgers(self):
        a0, a1 = self._art(0, run=11), self._art(1, run=12)
        http, calls = self._gh([], run_arts={11: [a0], 12: [a1], 13: []}, run_pages=[[11, 12, 13]], run_status={13: 'queued'},
                               zips={0: self._zip('0.1'), 1: self._zip('0.2')})
        self.assertEqual(bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT), Decimal('0.3'))
        asked = [c.full_url for c in calls if '/actions/runs/' in c.full_url]
        self.assertEqual(len(asked), 3)

    def test_no_earlier_run_is_a_prior_spend_of_zero(self):
        http, _ = self._gh([], run_pages=[[]], run_arts={})
        self.assertEqual(bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT), ZERO)

    def test_other_artifacts_in_a_run_are_ignored(self):
        other = self._art(50, name='system-map', url='https://never.example/zip')    # never downloaded
        images = self._art(51, name='image-bakeoff-1', url='https://never.example/zip')
        http, calls = self._gh(['0.1'], extra=[other, images, self._art(0, name=f'{bo.LEDGER_PREFIX}77-2')])
        self.assertEqual(bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT), Decimal('0.2'))
        self.assertFalse([c for c in calls if 'never.example' in c.full_url])

    def test_a_ledger_name_that_does_not_fit_the_pattern_is_refused(self):
        # the run's own ledger (1-1) is present, so the refusal can only come from the odd name
        http, _ = self._gh(['0.1'], extra=[self._art(3, name=bo.LEDGER_PREFIX + 'x')], zips={0: self._zip('0.1'), 3: self._zip('0.1')})
        with self.assertRaises(bo.PriorSpendUnreadable) as cm:
            bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT)
        self.assertIn('unexpected name', str(cm.exception))

    def test_the_ledger_name_pattern_needs_a_run_and_an_attempt(self):
        for ok in ('image-bakeoff-ledger-123-1', 'image-bakeoff-ledger-9-12'):
            self.assertTrue(bo.LEDGER_NAME_RE.fullmatch(ok), ok)
        for bad in ('image-bakeoff-ledger-123', 'image-bakeoff-ledger-123-', 'image-bakeoff-ledger--1',
                    'image-bakeoff-ledger-x-1', 'image-bakeoff-ledger-1-1-1', 'image-bakeoff-ledger-1-a'):
            self.assertFalse(bo.LEDGER_NAME_RE.fullmatch(bad), bad)

    def test_the_run_listing_is_read_page_by_page_and_stops_at_a_short_page(self):
        full = list(range(100, 100 + bo.LIST_PER_PAGE))                   # 100 runs without artifacts
        http, calls = self._gh([], run_pages=[full, [999, int(RUN_ID)], []], run_arts={999: [self._art(0, run=999)]}, zips={0: self._zip('0.3')},
                               run_status={i: 'queued' for i in full})
        self.assertEqual(bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT), Decimal('0.3'))
        self.assertEqual(len(self._runs_urls(calls)), 2)                  # the short page ended it

    def test_a_single_short_page_is_one_run_listing_request(self):
        http, calls = self._gh(['0.1'])
        bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT)
        self.assertEqual(len(self._runs_urls(calls)), 1)
        self.assertEqual(len([c for c in calls if '/actions/runs/' in c.full_url]), 1)

    def test_a_run_listing_that_never_ends_is_refused(self):
        full = list(range(bo.LIST_PER_PAGE))
        http, calls = self._gh([], run_pages=[full] * (bo.MAX_RUN_PAGES + 3), run_arts={}, run_status={i: 'queued' for i in full})
        with self.assertRaises(bo.PriorSpendUnreadable) as cm:
            bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT)
        self.assertIn('run listing did not end', str(cm.exception))
        self.assertEqual(len(self._runs_urls(calls)), bo.MAX_RUN_PAGES)

    def test_an_artifact_listing_of_one_run_that_never_ends_is_refused(self):
        full = [self._art(k, name=f'other-{k}', url='https://never.example/z') for k in range(bo.LIST_PER_PAGE * 4)]
        http, calls = self._gh([], run_arts={5: full}, run_pages=[[5]])
        with self.assertRaises(bo.PriorSpendUnreadable) as cm:
            bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT)
        self.assertIn('did not end', str(cm.exception))
        self.assertEqual(len([c for c in calls if '/actions/runs/' in c.full_url]), bo.MAX_RUN_ARTIFACT_PAGES)

    def test_prior_spend_fails_closed(self):
        big = io.BytesIO()
        with zipfile.ZipFile(big, 'w') as z:
            z.writestr('ledger.json', json.dumps({'run_spend_usd': '0.1'}))
            z.writestr('pad', b'0' * (bo.MAX_LEDGER_ZIP_BYTES + 10))
        no_file = io.BytesIO()
        with zipfile.ZipFile(no_file, 'w') as z:
            z.writestr('other.json', '{}')
        no_runs_key = self._gh([])[0]
        no_runs_key.make = lambda r: _Resp(b'{"total_count": 1}')
        runs_not_list = self._gh([])[0]
        runs_not_list.make = lambda r: _Resp(b'{"workflow_runs": "x"}')
        inner, _ = self._gh(['0.1'])
        good = inner.make
        no_artifacts_key = Raising(lambda r: _Resp(b'{"nope": 1}') if '/actions/runs/' in r.full_url else good(r))
        arts_not_list = Raising(lambda r: _Resp(b'{"artifacts": "x"}') if '/actions/runs/' in r.full_url else good(r))
        cases = {
            'expired artifact': (self._gh(['0.1'], expired=True)[0], None),
            'api error': (Raising(lambda r: (_ for _ in ()).throw(http_error(403))), None),
            'network error': (Raising(lambda r: (_ for _ in ()).throw(error.URLError('down'))), None),
            'run listing without workflow_runs': (no_runs_key, None),
            'workflow_runs is not a list': (runs_not_list, None),
            'run artifacts listing without artifacts': (no_artifacts_key, None),
            'run artifacts is not a list': (arts_not_list, None),
            'impossible ledger': (self._gh(['-1'])[0], None),
            'NaN ledger': (self._gh(['NaN'])[0], None),
            'Infinity ledger': (self._gh(['Infinity'])[0], None),
            'not a number': (self._gh(['abc'])[0], None),
            'bad zip': (self._gh(['0.1'], zips={0: b'this is not a zip'})[0], None),
            'zip without ledger.json': (self._gh(['0.1'], zips={0: no_file.getvalue()})[0], None),
            'oversized zip': (self._gh(['0.1'], zips={0: big.getvalue()})[0], 'larger than expected'),
            'foreign archive url': (self._gh([], extra=[self._art(9, url='https://evil.example/zip')])[0], 'outside api.github.com'),
            'lookalike archive host': (self._gh([], extra=[self._art(9, url='https://api.github.com.evil.example/zip')])[0],
                                       'outside api.github.com'),
        }
        for name, (http, text) in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(bo.PriorSpendUnreadable) as cm:
                    bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT)
                self.assertNotIn(GH_TOKEN, str(cm.exception))
                if text:
                    self.assertIn(text, str(cm.exception))
        with self.assertRaises(bo.PriorSpendUnreadable):
            bo.prior_spend('', GH_TOKEN, Raising(lambda r: None), run_id=RUN_ID, run_attempt=ATTEMPT)
        with self.assertRaises(bo.PriorSpendUnreadable):
            bo.prior_spend('o/r', '', Raising(lambda r: None), run_id=RUN_ID, run_attempt=ATTEMPT)

    def test_the_foreign_archive_url_never_receives_the_token(self):
        http, calls = self._gh([], extra=[self._art(9, url='https://evil.example/zip')])
        with self.assertRaises(bo.PriorSpendUnreadable):
            bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT)
        self.assertFalse([c for c in calls if 'evil.example' in c.full_url])

    def test_a_redirect_that_is_not_https_is_refused(self):
        def make(req):
            if '/actions/workflows/' in req.full_url:
                return _Resp(json.dumps({'workflow_runs': [{'id': 1, 'status': 'completed', 'run_attempt': 1}, {'id': int(RUN_ID), 'status': 'in_progress', 'run_attempt': 1}]}).encode())
            if '/actions/runs/' in req.full_url:
                return _Resp(json.dumps({'artifacts': [self._art(1)]}).encode())
            if req.full_url.startswith(bo.GITHUB_API):
                raise http_error(302, b'', {'Location': 'http://blob.example/1'})
            raise AssertionError('followed a plain-http redirect')
        with self.assertRaises(bo.PriorSpendUnreadable) as cm:
            bo.prior_spend('o/r', GH_TOKEN, Raising(make), run_id=RUN_ID, run_attempt=ATTEMPT)
        self.assertIn('not https', str(cm.exception))

    def test_reading_the_ledgers_is_time_limited_before_every_request(self):
        for name, nth in (('the run artifacts request', 1), ('the archive request', 2)):
            clk, seen = Clock(), []

            def jump(url, clk=clk, seen=seen, nth=nth):
                seen.append(url)
                if len(seen) == nth:
                    clk.t += bo.PRIOR_FETCH_LIMIT_S + 1
            http, calls = self._gh(['0.1'], jump=jump)
            with self.subTest(where=name):
                with self.assertRaises(bo.PriorSpendUnreadable) as cm:
                    bo.prior_spend('o/r', GH_TOKEN, http, clock=clk, run_id=RUN_ID, run_attempt=ATTEMPT)
                self.assertIn('took too long', str(cm.exception))
                self.assertEqual(len(calls), nth)       # the request after the jump was never sent

    def test_a_missing_expired_flag_is_refused(self):
        art = self._art(1); del art['expired']
        http, _ = self._gh([], extra=[art])
        with self.assertRaises(bo.PriorSpendUnreadable):
            bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT)

    def test_an_earlier_run_without_a_ledger_artifact_is_refused_never_counted_as_zero(self):
        for status in ('completed', 'in_progress'):
            with self.subTest(status=status):
                http, _ = self._gh([], run_pages=[[7]], run_arts={7: [self._art(51, name='image-bakeoff-1')]},
                                   run_status={7: status})
                with self.assertRaises(bo.PriorSpendUnreadable) as cm:
                    bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT)
                self.assertIn('run 7', str(cm.exception))
                self.assertIn('no ledger artifact', str(cm.exception))
        http, _ = self._gh([], run_pages=[[7]], run_arts={})            # no artifact of any kind (expired images, nothing)
        with self.assertRaises(bo.PriorSpendUnreadable):
            bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT)

    def test_one_ledger_among_the_runs_does_not_excuse_another_run_without_one(self):
        http, _ = self._gh([], run_pages=[[7, 8]], run_arts={7: [self._art(0, run=7)], 8: []}, zips={0: self._zip('0.1')})
        with self.assertRaises(bo.PriorSpendUnreadable) as cm:
            bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT)
        self.assertIn('run 8', str(cm.exception))

    def test_a_run_that_has_not_started_and_this_run_need_no_ledger(self):
        # a queued run has spent nothing; THIS run (GITHUB_RUN_ID) uploads its ledger only at the end
        http, _ = self._gh([], run_pages=[[7, int(RUN_ID)]], run_arts={7: [self._art(0, run=7)], int(RUN_ID): []},
                           zips={0: self._zip('0.1')}, run_status={7: 'completed', int(RUN_ID): 'in_progress'})
        self.assertEqual(bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT), Decimal('0.1'))
        http, _ = self._gh([], run_pages=[[7]], run_arts={7: []}, run_status={7: 'queued'})
        self.assertEqual(bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT), ZERO)

    def test_an_earlier_attempt_of_this_run_is_still_counted(self):
        me = int(RUN_ID)
        http, _ = self._gh([], run_pages=[[me]], run_arts={me: [self._art(0, run=me, attempt=1)]},
                           zips={0: self._zip('0.4')}, run_status={me: 'in_progress'}, run_attempt={me: 2})
        self.assertEqual(bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt='2'), Decimal('0.4'))

    def test_a_rerun_whose_first_attempt_left_no_ledger_is_refused_not_counted_as_zero(self):
        # case A: this is attempt 2 of the running run; attempt 1 spent and uploaded nothing. The run id alone used to excuse it.
        me = int(RUN_ID)
        http, _ = self._gh([], run_pages=[[me]], run_arts={me: []}, run_status={me: 'in_progress'}, run_attempt={me: 2})
        with self.assertRaises(bo.PriorSpendUnreadable) as cm:
            bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt='2')
        self.assertIn(f'run {me} attempt 1 has no ledger artifact', str(cm.exception))
        # attempt 3 needs 1 AND 2
        http, _ = self._gh([], run_pages=[[me]], run_arts={me: [self._art(0, run=me, attempt=2)]}, zips={0: self._zip('0.1')},
                           run_status={me: 'in_progress'}, run_attempt={me: 3})
        with self.assertRaises(bo.PriorSpendUnreadable) as cm:
            bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt='3')
        self.assertIn('attempt 1', str(cm.exception))
        # the first attempt of the running run has nothing earlier to read
        http, calls = self._gh([], run_pages=[[me]], run_arts={me: []}, run_status={me: 'in_progress'})
        self.assertEqual(bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt='1'), ZERO)

    def test_an_earlier_run_needs_a_ledger_for_every_attempt_it_ran(self):
        # case B: run 7 ran twice; attempt 1's ledger is lost and attempt 2's is present. One ledger of the run is not enough.
        http, _ = self._gh([], run_pages=[[7]], run_arts={7: [self._art(0, run=7, attempt=2)]}, zips={0: self._zip('0.2')},
                           run_attempt={7: 2})
        with self.assertRaises(bo.PriorSpendUnreadable) as cm:
            bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT)
        self.assertIn('run 7 attempt 1 has no ledger artifact', str(cm.exception))
        http, _ = self._gh([], run_pages=[[7]], run_arts={7: [self._art(0, run=7, attempt=1), self._art(1, run=7, attempt=2)]},
                           zips={0: self._zip('0.2'), 1: self._zip('0.3')}, run_attempt={7: 2})
        self.assertEqual(bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT), Decimal('0.5'))
        # the listing says attempt 3 but only 1 and 2 are there: refused
        http, _ = self._gh([], run_pages=[[7]], run_arts={7: [self._art(0, run=7, attempt=1), self._art(1, run=7, attempt=2)]},
                           zips={0: self._zip('0.2'), 1: self._zip('0.3')}, run_attempt={7: 3})
        with self.assertRaises(bo.PriorSpendUnreadable) as cm:
            bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT)
        self.assertIn('attempt 3', str(cm.exception))

    def test_a_missing_or_malformed_run_attempt_is_refused(self):
        me = int(RUN_ID)
        for bad in ('', None, '0', 'x', '1.5', '-1', '01', ' 2', True, 2.0):
            with self.subTest(env=bad), self.assertRaises(bo.PriorSpendUnreadable):
                bo.prior_spend('o/r', GH_TOKEN, self._gh(['0.1'])[0], run_id=RUN_ID, run_attempt=bad)
        for listed in (None, 0, '2', 2.0, True, -1):                  # the runs listing must carry an integer attempt
            http, _ = self._gh([], run_pages=[[7]], run_arts={7: [self._art(0, run=7)]}, zips={0: self._zip('0.1')})
            inner = http.make
            http.make = lambda r, inner=inner, listed=listed: _Resp(json.dumps({'workflow_runs': [
                {'id': 7, 'status': 'completed', 'run_attempt': listed},
                {'id': int(RUN_ID), 'status': 'in_progress', 'run_attempt': 1}]}).encode()) if '/actions/workflows/' in r.full_url else inner(r)
            with self.subTest(listed=listed), self.assertRaises(bo.PriorSpendUnreadable):
                bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT)
        nokey = self._gh([])[0]
        nokey.make = lambda r: _Resp(('{"workflow_runs": [{"id": 7, "status": "completed"}, {"id": %s, "status": "in_progress", "run_attempt": 1}]}' % RUN_ID).encode())
        with self.assertRaises(bo.PriorSpendUnreadable):
            bo.prior_spend('o/r', GH_TOKEN, nokey, run_id=RUN_ID, run_attempt=ATTEMPT)

    def test_a_run_status_that_is_not_a_known_one_is_refused_never_taken_as_not_started(self):
        for status in ('Queued', 'QUEUED', 'COMPLETED', '', None, 'startup_failure', 'cancelled', 'in-progress', 'success', 5):
            for arts in ({7: []}, {7: [self._art(0, run=7)]}):          # with a ledger or without: the status itself is unknown
                http, _ = self._gh([], run_pages=[[7]], run_arts=arts, zips={0: self._zip('0.1')}, run_status={7: status})
                with self.subTest(status=status, ledger=bool(arts[7])), self.assertRaises(bo.PriorSpendUnreadable) as cm:
                    bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT)
                self.assertIn('unknown status', str(cm.exception))
        for status in bo.NEVER_STARTED:                                # the ones that mean "never started" need no ledger
            http, _ = self._gh([], run_pages=[[7]], run_arts={7: []}, run_status={7: status})
            with self.subTest(status=status):
                self.assertEqual(bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT), ZERO)
        self.assertEqual(set(bo.NEVER_STARTED), {'queued', 'pending', 'waiting', 'requested', 'action_required'})

    def test_a_queued_rerun_still_needs_the_ledgers_of_its_earlier_attempts(self):
        # attempt 2 of run 7 waits in the queue (status queued), attempt 1 ran and left nothing
        http, _ = self._gh([], run_pages=[[7]], run_arts={7: []}, run_status={7: 'queued'}, run_attempt={7: 2})
        with self.assertRaises(bo.PriorSpendUnreadable) as cm:
            bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT)
        self.assertIn('run 7 attempt 1', str(cm.exception))

    @staticmethod
    def _step(name='Bake-off', status='completed', conclusion='skipped', started_at=None):
        return {'name': name, 'status': status, 'conclusion': conclusion, 'started_at': started_at}

    @staticmethod
    def _job(steps=(), status='completed', conclusion='cancelled'):
        return {'name': 'bakeoff', 'status': status, 'conclusion': conclusion, 'steps': list(steps)}

    def test_a_run_that_never_reached_the_bakeoff_step_does_not_block_every_later_run(self):
        step, job = self._step, self._job
        never = {
            'cancelled while waiting in the concurrency queue (no steps)': [job()],
            'job skipped': [job(conclusion='skipped')],
            'job still queued': [job(status='queued', conclusion=None)],
            'failed before the ledger step': [job(conclusion='failure', steps=[
                step('Set up job', conclusion='success', started_at='2026-12-01T10:00:00Z'),
                step('Run actions/checkout@v5', conclusion='failure', started_at='2026-12-01T10:00:01Z'),
                # real shape (run 47390496555): GitHub sets started_at on a skipped step
                step(started_at='2026-12-04T17:49:12Z')])],
            'step queued': [job(conclusion=None, status='queued', steps=[step(status='queued', conclusion=None)])],
        }
        for name, jobs in never.items():
            http, calls = self._gh([], run_pages=[[7]], run_arts={7: []}, jobs={(7, 1): jobs})
            with self.subTest(case=name):
                self.assertEqual(bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT), ZERO)
                self.assertTrue([c for c in calls if c.full_url.endswith('/actions/runs/7/attempts/1/jobs?per_page=100')])
        # the jobs of the very attempt are read: attempt 2 excused by ITS jobs, attempt 1 by its own
        http, calls = self._gh([], run_pages=[[7]], run_arts={7: []}, run_attempt={7: 2},
                               jobs={(7, 1): [job()], (7, 2): [job()]})
        self.assertEqual(bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT), ZERO)
        http, _ = self._gh([], run_pages=[[7]], run_arts={7: []}, run_attempt={7: 2}, jobs={(7, 1): [job()]})
        with self.assertRaises(bo.PriorSpendUnreadable) as cm:
            bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT)
        self.assertIn('attempt 2', str(cm.exception))
        # the attempt of THIS run that a re-run follows is excused the same way
        me = int(RUN_ID)
        http, _ = self._gh([], run_pages=[[me]], run_arts={me: []}, jobs={(me, 1): [job()]})
        self.assertEqual(bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt='2'), ZERO)

    def test_a_run_that_may_have_spent_is_never_excused_by_its_jobs(self):
        step, job = self._step, self._job
        started = '2026-12-01T10:05:00Z'
        may_have_spent = {
            'step ran and failed': [job(conclusion='failure', steps=[step(conclusion='failure', started_at=started)])],
            'step succeeded': [job(conclusion='success', steps=[step(conclusion='success', started_at=started)])],
            'step cancelled while it ran': [job(steps=[step(conclusion='cancelled', started_at=started)])],
            'step in progress': [job(status='in_progress', conclusion=None, steps=[step(status='in_progress', conclusion=None, started_at=started)])],
            'step cancelled, even without started_at': [job(steps=[step(conclusion='cancelled')])],
            'step cancelled, with started_at': [job(steps=[step(conclusion='cancelled', started_at='2026-12-04T17:49:12Z')])],
            'step queued but with a started_at': [job(conclusion=None, status='queued', steps=[step(status='queued', conclusion=None, started_at=started)])],
            'step skipped but not completed': [job(steps=[step(status='in_progress', conclusion='skipped')])],
            'step in progress without started_at': [job(status='in_progress', conclusion=None, steps=[step(status='in_progress', conclusion=None)])],
            'job cancelled, other steps listed but not Bake-off': [job(steps=[step('Set up job', conclusion='success', started_at=started)])],
            'job failed with no steps': [job(conclusion='failure')],
            'job succeeded with no steps': [job(conclusion='success')],
            'two Bake-off steps': [job(steps=[step(), step()])],
            'one job never started, another ran': [job(), job(conclusion='failure', steps=[step(conclusion='failure', started_at=started)])],
            'no jobs at all': [],
        }
        for name, jobs in may_have_spent.items():
            http, _ = self._gh([], run_pages=[[7]], run_arts={7: []}, jobs={(7, 1): jobs})
            with self.subTest(case=name), self.assertRaises(bo.PriorSpendUnreadable) as cm:
                bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT)
            self.assertIn('no ledger artifact', str(cm.exception))

    def test_a_dispatch_cancelled_before_it_got_a_job_does_not_block_every_later_run(self):
        # real shape (runs 47379464480 and 47379464498): completed, cancelled, attempt 1, zero jobs, no artifacts
        for rid in (47379464480, 47379464498):
            http, calls = self._gh([], run_pages=[[rid]], run_arts={rid: []}, run_conclusion={rid: 'cancelled'},
                                   jobs={(rid, 1): []})
            with self.subTest(run=rid):
                self.assertEqual(bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT), ZERO)
                self.assertTrue([c for c in calls if c.full_url.endswith(f'/actions/runs/{rid}/attempts/1/jobs?per_page=100')])

    def test_the_cancelled_dispatch_excuse_is_only_for_the_provably_never_started_shape(self):
        job = self._job
        ok = dict(run_conclusion={7: 'cancelled'}, jobs={(7, 1): []})
        refused = {
            'conclusion failure': dict(ok, run_conclusion={7: 'failure'}),
            'conclusion success': dict(ok, run_conclusion={7: 'success'}),
            'conclusion missing': dict(ok, run_conclusion={}),
            'still in progress': dict(ok, run_status={7: 'in_progress'}),
            'it has a job that ran': dict(ok, jobs={(7, 1): [job(conclusion='failure')]}),
            'it has an artifact (images)': dict(ok, run_arts={7: [self._art(5, name='image-bakeoff-1')]}),
            'it has an artifact (anything)': dict(ok, run_arts={7: [self._art(5, name='other')]}),
            'attempt 2 (attempt 1 not covered by the run conclusion)': dict(ok, run_attempt={7: 2}, jobs={(7, 1): [], (7, 2): []}),
        }
        for name, kw in refused.items():
            kw = dict(kw); kw.setdefault('run_arts', {7: []})
            http, _ = self._gh([], run_pages=[[7]], **kw)
            with self.subTest(case=name), self.assertRaises(bo.PriorSpendUnreadable) as cm:
                bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT)
            self.assertIn('run 7', str(cm.exception))

    def test_a_running_run_missing_from_the_run_listing_is_refused(self):
        # its earlier attempts are checked only through its own entry: without it they would be skipped, so refuse
        for kw in (dict(), dict(run_attempt={7: 1})):
            http, _ = self._gh([], run_pages=[[7]], run_arts={7: [self._art(0, run=7)]}, zips={0: self._zip('0.1')},
                               me_listed=False, **kw)
            with self.assertRaises(bo.PriorSpendUnreadable) as cm:
                bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt='2')
            self.assertIn('running run is not in the run listing', str(cm.exception))
        http, _ = self._gh([], run_pages=[[]], run_arts={}, me_listed=False)          # an empty listing too
        with self.assertRaises(bo.PriorSpendUnreadable):
            bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT)

    def test_an_unreadable_jobs_answer_refuses(self):
        for name, body in (('not json', b'nope'), ('no jobs key', b'{"total_count": 0}'), ('jobs not a list', b'{"jobs": "x"}'),
                           ('job without steps', b'{"jobs": [{"status": "completed", "conclusion": "cancelled"}]}'),
                           ('steps not a list', b'{"jobs": [{"status": "completed", "conclusion": "cancelled", "steps": "x"}]}'),
                           ('step without started_at', b'{"jobs": [{"status": "completed", "conclusion": "cancelled", '
                                                       b'"steps": [{"name": "Bake-off", "status": "queued", "conclusion": null}]}]}'),
                           ('a full page of jobs', json.dumps({'jobs': [self._job()] * bo.JOBS_PER_PAGE}).encode())):
            http, _ = self._gh([], run_pages=[[7]], run_arts={7: []})
            inner = http.make
            http.make = lambda r, inner=inner, body=body: _Resp(body) if '/attempts/' in r.full_url else inner(r)
            with self.subTest(case=name), self.assertRaises(bo.PriorSpendUnreadable):
                bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT)
        http, _ = self._gh([], run_pages=[[7]], run_arts={7: []})
        inner = http.make

        def err(r):
            if '/attempts/' in r.full_url:
                raise http_error(404)
            return inner(r)
        http.make = err
        with self.assertRaises(bo.PriorSpendUnreadable):
            bo.prior_spend('o/r', GH_TOKEN, http, run_id=RUN_ID, run_attempt=ATTEMPT)

    def test_the_bakeoff_step_name_the_jobs_check_reads_is_the_workflows_step(self):
        self.assertIn(bo.BAKEOFF_STEP, [st.get('name') for st in self._steps()])
        self.assertEqual(len([st for st in self._steps() if st.get('name') == bo.BAKEOFF_STEP]), 1)

    def test_the_zero_ledger_is_made_before_the_checkout_and_outside_the_workspace(self):
        steps = self._steps()
        first = steps[0]
        self.assertNotIn('uses', first)
        self.assertIn('printf \'{"run_spend_usd": "0"}\' > "$RUNNER_TEMP/bakeoff-ledger/ledger.json"', first['run'])
        co = next(i for i, st in enumerate(steps) if str(st.get('uses', '')).startswith('actions/checkout'))
        self.assertGreater(co, 0)
        carry = next(st for st in steps if 'cp infra/worker-host/bakeoff-out/ledger.json' in str(st.get('run', '')))
        self.assertEqual(carry['if'], 'always()')
        self.assertEqual(carry['env']['BAKEOFF_OUTCOME'], '${{ steps.bakeoff.outcome }}')
        self.assertEqual(next(st for st in steps if st.get('name') == bo.BAKEOFF_STEP)['id'], 'bakeoff')
        self.assertIn('[ "$BAKEOFF_OUTCOME" = skipped ] && exit 0', carry['run'])      # only a step that never ran keeps the zero
        self.assertIn('cp infra/worker-host/bakeoff-out/ledger.json "$dest" || { rm -f "$dest"; echo', carry['run'])   # a failed copy leaves NO file: the upload fails loud

    # ---- B-1: a cancelled or timed-out run leaves the paid container running (dockerd owns it) -----------------------
    def _carry_step(self):
        return next(st for st in self._steps() if st.get('name', '').startswith('Carry the final ledger'))

    def _run_carry(self, outcome, *, rm_works=True, ps_works=True, copy=True):
        """Runs the REAL carry step script with a fake `docker` on PATH. The fake container is the orphan: while it exists it
        owns bakeoff-out/ledger.json; `docker rm -f` (when it works) stops it, and only then the ledger is final (1.2)."""
        import os, subprocess
        step = self._carry_step()
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / 'infra/worker-host/bakeoff-out').mkdir(parents=True)
            (root / 'temp/bakeoff-ledger').mkdir(parents=True)
            (root / 'infra/worker-host/bakeoff-out/ledger.json').write_text('{"run_spend_usd": "0.3"}')   # mid-spend
            if not copy:
                (root / 'infra/worker-host/bakeoff-out/ledger.json').unlink()
            (root / 'temp/bakeoff-ledger/ledger.json').write_text('{"run_spend_usd": "0"}')
            state, log = root / 'container-alive', root / 'docker.log'
            state.write_text('x')
            fake = root / 'bin'; fake.mkdir()
            (fake / 'docker').write_text(f"""#!/bin/bash
echo "$@" >> {log}
case "$1" in
  rm) [ "$2" = -f ] || exit 9
      {'rm -f ' + str(state) + '; echo ' + chr(39) + '{"run_spend_usd": "1.2"}' + chr(39) + ' > ' + str(root / 'infra/worker-host/bakeoff-out/ledger.json') if rm_works else 'exit 1'} ;;
  ps) {'exit 3' if not ps_works else ''}
      [ -e {state} ] && echo abc123 ; exit 0 ;;
  *) exit 9 ;;
esac
""")
            (fake / 'docker').chmod(0o755)
            env = {**os.environ, 'PATH': f'{fake}:{os.environ["PATH"]}', 'RUNNER_TEMP': str(root / 'temp'),
                   'BAKEOFF_OUTCOME': outcome, 'BAKEOFF_CONTAINER': 'bakeoff-5-1'}
            proc = subprocess.run(['bash', '-c', step['run']], cwd=root, env=env, capture_output=True, text=True, timeout=60)
            dest = root / 'temp/bakeoff-ledger/ledger.json'
            return proc, (dest.read_text() if dest.exists() else None), (log.read_text() if log.exists() else '')

    def test_the_orphan_container_is_removed_before_the_final_ledger_is_carried(self):
        for outcome in ('cancelled', 'failure', 'success'):
            with self.subTest(outcome=outcome):
                proc, dest, log = self._run_carry(outcome)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                self.assertIn('rm -f bakeoff-5-1', log)
                self.assertEqual(json.loads(dest), {'run_spend_usd': '1.2'})          # the FINAL ledger, not the mid-spend 0.3 or the zero

    def test_a_container_that_cannot_be_confirmed_gone_leaves_no_ledger_to_upload(self):
        for name, kw in (('rm fails, container stays', dict(rm_works=False)),
                         ('docker ps itself fails (daemon unreachable)', dict(ps_works=False))):
            with self.subTest(case=name):
                proc, dest, _ = self._run_carry('cancelled', **kw)
                self.assertNotEqual(proc.returncode, 0)
                self.assertIsNone(dest)                                              # the upload then fails loudly (if-no-files-found: error)
                self.assertIn('could not be confirmed stopped', proc.stdout)

    def test_a_bakeoff_step_that_never_ran_leaves_the_zero_ledger_and_touches_no_docker(self):
        proc, dest, log = self._run_carry('skipped')
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(json.loads(dest), {'run_spend_usd': '0'})
        self.assertEqual(log, '')

    def test_the_container_has_the_name_that_the_cleanup_removes(self):
        wf = self._wf()
        name = wf['jobs']['bakeoff']['env']['BAKEOFF_CONTAINER']
        self.assertEqual(name, 'bakeoff-${{ github.run_id }}-${{ github.run_attempt }}')
        run = next(st for st in self._steps() if st.get('id') == 'bakeoff')['run']
        self.assertIn('docker compose run --rm --name "$BAKEOFF_CONTAINER" ', run)
        carry = self._carry_step()['run']
        self.assertIn('docker rm -f "$BAKEOFF_CONTAINER"', carry)
        self.assertLess(carry.index('docker rm -f'), carry.index('cp infra/worker-host/bakeoff-out/ledger.json'))
        self.assertIn('rm -f "$dest"; echo "::error title=bakeoff container::', carry)       # unconfirmed: delete, fail loud
        self.assertEqual(self._carry_step()['if'], 'always()')

    def test_the_ledger_prep_step_fails_when_any_of_its_commands_fails(self):
        prep = next(st for st in self._steps() if st.get('name', '').startswith('Create the empty spend ledger'))['run']
        lines = [l.strip() for l in prep.strip().splitlines()]
        self.assertEqual(lines[0], 'set -eu')
        self.assertFalse([l for l in lines if '&&' in l])                       # no chain whose failing head is swallowed

    def test_a_missing_run_id_or_run_status_is_refused(self):
        for bad in ('', None, 'abc', '12x'):
            with self.subTest(run_id=bad, run_attempt=ATTEMPT), self.assertRaises(bo.PriorSpendUnreadable):
                # the asking run is left out of the listing so that only the run id check can refuse here
                bo.prior_spend('o/r', GH_TOKEN, self._gh(['0.1'], me_listed=False)[0], run_id=bad, run_attempt=ATTEMPT)
        nostatus = self._gh([])[0]
        nostatus.make = lambda r: _Resp(b'{"workflow_runs": [{"id": 7}]}')
        with self.assertRaises(bo.PriorSpendUnreadable):
            bo.prior_spend('o/r', GH_TOKEN, nostatus, run_id=RUN_ID, run_attempt=ATTEMPT)

    def test_main_writes_the_empty_ledger_before_it_reads_or_calls_anything(self):
        import os
        from unittest import mock
        seen = {}

        def unreadable(*a, **kw):
            seen['ledger'] = json.loads((Path(d) / 'ledger.json').read_text())      # already there when prior spend is read
            raise bo.PriorSpendUnreadable('x')
        env = {'REPLICATE_API_TOKEN': TOKEN, 'GITHUB_TOKEN': GH_TOKEN, 'GITHUB_REPOSITORY': 'o/r', 'GITHUB_RUN_ID': '77', 'GITHUB_RUN_ATTEMPT': '3'}
        with tempfile.TemporaryDirectory() as parent, mock.patch.dict(os.environ, env), redirect_stdout(io.StringIO()):
            d = str(Path(parent) / 'out' / 'nested')                                  # does not exist yet
            with mock.patch.object(bo, 'prior_spend', side_effect=unreadable) as ps:
                rc = bo.main(['--out', d, '--prior-spend', 'github'])
            self.assertEqual(rc, 2)
            self.assertEqual(seen['ledger'], {'run_spend_usd': '0'})
            self.assertEqual(json.loads((Path(d) / 'ledger.json').read_text()), {'run_spend_usd': '0'})   # and stays after the refusal
            self.assertEqual(ps.call_args.kwargs['run_id'], '77')
            self.assertEqual(ps.call_args.kwargs['run_attempt'], '3')
        with tempfile.TemporaryDirectory() as d2, mock.patch.dict(os.environ, {'REPLICATE_API_TOKEN': ''}), redirect_stdout(io.StringIO()):
            self.assertEqual(bo.main(['--out', d2, '--prior-spend', '0']), 2)          # even with no token at all
            self.assertEqual(json.loads((Path(d2) / 'ledger.json').read_text()), {'run_spend_usd': '0'})

    def test_main_refuses_without_a_run_attempt_before_any_request(self):
        import os
        from unittest import mock
        env = {'REPLICATE_API_TOKEN': TOKEN, 'GITHUB_TOKEN': GH_TOKEN, 'GITHUB_REPOSITORY': 'o/r', 'GITHUB_RUN_ID': '77'}
        for attempt in (None, ''):
            e = dict(env, **({} if attempt is None else {'GITHUB_RUN_ATTEMPT': attempt}))
            with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, e, clear=True), \
                    mock.patch.object(bo, '_OPEN', side_effect=AssertionError('a request was made')), \
                    mock.patch.object(bo, 'run', side_effect=AssertionError('the run started')), redirect_stdout(io.StringIO()) as out:
                self.assertEqual(bo.main(['--out', d, '--prior-spend', 'github']), 2)
            self.assertIn('run attempt', out.getvalue())

    def test_both_hops_of_the_ledger_read_are_bounded_before_the_size_check(self):
        wanted = []

        class Probe(_Resp):
            def read(self, n=-1):
                wanted.append(n)
                return super().read(n)

        def make(req):
            url = req.full_url
            if '/actions/workflows/' in url:
                return Probe(json.dumps({'workflow_runs': [{'id': 1, 'status': 'completed', 'run_attempt': 1}, {'id': int(RUN_ID), 'status': 'in_progress', 'run_attempt': 1}]}).encode())
            if '/actions/runs/' in url:
                return Probe(json.dumps({'artifacts': [self._art(1)]}).encode())
            if url.startswith(bo.GITHUB_API):
                raise http_error(302, b'', {'Location': 'https://blob.example/1'})
            return Probe(self._zip('0.1'))
        self.assertEqual(bo.prior_spend('o/r', GH_TOKEN, Raising(make), run_id=RUN_ID, run_attempt=ATTEMPT), Decimal('0.1'))
        self.assertEqual(wanted, [bo.MAX_LEDGER_ZIP_BYTES + 1] * 3)       # runs, run artifacts, the blob (2nd hop)

    def test_a_negative_prior_spend_is_refused_by_the_ledger(self):
        with self.assertRaises(ValueError):
            bo.Ledger(bo.HARD_CAP_USD, Decimal('-0.01'))
        self.assertEqual(bo.Ledger(bo.HARD_CAP_USD, Decimal('0')).spent, ZERO)

    # ---- the workflow is bound to the module -----------------------------------------------------------------
    def _wf(self):
        import yaml
        return yaml.safe_load((ROOT / '.github' / 'workflows' / 'image-bakeoff.yml').read_text(encoding='utf-8'))

    def _steps(self):
        return self._wf()['jobs']['bakeoff']['steps']

    def test_the_workflow_reads_the_prior_spend_and_hands_the_container_what_it_needs(self):
        runs = [st for st in self._steps() if 'omni_prod.image_bakeoff' in str(st.get('run', ''))]
        self.assertEqual(len(runs), 1)
        cmd = runs[0]['run']
        self.assertIn('--prior-spend github', cmd)
        self.assertNotRegex(cmd, r'--prior-spend (?!github)')
        self.assertIn('-e GITHUB_TOKEN -e GITHUB_REPOSITORY', cmd)
        self.assertEqual(runs[0]['env']['GITHUB_REPOSITORY'], '${{ github.repository }}')
        self.assertEqual(runs[0]['env']['GITHUB_TOKEN'], '${{ github.token }}')
        self.assertEqual(self._wf()['permissions'].get('actions'), 'read')

    def test_the_mount_the_out_dir_and_the_upload_path_agree(self):
        steps = self._steps()
        run = [st for st in steps if 'omni_prod.image_bakeoff' in str(st.get('run', ''))][0]
        up = [st for st in steps if 'ledger' in str(st.get('with', {}).get('name', ''))][0]
        self.assertIn('-v "$PWD/bakeoff-out:/out"', run['run'])
        self.assertIn('--out /out', run['run'])
        self.assertEqual(run['working-directory'], 'infra/worker-host')
        self.assertEqual(up['with']['path'], '${{ runner.temp }}/bakeoff-ledger/ledger.json')
        carry = [st for st in steps if 'bakeoff-out/ledger.json' in str(st.get('run', '')) and 'cp ' in st['run']]
        self.assertEqual(len(carry), 1)                              # the final ledger of the container reaches the upload path
        self.assertIn('cp infra/worker-host/bakeoff-out/ledger.json "$dest"', carry[0]['run'])
        self.assertIn('dest="$RUNNER_TEMP/bakeoff-ledger/ledger.json"', carry[0]['run'])

    def test_the_step_keeps_the_real_exit_code(self):
        run = [st for st in self._steps() if 'omni_prod.image_bakeoff' in str(st.get('run', ''))][0]['run']
        lines = [l.strip() for l in run.strip().splitlines()]
        self.assertIn('rc=0', lines)
        self.assertTrue(any(l.startswith('docker compose run') and l.endswith('|| rc=$?') for l in lines))
        self.assertEqual(lines[-1], 'exit $rc')

    def test_the_workflow_is_manual_only_with_read_permissions(self):
        wf = self._wf()
        triggers = wf.get('on', wf.get(True))
        self.assertEqual(sorted(triggers), ['workflow_dispatch'])
        self.assertEqual(wf['permissions'], {'contents': 'read', 'actions': 'read'})

    def test_the_ledger_upload_matches_what_the_module_reads(self):
        ups = [st for st in self._steps() if str(st.get('uses', '')).startswith('actions/upload-artifact')]
        ledger = [u for u in ups if 'ledger' in u['with']['name']]
        self.assertEqual(len(ledger), 1)
        w = ledger[0]['with']
        rendered = w['name'].replace('${{ github.run_id }}', '123').replace('${{ github.run_attempt }}', '2')
        self.assertRegex(rendered, bo.LEDGER_NAME_RE.pattern)       # the name the module will accept
        self.assertTrue(w['name'].startswith(bo.LEDGER_PREFIX))
        self.assertIn('github.run_id', w['name'])
        self.assertIn('github.run_attempt', w['name'])
        self.assertTrue(w['path'].endswith('/ledger.json'))
        self.assertEqual(w['if-no-files-found'], 'error')           # an unseen spend must be loud
        self.assertEqual(ledger[0]['if'], 'always()')
        images = [u for u in ups if u is not ledger[0]]
        self.assertEqual(len(images), 1)
        self.assertIn('github.run_attempt', images[0]['with']['name'])     # a re-run of failed jobs must not collide
        self.assertFalse(images[0]['with']['name'].startswith(bo.LEDGER_PREFIX))
        # and the module writes the file the step uploads
        self.assertEqual(Path(w['path']).name, 'ledger.json')

    def test_the_workflow_serialises_runs_and_never_cancels_one_that_is_spending(self):
        # two runs at once would each read the same prior spend and together pass the cap; cancelling a run mid-spend
        # would end it before its ledger is final
        self.assertEqual(self._wf()['concurrency'], {'group': 'image-bakeoff', 'cancel-in-progress': False})

    def test_the_ledger_exists_before_the_container_starts_and_the_run_id_reaches_it(self):
        steps = self._steps()
        names = [st.get('name', '') for st in steps]
        idx = {'ledger.json': next(i for i, st in enumerate(steps) if 'printf' in str(st.get('run', ''))
                                   and 'bakeoff-out/ledger.json' in str(st.get('run', ''))),
               'omni_prod.image_bakeoff': next(i for i, st in enumerate(steps) if 'omni_prod.image_bakeoff' in str(st.get('run', '')))}
        prep = steps[idx['ledger.json']]
        self.assertLess(idx['ledger.json'], idx['omni_prod.image_bakeoff'])
        self.assertEqual(prep['working-directory'], 'infra/worker-host')
        self.assertIn('bakeoff-out/ledger.json', prep['run'])
        self.assertEqual(json.loads(re.search(r"printf '(\{.*?\})'", prep['run']).group(1)), {'run_spend_usd': '0'})
        run = steps[idx['omni_prod.image_bakeoff']]
        self.assertNotIn('rm -rf', run['run'])                       # the container must not wipe the ledger just made
        self.assertIn('-e GITHUB_RUN_ID', run['run'])
        self.assertEqual(run['env']['GITHUB_RUN_ID'], '${{ github.run_id }}')
        self.assertIn('-e GITHUB_RUN_ATTEMPT', run['run'])           # the ledgers are per attempt: the module needs the number
        self.assertEqual(run['env']['GITHUB_RUN_ATTEMPT'], '${{ github.run_attempt }}')
        self.assertTrue(any('ledger' in n.lower() for n in names))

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
