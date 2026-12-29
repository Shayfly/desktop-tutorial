"""The one reading of a picture the owner uploads to the conversation (the owner, 2026-12-17; docs/design/model_led_phase2_2026-12-17.md
section 9, P1 and P2).

He uploaded the cover of a game and wrote "build me something in the style of this game"; the model never received the picture (it is
stored as metadata only), so it asked what was in it. This module is the reading, and nothing else: ONE vision call per picture (by sha256),
into a bounded, GENERIC description (what is in it, the style, the colours, the layout), never a name of a character or a brand. It does not
touch the conversation: the reading enters the model's context in P3, after #790.

The rules, each one a check in the code and a test:
  1. owner only (pricing.owner_account), and `OMNI_IMAGE_READING` off by default; a value that is not `off` or `on` raises.
  2. the consent is registered BEFORE anything is sent (`register`), as game_studio_art.consent_text does for a photo (#765); a registration
     that fails stops the read.
  3. the picture is decoded, bounded (shot_fix.shrink) and re-encoded without its metadata (game_studio_art.strip_photo: EXIF, GPS, device)
     before it leaves; the sha256 of what was sent is recorded beside the sha256 of what was uploaded.
  4. the call is the existing reserved vision task `image_reading` (quote -> reserve -> worker), on the existing vision station: no new provider,
     no new money path. Its idempotency key is the picture's sha256 and the number of its released reservations: a retry of a settled reading is the
     same reservation (never a second payment), a retry of a released one (nothing sent, nothing charged) is a new attempt.
  5. the description is checked, not only asked for: one that names a protected work or character (rights_ip.RightsEngine, risk high) is
     a failure with the code `protected` and is not stored.
  6. a failure is a record with a named code (not_connected, cap, busy, unreadable, protected), never silence and never an empty description.
     `saw()` is True only for a record that holds a description: nothing else may say "I saw it"."""
from __future__ import annotations

import hashlib
import logging
import os

from . import shot_fix as SF

_LOG = logging.getLogger(__name__)

SCHEMA = '148ai.image_reading/1'
TASK = 'image_reading'                  # the model call's task (task_policy), quoted and reserved as this and nothing else
PURPOSE = 'image-read'                  # the budget scope's name (budget.PURPOSES): a reading is not a turn of the conversation
MODES = ('off', 'on')
CODES = ('not_connected', 'cap', 'busy', 'unreadable', 'protected')
MAX_TOKENS = 700
MAX_SUBJECT, MAX_STYLE, MAX_LAYOUT, MAX_COLOURS, MAX_COLOUR = 400, 300, 400, 8, 30
STATUSES = ('pending', 'read', 'failed')

SYSTEM = (
    'You describe one picture, in plain English, for a colleague who cannot see it. Say what is in it, the visual style, the main colours and '
    'how it is laid out. Be generic: describe, never identify. Do not name any character, person, game, film, brand, logo or franchise, even '
    'if you recognise it; say "a small plumber-like figure in a red cap", not who it is. Do not quote text that names a title or a brand. '
    'Answer with one JSON object and nothing else: {"subject": "what the picture shows", "style": "the visual style", '
    f'"colours": ["up to {MAX_COLOURS} main colours"], "layout": "how it is arranged"}}. If you cannot make out the picture, answer '
    '{"cannot_tell": "why"}.')
USER = 'Describe the attached picture as instructed. Output the JSON object only.'


class NotConnected:
    """The reader of a host where the reading is off, or has no reservation service or no cap: it says so, it never invents."""
    name = 'off'

    def read(self, **_):
        raise SF.ShotReadFailed('not_connected', 'OMNI_IMAGE_READING is off, or no reservation service or cap is configured on this host')


MAX_RELEASED = 5                        # a picture whose reservation was released (nothing sent) this many times is not tried again


class Reader(SF.ReservedShotReader):
    """The reserved reader of the screenshot fix, on this task and this budget scope. One difference: the request key is the picture's
    sha256 plus the number of its reservations that ended RELEASED. A settled or unknown reading keeps its key, so a retry is the same
    reservation and is never paid twice; a released one (the flag off on the worker, the queue down, a kill switch: nothing was sent
    and nothing was charged) gets the next key, so the picture is read on a later upload instead of being stuck released for good."""
    task, purpose = TASK, PURPOSE

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.sha = self.request_key

    def read(self, **kw):
        prefix = f'{self.task}:{self.account_id}:{self.project_id}:{self.sha}:'
        try:
            released = self.svc.released_with_prefix(prefix)
        except Exception as exc:                         # the database is not there: fail closed, nothing was reserved
            raise SF.ShotReadFailed('not_connected', f'{type(exc).__name__}: {str(exc)[:200]}') from exc
        if released >= MAX_RELEASED:
            raise SF.ShotReadFailed('busy', f'this picture was released {released} times without being read; not tried again')
        self.request_key = f'{self.sha}:{released}'
        return super().read(**kw)


