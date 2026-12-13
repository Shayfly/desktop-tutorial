"""Which edits the repairer may make to a test the builder wrote (DECISIONS 8, the owner 2026-11-17).

"148 doors" (bld_77899122): the builder's test looked for the phone in the customer's form and the app stored it
normalised; the repairer was told never to touch tests, so three rounds burned. The owner's decision, restricted:

1. A test whose changed line carries a CUSTOMER FACT (phone, price, address, opening hours) is never edited by the
   repairer: the customer's words are the truth, so the code changes, not the test.
2. Any other edit to a test the builder wrote IN THIS BUILD may only change an EXPECTED VALUE: the same assert line
   with different literals. No assert is removed, added or rewritten; no other line of the test changes.
2b. (2026-11-30, bld_c64120ec) One more allowed edit: a `for X in (<literals only>):` line that feeds asserts may gain or
   lose literals, when the loop body is untouched and still asserts on X, the tuple keeps at least one literal, and no
   literal is a customer fact. An emptied tuple, a tuple that is no longer literals, another loop variable, or a loop
   whose asserts are gone is refused as before. Strict (the owner, review of #617): also refused are an empty or
   whitespace-only literal added or removed (`""` is inside every text, so `assert s not in t` could never fail), a
   literal removed that the customer's own words contain verbatim, a tuple that shrinks by more than half, and a tuple
   that gains a duplicate. A tuple written over several lines (black) is read as one line. The same empty-literal
   refusal holds for the single-literal assert edit (`assert "" in t`).
3. Every allowed edit is counted in the build report (`test_edits`).
4. The same expected value fixed twice in one build escalates: the loop stops (`test_value_fixed_twice`).

Anything else is reverted to the round's version of the file, and the repairer is told why.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

from .repair_contracts import _TEST_FILE

_STRING = re.compile(r'''(?:[rbuf]{0,2})("""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')''', re.I)
_NUMBER = re.compile(r'(?<![\w.])-?\d+(?:\.\d+)?(?![\w.])')
_ASSERTS = re.compile(r'^\s*(?:assert\b|self\.assert\w*\(|expect\()')

_PHONE_DIGITS = re.compile(r'(?<!\d)(?:\+?972|0)[\d\-\s]{7,12}\d(?!\d)')
_HOURS = re.compile(r'\b\d{1,2}:\d{2}\b')
_PRICE = re.compile(r'(?:₪\s*(\d[\d,.]*)|(\d[\d,.]*)\s*(?:₪|ש"ח|ש״ח|שקלים|שקל|ils|nis))', re.I)
_STREET = re.compile(r"(?:רחוב|רח['׳]|שדרות|שד['׳]|דרך|סמטת|כיכר)\s+((?:[֐-׿\"'׳״-]+\s+){0,3}?)(\d{1,4})")


@dataclass
class CustomerFacts:
    phones: set = field(default_factory=set)       # national digits, e.g. 048123456
    hours: set = field(default_factory=set)        # HH:MM, zero-padded
    prices: set = field(default_factory=set)       # digits only
    streets: set = field(default_factory=set)      # street-name words (3+ letters)
    text: str = ''                                 # the customer's own words (request + approved brief), casefolded

    def found_in(self, line: str) -> str:
        """The kind of customer fact `line` carries, or ''."""
        digits = re.sub(r'\D', '', line)
        if any(p in digits or p.lstrip('0') in digits for p in self.phones):
            return 'phone'
        if any(_pad(h) in self.hours for h in _HOURS.findall(line)):
            return 'hours'
        nums = {re.sub(r'\D', '', n) for n in _NUMBER.findall(line)}
        if self.prices & nums:
            return 'price'
        if any(w in line for w in self.streets):
            return 'address'
        return ''


def _pad(h: str) -> str:
    a, b = h.split(':')
    return f'{int(a):02d}:{b}'


