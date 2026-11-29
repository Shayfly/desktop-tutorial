"""Route stage 1 (the owner, 2026-11-28: "I want only the new route"): three common reasons that sent a content site to the
LEGACY path now take the section-library route -- phone_not_one, name_not_declared and no_design_contract.

The brief is the owner's law-firm brief, a production row read read-only (tests/fixtures/site_content_bld_b0eb47a5.json),
with its phone text changed to the SHAPE of each case (the shapes are built from the route reasons of the four legacy
builds, never from a customer's data). Everything runs on the real path: the fact sheet, site_content.decide, the real
render with the scripted content answer, the 11 worker gates, the G-APPLE check and the truth gate on the page.

phone_not_one: the sheet holds every phone with the customer's own words for it (site_content/phones.py). A WhatsApp link is
a WhatsApp channel of its number, not a second phone; one number in several spellings is one entry; no role is ever invented.
name_not_declared: a name stated outright in common phrasing (he / en / ar) is read, an ambiguous one is asked, once.
no_design_contract: a brief with no Design line takes its category's palette and says so."""
import os
import re
import sys
import unittest
from unittest import mock

from omni_prod import conversation_rehearsal as CR
from omni_prod import site_content as SC
from omni_prod.bidi_ranges import unwrapped_ranges
from omni_prod.g_apple import static
from omni_prod.intake import conversation_agent as agent
from omni_prod.site_content import facts as Fx
from omni_prod.site_content import phones as P
from omni_prod.site_content import render as R
from omni_prod.skill_units.gate import WORKER_GATES
from omni_prod.skill_units.gate import check as gate_check
from omni_prod.skills_runtime import _invented_contact

sys.path.insert(0, os.path.dirname(__file__))
import test_site_content_render as T  # noqa: E402  (the production row, its scripted content, TITLES / ORDER)
from test_conversation_rehearsal import Scripted  # noqa: E402

PROMPT = T.PROMPT
OWNER = {'user_id': 'usr_owner_test'}
HEAD_PHONE = 'טלפון: 03-5551234.'
OFFICE = '03-5551234'


def on():
    return mock.patch.dict(os.environ, {'OMNI_SITE_LIBRARY': 'on'})


def brief(head: str, extra_spans=(), whatsapp_button=False, office=OFFICE) -> str:
    """The owner's brief with `head` where its phone sentence was, and every phone span of `head` also in the platform's
    own 'Customer facts' line (the approved brief carries the customer's spans). The office number stays the first one."""
    text = PROMPT.replace(HEAD_PHONE, head).replace(' | 050-5551234', '').replace('וואטסאפ: 050-5551234', 'כפתור')
    if not whatsapp_button:
        text = text.replace('וכפתור וואטסאפ', 'וכפתור התקשרות').replace('וואטסאפ', 'צאט')
    facts = ' | '.join(extra_spans)
    if office != OFFICE:                       # the stated phone is another number (a mobile): the whole brief says so
        text = text.replace(OFFICE, office).replace('+97235551234', '+972' + office.replace('-', '')[1:])
    return text.replace(f'ones): {office} |', f'ones): {office} | {facts} |') if facts else text


def route(prompt):
    with on():
        return SC.decide(prompt, OWNER, year='2026')


def page(prompt):
    """The real render of a brief the route took, judged by every gate that judges a page."""
    r = route(prompt)
    assert r.route == 'section_library', r.reason
    sheet = Fx.fact_sheet(prompt)
    html, _ = R.render(T.FIXTURE['scripted_content'], sheet, r.contract, expect_fp=r.contract['fingerprint'],
                       direction='formal', year='2026', outline_titles=T.TITLES, order=T.ORDER, windows=())
    return sheet, html, r


def contact_rows(html: str) -> dict:
    """{label: cell html} of the contact section's rows."""
    block = re.search(r'<dl class="contact-list">(.*?)</dl>', html, re.S).group(1)
    return {re.sub(r'<[^>]+>', '', dt): dd for dt, dd in re.findall(r'<dt>(.*?)</dt><dd>(.*?)</dd>', block, re.S)}


