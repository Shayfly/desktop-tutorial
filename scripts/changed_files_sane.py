"""changed_files_sane.py ANCHOR : every file changed since ANCHOR that is .json parses, and no changed file holds a
conflict marker (^<<<<<<< or ^>>>>>>>; a lone ^======= only beside one of them -- it is a markdown rule otherwise).
The same rule as scripts/commit_resolved.sh, for the `light` CI job. One ::error line per problem; exit 1 on any.

Law 8 (AGENTS.md; 2026-12-25): every ADDED line of every changed file, whatever its suffix or folder (.md, tests/, a
file with no suffix, the text inside a binary), is also read for
- a credential, by every pattern of omni_prod/secret_redaction.py (a pattern added there is used here with no change);
- personal data (email, phone, payment card, Israeli identity number) in docs/evidence/ and smoke/.
A finding is FILE:LINE and a kind. THE VALUE IS NEVER PRINTED: the repository and its logs are public.
Only added lines, so an old fixture does not fail the pull request that touches its file. The redactor is generous (it
removes `token=anything`); a gate is not, so a value counts only when it can be a real one: see _literal. A fixture says
what it is inside the value (example, fixture, fake, dummy ...) or is put together at run time ('AIza' + 'x' * 35).
Not covered: personal data inside an image (no text), and a value added by one commit of a branch and removed by a later
one: it is absent from the diff but stays in the public history, so revoke it."""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from omni_prod import secret_redaction  # noqa: E402
from omni_prod.build_incidents import _EMAIL  # noqa: E402
from omni_prod.secret_scan import _is_filler, _looks_placeholder  # noqa: E402
from omni_prod.skill_units.links_tel.probe import _PHONE as _IL_PHONE  # noqa: E402

_HARD = re.compile(r'^(<<<<<<<|>>>>>>>)( |$)', re.M)
_MID = re.compile(r'^=======$', re.M)

# The patterns that match a NAME and a value: which group is the value. Every other pattern of the redactor is a shape
# of its own (AIza..., ghp_..., eyJ...), and the whole match is the value.
_VALUE = {'_BEARER': 2, '_NAMED': 2, '_KEY_NAME': 2, '_PGURL': 2, '_URL_CREDENTIALS': 3, '_COOKIE': 0, '_AUTH_OTHER': 0}
_MIN = {'_PGURL': 8, '_URL_CREDENTIALS': 8}                       # a database password; everything else 16, as secret_scan
_PATTERNS = {n: p for n, p in vars(secret_redaction).items() if isinstance(p, re.Pattern)}
# Names the redactor's _NAMED does not read (it stops at `secret=`): OMNI_SECRET_KEY=..., signing_key: ...
_PATTERNS['_KEY_NAME'] = re.compile(r'(?i)((?:secret|private|signing|encryption)[_-]?key\s*[=:]\s*)([^\s,;]+)')
_MARKED = re.compile(r'example|fixture|placeholder|dummy|fake|sample|change[_-]?me|redacted|your[_-]|not[_-]?a[_-]?real', re.I)
_CODE = ('.py', '.js', '.mjs', '.cjs', '.ts', '.tsx', '.jsx')
_JSON_KEY = re.compile(r'\\?["\']\s*([:=])')                         # "password": "x" -> password: "x"
_PEM_BODY = re.compile(r'[A-Za-z0-9+/=]{40}')
PERSONAL_PATHS = ('docs/evidence/', 'smoke/')
_NOT_A_PERSON = re.compile(r'(?i)(?:^(?:no-?reply|git)@|@(?:[\w-]+\.)*example\.\w+$|\.(?:example|test|invalid|local|localhost|internal'
                           r'|png|jpe?g|webp|svg|gif|js|css|py)$|@users\.noreply\.github\.com$)')
_INTL_PHONE = re.compile(r'(?<![\w+])\+[1-9]\d{0,2}[ .-]?(?:\(?\d{1,4}\)?[ .-]?){2,4}\d{2,4}(?!\d)')
_IN_A_WORD = re.compile(r'[A-Za-z0-9_]')                           # 05... inside a digest or an id is not a phone
_CARD = re.compile(r'(?<![\w.-])[3-6]\d{3}(?:([ -]?)\d{4}\1\d{4}\1\d{4}|[ -]?\d{6}[ -]?\d{5})(?![\w.-])')
_IL_ID = re.compile(r'(?:ת\.?\s?ז\.?|תעודת זהות|מספר זהות|teudat zehut|identity number|id number)\D{0,12}(\d{9})(?!\d)', re.I)


def _luhn(digits: str) -> bool:
    return sum(sum(divmod(int(d) * (1 + i % 2), 10)) for i, d in enumerate(reversed(digits))) % 10 == 0


def _literal(value: str, path: str, least: int) -> bool:
    """Can this be a real credential written in the file? Not a template, a marked fixture, a variable or a word."""
    text = value.lstrip('\\"\'`')
    quoted = text != value
    token = re.match(r'[A-Za-z0-9._~+/=$!@#%^&*-]*', text).group()
    rest = text[len(token):]
    if len(token) < least or not re.search(r'\d', token) or not re.search(r'[A-Za-z]', token):
        return False
    if _MARKED.search(token) or _is_filler(token) or _looks_placeholder(token) or token.startswith('$'):
        return False
    if path.endswith(_CODE) and not quoted:                       # an expression: settings.key2, digest(x), row["t1"]
        return False
    return rest[:1] not in ('(', '[', '{', '<')


