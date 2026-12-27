"""Prints, as JSON, the plan view the conversation route sends for a request the gate cannot build (a phone app with sign-in and
payments): built by the REAL functions -- the brief, the contract, ChiefArchitect.plan and the supervisor's _plan_view -- with no
database. tests/feasibility_words_browser.cjs serves it to the real app.js."""
import dataclasses
import json
import os
import sys

sys.path.insert(0, os.getcwd())
from omni_prod import discovery as D
from omni_prod.conversation.supervisor import _plan_view
from omni_prod.intake import contract as C
from omni_prod.planning import feasibility_words as FW
from omni_prod.planning.architect import ChiefArchitect

brief = D.start('אתר לעסק שלי, קוראים לו קפה נועה, בחיפה')
base = C.from_brief(brief)
probe = dataclasses.replace(base, product_family='mobile_app',
                            authentication_requirements={'mode': 'simple', 'source': 'probe'},
                            integrations=[{'kind': 'payments', 'detected_from': 'q', 'status': 'probe'},
                                          {'kind': 'email', 'detected_from': 'q', 'status': 'probe'}])
plan = ChiefArchitect().plan(probe)
view = _plan_view(plan)                                  # a customer's account
owner_view = _plan_view(plan, True)                      # the owner's account: the findings keep their item and reason
STOPS = ('BLOCKED', 'UNSUPPORTED', 'UNKNOWN')
every = [f for f in owner_view['feasibility']['findings'] if f['outcome'] != 'FEASIBLE']
assert owner_view['feasibility']['outcome'] in STOPS, 'the probe plan must be one that cannot be built'
# a plan that cannot be built lists what stops it; the findings that only carry a constraint ("you can go on") are not listed
findings = [f for f in every if f['outcome'] in STOPS]
constraints = [f for f in every if f['outcome'] not in STOPS]
assert findings and constraints, 'the probe plan must carry both kinds'
out = {'plan': view, 'owner_plan': owner_view,
       'blocker': {'code': 'capability_not_feasible', 'findings': FW.attach(findings)},
       'items': sorted({f['item'] for f in findings}),
       'sentences': {lang: [FW.sentence(f, lang) for f in FW.unique(findings)] for lang in FW.LANGS},
       'constraint_sentences': {lang: [FW.sentence(f, lang) for f in constraints] for lang in FW.LANGS},
       # what a finding that arrives with no words (an older server) says: the general sentence, never its item or reason
       'general': {lang: '{}: {}. {}.'.format(*getattr(FW.GENERAL, lang)) for lang in FW.LANGS}}
# plans that can be built and keep people's details: the platform chose who sees them, or the customer did
def scope_plan(value, source):
    b = D.start('אתר לעסק שלי, קוראים לו קפה נועה, בחיפה')
    b.fields.update(personal_data={'value': 'yes', 'source': 'answer'}, login={'value': 'none', 'source': 'default'},
                    access_scope={'value': value, 'source': source})
    p = ChiefArchitect().plan(dataclasses.replace(C.from_brief(b), unresolved_questions=[]))
    p['feasibility'] = {**p['feasibility'], 'outcome': 'FEASIBLE_WITH_CONSTRAINTS',        # the checks of this machine are not proven
                        'findings': [f for f in p['feasibility']['findings'] if f['outcome'] == 'FEASIBLE_WITH_CONSTRAINTS']}
    return _plan_view(p)


out['chosen'] = {'platform': scope_plan('internal_link', 'delegated'), 'customer': scope_plan('internal_link', 'answer')}
print(json.dumps(out, ensure_ascii=False))
