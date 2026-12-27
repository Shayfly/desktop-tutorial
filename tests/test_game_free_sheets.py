"""The animation sheets (step 1 of the animation, owner 2026-12-21): ONE Google picture per sheet, a 2x2 grid of four frames of one action of a character that already has its
picture; code only cuts it (key_sheet) and checks every cell. Every picture here is made by the test (PIL); no Google call, no money. NOT tested here: how often Google really meets the
sheet's requirements, and whether the character stays the same from frame to frame (the owner sees that in his own build). The numbers are estimates, not measured on a real sheet.
Mutations: tests/negative_controls/game_free_sheets.json."""
import io
import threading
import types

import pytest
from PIL import Image, ImageDraw

from omni_prod import game_studio_art as GA
from tests.test_game_free_world_art import GoogleSays, definite

CELL = 100


def sheet_png(cells=None, size=2 * CELL) -> bytes:
    """A sheet as Google is asked for it: four cells on flat green, a figure in each. cells[i] = None for an empty cell, or (left, top, right, bottom) of the figure in its cell."""
    good = (30, 20, 70, 90)                                     # 40x70 px: the margin is 20 px at the left, 30 above, 30 at the right and 10 under: the feet are on the line 90
    cells = cells or [good, (26, 22, 74, 90), (32, 18, 68, 90), (28, 24, 72, 90)]        # four different silhouettes on one foot line (90)
    im = Image.new('RGB', (size, size), (0, 255, 0))
    d = ImageDraw.Draw(im)
    for i, box in enumerate(cells):
        if box is not None:
            x, y = (i % 2) * (size // 2), (i // 2) * (size // 2)
            d.rectangle((x + box[0], y + box[1], x + box[2], y + box[3]), fill=(200, 40, 40))
    out = io.BytesIO()
    im.save(out, format='PNG')
    return out.getvalue()


def sprite_file() -> bytes:
    im = Image.new('RGBA', (60, 90), (0, 0, 0, 0))
    ImageDraw.Draw(im).rectangle((10, 5, 50, 85), fill=(40, 40, 200, 255))
    out = io.BytesIO()
    im.save(out, format='PNG')
    return out.getvalue()


# ---- key_sheet: what is cut, and every way a sheet is thrown away ---------------------------------------------------------------------------------------
def test_a_good_sheet_is_cut_into_four_frames_of_one_size_with_the_feet_on_one_line():
    frames = GA.key_sheet(sheet_png([(30, 20, 70, 90), (28, 22, 72, 91), (32, 19, 68, 90), (30, 21, 70, 89)]))
    assert len(frames) == GA.SHEET_FRAMES == 4
    images = [Image.open(io.BytesIO(f)) for f in frames]
    assert len({im.size for im in images}) == 1 and all(im.mode == 'RGBA' for im in images)
    feet = [im.getchannel('A').point(lambda a: 255 if a > 40 else 0).getbbox()[3] for im in images]
    assert max(feet) - min(feet) <= 2                              # one line (the cut box is shared, so what was a 2 px difference in the cell stays 2 px)
    assert images[0].width < CELL and images[0].height < CELL      # the empty margin of the cell was cut away


def test_one_empty_cell_throws_the_whole_sheet_away_and_names_the_cell():
    with pytest.raises(GA.ArtError, match=r'sheet cell 3 of 4'):
        GA.key_sheet(sheet_png([(30, 20, 70, 90), (30, 20, 70, 90), None, (30, 20, 70, 90)]))


def test_a_character_cut_off_at_the_edge_of_its_cell_throws_the_sheet_away():
    with pytest.raises(GA.ArtError, match=r'sheet cell 2 of 4.*touches the edge'):
        GA.key_sheet(sheet_png([(30, 20, 70, 90), (0, 20, 40, 40), (30, 20, 70, 90), (30, 20, 70, 90)]))
    with pytest.raises(GA.ArtError, match=r'sheet cell 4 of 4.*touches the edge'):
        GA.key_sheet(sheet_png([(30, 20, 70, 90), (30, 20, 70, 90), (30, 20, 70, 90), (45, 30, 55, 99)]))


def test_feet_that_are_not_on_one_line_throw_the_sheet_away_with_the_tolerance_in_the_message():
    with pytest.raises(GA.ArtError, match=r'feet of the 4 frames are not on one line.*at most 4%.*estimate, not measured'):
        GA.key_sheet(sheet_png([(30, 20, 70, 90), (30, 20, 70, 90), (30, 20, 70, 90), (30, 10, 70, 80)]))        # the last one stands 10 px higher: 10% of the cell
    GA.key_sheet(sheet_png([(30, 20, 70, 90), (30, 20, 70, 90), (30, 20, 70, 90), (30, 17, 70, 87)]))              # 3 px: inside the 4%


def test_a_sheet_that_is_not_square_or_not_an_image_is_refused_before_any_cell_is_cut():
    wide = Image.new('RGB', (400, 200), (0, 255, 0))
    out = io.BytesIO()
    wide.save(out, format='PNG')
    with pytest.raises(GA.ArtError, match='not the square it was asked at'):
        GA.key_sheet(out.getvalue())
    with pytest.raises(GA.ArtError, match='not an image'):
        GA.key_sheet(b'not a picture')


def test_the_sheet_prompt_asks_four_frames_of_the_same_character_with_no_gear_and_the_fixed_frames():
    for action in GA.SHEET_ACTIONS:
        p = GA.sheet_prompt('a football game', action)
        assert '2 by 2 grid of four equal square cells' in p and GA.SHEET_ACTIONS[action] in p and GA.NO_GEAR in p
        assert 'SAME character' in p and 'feet on the same horizontal line' in p and 'no text' in p and '#00ff00' in p.lower()
    with pytest.raises(ValueError, match='a sheet is one of'):
        GA.sheet_prompt('x', 'dance')


# ---- draw_sheets: the real _ask road, a provider that answers with the test's pictures ----------------------------------------------------------------------
class SheetSays(GoogleSays):
    """A provider stub with the connector's own shape (quote, submit, poll, collect). Every sheet has its own answers, in the order it asks; an Exception among them is raised by submit.
    The sheets are asked in parallel threads: with one list for all of them, the second sheet could take the answer of the first one's retry (2026-12-27: 3 requests in place of 4)."""

    def __init__(self, **answers):
        super().__init__()
        self.answers, self.prompts, self.ratios = {a: list(said) for a, said in answers.items()}, [], []
        self.asked, self.given, self.guard = [], {}, threading.Lock()

    def submit(self, req, idempotency_key):
        prompt = req.constraints['prompt']
        action, = [a for a, frames in GA.SHEET_ACTIONS.items() if frames in prompt]          # exactly one sheet asks this
        with self.guard:
            self.submits += 1
            handle = f'handle-{self.submits}'
            self.asked.append(action)
            self.prompts.append(prompt)
            self.ratios.append(req.constraints['aspect_ratio'])
            a = self.answers[action].pop(0)
            if isinstance(a, Exception):
                raise a
            self.given[handle] = a
        return handle

    def poll(self, handle):
        return types.SimpleNamespace(status='SUCCEEDED')

    def collect(self, handle):
        return types.SimpleNamespace(payloads=[types.SimpleNamespace(data=self.given[handle], mime_type='image/png')])


def art_with(*roles):
    """An ArtResult that already holds the pictures of `roles` ([(role, kind)])."""
    art = GA.ArtResult()
    art.english = 'a football game'
    art.report = {'roles': []}
    for role, kind in roles:
        path = GA.SPRITE_PATH.format(role=role)
        art.files[path], art.sprites[role] = (sprite_file(), 'image/png'), path
        art.report['roles'].append({'role': role, 'kind': kind, 'source': 'google', 'path': path})
    return art


GOOD = sheet_png()


def test_step_1_asks_the_hero_only_a_walk_sheet_and_an_action_sheet_not_an_enemy_nor_the_boss():
    art = art_with(('striker', 'hero'), ('goalie', 'enemy'), ('coach', 'boss'), ('ball', 'collectible'))
    assert GA.sheet_jobs(art) == [('striker', 'hero', 'walk'), ('striker', 'hero', 'action')]
    p = SheetSays(walk=[GOOD] * 3, action=[GOOD] * 3)
    GA.draw_sheets(p, art, build_id='b1')
    assert p.submits == 2 and set(p.ratios) == {GA.SHEET_RATIO}
    assert sorted(art.sheets) == ['striker'] and sorted(art.sheets['striker']) == ['action', 'walk']          # no enemy, no boss, no collectible: the hero's two
    assert art.sheets['striker']['walk'] == [f'assets/148ai-sheet-striker-walk-{i}.png' for i in range(4)]
    assert all(path in art.files and art.files[path][1] == 'image/png' for by in art.sheets.values() for ps in by.values() for p_ in [ps] for path in p_)
    assert len(art.report['sheets']) == 2 and art.report['sheets_failed'] == []
    row = art.report['sheets'][0]
    assert row['grid'] == '2x2' and row['frames'] == 4 and row['foot_tolerance'] == GA.SHEET_FOOT_TOLERANCE and 'estimate' in row['basis']
    assert sorted(p.asked) == ['action', 'walk']                             # each sheet asked for its own frames, once


def test_four_copies_of_one_picture_are_refused_not_paid_for_as_an_animation():
    same = (30, 20, 70, 90)
    with pytest.raises(GA.ArtError, match='the 4 frames are the same picture'):
        GA.key_sheet(sheet_png([same] * 4))
    art = art_with(('striker', 'hero'))
    GA.draw_sheets(SheetSays(walk=[sheet_png([same] * 4)], action=[GOOD]), art, build_id='b1')
    assert sorted(art.sheets['striker']) == ['action'] and [f['action'] for f in art.report['sheets_failed']] == ['walk'] and 'same picture' in art.report['sheets_failed'][0]['reason']


def test_a_sheet_with_a_bad_cell_is_thrown_away_whole_and_only_the_animation_is_lost():
    art = art_with(('striker', 'hero'))
    p = SheetSays(walk=[sheet_png([(30, 20, 70, 90), None, (30, 20, 70, 90), (30, 20, 70, 90)])], action=[GOOD])
    GA.draw_sheets(p, art, build_id='b1')
    assert 'walk' not in art.sheets.get('striker', {}) and sorted(art.sheets['striker']) == ['action']          # the action sheet was good and is kept
    assert [f['action'] for f in art.report['sheets_failed']] == ['walk']
    f = art.report['sheets_failed'][0]
    assert f['role'] == 'striker' and f['asked'] is True and 'sheet cell 2 of 4' in f['reason']
    assert art.sprites == {'striker': 'assets/148ai-sprite-striker.png'}                                       # the character keeps its idle picture
    assert not any('walk-' in k and 'sheet' in k for k in art.files)                                          # no frame of the thrown-away sheet is kept
    assert art.report.get('failed', []) == []                                                                 # a sheet is not a sprite failure: the build is not stopped by it (builder._stop_on_art_failure)


def test_an_image_google_drew_nothing_for_is_asked_exactly_one_more_time_and_then_dropped():
    art = art_with(('striker', 'hero'))
    nothing = definite('Google returned no image: it stopped with finishReason (NO_IMAGE)')
    p = SheetSays(walk=[nothing, GOOD], action=[nothing, nothing, GOOD])        # a third request of the action sheet would be answered, and seen
    GA.draw_sheets(p, art, build_id='b1')
    assert p.submits == 4                                                    # walk: refused, then the one retry succeeds; action: refused, the one retry refused too
    assert sorted(p.asked) == ['action', 'action', 'walk', 'walk'] and p.answers['action'] == [GOOD]
    assert sorted(art.sheets['striker']) == ['walk']
    failed = art.report['sheets_failed']
    assert [f['action'] for f in failed] == ['action'] and 'after one retry' in failed[0]['reason']
    assert failed[0]['reason'].count('Google returned no image') == 2         # both answers were the empty one: no fault of this double is taken for it


def test_the_order_in_which_the_two_sheets_ask_changes_nothing():
    """The order that failed the test above on 2026-12-27, forced: the action sheet asks before the walk sheet's one retry."""
    other = threading.Event()

    class InThatOrder(SheetSays):
        def submit(self, req, idempotency_key):
            if GA.SHEET_ACTIONS['walk'] in req.constraints['prompt'] and 'walk' in self.asked:
                assert other.wait(10), 'the action sheet never asked'
            try:
                return super().submit(req, idempotency_key)
            finally:
                if 'action' in self.asked:
                    other.set()
    art = art_with(('striker', 'hero'))
    nothing = definite('Google returned no image: it stopped with finishReason (NO_IMAGE)')
    p = InThatOrder(walk=[nothing, GOOD], action=[nothing, nothing])
    GA.draw_sheets(p, art, build_id='b1', parallel=2)
    assert sorted(p.asked) == ['action', 'action', 'walk', 'walk'] and sorted(art.sheets['striker']) == ['walk']
    assert [f['action'] for f in art.report['sheets_failed']] == ['action'] and 'after one retry' in art.report['sheets_failed'][0]['reason']
    assert art.report['sheets_failed'][0]['reason'].count('Google returned no image') == 2


def test_an_unknown_outcome_is_never_sent_twice_and_the_sheet_is_dropped():
    from omni_prod.providers.google_image import GoogleImageRefused
    unknown = GoogleImageRefused('Google image request failed (HTTP 503); whether it was charged is unknown', definite=False).as_capability_error()
    art = art_with(('striker', 'hero'))
    p = SheetSays(walk=[unknown, GOOD], action=[GOOD])
    GA.draw_sheets(p, art, build_id='b1')
    assert p.submits == 2                                                    # one per sheet, none repeated
    assert sorted(art.sheets['striker']) == ['action'] and [f['action'] for f in art.report['sheets_failed']] == ['walk']
    assert 'whether it was charged is unknown' in art.report['sheets_failed'][0]['reason']


def test_a_sheet_over_the_cap_is_not_asked_and_a_retry_is_not_counted_twice():
    art = art_with(('striker', 'hero'))
    art.extra = GA.MAX_IMAGES                                                # the game already holds as many pictures as the cap allows
    p = SheetSays()
    GA.draw_sheets(p, art, build_id='b1')
    assert p.submits == 0 and art.sheets == {}
    assert all(f['reason'].startswith('over the cap of 40 generated') for f in art.report['sheets_failed']) and len(art.report['sheets_failed']) == 2 and all(f['asked'] is False for f in art.report['sheets_failed'])
    art = art_with(('striker', 'hero'))
    art.extra = GA.MAX_IMAGES - 1                                            # room for exactly ONE picture
    nothing = definite('Google returned no image')
    p = SheetSays(walk=[nothing, GOOD], action=[GOOD])
    GA.draw_sheets(p, art, build_id='b1', parallel=1)
    assert p.submits == 2 and sorted(art.sheets['striker']) == ['walk']      # the retry of the walk sheet used the walk sheet's own slot: the action sheet then found the cap full
    assert [f['action'] for f in art.report['sheets_failed']] == ['action'] and art.report['sheets_failed'][0]['asked'] is False


def test_a_sheet_decided_in_an_earlier_round_is_not_asked_again():
    art = art_with(('striker', 'hero'))
    p = SheetSays(walk=[GOOD] * 2, action=[GOOD] * 2)
    GA.draw_sheets(p, art, build_id='b1')
    GA.draw_sheets(p, art, build_id='b1')
    assert p.submits == 2


def test_a_character_without_a_picture_has_no_sheet_and_nothing_is_asked():
    art = art_with()
    art.report['roles'].append({'role': 'ghost', 'kind': 'hero', 'source': 'fallback'})
    p = SheetSays()
    GA.draw_sheets(p, art, build_id='b1')
    assert p.submits == 0 and art.sheets == {}


# ---- the builder: behind OMNI_GAME_SHEETS, the sheets reach the repository, the page and .omni/art.json, and a bad sheet never stops the build -----------------------------
class SheetTransport:
    """The sprites test's transport, with sheets answered from `sheet` (a request whose prompt asks for the animation sheet)."""

    def __new__(cls, sheet=None, **kw):
        from tests.test_game_free_sprites import Transport

        class T(Transport):
            def __call__(self, req, **kwargs):
                import base64
                import json as _json
                body = _json.loads(req.data)
                if 'A character animation sheet for this game' in body['contents'][0]['parts'][0]['text']:
                    self.calls.append({'url': req.full_url, 'body': body})
                    self.sheets = getattr(self, 'sheets', 0) + 1
                    return io.BytesIO(_json.dumps({'candidates': [{'content': {'parts': [{'inlineData': {'mimeType': 'image/png', 'data': base64.b64encode(sheet or GOOD).decode()}}]}}]}).encode())
                return super().__call__(req, **kwargs)
        return T(**kw)


def test_the_flag_is_off_by_default_and_an_unknown_value_raises():
    assert GA.sheets_mode({}) == 'off' and GA.sheets_mode({'OMNI_GAME_SHEETS': ' ON '}) == 'on'
    with pytest.raises(ValueError, match='OMNI_GAME_SHEETS must be one of'):
        GA.sheets_mode({'OMNI_GAME_SHEETS': 'yes'})


def test_with_the_flag_off_no_sheet_is_asked(monkeypatch):
    from tests.test_game_free_sprites import built
    monkeypatch.delenv('OMNI_GAME_SHEETS', raising=False)
    t = SheetTransport()
    s, _, files = built(t)
    assert getattr(t, 'sheets', 0) == 0 and not any('148ai-sheet-' in p for p in files) and 'sheets' not in files['index.html'].split('window.__art')[1].split('</script>')[0]


def test_with_the_flag_off_art_json_has_exactly_the_keys_main_writes(monkeypatch):
    import json
    from tests.test_game_free_sprites import built
    monkeypatch.delenv('OMNI_GAME_SHEETS', raising=False)
    _, _, files = built(SheetTransport())
    art = json.loads(files['.omni/art.json'])
    assert list(art) == ['schema', 'roles', 'cap', 'quoted_usd', 'provider', 'fallbacks', 'dropped', 'stages']          # main's keys, in main's order: no sheets, sheets_failed, sheet_numbers


def test_an_unknown_flag_value_stops_the_build_it_is_not_logged_and_ignored(monkeypatch):
    from tests.test_game_free_sprites import built
    monkeypatch.setenv('OMNI_GAME_SHEETS', 'yes')
    t = SheetTransport()
    with pytest.raises(ValueError, match='OMNI_GAME_SHEETS must be one of'):
        built(t)
    assert getattr(t, 'sheets', 0) == 0
    monkeypatch.setenv('OMNI_GAME_SHEETS', 'yes')
    from tests.test_game_free_sprites import answer, Gateway
    from omni_prod.game_free import builder as B
    s = B.FreeState(build_id='b9', art_plan=None)                                                                       # no art plan: the flag is not read, as before
    s.request = 'a space courier game'
    B.FreeGenerator(Gateway([answer()]), s).generate(None)


def test_an_unknown_flag_value_stops_a_repair_round_too(monkeypatch):
    from tests.test_game_free_sprites import answer, Gateway, provider
    from omni_prod.game_free import builder as B
    monkeypatch.setenv('OMNI_GAME_SHEETS', 'yes')
    s = B.FreeState(build_id='b9', art_plan=GA.ArtPlan(provider(SheetTransport()), lambda x: x))
    s.request, s.code = 'a space courier game', 'x'
    gw = Gateway([answer()])
    with pytest.raises(ValueError, match='OMNI_GAME_SHEETS must be one of'):
        B.FreeRepairer(gw, s).repair(spec=None, repo_summary={}, failures=[])
    assert gw.calls == []                                                                                   # stopped before the model was asked


def test_with_the_flag_on_the_sheets_reach_the_repository_the_page_and_art_json(monkeypatch):
    import json
    from omni_prod.game_free import assemble, builder as B
    from tests.test_game_free_sprites import built
    monkeypatch.setenv('OMNI_GAME_SHEETS', 'on')
    t = SheetTransport()
    s, _, files = built(t)
    walk = [f'assets/148ai-sheet-pilot-walk-{i}.png' for i in range(4)]
    assert set(walk) <= set(files) and all(f'assets/148ai-sheet-pilot-action-{i}.png' in files for i in range(4))      # the hero has both sheets; the rock is an obstacle: none
    assert t.sheets == len(s.art.report['sheets']) == 2 and not any('sheet-rock' in p for p in files)
    art = json.loads(files['.omni/art.json'])
    assert {x['action'] for x in art['sheets'] if x['role'] == 'pilot'} == {'walk', 'action'}
    assert art['sheet_numbers']['foot_tolerance'] == GA.SHEET_FOOT_TOLERANCE and 'estimate' in art['sheet_numbers']['basis'] and art['sheets_failed'] == []
    assert art['cap']['counted'] == GA.STAGES + 2 + t.sheets                                                    # every sheet is one picture of the cap, and counted once
    page = files['index.html']
    assert '"sheets": {' in page and json.dumps(walk) in page
    paths = B.art_paths(files)
    notes = json.loads(files['.omni/design.json'])
    assert paths['sheets']['pilot']['walk'] == walk
    rebuilt = assemble.build_page(files['game.js'], title=notes['title'], lang=notes['lang'], art=paths)
    blob = lambda html: json.loads(html.split('window.__art = ')[1].split(';</script>')[0])                       # noqa: E731 -- the order of the keys differs, the content is the same
    assert blob(rebuilt) == blob(files['index.html']) and assemble.core(rebuilt) == assemble.core(files['index.html'])


def test_a_bad_sheet_does_not_stop_the_build_and_leaves_the_character_in_its_idle_picture(monkeypatch):
    import json
    from tests.test_game_free_sprites import built
    monkeypatch.setenv('OMNI_GAME_SHEETS', 'on')
    t = SheetTransport(sheet=sheet_png([(30, 20, 70, 90), None, (30, 20, 70, 90), (30, 20, 70, 90)]))
    s, _, files = built(t)                                                                                     # no GameArtFailed
    art = json.loads(files['.omni/art.json'])
    assert art['sheets'] == [] and len(art['sheets_failed']) == t.sheets and all('sheet cell 2 of 4' in f['reason'] for f in art['sheets_failed'])
    assert not any('148ai-sheet-' in p for p in files) and 'assets/148ai-sprite-pilot.png' in files and art['fallbacks'] == []
