"""Image model bake-off (owner 2026-11-30: US$2 total, hard stop here at US$1.90). Manual only: workflow image-bakeoff.

Runs four prompts for an Israeli boutique gelato shop (hero, cone close-up, flat-lay, a shop sign with Hebrew text) on
the Replicate models in MODELS, one image per prompt and model, and writes the images, results.json and a side-by-side
index.html contact sheet. Per image it records the model, the price with its quoted source, the latency and the licence.

Rules that make the cost safe:
  * the model list is closed: an unknown model is refused before any call (UnknownModel), no default, no guess;
  * the price of every model is a Decimal typed below WITH the line quoted from replicate.com (checked 2026-11-30);
  * a cumulative ledger charges the model's price BEFORE each call (a failed call stays charged: fail closed). A call
    that would take the total above the cap raises BudgetExceeded and ends the run non-zero. The cap can be lowered
    with --cap, never raised above HARD_CAP_USD;
  * the whole plan is priced before the first call and refused if it does not fit;
  * every wait is bounded (POLL_LIMIT_S), every download is capped (MAX_IMAGE_BYTES) and only from the output hosts;
  * the cap is TOTAL across runs (owner: US$2 in all): --prior-spend github reads the ledger.json of every earlier
    `image-bakeoff-ledger` artifact through the Actions API and refuses to start if prior + plan passes the cap. If the
    prior spend cannot be read (API error, expired artifact, bad file) the run is refused: fail closed. An earlier run
    (completed or still running, other than this one) that has NO ledger artifact is also refused: its spend is unknown,
    never counted as zero. For that to hold, main writes ledger.json (run_spend 0) first of all, before it reads
    anything, and the workflow creates it before the container starts and uploads it `if: always()`. A cancelled or
    timed-out run leaves the container running (dockerd owns it), so the workflow names it, `docker rm -f`s it and
    confirms it gone BEFORE it copies the final ledger; if it cannot confirm that, no ledger is uploaded and the next
    run refuses. Excused as never-started (spent nothing): a run or attempt whose Bake-off step was skipped or queued, a
    job that never listed its steps, or a cancelled dispatch with no job and no artifact (attempt 1 only);
  * authenticated calls use an opener that refuses redirects, so a token can never follow a redirect to another host;
  * the whole run stops starting new images after RUN_BUDGET_S, so the job timeout (workflow: 50 min) always holds.

    python -m omni_prod.image_bakeoff --out /out          # on the worker host (it holds REPLICATE_API_TOKEN)
"""
from __future__ import annotations

import argparse
import html
import io
import json
import os
import re
import sys
import time
import zipfile
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from urllib import error, parse, request

API = 'https://api.replicate.com/v1'
HARD_CAP_USD = Decimal('1.90')
PRICING_PAGE = 'https://replicate.com/pricing'
OUTPUT_HOSTS = ('replicate.delivery',)                      # a host or its subdomain
OUTPUT_EXACT_HOSTS = ('ai-gateway-outputs.0d37909e38d3e99c29fa2cd343ac421a.r2.cloudflarestorage.com',)   # shared bucket: exact
POLL_LIMIT_S = 180
POLL_EVERY_S = 2
MAX_IMAGE_BYTES = 25 * 1024 * 1024
HTTP_TIMEOUT_S = 90
# Time budget (the workflow's timeout-minutes must cover all three plus the other steps; a test derives the worst case
# from the real timeouts and attempt counts below by running the code with a clock that charges every call in full):
RUN_BUDGET_S = 1200                                          # no new image starts after this
DOWNLOAD_ATTEMPTS = 4                                        # _download: the first GET and at most 3 redirects, each up to HTTP_TIMEOUT_S
GH_GET_HOPS = 2                                              # _gh_get: the API call and the artifact redirect, each up to HTTP_TIMEOUT_S
# worst image: the last poll starts at most POLL_EVERY_S after the poll limit passes and may take HTTP_TIMEOUT_S, and a
# prediction that succeeds there is then downloaded (DOWNLOAD_ATTEMPTS requests); the submit is inside the poll limit
PER_IMAGE_WORST_S = POLL_LIMIT_S + POLL_EVERY_S + HTTP_TIMEOUT_S + DOWNLOAD_ATTEMPTS * HTTP_TIMEOUT_S
PRIOR_FETCH_LIMIT_S = 300                                    # reading the earlier ledgers: no new request starts after this
PRIOR_WORST_S = PRIOR_FETCH_LIMIT_S + GH_GET_HOPS * HTTP_TIMEOUT_S      # the request that starts at the limit
GITHUB_API = 'https://api.github.com'
LEDGER_PREFIX = 'image-bakeoff-ledger-'          # the workflow names each ledger <prefix><run id>-<run attempt>
LEDGER_NAME_RE = re.compile(r'image-bakeoff-ledger-\d+-\d+')
WORKFLOW_FILE = 'image-bakeoff.yml'              # the one workflow whose runs hold ledgers (the repo has thousands of artifacts)
LIST_PER_PAGE = 100
MAX_RUN_PAGES = 3                                # at most 300 runs of this manual workflow, else refuse
MAX_RUN_ARTIFACT_PAGES = 3                       # at most 300 artifacts in one run, else refuse
MAX_LEDGER_ZIP_BYTES = 1024 * 1024
REDIRECTS = (301, 302, 303, 307, 308)


