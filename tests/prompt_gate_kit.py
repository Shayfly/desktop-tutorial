"""The kit of tests/test_prompt_gate_pairs.py: one prompt (the instruction text a model is given), one gate (the real function
that judges what the model writes back), and the checks that compare them (owner's order 2026-12-17, inbox/016 process).

Why. 15 builds since 2026-11-17 failed because the text given to a model contradicted the checker that judged its answer
(the game prompt taught a handle the guard refused; a prompt said "at most 55,000 characters" while the guard allowed 60,000;
the generator was told a sample testimonial may be named while the reviewer refused a named one). Each was found in
production and closed by a one-off control. This kit compares a prompt with its gate on every pull request.

The seam rule (AGENTS.md rule 2): a gate here is the real validator, never a permissive double. A check takes the prompt as
TEXT (rendered, as the model reads it) and reads every number from the gate or by probing the gate, never from this file.

  Number    a number the prompt states equals a constant the gate enforces
  Max, Min, Range   a bound the prompt states is the bound the gate enforces: the gate accepts the value and refuses the next
  Handles   every name the prompt teaches is accepted by the gate in a minimal valid sample
  Examples  every example the prompt carries passes the gate
  Phrases   every phrase the prompt says is refused IS refused by the gate
  Shape     the keys the prompt names are the keys of a document the gate accepts, and the gate refuses another key
  Corpus    ordinary valid inputs pass the gate (a false-positive probe)
  Messages  a refusal names the offending item and says why
  Custom    one named assertion that the others cannot express
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Callable

# A number the prompt states next to a limit word (English and Hebrew). Every match in a prompt must be claimed by a check or
# be listed as unclaimed with its reason (test_every_limit_the_prompt_states_is_checked_or_excused).
_UNITS = r'(?:characters|chars|words|items|seconds|minutes|px|rem|tokens|edits|findings|fixes|rows|columns|lines|files|steps|enemies|sentences)'
LIMIT = re.compile(
    r'(?i)(?:\b(?:at most|at least|up to|under|over|no more than|no fewer than|maximum|minimum|exactly)\s+\$?\d[\d,_.]*(?:\s*' + _UNITS + r')?)'
    r'|(?:\b\d[\d,_.]*\s*-\s*\d[\d,_.]*\b)'
    r'|(?:\b\d[\d,_.]*\s+' + _UNITS + r'\b)'
    r'|(?:\b(?:1|one) to \d+)'
    r'|(?:\b\d+(?:\.\d+)?(?:vmax|vmin|rem|px)\b)'
    r'|(?:(?:לכל היותר|לפחות|עד|מעל)\s*\d+)'
    r'|(?:\d+\s*(?:תווים|מילים|פריטים|שניות))')


def num(text: str) -> int | float:
    clean = text.replace(',', '').replace('_', '')
    return float(clean) if '.' in clean else int(clean)


class Mismatch(AssertionError):
    """A prompt and its gate disagree."""


def _one(pattern: str, text: str, what: str):
    found = list(re.finditer(pattern, text))
    if len(found) != 1:
        raise Mismatch(f'{what}: the prompt no longer holds exactly one {pattern!r} ({len(found)} found); '
                       'the prompt was reworded, so this check no longer reads it: update it with the gate')
    return found[0]


class Check:
    def spans(self, text: str) -> list[tuple[int, int]]:
        return []

    def run(self, text: str) -> None:
        raise NotImplementedError


@dataclass(frozen=True)
class Number(Check):
    """The one number the pattern finds equals the gate's constant (read at call time)."""
    prompt: str
    pattern: str
    gate: Callable[[], float]
    what: str
    kind: str = 'limit'

    def spans(self, text):
        return [m.span() for m in re.finditer(self.pattern, text)]

    def run(self, text):
        said, enforced = num(_one(self.pattern, text, self.what).group(1)), self.gate()
        if said != enforced:
            raise Mismatch(f'{self.what}: the prompt says {said}, the gate enforces {enforced}')


@dataclass(frozen=True)
class Max(Check):
    """`at most N`: the gate accepts N and refuses N + 1 (probed, so a gate with no constant is read too)."""
    prompt: str
    pattern: str
    accepts: Callable[[int], bool]
    what: str
    kind: str = 'limit'

    def spans(self, text):
        return [m.span() for m in re.finditer(self.pattern, text)]

    def run(self, text):
        said = int(num(_one(self.pattern, text, self.what).group(1)))
        if not self.accepts(said):
            raise Mismatch(f'{self.what}: the prompt allows {said} and the gate refuses it')
        if self.accepts(said + 1):
            raise Mismatch(f'{self.what}: the prompt says at most {said} and the gate accepts {said + 1}')


