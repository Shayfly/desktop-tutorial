"""The owner's preview of the cartoon hero BEFORE the price and the approval (owner 2026-12-18: "גם תצוגה מקדימה לפני בנייה").

One request to the image seam with `stages=0` makes only the hero from the owner's photo. The picture is kept in the durable artifact store under
the project and the digest of the photo; the owner approves it by digest; the build then reads that approved picture and does NOT ask the
provider again (`game_studio_art.ArtPlan.ready_hero`), so the owner pays once. Everything here is owner-only (`game_studio_art.art_enabled`,
OMNI_GAME_FREE_ART=owner, off by default). Every failure raises `ArtError` and is said out loud: no placeholder picture replaces a missing hero.
"""
from __future__ import annotations

import hashlib
import json

from . import game_studio_art as GA
from . import photo_consent as PC
from .game_look import LOOKS, of_a_photo
from .game_studio_art import ArtError


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def hero_key(project_id: str, photo_sha: str, look: str | None = None) -> str:
    """Where the kept hero of a photo is. A hero drawn in a look the customer asked for (game_look.LOOKS) says so in its name; there is one kept hero per photo."""
    return f'game-hero/{project_id}/{photo_sha}/preview{"-" + look if look else ""}.png'


def approved_key(project_id: str, photo_sha: str) -> str:
    return f'game-hero/{project_id}/{photo_sha}/approved.json'


def rejected_key(project_id: str, photo_sha: str) -> str:
    return f'game-hero/{project_id}/{photo_sha}/rejected.json'


def _get(store, key: str):
    """The object, or None when there is none. The production store (S3/R2 through boto3) raises a ClientError with the code NoSuchKey for a missing
    key, not KeyError (production 2026-12-19: every first preview was an unhandled 500); `media_store._absent` is the platform's one test for "absent".
    Any other failure (access, network, integrity) is NOT absence and propagates."""
    from .media_store import _absent
    try:
        return store.get_bytes(key)
    except Exception as exc:  # noqa: BLE001 -- only an absent object is the first-time case; everything else is re-raised
        if _absent(exc):
            return None
        raise


def _kept(store, project_id: str, photo_sha: str) -> tuple:
    """(the kept hero of this photo or None, the look it was drawn in: None is the usual one)."""
    for look in (None, *LOOKS):
        data = _get(store, hero_key(project_id, photo_sha, look))
        if data is not None:
            return data, look
    return None, None


def other_look_note(store, *, project_id: str, photo_sha: str, look: str | None) -> str | None:
    """What is said when the kept hero was drawn in another look than the one now asked for. It is not drawn again (a second picture is a second spend)."""
    data, drawn = _kept(store, project_id, photo_sha)
    look, _note = of_a_photo(look)
    if data is None or drawn == look:
        return None
    return f'the hero of this picture was already drawn in the look {drawn or "usual"} and is kept; the request now asks for the look {look or "usual"}'


def _agreed(store, project_id: str, photo_sha: str) -> str:
    """The answer that lets this photo be drawn ('video' or 'draw'). No answer: ConsentNeeded. A refusal: ArtError."""
    choice = PC.choice_of(store, project_id=project_id, photo_sha=photo_sha)
    if choice is None:
        raise PC.ConsentNeeded('the question about this photo was not answered: it was not sent')
    if choice == PC.NONE:
        raise ArtError('the owner chose no character from this photo: it was not sent')
    return choice