class UnknownModel(ValueError):
    """A model that is not in MODELS: refused before any call."""


class DuplicateModel(ValueError):
    """The same model twice in --models: it would be called, and charged, twice."""


class PriorSpendUnreadable(RuntimeError):
    """The spend of earlier runs could not be read: the run is refused (fail closed)."""


class BudgetExceeded(RuntimeError):
    """A call that would take the cumulative spend above the cap: the run stops, loudly."""


@dataclass(frozen=True)
class Model:
    slug: str
    price_usd: Decimal
    price_quote: str          # the words of the page, copied
    price_source: str         # the page they were read on
    license: str
    extra: tuple              # (key, value) pairs added to the input, per the model's input schema (llms.txt, 2026-11-30)
    output_format: str | None  # None: the model has no output_format input


# Slugs and input names were read on replicate.com/<slug>/llms.txt on 2026-11-30. Excluded: google/imagen-4 (its price
# and input schema could not be read: the model page, /api and /llms.txt answered 404 or showed none) -- see ABSENT.
MODELS: dict[str, Model] = {m.slug: m for m in (
    Model('black-forest-labs/flux-schnell', Decimal('0.003'),
          'black-forest-labs/flux-schnell ... $3.00/ thousand output images', PRICING_PAGE,
          'Apache-2.0: "can be used for personal, scientific, and commercial purposes" (model page)',
          (('num_outputs', 1), ('go_fast', True)), 'jpg'),
    Model('black-forest-labs/flux-1.1-pro', Decimal('0.04'),
          'black-forest-labs/flux-1.1-pro ... $0.04/ output image', PRICING_PAGE,
          'BFL API agreement + BFL Terms of Service (model page); commercial terms not quoted there: verify before use',
          (('safety_tolerance', 2), ('prompt_upsampling', False)), 'jpg'),
    Model('black-forest-labs/flux-1.1-pro-ultra', Decimal('0.06'),
          'This model is available at a competitive price of $0.06 per image.',
          'https://replicate.com/black-forest-labs/flux-1.1-pro-ultra (readme)',
          'BFL API agreement + BFL Terms of Service (model page); commercial terms not quoted there: verify before use',
          (('safety_tolerance', 2), ('raw', False)), 'jpg'),
    Model('recraft-ai/recraft-v3', Decimal('0.04'),
          'This model is priced by output image. It costs $0.04 per output image, or 25 images for $1.',
          'https://replicate.com/recraft-ai/recraft-v3/api/schema',
          '"Outputs from this model can be sold or used in paid products." (model page; terms: recraft.ai/terms)',
          (), None),
    Model('ideogram-ai/ideogram-v3-turbo', Decimal('0.03'),
          'Turbo: fastest and cheapest at $0.03/image',
          'https://replicate.com/ideogram-ai/ideogram-v3-turbo (readme)',
          'not stated on the model page: verify Ideogram terms before use',
          (('magic_prompt_option', 'Off'),), None),
)}
ABSENT = {'google/imagen-4': 'not tested: price and input schema not readable on replicate.com (404), so not run'}

