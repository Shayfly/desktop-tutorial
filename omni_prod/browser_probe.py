"""Real-browser behaviour check of a generated web product (directive
2026-10-09 §11, §17: "a model review does not replace API, browser or visual
inspection").

Why: the founder's library site (v_f65e904334, 2026-10-08) passed unit tests,
HTTP acceptance probes and a code review, yet in a browser every status message
after the first one stayed hidden (`showBanner` left `style.display='none'`).
Only something that clicks like a user sees that.

`PROBE` runs inside the browser sandbox image (no network, read-only source,
headless Chromium driven by Playwright). It starts the product the way the
preview does, opens "/", and for each form fills plausible values by field
type and submits it -- twice, a few seconds apart, the way a person adds two
records. It reports, as JSON on stdout:

  page_error          an uncaught JavaScript exception (the page is broken)
  dead_form           submit produced no request and no visible change
  feedback_disappears the first submit revealed a message, the second
                      (also successful) neither revealed one nor changed the
                      words of a visible one: the user cannot tell whether
                      anything happened
  server_error        a same-origin request answered 5xx during the flow

These are blocking findings for repair (`BrowserFlowExecutor`). Nothing here
knows the product: it is generic, so it never encodes a demo prompt.
"""
from __future__ import annotations

import json
import time
import urllib.parse

from .autonomous_core import AcceptanceFailure, ExecutionReport
from .sandbox_script import staged_script

def feedback_missing(first, second):
    """The second of two successful saves told the user nothing: the first revealed a message, the second neither
    revealed one nor changed the words of a visible one (production 2026-11-17, bld_d36b3b4e: a lead form that kept
    its success line and rewrote it per save was failed by the old rule, which only counted a revealed element).
    Pure and browser-free: PROBE runs this same source in the sandbox, and the unit tests run it here."""
    return bool(first["revealed"]) and bool(second["ok_write"]) and not second["revealed"] and not second.get("updated")


def same_origin(base, u):
    """True when navigating to `u` does not leave the product at `base` (a http://127.0.0.1:PORT URL). Only a different
    http(s) origin leaves: scheme, host and port are compared parsed, not as text, so a trailing slash, a path, a query, a
    fragment, an upper-case host, user-info, an explicit default port and the loopback names of the same machine
    (localhost, 127.0.0.1, [::1]) are all the product itself; about:, data:, blob:, mailto:, tel: never leave. A URL that
    cannot be parsed is not the product's. (#587: the old test compared raw `netloc` text.)
    Pure and browser-free: PROBE runs this same source in the sandbox, and the unit tests run it here."""
    try:
        a, b = urllib.parse.urlsplit(u), urllib.parse.urlsplit(base)
        if a.scheme.lower() not in ("http", "https"):
            return True

        def key(s):
            host = (s.hostname or "").lower().rstrip(".")
            if host in ("localhost", "127.0.0.1", "::1"):
                host = "loopback"
            return (s.scheme.lower(), host, s.port or (443 if s.scheme.lower() == "https" else 80))
        return key(a) == key(b)
    except ValueError:
        return False


BROWSER_FAILURE_ID = 'BROWSER'
BROWSER_PROFILE = 'browser'

