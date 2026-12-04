"""A profile per account (migration 054, the owner 2026-11-29): the name, language and business of each customer.

Real path: the real FastAPI app (omni_prod.investor_app, memory persistence) through TestClient, the real routes, the real
session cookie and the real validation. No double replaces the session check or the profile service.
Each test names the rule it holds; tests/negative_controls/user_profile.json plants the fault that breaks each one.
"""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from omni_prod import creator_profiles as cp
from omni_prod import investor_app as IA

PASSWORD = 'correct-horse-battery'


def _client() -> TestClient:
    return TestClient(IA.app, client=('10.9.8.7', 40000))


def _email() -> str:
    return f'profile-{uuid.uuid4().hex[:12]}@example.com'


def _register(name=None, *, email=None, client=None):
    client = client or _client()
    body = {'email': email or _email(), 'password': PASSWORD}
    if name is not None:
        body['display_name'] = name
    r = client.post('/api/v28/auth/register', json=body)
    if r.status_code == 200:
        client.cookies.clear()                       # the Bearer header below is the session (the cookie is Secure on http)
        client.headers['Authorization'] = 'Bearer ' + r.json()['token']
    return client, r


def _put(client, **over):
    body = {'display_name': 'Noa', 'preferred_lang': None, 'business_name': None} | over
    return client.put('/api/v28/me/profile', json=body)


# ---- validation: loud, never a silent default or a cut

@pytest.mark.parametrize('value', ['', '   ', '\t\n', 'x' * 81, 'a\x00b', 'a\x07b', 5, None, ['Noa']],
                         ids=['empty', 'spaces', 'tab-newline', '81-chars', 'nul', 'bell', 'number', 'null', 'list'])
def test_a_bad_display_name_is_refused_by_name(value):
    with pytest.raises(cp.ProfileError) as e:
        cp.validate(display_name=value, preferred_lang=None, business_name=None)
    assert e.value.field == 'display_name'


@pytest.mark.parametrize('lang', ['fr', 'HE', '', 'he ', 3, ['he']], ids=['fr', 'upper', 'empty', 'trailing-space', 'number', 'list'])
def test_an_unknown_language_is_refused_not_defaulted(lang):
    with pytest.raises(cp.ProfileError) as e:
        cp.validate(display_name='Noa', preferred_lang=lang, business_name=None)
    assert e.value.field == 'preferred_lang'


@pytest.mark.parametrize('business', ['', '  ', 'x' * 121, 'a\x00b', 7], ids=['empty', 'spaces', '121-chars', 'nul', 'number'])
def test_a_bad_business_name_is_refused_and_null_is_the_only_way_to_clear_it(business):
    with pytest.raises(cp.ProfileError) as e:
        cp.validate(display_name='Noa', preferred_lang=None, business_name=business)
    assert e.value.field == 'business_name'


def test_the_limits_are_inclusive_and_whitespace_is_one_space():
    assert cp.validate(display_name='x' * 80, preferred_lang='ar', business_name='y' * 120) == ('x' * 80, 'ar', 'y' * 120)
    assert cp.validate(display_name='  נועה \t לוי\n', preferred_lang=None, business_name=None)[0] == 'נועה לוי'
    assert cp.first_name('נועה לוי') == 'נועה' and cp.first_name('Noa') == 'Noa'


# ---- the real routes

def test_sign_up_with_a_name_stores_it_and_me_reads_it_back():
    client, r = _register('  Noa   Levi ')
    assert r.status_code == 200, r.text
    assert r.json()['display_name'] == 'Noa Levi'
    me = client.get('/api/v28/me').json()
    assert (me['display_name'], me['preferred_lang'], me['business_name'], me['profile_ready']) == ('Noa Levi', None, None, True)
    assert client.get('/api/v28/me/profile').json()['profile']['display_name'] == 'Noa Levi'


def test_sign_up_without_a_name_invents_none():
    client, r = _register()
    assert r.status_code == 200, r.text
    me = client.get('/api/v28/me').json()
    assert me['display_name'] is None and me['preferred_lang'] is None and me['business_name'] is None
    assert me['profile_ready'] is True          # no name, and the table is there: the screen asks once
    assert client.get('/api/v28/me/profile').json() == {'profile': None}


def test_a_bad_name_at_sign_up_is_422_and_no_account_is_made():
    email = _email()
    _, r = _register('x' * 81, email=email)
    assert r.status_code == 422 and 'display_name' in r.text, r.text
    login = _client().post('/api/v28/auth/login', json={'email': email, 'password': PASSWORD})
    assert login.status_code == 401, 'the refused sign-up left an account behind'


