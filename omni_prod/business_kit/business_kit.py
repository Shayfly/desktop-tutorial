"""Users, organisations, permissions and organisation-only records for this product. Python standard library only.

This file belongs to the owner of the product, like the rest of it. Use it from the server code:

    from business_kit import Kit, Refused
    kit = Kit(os.path.join(os.environ["DATA_DIR"], "app.db"),
              tables={"customers": {"name": "text required", "phone": "text"},
                      "orders": {"customer_id": "ref customers required", "total": "real", "done": "bool", "invoice": "file"}},
              roles={"admin": "*", "member": {"customers": "read create update", "orders": "read create"}})

    In every do_GET, do_POST, do_PUT, do_PATCH and do_DELETE of an http.server handler, before anything is read:

    if kit.handle(self): return                              # always the first line; the kit answered its own address (/auth/...)
    try:
        store = kit.store(self.headers)                      # the signed-in user's organisation; for this request, never kept
        order = store.create("orders", {"customer_id": cid, "total": 90})
        store.get("orders", order["id"]); store.list("orders", {"done": False}, limit=50)
        store.count("orders", {"done": False}); store.sum("orders", "total", {"done": True})
        store.update("orders", order["id"], {"done": True}); store.delete("orders", order["id"])
    except Refused as no:
        status, data = no.status, {"error": str(no)}          # 400 to 507

What it guarantees: every record belongs to one organisation and every query names it, so a record of another
organisation answers 404 even to someone who knows its id. What a role was not given is refused. A `ref` must point to a
record of the same organisation. One user belongs to one organisation. Signing up opens a new organisation, whose first
user is its admin; others join only with an invitation from an admin. The user is looked up again with every call: one who
signed out, was removed or got another role since the request began is answered by that.
Only the kit opens its database and its folder of files; other code that does gets PermissionError.
A `file` field holds the id of an uploaded file: the page posts the file to /auth/files, then saves the id in the record.
Whoever may read the record may download the file, always as a download, never shown as a page. The file goes with its
record. `store.file(id)` gives its name, type and size. Only documents, pictures and text are taken, by what is inside them;
a file has 7 MB at most.
A later version of the product works on the records that are already there. It may add tables and fields, and turn integer
into real, or integer and real into text. It never removes, renames or otherwise changes one: what is no longer needed is
not shown. The database stays at its path and every role stays. A new `required` field, or one that becomes `required`, says
what the old records get: Kit(..., fill={"orders.status": "new"}). Write `tables`, `roles` and `fill` as they are, not computed.
An update or a delete answers with the record, or only with its id to a role that may not read it.
The activity log: every record created, changed or deleted through the store, and every sign-in and change of members, is
written with who, what, when and which record, together with the change itself. It holds the names of the changed fields,
never their values. Nothing in the kit changes or deletes a line of it, and the database refuses to.
"""
import base64
import binascii
import collections
import contextlib
import csv
import hashlib
import hmac
import io
import ipaddress
import json
import os
import re
import secrets
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import urllib.parse
import zipfile

COOKIE = "__Host-sid"
SESSION_SECONDS = 30 * 24 * 3600
INVITATION_SECONDS = 7 * 24 * 3600
ACTIONS = ("read", "create", "update", "delete")
MAX_TEXT = 20000
MAX_ROWS = 1000
MAX_BODY = 100_000
MAX_EXPORT = 50_000
MAX_FILE = 7_000_000                                           # 148AI carries requests of up to 10 MB; base64 adds a third
MAX_ORG_FILES = 100_000_000
MAX_ALL_FILES = 500_000_000
MAX_ORG_RECORDS = 100_000_000
MAX_DATABASE = 500_000_000
FOR_RECORDS = 0.9                                              # of the database; the rest is for signing in and deleting
LAYOUT = 1                                                     # of the kit's own tables
LOG_LINE = 140                                                 # bytes of a line of the activity log beside its texts, about
RECEIVE_SECONDS = 300                                          # for the arrival of one file
DROP_SECONDS = 20                                              # for any other request, and for one that is refused
MAX_INVITATIONS = 1000                                         # open ones, of an organisation
UNUSED_SECONDS = 24 * 3600
_NAME = re.compile(r"[a-z][a-z0-9_]{0,40}")
_EMAIL = re.compile(r"[^@\s<>\"']{1,64}@[^@\s<>\"']+\.[^@\s.<>\"']+")          # shown on screens: no signs of HTML
_TYPES = ("text", "integer", "real", "bool", "ref", "file")
_OWN = ("id", "org_id", "created_at", "updated_at")


class Refused(Exception):
    """A request the kit does not carry out; `status` is the HTTP status to answer."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class _Misfit(RuntimeError):
    """The records do not fit this version of the product."""


def _busy(error):
    """A database that another request holds for more than ten seconds is a refusal; anything else stays what it was."""
    return Refused(503, "the product is busy, try again") if re.search("locked|busy", str(error)) else error


class _Column:
    def __init__(self, table, name, text, tables):
        words = text.split()
        self.name, self.kind, self.target = name, words[0] if words else "", None
        rest = words[1:]
        if self.kind == "ref" and rest:
            self.target, rest = rest[0], rest[1:]
        self.required = rest == ["required"]
        if not _NAME.fullmatch(name) or name in _OWN or self.kind not in _TYPES or rest not in ([], ["required"]) \
                or (self.kind == "ref") != (self.target in tables):
            raise ValueError(f"{table}.{name}: {text!r} is not text|integer|real|bool|file|ref <table>, with an optional 'required'")

    def read(self, value):
        """The value as stored, or Refused."""
        if value is None or (value == "" and self.required):
            if self.required:
                raise Refused(400, f"{self.name} is required")
            return None
        if self.kind in ("text", "ref", "file"):
            ok = isinstance(value, str) and len(value) <= MAX_TEXT
        elif self.kind == "bool":
            ok = isinstance(value, bool)
        elif self.kind == "integer":
            ok = isinstance(value, int) and not isinstance(value, bool) and abs(value) < 2 ** 63
        else:
            ok = isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) < 1e300
        if not ok:
            raise Refused(400, f"{self.name} must be a valid {self.kind}")
        return int(value) if self.kind == "bool" else float(value) if self.kind == "real" and abs(value) >= 2 ** 63 else value

    def convert(self, value, kind):
        """A stored value of type `kind` as this column's type, exactly, or ValueError."""
        numbers = ("integer", "real")
        if self.kind == "text" and kind in numbers:
            return str(value)
        if self.kind == "integer" and kind == "real" and isinstance(value, float) and value.is_integer() and abs(value) < 2 ** 63:
            return int(value)
        if self.kind in numbers and kind in (*numbers, "text"):        # from text: a return to an earlier version
            new = json.loads(value) if kind == "text" and re.fullmatch(r"-?[0-9][0-9.e+-]{0,400}", value) else value
            if (kind != "text" or str(new) == value) and not isinstance(new, bool) and \
                    isinstance(new, int if self.kind == "integer" else (int, float)):
                return new
        raise ValueError


def _ours(frame):
    """Is this line of code in this file? What it calls in Python's own library counts as its own."""
    while frame and frame.f_code.co_filename.startswith((_LIBRARY, "<frozen ")):
        frame = frame.f_back
    return bool(frame) and frame.f_globals is globals()


_LIBRARY = os.path.dirname(os.__file__) + os.sep
_COMMANDS = frozenset({"subprocess.Popen", "os.system", "os.exec", "os.posix_spawn"})
_WATCHED = _COMMANDS | {"open", "sqlite3.connect", "os.rename", "os.remove", "os.link", "os.symlink", "os.truncate"}
_NOW = threading.local()                                       # the request that this thread answers, for every Kit: a file may be loaded twice
_GUARDED = set()                                               # the databases and the folders of files that kits of this process opened


