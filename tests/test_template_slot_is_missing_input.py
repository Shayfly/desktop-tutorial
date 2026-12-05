"""Production 2026-12-01/02 (bld_314cc774, bld_d3f15032, bld_898aa3a7): the customer pasted a prompt template and left its
slots as written -- "טלפון: [050-0000000]", "כתובת: [רחוב יפת 20, יפו]", "אינסטגרם [@kala.jaffa]". Intake recorded the
slot as the customer's phone and address, the approved brief ordered "a tel: link to +972500000000", and G10
(copy_placeholder) failed the page it had been told to write -- six repair rounds, $1.59, the same failure.

The fix is at intake, not in the gate: a value in square brackets, and a sample number such as 050-0000000 anywhere, is
the template's and not the customer's. It is never a fact, the fact it stands for is MISSING (the customer is asked at
gate 1, and the build does not start without the value or a recorded waiver), and a waiver omits that contact item.
G10 keeps blocking every placeholder (tests/test_skill_units*.py).

The requests are the production rows, read-only, verified by their md5 (tests/fixtures/template_slots_2026_12_02.json)."""
import hashlib
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from omni_prod import discovery as d
from omni_prod.fact_canon import (HANDLE_SLOTS_LINE, MISSING_PREFIX, build_canon, fact_spans, facts_to_show,
                                  needs_in, parse_phone)

FIXTURE = json.loads((Path(__file__).parent / 'fixtures' / 'template_slots_2026_12_02.json').read_text('utf-8'))
MARKER = '\n--- Approved project brief'
ROWS = {b['build_id'][:12]: b for b in FIXTURE['builds']}
CAFE, TRAINER = ROWS['bld_d3f15032']['prompt'], ROWS['bld_898aa3a7']['prompt']


def head(prompt):
    return prompt.split(MARKER, 1)[0]


def approved(request, waive=False):
    """The prompt a build gets: the request and the brief's own requirements_text (never hand-written)."""
    brief = d.start(request)
    d.note_customer_texts(brief, [request])
    if waive:
        d.waive_missing(brief)
    return brief, brief.prompt + '\n' + d.requirements_text(brief)


class TheProductionRows(unittest.TestCase):
    def test_the_fixture_is_the_production_rows(self):
        for b in FIXTURE['builds']:
            self.assertEqual(hashlib.md5(b['prompt'].encode('utf-8')).hexdigest(), b['full_md5'])
            self.assertEqual(hashlib.md5(head(b['prompt']).encode('utf-8')).hexdigest(), b['head_md5'])

    def test_before_the_brief_ordered_a_tel_link_to_the_sample_number(self):
        # what production approved (the cause): the slot as a fact, and a call button to it
        self.assertIn('a tel: link to +972500000000', CAFE)
        self.assertIn('a tel: link to +972500000000', TRAINER)


class ASlotIsNotAFact(unittest.TestCase):
    def test_a_sample_number_is_a_dummy(self):
        for raw in ('050-0000000', '0500000000', '+972-50-000-0000', '02-0000000'):
            self.assertEqual(parse_phone(raw).reason, 'DUMMY', raw)
        for raw in ('050-1234567', '04-8123456', '054-7000001'):
            self.assertTrue(parse_phone(raw).ok, raw)

    def test_a_bracketed_value_is_no_span_and_no_canon_fact(self):
        text = 'כתובת: [רחוב יפת 20, יפו], טלפון: [052-7654321]. מייל [a@b.co]'
        self.assertEqual(fact_spans(text), [])
        canon = build_canon(text)
        self.assertEqual((canon.values('phone'), canon.values('address'), canon.values('email')), (set(), set(), set()))
        self.assertEqual(sorted(needs_in(text)), ['address', 'phone'])

    def test_the_same_value_written_outside_the_brackets_is_the_customers(self):
        text = 'טלפון: [050-0000000]. המספר שלי 052-7654321, הכתובת רחוב יפת 20, יפו'
        self.assertEqual(build_canon(text).values('phone'), {'+972527654321'})
        self.assertTrue(build_canon(text).values('address'))


