/* What the customer sees between sending a message and its reply (E06, 2026-12-24), in real Chromium on the REAL app served by
 * tests/chat_progress_server.py (the double is the model, which answers after some seconds; no provider is called).
 *
 *   waiting   a status line at once, then the server's own stage; it is a status outside the conversation log, holds no word of the
 *             reply, never touches the log while waiting, is right-to-left, fits a phone, and is gone when the reply is shown
 *   dropped   the connection drops after the server took the message: the line says so, and there is one reply, one stored
 *             answer and one model call
 *   refused   an answer the server's check refuses is never on the screen, not even for a moment; an error of the server ends the
 *             line, is said, and gives the words back
 *   tabs      a second tab opened meanwhile shows the message and no part of a reply; opened again, the whole reply
 *   project   another project's screen does not show this project's line
 *   unsent    the message never reaches the server: the line says it is sending, then that the connection dropped, never that a
 *             reply is awaited
 *   pace      the stage is asked about every second and a half, not at all while the tab is hidden
 *   dropped_blind  a read that fails while the connection is down leaves the line saying it dropped
 *   hidden_count   the ticks of a hidden tab are not counted among the 80 requests
 *   used_up   the asking ends after 80 requests, a resend included, and the line then says only that it waits
 *   resent    after a resend one follower asks, not two
 *   retried   a failed read ends the asking; a resend starts it again
 *   wording   no line, in any language, names the model
 *   blind     the stage cannot be read: the line goes on saying it is sending (the server never said it has the message), and the
 *             reply still arrives
 *   lost      a read fails after the server reported a stage: the line says only that it waits
 *
 * Each check must hold on the real files and FAIL on a copy with its fault.
 *   node tests/chat_progress_browser.cjs --measure [ASSETS_DIR]   times to the first visible text and to the reply (5 sends)
 */
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');
const { spawn } = require('child_process');

const ROOT = path.join(__dirname, '..');
const ASSETS = path.join(ROOT, 'omni_prod/assets');
const browserOptions = process.env.CHROMIUM_PATH
  ? { executablePath: process.env.CHROMIUM_PATH, args: ['--no-sandbox', '--disable-gpu'] } : {};
const SAID = 'אתר למספרה בחיפה', REPLY = 'נשמע מצוין, מספרה בחיפה', LEAK = 'JSON';

