/* The owner's live hero video in a real Chromium (OMNI_SITE_VIDEO=owner, warehouse 137/153; the CI step "node tests/site_video_browser.cjs" of v24-ci.yml's
   browser-tests job). It writes the pages itself (scripts/site_video_pages.py), serves them with Range support (the answer a real server gives a
   <video>), counts every request for an .mp4 and prints one JSON document; it exits 1 when any check fails. Checks, each in the browser:
     phone 390 x 844            the video is fetched and plays (currentTime advances), the button is shown and pauses it and plays it again
     phone 390, Save-Data       the picture only: no .mp4 request, no source, no button
     phone 390, reduced motion  the picture only: no .mp4 request, no button
     phone 390, #660's variant  (no phone mark) still waits for 768 px: no .mp4 request
     1440 x 900                 plays
     text                       the headline is inside the viewport and the topmost element at its centre belongs to the text card, not to the video
   Then it PLANTS two faults in the page the browser loads (the page's script back at the 768 px gate; the Save-Data condition removed) and requires
   the check that names each fault to fail. Run one browser test at a time (flock /tmp/browser.lock).
   Not covered, said plainly: WebKit/Safari and a real iPhone (only Chromium runs; Range/206 of an iPhone is S5 of WAREHOUSE.md), the real Google file
   (the video here is the 88 KB synthetic fixture of tests/fixtures/hero_video: the SIZE of a real clip is measured by scripts/site_video_size.py). */
const http = require('http'), fs = require('fs'), path = require('path'), os = require('os'), cp = require('child_process');
const { chromium } = require('playwright');
const ROOT = path.resolve(__dirname, '..');
let DIR = process.argv[2];
if (!DIR) {
  DIR = fs.mkdtempSync(path.join(os.tmpdir(), 'site-video-'));
  const r = cp.spawnSync('python3', [path.join(ROOT, 'scripts', 'site_video_pages.py'), DIR], { cwd: ROOT, encoding: 'utf8' });
  if (r.status !== 0) { console.error(r.stderr || r.stdout); process.exit(2); }
}
DIR = path.resolve(DIR);
const TYPES = { '.html': 'text/html; charset=utf-8', '.jpg': 'image/jpeg', '.mp4': 'video/mp4', '.css': 'text/css', '.js': 'application/javascript' };
const checks = [], requests = [];
const mutation = { active: null };
const check = (name, ok, detail) => checks.push({ name, ok: !!ok, detail });

const server = http.createServer((req, res) => {
  const url = decodeURIComponent(req.url.split('?')[0]);
  const file = path.join(DIR, url === '/' ? 'phones.html' : url);
  if (!file.startsWith(DIR) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) { res.writeHead(404); return res.end(); }
  let body = fs.readFileSync(file);
  const type = TYPES[path.extname(file)] || 'application/octet-stream';
  if (type.startsWith('text/html') && mutation.active) body = Buffer.from(body.toString('utf8').replace(mutation.active[0], mutation.active[1]));
  if (file.endsWith('.mp4')) requests.push({ url, range: req.headers.range || null });
  const m = /^bytes=(\d*)-(\d*)$/.exec(req.headers.range || '');
  if (m && file.endsWith('.mp4')) {
    const start = m[1] === '' ? 0 : +m[1], end = m[2] === '' ? body.length - 1 : Math.min(+m[2], body.length - 1);
    res.writeHead(206, { 'Content-Type': type, 'Accept-Ranges': 'bytes', 'Content-Range': `bytes ${start}-${end}/${body.length}`, 'Content-Length': end - start + 1 });
    return res.end(body.subarray(start, end + 1));
  }
  res.writeHead(200, { 'Content-Type': type, 'Content-Length': body.length, 'Accept-Ranges': 'bytes' });
  res.end(body);
});

const SAVE_DATA = () => { Object.defineProperty(navigator, 'connection', { value: { saveData: true }, configurable: true }); };
const state = (page) => page.evaluate(() => {
  const v = document.querySelector('video[data-hero-video]'), b = document.querySelector('.hero-video-toggle'), s = v && v.querySelector('source');
  return { err: v && v.error ? v.error.code + ':' + v.error.message : null, has: !!v, src: s ? (s.getAttribute('src') || '') : '', t: v ? v.currentTime : -1, paused: v ? v.paused : null, btnHidden: b ? b.hidden : null,
           label: b ? b.getAttribute('aria-label') : null, ready: v ? v.readyState : -1 };
});

async function open(browser, base, name, opts = {}, init = null) {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, locale: 'he-IL', ...opts });
  const page = await ctx.newPage();
  if (init) await page.addInitScript(init);
  requests.length = 0;
  await page.goto(`${base}/${name}`, { waitUntil: 'load' });
  return { ctx, page };
}

