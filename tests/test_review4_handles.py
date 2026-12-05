"""Round 6 of the review of #647 (2026-12-04, lead decision): free text is never interpreted.

A template sample handle ("[@kala.jaffa]") the customer did not confirm is NEVER shipped: the build shows no handle and no
link for its network, and gate 1 says so. ONE explicit form confirms a handle: a network label followed by a handle
("instagram: @x", "אינסטגרם: @x", "tiktok @x") or a profile URL on a known host (URL-decoded), in a customer message AFTER
the gate-1 message that showed the sample (the stored assistant message carries interpretation.gate1_samples); the latest
one wins. A bare token, a bare @x, a token in a sentence, the request and anything before gate 1 are never read. The handles
are a pure function of the stored messages, so a replay or a non-answer changes nothing (no fingerprint change: an approval
with an open sample stays valid). The page check blocks any link to the network and any visible "@handle" text, after NFKC
and with zero-width marks removed.
S-3: a bare sample ("אינסטגרם [kala.jaffa]") matches a page only as "@x" or as a profile URL, never as a plain word; platform
     names and placeholder words ("[Instagram]", "[here]", "[link]") are no sample.
S-4: a bracket with a label or two handles ("[@a / @b]") gives every handle, and "[@ x]" is one.
N-1: link targets are URL-decoded (%40), src= and action= are read, every host of a network counts (instagr.am).
N-2: JSON-LD sameAs / url and an onclick target are read by the page check; class=, alt= are not."""
import json
import os
import sys
import unittest

from omni_prod import discovery as d
from omni_prod.fact_canon import (HANDLE_SLOTS_LINE, _handle_is_given, _network_word, _handle_slot_list, handle_slot_phrases, build_canon, gate_view, handle_slots, page_links_network, page_shows_any_handle,
                                  own_request_handles, page_shows_handle, read_explicit_handles, sample_handles, unconfirmed_networks)
from omni_prod.skills_runtime import _invented_contact

PROMPT = 'אתר תדמית לבית קפה ביפו. טלפון 03-5551234. אינסטגרם [@kala.jaffa].'
TWO = 'אתר תדמית לבית קפה ביפו. טלפון 03-5551234. אינסטגרם [@a_one]. פייסבוק [@b_two].'
PAGE = '<html><body><h1>קפה</h1><p>03-5551234</p>{}</body></html>'
LINK = '<a href="https://instagram.com/kala.jaffa">@kala.jaffa</a>'
GATE = {'role': 'assistant', 'content': 'הנה המפרט', 'interpretation': {d.GATE1_SAMPLES: ['kala.jaffa']}}


def cust(text):
    return {'role': 'customer', 'content': text}


def gate(*samples):
    return {'role': 'assistant', 'content': 'הנה המפרט', 'interpretation': {d.GATE1_SAMPLES: list(samples)}}


def brief_after(*replies, prompt=PROMPT, samples=('kala.jaffa',), before=()):
    """The stored conversation: the request, [messages before gate 1], the gate-1 message that showed the samples, then each
    reply. The brief reads it the way the supervisor does (_collected): note_customer_texts and note_handle_answers."""
    b = d.Brief(prompt=prompt)
    msgs = [cust(prompt)] + [cust(x) for x in before] + [gate(*samples)] + [cust(x) for x in replies]
    d.note_customer_texts(b, d.customer_messages(msgs))
    d.note_handle_answers(b, msgs)
    b.messages = msgs                        # for the tests that replay
    return b


def handles_of(b):
    return (b.assets.get('facts') or {}).get('handles') or []


def readers(b, body=LINK):
    """(the brief line is there, the gate asks, the page problems about a handle) -- the three readers of one text."""
    req = b.prompt + '\n' + d.requirements_text(b)
    line = any(l.startswith(HANDLE_SLOTS_LINE) for l in req.splitlines())
    gate_asks = any('לא נציג באתר' in l for l in d.gate_canon(b)['lines'])
    found = _invented_contact({'index.html': PAGE.format(body)}, {'request': req, 'canon': build_canon(req)})
    return line, gate_asks, [f.problem for f in found if 'handle' in f.problem or 'template sample' in f.problem]


class TheDefaultIsRemoval(unittest.TestCase):
    """A sample the customer did not confirm is never shipped, and nothing has to be asked or parsed for that."""

    def test_an_unconfirmed_sample_is_open_in_the_brief_the_gate_and_the_page(self):
        line, gate_asks, page = readers(brief_after())
        self.assertEqual((line, gate_asks, len(page)), (True, True, 1))

    def test_every_form_of_the_sample_on_the_page_is_blocked(self):
        b = brief_after()
        for body in (LINK, '<a href="https://instagram.com/someone_else">i</a>', '<a href="https://instagr.am/cafe_best">i</a>',
                     '<iframe src="https://www.instagram.com/cafe_best/embed"></iframe>', '<p>@kala.jaffa</p>',
                     '<p>עקבו אחרינו באינסטגרם: @cafe_best</p>', '<p>@kala\u200b.jaffa</p>', '<p>＠kala.jaffa</p>',
                     '<p>@\u200fkala.jaffa</p>', '<p>@cafe_best\u200b</p>', '<p>@ｋａｌａ.jaffa</p>'):
            self.assertTrue(readers(b, body)[2], body)

    def test_a_page_without_the_network_or_a_handle_passes(self):
        b = brief_after()
        for body in ('', '<p>בלי רשתות</p>', '<a href="https://www.facebook.com/kala">fb</a>', '<a href="mailto:info@kala.co.il">m</a>',
                     '<p>info@kala.co.il</p>'):
            self.assertEqual(readers(b, body)[2], [], body)

    def test_the_gate_says_what_will_happen_in_both_languages(self):
        b = brief_after()
        lines = d.gate_canon(b, 'he')['lines'] + d.gate_canon(b, 'en')['lines']
        self.assertTrue(any('לא נציג באתר את הדוגמה [@kala.jaffa]' in l and 'אינסטגרם: @' in l for l in lines))
        self.assertTrue(any("We won't show the sample [@kala.jaffa]" in l and 'instagram: @yours' in l for l in lines))

    def test_a_sentence_about_later_or_never_is_not_a_removal_or_a_handle(self):
        for msg in ("not yet, I'll send it later", 'אין לי את זה כרגע, אשלח אחר כך', 'no', 'אין', 'תורידו את זה', 'later'):
            b = brief_after(msg)
            self.assertEqual(handles_of(b), [], msg)
            self.assertEqual(readers(b)[:2], (True, True), msg)


class OnlyAnExplicitFormConfirms(unittest.TestCase):
    def test_label_and_handle_or_a_profile_url_confirm_it_in_every_reader(self):
        for msg in ('instagram: @kala.jaffa', 'אינסטגרם: @kala.jaffa', 'INSTAGRAM: kala.jaffa', 'insta @kala.jaffa', 'ig: @kala.jaffa.',
                    'instagram.com/kala.jaffa', 'm.instagram.com/kala.jaffa', 'https://www.instagram.com/kala.jaffa?igsh=MXZ',
                    'HTTPS://Instagram.com/Kala.Jaffa/', 'https://instagr.am/kala.jaffa', 'https://instagram.com/%40kala.jaffa'):
            b = brief_after(msg)
            self.assertEqual(readers(b), (False, False, []), msg)
            self.assertEqual([e['kind'] for e in handles_of(b)], ['given'], msg)

    def test_the_answer_is_recorded_and_shown(self):
        b = brief_after('אינסטגרם: @cafe_kala')
        [e] = handles_of(b)
        self.assertEqual({k: v for k, v in e.items()},
                         {'sample': 'kala.jaffa', 'kind': 'given', 'value': '@cafe_kala', 'network': 'instagram'})
        self.assertIn("Social handle answer: kala.jaffa => given @cafe_kala (instagram)", d.requirements_text(b))
        shown = [l for l in d.gate_canon(b)['lines'] if '@cafe_kala' in l]
        self.assertEqual(len(shown), 1)
        self.assertIn('אינסטגרם', shown[0])
        self.assertEqual(readers(b, '<a href="https://instagram.com/cafe_kala">@cafe_kala</a>'), (False, False, []))
        self.assertTrue(readers(b, LINK)[2])                 # the sample itself stays off the page

    def test_the_gate_lines_in_english(self):
        text = PROMPT + '\nSocial handle answer: kala.jaffa => given @cafe_kala (instagram). x'
        view = gate_view(text, customer_text=text, lang='en')
        self.assertTrue(any('We recorded your answer: @cafe_kala' in l for l in view['lines']))

    def test_a_facebook_profile_php_is_kept_as_the_full_url(self):
        b = brief_after('https://www.facebook.com/profile.php?id=100012345678901', prompt='אתר. פייסבוק [@kalafb]. טלפון 03-5551234.',
                        samples=('kalafb',))
        self.assertEqual(handles_of(b)[0]['value'], 'https://www.facebook.com/profile.php?id=100012345678901')

    def test_a_post_or_reel_url_is_no_profile(self):
        for msg in ('https://www.instagram.com/p/Cxyz123/', 'instagram.com/reel/abc', 'instagram.com/explore/tags/x'):
            self.assertEqual(handles_of(brief_after(msg)), [], msg)

    def test_nothing_without_a_label_is_read(self):
        for msg in ('Kala_Cafe', 'kala.cafe', 'Cafe2024', '@realcafe', 'Navy', 'בסגנון של @starbucks', 'Great, thanks', 'שם העסק: Kala',
                    'האינסטגרם שלנו הוא @realcafe', 'האינסטגרם שלנו realcafe', 'Instagram הוא @realcafe', 'kala.jaffa',
                    'אין לנו בעיה, הנה @realcafe', "don't remove it, it's @realcafe", 'בלי מוזיקה ברקע', '052-7654321',
                    'instagram: not yet', 'אינסטגרם: אין', 'instagram'):
            b = brief_after(msg)
            self.assertEqual(handles_of(b), [], msg)
            self.assertEqual(readers(b)[:2], (True, True), msg)

    def test_the_intake_answers_before_gate_1_are_not_handles(self):
        """Round 6, B-1: the name, colour and font the intake asks for come BEFORE gate 1."""
        for msg in ('Kala_Cafe', 'kala.cafe', 'Sunset_Blue', 'Open_Sans', 'instagram: @pre_gate'):
            b = brief_after(before=(msg,))
            self.assertEqual(handles_of(b), [], msg)
            self.assertEqual(readers(b)[:2], (True, True), msg)


