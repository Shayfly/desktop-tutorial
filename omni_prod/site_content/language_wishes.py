"""What the customer already decided about the design language of their site (track E08, 2026-12-25): their own words, and the
style they approved. No model call of its own; design_system.settle_language applies it.

  quoted(brief, prompt)   {axis: {'allowed', 'words'}}: the wishes the art director found, each with the customer's words it rests
                          on; one whose quote does not stand in the customer's text is dropped
  stated(prompt)          the same, read here from the few sentences that have one reading: the net under a director who missed one
  decided(brief, prompt)  the two together: against a sentence of `stated` a wish counts only when the customer took that sentence back
  approved_style(prompt)  clean | warm | formal | playful of the approved Design line; None when 148AI chose it for them

Telling a wish from a product ("tables with rounded corners"), a comparison or a dislike takes understanding, so it is the
director's work. `stated` never guesses: a sentence counts only when ALL of it is a wish and it names the site, so one unknown word, a
question or a comparison leaves the whole sentence to the director. A wrong reading is worse than none: do not add wordings here.
"""
from __future__ import annotations

import re
import unicodedata

from ..design_system import LANGUAGE
from . import facts as Fx

_THEIR_ANSWERS = ('Customer facts', "Page details (the customer's", 'Visual references')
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
# the plural only: a club may be called "Blue Corner"
_NOUN = {'corners': re.compile(r'corners|פינות'), 'surface': re.compile(r'shadow|צל(?![א-ת])|צלל|הצלל'), 'motion': re.compile(r'animat|אנימצ')}

_SENTENCE = r'[^.!?;\n]+\??'
# for _takes_back only: a sentence that is nothing but a changed mind and a look of the axis. As with `stated`, one unknown word ("actually
# our competitor has a soft look", "actually no rounded edges") and it is not read: the clear wish stands. Do not add wordings here.
_CHANGED = r"(?:(?:no|לא)(?=,)|just kidding|kidding|actually|on second thought|(?:i|we) changed (?:my|our) minds?|בעצם|סתם|התחרטתי|התחרטנו|במחשבה שנייה)"
_ASK = (r"(?:(?:please|make (?:it|them)|(?:i|we) (?:want|prefer|would like)|with|let's have|עדיף|אני רוצה|אנחנו רוצים|תעשו|עם) ){0,2}")
_BACK = tuple((axis, re.compile(rf'{_CHANGED},? {_ASK}(?:{look})(?: please| instead| בבקשה)?'), names) for axis, look, names in (
    ('corners', r'(?:rounded|round|soft|curved)(?: edges)?|עגולות|מעוגלות|רכות|עגול|מעוגל', ('round', 'soft')),
    ('corners', r'(?:sharp|square)(?: edges)?|חדות|ישרות', ('square',))))
# what ends a change of mind although the sentence is not read: a look of the other side anywhere in it, or a sentence that is nothing but one
# of these right after it. Both only give the clear wish back, never a look of their own. The list is closed: another way to say it stays open.
_LOOKS = {('round', 'soft'): re.compile(r'\b(?:round(?:ed)?|soft|curved)\b|(?<![א-ת])[ובהל]?(?:עגול|מעוגל|רכות|רך)'),
          ('square',): re.compile(r'\b(?:sharp|square)\b|(?<![א-ת])[ובהל]?(?:חד|ישר)(?:ות|ה|ים)?(?![א-ת])')}
# a look they refuse ("not sharp", "sharp feels too cold") is no wish for it; "not sharp enough" and "why not sharp" are
_REFUSED = {side: re.compile(rf"(?<!why )(?<!למה )\b(?:not|no|never|don't|without|less|too|לא|בלי|ללא|פחות) (?:(?:more|want|so|too|the|any|רוצה|רוצים|כל כך) ){{0,2}}(?:{look.pattern})(?! enough| ?[א-ת]* מספיק)"
                             rf"|(?:{look.pattern})[א-ת]*(?: (?:edges|is|are|feels?|looks?|זה|נראה|מרגיש)){{0,2}} (?:too \w+|[א-ת]+ מדי)") for side, look in _LOOKS.items()}
_NEVER_MIND = re.compile(r"(?:no,? wait|wait,? no|scratch that|forget (?:it|that)|never ?mind|(?:just )?kidding|סתם|לא משנה|תשכחו מזה|עזבו|בעצם לא)")


def plain(text: str) -> str:
    """The text as quotes are compared: one kind of quote mark, no direction marks, single spaces, lower case."""
    return ' '.join(unicodedata.normalize('NFC', text).translate(_MARKS).casefold().split())


