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
 *
 * 2026-11-30 (the owner's phone screenshots): the welcome is the chat's first message and the menu has an order.
 *   W10 the chips are what the server says the account may have: a game only when /api/v28/me lists it; none of the six
 *       old tiles and none of the stale "games, video and music not yet" paragraph is on the page
 *   W11 on an iPhone-13 screen the menu reads top to bottom: new project, search, projects, settings, sign-out; the status
 *       pills are green, red and neutral with text of at least 4.5:1, the headings are white, a long name ellipsizes
 *   W12 settings hold language, text size and light or dark; the theme is kept; the header has no "options" button
 *   W13 a chip fills the input, and on the empty conversation the input is the large one
 *   W14 an account the server says nothing about is offered nothing (no guess)
 *   W15 a Hebrew numbered list: each number at the right edge, each item on its own line
 *   W16 a phone number, a price, a range and a time range stay whole on one line
 *   W17 a message of 20000 digits (and of 20000 commas) renders in well under a second: the run pattern is bounded
 *   W18 on a phone, menu -> "שינוי שם או ארכוב" -> the dialog opens -> rename sends its PATCH and archive its POST; with the
 *       settings open the project list is not squeezed; on the welcome the disabled button says why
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
  W7: ["    h('p', { class: 'welcomeHi', dir: 'auto' }, t('welcomeHello')(firstName()))];",
       "    Object.assign(h('p', { class: 'welcomeHi', dir: 'auto' }), { innerHTML: t('welcomeHello')(firstName()) })];"],
  W8: ["  if (!S.projects.find(p => p.id === S.projectId)) S.projectId = entering ? '' : (S.projects[0] ? S.projects[0].id : '');\n", ""],
  W9: ["S.signedIn = false; S.me = null; S.projectId = ''; writeProjectLink('');", "S.signedIn = false; S.me = null; S.projectId = '';"],
  // a game chip shown to every account, the rollout ignored
  W10: ["    game: () => outputs.has('game'),", "    game: () => true,"],
  // the faint status label: a failed pill with dark red text on dark red
  W11: ['.sbStatus.is-failed{--pill-bg:#5a1e1a;--pill-fg:#ffd2cc}', '.sbStatus.is-failed{--pill-bg:#5a1e1a;--pill-fg:#8a4a44}', 'app.css'],
  // the theme is not kept
  W12: ["  try { localStorage.setItem('148ai_theme', currentTheme); } catch { /* see above */ }\n", ''],
  // the input is the small one again
  W13: ["  $('chatForm').classList.toggle('composerHero', welcome);", "  $('chatForm').classList.toggle('composerHero', false);"],
  // the old bubble: the whole message as one text node, one direction for every line
  W15: ["messageBody(m.content));", "m.content);"],
  // a phone number that may break after its hyphen
  W16: ['.bubble .ltrRun{white-space:nowrap;unicode-bidi:isolate}', '.bubble .ltrRun{unicode-bidi:isolate}', 'app.css'],
  // the price pattern without its bounds: quadratic on a long line of digits
  W17: ['\\d[\\d,.]{0,15}(?:\\s?[-–]\\s?\\d[\\d,.]{0,15})?\\s?(?:₪|ש"ח|\\$|€)|', '\\d[\\d,.]*\\s?(?:₪|ש"ח|\\$|€)|'],
  // the menu entry is not wired to its dialog
  W18: ["  $('projectMenuBtn').addEventListener('click', openProjectDialog);", ''],
  // a guess when the server said nothing: every chip is offered
  W14: ["  if (!S.me || !Array.isArray(S.me.output_types)) return [];", "  if (!S.me) return [];\n  if (!Array.isArray(S.me.output_types)) S.me.output_types = ['website', 'web_app', 'game'];\n  if (!Array.isArray(S.me.page_types)) S.me.page_types = ['business', 'landing'];"],
};
const CSS = fs.readFileSync(path.join(ROOT, 'omni_prod/assets/app.css'), 'utf8');
for (const [id, [now, , file]] of Object.entries(OLD)) {
  const src = file === 'app.css' ? CSS : APP;
  assert.equal(src.split(now).length, 2, `${id}: the line is in ${file || 'app.js'} exactly once`);
}

