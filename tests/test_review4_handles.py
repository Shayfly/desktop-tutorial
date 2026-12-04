"""Rounds 4 and 5 of the review of #647 (2026-12-04): a handle counts only as the answer to the question the gate asked.

Round 5 (B-1, B-2, B-3, S-1): the brief records the question (facts.handle_question). Only the FIRST customer message after
it is read as the answer; the request message, anything in brief.prompt and any message before the record are never read, and
with no record nothing is read. Each message is read ONCE (facts.handle_seen holds its sha256), so a replay changes nothing
and a second note_customer_texts returns False. The network label picks the target sample (a profile URL host, or a network
word next to the token); a token whose network has no open sample, an unlabelled token with two or more open samples, or
anything else in the message asks again. A negation counts only when bound in its own clause to a network word, the sample
handle or the question itself (a bare "אין" / "no"), and only when the message holds no handle token.
S-3: a bare sample ("אינסטגרם [kala.jaffa]") matches a page only as "@x" or as a profile URL, never as a plain word; platform
     names and placeholder words ("[Instagram]", "[here]", "[link]") are no sample.
S-4: a bracket with a label or two handles ("[@a / @b]") gives every handle, and "[@ x]" is one.
N-1: link targets are URL-decoded (%40), src= and action= are read, every host of a network counts (instagr.am).
N-2: JSON-LD sameAs / url and an onclick target are read by the page check; class=, alt= are not."""
import unittest

from omni_prod import discovery as d
from omni_prod.fact_canon import (HANDLE_SLOTS_LINE, build_canon, gate_view, handle_slots, page_links_network, page_shows_handle,
                                  read_handle_answer, sample_handles)
from omni_prod.skills_runtime import _invented_contact

PROMPT = 'אתר תדמית לבית קפה ביפו. טלפון 03-5551234. אינסטגרם [@kala.jaffa].'
TWO = 'אתר תדמית לבית קפה ביפו. טלפון 03-5551234. אינסטגרם [@a_one]. פייסבוק [@b_two].'
PAGE = '<html><body><h1>קפה</h1><p>03-5551234</p>{}</body></html>'
LINK = '<a href="https://instagram.com/kala.jaffa">@kala.jaffa</a>'


def brief_after(*messages, prompt=PROMPT):
    """The live flow: the request is noted first (it records the question), then each reply, one call per message."""
    b = d.Brief(prompt=prompt)
    d.note_customer_texts(b, [prompt])
    for m in messages:
        d.note_customer_texts(b, [m])
    return b


def handles_of(b):
    return (b.assets.get('facts') or {}).get('handles') or []


def readers(b, body=LINK):
    """(the brief line is there, the gate asks, the page problems about a handle) -- the three readers of one text."""
    req = b.prompt + '\n' + d.requirements_text(b)
    line = any(l.startswith(HANDLE_SLOTS_LINE) for l in req.splitlines())
    gate = any('נשארו בבקשה דוגמאות' in l for l in d.gate_canon(b)['lines'])
    found = _invented_contact({'index.html': PAGE.format(body)}, {'request': req, 'canon': build_canon(req)})
    return line, gate, [f.problem for f in found if 'handle' in f.problem]


class TheAnswerToTheHandleQuestion(unittest.TestCase):
    def test_before_any_answer_the_three_readers_agree_it_is_open(self):
        line, gate, page = readers(brief_after())
        self.assertEqual((line, gate, len(page)), (True, True, 1))

    def test_one_handle_shaped_token_resolves_it_in_every_reader(self):
        for msg in ('@kala.jaffa', 'kala.jaffa', 'האינסטגרם שלנו הוא kala.jaffa', 'instagram: kala.jaffa',
                    'm.instagram.com/kala.jaffa', 'https://www.instagram.com/kala.jaffa?igsh=MXZ',
                    'HTTPS://Instagram.com/Kala.Jaffa/', 'ig: @kala.jaffa.', 'https://instagr.am/kala.jaffa'):
            self.assertEqual(readers(brief_after(msg)), (False, False, []), msg)

    def test_the_answer_is_recorded_as_the_customers_fact(self):
        b = brief_after('האינסטגרם שלנו @kala.jaffa')
        [e] = handles_of(b)
        self.assertEqual({k: v for k, v in e.items() if k != 'msg'},
                         {'sample': 'kala.jaffa', 'kind': 'given', 'value': '@kala.jaffa', 'network': 'instagram'})
        self.assertIn("Social handle answer: kala.jaffa => given @kala.jaffa (instagram)", d.requirements_text(b))

    def test_another_handle_resolves_the_question_and_the_sample_stays_off_the_page(self):
        b = brief_after('האינסטגרם שלנו @cafe_kala')
        self.assertEqual(readers(b, '<a href="https://instagram.com/cafe_kala">@cafe_kala</a>'), (False, False, []))
        self.assertEqual(len(readers(b, LINK)[2]), 1)

    def test_a_facebook_profile_php_is_kept_as_the_full_url(self):
        b = brief_after('https://www.facebook.com/profile.php?id=100012345678901', prompt='אתר. פייסבוק [@kalafb]. טלפון 03-5551234.')
        self.assertEqual(handles_of(b)[0]['value'], 'https://www.facebook.com/profile.php?id=100012345678901')

    def test_a_post_or_reel_url_is_no_profile(self):
        for msg in ('https://www.instagram.com/p/Cxyz123/', 'instagram.com/reel/abc', 'https://facebook.com/groups/12345',
                    'https://instagram.com/explore/tags/x'):
            self.assertEqual(readers(brief_after(msg))[:2], (True, True), msg)

    def test_zero_or_several_tokens_ask_again(self):
        for msg in ('כן תודה', 'ok', '052-7654321', 'רחוב הרצל 5', '@kala.jaffa @kala2', 'kala.jaffa or kala_two',
                    'https://instagram.com/aaa https://instagram.com/bbb'):
            b = brief_after(msg)
            self.assertEqual(readers(b)[:2], (True, True), msg)
            self.assertFalse(handles_of(b), msg)


