"""A profile per account (migration 054, the owner 2026-11-29): the name, language and business of each customer.

Real path: the real FastAPI app (omni_prod.investor_app, memory persistence) through TestClient, the real routes, the real
session cookie and the real validation. No double replaces the session check or the profile service.
Each test names the rule it holds; tests/negative_controls/user_profile.json plants the fault that breaks each one.
"""
from __future__ import annotations

import uuid

import unicodedata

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


def test_invisible_format_characters_are_refused_in_both_text_fields():
    # zero-width space (alone, twice, inside), right-to-left override (alone, inside), BOM, word joiner, LRM, only joiners
    for value in ('\u200b', '\u200b\u200b', '\u202e', '\ufeff', '\u2060', '\u200e', 'No\u202ea', 'a\u200bb'):
        for field in ('display_name', 'business_name'):
            kwargs = {'display_name': 'Noa', 'preferred_lang': None, 'business_name': None} | {field: value}
            with pytest.raises(cp.ProfileError) as e:
                cp.validate(**kwargs)
            assert e.value.field == field and 'invisible' in str(e.value), (field, value)


def _refused(value, *, field='display_name'):
    kwargs = {'display_name': 'Noa', 'preferred_lang': None, 'business_name': None} | {field: value}
    with pytest.raises(cp.ProfileError) as e:
        cp.validate(**kwargs)
    assert e.value.field == field
    return str(e.value)


def test_the_whole_format_category_is_refused_not_a_list_of_tested_characters():
    import sys
    import unicodedata
    # the explicit cases a review named: isolates, embeddings/overrides, a tag character, ALM, soft hyphen
    named = [chr(c) for c in (*range(0x2066, 0x206a), *range(0x202a, 0x202e), 0xE0041, 0x061C, 0x00AD)]
    for ch in named:
        for field in ('display_name', 'business_name'):
            _refused('Noa' + ch + 'x', field=field)
            _refused(ch, field=field)
    # and every other Cf character of this Python's Unicode tables, except the two joiners
    cf = [chr(c) for c in range(sys.maxunicode + 1) if unicodedata.category(chr(c)) == 'Cf' and chr(c) not in '\u200c\u200d']
    assert len(cf) > 100
    assert [ch for ch in cf if not _is_refused('Noa' + ch)] == []


def _is_refused(value):
    try:
        cp.validate(display_name=value, preferred_lang=None, business_name=None)
    except cp.ProfileError:
        return True
    return False


def test_a_text_with_nothing_visible_is_refused_in_both_fields():
    blanks = ['\u3164', '\u2800', '\u115f', '\u1160', '\uffa0', '\u034f', '\u0301', '\ufe0f', '\u200d\u3164', '\u3164\u2800',
              '\u0301\ufe0f']          # Hangul filler, Braille blank, fillers, CGJ, a lone combining mark, VS16, mixes
    for value in blanks:
        for field in ('display_name', 'business_name'):
            _refused(value, field=field)
    # a visible character anywhere is enough: a name with a combining mark on a letter, or a blank beside a letter
    for ok in ('e\u0301', '\u2800x', '\u05e0\u05d5\u05e2\u05d4', '\u062f\u0627\u0646\u0627', '\u2764\ufe0f', '7', '!'):
        import unicodedata
        assert cp.validate(display_name=ok, preferred_lang=None, business_name=ok)[0] == unicodedata.normalize('NFC', ok)


def test_joiners_are_capped_and_never_adjacent():
    _refused('a\u200c\u200cb')                   # two in a row
    _refused('a\u200d\u200cb')
    _refused('\u200d'.join('abcdefghij'))          # nine joiners in all
    _refused('\u200c'.join('abcdefghij'), field='business_name')
    eight = '\u200d'.join('abcdefghi')             # eight, none adjacent
    assert cp.validate(display_name=eight, preferred_lang=None, business_name=None)[0] == eight


def test_a_decomposed_name_counts_as_its_composed_length():
    import unicodedata
    nfd = unicodedata.normalize('NFD', '\u00e9' * 80)
    assert len(nfd) == 160
    assert cp.validate(display_name=nfd, preferred_lang=None, business_name=None)[0] == '\u00e9' * 80


