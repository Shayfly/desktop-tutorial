/* The plan screen's "I did not ask for this" button (owner approval 2026-12-21), in real Chromium, on the real app.js.
 *
 * The routes are mocked (as tests/feasibility_words_browser.cjs does) but every body is built by the REAL endpoints:
 * tests/capability_dismissal_fixture.py runs the planner, the quote and the plan routes for a hotel-lobby game (the false
 * positive: "lobby" read as a multiplayer lobby, no price, the build blocked) and prints the plan before the tap, after it and after
 * "bring back". The mock is stateful: the tap switches to the "after" bodies, "bring back" to the "restored" ones, a reload keeps the state
 * (the server stores it; here the mock does).
 *
 * Proved: the blocked plan shows the capability with a button in the customer's words (never the planner's English), the tap sends
 * exactly {brief_revision, key, action}, the capability leaves the list, the blocker line is gone and the price shows, the screen
 * says in plain words what happened, after a reload it is still gone, "bring back" returns it, and a capability the server did not mark
 * has no button. Each mutation of app.js below must make this test FAIL, or the test proves nothing. Every wait is bounded.
 */
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');

const ROOT = path.join(__dirname, '..');
const APP = fs.readFileSync(path.join(ROOT, 'omni_prod/assets/app.js'), 'utf8');
const FIX = JSON.parse(execFileSync('python3', [path.join(__dirname, 'capability_dismissal_fixture.py')],
  { cwd: ROOT, encoding: 'utf8', maxBuffer: 64 * 1024 * 1024, stdio: ['ignore', 'pipe', 'ignore'] }));
const browserOptions = process.env.CHROMIUM_PATH
  ? { executablePath: process.env.CHROMIUM_PATH, args: ['--no-sandbox', '--disable-gpu'] } : {};
const LONG_MS = 10000, SHORT_MS = 4000;
const SHOT = process.env.DISMISS_SHOT_DIR || '';
setTimeout(() => { console.error('watchdog: the browser test took more than 3 minutes'); process.exit(2); }, 3 * 60 * 1000).unref();

