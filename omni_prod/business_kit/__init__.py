"""A tested kit of users, organisations and permissions, placed in the business systems 148AI builds (E07 stage 3).

OMNI_BUSINESS_KIT = off | owner | on, default off (`owner`: the owner's account only); any other value raises. Off, a build is byte for byte what it was. On, in a
build whose approved text asks for separate organisations, for staff permissions or for uploaded files:
  * the generator is told how to use the kit (one requirement in the spec), instead of writing sign-in again each time;
  * `business_kit.py` is put in the product after generation and after every repair, always these exact bytes;
  * a product that does not use it, or opens the database around it, fails its round with the reason;
  * uploaded files are kept in the product's own folder, so a request for them needs no storage service (stage 5);
  * the behavioural acceptance signs in as a browser does. The kit's cookie is `Secure`, and the standard library's
    client does not send such a cookie to http://127.0.0.1, so a correct product would fail.

The kit extends the sign-in rules of flag site_auth_v2 (same cookie, hashing, limits and addresses), and passes its
checks. It has no password reset: products cannot send e-mail.
"""
from __future__ import annotations

import ast
import contextlib
import json
from dataclasses import replace
import logging
import re
from pathlib import Path

FLAG = 'OMNI_BUSINESS_KIT'
FILE = 'business_kit.py'
SOURCE = Path(__file__).with_name(FILE).read_text(encoding='utf-8')
TITLE = 'Users, organisations, permissions and organisation-only records for this product.'       # how every version of the file begins
REQUIREMENT = 'BUSINESS-KIT'
FILES = 'uploaded files in the folder of the generated app'
ACCEPTANCE_PREFIX = 'business-kit:'
PERMISSION_WORDS = ('permissions', 'user roles', 'role-based', 'access control', 'הרשאות', 'הרשאה', 'ניהול משתמשים',
                    'תפקידי משתמשים')
_DATABASES = frozenset({'sqlite3', 'dbm', 'shelve'})
_SCREENS = ('.py', '.html', '.js', '.mjs', '.jsx', '.ts', '.tsx')
_LOG = logging.getLogger(__name__)

RULE = (
    f'Users, organisations and permissions come from {FILE}. The platform puts this file beside the server code: import it, '
    'never write, change or copy it, and never open its database or its files. The product keeps nothing by itself: no record in a '
    'variable, in a file or in another database, because it would be lost at a restart or seen by every organisation. The platform runs the '
    'product and checks this: what was created must be in the kit and nowhere else (a log of requests is a file named *.log, with no text of a '
    'record in it), the product is stopped and started and still shows it, a visitor who is not signed in gets 401, and each '
    'role is refused what `roles` does not give it. A record holds no list: the lines of an order are a table of their own, with a `ref` to '
    'the order. The plan needs a data_create step of a product address and a GET that reads it back. '
    'Every text that a user wrote (names, e-mails, the activity log) is put in a page with textContent or escaped. Its manual:\n'
    + ast.get_docstring(ast.parse(SOURCE)) + '\n'
    'Addresses it answers under /auth/ (always send Content-Type: application/json): POST signup {email, password, organization} '
    '-> 201 and a session, or {email, password, invitation} to join; POST login {email, password}; POST logout -> 204; GET me; POST password '
    '{password, new_password}; for an admin GET members, POST invitations {role} -> {invitation}, GET invitations, '
    'DELETE invitations/<id>, PATCH members/<id> {role}, DELETE members/<id>, GET activity?before=<n> -> {rows: [{n, at, email, action, what, record_id, fields}], before: <n or null>}, '
    'and GET activity.csv, the same as a file. Give the admin a screen of the activity log that reads /auth/activity, with a '
    'link to the file and a button for older lines. Files, when the product has them: POST files {name, data: <the file in base64>}, one after another -> 201 '
    '{id, name, type, size}, then save the id in a `file` field of a record with store.create or store.update; the link to download is '
    '/auth/files/<id>; DELETE files/<id> only before it is in a record. A picture is shown with <img src="/auth/files/<id>">. '
    f'Taken: pdf, png, jpg, gif, webp, docx, xlsx, pptx, txt, csv. A password has 8 characters or more. At most 5 sign-ups and 5 logins a minute from one address. '
    'Record ids are strings; times are seconds since 1970. In web_saas_acceptance each persona signs up first, then logs in.')


