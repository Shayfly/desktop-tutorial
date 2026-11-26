/* The sign-in card's provider buttons: Google, Apple, Microsoft, Facebook (the owner, 2026-11-26).
   - Only the providers the server reports as configured are shown (GET /api/v28/auth/oauth/providers). With none,
     the card is exactly what it was: the container stays hidden.
   - A button is a plain link to /api/v28/auth/oauth/<provider>/start, built here from the provider's key; the server
     sends the browser to the provider and back, and sets the same session cookie a password sign-in sets.
   - When a provider sends the person back with ?signin=<code>, the card says it in plain words in the page's language
     (Hebrew, English, Arabic), with no technical term, and the code is removed from the address bar.
   This file owns nothing else on the page; it reads the language from <html lang> (set by app.js). */
(function (root) {
  'use strict';
  const ORDER = ['google', 'apple', 'microsoft', 'facebook'];
  const NAMES = { google: 'Google', apple: 'Apple', microsoft: 'Microsoft', facebook: 'Facebook' };
  const TEXT = {
    he: {
      group: 'כניסה מהירה',
      continueWith: n => `המשך עם ${n}`,
      or: 'או עם אימייל וסיסמה',
      cancelled: n => `הכניסה עם ${n} בוטלה. אפשר לנסות שוב, או להיכנס עם אימייל וסיסמה.`,
      expired: () => 'הכניסה לא הושלמה בזמן, או שהקישור כבר שומש. נסו שוב.',
      failed: n => `לא הצלחנו להשלים את הכניסה עם ${n}. נסו שוב, או היכנסו עם אימייל וסיסמה.`,
      password_required: n => `כבר יש חשבון עם האימייל הזה. היכנסו אליו פעם אחת עם הסיסמה שלו, ומאז אפשר יהיה להיכנס אליו גם עם ${n}.`,
      unavailable: () => 'החשבון הזה לא זמין לכניסה כרגע.',
      rate_limited: () => 'היו יותר מדי ניסיונות כניסה. נסו שוב בעוד כמה דקות.',
      conflict: n => `החשבון הזה כבר מחובר לחשבון ${n} אחר. היכנסו עם החשבון שחובר.`,
      not_configured: n => `הכניסה עם ${n} עוד לא זמינה. היכנסו עם אימייל וסיסמה.`,
    },
    en: {
      group: 'Quick sign-in',
      continueWith: n => `Continue with ${n}`,
      or: 'or with email and password',
      cancelled: n => `Signing in with ${n} was cancelled. You can try again, or sign in with your email and password.`,
      expired: () => 'The sign-in was not finished in time, or the link was already used. Please try again.',
      failed: n => `We could not finish signing you in with ${n}. Please try again, or sign in with your email and password.`,
      password_required: n => `There is already an account with this email. Sign in to it once with its password, and from then on you can also sign in with ${n}.`,
      unavailable: () => 'This account cannot be signed in to right now.',
      rate_limited: () => 'There were too many sign-in attempts. Please try again in a few minutes.',
      conflict: n => `This account is already connected to another ${n} account. Sign in with the one that is connected.`,
      not_configured: n => `Signing in with ${n} is not available yet. Please sign in with your email and password.`,
    },
    ar: {
      group: 'تسجيل دخول سريع',
      continueWith: n => `المتابعة باستخدام ${n}`,
      or: 'أو بالبريد الإلكتروني وكلمة المرور',
      cancelled: n => `تم إلغاء تسجيل الدخول باستخدام ${n}. يمكنكم المحاولة مرة أخرى، أو الدخول بالبريد الإلكتروني وكلمة المرور.`,
      expired: () => 'لم يكتمل تسجيل الدخول في الوقت المحدد، أو أن الرابط استُخدم من قبل. حاولوا مرة أخرى.',
      failed: n => `لم نتمكن من إكمال تسجيل الدخول باستخدام ${n}. حاولوا مرة أخرى، أو ادخلوا بالبريد الإلكتروني وكلمة المرور.`,
      password_required: n => `يوجد حساب بهذا البريد الإلكتروني. ادخلوا إليه مرة واحدة بكلمة المرور الخاصة به، وبعدها يمكنكم الدخول إليه أيضًا باستخدام ${n}.`,
      unavailable: () => 'لا يمكن الدخول إلى هذا الحساب حاليًا.',
      rate_limited: () => 'كانت هناك محاولات دخول كثيرة. حاولوا مرة أخرى بعد بضع دقائق.',
      conflict: n => `هذا الحساب مرتبط بالفعل بحساب ${n} آخر. ادخلوا بالحساب المرتبط.`,
      not_configured: n => `تسجيل الدخول باستخدام ${n} غير متاح بعد. ادخلوا بالبريد الإلكتروني وكلمة المرور.`,
    },
  };
  const NOTES = new Set(['password_required']);     // information, not a failure

  function lang(code) { return TEXT[code] ? code : 'he'; }
  function startPath(key) { return ORDER.includes(key) ? `/api/v28/auth/oauth/${key}/start` : null; }

  /** The buttons to show, in the fixed order, from the server's list. Unknown keys are dropped. */
  function offered(payload) {
    const keys = new Set(((payload && payload.providers) || []).map(p => p && p.key));
    return ORDER.filter(k => keys.has(k));
  }

  /** The sentence for a ?signin= code, or null for a code this page does not know (never shown raw). */
  function messageFor(code, provider, language) {
    const t = TEXT[lang(language)];
    const fn = Object.prototype.hasOwnProperty.call(t, code) && !['group', 'continueWith', 'or'].includes(code) ? t[code] : null;
    if (!fn) return null;
    return { text: fn(NAMES[provider] || (language === 'en' ? 'this provider' : language === 'ar' ? 'هذا المزود' : 'הספק')),
             note: NOTES.has(code) };
  }

  // ---- the logos: each provider's own mark, drawn with presentation attributes (no inline style: CSP) ----
  const SVG = 'http://www.w3.org/2000/svg';
  const LOGOS = {
    google: { box: '0 0 48 48', shapes: [
      ['path', { fill: '#EA4335', d: 'M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z' }],
      ['path', { fill: '#4285F4', d: 'M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z' }],
      ['path', { fill: '#FBBC05', d: 'M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z' }],
      ['path', { fill: '#34A853', d: 'M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z' }],
    ] },
    apple: { box: '0 0 24 24', shapes: [
      ['path', { fill: 'currentColor', d: 'M12.152 6.896c-.948 0-2.415-1.078-3.96-1.04-2.04.027-3.91 1.183-4.961 3.014-2.117 3.675-.546 9.103 1.519 12.09 1.013 1.454 2.208 3.09 3.792 3.039 1.52-.065 2.09-.987 3.935-.987 1.831 0 2.35.987 3.96.948 1.637-.026 2.676-1.48 3.676-2.948 1.156-1.688 1.636-3.325 1.662-3.415-.039-.013-3.182-1.221-3.22-4.857-.026-3.04 2.48-4.494 2.597-4.559-1.429-2.09-3.623-2.324-4.39-2.376-2-.156-3.675 1.09-4.61 1.09zM15.53 3.83c.843-1.012 1.4-2.427 1.245-3.83-1.207.052-2.662.805-3.532 1.818-.78.896-1.454 2.338-1.273 3.714 1.338.104 2.715-.688 3.559-1.701' }],
    ] },
    microsoft: { box: '0 0 21 21', shapes: [
      ['rect', { x: '1', y: '1', width: '9', height: '9', fill: '#F25022' }],
      ['rect', { x: '11', y: '1', width: '9', height: '9', fill: '#7FBA00' }],
      ['rect', { x: '1', y: '11', width: '9', height: '9', fill: '#00A4EF' }],
      ['rect', { x: '11', y: '11', width: '9', height: '9', fill: '#FFB900' }],
    ] },
    facebook: { box: '0 0 24 24', shapes: [
      ['path', { fill: 'currentColor', d: 'M9.101 23.691v-7.98H6.627v-3.667h2.474v-1.58c0-4.085 1.848-5.978 5.858-5.978.401 0 .955.042 1.468.103a8.68 8.68 0 0 1 1.141.195v3.325a8.623 8.623 0 0 0-.653-.036 26.805 26.805 0 0 0-.733-.009c-.707 0-1.259.096-1.675.309a1.686 1.686 0 0 0-.679.622c-.258.42-.374.995-.374 1.752v1.297h3.919l-.386 2.103-.287 1.564h-3.246v8.245C19.396 23.238 24 18.179 24 12.044c0-6.627-5.373-12-12-12s-12 5.373-12 12c0 5.628 3.874 10.35 9.101 11.647Z' }],
    ] },
  };

  function logo(doc, key) {
    const spec = LOGOS[key];
    const svg = doc.createElementNS(SVG, 'svg');
    svg.setAttribute('viewBox', spec.box);
    svg.setAttribute('aria-hidden', 'true');
    svg.setAttribute('focusable', 'false');
    for (const [tag, attrs] of spec.shapes) {
      const el = doc.createElementNS(SVG, tag);
      for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
      svg.appendChild(el);
    }
    return svg;
  }

  function render(doc, box, keys) {
    const language = lang(doc.documentElement.lang);
    const t = TEXT[language];
    box.replaceChildren();
    if (!keys.length) { box.hidden = true; return; }
    box.setAttribute('role', 'group');
    box.setAttribute('aria-label', t.group);
    for (const key of keys) {
      const a = doc.createElement('a');
      a.className = `socialBtn socialBtn-${key}`;
      a.href = startPath(key);
      a.dataset.provider = key;
      const label = doc.createElement('span');
      label.textContent = t.continueWith(NAMES[key]);
      a.append(logo(doc, key), label);
      box.appendChild(a);
    }
    const or = doc.createElement('p');
    or.className = 'socialOr';
    or.textContent = t.or;
    box.appendChild(or);
    box.hidden = false;
  }

  function showReturn(doc, win) {
    const params = new URLSearchParams(win.location.search);
    const code = params.get('signin');
    if (!code) return;
    const provider = params.get('provider') || '';
    const msg = doc.getElementById('authMsg');
    const said = messageFor(code, provider, doc.documentElement.lang);
    if (msg && said) {
      msg.className = said.note ? 'msg socialNote' : 'msg';
      msg.textContent = said.text;
      if (code === 'password_required' && doc.getElementById('email')) doc.getElementById('email').focus();
    }
    params.delete('signin');
    params.delete('provider');
    const rest = params.toString();
    win.history.replaceState(null, '', win.location.pathname + (rest ? `?${rest}` : '') + win.location.hash);
    return { code, provider, text: said ? said.text : null };
  }

  function init(doc, win) {
    const box = doc.getElementById('socialSignin');
    const shown = showReturn(doc, win);
    let keys = [];
    if (box) {
      win.fetch('/api/v28/auth/oauth/providers', { credentials: 'same-origin' })
        .then(r => (r.ok ? r.json() : { providers: [] }))
        .catch(() => ({ providers: [] }))
        .then(payload => { keys = offered(payload); render(doc, box, keys); });
    }
    // app.js sets <html lang> when the language changes: say everything again in the new language (the card's message
    // only while it is still the one this file wrote: a later sign-in attempt's message is app.js's own)
    new win.MutationObserver(() => {
      if (box) render(doc, box, keys);
      const msg = doc.getElementById('authMsg');
      if (shown && shown.text && msg && msg.textContent === shown.text) {
        const said = messageFor(shown.code, shown.provider, doc.documentElement.lang);
        if (said) { msg.textContent = said.text; shown.text = said.text; }
      }
    }).observe(doc.documentElement, { attributes: true, attributeFilter: ['lang'] });
  }

  const api = { ORDER, NAMES, TEXT, offered, messageFor, startPath, render, showReturn };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root && root.document) root.document.addEventListener('DOMContentLoaded', () => init(root.document, root));
})(typeof window !== 'undefined' ? window : null);
