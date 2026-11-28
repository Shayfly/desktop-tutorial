"""FLOW: every action the approved request promises is clicked in real Chromium, and its effect is checked
(warehouse 148, competitor research; the owner, 2026-11-28: "build everything so 148AI beats every competitor").

A page can look finished and do nothing: a button with no handler, a link to "#", an anchor to an id that is not on the
page, a menu button that opens no menu, a form that sends nothing, a phone or WhatsApp link that dials a number the
customer never gave. The static gates see the markup (G11 reads the links); the browser probe (browser_probe) fills and
submits the forms. Nothing CLICKED the rest. This gate does, with the same sandbox runner and the same browser profile
as browser_probe and game_runtime (staged_script + `_run(profile='browser')`): it is not a second runner.

The actions are DERIVED, never listed by hand:
  from the rendered page   every visible link, button, menu toggle and form, enumerated in the browser at a phone and a
                           computer width (a link inside a menu is reached through its toggle); each is clicked on a
                           fresh load, and what it did is recorded: a hash change, a scroll, a changed page, a request,
                           a navigation (with its status), a popup, a dialog, an opened aria-expanded, an external
                           address (every request that leaves the product is aborted and recorded, so nothing real is
                           contacted);
  from the approved facts  fact_canon.build_canon(the approved request): each phone must have a tel: link that dials
                           it, WhatsApp (when the request names it) a link that opens a chat with a phone of the canon,
                           a shown e-mail a mailto: link; and every tel:, mailto: and WhatsApp link or form action the
                           page has must point at an approved fact.

Codes (each is written for the repair model here, and for the customer in gate_words):
  FLOW_DEAD_BUTTON       a button was clicked and nothing changed
  FLOW_DEAD_LINK         a link to "#", to javascript:, or whose click is cancelled, changed nothing
  FLOW_ANCHOR_MISSING    a link to #name, and no visible element of the page has that name
  FLOW_LINK_BROKEN       a link inside the product answered 4xx or 5xx
  FLOW_FORM_NO_ACTION    a form was filled and sent and nothing happened (no action, or an action that answers an error)
  FLOW_MENU_DEAD         a menu button that opens nothing, or names (aria-controls) an element that does not exist
  FLOW_CONTACT_MISMATCH  a tel:, mailto: or WhatsApp address that is not one of the approved facts
  FLOW_CONTACT_MISSING   an approved phone, WhatsApp or shown e-mail that no link of the page reaches

What this does NOT prove: that the effect is the RIGHT one (a button that shows a wrong message), only that it is not
nothing; and it cannot see an action the page reaches only by a keyboard or a hover. A page that changes by itself while
it is watched (a moving banner) makes a click on it undecidable: that action is NOT_RUN, said and listed, never passed.

Per-criterion attribution (warehouse 106): a finding is attributed only to the approved acceptance criteria whose own
text names the thing it is about (its phone number, its address, its label, its anchor); never to all of them. A criterion
no finding names is not marked passed by this gate: it is not judged by it.

Bounded: two viewports, MAX_ACTIONS actions each, WALL_SECONDS at most, MAX_FINDINGS kept. A new gate enters at warn
(skill_units.gate.CALIBRATING, the owner's rule of 2026-11-16): its findings go to the log and to the evidence of every
build, and it blocks only after three calibration builds. OMNI_GATE_FLOW = block | warn | off; any other value raises.
An action not clicked (the cap, the wall, a form that could not be filled) is listed as not_run with its reason.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import replace
from urllib.parse import unquote, urlsplit

from .sandbox_script import staged_script

GATE = 'FLOW'
ACCEPTANCE_PREFIX = 'gate-FLOW-'
CODES = ('FLOW_DEAD_BUTTON', 'FLOW_DEAD_LINK', 'FLOW_ANCHOR_MISSING', 'FLOW_LINK_BROKEN', 'FLOW_FORM_NO_ACTION',
         'FLOW_MENU_DEAD', 'FLOW_CONTACT_MISMATCH', 'FLOW_CONTACT_MISSING')
VIEWPORTS = {'phone': (390, 844, True), 'desktop': (1280, 800, False)}
MAX_ACTIONS = 40                # actions clicked per viewport
MAX_ENUM = 80                   # elements looked at per page state
WALL_SECONDS = 90               # per viewport
SETTLE_MS = 450                 # what a click may take to show its effect (a menu's own animation)
AMBIENT_MS = 250                # how long the page is watched alone before a click
MAX_FINDINGS = 40
MAX_TEXT = 20000
CLICK_TIMEOUT_MS = 2500
_LOG = logging.getLogger(__name__)

# Runs inside the sandbox (browser profile). argv[1] = viewport name. Prints one line: "CLICK-FLOW <json>".
_PROBE = r'''
import json, os, subprocess, sys, tempfile, time, urllib.request
VIEW = #VIEWPORTS#[sys.argv[1]]
MAX_ACTIONS, MAX_ENUM, WALL_S, SETTLE_MS, AMBIENT_MS, CLICK_MS, MAX_TEXT = #LIMITS#
START = time.time()
c = json.load(open(".omni/project.json"))
port = int(c["port"])
scratch = (os.environ.get("OMNI_SCRATCH_DIR") or tempfile.gettempdir())
env = dict(os.environ, PORT=str(port), HOME=scratch, DATA_DIR=scratch, PYTHONDONTWRITEBYTECODE="1")
srv = subprocess.Popen(c["start"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
base = "http://127.0.0.1:%d" % port
out = {"viewport": sys.argv[1], "started": False, "errors": [], "links": [], "text": "", "actions": [], "not_run": [], "enumerated": 0}
for _ in range(40):
    try:
        urllib.request.urlopen(base + c.get("health_path", "/"), timeout=2); out["started"] = True; break
    except Exception:
        if srv.poll() is not None: break
        time.sleep(0.5)
ENUM = """(max) => {
  const vis = (el) => { const s = getComputedStyle(el); const r = el.getBoundingClientRect();
    return s.display !== 'none' && s.visibility !== 'hidden' && parseFloat(s.opacity || '1') > 0.05 && r.width > 0 && r.height > 0; };
  for (const old of document.querySelectorAll('[data-omni-flow]')) old.removeAttribute('data-omni-flow');
  const seen = new Set(); const out = []; let n = 0;
  const add = (el, tag, text, href) => {
    const key = [tag, href, text, el.id || '', el.getAttribute('action') || ''].join('|');
    if (seen.has(key) || out.length >= max) return;
    seen.add(key); el.setAttribute('data-omni-flow', String(n));
    out.push({n: n++, key: key, tag: tag, text: text, href: href, id: el.id || '', role: el.getAttribute('role') || '',
      expanded: el.getAttribute('aria-expanded'), controls: el.getAttribute('aria-controls') || '',
      label: el.getAttribute('aria-label') || '', same_origin: tag === 'a' ? el.origin === location.origin : null,
      target: el.getAttribute('target') || '', download: el.hasAttribute('download'),
      action: tag === 'form' ? (el.getAttribute('action') || '') : null,
      method: tag === 'form' ? (el.getAttribute('method') || 'get').toLowerCase() : null,
      anchor: (tag === 'a' && href && href.charAt(0) === '#' && href.length > 1) ? href.slice(1) : null}); };
  const label = (el) => { const t = (el.innerText || el.value || '').replace(/\\s+/g, ' ').trim(); const a = (el.getAttribute('aria-label') || el.title || '').trim();
    return (/[\\p{L}\\p{N}]/u.test(t) ? t : (a || t)).slice(0, 80); };
  const sel = 'a[href], button, [role=button], input[type=button], input[type=submit], summary, [onclick], [aria-expanded], [aria-controls]';
  for (const el of document.querySelectorAll(sel)) {
    if (el.disabled || !vis(el)) continue;
    const tag = el.tagName.toLowerCase();
    if ((tag === 'button' || tag === 'input') && el.type === 'submit' && el.closest('form')) continue;
    add(el, tag, label(el), tag === 'a' ? el.getAttribute('href') : null);
  }
  for (const f of document.forms) { if (!vis(f)) continue;
    const b = f.querySelector('[type=submit], button:not([type])');
    add(f, 'form', b ? label(b) : (f.id || f.getAttribute('name') || ''), null); }
  return out; }"""
LINKS = """() => [...document.querySelectorAll('a[href]')].map(a => a.getAttribute('href')).slice(0, 300)"""
TEXT = """(max) => (document.body.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, max)"""
ANCHOR = """(id) => { let name = id; try { name = decodeURIComponent(id); } catch (e) {}
  if (name === 'top') return {exists: true, visible: true};
  const e = document.getElementById(name) || document.getElementsByName(name)[0];
  if (!e) return {exists: false, visible: false};
  const s = getComputedStyle(e); const r = e.getBoundingClientRect();
  return {exists: true, visible: s.display !== 'none' && s.visibility !== 'hidden' && !e.hidden && (r.width > 0 || r.height > 0)}; }"""
ELSTATE = """(n) => { const el = document.querySelector('[data-omni-flow="' + n + '"]'); if (!el) return null;
  const cid = el.getAttribute('aria-controls'); const ctl = cid ? document.getElementById(cid) : null;
  let shown = null;
  if (ctl) { const s = getComputedStyle(ctl); const r = ctl.getBoundingClientRect();
    shown = s.display !== 'none' && s.visibility !== 'hidden' && r.width > 0 && r.height > 0 && !ctl.hidden; }
  return {expanded: el.getAttribute('aria-expanded'), ctl_exists: cid ? !!ctl : null, ctl_shown: shown}; }"""
RECORD = """(arg) => { const f = window.__omniFlow = {mut: 0, opens: [], ev: null, submit: null, page_prevented: null, hash: location.hash, y: scrollY, x: scrollX};
  if (arg.protocol) { const el = document.querySelector('[data-omni-flow="' + arg.n + '"]');
    if (el) el.addEventListener('click', (e) => { f.page_prevented = e.defaultPrevented; e.preventDefault(); }); }
  window.open = (u) => { f.opens.push(String(u || '')); return null; };
  new MutationObserver((list) => { for (const m of list) if (!(m.type === 'attributes' && /^data-omni-flow/.test(m.attributeName))) f.mut++; })
    .observe(document, {attributes: true, childList: true, characterData: true, subtree: true});
  window.addEventListener('click', (e) => { f.ev = e; }, true);
  window.addEventListener('submit', (e) => { f.submit = e; }, true);
  return true; }"""
STATE = """() => { const f = window.__omniFlow; if (!f) return null;
  return {mut: f.mut, hash: location.hash, hash0: f.hash, dy: Math.abs(scrollY - f.y) + Math.abs(scrollX - f.x), opens: f.opens.slice(0, 3),
    prevented: f.page_prevented !== null ? f.page_prevented : (f.ev ? f.ev.defaultPrevented : null), submitted: !!f.submit, submit_prevented: f.submit ? f.submit.defaultPrevented : null}; }"""
FILL = """(n) => { const f = document.querySelector('[data-omni-flow="' + n + '"]'); if (!f || f.tagName !== 'FORM') return {filled: 0, valid: null, has_submit: false};
  let k = 0;
  for (const el of f.elements) {
    if (el.disabled || el.type === 'hidden' || el.type === 'submit' || el.type === 'button' || el.type === 'file') continue;
    const key = ((el.name || '') + ' ' + (el.id || '') + ' ' + (el.placeholder || '')).toLowerCase(); let v = null;
    if (el.tagName === 'SELECT') { const o = [...el.options].find(o => o.value && !o.disabled); if (o) v = o.value; }
    else if (el.type === 'checkbox' || el.type === 'radio') { if (el.required || el.type === 'radio') { el.checked = true; k++; } continue; }
    else if (el.type === 'number' || el.type === 'range') { const lo = el.min !== '' ? Number(el.min) : 1; const hi = el.max !== '' ? Number(el.max) : lo + 10; v = String(Math.min(hi, Math.max(lo, lo + 1))); }
    else if (el.type === 'date') { const d = new Date(); d.setDate(d.getDate() + 2); v = d.toISOString().slice(0, 10); }
    else if (el.type === 'time') v = '10:00';
    else if (el.type === 'email' || /mail/.test(key)) v = 'user1@example.com';
    else if (el.type === 'tel' || /phone|tel|טלפון|נייד/.test(key)) v = '0501234510';
    else if (el.type === 'url') v = 'https://example.com/1';
    else if (el.type === 'password') v = 'Passw0rd-1';
    else v = 'בדיקה 1';
    if (v !== null) { el.value = v; el.dispatchEvent(new Event('input', {bubbles: true})); el.dispatchEvent(new Event('change', {bubbles: true})); k++; }
  }
  const b = f.querySelector('[type=submit], button:not([type])'); if (b) b.setAttribute('data-omni-flow-submit', '1');
  return {filled: k, valid: f.checkValidity(), has_submit: !!b}; }"""
MENU_WORDS = "(?:menu|nav|burger|hamburger|תפריט|ניווט)"
IN_FORM_SUBMIT = """(n) => !!document.querySelector('[data-omni-flow="' + n + '"] [data-omni-flow-submit]')"""
REQUEST_SUBMIT = """(n) => document.querySelector('[data-omni-flow="' + n + '"]').requestSubmit()"""
if out["started"]:
    import re
    from urllib.parse import urlsplit
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=os.environ.get("OMNI_CHROMIUM", "/usr/bin/chromium"),
                              args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"])
        ctx = b.new_context(viewport={"width": VIEW[0], "height": VIEW[1]}, is_mobile=VIEW[2], has_touch=VIEW[2], locale="he-IL")
        ext, resp, dialogs, popups, downloads = [], [], [], [], []
        def on_route(route):
            u = route.request.url
            if u.startswith(base) or u.startswith("data:") or u.startswith("blob:") or u.startswith("about:"):
                route.continue_()
            else:
                ext.append(u[:200]); route.abort()
        ctx.route("**/*", on_route)
        page = ctx.new_page()
        page.on("pageerror", lambda e: out["errors"].append(str(e)[:300]))
        page.on("dialog", lambda d: (dialogs.append(d.type), d.dismiss()))
        ctx.on("page", lambda pg: popups.append(pg.url[:200]) if pg != page else None)
        page.on("download", lambda d: downloads.append(d.suggested_filename))
        def on_resp(r):
            if r.url.startswith(base):
                q = r.request
                resp.append({"path": urlsplit(r.url).path or "/", "status": r.status, "nav": q.is_navigation_request(),
                             "type": q.resource_type, "method": q.method})
        page.on("response", on_resp)
        def load():
            page.goto(base + "/", wait_until="load", timeout=15000)
            page.wait_for_timeout(300)
        def enum():
            return page.evaluate(ENUM, MAX_ENUM)
        def find(key):
            for d in enum():
                if d["key"] == key: return d
            return None
        def is_toggle(d):
            hay = (d["text"] + " " + d["label"] + " " + d["id"]).lower()
            return d["tag"] != "a" and d["tag"] != "form" and (d["expanded"] is not None or bool(d["controls"]) or bool(re.search(MENU_WORDS, hay)))
        def click(d):
            if d["tag"] == "form":
                if page.evaluate(IN_FORM_SUBMIT, d["n"]):
                    page.locator('[data-omni-flow-submit="1"]').first.click(timeout=CLICK_MS)
                else:
                    page.evaluate(REQUEST_SUBMIT, d["n"])
            else:
                page.locator('[data-omni-flow="%d"]' % d["n"]).first.click(timeout=CLICK_MS)
        def act(key, via):
            load()
            rec = {"key": key, "via": via, "effects": [], "navs": [], "ext": [], "opens": []}
            if via:
                v = find(via)
                if v is None:
                    rec["gone"] = "the menu button was not found on a fresh load"; return rec
                try:
                    click(v); page.wait_for_timeout(SETTLE_MS)
                except Exception as e:
                    rec["gone"] = "the menu button could not be pressed: " + str(e)[:120]; return rec
            d = find(key)
            if d is None:
                rec["gone"] = "the element was not found on a fresh load"; return rec
            rec.update({k: d[k] for k in ("tag", "text", "href", "id", "label", "expanded", "controls", "same_origin", "target",
                                          "download", "action", "method", "anchor")})
            rec["toggle"] = is_toggle(d)
            before = page.evaluate(ELSTATE, d["n"])
            if d["anchor"]:
                rec["anchor_state"] = page.evaluate(ANCHOR, d["anchor"])
            if d["tag"] == "form":
                f = page.evaluate(FILL, d["n"])
                rec["filled"], rec["valid"] = f["filled"], f["valid"]
                if f["valid"] is False:
                    rec["gone"] = "the form could not be filled in a way its own rules accept"; return rec
            page.evaluate(RECORD, {"n": d["n"], "protocol": d["tag"] == "a" and bool(re.match(r"^(?:tel|mailto|sms|callto|whatsapp):", d["href"] or "", re.I))})
            page.wait_for_timeout(AMBIENT_MS)
            rec["ambient"] = page.evaluate("() => window.__omniFlow.mut")
            page.evaluate("() => { window.__omniFlow.mut = 0; }")
            m_resp, m_ext, m_dlg, m_pop, m_dl = len(resp), len(ext), len(dialogs), len(popups), len(downloads)
            url0 = page.url.split("#")[0]
            try:
                click(d)
            except Exception as e:
                rec["unclickable"] = str(e).split("\n")[0][:160]
            page.wait_for_timeout(SETTLE_MS)
            try:
                st = page.evaluate(STATE)
            except Exception:
                st = None
            if st is not None:
                rec["prevented"], rec["submit_prevented"], rec["submitted"] = st["prevented"], st["submit_prevented"], st["submitted"]
                if st["mut"] > rec["ambient"] * 2 and st["mut"] > 0: rec["effects"].append("mutation")
                elif rec["ambient"] > 0: rec["noisy"] = True
                if st["hash"] != st["hash0"]: rec["effects"].append("hash")
                if st["dy"] > 2: rec["effects"].append("scroll")
                rec["opens"] = st["opens"]
                if st["opens"]: rec["effects"].append("open")
                after = page.evaluate(ELSTATE, d["n"])
                if before and after and (before["expanded"] != after["expanded"] or before["ctl_shown"] != after["ctl_shown"]):
                    rec["effects"].append("toggle")
                if after: rec["ctl_exists"] = after["ctl_exists"]
            else:
                rec["effects"].append("navigation")
            new = resp[m_resp:]
            rec["navs"] = [{"path": r["path"], "status": r["status"]} for r in new if r["nav"]][:3]
            if any(r["type"] in ("fetch", "xhr") for r in new): rec["effects"].append("request")
            if ext[m_ext:]:
                rec["effects"].append("external"); rec["ext"] = ext[m_ext:][:3]
            if len(dialogs) > m_dlg: rec["effects"].append("dialog")
            if len(popups) > m_pop: rec["effects"].append("popup")
            if len(downloads) > m_dl: rec["effects"].append("download")
            if st is None and rec["navs"] and urlsplit(page.url).path == urlsplit(url0).path:
                rec["effects"].remove("navigation"); rec["effects"].append("reload")
            if rec["toggle"] and rec["effects"] and not rec.get("unclickable"):
                try:
                    rec["revealed"] = [x for x in enum() if x["tag"] != "form"][:MAX_ENUM]
                except Exception:
                    rec["revealed"] = []
            return rec
        try:
            load()
            first = enum()
            out["enumerated"] = len(first)
            out["links"] = page.evaluate(LINKS)
            out["text"] = page.evaluate(TEXT, MAX_TEXT)
            queue = [(d["key"], None) for d in first]
            known = {d["key"] for d in first}
            while queue and len(out["actions"]) < MAX_ACTIONS and time.time() - START < WALL_S:
                key, via = queue.pop(0)
                rec = act(key, via)
                for x in rec.pop("revealed", []):
                    if x["key"] not in known and len(known) < MAX_ENUM * 2:
                        known.add(x["key"]); queue.append((x["key"], key))
                out["actions"].append(rec)
            for key, via in queue:
                out["not_run"].append({"key": key, "via": via, "why": "the action limit or the time limit was reached"})
        except Exception as e:
            out["errors"].append("probe: " + str(e)[:300])
        b.close()
if srv.poll() is None:
    srv.terminate()
print("CLICK-FLOW " + json.dumps(out, ensure_ascii=False))
'''
_PROBE = (_PROBE.replace('#VIEWPORTS#', repr({k: list(v) for k, v in VIEWPORTS.items()}))
          .replace('#LIMITS#', repr((MAX_ACTIONS, MAX_ENUM, WALL_SECONDS, SETTLE_MS, AMBIENT_MS, CLICK_TIMEOUT_MS, MAX_TEXT))))


def parse(stdout: str) -> dict | None:
    """The probe's one measurement line, or None when the line is missing or malformed."""
    for line in reversed(str(stdout or '').splitlines()):
        if line.startswith('CLICK-FLOW '):
            try:
                data = json.loads(line[len('CLICK-FLOW '):])
            except ValueError:
                return None
            ok = (isinstance(data, dict) and 'viewport' in data and isinstance(data.get('actions'), list)
                  and isinstance(data.get('links'), list) and isinstance(data.get('not_run'), list))
            return data if ok else None
    return None


