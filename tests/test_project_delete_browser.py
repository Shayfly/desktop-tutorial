"""Deleting projects (the owner, 2026-12-26) as he does it: a phone, touch, Hebrew, in real Chromium.

The real app (uvicorn, investor_app) over a real PostgreSQL, the real app.js and app.css: what is tapped reaches the real
DELETE and undelete routes, and a running build is a real build_jobs row. The one thing answered by the test is a server
failure (a 500 for one chosen project), and a delay that lets the test count the requests in flight.

Needs PostgreSQL (M4D2_DATABASE_URL, migrated with python -m omni_prod.migrate) and Chromium, so browser-python's
project-delete job runs it and fails on a skip. PROJECT_DELETE_SHOTS=<dir> saves two screenshots."""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
import unittest
import urllib.request
import uuid
from pathlib import Path

import pytest

try:
    from playwright import sync_api
except ImportError:          # v24-ci installs no Python playwright; unittest and pytest both read SkipTest as a skip
    raise unittest.SkipTest('needs Python playwright')

ROOT = Path(__file__).resolve().parents[1]
DATABASE_URL = os.environ.get('M4D2_DATABASE_URL', '')
SHOTS = os.environ.get('PROJECT_DELETE_SHOTS', '')
if not DATABASE_URL:
    raise unittest.SkipTest('needs PostgreSQL (M4D2_DATABASE_URL), migrated with python -m omni_prod.migrate')

NEW_KEYS = ['selectProjects', 'selectDone', 'selectAllShown', 'deleteSelected', 'deleteRow', 'deleteNamed', 'confirmOne',
            'confirmMany', 'confirmMore', 'confirmHidden', 'confirmGone', 'confirmSite', 'confirmUndo', 'keepProjects',
            'confirmDeleteYes', 'deletingProjects', 'unconfirmed', 'deletedOne', 'deletedMany', 'notDeleted', 'deleteBusy', 'undoDelete',
            'restoring', 'restoredProjects', 'notRestored']


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


@pytest.fixture(scope='module')
def server(tmp_path_factory):
    port = _free_port()
    env = {k: v for k, v in os.environ.items() if not k.startswith(('OMNI_S3_', 'OMNI_ENV'))}
    env.update(OMNI_ENV='development', OMNI_CREATOR_PERSISTENCE='postgres', OMNI_DATABASE_URL=DATABASE_URL,
               OMNI_REDIS_URL='redis://127.0.0.1:1/0', OMNI_SECRET_KEY='project-delete-browser-' + 'x' * 32)
    log = tmp_path_factory.mktemp('server') / 'uvicorn.log'
    with log.open('w') as out:
        proc = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'omni_prod.investor_app:app', '--port', str(port)],
                                cwd=ROOT, env=env, stdout=out, stderr=subprocess.STDOUT)
    base = f'http://127.0.0.1:{port}'
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(base + '/', timeout=2)
                break
            except OSError:
                assert proc.poll() is None, log.read_text()[-3000:]
                time.sleep(0.2)
        else:
            raise AssertionError('the server did not answer: ' + log.read_text()[-3000:])
        yield base
    finally:
        proc.terminate()
        proc.wait(20)


@pytest.fixture(scope='module')
def browser():
    with sync_api.sync_playwright() as p:
        exe = os.environ.get('OMNI_CHROMIUM') or os.environ.get('CHROMIUM_PATH')
        if not exe and Path('/opt/pw-browsers/chromium').exists():
            exe = '/opt/pw-browsers/chromium'
        b = p.chromium.launch(args=['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu'],
                              **({'executable_path': exe} if exe else {}))
        yield b
        b.close()