def held(repository) -> bool:
    """Is the kit in this product? A file of the product's own may have the same name."""
    text = (repository or {}).get(FILE)
    return isinstance(text, str) and TITLE in text[:200]


def enabled(account_id=None) -> bool:
    from ..feature_flags import owner_or_all
    return owner_or_all(FLAG, account_id)


# Appended to the acceptance runner, inside the sandbox. A browser sends a `Secure` cookie to http://127.0.0.1; the standard
# library's client does not. The runner of flag site_auth_v2 has this too, but that file belongs to its flag alone.
_BROWSER_SESSION = '''

class _BrowserCookies(http.cookiejar.DefaultCookiePolicy):
    def return_ok_secure(self, cookie, request):
        return urlparse(request.full_url).hostname in ("127.0.0.1", "localhost") or super().return_ok_secure(cookie, request)


class BrowserSession(UrllibSessionTransport):
    def __init__(self):
        self._opener = same_origin_opener(urlrequest.HTTPCookieProcessor(http.cookiejar.CookieJar(policy=_BrowserCookies())))
'''


def browser_sign_in(runner_source: str, script: str) -> tuple[str, str]:
    """The acceptance runner and script with a client that keeps the kit's cookie (flag site_auth_v2 brings its own)."""
    if 'mod.HardenedAcceptanceRunner(' in script:
        return runner_source, script
    start = 'mod.WebSaaSAcceptanceRunner('
    if script.count(start) != 1:
        raise RuntimeError('the acceptance script changed: the kit\'s sign-in has no place to run')
    return runner_source + _BROWSER_SESSION, script.replace(start, start + 'transport=mod.BrowserSession(), ')


def applies(contract) -> tuple[bool, str]:
    """(does this build get the kit, the reason), from the approved contract only."""
    from ..product_architect import content_only_approved
    from ..vocabulary import UPLOAD_WORDS
    from ..web_saas_acceptance import _has_any, _no_login
    from ..web_saas_tenant_isolation import organisations_required
    from ..intake.contract import strip_negated
    from ..product_architect import _negated_by_line
    prompt = str((contract or {}).get('prompt') or '')
    if not prompt:
        return False, 'no approved text'
    asked = _negated_by_line(prompt, strip_negated)            # "no attachments" does not ask for them
    if content_only_approved(prompt):
        return False, 'content_only_site'
    if _no_login(contract):
        return False, 'no sign-in was approved'
    if organisations_required(contract):
        return True, 'separate organisations'
    if _has_any(asked.casefold(), UPLOAD_WORDS):
        return True, 'files that its users upload'
    return (True, 'permissions') if _has_any(asked, PERMISSION_WORDS) else (False, 'neither organisations nor permissions')


_CHANGES = frozenset({'update', 'pop', 'popitem', 'setdefault', 'clear', '__setitem__', '__delitem__'})


def _written_once(tree) -> dict:
    """{name: its value} for the names of a file that are given a value once, at the top, and that no line changes later."""
    def root(node):
        while isinstance(node, (ast.Subscript, ast.Attribute)):
            node = node.value
        return node.id if isinstance(node, ast.Name) else None
    top = {}
    for n in tree.body:
        if isinstance(n, (ast.Assign, ast.AnnAssign)):
            for t in n.targets if isinstance(n, ast.Assign) else [n.target]:
                if isinstance(t, ast.Name):
                    top[t.id] = n.value
    stored, changed = [], set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load):
            stored.append(n.id)
        elif isinstance(n, (ast.Subscript, ast.Attribute)) and not isinstance(n.ctx, ast.Load):
            changed.add(root(n))
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in _CHANGES:
            changed.add(root(n.func))
    return {name: value for name, value in top.items() if stored.count(name) == 1 and name not in changed}


def declared_roles(repository: dict) -> dict:
    """{role: '*' or {table: [actions]}} as the product writes them; {} when they cannot be read (`check` refuses that product)."""
    found = _declared(repository)
    return found['given'] if found else {}