def customer_facts(text: str) -> CustomerFacts:
    """The facts the customer gave, from the request and the approved brief they confirmed."""
    text = text or ''
    facts = CustomerFacts(text=text.casefold())
    for m in _PHONE_DIGITS.finditer(text):
        d = re.sub(r'\D', '', m.group(0))
        if d.startswith('972'):
            d = '0' + d[3:]
        if 9 <= len(d) <= 10:
            facts.phones.add(d)
    facts.hours = {_pad(h) for h in _HOURS.findall(text)}
    for m in _PRICE.finditer(text):
        d = re.sub(r'\D', '', (m.group(1) or m.group(2) or '').split('.')[0])
        if d:
            facts.prices.add(d)
    for m in _STREET.finditer(text):
        facts.streets |= {w.strip('"\'׳״') for w in m.group(1).split() if len(w.strip('"\'׳״')) >= 3}
    return facts


_FOR_LITERALS = re.compile(r'^(\s*)for\s+(\w+)\s+in\s+([(\[])(.*)([)\]])\s*:\s*(?:#.*)?$')


_FOR_OPEN = re.compile(r'^\s*for\s+\w+\s+in\s+[(\[]\s*$')
_FOR_CLOSE = re.compile(r'^\s*[)\]]\s*:\s*(?:#.*)?$')
_QUOTED = re.compile(r"""^[rbuf]{0,2}(\"\"\"|'''|"|')([\s\S]*)\1$""", re.I)
MAX_TUPLE_LINES = 80


def _collapse(text: str) -> list:
    """The lines of `text`, where a `for X in (` ... `):` written over several lines (black) is ONE line, so a literal
    added or removed inside it is read like one on a single-line tuple. No closing line within MAX_TUPLE_LINES: untouched."""
    lines = text.splitlines()
    out, i = [], 0
    while i < len(lines):
        if _FOR_OPEN.match(lines[i]):
            for j in range(i + 1, min(len(lines), i + 1 + MAX_TUPLE_LINES)):
                if _FOR_CLOSE.match(lines[j]):
                    inner = ' '.join(x.strip() for x in lines[i + 1:j])
                    out.append(lines[i].rstrip() + inner + lines[j].strip())
                    i = j + 1
                    break
            else:
                out.append(lines[i])
                i += 1
            continue
        out.append(lines[i])
        i += 1
    return out


def _value(literal: str) -> str:
    """A string literal as the text it stands for (`'x'`, `b"x"` -> `x`); a number is itself."""
    m = _QUOTED.match(literal)
    return m.group(2) if m else literal


def _blank(literal: str) -> bool:
    return bool(_QUOTED.match(literal)) and not _value(literal).strip()


def _said_by_customer(literal: str, facts: CustomerFacts) -> bool:
    v = _value(literal).strip().casefold()
    return bool(v) and bool(facts.text) and re.search(rf'(?<!\w){re.escape(v)}(?!\w)', facts.text) is not None


def _tuple_refusal(old: tuple, new: tuple, facts: CustomerFacts) -> str:
    """Why changing a loop's literals from `old` to `new` is refused (strict), or ''."""
    removed = [x for x in old if x not in new]
    added = [x for x in new if x not in old]
    if any(_blank(x) for x in removed + added):
        return 'an empty literal was added or removed: "" is inside every text, so the check could never fail'
    said = next((x for x in removed if _said_by_customer(x, facts)), None)
    if said is not None:
        return (f"the literal {said} was removed, and the customer's own words contain it: the page must not show it, "
                'the test must not stop checking it')
    if len(new) * 2 < len(old):
        return f'the tuple shrank from {len(old)} to {len(new)} literals: more than half of what it checked is gone'
    if len(new) - len(set(new)) > len(old) - len(set(old)):
        return 'the tuple gained a duplicate literal'
    return ''


def _loop_literals(line: str):
    """(indent, variable, literals) of `for X in (<string/number literals only>):`, or None for any other line."""
    m = _FOR_LITERALS.match(line)
    if not m:
        return None
    inner = m.group(4)
    lits = _STRING.findall(inner) + _NUMBER.findall(_STRING.sub('S', inner))
    # only literals, commas and spaces may be left: a call, a name or a comprehension is not a tuple of literals
    rest = _NUMBER.sub('', _STRING.sub('', inner))
    if re.sub(r'[\s,]', '', rest):
        return None
    return m.group(1), m.group(2), tuple(lits)


