"""The website crew's design brief (PR 2 of the crew plan, the owner's order of 2026-12-11: "לא רוצה אתרים גנריים"):
the flag OMNI_SITE_CREW, the brief's validation and the contract it compiles to (omni_prod/site_content/design_brief.py).

The real fact sheet of the owner's law-firm brief (bld_b0eb47a5, a production row read read-only), the real offered
sections, the real section library, the real font library and the real G-APPLE contract builder. No model is called here
(tests/test_site_crew_route.py runs the art director through the real routed gateway).

  the flag       off | owner; an unknown value raises, never reads as off; 'owner' is the owner's account alone
  validate       an idea with no verbatim quote from the customer is refused; so are stock phrasing, a fact, a palette
                 below the contract's contrast minima, a colour the customer stated and the brief changed, a font that is
                 not on the allowed list or cannot be loaded as asked, a section the platform does not offer, a missing
                 required section, a customer's own order not kept, and every unknown switch
  compile        the contract carries exactly the brief's colours and fonts and says where it came from; a brief the
                 contract would have to move a colour for is refused loudly
"""
import copy
import os
import unittest
from unittest import mock

from omni_prod import site_content as SC
from omni_prod.g_apple import contract as C
from omni_prod.site_content import design_brief as DB
from omni_prod.site_content import facts as Fx
from omni_prod.site_content import schema as K
from tests.test_site_content_engine import PROMPT

OWNER_ID = 'usr_GCWlMxENgr9vpwph'
NO_OUTLINE = PROMPT.replace('מבנה הדף:', 'מה חשוב לי:')

SHEET = Fx.fact_sheet(PROMPT)
OFFERED_OUTLINE = {'hero': 'required', 'services': 'required', 'about': 'required', 'process': 'required',
                   'faq': 'required', 'contact': 'required'}
ORDER = ['hero', 'services', 'about', 'process', 'faq', 'contact']
QUOTE = 'בלי תמונות מלאי של פטישים'


def good_brief(**changes) -> dict:
    """A designer's brief for the owner's law firm: an idea from the customer's own words, a palette and two fonts."""
    brief = {
        'schema': DB.SCHEMA,
        'idea': 'משרד שמדבר בלי פטישים: דף מנייר חם ומדויק, שבו כל סעיף נפתח בעובדה ולא בסמל',
        'quote': QUOTE,
        'direction': 'formal',
        'palette': {'primary': '#1e3a5f', 'accent': '#8a5a2b', 'background': '#f7f3ea', 'ink': '#14202e'},
        'fonts': {'display': 'Frank Ruhl Libre', 'body': 'Assistant'},
        'sections': [{'key': k, 'goal': f'מה שהקורא צריך לדעת בסעיף {k}, בלי קישוט'} for k in ORDER],
        'layout': {'hero': 'banner', 'services': 'list', 'process': 'timeline', 'faq': 'stacked',
                   'testimonials': 'feature'},
        'hero_art': 'columns',
        'placement': 'split',
        'signature': 'פס דק של נייר מכתבים בראש כל סעיף, כמו כותרת של מכתב משרדי',
        'voice': 'ישיר ומדויק, בגוף ראשון רבים; משפטים קצרים שנפתחים בפועל, בלי סמלי כוח',
        'not': ['לא אתר עם פטישים ומאזניים', 'לא פתיח ממורכז עם גרדיאנט'],
    }
    brief.update(changes)
    return brief


def check(brief, *, offered=None, fixed=None, locked=None, sheet=SHEET):
    return DB.validate(brief, sheet=sheet, offered=offered or OFFERED_OUTLINE, script='hebrew', fixed_order=fixed,
                       locked=locked)


def codes(brief, **kw) -> set:
    return {p['code'] for p in check(brief, **kw)}


