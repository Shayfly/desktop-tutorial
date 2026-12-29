"""Added stages as data, played for real in Chromium (game_free/packs.py, packs_probe.py): a three-stage game is converted once, grows by repeated additions
to 300 stages, is opened, played across pack boundaries, saved, reloaded and continued. The game is a small hand-written one (not a model's), so these
numbers say what the STRUCTURE costs, not what a rich game costs. Mutations: tests/negative_controls/game_free_continue_browser.json."""
from __future__ import annotations

import importlib.util
import json
import time

import pytest

# a mark, not a skip at import: the unittest shards import every test module on a machine without Playwright
pytestmark = pytest.mark.skipif(importlib.util.find_spec('playwright') is None, reason='needs Playwright')

from omni_prod.game_free import builder as B  # noqa: E402
from omni_prod.game_free import continue_game as CG  # noqa: E402
from omni_prod.game_free import edit as GE  # noqa: E402
from omni_prod.game_free import packs as PK  # noqa: E402
from omni_prod.game_free import packs_probe as PP  # noqa: E402
from omni_prod.repository_assets import file_bytes  # noqa: E402
from tests.test_game_free_edit import SPEC  # noqa: E402
from tests.test_game_free_continue import (CHANGES, ENV, EXAMPLE, FORMAT, NEW_GAME, OLD_GAME, Bought, Model, addition, approve, taken,  # noqa: E402,F401
                                           built, flags, stage_data)


def test_a_three_stage_game_is_converted_once_and_grows_again_with_the_stages_really_loading(built, flags):
    bought = Bought()
    _, out = approve(built, Model(plan=addition(stages=3)), bought)
    assert out.status == 'ready_for_review', out.to_evidence_dict()
    v2 = out.candidate_repository
    _, out2 = approve(v2, Model(plan=addition(stages=21), code='NOT USED'), bought)
    assert out2.status == 'ready_for_review', out2.to_evidence_dict()
    v3 = out2.candidate_repository
    assert PK.total(v3) == 27 and v3['packs/pack-00001.js'] == v2['packs/pack-00001.js'] and bought.transport.calls == []
    got = PP.play_files({p: file_bytes(p, c) for p, c in CG.played(v3).items()}, trace=True, stages=[0, 13, 23])
    assert PP.problems_of(got) == [], got
    before = PP.play_files({p: file_bytes(p, c) for p, c in CG.played(built).items()}, trace=True, stages=[])
    rows = before['trace']['rows']
    won = next(i for i, row in enumerate(rows) if row['status'] != 'playing')          # the old game ends there, the grown one goes on
    assert PP.differences({'rows': rows[:won]}, {'rows': got['trace']['rows']}) == [], 'the three stages he had play as before'
    assert rows[-1]['v'] != rows[0]['v'], 'the scripted run moves the player: the comparison compares something'


def test_a_conversion_that_moves_the_player_differently_is_not_delivered(built, flags):
    _, out = approve(built, Model(plan=addition(stages=3), code=NEW_GAME.replace('900 * dt', '700 * dt')), Bought())
    assert out.status == 'failed' and out.billable is False
    assert 'the first run differs' in json.dumps(out.to_evidence_dict()['verification'])


@pytest.mark.parametrize('code, named', [
    (NEW_GAME.replace("g.save('save'", "g.save('prog'").replace("g.load('save'", "g.load('prog'"), 'save keys'),
    (NEW_GAME.replace("g.load('save', { level: 0 }).level", "(g.load('save', { stage: 0 }).stage || 0)").replace('{ level: s.level }', '{ stage: s.level }'), 'save keys'),
    (NEW_GAME.replace("g.load('save'", "g.load('prog'"), 'saved by the old version'),
    (NEW_GAME.replace("controls: { move: 'lr' }", "controls: { move: 'all' }"), 'the controls changed'),
    (NEW_GAME.replace('if (s.level >= total()) g.win();', ''), 'won before')], ids=['save-key', 'save-shape', 'load-key', 'controls', 'no-win'])