class TheRecordIsGateOne(unittest.TestCase):
    """Round 6, B-1 and B-2: a reply counts only after the stored gate-1 message that showed the sample."""

    def msgs(self, *items):
        return [cust(PROMPT)] + list(items)

    def test_no_gate_message_means_nothing_is_read(self):
        b = d.Brief(prompt=PROMPT)
        self.assertFalse(d.note_handle_answers(b, self.msgs(cust('instagram: @x_one'))))
        self.assertEqual(handles_of(b), [])

    def test_a_gate_message_without_samples_opens_nothing(self):
        b = d.Brief(prompt=PROMPT)
        shown = {'role': 'assistant', 'content': 'x', 'interpretation': {'intent': 'summary'}}
        self.assertFalse(d.note_handle_answers(b, self.msgs(shown, cust('instagram: @x_one'))))

    def test_messages_before_the_gate_message_are_never_read_on_replay(self):
        b = d.Brief(prompt=PROMPT)
        msgs = self.msgs(cust('instagram: @early'), gate('kala.jaffa'))
        self.assertFalse(d.note_handle_answers(b, msgs))
        msgs2 = msgs + [cust('instagram: @late')]
        self.assertTrue(d.note_handle_answers(b, msgs2))
        self.assertEqual([e['value'] for e in handles_of(b)], ['@late'])
        self.assertFalse(d.note_handle_answers(b, msgs2))

    def test_a_change_request_that_adds_a_sample_opens_a_new_record(self):
        prompt2 = PROMPT + ' טיקטוק [@tt_one]'
        b = d.Brief(prompt=prompt2)
        old = [cust(PROMPT), gate('kala.jaffa'), cust('instagram: @x_one'), cust('tiktok: @tt_early')]
        d.note_handle_answers(b, old)
        self.assertEqual([e['sample'] for e in handles_of(b)], ['kala.jaffa'])          # tiktok was not shown yet: not read
        new = old + [gate('kala.jaffa', 'tt_one'), cust('tiktok: @tt_real')]
        self.assertTrue(d.note_handle_answers(b, new))
        self.assertEqual({e['sample']: e['value'] for e in handles_of(b)}, {'kala.jaffa': '@x_one', 'tt_one': '@tt_real'})
        self.assertFalse(d.note_handle_answers(b, new))

    def test_a_label_form_in_the_request_prompt_is_never_read(self):
        b = d.Brief(prompt=PROMPT + ' instagram: @in_the_request')
        d.note_handle_answers(b, [cust(b.prompt), gate('kala.jaffa'), cust('ok')])
        self.assertEqual(handles_of(b), [])

    def test_a_form_answer_is_not_a_message(self):
        b = d.Brief(prompt=PROMPT)
        b.fields['content'] = {'value': 'תפריט, ואינסטגרם: @kala.jaffa בפוטר', 'source': 'answer', 'question_id': 'content',
                               'confidence': 'confirmed'}
        d.note_handle_answers(b, [cust(PROMPT), gate('kala.jaffa')])
        self.assertEqual(readers(b)[:2], (True, True))

    def test_the_same_handle_in_the_request_outside_the_brackets_is_theirs(self):
        b = d.Brief(prompt=PROMPT + ' האינסטגרם שלנו @kala.jaffa')
        self.assertEqual(readers(b), (False, False, []))
        b = d.Brief(prompt=PROMPT + ' קלה ג׳אפה kala.jaffa בע״מ')      # the same word in a sentence is not a handle
        self.assertEqual(readers(b)[:2], (True, True))


class TheLatestFormWins(unittest.TestCase):
    """Round 6, S-1: a wrong handle can always be corrected."""

    def test_the_last_explicit_form_is_the_handle(self):
        b = brief_after('instagram: @kala_cafe', 'Navy', 'instagram: @realcafe')
        self.assertEqual([e['value'] for e in handles_of(b)], ['@realcafe'])
        self.assertEqual(readers(b, '<a href="https://instagram.com/realcafe">@realcafe</a>'), (False, False, []))

    def test_a_url_after_a_label_form_wins_and_inside_one_message_the_last_wins(self):
        self.assertEqual([e['value'] for e in handles_of(brief_after('instagram: @a_one', 'https://instagram.com/b_two'))], ['@b_two'])
        self.assertEqual([e['value'] for e in handles_of(brief_after('instagram: @a_one\ninstagram: @b_two'))], ['@b_two'])

    def test_a_correction_in_a_later_message_replaces_the_first(self):
        b = brief_after('instagram: @kala_cafe')
        fp = b.fingerprint()
        msgs = b.messages + [cust('לא, תיקון'), cust('אינסטגרם: @realcafe')]
        self.assertTrue(d.note_handle_answers(b, msgs))
        self.assertEqual([e['value'] for e in handles_of(b)], ['@realcafe'])
        self.assertNotEqual(b.fingerprint(), fp)


class TheNetworkPicksTheTarget(unittest.TestCase):
    def test_a_facebook_handle_does_not_confirm_an_instagram_only_sample(self):
        for msg in ('facebook: @kalafb', 'facebook.com/kalafb', 'https://www.facebook.com/kalafb', 'פייסבוק: kalafb', 'tiktok.com/@x_tt'):
            b = brief_after(msg)
            self.assertEqual(handles_of(b), [], msg)
            self.assertEqual(readers(b)[:2], (True, True), msg)

    def test_labelled_answers_are_paired_by_network(self):
        for msg in ('אינסטגרם: @x_one, פייסבוק: @y_two', 'facebook: @y_two, instagram: @x_one',
                    'https://instagram.com/x_one https://facebook.com/y_two'):
            b = brief_after(msg, prompt=TWO, samples=('a_one', 'b_two'))
            self.assertEqual({e['sample']: (e['value'], e['network']) for e in handles_of(b)},
                             {'a_one': ('@x_one', 'instagram'), 'b_two': ('@y_two', 'facebook')}, msg)

    def test_one_label_confirms_one_sample_and_the_other_stays_off(self):
        b = brief_after('פייסבוק: @y_two', prompt=TWO, samples=('a_one', 'b_two'))
        self.assertEqual([(e['sample'], e['value']) for e in handles_of(b)], [('b_two', '@y_two')])
        self.assertEqual(handle_slots(d.customer_text(b)), ['[@a_one]'])
        self.assertTrue(readers(b, '<a href="https://instagram.com/a_one">i</a>')[2])
        self.assertEqual(readers(b, '<a href="https://facebook.com/y_two">f</a><p>@y_two</p>')[2], [])


class TheFingerprintOnlyMovesForAnAnswer(unittest.TestCase):
    """Round 6, B-3."""

    def test_a_non_answer_changes_nothing(self):
        b = brief_after()
        fp = b.fingerprint()
        msgs = b.messages
        for extra in ('Navy', 'Kala_Cafe', 'כן', 'מתי זה יהיה מוכן?', 'instagram: not yet'):
            msgs = msgs + [cust(extra)]
            self.assertFalse(d.note_handle_answers(b, msgs), extra)
            self.assertEqual(b.fingerprint(), fp, extra)
        self.assertFalse(d.note_customer_texts(b, d.customer_messages(msgs)))

    def test_an_answer_changes_it_once_and_a_replay_never(self):
        b = brief_after()
        fp = b.fingerprint()
        msgs = b.messages + [cust('instagram: @realcafe')]
        self.assertTrue(d.note_handle_answers(b, msgs))
        fp2 = b.fingerprint()
        self.assertNotEqual(fp, fp2)
        self.assertFalse(d.note_handle_answers(b, msgs))
        self.assertFalse(d.note_handle_answers(b, msgs + [cust('תודה')]))
        self.assertEqual(b.fingerprint(), fp2)

    def test_an_approval_with_an_open_sample_stays_valid(self):
        from omni_prod.intake import approval_flow as AF
        P = PROMPT.replace('טלפון 03-5551234.', 'טלפון 03-5551234. כתובת: רחוב יפת 10, יפו. שעות: א-ה 8:00-20:00.')
        b = d.Brief(prompt=P)
        msgs = [cust(P), gate('kala.jaffa')]
        d.note_customer_texts(b, d.customer_messages(msgs))
        d.note_handle_answers(b, msgs)
        fp = b.fingerprint()
        approved = {'role': 'customer', 'content': AF.CONFIRM_BUTTON['he'], 'interpretation': {'spec_approved': fp}}
        self.assertIsNone(AF.spec_invalid_reason(b, msgs + [approved], fp))
        self.assertIsNone(AF.spec_invalid_reason(b, msgs + [approved, cust('מתי זה יהיה מוכן?')], fp))
        # an answer after the approval is a new spec: the old approval no longer stands
        self.assertEqual(AF.spec_invalid_reason(b, msgs + [approved, cust('instagram: @realcafe')], fp), 'facts_not_collected')