def test_registering_an_existing_account_signs_in_and_never_renames_it():
    email = _email()
    _register('Noa', email=email)
    client, r = _register('Eve', email=email)
    assert r.status_code == 200 and r.json()['existing_account'] is True
    assert r.json()['display_name'] == 'Noa'
    assert client.get('/api/v28/me').json()['display_name'] == 'Noa'


def test_put_replaces_the_whole_profile_and_get_returns_it():
    client, _ = _register('Noa')
    r = _put(client, display_name='נועה', preferred_lang='he', business_name='קפה הגפן')
    assert r.status_code == 200, r.text
    body = r.json()['profile']
    assert (body['display_name'], body['preferred_lang'], body['business_name']) == ('נועה', 'he', 'קפה הגפן')
    assert 'account_id' not in body
    me = client.get('/api/v28/me').json()
    assert (me['display_name'], me['preferred_lang'], me['business_name']) == ('נועה', 'he', 'קפה הגפן')
    cleared = _put(client, display_name='נועה', preferred_lang=None, business_name=None).json()['profile']
    assert cleared['preferred_lang'] is None and cleared['business_name'] is None


@pytest.mark.parametrize('bad', [
    {'display_name': ''}, {'display_name': 'x' * 81}, {'preferred_lang': 'fr'}, {'business_name': ''}, {'business_name': 'y' * 121}],
    ids=['name-empty', 'name-81', 'lang-fr', 'business-empty', 'business-121'])
def test_put_refuses_a_bad_value_with_422_and_changes_nothing(bad):
    client, _ = _register('Noa')
    _put(client, preferred_lang='en', business_name='Cafe')
    r = _put(client, **bad)
    assert r.status_code == 422, r.text
    assert next(iter(bad)) in r.text
    now = client.get('/api/v28/me/profile').json()['profile']
    assert (now['display_name'], now['preferred_lang'], now['business_name']) == ('Noa', 'en', 'Cafe')


def test_put_with_a_missing_or_unknown_key_is_422_not_a_silent_default():
    client, _ = _register('Noa')
    _put(client, preferred_lang='en')
    assert client.put('/api/v28/me/profile', json={'display_name': 'Noa'}).status_code == 422        # would clear the language
    for extra in ('account_id', 'id', 'user_id', 'email'):
        r = client.put('/api/v28/me/profile', json={'display_name': 'Noa', 'preferred_lang': 'en', 'business_name': None, extra: 'usr_x'})
        assert r.status_code == 422, extra
    assert client.get('/api/v28/me/profile').json()['profile']['preferred_lang'] == 'en'


def test_no_session_is_401_on_both_methods():
    anonymous = _client()
    assert anonymous.get('/api/v28/me/profile').status_code == 401
    assert _put(anonymous).status_code == 401


def test_a_user_reads_and_writes_only_their_own_profile():
    a, _ = _register('Alice')
    b, _ = _register('Bob')
    _put(a, display_name='Alice', preferred_lang='he', business_name='Alice Bakery')
    assert b.get('/api/v28/me/profile').json()['profile']['display_name'] == 'Bob'
    assert b.get('/api/v28/me').json()['business_name'] is None
    # B writes: A's row does not move, and nothing of A's is in B's answers
    r = _put(b, display_name='Bob', preferred_lang='ar', business_name='Bob Shop')
    assert r.status_code == 200
    mine = a.get('/api/v28/me/profile').json()['profile']
    assert (mine['display_name'], mine['preferred_lang'], mine['business_name']) == ('Alice', 'he', 'Alice Bakery')
    assert 'Alice' not in r.text and 'Alice' not in b.get('/api/v28/me').text


def test_the_stored_row_is_keyed_by_the_session_account():
    client, r = _register('Noa')
    uid = r.json()['user']['id']
    row = IA._profiles.get(uid)
    assert row is not None and row.display_name == 'Noa'
    assert client.get('/api/v28/me').json()['id'] == uid


def test_the_name_is_returned_as_data_not_markup():
    client, _ = _register('<img src=x onerror=alert(1)>')
    assert client.get('/api/v28/me').json()['display_name'] == '<img src=x onerror=alert(1)>'   # stored verbatim; the page uses textContent


def test_the_page_never_puts_the_name_in_as_html():
    from pathlib import Path
    app_js = (Path(__file__).resolve().parents[1] / 'omni_prod' / 'assets' / 'app.js').read_text(encoding='utf-8')
    block = app_js.split('/* ---------- profile')[1].split('/* ---------- auth')[0]
    assert 'innerHTML' not in block and 'insertAdjacentHTML' not in block
