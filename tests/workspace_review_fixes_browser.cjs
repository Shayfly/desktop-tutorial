/* The platform design (warehouse 133) as released: the defects its independent review found stay fixed (2026-11-22).
 *
 * Real Chromium, the real index.html, app.js and app.css, the server mocked. Each scenario runs twice: on the code as it
 * is, where it must pass, and on the code with that one fix taken out again (OLD below: the exact line the review
 * found), where it must FAIL. A scenario that also passes on the old code proves nothing, and fails this run.
 *
 *   F1  a failed rebuild does not hide the preview of the version that already works
 *   F2  a project not opened in this session shows its real build status, read from its latest build
 *   F3  a screen reader hears who said each message in the conversation
 *   F5  a reply that arrives after the customer moved to another project changes neither that project's view nor its
 *       composer, and a message in flight is not saved as a draft
 *   A3  on a 320px phone the status chip does not squeeze the project name (it was 28px wide in English)
 *
 * The side menu (the owner's phone screenshot, 2026-11-25), each also run with its line put back:
 *   M1  "close" and "new project" stay on screen while the menu scrolls (390x664 and 320x568): only the inner area scrolls
 *   M2  the three languages are buttons on view, exactly one marked as chosen; a tap switches the page, the menu stays open
 *   M3  three text-size buttons; the largest makes the root 20px, names itself in the heading, and is kept after a reload
 *   M4  "sign out" asks first: one tap sends nothing; staying is the focused choice; unsent words are named; "yes" signs out
 *   M5  each row says its state in a sentence; a failed project whose history (read here) holds a version says so
 *   M6  a history that cannot be read is not taken as "has a saved version"
 *   M7  the open project is always one of the five rows, and "All projects" says how many there are
 *   M8  a new account reads how to start, not "no projects found"
 *   M9  a screen reader hears each row's name and its state apart ("name, state"), and the state has a drawn mark
 */
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('fs');
const path = require('path');

const ROOT = path.join(__dirname, '..');
const APP = fs.readFileSync(path.join(ROOT, 'omni_prod/assets/app.js'), 'utf8');
const CSS = fs.readFileSync(path.join(ROOT, 'omni_prod/assets/app.css'), 'utf8');
// the CSS fixes, taken out the same way (the rule block the fix added)
const OLD_CSS = {
  A3: [`  .workspace .mobileWorkspaceHead .pill{order:9;flex:1 0 100%;max-width:100%;text-align:center}\n`, ''],
  M1: [`.sidebar .sbScroll{display:flex;flex-direction:column;gap:var(--sb-group);flex:1 1 auto;min-height:0;overflow-x:hidden;overflow-y:auto;overscroll-behavior:contain;padding:4px 0}`,
       `.sidebar{overflow-y:auto}.sidebar .sbScroll{display:flex;flex-direction:column;gap:var(--sb-group);flex:1 0 auto;padding:4px 0}`],
};
for (const [id, [now]] of Object.entries(OLD_CSS)) assert.equal(CSS.split(now).length, 2, `${id}: the fixed rule is in app.css exactly once`);
const browserOptions = process.env.CHROMIUM_PATH
  ? { executablePath: process.env.CHROMIUM_PATH, args: ['--no-sandbox', '--disable-gpu'] } : {};

