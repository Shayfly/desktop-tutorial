"""The interface pictures of the free games (omni_prod/game_parts.py): the sheet Google is asked for is cut into parts and checked as parts, the shared set is read whole or not at all, and while there
is none a build is the one main makes. Every picture is made by the test (tests/game_parts_sheet.py): no Google call, no money. NOT tested here: how often Google really meets the sheet's requirements.
Mutations: tests/negative_controls/game_parts.json."""
import io
import json
import re
from pathlib import Path

import pytest
from PIL import Image

from omni_prod import game_parts as GP
from omni_prod.game_free import assemble, builder as B
from omni_prod.game_studio_art import ArtError
from tests.game_parts_sheet import GREEN, sheet_png

SHEET = sheet_png()
GAME = (Path(assemble.__file__).parent / 'samples' / 'ski.js').read_text(encoding='utf-8')


def near(got, want, by=2):
    return all(abs(a - b) <= by for a, b in zip(got, want, strict=True))


def test_a_good_sheet_gives_the_four_parts_and_the_place_and_corners_of_the_two_holes():
    parts = GP.cut_parts(SHEET)
    assert tuple(parts) == GP.PARTS
    assert near(parts['panel']['window'], (26, 26, 308, 188)) and near([parts['panel']['r']], [22]), parts['panel']['window']
    assert near(parts['bar']['window'], (20, 20, 376, 56)) and near([parts['bar']['r']], [28]), parts['bar']['window']
    assert 'window' not in parts['round'] and 'window' not in parts['wide']
    for name, p in parts.items():
        im = Image.open(io.BytesIO(p['png'])).convert('RGBA')
        assert im.size == (p['w'], p['h']) and len(p['png']) <= GP.MAX_PART_BYTES
        x, y = (p['window'][0] + p['window'][2] // 2, p['window'][1] + p['window'][3] // 2) if name in GP.FRAMES else (p['w'] // 2, p['h'] // 2)
        assert (im.getpixel((x, y))[3] == 0) is (name in GP.FRAMES), name          # the middle of a frame is really empty, a button is solid


def test_a_frame_whose_rim_is_open_has_no_middle_and_the_sheet_is_thrown_away():
    with pytest.raises(ArtError, match='the frame bar has no closed empty middle'):
        GP.cut_parts(sheet_png(closed=False))


def test_a_frame_that_came_filled_is_refused():
    with pytest.raises(ArtError, match='the frame panel has no closed empty middle'):
        GP.cut_parts(sheet_png(change=lambda d, box: d.rectangle(box(90, 650, 420, 860), fill=(20, 20, 60))))


def test_a_small_hole_beside_a_filled_middle_is_not_the_middle():
    def paint(d, box):
        d.rectangle(box(90, 650, 420, 860), fill=(20, 20, 60))
        d.rectangle(box(120, 680, 180, 720), fill=GREEN)
    with pytest.raises(ArtError, match='the frame panel has no closed empty middle'):
        GP.cut_parts(sheet_png(change=paint))


def test_a_dot_of_green_in_the_rim_is_not_taken_for_the_middle():
    parts = GP.cut_parts(sheet_png(change=lambda d, box: d.rectangle(box(250, 645, 258, 653), fill=GREEN)))
    assert near(parts['panel']['window'], (26, 26, 308, 188)), parts['panel']['window']


def test_a_button_with_a_hole_is_refused():
    with pytest.raises(ArtError, match='the button round has a hole'):
        GP.cut_parts(sheet_png(change=lambda d, box: d.rectangle(box(200, 200, 300, 300), fill=GREEN)))


def test_a_part_that_reaches_the_edge_of_its_cell_is_refused_by_name():
    with pytest.raises(ArtError, match='the part wide touches the edge of its cell'):
        GP.cut_parts(sheet_png(change=lambda d, box: d.rectangle(box(512, 240, 580, 260), fill=(150, 90, 20))))


def test_a_loose_speck_neither_moves_the_rim_nor_stays_in_the_hole():
    clean = GP.cut_parts(SHEET)
    white = (255, 255, 255)
    for name, at in (('panel', (250, 900, 253, 903)), ('panel', (250, 750, 253, 753)), ('bar', (536, 766, 540, 770))):
        got = GP.cut_parts(sheet_png(change=lambda d, box: d.rectangle(box(*at), fill=white)))[name]
        assert (got['w'], got['h']) == (clean[name]['w'], clean[name]['h'])
        assert near(got['window'], clean[name]['window'])
        assert near([got['r']], [clean[name]['r']])
        x, y, w, h = got['window']
        assert max(Image.open(io.BytesIO(got['png'])).getchannel('A').crop((x + w // 3, y + h // 3, x + 2 * w // 3, y + 2 * h // 3)).getdata()) == 0


def test_a_second_piece_that_is_no_speck_is_refused():
    with pytest.raises(GP.ArtError, match='the part bar is not one part'):
        GP.cut_parts(sheet_png(change=lambda d, box: d.rectangle(box(700, 880, 760, 920), fill=(255, 255, 255))))


def test_a_part_of_another_shape_is_refused():
    with pytest.raises(ArtError, match='the part wide is .* times as wide as it is tall'):
        GP.cut_parts(sheet_png(change=lambda d, box: d.rectangle(box(600, 60, 940, 460), fill=(150, 90, 20))))


def test_a_sheet_without_the_flat_green_an_empty_cell_and_a_file_that_is_no_picture_are_refused():
    with pytest.raises(ArtError, match='the part round: the picture has no flat green background'):
        GP.cut_parts(sheet_png(change=lambda d, box: d.rectangle(box(0, 0, 511, 60), fill=(90, 90, 200))))
    with pytest.raises(ArtError, match='the part wide: '):
        GP.cut_parts(sheet_png(change=lambda d, box: d.rectangle(box(520, 20, 1000, 500), fill=GREEN)))
    with pytest.raises(ArtError, match='not an image'):
        GP.cut_parts(b'x')


def test_the_prompt_asks_for_the_cells_in_the_order_they_are_cut_and_for_empty_frames():
    text = GP.sheet_prompt()
    assert [text.index(f'Cell {i}: ' + w) for i, w in ((1, 'a round button'), (2, 'a wide button'), (3, 'an empty FRAME for a score'), (4, 'an empty FRAME for a health'))] == sorted(
        text.index(f'Cell {i}: ') for i in range(1, 5))
    assert '#00ff00' in text and 'no frame' not in text and 'character:' not in text and 'inside the rim there is the same flat green' in text


# ---- the shared set ------------------------------------------------------------------------------------------------------------------------------------
@pytest.fixture
def shared(tmp_path, monkeypatch):
    folder = tmp_path / 'ui'
    GP.write_set(folder, GP.cut_parts(SHEET), {'model': 'test'})
    monkeypatch.setattr(GP, 'SHARED', folder)
    return folder


def test_a_written_set_is_read_back_as_it_was_cut(shared):
    assert GP.shared_set() == GP.cut_parts(SHEET)


def test_a_set_whose_picture_is_not_the_one_listed_is_an_error_not_a_set(shared):
    (shared / 'bar.png').write_bytes((shared / 'panel.png').read_bytes())
    with pytest.raises(ValueError, match='bar.png is not the picture parts.json lists'):
        GP.shared_set()


def test_the_set_the_repository_carries_is_whole_or_absent():
    found = GP.shared_set()          # the real folder: today there is none; the day it enters, every file must fit its list and the page must take the frames
    if found is not None:
        assembled(found)


def assembled(parts):
    ui = {n: {'path': f'assets/148ai-ui-{n}.png', **{k: v for k, v in parts[n].items() if k != 'png'}} for n in GP.FRAMES}
    return ui, assemble.build_page(GAME, title='t', lang='he', art={'ui': ui})


def test_the_page_carries_the_frames_and_refuses_any_other_file_or_a_hole_outside_the_frame():
    ui, page = assembled(GP.cut_parts(SHEET))
    assert json.dumps(ui['bar']) in page
    for bad in ({'path': 'https://x.example/a.png'}, {'path': 'assets/148ai-ui-panel.png'}, {'window': [0, 20, 376, 56]}, {'window': [20, 20, 400, 56]}, {'r': 40}, {'w': True}):
        with pytest.raises(ValueError, match='art ui is the two frames'):
            assemble.build_page(GAME, title='t', lang='he', art={'ui': {**ui, 'bar': {**ui['bar'], **bad}}})
    with pytest.raises(ValueError, match='art ui is the two frames'):
        assemble.build_page(GAME, title='t', lang='he', art={'ui': {'bar': ui['bar']}})


def test_the_check_of_the_build_plays_the_game_with_its_frames(shared):
    _, _, files = build()
    given = {}

    def play(page, files=None, **kw):
        given.update(files or {})
        return {'ok': True, 'findings': [], 'measures': {}}
    B.FreeProbeExecutor(play).execute(repository=files, spec=None)
    wanted = set(re.findall(r'assets/148ai-ui-[a-z]+\.png', files['index.html']))
    assert len(wanted) == 2 and wanted <= set(given)


def test_an_art_file_that_names_a_frame_that_is_not_there_is_refused(shared):
    _, _, files = build()
    for broken in ({p: t for p, t in files.items() if p != 'assets/148ai-ui-bar.png'}, {**files, '.omni/art.json': json.dumps({**json.loads(files['.omni/art.json']), 'ui': ['x']})}):
        with pytest.raises(ValueError, match='whose files are not there'):
            B.art_paths(broken)


# ---- a build: with the set, and without it --------------------------------------------------------------------------------------------------------------
def build():
    from tests.test_game_free_sprites import Transport, built
    return built(Transport())


def test_without_a_shared_set_nothing_of_it_reaches_a_build(tmp_path, monkeypatch):
    monkeypatch.setattr(GP, 'SHARED', tmp_path / 'none')
    s, gw, files = build()
    assert not any('148ai-ui-' in p for p in files) and 'ui' not in s.art.report and s.art.ui == {}
    assert 'ui' not in json.loads(files['.omni/art.json']) and '"ui"' not in files['index.html'].split('window.__art')[1].split('</script>')[0]
    assert 'g.hud.bar' not in json.dumps(gw.calls, default=str)          # the writer is not told of a bar that has no frame


def test_a_build_carries_the_two_frames_tells_the_writer_and_a_continued_build_keeps_them(shared):
    s, gw, files = build()
    assert {p for p in files if '148ai-ui-' in p} == {'assets/148ai-ui-bar.png', 'assets/148ai-ui-panel.png'}
    assert 'g.hud.bar(key' in json.dumps(gw.calls[0], default=str)
    art = json.loads(files['.omni/art.json'])
    assert art['ui'] == {'set': 'shared', 'parts': s.art.ui} and B.art_paths(files)['ui'] == s.art.ui
    assert not [r for r in art['roles'] if 'ui' in r['role']]          # nobody pays for it again: it is no role of the plan
    again = B.FreeState(build_id='b2', art_plan=s.art_plan)
    again.request = s.request
    B.restore_state(again, files)
    assert again.art.ui == s.art.ui and again.art.files['assets/148ai-ui-bar.png'] == s.art.files['assets/148ai-ui-bar.png']
    assert B._files(again)['index.html'] == files['index.html']


def test_a_set_that_cannot_be_read_is_said_and_the_game_is_built_without_it(shared, caplog):
    (shared / 'bar.png').write_bytes(b'x')
    s, _, files = build()
    assert not any('148ai-ui-' in p for p in files) and s.art.report['ui']['set'] == 'none' and 'bar.png' in s.art.report['ui']['reason']
    assert re.search('GAME_PARTS_UNREADABLE', caplog.text)


def test_a_list_of_parts_of_another_shape_never_stops_a_build(shared):
    doc = json.loads((shared / 'parts.json').read_text())
    wide = json.loads(json.dumps(doc))
    wide['parts']['bar']['r'] = 400
    for bad in ([], {**doc, 'parts': list(GP.PARTS)}, wide):
        (shared / 'parts.json').write_text(json.dumps(bad))
        s, _, files = build()
        assert s.art.ui == {} and not any('148ai-ui-' in p for p in files) and s.art.report['ui']['set'] == 'none'


# ---- the button: scripts/google_image_smoke.py game_parts, .github/workflows/google-game-parts.yml ----------------------------------------------------------
def pressed(tmp_path, body, **env):
    from tests.test_google_image_smoke import KEY, ok_body, run_main, transport
    calls = []
    rc, lines = run_main({'GEMINI_API_KEY': KEY, 'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': '0.0336', 'OMNI_GOOGLE_IMAGE_TRANSPARENT_MAXIMUM_USD': '0.0336', 'OMNI_GOOGLE_IMAGE_PRICE_SOURCE': 'https://ai.google.dev/gemini-api/docs/pricing',
                          'GOOGLE_IMAGE_SMOKE_CALLS': 'game_parts', 'GOOGLE_IMAGE_SMOKE_PARTS_DIR': str(tmp_path / 'out'), **env}, transport(calls, ok_body(body)))
    assert KEY not in '\n'.join(lines)
    return rc, '\n'.join(lines), calls, tmp_path / 'out'


def test_the_button_pays_for_one_picture_and_leaves_a_whole_set(tmp_path):
    rc, said, calls, out = pressed(tmp_path, SHEET)
    assert rc == 0 and len(calls) == 1 and 'cost_usd=0.0336' in said, said
    text = json.loads(calls[0].data)['contents'][0]['parts'][0]['text']
    assert GP.sheet_prompt() in text
    assert GP.shared_set(out) == GP.cut_parts(SHEET) and (out / 'sheet.png').read_bytes() == SHEET
    assert json.loads((out / 'parts.json').read_text())['source']['cost_usd'] == '0.0336'


def test_a_refused_sheet_is_kept_to_be_seen_and_is_no_set(tmp_path):
    bad = sheet_png(closed=False)
    rc, said, calls, out = pressed(tmp_path, bad)
    assert rc == 1 and len(calls) == 1 and 'PARTS_REFUSED: the frame bar has no closed empty middle' in said and '0.0336 USD were spent' in said
    assert (out / 'sheet.png').read_bytes() == bad and GP.shared_set(out) is None


def test_a_price_over_the_cap_is_refused_before_any_call(tmp_path):
    rc, said, calls, out = pressed(tmp_path, SHEET, OMNI_GOOGLE_IMAGE_MAXIMUM_USD='0.06')
    assert rc == 1 and calls == [] and 'OVER_CAP' in said and not out.exists()


def test_a_missing_library_is_found_before_any_call(tmp_path, monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, 'numpy', None)
    rc, said, calls, _ = pressed(tmp_path, SHEET)
    assert rc == 1 and calls == [] and 'a library that cuts the sheet is missing' in said


def test_the_workflow_is_one_button_on_main_reads_only_and_installs_the_pinned_libraries_before_it_pays():
    import yaml
    root = Path(__file__).resolve().parents[1]
    text = (root / '.github' / 'workflows' / 'google-game-parts.yml').read_text(encoding='utf-8')
    wf = yaml.safe_load(text)
    job = wf['jobs']['parts']
    assert list(wf.get(True, wf.get('on'))) == ['workflow_dispatch'] and wf['permissions'] == {'contents': 'read'} and job['if'] == "github.ref == 'refs/heads/main'"
    names = [s.get('run', s.get('uses')).strip() for s in job['steps']]
    pins = [line.strip() for line in (root / 'requirements-production.txt').read_text(encoding='utf-8').splitlines() if line.startswith(('Pillow==', 'numpy=='))]
    assert names[2] == 'python -m pip install --quiet ' + ' '.join(pins) and names[3] == 'python scripts/google_image_smoke.py' and len(pins) == 2
    assert text.count('secrets.') == 1 and 'secrets.GEMINI_API_KEY' in job['steps'][3]['env']['GEMINI_API_KEY']
    assert job['steps'][3]['env']['GOOGLE_IMAGE_SMOKE_CALLS'] == 'game_parts' and job['steps'][4]['if'] == 'always()' and job['steps'][4]['with']['path'] == job['steps'][3]['env']['GOOGLE_IMAGE_SMOKE_PARTS_DIR'] + '/'
