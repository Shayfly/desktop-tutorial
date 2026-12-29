"""What a game's own engine makes is not an outside capability: it is never planned, priced, excluded or told to the writer as removed
(build bld_469bc517, 2026-12-28: "LED_NOT_BUILT items=media.audio.tts,media.video.generate" on the owner's game brief, and the build contract said
"Removed by the customer (do not build, show or mention): text to speech, video generation" about a game whose characters move by video).

The road is the real one: ConversationSupervisor.turn with the real admission check the chat runs (investor_app._plan_admission) and the real parser
of the model's answer; only the model's answers are scripted and nothing is stored outside memory. NOT tested: what a real model reads in this brief.
Mutations: tests/negative_controls/game_engine_media.json."""
import logging
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
import intake_lead_cases as H  # noqa: E402
import test_led_conversation as L  # noqa: E402

from omni_prod import discovery as d  # noqa: E402
from omni_prod import investor_app as A  # noqa: E402
from omni_prod.build_contract_repository import MemoryBuildContractRepository  # noqa: E402
from omni_prod.product_architect import ProductArchitect  # noqa: E402
from omni_prod.semantic_capabilities import read_approved  # noqa: E402

BRIEF = (H.FIXTURES / 'last_light_game_brief_owner_2026-12-28.txt').read_text(encoding='utf-8')
NARRATION = BRIEF + '\nבפתיח של כל שלב יש קריינות שמספרת את הסיפור.'
ENGINE = {'OMNI_GAME_VIDEO': 'owner', 'OMNI_GAME_FREE_ART': 'owner'}
MEDIA = ('media.video.generate', 'media.audio.tts', 'media.audio.music', 'media.audio.sfx')


def converse(monkeypatch, brief, *, reading=(), **env):
    """(the reply of the summary, the stored brief) of the two turns that bring the owner to the summary. `reading`: (capability, the customer's words)
    the scripted model says are required."""
    supervisors = []

    def admission(project_id, row, lang):
        prompt = d.build_prompt(row.brief)[0]
        return A._plan_admission(L.OWNER_ACCOUNT_ID, project_id, prompt, row, MemoryBuildContractRepository(), lang)[0]

    def script(n, message, led, seen):
        if n:
            return L.reply('אסכם.', ready=True)
        return {**L.reply('הבנתי.'), 'semantic_decisions': [{'key': k, 'decision': 'required', 'evidence': e, 'reason': 'read in the request'} for k, e in reading]}

    monkeypatch.setattr(A, '_brief_repo', lambda: supervisors[0].briefs)
    monkeypatch.setattr(A, '_apply_execution_plan_gate', lambda *a: None)          # it binds a stored plan in the database, and prices nothing
    with L.T._env('owner_led', **{**L.ENV, **L.T.GAME_ENV, **env}):
        sup = L.R._Supervisor(L.LedModel(script))
        sup.admission = admission
        supervisors.append(sup)
        turns = [sup.turn(project_id=L.PROJECT, account_id=L.OWNER_ACCOUNT_ID, message=m, lang='he') for m in (brief, 'תחליטו אתם')]
        row = sup.briefs.latest(L.PROJECT)
        prompt = d.build_prompt(row.brief)[0]
        contract = ProductArchitect(account_id=L.OWNER_ACCOUNT_ID).compile(prompt, project_id=L.PROJECT, contract_version=1)
    assert any(a['type'] == 'approve_spec' for a in turns[-1].actions), turns[-1].reply
    return turns[-1].reply, row.brief, prompt, {r.key for r in contract.capability_plan.requirements}


def removed_line(prompt):
    return ''.join(line for line in prompt.splitlines() if line.startswith('Removed by the customer'))


def test_the_owners_game_brief_loses_neither_video_nor_sound_and_the_price_line_stands(monkeypatch, caplog):
    caplog.set_level(logging.WARNING)
    reply, brief, prompt, planned = converse(monkeypatch, BRIEF, **ENGINE)
    assert 'LED_NOT_BUILT' not in caplog.text and d.customer_exclusions(brief) == [] and removed_line(prompt) == ''
    assert not planned & set(MEDIA), planned
    assert 'וידאו עדיין' not in reply and 'הקראה' not in reply and 'הערכה: הבנייה תוריד בין' in reply


def test_a_model_that_reads_the_video_as_required_changes_nothing(monkeypatch):
    """Of these the model's reading can name video and speech only (semantic_capabilities.SUPPORTED): music and sound effects never come from it."""
    reading = [('media.video.generate', 'הדמויות והרקעים זזים בווידאו')]
    reply, brief, prompt, planned = converse(monkeypatch, BRIEF, reading=reading, **ENGINE)
    assert {x['key'] for x in read_approved(prompt)} == {k for k, _ in reading}          # the reading did reach the plan
    assert d.customer_exclusions(brief) == [] and removed_line(prompt) == '' and not planned & set(MEDIA), planned


@pytest.mark.parametrize('how', ['the customer names it', 'the model reads it'])
def test_a_narration_is_still_said_not_to_be_built(monkeypatch, how):
    """The kit makes sounds and music and does not speak."""
    brief_text = NARRATION if how == 'the customer names it' else BRIEF
    reading = [] if how == 'the customer names it' else [('media.audio.tts', 'קול:')]
    reply, brief, prompt, planned = converse(monkeypatch, brief_text, reading=reading, **ENGINE)
    assert d.customer_exclusions(brief) == ['media.audio.tts'] and 'text to speech' in removed_line(prompt)
    assert 'video' not in removed_line(prompt) and 'הקראה קולית' in reply


def test_with_video_off_the_brief_is_read_as_before(monkeypatch):
    reply, brief, prompt, planned = converse(monkeypatch, BRIEF, OMNI_GAME_FREE_ART='owner')
    assert set(d.customer_exclusions(brief)) == {'media.audio.tts', 'media.video.generate'} and 'video generation' in removed_line(prompt)


SITE = 'אני רוצה אתר למסעדה שלי בשם "הפלפל". עם תפריט, וידאו של המטבח ופס קול של המקום.'


def planned_for(account, prompt, env):
    with L.T._env(None, **{**L.T.GAME_ENV, **env}):
        contract = ProductArchitect(account_id=account).compile(prompt, project_id='p', contract_version=1)
    return {r.key for r in contract.capability_plan.requirements} & set(MEDIA)


@pytest.mark.parametrize('account,site,env', [
    (H.OTHER, False, ENGINE), (None, False, ENGINE), (L.OWNER_ACCOUNT_ID, True, ENGINE),
    (L.OWNER_ACCOUNT_ID, False, {'OMNI_GAME_FREE_ART': 'owner'}), (L.OWNER_ACCOUNT_ID, False, {**ENGINE, 'OMNI_GAME_FREE': 'off'})],
    ids=['another-account', 'no-account', 'a-site', 'video-off', 'the-free-engine-off'])
def test_every_other_case_plans_what_it_planned(monkeypatch, account, site, env):
    _reply, _brief, game_prompt, _planned = converse(monkeypatch, BRIEF, **ENGINE)
    prompt = SITE if site else game_prompt
    before = planned_for(None, prompt, {})          # no engine at all
    assert before >= {'media.video.generate', 'media.audio.tts'} and planned_for(account, prompt, env) == before
