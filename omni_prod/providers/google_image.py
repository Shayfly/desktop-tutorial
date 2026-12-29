"""Direct Google Nano Banana generation through the existing capability executor.

Selection is explicit via OMNI_GOOGLE_IMAGE_MODEL. The existing submission
journal and private artifact store retain each image across process restarts.
A request whose outcome is uncertain is never automatically paid for again.

Transparent images (the owner 2026-12-14, "תחבר את גוגל, את הגרפיקת משחקים ומה שצריך": the sprites of a 2D game). A
requirement with constraints['background'] == 'transparent' is made by OMNI_GOOGLE_IMAGE_TRANSPARENT_MODEL (a model in
TRANSPARENT_MODELS), with `imageConfig.background: TRANSPARENT` and no output MIME type: Google's generateContent
reference (ImageConfig.background, read 2026-12-14) says TRANSPARENT is supported when the output MIME type is image/png
or unset, and unset returns image/png. The parameter is not trusted: the answer must be a PNG with an alpha channel whose
border is see-through (`transparency`), else it is a named failure, never a silent opaque image. With the setting unset a
transparent request is refused before any call; every other image (no `background` constraint) is asked exactly as before,
of OMNI_GOOGLE_IMAGE_MODEL. Its price is OMNI_GOOGLE_IMAGE_TRANSPARENT_MAXIMUM_USD, checked like the opaque one but
required: a transparent model with no positive, source-backed price is BLOCKED, never unpriced.
"""
from __future__ import annotations

import base64
import copy
import http.client
import hashlib
import json
import time
from decimal import Decimal, InvalidOperation
from urllib import request, error

from ..provider_contracts import (ProviderArtifactPayload, ProviderCapability,
                                  ProviderExecutionResult, ProviderQuote,
                                  ProviderTaskHandle, ProviderTaskState)
from ..model_discovery import DIRECT_IMAGE_MODELS
from .image_provider import ProviderRateLimited
from ..model_policy import ModelPolicyViolation, SPEND_DISABLED, external_spend_enabled
from ..media_timing import mark, timed

MODELS = frozenset(DIRECT_IMAGE_MODELS)
MAX_BODY_BYTES = 32 * 1024 * 1024
# Models whose own Google page documents `imageConfig.background` (native alpha). Google: "An error will be returned if this
# field is set for models that don't support these config options", so it is never sent to another model.
# gemini-nano-banana-3: ai.google.dev/gemini-api/docs/models/gemini-nano-banana-3 (read 2026-12-14): "native alpha
# transparency for RGBA PNG generation ... the imageConfig.background field in the generateContent API".
TRANSPARENT_MODELS = frozenset({'gemini-nano-banana-3'})
BACKGROUNDS = ('transparent',)          # the only value of constraints['background']; absent = the opaque request as before
# constraints['reference_image'] = {'mime', 'data' (base64)}: one finished image sent with the prompt as an input image (an
# inlineData part after the text), for style and character consistency (the owner 2026-12-14: "עקביות בדמויות"). Only to a
# model whose Google page documents image input: gemini-nano-banana-3 ("Modalities: Text, Image, Video -> Image, Text",
# "character consistency"; the generateContent example sends an inlineData image to it) and gemini-nano-banana-2.1
# ("multi-image fusion supporting up to 14 reference images ... character consistency"). Whether a reference and a
# TRANSPARENT background work together is NOT documented: the game asks for it only with OMNI_GAME_ART_REFERENCE=player.
REFERENCE_MODELS = frozenset({'gemini-nano-banana-3', 'gemini-nano-banana-2.1'})
MAX_REFERENCE_BYTES = 8 * 1024 * 1024
# What `transparency` requires of a transparent answer: share of fully see-through pixels (alpha <= ALPHA_CLEAR) over the
# whole image and over its one-pixel border. A sprite drawn as "isolated, nothing behind it" leaves its edges clear; a
# scene, or a background painted as a checkerboard, does not.
ALPHA_CLEAR = 8
MIN_CLEAR_SHARE = 0.05
MIN_CLEAR_BORDER_SHARE = 0.5
MAX_CHECK_SIDE = 8192


