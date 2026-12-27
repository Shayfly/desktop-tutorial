"""What the customer decided about people's details, against what the built site really does. A report: it stops nothing.

Two cases are written down in the build record (evidence `behavior_acceptance.last.privacy`):
  * not_kept: the approved text says that no personal details are stored, and what a visitor typed is found in the site's data (or on a page);
  * not_shown: they are kept and the public site never shows them, and a visitor without a sign-in gets them.
It looks only after the acceptance PASSED (a failing site is repaired and run again, and its server log belongs to the repairer), in a thread of its
own that is left behind when its time is up. It never changes the verdict and never raises. It names the plan's step, the kind of the detail and the
kind of the file; never a value, a path, a file name or a field name, because each of those can hold a visitor's detail or a secret link.

What it cannot see: a site with sign-in (an account is a stored detail by its nature: not looked at), data kept outside the data directory, a value
the site changed beyond letter case and the way a phone number is written (hashed, encrypted, compressed, a number column), and a path that no step
of the plan names. CLEAN means "not found in the places looked at"; whatever was not looked at to the end is NOT_CHECKED, with the reason.

The second half runs inside the sandbox and uses the standard library only (behavior_acceptance ships this file's source).
"""
from __future__ import annotations

import html
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

NOT_KEPT, NOT_SHOWN = 'not_kept', 'not_shown'
_NOT_KEPT_LINE = 'Do not store personal or contact details of people.'
_NOT_SHOWN_WORDS = 'the public site never shows the'            # both texts of the declared default (intake/lead, intake/model_led)
_ACCESS, _SIGN_IN, _NO_SIGN_IN = 'Access', 'Sign-in: ', 'Sign-in: NONE'
_PLACE = '\nelse:\n    report = {"status": "FAIL"'


def mode(scope) -> str | None:
    """From the lines the platform itself writes in the last approved block: the first sign-in line and the two that may follow it. The customer's own
    words (goal, screens, content, references) come after them in the block and are not read."""
    from .persistence import _MARKER
    prompt = str((scope or {}).get('prompt') or '')
    blocks = list(_MARKER.finditer(prompt))
    lines = [x.strip() for x in prompt[blocks[-1].end():].splitlines()] if blocks else []
    at = next((i for i, x in enumerate(lines) if x.startswith(_SIGN_IN)), None)
    if at is None or not lines[at].startswith(_NO_SIGN_IN):
        return None
    after = lines[at + 1:at + 3]
    access = after[0] if after and after[0].startswith(_ACCESS) else ''
    if _NOT_KEPT_LINE in (after[1:] if access else after[:1]):
        return NOT_KEPT
    return NOT_SHOWN if _NOT_SHOWN_WORDS in access else None


def ship(script: str) -> str | None:
    """The acceptance script with this look added after its verdict; None when the script has no such place (then nothing is looked at)."""
    if script.count(_PLACE) != 1:
        return None
    look = ('\n    try:'
            '\n        if report.get("status") == "PASS":'
            '\n            wsp = types.ModuleType("wsp"); exec(compile(cfg["privacy"]["source"], "privacy_report.py", "exec"), wsp.__dict__)'
            '\n            report["privacy"] = wsp.look_within(cfg["privacy"]["mode"], cfg["personas"], report, "http://127.0.0.1:%d" % port,'
            '\n                                                data_dir, began=deadline - 20)'
            '\n    except Exception as exc:'
            '\n        report["privacy"] = {"status": "NOT_CHECKED", "why": type(exc).__name__}')
    return script.replace(_PLACE, look + _PLACE)


def prepare(scope, script: str) -> tuple:
    """(mode, script, configuration) for one run; (None, None, None) when there is nothing to look for. A fault here never reaches the build: the mode
    stays, without a script, and the record says NOT_CHECKED."""
    which = 'unknown'
    try:
        which = mode(scope)
        shipped = ship(script) if which else None
        return which, shipped, ({'mode': which, 'source': _source()} if shipped else None)
    except Exception:
        return which, None, None


def _source() -> str:
    from pathlib import Path
    return Path(__file__).read_text(encoding='utf-8')


def record(which: str, found, verdict=None) -> dict:
    """What goes into the build record. A missing or malformed result is said as such, never as CLEAN."""
    if verdict != 'PASS':
        return {'mode': which, 'status': 'NOT_CHECKED', 'why': 'the acceptance did not pass', 'report_only': True}
    if not isinstance(found, dict) or found.get('status') not in ('FOUND', 'CLEAN', 'NOT_CHECKED'):
        return {'mode': which, 'status': 'NOT_CHECKED', 'why': 'the run left no result', 'report_only': True}
    return {**found, 'mode': which, 'report_only': True}


