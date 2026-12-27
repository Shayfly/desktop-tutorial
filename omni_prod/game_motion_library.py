"""The motion clips that were paid for, kept so nothing is bought twice (the owner 2026-12-27: "תבנה ספריית תנועות שנשמרות, שלא נשלם פעמיים").

It lives in the object store the build already uses (R2 in production), under the prefix of the BUILD's own account, and only a build with
video on (game_video.video_enabled: today the owner's account) opens it. A clip is kept, with the character picture it was made from, once
it was cut into a motion that passed the checks; a refused clip is not kept. Nothing made from a photo is kept or looked up
(game_motion.draw_videos). There is no public library of platform characters: that is not built.
A clip is reused only at the same size, and the two providers ask different sizes, so a change of video provider buys again.

A clip is found by the EXACT bytes of the character picture, the motion, the words that motion was asked with and the size (the resolution asked). OMNI_GAME_MOTION_LIBRARY_MATCH=name
also takes a clip of a character of the same role and the same description when the picture differs: the owner has not confirmed that
rule, so the default is `picture`. A library that cannot be read raises: a build never buys what it may already hold.
"""
from __future__ import annotations

import hashlib
import json
import os
import unicodedata

from .media_store import _absent
from .storage import ArtifactIntegrityError
from .artifact_keys import media_key_prefix

MATCH_ENV = 'OMNI_GAME_MOTION_LIBRARY_MATCH'
MATCHES = ('picture', 'name')


def match_mode(env=None) -> str:
    raw = ((os.environ if env is None else env).get(MATCH_ENV) or 'picture').strip().lower()
    if raw not in MATCHES:
        raise ValueError(f'{MATCH_ENV} must be one of {list(MATCHES)}, not {raw!r}')
    return raw


class Library:
    def __init__(self, store, *, account_id: str, match: str = 'picture') -> None:
        self.store, self.match = store, match
        self.root = media_key_prefix(account_id) + 'motion-library/v1/'          # raises on an unsafe account id

    def _get(self, name):
        try:
            return self.store.get_bytes(self.root + name)
        except Exception as exc:        # noqa: BLE001 -- only "absent" is an answer; a storage failure is raised
            if isinstance(exc, (KeyError, FileNotFoundError)) or _absent(exc):
                return None
            raise

    def _put(self, name, data) -> None:
        if self._get(name) is None:      # the first clip kept under a key stays
            self.store.put_bytes(self.root + name, data)

    def _names(self, picture: bytes, role: str, description: str, motion: str, size: str, words: str) -> list:
        """[(how it matched, entry name)]: the picture's own entry first, then the one of the character's role and description."""
        said = ' '.join(str(description or '').split()).casefold()
        tail = f'{motion}-{size}-{hashlib.sha256(" ".join(words.split()).casefold().encode()).hexdigest()[:16]}.json'
        names = [('picture', f'picture/{hashlib.sha256(picture).hexdigest()}/{tail}')]
        if said:
            names.append(('name', f'name/{hashlib.sha256((role + chr(0) + said).encode()).hexdigest()}/{tail}'))
        return names

    def find(self, picture: bytes, role: str, description: str, motion: str, size: str, words: str):
        """(entry, the clip's bytes) or None."""
        for how, name in self._names(picture, role, description, motion, size, words)[:2 if self.match == 'name' else 1]:
            raw = self._get(name)
            if raw is None:
                continue
            entry = json.loads(raw)
            data = self._get(f'clips/{entry["sha256"]}.mp4')
            if data is None or hashlib.sha256(data).hexdigest() != entry['sha256']:
                raise Untrusted(f'the motion library names a clip that is missing or damaged ({entry["sha256"][:12]})')
            return {**entry, 'matched_by': how}, data
        return None

    def keep(self, picture: bytes, role: str, description: str, motion: str, size: str, words: str, data: bytes, facts: dict) -> None:
        sha, drawn = hashlib.sha256(data).hexdigest(), hashlib.sha256(picture).hexdigest()
        self._put(f'clips/{sha}.mp4', data)
        self._put(f'characters/{drawn}.png', picture)
        entry = json.dumps({**facts, 'sha256': sha, 'character_sha256': drawn, 'role': role, 'description': str(description or '')[:2000], 'motion': motion, 'size': size, 'words': words[:2000]}).encode()
        for _how, name in self._names(picture, role, description, motion, size, words):          # both entries, so the switch finds what was kept before it was turned on
            self._put(name, entry)


