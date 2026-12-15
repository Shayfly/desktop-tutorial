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
5. (2026-12-14, bld_590d9bc2; an extension of this rule set by the architect's decision DECISION_A26, following the
   precedent of judge_marker_fix, #740) The PLATFORM, never the repairer, may narrow ONE regex literal of a failing phone
   scanner in a test the builder wrote: only with OMNI_BUILD_RESCUE=owner, only when the test failed on a value that
   fact_canon.parse_phone says is not a phone, only by prefixing PHONE_GUARD, and only when judge_phone_pattern_fix
   verifies it on a fixed corpus (every phone the old pattern found is still found, no calendar date is found, every other number it found is still found, a 5 s limit per
   probe). Any doubt is a refusal and the file stays as it is. Each edit is counted in the build's evidence
   (build_rescue.test_patterns). Rules 1 to 4 are unchanged.
   Narrowed after the review of #755 (F1, 2026-12-14): the literal must be EQUAL, as a value (quote style and raw prefix
   do not matter; nothing else is normalised), to a member of PHONE_SCANNER_ALLOWLIST; it must be the only pattern of a
   test named test_a<N>_copy_quality; the test must have failed on a calendar date and on no other value that is not a
   phone; and only one literal in one test is narrowed per build. Any other regex -- a date, timestamp or number ban, a
   scanner that rightly caught a malformed phone, a test with two patterns -- is refused and stays as written.