def _product_files(repository: dict) -> dict:
    """{path: its tree} of the Python files that the product runs: all but its tests, and a test file too when one of them imports it."""
    trees = {}
    for path, text in repository.items():
        if path != FILE and path.endswith('.py') and isinstance(text, str):
            with contextlib.suppress(SyntaxError):         # reported by the build's own compile check
                trees[path] = ast.parse(text)
    from ..repair_contracts import _TEST_FILE
    runs = [p for p in trees if not _TEST_FILE.search(p) and not p.endswith('_test.py')]
    for path in runs:                                      # grows while it is read
        for name in _modules(trees[path], path):
            runs += [p for p in (name + '.py', name + '/__init__.py') if p in trees and p not in runs]
    return {p: trees[p] for p in sorted(runs)}


def _modules(tree, path: str) -> set[str]:
    """What this file imports, as paths in the repository without `.py`: from its root and from its own folder."""
    folder, out = path.rpartition('/')[0], set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            names, bases = [a.name for a in n.names], ('', folder)
        elif isinstance(n, ast.ImportFrom):
            start = n.module or ''
            names = [start, *((start + '.' if start else '') + a.name for a in n.names)]
            up = folder.split('/')[:len(folder.split('/')) - n.level + 1] if n.level else []
            bases = ('/'.join(up),) if n.level else ('', folder)
        else:
            continue
        for name in filter(None, names):
            parts = name.split('.')
            out |= {'/'.join(filter(None, (b, *parts[:i]))) for b in bases for i in range(1, len(parts) + 1)}
    return out


def _declared(repository: dict) -> dict | None:
    """{'tables': {'table.field': its text}, 'fill', 'roles', 'path'} as the one `Kit(...)` call of the product writes them, or None
    when they cannot be read. A path that needs more than the call and names given once in its file to be read is None."""
    calls = []
    for tree in _product_files(repository).values():
        named = _written_once(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, 'id', getattr(node.func, 'attr', None)) == 'Kit':
                given = {k.arg: k.value for k in node.keywords} | ({'path': node.args[0]} if node.args else {})
                calls.append({k: named.get(v.id) if isinstance(v, ast.Name) else v for k, v in given.items()} | {'named': named})
    if len(calls) != 1:
        return None
    try:
        tables = ast.literal_eval(calls[0]['tables'])
        fill = ast.literal_eval(calls[0]['fill']) if 'fill' in calls[0] else {}
        roles = ast.literal_eval(calls[0]['roles'])
        given = {role: '*' if may == '*' else {t: ['read', 'create', 'update', 'delete'] if a == '*' else sorted(a.split()) for t, a in may.items()}
                 for role, may in roles.items()}
        return {'tables': {f'{t}.{c}': ' '.join(text.split()) for t, columns in tables.items() for c, text in columns.items()},
                'fill': dict(fill or {}), 'roles': sorted(roles), 'given': given, 'path': _spelled(calls[0]['path'], calls[0]['named'])}
    except (KeyError, ValueError, TypeError, AttributeError):
        return None


def _spelled(node, named: dict, depth: int = 0) -> str | None:
    """The path of the database that the code writes, as "$DATA_DIR/app.db" however it is written, or None when this file alone
    does not tell it (a name of another file, a parameter, the answer of a function, a name given two values)."""
    def of(n):
        return _spelled(n, named, depth + 1)

    def together(parts, between=''):
        if None in parts or between and any(p.startswith('/') for p in parts[1:]):      # that one would replace the folder
            return None
        return between.join(parts)
    if depth > 20:
        return None
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) and '$' not in node.value else None     # Python does not open "$DATA_DIR"
    if isinstance(node, ast.Name):
        return of(named[node.id]) if node.id in named else None
    if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):                  # the platform always gives DATA_DIR
        return of(node.values[0]) if of(node.values[0]) == _FOLDER else None
    if isinstance(node, ast.JoinedStr):
        return together([of(v.value if isinstance(v, ast.FormattedValue) else v) for v in node.values])
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Div)):
        return together([of(node.left), of(node.right)], '/' if isinstance(node.op, ast.Div) else '')
    if isinstance(node, ast.Subscript):
        return _FOLDER if ast.unparse(node.value) in ('os.environ', 'environ') and of(node.slice) == 'DATA_DIR' else None
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ('resolve', 'absolute') and not node.args:
        return of(node.func.value)                                                    # Path(...).resolve()
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'joinpath' and node.args:
        return together([of(node.func.value), *(of(n) for n in node.args)], '/')      # Path(...).joinpath("app.db")
    if isinstance(node, ast.Call) and node.args:
        what = ast.unparse(node.func)
        if what in ('os.environ.get', 'environ.get', 'os.getenv', 'getenv'):
            return _FOLDER if of(node.args[0]) == 'DATA_DIR' else None
        if what in ('os.path.join', 'path.join', 'join', 'Path', 'pathlib.Path'):
            return together([of(n) for n in node.args], '/')
        if what in ('str', 'os.fspath', 'os.path.abspath', 'os.path.normpath', 'os.path.realpath'):
            return of(node.args[0])
    return None


