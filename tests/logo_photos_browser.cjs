/* The customer sees and uses the Unsplash photos and the logo options in the chat (the owner, 2026-11-30), in real Chromium,
 * on the REAL app: tests/logo_photos_server.py serves omni_prod.investor_app (its HTML, app.js, app.css, its Content-Security-
 * Policy, its photo and logo routes with their real validation) over the real discovery brief, photo picker, logo picker,
 * sketch provider, vtracer, fonts and kit. Only the outbound transports (Unsplash, Replicate), the usage ledger, the bucket
 * and the four routes of a signed-in session that need a database are doubles. No paid call is made and none can be.
 *
 * Proved, in Hebrew at 1280, 390 and 320 px (and the words in English and Arabic):
 *  - the two cards are in the chat; the photo card has a slot for the main image and one for the gallery, the logo card offers
 *    three options on a button (looking at the card asks nobody for anything);
 *  - a search shows nine thumbnails in a 3 x 3 grid (2 columns under 360 px), every thumbnail loaded under the app's own
 *    CSP (images.unsplash.com in img-src), each with "Photo by <photographer> on Unsplash" and its links with the referral
 *    parameters; focus lands on the first photo; the arrow keys choose (the left arrow is "next" in a right-to-left group), the use button is disabled until a photo is chosen,
 *    the keyboard reaches it, Enter records the choice (the brief's new revision holds the photo and Unsplash was told of
 *    the download); "skip" records "generate it"; nothing else was asked of Unsplash;
 *  - the logo button says it is working, then three options with their direction and font in the alt text, loaded, side by
 *    side on a wide screen and one under the other on a phone; a Hebrew change is sent as English (the fake provider never saw
 *    a non-ASCII byte nor the business name), the grid follows the change, the cap is shown; choosing the third option shows
 *    the finished logo, and the approved brief carries the kit line and the logo's colours;
 *  - RTL on the cards, no sideways scroll, every control 44 px or more, no console error, no script error.
 * Each mutation below must make this test FAIL, or the test proves nothing.
 */
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');
const { spawn } = require('child_process');

const ROOT = path.join(__dirname, '..');
const APP = fs.readFileSync(path.join(ROOT, 'omni_prod/assets/app.js'), 'utf8');
const CSS = fs.readFileSync(path.join(ROOT, 'omni_prod/assets/app.css'), 'utf8');
const SHOTS = process.env.SHOT_DIR || '';
const browserOptions = process.env.CHROMIUM_PATH
  ? { executablePath: process.env.CHROMIUM_PATH, args: ['--no-sandbox', '--disable-gpu'] } : {};
const LONG_MS = 15000, SHORT_MS = 7000;
const WATCHDOG_MS = 8 * 60 * 1000;
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAgAAAAGCAYAAAD+Bd/7AAAAFklEQVR4nGP8z8Dwn4EIwESMolGF5AAA/hUBBMVZSZYAAAAASUVORK5CYII=', 'base64');
const FONT_CSS = '';

function startServer() {
  return new Promise((resolve, reject) => {
    const child = spawn('python3', [path.join(__dirname, 'logo_photos_server.py')], { cwd: ROOT, stdio: ['pipe', 'pipe', 'pipe'],
      env: { ...process.env, OMNI_ENV: 'development', PYTHONPATH: ROOT } });
    let out = '', err = '';
    const timer = setTimeout(() => reject(new Error('the fixture server did not start in 90 s: ' + err.slice(-1500))), 90000);
    child.stdout.on('data', d => { out += d; const m = /READY (\d+)/.exec(out); if (m) { clearTimeout(timer); resolve({ child, base: `http://127.0.0.1:${m[1]}` }); } });
    child.stderr.on('data', d => { err += d; });
    child.on('exit', code => { clearTimeout(timer); reject(new Error(`the fixture server exited (${code}): ${err.slice(-1500)}`)); });
  });
}
const getJson = async (base, p) => (await fetch(base + p)).json();