async function runChecks(browser, base, label) {
  const out = [];
  const add = (n, ok, d) => out.push({ name: `${label}: ${n}`, ok: !!ok, detail: d });
  // a phone
  let { ctx, page } = await open(browser, base, 'phones.html', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  await page.waitForFunction(() => { const v = document.querySelector('video[data-hero-video]'); return v && v.currentTime > 0.2; }, null, { timeout: 8000 }).catch(() => {});
  let s = await state(page);
  add('phone 390 plays the video (the 9:16 file, held upright)', s.has && s.src.endsWith('148ai-video-2.mp4') && requests.every((r) => r.url.endsWith('148ai-video-2.mp4')) && s.t > 0.2 && !s.paused && requests.length >= 1, { ...s, mp4_requests: requests.length, ranges: requests.map((r) => r.range) });
  add('phone 390 shows the pause button', s.btnHidden === false, s.label);
  const press = () => page.click('.hero-video-toggle', { timeout: 3000 }).catch((e) => 'not clickable: ' + String(e.message).split('\n')[0]);
  const pressed = await press();
  const before = await state(page);
  await page.waitForTimeout(400);
  const after = await state(page);
  add('the button pauses it', before.paused === true && after.t === before.t && after.label !== s.label, { label_before: s.label, label_after: after.label, pressed });
  const pressed2 = await press();
  await page.waitForTimeout(700);
  const again = await state(page);
  add('and plays it again', again.paused === false && again.t > after.t, { t_paused: after.t, t_playing: again.t, pressed2 });
  // the text above the video
  await page.evaluate(() => window.scrollTo(0, 0));
  const text = await page.evaluate(() => {
    const h = document.querySelector('#hero-title') || document.querySelector('h1'), r = h.getBoundingClientRect();
    const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    return { inView: r.top >= 0 && r.bottom <= innerHeight && r.left >= 0 && r.right <= innerWidth, topIsText: !!top && (top === h || h.contains(top) || top.closest('.hero-copy') !== null),
             topTag: top ? top.tagName + '.' + top.className : null, scrim: (document.querySelector('.hero-scrim') ? getComputedStyle(document.querySelector('.hero-scrim')).opacity : null) };
  });
  add('the headline is in view and above the video', text.inView && text.topIsText && text.scrim !== null && +text.scrim > 0, text);
  await ctx.close();
  // Save-Data
  ({ ctx, page } = await open(browser, base, 'phones.html', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true }, SAVE_DATA));
  await page.waitForTimeout(1200);
  s = await state(page);
  add('Save-Data keeps the picture: no request, no source, no button', requests.length === 0 && s.src === '' && s.btnHidden === true, { ...s, mp4_requests: requests.length });
  await ctx.close();
  // reduced motion
  ({ ctx, page } = await open(browser, base, 'phones.html', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, reducedMotion: 'reduce' }));
  await page.waitForTimeout(1200);
  s = await state(page);
  add('reduced motion keeps the picture: no request, no source, no button', requests.length === 0 && s.src === '' && s.btnHidden === true, { ...s, mp4_requests: requests.length });
  await ctx.close();
  // the variant of #660
  ({ ctx, page } = await open(browser, base, 'wide-only.html', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true }));
  await page.waitForTimeout(1200);
  s = await state(page);
  add('the video of #660 (no phone mark) still waits for 768 px', requests.length === 0 && s.src === '', { mp4_requests: requests.length });
  await ctx.close();
  // a phone held on its side is wide: the 16:9 file
  ({ ctx, page } = await open(browser, base, 'phones.html', { viewport: { width: 700, height: 390 }, isMobile: true, hasTouch: true }));
  await page.waitForFunction(() => { const v = document.querySelector('video[data-hero-video]'); return v && v.currentTime > 0.2; }, null, { timeout: 8000 }).catch(() => {});
  s = await state(page);
  add('a phone on its side (700 x 390) plays the 16:9 file', s.t > 0.2 && s.src.endsWith('148ai-video-1.mp4'), s);
  await ctx.close();
  // wide screen
  ({ ctx, page } = await open(browser, base, 'phones.html', { viewport: { width: 1440, height: 900 } }));
  await page.waitForFunction(() => { const v = document.querySelector('video[data-hero-video]'); return v && v.currentTime > 0.2; }, null, { timeout: 8000 }).catch(() => {});
  s = await state(page);
  add('1440 plays too, with the 16:9 file', s.t > 0.2 && !s.paused && s.src.endsWith('148ai-video-1.mp4') && requests.every((r) => r.url.endsWith('148ai-video-1.mp4')), { ...s, mp4_requests: requests.map((r) => r.url) });
  await ctx.close();
  return out;
}

const MUTATIONS = [
  // [name of the fault, the text in the page's script, what it becomes, the check that must fail]
  ['the 768 px gate is back on the phone page', 'var m=function(q){return window.matchMedia(q).matches;},c=navigator.connection;if(',
   'var m=function(q){return window.matchMedia(q).matches;},c=navigator.connection;if(!m("(min-width: 768px)")||', 'phone 390 plays the video (the 9:16 file, held upright)'],
  ['the Save-Data condition is removed', '||(c&&c.saveData))return', ')return', 'Save-Data keeps the picture: no request, no source, no button'],
];

(async () => {
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  const base = `http://127.0.0.1:${server.address().port}`;
  const browser = await chromium.launch();
  try {
    for (const r of await runChecks(browser, base, 'page')) checks.push(r);
    for (const [fault, from, to, must] of MUTATIONS) {
      const html = fs.readFileSync(path.join(DIR, 'phones.html'), 'utf8');
      if (html.split(from).length !== 2) { check(`planted fault "${fault}" applies once`, false, from); continue; }
      mutation.active = [from, to];
      const res = await runChecks(browser, base, `fault(${fault})`);
      mutation.active = null;
      const hit = res.find((c) => c.name.endsWith(must));
      check(`planted fault "${fault}" makes "${must}" fail`, hit && !hit.ok, hit ? hit.detail : 'check not found');
    }
  } finally { await browser.close(); server.close(); }
  const real = checks.filter((c) => !c.name.startsWith('fault('));
  const failed = real.filter((c) => !c.ok);
  console.log(JSON.stringify({ ok: failed.length === 0, total: real.length, failed: failed.map((c) => c.name), checks: real }, null, 1));
  process.exit(failed.length ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
