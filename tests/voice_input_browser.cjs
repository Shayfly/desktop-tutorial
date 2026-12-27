/* The microphone beside the chat box (the owner, 2026-12-23), in real Chromium on a phone-sized screen.
 *
 * The one double is the browser's speech recognition itself (no microphone and no speech service exist in CI); the
 * page, app.js, app.css and index.html are the real files. What Safari on an iPhone really does is NOT tested here.
 *
 * Each check runs on the real files and must hold, then on a copy with its fault and must FAIL.
 */
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const ROOT = path.join(__dirname, '..');
const read = f => fs.readFileSync(path.join(ROOT, 'omni_prod/assets', f), 'utf8');
const browserOptions = process.env.CHROMIUM_PATH
  ? { executablePath: process.env.CHROMIUM_PATH, args: ['--no-sandbox', '--disable-gpu'] } : {};

const FAULTS = [
  { id: 'button_without_recognition', check: 'noRecognition',
    js: ['$(\'micBtn\').hidden = !voiceApi() && !voiceRecords();', '$(\'micBtn\').hidden = false;'] },
  { id: 'always_hebrew', check: 'language',
    js: ["rec.lang = VOICE_LANGS[S.lang] || VOICE_LANGS.he;", "rec.lang = VOICE_LANGS.he;"] },
  { id: 'sends_by_itself', check: 'dictate', js: ['voiceWrite(session, event.results);', "voiceWrite(session, event.results); $('chatForm').requestSubmit();"] },
  { id: 'typed_text_replaced', check: 'dictate', js: ['const text = voiceJoin(session.base, heard);', 'const text = heard;'] },
  { id: 'ios_cumulative_doubled', check: 'cumulative', js: ['if (all && part.startsWith(`${all} `)) all = part;', 'if (false) all = part;'] },
  { id: 'refusal_is_silent', check: 'errors', js: ['voiceShow(false, key, { failed: true, act });', ''] },
  { id: 'throwing_start_is_silent', check: 'startThrows', js: ["voiceFail(session, 'voiceErrStart');\n    return;", 'voiceEnd(session);\n    return;'] },
  { id: 'no_watchdog', check: 'hang', js: ['if (session.listening) session.timer = setTimeout(', 'if (session.listening) session.timer = 0 && setTimeout('] },
  { id: 'typing_overwritten', check: 'editWins', js: ['    voiceReplaced();                 // the person\'s own edit wins\n', ''] },
  { id: 'late_words_after_send', check: 'slowCreate', js: ['  voiceDrop();                        // the text to send is taken: nothing heard after this may land in the box\n', ''] },
  { id: 'late_words_during_upload', check: 'slowUpload', js: ['  voiceDrop();                        // the text to send is taken: nothing heard after this may land in the box\n', ''] },
  { id: 'mic_open_during_upload', check: 'slowUpload', js: [' || S.uploading', ''] },
  { id: 'upload_leaves_mic_shut', check: 'slowUpload', js: ['finally { S.uploading = false; }', ''] },
  { id: 'records_while_hidden', check: 'hidden', js: ["if (document.visibilityState === 'hidden') voiceStop();", ''] },
  { id: 'draft_lost_on_reload', check: 'reload', js: ["$('chatInput').value = voiceDraftFor(S.projectId); autoGrow();", ''] },
  { id: 'no_privacy_line', check: 'privacy', js: ["if (!seen) $('voiceNote').hidden = false;", 'void 0;'] },
  { id: 'limit_ignored', check: 'limit', js: ['const cut = [...text].length > max;', 'const cut = false;'] },
  { id: 'mic_open_while_sending', check: 'whileSending', js: ['chatBusy || S.creatingProject', 'S.creatingProject'] },
  { id: 'sending_draft_restored', check: 'backInFlight', js: [' && !voiceSending(S.projectId)', ''] },
  { id: 'guided_keeps_draft', check: 'guided', js: ['voiceDrop(); voiceForget();      // the guided questions took the words', 'voiceDrop();'] },
  { id: 'draft_not_refiled', check: 'newConversation', js: ['voiceStore(kept.text, S.projectId);', 'void 0;'] },
  { id: 'chip_leaves_session', check: 'chip', js: ["$('chatInput').focus();\n          voiceReplaced();\n", "$('chatInput').focus();\n"] },
  { id: 'lines_behind_window', check: 'expandedLines', js: ['form.append(...lines)', 'void 0'] },
  { id: 'empty_result_erases', check: 'emptyResult', js: ['if (!heard) return;', ''] },
  { id: 'words_cross_projects', check: 'otherProject', js: ['if (session.project !== S.projectId) { voiceDrop(); return; }', ''] },
  { id: 'expiry_deletes_draft', check: 'signedOut', js: ["  voiceDrop(); $('voiceNote')", "  voiceDrop(); voiceForget(); $('voiceNote')"] },
  { id: 'logout_keeps_draft', check: 'signedOut', js: ['  voiceForget();                   // signing out by choice leaves nothing here\n', ''] },
  { id: 'text_squeezed', check: 'size', css: '\n.composer #chatInput{flex:0 1 140px!important;width:140px!important}' },
  { id: 'line_under_the_box', check: 'seenOnPhone', css: '\n.composer #voiceBar{position:absolute;top:700px}' },
  { id: 'line_pushes_buttons_off', check: 'seenOnPhone', css: '\n.composer.composer.composer:has(#voiceBar) #chatInput{min-height:120px!important}' },
  { id: 'answer_names_no_way', check: 'seenOnPhone', js: ['ואז על המיקרופון שבמקלדת של האייפון', 'ואז נסו שוב'] },
  { id: 'records_with_flag_off', check: 'flagOff', js: ['Boolean(S.me && S.me.voice && window.MediaRecorder', 'Boolean(window.MediaRecorder'] },
  { id: 'wrong_format', check: 'record', js: ['VOICE_TYPES.find(x => MediaRecorder.isTypeSupported(x))', 'VOICE_TYPES[0]'] },
  { id: 'recording_sent_as_message', check: 'record', js: ["  voiceShow(false, 'voiceDone');\n", "  voiceShow(false, 'voiceDone'); $('chatForm').requestSubmit();\n"] },
  { id: 'old_privacy_line', check: 'record', js: ["voiceNoteOnce('voicePrivacyServer',", "voiceNoteOnce('voicePrivacy',"] },
  { id: 'microphone_left_open', check: 'record', js: ['session.stream.getTracks().forEach(track => track.stop());', 'void 0;'] },
  { id: 'recording_lost_on_failure', check: 'sendAgain', js: ['if (final) session.audio = null;', 'session.audio = null;'] },
  { id: 'dropped_request_is_final', check: 'dropped', js: ['err.status !== 0 || attempt >= 2', 'true'] },
  { id: 'no_length_bound', check: 'bound', js: ["if (mine() && session.listening) voiceRecordStop(session, 'voiceBound');", ''] },
  { id: 'size_ignored', check: 'bound', js: ['Math.min(limits.max_seconds, Math.floor(limits.max_bytes * 8 * 0.9 / bits))', 'limits.max_seconds'] },
  { id: 'words_over_an_edit', check: 'recordEdited', js: ["if ($('chatInput').value === session.base && !chatBusy) voicePut(session);", 'if (true) { $(\'chatInput\').value = session.base; voicePut(session); }'] },
  { id: 'typing_throws_recording_away', check: 'recordEdited', js: ['if (!voiceSession || !voiceSession.record) voiceDrop();', 'voiceDrop();'] },
  { id: 'words_in_another_project', check: 'recordOtherProject', js: ['  if (S.lastShownProject !== id) voiceDrop();', ''] },
  { id: 'send_drops_the_recording', check: 'sendWhileRecording', js: ['  if (voiceBusy()) { voiceStop(); return; }', '  '] },
  { id: 'refusal_of_microphone_silent', check: 'recordDenied', js: ["if (mine()) voiceFail(session, VOICE_MIC_ERRORS[e && e.name] || 'voiceErrStart');", ''] },
  { id: 'send_loses_ready_words', check: 'sendKeepsWords', js: ['  if (voiceKept() && voiceSession.words) { if (!chatBusy) voicePut(voiceSession); return; }', '  '] },
  { id: 'microphone_loses_ready_words', check: 'micKeepsWords', js: ['    if (voiceSession.words) voicePut(voiceSession);\n', ''] },
  { id: 'message_loses_recording', check: 'sendKeepsRecording', js: ['S.voiceAside = null; voiceBack(kept);', 'S.voiceAside = null;'] },
  { id: 'recording_left_in_no_project', check: 'sendMakesProject', js: ['S.voiceAside.project = S.projectId;', 'void 0;'] },
  { id: 'cancel_does_nothing', check: 'cancel', js: ['if (s.sending) { voiceCancel(s); return; }', 'if (s.sending) return;'] },
  { id: 'cancelled_words_arrive', check: 'cancel', js: [' && session.run === run;', ';'] },
  { id: 'recorder_never_stops', check: 'recorderHangs', js: ["session.sending = false; voiceRelease(session); voiceFail(session, 'voiceErrLost');", ''] },
  { id: 'waits_three_times', check: 'noAnswer', js: ["if (err.detail === 'timeout') throw err;", ''] },
  { id: 'daily_named_as_project', check: 'dailyBudget', js: ["voice_cap_daily: 'voiceErrDay'", "voice_cap_daily: 'voiceErrCap'"] },
  { id: 'microphone_loses_recording', check: 'micKeepsRecording', js: ["    else if (!voiceSession.warned) {", '    else if (false) {'] },
  { id: 'recording_cannot_be_replaced', check: 'micKeepsRecording', js: ['voiceSession.warned = true;', ''] },
  { id: 'early_stop_is_silent', check: 'stoppedEarly', js: ["voiceDrop(); voiceShow(false, 'voiceErrEarly', { failed: true }); return;", 'voiceDrop(); return;'] },
  { id: 'typed_text_held_by_permission', check: 'sendWhileAsked', js: ['if (text && voiceBusy() && voiceSession.listening && !voiceSession.rec) voiceDrop();', ''] },
  { id: 'small_button', check: 'size', css: '\n.composer #micBtn{min-width:30px!important;min-height:30px!important;width:30px;height:30px}' },
];

