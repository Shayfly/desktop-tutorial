"""Does the running product really keep its records in the kit? (E07). Runs inside the sandbox, after the two-organisation check, in
every product that holds the kit, whatever the flags say.

The static check reads the code, and code that imports the kit may still keep the records in a dictionary. So the product is used as a
client uses it, and what it did is read from the disk: what was sent is in the kit's database and in no other file; the product is
stopped and started, and still shows it; a visitor who is not signed in adds nothing; and each role is refused what the product's own
`roles` do not give it.
"""
from __future__ import annotations

# In the sandbox these are above this file already: `ship` takes the import out.
from ..web_saas_tenant_isolation import (AcceptanceCheckResult, _CannotCheck, _is_read, _is_signup, _leaves, _letters, _method, _names,
                                         _same, _content, _record_id,
                                         _Organisation, _plans, _STARTED, check_organisations, json, re, replace, time)

KIT_KIND = 'business_kit'
_KIT_SECONDS, _KIT_RUN_SECONDS = 70, 165                       # of this check; of the whole run, which is stopped at 180
_LARGEST = 20_000_000
_LOG_FILE = re.compile(r'\.log(?:\.\d+)?$')                    # a log of requests is no place of records
_START = '''
import signal
home = tempfile.mkdtemp(prefix="home-", dir=scratch)
again = tempfile.mkdtemp(prefix="again-", dir=scratch)         # not every server of Python takes a port that was just in use
with open(os.path.join(again, "sitecustomize.py"), "w") as f:
    f.write("import socketserver\\nsocketserver.TCPServer.allow_reuse_address = True\\n")
'''
_RESTART = '''
def stop(how):
    try:
        os.killpg(p.pid, how)                                  # with what the product started
    except ProcessLookupError:
        pass


def restart():
    global p
    stop(signal.SIGKILL)                                       # as when the power goes: it has no time to save
    p.wait()
    p = subprocess.Popen(c["start"], env=env, start_new_session=True, stdout=log, stderr=subprocess.STDOUT)
    end = time.time() + 20
    while time.time() < end and p.poll() is None:
        try:
            urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, path), timeout=2)
            return True
        except urllib.error.HTTPError:
            return True
        except Exception:
            time.sleep(0.2)
    return False
if ok:
'''


def ship(runner_source: str, script: str) -> tuple[str, str]:
    """(runner source, sandbox script) with this check around the two-organisation check, which must be there already. The product gets a
    home folder of its own, so that what it leaves there is seen."""
    from pathlib import Path
    for old, new in (('report = mod.check_organisations(runner, report, ', 'report = mod.check_kit([data_dir, home], restart, cfg["kit_roles"], runner, report, '),
                     ('\nenv = dict(os.environ, PORT=str(port), HOME=scratch, ', _START + 'env = dict(os.environ, PORT=str(port), HOME=home, TMPDIR=home, '
                      'PYTHONPATH=os.pathsep.join(filter(None, [again, os.environ.get("PYTHONPATH")])), '),
                     ('subprocess.Popen(c["start"], env=env, ', 'subprocess.Popen(c["start"], env=env, start_new_session=True, '),
                     ('if p.poll() is None:\n    p.terminate()\n', 'if ok:\n    stop(signal.SIGTERM)\nelif p.poll() is None:\n    p.terminate()\n'),
                     ('\nif ok:\n    runner', _RESTART + '    runner')):
        if script.count(old) != 1:
            raise RuntimeError('the acceptance script changed: the check of the business kit has no place to run')
        script = script.replace(old, new)
    source = Path(__file__).read_text(encoding='utf-8')
    return runner_source + '\n\n' + source[source.index('KIT_KIND = '):], script