# ---- the approved facts: the only addresses a contact link may point at ----------------------------------------------
_WHATSAPP_WORDS = re.compile(r'וואטסאפ|ווטסאפ|וואצאפ|واتساب|whats\s?app', re.I)
_WA_HOST = re.compile(r'^(?:https?://)?(?:wa\.me|api\.whatsapp\.com|web\.whatsapp\.com|wa\.link|chat\.whatsapp\.com)', re.I)
_SHORT_TOKEN = 3


class Facts:
    """The approved request's phones, e-mails and whether it names WhatsApp, read once from the fact canon."""

    def __init__(self, prompt: str):
        from .fact_canon import build_canon
        canon = build_canon(prompt or '')
        self.phones = {f.value: f.source_ref for f in canon.facts if f.key == 'phone'}
        self.emails = {f.value: f.source_ref for f in canon.facts if f.key == 'email'}
        self.whatsapp = bool(_WHATSAPP_WORDS.search(prompt or ''))
        self.hash = canon.hash

    def to_dict(self) -> dict:
        return {'phones': sorted(self.phones), 'emails': sorted(self.emails), 'whatsapp': self.whatsapp,
                'canon_hash': self.hash}


def phone_of(raw: str) -> str | None:
    """E.164 of a phone as a link writes it (digits, +, dashes), or None."""
    from .fact_canon import parse_phone
    digits = re.sub(r'[^\d+]', '', unquote(raw or ''))
    result = parse_phone(digits) if digits else None
    return result.e164 if result is not None and result.ok else None