class ThroughTheRealSupervisor(unittest.TestCase):
    """The conversation as the supervisor runs it (no double): the intake's name answer is not a handle, the gate-1 message is
    the record, the approval with the sample open is not stale, and an explicit form after it sets the handle."""
    REQ = 'אתר תדמית לבית קפה ביפו. טלפון 03-5551234. כתובת רחוב יפת 10, יפו. אינסטגרם [@kala.jaffa].'
    ANSWERS = {'personal_data': 'לא', 'content_only': 'כן, אתר תוכן בלבד, לא שומרים כלום'}

    def setUp(self):
        os.environ['OMNI_INTAKE_AGENT'] = '1'
        os.environ['OMNI_SITE_LIBRARY'] = 'on'
        sys.path.insert(0, os.path.dirname(__file__))
        from omni_prod import conversation_rehearsal as R
        from omni_prod.intake import conversation_agent as agent
        from test_conversation_rehearsal import Scripted
        self.R, self.agent = R, agent
        self.sup = R._Supervisor(Scripted())

    def tearDown(self):
        os.environ.pop('OMNI_INTAKE_AGENT', None)
        os.environ.pop('OMNI_SITE_LIBRARY', None)

    def _to_gate(self):
        sup, agent = self.sup, self.agent
        t = sup.turn(project_id='p', account_id='a', message=self.REQ, lang='he')
        for _ in range(12):
            asked = list(getattr(t, 'asked_in_words', None) or [q.id for q in t.questions])
            if any(a['type'] == 'approve_spec' for a in t.actions):
                return t
            msg = 'Kala_Cafe' if agent.NAME_ID in asked else self.ANSWERS.get(asked[0] if asked else None, 'תחליטו אתם על השאר')
            t = sup.turn(project_id='p', account_id='a', message=msg, lang='he')
        self.fail('gate 1 was never offered')

    def _handles(self):
        return (self.sup.briefs.latest('p').brief.assets.get('facts') or {}).get('handles') or []

    def test_the_name_answer_is_not_the_handle_and_the_approval_is_not_stale(self):
        from omni_prod.intake import approval_flow as AF
        t = self._to_gate()
        self.assertEqual(self._handles(), [])
        a = next(a for a in t.actions if a['type'] == 'approve_spec')
        gate_msgs = [m for m in self.sup.store.messages_for('p', limit=500) if (m.get('interpretation') or {}).get(d.GATE1_SAMPLES)]
        self.assertTrue(gate_msgs, 'the gate-1 message carries the record')
        t2 = self.sup.approve_spec(project_id='p', account_id='a', brief_fingerprint=a['brief_fingerprint'], lang='he', canon_ack=True)
        self.assertIn('show_plan', [x['type'] for x in t2.actions])
        row = self.sup.briefs.latest('p')
        self.assertEqual(row.fingerprint, a['brief_fingerprint'])
        self.assertIsNone(AF.spec_invalid_reason(row.brief, self.sup.store.messages_for('p', limit=500), row.fingerprint))

    def test_a_chat_message_after_gate_1_changes_nothing_and_an_explicit_form_sets_the_handle(self):
        t = self._to_gate()
        fp = self.sup.briefs.latest('p').fingerprint
        self.sup.turn(project_id='p', account_id='a', message='מתי זה יהיה מוכן?', lang='he')
        self.assertEqual(self._handles(), [])
        self.assertEqual(self.sup.briefs.latest('p').fingerprint, fp)
        self.sup.turn(project_id='p', account_id='a', message='אינסטגרם: @realcafe', lang='he')
        self.assertEqual([(e['sample'], e['value']) for e in self._handles()], [('kala.jaffa', '@realcafe')])
        self.sup.turn(project_id='p', account_id='a', message='instagram: @realcafe2', lang='he')
        self.assertEqual([e['value'] for e in self._handles()], ['@realcafe2'])


class ABareSampleIsNotAPlainWord(unittest.TestCase):
    REQ = 'אתר לקפה. אינסטגרם [kala.jaffa].'

    def test_a_bare_sample_matches_as_at_text_or_a_profile_path_only(self):
        self.assertTrue(page_shows_handle('<p>@kala.jaffa</p>', 'kala.jaffa', bare=True))
        self.assertTrue(page_shows_handle('<a href="https://instagram.com/kala.jaffa/">i</a>', 'kala.jaffa', bare=True))
        self.assertFalse(page_shows_handle('<p>kala.jaffa</p>', 'kala.jaffa', bare=True))
        self.assertTrue(page_shows_handle('<p>kala.jaffa</p>', 'kala.jaffa'))

    def test_through_the_gate(self):
        req = 'אתר לקפה ביפו. טלפון 03-5551234. אינסטגרם [kala.jaffa].'
        def problems(body):
            return [f for f in _invented_contact({'index.html': PAGE.format(body)}, {'request': req, 'canon': build_canon(req)})
                    if 'handle' in f.problem]
        self.assertEqual(problems('<h2>kala.jaffa</h2>'), [])
        self.assertEqual(len(problems(LINK)), 1)

    def test_a_platform_name_or_a_placeholder_is_no_sample(self):
        for t in ('רשתות social: [Instagram] [Facebook]', 'Instagram: [here]', 'insta [link]', 'אינסטגרם [username]',
                  'tiktok [handle]', 'אינסטגרם [פרופיל]', 'facebook [page]'):
            self.assertEqual((handle_slots(t), sample_handles(t)), ([], []), t)

    def test_the_page_of_such_a_request_is_not_blocked(self):
        req = 'Cafe site. Phone 03-5551234. Instagram: [here]. Social: [Instagram] [Facebook]'
        found = _invented_contact({'index.html': PAGE.format('<p>Find us here</p><a href="https://instagram.com/">Instagram</a>')},
                                  {'request': req, 'canon': build_canon(req)})
        self.assertEqual([f for f in found if 'handle' in f.problem], [])


class ABracketHoldsEveryHandleInIt(unittest.TestCase):
    def test_a_label_inside_the_brackets(self):
        self.assertEqual(sample_handles('אתר. [אינסטגרם: @kala.jaffa]'), ['kala.jaffa'])

    def test_two_handles_are_two_samples(self):
        self.assertEqual(sample_handles('אתר. אינסטגרם [@kala.jaffa / @kala_jaffa]'), ['kala.jaffa', 'kala_jaffa'])
        self.assertEqual(sample_handles('אתר. [instagram.com/a_one and facebook.com/b_two]'), ['a_one', 'b_two'])

    def test_a_space_after_the_at(self):
        self.assertEqual(sample_handles('אתר. אינסטגרם [@ kala.jaffa]'), ['kala.jaffa'])

    def test_an_email_in_brackets_is_no_handle(self):
        self.assertEqual(sample_handles('אתר. מייל [info@kala.jaffa.co.il]'), [])

    def test_the_page_check_sees_each_of_them(self):
        req = 'אתר תדמית לבית קפה ביפו. טלפון 03-5551234. אינסטגרם [@kala.jaffa / @kala_jaffa]'
        found = _invented_contact({'index.html': PAGE.format('<a href="https://instagram.com/kala_jaffa">i</a>')},
                                  {'request': req, 'canon': build_canon(req)})
        self.assertEqual(len([f for f in found if 'handle' in f.problem]), 1)


class ThePageCheckReadsLinksAndVisibleText(unittest.TestCase):
    def test_json_ld_same_as_and_url(self):
        n = 'kala.jaffa'
        for ld in ('{"@type":"Cafe","sameAs":["https://instagram.com/kala.jaffa"]}',
                   '{"@graph":[{"url":"https://www.instagram.com/kala.jaffa/"}]}'):
            self.assertTrue(page_shows_handle(f'<script type="application/ld+json">{ld}</script>', n), ld)
        self.assertFalse(page_shows_handle('<script type="application/ld+json">{"name":"kala.jaffa"}</script>', n))

    def test_an_onclick_target(self):
        self.assertTrue(page_shows_handle('<button onclick="window.open(\'https://instagram.com/kala.jaffa\')">x</button>',
                                          'kala.jaffa'))

    def test_class_alt_and_an_email_are_not_the_handle(self):
        n = 'kala.jaffa'
        for html in ('<div class="kala.jaffa">x</div>', '<img src="a.png" alt="kala.jaffa">', '<p>kala.jaffa@gmail.com</p>',
                     '<a href="mailto:kala.jaffa@gmail.com">m</a>', '<div data-x="kala.jaffa">x</div>',
                     '<script>var a="kala.jaffa"</script>'):
            self.assertFalse(page_shows_handle(html, n), html)


class TheLinkTargetsAreDecoded(unittest.TestCase):
    """Round 5, N-1 and N-2."""

    def test_a_percent_encoded_at_sign_is_the_handle(self):
        self.assertTrue(page_shows_handle('<a href="https://instagram.com/%40realcafe">i</a>', 'realcafe'))

    def test_src_and_action_are_link_targets(self):
        self.assertTrue(page_shows_handle('<iframe src="https://www.instagram.com/realcafe/embed"></iframe>', 'realcafe'))
        self.assertTrue(page_shows_handle('<form action="https://instagram.com/realcafe"></form>', 'realcafe'))

    def test_every_host_of_a_network_counts(self):
        for host in ('instagram.com', 'www.instagram.com', 'm.instagram.com', 'instagr.am'):
            self.assertTrue(page_links_network(f'<a href="https://{host}/x">i</a>', 'instagram'), host)
        self.assertFalse(page_links_network('<a href="https://facebook.com/x">f</a>', 'instagram'))
        self.assertTrue(page_links_network('<a href="https://fb.com/x">f</a>', 'facebook'))

    def test_the_same_sample_written_twice_is_listed_once(self):
        self.assertEqual(handle_slots('אינסטגרם [@a_one / @b_two] ... [@a_one]'), ['[@a_one / @b_two]'])


