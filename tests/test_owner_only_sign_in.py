"""Who signs in and who reads what people leave (2026-12-28).

Two rules, neither of which lists who the people are. Sign-in is removed for the public only in the plain case where the
owner alone signs in. What people leave is private by default wherever it is kept and somebody signs in, and the running
product is asked for it with no session and as a new account. Every brief goes the real way: discovery.start ->
build_prompt -> ProductArchitect.compile."""
from __future__ import annotations

import functools
import http.server
import json
import re
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from omni_prod import discovery as d
from omni_prod import intent_terms as it
from omni_prod import product_architect as pa
from omni_prod import web_saas_acceptance as ws
from omni_prod.behavior_acceptance import BehaviorAcceptanceExecutor
from tests.sandbox_double import PassedInner

ARCHITECT = pa.ProductArchitect()
FORM = 'אתר עם טופס יצירת קשר, '


@functools.lru_cache(maxsize=None)
def built(text: str):
    brief = d.start(text, d.RECOMMEND)
    full = d.build_prompt(brief)[0]
    return full, ARCHITECT.compile(full, project_id='p', contract_version=1)


def requirement(contract, rid: str) -> str:
    return next((r.text for r in contract.product_spec.requirements if r.id == rid), '')


def sign_in_line(full: str) -> str:
    return next(line for line in full.splitlines() if line.startswith('Sign-in:'))


# ---- the owner is plainly the only one: no public sign-up ------------------------------------------------------------
ALONE = [
    FORM + 'רק המנהל נכנס ורואה את ההודעות',
    FORM + 'רק אני רואה אותם אחרי התחברות עם סיסמה',
    'Contact form. Only the manager logs in and sees the messages.',
    'Contact form. Only I see them after signing in with a password.',
    FORM + 'רק אני רואה את הפניות',
    FORM + 'רק בעל העסק נכנס עם סיסמה לראות את הפניות',
    'אתר למסעדה עם הזמנת שולחנות, רק אני רואה את ההזמנות',
    'חנות עם הזמנות, ההזמנות רק אני רואה',
    'A shop that takes orders. Only I see the orders.',
    'مطعم مع حجوزات للطاولات، أنا فقط أرى الحجوزات',
    'متجر مع طلبات، المدير فقط يرى الطلبات',
    'نموذج اتصال. فقط أنا أسجل الدخول لرؤية الرسائل.',
    'Only the admin can log in. Contact form everyone can fill.',
    'טופס יצירת קשר. לא צריך סיסמה, והפניות רק אני רואה.',
    'Contact form. After signing in, only I see them.',
    'אתר לעורך דין עם טופס יצירת קשר, רק אני יכול להתחבר למערכת ולראות את הלידים',
    'טופס יצירת קשר. רק אני אתחבר כדי לראות את הפניות.',
    'לא צריך סיסמה, והפניות מהטופס רק אני רואה',
    'only I can see the form submissions, the site is open to everyone without a sign-in',
    'רק אני רואה את הפניות באתר, עם סיסמת מנהל. המבקרים רק ממלאים טופס, בלי חשבון.',
]


@pytest.mark.parametrize('text', ALONE)
def test_the_owner_alone_gets_no_public_sign_up_and_keeps_a_management_sign_in(text):
    assert it.sign_in_reading(text) == 'alone'
    full, contract = built(text)
    assert sign_in_line(full) == 'Sign-in: NONE for the public. Do not add public sign-up or visitor accounts.'
    assert d.OWNER_LINE in full
    assert 'Admin-only management authentication' in requirement(contract, 'platform-auth')
    assert 'auth_session' in {r.kind for r in contract.infrastructure}
    assert requirement(contract, 'platform-private').endswith(' '.join(text.split()))
    assert pa.PRIVATE_DEFAULT in contract.defaults_applied


