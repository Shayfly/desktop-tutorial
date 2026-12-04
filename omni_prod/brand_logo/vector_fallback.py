"""The paid vector fallback of a failed trace (owner 2026-11-30): recraft-ai/recraft-v3-svg on the same Replicate path.

It is a TEXT-to-SVG model: it cannot trace the chosen picture, it draws the symbol again from the same brief and the
same change request. The kit therefore records FALLBACK_PAID_VECTOR and `needs_customer_reconfirm`. Used at most
SketchCap.vector_fallbacks times per build, ledgered like every other call. NOT live verified (no paid call was made
while building this); the request body carries the provider's usual output_format/num_outputs inputs, which the model's
schema may reject -- the first live run decides, and its failure is loud (SketchFailed), never silent.
"""
from __future__ import annotations

import hashlib
from typing import Mapping

from ..capabilities import CapabilityRequirement
from ..provider_contracts import ProviderArtifactPayload, ProviderExecutionResult
from ..provider_usage import _cost
from ..providers.image_provider import CAPABILITY_KEY, PredictionImageProvider, computed_from_usage
from ..safe_fetch import SafeFetcher
from . import prices, svgpath
from .sketcher import MAX_POLLS, LogoBrief, SketchFailed, build_provider, symbol_prompt

SVG_TYPES = ('image/svg+xml', 'application/octet-stream', 'text/plain', 'text/xml')


class VectorPredictionProvider(PredictionImageProvider):
    def collect(self, handle):
        prediction = self._predictions.get(handle.provider_task_id)
        if not prediction or str(prediction.get('status')).lower() != 'succeeded':
            prediction = self._json('GET', self._task_url(handle.provider_task_id))
        if str(prediction.get('status')).lower() != 'succeeded':
            raise RuntimeError(f'{self.name} task {handle.provider_task_id} is not succeeded')
        output = prediction.get('output')
        urls = [output] if isinstance(output, str) else [u for u in (output or []) if isinstance(u, str)]
        if not urls:
            raise RuntimeError(f'{self.name} task {handle.provider_task_id} returned no output')
        data = self._download(urls[0])
        try:
            svgpath.parse(data.decode('utf-8'))          # a vector from a model is data: it must be drawable and clean
        except (UnicodeDecodeError, svgpath.UnsupportedSvg) as exc:
            raise SketchFailed(f'the vector model returned an SVG this platform will not use: {exc}') from None
        payload = ProviderArtifactPayload(
            mime_type='image/svg+xml', data=data, filename=f'{handle.capability_requirement_id}-1.svg',
            metadata={'commercial_use': self.config.commercial_use, 'license': self.config.license or 'not declared'},
            provenance={'provider': self.name, 'model': prediction.get('model') or self.config.model,
                        'provider_task_id': handle.provider_task_id, 'sha256': hashlib.sha256(data).hexdigest()})
        return ProviderExecutionResult(
            artifacts=(), actual_cost_usd=_cost(prediction.get('cost_usd')),
            usage={'outputs': 1, 'provider_status': prediction.get('status'),
                   **computed_from_usage(self.config, outputs=1, status=prediction.get('status'))},
            evidence={'adapter': 'VectorPredictionProvider', 'provider_task_id': handle.provider_task_id},
            payloads=(payload,))


def build_vector_provider(env: Mapping[str, str], *, journal, urlopen=None, fetcher=None, sleep=None):
    base = build_provider(env, journal=journal, urlopen=urlopen, fetcher=fetcher, sleep=sleep, model=prices.VECTOR_FALLBACK_MODEL)
    fetcher = fetcher or SafeFetcher(allowed_hosts=tuple(base.config.output_hosts) + ('api.replicate.com',),
                                     allowed_content_types=SVG_TYPES, max_bytes=2_000_000, timeout_seconds=60.0)
    return VectorPredictionProvider(config=base.config, resolve_reference=base.resolve_reference, journal=journal,
                                    urlopen=base.urlopen, fetcher=fetcher, sleep=base.sleep, spend_env=base.spend_env)


def make_fallback(provider, *, brief: LogoBrief, build_id: str, ledger):
    """`vector_fallback(sketch) -> (svg_text, evidence)` for kit.finalize."""
    model = prices.VECTOR_FALLBACK_MODEL
    row = prices.ROWS[model]

    def run(sketch):
        prompt = symbol_prompt(brief, sketch.direction, sketch.change_en)
        req = CapabilityRequirement(id=f'{build_id}-logo-vector', key=CAPABILITY_KEY, purpose='logo vector fallback',
                                    required=True, quantity=1, constraints={'prompt': prompt})
        handle = provider.submit(req, idempotency_key=f'logo-vector:{build_id}')
        for _ in range(MAX_POLLS):
            state = provider.poll(handle)
            if state.status == 'SUCCEEDED':
                break
            if state.status in ('FAILED', 'CANCELLED'):
                raise SketchFailed(f'vector fallback {state.status}: {state.error_message or ""}')
        else:
            provider.cancel(handle)
            raise SketchFailed('vector fallback did not finish (cancelled)')
        result = provider.collect(handle)
        ledger.record_usage_event(
            event_key=f'logo-vector:{build_id}', build_id=build_id, requirement_id=req.id, provider=provider.name,
            pricing_version=f"operator-config:{row['source'].split(' -- ')[0]}#{row['read_on']}",
            estimated_cost_usd=row['unit_usd'], maximum_cost_usd=row['unit_usd'], actual_cost_usd=result.actual_cost_usd,
            usage=dict(result.usage),
            evidence={'stage': 'brand_logo.vector_fallback', 'model': model, 'price_verified': row['verified'],
                      'price_source': row['source'], 'sketch_sha256': sketch.sha256})
        return (result.payloads[0].data.decode('utf-8'),
                {'model': model, 'cost_usd': str(row['unit_usd']), 'price_verified': row['verified'],
                 'price_source': row['source']})
    return run
