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
from pathlib import Path

PREFIX = 'OMNI_PACKS_PROBE '
SAMPLE = 6                       # added stages played per check: the first, the last and others spread between them

TRACE_JS = """() => { const S = window.__studio, keys = ['right', 'right', 'action', 'left', 'up', 'right', 'action', 'down'], out = [];
  S.persist(false); S.start();
  for (let i = 0; i < 24; i++) { const k = keys[i % 8]; S.run(60, [[0, k, true], [40, k, false]]); const s = S.stats(); out.push({ v: S.declared().tracked, score: s.score, lives: s.lives, status: s.status }); }
  return out; }"""

STAGE_JS = """async (k) => { const S = window.__studio; S.persist(false); const loaded = await window.Packs.ready(k); S.start(); S.run(30); await window.Packs.ready(k);
  S.start(); S.run(30);          // nothing pressed yet: the stage asked for must be the one on screen, not one he would walk to
  const used = window.Packs.used().indexOf(k) >= 0;
  for (let i = 0; i < 6; i++) { S.run(100, [[0, 'right', true], [50, 'action', true], [60, 'action', false]]); }
  return { loaded: loaded, used: used, status: S.stats().status }; }"""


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


def play(directory: str, *, trace: bool, stages: list) -> dict:
    from playwright.sync_api import sync_playwright
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(_Quiet, directory=directory))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    out = {'trace': None, 'stages': []}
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
                got, errors = visit(None, TRACE_JS)
                out['trace'], out['trace_errors'] = got, errors
            for k in stages:
                got, errors = visit(k, STAGE_JS, k)
                out['stages'].append({'k': k, 'errors': errors, **(got or {})})
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
    return out


def play_files(files: dict, *, trace: bool, stages: list) -> dict:
    """`files`: {path: text or bytes} of the game."""
    with tempfile.TemporaryDirectory() as d:
        for name, data in files.items():
            target = (Path(d) / name).resolve()
            if Path(d).resolve() not in target.parents:
                raise ValueError(f'packs_probe: {name!r} is outside the game')
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data if isinstance(data, bytes) else data.encode('utf-8'))
        return play(d, trace=trace, stages=stages)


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


def differences(before: list | None, after: list | None) -> list:
    """Where the first scripted run of the converted game differs from the game it was made from: the tracked values, the score and the lives, step by step.
    It covers what that run reaches, not the whole game."""
    if not before or not after:
        return ['the first run could not be recorded']
    for i, a in enumerate(before):
        b = after[i] if i < len(after) else None
        if b is None:
            return [f'the run ended early at second {i}']
        seen = list(b.get('v') or [])          # one {field: value} for each object the game declared (g.track)
        changed = {f'{j}.{k}': (v, (seen[j] if j < len(seen) else {}).get(k)) for j, row in enumerate(a.get('v') or []) for k, v in row.items() if (seen[j] if j < len(seen) else {}).get(k) != v}
        for key in ('score', 'lives'):
            if a.get(key) != b.get(key):
                changed[key] = (a.get(key), b.get(key))
        if changed:
            return [f'second {i} of the first run differs (before, after): {json.dumps(changed, ensure_ascii=False)[:300]}']
        if a.get('status') != 'playing':
            break
        if b.get('status') != 'playing':
            return [f'second {i}: the game is {b.get("status")} where it was still playing']
    return []


if __name__ == '__main__' and len(sys.argv) > 1:          # staged into the sandbox: the game is the working directory
    _trace, _stages = sys.argv[1] == 'trace', [int(x) for x in sys.argv[2:]]
    print(PREFIX + json.dumps(play('.', trace=_trace, stages=_stages)), flush=True)
