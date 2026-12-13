"""No raw 148ai-asset:// address reaches the browser (production 2026-11-16, "148 דלתות", bld_426addd3).

A `148ai-asset://` address is a placeholder the platform writes into the build prompt: the uploaded logo
(`148ai-asset://logo`), the customer's own photos (`148ai-asset://upload/N`) and the generated images
(`148ai-asset://image/N`). After generation and after every repair, the engine's repository transform replaces each
placeholder it was given with the verified bytes (a data URI), before the sandbox runs (autonomous_core.build).

In production the transform for the customer's photo was never installed (the binding line was not read from the
contract prompt), so the page carried src="148ai-asset://upload/1": the browser does not know the scheme, and the hero
was a broken image. Two repair rounds made it worse -- one tried to swap the address for an http URL ("Unexpected
identifier 'http'"), one left the image invisible -- and both were discarded.

This gate reads the repository exactly as the sandbox receives it. Any placeholder still there was given no bytes:
- one the approved request placed is stopped earlier and louder (uploaded_assets.install_main_image raises
  UPLOAD_MARKER_UNBOUND before generation), so a repair is never asked to fix the platform;
- one the model invented (an image number the prompt never gave) fails the round with the file, the address and the
  rule, and the repair removes it.
A page with a real URL or a data URI passes.

A test file of the generated app is not read: the browser never loads it (production 2026-11-25, the owner's
"148 דלתות": bld_4de8e7e4 and bld_d3222f81 failed after 3 and 4 repair rounds because tests/test_site.py and
tests/test_app.py asserted that no 148ai-asset:// address is left, and the gate read the assertion as a broken image;
the customer was told a picture on the site was broken, and no picture was).
"""
from __future__ import annotations

import re

from .autonomous_core import AcceptanceFailure, ExecutionReport

SCHEME = '148ai-asset://'
CODE = 'ASSET_MARKER_UNRESOLVED'
ACCEPTANCE_ID = 'asset-marker'
# what the browser loads: pages, scripts, styles, data files, a page served from app.py
SERVED = ('.html', '.htm', '.js', '.mjs', '.cjs', '.jsx', '.ts', '.tsx', '.vue', '.svelte', '.py', '.css', '.json',
          '.svg', '.webmanifest')
_MARKER = re.compile(r'148ai-asset://[A-Za-z0-9_./-]*')
MAX_LISTED = 10
# the generated app's own tests: a directory the browser is never served from, or a test file's name
_TEST_DIRS = ('tests', 'test', '__tests__', 'spec')
_TEST_NAME = re.compile(r'^(?:test_.*\.py|.*_test\.py|conftest\.py|.*\.(?:test|spec)\.[cm]?[jt]sx?)$', re.I)


def _code(path: str, source: str) -> str:
    """The source without comments; when a file cannot be read that way, the whole file (never a silent pass)."""
    from .generated_images import _strip_comments
    stripped = _strip_comments(path, source)
    return stripped if stripped or not source.strip() else source


def is_test_file(path: str) -> bool:
    """A file of the generated app's own tests: under a tests/ (test/, __tests__/, spec/) directory or named like one
    (test_x.py, x_test.py, conftest.py, x.test.js, x.spec.ts). The browser never loads it."""
    parts = path.replace('\\', '/').split('/')
    return any(p.lower() in _TEST_DIRS for p in parts[:-1]) or bool(_TEST_NAME.match(parts[-1]))


def unresolved(repository: dict) -> list[tuple[str, str]]:
    """(path, address) of every 148ai-asset:// address left in a file the browser loads, in path order."""
    found: list[tuple[str, str]] = []
    for path in sorted(repository or {}):
        source = repository[path]
        if is_test_file(path):
            continue
        if not isinstance(source, str) or not path.lower().endswith(SERVED) or SCHEME not in source:
            continue
        for address in dict.fromkeys(_MARKER.findall(_code(path, source))):
            found.append((path, address))
    return found


# bld_85c75f5d (2026-12-13, the owner's brief): the generated test A24 counted `<img src="148ai-asset://image/N">` in the
# page. The platform replaces every such address with the image's path (repository_assets.CarriedImage.place) BEFORE the
# tests run, so a test that expects the address can never pass, and the repair that fixed it (the real path) was refused
# by the test-edit guard twice. The guard stays; the test is rejected in round 0, with the form that is true.
_PRESENCE_CALL = re.compile(r'\bre\.(?:findall|finditer|search|match|fullmatch|compile)\(|\.(?:match|matchAll)\(|'
                            r'\bassert(?:In|Regex|RegexpMatches)\(|\bassert\s+[rbfu]*[\'"][^\'"\n]*148ai-asset://[^\n]*\bin\b'
                            r'|toContain\(|toMatch\(')
