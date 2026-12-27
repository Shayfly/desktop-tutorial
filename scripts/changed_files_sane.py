"""changed_files_sane.py ANCHOR : every file changed since ANCHOR that is .json parses, and no changed file holds a
conflict marker (^<<<<<<< or ^>>>>>>>; a lone ^======= only beside one of them -- it is a markdown rule otherwise).
The same rule as scripts/commit_resolved.sh, for the `light` CI job. One ::error line per problem; exit 1 on any.

Law 8 (AGENTS.md; 2026-12-25): every ADDED line of every changed file, whatever its suffix or folder (.md, tests/, a
file with no suffix, the text inside a binary), is also read for
- a credential, by every pattern of omni_prod/secret_redaction.py (a pattern added there is used here with no change; its rules for
  names stand in _KEY_NAME and the _JSON_KEY rewriting);
- personal data (email, phone, payment card, Israeli identity number) in docs/evidence/ and smoke/.
A finding is FILE:LINE and a kind. THE VALUE IS NEVER PRINTED: the repository and its logs are public.
Only added lines, so an old fixture does not fail the pull request that touches its file. The redactor is generous (it
removes `token=anything`); a gate is not, so a value counts only when it can be a real one: see _literal. A fixture says
what it is inside the value (example, fixture, fake, dummy ...) or is put together at run time ('AIza' + 'x' * 35).
Not covered: personal data inside an image, a PDF or an archive (_NO_TEXT), a bare
word in a string of several lines of code, and a value added by one commit of a branch and removed by a later
one: it is absent from the diff but stays in the public history, so revoke it."""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from omni_prod import secret_redaction  # noqa: E402
from omni_prod.fact_canon import _FLAT_EMAIL  # noqa: E402  (bounded: a megabyte of base64 on one line is read in linear time)
from omni_prod.secret_scan import _is_filler, _looks_placeholder  # noqa: E402
from omni_prod.skill_units.links_tel.probe import _PHONE as _IL_PHONE  # noqa: E402

_HARD = re.compile(r'^(<<<<<<<|>>>>>>>)( |$)', re.M)
_MID = re.compile(r'^=======$', re.M)

# The patterns that match a NAME and a value: which group is the value. Every other pattern of the redactor is a shape
# of its own (AIza..., ghp_..., eyJ...), and the whole match is the value.
_VALUE = {'_BEARER': 2, '_NAMED': 2, '_KEY_NAME': 2, '_PGURL': 2, '_URL_CREDENTIALS': 3, '_COOKIE': 0, '_AUTH_OTHER': 0}
_MIN = {'_PGURL': 8, '_URL_CREDENTIALS': 8}                       # a database password; everything else 16, as secret_scan
_PATTERNS = {n: p for n, p in vars(secret_redaction).items() if isinstance(p, re.Pattern)}
# The *_KEY names
_PATTERNS['_KEY_NAME'] = re.compile(r'(?i)((?:(?:secret|private|signing|encryption|session|service|master|auth|role|admin|review)[_-]?key'
                                     r'(?:[_-]?base)?\d{0,3}|(?:api|access)[_-]?key\d{1,3}|passwd)\s*[=:]\s*)(?=([^\s,;]{1,400}))')
_MARKED = re.compile(r'example|fixture|placeholder|dummy|fake|sample|change[_-]?me|redacted|your[_-]|not[_-]?a[_-]?real', re.I)
_SAMPLE = re.compile(r'[a-z-]{0,40}password[a-z-]{0,40}\d{0,3}')      # a-long-password-123: how the tests write a named one, never a URL's
_CODE = ('.py', '.js', '.mjs', '.cjs', '.ts', '.tsx', '.jsx')
_JSON_KEY = re.compile(r'\\?["\']([^"\'\\]{1,80})\\?["\']\]?\s{0,8}([:=])')      # "password": "x", env["password"] = "x" -> password: "x"
# "Authorization": "Bearer x", h["Authorization"] = "Bearer x", set("Authorization", "Bearer x") -> Authorization: Bearer x
_AUTH_QUOTE = re.compile(r'(?i)\b(authorization)\\?["\'`]?\]?\s{0,8}[:=,]\s{0,8}[bfru]{0,2}\\?["\'`]')
# password: str = "v", env.TOKEN || "v"
_TYPED = re.compile(r'(?i)((?:key|secret|password|token)\w{0,20})'
                    r'(?:\s{0,8}:\s{0,8}[\w. |]{0,40}(?:\[[\w\[\]., |]{0,60}\][\w. |]{0,20})?=|["\']?[\])]?\s{0,8}(?:\|\||\?\?))\s{0,8}(?=["\'`])')
