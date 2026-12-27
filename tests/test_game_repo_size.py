"""The size of a free game's files together (the owner 2026-12-23): 20,000,000 characters on the owner's own account, 8,000,000 for everyone else and for every other
kind of build. The request to the sandbox is made by the real RemoteSandboxRepositoryExecutor (its own ceilings are not faked), only the network is a double.
No browser, no model call. Mutations: tests/negative_controls/game_repo_size.json."""
from __future__ import annotations

import io
import json
import os
import types
import unittest
from unittest import mock

from omni_prod.autonomous_core import AutonomousProductEngine
from omni_prod.game_free import builder as B
from omni_prod.game_free import edit as GE
from omni_prod.game_free import probe as P
from omni_prod.game_free.flag import OWNER_REPO_CHARS, repo_chars
from omni_prod.game_studio_art import MAX_IMAGE_BYTES, MAX_IMAGES, MAX_SPRITE_BYTES, ArtResult
from omni_prod.remote_sandbox import RemoteSandboxConfig, RemoteSandboxRepositoryExecutor
from omni_prod.repository_patch import PatchValidationError, apply_patch, parse_patch
from omni_prod.sandbox_request_policy import MAX_BODY_BYTES, MAX_REPO_BYTES, validate_snapshot
from tests.test_game_free_edit import CHANGED, MINIMAL, SPEC, Gateway, Q, Rights, S, answer

ENV = 'OMNI_GAME_REPO_CHARS'


def _png(size: int) -> bytes:
    """A real picture of about `size` bytes: noise does not compress."""
    from PIL import Image
    side, out = int((size / 3) ** 0.5), io.BytesIO()
    Image.frombytes('RGB', (side, side), os.urandom(side * side * 3)).save(out, format='PNG', compress_level=1)
    return out.getvalue()


def _full_art(extra: int = 0) -> ArtResult:
    """A game with every picture the art step may make, each just under its own ceiling (hero and five stages at MAX_IMAGE_BYTES, the rest sprites);
    `extra` more sprites take it to a chosen size."""
    big, small = _png(MAX_IMAGE_BYTES - 4_000), _png(MAX_SPRITE_BYTES - 4_000)
    stages = [f'assets/148ai-stage-{i}.png' for i in range(1, 6)]
    sprites = {f'r{i}': f'assets/148ai-sprite-r{i}.png' for i in range(MAX_IMAGES - 6 + extra)}
    files = {p: (big, 'image/png') for p in ['assets/148ai-hero-1.png', *stages]} | {p: (small, 'image/png') for p in sprites.values()}
    return ArtResult(files=files, hero='assets/148ai-hero-1.png', stages=stages, sprites=sprites)


def _chars(repo) -> int:
    return sum(map(len, repo.values()))


class _Runner:
    """The other side of the wire: it keeps the size of each request and answers that the game played."""
    def __init__(self, failures=0):
        self.bodies, self.failures = [], failures

    def __call__(self, req, timeout=None):
        self.bodies.append(len(req.data))
        bad = len(self.bodies) <= self.failures
        line = P.RESULT_PREFIX + json.dumps({'ok': not bad, 'findings': [{'kind': 'page_error', 'where': 'phone', 'message': 'boom'}] if bad else [], 'measures': {}})
        return io.BytesIO(json.dumps({'returncode': 0, 'stdout': line + '\n', 'stderr': ''}).encode())


def _build(owner: bool, art: ArtResult, *answers, failures=0):
    runner = _Runner(failures)
    sandbox = RemoteSandboxRepositoryExecutor(RemoteSandboxConfig('http://runner', 'x' * 32), urlopen=runner)
    eng = B.free_game_engine(Gateway(*(answers or (answer(MINIMAL),))), build_id='bld_1', owner=owner, sandbox=sandbox, verification=lambda attach: attach(types.SimpleNamespace()))
    eng.game_state.art = art
    return eng, runner


