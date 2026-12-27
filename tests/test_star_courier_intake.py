"""The owner's real chat, 2026-12-20 (screenshots): an original 2D phone game, "שליח הכוכבים" -- a joystick and a turbo button, 5 levels, 3 lives,
the best score kept on the device, a mute button, Hebrew text. The brief asked for no 3D, no voice and no picture.

ROOT CAUSES (each reproduced on main 97a96ed with the exact brief below; the tests fail there and pass here):
  A  every game was planned as a 3D game with 3D models, a texture set and generated sound effects (unified_engine sends any game to `game3d`;
     media_pipeline.CreativeDirector added MODEL3D, TEXTURE and AUDIO for any game), none of them priced, so the summary said that 3D elements,
     sound effects and a 3D game cannot be built. A game is built on one page by the game kit, which draws in 2D and synthesizes its sound
     effects and music in the page, with its own mute button (game_free/studio.js g.sound): sounds ARE built, and nothing about them is said
     as missing.
  P  every game got a REQUIRED icon that nothing describes, so the contract opened the picture question and its default said
     "לא קיבלנו תיאור לתמונה, ולכן היא לא תיווצר" about a picture nobody asked for.
  S  "השיא נשמר בטלפון גם אחרי שסוגרים" asks for the one thing the kit saves; its "נשמר" was read as a storing cue, so the summary said saving a
     season or progress is not built.
  B  the request was headings with bullets; split on full stops and newlines only, «שליטה:» was quoted with nothing after it and a bullet was
     quoted with its marker («• כפתור להשתקת צלילים.»).
  C  the "unavailable" question's condition read every unpriced item, the declined ones too, while the led path records a decline per item
     without the button's field: after the summary already listed the exclusions, "כן, זה נכון" got "עדיין אי אפשר לאשר: חלק ממה שביקשת
     עדיין לא קיים אצלנו. איך ממשיכים?" -- a second, confusing confirm round.
  D  the status line printed the server's phase name: "הבנייה רצה · GENERATING".
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
import test_free_conversation as T  # noqa: E402
import test_led_conversation as LC  # noqa: E402

from omni_prod import conversation_rehearsal as R  # noqa: E402
from omni_prod import discovery as d  # noqa: E402
from omni_prod.capability_worker import DEFAULT_NATIVE_BUILD_CAPABILITIES  # noqa: E402
from omni_prod.intake import free_conversation as FC  # noqa: E402
from omni_prod.pricing import OWNER_ACCOUNT_ID  # noqa: E402
from omni_prod.product_architect import ProductArchitect  # noqa: E402

# the brief as the owner sent it (the task's text, verbatim)
BRIEF = ('בנה לי משחק מקורי לטלפון בעברית: "שליח הכוכבים". הסיפור: אתה טייס של חללית קטנה שמובילה משלוח אנרגיה בין כוכבים. צריך לעבור בשדה '
         'אסטרואידים, לאסוף כוכבי אנרגיה ולהגיע לתחנה בסוף כל שלב. שליטה: • בצד שמאל של המסך – ג׳ויסטיק שמזיז את החללית לכל הכיוונים. • בצד '
         'ימין – כפתור "טורבו" שנותן האצה קצרה. • צריך להיות אפשר לנווט וללחוץ טורבו באותו רגע (שתי אצבעות). • עובד גם כשהטלפון לאורך וגם '
         'לרוחב. מהלך המשחק: • 5 שלבים, כל שלב קשה יותר מהקודם: יותר אסטרואידים, והם זזים מהר יותר. • 3 חיים. פגיעה באסטרואיד מורידה חיים '
         'אחד ומהבהבת את החללית לשנייה. • כוכב אנרגיה = 10 נקודות. מסיימים שלב כשמגיעים לתחנה. • בשלב 5 יש אסטרואיד ענק שצריך לעקוף. מסכים: '
         '• מסך פתיחה עם שם המשחק, כפתור "התחל" והשיא האישי. • כפתור השהיה במהלך המשחק. • מסך ניצחון ומסך "נגמר המשחק", שבהם רואים את '
         'הניקוד ויש כפתור "שחק שוב". • השיא נשמר בטלפון גם אחרי שסוגרים. • כפתור להשתקת צלילים. עיצוב: • חלל כהה עם כוכבים ברקע שזזים לאט '
         '(עומק). • החללית בצבע זוהר, כוכבי האנרגיה בצהוב-זהב. • כל הטקסטים בעברית, ברורים וגדולים מספיק לטלפון. • תנועות חלקות, ופיצוץ '
         'קטן ויפה בכל פגיעה.')


def _as_lines(text: str) -> str:
    """The same brief laid out as the screenshots show it: each heading on its own line, each bullet on its own line."""
    text = re.sub(r'\s*(שליטה:|מהלך המשחק:|מסכים:|עיצוב:)\s*', r'\n\1\n', text)
    return re.sub(r'\n+', '\n', re.sub(r'\s*•\s*', '\n• ', text)).strip()


BRIEF_LINES = _as_lines(BRIEF)
LAYOUTS = (('one line', BRIEF), ('lines', BRIEF_LINES))
UNBUILDABLE_SAID = ('אלמנטים תלת־ממדיים', 'משחק תלת־ממדי', 'אפקטים קוליים', 'הקראה קולית', 'יצירת מוזיקה')
NO_PICTURE_SAID = 'לא קיבלנו תיאור לתמונה'
SEASON_SAID = 'שמירה של עונה או של התקדמות'
NOT_READY = 'עדיין אי אפשר לאשר'


def requirements(text: str):
    return ProductArchitect().compile(text, project_id='x', contract_version=1).capability_plan


def real_admission(project_id, row, lang):
    """The production admission's verdict on unpriced items, from the REAL build contract of the approved brief: only the native build and
    the image generator are priced (creator_plan / build_cost_plan.collect_build_cost_inputs with require_capability_quotes)."""
    plan = ProductArchitect().compile(d.build_prompt(row.brief)[0], project_id='x', contract_version=1).capability_plan
    keys = [r.key for r in plan.requirements
            if r.required and r.key not in DEFAULT_NATIVE_BUILD_CAPABILITIES and r.key != 'media.image.generate']
    return {'can_build': True} if not keys else {
        'can_build': False, 'blockers': [{'code': 'cost_quote_unknown', 'capability_keys': keys}]}


def led_script(n, message, led, brief):
    return LC.reply('הבנתי, משחק חלל לטלפון. איזה סגנון תרצו?') if n == 0 else LC.reply('מצוין, אסכם.', ready=True)


def led_drive(brief, admission, lines=('תחליטו אתם',)):
    """The owner's flag of 2026-12-20 (`owner_led`), the real supervisor, the brief and then `lines`."""
    with T._env('owner_led', **LC.ENV, **T.GAME_ENV):
        sup = R._Supervisor(LC.LedModel(led_script))
        sup.admission = admission
        turns = [sup.turn(project_id=LC.PROJECT, account_id=OWNER_ACCOUNT_ID, message=m, lang='he') for m in (brief, *lines)]
    return turns, sup