_FOLDER = '$DATA_DIR'


def _kept(path: str | None) -> bool:
    return path is not None and re.fullmatch(re.escape(_FOLDER) + r'(?:/+(?!\.\.?(?:/|$))[^/]+)+', path) is not None


_WIDER = {('integer', 'real'), ('integer', 'text'), ('real', 'text')}


def _breaks_records(was: dict, now: dict) -> list[str]:
    """Why the records and the members of the running product would not fit the changed one."""
    before, after, fill, why = was['tables'], now['tables'], now['fill'], []
    if was['path'] != now['path']:
        why.append(f"the database is opened at {now['path']} and was at {was['path']}: every user and record would disappear. Open it where it was: {_as_code(was['path'])}")
    why += [f'the role {role} was removed or renamed, and its members could not sign in. Keep it' for role in was['roles'] if role not in now['roles']]
    tables = {place.split('.')[0] for place in before}
    for place, text in before.items():
        if place not in after:
            why.append(f'{place} was removed or renamed: its records would disappear from the product. Keep it in `tables`, and '
                       'change only what the screen shows')
        elif (old := text.removesuffix(' required')) != (new := after[place].removesuffix(' required')) and (old, new) not in _WIDER:
            why.append(f'{place} changed from {old} to {new}, and the values already there may not fit. Keep it, and add a new field beside it')
    for place, text in after.items():
        if place.split('.')[0] in tables and text.endswith(' required') and not before.get(place, '').endswith(' required') and place not in fill:
            why.append(f'{place} is now required and the old records have no value in it: give one in fill={{"{place}": ...}}, or '
                       'leave out `required`')
    return why


def _left_by(older, was: dict) -> tuple[dict, dict]:
    """What other versions wrote into the same database: {'table.field': its types} of the fields that `was` does not have, and
    {'table.field': the wider type} of those it has with a narrower one."""
    left, wider = {}, {}
    for version in older:
        if version['path'] == was['path']:
            for place, text in version['tables'].items():
                old, now = text.removesuffix(' required'), was['tables'].get(place, '').removesuffix(' required')
                if not now and old not in left.setdefault(place, []):
                    left[place].append(old)
                if now and (wider.get(place, now), old) in _WIDER:
                    wider[place] = old
    return left, wider


def _empty_in_old_records(older, was: dict, now: dict) -> list[str]:
    """The required fields of a table that only another version had, when its records have no value for them."""
    mine = {place.split('.')[0] for place in was['tables']}
    others = [v['tables'] for v in older if v['path'] == was['path']]
    return [place for place, text in now['tables'].items() if text.endswith(' required') and place.split('.')[0] not in mine
            and place not in now['fill'] and any(not tables.get(place, '').endswith(' required') and
                                                 any(p.split('.')[0] == place.split('.')[0] for p in tables) for tables in others)]


def _older(versions) -> list[dict]:
    """What the versions that held the kit declare. A file that cannot be read is said and passed over: the kit itself refuses to
    start on records that do not fit."""
    out = []
    for version in versions:
        try:
            repository = dict(version.repository())
        except Exception as exc:
            _LOG.warning('BUSINESS_KIT_OLD_VERSION_UNREADABLE: %s', type(exc).__name__)
            continue
        if held(repository) and (declared := _declared(repository)):
            out.append(declared)
    return out