class TheFlag(unittest.TestCase):
    def test_it_is_off_by_default(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('OMNI_SITE_CREW', None)
            self.assertEqual(SC.crew_mode(), 'off')
            self.assertFalse(SC.crew_on(OWNER_ID))

    def test_an_unknown_value_raises_and_is_never_read_as_off(self):
        for value in ('all', 'on', 'true', '1', 'accounts', 'Owner2', ''):
            if value == '':
                continue             # an empty value is the default: off
            with mock.patch.dict(os.environ, {'OMNI_SITE_CREW': value}):
                with self.assertRaises(ValueError, msg=value):
                    SC.crew_mode()
                with self.assertRaises(ValueError, msg=value):
                    SC.crew_on(OWNER_ID)

    def test_owner_is_the_owners_account_alone(self):
        with mock.patch.dict(os.environ, {'OMNI_SITE_CREW': 'owner', 'OMNI_FOUNDER_ACCOUNT_IDS': f'{OWNER_ID},usr_partner'}):
            self.assertTrue(SC.crew_on(OWNER_ID))
            for other in ('usr_partner', 'usr_owner_test', None, '', 'usr_GCWlMxENgr9vpwph '):
                self.assertFalse(SC.crew_on(other), other)

    def test_a_bad_value_raises_whatever_the_account(self):
        with mock.patch.dict(os.environ, {'OMNI_SITE_CREW': 'everyone'}):
            with self.assertRaises(ValueError):
                SC.crew_on('usr_someone_else')


class TheIdeaRestsOnTheCustomersWords(unittest.TestCase):
    def test_the_good_brief_is_valid(self):
        self.assertEqual(check(good_brief()), [])

    def test_an_idea_with_no_quote_is_refused(self):
        for quote in ('', '   ', 'משהו שהלקוח לא כתב אף פעם', 'עיצוב נקי ומודרני לעסק'):
            with self.subTest(quote=quote):
                self.assertIn('IDEA_NO_QUOTE' if quote.strip() else 'SCHEMA_SHAPE', codes(good_brief(quote=quote)))

    def test_a_quote_must_be_verbatim_and_at_least_two_words(self):
        self.assertIn('IDEA_NO_QUOTE', codes(good_brief(quote='פטישים')))                    # one word
        self.assertIn('IDEA_NO_QUOTE', codes(good_brief(quote='בלי פטישים מלאי תמונות')))    # the words, not the sentence
        self.assertEqual(check(good_brief(quote='  בלי   תמונות מלאי  ')), [])             # spacing is not a difference

    def test_a_quote_cannot_carry_a_blanked_fact(self):
        self.assertIn('IDEA_NO_QUOTE', codes(good_brief(quote='טלפון: «טלפון»')))

    def test_the_idea_must_rest_on_its_quote(self):
        self.assertIn('IDEA_IGNORES_QUOTE', codes(good_brief(idea='אתר עם הרבה כחול ושמיים פתוחים ורוח של בוקר')))

    def test_stock_phrasing_is_refused_in_every_free_text(self):
        for field, text in (('idea', 'עיצוב נקי ומודרני בלי תמונות מלאי של פטישים, לעסק שלכם'),
                            ('signature', 'שירות מקצועי ואישי בכל פנייה אלינו'),
                            ('voice', 'טון של איכות ללא פשרות ופתרונות מתקדמים בכל משפט')):
            with self.subTest(field=field):
                self.assertIn('STOCK_PHRASE', codes(good_brief(**{field: text})))

    def test_a_fact_the_platform_fills_is_refused(self):
        self.assertIn('FACT_IN_BRIEF', codes(good_brief(voice='ישיר ומדויק; מסיימים כל מכתב בטלפון 03-5551234 בלי הקדמות')))
        self.assertIn('FACT_IN_BRIEF', codes(good_brief(signature='כתובת דרך מנחם בגין 132 בראש כל סעיף של הדף')))

    def test_the_text_is_hebrew(self):
        self.assertIn('NOT_HEBREW', codes(good_brief(voice='Direct and precise, short sentences that open with a verb')))

    def test_a_brief_with_a_missing_or_unknown_key_is_refused(self):
        brief = good_brief()
        del brief['voice']
        self.assertIn('SCHEMA_SHAPE', codes(brief))
        self.assertIn('SCHEMA_SHAPE', codes(good_brief(extra='x')))
        self.assertIn('SCHEMA_VERSION', codes(good_brief(schema='148ai.design_brief/2')))
        self.assertEqual({p['code'] for p in check([1, 2])}, {'SCHEMA_SHAPE'})


class ThePalette(unittest.TestCase):
    def palette(self, **changes):
        return good_brief(palette={**good_brief()['palette'], **changes})

    def test_every_pair_is_held_to_the_contracts_minimum(self):
        cases = {'ink': ('ink', '#7a7a7a'), 'primary': ('primary', '#9fb4d0'), 'accent': ('accent', '#f1e6c8')}
        for name, (role, colour) in cases.items():
            with self.subTest(role=name):
                problems = [p for p in check(self.palette(**{role: colour})) if p['code'] == 'CONTRAST']
                self.assertEqual([p['path'] for p in problems][:1], [f'palette.{role}'], problems)

    def test_a_primary_the_button_text_cannot_sit_on_is_refused(self):
        # mid grey: white on it and black on it both stay under 4.5:1
        self.assertIn('CONTRAST', codes(self.palette(primary='#777777', background='#ffffff')))

    def test_the_contract_never_moves_a_valid_palette(self):
        contract, source = DB.compile_contract(good_brief(), PROMPT)
        t = contract['tokens']
        self.assertEqual((t['--color-primary'], t['--color-bg'], t['--color-text']), ('#1e3a5f', '#f7f3ea', '#14202e'))
        self.assertNotIn('adjusted', contract)
        self.assertEqual(source, 'art_director')

    def test_a_colour_the_customer_stated_stays(self):
        locked = {'primary': '#1e3a5f'}
        self.assertEqual(check(good_brief(), locked=locked), [])
        problems = check(self.palette(primary='#0b3d2e'), locked=locked)
        self.assertEqual([p['code'] for p in problems if p['path'] == 'palette.primary'], ['CUSTOMER_COLOUR_CHANGED'])

    def test_a_colour_that_is_not_a_hex_is_refused(self):
        self.assertIn('SCHEMA_SHAPE', codes(self.palette(primary='navy')))
        self.assertIn('SCHEMA_SHAPE', codes(good_brief(palette={'primary': '#1e3a5f'})))


class TheFonts(unittest.TestCase):
    def fonts(self, display, body):
        return good_brief(fonts={'display': display, 'body': body})

    def test_a_family_off_the_allowed_list_is_refused(self):
        self.assertIn('FONT_NOT_ALLOWED', codes(self.fonts('Comic Sans MS', 'Assistant')))
        self.assertIn('FONT_NOT_ALLOWED', codes(self.fonts('Frank Ruhl Libre', 'Papyrus')))

    def test_a_display_face_is_never_body_text(self):
        self.assertIn('FONT_NOT_ALLOWED', codes(self.fonts('Frank Ruhl Libre', 'Karantina')))

    def test_a_family_the_page_cannot_load_as_asked_is_refused(self):
        # served in 400 only and not on directions.json's single-weight list: the page asks for 400 and 700
        self.assertIn('FONT_NOT_ALLOWED', codes(self.fonts('Bellefair', 'Assistant')))
        # the one family the library does load in 400 only
        self.assertEqual(check(self.fonts('Secular One', 'Heebo')), [])

    def test_two_different_families(self):
        self.assertIn('FONT_SAME', codes(self.fonts('Heebo', 'Heebo')))

    def test_every_family_offered_to_the_director_passes(self):
        offered = DB.allowed_fonts('hebrew')
        self.assertGreater(len(offered['display']), 8)
        for display in offered['display']:
            body = next(b for b in offered['body'] if b != display)
            with self.subTest(display=display, body=body):
                self.assertEqual([p for p in check(self.fonts(display, body)) if p['path'].startswith('fonts')], [])

    def test_the_stack_has_the_fallback_of_its_category(self):
        contract, _ = DB.compile_contract(good_brief(), PROMPT)
        t = contract['tokens']
        self.assertEqual((t['--font-display'], t['--font-family']),
                         ("'Frank Ruhl Libre', serif", "'Assistant', system-ui, sans-serif"))
        self.assertNotIn('fonts', contract)       # no library pair is locked: the page's own check_stack reads the names


class TheSections(unittest.TestCase):
    def sections(self, *keys):
        return good_brief(sections=[{'key': k, 'goal': f'מה שהקורא צריך לדעת בסעיף {k}, בלי קישוט'} for k in keys])

    def test_a_section_the_platform_does_not_offer_is_refused(self):
        self.assertIn('SECTION_NOT_OFFERED', codes(self.sections(*ORDER, 'team')))
        self.assertIn('SECTION_NOT_OFFERED', codes(self.sections(*ORDER, 'testimonials')))

    def test_every_required_section_must_be_there(self):
        self.assertIn('SECTION_MISSING', codes(self.sections('hero', 'services', 'about', 'process', 'faq')))

    def test_the_hero_opens_and_a_section_is_not_repeated(self):
        self.assertIn('SECTION_ORDER', codes(self.sections('services', 'hero', 'about', 'process', 'faq', 'contact')))
        self.assertIn('SECTION_REPEATED', codes(self.sections(*ORDER, 'faq')))

    def test_the_customers_own_order_is_kept(self):
        self.assertEqual(check(good_brief(), fixed=ORDER), [])
        self.assertIn('SECTION_ORDER', codes(self.sections('hero', 'about', 'services', 'process', 'faq', 'contact'), fixed=ORDER))
        self.assertEqual(check(self.sections('hero', 'about', 'services', 'process', 'faq', 'contact')), [])    # free without an outline

    def test_an_optional_section_may_be_left_out_or_taken(self):
        offered = {**OFFERED_OUTLINE, 'stats': 'optional'}
        self.assertEqual(check(good_brief(), offered=offered), [])
        self.assertEqual(check(self.sections('hero', 'stats', 'services', 'about', 'process', 'faq', 'contact'), offered=offered), [])

    def test_a_goal_is_a_sentence_not_a_label(self):
        brief = good_brief()
        brief['sections'][1]['goal'] = 'x'
        self.assertIn('SCHEMA_SHAPE', codes(brief))


class TheSwitchesTheRendererAccepts(unittest.TestCase):
    def test_every_unknown_switch_is_refused(self):
        self.assertIn('DIRECTION_UNKNOWN', codes(good_brief(direction='brutalist')))
        self.assertIn('ART_UNKNOWN', codes(good_brief(hero_art='sunburst')))
        self.assertIn('PLACEMENT_UNKNOWN', codes(good_brief(placement='masonry')))
        self.assertIn('LAYOUT_UNKNOWN', codes(good_brief(layout={**good_brief()['layout'], 'faq': 'tabs'})))
        self.assertIn('SCHEMA_SHAPE', codes(good_brief(layout={'hero': 'banner'})))

    def test_none_is_a_hero_drawing(self):
        self.assertEqual(check(good_brief(hero_art='none')), [])

    def test_the_elegant_direction_keeps_its_split_hero(self):
        self.assertIn('LAYOUT_UNKNOWN', codes(good_brief(direction='elegant')))
        brief = good_brief(direction='elegant', layout={**good_brief()['layout'], 'hero': 'split'})
        self.assertEqual(check(brief), [])


class TheContract(unittest.TestCase):
    def test_the_contract_is_the_briefs_and_says_where_it_came_from(self):
        brief = good_brief()
        contract, source = DB.compile_contract(brief, PROMPT)
        self.assertEqual(source, DB.CONTRACT_SOURCE)
        self.assertEqual(contract['style'], 'formal')
        table = SC.direction(PROMPT).contract                                    # what the table made of the same brief
        self.assertNotEqual(contract['fingerprint'], table['fingerprint'])
        self.assertNotEqual(contract['tokens']['--font-family'], table['tokens']['--font-family'])

    def test_it_is_deterministic_and_follows_the_brief(self):
        a, _ = DB.compile_contract(good_brief(), PROMPT)
        b, _ = DB.compile_contract(copy.deepcopy(good_brief()), PROMPT)
        self.assertEqual(a['fingerprint'], b['fingerprint'])
        c, _ = DB.compile_contract(good_brief(palette={**good_brief()['palette'], 'primary': '#0b3d2e'}), PROMPT)
        self.assertNotEqual(a['fingerprint'], c['fingerprint'])
        d, _ = DB.compile_contract(good_brief(fonts={'display': 'David Libre', 'body': 'Heebo'}), PROMPT)
        self.assertNotEqual(a['fingerprint'], d['fingerprint'])

    def test_a_raw_request_has_nothing_to_lock(self):
        with self.assertRaises(C.ContractError):
            DB.compile_contract(good_brief(), 'a website for my law firm')

    def test_a_contract_that_had_to_move_a_colour_is_refused_loudly(self):
        # 4.49:1 would read as 4.5 when rounded; the contract's own rule moves it, so the brief never gets here
        moved = good_brief(palette={**good_brief()['palette'], 'primary': '#8f8f8f', 'background': '#ffffff'})
        self.assertIn('CONTRAST', codes(moved))
        with self.assertRaises(C.ContractError):
            DB.compile_contract(moved, PROMPT)

    def test_the_fingerprint_names_the_brief(self):
        self.assertEqual(DB.fingerprint(good_brief()), DB.fingerprint(copy.deepcopy(good_brief())))
        self.assertNotEqual(DB.fingerprint(good_brief()), DB.fingerprint(good_brief(hero_art='arches')))
        self.assertRegex(DB.fingerprint(good_brief()), r'^[0-9a-f]{16}$')


class TheRealRendererTakesTheBrief(unittest.TestCase):
    """The page the real section library draws from the brief's contract, order, switches and hero drawing."""

    def page(self, brief):
        from omni_prod.section_library import page
        from omni_prod.site_content import render as R
        from tests.test_site_content_engine import CONTENT
        contract, _ = DB.compile_contract(brief, PROMPT)
        doc = {**copy.deepcopy(CONTENT), 'layout': dict(brief['layout'])}
        content = R.to_library(doc, SHEET, direction=brief['direction'], year='2026', outline_titles=SC.direction(PROMPT).titles, order=ORDER,
                               placement=brief['placement'], hero_art=brief['hero_art'])
        html, skipped = page(content, contract, order=[s['key'] for s in brief['sections']])
        return html

    def test_the_palette_the_fonts_and_the_hero_drawing_reach_the_page(self):
        html = self.page(good_brief())
        self.assertIn('--color-primary: #1e3a5f', html)
        self.assertIn('--color-bg: #f7f3ea', html)
        self.assertIn("--font-display: 'Frank Ruhl Libre', serif", html)
        self.assertIn('family=Assistant', html)
        self.assertIn('family=Frank+Ruhl+Libre', html)
        self.assertIn('<svg class="panel-art"', html)

    def test_another_hero_drawing_is_another_page(self):
        columns, arches, none = (self.page(good_brief(hero_art=a)) for a in ('columns', 'arches', 'none'))
        self.assertEqual(len({columns, arches, none}), 3)
        self.assertNotIn('panel-art', none.split('<main')[1])


if __name__ == '__main__':
    unittest.main()
