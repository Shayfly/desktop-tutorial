"""What the customer already decided about the design language of their site (track E08, 2026-12-25): their own words, and the
style they approved. No model call; design_system.settle_language applies it.

  stated(prompt)          {axis: {'allowed': the choices their words leave, 'words': the words}}: "פינות חדות", "no shadows"
  approved_style(prompt)  clean | warm | formal | playful of the approved Design line; None when 148AI chose it for them

Only wording that names the design itself counts: "sharp corners", never "sharp"; "shadow boxing" and a shaded garden are not a
wish for shadows. A phrase that can be read both ways ("without shadows and sharp corners") is left to the art director, who
reads the request too. A later message wins over an earlier one it contradicts.
"""
from __future__ import annotations

import re

from . import facts as Fx

_REFERENCES = 'Visual references'            # the customer's own answer; facts.CUSTOMER_LINES leaves it out (it is not page copy)
_DELEGATED = re.compile(r"(?m)^Chosen by 148AI on the user's behalf[^:\n]*: (.+)\.$")
_STYLE = re.compile(r'(?m)^Design: style ([\w-]+);')
_AND = re.compile(r'(?:^|\s)(?:and|ו[א-ת]+)(?=\s|$)', re.I)
_NOT = re.compile(r"(?:^|\s)(?:ו?(?:אין|בלי|ללא|לא|בלא)|no|not|non|without|don'?t|never)(?=\s|$)", re.I)
_CLAUSE = re.compile(r'[,.;:!?\n()]|(?:^|(?<=\s))(?:(?:and\s+|but\s+)?with|but|only|ו?עם|אבל|אלא|רק)(?=\s)', re.I)     # "בלי צללים ועם ..." starts anew
_GAP = r'(?:\s+[^\s,.;:!?()]+){0,3}?\s+'       # "הפינות יהיו חדות", "corners should be sharp"
_CORNERS = r'(?<![א-ת])[והבשלמכ]{0,3}פינות'
_PAGE = r'(?:(?:ה?עיצוב|ה?דף|ה?אתר|ה?עמוד)|(?:design|layout|page|site|website))'

