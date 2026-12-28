"""The saved game characters of one account: what is kept, and deleting one (the owner's screen, "my characters").

It reads and deletes in the two libraries that already exist (game_motion_library: Characters, the drawings, and Library, the motion clips), under
this account's own prefix of the one object store. There is no second store, index or registry: the list is what the store holds.

A character is one entry key of the character library (`c-<key>`), or a picture that only the motion library keeps (`p-<sha256>`). An id is looked
for under the caller's own prefix only, so another account's id is answered as an id that names nothing.

DELETE. The steps are in this order, and the first one that fails stops the rest, so that what is left still says what else there is to delete:
  1. the drawings (the character is not taken by a later build from here on);
  2. per motion clip: the clip, then the entries that name it (an entry without its clip is never used);
  3. the picture the motion library kept;
  4. the character's entries, the newest first. They are the record the next attempt is made from.
A clip or a picture that another saved character also names is left to that character. Games that were already built carry their own files
(game_free/builder writes art.files into the game's repository) and nothing here touches them.
"""
from __future__ import annotations

import hashlib
import json
import re

from .attachments import _delete_object
from .game_motion_library import Characters, Library, Untrusted
from .storage import ArtifactIntegrityError

_ID = re.compile(r'(c|p)-([0-9a-f]{64})')
_HEX = re.compile(r'[0-9a-f]{64}')
_ENTRY = re.compile(r'entries/([0-9a-f]{64})-(\d+)\.json')
_PICTURE = re.compile(r'pictures/([0-9a-f]{64})-(\d+)-([0-9a-f]{64})')
_KEPT = re.compile(r'characters/([0-9a-f]{64})\.png')
_MOTION = re.compile(r'picture/([0-9a-f]{64})/(.+)-[^-/]+-[0-9a-f]{16}\.json')
PICTURE_MIMES = ('image/png', 'image/jpeg', 'image/webp')


class CharacterNotFound(LookupError):
    """The one answer for an id that is not this account's, names nothing or is malformed."""


class PartlyDeleted(RuntimeError):
    """Something of the character is still in the store. Asking again continues."""

    def __init__(self, removed: int, cause: str) -> None:
        super().__init__(f'{removed} stored file(s) were removed, then: {cause}')
        self.removed, self.cause = removed, cause