# ---- anyone else may sign in: the sign-in stays, and what people leave is private ------------------------------------
KEPT = [
    'Contact form, only I see the messages. Each tenant has an account.',
    'Contact form, only I see the messages. Tenants log in to see their payments.',
    'Contact form, only I see the messages. Learners watch their lessons.',
    'A shop that takes orders, only I see the orders. Shoppers sign up.',
    FORM + 'רק אני רואה את ההודעות. סטודנטים נרשמים לקורסים.',
    FORM + 'רק אני רואה את הפניות. מטופלות רואות את התורים שלהן.',
    FORM + 'רק אני רואה את הפניות. כניסה עם סיסמה ללקוחות.',
    FORM + 'רק המזכירה נכנסת לראות את הפניות',
    'Contact form. Only my secretary logs in.',
    FORM + 'רק שני העובדים שלי נכנסים לראות את הפניות',
    FORM + 'רק אני ואשתי רואים את הפניות',
    'מערכת לידים לסוכנים, כל סוכן רואה את הלידים שלו',
    'A booking site with branches, each branch sees its own bookings',
    'אפליקציית היכרויות עם הודעות, רק המנהל רואה את הסטטיסטיקות',
    'פורום עם הודעות, רק המנהל רואה את הסטטיסטיקות',
    FORM + 'האם רק המנהל נכנס לראות את ההודעות?',
    'אצל המתחרים רק המנהל נכנס לראות את ההודעות. אתר עם טופס יצירת קשר.',
    'אני לא רוצה שרק המנהל ייכנס לראות את הפניות',
    'Contact form. Does only the owner log in?',
    'Contact form. I do not want that only the manager sees the messages.',
    'טופס יצירת קשר. לא רוצים: - רק אני רואה את הפניות',
    FORM + 'רק אני רואה את הפניות עם סיסמה ללקוחות',
    'Contact form. Only I see them with a password for clients.',
    FORM + 'רק אני רואה את הפניות. השותפה שלי תתחבר מהבית.',
]


@pytest.mark.parametrize('text', KEPT)
def test_a_sign_in_that_may_be_another_persons_is_kept_and_records_are_private(text):
    full, contract = built(text)
    assert sign_in_line(full) == 'Sign-in: simple sign-in.'
    assert d.PRIVATE_LINE in full and 'all users have the same rights' not in full
    rule = requirement(contract, 'platform-private')
    assert rule.endswith(' '.join(text.split()))                   # the request's own words go with the rule
    assert 'never narrowed to the administrator alone' in rule
    assert 'platform-private' in {a.requirement_id for a in contract.acceptance}
    assert 'Admin-only management authentication' not in requirement(contract, 'platform-auth')


@pytest.mark.parametrize('text', ['אתר למאפייה עם שעות פתיחה וכפתור וואטסאפ', 'A bakery page with our hours and a WhatsApp button.',
                                  'موقع لمخبزي مع رقم الهاتف والبريد'])
def test_a_site_that_stores_nothing_gets_no_rule_and_no_sign_in(text):
    full, contract = built(text)
    assert requirement(contract, 'platform-private') == '' and pa.PRIVATE_DEFAULT not in contract.defaults_applied
    assert 'auth_session' not in {r.kind for r in contract.infrastructure}
    assert d.OWNER_LINE not in full


def test_records_of_a_team_without_a_form_get_the_rule_but_not_the_gate():
    full, contract = built('a to-do list for my team with sign in')
    assert requirement(contract, 'platform-private') and pa.PRIVATE_DEFAULT not in contract.defaults_applied


@pytest.mark.parametrize('text', ['אתר פנימי, רק המנהל מתחבר', 'Internal dashboard. Only the admin can log in.'])
def test_without_a_word_of_what_visitors_leave_nothing_is_read_into_a_sentence_about_the_owner(text):
    assert it.sign_in_reading(text) == ''


@pytest.mark.parametrize('text,answers', [('Website with a contact form and sign in.', {'personal_data': 'no'}),
                                          ('Website with a contact form. Only my secretary logs in.', {'personal_data': 'no'})])
def test_a_brief_that_keeps_no_details_of_people_gets_no_private_rule(text, answers):
    full = d.build_prompt(d.answer(d.start(text, d.RECOMMEND), answers))[0]
    contract = ARCHITECT.compile(full, project_id='p', contract_version=1)
    assert pa.NO_PEOPLE_LINE in full and d.PRIVATE_LINE not in full
    assert requirement(contract, 'platform-private') == '' and pa.PRIVATE_DEFAULT not in contract.defaults_applied


