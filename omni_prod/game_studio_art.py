"""Generated art for a free-form game (owner 2026-12-12): a CARTOON hero made from the customer's photo, and illustrated stage backgrounds.

Both go through the platform's one image seam (`providers.image_provider.build_image_provider`: Google today, with its durable journal,
idempotency key, spend switch and unknown-price rule). This module only decides WHAT is asked, WHETHER it may be asked, and what is said
afterwards. Nothing here draws or invents a picture: a picture is either what the provider returned (checked and fitted to the page's
weight) or it is absent and the report says so (no fake art is portrayed as generated).

Privacy (a child's photo is personal data): the photo is sent to the external provider ONLY when `consent` names who agreed, and the
caller gives that only for the owner's own account (`art_enabled`). With a photo and no consent nothing is sent, no hero is made, and the report
says `photo.sent = false` and why. The report records the photo's sha256 and the consent text, never its bytes.

Cost: bounded by the build's own limits (the owner's 25 USD and 400 calls stay, `pricing.FOUNDER_SAFETY_BUILD_USD`); the provider's quote is read before
each call and an unpriced quote is recorded as unknown, never as a number. At most 1 hero and STAGES backgrounds are asked: 6 calls.

The hero is drawn on a flat chroma-key green (#00ff00) because the model returns no transparency: the kit keys the green out in the browser
(studio.js `g.hero()`), so the picture needs no image editor on the worker.
"""
from __future__ import annotations

import base64
import hashlib
import os
from dataclasses import dataclass, field

from .image_prompt import IMAGE_CAPABILITY, NEGATIVE, english_for

ART_MODES = ('off', 'owner')
STAGES = 5
HERO_PATH, STAGE_PATH = 'assets/148ai-hero-1.{ext}', 'assets/148ai-stage-{n}.{ext}'
EXT = {'image/webp': 'webp', 'image/jpeg': 'jpg', 'image/png': 'png'}
STAGE_MOODS = ('bright morning, the first easy area, fresh colours', 'busy midday, open and colourful, lots of life',
               'golden sunset, the tension rising, long shadows', 'night, glowing lights and deep blues, a little dangerous',
               'the dramatic final arena, epic light, a sense of climax')
MAX_PHOTO_SIDE = 1024
MAX_IMAGE_BYTES = 360_000          # one picture as carried (web_rendition.BUDGET_BYTES): six of them stay under the repository's size bound


@dataclass
class ArtPlan:
    """What the worker decided for one build: the provider, the translator (the build's own gateway), the customer's photo and the consent
    for it (None without either). The art itself is made lazily, once, by the builder (the repair rounds reuse it: no second spend)."""
    provider: object
    translate: object
    photo: tuple | None = None
    consent: str | None = None


class ArtError(RuntimeError):
    """The art could not be made; the caller says so and does not portray anything else as generated."""


def art_mode(env=None) -> str:
    raw = ((os.environ if env is None else env).get('OMNI_GAME_FREE_ART') or 'off').strip().lower()
    if raw not in ART_MODES:
        raise ValueError(f'OMNI_GAME_FREE_ART must be one of {list(ART_MODES)}, not {raw!r}')
    return raw


def art_enabled(account_id, env=None) -> bool:
    """May THIS account's free-form game get generated art (and its photo go to the provider)? `owner` is the owner's own account,
    hard-coded (pricing.owner_account), never an operator list."""
    if art_mode(env) == 'off':
        return False
    from .pricing import owner_account
    return owner_account(account_id)


def consent_text(account_id) -> str:
    """What is recorded as the consent for a photo: the owner's own account, for this one purpose. Written here so the text has one source."""
    return f'the owner (account {account_id}) asked for this game and its own photo to be made into the hero; sent once to the image provider'


def hero_prompt(english: str) -> str:
    return ('Turn the person in the attached photo into a full-body 2D cartoon game character: keep the face, hair, skin tone and expression recognisable and friendly, '
            'thick clean outlines, soft cel shading, a big head, a simple outfit that fits this game: ' + english.rstrip('.') + '. '
            'Standing, facing right, the whole body in view. The background is one flat, solid, bright green (#00ff00), with no ground, no shadow and nothing else. ' + NEGATIVE)