const FAULTS = [
  { id: 'nothing_said_at_once', check: 'waiting', js: ["  chatStage(turn, 'chatStSending');\n", ''] },
  { id: 'stage_never_read', check: 'waiting', js: ['key = CHAT_STAGES[stage] || key;', ''] },
  { id: 'unsent_message_called_waiting', check: 'unsent', js: ["      if (stage === 'unknown') continue;", ''] },
  { id: 'failed_read_overwrites_dropped', check: 'dropped_blind', js: [" && turn.stage !== 'chatStRetrying';", ';'] },
  { id: 'hidden_ticks_use_the_count', check: 'hidden_count', js: ["    if (document.visibilityState === 'hidden') continue;\n    turn.reads += 1;\n", "    turn.reads += 1;\n    if (document.visibilityState === 'hidden') continue;\n"] },
  { id: 'polls_every_50ms', check: 'pace', js: ['CHAT_PROGRESS_EVERY_MS = 1500', 'CHAT_PROGRESS_EVERY_MS = 50'] },
  { id: 'polls_a_hidden_tab', check: 'pace', js: ["    if (document.visibilityState === 'hidden') continue;\n", ''] },
  { id: 'polls_without_end', check: 'used_up', js: ['CHAT_PROGRESS_MAX = 80', 'CHAT_PROGRESS_MAX = Infinity'] },
  { id: 'last_stage_left_on_screen', check: 'used_up', js: ["if (current() && reported()) chatStage(turn, 'chatStWaiting');", ''] },
  { id: 'count_restarts_on_a_resend', check: 'used_up', js: ['turn.reads = turn.reads || 0;', 'turn.reads = 0;'] },
  { id: 'two_followers_at_once', check: 'resent', js: ['S.inFlight === turn && turn.follower === me;', 'S.inFlight === turn;'] },
  { id: 'asks_on_after_an_error', check: 'retried', js: ["chatStage(turn, key);\n      return;\n    }", "chatStage(turn, key);\n      continue;\n    }"] },
  { id: 'not_followed_after_a_retry', check: 'retried', js: ["        followTurn(turn, progressUrl);                    // asked about again from the resend on\n", ''] },
  { id: 'status_line_names_the_model', check: 'wording', js: ["chatStQueued:'Message received. Waiting in line…'", "chatStQueued:'Message received. Waiting for the model…'"] },
  { id: 'line_redraws_the_log', check: 'waiting', js: ['turn.stage = key; renderChatStatus(); }', 'turn.stage = key; renderChat(); }'] },
  { id: 'line_inside_the_log', check: 'waiting', html: ['role="log" aria-live="polite"></div>\n      <p class="statusline chatStatus" id="chatStatus" role="status" hidden></p>',
    'role="log" aria-live="polite"><p class="statusline chatStatus" id="chatStatus" role="status" hidden></p></div>'] },
  { id: 'line_stays_after_the_reply', check: 'waiting', js: ['S.inFlight = null; renderChatStatus();', 'S.inFlight = null;'] },
  { id: 'last_message_pushed_out_of_view', check: 'waiting', css: '\n.chatStatus{min-height:9rem}' },
  { id: 'two_lines_at_once', check: 'one_line', css: '\n.chat>.chatStatus:not([hidden])+.chatAnswering{position:static;width:auto;height:auto;clip-path:none;white-space:normal;padding:.35rem 1rem}' },
  { id: 'answering_line_never_visible', check: 'one_line', css: '\n.chatAnswering{position:absolute;width:1px;height:1px;padding:0;overflow:hidden;clip-path:inset(50%)}' },
  { id: 'drop_not_said', check: 'dropped', js: ["        chatStage(turn, 'chatStRetrying');\n", ''] },
  { id: 'retry_is_a_new_message', check: 'dropped', js: ["{ method: 'POST', body: payload }); break; }", "{ method: 'POST', body: { ...payload, request_key: newKey() } }); break; }"] },
  { id: 'line_stays_after_an_error', check: 'refused', js: ['S.inFlight = null; renderChatStatus();', 'S.inFlight = null;'] },
  { id: 'line_on_another_project', check: 'project', js: ['turn.stage && turn.project === S.projectId ?', 'turn.stage ?'] },
  { id: 'unknown_stage_guessed', check: 'lost', js: ["let key = 'chatStWaiting';", "let key = 'chatStAnswering';"] },
  { id: 'failed_read_while_sending_says_waiting', check: 'blind', js: ['if (current() && reported()) chatStage(turn, key);', 'if (current()) chatStage(turn, key);'] },
];

function files(fault, dir = ASSETS) {
  const out = { js: 'app.js', css: 'app.css', html: 'index.html' };
  for (const k of Object.keys(out)) out[k] = fs.readFileSync(path.join(dir, out[k]), 'utf8');
  for (const k of ['js', 'html']) if (fault && fault[k]) {
    if (out[k].split(fault[k][0]).length !== 2) throw new Error(`fault ${fault.id}: its text is not in the file exactly once`);
    out[k] = out[k].replace(fault[k][0], () => fault[k][1]);
  }
  if (fault && fault.css) out.css += fault.css;
  return out;
}

