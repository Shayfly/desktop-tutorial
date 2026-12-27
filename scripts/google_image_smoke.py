#!/usr/bin/env python3
"""One-image live smoke test of the Google image provider (owner approval of the 0.0336 USD price, 2026-12-13).

It runs the REAL `omni_prod.providers.google_image.GoogleImageProvider` (submit then collect: the path the worker
uses) once, with a fixed tiny prompt, to verify the request shape and the model id that #734 left unverified.

GOOGLE_IMAGE_SMOKE_CALLS (the owner 2026-12-14, game art) chooses which ONE-call checks run:
  opaque       (unset = this) the one opaque image above, as #746 ran it.
  transparent  one transparent game sprite: the 'player' requirement of omni_prod/game_kit/art.py (`requirement_for`, the
               request the worker's game art makes) on OMNI_GOOGLE_IMAGE_TRANSPARENT_MODEL (default gemini-nano-banana-3),
               with `imageConfig.background: TRANSPARENT`; the bytes must be a PNG with an alpha channel and a see-through
               border (google_image.transparency), else the named failure NOT_TRANSPARENT.
  both         the two, one after the other: two paid calls, only when asked for by name.
  sample_sheet (the owner 2026-12-14: "do we have this level?" about a Pixar-style character sheet, and "עקביות
               בדמויות") ONE style, the five game roles (background, player, enemy, item, ground) twice: set A with
               independent per-role prompts (no shared anchor, no reference), set B with the shared style anchor as the
               verbatim prefix of every prompt and, after the player (generated first), the player's image as the
               reference of the other four. Ten images, each through the game art's own `requirement_for` (sprites
               transparent on the transparent model, background and ground opaque on OMNI_GOOGLE_IMAGE_MODEL, as a game
               build asks them), so the owner compares A and B with his own eyes. Hard caps in code, checked on
               the quotes BEFORE any call: at most MAX_SHEET_IMAGES images and MAX_SHEET_USD at the configured prices,
               else OVER_CAP and no call. Every answer is kept, a refused one too, so the owner can SEE it: the images
               and sheet.json (style, role, model, bytes, mime, alpha present, see-through shares, usage, cost_usd at
               the configured price) go to GOOGLE_IMAGE_SMOKE_SHEET_DIR (default google-image-sheet), which the workflow
               uploads. Alpha is read from the PNG bytes (google_image.transparency), never from the parameter; a sprite
               without it is an ::error line of its own and the run exits 1 after every image is written.
  game_parts   (the owner 2026-12-25: every part of a game drawn, none in code) ONE sheet with the four interface parts of the
               free games (omni_prod/game_parts.py: two buttons, the frame of the score, the frame of a health bar), one
               paid call, refused above MAX_PARTS_USD. The sheet is written to GOOGLE_IMAGE_SMOKE_PARTS_DIR as it came, BEFORE it is
               cut, so a refused one can be seen; then the four parts and parts.json, the files of omni_prod/game_free/ui/. The
               run changes nothing in the repository: the files become the shared set only through a pull request.
Any other value is the named failure BAD_CALLS, before any call.

Bounds, stated:
  * exactly ONE paid call per check (two only with `both`, ten only with `sample_sheet`): the provider is asked for one image (quantity 1). After the first HTTP 2xx answer any further
    request raises TOO_MANY_CALLS. The only repeat is the provider's OWN bounded 429 backoff (<= 4 tries, 60 s; a 429 is
    refused before anything is created, so it is not a paid call). No loop of ours, no retry on 5xx or timeout.
  * fail closed with a named error (`::error title=google-image-smoke::<NAME>: ...`, exit 1) on anything that is not a
    verified PNG/JPEG/WebP of the expected size.
  * prints ONLY: model id, HTTP outcome class, byte size, image type (and dimensions), usageMetadata token counts and the
    cost computed from the configured price. Never the key, a header or a response body. Nothing is saved to disk except
    the optional small JSON at GOOGLE_IMAGE_SMOKE_EVIDENCE (no key, no image bytes), redacted by secret_redaction.
"""
from __future__ import annotations

import base64
import json
import os
import pathlib
import sys
from decimal import Decimal
from urllib import error, request

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from omni_prod.capabilities import CapabilityRequirement  # noqa: E402
from omni_prod.providers.image_provider import MemorySubmissionJournal  # noqa: E402
from omni_prod.secret_redaction import redact  # noqa: E402

