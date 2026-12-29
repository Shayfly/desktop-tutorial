"""The way a character faces and the colours of its clips (the owner, 2026-12-28: a guard walked and struck backwards; a hoodie went grey and blue once a second; a punch ended with a bend to
the floor). Every MP4 here is made by ffmpeg from PIL frames and the picture reviewer is a fake gateway: no provider, no money. NOT tested here: what Google's video and the real reviewer
answer. Mutations: tests/negative_controls/game_facing.json."""
import hashlib
import io
import json
from decimal import Decimal
from types import SimpleNamespace

from PIL import Image, ImageDraw

from omni_prod import game_motion as GM
from omni_prod import game_studio_art as GA
from omni_prod.game_free import builder as B
from omni_prod.game_free import facing
from tests.test_game_motion import mp4_of

GREY, BLUE, NAVY, ORANGE = (130, 130, 135), (40, 70, 170), (30, 40, 90), (235, 130, 30)


def figure(jacket=GREY, *, green=True, left=False, leg=0, reach=0, crouch=0, stripe=None, glow=False):
    """A figure seen from the side, facing right: a nose and an arm toward the right. `left` mirrors it; `reach` stretches the arm; `crouch` sinks the body; `glow` adds orange fists."""
    im = Image.new('RGB' if green else 'RGBA', (256, 256), (0, 255, 0) if green else (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    top = 80 + crouch
    d.rectangle((100, top, 150, top + 70), fill=jacket)
    d.rectangle((100 - leg, top + 70, 118 - leg, 210), fill=(45, 45, 60))
    d.rectangle((132 + leg, top + 70, 150 + leg, 210), fill=(45, 45, 60))
    d.ellipse((106, top - 36, 144, top + 2), fill=(225, 180, 140))
    d.rectangle((106, top - 36, 130, top - 24), fill=(40, 25, 20))
    d.rectangle((140, top - 20, 154, top - 12), fill=(225, 180, 140))
    d.rectangle((150, top + 15, 178 + reach, top + 30), fill=jacket)
    d.rectangle((178 + reach, top + 15, 190 + reach, top + 30), fill=(225, 180, 140))
    if stripe:
        d.rectangle((100, top + 30, 150, top + 44), fill=stripe)
    if glow:
        d.ellipse((172 + reach, top + 4, 212 + reach, top + 44), fill=ORANGE)
    return im.transpose(Image.FLIP_LEFT_RIGHT) if left else im


def png(im) -> bytes:
    out = io.BytesIO()
    im.save(out, format='PNG')
    return out.getvalue()


def walk(first=None, **look):
    """24 frames of legs opening and closing, the first again at the end (a loop). `first`: the look of the first and last frame only (Google keeps the picture it was given there)."""
    frames = [figure(**look, leg=abs(i % 8 - 4) * 4) for i in range(24)]
    if first is not None:
        frames[0] = figure(**first, leg=16)
    return mp4_of(frames + [frames[0]])


def cells(motion):
    strip = Image.open(io.BytesIO(motion.strip)).convert('RGBA')
    return [strip.crop((i * motion.fw, 0, (i + 1) * motion.fw, motion.fh)) for i in range(motion.frames)]


def share(cell, colour, near=45) -> float:
    """The share of a cell's solid pixels within `near` of `colour`."""
    solid = [p[:3] for p in cell.getdata() if p[3] > 200]
    return sum(1 for p in solid if sum((a - b) ** 2 for a, b in zip(p, colour)) < near ** 2) / max(1, len(solid))


def arm_side(cell) -> int:
    """+1 when the arm reaches to the right of the legs, -1 to the left."""
    a = cell.getchannel('A').point(lambda v: 255 if v > 128 else 0)
    w, h = cell.size
    whole, legs = a.getbbox(), a.crop((0, int(h * 0.8), w, h)).getbbox()
    return 1 if whole[2] - legs[2] > legs[0] - whole[0] else -1


# ---- facing ---------------------------------------------------------------------------------------------------------------------------------------------

def test_every_character_is_asked_facing_right_and_a_clip_is_asked_to_keep_its_way():
    for kind in ('hero', 'enemy', 'boss', 'npc'):
        assert 'faces right' in GA.sprite_prompt('a fight', kind, 'a guard'), kind
    for kind in ('obstacle', 'prop'):
        assert 'faces right' not in GA.sprite_prompt('a fight', kind, 'a crate'), kind
    asked = GM.motion_prompt('a guard', 'enemy', 'walk', 'fight', 'a fight', cartoon_only=False, keep='', what='walks')
    assert 'faces the same way as in the first frame' in asked and 'no glow' in asked


class Journal:
    durable = True

    def __init__(self):
        self.keys = []

    def begin_capped(self, key, *, provider, prefix, cap):
        new = key not in self.keys
        if new:
            self.keys.append(key)
        return SimpleNamespace(preexisting=not new)


class Reviewer:
    """The gateway: answers with the ways given, in the order of the cells; records what it was sent."""

    def __init__(self, *ways, fail=False):
        self.ways, self.fail, self.sent = ways, fail, []

    def complete_json(self, **kwargs):
        self.sent.append(kwargs)
        if self.fail:
            raise RuntimeError('the model is away')
        return {'facing': [{'n': i + 1, 'way': way} for i, way in enumerate(self.ways)]}


def art_with(**pictures):
    art = GA.ArtResult()
    art.report = {'roles': [], 'images': []}
    for role, (kind, data) in pictures.items():
        path = f'art/{role}.png'
        art.files[path], art.sprites[role] = (data, 'image/png'), path
        art.report['roles'].append({'role': role, 'kind': kind})
        art.report['images'].append({'role': role, 'path': path, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()})
    return art


def checked(art, gateway):
    facing.check(art, lambda n: facing.FacingReviewer(gateway, cells=n, journal=Journal(), build_id='bld_f'))
    return art.report['facing']


def test_one_call_looks_at_all_the_characters_and_a_picture_that_faces_left_is_mirrored_for_nothing():
    right, left = png(figure(green=False)), png(figure(green=False, left=True))
    art = art_with(hero=('hero', right), guard=('enemy', left), statue=('npc', left), crate=('prop', left))
    gateway = Reviewer('right', 'left', 'front')
    report = checked(art, gateway)
    assert len(gateway.sent) == 1 and len(gateway.sent[0]['images']) == 1          # ONE picture of all of them
    assert report['status'] == 'checked' and [report['roles'][r]['mirrored'] for r in ('hero', 'guard', 'statue')] == [False, True, False] and 'crate' not in report['roles']
    turned = Image.open(io.BytesIO(art.files['art/guard.png'][0])).convert('RGBA')
    same = turned.tobytes() == Image.open(io.BytesIO(right)).convert('RGBA').tobytes()          # a flag, not the pixels: with CI set, pytest writes the whole diff of 130,000 of them and does not end
    assert same, 'the picture that faced left is not the mirrored one'
    assert art.files['art/hero.png'][0] == right and art.files['art/statue.png'][0] == left and art.files['art/crate.png'][0] == left
    assert art.report['images'][1]['sha256'] == hashlib.sha256(art.files['art/guard.png'][0]).hexdigest() and art.unmirrored == {'guard': left}
    checked(art, gateway)          # a repair round looks again at nothing
    assert len(gateway.sent) == 1


def test_without_the_reviewer_or_when_it_fails_the_build_goes_on_and_the_report_says_not_checked():
    left = png(figure(green=False, left=True))
    art = art_with(guard=('enemy', left))
    facing.check(art, why_not='the picture reviewer is not on for this build')
    assert art.report['facing']['status'] == 'not_checked' and art.files['art/guard.png'][0] == left
    for gateway in (Reviewer(fail=True), Reviewer('sideways'), Reviewer('left', 'left')):
        art = art_with(guard=('enemy', left))
        report = checked(art, gateway)
        assert report['status'] == 'not_checked' and report['reason'] and art.files['art/guard.png'][0] == left, report


def test_the_builder_looks_before_the_first_clip_is_asked(monkeypatch):
    left = png(figure(green=False, left=True))
    state = B.FreeState(build_id='bld_f', art_plan=GA.ArtPlan.__new__(GA.ArtPlan), owner=True)
    object.__setattr__(state.art_plan, 'video', None)
    state.art = art_with(guard=('enemy', left))
    state.reviewing = SimpleNamespace(review_gateway=Reviewer('left'), review_journal=Journal())
    monkeypatch.setenv('OMNI_GAME_PLAYTEST', 'owner')
    monkeypatch.setenv('OMNI_GAME_PLAYTEST_REVIEW', 'owner')
    B._ensure_videos(state)
    assert state.art.report['facing']['roles']['guard']['mirrored'] is True and state.art.files['art/guard.png'][0] != left
    state.art = art_with(guard=('enemy', left))
    B._ensure_videos(state, collect_only=True)          # collecting paid videos makes no new call
    assert 'facing' not in state.art.report
    monkeypatch.setenv('OMNI_GAME_PLAYTEST_REVIEW', 'off')
    B._ensure_videos(state)
    assert state.art.report['facing']['status'] == 'not_checked' and state.art.files['art/guard.png'][0] == left


def test_a_clip_that_comes_back_reversed_is_mirrored_and_one_that_does_not_is_left():
    base = png(figure(green=False))
    turned = GM.make_motion(walk(left=True), role='guard', motion='walk', base=base)
    assert turned.report['mirrored'] is True and all(arm_side(c) == 1 for c in cells(turned))
    kept = GM.make_motion(walk(), role='guard', motion='walk', base=base)
    assert kept.report['mirrored'] is False and all(arm_side(c) == 1 for c in cells(kept))


# ---- colours --------------------------------------------------------------------------------------------------------------------------------------------

def test_a_clip_that_starts_as_the_drawing_and_goes_on_repainted_matches_the_drawing_in_every_frame():
    base = png(figure(GREY, green=False))
    mp4 = walk(first={'jacket': GREY}, jacket=BLUE)
    as_it_was = GM.make_motion(mp4, role='hero', motion='walk')
    assert share(cells(as_it_was)[0], GREY) > 0.3 and share(cells(as_it_was)[1], GREY) < 0.1          # the flip the owner saw
    m = GM.make_motion(mp4, role='hero', motion='walk', base=base, clip=True)
    assert m.report['colour']['corrected'] is True and m.report['colour']['end_frames_left_out'][0] >= 1, m.report['colour']
    assert all(share(c, GREY) > 0.3 and share(c, BLUE) < 0.02 for c in cells(m)), [round(share(c, GREY), 2) for c in cells(m)]
    clip = GM.decode_frames(m.clip)          # the MP4 that the game plays carries the same correction
    assert all(share(GM._keyed(f, 'clip'), GREY) > 0.25 and share(GM._keyed(f, 'clip'), BLUE) < 0.05 for f in clip[::4])


def test_two_motions_that_drifted_differently_both_match_the_one_drawing():
    base = png(figure(GREY, green=False))
    for jacket in (BLUE, NAVY):
        m = GM.make_motion(walk(jacket=jacket), role='hero', motion='walk', base=base)
        assert m.report['colour']['corrected'] is True and all(share(c, GREY) > 0.3 for c in cells(m)), (jacket, m.report['colour'])


def test_a_costume_that_is_orange_is_left_as_it_is():
    base = png(figure(NAVY, green=False, stripe=ORANGE))
    mp4 = walk(jacket=NAVY, stripe=ORANGE)
    m = GM.make_motion(mp4, role='hero', motion='walk', base=base)
    assert m.report['colour']['corrected'] is False and 'reason' not in m.report['colour'] and m.report['colour']['end_frames_left_out'] == [0, 0]
    assert m.strip == GM.make_motion(mp4, role='hero', motion='walk').strip


def test_an_added_glow_is_not_painted_over_nothing_is_bought_and_the_report_says_so():
    base = png(figure(GREY, green=False))
    frames = [figure(GREY, leg=abs(i % 8 - 4) * 4, glow=True) for i in range(24)]
    frames[0] = figure(GREY, leg=16)
    m = GM.make_motion(mp4_of(frames + [frames[0]]), role='hero', motion='walk', base=base)
    assert m.report['colour']['corrected'] is False and 'nothing is bought again' in m.report['colour']['reason'], m.report['colour']
    assert all(share(c, ORANGE) > 0.05 for c in cells(m))          # consistent within itself: the frame without it is not in the loop


# ---- the end of a strike --------------------------------------------------------------------------------------------------------------------------------

def test_a_strike_ends_just_after_it_is_back_in_its_stance_and_a_bend_after_it_is_not_played():
    punch = [figure(reach=r) for r in (0, 0, 15, 30, 45, 45, 30, 15, 0, 0, 0, 0)]
    bend = [figure(crouch=c) for c in (0, 10, 20, 30, 40, 40, 40, 40, 40, 40, 40, 40)]          # and it never comes back up
    m = GM.make_motion(mp4_of(punch + bend), role='hero', motion='strike-a', loop=False)
    bbox = [c.getchannel('A').point(lambda v: 255 if v > 128 else 0).getbbox() for c in cells(m)]
    assert m.report['clip_seconds_played'] <= 1.1, m.report['clip_seconds_played']          # of 2 s
    assert max(b[1] for b in bbox) - min(b[1] for b in bbox) <= 3          # the head never goes down


def walking(monkeypatch, keep):
    """A walk whose first and last `keep` frames keep the drawing's colour and whose middle is repainted; its legs open and close once, so it has no short cycle."""
    def frame(col, spread, green=True):
        im = Image.new('RGB' if green else 'RGBA', (480, 270), (0, 255, 0) if green else (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rectangle((215, 60, 265, 170), fill=col)
        for s in (-1, 1):
            d.polygon([(240 + s * 4, 170), (240 + s * 24, 170), (240 + s * (24 + spread), 230), (240 + s * (4 + spread), 230)], fill=col)
        return png(im)
    blue, red = (30, 60, 200), (200, 40, 40)
    frames = [frame(blue if i < keep or i >= 20 - keep else red, 100 * (i / 14 if i <= 14 else (19 - i) / 5)) for i in range(20)]
    monkeypatch.setattr(GM, 'decode_frames', lambda mp4: list(frames))
    monkeypatch.setattr(GM, 'probe_seconds', lambda mp4: 3.0)
    return frame(blue, 0, green=False)


def test_leaving_end_frames_out_does_not_make_a_closing_loop_jump(monkeypatch):
    base = walking(monkeypatch, 2)
    got = GM.make_motion(b'x', role='hero', motion='walk', loop=True, in_place=True, base=base)
    assert got.report['colour']['end_frames_left_out'] == [2, 2]


def test_a_clip_that_fails_only_when_trimmed_is_judged_whole(monkeypatch):
    base = walking(monkeypatch, 2)
    monkeypatch.setattr(GM, '_colour_outliers', lambda decoded, drawing: (9, 9))
    assert GM.make_motion(b'x', role='hero', motion='walk', loop=True, in_place=True, base=base).frames >= GM.MOTION_MIN_FRAMES
