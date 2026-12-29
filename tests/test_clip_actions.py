"""omni_prod/clip_actions.py: one clip with several actions, cut into named motions. Every clip here is drawn with PIL and encoded by ffmpeg
(tests/clip_actions_synth.py): no provider, no money. NOT tested: what a video model really draws; every threshold is an estimate until a real clip.
Mutations: tests/negative_controls/venice_clip_actions.json."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))

import clip_actions_synth as S  # noqa: E402

from omni_prod import clip_actions as CA  # noqa: E402
from omni_prod import game_motion as GM  # noqa: E402

ALL = ['punch', 'kick', 'special', 'hit', 'walk', 'run']


def split(rows, asked, **camera):
    mp4 = S.mp4_of(S.draw(rows, **camera))
    return CA.split(GM.decode_frames(mp4, max_frames=600), GM.probe_seconds(mp4), asked)


def test_every_action_of_the_long_clip_is_found_and_named_by_order_and_the_walk_is_split_from_the_run():
    r = split(S.PLAN_A(), ALL)
    assert r.agrees and [s.name for s in r.segments] == ALL and all(s.certain for s in r.segments)
    assert all(s.clean_start and s.clean_end for s in r.segments[:4]), 'each of the first four starts and ends in the stance'
    walk, run = r.segments[4:]
    assert walk.clean_start and not walk.clean_end and not run.clean_start and run.first == walk.last + 1
    assert walk.gait['run_cycle_s'] < walk.gait['walk_cycle_s'] and walk.gait['lean_gain'] > CA.LEAN_CHANGE
    assert abs(run.first - (len(S.PLAN_A()) - len(S.run(3.4)))) <= 6, 'split within half a second of where the run begins'
    assert r.drift < 0.02 and all(s.facing == 'as at the start' for s in r.segments)


def test_a_skipped_action_names_no_segment_at_all():
    rows = S.poses(S.stance(.6), S.punch(), S.stance(.6), S.special(), S.stance(.6), S.hit(), S.stance(.6), S.walk(2.4), S.run(3))
    r = split(rows, ALL)
    assert not r.agrees and len(r.segments) == 4 and '6 were asked' in r.why
    assert [s.name for s in r.segments] == [None] * 4 and not any(s.certain for s in r.segments)


def test_two_actions_without_a_pause_between_them_name_nothing():
    rows = S.poses(S.stance(.6), S.punch(), S.kick(), S.stance(.6), S.special(), S.stance(.6), S.hit(), S.stance(.6), S.walk(2.4), S.run(3))
    r = split(rows, ALL)
    assert not r.agrees and [s.name for s in r.segments] == [None] * len(r.segments)


def test_a_punch_and_a_kick_in_the_wrong_order_are_named_by_order_only_which_this_code_cannot_see():
    """The limit, stated: the count agrees, so the names go by order although the kick came first. The page says so; the optional look is what can catch it."""
    r = split(S.poses(S.stance(.5), S.kick(), S.stance(.7), S.punch(), S.stance(.7)), ['punch', 'kick'])
    assert r.agrees and [s.name for s in r.segments] == ['punch', 'kick']


def test_a_run_before_the_walk_is_marked_not_certain():
    r = split(S.poses(S.stance(.5), S.run(2.5), S.walk(2.4)), ['walk', 'run'])
    assert r.agrees and not any(s.certain for s in r.segments) and 'swapped' in r.segments[0].why


def test_a_fall_in_the_place_of_the_hit_is_marked_not_certain():
    r = split(S.poses(S.stance(.5), S.fall()), ['hit'])
    assert r.agrees and not r.segments[0].certain and 'ends lying down' in r.segments[0].why


def test_a_walk_that_never_becomes_a_run_names_nothing():
    r = split(S.poses(S.stance(.5), S.walk(4.5)), ['walk', 'run'])
    assert not r.agrees and len(r.segments) == 1 and r.segments[0].name is None


def test_a_walk_and_a_run_with_a_pause_between_them_are_two_segments():
    r = split(S.poses(S.stance(.5), S.walk(2), S.stance(.6), S.run(2)), ['walk', 'run'])
    assert r.agrees and all(s.certain for s in r.segments)


def test_a_camera_that_pans_still_finds_every_action_and_says_how_far_it_moved():
    r = split(S.PLAN_A(), ALL, pan=0.4)
    assert r.agrees and [s.name for s in r.segments] == ALL and r.drift > 0.15


def test_a_camera_that_zooms_names_nothing_rather_than_guessing():
    r = split(S.PLAN_A(), ALL, zoom=0.45)
    assert not r.agrees and all(s.name is None for s in r.segments)