class OwnHandlesOfTheRequestAreAllowed(unittest.TestCase):
    """Round 7, B-1: a handle the customer wrote in their own request (outside every bracket) is theirs on the page, also when a
    template sample of ANOTHER network is open (main allowed it; round 6 blocked it)."""
    REQ = 'אתר תדמית לבית קפה ביפו. טלפון 03-5551234. אינסטגרם [@kala.jaffa]. הטיקטוק שלנו @kala_tt'

    def _problems(self, body, req=None):
        req = req or self.REQ
        found = _invented_contact({'index.html': PAGE.format(body)}, {'request': req, 'canon': build_canon(req)})
        return [f.problem for f in found if 'handle' in f.problem or 'template sample' in f.problem]

    def test_the_customers_own_handle_of_another_network_may_be_shown_and_linked(self):
        self.assertEqual(self._problems('<a href="https://www.tiktok.com/@kala_tt">@kala_tt</a>'), [])
        self.assertEqual(self._problems('<p>@kala_tt</p>'), [])

    def test_the_sample_and_any_other_handle_stay_blocked(self):
        self.assertTrue(self._problems('<a href="https://instagram.com/kala.jaffa">@kala.jaffa</a>'))
        self.assertTrue(self._problems('<p>@kala_tt</p><p>@cafe_best</p>'))

    def test_an_own_profile_url_of_the_same_network_is_not_a_blocked_link(self):
        req = 'אתר תדמית. טלפון 03-5551234. האינסטגרם שלנו: https://instagram.com/mine_cafe וגם אינסטגרם [@kala.jaffa]'
        self.assertEqual(self._problems('<a href="https://instagram.com/mine_cafe">i</a>', req), [])
        self.assertTrue(self._problems('<a href="https://instagram.com/someone_else">i</a>', req))
        # round 10: a bare profile URL in a sentence is no own label, so it unlocks nothing
        bare = 'אתר תדמית. טלפון 03-5551234. https://instagram.com/mine_cafe וגם אינסטגרם [@kala.jaffa]'
        self.assertTrue(self._problems('<a href="https://instagram.com/mine_cafe">i</a>', bare))


class TheGateNamesEachSamplesOwnNetwork(unittest.TestCase):
    """Round 7, SF-1: gate 1 tells the customer the form for the network of each sample (not always instagram), in the right
    number, with the network named in the language of the gate; a sample with no network takes any network label."""

    def _lines(self, prompt, lang):
        b = d.Brief(prompt=prompt)
        return [l for l in d.gate_canon(b, lang)['lines'] if 'לא נציג' in l or "We won't" in l]

    def test_a_tiktok_sample_is_asked_with_the_tiktok_form(self):
        [he] = self._lines('אתר. טלפון 03-5551234. טיקטוק [@tt_one]', 'he')
        self.assertIn('טיקטוק: @', he)
        self.assertNotIn('אינסטגרם', he)
        [en] = self._lines('site. tiktok [@tt_one]', 'en')
        self.assertIn('tiktok: @yours', en)
        self.assertNotIn('instagram', en)

    def test_two_samples_are_plural_and_each_has_its_network(self):
        [he] = self._lines(TWO, 'he')
        self.assertIn('הדוגמאות [@a_one], [@b_two]', he)
        self.assertIn('אינסטגרם: @', he)
        self.assertIn('פייסבוק: @', he)
        [en] = self._lines(TWO.replace('אינסטגרם', 'instagram').replace('פייסבוק', 'facebook'), 'en')
        self.assertIn('samples [@a_one], [@b_two]', en)
        self.assertIn('instagram: @yours', en)
        self.assertIn('facebook: @yours', en)

    def test_one_sample_is_singular(self):
        [he] = self._lines(PROMPT, 'he')
        self.assertIn('הדוגמה [@kala.jaffa] (היא מתבנית', he)

    def test_a_sample_with_no_network_is_asked_for_a_network_name(self):
        [he] = self._lines('אתר. טלפון 03-5551234. [@kala.jaffa]', 'he')
        self.assertIn('שם הרשת: @', he)

    def test_a_sample_with_no_network_takes_any_network_label(self):
        prompt = 'אתר. טלפון 03-5551234. [@kala.jaffa]'
        for msg, net in (('tiktok: @real_one', 'tiktok'), ('אינסטגרם: @real_one', 'instagram')):
            b = brief_after(msg, prompt=prompt)
            self.assertEqual([(e['value'], e['network']) for e in handles_of(b)], [('@real_one', net)], msg)

    def test_the_recorded_answer_names_the_network_in_hebrew(self):
        b = brief_after('אינסטגרם: @real_one')
        [line] = [l for l in d.gate_canon(b, 'he')['lines'] if '@real_one' in l]
        self.assertIn('(אינסטגרם)', line)
        [line] = [l for l in d.gate_canon(b, 'en')['lines'] if '@real_one' in l]
        self.assertIn('(instagram)', line)


class AChangeRequestThatAddsASampleReachesGateOne(unittest.TestCase):
    """Round 7, SF-2, through the real supervisor (no hand-built Brief): after approval screen 1 the customer asks to add a link
    "[@kala.jaffa]"; the next gate-1 message must carry it in interpretation.gate1_samples, the gate must say it will not be
    shown, and an explicit form after it sets the handle."""
    REQ = 'אתר תדמית לבית קפה "קלה" ביפו. טלפון 03-5551234. כתובת רחוב יפת 10, יפו.'
    ANSWERS = {'personal_data': 'לא', 'content_only': 'כן, אתר תוכן בלבד, לא שומרים כלום'}

    def setUp(self):
        os.environ['OMNI_INTAKE_AGENT'] = '1'
        os.environ['OMNI_SITE_LIBRARY'] = 'on'
        sys.path.insert(0, os.path.dirname(__file__))
        from omni_prod import conversation_rehearsal as R
        from test_conversation_rehearsal import Scripted
        self.sup = R._Supervisor(Scripted())

    def tearDown(self):
        os.environ.pop('OMNI_INTAKE_AGENT', None)
        os.environ.pop('OMNI_SITE_LIBRARY', None)

    def _to_gate(self, message):
        sup = self.sup
        t = sup.turn(project_id='p', account_id='a', message=message, lang='he')
        for _ in range(12):
            asked = list(getattr(t, 'asked_in_words', None) or [q.id for q in t.questions])
            if any(a['type'] == 'approve_spec' for a in t.actions):
                return t
            t = sup.turn(project_id='p', account_id='a', message=self.ANSWERS.get(asked[0] if asked else None, 'תחליטו אתם על השאר'),
                         lang='he')
        self.fail('gate 1 was never offered')

    def test_the_added_sample_is_recorded_and_answerable(self):
        self._to_gate(self.REQ)
        recorded = lambda: [m['interpretation'][d.GATE1_SAMPLES] for m in self.sup.store.messages_for('p', limit=500)
                            if m.get('role') == 'assistant' and (m.get('interpretation') or {}).get(d.GATE1_SAMPLES)]
        self.assertEqual(recorded(), [])
        self._to_gate('תוסיפו גם קישור לאינסטגרם [@kala.jaffa]')
        self.assertEqual(recorded()[-1], ['kala.jaffa'])
        brief = self.sup.briefs.latest('p').brief
        self.assertTrue(any('לא נציג באתר את הדוגמה [@kala.jaffa]' in l for l in d.gate_canon(brief)['lines']))
        self.assertTrue(any(l.startswith(HANDLE_SLOTS_LINE) for l in d.requirements_text(brief).splitlines()))
        self.sup.turn(project_id='p', account_id='a', message='אינסטגרם: @realcafe', lang='he')
        brief = self.sup.briefs.latest('p').brief
        self.assertEqual([(e['sample'], e['value']) for e in handles_of(brief)], [('kala.jaffa', '@realcafe')])

    def test_the_page_check_of_the_build_request_knows_the_network_of_the_added_sample(self):
        """Round 7 review B-1 (cr_page.py): the build request is the prompt plus the brief's lines. The sample the change request
        added keeps its network there, so a link to a stranger on instagram and any @handle are blocked, as in round 6."""
        self._to_gate(self.REQ)
        self._to_gate('תוסיפו גם קישור לאינסטגרם [@kala.jaffa]')
        brief = self.sup.briefs.latest('p').brief
        req = brief.prompt + '\n' + d.requirements_text(brief)
        self.assertEqual(unconfirmed_networks(req), ['instagram'])
        for body, problem in (('<a href="https://instagram.com/stranger_cafe">Instagram</a>', 'a link to instagram'),
                              ('<p>@stranger_cafe</p>', '@stranger_cafe')):
            found = _invented_contact({'index.html': PAGE.format(body)}, {'request': req, 'canon': build_canon(req)})
            self.assertTrue([f for f in found if problem in f.problem], body)

    def test_a_replay_of_the_stored_messages_changes_nothing(self):
        self._to_gate(self.REQ)
        self._to_gate('תוסיפו גם קישור לאינסטגרם [@kala.jaffa]')
        row = self.sup.briefs.latest('p')
        again = self.sup._collected('p', 'a', row)
        self.assertEqual(again.fingerprint, row.fingerprint)

    def test_collected_reads_the_answer_from_the_stored_messages(self):
        """M5: the supervisor's _collected is a reader of the handles too (a brief that lost them gets them back)."""
        import copy, types
        self._to_gate(self.REQ + ' אינסטגרם [@kala.jaffa]')
        self.sup.turn(project_id='p', account_id='a', message='אינסטגרם: @realcafe', lang='he')
        row = self.sup.briefs.latest('p')
        stripped = d.Brief.from_dict(copy.deepcopy(row.brief.to_dict()))
        facts = dict(stripped.assets['facts'])
        facts.pop('handles')
        stripped.assets['facts'] = facts
        stub = types.SimpleNamespace(**{**row.__dict__, 'brief': stripped}) if hasattr(row, '__dict__') else row
        got = self.sup._collected('p', 'a', stub)
        self.assertEqual([e['value'] for e in handles_of(got.brief)], ['@realcafe'])


