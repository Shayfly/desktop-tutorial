"""What a change to a full page may take away (omni_prod/site_content/change_allows.py): a model reads, code verifies.

The model is scripted: these tests prove what the CODE accepts of an answer, not what a live model answers. For every sentence
the list holds an honest reading and, where one is possible, a dishonest one (an invented quote, an id the site does not hold,
an action that does not exist), and only what is verified may go. No network, no paid call.
"""
from __future__ import annotations

import json
import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(__file__))

from omni_prod.autonomous_agents import _CHANGE_SYSTEM, ChangeClassifierAgent  # noqa: E402
from omni_prod.site_content import change_allows as CA  # noqa: E402
from omni_prod.site_content import full_page as FP  # noqa: E402

SITE = {'sections': [{'id': 'top', 'name': 'הפתיח'}, {'id': 'menu', 'name': 'התפריט'}, {'id': 'gallery', 'name': 'גלריה'},
                     {'id': 'about', 'name': 'עלינו'}],
        'pictures': [{'id': 'hero', 'section': 'top'}, {'id': 'dish-1', 'section': 'menu'}, {'id': 'pier', 'section': 'gallery'}],
        'facts': ['050-1234567', '128 ₪', '96 ₪', 'שדרות הנמל 12, יפו', 'א׳–ה׳ 12:00–23:00'],
        'look': {'--color-primary': '#0a3a46', '--color-accent': '#b23c1c', '--font-display': "'Karantina'"},
        'whatsapp': 'https://wa.me/972501234567'}


def entry(what, which, action, quote):
    return {'what': what, 'which': which, 'action': action, 'quote': quote}


def read(message, *entries, site=SITE):
    scope = CA.Scope(message, site)
    scope.read(list(entries))
    return scope


def accepted(scope):
    return sorted((a['what'], a['which'], a['action']) for a in scope.allows)


# (the message, what the scripted model answers, what code must accept)
SENTENCES = [
    # Hebrew
    ('תסירו את הגלריה', [('section', 'gallery', 'remove', 'תסירו את הגלריה')], [('section', 'gallery', 'remove')]),
    ('תמחקו את התמונה של המזח', [('picture', 'pier', 'remove', 'תמחקו את התמונה של המזח')], [('picture', 'pier', 'remove')]),
    ('תחליפו את התמונה הראשית', [('picture', 'hero', 'replace', 'תחליפו את התמונה הראשית')], [('picture', 'hero', 'replace')]),
    ('המחיר של הדניס עכשיו 140 ₪', [('fact', '128 ₪', 'replace', 'המחיר של הדניס עכשיו 140 ₪')], [('fact', '128 ₪', 'replace')]),
    ('תעשו את הכחול כהה יותר', [('look', '--color-primary', 'restyle', 'הכחול כהה יותר')], [('look', '--color-primary', 'restyle')]),
    ('אל תסירו את הגלריה', [], []),                                                    # a negative: the model lists nothing
    ('למה הסרתם את הגלריה?', [], []),                                                  # a question
    ('תוסיפו קטע על קינוחים', [], []),                                                 # an addition
    ('תעשו את זה יותר נקי', [], []),                                                   # too vague: nothing may go
    ('תשנה את הכותרת', [], []),                                                        # a change word lets no picture go any more
    ('תשנה את הכותרת', [('picture', 'hero', 'remove', 'תסיר את התמונה')], []),          # an invented quote
    ('תסירו את הגלריה ותחליפו את הטלפון ל-052-7654321, והצבע האדום יהיה ירוק',
     [('section', 'gallery', 'remove', 'תסירו את הגלריה'), ('fact', '050-1234567', 'replace', 'תחליפו את הטלפון ל-052-7654321'),
      ('look', '--color-accent', 'restyle', 'הצבע האדום יהיה ירוק')],
     [('fact', '050-1234567', 'replace'), ('look', '--color-accent', 'restyle'), ('section', 'gallery', 'remove')]),
    ('וואטסאפ חדש: 052-7654321', [('whatsapp', 'https://wa.me/972501234567', 'replace', 'וואטסאפ חדש: 052-7654321')],
     [('whatsapp', 'https://wa.me/972501234567', 'replace')]),
    ('וואטסאפ חדש בקרוב', [('whatsapp', 'https://wa.me/972501234567', 'replace', 'וואטסאפ חדש בקרוב')], []),      # no number in the quote
    ('תסירו את המחיר', [('fact', '200 ₪', 'remove', 'תסירו את המחיר')], []),             # a fact the site does not hold
    ('תסירו את הבלוג', [('section', 'blog', 'remove', 'תסירו את הבלוג')], []),           # an id the site does not hold
    ('תסירו את הגלריה', [('section', 'gallery', 'hide', 'תסירו את הגלריה')], []),        # an action that does not exist
    ('תסירו את הגלריה', [('page', 'gallery', 'remove', 'תסירו את הגלריה')], []),         # a kind that does not exist
    ('תסירו את הגלריה', [('section', 'gallery', 'remove', '')], []),                    # no quote
    ('תסירו את הגלריה', [('section', 'gallery', 'remove', 'את')], []),                  # a quote too short to say anything
    # English
    ('Remove the gallery, please', [('section', 'gallery', 'remove', 'Remove the gallery')], [('section', 'gallery', 'remove')]),
    ('Do not remove the gallery', [], []),
    ('Can you tell me what the gallery shows?', [], []),
    ('Swap the main photo and drop the red colour',
     [('picture', 'hero', 'replace', 'Swap the main photo'), ('look', '--color-accent', 'replace', 'drop the red colour')],
     [('look', '--color-accent', 'replace'), ('picture', 'hero', 'replace')]),
    ('Make it cleaner', [('picture', 'pier', 'remove', 'remove the pier photo')], []),     # vague, and an invented quote
    ('Change the headline font', [('look', '--font-display', 'restyle', 'the headline font')], [('look', '--font-display', 'restyle')]),
    ('Our hours changed', [('fact', 'א׳–ה׳ 12:00–23:00', 'replace', 'Our hours changed')], [('fact', 'א׳–ה׳ 12:00–23:00', 'replace')]),
    ('We stopped using WhatsApp, take it off', [('whatsapp', 'https://wa.me/972501234567', 'remove', 'take it off')],
     [('whatsapp', 'https://wa.me/972501234567', 'remove')]),
    # Arabic
    ('احذفوا معرض الصور', [('section', 'gallery', 'remove', 'احذفوا معرض الصور')], [('section', 'gallery', 'remove')]),
    ('لا تحذفوا معرض الصور', [], []),
    ('هل يمكن أن تضيفوا قسما للحلويات؟', [], []),
    ('غيروا الصورة الرئيسية والعنوان أصبح شارع آخر',
     [('picture', 'hero', 'replace', 'غيروا الصورة الرئيسية'), ('fact', 'شدروت', 'replace', 'العنوان أصبح شارع آخر')],
     [('picture', 'hero', 'replace')]),
    ('اجعلوا الموقع أنظف', [('section', 'about', 'remove', 'احذفوا قسم من نحن')], []),
]