# (axis, wording, the choices it leaves, the choices left when it is negated; None: a negation says nothing here). The group
# `at` is the word a negation would refer to.
_WORDS = tuple((axis, re.compile(pattern, re.I), yes, no) for axis, pattern, yes, no in (
    ('corners', _CORNERS + r'(?:' + _GAP + r')(?P<at>(?:חדות|ישרות|מרובעות)(?![א-ת]))', ('square',), ('soft', 'round')),
    ('corners', r'\b(?P<at>(?:sharp|square|squared|straight|hard)[- ](?:corners?|edges?))\b', ('square',), ('soft', 'round')),
    ('corners', r'\b(?:corners?|edges?)' + _GAP + r'(?P<at>sharp|square|squared|straight)\b', ('square',), ('soft', 'round')),
    ('corners', _CORNERS + r'(?:' + _GAP + r')(?P<at>(?:עגולות|מעוגלות)(?![א-ת]))', ('round', 'soft'), ('square',)),
    ('corners', r'\b(?P<at>(?:rounded|round)[- ](?:corners?|edges?))\b', ('round', 'soft'), ('square',)),
    ('corners', r'\b(?:corners?|edges?)' + _GAP + r'(?P<at>rounded|round)\b', ('round', 'soft'), ('square',)),
    ('surface', r'(?<![א-ת])[והב]{0,2}(?P<at>(?:צללים|הצללות)(?:\s+(?:עדינים|רכים|עדינות|רכות))?(?![א-ת])(?!\s+(?:כבד|חזק|גס|קש)))', None, ('outlined', 'flat')),
    ('surface', r'(?<!heavy )(?<!hard )(?<!harsh )(?<!strong )\b(?P<at>(?:drop[- ]?|box[- ]?)?shadows)\b', None, ('outlined', 'flat')),
    ('surface', r'(?<![א-ת])[והבע]{0,2}(?P<at>(?:צללים\s+(?:עדינים|רכים)|צל\s+(?:עדין|רך)\s+(?:מתחת|סביב)|הצללות\s+(?:עדינות|רכות))(?![א-ת]))',
     ('raised',), None),
    ('surface', r'\b(?P<at>(?:soft|subtle|gentle|light)\s+(?:drop[- ]?|box[- ]?)?shadows?)\b', ('raised',), None),
    ('density', r'(?<![א-ת])(?P<at>(?:הרבה\s+(?:אוויר|רווח\s+לבן|חלל\s+לבן)|רווחים\s+גדולים|ריווח\s+(?:גדול|נדיב)))(?![א-ת])', ('airy',), None),
    ('density', r'\b(?P<at>(?:lots?\s+of\s+|plenty\s+of\s+|generous\s+)(?:white\s?space|breathing\s+room|spacing))\b', ('airy',), None),
    ('density', _PAGE + r'(?:' + _GAP + r')(?P<at>(?:צפוף|צפופה|compact|dense|crowded)(?![\wא-ת]))', ('compact',), ('regular', 'airy')),
    ('motion', r'(?<![א-ת])[והב]{0,2}(?P<at>(?:אנימציות|אנימציה)(?![א-ת]))', None, ('still',)),
    ('motion', r'\b(?P<at>animations?)\b', None, ('still',)),
    ('type', r'(?<![א-ת])[והב]{0,2}כותרות' + _GAP + r'(?P<at>(?:ענק|ענקיות|גדולות\s+מאוד|ענקית)(?![א-ת]))', ('dramatic',), ('quiet', 'balanced')),
    ('type', r'\b(?P<at>(?:huge|giant|very\s+large|oversized)\s+(?:headlines?|headings?|titles?))\b', ('dramatic',), ('quiet', 'balanced')),
    ('type', r'(?<![א-ת])[והב]{0,2}כותרות' + _GAP + r'(?P<at>קטנות(?![א-ת]))', ('quiet',), ('balanced', 'dramatic')),
    ('type', r'\b(?P<at>small\s+(?:headlines?|headings?|titles?))\b', ('quiet',), ('balanced', 'dramatic')),
))


def _negation(text: str, at: int) -> tuple[bool | None, int]:
    """(whether a negation stands before position `at` in its clause, where the quoted words start). None instead of True when
    another part of the sentence lies between the two."""
    start = max(0, at - 80)
    cuts = [m.end() for m in _CLAUSE.finditer(text[start:at])]
    start += cuts[-1] if cuts else 0
    found = list(_NOT.finditer(text[start:at]))
    if not found:
        return False, at
    return (None if _AND.search(text[start + found[-1].end():at]) else True), start + found[-1].start()


def customer_words(prompt: str) -> str:
    lines = Fx.approved_lines(prompt, _REFERENCES)
    return '\n'.join([Fx.customer_text(prompt), *(ln.partition(':')[2].strip() for ln in lines)])


def stated(prompt: str) -> dict:
    """{axis: {'allowed': [...], 'words': str}} of the axes the customer's own words decide; {} when none does."""
    text = customer_words(prompt)
    said = []
    for axis, pattern, yes, no in _WORDS:
        for m in pattern.finditer(text):
            negated, start = _negation(text, m.start('at'))
            allowed = None if negated is None else (no if negated else yes)
            if allowed:
                said.append((m.start('at'), axis, allowed, ' '.join(text[min(start, m.start()):m.end()].split())))
    out: dict = {}
    for _, axis, allowed, words in sorted(said):
        before = out.get(axis)
        both = [a for a in before['allowed'] if a in allowed] if before else []
        out[axis] = {'allowed': both or list(allowed), 'words': words}
    return out


def approved_style(prompt: str) -> str | None:
    """The style the customer approved; None when the brief says 148AI chose it on their behalf, or names none."""
    brief = (prompt or '').partition(Fx.BRIEF_MARKER)[2]
    m = _STYLE.search(brief)
    delegated = _DELEGATED.search(brief)
    if not m or (delegated and 'style' in [k.strip() for k in delegated.group(1).split(',')]):
        return None
    return m.group(1)