class TheHandleHoldsOnlyHandleCharacters(unittest.TestCase):
    """Round 7, SF-3: [A-Za-z0-9._] with a letter; the gate's own placeholder is never recorded as a handle."""

    def test_the_gates_placeholder_is_not_a_handle(self):
        for msg in ('אינסטגרם: @השם_שלכם', 'instagram: @השם_שלכם', 'instagram: @yours_name_עוד', 'אינסטגרם: @קפה'):
            self.assertEqual(read_explicit_handles(msg), [], msg)
            self.assertEqual(handles_of(brief_after(msg)), [], msg)

    def test_a_handle_needs_a_letter_and_a_known_shape(self):
        for msg in ('instagram: 12345', 'instagram: @..', 'instagram: @_', 'instagram: @' + 'a' * 31):
            self.assertEqual(read_explicit_handles(msg), [], msg)
        self.assertEqual(read_explicit_handles('instagram: @a.1_2'), [('instagram', 'a.1_2', '@a.1_2')])

    def test_a_word_of_later_is_not_a_handle(self):
        for word in ('later', 'soon', 'yet', 'maybe', 'unknown'):
            self.assertEqual(read_explicit_handles('instagram: ' + word), [], word)
            self.assertEqual(handles_of(brief_after('אינסטגרם: ' + word)), [], word)

    def test_the_label_is_a_whole_word(self):
        for msg in ('xinstagram: @a1', 'מאינסטגרם: @a1', 'instagramm: @a1'):
            self.assertEqual(read_explicit_handles(msg), [], msg)


class AFormCountsOnlyAsItsOwnAnswer(unittest.TestCase):
    """Round 7, SF-4: the whole message, or a whole line of it, is the form. A sentence that holds one is not read."""

    def test_sentences_are_not_forms(self):
        for msg in ('תעשו עיצוב כמו בפרופיל אינסטגרם @starbucks', 'אין לנו אינסטגרם: @kala.jaffa זה לא שלנו',
                    'make it like instagram: @starbucks please', 'משהו כמו instagram.com/bluebottle',
                    'כתבתי לכם באינסטגרם: @x1 אבל לא ענו', 'don\'t use instagram: @kala.jaffa'):
            self.assertEqual(read_explicit_handles(msg), [], msg)
            self.assertEqual(handles_of(brief_after(msg)), [], msg)

    def test_the_accepted_phrasings(self):
        for msg in ('האינסטגרם שלנו: @x1', 'באינסטגרם: @x1', 'אינסטגרם - @x1', 'our instagram: @x1', 'instagram: @x1.',
                    'שלום\ninstagram: @x1\nתודה'):
            self.assertEqual([h for _, h, _ in read_explicit_handles(msg)], ['x1'], msg)

    def test_a_label_is_not_a_url_form_and_a_url_alone_on_a_line_is(self):
        self.assertEqual([h for _, h, _ in read_explicit_handles('הנה:\nhttps://instagram.com/x1\nתודה')], ['x1'])
        self.assertEqual(read_explicit_handles('תראו https://instagram.com/x1 איזה יפה'), [])
        self.assertEqual([h for _, h, _ in read_explicit_handles('instagram: https://instagram.com/x1')], ['x1'])
        self.assertEqual([h for _, h, _ in read_explicit_handles('https://instagram.com/x1 https://instagram.com/y2')], ['x1', 'y2'])

    def test_several_forms_on_one_line_are_each_a_form_and_one_bad_part_rejects_the_line(self):
        self.assertEqual([(n, h) for n, h, _ in read_explicit_handles('instagram: @a1, tiktok: @b2')], [('instagram', 'a1'), ('tiktok', 'b2')])
        self.assertEqual(read_explicit_handles('בבקשה, instagram: @a1'), [])

    def test_a_label_form_then_a_url_in_one_message_the_last_in_writing_order_wins(self):
        b = brief_after('instagram: @a_one\nhttps://instagram.com/b_two')
        self.assertEqual([e['value'] for e in handles_of(b)], ['@b_two'])
        b = brief_after('https://instagram.com/b_two\ninstagram: @a_one')
        self.assertEqual([e['value'] for e in handles_of(b)], ['@a_one'])


class ADeleteFormCancelsAConfirmedHandle(unittest.TestCase):
    """Round 7, nit: "instagram: none" / "אינסטגרם: אין" takes back a confirmed handle; the sample is open (never shipped) again."""

    def test_the_cancel_form_is_read(self):
        for msg in ('instagram: none', 'אינסטגרם: אין', 'אינסטגרם - בלי', 'instagram: no'):
            self.assertEqual(read_explicit_handles(msg), [('instagram', '', '')], msg)

    def test_a_confirmed_handle_is_cancelled_and_the_page_shows_nothing(self):
        b = brief_after('instagram: @real_one', 'אינסטגרם: אין')
        self.assertEqual(handles_of(b), [])
        self.assertEqual(readers(b, '<a href="https://instagram.com/real_one">@real_one</a>')[:2], (True, True))
        self.assertTrue(readers(b, '<a href="https://instagram.com/real_one">@real_one</a>')[2])
        b = brief_after('instagram: @real_one', 'אינסטגרם: אין', 'instagram: @again_one')
        self.assertEqual([e['value'] for e in handles_of(b)], ['@again_one'])

    def test_a_cancel_with_no_handle_set_changes_nothing(self):
        self.assertEqual(handles_of(brief_after('instagram: none')), [])

    def test_a_cancel_of_another_network_leaves_the_handle(self):
        b = brief_after('instagram: @real_one', 'tiktok: none')
        self.assertEqual([e['value'] for e in handles_of(b)], ['@real_one'])


class AnInlineTagDoesNotHideAHandle(unittest.TestCase):
    """Round 7, SF-5: "@<b>kala</b>.jaffa" reads as @kala.jaffa to a visitor."""

    def test_inline_tags_and_comments_inside_a_handle(self):
        b = brief_after()
        for body in ('<p>@<b>kala</b>.jaffa</p>', '<p>@kala<span>.jaffa</span></p>', '<p>@kala<!-- x -->.jaffa</p>',
                     '<p>@ka<i>l</i>a.<em>jaffa</em></p>', '<p>＠<b>cafe</b>_best</p>'):
            self.assertTrue(readers(b, body)[2], body)
        self.assertEqual(page_shows_any_handle('<p>@<b>kala</b>.jaffa</p>'), ['kala.jaffa'])

    def test_block_tags_still_separate_words(self):
        self.assertEqual(page_shows_any_handle('<p>@</p><p>kala.jaffa</p>'), [])
        self.assertEqual(page_shows_any_handle('<div>info@</div><div>kala.co.il</div>'), [])
        self.assertTrue(page_shows_handle('<p>kala</p><p>jaffa</p>', 'kala'))
        self.assertFalse(page_shows_handle('<p>kala</p><p>jaffa</p>', 'kala.jaffa'))


class TheFormAnswerIsNotAMessage(unittest.TestCase):
    """M3: a customer message the platform stored for a form answer (interpretation.label) is not a message of the customer."""

    def test_a_labelled_customer_message_is_never_read(self):
        b = d.Brief(prompt=PROMPT)
        msgs = [cust(PROMPT), gate('kala.jaffa'),
                {'role': 'customer', 'content': 'instagram: @from_a_form', 'interpretation': {'label': 'content'}}]
        self.assertFalse(d.note_handle_answers(b, msgs))
        self.assertEqual(handles_of(b), [])
        self.assertTrue(d.note_handle_answers(b, msgs + [cust('instagram: @typed')]))


class TheReaderIsOneFunction(unittest.TestCase):
    def test_read_explicit_handles_unit(self):
        self.assertEqual(read_explicit_handles(''), [])
        self.assertEqual(read_explicit_handles('@x1'), [])
        self.assertEqual(read_explicit_handles('instagram: @x1'), [('instagram', 'x1', '@x1')])
        self.assertEqual(read_explicit_handles('tiktok @tt1'), [('tiktok', 'tt1', '@tt1')])
        self.assertEqual(read_explicit_handles('https://www.tiktok.com/@x1'), [('tiktok', 'x1', '@x1')])
        self.assertEqual(read_explicit_handles('instagram.com/%40realcafe'), [('instagram', 'realcafe', '@realcafe')])
        self.assertEqual([n for n, _, _ in read_explicit_handles('facebook: kalafb, instagram: ig1')], ['facebook', 'instagram'])
        self.assertEqual(read_explicit_handles('instagram: info@x.com'), [])
        self.assertEqual(read_explicit_handles('אינסטגרם: @real\u200bcafe'), [('instagram', 'realcafe', '@realcafe')])
        self.assertEqual(read_explicit_handles('האינסטגרם שלנו @realcafe'), [('instagram', 'realcafe', '@realcafe')])

    def test_the_page_reader_normalises(self):
        self.assertEqual(page_shows_any_handle('<p>@cafe\u200b_best</p>'), ['cafe_best'])
        self.assertEqual(page_shows_any_handle('<p>＠cafe_best</p>'), ['cafe_best'])
        self.assertEqual(page_shows_any_handle('<p>＠ｃａｆｅ_best</p>'), ['cafe_best'])
        self.assertEqual(page_shows_any_handle('<p>@cafe_best</p>', allowed=['@cafe_best']), [])
        self.assertEqual(page_shows_any_handle('<p>info@kala.co.il</p>'), [])