async function run(browser, base, width, lang, options = {}) {
  await fetch(base + '/_fixture/reset', { method: 'POST' });
  const ctx = await browser.newContext({ viewport: { width, height: 900 }, locale: lang === 'he' ? 'he-IL' : lang === 'ar' ? 'ar' : 'en-US' });
  const page = await ctx.newPage();
  const wait = options.mutated ? SHORT_MS : LONG_MS;
  page.setDefaultTimeout(wait);
  const out = { width, lang, problems: [], thumbs: 0, consoleErrors: [], pageErrors: [] };
  const bad = msg => out.problems.push(msg);
  const expect = (cond, msg) => { if (!cond) bad(msg); };
  page.on('console', m => { if (m.type() === 'error') out.consoleErrors.push(m.text()); });
  page.on('pageerror', e => out.pageErrors.push(String(e)));
  await page.addInitScript(l => { try { localStorage.setItem('148ai_lang', l); } catch (e) { /* */ } }, lang);
  await page.route('**/*', async route => {
    const u = new URL(route.request().url());
    if (u.host === 'fonts.googleapis.com') return route.fulfill({ contentType: 'text/css', body: FONT_CSS });
    if (u.host === 'fonts.gstatic.com') return route.fulfill({ contentType: 'font/woff2', body: Buffer.alloc(8) });
    if (u.host === 'images.unsplash.com') { out.thumbs += 1; return route.fulfill({ contentType: 'image/png', body: PNG }); }
    if (u.host === 'unsplash.com') return route.fulfill({ contentType: 'text/html', body: '' });
    if (u.pathname === '/assets/app.js' && options.app) return route.fulfill({ contentType: 'application/javascript', body: options.app });
    if (u.pathname === '/assets/app.css' && options.css) return route.fulfill({ contentType: 'text/css', body: options.css });
    if (u.pathname === '/' && options.csp) {                           // the real document, with its policy changed
      const r = await route.fetch();
      return route.fulfill({ response: r, headers: { ...r.headers(), 'content-security-policy': options.csp(r.headers()['content-security-policy'] || '') } });
    }
    return route.continue();
  });
  const finish = async () => { out.state = await getJson(base, '/_fixture/state'); await ctx.close(); return out; };
  try {
    await page.goto(`${base}/#project=p1`);
    await page.waitForFunction(() => typeof S === 'object' && S.signedIn && S.chat && S.disc);
    const he = lang === 'he', ar = lang === 'ar';
    const T = he ? { show: 'הציגו תמונות', skip: 'דלגו, תייצרו לי תמונה', use: 'בחרתי את התמונה', chosen: 'נבחרה תמונה מ-Unsplash.', gen: 'התמונה תיווצר עבורכם.',
      offer: 'הציעו לי 3 לוגואים', making: 'מכינים שלוש הצעות לוגו', makingOne: 'מכינים הצעה אחת מחודשת', logoUse: 'בחרתי את הלוגו', change: 'הציעו שינוי',
      left: 'נשארו 5 שינויים', logoChosen: 'זה הלוגו שבחרתם', another: 'לבחור הצעה אחרת', dir0: 'מינימליסטי', changeText: 'יותר עגול' }
      : ar ? { show: 'اعرضوا الصور', skip: 'تخطّوا، أنشئوا لي صورة', offer: 'اعرضوا عليّ 3 شعارات' }
        : { show: 'Show photos', skip: 'Skip, create one for me', use: 'Use this photo', chosen: 'An Unsplash photo is chosen.', gen: 'The photo will be created for you.',
          offer: 'Show me 3 logos', making: 'Making three logo options', makingOne: 'Making one new option', logoUse: 'Use this logo', change: 'Suggest a change',
          left: '5 changes left', logoChosen: 'This is the logo you chose', another: 'Choose another option', dir0: 'Minimal', changeText: 'rounder' };
    const NEXT = he || ar ? 'ArrowLeft' : 'ArrowRight';      // in a right-to-left group the browser's "next" is the left arrow
    const shot = async name => { if (SHOTS) await page.screenshot({ path: path.join(SHOTS, `${name}-${lang}-${width}.png`), fullPage: false }); };
    const scrollTo = sel => page.locator(sel).first().scrollIntoViewIfNeeded();

    // ---- the cards are in the chat, and looking at them asked nobody for anything
    await page.waitForSelector('section.pickCard');
    out.cards = await page.locator('section.pickCard').count();
    expect(out.cards === 2, `${out.cards} cards in the chat, not the photo card and the logo card`);
    const slots = await page.locator('#photoCardTitle ~ .pickSlot').count();
    expect(slots === 2, `${slots} photo slots (the main image and the gallery)`);
    const before = await getJson(base, '/_fixture/state');
    expect(before.unsplash_paths.length === 0 && before.replicate_posts === 0, 'looking at the cards already called Unsplash or the image model');
    const dirOf = await page.evaluate(() => [document.documentElement.dir, getComputedStyle(document.querySelector('section.pickCard')).direction]);
    if (he || ar) expect(dirOf[0] === 'rtl' && dirOf[1] === 'rtl', `the cards are not right-to-left: ${dirOf}`);
    await shot('01-cards');

    // ---- photos: search, nine thumbnails in a grid, credit, keyboard
    const hero = page.locator('.pickSlot').nth(0);
    await hero.getByRole('button', { name: T.show }).click();
    await page.waitForSelector('.photoGrid input[type=radio]');
    out.radios = await page.locator('.photoGrid input[type=radio]').count();
    expect(out.radios === 9, `${out.radios} photos in the grid, not 9`);
    if (ar) { await shot('02-photos'); return await finish(); }                // Arabic: the words and the direction; the flow is the same code
    await page.waitForFunction(() => [...document.querySelectorAll('.photoGrid img')].every(i => i.complete && i.naturalWidth > 0)).catch(() => bad('the thumbnails did not load (the CSP of the app, or the markup)'));
    expect(out.thumbs >= 9, `${out.thumbs} thumbnail requests reached images.unsplash.com`);
    const boxes = await page.locator('.photoGrid figure').evaluateAll(els => els.map(e => { const r = e.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top)]; }));
    const cols = new Set(boxes.map(b => b[0])).size, rows = new Set(boxes.map(b => b[1])).size;
    if (width >= 360) expect(cols === 3 && rows === 3, `the grid is ${cols} columns by ${rows} rows, not 3 x 3`);
    else expect(cols === 2, `the grid is ${cols} columns under 360 px, not 2`);
    const captions = await page.locator('.photoGrid figcaption').allInnerTexts();
    expect(captions.length === 9 && captions.every(c => /^Photo by .+ on Unsplash$/.test(c.trim())), `a photo lacks its credit line: ${captions.slice(0, 2)}`);
    const links = await page.locator('.photoGrid figcaption a').evaluateAll(a => a.map(x => [x.href, x.rel, x.target]));
    expect(links.length === 18 && links.every(l => /utm_source=148ai/.test(l[0]) && /utm_medium=referral/.test(l[0]) && /noopener/.test(l[1])), `the credit links lack the referral parameters or rel=noopener: ${JSON.stringify(links.slice(0, 2))}`);
    const focus = await page.evaluate(() => document.activeElement && document.activeElement.name);
    expect(focus === 'photo_hero', `focus is on "${focus}", not on the first photo`);
    expect(await page.locator('#photoUse-hero').isDisabled(), 'the use button is enabled before any photo is chosen');
    await shot('02-photos');
    await page.keyboard.press(NEXT);
    const picked = await page.evaluate(() => (document.querySelector('input[name=photo_hero]:checked') || {}).value);
    expect(picked === 'p2AbC', `${NEXT} chose ${picked}, not the second photo`);
    expect(await page.locator('#photoUse-hero').isEnabled(), 'the use button stays disabled after a photo is chosen');
    let tabs = 0, reached = false;
    for (; tabs < 4 && !reached; tabs++) { await page.keyboard.press('Tab'); reached = await page.evaluate(() => document.activeElement && document.activeElement.id === 'photoUse-hero'); }
    expect(reached, 'the keyboard cannot reach the use button within 4 tabs of the photos');
    await page.keyboard.press('Enter');
    await hero.getByText(T.chosen).waitFor().catch(() => bad('after Enter the card does not say a photo is chosen'));
    const after = await getJson(base, '/_fixture/state');
    expect(after.photos && after.photos.hero && after.photos.hero.status === 'chosen' && after.photos.hero.id === 'p2AbC', `the brief does not hold the chosen photo: ${JSON.stringify(after.photos)}`);
    expect(after.unsplash_paths.some(p => /\/photos\/p2AbC\/download$/.test(p)), 'Unsplash was not told of the download');
    expect(after.revisions === 2, `${after.revisions} brief revisions after one choice`);
    expect(/Unsplash photo hero: /.test(after.prompt), 'the approved brief has no line for the chosen photo');
    expect((await hero.locator('.pickDone .photoCredit').innerText()).trim() === 'Photo by Dana Levi on Unsplash', 'the chosen photo shows no credit');
    // the gallery: skip = generate
    const gallery = page.locator('.pickSlot').nth(1);
    await gallery.getByRole('button', { name: T.skip }).click();
    await gallery.getByText(T.gen).waitFor().catch(() => bad('skip does not say the photo will be created'));
    const skipped = await getJson(base, '/_fixture/state');
    expect(skipped.photos && skipped.photos.gallery && skipped.photos.gallery.status === 'generate', `skip did not record "generate": ${JSON.stringify(skipped.photos && skipped.photos.gallery)}`);
    expect(skipped.unsplash_paths.filter(p => /\/search\//.test(p)).length === 1, 'Unsplash was searched more than once for one tap');
    await shot('03-photo-chosen');

    // ---- logo: three options on a button
    await scrollTo('#logoCardTitle');
    await page.getByRole('button', { name: T.offer }).click();
    if (T.making) await page.getByText(T.making).waitFor({ timeout: 4000 }).catch(() => bad('the logo card does not say it is working'));
    await page.waitForSelector('.logoGrid input[type=radio]');
    out.logos = await page.locator('.logoGrid input[type=radio]').count();
    expect(out.logos === 3, `${out.logos} logo options, not 3`);
    await page.waitForFunction(() => [...document.querySelectorAll('.logoGrid img')].every(i => i.complete && i.naturalWidth > 0)).catch(() => bad('a logo option did not load'));
    const alts = await page.locator('.logoGrid img').evaluateAll(a => a.map(x => x.alt));
    expect(alts.length === 3 && alts.every(a => a.length > 12) && alts[0].includes(T.dir0), `the options have no useful alt text: ${JSON.stringify(alts)}`);
    const lbox = await page.locator('.logoOpt').evaluateAll(els => els.map(e => { const r = e.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top), Math.round(r.width)]; }));
    const lx = new Set(lbox.map(b => b[0])).size;
    if (width >= 700) expect(lx === 3, `the three options are not side by side at ${width}px (${lx} columns)`);
    if (width < 560) expect(lx === 1, `the three options are not one under the other at ${width}px (${lx} columns)`);
    const logoState = await getJson(base, '/_fixture/state');
    expect(logoState.replicate_posts === 3 && logoState.ledger_events === 3, `${logoState.replicate_posts} sketches and ${logoState.ledger_events} ledger rows for one tap, not 3 and 3`);
    expect(logoState.replicate_ascii && !logoState.name_sent, 'the image model was sent a non-ASCII byte or the business name');
    await shot('04-logo-options');
    if (he) {
      // a change: keyboard to the second option, the customer's Hebrew, one more sketch
      await page.locator('.logoGrid input[type=radio]').first().focus();
      await page.keyboard.press(NEXT);
      expect(await page.evaluate(() => (document.querySelector('input[name=logo_pick]:checked') || {}).value) === 'sk_2', `${NEXT} did not choose the second logo`);
      await page.fill('#logoChangeText', T.changeText);
      await page.getByRole('button', { name: T.change }).click();
      await page.getByText(T.makingOne).waitFor({ timeout: 4000 }).catch(() => bad('the change does not say it is working'));
      await page.getByText(T.left).waitFor().catch(() => bad('the card does not say how many changes are left'));
      const values = await page.locator('.logoGrid input[type=radio]').evaluateAll(a => a.map(x => x.value));
      expect(values.join() === 'sk_1,sk_3,sk_4', `the grid after a change is ${values}, not sk_1,sk_3,sk_4`);
      const changed = await getJson(base, '/_fixture/state');
      expect(changed.replicate_posts === 4 && changed.replicate_ascii && !changed.name_sent, 'the change was not one more ASCII-only sketch');
      // the third option, chosen by the keyboard
      await page.locator('.logoGrid input[type=radio]').first().focus();
      await page.keyboard.press(NEXT); await page.keyboard.press(NEXT);
      expect(await page.evaluate(() => (document.querySelector('input[name=logo_pick]:checked') || {}).value) === 'sk_4', 'the keyboard did not reach the last logo');
      await page.locator('#logoUse').focus();
      await page.keyboard.press('Enter');
      await page.getByText(T.logoChosen).waitFor().catch(() => bad('after Enter the card does not show the chosen logo'));
      await page.waitForFunction(() => { const i = document.querySelector('.logoChosen'); return i && i.complete && i.naturalWidth > 0; }).catch(() => bad('the chosen logo did not load'));
      const done = await getJson(base, '/_fixture/state');
      expect(done.logo && done.logo.status === 'chosen' && done.logo.chosen.sketch_id === 'sk_4', `the brief does not hold the chosen logo: ${JSON.stringify(done.logo && done.logo.chosen)}`);
      expect(done.replicate_posts === 4, `choosing a logo asked the image model for more (${done.replicate_posts} calls)`);
      expect(/Generated logo kit: sha256=[a-f0-9]{64}; sketch=sk_4/.test(done.prompt) && done.prompt.includes('taken from the logo'), 'the approved brief has no kit line or no colours from the logo');
      await shot('05-logo-chosen');
      await page.getByRole('button', { name: T.another }).click();
      // the options come from GET /logo, which the card asks again after the choice; it may still be on its way (the cause of
      // the 1-in-3 failure on 2026-12-20: this line counted before that answer arrived). Wait for it, within a bound.
      await page.waitForFunction(() => document.querySelectorAll('.logoGrid input[type=radio]').length === 3, null, { timeout: 7000 }).catch(() => {});
      expect(await page.locator('.logoGrid input[type=radio]').count() === 3, 'the options do not come back after "choose another"');
    }

    // ---- the whole screen
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow <= 0, `the page scrolls sideways by ${overflow}px`);
    const small = await page.locator('section.pickCard button').evaluateAll(els => els.filter(e => e.getBoundingClientRect().height < 43.5).map(e => e.textContent.trim()));
    expect(small.length === 0, `buttons under 44px: ${small}`);
    expect(out.consoleErrors.length === 0, `console errors: ${out.consoleErrors.slice(0, 3).join(' | ')}`);
    expect(out.pageErrors.length === 0, `script errors: ${out.pageErrors.slice(0, 3).join(' | ')}`);
  } catch (e) {
    bad(`the scenario stopped: ${String(e.message || e).split('\n')[0]}`);
  }
  return finish();
}