async function run(browser, app, options = {}) {
  const page = await browser.newPage({ viewport: { width: options.width || 420, height: 1400 } });
  page.setDefaultTimeout(options.mutated ? SHORT_MS : LONG_MS);
  await page.addInitScript(() => { try { localStorage.setItem('148ai_lang', 'he'); } catch (e) { /* */ } });
  const state = { step: options.first || 'before', posts: [] };       // the server's memory: what the stored brief says
  const bump = x => { const c = JSON.parse(JSON.stringify(x)); if (c.brief_revision != null) c.brief_revision += 1; if (c.brief && c.brief.revision != null) c.brief.revision += 1; return c; };
  const bodies = () => state.bumped ? { plan: bump(FIX[state.step]), disc: bump(FIX['disc_' + state.step]) } : { plan: FIX[state.step], disc: FIX['disc_' + state.step] };
  await page.route('**/*', async route => {
    const u = new URL(route.request().url()), p = u.pathname, j = (x, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(x) });
    if (p === '/fixture') return route.fulfill({ contentType: 'text/html', body: fs.readFileSync(path.join(ROOT, 'omni_prod/assets/index.html'), 'utf8') });
    if (p === '/assets/app.js') return route.fulfill({ contentType: 'application/javascript', body: app });
    if (p.startsWith('/assets/')) return route.fulfill({ path: path.join(ROOT, 'omni_prod', p) });
    if (p === '/api/v28/me') return j({ email: 'noa@example.test' });
    if (p === '/api/v28/m5/status') return j({ blockers: [] });
    if (p === '/api/v28/projects') return j({ projects: [{ id: 'p1', title: 'x' }] });
    if (/\/conversation$/.test(p)) return j({ messages: [{ role: 'customer', content: '.' }, { role: 'assistant', content: '.' }], turn: { actions: [] }, plan: null, discovery: bodies().disc });
    if (/\/discovery$/.test(p)) return j(bodies().disc);
    if (/\/build-contracts$/.test(p)) return j(bodies().plan);
    if (/\/capability-dismissals$/.test(p)) {
      const body = JSON.parse(route.request().postData() || '{}');
      state.posts.push(body);
      if (options.stale && !state.bumped) {      // the request changed in the meantime (another tab or the chat): the server says so, in Hebrew
        state.bumped = true;
        return j({ detail: { error: 'brief_stale', revision: body.brief_revision + 1, message: 'הבקשה השתנתה בינתיים. הסתכלו על התוכנית המעודכנת ולחצו שוב.' } }, 409);
      }
      if (options.first === 'infra_before') {      // the scheduled-jobs row (2026-12-24)
        if (body.key !== 'scheduled_http') return j({ detail: { error: 'unexpected' } }, 409);
        state.step = body.action === 'dismiss' ? 'infra_after' : 'infra_restored';
        return j(FIX[state.step]);
      }
      if (body.action === 'dismiss' && body.key === 'game.matchmaking') state.step = 'after';
      else if (body.action === 'restore' && body.key === 'game.matchmaking') state.step = 'restored';
      else return j({ detail: { error: 'unexpected' } }, 409);
      return j(FIX[state.step]);
    }
    if (/\/proposal$/.test(p)) return j({}, 404);
    if (/\/builds\/latest$/.test(p)) return j({ build: null });
    if (p.startsWith('/api/')) return j({});
    return route.fulfill({ status: 404, body: '' });
  });
  const out = { problems: [], state };
  const bad = m => out.problems.push(m);
  await page.goto('http://platform.test/fixture#project=p1');
  await page.waitForFunction(() => typeof S === 'object' && S.signedIn && S.chat);
  const planReady = async () => { await page.waitForFunction(() => S.plan && !document.getElementById('planPanel').hidden); await page.evaluate(() => openTab('plan')); await page.waitForFunction(() => document.getElementById('planPanel').offsetParent !== null); };
  try { await planReady(); } catch (e) { bad('the plan never reached the screen'); await page.close(); return out; }
  const text = () => page.locator('#planPanel').evaluate(n => n.textContent);
  const rowKeys = () => page.locator('#planPanel li[data-cap]').evaluateAll(ns => ns.map(n => n.getAttribute('data-cap')));

  if (options.first === 'infra_before') {
    // 2026-12-24: scheduled jobs that only the request's words asked for block the plan ("חלק מהאפליקציה עוד לא מוכן: משימות מתוזמנות");
    // that row has the same button, no other infrastructure row has one, the tap sends the kind, the row and the block go, and there is a way back
    const row = 'li[data-infra="scheduled_http"]';
    const ib = page.locator(row + ' button.dismissBtn');
    if (await ib.count() !== 1) bad('the scheduled-jobs row has no "לא ביקשתי את זה" button');
    else if ((await ib.textContent()).trim() !== 'לא ביקשתי את זה') bad('the button on the scheduled-jobs row does not say "לא ביקשתי את זה"');
    if (!(await page.locator(row).textContent()).includes('משימות מתוזמנות')) bad('the row does not say "משימות מתוזמנות"');
    if (await page.locator('li[data-infra="database"] button.dismissBtn').count()) bad('the storage row has a button: it must stay');
    if (!/readinessStatus blocked/.test(await page.locator('#planPanel .readinessStatus').getAttribute('class'))) bad('the plan is not shown as blocked before the tap');
    if (await ib.count() === 1) await ib.click();
    try { await page.waitForFunction(() => !document.querySelector('li[data-infra="scheduled_http"]')); } catch (e) { bad('the scheduled-jobs row is still listed after the tap'); }
    try { await page.waitForFunction(() => /הסרנו מהתוכנית: משימות מתוזמנות/.test(document.getElementById('dismissMsg').textContent)); }
    catch (e) { bad('the screen does not say that scheduled jobs were removed'); }
    const b = state.posts[0] || {};
    if (state.posts.length !== 1 || b.key !== 'scheduled_http' || b.action !== 'dismiss' || b.brief_revision !== FIX.infra_before.brief_revision) bad('the request is not {revision, scheduled_http, dismiss}: ' + JSON.stringify(state.posts));
    if (!/readinessStatus ready/.test(await page.locator('#planPanel .readinessStatus').getAttribute('class'))) bad('the screen does not say it is ready to build after the tap');
    if (SHOT && !options.mutated) await page.screenshot({ path: path.join(SHOT, 'infra_after.png'), fullPage: true });
    const back = page.locator('li[data-dismissed="scheduled_http"] button.restoreBtn');
    if (await back.count() !== 1) bad('there is no way back ("החזר") for the scheduled jobs');
    else {
      await back.click();
      try { await page.waitForFunction(() => !!document.querySelector('li[data-infra="scheduled_http"] button.dismissBtn')); } catch (e) { bad('"החזר" did not bring the scheduled-jobs row back'); }
    }
    await page.close();
    return out;
  }

  // 1. blocked: the capability is listed with its button, in the customer's words
  out.beforeKeys = await rowKeys();
  out.beforeText = await text();
  if (!out.beforeKeys.includes('game.matchmaking')) bad('the false capability is not listed before the tap');
  const btn = page.locator('li[data-cap="game.matchmaking"] button.dismissBtn');
  if (await btn.count() !== 1) bad('the false capability has no "לא ביקשתי את זה" button');
  else if ((await btn.textContent()).trim() !== 'לא ביקשתי את זה') bad('the button does not say "לא ביקשתי את זה"');
  if (!out.beforeText.includes('שידוך שחקנים')) bad('the capability is not named in the customer\'s words');
  { const m = out.beforeText.match(/.{0,30}(matchmaking|game\.).{0,30}/i); if (m) bad('a planner word is on the screen: ' + m[0]); }
  if (out.beforeText.includes(FIX.before.blocked_reason.message) === false) bad('the blocked reason is not on the screen before the tap');
  if (await page.locator('li[data-cap="software.plan"], li[data-cap="target.web"] button.dismissBtn').count()) bad('a capability the server did not mark has a button');
  if (SHOT && !options.mutated) await page.screenshot({ path: path.join(SHOT, 'before.png'), fullPage: true });

  if (options.staleOnly) {
    await btn.click();
    try { await page.waitForFunction(() => /הבקשה השתנתה בינתיים/.test(document.getElementById('dismissMsg').textContent)); }
    catch (e) { bad('the screen does not say, in Hebrew, that the request changed'); }
    try { await page.waitForFunction(rev => S.plan && S.plan.brief_revision === rev, FIX.before.brief_revision + 1); }
    catch (e) { bad('the plan on the screen is still the old revision after a stale refusal'); }
    const again = page.locator('li[data-cap="game.matchmaking"] button.dismissBtn');
    try { await again.click(); await page.waitForFunction(() => !document.querySelector('li[data-cap="game.matchmaking"]')); }
    catch (e) { bad('the second tap did not remove it'); }
    if (state.posts.length !== 2) bad(`${state.posts.length} requests were sent, 2 expected`);
    else if (state.posts[1].brief_revision !== FIX.before.brief_revision + 1) bad('the second tap carries revision ' + state.posts[1].brief_revision + ', not the new one');
    await page.close();
    return out;
  }

  // 2. the tap
  if (await btn.count() === 1) await btn.click();
  try {
    await page.waitForFunction(() => !document.querySelector('li[data-cap="game.matchmaking"]'));
  } catch (e) { bad('the capability is still listed after the tap'); }
  try { await page.waitForFunction(() => /הסרנו מהתוכנית/.test(document.getElementById('dismissMsg').textContent)); }
  catch (e) { bad('the screen does not say what was removed'); }
  out.afterText = await text();
  out.afterKeys = await rowKeys();
  out.msg = await page.locator('#dismissMsg').textContent();
  if (state.posts.length !== 1) bad(`${state.posts.length} requests were sent, 1 expected`);
  else {
    const b = state.posts[0];
    if (b.key !== 'game.matchmaking' || b.action !== 'dismiss' || b.brief_revision !== FIX.before.brief_revision) bad('the request is not {revision, key, dismiss}: ' + JSON.stringify(b));
  }
  if (out.afterText.includes(FIX.before.blocked_reason.message)) bad('the blocked line is still on the screen');
  if (/game\.multiplayer|משחק מרובה משתתפים/.test(out.afterKeys.join(' ') + (await page.locator('li[data-cap]').allTextContents()).join(' '))) bad('the dependency of the removed capability is still listed');
  if (!/שידוך שחקנים/.test(out.msg)) bad('the message does not name what was removed');
  if (!/המחיר עודכן/.test(out.msg)) bad('the message does not say the price was updated');
  if (!/אפשר להתחיל לבנות|לאשר את התוכנית שוב/.test(out.msg)) bad('the message does not say what to do next');
  if (await page.locator('li[data-dismissed="game.matchmaking"] button.restoreBtn').count() !== 1) bad('there is no way back ("החזר") for what was removed');
  if (!/readinessStatus ready/.test(await page.locator('#planPanel .readinessStatus').getAttribute('class'))) bad('the screen does not say it is ready to build');
  if (SHOT && !options.mutated) await page.screenshot({ path: path.join(SHOT, 'after.png'), fullPage: true });

  // 3. a reload: the server's memory still says removed
  await page.reload();
  await page.waitForFunction(() => typeof S === 'object' && S.signedIn && S.chat);
  try { await planReady(); out.reloadKeys = await rowKeys(); if (out.reloadKeys.includes('game.matchmaking')) bad('the capability came back after a reload'); }
  catch (e) { bad('the plan did not come back after a reload'); }

  // 4. the way back
  const back = page.locator('li[data-dismissed="game.matchmaking"] button.restoreBtn');
  if (await back.count() === 1) {
    await back.click();
    try { await page.waitForFunction(() => !!document.querySelector('li[data-cap="game.matchmaking"]')); } catch (e) { bad('"החזר" did not bring the capability back'); }
    try { await page.waitForFunction(() => /התוכנית עדיין חסומה: /.test(document.getElementById('dismissMsg').textContent)); }
    catch (e) { bad('after "bring back" the plan is blocked again and the message does not say so, with the reason'); }
    if (state.posts.length !== 2 || state.posts[1].action !== 'restore') bad('the way back sent the wrong request: ' + JSON.stringify(state.posts));
  } else bad('no "החזר" button after a reload');
  out.over = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  if (out.over > 1) bad(`the page scrolls sideways by ${out.over}px on a phone`);
  await page.close();
  return out;
}