def contact_of(href: str) -> tuple[str, str | None] | None:
    """(kind, value) of a contact address: ('tel', e164|None), ('mail', address), ('wa', e164|None), or None for a link
    that is not a contact address. A value None is an address that names no phone (a WhatsApp group or message link)."""
    h = (href or '').strip()
    low = h.lower()
    if low.startswith('tel:'):
        return 'tel', phone_of(h[4:].split(';')[0])
    if low.startswith('mailto:'):
        return 'mail', unquote(h[7:].split('?')[0]).strip().lower()
    if low.startswith('whatsapp:') or _WA_HOST.match(h):
        m = re.search(r'[?&]phone=([^&#]+)', h) or re.match(r'^(?:https?://)?wa\.me/(\+?[\d\-]+)', h, re.I)
        return 'wa', (phone_of(m.group(1)) if m else None)
    return None


# ---- judging: pure, no browser ---------------------------------------------------------------------------------------
_FIX = {
    'FLOW_DEAD_BUTTON': 'Give every button a handler that changes something the visitor can see (a message, a section, '
                        'a page) or make it a link; remove a button that has nothing to do.',
    'FLOW_DEAD_LINK': 'Point every link at a real address: an #id that exists, a page of the product, or a tel:, '
                      'mailto: or WhatsApp address from the approved facts. Never href="#" or javascript:void(0).',
    'FLOW_ANCHOR_MISSING': 'Give the section the id the link names (<section id="...">), or change the link to the id '
                           'the section really has; the target must be visible.',
    'FLOW_LINK_BROKEN': 'Create the page the link opens, or change the link to a page that exists.',
    'FLOW_FORM_NO_ACTION': 'Give the form an action that answers, or a submit handler that sends the data and shows '
                           'the visitor the result (or opens WhatsApp, mail or a call with the approved address).',
    'FLOW_MENU_DEAD': 'The menu button must show the menu: toggle the menu element it names with aria-controls, and set '
                      'aria-expanded to match.',
    'FLOW_CONTACT_MISMATCH': 'Use only the phone numbers and e-mail addresses the customer gave, exactly: tel:+972..., '
                             'mailto:..., https://wa.me/972... with the same number.',
    'FLOW_CONTACT_MISSING': 'Add the link the customer asked for: tel: for each approved phone, a WhatsApp link when '
                            'the request names WhatsApp, a mailto: link for an e-mail the page shows.',
}