# ---------------------------------------------------------------- runs inside the sandbox
class _Kit:
    """The database of the kit and the other files, as they are on the disk."""

    def __init__(self, folders):
        import os
        self.folder, self.places, self.path = folders[0], [*folders, os.getcwd()], None
        for path in self._walk(self.folder):
            with open(path, 'rb') as f:
                if f.read(16) == b'SQLite format 3\0' and self._ask(path, "SELECT count(*) FROM sqlite_master WHERE name = 'kit_log'")[0][0]:
                    self.path = path
        if self.path is None:
            raise _CannotCheck('no database of the kit is in DATA_DIR after the product started')
        self.own = self.path + '-', os.path.join(os.path.dirname(self.path), 'kit_files') + os.sep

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
        """{(what was done, table)} since that line of the log."""
        return set(self._ask(self.path, 'SELECT action, what FROM kit_log WHERE rowid > ?', line))

    def of_others(self, email, text):
        """The ids in this text that are of records of another organisation than this user's."""
        ids = [*set(re.findall('[0-9a-f]{32}', text))][:500]
        mine = f'WHERE {{}} IN ({",".join("?" * len(ids))}) AND org_id != (SELECT org_id FROM kit_users WHERE email = ?)'
        asked = [f'SELECT record_id FROM kit_log {mine.format("record_id")}',      # the log knows a record that was removed too
                 *(f'SELECT id FROM "{table}" {mine.format("id")}' for table, in self._ask(self.path, 'SELECT DISTINCT in_table FROM kit_columns'))]
        return {r[0] for sql in asked for r in self._ask(self.path, sql, *ids, email.lower())}

    def texts_since(self, line):
        """The texts in the fields that were written since that line of the log; None when a record was removed too."""
        texts = []
        for action, table, record, fields in self._ask(self.path, 'SELECT action, what, record_id, fields FROM kit_log WHERE rowid > ?', line):
            if action == 'deleted':
                return None
            if action in _RIGHTS and fields:
                texts += [v for r in self._ask(self.path, 'SELECT ' + ', '.join(f'"{f}"' for f in fields.split(', ')) + f' FROM "{table}" WHERE id = ?', record)
                          for v in r if isinstance(v, str) and v.strip()]
        return texts

    def tables_with(self, mark):
        """The tables of the product with this text, or this id, in a record."""
        found = set()
        for table, in self._ask(self.path, 'SELECT DISTINCT in_table FROM kit_columns'):
            columns = [r[1] for r in self._ask(self.path, f'PRAGMA table_info("{table}")') if r[1] not in ('org_id', 'created_at', 'updated_at')]
            if self._ask(self.path, f'SELECT 1 FROM "{table}" WHERE ' + ' OR '.join(f'instr(lower("{c}"), ?1)' for c in columns) + ' LIMIT 1', mark.lower()):
                found.add(table)
        return found

    def others(self):
        """{path: (time, size)} of the files in DATA_DIR that are not the kit's and not a log."""
        import os
        out = {}
        for path in self._walk(self.folder):
            if path != self.path and not path.startswith(self.own) and not _LOG_FILE.search(path):
                try:
                    seen = os.stat(path)
                except FileNotFoundError:
                    continue
                out[path] = seen.st_mtime_ns, seen.st_size
        return out

    def holding(self, marks, name):
        """The files that are not the kit's and hold one of `marks`, or `name` (a user or an organisation: a log may tell of them)."""
        import os
        found = set()
        for place in self.places:
            for path in self._walk(place):
                try:
                    if path == self.path or path.startswith(self.own) or os.path.getsize(path) > _LARGEST:
                        continue
                    with open(path, 'rb') as f:
                        text = f.read()
                except OSError:
                    continue
                if any(m.encode() in text for m in ([*marks] if _LOG_FILE.search(path) else [*marks, name])):
                    found.add(os.path.relpath(path, place))
        return sorted(found)


_RIGHTS = {'created': 'create', 'changed': 'update', 'deleted': 'delete'}


def _shown(response):
    """The answer as a person reads it: no signs of JSON or HTML inside a word."""
    import html
    try:
        return json.dumps(response.json(), ensure_ascii=False)
    except ValueError:
        return html.unescape(response.text())


def _shows(response, value):
    """Is this value in the answer? A number is one whole number of it; a small one, (its name, the value), is looked for by its name."""
    if isinstance(value, str):
        return value in _shown(response)
    try:
        leaves = list(_leaves(response.json()))
        return (*value,) in [(k, v) for _, k, v in leaves] if isinstance(value, tuple) else any(v == value or v == str(value) for _, _, v in leaves)
    except ValueError:
        if isinstance(value, tuple):
            return False
        return bool(re.search(rf'(?<![\d.]){re.escape(str(value))}(?!\.?\d)', _shown(response).replace(',', '')))


def _page(response):
    kind = next((str(v) for k, v in response.headers.items() if k.lower() == 'content-type'), '')
    return 'html' in kind.lower() or '<html' in response.text()[:2000].lower()


