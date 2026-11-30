/* Signing in lands on the welcome, not on the last project (the owner, 2026-11-29).
 *
 * Today's complaint: a customer who signs in sees the last project and its last chat text. The customer view opens on
 * "ברוך הבא, <first name>" and "מה תרצה לבנות היום?", and the work starts from the chat there.
 * Real Chromium, the real index.html, app.js and app.css; the server is mocked and boot() runs for real (a session
 * cookie answers /api/v28/me). Each scenario runs on the code as it is, where it must pass, and with its one line
 * changed back (OLD below: the exact code, and what it was), where it must FAIL.
 *
 *   W1  a signed-in account with earlier projects lands on the welcome with its first name, no project open, no
 *       conversation read, and the last project's chat text is nowhere on the page
 *   W2  the sidebar still opens an earlier project (its chat shows, the address carries #project=<id>)
 *   W3  an account without a display name is greeted without a name, and never by the start of its e-mail address
 *   W4  an explicit link (#project=<id>) opens that project on entry: a reload during a build returns to its track
 *   W5  a build still running is offered on the welcome as a link that opens it
 *   W6  the skip link moves focus to the content and keeps #project=<id> in the address
 *   W7  a hostile display name is shown as text: no element is made from it and no dialog fires
 *   W8  an address naming a project that is not in the account's list falls back to the welcome
 *   W9  signing out clears the project from the address
 */
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('fs');
const path = require('path');

const ROOT = path.join(__dirname, '..');
const APP = fs.readFileSync(path.join(ROOT, 'omni_prod/assets/app.js'), 'utf8');
const browserOptions = process.env.CHROMIUM_PATH
  ? { executablePath: process.env.CHROMIUM_PATH, args: ['--no-sandbox', '--disable-gpu'] } : {};

// the line each scenario stands on, and the code with that behaviour put back
const OLD = {
  // the auto-open: the stored/first project is selected on entry again
  W1: ["  if (!S.projects.find(p => p.id === S.projectId)) S.projectId = entering ? '' : (S.projects[0] ? S.projects[0].id : '');",
       "  if (!S.projects.find(p => p.id === S.projectId)) S.projectId = S.projects[0] ? S.projects[0].id : '';"],
  W3: ["  return full ? full.split(/\\s+/)[0] : '';", "  return full ? full.split(/\\s+/)[0] : (S.me?.email || '').split('@')[0];"],
  W4: ['  if (entering) S.projectId = linkedProject();\n', ''],
  W5: ["  if (!running) return null;\n", "  return null;\n"],
  W6: ["e.preventDefault(); const m = $('main');", "const m = $('main');"],
  W7: ["  return h('p', { class: 'welcomeHi', dir: 'auto' }, S.lang === 'ar' ? hi.replace(', ', '، ') : hi);   // the Arabic comma",
       "  const el = h('p', { class: 'welcomeHi', dir: 'auto' }); el.innerHTML = name ? `${t('welcomeHi')}, ${name}` : t('welcomeHi'); return el;"],
  W8: ["  if (!S.projects.find(p => p.id === S.projectId)) S.projectId = entering ? '' : (S.projects[0] ? S.projects[0].id : '');\n", ""],
  W9: ["S.signedIn = false; S.me = null; S.projectId = ''; writeProjectLink('');", "S.signedIn = false; S.me = null; S.projectId = '';"],
};
for (const [id, [now]] of Object.entries(OLD)) assert.equal(APP.split(now).length, 2, `${id}: the line is in app.js exactly once`);

const json = (route, body, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });
const settle = page => page.waitForTimeout(500);
const PROJECTS = [
  { id: 'p_old', title: 'מאפיית הבוקר', updated_at: '2026-11-20T10:00:00Z' },
  { id: 'p_last', title: 'חנות פרחים', updated_at: '2026-11-28T10:00:00Z' },
];
const LAST_CHAT = 'הטקסט האחרון בשיחה של חנות הפרחים';