@dataclass(frozen=True)
class Min(Check):
    """`at least N`: the gate accepts N and refuses N - 1."""
    prompt: str
    pattern: str
    accepts: Callable[[int], bool]
    what: str
    kind: str = 'limit'

    def spans(self, text):
        return [m.span() for m in re.finditer(self.pattern, text)]

    def run(self, text):
        said = int(num(_one(self.pattern, text, self.what).group(1)))
        if not self.accepts(said):
            raise Mismatch(f'{self.what}: the prompt requires at least {said} and the gate refuses {said}')
        if self.accepts(said - 1):
            raise Mismatch(f'{self.what}: the prompt says at least {said} and the gate accepts {said - 1}')


@dataclass(frozen=True)
class Range(Check):
    """`lo-hi` (group 1 and 2): the gate accepts both ends and refuses the values just outside."""
    prompt: str
    pattern: str
    accepts: Callable[[int], bool]
    what: str
    kind: str = 'limit'

    def spans(self, text):
        return [m.span() for m in re.finditer(self.pattern, text)]

    def run(self, text):
        m = _one(self.pattern, text, self.what)
        lo, hi = int(num(m.group(1))), int(num(m.group(2)))
        for edge in (lo, hi):
            if not self.accepts(edge):
                raise Mismatch(f'{self.what}: the prompt allows {lo}-{hi} and the gate refuses {edge}')
        for outside in (lo - 1, hi + 1):
            if self.accepts(outside):
                raise Mismatch(f'{self.what}: the prompt says {lo}-{hi} and the gate accepts {outside}')


@dataclass(frozen=True)
class Handles(Check):
    """Every name the pattern (one group) finds in the prompt is accepted by the gate: `sample(name)` returns the gate's
    problems for a minimal valid use of that name, and [] means accepted."""
    prompt: str
    pattern: str
    sample: Callable[[str], list]
    minimum: int
    what: str
    kind: str = 'handles'

    def run(self, text):
        names = sorted(set(re.findall(self.pattern, text)))
        if len(names) < self.minimum:
            raise Mismatch(f'{self.what}: {len(names)} names found in the prompt, expected at least {self.minimum}: the prompt '
                           'was reworded and this check no longer reads it')
        refused = {n: self.sample(n) for n in names}
        refused = {n: p for n, p in refused.items() if p}
        if refused:
            raise Mismatch(f'{self.what}: the prompt teaches names the gate refuses: {json.dumps(refused, ensure_ascii=False)[:600]}')


@dataclass(frozen=True)
class Examples(Check):
    """Every example `extract(prompt)` finds is accepted by the gate (`accept(example)` returns the problems)."""
    prompt: str
    extract: Callable[[str], list]
    accept: Callable[[object], list]
    minimum: int
    what: str
    kind: str = 'examples'

    def run(self, text):
        found = list(self.extract(text))
        if len(found) < self.minimum:
            raise Mismatch(f'{self.what}: {len(found)} examples found in the prompt, expected at least {self.minimum}')
        refused = {str(e)[:80]: p for e in found for p in [self.accept(e)] if p}
        if refused:
            raise Mismatch(f'{self.what}: the prompt carries examples the gate refuses: {json.dumps(refused, ensure_ascii=False)[:600]}')


@dataclass(frozen=True)
class Phrases(Check):
    """Each phrase is in the prompt, as something the model must not write, and the gate refuses it."""
    prompt: str
    phrases: tuple
    refused: Callable[[str], bool]
    what: str
    kind: str = 'phrases'

    def run(self, text):
        gone = [p for p in self.phrases if p not in text]
        if gone:
            raise Mismatch(f'{self.what}: {gone} are no longer in the prompt: update the list')
        passed = [p for p in self.phrases if not self.refused(p)]
        if passed:
            raise Mismatch(f'{self.what}: the prompt tells the model these are refused, and the gate accepts them: {passed}')