# (id, label, aspect_ratio, prompt, rtl)
PROMPTS = (
    ('hero', 'Full-width hero, display case', '16:9',
     'Photograph of an Israeli boutique gelato shop: a glass display case full of artisanal gelato in steel tubs, '
     'pistachio, strawberry, chocolate, lemon, warm golden light, shallow depth of field, full-width hero image '
     'with space on the left for a headline, no text.', False),
    ('cone', 'Close-up, one cone', '4:5',
     'Close-up photograph of a single gelato cone with one scoop of pistachio and one scoop of strawberry, held in a '
     'hand, soft warm window light, creamy texture with small pistachio pieces, blurred cafe background, no text.', False),
    ('flatlay', 'Top-down flat-lay, six cups', '1:1',
     'Top-down flat-lay photograph of six small paper cups of gelato in six different flavours (pistachio, '
     'strawberry, chocolate, lemon, vanilla, mango) arranged in a tidy grid on a light marble table, even soft light, '
     'clean catalog thumbnail style, no text.', False),
    ('sign', 'Hebrew text on a shop sign', '3:2',
     'Photograph of the front of an Israeli boutique gelato shop in the evening, a hanging wooden shop sign above the '
     'door with the Hebrew word "גלידריה" written clearly in large letters, warm light, a few customers, '
     'a street in Tel Aviv.', True),
)


def plan(models, prompts=PROMPTS):
    """Every (model, prompt) pair the run will call, in order. Unknown models are refused here."""
    chosen = []
    dupes = sorted({s for s in models if list(models).count(s) > 1})
    if dupes:
        raise DuplicateModel(f'duplicate model in the list: {", ".join(dupes)}')
    for slug in models:
        if slug not in MODELS:
            note = ABSENT.get(slug, 'not in the bake-off list')
            raise UnknownModel(f'unknown model {slug!r}: {note}; known: {", ".join(sorted(MODELS))}')
        chosen.append(MODELS[slug])
    return [(m, p) for m in chosen for p in prompts]


def plan_cost(pairs) -> Decimal:
    return sum((m.price_usd for m, _ in pairs), Decimal('0'))


class Ledger:
    """The running spend. charge() is called BEFORE the call and is never refunded: a failed call stays counted."""

    def __init__(self, cap: Decimal = HARD_CAP_USD, prior: Decimal = Decimal('0')) -> None:
        if cap <= 0 or cap > HARD_CAP_USD:
            raise ValueError(f'cap must be in (0, {HARD_CAP_USD}], got {cap}')
        if prior < 0:
            raise ValueError(f'prior spend cannot be negative, got {prior}')
        self.cap, self.prior, self.spent = cap, prior, prior    # spent counts the earlier runs too

    @property
    def run_spend(self) -> Decimal:
        return self.spent - self.prior

    def charge(self, amount: Decimal, label: str) -> Decimal:
        if self.spent + amount > self.cap:
            raise BudgetExceeded(f'{label}: {self.spent} + {amount} would pass the cap {self.cap}; nothing was called')
        self.spent += amount
        return self.spent


def _host_ok(url: str) -> bool:
    parts = parse.urlsplit(url)
    host = (parts.hostname or '').lower()
    if parts.scheme != 'https':
        return False
    return host in OUTPUT_EXACT_HOSTS or any(host == h or host.endswith('.' + h) for h in OUTPUT_HOSTS)


