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
that appears twice; invalid JSON; a field that is not a string (`pr` may also be a whole number); a file that names both
digest keys or neither; a digest that is not 40 or 64 lowercase hex characters (the whole string: no trailing text or
newline); a `reviewed_at` that is not `YYYY-MM-DD` (whole string); a `count` that is not a whole number of at least 1; a
path outside the repository; a file that is not `.json`; a subdirectory; a file that cannot be read (not UTF-8, a
dangling symlink, a directory that cannot be listed) and JSON nested too deep. The same exit 2 applies to the legacy file when it is not UTF-8. The name is a function of
`(kind, path, digest)`, so a duplicate cannot exist: a second file would carry the first one's name or a wrong one.
Consequence: a (kind, path, digest) has one file for good. A LATER change that repeats the same thing -- the same
weakening line added again (the realistic case: `|| true` on the same line), or the same lines of the same path deleted
again -- cannot add a second file, and the file already on main covers only the change it was written for. Declare the
repeat with a NEW record in the legacy file. `declare.py` says so ("an EARLIER change declared this") when the file it
would write is already on the merge base; it says "this exact change is already declared" only when it is this change's
own file.

## A declaration is never silently removed

Deleting or editing a declaration file deletes lines of a file, which `deletions_declared.py` already measures: it fails
until a declaration (itself a new file, signed by someone other than the author) covers exactly those lines.

## Legacy file, repeated keys

The legacy file is parsed with `object_pairs_hook`. A key that appears twice **at the three levels where a merge that
kept both sides produces it** is unioned, all records kept, instead of JSON's last-wins that silently dropped the earlier
ones (warehouse 138): the top level (`"allowed"` twice), a section (a path twice) and a path (a record or a list of
records twice). A key repeated **inside a record** (`"reviewer"` twice, at any depth) is refused with exit 2: the hook
used to turn it into a list, which passed the author-is-not-the-reviewer check in both scripts, while main reads the
file last-wins and refuses it (review of #578, B1). A list inside a list (`[[{record}]]`) is refused too: main ignores
it, so reading it would give a record main does not see.

## A new record must cover a change (S1)

A deletion record that is NEW in a change (absent at the merge base, in the legacy file or the directory) and matches no
deletion that change makes is an error (exit 1): a signed file added now would pre-authorise somebody's later deletion of
those lines. `weakening_declared.py` already did this for weakenings. Not refused: a record main already holds, an
edit of one (same path and digest at the merge base), and a record with no digest (it can never match a change). A declarations file outside the repository (a test fixture) has no merge base to compare with, so this check does not apply to it.

## Reviewer names are compared by identity (S5)

Both scripts compare `scripts/declarations.py identity()`: NFKC, no Unicode format characters (zero-width space and
joiners, BOM), case-folded, `-`, `_` and whitespace alike, first word. `Claude Code`, `claude-code`, `CLAUDE`, a
zero-width character after `claude`, full-width letters are all `claude`; `pending review` is `pending`. A reviewer whose
identity is the author's, or `claude`, `pending`, `author` or empty, is not a reviewer. **Limit:** this catches spellings,
not people. Any other name is still a name an author can type; telling the owner from the author needs a signed identity
(a separate decision for the owner). `scripts/identity_declared.py` keeps its own raw-string check (not changed here).

## Known limit: first match

`deletions_declared.judge` takes the first record of a path whose digest matches. A pending legacy record for the same
path and digest therefore hides a signed record from the directory (the legacy entries come first in the union). Nothing
is wrongly accepted, but the path is reported as unreviewed until the pending record is removed or signed. Not changed
by the directory (review of #578, N4).

## Moving a file out is a deletion

`deletions_declared.py` measures with `git diff --numstat --no-renames`. With rename detection a 100% rename shows
`0 0`, so a declaration file, or a test, moved with `git mv` out of its place counted no deleted line and passed (review
of #578, I1). Now the old path is a deletion of every line it held and must be declared like one.
`weakening_declared.py` keeps `-M` on purpose: it pairs a renamed file's old and new lines so a move inside one family
adds no weakening. A file renamed INTO a family it was not read as (`tests/fixtures/data.txt` or
`tests/negative_controls/x.json` to `tests/conftest.py`) is treated as wholly added, because -M showed it no added line
(second review of #578, S2).

Tests: `tests/test_declaration_dir.py`; controls: `tests/negative_controls/declaration_dir.json`.