# Runs inside the sandbox. Kept free of omni_prod imports.
PROBE = r'''
import json, os, subprocess, sys, tempfile, time, urllib.error, urllib.parse, urllib.request
from datetime import date, timedelta
c = json.load(open(".omni/project.json"))
port = int(c["port"])
scratch = (os.environ.get("OMNI_SCRATCH_DIR") or tempfile.gettempdir())
env = dict(os.environ, PORT=str(port), HOME=scratch, DATA_DIR=scratch, PYTHONDONTWRITEBYTECODE="1")
srv_log = os.path.join(scratch, "omni_probe_server_%d.log" % port)
srv = subprocess.Popen(c["start"], env=env, stdout=open(srv_log, "wb"), stderr=subprocess.STDOUT)
phase = "start"
def crash(exc):
    """The probe died before it could report: say where, why and what the product's server said, on stderr, so the
    caller's log tail is never empty (CI 2026-11-29: BROWSER_UNVERIFIED with an empty tail, three PRs)."""
    try:
        tail = open(srv_log, "rb").read()[-400:].decode("utf-8", "replace")
    except Exception:
        tail = ""
    sys.stderr.write("OMNI_PROBE_CRASH phase=%s %s: %s | server_exit=%s | server_log_tail=%r\n"
                     % (phase, type(exc).__name__, str(exc)[:400], srv.poll(), tail))
    sys.stderr.flush()
import atexit; atexit.register(srv.terminate)   # a probe that dies on an exception must not leave the product listening
base = "http://127.0.0.1:%d" % port
out = {"page_errors": [], "server_errors": [], "forms": [], "findings": [], "blocked": {"count": 0, "first": []}}
def finding(kind, message):
    out["findings"].append({"kind": kind, "message": message[:400]})
for _ in range(60):
    try:
        urllib.request.urlopen(base + c.get("health_path", "/"), timeout=2); break
    except urllib.error.HTTPError:
        break          # a 4xx/5xx is an answer: the server is up. The probe goes on and reports it (server_error), as before.
    except Exception:
        time.sleep(0.5)
else:
    # 30 s without an answer: say so (it was silent, and goto then failed with a bare traceback), never go on blind.
    sys.stderr.write("PROBE: the product did not answer on %s within 30s (server exit code: %s)\n" % (base, srv.poll()))
    srv.terminate()
    sys.exit(3)
from playwright.sync_api import sync_playwright
#FEEDBACK_MISSING#
#SAME_ORIGIN#
VISIBLE = """() => { let n = 0; for (const el of document.querySelectorAll('body *')) {
  el.dataset.omniSeen = String(n++); } }"""
REVEALED = """(before) => { const out = [];
  for (const el of document.querySelectorAll('[data-omni-seen]')) {
    const id = el.dataset.omniSeen; const s = getComputedStyle(el); const r = el.getBoundingClientRect();
    const vis = s.display !== 'none' && s.visibility !== 'hidden' && parseFloat(s.opacity || '1') > 0.05 && r.width > 0 && r.height > 0;
    const text = (el.innerText || '').trim();
    if (vis && text && before.indexOf(id) >= 0 && !el.closest('table, ul, ol, form')) out.push(text.slice(0, 80));
  } return out; }"""
HIDDEN = """() => { const out = [];
  for (const el of document.querySelectorAll('[data-omni-seen]')) {
    const s = getComputedStyle(el); const r = el.getBoundingClientRect();
    if (s.display === 'none' || s.visibility === 'hidden' || r.width === 0 || r.height === 0) out.push(el.dataset.omniSeen);
  } return out; }"""
# Production 2026-11-17 (bld_d36b3b4e, "148 doors"): a lead form whose success message STAYS on the page and is rewritten
# on every save ("... בדיקה 1 נשמרה", then "... בדיקה 2 נשמרה") was called "feedback_disappears" -- the check only
# counted an element that was hidden and then shown. A visible message whose words change after a successful save is
# feedback too. Short, leaf-like text outside lists, tables and the form itself; a hidden element never counts.
SNAP = """() => { const out = {};
  for (const el of document.querySelectorAll('[data-omni-seen]')) {
    const s = getComputedStyle(el); const r = el.getBoundingClientRect();
    const vis = s.display !== 'none' && s.visibility !== 'hidden' && parseFloat(s.opacity || '1') > 0.05 && r.width > 0 && r.height > 0;
    if (vis && el.childElementCount <= 2 && !el.closest('table, ul, ol, form')) out[el.dataset.omniSeen] = (el.innerText || '').trim();
  } return out; }"""
UPDATED = """(before) => { const out = [];
  for (const el of document.querySelectorAll('[data-omni-seen]')) {
    const id = el.dataset.omniSeen; if (!(id in before)) continue;
    const s = getComputedStyle(el); const r = el.getBoundingClientRect();
    const vis = s.display !== 'none' && s.visibility !== 'hidden' && parseFloat(s.opacity || '1') > 0.05 && r.width > 0 && r.height > 0;
    const text = (el.innerText || '').trim();
    if (vis && text && text.length <= 200 && text !== before[id]) out.push(text.slice(0, 80));
  } return out; }"""
FILL = """(args) => { const [formIndex, round] = args; const f = document.forms[formIndex]; if (!f) return 0;
  const day = (n) => { const d = new Date(); d.setDate(d.getDate() + n); return d.toISOString().slice(0, 10); };
  let filled = 0;
  for (const el of f.elements) {
    if (el.disabled || el.type === 'hidden' || el.type === 'submit' || el.type === 'button') continue;
    const key = ((el.name || '') + ' ' + (el.id || '') + ' ' + (el.placeholder || '')).toLowerCase();
    let v = null;
    if (el.tagName === 'SELECT') { const o = [...el.options].find(o => o.value && !o.disabled); if (o) v = o.value; }
    else if (el.type === 'checkbox' || el.type === 'radio') { if (el.required) { el.checked = true; filled++; } continue; }
    else if (el.type === 'number' || el.type === 'range') { const lo = el.min !== '' ? Number(el.min) : 1; const hi = el.max !== '' ? Number(el.max) : lo + 10;
      v = String(Math.min(hi, Math.max(lo, lo + 1 + round))); if (/year|שנה/.test(key)) v = String(Math.min(hi, Math.max(lo, 2001 + round))); }
    else if (el.type === 'date') v = day(2 + round);
    else if (el.type === 'time') v = (10 + round) + ':00';
    else if (el.type === 'datetime-local') v = day(2 + round) + 'T1' + round + ':00';
    else if (el.type === 'email' || /mail/.test(key)) v = 'user' + round + '@example.com';
    else if (el.type === 'tel' || /phone|tel|טלפון|נייד/.test(key)) v = '05012345' + (10 + round);
    else if (el.type === 'url') v = 'https://example.com/' + round;
    else if (el.type === 'color') v = '#336699';
    else if (el.type === 'password') v = 'Passw0rd-' + round;
    else v = 'בדיקה ' + (round + 1);
    if (v !== null) { el.value = v; el.dispatchEvent(new Event('input', {bubbles: true})); el.dispatchEvent(new Event('change', {bubbles: true})); filled++; }
  } return filled; }"""
try:
  phase = "launch"
  with sync_playwright() as p:
    b = p.chromium.launch(executable_path=os.environ.get("OMNI_CHROMIUM", "/usr/bin/chromium"),
                          args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"])
    page = b.new_page(viewport={"width": 1280, "height": 900}, locale="he-IL")
    page.on("pageerror", lambda e: out["page_errors"].append(str(e)[:300]))
    reqs = []
    def on_resp(r):
        if r.url.startswith(base):
            reqs.append((r.request.method, r.url[len(base):], r.status))
            if r.status >= 500:
                out["server_errors"].append("%s %s -> %s" % (r.request.method, r.url[len(base):], r.status))
    page.on("response", on_resp)
    # Hermetic: only the product's own origin is fetched. The sandbox has no network in production, and a page that
    # links a third party (Google Fonts is a render-blocking stylesheet) otherwise makes goto(wait_until="load") wait for
    # that host: a slow or black-holed one times goto out at 15 s, the probe dies on a traceback and prints no result
    # (reproduced 2026-11-28: "the probe produced no result", exit 1, Page.goto: Timeout 15000ms exceeded).
    # An aborted request is not a 5xx and not a page error, so nothing is hidden: what the product itself does is judged.
    # Two traces, so a clean result is never silent about it: out["blocked"] (count and the first 5 URLs) in the evidence,
    # and a finding when a blocked request was a call (fetch/XHR/a non-GET) rather than a stylesheet, font or image: that
    # product's form may be talking to a host the sandbox cannot reach (kind foreign_call_blocked, named, not blocking).
    # A main-frame navigation that leaves the product's origin (a redirect from "/", a link followed) is not "blocked and
    # carried on": the page that would be judged is not the product, so the probe fails and names it (exit 4).
    # Only the LOAD of "/" decides this: once the product's page is up, a click or a submit that navigates the main frame
    # to another http(s) origin (an order button that opens wa.me, a mailto-style hand-off) is the product doing its job:
    # the request is aborted (hermetic) and named as a blocked call (foreign_call_blocked, not blocking), never exit 4.
    # Other schemes (about:, data:, blob:, mailto:, tel:) never leave the origin.
    left = []
    state = {"loaded": False}
    def own(u):
        return same_origin(base, u)
    calls = []
    def local_only(route):
        rq = route.request
        u = rq.url
        if own(u):
            route.continue_()
            return
        if rq.is_navigation_request() and rq.frame == page.main_frame and not state["loaded"]:
            left.append(u)
        else:
            out["blocked"]["count"] += 1
            if len(out["blocked"]["first"]) < 5:
                out["blocked"]["first"].append(u[:200])
            if (rq.resource_type in ("fetch", "xhr") or rq.method != "GET" or rq.is_navigation_request() and rq.frame == page.main_frame) and "%s %s" % (rq.method, u[:200]) not in calls:
                calls.append("%s %s" % (rq.method, u[:200]))
        route.abort()
    page.route("**/*", local_only)
    page.on("framenavigated", lambda fr: left.append(fr.url) if fr == page.main_frame and not state["loaded"] and not own(fr.url) else None)
    def leave_if_left():
        if left:
            finding("left_origin", "the page left the product's own origin %s for %s" % (base, left[0][:200]))
            sys.stderr.write("PROBE: the main frame left the product's origin %s for %s\n" % (base, left[0][:200]))
            srv.terminate()
            print("OMNI_BROWSER_PROBE " + json.dumps(out, ensure_ascii=False))
            sys.exit(4)
    phase = "load"
    try:
        page.goto(base + "/", wait_until="load", timeout=15000)
    except Exception:
        leave_if_left()      # an aborted foreign redirect target makes goto raise: say why, not a bare traceback
        raise
    leave_if_left()
    state["loaded"] = True
    page.wait_for_timeout(1500)
    phase = "forms"
    nforms = min(page.evaluate("() => document.forms.length"), 5)
    for i in range(nforms):
        rounds = []
        for rnd in range(2):
            page.evaluate(VISIBLE)
            hidden = page.evaluate(HIDDEN)
            shown = page.evaluate(SNAP)
            text_before = page.evaluate("() => document.body.innerText")
            page.evaluate(FILL, [i, rnd])
            mark = len(reqs)
            submitted = page.evaluate("""(i) => { const f = document.forms[i]; if (!f) return false;
              const btn = f.querySelector('[type=submit], button:not([type])');
              if (btn) { btn.click(); return true; }
              if (f.requestSubmit) { f.requestSubmit(); return true; } return false; }""", i)
            page.wait_for_timeout(1500)
            new = reqs[mark:]
            writes = [r for r in new if r[0] != "GET"]
            ok_write = any(200 <= r[2] < 300 for r in writes)
            changed = page.evaluate("() => document.body.innerText") != text_before
            revealed = page.evaluate(REVEALED, hidden)
            updated = page.evaluate(UPDATED, shown)
            rounds.append({"submitted": submitted, "requests": ["%s %s %s" % r for r in new][:6],
                           "ok_write": ok_write, "text_changed": changed, "revealed": revealed[:3],
                           "updated": updated[:3]})
            if rnd == 0:
                page.wait_for_timeout(6000)  # let transient messages time out, like a person reading
        fid = page.evaluate("(i) => { const f = document.forms[i]; return f ? (f.id || f.getAttribute('name') || ('form ' + (i + 1))) : ''; }", i)
        out["forms"].append({"form": fid, "rounds": rounds})
        first, second = rounds[0], rounds[1]
        if first["submitted"] and not first["requests"] and not first["text_changed"]:
            finding("dead_form", "form %r: submitting it sent no request and changed nothing on the page" % fid)
        elif feedback_missing(first, second):
            finding("feedback_disappears", "form %r: the first submit showed %r, the second successful submit showed no message at all "
                    "(an element hidden after the first message is never shown again)" % (fid, first["revealed"][0]))
    leave_if_left()
    b.close()
except SystemExit:
  raise                                      # the probe's own deliberate exits (3, 4) are not a crash
except BaseException as exc:
  import traceback
  traceback.print_exc()                      # the full traceback first, the one-line summary LAST: the caller keeps the tail
  crash(exc)
  srv.terminate()
  sys.exit(1)
srv.terminate()
for u in calls[:3]:
    finding("foreign_call_blocked", "the page called a host outside the product (blocked in the sandbox): " + u)
for e in out["page_errors"][:3]:
    finding("page_error", "uncaught JavaScript error: " + e)
for e in out["server_errors"][:3]:
    finding("server_error", "server error during the browser flow: " + e)
print("OMNI_BROWSER_PROBE " + json.dumps(out, ensure_ascii=False))
'''