@dataclass(frozen=True)
class Shape(Check):
    """The keys the prompt names (`pattern` findall over the prompt) are exactly the keys of `doc`, the gate accepts `doc`,
    and the gate refuses `doc` with one more key."""
    prompt: str
    pattern: str
    doc: Callable[[], dict]
    accept: Callable[[dict], list]
    what: str
    strict: bool = True
    ignore: tuple = ()          # keys of the document that are data, not names (a picture label)
    alt: tuple = ()             # keys the prompt names for another, equally valid answer (cannot_tell)
    kind: str = 'keys'

    @staticmethod
    def keys_of(value) -> set:
        out = set()
        if isinstance(value, dict):
            for k, v in value.items():
                out.add(k)
                out |= Shape.keys_of(v)
        elif isinstance(value, list):
            for v in value:
                out |= Shape.keys_of(v)
        return out

    def run(self, text):
        doc = self.doc()
        said = set(re.findall(self.pattern, text)) - set(self.alt)
        have = self.keys_of(doc) - set(self.ignore)
        if said != have:
            raise Mismatch(f'{self.what}: the prompt names keys {sorted(said - have)} that the gate\'s document does not have, '
                           f'and omits {sorted(have - said)} that it has')
        problems = self.accept(doc)
        if problems:
            raise Mismatch(f'{self.what}: the gate refuses the document the prompt describes: {problems}')
        if self.strict and not self.accept({**doc, 'zz_extra_key': 1}):
            raise Mismatch(f'{self.what}: the gate accepts a key the prompt does not teach')


@dataclass(frozen=True)
class Corpus(Check):
    """Ordinary valid inputs the gate must accept: a false-positive probe (a gate that refuses what a model naturally writes
    fails the build the prompt asked for)."""
    items: tuple
    accept: Callable[[object], list]
    what: str
    prompt: str = ''
    kind: str = 'corpus'

    def run(self, text=''):
        refused = {str(i)[:70]: p for i in self.items for p in [self.accept(i)] if p}
        if refused:
            raise Mismatch(f'{self.what}: the gate refuses ordinary valid input: {json.dumps(refused, ensure_ascii=False)[:700]}')


@dataclass(frozen=True)
class Messages(Check):
    """A refusal the gate returns to a model names the offending item (`item` is in the message) and says why. `refuse(bad)`
    returns the gate's problems: dicts with `why`/`at`, or strings."""
    cases: tuple          # (label, bad input, the text that must be named)
    refuse: Callable[[object], list]
    what: str
    prompt: str = ''
    kind: str = 'messages'

    def run(self, text=''):
        said = {}
        for label, bad, item in self.cases:
            problems = self.refuse(bad)
            if not problems:
                raise Mismatch(f'{self.what}: {label}: the gate accepted {str(bad)[:60]!r}')
            words = ' '.join(' '.join(str(v) for v in p.values()) if isinstance(p, dict) else str(p) for p in problems)
            why = ' '.join(str(p.get('why', '')) if isinstance(p, dict) else str(p) for p in problems)
            if item not in words:
                said[label] = f'does not name {item!r}: {words[:160]}'
            elif len(why.strip()) < 15:
                said[label] = f'does not say why: {why!r}'
        if said:
            raise Mismatch(f'{self.what}: a refusal that the model cannot act on: {json.dumps(said, ensure_ascii=False)[:700]}')


@dataclass(frozen=True)
class Custom(Check):
    """One named assertion over the prompt text."""
    prompt: str
    fn: Callable[[str], None]
    what: str
    kind: str = 'custom'

    def run(self, text):
        self.fn(text)


@dataclass(frozen=True)
class Pair:
    key: str                                        # a short identifier: the name of the test that runs the pair
    name: str
    modules: tuple                                  # dotted modules whose prompts this pair covers (the coverage scan)
    prompts: dict                                   # label -> () -> the prompt text as the model reads it
    checks: tuple
    unclaimed: tuple = ()                           # (prompt label, matched text, reason): a limit with no gate constant to read
    gate: str = ''                                  # the gate's name, for the failure message

    def text(self, label: str) -> str:
        return self.prompts[label]()


def claimed(pair: Pair, label: str, text: str) -> list[tuple[int, int]]:
    out = []
    for c in pair.checks:
        if c.prompt == label:
            out += c.spans(text)
    return out


def unclaimed_limits(pair: Pair, label: str) -> list[str]:
    """The limit-word numbers of one prompt that no Number/Max/Min/Range check reads and the pair does not excuse."""
    text = pair.text(label)
    spans = claimed(pair, label, text)
    excused = {m for (lab, m, _r) in pair.unclaimed if lab == label}
    return [m.group(0) for m in LIMIT.finditer(text)
            if not any(m.start() < e and s < m.end() for s, e in spans)
            and m.group(0) not in excused]


def stale_excuses(pair: Pair) -> list[tuple]:
    return [(lab, m) for (lab, m, _r) in pair.unclaimed if m not in pair.text(lab)]