class Phone:
    """One signed-up customer on a 390px touch phone."""

    def __init__(self, browser, base, titles):
        import psycopg                  # ten sign-ups an hour per address: this disposable database forgets them
        with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
            conn.execute('DELETE FROM rate_limit_counters')
        self.context = browser.new_context(base_url=base, viewport={'width': 390, 'height': 844}, has_touch=True,
                                           is_mobile=True, device_scale_factor=2)
        self.page = page = self.context.new_page()
        page.set_default_timeout(15000)
        self.errors, self.requests = [], []
        page.on('pageerror', lambda e: self.errors.append(str(e)))
        page.on('request', lambda r: self.requests.append((r.method, r.url)))
        page.goto('/')
        page.locator('#email').fill(f'phone-{uuid.uuid4().hex[:12]}@example.test')
        page.locator('#password').fill('delete-browser-test-only')
        page.locator('#registerBtn').tap()
        page.locator('#firstName').fill('Dana')
        page.locator('#registerBtn').tap()
        page.locator('#workspaceView').wait_for()
        self.ids = {}
        for title in titles:
            self.ids[title] = page.evaluate("t => api('/api/v28/projects', { method: 'POST', body: { title: t } })", title)['id']
        page.evaluate('() => loadProjects({ entering: true })')

    def listed(self) -> set[str]:
        return set(self.page.evaluate("async () => (await api('/api/v28/projects')).projects.map(p => p.title)"))

    def open_all(self):
        self.page.locator('#mobileMenuBtn').tap()
        self.page.locator('#sbAll').tap()
        self.page.locator('#workspaceProjectList').wait_for()

    def rows(self) -> list[str]:
        return self.page.locator('#workspaceProjectList .ttl').all_text_contents()

    def row_delete(self, title):
        return self.page.get_by_role('button', name=f'מחיקת הפרויקט "{title}"')

    def notice(self, contains: str) -> str:
        self.page.wait_for_function('s => document.getElementById("deleteNoticeText").textContent.includes(s)', arg=contains)
        return self.page.locator('#deleteNoticeText').text_content()

    def small_targets(self, scope: str) -> list[str]:
        return self.page.evaluate("""scope => [...document.querySelectorAll(scope + ' button, ' + scope + ' input[type=button], '
            + scope + ' label.pickRow')].filter(e => e.getClientRects().length)
            .filter(e => e.getBoundingClientRect().height < 44 || e.getBoundingClientRect().width < 44)
            .map(e => e.id || e.className || e.textContent)""", scope)

    def overflow(self) -> bool:
        return self.page.evaluate('() => document.documentElement.scrollWidth > innerWidth'
                                  ' || [...document.querySelectorAll("dialog[open]")].some(d => d.scrollWidth > d.clientWidth)')

    def faint(self, *selectors) -> list[str]:
        """The selectors whose text is under 4.5:1 against what is painted behind it."""
        return self.page.evaluate("""selectors => selectors.filter(selector => {
            const el = document.querySelector(selector);
            const rgb = v => v.match(/[\\d.]+/g).map(Number);
            let back = el;
            while (back && (rgb(getComputedStyle(back).backgroundColor)[3] ?? 1) === 0) back = back.parentElement;
            const lum = v => rgb(v).slice(0, 3).map(c => c / 255).map(c => c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4)
              .reduce((sum, c, i) => sum + c * [.2126, .7152, .0722][i], 0);
            const [a, b] = [lum(getComputedStyle(el).color), lum(getComputedStyle(back).backgroundColor)].sort((x, y) => y - x);
            return (a + .05) / (b + .05) < 4.5;
        })""", list(selectors))

    def shot(self, name):
        if SHOTS:
            self.page.wait_for_timeout(800)          # the tap highlight fades
            self.page.screenshot(path=str(Path(SHOTS) / name))

    def close(self):
        assert self.errors == [], self.errors
        self.context.close()


def _running_build(phone: Phone, title: str):
    import psycopg
    from omni_prod.account_tenant import AccountService
    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        owner = conn.execute('SELECT owner_id FROM creator_projects WHERE id = %s', (phone.ids[title],)).fetchone()[0]
        conn.execute("INSERT INTO build_jobs(id, project_id, version_id, status) VALUES (%s, %s, 'pending', 'running')",
                     (f'bld_{uuid.uuid4().hex}', AccountService.internal_project_key(owner_id=owner, project_id=phone.ids[title])))