// the line each fix replaced, put back for the "old code" run
const OLD = {
  F1: [`  if (canRetry) empty.append(h('button', { class: 'secondary', onclick: () => startPreview(currentVersionId()) }, t('startPreview')));`,
       `  if (canRetry && !buildFailed) empty.append(h('button', { class: 'secondary', onclick: () => startPreview(currentVersionId()) }, t('startPreview')));`],
  F2: [`  loadProjectStates(shown);\n`, `\n`],
  F3: ["    const bubble = h('div', { class: `bubble ${m.role}`, dir: 'auto' }, h('span', { class: 'sr' }, `${m.role === 'customer' ? t('you') : t('assistant')}: `), m.content);",
       "    const bubble = h('div', { class: `bubble ${m.role}`, dir: 'auto', 'aria-label':m.role === 'customer' ? t('you') : t('assistant') }, m.content);"],
  F5: [`    if (S.projectId !== project) { if ((projectDrafts.get(project) || '').trim() === S.inFlight.text) projectDrafts.delete(project); return true; }\n`, ''],
  M2: [`  for (const b of box.children) b.setAttribute('aria-pressed', String(b.dataset.lang === S.lang));\n`, ''],
  M3: [`  for (const b of $('sbTextSizes').querySelectorAll('button')) b.addEventListener('click', () => setTextSize(b.dataset.size));\n`, ''],
  M4: [`  $('logoutBtn2').addEventListener('click', () => openWorkspaceDialog('logoutAsk'));`, `  $('logoutBtn2').addEventListener('click', logout);`],
  M5: [`  const saved = projectSavedVersion.get(p.id) === true && t('workspaceSavedStates')[state];`, `  const saved = false;`],
  M6: [`  } catch { S.versions = []; }`, `  } catch { S.versions = []; rememberSavedVersion(project, true); }`],
  M7: [`  if (!query.trim() && current && !shown.includes(current)) shown[SIDEBAR_ROWS - 1] = current;\n`, ''],
  M8: [`  showProjectRows($('sbProjects'), shown, !S.projects.length && !query.trim() ? t('noProjectsYet') : t('noMatches'));`,
       `  showProjectRows($('sbProjects'), shown, t('noMatches'));`],
  M9: [`      h('span', { class: 'sr' }, ', '),\n`, ''],
};
for (const [id, [now]] of Object.entries(OLD)) assert.equal(APP.split(now).length, 2, `${id}: the fixed line is in app.js exactly once`);

async function open(browser, fix, routes = {}, viewport = { width: 1440, height: 900 }, lang = 'he') {
  const page = await browser.newPage({ viewport });
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  await page.addInitScript(l => { try { localStorage.setItem('148ai_lang', l); } catch (e) { /* private mode */ } }, lang);
  await page.route('**/*', async route => {
    const u = new URL(route.request().url());
    for (const [suffix, handler] of Object.entries(routes)) if (u.pathname.endsWith(suffix)) return handler(route, u);
    if (u.pathname === '/api/v28/me') return route.fulfill({ status: 401, contentType: 'application/json', body: '{}' });
    if (u.pathname === '/fixture') return route.fulfill({ contentType: 'text/html', body: fs.readFileSync(path.join(ROOT, 'omni_prod/assets/index.html'), 'utf8') });
    if (u.pathname === '/assets/app.js' && OLD[fix]) return route.fulfill({ contentType: 'text/javascript', body: APP.replace(OLD[fix][0], OLD[fix][1]) });
    if (u.pathname === '/assets/app.css' && OLD_CSS[fix]) return route.fulfill({ contentType: 'text/css', body: CSS.replace(OLD_CSS[fix][0], OLD_CSS[fix][1]) });
    if (u.pathname.startsWith('/assets/')) return route.fulfill({ path: path.join(ROOT, 'omni_prod', u.pathname) });
    if (u.pathname.startsWith('/api/')) return route.fulfill({ contentType: 'application/json', body: JSON.stringify({ projects: [], messages: [], versions: [], history: [], turn: { actions: [] } }) });
    return route.fulfill({ status: 404, body: '' });
  });
  await page.goto('http://platform.test/fixture');
  await page.waitForFunction(() => typeof S === 'object' && typeof showView === 'function');
  await page.waitForTimeout(300);
  await page.evaluate(() => { S.signedIn = true; S.me = { email: 'fixes@example.test' }; showView(); });
  return { page, errors };
}

