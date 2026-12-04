"""Server-only Replicate configuration and non-billable authentication check."""
import json
import re
from urllib import request, error

# Owner 2026-11-30 ("world-class, professional image quality"): the professional tier, FLUX 1.1 [pro], up from
# flux-schnell ($0.003). Chosen over flux-1.1-pro-ultra ($0.06): web_rendition.py re-encodes every image to
# BUDGET_BYTES (360 KB), so Ultra's 4 MP never reaches a site. Chosen over flux-dev ($0.025): its output licence
# was not the one asked for. Price and licence evidence: docs/DECISIONS_LOG.md (2026-11-30). A trial: judge the output.
DEFAULT_MODEL = 'black-forest-labs/flux-1.1-pro'

# The Black Forest Labs terms, quoted whole: the qualifier "subject to any restrictions ..." is part of the grant and
# is never dropped where this text is copied (inventory.py, PROVIDER_MATRIX.json, the default below).
OUTPUT_TERMS_QUOTE = ('You and your End Users may use Outputs for your or their own personal or commercial purposes, '
                      'subject to any restrictions set forth in these Terms or applicable law')
DEFAULT_LICENSE = 'Black Forest Labs Developer Terms of Service (FLUX 1.1 [pro] via Replicate): "' + OUTPUT_TERMS_QUOTE + '"'
# Section 2(b) of those terms restricts using Outputs for training (raised by the review of 2026-11-30). Not read by the
# agent that wrote this line (bfl.ai refused from its sandbox): read it before any use of an output as training data.
TRAINING_USE_CAVEAT = ('BFL Developer Terms section 2(b) restricts the training use of Outputs: do not use a generated image '
                       'as model training data before that clause is read')


def image_environment(env):
    """Use the saved token without overriding an explicitly configured provider.

    The default model's published price is $0.04 per output image:
    https://replicate.com/pricing (checked 2026-11-30).
    Custom models require their own price and licence configuration.
    """
    values = dict(env)
    if not str(values.get('REPLICATE_API_TOKEN', '')).strip():
        return values
    base = str(values.get('OMNI_IMAGE_PROVIDER_BASE_URL', '')).strip().rstrip('/')
    if base and base != 'https://api.replicate.com/v1':
        return values
    model = str(values.get('OMNI_IMAGE_PROVIDER_MODEL', '')).strip() or DEFAULT_MODEL
    defaults = {
        'OMNI_IMAGE_PROVIDER_NAME': 'replicate',
        'OMNI_IMAGE_PROVIDER_BASE_URL': 'https://api.replicate.com/v1',
        'OMNI_IMAGE_PROVIDER_API_KEY_REF': 'env:REPLICATE_API_TOKEN',
        'OMNI_IMAGE_PROVIDER_MODEL': model,
        'OMNI_IMAGE_PROVIDER_SUBMIT_PATH': '/models/' + model + '/predictions',
        # #324 (2026-11-12 run: host=... hop=output): Replicate now returns its output directly from this Cloudflare
        # R2 bucket. Shared storage -> EXACT host ('='), never r2.cloudflarestorage.com or a subdomain.
        'OMNI_IMAGE_PROVIDER_OUTPUT_HOSTS': 'replicate.delivery,'
                                            '=ai-gateway-outputs.0d37909e38d3e99c29fa2cd343ac421a.r2.cloudflarestorage.com',
    }
    if model == DEFAULT_MODEL and not str(values.get('OMNI_IMAGE_PROVIDER_VERSION', '')).strip():
        defaults.update({
            'OMNI_IMAGE_PROVIDER_ESTIMATED_USD_PER_IMAGE': '0.04',
            'OMNI_IMAGE_PROVIDER_MAXIMUM_USD_PER_IMAGE': '0.04',
            'OMNI_IMAGE_PROVIDER_PRICE_SOURCE': 'https://replicate.com/pricing#2026-11-30',
            'OMNI_IMAGE_PROVIDER_BILLING_UNIT': 'output',   # FLUX 1.1 [pro] is billed per output image
            'OMNI_IMAGE_PROVIDER_COMMERCIAL_USE': 'true',
            'OMNI_IMAGE_PROVIDER_LICENSE': DEFAULT_LICENSE,
        })
    if str(values.get('OMNI_IMAGE_PROVIDER_VERSION', '')).strip():
        defaults['OMNI_IMAGE_PROVIDER_SUBMIT_PATH'] = '/predictions'
    for name, value in defaults.items():
        if not str(values.get(name, '')).strip():
            values[name] = value
    return values


def check_replicate_connection(env, *, urlopen=None):
    """GET /account verifies the token without creating predictions or costs.

    Discard account data and upstream error text; never expose credentials.
    No persistent LIVE or generation claim follows from this check.
    """
    result = {'provider': 'replicate', 'connection_verified': False,
              'generation_verified': False, 'billable_generation_started': False}
    token = str(env.get('REPLICATE_API_TOKEN', '')).strip()
    if not token:
        return {**result, 'status': 'NOT_CONFIGURED', 'reason': 'REPLICATE_API_TOKEN is missing'}
    result['token_format_valid'] = bool(re.fullmatch(r'r8_[A-Za-z0-9]{37}', token))
    req = request.Request('https://api.replicate.com/v1/account',
                          headers={'Authorization': 'Bearer ' + token,
                                   'User-Agent': '148AI/1.0', 'Accept': 'application/json'}, method='GET')
    try:
        with (urlopen or request.urlopen)(req, timeout=10) as response:
            body = json.loads(response.read(65537))
        if not isinstance(body, dict) or not body.get('username'):
            return {**result, 'status': 'BLOCKED', 'reason': 'Invalid account response'}
    except error.HTTPError as exc:
        diagnostics = _rejection_diagnostics(exc)
        return {**result, 'status': 'BLOCKED', 'http_status': exc.code, **diagnostics,
                'reason': 'Replicate rejected the connection check'}
    except Exception:
        return {**result, 'status': 'BLOCKED', 'reason': 'Replicate connection check failed'}
    return {**result, 'status': 'PARTIAL', 'connection_verified': True,
            'reason': 'Token accepted; image generation has not been live verified'}


def _rejection_diagnostics(exc):
    """Return only fixed categories, never upstream text, headers or secrets."""
    headers = {str(k).lower(): str(v).lower() for k, v in (exc.headers or {}).items()}
    content_type = headers.get('content-type', '')
    kind = 'json' if 'json' in content_type else ('html' if 'html' in content_type else 'other')
    category = 'unknown'
    try:
        body = exc.read(65536)
        if kind == 'json':
            payload = json.loads(body)
            detail = str(payload.get('detail', '')).lower() if isinstance(payload, dict) else ''
            if any(word in detail for word in ('billing', 'credit', 'payment')):
                category = 'billing'
            elif any(word in detail for word in ('invalid token', 'invalid api', 'authentication', 'unauthorized')):
                category = 'authentication'
        elif headers.get('cf-mitigated') == 'challenge':
            category = 'edge_challenge'
        elif kind == 'html':
            category = 'html_rejection'
    except Exception:
        pass
    return {'upstream_response_kind': kind, 'rejection_category': category}