def _last(node) -> str:
    """`kit` of `kit`, `self.kit` and `server.kit`; `store()` of `kit.store(...)`."""
    if isinstance(node, ast.Call):
        return _last(node.func) + '()'
    return getattr(node, 'id', getattr(node, 'attr', ''))


def _names_of_the_kit(trees) -> tuple[set[str], set[str]]:
    """What the product calls its Kit and what it calls its stores, in any of its files."""
    kits, stores, given, size = {'Kit()'}, {'store', 'store()'}, [], 0
    for tree in trees:
        for n in ast.walk(tree):
            if isinstance(n, (ast.Assign, ast.AnnAssign, ast.NamedExpr)):
                given.append((_last(n.value), {_last(t) for t in (n.targets if isinstance(n, ast.Assign) else [n.target])} - {''}))
            elif isinstance(n, ast.ImportFrom):            # from server.db import kit as records
                given += [(a.name, {a.asname}) for a in n.names if a.asname]
    while size != len(kits):                               # KIT = Kit(...), then server.kit = KIT
        size = len(kits)
        for value, names in given:
            kits |= names if value in kits else set()
            stores |= names if value == 'store()' else set()
    return kits, stores


def _databases(tree) -> str:
    """The database module this file uses, or ''. `import sqlite3` that only names its errors is no database."""
    names = {a.asname or a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names if a.name == 'sqlite3'}
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            found = {a.name.split('.')[0] for a in n.names} & (_DATABASES - {'sqlite3'})
        elif isinstance(n, ast.ImportFrom) and not n.level:
            module = (n.module or '').split('.')[0]
            found = {module} & _DATABASES if module != 'sqlite3' or not all(a.name.endswith('Error') for a in n.names) else set()
        else:
            found = {'sqlite3'} if isinstance(n, ast.Attribute) and getattr(n.value, 'id', None) in names and not n.attr.endswith('Error') else set()
        if found:
            return min(found)
    return ''