def test_a_declared_access_default_keeps_its_place_right_under_the_sign_in_line():
    brief = d.start(FORM + 'רק אני רואה את הפניות', d.RECOMMEND)
    brief.fields['access_scope'] = {'value': 'declared_default', 'source': 'answer'}
    assert d.OWNER_LINE not in d.requirements_text(brief)


def test_one_question_who_signs_in_and_only_when_unclear():
    asked = d.pending(d.start(FORM + 'רק המזכירה נכנסת לראות את הפניות'))
    assert [q.id for q in asked if q.field == 'login'] == ['login_who']
    q = d.BY_ID['login_who']
    assert [o.value for o in q.options] == ['none', 'roles', 'simple'] and q.text('ar')
    for text in (FORM + 'רק אני רואה את הפניות', 'Contact form. Only my secretary logs in.', 'a to-do list'):
        assert [q.id for q in d.pending(d.start(text)) if q.field == 'login'] == ['login'], text


def test_the_second_wording_of_the_question_closes_nothing_to_the_conversation():
    from omni_prod.conversation.supervisor import ConversationSupervisor as S
    for text in ('התמונה', FORM + 'רק המזכירה נכנסת לראות את הפניות'):
        assert 'login' not in S._closed_in_brief(d.start(text)), text
    assert len([q for q in d.QUESTIONS if q.field == 'login']) == 1


def test_the_customers_own_no_sign_in_is_not_overruled():
    assert d.start('Contact form, no login. Learners see their lessons.').values()['login'] == 'none'


def test_the_approval_screen_says_why_the_owner_gets_a_password_after_they_said_none():
    brief = d.start('טופס יצירת קשר. לא צריך סיסמה, והפניות רק אני רואה.', d.RECOMMEND)
    shown = d.summary(brief)
    assert any(line.startswith('כניסה עם סיסמה לכם בלבד') for line in shown['included'])
    assert 'התחברות והרשאות' not in shown['excluded']
    assert not any('לכם בלבד' in line for line in d.summary(d.start(FORM + 'רק אני רואה את הפניות', d.RECOMMEND))['included'])


def test_the_platforms_own_lines_do_not_make_editing_or_removal_mandatory():
    full, contract = built('Contact form. Only my secretary logs in.')
    required, waived = ws.acceptance_scope({'prompt': full, 'defaults_applied': list(contract.defaults_applied)})
    assert {'data_update', 'data_delete'} <= set(waived) and {'auth', 'role'} <= set(required)


# ---- every pattern kept or added is linear ---------------------------------------------------------------------------
PATTERNS = (it._OWNER_ONLY, it._CONTACT_PAGE, it._TAIL_AFTER, it._TAIL_BEFORE, it._MAYBE_ANOTHER, it._SOME_ONLY,
            it._OTHER_SITE, it._ASKING, ws._SIGNUP_PATH, ws._LOGIN_PATH, ws._CLOSED_SIGNUP)
PREFIXES = ('רק ', 'ו', 'ש', 'ו ', 'אני ', 'רק אני ', 'המנהל ', 'בעל ', 'רואה ', 'שלו ', 'את ', 'ה', 'אחרי ', 'עם ', 'only ', 'I ',
            'the ', 'can ', 'after ', 'with ', 'and ', 'see ', 'a', ' ', 'فقط ', 'أنا ', 'المدير ', 'بعد ', 'و', 'ل', 'x, ')


