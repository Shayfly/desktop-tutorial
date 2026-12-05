/* The name of each customer, in real Chromium against the real development server (migration 054; the owner 2026-11-29).
 *
 * Run against a disposable development server with in-memory accounts, as tests/workspace_sidebar_local.cjs is: uvicorn on
 * omni_prod.investor_app with OMNI_CREATOR_PERSISTENCE=memory on port 18749 (CI: v24-ci browser-tests, the sidebar step).
 * Nothing is mocked: the sign-up form, POST /api/v28/auth/register, GET /api/v28/me and PUT /api/v28/me/profile are the real ones.
 *
 * It proves, on the real page:
 *   1. the sign-up asks for a first name: without one no request is sent and the reason is said;
 *   2. with one, the request carries it and /api/v28/me gives it back: S.me.display_name is the field the welcome reads;
 *   3. an account with no name is asked ONCE (a small prompt that does not block the workspace), the answer is stored and
 *      survives a reload; "later" is remembered and the prompt does not come back, while the settings form can still set it;
 *   4. the settings form changes name, language and business, and a reload shows them from the server;
 *   5. a name that looks like markup is put in as text and runs nothing;
 *   6. when /api/v28/me says profile_ready false (code ahead of migration 054) the prompt does not ask (an in-page state
 *      check, as the open-project check is; the server side of it is tests/test_creator_profiles_pg.py).
 *
 * After a plain pass the test runs itself once per mutation (PROFILE_MUTATION=<name>); each must FAIL with an assertion.
 */
const { chromium } = require('playwright');
const assert = require('node:assert/strict');

const baseURL = process.env.PROFILE_BASE_URL || 'http://127.0.0.1:18749';
const scriptMutations = {
  // the name typed at sign-up is not sent
  name_not_sent: ["body: { email, password, display_name: displayName } });\n    else", 'body: { email, password } });\n    else'],
  // an account is made without a name
  name_not_required: ["if (kind === 'register' && !displayName) return;", ''],
  // the prompt for an account without a name never shows
  prompt_never_shown: ["$('profilePrompt').hidden = !S.me || S.me.profile_ready !== true || Boolean(S.me.display_name) || Boolean(S.projectId) || profileAsked();", "$('profilePrompt').hidden = true;"],
  // before migration 054 (profile_ready false) the name is unknown, yet the prompt asks for it and its answer would get 503
  ready_ignored: ["S.me.profile_ready !== true || ", ''],
  // opening a project no longer re-checks the prompt, so it stays over the conversation of an open project
  prompt_over_project: ["  syncProfilePrompt();                                  // the name prompt shows only outside a project\n", ''],
  // "later" is forgotten, so the prompt comes back on every visit
  later_forgotten: ["try { localStorage.setItem(PROFILE_ASKED(S.me.id), '1'); } catch { /* asked again next time: harmless */ }", ''],
  // the client counts UTF-16 units, so 80 emoji (160 units) are refused although the server accepts 80 characters
  name_counted_in_units: ["if (name && [...name].length <= 80 &&", 'if (name && name.length <= 80 &&'],
  // the settings form and the prompt count UTF-16 units for the name (saveProfile), so 80 emoji are refused
  save_name_units: ["if (!name || [...name].length > 80 ||", 'if (!name || name.length > 80 ||'],
  // ... and for the business name
  save_business_units: ["if (business !== null && [...business].length > 120)", 'if (business !== null && business.length > 120)'],
  // a decomposed name (NFD) is not normalised, so 80 letters typed as base + accent count 160, where the server counts 80
  name_not_normalised: ["String(v || '').normalize('NFC').split(", "String(v || '').split("],
  // the sign-up accepts a name whose first word draws nothing ("ㅤ Shai"), so the greeting would show an empty word
  client_word_rule_gone: ["if (name && [...name].length <= 80 && everyWordDraws(name)) return name;", "if (name && [...name].length <= 80) return name;"],
  // the settings form accepts it too
  save_word_rule_gone: ["|| !everyWordDraws(name)) { msg", ") { msg"],
  // the name is put into the page as markup
  // Enter in sign-up sends a sign-in again
  enter_is_login: ["authSubmit($('nameRow').hidden ? 'login' : 'register')", "authSubmit('login')"],
  name_as_html: ["$('profileName').value = S.me.display_name || '';", "$('profileName').value = S.me.display_name || ''; document.body.insertAdjacentHTML('beforeend', `<i id=\"nameEcho\">${S.me.display_name || ''}</i>`);"],
};
// mutations of the page (index.html), applied to the document the same way
const htmlMutations = {
  // the inputs count UTF-16 units again: typing 80 emoji keeps 40, 80 decomposed letters keep 40
  maxlength_back: ['id="profileName" type="text" autocomplete="given-name"', 'id="profileName" type="text" autocomplete="given-name" maxlength="80"'],
  maxlength_back_first: ['id="firstName" type="text" autocomplete="given-name"', 'id="firstName" type="text" autocomplete="given-name" maxlength="80"'],
  maxlength_back_prompt: ['id="profilePromptName" type="text" autocomplete="given-name"', 'id="profilePromptName" type="text" autocomplete="given-name" maxlength="80"'],
  // sign-in shows the first-name field again (owner 2026-12-05: the name belongs to the sign-up step)
  name_on_signin: ['<label id="nameRow" hidden>', '<label id="nameRow">'],
  maxlength_back_business: ['id="profileBusiness" type="text" autocomplete="organization"', 'id="profileBusiness" type="text" autocomplete="organization" maxlength="120"'],
};
if (process.env.PROFILE_LIST_MUTATIONS) { console.log([...Object.keys(scriptMutations), ...Object.keys(htmlMutations)].join('\n')); process.exit(0); }
const browserOptions = process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH, args: ['--no-sandbox', '--disable-gpu'] } : {};
const PASSWORD = 'profile-test-only-pass';
const stamp = Date.now();
let n = 0;
const email = () => `profile-${stamp}-${++n}@example.test`;

