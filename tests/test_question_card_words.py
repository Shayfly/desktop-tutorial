"""The owner's colours question (2026-12-16): the card showed the word "category" in the answer box and in the "no preference" option. The server's value
for "by the type of business" is an internal token (discovery.py: `recommended='category'`, the option value `category`); the screen printed it as it came.
Fixed in omni_prod/assets/app.js (`shownAnswer`, `shownRecommended`): an option's value is shown as the option's label, any other bare lowercase token as
nothing. This test runs the screen's own helpers in Node on the REAL payload of every question the server can send (Hebrew, English, Arabic) and checks
that no internal token reaches a text the customer reads; a second part holds the static facts (the three places that used to print `q.recommended`)."""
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


def helpers() -> str:
    names = ('isInternalToken', 'optionLabel', 'shownAnswer', 'shownRecommended')
    out = []
    for n in names:
        start = APP.index(f'function {n}(')
        end = APP.index('\n}\n', start) + 3 if n == 'shownRecommended' else APP.index('\n', start)
        out.append(APP[start:end])
    return '\n'.join(out)


class TheScreensOwnHelpersOnTheRealQuestions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # no silent skip (law 5): without Node the test FAILS, it does not pass by not running
        assert shutil.which('node'), 'node is required to run the screen helpers'

    def run_node(self, questions) -> list[dict]:
        script = helpers() + '\nconst qs = JSON.parse(process.argv[1]);\n' + '''
const out = qs.map(q => ({
  id: q.id, rec: shownRecommended(q),
  answers: [q.recommended, ...(q.options || []).map(o => o.value), '__delegate__', '', 'blue'].map(v => shownAnswer(q, v)),
}));
console.log(JSON.stringify(out));
'''
        done = subprocess.run(['node', '-e', script, json.dumps(questions, ensure_ascii=False)], capture_output=True, text=True, timeout=60, check=True)
        return json.loads(done.stdout)

    def test_no_internal_token_reaches_a_text_the_customer_reads_in_any_language(self):
        for lang in ('he', 'en', 'ar'):
            questions = [q.to_dict(lang) for q in d.QUESTIONS + d.GAME_QUESTIONS]
            by_id = {q['id']: q for q in questions}
            for row in self.run_node(questions):
                q = by_id[row['id']]
                # an internal value is one an option carries whose label is another word (an English label may legitimately be the same lowercase word)
                internal = {o['value'] for o in q['options'] if o['label'] != o['value']}
                if q['recommended'] and TOKEN.match(q['recommended']) and q['recommended'] not in {o['label'] for o in q['options']}:
                    internal.add(q['recommended'])
                with self.subTest(lang=lang, question=row['id']):
                    for text in [row['rec']] + row['answers']:
                        self.assertNotIn(text, internal, (row['id'], text))

    def test_the_colours_question_says_by_the_type_of_business_not_category(self):
        for lang, expected in (('he', 'לפי סוג העסק'), ('en', 'By the type of business')):
            q = d.BY_ID['color'].to_dict(lang)
            row = self.run_node([q])[0]
            self.assertEqual(row['rec'], expected)
            self.assertEqual(row['answers'][0], '')          # the answer box holds nothing for the internal value (its placeholder says what to write)

    def test_a_real_answer_is_shown_as_written_and_a_choice_still_shows_its_label(self):
        text_q = {'id': 'goal', 'kind': 'text', 'recommended': None, 'options': []}
        choice_q = {'id': 'style', 'kind': 'choice', 'recommended': 'clean', 'options': [{'value': 'clean', 'label': 'נקי ומודרני'}]}
        script = helpers() + '''
console.log(JSON.stringify([shownAnswer({kind:'text'}, 'מספרה בחיפה'), shownRecommended(%s)]));
''' % json.dumps(choice_q, ensure_ascii=False)
        done = subprocess.run(['node', '-e', script], capture_output=True, text=True, timeout=60, check=True)
        self.assertEqual(json.loads(done.stdout), ['מספרה בחיפה', 'נקי ומודרני'])
        self.assertEqual(self.run_node([text_q])[0]['rec'], '')
        orphan = {'id': 'x', 'kind': 'choice', 'recommended': 'Not An Option', 'options': [{'value': 'other', 'label': 'אחר'}]}
        self.assertEqual(self.run_node([orphan])[0]['rec'], '')          # a choice never prints a value that is not one of its options


class TheStaticFacts(unittest.TestCase):
    def card(self) -> str:
        start = APP.index('function questionCard(')
        return APP[start:APP.index('\n}\n', start) + 3]

    def test_the_card_prints_no_raw_recommended_value(self):
        card = self.card()
        self.assertNotIn('q.recommended ||', card)
        self.assertNotIn('(q.recommended || \'\')', card)
        self.assertIn('shownRecommended(q)', card)
        self.assertIn('shownAnswer(q, chosen)', card)

    def test_the_raw_value_is_still_what_is_sent(self):
        # only what is SHOWN changed: the answer collected is the textarea's text or the delegate marker, as before
        collect = APP[APP.index('function collectAnswers('):]
        collect = collect[:collect.index('\n}\n') + 3]
        self.assertIn("v = d ? '__delegate__' : (fs.querySelector('textarea').value || '').trim();", collect)


if __name__ == '__main__':
    unittest.main()