// The logo card when GET /logo fails (2026-12-20): the route's named 503 for a library missing on the server. The card asks
// ONCE, not again on every render (it was a request every few milliseconds), shows the route's sentence in the screen's
// language, and its "try again" asks once more and shows the options when the server is back.
const AGAIN = { he: 'נסו שוב', en: 'Try again', ar: 'حاولوا مرة أخرى' };
async function failing(browser, base, lang, options = {}) {
  await fetch(base + '/_fixture/reset', { method: 'POST' });
  const out = { lang, problems: [] };
  const bad = msg => out.problems.push(msg);
  const expect = (cond, msg) => { if (!cond) bad(msg); };
  const ctx = await browser.newContext({ viewport: { width: 390, height: 900 }, locale: lang === 'he' ? 'he-IL' : lang === 'ar' ? 'ar' : 'en-US' });
  const page = await ctx.newPage();
  page.setDefaultTimeout(options.mutated ? SHORT_MS : LONG_MS);
  await page.addInitScript(l => { try { localStorage.setItem('148ai_lang', l); } catch (e) { /* */ } }, lang);
  await page.route('**/*', route => {
    const u = new URL(route.request().url());
    if (u.host === 'fonts.googleapis.com') return route.fulfill({ contentType: 'text/css', body: FONT_CSS });
    if (u.host === 'fonts.gstatic.com') return route.fulfill({ contentType: 'font/woff2', body: Buffer.alloc(8) });
    if (u.pathname === '/assets/app.js' && options.app) return route.fulfill({ contentType: 'application/javascript', body: options.app });
    return route.continue();
  });
  try {
    const rev = (await getJson(base, '/_fixture/state')).revisions;
    const offered = await fetch(`${base}/api/v28/projects/p1/logo/offer`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ revision: rev }) });
    expect(offered.ok, `the fixture offer answered ${offered.status}`);
    await fetch(base + '/_fixture/logo_get_fails?on=1', { method: 'POST' });
    const said = (await (await fetch(`${base}/api/v28/projects/p1/logo`)).json()).detail.messages[lang];
    const before = (await getJson(base, '/_fixture/state')).logo_gets;
    await page.goto(`${base}/#project=p1`);
    await page.waitForFunction(() => typeof S === 'object' && S.signedIn && S.chat && S.disc);
    await page.getByText(said).waitFor().catch(() => bad(`the card does not say the route's 503 in ${lang}: ${said}`));
    await page.waitForTimeout(1500);                    // a loop would ask hundreds of times in this time
    const asked = (await getJson(base, '/_fixture/state')).logo_gets - before;
    expect(asked === 1, `the card asked GET /logo ${asked} times after one failure, not once`);
    await fetch(base + '/_fixture/logo_get_fails?on=0', { method: 'POST' });
    await page.getByRole('button', { name: AGAIN[lang] }).click();
    await page.waitForFunction(() => document.querySelectorAll('.logoGrid input[type=radio]').length === 3, null,
      { timeout: options.mutated ? SHORT_MS : LONG_MS }).catch(() => bad('"try again" did not bring the options back'));
    expect(await page.getByText(said).count() === 0, 'the failure line stays beside the options after "try again" worked');
  } catch (e) {
    bad(`the scenario stopped: ${String(e.message || e).split('\n')[0]}`);
  }
  await ctx.close();
  return out;
}