import inspect as _inspect  # noqa: E402
PROBE = PROBE.replace('#FEEDBACK_MISSING#', _inspect.getsource(feedback_missing))   # one rule, run in both places
PROBE = PROBE.replace('#SAME_ORIGIN#', _inspect.getsource(same_origin))

BLOCKING = ('page_error', 'dead_form', 'feedback_disappears', 'server_error')

TAIL_LINES = 40           # the probe's own last lines kept in the evidence (stdout and stderr each)
TAIL_LINE_CHARS = 300
TAIL_INPUT_CHARS = 8192   # cut BEFORE redaction: its patterns are regexes, and a megabyte of output is a ReDoS input


def _tail(text: str, lines: int = TAIL_LINES) -> str:
    """The last `lines` lines of the probe's own output, redacted with the platform's one redaction layer."""
    from .secret_redaction import redact
    kept = [ln[:TAIL_LINE_CHARS] for ln in redact(str(text or '')[-TAIL_INPUT_CHARS:]).splitlines() if ln.strip()][-lines:]
    return '\n'.join(kept)


def probe_diagnostics(result: dict, seconds: float, timeout) -> dict:
    """Why a probe left no usable result: its exit code, how long it ran against its limit, and the last lines of what
    it printed (the build's pytest log says nothing about the probe). Directive 2026-11-28: the failure of 3 PRs in a day
    was undiagnosable because only `report.build_log` was kept."""
    return {'returncode': result.get('returncode'), 'seconds': round(float(seconds), 1),
            'timeout_seconds': timeout if isinstance(timeout, (int, float)) and not isinstance(timeout, bool) else None,
            'stderr_tail': _tail(result.get('stderr', '')), 'stdout_tail': _tail(result.get('stdout', ''))}


