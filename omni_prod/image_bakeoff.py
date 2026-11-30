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
  * every wait is bounded (POLL_LIMIT_S), every download is capped (MAX_IMAGE_BYTES) and only from the output hosts.

    python -m omni_prod.image_bakeoff --out /out          # on the worker host (it holds REPLICATE_API_TOKEN)
"""
from __future__ import annotations

import argparse
import html
import json
import os
import sys
import time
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


class UnknownModel(ValueError):
    """A model that is not in MODELS: refused before any call."""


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

    def __init__(self, cap: Decimal = HARD_CAP_USD) -> None:
        if cap <= 0 or cap > HARD_CAP_USD:
            raise ValueError(f'cap must be in (0, {HARD_CAP_USD}], got {cap}')
        self.cap, self.spent = cap, Decimal('0')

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


def _api(method: str, url: str, token: str, body: dict | None = None, prefer_wait: bool = False, urlopen=None) -> dict:
    if not url.startswith(API + '/'):
        raise RuntimeError('refusing a request outside api.replicate.com/v1')
    headers = {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'}
    if prefer_wait:
        headers['Prefer'] = 'wait=60'
    req = request.Request(url, data=json.dumps(body).encode() if body is not None else None, headers=headers, method=method)
    try:
        with (urlopen or request.urlopen)(req, timeout=HTTP_TIMEOUT_S) as resp:
            return json.loads(resp.read().decode('utf-8'))
    except error.HTTPError as exc:   # the body is Replicate's own error text, never our headers; cut it short
        raise RuntimeError(f'HTTP {exc.code} from replicate: {exc.read(300).decode("utf-8", "replace")!r}') from None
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
    with (urlopen or request.urlopen)(request.Request(url), timeout=HTTP_TIMEOUT_S) as resp:
        data = resp.read(MAX_IMAGE_BYTES + 1)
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


def run(models: list[str], out_dir: Path, cap: Decimal, token: str, urlopen=None, sleep=time.sleep) -> int:
    pairs = plan(models)                      # unknown model: raises before anything is called
    ledger = Ledger(cap)
    total = plan_cost(pairs)
    if total > ledger.cap:
        raise BudgetExceeded(f'the plan costs {total}, over the cap {ledger.cap}; nothing was called')
    print(f'::notice title=bakeoff plan::{len(pairs)} images, planned US${total}, cap US${ledger.cap}')
    for slug, why in ABSENT.items():
        print(f'::notice title=bakeoff {slug}::{why}')
    (out_dir / 'images').mkdir(parents=True, exist_ok=True)
    rows, failed, stopped = [], 0, False
    for model, prompt in pairs:
        label = f'{model.slug} {prompt[0]}'
        row = {'model': model.slug, 'prompt': prompt[0], 'price_usd': str(model.price_usd), 'price_quote': model.price_quote,
               'price_source': model.price_source, 'license': model.license}
        try:
            ledger.charge(model.price_usd, label)
        except BudgetExceeded as exc:
            row.update(status='not run: budget stop', error=str(exc)[:160])
            rows.append(row); stopped = True
            print(f'::error title=bakeoff budget stop::{exc}')
            break
        try:
            res = run_one(model, prompt, token, urlopen=urlopen, sleep=sleep)
            name = f'images/{model.slug.replace("/", "__")}__{prompt[0]}.{res["ext"]}'
            (out_dir / name).write_bytes(res['bytes'])
            row.update(status='ok', file=name, latency_s=res['latency_s'], predict_time_s=res['predict_time_s'],
                       prediction_id=res['prediction_id'])
            print(f'::notice title=bakeoff {label}::ok {res["latency_s"]}s file={name} spent=US${ledger.spent}')
        except Exception as exc:   # one image failing is a result, not the end; the exit code reports it
            failed += 1
            row.update(status='failed', error=str(exc)[:200])
            print(f'::error title=bakeoff {label}::failed {str(exc)[:200]} spent=US${ledger.spent}')
        rows.append(row)
    done = [MODELS[s] for s in models]
    (out_dir / 'results.json').write_text(json.dumps({'cap_usd': str(ledger.cap), 'spent_usd': str(ledger.spent),
                                                      'absent': ABSENT, 'rows': rows}, indent=1, ensure_ascii=False), encoding='utf-8')
    (out_dir / 'index.html').write_text(contact_sheet(rows, done, ledger.spent, ledger.cap), encoding='utf-8')
    print(f'::notice title=bakeoff spend::US${ledger.spent} of US${ledger.cap}; {len(rows) - failed} ok, {failed} failed')
    return 1 if (failed or stopped) else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--out', required=True, help='directory for images/, results.json and index.html')
    ap.add_argument('--models', default=','.join(MODELS), help='comma list; an unknown name is an error')
    ap.add_argument('--cap', default=str(HARD_CAP_USD), help=f'US$ cap, at most {HARD_CAP_USD}')
    args = ap.parse_args(argv)
    token = os.environ.get('REPLICATE_API_TOKEN', '').strip()
    if not token:
        print('::error title=bakeoff::REPLICATE_API_TOKEN is not set (no key was requested or printed)')
        return 2
    try:
        return run([s.strip() for s in args.models.split(',') if s.strip()], Path(args.out), Decimal(args.cap), token)
    except (UnknownModel, BudgetExceeded, ValueError, ArithmeticError) as exc:
        print(f'::error title=bakeoff refused::{exc}')
        return 2


if __name__ == '__main__':
    sys.exit(main())