def approve(sup, turn):
    action = next(a for a in turn.actions if a['type'] == 'approve_spec')
    with T._env('owner_led', **LC.ENV, **T.GAME_ENV):
        return sup.approve_spec(project_id=LC.PROJECT, account_id=OWNER_ACCOUNT_ID, brief_fingerprint=action['brief_fingerprint'],
                                canon_ack=True)


class A_OnlyWhatWasAskedIsSaidUnbuildable(unittest.TestCase):
    def test_a_the_game_plans_no_3d_and_no_generated_sound(self):
        for name, text in LAYOUTS:
            keys = {r.key for r in requirements(text).requirements}
            with self.subTest(layout=name):
                self.assertFalse({'target.game.3d', 'media.3d.mesh.generate', 'media.3d.texture', 'media.audio.sfx'} & keys, keys)
                self.assertNotIn('media.audio.tts', keys)                              # "צלילים" is no voice

    def test_a_a_3d_scene_that_is_no_game_still_plans_3d(self):
        # the owner, 2026-12-20: games are 2D for now; a 3D scene that is no game keeps its 3D plan (the control of the 2D-only rule)
        keys = {r.key for r in requirements('Build a 3D delivery city scene in Unreal with original environment and textures').requirements}
        self.assertTrue({'target.game.3d', 'media.3d.mesh.generate', 'media.3d.texture'} <= keys, keys)

    def test_a_sound_effects_are_built_by_the_game_kit_with_its_mute_button(self):
        """The fact the summary now relies on: the kit synthesizes sound and music in the page and owns the mute button."""
        studio = (Path(__file__).resolve().parents[1] / 'omni_prod/game_free/studio.js').read_text(encoding='utf-8')
        self.assertIn("mute: 'השתקה'", studio)
        self.assertIn('setMuted: function', studio)
        self.assertRegex(studio, r'createOscillator|AudioContext')

    def test_a_the_summary_lists_nothing_unbuildable_and_the_button_is_there(self):
        for name, text in LAYOUTS:
            turns, _sup = led_drive(text, real_admission)
            final = turns[-1]
            with self.subTest(layout=name):
                self.assertTrue(any(a['type'] == 'approve_spec' for a in final.actions), final.reply)
                for said in UNBUILDABLE_SAID + ('ייבנה בלעדיו',):
                    self.assertNotIn(said, final.reply)
                self.assertEqual(final.questions, [])