def test_a_conversion_that_changes_saving_controls_or_winning_is_not_delivered(built, flags, code, named):
    assert code != NEW_GAME
    _, out = approve(built, Model(plan=addition(stages=3), code=code), Bought())
    assert out.status == 'failed' and named in json.dumps(out.to_evidence_dict()['verification']), out.to_evidence_dict()['verification']


def test_the_old_game_is_played_until_it_saves_and_wins(built):
    got = PP.play_files({p: file_bytes(p, c) for p, c in CG.played(built).items()}, trace=True, stages=[])['trace']
    assert got['won'] is True and PP.saved_shape(got['save']) == {'save': {'level': 'number'}} and got['resume']['hits'] == 1, got


def in_a_sandbox(payload):
    """The sandbox's side: the snapshot's files as the runner writes them (a picture as its bytes), and the command really run there."""
    import subprocess
    import sys
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as root:
        for path, text in payload['repository'].items():
            target = Path(root) / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(file_bytes(path, text))
        done = subprocess.run([sys.executable, *payload['argv'][1:]], cwd=root, capture_output=True, text=True, timeout=150)
    return {'returncode': done.returncode, 'stdout': done.stdout, 'stderr': done.stderr}


OLD_PLACED = OLD_GAME.replace('s.p = { x: 40 }; g.track', 's.p = { x: 40 + s.level * 30 }; g.track')          # where he stands says which stage was loaded
NEW_PLACED = NEW_GAME.replace('s.p = { x: 40 }; g.track', 's.p = { x: 40 + s.level * 30 }; g.track')
# the same save key and the same shape, and another meaning: a new save is read right and an old player's is not
MISREADS = NEW_PLACED.replace("g.save('save', { level: s.level })", "g.save('save', { level: s.level + 100 })").replace(
    "s.level = g.load('save', { level: 0 }).level;", "s.level = Math.max(0, g.load('save', { level: 100 }).level - 100);")


@pytest.mark.parametrize('code, kept', [(NEW_PLACED, True), (MISREADS, False)], ids=['reads-it', 'misreads-it'])
def test_the_save_of_an_old_player_is_tried_in_the_converted_game_by_the_sandboxs_own_script(built, flags, code, kept):
    """The production road: the real remote executor with its request policy and the script's own __main__, in a process of its own. A save of the old version has
    the same key and shape for both games; only trying it tells them apart."""
    from tests.sandbox_double import RealPolicySandbox
    from tests.test_game_free_edit import OK_PROBE, engine
    assert len({OLD_PLACED, OLD_GAME, NEW_PLACED, NEW_GAME, MISREADS}) == 5
    notes = json.loads(built[B.NOTES_FILE])
    old = {**built, B.CODE_FILE: OLD_PLACED, B.PAGE_FILE: B.build_page(OLD_PLACED, title=notes['title'], lang=notes['lang'], art=B.art_paths(built), max_chars=B.limits_for(True)[0])}
    model, bought, box = Model(plan=addition(stages=3), code=code), Bought(), RealPolicySandbox(in_a_sandbox)

    def ask(repo, words):
        e = engine(model, lambda page, files=None: OK_PROBE, owner=True, art_plan=bought.plans(model), sandbox=box)
        e.modification_id = f'mod_change_{next(CHANGES)}'          # every change has its own id, as on the server: the plan names the change that asked for it
        return taken(e, repo, words).propose(spec=SPEC, repository=repo, followup=words)
    first = ask(old, 'add three stages')
    out = ask(first.candidate_repository, CG.mark(first.to_evidence_dict()['game_addition']['proposal']))
    if kept:
        assert out.status == 'ready_for_review', out.to_evidence_dict()['verification']
    else:
        assert out.status == 'failed' and 'saved by the old version does not continue the same' in json.dumps(out.to_evidence_dict()['verification']), out.to_evidence_dict()['verification']
    assert box.requests and all(len(r['argv']) < 5 for r in box.requests)


