"""The words the free-studio checker refuses as words (2026-12-17, the review of what it refuses: a league keeps a `history`, a quiz a `window`, a trip a `location`).
The checker is not loosened (a top-level var named like a global IS the global, and an alias reaches the page): the model is told, in the prompt, not to use them as its
own names, and the finding says how to rename. One list, guard.RESERVED_NAMES, feeds the prompt and the hint; this file keeps the list, the rules and the prompt equal.
Mutations: tests/negative_controls/game_free_reserved_names.json."""
from __future__ import annotations

import re
import unittest

from omni_prod.game_free import guard as G
from omni_prod.game_free import prompt as PR

M = "Studio.game({ title: 't', lang: 'en', texts: { start: 'Tap to play it now', win: 'w', lose: 'l' }, init: function (g) {}, update: function (g, dt, i) {}, draw: function (g, c) {} });\n"


def _word(w: str) -> re.Pattern:
    return re.compile(r'(?<![\w$])' + re.escape(w) + r'(?![\w$])')


def _words_the_rules_refuse_as_a_name() -> set[str]:
    """Every word in a rule's pattern that the checker refuses when a game uses it as the name of its own variable (found by trying it, not by a list kept by hand)."""
    found = set()
    for rule in G._RULES:
        for token in set(re.findall(r'[A-Za-z_$][A-Za-z0-9_$]{2,}', re.sub(r'\\[a-zA-Z]', ' ', rule[0]))):
            if G.check_code(M + f'var {token} = {{}}; {token}.a = 1; {token}[0] = 2; {token}.b();'):
                found.add(token)
    return found


class TheReservedNames(unittest.TestCase):
    def test_every_word_a_rule_refuses_as_a_name_is_on_the_list(self):
        found = _words_the_rules_refuse_as_a_name()
        self.assertIn('history', found)          # the word of the corpus: the probe must see it
        self.assertIn('window', found)
        missing = sorted(found - set(G.RESERVED_NAMES) - {'Studio'})
        self.assertEqual(missing, [], 'a rule refuses a word as a name that the model is not told about (add it to guard.RESERVED_NAMES)')

    def test_every_word_on_the_list_is_in_the_prompt_as_a_word(self):
        for w in G.RESERVED_NAMES:
            with self.subTest(w):
                self.assertTrue(_word(w).search(PR.SYSTEM), f'{w} is refused by the checker and not in the prompt')
        self.assertIn('RESERVED WORDS', PR.SYSTEM)
        self.assertNotIn('@@', PR.SYSTEM)

    def test_the_prompt_names_a_replacement_for_the_words_a_game_really_needs(self):
        for old, new in (('history', 'timeline'), ('window', 'timeWindow'), ('location', 'place')):
            self.assertIn(f'`{new}` for a {"window of time" if old == "window" else old}', PR.SYSTEM)

    def test_the_prompt_says_both_ways_what_is_refused_of_a_constructor(self):
        # review of #799: the prompt must not push the model away from ES6 classes: reading `.constructor` is refused, declaring a constructor is not
        self.assertTrue(G.check_code(M + 'var k = x.constructor;'))
        self.assertEqual(G.check_code(M + 'class Enemy { constructor(x) { this.x = x; } clone() { return new Enemy(this.x + 1); } }'), [])
        for w in G.RESERVED_PROPERTIES:
            self.assertIn('`.' + w + '`', PR.SYSTEM)
            self.assertNotIn(w, G.RESERVED_NAMES)                # a name that is refused only as a property is not told as a name that is refused everywhere
        self.assertIn('DECLARE its own `constructor() { ... }`', PR.SYSTEM)
        self.assertNotIn('@@', PR.SYSTEM)

    def test_a_finding_on_a_reserved_word_says_how_to_rename_it(self):
        found = G.check_code(M + 'var history = []; history.push(1);')
        self.assertTrue(found)
        self.assertIn("rename it: 'history' to 'timeline'", found[0])
        self.assertIn('isTouch. If this is your own variable', found[0])      # a sentence of its own

    def test_a_finding_on_another_rule_has_no_rename_hint(self):
        for line in ('var r = Math.random();', 'var t = Date.now();', 'fetch("/x");'):
            with self.subTest(line):
                self.assertNotIn('rename it', ' '.join(G.check_code(M + line)))

    def test_the_checker_is_not_loosened_by_this_change(self):
        for line in ('g.state.history.push(1);', 'var o = { window: 3 };', 'team.location = 0;', 'this.constructor.name;', 'var d = document;'):
            with self.subTest(line):
                self.assertTrue(G.check_code(M + line), line)