TITLE = 'google-image-smoke'
PROMPT = 'a single croissant on a plain table, photo'
DEFAULT_MODEL = 'gemini-nano-banana-2.1'
DEFAULT_TRANSPARENT_MODEL = 'gemini-nano-banana-3'
SPRITE_THEME = 'bright friendly 2D platformer, a small fox hero'
CALLS = {'opaque': ('opaque',), 'transparent': ('transparent',), 'both': ('opaque', 'transparent'),
         'sample_sheet': ('sample_sheet',), 'game_parts': ('game_parts',)}
MAX_PARTS_USD = Decimal('0.05')
DEFAULT_PARTS_DIR = 'google-game-parts'
# The sample sheet: ONE style, hard-coded (the game art's prompt adds the role and, for a sprite, the isolation).
SHEET_ANCHOR = ('Pixar-style 3D cartoon characters, soft studio lighting, rounded friendly shapes, rich materials; '
                'a cheerful forest adventure with a small fox hero')
# set A: each role written on its own, the way independent prompts are (no shared anchor, no reference)
SHEET_INDEPENDENT = {'player': 'Pixar-style 3D cartoon fox hero', 'enemy': 'Pixar-style 3D cartoon forest villain',
                     'item': 'Pixar-style 3D cartoon golden acorn', 'background': 'Pixar-style 3D cartoon forest landscape',
                     'ground': 'Pixar-style 3D cartoon forest floor'}
SHEET_ROLES = ('player', 'enemy', 'item', 'background', 'ground')      # the player first (game_kit.art.GENERATION_ORDER)
SHEET_SETS = ('A', 'B')
MAX_SHEET_IMAGES = 10
MAX_SHEET_USD = Decimal('0.50')
DEFAULT_SHEET_DIR = 'google-image-sheet'
MIN_BYTES = 1024
MAX_BYTES = 16 * 1024 * 1024


class SmokeFailure(Exception):
    def __init__(self, name: str, detail: str) -> None:
        super().__init__(name + ': ' + detail)
        self.name, self.detail = name, detail


class _Journal(MemorySubmissionJournal):
    durable = True      # process-local on purpose: this run keeps nothing


class _Store:
    def __init__(self) -> None:
        self._d: dict[str, bytes] = {}

    def get_bytes(self, key):
        return self._d[key]

    def put_bytes(self, key, value):
        self._d[key] = value