class TheCeiling(unittest.TestCase):
    def test_only_the_owner_gets_20_million_and_a_bad_value_raises(self):
        self.assertEqual(OWNER_REPO_CHARS, 20_000_000)
        self.assertEqual((repo_chars(True, {}), repo_chars(False, {})), (20_000_000, 8_000_000))
        self.assertEqual((repo_chars(True, {ENV: 'off'}), repo_chars(False, {ENV: 'owner'})), (8_000_000, 8_000_000))
        for owner in (True, False):
            with self.assertRaisesRegex(ValueError, ENV):
                repo_chars(owner, {ENV: 'all'})

    def test_every_other_build_keeps_8_million(self):
        self.assertEqual(AutonomousProductEngine.max_repo_chars, 8_000_000)
        at = parse_patch({'files': [{'path': 'a.txt', 'content': 'x' * 8_000_000}]})
        self.assertEqual(_chars(apply_patch({}, at)), 8_000_000)
        with self.assertRaisesRegex(PatchValidationError, 'repository size limit exceeded'):
            apply_patch({'b.txt': 'y'}, at)

    def test_the_ceiling_leaves_room_under_the_sandboxs_own(self):
        self.assertLess(OWNER_REPO_CHARS, MAX_REPO_BYTES)
        self.assertLess(OWNER_REPO_CHARS, MAX_BODY_BYTES)


class TheBuild(unittest.TestCase):
    def test_a_game_with_every_picture_is_built_for_the_owner_and_reaches_the_sandbox(self):
        eng, runner = _build(True, _full_art())
        result = eng.build('a game')
        self.assertEqual(result.status, 'ready')
        self.assertGreater(_chars(result.repository), 8_000_000)
        self.assertEqual(len(runner.bodies), 1)
        self.assertGreater(runner.bodies[0], 8_000_000)

    def test_a_full_game_that_failed_its_play_is_repaired(self):
        eng, runner = _build(True, _full_art(), answer(MINIMAL), answer(CHANGED), failures=1)
        result = eng.build('a game')
        self.assertEqual((result.status, result.repair_rounds, len(runner.bodies)), ('ready', 1, 2))
        self.assertEqual(result.repository[B.CODE_FILE], CHANGED)

    def test_the_same_game_is_refused_for_another_account_as_before(self):
        eng, runner = _build(False, _full_art())
        with self.assertRaisesRegex(PatchValidationError, 'repository size limit exceeded'):
            eng.build('a game')
        self.assertEqual(runner.bodies, [])

    def test_a_game_close_to_20_million_passes_the_sandboxs_own_limits(self):
        art = _full_art(extra=44)
        eng, runner = _build(True, art)
        repo = eng.build('a game').repository
        self.assertTrue(19_000_000 < _chars(repo) <= OWNER_REPO_CHARS, _chars(repo))
        validate_snapshot(repo)
        self.assertLess(runner.bodies[0], MAX_BODY_BYTES)

    def test_over_20_million_is_refused_for_the_owner_too(self):
        eng, runner = _build(True, _full_art(extra=54))
        with self.assertRaisesRegex(PatchValidationError, 'repository size limit exceeded'):
            eng.build('a game')
        self.assertEqual(runner.bodies, [])


class TheChange(unittest.TestCase):
    """A version over 8 million must stay changeable, or the owner gets a game that can never be corrected."""
    def propose(self, owner):
        eng, _ = _build(True, _full_art())
        repo = dict(eng.build('a game').repository)
        edit = GE.FreeGameEditEngine(Gateway(answer(CHANGED)), modification_id='mod_1', verification=lambda attach: attach(types.SimpleNamespace()), owner=owner,
                                     probe=lambda page, files=None: {'ok': True, 'findings': [], 'measures': {}},
                                     quality_fn=lambda **k: Q(), security_fn=lambda repo: S(), rights_engine=Rights())
        return repo, edit.propose(spec=SPEC, repository=repo, followup='make it say jump over the bat')

    def test_the_owners_full_game_can_be_changed(self):
        repo, out = self.propose(True)
        self.assertEqual(out.status, 'ready_for_review')
        self.assertEqual(out.candidate_repository[B.CODE_FILE], CHANGED)
        pictures = [p for p in repo if p.startswith('assets/')]
        self.assertEqual(len(pictures), MAX_IMAGES)
        self.assertTrue(all(out.candidate_repository[p] == repo[p] for p in pictures))

    def test_another_accounts_change_keeps_8_million(self):
        with self.assertRaisesRegex(PatchValidationError, 'repository size limit exceeded'):
            self.propose(False)

    def test_the_flag_off_returns_the_owner_to_8_million(self):
        with mock.patch.dict('os.environ', {ENV: 'off'}):
            eng, _ = _build(True, _full_art())
            self.assertEqual(eng.max_repo_chars, 8_000_000)


if __name__ == '__main__':
    unittest.main()