const json = (route, body, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });
const settle = page => page.waitForTimeout(500);
const PROJECTS = [
  { id: 'p_old', title: 'מאפיית הבוקר', updated_at: '2026-11-20T10:00:00Z' },
  { id: 'p_last', title: 'חנות פרחים', updated_at: '2026-11-28T10:00:00Z' },
];
const LIST_MESSAGE = ['148AI צריכה כמה פרטים כדי להמשיך:',
  '1. מה שם העסק שלכם (בקצרה), ומה הוא מוכר - מוצרים, שירותים או שניהם?',
  '2. איפה אתם נמצאים, ובאילו ימים ושעות אפשר להגיע אליכם?',
  '3. איך הלקוחות יוצרים איתכם קשר (טלפון, וואטסאפ, אימייל)?',
  '4. Hello - an English line in the same message',
  '', 'אפשר לענות על הכול בהודעה אחת.'].join('\n');
const LAST_CHAT = 'הטקסט האחרון בשיחה של חנות הפרחים';

const PAGE_TYPES = ['business', 'portfolio', 'event', 'community', 'documentation', 'product', 'personal', 'landing'];
const ME = { id: 'usr_1', email: 'itzik.cohen@example.test', display_name: 'איציק כהן', output_types: ['web_app', 'website'], page_types: PAGE_TYPES };
const SIX_TILES = ['אתר לעסק שלי', 'קביעת תורים', 'הזמנה לאירוע', 'תיק עבודות', 'קטלוג מוצרים', 'דף למבצע'];

async function open(browser, mutation, { me = ME, hash = '', builds = {}, preseed = true, onPage = null, projects = PROJECTS, listMessage = null, thread = null, viewport = { width: 1440, height: 900 } } = {}) {
  const page = await browser.newPage({ viewport });
  const errors = []; const conversationReads = []; const calls = [];
  if (onPage) onPage(page);
  page.on('pageerror', e => errors.push(String(e)));
  await page.addInitScript(([seed]) => {
    try { localStorage.setItem('148ai_lang', 'he'); if (seed) localStorage.setItem('148ai_project', 'p_last'); } catch (e) { /* private mode */ }
  }, [preseed]);   // the old build's "last project" memory is still in the browser: it must not open anything
  await page.route('**/*', async route => {
    const u = new URL(route.request().url());
    if (u.pathname === '/fixture') return route.fulfill({ contentType: 'text/html', body: fs.readFileSync(path.join(ROOT, 'omni_prod/assets/index.html'), 'utf8') });
    const old = mutation && OLD[mutation];
    if (u.pathname === '/assets/app.js') return route.fulfill({ contentType: 'text/javascript', body: old && old[2] !== 'app.css' ? APP.replace(old[0], old[1]) : APP });
    if (u.pathname === '/assets/app.css' && old && old[2] === 'app.css') return route.fulfill({ contentType: 'text/css', body: CSS.replace(old[0], old[1]) });
    if (u.pathname.startsWith('/assets/')) return route.fulfill({ path: path.join(ROOT, 'omni_prod', u.pathname) });
    if (u.pathname === '/api/v28/me') return json(route, me);
    if (u.pathname === '/api/v28/projects') return json(route, { projects });
    let m = /^\/api\/v28\/projects\/([^/]+)\/conversation$/.exec(u.pathname);
    if (m) {
      conversationReads.push(m[1]);
      if (thread) return json(route, { messages: thread, turn: { actions: [] }, history: {} });
      if (listMessage) return json(route, { messages: [{ role: 'customer', content: '1. כן, בבקשה' }, { role: 'assistant', content: listMessage }], turn: { actions: [] }, history: {} });
      return json(route, { messages: m[1] === 'p_last' ? [{ role: 'customer', content: LAST_CHAT }] : [{ role: 'customer', content: 'שיחה של מאפייה' }], turn: { actions: [] }, history: {} });
    }
    m = /^\/api\/v28\/projects\/([^/]+)\/builds\/latest$/.exec(u.pathname);
    if (m) return json(route, { build: builds[m[1]] || null });
    if (['PATCH', 'POST'].includes(route.request().method()) && /^\/api\/v28\/projects\/[^/]+(\/archive)?$/.test(u.pathname)) {
      calls.push(`${route.request().method()} ${u.pathname} ${route.request().postData() || ''}`.trim());
      return json(route, { ok: true });
    }
    if (u.pathname.startsWith('/api/')) return json(route, { projects: [], messages: [], versions: [], history: [], turn: { actions: [] } });
    return route.fulfill({ status: 404, body: '' });
  });
  await page.goto('http://platform.test/fixture' + hash);
  await page.waitForFunction(() => typeof S === 'object' && S.signedIn === true);
  await settle(page);
  return { page, errors, conversationReads, calls };
}