class OnlyTheAnswerToTheQuestionIsRead(unittest.TestCase):
    """Round 5, B-1 and B-2."""

    def test_no_record_means_nothing_is_read(self):
        b = d.Brief(prompt=PROMPT)
        d.note_customer_texts(b, ['Navy'])                 # a first message with no request before it: no question was asked
        self.assertEqual(handles_of(b), [])
        b = d.Brief(prompt=PROMPT)
        d.note_customer_texts(b, ['@cafe_kala'])           # the first message of a brief is its request, never an answer
        self.assertEqual(handles_of(b), [])
        self.assertEqual(readers(b)[:2], (True, True))

    def test_free_text_after_the_question_is_not_a_handle(self):
        for msg in ('Navy', 'בסגנון של @starbucks', 'Great, thanks', 'שם העסק: Kala', 'אני רוצה צבע כחול', 'kala'):
            b = brief_after(msg)
            self.assertEqual(handles_of(b), [], msg)
            self.assertEqual(readers(b)[:2], (True, True), msg)

    def test_only_the_first_message_after_the_question_is_the_answer_and_it_is_read_once(self):
        b = brief_after('Navy', '@kala.jaffa')             # 'Navy' did not answer; the later message still can
        self.assertEqual([e['value'] for e in handles_of(b)], ['@kala.jaffa'])
        b = brief_after('@kala.jaffa', '@other_one')        # the sample is resolved: the later message is no answer
        self.assertEqual([e['value'] for e in handles_of(b)], ['@kala.jaffa'])

    def test_the_request_itself_is_not_an_answer(self):
        b = d.Brief(prompt=PROMPT)
        d.note_customer_texts(b, [PROMPT])
        self.assertEqual(handles_of(b), [])
        self.assertEqual(readers(b)[:2], (True, True))

    def test_a_request_that_reads_like_an_answer_is_still_the_request(self):
        req = 'אינסטגרם [@kala.jaffa] @cafe_kala'
        b = d.Brief(prompt=req)
        d.note_customer_texts(b, [req])
        self.assertEqual(handles_of(b), [])
        d.note_customer_texts(b, [req, 'Navy'])
        self.assertEqual(handles_of(b), [])

    def test_a_sample_added_later_is_not_answered_by_an_old_message(self):
        b = brief_after('@kala.jaffa')
        self.assertEqual([e['value'] for e in handles_of(b)], ['@kala.jaffa'])
        b.prompt = PROMPT + ' טיקטוק [@tt_one]'                      # a change request adds a sample; the old reply is replayed
        d.note_customer_texts(b, [PROMPT, '@kala.jaffa'])
        self.assertEqual([e['value'] for e in handles_of(b)], ['@kala.jaffa'])

    def test_a_replayed_first_message_never_counts_even_when_the_prompt_grows(self):
        b = d.Brief(prompt=PROMPT)
        d.note_customer_texts(b, [PROMPT])
        b.prompt = PROMPT + ' ' + 'ועוד שורה מהלקוח: @kala.jaffa'     # the brief's prompt grows; the first message is replayed
        d.note_customer_texts(b, [PROMPT])
        self.assertEqual(handles_of(b), [])

    def test_replaying_the_stored_messages_changes_nothing(self):
        b = d.Brief(prompt=PROMPT)
        msgs = [PROMPT, 'כן תודה', '@kala.jaffa', 'עוד משהו']
        self.assertTrue(d.note_customer_texts(b, msgs))
        self.assertEqual([e['value'] for e in handles_of(b)], ['@kala.jaffa'])
        self.assertFalse(d.note_customer_texts(b, msgs))
        self.assertEqual(readers(b)[:2], (False, False))

    def test_a_replay_with_two_samples_changes_nothing(self):
        b = d.Brief(prompt=TWO)
        msgs = [TWO, 'instagram: @x_one, facebook: @y_two']
        self.assertTrue(d.note_customer_texts(b, msgs))
        before = [dict(e) for e in handles_of(b)]
        self.assertEqual(len(before), 2)
        self.assertFalse(d.note_customer_texts(b, msgs))
        self.assertFalse(d.note_customer_texts(b, msgs[1:]))
        self.assertEqual(handles_of(b), before)


