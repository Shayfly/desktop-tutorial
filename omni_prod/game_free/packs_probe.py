"""Play a game with packs in Chromium, standalone (it is also the script the sandbox runs): the first scripted run (to compare a converted game with the
one it was made from) and a SAMPLE of the added stages (each loads, the game asks for its data and runs without an error). It does not prove that every
stage can be won, and it does not play every stage."""
import functools
import http.server
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

PREFIX = 'OMNI_PACKS_PROBE '
SAMPLE = 6                       # added stages played per check: the first, the last and others spread between them
ASK_FILE = 'omni_play.json'      # {trace, stages, bot, script, save}: every argument of play(), written by continue_game.stages_check
PER_RUN = 30                     # stages played in one run of the sandbox (it ends after 150 seconds); more are played in more runs
BOT_BUDGET_S = 60                # the winnability bot stops here; the stages it did not reach are said to be not checked
BOT_STEPS = 600                  # the bot's script is played this many steps at a time, and the finish is looked for after each

# The run of a game for the comparison of a conversion: the same 24 seconds of keys (rows), then long holds in every direction until it is won or they end (does it
# save, can it be won), then a start on a saved game (`given`, else its own): what it loads from it and where that puts it.
TRACE_JS = """(given) => { const S = window.__studio, keys = ['right', 'right', 'action', 'left', 'up', 'right', 'action', 'down'], rows = [];
  let save = '', won = false;
  const seen = () => { const t = S.savedText(); if (t && t !== '{}') save = t; };
  const look = () => { const s = S.stats(); return { v: S.declared().tracked, score: s.score, lives: s.lives, status: s.status }; };
  S.persist(false); S.start();
  const controls = S.stats().controls;
  for (let i = 0; i < 24; i++) { const k = keys[i % 8]; S.run(60, [[0, k, true], [40, k, false]]); rows.push(look()); seen(); }
  won = S.status() === 'won';
  for (const k of ['right', 'left', 'up', 'down']) {
    if (won) break;
    S.start();
    for (let n = 0; n < 30 && S.status() === 'playing'; n++) { S.run(60, [[0, k, true], [20, 'action', true], [26, 'action', false], [59, k, false]]); seen(); }
    won = S.status() === 'won';
  }
  let resume = null;
  const from = given || save;
  if (from) {
    S.useSaved(from);
    const a = S.stats().save;
    S.start(); S.run(60);
    const b = S.stats().save;
    resume = { ...look(), hits: b.hits - a.hits, mismatched: b.mismatched - a.mismatched };
  }
  return { rows: rows, controls: controls, save: save, won: won, resume: resume }; }"""

STAGE_JS = """async (k) => { const S = window.__studio; S.persist(false); const loaded = await window.Packs.ready(k); S.start(); S.run(30); await window.Packs.ready(k);
  S.start(); S.run(30);          // nothing pressed yet: the stage asked for must be the one on screen, not one he would walk to
  const used = window.Packs.used().indexOf(k) >= 0;
  for (let i = 0; i < 6; i++) { S.run(100, [[0, 'right', true], [50, 'action', true], [60, 'action', false]]); }
  return { loaded: loaded, used: used, status: S.stats().status }; }"""


# The winnability bot: the probe's own simple player (probe._bot, given as `script`) from the start of added stage k. It can only say "finished": the game asked for the
# next stage's data, or (the last stage) it was won. Anything else is "cannot decide", never "impossible": the bot does not know the game.
BOT_JS = """async (a) => { const S = window.__studio, k = a[0], script = a[1], per = a[2], last = k === window.Packs.count() - 1; S.persist(false); await window.Packs.ready(k); S.start(); S.run(30);
  if (!last) await window.Packs.ready(k + 1);          // the next pack is there: synchronous steps cannot wait for a file
  const end = script.length ? script[script.length - 1][0] + 1 : 0;
  for (let from = 0; from < end && S.status() === 'playing'; from += per) {
    S.run(per, script.filter(e => e[0] >= from && e[0] < from + per).map(e => [e[0] - from].concat(e.slice(1))));
    if (!last && window.Packs.used().indexOf(k + 1) >= 0) return true;
  }
  return last && S.status() === 'won'; }"""


def sample_of(count: int, newest: int = 0) -> list:
    """Indices of added stages: the first, the last, the first of the newest addition and others spread evenly."""
    if count <= 0:
        return []
    spread = {round(i * (count - 1) / (SAMPLE - 1)) for i in range(SAMPLE)}
    return sorted(spread | ({count - newest} if 0 < newest <= count else set()))


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == '/favicon.ico':
            self.send_response(204)
            self.end_headers()
        else:
            super().do_GET()