def transparency(data: bytes) -> dict:
    """What the bytes of a transparent answer really are: {'png', 'alpha_channel', 'clear_share', 'clear_border_share',
    'width', 'height', 'ok', 'reason'}. Decoded with Pillow (requirements-production.txt; the worker image installs it), not
    read from the parameter that was sent. `ok` only for a PNG with an alpha channel whose image and border are clear enough
    (MIN_CLEAR_SHARE, MIN_CLEAR_BORDER_SHARE)."""
    import io
    out = {'png': data.startswith(b'\x89PNG\r\n\x1a\n'), 'alpha_channel': False, 'clear_share': 0.0,
           'clear_border_share': 0.0, 'width': None, 'height': None, 'ok': False, 'reason': ''}
    if not out['png']:
        out['reason'] = 'the answer is not a PNG'
        return out
    from PIL import Image
    try:
        with Image.open(io.BytesIO(data)) as image:
            out['width'], out['height'] = image.size
            if image.format != 'PNG' or max(image.size) > MAX_CHECK_SIDE or min(image.size) < 1:
                out['reason'] = 'the PNG is ' + str(image.size[0]) + 'x' + str(image.size[1]) + ', not checked'
                return out
            has_alpha = image.mode in ('RGBA', 'LA', 'PA') or 'transparency' in image.info
            out['alpha_channel'] = has_alpha
            if not has_alpha:
                out['reason'] = 'the PNG has no alpha channel (mode ' + image.mode + ')'
                return out
            alpha = image.convert('RGBA').getchannel('A')
    except Exception as exc:            # noqa: BLE001 -- unreadable bytes are a named failure, said with the type
        out['reason'] = 'the PNG could not be decoded (' + type(exc).__name__ + ')'
        return out
    width, height = alpha.size
    clear = lambda histogram: sum(histogram[:ALPHA_CLEAR + 1])        # noqa: E731
    out['clear_share'] = clear(alpha.histogram()) / float(width * height)
    strips = [alpha.crop((0, 0, width, 1)), alpha.crop((0, height - 1, width, height))]
    if height > 2:
        strips += [alpha.crop((0, 1, 1, height - 1)), alpha.crop((width - 1, 1, width, height - 1))]
    border = sum(s.size[0] * s.size[1] for s in strips)
    out['clear_border_share'] = sum(clear(s.histogram()) for s in strips) / float(border)
    if out['clear_share'] < MIN_CLEAR_SHARE:
        out['reason'] = 'only ' + format(out['clear_share'], '.1%') + ' of the image is see-through'
    elif out['clear_border_share'] < MIN_CLEAR_BORDER_SHARE:
        out['reason'] = 'only ' + format(out['clear_border_share'], '.1%') + ' of its border is see-through (a backdrop)'
    else:
        out['ok'] = True
    return out


class GoogleImageRefused(RuntimeError):
    """A named, customer-honest reason this image was not made. `definite`: Google answered and nothing was created or
    charged (a 4xx, a safety block), so the same request may be asked again; else the outcome is ambiguous."""

    def __init__(self, message: str, *, definite: bool) -> None:
        super().__init__(message)
        self.definite = definite

    def as_capability_error(self):
        from ..capability_executor import CapabilityOutcomeUnknown, CapabilityProviderFailure
        return (CapabilityProviderFailure if self.definite else CapabilityOutcomeUnknown)(str(self))


class GoogleImageNotTransparent(GoogleImageRefused):
    """A transparent image was asked and Google answered with an image that is not one (no PNG, no alpha, a backdrop).
    The image was made, so it may have been charged: `definite` is False, its journal entry stays open and it is never
    asked again automatically; but the outcome is known, so it is reported as the provider's named failure. `image` is
    what Google answered (only the manual sample sheet shows it; a build never uses it)."""

    def __init__(self, message: str, image: dict | None = None) -> None:
        super().__init__(message, definite=False)
        self.image = image

    def as_capability_error(self):
        from ..capability_executor import CapabilityProviderFailure
        return CapabilityProviderFailure(str(self))


# OMNI_GOOGLE_IMAGE_SIZE: '' or '1K' (the default), or '2K' for the ratios whose 1K picture is under 780 px on the short
# side (16:9 is about 1376x768). OFF: 2K is not approved for spend (infra/worker-host/write-env.sh); setting it is the
# owner's decision. A 2K picture is quoted at the model's 2K price below (omni_prod/intelligence/prices.py, per image;
# NOT re-read on the official page), never at the 1K maximum; a model with no 2K price here is refused.
IMAGE_SIZES = ('', '1K', '2K')
PRICE_2K = {'gemini-nano-banana-2.1': Decimal('0.0504')}
WIDE_RATIOS = ('16:9', '9:16', '21:9')


