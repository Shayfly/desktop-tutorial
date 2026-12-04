"""Round 4 review of #647 (2026-12-04): a handle counts only as the answer to the handle question the gate asked.

B-1/S-1: free text became a handle fact on its own ("@starbucks" as inspiration, an @ in a "תורידו את @x" reply, a bare
         word). The decision (the main session): while a handle sample is pending, the next message is read as the answer:
         (a) a removal ("אין לנו", "תורידו", "בלי אינסטגרם", "don't have", "remove") resolves it as REMOVED: no fact, and the
             page shows no handle or link for that network;
         (b) otherwise exactly ONE handle-shaped token (@x, a bare x, a profile URL of instagram/facebook/tiktok/x with m. or
             www.) is the customer's handle fact and resolves the sample;
         (c) zero tokens or several: nothing changes, the gate asks again.
         A mention with no pending question is never a fact. A form answer (fields.content) is not a message.
S-3: a bare sample ("אינסטגרם [kala.jaffa]") matches a page only as "@x" or as a profile URL, never as a plain word; platform
     names and placeholder words ("[Instagram]", "[here]", "[link]") are no sample.
S-4: a bracket with a label or two handles ("[@a / @b]") gives every handle, and "[@ x]" is one.
N-2: JSON-LD sameAs / url and an onclick target are read by the page check; class=, alt= are not."""
import unittest

from omni_prod import discovery as d
from omni_prod.fact_canon import (HANDLE_SLOTS_LINE, build_canon, handle_slots, page_shows_handle, read_handle_answer,
                                  sample_handles)
from omni_prod.skills_runtime import _invented_contact

PROMPT = 'אתר תדמית לבית קפה ביפו. טלפון 03-5551234. אינסטגרם [@kala.jaffa].'
PAGE = '<html><body><h1>קפה</h1><p>03-5551234</p>{}</body></html>'
LINK = '<a href="https://instagram.com/kala.jaffa">@kala.jaffa</a>'


def brief_after(*messages, prompt=PROMPT):
    b = d.Brief(prompt=prompt)
    for m in messages:
        d.note_customer_texts(b, [m])
    return b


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
                    'HTTPS://Instagram.com/Kala.Jaffa/', 'ig: @kala.jaffa.'):
            self.assertEqual(readers(brief_after(msg)), (False, False, []), msg)

    def test_the_answer_is_recorded_as_the_customers_fact(self):
        b = brief_after('האינסטגרם שלנו @kala.jaffa')
        self.assertEqual(b.assets['facts']['handles'],
                         [{'sample': 'kala.jaffa', 'kind': 'given', 'value': '@kala.jaffa', 'network': 'instagram'}])
        self.assertIn("Social handle answer: kala.jaffa => given @kala.jaffa (instagram)", d.requirements_text(b))

    def test_another_handle_resolves_the_question_and_the_sample_stays_off_the_page(self):
        b = brief_after('האינסטגרם שלנו @cafe_kala')
        self.assertEqual(readers(b, '<a href="https://instagram.com/cafe_kala">@cafe_kala</a>'), (False, False, []))
        self.assertEqual(len(readers(b, LINK)[2]), 1)

    def test_a_facebook_profile_php_is_kept_as_the_full_url(self):
        b = brief_after('https://www.facebook.com/profile.php?id=100012345678901')
        self.assertEqual(b.assets['facts']['handles'][0]['value'], 'https://www.facebook.com/profile.php?id=100012345678901')
        self.assertNotIn('profile.php', ''.join(sample_handles(b.prompt)))

    def test_a_post_or_reel_url_is_no_profile(self):
        for msg in ('https://www.instagram.com/p/Cxyz123/', 'instagram.com/reel/abc', 'https://facebook.com/groups/12345',
                    'https://instagram.com/explore/tags/x'):
            self.assertEqual(readers(brief_after(msg))[:2], (True, True), msg)

    def test_zero_or_several_tokens_ask_again(self):
        for msg in ('כן תודה', 'ok', '052-7654321', 'רחוב הרצל 5', '@kala.jaffa @kala2', 'kala.jaffa or kala_two',
                    'https://instagram.com/aaa https://instagram.com/bbb', ''):
            b = brief_after(msg)
            self.assertEqual(readers(b)[:2], (True, True), msg)
            self.assertFalse((b.assets.get('facts') or {}).get('handles'), msg)

    def test_the_request_itself_is_not_an_answer(self):
        b = d.Brief(prompt=PROMPT)
        d.note_customer_texts(b, [PROMPT])
        self.assertFalse((b.assets.get('facts') or {}).get('handles'))
        self.assertEqual(readers(b)[:2], (True, True))

    def test_replaying_the_stored_messages_changes_nothing(self):
        b = d.Brief(prompt=PROMPT)
        msgs = [PROMPT, 'כן תודה', '@kala.jaffa', 'עוד משהו']
        self.assertTrue(d.note_customer_texts(b, msgs))
        self.assertFalse(d.note_customer_texts(b, msgs))
        self.assertEqual(readers(b)[:2], (False, False))