async function open(browser, mutation, { me = { id: 'usr_1', email: 'itzik.cohen@example.test', display_name: 'איציק כהן' }, hash = '', builds = {}, preseed = true, onPage = null } = {}) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  const errors = []; const conversationReads = [];
  if (onPage) onPage(page);
  page.on('pageerror', e => errors.push(String(e)));
  await page.addInitScript(([seed]) => {
    try { localStorage.setItem('148ai_lang', 'he'); if (seed) localStorage.setItem('148ai_project', 'p_last'); } catch (e) { /* private mode */ }
  }, [preseed]);   // the old build's "last project" memory is still in the browser: it must not open anything
  await page.route('**/*', async route => {
    const u = new URL(route.request().url());
    if (u.pathname === '/fixture') return route.fulfill({ contentType: 'text/html', body: fs.readFileSync(path.join(ROOT, 'omni_prod/assets/index.html'), 'utf8') });
    if (u.pathname === '/assets/app.js') return route.fulfill({ contentType: 'text/javascript', body: mutation && OLD[mutation] ? APP.replace(OLD[mutation][0], OLD[mutation][1]) : APP });
    if (u.pathname.startsWith('/assets/')) return route.fulfill({ path: path.join(ROOT, 'omni_prod', u.pathname) });
    if (u.pathname === '/api/v28/me') return json(route, me);
    if (u.pathname === '/api/v28/projects') return json(route, { projects: PROJECTS });
    let m = /^\/api\/v28\/projects\/([^/]+)\/conversation$/.exec(u.pathname);
    if (m) {
      conversationReads.push(m[1]);
      return json(route, { messages: m[1] === 'p_last' ? [{ role: 'customer', content: LAST_CHAT }] : [{ role: 'customer', content: 'שיחה של מאפייה' }], turn: { actions: [] }, history: {} });
    }
    m = /^\/api\/v28\/projects\/([^/]+)\/builds\/latest$/.exec(u.pathname);
    if (m) return json(route, { build: builds[m[1]] || null });
    if (u.pathname.startsWith('/api/')) return json(route, { projects: [], messages: [], versions: [], history: [], turn: { actions: [] } });
    return route.fulfill({ status: 404, body: '' });
  });
  await page.goto('http://platform.test/fixture' + hash);
  await page.waitForFunction(() => typeof S === 'object' && S.signedIn === true);
  await settle(page);
  return { page, errors, conversationReads };
}

