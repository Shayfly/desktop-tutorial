/* The platform shell at ChatGPT's level (the owner, 2026-11-26), against a disposable development server with in-memory
 * accounts -- the same server CI starts for tests/workspace_sidebar_local.cjs (v24-ci browser-tests, port 18749).
 *
 * Each scenario runs twice: on the code as it is, where it must pass, and with one exact line of app.js or app.css put
 * back to a broken form (FAULTS below), where it must FAIL. A scenario that also passes with its fault proves nothing,
 * and fails this run; a fault whose line is not in the code exactly once fails it too.
 *
 *   S1  the menu ends with the customer's avatar and name, in view; it opens the settings
 *   S2  a project pinned from its options stands above the newest, once, and stays pinned after a reload
 *   S3  General: the language switches the page and stays chosen; the look (dark) and the largest text size are applied
 *       and kept after a reload
 *   S4  the empty first screen greets by first name with the time of day; without a name there is no stand-in name
 *   S5  "+" opens Camera, Photos and Files; Camera asks the phone's camera for a picture; a picture lands in the tray;
 *       Escape closes the menu and gives the focus back to "+"
 *   S6  dictation: the browser's own speech recognition, in the menu's language or the one chosen under Voice, writes
 *       into the box; a browser without it says so in words
 *   S7  sign-out asks first: one tap sends nothing, staying is the focused choice, "yes" signs out once
 *   S8  the data download is one file with the account's own projects; another account's project is not in it
 *   S9  the security, files and deletion screens say "not available here yet" where the server has no durable
 *       store, check what is typed before sending, and never delete anything
 *   S10 WCAG 2.2 AA (axe-core) on the open menu, "+", and every settings screen, in Hebrew, English and Arabic, light and
 *       dark; nothing scrolls sideways at 320px with the largest text
 *   S12 dictation writes at the end of the box as it is now (a hand edit stays) and stops when the message is sent
 *   S13 a deletion request shows its date (90 days on) at the top of the settings on every visit, and can be cancelled
 *   S14 "Files you uploaded" says so when a project's files could not be read, never "no files"
 *   S11 the shell's budget on a throttled phone (4x slower processor, 1.6 Mbit/s, 150 ms): first paint, sign-in to the
 *       first screen, no layout shift after load, and how long the menu, the settings and "+" take to open; the numbers
 *       are printed on every run (BUDGET below)
 *
 * Needs: playwright, axe-core (AXE_PATH), the development server (see workspace_sidebar_local.cjs).
 */
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('fs');

const baseURL = 'http://127.0.0.1:18749';
const AXE = fs.readFileSync(process.env.AXE_PATH || require.resolve('axe-core/axe.min.js'), 'utf8');   // evaluated, not injected: the page's policy forbids inline scripts
const browserOptions = process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH, args: ['--no-sandbox', '--disable-gpu'] } : {};
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAQAAAAECAIAAAAmkwkpAAAAEklEQVR4nGP4z8AARAwMDAwMAEJeA/0Hhb8iAAAAAElFTkSuQmCC', 'base64');

// the broken form of one line per scenario: [file, the line as it is, the line broken]
const FAULTS = {
  S1: ['app.js', "  $('sbAccount').addEventListener('click', () => openSettings('main'));\n", ''],
  S2: ['app.js', '  if (on) ids.unshift(id);\n', ''],
  S3: ['app.js', '  else document.documentElement.dataset.theme = currentTheme;\n', ''],
  S4: ['app.js', "  return (serverFirstName() || String(device.get(accountKey('name'), '') || '').trim()).split(/\\s+/)[0] || '';",
       "  return '';"],
  S5: ['app.js', "  $('cameraBtn').addEventListener('click', () => { setPlusMenu(false); $('cameraInput').click(); });\n", ''],
  S6: ['app.js', '  rec.lang = dictationLang(); rec.interimResults = true; rec.continuous = true;',
       '  rec.interimResults = true; rec.continuous = true;'],
  S7: ['app.js', "  $('logoutBtn2').addEventListener('click', () => showSettingsView('logout'));", "  $('logoutBtn2').addEventListener('click', logout);"],
  S8: ['app.js', "  $('exportBtn').addEventListener('click', downloadMyData);\n", ''],
  S9: ['app.js', "  if (next !== again) { settingsMsg('pwMsg', t('pwMismatch')); return; }\n", ''],
  S10: ['app.css', '', '\n.settingsSheet .setMuted, .settingsSheet .setGroupTitle { color: #a8a39a }'],
  S12: ['app.js', "  if (e) e.preventDefault();\n  stopDictation();\n", "  if (e) e.preventDefault();\n"],
  S13: ['app.js', "  closeSidebarMobile();\n  loadPendingDeletion();\n", "  closeSidebarMobile();\n"],
  S14: ['app.js', "      failed = e;\n", ''],
  S11: ['app.js', "  syncSidebar();$('sbCollapse').focus();\n", "  syncSidebar();for(const until=performance.now()+900;performance.now()<until;);$('sbCollapse').focus();\n"],
};
// the shell's budget on the throttled phone profile of S11, in milliseconds (CLS is unitless)
const BUDGET = { firstPaint: 3000, signInToFirstScreen: 4000, layoutShift: 0.1, openMenu: 400, openSettings: 400, openPlus: 300 };