async function newPage(browser, width = 1440) {
  const context = await browser.newContext({ baseURL, viewport: { width, height: 900 }, locale: 'he-IL' });
  const page = await context.newPage();
  page.errors = [];
  page.on('pageerror', e => page.errors.push(String(e)));
  const mutation = process.env.PROFILE_MUTATION;
  if (mutation && htmlMutations[mutation]) {
    const [from, to] = htmlMutations[mutation];
    await page.route('**/', async route => {
      if (route.request().resourceType() !== 'document') return route.continue();
      const response = await route.fetch();
      const html = await response.text();
      assert.ok(html.includes(from), 'mutation anchor missing');
      await route.fulfill({ response, body: html.replace(from, to) });
    });
  } else if (mutation) {
    assert.ok(scriptMutations[mutation], 'unknown mutation');
    const [from, to] = scriptMutations[mutation];
    await page.route('**/assets/app.js*', async route => {
      const response = await route.fetch();
      const script = await response.text();
      assert.ok(script.includes(from), 'mutation anchor missing');
      await route.fulfill({ response, body: script.replace(from, to) });
    });
  }
  return page;
}
const openSettings = async page => {
  if (!(await page.locator('#sidebar').isVisible())) await page.locator('#sbOpen, #mobileMenuBtn').first().click();
  if (!(await page.locator('#profileForm').isVisible())) await page.locator('#sbSettings summary').click();
};
const meFields = page => page.evaluate(() => ({ n: S.me.display_name, l: S.me.preferred_lang, b: S.me.business_name }));
// an account made through the API with no name: the state of every account that existed before migration 054
async function nameless(browser) {
  const page = await newPage(browser);
  const r = await page.context().request.post('/api/v28/auth/register', { data: { email: email(), password: PASSWORD } });
  assert.equal(r.status(), 200, 'the API still registers an account without a name (older clients)');
  await page.goto('/');
  await page.locator('#workspaceView').waitFor();
  return page;
}

// After a plain pass this test runs itself once per mutation (a child process each): every mutation must fail with an
// assertion. A mutation whose anchor is gone from the code, or that dies without an assertion (a crash, a dead server), is
// not a catch.
function runMutations() {
  const { spawnSync } = require('node:child_process');
  let missed = 0;
  for (const name of [...Object.keys(scriptMutations), ...Object.keys(htmlMutations)]) {
    const r = spawnSync(process.execPath, [__filename], { env: { ...process.env, PROFILE_MUTATION: name }, encoding: 'utf8', timeout: 120000 });
    const out = `${r.stdout || ''}${r.stderr || ''}`;
    if (r.status === 0) { console.error(`${name} was NOT caught`); missed = 1; }
    else if (/mutation anchor missing|unknown mutation/.test(out)) { console.error(`${name}: its anchor is gone from the code`); missed = 1; }
    else if (!/AssertionError/.test(out)) { console.error(`${name}: failed without an assertion, so it was not caught\n${out.slice(-600)}`); missed = 1; }
    else console.log(`CAUGHT ${name}: ${(out.match(/AssertionError[^\n]*\n?[^\n]*/) || [''])[0].slice(0, 160).replace(/\n/g, ' ')}`);
  }
  if (missed) process.exit(1);
}