function startServer() {
  return new Promise((resolve, reject) => {
    const child = spawn('python3', [path.join(__dirname, 'chat_progress_server.py')], { cwd: ROOT, stdio: ['pipe', 'pipe', 'pipe'], env: { ...process.env, PYTHONPATH: ROOT } });
    let out = '', err = '';
    const timer = setTimeout(() => reject(new Error('the server did not start in 90 s: ' + err.slice(-1500))), 90000);
    child.stdout.on('data', d => { out += d; const m = /READY (\d+)/.exec(out); if (m) { clearTimeout(timer); resolve({ child, base: `http://127.0.0.1:${m[1]}` }); } });
    child.stderr.on('data', d => { err += d; });
    child.on('exit', code => { clearTimeout(timer); reject(new Error(`the server exited (${code}): ${err.slice(-1500)}`)); });
  });
}

async function open(ctx, base, f, routes) {
  const page = await ctx.newPage();
  page.setDefaultTimeout(15000);
  await page.route('**/*', async route => {
    const req = route.request(), u = new URL(req.url());
    if (u.origin !== base) return route.abort();                                   // fonts and the like: nothing leaves this machine
    if (u.pathname === '/assets/app.js') return route.fulfill({ contentType: 'application/javascript', body: f.js });
    if (u.pathname === '/assets/app.css') return route.fulfill({ contentType: 'text/css', body: f.css });
    if (u.pathname === '/') { const r = await route.fetch(); return route.fulfill({ response: r, body: f.html }); }
    if (routes && await routes(route, req, u)) return;
    return route.continue();
  });
  await page.goto(`${base}/#project=p1`);
  await page.waitForFunction(() => typeof S === 'object' && S.signedIn && S.chat);
  await page.evaluate(() => {                                                        // everything the screen ever says, with its time
    const seen = window.__seen = { line: [], reply: null, all: '', log: 0, sent: 0 };
    const painted = put => requestAnimationFrame(() => setTimeout(() => put(performance.now() - seen.sent)));      // after the frame that shows it
    const look = () => {
      const line = document.getElementById('chatStatus'), text = line && !line.hidden ? line.textContent : '';
      if (text && (!seen.line.length || seen.line[seen.line.length - 1].text !== text)) { const said = { text, at: null }; seen.line.push(said); painted(at => { said.at = at; }); }
      const said = [...document.querySelectorAll('#thread .bubble.assistant')].map(b => b.textContent).join('\n');
      if (said && seen.reply === null) { seen.reply = Infinity; painted(at => { seen.reply = at; }); }
      seen.all += document.body.innerText.includes('JSON') ? 'JSON' : '';
    };
    new MutationObserver(look).observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true });
    new MutationObserver(list => { if (seen.waiting && seen.reply === null && !document.querySelector('#thread .bubble.assistant')) seen.log += list.length; })
      .observe(document.getElementById('thread'), { subtree: true, childList: true, characterData: true });
    window.__look = look;
  });
  return page;
}
async function send(page, text = SAID) {
  await page.locator('#chatInput').fill(text);
  await page.evaluate(() => {
    window.__seen.sent = performance.now();
    document.getElementById('chatForm').requestSubmit();
    requestAnimationFrame(() => requestAnimationFrame(() => { window.__seen.waiting = true; }));      // the customer's own bubble is drawn
  });
}
const replied = page => page.waitForFunction(() => window.__seen.reply > 0 && Number.isFinite(window.__seen.reply) && document.querySelector('#thread .bubble.assistant') && !document.getElementById('chatSend').disabled, null, { timeout: 25000 });
const seen = page => page.evaluate(() => { window.__look(); const l = document.getElementById('chatStatus'); return { ...window.__seen, now: l && !l.hidden ? l.textContent : '' }; });
const state = async base => (await fetch(base + '/_fixture/state')).json();
const reset = (base, q) => fetch(`${base}/_fixture/reset?${q}`, { method: 'POST' });

// a message whose answer never comes back, and a stage that is always "answering"
const held = (count, onPost) => async (route, req, u) => {
  if (u.pathname.endsWith('/conversation/progress')) { count(); await route.fulfill({ contentType: 'application/json', body: '{"stage":"answering"}' }); return true; }
  if (req.method() !== 'POST' || !u.pathname.endsWith('/conversation')) return false;
  if (onPost) await onPost(route);
  return true;
};

