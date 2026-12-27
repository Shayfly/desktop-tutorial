/* The owner's phone report, 2026-11-23 17:07-17:52 (iPhone screenshots), in real Chromium:
 *
 *   enter     on a phone, Enter in the message box is a new line and sends nothing; on a computer it still sends
 *   viewport  the workspace takes the visible height (--vvh) and a page pushed up by the keyboard is put back at the
 *             top when the keyboard closes (the composer and tabs were left in the middle of the screen)
 *   sheet     on a phone a card ("תוכנית ועלות") opens as one full sheet with a plain "סגירה" button, not a box cut
 *             inside the conversation; the button and Escape close it
 *   near      a short conversation rests just above the message box, not at the top of a tall empty area (the owner
 *             could not see what was said)
 *
 *   approve   the owner, 2026-12-11: "כן, זה נכון" did nothing and sent nothing. A click while the previous message is still
 *             answered says so (it was a silent return), and a drawing error while the click is shown never leaves the
 *             conversation busy for the rest of the visit (the pending message was drawn outside the try, so chatBusy
 *             stayed set and every later button that sends did nothing)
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
  { id: 'enter_sends_on_phone', check: 'enter',
    js: ["if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && !touchTyping()) submitChat(e); });",
         "if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) submitChat(e); });"] },
  { id: 'page_left_pushed_up', check: 'viewport',
    js: ['    window.scrollTo(0, 0); document.documentElement.scrollTop = 0; document.body.scrollTop = 0;\n', ''] },
  { id: 'height_not_measured', check: 'viewport',
    js: ["    document.documentElement.style.setProperty('--vvh', `${Math.round(vv.height)}px`);\n", ''] },
  { id: 'card_cut_inside_chat', check: 'sheet', css: '\n@media (max-width:900px){.ctx.open{position:static!important;max-height:42vh!important}}' },
  { id: 'conversation_far_from_the_box', check: 'near', css: '\n.thread>*:first-child{margin-block-start:0!important}' },
  // caught by CI on 2026-11-23: a sheet at inset:0 covers #mobileTabs, so the customer cannot leave the card
  { id: 'sheet_covers_the_bottom_tabs', check: 'sheet',
    css: '\n@media (max-width:900px){.ctx.open{position:fixed!important;inset:0!important}}' },
  { id: 'long_writing_stays_at_192px', check: 'expandedWriting',
    css: '\n.composer.composerExpanded #chatInput{min-height:2.4rem!important;max-height:192px!important}' },
  { id: 'fallback_keeps_overlay', check: 'expandedWriting',
    js: ["    setComposerExpanded(false);\n    renderChat(); renderDiscovery(); openTab('req');",
         "    renderChat(); renderDiscovery(); openTab('req');"] },
  { id: 'short_keyboard_viewport_overflows', check: 'expandedWriting',
    css: '\n.composer.composerExpanded.composerHero #chatInput{min-height:88px!important}' },
  { id: 'visual_viewport_origin_ignored', check: 'expandedWriting',
    js: ["    document.documentElement.style.setProperty('--vvt', `${Math.round(vv.offsetTop || 0)}px`);\n"
       + "    document.documentElement.style.setProperty('--vvl', `${Math.round(vv.offsetLeft || 0)}px`);\n",
         "    document.documentElement.style.setProperty('--vvt', '0px');\n"
       + "    document.documentElement.style.setProperty('--vvl', '0px');\n"] },
  { id: 'expanded_background_has_no_backdrop', check: 'expandedWriting',
    js: ['  if (backdrop) backdrop.hidden = !expanded;\n', ''] },
  { id: 'busy_click_is_silent', check: 'approve',
    js: ["  if (chatBusy) { $('composerMsg').textContent = busyNotice = t('chatStillAnswering'); return false; }\n",
         "  if (chatBusy) return false;\n"] },
  { id: 'pending_drawn_outside_the_try', check: 'approve',
    js: ["  try {\n    // inside the try (2026-12-11)",
         "  if (pending) { S.chat = S.chat || { messages: [] }; S.chat.messages = [...(S.chat.messages || []), pending]; renderChat(); }\n"
       + "  try {\n    // inside the try (2026-12-11)"] },
  { id: 'busy_click_returns_true', check: 'approve',
    js: ["  if (chatBusy) { $('composerMsg').textContent = busyNotice = t('chatStillAnswering'); return false; }\n",
         "  if (chatBusy) { $('composerMsg').textContent = busyNotice = t('chatStillAnswering'); return true; }\n"] },
  { id: 'busy_notice_erased_early', check: 'approve',
    js: ["  if (chatBusy) { $('composerMsg').textContent = busyNotice = t('chatStillAnswering'); return false; }\n",
         "  if (chatBusy) { $('composerMsg').textContent = busyNotice = t('chatStillAnswering'); setTimeout(() => { $('composerMsg').textContent = ''; }, 400); return false; }\n"] },
  { id: 'busy_notice_left_after_answer', check: 'approve',
    js: ["    if (busyNotice && $('composerMsg').textContent === busyNotice) $('composerMsg').textContent = '';\n", ''] },
  { id: 'next_message_erased', check: 'nextMessage',
    js: ["if (body.message && $('chatInput').value.trim() === String(body.message).trim()) $('chatInput').value = '';",
         "if (body.message) $('chatInput').value = '';"] },
  { id: 'failed_words_lost', check: 'nextMessage',
    js: ["  if (`\\n${now.trim()}\\n`.split(`\\n${text}`).slice(1).some(rest => /^[\\s\\p{P}]/u.test(rest))) return;", "  if (now) return;"] },
  { id: 'short_failed_words_lost', check: 'nextMessage',
    js: ["  if (`\\n${now.trim()}\\n`.split(`\\n${text}`).slice(1).some(rest => /^[\\s\\p{P}]/u.test(rest))) return;", "  if (now.includes(text)) return;"] },
  { id: 'failed_words_in_another_project', check: 'nextMessage',
    js: ["const elsewhere = S.projectId !== project,", "const elsewhere = false,"] },
  { id: 'answering_never_said', check: 'answering',
    js: ["  if (el && el.textContent !== words) el.textContent = words;\n", ""] },
  { id: 'answering_said_on_every_redraw', check: 'answering',
    js: ["  if (el && el.textContent !== words) el.textContent = words;\n", "  if (el) el.textContent = words;\n"] },
  { id: 'answering_left_after_the_answer', check: 'answering',
    js: ["$('chatSend').disabled = false;\n    showAnswering();\n", "$('chatSend').disabled = false;\n"] },
  { id: 'answering_in_another_project', check: 'answering',
    js: ["S.inFlight && S.inFlight.project === S.projectId ? t('chatAnswering')", "S.inFlight ? t('chatAnswering')"] },
  { id: 'next_picture_erased', check: 'nextPicture',
    js: ["VE.clearPending(ids);", "VE.clearPending();"] },
  { id: 'answering_behind_the_wide_box', check: 'answering',
    js: ["if (expanded) form.append($('chatAnswering')); else ", ""] },
  { id: 'pictures_sent_in_another_project', check: 'pictureMoves',
    ve: ["return st.visit === visit ? ids : null;", "return ids;"] },
  { id: 'continued_line_doubled', check: 'nextMessage',
    js: ["  if (`\\n${now.trim()}\\n`.split(`\\n${text}`).slice(1).some(rest => /^[\\s\\p{P}]/u.test(rest))) return;", "  if (`\\n${now.trim()}\\n`.includes(`\\n${text}\\n`)) return;"] },
  { id: 'line_continued_with_a_comma_doubled', check: 'nextMessage',
    js: ["rest => /^[\\s\\p{P}]/u.test(rest)", "rest => /^\\s/.test(rest)"] },
  { id: 'first_words_sent_in_another_project', check: 'pictureMoves',
    js: ["    if (S.projectId !== S.createdProject) {", "    if (false) {"] },
  { id: 'picture_lands_in_another_project', check: 'pictureMoves',
    ve: ["if (st.visit !== visit) {", "if (false) {"] },
  { id: 'empty_message_after_a_removal', check: 'pictureMoves',
    js: ["if (!ids || (!text && !ids.length)) return;", "if (!ids) return;"] },
  { id: 'slow_picture_lost', check: 'pictureMoves',
    ve: ["        const p = await prepare(f);", "        const list = st.pending, p = await prepare(f); if (list !== st.pending) return;"] },
  { id: 'first_picture_lost_with_the_new_project', check: 'pictureMoves',
    ve: ["    if (!S.keepAttachments) clearPending();", "    clearPending();"] },
  { id: 'picture_skipped_after_a_removal', check: 'pictureMoves',
    ve: ["    for (const p of [...st.pending]) {", "    for (const p of st.pending) {"] },
  { id: 'busy_notice_in_the_old_language', check: 'nextMessage',
    js: ["$('composerMsg').textContent === busyNotice)", "$('composerMsg').textContent === t('chatStillAnswering'))"] },
  { id: 'catch_render_unguarded', check: 'approve',
    js: ["try { renderChat(); } catch { /* said below */ } }", "renderChat(); }"] },
  { id: 'language_restores_expand_label', check: 'expandedWriting',
    js: ["  if ($('chatForm') && $('chatExpand')) updateComposerExpandButton($('chatForm').classList.contains('composerExpanded'));\n",
         ''] },
];

