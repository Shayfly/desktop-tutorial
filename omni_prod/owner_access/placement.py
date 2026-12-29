"""owner_access.py in a build (docs/design/owner-access.md, seams 2 to 5), modelled on the business kit's placement.

With OMNI_OWNER_ACCESS on for the account, in a build whose contract keeps visitors' records private
(`private_submissions`) and that does not get the business kit:
  * the generator is told how to use the module (one requirement in the spec);
  * `owner_access.py` is put in the product after generation and after every repair, always these exact bytes;
  * a product that does not use it, or reaches around its two calls, fails its round with the reason.
Off: nothing is touched.
"""
from __future__ import annotations

import ast
import contextlib
import json
import logging
import re
from dataclasses import replace
from pathlib import Path

from . import FILE, enabled, held

SOURCE = Path(__file__).with_name(FILE).read_text(encoding='utf-8')
REQUIREMENT = 'OWNER-ACCESS'
ACCEPTANCE_PREFIX = 'owner-access:'
_PRIVATE_DEFAULT = 'private_submissions'                       # product_architect.PRIVATE_DEFAULT
_CALLS = frozenset({'handle', 'user'})
# A path inside the folder, or an address under /owner that something follows (`/owner/claim`, `'/owner/' + x`). Not another
# word that ends the same way (`/api/owner/12`, `/static/owner/`, `gate-access.db`), and not the link `/owner/` itself.
_INSIDE = re.compile(r'owner-access[/\\]|(?<![\w\-])access\.db'
                     r'|(?:(?<![\w\-])|(?<=localhost)|(?<=:\d\d\d\d))/owner/(?=[\w{$\x00]|[\'"`]\s*\+)', re.I)
_FOLDER = re.compile(r'owner-access|(?<![\w\-])access\.db', re.I)
_ROUTE = re.compile(r'^\^?/owner(?=$|[/?$])', re.I)           # an address of /owner, not "/owners" and not the role "owner"
_WALKS = frozenset({'walk', 'fwalk', 'listdir', 'scandir', 'glob', 'iglob', 'rglob', 'iterdir', 'rmtree', 'copytree', 'make_archive'})
_TEXT_FILES = ('.py', '.html', '.js', '.mjs', '.jsx', '.ts', '.tsx', '.json', '.sh', '.toml', '.yaml', '.yml')
_LOG = logging.getLogger(__name__)

RULE = (
    f'The administrator and the staff of this product come from {FILE}. The platform puts this file beside the server code: '
    'import it, never write, change or copy it, and never read or write its folder. Create it once: '
    'access = OwnerAccess(os.path.join(os.environ["DATA_DIR"], "owner-access"), lang="he") with lang "he", "en" or "ar" '
    'as the product\'s language. The first line of every request method (do_GET, do_POST and the others) is '
    '`if access.handle(self): return`: it answers /owner and everything under it, the sign-in pages included. Before any '
    'record that a visitor left is returned, changed or deleted, `who = access.user(self)` must not be None; answer 401 when it is. These two '
    'calls are all of the module that the product uses: no address of the product is under /owner, no page of it calls one, '
    'and it writes no sign-up, password or first account for the administrator or the staff. A link to /owner for them is '
    'fine.')


def is_platform_file(path: str, text: str) -> bool:
    """The platform's own module, byte for byte as the platform wrote it: its sign-in pages are not the product's page, and
    no repair can change them (a page gate that failed on it failed every build). One byte different: judged like any file."""
    return path == FILE and text == SOURCE


def applies(contract) -> tuple[bool, str]:
    """(does this build get the module, the reason), from the approved contract only."""
    contract = contract or {}
    defaults = set(map(str, contract.get('defaults_applied') or ()))     # the build contract's own name (a scope says 'defaults')
    if _PRIVATE_DEFAULT not in defaults:
        return False, 'the contract keeps no private records of visitors'
    return True, 'private records of visitors'


def _server_files(repository: dict) -> dict:
    from ..repair_contracts import _TEST_FILE
    trees = {}
    for path, text in (repository or {}).items():
        if path != FILE and path.endswith('.py') and isinstance(text, str) and not _TEST_FILE.search(path) and not path.endswith('_test.py'):
            with contextlib.suppress(SyntaxError):             # reported by the build's own compile check
                trees[path] = ast.parse(text)
    return trees


def _name(node) -> str:
    return getattr(node, 'id', getattr(node, 'attr', ''))