def _loop_feeds_assert(lines: list, idx: int, var: str) -> bool:
    """Does the body of the `for` at lines[idx] still hold an assert that uses `var`?"""
    base = len(lines[idx]) - len(lines[idx].lstrip())
    for line in lines[idx + 1:]:
        if line.strip() and len(line) - len(line.lstrip()) <= base:
            break
        if _ASSERTS.match(line) and re.search(rf'\b{re.escape(var)}\b', line):
            return True
    return False


def _skeleton(line: str) -> str:
    return _NUMBER.sub('N', _STRING.sub('S', line)).strip()


def _literals(line: str) -> tuple:
    return tuple(_STRING.findall(line)) + tuple(_NUMBER.findall(_STRING.sub('S', line)))


@dataclass(frozen=True)
class Verdict:
    allowed: bool
    reason: str
    edits: tuple = ()      # ((skeleton, old literals, new literals), ...)


def judge(old: str, new: str, facts: CustomerFacts) -> Verdict:
    """May the repairer turn test file `old` into `new`?"""
    a, b = _collapse(old), _collapse(new)
    edits = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if tag == 'equal':
            continue
        if tag != 'replace' or (i2 - i1) != (j2 - j1):
            return Verdict(False, 'a line of the test was added or removed; only an expected value may change')
        for k, (x, y) in enumerate(zip(a[i1:i2], b[j1:j2])):
            lx, ly = _loop_literals(x), _loop_literals(y)
            if lx and ly:
                if lx[:2] != ly[:2]:
                    return Verdict(False, f'the loop of the test was rewritten, not just its values: {x.strip()[:80]}')
                if not ly[2]:
                    return Verdict(False, f'the loop of the test was emptied: {x.strip()[:80]}')
                if not _loop_feeds_assert(b, j1 + k, ly[1]):
                    return Verdict(False, f'the loop no longer asserts on {ly[1]}: {x.strip()[:80]}')
                fact = facts.found_in(x) or facts.found_in(y)
                if fact:
                    return Verdict(False, f'the loop checks the customer\'s {fact}; the code must show it as given')
                why = _tuple_refusal(lx[2], ly[2], facts)
                if why:
                    return Verdict(False, f'{why}: {x.strip()[:80]}')
                # one key per loop of the file (its place among the literal loops), so two different loops fixed once
                # each are not "the same value twice"
                nth = sum(1 for line in b[:j1 + k] if _loop_literals(line))
                edits.append((f'for {lx[1]} in (...) #{nth}', lx[2], ly[2]))
                continue
            if not _ASSERTS.match(x):
                return Verdict(False, f'a non-assert line changed: {x.strip()[:80]}')
            if _skeleton(x) != _skeleton(y):
                return Verdict(False, f'an assert was rewritten, not just its expected value: {x.strip()[:80]}')
            kind = facts.found_in(x)
            if kind:
                return Verdict(False, f'the assert checks the customer\'s {kind}; the code must show it as given')
            if any(p != q and _blank(q) for p, q in zip(_literals(x), _literals(y))):
                return Verdict(False, f'the assert now checks an empty literal, which is inside every text: {x.strip()[:80]}')
            edits.append((_skeleton(x), _literals(x), _literals(y)))
    return Verdict(True, 'expected value only', tuple(edits))


# a string literal WITH its prefix (r, b, u, f, rb ...): the prefix is part of what a literal means (an f-string runs code)
_PREFIXED = re.compile(r'''([rbufRBUF]{0,2})("""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')''')
_ADDRESS = '148ai-asset://image/'
_PATH = 'assets/148ai-image-'
_EXTENSIONS = ('webp', 'jpg', 'png')


def _fixed_literals(old: str) -> set:
    """The ONLY literals a literal that holds the image address may become: the address prefix replaced by the path
    prefix (a pattern such as `148ai-asset://image/\\d+` keeps its tail), or an exact address `...image/N` replaced by
    `assets/148ai-image-N.<webp|jpg|png>`. Everything else in the literal stays byte for byte."""
    out = {old.replace(_ADDRESS, _PATH)}
    for ext in _EXTENSIONS:
        out.add(re.sub(r'148ai-asset://image/(\d+)(?![\d\\])', lambda m: f'{_PATH}{m.group(1)}.{ext}', old))
    out.discard(old)
    return out


