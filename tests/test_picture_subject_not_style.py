"""A reply about HOW the picture looks is the picture's style, never what it shows (production 2026-12-17).

The owner's game "קו לילה | NIGHTLINE" died at "preparing pictures and icon" with image_mismatch: the customer had answered the
picture question ("what should the picture show?") with a style --

    "איור דו-ממדי ברזולוציה גבוהה ובדמויות מספיק גדולות כדי לראות את התנועה וההבעה שלהן במסך טלפון"

-- and capability_planner took that sentence as the main picture's subject. The generator drew four people round a table,
the judge refused it, the retry repeated the same subject-less prompt ("realistic, high quality" added to a 2D
illustration, both times) and the build stopped.

The path under test is the real one: discovery.requirements_text writes the approved brief (the game line, the recorded
picture answer), ProductArchitect.compile runs the real planner, image_prompt.prepare_image_prompts makes the English
prompt, image_retry makes the retry's prompt and decides whether to pay for one. Doubled: the translation model (a function
that answers one English line) and, for the retry's refusal, the capability stage, which must never be reached."""
from __future__ import annotations

import logging
import os
import unittest
from types import SimpleNamespace
from pathlib import Path
from unittest import mock

from omni_prod import discovery as d
from omni_prod import generated_images as G
from omni_prod import game_studio_art as GA
from omni_prod import image_retry as R
from omni_prod.capabilities import CapabilityPlan, CapabilityRequirement
from omni_prod.capability_planner import game_subject, is_style_only, read_picture_answer
from omni_prod.image_prompt import final_prompt, prepare_image_prompts
from omni_prod.pricing import OWNER_ACCOUNT_ID
from omni_prod.product_architect import ProductArchitect

OWNER = OWNER_ACCOUNT_ID
ROOT = Path(__file__).resolve().parents[1]
STYLE = 'איור דו-ממדי ברזולוציה גבוהה ובדמויות מספיק גדולות כדי לראות את התנועה וההבעה שלהן במסך טלפון'
NAME = 'קו לילה | NIGHTLINE'
REQUEST = f'תבנה לי משחק בשם "{NAME}" שבו אני נוהג באוטובוס לילה בעיר ואוסף נוסעים. אני רוצה שיהיה בו איור יפה'
PLAY = 'השחקן נוהג באוטובוס לילה, אוסף נוסעים ומנצח כשהוא מגיע לתחנה האחרונה; מפסיד אם הנוסעים מחכים יותר מדי'
ENGLISH = ('The night bus game NIGHTLINE: a bus driver picks up passengers on a city street at night. '
           'Style: 2D illustration, high resolution, large characters')


def approved(answer: str, request: str = REQUEST) -> str:
    """The approved prompt of a game whose customer recorded `answer` to the picture question (the conversation's own functions)."""
    brief = d.start(request)
    for _ in range(30):
        must = d.must_ask(brief)
        if not must:
            break
        brief = d.answer(brief, {must[0].id: must[0].options[0].value if must[0].options else 'x'})
    brief = d.answer(brief, {'game_play': PLAY})
    d.record_picture_answer(brief, 'image_subject', answer)
    return brief.prompt + d.requirements_text(brief)


SITE_REQUEST = 'אתר למסעדה איטלקית בתל אביב עם תפריט ותמונה ראשית'


def site_approved(answer: str) -> str:
    """The approved prompt of a restaurant site whose customer recorded `answer` to the picture question."""
    brief = d.start(SITE_REQUEST)
    for _ in range(30):
        must = d.must_ask(brief)
        if not must:
            break
        brief = d.answer(brief, {must[0].id: must[0].options[0].value if must[0].options else 'x'})
    d.record_picture_answer(brief, 'image_subject', answer)
    return brief.prompt + d.requirements_text(brief)


def hero_of(prompt: str):
    contract = ProductArchitect().compile(prompt, project_id='prj_picture_style', contract_version=1)
    return next(r for r in contract.capability_plan.requirements
                if r.key == G.IMAGE_CAPABILITY and G._kind(r.purpose) == 'hero'), contract.capability_plan


