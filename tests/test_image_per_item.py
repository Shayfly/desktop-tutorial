"""A picture of EACH item the customer named, each made from its own item (the owner, 2026-11-26: "אין דבר כזה תקרת
תמונות לבטל מיד").

Production, 2026-11-25 (tests/fixtures/site_content_bld_3938e570.json: route-honesty's read-only row, redacted, sha256
checked below). The owner's GOA build asked "ליד כל נושא ממה שאנחנו מוכרים תשים תמונה של הנושא" for nine product
categories. A4 counted ONE picture (it counts only a number written next to the picture word), and a number of
pictures was one requirement with one subject anyway: N takes of the same picture, cut to 3.

Now the customer's words are read by one_page.beyond (picture_per_item, the reader the content route uses -- law 9),
the items are the list the approved brief's "Initial content:" line labels ("קטגוריות: ..."), and each item is one
requirement with that item as its subject. Each is generated, checked against its own item and placed next to it.

The real path: ProductArchitect.compile, image_prompt.prepare_image_prompts, the image capability stage, the real
generated_images.install with the lens-11 check, and a4.plan. Doubled: the provider network only -- the image HTTP
API, the translation model and the vision model.
"""
from __future__ import annotations

import hashlib
import json
import unittest
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from omni_prod import a4
from omni_prod import generated_images as G
from omni_prod import image_match as M
from omni_prod.build_contract import BuildContractStatus
from omni_prod.capability_planner import IMAGE_ITEMS_UNREAD
from omni_prod.capability_repository import MemoryCapabilityRepository
from omni_prod.image_prompt import final_prompt, gateway_translator, prepare_image_prompts
from omni_prod.product_architect import ProductArchitect
from omni_prod.providers.image_provider import MemorySubmissionJournal, build_image_capability_stage
from tests.test_image_subject import Store
from tests.test_m5_media_provider_adapters import ENV, FakePredictionAPI, _fetcher

FX = json.loads((Path(__file__).parent / 'fixtures' / 'site_content_bld_3938e570.json').read_text(encoding='utf-8'))
PROMPT = FX['prompt']
ITEMS = ('נרגילות', 'סיגריות', 'טבק לנרגילה', 'מוצרים נלווים לנרגילות', 'באנגים', 'ניירות גילגול', 'גרינדרים',
         'קופסאות אחסון', 'מצתים')
BUSINESS_LINE = 'הצגת קטגוריות ומוצרים בעסק למוצרי עישון, עם אפשרות להרחיב כל קטגוריה בעמוד משלה'
ASKED = ('ליד כל נושא ממה שאנחנו מוכרים תשים תמונה של הנושא',
         'כאילו שיהיה תפריט הנושאים למכירה עם תמונה של כל נושא .')


def compile_contract(prompt=PROMPT):
    return ProductArchitect().compile(prompt, project_id='prj_per_item', contract_version=1)


def images(contract):
    return [r for r in contract.capability_plan.requirements if r.key == G.IMAGE_CAPABILITY]


def english(text):
    """The translation double: one plain English line per source text (no Hebrew, as image_prompt requires)."""
    return 'A picture ' + hashlib.md5(text.encode('utf-8')).hexdigest()[:10]


class Translator:
    def __init__(self):
        self.calls = []

    def complete(self, **kw):
        self.calls.append(kw['user'])
        return english(kw['user'])


class Vision:
    """The lens-11 vision model: MATCH, except for the subjects in `wrong`."""

    def __init__(self, wrong=()):
        self.wrong, self.calls = set(wrong), []

    def complete_json(self, **kw):
        subject = json.loads(kw['user'])['customer_asked_to_see']
        self.calls.append(subject)
        if subject in self.wrong:
            return {'matches': False, 'shows': 'הרים', 'reason': 'mountains'}
        return {'matches': True, 'shows': subject, 'reason': 'matches'}


def build_images(vision, prompt=PROMPT):
    """The worker's order (prepare_image_prompts -> capability_stage.prepare -> install) on the compiled contract."""
    contract = compile_contract(prompt)
    api, store, translator = FakePredictionAPI(), Store(), Translator()
    stage = build_image_capability_stage(env=ENV, repository=MemoryCapabilityRepository(), artifact_store=store,
                                         journal=MemorySubmissionJournal(), worker_id='w1', urlopen=api,
                                         fetcher=_fetcher(api))
    stage.executor.provider_registry.get('image-predictions').sleep = lambda s: None
    plan = contract.capability_plan
    plan = prepare_image_prompts(plan, translate=gateway_translator(translator), store=store, build_id='bld_items',
                                 project_id='prj_items', only=set(stage.assignments_resolver(plan) or {}))
    evidence = stage.prepare(build_id='bld_items', project_id='prj_items', plan=plan,
                             authorized_maximum_usd=Decimal('1.00'), now=1000.0)
    core = SimpleNamespace(executor=None, repository_transform=None)
    run = SimpleNamespace(plan=plan, api=api, translator=translator, core=core, error=None,
                          sent=[c['body']['input'].get('prompt') for c in api.created])
    try:
        run.prompt = G.install(SimpleNamespace(core=core), prompt=contract.prompt, plan=plan, evidence=evidence,
                               store=store, vision=vision)
    except M.ImageDoesNotMatch as exc:
        run.error = exc
    return run


class TheFixtureIsTheProductionRow(unittest.TestCase):
    def test_the_redacted_prompt_hashes_to_its_recorded_digest(self):
        self.assertEqual(hashlib.sha256(PROMPT.encode('utf-8')).hexdigest(), FX['prompt_sha256'])
        for words in ASKED:
            self.assertIn(words, PROMPT)


class EachNamedItemGetsItsOwnPicture(unittest.TestCase):
    def test_nine_named_items_are_nine_pictures_each_its_own_subject(self):
        contract = compile_contract()
        items = [r for r in images(contract) if r.purpose == a4.ITEM_PURPOSE]
        self.assertEqual(tuple(r.constraints['subject'] for r in items), ITEMS)
        self.assertEqual([r.id for r in items], [f'cap-media-image-generate-item-{n}' for n in range(1, 10)])
        self.assertTrue(all(r.required and r.quantity == 1 for r in items))
        # the field read: the approved brief's "Initial content:" line, the list after its "קטגוריות:" label
        content = next(line for line in PROMPT.split('\n') if line.startswith('Initial content: '))
        self.assertIn('קטגוריות: ' + ', '.join(ITEMS[:-2]) + ', ' + ITEMS[-2] + ' ו' + ITEMS[-1], content)
        # the default hero of the content site stays, made from the brief's business line
        (main,) = [r for r in images(contract) if r.purpose != a4.ITEM_PURPOSE]
        self.assertEqual((main.required, main.constraints['subject']), (False, BUSINESS_LINE))
        self.assertEqual(contract.status, BuildContractStatus.READY)

    def test_each_picture_is_made_and_judged_from_its_own_item_and_placed_next_to_it(self):
        vision = Vision()
        run = build_images(vision)
        self.assertIsNone(run.error)
        subjects = (BUSINESS_LINE,) + ITEMS
        self.assertEqual(sorted(run.translator.calls), sorted(subjects))          # one translation per picture
        self.assertEqual(sorted(run.sent), sorted(final_prompt(english(s), p) for s, p in
                                                  [(BUSINESS_LINE, 'hero/brand visual')]
                                                  + [(i, a4.ITEM_PURPOSE) for i in ITEMS]))
        self.assertEqual(sorted(vision.calls), sorted(subjects))                  # each judged against its own item
        self.assertEqual(sorted(img.alt for img in run.core.generated_images), sorted(subjects))
        slots = a4.plan([], run.core.generated_images)
        self.assertEqual(sorted(s['place'] for s in slots), ['hero'] + ['products'] * 9)
        rules = a4.rules(slots)
        for item in ITEMS:
            self.assertIn(f'It shows "{item}": put it next to that item.', rules)

    def test_a_wrong_picture_of_one_item_is_left_out_and_does_not_stop_the_build(self):
        # the owner, 2026-11-30 (bld_0e1609ea): only the MAIN picture stops a build; the item whose picture did not
        # match is checked, left out of the page, and said so in the evidence (it stopped the build until then)
        run = build_images(Vision(wrong={'מצתים'}))
        self.assertIsNone(run.error)
        kept = [img.alt for img in run.core.generated_images]
        self.assertEqual(sorted(kept), sorted((BUSINESS_LINE,) + tuple(i for i in ITEMS if i != 'מצתים')))
        (left,) = [v for v in run.core.image_match if v.get('left_out')]
        self.assertEqual((left['subject'], left['status'], left['required']), ('מצתים', 'DROPPED', True))