def labels(html: str) -> list:
    block = re.search(r'<dl class="contact-list">(.*?)</dl>', html, re.S).group(1)
    return [re.sub(r'<[^>]+>', '', dt) for dt in re.findall(r'<dt>(.*?)</dt>', block, re.S)]


TWO = brief('המשרד 03-5551234, נייד של משה 050-5551234.', ['050-5551234'], True)
FIVE = brief('המשרד 03-5551234, נייד של משה 050-5551234, וואטסאפ להזמנות 052-1112222, פקס 03-5559999, '
             'מנהל 054-3332211 (ראשי).', ['050-5551234', '052-1112222', '03-5559999', '054-3332211'], True)
SIX_PLUS = brief('המשרד 03-5551234, ' + ', '.join(f'סניף {i} 05{i}-1{i}{i}{i}{i}{i}{i}' for i in range(2, 9)),
                 [f'05{i}-1{i}{i}{i}{i}{i}{i}' for i in range(2, 9)])


class ManyPhonesTakeTheRoute(unittest.TestCase):
    def test_one_two_five_and_eight_phones_all_take_the_route(self):
        with on():
            for name, prompt, count in (('one', PROMPT, 2), ('two', TWO, 2), ('five', FIVE, 5), ('eight', SIX_PLUS, 8)):
                with self.subTest(name):
                    r = route(prompt)
                    self.assertEqual((r.route, r.reason), ('section_library', 'all preconditions hold'))
                    self.assertEqual(len(Fx.fact_sheet(prompt).phones), count, Fx.fact_sheet(prompt).phones)

    def test_the_page_lists_every_phone_with_the_customers_own_words(self):
        sheet, html, _ = page(FIVE)
        rows = contact_rows(html)
        self.assertEqual([p['span'] for p in sheet.phones], ['054-3332211', '03-5551234', '050-5551234', '052-1112222',
                                                             '03-5559999'])
        self.assertEqual(sheet.phone, '054-3332211')             # the number the customer marked "(ראשי)"
        self.assertIn('המשרד', rows)
        self.assertIn('נייד של משה', rows)
        self.assertIn('להזמנות', rows)
        self.assertIn('מנהל', rows)
        self.assertTrue(any(label.startswith('פקס') for label in rows))
        for span in ('054-3332211', '03-5551234', '050-5551234', '052-1112222', '03-5559999'):
            self.assertIn(f'<bdi dir="ltr">{span}</bdi>', html)               # the number is isolated: RTL never reorders it

    def test_each_phone_dials_and_only_the_whatsapp_numbers_have_a_whatsapp_action(self):
        sheet, html, _ = page(FIVE)
        rows = contact_rows(html)
        self.assertIn('href="tel:0543332211"', rows['מנהל'])
        self.assertIn('href="tel:0521112222"', rows['להזמנות'])
        self.assertIn('https://wa.me/972521112222', rows['להזמנות'])           # the one the customer made WhatsApp
        self.assertNotIn('wa.me', rows['המשרד'])
        self.assertNotIn('wa.me', rows['נייד של משה'])
        fax = next(v for k, v in rows.items() if k.startswith('פקס'))
        self.assertNotIn('wa.me', fax)                                         # a fax number never gets a WhatsApp action

    def test_the_main_phone_is_the_call_button(self):
        sheet, html, _ = page(FIVE)
        self.assertIn('href="tel:0543332211"', html.split('id="contact"')[0])    # the hero's call button

    def test_the_page_passes_every_gate_that_judges_a_page(self):
        for prompt in (TWO, FIVE, SIX_PLUS):
            sheet, html, r = page(prompt)
            failed = {g: gate_check(g, {R.PAGE: html}) for g in WORKER_GATES}
            self.assertEqual({g: v['failures'] for g, v in failed.items() if v['status'] != 'pass'}, {})
            self.assertEqual(static.check(html, r.contract), [])
            self.assertEqual(unwrapped_ranges(html), [])
            self.assertEqual(_invented_contact({R.PAGE: html}, {'request': prompt}), [])

    def test_the_contact_links_are_44px_targets(self):
        css = open(os.path.join(os.path.dirname(P.__file__), '..', 'section_library', 'library.css'), encoding='utf-8').read()
        self.assertRegex(css, r'\.contact-list \.phone-row a \{[^}]*min-height: 2\.75rem')     # 2.75rem = 44px
        self.assertEqual(int(2.75 * 16), 44)

    def test_more_than_the_stated_cap_is_refused_by_name(self):
        many = brief('המשרד 03-5551234, ' + ', '.join(f'סניף {i} 05{i % 10}-{i:07d}' for i in range(10, 22)),
                     [f'05{i % 10}-{i:07d}' for i in range(10, 22)])
        self.assertGreater(len(Fx.fact_sheet(many).phones), P.PHONES_MAX)
        r = route(many)
        self.assertEqual((r.route, r.reason), ('legacy', 'phones_over_cap'))