def _why(base: str, d: dict) -> str:
    """`base` plus the exit code and the limit. Stable on purpose: the message is part of the failure signature
    (autonomous_core.failure_signature; build incidents group by it), so it never holds the output tail (pids, times,
    paths differ per run). The tail is in the evidence and in last_probe."""
    limit = f", limit {d['timeout_seconds']}s" if d.get('timeout_seconds') is not None else ''
    return f"{base} (exit {d.get('returncode')}{limit}; output tail in the evidence)"


def _unverified_with(why: str, d: dict, build_log: str) -> ExecutionReport:
    """The same BROWSER_UNVERIFIED failure `unverified` builds, with the probe's diagnostics in its evidence."""
    from .verification_verdict import UNVERIFIED
    return ExecutionReport(False, (AcceptanceFailure(
        f'{BROWSER_FAILURE_ID}_{UNVERIFIED}', f'{BROWSER_FAILURE_ID.lower()} check could not verify the product: {why}'[:600],
        'The check could not run or produced no usable evidence; nothing was verified, so the stage does not pass.\n'
        f"probe exit code {d.get('returncode')}, {d['seconds']}s, limit {d.get('timeout_seconds')}s\n"
        f"--- probe stderr (last {TAIL_LINES} lines) ---\n{d['stderr_tail']}\n"
        f"--- probe stdout (last {TAIL_LINES} lines) ---\n{d['stdout_tail']}"),), build_log)