class AtIntake(unittest.TestCase):
    def test_the_cafe_slots_are_missing_and_never_recorded(self):
        brief, prompt = approved(head(CAFE))
        self.assertEqual(d.missing_facts(brief), (['phone', 'address'], []))
        self.assertNotIn('050-0000000', ' '.join(brief.assets['facts']['spans']))
        self.assertNotIn('יפת 20', ' '.join(brief.assets['facts']['spans']))
        self.assertNotIn('tel:', prompt)
        self.assertNotIn('+972500000000', prompt)
        self.assertIn(MISSING_PREFIX + 'phone; address.', prompt)
        self.assertIn(HANDLE_SLOTS_LINE + 'instagram [@kala.jaffa].', prompt)
        self.assertEqual({k for k, _ in facts_to_show(prompt)}, {'hours'})     # the generator is told no phone, no address

    def test_gate_1_asks_for_the_real_values_and_will_not_approve_without_them(self):
        brief, _ = approved(head(CAFE))
        view = d.gate_canon(brief)
        self.assertEqual(view['status'], 'CANON_INCOMPLETE')
        self.assertEqual(view['missing_needed'], ['phone', 'address'])
        lines = ' '.join(view['lines'])
        self.assertIn('כתבתם [050-0000000], וזו דוגמה מתבנית', lines)
        self.assertIn('כתבתם [רחוב יפת 20, יפו]', lines)
        self.assertIn('[@kala.jaffa]', lines)
        from omni_prod.intake import approval_flow as AF               # build admission refuses it too
        fp = brief.fingerprint()
        approved_msgs = [{'role': 'customer', 'content': head(CAFE)},
                         {'role': 'customer', 'content': 'מאשר', 'interpretation': {'spec_approved': fp}}]
        with mock.patch.object(AF, 'spec_approved', return_value=True):
            self.assertEqual(AF.spec_invalid_reason(brief, approved_msgs[:1], fp), 'missing_facts_not_waived')

    def test_building_without_them_omits_the_contact_items(self):
        brief, prompt = approved(head(TRAINER), waive=True)
        self.assertNotIn(MISSING_PREFIX, prompt)
        self.assertIn('show no call or WhatsApp button and no phone number anywhere', prompt)
        self.assertNotIn('tel:', prompt)
        self.assertEqual(build_canon(prompt).values('phone'), set())        # the worker's canon: no sample number
        _, cafe = approved(head(CAFE), waive=True)
        self.assertIn('show no street address and no map or navigation link', cafe)

    def test_an_unbracketed_sample_number_is_missing_too(self):
        # the trainer's approved brief also carried it bare ("Initial content: ... וואטסאפ 050-0000000"): no tel: link to it
        brief, prompt = approved('דף נחיתה למאמן כושר. כפתור וואטסאפ 050-0000000. אתר תוכן בלבד.')
        self.assertEqual(d.missing_facts(brief), (['phone'], []))
        self.assertNotIn('+972500000000', prompt)
        self.assertEqual(build_canon(TRAINER).values('phone'), set())    # the stored production prompt, read today

    def test_the_real_number_in_a_later_message_answers_it(self):
        brief = d.start(head(TRAINER))
        d.note_customer_texts(brief, [head(TRAINER), 'המספר האמיתי 052-7654321'])
        self.assertEqual(d.missing_facts(brief), ([], []))
        self.assertIn('a tel: link to +972527654321', d.requirements_text(brief))


class ThroughTheConversation(unittest.TestCase):
    def test_the_agent_asks_the_customer_and_gate_1_refuses_without_the_box(self):
        from omni_prod.conversation.store import MemoryConversationStore
        from omni_prod.conversation.supervisor import ConversationSupervisor
        from tests.test_conversation_os import MemoryBriefs
        s = ConversationSupervisor(briefs=MemoryBriefs(), store=MemoryConversationStore())
        say = lambda **kw: s.turn(project_id='p', account_id='a', lang='he', **kw)
        with mock.patch.dict(os.environ, {'OMNI_INTAKE_MODEL': '0'}):
            t = say(message=head(TRAINER))
            for _ in range(8):
                if not t.questions:
                    break
                q = t.questions[0]
                t = say(answers={q.id: {'content_only': 'yes', 'personal_data': 'no'}.get(
                    q.id, q.recommended or q.options[0].value)})
            row = s.briefs.latest('p')
            self.assertEqual(d.missing_facts(row.brief)[0], ['phone'])
            refused = s.approve_spec(project_id='p', account_id='a', brief_fingerprint=row.fingerprint, lang='he')
            self.assertIn('כתבתם [050-0000000], וזו דוגמה מתבנית', refused.reply)
            self.assertNotIn('spec_approved', str(s.store.messages_for('p')[-1].get('interpretation')))


if __name__ == '__main__':
    unittest.main()
