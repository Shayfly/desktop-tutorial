"""What the customer decided about people's details, against what the built site really does. A report: it stops nothing.

Two cases are written down in the build record (evidence `behavior_acceptance.last.privacy`):
  * not_kept: the approved text says that no personal details are stored, and what a visitor typed is found in the site's data (or on a page);
  * not_shown: they are kept and the public site never shows them, and a visitor without a sign-in gets them.
It adds nothing to what the acceptance plan does: it looks at what the plan's own form steps left behind. It never changes the verdict of the
acceptance, it never raises, and it names fields, files and paths, never the values.

What it cannot see: a site with sign-in (an account is a stored detail by its nature: not looked at), data kept outside the data directory, a value
the site changed before storing it, and a path that no step of the plan names. CLEAN means "not found in the places looked at".

The second half runs inside the sandbox and uses the standard library only (behavior_acceptance ships this file's source).
"""
from __future__ import annotations

import html
import json
import os
import re
import time
import urllib.error
import urllib.request

NOT_KEPT, NOT_SHOWN = 'not_kept', 'not_shown'
_NOT_KEPT_LINE = 'Do not store personal or contact details of people.'
_NOT_SHOWN_WORDS = 'the public site never shows the'            # both texts of the declared default (intake/lead, intake/model_led)
_NO_SIGN_IN = 'Sign-in: NONE'
_PLACE = '\nelse:\n    report = {"status": "FAIL"'


def mode(scope) -> str | None:
    """Read from the last approved block of the contract's text only, never from words the customer typed."""
    from .persistence import _MARKER
    flat = ' '.join(str((scope or {}).get('prompt') or '').split())
    blocks = list(_MARKER.finditer(flat))
    block = flat[blocks[-1].end():] if blocks else ''
    if _NO_SIGN_IN not in block:
        return None
    if _NOT_KEPT_LINE in block:
        return NOT_KEPT
    return NOT_SHOWN if _NOT_SHOWN_WORDS in block else None


def ship(script: str) -> str | None:
    """The acceptance script with this look added after its verdict; None when the script has no such place (then nothing is looked at)."""
    if script.count(_PLACE) != 1:
        return None
    look = ('\n    try:'
            '\n        wsp = types.ModuleType("wsp"); exec(compile(cfg["privacy"]["source"], "privacy_report.py", "exec"), wsp.__dict__)'
            '\n        report["privacy"] = wsp.look(cfg["privacy"]["mode"], cfg["personas"], report, "http://127.0.0.1:%d" % port, data_dir,'
            '\n                                     began=deadline - 20)'
            '\n    except Exception as exc:'
            '\n        report["privacy"] = {"status": "NOT_CHECKED", "why": type(exc).__name__}')
    return script.replace(_PLACE, look + _PLACE)


def config(which: str) -> dict:
    from pathlib import Path
    return {'mode': which, 'source': Path(__file__).read_text(encoding='utf-8')}


def record(which: str, found) -> dict:
    """What goes into the build record. A missing or malformed result is said as such, never as CLEAN."""
    if not isinstance(found, dict) or found.get('status') not in ('FOUND', 'CLEAN', 'NOT_CHECKED'):
        return {'mode': which, 'status': 'NOT_CHECKED', 'why': 'the run left no result', 'report_only': True}
    return {**found, 'mode': which, 'report_only': True}


# ---------------------------------------------------------------- runs inside the sandbox
_CONTACT = re.compile(r'phone|mobile|(?:^|_)tel(?:$|_)|e-?mail|whatsapp|טלפון|נייד|מייל|אימייל', re.I)
_NAME = re.compile(r'^(?:(?:full|first|last|customer|client|visitor|contact|guest|your)_?name|name|שם)$', re.I)
_MAIL = re.compile(r'[^@\s]+@[^@\s]+\.[^@\s]+')
_DATE = re.compile(r'\d{4}-\d{2}-\d{2}')
_WRITES = ('POST', 'PUT', 'PATCH')
_FILES, _BYTES, _PATHS, _SECONDS, _RUN_SECONDS = 200, 5_000_000, 12, 15, 130        # the whole sandbox run is stopped at 180 s


def _flat(value, key=''):
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _flat(v, str(k))
    elif isinstance(value, list):
        for v in value:
            yield from _flat(v, key)
    elif isinstance(value, (str, int)) and not isinstance(value, bool):
        yield key, str(value).strip()


