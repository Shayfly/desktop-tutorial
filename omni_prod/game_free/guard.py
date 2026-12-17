"""What the code of a free-form game may not contain (before it is put in a page, and again before it is played).

The page runs in the customer's browser and in the build's preview, in the same origin as nothing else we own, and the game is
written by a model from a customer's words. So the code gets no network, no way out of its canvas, no dynamic code, no storage
of its own (the kit keeps one best-score key and one save entry: g.save / g.load), no clock and no unseeded random (the probe replays a play and compares). This is
a text check over the code, not a sandbox: the page's own sandbox (iframe, CSP) is the wall; this is the reason a game that
reaches for the wall is refused with a sentence the model can act on. Every finding names the line.
"""
from __future__ import annotations

import re

MAX_CODE_CHARS = 60_000      # a heuristic, not a wall: 16,000 output tokens held a 64,058-character game on 2026-12-17 (the owner's football game), so the old reason ("16,000 tokens are about 50,000 characters") was wrong. The page's iframe sandbox and CSP are the wall.
OWNER_MAX_CODE_CHARS = 120_000   # the owner's account only (pricing.owner_account), by his word of 2026-12-17: no limit that cuts what he builds; see builder.limits_for
PROMPT_TARGET_CHARS = 45_000     # a design decision for EVERY account, the owner's too (a first answer of about this size plays well and costs less); it is not a ceiling and not what a repair cuts to (builder.shorten_note cuts to 85% of the account's own ceiling). What the prompt asks for: the one number the prompt and the repair instruction share, well under both ceilings, so a model that overshoots by a third still passes
# The one list of the kit's handles a game may call. prompt.py teaches them, studio.js exports them, the rule below refuses the rest; tests/test_game_free.py keeps the three equal
# (2026-12-17: the prompt taught Studio.counter while this list lacked it, so every game that followed the prompt was refused).
ALLOWED_HANDLES = ('game', 'art', 'tiles', 'moveBody', 'platformer', 'stepBody', 'overlap', 'ball', 'ease', 'clamp', 'lerp', 'physics', 'version', 'counter')
G = r'(?<![\w$.])'              # a name that starts an expression: not after a dot and not the tail of a longer name
RENAME = " If this is your own variable or field, rename it (for example 'history' to 'timeline', 'window' to 'timeWindow', 'location' to 'place')."


def _not_a_key(line: str, m) -> bool:
    """True when the match is a key of an object literal ({ window: 3 } or a line that starts with it), not an access to a global."""
    before, after = line[:m.start()].rstrip(), line[m.end():]
    return not (re.match(r'\s*:(?!:)', after) and (before == '' or before[-1] in '{,'))


GLOBALISH = 'this|self|globalThis|window|top|parent|frames|opener'      # names that can be the global object, or a way to another window