def _finding(code, viewport, where, why, source, tokens):
    return {'code': code, 'viewport': viewport, 'where': where[:120], 'why': why[:300], 'source': source[:200],
            'tokens': [t for t in tokens if t][:4]}


def _label(r: dict) -> str:
    return (r.get('text') or r.get('label') or r.get('id') or r.get('href') or r.get('tag') or '?')[:60]


def _did_something(r: dict) -> bool:
    return bool(r.get('effects'))


def judge_action(r: dict, facts: Facts, viewport: str) -> dict:
    """One clicked action -> {'status': 'pass'|'fail'|'not_run', 'finding'|'why'}. Pure."""
    tag, href = r.get('tag'), (r.get('href') or '').strip()
    label = _label(r)
    where = f"{tag} \"{label}\"" + (f" ({href})" if href else '')
    source = f'{tag} "{label}" on the {viewport} page'
    toks = [label, href]

    def fail(code, why, tokens=toks):
        return {'status': 'fail', 'finding': _finding(code, viewport, where, why, source, tokens)}

    if r.get('gone'):
        return {'status': 'not_run', 'why': r['gone']}
    if r.get('noisy') and not _did_something(r):
        return {'status': 'not_run', 'why': 'the page changes by itself while watched; the click could not be told apart'}
    covered = r.get('unclickable')
    if tag == 'form':
        return _judge_form(r, facts, fail)
    if tag == 'a':
        if href.lower().startswith(('javascript:',)) or href in ('', '#'):
            if covered or not _did_something(r):
                return fail('FLOW_DEAD_LINK', f'the link {href or "(empty)"!r} was clicked and nothing changed' +
                            (f' ({covered})' if covered else ''))
            return {'status': 'pass'}
        contact = contact_of(href)
        if contact is not None:
            return _judge_contact(r, contact, facts, fail)
        if r.get('anchor'):
            state = r.get('anchor_state') or {}
            if not state.get('exists'):
                return fail('FLOW_ANCHOR_MISSING', f'the link points to #{r["anchor"]}, and nothing on the page has that name',
                            toks + [r['anchor']])
            if not state.get('visible'):
                return fail('FLOW_ANCHOR_MISSING', f'the link points to #{r["anchor"]}, which is hidden', toks + [r['anchor']])
            if covered or (r.get('prevented') and not _did_something(r)):
                return fail('FLOW_DEAD_LINK', f'the link to #{r["anchor"]} was clicked and nothing moved')
            return {'status': 'pass'}
        if covered:
            return fail('FLOW_DEAD_LINK', f'the link could not be clicked: {covered}')
        bad = [n for n in r.get('navs') or [] if n.get('status', 0) >= 400]
        if bad:
            return fail('FLOW_LINK_BROKEN', f'the link opened {bad[0]["path"]}, which answered {bad[0]["status"]}')
        if not _did_something(r):
            return fail('FLOW_DEAD_LINK', 'the link was clicked and nothing happened')
        return {'status': 'pass'}
    # buttons and everything else that can be pressed
    if r.get('toggle'):
        if r.get('ctl_exists') is False:
            return fail('FLOW_MENU_DEAD', f'the menu button names #{r.get("controls")} (aria-controls), and nothing has that id',
                        toks + [r.get('controls') or ''])
        if covered or not _did_something(r):
            return fail('FLOW_MENU_DEAD', 'the menu button was pressed and no menu opened or closed' +
                        (f' ({covered})' if covered else ''))
        return {'status': 'pass'}
    if covered or not _did_something(r):
        return fail('FLOW_DEAD_BUTTON', 'the button was pressed and nothing changed' + (f' ({covered})' if covered else ''))
    return {'status': 'pass'}