def stage_prompt(english: str, n: int, total: int) -> str:
    mood = STAGE_MOODS[min(n, len(STAGE_MOODS)) - 1]
    return (f'An illustrated side-scrolling game background for this game: {english.rstrip(".")}. Stage {n} of {total}: {mood}. '
            'Wide painterly cartoon scene with layered depth (far hills or skyline, middle ground, a clear empty area at the bottom for characters to stand on), no characters, no UI. ' + NEGATIVE)


@dataclass
class ArtResult:
    files: dict = field(default_factory=dict)        # repository path -> (bytes, mime)
    hero: str | None = None
    stages: list = field(default_factory=list)
    report: dict = field(default_factory=dict)


def _fit(data: bytes, mime: str, *, label: str) -> tuple[bytes, str]:
    """The picture as the page carries it: at most MAX_IMAGE_BYTES, no metadata (web_rendition re-encodes, as for every image of the platform)."""
    from .web_rendition import rendition
    r = rendition(data, mime, place='products', max_bytes=MAX_IMAGE_BYTES, label=label)
    if r.get('over_budget'):
        raise ArtError(f'{label} is {r["bytes"]} bytes after fitting; at most {MAX_IMAGE_BYTES}')
    return r['data'], r['mime']


def _ask(provider, *, build_id: str, role: str, purpose: str, prompt: str, ratio: str, photo=None, consent=None, note: dict) -> tuple[bytes, str]:
    from .capabilities import CapabilityRequirement
    constraints = {'prompt': prompt, 'aspect_ratio': ratio}
    if photo is not None:
        # main's reference-image path (#751: one image, REFERENCE_MODELS, hashed into the idempotency key) plus the person gate of the connector
        constraints['reference_image'] = {'mime': photo[1], 'data': base64.b64encode(photo[0]).decode('ascii')}
        constraints['reference_shows_person'] = True
        constraints['reference_consent'] = consent
    req = CapabilityRequirement(id=f'game-free-art-{role}', key=IMAGE_CAPABILITY, purpose=purpose, required=False, constraints=constraints)
    quote = provider.quote(req)                                  # read before the call: an unpriced one is recorded as unknown
    from .provider_contracts import unpriced as is_unpriced
    note['quote'] = 'unknown' if is_unpriced(quote.pricing_version) else str(quote.maximum_cost_usd)
    if photo is not None:
        note['photo_request_made'] = True                        # from here the picture may have left the platform, whatever happens next
    handle = provider.submit(req, idempotency_key=f'{build_id}:game-free-art:{role}')
    state = provider.poll(handle)
    if state.status != 'SUCCEEDED':
        raise ArtError(f'the image provider ended {role} as {state.status}')
    result = provider.collect(handle)
    if not result.payloads or not result.payloads[0].data:
        raise ArtError(f'the image provider returned no picture for {role}')
    p = result.payloads[0]
    if p.mime_type not in EXT:
        raise ArtError(f'{role}: a picture of type {p.mime_type!r} cannot be carried')
    return bytes(p.data), p.mime_type


def strip_photo(data: bytes, mime: str) -> tuple[bytes, str]:
    """The customer's photo as it is sent: decoded and re-encoded as PNG, so EXIF (GPS, device, time) and any other metadata is gone, at most
    MAX_PHOTO_SIDE pixels on the long side. A file that is not an image raises ArtError: nothing is sent."""
    import io
    from PIL import Image, UnidentifiedImageError
    try:
        with Image.open(io.BytesIO(data)) as im:
            im = im.convert('RGBA' if 'A' in im.getbands() else 'RGB')
            im.thumbnail((MAX_PHOTO_SIDE, MAX_PHOTO_SIDE))
            out = io.BytesIO()
            im.save(out, format='PNG')
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ArtError(f'the photo is not an image that can be sent: {type(exc).__name__}') from exc
    return out.getvalue(), 'image/png'