_RULES = [
    (r'\bfetch\s*\(|XMLHttpRequest|WebSocket|EventSource|sendBeacon|importScripts|\bimport\s*\(|\bimport\s+[\w{*]', 'network and module loading are not available: the game is one file'),
    (r'\beval\s*\(|new\s+Function\b|\bFunction\s*\(|setTimeout\s*\(\s*[\'"`]|setInterval\s*\(\s*[\'"`]', 'dynamic code (eval, new Function, string timers) is not allowed'),
    # Only an access AS A GLOBAL is refused (2026-12-17, the genre corpus of tests/fixtures/game_genres): the name at the start of an expression, not after a dot
    # (g.state.window, team.location, x.history.push are the game's own fields), not as a key of an object literal ({ window: 3 }). A variable of the game's own with one of
    # these names is refused too, because a top-level var of that name IS the global: the finding says so and names a rename.
    (G + r'(document|window|globalThis|navigator)\b', 'the page and the browser belong to the kit: draw on the canvas context you are given and use g.W, g.H, g.isTouch.' + RENAME, _not_a_key),
    (G + r'location\s*[.=\[](?!=)', 'the page and the browser belong to the kit (location).' + RENAME, _not_a_key),
    (G + r'history\s*[.\[]', 'the page and the browser belong to the kit (history).' + RENAME, _not_a_key),
    # What reaches the global object by another road is refused as the old rules did, so that narrowing a name to "an access as a global" does not open an alias (review of #797, B-1):
    # a global-ish receiver with any of its dangerous members, the global object (or `this`) put into a variable, a value or a destructuring, and the DOM-only members after any dot.
    (r'(?<![\w$])(' + GLOBALISH + r')\s*\.\s*(location|history|document|window|top|parent|self|frames|opener|caches|Worker|Reflect|Proxy|Image|navigator|globalThis|open|postMessage|defaultView)\b', 'the page and the browser belong to the kit: no reaching the window, its location or another window.' + RENAME),
    (r'\.\s*(document|navigator|globalThis|defaultView|ownerDocument)\b', 'the page and the browser belong to the kit: the document and the global object are not reachable through any object'),
    (r'(?<![\w$.])this\b(?!\s*\.)', 'the global object may not be taken as a value: `this` is only for this.field (a global alias reaches the page)'),
    (r'(?<![=!<>])=(?!=)\s*(self|globalThis|window|top|parent|frames|opener)\s*(?:[;,)}\]]|$)|:\s*(' + GLOBALISH + r')\s*[,}]', 'the window may not be copied into a variable, a field or a destructuring (a global alias reaches the page).' + RENAME),
    (r'\bpostMessage\b|\.outerHTML\b|\.appendChild\b|\.insertBefore\b|__proto__|' + G + r'(Reflect|Proxy|Worker)\b|\bnew\s+Image\b|' + G + r'Image\s*\(',
     'reaching the page, the prototype chain, a worker or an image by address is not allowed.' + RENAME),
    (r'\.constructor\b', 'the constructor chain reaches Function and the global object: not allowed'),
    (r'__studio|\bStudioSave\b|\bStudio\s*\.\s*(?!(?:' + '|'.join(ALLOWED_HANDLES) + r')\b)\w*', 'the kit\'s own handles are not for the game: the game may use only Studio.' + ', Studio.'.join(ALLOWED_HANDLES)),
    (r'\blocalStorage\b|\bsessionStorage\b|\bindexedDB\b|' + G + r'caches\s*\.\s*(open|match|keys|has|delete)\b|\b(self|window|globalThis)\s*\.\s*caches\b|navigator\s*\.\s*(serviceWorker|clipboard|geolocation|mediaDevices)', 'storage and device access belong to the kit (the best score is kept for you; progress is g.save(key, value) and g.load(key, fallback))'),
    (r'Math\s*\.\s*random\s*\(', 'Math.random breaks replay: use g.rand() for the game and g.fx() for looks'),
    (r'\bDate\s*\.\s*now\s*\(|new\s+Date\b|performance\s*\.\s*now\s*\(', 'the clock breaks replay: use the dt of update and g.time'),
    (r'\brequestAnimationFrame\b|\bsetInterval\b|\bsetTimeout\b', 'the kit runs the loop: use update(g, dt, input) and g.after(seconds, fn)'),
    (r'https?://|//[a-z0-9.-]+\.[a-z]{2,}/|\burl\s*\(\s*[\'"]?(https?:|//|data:)', 'no external address: every picture is drawn or comes from the kit'),
    (r'</\s*script|<!--|^\s*-->', 'the code may not hold a script-closing or comment tag (a line may not start with -->)'),
    (r'\bdocument\s*\.\s*(createElement|body|head|getElementById|querySelector)|\.innerHTML\b|\binsertAdjacent', 'the page belongs to the kit: draw on the canvas context you are given'),
    (r'\bAudioContext\b|webkitAudioContext', 'sound goes through g.sound (play, tone, music)'),
]
_COMPILED = [(re.compile(r[0]), r[1], r[2] if len(r) > 2 else None) for r in _RULES]