class TheNetworkPicksTheTarget(unittest.TestCase):
    """Round 5, B-3."""

    def test_a_facebook_handle_does_not_answer_an_instagram_only_sample(self):
        for msg in ('יש לנו רק פייסבוק: @kalafb', 'facebook.com/kalafb', 'https://www.facebook.com/kalafb', 'פייסבוק: kalafb'):
            b = brief_after(msg)
            self.assertEqual(handles_of(b), [], msg)
            self.assertEqual(readers(b)[:2], (True, True), msg)

    def test_two_labelled_answers_are_paired_one_to_one(self):
        for msg in ('אינסטגרם: @x_one, פייסבוק: @y_two', 'facebook: @y_two, instagram: @x_one',
                    'https://instagram.com/x_one https://facebook.com/y_two'):
            b = brief_after(msg, prompt=TWO)
            self.assertEqual({e['sample']: (e['value'], e['network']) for e in handles_of(b)},
                             {'a_one': ('@x_one', 'instagram'), 'b_two': ('@y_two', 'facebook')}, msg)

    def test_a_label_picks_one_of_two_samples_and_leaves_the_other_open(self):
        b = brief_after('יש לנו רק פייסבוק: @y_two', prompt=TWO)
        self.assertEqual([(e['sample'], e['value']) for e in handles_of(b)], [('b_two', '@y_two')])
        self.assertEqual(handle_slots(d.customer_text(b)), ['[@a_one]'])

    def test_an_unlabelled_token_with_two_open_samples_asks_again(self):
        for msg in ('@x_one', 'x_one', '@x_one @y_two', 'אינסטגרם: @x_one, @y_two'):
            self.assertEqual(handles_of(brief_after(msg, prompt=TWO)), [], msg)

    def test_the_answer_follows_the_network_label_of_the_sample(self):
        self.assertEqual(handles_of(brief_after('@x_one', prompt='אתר. טלפון 03-5551234. פייסבוק [@b_two].'))[0]['network'],
                         'facebook')


class ANegationIsBoundToTheQuestion(unittest.TestCase):
    """Round 5, S-1: a negation counts only in the clause that names a network, the sample or the question."""
    REMOVALS = ('אין', 'no', 'אין לנו אינסטגרם', 'בלי אינסטגרם', "we don't have instagram", 'remove it', 'אין לנו')

    def test_resolved_as_removed_and_no_fact(self):
        for msg in self.REMOVALS:
            b = brief_after(msg)
            [e] = handles_of(b)
            self.assertEqual((e['kind'], e['value'], e['network']), ('removed', None, 'instagram'), msg)
            self.assertEqual(readers(b)[:2], (False, False), msg)

    def test_a_negation_about_something_else_is_no_removal(self):
        for msg in ('אין לנו בעיה, הנה @realcafe', "don't remove it, it's @realcafe", 'בלי מוזיקה ברקע', 'אין לנו בעיה',
                    'no problem', 'בלי תמונות בבקשה'):
            b = brief_after(msg)
            self.assertEqual(handles_of(b), [], msg)
            self.assertEqual(readers(b)[:2], (True, True), msg)

    def test_a_negation_with_a_handle_token_asks_again(self):
        for msg in ('אין לנו אינסטגרם, תורידו את @kala.jaffa', 'זה לא שלנו: @kala.jaffa. בלי אינסטגרם בבקשה',
                    "we don't have instagram, drop @kala.jaffa"):
            self.assertEqual(handles_of(brief_after(msg)), [], msg)

    def test_the_page_shows_no_handle_and_no_link_for_the_network(self):
        b = brief_after('אין לנו אינסטגרם')
        self.assertTrue(readers(b, LINK)[2])
        self.assertTrue(readers(b, '<a href="https://www.instagram.com/someone_else">ig</a>')[2])
        self.assertTrue(readers(b, '<a href="https://instagr.am/someone_else">ig</a>')[2])
        self.assertEqual(readers(b, '<a href="https://www.facebook.com/kala">fb</a><p>03-5551234</p>')[2], [])
        self.assertEqual(readers(b, '<p>בלי רשתות</p>')[2], [])

    def test_a_removal_of_one_network_leaves_the_other_open(self):
        b = brief_after('בלי פייסבוק', prompt=TWO)
        self.assertEqual([(e['sample'], e['kind']) for e in handles_of(b)], [('b_two', 'removed')])
        self.assertEqual(handle_slots(d.customer_text(b)), ['[@a_one]'])