# A probe that dies before it prints its result (Chromium failed to launch, the page load timed out on a slow runner, the
# process was killed) is run again, at most this many times in all. A probe that DID report (findings, forms) is never run
# again: a real product failure is a result, and it fails on the first run. After the last attempt the check is UNVERIFIED
# as before: a retry can only turn "no result" into a result, never a failure into a pass.
PROBE_ATTEMPTS = 3
RETRY_PAUSE_SECONDS = 1.0          # attempt n waits n * this before attempt n + 1


def describe_exit(returncode) -> str:
    """How a probe process ended, in words: 'exit 1', 'killed by SIGKILL', 'exit 137 (SIGKILL, 128+9)', 'timed out'."""
    import signal
    try:
        rc = int(returncode)
    except (TypeError, ValueError):
        return f'exit {returncode!r}'
    if rc < 0:
        try:
            return f'killed by {signal.Signals(-rc).name}'
        except ValueError:
            return f'killed by signal {-rc}'
    if rc == 124:
        return 'exit 124 (timed out)'
    if 128 < rc < 160:
        try:
            return f'exit {rc} ({signal.Signals(rc - 128).name}, 128+{rc - 128})'
        except ValueError:
            pass
    return f'exit {rc}'


def probe_tail(result, limit: int = 1500) -> str:
    """The end of what the probe printed: stderr first (the traceback, OMNI_PROBE_CRASH), then stdout."""
    stderr = str(result.get('stderr', '') or '').strip()
    stdout = str(result.get('stdout', '') or '').strip()
    return ('stderr: ' + stderr[-limit:] if stderr else 'stderr: (empty)') + \
           ('\nstdout: ' + stdout[-400:] if stdout else '\nstdout: (empty)')


