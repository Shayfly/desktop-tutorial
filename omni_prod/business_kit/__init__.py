"""A tested kit of users, organisations and permissions, placed in the business systems 148AI builds (E07 stage 3).

OMNI_BUSINESS_KIT = off | on, default off; any other value raises. Off, a build is byte for byte what it was. On, in a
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
import copy
import json
from dataclasses import replace
import logging
import os
import re
from pathlib import Path

FLAG = 'OMNI_BUSINESS_KIT'
FILE = 'business_kit.py'
SOURCE = Path(__file__).with_name(FILE).read_text(encoding='utf-8')
REQUIREMENT = 'BUSINESS-KIT'
FILES = 'uploaded files in the folder of the generated app'
ACCEPTANCE_PREFIX = 'business-kit:'
PERMISSION_WORDS = ('permissions', 'user roles', 'role-based', 'access control', 'הרשאות', 'הרשאה', 'ניהול משתמשים',
                    'תפקידי משתמשים')
_DATABASES = frozenset({'sqlite3', 'dbm', 'shelve'})
_LOG = logging.getLogger(__name__)

RULE = (
    f'Users, organisations and permissions come from {FILE}. The platform puts this file beside the server code: import it, '
    'never write, change or copy it, and never open the database in another file. Its manual:\n'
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


def enabled() -> bool:
    value = (os.getenv(FLAG) or 'off').strip().lower()
    if value not in ('off', 'on'):
        raise ValueError(f"{FLAG} must be 'off' or 'on', not {value!r}")
    return value == 'on'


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


def _imports(text: str) -> set[str]:
    out: set[str] = set()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Import):
            out |= {a.name.split('.')[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            out |= {(node.module or '').split('.')[0]} | ({a.name for a in node.names} if not node.module else set())
    return out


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


def _declared(repository: dict) -> dict | None:
    """{'tables': {'table.field': its text}, 'fill', 'roles', 'path'} as the one `Kit(...)` call of the product writes them, or None
    when they cannot be read. A path that needs more than the call and names given once in its file to be read is None."""
    from ..repair_contracts import _TEST_FILE
    calls = []
    for path, text in repository.items():
        if path == FILE or not path.endswith('.py') or not isinstance(text, str) or _TEST_FILE.search(path):
            continue
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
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
        return {'tables': {f'{t}.{c}': ' '.join(text.split()) for t, columns in tables.items() for c, text in columns.items()},
                'fill': dict(fill or {}), 'roles': sorted(ast.literal_eval(calls[0]['roles'])), 'path': _spelled(calls[0]['path'], calls[0]['named'])}
    except (KeyError, ValueError, TypeError, AttributeError):
        return None


def _spelled(node, named: dict) -> str | None:
    """The path of the database as the code writes it, with the names it uses replaced by their values, or None when one of them
    is not known here (imported from another file, a parameter, the answer of a function)."""
    class _Names(ast.NodeTransformer):
        depth = 0

        def visit_Name(self, n):
            if n.id not in named or self.depth > 5:
                return n
            self.depth += 1
            try:
                return self.visit(copy.deepcopy(named[n.id]))
            finally:
                self.depth -= 1
    path = _Names().visit(copy.deepcopy(node))
    known = {'os', 'Path', 'pathlib', 'str'}
    return ast.unparse(path) if all(n.id in known for n in ast.walk(path) if isinstance(n, ast.Name)) else None


_WIDER = {('integer', 'real'), ('integer', 'text'), ('real', 'text')}


def _breaks_records(was: dict, now: dict) -> list[str]:
    """Why the records and the members of the running product would not fit the changed one."""
    before, after, fill, why = was['tables'], now['tables'], now['fill'], []
    if was['path'] != now['path']:
        why.append(f"the database is opened at {now['path']} and was at {was['path']}: every user and record would disappear. Write it as it was")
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


_INSIDE = frozenset({'_read', '_write', '_connect', '_transaction', '_kit'})


def _around_the_store(tree) -> str:
    """What this file takes from inside the kit: a query of its own there sees the records of every organisation. '' for nothing."""
    modules = {a.asname or a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names if a.name == 'business_kit'}
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and (n.module or '').split('.')[-1] == 'business_kit':
            for a in n.names:
                if a.name not in ('Kit', 'Refused'):
                    return f'imports {a.name} from business_kit'
        elif isinstance(n, ast.Attribute):
            owner = n.value.id if isinstance(n.value, ast.Name) else ''
            if n.attr in _INSIDE and owner not in ('self', 'cls') or owner in modules and n.attr not in ('Kit', 'Refused'):
                return f'uses {ast.unparse(n)}'
    return ''


NEW_DATABASE = 'business_kit.db'


def check(repository: dict, source: str = SOURCE, before: dict | None = None) -> list[dict]:
    """What keeps the kit from protecting this product: [{'code', 'why'}], empty when nothing does. `source`: the kit file
    the product must hold (a later change of a product keeps the version it was built with). `before`: the product as it
    was before this change, or the version of the project that this build replaces."""
    from ..repair_contracts import _TEST_FILE
    found, used, screen = [], False, False
    if repository.get(FILE) != source:
        found.append({'code': 'KIT_CHANGED', 'why': f'{FILE} is missing or was changed; it must stay as the platform wrote it'})
    for path, text in sorted(repository.items()):
        if path == FILE or not isinstance(text, str) or _TEST_FILE.search(path):
            continue
        screen = screen or (path.endswith(('.py', '.html', '.js')) and '/auth/activity' in text)
        if not path.endswith('.py'):
            continue
        try:
            names = _imports(text)
        except SyntaxError:
            continue                                       # reported by the build's own compile check
        used = used or 'business_kit' in names
        around = sorted(names & _DATABASES)
        inside = f'imports {around[0]}' if around else _around_the_store(ast.parse(text))
        if inside:
            found.append({'code': 'KIT_BYPASSED', 'why': f'{path} {inside}: every record goes through '
                          'kit.store(self.headers), which limits it to the organisation of the signed-in user. For totals it has '
                          'store.count(table, where) and store.sum(table, field, where)'})
    if not used:
        found.append({'code': 'KIT_NOT_USED', 'why': f'no server file imports business_kit: sign-in, permissions and records '
                      'come from it'})
    now = _declared(repository) if used else None
    if used and now is None:
        found.append({'code': 'KIT_TABLES_UNREADABLE', 'why': 'write exactly one call of Kit by that name, with `tables`, `roles` and `fill` as plain '
                      'dictionaries of texts, written once and not computed or changed later: a later version is compared with them'})
    if now and now['path'] is None:
        found.append({'code': 'KIT_PATH_UNREADABLE', 'why': 'write the path of the database in the call itself, not through another '
                      'file, a parameter or a function: Kit(os.path.join(os.environ["DATA_DIR"], "app.db"), ...). A later version is compared with it'})
    held = bool(before) and FILE in before
    if now and before and not held and NEW_DATABASE not in (now['path'] or ''):
        found.append({'code': 'KIT_OLD_DATABASE', 'why': _beside(before)})
    was = _declared(before) if held else None
    if held and (was is None or was['path'] is None):
        found.append({'code': 'KIT_BEFORE_UNREADABLE', 'why': 'the tables of the version before cannot be read, so nothing shows that its '
                      'records are kept'})
    if now and was and now['path'] and was['path']:
        found += [{'code': 'KIT_RECORDS_BROKEN', 'why': w} for w in _breaks_records(was, now)]
    if not screen:
        found.append({'code': 'KIT_NO_ACTIVITY_SCREEN', 'why': 'no page asks for /auth/activity: an admin needs a screen that '
                      'shows who did what and when, with a link to /auth/activity.csv'})
    return found


def _beside(before: dict) -> str:
    return (f'the folder of this project may hold a database of its version before, which had no {FILE}. Open a new one beside it: '
            f'Kit(os.path.join(os.environ["DATA_DIR"], "{NEW_DATABASE}"), ...)')


# A store the customer names is not replaced by the product's own folder.
_NAMED_STORE = re.compile(r'(?<!\w)(?:s3|r2|bucket|google drive|dropbox|onedrive|sharepoint|azure|cloudinary|google cloud|גוגל דרייב|דרופבוקס)(?!\w)', re.I)


def files_in_product(infrastructure: tuple, contract) -> tuple:
    """The infrastructure of a new contract. In a product with the kit the uploaded files are in its own folder, beside its
    database, so no storage service is needed."""
    if not enabled() or not applies(contract)[0]:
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
    def __init__(self, inner, source: str = SOURCE, before: dict | None = None):
        self._inner, self._source, self._before, self.last_check = inner, source, before, None

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def execute(self, *, repository, spec):
        from ..autonomous_core import AcceptanceFailure
        report = self._inner.execute(repository=repository, spec=spec)
        self.last_check = check(repository, self._source, self._before)
        if not self.last_check:
            return report
        return replace(report, passed=False, failures=tuple(report.failures) + tuple(
            AcceptanceFailure(ACCEPTANCE_PREFIX + f['code'], f['why']) for f in self.last_check))


class BusinessKitArchitect:
    """Wraps the engine's architect: the generator reads the kit's manual before it writes."""

    def __init__(self, inner, before: dict | None = None):
        self._inner, self._before = inner, before

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def create_spec(self, prompt, *args, **kwargs):
        from ..product_spec import ProductSpec
        spec = self._inner.create_spec(prompt, *args, **kwargs)
        data = spec.to_dict()
        if any(r['id'] == REQUIREMENT for r in data['requirements']):
            return spec
        held = bool(self._before) and FILE in self._before
        was = _declared(self._before) if held else None
        kept = (_beside(self._before) if self._before and not held else '') if was is None else (
            '\nThis project already holds records and members. Keep every one of these fields with its type, the roles '
            f"{', '.join(was['roles'])} and the database at {was['path']}: {json.dumps(was['tables'], ensure_ascii=False)}")
        data['requirements'].append({'id': REQUIREMENT, 'text': RULE, 'kind': 'security', 'mandatory': False})
        if kept:
            data['requirements'].append({'id': REQUIREMENT + '-RECORDS', 'text': kept.strip(), 'kind': 'security', 'mandatory': False})
        return ProductSpec.from_dict(data)


def install(engine, *, contract, is_game: bool = False, current=None) -> str:
    """'flag_off' (nothing touched), 'not_applicable', or 'on'. `current()` is the version the project has now, or None: a project
    built again keeps its data folder, so the new product must fit the records in it."""
    # A contract approved with its files inside the product is built that way: without the kit nothing would keep them.
    if not enabled() and not _holds_files(contract):
        return 'flag_off'
    core = getattr(engine, 'core', engine)
    ok, why = (False, 'game') if is_game else applies(contract)
    version = current() if current is not None and not is_game else None
    before = dict(version.repository()) if version is not None else None
    if not ok and before and FILE in before and why != 'content_only_site':
        ok, why = True, 'the project already keeps its users and records in the kit'
    core.business_kit_decision = {'applies': ok, 'why': why}
    _LOG.info('BUSINESS_KIT applies=%s reason=%s', ok, why)
    if not ok:
        return 'not_applicable'
    holders = [h for h in (core, engine) if getattr(h, 'architect', None) is not None]
    if not holders:                                        # the generator would never hear of the kit it must use
        raise RuntimeError('the business kit cannot be installed: the build has no architect')
    core.repository_transform = _Placed(getattr(core, 'repository_transform', None))
    core.executor = core.business_kit_check = BusinessKitExecutor(core.executor, before=before)
    for holder in holders:
        if not isinstance(holder.architect, BusinessKitArchitect):
            holder.architect = BusinessKitArchitect(holder.architect, before)
    return 'on'


def guard_change(executor, repository: dict):
    """A later change of a product that holds the kit is checked like its build, whatever the flag says now, and must fit the
    records that are already in it (stage 6). Any other product: the same executor."""
    return BusinessKitExecutor(executor, repository[FILE], dict(repository)) if isinstance(repository.get(FILE), str) else executor


def report(engine) -> dict | None:
    """For the build evidence ('business_kit'); None while the flag is off."""
    core = getattr(engine, 'core', engine)
    decision = getattr(core, 'business_kit_decision', None)
    if not isinstance(decision, dict):
        return None
    last = getattr(getattr(core, 'business_kit_check', None), 'last_check', None)
    return {**decision, 'status': 'NOT_RUN' if last is None else 'fail' if last else 'pass', 'findings': last or []}
