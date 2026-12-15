"""Cheap symbol sketches first (owner 2026-11-30): three directions, one image call each, capped and ledgered.

The image model draws the SYMBOL only. Nothing in a request is Hebrew (guard.py checks the HTTP body at the last
boundary), and the business name is never sent at all. Each call goes through the existing Replicate image path
(providers.image_provider.PredictionImageProvider: submit journal, kill switches, SafeFetcher on the output) and is
recorded in the existing usage ledger (CapabilityRepository.record_usage_event) with its price row and source.

Cap (SketchCap): `sketches` first-round images (default 3 = the three directions) plus `revisions` changes (default 6),
each revision one more cheap image. Reaching the cap raises LogoCapReached before any request -- a loud stop, never a
silent skip. Env: OMNI_LOGO_SKETCHES, OMNI_LOGO_REVISIONS; a value that is not a whole number in range raises.
"""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Mapping

from ..capabilities import CapabilityRequirement
from ..providers.image_provider import CAPABILITY_KEY, ImageProviderConfig, PredictionImageProvider
from . import prices
from .guard import assert_ascii, guarded_urlopen

DIRECTIONS = ('minimal', 'illustrated', 'classic')
STYLE = {
    'minimal': 'minimalist geometric symbol, bold simple shapes, 2 or 3 flat colours, lots of empty space',
    'illustrated': 'friendly illustrated emblem, flat vector illustration, clean outlines, 3 or 4 flat colours',
    'classic': 'classic heritage emblem, symmetrical and balanced, refined, 2 or 3 flat colours',
}
MAX_POLLS = 90
SKETCH_INPUT = {'megapixels': '0.25'}           # a quarter megapixel (512 px): enough to trace, and quicker


class LogoCapReached(RuntimeError):
    """The per-build cap on logo sketches or revisions is reached. Loud by design: the customer is told."""


class SketchFailed(RuntimeError):
    pass


class UploadedLogoWins(RuntimeError):
    """The customer uploaded a logo: it is used as it is and no sketch is requested (owner 2026-11-30)."""


class LogoConfigError(ValueError):
    pass


@dataclass(frozen=True)
class LogoBrief:
    """What the conversation knows. `name` is Hebrew and is NEVER sent to the image model; the *_en fields are the
    English the conversation agent wrote for the image model (guard.py rejects anything that is not ASCII)."""
    name: str
    category: str
    field_en: str
    character_en: str = ''
    audience_en: str = ''
    colours: tuple = ()

    def __post_init__(self):
        if not self.name.strip() or not self.category.strip() or not self.field_en.strip():
            raise ValueError('a logo brief needs the business name, its category and its field in English')
        assert_ascii((self.field_en, self.character_en, self.audience_en, self.colours), 'the logo brief for the image model')


def symbol_prompt(brief: LogoBrief, direction: str, change_en: str = '') -> str:
    if direction not in STYLE:
        raise ValueError(f'direction {direction!r} is not one of {DIRECTIONS}')
    parts = [f'Logo symbol only, {STYLE[direction]}.', f'Business field: {brief.field_en}.']
    if brief.character_en:
        parts.append(f'Personality: {brief.character_en}.')
    if brief.audience_en:
        parts.append(f'Audience: {brief.audience_en}.')
    if brief.colours:
        parts.append('Colours: ' + ', '.join(brief.colours) + '.')
    if change_en:
        parts.append(f'Requested change to the previous version: {change_en}.')
    parts.append('One centred mark on a plain solid white background, flat vector style, no gradients, no shadows, no '
                 'photograph, no text, no letters, no words, no numbers, no watermark.')
    prompt = ' '.join(parts)
    assert_ascii(prompt, 'the symbol prompt')
    return prompt