def _counting(inner, state):
    """Wraps the provider's own transport: counts calls and records the HTTP outcome class; adds no HTTP of its own."""
    def send(req, **kwargs):
        if state['ok']:
            raise SmokeFailure('TOO_MANY_CALLS', 'a second request after a successful answer was refused')
        state['calls'] += 1
        try:
            response = inner(req, **kwargs)
        except error.HTTPError as exc:
            state['outcome'] = str(exc.code // 100) + 'xx'
            raise
        status = int(getattr(response, 'status', 200) or 200)
        state['outcome'] = str(status // 100) + 'xx'
        if 200 <= status < 300:
            state['ok'] = True
        return response
    return send


def _webp_dimensions(data: bytes):
    """(width, height) from a WebP header (VP8 lossy, VP8L lossless, VP8X extended), or (None, None): the platform's one reader,
    providers.image_provider._webp_size (2026-12-21, W10 after #846), so the smoke checks a picture exactly as the build does."""
    from omni_prod.providers.image_provider import _webp_size
    return _webp_size(data)


def _failure(exc) -> SmokeFailure:
    """A provider exception as a named failure; its text passes the redaction layer (a key in it is never printed)."""
    if isinstance(exc, SmokeFailure):
        return exc
    from omni_prod.providers.image_provider import ProviderRateLimited
    name = ('RATE_LIMITED' if isinstance(exc, ProviderRateLimited)
            else 'NOT_TRANSPARENT' if 'not transparent' in str(exc)
            else 'OUTCOME_UNKNOWN' if type(exc).__name__ == 'CapabilityOutcomeUnknown'
            else 'REFUSED' if type(exc).__name__ in ('CapabilityProviderFailure', 'GoogleImageRefused')
            else 'PROVIDER_ERROR')
    return SmokeFailure(name, redact(type(exc).__name__ + ': ' + str(exc)))


def _tokens(usage) -> dict:
    if not isinstance(usage, dict):
        raise SmokeFailure('BAD_USAGE_METADATA', 'usageMetadata is a ' + type(usage).__name__ + ', not an object (an image was returned and may have been charged)')
    return {k: usage.get(k) for k in ('promptTokenCount', 'candidatesTokenCount', 'totalTokenCount')
            if isinstance(usage.get(k), int)}


def _first_usage(result):
    responses = result.usage.get('responses') if isinstance(result.usage, dict) else None
    return responses[0] if isinstance(responses, list) and responses else {}


def _opener(urlopen):
    if urlopen is None:
        from omni_prod.model_discovery import NoRedirect
        urlopen = request.build_opener(NoRedirect()).open
    return urlopen


def run(env, *, urlopen=None) -> dict:
    """Returns the evidence dict, or raises SmokeFailure."""
    key = str(env.get('GEMINI_API_KEY', '')).strip()
    if not key:
        raise SmokeFailure('MISSING_KEY', 'GEMINI_API_KEY is not set')
    cfg = {'GEMINI_API_KEY': key,
           'OMNI_GOOGLE_IMAGE_MODEL': str(env.get('OMNI_GOOGLE_IMAGE_MODEL') or DEFAULT_MODEL).strip(),
           'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': env.get('OMNI_GOOGLE_IMAGE_MAXIMUM_USD', ''),
           'OMNI_GOOGLE_IMAGE_PRICE_SOURCE': env.get('OMNI_GOOGLE_IMAGE_PRICE_SOURCE', ''),
           # the explicit, in-process opt-in of THIS one smoke call; the worker's own env is not touched
           'OMNI_ZERO_COST_MODE': '0', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '1'}
    from omni_prod.providers import google_image as gi
    if gi.readiness(cfg)['status'] != 'PARTIAL':
        raise SmokeFailure('NOT_CONFIGURED', gi.readiness(cfg)['reason'])
    maximum = gi.price(cfg)
    if maximum is None:
        raise SmokeFailure('NOT_CONFIGURED', 'a positive OMNI_GOOGLE_IMAGE_MAXIMUM_USD with an https price source is required')
    state = {'calls': 0, 'ok': False, 'outcome': 'none'}
    provider = gi.GoogleImageProvider(cfg, journal=_Journal(), artifact_store=_Store(), urlopen=_counting(_opener(urlopen), state))
    requirement = CapabilityRequirement('smoke', 'media.image.generate', 'smoke', True, quantity=1,
                                        constraints={'prompt': PROMPT})
    try:
        handle = provider.submit(requirement, idempotency_key='google-image-smoke')
        result = provider.collect(handle)
    except Exception as exc:
        raise _failure(exc) from None
    if len(result.payloads) != 1:
        raise SmokeFailure('NOT_AN_IMAGE', 'expected exactly one image payload, got ' + str(len(result.payloads)))
    data = result.payloads[0].data
    from omni_prod.providers.image_provider import sniff_image
    try:
        mime, width, height = sniff_image(data)
    except ValueError:
        raise SmokeFailure('NOT_AN_IMAGE', 'the bytes are not a PNG, JPEG or WebP image') from None
    if not MIN_BYTES <= len(data) <= MAX_BYTES:
        raise SmokeFailure('NOT_AN_IMAGE', 'the image is ' + str(len(data)) + ' bytes, outside ' + str(MIN_BYTES) + '..' + str(MAX_BYTES))
    if width is None or height is None:
        width, height = _webp_dimensions(data) if mime == 'image/webp' else (None, None)
    if width is None or height is None:
        raise SmokeFailure('NOT_AN_IMAGE', 'the ' + mime + ' header carries no readable dimensions')
    if width < 64 or height < 64:
        raise SmokeFailure('NOT_AN_IMAGE', 'the image is only ' + str(width) + 'x' + str(height))
    tokens = _tokens(_first_usage(result))
    return {'model': provider.model, 'http_outcome': state['outcome'], 'http_calls': state['calls'],
            'bytes': len(data), 'image_type': mime, 'width': width, 'height': height, 'usage_tokens': tokens,
            'cost_usd': str(maximum), 'price_source': provider.price_source}


def _transparent_config(env) -> dict:
    key = str(env.get('GEMINI_API_KEY', '')).strip()
    if not key:
        raise SmokeFailure('MISSING_KEY', 'GEMINI_API_KEY is not set')
    cfg = {'GEMINI_API_KEY': key,
           'OMNI_GOOGLE_IMAGE_MODEL': str(env.get('OMNI_GOOGLE_IMAGE_MODEL') or DEFAULT_MODEL).strip(),
           'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': env.get('OMNI_GOOGLE_IMAGE_MAXIMUM_USD', ''),
           'OMNI_GOOGLE_IMAGE_TRANSPARENT_MODEL': str(env.get('OMNI_GOOGLE_IMAGE_TRANSPARENT_MODEL')
                                                      or DEFAULT_TRANSPARENT_MODEL).strip(),
           'OMNI_GOOGLE_IMAGE_TRANSPARENT_MAXIMUM_USD': env.get('OMNI_GOOGLE_IMAGE_TRANSPARENT_MAXIMUM_USD', ''),
           'OMNI_GOOGLE_IMAGE_PRICE_SOURCE': env.get('OMNI_GOOGLE_IMAGE_PRICE_SOURCE', ''),
           'OMNI_ZERO_COST_MODE': '0', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '1'}
    from omni_prod.providers import google_image as gi
    if gi.readiness(cfg)['status'] != 'PARTIAL':
        raise SmokeFailure('NOT_CONFIGURED', gi.readiness(cfg)['reason'])
    return cfg


def run_transparent(env, *, urlopen=None) -> dict:
    """One transparent sprite through the game art's own requirement; returns the evidence dict or raises SmokeFailure."""
    cfg = _transparent_config(env)
    from omni_prod.providers import google_image as gi
    state = {'calls': 0, 'ok': False, 'outcome': 'none'}
    provider = gi.GoogleImageProvider(cfg, journal=_Journal(), artifact_store=_Store(), urlopen=_counting(_opener(urlopen), state))
    from omni_prod.game_kit.art import requirement_for
    requirement = requirement_for('player', SPRITE_THEME)
    try:
        quote = provider.quote(requirement)
        handle = provider.submit(requirement, idempotency_key='google-image-smoke-transparent')
        result = provider.collect(handle)
    except Exception as exc:
        raise _failure(exc) from None
    if len(result.payloads) != 1:
        raise SmokeFailure('NOT_AN_IMAGE', 'expected exactly one image payload, got ' + str(len(result.payloads)))
    data = result.payloads[0].data
    if not MIN_BYTES <= len(data) <= MAX_BYTES:
        raise SmokeFailure('NOT_AN_IMAGE', 'the transparent image is ' + str(len(data)) + ' bytes, outside the bounds')
    seen = gi.transparency(data)        # checked again here, on the bytes collect returned, not only inside the provider
    if not seen['ok']:
        raise SmokeFailure('NOT_TRANSPARENT', seen['reason'])
    if min(seen['width'], seen['height']) < 64:
        raise SmokeFailure('NOT_AN_IMAGE', 'the transparent image is only ' + str(seen['width']) + 'x' + str(seen['height']))
    return {'model': result.payloads[0].provenance.get('model'), 'http_outcome': state['outcome'],
            'http_calls': state['calls'], 'bytes': len(data), 'image_type': 'image/png', 'width': seen['width'],
            'height': seen['height'], 'alpha_channel': seen['alpha_channel'],
            'clear_share': round(seen['clear_share'], 4), 'clear_border_share': round(seen['clear_border_share'], 4),
            'usage_tokens': _tokens(_first_usage(result)), 'cost_usd': str(quote.maximum_cost_usd),
            'price_source': provider.price_source}


def _bounded(inner, state, limit):
    """The sheet's transport: at most `limit` successful answers (one per planned image); any request after them is
    refused. The provider's own 429 backoff is the only repeat (a 429 creates nothing)."""
    def send(req, **kwargs):
        if state['ok'] >= limit:
            raise SmokeFailure('TOO_MANY_CALLS', 'a request after the ' + str(limit) + ' planned images was refused')
        state['calls'] += 1
        response = inner(req, **kwargs)
        if 200 <= int(getattr(response, 'status', 200) or 200) < 300:
            state['ok'] += 1
        return response
    return send


def plan_sheet(provider, sets=SHEET_SETS) -> tuple[list, Decimal]:
    """[(set, role, quote)] and the total of the quotes; OVER_CAP before any call above the caps. A set B image after the
    player is quoted without its reference (the reference does not change the price: 1K output, the configured price)."""
    from omni_prod.game_kit.art import requirement_for
    planned = [(name, role) for name in sets for role in SHEET_ROLES]
    if len(planned) > MAX_SHEET_IMAGES:
        raise SmokeFailure('OVER_CAP', str(len(planned)) + ' images planned, the sample sheet allows ' + str(MAX_SHEET_IMAGES)
                           + '; no call was made')
    quoted = [(name, role, provider.quote(requirement_for(role, SHEET_ANCHOR))) for name, role in planned]
    total = sum((q.maximum_cost_usd for *_r, q in quoted), Decimal('0'))
    if total > MAX_SHEET_USD:
        raise SmokeFailure('OVER_CAP', 'the sheet would cost ' + str(total) + ' USD at the configured prices, over '
                           + str(MAX_SHEET_USD) + '; no call was made')
    return quoted, total


def _sheet_requirement(name, role, player):
    from omni_prod.game_kit.art import requirement_for
    if name == 'A':
        return requirement_for(role, SHEET_INDEPENDENT[role])
    return requirement_for(role, SHEET_ANCHOR, reference=player if role != 'player' else None)


def run_sheet(env, *, urlopen=None, out=print) -> tuple[dict, list]:
    """The sample sheet. Returns (sheet.json's content, [problems]); raises SmokeFailure before any call when refused."""
    cfg = _transparent_config(env)
    from omni_prod.providers import google_image as gi
    if gi.price(cfg) is None:
        raise SmokeFailure('NOT_CONFIGURED', 'a positive OMNI_GOOGLE_IMAGE_MAXIMUM_USD with an https price source is required')
    folder = pathlib.Path(str(env.get('GOOGLE_IMAGE_SMOKE_SHEET_DIR') or DEFAULT_SHEET_DIR).strip())
    state = {'calls': 0, 'ok': 0}
    provider = gi.GoogleImageProvider(cfg, journal=_Journal(), artifact_store=_Store(),
                                      urlopen=_bounded(_opener(urlopen), state, 0))      # no call before the plan passed
    quoted, total = plan_sheet(provider)
    provider.urlopen = _bounded(_opener(urlopen), state, len(quoted))     # exactly the planned number of answers
    folder.mkdir(parents=True, exist_ok=True)
    rows, problems, player = [], [], None
    for name, role, quote in quoted:
        req = _sheet_requirement(name, role, player)
        transparent = req.constraints.get('background') == 'transparent'
        row = {'set': name, 'role': role, 'transparent_asked': transparent,
               'shared_anchor': req.constraints['prompt'].startswith(SHEET_ANCHOR + '\n'),
               'reference': 'reference_image' in req.constraints,
               'model': provider.transparent_model if transparent else provider.model,
               'cost_usd': str(quote.maximum_cost_usd), 'cost_basis': 'configured price, not billed'}
        try:
            # The provider's own request and checks (its _generate), one call per image; this run keeps nothing, so
            # the journal of submit() would add nothing. A refused transparent answer is kept so it can be SEEN.
            prompt = provider._validate(req)
            provider._transparent(req)
            reference = provider._reference(req, row['model'])
            try:
                made = provider._generate(prompt, req.constraints['aspect_ratio'], transparent=transparent,
                                          reference=reference)
            except gi.GoogleImageNotTransparent as exc:
                if exc.image is None:
                    raise
                made, row['provider_refusal'] = exc.image, redact(str(exc))
            data = base64.b64decode(made['data'], validate=True)
            row['usage_tokens'] = _tokens(made.get('usage') or {})
        except Exception as exc:          # noqa: BLE001 -- every image is said, the next one is still asked
            failure = _failure(exc)
            row['error'] = failure.name + ': ' + failure.detail
            problems.append('set ' + name + '/' + role + ' ' + row['error'])
            rows.append(row)
            continue
        mime = made['mime']
        if name == 'B' and role == 'player':
            player = (data, mime)           # set B's reference for the four roles after it
        seen = gi.transparency(data) if mime == 'image/png' else {'alpha_channel': False, 'ok': False,
                                                                   'clear_share': 0.0, 'clear_border_share': 0.0,
                                                                   'reason': 'the answer is ' + mime + ', not a PNG'}
        file = 'set' + name + '-' + role + '.' + {'image/png': 'png', 'image/jpeg': 'jpg', 'image/webp': 'webp'}[mime]
        (folder / file).write_bytes(data)
        row.update(file=file, bytes=len(data), mime=mime, alpha_channel=bool(seen['alpha_channel']),
                   see_through=bool(seen['ok']), clear_share=round(seen['clear_share'], 4),
                   clear_border_share=round(seen['clear_border_share'], 4))
        if transparent and not seen['ok']:
            row['alpha_problem'] = seen['reason']
            problems.append('set ' + name + '/' + role + ' came back WITHOUT a real transparent background: ' + seen['reason'])
        rows.append(row)
    sheet = {'style_anchor': SHEET_ANCHOR, 'independent_prompts': dict(SHEET_INDEPENDENT), 'images': rows,
             'planned_images': len(quoted), 'http_calls': state['calls'], 'total_cost_usd': str(total),
             'cost_basis': 'configured prices, not billed', 'caps': {'images': MAX_SHEET_IMAGES, 'usd': str(MAX_SHEET_USD)}}
    (folder / 'sheet.json').write_text(redact(json.dumps(sheet, indent=1, sort_keys=True)) + '\n')
    return sheet, problems


def run_parts(env, *, urlopen=None) -> dict:
    """One sheet of interface parts, cut and checked by the game's own cutter; returns the evidence dict or raises SmokeFailure."""
    try:          # what cuts the sheet is loaded first: a missing library costs nothing
        import numpy  # noqa: F401
        import PIL  # noqa: F401
        from omni_prod import game_parts
        from omni_prod.game_studio_art import ArtError
    except ImportError as exc:
        raise SmokeFailure('NOT_CONFIGURED', 'a library that cuts the sheet is missing (' + str(exc) + '); no call was made') from None
    cfg = _transparent_config(env)
    from omni_prod.providers import google_image as gi
    if gi.price(cfg) is None:
        raise SmokeFailure('NOT_CONFIGURED', 'a positive OMNI_GOOGLE_IMAGE_MAXIMUM_USD with an https price source is required')
    folder = pathlib.Path(str(env.get('GOOGLE_IMAGE_SMOKE_PARTS_DIR') or DEFAULT_PARTS_DIR).strip())
    state = {'calls': 0, 'ok': False, 'outcome': 'none'}
    provider = gi.GoogleImageProvider(cfg, journal=_Journal(), artifact_store=_Store(), urlopen=_counting(_opener(urlopen), state))
    requirement = CapabilityRequirement('game-parts', 'media.image.generate', 'the interface parts of the free games', True, quantity=1,
                                        constraints={'prompt': game_parts.sheet_prompt(), 'aspect_ratio': '1:1'})
    try:
        cost = provider.quote(requirement).maximum_cost_usd
        if cost > MAX_PARTS_USD:
            raise SmokeFailure('OVER_CAP', 'the sheet is quoted at ' + str(cost) + ' USD, over ' + str(MAX_PARTS_USD) + '; no call was made')
        result = provider.collect(provider.submit(requirement, idempotency_key='google-image-smoke-game-parts'))
    except SmokeFailure:
        raise
    except Exception as exc:
        raise _failure(exc) from None
    if len(result.payloads) != 1:
        raise SmokeFailure('NOT_AN_IMAGE', 'expected exactly one image payload, got ' + str(len(result.payloads)))
    data = result.payloads[0].data
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'sheet.bin').write_bytes(data)          # as it came, before the cut: a refused sheet is kept, so that it can be seen
    from omni_prod.providers.image_provider import sniff_image
    try:
        mime = sniff_image(data)[0]
    except ValueError:
        raise SmokeFailure('NOT_AN_IMAGE', 'the bytes are not a PNG, JPEG or WebP image') from None
    (folder / 'sheet.bin').rename(folder / ('sheet.' + {'image/png': 'png', 'image/jpeg': 'jpg', 'image/webp': 'webp'}[mime]))
    try:
        parts = game_parts.cut_parts(data)
    except ArtError as exc:
        raise SmokeFailure('PARTS_REFUSED', str(exc) + ' (the sheet is kept in the artifact; ' + str(cost) + ' USD were spent)') from None
    game_parts.write_set(folder, parts, {'model': provider.model, 'cost_usd': str(cost), 'cost_basis': 'configured price, not billed'})
    return {'model': provider.model, 'http_calls': state['calls'], 'parts': {n: str(p['w']) + 'x' + str(p['h']) for n, p in parts.items()}, 'cost_usd': str(cost)}


def _line(title_suffix: str, text: str) -> str:
    return '::notice title=' + TITLE + title_suffix + '::' + redact(' '.join(text.split()))


def main(env=None, *, urlopen=None, out=print) -> int:
    env = os.environ if env is None else env
    which = str(env.get('GOOGLE_IMAGE_SMOKE_CALLS') or 'opaque').strip()
    if which not in CALLS:
        out('::error title=' + TITLE + '::BAD_CALLS: GOOGLE_IMAGE_SMOKE_CALLS must be one of ' + ', '.join(CALLS)
            + ', not ' + redact(repr(which)[:40]) + '; no call was made')
        return 1
    found = {}
    try:
        for check in CALLS[which]:
            found[check] = {'opaque': run, 'transparent': run_transparent,
                            'game_parts': run_parts,
                            'sample_sheet': lambda e, urlopen: run_sheet(e, urlopen=urlopen, out=out)}[check](env, urlopen=urlopen)
    except SmokeFailure as exc:
        out('::error title=' + TITLE + '::' + redact(' '.join((exc.name + ': ' + exc.detail).split())))
        return 1
    if 'game_parts' in found:
        ev = found['game_parts']
        out(_line('-parts', 'model=' + str(ev['model']) + ' http_calls=' + str(ev['http_calls']) + ' '
                  + ' '.join(n + '=' + size for n, size in ev['parts'].items()) + ' cost_usd=' + ev['cost_usd'] + ' (configured price, not a billed amount)'))
        return 0
    if 'sample_sheet' in found:
        sheet, problems = found['sample_sheet']
        for row in sheet['images']:
            out(_line('-sheet', ' '.join(k + '=' + str(row[k]) for k in ('set', 'role', 'model', 'shared_anchor', 'reference',
                                                                         'mime', 'bytes', 'alpha_channel', 'see_through', 'cost_usd')
                                         if k in row) + (' usageMetadata=' + json.dumps(row['usage_tokens'], sort_keys=True)
                                                         if 'usage_tokens' in row else '')))
        out(_line('-sheet-total', 'images=' + str(sheet['planned_images']) + ' http_calls=' + str(sheet['http_calls'])
                  + ' cost_usd=' + sheet['total_cost_usd'] + ' (configured prices, not a billed amount)'))
        for problem in problems:
            out('::error title=' + TITLE + '-sheet::' + redact(' '.join(problem.split())))
        return 1 if problems else 0
    if 'opaque' in found:
        _report(found['opaque'], out)
    if 'transparent' in found:
        ev = found['transparent']
        suffix = '-transparent'
        out(_line(suffix + '-model', 'model=' + str(ev['model'])))
        out(_line(suffix + '-http', 'outcome=' + ev['http_outcome'] + ' calls=' + str(ev['http_calls'])))
        out(_line(suffix + '-image', 'type=' + ev['image_type'] + ' bytes=' + str(ev['bytes']) + ' size='
                  + str(ev['width']) + 'x' + str(ev['height'])))
        out(_line(suffix + '-alpha', 'alpha_channel=' + str(ev['alpha_channel']).lower() + ' clear_share='
                  + str(ev['clear_share']) + ' clear_border_share=' + str(ev['clear_border_share'])))
        out(_line(suffix + '-usage', 'usageMetadata=' + json.dumps(ev['usage_tokens'], sort_keys=True)))
        out(_line(suffix + '-cost', 'cost_usd=' + ev['cost_usd'] + ' (configured price, not a billed amount)'))
    path = str(env.get('GOOGLE_IMAGE_SMOKE_EVIDENCE', '')).strip()
    if path:
        body = found['opaque'] if which == 'opaque' else found      # `opaque` alone: the file #746 wrote
        pathlib.Path(path).write_text(redact(json.dumps(body, indent=1, sort_keys=True)) + '\n')
    return 0


def _report(ev, out) -> None:
    out(_line('-model', 'model=' + ev['model']))
    out(_line('-http', 'outcome=' + ev['http_outcome'] + ' calls=' + str(ev['http_calls'])))
    out(_line('-image', 'type=' + ev['image_type'] + ' bytes=' + str(ev['bytes']) + ' size=' + str(ev['width']) + 'x' + str(ev['height'])))
    out(_line('-usage', 'usageMetadata=' + json.dumps(ev['usage_tokens'], sort_keys=True)))
    out(_line('-cost', 'cost_usd=' + ev['cost_usd'] + ' (configured price, not a billed amount)'))


if __name__ == '__main__':
    sys.exit(main())