function served(fault) {
  let app = read('app.js'), css = read('app.css'), ve = read('visual-edit.js');
  if (fault && fault.css) css += fault.css;
  if (fault && fault.js) {
    if (app.split(fault.js[0]).length !== 2) throw new Error(`fault ${fault.id}: its text is not in app.js exactly once`);
    app = app.replace(fault.js[0], () => fault.js[1]);
  }
  if (fault && fault.ve) {
    if (ve.split(fault.ve[0]).length !== 2) throw new Error(`fault ${fault.id}: its text is not in visual-edit.js exactly once`);
    ve = ve.replace(fault.ve[0], () => fault.ve[1]);
  }
  return { app, css, ve };
}

async function open(browser, files, phone) {
  const ctx = await browser.newContext(phone
    ? { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true }
    : { viewport: { width: 1280, height: 900 } });
  const page = await ctx.newPage();
  page.sent = 0;
  await page.addInitScript(() => { try { localStorage.setItem('148ai_lang', 'he'); } catch (e) { /* */ } });
  await page.route('**/*', async route => {
    const req = route.request(), p = new URL(req.url()).pathname;
    const j = x => route.fulfill({ contentType: 'application/json', body: JSON.stringify(x) });
    if (p === '/fixture') return route.fulfill({ contentType: 'text/html', body: read('index.html') });
    if (p === '/assets/app.js') return route.fulfill({ contentType: 'application/javascript', body: files.app });
    if (p === '/assets/app.css') return route.fulfill({ contentType: 'text/css', body: files.css });
    if (p === '/assets/visual-edit.js') return route.fulfill({ contentType: 'application/javascript', body: files.ve });
    if (p.startsWith('/assets/')) return route.fulfill({ path: path.join(ROOT, 'omni_prod', p) });
    if (p === '/api/v28/me') return j({ email: 'noa@example.test' });
    if (p === '/api/v28/m5/status') return j({ blockers: [] });
    if (p === '/api/v28/projects' && req.method() === 'POST') { page.created = [{ id: 'p3', title: 'חדש' }]; return j(page.created[0]); }
    if (p === '/api/v28/projects' && page.projectsDelay) await new Promise(r => setTimeout(r, page.projectsDelay));
    if (p === '/api/v28/projects') return j({ projects: [{ id: 'p1', title: 'ShayFly' }, ...(page.created || [])] });
    if (/\/attachments$/.test(p) && req.method() === 'POST') {
      page.uploads = (page.uploads || 0) + 1;
      if (page.uploadDelay) await new Promise(r => setTimeout(r, page.uploadDelay));
      return j({ id: `att${page.uploads}` });
    }
    if (/\/spec-approval$/.test(p)) {
      page.approvals = (page.approvals || 0) + 1;
      if (page.approvalDelay) await new Promise(r => setTimeout(r, page.approvalDelay));
      return j({ messages: [], turn: { actions: [] } });
    }
    if (/\/conversation$/.test(p) && req.method() === 'POST') {
      page.sent += 1; page.lastBody = req.postDataJSON();
      if (page.failNext) { page.failNext = false; await new Promise(r => setTimeout(r, 600)); return route.fulfill({ status: 500, contentType: 'application/json', body: '{"detail":"x"}' }); }
      if (page.replyDelay) await new Promise(r => setTimeout(r, page.replyDelay));
      return j({ messages: [], turn: { actions: [] }, ...(page.replyLanguage ? { language: page.replyLanguage } : {}) });
    }
    if (/\/conversation$/.test(p)) return j({ messages: [{ role: 'customer', content: 'אתר לסוכן נסיעות' }], turn: { actions: [] } });
    if (/\/builds\/latest$/.test(p)) return j({ build: null });
    if (p.startsWith('/api/')) return j({});
    return route.fulfill({ status: 404, body: '' });
  });
  // sign-in no longer opens the last project (the owner, 2026-11-29); the test opens its project by the explicit link
  await page.goto('http://platform.test/fixture#project=p1');
  await page.waitForFunction(() => typeof S === 'object' && S.signedIn && S.chat);
  await page.waitForTimeout(300);
  return page;
}