_MARKUP = re.compile(r'\*\*|</?(?:code|b|i|em|strong|kbd|span|pre)(?:\s[^<>]{0,120})?>')                       # **password:** v
_URLS = ('_PGURL', '_URL_CREDENTIALS')
_STRING_START = re.compile(r'(?:[bBrRfFuU]{0,2}|\\)["\'`]+')
_TO_THE_QUOTE = re.compile(r'([!-~]{1,200}?)\\?["\'`]')           # printable, no space
_TEMPLATE = re.compile(r'[${<\[(%]\s?[{(A-Za-z_]|[<>;,]|\)$')         # ${x}, {x}, <x>, f(x): code or a template, not a value
_IDENTIFIER = re.compile(r'[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*')
_WORD = r'(?:[a-z]{1,14}\d{0,2}|[a-z]{0,3}\d{1,4}[a-z]{0,2})'
_WORDS = re.compile(rf'{_WORD}(?:[-_./]{_WORD}){{2,12}}')         # bounded: unbounded, the two forms of _WORD double the time per word
_A_NAME = re.compile(r'(?:color|font|space|size|radius|shadow|sk)-.*|.*\.[a-z]{1,5}\d?', re.S)      # color-primary-500, tests/test_x2.py
_PEM_BODY = re.compile(r'[A-Za-z0-9+/=]{40}')
_NO_TEXT = ('.png', '.jpg', '.jpeg', '.webp', '.avif', '.gif', '.pdf', '.zip', '.gz', '.woff', '.woff2', '.mp4', '.mp3')
PERSONAL_PATHS = ('docs/evidence/', 'smoke/')
_NOT_A_PERSON = re.compile(r'(?i)(?:^(?:no-?reply|git)@|@(?:[\w-]+\.)*example\.\w+$|\.(?:example|test|invalid|local|localhost|internal'
                           r'|png|jpe?g|webp|avif|svg|gif|js|css|py)$|@users\.noreply\.github\.com$)')
_INTL_PHONE = re.compile(r'(?<![\w+])\+[1-9]\d{0,2}[ .-]?(?:\(?\d{1,4}\)?[ .-]?){2,4}\d{2,4}(?!\d)')
_LOCAL_PHONE = re.compile(r'(?<!\d)(?:972(?:[23489]|5\d|7\d)\d{7}|\(0\d{1,2}\)[ -]?\d{3}[ -]?\d{4})(?!\d)')   # wa.me/972..., (052) ...
_IN_A_WORD = re.compile(r'[\w.]\||\|\w')                           # 05... inside a digest or an id is not a phone
_CARD = re.compile(r'(?<![\w.-])[3-6]\d{3}(?:([ -]?)\d{4}\1\d{4}\1\d{4}|[ -]?\d{6}[ -]?\d{5})(?![\w.-])')
_IL_ID = re.compile(r'(?:ת[."״]?\s?ז\.?|תעודת זהות|מספר זהות|teudat zehut|identity number|id[_ ]number)\D{0,12}(\d{9})(?!\d)', re.I)


def _luhn(digits: str) -> bool:
    return sum(sum(divmod(int(d) * (1 + i % 2), 10)) for i, d in enumerate(reversed(digits))) % 10 == 0


def _literal(value: str, path: str, least: int, before: str = '', digit: bool = True) -> bool:
    """Can this be a real credential written in the file? Not a template, a marked fixture, a variable or a name.
    `before` is the line up to the value: in code, a bare identifier is an expression unless it is in a comment or string."""
    start = _STRING_START.match(value)
    text = value[start.end():] if start else value
    token = re.match(r'[A-Za-z0-9._~+/=$!@#%^&*-]*', text).group()
    whole = _TO_THE_QUOTE.match(text) if start else None          # "Xk7?mQ2)v": the quote ends the value, not its punctuation
    if whole and not _TEMPLATE.search(whole.group(1)):
        token = whole.group(1)
    if len(token) < least or digit and not re.search(r'\d', token) or not re.search(r'[A-Za-z]', token):
        return False
    if _MARKED.search(token) or _is_filler(token) or _looks_placeholder(token) or token.startswith('$'):
        return False
    if least > 8 and _A_NAME.fullmatch(token) and _WORDS.fullmatch(token.lstrip('./')):
        return False
    if least == 16 and _SAMPLE.fullmatch(token):
        return False
    if start or not path.endswith(_CODE):
        return True
    if text[len(token):].startswith('</'):                        # <p>password: x</p>
        return True
    if text[len(token):][:1] in ('(', '[', '{'):                  # a call or an index, also in code quoted by a test
        return False
    inside = '#' in before or '//' in before or any(before.count(q) % 2 for q in '"\'`')
    return inside or not _IDENTIFIER.fullmatch(token)