def _judge_contact(r, contact, facts: Facts, fail) -> dict:
    kind, value = contact
    href = r.get('href') or ''
    if kind == 'tel' or kind == 'wa':
        if value is None:
            if kind == 'wa':
                return {'status': 'not_run', 'why': 'a WhatsApp link that names no phone cannot be compared with the approved facts'}
            return fail('FLOW_CONTACT_MISMATCH', f'{href} is not a phone number', [href])
        if not facts.phones:
            return {'status': 'not_run', 'why': 'the approved request has no phone to compare the link with'}
        if value not in facts.phones:
            return fail('FLOW_CONTACT_MISMATCH', f'{href} reaches {value}, which is not one of the approved phones '
                        f'({", ".join(sorted(facts.phones))})', [value, re.sub(r'\D', '', value)])
    else:
        if not facts.emails:
            return {'status': 'not_run', 'why': 'the approved request has no e-mail address to compare the link with'}
        if value not in facts.emails:
            return fail('FLOW_CONTACT_MISMATCH', f'{href} writes to {value}, which is not one of the approved addresses '
                        f'({", ".join(sorted(facts.emails))})', [value])
    if r.get('unclickable') or (r.get('prevented') and not _did_something(r)):
        return fail('FLOW_DEAD_LINK', f'{href} was clicked and the page cancelled it')
    return {'status': 'pass'}


