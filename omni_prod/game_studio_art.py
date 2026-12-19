"""Generated art for a free-form game (owner 2026-12-12): a CARTOON hero made from the customer's photo, and illustrated stage backgrounds.

Both go through the platform's one image seam (`providers.image_provider.build_image_provider`: Google today, with its durable journal,
idempotency key, spend switch and unknown-price rule). This module only decides WHAT is asked, WHETHER it may be asked, and what is said
afterwards. Nothing here draws or invents a picture: a picture is either what the provider returned (checked and fitted to the page's
weight) or it is absent and the report says so (no fake art is portrayed as generated).

Privacy (a child's photo is personal data): the photo is sent to the external provider ONLY when `consent` names who agreed, and the
caller gives that only for the owner's own account (`art_enabled`). With a photo and no consent nothing is sent, no hero is made, and the report
says `photo.sent = false` and why. The report records the photo's sha256 and the consent text, never its bytes.

Cost: the provider's quote is read before each call; an unpriced, unreadable, negative or non-finite quote is refused, and so is one over MAX_IMAGE_USD for a picture or
past MAX_BUILD_USD for the art of one build (fail closed, nothing is sent). The owner's own runaway bound (25 USD, 400 calls, `pricing.FOUNDER_SAFETY_*`) still applies
around it. At most 1 hero and STAGES backgrounds are asked: 6 calls.

The hero is drawn on a flat chroma-key green (#00ff00) because the model returns no transparency: the kit keys the green out in the browser
(studio.js `g.hero()`), so the picture needs no image editor on the worker.
"""
from __future__ import annotations

import base64
import hashlib
import os
from dataclasses import dataclass, field
from decimal import Decimal

from .image_prompt import IMAGE_CAPABILITY, NEGATIVE, english_for

ART_MODES = ('off', 'owner')
STAGES = 5
HERO_PATH, STAGE_PATH = 'assets/148ai-hero-1.{ext}', 'assets/148ai-stage-{n}.{ext}'
EXT = {'image/webp': 'webp', 'image/jpeg': 'jpg', 'image/png': 'png'}
STAGE_MOODS = ('bright morning, the first easy area, fresh colours', 'busy midday, open and colourful, lots of life',
               'golden sunset, the tension rising, long shadows', 'night, glowing lights and deep blues, a little dangerous',
               'the dramatic final arena, epic light, a sense of climax')
MAX_PHOTO_SIDE = 1024
MAX_IMAGE_BYTES = 360_000          # one picture as carried: six of them stay under the repository's size bound
# Spend caps, checked BEFORE each request on the provider's own quote (fail closed: an unpriced quote is refused, so nothing is sent without a number).
# Per image 0.20 USD and per build 1.00 USD: the build's own cap is 2 USD for a customer (pricing), so the art takes at most half of it; the owner's account
# is exempt from that cap and keeps only the runaway bound (25 USD, 400 calls), so these two are this module's own, not a restatement of pricing.
# 6 pictures at up to 0.20 would be 1.20: the sixth is refused once 1.00 is spent, and says so in the report.
MAX_IMAGE_USD, MAX_BUILD_USD = Decimal('0.20'), Decimal('1.00')


@dataclass
class ArtPlan:
    """What the worker decided for one build: the provider, the translator (the build's own gateway), the customer's photo and the consent
    for it (None without either). The art itself is made lazily, once, by the builder (the repair rounds reuse it: no second spend)."""
    provider: object
    translate: object
    photo: tuple | None = None
    consent: str | None = None
    photo_note: str | None = None        # why no photo was sent when the customer gave pictures (several, or none of them marked as the person)
    ready_hero: tuple | None = None      # (bytes, mime) of the hero the owner approved in the preview (game_hero_preview): used as is, no second request, no second spend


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


def _fit_png(data: bytes, label: str) -> tuple[bytes, str]:
    """The keyed hero as the page carries it: LOSSLESS PNG (a lossy WebP smears the green key into the figure's edge), at most MAX_IMAGE_BYTES, by stepping the long
    side down 768, 640, 512, 384 px until it fits; none fits: ArtError."""
    import io
    from PIL import Image, UnidentifiedImageError
    try:
        with Image.open(io.BytesIO(data)) as im:
            base = im.convert('RGBA' if 'A' in im.getbands() else 'RGB')
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ArtError(f'{label} is not an image: {type(exc).__name__}') from exc
    for side in (768, 640, 512, 384):
        im = base.copy()
        im.thumbnail((side, side))
        out = io.BytesIO()
        im.save(out, format='PNG', optimize=True)
        if out.tell() <= MAX_IMAGE_BYTES:
            return out.getvalue(), 'image/png'
    raise ArtError(f'{label} does not fit {MAX_IMAGE_BYTES} bytes as a lossless PNG even at 384 px')


