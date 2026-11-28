"""Write a declaration as its own file (owner 2026-11-28; storage described in scripts/declarations.py).

    python3 scripts/declare.py ANCHOR deletion  --path PATH --reason ... --pr ... --author ... --reviewer ... \\
                               --reviewed-at YYYY-MM-DD --signature-note "..."
    python3 scripts/declare.py ANCHOR weakening --path PATH  (same fields)

The digest is measured, never typed: for a deletion the sha256 of the lines `git diff -U0 ANCHOR HEAD -- PATH` removes
(`deletions_declared.py ANCHOR --digest PATH`), or the removed blob of a binary PATH (`--blob`); for a weakening, the
line_sha256 and net count of every weakening the change adds to PATH (what weakening_declared.py would ask for), one file
each. Commit first, declare after: it reads HEAD.

Nothing is signed for anyone. --reviewer and --signature-note have no default; this writes what it is given, and the
checks (deletions_declared.judge, weakening_declared.unsigned) decide whether it is a valid signature. An existing file
is never overwritten (the name is the content's, so it is the same declaration already). Exit 0 and one line per file
written; exit 1 when there is nothing to declare or a file exists; exit 2 when git cannot be read.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import declarations as DECL  # noqa: E402
import deletions_declared as DD  # noqa: E402
import weakening_declared as W  # noqa: E402


def _signature(args) -> dict:
    return {'reason': args.reason, 'pr': args.pr, 'author': args.author, 'reviewer': args.reviewer,
            'reviewed_at': args.reviewed_at, 'signature_note': args.signature_note}


def build(args, cwd: str | None = None) -> list[dict]:
    """The records this change needs for args.path; [] when it needs none."""
    if args.kind == 'deletion':
        binaries = DD.removed_binaries(args.anchor, cwd)
        if args.path in binaries:
            return [{'kind': 'deletion', 'path': args.path, 'deleted_blob': binaries[args.path], **_signature(args)}]
        lines = DD.deleted_lines(args.anchor, args.path, cwd)
        if not lines:
            return []
        return [{'kind': 'deletion', 'path': args.path, 'deleted_sha256': DD.digest(lines), **_signature(args)}]
    found, _, _ = W.measure(W.merge_base(args.anchor, cwd), 'HEAD', cwd)
    return [{'kind': 'weakening', 'path': path, 'line_sha256': W.line_digest(path, text), 'count': f['net'],
             **_signature(args)}
            for (path, text), f in sorted(found.items(), key=lambda kv: kv[1]['lines'][0]) if path == args.path]


def _on_base(anchor: str, target: Path, cwd: str | None) -> bool:
    """Is this declaration file part of the merge base of ANCHOR and HEAD (declared by an earlier change)?"""
    try:
        base = W.merge_base(anchor, cwd)
        top = Path(W._git('rev-parse', '--show-toplevel', cwd=cwd).strip()).resolve()
        rel = target.resolve().relative_to(top).as_posix()
        return bool(W._git('ls-tree', '-z', base, '--', rel, cwd=cwd))
    except (W.Unreadable, ValueError):
        return False


def main(argv: list[str], cwd: str | None = None) -> int:
    parser = argparse.ArgumentParser(prog='declare.py', description=__doc__.split('\n')[0])
    parser.add_argument('anchor')
    parser.add_argument('kind', choices=DECL.KINDS)
    parser.add_argument('--path', required=True)
    parser.add_argument('--reason', required=True)
    parser.add_argument('--pr', required=True)
    parser.add_argument('--author', required=True)
    parser.add_argument('--reviewer', required=True)
    parser.add_argument('--reviewed-at', required=True, dest='reviewed_at')
    parser.add_argument('--signature-note', required=True, dest='signature_note')
    parser.add_argument('--dir', default=str(DECL.DIR), help='the declarations directory (default: the repository one)')
    args = parser.parse_args(argv)
    try:
        records = build(args, cwd)
    except (subprocess.CalledProcessError, W.Unreadable) as exc:
        print(f'::error title=declare::nothing measured: {exc}')
        return 2
    if not records:
        print(f'::error title=declare::{args.path}: this change {"deletes no line" if args.kind == "deletion" else "adds no weakening"} '
              f'from {args.anchor}: nothing to declare')
        return 1
    directory = Path(args.dir)
    written = []
    for record in records:
        name = DECL.file_name(record['kind'], record['path'], DECL.digest_of(record))
        DECL.check_file(name, json.dumps(record))               # the file this writes is one the loader accepts
        target = directory / name
        if target.exists():
            if _on_base(args.anchor, target, cwd):
                print(f'::error title=declare::{target.name} is already on {args.anchor}: an EARLIER change declared this '
                      f'{record["kind"]} of {record["path"]}. A file covers one change and its name is its content, so a '
                      f'repeat of the same {"line" if record["kind"] == "weakening" else "deletion"} cannot be a second '
                      f'file: declare it with a NEW record in docs/identity/allowed-deletions.json (the legacy file)')
            else:
                print(f'::error title=declare::{target} exists: this exact change is already declared')
            return 1
        written.append((target, record))
    directory.mkdir(parents=True, exist_ok=True)
    for target, record in written:
        target.write_text(json.dumps(record, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
        print(f'declared {record["kind"]} {record["path"]} -> {target}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