class _NoRedirect(request.HTTPRedirectHandler):
    """Refuses every redirect: the 3xx surfaces as an HTTPError, so an Authorization header is never re-sent elsewhere."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPEN = request.build_opener(_NoRedirect).open


def _clean(text: str, secrets=()) -> str:
    """Provider text on its way into a log line, a workflow command or the HTML: no secret, no newline, no '::'."""
    for sec in secrets:
        if sec:
            text = text.replace(sec, '[redacted]')
    return re.sub(r'::+', ' ', text.replace('\r', ' ').replace('\n', ' '))


def _api(method: str, url: str, token: str, body: dict | None = None, prefer_wait: bool = False, urlopen=None) -> dict:
    if not url.startswith(API + '/'):
        raise RuntimeError('refusing a request outside api.replicate.com/v1')
    headers = {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'}
    if prefer_wait:
        headers['Prefer'] = 'wait=60'
    req = request.Request(url, data=json.dumps(body).encode() if body is not None else None, headers=headers, method=method)
    try:
        with (urlopen or _OPEN)(req, timeout=HTTP_TIMEOUT_S) as resp:
            return json.loads(resp.read().decode('utf-8'))
    except error.HTTPError as exc:   # the body is Replicate's own error text, never our headers; cut it short
        text = _clean(exc.read(300).decode('utf-8', 'replace'), (token,))
        raise RuntimeError(f'HTTP {exc.code} from replicate: {text!r}') from None
    except (error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f'network error: {type(exc).__name__}') from None


def build_input(model: Model, prompt: tuple) -> dict:
    data = {'prompt': prompt[3], 'aspect_ratio': prompt[2]}
    data.update(dict(model.extra))
    if model.output_format:
        data['output_format'] = model.output_format
    return data


def _first_url(output) -> str:
    if isinstance(output, list) and output:
        output = output[0]
    if not isinstance(output, str):
        raise RuntimeError('the prediction has no output url')
    return output


def _download(url: str, urlopen=None) -> bytes:
    """GET an output image WITHOUT credentials. A redirect is followed (at most 3) only to another allow-listed https host."""
    opener = urlopen or _OPEN
    for _ in range(DOWNLOAD_ATTEMPTS):
        try:
            with opener(request.Request(url), timeout=HTTP_TIMEOUT_S) as resp:
                return resp.read(MAX_IMAGE_BYTES + 1)
        except error.HTTPError as exc:
            where = exc.headers.get('Location') if exc.code in REDIRECTS and exc.headers else None
            if not where:
                raise RuntimeError(f'download failed: HTTP {exc.code}') from None
            url = parse.urljoin(url, where)
            if not _host_ok(url):
                raise RuntimeError('redirect to a host that is not on the allow-list: ' + (parse.urlsplit(url).hostname or '?')) from None
    raise RuntimeError('too many redirects')


def run_one(model: Model, prompt: tuple, token: str, urlopen=None, sleep=time.sleep, clock=time.monotonic) -> dict:
    """One prediction: submit, wait (bounded), download. Returns the output bytes and the latency; raises on failure."""
    started = clock()
    pred = _api('POST', f'{API}/models/{model.slug}/predictions', token, {'input': build_input(model, prompt)},
                prefer_wait=True, urlopen=urlopen)
    while pred.get('status') in ('starting', 'processing'):
        if clock() - started > POLL_LIMIT_S:
            raise RuntimeError(f'still {pred.get("status")} after {POLL_LIMIT_S}s')
        get_url = (pred.get('urls') or {}).get('get', '')
        sleep(POLL_EVERY_S)
        pred = _api('GET', get_url, token, urlopen=urlopen)
    if pred.get('status') != 'succeeded':
        raise RuntimeError(f'prediction {pred.get("status")}: {str(pred.get("error"))[:200]}')
    url = _first_url(pred.get('output'))
    if not _host_ok(url):
        raise RuntimeError('output host is not on the allow-list: ' + (parse.urlsplit(url).hostname or '?'))
    data = _download(url, urlopen)
    if len(data) > MAX_IMAGE_BYTES:
        raise RuntimeError('image larger than the cap')
    if not data:
        raise RuntimeError('empty image')
    ext = parse.urlsplit(url).path.rsplit('.', 1)[-1].lower()
    ext = ext if ext in ('jpg', 'jpeg', 'png', 'webp') else 'img'
    predict_time = (pred.get('metrics') or {}).get('predict_time')
    return {'bytes': data, 'ext': ext, 'latency_s': round(clock() - started, 2),
            'predict_time_s': round(float(predict_time), 2) if isinstance(predict_time, (int, float)) else None,
            'prediction_id': str(pred.get('id', ''))}


def contact_sheet(rows: list[dict], models: list[Model], spent: Decimal, cap: Decimal) -> str:
    e = html.escape
    out = ['<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
           '<title>Image bake-off</title><style>body{font:14px system-ui;margin:16px;background:#fff;color:#111}'
           'table{border-collapse:collapse}td,th{border:1px solid #ccc;padding:6px;vertical-align:top;max-width:340px}'
           'img{max-width:320px;height:auto;display:block}.m{font-size:12px;color:#444}.f{color:#a00}'
           '@media (prefers-color-scheme:dark){body{background:#111;color:#eee}td,th{border-color:#444}.m{color:#bbb}}'
           '</style></head><body>',
           f'<h1>Image bake-off</h1><p>Spent (ledger): US${spent} of cap US${cap}. Prices are quoted from replicate.com, '
           'checked 2026-11-30.</p><table><tr><th>Prompt</th>' + ''.join(f'<th>{e(m.slug)}</th>' for m in models) + '</tr>']
    by = {(r['model'], r['prompt']): r for r in rows}
    for pid, label, ratio, text, rtl in PROMPTS:
        rtl_attr = ' dir="rtl"' if rtl else ''
        out.append(f'<tr><th>{e(label)}<div class="m">{e(ratio)}</div><div class="m"{rtl_attr}>{e(text)}</div></th>')
        for m in models:
            r = by.get((m.slug, pid))
            if r is None:
                out.append('<td class="m">not run</td>')
            elif r['status'] != 'ok':
                out.append(f'<td class="f">{e(r["status"])}: {e(r.get("error", ""))}</td>')
            else:
                out.append(f'<td><img src="{e(r["file"])}" alt="{e(m.slug)} {e(pid)}"><div class="m">'
                           f'price US${r["price_usd"]}<br>latency {r["latency_s"]}s (predict {r["predict_time_s"]}s)<br>'
                           f'price quote: {e(r["price_quote"])}<br>source: {e(r["price_source"])}<br>'
                           f'licence: {e(r["license"])}</div></td>')
        out.append('</tr>')
    out.append('</table></body></html>')
    return ''.join(out)


def _gh_get(url: str, token: str, urlopen=None) -> bytes:
    """GET on api.github.com with the token; a redirect (the artifact download) is followed ONCE, without the token."""
    if not url.startswith(GITHUB_API + '/'):
        raise PriorSpendUnreadable('refusing a request outside api.github.com')
    opener = urlopen or _OPEN
    headers = {'Authorization': 'Bearer ' + token, 'Accept': 'application/vnd.github+json',
               'X-GitHub-Api-Version': '2022-11-28'}
    try:
        with opener(request.Request(url, headers=headers), timeout=HTTP_TIMEOUT_S) as resp:
            return resp.read(MAX_LEDGER_ZIP_BYTES + 1)
    except error.HTTPError as exc:
        where = exc.headers.get('Location') if exc.code in REDIRECTS and exc.headers else None
        if not where:
            raise PriorSpendUnreadable(f'GitHub answered HTTP {exc.code}') from None
    target = parse.urljoin(url, where)
    if parse.urlsplit(target).scheme != 'https':
        raise PriorSpendUnreadable('the artifact redirect is not https')
    with opener(request.Request(target), timeout=HTTP_TIMEOUT_S) as resp:     # no Authorization: another host
        return resp.read(MAX_LEDGER_ZIP_BYTES + 1)


def _ledger_from_zip(raw: bytes) -> Decimal:
    if len(raw) > MAX_LEDGER_ZIP_BYTES:
        raise PriorSpendUnreadable('a ledger artifact is larger than expected')
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if 'ledger.json' not in z.namelist():
            raise PriorSpendUnreadable('a ledger artifact has no ledger.json')
        data = json.loads(z.read('ledger.json')[:65536].decode('utf-8'))
    amount = Decimal(str(data['run_spend_usd']))
    if not amount.is_finite() or amount < 0:
        raise PriorSpendUnreadable(f'a ledger holds an impossible spend: {amount}')
    return amount


NEVER_STARTED = ('queued', 'pending', 'waiting', 'requested', 'action_required')   # a run in these has not begun a job
STARTED = ('completed', 'in_progress')
BAKEOFF_STEP = 'Bake-off'                        # the workflow step name the jobs API is read for (a test ties them)
JOBS_PER_PAGE = 100


def _attempt_number(value) -> int:
    """A run attempt as the API or the environment gives it: a positive integer, never a bool, a float or text."""
    if isinstance(value, bool) or not isinstance(value, (int, str)) or not re.fullmatch(r'[1-9]\d{0,5}', str(value)):
        raise PriorSpendUnreadable('a run attempt is missing or malformed')
    return int(value)


def _bakeoff_never_started(jobs: list) -> bool:
    """True only when every job shows the Bake-off step never began: a step that is queued (no conclusion yet) or that
    GitHub concluded `skipped` (status completed; GitHub still sets started_at on a skipped step, run 47390496555, so
    started_at is read but is not the test), or (a job cancelled or skipped while it waited) a job with no steps at all.
    A step that is cancelled, failed, succeeded or running may have spent. Anything else, or anything unexpected in the
    answer, is False: the attempt may have spent."""
    if not jobs:
        return False
    for job in jobs:
        steps = job['steps']
        if not isinstance(steps, list):
            raise PriorSpendUnreadable('the jobs listing is malformed')
        mine = [st for st in steps if st['name'] == BAKEOFF_STEP]
        if len(mine) > 1 or (not mine and steps):
            return False
        if not mine:                                              # a job that never got to list its steps
            if not (job['status'] == 'queued' or job['conclusion'] in ('skipped', 'cancelled')):
                return False
            continue
        st = mine[0]
        started_at = st['started_at']                              # must be present (None or a time); not the test itself
        skipped = st['status'] == 'completed' and st['conclusion'] == 'skipped'
        waiting = st['status'] in ('queued', 'pending', 'waiting') and st['conclusion'] is None and started_at is None
        if not (skipped or waiting):
            return False
    return True


def prior_spend(repo: str, token: str, urlopen=None, clock=time.monotonic, *, run_id: str, run_attempt: str) -> Decimal:
    """The sum of run_spend_usd over every earlier `image-bakeoff-ledger-<run>-<attempt>` artifact. The runs of THIS
    workflow are listed (a repo-wide artifact listing is thousands of entries long), then each run's artifacts, then the
    ledger-named ones are read. Any failure to read it, an expired artifact or a listing that does not end included,
    raises PriorSpendUnreadable: the run is refused. Ledgers are per ATTEMPT, so every attempt 1..N of every earlier run
    (N = the run's `run_attempt` from the listing) must have its own ledger; for THIS run (GITHUB_RUN_ID) the attempts
    1..GITHUB_RUN_ATTEMPT-1 must, the running attempt not having uploaded yet. An attempt without a ledger is excused
    only when it provably never began: its run still waits (a status in NEVER_STARTED, latest attempt only) or the jobs
    API of that attempt shows the Bake-off step never started. A status that is not a known one (also null, or another
    case) refuses. The running run must itself be in the listing (else its earlier attempts would be skipped unseen).
    One more excuse: a completed run concluded `cancelled`, attempt 1, with no job and no artifact of any kind (a dispatch
    cancelled before it got a job). An unknown spend is never counted as zero."""
    if not re.fullmatch(r'\d+', str(run_id or '')):
        raise PriorSpendUnreadable('GITHUB_RUN_ID is missing or malformed')
    this_attempt = _attempt_number(run_attempt)
    if not re.fullmatch(r'[\w.-]+/[\w.-]+', repo or ''):
        raise PriorSpendUnreadable('GITHUB_REPOSITORY is missing or malformed')
    if not token:
        raise PriorSpendUnreadable('GITHUB_TOKEN is not set')
    started, total = clock(), Decimal('0')

    def fetch(url: str) -> bytes:
        if clock() - started > PRIOR_FETCH_LIMIT_S:
            raise PriorSpendUnreadable('reading the earlier ledgers took too long')
        return _gh_get(url, token, urlopen)

    def listing(url: str, key: str) -> list:
        items = json.loads(fetch(url).decode('utf-8'))[key]
        if not isinstance(items, list):
            raise PriorSpendUnreadable(f'the {key} listing is malformed')
        return items

    def jobs_of(rid: int, attempt: int) -> list:
        jobs = listing(f'{GITHUB_API}/repos/{repo}/actions/runs/{rid}/attempts/{attempt}/jobs?per_page={JOBS_PER_PAGE}', 'jobs')
        if len(jobs) >= JOBS_PER_PAGE:
            raise PriorSpendUnreadable(f'the jobs listing of run {rid} did not end in one page')
        return jobs

    try:
        runs_seen = []
        for page in range(1, MAX_RUN_PAGES + 1):
            runs = listing(f'{GITHUB_API}/repos/{repo}/actions/workflows/{WORKFLOW_FILE}/runs'
                           f'?per_page={LIST_PER_PAGE}&page={page}', 'workflow_runs')
            runs_seen += [(int(r['id']), r['status'], r['run_attempt'], r.get('conclusion')) for r in runs]
            if len(runs) < LIST_PER_PAGE:
                break                                          # the last page
        else:
            raise PriorSpendUnreadable(f'the run listing did not end in {MAX_RUN_PAGES} pages')
        if str(run_id) not in {str(r[0]) for r in runs_seen}:
            # the earlier attempts of THIS run are read only through its own listing entry: without it they would be skipped
            raise PriorSpendUnreadable('the running run is not in the run listing: its earlier attempts cannot be checked')
        for seen_id, status, listed_attempt, conclusion in runs_seen:
            mine = str(seen_id) == str(run_id)
            if mine:
                latest = this_attempt - 1                      # the running attempt has not uploaded; earlier ones must have
            else:
                if status not in NEVER_STARTED + STARTED:
                    raise PriorSpendUnreadable(f'run {seen_id} has an unknown status {str(status)[:30]!r}: its spend is unknown')
                latest = _attempt_number(listed_attempt)
            if not latest:
                continue                                       # attempt 1 of this run: nothing earlier to read
            found, n_artifacts = set(), 0
            for page in range(1, MAX_RUN_ARTIFACT_PAGES + 1):
                arts = listing(f'{GITHUB_API}/repos/{repo}/actions/runs/{seen_id}/artifacts'
                               f'?per_page={LIST_PER_PAGE}&page={page}', 'artifacts')
                n_artifacts += len(arts)
                for art in arts:
                    name = art['name']
                    if not name.startswith(LEDGER_PREFIX):
                        continue                               # the images artifact
                    if not LEDGER_NAME_RE.fullmatch(name):
                        raise PriorSpendUnreadable(f'a ledger artifact has an unexpected name: {name[:60]!r}')
                    if art['expired']:
                        raise PriorSpendUnreadable(f'ledger artifact {name} has expired: the earlier spend is unknown')
                    found.add(name)
                    total += _ledger_from_zip(fetch(str(art['archive_download_url'])))
                if len(arts) < LIST_PER_PAGE:
                    break
            else:
                raise PriorSpendUnreadable(f'the artifact listing of run {seen_id} did not end in {MAX_RUN_ARTIFACT_PAGES} pages')
            for attempt in range(1, latest + 1):
                if f'{LEDGER_PREFIX}{seen_id}-{attempt}' in found:
                    continue
                if not mine and attempt == latest and status in NEVER_STARTED:
                    continue                                   # this attempt still waits: it has spent nothing
                jobs = jobs_of(seen_id, attempt)
                if not jobs and not mine and attempt == latest == 1 and status == 'completed' and conclusion == 'cancelled' \
                        and n_artifacts == 0:
                    continue                                   # a dispatch cancelled before it got a job (runs 47379464480, 47379464498)
                if _bakeoff_never_started(jobs):
                    continue                                   # cancelled in the queue / failed before the step
                raise PriorSpendUnreadable(f'run {seen_id} attempt {attempt} has no ledger artifact: its spend is unknown')
    except PriorSpendUnreadable:
        raise
    except Exception as exc:   # noqa: BLE001 - every other failure is the same answer: unreadable, refuse
        raise PriorSpendUnreadable(f'could not read the earlier spend: {type(exc).__name__}') from None
    return total


def _flush(out_dir: Path, ledger: Ledger, rows: list[dict], models: list[Model]) -> None:
    """Written after every charge and every image, so a crash or a timeout leaves the true spend in the artifact."""
    (out_dir / 'results.json').write_text(json.dumps(
        {'cap_usd': str(ledger.cap), 'prior_spend_usd': str(ledger.prior), 'spent_usd': str(ledger.run_spend),
         'total_usd': str(ledger.spent), 'absent': ABSENT, 'rows': rows}, indent=1, ensure_ascii=False), encoding='utf-8')
    (out_dir / 'ledger.json').write_text(json.dumps({'run_spend_usd': str(ledger.run_spend)}), encoding='utf-8')
    (out_dir / 'index.html').write_text(contact_sheet(rows, models, ledger.spent, ledger.cap), encoding='utf-8')


def run(models: list[str], out_dir: Path, cap: Decimal, token: str, prior: Decimal, urlopen=None, sleep=time.sleep,
        clock=time.monotonic) -> int:
    pairs = plan(models)                      # unknown or duplicate model: raises before anything is called
    ledger = Ledger(cap, prior)
    total = plan_cost(pairs)
    if ledger.prior + total > ledger.cap:
        raise BudgetExceeded(f'earlier runs {ledger.prior} + this plan {total} is over the cap {ledger.cap}; nothing was called')
    print(f'::notice title=bakeoff plan::{len(pairs)} images, planned US${total}, earlier runs US${ledger.prior}, cap US${ledger.cap}')
    for slug, why in ABSENT.items():
        print(f'::notice title=bakeoff {slug}::{why}')
    (out_dir / 'images').mkdir(parents=True, exist_ok=True)
    done = [MODELS[s] for s in models]
    rows, failed, stopped, t0 = [], 0, False, clock()
    _flush(out_dir, ledger, rows, done)
    for model, prompt in pairs:
        label = f'{model.slug} {prompt[0]}'
        row = {'model': model.slug, 'prompt': prompt[0], 'price_usd': str(model.price_usd), 'price_quote': model.price_quote,
               'price_source': model.price_source, 'license': model.license}
        if clock() - t0 > RUN_BUDGET_S:
            row.update(status='not run: time stop', error=f'the run budget of {RUN_BUDGET_S}s is used up')
            rows.append(row); stopped = True
            print(f'::error title=bakeoff time stop::{RUN_BUDGET_S}s used up before {label}')
            break
        try:
            ledger.charge(model.price_usd, label)
        except BudgetExceeded as exc:
            row.update(status='not run: budget stop', error=str(exc)[:160])
            rows.append(row); stopped = True
            print(f'::error title=bakeoff budget stop::{exc}')
            break
        _flush(out_dir, ledger, rows + [dict(row, status='in flight')], done)     # the charge is on disk before the call
        try:
            res = run_one(model, prompt, token, urlopen=urlopen, sleep=sleep, clock=clock)
            name = f'images/{model.slug.replace("/", "__")}__{prompt[0]}.{res["ext"]}'
            (out_dir / name).write_bytes(res['bytes'])
            row.update(status='ok', file=name, latency_s=res['latency_s'], predict_time_s=res['predict_time_s'],
                       prediction_id=res['prediction_id'])
            print(f'::notice title=bakeoff {label}::ok {res["latency_s"]}s file={name} spent=US${ledger.run_spend}')
        except Exception as exc:   # one image failing is a result, not the end; the exit code reports it
            failed += 1
            msg = _clean(str(exc), (token,))[:200]
            row.update(status='failed', error=msg)
            print(f'::error title=bakeoff {label}::failed {msg} spent=US${ledger.run_spend}')
        rows.append(row)
        _flush(out_dir, ledger, rows, done)
    _flush(out_dir, ledger, rows, done)
    print(f'::notice title=bakeoff spend::this run US${ledger.run_spend}, all runs US${ledger.spent} of US${ledger.cap}; '
          f'{len([r for r in rows if r["status"] == "ok"])} ok, {failed} failed')
    return 1 if (failed or stopped) else 0


def _write_empty_ledger(out_dir: Path) -> None:
    """First act of a run: the ledger file exists (spend 0, true until a charge) before anything is read or called, so
    the workflow's upload always has a file and no run is ever left without a ledger artifact."""
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / 'ledger.json').write_text(json.dumps({'run_spend_usd': '0'}), encoding='utf-8')


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--out', required=True, help='directory for images/, results.json, ledger.json and index.html')
    ap.add_argument('--models', default=','.join(MODELS), help='comma list; an unknown or repeated name is an error')
    ap.add_argument('--cap', default=str(HARD_CAP_USD), help=f'US$ cap over ALL runs, at most {HARD_CAP_USD}')
    ap.add_argument('--prior-spend', required=True,
                    help='"github": read every earlier ledger artifact (GITHUB_REPOSITORY, GITHUB_TOKEN); or a US$ amount')
    args = ap.parse_args(argv)
    _write_empty_ledger(Path(args.out))
    token = os.environ.get('REPLICATE_API_TOKEN', '').strip()
    gh_token = os.environ.get('GITHUB_TOKEN', '').strip()
    if not token:
        print('::error title=bakeoff::REPLICATE_API_TOKEN is not set (no key was requested or printed)')
        return 2
    try:
        if args.prior_spend == 'github':
            prior = prior_spend(os.environ.get('GITHUB_REPOSITORY', ''), gh_token, run_id=os.environ.get('GITHUB_RUN_ID', ''),
                                run_attempt=os.environ.get('GITHUB_RUN_ATTEMPT', ''))
        else:
            prior = Decimal(args.prior_spend)
        return run([s.strip() for s in args.models.split(',') if s.strip()], Path(args.out), Decimal(args.cap), token, prior)
    except (UnknownModel, DuplicateModel, BudgetExceeded, PriorSpendUnreadable, ValueError, ArithmeticError) as exc:
        print(f'::error title=bakeoff refused::{_clean(str(exc), (token, gh_token))}')
        return 2


if __name__ == '__main__':
    sys.exit(main())