def _judge_form(r, facts: Facts, fail) -> dict:
    action = (r.get('action') or '').strip()
    contact = contact_of(action) if action else None
    if contact is not None:
        return _judge_contact({**r, 'href': action}, contact, facts, fail)
    if r.get('unclickable'):
        return fail('FLOW_FORM_NO_ACTION', f'the send button could not be pressed: {r["unclickable"]}')
    real = [e for e in r.get('effects') or [] if e != 'reload']
    bad = [n for n in r.get('navs') or [] if n.get('status', 0) >= 400]
    if bad:
        return fail('FLOW_FORM_NO_ACTION', f'sending the form opened {bad[0]["path"]}, which answered {bad[0]["status"]}')
    if not real:
        return fail('FLOW_FORM_NO_ACTION', 'the form was filled and sent, and ' + (
            'the page only reloaded' if 'reload' in (r.get('effects') or []) else 'nothing happened'))
    return {'status': 'pass'}


def judge_facts(facts: Facts, links: list[str], text: str) -> list[dict]:
    """The promises of the approved request itself, checked against every link of the page (a hidden menu's too)."""
    out = []
    contacts = [c for c in (contact_of(h) for h in links) if c is not None]
    dialled = {v for k, v in contacts if k == 'tel'}
    chats = {v for k, v in contacts if k == 'wa'}
    mails = {v for k, v in contacts if k == 'mail'}
    page = (text or '').lower()
    for phone, ref in sorted(facts.phones.items()):
        if phone in dialled:
            out.append({'status': 'pass', 'promise': f'call:{phone}', 'source': ref})
        else:
            out.append({'status': 'fail', 'promise': f'call:{phone}', 'source': ref, 'finding': _finding(
                'FLOW_CONTACT_MISSING', 'page', f'phone {phone}', f'the approved phone {ref!r} has no link that dials it',
                f'the customer wrote {ref!r}', [phone, re.sub(r'\D', '', phone)])})
    if facts.whatsapp:
        if not facts.phones:
            out.append({'status': 'not_run', 'promise': 'whatsapp', 'why': 'the request names WhatsApp and gives no phone'})
        elif chats & set(facts.phones):
            out.append({'status': 'pass', 'promise': 'whatsapp', 'source': 'the request names WhatsApp'})
        else:
            ref = next(iter(sorted(facts.phones.values())))
            out.append({'status': 'fail', 'promise': 'whatsapp', 'source': 'the request names WhatsApp', 'finding': _finding(
                'FLOW_CONTACT_MISSING', 'page', 'WhatsApp', 'the request names WhatsApp, and no link opens a WhatsApp chat '
                f'with an approved phone ({ref!r})', 'the customer asked for WhatsApp', [ref, 'whatsapp', 'וואטסאפ'])})
    for mail, ref in sorted(facts.emails.items()):
        if mail not in page:
            continue                                 # an address the page does not show is not a promise this gate keeps
        if mail in mails:
            out.append({'status': 'pass', 'promise': f'mail:{mail}', 'source': ref})
        else:
            out.append({'status': 'fail', 'promise': f'mail:{mail}', 'source': ref, 'finding': _finding(
                'FLOW_CONTACT_MISSING', 'page', f'e-mail {mail}', f'the page shows {mail} and no mailto: link writes to it',
                f'the customer wrote {ref!r}', [mail])})
    return out