class TestStyleIsNotTheSubject(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.dict(os.environ, {'OMNI_OUTPUT_GAME': 'all'})
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_quoted_reply_reads_as_an_answer_and_as_style_only(self):
        self.assertEqual(read_picture_answer(STYLE, 'image_subject'), ('answer', STYLE))
        self.assertTrue(is_style_only(STYLE))
        for style in ('2D illustration, high resolution, large characters', 'a flat cartoon style', 'pixel art',
                      'رسم ثنائي الأبعاد بدقة عالية وشخصيات كبيرة'):
            self.assertTrue(is_style_only(style), style)
        for subject in ('איור דו-ממדי של כדורגלן בלילה', 'a 2D illustration of a football player at night', 'דמויות', 'תנועה',
                        'כדורגלן', 'איור של כלב', 'رسم كلب'):
            self.assertFalse(is_style_only(subject), subject)

    def test_a_style_only_answer_is_the_style_and_the_subject_is_the_business(self):
        hero, _ = hero_of(site_approved(STYLE))
        subject = hero.constraints['subject']
        self.assertIn('מסעדה', subject)                         # the business the brief names
        self.assertNotIn('איור', subject)                      # the style sentence is not what the picture shows
        self.assertEqual(hero.constraints['style'], STYLE)

    def test_a_games_picture_subject_is_its_name_and_its_play(self):
        subject = game_subject(approved(STYLE))
        self.assertIn('NIGHTLINE', subject)
        self.assertIn('אוטובוס לילה', subject)                  # the game's own play line
        self.assertNotIn('איור', subject)

    def test_a_mixed_answer_stays_the_subject(self):
        mixed = 'איור דו-ממדי של כדורגלן בלילה'
        hero, _ = hero_of(site_approved(mixed))
        self.assertEqual(hero.constraints['subject'], mixed)
        self.assertNotIn('style', hero.constraints)

    def test_the_english_prompt_holds_the_subject_and_the_style_and_is_not_made_realistic(self):
        hero, plan = hero_of(site_approved(STYLE))
        sources = []

        def translate(source):
            sources.append(source)
            return ENGLISH
        prepared = prepare_image_prompts(plan, translate=translate, store=None, build_id='bld_style', project_id='prj_style')
        made = next(r for r in prepared.requirements if r.id == hero.id).constraints
        said = next(s for s in sources if 'Style:' in s)
        self.assertIn('מסעדה', said)                             # the translation was asked for the business, then its style
        self.assertIn(STYLE, said)
        self.assertIn('NIGHTLINE', made['prompt'])  # (the double's English line)
        self.assertNotIn('realistic', made['prompt'])
        self.assertNotIn('high quality', made['prompt'])
        # a picture that is not drawn keeps the sentence it always had
        self.assertIn('realistic, high quality', final_prompt('A bakery shop front at dawn', 'hero image'))

    def test_the_retry_prompt_is_not_made_realistic_for_an_illustration(self):
        drawn = R.clarified_prompt({'prompt_en': ENGLISH, 'style': STYLE}, 'hero image', 'four people round a table')
        self.assertNotIn('realistic', drawn)
        self.assertIn('NIGHTLINE', drawn)
        self.assertIn('It is not: four people round a table.', drawn)
        photo = R.clarified_prompt({'prompt_en': 'A bakery shop front at dawn'}, 'hero image', '')
        self.assertIn('realistic, high quality', photo)


class Untouched:
    """The capability stage of a retry that must not be paid for: any use of it is the failure."""

    def __getattr__(self, name):
        raise AssertionError(f'the stage was used ({name}): a retry was started')


class TestNoRetryWithoutAConcreteSubject(unittest.TestCase):
    def retrier(self, subject: str, *, stage=None):
        req = CapabilityRequirement(id='cap-media-image-generate', key=G.IMAGE_CAPABILITY, purpose='hero image', required=True,
                                    quantity=1, constraints={'subject': subject, 'prompt_en': ENGLISH})
        plan = CapabilityPlan(requirements=(req,), target_keys=(), notes=())
        stage = stage or SimpleNamespace(repository=Untouched(), executor=Untouched(), assignments_resolver=Untouched())
        return R.ImageRetrier(stage=stage, plan=plan, build_id='bld_style', project_id='prj_style', authorized_maximum_usd='1',
                              store=None, prompt='')

    image = SimpleNamespace(requirement_id='cap-media-image-generate', sha256='a' * 64)

    def test_a_subject_of_only_style_words_is_not_retried_and_it_is_said_loudly(self):
        for subject in (STYLE, 'א', 'ת'):
            with self.assertLogs('omni_prod.image_retry', 'ERROR') as logs:
                new, row = self.retrier(subject).retry(self.image, shows='four people at a table')
            self.assertIsNone(new)
            self.assertEqual(row['status'], 'NOT_RETRIED')
            self.assertIn('no concrete content', row['reason'])
            self.assertTrue(any('IMAGE_RETRY_NO_CONCRETE_SUBJECT' in line for line in logs.output), logs.output)

    def test_a_concrete_subject_still_reaches_the_stage(self):
        new, row = self.retrier(f'{NAME}: {PLAY}').retry(self.image, shows='four people at a table')
        self.assertIsNone(new)
        self.assertEqual(row['status'], 'NOT_RETRIED')
        self.assertIn('the stage was used', row['reason'])         # past the guard: the old path, which failed closed on the double

    def test_a_subject_taken_from_the_brief_instead_of_a_style_is_retryable(self):
        hero, _ = hero_of(site_approved(STYLE))
        new, row = self.retrier(hero.constraints['subject']).retry(self.image, shows='four people at a table')
        self.assertIn('the stage was used', row['reason'])




class TestAFreeGamesArtIsNotAGenericPicture(unittest.TestCase):
    """The owner's order of 2026-12-17: a game built by the FREE path makes its pictures itself, so the generic hero and icon
    (media.image.generate) are not made for it -- left out, said, never silent. The decision is the WORKER's
    (generated_images.without_free_game_pictures, called in worker_tasks before the capability stage), with the flags and the
    account the worker has; the contract's compile step, on another host, plans the pictures as on main."""

    GAME = {'build_contract': {'output_family': 'game'}}

    def setUp(self):
        patch = mock.patch.dict(os.environ, {'OMNI_OUTPUT_GAME': 'all', 'OMNI_GAME_FREE': 'owner', 'OMNI_GAME_FREE_ART': 'off'})
        patch.start()
        self.addCleanup(patch.stop)

    def compiled(self, prompt):
        return ProductArchitect().compile(prompt, project_id='prj_game_art', contract_version=1).capability_plan

    def images(self, plan):
        return [r for r in plan.requirements if r.key == G.IMAGE_CAPABILITY]

    def worker_plan(self, *, account=OWNER, request=None, prompt=None, **env):
        """The plan the worker builds from: the compiled one, then the worker's own filter with this build's flags and account."""
        prompt = prompt or approved(STYLE)
        compiled = self.compiled(prompt)
        with mock.patch.dict(os.environ, env):
            return compiled, G.without_free_game_pictures(compiled, request={'user_id': account, **(request or self.GAME)}, prompt=prompt)

    def test_the_compile_step_still_plans_a_games_hero_and_icon_whatever_its_flags(self):
        for flags in ({}, {'OMNI_GAME_FREE': 'off'}):
            with mock.patch.dict(os.environ, flags):
                plan = self.compiled(approved(STYLE))
            kinds = sorted(G._kind(r.purpose) for r in self.images(plan))
            self.assertEqual(kinds, ['hero', 'icon'], flags)

    def test_the_owners_free_game_with_no_art_plan_makes_no_generic_image_and_says_it_is_painted_in_code(self):
        compiled, plan = self.worker_plan()
        self.assertEqual(self.images(plan), [])
        rows = G.left_out_rows(plan)
        self.assertEqual(sorted(r['picture'] for r in rows), ['hero', 'icon'])
        self.assertTrue(all(r['why'] == G.LEFT_OUT_GAME_CODE and r['left_out'] for r in rows), rows)
        self.assertIn('NIGHTLINE', rows[0]['subject'])
        self.assertEqual(len(plan.requirements), len(compiled.requirements) - 2)

    def test_the_owners_free_game_with_an_art_plan_says_its_art_is_made_by_the_game(self):
        _compiled, plan = self.worker_plan(OMNI_GAME_FREE_ART='owner')
        self.assertTrue(all(r['why'] == G.LEFT_OUT_GAME_ART for r in G.left_out_rows(plan)))

    def test_the_left_out_is_a_warning_and_a_row_of_the_evidence(self):
        with self.assertLogs('omni_prod.generated_images', 'WARNING') as logs:
            _compiled, plan = self.worker_plan()
        self.assertTrue(any('IMAGE_LEFT_OUT_GAME_ART' in line for line in logs.output), logs.output)
        rows = G.rate_limited_rows(plan, {'requirements': []})                  # what worker_tasks adds to the image evidence
        self.assertEqual(sorted(r['picture'] for r in rows), ['hero', 'icon'])

    def test_every_other_build_keeps_the_plan_as_compiled(self):
        compiled = self.compiled(approved(STYLE))
        for label, account, request, env in (('another account', 'usr_someone_else', None, {}),
                                             ('the free flag off', OWNER, None, {'OMNI_GAME_FREE': 'off'}),
                                             ('a build that is not a game', OWNER, {'build_contract': {'output_family': 'website'}}, {})):
            with mock.patch.dict(os.environ, env):
                got = G.without_free_game_pictures(compiled, request={'user_id': account, **(request or self.GAME)}, prompt=approved(STYLE))
            self.assertIs(got, compiled, label)
        site = self.compiled(site_approved('מסעדה איטלקית עם פסטה על שולחן עץ'))
        self.assertIs(G.without_free_game_pictures(site, request={'user_id': OWNER, 'build_contract': {'output_family': 'website'}},
                                                   prompt=''), site)
        self.assertEqual(len([r for r in self.images(site) if G._kind(r.purpose) == 'hero']), 1)

    def test_install_makes_no_acceptance_for_a_free_game_plan(self):
        _compiled, plan = self.worker_plan()
        inner = object()
        engine = SimpleNamespace(executor=inner)
        self.assertEqual(G.install(engine, prompt='the prompt', plan=plan, evidence=None, store=None), 'the prompt')
        self.assertIs(engine.executor, inner)                      # no GeneratedImagesExecutor wraps the game's chain
        self.assertFalse(hasattr(engine, 'generated_images'))

    def test_the_worker_filters_the_plan_before_the_capability_stage_makes_a_picture(self):
        src = (ROOT / 'omni_prod' / 'worker_tasks.py').read_text(encoding='utf-8')
        call = src.index('capability_plan = without_free_game_pictures(capability_plan, request=request, prompt=prompt)')
        self.assertLess(call, src.index('prepare_image_prompts(\n                capability_plan'))
        self.assertLess(call, src.index('capability_stage.prepare('))

    def test_the_evidence_view_says_both_reasons_in_three_languages(self):
        src = (ROOT / 'omni_prod' / 'assets' / 'app.js').read_text(encoding='utf-8')
        self.assertIn("r.why === 'game-art'", src)
        self.assertIn("r.why === 'game-code'", src)
        self.assertEqual(src.count('imageGameArtPost'), 4)          # three dictionaries and the branch
        self.assertEqual(src.count('imageGameCodePost'), 4)
        self.assertIn('כי אמנות המשחק נוצרת בצנרת המשחק.', src)
        self.assertIn('כי המשחק נצבע בקוד.', src)
        self.assertIn('because the game is painted in code.', src)
        self.assertIn('لأن اللعبة تُرسم بالكود.', src)
        self.assertIn('לא חויבתם', src)                             # the text this change must not touch is still there


class TestTheGamesArtIsMadeFromItsSubjectFirst(unittest.TestCase):
    """game_studio_art.generate translates one description. The owner's brief runs past 1,700 characters; the game's name, its
    play line and the picture answer come last in it, so a bound on the text sent used to keep the start and lose them."""

    def test_the_subject_is_first_and_survives_a_long_brief(self):
        filler = ' '.join(f'פרט{n} על הסביבה, הצבעים והאווירה של העיר בלילה' for n in range(60))
        with mock.patch.dict(os.environ, {'OMNI_OUTPUT_GAME': 'all'}):
            text = approved(STYLE, request=REQUEST + ' ' + filler)
        self.assertGreater(len(text), 1700)
        self.assertNotIn(STYLE, text[:GA.MAX_DESCRIPTION_CHARS])           # a plain cut of the start loses the answer
        seen = []

        def translate(source):
            seen.append(source)
            return ENGLISH
        GA.generate(object(), build_id='bld_art', description=GA.art_description(text), translate=translate, stages=0)
        self.assertEqual(len(seen), 1)
        sent = seen[0]
        self.assertLessEqual(len(sent), GA.MAX_DESCRIPTION_CHARS)
        self.assertTrue(sent.startswith(NAME), sent[:80])
        self.assertIn('אוטובוס לילה', sent)                                # the play line
        self.assertIn(STYLE, sent)                                         # the picture answer
        self.assertEqual(GA.art_description('a plain request'), 'a plain request')


if __name__ == '__main__':
    logging.disable(logging.NOTSET)
    unittest.main()