def mode() -> str:
    """OMNI_IMAGE_READING: 'off' (the default) or 'on'. Any other value raises."""
    value = os.environ.get('OMNI_IMAGE_READING', 'off').strip().lower()
    if value not in MODES:
        raise ValueError(f'OMNI_IMAGE_READING must be one of {MODES}, not {value!r}')
    return value


def allowed(account_id) -> bool:
    """True only for the owner's account with the flag on. The flag is read first, so an unknown value raises for everyone."""
    from .pricing import owner_account
    return mode() == 'on' and owner_account(account_id)


def consent_text(account_id) -> str:
    """What is recorded as the consent for a reading: the owner's own account, this one picture, this one purpose. One source for the text."""
    return (f'the owner (account {account_id}) uploaded this picture to the conversation and asked the model to understand it; '
            'sent once to the vision provider with its metadata removed')


def reader_for(supervisor, *, account_id: str, project_id: str, sha256: str):
    """The reader for this host: off (the default) says so; on needs the reservation service, the queue and a per-project cap the owner
    sets (OMNI_IMAGE_READING_PROJECT_USD: no default, because it is spend). The request key is the picture's sha256."""
    if mode() == 'off':
        return NotConnected()
    svc, enqueue = getattr(supervisor, 'reservations', None), getattr(supervisor, 'enqueue', None)
    cap = os.environ.get('OMNI_IMAGE_READING_PROJECT_USD', '').strip()
    if svc is None or enqueue is None or not cap:
        return NotConnected()
    from decimal import Decimal, InvalidOperation
    from .intake import budget as B
    from .pricing import FOUNDER_SAFETY_BUILD_USD, owner_account
    try:
        caps = B.Caps(project_usd=Decimal(cap), daily_usd=Decimal(os.environ.get('OMNI_INTAKE_DAILY_BUDGET_USD', '5')), project_turns=None)
        if owner_account(account_id):     # the owner 2026-12-24: no project or daily limit on reading HIS pictures (one had already been refused because the
            #                               conversation's spend counts in the same project scope); only the runaway brake of his builds is left
            caps = B.Caps(project_usd=FOUNDER_SAFETY_BUILD_USD, daily_usd=FOUNDER_SAFETY_BUILD_USD, project_turns=None)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f'OMNI_IMAGE_READING_PROJECT_USD is not a positive amount: {cap!r}') from exc
    wait = os.environ.get('OMNI_IMAGE_READING_WAIT_SECONDS', '25').strip()
    try:
        wait_seconds = float(wait)
        if not 1 <= wait_seconds <= 120:
            raise ValueError
    except ValueError as exc:
        raise ValueError(f'OMNI_IMAGE_READING_WAIT_SECONDS is a number from 1 to 120, not {wait!r}') from exc
    return Reader(svc, enqueue, account_id=account_id, project_id=project_id, request_key=sha256, caps=caps, wait_seconds=wait_seconds)


_NAMES = None


def _names():
    """The whole-word pattern of the names rights_ip already keeps (real persons, brands and characters): one list, not a second one."""
    global _NAMES
    if _NAMES is None:
        import re
        from . import rights_ip as RI
        names = sorted(RI._PERSON_HINTS + RI._BRAND_CHARACTER_HINTS, key=len, reverse=True)
        _NAMES = re.compile(r'(?<![^\W\d_])(?:' + '|'.join(re.escape(n) for n in names) + r')(?![^\W\d_])', re.I)
    return _NAMES


def _text(value, limit: int) -> str:
    return ' '.join(str(value).split())[:limit] if isinstance(value, str) else ''


