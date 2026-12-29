"""A date or a price the customer gave, written another way, is still his: the page's values are PARSED and compared with the
parsed values of his text, never the strings. 14.5.2027, 14/05/27 and "14 במאי 2027" are one date; "38 שח", "38 ש״ח" and
"38 ₪" one price. A value that does not equal one of his stays in the text and meets the claim checks as ever.

Also masked: the page's counters of itself ("תמונה 2 מתוך 4"), which are not claims about the business.
"""
from __future__ import annotations

import re

_HE_MONTHS = ('ינואר', 'פברואר', 'מרץ|מרס', 'אפריל', 'מאי', 'יוני', 'יולי', 'אוגוסט', 'ספטמבר', 'אוקטובר', 'נובמבר', 'דצמבר')
_EN_MONTHS = ('january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november',
              'december')
_MONTHS = {name: n for n, names in enumerate(_HE_MONTHS, 1) for name in names.split('|')}
_MONTHS.update({name: n for n, name in enumerate(_EN_MONTHS, 1)})
_NAME = '|'.join(sorted(_MONTHS, key=len, reverse=True))
_SEP = r'\s*(?:עד|[–—-])\s*ה?-?\s*'
_YEAR = r'(?:\s*,?\s*(?P<y>(?:19|20)\d\d))?'
_WRITTEN = re.compile(rf'(?<![\d./])(?P<d>\d{{1,2}})(?:{_SEP}(?P<d2>\d{{1,2}}))?\s*(?:ב|ל|of )?(?P<m>{_NAME})(?![א-תa-z]){_YEAR}', re.I)
_ENGLISH = re.compile(rf'\b(?P<m>{"|".join(_EN_MONTHS)})\s+(?P<d>\d{{1,2}})(?:st|nd|rd|th)?{_YEAR}(?![\d])', re.I)
_DIGITS = re.compile(r'(?<![\d./])(?P<d>\d{1,2})(?P<s>[./])(?P<m>\d{1,2})(?:(?P=s)(?P<y>\d{4}|\d\d))?(?![\d]|[./]\d)')
_ISO = re.compile(r'(?<![\d-])(?P<y>(?:19|20)\d\d)-(?P<m>\d\d)-(?P<d>\d\d)(?![\d-])')
_RATING_AFTER = re.compile(r'\s*(?:★|כוכב|בגוגל|בטריפ|/\s*\d)')
_AMOUNT = r'\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?'
_CURRENCY = r'₪|\$|€|ש["״\']?ח|שקלים|שקל|NIS'
_MONEY = re.compile(rf'(?:(?P<before>₪|\$|€)\s*(?P<a>{_AMOUNT}))|(?:(?<![\d.,])(?P<b>{_AMOUNT})\s*(?P<after>{_CURRENCY})(?![א-תA-Za-z]))')
_COUNTER = re.compile(r'(?:תמונה|שקופית|שקף|המלצה|slide|photo|image)\s*\d{1,3}\s*(?:מתוך|מ-|/|of)\s*\d{1,3}', re.I)


def _dates(text: str):
    """(start, end, [(day, month, year or None)]) of every date written in the text."""
    for rx in (_WRITTEN, _ENGLISH, _ISO, _DIGITS):
        for m in rx.finditer(text):
            g = m.groupdict()
            month = _MONTHS.get(g['m'].lower()) if not g['m'].isdigit() else int(g['m'])
            year = int(g['y']) if g.get('y') else None
            if year is not None and year < 100:
                year += 2000
            days = [int(g['d'])] + ([int(g['d2'])] if g.get('d2') else [])
            if not month or month > 12 or not all(1 <= d <= 31 for d in days):
                continue
            if rx is _DIGITS and not year and _RATING_AFTER.match(text, m.end()):
                continue
            yield m.start(), m.end(), [(d, month, year) for d in days]


def _currency(mark: str) -> str:
    return mark if mark in ('$', '€') else 'ILS'


def _money(text: str):
    for m in _MONEY.finditer(text):
        amount = float((m.group('a') or m.group('b')).replace(',', ''))
        yield m.start(), m.end(), (amount, _currency(m.group('before') or m.group('after')))


def mask(text: str, said: str, prices: tuple = ()) -> str:
    """`text` with the dates and prices that equal one of the customer's (`said`; `prices`: the price spans the fact sheet read
    from his words, which may carry no currency) and the page's own counters taken out."""
    out = _COUNTER.sub(' ', text)
    theirs = {d for _, _, found in _dates(said) for d in found}
    paid = {v for _, _, v in _money(said)}
    for span in prices:
        for number in re.findall(_AMOUNT, span):
            if not re.search(r'[$€]', span):
                paid.add((float(number.replace(',', '')), 'ILS'))
    cut = [(a, b) for a, b, found in _dates(out)
           if all(any(d == td and mo == tm and (y is None or y == ty) for td, tm, ty in theirs) for d, mo, y in found)]
    cut += [(a, b) for a, b, value in _money(out) if value in paid]
    for a, b in sorted(cut, reverse=True):
        out = out[:a] + ' ' * (b - a) + out[b:]
    return out
