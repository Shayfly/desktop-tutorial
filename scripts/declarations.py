"""Where declarations are stored (owner 2026-11-28, "כן מאשר"): the legacy file plus one small file per declaration.

docs/identity/allowed-deletions.json holds 1000+ lines; every pull request appended to the same lines, so each merge to
main conflicted every other open pull request. The RULES did not change -- a deletion is bound to the sha256 of the
lines it removes, a weakening to the sha256 of its line, every record needs a reason and a reviewer who is not the
author, the self-record of the legacy file stays. Only the STORAGE grew a second place:

    docs/identity/allowed-deletions.json      the legacy file, unchanged, still valid, still appended to by open PRs
    docs/identity/declarations/<kind>-<16 hex>.json   one declaration per file

Both are read as one UNION by scripts/deletions_declared.py and scripts/weakening_declared.py. A new file deletes no line
of anything, so it needs no self-record and two branches never touch the same file: the name is derived from the
content, `<kind>-<sha256(path + "\\n" + digest)[:16]>.json`. Two branches that declare the same thing pick the same name
and conflict on purpose; a duplicate cannot exist.

A declaration file is signed and never silently changed: deleting or editing one deletes lines, which
deletions_declared.py already makes declare themselves (it measures every file of the change, this directory included).

File format (every key below, no other; a file with an unknown key, unknown kind, invalid JSON, a repeated key, or a name
that is not the one its content gives (which is also how a second file for one (kind, path, digest) is refused) is REFUSED, never skipped):
    deletion:  {"kind": "deletion",  "path", "deleted_sha256" | "deleted_blob", "reason", "pr", "author", "reviewer",
                "reviewed_at", "signature_note"}
    weakening: {"kind": "weakening", "path", "line_sha256", "count" (optional, whole number >= 1), "reason", "pr",
                "author", "reviewer", "reviewed_at", "signature_note"}
Who may sign, and what makes a record unsigned, stays where it was: deletions_declared.judge and
weakening_declared.unsigned. This module only stores and loads.

The legacy file is read with object_pairs_hook: a key that appears twice (a merge that kept both sides) is UNIONED --
its records are all kept -- not last-wins, which silently dropped every earlier one (warehouse 138).
Only at the three levels a merge produces it: the top, a section, a path. A key repeated INSIDE a record, or a list
inside a list, is a DeclarationError (review of #578): unioned, a repeated "reviewer" became a list that passed the
author-is-not-the-reviewer check, and main refuses that file.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import unicodedata
from collections import Counter
from pathlib import Path

DIR = Path(__file__).resolve().parent.parent / 'docs' / 'identity' / 'declarations'
KINDS = ('deletion', 'weakening')
COMMON = ('kind', 'path', 'reason', 'pr', 'author', 'reviewer', 'reviewed_at', 'signature_note')
DIGEST_KEYS = {'deletion': ('deleted_sha256', 'deleted_blob'), 'weakening': ('line_sha256',)}
_DATE = re.compile(r'\d{4}-\d{2}-\d{2}')
_DIGEST = re.compile(r'[0-9a-f]{40}([0-9a-f]{24})?')        # a git blob id (40) or a sha256 (64)


def identity(name) -> str:
    """One identity per spelling: NFKC, no Unicode format characters (zero-width space and joiners, BOM, bidi marks),
    case-folded, "-", "_" and any whitespace alike, then the first word. 'Claude Code', 'claude-code', 'CLAUDE',
    'claude\u200b' and ' claude ' are all 'claude'; 'pending review' is 'pending'. This catches spellings, not people: a
    name another person could type is a name (the real identity needs a signed identity -- the owner's decision)."""
    text = unicodedata.normalize('NFKC', str(name or ''))
    text = ''.join(c for c in text if unicodedata.category(c) != 'Cf')
    words = [w for w in re.split(r'[\s_\-]+', text.strip().casefold()) if w]
    return words[0] if words else ''


class DeclarationError(Exception):
    """A declaration store this cannot read exactly. Never skipped: nothing was measured, which is never a pass."""


class _Many(list):
    """The values of a key that appeared more than once in one JSON object, in file order."""


def _hook(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            if not isinstance(out[key], _Many):
                out[key] = _Many([out[key]])
            out[key].append(value)
        else:
            out[key] = value
    return out


def _no_repeat(value, where: str) -> None:
    """A key repeated INSIDE a record is never unioned: `"reviewer": "claude", "reviewer": "claude"` would become a list,
    and a list is neither the author nor "pending" once it is stringified, so a record the author signed for itself
    passed. main reads such a file last-wins and refuses it; here it is refused too (DeclarationError, exit 2)."""
    if isinstance(value, _Many):
        raise DeclarationError(f'{where}: a key appears twice inside one record (only the top, a section and a path '
                               f'may be repeated, and are unioned)')
    for child in (value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()):
        _no_repeat(child, where)


def _records(value, where: str) -> list[dict]:
    """The records under one path key. The key may be repeated (_Many: each occurrence is one record or one list of
    records, all kept); inside an occurrence a record is an object and a list holds only objects -- a list in a list
    is refused (main ignores it, so reading it here would give a record main does not see)."""
    out = []
    for group in (list(value) if isinstance(value, _Many) else [value]):
        for item in (group if isinstance(group, list) else [group]):
            if not isinstance(item, dict):
                raise DeclarationError(f'{where} is not a record or a list of records')
            _no_repeat(item, where)
            out.append(item)
    return out


def _section(value, where: str) -> dict[str, list[dict]]:
    """path -> [record] of one section ("allowed" or "weakening"), the section and any path key possibly repeated."""
    out: dict[str, list[dict]] = {}
    for block in (value if isinstance(value, _Many) else [value]):
        if not isinstance(block, dict):
            raise DeclarationError(f'"{where}" in the declarations file is not an object of paths')
        for path, entries in block.items():
            out.setdefault(path, []).extend(_records(entries, f'"{where}" -> {path}'))
    return out


def parse_legacy(text: str) -> dict[str, dict[str, list[dict]]]:
    """{'allowed': {path: [record]}, 'weakening': {path: [record]}} of the legacy file's text, duplicates unioned."""
    try:
        data = json.loads(text, object_pairs_hook=_hook)
    except (ValueError, RecursionError) as exc:
        raise DeclarationError(f'the legacy declarations file is not valid JSON (or nested too deep): {exc}') from exc
    if not isinstance(data, dict):
        raise DeclarationError('the legacy declarations file is not a JSON object')
    return {name: _section(data.get(name, {}), name) for name in ('allowed', 'weakening')}


def digest_of(record: dict) -> str:
    return next((record[k] for k in DIGEST_KEYS.get(record.get('kind'), ()) if k in record), '')


def file_name(kind: str, path: str, digest: str) -> str:
    return f'{kind}-{hashlib.sha256((path + chr(10) + digest).encode("utf-8")).hexdigest()[:16]}.json'


def _strict(pairs):
    keys = [k for k, _ in pairs]
    repeated = sorted({k for k in keys if keys.count(k) > 1})
    if repeated:
        raise ValueError(f'the key {", ".join(repeated)} appears twice')
    return dict(pairs)


def check_file(name: str, text: str) -> dict:
    """The record of one declaration file; DeclarationError when the file is not exactly a declaration."""
    where = f'declaration file {name}'
    try:
        record = json.loads(text, object_pairs_hook=_strict)
    except (ValueError, RecursionError) as exc:
        raise DeclarationError(f'{where} is not valid JSON (or nested too deep): {exc}') from exc
    if not isinstance(record, dict):
        raise DeclarationError(f'{where} is not a JSON object')
    kind = record.get('kind')
    if kind not in KINDS:
        raise DeclarationError(f'{where}: kind {kind!r} is not one of {", ".join(KINDS)}')
    digest_keys = DIGEST_KEYS[kind]
    present = [k for k in digest_keys if k in record]
    if len(present) != 1:
        raise DeclarationError(f'{where}: a {kind} names exactly one of {", ".join(digest_keys)}')
    known = set(COMMON) | set(digest_keys) | ({'count'} if kind == 'weakening' else set())
    unknown = sorted(set(record) - known)
    if unknown:
        raise DeclarationError(f'{where}: unknown key(s) {", ".join(unknown)}')
    missing = [k for k in COMMON if k not in record]
    if missing:
        raise DeclarationError(f'{where}: missing key(s) {", ".join(missing)}')
    for key in COMMON[1:] + (present[0],):
        if not (isinstance(record[key], str) or (key == 'pr' and type(record[key]) is int)):
            raise DeclarationError(f'{where}: {key} is not a string')
    for key in ('path', 'reason', 'pr', 'author', 'reviewed_at', present[0]):
        if not str(record[key]).strip():
            raise DeclarationError(f'{where}: {key} is empty')
    path = record['path']
    if not isinstance(path, str) or path.startswith('/') or '\\' in path or '..' in path.split('/'):
        raise DeclarationError(f'{where}: path {path!r} is not a repository-relative path')
    if not _DIGEST.fullmatch(record[present[0]]):
        raise DeclarationError(f'{where}: {present[0]} is not a hex digest')
    if not _DATE.fullmatch(str(record['reviewed_at'])):
        raise DeclarationError(f'{where}: reviewed_at {record["reviewed_at"]!r} is not YYYY-MM-DD')
    if 'count' in record and (type(record['count']) is not int or record['count'] < 1):
        raise DeclarationError(f'{where}: count {record["count"]!r} is not a whole number of at least 1')
    expected = file_name(kind, path, record[present[0]])
    if name != expected:
        raise DeclarationError(f'{where}: the name does not match the content (a declaration of {kind} {path} '
                               f'{record[present[0]][:12]} is named {expected})')
    return record


def parse_dir(files: dict[str, str]) -> dict[str, dict[str, list[dict]]]:
    """{'allowed': {path: [record]}, 'weakening': {path: [record]}} of {file name: text}. Any file that is not a
    well-formed declaration with the right name raises DeclarationError. A repeated (kind, path, digest) needs no
    check of its own: the name is a function of it, so a second file would have the first one's name (impossible in
    one directory) or a wrong one (refused)."""
    out: dict[str, dict[str, list[dict]]] = {'allowed': {}, 'weakening': {}}
    for name in sorted(files):
        if not name.endswith('.json'):
            raise DeclarationError(f'declaration file {name}: only <kind>-<hash>.json files belong in the directory')
        record = check_file(name, files[name])
        out['allowed' if record['kind'] == 'deletion' else 'weakening'].setdefault(record['path'], []).append(record)
    return out


def read_dir(directory: Path) -> dict[str, dict[str, list[dict]]]:
    if not directory.exists():
        return {'allowed': {}, 'weakening': {}}
    files = {}
    try:
        entries = sorted(directory.iterdir())
    except OSError as exc:
        raise DeclarationError(f'declaration directory {directory.name} cannot be listed: {exc}') from exc
    for entry in entries:
        if entry.is_dir():
            raise DeclarationError(f'declaration directory {directory.name} holds a directory ({entry.name})')
        try:
            files[entry.name] = entry.read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError) as exc:         # a dangling symlink, an unreadable or non-UTF-8 file
            raise DeclarationError(f'declaration file {entry.name} cannot be read: {exc}') from exc
    return parse_dir(files)


def union(*parts: dict[str, dict[str, list[dict]]]) -> dict[str, dict[str, list[dict]]]:
    out: dict[str, dict[str, list[dict]]] = {'allowed': {}, 'weakening': {}}
    for part in parts:
        for section, by_path in part.items():
            for path, entries in by_path.items():
                out[section].setdefault(path, []).extend(entries)
    return out


def load(legacy: Path, directory: Path | None = None) -> dict[str, dict[str, list[dict]]]:
    """The union of the legacy file and the declarations directory (default: the directory beside the legacy file)."""
    try:
        legacy_part = parse_legacy(legacy.read_text(encoding='utf-8'))
    except (OSError, UnicodeDecodeError) as exc:
        raise DeclarationError(f'{legacy} cannot be read: {exc}') from exc
    return union(legacy_part, read_dir(directory if directory is not None else legacy.parent / 'declarations'))


def _git(*args: str, cwd: str | None = None) -> str:
    proc = subprocess.run(['git', '-c', 'core.quotePath=false', *args], capture_output=True, cwd=cwd)
    if proc.returncode != 0:
        raise DeclarationError(f'git {" ".join(args[:3])} exited {proc.returncode}: '
                               f'{proc.stderr.decode("utf-8", "replace").strip()[:300]}')
    return proc.stdout.decode('utf-8', 'replace')


def base_records(base: str, legacy: Path, cwd: str | None, section: str) -> dict[str, list[dict]] | None:
    """The records of one section ('allowed' or 'weakening') at the merge base: the legacy file and the declarations
    directory beside it, read as load() reads them. {} where neither existed at the base. None when `legacy` is not
    inside the repository (a fixture): what is new cannot be known, so the caller must not judge by it."""
    top = Path(_git('rev-parse', '--show-toplevel', cwd=cwd).strip()).resolve()
    try:
        rel = legacy.resolve().relative_to(top).as_posix()
        reldir = (legacy.resolve().parent / 'declarations').relative_to(top).as_posix()
    except ValueError:
        return None
    where = f'the merge base {base[:7]}'
    try:
        old = {}
        if _git('ls-tree', '-z', base, '--', rel, cwd=cwd):
            old = parse_legacy(_git('cat-file', 'blob', f'{base}:{rel}', cwd=cwd))[section]
        files = {}
        for name in _git('ls-tree', '-r', '--name-only', '-z', base, '--', reldir, cwd=cwd).split('\0'):
            if name:
                files[name.rsplit('/', 1)[-1]] = _git('cat-file', 'blob', f'{base}:{name}', cwd=cwd)
        return union({section: old}, parse_dir(files))[section] if section in ('allowed', 'weakening') else {}
    except DeclarationError as exc:
        raise DeclarationError(f'{where}: {exc}') from exc


def new_in_change(head: dict[str, list[dict]], base: dict[str, list[dict]]) -> dict[str, list[dict]]:
    """The records of HEAD that the merge base does not hold (as a multiset: a copy of an old record is new)."""
    out = {}
    for path, entries in head.items():
        old = Counter(json.dumps(e, sort_keys=True, ensure_ascii=False) for e in base.get(path, []))
        fresh = []
        for e in entries:
            canon = json.dumps(e, sort_keys=True, ensure_ascii=False)
            if old[canon]:
                old[canon] -= 1
            else:
                fresh.append(e)
        if fresh:
            out[path] = fresh
    return out