class _Client(_Organisation):
    """A client whose every request is followed into the kit. Each record it creates has a marker of its own."""

    def __init__(self, runner, base_url, end, kit, like=None, signed=True):
        super().__init__(runner, base_url, end)
        self.kit, self.signed, self.wrote, self.answers, self.marks = kit, signed, {}, {}, {}
        self.lost, self.sent, self.besides, self.first, self.email = {}, set(), set(), None, ''
        if like:                                               # says what that one said, in its own name
            self.variables, self.names = dict(like.variables), dict(like.names)

    def write(self, step):
        self.marker = 'zq' + _letters(6)
        response, sent, marked = super().write(step)
        self.lost[id(step)] = marked and self.wrote[id(step)] and self.text_lost()
        if marked:
            self.marks.setdefault(id(step), []).append(self.marker)
        return response, sent, marked

    def send(self, step, body=None, **how):
        self.line, self.body = self.kit.last(), body
        response, sent = super().send(step, body, **{'signed_in': self.signed, **how})
        lines = self.kit.written_since(self.line)
        self.wrote[id(step)] = {(a, t) for a, t in lines if a in _RIGHTS}
        (self.besides.add if lines and not self.wrote[id(step)] else self.besides.discard)(id(step))
        self.answers[id(step)] = response, sent
        if response.status < 300:
            if self.first is None and _is_signup(step):
                self.first = body
            if isinstance(body, dict) and body.get('email') and (_is_signup(step) or step.get('kind') == 'auth'):
                self.email = body['email']                     # who is signed in now
            if not _is_read(step) and not str(step.get('path')).startswith('/auth/'):
                self.sent |= {v if isinstance(v, str) and len(v) >= 3 or type(v) in (int, float) and abs(v) >= 100 else (k, v)
                              for _, k, v in _leaves(body) if v not in (None, '')}
        return response, sent

    def text_lost(self):
        """The text just sent, when nothing that was written can be it. A product may cut a text, split it, or keep it in a form of its own (a key, a
        slug, encrypted): then a text was written that nobody sent. Numbers, records it points to and the other values that were sent are not it."""
        texts, sent = self.kit.texts_since(self.line), [v for _, _, v in _leaves(self.body) if isinstance(v, str)]
        if texts is None or self.kit.tables_with(self.marker):
            return ''
        others = {v.strip().lower() for v in sent if not v.endswith(self.marker)}
        if any(v.strip().lower() not in others and not re.fullmatch('[0-9a-f]{32}', v) for v in texts):
            return ''
        return next(v for v in sent if v.endswith(self.marker))

    def not_kept(self, step):
        """Why what this step saved is not in the kit, or nothing."""
        if self.lost.get(id(step)):
            return (f'the product answered that it was saved, and the kit has no text of it: {self.lost[id(step)]!r} was dropped, or is kept in a variable, where it is '
                    'lost at a restart and may be shown to every organisation. Give it a field, or a table with a `ref`, and keep it with kit.store(self.headers)')
        return '' if self.wrote[id(step)] else (
            'the product answered that it was saved, and the kit wrote nothing: what is kept in a variable, in a file or in another database is lost at a '
            'restart or seen by every organisation. Keep all of it with kit.store(self.headers); a list inside a record is a table of its own with a `ref`')


def check_kit(folders, restart, roles, runner, report, base_url, personas):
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
        plans, kit = _plans(runner, personas), _Kit(folders)
        if not plans:
            raise _CannotCheck('the plan has no sign-up step (POST /auth/signup)')
        for n, steps in enumerate(plans, 1):
            _used(runner, base_url.rstrip('/'), steps, roles, kit, restart, end, add, f'user_{n}_' if n > 1 else '')
            if any(not c.passed for c in checks):
                break
    except Exception as exc:
        add('kit_in_use', 'could not check that the product keeps its records in business_kit: ' + (
            str(exc) if isinstance(exc, _CannotCheck) else f'{type(exc).__name__}: {exc}'))
    failed = [c for c in checks if not c.passed]
    # The sandbox keeps the end of a long output only: what passed is told in short.
    report = replace(report, checks=tuple(replace(c, request=(c.request or '')[:80]) if c.passed else c for c in (*report.checks, *checks)))
    if not failed:
        return report
    return replace(report, status='FAIL', release_eligible=False, summary=(report.summary + '; ' if report.status != 'PASS' else '')
                   + 'the records are not kept by business_kit: ' + ', '.join(c.step_id for c in failed))