class WhenNoItemsAreNamedOrAsked(unittest.TestCase):
    def test_a_picture_per_item_with_no_list_in_the_brief_is_the_contracts_question(self):
        content = next(line for line in PROMPT.split('\n') if line.startswith('Initial content: '))
        unlisted = content.split('; קטגוריות:')[0]
        contract = compile_contract(PROMPT.replace(content, unlisted))
        self.assertEqual([r for r in images(contract) if r.purpose == a4.ITEM_PURPOSE], [])
        self.assertIn(IMAGE_ITEMS_UNREAD, contract.capability_plan.notes)
        self.assertEqual(contract.status, BuildContractStatus.NEEDS_CLARIFICATION)
        (question,) = [q for q in contract.unresolved_questions if q.id == 'image_items']
        self.assertEqual(question.question, 'לאילו פריטים לשים תמונה? כתבו את רשימת הפריטים, מופרדת בפסיקים.')

    def test_a_list_alone_without_the_customers_ask_makes_no_item_pictures(self):
        prompt = PROMPT
        for words in ASKED:
            prompt = prompt.replace(words + '\n', '')
        contract = compile_contract(prompt)
        self.assertEqual([r for r in images(contract) if r.purpose == a4.ITEM_PURPOSE], [])
        self.assertNotIn(IMAGE_ITEMS_UNREAD, contract.capability_plan.notes)


class TheCustomersOwnPhotos(unittest.TestCase):
    """S3 (release review of 550320c): a picture was generated for each item although the customer uploaded their own
    photos -- the per-item path had no upload check, while a4.pictures and media_pipeline.default_hero have one
    (founder decision #28). The clothes shop of the review: three uploads, "מוצרים: חולצות, מכנסיים ושמלות"."""
    BRIEF = ('--- Approved project brief (binding; fingerprint 0123456789abcdef) ---\n'
             'Sign-in: NONE. Do not add login, sessions, users or roles.\n'
             'Product kind: CONTENT-ONLY website. Visitors only read the page and nothing from visitors is saved; no '
             'accounts, no record-saving forms and no record APIs. Show the content, prices and links exactly as given.\n'
             'Product decisions v1: {"version":1,"persistence":"none","source":"customer"}\n'
             'Main action: הצגת החנות והמוצרים\n'
             'Initial content: בגדי נועה; מוצרים: חולצות, מכנסיים ושמלות\n'
             'Language: Hebrew, right-to-left; dates shown as DD/MM/YYYY.')
    REQUEST = 'אתר לחנות הבגדים שלי "בגדי נועה" עם תמונות של המוצרים.'
    @staticmethod
    def placed(n, place):
        """The brief line requirements_text writes for the customer's photo n placed in `place` (discovery)."""
        return (f'Uploaded image {n} attachment: att_{n:032x}; sha256={n:064x}; src="148ai-asset://upload/{n}"; '
                f'placement: {place}; role product: "בגד {n}". The customer\'s own photo: use it AS IS.')

    def compile(self, *places, typed=''):
        lines = [self.placed(n, p) for n, p in enumerate(places, start=1)]
        return compile_contract(self.REQUEST + typed + '\n' + self.BRIEF + ''.join('\n' + x for x in lines))

    def item_subjects(self, contract):
        return [r.constraints['subject'] for r in images(contract) if r.purpose == a4.ITEM_PURPOSE]

    def test_photos_placed_among_the_products_stand_for_the_items_and_the_contract_says_so(self):
        from omni_prod.capability_planner import IMAGE_ITEMS_UPLOADED
        contract = self.compile('products', 'products', 'gallery')
        self.assertEqual(self.item_subjects(contract), [])
        self.assertIn(IMAGE_ITEMS_UPLOADED, contract.capability_plan.notes)
        self.assertEqual([q.id for q in contract.unresolved_questions if q.id.startswith('image')], [])

    def test_fewer_photos_than_items_cover_the_first_items_and_the_rest_are_generated(self):
        self.assertEqual(self.item_subjects(self.compile('products')), ['מכנסיים', 'שמלות'])

    def test_a_hero_or_story_photo_covers_no_item(self):
        """Review SF1 ($SP/rv-probe/p_s3.py): one hero upload cancelled every item picture."""
        self.assertEqual(self.item_subjects(self.compile('hero')), ['חולצות', 'מכנסיים', 'שמלות'])
        self.assertEqual(self.item_subjects(self.compile('hero', 'story')), ['חולצות', 'מכנסיים', 'שמלות'])

    def test_a_marker_the_customer_typed_is_not_an_upload(self):
        typed = ' (לא כמו 148ai-asset://upload/1 באתר הקודם)'
        self.assertEqual(self.item_subjects(self.compile(typed=typed)), ['חולצות', 'מכנסיים', 'שמלות'])

    def test_without_uploads_each_item_gets_its_picture(self):
        contract = compile_contract(self.REQUEST + '\n' + self.BRIEF)
        self.assertEqual([r.constraints['subject'] for r in images(contract) if r.purpose == a4.ITEM_PURPOSE],
                         ['חולצות', 'מכנסיים', 'שמלות'])

    def test_the_summary_says_which_items_the_photos_stand_for(self):
        """The customer approves it: the summary of gate 1 (supervisor._picture_notes) reads the same split."""
        from omni_prod import discovery as d
        from omni_prod.conversation.supervisor import _picture_notes
        brief = d.start(self.REQUEST)
        brief = d.answer(brief, {'content': 'בגדי נועה; מוצרים: חולצות, מכנסיים ושמלות'})
        brief.assets['images'] = [{'id': 'att_' + '1' * 32, 'sha256': '1' * 64, 'use': 'as_is', 'place': 'products',
                                   'kind': 'product', 'alt': 'חולצה'}]
        self.assertEqual(_picture_notes(brief, 'he')[-2:], ['התמונות שהעליתם (1) יוצגו ליד הפריטים הראשונים: חולצות.',
                                                           'תמונה תיווצר עבור: מכנסיים, שמלות.'])
        brief.assets['images'][0]['place'] = 'hero'
        self.assertEqual(_picture_notes(brief, 'he'), [])