_ABSENCE = re.compile(r'\bnot\b|!=|==\s*(?:\[\]|0|set\(\)|None|[\'"]{2})|assertNot|assertFalse|\.not\.|toBe\(0\)|'
                      r'toHaveLength\(0\)|toBeNull|toBeFalsy|isEmpty|len\([^)]*\)\s*(?:==|<=|<)\s*[01]?\s*$')
MARKER_FORM = 'assets/148ai-image-<N>.<webp|jpg|png> (the same path the page uses)'


def marker_expecting_tests(repository: dict) -> list[dict]:
    """(file, line, text) of every line of a generated test that EXPECTS a `148ai-asset://` address to be in the page.

    The platform has replaced every address by the time a test runs, so such an expectation can never hold. A test that
    asserts the address is GONE (`'148ai-asset://' not in html`, `assert not re.findall(...)`, `== []`) is correct and
    is not listed. A variable assigned from a search for the address and later asserted empty is not listed either."""
    out: list[dict] = []
    for path in sorted(repository or {}):
        source = repository[path]
        if not isinstance(source, str) or SCHEME not in source.replace('\\', '') or not is_test_file(path):
            continue
        lines = source.splitlines()
        for number, line in enumerate(lines, 1):
            body = line.strip()
            if SCHEME not in body.replace('\\', '') or body.startswith(('#', '//', '*')):
                continue
            if not _PRESENCE_CALL.search(body) or _ABSENCE.search(body):
                continue
            name = re.match(r'(?:const\s+|let\s+|var\s+)?(\w+)\s*=[^=]', body)
            if name:
                n = re.escape(name.group(1))
                gone = re.compile(rf'\bnot\s+{n}\b|\b{n}\s*==\s*(?:\[\]|0|set\(\)|None)|len\(\s*{n}\s*\)\s*==\s*0|'
                                  rf'assertEqual\(\s*{n}\s*,\s*(?:\[\]|0|set\(\))|assertFalse\(\s*{n}\b')
                if any(gone.search(other) for i, other in enumerate(lines, 1) if i != number):
                    continue
            out.append({'file': path, 'line': number, 'text': body[:160]})
    return out


def failure(found: list[tuple[str, str]]) -> AcceptanceFailure:
    listed = '; '.join(f'{path}: src "{address}"' for path, address in found[:MAX_LISTED])
    more = f' (and {len(found) - MAX_LISTED} more)' if len(found) > MAX_LISTED else ''
    return AcceptanceFailure(ACCEPTANCE_ID, (
        f'{CODE}: {listed}{more}. A 148ai-asset:// address is not a real file: the browser cannot load it and shows a '
        'broken image. Use only the image src values the prompt gives, exactly as given; never invent a '
        '148ai-asset:// address, and never replace a given one with an http URL.'))


class AssetMarkerExecutor:
    """Wraps the engine's executor: the round fails while any 148ai-asset:// address is left in a served file."""

    def __init__(self, inner):
        self._inner = inner
        self.last_found: list[tuple[str, str]] = []

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def execute(self, *, repository, spec):
        report = self._inner.execute(repository=repository, spec=spec)
        self.last_found = unresolved(repository)
        if not self.last_found:
            return report
        return ExecutionReport(False, tuple(report.failures) + (failure(self.last_found),), report.build_log,
                               getattr(report, 'tests_executed', None))


def install(engine) -> AssetMarkerExecutor:
    """Wrap the engine's executor once (a second install returns the gate already there)."""
    core = getattr(engine, 'core', engine)
    ex = getattr(core, 'executor', None)
    from .behavior_acceptance import MAX_CHAIN
    for _ in range(MAX_CHAIN):   # bounded walk; `_inner` from the instance's own __dict__ only
        if isinstance(ex, AssetMarkerExecutor):
            return ex
        ex = getattr(ex, '__dict__', {}).get('_inner') if ex is not None else None
    core.executor = AssetMarkerExecutor(core.executor)
    return core.executor
