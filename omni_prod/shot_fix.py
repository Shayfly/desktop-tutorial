"""The customer sees their build in the conversation, takes a screenshot of it, and the model fixes the exact component
(warehouse 124, the owner 2026-11-21; released 2026-11-27, inbox/004).

What the customer does: opens the build card in the conversation (a phone / desktop switch, the build id on it), takes a
screenshot with their own device, and uploads it to the same conversation. What this module does with it, in order -- and
each step writes ONE evidence line (STAGES), kept even when the fix fails:

  receipt     the image is checked by its own bytes (attachments.validate_image) and the window width is recorded
  reduction   the long side is brought down to MAX_SIDE (1,400 px); the original AND the reduced copy are stored
  model_call  a vision model gets the reduced image, the window width, the build id and the build's own sources, with ONE
              instruction: the picture is a POINTER to what is wrong, never a brief
  edit        its answer is an exact edit block {path, old, new} on files of THIS build, applied exactly once, all or none
              (repair_edits.resolve_edits, #462); an answer that brings whole files, or an `old` that is most of a file, is
              refused, and the files nobody touched are byte-identical
  result      what the customer reads, with the next action

The edit is NOT applied here. The customer approves it once, and it goes through the existing modification pipeline, whose
candidate is these exact edits (modification_engine: the same sandbox, quality, security and rights gates as any change).
A route that patched a stored version without the gates is the known fake path (omni_prod/investor_app legacy_paths_guard).

The owner's rules, each held in code and by a mutation (tests/negative_controls/shot_fix_124.json):
  1. the image is a pointer, never a brief: no rebuilding from it (answer_edits);
  2. the window width is stored with the image and given to the model (the record and the user message);
  3. an image round is not a turn: its model call is reserved under its own budget scope (budget.PURPOSES 'shot-fix'), so the
     conversation's turn counter and its cost cap never move;
  4. the image is kept as evidence of the build, whether or not the fix worked (the record is written in every outcome);
  5. the image is reduced before the model reads it (shrink);
  6. the model is a focused candidate of its own (task 'screenshot_fix', vision models only), never the conversation agent's;
  7. no screen of its own and no frame that takes the conversation over: the card is the one of the direction sketch.
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
import time
from dataclasses import dataclass, replace

from . import attachments as A
from . import customer_words as CW
from . import repair_edits as RE
from .secret_redaction import redact

_LOG = logging.getLogger(__name__)

SCHEMA = '148ai.shot_fix/1'
TASK = 'screenshot_fix'                 # the model call's task (task_policy), quoted and reserved as this and nothing else
PURPOSE = 'shot-fix'                    # the budget scope's name (budget.PURPOSES): an image round is not a turn
MAX_SIDE = 1400                         # warehouse 124 rule 5: the long side the model reads
MAX_PIXELS = 16_000_000                 # refused from the header, before any decoding (see shrink): 16 megapixels
WIDTH_MIN, WIDTH_MAX = 240, 3840        # the window width of a screenshot, in CSS pixels
STAGES = ('receipt', 'reduction', 'model_call', 'edit', 'result')
LANGS = ('he', 'ar', 'en')
MAX_EDITS, MAX_OLD, MAX_NEW = 6, 1500, 3000
MAX_SHARE = 0.6                         # an `old` that is this much of a file of 1,000 characters or more is a rebuild
MAX_SOURCE_CHARS = 40_000               # the build's sources the model is shown (bounded, the quote counts them)
MAX_NOTE, MAX_FIELD = 500, 200
MARK = '[shot-fix edits v1]'            # the OLD inline form (edits typed into the followup): refused everywhere, never applied
REF_MARK = '[shot-fix ref v1]'          # first line of the followup of a modification that applies a stored fix, BY REFERENCE:
                                        # `<project id>:<fingerprint>`; the edits live only in the server's own record of the round
_MARK_ANYWHERE = re.compile(r'\[\s*shot[\s_-]*fix', re.IGNORECASE)
_REF = re.compile(r'([A-Za-z0-9_-]{1,160}):([0-9a-f]{64})')
REBUILD_KEYS = ('files', 'repository', 'page', 'html', 'rebuild', 'site', 'project')
SOURCE_EXT = ('.html', '.htm', '.css', '.js', '.mjs', '.jsx', '.tsx', '.ts', '.vue', '.svelte')
MODES = ('off', 'on')
# The owner, 2026-11-29 (warehouse 124): "for now only measurement". An image round is not charged to the customer: the reservation
# stays as the company's cost guard, the customer is billed 0 and the provider's actual cost is recorded on the round's evidence.
# The only value there is today; a price is a later decision, and any other value of the flag raises.
BILLING_MODES = ('measure_only',)
# N7 (review of 51591f5): the model edits the page's own front-end files only. Build-time and server code that happens to end in
# .js / .ts is not one: a directory of that kind, a *.config.* file or a dotfile is never shown to the model, so it can never be edited.
NOT_FRONT_END = ('node_modules', 'vendor', '.omni', 'dist', 'api', 'server', 'scripts', 'functions', 'netlify', 'lib-server', 'bin')


class ShotError(ValueError):
    """The request is refused before anything is stored. `code` is machine-readable; `status` the HTTP status."""

    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code, self.status = code, status


class ShotReadFailed(Exception):
    """The model's reading did not produce an answer. `code` is one of FAILURES; `detail` is for the log and the evidence."""

    def __init__(self, code: str, detail: str = ''):
        super().__init__(f'{code}: {detail}')
        self.code, self.detail = code, detail


FAILURES = ('not_connected', 'busy', 'cap', 'daily', 'late', 'unreadable', 'cannot_tell', 'rebuild_refused', 'invalid_answer',
            'no_edit', 'edit_not_applicable', 'version_unavailable')


def mode() -> str:
    """OMNI_SHOT_FIX: 'off' (the default: the screenshot is kept and the customer is told) or 'on'. Any other value raises."""
    value = os.environ.get('OMNI_SHOT_FIX', 'off').strip().lower()
    if value not in MODES:
        raise ValueError(f'OMNI_SHOT_FIX must be one of {MODES}, not {value!r}')
    return value


def billing() -> str:
    """OMNI_SHOT_FIX_BILLING: 'measure_only' (the owner's decision of 2026-11-29, so also the value when it is unset). Any other
    value raises: there is no mode that charges a customer for an image round."""
    value = os.environ.get('OMNI_SHOT_FIX_BILLING', 'measure_only').strip().lower()
    if value not in BILLING_MODES:
        raise ValueError(f'OMNI_SHOT_FIX_BILLING must be one of {BILLING_MODES}, not {value!r}')
    return value