class P_NoPictureNoteWhenNoPictureWasAsked(unittest.TestCase):
    def test_p_no_required_picture_and_no_picture_question(self):
        for name, text in LAYOUTS:
            plan = requirements(text)
            with self.subTest(layout=name):
                self.assertFalse([r for r in plan.requirements if r.key == 'media.image.generate' and r.required])
                self.assertNotIn('image-subject-unresolved', plan.notes)

    def test_p_a_game_whose_customer_asks_for_a_logo_still_gets_its_required_icon(self):
        plan = requirements('בנה לי משחק חלל לטלפון עם לוגו של חללית כתומה')
        self.assertTrue([r for r in plan.requirements if r.key == 'media.image.generate' and r.required], plan.requirements)

    def test_p_the_summary_says_nothing_about_a_missing_picture_description(self):
        turns, _sup = led_drive(BRIEF, real_admission)
        self.assertNotIn(NO_PICTURE_SAID, turns[-1].reply)


class S_TheBestScoreIsNoSeasonSave(unittest.TestCase):
    def test_s_the_summary_has_no_season_line(self):
        turns, _sup = led_drive(BRIEF, real_admission)
        self.assertNotIn(SEASON_SAID, turns[-1].reply)

    def test_s_progress_or_a_season_kept_is_still_said_not_built(self):
        from unittest import mock
        from omni_prod.conversation.supervisor import _game_storage_note
        for text, said in (('משחק חלל. השיא נשמר בטלפון גם אחרי שסוגרים.', False),
                           ('משחק כדורגל. התקדמות העונה נשמרת במכשיר.', True),
                           ('משחק חלל. השיא וההתקדמות בשלבים נשמרים.', True)):
            with mock.patch.object(d, 'is_game', return_value=True), mock.patch.object(d, 'customer_text', return_value=text):
                self.assertEqual(bool(_game_storage_note(object(), 'he')), said, text)


class B_TheEchoQuotesCleanWords(unittest.TestCase):
    def lines(self, text):
        with T._env('owner_led', **LC.ENV, **T.GAME_ENV):
            brief = d.start(text, d.GUIDED)
            self.assertTrue(d.is_game(brief))
            return FC.game_lines(brief, 'he'), brief

    def test_b_no_heading_alone_and_no_bullet_in_a_quote(self):
        for name, text in LAYOUTS:
            said, _brief = self.lines(text)
            quotes = [q for line in said for q in re.findall(r'«([^»]*)»', line)]
            with self.subTest(layout=name):
                self.assertTrue(quotes, said)
                for q in quotes:
                    self.assertNotIn('•', q)
                    self.assertFalse(q.strip().endswith(':'), q)                     # «שליטה:» with nothing after it
                controls = next(line for line in said if 'השליטה' in line)
                self.assertIn('ג׳ויסטיק', controls)                                    # the heading keeps its items
                self.assertIn('טורבו', controls)
                self.assertIn('«כפתור להשתקת צלילים.»', ' '.join(said))

    def test_b_the_screens_row_has_no_bullet_and_no_word_cut(self):
        for name, text in LAYOUTS:
            _said, brief = self.lines(text)
            screens = d._recommended(d.BY_ID['screens'], brief, {})
            with self.subTest(layout=name):
                self.assertNotIn('•', screens)
                self.assertTrue(screens.startswith('מסך פתיחה'), screens)
                self.assertLessEqual(len(screens), 301)

    def test_b_the_units_keep_order_and_drop_a_heading_with_nothing_under_it(self):
        units = d.request_units('שליטה:\nמהלך המשחק:\n• 5 שלבים.\n- 3 חיים\n\nסוף.')      # a blank line ends the section
        self.assertEqual(units, [('מהלך המשחק:', '5 שלבים.'), ('מהלך המשחק:', '3 חיים'), (None, 'סוף.')])
        self.assertEqual(d.quote_units(units, re.compile('מהלך')), 'מהלך המשחק: 5 שלבים. 3 חיים.')