// a stale tab: the first tap is refused with 409, the screen says so in Hebrew and takes the new revision, the second tap carries it
async function runStale(browser, app, mutated) {
  const out = await run(browser, app, { stale: true, mutated, staleOnly: true });
  return out;
}

// each mutation of app.js must make the test fail
const MUTATIONS = [
  ['the button is never drawn', "c.can_dismiss ? h('button', { type: 'button', class: 'ghost dismissBtn'", "false ? h('button', { type: 'button', class: 'ghost dismissBtn'"],
  ['the button asks to restore, not dismiss', "onclick: () => dismissCapability(c.key, 'dismiss')", "onclick: () => dismissCapability(c.key, 'restore')"],
  ['the screen is not updated with the new plan', "S.plan = plan; S.planRequest = null;\n    await loadProposal();", "S.planRequest = null;\n    await loadProposal();"],
  ['the screen does not say what happened', "say((d.action === 'restore' ? t('dismissRestored') : t('dismissRemoved'))(d.name || '')", "say(''+(d.name||'')"],
  ['the way back is not drawn', "const dismissedRows = (p.dismissed_capabilities || []).map(", "const dismissedRows = ([]).map("],
  ['the planner name is shown instead of the customer\'s words', "c.can_dismiss && c.name ? c.name : (c.purpose || c.key)", "(c.purpose || c.key)"],
  ['a blocked plan is not said to be blocked', "plan.blocked_reason && plan.blocked_reason.message ? t('dismissStillBlocked') + plan.blocked_reason.message : ''", "''"],
  ['infra: the button of the scheduled-jobs row is never drawn', "i.can_dismiss ? h('button', { type: 'button', class: 'ghost dismissBtn'", "false ? h('button', { type: 'button', class: 'ghost dismissBtn'"],
  ['infra: the tap on the scheduled-jobs row sends nothing the server knows', "onclick: () => dismissCapability(i.kind, 'dismiss')", "onclick: () => dismissCapability('infrastructure.' + i.kind, 'dismiss')"],
  ['stale: the plan is not refreshed after a stale refusal', "S.plan = null; S.planRequest = null;\n        await requestBriefPlan(true);", "S.planRequest = null;"],
  ['stale: the server\'s words are not shown', "words = e.detail.message;", "words = t('dismissFailed');"],
];