const CHECKS = {
  async waiting(ctx, base, f) {
    await reset(base, 'seconds=2.5&history=14');                                     // a thread long enough to scroll
    const page = await open(ctx, base, f);
    await page.locator('#chatInput').fill(SAID);
    await page.waitForTimeout(800);                                                  // the opening scroll has ended: the reader is at the last message
    await send(page);
    await page.waitForTimeout(1500);
    const box = await page.evaluate(() => {
      const l = document.getElementById('chatStatus');
      if (!l) return null;
      const r = l.getBoundingClientRect(), log = document.getElementById('thread'), c = document.getElementById('chatForm').getBoundingClientRect();
      return { role: l.getAttribute('role'), inLog: !!l.closest('[role=log]'), dir: getComputedStyle(l).direction, inside: r.left >= 0 && r.right <= innerWidth && r.height > 0,
        above: r.bottom <= c.top + 1, unseen: Math.round(log.scrollHeight - log.scrollTop - log.clientHeight), sideways: document.documentElement.scrollWidth > innerWidth };
    });
    if (!box) return 'the line was drawn away with the conversation log';
    if (process.env.SHOT_DIR) await page.screenshot({ path: path.join(process.env.SHOT_DIR, 'waiting.png') });
    await replied(page);
    const s = await seen(page);
    if (!s.line.length || s.line[0].at > 250) return `nothing was said at once (${JSON.stringify(s.line[0] || null)})`;
    if (s.line[0].text !== 'שולח…') return `the first line is ${s.line[0].text}`;
    if (!s.line.some(x => x.text === 'קורא את ההודעה וכותב תשובה…')) return `the server's stage was not shown (${s.line.map(x => x.text)})`;
    if (s.line.some(x => x.text.includes('מספרה'))) return 'the line holds words of the reply';
    if (box.role !== 'status' || box.inLog) return 'the line is not a status outside the conversation log';
    if (s.log) return `the conversation log was changed ${s.log} time(s) while waiting: a screen reader reads it again`;
    if (box.unseen > 2) return `the last message was pushed out of view by the line (${box.unseen} px)`;
    if (box.dir !== 'rtl' || !box.inside || !box.above || box.sideways) return `the line is not laid out for a phone (${JSON.stringify(box)})`;
    if (s.now) return `the line stayed after the reply: ${s.now}`;
    if (!(await page.locator('#thread .bubble.assistant').last().innerText()).includes(REPLY)) return 'the reply is not on the screen';
    return null;
  },
  async dropped(ctx, base, f) {
    await reset(base, 'seconds=3');
    let posts = 0;
    const page = await open(ctx, base, f, async (route, req, u) => {
      if (req.method() !== 'POST' || !u.pathname.endsWith('/conversation') || posts++) return false;
      route.fetch().catch(() => null);                                                // the server has the message and goes on
      await new Promise(r => setTimeout(r, 700));
      await route.abort('connectionreset');
      return true;
    });
    await send(page);
    await page.waitForFunction(() => !document.getElementById('chatSend').disabled, null, { timeout: 25000 });      // a reply or an error: the turn is over
    const s = await seen(page), st = await state(base);
    if (!s.line.some(x => x.text === 'החיבור נותק. מנסה שוב…')) return `the drop was not said (${s.line.map(x => x.text)})`;
    if (posts < 2) return 'the message was not sent again';
    if (st.model_calls !== 1 || st.reservations !== 1) return `the dropped message was paid for ${st.model_calls} times`;
    if (st.messages.filter(m => m[0] === 'assistant').length !== 1) return 'the answer was stored more than once';
    if (await page.locator('#thread .bubble.assistant').count() !== 1) return 'the reply is on the screen more than once';
    return s.now ? 'the line stayed after the reply' : null;
  },
  async refused(ctx, base, f) {
    await reset(base, 'seconds=1.5&answer=refused');
    let page = await open(ctx, base, f);
    await send(page);
    await replied(page);
    let s = await seen(page);
    if (s.all.includes(LEAK)) return 'the refused answer was on the screen';
    if (JSON.stringify((await state(base)).messages).includes(LEAK)) return 'the refused answer was stored';
    await page.close();
    await reset(base, 'seconds=1');
    page = await open(ctx, base, f, async (route, req, u) => {
      if (req.method() !== 'POST' || !u.pathname.endsWith('/conversation')) return false;
      await route.fulfill({ status: 409, contentType: 'application/json', body: JSON.stringify({ detail: { error: 'brief_stale', message: 'stale' } }) });
      return true;
    });
    await send(page);
    await page.waitForFunction(() => document.getElementById('composerMsg').textContent && !document.getElementById('chatSend').disabled);
    s = await seen(page);
    if (s.now) return `the line stayed after the error: ${s.now}`;
    if (await page.locator('#chatInput').inputValue() !== SAID) return 'the words were not given back';
    return null;
  },
  async tabs(ctx, base, f) {
    await reset(base, 'seconds=3');
    const page = await open(ctx, base, f);
    await send(page);
    await page.waitForTimeout(700);
    const other = await open(ctx, base, f);
    const half = await other.evaluate(() => ({ customer: document.querySelectorAll('#thread .bubble.customer').length, assistant: document.querySelectorAll('#thread .bubble.assistant').length }));
    if (half.customer !== 1 || half.assistant !== 0) return `the second tab shows ${JSON.stringify(half)} while the reply is prepared`;
    await replied(page);
    await other.close();
    const later = await open(ctx, base, f);
    if (!(await later.locator('#thread .bubble.assistant').innerText()).includes(REPLY)) return 'the second tab does not show the whole reply';
    return (await state(base)).model_calls === 1 ? null : 'the second tab made a paid call';
  },
  async project(ctx, base, f) {
    await reset(base, 'seconds=2.5');
    const page = await open(ctx, base, f);
    await send(page);
    await page.waitForTimeout(300);
    const away = await page.evaluate(() => { S.projectId = 'p2'; renderChat(); const l = document.getElementById('chatStatus'); return l.hidden ? '' : l.textContent; });
    if (away) return `the other project shows: ${away}`;
    const back = await page.evaluate(() => { S.projectId = 'p1'; renderChat(); return document.getElementById('chatStatus').textContent; });
    await replied(page);
    return back ? null : 'the line did not come back with its project';
  },
  async unsent(ctx, base, f) {
    await reset(base, 'seconds=1');
    let posts = 0, polls = 0;
    const page = await open(ctx, base, f, async (route, req, u) => {
      if (u.pathname.endsWith('/conversation/progress')) { polls += 1; return false; }
      if (req.method() !== 'POST' || !u.pathname.endsWith('/conversation')) return false;
      if (!posts++) await new Promise(r => setTimeout(r, 2500));                      // a slow upload that then fails
      await route.abort('connectionreset');
      return true;
    });
    await send(page);
    await page.waitForFunction(() => document.getElementById('composerMsg').textContent && !document.getElementById('chatSend').disabled, null, { timeout: 25000 });
    const said = (await seen(page)).line.map(x => x.text);
    if (!polls) return 'the stage was never asked about';
    if ((await state(base)).messages.length) return 'the server got the message';
    return said.join('|') === 'שולח…|החיבור נותק. מנסה שוב…' ? null : `the line said ${said}`;
  },
  async dropped_blind(ctx, base, f) {
    await reset(base, 'seconds=1');
    let polls = 0;
    const page = await open(ctx, base, f, async (route, req, u) => {
      if (u.pathname.endsWith('/conversation/progress')) { polls += 1; await route.fulfill({ status: 500, contentType: 'application/json', body: '{}' }); return true; }
      if (req.method() !== 'POST' || !u.pathname.endsWith('/conversation')) return false;
      await new Promise(r => setTimeout(r, 1500));                                   // a read fails while the line says the connection dropped
      await route.abort('connectionreset');
      return true;
    });
    await send(page);
    await page.waitForFunction(() => document.getElementById('composerMsg').textContent && !document.getElementById('chatSend').disabled, null, { timeout: 25000 });
    const said = (await seen(page)).line.map(x => x.text);
    if (polls < 2) return `only ${polls} read(s): none while the connection was down`;
    return said.join('|') === 'שולח…|החיבור נותק. מנסה שוב…' ? null : `the line said ${said}`;
  },
  async hidden_count(ctx, base, f) {
    await reset(base, 'seconds=1');
    await ctx.addInitScript(() => {                                                   // the two waits of the asking, 50 times shorter
      const real = window.setTimeout.bind(window);
      window.setTimeout = (fn, ms, ...rest) => real(fn, ms === 600 || ms === 1500 ? ms / 50 : ms, ...rest);
    });
    let polls = 0;
    const page = await open(ctx, base, f, held(() => { polls += 1; }));
    await page.evaluate(() => Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => window.__hidden ? 'hidden' : 'visible' }));
    await page.evaluate(() => { window.__hidden = true; });
    await send(page);
    await page.waitForTimeout(4500);                                                  // more than 80 ticks of the shortened wait
    if (polls) return `a hidden tab asked ${polls} time(s)`;
    await page.evaluate(() => { window.__hidden = false; });
    for (let i = 0; i < 100 && polls < 80; i++) await page.waitForTimeout(200);
    return polls === 80 ? null : `after the tab came back the stage was asked about ${polls} times`;
  },
  async pace(ctx, base, f) {
    await reset(base, 'seconds=1');
    let polls = 0;
    const page = await open(ctx, base, f, held(() => { polls += 1; }));
    const hidden = on => page.evaluate(h => Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => h ? 'hidden' : 'visible' }), on);
    await send(page);
    await page.waitForTimeout(4500);
    if (polls < 2 || polls > 4) return `${polls} requests in the first 4.5 s`;
    await hidden(true);
    await page.waitForTimeout(400);                                                   // one already on its way
    const before = polls;
    await page.waitForTimeout(3500);
    if (polls !== before) return `a hidden tab asked ${polls - before} time(s)`;
    await hidden(false);
    await page.waitForTimeout(2000);
    return polls > before ? null : 'the asking did not go on when the tab came back';
  },
  async used_up(ctx, base, f) {
    await reset(base, 'seconds=1');
    await ctx.addInitScript(() => {                                                   // the two waits of the asking, 50 times shorter
      const real = window.setTimeout.bind(window);
      window.setTimeout = (fn, ms, ...rest) => real(fn, ms === 600 || ms === 1500 ? ms / 50 : ms, ...rest);
    });
    let polls = 0;
    let posts = 0;
    const page = await open(ctx, base, f, held(() => { polls += 1; }, async route => {
      if (posts++) return;
      await new Promise(r => setTimeout(r, 600));                                      // some reads first, then the drop
      await route.abort('connectionreset');
    }));
    await send(page);
    for (let i = 0; i < 100 && polls < 80; i++) await page.waitForTimeout(200);
    await page.waitForTimeout(1500);
    if (polls !== 80) return `the stage was asked about ${polls} times`;
    const now = (await seen(page)).now;
    return now === 'ממתין לתשובה…' ? null : `after the last request the line says ${now}`;
  },
  async resent(ctx, base, f) {
    await reset(base, 'seconds=1');
    let posts = 0, polls = 0, at = null;
    const page = await open(ctx, base, f, held(() => { polls += 1; }, async route => {
      if (posts++) { at = polls; return; }
      await new Promise(r => setTimeout(r, 1000));
      await route.abort('connectionreset');
    }));
    await send(page);
    for (let i = 0; i < 100 && at === null; i++) await page.waitForTimeout(100);
    if (at === null) return 'the message was not sent again';
    await page.waitForTimeout(6000);
    const n = polls - at;
    return n >= 3 && n <= 5 ? null : `${n} requests in the 6 s after the resend`;
  },
  async retried(ctx, base, f) {
    await reset(base, 'seconds=1');
    let posts = 0, failed = 0;
    const page = await open(ctx, base, f, async (route, req, u) => {
      if (u.pathname.endsWith('/conversation/progress')) {
        const bad = posts < 2;                                                        // the reads fail until the resend
        if (bad) failed += 1;
        await route.fulfill({ status: bad ? 500 : 200, contentType: 'application/json', body: bad ? '{}' : '{"stage":"answering"}' });
        return true;
      }
      if (req.method() !== 'POST' || !u.pathname.endsWith('/conversation')) return false;
      if (!posts++) { await new Promise(r => setTimeout(r, 2500)); await route.abort('connectionreset'); }
      return true;
    });
    await send(page);
    for (let i = 0; i < 100 && posts < 2; i++) await page.waitForTimeout(100);
    await page.waitForTimeout(2000);
    if (posts < 2) return 'the message was not sent again';
    if (failed !== 1) return `${failed} reads that failed: the asking went on after an error`;
    const now = (await seen(page)).now;
    return now === 'קורא את ההודעה וכותב תשובה…' ? null : `after the resend the line says ${now}`;
  },
  async wording(ctx, base, f) {
    const page = await open(ctx, base, f);
    const named = await page.evaluate(() => Object.values(T).flatMap(words => Object.entries(words))
      .filter(([k, v]) => k.startsWith('chatSt') && /model|מודל|نموذج/i.test(v)).map(([, v]) => v));
    const count = await page.evaluate(() => Object.values(T).flatMap(words => Object.keys(words)).filter(k => k.startsWith('chatSt')).length);
    if (count < 21) return `only ${count} status strings were read`;
    return named.length ? `the status line names the model: ${named.join(' | ')}` : null;
  },
  async blind(ctx, base, f) {
    await reset(base, 'seconds=2.5');
    const page = await open(ctx, base, f, async (route, req, u) => {
      if (!u.pathname.endsWith('/conversation/progress')) return false;
      await route.fulfill({ status: 500, contentType: 'application/json', body: '{}' });
      return true;
    });
    await send(page);
    await replied(page);
    const said = (await seen(page)).line.map(x => x.text);
    return said.join('|') === 'שולח…' ? null : `the line said ${said}`;
  },
  async lost(ctx, base, f) {
    await reset(base, 'seconds=1');
    let polls = 0;
    const page = await open(ctx, base, f, async (route, req, u) => {
      if (u.pathname.endsWith('/conversation/progress')) {
        const bad = polls++ > 0;
        await route.fulfill({ status: bad ? 500 : 200, contentType: 'application/json', body: bad ? '{}' : '{"stage":"answering"}' });
        return true;
      }
      return req.method() === 'POST' && u.pathname.endsWith('/conversation');          // the answer never comes back
    });
    await send(page);
    await page.waitForTimeout(3000);
    const said = (await seen(page)).line.map(x => x.text);
    return said.join('|') === 'שולח…|קורא את ההודעה וכותב תשובה…|ממתין לתשובה…' ? null : `the line said ${said}`;
  },
  // #724 and this line together (2026-12-25): one visible line while a turn is answered, and never none
  async one_line(ctx, base, f) {
    for (const status of [true, false]) {
      await reset(base, 'seconds=1&history=14');
      const page = await open(ctx, base, f, held(() => {}));
      if (!status) await page.evaluate(() => { chatStage = () => {}; });            // a turn whose status line never shows
      await page.locator('#chatInput').fill(SAID);
      await page.waitForTimeout(800);
      await send(page);
      await page.waitForTimeout(700);
      const got = await page.evaluate(() => {
        const log = document.getElementById('thread'), l = document.getElementById('chatStatus'), a = document.getElementById('chatAnswering'), r = a.getBoundingClientRect();
        const last = [...log.querySelectorAll('.bubble.customer')].pop().getBoundingClientRect(), t = log.getBoundingClientRect();
        return { status: !l.hidden, answering: a.textContent, tall: r.height > 10 && r.width > 10, inView: last.top >= t.top - 1 && last.bottom <= t.bottom + 1,
          unseen: Math.round(log.scrollHeight - log.scrollTop - log.clientHeight) };
      });
      await page.close();
      if (got.status !== status || !got.answering) return `status line ${status}: ${JSON.stringify(got)}`;
      if (status && got.tall) return 'two visible lines say that the message is being answered';
      if (!status && !got.tall) return 'with no status line nothing visible says that the message is being answered';
      if (!got.inView || got.unseen > 2) return `status line ${status}: the message just sent is not in view (${JSON.stringify(got)})`;
    }
    return null;
  },
};