class C_OneYesMovesOnToThePlan(unittest.TestCase):
    """The production path: the led summary already says an unpriced item is built without; one approve reaches the plan."""

    @staticmethod
    def admission(project_id, row, lang):
        if 'media.video.generate' in d.customer_exclusions(row.brief):
            return {'can_build': True}
        return {'can_build': False, 'blockers': [{'code': 'cost_quote_unknown', 'capability_keys': ['media.video.generate']}]}

    def test_c_a_declined_item_leaves_no_pending_question(self):
        brief = d.start('אתר למספרה בחיפה', d.GUIDED)
        brief.hints['unpriced'] = 'media.video.generate'
        self.assertIn('unavailable', [q.id for q in d.pending(brief)])               # not declined yet: asked
        brief.hints['declined'] = 'media.video.generate'
        self.assertNotIn('unavailable', [q.id for q in d.pending(brief)])            # declined: nothing left to ask

    def test_c_the_approve_on_the_summary_makes_the_plan(self):
        turns, sup = led_drive(BRIEF, self.admission)
        summary = turns[-1]
        self.assertIn('ייבנה בלעדיו', summary.reply)                                   # the exclusion is already said
        done = approve(sup, summary)
        self.assertNotIn(NOT_READY, done.reply)
        self.assertNotIn('איך ממשיכים', done.reply)
        self.assertTrue((done.plan or {}).get('executable'), done.reply)


ORDINARY = {   # the coordinator's set (2026-12-20): ordinary briefs; none asks for 3D, a voice, a generated sound file or a described picture
    'bakery site': ('אני רוצה אתר למאפייה שלי "לחם של בוקר" בחיפה: תפריט של לחמים ועוגות עם מחירים, שעות פתיחה, טלפון 04-8123456 וכפתור '
                    'וואטסאפ להזמנות. עיצוב חם בצבעי חום וקרם.'),
    'shooter game': ('בנה לי משחק יריות לטלפון: חללית שיורה בחייזרים שיורדים מלמעלה. 3 שלבים, 3 חיים, בוס בסוף. צלילי יריות ופיצוצים, '
                     'מוזיקת רקע וכפתור השתקה. שיא נשמר במכשיר.'),
    'quiz app': ('אני רוצה אפליקציית טריוויה בעברית: 10 שאלות על היסטוריה של ישראל, 4 תשובות לכל שאלה, ניקוד בסוף ומסך תוצאות עם כפתור '
                 '"שחק שוב". צליל קטן לתשובה נכונה ולא נכונה.'),
}


class O_OrdinaryBriefsAreToldNothingTheyDidNotAsk(unittest.TestCase):
    def test_o_no_unpriced_capability_is_planned(self):
        for name, text in ORDINARY.items():
            plan = requirements(text)
            unpriced = [r.key for r in plan.requirements if r.required and r.key not in DEFAULT_NATIVE_BUILD_CAPABILITIES
                        and r.key != 'media.image.generate']
            with self.subTest(brief=name):
                self.assertEqual(unpriced, [])
                self.assertNotIn('image-subject-unresolved', plan.notes)

    def test_o_no_summary_lists_an_exclusion_or_a_missing_picture(self):
        for name, text in ORDINARY.items():
            turns, _sup = led_drive(text, real_admission)
            final = turns[-1]
            with self.subTest(brief=name):
                for said in UNBUILDABLE_SAID + ('ייבנה בלעדיו', NO_PICTURE_SAID, SEASON_SAID):
                    self.assertNotIn(said, final.reply)


