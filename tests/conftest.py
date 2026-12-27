"""needs_env (the owner, 2026-11-15 22:50): the measured list in tests/needs_env.txt is marked `needs_env`.

A listed MODULE fails at import here (no fastapi/psycopg), so it cannot carry a marker: under -m "not needs_env" it is
not collected at all; without that expression (CI) it is collected as before. A listed TEST gets the marker and is
deselected by the same expression. Nothing else changes: with no -m, every test is collected and run as today.
"""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_LIST = Path(__file__).resolve().parent / 'needs_env.txt'


def _entries() -> tuple[set[str], set[str]]:
    lines = [l.strip() for l in _LIST.read_text(encoding='utf-8').splitlines()
             if l.strip() and not l.lstrip().startswith('#')]
    return {l for l in lines if '::' not in l}, {l for l in lines if '::' in l}


MODULES, NODE_IDS = _entries()


def _excluding(config) -> bool:
    expr = (config.getoption('markexpr', '') or '').replace(' ', '')
    return 'notneeds_env' in expr


def pytest_ignore_collect(collection_path, config):
    if not _excluding(config):
        return None
    try:
        rel = Path(collection_path).resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return None
    return True if rel in MODULES else None


def pytest_collection_modifyitems(config, items):
    import pytest
    for item in items:
        if item.nodeid in NODE_IDS or item.nodeid.split('::')[0] in MODULES:
            item.add_marker(pytest.mark.needs_env)


# E14 step 2: a build's video cuts hold a lock that every process of the machine sees (omni_prod/video_cut_lock.py). Two test runs on
# one machine (local shards, the negative controls four at a time) would hold each other up and break the tests that measure time.
# Every run has a lock of its own; tests/test_video_cut_lock.py gives its real processes one that they share.
@pytest.fixture(scope='session', autouse=True)
def _a_video_cut_lock_of_this_run(tmp_path_factory):
    with pytest.MonkeyPatch.context() as env:
        env.setenv('OMNI_VIDEO_CUT_LOCK_DIR', str(tmp_path_factory.mktemp('video-cut')))
        yield


# The pause a build makes between two of its own cuts (GIVE_WAY_S, 0.05 s) is for ANOTHER process that waits. A test of the plan of a game
# cuts thousands of made-up clips alone: two tests of tests/test_game_video_missing.py took 294 s of CI for it (2026-12-27). The lock itself
# stays real everywhere, and its own test file keeps the pause.
@pytest.fixture(autouse=True)
def _no_pause_for_a_build_that_nobody_waits_for(request, monkeypatch):
    if request.module.__name__.rpartition('.')[2] != 'test_video_cut_lock':
        from omni_prod import video_cut_lock
        monkeypatch.setattr(video_cut_lock, 'GIVE_WAY_S', 0.0)