_REGEX_AFTER = set('(=:,[!&|?{};+-*%<>~^')


def _strip(code: str) -> str:
    """The code with strings, comments and regular-expression literals blanked, line structure kept, so a rule does not fire on a word inside a
    sentence the player reads or a comment, but does fire on code. A template literal is blanked outside its ${ }, and the code inside ${ } is kept."""
    out, i, n = [], 0, len(code)
    stack = []                       # nested template literals: how many { are open inside the ${ } of each
    last = ''                        # the last significant character, to tell a regex literal from a division
    def blank(c):
        return '\n' if c == '\n' else ' '
    while i < n:
        ch = code[i]
        if code.startswith('//', i):
            j = code.find('\n', i)
            j = n if j < 0 else j
            out.append(' ' * (j - i)); i = j; continue
        if code.startswith('/*', i):
            j = code.find('*/', i + 2)
            j = n if j < 0 else j + 2
            out.append(''.join(blank(c) for c in code[i:j])); i = j; continue
        if ch in '\'"':
            j = i + 1
            while j < n and code[j] != ch and code[j] != '\n':
                j += 2 if code[j] == '\\' else 1
            out.append(ch + ''.join(blank(c) for c in code[i + 1:j]) + (ch if j < n and code[j] == ch else ''))
            i = j + 1; last = ch; continue
        if ch == '`' or (stack and ch == '}' and stack[-1] == 0):
            if ch == '}':
                stack.pop(); out.append('}')
                i += 1
            else:
                out.append('`'); i += 1
            j = i                    # inside the template text: blank until the closing backtick or the next ${
            while j < n and code[j] != '`' and not code.startswith('${', j):
                j += 2 if code[j] == '\\' else 1
            out.append(''.join(blank(c) for c in code[i:j]))
            if j < n and code[j] == '`':
                out.append('`'); i = j + 1; last = '`'
            elif j < n:
                out.append('${'); stack.append(0); i = j + 2; last = '{'
            else:
                i = j
            continue
        if stack:
            if ch == '{':
                stack[-1] += 1
            elif ch == '}':
                stack[-1] -= 1
        if ch == '/' and (last == '' or last in _REGEX_AFTER):
            j = i + 1
            in_class = False
            while j < n and code[j] != '\n' and (in_class or code[j] != '/'):
                if code[j] == '\\':
                    j += 1
                elif code[j] == '[':
                    in_class = True
                elif code[j] == ']':
                    in_class = False
                j += 1
            if j < n and code[j] == '/':
                out.append('/' + ' ' * (j - i - 1) + '/'); i = j + 1; last = '/'; continue
        out.append(ch)
        if not ch.isspace():
            last = ch
        i += 1
    return ''.join(out)


def check_code(code: str, max_chars: int = MAX_CODE_CHARS) -> list[str]:
    """Every problem of a game's code as a sentence naming the line; [] when it may be played."""
    if not isinstance(code, str) or not code.strip():
        return ['the game code is empty']
    problems = []
    if len(code) > max_chars:
        problems.append(f'the game code is {len(code):,} characters; at most {max_chars:,}')
    if 'Studio.game' not in code:
        problems.append('the code must call Studio.game({...}) once: it is how the page starts the game')
    elif len(re.findall(r'Studio\s*\.\s*game\s*\(', code)) != 1:
        problems.append('Studio.game must be called exactly once')
    bare = _strip(code)
    for n, line in enumerate(bare.split('\n'), 1):
        for rx, why, keep in _COMPILED:
            m = next((x for x in rx.finditer(line) if keep is None or keep(line, x)), None)
            if m:
                problems.append(f'line {n}: {m.group(0).strip()!r}: {why}')
    # a closing script tag or comment opener inside a string would end the page's script block: that one is checked on the raw text
    if re.search(r'</\s*script|<!--', code, re.I):
        problems.append('the code holds "</script" or "<!--" (even inside a text); write that text another way')
    return problems[:30]
