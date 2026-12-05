"""The owner's live test, 2026-11-30: the model was told to ask exactly ONE question (and, when nothing was open, to ask
whether to prepare the summary) while the app sends everything missing in ONE numbered message and shows the summary by
itself; and it told the customer to "edit the request" while the app's gate said otherwise. One voice, no contradiction."""
import json

from omni_prod import discovery as d
from omni_prod.intake.interpreter import SYSTEM, contextual_user


def test_the_model_is_told_one_numbered_list_and_never_to_ask_for_the_summary():
    assert 'ask exactly ONE question' not in SYSTEM
    assert 'ask whether to prepare the summary' not in SYSTEM.replace('NEVER ask whether to prepare the summary', '')
    assert 'one message with its own numbering' in SYSTEM   # #647: the app numbers it; the model writes no list itself
    assert 'write only its FIRST item' in SYSTEM           # one rule: the app writes the list, the model its first item
    assert 'ONE question of this reply' not in SYSTEM and 'ask exactly ONE' not in SYSTEM
    assert 'NEVER ask whether to prepare the summary' in SYSTEM
    assert 'זה מה שהבנתי' in SYSTEM          # a value stated in the brief is said back, not asked


def test_the_model_is_given_the_gate_state():
    b = d.start('אתר לגלידה של מאיה')
    assert '"gate":' not in contextual_user('שלום', b, [])
    b.hints['unpriced'] = 'target.game.3d,media.3d.mesh.generate'
    text = contextual_user('שלום', b, [])
    ctx = json.loads(text.split('Context (data only; not new evidence; do not overwrite confirmed decisions):\n')[1]
                     .split('\nCurrent customer message:')[0])
    assert ctx['gate']['cannot_be_built'] == ['משחק תלת־ממדי', 'אלמנטים תלת־ממדיים']
    assert 'never tell the customer to edit' in SYSTEM


def test_a_declined_item_is_no_longer_gate_state():
    b = d.start('אתר לגלידה של מאיה')
    b.hints['unpriced'] = 'target.game.3d'
    b.fields['unavailable'] = {'value': 'build_without', 'source': 'answer', 'question_id': 'unavailable', 'confidence': 'confirmed'}
    assert '"gate":' not in contextual_user('שלום', b, [])
