"""The owner's real test of 2026-12-16 (a professional site brief for an interior-design studio): the brief SAID there is no sign-up, no
sign-in for customers, no personal area, no payments, that the form keeps a name, a phone and a message, and that the pictures are
examples we make. The platform still asked the sign-in, personal-data and picture-items questions. #767's readers read only a plain
sentence that opens with "האתר יכלול..." and a heading's bullets were never read.

What changed (omni_prod/intake/lead.py: `explicit_exclusions`, `explicit_form_fields`, `example_pictures`; the call sites are in
ConversationSupervisor._lead_explicit): each is a CLOSED template, on the same context rules as #767 (a take-back, an example, a
quote, another site). Every test runs the real supervisor with only the model replaced; no database, no network, no paid call.

  R1  the owner's brief on the real route: no sign-in, personal-data, payment, picture-items or access question in any turn; the
      summary carries each quote ("מתוך הבקשה שלכם") and the declared defaults
  R2  "אין התחברות ללקוחות" alone says nothing about the owner's own sign-in: no sign-in is built, said as a declared default
  N1  a sign-up or a login form anywhere else in the text: the sign-in question is asked as on main
  N2  the same bullets in an example, a quote, another site's list, under another heading, taken back, or with one more word: not read
  N3  the form's fields: two statements that differ, a name alone, or a text that says the site keeps no personal data: not read
  N4  the examples sentence with no count, one item, or a condition: not read
  N5  the flag off, or another account: main's questions
"""
from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
import intake_lead_cases as H  # noqa: E402
from test_intake_explicit_brief import OWNER_ACCOUNT_ID, converse, questions  # noqa: E402

from omni_prod.conversation.supervisor import _lead_lines  # noqa: E402
from omni_prod.intake import lead  # noqa: E402

STUDIO = (H.FIXTURES / 'ofek_interior_studio_brief_owner_2026-12-16.txt').read_text(encoding='utf-8')
LOGIN_BULLET = 'אין הרשמה ואין התחברות ללקוחות'
HEAD = 'מה אין באתר, ובכוונה:'
NEVER_ASKED = ('login', 'personal_data', 'image_items', 'access_scope', 'content_only', 'storage_intent')


def brief_of(run):
    return run['supervisor'].briefs.latest('prj_w5').brief