def _watch(event, args):
    """Python tells this of every file that is opened. The database and the files of the kit are opened by the kit alone: in them are the
    records and the password hashes of every organisation, and a mistake of the product must not send or change them."""
    if event not in _WATCHED or not _GUARDED:
        return
    for given in args:
        for one in given if isinstance(given, (list, tuple)) else (given,):
            if isinstance(one, (str, bytes, os.PathLike)):
                text = os.fsdecode(one)
                if event in _COMMANDS and any(g in text or re.search(r"(?<![\w.-])" + re.escape(os.path.dirname(g)) + r"/?(?![\w./-])", text)
                                              for g in _GUARDED) and not _ours(sys._getframe(1)):
                    raise PermissionError("the database of business_kit is in this folder: no command is given it")
                full = os.path.realpath(urllib.parse.unquote(text[5:].partition("?")[0]) if text.startswith("file:") else text)
                if any(full == g or full.startswith((g + "-", g + os.sep)) or event == "os.rename" and g.startswith(full + os.sep)
                       for g in _GUARDED) and not _ours(sys._getframe(1)):
                    raise PermissionError(f"{os.path.basename(full)} belongs to business_kit: use kit.store(self.headers), and "
                                          "/auth/files/<id> for a file")


class _Whole:
    """What is inside a Kit and a Store is for this file only. A product that reaches for it gets an error, not records."""

    def __getattribute__(self, name):
        if name.startswith("_") and (name == "__dict__" or not name.startswith("__")) and sys._getframe(1).f_globals is not globals():
            raise AttributeError(f"{name} is inside business_kit: use kit.store(self.headers)")
        return object.__getattribute__(self, name)

    def __setattr__(self, name, value):
        if sys._getframe(1).f_globals is not globals():
            raise AttributeError(f"{name}: nothing of the kit is changed from outside")
        object.__setattr__(self, name, value)

    def __init_subclass__(cls, **more):
        if cls.__module__ != __name__:                         # its methods would read the records of every organisation
            raise TypeError("no class is made from the kit: write a function that uses kit.store(self.headers)")


