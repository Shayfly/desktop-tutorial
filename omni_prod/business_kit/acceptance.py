"""Does the running product really keep its records in the kit? (E07). Runs inside the sandbox, after the two-organisation check, in
every product that holds the kit, whatever the flags say.

The static check reads the code, and code that imports the kit may still keep the records in a dictionary. So the product is used as a
client uses it, and what it did is read from the disk: every record that is created leaves its line in the kit's log; nothing of it is
in another file; a visitor who is not signed in adds nothing; and each role is refused what the product's own `roles` do not give it.
"""
from __future__ import annotations

# In the sandbox these are above this file already: `ship` takes the import out.
from ..web_saas_tenant_isolation import (AcceptanceCheckResult, _CannotCheck, _is_read, _is_signup, _letters, _method, _names,
                                         _Organisation, _plans, _STARTED, check_organisations, re, replace, time)

KIT_KIND = 'business_kit'
_KIT_SECONDS, _KIT_RUN_SECONDS = 40, 165                       # of this check; of the whole run, which is stopped at 180
_LARGEST = 20_000_000


def ship(runner_source: str, script: str) -> tuple[str, str]:
    """(runner source, sandbox script) with this check around the two-organisation check, which must be there already."""
    from pathlib import Path
    start = 'report = mod.check_organisations(runner, report, '
    if script.count(start) != 1:
        raise RuntimeError('the acceptance script changed: the check of the business kit has no place to run')
    source = Path(__file__).read_text(encoding='utf-8')
    return runner_source + '\n\n' + source[source.index('KIT_KIND = '):], script.replace(start, 'report = mod.check_kit(data_dir, cfg["kit_roles"], runner, report, ')


# ---------------------------------------------------------------- runs inside the sandbox
class _Kit:
    """The database of the kit and the other files, as they are on the disk."""

    def __init__(self, folder):
        import os
        self.folder, self.home, self.path = folder, os.getcwd(), None
        for path in self._walk(folder):
            with open(path, 'rb') as f:
                if f.read(16) == b'SQLite format 3\0' and self._ask(path, "SELECT count(*) FROM sqlite_master WHERE name = 'kit_log'")[0][0]:
                    self.path = path
        if self.path is None:
            raise _CannotCheck('no database of the kit is in DATA_DIR after the product started')

    @staticmethod
    def _walk(folder):
        import os
        for at, folders, names in os.walk(folder):
            folders[:] = [f for f in folders if f not in ('.omni', '.git', '__pycache__')]
            yield from (p for p in (os.path.join(at, n) for n in names) if os.path.isfile(p))

    @staticmethod
    def _ask(path, sql, *given):
        import contextlib
        import sqlite3
        from urllib.parse import quote
        with contextlib.closing(sqlite3.connect(f'file:{quote(path)}?mode=ro', uri=True, timeout=10)) as db:
            return db.execute(sql, given).fetchall()

    def last(self):
        return self._ask(self.path, 'SELECT coalesce(max(rowid), 0) FROM kit_log')[0][0]

    def written_since(self, line):
        return {r[0] for r in self._ask(self.path, "SELECT what FROM kit_log WHERE rowid > ? AND action IN ('created', 'changed', 'deleted')", line)}

    def others(self):
        """{path: (time, size)} of the files in DATA_DIR that are not the kit's."""
        import os
        kept = os.path.join(os.path.dirname(self.path), 'kit_files') + os.sep
        out = {}
        for path in self._walk(self.folder):
            if not path.startswith((kept, self.path + '-')) and path != self.path and not path.endswith('.log'):
                try:
                    seen = os.stat(path)
                except FileNotFoundError:
                    continue
                out[path] = seen.st_mtime_ns, seen.st_size
        return out

    def holding(self, marks):
        """The files, in DATA_DIR or beside the code, that hold one of `marks` and are not the kit's."""
        import os
        kept, found = (self.path + '-', os.path.join(os.path.dirname(self.path), 'kit_files') + os.sep), []
        for path in (*self._walk(self.folder), *self._walk(self.home)):
            if path != self.path and not path.startswith(kept) and os.path.getsize(path) <= _LARGEST:
                with open(path, 'rb') as f:
                    text = f.read()
                if any(m.encode() in text for m in marks):
                    found.append(os.path.relpath(path, self.folder if path.startswith(self.folder) else self.home))
        return sorted(set(found))