def judge_marker_fix(old: str, new: str, flagged: list) -> Verdict:
    """May round-0 pre-flight turn test file `old` into `new` to remove the `148ai-asset://` address a test expects?

    The only allowance (bld_85c75f5d, 2026-12-13): on the FLAGGED statements, a string literal that holds the image
    address becomes the same literal with that address replaced by the image path (`_fixed_literals`). Everything else is
    refused: a line count that changes, a line outside the flagged ones that changes, anything but string literals changing
    on a flagged line (an operator, a number, a name: `== 10` stays `== 10`), a literal that does not hold the address
    changing, a prefix that changes (an f-string runs code in its braces), any other replacement text (unicode look-alikes,
    an optional group, a comment group), or the address still there. `flagged` is [{'line', 'end_line'}, ...] of
    omni_prod.asset_markers.marker_expecting_tests for this file."""
    a, b = old.splitlines(), new.splitlines()
    if len(a) != len(b):
        return Verdict(False, 'a line of the test was added or removed; only the address in a flagged line may change')
    ranges = sorted({(int(f['line']), int(f['end_line'])) for f in flagged})
    allowed = {n for lo, hi in ranges for n in range(lo, hi + 1)}
    for n, (x, y) in enumerate(zip(a, b), 1):
        if x != y and n not in allowed:
            return Verdict(False, f'a line that expects no address changed: {x.strip()[:80]}')
    from .asset_markers import SCHEME
    for lo, hi in ranges:
        x, y = '\n'.join(a[lo - 1:hi]), '\n'.join(b[lo - 1:hi])
        if SCHEME in y.replace('\\', ''):
            return Verdict(False, f'the address is still in line {lo}')
        if x == y:
            continue
        lx, ly = list(_PREFIXED.finditer(x)), list(_PREFIXED.finditer(y))
        if len(lx) != len(ly) or _PREFIXED.sub('S', x) != _PREFIXED.sub('S', y):
            return Verdict(False, f'more than the address changed in: {x.strip()[:80]}')
        for p, q in zip(lx, ly):
            if p.group(0) == q.group(0):
                continue
            if 'f' in p.group(1).lower():
                return Verdict(False, f'a formatted literal runs code in its braces, it is not rewritten: {x.strip()[:80]}')
            if q.group(0) not in {p.group(1) + t for t in _fixed_literals(p.group(2))}:
                return Verdict(False, f'the literal is not the old one with the address replaced by the path '
                                      f'(assets/148ai-image-N): {x.strip()[:80]}')
    return Verdict(True, 'the address replaced by the path on the flagged lines only')


@dataclass
class TestEditLedger:
    """One build: what the repairer changed in the builder's tests, and whether a value came back twice."""
    builder_tests: frozenset
    facts: CustomerFacts
    counted: list = field(default_factory=list)       # build report: every allowed edit
    refused: list = field(default_factory=list)
    _seen: dict = field(default_factory=dict)
    escalate: str = ''

    def review(self, before: dict, after: dict) -> tuple[dict, list[str]]:
        """Returns the candidate with every refused test edit reverted, and a note per refusal."""
        out, notes = dict(after), []
        for path in sorted(set(before) | set(after)):
            if not _TEST_FILE.search(path) or before.get(path) == after.get(path):
                continue
            old, new = before.get(path), after.get(path)
            if old is None:
                continue                                     # a new test file only adds checks
            if new is None or path not in self.builder_tests:
                verdict = Verdict(False, 'deleted' if new is None else 'not a test the builder wrote in this build')
            else:
                verdict = judge(old, new, self.facts)
            if not verdict.allowed:
                out[path] = old
                self.refused.append({'path': path, 'reason': verdict.reason})
                notes.append(f'{path}: your change to this test was reverted ({verdict.reason}). Fix the product code.')
                continue
            for skel, was, now in verdict.edits:
                key = (path, skel)
                self._seen[key] = self._seen.get(key, 0) + 1
                self.counted.append({'path': path, 'assert': skel[:160], 'old': list(was), 'new': list(now),
                                     'times': self._seen[key]})
                if self._seen[key] >= 2 and not self.escalate:
                    self.escalate = f'{path}: the same expected value was fixed twice ({skel[:120]})'
        return out, notes

    def evidence(self) -> dict:
        return {'counted': len(self.counted), 'edits': self.counted[-40:], 'refused': self.refused[-40:],
                'escalated': self.escalate or None}