def typed(body) -> list:
    """[(field, value)] of a person in one form: a contact detail, and a name beside one ("name" alone may be a recipe's)."""
    pairs = [(k, v) for k, v in _flat(body) if '${' not in v]
    contacts = [(k, v) for k, v in pairs if (_CONTACT.search(k) and len(v) >= 6 and not _DATE.fullmatch(v)) or _MAIL.fullmatch(v)]
    names = [(k, v) for k, v in pairs if contacts and _NAME.fullmatch(k) and len(v) >= 3]
    return contacts + [p for p in names if p not in contacts]


def _forms(value: str) -> list:
    """The value as a file or a page may hold it: as typed, escaped, and a phone number without its separators."""
    out = {value, json.dumps(value)[1:-1], html.escape(value)}
    digits = re.sub(r'\D', '', value)
    if len(digits) >= 8 and re.fullmatch(r'[\d\s()+.-]+', value):
        out.add(digits)
    return [f.encode('utf-8') for f in out]


def _files(root: str, skip=()):
    seen = 0
    for folder, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in skip]
        for name in names:
            seen += 1
            if seen > _FILES:
                return
            path = os.path.join(folder, name)
            if os.path.isfile(path) and not os.path.islink(path):
                with open(path, 'rb') as f:
                    yield os.path.relpath(path, root)[:120], f.read(_BYTES)


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _get(url: str) -> bytes:
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({}), _Stay).open(url, timeout=3) as r:
            return r.read(_BYTES)
    except urllib.error.HTTPError:
        return b''                                             # refused or missing: nothing was shown


def look(which: str, personas, report: dict, base: str, data_dir: str, began: float, source_root: str = '.') -> dict:
    if time.time() - began > _RUN_SECONDS:
        return {'status': 'NOT_CHECKED', 'why': 'no time was left'}
    passed = {(c.get('persona_id'), c.get('step_id')) for c in report.get('checks') or () if c.get('passed')}
    people, paths, deleted = {}, ['/'], False
    for persona in personas:
        for step in persona.get('steps') or ():
            method, path = str(step.get('method', 'GET')).upper(), str(step.get('path') or '')
            if (str(persona.get('id') or '').strip(), str(step.get('id'))) not in passed:
                continue
            deleted = deleted or method == 'DELETE' or step.get('kind') == 'data_delete'
            status = step.get('expect_status')
            if method in _WRITES and not (isinstance(status, int) and status >= 400):
                for field, value in typed(step.get('json')):
                    people.setdefault(value, field)
            if path.startswith('/') and '${' not in path and method in ('GET', *_WRITES) and path not in paths:
                paths.append(path)
    if not people:
        return {'status': 'NOT_CHECKED', 'why': "no accepted step of the plan sent a person's details"}
    own = b'\n'.join(data for _name, data in _files(source_root, skip=('.omni', 'tests', 'node_modules', '.git')))
    people = {v: f for v, f in people.items() if not any(x in own for x in _forms(v))}      # the business's own phone is on its page by right
    if not people:
        return {'status': 'NOT_CHECKED', 'why': "the plan sent only details that are the site's own content"}
    shown, unread, end = [], 0, time.time() + _SECONDS
    for path in paths[:_PATHS]:
        try:
            page = _get(base + path) if time.time() < end else None
        except Exception:
            page = None
        if page is None:
            unread += 1
            continue
        fields = sorted({f for v, f in people.items() if any(x in page for x in _forms(v))})
        if fields:
            shown.append({'path': path[:120], 'fields': fields})
    stored = []
    if which == NOT_KEPT:
        for name, data in _files(data_dir):
            fields = sorted({f for v, f in people.items() if any(x in data for x in _forms(v))})
            if fields:
                stored.append({'file': name, 'fields': fields})
    out = {'stored': stored[:20], 'shown': shown, 'paths_looked_at': len(paths[:_PATHS]) - unread}
    if stored or shown:
        return {'status': 'FOUND', **out}
    if deleted:
        return {'status': 'NOT_CHECKED', 'why': 'the plan removed a record before the look', **out}
    if unread:
        return {'status': 'NOT_CHECKED', 'why': f'{unread} path(s) could not be read', **out}
    return {'status': 'CLEAN', **out}