def _text(node) -> str | None:
    """The string the code builds out of constants alone ("owner-" + "access", an f-string, join), else None."""
    if isinstance(node, ast.Constant):
        value = node.value
        return value.decode('latin-1') if isinstance(value, bytes) else value if isinstance(value, str) else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _text(node.left), _text(node.right)
        return None if left is None or right is None else left + right
    if isinstance(node, ast.JoinedStr):
        return ''.join(_text(v.value if isinstance(v, ast.FormattedValue) else v) or '\0' for v in node.values)
    if isinstance(node, ast.Call) and _name(node.func) == 'join' and isinstance(getattr(node.func, 'value', None), ast.Constant):
        parts = [_text(v) for v in node.args[0].elts] if node.args and isinstance(node.args[0], (ast.List, ast.Tuple)) else [None]
        return None if None in parts else str(node.func.value.value).join(parts)
    return None


def _is_data_root(node, roots: set) -> bool:
    """Is this expression DATA_DIR itself, not a folder under it?"""
    if isinstance(node, (ast.Name, ast.Attribute)) and _name(node) in roots:
        return True
    if isinstance(node, ast.Subscript):
        return _text(node.slice) == 'DATA_DIR'
    if isinstance(node, ast.BoolOp):
        return any(_is_data_root(v, roots) for v in node.values)
    if isinstance(node, ast.Call):
        called = _name(node.func)
        if called in ('get', 'getenv'):
            return bool(node.args) and _text(node.args[0]) == 'DATA_DIR'
        if called in ('Path', 'str', 'fspath', 'abspath', 'realpath', 'resolve', 'join') and len(node.args) <= 1:
            inner = node.args[0] if node.args else getattr(node.func, 'value', None)
            return inner is not None and _is_data_root(inner, roots)
    return False


def _assigned(trees, matches) -> set:
    """Every name that is given a value `matches` accepts, directly or through another such name."""
    names: set = set()
    while True:
        more = {_name(t) for tree in trees for node in ast.walk(tree)
                if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and node.value is not None
                and matches(node.value, names)
                for t in (node.targets if isinstance(node, ast.Assign) else [node.target])} - {''}
        if more <= names:
            return names
        names |= more