class R_ReviewOf840(unittest.TestCase):
    """The separate review of #840 at ee7e60f5 (2026-12-20): its probes, as tests."""

    NOT_3D = ('משחק פלטפורמה דו ממדי, לא תלת מימד', 'Build me a simple 2D space game, not 3D',
              'בנה לי משחק חלל לטלפון. רקע של כוכבים בעומק (אפקט תלת ממד).',
              'בנה לי משחק חלל לטלפון. אסטרואידים נראים כמו כדורים תלת ממדיים.',
              'בנה לי משחק חלל לטלפון, לא בתלת ממד', 'Build me a space game, not a 3D game',     # a negation alone decides
              'בנה לי משחק 2D עם דמויות במראה של משחק 3D',                                          # the 3D one is an appearance
              # the coordinator's rule after the second review (2026-12-20): "שלא" negates, a story told in the first person is no 3D
              'בנה לי משחק שלא יהיה תלת מימד, משחק חלל פשוט', 'I do not want a 3D game, just a simple space shooter game',
              'בנה לי משחק הרפתקאות לטלפון. הסיפור מסופר בגוף ראשון.', 'בנה לי משחק עם דמויות שנראות תלת ממדיות')
    IS_3D = ('Build me a three-dimensional racing game', 'בנה לי משחק מרוצים תלת-ממדי', 'בנה לי משחק מרוצים תלת־מימדי',
             'בנה לי משחק מרוצים תלת ממדי', 'בנה לי משחק כדורגל בתלת ממד', 'בנה לי משחק יריות בגוף ראשון',
             'Build me a first-person shooter game', 'בנה לי משחק מכוניות ב-3D',
             # the coordinator's rule after the second review: any 3D token that is not negated, no game noun needed, 3D over a 2D word
             '3D shooter', 'Build me a 3D shooter', 'Build me a 3D platformer', 'בנה לי יריות בתלת מימד',
             'אני רוצה משחק מרוצים עם מכוניות ומסלולים בתלת מימד', 'Build me a racing game where everything is in 3D',
             'Build me a racing game. Make it 3D.', 'בנה לי משחק מרוצים. הכל צריך להיות בתלת מימד.', 'בנה לי משחק כדורגל, תלת מימד',
             'Build me a 3D game, not a 2D one', 'בנה לי משחק בתלת מימד, לא דו מימד', 'I want a fully 3D world racing game with 2D menus',
             'בנה לי משחק תלת מימד עם תפריטים דו ממדיים', 'Build me a game in three dimensions', 'בנה לי משחק בשלושה ממדים',
             'בנה לי משחק עם דמויות תלת ממדיות')

    NOTE_HE = 'כרגע אנחנו בונים משחקים דו־ממדיים; המשחק ייבנה בדו־ממד.'
    THREE_D_KEYS = {'target.game.3d', 'media.3d.mesh.generate', 'media.3d.texture', 'media.audio.sfx'}
    ORDINARY_TAIL = ' יש 3 שלבים, 3 חיים, ושליטה במגע על המסך.'      # each phrasing inside an ordinary brief, so the summary is reached

    def summary(self, phrase):
        turns, _sup = led_drive(phrase + self.ORDINARY_TAIL, real_admission)
        final = turns[-1]
        self.assertTrue(any(a['type'] == 'approve_spec' for a in final.actions), (phrase, final.reply[-200:]))   # never refused
        return final.reply

    def test_r1_a_2d_game_a_negated_3d_and_a_look_get_no_3d_plan_and_no_note(self):
        for text in self.NOT_3D:
            keys = {r.key for r in requirements(text).requirements}
            reply = self.summary(text)
            with self.subTest(text=text):
                self.assertFalse(self.THREE_D_KEYS & keys, keys)
                self.assertNotIn(self.NOTE_HE, reply)
                self.assertNotIn('ייבנה בלעדיו', reply)

    def test_r2_a_game_asked_in_3d_is_planned_in_2d_and_the_summary_says_so(self):
        """The owner, 2026-12-20 ("כרגע המשחק... לא מתעסק בתלת מימד"): every game is built in 2D; a 3D ask gets one honest line, never a refusal
        and never a "cannot be built" line."""
        for text in self.IS_3D:
            keys = {r.key for r in requirements(text).requirements}
            reply = self.summary(text)
            with self.subTest(text=text):
                self.assertFalse(self.THREE_D_KEYS & keys, keys)
                self.assertIn(self.NOTE_HE, reply)
                for said in UNBUILDABLE_SAID + ('ייבנה בלעדיו',):
                    self.assertNotIn(said, reply)

    def test_r2_the_note_exists_in_every_language(self):
        from omni_prod.conversation.supervisor import _GAME_3D_NOTE
        self.assertEqual(set(_GAME_3D_NOTE), {'he', 'en', 'ar'})
        self.assertIn('2D', _GAME_3D_NOTE['en'])

    def test_r3_a_best_score_kept_in_the_cloud_an_account_or_with_other_items_still_gets_the_note(self):
        from unittest import mock
        from omni_prod.conversation.supervisor import _game_storage_note
        for text in ('משחק חלל. השיא נשמר בענן כדי שאשחק ממחשב אחר.', 'משחק חלל. השיא נשמר בחשבון שלי.',
                     'משחק חלל. השיא והמטבעות שאספתי נשמרים בטלפון.',
                     # second review: no list of devices or items -- whatever else the sentence names keeps the note
                     'משחק חלל. השיא נשמר באייפד.', 'משחק חלל. השיא נשמר גם בטאבלט.', 'משחק חלל. השיא נשמר ומשותף עם חברים.',
                     'משחק חלל. השיא והסקינים נשמרים בטלפון.'):
            with mock.patch.object(d, 'is_game', return_value=True), mock.patch.object(d, 'customer_text', return_value=text):
                self.assertTrue(_game_storage_note(object(), 'he'), text)

    def test_r4_a_heading_with_plain_lines_under_it_keeps_them_and_answers_the_controls(self):
        for text in ('בנה לי משחק חלל לטלפון.\nשליטה:\nג׳ויסטיק בצד שמאל.\nכפתור טורבו בצד ימין.\n\nיש 3 שלבים.',
                     'בנה לי משחק פלטפורמה.\nהשליטה בחצים ובמקש רווח:\nקופצים עם רווח.\n\nיש 3 שלבים.'):
            with T._env('owner_led', **LC.ENV, **T.GAME_ENV):
                brief = d.start(text, d.GUIDED)
                controls = (brief.fields.get('game_controls') or {}).get('value') or ''
                said = ' '.join(FC.game_lines(brief, 'he'))
            with self.subTest(text=text):
                self.assertTrue(controls, brief.fields.keys())               # answered by the request, not asked
                self.assertNotIn('3 שלבים', controls)                         # the blank line ended the section
                self.assertTrue('ג׳ויסטיק' in said or 'קופצים עם רווח' in said, said)
        # second review: a full sentence after the list is not part of it (a plain line stays under a heading only while it is short)
        units = d.request_units('שליטה:\nג׳ויסטיק בצד שמאל.\nהמשחק מתרחש בחלל העמוק ויש בו הרבה אסטרואידים מסוכנים.')
        self.assertEqual(units, [('שליטה:', 'ג׳ויסטיק בצד שמאל.'), (None, 'המשחק מתרחש בחלל העמוק ויש בו הרבה אסטרואידים מסוכנים.')])
        self.assertEqual(d.request_units('השליטה בחצים ובמקש רווח:'), [(None, 'השליטה בחצים ובמקש רווח.')])     # says something itself: kept
        self.assertEqual(d.request_units('שליטה:'), [])                                                     # a bare label: no unit


