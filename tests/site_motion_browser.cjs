/* The motion pack in a real Chromium (owner order 2026-12-21; the CI step "node tests/site_motion_browser.cjs" of v24-ci.yml's browser-tests job).
   Computed transform / opacity / scale at known times, the counter's text from the first frame to the last, reduced motion, no JavaScript,
   layout shift, console errors, a menu of 120 dishes on a phone, visual_qa's own page audit and LCP. It writes the pages itself
   (scripts/site_motion_pages.py), prints one JSON document and exits 1 when any check fails. It then PLANTS eight faults in the pack's script,
   one at a time, in the page the browser loads, and requires the check that names each fault to fail (a check that cannot fail proves nothing).

     node tests/site_motion_browser.cjs            # pages in a temporary directory
     node tests/site_motion_browser.cjs /tmp/mp    # pages already written by `python3 scripts/site_motion_pages.py /tmp/mp`

   Run one browser test at a time (flock /tmp/browser.lock on the owner's machine).
   Not covered, said plainly: WebKit and Firefox (only Chromium runs), a real touch screen and `hover: none`, and the visual_qa MOTION walk inside its sandbox. */
const http = require('http'), fs = require('fs'), path = require('path');
const { chromium } = require('playwright');
const os = require('os'), cp = require('child_process');
const ROOT = path.resolve(__dirname, '..');
let DIR = process.argv[2];
if (!DIR) {
  DIR = fs.mkdtempSync(path.join(os.tmpdir(), 'site-motion-'));
  const r = cp.spawnSync('python3', [path.join(ROOT, 'scripts', 'site_motion_pages.py'), DIR], { cwd: ROOT, encoding: 'utf8' });
  if (r.status !== 0) { console.error(r.stderr || r.stdout); process.exit(2); }
}
DIR = path.resolve(DIR);
const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'application/javascript', '.css': 'text/css', '.jpg': 'image/jpeg' };
const checks = [];
const mutation = { active: null };       // [old, new]: a fault planted in the page the server sends (see MUTATIONS)
// Chromium may paint a document it has parsed only in part, and what is on the screen moves when the rest comes: on a loaded machine 18 of 160 loads
// shifted (0.00004-0.078, on the pack page and on the control alike). With `active` the server adds the standard <link rel="expect" blocking="render">,
// which holds the first paint until the end of the document is parsed (0 of 160 loads), so the layout-shift loads measure what the whole page does.
// A shift after the first paint is still measured (the planted fault below). The shift of a half-arrived page is a fault of the page, not measured here.
const wholePage = { active: false };
const check = (name, ok, detail) => { checks.push({ name, ok: !!ok, detail }); };
const near = (a, b, e = 0.02) => Math.abs(a - b) <= e;
const mat = (s) => (s === 'none' ? [1, 0, 0, 1, 0, 0] : s.replace(/matrix\(|\)/g, '').split(',').map(Number));

const INIT = () => {
  window.__mp = { cls: 0, log: [], lcp: null };
  try { new PerformanceObserver((l) => { for (const e of l.getEntries()) window.__mp.lcp = { t: Math.round(e.startTime), size: e.size, el: e.element ? e.element.tagName + '.' + e.element.className : null }; }).observe({ type: 'largest-contentful-paint', buffered: true }); } catch (e) { /* none */ }
  try { new PerformanceObserver((l) => { for (const e of l.getEntries()) if (!e.hadRecentInput) window.__mp.cls += e.value; }).observe({ type: 'layout-shift', buffered: true }); } catch (e) { /* no layout-shift entries */ }
  document.addEventListener('DOMContentLoaded', () => {
    const els = [...document.querySelectorAll('[data-count]')];
    const t0 = performance.now();
    window.__mp.log = els.map(() => []);
    (function loop() {
      const now = performance.now();
      els.forEach((el, i) => {
        const fin = el.querySelector('.mp-final');
        const s = { t: Math.round(now - t0), text: el.textContent, tick: el.getAttribute('data-tick'), fin: fin ? fin.textContent : null,
                    state: el.getAttribute('data-count-state'), counting: el.classList.contains('mp-counting') };
        const log = window.__mp.log[i], last = log[log.length - 1];
        if (!last || last.tick !== s.tick || last.counting !== s.counting || last.text !== s.text || last.state !== s.state) log.push(s);
      });
      if (now - t0 < 20000) requestAnimationFrame(loop);
    })();
  });
};

async function open(browser, url, opts = {}) {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, locale: 'he-IL', ...opts });
  // The pages link Google Fonts with font-display: swap: files that arrive after the first paint move the text, by an amount that depends on the
  // order in which they arrive (measured 2026-12-25: up to 0.00102, and different on the pack page and on the control). An empty stylesheet keeps
  // the fallback font, so the arrival of the fonts takes no part in what is measured here.
  await ctx.route('https://fonts.googleapis.com/**', (r) => r.fulfill({ status: 200, contentType: 'text/css', body: '' }));
  const page = await ctx.newPage();
  const errors = [];
  page.on('console', (m) => { if (m.type() === 'error' || m.type() === 'warning') errors.push(m.type() + ': ' + m.text()); });
  page.on('pageerror', (e) => errors.push('pageerror: ' + e.message));
  if (opts.stopFrames) await page.addInitScript(() => { window.requestAnimationFrame = () => 0; });     // a browser that never paints a frame
  else if (opts.javaScriptEnabled !== false) await page.addInitScript(INIT);
  await page.goto(url, { waitUntil: 'load' });
  return { ctx, page, errors };
}