_NOT_AGAIN = 'the product was stopped and did not answer again on its own data within 20 seconds: its log tells why'


def _used(runner, base_url, steps, roles, kit, restart, end, add, tag):
    last = max((i for i, s in enumerate(steps) if s.get('kind') == 'data_create'), default=0)
    removes = [i for i, s in enumerate(steps) if _method(s) == 'DELETE' or s.get('kind') == 'data_delete']
    kept = [s for i, s in enumerate(steps) if i not in removes and (i <= last or _is_read(s))]
    freed = {id(s) for s in steps[removes[0]:]} if removes else set()
    if not restart():                                          # what the run of the plan left in a variable would hide what comes now
        add(f'{tag}starts_again', _NOT_AGAIN)
        return
    owner, before = _Client(runner, base_url, end, kit), kit.others()
    records = owner.replay(kept, freed)
    creates = [s for s in kept if s.get('kind') == 'data_create' and _method(s) in ('POST', 'PUT', 'PATCH')
               and not str(s.get('path')).startswith('/auth/') and owner.answers.get(id(s), (None,))[0] is not None
               and owner.answers[id(s)][0].status < 300 and id(s) not in owner.besides]      # an invitation is a line of the kit's own
    if not creates:
        raise _CannotCheck('the plan has no data_create step of the product itself (not under /auth/) after its sign-up, so no record '
                           'shows where the product keeps it')

    # ---- every record is in the kit, and nowhere else
    said = {id(s): (owner.not_kept(s), *owner.answers[id(s)]) for s in kept if id(s) in owner.answers}
    for s in creates:
        add(f'{tag}kept_{s["id"]}', said[id(s)][0], 'the record is in the kit', *said[id(s)][1:])
    rights = {id(s): set(owner.wrote[id(s)]) for s in creates}
    marks = {m for some in owner.marks.values() for m in some}
    where = kit.holding(marks, owner.tag)
    changed = sorted(p.removeprefix(kit.folder).lstrip('/') for p, seen in kit.others().items() if before.get(p) != seen)
    add(f'{tag}nowhere_else', f'records or users are also written to {", ".join([*where, *(c for c in changed if c not in where)][:5])}: only '
        'business_kit keeps data. Give what is written there a table, or a `file` field, in the kit; a log of requests is a file *.log with '
        'no text of a record in it' if where or changed else '', 'no other file changed')

    reads = [s for s in kept if _is_read(s) and _names(s) <= set(owner.variables)]
    for r in records:
        path = owner.path_of(r.step, owner.variables, owner.names).split('?')[0].rstrip('/')
        reads += [{'id': f'list_of_{r.step["id"]}', 'method': 'GET', 'path': path}] + [
            {'id': f'get_{r.step["id"]}', 'method': 'GET', 'path': f'{path}/{v}'} for v in r.values if re.fullmatch(r'[\w.~-]{1,80}', v)]
    reads = list({owner.path_of(s, owner.variables, owner.names): s for s in reversed(reads)}.values())      # the plan's own name for it

    def look(steps_, who=owner):
        """{step: answer}. An address that breaks the handler shows nothing: the plan may never ask for it."""
        out = {}
        for s in steps_:
            try:
                out[id(s)] = who.send(s, owner.body_of(s) if s.get('json') is not None else None, path=owner.path_of(s, owner.variables, owner.names))[0]
            except (RuntimeError, OSError):
                pass
        return out
    ids = {v for r in records for v in r.values if len(v) >= 8}

    def stopped_and_started():
        """{step: answer} before it, when each address shows after it what it showed; or None."""
        was = {i: a for i, a in look(reads).items() if 200 <= a.status < 300}
        showed = {i: {v for v in owner.sent | ids if _shows(a, v)} for i, a in was.items()}
        signs = ids | {m for some in owner.marks.values() for m in some}
        new = {i: {m for m in signs if not _shows(a, m)} for i, a in was.items()}      # what no look before it shows, and each one after it
        for _ in range(5):                                         # a page that shows one record at random: only what each look shows
            for i, a in look([s for s in reads if id(s) in was]).items():
                showed[i], new[i] = {v for v in showed[i] if _shows(a, v)}, {m for m in new[i] if not _shows(a, m)}
        if not restart():
            add(f'{tag}starts_again', _NOT_AGAIN)
            return None
        for _ in range(5):
            asked = [s for s in reads if showed.get(id(s)) or new.get(id(s))]
            now = look(asked)
            for i in map(id, asked):
                new[i] = {m for m in new.get(i, ()) if i in now and now[i].status < 300 and _shows(now[i], m)}
                showed[i] = {v for v in showed.get(i, ()) if i not in now or not _shows(now[i], v)}
        for s in reads:
            if showed.get(id(s)):
                add(f'{tag}after_a_restart_{s["id"]}', f'the product was stopped and started, and {sorted(showed[id(s)], key=str)[:3]} is gone from the answer: it '
                    'was in a variable. Keep it with kit.store(self.headers); a list inside a record is a table of its own with a `ref`', '', *owner.answers[id(s)])
            elif new.get(id(s)):
                add(f'{tag}was_kept_{s["id"]}', f'the product was stopped and started, and only then shows {sorted(new[id(s)])[:2]}, which was saved long before: an earlier '
                    'answer was kept in a variable, where it is old and may be given to another organisation. Read the records with '
                    'kit.store(self.headers) in each request', '', *owner.answers[id(s)])
        return None if any(showed.values()) or any(new.values()) else was

    # ---- an answer that is kept for the next one who asks shows another organisation, or an old list
    def path_of(s):
        return owner.path_of(s, owner.variables, owner.names).split('?')[0].rstrip('/')

    stranger = _Client(runner, base_url, end, kit)             # another organisation, with the same records of its own
    stranger.replay(kept, freed)

    def given_to_others():
        """The owner opens each address, and the other organisation right after it: does either see what the other one saved?"""
        for s in reads:
            for who, other in ((owner, stranger), (stranger, owner)):
                answer = look([s], who).get(id(s))
                if answer is None or answer.status >= 300:
                    continue
                text, asked = _shown(answer), json.dumps(who.said, ensure_ascii=False)       # an answer may repeat what was asked
                seen = {m for m in (other.tag, *(m for some in other.marks.values() for m in some)) if m in text} | kit.of_others(who.email, text)
                if seen := {v for v in seen if v not in asked}:
                    add(f'{tag}others_{s["id"]}', f'shows {sorted(seen)[:2]}, which another organisation saved: an answer was kept in a variable and given to '
                        'the next one who asked. Read the records with kit.store(self.headers) in each request', '', *who.answers[id(s)])
                    return True
        return False
    if given_to_others():
        return
    seen_first = look(reads)
    for s in creates:
        its = next((r for r in reads if id(r) in seen_first and path_of(r) == path_of(s)), None)
        old = {*owner.marks.get(id(s), ()), _record_id(said[id(s)][1])} - {None}
        response = owner.write(s)[0]
        if its is None:
            continue
        new, now = {*owner.marks.get(id(s), ()), _record_id(response)} - {None} - old, look([its]).get(id(its))
        if new and now is not None and now.status < 300:       # nothing new: the hour is taken, or the customer is there already
            text = _shown(now)
            if any(str(v) in text for v in old) and not any(str(v) in text for v in new):
                add(f'{tag}new_in_{its["id"]}', f'a record was added after this list was read, and the list still does not show it: the answer was kept in '
                    'a variable. Read the records with kit.store(self.headers) in each request', '', *owner.answers[id(its)])
                return

    # ---- a change is in the kit too
    changes = [s for s in steps if s not in creates and not _is_read(s) and not _is_signup(s) and s.get('kind') not in ('auth', 'data_create')
               and not str(s.get('path')).startswith('/auth/') and (_method(s) in ('PUT', 'PATCH') or s.get('kind') == 'data_update')
               and _names(s) <= set(owner.variables) and steps.index(s) not in removes]
    for s in changes:
        if id(s) in said and said[id(s)][1].status < 300 and not said[id(s)][0]:       # done already, and in the kit: a second approval changes nothing
            add(f'{tag}changed_{s["id"]}', '', 'the change is in the kit', *said[id(s)][1:])
            continue
        was_shown = look(reads)
        response, sent, marked = owner.write(s)
        if response.status >= 300 or _page(response) or id(s) in owner.besides:
            continue
        why = owner.not_kept(s)
        if not owner.wrote[id(s)] and not marked:              # the same value again writes nothing: do the answers tell of a change?
            now = look(reads)
            why = why if any(not _same(_content(was_shown[i]), _content(now[i])) for i in now if i in was_shown) else ''
        add(f'{tag}changed_{s["id"]}', why, 'the change is in the kit', response, sent)

    if changes and given_to_others():                          # a change may be what empties the answer that is kept
        return

    # ---- stopped and started, it shows what it showed
    was = stopped_and_started()
    if was is None:
        return
    add(f'{tag}starts_again', '', f'stopped and started, {len(was)} addresses show what they showed')

    def accepted(who, step):
        """Did it take the record from one who may not add it? An answer that is a page may be the refusal: then it is looked for."""
        response, sent, _ = who.write(step)
        taken = 200 <= response.status < 300 and not _page(response)
        if not taken and response.status < 400:
            taken = bool(kit.tables_with(who.marker) or kit.holding([who.marker], who.marker)) or any(who.marker in _shown(a) for a in look(reads).values())
        return taken, response, sent

    # ---- nobody adds without signing in
    nobody = _Client(runner, base_url, end, kit, like=owner, signed=False)
    for s in creates:
        taken, response, sent = accepted(nobody, s)
        add(f'{tag}signed_out_{s["id"]}', 'accepted a record from a visitor who is not signed in: answer 401, as kit.store(self.headers) does'
            if taken else '', f'HTTP {response.status}', response, sent)

    # ---- each role is refused what `roles` does not give it
    places = {m: kit.tables_with(m) for m in {*ids, *(m for some in owner.marks.values() for m in some)}}
    admin = None
    for role, given in sorted(roles.items()):
        def may(right, table):
            return given == '*' or right in given.get(table, ())
        hidden = {m for m, tables in places.items() if tables and not any(may('read', t) for t in tables)}
        refused = [s for s in creates if rights[id(s)] and not any(may(_RIGHTS[a], t) for a, t in rights[id(s)])]
        if role == 'admin' or not hidden and not refused:
            continue
        if admin is None:
            admin = _Client(runner, base_url, end, kit)
            _ask_kit(admin, 'login', {k: (owner.first or {}).get(k) for k in ('email', 'password')}, 200)
        invited, member = _ask_kit(admin, 'invitations', {'role': role}, 201), _Client(runner, base_url, end, kit, like=owner)
        _ask_kit(member, 'signup', {'email': f'{role}.{member.tag}@member.example', 'password': _letters(14), 'invitation': invited.get('invitation')}, 201)
        leaks = 0

        def same_for_all(s, body=was):                         # a page that reads the record by itself, later
            return any(a.body == body[id(s)].body for a in look([s], nobody).values())
        seen = look(reads, member) if hidden else {}
        for s in (s for s in reads if id(s) in seen):
            path, (response, sent) = owner.path_of(s, owner.variables, owner.names), member.answers[id(s)]
            text = _shown(response)
            if any(m in text and m not in path for m in hidden) or 200 <= response.status < 300 and id(s) in was and any(
                    m in path for m in hidden) and response.body == was[id(s)].body and not same_for_all(s):
                leaks += 1
                add(f'{tag}role_{role}_{s["id"]}', f'shows a user of the role {role} a record that `roles` does not let it read: read it with '
                    'kit.store(self.headers) of this request', '', response, sent)
        if hidden and not leaks:
            add(f'{tag}role_{role}', '', f'{len(seen)} addresses show nothing that `roles` does not give')
        for s in refused:
            taken, response, sent = accepted(member, s)
            add(f'{tag}role_{role}_adds_{s["id"]}', f'accepted a record from a user of the role {role}, whom `roles` does not let write it'
                if taken else '', f'HTTP {response.status}', response, sent)

    # ---- what is removed is removed from the kit: last, as the rest needs the records
    for s in (steps[i] for i in removes):
        if str(s.get('path')).startswith('/auth/') or not _names(s) <= set(owner.variables):
            continue
        response, sent = owner.send(s, owner.body_of(s) if s.get('json') is not None else None)
        if response.status < 300 and not _page(response):
            add(f'{tag}removed_{s["id"]}', '' if owner.wrote[id(s)] else 'the product answered that it was removed, and the kit wrote nothing: the record comes back at a '
                'restart. Remove it with kit.store(self.headers).delete', 'the kit removed it', response, sent)


def _ask_kit(who, what, body, expected):
    response, _ = who.send({'id': what, 'method': 'POST', 'path': '/auth/' + what}, body)
    if response.status != expected:
        raise _CannotCheck(f'POST /auth/{what} answered {response.status} {response.text()[:120]!r}')
    return response.json()