# ---------------------------------------------------------------- runs inside the sandbox
_CONTACT = re.compile(r'phone|mobile|(?:^|_)tel(?:$|_)|whatsapp|contact|(?:^|_)cell(?:$|_)|cell_?phone|טלפון|נייד', re.I)
_NAME = re.compile(r'^(?:(?:full|first|last|customer|client|visitor|contact|guest|your)_?name|name|שם)$', re.I)
_MAIL = re.compile(r'[^@\s]+@[^@\s]+\.[^@\s]+')
_PHONE = re.compile(r'\+?[\d\s().-]{7,24}')
_DATE = re.compile(r'\d{4}-\d{2}-\d{2}')
_KEYED = re.compile(r'(?:\w+[_-])?(?i:token|secret|key|code|sig|signature|password|auth|apikey|pwd|pin)|[a-z]\w*(?:Token|Secret|Key|Code|Pin)')       # a whole name: not "keyword", not "postcode"
_KINDS = ('.json', '.jsonl', '.db', '.sqlite', '.sqlite3', '.csv', '.txt', '.log', '.html', '.xml', '.yaml', '.yml', '.md')
_UNGUESSABLE = re.compile(r'/(?=[^/?]*\d)(?=[^/?]*[A-Z])(?=[^/?]*[a-z])[\w-]{8,}(?=[/?]|$)'
                          r'|/(?=[^/?]*\d)(?=[^/?]*[a-f])[0-9a-f]{12,}(?=[/?]|$)|/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}(?=[/?]|$)')          # /owner/S3cr3tLink
_WRITES = ('POST', 'PUT', 'PATCH')
_FILES, _BYTES, _PATHS, _PAGE_SECONDS, _SECONDS, _RUN_SECONDS = 3000, 20_000_000, 40, 3, 20, 120      # the whole sandbox run is stopped at 180 s


def _flat(value, key=''):
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _flat(v, str(k))
    elif isinstance(value, list):
        for v in value:
            yield from _flat(v, key)
    elif isinstance(value, (str, int)) and not isinstance(value, bool):
        yield key, str(value).strip()


def typed(body) -> dict:
    """{value: kind} of a person in one form: a contact detail, and a name beside one ("name" alone may be a recipe's)."""
    pairs = [(k, v) for k, v in _flat(body) if '${' not in v and len(v) <= 200]            # nobody's name or number is longer
    out = {}
    for key, value in pairs:
        if _MAIL.fullmatch(value):
            out[value] = 'email'
        elif _CONTACT.search(key) and _PHONE.fullmatch(value) and not _DATE.fullmatch(value) and len(re.sub(r'\D', '', value)) >= 7:
            out[value] = 'phone'
    if out:
        out.update({v: 'name' for k, v in pairs if _NAME.fullmatch(k) and len(v) >= 3 and v not in out})
    return out


def _pattern(value: str, kind: str):
    """The value as a file or a page may hold it: any letter case, escaped, and a phone number however it is written (052-7654321, +972527654321)."""
    if kind == 'phone':
        digits = re.sub(r'^(?:00)?972|^0', '', re.sub(r'\D', '', value))
        return re.compile(r'[\s()./\u2010-\u2015-]{0,3}'.join(digits))
    return re.compile('|'.join(re.escape(f) for f in {value, json.dumps(value)[1:-1], html.escape(value)}), re.I)


def _kinds(people: dict, data: bytes) -> list:
    text = data.decode('utf-8', 'ignore')
    return sorted({kind for kind, pattern in people.values() if pattern.search(text)})


def _files(root: str, left: list, end: float, skip=()):
    """Every file below `root`; what could not be read to its end is added to `left`."""
    seen = 0
    for folder, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in skip]
        for name in names:
            path = os.path.join(folder, name)
            if os.path.islink(path) or not os.path.isfile(path):
                continue
            seen += 1
            if seen > _FILES or time.time() > end:
                left.append('files')
                return
            with open(path, 'rb') as f:
                data = f.read(_BYTES + 1)
            if len(data) > _BYTES:
                left.append('files')
            kind = os.path.splitext(name)[1].lower()
            yield ('*' + kind if kind in _KINDS else 'a file'), data + b'\n' + os.fsencode(os.path.relpath(path, root))      # a name can hold a detail too


class _SameSite(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).netloc != urllib.parse.urlsplit(req.full_url).netloc:
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _get(url: str):
    """The page a visitor gets (an error page too), or None when it did not end in time."""
    end = time.time() + _PAGE_SECONDS
    try:
        r = urllib.request.build_opener(urllib.request.ProxyHandler({}), _SameSite).open(urllib.parse.quote(url, safe=":/?&=%+,;@~!$'()*#[]"),
                                                                                       timeout=_PAGE_SECONDS)
    except urllib.error.HTTPError as exc:
        r = exc
    data = b''
    with r:
        while True:
            part = r.read1(65536)
            if not part:
                return data
            data += part
            if time.time() > end or len(data) > _BYTES:
                return None


