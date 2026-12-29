"""Guards of the website engine that a later refusal or a neighbouring rule would hide, each called directly (second release
review, 2026-12-28)."""
from __future__ import annotations

import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from omni_prod import site_art as SA
from omni_prod.site_content import change_allows as CA
from omni_prod.site_content import crew_stage as CS
from omni_prod.site_content import full_page as FP
from omni_prod.site_content import reading as SR


class UnreadRequest(unittest.TestCase):
    def test_the_director_is_not_asked_for_an_unread_request_the_plain_words_would_leave_without_pictures(self):
        from tests.test_site_full_page import PROMPT
        asked = []
        core = SimpleNamespace(site_crew_code={}, site_crew_prompt=PROMPT, design_contract=None, site_route=SimpleNamespace(reading=None),
                               site_engine_art=SimpleNamespace(bounds=lambda: {'no_pictures': True}))
        director = SimpleNamespace(calls=0, rounds=1, language='he', site_engine=lambda: asked.append(1))
        with self.assertRaises(SR.SiteEngineNotConfigured) as caught:
            CS.CrewSpecArchitect(SimpleNamespace(), core, director)._direct()
        self.assertEqual(str(caught.exception), CS.NOT_READ)
        self.assertEqual(asked, [])

    def test_a_missing_setting_has_its_own_failure_words(self):
        from omni_prod.worker_tasks import failure_code
        self.assertEqual(failure_code(SR.SiteEngineNotConfigured('חסר OMNI_SITE_ART=owner')), 'site_engine_not_configured')
        self.assertEqual(failure_code(SR.SiteRequestNotRead('x')), 'site_request_not_read')


class TheEnginesPictures(unittest.TestCase):
    def art(self, planner_spend, core=None):
        return SA.EngineArt(SimpleNamespace(core=core or SimpleNamespace()), provider_factory=lambda: None, build_id='b1',
                            store=None, project_id=None, prompt='אתר', planner_spend=planner_spend, report={})

    def test_the_planners_pictures_are_counted_against_the_build_cap(self):
        art = self.art(lambda build: (80, Decimal('2.89')))
        with mock.patch.object(SA, 'earlier_requests', return_value={}), mock.patch.object(SA, 'earlier_spend', return_value=({}, Decimal('0.10'))), \
                mock.patch.object(SA, 'price_recorder', return_value=None), mock.patch.object(SA, 'asker_of', return_value='a'):
            spend = art._spend(object())
        self.assertEqual(spend['earlier'], Decimal('2.99'))

    def offered(self, stored) -> list:
        seen = []
        art = self.art(None, core=SimpleNamespace(_checkpoint=lambda stage, state: seen.append(stage)))
        with mock.patch.object(SA, 'stored_handle', side_effect=lambda provider, key: stored):
            art._keep_for_retry(object(), {'role': 'hero'})
        return seen

    def test_try_again_is_offered_only_when_it_could_end_differently(self):
        from omni_prod.build_checkpoint import PICTURES_STAGE
        self.assertEqual(self.offered(None), [PICTURES_STAGE])              # nothing arrived: a new try can get it
        self.assertEqual(self.offered({'handle': 1}), [])                    # it arrived and our check refused it: the same again


class ThePolicyAndTheNumber(unittest.TestCase):
    def test_the_page_may_connect_to_nothing(self):
        self.assertIn("connect-src 'none';", FP.csp_of('<html><head></head><body></body></html>'))

    def test_a_whatsapp_number_is_read_as_the_customer_writes_it(self):
        for written in ('052-765-4321', '(052) 765-4321', '052.765.4321', '052/765/4321', '052 – 765 – 4321',
                        '+972 (0)52-765-4321', '05 2 765 4321'):
            self.assertEqual(CA._number_in('הוואטסאפ החדש ' + written), 'https://wa.me/972527654321', written)
        self.assertIsNone(CA._number_in('052-765-4321 או 052-111-1111'))

class AChangeToOneThing(unittest.TestCase):
    """Through the worker's own guard of a change (guard_modification), with the model's `allows` read by the real Scope."""

    def judged(self, edit, *allows):
        from omni_prod.autonomous_core import ExecutionReport
        from tests import test_site_full_page as F
        core = F.ThePlatformsFiles().installed()
        spec = core.architect.create_spec(F.PROMPT)
        repo = core.repository_transform({'public/index.html': F.PAGE})
        guarded = FP.guard_modification(SimpleNamespace(execute=lambda **k: ExecutionReport(True, (), '')), repository=repo,
                                        followup='שנו את הכותרת', account_id=F.OWNER)
        texts = guarded.scope.inventory['texts']
        guarded.scope.read([{'what': 'text', 'which': texts[i], 'action': 'replace', 'quote': 'שנו את הכותרת'} for i in allows])
        page = repo['public/index.html']
        for old in edit(texts):
            self.assertIn(old, page)
            page = page.replace(old, 'אחר', 1)
        changed = FP.platform_files_of(guarded)({**repo, 'public/index.html': page}, spec)
        return texts, [f.message for f in guarded.execute(repository=changed, spec=spec).failures]

    def long_texts(self, texts):
        from tests import test_site_full_page as F
        return [i for i, t in enumerate(texts) if len(t) > 12 and F.PAGE.count(t) == 1 and not any(c.isdigit() for c in t)][:2]

    def test_a_text_nobody_asked_to_change_stays_as_it_was(self):
        texts, _ = self.judged(lambda texts: [])
        first, second = self.long_texts(texts)
        _, found = self.judged(lambda texts: [texts[first], texts[second]], first)
        lost = [f for f in found if 'rewrote or removed the text' in f]
        self.assertEqual(len(lost), 1, found)
        self.assertIn(texts[second][:40], lost[0])

    def test_the_text_that_was_asked_for_may_change(self):
        texts, _ = self.judged(lambda texts: [])
        first, _second = self.long_texts(texts)
        _, found = self.judged(lambda texts: [texts[first]], first)
        self.assertEqual([f for f in found if 'rewrote or removed' in f], [], found)


if __name__ == '__main__':
    unittest.main()
