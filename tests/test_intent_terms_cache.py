"""has_term keeps its answers per (text, terms) in a bounded cache, and the answer never changes (CI performance, 2026-12-22).

A measured conversation asks has_term 41,188 times and 958 different questions: the intake tests spent about a third of their
time re-asking. The function is pure in (text, terms): no flag, no environment, no table that changes while the process runs.
These tests hold that: the answers equal the original function on thousands of pairs from our own corpus (Hebrew, Arabic,
quotes, None, a number), the cache key has both the text and the terms, and a text over the bound is never kept."""
import ast
import re
import sys
import unittest
from pathlib import Path

from omni_prod import intent_terms as IT
from omni_prod.persistence import STRONG_TERMS

ROOT = Path(__file__).resolve().parent.parent


def _original(text, *terms):
    """has_term as it was before the cache (main 409d7cd), kept here as the oracle."""
    low = " ".join(str(text).lower().split())
    for term in terms:
        if not term:
            continue
        if all(ord(ch) < 128 for ch in term):
            words = [re.escape(w) for w in term.lower().split()]
            body = r"[\s\-]+".join(words)
            if re.search(rf"(?<![a-z0-9]){body}(?:s|es)?(?![a-z0-9])", low):
                return True
        elif term.lower() in low:
            return True
    return False


def _corpus():
    """Customer sentences of our own tests: every string constant of two intake corpora with a letter in it, 3 to 400 characters."""
    out = []
    for name in ('test_intake_lead_corpus.py', 'test_led_conversation.py', 'test_free_conversation_writer.py'):
        tree = ast.parse((ROOT / 'tests' / name).read_text(encoding='utf-8'))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and 3 <= len(node.value) <= 400 \
                    and re.search(r'[A-Za-z\u0590-\u05ff\u0600-\u06ff]', node.value):
                out.append(node.value)
    return sorted(set(out))


EXTRA = ['', ' ', 'NONE', 'None', 'App  Store!', 'تطبيق للجوال ومتجر', 'חנות אפליקציות לאנדרואיד', 'she said "no app"', "it's an 'Android' thing",
         'iPhone\tapp', 'mobile-app', 'AI   agent', 'travel agents', 'ünïcode ios', '\u05d0\u05e0\u05d3\u05e8\u05d5\u05d0\u05d9\u05d3']
TERM_SETS = [(), ('',), ('android',), ('ios', 'iphone', 'ipad'), ('app store', 'play store'), ('mobile',), tuple(STRONG_TERMS)[:6],
             ('אנדרואיד', 'מובייל'), ('ai agent', 'chatbot', 'סוכן ai'), ('', 'android'), ('تطبيق',), ('none',), ('unity',)]


class TheAnswerNeverChanges(unittest.TestCase):
    def test_thousands_of_pairs_from_our_corpus_answer_as_the_original_does(self):
        texts = _corpus() + EXTRA + [None, 0, 12345, 4.5, True, ['android'], ('x',)]
        pairs = [(t, ts) for t in texts for ts in TERM_SETS]
        self.assertGreater(len(pairs), 3000, len(pairs))
        for t, ts in pairs:
            expected = _original(t, *ts)
            self.assertEqual(IT.has_term(t, *ts), expected, (t, ts))        # computed
            self.assertEqual(IT.has_term(t, *ts), expected, (t, ts))        # answered from the cache
        self.assertGreater(IT._has_term_kept.cache_info().hits, 3000)

    def test_a_call_without_terms_and_a_call_without_text_are_not_mixed_up_with_other_calls(self):
        self.assertFalse(IT.has_term('android'))                     # no terms: nothing to find, even after 'android' was asked
        self.assertTrue(IT.has_term('android', 'android'))
        self.assertFalse(IT.has_term('', 'android'))                 # no text: nothing found, even after the same term found one
        self.assertTrue(IT.has_term('an android app', 'android'))
        self.assertFalse(IT.has_term('an android app'))
        self.assertTrue(IT.has_term(None, 'none'))                   # str(None), as before

    def test_the_function_reads_nothing_that_changes_while_the_process_runs(self):
        code = IT._has_term.__code__
        self.assertEqual(set(code.co_names) - {'join', 'lower', 'split', '_is_latin', '_pattern', 'search'}, set(), code.co_names)
        self.assertEqual(set(IT._is_latin.__code__.co_names) - {'all', 'ord'}, set())
        self.assertEqual(set(IT._pattern.__wrapped__.__code__.co_names) - {'lower', 'split', 'escape', 're', 'join', 'compile'}, set())


class TheCacheIsBounded(unittest.TestCase):
    def setUp(self):
        IT._has_term_kept.cache_clear()

    def test_a_text_over_the_bound_is_answered_and_never_kept(self):
        long_text = 'x ' * (IT._CACHED_TEXT_MAX // 2) + 'android'            # longer than the bound
        self.assertGreater(len(long_text), IT._CACHED_TEXT_MAX)
        self.assertTrue(IT.has_term(long_text, 'android'))
        self.assertEqual(IT._has_term_kept.cache_info().currsize, 0)
        short = 'a short text with android'
        self.assertTrue(IT.has_term(short, 'android'))
        self.assertEqual(IT._has_term_kept.cache_info().currsize, 1)

    def test_a_text_of_exactly_the_bound_is_kept_and_one_more_is_not(self):
        at = 'a' * (IT._CACHED_TEXT_MAX - 8) + ' android'
        self.assertEqual(len(at), IT._CACHED_TEXT_MAX)
        IT.has_term(at, 'android')
        self.assertEqual(IT._has_term_kept.cache_info().currsize, 1)
        IT.has_term(at + 'x', 'android')
        self.assertEqual(IT._has_term_kept.cache_info().currsize, 1)

    def test_the_cache_never_holds_more_than_its_size(self):
        for i in range(IT._CACHE_SIZE + 500):
            IT.has_term(f'text number {i} android', 'android')
        self.assertEqual(IT._has_term_kept.cache_info().currsize, IT._CACHE_SIZE)
        self.assertEqual(IT._has_term_kept.cache_info().maxsize, 2048)
        self.assertEqual(IT._CACHED_TEXT_MAX, 20_000)


if __name__ == '__main__':
    unittest.main()