# ---------------------------------------------------------------------------------------------------------------------
# The owner's order 2026-12-13, PR-A of the image-quality plan: a picture's SUBJECT is its content, never its label.
# Production build bld_85c75f5d (restaurant "קמח וחמאה", tests/fixtures/image_subject_bld_85c75f5d.json: the prompt column
# of build_requests, phones and e-mail redacted). Its image requirements, read from build_capability_requirements:
# hero subject "תמונה ראשית" (prompt "An image in cream, olive green, terracotta, and light brown."), eight gallery
# pictures of "גלריה (חלל המסעדה", the only item picture "מה שהבנת" (a mountain), no style at all.
RX = json.loads((Path(__file__).parent / 'fixtures' / 'image_subject_bld_85c75f5d.json').read_text(encoding='utf-8'))
RESTAURANT = RX['prompt']
LABELS = ('תמונה ראשית', 'תמונה ראשית גדולה', 'גלריה', 'גלריה (חלל המסעדה', 'מה שהבנת')
GALLERY = ('חלל המסעדה', 'קפה', 'מאפים')
ONE_DISH = ('שקשוקה קלאסית', 'שתי ביצים ברוטב עגבניות צלויות, פלפל אדום, שום וכמון, בפטרוזיליה, עם לחם הבית וסלט קצוץ')


def by_kind(contract):
    out = {'hero': [], 'gallery': [], 'dish': []}
    for r in images(contract):
        out['dish' if r.purpose == a4.ITEM_PURPOSE else 'gallery' if r.purpose == a4.GALLERY_PURPOSE else 'hero'].append(r)
    return out


class TheRestaurantFixtureIsTheProductionRow(unittest.TestCase):
    def test_the_redacted_prompt_hashes_to_its_recorded_digest(self):
        self.assertEqual(hashlib.sha256(RESTAURANT.encode('utf-8')).hexdigest(), RX['prompt_sha256'])
        self.assertEqual(len(RX['production_prompt_sha256']), 64)         # the production row's own digest, recorded
        import re
        # law 8: the only phone numbers and e-mail address left are the placeholders
        phones = set(re.findall(r'\+?\d[\d\- ]{7,}\d', RESTAURANT))
        self.assertTrue(phones and all('555' in p.replace('-', '') for p in phones), phones)
        self.assertEqual(set(re.findall(r'[\w.]+@[\w.]+', RESTAURANT)), {'hello@example.co.il'})

    def test_the_production_row_is_the_bug_we_fix(self):
        rows = RX['production_image_requirements']
        self.assertEqual((rows['cap-media-image-generate']['subject'], rows['cap-media-image-generate-item-1']['subject'],
                          rows['item_requirements'], rows['style_in_constraints']),
                         ('תמונה ראשית', 'מה שהבנת', 1, False))
        self.assertNotIn('פנימה', rows['cap-media-image-generate']['prompt_en'])


class TheSubjectIsNeverTheLabel(unittest.TestCase):
    """(a) a label is no subject; the gallery's own list is cycled; the Hebrew prefix of "בסגנון" is a style."""

    def test_a_label_is_not_a_subject_and_a_description_is(self):
        for label in LABELS[:3]:
            self.assertTrue(G.is_label(label), label)
        for described in ('כיכרות לחם מחמצת טריות על מדף עץ', 'קפה', 'חלל המסעדה', 'תמונת רקע באתר של אחת המנות'):
            self.assertFalse(G.is_label(described), described)

    def test_the_hero_is_not_drawn_from_its_label(self):
        (hero,) = by_kind(compile_contract(RESTAURANT))['hero']
        # the customer's own later clause wins (third review of 7538fca1, N1): no rule overwrites a clause they wrote
        self.assertEqual(hero.constraints['subject'], 'תמונת רקע באתר של אחת המנות')
        for label in LABELS:
            self.assertNotEqual(hero.constraints['subject'], label)

    def test_a_label_only_request_takes_the_business_and_its_menu_never_the_label(self):
        text = '\n'.join(l for l in RESTAURANT.split('\n') if 'תמונת רקע' not in l and 'תמונה ראשית גדולה' not in l)
        text = text.replace('תמונה ראשית, תמונה לכל מנה, 8 תמונות גלריה (חלל המסעדה, קפה, מאפים).', 'תמונה ראשית.')
        self.assertTrue(G.asked_without_subject(text.split('--- Approved')[0], 'hero/brand visual'))
        (hero,) = by_kind(compile_contract(text))['hero']
        subject = hero.constraints['subject']
        self.assertFalse(G.is_label(subject))
        # the brief names a restaurant, a cafe and a bar: no single category is sure (SF-A), so the menu alone is the business
        self.assertEqual(subject, 'שקשוקה קלאסית, שקשוקה פטה ותרד, ארוחת בוקר ישראלית')
        self.assertNotIn('עמוד ראשי רזה', subject)         # what the business IS (its own words), not the brief's "Main action:"

    def test_without_an_approved_brief_the_product_line_is_the_default_never_the_label(self):
        # the request names the hero and says nothing about it: "hero image" was its own subject (tests/test_m5_economics_reconciliation)
        contract = compile_contract('Build a barbershop booking SaaS for admin, barber and customer users, with a generated hero image.')
        (hero,) = by_kind(contract)['hero']
        self.assertEqual(hero.constraints['subject'], 'barbershop')          # the category the request names, never a free-text clause

    def test_the_gallery_shows_each_listed_subject_in_turn(self):
        gallery = by_kind(compile_contract(RESTAURANT))['gallery']
        self.assertEqual(len(gallery), 8)
        self.assertEqual([r.constraints['subject'] for r in gallery], list(GALLERY) * 2 + list(GALLERY[:2]))
        self.assertEqual(G.gallery_subjects(RESTAURANT), GALLERY)
        self.assertEqual(G.gallery_subjects('אתר עם גלריה של 4 תמונות'), ())            # no list, no cycling
        # a word is never edited: the ו of "וופלים" and "ויטרינת" is part of it
        self.assertEqual(G.gallery_subjects('4 תמונות גלריה (וופלים, ויטרינת עוגות, ופלים)'),
                         ('וופלים', 'ויטרינת עוגות', 'ופלים'))

    def test_the_hebrew_prefix_of_style_is_a_style(self):
        self.assertEqual(G.stated_style(RESTAURANT), ('צילום אוכל אמיתי', 'שמנת, ירוק זית, טרקוטה, חום בהיר'))
        self.assertEqual(G.stated_style('אתר, בסגנון חם וכפרי. צבעים: חום')[0], 'חם וכפרי')
        self.assertEqual(G.stated_style('סגנון: נקי')[0], 'נקי')
        for req in images(compile_contract(RESTAURANT)):
            self.assertEqual(req.constraints['style'], 'צילום אוכל אמיתי', req.id)

    def test_the_prompt_sent_to_the_image_model_says_what_to_draw(self):
        translator = Translator()
        plan = compile_contract(RESTAURANT).capability_plan
        plan = prepare_image_prompts(plan, translate=gateway_translator(translator), store=Store(), build_id='bld_r',
                                     project_id='prj_r')
        sources = translator.calls
        self.assertEqual(len([r for r in plan.requirements if r.key == G.IMAGE_CAPABILITY]), len(sources))
        for text in sources:
            self.assertIn('Style: צילום אוכל אמיתי', text)
            self.assertNotEqual(text.split('. Style')[0], 'תמונה ראשית')
        self.assertIn('קפה. Style: צילום אוכל אמיתי. Colours: שמנת, ירוק זית, טרקוטה, חום בהיר', sources)


