"""A decline written in the chat answers the gate's question -- and only that. The reviewer's probes (2026-11-30): twelve
messages about something else must not be taken as "build without it"; a decline names its item; an earlier decline is
never cleared by a later question; the old "wait" answer decides nothing; 3D is detected apart from games."""
from omni_prod import discovery as d
from omni_prod.conversation.supervisor import ConversationSupervisor, _chat_declines
from omni_prod.intake.families import is_3d_request, is_game_request
from tests.test_conversation_os import MemoryBriefs, MemoryConversationStore
from tests.test_unpriced_capability import BARBER, unknown


def mk(keys=('integration.maps',)):
    briefs, store = MemoryBriefs(), MemoryConversationStore()

    def admission(pid, row, lang):
        left = [k for k in keys if k not in set(d.customer_exclusions(row.brief))]
        return unknown(*left) if left else {'can_build': True}
    sup = ConversationSupervisor(briefs=briefs, store=store, credits=10, context=lambda p: {}, admission=admission)
    sup.turn(project_id='p1', account_id='a1', message=BARBER)
    sup.turn(project_id='p1', account_id='a1', answers={'personal_data': 'yes'}, lang='he')
    sup.turn(project_id='p1', account_id='a1', answers={'access_scope': 'internal_link'}, lang='he')
    asked = sup.turn(project_id='p1', account_id='a1', message='תחליט אתה')
    return sup, briefs, asked


NOT_AN_ANSWER = ['שנו את הצבע לירוק, בלי כחול', 'תורידו את הכותרת הגדולה', 'בלי לשכוח את הטלפון',
                 'תוסיפו גם גלריה, ללא עלות נוספת', 'remove the footer', 'אני לא צריך אבל תוסיפו מפה בכל זאת',
                 'אין צורך להתחיל, אני רוצה קודם לראות את המפה', 'בלי סרטונים', 'לא חייב להיות כחול',
                 'תבנו עם מפה, בלי קשר לעלות', 'המפה חשובה לי מאוד, בלי מפה אין טעם', 'שמעו, אל תבנו בלי המפה']


def test_a_message_about_something_else_is_not_a_decline():
    for message in NOT_AN_ANSWER:
        sup, briefs, asked = mk()
        assert [q.id for q in asked.questions] == ['unavailable']
        t = sup.turn(project_id='p1', account_id='a1', message=message, lang='he')
        row = briefs.latest('p1')
        assert d.customer_exclusions(row.brief) == [], message
        assert 'approve_spec' not in [a['type'] for a in t.actions], message


def test_an_answer_counts_only_when_the_gate_asked_last():
    sup, briefs, _ = mk()
    row = briefs.latest('p1')
    assert _chat_declines(row, 'בלי זה', asked_unavailable=False) == ([], False)
    assert _chat_declines(row, 'בלי זה', asked_unavailable=True) == (['integration.maps'], False)


def test_short_whole_replies_and_named_items_decline():
    sup, briefs, _ = mk()
    row = briefs.latest('p1')
    for message in ('בלי זה', 'בלי זה, תבנו עכשיו', 'תבנו בלי', 'בלי המפה', 'בלי מפה אינטראקטיבית', 'תוותרו על המפה',
                    'without it', 'without the map'):
        assert _chat_declines(row, message, True)[0] == ['integration.maps'], message
    assert _chat_declines(row, 'תבנו בלי, ונוסיף אחר כך', True) == (['integration.maps'], True)


def test_a_decline_applies_only_to_the_item_it_names():
    sup, briefs, asked = mk(('integration.maps', 'media.audio.tts'))
    t = sup.turn(project_id='p1', account_id='a1', message='בלי המפה, אבל ההקראה חשובה לי', lang='he')
    assert d.customer_exclusions(briefs.latest('p1').brief) == ['integration.maps']
    assert [q.id for q in t.questions] == ['unavailable']            # the voice is still undecided, asked once more
    assert 'approve_spec' not in [a['type'] for a in t.actions]
    assert 'הקראה קולית' in t.reply and 'מפה' not in t.reply.split('\n')[-1]