def _around_the_store(tree, kits: set[str], stores: set[str]) -> str:
    """What this file takes from inside the kit: a query of its own there sees the records of every organisation. '' for nothing."""
    modules = {(a.asname or a.name): a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    own = {}                                               # what this file calls Kit and Store, when they are the kit's
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and (n.module or '').split('.')[-1] == 'business_kit':
            for a in n.names:
                own[a.asname or a.name] = a.name
                if a.name not in ('Kit', 'Refused', 'Store'):              # Store: for a type hint
                    return f'imports {a.name} from business_kit'
        elif isinstance(n, ast.ImportFrom):
            modules |= {a.asname or a.name: a.name for a in n.names if a.name == 'business_kit'}      # from . import business_kit

    def of_the_kit(n):
        if isinstance(n, ast.Attribute):
            return n.attr if modules.get(_last(n.value), _last(n.value)).split('.')[-1] == 'business_kit' else ''
        return own.get(getattr(n, 'id', ''), '')
    for n in ast.walk(tree):
        if isinstance(n, ast.ClassDef) and any(of_the_kit(b) in ('Kit', 'Store') for b in n.bases):
            return f'makes a class {n.name} from the kit\'s own'
        if isinstance(n, ast.Call) and of_the_kit(n.func) == 'Store':          # under any other name the kit itself refuses it
            return 'makes a Store by itself and not with kit.store(self.headers)'
        if isinstance(n, (ast.Attribute, ast.Subscript)) and not isinstance(n.ctx, ast.Load):
            outer, inner = n, n.value
            while isinstance(inner, (ast.Attribute, ast.Subscript)) and _last(inner) not in kits:
                outer, inner = inner, inner.value
            # Not for a store: store["total"] = 1 and store.total = 1 are a shop of the product, and the kit's has nothing there to change
            if isinstance(outer, ast.Attribute) and _last(inner) in kits:
                return f'changes {ast.unparse(n)}'
        if isinstance(n, ast.Attribute):
            owner = _last(n.value)
            if modules.get(owner, '').split('.')[-1] == 'business_kit' and n.attr not in ('Kit', 'Refused', 'Store'):
                return f'uses {ast.unparse(n)}'
            if n.attr.startswith('_') and not n.attr.startswith('__') and owner in kits | stores | {'Kit', 'Store'}:
                return f'uses {ast.unparse(n)}'
    return ''


NEW_DATABASE = 'business_kit.db'


def check(repository: dict, source: str = SOURCE, before: dict | None = None, older=()) -> list[dict]:
    """What keeps the kit from protecting this product: [{'code', 'why'}], empty when nothing does. `source`: the kit file
    the product must hold (a later change of a product keeps the version it was built with). `before`: the product as it
    was before this change, or the version of the project that this build replaces. `older`: `_declared` of the other versions."""
    from ..repair_contracts import _TEST_FILE
    found, screen, trees = [], False, _product_files(repository)
    names_of = _names_of_the_kit(trees.values())
    if repository.get(FILE) != source:
        found.append({'code': 'KIT_CHANGED', 'why': f'{FILE} is missing or was changed; it must stay as the platform wrote it'})
    for path, text in sorted(repository.items()):
        if path == FILE or not isinstance(text, str) or _TEST_FILE.search(path) and path not in trees:
            continue
        screen = screen or path.endswith(_SCREENS) and bool(re.search(r"/auth/activity|/auth/[\"'`].*\bactivity\b|\bactivity\b.*/auth/[\"'`]", text, re.S))
        if path not in trees:
            continue
        around = _databases(trees[path])
        inside = f'uses {around}' if around else _around_the_store(trees[path], *names_of)
        if inside:
            found.append({'code': 'KIT_BYPASSED', 'why': f'{path} {inside}: every record goes through '
                          'kit.store(self.headers), which limits it to the organisation of the signed-in user. For totals it has '
                          'store.count(table, where) and store.sum(table, field, where)'})
    used = any('business_kit' in {m.split('/')[-1] for m in _modules(tree, path)} for path, tree in trees.items())
    called = {n.attr for tree in trees.values() for n in ast.walk(tree) if isinstance(n, ast.Attribute)}      # under any name: what it does is seen when it runs
    if not used:
        found.append({'code': 'KIT_NOT_USED', 'why': f'no server file imports business_kit: sign-in, permissions and records '
                      'come from it'})
    elif missing := {'handle', 'store'} - called:
        found.append({'code': 'KIT_NOT_USED', 'why': 'business_kit is imported, and nothing calls ' + ' or '.join(
            {'handle': 'kit.handle(self), which answers /auth/', 'store': 'kit.store(self.headers), which keeps the records'}[m] for m in sorted(missing))})
    now = _declared(repository) if used else None
    if used and now is None:
        found.append({'code': 'KIT_TABLES_UNREADABLE', 'why': 'write exactly one call of Kit by that name, with `tables`, `roles` and `fill` as plain '
                      'dictionaries of texts, written once and not computed or changed later: a later version is compared with them'})
    if now and not _kept(now['path']):
        found.append({'code': 'KIT_PATH_UNREADABLE', 'why': (
            f"the database is at {now['path']}, and only the folder DATA_DIR is kept" if now['path'] else
            'the path of the database cannot be told from this file: a later version is compared with it, so it may not come from '
            'another file, a parameter, a function of the product, a name that is set inside a function or one that is given two values') +
            '. Write Kit(os.path.join(os.environ["DATA_DIR"], "app.db"), ...)'})
    kept = held(before)
    if now and before and not kept and not (now['path'] or '').endswith('/' + NEW_DATABASE):
        found.append({'code': 'KIT_OLD_DATABASE', 'why': _beside(before)})
    was = _declared(before) if kept else None
    if kept and (was is None or was['path'] is None):
        found.append({'code': 'KIT_BEFORE_UNREADABLE', 'why': 'the tables of the version before cannot be read, so nothing shows that its '
                      'records are kept'})
    if now and was and now['path'] and was['path']:
        found += [{'code': 'KIT_RECORDS_BROKEN', 'why': w} for w in _breaks_records(was, now)]
        for place, types in _left_by(older, was)[0].items():   # a version that was restored knows nothing of these
            new = now['tables'].get(place, '').removesuffix(' required')
            if new and any(old != new and (old, new) not in _WIDER for old in types):
                found.append({'code': 'KIT_RECORDS_BROKEN', 'why': f'{place} was {" and ".join(types)} in another version of this '
                              f'project, and its values are still in the folder. They may not fit {new}: use another name for the new field'})
        for place in _empty_in_old_records(older, was, now):
            found.append({'code': 'KIT_RECORDS_BROKEN', 'why': f'{place} is required, and records of another version of this project, still in the '
                          f'folder, have no value in it: give one in fill={{"{place}": ...}}, or leave out `required`'})
    if not screen:
        found.append({'code': 'KIT_NO_ACTIVITY_SCREEN', 'why': 'no page asks for /auth/activity: an admin needs a screen that '
                      'shows who did what and when, with a link to /auth/activity.csv'})
    return found


def _beside(before: dict) -> str:
    return (f'the folder of this project may hold a database of its version before, which had no {FILE}. Open a new one beside it: '
            f'Kit(os.path.join(os.environ["DATA_DIR"], "{NEW_DATABASE}"), ...)')


# A store the customer names is not replaced by the product's own folder.
_NAMED_STORE = re.compile(r'(?<!\w)(?:s3|r2|bucket|google drive|dropbox|onedrive|sharepoint|azure|cloudinary|google cloud|גוגל דרייב|דרופבוקס)(?!\w)', re.I)


def files_in_product(infrastructure: tuple, contract, account_id=None) -> tuple:
    """The infrastructure of a new contract. In a product with the kit the uploaded files are in its own folder, beside its
    database, so no storage service is needed."""
    if not enabled(account_id) or not applies(contract)[0]:
        return infrastructure
    from ..intake.families import read_output_type
    if read_output_type(contract['prompt']) == 'game' or _NAMED_STORE.search(contract['prompt']):
        return infrastructure
    return tuple(replace(r, purpose=FILES, connection_mode='SELF_CONTAINED')
                 if r.kind == 'object_storage' and r.connection_mode == 'PLATFORM_MANAGED' else r for r in infrastructure)


def _holds_files(contract) -> bool:
    return any(r.get('kind') == 'object_storage' and r.get('connection_mode') == 'SELF_CONTAINED'
               for r in (contract or {}).get('infrastructure') or ())


class _Placed:
    """The repository transform already installed, then the kit file."""

    def __init__(self, inner):
        self._inner = inner

    def __call__(self, repo):
        repo = dict(self._inner(repo) if self._inner is not None else repo)
        if repo.get(FILE) not in (None, SOURCE):
            _LOG.warning('BUSINESS_KIT_RESTORED: the generator or a repair wrote its own %s', FILE)
        repo[FILE] = SOURCE
        return repo

    def __getattr__(self, name):
        if name.startswith('__') or self._inner is None:
            raise AttributeError(name)
        return getattr(self._inner, name)


class BusinessKitExecutor:
    def __init__(self, inner, source: str = SOURCE, before: dict | None = None, older=()):
        self._inner, self._source, self._before, self._older, self.last_check = inner, source, before, older, None

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def execute(self, *, repository, spec):
        from ..autonomous_core import AcceptanceFailure
        report = self._inner.execute(repository=repository, spec=spec)
        self.last_check = check(repository, self._source, self._before, self._older)
        if not self.last_check:
            return report
        return replace(report, passed=False, failures=tuple(report.failures) + tuple(
            AcceptanceFailure(ACCEPTANCE_PREFIX + f['code'], f['why']) for f in self.last_check))


class BusinessKitArchitect:
    """Wraps the engine's architect: the generator reads the kit's manual before it writes."""

    def __init__(self, inner, before: dict | None = None, older=()):
        self._inner, self._before, self._older = inner, before, older

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def create_spec(self, prompt, *args, **kwargs):
        from ..product_spec import ProductSpec
        spec = self._inner.create_spec(prompt, *args, **kwargs)
        data = spec.to_dict()
        if any(r['id'] == REQUIREMENT for r in data['requirements']):
            return spec
        was = _declared(self._before) if held(self._before) else None
        kept = (_beside(self._before) if self._before and not held(self._before) else '') if was is None else (
            '\nThis project already holds records and members. Keep every one of these fields with its type, the roles '
            f"{', '.join(was['roles'])} and the database at {_as_code(was['path'])}: {json.dumps(was['tables'], ensure_ascii=False)}")
        left, wider = _left_by(self._older, was) if was else ({}, {})
        if left:
            kept += ('\nThese fields were in other versions, and their values are still in the folder: use them with that type or not at '
                     f'all: {json.dumps(left, ensure_ascii=False)}')
        if wider:
            kept += ('\nOther versions wrote wider values into these fields, and the product does not start on them with the type above. '
                     f'Give them this type: {json.dumps(wider, ensure_ascii=False)}')
        data['requirements'].append({'id': REQUIREMENT, 'text': RULE, 'kind': 'security', 'mandatory': False})
        if kept:
            data['requirements'].append({'id': REQUIREMENT + '-RECORDS', 'text': kept.strip(), 'kind': 'security', 'mandatory': False})
        return ProductSpec.from_dict(data)


def _as_code(path: str | None) -> str:
    if not _kept(path):
        return 'the place where it is now'
    return f'os.path.join(os.environ["DATA_DIR"], {json.dumps(path.removeprefix(_FOLDER).lstrip("/"), ensure_ascii=False)})'


MOST_VERSIONS = 30                                          # that a build looks back at; each is read from the storage


def install(engine, *, contract, account_id=None, is_game: bool = False, history=None) -> str:
    """'flag_off' (nothing touched), 'not_applicable', or 'on'. `history()` is every version of the project, the newest last: a
    project built again keeps its data folder, so the new product must fit the records in it."""
    # A contract approved with its files inside the product is built that way: without the kit nothing would keep them.
    if not enabled(account_id) and not _holds_files(contract):
        return 'flag_off'
    core = getattr(engine, 'core', engine)
    ok, why = (False, 'game') if is_game else applies(contract)
    versions = list(history())[::-1][:MOST_VERSIONS] if history is not None and not is_game else []
    before = dict(versions[0].repository()) if versions else None
    if not ok and held(before) and why not in ('content_only_site', 'no sign-in was approved'):
        ok, why = True, 'the project already keeps its users and records in the kit'
    core.business_kit_decision = {'applies': ok, 'why': why}
    _LOG.info('BUSINESS_KIT applies=%s reason=%s', ok, why)
    if not ok:
        return 'not_applicable'
    # The version of now may be an old one that was restored. What a later one with the kit wrote is in the folder all the same.
    before = next((r for r in (dict(v.repository()) for v in versions) if held(r)), before)
    older = _older(versions[1:])
    holders = [h for h in (core, engine) if getattr(h, 'architect', None) is not None]
    if not holders:                                        # the generator would never hear of the kit it must use
        raise RuntimeError('the business kit cannot be installed: the build has no architect')
    core.repository_transform = _Placed(getattr(core, 'repository_transform', None))
    core.executor = core.business_kit_check = BusinessKitExecutor(core.executor, before=before, older=older)
    for holder in holders:
        if not isinstance(holder.architect, BusinessKitArchitect):
            holder.architect = BusinessKitArchitect(holder.architect, before, older)
    return 'on'


def guard_change(executor, repository: dict, history=None):
    """A later change of a product that holds the kit is checked like its build, whatever the flag says now, and must fit the
    records that are already in it (stage 6). Any other product: the same executor. `history()` as in `install`."""
    if not held(repository):
        return executor
    older = _older(list(history())[::-1][:MOST_VERSIONS]) if history is not None else []
    return BusinessKitExecutor(executor, repository[FILE], dict(repository), older)


def report(engine) -> dict | None:
    """For the build evidence ('business_kit'); None while the flag is off."""
    core = getattr(engine, 'core', engine)
    decision = getattr(core, 'business_kit_decision', None)
    if not isinstance(decision, dict):
        return None
    last = getattr(getattr(core, 'business_kit_check', None), 'last_check', None)
    return {**decision, 'status': 'NOT_RUN' if last is None else 'fail' if last else 'pass', 'findings': last or []}