class TheMenuIsRead(unittest.TestCase):
    """(b) "a picture per dish" is every dish of the request's menu, however the customer answered the question."""

    def test_leaving_it_to_us_is_a_decline_in_every_wording(self):
        from omni_prod.capability_planner import read_picture_answer
        for words in ('מה שהבנת', 'מה שהבנתם', 'תחליט את/ה', 'תחליטו', 'כמו שאתה רואה', 'כמו שאת/ה רואה', 'מה שאתה חושב'):
            self.assertEqual(read_picture_answer(words, 'image_items'), ('decline', None), words)
        self.assertEqual(read_picture_answer('שקשוקה, חומוס', 'image_items')[0], 'answer')

    def test_every_dish_of_the_menu_is_a_picture_named_by_the_dish_and_drawn_from_its_description(self):
        contract = compile_contract(RESTAURANT)
        dishes = by_kind(contract)['dish']
        self.assertEqual(len(dishes), 32)
        first = dishes[0]
        self.assertEqual((first.constraints['subject'], first.constraints['detail']), ONE_DISH)
        self.assertEqual(dishes[-1].constraints['subject'], 'מיץ תפוזים סחוט')
        self.assertEqual(dishes[-1].constraints['detail'], 'שתייה')                 # a drink with no description: its category
        self.assertNotIn('מה שהבנת', [r.constraints['subject'] for r in dishes])
        self.assertNotIn(IMAGE_ITEMS_UNREAD, contract.capability_plan.notes)
        self.assertEqual(contract.status, BuildContractStatus.READY)

    def test_the_prompt_has_the_name_and_the_description_and_the_alt_has_the_name_only(self):
        translator = Translator()
        plan = compile_contract(RESTAURANT).capability_plan
        plan = prepare_image_prompts(plan, translate=gateway_translator(translator), store=Store(), build_id='bld_r',
                                     project_id='prj_r')
        self.assertIn(f'{ONE_DISH[0]}: {ONE_DISH[1]}. Style: צילום אוכל אמיתי. Colours: שמנת, ירוק זית, טרקוטה, חום בהיר',
                      translator.calls)
        alt = G.alt_text(RESTAURANT, a4.ITEM_PURPOSE, subject=ONE_DISH[0])
        self.assertEqual(alt, ONE_DISH[0])
        rules = a4.rules([{'marker': 'm', 'source': 'generated', 'place': 'products', 'alt': alt, 'index': 1}])
        self.assertIn(f'It shows "{ONE_DISH[0]}": put it next to that item.', rules)       # a4 locates the item by its name

    def test_a_one_item_answer_never_replaces_the_list_the_brief_holds(self):
        from omni_prod.capability_planner import _brief_items
        one = RESTAURANT.replace("Picture items (the customer's answer): מה שהבנת", "Picture items (the customer's answer): חומוס")
        self.assertEqual(len(_brief_items(one)), 32)
        # and with no list anywhere, a one-item answer is still the answer
        plain = 'אתר\n--- Approved project brief (binding; fingerprint 0123456789abcdef) ---\nPicture items (the customer\'s answer): חומוס'
        self.assertEqual(_brief_items(plain), ('חומוס',))

    def test_a_bullet_without_a_price_is_no_dish_and_a_table_and_json_are_read(self):
        from omni_prod.capability_planner import menu_dishes
        names = [n for n, _ in menu_dishes(RESTAURANT)]
        for not_a_dish in ('חייג עכשיו', 'וואטסאפ', 'אירועים וקבוצות', 'גלריה'):
            self.assertNotIn(not_a_dish, names)
        table = 'תפריט:\n| מנה | תיאור | מחיר |\n|---|---|---|\n| חומוס | חומוס עם טחינה | 38 ₪ |\n| פלאפל | חמש כדורים | 30 ₪ |'
        self.assertEqual(menu_dishes(table), (('חומוס', 'חומוס עם טחינה'), ('פלאפל', 'חמש כדורים')))
        js = 'התפריט: [{"name": "מרק", "description": "מרק עדשים", "price": 28}, {"name": "סלט", "price": "30 ₪"}]'
        self.assertEqual(menu_dishes(js), (('מרק', 'מרק עדשים'), ('סלט', '')))

    def test_leaving_the_items_to_us_records_the_list_the_request_writes(self):
        from omni_prod import conversation_rehearsal as Rh
        from omni_prod import discovery as d
        sup = Rh._Supervisor(None)
        sup._contract_asked = lambda pid: 'image_items'
        sup._times_contract_asked = lambda pid, q: 1
        brief = d.start('אתר למסעדה. תפריט עם תמונה לכל מנה:\n• שקשוקה\n• חומוס\n• פלאפל')
        sup._picture_answer('p', brief, 'מה שהבנת')
        self.assertEqual(brief.assets['pictures'], {'image_items': {'answer': 'שקשוקה, חומוס, פלאפל'}})   # not "no list"