// a double of the browser's recognition only: the test drives what "the browser heard"
const DOUBLE = mode => {
  window.__recs = [];
  class Rec {
    constructor() { this.started = this.stopped = this.aborted = false; window.__recs.push(this); }
    start() {
      if (mode === 'throws') throw new DOMException('x', 'InvalidStateError');
      this.started = true;
      if (mode !== 'hangs') setTimeout(() => this.onstart && this.onstart(), 0);
    }
    stop() { this.stopped = true; if (mode !== 'hangs') setTimeout(() => this.onend && this.onend(), 30); }
    abort() { this.aborted = true; setTimeout(() => this.onend && this.onend(), 30); }
  }
  window.SpeechRecognition = window.webkitSpeechRecognition = Rec;
  window.__say = (parts, i) => {
    const rec = window.__recs[i === undefined ? window.__recs.length - 1 : i];
    const results = parts.map(p => Object.assign([{ transcript: p[0] }], { isFinal: p[1] }));
    rec.onresult && rec.onresult({ resultIndex: 0, results });
  };
};

// doubles of the microphone and the recorder of a phone that records only audio/mp4; the page's own code does the rest
const RECORDER = opts => {
  window.__made = []; window.__tracks = [];
  Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: { getUserMedia: async () => {
    if (opts.asks) await new Promise(() => {});
    if (opts.denied) throw new DOMException('x', 'NotAllowedError');
    const track = { stopped: false, stop() { this.stopped = true; } }; window.__tracks.push(track);
    return { getTracks: () => [track] };
  } } });
  window.MediaRecorder = class {
    static isTypeSupported(x) { return x.startsWith('audio/mp4'); }
    constructor(stream, o) { this.state = 'inactive'; this.mimeType = o.mimeType; this.audioBitsPerSecond = opts.bits || o.audioBitsPerSecond; window.__made.push(this); }
    start() { this.state = 'recording'; }
    stop() { this.state = 'inactive'; if (opts.hangs) return; setTimeout(() => { this.ondataavailable({ data: new Blob(['spoken-' + window.__made.length]) }); this.onstop(); }, 10); }
  };
};
// the server's side of a recording: each answer is a string (the words), a status with a code, or 'drop'
const HELD = new WeakSet();                   // recordings whose answer the test still holds back
function voiceServer(...answers) {
  const got = [];
  return { got, api: async (p, req) => {
    if (p === '/api/v28/me') return { body: { id: 'u1', email: 'noa@example.test', voice: { max_seconds: 600, max_bytes: 4000000 } } };
    if (p !== '/api/v28/voice') return null;
    got.push({ url: req.url(), type: req.headers()['content-type'], body: req.postData() });
    const a = answers[Math.min(got.length, answers.length) - 1];
    if (a === 'drop') return { drop: true };
    if (a && a.wait) { HELD.add(req); await a.wait; HELD.delete(req); return { body: { text: a.text } }; }
    return typeof a === 'string' ? { body: { text: a } } : { status: a[0], body: { detail: { error: a[1] } } };
  } };
}

