"""The plan screen's "I did not ask for this" button, on the REAL code (owner approval 2026-12-21: "תבדוק שזה באמת מאשר שהוא
מבטל את הבעיה"). Offline: no database, no provider, no paid call (tests/capability_dismissal_harness.py says what is real).

The problem it answers: the planner reads the request with keywords and added "player matchmaking" to a hotel-lobby adventure
game. No price for it -> "המחיר: עוד אין מחיר" -> the build cannot start, and "תבנה בלי" never released it because every re-plan
read the same words again. Here: the brief STILL triggers it (a hotel lobby is a place), the plan is blocked, the customer taps,
the plan has no matchmaking, no multiplayer and a price -- and stays so on the same words, on an edited brief, on a request
rewritten in new words, and after a reload (a new read of the stored brief)."""
import json
import unittest
from unittest.mock import patch

from omni_prod import investor_app
from tests.capability_dismissal_harness import Harness, HE_BRIEF, EN_BRIEF, blocker_codes, capability_keys

from omni_prod import capability_dismissal as CD
from omni_prod import discovery as d

GAME_KEYS = {'game.matchmaking', 'game.multiplayer'}


class DismissalOnTheRealPlan(unittest.TestCase):
    def setUp(self):
        self.h = Harness().__enter__()
        self.addCleanup(self.h.__exit__, None, None, None)

    def _blocked(self, text):
        self.h.start(text)
        before = self.h.plan()
        # the false capability is there, unpriced, and it is why the build cannot start
        self.assertTrue(GAME_KEYS <= set(capability_keys(before)), capability_keys(before))
        self.assertFalse(before['can_build'])
        self.assertIn('cost_quote_unknown', blocker_codes(before))
        self.assertEqual(before['build_authorization'], 'UNKNOWN')
        self.assertTrue(next(c for c in before['capabilities'] if c['key'] == 'game.matchmaking')['can_dismiss'])
        return before

    def _assert_fixed(self, plan, revision=None):
        self.assertFalse(GAME_KEYS & set(capability_keys(plan)), capability_keys(plan))
        self.assertNotIn('cost_quote_unknown', blocker_codes(plan))
        self.assertTrue(plan['can_build'], plan['blockers'])
        self.assertEqual(plan['build_authorization'], 'PRICED')
        self.assertEqual([x['key'] for x in plan['dismissed_capabilities']], ['game.matchmaking'])
        if revision is not None:
            self.assertEqual(plan['brief_revision'], revision)

    def test_hebrew_hotel_lobby_is_blocked_then_one_tap_fixes_it(self):
        before = self._blocked(HE_BRIEF)
        rev = self.h.revision()
        after = self.h.dismiss('game.matchmaking')
        self._assert_fixed(after, rev + 1)
        self.assertEqual(self.h.revision(), rev + 1)
        # the screen says what happened (the name in the customer's words, not the key) so it can say it plainly
        self.assertEqual(after['dismissal']['action'], 'dismiss')
        self.assertEqual(after['dismissal']['key'], 'game.matchmaking')
        self.assertNotIn('.', after['dismissal']['name'])
        self.assertFalse([c for c in before['capabilities'] if 'DAG' in c['purpose']], 'the planner\'s English sentence is on the plan')
        self.assertFalse([g for g in before['unavailable_requirements'] if 'DAG' in g['purpose'] or '.' in g['purpose']],
                         'what has no price yet is said in the planner\'s English')
        # the evidence the owner asked for, printed (the PR body quotes it)
        print(json.dumps({'before': {'can_build': before['can_build'], 'build_authorization': before['build_authorization'],
                                     'capabilities': capability_keys(before), 'blockers': blocker_codes(before)},
                          'after': {'can_build': after['can_build'], 'build_authorization': after['build_authorization'],
                                    'capabilities': capability_keys(after), 'blockers': blocker_codes(after),
                                    'dismissed': after['dismissed_capabilities']}}, ensure_ascii=False))

    def test_the_names_given_to_the_generator_never_say_lobby(self):
        # the removed item's name goes into the brief the generator reads: "lobby" there would tell it to drop the hotel's lobby
        from omni_prod.build_readiness import display_name
        self._blocked(HE_BRIEF)
        self.h.dismiss('game.matchmaking')
        brief_text = d.build_prompt(self.h.repo.latest('prj_1').brief)[0]
        for lang in ('he', 'en', 'ar'):
            self.assertNotIn('lobby', display_name('game.matchmaking', lang).lower())
            self.assertNotIn('לובי', display_name('game.matchmaking', lang))
        removed_line = [l for l in brief_text.splitlines() if 'Removed by the customer' in l]
        self.assertTrue(removed_line, brief_text[-400:])
        self.assertNotIn('lobby', removed_line[0].lower())
        self.assertNotIn('לובי', removed_line[0])

    def test_latin_lobby_place_is_blocked_then_one_tap_fixes_it(self):
        self._blocked(EN_BRIEF)
        self._assert_fixed(self.h.dismiss('game.matchmaking'))

    def test_it_stays_removed_on_the_same_words_an_edited_brief_and_a_reload(self):
        self._blocked(HE_BRIEF)
        self.h.dismiss('game.matchmaking')
        rev = self.h.revision()
        # 1. the same words again (a re-plan)
        self._assert_fixed(self.h.plan(), rev)
        # 2. an edited brief: the customer changes an answer (a new revision)
        view = investor_app.v28_discovery_answer('prj_1', investor_app.V28DiscoveryAnswers(
            revision=rev, answers={'game_levels': 'ארבעה שלבים, והקושי עולה לאט.'}), self.h.req)
        self.assertEqual(view['brief']['revision'], rev + 1)
        self._assert_fixed(self.h.plan(), rev + 1)
        # 3. "עדכן את הבקשה" restarts the request from new words, still about the hotel lobby: what was removed stays removed
        rewritten = HE_BRIEF + ' המשחק מתרחש בלילה.'
        investor_app.v28_discovery_start('prj_1', investor_app.V28DiscoveryStart(prompt=rewritten, mode='recommend'), self.h.req)
        investor_app.v28_discovery_answer('prj_1', investor_app.V28DiscoveryAnswers(
            revision=self.h.revision(), answers={'game_play': 'מחפשים מפתחות.', 'game_levels': 'שלושה שלבים.',
                                                 'game_controls': 'מקלדת.'}), self.h.req)
        self.assertIn(rewritten, self.h.repo.latest('prj_1').brief.prompt)
        self._assert_fixed(self.h.plan())
        # 4. a reload: the screen reads the stored brief again; nothing is in memory but the rows
        stored = d.Brief.from_dict(json.loads(json.dumps(self.h.repo.latest('prj_1').brief.to_dict())))
        self.assertEqual(CD.dismissed_keys(stored), ['game.matchmaking'])

    def test_a_mistaken_tap_is_never_a_trap_it_can_be_brought_back(self):
        self._blocked(HE_BRIEF)
        self.h.dismiss('game.matchmaking')
        back = self.h.dismiss('game.matchmaking', 'restore')
        self.assertTrue(GAME_KEYS <= set(capability_keys(back)))
        self.assertEqual(back['dismissed_capabilities'], [])
        self.assertIn('cost_quote_unknown', blocker_codes(back))
        with self.assertRaises(investor_app.HTTPException) as nope:       # bringing back what was never removed is said out loud
            self.h.dismiss('game.matchmaking', 'restore')
        self.assertEqual(nope.exception.detail['error'], 'not_dismissed')

    def test_what_the_build_uses_is_exactly_the_plan_that_was_shown(self):
        self._blocked(HE_BRIEF)
        shown = self.h.dismiss('game.matchmaking')
        stored = self.h.contract_keys()                         # the contract the plan route saved: what POST .../builds builds from
        self.assertEqual(sorted(stored), sorted(capability_keys(shown)))
        self.assertFalse(GAME_KEYS & set(stored))
        # and what the build prompt of the latest brief compiles to is the same plan
        prompt, _ = d.build_prompt(self.h.repo.latest('prj_1').brief)
        again = investor_app.ProductArchitect().compile(prompt, project_id='prj_1', contract_version=99)
        self.assertEqual(sorted(r.key for r in again.capability_plan.requirements), sorted(stored))
        self.assertEqual(again.capability_plan_fingerprint, self.h.contracts.latest('prj_1').capability_plan_fingerprint)

    def test_a_protected_capability_is_refused_out_loud_and_nothing_is_written(self):
        self._blocked(HE_BRIEF)
        rev = self.h.revision()
        for key, code, status in (('integration.payment', 'capability_not_dismissible', 409),
                                  ('software.build', 'capability_not_dismissible', 409),
                                  ('not.a.capability', 'unknown_capability', 422)):
            with self.assertRaises(investor_app.HTTPException) as ctx:
                self.h.dismiss(key)
            self.assertEqual((ctx.exception.status_code, ctx.exception.detail['error']), (status, code), key)
        self.assertEqual(self.h.revision(), rev)

    def test_a_capability_that_is_not_in_the_plan_is_refused_not_ignored(self):
        self.h.start(HE_BRIEF)
        # the lobby false positive is there; ask for a dismissible capability the planner did not add
        with self.assertRaises(investor_app.HTTPException) as ctx:
            self.h.dismiss('media.video.generate')
        self.assertEqual(ctx.exception.detail['error'], 'capability_not_in_plan')

    def test_the_project_must_be_the_callers(self):
        self._blocked(HE_BRIEF)
        rev = self.h.revision()
        self.h.v28.resolve_project_key.side_effect = PermissionError('not your project')
        with self.assertRaises(investor_app.HTTPException) as ctx:
            self.h.dismiss('game.matchmaking')
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(self.h.revision(), rev, 'a foreign project is never written')

    def test_a_stale_tab_gets_409_and_removing_twice_writes_one_revision(self):
        self._blocked(HE_BRIEF)
        rev = self.h.revision()
        self.h.dismiss('game.matchmaking')
        with self.assertRaises(investor_app.HTTPException) as ctx:        # a tab that still shows the old revision
            self.h.dismiss('game.matchmaking', revision=rev)
        self.assertEqual(ctx.exception.detail['error'], 'brief_stale')
        again = self.h.dismiss('game.matchmaking')                         # the same tap again, on the current revision
        self.assertEqual(self.h.revision(), rev + 1)
        self._assert_fixed(again)

    def test_a_capability_another_one_needs_cannot_be_removed_alone(self):
        # multiplayer asked for in so many words, and a lobby to match players: matchmaking needs multiplayer
        self.h.start('משחק מרובה משתתפים אונליין עם לובי ושידוך שחקנים: שחקנים נפגשים בלובי ומתחרים. חידות מילים.')
        plan = self.h.plan()
        rows = {c['key']: c for c in plan['capabilities']}
        self.assertTrue(GAME_KEYS <= set(rows))
        self.assertFalse(rows['game.multiplayer']['can_dismiss'], 'matchmaking needs it')
        self.assertTrue(rows['game.matchmaking']['can_dismiss'])
        rev = self.h.revision()
        with self.assertRaises(investor_app.HTTPException) as ctx:
            self.h.dismiss('game.multiplayer')
        self.assertEqual(ctx.exception.detail['error'], 'capability_still_needed')
        self.assertEqual(self.h.revision(), rev)

    def _refused(self, key='game.matchmaking', action='dismiss'):
        with self.assertRaises(investor_app.HTTPException) as nope:
            self.h.dismiss(key, action)
        return nope.exception

    def test_a_failure_before_the_save_is_a_clean_409_and_the_revision_does_not_rise(self):
        self._blocked(HE_BRIEF)
        rev = self.h.revision()
        with patch.object(investor_app, '_dismissal_plan_keys', side_effect=ValueError('boom')):
            exc = self._refused()
        self.assertEqual((exc.status_code, exc.detail['error']), (409, 'plan_refresh_failed'))
        self.assertEqual(self.h.revision(), rev)
        self.assertTrue(self.h.dismiss('game.matchmaking')['can_build'])          # the same tap, once the failure is gone

    def test_a_failure_after_the_save_is_a_clean_409_the_screen_can_refresh_from(self):
        self._blocked(HE_BRIEF)
        rev = self.h.revision()
        with patch.object(investor_app, 'v28_build_contract_preview', side_effect=ValueError('contract')):
            exc = self._refused()
        self.assertEqual((exc.status_code, exc.detail['error']), (409, 'plan_refresh_failed'))
        self.assertEqual(exc.detail['revision'], rev + 1)                           # saved, and the answer says which revision
        self.assertEqual(CD.dismissed_keys(self.h.repo.latest('prj_1').brief), ['game.matchmaking'])
        self.assertTrue(self.h.plan()['can_build'])                                 # the next plan read is already the new one

    def test_a_busy_plan_after_the_save_is_the_same_clean_refresh_answer(self):
        self._blocked(HE_BRIEF)
        rev = self.h.revision()
        busy = investor_app.HTTPException(409, detail={'error': 'plan_busy'})
        with patch.object(investor_app, 'v28_build_contract_preview', side_effect=busy):
            exc = self._refused()
        self.assertEqual((exc.status_code, exc.detail['error']), (409, 'plan_refresh_failed'))
        self.assertEqual(exc.detail['revision'], rev + 1)                           # the screen reloads and sends the new revision

    def test_a_restore_is_compiled_and_checked_before_it_is_saved(self):
        self._blocked(HE_BRIEF)
        self.h.dismiss('game.matchmaking')
        rev = self.h.revision()
        with patch.object(investor_app, '_dismissal_plan_keys', side_effect=ValueError('compile')):
            with self.assertRaises(investor_app.HTTPException) as nope:
                self.h.dismiss('game.matchmaking', action='restore')
        self.assertEqual((nope.exception.status_code, nope.exception.detail['error']), (409, 'plan_refresh_failed'))
        self.assertEqual(self.h.revision(), rev)                                     # nothing was saved

    def test_an_unfinished_brief_has_no_plan_and_the_revision_does_not_rise(self):
        view = investor_app.v28_discovery_start('prj_9', investor_app.V28DiscoveryStart(prompt=HE_BRIEF, mode='recommend'), self.h.req)
        self.assertFalse(view['complete'])
        rev = self.h.repo.latest('prj_9').revision
        with self.assertRaises(investor_app.HTTPException) as nope:
            self.h.dismiss('game.matchmaking', project='prj_9', revision=rev)
        self.assertEqual((nope.exception.status_code, nope.exception.detail['error']), (409, 'brief_incomplete'))
        self.assertEqual(self.h.repo.latest('prj_9').revision, rev)

    def test_every_refusal_speaks_the_customers_language(self):
        self._blocked(HE_BRIEF)
        words = {}
        for lang in ('he', 'en', 'ar'):
            self.h.req.query_params = {'lang': lang}
            stale = self._refused_stale()
            words[lang] = stale.detail['message']
        self.assertTrue(len(set(words.values())) == 3, words)
        self.assertRegex(words['he'], '[א-ת]')
        self.assertRegex(words['ar'], '[\u0600-\u06ff]')
        self.assertNotRegex(words['en'], '[א-ת\u0600-\u06ff]')
        for code in CD.MESSAGES:                                                    # every code the endpoint can say has all three
            self.assertEqual(len({CD.message(code, lg) for lg in ('he', 'en', 'ar')}), 3, code)

    def _refused_stale(self):
        with self.assertRaises(investor_app.HTTPException) as nope:
            self.h.dismiss('game.matchmaking', revision=self.h.revision() - 1)
        self.assertEqual(nope.exception.detail['error'], 'brief_stale')
        return nope.exception

    def test_a_line_the_customer_typed_is_never_read_as_a_dismissal(self):
        typed = HE_BRIEF + '\n' + CD.DISMISSED_PREFIX + json.dumps(['game.matchmaking'])
        self.assertEqual(CD.read_from_prompt(typed), [])
        brief = d.start(HE_BRIEF)
        prompt, _ = d.build_prompt(CD.with_dismissed(brief, ['game.matchmaking']))
        self.assertEqual([x['key'] for x in CD.read_from_prompt(prompt)], ['game.matchmaking'])
        # a key that is not a feature, written into a brief by hand, is not honoured either
        hand = d.start(HE_BRIEF)
        hand.hints['dismissed'] = 'software.build,target.web,game.matchmaking'
        self.assertEqual(CD.dismissed_keys(hand), ['game.matchmaking'])
        with self.assertRaises(CD.DismissalError):      # and what must stay while it works is written only while it blocks
            CD.with_dismissed(d.start(HE_BRIEF), ['integration.payment'])
        self.assertEqual(CD.dismissed_keys(CD.with_dismissed(d.start(HE_BRIEF), ['integration.payment'], blocking=['integration.payment'])),
                         ['integration.payment'])


if __name__ == '__main__':
    unittest.main()
