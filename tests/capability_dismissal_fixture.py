"""Prints, as JSON, what the REAL endpoints answer for the plan screen's "I did not ask for this" button (owner approval 2026-12-21):
the plan before (blocked: a hotel lobby read as a game lobby, no price), after one tap, and after "bring back", each with the
discovery view of its brief revision. Built by tests/capability_dismissal_harness.py (real planner, real quote, real routes; no database,
no model, no paid call). tests/capability_dismissal_browser.cjs serves these bodies to the real app.js in Chromium."""
import json
import os
import sys

sys.path.insert(0, os.getcwd())
from omni_prod import investor_app
from tests.capability_dismissal_harness import Harness, HE_BRIEF

with Harness() as h:
    h.start(HE_BRIEF)
    out = {'brief': HE_BRIEF}
    out['disc_before'] = investor_app._discovery_view(h.repo.latest('prj_1'), 'he')
    out['before'] = h.plan()
    out['after'] = h.dismiss('game.matchmaking')
    out['disc_after'] = investor_app._discovery_view(h.repo.latest('prj_1'), 'he')
    out['restored'] = h.dismiss('game.matchmaking', 'restore')
    out['disc_restored'] = investor_app._discovery_view(h.repo.latest('prj_1'), 'he')
assert not out['before']['can_build'] and out['after']['can_build'], 'the fixture must be a blocked plan that one tap releases'

# 2026-12-24: the same button on an infrastructure row. A task app with a daily reminder: scheduled jobs are not ready on our side, the plan
# is blocked, and one tap on that row releases it. The brief is brought to its summary by the real chat (no model: the app's own supervisor).
REMINDER_APP = 'אפליקציה לניהול משימות אישיות: רשימת משימות, סימון שבוצע, ותזכורת יומית על מה שנשאר.'
with Harness() as h:
    from unittest.mock import patch
    from omni_prod.conversation.store import MemoryConversationStore
    h.enter_context(patch.object(investor_app, '_conversation_store', return_value=MemoryConversationStore()))
    h.enter_context(patch.object(investor_app, '_project_context', return_value=lambda pid: {}))
    h.chat_start(lambda: investor_app._supervisor('tenant', 'usr_1'), REMINDER_APP)
    h.complete()
    out['disc_infra_before'] = investor_app._discovery_view(h.repo.latest('prj_1'), 'he')
    out['infra_before'] = h.plan()
    out['infra_after'] = h.dismiss('scheduled_http')
    out['disc_infra_after'] = investor_app._discovery_view(h.repo.latest('prj_1'), 'he')
    out['infra_restored'] = h.dismiss('scheduled_http', 'restore')
    out['disc_infra_restored'] = investor_app._discovery_view(h.repo.latest('prj_1'), 'he')
assert not out['infra_before']['can_build'] and out['infra_after']['can_build'], 'the infrastructure fixture must be a blocked plan that one tap releases'
print(json.dumps(out, ensure_ascii=False, default=str))