const CHECKS = {
  async enter(page, phone) {
    await page.locator('#chatInput').click();
    await page.keyboard.type('שורה ראשונה');
    await page.keyboard.press('Enter');
    await page.waitForTimeout(250);
    const value = await page.locator('#chatInput').inputValue();
    if (phone) {
      if (page.sent) return `Enter sent the message on the phone (${page.sent} request)`;
      if (!value.includes('\n')) return 'Enter did not make a new line on the phone';
    } else if (!page.sent) return 'Enter no longer sends on the computer';
    return null;
  },
  async viewport(page, phone) {
    if (!phone) return null;
    const r = await page.evaluate(async () => {
      const vh = Math.round(window.visualViewport.height);
      const body = Math.round(document.body.getBoundingClientRect().height);
      const vvh = getComputedStyle(document.documentElement).getPropertyValue('--vvh').trim();
      // what iOS does while the keyboard is open: the page is scrolled up, although it cannot scroll by itself
      document.body.style.height = '1500px';
      document.documentElement.style.overflow = 'auto';
      window.scrollTo(0, 300);
      const pushed = window.scrollY;
      document.getElementById('chatInput').focus();
      document.getElementById('chatInput').blur();          // the keyboard closes
      await new Promise(res => setTimeout(res, 200));
      const after = window.scrollY;
      document.body.style.height = ''; document.documentElement.style.overflow = '';
      return { vh, body, pushed, after, vvh };
    });
    if (r.vvh !== `${r.vh}px`) return `--vvh is ${r.vvh || 'not set'}, the visible height is ${r.vh}px`;
    if (Math.abs(r.body - r.vh) > 1) return `the workspace is ${r.body}px tall, the visible height is ${r.vh}px`;
    if (!r.pushed) return `the test could not push the page up (${JSON.stringify(r)})`;
    if (r.after !== 0) return `after the keyboard closed the page stayed pushed up by ${r.after}px`;
    return null;
  },
  // the gap between the last thing said and the message box, with only a message or two on the screen
  async near(page) {
    const gap = await page.evaluate(() => {
      const thread = document.getElementById('thread');
      const last = thread.lastElementChild;
      if (!last) return null;
      return Math.round(document.querySelector('.composer').getBoundingClientRect().top - last.getBoundingClientRect().bottom);
    });
    if (gap === null) return 'the conversation is empty, so the test proves nothing';
    if (gap > 160) return `the last message ends ${gap}px above the message box`;
    if (gap < 0) return `the last message runs under the message box (${gap}px)`;
    return null;
  },
  async sheet(page, phone) {
    if (!phone) return null;
    await page.evaluate(() => { document.getElementById('planPanel').hidden = false;
      document.getElementById('planPanel').textContent = 'תוכנית ועלות: 500 מהיתרה'; renderTabs(); openTab('plan'); });
    await page.waitForTimeout(150);
    // one sheet over the whole conversation -- not a box cut inside it, and never over the bottom tabs
    const g = await page.evaluate(() => {
      const r = e => { const b = e.getBoundingClientRect(); return { t: Math.round(b.top), b: Math.round(b.bottom), w: Math.round(b.width) }; };
      const tabs = document.getElementById('mobileTabs');
      return { ctx: r(document.getElementById('ctx')), chat: r(document.getElementById('chatCol')),
               tabs: tabs && tabs.getBoundingClientRect().height ? r(tabs) : null };
    });
    if (Math.abs(g.ctx.t - g.chat.t) > 2 || Math.abs(g.ctx.b - g.chat.b) > 2 || Math.abs(g.ctx.w - g.chat.w) > 2)
      return `the card does not fill the conversation (card ${g.ctx.t}-${g.ctx.b}, conversation ${g.chat.t}-${g.chat.b})`;
    if (g.tabs && g.ctx.b > g.tabs.t + 2) return `the card covers the bottom tabs (card ends ${g.ctx.b}, tabs start ${g.tabs.t})`;
    const close = page.locator('#ctxMinimize');
    const cb = await close.boundingBox();
    if (!cb || cb.width < 44 || cb.height < 44) return 'the close button is smaller than 44px';
    const label = await close.evaluate(el => getComputedStyle(el, '::after').content);
    if (!label.includes('סגירה')) return `the close button does not say "סגירה" (${label})`;
    await close.tap();
    await page.waitForTimeout(100);
    if (await page.locator('#ctx.open').count()) return 'the close button did not close the sheet';
    await page.evaluate(() => openTab('plan'));
    await page.keyboard.press('Escape');
    await page.waitForTimeout(100);
    if (await page.locator('#ctx.open').count()) return 'Escape did not close the sheet';
    return null;
  },
  async approve(page) {
    const fp = 'f'.repeat(64);
    const show = () => page.evaluate(fp => applyConversation({ messages: [{ role: 'customer', content: 'אתר לסוכן נסיעות' },
      { role: 'assistant', content: 'זה מה שהבנתי.', actions: [{ type: 'approve_spec', brief_fingerprint: fp, canon: { status: 'OK', facts: [] } }] }],
      turn: { actions: [] } }), fp);
    const yes = () => page.locator('#thread .acts button').filter({ hasText: 'כן, זה נכון' }).last();
    await show();
    // 1. a click while the previous message is still answered is said, not a silent nothing
    page.approvals = 0; page.approvalDelay = 1500;
    await yes().click();
    await page.waitForTimeout(150);
    await show();                                   // the button is still on the screen while the answer comes
    await yes().click();
    await page.waitForTimeout(150);
    const said = await page.locator('#composerMsg').textContent();
    // a busy send is no approval: the plan panel's button reads the result (S.plan = null; requestBriefPlan) and
    // submitChat clears the attached images on a true one
    const busyResult = await page.evaluate(fp => sendChat({ brief_fingerprint: fp }, 'כן, זה נכון', specApprovalPath), fp);
    await page.waitForTimeout(450);                 // still answering (1.5 s): the notice is still there
    const stillSaid = await page.locator('#composerMsg').textContent();
    await page.waitForTimeout(1300);
    page.approvalDelay = 0;
    const afterAnswer = await page.locator('#composerMsg').textContent();
    if (page.approvals !== 1) return `expected one approval request while busy, got ${page.approvals}`;
    if (!/עוד עונה/.test(said || '')) return `a click while the previous message is answered said nothing ("${said}")`;
    if (busyResult !== false) return `a send while busy returned ${busyResult}, so a caller would take it as sent`;
    if (!/עוד עונה/.test(stillSaid || '')) return `the "still answering" notice was gone before the answer ("${stillSaid}")`;
    if (/עוד עונה/.test(afterAnswer || '')) return `the "still answering" notice stayed after the answer came ("${afterAnswer}")`;
    // 2. a drawing error while the click is shown must not leave the conversation busy: the next click sends
    await show();
    await page.evaluate(() => {
      window.realRenderChat = renderChat; let once = true;
      renderChat = function () {
        if (once && S.chat && (S.chat.messages || []).some(m => m.pending)) { once = false; throw new Error('draw failed once'); }
        return window.realRenderChat.apply(this, arguments);
      };
    });
    page.approvals = 0;
    await yes().click();
    await page.waitForTimeout(300);
    await page.evaluate(() => { renderChat = window.realRenderChat; });
    await show();
    await yes().click();
    await page.waitForTimeout(400);
    if (page.approvals !== 1) return `after one drawing error the next "כן, זה נכון" sent ${page.approvals} requests (the chat stayed busy)`;
    // 3. when the drawing fails again while the shown click is taken back, the customer is still told what happened
    await show();
    await page.evaluate(() => {
      let left = 2;
      renderChat = function () {
        if (left > 0 && S.chat) { left -= 1; throw new Error('draw failed'); }
        return window.realRenderChat.apply(this, arguments);
      };
    });
    await page.evaluate(() => { $('composerMsg').textContent = ''; });
    await yes().click();
    await page.waitForTimeout(300);
    await page.evaluate(() => { renderChat = window.realRenderChat; });
    const told = (await page.locator('#composerMsg').textContent() || '').trim();
    if (!told) return 'a drawing error while the click was taken back left the customer with no word';
    return null;
  },
  // what the customer writes while the answer is on its way is the next message: the answer never erases it (2026-12-25)
  async nextMessage(page) {
    page.sent = 0; page.replyDelay = 1000; page.replyLanguage = 'en';      // the answer also changes the language of the screen
    await page.locator('#chatInput').fill('הודעה ראשונה');
    await page.locator('#chatSend').click();
    await page.waitForTimeout(150);
    await page.locator('#chatInput').fill('הודעה שנייה');
    await page.evaluate(() => submitChat());
    const said = await page.locator('#composerMsg').textContent();
    await page.waitForTimeout(1400);
    const left = await page.locator('#chatInput').inputValue(), after = await page.locator('#composerMsg').textContent();
    if (page.sent !== 1) return `expected one request, got ${page.sent}`;
    if (!/עוד עונה/.test(said || '')) return `a message sent while the answer is on its way said nothing ("${said}")`;
    if (left !== 'הודעה שנייה') return `the message written meanwhile was erased by the answer (the box holds "${left}")`;
    if ((after || '').trim()) return `the notice stayed after the answer changed the language ("${after}")`;
    page.replyDelay = 0; page.replyLanguage = null;
    await page.evaluate(() => submitChat());
    await page.waitForTimeout(300);
    if (page.sent !== 2) return 'the second message did not go out after the answer';
    if (await page.locator('#chatInput').inputValue()) return 'a message that was sent stayed in the box';
    // a send that fails gives its words back before the ones written meanwhile, never instead of either
    const fail = async (written, before) => {
      page.failNext = true;
      await page.locator('#chatInput').fill('הודעה שנכשלה');
      await page.evaluate(() => { submitChat(); });
      await page.waitForTimeout(150);
      if (written) await page.locator('#chatInput').fill(written);
      if (before) await page.evaluate(before);
      await page.waitForTimeout(900);
      return page.locator('#chatInput').inputValue();
    };
    const both = await fail('הודעה שלישית');
    if (both !== 'הודעה שנכשלה\nהודעה שלישית') return `after a failed send the box holds "${both}"`;
    await page.evaluate(() => { S.projectId = S.lastShownProject = 'p1'; });
    page.failNext = true;
    await page.locator('#chatInput').fill('לא');
    await page.evaluate(() => { submitChat(); });
    await page.waitForTimeout(150);
    await page.locator('#chatInput').fill('מה קורה לאחר התשלום?');
    await page.waitForTimeout(900);
    const short = await page.locator('#chatInput').inputValue();
    if (short !== 'לא\nמה קורה לאחר התשלום?') return `a short answer that failed was taken for a part of a word (the box holds "${short}")`;
    page.failNext = true;
    await page.locator('#chatInput').fill('אתר לחנות');
    await page.evaluate(() => { submitChat(); });
    await page.waitForTimeout(150);
    await page.locator('#chatInput').fill('אתר לחנות, עם פרחים');
    await page.waitForTimeout(900);
    const longer = await page.locator('#chatInput').inputValue();
    if (longer !== 'אתר לחנות, עם פרחים') return `a line written further while its send failed was doubled (the box holds "${longer}")`;
    const other = await fail('', () => { S.projectId = 'p2'; S.lastShownProject = 'p2'; document.getElementById('chatInput').value = ''; });
    const draft = await page.evaluate(() => projectDrafts.get('p1'));
    if (other) return `the words of a failed send landed in another project's box ("${other}")`;
    if (draft !== 'הודעה שנכשלה') return `the words of a failed send were lost with the move to another project ("${draft}")`;
    return null;
  },
  // while a message waits for its answer the screen says so: said once, gone on the answer, on an error, and in another project
  async answering(page) {
    const line = () => page.evaluate(() => document.getElementById('chatAnswering').textContent);
    await page.evaluate(() => {
      window.said = [];
      new MutationObserver(() => window.said.push(document.getElementById('chatAnswering').textContent))
        .observe(document.getElementById('chatAnswering'), { childList: true, characterData: true, subtree: true });
    });
    if (await line()) return `the line is shown before anything is sent ("${await line()}")`;
    page.replyDelay = 900;
    await page.locator('#chatInput').fill('הודעה');
    await page.evaluate(() => { submitChat(); });
    await page.waitForTimeout(200);
    const seen = await page.evaluate(() => {
      const el = document.getElementById('chatAnswering'), r = el.getBoundingClientRect();
      renderChat(); applyLang();                     // redraws while waiting are not said again
      return { role: el.getAttribute('role'), shown: r.height > 0 && r.bottom <= window.innerHeight, text: el.textContent };
    });
    if (seen.text !== 'עונה...' || !seen.shown || seen.role !== 'status') return `while waiting the line is ${JSON.stringify(seen)}`;
    await page.waitForTimeout(1100);
    if (await line()) return 'the line stayed after the answer';
    const said = await page.evaluate(() => window.said);
    page.replyDelay = 900;
    await page.locator('#chatInput').fill('הודעה');
    const wide = await page.evaluate(async () => {
      setComposerExpanded(true); submitChat();
      await new Promise(r => setTimeout(r, 200));
      const el = document.getElementById('chatAnswering'), r = el.getBoundingClientRect();
      return { on: el.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)), dialog: Boolean(el.closest('[aria-modal]')), text: el.textContent };
    });
    if (!wide.on || !wide.dialog || wide.text !== 'עונה...') return `in the wide writing box the line is ${JSON.stringify(wide)}`;
    await page.waitForTimeout(1100);
    if (await page.evaluate(() => document.getElementById('chatAnswering').closest('form') !== null)) return 'the line stayed in the box after it closed';
    if (said.length !== 2) return `the line changed ${said.length} times in one turn (${JSON.stringify(said)})`;
    page.failNext = true;
    await page.locator('#chatInput').fill('הודעה');
    await page.evaluate(() => { submitChat(); });
    await page.waitForTimeout(200);
    if (await line() !== 'עונה...') return 'the line is not shown before an error';
    await page.waitForTimeout(800);
    if (await line()) return 'the line stayed after an error';
    await page.evaluate(() => { submitChat(); });
    await page.waitForTimeout(150);
    await page.evaluate(() => { selectProject('p2'); });
    if (await line()) return 'the line of one project is shown in another';
    await page.waitForTimeout(1100);
    return null;
  },
  // a picture attached while the answer is on its way belongs to the next message
  async nextPicture(page) {
    const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64');
    const attach = name => page.locator('#attachInput').setInputFiles({ name, mimeType: 'image/png', buffer: png });
    page.replyDelay = 1000;
    await attach('one.png');
    await page.waitForTimeout(200);
    await page.locator('#chatInput').fill('הנה תמונה');
    await page.evaluate(() => { submitChat(); });
    await page.waitForTimeout(400);
    await attach('two.png');
    await page.waitForTimeout(1300);
    const left = await page.evaluate(() => VE._state.pending.map(p => p.uploadedId || 'not sent'));
    if (page.uploads !== 1) return `expected one upload, got ${page.uploads}`;
    if (JSON.stringify(left) !== '["not sent"]') return `after the answer the tray holds ${JSON.stringify(left)}, not only the picture attached meanwhile`;
    return null;
  },
  // the pictures follow their own message: through a move, a slow photo, a new project and a removal
  async pictureMoves(page) {
    const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64');
    const attach = (...names) => page.locator('#attachInput').setInputFiles(names.map(name => ({ name, mimeType: 'image/png', buffer: png })));
    const tray = () => page.evaluate(() => VE._state.pending.length);
    const send = text => page.evaluate(t => { document.getElementById('chatInput').value = t; submitChat(); }, text);
    const slowImages = () => page.evaluate(() => { const Img = window.Image; window.restoreImage = () => { window.Image = Img; };
      window.Image = function () { const i = new Img(), d = Object.getOwnPropertyDescriptor(HTMLImageElement.prototype, 'src');
        Object.defineProperty(i, 'src', { set: v => setTimeout(() => d.set.call(i, v), 900), get: () => d.get.call(i) }); return i; }; });
    const last = () => JSON.stringify((page.lastBody || {}).attachment_ids || []);
    // a slow photo, still being prepared when the answer of a message with a picture arrives
    page.replyDelay = 500;
    await attach('one.png');
    await page.waitForTimeout(200);
    await send('ראשונה');
    await slowImages();
    await attach('slow.png');
    await page.waitForTimeout(1500);
    await page.evaluate(() => window.restoreImage());
    if (await tray() !== 1) return `a photo that was still being prepared when the answer came was lost (${await tray()} in the tray)`;
    // two pictures, the first removed while it goes up: the second one is sent
    page.replyDelay = 0; page.uploadDelay = 400;
    await attach('second.png');
    await page.waitForTimeout(200);
    const before = page.uploads;
    await send('שתי תמונות');
    await page.waitForTimeout(150);
    await page.locator('#attachTray button').first().click();
    await page.waitForTimeout(1300);
    if (last() !== `["att${before + 2}"]`) return `after the first of two pictures was removed the message went with ${last()}`;
    // a move to another project while a picture goes up: nothing is sent there
    await attach('moved.png');
    await page.waitForTimeout(200);
    const sent = page.sent;
    await send('של הפרויקט הראשון');
    await page.waitForTimeout(100);
    await page.evaluate(() => { selectProject('p2'); });
    await page.waitForTimeout(1000);
    const draft = await page.evaluate(() => projectDrafts.get('p1'));
    if (page.sent !== sent) return 'the message of one project was sent in another';
    if (draft !== 'של הפרויקט הראשון') return `the words of the move were lost ("${draft}")`;
    // there and back while the picture goes up: the words are not sent without it, and wait in the box
    await page.evaluate(() => selectProject('p1'));
    await attach('back.png');
    await page.waitForTimeout(200);
    await send('הלוך וחזור');
    await page.waitForTimeout(100);
    await page.evaluate(async () => { await selectProject('p2'); await selectProject('p1'); });
    await page.waitForTimeout(700);
    const box = await page.locator('#chatInput').inputValue();
    if (page.sent !== sent || box !== 'הלוך וחזור') return `after a move there and back: ${page.sent - sent} sent, the box holds "${box}"`;
    // the only picture, with no words, removed while it goes up: nothing is sent
    await attach('only.png');
    await page.waitForTimeout(200);
    await send('');
    await page.waitForTimeout(100);
    await page.locator('#attachTray button').first().click();
    await page.waitForTimeout(700);
    if (page.sent !== sent) return 'an empty message was sent after its only picture was removed';
    // a picture still being prepared on the first screen does not land in the project opened meanwhile
    page.uploadDelay = 0;
    await page.evaluate(() => selectProject(''));
    await slowImages();
    await attach('welcome.png');
    await page.evaluate(() => selectProject('p2'));
    await page.waitForTimeout(1200);
    await page.evaluate(() => window.restoreImage());
    if (await tray()) return 'a picture chosen on the first screen landed in another project';
    // a move while the new project loads: its first words are its draft
    await page.evaluate(() => selectProject(''));
    page.projectsDelay = 500;
    await send('מילים ראשונות');
    await page.waitForTimeout(250);
    await page.evaluate(() => { selectProject('p2'); });
    await page.waitForTimeout(900);
    const first = await page.evaluate(() => projectDrafts.get('p3'));
    if (page.sent !== sent) return 'the first message of a new project was sent in another';
    if (first !== 'מילים ראשונות') return `the first words of a new project were lost ("${first}")`;
    page.projectsDelay = 0;
    // the first message of a new project, with a picture
    await page.evaluate(() => { projectDrafts.clear(); return selectProject(''); });
    await attach('first.png');
    await page.waitForTimeout(200);
    const uploads = page.uploads;
    await send('פרויקט חדש עם תמונה');
    await page.waitForTimeout(900);
    if (last() !== `["att${uploads + 1}"]`) return `the first message of a new project went with ${last()} instead of its picture`;
    return null;
  },
  async expandedWriting(page) {
    const text = ('מפרט ארוך למסעדה עם תיאור מדויק של המנות, השעות, ההזמנות והאווירה. ').repeat(100);
    const input = page.locator('#chatInput'), expand = page.locator('#chatExpand');
    await input.fill(text);
    if (!(await input.inputValue()).endsWith('האווירה. ')) return 'the long draft was not kept in the writing field';
    await expand.click();
    const opened = await page.evaluate(() => {
      const form = document.getElementById('chatForm'), box = document.getElementById('chatInput');
      const bounds = form.getBoundingClientRect(), inputBounds = box.getBoundingClientRect();
      return {
        expanded: form.classList.contains('composerExpanded'),
        pressed: document.getElementById('chatExpand').getAttribute('aria-pressed'),
        height: Math.round(inputBounds.height),
        top: Math.round(bounds.top),
        bottom: Math.round(bounds.bottom),
        viewport: Math.round(window.visualViewport.height),
        value: box.value
      };
    });
    if (!opened.expanded || opened.pressed !== 'true') return 'the expand button did not open the long-writing mode';
    if (opened.height <= 192) return `the expanded field is still ${opened.height}px tall`;
    if (opened.top < 0 || opened.bottom > opened.viewport + 2) return `the expanded field leaves the visible screen (${JSON.stringify(opened)})`;
    if (opened.value !== text) return 'expanding changed the draft';
    if (await page.locator('#chatForm').getAttribute('aria-modal') !== 'true') return 'the expanded composer is not a modal dialog';
    if (!await page.locator('#chatForm').getAttribute('aria-label')) return 'the expanded dialog has no accessible name';
    const background = await page.evaluate(() => {
      const backdrop = document.getElementById('composerBackdrop');
      const box = backdrop.getBoundingClientRect();
      return { hidden: backdrop.hidden, width: box.width, height: box.height,
               viewportWidth: window.innerWidth, viewportHeight: window.innerHeight };
    });
    if (background.hidden || background.width < background.viewportWidth || background.height < background.viewportHeight)
      return `the background is not covered by the expanded dialog (${JSON.stringify(background)})`;
    await page.locator('#chatSend').focus();
    await page.keyboard.press('Tab');
    if (!await page.evaluate(() => document.getElementById('chatForm').contains(document.activeElement)))
      return 'Tab escapes the expanded composer';
    await page.evaluate(() => applyLang());
    const collapseLabel = await expand.getAttribute('aria-label');
    if (!/חזרה|Return|العودة/.test(collapseLabel || '')) return `a language refresh restored the expand label (${collapseLabel})`;
    const short = await page.evaluate(() => {
      Object.defineProperty(window, 'visualViewport', { configurable: true, value: {
        height: 160, width: 390, offsetTop: 37, offsetLeft: 11
      } });
      document.getElementById('chatForm').classList.add('composerHero');
      syncViewport();
      const form = document.getElementById('chatForm').getBoundingClientRect();
      const field = document.getElementById('chatInput').getBoundingClientRect();
      return {
        formTop: Math.round(form.top), formBottom: Math.round(form.bottom),
        formLeft: Math.round(form.left), formRight: Math.round(form.right),
        fieldTop: Math.round(field.top), fieldBottom: Math.round(field.bottom)
      };
    });
    if (short.formTop < 48 || short.formBottom > 198)
      return `the expanded form does not follow the visual viewport origin (${JSON.stringify(short)})`;
    if (short.formLeft !== 23 || short.formRight !== 389)
      return `the expanded form does not follow horizontal visual-viewport panning (${JSON.stringify(short)})`;
    if (short.fieldTop < short.formTop || short.fieldBottom > short.formBottom)
      return `the textarea overflows a keyboard-reduced viewport (${JSON.stringify(short)})`;
    await expand.click();
    const closed = await page.evaluate(() => ({
      expanded: document.getElementById('chatForm').classList.contains('composerExpanded'),
      height: Math.round(document.getElementById('chatInput').getBoundingClientRect().height),
      value: document.getElementById('chatInput').value
    }));
    if (closed.expanded || closed.height > 192) return `collapsing did not restore the compact field (${JSON.stringify(closed)})`;
    if (closed.value !== text) return 'collapsing changed the draft';
    await page.evaluate(() => {
      S.chat.fallback = true;
      window.savedApiForComposer = api;
      api = async () => { throw new Error('offline test'); };
    });
    await input.fill('טיוטת fallback');
    await expand.click();
    await page.locator('#chatSend').click();
    await page.waitForTimeout(500);
    if (!await page.evaluate(() => document.getElementById('chatForm').classList.contains('composerExpanded')))
      return 'a failed fallback unexpectedly closed the composer';
    const error = await page.evaluate(() => {
      const form = document.getElementById('chatForm'), message = document.getElementById('composerMsg');
      return { inside: form.contains(message), text: message.textContent, hidden: message.hidden,
               display: getComputedStyle(message).display, draft: document.getElementById('chatInput').value };
    });
    if (!error.inside || !error.text || error.hidden || error.display === 'none')
      return `a fallback error is hidden outside the expanded dialog (${JSON.stringify(error)})`;
    if (error.draft !== 'טיוטת fallback') return 'a failed fallback lost the draft';
    await page.locator('#chatSend').focus();
    await page.evaluate(() => document.getElementById('chatSend').disabled = true);
    await page.keyboard.press('Tab');
    if (!await page.evaluate(() => document.getElementById('chatForm').contains(document.activeElement)))
      return 'Tab escapes while the focused send button is disabled';
    await page.evaluate(() => document.getElementById('chatSend').disabled = false);
    const shortError = await page.evaluate(() => {
      const form = document.getElementById('chatForm').getBoundingClientRect();
      const field = document.getElementById('chatInput').getBoundingClientRect();
      return { formTop: Math.round(form.top), formBottom: Math.round(form.bottom),
               fieldTop: Math.round(field.top), fieldBottom: Math.round(field.bottom),
               fieldHeight: Math.round(field.height) };
    });
    if (shortError.fieldHeight < 30 || shortError.fieldTop < shortError.formTop || shortError.fieldBottom > shortError.formBottom)
      return `the retained error makes the draft unusable in the short viewport (${JSON.stringify(shortError)})`;
    await page.evaluate(() => { api = window.savedApiForComposer; });
    await page.locator('#chatSend').click();
    await page.waitForTimeout(500);
    if (await page.evaluate(() => document.getElementById('chatForm').classList.contains('composerExpanded')))
      return 'the successful fallback left the expanded composer open';
    if (await input.inputValue()) return 'the successful fallback did not keep the sent draft cleared';
    const role = await page.locator('#chatForm').getAttribute('role');
    if (role === 'dialog') return 'the successful fallback left modal semantics active';
    if (!await page.evaluate(() => document.getElementById('composerMsgAnchor').nextElementSibling ===
        document.getElementById('composerMsg'))) return 'the error region was not restored after collapse';
    return null;
  },
};