class OneNumberIsOneEntry(unittest.TestCase):
    def test_every_spelling_of_one_number_is_one_entry(self):
        prompt = brief('המשרד 03-5551234, או +972-3-555-1234, או 035551234.')
        sheet = Fx.fact_sheet(prompt)
        self.assertEqual([(p['span'], p['roles']) for p in sheet.phones], [('03-5551234', ['המשרד'])])
        self.assertEqual(route(prompt).route, 'section_library')

    def test_one_number_with_several_roles_is_one_entry_with_all_of_them(self):
        sheet = Fx.fact_sheet(brief('המשרד 03-5551234, הזמנות 03-5551234.'))
        self.assertEqual([(p['span'], p['roles']) for p in sheet.phones], [('03-5551234', ['המשרד', 'הזמנות'])])


class AWhatsAppLinkIsNotASecondPhone(unittest.TestCase):
    """phone_not_one, the owner's shape: a wa.me link on a brief that never says the word WhatsApp."""

    def test_a_link_to_another_mobile_is_that_numbers_whatsapp_channel(self):
        for link in ('https://wa.me/972521112222', 'wa.me/972521112222?text=שלום',
                     'https://api.whatsapp.com/send?phone=972521112222&text=hi'):
            with self.subTest(link=link):
                prompt = brief(f'טלפון: 03-5551234. קישור לשיחה: {link}', ['972521112222'])
                sheet = Fx.fact_sheet(prompt)
                self.assertEqual(sheet.problems, [])
                self.assertEqual(sheet.phone, OFFICE)
                self.assertEqual([(p['e164'], p['whatsapp']) for p in sheet.phones],
                                 [('+97235551234', False), ('+972521112222', True)])
                self.assertEqual(route(prompt).route, 'section_library')

    def test_a_link_to_the_stated_phone_is_the_same_phone(self):
        prompt = brief('טלפון: 052-1112222. https://wa.me/972521112222', [], office='052-1112222')
        sheet = Fx.fact_sheet(prompt)
        self.assertEqual([(p['e164'], p['whatsapp'], p['roles']) for p in sheet.phones], [('+972521112222', True, [])])
        self.assertEqual(sheet.phone, '052-1112222')

    def test_two_links_are_two_whatsapp_channels_not_unknown(self):
        prompt = brief('טלפון: 03-5551234. https://wa.me/972521112222 https://wa.me/972545556666', [])
        sheet = Fx.fact_sheet(prompt)
        self.assertEqual((sheet.problems, sheet.phone), ([], OFFICE))
        self.assertEqual([p['whatsapp'] for p in sheet.phones], [False, True, True])

    def test_a_negated_whatsapp_still_wins(self):
        sheet = Fx.fact_sheet(brief('טלפון: 03-5551234. אין לנו וואטסאפ. https://wa.me/972521112222', [], True))
        self.assertIn('whatsapp_negated', sheet.problems)