const TIMED = ['waiting', 'pace'];
async function check(browser, base, name, f) {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, locale: 'he-IL', serviceWorkers: 'block' });
  await ctx.addInitScript(() => { try { localStorage.setItem('148ai_lang', 'he'); } catch (e) { /* */ } });
  try { return await CHECKS[name](ctx, base, f); } catch (e) { return `error: ${String(e && e.message || e).slice(0, 300)}`; } finally { await ctx.close(); }
}

async function measure(browser, base, dir) {
  const f = files(null, dir), first = [], reply = [];
  for (let i = 0; i < 5; i++) {
    await reset(base, 'seconds=4');
    const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, locale: 'he-IL', serviceWorkers: 'block' });
    const page = await open(ctx, base, f);
    await send(page);
    await replied(page);
    const s = await seen(page);
    reply.push(Math.round(s.reply)); first.push(Math.round(Math.min(s.reply, s.line.length ? s.line[0].at : Infinity)));
    await ctx.close();
  }
  console.log(JSON.stringify({ assets: dir, model_seconds: 4, first_visible_text_ms: first, first_reply_text_ms: reply }));
}

(async () => {
  const servers = [await startServer()];
  const browser = await chromium.launch(browserOptions);
  let failed = 0;
  try {
    const at = process.argv.indexOf('--measure');
    if (at > 0) return await measure(browser, servers[0].base, process.argv[at + 1] || ASSETS);
    const jobs = [...Object.keys(CHECKS).map(name => ({ name })), ...FAULTS.map(fault => ({ name: fault.check, fault }))];
    const run = async (job, base) => {
      const why = await check(browser, base, job.name, files(job.fault));
      const caught = why && !why.startsWith('error:');                                // a script that broke proves nothing
      if (!job.fault) console.log(why ? `FAIL ${job.name}: ${why}` : `ok   ${job.name}`);
      else console.log(caught ? `ok   fault ${job.fault.id} caught: ${why}` : `FAIL fault ${job.fault.id} was NOT caught by ${job.name}${why ? ` (${why})` : ''}`);
      if (job.fault ? !caught : why) failed += 1;
    };
    // The checks that time the screen run first and alone. The others run two at a time, each with its own server:
    // a server holds one project's state, so two checks never share one.
    for (const job of jobs.filter(j => TIMED.includes(j.name))) await run(job, servers[0].base);
    const rest = jobs.filter(j => !TIMED.includes(j.name));
    servers.push(await startServer());
    await Promise.all(servers.map(async ({ base }) => { for (let job; (job = rest.shift());) await run(job, base); }));
  } finally {
    await browser.close();
    for (const { child } of servers) { child.removeAllListeners('exit'); child.stdin.end(); child.kill(); }
  }
  if (failed) { console.error(`${failed} check(s) failed`); process.exit(1); }
})().catch(e => { console.error(e); process.exit(1); });