def preview(provider, *, store, translate, account_id, project_id: str, build_id: str, description: str, photo: tuple, role: str = 'other', look: str | None = None,
            look_note: str | None = None) -> dict:
    """The hero alone, from `photo` = (bytes, mime). Returns {hero_png, hero_sha256, photo_sha256, quote_usd, reused, report, note}.
    A hero already kept for this photo is returned as it is, with no request and no spend. No hero made: ArtError with the report's reasons."""
    if role in ('product', 'place'):
        raise ArtError(f'the picture is marked as a {role}, not a person: no hero preview is made from it')
    photo_sha = _digest(photo[0])
    if _get(store, rejected_key(project_id, photo_sha)) is not None:
        raise ArtError('the owner rejected the hero preview of this picture: it is not made again (and not paid for again)')
    choice = _agreed(store, project_id, photo_sha)
    note = None if role == 'person' else "the only picture was taken as the person (its role is 'other', not a product or a place); reject it if it is not"
    look, photo_note = of_a_photo(look)
    note = '; '.join(n for n in (note, look_note, photo_note, other_look_note(store, project_id=project_id, photo_sha=photo_sha, look=look)) if n) or None
    kept, _look = _kept(store, project_id, photo_sha)
    if kept is not None:
        return {'hero_png': kept, 'hero_sha256': _digest(kept), 'photo_sha256': photo_sha, 'quote_usd': '0', 'reused': True, 'report': None, 'note': note}
    out = GA.generate(provider, build_id=build_id, description=description, translate=translate, photo=photo, consent=GA.consent_text(account_id, video=choice == PC.VIDEO), patient=False, stages=0, look=look)          # inside a web request: no long wait, no second ask
    if not out.hero:
        reasons = '; '.join(f"{f['role']}: {f['reason']}" for f in out.report.get('failed', [])) or (out.report.get('photo') or {}).get('reason') or 'no hero was returned'
        raise ArtError(f'no hero preview was made: {reasons}')
    data, mime = out.files[out.hero]
    if mime != 'image/png':
        raise ArtError(f'the hero preview is {mime!r}, not the lossless PNG the game keys the green out of')
    store.put_bytes(hero_key(project_id, photo_sha, look), data)
    return {'hero_png': data, 'hero_sha256': _digest(data), 'photo_sha256': photo_sha, 'quote_usd': out.report['cost']['quoted_usd'], 'reused': False,
            'report': GA.public_report(out.report), 'note': note}


def approve(store, *, project_id: str, photo_sha: str, hero_sha: str) -> dict:
    """The owner approves THIS picture (by digest). Refused when the kept picture is not the one he saw."""
    if _get(store, rejected_key(project_id, photo_sha)) is not None:
        raise ArtError('the owner rejected the hero preview of this picture: make no hero from it')
    _agreed(store, project_id, photo_sha)
    kept, _look = _kept(store, project_id, photo_sha)
    if kept is None:
        raise ArtError('there is no kept hero preview for this picture: make the preview first')
    if _digest(kept) != hero_sha:
        raise ArtError('the kept hero is not the picture that was approved (its digest differs)')
    marker = json.dumps({'photo_sha256': photo_sha, 'hero_sha256': hero_sha}, sort_keys=True).encode()
    old = _get(store, approved_key(project_id, photo_sha))
    if old is None:
        store.put_bytes(approved_key(project_id, photo_sha), marker)
    elif old != marker:
        raise ArtError('a different hero was already approved for this picture')
    return {'approved': True, 'photo_sha256': photo_sha, 'hero_sha256': hero_sha}


def approved_hero(store, *, project_id: str, photo_sha: str) -> tuple | None:
    """(bytes, 'image/png') of the hero the owner approved for this photo, or None when he approved none. A marker whose picture is gone or changed RAISES."""
    raw = _get(store, approved_key(project_id, photo_sha))
    if raw is None:
        return None
    want = json.loads(raw)
    data, _look = _kept(store, project_id, photo_sha)
    if data is None or _digest(data) != want.get('hero_sha256'):
        raise ArtError('the approved hero is missing or changed since the owner approved it')
    return data, 'image/png'


def reject(store, *, project_id: str, photo_sha: str) -> dict:
    """The owner does not want a hero made from this picture: the build then makes NONE from it (no second hero is paid for). Refused after an approval."""
    if _get(store, approved_key(project_id, photo_sha)) is not None:
        raise ArtError('this hero was already approved: it cannot be rejected')
    if _get(store, rejected_key(project_id, photo_sha)) is None:
        store.put_bytes(rejected_key(project_id, photo_sha), json.dumps({'photo_sha256': photo_sha}).encode())
    return {'rejected': True, 'photo_sha256': photo_sha}


def is_rejected(store, *, project_id: str, photo_sha: str) -> bool:
    return _get(store, rejected_key(project_id, photo_sha)) is not None