function served(fault) {
  let app = read('app.js'), css = read('app.css');
  if (fault && fault.css) css += fault.css;
  if (fault && fault.js) {
    if (app.split(fault.js[0]).length !== 2) throw new Error(`fault ${fault.id}: its text is not in app.js exactly once`);
    app = app.replace(fault.js[0], () => fault.js[1]);
  }
  return { app, css };
}

async function open(browser, files, { mode = 'ok', lang = 'he', api = null, recorder = null, origin = 'http://platform.test' } = {}) {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, serviceWorkers: 'block' });
  const page = await ctx.newPage();
  page.setDefaultTimeout(4000);
  page.sent = []; page.origin = origin;
  page.voiceOpen = new Set();
  page.on('request', r => { if (r.url().includes('/api/v28/voice')) page.voiceOpen.add(r); });
  for (const end of ['requestfinished', 'requestfailed']) page.on(end, r => page.voiceOpen.delete(r));
  await page.clock.install();
  await page.addInitScript(l => { try { localStorage.setItem('148ai_lang', l); } catch (e) { /* */ } }, lang);
  if (mode === 'none') await page.addInitScript(() => { delete window.webkitSpeechRecognition; delete window.SpeechRecognition;
    Object.defineProperty(window, 'webkitSpeechRecognition', { value: undefined }); Object.defineProperty(window, 'SpeechRecognition', { value: undefined }); });
  else await page.addInitScript(DOUBLE, mode);
  if (recorder) await page.addInitScript(RECORDER, recorder);
  await page.route('**/*', async route => {
    const req = route.request(), p = new URL(req.url()).pathname;
    const j = x => route.fulfill({ contentType: 'application/json', body: JSON.stringify(x) });
    if (p === '/fixture') return route.fulfill({ contentType: 'text/html', body: read('index.html') });
    if (p === '/assets/app.js') return route.fulfill({ contentType: 'application/javascript', body: files.app });
    if (p === '/assets/app.css') return route.fulfill({ contentType: 'text/css', body: files.css });
    if (p.startsWith('/assets/')) return route.fulfill({ path: path.join(ROOT, 'omni_prod', p) });
    const own = api && await api(p, req, page);      // a check's own answer for one route
    if (own && own.drop) return route.abort();
    if (own) return route.fulfill({ status: own.status || 200, contentType: 'application/json', body: JSON.stringify(own.body) });
    if (p === '/api/v28/me') return j({ id: 'u1', email: 'noa@example.test' });
    if (p === '/api/v28/m5/status') return j({ blockers: [] });
    if (p === '/api/v28/projects') return j({ projects: [{ id: 'p1', title: 'ShayFly' }] });
    if (/\/conversation$/.test(p) && req.method() === 'POST') { page.sent.push(req.postDataJSON().message); return j({ messages: [], turn: { actions: [] } }); }
    if (/\/conversation$/.test(p)) return j({ messages: [], turn: { actions: [] } });
    if (/\/builds\/latest$/.test(p)) return j({ build: null });
    if (p.startsWith('/api/')) return j({});
    return route.fulfill({ status: 404, body: '' });
  });
  await ready(page);
  return page;
}
async function ready(page) {
  await page.goto('about:blank');                  // a real reload: the same #link alone would not load the page again
  await page.goto(`${page.origin}/fixture#project=p1`);
  await page.waitForFunction(() => typeof S === 'object' && S.signedIn && S.chat);
  await page.clock.runFor(400);
}
const box = page => page.locator('#chatInput').inputValue();
const tap = async page => { await page.locator('#micBtn').tap(); await page.clock.runFor(50); };
const say = async (page, parts, i) => { await page.evaluate(([p, n]) => window.__say(p, n === null ? undefined : n), [parts, i === undefined ? null : i]); await page.clock.runFor(50); };
// what the microphone says, as the person can see it: '' when the line is hidden
const msg = async page => (await page.locator('#voiceBar').isVisible() ? page.locator('#voiceStatus').textContent() : '');
const pressed = page => page.locator('#micBtn').getAttribute('aria-pressed');
const HEBREW = /[\u0590-\u05FF]/;
const stored = page => page.evaluate(() => (JSON.parse(localStorage.getItem('148ai_voice_draft') || 'null') || {}).text || '');
const pause = ms => new Promise(r => setTimeout(r, ms));
// An answer to a recording that is on its way is waited for (a busy machine takes longer than 250 ms), unless the test holds it back.
const settle = async page => {
  await page.clock.runFor(300); await pause(250);
  for (let i = 0; i < 200 && [...page.voiceOpen].some(r => !HELD.has(r)); i++) await pause(25);
  await pause(25); await page.clock.runFor(100);
};
const isPost = (p, req) => /\/conversation$/.test(p) && req.method() === 'POST';
const send = async page => { await page.locator('#chatSend').tap(); await settle(page); };
// a POST that is answered only when the test says so
function held() {
  let go; const wait = new Promise(r => { go = r; });
  return { go, api: async (p, req) => { if (!isPost(p, req)) return null; await wait; return { body: { messages: [], turn: { actions: [] } } }; } };
}
function newProjects() {
  const state = { fail: true, created: false };
  return { state, api: async (p, req) => {
    if (isPost(p, req)) return state.fail ? { status: 500, body: { detail: 'x' } } : null;
    if (p !== '/api/v28/projects') return null;
    if (req.method() === 'POST') { state.created = true; return { body: { id: 'n1', title: 'N' } }; }
    return { body: { projects: [{ id: 'p1', title: 'ShayFly' }, ...(state.created ? [{ id: 'n1', title: 'N' }] : [])] } };
  } };
}

