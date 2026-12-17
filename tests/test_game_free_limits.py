"""The free game studio's limits (2026-12-17, the owner's football game bld "ליגת הכוכבים": refused twice, 63,057 characters, and five 'Studio.' lines).
No browser, no model call. Mutations: tests/negative_controls/game_free_limits.json.

Part 1: the handles. The prompt taught Studio.counter, the guard refused it. The one list is guard.ALLOWED_HANDLES; the prompt and the kit's exports must agree with it."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

from omni_prod.game_free import guard as G
from omni_prod.game_free import prompt as PR
from omni_prod.game_free.guard import ALLOWED_HANDLES, check_code

ROOT = Path(__file__).resolve().parents[1]
KIT = (ROOT / 'omni_prod/game_free/studio.js').read_text(encoding='utf-8')
MINIMAL = "Studio.game({ title: 't', lang: 'en', texts: { start: 'Tap to play it now', win: 'w', lose: 'l' }, init: function (g) {}, update: function (g, dt, i) {}, draw: function (g, c) {} });"


class TheHandles(unittest.TestCase):
    def test_every_handle_the_prompt_teaches_is_allowed_by_the_guard(self):
        taught = set(re.findall(r'\bStudio\.([A-Za-z]+)', PR.SYSTEM))
        self.assertIn('counter', taught)            # the handle that was refused: the test must see it
        self.assertEqual(sorted(taught - set(ALLOWED_HANDLES)), [], 'the prompt teaches a handle the guard refuses')

    def test_every_handle_the_kit_exports_is_allowed_by_the_guard(self):
        block = KIT[KIT.index('window.Studio = {'):]
        block = block[:block.index('};')]
        exported = set(re.findall(r'\b([A-Za-z]+)\s*:', block))
        self.assertIn('counter', exported)
        self.assertEqual(sorted(exported - set(ALLOWED_HANDLES)), [], 'the kit exports a handle the guard refuses')
        self.assertEqual(sorted(set(ALLOWED_HANDLES) - exported), [], 'the guard allows a handle the kit does not have')

    def test_a_game_that_counts_stages_with_the_kits_counter_is_accepted(self):
        self.assertEqual(check_code(MINIMAL + "\nvar label = Studio.counter(2, 3);"), [])

    def test_a_handle_the_game_may_not_use_is_named_in_the_finding(self):
        found = check_code(MINIMAL + "\nvar x = Studio.internals(1);")
        self.assertEqual(len(found), 1)
        self.assertIn("'Studio.internals'", found[0])
        self.assertIn('Studio.counter', found[0])      # the allowed ones are listed, so the model knows what to write
        self.assertIn('line 2', found[0])

    def test_the_kits_own_save_handle_is_still_refused(self):
        self.assertTrue(check_code(MINIMAL + "\nvar s = StudioSave;"))
        self.assertTrue(check_code(MINIMAL + "\nvar s = Studio.save;"))