@dataclass(frozen=True)
class SketchCap:
    sketches: int = 3
    revisions: int = 6
    vector_fallbacks: int = 1

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> 'SketchCap':
        env = os.environ if env is None else env

        def whole(name, default, low, high):
            raw = str(env.get(name, '') or '').strip()
            if not raw:
                return default
            if not raw.isdigit() or not low <= int(raw) <= high:
                raise LogoConfigError(f'{name}={raw!r}: a whole number from {low} to {high} is required')
            return int(raw)
        return cls(whole('OMNI_LOGO_SKETCHES', 3, len(DIRECTIONS), 9), whole('OMNI_LOGO_REVISIONS', 6, 0, 20),
                   whole('OMNI_LOGO_VECTOR_FALLBACKS', 1, 0, 3))

    def __post_init__(self):
        if self.sketches < len(DIRECTIONS):
            raise LogoConfigError(f'sketches={self.sketches}: the first round needs {len(DIRECTIONS)} directions')
        if self.revisions < 0 or self.vector_fallbacks < 0:
            raise LogoConfigError('a cap cannot be negative')


@dataclass(frozen=True)
class Sketch:
    id: str
    direction: str
    png: bytes
    sha256: str
    model: str
    cost_usd: Decimal
    call_no: int
    revision_of: str | None = None
    change_en: str = ''
    provenance: Mapping = field(default_factory=dict)


def build_provider(env: Mapping[str, str], *, journal, urlopen=None, fetcher=None, sleep=None, model: str = prices.SKETCH_MODEL,
                   artifact_store=None):
    """The image provider of the logo sketches, behind the ASCII guard: Google when OMNI_GOOGLE_IMAGE_MODEL is set (owner
    2026-12-12; Replicate is then never built, and a Google configuration that cannot run raises), else the existing Replicate
    provider configured for `model` from the logo price table."""
    if str(env.get('OMNI_GOOGLE_IMAGE_MODEL', '')).strip():
        return _build_google_provider(env, journal=journal, urlopen=urlopen, model=model, artifact_store=artifact_store)
    row = prices.ROWS[model]
    values = dict(env)
    values['OMNI_IMAGE_PROVIDER_MODEL'] = model
    values.update({'OMNI_IMAGE_PROVIDER_ESTIMATED_USD_PER_IMAGE': str(row['unit_usd']),
                   'OMNI_IMAGE_PROVIDER_MAXIMUM_USD_PER_IMAGE': str(row['unit_usd']),
                   'OMNI_IMAGE_PROVIDER_PRICE_SOURCE': row['source'].split(' -- ')[0] + '#' + row['read_on'],
                   'OMNI_IMAGE_PROVIDER_BILLING_UNIT': 'output',
                   'OMNI_IMAGE_PROVIDER_COMMERCIAL_USE': 'true', 'OMNI_IMAGE_PROVIDER_LICENSE': row['licence']})
    config = ImageProviderConfig.from_env(values)
    status, reason = config.status()
    if status != 'PARTIAL':
        raise LogoConfigError(f'the image provider for logo sketches is {status}: {reason}')
    import urllib.request
    token_ref = config.api_key_ref

    def resolve(reference):
        if reference.startswith('env:') and str(values.get(reference[4:], '')).strip():
            return str(values[reference[4:]]).strip()
        raise LogoConfigError('the image provider key is not configured')
    return PredictionImageProvider(config=config, resolve_reference=resolve, journal=journal,
                                   urlopen=guarded_urlopen(urlopen or urllib.request.urlopen), fetcher=fetcher,
                                   sleep=sleep, spend_env=values)


def google_logo_problem(env: Mapping[str, str]) -> str | None:
    """Why the logo cannot run on Google with this environment, or None. One check for the readiness card and the builder:
    the provider is ready, the logo is sold so commercial use is declared, and the model has a sourced logo price row."""
    from ..providers.google_image import readiness
    state = readiness(env)
    if state['status'] != 'PARTIAL':
        return (f"the image provider for logo sketches is Google {state['status']}: {state['reason']} "
                '(OMNI_GOOGLE_IMAGE_MODEL is set, so Replicate is not used)')
    if str(env.get('OMNI_GOOGLE_IMAGE_COMMERCIAL_USE', '')).strip().lower() != 'true':
        return 'the logo is sold: OMNI_GOOGLE_IMAGE_COMMERCIAL_USE=true is required for Google logo sketches'
    google = str(env['OMNI_GOOGLE_IMAGE_MODEL']).strip()
    if google not in prices.GOOGLE_ROWS:
        return (f'the logo has no sourced price row for the Google model {google!r} (priced: '
                f'{", ".join(sorted(prices.GOOGLE_ROWS))}); it does not run in the logo flow')
    return None


