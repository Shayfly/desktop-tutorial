"""The owner's live test, 2026-11-30: the customer said no map, the capability was recorded as not required, and the summary
still listed "מפה" in the goal and the screens. What the customer declined never stays in what they read back -- but only
the declined PHRASE goes, never its clause (the reviewer's probes), and the build contract keeps the customer's own words
with a separate line saying what was removed."""
import json

from omni_prod import discovery as d
from omni_prod.intake import contract as C


def _brief(goal, screens, decisions=(), key=None):
    b = d.start('אתר תדמית למסעדה של דנה')
    b.fields['goal'] = {'value': goal, 'source': 'message', 'question_id': 'goal', 'confidence': 'stated'}
    b.fields['screens'] = {'value': screens, 'source': 'message', 'question_id': 'screens', 'confidence': 'stated'}
    if key:
        decisions = [{'key': key, 'decision': 'not_required', 'evidence': 'בלי', 'reason': 'x'}]
    b.semantic_decisions = list(decisions)
    return b


NO_MAP = [{'key': 'integration.maps', 'decision': 'not_required', 'evidence': 'בלי מפה', 'reason': 'הלקוח ויתר על מפה'}]

# (key, goal, screens) -> (goal shown, screens shown): the reviewer's probe_filter.py table, with what must stay
FILTER = [
    ('integration.maps', 'להציג תפריט ושעות פתיחה, ליצור קשר עם מפה וטופס', 'דף בית, דף יצירת קשר עם מפה, גלריה',
     'להציג תפריט ושעות פתיחה, ליצור קשר וטופס', 'דף בית, דף יצירת קשר, גלריה'),
    ('integration.maps', 'איך מגיעים: כתובת ומפה', 'עמוד איך מגיעים (כתובת ומפה)', 'איך מגיעים: כתובת', 'עמוד איך מגיעים (כתובת)'),
    ('integration.maps', 'להציג תפריט, לפרסם מפת אתר', 'דף בית, מפת האתר', 'להציג תפריט, לפרסם מפת אתר', 'דף בית, מפת האתר'),
    ('integration.maps', 'להציג את מפת הקורסים של המכללה', 'מפת הקורסים, דף בית',
     'להציג את מפת הקורסים של המכללה', 'מפת הקורסים, דף בית'),
    ('integration.payment', 'להציג מחירים, לקבל מזומן או תשלום בביט בחנות', 'דף מחירים, אמצעי תשלום',
     'להציג מחירים, לקבל מזומן או תשלום בביט בחנות', 'דף מחירים, אמצעי תשלום'),
    ('integration.payment', 'להציג תפריט', 'תפריט, תשלום', 'להציג תפריט', 'תפריט'),
    ('integration.email', 'להציג כתובת מייל ליצירת קשר', 'דף בית, צור קשר במייל',
     'להציג כתובת מייל ליצירת קשר', 'דף בית, צור קשר במייל'),
    ('integration.email', 'Show the contact email and phone', 'Home, Contact (email, phone)',
     'Show the contact email and phone', 'Home, Contact (phone)'),
    ('integration.messaging', 'ליצור קשר בוואטסאפ', 'דף בית, וואטסאפ', 'ליצור קשר בוואטסאפ', 'דף בית, וואטסאפ'),
    ('media.audio.tts', 'להציג תפריט, הקראה', 'דף בית', 'להציג תפריט', 'דף בית'),
]


def test_only_the_declined_phrase_goes_never_its_clause():
    for key, goal, screens, want_goal, want_screens in FILTER:
        shown = _brief(goal, screens, key=key).shown_values()
        assert (shown['goal'], shown['screens']) == (want_goal, want_screens), (key, goal, screens, shown)


def test_the_build_contract_keeps_the_customers_words_and_says_what_was_removed():
    b = _brief('להציג כתובת במפה', 'דף בית, מפה', NO_MAP)
    assert b.values()['goal'] == 'להציג כתובת במפה'            # raw: the contract reads values()
    assert b.shown_values()['screens'] == 'דף בית'
    b.hints['unpriced'] = 'integration.maps'
    b.fields['unavailable'] = {'value': 'build_without', 'source': 'answer', 'question_id': 'unavailable',
                               'confidence': 'confirmed'}
    text = d.requirements_text(b)
    assert 'Removed by the customer (do not build, show or mention): an interactive map.' in text