class TheCodeVerifiesWhatTheModelRead(unittest.TestCase):
    maxDiff = None

    def test_each_sentence_lets_go_only_of_what_was_read_and_verified(self):
        self.assertGreaterEqual(len(SENTENCES), 25)
        for message, answered, want in SENTENCES:
            with self.subTest(message=message, answered=answered):
                self.assertEqual(accepted(read(message, *(entry(*a) for a in answered))), sorted(want))

    def test_no_answer_and_a_malformed_one_allow_nothing(self):
        for raw in (None, 'remove everything', {'what': 'section'}, [None, 'x', 7, {}]):
            scope = CA.Scope('תסירו את הגלריה', SITE)
            scope.read(raw)
            self.assertEqual(scope.allows, [], raw)
        self.assertFalse(CA.Scope('x', SITE).may('section', 'gallery'))

    def test_the_new_whatsapp_number_is_the_one_in_the_quoted_words(self):
        old = SITE['whatsapp']
        self.assertEqual(read('וואטסאפ חדש: 052-7654321', entry('whatsapp', old, 'replace', '052-7654321')).whatsapp(old), 'https://wa.me/972527654321')
        self.assertEqual(read('טלפון 052-7654321', entry('whatsapp', old, 'replace', 'וואטסאפ 052-7654321')).whatsapp(old), old)
        self.assertEqual(read('052-7654321 או 053-1111111', entry('whatsapp', old, 'replace', '052-7654321 או 053-1111111')).whatsapp(old), old)
        self.assertEqual(read('בלי וואטסאפ', entry('whatsapp', old, 'remove', 'בלי וואטסאפ')).whatsapp(old), None)
        added = read('הוסיפו וואטסאפ 052-7654321', entry('whatsapp', 'none', 'replace', 'וואטסאפ 052-7654321'),
                     site={**SITE, 'whatsapp': None})
        self.assertEqual(added.whatsapp(None), 'https://wa.me/972527654321')

    def test_a_removed_section_takes_its_own_pictures_with_it_and_no_other(self):
        site = {'pages': [{'sections': ['top', 'gallery']}], 'assets': [{'id': 'hero'}, {'id': 'pier'}],
                'design': {'brief': {'assets': [{'id': 'hero', 'place': 'home/top'}, {'id': 'pier', 'place': 'home/gallery'}]}}}
        gone = read('תסירו את הגלריה', entry('section', 'gallery', 'remove', 'תסירו את הגלריה'))
        page = '<section id="top"><img data-148-asset="hero" src="assets/a.png"></section>'
        self.assertEqual(FP.change_findings(page, site, gone), [])
        self.assertEqual(len(FP.change_findings('<section id="top"></section>', site, gone)), 1)


class TheChangesOneCall(unittest.TestCase):
    def ask(self, scope, answer):
        seen = []

        def complete_json(**kw):
            seen.append(kw)
            return answer
        agent = ChangeClassifierAgent(SimpleNamespace(complete_json=complete_json))
        agent.scope = scope
        spec = SimpleNamespace(to_dict=lambda: {'title': 't'}, acceptance=[])
        return agent.classify(spec=spec, followup='תסירו את הגלריה'), seen

    ANSWER = {'category': 'change_request', 'reason': 'r', 'acceptance_ids': [],
              'allows': [entry('section', 'gallery', 'remove', 'תסירו את הגלריה')]}

    def test_the_call_every_change_already_makes_also_reads_what_may_go(self):
        scope = CA.Scope('תסירו את הגלריה', SITE)
        _, seen = self.ask(scope, self.ANSWER)
        self.assertEqual(len(seen), 1)                                                  # no new call
        self.assertEqual(json.loads(seen[0]['user'])['site'], SITE)
        self.assertTrue(seen[0]['system'].startswith(_CHANGE_SYSTEM + ' The user message also holds `site`'))
        self.assertEqual(accepted(scope), [('section', 'gallery', 'remove')])

    def test_every_other_change_sends_what_it_always_sent(self):
        _, seen = self.ask(None, self.ANSWER)
        self.assertEqual(seen[0]['system'], _CHANGE_SYSTEM)
        self.assertEqual(sorted(json.loads(seen[0]['user'])), ['approved_spec', 'followup'])
        self.assertEqual(seen[0]['max_tokens'], 2000)


if __name__ == '__main__':
    unittest.main()