def description_of(raw) -> dict:
    """The model's answer as the bounded description, or a ShotReadFailed('unreadable'). Only the four known fields are kept; every one
    is clipped; a missing subject is a failure, not an empty reading."""
    if not isinstance(raw, dict):
        raise SF.ShotReadFailed('unreadable', f'the answer is a {type(raw).__name__}, not an object')
    if raw.get('cannot_tell'):
        raise SF.ShotReadFailed('unreadable', 'the model could not make out the picture: ' + _text(raw.get('cannot_tell'), 200))
    colours = raw.get('colours')
    out = {'subject': _text(raw.get('subject'), MAX_SUBJECT), 'style': _text(raw.get('style'), MAX_STYLE),
           'colours': [c for c in (_text(c, MAX_COLOUR) for c in (colours if isinstance(colours, list) else [])[:MAX_COLOURS]) if c],
           'layout': _text(raw.get('layout'), MAX_LAYOUT)}
    if not out['subject']:
        raise SF.ShotReadFailed('unreadable', 'the answer has no subject')
    # "generic, no names" is an instruction to the model; this is the check on its answer (S-2 of the review of d792ff7): a description that
    # contains a NAME on the platform's rights lists (rights_ip._PERSON_HINTS and _BRAND_CHARACTER_HINTS, whole words) is not stored.
    # Only the names: RightsEngine.detect also reads REQUEST patterns ("a logo of", "the face of"), which an ordinary description of a
    # picture contains and which would refuse it after the call was paid (review of 6aa259e)
    text = ' . '.join([out['subject'], out['style'], out['layout'], ', '.join(out['colours'])])
    named = sorted({m.group(0).lower() for m in _names().finditer(text)})
    if named:
        raise SF.ShotReadFailed('protected', 'the description names ' + ', '.join(named)[:120] + ', a name on the platform\'s rights list')
    return out


def saw(record) -> bool:
    """The only test of "the picture was seen": a record that was read and holds a description. A pending or failed record, a record of
    another schema, or no record at all is False."""
    return (isinstance(record, dict) and record.get('schema') == SCHEMA and record.get('status') == 'read'
            and isinstance(record.get('description'), dict) and bool(record['description'].get('subject')))


def _code(exc: SF.ShotReadFailed) -> str:
    if exc.code in CODES:
        return exc.code
    return {'daily': 'cap', 'late': 'busy'}.get(exc.code, 'unreadable')


def _failed(base: dict, code: str, detail: str, reader=None) -> dict:
    return {**base, 'status': 'failed', 'code': code, 'detail': SF.redact(detail)[:300],
            'reservation_id': getattr(reader, 'reservation_id', None)}


def prepare(data: bytes) -> tuple[bytes, str]:
    """What leaves the platform: the picture decoded, bounded to shot_fix.MAX_SIDE, and re-encoded as PNG without any metadata. Raises
    shot_fix.ShotError for a picture that cannot be decoded and game_studio_art.ArtError for one that cannot be re-encoded."""
    from .game_studio_art import strip_photo
    shrunk = SF.shrink(data)
    sent, _mime = strip_photo(shrunk.data, shrunk.mime)
    return sent, hashlib.sha256(sent).hexdigest()


def read_picture(*, data: bytes, account_id, project_id: str, reader, register) -> dict | None:
    """The reading of one picture: None when it is not allowed (not the owner, or the flag is off: nothing is recorded, nothing is sent),
    otherwise a record whose status is `read` (with the description) or `failed` (with a code). `register(record)` stores the consent
    record (status `pending`) BEFORE the picture is sent; if it raises, nothing is sent and the record is `failed` with `not_connected`."""
    if not allowed(account_id):
        return None
    sha = hashlib.sha256(data).hexdigest()
    base = {'schema': SCHEMA, 'sha256': sha, 'consent': consent_text(account_id), 'task': TASK}
    try:
        sent, sent_sha = prepare(data)
    except Exception as exc:                                    # the owner's file that cannot be decoded: nothing was sent
        return _failed(base, 'unreadable', f'{type(exc).__name__}: {exc}')
    base['sent_sha256'] = sent_sha
    try:
        register({**base, 'status': 'pending'})
    except Exception as exc:                                    # the consent is not on record: the picture does not leave
        return _failed(base, 'not_connected', f'consent not registered: {type(exc).__name__}')
    try:
        raw = reader.read(system=SYSTEM, user=USER, image=sent, max_tokens=MAX_TOKENS)
        description = description_of(raw)
    except SF.ShotReadFailed as exc:
        return _failed(base, _code(exc), exc.detail or exc.code, reader)
    except Exception as exc:                                    # whatever else: a failure with its type, never a silent skip
        _LOG.exception('IMAGE_READING_UNEXPECTED %s', type(exc).__name__)
        return _failed(base, 'unreadable', type(exc).__name__, reader)
    return {**base, 'status': 'read', 'description': description, 'reader': getattr(reader, 'name', '?'),
            'model': getattr(reader, 'model', None), 'reservation_id': getattr(reader, 'reservation_id', None),
            **{k: v for k, v in SF.measured(reader, 'measure_only').items() if k in ('cost_basis', 'cost_measured', 'provider_cost_usd', 'quoted_usd')}}