class F_FinalReviewOf840(unittest.TestCase):
    """The coordinator's last asks on #840 at 4fc797ea (2026-12-20): Arabic 3D words, game genres that name no play word, scenes unchanged."""

    GENRES = ('3D chess', '3D Tetris', '3D puzzle', '3D snake', '3D quiz', 'פאזל תלת מימדי')
    SCENES = ('a 3D model viewer for my furniture shop', 'a 3D solar system', 'a 3D product configurator for sofas')

    def test_f1_arabic_3d_words_and_negations_are_read(self):
        from unittest import mock
        from omni_prod.conversation.supervisor import _GAME_3D_NOTE, _game_3d_note
        from omni_prod.intake.families import asks_for_3d_game
        for text, said in (('ابنِ لي لعبة سباق ثلاثية الأبعاد', True), ('ابنِ لي لعبة سباق ثلاثي الأبعاد', True),
                           ('ابنِ لي لعبة سباق بالأبعاد الثلاثية', True), ('ابنِ لي لعبة سباق ليست ثلاثية الأبعاد', False),
                           ('ابنِ لي لعبة بدون ثلاثية الأبعاد', False), ('ابنِ لي لعبة لا ثلاثية الأبعاد', False),
                           ('ابنِ لي لعبة غير ثلاثية الأبعاد', False)):
            with self.subTest(text=text):
                self.assertEqual(asks_for_3d_game(text), said)
                with mock.patch.object(d, 'is_game', return_value=True), mock.patch.object(d, 'customer_text', return_value=text):
                    self.assertEqual(_game_3d_note(object(), 'ar'), [_GAME_3D_NOTE['ar']] if said else [])

    def test_f2_a_3d_genre_with_no_play_word_is_a_2d_game_with_the_note(self):
        from omni_prod.intake.families import classify_family, plans_3d
        for text in self.GENRES:
            keys = {r.key for r in requirements(text).requirements}
            reply = R_ReviewOf840.summary(R_ReviewOf840(), text)
            with self.subTest(text=text):
                self.assertEqual(classify_family(text), 'game')                         # not refused as a 3D experience
                self.assertFalse(plans_3d(text))
                self.assertFalse(R_ReviewOf840.THREE_D_KEYS & keys, keys)
                self.assertIn(R_ReviewOf840.NOTE_HE, reply)

    def test_f3_a_3d_scene_that_is_no_game_keeps_its_3d_plan(self):
        from omni_prod.intake.families import classify_family, plans_3d
        for text in self.SCENES:
            keys = {r.key for r in requirements(text).requirements}
            with self.subTest(text=text):
                self.assertEqual(classify_family(text), '3d_experience')
                self.assertTrue(plans_3d(text))
                self.assertIn('target.game.3d', keys)