def _loose(node) -> str:
    """A concatenation with the parts that are not constants left as \\0: what an address starts with."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _loose(node.left) + _loose(node.right)
    text = _text(node)
    return '\0' if text is None else text


def _docstrings(tree) -> set:
    """The nodes of module, class and function docstrings: they explain the code and are no address and no path."""
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                out.add(id(first.value))
    return out


def _told_to_the_module(trees) -> set:
    """The nodes that only say to OwnerAccess where its folder is: its arguments, and the value of a name that the product
    reads nowhere but there."""
    inside, names = set(), set()
    for tree in trees:
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and _name(node.func) == 'OwnerAccess':
                for arg in [*node.args, *(k.value for k in node.keywords)]:
                    for inner in ast.walk(arg):
                        inside.add(id(inner))
                        if isinstance(inner, ast.Name):
                            names.add(inner.id)
    elsewhere = {_name(n) for tree in trees for n in ast.walk(tree) if isinstance(n, (ast.Name, ast.Attribute))
                 and isinstance(n.ctx, ast.Load) and id(n) not in inside}
    for tree in trees:
        for node in ast.walk(tree):
            if (isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and node.value is not None
                    and all(isinstance(t, ast.Name) and t.id in names - elsewhere
                            for t in (node.targets if isinstance(node, ast.Assign) else [node.target]))):
                inside |= {id(inner) for inner in ast.walk(node.value)}
    return inside


def _handed_over(tree, instances: set) -> set:
    """The conditions of an `if` that hands the request to handle(): a test for /owner there gives the module its own
    addresses and answers none of them."""
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.If) and any(
                isinstance(n, ast.Call) and _name(n.func) == 'handle' and _name(getattr(n.func, 'value', None)) in instances
                for part in (node.test, *node.body) for n in ast.walk(part)):
            out |= {id(n) for n in ast.walk(node.test)}
    return out


def _around(path: str, tree, instances: set, roots: set, told: set) -> list[str]:
    """The ways this server file reaches around the two calls, in the indirect forms too. It reads the code as written:
    a name built at run time out of character codes or an encoding is not seen (the module is in the product's own process)."""
    why, modules, asked = [], set(), []
    allowed, handed = told | _docstrings(tree), _handed_over(tree, instances)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules |= {a.asname or a.name for a in node.names if a.name.split('.')[-1] == 'owner_access'}
        elif isinstance(node, ast.ImportFrom):
            modules |= {a.asname or a.name for a in node.names if a.name == 'owner_access'}
        if isinstance(node, ast.Compare):
            asked += [node.left, *node.comparators]
        elif isinstance(node, ast.Call) and _name(node.func) in ('startswith', 'endswith', 'match', 'fullmatch', 'search',
                                                                 'compile', 'route', 'get', 'post', 'add_url_rule'):
            if id(node) in handed:
                continue
            # a list of the product's own prefixes that also names /owner (a CSRF exemption) answers nothing
            asked += [a for a in node.args if not (_name(node.func) == 'startswith' and isinstance(a, ast.Tuple)
                                                   and any(not _ROUTE.match(_text(e) or '/owner') for e in a.elts))]
        elif isinstance(node, ast.Dict):
            asked += [k for k in node.keys if k is not None]
        elif isinstance(node, ast.MatchValue):
            asked.append(node.value)
    for node in asked:
        for inner in ast.walk(node):
            text = _text(inner)
            if text and _ROUTE.match(text):
                why.append(f'{path} answers "{text}": every address under /owner belongs to {FILE}')
    for node in ast.walk(tree):
        text = _text(node) if id(node) not in allowed else None
        if text and _FOLDER.search(text):
            why.append(f'{path} names the administrator\'s folder ("{_FOLDER.search(text).group(0)}"): only {FILE} reads or writes it')
        address = _INSIDE.search(_loose(node)) if isinstance(node, (ast.Constant, ast.BinOp, ast.JoinedStr)) and id(node) not in allowed else None
        if address:
            why.append(f'{path} holds "{address.group(0)}": the administrator\'s folder and the addresses under /owner belong '
                       f'to {FILE} alone')
        if isinstance(node, ast.Attribute) and _name(node.value) in modules and node.attr != 'OwnerAccess':
            why.append(f'{path} uses owner_access.{node.attr}: only OwnerAccess is for the product')
        if not isinstance(node, ast.Call):
            continue
        called, first = _name(node.func), node.args[0] if node.args else None
        if called in ('getattr', 'setattr', 'delattr', 'vars', 'dir') and first is not None and _name(first) in instances | modules:
            why.append(f'{path} opens {_name(first)} with {called}(): only handle and user are for the product')
        if called in ('import_module', '__import__') and first is not None and 'owner_access' in (_text(first) or ''):
            why.append(f'{path} loads owner_access by name: import OwnerAccess from it')
        receiver = getattr(node.func, 'value', None)
        # one level, files of one extension (`DATA.glob("*.json")`): the administrator's folder is not among them
        flat = called in ('glob', 'iglob') and (pattern := _text(first) or '') and '**' not in pattern and '/' not in pattern \
            and re.search(r'\.[A-Za-z0-9]+$', pattern)
        walked = [*node.args, *(k.value for k in node.keywords), receiver]        # make_archive takes the folder third
        if (called in _WALKS and not flat and any(_is_data_root(n, roots) for n in walked if n is not None)
                or any(k.arg == 'directory' and _is_data_root(k.value, roots) for k in node.keywords)):
            why.append(f'{path} goes over the whole of DATA_DIR, which holds the administrator\'s folder: use a folder of '
                       'the product\'s own under it')
    return why


def check(repository: dict, source: str = SOURCE) -> list[dict]:
    """What keeps the module from guarding this product: [{'code', 'why'}], empty when nothing does. `source`: the file the
    product must hold (a later change keeps the version it was built with)."""
    from ..repair_contracts import _TEST_FILE
    found = []
    if repository.get(FILE) != source:
        found.append({'code': 'CHANGED', 'why': f'{FILE} is missing or was changed; it must stay as the platform wrote it'})
    trees, imported, called = _server_files(repository), False, set()
    instances = _assigned(trees.values(), lambda value, names: (
        isinstance(value, ast.Call) and _name(value.func) == 'OwnerAccess')
        or (isinstance(value, (ast.Name, ast.Attribute)) and _name(value) in names))
    roots = _assigned(trees.values(), _is_data_root)
    told = _told_to_the_module(trees.values())
    for path, tree in sorted(trees.items()):
        for why in dict.fromkeys(_around(path, tree, instances, roots, told)):
            found.append({'code': 'BYPASSED', 'why': why})
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [a.name for a in node.names]
                module = getattr(node, 'module', None) or ''
                imported = imported or module.split('.')[-1] == 'owner_access' or any(n.split('.')[-1] == 'owner_access' for n in names)
                if module.split('.')[-1] == 'owner_access' and any(n != 'OwnerAccess' for n in names):
                    found.append({'code': 'BYPASSED', 'why': f'{path} imports more than OwnerAccess from {FILE}'})
        for node in ast.walk(tree):
            if not isinstance(node, ast.Attribute):
                continue
            called.add(node.attr)
            owner = _name(node.value)
            if owner in instances and node.attr not in _CALLS:
                found.append({'code': 'BYPASSED', 'why': f'{path} uses {owner}.{node.attr}: only handle and user are for the product'})
    for path, text in sorted((repository or {}).items()):
        # a server file that parsed is read as code above (no docstring, no comment); the plan is the check's own requests
        if (path == FILE or path in trees or path == '.omni/project.json' or not isinstance(text, str)
                or not path.endswith(_TEXT_FILES) or _TEST_FILE.search(path)):
            continue
        inside = _INSIDE.search(text)
        if inside:
            found.append({'code': 'BYPASSED', 'why': f'{path} holds "{inside.group(0)}": the administrator\'s folder and the '
                          f'addresses under /owner belong to {FILE} alone'})
    with contextlib.suppress(ValueError, AttributeError):
        start = json.loads(repository.get('.omni/project.json') or '{}').get('start')
        if 'owner_access' in json.dumps(start):
            found.append({'code': 'BYPASSED', 'why': f'the start command runs {FILE}: only a person at a terminal does that'})
    if not imported:
        found.append({'code': 'NOT_USED', 'why': f'no server file imports owner_access: the administrator\'s sign-in comes from it'})
    elif missing := _CALLS - called:
        found.append({'code': 'NOT_USED', 'why': 'owner_access is imported, and nothing calls ' + ' or '.join(sorted(missing))})
    return found


class _Placed:
    """The repository transform already installed, then the module file."""

    def __init__(self, inner):
        self._inner = inner

    def __call__(self, repo):
        repo = dict(self._inner(repo) if self._inner is not None else repo)
        if repo.get(FILE) not in (None, SOURCE):
            _LOG.warning('OWNER_ACCESS_RESTORED: the generator or a repair wrote its own %s', FILE)
        repo[FILE] = SOURCE
        return repo

    def __getattr__(self, name):
        if name.startswith('__') or self._inner is None:
            raise AttributeError(name)
        return getattr(self._inner, name)


class OwnerAccessExecutor:
    def __init__(self, inner, source: str = SOURCE):
        self._inner, self._source, self.last_check = inner, source, None

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def execute(self, *, repository, spec):
        from ..autonomous_core import AcceptanceFailure
        report = self._inner.execute(repository=repository, spec=spec)
        self.last_check = check(repository, self._source)
        if not self.last_check:
            return report
        return replace(report, passed=False, failures=tuple(report.failures) + tuple(
            AcceptanceFailure(ACCEPTANCE_PREFIX + f['code'], f['why']) for f in self.last_check))


class OwnerAccessArchitect:
    """Wraps the engine's architect: the generator reads how to use the module before it writes."""

    def __init__(self, inner):
        self._inner = inner

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def create_spec(self, prompt, *args, **kwargs):
        from ..product_spec import ProductSpec
        data = self._inner.create_spec(prompt, *args, **kwargs).to_dict()
        if not any(r['id'] == REQUIREMENT for r in data['requirements']):
            data['requirements'].append({'id': REQUIREMENT, 'text': RULE, 'kind': 'security', 'mandatory': False})
        return ProductSpec.from_dict(data)


def install(engine, *, contract, account_id=None, is_game: bool = False) -> str:
    """'flag_off' (nothing touched), 'not_applicable', or 'on'."""
    if not enabled(account_id):
        return 'flag_off'
    core = getattr(engine, 'core', engine)
    ok, why = (False, 'game') if is_game else applies(contract)
    if ok and (getattr(core, 'business_kit_decision', None) or {}).get('applies'):
        ok, why = False, 'the business kit keeps the users of this product'
    core.owner_access_decision = {'applies': ok, 'why': why}
    _LOG.info('OWNER_ACCESS applies=%s reason=%s', ok, why)
    if not ok:
        return 'not_applicable'
    holders = [h for h in (core, engine) if getattr(h, 'architect', None) is not None]
    if not holders:                                        # the generator would never hear of the module it must use
        raise RuntimeError('owner_access cannot be installed: the build has no architect')
    core.repository_transform = _Placed(getattr(core, 'repository_transform', None))
    core.executor = core.owner_access_check = OwnerAccessExecutor(core.executor)
    for holder in holders:
        if not isinstance(holder.architect, OwnerAccessArchitect):
            holder.architect = OwnerAccessArchitect(holder.architect)
    return 'on'


def guard_change(executor, repository: dict):
    """A later change of a product that holds the module keeps it whole and in use, whatever the flag says now."""
    if not held(repository):
        return executor
    return OwnerAccessExecutor(executor, repository[FILE])


def report(engine) -> dict | None:
    """For the build evidence ('owner_access'); None while the flag is off."""
    core = getattr(engine, 'core', engine)
    decision = getattr(core, 'owner_access_decision', None)
    if not isinstance(decision, dict):
        return None
    last = getattr(getattr(core, 'owner_access_check', None), 'last_check', None)
    return {**decision, 'status': 'NOT_RUN' if last is None else 'fail' if last else 'pass', 'findings': last or []}