def measured(reader, mode: str) -> dict:
    """The billing fields of a round's model_call line: what the customer was charged (0, in measure_only) and what the provider
    cost, from the settled reservation. `cost_measured` is True only for a cost the provider reported (CONFIRMED, or CONFIRMED_ZERO);
    an ESTIMATED amount is still written, as `provider_cost_usd`, with `cost_measured` False and its basis in `cost_basis`. A cost
    that is unknown is None, never 0."""
    if mode != 'measure_only':
        raise ValueError(f'no billing mode {mode!r}; the modes are {BILLING_MODES}')
    from .intake import budget as B
    actual, quoted = getattr(reader, 'actual_usd', None), getattr(reader, 'quoted_usd', None)
    basis = getattr(reader, 'cost_state', None)
    return {'billing': mode, 'customer_charged_usd': '0', 'cost_basis': basis,
            'cost_measured': actual is not None and basis in (B.CONFIRMED, B.CONFIRMED_ZERO),
            'provider_cost_usd': None if actual is None else str(actual), 'quoted_usd': None if quoted is None else str(quoted)}


def apply_credits(credits: int, mode: str) -> int:
    """The plan credits an APPLY of a stored screenshot fix is admitted with. The owner, 2026-11-29: in measure mode the whole
    screenshot-fix flow is free to the customer, the "apply fix" click included; only what it costs us is measured. So 0, whatever
    the modification price is (`credits`, kept as the argument so a later priced mode has one place to change). Every other
    modification never calls this and keeps its price. An unknown mode raises."""
    if mode != 'measure_only':
        raise ValueError(f'no billing mode {mode!r}; the modes are {BILLING_MODES}')
    return 0


def apply_measured(mode: str, credits_reserved: int = 0) -> dict:
    """The CUSTOMER-side billing fields of an APPLIED fix's evidence: what the customer was charged. What the apply build cost the
    provider is NOT written here: the change's `measurement` block (worker_tasks.change_measurement, written on every change by the
    same worker) is the one record of cost, with `provider_cost_usd`, `cost_basis` ('measured' or 'estimated') and its detail. A
    second copy of those names at the top level of the same evidence had a different meaning (the authorized spend ledger, marked
    measured whatever the gaps), so there is none (merge of #591 into main 42ed306, 2026-11-29). What the customer was charged is
    the reservation's own `credits_reserved`, never a literal: 0 credits is `customer_charged_usd` '0' and billing `measure_only`;
    a reservation that holds credits (one made before the apply became free) is charged, so its billing word is 'settled', its
    `customer_charged_usd` is None (the credits have no dollar value here) and the credits are named."""
    if mode != 'measure_only':
        raise ValueError(f'no billing mode {mode!r}; the modes are {BILLING_MODES}')
    if isinstance(credits_reserved, bool) or not isinstance(credits_reserved, int) or credits_reserved < 0:
        raise ValueError(f'credits_reserved must be a whole number of credits, not {credits_reserved!r}')
    free = credits_reserved == 0
    return {'billing': mode if free else 'settled', 'customer_charged_credits': credits_reserved,
            'customer_charged_usd': '0' if free else None}


# ------------------------------------------------------------------------------------------- the image

@dataclass(frozen=True)
class Shrunk:
    data: bytes
    mime: str
    width: int
    height: int
    original_width: int
    original_height: int
    scaled: bool
    sha256: str
    original_sha256: str


def check_width(value) -> int:
    """The window width the screenshot was taken at: a whole number of CSS pixels, never a guess."""
    if isinstance(value, bool) or not isinstance(value, int) or not WIDTH_MIN <= value <= WIDTH_MAX:
        raise ShotError('bad_width', f'the window width must be a whole number from {WIDTH_MIN} to {WIDTH_MAX}')
    return value


def shrink(data: bytes) -> Shrunk:
    """The image with its long side at most MAX_SIDE, same format, same aspect, never enlarged; an image already that small is
    returned as it is (the reduction line says so). EVERY image is decoded once here, before anything is stored or paid for (N1
    of the review of 51591f5: a truncated file under MAX_SIDE was never decoded, was read by the model and paid for)."""
    from PIL import Image
    mime, w, h = A.validate_image(data)                     # the header only: no pixel is decoded yet
    if w * h > MAX_PIXELS:
        # S1 (review of ebd09fd): an 8000x8000 PNG of 264 KB decoded to 294 MB and 1.8 s on the API host. The bound is on the
        # pixel count and is checked from the header, before Pillow decodes anything. 16 MP is above every screenshot a person
        # takes: a phone is 1290x2796 (3.6 MP), a 4K window 3840x2160 (8.3 MP), a 5K display 5120x2880 (14.7 MP).
        raise ShotError('image_too_large', f'the image is {w}x{h} ({w * h:,} pixels); the most read is {MAX_PIXELS:,}', 413)
    original_sha = hashlib.sha256(data).hexdigest()
    try:
        with Image.open(io.BytesIO(data)) as img:
            if img.size != (w, h):
                # N4: the first SOF header validate_image read is not the picture Pillow decodes (a JPEG can carry two); the
                # size Pillow reports is the one that is bounded, and a file whose two sizes differ is not a screenshot
                if img.size[0] * img.size[1] > MAX_PIXELS:
                    raise ShotError('image_too_large', f'the decoded image is {img.size[0]}x{img.size[1]}', 413)
                raise ShotError('image_unreadable', 'the header and the decoder disagree on the size of the image', 422)
            small = None
            if max(w, h) > MAX_SIDE:
                scale = MAX_SIDE / max(w, h)
                size = (max(1, min(MAX_SIDE, round(w * scale))), max(1, min(MAX_SIDE, round(h * scale))))
                if mime == 'image/jpeg':
                    img.draft('RGB', size)              # the JPEG decoder itself scales by 1/2, 1/4, 1/8: less work and memory
                img.load()
                small = img.resize(size, Image.LANCZOS)
            else:
                img.load()                              # verified by decoding: a truncated file stops here
    except ShotError:
        raise
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        # I3: a truncated or damaged file passes the header check and fails at the first pixel (OSError); that is the
        # customer's file, said in words, never a 500
        raise ShotError('image_unreadable', f'the image cannot be decoded: {type(exc).__name__}', 422) from exc
    if small is None:
        return Shrunk(data, mime, w, h, w, h, False, original_sha, original_sha)
    out = io.BytesIO()
    if mime == 'image/png':
        small.save(out, 'PNG', optimize=True)
    elif mime == 'image/webp':
        small.save(out, 'WEBP', quality=85)
    else:
        small.convert('RGB').save(out, 'JPEG', quality=85)
    blob = out.getvalue()
    mime2, w2, h2 = A.validate_image(blob)
    if max(w2, h2) > MAX_SIDE or mime2 != mime:
        raise ShotError('reduction_failed', 'the reduced image is not what was asked for', 500)
    return Shrunk(blob, mime2, w2, h2, w, h, True, hashlib.sha256(blob).hexdigest(), original_sha)