def read_attachment(repo, row: dict, data: bytes, *, account_id, project_id: str, supervisor) -> dict | None:
    """P2: the reading of an attachment the owner just uploaded, stored on it. None when not allowed (nothing recorded, nothing sent).
    A picture with the same digest already read in this project is not read again: its reading is copied and marked `reused`. The consent
    is stored on the attachment (pending) before the picture leaves, and the outcome replaces it in every case."""
    if not allowed(account_id):
        return None
    ids = {'project_id': project_id, 'account_id': str(account_id), 'attachment_id': row['id']}
    earlier = repo.reading_for_sha(project_id=project_id, account_id=str(account_id), sha256=row['sha256'])
    if earlier is not None and saw(earlier):
        record = {**earlier, 'reused': True}
        repo.set_reading(**ids, reading=record)
        return record
    reader = reader_for(supervisor, account_id=str(account_id), project_id=project_id, sha256=row['sha256'])
    record = read_picture(data=data, account_id=account_id, project_id=project_id, reader=reader,
                          register=lambda pending: repo.set_reading(**ids, reading=pending))
    try:
        repo.set_reading(**ids, reading=record)
    except Exception as exc:        # the outcome is returned and logged; the attachment stays pending, and a re-upload is the same reservation
        _LOG.error('IMAGE_READING_NOT_STORED attachment=%s %s', row['id'], type(exc).__name__)
    return record


class Asked:
    """The same reader with a fuller question (picture_understanding.Ask): one call answers what the picture shows AND what it is for, with the customer's words. The key of the
    reservation is the picture and the project, never the words: one payment for one picture, whatever was written beside it."""

    def __init__(self, reader, ask):
        self.reader, self.ask, self.raw = reader, ask, None
        reader.key_text = ask.key_text

    def __getattr__(self, name):                 # model, reservation_id, the measured cost: the reader's own
        return getattr(self.reader, name)

    def read(self, *, image, **_plain):
        self.raw = self.reader.read(system=self.ask.system, user=self.ask.user, image=image, max_tokens=self.ask.max_tokens)
        return self.ask.described(self.raw)

    def completed(self, record: dict) -> dict:
        """The record with what was understood. A part that is not usable is named and loses nothing of the description: the question of before stays."""
        if not saw(record):
            return record
        try:
            return {**record, 'understanding': self.ask.understood(self.raw)}
        except ValueError as exc:
            _LOG.warning('PICTURE_NOT_UNDERSTOOD sha256=%s %s', record.get('sha256'), str(exc)[:200])
            return {**record, 'understanding_failed': str(exc)[:200]}


def understand_attachment(repo, row: dict, data: bytes, *, account_id, project_id: str, supervisor, ask) -> dict | None:
    """`read_attachment` with the fuller question. A picture this project already read is not paid for again, also when that reading is from before the understanding (it then has
    none, and the old question is asked); the customer's correction is part of the stored reading, so it comes with it."""
    if not allowed(account_id):
        return None
    ids = {'project_id': project_id, 'account_id': str(account_id), 'attachment_id': row['id']}
    earlier = repo.reading_for_sha(project_id=project_id, account_id=str(account_id), sha256=row['sha256'])
    if earlier and saw(earlier):                      # one payment for one picture of a project
        record = {**earlier, 'reused': True}
    else:
        reader = Asked(reader_for(supervisor, account_id=str(account_id), project_id=project_id, sha256=row['sha256']), ask)
        record = read_picture(data=data, account_id=account_id, project_id=project_id, reader=reader,
                              register=lambda pending: repo.set_reading(**ids, reading=pending))
        record = reader.completed(record)
    try:
        repo.set_reading(**ids, reading=record)
    except Exception as exc:        # as in read_attachment: returned and logged; a re-upload is the same reservation
        _LOG.error('IMAGE_READING_NOT_STORED attachment=%s %s', row['id'], type(exc).__name__)
    return record
