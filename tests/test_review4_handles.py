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
from omni_prod.fact_canon import (HANDLE_SLOTS_LINE, build_canon, gate_view, handle_slots, page_links_network, page_shows_any_handle,
                                  page_shows_handle, read_explicit_handles, sample_handles)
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
        self.assertIn('instagram', shown[0])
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
        self.assertEqual([e['value'] for e in handles_of(brief_after('instagram: @a_one ואז instagram: @b_two'))], ['@b_two'])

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
        self.assertEqual(read_explicit_handles('האינסטגרם שלנו @realcafe'), [])

    def test_the_page_reader_normalises(self):
        self.assertEqual(page_shows_any_handle('<p>@cafe\u200b_best</p>'), ['cafe_best'])
        self.assertEqual(page_shows_any_handle('<p>＠cafe_best</p>'), ['cafe_best'])
        self.assertEqual(page_shows_any_handle('<p>＠ｃａｆｅ_best</p>'), ['cafe_best'])
        self.assertEqual(page_shows_any_handle('<p>@cafe_best</p>', allowed=['@cafe_best']), [])
        self.assertEqual(page_shows_any_handle('<p>info@kala.co.il</p>'), [])


if __name__ == '__main__':
    unittest.main()