def generate(provider, *, build_id: str, description: str, translate, photo=None, consent=None, stages: int = STAGES) -> ArtResult:
    """The hero (only with a photo AND a consent) and `stages` backgrounds. `photo` is (bytes, mime). Any provider failure for the hero or a
    background is recorded in the report under `failed` with its reason and the picture is absent: nothing replaces it. A privacy refusal is
    not a failure: the photo is not sent, and the report says so."""
    if not 0 <= stages <= STAGES:
        raise ValueError(f'stages is 0 to {STAGES}')
    english = english_for({'subject': description}, translate=translate, store=None, key='')
    out = ArtResult()
    rep = out.report = {'provider': getattr(provider, 'name', type(provider).__name__), 'images': [], 'failed': [],
                        'photo': {'given': photo is not None, 'sent': False, 'sha256': None, 'consent': None, 'reason': None}}
    if photo is not None:
        photo = strip_photo(*photo)          # metadata (EXIF/GPS) never leaves; what is sent, and recorded, is this re-encoded picture
        rep['photo']['sha256'] = hashlib.sha256(photo[0]).hexdigest()
        if not (consent or '').strip():
            rep['photo']['reason'] = 'no consent recorded: the photo was not sent to the provider and no hero was generated'
        else:
            rep['photo']['consent'] = consent
    jobs = []
    if photo is not None and (consent or '').strip():
        jobs.append(('hero', 'game hero character', hero_prompt(english), '3:4', photo))
    for n in range(1, stages + 1):
        jobs.append((f'stage-{n}', 'game stage background', stage_prompt(english, n, stages), '16:9', None))
    for role, purpose, prompt, ratio, ph in jobs:
        note = {'role': role}
        try:
            data, mime = _ask(provider, build_id=build_id, role=role, purpose=purpose, prompt=prompt, ratio=ratio, photo=ph, consent=consent, note=note)
            if ph is not None:
                rep['photo']['sent'] = True
            data, mime = _fit(data, mime, label=role)
        except Exception as exc:                                  # noqa: BLE001 -- recorded with its reason; the picture is absent, nothing replaces it
            if ph is not None and note.get('photo_request_made'):
                rep['photo']['sent'] = 'unknown'                  # the request went out and did not come back whole: say that, not "no"
            rep['failed'].append({'role': role, 'reason': f'{type(exc).__name__}: {str(exc)[:200]}'})
            continue
        path = (HERO_PATH if role == 'hero' else STAGE_PATH).format(n=role.split('-')[-1], ext=EXT[mime])
        out.files[path] = (data, mime)
        if role == 'hero':
            out.hero = path
        else:
            out.stages.append(path)
        rep['images'].append({**note, 'path': path, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest(), 'source': 'provider'})
    return out


def strip_bindings(prompt: str) -> str:
    """The request as the model sees it: the platform's upload binding lines (attachment ids, digests, markers) are replaced by a plain
    note of what the picture shows."""
    from .uploaded_assets import _IMAGE_BINDING
    return _IMAGE_BINDING.sub(lambda m: f'[the customer attached picture {m[1]}: {m[7]}]', prompt or '')


def photos_from_request(request: dict, *, pool, store) -> list:
    """The customer's own pictures bound in the approved request, as [(bytes, mime, what it shows)], read through the platform's one attachment
    repository (owner and project checked, digest checked). [] when the request binds none. A binding that cannot be read RAISES (ArtError)."""
    from .uploaded_assets import _IMAGE_BINDING
    found = list(_IMAGE_BINDING.finditer(request.get('prompt') or ''))
    if not found:
        return []
    if pool is None or store is None:
        raise ArtError('the request has uploaded pictures and there is no attachment storage to read them from')
    from .attachments import AttachmentRepository
    repo, out = AttachmentRepository(pool, store), []
    for m in found:
        try:
            row = repo.get(project_id=request.get('public_project_id'), account_id=str(request['user_id']), attachment_id=m[2])
            if row['sha256'] != m[3]:
                raise ArtError(f'uploaded picture {m[1]}: its digest changed since the brief')
            out.append((repo.read(row), row['mime'], m[7]))
        except KeyError as exc:
            raise ArtError(f'uploaded picture {m[1]} is not this customer\'s or this project\'s: {exc}') from exc
    return out


def run_plan(plan: ArtPlan, *, build_id: str, description: str) -> ArtResult:
    return generate(plan.provider, build_id=build_id, description=description, translate=plan.translate, photo=plan.photo, consent=plan.consent)
