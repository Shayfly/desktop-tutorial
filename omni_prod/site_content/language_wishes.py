"""What the customer already decided about the design language of their site (track E08, 2026-12-25): their own words, and the
style they approved. No model call of its own; design_system.settle_language applies it.

  quoted(brief, prompt)   {axis: {'allowed', 'words'}}: the wishes the art director found, each with the customer's words it rests
                          on; one whose quote does not stand in the customer's text is dropped
  stated(prompt)          the same, read here from the few sentences that have one reading: the net under a director who missed one
  decided(brief, prompt)  the two together
  approved_style(prompt)  clean | warm | formal | playful of the approved Design line; None when 148AI chose it for them

Telling a wish from a product ("tables with rounded corners"), a comparison or a dislike takes understanding, so it is the
director's work. `stated` never guesses: a sentence counts only when ALL of it is a wish about the site, so one unknown word, a
question or a comparison leaves the whole sentence to the director. A wrong reading is worse than none: do not add wordings here.
"""
from __future__ import annotations

import re
import unicodedata

from ..design_system import LANGUAGE
from . import facts as Fx

_REFERENCES = 'Visual references'            # the customer's own answer; facts.CUSTOMER_LINES leaves it out (it is not page copy)
_DELEGATED = re.compile(r"(?m)^Chosen by 148AI on the user's behalf[^:\n]*: (.+)\.$")
_STYLE = re.compile(r'(?m)^Design: style ([\w-]+);')
_MARKS = str.maketrans({**dict.fromkeys('“”„״«»', '"'), **dict.fromkeys('‘’‚׳`', "'"), **dict.fromkeys('\u200e\u200f\u202a\u202b\u202c\u2066\u2067\u2068\u2069')})

# the whole grammar of `stated`. A negated wish is followed only by a part that says "with" or "no" again: "without shadows and
# sharp corners" has two readings
_NOT = r'(?:no|without|בלי|ללא)'
_WISHES = tuple((axis, re.compile(pattern), allowed) for axis, pattern, allowed in (
    ('corners', r'(?:(?:sharp|square) corners|פינות (?:חדות|ישרות))', ('square',)),
    ('corners', r'(?:rounded corners|פינות (?:עגולות|מעוגלות))', ('round', 'soft')),
    ('corners', _NOT + r' (?:rounded corners|פינות (?:עגולות|מעוגלות))', ('square',)),
    ('corners', _NOT + r' (?:(?:sharp|square) corners|פינות (?:חדות|ישרות))', ('soft', 'round')),
    ('surface', _NOT + r' (?:shadows?|צללים)', ('outlined', 'flat')),
    ('motion', _NOT + r' (?:animations?|אנימציות)', ('still',))))
_YES = '(?:' + '|'.join(p.pattern for _, p, _ in _WISHES[:2]) + ')'
_NO = '(?:' + '|'.join(p.pattern for _, p, _ in _WISHES[2:]) + ')'
_LINK = r'(?:, ?(?:and |but )?| and | but | ו)'
_LIST = rf'(?:{_YES}(?: only| בלבד)?|{_NO})(?:{_LINK}{_NO}|{_LINK}(?:with |עם ){_YES}|{_LINK}{_YES})*'
_WANT = r"(?:(?:please|(?:i|we) (?:want|need|would like)|i'd like|build|make|אני רוצה|אנחנו רוצים|אבקש|בבקשה) )?"
_SITE = r'(?:(?:a |the )?(?:website|site|landing page)|the design|ה?אתר|דף נחיתה|העיצוב)'
_ON_SITE = re.compile(rf'{_WANT}{_SITE} (?:(?:should have |must have )?(?:with )?|(?:יהיה |צריך להיות )?(?:עם )?)(?P<list>{_LIST})(?: please| בבקשה)?')
_IN_SITE = re.compile(rf'{_WANT}(?P<list>{_LIST}) (?:(?:on|in|across|throughout) (?:the )?(?:website|site|landing page|design)|ב(?:כל ה)?אתר|בעיצוב)(?: please| בבקשה)?')
_ALONE = re.compile(rf'{_WANT}(?P<list>{_LIST})(?: please| בבקשה)?')
# the plural only: a club may be called "Blue Corner"
_NOUN = {'corners': re.compile(r'corners|פינות'), 'surface': re.compile(r'shadow|צל(?![א-ת])|צלל|הצלל'), 'motion': re.compile(r'animat|אנימצ')}