def _norm(text: str) -> str:
    return re.sub(r'[\s\-–—.,:;()"\'`]+', ' ', str(text or '').lower()).strip()


def attribute(findings: list[dict], criteria) -> dict:
    """Warehouse 106: {criterion id: [finding index]} -- a finding belongs to a criterion only when the criterion's own
    text names something the finding is about (a token of at least 3 characters: its phone digits, address, label,
    anchor). {'unattributed': [...]} lists the findings no criterion names. Never all criteria for one finding."""
    pairs = []
    for c in criteria or ():
        cid, text = str(getattr(c, 'id', '') or ''), str(getattr(c, 'text', '') or '')
        if cid and text:
            pairs.append((cid, _norm(text), re.sub(r'\D', '', text)))
    out: dict[str, list[int]] = {}
    unattributed = []
    for i, f in enumerate(findings):
        hit = False
        for cid, norm, digits in pairs:
            for tok in f.get('tokens') or ():
                t = _norm(tok)
                d = re.sub(r'\D', '', str(tok))
                if (len(t) >= _SHORT_TOKEN and t in norm) or (len(d) >= 7 and d[-9:] in digits):
                    out.setdefault(cid, []).append(i)
                    hit = True
                    break
        if not hit:
            unattributed.append(i)
    out['unattributed'] = unattributed
    return out


def judge(measurements: dict[str, dict], facts: Facts) -> dict:
    """{'status': pass|partial|fail|NOT_RUN, 'findings', 'promises', 'not_run', 'counts'} from the viewports' measurements
    ({viewport: parsed probe output}). A viewport whose server did not start is NOT_RUN; if none ran the gate is NOT_RUN."""
    promises, findings, not_run, seen = [], [], [], set()
    ran = {v: m for v, m in measurements.items() if m.get('started')}
    for v, m in measurements.items():
        if not m.get('started'):
            not_run.append({'viewport': v, 'promise': '*', 'why': 'the server did not answer'})
    for v, m in ran.items():
        for e in (m.get('errors') or [])[:2]:
            not_run.append({'viewport': v, 'promise': '*', 'why': 'the probe stopped: ' + str(e)[:160]})
        for r in m['actions']:
            result = judge_action(r, facts, v)
            pid = f"{v}:{r.get('tag')}:{_label(r)}:{r.get('href') or ''}"
            if result['status'] == 'pass':
                promises.append({'promise': pid, 'status': 'pass', 'effects': r.get('effects', [])[:6]})
            elif result['status'] == 'not_run':
                not_run.append({'viewport': v, 'promise': pid, 'why': result['why']})
                promises.append({'promise': pid, 'status': 'not_run'})
            else:
                f = result['finding']
                promises.append({'promise': pid, 'status': 'fail', 'code': f['code']})
                key = (f['code'], f['where'])
                if key not in seen:                         # the same fault at both widths is one finding
                    seen.add(key)
                    findings.append(f)
        for n in m['not_run']:
            not_run.append({'viewport': v, 'promise': str(n.get('key'))[:80], 'why': n.get('why')})
    if ran:
        links = [h for m in ran.values() for h in m['links']]
        text = ' '.join(m.get('text', '') for m in ran.values())
        for p in judge_facts(facts, links, text):
            promises.append({k: p[k] for k in ('promise', 'status') if k in p} | ({'code': p['finding']['code']} if 'finding' in p else {}))
            if p['status'] == 'fail':
                findings.append(p['finding'])
            elif p['status'] == 'not_run':
                not_run.append({'viewport': 'page', 'promise': p['promise'], 'why': p['why']})
    if not ran:
        status = 'NOT_RUN'
    elif findings:
        status = 'fail'
    elif not_run:
        status = 'partial'
    else:
        status = 'pass'
    return {'status': status, 'findings': findings[:MAX_FINDINGS], 'findings_total': len(findings),
            'promises': promises[:200], 'not_run': not_run[:60],
            'counts': {s: sum(1 for p in promises if p['status'] == s) for s in ('pass', 'fail', 'not_run')}}