def _page_problems(req, body):
    found = _invented_contact({'index.html': PAGE.format(body)}, {'request': req, 'canon': build_canon(req)})
    return [f.problem for f in found if 'handle' in f.problem or 'template sample' in f.problem]


IG_REQ = 'אתר תדמית לבית קפה ביפו. טלפון 03-5551234. אינסטגרם [@kala.jaffa].'


class TheSamplesNetworkSurvivesTheBuildRequest(unittest.TestCase):
    """Round 7 review B-1, at the source: the brief's line writes each sample after its network, and one handle written in two
    places keeps the network any of them names (neither the order nor first-wins loses it)."""

    def test_the_line_carries_the_network_of_each_sample(self):
        b = d.Brief(prompt='אתר. טלפון 03-5551234. אינסטגרם [@a_one]. [@b_two]')
        [line] = [l for l in d.requirements_text(b).splitlines() if l.startswith(HANDLE_SLOTS_LINE)]
        self.assertIn('instagram [@a_one]', line)
        self.assertEqual([(n, net) for _, n, net, _ in _handle_slot_list(line)], [('a_one', 'instagram'), ('b_two', None)])

    def test_a_network_from_a_later_occurrence_wins_over_none(self):
        text = '[@kala.jaffa] ... ואחר כך אינסטגרם [@kala.jaffa]'
        self.assertEqual([(n, net) for _, n, net, _ in _handle_slot_list(text)], [('kala.jaffa', 'instagram')])
        self.assertEqual([(n, net) for _, n, net, _ in _handle_slot_list('אינסטגרם [@x1] טיקטוק [@x1]')], [('x1', 'instagram')])

    def test_a_bare_sample_with_no_network_stays_bare_in_the_line(self):
        b = d.Brief(prompt='אתר. טלפון 03-5551234. סושיאל [kala.jaffa]')
        req = b.prompt + '\n' + d.requirements_text(b)
        self.assertEqual([(n, bare) for _, n, _, bare in _handle_slot_list(req)], [('kala.jaffa', True)])
        self.assertEqual(sample_handles(req), ['kala.jaffa'])


class OwnHandlesAreBoundToTheirNetwork(unittest.TestCase):
    """Round 7 review SF-A and SF-B: what the customer wrote in their own request unlocks a link only for ITS network."""

    def test_a_handle_given_for_tiktok_unlocks_no_instagram_link(self):          # X1
        req = IG_REQ + ' הטיקטוק שלנו @realtt'
        self.assertEqual(own_request_handles(req), [('tiktok', 'realtt')])
        self.assertTrue(_page_problems(req, '<a href="https://instagram.com/realtt">Instagram</a>'))
        self.assertEqual(_page_problems(req, '<a href="https://tiktok.com/@realtt">@realtt</a>'), [])

    def test_an_inspiration_is_not_the_customers_own(self):                      # X2
        for lead in ('אתר בסגנון של', 'אתר בהשראת', 'אתר כמו', 'a site like', 'inspired by', 'in the style of', 'similar to'):
            req = f'{lead} @starbucks. טלפון 03-5551234. אינסטגרם [@kala.jaffa].'
            self.assertEqual(own_request_handles(req), [], lead)
            self.assertTrue(_page_problems(req, '<a href="https://instagram.com/starbucks">Instagram</a>'), lead)
        self.assertEqual(own_request_handles(IG_REQ + ' בסגנון של instagram.com/starbucks'), [])

    def test_a_host_that_only_ends_in_a_social_host_is_no_profile_url(self):     # X3
        req = IG_REQ + ' התפריט ב-dropbox.com/menu וגם https://notinstagram.com/cafe'
        self.assertEqual(own_request_handles(IG_REQ + ' our instagram: https://notinstagram.com/cafe'), [])
        self.assertEqual(own_request_handles(req), [])
        self.assertTrue(_page_problems(req, '<a href="https://instagram.com/menu">Instagram</a>'))
        self.assertEqual(own_request_handles(IG_REQ + ' הפייסבוק שלנו: https://www.facebook.com/realfb'), [('facebook', 'realfb')])
        self.assertEqual(own_request_handles(IG_REQ + ' https://www.facebook.com/realfb'), [])

    def test_a_handle_with_no_network_is_never_the_customers_own(self):            # round 10: no label, no unlock
        req = IG_REQ + ' הכינוי שלנו @mine_cafe'
        self.assertEqual(own_request_handles(req), [])
        self.assertTrue(_page_problems(req, '<p>@mine_cafe</p>'))
        self.assertTrue(_page_problems(req, '<a href="https://instagram.com/mine_cafe">i</a>'))

    def test_a_label_form_without_an_at_is_the_customers_own(self):              # SF-B (main_cmp.py)
        for label in ('טיקטוק: kala_tt', 'tiktok: kala_tt', 'הטיקטוק שלנו - kala_tt', 'tiktok @kala_tt'):
            req = IG_REQ + ' ' + label
            self.assertEqual(own_request_handles(req), [('tiktok', 'kala_tt')], label)
            self.assertEqual(_page_problems(req, '<p>עקבו בטיקטוק @kala_tt</p>'), [], label)
            self.assertEqual(_page_problems(req, '<a href="https://tiktok.com/@kala_tt">@kala_tt</a>'), [], label)
            self.assertTrue(_page_problems(req, '<a href="https://instagram.com/kala_tt">i</a>'), label)

    def test_the_label_reader_is_the_one_of_the_answers(self):
        for word in ('later', 'nope', 'idk', 'na', 'yourname', 'your_handle', 'dont_have', 'null', 'nil', 'instagram'):
            self.assertEqual(own_request_handles('אתר. אינסטגרם: ' + word), [], word)
            self.assertEqual(read_explicit_handles('instagram: ' + word), [], word)
        self.assertEqual(own_request_handles('אתר. טיקטוק קפה יפה'), [])


class AnInlineTagOfAnyKindDoesNotHideAHandle(unittest.TestCase):
    """Round 7 review SF-C and the tag nit: a comment, any inline or custom element inside a handle reads whole to a visitor; an
    e-mail with a tag inside is no handle."""

    def test_a_comment_inside_a_handle_with_a_sample_of_no_network(self):         # mutation Me
        req = 'אתר תדמית לבית קפה ביפו. טלפון 03-5551234. [@kala.jaffa].'
        for body in ('<p>@kala<!-- -->.jaffa</p>', '<p>@kala<!---->.jaffa</p>'):
            self.assertTrue(_page_problems(req, body), body)

    def test_any_tag_that_is_not_a_block_tag_is_inline(self):
        for tag in ('kbd', 'label', 'time', 'data', 'var', 'samp', 'dfn', 'tt', 'button', 'output', 'nobr', 'x-handle', 'ruby'):
            self.assertEqual(page_shows_any_handle(f'<p>@<{tag}>kala</{tag}>.jaffa</p>'), ['kala.jaffa'], tag)
            self.assertTrue(_page_problems(IG_REQ, f'<p>@<{tag}>kala</{tag}>.jaffa</p>'), tag)

    def test_an_email_with_a_tag_inside_is_no_handle(self):
        self.assertEqual(_page_problems(IG_REQ, '<p><a href="mailto:info@cafe.co.il"><b>info</b>@cafe.co.il</a></p>'), [])
        self.assertEqual(page_shows_any_handle('<p><kbd>info</kbd>@cafe.co.il</p>'), [])
        self.assertEqual(page_shows_any_handle('<p>x</p><p>@real_one</p>'), ['real_one'])


BARE_REQ = 'אתר תדמית לבית קפה ביפו. טלפון 03-5551234. אינסטגרם [kala.jaffa].'


class AnAdjacentElementIsAWordOfItsOwn(unittest.TestCase):
    """Round 8 review SF-1: "<a>Follow</a><a>@x</a>" reads as two words to a visitor (the spaced reading), next to the flat one
    of round 7 ("<b>info</b>@cafe.co.il" is one e-mail)."""

    def test_a_handle_right_after_an_inline_element_is_caught(self):                # mutation H68
        for body in ('<p><a href="#">Follow</a><a href="#">@stranger_cafe</a></p>',
                     '<div><label>Instagram</label><span>@stranger_cafe</span></div>',
                     '<p><strong>עקבו</strong><span>@stranger_cafe</span></p>',
                     '<p><strong>Instagram:</strong><span>@stranger_cafe</span></p>'):
            self.assertTrue(_page_problems(IG_REQ, body), body)

    def test_a_bare_sample_right_after_an_inline_element_is_caught(self):
        for body in ('<p><strong>עקבו</strong><span>@kala.jaffa</span></p>', '<p><span>Instagram</span><span>@kala.jaffa</span></p>'):
            self.assertTrue(_page_problems(BARE_REQ, body), body)

    def test_an_email_with_a_tag_inside_is_still_no_handle(self):
        for body in ('<p><b>info</b>@cafe.co.il</p>', '<p>info@<b>cafe</b>.co.il</p>', '<p><i>x</i><b>info</b>@cafe.co.il</p>'):
            self.assertEqual(_page_problems(IG_REQ, body), [], body)
            self.assertEqual(page_shows_any_handle(body), [], body)

    def test_a_block_tag_separates_the_words_of_an_email(self):                    # N-2: li, br, div, td, tr
        for body in ('<ul><li>info</li><li>@realone.co.il</li></ul>', 'info<br>@realone.co.il', '<div>info</div><div>@realone.co.il</div>',
                     '<table><tr><td>info</td><td>@realone.co.il</td></tr></table>', '<tr>info</tr><tr>@realone.co.il</tr>'):
            self.assertEqual(page_shows_any_handle(body), ['realone.co.il'], body)