def _matches(name: str, pattern: re.Pattern, text: str):
    if name not in _URLS:
        yield from pattern.finditer(text)
        return
    for at in re.finditer('://', text):                           # its scheme is unbounded: quadratic on one long line
        yield from pattern.finditer(text[max(0, at.start() - 20):at.start() + 300])


def secrets_in(lines: list[tuple[int, str]], path: str) -> list[tuple[int, str]]:
    """[(line number, kind)] for the added lines [(number, text)] of one file."""
    out = []
    for i, (number, text) in enumerate(lines):
        if not path.endswith(_CODE):
            text = _MARKUP.sub('', text)
        plain, text = text, _JSON_KEY.sub(r'\1\2', _TYPED.sub(r'\1=', _AUTH_QUOTE.sub(r'\1: ', text)))
        for name, pattern in _PATTERNS.items():
            for line, m in [(t, m) for t in dict.fromkeys((text, plain)) for m in _matches(name, pattern, t)]:
                if name == '_PEM':                                # the header alone is a word in a doc or a regex
                    body = _PEM_BODY.search('\n'.join(t for _, t in lines[i:i + 8])[m.start():])
                    real = body is not None and not _is_filler(body.group())
                elif name in ('_NAMED', '_KEY_NAME'):
                    real = _literal(m.group(2), path, 16, line[:m.start(2)])
                elif name in _VALUE:                              # a URL or a header sits inside one string: literal text
                    value = m.group(_VALUE[name]) if _VALUE[name] else m.group()[len(m.group(1)):]
                    parts = [c.partition('=')[2] for c in value.split(';')] if name == '_COOKIE' else [value]
                    real = any(_literal('"' + v, path, _MIN.get(name, 16)) for v in parts)
                else:
                    real = _literal('"' + m.group(), path, 9, digit=name not in ('_AWS_KEY', 'STRIPE_KEY'))
                if real:
                    out.append((number, name.strip('_').lower()))
                    break
    return out


def personal_in(lines: list[tuple[int, str]]) -> list[tuple[int, str]]:
    out = []
    for number, text in lines:
        if any(not _NOT_A_PERSON.search(m.group()) for m in _FLAT_EMAIL.finditer(text)):
            out.append((number, 'email'))
        if any(not _is_filler(re.sub(r'\D', '', m.group())) and not _IN_A_WORD.search(text[:m.start()][-1:] + '|' + text[m.end():][:1])
               for p in (_IL_PHONE, _INTL_PHONE, _LOCAL_PHONE) for m in p.finditer(text)):
            out.append((number, 'phone'))
        if any(_luhn(re.sub(r'\D', '', m.group())) for m in _CARD.finditer(text)):
            out.append((number, 'payment card'))
        if any(_luhn(m.group(1)) for m in _IL_ID.finditer(text)):
            out.append((number, 'identity number'))
    return out


def added(anchor: str, path: str, root: Path) -> list[tuple[int, str]]:
    """The lines HEAD adds to PATH, numbered as in HEAD. --text reads a binary's bytes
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
    return out


def leaks(anchor: str, paths: list[str], root: Path) -> list[str]:
    out = []
    for p in paths:
        lines = added(anchor, p, root)
        named = [(0, p), (0, p.rsplit('.', 1)[0])] if (root / p).exists() else []       # line 0: the file's own name
        found = [(n, f'a credential ({k})') for n, k in secrets_in(named, '') + secrets_in(lines, p)]
        if p.startswith(PERSONAL_PATHS):
            readable = [] if p.lower().endswith(_NO_TEXT) else lines
            found += [(n, f'personal data ({k})') for n, k in personal_in(named + readable)]
        out += [f'{p}:{n}: {what}' for n, what in sorted(set(found))]
    return out


def withheld(lines: list[str], paths: list[str]) -> list[str]:
    """A path that itself holds a value is not printed, by any check."""
    for i, p in enumerate(paths):
        if any(line.startswith(f'{p}:0: ') for line in lines):
            lines = [line.replace(p, f'[changed path {i + 1}, name withheld]') for line in lines]
    return lines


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
            except (ValueError, RecursionError) as exc:
                out.append(f'{p}: invalid json ({exc})')
    return out


def main(argv: list[str]) -> int:
    root = Path(subprocess.run(['git', 'rev-parse', '--show-toplevel'], capture_output=True, text=True,
                               check=True).stdout.strip())
    changed = [p for p in subprocess.run(['git', 'diff', '--name-only', '--no-renames', '-z', argv[0], 'HEAD'], capture_output=True,
                                         text=True, check=True, cwd=root).stdout.split('\0') if p]
    found = withheld(problems(changed, root) + leaks(argv[0], changed, root), changed)
    for line in found:
        print(f'::error title=changed files::{line}'[:400])               # cut after a name is withheld, never before
    print(f'::notice title=changed files::{len(changed)} changed, {len(found)} problem(s)')
    return 1 if found else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