(async () => {
  const browser = await chromium.launch(browserOptions);
  let failed = 0;
  try {
    const real = await run(browser, APP);
    if (real.problems.length) { failed++; console.error('REAL app.js:', real.problems); } else console.log('real app.js: ok');
    const stale = await runStale(browser, APP, false);
    if (stale.problems.length) { failed++; console.error('REAL app.js, stale tab:', stale.problems); } else console.log('real app.js, stale tab: ok');
    const infra = await run(browser, APP, { first: 'infra_before' });
    if (infra.problems.length) { failed++; console.error('REAL app.js, scheduled-jobs row:', infra.problems); } else console.log('real app.js, scheduled-jobs row: ok');
    for (const [name, from, to] of MUTATIONS) {
      if (APP.split(from).length !== 2) { failed++; console.error(`mutation "${name}" does not apply exactly once`); continue; }
      let r;
      try { r = await (name.startsWith('stale:') ? runStale(browser, APP.replace(from, to), true) : run(browser, APP.replace(from, to), { mutated: true, first: name.startsWith('infra:') ? 'infra_before' : undefined })); } catch (e) { r = { problems: ['threw: ' + String(e.message).slice(0, 80)] }; }
      if (!r.problems.length) { failed++; console.error(`mutation "${name}" was NOT caught`); } else console.log(`mutation caught: ${name} (${r.problems[0].slice(0, 70)})`);
    }
  } finally { await browser.close(); }
  if (failed) { console.error(`FAILED: ${failed}`); process.exit(1); }
  console.log('capability dismissal browser test: ok');
})().catch(e => { console.error(e); process.exit(1); });