def test_a_goal_that_was_only_the_declined_item_is_never_a_placeholder_in_the_contract():
    b = _brief('להראות מפה', 'מפה', NO_MAP)
    assert b.values()['goal'] == 'להראות מפה'
    assert 'מה שתיארתם' not in d.requirements_text(b)
    c = C.build(b)
    assert 'מה שתיארתם' not in str(c.project_goal)
    # the customer's own view: a placeholder in the customer's language, never in the contract
    assert d.summary(b, 'he')['goal'] == d.NOTHING_LEFT['he']
    assert d.summary(b, 'en')['goal'] == d.NOTHING_LEFT['en']


def test_the_summary_never_lists_a_declined_item():
    b = _brief('להציג תפריט, להראות מפה של הסניפים, ליצור קשר', 'דף בית, מפה, תפריט, צור קשר', NO_MAP)
    s = d.summary(b, 'he')
    shown = ' '.join(str(x) for x in (s['goal'], s['sections']))
    assert 'מפה' not in shown
    assert s['goal'] == 'להציג תפריט, ליצור קשר'


def test_a_declined_item_by_the_customers_own_answer_leaves_too():
    b = _brief('להציג תפריט, תשלום באשראי באתר', 'דף בית, תשלום באתר')
    b.hints['unpriced'] = 'integration.payment'
    b = d.answer(b, {'unavailable': 'add_later'})
    assert b.shown_values()['screens'] == 'דף בית'
    assert 'תשלום' not in b.shown_values()['goal']
    assert d.customer_exclusions(b) == ['integration.payment'] and d.deferred_items(b) == ['integration.payment']


def test_nothing_declined_changes_nothing():
    b = _brief('להציג תפריט, להראות מפה', 'דף בית, מפה')
    assert b.shown_values() == b.values()


def test_a_word_that_only_contains_the_letters_stays():
    b = _brief('להציג תפריט מפותח', 'דף בית, מפתח תפריט', NO_MAP)
    assert b.shown_values()['screens'] == 'דף בית, מפתח תפריט'
    assert b.shown_values()['goal'] == 'להציג תפריט מפותח'


def test_the_gate1_card_and_message_do_not_list_it():
    from omni_prod.conversation.supervisor import ConversationSupervisor, Turn
    from tests.test_conversation_os import MemoryBriefs, MemoryConversationStore
    from tests.test_unpriced_capability import BARBER
    briefs = MemoryBriefs()
    sup = ConversationSupervisor(briefs=briefs, store=MemoryConversationStore(), credits=10, context=lambda p: {})
    sup.turn(project_id='p1', account_id='a1', message=BARBER)
    sup.turn(project_id='p1', account_id='a1', answers={'personal_data': 'yes'}, lang='he')
    sup.turn(project_id='p1', account_id='a1', answers={'access_scope': 'internal_link'}, lang='he')
    row = briefs.latest('p1')
    new = d.Brief.from_dict(json.loads(json.dumps(row.brief.to_dict())))
    new.fields['goal'] = {'value': 'לקבוע תורים, להראות מפה של הסניף', 'source': 'message', 'question_id': 'goal', 'confidence': 'stated'}
    new.fields['screens'] = {'value': 'דף בית, מפה, תורים', 'source': 'message', 'question_id': 'screens', 'confidence': 'stated'}
    new.semantic_decisions = list(NO_MAP)
    saved = briefs.save(project_id='p1', account_id='a1', brief=new, expected_revision=row.revision)
    turn = Turn(intent='x', language='he', reply='')
    lines = sup._gate1(turn, saved, 'he', 'p1')
    card = turn.actions[-1]['card']
    text = ' '.join(lines) + ' ' + json.dumps(card, ensure_ascii=False)
    assert 'approve_spec' in [a['type'] for a in turn.actions]
    assert 'מפה' not in text
    assert 'תורים' in text


def test_the_stored_record_keeps_what_was_said():
    b = _brief('להציג תפריט, מפה', 'דף בית, מפה', NO_MAP)
    assert b.fields['screens']['value'] == 'דף בית, מפה'