// an instant jump (the page's `scroll-behavior: smooth` makes scrollIntoView an animation that headless Chromium does not always finish)
const jump = (page, sel) => page.evaluate((q) => { const e = document.querySelector(q), r = e.getBoundingClientRect(); window.scrollTo({ top: r.top + scrollY - (innerHeight - r.height) / 2, behavior: 'instant' }); }, sel);
// every section on screen once (as a visitor who scrolls to the end), then time for every reveal and counter to finish
const settle = async (page) => {
  const h = await page.evaluate(() => document.documentElement.scrollHeight);
  for (let y = 0; y <= h; y += 300) { await page.evaluate((t) => window.scrollTo({ top: t, behavior: 'instant' }), y); await page.waitForTimeout(150); }
  await page.waitForTimeout(3000);
};
const css = (page, sel, prop, idx = 0) => page.evaluate(([s, p, i]) => { const e = document.querySelectorAll(s)[i]; return e ? getComputedStyle(e)[p] : null; }, [sel, prop, idx]);


// ---- the checks that the planted faults must break: each has an id, and MUTATIONS names the id(s) that must fail ----
const walk = async (page) => {           // a visitor who scrolls to the end of the page, 250 px at a time
  const h = await page.evaluate(() => document.documentElement.scrollHeight);
  for (let y = 0; y <= h; y += 250) { await page.evaluate((t) => window.scrollTo({ top: t, behavior: 'instant' }), y); await page.waitForTimeout(110); }
  await page.waitForTimeout(1700);
};
async function quick(browser, base, only) {         // `only`: the ids to run (a planted fault runs just the checks that must catch it)
  const r = [];
  const want = (id) => !only || only.includes(id);
  const q = (id, ok, detail) => r.push({ id, ok: !!ok, detail });
  // Q1/Q2: the tallest section the schema allows (6 groups x 20 dishes) on two phones: nothing may stay hidden, and the later groups still wait their turn
  for (const [id, vp] of [['Q1', { width: 390, height: 844 }], ['Q2', { width: 360, height: 640 }]]) {
    if (!want(id)) continue;
    const { ctx, page } = await open(browser, base + 'menu-pack.html', { viewport: vp, isMobile: true, hasTouch: true });
    await page.evaluate(() => window.scrollBy({ top: 1, behavior: 'instant' })); await page.waitForTimeout(300);
    const waiting = await page.evaluate(() => [...document.querySelectorAll('#pricelist .price-group')].map((e) => getComputedStyle(e).opacity));
    await walk(page);
    const end = await page.evaluate(() => ({ ops: [...document.querySelectorAll('#pricelist .price-group')].map((e) => getComputedStyle(e).opacity),
      marked: [...document.querySelectorAll('#pricelist .price-group')].filter((e) => e.hasAttribute('data-mp-in')).length,
      all: [...document.querySelectorAll('[data-mp-i]')].map((e) => getComputedStyle(e).opacity), n: document.querySelectorAll('#pricelist .price-group').length }));
    q(id, end.n === 6 && end.ops.every((o) => o === '1') && end.all.every((o) => o === '1') && end.marked === 6 && waiting.slice(-2).every((o) => o === '0'),
      { viewport: vp, waitingBeforeArrival: waiting, atTheEnd: end });
    await ctx.close();
  }
  // Q3: cards arrive after the first scroll and end at opacity 1; Q4: a section already on the screen at the first scroll is left alone
  if (want('Q4')) {
    const { ctx, page } = await open(browser, base + 'pack.html', { viewport: { width: 1280, height: 1500 } });
    const onScreen = await page.evaluate(() => [...document.querySelectorAll('[data-stagger]')].filter((e) => e.getBoundingClientRect().top < innerHeight).map((e) => e.id));
    await page.evaluate(() => window.scrollBy({ top: 1, behavior: 'instant' })); await page.waitForTimeout(300);
    const armedOnScreen = await page.evaluate((ids) => ids.filter((i) => document.getElementById(i).hasAttribute('data-mp-armed')), onScreen);
    q('Q4', onScreen.length >= 1 && armedOnScreen.length === 0, { onScreen, armedOnScreen });
    await ctx.close();
  }
  if (want('Q3')) {
    const { ctx, page } = await open(browser, base + 'pack.html');
    await page.evaluate(() => window.scrollBy({ top: 1, behavior: 'instant' })); await page.waitForTimeout(300);
    const hidden = await page.evaluate(() => [...document.querySelectorAll('.cards>.card')].map((e) => getComputedStyle(e).opacity));
    await walk(page);
    const end = await page.evaluate(() => [...document.querySelectorAll('.cards>.card')].map((e) => getComputedStyle(e).opacity));
    q('Q3', hidden.length >= 2 && hidden.every((o) => o === '0') && end.every((o) => o === '1'), { hidden, end });
    await ctx.close();
  }
  // Q5: the counters, a real count: the page text is final in every sample, the ticker never passes the number, the count is over in 1.4 s
  if (want('Q5')) {
    const { ctx, page } = await open(browser, base + 'pack.html');
    await jump(page, '.stats'); await page.waitForTimeout(3000);
    const log = await page.evaluate(() => window.__mp.log);
    const wanted = await page.evaluate(() => [...document.querySelectorAll('[data-count]')].map((e) => ({ end: +e.dataset.count, text: e.textContent })));
    const bad = [];
    log.forEach((l, i) => {
      const w = wanted[i], counting = l.filter((x) => x.counting), nums = counting.map((x) => Number(String(x.tick).replace(/[^\d]/g, '')));
      const doneAt = (l.find((x) => x.state === 'done' && x.t > (counting[0] ? counting[0].t : 0)) || { t: Infinity }).t;
      if (!(l.every((x) => x.text === w.text) && nums.every((n) => n <= w.end) && counting.length > 0 && l[l.length - 1].state === 'done' && doneAt - counting[0].t <= 1400)) bad.push({ w, snapshots: l.length, over: nums.filter((n) => n > w.end).slice(0, 3), doneIn: doneAt - (counting[0] ? counting[0].t : 0) });
    });
    q('Q5', log.length === 3 && bad.length === 0, bad);
    await ctx.close();
  }
  // Q6: a browser that never paints a frame: the count still ends, and ends on the real number
  if (want('Q6')) {
    const { ctx, page } = await open(browser, base + 'pack.html', { stopFrames: true });
    await jump(page, '.stats'); await page.waitForTimeout(2600);
    const st = await page.evaluate(() => [...document.querySelectorAll('[data-count]')].map((e) => ({ state: e.getAttribute('data-count-state'), text: e.textContent, ticking: e.classList.contains('mp-counting') })));
    q('Q6', st.length === 3 && st.every((x) => x.state === 'done' && !x.ticking) && st.map((x) => x.text).join('|') === '1,500|3|98%', st);
    await ctx.close();
  }
  // Q7: a number on the first screen is done at once and never counts
  if (want('Q7')) {
    const { ctx, page } = await open(browser, base + 'pack.html', { viewport: { width: 1280, height: 1500 } });
    await page.waitForTimeout(700);
    const st = await page.evaluate(() => ({ states: [...document.querySelectorAll('[data-count]')].map((e) => e.getAttribute('data-count-state')), log: window.__mp.log.map((l) => l.filter((x) => x.counting).length) }));
    q('Q7', st.states.length === 3 && st.states.every((x) => x === 'done') && st.log.every((n) => n === 0), st);
    await ctx.close();
  }
  return r;
}
// the faults: [what the page's script says, what it is made to say, the check ids that must fail]
const MUTATIONS = [
  ['an item is watched only when 100% of it shows (a long group never does)', '{threshold:0}', '{threshold:1}', ['Q1', 'Q2']],
  ['a revealed item is never marked', 'it.setAttribute("data-mp-in","");', '', ['Q1', 'Q2', 'Q3']],
  ['the count has no end of its own (1.8 s timer)', 'setTimeout(done,1800);', '', ['Q6']],
  ['the ticker runs up to twice the real number', 'end*(1-Math.pow(1-p,3))', '2*end*(1-Math.pow(1-p,3))', ['Q5']],
  ['a section on the screen at the first scroll is armed too', 'if(!its.length||sec.getBoundingClientRect().top<w.innerHeight)return;', 'if(!its.length)return;', ['Q4']],
  ['the count does not stop when it reaches the number', 'if(p>=1){done();return}', '', ['Q5']],
  ['the cards are not among the items', '.cards>.card,', '', ['Q3']],
  ['a number on the first screen counts like the others', 'if(seen(el))st(el,"done");else{', 'if(false)st(el,"done");else{', ['Q7']],
];