(async () => {
  const browser = await chromium.launch(browserOptions);
  try {
    // 1 + 2: sign-up
    {
      const page = await newPage(browser);
      const registers = [];
      page.on('request', r => { if (r.url().endsWith('/api/v28/auth/register')) registers.push(r.postDataJSON()); });
      await page.goto('/');
      await page.locator('#email').fill(email());
      await page.locator('#password').fill(PASSWORD);
      assert.equal(await page.locator('#firstName').isVisible(), false, 'sign-in asks only for email and password (owner 2026-12-05)');
      await page.locator('#registerBtn').click();                       // choosing sign-up shows the name question
      assert.equal(await page.locator('#firstName').isVisible(), true, 'choosing sign-up shows the first-name field');
      assert.equal(registers.length, 0, 'showing the sign-up questions sends nothing');
      await page.locator('#registerBtn').click();
      await page.waitForTimeout(600);
      assert.equal(await page.locator('#workspaceView').isVisible(), false, 'no account is made without a first name');
      assert.equal(registers.length, 0, 'no sign-up request is sent without a first name');
      assert.match(await page.locator('#authMsg').innerText(), /שם פרטי/, 'the missing name is said, in words');
      assert.equal(await page.evaluate(() => document.activeElement.id), 'firstName', 'the name field is focused');
      // real typing into the sign-up field: no UTF-16 maxlength, so 80 emoji (160 units) are kept whole
      await page.locator('#firstName').click();
      await page.keyboard.insertText('\u{1F600}'.repeat(80));
      assert.equal([...(await page.locator('#firstName').inputValue())].length, 80, 'typing 80 emoji into the sign-up name keeps 80 characters');
      await page.locator('#firstName').fill('  נועה   לוי ');
      await page.locator('#registerBtn').click();
      await page.locator('#workspaceView').waitFor();
      assert.equal(registers.length, 1);
      assert.equal(registers[0].display_name, 'נועה לוי', 'the sign-up carries the name, spaces tidied');
      assert.deepEqual(await meFields(page), { n: 'נועה לוי', l: null, b: null }, 'S.me.display_name is what /api/v28/me answered');
      assert.equal(await page.locator('#profilePrompt').isVisible(), false, 'a named account is not asked again');
      await openSettings(page);
      assert.equal(await page.locator('#profileName').inputValue(), 'נועה לוי');
      assert.deepEqual(page.errors, []);
      await page.context().close();
      console.log('PASS sign-up asks for the name and /me returns it');
    }
    // 2b: "up to 80 characters" means characters (code points), as the server counts them, not UTF-16 units
    {
      const page = await newPage(browser);
      await page.goto('/');
      const answers = await page.evaluate(() => {
        const ask = value => { $('firstName').value = value; return registerName(); };
        return { eighty: ask('\u{1F600}'.repeat(80)), eightyOne: ask('\u{1F600}'.repeat(81)), invisibleFirst: ask('\u3164 Shai'), invisibleMiddle: ask('Shai \u3164 Levi') };
      });
      assert.equal(answers.eighty, '\u{1F600}'.repeat(80), '80 characters made of 160 UTF-16 units are accepted, as the server accepts them');
      assert.equal(answers.eightyOne, '', '81 characters are refused');
      assert.equal(answers.invisibleFirst, '', 'a first word that draws nothing is refused at sign-up (the greeting shows the first word alone)');
      assert.equal(answers.invisibleMiddle, '', 'a middle word that draws nothing is refused too');
      const nfd = await page.evaluate(() => { $('firstName').value = 'e\u0301'.repeat(80); return registerName(); });
      assert.equal(nfd, '\u00e9'.repeat(80), '80 letters typed decomposed (NFD) are 80 characters, as the server counts them after NFC');
      await page.context().close();
      console.log('PASS the 80-character limit counts characters, not UTF-16 units');
    }
    // 3: an account without a name is asked once
    {
      const page = await nameless(browser);
      assert.equal(await page.locator('#profilePrompt').isVisible(), true, 'an account with no name is asked for it');
      assert.equal(await page.locator('#workspaceView').isVisible(), true, 'the prompt does not block the workspace');
      assert.deepEqual(await meFields(page), { n: null, l: null, b: null }, 'no name is invented');
      assert.equal(await page.evaluate(() => { S.projectId = 'p_open'; syncProfilePrompt(); const hidden = $('profilePrompt').hidden; S.projectId = ''; syncProfilePrompt(); return hidden; }), true,
        'inside an open project the prompt takes no room from the conversation');
      assert.equal(await page.evaluate(() => { S.me.profile_ready = false; syncProfilePrompt(); const hidden = $('profilePrompt').hidden; S.me.profile_ready = true; syncProfilePrompt(); return hidden; }), true,
        'a server ahead of migration 054 (profile_ready false) is not asked for a name it cannot store');
      assert.equal(await page.locator('#profilePrompt').isVisible(), true);
      // the real path: open a project the way the menu does (selectProject), then go back to the welcome
      const overProject = await page.evaluate(async () => {
        const p = await api('/api/v28/projects', { method: 'POST', body: { title: 'profile prompt probe' } });
        await selectProject(p.id); const inside = $('profilePrompt').hidden;
        await selectProject(''); return { inside, outside: $('profilePrompt').hidden };
      });
      assert.deepEqual(overProject, { inside: true, outside: false }, 'opening a project hides the prompt and the welcome shows it again');
      await page.locator('#profilePromptName').click();
      await page.keyboard.insertText('\u{1F600}'.repeat(80));
      assert.equal([...(await page.locator('#profilePromptName').inputValue())].length, 80, 'typing 80 emoji into the prompt name keeps 80 characters');
      await page.locator('#profilePromptName').fill('   ');
      await page.locator('#profilePromptSave').click();
      assert.match(await page.locator('#profilePromptMsg').innerText(), /שם פרטי/, 'an empty name is refused in words');
      assert.equal((await meFields(page)).n, null, 'a refused name stores nothing');
      await page.locator('#profilePromptName').fill('דנה');
      await page.locator('#profilePromptSave').click();
      await page.locator('#profilePrompt').waitFor({ state: 'hidden' });
      assert.equal((await meFields(page)).n, 'דנה');
      await page.reload();
      await page.locator('#workspaceView').waitFor();
      assert.equal((await meFields(page)).n, 'דנה', 'the name comes back from the server after a reload');
      assert.equal(await page.locator('#profilePrompt').isVisible(), false);
      await page.context().close();
      console.log('PASS an account without a name is asked once and the answer is kept');
    }
    {
      const page = await nameless(browser);
      assert.equal(await page.locator('#profilePrompt').isVisible(), true);
      await page.locator('#profilePromptLater').click();
      assert.equal(await page.locator('#profilePrompt').isVisible(), false);
      await page.reload();
      await page.locator('#workspaceView').waitFor();
      await page.waitForTimeout(300);
      assert.equal(await page.locator('#profilePrompt').isVisible(), false, '"later" is remembered: asked once, not every visit');
      assert.equal((await meFields(page)).n, null, 'declining invents nothing');
      await openSettings(page);
      await page.locator('#profileName').fill('רן');
      await page.locator('#profileSave').click();
      await page.locator('#profileMsg.ok').waitFor();
      assert.equal((await meFields(page)).n, 'רן', 'the settings form can still set the name');
      await page.context().close();
      console.log('PASS "later" is remembered and settings still set the name');
    }
    // 4: settings edit
    {
      const page = await newPage(browser);
      await page.goto('/');
      await page.locator('#email').fill(email());
      await page.locator('#password').fill(PASSWORD);
      await page.locator('#registerBtn').click();                       // sign-up shows the name field
      await page.locator('#firstName').fill('Maya');
      await page.locator('#firstName').press('Enter');                  // Enter in sign-up creates the account
      await page.locator('#workspaceView').waitFor({ timeout: 10000 }).catch(() => {});
      assert.equal(await page.locator('#workspaceView').isVisible(), true, 'Enter in the sign-up form creates the account');
      await openSettings(page);
      await page.locator('#profileName').fill('Maya Cohen');
      await page.locator('#profileLang').selectOption('en');
      await page.locator('#profileBusiness').fill('קפה הגפן');
      await page.locator('#profileSave').click();
      await page.locator('#profileMsg.ok').waitFor();
      await page.reload();
      await page.locator('#workspaceView').waitFor();
      assert.deepEqual(await meFields(page), { n: 'Maya Cohen', l: 'en', b: 'קפה הגפן' }, 'name, language and business come back from the server');
      await openSettings(page);
      assert.equal(await page.locator('#profileLang').inputValue(), 'en');
      await page.locator('#profileBusiness').fill('');
      await page.locator('#profileSave').click();
      await page.locator('#profileMsg.ok').waitFor();
      assert.equal((await meFields(page)).b, null, 'an empty business field clears it (sent as null)');
      await page.context().close();
      console.log('PASS settings edit name, language and business');
    }
    // 4b: the settings form and the prompt share saveProfile: 80 characters of name and 120 of business are accepted, one more is refused
    {
      const page = await nameless(browser);
      const run = (name, business) => page.evaluate(async ([n, b]) => {
        const msg = document.createElement('div');
        const ok = await saveProfile({ display_name: n, preferred_lang: null, business_name: b }, msg);
        return { ok, text: msg.textContent };
      }, [name, business]);
      const e = '\u{1F600}';
      assert.equal((await run(e.repeat(80), e.repeat(120))).ok, true, '80 emoji of name and 120 emoji of business are accepted');
      assert.deepEqual(await meFields(page), { n: e.repeat(80), l: null, b: e.repeat(120) }, 'and stored as sent');
      const longName = await run(e.repeat(81), null);
      assert.equal(longName.ok, false, 'an 81st character of the name is refused');
      assert.match(longName.text, /80/, 'and the limit is said');
      const longBusiness = await run('Maya', e.repeat(121));
      assert.equal(longBusiness.ok, false, 'a 121st character of the business is refused');
      assert.match(longBusiness.text, /120/);
      await page.context().close();
      console.log('PASS the settings and prompt limits count characters (80 name, 120 business)');
    }
    // 4c: real typing: the inputs have no UTF-16 maxlength, so 80 emoji (160 units) and 80 decomposed letters (160 units) are kept whole
    {
      const page = await nameless(browser);
      await openSettings(page);
      const typeInto = async (selector, text) => { await page.locator(selector).click(); await page.keyboard.press('Control+A'); await page.keyboard.insertText(text); };
      const e = '\u{1F600}';
      await typeInto('#profileName', e.repeat(80));
      await typeInto('#profileBusiness', e.repeat(120));
      assert.equal([...(await page.locator('#profileName').inputValue())].length, 80, 'typing 80 emoji keeps 80 characters');
      assert.equal([...(await page.locator('#profileBusiness').inputValue())].length, 120, 'typing 120 emoji keeps 120 characters');
      await page.locator('#profileSave').click();
      await page.locator('#profileMsg.ok').waitFor();
      assert.deepEqual(await meFields(page), { n: e.repeat(80), l: null, b: e.repeat(120) }, 'the typed values are what the server stored');
      await typeInto('#profileName', 'e\u0301'.repeat(80));
      await page.locator('#profileSave').click();
      await page.locator('#profileMsg.ok').waitFor();
      assert.equal((await meFields(page)).n, '\u00e9'.repeat(80), '80 typed decomposed letters are stored as 80 composed ones');
      // a first word that draws nothing is refused by the form, in words
      const puts = [];
      page.on('request', r => { if (r.method() === 'PUT' && r.url().endsWith('/api/v28/me/profile')) puts.push(r.url()); });
      await typeInto('#profileName', '\u3164 Shai');
      await page.locator('#profileSave').click();
      await page.waitForTimeout(400);
      assert.equal((await meFields(page)).n, '\u00e9'.repeat(80), 'a name whose first word is invisible is not saved');
      assert.notEqual(await page.locator('#profileMsg').innerText(), '', 'and the reason is said');
      assert.equal(puts.length, 0, 'the form refuses it before any request is sent (the server rule is the second line)');
      await page.context().close();
      console.log('PASS typing keeps 80 and 120 characters and an invisible first word is refused');
    }
    // 5: markup is text
    {
      const page = await newPage(browser);
      await page.goto('/');
      await page.locator('#email').fill(email());
      await page.locator('#password').fill(PASSWORD);
      await page.locator('#registerBtn').click();                       // sign-up shows the name field
      await page.locator('#firstName').fill('<img src=x onerror="window.__xss=1">');
      await page.locator('#registerBtn').click();
      await page.locator('#workspaceView').waitFor();
      await openSettings(page);
      await page.waitForTimeout(300);
      assert.equal(await page.evaluate(() => window.__xss), undefined, 'a name that looks like markup runs nothing');
      assert.equal(await page.locator('#nameEcho').count(), 0, 'the name is never put into the page as markup');
      assert.equal(await page.locator('#profileName').inputValue(), '<img src=x onerror="window.__xss=1">');
      await page.context().close();
      console.log('PASS a name is text, never markup');
    }
  } finally {
    await browser.close();
  }
  if (!process.env.PROFILE_MUTATION) runMutations();
})().catch(error => { console.error(error); process.exit(1); });