class AnInspirationWordAnywhereInTheClauseIsNoOwnHandle(unittest.TestCase):
    """Round 8 review SF-2 and N-1."""
    LINK = '<a href="https://instagram.com/starbucks">Instagram</a>'

    def test_a_network_word_between_the_phrase_and_the_handle(self):                  # mutation H69
        for tail in ('תעשו עיצוב כמו בפרופיל אינסטגרם @starbucks', 'כמו האינסטגרם של @starbucks', 'בסגנון האינסטגרם של @starbucks',
                     'look at the instagram of @starbucks for ideas', 'like the instagram of @starbucks', 'similar to the instagram @starbucks',
                     'inspired by their instagram @starbucks', 'כמו בפרופיל instagram.com/starbucks',
                     'בסגנון הדף https://www.instagram.com/starbucks'):
            req = IG_REQ + ' ' + tail
            self.assertEqual(own_request_handles(req), [], tail)
            self.assertTrue(_page_problems(req, self.LINK), tail)

    def test_the_customers_own_handle_after_a_network_word_is_still_own(self):
        for tail, own in ((' האינסטגרם שלנו @mine_ig', ('instagram', 'mine_ig')), (' our instagram @mine_ig', ('instagram', 'mine_ig'))):
            self.assertEqual(own_request_handles(IG_REQ + tail), [own], tail)
            self.assertEqual(_page_problems(IG_REQ + tail, '<a href="https://instagram.com/mine_ig">Instagram</a>'), [], tail)

    def test_an_inspiration_clause_ends_at_its_punctuation(self):
        req = IG_REQ + ' בסגנון של @starbucks. האינסטגרם שלנו @mine_ig'
        self.assertEqual(own_request_handles(req), [('instagram', 'mine_ig')])

    def test_free_text_is_never_read_as_an_own_handle(self):                           # round 10, mutation H60
        for tail in (" we'd like @realcafe on the page", ' we would like @realcafe on the page', ' I dislike @realcafe', ' unlike @realcafe',
                     ' הסכמו @realcafe', ' כמו כן @realcafe', ' ובנוסף @realcafe', ' האינסטגרם @starbucks', " I'd like the instagram @mycafe in the footer",
                     ' make it like starbucks.com and their instagram @starbucks', ' inspired by e.g. the instagram @starbucks',
                     ' בסגנון של רשת קפה גדולה, למשל האינסטגרם @starbucks', ' כמו starbucks.com instagram.com/starbucks',
                     ' בדומה לטיקטוק: starbucks_tt', ' שלחו לטיקטוק: starbucks_tt', ' similar to tiktok: starbucks_tt'):
            req = IG_REQ + ' ועוד' + tail          # inside a sentence: not at the start of a line or of a sentence
            self.assertEqual(own_request_handles(req), [], tail)
            self.assertTrue(_page_problems(req, '<a href="https://instagram.com/starbucks">Instagram</a>'), tail)

    def test_an_explicit_own_label_unlocks_the_link_of_its_network(self):               # round 10, mutations H91, H94
        for tail, own in ((' האינסטגרם שלנו: @mine_ig', ('instagram', 'mine_ig')), (' האינסטגרם שלי @mine_ig', ('instagram', 'mine_ig')),
                          (' my instagram @mine_ig', ('instagram', 'mine_ig')), ('\ninstagram: @mine_ig', ('instagram', 'mine_ig')),
                          (' our instagram: https://instagram.com/mine_ig', ('instagram', 'mine_ig')),
                          ('\nאינסטגרם - https://www.instagram.com/mine_ig/', ('instagram', 'mine_ig'))):
            self.assertEqual(own_request_handles(IG_REQ + tail), [own], tail)
            self.assertEqual(_page_problems(IG_REQ + tail, '<a href="https://instagram.com/mine_ig">Instagram</a>'), [], tail)

    def test_the_phrases_of_round_7_still_work(self):
        for lead in ('a site like the', 'a site like', 'looks like', 'just like', 'something like', 'ו' + 'כמו', 'like'):
            self.assertEqual(own_request_handles(f'{lead} @starbucks. טלפון 03-5551234. אינסטגרם [@kala.jaffa].'), [], lead)


class TheHebrewPrefixesVavAndLamedAreTheLabelsOwn(unittest.TestCase):
    """Round 8 review SF-3: ו and ל before the network word, in the request reader and in the answers reader."""

    def test_a_label_form_with_a_vav_or_lamed(self):                                  
        for label in ('ובטיקטוק: kala_tt', 'והטיקטוק שלנו: kala_tt', 'ולטיקטוק: kala_tt', 'לטיקטוק: kala_tt'):
            req = IG_REQ + ' ' + label
            self.assertEqual(own_request_handles(req), [('tiktok', 'kala_tt')], label)
            self.assertEqual(_page_problems(req, '<p>עקבו בטיקטוק @kala_tt</p>'), [], label)
            self.assertEqual([(n, h) for n, h, _ in read_explicit_handles(label)], [('tiktok', 'kala_tt')], label)

    def test_the_network_word_of_a_prefixed_label(self):
        for word in ('ולטיקטוק', 'והטיקטוק', 'באינסטגרם', 'tiktok', 'ולפייסבוק'):
            self.assertEqual(_network_word(word), {'ולטיקטוק': 'tiktok', 'והטיקטוק': 'tiktok', 'באינסטגרם': 'instagram', 'tiktok': 'tiktok',
                                                   'ולפייסבוק': 'facebook'}[word], word)

    def test_the_label_is_still_a_whole_word(self):
        for label in ('אטיקטוק: kala_tt', 'xולטיקטוק: kala_tt'):
            self.assertEqual(own_request_handles(IG_REQ + ' ' + label), [], label)
            self.assertEqual(read_explicit_handles(label), [], label)


class TheLabelHandleAndTheBoundariesOfTheOwnReader(unittest.TestCase):
    """Round 8 review N-2: mutations that survived round 7."""

    def test_a_label_handle_needs_a_letter(self):
        for label in ('טיקטוק: 12345', 'instagram: 2024', 'tiktok - 99.9'):
            self.assertEqual(own_request_handles(IG_REQ + ' ' + label), [], label)

    def test_a_label_inside_a_longer_word_is_no_label(self):
        for label in ('xtiktok: kala_tt', 'a.tiktok: kala_tt', 'מtiktok: kala_tt', 'xmy tiktok: kala_tt', 'a.our tiktok: kala_tt',
                      'מהטיקטוק שלנו: kala_tt', 'xהטיקטוק שלי: kala_tt'):
            self.assertEqual(own_request_handles(IG_REQ + ' ' + label), [], label)

    def test_a_one_letter_handle_is_no_handle(self):
        self.assertEqual(own_request_handles(IG_REQ + ' הכינוי @a'), [])
        self.assertEqual(own_request_handles(IG_REQ + ' הכינוי @ab'), [])

    def test_a_reserved_path_is_no_handle(self):
        for tail in (' our instagram: https://instagram.com/explore', ' my instagram: explore', ' our instagram: https://www.instagram.com/p/',
                     ' our tiktok: https://tiktok.com/@reels'):
            self.assertEqual(own_request_handles(IG_REQ + tail), [], tail)

    def test_a_sample_with_no_network_is_written_as_social_when_bare(self):          # (net or bare)
        self.assertEqual(handle_slot_phrases('אתר. סושיאל [kala.jaffa]'), ['social [kala.jaffa]'])
        self.assertEqual(handle_slot_phrases('אתר. [@kala.jaffa]'), ['[@kala.jaffa]'])
        self.assertEqual(handle_slot_phrases('אתר. אינסטגרם [@kala.jaffa]'), ['instagram [@kala.jaffa]'])

    def test_an_email_or_a_foreign_host_is_not_the_given_handle(self):               # the lookbehind of _handle_is_given
        for req in ('אתר. info@kala.jaffa אינסטגרם [@kala.jaffa]', 'אתר. notinstagram.com/kala.jaffa אינסטגרם [@kala.jaffa]',
                    'אתר. a/@kala.jaffa אינסטגרם [@kala.jaffa]'):
            self.assertFalse(_handle_is_given(req, 'kala.jaffa'), req)
        for req in ('אתר. @kala.jaffa אינסטגרם [@kala.jaffa]', 'אתר. https://www.instagram.com/kala.jaffa אינסטגרם [@kala.jaffa]'):
            self.assertTrue(_handle_is_given(req, 'kala.jaffa'), req)


