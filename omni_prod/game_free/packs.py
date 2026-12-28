"""Added stages as DATA in their own files (OMNI_GAME_CONTINUE, continue_game.py). The owner 2026-12-28: 300 stages are enough.

A game.js is rewritten whole by the model on every change, so stages written in it cannot grow. An added stage is a JSON object in `packs/pack-NNNNN.js`;
`.omni/packs.json` is the index (the engine's own description of a stage, one example, how many stages game.js holds itself, the pack files). The page
holds only the index: a pack is loaded when the player reaches it and released afterwards. An addition writes its own new pack files and the index; no
existing pack is rewritten. The files are serialised here from validated JSON: no code of the model's is in them.
"""
from __future__ import annotations

import json
import re

INDEX = '.omni/packs.json'
SCHEMA = '148ai.game-packs/1'
PACK_PATH = re.compile(r'^packs/pack-([0-9]{5})\.js$')
PORTION = 10                  # stages asked of the model in one call and written as one file (an answer must fit one call); not a limit on a game
MAX_STAGES = 300              # the whole game: what tests/test_game_free_packs_browser.py measures, and what the customer is told when he reaches it
STAGE_CHARS = 4_000           # one stage's data

LOADER = """(function () {
  var list = window.__packs || [], got = {}, wait = {}, fails = {}, starts = [], n = 0, used = {}, TRIES = 3;
  list.forEach(function (p) { starts.push(n); n += p[1]; });
  function end(i, ok) { var w = wait[i] || []; delete wait[i]; w.forEach(function (f) { f(ok); }); }
  function said() {          // a stage file that cannot be had is told to the player, never a game that waits in silence
    if (document.getElementById('pack-error')) return;
    var d = document.createElement('div'), lang = (document.documentElement.lang || 'en').slice(0, 2);
    d.id = 'pack-error'; d.setAttribute('role', 'alert'); d.dir = 'auto';
    d.style.cssText = 'position:fixed;left:0;right:0;top:0;z-index:99;background:#300;color:#fff;font:16px sans-serif;padding:12px;text-align:center';
    d.textContent = { he: 'לא הצלחנו לטעון את השלב הזה. רעננו את הדף.', ar: 'تعذر تحميل هذه المرحلة. حدّثوا الصفحة.' }[lang] || 'This stage could not be loaded. Reload the page.';
    (document.body || document.documentElement).appendChild(d);
  }
  function failed(i) {          // tried again, later each time; after TRIES the player is told and everyone who waits gets false
    fails[i] = (fails[i] || 0) + 1; window.__packError = list[i][0];
    if (fails[i] < TRIES) { setTimeout(function () { ask(i); }, 500 * fails[i]); return; }
    said(); end(i, false);
  }
  function ask(i) {
    var s = document.createElement('script');
    s.src = list[i][0];
    s.onload = function () { s.remove(); if (!got[i] && wait[i]) failed(i); };          // loaded, and held no stages: damaged
    s.onerror = function () { s.remove(); failed(i); };
    document.head.appendChild(s);
  }
  window.__studio_pack = function (i, stages) { if (!list[i] || !Array.isArray(stages) || stages.length !== list[i][1]) return; got[i] = stages; end(i, true); };
  function which(k) { for (var i = list.length - 1; i >= 0; i--) if (k >= starts[i]) return i; return -1; }
  function load(i, done) {
    if (got[i]) { if (done) done(true); return; }
    if (wait[i]) { if (done) wait[i].push(done); return; }
    if (fails[i] >= TRIES) { said(); if (done) done(false); return; }
    wait[i] = done ? [done] : [];
    ask(i);
  }
  window.Packs = Object.freeze({
    count: function () { return n; },
    get: function (k) {
      if (!(k >= 0 && k < n && Math.floor(k) === k)) return null;
      var i = which(k);
      Object.keys(got).forEach(function (h) { if (+h !== i && +h !== i + 1) delete got[h]; });
      if (i + 1 < list.length) load(i + 1);
      if (!got[i]) { load(i); return null; }
      used[k] = true;
      return JSON.parse(JSON.stringify(got[i][k - starts[i]]));          // a copy: what the game does to it never changes the stage
    },
    ready: function (k) { return new Promise(function (r) { if (!(k >= 0 && k < n)) return r(false); load(which(k), r); }); },
    start: function () { return typeof window.__startStage === 'number' ? window.__startStage : null; },
    held: function () { return Object.keys(got).map(Number); },
    used: function () { return Object.keys(used).map(Number); }
  });
  if (n) load(0);
})();
"""

