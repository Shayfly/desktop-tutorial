"""The guard refuses an access to a browser global, not a game's own variable or field that happens to share a name (2026-12-17, the review of what the checker
refuses): g.state.history.push, s.window, team.location, `for (i = n; i-->0;)`, this.constructor. The corpus is tests/fixtures/game_genres/*.js, valid games in a natural
style; every real access (window.location, document.cookie, localStorage, fetch, eval, the constructor chain) is still refused. Mutations: tests/negative_controls/game_free_genres.json.
The page's iframe sandbox and CSP are the wall; this check is the sentence the model can act on, so it must not refuse a good game."""
from __future__ import annotations

import unittest
from pathlib import Path

from omni_prod.game_free.guard import check_code

CORPUS = sorted((Path(__file__).resolve().parent / 'fixtures' / 'game_genres').glob('*.js'))
MINIMAL = "Studio.game({ title: 't', lang: 'en', texts: { start: 'Tap to play it now', win: 'w', lose: 'l' }, init: function (g) {}, update: function (g, dt, i) {}, draw: function (g, c) {} });\n"


def _with(line: str) -> list[str]:
    return check_code(MINIMAL + line)


class TheGenreCorpus(unittest.TestCase):
    def test_the_corpus_has_at_least_twelve_games_of_different_kinds(self):
        self.assertGreaterEqual(len(CORPUS), 12)

    def test_every_valid_game_of_the_corpus_is_accepted(self):
        for f in CORPUS:
            with self.subTest(f.name):
                self.assertEqual(check_code(f.read_text(encoding='utf-8')), [], f.name)

    def test_the_idioms_that_were_refused_by_mistake_are_accepted(self):
        for line in ['g.state.history.push(1);', 'g.state.window = 3;', 'team.location = 0;', 'for (i = n; i-->0;) {}', 'var o = { window: 3, location: 1, history: [] };',
                     'var c = s.caches.size;', 'var d = g.state.Worker;', 'this.hp = 3; this.x += 1;']:
            with self.subTest(line):
                self.assertEqual(_with(line), [], line)


class TheRealAccessIsStillRefused(unittest.TestCase):
    def test_every_access_to_a_global_is_refused(self):
        for line in ['window.location = "x";', 'location.href = "x";', 'location = "x";', 'document.cookie;', 'var d = document;', 'var w = window;', 'globalThis.x = 1;', 'navigator.sendBeacon("x");',
                     'history.pushState(1);', 'history.back();', 'top.location = 1;', 'self.top.location = 1;', 'parent.document.x = 1;', 'self.caches.open("x");', 'caches.open("x");',
                     'this.document.x = 1;', 'x = cond ? window : 1;', 'var w = new Worker("x");', 'Reflect.get(a, "b");', 'new Proxy({}, {});', 'new Image();', 'localStorage.x = 1;',
                     'fetch("/x");', 'eval("1");', 'var f = new Function("1");', '[].constructor.constructor("return 1")();', '(function () {}).constructor("return 1")();',
                     'var f = new g.fn.constructor("return 1");', 'parent.postMessage(1, "*");', '-->',
                     # review of #797 (B-1): the same words by another road
                     'this.location.href = "https://phish.invalid/x";', 'var w = this; w.document.title = "x";', 'const { document: d } = this;', 'this.top.location = "x";',
                     'this.parent.document.x = 1;', 'this.caches.open("x");', 'var t = self; t.parent.location = "x";', 'var t = self; new t.Image();', 'var t = self; t.Reflect.get(a, "b");',
                     'var t = self; new t.Proxy({}, {});', 'var { top: t } = self;', 'var x = { window: self }; x.window.document.write("x");',
                     '(function () { return this; })().document.cookie;', 'Math.max.constructor("return 1")();', 'var F = Math.max.constructor;', 'var q = this;', 'f(this);', 'var o = g.state; o.document.cookie;', 'var o = g.state; o.navigator.sendBeacon("x");']:
            with self.subTest(line):
                self.assertTrue(_with('\n' + line), line)

    def test_a_script_closing_or_comment_opener_is_still_refused_anywhere(self):
        self.assertTrue(_with("var s = '<!--';"))
        self.assertTrue(_with("var s = '</script>';"))
        self.assertTrue(_with('\n   --> x'))

    def test_a_variable_with_a_global_name_gets_a_rename_hint(self):
        found = _with('var history = [];\nhistory.push(1);')
        self.assertTrue(found)
        self.assertIn("rename it (for example 'history' to 'timeline'", found[0])