async function main() {
  const server = http.createServer((req, res) => {
    const f = path.join(DIR, decodeURIComponent(req.url.split('?')[0]).replace(/^\//, '') || 'index.html');
    if (!f.startsWith(path.resolve(DIR)) || !fs.existsSync(f)) { res.writeHead(404); return res.end(); }
    res.writeHead(200, { 'content-type': TYPES[path.extname(f)] || 'application/octet-stream' });
    let body = fs.readFileSync(f);
    if (mutation.active && path.extname(f) === '.html') body = Buffer.from(body.toString('utf8').replace(mutation.active[0], mutation.active[1]));
    if (wholePage.active && path.extname(f) === '.html') body = Buffer.from(body.toString('utf8').replace('<head>', '<head><link rel="expect" href="#page-end" blocking="render">').replace('</body>', '<i id="page-end" hidden></i></body>'));
    res.end(body);
  }).listen(0);
  const base = 'http://127.0.0.1:' + server.address().port + '/';
  const browser = await chromium.launch();
  const out = { chromium: browser.version(), viewport: '1280x720' };

  // ---- A. the pack, motion allowed ----
  {
    const { ctx, page, errors } = await open(browser, base + 'pack.html');
    const A = out.pack = {};
    A.beforeFirstScroll = await page.evaluate(() => [...document.querySelectorAll('[data-stagger] [data-mp-i], .card')].map((e) => getComputedStyle(e).opacity));
    check('nothing is hidden before the visitor first scrolls', A.beforeFirstScroll.every((o) => o === '1'), A.beforeFirstScroll);
    // Ken Burns: scale grows with time; GSAP's transform on the same <img> is untouched (parallax needs it)
    const kb = async () => page.evaluate(() => { const i = document.querySelector('.hero-bg .hero-img'); const c = getComputedStyle(i); return { scale: c.scale, transform: c.transform, t: Math.round(performance.now()) }; });
    A.kenBurns = [await kb()]; await page.waitForTimeout(4000); A.kenBurns.push(await kb()); await page.waitForTimeout(8000); A.kenBurns.push(await kb());
    const sc = A.kenBurns.map((k) => parseFloat(k.scale));
    check('Ken Burns: the hero picture zooms slowly (scale 1 -> up to 1.08, growing over 12 s)', sc[0] >= 1 && sc[2] > sc[1] && sc[1] > sc[0] && sc[2] <= 1.0801, A.kenBurns);
    A.kenBurnsAnimations = await page.evaluate(() => document.getAnimations().filter((a) => a.animationName === 'mp-kb').map((a) => ({ target: a.effect.target.className, duration: a.effect.getTiming().duration })));
    check('Ken Burns runs on the existing hero picture only (one animation, on .hero-img)', A.kenBurnsAnimations.length === 1 && /hero-img/.test(A.kenBurnsAnimations[0].target), A.kenBurnsAnimations);
    // a hidden page pauses it
    A.hidden = await page.evaluate(async () => {
      Object.defineProperty(document, 'hidden', { configurable: true, get: () => true });
      document.dispatchEvent(new Event('visibilitychange'));
      const i = document.querySelector('.hero-bg .hero-img');
      const r = { attr: document.documentElement.hasAttribute('data-mp-hidden'), playState: getComputedStyle(i).animationPlayState };
      delete document.hidden; document.dispatchEvent(new Event('visibilitychange'));
      r.after = { attr: document.documentElement.hasAttribute('data-mp-hidden'), playState: getComputedStyle(i).animationPlayState };
      return r;
    });
    check('Ken Burns pauses while the page is hidden and resumes after', A.hidden.attr && A.hidden.playState === 'paused' && !A.hidden.after.attr && A.hidden.after.playState === 'running', A.hidden);
    // buttons: hover, keyboard focus, press
    await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'instant' }));
    const btn = page.locator('.hero .btn-primary').first();
    A.btnRest = await css(page, '.hero .btn-primary', 'transform');
    await btn.hover(); await page.waitForTimeout(450);
    A.btnHover = await css(page, '.hero .btn-primary', 'transform');
    await page.mouse.move(5, 5); await page.waitForTimeout(450);
    A.btnAfterLeave = await css(page, '.hero .btn-primary', 'transform');
    check('button: rest = none, hover lifts 2px up, leaving puts it back', A.btnRest === 'none' && near(mat(A.btnHover)[5], -2, 0.05) && A.btnAfterLeave === 'none', [A.btnRest, A.btnHover, A.btnAfterLeave]);
    await page.evaluate(() => document.activeElement && document.activeElement.blur());
    let focused = null;
    for (let i = 0; i < 30 && !focused; i++) {
      await page.keyboard.press('Tab');
      focused = await page.evaluate(() => { const a = document.activeElement; return a && a.matches('.btn') && a.matches(':focus-visible') ? a.className : null; });
    }
    await page.waitForTimeout(450);
    A.btnFocus = await page.evaluate(() => getComputedStyle(document.activeElement).transform);
    check('button: a keyboard user (:focus-visible, no mouse) gets the same 2px lift', focused && near(mat(A.btnFocus)[5], -2, 0.05), { focused, transform: A.btnFocus });
    await page.mouse.move(5, 5); await page.evaluate(() => document.activeElement.blur());
    await btn.hover(); await page.mouse.down(); await page.waitForTimeout(450);
    A.btnActive = await css(page, '.hero .btn-primary', 'transform');
    await page.mouse.move(5, 5); await page.mouse.up();
    const m = mat(A.btnActive);
    check('button: pressed it scales to .98 and sits 1px low (transform only)', near(m[0], 0.98, 0.005) && near(m[3], 0.98, 0.005) && m[5] > 0, A.btnActive);
    // cards
    await jump(page, '.cards'); await page.waitForTimeout(1800);
    A.cardRest = await css(page, '.card', 'transform');
    await page.locator('.card').first().hover(); await page.waitForTimeout(500);
    A.cardHover = await css(page, '.card', 'transform');
    check('card: hover lifts 4px', A.cardRest === 'none' && near(mat(A.cardHover)[5], -4, 0.05), [A.cardRest, A.cardHover]);
    await page.mouse.move(5, 5);
    // stagger, from a fresh load so the first scroll arms it
    const p2 = await open(browser, base + 'pack.html');
    await p2.page.evaluate(() => window.scrollBy({ top: 1, behavior: 'instant' })); await p2.page.waitForTimeout(450);
    A.armed = await p2.page.evaluate(() => [...document.querySelectorAll('.cards>.card')].map((e) => ({ op: getComputedStyle(e).opacity, tr: getComputedStyle(e).transform })));
    check('stagger: after the first scroll the items still below the screen wait (opacity 0, 16px down)', A.armed.length >= 2 && A.armed.every((a) => a.op === '0' && near(mat(a.tr)[5], 16, 0.5)), A.armed);
    A.stagger = await p2.page.evaluate(() => new Promise((resolve) => {
      const items = [...document.querySelectorAll('.cards>.card')];
      const rows = [], t0 = performance.now();
      { const e = document.querySelector('.cards'), r = e.getBoundingClientRect(); window.scrollTo({ top: r.top + scrollY - (innerHeight - r.height) / 2, behavior: 'instant' }); }
      (function loop() { const t = Math.round(performance.now() - t0); rows.push({ t, op: items.map((e) => +parseFloat(getComputedStyle(e).opacity).toFixed(2)) }); if (t < 1500) requestAnimationFrame(loop); else resolve(rows); })();
    }));
    const at = (ms) => A.stagger.find((r) => r.t >= ms) || A.stagger[A.stagger.length - 1];
    A.staggerSamples = { t100: at(100), t200: at(200), t300: at(300), t1500: A.stagger[A.stagger.length - 1] };
    const last = A.stagger[A.stagger.length - 1].op;
    const firstFull = (i) => (A.stagger.find((r) => r.op[i] >= 0.99) || { t: Infinity }).t;
    check('stagger: every item ends at opacity 1', last.every((o) => o === 1), last);
    check('stagger: items arrive one after the other (item 0 is fully in before item 2)', firstFull(0) < firstFull(2) && firstFull(2) - firstFull(0) >= 60, [firstFull(0), firstFull(1), firstFull(2)]);
    A.delayAfter = await p2.page.evaluate(() => new Promise((r) => setTimeout(() => r([...document.querySelectorAll('.cards>.card')].map((e) => e.style.transitionDelay)), 1600)));
    check('stagger: the inline delay is removed after the reveal (hover is not delayed)', A.delayAfter.every((d) => d === ''), A.delayAfter);
    A.p2errors = p2.errors; await p2.ctx.close();
    // counters, from a fresh load, the strip scrolled into view
    const p3 = await open(browser, base + 'pack.html');
    await jump(p3.page, '.stats');
    await p3.page.waitForTimeout(3500);
    const log = await p3.page.evaluate(() => window.__mp.log);
    const wanted = await p3.page.evaluate(() => [...document.querySelectorAll('[data-count]')].map((e) => ({ end: +e.dataset.count, sfx: e.dataset.suffix || '', text: e.textContent })));
    A.counters = log.map((l, i) => ({ final: wanted[i].text, snapshots: l.length, firstText: l[0].text, countingTicks: l.filter((s) => s.counting).map((s) => s.tick),
      finalTexts: [...new Set(l.filter((s) => s.counting).map((s) => s.fin))], lastText: l[l.length - 1].text, lastCounting: l[l.length - 1].counting }));
    log.forEach((l, i) => {
      const w = wanted[i], counting = l.filter((s) => s.counting), nums = counting.map((s) => Number(String(s.tick).replace(/[^\d]/g, '')));
      check(`counter ${w.text}: the DOM text is the final number in EVERY sample, before, during and after the count (${l.length} samples)`, l.every((s) => s.text === w.text), l.filter((s) => s.text !== w.text).slice(0, 2));
      check(`counter ${w.text}: data-count-state goes idle -> counting -> done and ends done, with no ticker left`, l[0].state === 'idle' && counting.every((s) => s.state === 'counting') && l[l.length - 1].state === 'done' && l[l.length - 1].tick === null && !l[l.length - 1].counting, l.map((s) => s.state).filter((x, k, a) => a.indexOf(x) === k));
      check(`counter ${w.text}: counts up from 0 and never passes the real number`, nums.length >= Math.min(5, w.end) && nums[0] === 0 && nums.every((n, k) => k === 0 || n >= nums[k - 1]) && nums.every((n) => n <= w.end), nums);
      check(`counter ${w.text}: the real text stays in .mp-final while counting`, counting.length > 0 && counting.every((s) => s.fin === w.text), counting.length);
    });
    const years = await p3.page.evaluate(() => [...document.querySelectorAll('.stat dd:not([data-count])')].map((e) => e.textContent));
    check('a year (2008) is not counted', years.includes('2008'), years);
    A.p3errors = p3.errors; A.cls = await p3.page.evaluate(() => window.__mp.cls); await p3.ctx.close();
    A.errors = errors; check('no console errors or warnings (pack page)', errors.length === 0 && A.p2errors.length === 0 && A.p3errors.length === 0, [errors, A.p2errors, A.p3errors]);
    A.bodyText = await page.evaluate(() => document.body.innerText); await ctx.close();
  }

  // ---- control: the same page without the pack ----
  wholePage.active = true;
  {
    const { ctx, page, errors } = await open(browser, base + 'plain.html');
    const P = out.plain = {};
    await settle(page);
    P.cls = await page.evaluate(() => window.__mp.cls); P.bodyText = await page.evaluate(() => document.body.innerText);
    P.heroScale = await css(page, '.hero-bg .hero-img', 'scale'); P.cardHover = null;
    await page.locator('.card').first().hover(); await page.waitForTimeout(500); P.cardHover = await css(page, '.card', 'transform');
    P.errors = errors; await ctx.close();
    check('control (no pack): no Ken Burns, no card lift', P.heroScale === 'none' && P.cardHover === 'none', [P.heroScale, P.cardHover]);
    check('control (no pack): no console errors', errors.length === 0, errors);
    // the text of the pack page after everything settled is the text of the control
    const pack2 = await open(browser, base + 'pack.html');
    await settle(pack2.page);
    const txt = await pack2.page.evaluate(() => document.body.innerText);
    out.textEqualAfterSettle = txt === P.bodyText;
    if (txt !== P.bodyText) { const a = txt.split('\n'), b = P.bodyText.split('\n'); out.textDiff = { packOnly: a.filter((x) => !b.includes(x)).slice(0, 8), plainOnly: b.filter((x) => !a.includes(x)).slice(0, 8) }; }
    check('the visible text of the pack page, once settled, is the control page\'s text exactly', txt === P.bodyText, out.textDiff || { chars: txt.length });
    out.layoutShift = { pack: await pack2.page.evaluate(() => window.__mp.cls), plain: P.cls };
    check('no layout shift from the pack (CLS 0 and not above the control)', out.layoutShift.pack <= out.layoutShift.plain + 0.001 && out.layoutShift.pack < 0.01, out.layoutShift);
    check('no layout shift at all, on the pack page or on the control (exactly 0)', out.layoutShift.pack === 0 && out.layoutShift.plain === 0, out.layoutShift);
    await pack2.ctx.close();
    // 0 proves nothing unless the measurement can see a shift: 40 px pushed in above the pack page's content after the first paint must be counted
    mutation.active = ['</body>', '<script>setTimeout(function(){var d=document.createElement("div");d.style.height="40px";document.body.prepend(d)},1000)</script></body>'];
    const shifted = await open(browser, base + 'pack.html');
    await shifted.page.waitForTimeout(2500);
    mutation.active = null;
    out.layoutShift.planted = await shifted.page.evaluate(() => window.__mp.cls);
    check('planted fault: 40 px pushed in above the content -> the layout-shift measurement must see it', out.layoutShift.planted > 0.01, out.layoutShift.planted);
    await shifted.ctx.close();
    wholePage.active = false;
  }

  // ---- A2. a number on the first screen is done at once and never counts; visual_qa's own audit sees the same page as without the pack ----
  {
    const auditSrc = fs.readFileSync(path.join(DIR, 'audit.js'), 'utf8');
    const runAudit = async (url, tall) => {
      const { ctx, page, errors } = await open(browser, url, tall ? { viewport: { width: 1280, height: 1500 } } : {});
      await page.waitForTimeout(1200);                                  // visual_qa's own wait before it audits and photographs
      const audit = await page.evaluate(`(${auditSrc.trim()})(false)`);
      const log = await page.evaluate(() => window.__mp.log);
      const states = await page.evaluate(() => [...document.querySelectorAll('[data-count]')].map((e) => e.getAttribute('data-count-state')));
      const text = await page.evaluate(() => [...document.querySelectorAll('.stat dd')].map((e) => e.textContent));
      const lcp = await page.evaluate(() => window.__mp.lcp);
      await ctx.close();
      return { findings: (audit.findings || []).map((f) => f.kind + ':' + f.at), keys: Object.keys(audit), log, states, text, lcp, errors };
    };
    const tallPack = await runAudit(base + 'pack.html', true);
    out.firstScreen = { states: tallPack.states, text: tallPack.text, countingSamples: tallPack.log.reduce((n, l) => n + l.filter((s) => s.counting).length, 0) };
    check('a number on the first screen (no scroll) is state done at once, never counts, and its text is final', tallPack.states.length === 4 || tallPack.states.length === 3 ? tallPack.states.every((x) => x === 'done') && out.firstScreen.countingSamples === 0 && tallPack.text.join('|') === '1,500|3|98%|2008' : false, out.firstScreen);
    const audPack = await runAudit(base + 'pack.html', false), audPlain = await runAudit(base + 'plain.html', false);
    out.visualQaAudit = { pack: audPack.findings, plain: audPlain.findings, packText: audPack.text, packStates: audPack.states };
    check('visual_qa audit at its own moment (load + 1200 ms, no scroll): the pack page reports the same findings as the page without it', JSON.stringify(audPack.findings) === JSON.stringify(audPlain.findings), out.visualQaAudit);
    check('visual_qa audit moment: every number is read as its final text', audPack.text.join('|') === '1,500|3|98%|2008', audPack.text);
    // Chromium sometimes reports no entry for a picture that arrives just after the first paint (2026-12-27: 10 of 520 loads on a loaded machine, with
    // the pack and without it; it failed the job of #1026). Only a load whose largest paint is not the hero picture is made again, three loads at most.
    // The price: a fault of the pack that hides the picture in only some of the loads can pass here; one load could not tell it from the lost entry.
    const heroIsLargest = (l) => !!l && l.el === 'IMG.hero-img';
    const largest = async (url, first) => { const loads = [first]; while (!heroIsLargest(loads[loads.length - 1]) && loads.length < 3) loads.push((await runAudit(url, false)).lcp); return loads; };
    const sameHero = (x, y) => { const l = x[x.length - 1], m = y[y.length - 1]; return heroIsLargest(l) && heroIsLargest(m) && l.size === m.size; };
    const packLoads = await largest(base + 'pack.html', audPack.lcp), plainLoads = await largest(base + 'plain.html', audPlain.lcp);
    out.lcpLoads = { pack: packLoads, plain: plainLoads };
    check('LCP: the hero picture is the largest paint of both pages, at the same size, within three loads', sameHero(packLoads, plainLoads), out.lcpLoads);
    audPack.lcp = packLoads[packLoads.length - 1]; audPlain.lcp = plainLoads[plainLoads.length - 1];
    // loading again must not hide a fault of the page: a picture that is never painted fails after three loads, one of another size fails at once,
    // and one lost entry is forgiven
    const style = (css) => ['</head>', `<style>${css}</style></head>`];
    out.lcpPlanted = {};
    mutation.active = style('.hero-bg .hero-img{opacity:0 !important}');
    const lost = (await runAudit(base + 'pack.html', false)).lcp, never = out.lcpPlanted.never = await largest(base + 'pack.html', lost);
    mutation.active = style('.hero-bg .hero-img{width:50% !important}');
    const smaller = out.lcpPlanted.smaller = await largest(base + 'pack.html', (await runAudit(base + 'pack.html', false)).lcp);
    mutation.active = null;
    const once = out.lcpPlanted.once = await largest(base + 'pack.html', lost);
    check('planted fault: the hero picture is never painted -> LCP must fail after three loads', never.length === 3 && !sameHero(never, plainLoads) && !sameHero(never, never), never);   // missing on both pages alike fails too
    check('planted fault: the hero picture is painted at another size -> LCP must fail', heroIsLargest(smaller[smaller.length - 1]) && !sameHero(smaller, plainLoads), smaller);
    check('one load without the entry of the picture is made again and passes', !heroIsLargest(once[0]) && once.length > 1 && sameHero(once, plainLoads), once);
    out.lcp = { pack: audPack.lcp, plain: audPlain.lcp };
    check('LCP: the same element and size with and without the pack (the zoom does not change what is painted largest)', audPack.lcp && audPlain.lcp && audPack.lcp.el === audPlain.lcp.el && audPack.lcp.size === audPlain.lcp.size, out.lcp);
    // the zoom stays inside its clipping box: the box never moves or resizes, and it clips (overflow hidden + clip-path)
    const { ctx, page } = await open(browser, base + 'pack.html');
    const box = () => page.evaluate(() => { const i = document.querySelector('.hero-bg .hero-img'), b = i.parentElement, r = b.getBoundingClientRect(), c = getComputedStyle(b); return { x: r.x, y: r.y, w: r.width, h: r.height, overflow: c.overflow, clip: c.clipPath, scale: getComputedStyle(i).scale }; });
    const b0 = await box(); await page.waitForTimeout(9000); const b1 = await box();
    out.zoomBox = { b0, b1 };
    check('Ken Burns stays inside its box: the box has overflow hidden and a clip-path, and does not move or resize while the picture zooms', b0.overflow === 'hidden' && /inset/.test(b0.clip) && b0.x === b1.x && b0.y === b1.y && b0.w === b1.w && b0.h === b1.h && parseFloat(b1.scale) > parseFloat(b0.scale), out.zoomBox);
    await ctx.close();
  }

  // ---- B. reduced motion ----
  {
    const { ctx, page, errors } = await open(browser, base + 'pack.html', { reducedMotion: 'reduce' });
    const R = out.reducedMotion = {};
    await page.waitForTimeout(500);
    R.animations = await page.evaluate(() => document.getAnimations().map((a) => a.animationName || a.transitionProperty || 'x'));
    check('reduced motion: no CSS animation runs at all (document.getAnimations() is empty)', R.animations.length === 0, R.animations);
    R.heroScale = await css(page, '.hero-bg .hero-img', 'scale');
    check('reduced motion: the hero picture is not scaled', R.heroScale === 'none', R.heroScale);
    await page.locator('.hero .btn-primary').first().hover(); await page.waitForTimeout(450);
    R.btnHover = await css(page, '.hero .btn-primary', 'transform'); await page.mouse.move(5, 5);
    await jump(page, '.stats'); await page.waitForTimeout(300);
    await page.locator('.card').first().hover(); await page.waitForTimeout(450);
    R.cardHover = await css(page, '.card', 'transform');
    check('reduced motion: no lift on buttons and cards', R.btnHover === 'none' && R.cardHover === 'none', [R.btnHover, R.cardHover]);
    await page.evaluate(() => window.scrollBy({ top: 1, behavior: 'instant' })); await page.waitForTimeout(300);
    R.stagger = await page.evaluate(() => ({ armed: document.querySelectorAll('[data-mp-armed]').length, ops: [...document.querySelectorAll('[data-stagger] [data-mp-i], .card')].map((e) => getComputedStyle(e).opacity) }));
    check('reduced motion: nothing is armed or hidden', R.stagger.armed === 0 && R.stagger.ops.every((o) => o === '1'), R.stagger);
    await jump(page, '.stats'); await page.waitForTimeout(2500);
    const log = await page.evaluate(() => window.__mp.log);
    R.counterSnapshots = log.map((l) => l.length);
    check('reduced motion: the numbers never change (one snapshot each, no ticker, no .mp-final)', log.every((l) => l.length === 1 && !l[0].counting && l[0].tick === null && l[0].fin === null), log.map((l) => l[0]));
    R.hiddenAttr = await page.evaluate(() => document.documentElement.hasAttribute('data-mp-hidden'));
    R.cls = await page.evaluate(() => window.__mp.cls);
    check('reduced motion: no layout shift, no console errors', R.cls < 0.01 && errors.length === 0, [R.cls, errors]);
    await ctx.close();
  }

  // ---- C. no JavaScript ----
  {
    const { ctx, page } = await open(browser, base + 'pack.html', { javaScriptEnabled: false });
    const J = out.noJavaScript = {};
    J.texts = await page.evaluate(() => [...document.querySelectorAll('.stat dd')].map((e) => ({ text: e.textContent, count: e.dataset.count || null, op: getComputedStyle(e).opacity, vis: getComputedStyle(e).visibility })));
    check('no JavaScript: every number is in the HTML, visible, with its final text', J.texts.length === 4 && J.texts.every((t) => t.text && t.op === '1' && t.vis === 'visible') && J.texts.map((t) => t.text).join('|') === '1,500|3|98%|2008', J.texts);
    J.items = await page.evaluate(() => [...document.querySelectorAll('.card, [data-stagger] > .wrap > *')].map((e) => getComputedStyle(e).opacity));
    check('no JavaScript: every item shows (opacity 1)', J.items.length > 0 && J.items.every((o) => o === '1'), J.items);
    await ctx.close();
  }

  // ---- D. no hero picture, no Ken Burns ----
  {
    const { ctx, page } = await open(browser, base + 'pack-nopic.html');
    const N = out.noPicture = {};
    N.animations = await page.evaluate(() => document.getAnimations().map((a) => a.animationName || a.transitionProperty));
    N.rule = await page.evaluate(() => [...document.querySelectorAll('style')].some((t) => /mp-kb/.test(t.textContent)));
    check('no hero picture: no Ken Burns animation and no rule for it in the page', !N.animations.includes('mp-kb') && N.rule === false, N);
    await ctx.close();
  }

  // ---- E. the checks of the tall menu, the counters and the arming, then the same checks against eight planted faults ----
  {
    const clean = await quick(browser, base);
    clean.forEach((c) => check(`quick ${c.id}: ${c.id === 'Q1' ? 'a menu of 120 dishes on a 390x844 phone ends fully visible' : c.id === 'Q2' ? 'the same on a 360x640 phone' : c.id === 'Q3' ? 'cards wait after the first scroll and all arrive' : c.id === 'Q4' ? 'a section on the screen at the first scroll is never armed' : c.id === 'Q5' ? 'counters: text always final, ticker never past the number, over in 1.4 s' : c.id === 'Q6' ? 'a browser with no frames: the count still ends on the real number' : 'a first-screen number is done at once'}`, c.ok, c.detail));
    out.quick = clean;
    const html = fs.readFileSync(path.join(DIR, 'pack.html'), 'utf8') + fs.readFileSync(path.join(DIR, 'menu-pack.html'), 'utf8');
    out.planted = [];
    for (const [what, oldText, newText, mustFail] of MUTATIONS) {
      const n = html.split(oldText).length - 1;
      const onePage = (t) => t.split(oldText).length - 1;
      const eachOnce = [fs.readFileSync(path.join(DIR, 'pack.html'), 'utf8'), fs.readFileSync(path.join(DIR, 'menu-pack.html'), 'utf8')].every((t) => onePage(t) === 1);
      mutation.active = [oldText, newText];
      const res = await quick(browser, base, mustFail);
      mutation.active = null;
      const failed = res.filter((c) => !c.ok).map((c) => c.id);
      out.planted.push({ what, failed });
      check(`planted fault: ${what} -> ${mustFail.join(', ')} must fail`, eachOnce && mustFail.every((id) => failed.includes(id)), { occurrences: n, failed });
    }
  }

  await browser.close(); server.close();
  out.checks = checks; out.failed = checks.filter((c) => !c.ok).map((c) => c.name);
  delete out.pack.bodyText; delete out.plain.bodyText;
  console.log(JSON.stringify(out, null, 1));
  process.exit(out.failed.length ? 1 : 0);
}
main().catch((e) => { console.error(e); process.exit(2); });
