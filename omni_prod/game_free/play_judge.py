"""The brief judge's measurements of a free-form game WITHOUT a model (brief_judge.py, OMNI_BRIEF_JUDGE, report only):

  response   from a real finger on a control (CDP touch) to the first step whose picture differs from the same play with no finger. The game is frozen and stepped one
             step (1/60 s) at a time, so the number is game time: it does not hold the phone's own input and screen delay. No threshold: nothing is called slow.
  frames     for each on-screen action button (whatever its name: action, action2, and any later one): one strip of three pictures (before the press, 6 and 18 steps after)
  pause      the pause button is tapped and the pause screen is seen to open; its button is tapped and the game is seen to play again. Only the kit's own pause screen: a
             menu a game draws on its canvas cannot be found and is not checked.

It runs once, at the end, on the version that ships, in a run of its own: the probe that decides the build is not touched. The sandbox gets probe.py's source followed by
this file's (sandbox_script), so this file imports nothing from the package and reads the probe's helpers from `P`."""
from __future__ import annotations

PREFIX = 'OMNI_GAME_JUDGE '
STRIP_PREFIX = 'OMNI_GAME_JUDGE_STRIP '
JUDGE_SETTLE = 30          # steps before a press: a game starts with the hero still falling to the ground
JUDGE_WATCH = 30           # steps watched after a press (half a second)
JUDGE_FRAMES = (6, 18)     # the steps after the press that are pictured
JUDGE_HOLD = 4             # steps the finger stays down
JUDGE_MAX_BUTTONS = 4
JUDGE_STRIP_CHARS = 18_000          # one strip's base64 at most: the sandbox keeps the last 100,000 characters of stdout
JUDGE_BUDGET_SECONDS = 90           # the whole run in the sandbox: past it the script ends with what it printed

_ACT = """() => [...document.querySelectorAll('#touch .tb:not(.dir)')].map(b => ({ aria: b.getAttribute('aria-label') || '', label: (b.textContent || '').trim() }))"""
_PAUSE = """() => { const s = document.getElementById('screen'); return { status: window.__studio.status(), shown: !s.hidden && getComputedStyle(s).display !== 'none', steps: window.__studio.stats().steps }; }"""
_PAUSE_POINTS = """() => { const rot = !!window.__studio.world().rot, at = id => { const r = document.getElementById(id).getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; };
  return { pause: at('pausebtn'), resume: at('screen-btn') }; }"""


def judge_strip(context, frames: list) -> str:
    """The frames side by side in one small JPEG, as base64; '' when it cannot be made small enough."""
    import base64
    page = context.new_page()
    try:
        cells = ''.join(f'<img style="width:300px;margin-right:6px" src="data:image/jpeg;base64,{base64.b64encode(f).decode()}">' for f in frames)
        page.set_content(f'<body style="margin:0;background:#f0f"><div id="s" style="display:flex;width:{306 * len(frames)}px">{cells}</div></body>')
        page.wait_for_function('() => [...document.images].every(i => i.complete)')
        for quality in (45, 25, 12):
            data = base64.b64encode(page.locator('#s').screenshot(type='jpeg', quality=quality)).decode()
            if len(data) <= JUDGE_STRIP_CHARS:
                return data
        return ''
    finally:
        page.close()


def judge_presses(page, context, cdp, P, out: dict) -> None:
    """Response time and the pictures of each action button (and of the stick), on the frozen game."""
    start = lambda: page.evaluate('() => { window.__studio.toTheFight(true); window.__studio.start(); window.__studio.advance(%d); }' % JUDGE_SETTLE)
    step = lambda: page.evaluate('() => { window.__studio.advance(1); return window.__studio.hash(); }')

    def idle() -> list:
        start()
        return [step() for _ in range(JUDGE_WATCH)]
    page.evaluate('() => window.__studio.freeze(true)')
    base = idle()
    if idle() != base:
        out['response_not_measured'] = 'two plays with no finger gave different pictures'
        return
    names = [n for n in page.evaluate('() => window.__studio.stats().controls.buttonNames || []')]
    buttons = page.evaluate(_ACT)
    rects = [r for r in page.evaluate(P._CONTROL_RECTS) if not r['dir'] and r['visible']]
    tries = [{'control': names[i] if i < len(names) else b['aria'], 'label': b['label'], 'aria': b['aria'], 'path': [(r['x'], r['y'])]}
             for i, (b, r) in enumerate(zip(buttons, rects))][:JUDGE_MAX_BUTTONS]
    stick = page.evaluate(P._STICK_RECT)
    if stick:
        tries.append({'control': 'stick', 'path': [(stick['x'], stick['y']), (stick['x'] + 48, stick['y'])]})
    if not tries:
        box = page.evaluate(P._CANVAS_BOX)
        tries.append({'control': 'tap', 'path': [(box['cw'] / 2, box['ch'] / 2)]})
    for t in tries:
        start()
        frames = [page.screenshot(type='jpeg', quality=60)]
        first = None
        P._touch(page, cdp, 'touchStart', [t['path'][0]])
        if len(t['path']) > 1:
            P._touch(page, cdp, 'touchMove', [t['path'][1]])
        down = True
        for n in range(1, JUDGE_WATCH + 1):
            h = step()
            if first is None and h != base[n - 1]:
                first = n
            if n in JUDGE_FRAMES:
                frames.append(page.screenshot(type='jpeg', quality=60))
            if down and n == JUDGE_HOLD and t['control'] != 'stick':
                P._touch(page, cdp, 'touchEnd', [])
                down = False
        if down:
            P._touch(page, cdp, 'touchEnd', [])
        out['response'].append({'control': t.get('label') or t.get('aria') or t['control'], 'steps': first, 'ms': None if first is None else round(first * 1000 / 60)})
        if 'label' in t:
            row = {'button': t['control'], 'label': t['label'], 'aria': t['aria'], 'changed': first is not None}
            out['buttons'].append(row)
            strip = judge_strip(context, frames)
            if strip:
                out.setdefault('strips', {})[t['control']] = strip


