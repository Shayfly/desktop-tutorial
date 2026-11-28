# Declarations as files — `docs/identity/declarations/`

The owner, 2026-11-28 ("כן מאשר"). `docs/identity/allowed-deletions.json` grew past 1000 records and every pull request
appended to the same lines, so each merge to main conflicted every other open pull request. **Only the storage changed.**
The rules, the signatures and the checks (`scripts/deletions_declared.py`, `scripts/weakening_declared.py`) are the same.

## What is stored where

| Where | What |
|---|---|
| `docs/identity/allowed-deletions.json` | the legacy file: unchanged, still valid, still appended to. Editing it still needs its own self-record. |
| `docs/identity/declarations/<kind>-<16 hex>.json` | one declaration per file, `kind` is `deletion` or `weakening`. |

Both are read as one union (`scripts/declarations.py`). A declaration file is a **new file**: it deletes no line, so it
needs no self-record, and two branches never edit the same file.

## Writing one

Commit the change first, then:

```bash
python3 scripts/declare.py origin/main deletion  --path PATH --reason "..." --pr N --author claude --reviewer shai \
    --reviewed-at YYYY-MM-DD --signature-note "..."
python3 scripts/declare.py origin/main weakening --path PATH  (same fields)
```

The digest is measured from the diff, never typed (`deletion`: the sha256 of the lines removed, or the removed blob of a
binary; `weakening`: one file per added weakening of PATH, with its net count). `--reviewer` and `--signature-note` have no
default: the tool signs for nobody. The signature rules are CLAUDE.md section 8 (the owner signs; an agent that writes
`shai` records the instruction and its date in `signature_note`).

## What the loader refuses (exit 2, never a pass)

A file whose name is not `<kind>-<sha256(path + "\n" + digest)[:16]>.json`; an unknown kind or key; a missing key; a key
that appears twice; invalid JSON; a path outside the repository; a file that is not `.json`. The name is a function of
`(kind, path, digest)`, so a duplicate cannot exist: a second file would carry the first one's name or a wrong one.
Consequence: the same change cannot be declared twice in the directory. If a later change deletes exactly the same lines
of the same path again, declare that one in the legacy file.

## A declaration is never silently removed

Deleting or editing a declaration file deletes lines of a file, which `deletions_declared.py` already measures: it fails
until a declaration (itself a new file, signed by someone other than the author) covers exactly those lines.

## Legacy file, repeated keys

The legacy file is parsed with `object_pairs_hook`: a key that appears twice (a merge that kept both sides) is unioned,
all records kept, instead of JSON's last-wins that silently dropped the earlier ones (warehouse 138).

Tests: `tests/test_declaration_dir.py`; controls: `tests/negative_controls/declaration_dir.json`.