class _Client(_Organisation):
    """A client whose every request is followed into the kit's log."""

    def __init__(self, runner, base_url, end, kit):
        super().__init__(runner, base_url, end)
        self.kit, self.wrote, self.answers, self.first = kit, {}, {}, None

    def send(self, step, body=None, **how):
        line = self.kit.last()
        response, sent = super().send(step, body, **how)
        self.wrote.setdefault(id(step), set()).update(self.kit.written_since(line))
        self.answers[id(step)] = response, sent
        if self.first is None and _is_signup(step) and response.status < 300:
            self.first = body
        return response, sent


def check_kit(data_dir, roles, runner, report, base_url, personas):
    """The report of the two organisations, and after it what this check found. One that could not run is a FAIL."""
    report = check_organisations(runner, report, base_url, personas)
    if not report.checks:
        return report
    checks = []

    def add(name, why, detail='', response=None, sent='nothing'):
        checks.append(AcceptanceCheckResult(
            persona_id='business_kit', step_id=name, kind=KIT_KIND, acceptance_ids=(), passed=not why, detail=why or detail, request=sent,
            http_status=response.status if response else None, response_excerpt=response.text()[:300] if response and why else None))
    try:
        end = min(time.monotonic() + _KIT_SECONDS, _STARTED + _KIT_RUN_SECONDS)
        plans, kit = _plans(runner, personas), _Kit(data_dir)
        if not plans:
            raise _CannotCheck('the plan has no sign-up step (POST /auth/signup)')
        for n, steps in enumerate(plans, 1):
            _used(runner, base_url.rstrip('/'), steps, roles, kit, end, add, f'user_{n}_' if n > 1 else '')
            if any(not c.passed for c in checks):
                break
    except Exception as exc:
        add('kit_in_use', 'could not check that the product keeps its records in business_kit: ' + (
            str(exc) if isinstance(exc, _CannotCheck) else f'{type(exc).__name__}: {exc}'))
    failed = [c for c in checks if not c.passed]
    report = replace(report, checks=report.checks + tuple(checks))
    if not failed:
        return report
    return replace(report, status='FAIL', release_eligible=False, summary=(report.summary + '; ' if report.status != 'PASS' else '')
                   + 'the records are not kept by business_kit: ' + ', '.join(c.step_id for c in failed))


