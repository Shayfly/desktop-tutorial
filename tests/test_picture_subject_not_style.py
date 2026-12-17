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
from unittest import mock

from omni_prod import discovery as d
from omni_prod import generated_images as G
from omni_prod import image_retry as R
from omni_prod.capabilities import CapabilityPlan, CapabilityRequirement
from omni_prod.capability_planner import is_style_only, read_picture_answer
from omni_prod.image_prompt import final_prompt, prepare_image_prompts
from omni_prod.product_architect import ProductArchitect

STYLE = 'איור דו-ממדי ברזולוציה גבוהה ובדמויות מספיק גדולות כדי לראות את התנועה וההבעה שלהן במסך טלפון'
NAME = 'קו לילה | NIGHTLINE'
REQUEST = f'תבנה לי משחק בשם "{NAME}" שבו אני נוהג באוטובוס לילה בעיר ואוסף נוסעים. אני רוצה שיהיה בו איור יפה'
PLAY = 'השחקן נוהג באוטובוס לילה, אוסף נוסעים ומנצח כשהוא מגיע לתחנה האחרונה; מפסיד אם הנוסעים מחכים יותר מדי'
ENGLISH = ('The night bus game NIGHTLINE: a bus driver picks up passengers on a city street at night. '
           'Style: 2D illustration, high resolution, large characters')


def approved(answer: str) -> str:
    """The approved prompt of a game whose customer recorded `answer` to the picture question (the conversation's own functions)."""
    brief = d.start(REQUEST)
    for _ in range(30):
        must = d.must_ask(brief)
        if not must:
            break
        brief = d.answer(brief, {must[0].id: must[0].options[0].value if must[0].options else 'x'})
    brief = d.answer(brief, {'game_play': PLAY})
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

    def test_a_game_with_a_style_only_answer_is_drawn_from_its_name_and_play_with_the_style_apart(self):
        hero, _ = hero_of(approved(STYLE))
        subject = hero.constraints['subject']
        self.assertIn('NIGHTLINE', subject)
        self.assertIn('אוטובוס לילה', subject)                  # the game's own play line
        self.assertNotIn('איור', subject)                      # the style sentence is not what the picture shows
        self.assertEqual(hero.constraints['style'], STYLE)

    def test_a_mixed_answer_stays_the_subject(self):
        mixed = 'איור דו-ממדי של כדורגלן בלילה'
        hero, _ = hero_of(approved(mixed))
        self.assertEqual(hero.constraints['subject'], mixed)
        self.assertNotIn('style', hero.constraints)

    def test_the_english_prompt_holds_the_subject_and_the_style_and_is_not_made_realistic(self):
        hero, plan = hero_of(approved(STYLE))
        sources = []

        def translate(source):
            sources.append(source)
            return ENGLISH
        prepared = prepare_image_prompts(plan, translate=translate, store=None, build_id='bld_style', project_id='prj_style')
        made = next(r for r in prepared.requirements if r.id == hero.id).constraints
        said = next(s for s in sources if 'NIGHTLINE' in s and 'Style:' in s)
        self.assertIn('אוטובוס לילה', said)                      # the translation was asked for the game, then its style
        self.assertIn(STYLE, said)
        self.assertIn('NIGHTLINE', made['prompt'])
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

    def test_a_game_whose_subject_comes_from_its_brief_is_retryable(self):
        with mock.patch.dict(os.environ, {'OMNI_OUTPUT_GAME': 'all'}):
            hero, _ = hero_of(approved(STYLE))
        new, row = self.retrier(hero.constraints['subject']).retry(self.image, shows='four people at a table')
        self.assertIn('the stage was used', row['reason'])


if __name__ == '__main__':
    logging.disable(logging.NOTSET)
    unittest.main()