// is the whole element inside the screen, and on top there?
const seen = (page, id) => page.evaluate(i => { const e = document.getElementById(i), q = e.getBoundingClientRect();
  return q.height > 0 && q.top >= 0 && q.bottom <= innerHeight && e.contains(document.elementFromPoint(q.x + q.width / 2, q.y + q.height / 2)); }, id);
const REC = { recorder: {} };
const spoken = async page => { await tap(page); await settle(page); await tap(page); await settle(page); };   // start, stop, answer

const CHECKS = {
  // the owner's own screen (his screenshot of 2026-12-24: about 462x1000), a long conversation, the tab bar under it
  seenOnPhone: { make: () => ({ api: async (p, req) => /\/conversation$/.test(p) && req.method() === 'GET'
    ? { body: { messages: Array.from({ length: 24 }, (_, i) => ({ role: i % 2 ? 'assistant' : 'user', content: `הודעה ${i} על האתר של המאפייה בחיפה` })), turn: { actions: [] } } } : null }),
  async run(page) {              // Chrome on an iPhone, a browser that exposes recognition and refuses it
    for (const [width, height] of [[462, 1000], [462, 560], [390, 664], [390, 334]]) {          // the keyboard closed, then open
      await page.setViewportSize({ width, height });
      if (height === 334 || height === 560) await page.locator('#chatInput').focus();
      await page.clock.runFor(300); await tap(page);
      if (!await seen(page, 'voiceBar') || !await seen(page, 'micBtn')) return `at ${width}x${height}px high "recording" is not on the screen`;
      await page.evaluate(() => { const r = window.__recs[window.__recs.length - 1]; r.onerror({ error: 'service-not-allowed' }); r.onend(); });
      await page.clock.runFor(100);
      for (const id of ['voiceBar', 'micBtn', 'chatSend', 'chatInput']) if (!await seen(page, id)) return `at ${width}x${height}px high, with the failure shown, #${id} is not on the screen`;
      if (!/המיקרופון שבמקלדת/.test(await msg(page))) return `the failure does not name the way that works ("${await msg(page)}")`;
      const gap = await page.evaluate(() => document.getElementById('micBtn').getBoundingClientRect().top - document.getElementById('voiceBar').getBoundingClientRect().bottom);
      if (gap < 0 || gap > 20) return `the line is ${gap}px from the microphone`;
    }
    return null;
  } },
  flagOff: { recorder: {}, async run(page) {
    await tap(page);
    return await page.evaluate(() => window.__recs.length === 1 && window.__made.length === 0) ? null : 'with the flag off the page records';
  } },
  record: { ...REC, make: () => voiceServer('אתר למאפייה'), async run(page, h) {
    await page.locator('#chatInput').fill('שלום');
    await tap(page); await settle(page);
    if (await pressed(page) !== 'true' || !HEBREW.test(await msg(page))) return 'the page does not say it is recording';
    if (await page.evaluate(() => window.__recs.length)) return "the browser's recognition was used";
    if (!/OpenAI/.test(await page.locator('#voiceNote').textContent()) || !await page.locator('#voiceNote').isVisible()) return 'the privacy line does not name who gets the audio';
    if (h.got.length) return 'audio was sent before the second press';
    await tap(page); await settle(page);
    if (h.got.length !== 1 || h.got[0].type !== 'audio/mp4' || !/project_id=p1&lang=he/.test(h.got[0].url)) return `sent: ${JSON.stringify(h.got)}`;
    if (await box(page) !== 'שלום אתר למאפייה') return `the box holds "${await box(page)}"`;
    if (!await page.evaluate(() => window.__tracks[0].stopped)) return 'the microphone stayed open';
    if (page.sent.length) return 'something was sent to the conversation by itself';
    return await stored(page) === 'שלום אתר למאפייה' ? null : 'the words are not kept as a draft';
  } },
  recordOnly: { ...REC, mode: 'none', make: () => voiceServer('שלום'), async run(page) {
    if (!await page.locator('#micBtn').isVisible()) return 'no microphone in a browser that can record';
    await spoken(page);
    return await box(page) === 'שלום' ? null : `the box holds "${await box(page)}"`;
  } },
  sendAgain: { ...REC, make: () => voiceServer([502, 'voice_failed'], [503, 'voice_not_connected'], 'אתר'), async run(page, h) {
    await spoken(page);
    if (!HEBREW.test(await msg(page)) || !await page.locator('#voiceAct').isVisible()) return 'a failure offers no second try';
    await page.locator('#voiceAct').tap(); await settle(page);
    if (!/לא זמין/.test(await msg(page))) return 'not connected is not said';
    await page.locator('#voiceAct').tap(); await settle(page);
    if (h.got.length !== 3 || new Set(h.got.map(g => g.body)).size !== 1) return 'the same recording was not sent again';
    if (await page.evaluate(() => window.__made.length) !== 1) return 'the person had to speak again';
    return await box(page) === 'אתר' ? null : `the box holds "${await box(page)}"`;
  } },
  dropped: { ...REC, make: () => voiceServer('drop', 'אתר'), async run(page, h) {
    await spoken(page); await page.clock.runFor(1600); await settle(page);
    return h.got.length === 2 && await box(page) === 'אתר' ? null : `a dropped request was not repeated (${h.got.length}, "${await box(page)}")`;
  } },
  silent: { ...REC, make: () => voiceServer(''), async run(page) {
    await spoken(page);
    return /לא שמעתי/.test(await msg(page)) && !await page.locator('#voiceAct').isVisible() ? null : `silence is said as "${await msg(page)}"`;
  } },
  bound: { recorder: { bits: 128000 }, make: () => voiceServer('ארוך'), async run(page, h) {      // a phone that ignores the asked bit rate
    await tap(page); await settle(page);
    await page.clock.runFor(200000);
    if (h.got.length || await pressed(page) !== 'true') return 'the recording ended too early';
    await page.clock.runFor(30000); await settle(page);
    return h.got.length === 1 && await box(page) === 'ארוך' ? null : 'at the bound the recording is not transcribed';
  } },
  recordEdited: { ...REC, make: () => { let go; const wait = new Promise(r => { go = r; }); return { go, ...voiceServer({ wait, text: 'מאוחר' }) }; },
  async run(page, h) {
    await tap(page); await settle(page); await tap(page); await settle(page);
    await page.locator('#chatInput').fill('הקלדתי');
    h.go(); await settle(page);
    if (await box(page) !== 'הקלדתי') return `late words landed on an edited box ("${await box(page)}")`;
    if (!await page.locator('#voiceAct').isVisible()) return 'the words were thrown away';
    await page.locator('#voiceAct').tap(); await settle(page);
    return await box(page) === 'הקלדתי מאוחר' ? null : `after the press the box holds "${await box(page)}"`;
  } },
  recordOtherProject: { ...REC, make: () => { let go; const wait = new Promise(r => { go = r; }); return { go, ...voiceServer({ wait, text: 'של הראשון' }) }; },
  async run(page, h) {
    await tap(page); await settle(page); await tap(page); await settle(page);
    await page.evaluate(() => selectProject('')); await settle(page);
    if (await page.locator('#voiceBar').isVisible()) return 'the other project shows the first one\'s recording';
    h.go(); await settle(page);
    return await box(page) === '' && !await page.locator('#voiceBar').isVisible() ? null : `the words reached another project ("${await box(page)}")`;
  } },
  sendKeepsWords: { ...REC, make: () => { let go; const wait = new Promise(r => { go = r; }); return { go, ...voiceServer({ wait, text: 'מאוחר' }) }; },
  async run(page, h) {
    await tap(page); await settle(page); await tap(page); await settle(page);
    await page.locator('#chatInput').fill('הקלדתי');
    h.go(); await settle(page);
    await page.locator('#chatSend').tap(); await settle(page);
    return !page.sent.length && await box(page) === 'הקלדתי מאוחר' ? null : `send with words waiting: sent ${page.sent.length}, box "${await box(page)}"`;
  } },
  micKeepsWords: { ...REC, make: () => { let go; const wait = new Promise(r => { go = r; }); return { go, ...voiceServer({ wait, text: 'מאוחר' }) }; },
  async run(page, h) {
    await tap(page); await settle(page); await tap(page); await settle(page);
    await page.locator('#chatInput').fill('הקלדתי');
    h.go(); await settle(page);
    await tap(page); await settle(page);
    return await box(page) === 'הקלדתי מאוחר' && await pressed(page) === 'true' ? null : `a new recording: box "${await box(page)}"`;
  } },
  sendKeepsRecording: { ...REC, make: () => voiceServer([502, 'voice_failed'], 'אתר'), async run(page, h) {
    await spoken(page);
    await page.locator('#chatInput').fill('שלום');
    await page.locator('#chatSend').tap(); await settle(page); await settle(page);
    if (page.sent.length !== 1) return `the typed message was sent ${page.sent.length} times`;
    if (!await page.locator('#voiceAct').isVisible()) return 'the recording was lost to a typed message';
    await page.locator('#voiceAct').tap(); await settle(page);
    return h.got.length === 2 && h.got[1].body === h.got[0].body && await box(page) === 'אתר' ? null : `after the message: "${await box(page)}"`;
  } },
  sendMakesProject: { ...REC, make: () => { const p = newProjects(), v = voiceServer([502, 'voice_failed'], 'אתר'); p.state.fail = false;
    return { got: v.got, api: async (path_, req) => await v.api(path_, req) || p.api(path_, req) }; },
  async run(page, h) {
    await page.evaluate(() => selectProject('')); await page.clock.runFor(100);
    await spoken(page);
    await page.locator('#chatInput').fill('שלום'); await send(page); await settle(page);
    if (await page.evaluate(() => S.projectId) !== 'n1') return 'no project was made';
    if (!await page.locator('#voiceAct').isVisible()) return 'the recording was lost when the first message made the project';
    await page.locator('#voiceAct').tap(); await settle(page);
    return /project_id=n1&/.test(h.got[1].url) && await box(page) === 'אתר' ? null : `sent to ${h.got[1] && h.got[1].url}, box "${await box(page)}"`;
  } },
  micKeepsRecording: { ...REC, make: () => voiceServer([502, 'voice_failed'], [502, 'voice_failed'], 'אתר'), async run(page, h) {
    await spoken(page);
    await tap(page); await settle(page);
    if (await page.evaluate(() => window.__made.length) !== 1) return 'the microphone threw the recording away';
    if (!/עוד לא תומללה/.test(await msg(page))) return `the waiting recording is said as "${await msg(page)}"`;
    await page.locator('#voiceAct').tap(); await settle(page);
    if (h.got.length !== 2 || h.got[0].body !== h.got[1].body) return 'try again did not send the same recording';
    await tap(page); await tap(page); await settle(page);
    return await page.evaluate(() => window.__made.length) === 2 && await pressed(page) === 'true' ? null : 'a second press does not record in its place';
  } },
  stoppedEarly: { recorder: { asks: true }, make: () => voiceServer('x'), async run(page) {
    for (const stop of ['#micBtn', '#chatSend']) {
      await tap(page); await settle(page);
      await page.locator(stop).tap(); await settle(page);
      if (!/לפני שההקלטה התחילה/.test(await msg(page))) return `${stop} while the permission is asked says "${await msg(page)}"`;
    }
    return await pressed(page) === 'false' && !page.sent.length ? null : 'the microphone stayed on';
  } },
  sendWhileAsked: { recorder: { asks: true }, make: () => voiceServer('x'), async run(page) {
    await page.locator('#chatInput').fill('שלום');
    await tap(page); await settle(page); await send(page);
    return page.sent.length === 1 && await pressed(page) === 'false' ? null : `the typed text was sent ${page.sent.length} times`;
  } },
  cancel: { ...REC, make: () => { let go; const wait = new Promise(r => { go = r; }); return { go, ...voiceServer({ wait, text: 'ראשון' }, 'שני') }; },
  async run(page, h) {
    await tap(page); await settle(page); await tap(page); await settle(page);
    if (await page.locator('#voiceAct').textContent() !== 'ביטול') return 'no way to stop waiting';
    await page.locator('#voiceAct').tap(); await settle(page);
    await page.clock.runFor(2000); await settle(page);
    if (h.got.length !== 1) return `the cancelled request was sent again (${h.got.length})`;
    if (!/נעצר/.test(await msg(page))) return `after cancel: "${await msg(page)}"`;
    await page.locator('#voiceAct').tap(); await settle(page);
    h.go(); await settle(page);
    return await box(page) === 'שני' ? null : `after cancel and again the box holds "${await box(page)}"`;
  } },
  recorderHangs: { recorder: { hangs: true }, make: () => voiceServer('אתר'), async run(page) {
    await tap(page); await settle(page); await tap(page); await settle(page);
    await page.clock.runFor(9000); await settle(page);
    if (!/לא נשמרה/.test(await msg(page))) return `a recorder that never stops says "${await msg(page)}"`;
    await tap(page); await settle(page);
    return await pressed(page) === 'true' ? null : 'the microphone stays shut';
  } },
  noAnswer: { ...REC, make: () => { let go; const wait = new Promise(r => { go = r; }); return { go, ...voiceServer({ wait, text: 'x' }) }; }, async run(page, h) {
    await tap(page); await settle(page); await tap(page); await settle(page);
    await page.clock.runFor(126000); await settle(page); await page.clock.runFor(3000); await settle(page);
    const said = await msg(page), sent = h.got.length;
    h.go();
    return sent === 1 && /לא הצליח/.test(said) ? null : `no answer: sent ${sent} times, says "${said}"`;
  } },
  dailyBudget: { ...REC, make: () => voiceServer([402, 'voice_cap_daily']), async run(page) {
    await spoken(page);
    return /היומי/.test(await msg(page)) && await page.locator('#voiceAct').isVisible() ? null : `the daily budget is said as "${await msg(page)}"`;
  } },
  sendWhileRecording: { ...REC, make: () => voiceServer('אתר'), async run(page) {
    await page.locator('#chatInput').fill('שלום');
    await tap(page); await settle(page);
    await page.locator('#chatSend').tap(); await settle(page);
    return !page.sent.length && await box(page) === 'שלום אתר' ? null : `pressing send while recording: sent ${JSON.stringify(page.sent)}, box "${await box(page)}"`;
  } },
  recordDenied: { recorder: { denied: true }, make: () => voiceServer(''), async run(page) {
    await tap(page); await settle(page);
    return /הרשאה/.test(await msg(page)) && await pressed(page) === 'false' ? null : `a refused microphone says "${await msg(page)}"`;
  } },
  noRecognition: { mode: 'none', async run(page) {
    return await page.locator('#micBtn').isVisible() ? 'a microphone is shown in a browser that cannot recognise speech' : null;
  } },
  size: { async run(page) {
    const b = await page.locator('#micBtn').boundingBox();
    if (!b) return 'no microphone button';
    if (b.width < 44 || b.height < 44) return `the microphone is ${b.width}x${b.height}`;
    const wide = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    if (wide > 0) return `the composer scrolls sideways by ${wide}px`;
    const t = await page.locator('#chatInput').boundingBox();
    if (t.width < 300) return `the text is squeezed to ${Math.round(t.width)}px beside the buttons`;
    await page.locator('#chatExpand').tap(); await page.clock.runFor(100);
    const e = await page.locator('#micBtn').boundingBox(), s = await page.locator('#chatSend').boundingBox();
    if (!e || Math.abs(e.y - s.y) > 4) return 'in long writing the microphone is not on the row of the send button';
    return null;
  } },
  language: { lang: 'en', async run(page) {
    await tap(page);
    const l = await page.evaluate(() => window.__recs[0].lang);
    return l === 'en-US' ? null : `an English screen listens in ${l}`;
  } },
  dictate: { async run(page) {
    await page.locator('#chatInput').fill('אתר');
    if (await page.evaluate(() => window.__recs.length)) return 'recognition started without a press';
    await tap(page);
    const r = await page.evaluate(() => ({ lang: window.__recs[0].lang, started: window.__recs[0].started, interim: window.__recs[0].interimResults }));
    if (!r.started || r.lang !== 'he-IL' || !r.interim) return `recognition was not started for Hebrew (${JSON.stringify(r)})`;
    if (await pressed(page) !== 'true') return 'the button does not show it is recording';
    await say(page, [['לסוכן', false]]);
    if (await box(page) !== 'אתר לסוכן') return `while speaking the box holds "${await box(page)}"`;
    await say(page, [['לסוכן נסיעות', true]]);
    await page.evaluate(() => window.__recs[0].onend()); await page.clock.runFor(50);   // Safari stops by itself after silence
    if (await pressed(page) !== 'false') return 'the button still shows recording after the browser stopped';
    if (!HEBREW.test(await page.locator('#voiceStatus').textContent())) return 'the browser stopped and nothing says so';
    await tap(page); await say(page, [['בתל אביב', true]]);
    if (await box(page) !== 'אתר לסוכן נסיעות בתל אביב') return `after a second press the box holds "${await box(page)}"`;
    await tap(page);
    if (!await page.evaluate(() => window.__recs[1].stopped)) return 'the second press did not stop recording';
    if (page.sent.length) return `something was sent by itself (${page.sent.length})`;
    return null;
  } },
  cumulative: { async run(page) {
    await tap(page);
    await say(page, [['אני רוצה', true], ['אני רוצה אתר', true]]);   // iOS repeats what it already said inside the next result
    return await box(page) === 'אני רוצה אתר' ? null : `the box holds "${await box(page)}"`;
  } },
  errors: { async run(page) {
    const seen = new Set();
    for (const code of ['not-allowed', 'service-not-allowed', 'no-speech', 'audio-capture', 'network', 'language-not-supported', 'something-new']) {
      await tap(page);
      await page.evaluate(c => { const r = window.__recs[window.__recs.length - 1]; r.onerror({ error: c }); r.onend(); }, code);
      await page.clock.runFor(50);
      const text = await msg(page);
      if (!HEBREW.test(text || '')) return `${code} is not said in Hebrew ("${text}")`;
      if (await pressed(page) !== 'false') return `after ${code} the button still shows recording`;
      seen.add(text);
    }
    return seen.size >= 6 ? null : `only ${seen.size} different messages`;
  } },
  startThrows: { mode: 'throws', async run(page) {
    await tap(page);
    return HEBREW.test(await msg(page) || '') && await pressed(page) === 'false' ? null : 'a recognition that cannot start fails silently';
  } },
  hang: { mode: 'hangs', async run(page) {
    await tap(page);
    await page.clock.runFor(31000);
    if (await pressed(page) !== 'false') return 'a recognition that never answers stays "recording"';
    return HEBREW.test(await msg(page) || '') ? null : 'a recognition that never answers fails silently';
  } },
  editWins: { async run(page) {
    await tap(page); await say(page, [['שלום', false]]);
    await page.locator('#chatInput').fill('שלום לכולם');
    await say(page, [['שלום עולם', true]], 0);
    return await box(page) === 'שלום לכולם' ? null : `an edit was overwritten ("${await box(page)}")`;
  } },
  send: { async run(page) {
    await tap(page); await say(page, [['אתר למאפייה', false]]);
    await page.locator('#chatSend').tap(); await page.clock.runFor(300);
    await say(page, [['אתר למאפייה בחיפה', true]], 0);
    if (page.sent.join('|') !== 'אתר למאפייה') return `sent: ${JSON.stringify(page.sent)}`;
    if (await box(page) !== '') return `late words refilled the sent box ("${await box(page)}")`;
    await ready(page);
    return await box(page) === '' ? null : 'a sent text came back after a reload';
  } },
  hidden: { async run(page) {
    await tap(page); await say(page, [['טקסט ששמור', false]]);
    await page.evaluate(() => { Object.defineProperty(document, 'visibilityState', { value: 'hidden', configurable: true });
      document.dispatchEvent(new Event('visibilitychange')); });
    await page.clock.runFor(100);
    if (!await page.evaluate(() => window.__recs[0].stopped)) return 'recording goes on with the screen locked';
    return await box(page) === 'טקסט ששמור' ? null : 'the text was lost when the screen locked';
  } },
  reload: { async run(page) {
    await tap(page); await say(page, [['טקסט ששמור', false]]);
    await ready(page);                                 // iOS may reload a background page
    if (await box(page) !== 'טקסט ששמור') return `after a reload the box holds "${await box(page)}"`;
    await page.locator('#chatInput').fill('');
    await ready(page);
    return await box(page) === '' ? null : 'a deleted draft came back';
  } },
  privacy: { async run(page) {
    if (await page.locator('#voiceNote').isVisible()) return 'the privacy line shows before any use';
    await tap(page);
    const note = await page.locator('#voiceNote').textContent();
    if (!await page.locator('#voiceNote').isVisible() || !/Apple|אפל/.test(note) || !/Google|גוגל/.test(note)) return 'no privacy line at the first use';
    await ready(page); await tap(page);
    return await page.locator('#voiceNote').isVisible() ? 'the privacy line shows again after the first use' : null;
  } },
  limit: { async run(page) {
    await page.locator('#chatInput').evaluate(el => { el.maxLength = 20; S.chat.limits = { message_chars: 20 }; });
    await tap(page); await say(page, [['א'.repeat(50), true]]);
    const n = [...await box(page)].length;
    if (n !== 20) return `the box holds ${n} characters, the limit is 20`;
    return HEBREW.test(await msg(page) || '') ? null : 'the cut is silent';
  } },
  whileSending: { make: () => held(), async run(page, h) {
    await tap(page); await say(page, [['אתר למאפייה', true]]);
    await page.locator('#chatSend').tap(); await page.clock.runFor(100);
    await tap(page);
    if (await page.evaluate(() => window.__recs.length) !== 1) return 'the microphone starts over a message that is still being sent';
    if (!HEBREW.test(await msg(page) || '')) return 'the refused press is silent';
    h.go(); await settle(page);
    return await box(page) === '' ? null : `the box holds "${await box(page)}" after the send`;
  } },
  backInFlight: { make: () => { const h = held(); return { go: h.go, api: h.api }; }, async run(page, h) {
    await tap(page); await say(page, [['שלום', true]]);
    await page.locator('#chatSend').tap(); await page.clock.runFor(100);
    await page.evaluate(() => selectProject('')); await page.clock.runFor(100);
    await page.evaluate(() => selectProject('p1')); await page.clock.runFor(100);
    const during = await box(page);
    h.go(); await settle(page);
    return during === '' ? null : `a message being sent came back into the box ("${during}")`;
  } },
  guided: { make: () => ({ api: async (p) => {
    if (/\/conversation$/.test(p)) return { status: 503, body: { detail: { error: 'conversation_not_ready' } } };
    if (/\/discovery$/.test(p)) return { body: { brief: { revision: 1, answers: {} }, progress: { answered: 0, total: 1 }, questions: [], complete: false } };
    return null;
  } }), async run(page) {
    await tap(page); await say(page, [['אתר', true]]); await send(page);
    if (await box(page) !== '') return `the guided send left "${await box(page)}"`;
    return await stored(page) === '' ? null : 'a text sent through the guided questions is still kept as a draft';
  } },
  newConversation: { make: newProjects, async run(page, h) {
    await page.evaluate(() => selectProject('')); await page.clock.runFor(100);
    await tap(page); await say(page, [['אתר לכלב שלי', true]]); await send(page);
    if (await page.evaluate(() => S.projectId) !== 'n1' || await box(page) !== 'אתר לכלב שלי') return 'the failed send did not give the words back in the new project';
    if (await page.evaluate(() => JSON.parse(localStorage.getItem('148ai_voice_draft')).project) !== 'n1') return 'the draft stayed filed under the new-conversation screen';
    return null;
  } },
  slowCreate: { make: () => { let go; const wait = new Promise(r => { go = r; }); const h = newProjects(); h.state.fail = false;
    return { go, api: async (p, req) => { if (p === '/api/v28/projects' && req.method() === 'POST') await wait; return h.api(p, req); } }; },
  async run(page, h) {
    await page.evaluate(() => selectProject('')); await page.clock.runFor(100);
    await tap(page); await say(page, [['אתר לכלב', false]]);
    await page.locator('#chatSend').tap(); await page.clock.runFor(100);
    await say(page, [['אתר לכלב ולחתול', true]], 0);
    const during = await box(page);
    h.go(); await settle(page);
    if (during !== 'אתר לכלב') return `words heard while the project was made entered the box ("${during}")`;
    return page.sent.join('|') === 'אתר לכלב' ? null : `sent: ${JSON.stringify(page.sent)}`;
  } },
  slowUpload: { async run(page) {
    await page.evaluate(() => { VE.pendingCount = () => 1; VE.clearPending = () => {};
      VE.uploadPending = () => new Promise(r => { window.__uploaded = () => r(['a1']); }); });
    await tap(page); await say(page, [['עם תמונה', false]]);
    await page.locator('#chatSend').tap(); await page.clock.runFor(100);
    await say(page, [['עם תמונה ועוד', true]], 0);
    if (await box(page) !== 'עם תמונה') return `words heard during the upload entered the box ("${await box(page)}")`;
    await tap(page);
    if (await page.evaluate(() => window.__recs.length) !== 1) return 'the microphone starts while an image uploads';
    if (!HEBREW.test(await msg(page) || '')) return 'the refused press is silent';
    await page.evaluate(() => window.__uploaded()); await settle(page);
    if (page.sent.join('|') !== 'עם תמונה' || await box(page) !== '') return `sent ${JSON.stringify(page.sent)}, box "${await box(page)}"`;
    await tap(page);
    return await page.evaluate(() => window.__recs.length) === 2 ? null : 'the microphone stays shut after the upload';
  } },
  chip: { make: () => ({ api: async p => (p === '/api/v28/me' ? { body: { id: 'u1', email: 'noa@example.test', output_types: ['website'], page_types: ['business', 'landing'] } } : null) }),
  async run(page) {
    await page.evaluate(() => selectProject('')); await page.clock.runFor(200);
    const chip = page.locator('.welcomeChips button').first();
    if (!await chip.count()) return 'no welcome chip, so the test proves nothing';
    await tap(page); await say(page, [['מילים ישנות', false]]);
    await chip.tap(); await page.clock.runFor(100);
    const prompt = await box(page);
    await say(page, [['מילים ישנות ועוד', true]]);
    if (await box(page) !== prompt) return 'late words replaced the chosen suggestion';
    return await stored(page) === prompt ? null : `the old words are still the kept draft ("${await stored(page)}")`;
  } },
  expandedLines: { async run(page) {
    await page.locator('#chatExpand').tap(); await page.clock.runFor(200); await tap(page);
    for (const id of ['voiceBar', 'voiceNote']) {
      const seen = await page.evaluate(i => { const e = document.getElementById(i), q = e.getBoundingClientRect();
        return e.contains(document.elementFromPoint(q.x + q.width / 2, q.y + q.height / 2)); }, id);
      if (!seen) return `#${id} is hidden behind the long-writing window`;
    }
    await page.locator('#chatExpand').tap(); await page.clock.runFor(200);
    return await page.evaluate(() => !document.getElementById('chatForm').contains(document.getElementById('voiceNote'))) ? null
      : 'the lines did not return under the box';
  } },
  emptyResult: { async run(page) {
    await tap(page); await say(page, [['בקשה ארוכה', false]]); await say(page, [['', true]]);
    return await box(page) === 'בקשה ארוכה' ? null : `an empty result erased the words ("${await box(page)}")`;
  } },
  otherProject: { make: () => { let go; const wait = new Promise(r => { go = r; }); const h = newProjects(); h.state.fail = false;
    return { go, api: async (p, req, page) => { if (p === '/api/v28/projects' && req.method() === 'GET' && h.state.created) await wait; return h.api(p, req, page); } }; },
  async run(page, h) {
    await tap(page); await say(page, [['מילים', false]]);
    await page.evaluate(() => { createProject('N'); }); await settle(page);
    await say(page, [['מילים ועוד', true]]);
    const owner = await page.evaluate(() => JSON.parse(localStorage.getItem('148ai_voice_draft')).project);
    h.go(); await settle(page);
    return owner === 'p1' ? null : `words of one project were filed under "${owner}"`;
  } },
  signedOut: { make: () => { const state = { dead: false }; return { state, api: async p => (state.dead && p.startsWith('/api/') ? { status: 401, body: { detail: 'x' } } : null) }; },
  async run(page, h) {
    await tap(page); await say(page, [['שתי דקות של דיבור', true]]);
    h.state.dead = true; await send(page);
    if (await stored(page) !== 'שתי דקות של דיבור') return 'an expired session deleted the unsent words';
    h.state.dead = false; await ready(page);
    if (await box(page) !== 'שתי דקות של דיבור') return 'after signing in again the words are not back';
    await page.evaluate(() => logout()); await settle(page);
    return await stored(page) === '' ? null : 'signing out left the words in the browser';
  } },
};