def _ask(provider, *, build_id: str, role: str, purpose: str, prompt: str, ratio: str, photo=None, consent=None, note: dict, spend: dict) -> tuple[bytes, str]:
    from .capabilities import CapabilityRequirement
    constraints = {'prompt': prompt, 'aspect_ratio': ratio}
    if photo is not None:
        # main's reference-image path (#751: one image, REFERENCE_MODELS, hashed into the idempotency key) plus the person gate of the connector
        constraints['reference_image'] = {'mime': photo[1], 'data': base64.b64encode(photo[0]).decode('ascii')}
        constraints['reference_shows_person'] = True
        constraints['reference_consent'] = consent
    req = CapabilityRequirement(id=f'game-free-art-{role}', key=IMAGE_CAPABILITY, purpose=purpose, required=False, constraints=constraints)
    quote = provider.quote(req)                                  # read before the call, and the call is refused when it is unpriced or over a cap
    from .provider_contracts import unpriced as is_unpriced
    if is_unpriced(quote.pricing_version):
        note['quote'] = 'unknown'
        raise ArtError(f'{role} refused before any request: the provider quote carries no price (no spend without a number)')
    try:
        price = Decimal(str(quote.maximum_cost_usd))
    except ArithmeticError as exc:                               # decimal.InvalidOperation is one
        note['quote'] = 'unreadable'
        raise ArtError(f'{role} refused before any request: the provider quote {str(quote.maximum_cost_usd)[:40]!r} is not a number') from exc
    if not price.is_finite() or price < 0:
        note['quote'] = 'unreadable'
        raise ArtError(f'{role} refused before any request: the provider quote {price} is not a finite number of at least 0')
    note['quote'] = str(price)
    if price > MAX_IMAGE_USD:
        raise ArtError(f'{role} refused before any request: its quote {price} USD is over the {MAX_IMAGE_USD} USD cap of one picture')
    if spend['quoted'] + price > MAX_BUILD_USD:
        raise ArtError(f'{role} refused before any request: {spend["quoted"]} USD quoted so far plus {price} is over the {MAX_BUILD_USD} USD cap of the art of one build')
    spend['quoted'] += price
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


MAX_DESCRIPTION_CHARS = 900       # what the translation is asked for: the English line is bounded (image_prompt.MAX_CHARS), so is its source


def art_description(request: str, *, limit: int = MAX_DESCRIPTION_CHARS) -> str:
    """What the game's art is made from: the game's name and play line and the customer's answer about the picture FIRST,
    then the request as it came, the whole bounded to `limit` characters at a word. A long brief (the owner's run past 1,700
    characters) put the subject at the end of the text and a bound cut it off; now the subject is what the bound keeps. A
    request with neither is returned unchanged."""
    from .capability_planner import game_subject, recorded_picture_answer
    head = [part for part in (game_subject(request), recorded_picture_answer(request)) if part]
    if not head:
        return request
    text = ' | '.join(dict.fromkeys(head)) + '\n\n' + request
    return text if len(text) <= limit else text[:limit].rsplit(' ', 1)[0]


def generate(provider, *, build_id: str, description: str, translate, photo=None, consent=None, stages: int = STAGES, photo_note: str | None = None,
             ready_hero: tuple | None = None) -> ArtResult:
    """The hero (only with a photo AND a consent) and `stages` backgrounds. `photo` is (bytes, mime). Any provider failure for the hero or a
    background is recorded in the report under `failed` with its reason and the picture is absent: nothing replaces it. A privacy refusal is
    not a failure: the photo is not sent, and the report says so."""
    if not 0 <= stages <= STAGES:
        raise ValueError(f'stages is 0 to {STAGES}')
    english = english_for({'subject': description}, translate=translate, store=None, key='')
    out = ArtResult()
    rep = out.report = {'provider': getattr(provider, 'name', type(provider).__name__), 'images': [], 'failed': [],
                        'photo': {'given': photo is not None, 'sent': False, 'sha256': None, 'consent': None, 'reason': None}}
    if photo is None and photo_note:
        rep['photo']['reason'] = photo_note
    if photo is not None and photo_note:
        rep['photo']['note'] = photo_note        # a default taken for the photo (the only picture is the person): said in the report, not silent
    if photo is not None:
        photo = strip_photo(*photo)          # metadata (EXIF/GPS) never leaves; what is sent, and recorded, is this re-encoded picture
        rep['photo']['sha256'] = hashlib.sha256(photo[0]).hexdigest()
        if not (consent or '').strip():
            rep['photo']['reason'] = 'no consent recorded: the photo was not sent to the provider and no hero was generated'
        else:
            rep['photo']['consent'] = consent
    spend = {'quoted': Decimal('0')}
    jobs = []
    if ready_hero is not None:
        # the owner approved this very picture in the preview: it is the hero, nothing is sent again (the report says so, and it carries no quote)
        data, mime = ready_hero
        if mime not in EXT:
            raise ArtError(f'the approved hero is of type {mime!r}, which cannot be carried')
        path = HERO_PATH.format(n='1', ext=EXT[mime])
        out.files[path], out.hero = (bytes(data), mime), path
        rep['images'].append({'role': 'hero', 'path': path, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest(), 'source': 'approved-preview'})
        if photo is not None:
            rep['photo']['reason'] = 'the hero is the picture the owner approved in the preview: the photo was not sent again'
    if photo is not None and (consent or '').strip():
        jobs.append(('hero', 'game hero character', hero_prompt(english), '3:4', photo))
    if ready_hero is not None:
        jobs = [j for j in jobs if j[0] != 'hero']          # the approved picture is the hero: nothing is asked for it
    for n in range(1, stages + 1):
        jobs.append((f'stage-{n}', 'game stage background', stage_prompt(english, n, stages), '16:9', None))
    for role, purpose, prompt, ratio, ph in jobs:
        note = {'role': role}
        try:
            data, mime = _ask(provider, build_id=build_id, role=role, purpose=purpose, prompt=prompt, ratio=ratio, photo=ph, consent=consent, note=note, spend=spend)
            if ph is not None:
                rep['photo']['sent'] = True
            data, mime = _fit_png(data, role) if role == 'hero' else _fit(data, mime, label=role)
        except Exception as exc:                                  # noqa: BLE001 -- recorded with its reason; the picture is absent, nothing replaces it
            if ph is not None and note.get('photo_request_made'):
                rep['photo']['sent'] = 'unknown'                  # the request went out and did not come back whole: say that, not "no"
            rep['failed'].append({'role': role, 'reason': f'{type(exc).__name__}: {str(exc)[:200]}', **({'quote': note['quote']} if 'quote' in note else {})})
            continue
        path = (HERO_PATH if role == 'hero' else STAGE_PATH).format(n=role.split('-')[-1], ext=EXT[mime])
        out.files[path] = (data, mime)
        if role == 'hero':
            out.hero = path
        else:
            out.stages.append(path)
        rep['images'].append({**note, 'path': path, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest(), 'source': 'provider'})
    rep['cost'] = {'quoted_usd': str(spend['quoted']), 'image_cap_usd': str(MAX_IMAGE_USD), 'build_cap_usd': str(MAX_BUILD_USD),
                   'actual_usd': 'not reported by the provider connector (the quote is its maximum)'}
    return out