// 2026-12-25: 38 planted faults one after another took 184 s in CI, and the step stops at 3 minutes. The same work runs in
// PARTS processes at once, each with its own browser: every part runs its share of the checks and of the faults, and the
// parent fails when a part fails, dies, or when the shares do not add up to all of them.
// PHONE_CHAT_PARTS=1 runs everything in one process, one after another (to look into a failure).
const PARTS = Number(process.env.PHONE_CHAT_PARTS || 4);
const PART = process.env.PHONE_CHAT_PART === undefined ? null : Number(process.env.PHONE_CHAT_PART);
if (PART !== null && Number(process.env.PHONE_CHAT_PARENT) !== process.ppid) throw new Error('PHONE_CHAT_PART is set by the check itself, for its own parts');
if (!Number.isInteger(PARTS) || PARTS < 1 || PARTS > 8) throw new Error(`PHONE_CHAT_PARTS must be 1 to 8, not ${process.env.PHONE_CHAT_PARTS}`);
const share = (list, part) => list.filter((_, i) => i % PARTS === (part || 0));
function inParts() {
  const { spawn } = require('child_process');
  const run = part => new Promise(done => {
    const child = spawn(process.execPath, [__filename], { env: { ...process.env, PHONE_CHAT_PART: String(part), PHONE_CHAT_PARENT: String(process.pid) } });
    let out = '';
    child.stdout.on('data', d => { out += d; }); child.stderr.on('data', d => { out += d; });
    child.on('error', e => done({ code: 1, out: String(e) }));
    child.on('close', code => done({ code, out }));
  });
  return Promise.all(Array.from({ length: PARTS }, (_, part) => run(part))).then(results => {
    const count = word => results.reduce((n, r) => n + (r.out.match(new RegExp(`^part done: .*\\b(\\d+) ${word}`, 'm')) || [0, 0])[1] * 1, 0);
    for (const r of results) process.stdout.write(r.out);
    const wanted = [Object.keys(CHECKS).length * 2, FAULTS.length], ran = [count('checks'), count('faults')];
    const bad = results.filter(r => r.code !== 0).length;
    if (bad || ran[0] !== wanted[0] || ran[1] !== wanted[1]) {
      console.log(`::error title=phone chat::${bad} of ${PARTS} parts failed; ran ${ran[0]}/${wanted[0]} checks and ${ran[1]}/${wanted[1]} faults`);
      process.exit(1);
    }
    // the totals alone let work done twice hide work not done: every check on each device and every fault, by name, once
    const all = [...Object.keys(CHECKS).flatMap(name => [`check ${name}/phone`, `check ${name}/computer`]), ...FAULTS.map(f => `fault ${f.id}`)];
    const did = results.flatMap(r => [...r.out.matchAll(/^part did: (.+)$/gm)].map(m => m[1]));
    const wrong = [...new Set([...all, ...did])].map(unit => [unit, did.filter(d => d === unit).length]).filter(([unit, n]) => n !== 1 || !all.includes(unit));
    if (wrong.length) {
      console.log(`::error title=phone chat::every check and fault must run exactly once: ${wrong.map(([unit, n]) => `${unit} ran ${n} times`).join('; ')}`);
      process.exit(1);
    }
    console.log(`::notice title=phone chat::${wanted[0] / 2} checks hold on the phone and the computer; ${ran[1]}/${wanted[1]} faults caught, in ${PARTS} parts`);
    process.exit(0);
  });
}