async function open(browser, fault, { lang = 'he', width = 390, height = 844, scheme = 'light', initScript } = {}) {
  const page = await browser.newPage({ baseURL, viewport: { width, height }, colorScheme: scheme, acceptDownloads: true });
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  // the language is set once per tab: a reload keeps what the customer chose (S3 checks that it is kept)
  await page.addInitScript(l => { try { if (!sessionStorage.getItem('shell_lang_set')) { localStorage.setItem('148ai_lang', l); sessionStorage.setItem('shell_lang_set', '1'); } } catch (e) { /* private mode */ } }, lang);
  if (initScript) await page.addInitScript(initScript);
  if (fault) {
    const [file, from, to] = FAULTS[fault];
    await page.route(`**/assets/${file}*`, async route => {
      const response = await route.fetch();
      const body = await response.text();
      if (from) assert.equal(body.split(from).length, 2, `${fault}: mutation anchor missing (its line is not in ${file} exactly once)`);
      await route.fulfill({ response, body: from ? body.replace(from, to) : body + to });
    });
  }
  await page.goto('/');
  await page.locator('#email').fill(`shell-${Date.now()}-${Math.random().toString(36).slice(2, 8)}@example.test`);
  await page.locator('#password').fill('local-shell-test-only');
  await page.locator('#registerBtn').click();
  await page.locator('#workspaceView').waitFor();
  return { page, errors };
}
async function projects(page, titles) {
  await page.evaluate(async list => {
    for (const title of list) {
      const r = await fetch('/api/v28/projects', { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ title }) });
      if (!r.ok) throw new Error(`create project: ${r.status}`);
    }
    await loadProjects();
  }, titles);
}
const menu = async page => { if (await page.locator('#mobileMenuBtn').isVisible()) { await page.locator('#mobileMenuBtn').click(); await page.waitForTimeout(250); } };
const settings = async (page, view) => {
  await menu(page);
  await page.locator('#sbAccount').click();
  await page.locator('#settingsDialog').waitFor();
  if (view) await page.locator(`#settingsDialog [data-view="main"] [data-open="${view}"]`).click();
  await page.waitForTimeout(150);
};
const rect = (page, sel) => page.evaluate(s => { const r = document.querySelector(s).getBoundingClientRect(); return { top: r.top, bottom: r.bottom, h: r.height, w: r.width }; }, sel);

