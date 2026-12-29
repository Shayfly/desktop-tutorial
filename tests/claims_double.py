"""The product reviewer's answer about the page's claims, for tests: what a reader that answers honestly would send.

It reads only the request's payload (`page_blocks`, `customer_words`, as claims.ClaimsReader.extend sends them). A price is
claimed with the customer's own words for the item shown before it; every other block is `plain`, unless the test names words
that are a claim nobody wrote (`unsaid`), which are claimed with an empty quote."""
import json
import re

_MONEY = re.compile(r'(?:₪|\$|€)\s*(\d[\d,]*)|(\d[\d,]*)\s*(?:₪|\$|€|ש["״]ח|שקלים|שקל)')
_PART = re.compile(r'[;\n•|]|,(?!\d)|\.(?!\d)')


def _price(blocks: list, at: int, customer: str) -> dict:
    """The claim for the price in blocks[at]: the run of blocks back to the nearest one that names the item the customer priced."""
    found = _MONEY.search(blocks[at])
    value = (found.group(1) or found.group(2)).replace(',', '')
    for part in _PART.split(customer):
        part = ' '.join(part.split())
        for money in _MONEY.finditer(part):
            if (money.group(1) or money.group(2)).replace(',', '') != value:
                continue
            words = part[:money.start()].split()
            for start in range(len(words)):
                item = ' '.join(words[start:]).strip(' :-–')
                if len(item) < 2:
                    continue
                for back in range(at, max(-1, at - 4), -1):
                    text = ' '.join(blocks[back:at + 1])
                    if item in text and len(_MONEY.findall(text)) == 1:
                        return {'blocks': list(range(back + 1, at + 2)), 'text': text, 'kind': 'price', 'item': item,
                                'quote': f'{item} {part[money.start():money.end()]}' if f'{item} {part[money.start():money.end()]}'
                                in customer else part}
    return {'blocks': [at + 1], 'text': blocks[at], 'kind': 'price', 'item': '', 'quote': ''}


def answer(kw: dict, unsaid=(), praise=()) -> dict:
    try:
        payload = json.loads(kw['user'])
        blocks = [text for _, text in payload['page_blocks']]
        customer = ' '.join(payload['customer_words'].split())
    except (ValueError, KeyError, TypeError):
        return {'findings': []}
    claims = []
    for at, block in enumerate(blocks):
        marked = next((w for w in (*unsaid, *praise) if w in block), None)
        if marked is not None:
            claims.append({'blocks': [at + 1], 'text': block, 'kind': 'praise' if marked in praise else 'fact', 'item': '', 'quote': ''})
        elif _MONEY.search(block):
            claims.append(_price(blocks, at, customer))
    claimed = {n for claim in claims for n in claim['blocks']}
    return {'findings': [], 'claims': claims, 'plain': [n for n in range(1, len(blocks) + 1) if n not in claimed]}