APP_JS = Path(__file__).resolve().parents[1] / 'omni_prod/assets/app.js'


class D_TheStageIsSaidInTheCustomersLanguage(unittest.TestCase):
    def run_js(self, calls: str):
        self.assertTrue(shutil.which('node'), 'node is required to execute app.js phaseLabel() (a missing node fails this test)')
        source = APP_JS.read_text(encoding='utf-8')
        translations = source[source.index('const T ='):source.index('const S =')]
        start = source.index('const PHASE_STEP =')
        body = source[start:source.index('\n}\n', start) + 3]
        js = (translations + '\nconst S={lang:"he"};\nfunction t(k){const v=T[S.lang][k]; if(v===undefined) throw new Error("no "+k); return v;}\n'
              + 'console.error=function(){};\n' + body + '\n' + calls)
        return json.loads(subprocess.run(['node', '-e', js], capture_output=True, text=True, check=True).stdout)

    def test_d_every_server_phase_has_a_label_in_every_language(self):
        from omni_prod.build_state import PHASES
        phases = list(PHASES) + ['CANCELLED']
        out = self.run_js(f'const P={json.dumps(phases)}; const r={{}}; for (const l of ["he","en","ar"]) {{ S.lang=l; '
                          'r[l]=P.map(phaseLabel); } console.log(JSON.stringify(r));')
        for lang, labels in out.items():
            for phase, label in zip(phases, labels):
                self.assertTrue(label, (lang, phase))
                self.assertNotIn(phase, label)
        self.assertEqual(out['he'][phases.index('GENERATING')], 'יצירת קוד, בנייה, בדיקות ותיקונים')
        for label in out['he']:
            self.assertIsNone(re.search(r'[A-Za-z]', label), label)

    def test_d_an_unknown_phase_is_not_shown(self):
        self.assertEqual(self.run_js('console.log(JSON.stringify([phaseLabel("SOMETHING_NEW"), phaseLabel("")]));'), ['', ''])

    def test_d_the_status_line_uses_the_label(self):
        source = APP_JS.read_text(encoding='utf-8')
        self.assertIn("phaseLabel(S.build.phase)", source)
        self.assertNotIn('` · ${S.build.phase}`', source)


if __name__ == '__main__':
    unittest.main()