def play(directory: str, *, trace: bool, stages: list, bot: list = (), script: list = (), save: str | None = None) -> dict:
    from playwright.sync_api import sync_playwright
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(_Quiet, directory=directory))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    out = {'trace': None, 'stages': [], 'bot': []}
    try:
        with sync_playwright() as p:
            kw = {'args': ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu']}
            exe = os.environ.get('OMNI_CHROMIUM') or os.environ.get('CHROMIUM_PATH')
            browser = p.chromium.launch(**kw, **({'executable_path': exe} if exe else {}))

            def visit(start, script, *args):
                page = browser.new_page(viewport={'width': 960, 'height': 540})
                errors = []
                page.on('pageerror', lambda e: errors.append(str(e)[:300]))
                if start is not None:
                    page.add_init_script(f'window.__startStage = {int(start)};')
                page.goto(f'http://127.0.0.1:{server.server_port}/index.html')
                got = None
                try:
                    page.wait_for_function('() => window.__studio', timeout=15000)
                    got = page.evaluate(script, *args)
                except Exception as exc:          # noqa: BLE001 -- the answer says it
                    errors.append(f'{type(exc).__name__}: {str(exc)[:300]}')
                page.close()
                return got, errors
            if trace:
                got, errors = visit(None, TRACE_JS, save)
                out['trace'], out['trace_errors'] = got, errors
            for k in stages:
                got, errors = visit(k, STAGE_JS, k)
                out['stages'].append({'k': k, 'errors': errors, **(got or {})})
            until = time.monotonic() + BOT_BUDGET_S
            for k in bot:
                if time.monotonic() >= until:
                    break
                got, errors = visit(k, BOT_JS, [k, list(script), BOT_STEPS])
                out['bot'].append({'k': k, 'finished': got is True and not errors})
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
    return out


def play_files(files: dict, *, trace: bool, stages: list, bot: list = (), script: list = (), save: str | None = None) -> dict:
    """`files`: {path: text or bytes} of the game."""
    with tempfile.TemporaryDirectory() as d:
        for name, data in files.items():
            target = (Path(d) / name).resolve()
            if Path(d).resolve() not in target.parents:
                raise ValueError(f'packs_probe: {name!r} is outside the game')
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data if isinstance(data, bytes) else data.encode('utf-8'))
        return play(d, trace=trace, stages=stages, bot=bot, script=script, save=save)


def problems_of(got: dict) -> list:
    out = []
    for row in got.get('stages') or []:
        if row.get('errors'):
            out.append(f"added stage {row['k'] + 1}: {row['errors'][0]}")
        elif not row.get('loaded'):
            out.append(f"added stage {row['k'] + 1}: its file did not load")
        elif not row.get('used'):
            out.append(f"added stage {row['k'] + 1}: the game never read its data (Packs.get with Packs.start())")
    return out


def _shape(value):
    if isinstance(value, dict):
        return {k: _shape(v) for k, v in sorted(value.items())}
    if isinstance(value, list):
        return [_shape(value[0])] if value else []
    return 'number' if isinstance(value, (int, float)) and not isinstance(value, bool) else type(value).__name__


def saved_shape(text: str) -> dict:
    """{save key: the shape of what is kept under it} of a saved state as text."""
    return {k: _shape(json.loads(v)) for k, v in json.loads(text or '{}').items()}


def _row_changes(a: dict, b: dict) -> dict:
    seen = list(b.get('v') or [])          # one {field: value} for each object the game declared (g.track)
    changed = {f'{j}.{k}': (v, (seen[j] if j < len(seen) else {}).get(k)) for j, row in enumerate(a.get('v') or []) for k, v in row.items() if (seen[j] if j < len(seen) else {}).get(k) != v}
    for key in ('score', 'lives'):
        if a.get(key) != b.get(key):
            changed[key] = (a.get(key), b.get(key))
    return changed


def differences(before: dict | None, after: dict | None) -> list:
    """Where the converted game differs from the game it was made from, in what the runs reach (not the whole game): the first run step by step, the controls,
    the keys and shapes of what it saves, what a game saved by the old one loads in the new one, and a win the new one no longer reaches."""
    if not (before or {}).get('rows') or not (after or {}).get('rows'):
        return ['the first run could not be recorded']
    if before.get('controls') != after.get('controls'):
        return [f'the controls changed (before, after): {json.dumps([before.get("controls"), after.get("controls")], ensure_ascii=False)[:300]}']
    rows = after['rows']
    for i, a in enumerate(before['rows']):
        b = rows[i] if i < len(rows) else None
        if b is None:
            return [f'the run ended early at second {i}']
        changed = _row_changes(a, b)
        if changed:
            return [f'second {i} of the first run differs (before, after): {json.dumps(changed, ensure_ascii=False)[:300]}']
        if a.get('status') != 'playing':
            break
        if b.get('status') != 'playing':
            return [f'second {i}: the game is {b.get("status")} where it was still playing']
    if before.get('save'):
        old, new = saved_shape(before['save']), saved_shape(after.get('save'))
        if old != new:
            return [f'what the game saves changed (save keys and shapes, before and after): {json.dumps([old, new], ensure_ascii=False)[:300]}']
        a, b = before.get('resume') or {}, after.get('resume') or {}
        changed = {**_row_changes(a, b), **{k: (a.get(k), b.get(k)) for k in ('status', 'hits', 'mismatched') if a.get(k) != b.get(k)}}
        if changed:
            return [f'a game saved by the old version does not continue the same in the new one (before, after): {json.dumps(changed, ensure_ascii=False)[:300]}']
    if before.get('won') and not after.get('won'):
        return ['the game could be won before and the same play no longer wins it']
    return []


if __name__ == '__main__' and len(sys.argv) > 1:          # staged into the sandbox: the game is the working directory, and what to play is in one file (an argument list holds 64)
    print(PREFIX + json.dumps(play('.', **json.loads(Path(ASK_FILE).read_text(encoding='utf-8')))), flush=True)