def _chosen_for_them(prompt: str) -> set:
    """The labels of _THEIR_ANSWERS whose value 148AI chose on their behalf."""
    m = _DELEGATED.search((prompt or '').partition(Fx.BRIEF_MARKER)[2])
    return {'Visual references'} if m and 'references' in [k.strip() for k in m.group(1).split(',')] else set()


def customer_words(prompt: str) -> str:
    """The customer's request, and the answers in the brief that are theirs word for word. Audience, main action, screens and initial
    content are left out: they are often a label or a value 148AI wrote, and a quote of those would prove nothing."""
    lines = [ln for label in _THEIR_ANSWERS if label not in _chosen_for_them(prompt) for ln in Fx.approved_lines(prompt, label)]
    return '\n'.join([Fx.request_text(prompt), *(ln.partition(':')[2].strip() for ln in lines)])


def _unsure_words(prompt: str) -> str:
    """The brief lines that may be the customer's words or 148AI's (audience, main action, screens, initial content): never a quote,
    never read as a wish, but a look they mention may be the customer changing their mind."""
    return '\n'.join(ln for ln in Fx.customer_text(prompt).splitlines() if ln.startswith(Fx.CUSTOMER_LINES) and not ln.startswith(_THEIR_ANSWERS))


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
    if not m:
        return []                                                  # "rounded corners, no shadows" may be about glass shelves
    said, rest = m.group('list'), []
    for axis, pattern, allowed in reversed(_WISHES):               # the negated wordings hold the plain ones
        for found in pattern.finditer(said):
            rest.append((found.start(), axis, allowed, found.group(0)))
        said = pattern.sub(lambda f: ' ' * len(f.group(0)), said)
    rest.sort()
    for (_, _, _, a), (at, _, _, b) in zip(rest, rest[1:]):
        if re.match(_NOT, a) and not re.match(_NOT, b) and not re.search(r'(?:with|עם) $', m.group('list')[:at]):
            return []                                              # "without shadows and sharp corners"
    return [(axis, allowed, words) for _, axis, allowed, words in rest]


def stated(prompt: str) -> dict:
    """{axis: {'allowed', 'words'}} of the sentences with one reading. An axis the customer mentions anywhere else too, or
    contradicts, is left to the director; so is one that a line of _unsure_words mentions."""
    out, unread = {}, set()
    for sentence in re.findall(_SENTENCE, customer_words(prompt)):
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
    unread |= {axis for axis, noun in _NOUN.items() if noun.search(plain(_unsure_words(prompt)))}
    return {axis: wish for axis, wish in out.items() if axis not in unread}


def _takes_back(axis: str, wish: dict, prompt: str) -> bool:
    """Whether the customer took back what `stated` read, for the look the director says: a sentence right after the wish (or after another
    change of mind) in their own request, all of it a changed mind (_BACK) for that look, and after it no read wish on this axis, no
    word of the other look (_LOOKS; one they refuse, _REFUSED, does not count) and not directly a _NEVER_MIND. Corners only. A later change in words of none of these lists is not
    seen: then the change before it stands, when the director says so too. Nor is it seen that a look word is about something else ("open
    at 9 sharp", "soft drinks"): then the clear wish stands."""
    follows, last = False, None
    for sentence in re.findall(_SENTENCE, Fx.request_text(prompt)):
        sentence = plain(sentence).lstrip('-*• ').strip()
        if not sentence:
            continue
        names = next((n for a, back, n in _BACK if a == axis and back.fullmatch(sentence)), None)
        if any(a == axis for a, _, _ in _wishes_in(sentence)):
            follows, last = True, None
        elif names is None:
            if last and (any(last != side and look.search(_REFUSED[side].sub(' ', sentence)) for side, look in _LOOKS.items()) or follows and _NEVER_MIND.fullmatch(sentence)):
                last = None
            follows = False
        elif follows:
            last = names
        elif last != names:
            last = None
    return last is not None and set(wish['allowed']) <= set(last)


def decided(brief, prompt: str) -> dict:
    """The director's quoted wishes and the net's. Where the two leave nothing in common the sentence the code read stands, unless the
    customer takes it back right after ("sharp corners on the site. just kidding, rounded")."""
    out = quoted(brief, prompt)
    for axis, wish in stated(prompt).items():
        both = [a for a in out[axis]['allowed'] if a in wish['allowed']] if axis in out else wish['allowed']
        if both or not _takes_back(axis, out[axis], prompt):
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