def test_every_word_must_draw_something_because_the_greeting_shows_the_first_alone():
    import unicodedata  # noqa: F401
    for value in ('\u3164 Shai', '\u2800 Shai', '\u0301 Shai', 'Shai \u3164', 'Noa \U0001d159 Levi', '\u303f Noa'):
        for field in ('display_name', 'business_name'):
            _refused(value, field=field)
    first = cp.first_name(cp.validate(display_name='Shai Ohana', preferred_lang=None, business_name=None)[0])
    assert first == 'Shai'


def test_default_ignorable_code_points_are_refused_even_when_unassigned_and_one_text_vs_is_kept():
    # CGJ, VS17 and VS256 (U+E0100, U+E01EF), unassigned default-ignorables U+2065, U+FFF0, U+E0080, U+E0FFF, VS1, Mongolian FVS
    for cp_ in (0x34F, 0xE0100, 0xE01EF, 0x2065, 0xFFF0, 0xE0080, 0xE0FFF, 0xFE00, 0xFE0D, 0x180B, 0x1D173, 0x1BCA0):
        for field in ('display_name', 'business_name'):
            _refused('Shai' + chr(cp_), field=field)
            _refused('Sh' + chr(cp_) + 'ai', field=field)
    assert cp.validate(display_name='\u2764\ufe0f', preferred_lang=None, business_name='1\ufe0f\u20e3')[0] == '\u2764\ufe0f'
    _refused('\u2764\ufe0f\ufe0f')               # a second selector
    _refused('Shai\ufe0f' * 1 + '\ufe0f' * 70)    # seventy of them
    _refused('\ufe0f Shai')                         # a selector with no visible base


def test_a_pile_of_combining_marks_is_capped_at_four_per_character():
    _refused('Shai' + '\u034f' * 70)
    _refused('Shai' + '\ufe0f' * 70)
    _refused('Shai' + '\u0336' * 70)
    _refused('a' + '\u0336' * 5, field='business_name')
    ok = 'a' + '\u0336' * 4 + ' \u05e9\u05b8\u05c1\u05dc\u05d5\u05b9\u05dd'
    assert cp.validate(display_name=ok, preferred_lang=None, business_name=None)[0] == ok


def test_joiners_between_mark_runs_do_not_reset_the_mark_cap():
    m = '\u0301'
    _refused('a' + (m * 4 + '\u200d') * 8 + m * 4)           # 8 x 4 + 4 = 36 marks, bridged by 8 ZWJ (35 on base 'a' after NFC folds one into the letter)
    _refused('a' + (m * 3 + '\u200c') * 2 + m * 3)           # 9 marks bridged by ZWNJ
    _refused('a' + m * 4 + '\u200d' + m * 2, field='business_name')
    # base q has no composed form, so NFC keeps all four marks: the cap really is exercised at its boundary (on 'a' NFC folds one mark away)
    for ok in ('\U0001f469\u200d\U0001f4bb', '\u2764\ufe0f\u200d\U0001f525', '\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645',
               'q' + m * 4 + '\u200d' + 'b' + m * 4, 'q' + m * 4 + '\u200d' + 'x'):
        assert cp.validate(display_name=ok, preferred_lang=None, business_name=None)[0] == unicodedata.normalize('NFC', ok)


def test_an_unassigned_code_point_does_not_reset_the_mark_cap():
    # some Cn code points (U+0897, U+1ACF..U+1AEB) are marks in a newer Unicode than this interpreter's; U+0378 is unassigned in every version.
    m = '\u0301'
    assert unicodedata.category('\u0378') == 'Cn'
    _refused('q' + (m * 4 + '\u1acf') * 8 + m * 4)          # 36 marks on one base, bridged by 8 newer marks
    _refused('q' + m * 4 + '\u0897' + m * 4)
    _refused('q' + m * 4 + '\u0378' + m, field='business_name')
    _refused('q' + (m * 2 + '\u0378') * 3 + m * 2)
    assert cp.validate(display_name='q' + m * 4 + ' Noa', preferred_lang=None, business_name=None)[0] == 'q' + m * 4 + ' Noa'