const SCENARIOS = {
  async W1(browser, mutation) {
    const { page, errors, conversationReads } = await open(browser, mutation);
    const state = await page.evaluate(() => ({
      project: S.projectId, welcome: !!document.querySelector('.welcomeChat'),
      hi: document.querySelector('.welcomeChat .welcomeHi')?.textContent,
      title: document.querySelector('.welcomeChat h2')?.textContent,
      thread: document.getElementById('thread').textContent, sidebar: document.getElementById('sbProjects').textContent,
      offers: document.querySelectorAll('.welcomeChat .workspaceExamples button').length,
    }));
    await page.close();
    assert.equal(state.project, '', `sign-in opens no project (opened: ${state.project})`);
    assert.deepEqual(conversationReads, [], 'no conversation was read on sign-in');
    assert.equal(state.welcome, true, 'the welcome is shown');
    assert.equal(state.hi, 'ברוך הבא, איציק', `the greeting carries the first name (shown: ${state.hi})`);
    assert.equal(state.title, 'מה תרצה לבנות היום?');
    assert.ok(state.offers >= 3, 'what we offer is on the welcome');
    assert.ok(!state.thread.includes(LAST_CHAT), "the last project's chat text is not shown");
    assert.ok(state.sidebar.includes('חנות פרחים') && state.sidebar.includes('מאפיית הבוקר'), 'earlier projects stay in the sidebar');
    assert.deepEqual(errors, []);
  },
  async W2(browser, mutation) {
    const { page, errors } = await open(browser, mutation);
    await page.locator('#sbProjects button[data-project="p_last"]').click();
    await settle(page);
    const state = await page.evaluate(() => ({ project: S.projectId, thread: document.getElementById('thread').textContent, hash: location.hash, welcome: !!document.querySelector('.welcomeChat') }));
    await page.close();
    assert.equal(state.project, 'p_last', 'the click opened the project');
    assert.ok(state.thread.includes(LAST_CHAT), 'its chat is shown');
    assert.equal(state.welcome, false);
    assert.equal(state.hash, '#project=p_last', 'the address carries the project, so a reload returns to it');
    assert.deepEqual(errors, []);
  },
  async W3(browser, mutation) {
    const { page, errors } = await open(browser, mutation, { me: { id: 'usr_2', email: 'itzik.cohen@example.test' } });
    const hi = await page.evaluate(() => document.querySelector('.welcomeChat .welcomeHi')?.textContent);
    await page.close();
    assert.equal(hi, 'ברוך הבא', `no name on the account, no name in the greeting (shown: ${hi})`);
    assert.deepEqual(errors, []);
  },
  async W4(browser, mutation) {
    const { page, errors, conversationReads } = await open(browser, mutation, { hash: '#project=p_old', preseed: false });
    const state = await page.evaluate(() => ({ project: S.projectId, welcome: !!document.querySelector('.welcomeChat') }));
    await page.close();
    assert.equal(state.project, 'p_old', 'an explicit link opens that project on entry');
    assert.ok(conversationReads.includes('p_old'), 'its conversation was restored');
    assert.equal(state.welcome, false);
    assert.deepEqual(errors, []);
  },
  async W5(browser, mutation) {
    const { page, errors } = await open(browser, mutation, { builds: { p_old: { status: 'RUNNING' } } });
    const link = page.locator('.welcomeChat .welcomeBuild button');
    assert.equal(await link.count(), 1, 'the welcome offers the build that is still running');
    await link.click();
    await settle(page);
    const project = await page.evaluate(() => S.projectId);
    await page.close();
    assert.equal(project, 'p_old', 'the link opens the project that is building');
    assert.deepEqual(errors, []);
  },
  async W6(browser, mutation) {
    const { page, errors } = await open(browser, mutation, { hash: '#project=p_old', preseed: false });
    await page.focus('a.skip');
    await page.keyboard.press('Enter');
    await settle(page);
    const state = await page.evaluate(() => ({ hash: location.hash, project: S.projectId, focus: document.activeElement && document.activeElement.id }));
    await page.close();
    assert.equal(state.hash, '#project=p_old', `the skip link keeps the project in the address (now: ${state.hash})`);
    assert.equal(state.project, 'p_old');
    assert.equal(state.focus, 'main', 'focus moved to the content');
    assert.deepEqual(errors, []);
  },
  async W7(browser, mutation) {
    const HOSTILE = '<img/src=x/onerror=alert(1)>';
    const me = { id: 'usr_3', email: 'x@example.test', display_name: HOSTILE };
    const dialogs = [];
    const { page, errors } = await open(browser, mutation, { me, onPage: p => p.on('dialog', d => { dialogs.push(d.message()); d.dismiss(); }) });
    await settle(page);
    const state = await page.evaluate(() => ({ imgs: document.querySelectorAll('.welcomeHi img, .welcomeChat img').length, hi: document.querySelector('.welcomeHi')?.textContent }));
    await page.close();
    assert.equal(state.imgs, 0, `no element is made from the display name (img elements: ${state.imgs})`);
    assert.ok(state.hi && state.hi.includes(HOSTILE), 'the name is shown as text');
    assert.deepEqual(dialogs, [], 'no dialog fired');
    assert.deepEqual(errors, []);
  },
  async W8(browser, mutation) {
    const { page, errors, conversationReads } = await open(browser, mutation, { hash: '#project=p_foreign', preseed: false });
    const state = await page.evaluate(() => ({ project: S.projectId, welcome: !!document.querySelector('.welcomeChat') }));
    await page.close();
    assert.equal(state.project, '', `a project that is not the account's is not opened (opened: ${state.project})`);
    assert.equal(state.welcome, true);
    assert.deepEqual(conversationReads, []);
    assert.deepEqual(errors, []);
  },
  async W9(browser, mutation) {
    const { page, errors } = await open(browser, mutation, { hash: '#project=p_old', preseed: false });
    await page.evaluate(() => document.getElementById('logoutBtn').click());
    await settle(page);
    const hash = await page.evaluate(() => location.hash);
    await page.close();
    assert.equal(hash, '', `signing out clears the project from the address (now: ${hash})`);
    assert.deepEqual(errors, []);
  },
};

if (process.env.WELCOME_LIST_MUTATIONS) { console.log(Object.keys(OLD).join('\n')); process.exit(0); }
(async () => {
  const browser = await chromium.launch({ headless: true, ...browserOptions });
  const failures = [];
  try {
    for (const [id, scenario] of Object.entries(SCENARIOS)) {
      try { await scenario(browser, null); console.log(`::notice title=welcome on sign-in::${id} holds`); }
      catch (e) { failures.push(`${id}: fails on the current code: ${e.message}`); continue; }
      if (!OLD[id]) continue;
      let caught = false;
      try { await scenario(browser, id); } catch (e) { caught = true; console.log(`::notice title=welcome on sign-in::${id} fails with the old code back, as it must: ${e.message.split('\n')[0]}`); }
      if (!caught) failures.push(`${id}: also passes with the old code back -- the scenario proves nothing`);
    }
  } finally { await browser.close(); }
  if (failures.length) { for (const f of failures) console.log(`::error title=welcome on sign-in::${f}`); process.exit(1); }
  console.log(`::notice title=welcome on sign-in::all ${Object.keys(SCENARIOS).length} scenarios hold, and each of the ${Object.keys(OLD).length} changes is caught when put back`);
})().catch(e => { console.error(e); process.exit(1); });
