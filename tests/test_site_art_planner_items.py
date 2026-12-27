"""The planner, not site_art, makes the pictures of a menu's dishes and a gallery's items (the coordinator, 2026-12-22: prove it before site_art
relies on it). The real path of tests/test_image_per_item.py -- ProductArchitect.compile, prepare_image_prompts, the image capability stage,
generated_images.install with the vision check, a4.plan -- with the one provider the worker is configured with: Google (OMNI_GOOGLE_IMAGE_MODEL).
Doubled: the Google HTTP call (urlopen), the translation model and the vision model. The planner reads no account: Google is chosen by the worker
environment alone, for the owner's account and every other."""
from __future__ import annotations

import io
import json
import unittest
from decimal import Decimal
from types import SimpleNamespace

from omni_prod import a4
from omni_prod import generated_images as G
from omni_prod.capability_repository import MemoryCapabilityRepository
from omni_prod.image_prompt import gateway_translator, prepare_image_prompts
from omni_prod.product_architect import ProductArchitect
from omni_prod.providers.image_provider import build_image_capability_stage
from tests.test_image_per_item import Translator, Vision
from tests.test_site_art import ENV, Durable, MemoryArtifactStore, Transport

BRIEF = ('--- Approved project brief (binding; fingerprint 0123456789abcdef) ---\n'
         'Sign-in: NONE. Do not add login, sessions, users or roles.\n'
         'Product kind: CONTENT-ONLY website. Visitors only read the page and nothing from visitors is saved; no accounts, no record-saving forms and no '
         'record APIs. Show the content, prices and links exactly as given.\n'
         'Product decisions v1: {"version":1,"persistence":"none","source":"customer"}\n'
         'Main action: %s\n'
         'Initial content: %s\n'
         'Language: Hebrew, right-to-left; dates shown as DD/MM/YYYY.')
MENU = ('אתר למסעדה איטלקית "לה פסטה" בתל אביב.\nתפריט:\nפיצה מרגריטה - 52 ש"ח - עגבניות ובזיליקום\nפסטה קרבונרה - 64 ש"ח - ביצים ובייקון\n'
        'סלט קפרזה - 44 ש"ח - מוצרלה ועגבניות\nטירמיסו - 36 ש"ח - קינוח קלאסי\n')
DISHES = ('פיצה מרגריטה', 'פסטה קרבונרה', 'סלט קפרזה', 'טירמיסו')
RESTAURANT = MENU + 'שים ליד כל מנה תמונה של המנה\n' + BRIEF % ('הצגת התפריט והזמנת שולחן', 'לה פסטה; מנות: ' + ', '.join(DISHES[:-1]) + ' ו' + DISHES[-1])
RESTAURANT_NO_ASK = MENU + BRIEF % ('הצגת התפריט והזמנת שולחן', 'לה פסטה; מנות: ' + ', '.join(DISHES[:-1]) + ' ו' + DISHES[-1])
GALLERY_ITEMS = ('חתונות', 'ילדים', 'משפחות', 'נוף')
GALLERY = ('אתר לסטודיו לצילום "אור" בחיפה. ליד כל קטגוריה בגלריה שים תמונה של הקטגוריה.\n'
           + BRIEF % ('הצגת עבודות הסטודיו', 'סטודיו אור; קטגוריות: ' + ', '.join(GALLERY_ITEMS[:-1]) + ' ו' + GALLERY_ITEMS[-1]))


def compile_contract(prompt):
    return ProductArchitect().compile(prompt, project_id='prj_items', contract_version=1)


def image_reqs(contract):
    return [r for r in contract.capability_plan.requirements if r.key == G.IMAGE_CAPABILITY]


def build(prompt):
    """The worker's order on the compiled contract, with the Google provider and the seams doubled."""
    contract = compile_contract(prompt)
    transport, store, translator, vision = Transport(), MemoryArtifactStore(), Translator(), Vision()
    stage = build_image_capability_stage(env=ENV, repository=MemoryCapabilityRepository(), artifact_store=store, journal=Durable(),
                                         worker_id='w1', urlopen=transport)
    plan = prepare_image_prompts(contract.capability_plan, translate=gateway_translator(translator), store=store, build_id='bld_items',
                                 project_id='prj_items', only=set(stage.assignments_resolver(contract.capability_plan) or {}))
    assigned = stage.assignments_resolver(plan)
    evidence = stage.prepare(build_id='bld_items', project_id='prj_items', plan=plan, authorized_maximum_usd=Decimal('3.00'), now=1000.0)
    core = SimpleNamespace(executor=None, repository_transform=None)
    G.install(SimpleNamespace(core=core), prompt=contract.prompt, plan=plan, evidence=evidence, store=store, vision=vision)
    return SimpleNamespace(contract=contract, plan=plan, assigned=assigned, transport=transport, core=core, vision=vision)


class TheMenuOfARestaurant(unittest.TestCase):
    def test_a_menu_with_the_ask_gets_one_google_picture_per_dish_each_placed_next_to_its_dish(self):
        run = build(RESTAURANT)
        items = [r for r in image_reqs(run.contract) if r.purpose == a4.ITEM_PURPOSE]
        self.assertEqual(tuple(r.constraints['subject'] for r in items), DISHES)
        self.assertEqual({a.provider for a in run.assigned.values()}, {'gemini-image-gemini-nano-banana-2.1'})          # the Google provider the worker env names (OMNI_GOOGLE_IMAGE_MODEL)
        self.assertEqual(len(run.transport.bodies), 1 + len(DISHES))                                    # the default hero + the dishes
        slots = a4.plan([], run.core.generated_images)
        rules = a4.rules(slots)
        for dish in DISHES:
            self.assertIn(f'It shows "{dish}": put it next to that item.', rules)

    def test_a_menu_without_the_ask_gets_no_dish_pictures_only_the_default_hero(self):
        run = build(RESTAURANT_NO_ASK)
        self.assertEqual([r for r in image_reqs(run.contract) if r.purpose == a4.ITEM_PURPOSE], [])
        self.assertEqual(len(run.transport.bodies), 1)


class TheGalleryOfAStudio(unittest.TestCase):
    def test_a_gallery_with_the_ask_gets_one_google_picture_per_category_each_placed_next_to_its_item(self):
        run = build(GALLERY)
        items = [r for r in image_reqs(run.contract) if r.purpose == a4.ITEM_PURPOSE]
        self.assertEqual(tuple(r.constraints['subject'] for r in items), GALLERY_ITEMS)
        self.assertEqual({a.provider for a in run.assigned.values()}, {'gemini-image-gemini-nano-banana-2.1'})
        rules = a4.rules(a4.plan([], run.core.generated_images))
        for item in GALLERY_ITEMS:
            self.assertIn(f'It shows "{item}": put it next to that item.', rules)


if __name__ == '__main__':
    unittest.main()