class NoRoleIsInvented(unittest.TestCase):
    def test_a_number_with_no_words_has_no_role_and_is_shown_plainly(self):
        sheet, html, _ = page(brief('טלפון 03-5551234, 050-5551234.', ['050-5551234']))
        self.assertEqual([p['roles'] for p in sheet.phones], [[], []])
        self.assertEqual(labels(html)[:2], ['טלפון', 'טלפון'])

    def test_a_sentence_is_not_a_role(self):
        sheet = Fx.fact_sheet(brief('אפשר להתקשר אלינו ל-03-5551234 בכל יום, וגם 050-5551234.', ['050-5551234']))
        self.assertEqual([p['roles'] for p in sheet.phones], [[], []])

    def test_every_role_is_the_customers_own_words(self):
        for head, roles in (('Office 03-5551234, Orders 050-5551234.', [['Office'], ['Orders']]),
                            ('المكتب 03-5551234، الطلبات 050-5551234.', [['المكتب'], ['الطلبات']]),
                            ('המשרד 03-5551234, 050-5551234 (שירות לקוחות)', [['המשרד'], ['שירות לקוחות']])):
            with self.subTest(head=head):
                self.assertEqual([p['roles'] for p in Fx.fact_sheet(brief(head, ['050-5551234'])).phones], roles)


