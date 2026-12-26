"""The daily replay of a free game that was built with an earlier kit (postdeploy verify-replay, red 2026-12-21..25).

A stored page holds the kit it was built with, and the kit changes between releases. The build records the digest of that kit in
.omni/design.json; the replay plays the STORED page and holds it to game.js and to the recorded kit. A build's own check is unchanged:
there the page must hold today's kit."""
import json
import unittest
from unittest import mock

from omni_prod import gate_replay
from omni_prod.game_free import assemble as A
from omni_prod.game_free import builder as B
from omni_prod.game_free import edit as E
from tests.test_game_free import MINIMAL

EARLIER = '\n// the kit of yesterday'
NO_RECORD = 'no recorded kit digest'


def built(kit_suffix: str = EARLIER) -> dict:
    """The files of a made-up game, as a build wrote them with a kit that is today's plus `kit_suffix`."""
    with mock.patch.object(A, 'STUDIO', A.STUDIO + kit_suffix):
        state = B.FreeState(build_id='b')
        state.request = 'x'
        return {f.path: f.content for f in B._patch(state, ('t', 'en', 'n', MINIMAL))}


def notes_of(repo: dict) -> dict:
    return json.loads(repo[B.NOTES_FILE])


def play(repo: dict, *, replay: bool = True):
    played = []

    def probe(page, files=None):
        played.append(page)
        return {'ok': True, 'findings': [], 'measures': {}}
    stage = B.FreeProbeExecutor(probe)
    stage.recorded_kit = replay
    report = stage.execute(repository=repo, spec=None)
    return report, played, ' | '.join(f.message for f in report.failures)


class TheReplayOfAnEarlierKit(unittest.TestCase):
    def refused(self, repo: dict, words: str):
        report, played, said = play(repo)
        self.assertFalse(report.passed)
        self.assertIn(words, said)
        self.assertEqual(played, [], 'a refused page is not played')

    def test_an_older_kit_with_its_recorded_digest_is_played_as_stored(self):
        repo = built()
        repo['index.html'] = repo['index.html'].replace('</body>', '<!-- what the platform added -->\n</body>')
        report, played, said = play(repo)
        self.assertTrue(report.passed, said)
        self.assertEqual(played, [repo['index.html']])

    def test_the_build_itself_still_refuses_an_older_kit(self):
        report, played, said = play(built(), replay=False)
        self.assertFalse(report.passed)
        self.assertIn('edited by hand', said)
        self.assertEqual(played, [])

    def test_a_kit_block_edited_by_hand_is_refused(self):
        repo = built()
        repo['index.html'] = repo['index.html'].replace('window.Studio = {', 'window.Studio = { hacked: 1, ', 1)
        self.refused(repo, 'the kit in index.html is not the kit the build recorded')

    def test_a_script_slipped_into_the_kit_block_is_refused(self):
        repo = built()
        repo['index.html'] = repo['index.html'].replace('window.Studio = {', '</script><script>window.Studio = {', 1)
        self.refused(repo, 'the kit in index.html is not the kit the build recorded')

    def test_the_digest_is_never_taken_from_the_page(self):
        repo = built()
        notes = notes_of(repo)
        self.assertEqual(notes[A.KIT_RECORD], {'studio': A._digest(A.STUDIO + EARLIER)})
        notes[A.KIT_RECORD] = A.kit_record(roster=False)          # today's digest against yesterday's page
        repo[B.NOTES_FILE] = json.dumps(notes)
        self.refused(repo, 'the kit in index.html is not the kit the build recorded')

    def test_a_missing_digest_is_refused_in_its_own_words(self):
        for kit in (EARLIER, ''):
            repo = built(kit)
            notes = notes_of(repo)
            del notes[A.KIT_RECORD]
            repo[B.NOTES_FILE] = json.dumps(notes)
            self.refused(repo, NO_RECORD)

    def test_a_changed_game_block_is_refused(self):
        repo = built()
        changed = repo['index.html'].replace('\n</script>\n</body>', '\nwindow.extra = 1;\n</script>\n</body>')
        self.assertNotEqual(changed, repo['index.html'])
        self.refused(dict(repo, **{'index.html': changed}), 'the game script of index.html is not game.js')

    def test_a_changed_game_js_is_refused(self):
        repo = built()
        repo['game.js'] += '\nvar later = 1;'
        self.refused(repo, 'the game script of index.html is not game.js')

    def test_a_choosing_screen_is_held_to_its_recorded_digest(self):
        kit = 'window.Studio = 1;'
        page = f'<div></div>\n<script>choose()</script>\n<script>{kit}</script>\n<script>\ncode\n</script>\n</body>\n'
        record = {'studio': A._digest(kit), 'roster': A._digest('choose()')}
        self.assertIsNone(A.stored_page_problem(page, 'code', record, roster=True))
        self.assertIn('choosing screen', A.stored_page_problem(page.replace('choose()', 'other()'), 'code', record, roster=True))
        self.assertIn(NO_RECORD, A.stored_page_problem(page, 'code', {'studio': record['studio']}, roster=True))


class WhoRecordsTheKit(unittest.TestCase):
    def test_a_reassembled_page_records_the_kit_it_now_holds(self):
        stage = B.FreeRepairer.__new__(B.FreeRepairer)
        stage.state = B.FreeState(build_id='b')
        again = stage.reassemble(built())
        self.assertEqual(notes_of(again)[A.KIT_RECORD], A.kit_record(roster=False))
        self.assertTrue(play(again)[0].passed)

    def test_the_record_goes_where_the_builder_writes_it(self):
        repo = built()
        notes = notes_of(repo)
        del notes[A.KIT_RECORD]
        notes['generated_art'] = {'roles': []}          # a game with pictures, built before the record existed
        repo[B.NOTES_FILE] = json.dumps(notes)
        stage = B.FreeRepairer.__new__(B.FreeRepairer)
        stage.state = B.FreeState(build_id='b')
        self.assertEqual(list(notes_of(stage.reassemble(repo)))[-2:], [A.KIT_RECORD, 'generated_art'])

    def test_a_change_after_the_build_records_the_kit_it_assembled_with(self):
        base = built()
        state = B.FreeState(build_id='b')
        state.title, state.lang, state.notes, state.code = 't', 'en', 'n2', MINIMAL + '\nvar more = 1;'
        repo = {**base, **E._files(state, base)}
        self.assertEqual(notes_of(repo)[A.KIT_RECORD], A.kit_record(roster=False))
        self.assertTrue(play(repo)[0].passed)

    def test_the_replay_asks_for_the_recorded_kit_and_a_build_does_not(self):
        repo = built()
        with mock.patch('omni_prod.pricing.owner_account', return_value=False):
            attach = gate_replay.game_stage_for(repo, user_id='usr_x', request='x')
        self.assertIs(attach.__self__.recorded_kit, True)
        self.assertIs(B.FreeProbeExecutor().recorded_kit, False)


if __name__ == '__main__':
    unittest.main()