const SCENARIOS = {
  async W1(browser, mutation) {
    const { page, errors, conversationReads } = await open(browser, mutation);
    const state = await page.evaluate(() => ({
      project: S.projectId, welcome: !!document.querySelector('.welcomeChat'),
      hi: document.querySelector('.welcomeChat .welcomeHi')?.textContent,
      thread: document.getElementById('thread').textContent, sidebar: document.getElementById('sbProjects').textContent,
      offers: document.querySelectorAll('.welcomeChat .welcomeChips button').length,
      tiles: document.querySelectorAll('.workspaceExamples').length, h2: document.querySelectorAll('.welcomeChat h2').length,
      bubble: !!document.querySelector('.welcomeChat .bubble.assistant .welcomeHi'),
    }));
    await page.close();
    assert.equal(state.project, '', `sign-in opens no project (opened: ${state.project})`);
    assert.deepEqual(conversationReads, [], 'no conversation was read on sign-in');
    assert.equal(state.welcome, true, 'the welcome is shown');
    assert.equal(state.hi, 'שלום איציק! מה בונים היום?', `the greeting carries the first name (shown: ${state.hi})`);
    assert.equal(state.bubble, true, 'the greeting is an assistant bubble, the chat\'s own first message');
    assert.equal(state.h2, 0, 'there is no title card');
    assert.equal(state.tiles, 0, 'the example tiles are gone');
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
    const { page, errors } = await open(browser, mutation, { me: { ...ME, id: 'usr_2', display_name: undefined } });
    const hi = await page.evaluate(() => document.querySelector('.welcomeChat .welcomeHi')?.textContent);
    await page.close();
    assert.equal(hi, 'שלום! מה בונים היום?', `no name on the account, no name in the greeting (shown: ${hi})`);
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
    const me = { ...ME, id: 'usr_3', email: 'x@example.test', display_name: HOSTILE };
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

const labelsOf = page => page.evaluate(() => [...document.querySelectorAll('.welcomeChat .welcomeChips button')].map(b => b.textContent));
const IPHONE = { width: 390, height: 664 };                       // an iPhone 13's CSS pixels (390 wide) with the browser's own bars taken off

Object.assign(SCENARIOS, {
  async W10(browser, mutation) {
    const plain = await open(browser, mutation);
    const without = await labelsOf(plain.page);
    const text = await plain.page.evaluate(() => document.querySelector('.welcomeChat').textContent);
    const body = await plain.page.evaluate(() => document.body.textContent);
    await plain.page.close();
    assert.deepEqual(without, ['אתר לעסק', 'דף נחיתה', 'אפליקציה'], `an account the games rollout does not admit is offered no game (offered: ${without.join(' | ')})`);
    assert.ok(text.includes('אפשר לבנות אתר לעסק, דף נחיתה ואפליקציה'), `the sentence names exactly what is offered (shown: ${text})`);
    assert.ok(!text.includes('משחק'), 'no game in the words either');
    for (const tile of SIX_TILES) assert.ok(!text.includes(tile), `the old tile "${tile}" is not on the welcome`);
    assert.ok(!body.includes('משחקים, וידאו ומוזיקה עוד לא'), 'the stale paragraph is not on the page');
    assert.deepEqual(plain.errors, []);
    const admitted = await open(browser, mutation, { me: { ...ME, output_types: ['game', 'web_app', 'website'] } });
    const withGame = await labelsOf(admitted.page);
    const sentence = await admitted.page.evaluate(() => document.querySelector('.welcomeCan')?.textContent);
    await admitted.page.close();
    assert.deepEqual(withGame, ['אתר לעסק', 'דף נחיתה', 'משחק', 'אפליקציה'], `an admitted account is offered the game (offered: ${withGame.join(' | ')})`);
    assert.ok(sentence.includes('משחק'));
    assert.deepEqual(admitted.errors, []);
  },
  async W11(browser, mutation) {
    const projects = [
      { id: 'p_ready', title: 'מאפיית הבוקר', updated_at: '2026-11-28T10:00:00Z' },
      { id: 'p_failed', title: 'חנות פרחים', updated_at: '2026-11-27T10:00:00Z' },
      { id: 'p_none', title: 'שם ארוך מאוד של פרויקט שאמור להיחתך בצורה נקייה עם שלוש נקודות בסוף השורה', updated_at: '2026-11-26T10:00:00Z' },
    ];
    const builds = { p_ready: { status: 'READY' }, p_failed: { status: 'FAILED' } };
    const { page, errors } = await open(browser, mutation, { projects, builds, viewport: IPHONE });
    await page.locator('#mobileMenuBtn').click();
    await settle(page);
    const state = await page.evaluate(() => {
      const top = sel => document.querySelector(sel).getBoundingClientRect().top;
      const lum = css => { const m = css.match(/\d+(\.\d+)?/g).map(Number); const lin = m.slice(0, 3).map(v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }); return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]; };
      const ratio = (a, b) => { const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x); return (hi + 0.05) / (lo + 0.05); };
      const pill = id => { const el = document.querySelector(`#sbProjects button[data-project="${id}"] .sbStatus`); const cs = getComputedStyle(el); return { text: el.textContent, ratio: ratio(cs.color, cs.backgroundColor), bg: cs.backgroundColor }; };
      const long = document.querySelector('#sbProjects button[data-project="p_none"] .ttl');
      const h3 = getComputedStyle(document.querySelector('.sidebar h3'));
      return {
        order: [top('#newProjectTopBtn'), top('#sbSearch'), top('#sbProjects li'), top('#sbSettings summary'), top('#logoutBtn2')],
        ready: pill('p_ready'), failed: pill('p_failed'), none: pill('p_none'),
        ellipsis: getComputedStyle(long).textOverflow === 'ellipsis' && long.scrollWidth > long.clientWidth,
        h3: { color: h3.color, weight: Number(h3.fontWeight) }, scrollX: document.documentElement.scrollWidth > innerWidth,
      };
    });
    await page.close();
    assert.deepEqual(state.order, [...state.order].sort((a, b) => a - b), `the menu reads new project, search, projects, settings, sign-out (tops: ${state.order})`);
    for (const k of ['ready', 'failed', 'none']) assert.ok(state[k].ratio >= 4.5, `${k} pill "${state[k].text}" is ${state[k].ratio.toFixed(2)}:1, under 4.5:1`);
    const rgb = css => css.match(/\d+/g).slice(0, 3).map(Number);
    const [rr, rg, rb] = rgb(state.ready.bg), [fr, fg, fb] = rgb(state.failed.bg);
    assert.ok(rg > rr && rg > rb, `ready is green (${state.ready.bg})`);
    assert.ok(fr > fg && fr > fb, `failed is red (${state.failed.bg})`);
    assert.ok(Math.max(...rgb(state.none.bg)) - Math.min(...rgb(state.none.bg)) <= 16, `draft is neutral (${state.none.bg})`);
    assert.ok(state.ellipsis, 'a long name is cut with an ellipsis');
    assert.equal(state.h3.color, 'rgb(255, 255, 255)', 'headings are white');
    assert.ok(state.h3.weight >= 700, 'headings are bold');
    assert.equal(state.scrollX, false, 'the phone page does not scroll sideways');
    assert.deepEqual(errors, []);
  },
  async W12(browser, mutation) {
    const { page, errors } = await open(browser, mutation, { viewport: IPHONE });
    const header = await page.evaluate(() => ({ btn: !!document.querySelector('.mobileWorkspaceHead #projectMenuBtn'), text: document.querySelector('.mobileWorkspaceHead').textContent }));
    assert.equal(header.btn, false, 'the header has no options button');
    assert.ok(!header.text.includes('אפשרויות'), 'the word "אפשרויות" is not in the header');
    await page.locator('#mobileMenuBtn').click();
    await page.locator('#sbSettings summary').click();
    const inside = await page.evaluate(() => ['langBtn2', 'textSizeBtn2', 'themePick'].map(id => !!document.querySelector(`#sbSettings #${id}`)));
    assert.deepEqual(inside, [true, true, true], 'settings hold language, text size and theme');
    const before = await page.evaluate(() => document.documentElement.dataset.text || 'normal');
    await page.locator('#textSizeBtn2').click();
    const after = await page.evaluate(() => document.documentElement.dataset.text);
    assert.notEqual(after, before, 'the text size changes from the settings');
    await page.selectOption('#themePick', 'dark');
    const dark = await page.evaluate(() => ({ attr: document.documentElement.dataset.theme, bg: getComputedStyle(document.body).backgroundColor, kept: localStorage.getItem('148ai_theme') }));
    assert.equal(dark.attr, 'dark');
    assert.equal(dark.kept, 'dark', `the choice is kept on the device (kept: ${dark.kept})`);
    await page.selectOption('#themePick', 'light');
    const light = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
    assert.notEqual(light, dark.bg, 'light and dark are different pages');
    await page.selectOption('#themePick', 'dark');
    await page.reload(); await page.waitForFunction(() => typeof S === 'object' && S.signedIn === true); await settle(page);
    const again = await page.evaluate(() => document.documentElement.dataset.theme);
    await page.close();
    assert.equal(again, 'dark', `the theme survives a reload (now: ${again})`);
    assert.deepEqual(errors, []);
  },
  async W13(browser, mutation) {
    const { page, errors } = await open(browser, mutation, { viewport: IPHONE });
    const big = await page.evaluate(() => document.getElementById('chatInput').getBoundingClientRect().height);
    await page.locator('.welcomeChips button[data-chip="landing"]').click();
    const state = await page.evaluate(() => ({ value: document.getElementById('chatInput').value, focus: document.activeElement.id }));
    await page.close();
    assert.ok(big >= 80, `the input is large on the empty conversation (${big}px)`);
    assert.ok(state.value.includes('דף נחיתה'), 'the chip fills the input');
    assert.equal(state.focus, 'chatInput', 'and puts the cursor there');
    assert.deepEqual(errors, []);
  },
  async W15(browser, mutation) {
    // the owner's phone screenshot, 2026-11-30: a Hebrew numbered list in an assistant bubble. The message starts with a
    // Latin word, so a bubble that takes its direction from the whole text reads left to right; every line has its own.
    const projects = [{ id: 'p_list', title: 'רשימה', updated_at: '2026-11-30T10:00:00Z' }];
    const { page, errors } = await open(browser, mutation, { projects, hash: '#project=p_list', preseed: false, viewport: IPHONE, listMessage: LIST_MESSAGE });
    const state = await page.evaluate(() => {
      const bubble = [...document.querySelectorAll('#thread .bubble.assistant')].pop();
      const items = [...bubble.querySelectorAll('.msgItem')].map(it => {
        const r = it.getBoundingClientRect(), n = it.querySelector('.msgNum').getBoundingClientRect(), x = it.querySelector('.msgTxt').getBoundingClientRect();
        return { top: r.top, bottom: r.bottom, right: r.right, left: r.left, numRight: n.right, numLeft: n.left, txtRight: x.right,
          lines: Math.round(x.height / parseFloat(getComputedStyle(it.querySelector('.msgTxt')).lineHeight)), dir: getComputedStyle(it).direction,
          text: it.textContent };
      });
      const latin = [...bubble.querySelectorAll('.msgItem')].find(it => /Hello/.test(it.textContent));
      return { items, latin: latin && { dir: getComputedStyle(latin).direction, numLeft: latin.querySelector('.msgNum').getBoundingClientRect().left, left: latin.getBoundingClientRect().left },
        plaintext: bubble.querySelector('.msgLine') && getComputedStyle(bubble.querySelector('.msgLine')).unicodeBidi, align: bubble.querySelector('.msgLine') && getComputedStyle(bubble.querySelector('.msgLine')).textAlign,
        overflowX: document.documentElement.scrollWidth > innerWidth };
    });
    await page.close();
    const hebrew = state.items.filter(i => !/Hello/.test(i.text));
    assert.equal(hebrew.length, 3, `three numbered items are three blocks (found ${state.items.length} items)`);
    for (const [k, it] of hebrew.entries()) {
      assert.equal(it.dir, 'rtl', `item ${k + 1} runs right to left`);
      assert.ok(Math.abs(it.right - it.numRight) <= 2, `item ${k + 1}: its number sits at the right edge (item right ${it.right}, number right ${it.numRight})`);
      assert.ok(it.txtRight <= it.numLeft + 1, `item ${k + 1}: the text is beside the number, not under or over it`);
      if (k) assert.ok(it.top >= hebrew[k - 1].bottom - 1, `item ${k + 1} starts on a new line below item ${k} (${it.top} vs ${hebrew[k - 1].bottom})`);
    }
    assert.ok(hebrew.some(i => i.lines >= 2), 'a long item wraps, and the wrapped line stays beside its own text');
    assert.ok(state.latin && state.latin.dir === 'ltr' && Math.abs(state.latin.numLeft - state.latin.left) <= 2, 'an English item in the same message starts at the left');
    assert.equal(state.plaintext, 'plaintext', 'each line takes the direction of its own text (unicode-bidi)');
    assert.ok(['start', 'right'].includes(state.align), `the text aligns to the start (${state.align})`);
    assert.equal(state.overflowX, false);
    assert.deepEqual(errors, []);
  },
  async W16(browser, mutation) {
    // the owner's phone: "03-" at the end of one line and "5551234" on the next. The same sentence is written with 0 to 13
    // filler words before the number, so for some of them the number falls exactly where a line ends on a 390px screen.
    const RUNS = ['03-5551234', '052-1234567', '16 ₪', '12:00-23:00', '100-200 ₪'];
    const filler = n => Array.from({ length: n }, (_, i) => ['מילה', 'ארוכה', 'כאן', 'בצ׳אט'][i % 4]).join(' ');
    const messages = [];
    for (const run of RUNS) for (let n = 0; n < 14; n++) messages.push({ role: 'assistant', content: `${filler(n)} אפשר להתקשר אלינו בטלפון ${run} בכל יום.` });
    const projects = [{ id: 'p_phone', title: 'טלפון', updated_at: '2026-11-30T10:00:00Z' }];
    const { page, errors } = await open(browser, mutation, { projects, hash: '#project=p_phone', preseed: false, viewport: IPHONE, thread: messages });
    const found = await page.evaluate(() => [...document.querySelectorAll('#thread .bubble.assistant')].map(b => {
      const run = b.querySelector('bdi.ltrRun');
      return run && { text: run.textContent, dir: run.getAttribute('dir'), boxes: run.getClientRects().length, wrap: getComputedStyle(run).whiteSpace };
    }));
    await page.close();
    assert.equal(found.length, messages.length);
    for (const [i, f] of found.entries()) {
      assert.ok(f, `message ${i}: the phone number, price or time is wrapped as its own left-to-right run`);
      assert.equal(f.text, RUNS[Math.floor(i / 14)], `message ${i}: the run is whole and in order (${f.text})`);
      assert.equal(f.dir, 'ltr');
      assert.equal(f.boxes, 1, `message ${i}: "${f.text}" is on one line, not split across two (${f.boxes} boxes)`);
    }
    assert.deepEqual(errors, []);
  },
  async W17(browser, mutation) {
    const { page, errors } = await open(browser, mutation, { viewport: IPHONE });
    const took = await page.evaluate(() => {
      const time = text => { const t0 = performance.now(); messageBody(text); return performance.now() - t0; };
      return { digits: time('7'.repeat(60000)), commas: time('1,'.repeat(30000)), rendered: messageBody('בין 100-200 ₪ לחודש').querySelectorAll('bdi.ltrRun').length };
    });
    await page.close();
    // The unbounded pattern is quadratic: it took 320 ms for 20000 digits on the CI runner of 2026-11-30 and under 200 ms
    // on a faster one (main 66f8f4c: the old code passed a 200 ms limit and this scenario proved nothing). Three times
    // the input takes nine times as long, about 3 s on the slow runner and still over 1 s on one three times faster;
    // the bounded pattern needs about 25 ms. The limit sits between the two with a wide margin on both sides.
    assert.ok(took.digits < 400, `60000 digits render in ${took.digits.toFixed(0)} ms (limit 400)`);
    assert.ok(took.commas < 400, `60000 characters of digits and commas render in ${took.commas.toFixed(0)} ms (limit 400)`);
    assert.equal(took.rendered, 1, 'a range is one run');
    assert.deepEqual(errors, []);
  },
  async W18(browser, mutation) {
    const { page, errors, calls } = await open(browser, mutation, { viewport: IPHONE });
    // on the welcome there is no open project: the button is off, and the menu says why
    await page.locator('#mobileMenuBtn').click();
    const welcome = await page.evaluate(() => ({ disabled: document.getElementById('projectMenuBtn').disabled,
      hint: !document.getElementById('renameHint').hidden && document.getElementById('renameHint').getBoundingClientRect().height > 0,
      described: document.getElementById('projectMenuBtn').getAttribute('aria-describedby') }));
    assert.equal(welcome.disabled, true);
    assert.equal(welcome.hint, true, 'the disabled button says why');
    assert.equal(welcome.described, 'renameHint');
    // open a project from the menu, then the settings: the list is not squeezed
    await page.locator('#sbProjects button[data-project="p_old"]').click();
    await settle(page);
    await page.locator('#mobileMenuBtn').click();
    await page.locator('#sbSettings summary').click();
    await settle(page);
    const shown = await page.evaluate(() => {
      const list = document.getElementById('sbProjects').getBoundingClientRect();
      const rows = [...document.querySelectorAll('#sbProjects button')].map(b => ({ h: b.getBoundingClientRect().height, pill: (() => { const p = b.querySelector('.sbStatus').getBoundingClientRect(), r = b.getBoundingClientRect(); return p.top >= r.top - 1 && p.bottom <= r.bottom + 1; })() }));
      return { listHeight: list.height, rows, hint: document.getElementById('renameHint').hidden };
    });
    assert.equal(shown.hint, true, 'with a project open the hint is gone');
    assert.ok(shown.rows.length === 2 && shown.rows.every(r => r.h >= 44 && r.pill), `both rows keep their height and their pills (${JSON.stringify(shown.rows)})`);
    assert.ok(shown.listHeight >= 88, `the project list keeps its height with the settings open (${shown.listHeight}px)`);
    await page.locator('#sbSettings summary').click();
    // the dialog
    await page.locator('#projectMenuBtn').click();
    await settle(page);
    assert.equal(await page.evaluate(() => document.getElementById('projectDialog').open), true, 'the dialog opens');
    await page.locator('#renameInput').fill('שם חדש');
    await page.locator('#renameBtn').click();
    await settle(page);
    assert.ok(calls.some(c => c.startsWith('PATCH /api/v28/projects/p_old') && c.includes('שם חדש')), `rename sent its PATCH (calls: ${JSON.stringify(calls)})`);
    await page.locator('#archiveBtn').click();
    await settle(page);
    assert.ok(calls.some(c => c === 'POST /api/v28/projects/p_old/archive'), `archive sent its POST (calls: ${JSON.stringify(calls)})`);
    await page.close();
    assert.deepEqual(errors, []);
  },
  async W14(browser, mutation) {
    const { page, errors } = await open(browser, mutation, { me: { id: 'usr_9', email: 'x@example.test', display_name: 'דנה' } });
    const state = await page.evaluate(() => ({ chips: document.querySelectorAll('.welcomeChips button').length, can: !!document.querySelector('.welcomeCan'), hi: document.querySelector('.welcomeHi')?.textContent }));
    await page.close();
    assert.equal(state.chips, 0, `the server said nothing about what may be built, so nothing is offered (offered: ${state.chips})`);
    assert.equal(state.can, false);
    assert.equal(state.hi, 'שלום דנה! מה בונים היום?');
    assert.deepEqual(errors, []);
  },
});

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