const SCENARIOS = {
  async S1(browser, fault) {
    const { page, errors } = await open(browser, fault);
    try {
      await projects(page, ['פרויקט א', 'פרויקט ב', 'פרויקט ג', 'פרויקט ד', 'פרויקט ה', 'פרויקט ו', 'פרויקט ז']);
      await menu(page);
      const [panel, account, search, firstRow] = await Promise.all(['#sidebar', '#sbAccount', '#sbSearch', '#sbProjects li'].map(s => rect(page, s)));
      assert.ok(search.bottom <= firstRow.top, 'the search field stands above the projects');
      assert.ok(account.bottom <= panel.bottom && panel.bottom - account.bottom <= 24 && account.bottom <= 844, `the account row is at the bottom, in view (${JSON.stringify({ account, panel })})`);
      assert.ok(account.h >= 44, 'the account row is at least 44px high');
      assert.match(await page.locator('#sbAccount').innerText(), /@example\.test/, 'without a name the account row shows the e-mail');
      await page.locator('#sbAccount').click();
      await page.waitForTimeout(200);
      assert.equal(await page.locator('#settingsDialog').evaluate(d => d.open), true, 'the account row opens the settings');
      assert.equal(await page.locator('#settingsTitle').textContent(), 'הגדרות');
      await page.keyboard.press('Escape');
      assert.equal(await page.locator('#settingsDialog').evaluate(d => d.open), false, 'Escape closes the settings');
      assert.equal(await page.evaluate(() => document.activeElement.id), 'mobileMenuBtn', 'and the focus returns to the menu button');
      assert.equal(await page.locator('a.skip').getAttribute('href'), '#main', 'a skip link leads to the content');
      assert.deepEqual(errors, []);
    } finally { await page.close(); }
  },
  async S2(browser, fault) {
    const { page } = await open(browser, fault);
    try {
      await projects(page, ['אחד', 'שתיים', 'שלוש', 'ארבע', 'חמש', 'שש', 'שבע']);
      const oldest = await page.evaluate(() => { const p = S.projects.find(x => x.title === 'אחד'); selectProject(p.id); return p.id; });
      await page.waitForTimeout(300);
      await page.locator('#projectMenuBtn').click();
      await page.locator('#pinBtn').click();
      assert.equal(await page.locator('#pinBtn').getAttribute('aria-pressed'), 'true', 'the pin button says it is pinned');
      await page.keyboard.press('Escape');
      await menu(page);
      const lists = async () => page.evaluate(() => ({ pinned: [...document.querySelectorAll('#sbPinned button[data-project]')].map(b => b.dataset.project),
        recent: [...document.querySelectorAll('#sbProjects button[data-project]')].map(b => b.dataset.project),
        shown: !document.getElementById('sbPinnedNav').hidden }));
      const now = await lists();
      assert.deepEqual(now.pinned, [oldest], 'the pinned project stands in "Pinned"');
      assert.ok(now.shown, 'the "Pinned" heading is shown');
      assert.ok(!now.recent.includes(oldest), 'and is not listed twice');
      await page.reload();
      await page.locator('#workspaceView').waitFor();
      await page.waitForTimeout(400);
      await menu(page);
      assert.deepEqual((await lists()).pinned, [oldest], 'it stays pinned after a reload');
    } finally { await page.close(); }
  },
  async S3(browser, fault) {
    const { page } = await open(browser, fault);
    try {
      await settings(page, 'general');
      const names = await page.locator('#langBtn2 button').allTextContents();
      assert.deepEqual(names, ['עברית', 'English', 'العربية'], 'three languages, each in its own letters');
      assert.equal(await page.locator('#langBtn2 [aria-pressed="true"]').count(), 1);
      await page.locator('#themeChoices [data-theme="dark"]').click();
      await page.locator('#sbTextSizes [data-size="xlarge"]').click();
      const look = await page.evaluate(() => ({ theme: document.documentElement.dataset.theme || null, root: getComputedStyle(document.documentElement).fontSize,
        sheet: getComputedStyle(document.getElementById('settingsDialog')).backgroundColor, title: document.getElementById('sbTextTitle').textContent }));
      assert.equal(look.theme, 'dark', 'the dark look is set');
      assert.equal(look.sheet, 'rgb(24, 23, 21)', 'and the settings sheet turns dark');
      assert.equal(look.root, '20px', 'the largest text is applied');
      assert.equal(look.title, 'גודל טקסט: גדול מאוד');
      await page.locator('#langBtn2 [data-lang="en"]').click();
      await page.waitForTimeout(200);
      const english = await page.evaluate(() => ({ lang: document.documentElement.lang, dir: document.documentElement.dir, title: document.getElementById('settingsTitle').textContent,
        open: document.getElementById('settingsDialog').open, pressed: [...document.querySelectorAll('#langBtn2 [aria-pressed="true"]')].map(b => b.dataset.lang) }));
      assert.deepEqual(english, { lang: 'en', dir: 'ltr', title: 'General', open: true, pressed: ['en'] }, 'English, left to right, the sheet stays open');
      await page.reload();
      await page.locator('#workspaceView').waitFor();
      const kept = await page.evaluate(() => [document.documentElement.dataset.theme || null, document.documentElement.dataset.text, document.documentElement.lang]);
      assert.deepEqual(kept, ['dark', 'xlarge', 'en'], 'the look, the size and the language are kept after a reload');
    } finally { await page.close(); }
  },
  async S4(browser, fault) {
    const { page } = await open(browser, fault);
    try {
      const plain = await page.locator('.welcomeChat h2').textContent();
      const email = await page.evaluate(() => S.me.email);
      const g = await page.evaluate(() => t('greet'));
      const opening = [g.morning, g.noon, g.evening, g.hello];
      assert.ok(opening.some(o => plain.startsWith(o)) && g.asks.some(a => plain.endsWith(a)), `a greeting with the time of day and a question (${plain})`);
      assert.doesNotMatch(plain, /undefined|null|\{|@|name|שם/, 'no stand-in name and not the e-mail');
      assert.ok(!plain.includes(email.split('@')[0]), 'the e-mail is never used as a name');
      await settings(page, 'account');
      await page.locator('#setName').fill('שירה כהן');
      await page.locator('#setNameSave').click();
      await page.locator('#settingsClose').click();
      const named = await page.locator('.welcomeChat h2').textContent();
      assert.match(named, /^(בוקר טוב|צהריים טובים|ערב טוב|שלום) שירה, /, `the first name, after the greeting (${named})`);
      assert.match(await page.locator('#sbName').textContent(), /שירה/, 'the menu shows the name');
      assert.equal(await page.locator('#sbAvatar').textContent(), 'ש', 'the avatar shows its first letter');
    } finally { await page.close(); }
  },
  async S5(browser, fault) {
    const { page } = await open(browser, fault);
    try {
      await page.locator('#plusBtn').click();
      assert.equal(await page.locator('#plusBtn').getAttribute('aria-expanded'), 'true');
      const items = await page.evaluate(() => [...document.querySelectorAll('#plusMenu button')].map(b => ({ text: b.innerText.split('\n')[0].trim(), h: b.getBoundingClientRect().height })));
      assert.deepEqual(items.map(i => i.text), ['מצלמה', 'תמונות', 'קבצים'], 'Camera, Photos, Files');
      assert.ok(items.every(i => i.h >= 44), 'each at least 44px high');
      const camera = page.waitForEvent('filechooser', { timeout: 3000 });
      await page.locator('#cameraBtn').click();
      const chooser = await camera;
      const input = await chooser.element().evaluate(el => ({ id: el.id, capture: el.getAttribute('capture'), accept: el.accept }));
      assert.deepEqual(input, { id: 'cameraInput', capture: 'environment', accept: 'image/*' }, "Camera asks for the phone's camera");
      await chooser.setFiles({ name: 'photo.png', mimeType: 'image/png', buffer: PNG });
      await page.locator('#attachTray figure').first().waitFor({ timeout: 3000 });
      assert.equal(await page.locator('#plusMenu').isHidden(), true, 'choosing closes the menu');
      const files = page.waitForEvent('filechooser', { timeout: 3000 });
      await page.locator('#plusBtn').click();
      await page.locator('#filesBtn').click();
      assert.equal(await (await files).element().evaluate(el => el.id), 'filesInput', 'Files opens the file picker');
      await page.locator('#plusBtn').click();
      await page.keyboard.press('Escape');
      assert.equal(await page.locator('#plusMenu').isHidden(), true, 'Escape closes the menu');
      assert.equal(await page.evaluate(() => document.activeElement.id), 'plusBtn', 'and gives the focus back to "+"');
    } finally { await page.close(); }
  },
  async S6(browser, fault) {
    // the browser's own recognizer, replaced by one that records what it was asked for and says two words
    const fake = () => {
      window.__dictation = [];
      window.webkitSpeechRecognition = class {
        start() { window.__dictation.push(this.lang); setTimeout(() => {
          const result = Object.assign([{ transcript: 'שלום עולם' }], { isFinal: true });
          this.onresult && this.onresult({ resultIndex: 0, results: [result] });
        }, 50); }
        stop() { setTimeout(() => this.onend && this.onend(), 10); }
      };
      delete window.SpeechRecognition;
    };
    const { page } = await open(browser, fault, { initScript: fake });
    try {
      await page.locator('#chatInput').fill('אני רוצה');
      await page.locator('#micBtn').click();
      assert.equal(await page.locator('#micBtn').getAttribute('aria-pressed'), 'true', 'the microphone says it listens');
      assert.match(await page.locator('#micStatus').textContent(), /מקשיב/);
      await page.waitForTimeout(200);
      assert.equal(await page.locator('#chatInput').inputValue(), 'אני רוצה שלום עולם', 'the words are written after what was typed');
      await page.locator('#micBtn').click();
      await page.waitForTimeout(100);
      assert.equal(await page.locator('#micBtn').getAttribute('aria-pressed'), 'false');
      await settings(page, 'voice');
      await page.locator('#voiceChoices [data-voice="ar"]').click();
      await page.locator('#settingsClose').click();
      await page.locator('#micBtn').click();
      await page.waitForTimeout(150);
      assert.deepEqual(await page.evaluate(() => window.__dictation), ['he-IL', 'ar'], 'the menu language first, then the one chosen under Voice');
      // no recognizer at all: the button and the page say so in words
      await page.evaluate(() => { delete window.webkitSpeechRecognition; delete window.SpeechRecognition; renderMic(); });
      await page.locator('#micBtn').click();
      assert.match(await page.locator('#composerMsg').textContent(), /לא נתמכת בדפדפן הזה/);
      assert.match(await page.locator('#micBtn').getAttribute('aria-label'), /לא נתמכת/);
    } finally { await page.close(); }
  },
  async S7(browser, fault) {
    const posts = [];
    const { page } = await open(browser, fault);
    page.on('request', r => { if (r.method() === 'POST' && r.url().endsWith('/api/v28/auth/logout')) posts.push(r.url()); });
    try {
      await settings(page);
      await page.locator('#logoutBtn2').click();
      await page.waitForTimeout(250);
      assert.equal(posts.length, 0, 'one tap on "sign out" sends nothing');
      const asked = await page.evaluate(() => ({ title: document.getElementById('settingsTitle').textContent, focus: document.activeElement.id,
        email: document.getElementById('logoutEmail').textContent }));
      assert.equal(asked.title, 'יציאה מהחשבון');
      assert.equal(asked.focus, 'logoutStayBtn', 'staying is the focused choice');
      assert.match(asked.email, /@example\.test$/);
      await page.locator('#logoutStayBtn').click();
      assert.equal(await page.locator('#settingsTitle').textContent(), 'הגדרות', 'staying goes back to the settings');
      assert.equal(posts.length, 0);
      await page.locator('#logoutBtn2').click();
      await page.locator('#logoutGoBtn').click();
      await page.locator('#welcomeView').waitFor({ timeout: 4000 });
      assert.equal(posts.length, 1, '"yes, sign out" signs out once');
    } finally { await page.close(); }
  },
  async S8(browser, fault) {
    const other = await open(browser, null);
    await projects(other.page, ['מוסך של מישהו אחר']);
    await other.page.close();
    const { page } = await open(browser, fault);
    try {
      await projects(page, ['המאפייה שלי']);
      await settings(page, 'data');
      const download = page.waitForEvent('download', { timeout: 4000 });
      await page.locator('#exportBtn').click();
      const file = await download;
      const data = JSON.parse(fs.readFileSync(await file.path(), 'utf8'));
      assert.equal(file.suggestedFilename(), '148ai-my-data.json');
      assert.deepEqual(data.projects.map(p => p.title), ['המאפייה שלי'], "the account's own project, and only it");
      assert.ok(!JSON.stringify(data).includes('מוסך של מישהו אחר'), "another account's project is not in the file");
      assert.match(await page.locator('#exportMsg').textContent(), /ירד/);
    } finally { await page.close(); }
  },
  async S9(browser, fault) {
    const { page } = await open(browser, fault);
    try {
      await settings(page, 'security');
      await page.locator('#pwCurrent').fill('local-shell-test-only');
      await page.locator('#pwNew').fill('a-new-password-1');
      await page.locator('#pwConfirm').fill('a-different-one-2');
      await page.locator('#pwSave').click();
      await page.waitForTimeout(200);
      assert.match(await page.locator('#pwMsg').textContent(), /לא זהות/, 'two different new passwords are caught before anything is sent');
      await page.locator('#pwConfirm').fill('a-new-password-1');
      await page.locator('#pwSave').click();
      await page.waitForTimeout(300);
      assert.match(await page.locator('#pwMsg').textContent(), /עוד לא זמינה כאן/, 'without the durable store the screen says so');
      await page.locator('#settingsBack').click();
      await page.locator('#settingsDialog [data-open="data"]').click();
      await page.locator('#deleteStart').click();
      await page.locator('#deleteConfirm').fill('someone-else@example.test');
      await page.locator('#deleteSubmit').click();
      assert.match(await page.locator('#deleteMsg').textContent(), /לא תואם/, 'a deletion request needs the account e-mail');
      await page.locator('#deleteConfirm').fill(await page.evaluate(() => S.me.email));
      await page.locator('#deleteSubmit').click();
      await page.waitForTimeout(300);
      assert.match(await page.locator('#deleteMsg').textContent(), /עוד לא זמינה כאן/);
      assert.equal(await page.evaluate(async () => (await fetch('/api/v28/me', { credentials: 'same-origin' })).status), 200, 'the account still works');
    } finally { await page.close(); }
  },
  async S10(browser, fault) {
    const failures = [];
    const runs = fault ? [['he', 'light', 390]] : [['he', 'light', 390], ['en', 'dark', 390], ['ar', 'light', 1440], ['he', 'dark', 1440]];
    for (const [lang, scheme, width] of runs) {
      const { page } = await open(browser, fault, { lang, scheme, width, height: width > 900 ? 900 : 844 });
      try {
        await projects(page, ['Noa Studio', 'סטודיו נועה']);
        const check = async where => {
          await page.evaluate(AXE);
          const found = await page.evaluate(async () => (await axe.run(document, { runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'] } }))
            .violations.map(v => `${v.id} ${v.nodes.slice(0, 3).map(n => n.target.join(' ')).join(', ')}`));
          if (found.length) failures.push(`${lang} ${scheme} ${width}px ${where}: ${found.join('; ')}`);
        };
        await menu(page);
        await check('menu');
        if (width <= 900) { await page.keyboard.press('Escape'); await page.waitForTimeout(150); }
        await page.locator('#plusBtn').click();
        await check('plus');
        await page.keyboard.press('Escape');
        await settings(page);
        await check('settings');
        for (const view of ['account', 'general', 'usage', 'notifications', 'voice', 'security', 'storage', 'data']) {
          await page.locator(`#settingsDialog [data-view="main"] [data-open="${view}"]`).click();
          await page.waitForTimeout(250);
          await check(`settings ${view}`);
          await page.locator('#settingsBack').click();
        }
      } finally { await page.close(); }
    }
    if (!fault) {
      const { page } = await open(browser, null, { width: 320 });
      try {
        await settings(page, 'general');
        await page.locator('#sbTextSizes [data-size="xlarge"]').click();
        for (const view of ['general', 'usage', 'security', 'data']) {
          await page.locator('#settingsBack').click();
          await page.locator(`#settingsDialog [data-view="main"] [data-open="${view}"]`).click();
          await page.waitForTimeout(150);
          const over = await page.evaluate(() => Math.max(document.documentElement.scrollWidth - innerWidth,
            document.getElementById('settingsBody').scrollWidth - document.getElementById('settingsBody').clientWidth));
          if (over > 1) failures.push(`320px, largest text, settings ${view}: ${over}px sideways`);
        }
      } finally { await page.close(); }
    }
    assert.deepEqual(failures, [], 'WCAG 2.2 AA and no sideways scroll');
  },
  async S12(browser, fault) {
    // the reviewer's probe (rs_scripts/dictation_probe.cjs) as a test: results accumulate as the browser sends them
    const fake = () => {
      window.SpeechRecognition = class { constructor() { window.__rec = this; } start() {} stop() { this.onend && this.onend(); } };
      window.__say = (text, final) => {
        const r = window.__rec; const alt = [{ transcript: text }]; alt.isFinal = final;
        r.__results = r.__results || []; if (final) r.__results.push(alt);
        const results = final ? r.__results : [...r.__results, alt];
        r.onresult && r.onresult({ resultIndex: final ? r.__results.length - 1 : r.__results.length, results });
      };
    };
    const { page } = await open(browser, fault, { initScript: fake });
    try {
      await page.locator('#micBtn').click();
      await page.evaluate(() => window.__say('build me a bakery site', true));
      assert.equal(await page.inputValue('#chatInput'), 'build me a bakery site');
      await page.locator('#chatInput').fill('build me a bakery site with a menu');      // a hand edit while listening
      await page.evaluate(() => window.__say(' and prices', false));
      assert.equal(await page.inputValue('#chatInput'), 'build me a bakery site with a menu and prices', 'a guess is shown at the end');
      await page.evaluate(() => window.__say(' and prices', true));
      assert.equal(await page.inputValue('#chatInput'), 'build me a bakery site with a menu and prices', 'the hand edit stays');
      await page.locator('#chatSend').click();
      await page.waitForTimeout(800);
      assert.equal(await page.getAttribute('#micBtn', 'aria-pressed'), 'false', 'sending stops dictation');
      // the development server cannot start a project (no durable store), so this send fails and gives the words back
      // to the box, as it must; what matters here is that a phrase heard after the send is never added
      const atSend = await page.inputValue('#chatInput');
      await page.evaluate(() => window.__say(' thanks', true));
      const after = await page.inputValue('#chatInput');
      assert.ok(!after.includes('thanks'), `nothing heard after the send is written (${after})`);
      assert.equal(after, atSend, 'the box is left as the send left it');
    } finally { await page.close(); }
  },
  async S13(browser, fault) {
    // the owner, 2026-11-26: deleted 90 days after the request, the date said on every visit, a cancel. The development
    // server has no durable identity store, so its two answers are given here; the routes are tested in Python.
    const { page } = await open(browser, fault);
    let pending = { request_id: 'ipr_x', status: 'REQUESTED', requested_at: '2026-11-26T10:00:00+00:00', scheduled_for: '2027-02-24T10:00:00+00:00', deleted: false };
    await page.route('**/api/v28/me/deletion-request', r => r.fulfill({ contentType: 'application/json', body: JSON.stringify({ pending }) }));
    await page.route('**/api/v28/me/deletion-request/cancel', r => { pending = null; return r.fulfill({ contentType: 'application/json', body: '{"cancelled":true}' }); });
    try {
      await settings(page);
      await page.waitForTimeout(300);
      const notice = await page.locator('#deletionPendingMain').innerText();
      assert.match(notice, /החשבון יימחק ב-24 בפברואר 2027/, `the date, on the settings' first screen (${notice})`);
      assert.match(notice, /אפשר לבטל/);
      await page.locator('#deletionPendingMain button').click();
      await page.waitForTimeout(300);
      assert.equal(await page.locator('#deletionPendingMain').isHidden(), true, 'cancelled: the notice goes');
      await page.locator('#settingsDialog [data-view="main"] [data-open="data"]').click();
      assert.equal(await page.locator('#deleteStart').isVisible(), true, 'and a new request can be made');
    } finally { await page.close(); }
  },
  async S14(browser, fault) {
    // "Files you uploaded" never says "no files" when a project's files could not be read
    const { page } = await open(browser, fault);
    await page.route('**/api/v28/projects/*/attachments', async r => {
      const id = decodeURIComponent(new URL(r.request().url()).pathname.split('/')[4]);
      const title = await page.evaluate(pid => (S.projects.find(p => p.id === pid) || {}).title, id).catch(() => '');
      return title === 'נכשל' ? r.fulfill({ status: 500, contentType: 'application/json', body: '{}' })
        : r.fulfill({ contentType: 'application/json', body: JSON.stringify({ attachments: [] }) });
    });
    try {
      await projects(page, ['נכשל', 'תקין']);
      await settings(page, 'storage');
      await page.waitForTimeout(400);
      const msg = await page.locator('#filesMsg').innerText();
      assert.match(msg, /חלק מהקבצים לא נטענו/, `a failed read is said (${msg})`);
      assert.doesNotMatch(msg, /עוד לא העליתם/, 'never "no files"');
      assert.equal(await page.locator('#filesMsg button').count(), 1, 'with a way to try again');
    } finally { await page.close(); }
  },
  async S11(browser, fault) {
    const context = await browser.newContext({ baseURL, viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
    const page = await context.newPage();
    try {
      await page.addInitScript(() => {
        try { localStorage.setItem('148ai_lang', 'he'); } catch (e) { /* private mode */ }
        window.__cls = 0;
        new PerformanceObserver(list => { for (const e of list.getEntries()) if (!e.hadRecentInput) window.__cls += e.value; })
          .observe({ type: 'layout-shift', buffered: true });
      });
      if (fault) {
        const [file, from, to] = FAULTS[fault];
        await page.route(`**/assets/${file}*`, async route => {
          const response = await route.fetch();
          const body = await response.text();
          assert.equal(body.split(from).length, 2, `${fault}: mutation anchor missing`);
          await route.fulfill({ response, body: body.replace(from, to) });
        });
      }
      const cdp = await context.newCDPSession(page);
      await cdp.send('Network.enable');
      await cdp.send('Network.emulateNetworkConditions', { offline: false, latency: 150, downloadThroughput: 1.6 * 1024 * 1024 / 8, uploadThroughput: 750 * 1024 / 8 });
      await cdp.send('Emulation.setCPUThrottlingRate', { rate: 4 });
      await page.goto('/');
      await page.locator('#email').waitFor();
      const firstPaint = await page.evaluate(() => (performance.getEntriesByName('first-contentful-paint')[0] || {}).startTime || Infinity);
      await page.locator('#email').fill(`budget-${Date.now()}@example.test`);
      await page.locator('#password').fill('local-shell-test-only');
      const signedIn = Date.now();
      await page.locator('#registerBtn').click();
      await page.locator('.welcomeChat h2.greeting').waitFor();
      const signInToFirstScreen = Date.now() - signedIn;
      await page.waitForTimeout(1500);                       // the project list and the balance settle
      const layoutShift = await page.evaluate(() => window.__cls);
      // from the tap to the first frame that shows the result, measured inside the page
      const open = (selector, shown) => page.evaluate(async ([sel, done]) => {
        const start = performance.now();
        document.querySelector(sel).click();
        await new Promise(resolve => { const tick = () => (document.querySelector(done) ? requestAnimationFrame(() => resolve()) : requestAnimationFrame(tick)); tick(); });
        return performance.now() - start;
      }, [selector, shown]);
      const openMenu = await open('#mobileMenuBtn', '#workspaceView.sb-open');
      const openSettings = await open('#sbAccount', '#settingsDialog[open]');
      await page.keyboard.press('Escape');
      const openPlus = await open('#plusBtn', '#plusMenu:not([hidden])');
      const measured = { firstPaint, signInToFirstScreen, layoutShift, openMenu, openSettings, openPlus };
      console.log(`::notice title=shell budget::${fault ? 'with its fault: ' : ''}${Object.entries(measured).map(([k, v]) => `${k} ${k === 'layoutShift' ? v.toFixed(3) : Math.round(v) + 'ms'} (budget ${BUDGET[k]})`).join(', ')}`);
      const over = Object.entries(measured).filter(([k, v]) => !(v <= BUDGET[k])).map(([k, v]) => `${k} ${k === 'layoutShift' ? v.toFixed(3) : Math.round(v)}`);
      assert.deepEqual(over, [], 'every number within the shell budget on a throttled phone');
    } finally { await context.close(); }
  },
};

(async () => {
  const browser = await chromium.launch({ headless: true, ...browserOptions });
  const failures = [];
  const only = (process.env.SHELL_ONLY || '').split(',').filter(Boolean);
  try {
    for (const [id, run] of Object.entries(SCENARIOS)) {
      if (only.length && !only.includes(id)) continue;
      try { await run(browser, null); console.log(`PASS ${id}`); }
      catch (e) { failures.push(`${id} fails on the current code: ${e.message.split('\n').slice(0, 6).join(' ')}`); }
      try { await run(browser, id); failures.push(`${id} also passes with its fault: it proves nothing`); }
      catch (e) {
        if (/mutation anchor missing/.test(e.message)) failures.push(`${id}: ${e.message}`);
        else console.log(`::notice title=platform shell::${id} fails with its fault, as it must (${e.message.split('\n')[0].slice(0, 140)})`);
      }
    }
  } finally { await browser.close(); }
  if (failures.length) { for (const f of failures) console.log(`::error title=platform shell::${f}`); process.exit(1); }
  console.log(`::notice title=platform shell::${Object.keys(SCENARIOS).length} scenarios hold, and each fails with its fault`);
})().catch(e => { console.error(e); process.exit(1); });