def test_a_game_that_is_won_only_by_holding_a_direction_is_still_seen_to_be_winnable(built):
    slow = OLD_GAME.replace('900 * dt', '100 * dt')
    assert slow != OLD_GAME
    notes = json.loads(built[B.NOTES_FILE])
    page = B.build_page(slow, title=notes['title'], lang=notes['lang'], art=B.art_paths(built), max_chars=B.limits_for(True)[0])
    got = PP.play_files({p: file_bytes(p, c) for p, c in CG.played({**built, B.CODE_FILE: slow, B.PAGE_FILE: page}).items()}, trace=True, stages=[])['trace']
    assert got['rows'][-1]['status'] == 'playing' and got['won'] is True, got['rows'][-1]


def test_added_stages_the_game_does_not_read_are_caught(built, flags):
    code = NEW_GAME.replace('if (Packs.start() !== null) s.level = 3 + Packs.start(); ', '')
    _, out = approve(built, Model(plan=addition(stages=3), code=code), Bought())
    assert out.status == 'failed' and 'never read its data' in json.dumps(out.to_evidence_dict()['verification'])


def test_the_bot_finishes_what_it_can_also_across_a_pack_boundary_and_says_the_rest(built):
    """Real Chromium, the probe's own simple player. Doors near the start are reachable by it; a far door is not: that is "not decided", never a fault."""
    from omni_prod.game_free.probe import _bot
    repo = {**built, B.CODE_FILE: NEW_GAME, PK.INDEX: PK.index_text(PK.new_index(3, FORMAT, EXAMPLE))}
    stages = [{'background': 0, 'door': 0.2, 'enemy': 0.5} for _ in range(12)]
    stages[1]['door'] = 0.95
    repo, index = PK.add(repo, PK.read(repo), stages[:10])
    repo, index = PK.add(repo, index, stages[10:])
    notes = json.loads(repo[B.NOTES_FILE])
    repo[B.PAGE_FILE] = B.build_page(NEW_GAME, title=notes['title'], lang=notes['lang'], art=B.art_paths(repo), max_chars=B.limits_for(True)[0])
    got = PP.play_files({p: file_bytes(p, c) for p, c in CG.played(repo).items()}, trace=False, stages=[], bot=[0, 1, 9, 11], script=_bot(960, 540))
    assert [(r['k'], r['finished']) for r in got['bot']] == [(0, True), (1, False), (9, True), (11, True)], got
    from tests.sandbox_double import RealPolicySandbox
    there = CG.stages_check(CG.played(repo), RealPolicySandbox(in_a_sandbox), trace=False, stages=[], bot=[0, 1], script=_bot(960, 540))
    assert [(r['k'], r['finished']) for r in there['bot']] == [(0, True), (1, False)], 'the player walks in the sandbox too'


def test_the_games_own_probe_is_given_the_pack_files(built):
    from omni_prod.game_free import probe as P
    seen = {}

    def probe(page, files=None):
        seen.update(files or {})
        return P.probe_html(page, files={p: file_bytes(p, c) if isinstance(c, str) else c for p, c in (files or {}).items()})
    repo = three_hundred(built)
    stage = B.FreeProbeExecutor(probe, None)
    stage.state = B.FreeState(build_id='b', owner=True)
    report = stage.execute(repository=repo, spec=SPEC)
    assert sum(p.startswith('packs/') for p in seen) == len(PK.read(repo)['packs'])
    assert not [f for f in report.failures if 'packs' in f.message or 'Failed to load' in f.message or 'ERR_' in f.message], report.failures


# ---- 300 stages ------------------------------------------------------------------------------------------------------------------------------------------
def three_hundred(built: dict) -> dict:
    """The converted game with 297 stages in packs of PK.PORTION, assembled by the builder's own page assembler."""
    repo = {**built, B.CODE_FILE: NEW_GAME, PK.INDEX: PK.index_text(PK.new_index(3, FORMAT, EXAMPLE))}
    index = PK.read(repo)
    left = PK.MAX_STAGES - 3
    while left:
        repo, index = PK.add(repo, index, stage_data(min(PK.PORTION, left)))
        left -= min(PK.PORTION, left)
    notes = json.loads(repo[B.NOTES_FILE])
    repo[B.PAGE_FILE] = B.build_page(NEW_GAME, title=notes['title'], lang=notes['lang'], art=B.art_paths(repo), max_chars=B.limits_for(True)[0])
    return repo