class TheJudgeKnowsTheBusiness(unittest.TestCase):
    """(c) the vision question carries the business and the kind of picture; a subject too short to judge is NOT_RUN."""

    class Spy(Vision):
        def complete_json(self, **kw):
            self.asked = getattr(self, 'asked', []) + [json.loads(kw['user'])]
            return super().complete_json(**kw)

    def test_the_question_names_the_business_the_kind_and_the_dish(self):
        spy = self.Spy()
        run = build_images(spy, RESTAURANT)
        self.assertIsNone(run.error)
        asked = {q['customer_asked_to_see']: q for q in spy.asked}
        self.assertEqual(len(spy.asked), 1 + 8 + 32)                       # every picture, once, however many
        for q in spy.asked:
            self.assertFalse(q.get('business'), q)            # the brief names three categories: the judge is told none (SF-A)
        self.assertEqual(asked['תמונת רקע באתר של אחת המנות']['kind'], 'hero')
        one = {q['customer_asked_to_see']: q for q in self.Spy_run('אתר למסעדה. תמונה ראשית: שולחן עץ.')}
        self.assertEqual(one['שולחן עץ']['business'], 'מסעדה')
        self.assertEqual(asked['קפה']['kind'], 'gallery')
        self.assertEqual((asked[ONE_DISH[0]]['kind'], asked[ONE_DISH[0]]['detail']), ('dish', ONE_DISH[1]))
        self.assertEqual([img.alt for img in run.core.generated_images if img.purpose == a4.ITEM_PURPOSE][0], ONE_DISH[0])

    @classmethod
    def Spy_run(cls, prompt):
        spy = cls.Spy()
        build_images(spy, prompt)
        return spy.asked

    def test_the_first_pass_asks_the_same_question(self):
        from omni_prod.image_retry import first_pass
        spy = self.Spy()
        img = SimpleNamespace(requirement_id='r1', sha256='0' * 64, data=b'x')
        context = {'business': 'מסעדה חלבית', 'images': {'r1': {'kind': 'dish', 'detail': 'שתי ביצים'}}}
        first_pass(spy, [img], wanted={'r1'}, subjects={'r1': 'שקשוקה'}, retrier=None, context=context)
        self.assertEqual([(q['customer_asked_to_see'], q['business'], q['kind'], q['detail']) for q in spy.asked],
                         [('שקשוקה', 'מסעדה חלבית', 'dish', 'שתי ביצים')])

    def test_the_judge_is_told_to_refuse_a_generic_request_unrelated_to_the_business(self):
        self.assertIn('does NOT match', M._SYSTEM)
        self.assertIn('business', M._SYSTEM)
        self.assertIn('fabric', M._SYSTEM)

    def test_a_subject_too_short_to_judge_is_not_run_never_a_pass(self):
        img = SimpleNamespace(requirement_id='r1', sha256='0' * 64, data=b'x', alt='', purpose='hero/brand visual')

        class Yes:
            """A vision model that would say yes to anything: a subject nobody can judge must not reach it."""
            asked = 0

            def complete_json(self, **kw):
                Yes.asked += 1
                return {'matches': True, 'shows': 'x', 'reason': 'yes'}

        with self.assertRaises(M.ImageDoesNotMatch) as caught:
            M.verify(Yes(), [img], {'r1': 'א'})
        (row,) = caught.exception.evidence['image_match']
        self.assertEqual(row['status'], 'NOT_RUN')
        keep, verdicts = M.check_secondary(Yes(), [img], {'r1': 'א'})
        self.assertEqual((keep, verdicts[0]['status'], verdicts[0]['why']), ([], 'DROPPED', 'not_checked'))
        self.assertTrue(verdicts[0]['left_out'])                          # loud: the customer is told it was left out
        self.assertEqual(Yes.asked, 0)                                    # and the model was never asked

    def test_a_secondary_picture_that_does_not_match_is_left_out_with_the_evidence(self):
        keep, verdicts = M.check_secondary(Vision(wrong={'קפה'}),
                                           [SimpleNamespace(requirement_id='g2', sha256='1' * 64, data=b'x', alt='קפה',
                                                            purpose=a4.GALLERY_PURPOSE)], {'g2': 'קפה'})
        self.assertEqual(keep, [])
        self.assertEqual((verdicts[0]['status'], verdicts[0]['why'], verdicts[0]['left_out']), ('DROPPED', 'mismatch', True))


PLAIN_BRIEF = TheCustomersOwnPhotos.BRIEF.replace('Initial content: בגדי נועה; מוצרים: חולצות, מכנסיים ושמלות',
                                                  'Initial content: התוכן והתפריט כפי שנמסרו')