def test_no_pattern_takes_more_than_linear_time():
    slow = []
    for prefix in PREFIXES:
        text = (prefix * (60_000 // len(prefix) + 1))[:60_000]
        for pattern in PATTERNS:
            began = time.perf_counter()
            pattern.search(text)
            if time.perf_counter() - began > 1.0:
                slow.append((pattern.pattern[:60], prefix))
        began = time.perf_counter()
        it.sign_in_reading('טופס ' + text)
        assert time.perf_counter() - began < 3.0, prefix
    assert slow == []


# ---- the running product ---------------------------------------------------------------------------------------------
def product(mode: str):
    """A contact form with accounts, one mode per way of getting it right or wrong. 'token' is a correct product that
    signs in with a bearer token from the login step only; 'token_stranger' leaks to any such account."""
    bearer = mode.startswith('token')
    members = mode.endswith('_members')                      # nobody writes a record without a session
    users, sessions, messages = {}, {}, []
    if not 'first_admin' in mode:
        users['owner@shop.example'] = ('Owner-Pass-1!', 'admin')

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def answer(self, status, data, cookie=None, kind='application/json'):
            body = data.encode() if isinstance(data, str) else json.dumps(data).encode()
            self.send_response(status)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(body)))
            if cookie:
                self.send_header('Set-Cookie', f'sid={cookie}; Path=/; HttpOnly')
            self.end_headers()
            self.wfile.write(body)

        def who(self):
            if bearer:
                return sessions.get((self.headers.get('Authorization') or '').removeprefix('Bearer '))
            found = re.search(r'sid=(\w+)', self.headers.get('Cookie') or '')
            return sessions.get(found.group(1)) if found else None

        def do_GET(self):
            email = self.who()
            if self.path.partition('?')[0] != '/api/messages':
                return self.answer(200, '<!doctype html><meta name="viewport" content="width=device-width">', kind='text/html')
            if mode == 'anyone' or self.path.endswith('?key=owners-key'):
                return self.answer(200, messages)
            if email is None:
                return self.answer(401, {'error': 'sign in'})
            if mode in ('stranger', 'token_stranger') or users[email][1] == 'admin':
                return self.answer(200, messages)
            return self.answer(200, [m for m in messages if m['by'] == email])

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
            if self.path == '/api/messages':
                if members and self.who() is None:
                    return self.answer(401, {'error': 'sign in'})
                messages.append({'text': body.get('text'), 'by': self.who()})
                return self.answer(201, {'id': len(messages)})
            email, password = body.get('email'), body.get('password')
            if self.path == '/api/signup':
                if email in users:
                    return self.answer(409, {'error': 'taken'})
                users[email] = (password, 'admin' if 'first_admin' in mode and not users else 'user')
            elif users.get(email, (None,))[0] != password:
                return self.answer(401, {'error': 'wrong'})
            token = f't{len(sessions) + 1}'
            if bearer:
                if self.path == '/api/signup':
                    return self.answer(201, {'ok': True})
                sessions[token] = email
                return self.answer(200, {'token': token})
            sessions[token] = email
            return self.answer(200, {'role': users[email][1], 'key': 'owners-key'}, cookie=token)
    return Handler


def plan(mode: str, *, marker: str = ' ${marker}', admin_reads: bool = True, check: bool = False,
         signup_extra: dict | None = None) -> list:
    """What a plan writer sends: the owner signs in (in 'first_admin' the plan has to register them first)."""
    step = lambda sid, kind, method, path, ids, **more: dict(id=sid, kind=kind, method=method, path=path,
                                                             acceptance_ids=[ids], **more)
    owner = {'email': 'owner@shop.example', 'password': 'Owner-Pass-1!'}
    steps = [step('page', 'api_smoke', 'GET', '/', 'A1'), step('phone', 'responsive', 'GET', '/', 'A1')]
    steps += [step('signup', 'auth', 'POST', '/api/signup', 'A2',
                   json=dict(owner if 'first_admin' in mode else
                             {'email': 'guest@shop.example', 'password': 'Guest-Pass-1!'}, **(signup_extra or {})),
                   expect_status=201 if mode.startswith('token') else 200),
              step('send', 'data_create', 'POST', '/api/messages', 'A3', json={'text': 'call me' + marker}, expect_status=201),
              step('login', 'role', 'POST', '/api/login', 'A2', json=owner, capture={'t': 'token'} if mode.startswith('token') else {})]
    more = {'headers': {'Authorization': 'Bearer ${t}'}} if mode.startswith('token') else {}
    if check:
        more['expect_text_contains'] = 'call me ${marker}'
    if admin_reads:
        steps.append(step('read', 'data_read', 'GET', '/api/messages', 'A3', **more))
    else:
        steps.append(step('read', 'data_read', 'GET', '/', 'A3'))
    return [{'id': 'visitor', 'steps': steps}]