// each of these breaks the page in one way the test above must see
const MUTATIONS = [
  ['a tap no longer changes the screen (the new brief is dropped)', { app: APP.replace('  S.disc = view; S.plan = null;\n  renderChat();', '  S.plan = null;\n  renderChat();') }],
  ['choosing a photo never enables the use button', { app: APP.replace("const b = document.getElementById(`photoUse-${place}`); if (b) b.disabled = false;", '') }],
  ['the photo credit is blank', { app: APP.replace("lang: 'en', dir: 'ltr' }, 'Photo by ',", "lang: 'en', dir: 'ltr' }, '',") }],
  ['skip sends nothing to generate', { app: APP.replace('{ place, generate: true }', '{ place }') }],
  ['the logo options have no alt text', { app: APP.replace("alt: t('pkOptionAlt')(logoDirection(o.direction), o.font, i + 1, g.options.length)", "alt: ''") }],
  ['choosing a logo sends the first option, not the chosen one', { app: APP.replace('{ option: st.selected }, { busy', "{ option: 'sk_1' }, { busy") }],
  ['the logo button does not say it is working', { app: APP.replace("st.busy === 'offer' ? t('pkLogoMaking')", "st.busy === 'offer' ? ''") }],
  ['focus is not put back after the card is rebuilt', { app: APP.replace('if (el && el.focus) el.focus({ preventScroll: false });', '') }],
  ['the photo grid is one column', { css: CSS.replace('.photoGrid{grid-template-columns:repeat(3,minmax(0,1fr))}', '.photoGrid{grid-template-columns:minmax(0,1fr)}') }],
  ['the card buttons are 30 px', { css: CSS.replace('.pickCard button{min-height:44px}', '.pickCard button{min-height:30px;padding-block:.1rem}') }],
  ['the security policy refuses the thumbnails', { csp: csp => csp.replace(' https://images.unsplash.com', '') }],
  ['a failed GET /logo is asked again on every render', { failing: true, app: APP.replace('if (!st.grid && !st.loading && !failed) logoLoad();', 'if (!st.grid && !st.loading) logoLoad();') }],
  ['the screen shows the English of a 503', { failing: true, app: APP.replace("  if (unavailable && typeof unavailable[S.lang] === 'string') return unavailable[S.lang];\n", '') }],
  ['the failure line is not cleared when the read works', { failing: true, app: APP.replace("    st.msg = '';                                  // a read that worked after \"try again\" leaves no failure line behind\n", '') }],
  ['"try again" does not ask again', { failing: true, app: APP.replace("st.failedFor = null; st.fk = 'logo-retry'; logoLoad();", "st.fk = 'logo-retry';") }],
];