def price(env) -> Decimal | None:
    """The per-image maximum when it is positive and source-backed (an https price page), else None: the price is
    unknown. The owner 2026-11-26: an unknown price no longer blocks the provider; its cost is recorded as unknown."""
    try:
        maximum = Decimal(str(env.get('OMNI_GOOGLE_IMAGE_MAXIMUM_USD', '')).strip())
    except InvalidOperation:
        return None
    source = str(env.get('OMNI_GOOGLE_IMAGE_PRICE_SOURCE', '')).strip()
    return maximum if maximum.is_finite() and maximum > 0 and source.startswith('https://') else None


def transparent_price(env) -> Decimal | None:
    """The per-image maximum of the transparent model (OMNI_GOOGLE_IMAGE_TRANSPARENT_MAXIMUM_USD, source
    OMNI_GOOGLE_IMAGE_PRICE_SOURCE), checked like `price`; None when it is not positive and source-backed."""
    return price({'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': env.get('OMNI_GOOGLE_IMAGE_TRANSPARENT_MAXIMUM_USD', ''),
                  'OMNI_GOOGLE_IMAGE_PRICE_SOURCE': env.get('OMNI_GOOGLE_IMAGE_PRICE_SOURCE', '')})


def api_key(env) -> str:
    """The key as it is sent, for pictures and video. A secret saved with a line end is cleaned; a key with a character no header can carry
    is refused here, without its text: Python's own error would print the whole key."""
    key = str(env.get('GEMINI_API_KEY', '')).strip()
    if not key or not all('!' <= c <= '~' for c in key):
        raise ValueError('GEMINI_API_KEY is empty or holds a character that cannot be sent; nothing was sent')
    return key


def readiness(env):
    model = str(env.get('OMNI_GOOGLE_IMAGE_MODEL', '')).strip()
    missing = [name for name in ('GEMINI_API_KEY',) if not str(env.get(name, '')).strip()]
    if not model or missing:
        names = (['OMNI_GOOGLE_IMAGE_MODEL'] if not model else []) + missing
        return {'status': 'NOT_CONFIGURED',
                'reason': 'Direct Google image configuration is incomplete: ' + ', '.join(names) + ' not set'}
    if model not in MODELS:
        return {'status': 'BLOCKED', 'reason': 'Unsupported direct Google image model'}
    size = str(env.get('OMNI_GOOGLE_IMAGE_SIZE', '')).strip()
    if size not in IMAGE_SIZES:
        return {'status': 'BLOCKED', 'reason': 'OMNI_GOOGLE_IMAGE_SIZE ' + repr(size)[:20] + " is not '1K' or '2K'"}
    if size == '2K' and model not in PRICE_2K:
        return {'status': 'BLOCKED', 'reason': 'OMNI_GOOGLE_IMAGE_SIZE is 2K and ' + model + ' has no recorded 2K price'}
    transparent = str(env.get('OMNI_GOOGLE_IMAGE_TRANSPARENT_MODEL', '')).strip()
    if transparent and transparent not in TRANSPARENT_MODELS:
        return {'status': 'BLOCKED', 'reason': 'OMNI_GOOGLE_IMAGE_TRANSPARENT_MODEL ' + repr(transparent)[:80] + ' is not a '
                                               'model with documented transparency (' + ', '.join(sorted(TRANSPARENT_MODELS)) + ')'}
    if transparent and transparent_price(env) is None:
        return {'status': 'BLOCKED', 'reason': 'OMNI_GOOGLE_IMAGE_TRANSPARENT_MODEL is set without a positive '
                                               'OMNI_GOOGLE_IMAGE_TRANSPARENT_MAXIMUM_USD and an https OMNI_GOOGLE_IMAGE_PRICE_SOURCE'}
    if price(env) is None:
        return {'status': 'PARTIAL', 'reason': 'Configured without a positive, source-backed per-image price: images '
                                               'are made and their cost is recorded as unknown; not live verified'}
    return {'status': 'PARTIAL', 'reason': 'Configured; direct generation is not live verified'}