class TheReviewOfC9b3d646(unittest.TestCase):
    """The independent review of c9b3d646 (S1 to S7): fewer false dishes, a structural label, whole-answer declines,
    a judgeable subject, words left alone, the English bound."""

    def test_s1_a_priced_line_is_a_dish_only_under_a_menu(self):
        from omni_prod.capability_planner import menu_dishes
        for words, text in {
            'delivery and minimum': 'מאפייה\nמשלוחים:\n- תל אביב — 20 ₪\n- רמת גן — 25 ₪\n- הזמנת מינימום 100 ₪',
            'event packages': 'אירועים:\n- בר מצווה — החל מ-150 ₪ לאיש\n- חתונה — החל מ-250 ₪ לאיש',
            'service price list': 'מספרה\nמחירון:\n- תספורת גברים — 80 ₪\n- צבע שיער — 250 ₪',
            'plan table': 'אתר SaaS\n| מסלול | מה כולל | מחיר |\n|---|---|---|\n| בסיסי | 5 משתמשים | $10 |',
            'free delivery over': 'שעות:\n- משלוח חינם מעל 100 ₪',
        }.items():
            self.assertEqual(menu_dishes(text), (), words)
        extras = ('תפריט:\n- סלט — 40 ₪\n- פסטה — 50 ₪\n  - תוספת חזה עוף — 12 ₪\n- תוספת פטה — 8 ₪\n'
                  'משלוחים:\n- שקשוקה — 30 ₪\n- פיצה — 35 ₪')
        self.assertEqual(menu_dishes(extras), (('סלט', ''), ('פסטה', '')))
        self.assertEqual([n for n, _ in menu_dishes('Menu:\n- Burger 45 NIS\n- Fries 15 NIS')], ['Burger', 'Fries'])
        self.assertEqual([n for n, _ in menu_dishes('תפריט\n- המבורגר 45 שקל\n- צ\'יפס 15 שקלים\n- קולה 9₪')],
                         ['המבורגר', "צ'יפס", 'קולה'])

    def test_s1_the_extra_sections_of_the_production_prompt_add_no_dish_and_no_default(self):
        extra = '\n8.\nמשלוחים\n- תל אביב — 20 ₪\n- הזמנת מינימום 100 ₪\nאירועים\n- חבילת בר מצווה — החל מ-150 ₪ לסועד\n- תוספת פטה — 8 ₪\n'
        more = RESTAURANT.replace('\n9.\nלא לעשות', extra + '9.\nלא לעשות')
        self.assertNotEqual(more, RESTAURANT)
        self.assertEqual(len(by_kind(compile_contract(more))['dish']), 32)
        from omni_prod.capability_planner import business_subject
        nothing = 'אתר למסעדה\nמשלוחים:\n- תל אביב — 20 ₪\n- רמת גן — 25 ₪\n- הזמנת מינימום 100 ₪'
        self.assertEqual(business_subject(nothing), 'מסעדה')                 # no false dish in the default

    def test_s1_the_readers_own_bound_is_said_when_it_cuts(self):
        from unittest import mock
        from omni_prod import capability_planner as C
        with mock.patch.object(C, 'MAX_DISHES', 3), self.assertLogs('omni_prod.capability_planner', 'ERROR') as logged:
            self.assertEqual(len(C.menu_dishes(RESTAURANT)), 3)
        self.assertIn('MENU_DISHES_TRUNCATED read=32 kept=3', logged.output[0])

    def test_s2_a_label_is_structural_not_a_short_list(self):
        for label in ('תמונה ראשית מרשימה', 'התמונה הראשית', 'תמונה ראשית מקצועית ואיכותית', 'תמונה ראשית יפה ומזמינה',
                      '8 תמונות עם הגדלה בלחיצה', 'a beautiful professional hero image'):
            self.assertTrue(G.is_label(label), label)
        for subject in ('כיכרות לחם', 'ויטרינת עוגות', 'וופלים', 'חלל המסעדה'):
            self.assertFalse(G.is_label(subject), subject)

    def test_s2_a_gallery_bullet_about_zoom_is_no_subject(self):
        prompt = RESTAURANT.replace('8 תמונות גלריה (חלל המסעדה, קפה, מאפים)', '8 תמונות גלריה')
        gallery = by_kind(compile_contract(prompt))['gallery']
        self.assertEqual(len(gallery), 8)
        for r in gallery:
            self.assertFalse(G.is_label(r.constraints['subject']))
            self.assertNotIn('הגדלה', r.constraints['subject'])
            self.assertEqual(r.constraints['subject'], 'שקשוקה קלאסית, שקשוקה פטה ותרד, ארוחת בוקר ישראלית')

    def test_s2_the_business_is_never_a_greeting_a_field_label_or_the_main_action(self):
        # BL2 (review of b7410b32): the business is the category the request NAMES, never a clause of free text
        from omni_prod.capability_planner import business_category, business_subject
        for none in ('שלום', 'היי!', 'Hi', 'שלום רב', 'שלום לכם', 'Hello there', 'תודה רבה', 'אהלן אחי',
                     'שם העסק: מספרת רוני', 'בעל העסק: דני', 'Main action: שהלקוחות יזמינו תור בקלות'):
            self.assertIsNone(business_category(none), none)
            self.assertIsNone(business_subject(none), none)
        self.assertEqual(business_category('שלום, אני צריך אתר למסעדה'), 'מסעדה')
        brief = ('\n--- Approved project brief (binding; fingerprint 0123456789abcdef) ---\n'
                 'Main action: שהלקוחות יזמינו תור בקלות')
        self.assertIsNone(business_subject('שלום' + brief))
        self.assertNotIn('יזמינו', str(business_category('אתר למספרה' + brief)))
        # with no named business the judge is told none, and the hero keeps its label as on main
        plan = compile_contract('שלום רב. אתר לבית תה עם תמונה ראשית.').capability_plan
        self.assertEqual(G.judge_context(plan, 'שלום רב. אתר לבית תה עם תמונה ראשית.')['business'], '')
        (hero,) = by_kind(compile_contract('שלום רב. אתר לבית תה עם תמונה ראשית.'))['hero']
        self.assertEqual(hero.constraints['subject'], 'תמונה ראשית')     # no named business: the label, exactly as on main

    def test_s3_a_decline_is_the_whole_answer(self):
        from omni_prod.capability_planner import read_picture_answer
        for answer in ('מה שהבנת', 'מה שהבנתם.', 'כן, מה שהבנת', 'תחליט את/ה', 'כמו שאתה רואה', 'כמו שאת/ה רואה בבקשה'):
            self.assertEqual(read_picture_answer(answer, 'image_items'), ('decline', None), answer)
        for answer in ('מה שהבנתי מהתפריט: שקשוקה, חומוס', 'שקשוקה, חומוס, מה שאתה חושב שמתאים', 'הבנתי'):
            self.assertEqual(read_picture_answer(answer, 'image_items')[0], 'answer', answer)

    def test_s4_the_subject_and_the_description_are_judged_together(self):
        self.assertTrue(M.judgeable('תה', 'תה צמחים'))
        self.assertFalse(M.judgeable('א', ''))
        self.assertTrue(M.judgeable('ת', 'תה צמחים'))                 # one letter plus its description is a subject (counted together)
        self.assertTrue(M.judgeable('תה', ''))                       # two letters are a word (SF-D): תה, ים, דג, עץ, גן
        spy = TheJudgeKnowsTheBusiness.Spy()
        img = SimpleNamespace(requirement_id='r1', data=b'x')
        M._ask(spy, img, 'תה', {'detail': 'תה צמחים'})
        self.assertEqual(spy.asked[0]['detail'], 'תה צמחים')
        small = 'התפריט: [{"name": "ת", "price": 10}, {"name": "שקשוקה", "price": 30}, {"name": "חומוס", "price": 20}]\nתמונה לכל מנה'
        subjects = [r.constraints['subject'] for r in by_kind(compile_contract(small + '\n' + PLAIN_BRIEF))['dish']]
        self.assertEqual(subjects, ['שקשוקה', 'חומוס'])                   # left out before anything is paid, and logged

    def test_s6_the_badge_table_reads_only_the_labelled_lists(self):
        from omni_prod import badge_icons
        self.assertEqual(badge_icons.brief_items(RESTAURANT), ())

    def test_s6_a_logos_own_request_is_its_label_and_still_a_subject(self):
        self.assertFalse(G.is_label('לוגו', 'icon'))
        self.assertEqual(G.describe('אתר עם לוגו', 'product icon'), 'לוגו')
        self.assertTrue(G.is_label('תמונה ראשית'))

    def test_s6_a_json_object_without_a_price_is_no_dish(self):
        from omni_prod.capability_planner import menu_dishes
        self.assertEqual(menu_dishes('התפריט: [{"name": "מרק"}, {"name": "סלט", "description": "ירקות"}]'), ())
        self.assertEqual(menu_dishes('משלוחים: [{"name": "חיפה", "price": 30}]'), ())

    def test_s6_a_long_description_is_cut_at_a_word(self):
        from omni_prod.capability_planner import MAX_DETAIL_CHARS
        long = ' '.join(['חמאה'] * 60)
        prompt = f'תפריט:\n- מנה ארוכה — {long} — 40 ₪\n- שקשוקה — ביצים — 30 ₪\nתמונה לכל מנה'
        (first, _) = by_kind(compile_contract(prompt + '\n' + PLAIN_BRIEF))['dish']
        detail = first.constraints['detail']
        self.assertLessEqual(len(detail), MAX_DETAIL_CHARS)
        self.assertTrue(long.startswith(detail) and not long[len(detail):].startswith('מה'), detail[-12:])

    def test_s7_a_dish_whose_prompt_cannot_be_made_is_left_out_and_the_build_goes_on(self):
        from omni_prod.image_prompt import ImagePromptError, source_text
        plan = compile_contract(RESTAURANT).capability_plan
        calls = []

        def translate(text):                       # every dish comes back far over the bound; the others are short
            calls.append(text)
            head = text.split('. Style')[0]
            return 'A ' + 'very ' * 100 + 'long dish' if ':' in head and not head.startswith('מסעדה') else english(text)

        out = prepare_image_prompts(plan, translate=translate, store=Store(), build_id='bld_r', project_id='prj_r')
        left = [n for n in out.notes if n.startswith(G.LEFT_OUT_NOTE)]
        self.assertEqual(len(left), 32)
        kept = [r for r in out.requirements if r.key == G.IMAGE_CAPABILITY]
        self.assertEqual(len(kept), 1 + 8)                                  # the hero and the gallery stay, with prompts
        self.assertTrue(all(r.constraints.get('prompt') for r in kept))
        # the main picture is never left out: its failure still stops the build
        hero_plan = compile_contract('אתר למסעדה. תמונה ראשית של שולחן עץ').capability_plan
        with self.assertRaises(ImagePromptError):
            prepare_image_prompts(hero_plan, translate=lambda t: 'x' * 500, store=Store(), build_id='b', project_id='p')
        long = {'subject': 'מנה', 'detail': 'חמאה ' * 80}
        self.assertLessEqual(len(source_text(long)), 130)

    def test_nit_a_priced_menu_goes_through_the_conversation_without_a_question(self):
        import os
        from unittest import mock
        from tests.test_picture_questions_answered import Conversation, compile_brief, item_subjects
        request = ('תבנה לי אתר למסעדה שלי "השף הקטן". תפריט עם תמונה לכל מנה:\n• שקשוקה 52 ₪\n• חומוס 38 ₪\n• פלאפל 30 ₪\n'
                   'אתר תוכן בלבד, לא שומרים כלום. טלפון 03-5551234')
        with mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': '1'}):
            c = Conversation(request, ['כל המנות'])
        self.assertEqual(c.picture_asks, 0, c.replies)                    # the planner reads the menu: nothing to ask
        self.assertEqual(item_subjects(compile_brief(c.brief)), ['שקשוקה', 'חומוס', 'פלאפל'])