class AFieldLabelAlsoEndsTheField(unittest.TestCase):
    """Round 10 review SF-A and SF-B, N-2, N-3."""
    LINK = '<a href="https://instagram.com/starbucks">Instagram</a>'

    def test_a_sentence_that_starts_with_the_network_word_is_no_label(self):          # S4-S9, S11, S16; mutation H96
        for tail in (' תעשו כמו סטארבקס. באינסטגרם @starbucks יש עיצוב יפה', ' השראה:\nבאינסטגרם @starbucks יש עיצוב יפה',
                     ' ראיתם את סטארבקס? באינסטגרם @starbucks הכל מעוצב', ' לאינסטגרם @starbucks יש עיצוב שאני אוהב',
                     ' Like starbucks. Instagram @starbucks is great', ' תעשו כמו סטארבקס. באינסטגרם https://instagram.com/starbucks יש עיצוב יפה'):
            req = IG_REQ + tail
            self.assertEqual(own_request_handles(req), [], tail)
            self.assertTrue(_page_problems(req, self.LINK), tail)

    def test_a_field_label_with_a_separator_or_at_the_end_is_own(self):
        for tail in ('\ninstagram: @mine_ig is the one', '\nאינסטגרם - mine_ig יש לנו', '\nInstagram @mine_ig', '\nInstagram @mine_ig.',
                     '\ninstagram: https://instagram.com/mine_ig עוד'):
            self.assertEqual(own_request_handles(IG_REQ + tail), [('instagram', 'mine_ig')], tail)

    def test_a_comma_ends_no_field(self):                                                 # SF-1 of round 12, C1-C5, L4; mutation H100
        for tail in (' תעשו כמו סטארבקס. באינסטגרם @starbucks, למשל, יש עיצוב יפה', ' Like starbucks. Instagram @starbucks, for example, is great',
                     ' השראה:\nבאינסטגרם @starbucks, שם יש עיצוב יפה', ' תעשו כמו סטארבקס. באינסטגרם https://instagram.com/starbucks, יש עיצוב יפה',
                     ' לאינסטגרם @starbucks, יש עיצוב שאני אוהב', ' Instagram @mine_ig, thanks', '\nInstagram @starbucks, @mine_ig'):
            req = IG_REQ + tail
            self.assertEqual(own_request_handles(req), [], tail)
            self.assertTrue(_page_problems(req, self.LINK), tail)

    def test_a_pasted_share_link_in_a_sentence_is_no_label(self):                         # SF-2 of round 12, U1, U2, U4, U5; mutation H101
        for tail in (' תעשו כמו סטארבקס. באינסטגרם https://www.instagram.com/starbucks?igsh=MTE2bnB4 יש עיצוב יפה',
                     ' Like starbucks. Instagram https://www.instagram.com/starbucks?utm_source=ig_web_copy_link is great',
                     ' השראה:\nבאינסטגרם https://www.instagram.com/starbucks?igsh=MTE2bnB4 יש עיצוב יפה',
                     ' Like starbucks. Instagram www.instagram.com/starbucks?igsh=MTE2bnB4 is great'):
            req = IG_REQ + tail
            self.assertEqual(own_request_handles(req), [], tail)
            self.assertTrue(_page_problems(req, self.LINK), tail)

    def test_a_url_with_a_query_that_ends_a_sentence_is_blocked(self):                    # N-1 of round 13, Q01, Q12; mutation H105
        # the query string is skipped possessively: "?x=1." ends the URL, not the sentence, so a pasted link stays blocked (safe direction;
        # an own link written "...?igsh=abc. thanks" is blocked with it, and the customer writes it as a line of its own to unlock it)
        for tail in (' Like starbucks. Instagram https://instagram.com/starbucks?x=1. more text',
                     '\nInstagram https://instagram.com/mine_ig?igsh=abc. thanks'):
            req = IG_REQ + tail
            self.assertEqual(own_request_handles(req), [], tail)
            self.assertTrue(_page_problems(req, self.LINK), tail)

    def test_a_trailing_slash_or_slash_query_leaves_the_handle_own(self):                # N-1 of round 13, U7, Q19; mutations H106, H107
        for tail in ('\nInstagram https://instagram.com/mine_ig/', '\nInstagram https://instagram.com/mine_ig/?hl=en'):
            self.assertEqual(own_request_handles(IG_REQ + tail), [('instagram', 'mine_ig')], tail)

    def test_a_handle_that_ends_the_sentence_or_line_is_own(self):                        # C6-C8, U6, N-3 of round 12
        for tail, handle in (('\nInstagram @mine_ig!', 'mine_ig'), ('\nInstagram @mine_ig?', 'mine_ig'), ('\nInstagram @mine_ig; thanks', 'mine_ig'),
                             ('\nInstagram https://instagram.com/mine_ig?igsh=abc', 'mine_ig'),
                             ('\r\nInstagram @mine_ig\r\nthanks', 'mine_ig')):
            self.assertEqual(own_request_handles(IG_REQ + tail), [('instagram', handle)], tail)

    def test_an_english_possessive_with_a_bare_space_is_own(self):                        # N-1 of round 12; mutation H102
        self.assertEqual(own_request_handles(IG_REQ + ' our instagram @mine_ig is the one'), [('instagram', 'mine_ig')])

    def test_a_scheme_less_url_gives_no_host_handle(self):                               # N-3
        self.assertEqual(own_request_handles(IG_REQ + '\ninstagram: www.instagram.com/mine_ig'), [('instagram', 'mine_ig')])

    def test_an_empty_icon_element_before_the_at_hides_no_handle(self):              # SF-B, mutation H97
        for body in ('<a>Follow us</a><a><i class="fab fa-instagram"></i>@stranger.cafe</a>',
                     '<span>DM us</span><span><span class="ico"></span>@stranger.cafe</span>',
                     '<span>Follow</span><a href="#"><i class="bi bi-instagram"></i>@kala.jaffa</a>'):
            self.assertTrue(page_shows_any_handle(body), body)
        self.assertTrue(_page_problems(BARE_REQ, '<span>Follow</span><a href="#"><i class="bi bi-instagram"></i>@kala.jaffa</a>'))
        for body in ('<b>info</b>@cafe.co.il', '<i>x</i><b>info</b>@cafe.co.il'):
            self.assertEqual(page_shows_any_handle(body), [], body)

    def test_a_word_break_opportunity_is_no_marker(self):                              # N-2, mutation H98
        for body in ('info<wbr>@cafe.co.il', 'info<wbr/>@cafe.co.il'):
            self.assertEqual(page_shows_any_handle(body), [], body)




class ADottedHandleAfterAnyWordIsCaught(unittest.TestCase):
    """Round 9 review SF-1: "<span>Follow</span><span>@kala.jaffa</span>" is no e-mail Follow@kala.jaffa."""

    def test_a_dotted_handle_after_an_english_word_or_a_number(self):                 # mutation H92
        for body in ('<span>Follow</span><span>@kala.jaffa</span>', '<a>Follow us</a><a>@stranger.cafe</a>',
                     '<p>3<b>x</b><span>@kala.jaffa</span></p>', '<p>2024<span>@cafe.tlv</span></p>', '<p>DM us<i>@stranger.cafe</i></p>'):
            self.assertTrue(page_shows_any_handle(body), body)
        self.assertTrue(_page_problems(IG_REQ, '<span>Follow</span><span>@kala.jaffa</span>'))
        self.assertTrue(_page_problems(BARE_REQ, '<span>Follow</span><span>@kala.jaffa</span>'))
        self.assertTrue(_page_problems(IG_REQ, '<a>Follow us</a><a>@stranger.cafe</a>'))

    def test_a_block_tag_is_a_break_inside_a_handle(self):                              # mutations H80-H84
        for body in ('<ul><li>@kala</li><li>.jaffa</li></ul>', '<p>@kala<br>.jaffa</p>', '<div>@kala</div><div>.jaffa</div>',
                     '<table><tr><td>@kala</td><td>.jaffa</td></tr></table>', '<tr>@kala</tr><tr>.jaffa</tr>'):
            self.assertEqual(page_shows_any_handle(body), ['kala'], body)
        self.assertEqual(page_shows_any_handle('<p>@<b>kala</b>.jaffa</p>'), ['kala.jaffa'])

    def test_a_network_word_before_the_at_is_a_label_not_an_email_local_part(self):     # mutation H70
        for body in ('<p><b>Instagram</b>@kala.jaffa</p>', '<p><i>IG</i>@kala.jaffa</p>'):
            self.assertEqual(page_shows_any_handle(body), ['kala.jaffa'], body)

    def test_an_email_whose_local_part_ends_in_a_closing_tag_is_still_no_handle(self):
        for body in ('<b>info</b>@cafe.co.il', '<p>Mail <b>info</b>@cafe.co.il</p>', 'info@cafe.co.il', '<i>x</i><b>info</b>@cafe.co.il'):
            self.assertEqual(page_shows_any_handle(body), [], body)


class AnEmailScanIsLinear(unittest.TestCase):
    """Round 9 review SF-2: 200 KB of a long word, of dots and of e-mails each finish in well under 2 s."""

    def test_long_pages_finish_fast(self):                                            # mutation H93
        import time
        from omni_prod.fact_canon import _page_text_and_links
        pages = {'word': 'a' * 200000, 'dots': 'a.' * 100000 + '@x', 'at': 'a@' + 'a.' * 100000,
                 'many': ' '.join(f'u{i}@d{i}.com' for i in range(14000)),
                 'many_tags': ''.join(f'<b>u{i}</b>@d{i}.com ' for i in range(8000))}
        for name, page in pages.items():
            t0 = time.monotonic()
            _page_text_and_links(page)
            self.assertLess(time.monotonic() - t0, 2.0, name)

    def test_a_cap_never_hides_a_handle(self):
        self.assertEqual(page_shows_any_handle('<p>' + 'x' * 100 + ' <b>@real_one</b></p>'), ['real_one'])
        self.assertEqual(page_shows_any_handle(' '.join(f'u{i}@d{i}.com' for i in range(3000)) + ' <p>@real_one</p>'), ['real_one'])

if __name__ == '__main__':
    unittest.main()