class GoogleImageProvider:
    execution_idempotency_namespace = "google-direct-image"
    paid_external = True
    durable_idempotency = True
    durable_result_retrieval = True
    raster_only = True      # a raster image (PNG/JPEG/WebP), never a vector: a vector fallback cannot be asked of it

    def __init__(self, env, *, journal, artifact_store=None, urlopen=None, sleep=None):
        if readiness(env)['status'] != 'PARTIAL':
            raise ValueError('Direct Google image provider is not configured')
        self.env = dict(env)
        self.model = str(env['OMNI_GOOGLE_IMAGE_MODEL']).strip()
        self.name = 'gemini-image-' + self.model
        self.journal = journal
        self.store = artifact_store
        from ..model_discovery import NoRedirect
        self.urlopen = urlopen or request.build_opener(NoRedirect()).open
        self.sleep = sleep or time.sleep
        self.maximum = price(env)                       # None: the price is unknown (an unpriced quote)
        self.price_source = str(env.get('OMNI_GOOGLE_IMAGE_PRICE_SOURCE', '')).strip()
        # '' = no transparent model: a transparent request is refused before any call (readiness checked the rest)
        self.transparent_model = str(env.get('OMNI_GOOGLE_IMAGE_TRANSPARENT_MODEL', '')).strip()
        self.transparent_maximum = transparent_price(env) if self.transparent_model else None

    def capabilities(self):
        return (ProviderCapability('media.image.generate', ('image/png', 'image/jpeg', 'image/webp'),
                                   str(self.env.get('OMNI_GOOGLE_IMAGE_COMMERCIAL_USE', '')).lower() == 'true'),)

    def health(self):
        return 'DEGRADED'  # configured by the operator; no live health probe claimed

    def quote(self, requirement):
        self._validate(requirement)
        count = Decimal(requirement.quantity)
        if self._transparent(requirement):          # its price is required (readiness): never unpriced
            maximum = self.transparent_maximum
            return ProviderQuote(self.name, requirement.key, maximum * count, maximum * count,
                                 self.transparent_model + ':1K:transparent:' + str(maximum) + ':' + self.price_source,
                                 'image', count)
        if self._size(requirement) == '2K':
            maximum = PRICE_2K[self.model]
            return ProviderQuote(self.name, requirement.key, maximum * count, maximum * count,
                                 self.model + ':2K:' + str(maximum) + ':' + self.price_source, 'image', count)
        if self.maximum is None:     # the owner 2026-11-26: runs; the cost is unknown (0 placeholders, never a price)
            from ..provider_contracts import UNPRICED_PREFIX
            return ProviderQuote(self.name, requirement.key, Decimal('0'), Decimal('0'),
                                 UNPRICED_PREFIX + self.model + ':1K:no-price', 'image', count)
        return ProviderQuote(self.name, requirement.key, self.maximum * count, self.maximum * count,
                             self.model + ':1K:' + str(self.maximum) + ':' + self.price_source, 'image', count)

    asked_size = None      # set on a COPY of the provider (_sized) for a requirement that asks its own size; never on the shared instance

    def _sized(self, asked):
        """This provider for one requirement that asks its own picture size (constraints['image_size'], the website engine's pictures that would
        be under 780 px at 1K): itself when it asks none. Only an opaque 2K of a model with a recorded 2K price."""
        if asked is None:
            return self
        if asked != '2K' or self.model not in PRICE_2K:
            raise ValueError('image_size ' + repr(asked)[:20] + ' cannot be asked of this request: only an opaque 2K of a model with a recorded 2K price')
        one = copy.copy(self)
        one.asked_size = asked
        return one

    def _size_for(self, ratio: str, transparent) -> str:
        """'2K' only when the one setting asks for it and the picture is wide and opaque; else '1K'."""
        if self.asked_size is not None:
            if transparent:
                raise ValueError('a transparent picture cannot ask a size')
            return self.asked_size
        wanted = str(self.env.get('OMNI_GOOGLE_IMAGE_SIZE', '')).strip() == '2K'
        return '2K' if wanted and ratio in WIDE_RATIOS and not transparent else '1K'

    def _size(self, requirement) -> str:
        return self._sized(requirement.constraints.get('image_size'))._size_for(str(requirement.constraints.get('aspect_ratio') or '1:1'),
                              requirement.constraints.get('background'))

    def _transparent(self, requirement) -> bool:
        """True for a transparent request (its model and price are configured); False for every other request. An unknown
        `background` value raises, and a transparent request with no transparent model raises: never an opaque image."""
        background = requirement.constraints.get('background')
        if background is None:
            return False
        if background not in BACKGROUNDS:
            raise ValueError('Unsupported image background ' + repr(background)[:40] + '; supported: ' + ', '.join(BACKGROUNDS))
        if not self.transparent_model:
            raise GoogleImageRefused('A transparent image was asked and OMNI_GOOGLE_IMAGE_TRANSPARENT_MODEL is not set; '
                                     'refused before any call (an opaque image is never made in its place)', definite=True)
        return True

    def _validate(self, requirement):
        if requirement.key != 'media.image.generate':
            raise LookupError('Unsupported Google image capability')
        # No upper bound (the owner, 2026-11-26: no image cap): each image is its own call below, so the loop's bound
        # is the requirement's own quantity, and the quote (maximum x count) is what the build's ceiling admits.
        if int(requirement.quantity) != requirement.quantity or requirement.quantity < 1:
            raise ValueError('Direct Google image generation needs a whole number of images, at least 1')
        from .image_provider import PredictionImageProvider
        prompt = PredictionImageProvider._prompt(self, requirement)
        if not prompt.strip() or len(prompt.encode('utf-8')) > 16000:
            raise ValueError('Image prompt must be nonempty and at most 16000 UTF-8 bytes')
        return prompt

    def _get(self, key):
        try:
            return json.loads(self.store.get_bytes(key))
        except (KeyError, FileNotFoundError):
            return None
        except Exception as exc:
            detail = getattr(exc, 'response', {})
            if isinstance(detail, dict) and detail.get('Error', {}).get('Code') in {'NoSuchKey', '404', 'NotFound'}:
                return None
            raise

    @staticmethod
    def _refuse_http(exc):
        """A non-429 HTTP answer. 4xx is a definite refusal (nothing created), except 408/425 (a timeout or too early: the
        request may have been taken), which stay ambiguous like a 5xx."""
        if exc.code == 400:                                          # Google answers a bad key with 400 too: said apart, by its one fixed word and nothing else of the body
            try:
                bad_key = b'API_KEY_INVALID' in exc.read(65536)
            except (OSError, http.client.HTTPException, AttributeError, ValueError):
                bad_key = False
            if bad_key:
                raise GoogleImageRefused('Google refused the image request (HTTP 400, API_KEY_INVALID)', definite=True) from None
        if 400 <= exc.code < 500 and exc.code not in (408, 425):
            raise GoogleImageRefused('Google refused the image request (HTTP ' + str(exc.code) + ')', definite=True) from None
        raise GoogleImageRefused('Google image request failed (HTTP ' + str(exc.code) + '); whether it was charged '
                                 'is unknown, so it is not retried automatically', definite=False) from None

    def _reference(self, requirement, model):
        """(base64 data, mime, sha256) of constraints['reference_image'], or None when absent; anything else raises."""
        ref = requirement.constraints.get('reference_image')
        if ref is None:
            return None
        if model not in REFERENCE_MODELS:
            raise ValueError('A reference image was given for ' + model + ', a model with no documented image input')
        if not isinstance(ref, dict) or set(ref) != {'mime', 'data'}:
            raise ValueError("A reference image is {'mime', 'data'}")
        from .image_provider import sniff_image
        try:
            data = base64.b64decode(ref['data'], validate=True)
            mime, _w, _h = sniff_image(data)
        except (TypeError, ValueError):
            raise ValueError('The reference image is not a PNG, JPEG or WebP image') from None
        if mime != ref['mime'] or len(data) > MAX_REFERENCE_BYTES:
            raise ValueError('The reference image does not match its type or is over ' + str(MAX_REFERENCE_BYTES) + ' bytes')
        if requirement.constraints.get('reference_shows_person'):
            # a person's photo leaves the platform only with a recorded consent (who agreed, for what): no consent, nothing is sent
            if not str(requirement.constraints.get('reference_consent') or '').strip():
                raise PermissionError('a reference image that shows a person is sent to Google only with a recorded consent (constraints.reference_consent)')
        return ref['data'], mime, hashlib.sha256(data).hexdigest()

    @timed                  # E13: the time of one picture, a rate-limit wait included
    def _generate(self, prompt, ratio, *, transparent=False, reference=None):
        if not external_spend_enabled(self.env):
            raise ModelPolicyViolation(SPEND_DISABLED)
        # No maxOutputTokens: Google's docs say the Nano Banana image models do not support it ("setting it can cause
        # incomplete or failed requests"). The rest of this request shape is NOT verified live.
        config = {'responseModalities': ['IMAGE'], 'candidateCount': 1,
                  'imageConfig': {'imageSize': self._size_for(ratio, transparent), 'aspectRatio': ratio}}
        model = self.model
        if transparent:     # no output MIME type: unset returns image/png for TRANSPARENT (ImageConfig.background)
            config['imageConfig']['background'] = 'TRANSPARENT'
            model = self.transparent_model
        parts = [{'text': prompt}]
        if reference is not None:       # (data, mime, sha256) from _reference: the image after the text, as Google's example
            parts.append({'inlineData': {'mimeType': reference[1], 'data': reference[0]}})
        body = {'contents': [{'role': 'user', 'parts': parts}], 'generationConfig': config}
        try:
            key = api_key(self.env)
        except ValueError as exc:
            raise GoogleImageRefused(str(exc), definite=True) from None
        req = request.Request('https://generativelanguage.googleapis.com/v1beta/models/' + model + ':generateContent',
                              data=json.dumps(body).encode(), method='POST',
                              headers={'Content-Type': 'application/json', 'x-goog-api-key': key,
                                       'User-Agent': '148AI-google-image/1'})
        attempt, waited = 0, 0.0
        while True:
            attempt += 1
            mark(self, 'sent')
            try:
                with self.urlopen(req, timeout=180) as response:
                    raw = response.read(MAX_BODY_BYTES + 1)
                break
            except error.HTTPError as exc:
                if exc.code != 429:
                    self._refuse_http(exc)
                # 429: Google refused before creating anything, so the same request is safe to repeat -- the bounded backoff
                # of the Replicate provider (same constants), then ProviderRateLimited (a degraded image), as there.
                from . import image_provider as ip
                retry_after = ip.parse_retry_after_seconds(exc.headers.get('Retry-After') if exc.headers else None)
                wait = (max(float(retry_after), 1.0) if retry_after is not None
                        else ip.RATE_LIMIT_BACKOFF_SECONDS * 2 ** (attempt - 1))
                if attempt >= ip.RATE_LIMIT_ATTEMPTS or waited + wait > ip.RATE_LIMIT_BUDGET_SECONDS:
                    raise ip.ProviderRateLimited('Google image provider rate limited (HTTP 429: quota) after '
                                                 + str(attempt) + ' tries', retry_after_seconds=retry_after) from None
                self.sleep(wait)
                waited += wait
            except (OSError, http.client.HTTPException) as exc:   # timeout, reset, IncompleteRead: the request may have arrived
                raise GoogleImageRefused('Google image request did not complete (' + type(exc).__name__ + '); whether it was '
                                         'charged is unknown, so it is not retried automatically', definite=False) from None
        if len(raw) > MAX_BODY_BYTES:
            raise GoogleImageRefused('Google image response exceeds byte limit', definite=False)
        try:
            payload = json.loads(raw)
        except ValueError:
            raise GoogleImageRefused('Google image response was not valid JSON', definite=False) from None
        candidates = payload.get('candidates') or []
        images = [part['inlineData'] for candidate in candidates
                  for part in (candidate.get('content') or {}).get('parts', [])
                  if isinstance(part, dict) and 'inlineData' in part]
        if len(images) == 0:
            feedback = payload.get('promptFeedback') or {}
            why = feedback.get('blockReason') or next((c.get('finishReason') for c in candidates
                                                       if c.get('finishReason') not in (None, 'STOP')), None)
            safety = bool(feedback.get('blockReason')) or 'SAFETY' in str(why) or str(why) in ('PROHIBITED_CONTENT', 'BLOCKLIST', 'SPII', 'IMAGE_OTHER')
            raise GoogleImageRefused(('Google returned no image: blocked by its safety filters (' if safety
                                      else 'Google returned no image: it stopped with finishReason (') + str(why) + ')'
                                     if why else 'Google returned no image', definite=True)
        if len(images) != 1:
            raise GoogleImageRefused('Google returned ' + str(len(images)) + ' images, expected exactly one',
                                     definite=False)
        image = images[0]
        try:
            data = base64.b64decode(image['data'], validate=True)
            from .image_provider import sniff_image
            mime, _, _ = sniff_image(data)
        except (KeyError, ValueError, TypeError):
            raise GoogleImageRefused('Google returned an image that could not be read', definite=False) from None
        if mime != image.get('mimeType'):
            raise GoogleImageRefused('Google image MIME does not match its bytes', definite=False)
        made = {'data': image['data'], 'mime': mime, 'sha256': hashlib.sha256(data).hexdigest(),
                'usage': payload.get('usageMetadata') or {}}
        if transparent:
            seen = transparency(data)
            if not seen['ok']:
                raise GoogleImageNotTransparent('Google answered a transparent request of ' + model + ' with an image '
                                                'that is not transparent (' + mime + ': ' + seen['reason'] + ')', image=made)
            made.update(model=model, background='transparent', clear_share=round(seen['clear_share'], 4),
                        clear_border_share=round(seen['clear_border_share'], 4))
        return made

    def submit(self, requirement, *, idempotency_key):
        prompt = self._validate(requirement)
        try:
            transparent = self._transparent(requirement)
        except GoogleImageRefused as exc:
            raise exc.as_capability_error() from None
        if not isinstance(idempotency_key, str) or not idempotency_key.strip():
            raise ValueError('A nonempty image idempotency key is required')
        if self.store is None or not getattr(self.journal, 'durable', False):
            raise RuntimeError('Direct Google images require durable storage and submission journal')
        ratio = str(requirement.constraints.get('aspect_ratio') or '1:1')
        if ratio not in {'1:1', '2:3', '3:2', '3:4', '4:3', '4:5', '5:4', '9:16', '16:9', '21:9'}:
            raise ValueError('Unsupported image aspect ratio')
        # a transparent request hashes its own model and background; an opaque one hashes exactly what it did before
        parts = [self.model, requirement.id, prompt, ratio, int(requirement.quantity)]
        if transparent:
            parts += [self.transparent_model, 'TRANSPARENT']
        reference = self._reference(requirement, self.transparent_model if transparent else self.model)
        if reference is not None:
            parts += ['REFERENCE', reference[2]]
        size = requirement.constraints.get('image_size')
        if size is not None:            # a request that asks its own size hashes it; every other request hashes exactly what it did
            self._sized(size)._size_for(ratio, transparent)          # refused here, before anything is journalled
            parts += ['SIZE', size]
        digest = hashlib.sha256(json.dumps(parts).encode()).hexdigest()
        task = hashlib.sha256((self.name + '\0' + idempotency_key).encode()).hexdigest()
        manifest_key = 'provider-results/google-image/' + task + '/manifest.json'
        existing = self._get(manifest_key)
        if existing:
            if existing['request_hash'] != digest:
                raise ValueError('Image idempotency key reused for a different request')
            return ProviderTaskHandle(self.name, task, requirement.id, idempotency_key)
        if not external_spend_enabled(self.env):
            raise ModelPolicyViolation(SPEND_DISABLED)
        for index in range(int(requirement.quantity)):
            child_key = idempotency_key + ':' + str(index)
            result_key = 'provider-results/google-image/' + task + '/' + str(index) + '.json'
            image = self._get(result_key)
            if image:
                if image['request_hash'] != digest:
                    raise ValueError('Image idempotency key reused for a different request')
                continue
            record = self.journal.begin(child_key, provider=self.name)
            if record.preexisting:
                from .image_provider import AmbiguousSubmission
                raise AmbiguousSubmission('Previous Google image request needs reconciliation')
            try:
                image = {**self._sized(size)._generate(prompt, ratio, transparent=transparent, reference=reference), 'request_hash': digest}
            except GoogleImageRefused as exc:
                # A DEFINITE refusal (a 4xx, a safety block) created and charged nothing: close the journal entry so a later
                # retry is not refused as ambiguous. An ambiguous outcome (5xx, timeout, unreadable answer) stays open.
                if exc.definite:
                    self.journal.clear(child_key)
                raise exc.as_capability_error() from None
            except ProviderRateLimited:
                self.journal.clear(child_key)       # 429: rejected before creation, safe to ask again later
                raise
            self.store.put_bytes(result_key, json.dumps(image).encode())
            self.journal.record_task(child_key, task)
        manifest = {'request_hash': digest, 'quantity': int(requirement.quantity)}
        if reference is not None and requirement.constraints.get('reference_shows_person'):
            # what left the platform, for the record: the picture's digest and the consent text, never its bytes
            manifest['reference_sha256'] = reference[2]
            manifest['reference_consent'] = str(requirement.constraints.get('reference_consent'))[:300]
        self.store.put_bytes(manifest_key, json.dumps(manifest).encode())
        return ProviderTaskHandle(self.name, task, requirement.id, idempotency_key)

    def stored(self, idempotency_key: str):
        """The handle of the picture this idempotency key already holds (its manifest is stored), WHATEVER request made it; None when
        it holds none. Reading it sends nothing and costs nothing: a resumed build whose prompt changed (a new translation, a new
        look) gets the picture an earlier attempt paid for, instead of submit's refusal of a key reused for another request."""
        if self.store is None or not isinstance(idempotency_key, str) or not idempotency_key.strip():
            return None
        task = hashlib.sha256((self.name + '\0' + idempotency_key).encode()).hexdigest()
        if not self._get('provider-results/google-image/' + task + '/manifest.json'):
            return None
        return ProviderTaskHandle(self.name, task, 'stored', idempotency_key)

    def drawn_without_person(self, handle) -> bool:
        """True only when the stored request behind `handle` shows that no picture of a real person was sent with it (the manifest names the reference
        and the consent of every request that sent one). Nothing stored, nothing shown: False."""
        self._check_handle(handle)
        manifest = self._get('provider-results/google-image/' + handle.provider_task_id + '/manifest.json')
        return bool(manifest) and not ({'reference_sha256', 'reference_consent'} & set(manifest))

    def _check_handle(self, handle):
        expected = hashlib.sha256((self.name + '\0' + handle.idempotency_key).encode()).hexdigest()
        if handle.provider != self.name or handle.provider_task_id != expected:
            raise ValueError('Google image handle does not match its provider and idempotency key')

    def poll(self, handle):
        self._check_handle(handle)
        if self._get('provider-results/google-image/' + handle.provider_task_id + '/manifest.json') is None:
            raise RuntimeError('Google image result is incomplete; reconciliation required')
        return ProviderTaskState('SUCCEEDED', 1.0)

    def collect(self, handle):
        self._check_handle(handle)
        prefix = 'provider-results/google-image/' + handle.provider_task_id + '/'
        manifest = self._get(prefix + 'manifest.json')
        if not manifest:
            raise RuntimeError('Google image result is unavailable')
        payloads = []
        usage = []
        for index in range(manifest['quantity']):
            image = self._get(prefix + str(index) + '.json')
            if not image or image['request_hash'] != manifest['request_hash']:
                raise RuntimeError('Stored Google image result is incomplete')
            data = base64.b64decode(image['data'], validate=True)
            if hashlib.sha256(data).hexdigest() != image['sha256']:
                raise RuntimeError('Stored Google image checksum mismatch')
            from .image_provider import sniff_image
            mime, _, _ = sniff_image(data)
            if mime != image['mime']:
                raise RuntimeError('Stored Google image MIME mismatch')
            ext = {'image/png': 'png', 'image/jpeg': 'jpg', 'image/webp': 'webp'}[mime]
            provenance = {'provider': 'google', 'model': image.get('model', self.model), 'source': 'direct Google API'}
            if image.get('background') == 'transparent':
                provenance.update(background='transparent', clear_share=image['clear_share'],
                                  clear_border_share=image['clear_border_share'])
            payloads.append(ProviderArtifactPayload(mime, data, filename='image-' + str(index) + '.' + ext,
                                                   provenance=provenance))
            usage.append(image['usage'])
        return ProviderExecutionResult((), None, {'responses': usage},
                                       {'model': self.model, 'cost_basis': 'provider_cost_not_reported'}, tuple(payloads))

    def cancel(self, handle):
        # generateContent is synchronous. Completed results remain recoverable;
        # no cancellation endpoint or refund is invented.
        return None
