"""The saved game characters of one account: what is kept, and deleting one (the owner's screen, "my characters").

It reads and deletes in the two libraries that already exist (game_motion_library: Characters, the drawings, and Library, the motion clips), under
this account's own prefix of the one object store. There is no second store, index or registry: the list is what the store holds.

A character is one entry key of the character library (`c-<key>`), or a picture that only the motion library keeps (`p-<sha256>`). An id is looked
for under the caller's own prefix only, so another account's id is answered as an id that names nothing.

DELETE. The steps are in this order, and the first one that fails stops the rest, so that what is left still says what else there is to delete:
  1. the drawings, before any entry is read in bulk: from here on the character is not taken by a later build, however the rest of the attempt ends;
  2. per motion clip: the clip, then the entries that name it (an entry without its clip is never used); damaged entries of the character;
  3. clips that no readable entry names (a save that stopped half way, or a damaged entry). Nothing can use such a clip and nothing says whose
     it was, so it is removed once it is older than ORPHAN_AGE; a younger one may belong to a save that is running, so it is left alone and the
     answer is "partly deleted";
  4. the picture the motion library kept;
  5. the character's entries, the newest first. They are the record the next attempt is made from.
A clip or a picture that another saved character also names is left to that character. Games that were already built carry their own files
(game_free/builder writes art.files into the game's repository) and nothing here touches them. The receipts a build keeps of the provider's
answers are not the libraries' and are not touched: a build that continues an earlier one reads them and can save the character again.

A picture is served from the one object named under the caller's own prefix, without reading the library. A deletion reads the motion entries
a few at a time in parallel (WORKERS), and the "name/" ones only where its own "picture/" entries or an unnamed clip call for them.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from concurrent.futures import ThreadPoolExecutor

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
WORKERS = 10          # store calls at a time: the connection pool of the S3 client by default
ORPHAN_AGE = dt.timedelta(minutes=15)          # a save writes its clip and then its entries within seconds (game_motion_library.Library.keep)


def _each(act, items) -> list:
    """act over items, a few at a time; the first error is raised."""
    items = list(items)
    if not items:
        return []
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        return list(pool.map(act, items))


def _name_slot(facts: dict, picture_entry: str) -> str | None:
    """The "name/" entry written beside this "picture/" entry (game_motion_library.Library._names)."""
    said = ' '.join(str(facts.get('description') or '').split()).casefold()
    if not said:
        return None
    of = hashlib.sha256((str(facts.get('role')) + chr(0) + said).encode()).hexdigest()
    return f'name/{of}/{picture_entry.rsplit("/", 1)[1]}'


class CharacterNotFound(LookupError):
    """The one answer for an id that is not this account's, names nothing or is malformed."""


class PartlyDeleted(RuntimeError):
    """Something of the character is still in the store. Asking again continues."""

    def __init__(self, removed: int, cause: str) -> None:
        super().__init__(f'{removed} stored file(s) were removed, then: {cause}')
        self.removed, self.cause = removed, cause