def plain(text: str) -> str:
    """The text as quotes are compared: one kind of quote mark, no direction marks, single spaces, lower case."""
    return ' '.join(unicodedata.normalize('NFC', text).translate(_MARKS).casefold().split())


def customer_words(prompt: str) -> str:
    lines = Fx.approved_lines(prompt, _REFERENCES)
    return '\n'.join([Fx.customer_text(prompt), *(ln.partition(':')[2].strip() for ln in lines)])


def quoted(brief, prompt: str) -> dict:
    """{axis: {'allowed', 'words'}} of the director's `language_wishes`. A wish counts only when it leaves out at least one choice of
    its axis and quotes two words or more that stand in the customer's own text; anything else is as if it was not written."""
    said = brief.get('language_wishes') if isinstance(brief, dict) else None
    text = plain(customer_words(prompt))
    out = {}
    for axis, choices in LANGUAGE.items():
        wish = said.get(axis) if isinstance(said, dict) else None
        named = wish.get('choices') if isinstance(wish, dict) else None
        quote = wish.get('quote') if isinstance(wish, dict) else None
        if not isinstance(named, list) or not isinstance(quote, str):
            continue
        words = plain(quote).strip(' "\'.,;:!?')
        if (named and all(isinstance(n, str) and n in choices for n in named) and set(named) != set(choices)
                and len(words.split()) >= 2 and re.search(rf'(?<!\w){re.escape(words)}(?!\w)', text)):
            out[axis] = {'allowed': list(dict.fromkeys(named)), 'words': words}
    return out


def _wishes_in(sentence: str) -> list[tuple[str, tuple, str]]:
    """[(axis, allowed, words)] of a sentence that is nothing but wishes about the site; [] for any other."""
    m = _ON_SITE.fullmatch(sentence) or _IN_SITE.fullmatch(sentence)
    alone = None if m else _ALONE.fullmatch(sentence)
    if not (m or alone):
        return []
    said, rest = (m or alone).group('list'), []
    for axis, pattern, allowed in reversed(_WISHES):               # the negated wordings hold the plain ones
        for found in pattern.finditer(said):
            rest.append((found.start(), axis, allowed, found.group(0)))
        said = pattern.sub(lambda f: ' ' * len(f.group(0)), said)
    rest.sort()
    for (_, _, _, a), (at, _, _, b) in zip(rest, rest[1:]):
        if re.match(_NOT, a) and not re.match(_NOT, b) and not re.search(r'(?:with|עם) $', (m or alone).group('list')[:at]):
            return []                                              # "without shadows and sharp corners"
    axes = {axis for _, axis, _, _ in rest}
    if alone and not ('corners' in axes and len(axes) > 1):
        return []                                                  # "no shadows" alone may be about a lamp
    return [(axis, allowed, words) for _, axis, allowed, words in rest]


def stated(prompt: str) -> dict:
    """{axis: {'allowed', 'words'}} of the sentences with one reading. An axis the customer mentions anywhere else too, or
    contradicts, is left to the director."""
    out, unread = {}, set()
    for sentence in re.findall(r'[^.!?;\n]+\??', customer_words(prompt)):
        sentence = plain(sentence).lstrip('-*• ').strip()
        wishes = _wishes_in(sentence)
        for axis, allowed, words in wishes:
            both = [a for a in out[axis]['allowed'] if a in allowed] if axis in out else list(allowed)
            if not both:
                unread.add(axis)
            else:
                out[axis] = {'allowed': both, 'words': words}
        read = {axis for axis, _, _ in wishes}
        unread |= {axis for axis, noun in _NOUN.items() if axis not in read and noun.search(sentence)}
    return {axis: wish for axis, wish in out.items() if axis not in unread}


def decided(brief, prompt: str) -> dict:
    """The director's quoted wishes and the net's; where the two leave nothing in common the net's stands (it has one reading)."""
    out = quoted(brief, prompt)
    for axis, wish in stated(prompt).items():
        both = [a for a in out[axis]['allowed'] if a in wish['allowed']] if axis in out else []
        out[axis] = {'allowed': both or wish['allowed'], 'words': wish['words']}
    return out


def approved_style(prompt: str) -> str | None:
    """The style the customer approved; None when the brief says 148AI chose it on their behalf, or names none."""
    brief = (prompt or '').partition(Fx.BRIEF_MARKER)[2]
    m = _STYLE.search(brief)
    delegated = _DELEGATED.search(brief)
    if not m or (delegated and 'style' in [k.strip() for k in delegated.group(1).split(',')]):
        return None
    return m.group(1)