def test_one_project_confirmed_then_undone(browser, server):
    phone = Phone(browser, server, ['מאפייה', 'סטודיו'])
    page = phone.page
    phone.open_all()
    assert phone.faint('input.rowDelete', '#pickToggle', '.sbList .ttl') == []
    phone.row_delete('מאפייה').tap()
    assert page.locator('#deleteDialog').is_visible()
    assert phone.faint('#deleteNo', '#deleteYes', '#deleteTitle') == []
    assert page.locator('#deleteNames li').all_text_contents() == ['מאפייה']
    words = page.locator('#deleteBody').inner_text()
    assert 'יוסר מהרשימה' in words and 'האתר יפסיק לעבוד' in words
    assert page.evaluate('document.activeElement.id') == 'deleteNo', 'the safe choice has the initial focus'
    assert phone.small_targets('#deleteDialog') == [] and not phone.overflow()
    page.locator('#deleteNo').tap()
    assert phone.listed() == {'מאפייה', 'סטודיו'}
    assert not [r for r in phone.requests if r[0] == 'DELETE'], 'nothing is deleted before the confirmation'
    phone.row_delete('מאפייה').tap()                        # Escape is the safe choice too
    page.keyboard.press('Escape')
    assert not page.locator('#deleteDialog').is_visible() and not [r for r in phone.requests if r[0] == 'DELETE']
    phone.row_delete('מאפייה').tap()
    page.locator('#deleteYes').tap()
    phone.notice('פרויקט אחד נמחק')
    assert phone.listed() == {'סטודיו'} and phone.rows() == ['סטודיו']
    assert phone.faint('#deleteNoticeText', '#undoDeleteBtn', '#closeNoticeBtn') == []
    assert phone.small_targets('#workspaceDialog') == [] and not phone.overflow()
    page.locator('#undoDeleteBtn').tap()                     # the undo is reachable inside the open dialog
    phone.notice('הוחזרו: 1')
    assert phone.listed() == {'מאפייה', 'סטודיו'} and sorted(phone.rows()) == sorted(['מאפייה', 'סטודיו'])
    phone.row_delete('סטודיו').tap()
    page.locator('#deleteYes').tap()
    phone.notice('פרויקט אחד נמחק')
    page.locator('#workspaceDialog header button').tap()     # and after the dialog is closed
    page.locator('#undoDeleteBtn').tap()
    phone.notice('הוחזרו: 1')
    assert phone.listed() == {'מאפייה', 'סטודיו'}
    phone.close()


def test_many_with_the_search_and_select_all_shown(browser, server):
    titles = [f'ניסוי {n}' for n in range(8)] + ['להשאיר א', 'להשאיר ב']
    phone = Phone(browser, server, titles)
    page = phone.page
    flight = {'now': 0, 'most': 0}
    page.on('request', lambda r: r.method == 'DELETE' and flight.update(now=flight['now'] + 1,
                                                                        most=max(flight['most'], flight['now'] + 1)))
    page.on('requestfinished', lambda r: r.method == 'DELETE' and flight.update(now=flight['now'] - 1))

    def slow(route):
        if route.request.method == 'DELETE':
            page.wait_for_timeout(150)
        route.continue_()

    page.route('**/api/v28/projects/*', slow)
    phone.open_all()
    page.locator('#pickToggle').tap()
    assert page.locator('#pickDelete').is_disabled()
    page.locator('#workspaceProjectSearch').fill('ניסוי')
    page.locator('#pickAll').tap()
    assert page.locator('#pickDelete').text_content() == 'מחיקה (8 נבחרו)'
    page.locator('#workspaceProjectSearch').fill('')
    assert page.locator('#workspaceProjectList input:checked').count() == 8, 'only what was shown got selected'
    assert page.evaluate('document.getElementById("pickAll").indeterminate')
    assert phone.small_targets('#workspaceDialog') == [] and not phone.overflow()
    assert phone.faint('#pickToggle', '#pickAllRow span', '#pickDelete', '.pickText .ttl') == []
    page.locator('#workspaceProjectSearch').fill('')
    phone.shot('select-mode.png')
    page.locator('#pickDelete').tap()
    phone.shot('confirm.png')
    page.locator('#deleteNo').tap()
    page.locator('#workspaceProjectSearch').fill('להשאיר')
    page.locator('#pickDelete').tap()
    assert page.locator('#deleteHidden').text_content().startswith('8 '), 'selected but not on screen is said'
    assert page.locator('#deleteNames li').count() == 6 and page.locator('#deleteNames li').last.text_content() == 'ועוד 3'
    assert page.locator('#deleteTitle').text_content() == 'למחוק 8 פרויקטים?'
    page.locator('#deleteYes').tap()
    phone.notice('8 פרויקטים נמחקו')
    assert phone.listed() == {'להשאיר א', 'להשאיר ב'}
    assert sum(1 for r in phone.requests if r[0] == 'DELETE') == 8
    assert 1 < flight['most'] <= 3, flight
    phone.close()


def test_partial_failure_and_a_running_build_are_said_and_stay_selected(browser, server):
    phone = Phone(browser, server, ['טובה', 'בבנייה', 'תקלה'])
    page = phone.page
    _running_build(phone, 'בבנייה')
    page.route(f'**/api/v28/projects/{phone.ids["תקלה"]}',
               lambda r: r.fulfill(status=500, content_type='application/json', body='{"detail":"boom (test)"}'))
    phone.open_all()
    page.locator('#pickToggle').tap()
    page.locator('#pickAll').tap()
    page.locator('#pickDelete').tap()
    page.locator('#deleteYes').tap()
    said = phone.notice('לא נמחקו')
    assert 'פרויקט אחד נמחק' in said
    assert 'בבנייה (עוד בבנייה, אפשר למחוק כשתסתיים)' in said and 'תקלה (משהו נכשל' in said, said
    assert phone.listed() == {'בבנייה', 'תקלה'} and sorted(phone.rows()) == sorted(['בבנייה', 'תקלה'])
    assert page.locator('#workspaceProjectList input:checked').count() == 2
    assert page.locator('#pickDelete').text_content() == 'מחיקה (2 נבחרו)'
    phone.close()