def test_a_pile_of_unassigned_code_points_counts_as_marks():
    m = '\u0301'
    assert unicodedata.category('\u1acf') in ('Cn', 'Mn')
    _refused('q' + '\u1acf' * 5)                              # no bridge at all: 5 newer marks on one base
    _refused('q' + '\u1acf' * 79)
    _refused('q' + '\u1acf' * 5, field='business_name')
    _refused('q' + m * 4 + '\u0897')                          # 4 known marks + 1 newer
    _refused('q' + '\u0378' * 5)
    assert cp.validate(display_name='q' + '\u1acf' * 4, preferred_lang=None, business_name=None)[0] == 'q' + '\u1acf' * 4

def test_the_blank_looking_symbols_do_not_make_a_name():
    for ch in ('\U0001d159', '\U00013441', '\U00013442', '\u303f', '\u2800'):
        for field in ('display_name', 'business_name'):
            _refused(ch, field=field)
            _refused(ch * 3, field=field)


def test_a_joiner_never_starts_or_ends_a_word():
    for value in ('\u200dNoa', 'Noa\u200d', 'No\u200d Levi', 'Noa \u200cLevi', '\u200cNoa'):
        for field in ('display_name', 'business_name'):
            assert 'joiner' in _refused(value, field=field)


def test_joiners_stay_inside_real_names():
    # decision: ZWNJ and ZWJ are Cf but real names need them (Persian/Arabic-script words, emoji sequences)
    persian = 'می\u200cخواهم'
    family = '\U0001F468\u200d\U0001F469\u200d\U0001F467'
    assert cp.validate(display_name=persian, preferred_lang=None, business_name=family) == (persian, None, family)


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


# ---- the "not installed yet" catch is narrow: only a missing table is ProfileNotReady, every other database error stays an error

class _BrokenPool:
    """A pool whose connection() raises `error`: the real Postgres repository code runs, only the database is gone."""

    def __init__(self, error):
        self._error = error

    def connection(self):
        raise self._error


def _other_db_errors():
    import psycopg
    import psycopg_pool
    return [psycopg_pool.PoolTimeout('couldn\'t get a connection after 30 s'), psycopg.OperationalError('server closed the connection')]


def test_another_database_error_propagates_from_the_read_and_write_paths():
    for error in _other_db_errors():
        repo = cp.PostgresProfileRepository(_BrokenPool(error))
        with pytest.raises(type(error)):
            repo.get('acc_1')
        with pytest.raises(type(error)):
            repo.upsert('acc_1', display_name='Noa', preferred_lang=None, business_name=None)


def test_a_missing_table_is_still_profile_not_ready_through_the_same_pool():
    import psycopg
    repo = cp.PostgresProfileRepository(_BrokenPool(psycopg.errors.UndefinedTable('relation "creator_profiles" does not exist')))
    with pytest.raises(cp.ProfileNotReady):
        repo.get('acc_1')
    with pytest.raises(cp.ProfileNotReady):
        repo.upsert('acc_1', display_name='Noa', preferred_lang=None, business_name=None)


def test_me_and_the_profile_put_do_not_call_another_database_error_a_missing_migration(monkeypatch):
    client, r = _register('Noa')
    assert r.status_code == 200
    for error in _other_db_errors():
        monkeypatch.setattr(IA, '_profiles', cp.ProfileService(cp.PostgresProfileRepository(_BrokenPool(error))))
        monkeypatch.setattr(cp, '_NOT_READY_LOGGED', [])
        quiet = TestClient(IA.app, client=('10.9.8.7', 40000), raise_server_exceptions=False)
        quiet.headers['Authorization'] = client.headers['Authorization']
        me = quiet.get('/api/v28/me')
        assert me.status_code == 500, me.text                          # an error, not a signed-in answer that says "not ready"
        assert 'profile_ready' not in me.text and 'missing_migration' not in me.text
        assert cp._NOT_READY_LOGGED == [], 'a pool timeout was logged as a pending migration'
        put = quiet.put('/api/v28/me/profile', json={'display_name': 'Noa', 'preferred_lang': None, 'business_name': None})
        assert put.status_code == 500, put.text
        assert 'missing_migration' not in put.text
        got = quiet.get('/api/v28/me/profile')
        assert got.status_code == 500 and 'missing_migration' not in got.text