def secrets_in(lines: list[tuple[int, str]], path: str) -> list[tuple[int, str]]:
    """[(line number, kind)] for the added lines [(number, text)] of one file."""
    out = []
    for i, (number, text) in enumerate(lines):
        text = _JSON_KEY.sub(r'\1', text)
        for name, pattern in _PATTERNS.items():
            for m in pattern.finditer(text):
                if name == '_PEM':                                # the header alone is a word in a doc or a regex
                    body = '\n'.join(t for _, t in lines[i:i + 8])
                    real = bool(_PEM_BODY.search(body[m.start():])) and not _MARKED.search(body[m.start():])
                elif name in _VALUE:
                    value = m.group(_VALUE[name]) if _VALUE[name] else m.group()[len(m.group(1)):]
                    if name == '_COOKIE':
                        value = value.partition('=')[2]
                    # a URL or a header sits inside one string: its value is literal text, never an expression
                    real = _literal(value if name in ('_NAMED', '_KEY_NAME') else '"' + value, path, _MIN.get(name, 16))
                else:
                    real = _literal('"' + m.group(), path, 1)
                if real:
                    out.append((number, name.strip('_').lower()))
                    break
    return out


def personal_in(lines: list[tuple[int, str]]) -> list[tuple[int, str]]:
    out = []
    for number, text in lines:
        if any(not _NOT_A_PERSON.search(m.group()) for m in _EMAIL.finditer(text)):
            out.append((number, 'email'))
        if any(not _is_filler(re.sub(r'\D', '', m.group())) and not _IN_A_WORD.search(text[:m.start()][-1:] + '|' + text[m.end():][:1])
               for p in (_IL_PHONE, _INTL_PHONE) for m in p.finditer(text)):
            out.append((number, 'phone'))
        if any(_luhn(re.sub(r'\D', '', m.group())) for m in _CARD.finditer(text)):
            out.append((number, 'payment card'))
        if any(_luhn(m.group(1)) for m in _IL_ID.finditer(text)):
            out.append((number, 'identity number'))
    return out


def added(anchor: str, path: str, root: Path) -> tuple[list[tuple[int, str]], bool]:
    """The lines HEAD adds to PATH, numbered as in HEAD, and whether the file is binary. --text reads a binary's bytes
    too; a NUL is dropped, so UTF-16 text is read as well."""
    raw = subprocess.run(['git', 'diff', '-U0', '--text', '--no-color', '--no-ext-diff', '--no-textconv', '--no-renames',
                          anchor, 'HEAD', '--', f':(literal){path}'], capture_output=True, check=True, cwd=root).stdout
    out, number, body = [], 0, False
    for line in raw.split(b'\n'):
        hunk = re.match(rb'@@ -\d+(?:,\d+)? \+(\d+)', line)
        if hunk:
            number, body = int(hunk.group(1)), True
        elif body and line.startswith(b'+'):
            out.append((number, line[1:].replace(b'\0', b'').decode('utf-8', 'replace')))
            number += 1
    return out, b'\0' in raw


def leaks(anchor: str, paths: list[str], root: Path) -> list[str]:
    out = []
    for p in paths:
        lines, binary = added(anchor, p, root)
        found = [(n, f'a credential ({k})') for n, k in secrets_in(lines, p)]
        if p.startswith(PERSONAL_PATHS) and not binary:
            found += [(n, f'personal data ({k})') for n, k in personal_in(lines)]
        out += [f'{p}:{n}: {what}' for n, what in sorted(set(found))]
    return out


def problems(paths: list[str], root: Path) -> list[str]:
    out = []
    for p in paths:
        f = root / p
        if not f.is_file():
            continue                                    # deleted in this change
        try:
            text = f.read_text(encoding='utf-8')
        except UnicodeDecodeError:
            continue                                    # binary: no markers, no json
        hard = len(_HARD.findall(text))
        if hard:
            out.append(f'{p}: {hard + len(_MID.findall(text))} conflict marker line(s)')
        if p.endswith('.json'):
            try:
                json.loads(text)
            except ValueError as exc:
                out.append(f'{p}: invalid json ({exc})'[:200])
    return out


def main(argv: list[str]) -> int:
    root = Path(subprocess.run(['git', 'rev-parse', '--show-toplevel'], capture_output=True, text=True,
                               check=True).stdout.strip())
    changed = [p for p in subprocess.run(['git', 'diff', '--name-only', '--no-renames', '-z', argv[0], 'HEAD'], capture_output=True,
                                         text=True, check=True, cwd=root).stdout.split('\0') if p]
    found = problems(changed, root) + leaks(argv[0], changed, root)
    for line in found:
        print(f'::error title=changed files::{line}')
    print(f'::notice title=changed files::{len(changed)} changed, {len(found)} problem(s)')
    return 1 if found else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
