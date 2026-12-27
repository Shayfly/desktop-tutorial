"""The motion clips that were paid for, kept so nothing is bought twice (the owner 2026-12-27: "תבנה ספריית תנועות שנשמרות, שלא נשלם פעמיים").

It lives in the object store the build already uses (R2 in production), under the OWNER's own account prefix: it is his alone,
and only a build with video on (game_video.video_enabled: the owner's account) opens it. A clip is kept, with the character picture
it was made from, once it was cut into a motion that passed the checks; a refused clip is not kept. A clip of either provider counts.

A clip is found by the EXACT bytes of the character picture, the motion, the words that motion was asked with and the size (the resolution asked). OMNI_GAME_MOTION_LIBRARY_MATCH=name
also takes a clip of a character of the same role and the same description when the picture differs: the owner has not confirmed that
rule, so the default is `picture`. A library that cannot be read raises: a build never buys what it may already hold.
"""
from __future__ import annotations

import hashlib
import json
import os

from .media_store import _absent
from .artifact_keys import media_key_prefix

MATCH_ENV = 'OMNI_GAME_MOTION_LIBRARY_MATCH'
MATCHES = ('picture', 'name')


def match_mode(env=None) -> str:
    raw = ((os.environ if env is None else env).get(MATCH_ENV) or 'picture').strip().lower()
    if raw not in MATCHES:
        raise ValueError(f'{MATCH_ENV} must be one of {list(MATCHES)}, not {raw!r}')
    return raw


class Library:
    def __init__(self, store, *, match: str = 'picture') -> None:
        from .pricing import OWNER_ACCOUNT_ID
        self.store, self.match = store, match
        self.root = media_key_prefix(OWNER_ACCOUNT_ID) + 'motion-library/v1/'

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
                raise RuntimeError(f'the motion library names a clip that is missing or damaged ({entry["sha256"][:12]})')
            return {**entry, 'matched_by': how}, data
        return None

    def keep(self, picture: bytes, role: str, description: str, motion: str, size: str, words: str, data: bytes, facts: dict) -> None:
        sha, drawn = hashlib.sha256(data).hexdigest(), hashlib.sha256(picture).hexdigest()
        self._put(f'clips/{sha}.mp4', data)
        self._put(f'characters/{drawn}.png', picture)
        entry = json.dumps({**facts, 'sha256': sha, 'character_sha256': drawn, 'role': role, 'description': str(description or '')[:2000], 'motion': motion, 'size': size, 'words': words[:2000]}).encode()
        for _how, name in self._names(picture, role, description, motion, size, words):          # both entries, so the switch finds what was kept before it was turned on
            self._put(name, entry)
