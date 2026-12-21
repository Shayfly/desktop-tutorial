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
print(json.dumps(out, ensure_ascii=False, default=str))