(async () => {
  if (PART === null && PARTS > 1) return inParts();
  const mine = new Set(share([true, false].flatMap(phone => Object.keys(CHECKS).map(name => `${name}/${phone}`)), PART));
  const myFaults = new Set(share(FAULTS, PART).map(f => f.id));
  let didChecks = 0, didFaults = 0;       // what this part really did, not what it was given
  const browser = await chromium.launch(browserOptions);
  const failures = [];
  try {
    const real = served(null);
    for (const phone of [true, false]) for (const [name, check] of Object.entries(CHECKS)) {
      if (!mine.has(`${name}/${phone}`)) continue;
      const page = await open(browser, real, phone);
      const problem = await check(page, phone);
      await page.context().close();
      if (problem) failures.push(`${name} (${phone ? 'phone' : 'computer'}): ${problem}`);
      didChecks += 1;
      if (PART !== null) console.log(`part did: check ${name}/${phone ? 'phone' : 'computer'}`);
    }
    for (const f of FAULTS) {
      if (!myFaults.has(f.id)) continue;
      const page = await open(browser, served(f), true);
      const problem = await CHECKS[f.check](page, true);
      await page.context().close();
      if (!problem) failures.push(`fault ${f.id} was NOT caught by "${f.check}"`);
      else console.log(`::notice title=phone chat fault::${f.id}: caught (${problem.slice(0, 90)})`);
      didFaults += 1;
      if (PART !== null) console.log(`part did: fault ${f.id}`);
    }
  } finally { await browser.close(); }
  if (failures.length) { for (const f of failures) console.log(`::error title=phone chat::${f}`); process.exit(1); }
  if (PART !== null) return console.log(`part done: ${didChecks} checks ${didFaults} faults`);
  console.log(`::notice title=phone chat::${Object.keys(CHECKS).length} checks hold on the phone and the computer; `
    + `${FAULTS.length}/${FAULTS.length} faults caught`);
})().catch(e => { console.error(e); process.exit(1); });