def test_an_earlier_decline_survives_a_new_unbuildable_item():
    st = {'extra': False}
    briefs, store = MemoryBriefs(), MemoryConversationStore()

    def admission(pid, row, lang):
        left = [k for k in (['integration.maps'] + (['media.audio.tts'] if st['extra'] else []))
                if k not in set(d.customer_exclusions(row.brief))]
        return unknown(*left) if left else {'can_build': True}
    sup = ConversationSupervisor(briefs=briefs, store=store, credits=10, context=lambda p: {}, admission=admission)
    sup.turn(project_id='p1', account_id='a1', message=BARBER)
    sup.turn(project_id='p1', account_id='a1', answers={'personal_data': 'yes'}, lang='he')
    sup.turn(project_id='p1', account_id='a1', answers={'access_scope': 'internal_link'}, lang='he')
    sup.turn(project_id='p1', account_id='a1', message='תחליט אתה')
    sup.turn(project_id='p1', account_id='a1', answers={'unavailable': 'build_without'}, lang='he')
    st['extra'] = True
    t = sup.turn(project_id='p1', account_id='a1', message='תודה', lang='he')
    row = briefs.latest('p1')
    assert 'integration.maps' in d.customer_exclusions(row.brief)            # kept, not cleared by the new question
    assert [q.id for q in t.questions] == ['unavailable']
    assert 'הקראה קולית' in t.reply and 'מפה' not in t.reply
    t2 = sup.turn(project_id='p1', account_id='a1', answers={'unavailable': 'build_without'}, lang='he')
    assert sorted(d.customer_exclusions(briefs.latest('p1').brief)) == ['integration.maps', 'media.audio.tts']
    assert 'approve_spec' in [a['type'] for a in t2.actions]


def test_the_old_wait_answer_decides_nothing_and_does_not_raise():
    sup, briefs, _ = mk()
    t = sup.turn(project_id='p1', account_id='a1', answers={'unavailable': 'wait'}, lang='he')
    row = briefs.latest('p1')
    assert d.customer_exclusions(row.brief) == []
    assert 'approve_spec' not in [a['type'] for a in t.actions]
    b = d.start('אתר תדמית לגלידה')                     # a brief stored with the old answer still reads
    b.hints['unpriced'] = 'integration.maps'
    b.fields['unavailable'] = {'value': 'wait', 'source': 'answer', 'question_id': 'unavailable', 'confidence': 'confirmed'}
    assert d.customer_exclusions(b) == [] and d.summary(b, 'he') and d.requirements_text(b)


def test_add_later_is_recorded_in_the_brief_and_said_in_the_summary():
    sup, briefs, _ = mk()
    t = sup.turn(project_id='p1', account_id='a1', answers={'unavailable': 'add_later'}, lang='he')
    brief = briefs.latest('p1').brief
    assert d.deferred_items(brief) == ['integration.maps']
    assert 'ונרשם אצלנו כהמשך נפרד' in t.reply
    assert 'Noted by the customer as a later, separate step' in d.requirements_text(brief)
    assert 'האתר ייבנה בלעדיו' not in t.reply                 # not "the site": it may be a game or an app
    sup2, briefs2, _ = mk()
    t2 = sup2.turn(project_id='p1', account_id='a1', answers={'unavailable': 'build_without'}, lang='he')
    assert d.deferred_items(briefs2.latest('p1').brief) == []
    assert 'כהמשך' not in t2.reply


def test_the_gate_never_tells_the_customer_to_edit_the_request():
    sup, briefs, _ = mk(('database',))
    row = briefs.latest('p1')
    from omni_prod.conversation.supervisor import Turn
    turn = Turn(intent='x', language='he', reply='')
    lines = sup._unpriced_gate('p1', 'a1', row, 'he', turn)
    text = ' '.join(lines)
    assert 'ערכו את הבקשה' not in text and 'כתבו לי כאן' in text
    assert not any(a['type'] == 'edit_requirements' for a in turn.actions)


def test_three_d_is_detected_apart_from_games_in_every_spelling():
    for text in ('מודל תלת ממדי של כיסא', 'תלת־ממד', 'תלת ממד', 'חוויה תלת מימדית', '3D scene'):
        assert is_3d_request(text), text
    assert not is_3d_request('אתר לגלידה של מאיה')
    assert not is_3d_request('אתר עם גלריה תלת ממדית')           # a site mentioning it in passing
    assert is_game_request('תבנה לי משחק זיכרון') and not is_3d_request('תבנה לי משחק זיכרון')