class TheSecondReview(unittest.TestCase):
    """The independent review of b7410b32: the business comes from the structure the brief already has, an unjudgeable
    picture is left out BEFORE it is paid for and said, the menu reader fails toward fewer dishes, and a customer's picture
    subject must say something about the business."""

    @staticmethod
    def kinds(plan, purpose):
        return [r for r in plan.requirements if r.key == G.IMAGE_CAPABILITY and r.purpose == purpose]

    # ---- BL3: nothing unjudgeable is paid for
    def test_bl3_an_unjudgeable_hero_is_left_out_before_it_is_paid_for_and_said(self):
        vision = Vision()
        with self.assertLogs('omni_prod.capability_planner', 'ERROR') as logs:
            run = build_images(vision, 'אתר לבית תה. תמונה ראשית: א')
        self.assertTrue(any('IMAGE_LEFT_OUT_UNJUDGEABLE' in line for line in logs.output), logs.output)
        self.assertEqual((len(run.sent), vision.calls, run.error), (0, [], None))     # paid nothing, asked nothing, no error
        (row,) = G.rate_limited_rows(run.plan, None)
        self.assertEqual((row['left_out'], row['subject'], row['why'], row['picture']), (True, 'א', 'unjudgeable', 'hero'))

    def test_sf_d_a_two_letter_hebrew_word_is_judged_once_and_paid_once(self):
        # the tea shop's hero "תה" (third review of 7538fca1): two letters are a word, so it is made, judged and kept
        vision = Vision()
        run = build_images(vision, 'אתר לבית תה. תמונה ראשית: תה')
        self.assertEqual((len(run.sent), vision.calls, run.error), (1, ['תה'], None))
        self.assertEqual(G.rate_limited_rows(run.plan, None), [])

    def test_bl3_an_unjudgeable_gallery_slot_is_left_out_and_the_others_are_made(self):
        vision = Vision()
        run = build_images(vision, 'אתר לבית תה. 2 תמונות גלריה: א')
        gallery = self.kinds(run.plan, a4.GALLERY_PURPOSE)
        self.assertEqual(gallery, [])
        self.assertNotIn('א', vision.calls)
        self.assertEqual(len([r for r in G.rate_limited_rows(run.plan, None) if r['subject'] == 'א']), 2)
        self.assertIsNone(run.error)

    # ---- SF3: left out is said, and logged as an error
    def test_sf3_a_dish_left_out_is_a_row_and_an_error_in_the_log(self):
        small = 'התפריט: [{"name": "ת", "price": 10}, {"name": "שקשוקה", "price": 30}, {"name": "חומוס", "price": 20}]\nתמונה לכל מנה'
        with self.assertLogs('omni_prod.capability_planner', 'ERROR') as logs:
            contract = compile_contract(small + '\n' + PLAIN_BRIEF)
        self.assertTrue(any('IMAGE_ITEM_LEFT_OUT_UNJUDGEABLE' in line for line in logs.output), logs.output)
        rows = G.left_out_rows(contract.capability_plan)
        self.assertEqual([(r['picture'], r['subject'], r['why'], r['left_out']) for r in rows],
                         [('dish', 'ת', 'unjudgeable', True)])

    def test_sf3_a_dish_whose_prompt_cannot_be_made_is_a_row_and_an_error_in_the_log(self):
        plan = compile_contract(RESTAURANT).capability_plan
        with self.assertLogs('omni_prod.image_prompt', 'ERROR') as logs:
            out = prepare_image_prompts(plan, translate=lambda t: 'x' * 500 if 'שקשוקה קלאסית' in t else english(t),
                                        store=Store(), build_id='bld_r', project_id='prj_r',
                                        only={r.id for r in plan.requirements if r.purpose == a4.ITEM_PURPOSE})
        self.assertTrue(any('IMAGE_PROMPT_DROPPED' in line for line in logs.output), logs.output)
        (row,) = G.left_out_rows(out)
        self.assertEqual((row['subject'], row['why'], row['picture']), ('שקשוקה קלאסית', 'prompt', 'dish'))

    # ---- the owner's hard cap
    def test_the_cap_of_fifty_pictures_trims_the_dishes_and_says_which(self):
        from omni_prod.capability_planner import MAX_IMAGES_PER_BUILD
        letters = 'אבגדהוזחטיכלמנסעפצקרשת'
        names = [f'מנת {a}{b}' for a in letters for b in letters[:4]][:60]
        menu = 'התפריט: ' + json.dumps([{'name': n, 'price': 10} for n in names], ensure_ascii=False) + '\nתמונה לכל מנה'
        with self.assertLogs('omni_prod.capability_planner', 'ERROR') as logs:
            contract = compile_contract(menu + '\n' + PLAIN_BRIEF)
        self.assertTrue(any('IMAGE_ITEMS_OVER_CAP' in line for line in logs.output), logs.output)
        self.assertEqual(MAX_IMAGES_PER_BUILD, 50)
        self.assertLessEqual(len(images(contract)), MAX_IMAGES_PER_BUILD)
        rows = [r for r in G.left_out_rows(contract.capability_plan) if r['why'] == 'over-cap']
        self.assertEqual(len(rows) + len(by_kind(contract)['dish']), 60)
        self.assertEqual([r['subject'] for r in rows], names[-len(rows):])

    # ---- SF1: the menu reader fails toward fewer dishes
    def test_sf1_a_table_row_goes_through_the_same_filters_as_a_bullet(self):
        from omni_prod.capability_planner import menu_dishes
        text = 'תפריט:\n| משלוח | 20 ₪ |\n| פיצה | רוטב | 40 ₪ |\n| פסטה | שמנת | 50 ₪ |'
        self.assertEqual([n for n, _ in menu_dishes(text)], ['פיצה', 'פסטה'])
        self.assertEqual(menu_dishes('מחירון\n| משלוח | 20 ₪ |\n| פיצה | 40 ₪ |'), ())

    def test_sf1_any_heading_ends_the_section_whatever_its_length(self):
        from omni_prod.capability_planner import menu_dishes
        text = ('תפריט:\n- סלט — 40 ₪\n- פסטה — 50 ₪\n'
                'אנחנו עושים משלוחים לכל אזור המרכז בתעריף הבא:\n- תל אביב — 20 ₪\n- רמת גן — 25 ₪')
        self.assertEqual([n for n, _ in menu_dishes(text)], ['סלט', 'פסטה'])
        text = 'תפריט:\n- סלט — 40 ₪\n- פסטה — 50 ₪\n6.\n- קפה — 10 ₪\n- תה צמחים — 8 ₪'
        self.assertEqual([n for n, _ in menu_dishes(text)], ['סלט', 'פסטה'])          # a numbered marker ends the menu
        text = 'תפריט\n- סלט — 40 ₪\n- פסטה — 50 ₪\n  - עם גבינה — 12 ₪\n  - עם אבוקדו — 8 ₪'
        self.assertEqual([n for n, _ in menu_dishes(text)], ['סלט', 'פסטה'])          # a sub-bullet is a variation, never a dish
        text = 'תפריט:\n- סלט — 40 ₪\n- פסטה — 50 ₪\nאנחנו מגישים גם לקבוצות גדולות במחירים מיוחדים כמפורט:\n- קבוצה קטנה — 20 ₪\n- קבוצה גדולה — 15 ₪'
        self.assertEqual([n for n, _ in menu_dishes(text)], ['סלט', 'פסטה'])          # a long line with no menu word ends the menu

    def test_sf1_a_menu_is_the_list_of_its_own_heading_and_names_stop_at_the_price(self):
        from omni_prod.capability_planner import menu_dishes
        for words, text in {
            'a package': 'תפריט:\n- חבילה זוגית — 200 ₪\n- חבילה משפחתית — 300 ₪',
            'a services menu': 'תפריט שירותים\n- תספורת — 80 ₪\n- צבע — 200 ₪',
            'parking under opening hours': 'שעות פתיחה\n- חניה — 10 ₪\n- כניסה — 5 ₪',
            'plans under products': 'מוצרים\n- מסלול בסיסי — 99 ₪\n- מסלול פרו — 199 ₪',
            'one priced line': 'תפריט\n- חניה — 10 ₪',
        }.items():
            self.assertEqual(menu_dishes(text), (), words)
        self.assertEqual([n for n, _ in menu_dishes('תפריט\n- 3 טאקו ב-45 ₪\n- בוריטו 50 ₪')], ['3 טאקו', 'בוריטו'])

    # ---- N1: the customer's own words win (third review of 7538fca1)
    def test_n1_a_clause_the_customer_wrote_is_never_replaced_by_the_business(self):
        for text, subject in (('Coffee shop website. Hero image: croissants', 'croissants'),
                              ('אתר לבית קפה. תמונה ראשית: קרואסון', 'קרואסון'),
                              ('אתר למספרה. תמונה ראשית: מספריים', 'מספריים'),
                              ('אתר למאפייה. תמונה ראשית: סוסים', 'סוסים'),
                              ('אתר למסעדה. תמונה ראשית: שקיעה', 'שקיעה'),
                              ('Bakery website. Hero image: sunset', 'sunset')):
            (hero,) = by_kind(compile_contract(text))['hero']
            self.assertEqual(hero.constraints['subject'], subject, text)
        (hero,) = by_kind(compile_contract('אתר למסעדה. תמונה ראשית בגודל מלא.'))['hero']
        self.assertEqual(hero.constraints['subject'], 'תמונה ראשית בגודל מלא')

    # ---- SF-A: a business only when the request is sure of it
    def test_sfa_one_catalogue_category_not_denied_is_the_business_else_none(self):
        from omni_prod.capability_planner import business_category
        self.assertIsNone(business_category('Website for my law firm; our office is above a bakery. Hero image.'))
        self.assertIsNone(business_category('קורס בישול, לא מסעדה'))
        self.assertIsNone(business_category('Website for a restaurant, not a bakery'))
        self.assertIsNone(business_category('אתר למסעדה ובית קפה'))              # two categories: not sure which
        self.assertEqual(business_category('אתר למסעדה'), 'מסעדה')
        self.assertEqual(business_category('Bakery website. Hero image: sunset'), 'bakery')

    # ---- SF-B: the cap of fifty covers every kind of picture
    def test_sfb_a_gallery_of_seventy_is_trimmed_to_the_cap_and_each_slot_is_said(self):
        from omni_prod.capability_planner import MAX_IMAGES_PER_BUILD
        with self.assertLogs('omni_prod.capability_planner', 'ERROR') as logs:
            contract = compile_contract('אתר לגלריית אמנות עם תמונה ראשית ו-70 תמונות גלריה')
        self.assertTrue(any('IMAGE_GALLERY_OVER_CAP' in line for line in logs.output), logs.output)
        planned = images(contract)
        self.assertLessEqual(len(planned), MAX_IMAGES_PER_BUILD)
        rows = [r for r in G.left_out_rows(contract.capability_plan) if r['why'] == 'over-cap']
        self.assertEqual(len(planned) + len(rows), 71)
        self.assertTrue(rows and all(r['picture'] == 'gallery' and r['left_out'] for r in rows))
        self.assertEqual(len(by_kind(contract)['hero']), 1)                          # the hero is never trimmed
        self.assertLessEqual(len(images(compile_contract('אתר לגלריית אמנות עם 70 תמונות גלריה'))), MAX_IMAGES_PER_BUILD)

    # ---- SF4: the label guards of every source
    def test_sf4_a_label_from_any_source_is_never_the_subject(self):
        from omni_prod.capability_planner import CapabilityPlanner, IMAGE_KEY, PICTURE_SUBJECT_ANSWER
        pick = CapabilityPlanner._image_subject
        brief = '\n--- Approved project brief (binding; fingerprint 0123456789abcdef) ---\n'
        hero = 'hero/brand visual'
        quoted = [{'key': IMAGE_KEY, 'decision': 'required', 'evidence': 'תמונה ראשית'}]
        self.assertEqual(pick(hero, 'אתר למסעדה\nתמונה ראשית', quoted, default_hero=False, full_prompt=None), 'מסעדה')
        said = 'אתר למסעדה\nתמונה ראשית' + brief + PICTURE_SUBJECT_ANSWER + 'תמונה ראשית גדולה'
        self.assertEqual(pick(hero, 'אתר למסעדה\nתמונה ראשית', (), default_hero=False, full_prompt=said), 'מסעדה')
        line = 'אתר' + brief + 'Main action: תמונה ראשית'
        self.assertIsNone(pick(hero, 'אתר', (), default_hero=True, full_prompt=line))
        self.assertEqual(G.gallery_subjects('4 תמונות גלריה (תמונה ראשית, קפה, מאפים)'), ('קפה', 'מאפים'))

    # ---- the nits: a reply that starts by handing the choice back, with no list after it, is a hand-back
    def test_nit_a_hand_back_with_words_after_it_is_never_one_item(self):
        from omni_prod.capability_planner import read_picture_answer
        for said in ('מה שהבנת מהתפריט', 'מה שהבנת 🙂', 'מה שבתפריט', 'כמו שכתבתי', 'הכל', 'מה שאתה חושב שמתאים'):
            self.assertEqual(read_picture_answer(said, 'image_items'), ('decline', None), said)
        self.assertEqual(read_picture_answer('הכל חוץ מהשתייה', 'image_items')[0], 'answer')        # an exclusion is an answer
        for said in ('מה שהבנתי מהתפריט: שקשוקה, חומוס', 'שקשוקה וחומוס, כמו שאתה רואה בתפריט', 'שקשוקה, חומוס, מה שאתה חושב שמתאים'):
            self.assertEqual(read_picture_answer(said, 'image_items')[0], 'answer', said)


if __name__ == '__main__':
    unittest.main()