(async () => {
  const browser = await chromium.launch(browserOptions);
  let failed = 0;
  const run = async (name, files) => {
    const c = CHECKS[name];
    const h = c.make ? c.make() : null;
    const page = await open(browser, files, h ? { ...c, api: h.api } : c);
    try { return await c.run(page, h); }
    catch (e) { return `threw: ${e.message.split('\n')[0]}`; }
    finally { await page.context().close(); }
  };
  for (const name of Object.keys(CHECKS)) {
    const r = await run(name, served());
    console.log(`${r ? 'FAIL' : 'ok'}  ${name}${r ? `: ${r}` : ''}`);
    if (r) failed += 1;
  }
  {   // Chromium's own MediaRecorder on its fake microphone: what the page sends is a real webm file
    const real = await chromium.launch({ ...browserOptions, args: [...(browserOptions.args || []), '--use-fake-device-for-media-stream',
      '--use-fake-ui-for-media-stream'] });
    const h = voiceServer('מילים'); let bytes = null;
    const page = await open(real, served(), { origin: 'https://platform.test', api: async (p, req) => { if (p === '/api/v28/voice') bytes = req.postDataBuffer(); return h.api(p, req); } });
    await tap(page); await new Promise(r => setTimeout(r, 1200)); await tap(page); await new Promise(r => setTimeout(r, 800));
    const good = bytes && bytes.length > 500 && bytes.readUInt32BE(0) === 0x1A45DFA3 && await box(page) === 'מילים';
    console.log(`${good ? 'ok' : 'FAIL'}  realRecorder: ${bytes ? bytes.length : 0} bytes, ${h.got[0] && h.got[0].type}`);
    if (!good) failed += 1;
    await real.close();
  }
  if (!failed) for (const fault of FAULTS) {
    const r = await run(fault.check, served(fault));
    console.log(r ? `ok  fault ${fault.id} caught: ${r}` : `FAIL  fault ${fault.id} was NOT caught`);
    if (!r) failed += 1;
  }
  await browser.close();
  process.exit(failed ? 1 : 0);
})();