def _used(runner, base_url, steps, roles, kit, end, add, tag):
    last = max((i for i, s in enumerate(steps) if s.get('kind') == 'data_create'), default=0)
    removes = [i for i, s in enumerate(steps) if _method(s) == 'DELETE' or s.get('kind') == 'data_delete']
    kept = [s for i, s in enumerate(steps) if i not in removes and (i <= last or _is_read(s))]
    freed = {id(s) for s in steps[removes[0]:]} if removes else set()
    owner, before = _Client(runner, base_url, end, kit), kit.others()
    records = owner.replay(kept, freed)
    creates = [s for s in kept if s.get('kind') == 'data_create' and _method(s) in ('POST', 'PUT', 'PATCH')
               and not str(s.get('path')).startswith('/auth/') and owner.answers.get(id(s), (None,))[0] is not None
               and owner.answers[id(s)][0].status < 300]
    if not creates:
        raise _CannotCheck('the plan has no data_create step of the product itself (not under /auth/) after its sign-up, so no record '
                           'shows where the product keeps it')

    # ---- every record is in the kit, and nowhere else
    for s in creates:
        response, sent = owner.answers[id(s)]
        add(f'{tag}kept_{s["id"]}', '' if owner.wrote[id(s)] else
            'the product answered that it was saved, and the kit wrote nothing: a record that is kept in a variable, in a file or in another '
            'database is lost or seen by every organisation. Create it with kit.store(self.headers).create(table, data)',
            'the record is in the kit', response, sent)
    where = kit.holding([owner.marker, owner.tag])
    changed = sorted(p.removeprefix(kit.folder).lstrip('/') for p, seen in kit.others().items() if before.get(p) != seen)
    add(f'{tag}nowhere_else', f'records or users are also written to {", ".join([*where, *(c for c in changed if c not in where)][:5])}: only '
        'business_kit keeps data. Give what is written there a table, or a `file` field, in the kit' if where or changed else '',
        'no other file changed')

    # ---- nobody adds without signing in
    nobody = _Client(runner, base_url, end, kit)
    for s in creates:
        response, sent = nobody.send(s, owner.body_of(s), path=owner.path_of(s, owner.variables, owner.names), signed_in=False)
        page = '<html' in response.text()[:2000].lower()           # the sign-in page it was sent to
        add(f'{tag}signed_out_{s["id"]}', 'accepted a record from a visitor who is not signed in: answer 401, as kit.store(self.headers) does'
            if 200 <= response.status < 300 and not page else '', f'HTTP {response.status}', response, sent)

    # ---- each role is refused what `roles` does not give it
    reads = [s for s in kept if _is_read(s) and _names(s) <= set(owner.variables)]
    for r in records:
        path = owner.path_of(r.step, owner.variables, owner.names).split('?')[0].rstrip('/')
        reads += [{'id': f'list_of_{r.step["id"]}', 'method': 'GET', 'path': path}] + [
            {'id': f'get_{r.step["id"]}', 'method': 'GET', 'path': f'{path}/{v}'} for v in r.values if re.fullmatch(r'[\w.~-]{1,80}', v)]
    reads = list({owner.path_of(s, owner.variables, owner.names): s for s in reversed(reads)}.values())      # the plan's own name for it
    tables = [(r, owner.wrote.get(id(r.step), set())) for r in records if owner.wrote.get(id(r.step))]
    admin = None
    for role, given in sorted(roles.items()):
        def may(action, names):
            return given == '*' or any(action in given.get(t, ()) for t in names)
        hidden = [(r, t) for r, t in tables if not may('read', t)]
        refused = [s for s in creates if not may('create', owner.wrote[id(s)])]
        if role == 'admin' or not hidden and not refused:
            continue
        if admin is None:
            admin = _Client(runner, base_url, end, kit)
            _ask_kit(admin, 'login', {k: (owner.first or {}).get(k) for k in ('email', 'password')}, 200)
        invited, member = _ask_kit(admin, 'invitations', {'role': role}, 201), _Client(runner, base_url, end, kit)
        _ask_kit(member, 'signup', {'email': f'{role}.{member.tag}@member.example', 'password': _letters(14), 'invitation': invited.get('invitation')}, 201)
        marks = [v for r, _ in hidden for v in r.values if len(v) >= 8] + ([owner.marker] if len(hidden) == len(tables) else [])
        for s in reads if hidden else ():
            path = owner.path_of(s, owner.variables, owner.names)
            response, sent = member.send(s, path=path)
            shown = [m for m in marks if m in response.text() and m not in path]
            add(f'{tag}role_{role}_{s["id"]}', f'shows a user of the role {role} a record that `roles` does not let it read: read it with '
                'kit.store(self.headers) of this request' if shown or (200 <= response.status < 300 and any(
                    path.endswith('/' + v) for r, _ in hidden for v in r.values) and owner.marker in response.text()) else '',
                f'HTTP {response.status}', response, sent)
        for s in refused:
            response, sent = member.send(s, owner.body_of(s), path=owner.path_of(s, owner.variables, owner.names))
            add(f'{tag}role_{role}_adds_{s["id"]}', f'accepted a record from a user of the role {role}, whom `roles` does not let create it'
                if 200 <= response.status < 300 else '', f'HTTP {response.status}', response, sent)


def _ask_kit(who, what, body, expected):
    response, _ = who.send({'id': what, 'method': 'POST', 'path': '/auth/' + what}, body)
    if response.status != expected:
        raise _CannotCheck(f'POST /auth/{what} answered {response.status} {response.text()[:120]!r}')
    return response.json()