# ------------------------------------------------------------------------------------------- the evidence lines

class Evidence:
    """One line per stage, in order. A line is written when its stage ends, whatever it ended in."""

    def __init__(self, build_id: str):
        self.build_id, self.lines = build_id, []

    def add(self, stage: str, ok: bool, **fields) -> dict:
        if stage not in STAGES or any(line['stage'] == stage for line in self.lines):
            raise ValueError(f'stage {stage!r} is unknown or already written')
        line = {'stage': stage, 'ok': bool(ok), 'at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), **fields}
        self.lines.append(line)
        _LOG.info('SHOT_FIX_EVIDENCE build=%s stage=%s ok=%s %s', self.build_id, stage, ok,
                  ' '.join(f'{k}={v}' for k, v in fields.items() if not isinstance(v, (dict, list)))[:400])
        return line

    def close(self, outcome: str) -> list[dict]:
        """The five lines, each stage that did not run said as skipped, so the record always has all five."""
        for stage in STAGES:
            if not any(line['stage'] == stage for line in self.lines):
                self.add(stage, False, skipped=True, because=outcome)
        return sorted(self.lines, key=lambda line: STAGES.index(line['stage']))


# ------------------------------------------------------------------------------------------- the model's side

SYSTEM = (
    'You fix ONE visual defect in a website a customer already has. The customer sends a screenshot of their own site, taken at a '
    'window width given in the message, from the build named in it. The screenshot is a POINTER to what is wrong, never a brief: '
    'never redesign, never rebuild, never rewrite a page or a file from the picture.\n'
    'Answer with one JSON object and nothing else:\n'
    '{"finding": {"section": "...", "component": "...", "what": "..."}, "edits": [{"path": "...", "old": "...", "new": "..."}], '
    '"reply": "..."}\n'
    '- "finding" says in the customer\'s language, in plain words and without any code, which part of the page (section), which '
    'element (component, for example "the booking button under the first heading") and what is wrong with it ("the button falls '
    'below the screen edge on a phone").\n'
    '- "edits" are exact edit blocks on the files shown, and nothing else: "path" is one of the files shown; "old" is text copied '
    'exactly from that file (whitespace included) that occurs there ONCE and is only the lines of that component; "new" replaces '
    'it. Change only that component. Do not send whole files, a new page or a list of files.\n'
    '- "reply" is one or two sentences to the customer, in their language, saying what you changed.\n'
    'If you cannot tell which component is wrong from the picture, answer {"cannot_tell": "one sentence in the customer\'s '
    'language asking where"} and no edits.\n' + CW.prompt_rule())


def source_files(work: dict) -> dict[str, str]:
    """The build's own sources the model may edit: the page's own front-end files only (web source extensions; never a directory of
    build or server code -- NOT_FRONT_END --, a *.config.* file or a dotfile), smallest first, up to MAX_SOURCE_CHARS in all. A file
    that does not fit is not shown and so cannot be edited: the answer is checked against exactly this list."""
    out, used = {}, 0
    for path, text in sorted(((p, t) for p, t in work.items() if isinstance(t, str) and p.lower().endswith(SOURCE_EXT)
                              and not any(part in NOT_FRONT_END for part in p.lower().split('/')[:-1])
                              and not re.search(r'\.config\.[a-z]+$|(?:^|/)\.[^/]*$', p.lower())
                              and not p.lower().endswith(('.min.js', '.min.css', '.bundle.js'))),
                             key=lambda pt: (len(pt[1]), pt[0])):
        if used + len(text) > MAX_SOURCE_CHARS:
            continue
        out[path], used = text, used + len(text)
    return out


def user_message(*, build_id: str, version_id: str, width: int, lang: str, note: str, files: dict) -> str:
    """What the model is told besides the picture: the window width and the build id travel with it (rule 2)."""
    return json.dumps({'build_id': build_id, 'version_id': version_id, 'viewport_width': width, 'language': lang,
                       'customer_note': note[:MAX_NOTE], 'files': files}, ensure_ascii=False)


@dataclass(frozen=True)
class Fix:
    finding: dict
    edits: list
    paths: list
    reply: str
    fingerprint: str
    new_work: dict


def _field(value, limit=MAX_FIELD) -> str:
    return ' '.join(str(value or '').split())[:limit]


def answer_edits(raw, work: dict, *, build_id: str, version_id: str) -> Fix:
    """The model's answer as an exact fix on `work` (the files shown to it), or a ShotReadFailed. The files nobody touched are
    byte-identical in `new_work`: checked here, not assumed."""
    if not isinstance(raw, dict):
        raise ShotReadFailed('invalid_answer', f'the answer is a {type(raw).__name__}, not an object')
    if raw.get('cannot_tell'):
        raise ShotReadFailed('cannot_tell', _field(raw.get('cannot_tell'), 300))
    if any(key in raw for key in REBUILD_KEYS):               # rule 1: the picture is a pointer, never a brief
        raise ShotReadFailed('rebuild_refused', f'the answer carries {[k for k in REBUILD_KEYS if k in raw]}, not edit blocks')
    edits = raw.get('edits')
    if not isinstance(edits, list) or not edits:
        raise ShotReadFailed('no_edit', 'the answer holds no edit block')
    if len(edits) > MAX_EDITS:
        raise ShotReadFailed('rebuild_refused', f'{len(edits)} edit blocks: a fix of one component is at most {MAX_EDITS}')
    clean = []
    for e in edits:
        if not (isinstance(e, dict) and all(isinstance(e.get(k), str) for k in ('path', 'old', 'new'))):
            raise ShotReadFailed('invalid_answer', 'an edit block is {"path", "old", "new"}, all text')
        if e['old'] == e['new']:
            raise ShotReadFailed('no_edit', 'an edit block changes nothing')
        if len(e['old']) > MAX_OLD or len(e['new']) > MAX_NEW:
            raise ShotReadFailed('rebuild_refused', 'an edit block this large is not one component')
        clean.append({'path': e['path'], 'old': e['old'], 'new': e['new']})
    texts, misses = RE.resolve_edits(work, clean)
    if misses:
        raise ShotReadFailed('edit_not_applicable', json.dumps(misses, ensure_ascii=False)[:600])
    from .repository_patch import normalize_repo_path
    for path in texts:                                         # an `old` that is most of a file is a rebuild in disguise
        replaced = sum(len(e['old']) for e in clean if normalize_repo_path(e['path']) == path)
        if len(work[path]) >= 1000 and replaced >= MAX_SHARE * len(work[path]):
            raise ShotReadFailed('rebuild_refused', f'the edits on {path} replace most of the file')
    new_work = {**work, **texts}
    untouched = [p for p in work if p not in texts]
    if any(new_work[p] != work[p] for p in untouched) or set(new_work) != set(work):
        raise ShotReadFailed('rebuild_refused', 'a file nobody asked to touch changed')
    finding = raw.get('finding') if isinstance(raw.get('finding'), dict) else {}
    finding = {k: _field(finding.get(k)) for k in ('section', 'component', 'what')}
    paths = sorted(texts)
    fingerprint = hashlib.sha256(json.dumps({'build': build_id, 'version': version_id, 'edits': clean},
                                            sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()
    return Fix(finding, clean, paths, _field(raw.get('reply'), 600), fingerprint, new_work)


def in_words(fix: Fix, lang: str) -> Fix:
    """The finding is what the model wrote for the customer to read. A field that holds a platform word (customer_words) is not
    shown: the part of the page and the element are left out, and `what` is the generic sentence of the customer's language."""
    finding = dict(fix.finding)
    for key in ('section', 'component'):
        if CW.machine_terms(finding.get(key, '')):
            finding[key] = ''
    if CW.machine_terms(finding.get('what', '')) or not finding.get('what'):
        finding['what'] = TEXT[lang]['generic_what']
    return replace(fix, finding=finding)


def carries_mark(text) -> bool:
    """True when `text` holds the mark of a stored fix anywhere, in any case or spacing. The mark is the server's to write: a
    customer's own text that holds it is refused at the routes (B1 of the review of ebd09fd)."""
    return isinstance(text, str) and bool(_MARK_ANYWHERE.search(text))


def followup_for(record: dict, *, project_id: str) -> str:
    """The followup of the modification that applies a stored fix: the reference mark, `<project id>:<fingerprint>`, and the
    finding in words. NOT the edits: they stay in the server's record and are looked up (stored_fix) where they are applied."""
    fix = record['fix']
    said = ' / '.join(x for x in (fix['finding'].get('section'), fix['finding'].get('component'), fix['finding'].get('what')) if x)
    if not _REF.fullmatch(f'{project_id}:{fix["fingerprint"]}'):
        raise ValueError('a fix is referenced by its project id and its 64-character fingerprint')
    return f'{REF_MARK}{project_id}:{fix["fingerprint"]}\n{" ".join(said.split()) or "screenshot fix"}'


def ref_of(followup: str):
    """(project id, fingerprint) of the stored fix a followup refers to, or None when it does not start with the reference
    mark. A mark with a malformed reference raises ValueError: never a guess. A reference is only a name: the edits come from
    the server's own record (stored_fix), which is looked up by account, project and version."""
    if not isinstance(followup, str) or not followup.startswith(REF_MARK):
        return None
    m = _REF.fullmatch(followup[len(REF_MARK):].split('\n', 1)[0])
    if m is None:
        raise ValueError('a shot-fix reference is <project id>:<64 hex characters>')
    return m.group(1), m.group(2)


def stored_fix(messages, *, account_id: str, version_id: str, fingerprint: str) -> dict | None:
    """The round record the SERVER stored for this account, whose fix has this fingerprint and was read on this version, or
    None. The only source of exact edits: never a followup's own text."""
    for m in reversed(messages or []):
        if m.get('role') != 'assistant' or m.get('account_id') != account_id or not isinstance(m.get('interpretation'), dict):
            continue
        record = m['interpretation'].get('shot_fix')
        if (isinstance(record, dict) and record.get('version_id') == version_id
                and (record.get('fix') or {}).get('fingerprint') == fingerprint):
            return record
    return None


def verified_fix(record: dict, repository: dict, *, fingerprint: str) -> Fix:
    """The stored fix, checked AGAIN against the repository it is about to change by the same function that checked the model's
    answer (answer_edits: only shown files, no rebuild, size and share bounds, applied once each), and against its fingerprint.
    A ShotReadFailed when anything differs (defence in depth: the apply does not trust the record's having been checked once)."""
    fix = record.get('fix') or {}
    if fix.get('fingerprint') != fingerprint:
        raise ShotReadFailed('invalid_answer', 'the stored fix is not the one referred to')
    result = answer_edits({'edits': fix.get('edits')}, source_files(repository), build_id=str(record.get('build_id')),
                          version_id=str(record.get('version_id')))
    if result.fingerprint != fingerprint:
        raise ShotReadFailed('invalid_answer', 'the stored edits do not match their fingerprint')
    return result


# ------------------------------------------------------------------------------------------- the customer's words

BUTTON = {'he': 'לתקן את זה', 'ar': 'إصلاح ذلك', 'en': 'Fix this'}
TEXT = {
    'he': {'uploaded': 'צירפתי צילום מסך של האתר',
           'fixed': 'ראיתי את זה: {what}. מצאתי את הרכיב ואת התיקון, והצילום נשמר. כדי לתקן לחצו על "{button}": רק הרכיב הזה ישתנה, ושאר האתר יישאר כמו שהוא.',
           'applied_hint': 'אפשר לצלם שוב אחרי התיקון, ונמשיך משם.',
           'not_connected': 'הצילום נשמר, אבל עדיין אין לנו דרך לקרוא אותו. כתבו לי כאן במילים איפה הבעיה, באיזה חלק של העמוד, ואטפל בזה.',
           'busy': 'הצילום נשמר, אבל הקריאה שלו עוד לא הסתיימה ואנחנו לא מחכים לה. נסו להעלות את הצילום שוב בעוד כמה דקות.',
           'late': 'הצילום נשמר, אבל הקריאה שלו לא הסתיימה בזמן. זה אצלנו, לא אצלכם: נסו להעלות אותו שוב בעוד כמה דקות.',
           'unreadable': 'הצילום נשמר, אבל לא הצלחנו לקרוא אותו הפעם. זה אצלנו, לא אצלכם: נסו להעלות אותו שוב בעוד כמה דקות.',
           'cannot_tell': 'הצילום נשמר, אבל לא הצלחתי לדעת מה בדיוק השתבש. כתבו לי כאן באיזה חלק של העמוד ומה לא נראה נכון, ואנסה שוב.',
           'unfixed': 'הצילום נשמר, אבל לא מצאתי דרך בטוחה לתקן את זה בלי לשנות דברים אחרים ולכן לא שיניתי כלום. כתבו לי כאן איפה הבעיה במילים, ואטפל בזה.',
           'version_unavailable': 'הצילום נשמר, אבל לא הצלחנו לפתוח את הגרסה שצולמה. זה אצלנו, לא אצלכם: נסו שוב בעוד כמה דקות.',
           'foreign_mark': 'ההודעה כוללת סימון שהאתר שומר לעצמו ולכן לא שלחתי אותה. כתבו במילים שלכם מה לשנות.',
           'image_too_large': 'הצילום גדול מדי לקריאה, ולכן לא נשמר. צלמו שוב רק את החלק שבו יש בעיה, או במסך קטן יותר.',
           'image_unreadable': 'הקובץ לא נקרא עד סופו, ולכן לא נשמר. צלמו שוב והעלו אותו.',
           'version_not_current': 'הצילום הזה הוא של גרסה שאינה האחרונה של האתר, ולכן לא קראתי אותו. פתחו את הגרסה האחרונה וצלמו אותה.',
           'cap': 'הצילום נשמר, אבל הקריאות של צילומי מסך בפרויקט הזה נגמרו לעת עכשיו. כתבו לי כאן במילים איפה הבעיה, באיזה חלק של העמוד, ואטפל בזה.',
           'daily': 'הצילום נשמר, אבל הקריאה של צילומים הגיעה להיום לתקרה שלה אצלנו, וזה חולף מעצמו. נסו שוב מחר, או כתבו לי כאן במילים איפה הבעיה ואטפל בזה.',
           'fix_off': 'התיקון לפי צילום מסך לא זמין כרגע, ולכן לא שיניתי כלום. כתבו לי כאן במילים מה לשנות, ואטפל בזה.',
           'fix_pending': 'התיקון הזה כבר ממתין או בעבודה. חכו שיסתיים, ואז אשרו אותו או דחו אותו, ורק אחר כך אפשר ללחוץ שוב.',
           'fix_not_found': 'התיקון הזה שייך לגרסה אחרת של האתר, או שלא נשמר אצלנו. צלמו שוב את הגרסה הנוכחית.',
           'no_version': 'לבנייה הזו עדיין אין גרסה שאפשר לצלם. חכו שהבנייה תסתיים ואז צלמו.',
           'version_not_found': 'לא מצאנו את הגרסה הזו של האתר. פתחו את הגרסה האחרונה וצלמו אותה.',
           'build_not_found': 'לא מצאנו את הבנייה הזו אצלכם. פתחו את הבנייה שלכם וצלמו אותה.',
           'bad_image': 'הקובץ הזה אינו תמונה שאפשר לקרוא. אפשר להעלות צילום מסך רגיל מהטלפון או מהמחשב.',
           'file_too_large': 'הקובץ גדול מדי ולכן לא נשמר. אפשר להעלות תמונה קטנה יותר.',
           'bad_width': 'רוחב החלון של הצילום לא תקין ולכן לא נשמר. נסו לצלם ולהעלות שוב.',
           'generic_what': 'משהו שלא נראה נכון באתר'},
    'ar': {'uploaded': 'أرفقت لقطة شاشة للموقع',
           'fixed': 'رأيت ذلك: {what}. وجدت العنصر والإصلاح، وحُفظت اللقطة. للإصلاح اضغطوا على "{button}": سيتغير هذا العنصر فقط، وسيبقى باقي الموقع كما هو.',
           'applied_hint': 'يمكنكم التقاط لقطة جديدة بعد الإصلاح ونكمل من هناك.',
           'not_connected': 'حُفظت اللقطة، لكن ليست لدينا طريقة لقراءتها بعد. اكتبوا لي هنا بكلماتكم أين المشكلة، وفي أي جزء من الصفحة، وسأتولى الأمر.',
           'busy': 'حُفظت اللقطة، لكن قراءتها لم تنتهِ ولا ننتظرها. حاولوا رفع اللقطة مرة أخرى بعد بضع دقائق.',
           'late': 'حُفظت اللقطة، لكن قراءتها لم تنتهِ في الوقت المناسب. هذا من جهتنا وليس من جهتكم: حاولوا رفعها مرة أخرى بعد بضع دقائق.',
           'unreadable': 'حُفظت اللقطة، لكننا لم ننجح في قراءتها هذه المرة. هذا من جهتنا وليس من جهتكم: حاولوا رفعها مرة أخرى بعد بضع دقائق.',
           'cannot_tell': 'حُفظت اللقطة، لكنني لم أستطع معرفة ما الذي حدث بالضبط. اكتبوا لي هنا في أي جزء من الصفحة وما الذي لا يبدو صحيحا، وسأحاول مرة أخرى.',
           'unfixed': 'حُفظت اللقطة، لكنني لم أجد طريقة آمنة للإصلاح دون تغيير أشياء أخرى، ولذلك لم أغيّر شيئا. اكتبوا لي هنا بكلماتكم أين المشكلة وسأتولى الأمر.',
           'version_unavailable': 'حُفظت اللقطة، لكننا لم ننجح في فتح النسخة التي صُوّرت. هذا من جهتنا وليس من جهتكم: حاولوا مرة أخرى بعد بضع دقائق.',
           'foreign_mark': 'تحتوي الرسالة على علامة يحتفظ بها الموقع لنفسه، ولذلك لم أرسلها. اكتبوا بكلماتكم ما الذي تريدون تغييره.',
           'image_too_large': 'اللقطة كبيرة جدا للقراءة، ولذلك لم تُحفظ. التقطوا لقطة جديدة للجزء الذي فيه المشكلة فقط، أو بنافذة أصغر.',
           'image_unreadable': 'لم يُقرأ الملف حتى نهايته، ولذلك لم يُحفظ. التقطوا لقطة جديدة وارفعوها.',
           'version_not_current': 'هذه اللقطة لنسخة ليست آخر نسخة من الموقع، ولذلك لم أقرأها. افتحوا آخر نسخة والتقطوا لقطة لها.',
           'cap': 'حُفظت اللقطة، لكن قراءات لقطات الشاشة في هذا المشروع انتهت في الوقت الحالي. اكتبوا لي هنا بكلماتكم أين المشكلة وفي أي جزء من الصفحة، وسأتولى الأمر.',
           'daily': 'حُفظت اللقطة، لكن قراءة اللقطات وصلت اليوم إلى حدها عندنا، وهذا يزول من تلقاء نفسه. حاولوا مرة أخرى غدا، أو اكتبوا لي هنا بكلماتكم أين المشكلة وسأتولى الأمر.',
           'fix_off': 'الإصلاح حسب لقطة الشاشة غير متاح الآن، ولذلك لم أغيّر شيئا. اكتبوا لي هنا بكلماتكم ما الذي تريدون تغييره وسأتولى الأمر.',
           'fix_pending': 'هذا الإصلاح قيد الانتظار أو التنفيذ بالفعل. انتظروا حتى ينتهي، ثم اقبلوه أو ارفضوه، وبعدها يمكنكم الضغط مرة أخرى.',
           'fix_not_found': 'هذا الإصلاح يخص نسخة أخرى من الموقع، أو أنه لم يُحفظ عندنا. التقطوا لقطة جديدة للنسخة الحالية.',
           'no_version': 'ليس لهذا البناء نسخة يمكن تصويرها بعد. انتظروا حتى ينتهي البناء ثم التقطوا لقطة.',
           'version_not_found': 'لم نجد هذه النسخة من الموقع. افتحوا آخر نسخة والتقطوا لقطة لها.',
           'build_not_found': 'لم نجد هذا البناء عندكم. افتحوا البناء الخاص بكم والتقطوا لقطة له.',
           'bad_image': 'هذا الملف ليس صورة يمكن قراءتها. يمكنكم رفع لقطة شاشة عادية من الهاتف أو الحاسوب.',
           'file_too_large': 'الملف كبير جدا ولذلك لم يُحفظ. يمكنكم رفع صورة أصغر.',
           'bad_width': 'عرض نافذة اللقطة غير صالح ولذلك لم تُحفظ. التقطوا اللقطة وارفعوها مرة أخرى.',
           'generic_what': 'شيء لا يبدو صحيحا في الموقع'},
    'en': {'uploaded': 'I attached a screenshot of the site',
           'fixed': 'I see it: {what}. I found the element and the fix, and the screenshot is saved. To fix it press "{button}": only that element changes and the rest of the site stays as it is.',
           'applied_hint': 'You can take a new screenshot after the fix and we will go on from there.',
           'not_connected': 'The screenshot is saved, but we cannot read it yet. Write to me here in your own words where the problem is, in which part of the page, and I will take care of it.',
           'busy': 'The screenshot is saved, but reading it has not finished and we are not waiting for it. Try uploading the screenshot again in a few minutes.',
           'late': 'The screenshot is saved, but reading it did not finish in time. This is on our side, not yours: try uploading it again in a few minutes.',
           'unreadable': 'The screenshot is saved, but we could not read it this time. This is on our side, not yours: try uploading it again in a few minutes.',
           'cannot_tell': 'The screenshot is saved, but I could not tell what exactly went wrong. Write to me here which part of the page and what does not look right, and I will try again.',
           'unfixed': 'The screenshot is saved, but I found no safe way to fix it without changing other things, so I changed nothing. Write to me here where the problem is in your own words and I will take care of it.',
           'version_unavailable': 'The screenshot is saved, but we could not open the version that was photographed. This is on our side, not yours: try again in a few minutes.',
           'foreign_mark': 'The message holds a mark that the site keeps for itself, so I did not send it. Write in your own words what to change.',
           'image_too_large': 'The screenshot is too large to read, so it was not saved. Take it again of just the part with the problem, or in a smaller window.',
           'image_unreadable': 'The file could not be read to its end, so it was not saved. Take the screenshot again and upload it.',
           'version_not_current': 'This screenshot is of a version that is not the latest of the site, so I did not read it. Open the latest version and take the screenshot of it.',
           'cap': 'The screenshot is saved, but the screenshot reads of this project are used up for now. Write to me here in your own words where the problem is, in which part of the page, and I will take care of it.',
           'daily': 'The screenshot is saved, but reading screenshots has reached its limit for today on our side, and it clears by itself. Try again tomorrow, or write to me here in your own words where the problem is and I will take care of it.',
           'fix_off': 'Fixing from a screenshot is not available right now, so I changed nothing. Write to me here in your own words what to change and I will take care of it.',
           'fix_pending': 'This fix is already waiting or being applied. Let it finish, then accept or reject it, and only then press again.',
           'fix_not_found': 'This fix belongs to another version of the site, or it was never saved here. Take a new screenshot of the current version.',
           'no_version': 'This build has no version to photograph yet. Wait for the build to finish, then take the screenshot.',
           'version_not_found': 'We could not find this version of the site. Open the latest version and take the screenshot of it.',
           'build_not_found': 'We could not find this build among yours. Open your own build and take the screenshot of it.',
           'bad_image': 'This file is not an image we can read. You can upload a PNG, JPEG or WebP image.',
           'file_too_large': 'The file is too large, so it was not saved. You can upload an image of up to 3MB.',
           'bad_width': 'The window width of the screenshot is not valid, so it was not saved. Take the screenshot and upload it again.',
           'generic_what': 'something that does not look right on the site'},
}
UNFIXED = ('rebuild_refused', 'invalid_answer', 'no_edit', 'edit_not_applicable')


def upload_words(code: str, lang: str) -> str:
    """The customer's words for a refused upload (an AttachmentError or a ShotError code): never the English text of the check."""
    key = {'too_large': 'file_too_large', 'bad_width': 'bad_width', 'image_too_large': 'image_too_large',
           'image_unreadable': 'image_unreadable'}.get(code, 'bad_image')
    return sentence(key, lang)


def sentence(code: str, lang: str, *, what: str = '') -> str:
    """What the customer reads for a result code: one sentence with the next action. An unknown code raises."""
    if lang not in LANGS:
        raise ValueError(f'no shot-fix words in {lang!r}; the languages are {LANGS}')
    if code == 'fix_ready':
        return TEXT[lang]['fixed'].format(what=what or '…', button=BUTTON[lang])
    key = 'unfixed' if code in UNFIXED else code
    if key not in TEXT[lang] or key in ('uploaded', 'fixed', 'applied_hint', 'generic_what'):
        raise ValueError(f'no customer words for the shot-fix result {code!r}')
    return TEXT[lang][key]


# ------------------------------------------------------------------------------------------- the reading, reserved

class NotConnectedReader:
    name = 'off'

    def read(self, **_):
        raise ShotReadFailed('not_connected', 'OMNI_SHOT_FIX is off, or no reservation service is configured on this host')


class FailedReader:
    """A reader that cannot read, and says why: the round is still stored whole (rule 4)."""
    name = 'unavailable'

    def __init__(self, code: str, detail: str):
        self.code, self.detail = code, detail

    def read(self, **_):
        raise ShotReadFailed(self.code, self.detail)


class ReservedShotReader:
    """The vision call, reserved first and run by the worker (as every paid intake call, Issue #12): QUOTE the worst case, RESERVE
    under the budget scope 'shot-fix' (rule 3: not a turn of the conversation), enqueue, wait a bounded time, read the settled
    result. The API host builds no gateway. A quote, a budget or a queue that fails is a ShotReadFailed with its code: nothing was
    sent, and the customer is told in words."""
    name = 'reserved'
    task, purpose = TASK, PURPOSE        # a reader of another reserved vision task (image_reading) changes these two and nothing else
    key_text = None                      # what the reservation's key is made of beside the request key; None: the text sent (a reading whose text may differ while
    #                                      the thing paid for is the same, as the understanding of a picture, names it: picture_understanding.KEY_TEXT)

    def __init__(self, service, enqueue, *, account_id: str, project_id: str, request_key: str | None, caps,
                 wait_seconds: float | None = None, sleep=time.sleep, clock=time.monotonic):
        self.svc, self.enqueue = service, enqueue
        self.account_id, self.project_id, self.request_key, self.caps = account_id, project_id, request_key, caps
        self.wait = float(os.getenv('OMNI_SHOT_FIX_WAIT_SECONDS', '25')) if wait_seconds is None else wait_seconds
        self.sleep, self.clock = sleep, clock
        self.reservation_id = self.model = self.cost_state = self.actual_usd = self.quoted_usd = None

    def read(self, *, system: str, user: str, image: bytes, max_tokens: int = 2500) -> dict:
        import base64
        from .intake import budget as B
        try:
            quote = B.quote(system=system, user=user, max_tokens=max_tokens, task=self.task, images=1, routed_only=True)
        except B.QuoteUnavailable as exc:
            raise ShotReadFailed('not_connected', f'no quote: {exc}') from exc
        key = f'{self.task}:{self.account_id}:{self.project_id}:{self.request_key or time.time_ns()}:{hashlib.sha256(user.encode()).hexdigest()[:16]}'
        if self.key_text is not None:
            key = f'{self.task}:{self.account_id}:{self.project_id}:{self.request_key or time.time_ns()}:{hashlib.sha256(self.key_text.encode()).hexdigest()[:16]}'
        try:
            r = self.svc.reserve(idempotency_key=key[:300], account_id=self.account_id, project_id=self.project_id, quote_=quote,
                                 caps=self.caps, purpose=self.purpose,
                                 payload={'system': system, 'user': user, 'max_tokens': max_tokens, 'task': self.task,
                                          'images_b64': [base64.b64encode(image).decode('ascii')], 'prompt_version': SCHEMA})
        except B.BudgetExceeded as exc:
            # S3: the code says which cap. A project whose own reads are used up is NOT told "try again in a few minutes"
            code = {'daily': 'daily', 'budget': 'cap'}.get(exc.kind, 'busy')
            raise ShotReadFailed(code, f'budget {exc.scope.split(":")[0]} reached') from exc
        except Exception as exc:                       # BudgetError, ValueError, a database that is not there: fail closed
            raise ShotReadFailed('not_connected', f'{type(exc).__name__}: {str(exc)[:200]}') from exc
        self.reservation_id = r.id
        self.quoted_usd = getattr(quote, 'amount_usd', None)       # kept from the reserve, so a round that never settles in time has it
        if r.state == B.RESERVED:
            try:
                self.enqueue(r.id)
                self.svc.mark_enqueued(r.id)
            except Exception as exc:                   # nothing was sent: the money is given back at once
                self.svc.release(r.id, reason=f'enqueue failed: {type(exc).__name__}')
                raise ShotReadFailed('not_connected', f'the queue is not reachable: {type(exc).__name__}') from exc
        deadline = self.clock() + self.wait
        try:
            current = self.svc.get(r.id, account_id=self.account_id)
            while current is not None and current.state not in (B.SETTLED, B.UNKNOWN, B.RELEASED) and self.clock() < deadline:
                self.sleep(0.3)
                current = self.svc.get(r.id, account_id=self.account_id)
        except Exception as exc:            # a reservation exists and settles on its own: the line says so, never "skipped"
            raise ShotReadFailed('late', f'reservation {r.id} could not be read back: {type(exc).__name__}') from exc
        if current is None or current.state not in (B.SETTLED, B.UNKNOWN, B.RELEASED):
            raise ShotReadFailed('late', f'reservation {r.id} had not settled in {self.wait} s; it settles on its own')
        self.model, self.cost_state = current.model, current.cost_state
        self.actual_usd, self.quoted_usd = current.actual_usd, current.quoted_usd      # measured, and the customer is billed 0
        result = current.result or {}
        if current.state == B.RELEASED:
            reason = str(current.failure_reason)
            # released because no route or a kill switch refused the call: not something a retry in minutes changes
            raise ShotReadFailed('not_connected' if reason.startswith(('blocked by policy', 'no model route')) else 'busy',
                                 'released: ' + reason[:200])
        if current.state == B.UNKNOWN or not result.get('ok'):
            raise ShotReadFailed('unreadable', str(result.get('error') or current.failure_reason)[:300])
        return result.get('raw')


def reader_for(supervisor, *, account_id: str, project_id: str, request_key: str | None):
    """The reader for this host: off (the default) says so in words; on needs the reservation service and the queue, and a
    per-project cap that the owner sets (OMNI_SHOT_FIX_PROJECT_USD: no default, because it is spend)."""
    if mode() == 'off':
        return NotConnectedReader()
    svc, enqueue = getattr(supervisor, 'reservations', None), getattr(supervisor, 'enqueue', None)
    cap = os.environ.get('OMNI_SHOT_FIX_PROJECT_USD', '').strip()
    if svc is None or enqueue is None or not cap:
        return NotConnectedReader()
    from decimal import Decimal, InvalidOperation
    from .intake import budget as B
    try:
        caps = B.Caps(project_usd=Decimal(cap), daily_usd=Decimal(os.environ.get('OMNI_INTAKE_DAILY_BUDGET_USD', '5')),
                      project_turns=None)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f'OMNI_SHOT_FIX_PROJECT_USD is not a positive amount: {cap!r}') from exc
    return ReservedShotReader(svc, enqueue, account_id=account_id, project_id=project_id, request_key=request_key, caps=caps)


# ------------------------------------------------------------------------------------------- one round

def round_of(*, project_id: str, account_id: str, build_id: str, version_id: str, work: dict, data: bytes, width, note: str,
             lang: str, repo, reader, store, request_key: str | None = None) -> dict:
    """One image round, end to end. Returns the stored record. The two images are stored, and the record -- with its five lines
    -- is written in every outcome (rule 4); only a request refused up front (a bad image, a bad width) stores nothing."""
    if lang not in LANGS:
        raise ValueError(f'no shot-fix words in {lang!r}; the languages are {LANGS}')
    width = check_width(width)
    bill = billing()                                                      # an unknown billing value raises before anything is stored
    note = ' '.join(str(note or '').split())[:MAX_NOTE]
    ev = Evidence(build_id)
    mime, w, h = A.validate_image(data)                                  # an unreadable file is refused here, before any storage
    ev.add('receipt', True, build_id=build_id, version_id=version_id, viewport_width=width, bytes=len(data), mime=mime, width=w,
           height=h, sha256=hashlib.sha256(data).hexdigest())
    try:
        shrunk = shrink(data)
    except ShotError as exc:                                              # the customer's file, in the customer's words
        if exc.code in ('image_too_large', 'image_unreadable'):
            raise ShotError(exc.code, sentence(exc.code, lang), exc.status) from exc
        raise
    original = repo.create(project_id=project_id, account_id=account_id, kind='screenshot', data=data,
                           annotation={'note': f'build {build_id} at {width}px'})
    reduced = original if not shrunk.scaled else repo.create(
        project_id=project_id, account_id=account_id, kind='screenshot', data=shrunk.data,
        annotation={'note': f'build {build_id} at {width}px, reduced to {shrunk.width}x{shrunk.height}'})
    ev.add('reduction', True, scaled=shrunk.scaled, original={'attachment_id': original['id'], 'sha256': shrunk.original_sha256,
                                                              'width': shrunk.original_width, 'height': shrunk.original_height},
           reduced={'attachment_id': reduced['id'], 'sha256': shrunk.sha256, 'width': shrunk.width, 'height': shrunk.height},
           max_side=MAX_SIDE)
    shot_id = f'shot_{hashlib.sha256((build_id + version_id + shrunk.original_sha256 + str(width)).encode()).hexdigest()[:20]}'
    record = {'schema': SCHEMA, 'shot_id': shot_id, 'build_id': build_id, 'version_id': version_id, 'viewport_width': width,
              'note': note, 'language': lang,
              'original': {'attachment_id': original['id'], 'sha256': shrunk.original_sha256},
              'reduced': {'attachment_id': reduced['id'], 'sha256': shrunk.sha256, 'width': shrunk.width, 'height': shrunk.height},
              'outcome': None, 'fix': None}
    store.add_message(project_id=project_id, account_id=account_id, role='customer', content=TEXT[lang]['uploaded'],
                      request_key=request_key,
                      interpretation={'attachments': [{'id': original['id'], 'kind': 'screenshot'}], 'label': True,
                                      'shot': {'shot_id': shot_id, 'build_id': build_id, 'viewport_width': width}})
    outcome, fix, reply = 'unreadable', None, None
    try:
        shown = source_files(work)
        user = user_message(build_id=build_id, version_id=version_id, width=width, lang=lang, note=note, files=shown)
        try:
            raw = reader.read(system=SYSTEM, user=user, image=shrunk.data)
            ev.add('model_call', True, reader=getattr(reader, 'name', '?'), model=getattr(reader, 'model', None),
                   cost_state=getattr(reader, 'cost_state', None), reservation_id=getattr(reader, 'reservation_id', None),
                   **measured(reader, bill), viewport_width=width, build_id=build_id, image_long_side=max(shrunk.width, shrunk.height), files_shown=sorted(shown))
        except ShotReadFailed as exc:
            ev.add('model_call', False, reader=getattr(reader, 'name', '?'), code=exc.code, detail=redact(exc.detail)[:300],
                   reservation_id=getattr(reader, 'reservation_id', None), **measured(reader, bill))
            raise
        except Exception as exc:                  # whatever else: the line records it (with the reservation, if one exists)
            _LOG.exception('SHOT_FIX_UNEXPECTED build=%s %s', build_id, type(exc).__name__)
            ev.add('model_call', False, reader=getattr(reader, 'name', '?'), code='unexpected', detail=type(exc).__name__,
                   reservation_id=getattr(reader, 'reservation_id', None), **measured(reader, bill))
            raise ShotReadFailed('unreadable', type(exc).__name__) from exc
        try:
            fix = in_words(answer_edits(raw, shown, build_id=build_id, version_id=version_id), lang)
            ev.add('edit', True, paths=fix.paths, edits=len(fix.edits), fingerprint=fix.fingerprint)
        except ShotReadFailed as exc:
            ev.add('edit', False, code=exc.code, detail=redact(exc.detail)[:300])
            raise
        outcome = 'fix_ready'
        reply = sentence('fix_ready', lang, what=fix.finding.get('what', ''))
        record['fix'] = {'fingerprint': fix.fingerprint, 'finding': fix.finding, 'edits': fix.edits, 'paths': fix.paths}
    except ShotReadFailed as exc:
        outcome = exc.code
        reply = sentence(exc.code, lang)
        _LOG.warning('SHOT_FIX_NOT_FIXED build=%s code=%s detail=%s', build_id, exc.code, redact(exc.detail)[:300])
    finally:
        record['outcome'] = outcome
        ev.add('result', outcome == 'fix_ready', outcome=outcome)
        record['evidence'] = ev.close(outcome)
        actions = ([{'type': 'apply_shot_fix', 'shot_id': shot_id, 'fingerprint': fix.fingerprint, 'build_id': build_id,
                     'version_id': version_id, 'label': BUTTON[lang]}] if outcome == 'fix_ready' and fix else [])
        store.add_message(project_id=project_id, account_id=account_id, role='assistant',
                          content=reply or sentence('unreadable', lang), request_key=request_key,
                          interpretation={'shot_fix': record, 'actions': actions, 'language': lang})
    return record


# ------------------------------------------------------------------------------------------- reading the records back

def records(messages) -> list[dict]:
    """Every shot-fix record of a conversation, oldest first."""
    return [m['interpretation']['shot_fix'] for m in messages or []
            if m.get('role') == 'assistant' and isinstance(m.get('interpretation'), dict)
            and isinstance(m['interpretation'].get('shot_fix'), dict)]


def records_for_build(messages, build_id: str) -> list[dict]:
    """What the build's evidence shows of its screenshots: both images (by id and digest), the width, the five lines."""
    return [r for r in records(messages) if r.get('build_id') == build_id]


# ------------------------------------------------------------------------------------------- what the customer is sent

# I1 (review of ebd09fd): the stored record is the platform's evidence -- reader, model, cost state, reservation id, and the raw
# text of an exception (which can name a database host). The customer is sent a projection of it, by an allowlist: a field that
# is not named here is not sent, whatever a later change adds to the record.
_CUSTOMER_LINE = {
    'receipt': ('viewport_width', 'bytes', 'mime', 'width', 'height', 'sha256'),
    'reduction': ('scaled', 'original', 'reduced', 'max_side'),
    'model_call': ('code',),
    'edit': ('paths', 'edits', 'code'),
    'result': ('outcome',),
}


def customer_record(record: dict) -> dict:
    """One round as the customer's screen may have it: the images (ids and digests), the width, the five lines without the
    platform's own fields, the outcome and the fix's words and file names -- not its edits, a model, a cost, a reservation or an
    error text."""
    from .customer_views import strip_internal_economics
    out = {k: record.get(k) for k in ('schema', 'shot_id', 'build_id', 'version_id', 'viewport_width', 'note', 'language',
                                       'original', 'reduced', 'outcome')}
    fix = record.get('fix')
    out['fix'] = None if not isinstance(fix, dict) else {k: fix.get(k) for k in ('fingerprint', 'finding', 'paths')}
    out['evidence'] = [{'stage': line.get('stage'), 'ok': line.get('ok'), 'at': line.get('at'),
                        **({'skipped': True} if line.get('skipped') else {}),
                        **{k: line[k] for k in _CUSTOMER_LINE.get(line.get('stage'), ()) if k in line}}
                       for line in record.get('evidence') or []]
    return strip_internal_economics(out)
