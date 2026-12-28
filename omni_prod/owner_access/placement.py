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
_INSIDE = re.compile(r'owner-access[/\\]|access\.db|/owner/', re.I)
_TEXT_FILES = ('.py', '.html', '.js', '.mjs', '.jsx', '.ts', '.tsx', '.json', '.sh', '.toml', '.yaml', '.yml')
_LOG = logging.getLogger(__name__)

RULE = (
    f'The administrator and the staff of this product come from {FILE}. The platform puts this file beside the server code: '
    'import it, never write, change or copy it, and never read or write its folder. Create it once: '
    'access = OwnerAccess(os.path.join(os.environ["DATA_DIR"], "owner-access"), lang="he") with lang "he", "en" or "ar" '
    'as the product\'s language. The first line of every request method (do_GET, do_POST and the others) is '
    '`if access.handle(self): return`: it answers /owner and everything under it, the sign-in pages included. Before any '
    'record that a visitor left is returned, `who = access.user(self)` must not be None; answer 401 when it is. These two '
    'calls are all of the module that the product uses: no address of the product is under /owner, no page of it calls one, '
    'and it writes no sign-up, password or first account for the administrator or the staff. A link to /owner for them is '
    'fine.')


def applies(contract) -> tuple[bool, str]:
    """(does this build get the module, the reason), from the approved contract only."""
    contract = contract or {}
    defaults = set(map(str, contract.get('defaults') or contract.get('defaults_applied') or ()))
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


def check(repository: dict, source: str = SOURCE) -> list[dict]:
    """What keeps the module from guarding this product: [{'code', 'why'}], empty when nothing does. `source`: the file the
    product must hold (a later change keeps the version it was built with)."""
    from ..repair_contracts import _TEST_FILE
    found = []
    if repository.get(FILE) != source:
        found.append({'code': 'CHANGED', 'why': f'{FILE} is missing or was changed; it must stay as the platform wrote it'})
    trees, imported, called = _server_files(repository), False, set()
    for path, tree in sorted(trees.items()):
        instances = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [a.name for a in node.names]
                module = getattr(node, 'module', None) or ''
                imported = imported or module.split('.')[-1] == 'owner_access' or any(n.split('.')[-1] == 'owner_access' for n in names)
                if module.split('.')[-1] == 'owner_access' and any(n != 'OwnerAccess' for n in names):
                    found.append({'code': 'BYPASSED', 'why': f'{path} imports more than OwnerAccess from {FILE}'})
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(node.value, ast.Call):
                made = node.value.func
                if getattr(made, 'id', getattr(made, 'attr', '')) == 'OwnerAccess':
                    for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                        instances.add(getattr(target, 'id', getattr(target, 'attr', '')))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Attribute):
                continue
            called.add(node.attr)
            owner = getattr(node.value, 'id', getattr(node.value, 'attr', ''))
            if owner in instances - {''} and node.attr not in _CALLS:
                found.append({'code': 'BYPASSED', 'why': f'{path} uses {owner}.{node.attr}: only handle and user are for the product'})
    for path, text in sorted((repository or {}).items()):
        if path == FILE or not isinstance(text, str) or not path.endswith(_TEXT_FILES) or _TEST_FILE.search(path) and path not in trees:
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