def contract_scope():
    full, contract = built('Contact form. Only my secretary logs in.')
    return {'infrastructure': [], 'required_integrations': [], 'user_roles': list(contract.user_roles),
            'defaults': list(contract.defaults_applied), 'prompt': full}


CONTRACT = {'acceptance': [{'id': 'A1'}, {'id': 'A2'}, {'id': 'A3'}]}


def verify(mode: str, personas=None, scope=None):
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), product(mode))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        runner = ws.WebSaaSAcceptanceRunner(build_contract=scope or contract_scope())
        return runner.verify({'preview_url': f'http://127.0.0.1:{server.server_address[1]}'}, CONTRACT,
                             personas or plan(mode))
    finally:
        server.shutdown()
        server.server_close()


def failed(report) -> dict:
    return {c.step_id: c.detail for c in report.checks if not c.passed}


def test_a_correct_product_passes_and_was_really_asked():
    report = verify('correct')
    assert report.status == 'PASS', report.summary
    ran = {c.step_id for c in report.checks if c.kind == 'private_records'}
    assert ran == {'private_records_no_session', 'private_records_new_account', 'private_records_first_account'}
    assert report.private_records_unchecked is None and 'private_records_unchecked' not in report.to_dict()


def test_a_plan_may_assert_the_marker_it_wrote():
    report = verify('correct', plan('correct', check=True))
    assert report.status == 'PASS', report.summary


def test_a_correct_product_that_signs_in_with_a_token_passes_and_a_leaking_one_fails():
    assert verify('token', plan('token')).status == 'PASS'
    report = verify('token_stranger', plan('token_stranger'))
    assert 'private_records_new_account' in failed(report)
    assert 'private_records_first_account' in failed(verify('token_first_admin', plan('token_first_admin')))


def test_a_sign_up_that_needs_an_invitation_is_not_tried_by_the_platform():
    report = verify('stranger', plan('stranger', signup_extra={'invitation': 'x1'}))
    assert report.status == 'PASS' and 'no public sign-up step' in report.private_records_unchecked


def test_an_address_that_holds_a_token_of_the_plan_is_not_asked_by_others():
    personas = plan('correct')
    steps = personas[0]['steps']
    steps[-2]['capture'] = {'key': 'key'}
    steps.append(dict(steps[-1], id='by_key', path='/api/messages?key=${key}'))
    report = verify('correct', personas)
    assert report.status == 'PASS', report.summary


def test_a_product_that_shows_records_to_anyone_fails():
    report = verify('anyone')
    assert report.status == 'FAIL' and 'no session' in failed(report)['private_records_no_session']


def test_a_product_that_shows_records_to_any_new_account_fails():
    report = verify('stranger')
    assert report.status == 'FAIL' and set(failed(report)) == {'private_records_new_account', 'private_records_first_account'}
    assert 'just registered' in failed(report)['private_records_new_account']


@pytest.mark.parametrize('mode', ['first_admin', 'first_admin_members'])
def test_a_product_whose_first_account_is_the_administrator_fails(mode):
    report = verify(mode, plan(mode))
    assert list(failed(report)) == ['private_records_first_account'], report.summary
    assert 'must never make an administrator' in failed(report)['private_records_first_account']


def test_the_platform_registers_nothing_before_the_plan_is_done():
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), product('correct'))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    sent = []

    class Seen(ws.UrllibSessionTransport):
        def request(self, **kw):
            sent.append((kw['method'], '/' + kw['url'].split('/', 3)[3]))
            return super().request(**kw)
    try:
        ws.WebSaaSAcceptanceRunner(build_contract=contract_scope(), transport=Seen()).verify(
            {'preview_url': f'http://127.0.0.1:{server.server_address[1]}'}, CONTRACT, plan('correct'))
    finally:
        server.shutdown()
        server.server_close()
    planned = [(s['method'], s['path']) for s in plan('correct')[0]['steps']]
    assert sent[:len(planned)] == planned


def test_a_sign_up_that_opens_a_group_of_its_own_is_not_taken_for_a_first_member():
    report = verify('first_admin', plan('first_admin', signup_extra={'organization': 'Acme'}))
    assert 'private_records_first_account' not in {c.step_id for c in report.checks}
    assert 'first registered account was not tried' in report.private_records_unchecked