# ---- the executor: the same runner as browser_probe and game_runtime -------------------------------------------------
def mode() -> str:
    from .skill_units import gate as G
    return G.mode(GATE)                    # block | warn | off; any other value raises (FLOW is in gate.CALIBRATING)


class ClickFlowExecutor:
    """warn: findings are recorded (last_check, the log, the build evidence) and the build goes on. block: one failure
    per code, written for the repair model. A check that could not run is NOT_RUN and never blocks."""

    def __init__(self, inner, mode_: str, facts: Facts):
        self._inner, self.mode, self.facts, self.last_check = inner, mode_, facts, None

    def __getattr__(self, item):
        return getattr(self._inner, item)

    def execute(self, *, repository, spec):
        report = self._inner.execute(repository=repository, spec=spec)
        if not report.passed:
            return report
        return self.check(repository=repository, spec=spec, report=report)

    def _not_run(self, reason: str, report):
        self.last_check = {'status': 'NOT_RUN', 'mode': self.mode, 'reason': reason[:300], 'facts': self.facts.to_dict()}
        _LOG.warning('GATE_NOT_RUN gate=%s mode=%s %s', GATE, self.mode, reason[:300])
        return report

    def check(self, *, repository, spec, report):
        from .autonomous_core import AcceptanceFailure
        from .preview_runtime import NotPreviewable, parse_preview_contract
        from .verification_verdict import reraise_control
        try:
            contract = parse_preview_contract(repository)
        except NotPreviewable as exc:
            return self._not_run(f'no preview contract to start the product from: {exc}', report)
        run = getattr(self._inner, '_run', None)
        if not contract.runtime.startswith('python') or not callable(run):
            return self._not_run(f'no sandbox runtime to start {contract.runtime!r}', report)
        measured = {}
        for name in VIEWPORTS:                                       # bounded: two viewports
            try:
                staged, argv = staged_script(repository, 'click_flow', _PROBE, name)
                result = run(staged, argv, f'click-flow-{name}', profile='browser')
            except Exception as exc:
                reraise_control(exc)
                return self._not_run(f'the click-through could not start ({name}): {type(exc).__name__}: {exc}', report)
            data = parse(result.get('stdout', ''))
            if data is None:
                return self._not_run(f'the click-through printed no measurement ({name})', report)
            measured[name] = data
        verdict = judge(measured, self.facts)
        verdict['attribution'] = attribute(verdict['findings'], getattr(spec, 'acceptance', ()))
        self.last_check = {**verdict, 'mode': self.mode, 'facts': self.facts.to_dict(),
                           'enumerated': {v: m.get('enumerated') for v, m in measured.items()}}
        _LOG.info('CLICK_FLOW mode=%s status=%s counts=%s findings=%s', self.mode, verdict['status'], verdict['counts'],
                  [(f['code'], f['where']) for f in verdict['findings']][:12])
        if verdict['status'] == 'NOT_RUN':
            return report
        if not verdict['findings'] or self.mode != 'block':
            return report
        by_code: dict[str, list[dict]] = {}
        for f in verdict['findings']:
            by_code.setdefault(f['code'], []).append(f)
        problems = tuple(AcceptanceFailure(
            ACCEPTANCE_PREFIX + code,
            f"{code}: {'; '.join(f['where'] + ': ' + f['why'] for f in fs[:3])}"
            f"{f' (and {len(fs) - 3} more)' if len(fs) > 3 else ''}. {_FIX[code]}")
            for code, fs in by_code.items())
        return replace(report, passed=False, failures=tuple(report.failures) + problems)


def install(engine, *, prompt: str) -> str:
    """Install FLOW on a build. Returns the gate's mode. The mode is written to the engine and said in the log on every
    build, OFF included (a gate switched off in silence is a forgotten gate; the owner, 2026-11-16)."""
    core = getattr(engine, 'core', engine)
    m = mode()
    modes = dict(getattr(core, 'gate_modes', None) or {})
    modes[GATE] = m
    core.gate_modes = modes
    if m == 'off':
        _LOG.warning('GATE_OFF gate=%s (OMNI_GATE_%s): this build is NOT checked by %s', GATE, GATE, GATE)
        return m
    _LOG.info('GATE_ON gate=%s mode=%s', GATE, m)
    core.executor = core.click_flow_check = ClickFlowExecutor(core.executor, m, Facts(prompt))
    return m


def report(engine) -> dict:
    """For the build evidence ('click_flow'): the mode and the last check, bounded. None for `last` when it never ran."""
    core = getattr(engine, 'core', engine)
    modes = getattr(core, 'gate_modes', None)
    checker = getattr(core, 'click_flow_check', None)
    return {'gate': GATE, 'mode': modes.get(GATE) if isinstance(modes, dict) else None,
            'last': checker.last_check if isinstance(checker, ClickFlowExecutor) else None}
