"""Warehouse 124, the owner's decision of 2026-11-29: the vision station of the screenshot fix. gpt-6.1-sol first, gemini-3.8-flash
second (both have production evidence of reading screenshots in vision_models), the floors 85/70 unchanged, and never the
conversation station's model (shot_fix rule 6)."""
from __future__ import annotations

import unittest

from omni_prod import shot_fix as SF
from omni_prod import vision_models
from omni_prod.intelligence import inventory
from omni_prod.intelligence.task_policy import CONVERSATION_STATION, TASK_CLASSES, eligible, task_class


class TheModelOfTheScreenshotFix(unittest.TestCase):
    def test_gpt_sol_is_first_gemini_flash_second_and_the_floors_are_unchanged(self):
        tc = task_class('screenshot_fix')
        self.assertEqual(tc.prefer_models, ('openai-gpt-6-1-sol', 'gemini-3-8-flash'))
        self.assertEqual((tc.preferred_floor, tc.mandatory_floor), (85, 70))

    def test_each_preferred_name_is_a_catalog_endpoint_whose_model_reads_images(self):
        by_key = {entry.model_key: entry for entry in inventory.INVENTORY}
        for name in task_class('screenshot_fix').prefer_models:
            with self.subTest(name=name):
                self.assertIn(name, by_key)
                self.assertTrue(by_key[name].supports_vision)
                self.assertTrue(vision_models.accepts_images(by_key[name].provider_model_id))

    def test_the_conversation_agents_model_is_not_the_station(self):
        self.assertTrue(set(CONVERSATION_STATION).isdisjoint(task_class('screenshot_fix').prefer_models))
        self.assertEqual(TASK_CLASSES['screenshot_fix'].key, SF.TASK)

    def test_the_conversation_agents_model_is_refused_for_this_task_by_code(self):
        for model in ('claude-sonnet-5-5', 'anthropic-claude-sonnet-5-5'):
            with self.subTest(model=model):
                self.assertFalse(eligible(SF.TASK, model_id=model, quality=100))
                self.assertTrue(eligible('conversation', model_id=model, quality=100))     # still the conversation's own model
        for model in ('gpt-6.1-sol', 'gemini-3.8-flash'):
            self.assertTrue(eligible(SF.TASK, model_id=model, quality=90))


if __name__ == '__main__':
    unittest.main()