@pytest.mark.parametrize('kwargs,reason', [({'marker': ''}, 'no data_create step'), ({'admin_reads': False}, 'no step was shown')])
def test_a_plan_that_lacks_the_steps_is_reported_and_not_failed(kwargs, reason):
    report = verify('correct', plan('correct', **kwargs))
    assert report.status == 'PASS', report.summary
    assert reason in report.private_records_unchecked and report.to_dict()['private_records_unchecked']


def test_without_the_contracts_default_nothing_more_is_asked():
    scope = dict(contract_scope(), defaults=['no_login_single_user'])
    report = verify('anyone', scope=scope)
    assert not [c for c in report.checks if c.kind == 'private_records']


def test_auth_and_role_are_not_waived_where_records_are_private():
    scope = contract_scope()
    scope.update(user_roles=['user'], defaults=['no_login_single_user', ws._PRIVATE_DEFAULT])
    assert {'auth', 'role'} <= set(ws.acceptance_scope(scope)[0])
    assert {'auth', 'role'} <= set(ws.acceptance_scope(dict(scope, defaults=['no_login_single_user']))[1])


def test_the_two_modules_name_the_same_default():
    assert pa.PRIVATE_DEFAULT == ws._PRIVATE_DEFAULT


APP = '''import os, sys, http.server
sys.path.insert(0, %r)
from tests.test_owner_only_sign_in import product
http.server.ThreadingHTTPServer(("127.0.0.1", int(os.environ["PORT"])), product(%r)).serve_forever()
'''


@pytest.mark.parametrize('mode,passed', [('correct', True), ('stranger', False)])
def test_the_runner_shipped_into_the_sandbox_asks_too(mode, passed):
    import os
    repo = {'app.py': APP % (os.getcwd(), mode), '.omni/project.json': json.dumps({
        'schema_version': 2, 'runtime': 'python:3.11-slim', 'start': [sys.executable, 'app.py'],
        'port': 19000 + os.getpid() % 900 + passed, 'health_path': '/',
        'web_saas_acceptance': {'product_family': 'managed_web_saas_v1', 'required_kinds': ['api_smoke'],
                                'personas': plan(mode)}})}
    spec = SimpleNamespace(acceptance=[SimpleNamespace(id=i) for i in ('A1', 'A2', 'A3')], requirements=[])
    executor = BehaviorAcceptanceExecutor(PassedInner())
    executor.scope = contract_scope()
    report = executor.execute(repository=repo, spec=spec)
    assert report.passed is passed, executor.last_report
    assert any(c['kind'] == 'private_records' for c in executor.last_report['checks'])


def test_the_build_evidence_says_what_was_not_proven_and_the_business_kit_is_left_to_its_own_check():
    executor = BehaviorAcceptanceExecutor(PassedInner())
    executor.scope = contract_scope()
    said = {'status': 'PASS', 'checks': [{'passed': True}], 'private_records_unchecked': 'why'}
    seen = {}

    def run(staged, argv, label):
        seen.update(json.loads(staged['.omni/_behavior_run.json']))
        return {'stdout': 'BEHAVIOR-ACCEPTANCE ' + json.dumps(said), 'returncode': 0}
    executor._inner._run = run
    repo = {'.omni/project.json': json.dumps({'schema_version': 2, 'runtime': 'python:3.11-slim', 'start': ['x'], 'port': 1,
            'web_saas_acceptance': {'product_family': 'managed_web_saas_v1', 'required_kinds': ['auth'],
                                    'personas': plan('correct')}})}
    spec = SimpleNamespace(acceptance=[SimpleNamespace(id='A1')], requirements=[])
    executor.execute(repository=repo, spec=spec)
    assert executor.last_report['private_records_unchecked'] == 'why'
    assert ws._PRIVATE_DEFAULT in seen['scope']['defaults']
    from omni_prod import business_kit
    executor.execute(repository=dict(repo, **{business_kit.FILE: business_kit.SOURCE}), spec=spec)
    assert ws._PRIVATE_DEFAULT not in seen['scope']['defaults']