def _build_google_provider(env, *, journal, urlopen, model, artifact_store):
    from ..model_discovery import NoRedirect
    from ..providers.google_image import GoogleImageProvider
    from urllib import request as urlrequest
    if model == prices.VECTOR_FALLBACK_MODEL:
        raise LogoConfigError('Google makes raster images only; there is no vector model to ask for the logo vector fallback '
                              '(OMNI_GOOGLE_IMAGE_MODEL is set, so Replicate is not used)')
    problem = google_logo_problem(env)
    if problem:
        raise LogoConfigError(problem)
    if artifact_store is None:
        raise LogoConfigError('Google logo sketches need durable object storage (the provider keeps every image)')
    return GoogleImageProvider(env, journal=journal, artifact_store=artifact_store,
                               urlopen=guarded_urlopen(urlopen or urlrequest.build_opener(NoRedirect()).open))


class SketchSession:
    def __init__(self, *, brief: LogoBrief, build_id: str, provider, ledger, cap: SketchCap | None = None,
                 model: str | None = None, uploaded_logo: bool = False):
        if not build_id.strip():
            raise ValueError('build_id is required: every call is ledgered against a build')
        # the provider decides: a Google provider (raster_only) sketches with its own model, else the Replicate default
        model = model or (provider.model if getattr(provider, 'raster_only', False) else prices.SKETCH_MODEL)
        try:
            prices.unit_usd(model)                               # a model without a sourced price does not run
        except KeyError as exc:
            raise LogoConfigError(exc.args[0]) from None
        self.brief, self.build_id, self.provider, self.ledger = brief, build_id, provider, ledger
        self.cap, self.model = cap or SketchCap(), model
        self.sketches: dict[str, Sketch] = {}
        self.first_round_calls = 0
        self.revision_calls = 0
        self.calls = 0
        self.cap_hit: str | None = None
        self.uploaded_logo = uploaded_logo

    def _refuse_if_uploaded(self) -> None:
        if self.uploaded_logo:
            raise UploadedLogoWins('the customer uploaded a logo: it is used as it is, no sketch is requested')

    # -- the cap ---------------------------------------------------------------------------------------------------
    def _admit(self, *, revision: bool) -> None:
        self._refuse_if_uploaded()
        used, limit, what = ((self.revision_calls, self.cap.revisions, 'revisions') if revision
                             else (self.first_round_calls, self.cap.sketches, 'sketches'))
        if used >= limit:
            self.cap_hit = what
            raise LogoCapReached(f'LOGO CAP REACHED: {used} of {limit} {what} are used for build {self.build_id}; '
                                 'no further image is requested. Choose one of the existing sketches.')

    def _row(self) -> dict:
        """The price row of this session's model. A Google provider carries the operator's configured per-image price
        (OMNI_GOOGLE_IMAGE_MAXIMUM_USD, the one price of capability images too): that price wins over the table figure, so
        the logo ledger and the capability quote never disagree (law 9). Without it, the table row (not live verified)."""
        row = dict(prices.row(self.model))
        configured = getattr(self.provider, 'maximum', None) if getattr(self.provider, 'raster_only', False) else None
        if configured is not None:
            row.update(unit_usd=Decimal(configured), verified=False,
                       source=f"{getattr(self.provider, 'price_source', '')} -- OMNI_GOOGLE_IMAGE_MAXIMUM_USD (operator config)")
        return row

    @property
    def spent_usd(self) -> Decimal:
        return self._row()['unit_usd'] * self.calls

    # -- one paid call ---------------------------------------------------------------------------------------------
    def _call(self, direction: str, change_en: str, revision_of: str | None) -> Sketch:
        prompt = symbol_prompt(self.brief, direction, change_en)
        self.calls += 1
        n = self.calls
        req = CapabilityRequirement(id=f'{self.build_id}-logo-{n}', key=CAPABILITY_KEY, purpose='logo symbol sketch',
                                    required=True, quantity=1,
                                    constraints={'prompt': prompt, 'aspect_ratio': '1:1', 'input_extra': dict(SKETCH_INPUT)})
        handle = self.provider.submit(req, idempotency_key=f'logo:{self.build_id}:{n}')
        for _ in range(MAX_POLLS):
            state = self.provider.poll(handle)
            if state.status == 'SUCCEEDED':
                break
            if state.status in ('FAILED', 'CANCELLED'):
                raise SketchFailed(f'sketch {n} {state.status}: {state.error_message or ""}')
        else:
            self.provider.cancel(handle)
            raise SketchFailed(f'sketch {n} did not finish in {MAX_POLLS} polls (cancelled)')
        result = self.provider.collect(handle)
        if not result.payloads:
            raise SketchFailed(f'sketch {n} returned no image')
        payload = result.payloads[0]
        if payload.mime_type != 'image/png' and payload.mime_type not in ('image/jpeg', 'image/webp'):
            raise SketchFailed(f'sketch {n} is {payload.mime_type}')
        row = self._row()
        price = row['unit_usd']
        self.ledger.record_usage_event(
            event_key=f'logo-sketch:{self.build_id}:{n}', build_id=self.build_id, requirement_id=req.id,
            provider=self.provider.name, pricing_version=f"operator-config:{row['source'].split(' -- ')[0]}#{row['read_on']}",
            estimated_cost_usd=price, maximum_cost_usd=price, actual_cost_usd=result.actual_cost_usd,
            usage=dict(result.usage),
            evidence={'stage': 'brand_logo.sketch', 'direction': direction, 'model': self.model, 'call_no': n,
                      'revision_of': revision_of, 'price_source': row['source'], 'licence': row['licence'],
                      'prompt_sha256': hashlib.sha256(prompt.encode()).hexdigest()})
        sk = Sketch(id=f'sk_{n}', direction=direction, png=payload.data, sha256=hashlib.sha256(payload.data).hexdigest(),
                    model=self.model, cost_usd=price, call_no=n, revision_of=revision_of, change_en=change_en,
                    provenance=dict(payload.provenance))
        self.sketches[sk.id] = sk
        return sk

    # -- the flow --------------------------------------------------------------------------------------------------
    def first_round(self) -> list[Sketch]:
        self._refuse_if_uploaded()
        if self.first_round_calls:
            raise LogoCapReached('the first round of sketches was already made for this build')
        out = []
        for direction in DIRECTIONS:
            self._admit(revision=False)
            self.first_round_calls += 1
            out.append(self._call(direction, '', None))
        return out

    def revise(self, sketch_id: str, change_en: str) -> Sketch:
        self._refuse_if_uploaded()
        base = self.sketches.get(sketch_id)
        if base is None:
            raise KeyError(f'no sketch {sketch_id!r} in this build')
        if not change_en.strip():
            raise ValueError('a revision needs the change, in English')
        assert_ascii(change_en, 'the requested logo change')
        self._admit(revision=True)
        self.revision_calls += 1
        return self._call(base.direction, change_en.strip(), base.id)

    def evidence(self) -> dict:
        row = self._row()
        return {'stage': 'brand_logo.sketch', 'model': self.model, 'calls': self.calls,
                'first_round_calls': self.first_round_calls, 'revision_calls': self.revision_calls,
                'cap': {'sketches': self.cap.sketches, 'revisions': self.cap.revisions}, 'cap_hit': self.cap_hit,
                'spent_usd': str(self.spent_usd), 'unit_usd': str(row['unit_usd']), 'price_source': row['source'],
                'target_usd_per_logo': str(prices.TARGET_USD_PER_LOGO)}