def test_three_hundred_stages_open_play_across_packs_save_and_continue(built, tmp_path, capsys):
    from playwright.sync_api import sync_playwright
    repo = three_hundred(built)
    assert PK.total(repo) == PK.MAX_STAGES == 300
    size = sum(map(len, repo.values()))
    packs = sum(len(c) for p, c in repo.items() if p.startswith('packs/'))
    assert size < 2_000_000 and packs < 40_000
    for name, content in CG.played(repo).items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes(file_bytes(name, content))
    import functools
    import http.server
    import os
    import threading
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(PP._Quiet, directory=str(tmp_path)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f'http://127.0.0.1:{server.server_port}/index.html'
    # every stage, one after the other: the right arrow is held until the door, the next pack is waited for as a player's device loads it
    walk = """async (upTo) => { const S = window.__studio; let most = 0;
      const done = () => JSON.parse(JSON.parse(S.savedText() || '{}').save || '{"level":0}').level;
      for (let i = 0; i < upTo && S.status() === 'playing'; i++) { if (i >= 3) await window.Packs.ready(i - 3); for (let n = 0; n < 60 && done() === i && S.status() === 'playing'; n++) S.run(5, [[0, 'right', true]]); most = Math.max(most, window.Packs.held().length); }
      return { status: S.status(), score: S.stats().score, most: most, error: window.__packError || null }; }"""
    try:
        with sync_playwright() as p:
            exe = os.environ.get('OMNI_CHROMIUM') or os.environ.get('CHROMIUM_PATH')
            browser = p.chromium.launch(args=['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu'], **({'executable_path': exe} if exe else {}))
            context = browser.new_context(viewport={'width': 960, 'height': 540})
            page = context.new_page()
            errors = []
            page.on('pageerror', lambda e: errors.append(str(e)))
            started = time.monotonic()
            page.goto(url)
            page.wait_for_function('() => window.__studio && window.Packs.held().length > 0')
            opened = time.monotonic() - started
            cdp = context.new_cdp_session(page)
            cdp.send('Performance.enable')

            def heap():
                cdp.send('HeapProfiler.collectGarbage')
                return {m['name']: m['value'] for m in cdp.send('Performance.getMetrics')['metrics']}['JSHeapUsedSize']
            first = heap()
            page.evaluate('() => window.__studio.start()')
            halfway = page.evaluate(walk, 157)
            middle = heap()
            assert halfway['status'] == 'playing' and halfway['score'] == 1570 and halfway['error'] is None, halfway
            page.reload()          # closed and opened again: the save is on the device
            page.wait_for_function('() => window.__studio')
            page.evaluate('() => window.__studio.start()')
            assert json.loads(json.loads(page.evaluate('() => window.__studio.savedText()'))['save']) == {'level': 157}
            rest = page.evaluate("""async () => { const S = window.__studio; let n = 0; const done = () => JSON.parse(JSON.parse(S.savedText()).save).level; for (let i = 157; i < 300 && S.status() === 'playing'; i++) { await window.Packs.ready(i - 3); for (let m = 0; m < 60 && done() === i && S.status() === 'playing'; m++) S.run(5, [[0, 'right', true]]); n++; }
              return { status: S.status(), played: n, used: window.Packs.used().length, last: Math.max(...window.Packs.used()), held: window.Packs.held().length }; }""")
            last = heap()
            assert rest == {'status': 'won', 'played': 143, 'used': 143, 'last': 296, 'held': rest['held']}, rest
            assert halfway['most'] <= 2 and rest['held'] <= 2 and errors == []
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
    with capsys.disabled():
        print(f'\nPACKS_300 files={size} chars packs={packs} chars open={opened:.2f}s heap_open={first / 1e6:.1f}MB heap_stage157={middle / 1e6:.1f}MB heap_stage300={last / 1e6:.1f}MB')
    assert last < first + 10_000_000, 'released packs do not pile up'