def judge_pause(page, P, out: dict) -> None:
    page.evaluate('() => { window.__studio.freeze(false); window.__studio.start(); }')
    page.wait_for_timeout(500)

    def tap(which):
        x, y = page.evaluate(_PAUSE_POINTS)[which]          # the screen's own pixels: a turned page's boxes are already where a finger touches
        page.touchscreen.tap(x, y)
        page.wait_for_timeout(500)
    if page.evaluate(_PAUSE)['status'] != 'playing':
        out['pause_not_checked'] = 'the game was not playing half a second after its start'
        return
    tap('pause')
    paused = page.evaluate(_PAUSE)
    out['pause'] = {'opens': paused['status'] == 'paused' and paused['shown']}
    if not out['pause']['opens']:
        return
    tap('resume')
    back = page.evaluate(_PAUSE)
    out['pause']['returns'] = back['status'] == 'playing' and not back['shown'] and back['steps'] > paused['steps']


def judge_play(browser, url: str, P) -> dict:
    out: dict = {'status': 'done', 'response': [], 'buttons': []}
    ctx = browser.new_context(viewport=P.PHONE_SIDEWAYS, has_touch=True, is_mobile=True, device_scale_factor=1)
    page = ctx.new_page()
    page.set_default_timeout(8_000)
    try:
        page.goto(url, wait_until='load')
        page.wait_for_timeout(500)
        if not page.evaluate('() => !!(window.Studio && window.__studio)'):
            return {'status': 'NOT_RUN', 'reason': 'the page has no running Studio game'}
        cdp = ctx.new_cdp_session(page)
        for name, run in (('presses', lambda: judge_presses(page, ctx, cdp, P, out)), ('pause', lambda: judge_pause(page, P, out))):
            try:
                run()
            except Exception as exc:        # noqa: BLE001 -- one measurement that broke is said, and the other still runs
                out[f'{name}_error'] = f'{type(exc).__name__}: {str(exc)[:200]}'
    except Exception as exc:        # noqa: BLE001 -- NOT_RUN, never a pass
        return {'status': 'NOT_RUN', 'reason': f'{type(exc).__name__}: {str(exc)[:200]}'}
    finally:
        ctx.close()
    return out


def judge_dir(directory: str, P, *, launch=None) -> dict:
    from pathlib import Path
    server, url = None, (Path(directory) / 'index.html').resolve().as_uri()
    if (Path(directory) / 'assets').is_dir():
        server, url = P.serve_dir(directory)
    try:
        with P._chromium()() as p:
            browser = (launch or P._launch)(p)
            try:
                return judge_play(browser, url, P)
            finally:
                browser.close()
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()


def judge_emit(result: dict, emit=print) -> None:
    import json
    strips = result.pop('strips', None) or {}
    for name, b64 in strips.items():
        emit(STRIP_PREFIX + json.dumps({'button': name, 'b64': b64}))
    emit(PREFIX + json.dumps(result))


def parse(stdout: str) -> dict | None:
    """The run's result with its strips as bytes, or None when there is no whole result line."""
    import base64
    import json
    result, strips = None, {}
    for line in (stdout or '').splitlines():
        try:
            if line.startswith(STRIP_PREFIX):
                row = json.loads(line[len(STRIP_PREFIX):])
                data = base64.b64decode(row['b64'], validate=True) if len(row['b64']) <= JUDGE_STRIP_CHARS else b''
                if data[:3] == b'\xff\xd8\xff':
                    strips[str(row['button'])] = data
            elif line.startswith(PREFIX):
                row = json.loads(line[len(PREFIX):])
                result = row if isinstance(row, dict) and row.get('status') in ('done', 'NOT_RUN') else None
        except (ValueError, KeyError, TypeError):
            continue
    if result is not None:
        result['strips'] = strips
    return result


_MAIN = '''

if __name__ == '__main__':      # staged into the sandbox: the game is the working directory
    import types as _types, threading as _threading, os as _os
    _watch = _threading.Timer(JUDGE_BUDGET_SECONDS, lambda: _os._exit(0))
    _watch.daemon = True
    _watch.start()
    judge_emit(judge_dir('.', _types.SimpleNamespace(**globals())), emit=lambda t: print(t, flush=True))
    _watch.cancel()
'''


def sandbox_script(P) -> str:
    """probe.py's own source, then this file's, then the main above (the sandbox runs the code the tests run)."""
    from pathlib import Path
    future = 'from __future__ import annotations\n'
    sources = [Path(P.__file__).read_text(encoding='utf-8'), Path(__file__).read_text(encoding='utf-8')]
    if any(future not in s for s in sources):
        raise RuntimeError('play_judge: a source no longer starts with its __future__ import')
    return '\n'.join(s.replace(future, '', 1) for s in sources) + _MAIN