CONTRACT = (' STAGES AS DATA. The page gives the game a global object Packs that holds the stages added after the ones written in the code. '
            'Packs.count() is how many added stages there are. Packs.get(k) returns the data object of added stage k (0-based), or null while its file is still loading: '
            'then show the stage as loading and ask again in the next update; never keep more than the current stage\'s object. Packs.start() is null, or the added stage to start the play at. '
            'With N stages written in the code the game has N + Packs.count() stages: stage N + k is built from Packs.get(k) by ONE engine function, when the player reaches it '
            '(and when a saved game resumes there), and the win screen comes only after the last of them. ')


def read(repository: dict) -> dict | None:
    if INDEX not in repository:
        return None
    got = json.loads(repository[INDEX])
    if got.get('schema') != SCHEMA or not isinstance(got.get('packs'), list):
        raise ValueError(f'{INDEX} is not of schema {SCHEMA}')
    return got


def index_text(index: dict) -> str:
    return json.dumps(index, ensure_ascii=False, indent=1) + '\n'


def new_index(builtin: int, stage_format: str, example: dict) -> dict:
    return {'schema': SCHEMA, 'builtin': builtin, 'format': stage_format, 'example': example, 'packs': []}


def page_list(repository: dict) -> list | None:
    """[[path, how many stages]] for the page, or None for a game without packs. A listed file that is missing raises: a stage is never silently lost."""
    index = read(repository)
    if index is None:
        return None
    out = []
    for p in index['packs']:
        if not (PACK_PATH.match(str(p.get('path'))) and isinstance(p.get('count'), int) and p['count'] > 0 and p['path'] in repository):
            raise ValueError(f'{INDEX} names a pack that is not there or has no stages: {p!r}')
        out.append([p['path'], p['count']])
    return out


def check_list(packs) -> list:
    if not isinstance(packs, list) or not all(isinstance(p, list) and len(p) == 2 and PACK_PATH.match(str(p[0])) and isinstance(p[1], int) and p[1] > 0 for p in packs):
        raise ValueError(f'art packs is [[packs/pack-NNNNN.js, stages]], not {str(packs)[:200]!r}')
    return packs


def block(packs: list) -> str:
    return f'<script>window.__packs = {json.dumps(check_list(packs))};</script>\n<script>{LOADER}</script>\n'


def total(repository: dict) -> int:
    index = read(repository)
    return 0 if index is None else index['builtin'] + sum(p['count'] for p in index['packs'])


def check_stages(stages, count: int, backgrounds: int) -> list[str]:
    """The problems of one answer of the model: exactly `count` objects, each with a background the game has."""
    if not isinstance(stages, list) or len(stages) != count or not all(isinstance(s, dict) for s in stages):
        return [f'"stages" must be a list of exactly {count} stage objects']
    problems = []
    for i, stage in enumerate(stages):
        b = stage.get('background')
        if backgrounds and (isinstance(b, bool) or not isinstance(b, int) or not 0 <= b < backgrounds):
            problems.append(f'stage {i}: "background" must be a whole number from 0 to {backgrounds - 1}')
        if len(json.dumps(stage, ensure_ascii=False)) > STAGE_CHARS:
            problems.append(f'stage {i} is over {STAGE_CHARS} characters')
    return problems[:8]


def _file(number: int, stages: list) -> str:
    body = json.dumps(stages, ensure_ascii=True, separators=(',', ':')).replace('<', '\\u003c')
    return f'window.__studio_pack({number}, {body});\n'


def at(index: dict, stage: int) -> tuple[int, int]:
    """(which pack, place in it) of stage `stage`, counted from 1 over the whole game. A stage written in the code, or past the end, raises."""
    k = stage - index['builtin'] - 1
    for i, p in enumerate(index['packs']):
        if 0 <= k < p['count']:
            return i, k
        k -= p['count']
    raise ValueError(f'stage {stage} is not in a pack')


def replace(repository: dict, index: dict, pack: int, stages: list) -> dict:
    """The repository with that one pack written again. A stage whose object is the same is written byte for byte as before; no other file is touched."""
    if len(stages) != index['packs'][pack]['count']:
        raise ValueError('a pack keeps its number of stages')
    return {**repository, index['packs'][pack]['path']: _file(pack, stages)}


def add(repository: dict, index: dict, stages: list) -> tuple[dict, dict]:
    """(repository with one more pack file, index that names it). The files that were there are not touched."""
    number = len(index['packs']) + 1
    path = f'packs/pack-{number:05d}.js'
    if path in repository:
        raise ValueError(f'{path} exists and is not in the index')
    index = {**index, 'packs': [*index['packs'], {'path': path, 'count': len(stages)}]}
    return {**repository, path: _file(number - 1, stages), INDEX: index_text(index)}, index


def data_of(repository: dict, path: str) -> list:
    text = repository[path]
    return json.loads(text[text.index(', ') + 2:text.rindex(');')])
