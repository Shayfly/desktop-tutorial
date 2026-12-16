"""The owner's colours question (2026-12-16): the card showed the word "category" in the answer box and in the "no preference" option. The server's value
for "by the type of business" is an internal token (discovery.py: `recommended='category'`, the option value `category`); the screen printed it as it came.

Fixed in omni_prod/assets/app.js, and the review of #786 fixed the first fix: what the box SHOWS is the option's label, what is SENT stays the stored
value (`data-raw`, restored by `collectAnswers` while the shown words are not edited), so an unchanged edit form sends nothing new. Only a value that is
one of THIS question's own options is translated: what a customer wrote ("shoes") is shown and sent as written, whatever its shape.

This file runs the screen's own functions in Node on the REAL payload of every question the server can send (Hebrew, English, Arabic) and on
`collectAnswers` over a minimal stand-in for the form; the real-Chromium proof (an unchanged form sends nothing, a font-only edit sends the font only) is
tests/question_card_edit_browser.cjs, and the colours question drawn by `questionCard` is checked in tests/customer_flow_browser.cjs."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from omni_prod import discovery as d

ROOT = Path(__file__).resolve().parent.parent
APP = (ROOT / 'omni_prod' / 'assets' / 'app.js').read_text(encoding='utf-8')
TOKEN = re.compile(r'^[a-z][a-z0-9_]*$')


def function_source(name: str) -> str:
    start = APP.index(f'function {name}(')
    if APP.index('\n', start) < APP.index('}', start) and APP[start:APP.index('\n', start)].rstrip().endswith('}'):
        return APP[start:APP.index('\n', start)]                          # a one-line function
    return APP[start:APP.index('\n}\n', start) + 3]


def helpers() -> str:
    return '\n'.join(function_source(n) for n in ('optionLabel', 'shownAnswer', 'shownRecommended', 'collectAnswers'))


def node(script: str, *args: str):
    assert shutil.which('node'), 'node is required to run the screen functions'        # no silent skip: without Node the test FAILS
    done = subprocess.run(['node', '-e', helpers() + '\n' + script, *args], capture_output=True, text=True, timeout=60, check=True)
    return json.loads(done.stdout)


class TheScreensOwnHelpersOnTheRealQuestions(unittest.TestCase):
    def shown(self, questions) -> list[dict]:
        return node('''
const qs = JSON.parse(process.argv[1]);
console.log(JSON.stringify(qs.map(q => ({
  id: q.id, rec: shownRecommended(q),
  answers: [q.recommended, ...(q.options || []).map(o => o.value), '__delegate__', '', 'blue'].map(v => shownAnswer(q, v)),
}))));''', json.dumps(questions, ensure_ascii=False))

    def test_no_internal_token_reaches_a_text_the_customer_reads_in_any_language(self):
        for lang in ('he', 'en', 'ar'):
            questions = [q.to_dict(lang) for q in d.QUESTIONS + d.GAME_QUESTIONS]
            by_id = {q['id']: q for q in questions}
            for row in self.shown(questions):
                q = by_id[row['id']]
                # an internal value is one an option carries whose label is another word (an English label may legitimately be the same lowercase word)
                internal = {o['value'] for o in q['options'] if o['label'] != o['value']}
                with self.subTest(lang=lang, question=row['id']):
                    for text in [row['rec']] + row['answers']:
                        self.assertNotIn(text, internal, (row['id'], text))

    def test_the_colours_question_says_by_the_type_of_business_not_category(self):
        for lang, expected in (('he', 'לפי סוג העסק'), ('en', 'By the type of business')):
            row = self.shown([d.BY_ID['color'].to_dict(lang)])[0]
            self.assertEqual(row['rec'], expected)
            self.assertEqual(row['answers'][0], expected)          # the answer box shows the words for the stored value

    def test_what_a_customer_wrote_is_shown_as_written_whatever_its_shape(self):
        q = d.BY_ID['color'].to_dict('en')
        out = node('''
const q = JSON.parse(process.argv[1]);
console.log(JSON.stringify(['shoes', 'bakery', 'מספרה בחיפה', 'pink and cream'].map(v => shownAnswer(q, v))));''', json.dumps(q))
        self.assertEqual(out, ['shoes', 'bakery', 'מספרה בחיפה', 'pink and cream'])      # review of #786 (B-2): not hidden for looking like a token

    def test_a_choice_prints_its_label_and_never_a_value_that_is_not_one_of_its_options(self):
        choice = {'id': 'style', 'kind': 'choice', 'recommended': 'clean', 'options': [{'value': 'clean', 'label': 'נקי ומודרני'}]}
        orphan = {'id': 'x', 'kind': 'choice', 'recommended': 'Not An Option', 'options': [{'value': 'other', 'label': 'אחר'}]}
        out = node('console.log(JSON.stringify([shownRecommended(JSON.parse(process.argv[1])), shownRecommended(JSON.parse(process.argv[2]))]));',
                   json.dumps(choice, ensure_ascii=False), json.dumps(orphan, ensure_ascii=False))
        self.assertEqual(out, ['נקי ומודרני', ''])


class WhatTheFormSends(unittest.TestCase):
    """`collectAnswers` over a stand-in for the form: what is sent is the stored value while the shown words stand, and the typed text once they are edited."""

    def collect(self, box: dict, delegate: bool = False):
        script = '''
const box = JSON.parse(process.argv[1]);
const fs = {dataset: {q: 'color', kind: 'text', delegable: '1'},
  querySelector: sel => sel.startsWith('input[name=') ? (JSON.parse(process.argv[2]) ? {} : null) : (sel === 'legend' ? {textContent: 'x'} : {value: box.value, dataset: {raw: box.raw, shown: box.shown}})};
const out = collectAnswers({querySelectorAll: () => [fs]});
console.log(JSON.stringify(out.answers));'''
        return node(script, json.dumps(box, ensure_ascii=False), json.dumps(delegate))

    def test_an_unchanged_box_sends_the_stored_value_not_the_words(self):
        self.assertEqual(self.collect({'value': 'לפי סוג העסק', 'raw': 'category', 'shown': 'לפי סוג העסק'}), {'color': 'category'})

    def test_an_edited_box_sends_what_was_typed(self):
        self.assertEqual(self.collect({'value': 'ורוד עדין', 'raw': 'category', 'shown': 'לפי סוג העסק'}), {'color': 'ורוד עדין'})

    def test_an_answer_the_customer_wrote_is_sent_as_written(self):
        self.assertEqual(self.collect({'value': 'shoes', 'raw': 'shoes', 'shown': 'shoes'}), {'color': 'shoes'})

    def test_a_box_that_was_emptied_sends_nothing_not_the_stored_value(self):
        self.assertEqual(self.collect({'value': '', 'raw': 'category', 'shown': 'לפי סוג העסק'}), {'color': ''})

    def test_the_no_preference_choice_is_still_the_delegate_marker(self):
        self.assertEqual(self.collect({'value': 'לפי סוג העסק', 'raw': 'category', 'shown': 'לפי סוג העסק'}, delegate=True), {'color': '__delegate__'})


class TheStaticFacts(unittest.TestCase):
    def card(self) -> str:
        start = APP.index('function questionCard(')
        return APP[start:APP.index('\n}\n', start) + 3]

    def test_the_card_prints_no_raw_recommended_value_and_keeps_the_stored_one(self):
        card = self.card()
        self.assertNotIn('q.recommended ||', card)
        self.assertIn('shownRecommended(q)', card)
        self.assertIn('shownAnswer(q, chosen)', card)
        self.assertIn("box.dataset.raw = chosen && chosen !== '__delegate__' ? chosen : '';", card)

    def test_the_browser_test_is_syntax_checked_and_run_in_ci(self):
        ci = (ROOT / '.github' / 'workflows' / 'v24-ci.yml').read_text(encoding='utf-8')
        self.assertIn('node --check tests/question_card_edit_browser.cjs', ci)
        self.assertIn('      - run: node tests/question_card_edit_browser.cjs\n', ci)


if __name__ == '__main__':
    unittest.main()