class SavedCharacters:
    def __init__(self, store, *, account_id: str) -> None:
        self.store = store
        self.drawings = Characters(store, account_id=account_id)
        self.motions = Library(store, account_id=account_id)

    def _names(self, library, part: str) -> list:
        """[(name under the library's root, last modified)] of everything under root + part."""
        return [(key[len(library.root):], when) for key, when in self.store.list_objects(library.root + part)]

    def _json(self, library, name: str):
        """The entry as a dict, else None: missing, damaged or not an entry. A store that does not answer raises."""
        try:
            raw = library._get(name)
            value = None if raw is None else json.loads(raw)
        except (ArtifactIntegrityError, ValueError):
            return None
        return value if isinstance(value, dict) else None

    def _scan(self) -> dict:
        """{id: record} of everything kept for this account."""
        found: dict = {}

        def record(cid):
            return found.setdefault(cid, {'id': cid, 'entries': [], 'pictures': [], 'shas': set(), 'dates': [], 'motions': set(), 'name': None, 'kind': None})

        for name, when in self._names(self.drawings, 'entries/') + self._names(self.drawings, 'pictures/'):
            entry, picture = _ENTRY.fullmatch(name), _PICTURE.fullmatch(name)
            if not (entry or picture):
                continue
            key = (entry or picture).group(1)
            r = record('c-' + key)
            if when is not None:
                r['dates'].append(when)
            if entry:
                r['entries'].append((int(entry.group(2)), name))
            else:
                r['pictures'].append(name)
                r['shas'].add(picture.group(3))
        for r in found.values():
            r['entries'].sort(reverse=True)
            for _n, name in r['entries']:          # the newest readable one says who it is
                facts = self._json(self.drawings, name)
                if facts is None:
                    continue
                if _HEX.fullmatch(str(facts.get('sha256'))):
                    r['shas'].add(facts['sha256'])
                r['name'], r['kind'] = r['name'] or facts.get('role'), r['kind'] or facts.get('kind')
        kept = {m.group(1): when for name, when in self._names(self.motions, 'characters/') if (m := _KEPT.fullmatch(name))}
        motions: dict = {}
        for name, when in self._names(self.motions, 'picture/'):
            if m := _MOTION.fullmatch(name):
                motions.setdefault(m.group(1), []).append((m.group(2), name, when))
        drawn = set().union(*[r['shas'] for r in found.values()])
        for sha in sorted((set(kept) | set(motions)) - drawn):          # a picture only the motion library keeps
            r = record('p-' + sha)
            r['shas'].add(sha)
            if kept.get(sha) is not None:
                r['dates'].append(kept[sha])
            for _motion, name, when in motions.get(sha, []):
                if when is not None:
                    r['dates'].append(when)
                facts = self._json(self.motions, name)
                r['name'] = r['name'] or (facts or {}).get('role')
        for r in found.values():
            r['motions'] = {motion for sha in r['shas'] for motion, _name, _when in motions.get(sha, [])}
            r['kept'] = sorted(r['shas'] & set(kept))
        return found

    def _own(self, character_id: str, found: dict | None = None) -> dict:
        if not _ID.fullmatch(character_id or ''):
            raise CharacterNotFound('unknown character')
        r = (self._scan() if found is None else found).get(character_id)
        if r is None:
            raise CharacterNotFound('unknown character')
        return r

    def list(self) -> list:
        out = [{'id': r['id'], 'name': r['name'], 'kind': r['kind'], 'saved_at': min(r['dates']).isoformat() if r['dates'] else None,
                'motions': sorted(r['motions']), 'has_picture': bool(r['pictures'] or r['kept'])} for r in self._scan().values()]
        return sorted(out, key=lambda c: (c['saved_at'] or '', c['id']), reverse=True)

    def picture(self, character_id: str) -> tuple:
        """(bytes, mime) of the kept picture, checked against its sha256; CharacterNotFound when there is none to show."""
        from .media_store import MediaError, sniff
        r = self._own(character_id)
        data = None
        if r['pictures']:
            try:
                hit = self.drawings.saved(r['id'][2:])
                data = hit[1] if hit else None
            except Untrusted:
                pass
        for sha in r['kept'] if data is None else []:
            try:
                raw = self.motions._get(f'characters/{sha}.png')
            except ArtifactIntegrityError:
                continue
            if raw is not None and _sha(raw) == sha:
                data = raw
                break
        if data is None:
            raise CharacterNotFound('unknown character')
        try:
            mime = sniff(data)
        except MediaError:
            raise CharacterNotFound('unknown character') from None
        if mime not in PICTURE_MIMES:
            raise CharacterNotFound('unknown character')
        return data, mime

    def _steps(self, r: dict, found: dict) -> list:
        """The store keys to delete for this character, in the order they are deleted."""
        others = set().union(*[o['shas'] for cid, o in found.items() if cid != r['id']])
        shas = r['shas'] - others
        clips, mine, theirs = {}, [], set()
        entries = self._names(self.motions, 'name/') + self._names(self.motions, 'picture/')          # "name/" entries go before "picture/" ones
        for name, _when in entries:
            facts = self._json(self.motions, name)
            of = (facts or {}).get('character_sha256') or (name.split('/')[1] if name.startswith('picture/') else None)
            clip = str((facts or {}).get('sha256'))
            clip = clip if _HEX.fullmatch(clip) else None
            if of not in shas:
                theirs.add(clip)
            elif clip:
                clips.setdefault(clip, []).append(name)
            else:
                mine.append(name)
        steps = [self.drawings.root + name for name in sorted(r['pictures'])]
        for clip, names in sorted(clips.items()):
            steps += ([] if clip in theirs else [f'{self.motions.root}clips/{clip}.mp4']) + [self.motions.root + name for name in names]
        steps += [self.motions.root + name for name in mine]
        steps += [f'{self.motions.root}characters/{sha}.png' for sha in r['kept'] if sha in shas]
        steps += [self.drawings.root + name for _n, name in r['entries']]
        return steps

    def _held(self) -> set:
        return {key for library in (self.drawings, self.motions) for key, _when in self.store.list_objects(library.root)}

    def _remove(self, keys: list) -> int:
        """Deletes these keys in order and then looks again; PartlyDeleted at the first that stays."""
        held, removed = self._held(), 0
        for key in keys:
            if key not in held:
                continue
            try:
                _delete_object(self.store, key)
            except Exception as exc:        # noqa: BLE001 -- what was not removed is never shown as removed
                raise PartlyDeleted(removed, type(exc).__name__) from exc
            removed += 1
        left = self._held() & set(keys)
        if left:          # the store said yes and the file is still there
            raise PartlyDeleted(removed - len(left), f'{len(left)} file(s) are still stored')
        return removed

    def delete(self, character_id: str) -> dict:
        """Removes every stored file of this character; PartlyDeleted when something is left."""
        found = self._scan()
        r = self._own(character_id, found)
        steps = self._steps(r, found)          # read in full before anything is removed
        record = {self.drawings.root + name for _n, name in r['entries']}
        removed = self._remove([key for key in steps if key not in record])
        removed += self._remove([key for key in steps if key in record])          # only once the store shows that everything else is gone
        return {'id': character_id, 'deleted': True, 'removed': removed}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