class ARemovalIsNotAFact(unittest.TestCase):
    REPLIES = ('אין לנו אינסטגרם, תורידו את @kala.jaffa', 'זה לא שלנו: @kala.jaffa. בלי אינסטגרם בבקשה',
               "we don't have instagram, drop @kala.jaffa", 'remove it', 'בלי אינסטגרם')

    def test_resolved_as_removed_and_no_fact(self):
        for msg in self.REPLIES:
            b = brief_after(msg)
            [e] = b.assets['facts']['handles']
            self.assertEqual((e['kind'], e['value'], e['network']), ('removed', None, 'instagram'), msg)
            req = b.prompt + '\n' + d.requirements_text(b)
            self.assertNotIn('@kala.jaffa | ', req)
            line, gate, _ = readers(b)
            self.assertEqual((line, gate), (False, False), msg)

    def test_the_page_shows_no_handle_and_no_link_for_the_network(self):
        b = brief_after(self.REPLIES[0])
        self.assertTrue(readers(b, LINK)[2])
        self.assertTrue(readers(b, '<a href="https://www.instagram.com/someone_else">ig</a>')[2])
        self.assertEqual(readers(b, '<a href="https://www.facebook.com/kala">fb</a><p>03-5551234</p>')[2], [])
        self.assertEqual(readers(b, '<p>בלי רשתות</p>')[2], [])


class AMentionWithNoOpenQuestionIsNeverAFact(unittest.TestCase):
    def test_inspiration(self):
        b = d.Brief(prompt='אתר תדמית לבית קפה ביפו. טלפון 03-5551234.')
        d.note_customer_texts(b, ['תעשו עיצוב בסגנון של @starbucks ושל instagram.com/bluebottle'])
        self.assertIsNone(b.assets.get('facts'))
        self.assertNotIn('starbucks', d.requirements_text(b))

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


class TheReaderIsOneFunction(unittest.TestCase):
    def test_read_handle_answer_unit(self):
        pending = [('[@kala.jaffa]', 'kala.jaffa', 'instagram')]
        self.assertEqual(read_handle_answer('', pending), [])
        self.assertEqual(read_handle_answer('@x1', []), [])
        self.assertEqual(read_handle_answer('@x1', pending)[0]['value'], '@x1')
        self.assertEqual(read_handle_answer('https://www.tiktok.com/@x1', pending)[0]['value'], '@x1')
        two = [('[@a1]', 'a1', 'instagram'), ('[@b1]', 'b1', 'facebook')]
        self.assertEqual(read_handle_answer('facebook.com/bb2', two)[0]['sample'], 'b1')
        self.assertEqual(read_handle_answer('@bb2', two)[0]['sample'], 'a1')
        self.assertEqual([e['sample'] for e in read_handle_answer('בלי פייסבוק', two)], ['b1'])
        self.assertEqual([e['sample'] for e in read_handle_answer('אין לנו', two)], ['a1', 'b1'])


if __name__ == '__main__':
    unittest.main()