def public_report(report: dict) -> dict:
    """The report as the game's own files may carry it (.omni/design.json is served with the game): no account id (the consent text names it), no digest of the
    customer's photo. What was sent stays visible as true/false/unknown, with the quotes and the failures."""
    out = {k: v for k, v in (report or {}).items() if k != 'photo'}
    photo = (report or {}).get('photo') or {}
    out['photo'] = {k: photo.get(k) for k in ('given', 'sent', 'reason', 'note', 'other_pictures')}
    return out


def strip_bindings(prompt: str) -> str:
    """The request as the model sees it: the platform's upload binding lines (attachment ids, digests, markers) are replaced by a plain
    note of what the picture shows."""
    from .uploaded_assets import _IMAGE_BINDING
    return _IMAGE_BINDING.sub(lambda m: f'[the customer attached picture {m[1]}: {m[7]}]', prompt or '')


def photos_from_request(request: dict, *, pool, store) -> list:
    """The customer's own pictures bound in the approved request, as [(bytes, mime, what it shows, role)], read through the platform's one attachment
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
            out.append((repo.read(row), row['mime'], m[7], m[6]))          # (bytes, mime, what it shows, the role the customer gave it: person|product|place|other)
        except ArtError:
            raise
        except KeyError as exc:
            raise ArtError(f'uploaded picture {m[1]} is not this customer\'s or this project\'s: {exc}') from exc
        except Exception as exc:  # noqa: BLE001 -- the stored object is gone (R2 says ClientError NoSuchKey, not KeyError): the clear error, not a raw store exception
            from .media_store import _absent
            if _absent(exc):
                raise ArtError(f'uploaded picture {m[1]} is no longer in storage ({type(exc).__name__})') from exc
            raise
    return out


def pick_person(photos) -> tuple[tuple | None, str | None, str | None]:
    """The picture that becomes the hero, as (photo, why-none, defaulted). `photos` are (bytes, mime, shows, role) as `photos_from_request` returns them.
    Exactly one marked `person` is the one. Owner's order 2026-12-18 (the coordinator approved it): when the owner's game brief carries ONE picture and its
    role is not an explicit other one (`product`, `place`), it is the person, the report says it was a default, and the preview card lets the owner reject it.
    Several pictures, or one the owner marked as a product or a place: none is sent (which one shows the person is not known)."""
    persons = [p for p in photos if len(p) > 3 and p[3] == 'person']
    if len(persons) == 1:
        return (persons[0][0], persons[0][1]), None, None
    if len(photos) == 1 and (photos[0][3] if len(photos[0]) > 3 else 'other') == 'other':
        return (photos[0][0], photos[0][1]), None, "the only picture of the brief was taken as the person (its role is 'other', not a product or a place)"
    if not photos:
        return None, None, None
    return None, (f'{len(photos)} picture(s) were given and {len(persons)} of them are marked as the person: '
                  'which one shows the person is not known, so none was sent and no hero was made'), None


def run_plan(plan: ArtPlan, *, build_id: str, description: str) -> ArtResult:
    return generate(plan.provider, build_id=build_id, description=description, translate=plan.translate, photo=plan.photo, consent=plan.consent, photo_note=plan.photo_note,
                    ready_hero=plan.ready_hero)
