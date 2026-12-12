"""Price rows of the logo capability (owner 2026-11-30). Every row has its source and the date it was read; a number
without a source is not a price (COST_MODEL.md, CLAUDE.md section 3).

Read 2026-11-30. replicate.com is not reachable from the build container, so the figures were read through a page
extraction service (Tavily extract of https://replicate.com/pricing) -- that is the source of the first two rows. The
third row (the paid vector fallback) is NOT on the extracted pricing page; it has one secondary source and is marked
`verified: False`. Its price is used as the maximum; it is only ever spent after a trace failure, once per build.
"""
from __future__ import annotations

from decimal import Decimal

SKETCH_MODEL = 'black-forest-labs/flux-schnell'      # default: $0.003 an image, 13x cheaper than recraft-v3
SKETCH_MODEL_PREMIUM = 'recraft-ai/recraft-v3'       # configurable, not the default (see TARGET_USD_PER_LOGO)
VECTOR_FALLBACK_MODEL = 'recraft-ai/recraft-v3-svg'

# The owner's target: "about 2-3 cents per logo". 3 sketches + 1 revision on flux-schnell = 1.2 cents; on recraft-v3 it
# would be 16 cents, so recraft-v3 is not the default.
TARGET_USD_PER_LOGO = Decimal('0.03')

ROWS: dict[str, dict] = {
    'black-forest-labs/flux-schnell': {
        'unit_usd': Decimal('0.003'), 'unit': 'output image', 'verified': True, 'read_on': '2026-11-30',
        'source': 'https://replicate.com/pricing -- "black-forest-labs/flux-schnell ... $3.00/ thousand output images"',
        'licence': 'Apache-2.0', 'commercial_use': True,
        'licence_source': 'https://replicate.com/black-forest-labs/flux-schnell -- "Released under the apache-2.0 licence, '
                          'the model can be used for personal, scientific, and commercial purposes."',
        'role': 'symbol sketches (default)'},
    'recraft-ai/recraft-v3': {
        'unit_usd': Decimal('0.04'), 'unit': 'output image', 'verified': True, 'read_on': '2026-11-30',
        'source': 'https://replicate.com/pricing -- "recraft-ai/recraft-v3 ... $0.04/ output image"',
        'licence': 'Recraft terms via Replicate: commercial use of generated images allowed', 'commercial_use': True,
        'licence_source': 'https://replicate.com/recraft-ai/recraft-v3 -- "If you generate images on Replicate with '
                          'Recraft-v3 models, then you can use the images commercially."',
        'role': 'symbol sketches (premium, configured only)'},
    'recraft-ai/recraft-v3-svg': {
        'unit_usd': Decimal('0.08'), 'unit': 'output image (SVG)', 'verified': False, 'read_on': '2026-11-30',
        'source': 'https://models.litellm.ai/providers/replicate -- "Recraft V3 Svg ... $0.08 per image" (one secondary '
                  'source; not on the extracted replicate.com/pricing page)',
        'licence': 'Recraft terms via Replicate: commercial use of generated images allowed', 'commercial_use': True,
        'licence_source': 'https://replicate.com/recraft-ai/recraft-v3-svg -- "If you generate images on Replicate with '
                          'Recraft-v3 models, then you can use the images commercially."',
        'role': 'paid vector fallback after a failed local trace'},
}
# Google (Nano Banana), the provider since the owner's decision of 2026-12-12. The figure is the one omni_prod/intelligence/prices.py
# records from Google's pricing page (per 1K image); its VERIFIED date is 2026-10-11 and this change did not re-read the page, so `verified` is False. The images are
# RASTER (PNG), as the flux sketches were; there is no Google vector model, so a trace that misses its criterion is refused
# loudly (kit.VectorFallbackRefused) instead of asking a vector model. recraft-v3-svg (Replicate) made vector sketches and is no
# longer asked.
_GOOGLE_ROW = {
    'unit_usd': Decimal('0.0336'), 'unit': 'output image (1K, raster)', 'verified': False, 'read_on': '2026-10-11',
    'source': 'https://ai.google.dev/gemini-api/docs/pricing -- per 1K image, as recorded in omni_prod/intelligence/prices.py',
    'licence': 'operator-declared (OMNI_GOOGLE_IMAGE_COMMERCIAL_USE=true); the Gemini API terms were not re-read by this change',
    'commercial_use': True,
    'licence_source': 'https://ai.google.dev/gemini-api/terms',
    'role': 'symbol sketches (Google, raster)'}
GOOGLE_ROWS: dict[str, dict] = {m: dict(_GOOGLE_ROW) for m in ('gemini-nano-banana-2.1', 'gemini-3.1-flash-lite-image')}

TRACER = {'name': 'vtracer', 'version': '1.0.0', 'licence': 'MIT OR Apache-2.0 (PyPI metadata of vtracer 1.0.0)',
          'source': 'https://pypi.org/project/vtracer/ ; https://github.com/visioncortex/vtracer', 'read_on': '2026-11-30',
          'rejected': 'potrace: GPL-2.0-or-later. Calling its binary from the worker is a separate process, but linking '
                      'it or shipping its code would make the product subject to the GPL; vtracer has no such term.'}


def row(model: str) -> dict:
    found = ROWS.get(model) or GOOGLE_ROWS.get(model)
    if found is None:
        raise KeyError(f'no price row for {model!r}: a model without a sourced price does not run in the logo flow')
    return found


def unit_usd(model: str) -> Decimal:
    row = ROWS.get(model) or GOOGLE_ROWS.get(model)
    if row is None:
        raise KeyError(f'no price row for {model!r}: a model without a sourced price does not run in the logo flow')
    return row['unit_usd']


def logo_cost_usd(*, sketches: int, revisions: int = 0, model: str = SKETCH_MODEL, vector_fallback: bool = False) -> Decimal:
    total = unit_usd(model) * (sketches + revisions)
    return total + (unit_usd(VECTOR_FALLBACK_MODEL) if vector_fallback else Decimal('0'))