class TheGateShowsWhatWasRecorded(unittest.TestCase):
    """Round 5, item 5: every recorded answer and every removal is on the approval screen."""

    def lines(self, b):
        return d.gate_canon(b)['lines']

    def test_a_given_handle_is_shown(self):
        b = brief_after('@cafe_kala')
        shown = [l for l in self.lines(b) if '@cafe_kala' in l]
        self.assertEqual(len(shown), 1)
        self.assertIn('instagram', shown[0])
        self.assertIn('kala.jaffa', shown[0])

    def test_a_removal_is_shown(self):
        b = brief_after('אין לנו אינסטגרם')
        shown = [l for l in self.lines(b) if 'kala.jaffa' in l]
        self.assertEqual(len(shown), 1)
        self.assertIn('instagram', shown[0])

    def test_nothing_recorded_nothing_shown(self):
        self.assertFalse([l for l in self.lines(brief_after('Navy')) if 'רשמנו' in l])

    def test_the_view_reads_the_brief_lines_in_english_too(self):
        text = PROMPT + '\nSocial handle answer: kala.jaffa => given @cafe_kala (instagram). x'
        view = gate_view(text, customer_text=text, lang='en')
        self.assertTrue(any('We recorded your answer: @cafe_kala' in l for l in view['lines']))


class AMentionWithNoOpenQuestionIsNeverAFact(unittest.TestCase):
    def test_inspiration(self):
        b = d.Brief(prompt='אתר תדמית לבית קפה ביפו. טלפון 03-5551234.')
        d.note_customer_texts(b, [b.prompt])
        d.note_customer_texts(b, ['תעשו עיצוב בסגנון של @starbucks ושל instagram.com/bluebottle'])
        self.assertNotIn('starbucks', d.requirements_text(b))
        self.assertEqual(handles_of(b), [])

    def test_a_form_answer_is_not_a_message(self):
        b = d.Brief(prompt=PROMPT)
        b.fields['content'] = {'value': 'תפריט, ואינסטגרם @kala.jaffa בפוטר', 'source': 'answer', 'question_id': 'content',
                               'confidence': 'confirmed'}
        self.assertEqual(readers(b)[:2], (True, True))
        self.assertEqual(len(readers(b)[2]), 1)           # the brief, the gate and the page all still say: open

    def test_the_same_handle_in_the_first_message_outside_the_brackets_is_theirs(self):
        b = d.Brief(prompt=PROMPT + ' האינסטגרם שלנו @kala.jaffa')
        self.assertEqual(readers(b), (False, False, []))
        b = d.Brief(prompt=PROMPT + ' קלה ג׳אפה kala.jaffa בע״מ')      # the same word in a sentence is not a handle
        self.assertEqual(readers(b)[:2], (True, True))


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
    def test_read_handle_answer_unit(self):
        pending = [('[@kala.jaffa]', 'kala.jaffa', 'instagram')]
        self.assertEqual(read_handle_answer('', pending), [])
        self.assertEqual(read_handle_answer('@x1', []), [])
        self.assertEqual(read_handle_answer('@x1', pending)[0]['value'], '@x1')
        self.assertEqual(read_handle_answer('https://www.tiktok.com/@x1', pending), [])      # no open tiktok sample
        self.assertEqual(read_handle_answer('https://www.tiktok.com/@x1', [('[@t1]', 't1', 'tiktok')])[0]['value'], '@x1')
        two = [('[@a1]', 'a1', 'instagram'), ('[@b1]', 'b1', 'facebook')]
        self.assertEqual(read_handle_answer('facebook.com/bb2', two)[0]['sample'], 'b1')
        self.assertEqual(read_handle_answer('@bb2', two), [])
        self.assertEqual([e['sample'] for e in read_handle_answer('בלי פייסבוק', two)], ['b1'])
        self.assertEqual([e['sample'] for e in read_handle_answer('אין לנו', two)], ['a1', 'b1'])
        self.assertEqual(read_handle_answer('אין לנו בעיה, הנה @realcafe', pending), [])


if __name__ == '__main__':
    unittest.main()
