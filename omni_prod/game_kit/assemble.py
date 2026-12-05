"""A validated game definition -> one self-contained HTML page (warehouse 134).

The page is the tested runtime (runtime.js, byte for byte) plus the definition as JSON. No network, no external
file: it opens from a file, a preview or a deployment the same way, on the phone and on the computer.

Game plan G0 (2026-12-04): runtime.js holds one marker, LAYER_MARK, where the layer files (layers/NN-name.js: effects,
sound, later the HUD and touch) are put in, in the order of their names, each in a function of its own, followed by the
count the runtime checks. A later step adds a file and edits no line of runtime.js. RUNTIME is the runtime WITH its
layers -- the script the page carries. The marker stands OUTSIDE the runtime's closure (owner's decision after the review,
2026-12-04): a layer is a function of one frozen api and has no lexical access to the game's state. Anything unexpected (no marker or two, a file named otherwise, an empty file, a
file that could close the script block) raises when this module is imported: a page is never assembled from a part.
"""
from __future__ import annotations

import html
import json
import re
from pathlib import Path

from .schema import direction, validate

LAYER_MARK = '/*@@148AI-LAYERS@@*/'
LAYERS_DIR = Path(__file__).with_name('layers')
_LAYER_NAME = re.compile(r'^[0-9]{2}-[a-z]+\.js$')


def assemble_runtime(source: str, layers_dir: Path) -> str:
    """runtime.js with every layer file put in at its one marker; raises ValueError naming the problem.

    The marker stands OUTSIDE the runtime's closure. Each layer becomes a function that takes one argument, `api`, and is
    defined at the top level of the script: its scope holds only the page's globals, so it has no lexical access to the
    game's state, random source, input or definition. The runtime calls it with a frozen api (events, a read-only snapshot,
    the layer's own random source, the canvas context, the palette) and checks the count it was told to expect."""
    if source.count(LAYER_MARK) != 1:
        raise ValueError(f'runtime.js must hold the layer marker exactly once, found {source.count(LAYER_MARK)}')
    files = sorted(layers_dir.iterdir()) if layers_dir.is_dir() else []
    if not files:
        raise ValueError(f'no layer files in {layers_dir}')
    parts = []
    for f in files:
        if not f.is_file() or not _LAYER_NAME.match(f.name):
            raise ValueError(f'{f.name}: a layer is a file named NN-name.js')
        text = f.read_text(encoding='utf-8')
        if not text.strip():
            raise ValueError(f'{f.name}: the layer file is empty')
        if LAYER_MARK in text or re.search(r'</script|<!--', text, re.IGNORECASE):
            raise ValueError(f'{f.name}: the layer holds the marker, a closing script tag or a comment opener')
        parts.append(f"{{ file: '{f.name}', make: function (api) {{ 'use strict'; // layers/{f.name}\n{text.rstrip()}\n}} }}")
    block = f'window.__148aiLayers = {{ expected: {len(files)}, makers: [\n' + ',\n'.join(parts) + '\n] };\n'
    return source.replace(LAYER_MARK, block)


RUNTIME_SOURCE = (Path(__file__).with_name('runtime.js')).read_text(encoding='utf-8')
RUNTIME = assemble_runtime(RUNTIME_SOURCE, LAYERS_DIR)
# A kind with a layer file of its own (game plan G4a): the layer goes in a script BEFORE the runtime and registers itself in
# window.__148aiKinds; the runtime hands it its host. Only the layer of the definition's own kind is in the page.
LAYERS = {'rider': (Path(__file__).with_name('rider.js')).read_text(encoding='utf-8')}

_CSS = """
*{box-sizing:border-box}html,body{margin:0;height:100%;overflow:hidden;background:#000;touch-action:none;
-webkit-user-select:none;user-select:none;font-family:system-ui,-apple-system,"Segoe UI",Arial,sans-serif}
#game{display:block;width:100vw;height:100vh}
#screen{position:fixed;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px;
background:rgba(0,0,0,.55);color:#fff;text-align:center;padding:24px}
#screen[hidden]{display:none}
#screen-title{margin:0;font-size:clamp(28px,6vw,56px);line-height:1.1}
#screen-text{margin:0;font-size:clamp(17px,2.6vw,24px);max-width:36ch;opacity:.92}
#screen-btn{font:inherit;font-size:22px;font-weight:700;min-width:180px;min-height:56px;border:0;border-radius:14px;
padding:0 28px;background:#fff;color:#111;cursor:pointer}
#screen-btn:focus-visible{outline:4px solid #ffd54a;outline-offset:3px}
#touch{position:fixed;inset:auto 0 0 0;display:flex;justify-content:space-between;align-items:flex-end;gap:10px;
padding:14px max(14px,env(safe-area-inset-right)) max(14px,env(safe-area-inset-bottom)) max(14px,env(safe-area-inset-left));
pointer-events:none;direction:ltr}
#touch[hidden]{display:none}
.tb{pointer-events:auto;width:68px;height:68px;border-radius:50%;border:2px solid rgba(255,255,255,.55);
background:rgba(0,0,0,.35);color:#fff;font-size:28px;line-height:1;touch-action:none}
.tb:active{background:rgba(255,255,255,.3)}
.tb-jump,.tb-fire{margin-inline-start:auto;width:84px;height:84px}
#rotate{position:fixed;top:max(10px,env(safe-area-inset-top));inset-inline:12px;padding:10px 14px;border-radius:12px;
background:rgba(0,0,0,.6);color:#fff;font-size:16px;text-align:center;pointer-events:none}
#rotate[hidden]{display:none}
"""


def build_html(defn: dict) -> str:
    validate(defn)
    page_def = dict(defn, dir=direction(defn))
    # Every '<' of the definition is written as the JSON escape \u003c (JSON.parse gives it back unchanged). Escaping only
    # '</' left '<!--<script' alive: inside a script block that opens the "double escaped" state, where the real closing tag
    # no longer ends the block and the page swallows the rest of itself (F5 of the pre-merge review 2026-11-28).
    data = json.dumps(page_def, ensure_ascii=False).replace('<', '\\u003c')
    title = html.escape(defn['title'])
    return (
        '<!doctype html>\n'
        f'<html lang="{defn["lang"]}" dir="{page_def["dir"]}">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,viewport-fit=cover">\n'
        f'<meta name="theme-color" content="{defn["palette"]["bg"]}">\n'
        f'<title>{title}</title>\n<style>{_CSS}</style>\n</head>\n<body>\n'
        f'<canvas id="game" role="img" aria-label="{title}"></canvas>\n'
        '<div id="screen" role="dialog" aria-live="polite"><h1 id="screen-title"></h1><p id="screen-text"></p>'
        '<button id="screen-btn" type="button"></button></div>\n'
        '<div id="touch" hidden></div>\n'
        '<div id="rotate" role="status" hidden></div>\n'
        f'<script id="game-def" type="application/json">{data}</script>\n'
        + (f'<script>{LAYERS[defn["kind"]]}</script>\n' if defn['kind'] in LAYERS else '')
        + f'<script>{RUNTIME}</script>\n</body>\n</html>\n'
    )
