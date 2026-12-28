"""Owner 2026-12-06 (live production, 148aiv28.vercel.app): an Arabic brief got an answer that began in Arabic and went on in Hebrew,
every card was Hebrew, and an English brief got an English chat with Hebrew cards. Root cause: the turn took its language from the
screen's picker (default Hebrew) before it read the customer's words; the text-only fallback counted Arabic as Hebrew; and the
conversation's tables had no Arabic at all (warehouse 146).

Required: the whole conversation (the bot's words AND the cards, chips and choices the turn carries) is in the language the
customer wrote: he, ar or en. Where the site itself cannot match (an Arabic site is warehouse 129, parked) the chat says so in the
customer's language.

Real path: the production ConversationSupervisor with the agent on and no model; the Turn payloads as the route sends them."""
import json
import os
import re
import string
import unittest
from pathlib import Path
from unittest import mock

from omni_prod import discovery as d
from omni_prod.conversation import arabic as AR
from omni_prod.conversation import language as L
from omni_prod.conversation import supervisor as S
from omni_prod.conversation.store import MemoryConversationStore
from omni_prod.conversation.supervisor import ConversationSupervisor
from omni_prod.discovery_ar import AR as CATALOG_AR
from omni_prod.intake import conversation_agent as A
from tests.test_conversation_os import MemoryBriefs

ROOT = Path(__file__).resolve().parent.parent
HEBREW, ARABIC = re.compile('[֐-׿]'), re.compile('[؀-ۿ]')
BRIEFS = {
    'ar': 'أريد موقعًا لمخبز "فرن الحارة" في الناصرة، نبيع خبزًا ومعجنات وحلويات. الهاتف 050-123-4567.',
    'en': 'I need a website for my bakery "Corner Oven" in Haifa. We sell bread, pastries and cakes. Phone 050-123-4567.',
    'he': 'אני צריך אתר למאפייה "התנור של השכונה" בחיפה. אנחנו מוכרים לחם, מאפים ועוגות. טלפון 050-123-4567.',
}
ANSWERS = {'ar': ['1 لا 2 نعم', 'لا أعرف', 'نعم'], 'en': ['1 no 2 yes', "I don't know", 'yes'], 'he': ['1 לא 2 כן', 'לא יודע', 'כן']}


class TheLanguageIsTheCustomers(unittest.TestCase):
    def test_the_first_request_decides_not_the_picker(self):
        for lang, text in BRIEFS.items():
            for picker in ('he', 'en', 'ar', None):
                with self.subTest(lang=lang, picker=picker):
                    self.assertEqual(L.resolve(text, text, picker), lang)

    def test_a_short_reply_in_another_script_is_still_the_same_conversation(self):
        self.assertEqual(L.resolve(BRIEFS['ar'], 'כן', 'he'), 'ar')
        self.assertEqual(L.resolve(BRIEFS['he'], 'ok', 'en'), 'he')

    def test_a_later_message_in_another_script_never_flips_it(self):
        # "add an English version too" inside a Hebrew conversation is a request, not a new language for the chat
        self.assertEqual(L.resolve(BRIEFS['ar'], BRIEFS['he'], 'ar'), 'ar')
        self.assertEqual(L.resolve(BRIEFS['he'], 'add an English version too, and a weekly report', 'en'), 'he')

    def test_a_click_with_no_words_falls_back_to_the_picker_and_never_to_a_made_up_language(self):
        self.assertEqual(L.resolve(None, '', 'ar'), 'ar')
        self.assertEqual(L.resolve(None, '', 'fr'), 'he')            # not one of the three: Hebrew, as before
        self.assertEqual(L.resolve(None, '12345', None), 'he')


