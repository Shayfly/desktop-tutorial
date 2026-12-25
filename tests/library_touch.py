"""The library's 44 px rule for a phone (2026-12-25), taken out of a page: what is left is byte for byte the page main built before it."""
import re

RULE = re.compile(r'@media ?\(max-width: ?767px\) ?\{(?:[^{}]*\{[^{}]*\})*\s*\}\n?')


def before_touch(html: str) -> str:
    left, times = RULE.subn('', html)
    if times != 1 or '44px on a phone' in left or '2.75rem' not in RULE.search(html).group(0):
        raise AssertionError(f'the 44 px rule stands {times} times in the page, not once')
    return left