class Untrusted(RuntimeError):
    """The kept entry or its picture is missing, unreadable as an entry or not the bytes that were kept: it is followed by a new one."""


class Characters(Library):
    """The drawn characters, kept so a later build of the same character is not drawn and paid again, and so the clips bought for it still match (the
    picture bytes are the same). The owner 2026-12-27: "שמירת ציור הדמות, תעשה". Same store, same account prefix and gate as the motion library.

    The SAME character: the same kind, the same name and description (case and spacing aside), the same art style, and, when a picture was sent with
    the request (the hero's drawing as a reference), the same bytes of it. Anything else differs and is drawn anew. A picture that is missing or damaged is not taken: it is drawn again and said. A drawing made from a photo is never kept (the consent does not cover it)."""

    def __init__(self, store, *, account_id: str) -> None:
        super().__init__(store, account_id=account_id)
        self.root = self.root.replace('motion-library/', 'character-library/')

    @staticmethod
    def key(*, kind: str, name: str, description: str, style: str | None, reference: bytes | None = None) -> str:
        said = [' '.join(unicodedata.normalize('NFKC', str(x or '')).split()).casefold() for x in (kind, name, description, style)]
        pictures = [hashlib.sha256(reference).hexdigest() if reference is not None else None]
        return hashlib.sha256(json.dumps(said + pictures).encode()).hexdigest()

    GENERATIONS = 5          # the store never overwrites: a picture that cannot be trusted is followed by the next entry of its character, this many at most

    def _entry(self, key: str):
        """(the number of entries kept under `key`, the newest one's bytes or None)."""
        newest = None
        for n in range(self.GENERATIONS):
            try:
                raw = self._get(f'entries/{key}-{n}.json')
            except ArtifactIntegrityError:
                raw = b''          # it is there and damaged (the real store checks its sha256): saved() says Untrusted, and a new one follows it
            if raw is None:
                return n, newest
            newest = raw
        return self.GENERATIONS, newest

    def saved(self, key: str):
        """(entry, the picture's bytes), None when no such character is kept, or Untrusted when the newest one kept cannot be trusted; a storage that cannot be read raises its own error."""
        raw = self._entry(key)[1]
        if raw is None:
            return None
        try:
            entry = json.loads(raw)
            sha, mime, name = entry['sha256'], entry['mime'], entry['picture']
        except (ValueError, KeyError, TypeError) as exc:
            raise Untrusted(f'the saved character entry is damaged ({type(exc).__name__})') from None
        try:
            data = self._get(name)
        except ArtifactIntegrityError:
            raise Untrusted(f'the saved character picture is damaged ({str(sha)[:12]})') from None
        if data is None or hashlib.sha256(data).hexdigest() != sha:
            raise Untrusted(f'the saved character picture is {"missing" if data is None else "damaged"} ({str(sha)[:12]})')
        return {**entry, 'mime': mime}, data

    def save(self, key: str, data: bytes, facts: dict, *, again: bool = False) -> None:
        """Keeps the picture under `key`. The first one kept stays; `again` adds one after an entry that could not be trusted."""
        n, newest = self._entry(key)
        if newest is not None and not again:
            return
        if n >= self.GENERATIONS:
            raise RuntimeError(f'{self.GENERATIONS} entries of this character are already kept and none can be trusted')
        sha = hashlib.sha256(data).hexdigest()
        name = f'pictures/{key}-{n}-{sha}'
        self._put(name, data)
        self._put(f'entries/{key}-{n}.json', json.dumps({**facts, 'sha256': sha, 'picture': name}).encode())