class EveryTurnIsInOneLanguage(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': '1'})
        p.start()
        self.addCleanup(p.stop)

    def conversation(self, lang, picker=None):
        briefs, store = MemoryBriefs(), MemoryConversationStore()
        sup = ConversationSupervisor(briefs=briefs, store=store, credits=10, context=lambda p: {})
        out = []
        for message in [BRIEFS[lang]] + ANSWERS[lang]:
            turn = sup.turn(project_id='p', account_id='a', message=message, lang=picker)
            out.append((message, turn, json.dumps(turn.to_dict(turn.language), ensure_ascii=False)))
        return out

    def test_arabic_brief_has_no_hebrew_anywhere(self):
        for message, turn, payload in self.conversation('ar'):
            with self.subTest(message=message):
                self.assertEqual(turn.language, 'ar')
                self.assertTrue(ARABIC.search(turn.reply), turn.reply)
                self.assertIsNone(HEBREW.search(payload), re.findall(r'.{0,25}[֐-׿]+.{0,25}', payload)[:3])

    def test_english_brief_has_no_hebrew_or_arabic_anywhere(self):
        for message, turn, payload in self.conversation('en'):
            with self.subTest(message=message):
                self.assertEqual(turn.language, 'en')
                self.assertIsNone(HEBREW.search(payload), re.findall(r'.{0,25}[֐-׿]+.{0,25}', payload)[:3])
                self.assertIsNone(ARABIC.search(payload))

    def test_hebrew_brief_stays_hebrew(self):
        for message, turn, payload in self.conversation('he'):
            with self.subTest(message=message):
                self.assertEqual(turn.language, 'he')
                self.assertIsNone(ARABIC.search(payload))

    def test_an_explicit_language_of_the_caller_still_wins(self):
        # the API contract is unchanged (an explicit `lang` is an instruction); it is the SCREEN that no longer sends its picker
        turn = self.conversation('he', picker='en')[0][1]
        self.assertEqual(turn.language, 'en')
        self.assertIsNone(HEBREW.search(turn.reply), turn.reply)

    def test_the_arabic_writer_is_told_honestly_that_the_site_will_be_hebrew_for_now(self):
        first = self.conversation('ar')[0][1].reply
        self.assertIn('بالعبرية', first)
        self.assertIn('غير متاحة بعد', first)

    def test_an_arabic_question_is_asked_once_not_again_at_the_end_of_the_reply(self):
        # the Arabic question mark ("؟") was not seen as a question, so the first question was appended a second time
        first = self.conversation('ar')[0][1].reply
        self.assertEqual(first.count(d.BY_ID['personal_data'].text('ar')), 1, first)

    def test_the_english_writer_is_not_given_a_hebrew_site(self):
        first = self.conversation('en')[0][1].reply
        self.assertIn('the site will be in English', first)
        self.assertNotIn('Hebrew', first)

    def test_arabic_yes_and_no_are_read_like_the_hebrew_ones(self):
        qs = [d.BY_ID['personal_data'], d.BY_ID['content_only']]
        self.assertEqual(A.read_answers(qs, '1 لا 2 نعم', 2), {'personal_data': 'no', 'content_only': 'yes'})
        self.assertEqual(A.read_answers(qs, '1.لا 2.نعم', 2), {'personal_data': 'no', 'content_only': 'yes'})
        self.assertEqual(A.read_answers([d.BY_ID['personal_data']], 'لا'), {'personal_data': 'no'})


class NothingIsMissingInArabic(unittest.TestCase):
    """Warehouse 146: the same keys and the same placeholders as the Hebrew tables."""

    @staticmethod
    def fields(text):
        return {f for _, f, _, _ in string.Formatter().parse(text) if f} if isinstance(text, str) else set()

    def test_every_hebrew_text_has_its_arabic_twin_with_the_same_placeholders(self):
        he = S._TXT['he']
        self.assertEqual(set(he) - set(AR.TXT), set())
        self.assertEqual(set(AR.TXT) - set(he), set())
        for key, text in he.items():
            if isinstance(text, str):
                with self.subTest(key=key):
                    self.assertEqual(self.fields(AR.TXT[key]), self.fields(text))
        self.assertEqual(AR.TXT['images'](1), 'صورة واحدة')
        self.assertEqual(AR.TXT['images'](5), '5 صور')

    def test_the_small_tables_are_complete(self):
        self.assertEqual(set(S.SHORT['he']) - set(S.SHORT['ar']), set())
        for table in (S.PLAIN_CHOICE, S.PLAIN_DELEGATED):
            for field_, values in table['he'].items():
                self.assertEqual(set(values) - set(table['ar'].get(field_, {})), set(), field_)
        self.assertEqual(set(A.CONFIRM) - set(A.CONFIRM_AR), set())
        for field_, values in A.CONFIRM.items():
            self.assertEqual(set(values) - set(A.CONFIRM_AR[field_]), set(), field_)
        for table in (A.COLOUR_QUESTION, A.SUBJECT_QUESTION):
            self.assertIn('ar', table)

    def test_every_question_and_option_of_the_catalog_is_in_arabic(self):
        for q in list(d.QUESTIONS) + list(d.IMAGE_QUESTIONS) + [d.WHO_SIGNS_IN]:
            with self.subTest(question=q.id):
                self.assertIn(q.id, CATALOG_AR)
                self.assertTrue(q.text('ar') and q.why('ar'))
                for o in q.options:
                    self.assertTrue(q.label(o, 'ar'))
        self.assertEqual(set(CATALOG_AR) - {q.id for q in list(d.QUESTIONS) + list(d.IMAGE_QUESTIONS) + [d.WHO_SIGNS_IN]}, set())

    def test_no_arabic_text_carries_a_hebrew_letter(self):
        texts = [v for v in AR.TXT.values() if isinstance(v, str)] + list(AR.SHORT.values())
        for t in (S.PLAIN_CHOICE['ar'], S.PLAIN_DELEGATED['ar'], A.CONFIRM_AR, CATALOG_AR):
            texts.append(json.dumps(t, ensure_ascii=False))
        for t in texts:
            self.assertIsNone(HEBREW.search(t), t)

    def test_a_missing_arabic_entry_is_an_error_never_a_hebrew_sentence(self):
        ghost = d.Question('ghost', 'ghost', 'purpose', 'שאלה', 'Question', 'סיבה', 'Reason')
        with self.assertRaises(KeyError):
            ghost.text('ar')


class TheScreenFollowsTheConversation(unittest.TestCase):
    """The route and the screen (read from source: importing the app needs its whole web stack, as in test_conversation_history)."""

    def test_the_view_names_the_language_and_computes_it_from_the_brief(self):
        src = (ROOT / 'omni_prod' / 'investor_app.py').read_text(encoding='utf-8')
        view = src[src.index('def _conversation_view'):src.index('def _intake_mode')]
        self.assertIn("lang = conversation_language.of_conversation(store.messages_for(project_id, limit=500), '', lang)", view)
        self.assertIn("'language': lang,", view)
        self.assertNotIn("lang or 'he'", src[src.index('def v28_conversation_turn'):src.index('# ---- direction sketches (S6.3)')])

    def test_the_screen_adopts_it_unless_the_customer_picked_a_language(self):
        js = (ROOT / 'omni_prod' / 'assets' / 'app.js').read_text(encoding='utf-8')
        body = js[js.index('function applyConversation(view)'):]
        body = body[:body.index('S.chat = keepLoadedOlder(view)')]
        self.assertIn('S.convLang = view.language in LANGS ? view.language : null;', body)
        self.assertIn('S.convLang !== S.lang && !S.langPicked', body)
        self.assertIn('S.langPicked = true;', js)

    def test_the_screen_never_sends_its_picker_as_the_conversations_language(self):
        js = (ROOT / 'omni_prod' / 'assets' / 'app.js').read_text(encoding='utf-8')
        for call in ("conversation?${convLangQuery()}", "`${convPath()}?${convLangQuery()}`", "`${(path || convPath)()}?${convLangQuery()}`",
                     "limit=100&${convLangQuery()}"):
            self.assertIn(call, js)
        self.assertNotIn("conversation?lang=${S.lang}", js)
        self.assertNotIn("convPath()}?lang=${S.lang}", js)
        self.assertIn("const convLangQuery = () => { const l = S.langPicked ? S.lang : S.convLang;", js)


MIXED = {
    'he': ['אתר לחברת TechNova Solutions בתל אביב. מייל info@technovasolutions.com, אתר קיים https://www.technovasolutions.co.il',
           'אתר למסעדה Burger Bar Tel Aviv, אינסטגרם @burgerbar_telaviv_official',
           'מייל info@technovasolutions.com', 'אתר https://www.technovasolutions.co.il'],
    'ar': ['موقع لشركة TechNova Solutions في تل أبيب. البريد info@technovasolutions.com والموقع الحالي https://www.technovasolutions.co.il',
           'موقع لمطعم Burger Bar Tel Aviv، انستغرام @burgerbar_telaviv_official',
           'بريد info@technovasolutions.com'],
}


class AnAddressOrABrandNameIsNotTheLanguage(unittest.TestCase):
    """Review 2026-12-06 (B1): the script with the most LETTERS decided, so a Hebrew brief with an e-mail, a URL, an @handle or an
    English brand became an English conversation and an English site."""

    def test_the_language_of_a_brief_that_mixes_scripts_is_the_one_it_is_written_in(self):
        for lang, texts in MIXED.items():
            for text in texts:
                with self.subTest(text=text[:30]):
                    self.assertEqual(L.of_text(text)[0], lang)
                    self.assertEqual(L.resolve(text, text, 'en'), lang)

    def test_a_real_turn_answers_a_mixed_brief_in_its_language(self):
        with mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': '1'}):
            for lang, texts in MIXED.items():
                for text in texts:
                    with self.subTest(text=text[:30]):
                        sup = ConversationSupervisor(briefs=MemoryBriefs(), store=MemoryConversationStore(), credits=10,
                                                     context=lambda p: {})
                        turn = sup.turn(project_id='p', account_id='a', message=text)
                        self.assertEqual(turn.language, lang)
                        self.assertIsNone((ARABIC if lang == 'he' else HEBREW).search(turn.reply), turn.reply)

    def test_a_hebrew_or_arabic_brief_full_of_english_brand_names_is_not_english(self):
        # review 2026-12-06 (S1): quotes, Capitalised Latin words and tokens with a digit are names, not the language
        cases = {
            'he': ['אתר למספרה Barber Shop Kings Cuts',
                   'מסעדה איטלקית Pasta Basta, Pizza Napoletana, Tiramisu',
                   'אתר לחנות סלולר: iPhone 15 Pro Max, Samsung Galaxy S24 Ultra, AirPods Pro, Apple Watch',
                   'דף נחיתה לקורס Python for Data Science',
                   'online shop for men women Nike Adidas Puma Reebok בגדי ספורט לכל המשפחה'],     # Latin first: no sentence frame, the names alone make it Hebrew
            'ar': ['موقع لمتجر هواتف: iPhone 15 Pro Max, Samsung Galaxy S24 Ultra, AirPods Pro'],
        }
        for lang, texts in cases.items():
            for text in texts:
                with self.subTest(text=text[:30]):
                    self.assertEqual(L.of_text(text)[0], lang)
                    self.assertEqual(L.resolve(text, text, 'en'), lang)

    def test_an_english_brief_quoting_a_hebrew_name_stays_english_in_every_kind_of_quote(self):
        for text in ['I need a website for my bakery "מאפיית השכונה"',
                     'Please build a site for my shop "חנות הפינה" with a gallery and contact form',
                     'We run a small bakery called “מאפיית הגליל” and want an online menu',
                     'Our cafe, «קפה הרצל», needs a booking page and opening hours',
                     'a landing page for my course "קורס פייתון למתחילים" with signup',
                     "my studio is called 'סטודיו הים' and I want a gallery"]:
            with self.subTest(text=text[:30]):
                self.assertEqual(L.of_text(text)[0], 'en')

    def test_an_english_text_made_only_of_names_is_still_english_and_apostrophes_are_not_quotes(self):
        for text in ('Hello', 'TechNova', 'iPhone 15'):
            self.assertEqual(L.of_text(text)[0], 'en', text)
        self.assertEqual(L.of_text("I don't know what isn't there yet, and it can't wait")[0], 'en')

    def test_an_english_brief_quoting_a_hebrew_name_stays_english_and_the_boundary_is_half(self):
        brief = 'I need a website for my bakery "מאפיית השכונה" in Haifa, we sell bread and cakes'
        self.assertEqual(L.of_text(brief)[0], 'en')
        self.assertEqual(L.resolve(brief, brief, 'he'), 'en')
        with mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': '1'}):
            sup = ConversationSupervisor(briefs=MemoryBriefs(), store=MemoryConversationStore(), credits=10, context=lambda p: {})
            self.assertEqual(sup.turn(project_id='p', account_id='a', message=brief).language, 'en')
        hebrew8 = 'אבגדהוזח'
        self.assertEqual(L.of_text('a' * 16 + ' ' + hebrew8)[0], 'he')          # exactly half as many Hebrew letters as Latin ones
        self.assertEqual(L.of_text('a' * 17 + ' ' + hebrew8)[0], 'en')       # Latin first: no Hebrew sentence frame (S1b) decides it
        self.assertEqual(L.of_text('אבגדהוז ' + 'a' * 3)[0], 'he')               # under 8 own letters: the larger script, here Hebrew

    def test_only_latin_letters_is_english_and_a_short_hebrew_word_is_hebrew(self):
        self.assertEqual(L.of_text('I need a site for TechNova')[0], 'en')
        self.assertEqual(L.of_text('שלום')[0], 'he')
        self.assertEqual(L.of_text('info@x.com https://x.co.il')[0], None)


class TheLanguageIsKeptWithTheConversation(unittest.TestCase):
    """N1 and B1 part 2 of the review: the language is stored on the customer's messages, not read again from a prompt that
    grows with Hebrew platform lines, and a choice of the customer is stored the same way and wins from then on."""

    def setUp(self):
        p = mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': '1'})
        p.start()
        self.addCleanup(p.stop)
        self.briefs, self.store = MemoryBriefs(), MemoryConversationStore()
        self.sup = ConversationSupervisor(briefs=self.briefs, store=self.store, credits=10, context=lambda p: {})

    def say(self, message, **kw):
        return self.sup.turn(project_id='p', account_id='a', message=message, **kw)

    def test_hebrew_lines_added_to_the_prompt_do_not_turn_an_english_conversation_hebrew(self):
        self.assertEqual(self.say(BRIEFS['en']).language, 'en')
        row = self.briefs.latest('p')
        row.brief.prompt += '\nשם העסק: התנור של השכונה\nטלפון ראשי: 050-123-4567\nכתובת: רחוב הרצל 5, חיפה'
        self.assertEqual(self.say('I do not know').language, 'en')

    def test_an_over_long_message_is_answered_in_the_stored_language_of_the_conversation(self):
        self.say(BRIEFS['he'])
        turn = self.say('I need much more ' * 5000)                          # English words, longer than the store keeps
        self.assertEqual(turn.intent, 'too_long')
        self.assertEqual(turn.language, 'he')

    def test_the_site_language_default_follows_the_conversation_not_the_growing_prompt(self):
        q = d.BY_ID['languages']
        hebrew_lines = BRIEFS['en'] + '\nשם העסק: התנור של השכונה\nטלפון ראשי: 050-123-4567\nכתובת: רחוב הרצל 5, חיפה'
        brief = d.Brief(hebrew_lines)
        token = d.CONVERSATION_LANG.set('en')
        try:
            self.assertEqual(d._recommended(q, brief, {}), 'en')
        finally:
            d.CONVERSATION_LANG.reset(token)
        token = d.CONVERSATION_LANG.set('he')
        try:
            self.assertEqual(d._recommended(q, d.Brief(BRIEFS['en']), {}), q.recommended)
        finally:
            d.CONVERSATION_LANG.reset(token)

    def test_picking_a_language_in_the_project_moves_a_default_site_language_never_a_stated_one(self):
        self.say(BRIEFS['en'])
        self.assertEqual(self.briefs.latest('p').brief.fields['languages']['value'], 'en')
        self.say('yes', lang='he')                                           # the customer picks Hebrew in the screen
        field = self.briefs.latest('p').brief.fields['languages']
        self.assertEqual((field['value'], field['source']), ('he', 'default'))     # the site follows, still only our default
        # a value the customer stated is not ours to move
        row = self.briefs.latest('p')
        row.brief.fields['languages'] = {'value': 'he_en', 'source': 'customer', 'question_id': 'languages', 'confidence': 'stated'}
        self.say('no', lang='en')
        self.assertEqual(self.briefs.latest('p').brief.fields['languages']['value'], 'he_en')

    HE_LINE = 'שפת האתר עודכנה לעברית. אפשר לשנות בכל שלב.'
    EN_LINE = 'The site language is now English. You can change it at any time.'

    def test_a_pick_that_moves_the_site_language_says_so_in_one_line_in_the_conversations_language(self):
        """S2a: the line appears only when the site language really changed."""
        self.say(BRIEFS['en'])
        moved = self.say('yes', lang='he')                                   # the default site language 'en' follows the pick
        self.assertIn(self.HE_LINE, moved.reply)
        self.assertEqual(moved.reply.count('שפת האתר עודכנה'), 1)
        self.assertEqual(self.store.messages[-1]['content'], moved.reply)    # the stored reply is the one the customer saw
        moved_back = self.say('no', lang='en')
        self.assertIn(self.EN_LINE, moved_back.reply)
        self.assertNotIn(self.HE_LINE, moved_back.reply)

    def test_no_site_language_line_when_the_pick_changed_nothing(self):
        self.say(BRIEFS['en'])
        self.say('yes', lang='he')
        same_pick = self.say('no', lang='he')                                # not a pick: the conversation is already Hebrew
        self.assertNotIn('שפת האתר עודכנה', same_pick.reply)
        plain = self.say('no')
        self.assertNotIn('שפת האתר עודכנה', plain.reply)
        self.assertNotIn('The site language is now', plain.reply)
        # a pick while the site language is the customer's own (stated) value: nothing moved, nothing said
        row = self.briefs.latest('p')
        row.brief.fields['languages'] = {'value': 'he_en', 'source': 'customer', 'question_id': 'languages', 'confidence': 'stated'}
        stated = self.say('no', lang='en')
        self.assertNotIn('The site language is now', stated.reply)

    def test_a_pick_together_with_words_that_keep_the_site_language_says_nothing(self):
        """S2d: the line follows the final value against the value before the pick."""
        self.say(BRIEFS['en'])
        self.assertEqual(self.briefs.latest('p').brief.fields['languages']['value'], 'en')
        turn = self.say('האתר צריך להיות באנגלית', lang='he')
        self.assertEqual(self.briefs.latest('p').brief.fields['languages']['value'], 'en')
        self.assertNotIn('שפת האתר עודכנה', turn.reply)
        self.assertNotIn('The site language is now', turn.reply)

    def test_a_pick_that_equals_the_site_language_says_nothing(self):
        self.say(BRIEFS['en'])                                               # the site default is 'en'
        self.assertEqual(self.briefs.latest('p').brief.fields['languages']['value'], 'en')
        self.say('yes', lang='he')                                           # conversation Hebrew, site he
        row = self.briefs.latest('p')
        self.assertEqual(row.brief.fields['languages']['value'], 'he')
        # pick English while the site language already is English: set it so, then pick
        row.brief.fields['languages'] = {**row.brief.fields['languages'], 'value': 'en'}
        quiet = self.say('no', lang='en')
        self.assertNotIn('The site language is now', quiet.reply)

    def test_english_briefs_written_with_capitals_stay_english(self):
        """S1a: a capital letter is not always a name."""
        for brief in ('My Bakery: Fresh Bread, Cakes And Coffee. Call Yossi, שלום',
                      'Website For The Neighborhood Bakery מאפיית השכונה',
                      'WEBSITE FOR MY BAKERY מאפיית השכונה',
                      'Landing Page For Our Startup. We Build AI Tools For Lawyers. Contact: Dana Cohen, דנה כהן מנכ"לית'):
            self.assertEqual(L.of_text(brief)[0], 'en', brief)
        self.assertEqual(L.of_text('Call Yossi. שלום')[0], 'en')              # Hebrew under 8 letters after the names: Latin stays
        self.assertEqual(L.of_text('שלום iPhone15 S24')[0], 'en')            # the names go, 4 Hebrew letters are under the minimum: the plain count decides
        self.assertEqual(L.of_text('Wwwwwwwwwwwwwwwwww aaaa אבגדהוזח')[0], 'en')   # the first word of a sentence is no name: its letters count
        self.assertEqual(L.of_text('I want a site for my bakery מאפיית השכונה בחיפה')[0], 'he')   # "I" and a first word are no names, the Hebrew share is real

    def test_a_hebrew_or_arabic_sentence_frame_decides_the_language(self):
        """S1b: the first word made of letters is Hebrew and there are at least 6 Hebrew letters."""
        for brief in ('דף נחיתה לקורס online marketing for small business owners',
                      'אתר לחנות בגדים: t-shirts, jeans, jackets, shoes and accessories for men and women',
                      'אתר ל-pizza place שלי'):
            self.assertEqual(L.of_text(brief)[0], 'he', brief)
        self.assertEqual(L.of_text('موقع لمتجر online marketing for small business owners and shops')[0], 'ar')
        for brief in ('I need a website for my bakery "מאפיית השכונה" in Haifa, we sell bread and cakes',
                      'שלום, I want a website for my bakery in Tel Aviv with online ordering'):
            self.assertEqual(L.of_text(brief)[0], 'en', brief)

    def test_the_language_is_stored_on_the_customers_messages(self):
        self.say(BRIEFS['ar'])
        stored = [(m['interpretation'] or {}).get('conv_lang') for m in self.store.messages if m['role'] == 'customer']
        self.assertEqual(stored, ['ar'])

    def test_picking_hebrew_after_english_was_detected_makes_the_next_turn_hebrew_and_stays(self):
        self.assertEqual(self.say(BRIEFS['en']).language, 'en')
        self.assertEqual(self.say('yes', lang='he').language, 'he')          # the customer's pick, sent as the explicit lang
        later = self.say('no')                                                 # nothing sent: the stored choice, not a new detection
        self.assertEqual(later.language, 'he')
        self.assertTrue(HEBREW.search(later.reply), later.reply)
        # warehouse 122, fourth review S3: the turn of the pick itself reaches Questioner.next with the agent on, and asks in Hebrew
        # (the language of the first message was English: the next question must not come back in it)
        said = [m for m in self.store.messages_for('p', limit=500) if m['role'] in ('customer', 'assistant')]
        reply_to_pick = next(x['content'] for prev, x in zip(said, said[1:]) if prev['role'] == 'customer' and prev['content'] == 'yes' and x['role'] == 'assistant')
        self.assertIsNone(re.search('[A-Za-z]{3,}', reply_to_pick), reply_to_pick)

    def test_the_view_route_reports_the_stored_choice(self):
        self.say(BRIEFS['en'])
        self.say('yes', lang='ar')
        self.assertEqual(L.of_conversation(self.store.messages_for('p', limit=500), '', None), 'ar')

    def test_a_question_is_asked_in_the_conversations_language_not_in_that_of_the_last_replies(self):
        from omni_prod.intake.gaps import Questioner, Spec
        spec = Spec('web_app', [])
        spec.hear('אני רוצה אפליקציה לניהול תורים במספרה')
        spec.hear('I like TechNova Solutions and their e-mail info@technovasolutions.com, https://technovasolutions.co.il')
        q = Questioner(None).next(spec, lang='he')
        self.assertEqual(q.language, 'he')
        self.assertIsNone(re.search('[A-Za-z]{3,}', q.text), q.text)
        # without a caller's language: the first message's, never that of the last two (which are Latin here)
        self.assertEqual(Questioner(None).next(spec).language, 'he')


class ThePickerIsTheCustomersWord(unittest.TestCase):
    """B1 part 2: the real convLangQuery and the real change handler of the picker, executed under node."""

    def run_js(self, body):
        import shutil
        import subprocess
        assert shutil.which('node'), 'node is required to execute app.js (a missing node fails this test)'
        js = (ROOT / 'omni_prod' / 'assets' / 'app.js').read_text(encoding='utf-8')
        line = js[js.index('const convLangQuery'):].split('\n', 1)[0]
        handler = re.search(r"\$\('langBtn'\)\.addEventListener\('change', e => (\{.*\})\);", js).group(1)
        src = ("const LANGS = {he: 1, ar: 1, en: 1}; const store = {}; const localStorage = {setItem: (k, v) => { store[k] = v; }};\n"
               "const applyLang = () => {};\nconst S = {lang: 'he', langPicked: false, convLang: 'en'};\n" + line + "\n"
               f"const pick = v => (e => {handler})({{target: {{value: v}}}});\n" + body)
        out = subprocess.run(['node', '-e', src], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout.strip()

    def test_without_a_pick_the_screen_repeats_what_the_server_detected(self):
        self.assertEqual(self.run_js('console.log(convLangQuery())'), 'lang=en')

    def test_picking_hebrew_after_english_was_detected_sends_hebrew(self):
        self.assertEqual(self.run_js("pick('he'); console.log(convLangQuery())"), 'lang=he')

    def test_a_choice_saved_by_an_earlier_visit_sets_the_screen_only_never_a_conversation(self):
        js = (ROOT / 'omni_prod' / 'assets' / 'app.js').read_text(encoding='utf-8')
        self.assertNotIn("langPicked: localStorage", js)
        self.assertRegex(js, r"langPicked: false,")
        self.assertIn('S.langPicked = false; S.pick = null;', js)            # a pick belongs to the project that was open
        # saved 'he' (S.lang) and no pick: the screen sends nothing for a new conversation, or what the server detected
        self.assertEqual(self.run_js("S.convLang = null; console.log(JSON.stringify(convLangQuery()))"), '""')
        self.assertEqual(self.run_js("S.convLang = 'ar'; console.log(convLangQuery())"), 'lang=ar')
        self.assertEqual(self.run_js("S.langPicked = true; S.lang = 'ar'; console.log(convLangQuery())"), 'lang=ar')

    def test_a_saved_hebrew_choice_and_an_arabic_first_message_make_an_arabic_conversation(self):
        # what the screen sends for a new conversation when 'he' was saved: no lang at all (test above), so the server reads the words
        with mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': '1'}):
            sup = ConversationSupervisor(briefs=MemoryBriefs(), store=MemoryConversationStore(), credits=10, context=lambda p: {})
            turn = sup.turn(project_id='p', account_id='a', message=BRIEFS['ar'], lang=None)
        self.assertEqual(turn.language, 'ar')
        self.assertTrue(ARABIC.search(turn.reply))