def parse_probe_output(stdout: str) -> dict | None:
    for line in reversed((stdout or '').splitlines()):
        if line.startswith('OMNI_BROWSER_PROBE '):
            try:
                return json.loads(line[len('OMNI_BROWSER_PROBE '):])
            except ValueError:
                return None
    return None


class BrowserFlowExecutor:
    """After the checks, tests, preview smoke and quality gate pass, click
    through the product in a real browser. Blocking findings become a
    repairable BROWSER failure with the exact observation. If the browser
    sandbox is not available the build is not failed for that reason: the
    report records `browser_check: unavailable` so nobody reads it as passed."""

    def __init__(self, inner, *, enabled: bool = True, sleep=None):
        self._inner = inner
        self._enabled = enabled
        self._sleep = sleep
        self.last_probe: dict | None = None

    def __getattr__(self, item):
        return getattr(self._inner, item)

    def execute(self, *, repository, spec):
        report = self._inner.execute(repository=repository, spec=spec)
        if not report.passed:
            return report
        return self.check(repository=repository, spec=spec, report=report)

    def check(self, *, repository, spec, report):
        """This stage's own check on a report in which everything before it passed (VerificationGroup runs it
        directly; execute() keeps the standalone short-circuit)."""
        if not self._enabled:
            return report
        from .verification_verdict import no_checks, reraise_control, unverified
        run = getattr(self._inner, '_run', None)
        if not callable(run):
            self.last_probe = {'status': 'unavailable', 'reason': 'no sandbox runner'}
            return unverified(BROWSER_FAILURE_ID, 'no sandbox runner', report.build_log)       # T4: never a pass
        notes: list[str] = []                  # one line per attempt that produced no result: goes to the build log
        result: dict = {}
        probe = None
        tail = ''
        try:
            staged, argv = staged_script(repository, 'browser_probe', PROBE)
            for attempt in range(1, PROBE_ATTEMPTS + 1):
                started = time.monotonic()
                result = run(staged, argv, 'browser-probe', profile=BROWSER_PROFILE)
                seconds = time.monotonic() - started
                stdout = str(result.get('stdout', ''))
                probe = parse_probe_output(stdout)
                if probe is not None:
                    break
                notes.append(f'browser probe attempt {attempt}/{PROBE_ATTEMPTS} produced no result '
                             f"({describe_exit(result.get('returncode'))}); {probe_tail(result, 600)}")
                if attempt < PROBE_ATTEMPTS:
                    notes[-1] += f'; retrying in {attempt * RETRY_PAUSE_SECONDS:g}s'
                    (self._sleep or time.sleep)(attempt * RETRY_PAUSE_SECONDS)
        except TypeError:
            self.last_probe = {'status': 'unavailable', 'reason': 'sandbox runner has no browser profile'}
            return unverified(BROWSER_FAILURE_ID, 'sandbox runner has no browser profile', report.build_log)
        except Exception as exc:
            reraise_control(exc)                       # T4: cancel / ledger / budget stop the build
            self.last_probe = {'status': 'unavailable', 'reason': f'{type(exc).__name__}: {exc}'[:300]}
            return unverified(BROWSER_FAILURE_ID, f'{type(exc).__name__}: {exc}', report.build_log)
        log = report.build_log + ''.join('\n' + n for n in notes)
        stdout = str(result.get('stdout', ''))
        from .secret_redaction import redact
        tail = redact((stdout + str(result.get('stderr', '')))[-TAIL_INPUT_CHARS:])[-600:]
        diag = probe_diagnostics(result, seconds, getattr(getattr(self._inner, 'config', None), 'timeout_seconds', None))
        if probe is None:
            how = describe_exit(result.get('returncode'))
            lim = diag.get('timeout_seconds')
            # stable on purpose: the message is part of the failure signature (autonomous_core.failure_signature), so it holds
            # the way the process ended and the limit, never the seconds or the output tail (those are in the evidence and last_probe)
            why = f'the probe produced no result ({how}, {PROBE_ATTEMPTS} attempts' + (f', limit {lim}s)' if lim is not None else ')')
            self.last_probe = {'status': 'unavailable', 'reason': 'probe produced no result', 'exit': how,
                               'attempts': PROBE_ATTEMPTS, 'tail': tail, **diag}
            return _unverified_with(why, diag, log)
        if (not isinstance(probe, dict) or not isinstance(probe.get('forms'), list)
                or not isinstance(probe.get('findings'), list)):
            why = _why('malformed probe result (expected an object with forms and findings lists)', diag)
            self.last_probe = {'status': 'unavailable', 'reason': 'malformed probe result', 'tail': tail, **diag}
            return _unverified_with(why, diag, log)
        if int(result.get('returncode', 0) or 0) != 0:
            why = _why(f"the probe exited {result.get('returncode')} (a PASS payload does not override a failed process)", diag)
            self.last_probe = {'status': 'unavailable', 'reason': f"probe exited {result.get('returncode')}", 'tail': tail, **diag}
            return _unverified_with(why, diag, log)
        # T4 + Matt 2026-10-21: the page itself is a real check. The probe prints only after "/" loaded and was observed
        # for JavaScript and server errors (page_errors / server_errors), so a product without forms (a content site)
        # is judged on that, not refused. NO_CHECKS only when the evidence shows neither a page observation nor a form.
        page_observed = isinstance(probe.get('page_errors'), list) and isinstance(probe.get('server_errors'), list)
        if not probe['forms'] and not probe['findings'] and not page_observed:
            self.last_probe = {'status': 'no_checks', 'forms': 0, 'findings': []}
            return no_checks(BROWSER_FAILURE_ID, 'neither the page nor any form was observed on "/"', log)
        blocking = [f for f in probe.get('findings', []) if f.get('kind') in BLOCKING]
        self.last_probe = {'status': 'failed' if blocking else 'passed', 'forms': len(probe.get('forms', [])),
                           'findings': probe.get('findings', [])}
        if probe.get('blocked') is not None:                  # only when the probe reported it: the old record shape stands
            self.last_probe['blocked'] = probe['blocked']
        if notes:
            self.last_probe['retried'] = len(notes)          # the probe reported only after this many attempts that did not
        if not blocking:
            return ExecutionReport(report.passed, report.failures, log) if notes else report
        message = 'the product misbehaves in a real browser: ' + '; '.join(f['message'] for f in blocking[:4])
        detail = ('A headless browser opened "/", filled every form with plausible values and submitted it twice. '
                  'Fix the page so every action gives visible feedback every time (do not leave a message element '
                  'permanently hidden after its first use), and so no JavaScript error is thrown.\n'
                  + json.dumps(probe.get('forms', [])[:4], ensure_ascii=False)[:1500])
        return ExecutionReport(False, (AcceptanceFailure(BROWSER_FAILURE_ID, message, detail),),
                               log + '\n' + message)