def test_deleting_the_open_project_from_its_menu_moves_to_a_new_project(browser, server):
    phone = Phone(browser, server, ['פתוח', 'אחר'])
    page = phone.page
    pid = phone.ids['פתוח']
    phone.open_all()
    page.locator(f'#workspaceProjectList button[data-project="{pid}"]').tap()
    page.wait_for_function('id => location.hash === "#project=" + id', arg=pid)
    page.wait_for_load_state('networkidle')
    page.locator('#mobileMenuBtn').tap()
    page.locator('#projectMenuBtn').tap()
    button = page.locator('#deleteProjectBtn')
    assert button.is_enabled() and button.bounding_box()['height'] >= 44
    button.tap()
    assert page.locator('#deleteNames li').all_text_contents() == ['פתוח']
    assert page.evaluate('document.activeElement.id') == 'deleteNo'
    with page.expect_response(lambda r: r.request.method == 'DELETE'):
        page.locator('#deleteYes').tap()
    after = len(phone.requests)
    phone.notice('פרויקט אחד נמחק')
    assert not page.locator('#projectDialog').is_visible()
    assert page.evaluate('[S.projectId, location.hash]') == ['', '']
    assert page.locator('#chatTitle').text_content() == 'פרויקט חדש'
    page.wait_for_timeout(2500)                              # longer than the build and preview polls
    late = [r for r in phone.requests[after:] if pid in r[1]]
    assert late == [], late
    assert phone.listed() == {'אחר'} and not phone.overflow()
    assert page.locator('#workspaceView.sb-open').count() == 1, 'the phone menu is still open: Undo is tapped over it'
    page.locator('#undoDeleteBtn').tap()                    # a real tap: it fails if the menu covers the button
    phone.notice('הוחזרו: 1')
    assert phone.listed() == {'אחר', 'פתוח'}
    phone.close()


def test_a_lost_answer_is_checked_before_anything_is_said(browser, server):
    phone = Phone(browser, server, ['אבד', 'לא ידוע'])
    page = phone.page

    def carried_out_then_dropped(route):
        route.fetch()
        route.abort()

    page.route(f'**/api/v28/projects/{phone.ids["אבד"]}', carried_out_then_dropped)
    page.route(f'**/api/v28/projects/{phone.ids["לא ידוע"]}', lambda r: r.abort())
    page.route(f'**/api/v28/projects/{phone.ids["לא ידוע"]}/state', lambda r: r.abort())
    phone.open_all()
    phone.row_delete('אבד').tap()
    page.locator('#deleteYes').tap()
    said = phone.notice('פרויקט אחד נמחק')
    assert 'לא נמחקו' not in said and phone.rows() == ['לא ידוע'], said
    phone.row_delete('לא ידוע').tap()
    page.locator('#deleteYes').tap()
    said = phone.notice('לא הצלחנו לוודא')
    assert 'לא נמחקו' not in said and phone.rows() == ['לא ידוע'], said
    phone.close()


def test_a_busy_open_project_says_so_in_its_menu_and_stays(browser, server):
    phone = Phone(browser, server, ['רץ'])
    page = phone.page
    _running_build(phone, 'רץ')
    pid = phone.ids['רץ']
    page.evaluate('id => selectProject(id)', pid)
    page.locator('#mobileMenuBtn').tap()
    page.locator('#projectMenuBtn').tap()
    page.locator('#deleteProjectBtn').tap()
    page.locator('#deleteYes').tap()
    page.wait_for_function('() => document.getElementById("projectMsg").textContent.includes("עוד בבנייה")')
    assert page.locator('#projectDialog').is_visible() and page.evaluate('S.projectId') == pid
    assert phone.listed() == {'רץ'}
    phone.close()


def test_every_new_word_exists_in_every_language(browser, server):
    phone = Phone(browser, server, ['x'])
    missing = phone.page.evaluate('keys => Object.keys(LANGS).flatMap(l => keys.filter(k => !T[l][k]).map(k => l + "." + k))',
                                  NEW_KEYS)
    assert missing == []
    assert phone.page.evaluate('document.documentElement.dir') == 'rtl'
    phone.close()