def _places(personas, checks: dict, people: dict) -> tuple[list, int]:
    """([(step, path)], how many were left out as the visitor's own): the pages the plan names, asked for without a sign-in. A path that carries the
    visitor's own detail, a key, or an id nobody can guess is that visitor's (or the owner's) own link, not something the public site shows."""
    out, own = [('home', '/')], 0
    for persona in personas:
        for step in persona.get('steps') or ():
            check = checks.get((str(persona.get('id') or '').strip(), str(step.get('id'))))
            method, template = str(step.get('method', 'GET')).upper(), str(step.get('path') or '')
            if not check or method not in ('GET', *_WRITES) or ('${' in template and method != 'GET'):
                continue
            path = str(check.get('request') or '').split(' ', 1)[-1] if '${' in template else template
            if not path.startswith('/') or path in [p for _s, p in out]:
                continue
            pieces = re.split(r'\$\{[^}]*\}', template)
            filled = re.fullmatch('(.*?)'.join(re.escape(p) for p in pieces), path, re.S)
            guessable = filled and all(re.fullmatch(r'\d{1,9}|\d{4}-\d{2}-\d{2}', x) for x in filled.groups())
            query = urllib.parse.parse_qsl(urllib.parse.urlsplit(path).query)
            plain = urllib.parse.unquote_plus(path)
            if not guessable or _UNGUESSABLE.search(path) or any(_KEYED.fullmatch(k) for k, _v in query) \
                    or any(pattern.search(plain) for _kind, pattern in people.values()):
                own += 1
                continue
            out.append((re.sub(r'[^A-Za-z0-9_-]', '', str(step.get('id')))[:20] or 'a step', path))
    return out, own


def look(which: str, personas, report: dict, base: str, data_dir: str, out: dict, source_root: str = '.') -> None:
    """Fills `out` as it goes, so that what was found stays found when the time runs out."""
    end, left = time.time() + _SECONDS, []
    checks = {(c.get('persona_id'), c.get('step_id')): c for c in report.get('checks') or () if c.get('passed')}
    values, deleted = {}, False
    for persona in personas:
        for step in persona.get('steps') or ():
            if (str(persona.get('id') or '').strip(), str(step.get('id'))) not in checks:
                continue
            method, status = str(step.get('method', 'GET')).upper(), step.get('expect_status')
            deleted = deleted or method == 'DELETE' or step.get('kind') == 'data_delete'
            if method in _WRITES and not (isinstance(status, int) and status >= 400):
                values.update(typed(step.get('json')))
    if not values:
        out['why'] = "no accepted step of the plan sent a person's details"
        return
    people = {v: (kind, _pattern(v, kind)) for v, kind in values.items()}
    own_left: list = []
    own = '\n'.join(d.decode('utf-8', 'ignore') for _n, d in _files(source_root, own_left, end, skip=('.omni', 'tests', 'node_modules', '.git')))
    if own_left:
        out['why'] = "the site's own content could not be read to the end"
        return
    told = {v: p for v, p in people.items() if not p[1].search(own)}      # the business's own phone is on its page by right
    if not any(kind != 'name' for kind, _p in told.values()):
        out['why'] = "the plan sent only details that are the site's own content"
        return
    if which == NOT_KEPT:
        for name, data in _files(data_dir, left, end):
            entry = {'file': name, 'details': _kinds(told, data)}
            if entry['details'] and entry not in out['stored']:
                out['stored'].append(entry)
    places, out['own_links_left_out'] = _places(personas, checks, people)
    for step, path in places[:_PATHS]:
        try:
            page = _get(base + path) if time.time() < end else None
        except Exception:
            page = None
        if page is None:
            left.append('pages')
            continue
        out['pages_looked_at'] += 1
        details = _kinds(told, page)
        if details:
            out['shown'].append({'step': step, 'details': details})
    if len(places) > _PATHS:
        left.append('pages')
    if deleted:
        out['why'] = 'the plan removed a record before the look'
    elif left:
        out['why'] = 'not everything could be read: ' + ', '.join(sorted(set(left)))
    elif len([1 for k, _p in told.values() if k != 'name']) < len([1 for k, _p in people.values() if k != 'name']):
        out['why'] = "one of the details the plan sent is also the site's own content"
    elif out['own_links_left_out']:
        out['why'] = 'a link that looks like one visitor\'s own was not looked at'
    else:
        out['why'] = ''


def look_within(which: str, personas, report: dict, base: str, data_dir: str, began: float) -> dict:
    out = {'stored': [], 'shown': [], 'pages_looked_at': 0, 'own_links_left_out': 0, 'why': 'the look did not end in time'}
    if time.time() - began > _RUN_SECONDS:
        return {'status': 'NOT_CHECKED', 'why': 'no time was left'}

    def work():
        try:
            look(which, personas, report, base, data_dir, out)
        except Exception as exc:
            out['why'] = type(exc).__name__
    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(_SECONDS + 5)
    out = json.loads(json.dumps(out))                 # a copy: the thread may still be running
    if not out['why']:
        del out['why']
    return {'status': 'FOUND' if out['stored'] or out['shown'] else 'NOT_CHECKED' if 'why' in out else 'CLEAN', **out}