class R1TheOwnersBrief(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conv = converse(STUDIO)
        cls.brief = brief_of(cls.conv)
        cls.summary = next(t.reply for t in cls.conv['turns'] if t.gate == 'spec')

    def test_the_readers_read_the_brief(self):
        got = lead.explicit_exclusions(STUDIO)
        self.assertEqual(sorted(got), ['accounts', 'payments', 'signin'])
        self.assertEqual(got['payments']['quote'], 'אין תשלומים ואין חנות')
        self.assertEqual(got['payments']['words'], ['תשלומים', 'חנות'])
        self.assertEqual(got['signin'], {'quote': LOGIN_BULLET, 'scope': 'customers', 'words': ['הרשמה', 'התחברות ללקוחות']})
        self.assertEqual(got['accounts']['quote'], 'אין איזור אישי ואין ניהול משתמשים')
        fields, quotes = lead.explicit_form_fields(STUDIO)
        self.assertEqual(fields, ['שם', 'טלפון', 'הודעה'])
        self.assertEqual(quotes, ['יצירת קשר: טופס עם שם, טלפון והודעה בלבד, וכפתור וואטסאפ',
                                  'הטופס לא אוסף שום מידע מעבר לשם, לטלפון ולהודעה'])
        self.assertEqual(lead.explicit_form_fields(STUDIO + '\n' + STUDIO)[1], quotes)    # the supervisor reads the request and the reply
        items, quote = lead.example_pictures(STUDIO)
        self.assertEqual(items, tuple(f'פרויקט {i}' for i in range(1, 7)))
        self.assertIn('דוגמאות שתיצרו', quote)

    def test_no_sensitive_picture_payment_or_access_question_in_any_turn(self):
        asked = questions(self.conv)
        for key in NEVER_ASKED:
            self.assertNotIn(key, asked, key)
        self.assertFalse([k for k in asked if k.startswith('payment')], asked)
        for t in self.conv['turns']:
            self.assertFalse([b for b in t.blocked if 'payment' in b], t.blocked)

    def test_the_brief_holds_the_answers(self):
        f = self.brief.fields
        self.assertEqual((f['login']['value'], f['login']['source'], f['login']['confidence']), ('none', 'message', 'stated'))
        self.assertEqual(f['login']['explicit'], LOGIN_BULLET)
        self.assertEqual((f['personal_data']['value'], f['personal_data']['source']), ('yes', 'message'))
        self.assertEqual(f['access_scope']['value'], lead.ACCESS_DEFAULT)
        pictures = self.brief.assets['pictures']['image_items']['answer']
        self.assertEqual(pictures, 'פרויקט 1, פרויקט 2, פרויקט 3, פרויקט 4, פרויקט 5, פרויקט 6')
        stored = self.brief.assets[lead.KEY]
        self.assertEqual(stored['fields']['personal_data']['form_fields'], ['שם', 'טלפון', 'הודעה'])
        self.assertEqual(sorted(stored['defaults']), ['access_scope', 'admin_login'])

    def test_the_summary_says_each_one_with_the_customers_words(self):
        s = self.summary
        for quote in ('אין תשלומים ואין חנות', LOGIN_BULLET, 'אין איזור אישי ואין ניהול משתמשים',
                      'הטופס לא אוסף שום מידע מעבר לשם, לטלפון ולהודעה', 'תמונות הפרויקטים יהיו דוגמאות שתיצרו'):
            self.assertIn('«' + quote if quote.startswith('יצירת') else quote, s)
        self.assertIn('מתוך הבקשה שלכם: האתר שומר את מה שהמבקרים ממלאים בטופס: שם, טלפון, הודעה', s)
        self.assertIn('מתוך הבקשה שלכם: אין באתר: תשלומים, חנות', s)
        self.assertIn('הן דוגמאות שניצור', s)
        self.assertIn('ברירת מחדל שקבענו: כתבתם שלקוחות לא מתחברים ולא כתבתם דבר על כניסה שלכם', s)   # R2
        self.assertIn('ברירת מחדל שקבענו: מה שהמבקרים ממלאים בטופס נשמר במסד הנתונים', s)               # D11
        self.assertEqual(s.count('«יצירת קשר: טופס עם שם'), 1)          # each quote once, not once per copy of the request

    def test_what_the_brief_does_not_say_is_still_asked(self):
        asked = questions(self.conv)
        self.assertIn('phone', asked)       # the brief gives no number: asked as on main, never invented
        self.assertTrue(self.conv['approved'] is not None)


class R2CustomerOnlyNegation(unittest.TestCase):
    def test_the_decision_is_a_declared_default_not_a_silent_one(self):
        lines = _lead_lines(brief_of(converse(STUDIO, turns=1, approve=False)), 'he')
        self.assertEqual(sum('כתבתם שלקוחות לא מתחברים ולא כתבתם דבר על כניסה שלכם' in x for x in lines), 1)
        self.assertEqual(sum('בלי' in x and 'מתוך הבקשה שלכם' in x for x in lines), 0)

    def test_a_bare_no_sign_in_names_nobody_so_no_owner_default(self):
        text = f'{HEAD}\n- אין התחברות.\n'
        self.assertEqual(lead.explicit_exclusions(text)['signin']['scope'], 'all')
        self.assertEqual(lead.explicit_exclusions(f'{HEAD}\n- אין הרשמה.\n')['signin']['scope'], 'customers')

    def test_an_admin_sentence_takes_the_default_away(self):
        text = STUDIO.replace('עמודים:\n', 'כניסה למנהל בלבד, הלקוחות לא מתחברים.\n\nעמודים:\n')
        self.assertIn('כניסה למנהל בלבד', text)
        self.assertIsNotNone(lead.explicit_admin_login(text))
        brief = brief_of(converse(text, turns=1, approve=False))
        self.assertNotIn('admin_login', (brief.assets[lead.KEY]).get('defaults', {}))
        self.assertEqual(brief.fields['access_scope']['value'], 'add_login')


def ex(text):
    return lead.explicit_exclusions(text)


class N1AContradictionAnywhereElse(unittest.TestCase):
    def test_a_sign_up_or_a_login_form_elsewhere_is_not_overridden(self):
        for extra in ('אפשר להירשם לאתר.', 'יש טופס התחברות למנויים.', 'מנויי VIP מתחברים עם סיסמה.', 'Members can log in to the site.',
                      'לקוחות נרשמים לניוזלטר.'):
            self.assertNotIn('signin', ex(STUDIO + '\n\n' + extra), extra)
            brief = brief_of(converse(STUDIO + '\n\n' + extra, turns=1, approve=False))
            got = brief.fields.get('login') or {}
            self.assertFalse((got.get('value'), got.get('source')) == ('none', 'message'), (extra, got))     # never OUR stamp
            self.assertNotIn('no_signin', (brief.assets.get(lead.KEY) or {}).get('fields', {}), extra)
            self.assertNotIn('admin_login', (brief.assets.get(lead.KEY) or {}).get('defaults', {}), extra)
        self.assertNotIn('payments', ex(STUDIO + '\n\nאפשר לשלם באשראי באתר.'))

    def test_a_sign_in_contradicts_the_sign_in_and_the_personal_area_but_not_the_payments(self):
        self.assertEqual(sorted(ex(STUDIO + '\n\nאפשר להירשם לאתר.')), ['payments'])
        self.assertEqual(sorted(ex(STUDIO + '\n\nאפשר לשלם באשראי באתר.')), ['accounts', 'signin'])


class N2TheContextRules(unittest.TestCase):
    BULLETS = '- אין תשלומים ואין חנות.\n- אין הרשמה ואין התחברות ללקוחות.\n'

    def test_the_plain_list_is_read(self):
        self.assertEqual(sorted(ex(f'{HEAD}\n{self.BULLETS}')), ['payments', 'signin'])
        self.assertEqual(sorted(ex(f'## מה אין באתר\n{self.BULLETS}')), ['payments', 'signin'])

    def test_an_example_a_quote_or_another_site_is_not_the_customers_plan(self):
        cases = {
            'example_before': f'לדוגמה, כך כתב לקוח אחר:\n\n{HEAD}\n{self.BULLETS}',
            'quote_in_heading': f'ציטוט מה אין באתר:\n{self.BULLETS}',
            'client_wrote': f'הלקוח כתב לנו כך:\n{HEAD}\n{self.BULLETS}',
            'old_site': f'האתר הנוכחי שלנו:\n\n{HEAD}\n{self.BULLETS}',
            'competitor': f'האתר של המתחרה:\n{HEAD}\n{self.BULLETS}',
            'example_inside': f'{HEAD}\n- לדוגמה: אין תשלומים ואין חנות.\n',
            'example_after': f'{HEAD}\n{self.BULLETS}\nלדוגמה בלבד.',
        }
        for name, text in cases.items():
            self.assertEqual(ex(text), {}, name)

    def test_a_take_back_is_read(self):
        for name, text in {'after': f'{HEAD}\n{self.BULLETS}\nלא, סתם, תשכח מזה.', 'inside': f'{HEAD}\n{self.BULLETS}- זה מיותר.\n',
                           'struck': f'{HEAD}\n- ~~אין תשלומים ואין חנות~~\n', 'cross': f'{HEAD}\n- ❌ אין תשלומים ואין חנות\n'}.items():
            self.assertEqual(ex(text), {}, name)

    def test_only_the_closed_heading_and_the_closed_templates(self):
        for name, text in {'affirmative_heading': f'מה כן באתר:\n{self.BULLETS}', 'no_heading': self.BULLETS,
                           'long_heading': 'מה אין באתר, ובכוונה, ואנחנו רוצים שזה יהיה ברור לכולם מאוד מאוד:\n' + self.BULLETS,
                           'no_colon': f'מה אין באתר\n{self.BULLETS}', 'one_more_word': f'{HEAD}\n- אין תשלומים בינתיים.\n',
                           'a_condition': f'{HEAD}\n- אין תשלומים אם לא נצטרך.\n', 'other_noun': f'{HEAD}\n- אין אנימציות כבדות.\n',
                           'a_question': f'{HEAD}\n- האם אין תשלומים?\n', 'prose': 'אין תשלומים ואין חנות.'}.items():
            self.assertEqual(ex(text), {}, name)

    def test_the_bullet_that_is_not_a_template_does_not_hide_the_others(self):
        self.assertEqual(sorted(ex(f'{HEAD}\n- אין אנימציות כבדות.\n- אין תשלומים ואין חנות.\n')), ['payments'])


class N6TheReviewOfTheFirstCommit(unittest.TestCase):
    """Each row is a reproduced defect of the reviewer agent: the list is contradicted by its own atoms elsewhere, by a yes line
    inside it, the count comes from another site, a plain "no form" sits next to the line, the summary claims more than the quote,
    a later reply takes it back."""
    L = f'{HEAD}\n- אין תשלומים ואין חנות.\n'

    def test_f1_the_guard_knows_its_own_atoms(self):
        for extra in ('באתר תהיה חנות מקוונת עם חמישה מוצרים.', 'באתר תהיה עגלת קניות.'):
            self.assertNotIn('payments', ex(self.L + '\n' + extra), extra)
        for extra in ('לכל לקוח יהיה איזור אישי לצפייה בהתקדמות.', 'יהיה ניהול משתמשים באתר.'):
            self.assertNotIn('accounts', ex(f'{HEAD}\n- אין איזור אישי.\n\n' + extra), extra)

    def test_f2_a_yes_line_inside_the_list_is_read_too(self):
        self.assertNotIn('signin', ex(f'{HEAD}\n- אין הרשמה ללקוחות.\n- יש התחברות ללקוחות עם סיסמה.\n'))

    def test_f3_the_count_is_the_customers_own_plain_sentence(self):
        sent = 'תמונות הפרויקטים יהיו דוגמאות שתיצרו.'
        for text in ('באתר של המתחרה מוצגים שמונה פרויקטים.\n\n' + sent, 'בעבר עשינו שלושה פרויקטים גדולים.\n' + sent,
                     'שלושה-ארבעה פרויקטים.\n' + sent, 'שלושה פרויקטים. ארבעה פרויקטים.\n' + sent):
            self.assertIsNone(lead.example_pictures(text), text)

    def test_f4_a_plain_no_form_next_to_the_line_cancels_it(self):
        for extra in ('בלי טופס.', 'בעצם בלי טופס בכלל, רק כפתור וואטסאפ.'):
            self.assertIsNone(lead.explicit_form_fields(N3TheFormsFields.LINE + '\n' + extra), extra)

    def test_f5_the_summary_says_only_what_was_written(self):
        for bullet, said, absent in (('אין הרשמה', 'הרשמה', 'התחברות'), ('אין חנות', 'חנות', 'תשלומים'), ('אין ניהול משתמשים', 'ניהול משתמשים', 'איזור אישי')):
            brief = brief_of(converse(f'{HEAD}\n- {bullet}.\n\nעסק קטן.', turns=1, approve=False))
            text = ' '.join(_lead_lines(brief, 'he'))
            self.assertIn('אין באתר: ' + said, text)
            self.assertNotIn(absent, text)
            if bullet == 'אין ניהול משתמשים':
                self.assertNotIn('כתבתם שלקוחות לא מתחברים', text)
                self.assertNotEqual((brief.fields.get('login') or {}).get('source'), 'message')

    def test_f6_a_later_reply_that_says_the_opposite_withdraws_the_record(self):
        from omni_prod import discovery as d
        from omni_prod.conversation.supervisor import ConversationSupervisor as CS
        brief = d.start(STUDIO, d.GUIDED)
        brief.assets[lead.KEY] = {}
        self.assertTrue(CS._lead_explicit(brief, ''))
        self.assertEqual(brief.fields['login']['value'], 'none')
        CS._lead_explicit(brief, 'תיקון: יש הרשמה ללקוחות עם סיסמה, וכל לקוח נכנס לאיזור אישי.')      # turn 2
        lines = ' '.join(_lead_lines(brief, 'he'))
        self.assertNotIn('אין באתר: הרשמה', lines)
        self.assertNotIn('כתבתם שלקוחות לא מתחברים', lines)
        self.assertFalse((brief.fields.get('login') or {}).get('explicit') == LOGIN_BULLET)


class N8SecondReview(unittest.TestCase):
    """Round 2 of the orchestrator's review (head 433a3b39): BL3 the declared line says what cannot be built, a later admin reply is
    shown (not dropped); SF4 ordinary design-brief words are no cue; SF5 two more cues."""

    def test_bl3_the_default_line_says_plainly_that_a_sign_in_cannot_be_built_and_the_list_cannot_be_read(self):
        brief = brief_of(converse(STUDIO, turns=1, approve=False))
        text = ' '.join(_lead_lines(brief, 'he'))
        self.assertIn('כרגע אי אפשר לבנות כניסה', text)
        self.assertIn('אי אפשר לקרוא אותו באתר', text)
        self.assertNotIn('כתבו ונוסיף', text)
        self.assertIn('cannot be built on this platform yet', lead.ADMIN_LOGIN_DEFAULT_EN)

    def test_bl4_a_later_admin_reply_is_said_not_recorded_as_add_login(self):
        from omni_prod import discovery as d
        from omni_prod.conversation.supervisor import ConversationSupervisor as CS
        brief = d.start(STUDIO, d.GUIDED)
        brief.assets[lead.KEY] = {}
        brief.fields['audience'] = {'value': 'public', 'source': 'answer', 'question_id': 'audience', 'confidence': 'confirmed'}
        CS._lead_explicit(brief, '')
        self.assertEqual(brief.fields['access_scope']['value'], lead.ACCESS_DEFAULT)
        CS._lead_explicit(brief, 'כניסה למנהל בלבד.')
        self.assertEqual(brief.fields['access_scope']['value'], lead.ACCESS_DEFAULT)      # never add_login: the build would block on it
        defaults = brief.assets[lead.KEY]['defaults']
        self.assertIn('admin_requested', defaults)
        self.assertNotIn('admin_login', defaults)
        self.assertIn('ביקשתם כניסה לבעל העסק', ' '.join(_lead_lines(brief, 'he')))

    def test_bl4_the_customer_is_never_stuck_on_the_real_route(self):
        for later in ('נשאיר את זה להמשך', 'נשאיר את הכניסה להמשך, תבנו בלי כניסה', 'מתאים לי כלי פנימי בלי התחברות', 'בלי כניסה למנהל',
                      'בעצם לא צריך כניסה בכלל'):
            run = converse(STUDIO, lines=('כניסה למנהל בלבד.', later), turns=10)
            self.assertTrue(run['approved'] is not None, later)                      # gate 1 and a price
            self.assertNotEqual(brief_of(run).fields['access_scope']['value'], 'add_login', later)
            self.assertFalse([b for t in run['turns'] for b in t.blocked if 'sign-in' in b], later)
            spec = next(t.reply for t in run['turns'] if t.gate == 'spec')
            self.assertIn('ביקשתם כניסה לבעל העסק', spec, later)

    def test_bl4_an_admin_sentence_in_the_request_keeps_main_behaviour(self):
        text = STUDIO.replace('עמודים:\n', 'כניסה למנהל בלבד, הלקוחות לא מתחברים.\n\nעמודים:\n')
        brief = brief_of(converse(text, turns=1, approve=False))
        self.assertEqual(brief.fields['access_scope']['value'], 'add_login')
        self.assertNotIn('admin_requested', brief.assets[lead.KEY].get('defaults', {}))

    def test_bl5_a_natural_owner_sign_in_reply_is_said_too(self):
        for reply in ('אני רוצה כניסה לבעל העסק.', 'כן, אני רוצה כניסה לבעל העסק.', 'רק אני אתחבר כדי לראות את הפניות.'):
            run = converse(STUDIO, lines=(reply,), turns=10)
            self.assertTrue(run['approved'] is not None, reply)
            self.assertNotEqual((brief_of(run).fields.get('access_scope') or {}).get('value'), 'add_login', reply)
            spec = next(t.reply for t in run['turns'] if t.gate == 'spec')
            self.assertIn('ביקשתם כניסה לבעל העסק', spec, reply)

    def test_bl5_the_promise_of_the_default_line_is_kept_by_the_reader(self):
        self.assertIsNone(lead.owner_signin_request(STUDIO))
        self.assertIn('האתר ייבנה בלי כניסה', lead.ADMIN_REQUEST_HE)
        self.assertIn('is built with no sign-in', lead.ADMIN_REQUEST_EN)

    def test_v2_an_admin_sentence_in_the_request_is_not_a_later_reply(self):
        from omni_prod import discovery as d
        from omni_prod.conversation.supervisor import ConversationSupervisor as CS
        brief = d.start(STUDIO.replace('עמודים:\n', 'כניסה למנהל בלבד, הלקוחות לא מתחברים.\n\nעמודים:\n'), d.GUIDED)
        brief.assets[lead.KEY] = {}
        brief.fields['access_scope'] = {'value': lead.ACCESS_DEFAULT, 'source': 'default', 'question_id': 'access_scope', 'confidence': 'declared_default'}
        CS._lead_explicit(brief, '')
        self.assertNotIn('admin_requested', brief.assets[lead.KEY].get('defaults', {}))

    def test_q3_a_customers_own_access_answer_is_never_overwritten(self):
        from omni_prod import discovery as d
        from omni_prod.conversation.supervisor import ConversationSupervisor as CS
        brief = d.start(STUDIO, d.GUIDED)
        brief.assets[lead.KEY] = {}
        brief.fields['access_scope'] = {'value': 'no_personal', 'source': 'answer', 'question_id': 'access_scope', 'confidence': 'confirmed'}
        CS._lead_explicit(brief, 'כניסה למנהל בלבד.')
        self.assertEqual(brief.fields['access_scope']['value'], 'no_personal')

    def test_q7_the_no_storage_cue_is_the_forms_own_submissions_only(self):
        for text in ('אנחנו לא שומרים על סגנון אחד.', 'הפרויקטים נשלחים במייל ללקוח.', 'התמונות נשמרות בגלריה.'):
            self.assertIsNone(lead._NO_STORE.search(text), text)
        for text in ('הטופס רק שולח מייל.', 'הפניות נשלחות אליי במייל.', 'בלי מסד נתונים.'):
            self.assertIsNotNone(lead._NO_STORE.search(text), text)


    def test_sf4_ordinary_words_of_a_design_brief_are_no_cue(self):
        for extra in ('אנחנו עובדים הרבה עם פאנלים מעץ.', 'מי שיכנס לאתר יראה עבודות.', 'השמש תיכנס לחלונות.', 'להיכנס לפרטים של כל פרויקט.',
                      'מהאזור שלהם מגיעים לקוחות.', 'הסטודיו מוכר מאוד בחיפה והאזור שלה.', 'צבע ביט? לא.', 'שובר מתנה מהעירייה.', 'נמכור לכם את החלום.'):
            self.assertEqual(sorted(ex(STUDIO + '\n\n' + extra)), ['accounts', 'payments', 'signin'], extra)
        self.assertIsNotNone(lead.explicit_form_fields(STUDIO + '\n\nהפרויקטים נשלחים במייל ללקוח.'))

    def test_sf5_a_site_managed_by_the_owner_and_things_for_sale(self):
        self.assertNotIn('signin', ex(STUDIO + '\n\nאני אנהל את האתר בעצמי ממסך ניהול.'))
        self.assertNotIn('payments', ex(STUDIO + '\n\nרוצים למכור מוצרים באתר.'))


class N7TheOrchestratorsReview(unittest.TestCase):
    """Review of d9bc3f79 by the orchestrator: BL1 a withdrawal is remembered, BL2 a later admin sentence undoes the stamp and the
    default, SF1 the paraphrases, SF2 "no storage", SF3 two surviving mutants."""

    @staticmethod
    def _turns(*messages, audience=False):
        from omni_prod import discovery as d
        from omni_prod.conversation.supervisor import ConversationSupervisor as CS
        brief = d.start(STUDIO, d.GUIDED)
        brief.assets[lead.KEY] = {}
        if audience:
            brief.fields['audience'] = {'value': 'public', 'source': 'answer', 'question_id': 'audience', 'confidence': 'confirmed'}
        for m in messages:
            CS._lead_explicit(brief, m)
        return brief

    def test_bl1_a_withdrawn_exclusion_is_not_stamped_again_on_the_next_turn(self):
        brief = self._turns('', 'תיקון: יש הרשמה ללקוחות עם סיסמה, וכל לקוח נכנס לאיזור אישי.', 'שם העסק: סטודיו אופק')
        self.assertNotEqual((brief.fields.get('login') or {}).get('explicit'), LOGIN_BULLET)
        self.assertNotIn('admin_login', brief.assets[lead.KEY]['defaults'])
        self.assertNotIn('no_signin', brief.assets[lead.KEY]['fields'])
        self.assertIn('signin', brief.assets[lead.KEY]['withdrawn'])

    def test_bl2_a_later_admin_sentence_undoes_the_stamp_and_the_default(self):
        brief = self._turns('', 'כניסה למנהל בלבד.', 'שם העסק: סטודיו אופק', audience=True)
        self.assertNotEqual((brief.fields.get('login') or {}).get('explicit'), LOGIN_BULLET)
        self.assertNotIn('admin_login', brief.assets[lead.KEY]['defaults'])
        self.assertIn('admin_requested', brief.assets[lead.KEY]['defaults'])         # remembered on the next turn too
        self.assertNotEqual((brief.fields.get('access_scope') or {}).get('value'), 'add_login')
        self.assertFalse(any('כתבתם שלקוחות לא מתחברים' in x for x in _lead_lines(brief, 'he')))

    def test_sf1_the_guard_knows_the_paraphrases(self):
        for extra in ('יהיה פורטל לקוחות עם המסמכים.', 'כל לקוח יקבל קוד גישה.', 'אזור לקוחות עם המסמכים.', 'There will be a customer portal.',
                      'Clients get a private area.', 'לקוחות קבועים ייכנסו לאזור שלהם.', 'אני רוצה פאנל ניהול.', 'I want an admin panel.',
                      'רק אני אתחבר לאתר.', 'כניסה למנהל בלבד.'):
            self.assertNotIn('signin', ex(STUDIO + '\n\n' + extra), extra)
        for extra in ('נמכור קורסים.', 'הלקוחות ישלמו מקדמה בביט.', 'Customers can buy gift cards online.'):
            self.assertNotIn('payments', ex(STUDIO + '\n\n' + extra), extra)

    def test_sf2_a_form_that_only_sends_an_email_keeps_nothing(self):
        for extra in ('הטופס רק שולח מייל, בלי מסד נתונים.', 'Submissions are emailed to me, nothing is stored.'):
            self.assertIsNone(lead.explicit_form_fields(STUDIO + '\n\n' + extra), extra)

    def test_sf3_a_bare_no_sign_in_gets_no_customers_only_default_on_the_supervisor(self):
        text = STUDIO.replace(LOGIN_BULLET, 'אין התחברות')
        self.assertIn('אין התחברות.', text)
        brief = brief_of(converse(text, turns=1, approve=False))
        self.assertNotIn('admin_login', brief.assets[lead.KEY].get('defaults', {}))
        self.assertFalse(any('כתבתם שלקוחות לא מתחברים' in x for x in _lead_lines(brief, 'he')))

    def test_sf3_a_struck_line_elsewhere_in_the_list_takes_the_whole_list_back(self):
        self.assertEqual(ex(f'{HEAD}\n- אין תשלומים ואין חנות.\n- ~~אין הרשמה~~\n'), {})


class N3TheFormsFields(unittest.TestCase):
    LINE = 'יצירת קשר: טופס עם שם, טלפון והודעה בלבד, וכפתור וואטסאפ.'
    LIMIT = f'{HEAD}\n- הטופס לא אוסף שום מידע מעבר לשם, לטלפון ולהודעה.\n'

    def test_each_one_alone_settles_with_its_own_fields(self):
        self.assertEqual(lead.explicit_form_fields(self.LINE)[0], ['שם', 'טלפון', 'הודעה'])
        self.assertEqual(lead.explicit_form_fields(self.LIMIT)[0], ['שם', 'טלפון', 'הודעה'])
        self.assertEqual(lead.explicit_form_fields('יצירת קשר: טופס עם שם ומייל.')[0], ['שם', 'מייל'])

    def test_two_statements_that_differ_settle_nothing(self):
        self.assertIsNone(lead.explicit_form_fields(self.LINE + '\n\n' + f'{HEAD}\n- הטופס לא אוסף שום מידע מעבר לשם ולטלפון.\n'))

    def test_a_name_alone_or_no_way_to_reach_the_person_is_no_personal_data(self):
        for text in ('יצירת קשר: טופס עם שם והודעה בלבד.', 'יצירת קשר: טופס עם שם.', f'{HEAD}\n- הטופס לא אוסף שום מידע מעבר לשם.\n'):
            self.assertIsNone(lead.explicit_form_fields(text), text)

    def test_a_text_that_says_the_site_keeps_nothing_is_not_overridden(self):
        for extra in ('האתר לא שומר פרטים אישיים.', 'אנחנו לא שומרים שום פרטים של מבקרים.', 'No personal data is stored on the site.'):
            self.assertIsNone(lead.explicit_form_fields(self.LINE + '\n\n' + extra), extra)

    def test_the_context_of_the_line_is_read_but_a_neighbouring_negation_is_not_a_cue(self):
        self.assertIsNotNone(lead.explicit_form_fields('בלי אנימציות כבדות.\n\n' + self.LINE + '\n\nהטלפון הוא של העסק ולא של לקוחות.'))
        for text in ('לדוגמה, כך כתב לקוח אחר:\n\n' + self.LINE, self.LINE + '\n\nלא, סתם, תשכח מזה.', 'האתר הנוכחי שלנו:\n\n' + self.LINE,
                     'אם נחליט על כך: ' + self.LINE, 'האם ' + self.LINE):
            self.assertIsNone(lead.explicit_form_fields(text), text)

    def test_the_opener_less_sentence_of_main_is_unchanged(self):
        self.assertIsNone(lead.explicit_personal_data('יצירת קשר: טופס עם שם, טלפון והודעה בלבד.'))      # #767's reader still wants its opener


class N4ExamplePictures(unittest.TestCase):
    SENT = 'תמונות הפרויקטים יהיו דוגמאות שתיצרו, ואני אחליף אותן בתמונות אמיתיות בהמשך.'

    def test_the_sentence_with_a_count(self):
        self.assertEqual(len(lead.example_pictures('תיק עבודות: שישה פרויקטים.\n' + self.SENT)[0]), 6)
        self.assertEqual(len(lead.example_pictures('תיק עבודות: 4 פרויקטים.\n' + self.SENT)[0]), 4)

    def test_not_read(self):
        for name, text in {'no_count': self.SENT, 'one': '1 פרויקטים.\n' + self.SENT, 'a_condition': 'שישה פרויקטים.\nאם נרצה, ' + self.SENT,
                           'a_question': 'שישה פרויקטים.\nהאם ' + self.SENT, 'another_kind': 'שישה שירותים.\n' + self.SENT,
                           'too_many': '30 פרויקטים.\n' + self.SENT, 'competitor': 'באתר של המתחרה יש שישה פרויקטים.\n' + self.SENT}.items():
            self.assertIsNone(lead.example_pictures(text), name)


class N5MainIsUnchanged(unittest.TestCase):
    def test_the_flag_off_or_another_account_asks_as_main_does(self):
        for flag, account in ((None, OWNER_ACCOUNT_ID), ('0', OWNER_ACCOUNT_ID), ('owner', H.OTHER)):
            run = converse(STUDIO, flag=flag, account=account, turns=1, approve=False)
            asked = lead.shown_keys(run['metas'][0])
            self.assertIn('personal_data', asked, flag)
            self.assertIn('image_items', asked, flag)
            self.assertNotIn('מתוך הבקשה שלכם', run['turns'][0].reply)


if __name__ == '__main__':
    unittest.main()