Anything else is reverted to the round's version of the file, and the repairer is told why.
"""
from __future__ import annotations

import difflib
import json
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


# ------------------------------------------------------------------ rule 5: a failing phone scanner, narrowed by the platform
# bld_590d9bc2 (2026-12-14): the builder's test A26 scanned the page with `\+?\d[\d-]{8,}\d` and read the date 2026-12-14
# as a phone; the repairer may not touch that line (rules 1-2), and six rounds were spent. The guard is a zero-width
# prefix: no match starts right after a digit or at an ISO or D-M-Y calendar date (month 01-12, day 01-31, year 19xx or
# 20xx: N-A of the third review, '05-28-5501' is not a date), and nothing else is excluded. SF1 of the
# second review of #755: there was a positive lookahead for +/0/972 here; it also hid a malformed phone ('52-855-0148')
# that came after a date, so the build was delivered with it. A number that is not a date is still found, so the test
# fails on it in the next round, and the second narrowing of a build is refused.
PHONE_GUARD = (r'(?<!\d)(?!(?:19|20)\d{2}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])(?!\d)'
               r'|(?:0[1-9]|[12]\d|3[01])-(?:0[1-9]|1[0-2])-(?:19|20)\d{2}(?!\d))')
PROBE_TIMEOUT_S = 5
_INLINE_FLAGS = re.compile(r'(?:\(\?[aiLmsux]+\))*')
_NATIONAL = ('048550148', '0528550148', '0733550148', '035551234', '026251234', '0771234567')
_CONTEXTS = ('{p}', 'טלפון: {p}.', 'טלפון:{p}', 'טל-{p}', '<a href="tel:{p}">{p}</a>', '06:30–21:30 {p}',
             '{{"phone": "{p}"}}', '({p})', 'התקשרו {p} עכשיו')
_DATE_VALUES = ('2026-12-14', '2026-12-14T06:30:00Z', '2026-12-14T06:30:00+02:00', '2026-12-14 06:30', '14-12-2026',
                '05-12-2026')
_STRAY_VALUES = ('52-855-0148', '5285501480', '1702540800000', '05-28-5501', '0528-55-01', '99-99-9999')   # not dates: the guard must leave them to the test
_DATE_LIKE = re.compile(r'\d{4}-\d{2}-\d{2}|\d{2}-\d{2}-\d{4}')
# The ONLY regex literals rule 5 may narrow (F1 of the review of #755). One member, from the production evidence:
# - `\+?\d[\d-]{8,}\d`: bld_590d9bc2's test_a26_copy_quality, verbatim from the failure evidence (DECISION_A26 section 1;
#   tests/fixtures/build_rescue_bld_590d9bc2.json `a26_test.production_regex`).
# The A26 guidance itself (skills_runtime.COPY_QUALITY: "Never invent a phone or WhatsApp number ...") recommends no
# literal, and fact_canon._PHONE is the platform's own scanner, which a builder test has never been seen to copy; neither
# is a member. A new member needs its own production evidence and its own test.
PHONE_SCANNER_ALLOWLIST = (
    r'\+?\d[\d-]{8,}\d',
)
COPY_QUALITY_TEST = re.compile(r'test_a\d+_copy_quality')
_CALENDAR_DATE = re.compile(r'\d{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])'
                            r'|(?:0[1-9]|[12]\d|3[01])-(?:0[1-9]|1[0-2])-\d{4}')


def calendar_date(value: str) -> bool:
    """True when `value`, without the white space around it, is exactly an ISO (yyyy-mm-dd) or D-M-Y (dd-mm-yyyy)
    calendar date."""
    return bool(_CALENDAR_DATE.fullmatch((value or '').strip()))


def guard_phone_pattern(value: str) -> str:
    """The pattern with PHONE_GUARD after its leading inline flags; a pattern that already has it is returned as is."""
    if PHONE_GUARD in value:
        return value
    at = _INLINE_FLAGS.match(value).end()
    return value[:at] + PHONE_GUARD + value[at:]


def _formats(n: str) -> set:
    a, rest = (n[:2], n[2:]) if len(n) == 9 else (n[:3], n[3:])
    i = '+972-' + a[1:] + '-'
    return {n, f'{a}-{rest}', f'{a}-{rest[:3]}-{rest[3:]}', f'{a} {rest[:3]} {rest[3:]}', f'{a}.{rest[:3]}.{rest[3:]}',
            f'({a}) {rest}', i + rest, i + rest[:3] + '-' + rest[3:], '+972' + n[1:], '972' + n[1:],
            f'+972 {a[1:]}-{rest}'}


def phone_corpus(phones=()) -> tuple[list, list, str]:
    """(phone texts, date texts, sha256 of both): national numbers (mobile, landline, VoIP) and the customer's own canon
    phones, in every format parse_phone accepts, in every context; and dates, timestamps and long numbers in the same
    contexts. A phone text is kept only when parse_phone accepts the number in it."""
    import hashlib
    from .fact_canon import parse_phone
    numbers = sorted(set(_NATIONAL) | {p for p in phones if re.fullmatch(r'0\d{8,9}', p or '')})
    phone_texts = sorted({c.format(p=f) for n in numbers for f in _formats(n) if parse_phone(f).ok for c in _CONTEXTS})
    date_texts = sorted({c.format(p=d) for d in _DATE_VALUES for c in _CONTEXTS})
    digest = hashlib.sha256(json.dumps([phone_texts, date_texts], ensure_ascii=False).encode()).hexdigest()
    return phone_texts, date_texts, digest


_PROBE_CHILD = r"""
import json, re, sys
pats, texts = json.load(sys.stdin)
print(json.dumps([[[[m.group(0), list(m.groups())] for m in re.compile(p).finditer(t)] for t in texts] for p in pats]))
"""


class ProbeRefused(Exception):
    """A pattern that could not be run to the end (an error, or longer than PROBE_TIMEOUT_S): a refusal, never a pass."""


def regex_probe(patterns: list, texts: list, timeout: float = PROBE_TIMEOUT_S) -> list:
    """Every match ([group(0), groups()]) of every pattern on every text, run in a separate, isolated interpreter: a
    model-written pattern can backtrack for ever, and a pattern that does not finish in `timeout` seconds is refused."""
    import subprocess
    import sys
    try:
        run = subprocess.run([sys.executable, '-I', '-c', _PROBE_CHILD], input=json.dumps([patterns, texts]),
                             capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise ProbeRefused(f'the pattern did not finish in {timeout:g} s') from exc
    if run.returncode != 0:
        raise ProbeRefused('the pattern could not run: ' + (run.stderr.strip().splitlines() or ['?'])[-1][:160])
    return json.loads(run.stdout)


def judge_phone_pattern_fix(old_file: str, new_file: str, *, line: int, old_value: str, new_value: str,
                            failing_value: str, facts: CustomerFacts, test: str) -> Verdict:
    """May the platform turn test file `old_file` into `new_file` by narrowing one phone pattern (rule 5)? Refused unless:
    only line `line` changed, and on it only one plain or raw string literal (never an f-string, bytes or two literals),
    whose value went from `old_value` to guard_phone_pattern(old_value); the file still compiles; the capture groups are
    the same; the line carries no customer fact (rule 1); on the corpus every phone match of the old pattern is still a
    match of the new one, with the same text and groups; the new pattern finds no calendar date and no longer
    finds `failing_value`. Any probe that errs or runs out of time refuses.
    And (F1 of the review of #755): `failing_value` is a calendar date; the old pattern finds a phone of the corpus (it
    is a phone scanner); `old_value` is a member of PHONE_SCANNER_ALLOWLIST; and `test` is a copy-quality test whose only
    pattern is the literal on `line`. The order puts the corpus checks before the allowlist, so each check has a case
    that only it refuses."""
    import ast
    from .fact_canon import parse_phone
    a, b = old_file.splitlines(), new_file.splitlines()
    if len(b) != len(a):    # the order differs from judge_marker_fix's line, which a control mutates
        return Verdict(False, 'a line of the test was added or removed; only the phone pattern may change')
    changed = [n for n, (x, y) in enumerate(zip(a, b), 1) if x != y]
    if changed != [line]:
        return Verdict(False, f'lines other than the pattern changed: {changed[:5]}')
    x, y = a[line - 1], b[line - 1]
    if facts.found_in(x):
        return Verdict(False, f"the pattern's line carries the customer's {facts.found_in(x)} (rule 1)")
    lx, ly = list(_PREFIXED.finditer(x)), list(_PREFIXED.finditer(y))
    if len(lx) != len(ly) or _PREFIXED.sub('S', x) != _PREFIXED.sub('S', y):
        return Verdict(False, 'more than one string literal changed on the line')
    diff = [(p, q) for p, q in zip(lx, ly) if p.group(0) != q.group(0)]
    if len(diff) != 1:
        return Verdict(False, 'not exactly one literal changed')
    p, q = diff[0]
    if p.group(1).lower() != q.group(1).lower() or set(p.group(1).lower()) - {'r', 'u'}:
        return Verdict(False, 'a formatted or bytes literal, or a changed prefix, is never rewritten')
    try:
        if ast.literal_eval(p.group(0)) != old_value or ast.literal_eval(q.group(0)) != new_value:
            return Verdict(False, 'the literal is not the pattern that failed')
        compile(new_file, '<test>', 'exec')
        if re.compile(old_value).groups != re.compile(new_value).groups:
            return Verdict(False, 'the capture groups changed')
    except (SyntaxError, ValueError, re.error) as exc:
        return Verdict(False, f'the new file or pattern does not compile: {exc}'[:160])
    if new_value != guard_phone_pattern(old_value) or new_value == old_value:
        return Verdict(False, 'the new pattern is not the old one with the phone guard')
    if not calendar_date(failing_value):
        return Verdict(False, f'the test failed on {failing_value!r}, which is not a date; only a date read as a phone '
                              'is ever fixed (a malformed phone stays caught)')
    phone_texts, date_texts, _ = phone_corpus(facts.phones)
    try:
        old_p, new_p = regex_probe([old_value, new_value], phone_texts)
        _, new_d = regex_probe([old_value, new_value], date_texts)
        [[still]] = regex_probe([new_value], [failing_value])
        stray_old, stray_new = regex_probe([old_value, new_value], [c.format(p=v) for v in _STRAY_VALUES for c in _CONTEXTS])
    except ProbeRefused as exc:
        return Verdict(False, str(exc))
    lost = [phone_texts[i] for i, (o, n) in enumerate(zip(old_p, new_p))
            if not {json.dumps(m) for m in o if parse_phone(m[0]).ok} <= {json.dumps(m) for m in n}]
    if lost:
        return Verdict(False, f'a phone the old pattern found is lost ({len(lost)} corpus texts, e.g. {lost[0]!r})')
    dated = [m[0] for row in new_d for m in row if _DATE_LIKE.search(m[0]) and not parse_phone(m[0]).ok]
    if not any(parse_phone(m[0]).ok for row in old_p for m in row):
        return Verdict(False, 'the old pattern finds no phone in the corpus: it is not a phone scanner')
    if dated or still:
        return Verdict(False, f'the new pattern still reads a date: {(dated or [still[0][0]])[0]!r}')
    # SF1 of the second review of #755: a malformed phone or a long number is not a date; whatever the old pattern found
    # of it, the new one finds too, so the test still fails on it
    hidden = [1 for o, n in zip(stray_old, stray_new) if not {m[0] for m in o} <= {m[0] for m in n}]
    if hidden:
        return Verdict(False, 'the new pattern no longer finds a number that is not a date; a malformed phone must '
                              'stay caught')
    if old_value not in PHONE_SCANNER_ALLOWLIST:
        return Verdict(False, 'the pattern is not one of the known phone scanners (PHONE_SCANNER_ALLOWLIST); any other '
                              'regex is never touched')
    return _copy_quality_owner(old_file, line, test)


def _copy_quality_owner(source: str, line: int, test: str) -> Verdict:
    """Allowed only when `test` is a copy-quality test (test_a<N>_copy_quality) of `source` whose one and only regex
    pattern is the literal on `line` (in the test, or a module constant it reads)."""
    import ast
    from .round_preflight import _module_constants, _pattern_nodes
    if not COPY_QUALITY_TEST.fullmatch(test or ''):
        return Verdict(False, f'{test} is not the copy-quality test (test_a<N>_copy_quality); its regexes are never '
                              'touched')
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return Verdict(False, f'the test file does not parse: {exc}'[:160])
    fns = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == test]
    if len(fns) != 1:
        return Verdict(False, f'{len(fns)} functions are named {test}')
    nodes = _pattern_nodes(fns[0], _module_constants(tree))
    if len(nodes) != 1:
        return Verdict(False, f'{test} has {len(nodes)} patterns; only a test with one pattern is ever narrowed')
    if nodes[0][0].lineno != line:
        return Verdict(False, f'the literal on line {line} is not the pattern {test} uses')
    return Verdict(True, 'the phone pattern narrowed by the platform (rule 5)')