class TheMainPhoneIsAskedOnce(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': '1', 'OMNI_SITE_LIBRARY': 'on'})
        p.start()
        self.addCleanup(p.stop)

    def test_the_basis(self):
        self.assertEqual(Fx.fact_sheet(brief(HEAD_PHONE)).phone_basis, 'only')
        self.assertEqual(Fx.fact_sheet(FIVE).phone_basis, 'marked')
        self.assertEqual(Fx.fact_sheet(TWO).phone_basis, 'left_over')            # the WhatsApp button's mobile is set aside
        three = brief('המשרד 03-5551234, נייד 054-1112222, מנהל 052-3334444.', ['054-1112222', '052-3334444'])
        self.assertEqual(Fx.fact_sheet(three).phone_basis, 'first_stated')

    def test_the_answer_is_recorded_as_the_main_line_and_marks_it(self):
        text = 'המשרד 03-5551234, נייד של משה 054-1112222, מנהל 052-3334444'
        self.assertEqual(len(agent.phone_main_unclear(text)), 3)
        for answer, span in (('המשרד', '03-5551234'), ('052-3334444', '052-3334444'), ('0541112222', '054-1112222')):
            line = agent.main_phone_line(text, answer)
            self.assertEqual(line, f'טלפון ראשי: {span}.')
        self.assertIsNone(agent.main_phone_line(text, 'שניהם'))                      # never a guess
        self.assertIsNone(agent.main_phone_line(text, 'המשרד או המנהל'))             # two of them: asked again, not chosen
        self.assertIsNone(agent.main_phone_line(text, '0509999999'))                 # a number that is not one of them
        marked = brief('המשרד 03-5551234, מנהל 052-3334444.\nטלפון ראשי: 052-3334444.', ['052-3334444'])
        sheet = Fx.fact_sheet(marked)
        self.assertEqual((sheet.phone, sheet.phone_basis), ('052-3334444', 'marked'))

    def test_the_conversation_asks_once_in_he_en_and_ar_and_never_again(self):
        text = 'המשרד 03-5551234, נייד 054-1112222, מנהל 052-3334444'
        for lang in ('he', 'en', 'ar'):
            q = agent.phone_main_question(text, lang)
            self.assertIn('03-5551234', q)
            self.assertIn('052-3334444', q)
        self.assertEqual(agent.ASK_PHONE_MAIN_AT_MOST, 1)
        sup = CR._Supervisor(Scripted())
        request = ('אתר תדמית למורה פרטית למתמטיקה ברחובות, שם העסק: נועה ברק. המשרד 03-5551234, נייד 054-1112222, '
                   'מנהל 052-3334444. שיעורים ברחוב הרצל 30, רחובות.')
        answers = {'personal_data': 'לא', 'content_only': 'כן, אתר תוכן בלבד, לא שומרים כלום',
                   agent.PHONE_MAIN_ID: 'המשרד'}
        t = sup.turn(project_id='p', account_id='a', message=request, lang='he')
        asked_phone, approved = 0, False
        for _ in range(12):
            asked = list(getattr(t, 'asked_in_words', None) or [q.id for q in t.questions])
            asked_phone += asked.count(agent.PHONE_MAIN_ID)
            if any(a['type'] == 'approve_spec' for a in t.actions):
                approved = True
                break
            t = sup.turn(project_id='p', account_id='a', lang='he',
                         message=answers.get(asked[0] if asked else None, 'תחליטו אתם על השאר'))
        self.assertEqual(asked_phone, 1)                  # asked once
        self.assertTrue(approved)                         # and the approval opens after the answer


class NameIsReadWhenStatedAndAskedWhenNot(unittest.TestCase):
    """name_not_declared: the customer writes the name unquoted."""

    def test_common_phrasings_in_he_en_ar_are_read(self):
        for message, name in (('קוראים לנו קפה נועה', 'קפה נועה'), ('העסק שלי נקרא קפה נועה', 'קפה נועה'),
                              ('שם העסק קפה נועה', 'קפה נועה'), ('שם העסק הוא כהן ושות׳', 'כהן ושות׳'),
                              ('my business is called Noa Cafe', 'Noa Cafe'), ('we are called Noa Cafe', 'Noa Cafe'),
                              ('اسم العمل: مقهى نوعا', 'مقهى نوعا'), ('اسمنا مقهى نوعا', 'مقهى نوعا'),
                              ('מאפיית זית – מאפייה בתל אביב', 'מאפיית זית'), ('Noa Cafe - a bakery in Tel Aviv', 'Noa Cafe')):
            with self.subTest(message=message):
                self.assertEqual(agent.name_to_record('', message, answering=False), f'שם העסק: {name}.')

    def test_an_ambiguous_statement_records_nothing_so_the_agent_asks(self):
        for message in ('העסק שלי הוא מאפייה בתל אביב', 'העסק שלי מאפייה בתל אביב', 'my business is a bakery',
                        'אתר תדמית – מאפייה בתל אביב', 'קוראים לנו קפה נועה, אנחנו בתל אביב', 'מחירים – מאפייה',
                        'שלום לכולם – מה שלומך היום'):
            with self.subTest(message=message):
                self.assertIsNone(agent.name_to_record('', message, answering=False))

    def test_a_lead_form_never_replaces_a_name_already_given(self):
        self.assertIsNone(agent.name_to_record('שם העסק: כהן.', 'מאפיית זית – מאפייה בתל אביב', answering=False))

    def test_the_route_reads_an_unquoted_stated_name_and_the_model_never_picks_one(self):
        unnamed = (PROMPT.replace('"כהן ושות׳ – דיני עבודה"', 'כהן ושות׳ – דיני עבודה'))
        self.assertEqual((route(unnamed).route, route(unnamed).reason), ('legacy', 'name_not_declared'))
        stated = unnamed.replace('אני רוצה אתר תדמית', 'קוראים לנו כהן ושות׳.\nאני רוצה אתר תדמית', 1)
        r = route(stated)
        self.assertEqual((r.route, r.reason), ('section_library', 'all preconditions hold'))
        self.assertEqual(Fx.fact_sheet(stated).name_candidates, ['כהן ושות׳'])
        two = stated.replace('קוראים לנו כהן ושות׳.', 'קוראים לנו כהן ושות׳. השם שלנו הוא לוי ושות׳.')
        self.assertEqual(route(two).reason, 'name_not_declared')                 # two names: not a guess

    def test_the_conversation_asks_for_a_name_that_is_not_stated_in_he_en_ar(self):
        for lang in ('he', 'en', 'ar'):
            self.assertTrue(agent.name_question('אתר למאפייה בתל אביב', lang))
        self.assertNotEqual(agent.NAME_QUESTION['he'], agent.NAME_QUESTION['ar'])


class NoDesignContract(unittest.TestCase):
    """no_design_contract: the contract is derived from what the customer gave, else from the category -- never invented."""

    def test_the_colour_answers_that_sent_two_builds_to_the_legacy_path_take_the_route(self):
        import test_colour_roles as TC
        for said in ('כהה', 'צבעים בהשראת בוב מארלי', 'משטח חול בהיר, טקסט פחם וכפתורים בטרקוטה', 'שחור, זהב'):
            with self.subTest(said=said):
                self.assertEqual(TC.decide(said).route, 'section_library', said)

    def test_a_brief_with_no_design_line_takes_the_categorys_palette_and_says_so(self):
        bare = re.sub(r'Design: [^\n]*\n', '', PROMPT)
        self.assertNotIn('Design:', bare)
        r = route(bare)
        self.assertEqual((r.route, r.reason, r.contract_source), ('section_library', 'all preconditions hold',
                                                                  'category (no Design line)'))
        from omni_prod import vertical_palettes as VP
        self.assertEqual(r.contract['tokens']['--color-primary'].lower(), VP.palette_for('lawyers')[1]['primary'].lower())

    def test_the_default_is_the_declared_palette_not_an_invented_colour(self):
        r = route(re.sub(r'Design: [^\n]*\n', '', PROMPT))
        self.assertEqual(static.check(page(re.sub(r'Design: [^\n]*\n', '', PROMPT))[1], r.contract), [])


class TheFlag(unittest.TestCase):
    def test_off_changes_nothing_and_an_unknown_value_raises(self):
        with mock.patch.dict(os.environ, {'OMNI_SITE_LIBRARY': 'off'}):
            self.assertEqual(SC.decide(FIVE, OWNER, year='2026').reason, 'flag_off')
        with mock.patch.dict(os.environ, {'OMNI_SITE_LIBRARY': 'yes'}):
            with self.assertRaises(ValueError):
                SC.decide(FIVE, OWNER, year='2026')


if __name__ == '__main__':
    unittest.main()


class ReviewOfE8bdbe9(unittest.TestCase):
    """The reviewer's findings on #583 (B1, I2, I3, I4, I5, I7 and two nits), each on the real path."""

    def test_b1_a_request_opening_is_never_recorded_as_the_name(self):
        for message in ('בניית אתר – מסעדה', 'רוצים אתר – מסעדה', 'הזמנת שולחן – מסעדה', 'עיצוב אתר – מסעדה',
                        'פיתוח אתר – מסעדה', 'אשמח לאתר – מסעדה', 'דרוש אתר – מסעדה', 'לבנות אתר - מסעדה',
                        'Build a website - a restaurant in Haifa'):
            with self.subTest(message=message):
                self.assertIsNone(agent.name_to_record('', message, answering=False))

    def test_i2_my_business_unquoted_is_asked_never_recorded(self):
        for message in ('העסק שלי חנות פרחים', 'העסק שלי ייעוץ משכנתאות', 'העסק שלי זית', 'my business is Noa'):
            with self.subTest(message=message):
                self.assertIsNone(agent.name_to_record('', message, answering=False))
        self.assertEqual(agent.name_to_record('', 'העסק שלי "זית ולימון"', answering=False), 'שם העסק: זית ולימון.')

    def test_i3_a_role_is_a_short_label_next_to_the_number(self):
        def roles(head):
            return {p['e164']: p['roles'] for p in Fx.fact_sheet(brief(head, ['050-5551234'])).phones}
        office, mobile = '+97235551234', '+972505551234'
        for head, expected in (
                ('אנחנו נמצאים ברחוב הרצל 5 תל אביב וטלפון 03-5551234, ונייד 050-5551234.', {office: [], mobile: ['נייד']}),
                ('המשרד 03-5551234, ו050-5551234 us.', {office: ['המשרד'], mobile: []}),
                ('הרצל 5 03-5551234, נייד 050-5551234.', {office: [], mobile: ['נייד']}),            # an address is not a label
                ('כתובת הרצל 03-5551234, נייד 050-5551234.', {office: [], mobile: ['נייד']}),
                ('הלקוחות שלנו מאוד אוהבים להזמין ממש מראש 03-5551234, נייד של משה 050-5551234.',
                 {office: [], mobile: ['נייד של משה']})):
            with self.subTest(head=head):
                self.assertEqual(roles(head), expected)

    def test_i4_a_whatsapp_link_only_number_is_shown_locally_and_dials_with_a_plus(self):
        prompt = brief('טלפון: 03-5551234. https://wa.me/972501234567', ['972501234567'])
        sheet, html, _ = page(prompt)
        rows = contact_rows(html)
        cell = next(v for k, v in rows.items() if '050-1234567' in v)
        self.assertNotIn('>972501234567<', cell)
        self.assertNotIn('+972501234567<', cell)
        self.assertIn('href="tel:+972501234567"', cell)
        self.assertIn('050-1234567', cell)

    def test_i5_an_unanswered_main_phone_is_said_in_the_approval_summary(self):
        text = ('אתר תדמית למורה פרטית למתמטיקה ברחובות, שם העסק: נועה ברק. המשרד 03-5551234, נייד 054-1112222, '
                'מנהל 052-3334444. שיעורים ברחוב הרצל 30, רחובות.')
        answers = {'personal_data': 'לא', 'content_only': 'כן, אתר תוכן בלבד, לא שומרים כלום'}
        with mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': '1', 'OMNI_SITE_LIBRARY': 'on'}):
            sup = CR._Supervisor(Scripted())
            t = sup.turn(project_id='p', account_id='a', message=text, lang='he')
            for _ in range(12):
                if any(a['type'] == 'approve_spec' for a in t.actions):
                    break
                asked = list(getattr(t, 'asked_in_words', None) or [q.id for q in t.questions])
                t = sup.turn(project_id='p', account_id='a', lang='he',
                             message=answers.get(asked[0] if asked else None, 'תחליטו אתם על השאר'))
        self.assertTrue(any(a['type'] == 'approve_spec' for a in t.actions))
        self.assertIn('טלפון ראשי: 03-5551234 (לא נבחר — הראשון שנכתב)', t.reply)

    def test_i7_flag_off_the_conversation_never_asks_the_main_phone(self):
        text = ('אתר תדמית למורה פרטית למתמטיקה ברחובות, שם העסק: נועה ברק. המשרד 03-5551234, נייד 054-1112222, '
                'מנהל 052-3334444. שיעורים ברחוב הרצל 30, רחובות.')
        answers = {'personal_data': 'לא', 'content_only': 'כן, אתר תוכן בלבד, לא שומרים כלום'}
        with mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': '1', 'OMNI_SITE_LIBRARY': 'off'}):
            sup = CR._Supervisor(Scripted())
            t = sup.turn(project_id='p', account_id='a', message=text, lang='he')
            asked_all = []
            for _ in range(12):
                asked_all += list(getattr(t, 'asked_in_words', None) or [q.id for q in t.questions])
                if any(a['type'] == 'approve_spec' for a in t.actions):
                    break
                t = sup.turn(project_id='p', account_id='a', lang='he',
                             message=answers.get((asked_all or [None])[-1], 'תחליטו אתם על השאר'))
        self.assertNotIn(agent.PHONE_MAIN_ID, asked_all)
        self.assertNotIn('לא נבחר', t.reply)

    def test_nit_a_fax_is_no_main_phone_candidate(self):
        text = 'המשרד 03-5551234, נייד 054-1112222, פקס 03-5559999'
        self.assertEqual([p['span'] for p in agent.phone_main_unclear(text)], ['03-5551234', '054-1112222'])
