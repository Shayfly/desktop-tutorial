"""What the code of a free-form game may not contain (before it is put in a page, and again before it is played).

The page runs in the customer's browser and in the build's preview, in the same origin as nothing else we own, and the game is
written by a model from a customer's words. So the code gets no network, no way out of its canvas, no dynamic code, no storage
of its own (the kit keeps one best-score key), no clock and no unseeded random (the probe replays a play and compares). This is
a text check over the code, not a sandbox: the page's own sandbox (iframe, CSP) is the wall; this is the reason a game that
reaches for the wall is refused with a sentence the model can act on. Every finding names the line.
"""
from __future__ import annotations

import re

MAX_CODE_CHARS = 120_000
_RULES = [
    (r'\bfetch\s*\(|XMLHttpRequest|WebSocket|EventSource|sendBeacon|importScripts|\bimport\s*\(|\bimport\s+[\w{*]', 'network and module loading are not available: the game is one file'),
    (r'\beval\s*\(|new\s+Function\b|\bFunction\s*\(|setTimeout\s*\(\s*[\'"`]|setInterval\s*\(\s*[\'"`]', 'dynamic code (eval, new Function, string timers) is not allowed'),
    (r'\bdocument\s*\.\s*(cookie|domain|write|writeln|location)\b|\bwindow\s*\.\s*(top|parent|opener|open|location)\b|\blocation\s*[.=]|\bhistory\s*\.', 'the game may not reach outside its canvas'),
    (r'\blocalStorage\b|\bsessionStorage\b|\bindexedDB\b|\bcaches\b|navigator\s*\.\s*(serviceWorker|clipboard|geolocation|mediaDevices)', 'storage and device access belong to the kit (best score is kept for you)'),
    (r'Math\s*\.\s*random\s*\(', 'Math.random breaks replay: use g.rand() for the game and g.fx() for looks'),
    (r'\bDate\s*\.\s*now\s*\(|new\s+Date\b|performance\s*\.\s*now\s*\(', 'the clock breaks replay: use the dt of update and g.time'),
    (r'\brequestAnimationFrame\b|\bsetInterval\b|\bsetTimeout\b', 'the kit runs the loop: use update(g, dt, input) and g.after(seconds, fn)'),
    (r'https?://|//[a-z0-9.-]+\.[a-z]{2,}/|\burl\s*\(\s*[\'"]?(https?:|//|data:)', 'no external address: every picture is drawn or comes from the kit'),
    (r'</\s*script|<!--|-->', 'the code may not hold a script-closing or comment tag'),
    (r'\bdocument\s*\.\s*(createElement|body|head|getElementById|querySelector)|\.innerHTML\b|\binsertAdjacent', 'the page belongs to the kit: draw on the canvas context you are given'),
    (r'\bAudioContext\b|webkitAudioContext', 'sound goes through g.sound (play, tone, music)'),
]
_COMPILED = [(re.compile(p), why) for p, why in _RULES]


def _strip(code: str) -> str:
    """The code with strings and comments blanked, line structure kept, so a rule does not fire on a word inside a sentence the
    player reads (a Hebrew text that says 'fetch') or a comment, but does fire on code. Template literals are blanked outside ${ }."""
    out, i, n, mode = [], 0, len(code), None
    while i < n:
        ch = code[i]
        if mode is None:
            if code.startswith('//', i):
                j = code.find('\n', i)
                j = n if j < 0 else j
                out.append(' ' * (j - i)); i = j; continue
            if code.startswith('/*', i):
                j = code.find('*/', i + 2)
                j = n if j < 0 else j + 2
                out.append(''.join('\n' if c == '\n' else ' ' for c in code[i:j])); i = j; continue
            if ch in '\'"`':
                mode = ch; out.append(ch); i += 1; continue
            out.append(ch); i += 1; continue
        if ch == '\\':
            out.append('  '); i += 2; continue
        if ch == mode:
            mode = None; out.append(ch); i += 1; continue
        out.append('\n' if ch == '\n' else ' '); i += 1
    return ''.join(out)


def check_code(code: str) -> list[str]:
    """Every problem of a game's code as a sentence naming the line; [] when it may be played."""
    if not isinstance(code, str) or not code.strip():
        return ['the game code is empty']
    problems = []
    if len(code) > MAX_CODE_CHARS:
        problems.append(f'the game code is {len(code):,} characters; at most {MAX_CODE_CHARS:,}')
    if 'Studio.game' not in code:
        problems.append('the code must call Studio.game({...}) once: it is how the page starts the game')
    elif len(re.findall(r'Studio\s*\.\s*game\s*\(', code)) != 1:
        problems.append('Studio.game must be called exactly once')
    bare = _strip(code)
    for n, line in enumerate(bare.split('\n'), 1):
        for rx, why in _COMPILED:
            m = rx.search(line)
            if m:
                problems.append(f'line {n}: {m.group(0).strip()!r}: {why}')
    # a closing script tag or comment opener inside a string would end the page's script block: that one is checked on the raw text
    if re.search(r'</\s*script|<!--', code, re.I):
        problems.append('the code holds "</script" or "<!--" (even inside a text); write that text another way')
    return problems[:30]