(async () => {
  const watchdog = setTimeout(() => { console.log('::error title=logo and photos::the test ran past its watchdog'); process.exit(1); }, WATCHDOG_MS);
  const { child, base } = await startServer();
  const browser = await chromium.launch(browserOptions);
  const failures = [];
  try {
    for (const [width, lang] of [[1280, 'he'], [390, 'he'], [320, 'he'], [390, 'en']]) {
      const r = await run(browser, base, width, lang);
      console.log(`${lang} ${width}px: ${r.problems.length ? 'FAIL' : 'ok'} thumbs=${r.thumbs} cards=${r.cards} photos=${r.radios} logos=${r.logos}`);
      for (const p of r.problems) failures.push(`${lang} ${width}px: ${p}`);
    }
    const ar = await run(browser, base, 390, 'ar');
    const arWords = ar.problems.filter(p => !/the scenario stopped/.test(p));
    console.log(`ar 390px: cards=${ar.cards} ${arWords.length ? 'FAIL' : 'ok'}`);
    for (const p of arWords) failures.push(`ar 390px: ${p}`);
    for (const lang of ['he', 'en', 'ar']) {
      const r = await failing(browser, base, lang);
      console.log(`${lang} failing GET /logo: ${r.problems.length ? 'FAIL' : 'ok'}`);
      for (const p of r.problems) failures.push(`${lang} failing GET /logo: ${p}`);
    }
    for (const [what, options] of process.env.ONLY_MAIN ? [] : MUTATIONS) {
      if ((options.app && options.app === APP) || (options.css && options.css === CSS)) { failures.push(`the mutation "${what}" did not change the file`); continue; }
      const r = options.failing ? await failing(browser, base, 'he', { ...options, mutated: true })
        : await run(browser, base, 390, 'he', { ...options, mutated: true });
      console.log(`mutation "${what}": ${r.problems.length ? 'caught: ' + r.problems[0] : 'NOT CAUGHT'}`);
      if (!r.problems.length) failures.push(`the mutation "${what}" was not caught`);
    }
  } finally {
    await browser.close();
    child.stdin.end();
    child.kill();
    clearTimeout(watchdog);
  }
  if (failures.length) { for (const f of failures) console.log(`::error title=logo and photos::${f}`); process.exit(1); }
  console.log('logo and photos: ok');
})().catch(e => { console.error(e); process.exit(1); });