class _Unsure(RuntimeError):
    """What the store says does not add up at this moment: nothing more is removed."""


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

    def _absent(self, name: str) -> bool:
        """Whether the motion library says there is no such file (a damaged one is there)."""
        try:
            return self.motions._get(name) is None
        except ArtifactIntegrityError:
            return False

    def _record(self, cid: str) -> dict:
        return {'id': cid, 'entries': [], 'pictures': [], 'shas': set(), 'dates': [], 'motions': set(), 'name': None, 'kind': None}

    def _drawings(self) -> dict:
        """{id: record} of the character library, from its listing alone: the picture names carry the sha256 of the picture."""
        found: dict = {}
        for name, when in self._names(self.drawings, 'entries/') + self._names(self.drawings, 'pictures/'):
            entry, picture = _ENTRY.fullmatch(name), _PICTURE.fullmatch(name)
            if not (entry or picture):
                continue
            cid = 'c-' + (entry or picture).group(1)
            r = found.setdefault(cid, self._record(cid))
            if when is not None:
                r['dates'].append(when)
            if entry:
                r['entries'].append((int(entry.group(2)), name))
            else:
                r['pictures'].append(name)
                r['shas'].add(picture.group(3))
        for r in found.values():
            r['entries'].sort(reverse=True)
        return found

    def _read_entries(self, records: list) -> None:
        """Adds to each record what its entries say: the newest readable one says who it is."""
        wanted = [name for r in records for _n, name in r['entries']]
        read = dict(zip(wanted, _each(lambda name: self._json(self.drawings, name), wanted)))
        for r in records:
            for _n, name in r['entries']:
                facts = read[name]
                if facts is None:
                    continue
                if _HEX.fullmatch(str(facts.get('sha256'))):
                    r['shas'].add(facts['sha256'])
                r['name'], r['kind'] = r['name'] or facts.get('role'), r['kind'] or facts.get('kind')

    def _scan(self) -> dict:
        """{id: record} of everything kept for this account."""
        found = self._drawings()
        self._read_entries(list(found.values()))
        kept = {m.group(1): when for name, when in self._names(self.motions, 'characters/') if (m := _KEPT.fullmatch(name))}
        motions: dict = {}
        for name, when in self._names(self.motions, 'picture/'):
            if m := _MOTION.fullmatch(name):
                motions.setdefault(m.group(1), []).append((m.group(2), name, when))
        drawn = set().union(*[r['shas'] for r in found.values()])
        for sha in sorted((set(kept) | set(motions)) - drawn):          # a picture only the motion library keeps
            r = found.setdefault('p-' + sha, self._record('p-' + sha))
            r['shas'].add(sha)
            if kept.get(sha) is not None:
                r['dates'].append(kept[sha])
            for _motion, name, when in motions.get(sha, []):
                if when is not None:
                    r['dates'].append(when)
                if not r['name']:
                    r['name'] = (self._json(self.motions, name) or {}).get('role')
        for r in found.values():
            r['motions'] = {motion for sha in r['shas'] for motion, _name, _when in motions.get(sha, [])}
            r['kept'] = sorted(r['shas'] & set(kept))
        return found

    def list(self) -> list:
        out = [{'id': r['id'], 'name': r['name'], 'kind': r['kind'], 'saved_at': min(r['dates']).isoformat() if r['dates'] else None,
                'motions': sorted(r['motions']), 'has_picture': bool(r['pictures'] or r['kept'])} for r in self._scan().values()]
        return sorted(out, key=lambda c: (c['saved_at'] or '', c['id']), reverse=True)

    def _kept_picture(self, sha: str) -> bytes | None:
        """The motion library's picture of this sha256, when its bytes are the ones kept."""
        try:
            data = self.motions._get(f'characters/{sha}.png')
        except ArtifactIntegrityError:
            return None
        return data if data is not None and hashlib.sha256(data).hexdigest() == sha else None

    def _character_picture(self, key: str) -> bytes | None:
        try:
            hit = self.drawings.saved(key)          # the entry, then the one picture it names, checked against its sha256
        except Untrusted:
            hit = None
        if hit:
            return hit[1]
        # no drawing to trust (damaged, or removed by a deletion that did not finish): the motion library may still hold the same picture
        record = self._record('c-' + key)
        record['entries'] = [(n, f'entries/{key}-{n}.json') for n in range(Characters.GENERATIONS)]
        self._read_entries([record])
        record['shas'] |= {m.group(3) for name, _when in self._names(self.drawings, f'pictures/{key}-') if (m := _PICTURE.fullmatch(name))}
        return next((data for sha in sorted(record['shas']) if (data := self._kept_picture(sha)) is not None), None)

    def picture(self, character_id: str) -> tuple:
        """(bytes, mime) of the kept picture, checked against its sha256; CharacterNotFound when there is none to show."""
        from .media_store import MediaError, sniff
        asked = _ID.fullmatch(character_id or '')
        if not asked:
            raise CharacterNotFound('unknown character')
        kind, key = asked.groups()
        data = self._character_picture(key) if kind == 'c' else self._kept_picture(key)
        if data is None:
            raise CharacterNotFound('unknown character')
        try:
            mime = sniff(data)
        except MediaError:
            raise CharacterNotFound('unknown character') from None
        if mime not in PICTURE_MIMES:
            raise CharacterNotFound('unknown character')
        return data, mime

    def _motion_steps(self, mine: set, listed: dict) -> tuple:
        """(keys to delete in order, clips no entry names, whether a clip was left because a save may be running). `listed` is the motion library's listing.
        An entry that is listed and then answers "absent" is not a damaged one: unless it is really gone, nothing can be decided from it (_Unsure)."""
        root = self.motions.root

        def read(names):
            facts = dict(zip(names, _each(lambda name: self._json(self.motions, name), names)))
            absent = [name for name in names if facts[name] is None and self._absent(name)]
            if absent and set(absent) & {name for part in ('picture/', 'name/') for name, _when in self._names(self.motions, part)}:
                raise _Unsure('an entry that is listed did not answer')
            return {name: value for name, value in facts.items() if name not in absent}          # gone since the listing: another deletion removed it

        pictures = read([name for name in listed if name.startswith('picture/')])
        clips: dict = {}          # clip sha256 -> this character's entries that name it
        damaged, theirs, named, slots = [], set(), set(), set()

        def account(name, facts, of):
            clip = str(facts.get('sha256'))
            if not _HEX.fullmatch(clip):
                if of in mine:
                    damaged.append(name)
                return
            named.add(clip)
            if of in mine:
                clips.setdefault(clip, []).append(name)
            else:
                theirs.add(clip)

        unreadable = False          # one of this character's own entries says nothing
        for name, facts in pictures.items():
            of = name.split('/')[1]
            if facts is None:
                if of in mine:
                    damaged.append(name)
                    unreadable = True
                continue
            account(name, facts, of)
            if of in mine and (slot := _name_slot(facts, name)):
                slots.add(slot)
        stored_clips = {name[len('clips/'):-len('.mp4')] for name in listed if name.startswith('clips/') and name.endswith('.mp4')}
        all_names = unreadable or bool(stored_clips - named)
        names = read([name for name in listed if name.startswith('name/') and (all_names or name in slots)])
        for name, facts in names.items():
            if facts is None:
                damaged.append(name)          # a build that reads it fails on it, whoever's it was
            else:
                account(name, facts, facts.get('character_sha256'))
        now = dt.datetime.now(dt.timezone.utc)
        orphans, running = [], False
        for clip in sorted(stored_clips - named):
            when = listed[f'clips/{clip}.mp4']
            if when is not None and now - when < ORPHAN_AGE:
                running = True
            else:
                orphans.append(f'{root}clips/{clip}.mp4')
        steps = []
        for clip, entries in sorted(clips.items()):
            stored = clip in stored_clips and clip not in theirs
            steps += ([f'{root}clips/{clip}.mp4'] if stored else []) + [root + name for name in sorted(entries)]          # "name/" first
        return steps + [root + name for name in sorted(damaged)], orphans, running

    def _held(self) -> set:
        return {key for library in (self.drawings, self.motions) for key, _when in self.store.list_objects(library.root)}

    def _remove(self, keys: list) -> int:
        """Deletes these keys in order and then looks again; PartlyDeleted at the first that stays."""
        removed = 0
        if not keys:
            return 0
        for key in keys:          # every key comes from a listing of this attempt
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
        asked = _ID.fullmatch(character_id or '')
        if not asked:
            raise CharacterNotFound('unknown character')
        kind, key = asked.groups()
        found = self._drawings()
        r = found.pop(character_id, None) or self._record(character_id)
        # its own entries, and those of a character whose picture is not listed: the other listed pictures say their sha256 in their names
        self._read_entries([r] + [other for other in found.values() if not other['pictures']])
        others = set().union(*[other['shas'] for other in found.values()])
        listed = dict(self._names(self.motions, ''))
        if kind == 'p':
            stored = f'characters/{key}.png' in listed or any(name.startswith(f'picture/{key}/') for name in listed)
            if key in others or not stored:
                raise CharacterNotFound('unknown character')
            r['shas'] = {key}
        elif not (r['entries'] or r['pictures']):
            raise CharacterNotFound('unknown character')
        mine = r['shas'] - others
        pictures = [self.drawings.root + name for name in sorted(r['pictures'])]
        record = [self.drawings.root + name for _n, name in r['entries']]
        kept = [f'{self.motions.root}characters/{sha}.png' for sha in sorted(mine) if f'characters/{sha}.png' in listed]
        if kind == 'p':
            record, kept = kept, []          # the kept picture is all that says this character is there
        elif not record:
            record, pictures = pictures, []
        removed = self._remove(pictures)
        try:
            steps, orphans, running = self._motion_steps(mine, listed)          # read in full before any motion is removed
        except _Unsure as exc:
            raise PartlyDeleted(removed, str(exc)) from None
        removed += self._remove(steps)
        if orphans and any(name.startswith(('picture/', 'name/')) and name not in listed for name, _when in self._names(self.motions, '')):
            orphans, running = [], True          # an entry was written since: it may name one of these clips (an old half save that is saved again keeps its old date)
        removed += self._remove(orphans + kept)
        if running:
            raise PartlyDeleted(removed, 'a clip that no entry names yet is new: a save may be running')
        removed += self._remove(record)          # only once the store shows that everything else is gone
        return {'id': character_id, 'deleted': True, 'removed': removed}
