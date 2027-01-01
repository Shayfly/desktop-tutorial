"""What the page says about the business, read by the reviewer model and verified by code (full_page.py).

The product review already calls a model on every version that passes the earlier checks. On a full page that same call also
gets the page's text in numbered blocks and the customer's own words, and answers, for every block, either `plain` or the
claims in it, each with the words of the customer that say it. Code never decides what a sentence means and holds no list of
claim words. It checks only what can be checked: every block was answered; a claim's words are on the page; its quote is in
the customer's words, character for character; praise is exactly as the customer wrote it; and a price stands next to the
same item on the page and in the quote. A version the reader did not answer for is not passed as checked.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re

_LOG = logging.getLogger(__name__)

BLOCKS_MAX = 400
TEXT_MAX = 60_000         # every block is read whole; a page with more text than this is not read, so not passed
MAX_TOKENS = 9000
FINDINGS_MAX = 8

SYSTEM = (
    ' This product is ONE web page of a real business. The user message also holds `page_blocks` (the text of the page as '
    '[number, text]) and `customer_words` (everything the customer wrote). Add two keys to your JSON. `claims`: every '
    'statement on the page that a visitor would take as a fact about this business and that could be true or false: a price, '
    'a dish or product or service it offers, a name of a person, a role, kosher or other certification, allergens or '
    'ingredients, accessibility, opening days or holidays, delivery or service area, years, awards, guarantees, praise or a '
    'testimonial (also one without quotation marks, in any element, signed or not). Each is {"blocks": [the block number, or '
    'consecutive numbers when the statement runs over several], "text": the words of those blocks that state it, copied '
    'exactly, "kind": "price" or "praise" or "fact", "item": for a price, the name of the priced thing exactly as it stands in '
    'both `text` and `quote`, "quote": the customer\'s words that say this very thing about this very item, copied character '
    'for character from `customer_words`, or "" when the customer never said it}. Never quote words that are about another '
    'item, and never stretch a quote: "fresh fish" does not say "kosher". For a price, `text` holds one item and one price, '
    'and `quote` is the shortest run of words that gives that item that price. A testimonial is supported only when the '
    'customer wrote those very words. `plain`: the numbers of the blocks that state nothing of that kind (headings, '
    'invitations, button labels, atmosphere). Every block number appears in `claims` or in `plain`.')

_AMOUNT = re.compile(r'\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?')
_PART = re.compile(r'[;\n|•]|,(?!\d)|(?<!\d)\.|\.(?!\d)')


def _flat(text) -> str:
    return ' '.join(str(text or '').split())


def blocks_of(visible: list, said: list) -> list:
    """The page's texts as the reader numbers them: the body's blocks in order, then what else a visitor or a search engine
    reads (alt, title, description)."""
    seen, out = set(), []
    for text in [*visible, *said]:
        flat = _flat(text)
        if flat and flat not in seen:
            seen.add(flat)
            out.append(flat)
    return out


def _numbers(text: str) -> set:
    return {float(n.replace(',', '')) for n in _AMOUNT.findall(text)}


def _money(text: str) -> list:
    from .same_value import _money as found
    return [(start, end, value[0]) for start, end, value in found(text)]


def _price_problem(text: str, item: str, quote: str, said: str) -> str:
    """'' when the price in `text` is the price the quote gives `item`."""
    shown = {v for _, _, v in _money(text)} or _numbers(text)
    if len(shown) != 1:
        return 'it holds no single price'
    price = next(iter(shown))
    if not item or item not in text:
        return 'the priced item is not named next to the price'
    if item not in quote:
        return f'the quoted words do not name {item!r}'
    quoted = {v for _, _, v in _money(quote)} or _numbers(quote)
    if quoted != {price}:
        return f'the quoted words do not give {item!r} the price {price:g}'
    at, amount = quote.index(item), _AMOUNT.search(quote)
    between = quote[at + len(item):amount.start()] if amount.start() > at else quote[amount.end():at]
    between = re.sub(r'ש["״\'׳]?ח|שקלים|שקל|NIS', ' ', between)
    if re.search(r'[^\W\d_]', between) and not any(item in part and price in _numbers(part) for part in _PART.split(quote)):
        return f'the quoted words put {price:g} apart from {item!r}'
    if at > amount.start():          # "128 ₪ לברק": nothing else may follow the name
        for found in re.finditer(re.escape(item), said):
            after = _PART.split(said[found.end():found.end() + 25])[0]
            if _numbers(after) - {price}:
                return f'the customer wrote another number right after {item!r}'
    return ''


def verify(answer, blocks: list, customer: str) -> tuple[str, list]:
    """(why the answer cannot be used, '' when it can; the findings of an answer that can)."""
    said = _flat(customer)
    if not isinstance(answer, dict) or not isinstance(answer.get('claims'), list) or not isinstance(answer.get('plain'), list):
        return 'the answer has no `claims` and `plain` lists', []
    plain = {n for n in answer['plain'] if type(n) is int}
    findings, claimed, priced = [], set(), []
    for claim in answer['claims']:
        if not isinstance(claim, dict):
            return 'a claim is not an object', []
        numbers = claim.get('blocks')
        if (not isinstance(numbers, list) or not numbers or any(type(n) is not int or not 1 <= n <= len(blocks) for n in numbers)
                or numbers != list(range(numbers[0], numbers[0] + len(numbers)))):
            return f'a claim names no run of blocks: {numbers!r}'[:120], []
        text, quote, item = _flat(claim.get('text')), _flat(claim.get('quote')), _flat(claim.get('item'))
        held = ' '.join(blocks[n - 1] for n in numbers)
        if not text or text not in held:
            return f'a claim quotes words that are not in block {numbers}', []
        claimed.update(numbers)
        money = _money(text)
        if not quote or quote not in said:
            findings.append(f'the page says {text[:90]!r} and the customer never wrote it: remove it, or say only what he wrote')
        elif claim.get('kind') == 'praise' and text.strip(' "\'“”„«».!') not in said:
            findings.append(f'praise the customer did not write: {text[:90]!r}; show praise only in his own words')
        elif money or claim.get('kind') == 'price':
            why = _price_problem(text, item, quote, said)
            if why:
                findings.append(f'the price in {text[:90]!r} is not verified for that item ({why}): each item carries the price '
                                'the customer wrote for it')
        if money:
            priced.extend((n, v) for n in numbers for _, _, v in money)
    missing = [n for n in range(1, len(blocks) + 1) if n not in claimed and n not in plain]
    if missing:
        return f'blocks {missing[:8]} were not answered', []
    for n, block in enumerate(blocks, 1):
        for _, _, value in _money(block):
            if (n, value) not in priced:
                findings.append(f'the price in {block[:90]!r} was not read against the item it belongs to: show each price next '
                                'to the name of its item, as the customer wrote it')
    return '', list(dict.fromkeys(findings))[:FINDINGS_MAX]


class ClaimsReader:
    """One per build or change. The product review asks with `extend` and hands the answer to `read`; the page gate reads
    `verdict(html)` of the version it is judging. Verdicts are kept by the page's own bytes, never carried to another version."""

    def __init__(self, texts_of, customer_of):
        """`texts_of`: page html -> blocks; `customer_of`: () -> the customer's words."""
        self.texts_of, self.customer_of = texts_of, customer_of
        self.verdicts: dict = {}
        self.record: dict = {'reads': 0, 'unreadable': []}

    @staticmethod
    def _fits(blocks: list) -> bool:
        return len(blocks) <= BLOCKS_MAX and sum(map(len, blocks)) <= TEXT_MAX

    @staticmethod
    def _key(html: str) -> str:
        return hashlib.sha256(html.encode('utf-8')).hexdigest()

    def extend(self, repository: dict, system: str, user: str, max_tokens: int) -> tuple:
        from .render import PAGE
        html = repository.get(PAGE)
        if not isinstance(html, str) or not self._fits(self.texts_of(html)):
            return system, user, max_tokens
        payload = json.loads(user)
        payload['page_blocks'] = [[n, t] for n, t in enumerate(self.texts_of(html), 1)]
        payload['customer_words'] = self.customer_of()
        return system + SYSTEM, json.dumps(payload, ensure_ascii=False), max(max_tokens, MAX_TOKENS)

    def too_long(self, html: str) -> bool:
        return not self._fits(self.texts_of(html))

    def read(self, repository: dict, answer) -> bool:
        """True when this answer could not be used and another reading of the same page may be."""
        from .render import PAGE
        html = repository.get(PAGE)
        if not isinstance(html, str):
            return False
        blocks = self.texts_of(html)
        if self._fits(blocks):
            why, findings = verify(answer, blocks, self.customer_of())
        else:
            why, findings = 'the page holds more text than can be read', []
        self.record['reads'] += 1
        if why:
            self.record['unreadable'] = [*self.record['unreadable'], why[:200]][-6:]
            _LOG.warning('SITE_CLAIMS_NOT_READ %s', why[:200])
            return self._fits(blocks)
        self.verdicts[self._key(html)] = findings
        return False

    def verdict(self, html: str):
        """The findings of this very page, or None when it was not read."""
        return self.verdicts.get(self._key(html))