class Kit(_Whole):
    def __init__(self, path, *, tables, roles, fill=None):
        self._path, self._files = path, os.path.join(os.path.dirname(os.path.abspath(path)), "kit_files")
        self._aside = os.path.join(self._files, "not_in_the_database")
        os.makedirs(self._files, exist_ok=True)
        for table, columns in tables.items():
            if not _NAME.fullmatch(table) or table.startswith(("kit_", "sqlite_")) or not columns:
                raise ValueError(f"{table!r} is not a table name of small letters, digits and _, with at least one column")
        self.tables = {t: {c: _Column(t, c, text, tables) for c, text in columns.items()} for t, columns in tables.items()}
        self.roles = {role: self._permissions(role, given) for role, given in roles.items()}
        if self.roles.get("admin") != "*":
            raise ValueError('roles needs "admin": "*": the first user of every organisation is its admin')
        self.fill = {}
        for place, value in (fill or {}).items():
            table, _, name = place.partition(".")
            column = self.tables.get(table, {}).get(name)
            if column is None or column.kind in ("ref", "file") or value is None:
                raise ValueError(f"fill: {place!r} is not a text, integer, real or bool field of this product")
            self.fill[table, name] = column.read(value)
        # Tells versions of the product that keep the same records from those that do not. Two may run on one database.
        described = json.dumps([LAYOUT, tables, sorted((*k, v) for k, v in self.fill.items())], sort_keys=True)
        self._version = int(hashlib.sha256(described.encode()).hexdigest()[:7], 16) or 1
        self._limits, self._limits_lock = collections.defaultdict(collections.deque), threading.Lock()
        self._arriving = {}                                    # {upload: (user, organisation, bytes)} of those not yet answered
        self._large = threading.BoundedSemaphore(3)            # a request with a file takes about 40 MB while it is read
        self._hashing = threading.BoundedSemaphore(2)          # one password check holds 64 MB
        self._nobody = self._hash(secrets.token_hex(16))       # checked for an unknown e-mail, so both take as long
        with self._transaction() as db:
            self._fit_all(db)
        self._tidy()
        if not _GUARDED:
            sys.addaudithook(_watch)
        _GUARDED.update((os.path.realpath(path), os.path.realpath(self._files)))

    def _tidy(self):
        """Files with no line in the database are put aside, never deleted: a crash left them, or the database is an older copy that was
        put back. When a database that knows them returns, so do they."""
        with self._read() as db:
            known = {r["id"] for r in db.execute("SELECT id FROM kit_files")}
        aside = []
        for e in os.scandir(self._files):
            with contextlib.suppress(FileNotFoundError):       # another start of the product was first
                if re.fullmatch("[0-9a-f]{32}", e.name) and e.name not in known and e.is_file() and time.time() - e.stat().st_mtime > 3600:
                    aside.append(e.name)
        there = os.listdir(self._aside) if os.path.isdir(self._aside) else []
        back = [n for n in there if n in known and not os.path.exists(os.path.join(self._files, n))]
        if aside:
            os.makedirs(self._aside, exist_ok=True)
        for names, start, end in ((aside, self._files, self._aside), (back, self._aside, self._files)):
            for name in names:
                with contextlib.suppress(FileNotFoundError):
                    os.rename(os.path.join(start, name), os.path.join(end, name))
        if aside or back:
            print(f"business_kit: {len(aside)} files are not in the database and were put in {self._aside}; {len(back)} came back from it",
                  file=sys.stderr, flush=True)

    def _fit_all(self, db):
        db.execute("CREATE TABLE IF NOT EXISTS kit_orgs(id TEXT PRIMARY KEY, name TEXT NOT NULL, created_at REAL NOT NULL, "
                   "used INTEGER NOT NULL DEFAULT 0)")
        db.execute("CREATE TABLE IF NOT EXISTS kit_users(id TEXT PRIMARY KEY, org_id TEXT NOT NULL REFERENCES kit_orgs(id), "
                   "email TEXT NOT NULL UNIQUE, password TEXT NOT NULL, role TEXT NOT NULL, created_at REAL NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS kit_sessions(token TEXT PRIMARY KEY, user_id TEXT NOT NULL "
                   "REFERENCES kit_users(id) ON DELETE CASCADE, expires_at REAL NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS kit_invitations(code TEXT PRIMARY KEY, org_id TEXT NOT NULL "
                   "REFERENCES kit_orgs(id), role TEXT NOT NULL, expires_at REAL NOT NULL, user_id TEXT NOT NULL "
                   "REFERENCES kit_users(id) ON DELETE CASCADE)")
        db.execute("CREATE TABLE IF NOT EXISTS kit_log(n INTEGER NOT NULL, org_id TEXT NOT NULL, at REAL NOT NULL, user_id TEXT NOT NULL, "
                   "email TEXT NOT NULL, action TEXT NOT NULL, what TEXT, record_id TEXT, fields TEXT, PRIMARY KEY(org_id, n))")
        # `held_by` is the record that holds the file; empty until one does.
        db.execute("CREATE TABLE IF NOT EXISTS kit_files(id TEXT PRIMARY KEY, org_id TEXT NOT NULL REFERENCES kit_orgs(id), "
                   "user_id TEXT NOT NULL, name TEXT NOT NULL, kind TEXT NOT NULL, size INTEGER NOT NULL, created_at REAL NOT NULL, "
                   "in_table TEXT, held_by TEXT)")
        db.execute("CREATE INDEX IF NOT EXISTS kit_files_org ON kit_files(org_id, held_by)")
        for change in ("UPDATE", "DELETE"):
            db.execute(f"CREATE TRIGGER IF NOT EXISTS kit_log_no_{change.lower()} BEFORE {change} ON kit_log "
                       "BEGIN SELECT RAISE(ABORT, 'the activity log is not changed'); END")
        db.execute("CREATE TABLE IF NOT EXISTS kit_columns(in_table TEXT, name TEXT, kind TEXT NOT NULL, PRIMARY KEY(in_table, name))")
        for table, columns in self.tables.items():
            self._fit(db, table, columns)
        db.execute(f"PRAGMA user_version={self._version}")

    def _fit(self, db, table, columns):
        """Brings a table of an earlier version, with its records, to this one. All of it is kept, or the product does not start
        and nothing was changed. A field this version does not know stays as it is, for a return to the version that does."""
        there = {r["name"] for r in db.execute(f'PRAGMA table_info("{table}")')}
        if there and not there >= set(_OWN):
            raise _Misfit(f"the database already has a table {table} that this kit did not make: give yours another name. Nothing was changed.")
        db.execute(f'CREATE TABLE IF NOT EXISTS "{table}"(id TEXT PRIMARY KEY, org_id TEXT NOT NULL REFERENCES kit_orgs(id), '
                   'created_at REAL NOT NULL, updated_at REAL NOT NULL)')
        db.execute(f'CREATE INDEX IF NOT EXISTS "kit_by_org_{table}" ON "{table}"(org_id, created_at)')
        stored = {r["name"]: r["kind"] for r in db.execute("SELECT name, kind FROM kit_columns WHERE in_table = ?", (table,))}
        for name, column in columns.items():
            if name not in stored:                             # no type here: a value is stored as `read` checked it
                db.execute(f'ALTER TABLE "{table}" ADD COLUMN "{name}"')
            elif stored[name] != column.kind:
                for row in db.execute(f'SELECT id, "{name}" AS value FROM "{table}" WHERE "{name}" IS NOT NULL').fetchall():
                    try:
                        value = column.convert(row["value"], stored[name])
                    except ValueError:
                        raise _Misfit(f"{table}.{name} holds {stored[name]} values that are not {column.kind}: this version cannot "
                                           "work on the records of the product. Nothing was changed.") from None
                    db.execute(f'UPDATE "{table}" SET "{name}" = ? WHERE id = ?', (value, row["id"]))
            db.execute("INSERT OR REPLACE INTO kit_columns VALUES(?, ?, ?)", (table, name, column.kind))
            if column.required and (table, name) in self.fill:
                value = self.fill[table, name]
                db.execute(f'UPDATE kit_orgs SET used = used + ? * (SELECT count(*) FROM "{table}" WHERE org_id = kit_orgs.id AND "{name}" IS NULL)',
                           (Store._size({name: value}),))
                db.execute(f'UPDATE "{table}" SET "{name}" = ? WHERE "{name}" IS NULL', (value,))

    def _permissions(self, role, given):
        if not _NAME.fullmatch(role):
            raise ValueError(f"role {role!r} is not a plain name")
        if given == "*":
            return "*"
        out = {}
        for table, actions in given.items():
            words = set(ACTIONS) if actions == "*" else set(actions.split())
            if table not in self.tables or not words <= set(ACTIONS):
                raise ValueError(f"role {role}: {table!r}: {actions!r} is not a table of this product with {' '.join(ACTIONS)}")
            out[table] = words
        return out

    # ---- database
    def _connect(self):
        db = sqlite3.connect(self._path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute(f"PRAGMA max_page_count={MAX_DATABASE // db.execute('PRAGMA page_size').fetchone()[0]}")
        except sqlite3.OperationalError as error:
            db.close()
            raise _busy(error) from None
        return db

    @contextlib.contextmanager
    def _write(self):
        with self._transaction() as db:
            if self._other_version(db):                        # it wrote here since: back to the records as this version knows them
                try:
                    self._fit_all(db)
                except _Misfit:
                    raise Refused(409, "another version of this product now works on these records: use that one") from None
            yield db

    def _other_version(self, db):
        return db.execute("PRAGMA user_version").fetchone()[0] != self._version

    @contextlib.contextmanager
    def _transaction(self):
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except BaseException as error:
                if db.in_transaction:                          # a full database has already undone it
                    db.execute("ROLLBACK")
                if isinstance(error, sqlite3.OperationalError) and "is full" in str(error):
                    raise Refused(507, "there is no room for more records") from None
                if isinstance(error, UnicodeEncodeError):
                    raise Refused(400, "the text is not valid") from None
                raise
            db.execute("COMMIT")
        except sqlite3.OperationalError as error:
            raise _busy(error) from None
        finally:
            db.close()

    @contextlib.contextmanager
    def _read(self):
        db = self._connect()
        try:
            if self._other_version(db):
                with self._write():
                    pass
            db.execute("BEGIN")                                # all that is read here is of one moment
            yield db
        except UnicodeEncodeError:
            raise Refused(400, "the text is not valid") from None
        except sqlite3.OperationalError as error:
            raise _busy(error) from None
        finally:
            db.close()

    @staticmethod
    def _count(db, org_id, size):
        db.execute("UPDATE kit_orgs SET used = max(0, used + ?) WHERE id = ?", (size, org_id))

    def _room(self, db, org_id=None):
        """Refuses what takes more room, when the organisation or the whole product has filled its part. Signing in, deleting and
        what makes a record smaller by more than its line in the log go on."""
        pages, free, most = (db.execute("PRAGMA " + p).fetchone()[0] for p in ("page_count", "freelist_count", "max_page_count"))
        used = db.execute("SELECT used FROM kit_orgs WHERE id = ?", (org_id,)).fetchone()
        if pages - free > most * FOR_RECORDS or used and used["used"] > MAX_ORG_RECORDS:
            raise Refused(507, "there is no room for more: delete some records first (the activity log stays, and takes a part of the room)")

    # ---- passwords, sessions, limits
    def _hash(self, password, salt=None, n=2 ** 16, r=8, p=1):
        salt = salt or os.urandom(16)
        with self._hashing:
            key = hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, dklen=64, maxmem=128 * 1024 * 1024)
        return f"scrypt${n}${r}${p}${salt.hex()}${key.hex()}"

    def _matches(self, password, stored):
        _, n, r, p, salt, _ = stored.split("$")
        return hmac.compare_digest(self._hash(password, bytes.fromhex(salt), int(n), int(r), int(p)), stored)

    @staticmethod
    def _digest(token):
        return hashlib.sha256(token.encode()).hexdigest()

    def _limit(self, key, most, seconds):
        now = time.monotonic()
        with self._limits_lock:
            if len(self._limits) > 10000:                      # old keys go first; the table never grows without end
                for old in [k for k, seen in self._limits.items() if not seen or now - seen[-1] > 3600]:
                    del self._limits[old]
            seen = self._limits[key]
            while seen and now - seen[0] > seconds:
                seen.popleft()
            if len(seen) >= most:
                raise Refused(429, "too many attempts, try again later")
            seen.append(now)

    @staticmethod
    def client(headers, peer):
        """Who is asking. The forwarded address counts only behind a proxy this product trusts, read from the right."""
        given = os.environ.get("TRUSTED_PROXIES")
        trusted = [ipaddress.ip_network(x.strip()) for x in
                   (given.split(",") if given else ["127.0.0.1/32", "::1/128", *_gateways()]) if x.strip()]

        def ours(address):
            try:
                return any(ipaddress.ip_address(address) in network for network in trusted)
            except ValueError:
                return False
        if ours(peer):
            for hop in reversed([h.strip() for h in _header(headers, "X-Forwarded-For").split(",") if h.strip()]):
                if not ours(hop):
                    return hop
        return peer

    def user(self, headers):
        """The signed-in user as {"id", "email", "role", "org_id", "organization"}, or None."""
        session = self._session(headers)
        if session is None:
            return None
        with self._read() as db:
            return self._signed_in(db, session)

    def _session(self, headers):
        found = re.search(r"(?:^|;\s*)" + COOKIE + r"=([A-Za-z0-9_-]+)", _header(headers, "Cookie"))
        return self._digest(found.group(1)) if found and not _from_elsewhere(headers) else None

    def _signed_in(self, db, session):
        row = db.execute("SELECT u.id, u.email, u.role, u.org_id, o.name AS organization FROM kit_sessions s "
                         "JOIN kit_users u ON u.id = s.user_id JOIN kit_orgs o ON o.id = u.org_id "
                         "WHERE s.token = ? AND s.expires_at > ?", (session, time.time())).fetchone()
        return dict(row) if row and row["role"] in self.roles else None

    def _still(self, db, user, admin=False):
        """The user as they are now, in the transaction of what they do: an admin may have removed them since the request began."""
        row = db.execute("SELECT role FROM kit_users WHERE id = ? AND org_id = ?", (user["id"], user["org_id"])).fetchone()
        if row is None or row["role"] not in self.roles:
            raise Refused(401, "sign in first")
        if admin and row["role"] != "admin":
            raise Refused(403, "only an admin of the organisation may do this")
        return {**user, "role": row["role"]}

    def _request(self):
        """The request that this thread answers now, or None before the first `handle`."""
        return getattr(_NOW, "request", None)

    def store(self, headers):
        """The records of the user of this request. For this request only: another one asks again."""
        now = getattr(_NOW, "headers", None)
        if now is None or (now is not headers if hasattr(headers, "get_all") else _header(now, "Cookie") != _header(headers, "Cookie")):
            raise RuntimeError("begin every do_GET, do_POST, do_PUT, do_PATCH and do_DELETE with: if kit.handle(self): return")
        session, user = self._session(headers), self.user(headers)
        if user is None:
            raise Refused(401, "sign in first")
        return Store(self, user, _OF_THE_KIT, session)

    # ---- files
    def _may_upload(self, user):
        given = self.roles[user["role"]]
        if not any(c.kind == "file" and (given == "*" or given.get(table, set()) & {"create", "update"})
                   for table, columns in self.tables.items() for c in columns.values()):
            raise Refused(403, "your role may not add files here")

    @staticmethod
    def _files_room(db, org_id, size, coming=(0, 0)):
        """Refuses a file for which there is no room. `coming`: bytes on their way to the product, and to the organisation."""
        for most, clause, given, whose, more in ((MAX_ALL_FILES, "", (), "of this product", coming[0]),
                                                 (MAX_ORG_FILES, " WHERE org_id = ?", (org_id,), "of your organisation", coming[1])):
            if db.execute("SELECT coalesce(sum(max(size, 4096)), 0) FROM kit_files" + clause, given).fetchone()[0] + size + more > most:
                raise Refused(507, f"the files {whose} take all the room there is: delete some first")

    def _upload(self, user, body):
        """A file of the signed-in user, not yet in a record."""
        name, data = body.get("name"), body.get("data")
        if not isinstance(name, str) or not isinstance(data, str) or not 1 <= len(name) <= 1000:
            raise Refused(400, "send {name, data}, the data in base64")
        name = re.sub(r"[\x00-\x1f\x7f\u200e\u200f\u202a-\u202e\u2066-\u2069]", "", re.split(r"[/\\]", name)[-1])[-150:].strip(" .")
        try:
            content = base64.b64decode(data.partition(",")[2] if data.startswith("data:") else data, validate=True)
        except (binascii.Error, ValueError):
            raise Refused(400, "the data is not base64") from None
        if len(content) > MAX_FILE:
            raise Refused(413, f"a file has {MAX_FILE // 1_000_000} MB at most")
        kind = _kind(name, content)
        file_id, now = secrets.token_hex(16), time.time()
        path = os.path.join(self._files, file_id)
        try:
            with self._write() as db:
                self._may_upload(self._still(db, user))
                self._room(db, user["org_id"])
                unused = self._forget(db, "held_by IS NULL AND created_at < ?", (now - UNUSED_SECONDS,))
                self._files_room(db, user["org_id"], len(content))
                db.execute("INSERT INTO kit_files VALUES(?, ?, ?, ?, ?, ?, ?, NULL, NULL)",
                           (file_id, user["org_id"], user["id"], name, kind, len(content), now))
                with open(path, "xb") as out:
                    out.write(content)
                self._log(db, user, "uploaded a file", None, file_id)
        except BaseException as error:
            self._unlink([file_id])
            if isinstance(error, OSError):
                raise Refused(507, "there is no room for more files") from None
            raise
        self._unlink(unused)
        return 201, {"id": file_id, "name": name, "type": kind, "size": len(content)}, []

    def _file(self, db, user, file_id):
        """The row of a file this user may read: their own upload, or the file of a record their role may read."""
        row = db.execute("SELECT * FROM kit_files WHERE id = ? AND org_id = ?", (file_id, user["org_id"])).fetchone()
        given = self.roles[user["role"]]
        if row is None or not (row["user_id"] == user["id"] if row["held_by"] is None else
                               given == "*" or "read" in given.get(row["in_table"], ())):
            raise Refused(404, "no such file")
        return row

    def _download(self, user, file_id):
        with self._read() as db:
            row = self._file(db, self._still(db, user), file_id)
        try:
            content = open(os.path.join(self._files, row["id"]), "rb")          # sent in pieces and closed by `handle`
        except FileNotFoundError:
            raise Refused(404, "no such file") from None
        # A download, whatever is in it: no browser shows it as a page of this product or runs it.
        plain = re.sub(r"[^A-Za-z0-9._-]", "_", row["name"])
        return 200, content, [("Content-Type", row["kind"]), ("Content-Length", str(row["size"])), ("X-Content-Type-Options", "nosniff"),
                              ("Content-Security-Policy", "default-src 'none'; sandbox"),
                              ("Content-Disposition", f"attachment; filename=\"{plain}\"; filename*=UTF-8''"
                                                      + urllib.parse.quote(row["name"], safe=""))]

    def _remove_file(self, user, file_id):
        with self._write() as db:
            self._file(db, self._still(db, user), file_id)
            gone = self._forget(db, "id = ? AND held_by IS NULL", (file_id,))
            if not gone:
                raise Refused(409, "the file is in a record: change or delete the record")
            self._log(db, user, "deleted a file", None, file_id)
        self._unlink(gone)
        return 200, {"ok": True}, []

    @staticmethod
    def _forget(db, clause, given):
        """Takes files out of the database. Their ids: the files themselves go once the change is kept."""
        return [r["id"] for r in db.execute(f"DELETE FROM kit_files WHERE {clause} RETURNING id", given).fetchall()]

    def _unlink(self, file_ids):
        for file_id in file_ids:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(os.path.join(self._files, file_id))

    # ---- the activity log
    @staticmethod
    def _line(user, action, what=None, record_id=None, fields=()):
        """The room that a line of the log takes."""
        return LOG_LINE + sum(len((text or "").encode()) for text in (user["email"], action, what, record_id, ", ".join(fields)))

    @staticmethod
    def _log(db, user, action, what=None, record_id=None, fields=()):
        """One line, in the transaction of the change it tells about: both are kept, or neither. Lines are numbered in each
        organisation by itself, so the numbers tell nothing of the others."""
        Kit._count(db, user["org_id"], Kit._line(user, action, what, record_id, fields))
        db.execute("INSERT INTO kit_log(n, org_id, at, user_id, email, action, what, record_id, fields) "
                   "SELECT coalesce(max(n), 0) + 1, ?, ?, ?, ?, ?, ?, ?, ? FROM kit_log WHERE org_id = ?",
                   (user["org_id"], time.time(), user["id"], user["email"], action, what, record_id, ", ".join(fields), user["org_id"]))

    def _activity(self, user, query, most):
        """(newest first, at most `most` lines of the user's organisation; the number to ask `before` for more, or None)."""
        given = {k: v[0] for k, v in urllib.parse.parse_qs(query).items()}
        try:
            before, limit = int(given.get("before", 2 ** 62)), max(1, min(int(given.get("limit", most)), most))
            if not 0 <= before < 2 ** 63:
                raise ValueError
        except ValueError:
            raise Refused(400, "before and limit must be whole numbers") from None
        with self._read() as db:
            rows = [dict(r) for r in db.execute(
                "SELECT n, at, email, action, what, record_id, fields FROM kit_log WHERE org_id = ? AND n < ? ORDER BY n DESC LIMIT ?",
                (user["org_id"], before, limit + 1))]
        return rows[:limit], rows[limit - 1]["n"] if len(rows) > limit else None

    def _export(self, user, query):
        rows, more = self._activity(user, query, MAX_EXPORT)
        out = io.StringIO()
        table = csv.writer(out)
        table.writerow(["time (UTC)", "who", "action", "what", "record", "fields"])
        for r in rows:
            cells = [time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(r["at"])), r["email"], r["action"], r["what"], r["record_id"], r["fields"]]
            # A spreadsheet runs a cell that begins with one of these as a formula.
            table.writerow(["'" + c if c and c[0] in "=+-@\t\r" else c for c in cells])
        if more:
            table.writerow([f"there are older lines: ask for them with ?before={more}"])
        return 200, "\ufeff" + out.getvalue(), [("Content-Type", "text/csv; charset=utf-8"),
                                               ("Content-Disposition", 'attachment; filename="activity.csv"')]

    # ---- the /auth/ addresses
    def handle(self, request):
        """Answers an /auth/ request of an http.server handler. False: the address is not the kit's, nothing was read."""
        if getattr(_NOW, "headers", None) is not request.headers:
            _NOW.headers, _NOW.request = request.headers, object()
        if not request.path.startswith("/auth/"):
            return False
        extra, large, arrived, upload = [], False, None, object()
        try:
            if request.headers.get("Transfer-Encoding"):       # its length is not told: the rest would be read as another request
                raise Refused(411, "send the length of the request")
            user = self.user(request.headers) if request.command == "POST" and request.path == "/auth/files" else None
            if user:
                arrived = self._receive(request, user, upload)
                large = self._large.acquire(timeout=20)
                if not large:
                    raise Refused(429, "many files arrive now, try again in a minute")
                with self._limits_lock:                        # from here it is counted as a file that is stored
                    self._arriving[upload] = user["id"], user["org_id"], 0
            body = self._body(request, arrived)
            status, data, extra = self.auth(request.command, request.path, body, request.headers, request.client_address[0])
        except Refused as no:
            request.close_connection = True                    # what was not read stays
            status, data = no.status, {"error": str(no)}
        finally:
            body = None
            if arrived:
                arrived.close()
            with self._limits_lock:
                self._arriving.pop(upload, None)
            if large:
                self._large.release()
        saved = data if hasattr(data, "read") else None
        content = b"" if data is None or saved else (data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)).encode()
        request.send_response(status)
        kind = [] if saved or isinstance(data, str) else [("Content-Type", "application/json; charset=utf-8")]
        size = [] if saved else [("Content-Length", str(len(content)))]
        for name, value in [*kind, ("Cache-Control", "no-store"), *size, *extra]:
            request.send_header(name, value)
        request.end_headers()
        with saved or io.BytesIO(content) as out:
            if request.command != "HEAD":
                shutil.copyfileobj(out, request.wfile)
        return True

    @staticmethod
    def _drop(request, came=0):
        """Reads the rest of a request that is refused and keeps nothing of it: otherwise its sender would not get the answer."""
        with contextlib.suppress(ValueError, OSError):
            Kit._take(request, min(int(request.headers.get("Content-Length") or 0), 11_000_000) - came, DROP_SECONDS, len)

    @staticmethod
    def _take(request, size, seconds, keep):
        """Reads `size` bytes of the request and gives them to `keep` in pieces; TimeoutError when they do not come in time."""
        before, end = request.connection.gettimeout(), time.monotonic() + seconds
        try:
            while size > 0:
                request.connection.settimeout(max(0.01, min(30, end - time.monotonic())))
                piece = request.rfile.read1(min(size, 65536))
                if not piece or time.monotonic() > end:
                    raise TimeoutError
                keep(piece)
                size -= len(piece)
        finally:
            request.connection.settimeout(before)

    def _receive(self, request, user, upload):
        """The request of an upload, on the disk until its turn to be read comes: a slow sender keeps nobody else waiting. All
        that can be refused without the file is refused before it is read."""
        size = self._length(request, MAX_FILE * 4 // 3 + 10_000)
        try:
            self._may_upload(user)
            self._limit(("files", user["id"]), 30, 60)
            with self._limits_lock:
                if sum(user["id"] == u for u, _, _ in self._arriving.values()) >= 10:
                    raise Refused(429, "too many files at once: send them one after another")
                self._arriving[upload] = user["id"], user["org_id"], 0
            with self._read() as db, self._limits_lock:
                coming = [(o, n) for _, o, n in self._arriving.values()]
                self._files_room(db, user["org_id"], size * 3 // 4, (sum(n for _, n in coming), sum(n for o, n in coming if o == user["org_id"])))
                self._arriving[upload] = user["id"], user["org_id"], size
        except Refused:
            self._drop(request)
            raise
        out, came = None, 0

        def keep(piece):
            nonlocal came
            came += len(piece)
            out.write(piece)
        try:
            out = tempfile.SpooledTemporaryFile(65536, dir=self._files)       # it has no name, and is gone when it is closed
            self._take(request, size, RECEIVE_SECONDS, keep)
            out.seek(0)
            return out
        except BaseException as error:
            if out:
                with contextlib.suppress(OSError):             # a full disk refuses the rest of it again
                    out.close()
            if isinstance(error, TimeoutError):
                raise Refused(408, "the file did not arrive in time") from None
            if isinstance(error, OSError) and not isinstance(error, ConnectionError):
                self._drop(request, came)
                raise Refused(507, "there is no room for more files") from None
            raise

    @staticmethod
    def _length(request, most):
        try:
            size = int(request.headers.get("Content-Length") or 0)
            if size < 0:
                raise ValueError
        except ValueError:
            raise Refused(400, "the request must be a JSON object") from None
        if size > most:
            Kit._drop(request)
            raise Refused(413, "the request is too long" + (f": a file has {MAX_FILE // 1_000_000} MB at most" if most > MAX_BODY else ""))
        # A page of another site can send a form, but not JSON, without this server agreeing first.
        if size and (request.headers.get("Content-Type") or "").partition(";")[0].strip().lower() != "application/json":
            raise Refused(415, "send JSON, with Content-Type: application/json")
        return size

    @staticmethod
    def _body(request, arrived=None):
        """The JSON object of the request, or of an upload that has arrived."""
        if arrived:
            text = arrived.read()
            if sum(map(text.count, (b",", b"[", b"{"))) > 5000:        # {name, data} and no list of small things that fills the memory
                raise Refused(400, "send {name, data}, the data in base64")
        else:
            text = bytearray()
            try:
                Kit._take(request, Kit._length(request, MAX_BODY), DROP_SECONDS, text.extend)
            except TimeoutError:
                raise Refused(408, "the request did not arrive in time") from None
        try:
            return json.loads(text or b"{}")
        except (ValueError, RecursionError):                   # not JSON, or not UTF-8
            raise Refused(400, "the request must be a JSON object") from None

    def auth(self, method, path, body, headers, peer):
        """(status, data, extra response headers) for an /auth/ address, or None for any other path. The data is sent as JSON;
        None is an empty answer; a text or an open file is sent as it is (its Content-Type is in the headers)."""
        if not path.startswith("/auth/"):
            return None
        path, _, query = path.partition("?")
        path = path.rstrip("/")
        body = body if isinstance(body, dict) else {}
        member = re.fullmatch(r"/auth/members/([0-9a-f]{32})", path)
        file = re.fullmatch(r"/auth/files/([0-9a-f]{32})", path)
        invitation = re.fullmatch(r"/auth/invitations/([0-9a-f]{64})", path)
        try:
            if method != "GET" and _from_elsewhere(headers):
                raise Refused(403, "this request came from another site")
            if method == "POST" and path in ("/auth/signup", "/auth/login"):
                self._limit((path, self.client(headers, peer)), 5, 60)
                return self._signup(body) if path == "/auth/signup" else self._login(body, headers)
            if method == "POST" and path == "/auth/logout":
                self._end_session(headers)
                return 204, None, [("Set-Cookie", _cookie("", 0))]
            user = self.user(headers)
            if user is None:
                raise Refused(401, "sign in first")
            if (method, path) == ("GET", "/auth/me"):
                return 200, user, []
            if (method, path) == ("POST", "/auth/password"):
                return self._change_password(user, body)
            if (method, path) == ("POST", "/auth/files"):
                return self._upload(user, body)
            if file and method == "GET":
                return self._download(user, file.group(1))
            if file and method == "DELETE":
                return self._remove_file(user, file.group(1))
            if user["role"] != "admin":
                raise Refused(403, "only an admin of the organisation may do this")
            if (method, path) == ("GET", "/auth/members"):
                with self._read() as db:
                    return 200, [dict(r) for r in db.execute(
                        "SELECT id, email, role FROM kit_users WHERE org_id = ? ORDER BY created_at", (user["org_id"],))], []
            if (method, path) == ("GET", "/auth/activity"):
                rows, more = self._activity(user, query, 200)
                return 200, {"rows": rows, "before": more}, []
            if (method, path) == ("GET", "/auth/activity.csv"):
                return self._export(user, query)
            if (method, path) == ("POST", "/auth/invitations"):
                return self._invite(user, body)
            if (method, path) == ("GET", "/auth/invitations"):
                with self._read() as db:
                    return 200, [dict(r) for r in db.execute(
                        "SELECT i.code AS id, i.role, i.expires_at, u.email AS by FROM kit_invitations i JOIN kit_users u ON u.id = i.user_id "
                        "WHERE i.org_id = ? AND i.expires_at > ? ORDER BY i.expires_at DESC", (user["org_id"], time.time()))], []
            if invitation and method == "DELETE":
                return self._cancel(user, invitation.group(1))
            if member and method in ("PATCH", "DELETE"):
                return self._change_member(user, member.group(1), None if method == "DELETE" else self._role(body))
            raise Refused(404, "no such address")
        except Refused as no:
            return no.status, {"error": str(no)}, [("Retry-After", "60")] if no.status == 429 else []
        except UnicodeEncodeError:
            return 400, {"error": "the text is not valid"}, []

    def _role(self, body):
        if body.get("role") not in self.roles:
            raise Refused(400, "role must be one of: " + ", ".join(self.roles))
        return body["role"]

    @staticmethod
    def _password(body, key="password"):
        value = body.get(key)
        if not isinstance(value, str) or not 8 <= len(value) <= 200:
            raise Refused(400, f"{key} must have 8 to 200 characters")
        return value

    def _signup(self, body):
        email = str(body.get("email") or "").strip().lower()
        if len(email) > 254 or not _EMAIL.fullmatch(email):
            raise Refused(400, "email is not valid")
        password = self._password(body)
        code, name = body.get("invitation"), str(body.get("organization") or "").strip()
        if not code and not 1 <= len(name) <= 200:
            raise Refused(400, "organization is required (or an invitation code)")
        stored, now, user_id = self._hash(password), time.time(), secrets.token_hex(16)
        with self._write() as db:
            if db.execute("SELECT 1 FROM kit_users WHERE email = ?", (email,)).fetchone():
                raise Refused(409, "this email already has an account")
            if code:
                row = db.execute("DELETE FROM kit_invitations WHERE code = ? AND expires_at > ? RETURNING org_id, role",
                                 (self._digest(str(code)), now)).fetchone()
                if row is None:
                    raise Refused(400, "the invitation is not valid or has expired")
                org_id, role = row["org_id"], row["role"]
            else:
                self._room(db)
                org_id, role = secrets.token_hex(16), "admin"
                db.execute("INSERT INTO kit_orgs(id, name, created_at) VALUES(?, ?, ?)", (org_id, name, now))
            db.execute("INSERT INTO kit_users VALUES(?, ?, ?, ?, ?, ?)", (user_id, org_id, email, stored, role, now))
            user = {"id": user_id, "email": email, "role": role, "org_id": org_id}
            self._log(db, user, "joined" if code else "opened the organisation")
            token = self._start_session(db, user_id)
        return 201, user, [("Set-Cookie", _cookie(token))]

    def _login(self, body, headers):
        email, password = str(body.get("email") or "").strip().lower(), body.get("password")
        if len(email) > 254:                                   # nobody's; and it would be kept in memory by the limit
            raise Refused(401, "wrong email or password")
        self._limit(("account", email), 20, 3600)
        with self._read() as db:
            row = db.execute("SELECT id, email, role, org_id, password FROM kit_users WHERE email = ?", (email,)).fetchone()
        good = isinstance(password, str) and len(password) <= 200 and \
            self._matches(password, row["password"] if row else self._nobody)
        if not (row and good):
            if row:
                with self._write() as db:
                    self._log(db, row, "failed to sign in")
            raise Refused(401, "wrong email or password")
        self._end_session(headers)
        with self._write() as db:
            if not db.execute("SELECT 1 FROM kit_users WHERE id = ? AND password = ?", (row["id"], row["password"])).fetchone():
                raise Refused(401, "wrong email or password")  # removed, or a new password, while this one was checked
            self._log(db, row, "signed in")
            token = self._start_session(db, row["id"])
        return 200, {k: row[k] for k in ("id", "email", "role", "org_id")}, [("Set-Cookie", _cookie(token))]

    def _start_session(self, db, user_id):
        token, now = secrets.token_urlsafe(32), time.time()
        db.execute("DELETE FROM kit_sessions WHERE expires_at <= ?", (now,))
        db.execute("INSERT INTO kit_sessions VALUES(?, ?, ?)", (self._digest(token), user_id, now + SESSION_SECONDS))
        return token

    def _end_session(self, headers):
        found = re.search(r"(?:^|;\s*)" + COOKIE + r"=([A-Za-z0-9_-]+)", _header(headers, "Cookie"))
        if found:
            with self._write() as db:
                db.execute("DELETE FROM kit_sessions WHERE token = ?", (self._digest(found.group(1)),))

    def _change_password(self, user, body):
        self._limit(("account", user["email"]), 20, 3600)
        new = self._password(body, "new_password")
        with self._read() as db:
            stored = db.execute("SELECT password FROM kit_users WHERE id = ?", (user["id"],)).fetchone()
        old = body.get("password")
        if stored is None:
            raise Refused(401, "sign in first")
        if not isinstance(old, str) or len(old) > 200 or not self._matches(old, stored["password"]):
            raise Refused(403, "the current password is wrong")
        new = self._hash(new)
        with self._write() as db:
            if db.execute("UPDATE kit_users SET password = ? WHERE id = ? AND password = ?",
                          (new, user["id"], stored["password"])).rowcount != 1:
                raise Refused(401, "sign in first")            # removed, or a new password, while this one was checked
            db.execute("DELETE FROM kit_sessions WHERE user_id = ?", (user["id"],))
            self._log(db, user, "changed their password")
            token = self._start_session(db, user["id"])
        return 200, {"ok": True}, [("Set-Cookie", _cookie(token))]

    def _invite(self, user, body):
        role, code = self._role(body), secrets.token_urlsafe(24)
        with self._write() as db:
            db.execute("DELETE FROM kit_invitations WHERE expires_at <= ?", (time.time(),))
            self._still(db, user, admin=True)
            self._room(db, user["org_id"])
            if db.execute("SELECT count(*) FROM kit_invitations WHERE org_id = ?", (user["org_id"],)).fetchone()[0] >= MAX_INVITATIONS:
                raise Refused(409, "too many open invitations: cancel some first")
            db.execute("INSERT INTO kit_invitations VALUES(?, ?, ?, ?, ?)",
                       (self._digest(code), user["org_id"], role, time.time() + INVITATION_SECONDS, user["id"]))
            self._log(db, user, "invited", role)
        return 201, {"invitation": code, "role": role}, []

    def _cancel(self, user, code):
        with self._write() as db:
            self._still(db, user, admin=True)
            row = db.execute("DELETE FROM kit_invitations WHERE code = ? AND org_id = ? RETURNING role", (code, user["org_id"])).fetchone()
            if row is None:
                raise Refused(404, "no such invitation")
            self._log(db, user, "cancelled an invitation", row["role"])
        return 200, {"ok": True}, []

    def _change_member(self, user, member_id, role):
        with self._write() as db:
            self._still(db, user, admin=True)
            row = db.execute("SELECT role, email FROM kit_users WHERE id = ? AND org_id = ?", (member_id, user["org_id"])).fetchone()
            if row is None:
                raise Refused(404, "no such member")
            admins = db.execute("SELECT count(*) FROM kit_users WHERE org_id = ? AND role = 'admin'", (user["org_id"],)).fetchone()[0]
            if row["role"] == "admin" and role != "admin" and admins == 1:
                raise Refused(409, "an organisation keeps at least one admin")
            if role is None:
                db.execute("DELETE FROM kit_users WHERE id = ? AND org_id = ?", (member_id, user["org_id"]))
                self._log(db, user, "removed a member", row["email"], member_id)
            else:
                self._room(db, user["org_id"])
                db.execute("UPDATE kit_users SET role = ? WHERE id = ? AND org_id = ?", (role, member_id, user["org_id"]))
                if role != "admin":                            # what they invited goes with the right to invite
                    db.execute("DELETE FROM kit_invitations WHERE user_id = ?", (member_id,))
                self._log(db, user, "gave the role " + role, row["email"], member_id)
        return 200, {"ok": True}, []


_OF_THE_KIT = object()


class Store(_Whole):
    """The records of one organisation, as far as the role of its signed-in user allows. Only kit.store(headers) makes one."""

    def __init__(self, kit, user, made=None, session=None):
        if made is not _OF_THE_KIT:                            # `user` would be whatever the product writes
            raise TypeError("a Store is made by kit.store(self.headers), for the user who is signed in")
        self._kit, self._user, self.user = kit, user, dict(user)       # `user` is for the product to show: changing it opens nothing
        self._session, self._request = session, kit._request()

    @contextlib.contextmanager
    def _open(self, write=False):
        """The database, for this request and with the user as they are at this moment: signed out, removed or given another role since
        the request began, what they do now goes by that."""
        if self._kit._request() is not self._request:
            raise RuntimeError("a store is for one request, in the thread that answers it: call kit.store(self.headers) in each and do not keep it")
        with self._kit._write() if write else self._kit._read() as db:
            self._user = self._kit._signed_in(db, self._session)
            if self._user is None:
                raise Refused(401, "sign in first")
            yield db

    def _may(self, action, table):
        if table not in self._kit.tables:
            raise ValueError(f"{table!r} is not a table of this product")
        given = self._kit.roles[self._user["role"]]
        if given != "*" and action not in given.get(table, ()):
            raise Refused(403, f"your role may not {action} {table}")
        return self._kit.tables[table]

    def _values(self, db, columns, data, whole):
        if not isinstance(data, dict):
            raise Refused(400, "the data must be an object")
        unknown = [k for k in data if k not in columns]
        if unknown:
            raise Refused(400, "unknown field: " + ", ".join(map(str, unknown))[:200])
        out = {}
        for name, column in columns.items():
            if whole or name in data:
                out[name] = column.read(data.get(name))
                if column.target and out[name] is not None and not self._row(db, column.target, out[name]):
                    raise Refused(404, f"{name}: no such record")
        return out

    def _hold(self, db, table, record_id, values, before=None):
        """The record takes the files in `values`: new uploads of this user. Those it no longer holds are forgotten (their ids)."""
        columns = [c for c in self._kit.tables[table].values() if c.kind == "file"]
        for c in columns:
            file_id = values.get(c.name)
            if file_id is not None and file_id != (before or {}).get(c.name) and db.execute(
                    "UPDATE kit_files SET in_table = ?, held_by = ? WHERE id = ? AND org_id = ? AND user_id = ? AND held_by IS NULL",
                    (table, record_id, file_id, self._user["org_id"], self._user["id"])).rowcount != 1:
                raise Refused(404, f"{c.name}: no such new file")
        gone = [before[c.name] for c in columns if before and c.name in values and values[c.name] != before[c.name]]
        return [x for old in gone if old for x in self._kit._forget(db, "id = ? AND held_by = ?", (old, record_id))]

    def _row(self, db, table, record_id):
        return db.execute(f'SELECT * FROM "{table}" WHERE id = ? AND org_id = ?', (str(record_id), self._user["org_id"])).fetchone()

    def _found(self, db, table, record_id):
        row = self._row(db, table, record_id)
        if row is None:
            raise Refused(404, "no such record")
        return self._shown(table, row)

    def _shown(self, table, row):
        columns = self._kit.tables[table]
        return {k: bool(row[k]) if k in columns and columns[k].kind == "bool" and row[k] is not None else row[k]
                for k in ("id", "created_at", "updated_at", *columns)}

    def _seen(self, table, record):
        """What an update or a delete answers: the record, to a role that may read it."""
        given = self._kit.roles[self._user["role"]]
        return record if given == "*" or "read" in given.get(table, ()) else {"id": record["id"]}

    @staticmethod
    def _size(values):
        return sum(len(v.encode()) if isinstance(v, str) else 8 for v in values.values() if v is not None)

    def create(self, table, data):
        now, record_id = time.time(), secrets.token_hex(16)
        with self._open(write=True) as db:
            columns = self._may("create", table)
            self._kit._room(db, self._user["org_id"])
            values = self._values(db, columns, data, True)
            self._kit._count(db, self._user["org_id"], 300 + self._size(values))
            names = ["id", "org_id", "created_at", "updated_at", *values]
            db.execute(f'INSERT INTO "{table}"({", ".join(chr(34) + n + chr(34) for n in names)}) '
                       f'VALUES({", ".join("?" * len(names))})', (record_id, self._user["org_id"], now, now, *values.values()))
            self._hold(db, table, record_id, values)
            self._kit._log(db, self._user, "created", table, record_id, [k for k, v in values.items() if v is not None])
            return self._found(db, table, record_id)

    def get(self, table, record_id):
        with self._open() as db:
            self._may("read", table)
            return self._found(db, table, record_id)

    def file(self, file_id):
        """The name, type and size of a file of a record, to show beside its link /auth/files/<id>."""
        with self._open() as db:
            row = self._kit._file(db, self._user, str(file_id))
        return {"id": row["id"], "name": row["name"], "type": row["kind"], "size": row["size"]}

    def list(self, table, where=None, *, limit=100, offset=0):
        """Newest first. `where` is {field: exact value}; at most 1000 rows a call."""
        limit, offset = max(1, min(int(limit), MAX_ROWS)), max(0, int(offset))
        return [self._shown(table, r) for r in self._select("*", table, where, " ORDER BY created_at DESC, id LIMIT ? OFFSET ?", limit, offset)]

    def count(self, table, where=None):
        """How many records of the organisation fit `where`."""
        return self._select("count(*)", table, where)[0][0]

    def sum(self, table, field, where=None):
        """The sum of an integer or real field over the records that fit `where`; 0 when there are none."""
        if getattr(self._may("read", table).get(field), "kind", None) not in ("integer", "real"):
            raise ValueError(f"{field!r} is not an integer or real field of {table}")
        try:
            return self._select(f'coalesce(sum("{field}"), 0)', table, where)[0][0]
        except sqlite3.OperationalError:                       # whole numbers whose sum is too long to be exact
            return self._select(f'total("{field}")', table, where)[0][0]

    def _select(self, what, table, where, more="", *given):
        with self._open() as db:
            columns = self._may("read", table)
            values = {k: columns[k].read(v) if k in columns else None for k, v in (where or {}).items()}
            if any(k not in columns for k in values):
                raise Refused(400, "unknown field in the filter")
            clause = "".join(f' AND "{k}" IS ?' for k in values)
            return db.execute(f'SELECT {what} FROM "{table}" WHERE org_id = ?{clause}{more}', (self._user["org_id"], *values.values(), *given)).fetchall()

    def update(self, table, record_id, data):
        with self._open(write=True) as db:
            columns = self._may("update", table)
            before = self._found(db, table, record_id)
            values = self._values(db, columns, data, False)
            if all(v == before[k] and type(v) is type(before[k]) or isinstance(before[k], bool) and v == before[k] for k, v in values.items()):
                return self._seen(table, before)               # nothing to write, and no line in the log that says so
            more, changed = self._size(values) - self._size({k: before[k] for k in values}), [k for k, v in values.items() if v != before[k]]
            if more + self._kit._line(self._user, "changed", table, record_id, changed) >= 0:         # what it takes with its line in the log
                self._kit._room(db, self._user["org_id"])
            self._kit._count(db, self._user["org_id"], more)
            sets = "".join(f'"{k}" = ?, ' for k in values)
            db.execute(f'UPDATE "{table}" SET {sets}updated_at = ? WHERE id = ? AND org_id = ?',
                       (*values.values(), time.time(), str(record_id), self._user["org_id"]))
            gone = self._hold(db, table, record_id, values, before)
            self._kit._log(db, self._user, "changed", table, record_id, changed)
            after = self._found(db, table, record_id)
        self._kit._unlink(gone)
        return self._seen(table, after)

    def delete(self, table, record_id):
        with self._open(write=True) as db:
            self._may("delete", table)
            gone, row = self._found(db, table, record_id), dict(self._row(db, table, record_id))
            for other, columns in self._kit.tables.items():
                for column in columns.values():
                    if column.target == table and db.execute(
                            f'SELECT 1 FROM "{other}" WHERE org_id = ? AND "{column.name}" = ? LIMIT 1',
                            (self._user["org_id"], str(record_id))).fetchone():
                        raise Refused(409, f"records in {other} still point to it")
            db.execute(f'DELETE FROM "{table}" WHERE id = ? AND org_id = ?', (str(record_id), self._user["org_id"]))
            files = self._kit._forget(db, "in_table = ? AND held_by = ?", (table, str(record_id)))
            self._kit._log(db, self._user, "deleted", table, record_id)
            self._kit._count(db, self._user["org_id"], -300 - self._size({k: v for k, v in row.items() if k not in _OWN}))
        self._kit._unlink(files)
        return self._seen(table, gone)


def _office(content):
    """What a package of Office holds: "word", "xl", "ppt", or None."""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as package:
            names = package.namelist()
    except (zipfile.BadZipFile, ValueError, NotImplementedError):
        return None
    if "[Content_Types].xml" not in names or any("vbaproject" in n.lower() for n in names):
        return None
    return next((d for d in ("word", "xl", "ppt") if any(n.startswith(d + "/") for n in names)), None)


def _is_text(content):
    try:
        return "\x00" not in content.decode("utf-8")
    except UnicodeDecodeError:
        return False


_OFFICE = "application/vnd.openxmlformats-officedocument."
_KINDS = {                                                     # ending: (type, is the content really that)
    "pdf": ("application/pdf", lambda c: c.startswith(b"%PDF-")),
    "png": ("image/png", lambda c: c.startswith(b"\x89PNG\r\n\x1a\n")),
    "jpg": ("image/jpeg", lambda c: c.startswith(b"\xff\xd8\xff")),
    "gif": ("image/gif", lambda c: c.startswith((b"GIF87a", b"GIF89a"))),
    "webp": ("image/webp", lambda c: c[:4] == b"RIFF" and c[8:12] == b"WEBP"),
    "docx": (_OFFICE + "wordprocessingml.document", lambda c: _office(c) == "word"),
    "xlsx": (_OFFICE + "spreadsheetml.sheet", lambda c: _office(c) == "xl"),
    "pptx": (_OFFICE + "presentationml.presentation", lambda c: _office(c) == "ppt"),
    "txt": ("text/plain; charset=utf-8", _is_text),
    "csv": ("text/csv; charset=utf-8", _is_text),
}
_KINDS["jpeg"] = _KINDS["jpg"]


def _kind(name, content):
    ending = name.rpartition(".")[2].lower()
    if "." not in name or ending not in _KINDS:
        raise Refused(415, "these files are taken: " + ", ".join(_KINDS))
    kind, really = _KINDS[ending]
    if not really(content):
        raise Refused(415, f"what is in the file is not {ending}" + (" in UTF-8" if ending in ("txt", "csv") else ""))
    return kind


def _gateways(table="/proc/net/route"):
    """The default gateway of this machine. In a container every visitor arrives from it, through the host's proxy."""
    try:
        with open(table) as lines:
            rows = [line.split() for line in lines][1:]
    except OSError:                                            # not Linux
        return []
    return [str(ipaddress.ip_address(bytes.fromhex(r[2])[::-1])) for r in rows if r[1] == "00000000" and r[2] != "00000000"]


def _header(headers, name):
    """A request header whatever holds them: a dict, or the server's own headers object. Repeated ones are joined."""
    many = getattr(headers, "get_all", None)
    if many:
        return ", ".join(many(name) or []) if name != "Cookie" else "; ".join(many(name) or [])
    return next((str(v or "") for k, v in headers.items() if k.lower() == name.lower()), "")


def _from_elsewhere(headers):
    """Did a page of another site, or of another product beside this one, send this? A link that was followed did not."""
    return _header(headers, "Sec-Fetch-Site").lower() in ("cross-site", "same-site") and (
        _header(headers, "Sec-Fetch-Mode").lower() != "navigate" or bool(_header(headers, "Origin")))


def _cookie(token, seconds=SESSION_SECONDS):
    return f"{COOKIE}={token}; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age={seconds}"