// n projects, the first the newest (the menu lists the newest first)
const many = n => Array.from({ length: n }, (_, i) => ({ id: `p${i + 1}`, title: `פרויקט ${i + 1}`,
  updated_at: new Date(Date.UTC(2026, 10, 25, 12) - i * 3600e3).toISOString() }));
const latest = status => route => route.fulfill({ contentType: 'application/json', body: JSON.stringify({ build: { build_id: 'x', status } }) });
const openMenu = async page => { await page.locator('#mobileMenuBtn').click(); await page.waitForTimeout(300); };

const SCENARIOS = {
  async A3(browser, fix) {
    const { page } = await open(browser, fix, {}, { width: 320, height: 844 }, 'en');
    await page.evaluate(() => { S.projects = [{ id: 'p', title: 'Noa Studio hair salon' }]; S.projectId = 'p'; S.plan = { can_build: true }; showView(); renderProjects(); });
    await page.waitForTimeout(300);
    const width = await page.evaluate(() => document.querySelector('.mobileWorkspaceHead .chatTitle').getBoundingClientRect().width);
    await page.close();
    assert.ok(width >= 120, `the project name keeps room on a 320px phone (${Math.round(width)}px)`);
  },
  async F1(browser, fix) {
    const { page } = await open(browser, fix);
    const shown = await page.evaluate(() => {
      S.projectId = 'p'; S.versions = [{ id: 'ver_1', title: 'גרסה 1' }]; S.preview = null; S.build = { build_id: 'b2', status: 'FAILED' };
      renderPreview();
      const empty = document.getElementById('previewEmpty');
      return { buttons: [...empty.querySelectorAll('button')].map(b => b.textContent.trim()), failed: empty.classList.contains('previewFailed') };
    });
    await page.close();
    assert.ok(shown.failed, 'the failure is still explained');
    assert.ok(shown.buttons.includes('הפעלת תצוגה מקדימה'), `the working version can still be previewed (buttons: ${shown.buttons.join(', ')})`);
  },
  async F2(browser, fix) {
    const { page } = await open(browser, fix, {
      '/projects/b/builds/latest': route => route.fulfill({ contentType: 'application/json', body: JSON.stringify({ build: { build_id: 'x', status: 'READY' } }) }),
      '/projects/c/builds/latest': route => route.fulfill({ contentType: 'application/json', body: JSON.stringify({ build: null }) }),
    });
    await page.evaluate(() => { S.projects = [{ id: 'a', title: 'A' }, { id: 'b', title: 'B' }, { id: 'c', title: 'C' }]; S.projectId = 'a'; renderSidebarProjects(); });
    await page.waitForTimeout(400);
    const rows = await page.evaluate(() => Object.fromEntries([...document.querySelectorAll('#sbProjects button[data-project]')]
      .map(b => [b.dataset.project, b.querySelector('.sbStatus').textContent])));
    await page.close();
    assert.equal(rows.b, 'נבנה', `a built project says so (rows: ${JSON.stringify(rows)})`);
    assert.equal(rows.c, 'עוד לא נבנה', 'a project with no build says so');
  },
  async F3(browser, fix) {
    const { page } = await open(browser, fix);
    await page.evaluate(() => { S.projectId = 'p'; S.chat = { messages: [{ role: 'customer', content: 'אתר למספרה' }, { role: 'assistant', content: 'איך קוראים לעסק?' }] }; renderChat(); });
    const heard = await page.locator('#thread').ariaSnapshot();
    await page.close();
    assert.match(heard, /אתם:?\s*אתר למספרה/, `the customer is named (heard: ${heard})`);
    assert.match(heard, /148AI:?\s*איך קוראים לעסק/, 'the assistant is named');
  },
  async F5(browser, fix) {
    let release;
    const held = new Promise(r => { release = r; });
    const { page } = await open(browser, fix, {
      '/projects/a/conversation': async (route) => {
        if (route.request().method() !== 'POST') return route.fulfill({ contentType: 'application/json', body: JSON.stringify({ messages: [] }) });
        await held;
        return route.fulfill({ contentType: 'application/json', body: JSON.stringify({ messages: [{ role: 'customer', content: 'תעשו את זה ורוד' }, { role: 'assistant', content: 'A ANSWER' }], turn: { actions: [] } }) });
      },
    });
    await page.evaluate(() => { S.projects = [{ id: 'a', title: 'A' }, { id: 'b', title: 'B' }]; selectProject('a'); });
    await page.waitForTimeout(300);
    await page.locator('#chatInput').fill('תעשו את זה ורוד');
    await page.evaluate(() => { submitChat(); });
    await page.waitForTimeout(200);
    await page.evaluate(() => selectProject('b'));
    await page.waitForTimeout(300);
    await page.locator('#chatInput').fill('B DRAFT');
    release();
    await page.waitForTimeout(500);
    const onB = await page.evaluate(() => ({ composer: document.getElementById('chatInput').value, thread: document.getElementById('thread').textContent }));
    await page.evaluate(() => selectProject('a'));
    await page.waitForTimeout(300);
    const backOnA = await page.locator('#chatInput').inputValue();
    await page.close();
    assert.equal(onB.composer, 'B DRAFT', "the late reply does not empty the other project's composer");
    assert.ok(!onB.thread.includes('A ANSWER'), "the late reply is not shown in the other project");
    assert.equal(backOnA, '', 'the message that was sent does not come back as a draft');
  },
  async M1(browser, fix) {
    for (const viewport of [{ width: 390, height: 664 }, { width: 320, height: 568 }]) {
      const { page } = await open(browser, fix, {}, viewport);
      await page.evaluate(list => { S.projects = list; S.projectId = list[0].id; renderProjects(); }, many(8));
      await openMenu(page);
      const onScreen = () => page.evaluate(() => {
        const box = document.getElementById('sidebar').getBoundingClientRect();
        return ['sbCollapse', 'newProjectTopBtn'].map(id => { const r = document.getElementById(id).getBoundingClientRect();
          return r.height > 0 && r.top >= 0 && r.bottom <= innerHeight && r.top >= box.top && r.bottom <= box.bottom
            && r.left >= box.left - 0.5 && r.right <= box.right + 0.5; });
      });
      const opened = await onScreen();
      const scrolled = await page.evaluate(() => {
        const panel = document.getElementById('sidebar'), area = panel.querySelector('.sbScroll');
        panel.scrollTop = panel.scrollHeight; area.scrollTop = area.scrollHeight;
        return { panel: panel.scrollTop, area: area.scrollTop };
      });
      const after = await onScreen();
      await page.close();
      const at = `${viewport.width}x${viewport.height}`;
      assert.deepEqual(opened, [true, true], `${at}: "close" and "new project" are on screen when the menu opens`);
      assert.deepEqual(after, [true, true], `${at}: "close" and "new project" are still on screen after scrolling to the end`);
      assert.ok(scrolled.area > 0, `${at}: the inner area scrolls (${JSON.stringify(scrolled)})`);
      assert.equal(scrolled.panel, 0, `${at}: the panel itself does not scroll`);
    }
  },
  async M2(browser, fix) {
    const { page } = await open(browser, fix, {}, { width: 390, height: 844 });
    await page.evaluate(list => { S.projects = list; S.projectId = list[0].id; renderProjects(); }, many(5));
    await openMenu(page);
    const shown = await page.evaluate(() => [...document.querySelectorAll('#langBtn2 button')].map(b => { const r = b.getBoundingClientRect();
      return { name: b.textContent, pressed: b.getAttribute('aria-pressed'), onScreen: r.height >= 44 && r.top >= 0 && r.bottom <= innerHeight }; }));
    assert.deepEqual(shown.map(b => b.name), ['עברית', 'English', 'العربية'], 'three language buttons, each in its own letters');
    assert.ok(shown.every(b => b.onScreen), `every language button is on screen with nothing opened (${JSON.stringify(shown)})`);
    assert.deepEqual(shown.filter(b => b.pressed === 'true').map(b => b.name), ['עברית'], 'exactly one is marked as chosen: the current one');
    await page.locator('#langBtn2 [data-lang="ar"]').click();
    await page.waitForTimeout(300);
    const after = await page.evaluate(() => ({ page: [document.documentElement.lang, document.documentElement.dir, localStorage.getItem('148ai_lang')],
      pressed: [...document.querySelectorAll('#langBtn2 button[aria-pressed="true"]')].map(b => b.dataset.lang),
      modal: document.getElementById('sidebar').getAttribute('aria-modal') }));
    await page.close();
    assert.deepEqual(after.page, ['ar', 'rtl', 'ar'], 'a tap on العربية switches the page and keeps the choice');
    assert.deepEqual(after.pressed, ['ar'], 'the chosen mark moves');
    assert.equal(after.modal, 'true', 'the menu stays open');
  },
  async M3(browser, fix) {
    const { page } = await open(browser, fix, {}, { width: 390, height: 844 });
    await openMenu(page);
    const count = await page.locator('#sbTextSizes button').count();
    await page.locator('#sbTextSizes [data-size="xlarge"]').click();
    await page.waitForTimeout(200);
    const after = await page.evaluate(() => ({ size: document.documentElement.dataset.text, root: getComputedStyle(document.documentElement).fontSize,
      pressed: [...document.querySelectorAll('#sbTextSizes button[aria-pressed="true"]')].map(b => b.dataset.size),
      title: document.getElementById('sbTextTitle').textContent, modal: document.getElementById('sidebar').getAttribute('aria-modal') }));
    await page.reload();
    await page.waitForFunction(() => typeof S === 'object' && typeof showView === 'function');
    await page.waitForTimeout(300);
    const kept = await page.evaluate(() => document.documentElement.dataset.text);
    await page.close();
    assert.equal(count, 3, 'three text-size buttons');
    assert.equal(after.size, 'xlarge', 'the largest size is applied');
    assert.equal(after.root, '20px', 'the root text is 20px');
    assert.deepEqual(after.pressed, ['xlarge'], 'the largest is marked as chosen');
    assert.equal(after.title, 'גודל טקסט: גדול מאוד', 'the heading names the size');
    assert.equal(after.modal, 'true', 'the menu stays open');
    assert.equal(kept, 'xlarge', 'the size is kept after a reload');
  },
  async M4(browser, fix) {
    const posts = [];
    const { page } = await open(browser, fix, {
      '/auth/logout': route => { if (route.request().method() === 'POST') posts.push(route.request().url());
        return route.fulfill({ contentType: 'application/json', body: '{}' }); },
    }, { width: 390, height: 844 });
    const ask = async () => { await openMenu(page); await page.locator('#logoutBtn2').click(); await page.waitForTimeout(250); };
    const body = () => page.locator('#workspaceDialogBody').textContent();
    try {
      await ask();
      assert.equal(posts.length, 0, 'one tap on "sign out" sends nothing');
      const asked = await page.evaluate(() => ({ open: document.getElementById('workspaceDialog').open, title: document.getElementById('workspaceDialogTitle').textContent,
        text: document.getElementById('workspaceDialogBody').textContent, focus: document.activeElement.id,
        heights: ['logoutStayBtn', 'logoutGoBtn'].map(id => Math.round(document.getElementById(id)?.getBoundingClientRect().height || 0)) }));
      assert.equal(asked.open, true, 'a window asks first');
      assert.equal(asked.title, 'לצאת מהחשבון?');
      assert.match(asked.text, /fixes@example\.test/, 'the window names the account');
      assert.equal(asked.focus, 'logoutStayBtn', 'staying is the focused choice');
      assert.ok(asked.heights.every(px => px >= 44), `both answers are at least 44px high (${asked.heights})`);
      await page.keyboard.press('Escape');
      await page.waitForTimeout(200);
      assert.deepEqual(await page.evaluate(() => [document.getElementById('workspaceDialog').open, S.signedIn]), [false, true], 'Escape means stay');
      assert.equal(posts.length, 0, 'staying sends nothing');
      await page.locator('#chatInput').fill('טיוטה שעוד לא נשלחה');
      await ask();
      assert.match(await body(), /מה שכתבתם ועוד לא שלחתם יימחק\./, 'unsent words are named');
      await page.keyboard.press('Escape');
      await page.waitForTimeout(200);
      await page.locator('#chatInput').fill('');
      await ask();
      assert.doesNotMatch(await body(), /יימחק/, 'without unsent words nothing is said about them');
      await page.locator('#logoutGoBtn').click();
      await page.waitForTimeout(300);
      assert.equal(posts.length, 1, '"yes, sign out" signs out once');
      assert.equal(await page.evaluate(() => !document.getElementById('welcomeView').hidden && !S.signedIn), true, 'the entry is shown');
    } finally { await page.close(); }
  },
  async M5(browser, fix) {
    const { page, errors } = await open(browser, fix, {
      '/projects/a/builds/latest': latest('FAILED'), '/projects/b/builds/latest': latest('FAILED'),
      '/projects/c/builds/latest': latest('CANCELLED'), '/projects/d/builds/latest': latest('RUNNING'),
      '/projects/e/builds/latest': route => route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ detail: 'unavailable' }) }),
      '/projects/a/history': route => route.fulfill({ contentType: 'application/json',
        body: JSON.stringify({ versions: [{ id: 'ver_1', title: 'גרסה 1', created_at: '2026-11-24T10:00:00Z' }] }) }),
    });
    await page.evaluate(() => { S.projects = ['a', 'b', 'c', 'd', 'e'].map(id => ({ id, title: `פרויקט ${id}` })); S.projectId = 'a'; renderSidebarProjects(); });
    await page.waitForTimeout(400);
    await page.evaluate(async () => { await loadVersions(); renderSidebarProjects(); });
    const rows = await page.evaluate(() => Object.fromEntries([...document.querySelectorAll('#sbProjects button[data-project]')]
      .map(b => [b.dataset.project, [b.querySelector('.sbStatus').textContent, b.querySelector('.sbStatus').dataset.state]])));
    await page.close();
    assert.deepEqual(rows, {
      a: ['יש גרסה שמורה · הבנייה האחרונה לא הצליחה', 'failed'], b: ['הבנייה לא הצליחה', 'failed'], c: ['הבנייה בוטלה', 'cancelled'],
      d: ['בבנייה', 'building'], e: ['מצב לא זמין', 'unknown'] }, 'each row says its state in a sentence, and the saved version where it is known');
    assert.deepEqual(errors, [], 'no page error');
  },
  async M6(browser, fix) {
    const { page } = await open(browser, fix, {
      '/projects/a/builds/latest': latest('FAILED'),
      '/projects/a/history': route => route.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ detail: 'broken' }) }),
    });
    await page.evaluate(() => { S.projects = [{ id: 'a', title: 'פרויקט a' }]; S.projectId = 'a'; renderSidebarProjects(); });
    await page.waitForTimeout(400);
    await page.evaluate(async () => { await loadVersions(); renderSidebarProjects(); });
    const row = await page.evaluate(() => document.querySelector('#sbProjects button[data-project="a"] .sbStatus').textContent);
    await page.close();
    assert.equal(row, 'הבנייה לא הצליחה', 'a history that could not be read claims no saved version');
  },
  async M7(browser, fix) {
    const { page } = await open(browser, fix);
    const eight = await page.evaluate(list => { S.projects = list; S.projectId = list[7].id; renderSidebarProjects();
      const rows = [...document.querySelectorAll('#sbProjects button[data-project]')];
      return { count: rows.length, fifth: rows[4] && rows[4].dataset.project, all: document.getElementById('sbAllText').textContent,
        current: rows.filter(b => b.getAttribute('aria-current') === 'true').map(b => b.dataset.project) }; }, many(8));
    const three = await page.evaluate(list => { S.projects = list; S.projectId = list[0].id; renderSidebarProjects();
      return document.getElementById('sbAllText').textContent; }, many(3));
    await page.close();
    assert.equal(eight.count, 5, 'five rows');
    assert.deepEqual(eight.current, ['p8'], 'the open project, the oldest of eight, is one of the rows and marked');
    assert.equal(eight.fifth, 'p8', 'it takes the fifth row');
    assert.equal(eight.all, 'כל הפרויקטים (8)', '"All projects" says how many there are');
    assert.equal(three, 'כל הפרויקטים', 'with every project shown there is no number');
  },
  async M8(browser, fix) {
    const { page } = await open(browser, fix);
    const empty = await page.evaluate(() => { S.projects = []; S.projectId = ''; document.getElementById('sbSearch').value = ''; renderSidebarProjects();
      return document.getElementById('sbProjects').textContent; });
    const noMatch = await page.evaluate(list => { S.projects = list; document.getElementById('sbSearch').value = 'zzz'; renderSidebarProjects();
      return document.getElementById('sbProjects').textContent; }, many(3));
    await page.close();
    assert.equal(empty, 'עוד אין פרויקטים. כתבו בשיחה מה אתם צריכים, והפרויקט הראשון יופיע כאן.', 'a new account reads how to start');
    assert.equal(noMatch, 'לא נמצאו פרויקטים', 'a search with no match says so');
  },
  async M9(browser, fix) {
    const { page } = await open(browser, fix, {
      '/projects/b/builds/latest': route => route.fulfill({ contentType: 'application/json', body: JSON.stringify({ build: { build_id: 'x', status: 'READY' } }) }),
    });
    await page.evaluate(() => { S.projects = [{ id: 'a', title: 'סטודיו נועה' }, { id: 'b', title: 'קפה הגפן' }]; S.projectId = 'a'; renderSidebarProjects(); });
    await page.waitForTimeout(400);
    const rows = await page.evaluate(() => [...document.querySelectorAll('#sbProjects button[data-project]')].map(b => { const s = b.querySelector('.sbStatus');
      return { text: b.textContent, name: b.querySelector('.ttl').textContent, state: s.textContent, data: s.dataset.state || null,
        mark: getComputedStyle(s, '::before').content }; }));
    await page.close();
    assert.equal(rows.length, 2);
    for (const r of rows) {
      assert.equal(r.text, `${r.name}, ${r.state}`, 'the name and the state are heard apart');
      assert.ok(r.data, 'the state is on the row as data-state');
      assert.notEqual(r.mark, 'none', 'the state has a drawn mark');
    }
  },
};

(async () => {
  const browser = await chromium.launch({ headless: true, ...browserOptions });
  const failures = [];
  try {
    for (const [id, run] of Object.entries(SCENARIOS)) {
      try { await run(browser, null); console.log(`PASS ${id}`); }
      catch (e) { failures.push(`${id} fails on the current code: ${e.message}`); }
      try { await run(browser, id); failures.push(`${id} also passes with its fix taken out: it proves nothing`); }
      catch (e) { console.log(`::notice title=review fixes::${id} fails with its fix taken out, as it must (${e.message.split('\n')[0].slice(0, 120)})`); }
    }
  } finally {
    await browser.close();
  }
  if (failures.length) { for (const f of failures) console.log(`::error title=review fixes::${f}`); process.exit(1); }
  console.log(`::notice title=review fixes::${Object.keys(SCENARIOS).length} fixes hold, and each test fails without its fix`);
})().catch(e => { console.error(e); process.exit(1); });
