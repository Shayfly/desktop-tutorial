"""The key test of the review: a correct product goes through the worker's own chain (install_build_gates, then
set_acceptance_scope, with the flag on) and passes without a repair; the same product with its records open is reported.
The product is really run, under the real sandbox policy; the browser stages are switched off here (they need the one
browser of the machine) and are not what these cases judge."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import pytest

from omni_prod import discovery as d, investor_app, worker_tasks
from omni_prod.behavior_acceptance import BehaviorAcceptanceExecutor, bind_account, find_in_chain
from omni_prod.product_architect import ProductArchitect
from tests import owner_access_products as P
from tests.sandbox_double import RealPolicySandbox

OWNER = 'usr_GCWlMxENgr9vpwph'
ENV = {'OMNI_OWNER_ACCESS': 'owner', 'OMNI_SANDBOX_RUNNER_URL': 'http://sandbox.invalid',
       'OMNI_SANDBOX_SHARED_SECRET': 'x' * 40, 'OMNI_BROWSER_CHECK': '0', 'OMNI_VISUAL_QA': '0', 'OMNI_GATE_FLOW': 'off',
       'OMNI_GATE_RTL': 'off', 'OMNI_GATE_APPLE': 'off', 'OMNI_GATE_APP_STATES': 'off', 'OMNI_GATE_G8': 'off'}


@pytest.fixture(autouse=True)
def flag(monkeypatch):
    for key, value in ENV.items():
        monkeypatch.setenv(key, value)
    before = d.ASKING.set(OWNER)
    yield
    d.ASKING.reset(before)


def build(name: str, leak: str | None = None):
    text, answers = P.PRODUCTS[name][0], P.PRODUCTS[name][1]
    brief = d.answer(d.start(text, d.RECOMMEND), answers)
    full = d.build_prompt(brief)[0]
    contract = ProductArchitect(account_id=OWNER).compile(full, project_id='p', contract_version=1)
    spec = contract.product_spec
    with mock.patch.object(investor_app, 'RemoteSandboxRepositoryExecutor', lambda config: RealPolicySandbox()):
        engine = NS(executor=investor_app._verification_executor(None), architect=NS(create_spec=lambda *a, **k: spec),
                    repository_transform=None)
    worker_tasks.install_build_gates(
        engine, build_prompt=full, prompt=full,
        request={'user_id': OWNER, 'public_project_id': None, 'build_contract': contract.to_dict()},
        attempt_pool=None, workspace=None, gateway=None)
    worker_tasks.set_acceptance_scope(engine, contract.to_dict())
    bind_account(engine.executor, OWNER)
    repository = engine.repository_transform(P.repository(name, [a.id for a in spec.acceptance], leak))
    report = engine.executor.execute(repository=repository, spec=spec)
    return report, find_in_chain(engine.executor, BehaviorAcceptanceExecutor).last_report


def verdicts(last, check):
    return {r['verdict'] for r in last['private_records'] if r['check'] == check}


@pytest.mark.parametrize('name', sorted(P.PRODUCTS))
def test_a_correct_product_passes_the_workers_chain_without_a_repair(name):
    report, last = build(name)
    assert report.passed, [(f.acceptance_id, f.message) for f in report.failures]
    assert not [r for r in last['private_records'] if r['verdict'] == 'FAILED'], last['private_records']
    assert verdicts(last, 'door') == {'PROVEN'} and last['private_lines']['he'][0].startswith('בדקנו')
    if name != 'tenants':                                     # only a signed-in tenant can create: said as not checked
        for check in ('stranger', 'other_address', 'post_read', 'forwarded_for'):
            assert verdicts(last, check) == {'PROVEN'}, (check, last['private_records'])
    else:
        assert any(line.startswith('לא נבדק: אורח') for line in last['private_lines']['he'])


@pytest.mark.parametrize('leak,check', [('list', 'stranger'), ('search', 'other_address'), ('post', 'post_read'),
                                        ('forwarded', 'forwarded_for')])
def test_the_same_product_with_its_records_open_is_reported(leak, check):
    report, last = build('contact', leak)
    assert report.passed          # reported, not refused (design section 15, stage P5): the lines below are all the owner gets
    assert 'FAILED' in verdicts(last, check), last['private_records']
    assert any(line.startswith('נמצא פתוח') for line in last['private_lines']['he'])


def test_another_account_is_asked_no_new_address_and_told_nothing_new(monkeypatch):
    seen = {}
    real = BehaviorAcceptanceExecutor.check

    def watch(self, **kwargs):
        self.account_id = 'usr_somebody_else'          # the flag says `owner`: this product is not the owner's
        report = real(self, **kwargs)
        seen.update(self.last_report)
        return report
    monkeypatch.setattr(BehaviorAcceptanceExecutor, 'check', watch)
    build('contact')
    assert 'private_lines' not in seen
    assert not {'other_address', 'post_read', 'forwarded_for'} & {r['check'] for r in seen.get('private_records') or []}


def test_the_ready_message_shows_the_lines_in_the_readers_language():
    app = (Path(__file__).resolve().parents[1] / 'omni_prod/assets/app.js').read_text(encoding='utf-8')
    start = app.index('function privateLines(ev) {')
    code = app[start:app.index('\n}\n', start) + 3]
    ev = {'behavior_acceptance': {'last': {'private_lines': {'he': ['א', ''], 'en': ['a']}}}}
    calls = ','.join(f'(S.lang="{lang}", privateLines({json.dumps(ev)}))' for lang in ('he', 'en', 'ar'))
    out = subprocess.run(['node', '-e', f'const S={{}};{code}console.log(JSON.stringify([{calls}, privateLines(null)]))'],
                         capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == [['א'], ['a'], ['א'], []]
    assert 'for (const line of privateLines(b.evidence)) msg.append' in app
    assert '...privateLines(m.evidence).map(' in app          # a later change says it too, where it is accepted or refused


def test_a_change_that_opens_the_records_says_so_in_its_evidence():
    _, last = build('contact', 'list')
    said = worker_tasks.private_lines_of_change(NS(last_report=last))['behavior_acceptance']['last']
    assert any(line.startswith('נמצא פתוח') for line in said['private_lines']['he']) and said['private_records']
    assert worker_tasks.private_lines_of_change(NS(last_report={'status': 'PASS', 'private_records': [{'check': 'gate'}]})) == {}
    assert worker_tasks.private_lines_of_change(None) == {}
