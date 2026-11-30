"""The owner's live test, 2026-11-30: the customer said no map, the capability was recorded as not required, and the summary
still listed "מפה" in the goal and the screens. What the customer declined never stays in what they approve."""
from omni_prod import discovery as d


def _brief(goal, screens, decisions=()):
    b = d.start('אתר תדמית לגלידה של מאיה')
    b.fields['goal'] = {'value': goal, 'source': 'message', 'question_id': 'goal', 'confidence': 'stated'}
    b.fields['screens'] = {'value': screens, 'source': 'message', 'question_id': 'screens', 'confidence': 'stated'}
    b.semantic_decisions = list(decisions)
    return b


NO_MAP = [{'key': 'integration.maps', 'decision': 'not_required', 'evidence': 'בלי מפה', 'reason': 'הלקוח ויתר על מפה'}]


def _everything_shown(b):
    s = d.summary(b, 'he')
    text = ' '.join(str(x) for x in (s['goal'], s['sections'], s['included'], s['excluded'], s['assumptions']))
    return text + '\n' + d.requirements_text(b)


def test_a_declined_map_leaves_goal_and_screens_in_the_summary():
    b = _brief('להציג תפריט, להראות מפה של הסניפים, ליצור קשר', 'דף בית, מפה, תפריט, צור קשר', NO_MAP)
    assert b.values()['screens'] == 'דף בית, תפריט, צור קשר'
    assert b.values()['goal'] == 'להציג תפריט, ליצור קשר'
    shown = _everything_shown(b)
    # the binding decision line itself carries the customer's quote; everything the customer reads and the builder is told does not
    assert 'מפה' not in shown.split('Semantic capability decisions v1')[0]


def test_a_declined_item_by_the_customers_own_button_leaves_too():
    b = _brief('להציג תפריט, תשלום באתר', 'דף בית, תשלום')
    b.hints['unpriced'] = 'integration.payment'
    b.fields['unavailable'] = {'value': 'add_later', 'source': 'answer', 'question_id': 'unavailable', 'confidence': 'confirmed'}
    assert b.values()['screens'] == 'דף בית'
    assert 'תשלום' not in b.values()['goal']


def test_nothing_declined_changes_nothing():
    b = _brief('להציג תפריט, להראות מפה', 'דף בית, מפה')
    assert b.values()['screens'] == 'דף בית, מפה'
    assert b.values()['goal'] == 'להציג תפריט, להראות מפה'


def test_a_word_that_only_contains_the_letters_stays():
    b = _brief('להציג תפריט מפותח', 'דף בית, מפתח תפריט', NO_MAP)
    assert b.values()['screens'] == 'דף בית, מפתח תפריט'
    assert b.values()['goal'] == 'להציג תפריט מפותח'


def test_when_every_goal_clause_was_declined_the_goal_is_still_present():
    b = _brief('להראות מפה', 'מפה', NO_MAP)
    assert b.values()['goal'] == d.NOTHING_LEFT
    assert 'מפה' not in b.values()['goal']


def test_the_gate1_card_and_message_do_not_list_it():
    import json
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


def test_the_stored_fingerprint_is_unchanged_by_the_filter():
    with_decision = _brief('להציג תפריט, מפה', 'דף בית, מפה', NO_MAP)
    assert with_decision.fields['screens']['value'] == 'דף בית, מפה'      # the record keeps what was said
