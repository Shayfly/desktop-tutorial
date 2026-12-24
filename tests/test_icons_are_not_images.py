"""A small badge is an inline SVG with a label, and a secondary picture that does not match never stops a build (the owner,
2026-11-30).

Production, 2026-11-30 15:51 UTC, bld_0e1609ea6345423bbb3127b1d158929b (the owner's ice-cream site), read-only SELECT on
148ai-db-v2: status failed in 43 s, error_code image_mismatch, error_message `asked "אייקון טבעוני ללימון-נענע ולתות";
the image shows "תותים ועלים ירוקים"`; evidence capabilities.image_match = one MISMATCH row of cap-media-image-generate
(`required: true`, subject = the badge's own words); the Replicate call (0.003 USD) had succeeded. The customer's request
had two small badges ("אייקון טבעוני ללימון-נענע ולתות. אייקון ללא גלוטן לכל הטעמים חוץ מקרמל מלוח."): media_pipeline
read the word "אייקון" as a request for the PRODUCT's icon, so a required picture was planned and generated, and one vision
mismatch stopped the build.

The owner's decision (2026-11-30, chat) on the word "icon": "לוגו" is the business logo; "אייקון" on its own, or "אייקון
ל<business>", is the app-style icon of the logo kit (the favicon and the app icon), derived from the logo -- not a separate
generated picture and not a badge; "אייקון" beside a dietary or attribute label is a text badge.

Real paths here: the real CreativeDirector and ProductArchitect.compile (the plan), the real describe, the real
generated_images.install with the real lens-11 check, and the worker's own _run_live_build_job. Doubled: the vision model."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from omni_prod import badge_icons as B
from omni_prod import generated_images as G
from omni_prod import image_match as M
from omni_prod.a4 import ITEM_PURPOSE
from omni_prod.capabilities import CapabilityPlan, CapabilityRequirement
from omni_prod.media_pipeline import AssetKind, CreativeDirector
from omni_prod.product_architect import ProductArchitect
from tests.test_generated_images_in_page import evidence_for, png
from tests.test_m495_capability_executor import MemoryStore

ROOT = Path(__file__).resolve().parent.parent
REQUEST = ('אתר לגלידריה "גלידה של מאיה". תמונה ראשית גדולה: קערת גלידה בטעם לימון-נענע על שולחן עץ. '
           'אייקון טבעוני ללימון-נענע ולתות. אייקון ללא גלוטן לכל הטעמים חוץ מקרמל מלוח.')
BADGES_ONLY = 'אתר לגלידריה "גלידה של מאיה". אייקון טבעוני ללימון-נענע ולתות. אייקון ללא גלוטן לכל הטעמים חוץ מקרמל מלוח.'
OWNER_BRIEF_LINE = 'אייקון טבעוני ללימון-נענע ולתות. אייקון ללא גלוטן לכל הטעמים חוץ מקרמל מלוח.'
CAFE = 'אתר תדמית לבית קפה עם תפריט, שעות פתיחה וטופס יצירת קשר.'
HERO_RID, ICON_RID = 'cap-media-image-generate', 'cap-media-image-generate-2'


def kinds(prompt):
    return [r.kind for r in CreativeDirector().plan(prompt).requests]


class TheWordIconIsNotARequestForAPicture(unittest.TestCase):
    def test_the_owners_two_badges_plan_no_generated_image(self):
        self.assertEqual(kinds(BADGES_ONLY), [])            # was: [AssetKind.ICON] -> a required picture

    def test_the_real_contract_plans_no_image_for_the_badges(self):
        contract = ProductArchitect().compile(BADGES_ONLY, project_id='prj_badges', contract_version=1)
        images = [r for r in contract.capability_plan.requirements if r.key == G.IMAGE_CAPABILITY]
        self.assertEqual(images, [])

    def test_a_logo_is_still_generated_and_an_icon_is_not(self):
        for text in ('תעשו לי לוגו', 'לוגו כחול', 'a logo for the shop', 'our mascot', 'branding for the shop'):
            with self.subTest(text=text):
                self.assertTrue(B.logo_asked(text))
                self.assertEqual(kinds(f'אתר לחנות. {text}'), [AssetKind.ICON])
        for text in ('אייקון לאפליקציה', 'אייקון של המותג', 'אייקון האתר', 'app icon for the shop', 'favicon', 'icon for the site',
                     'אייקון', 'אייקון.'):
            with self.subTest(text=text):
                self.assertFalse(B.logo_asked(text))
                self.assertEqual(kinds(f'אתר לחנות. {text}'), [])             # was: [ICON], a standalone generated picture

    def test_a_badge_beside_a_logo_does_not_become_the_logos_subject(self):
        text = f'אייקון טבעוני ללימון. לוגו נקי בצבע ירוק'
        self.assertEqual(G.describe(text, 'product icon'), 'לוגו נקי בצבע ירוק')
        self.assertIsNone(G.describe(OWNER_BRIEF_LINE, 'product icon'))        # was: 'אייקון טבעוני ללימון-נענע ולתות'

    def test_generic_ui_icons_and_labels_are_badges_too(self):
        for text in ('אייקון כשר', 'אייקון חריף', 'אייקון עגלת קניות', 'אייקונים של חיפוש', 'a spicy icon'):
            with self.subTest(text=text):
                self.assertFalse(B.icon_kit_asked(text))


class TheBadgesAreDrawnAsSvgWithALabel(unittest.TestCase):
    def test_each_badge_has_its_own_words_as_the_label(self):
        found = B.badges(REQUEST)
        self.assertEqual([b['label'] for b in found], ['טבעוני ללימון-נענע ולתות', 'ללא גלוטן לכל הטעמים חוץ מקרמל מלוח'])
        self.assertEqual([b['glyph'] for b in found], ['a leaf', 'a wheat ear with a diagonal strike'])

    def test_the_prompt_block_orders_inline_svg_and_no_picture(self):
        prompt, found, icon, platforms = B.install(REQUEST + '\n--- Approved project brief (x) ---\nLanguage: Hebrew', source=REQUEST)
        self.assertEqual(len(found), 2)
        for words in ('INLINE <svg>', 'Never an <img>', 'טבעוני ללימון-נענע ולתות', 'visible text label'):
            self.assertIn(words, prompt)

    def test_a_request_without_badges_is_left_alone(self):
        text = 'אתר לחנות פרחים'
        self.assertEqual(B.install(text), (text, [], None, []))


# --------------------------------------------------------------------------- a secondary mismatch never stops the build

class Vision:
    def __init__(self, wrong=()):
        self.wrong, self.calls = set(wrong), []

    def complete_json(self, **kw):
        self.calls.append(kw)
        subject = json.loads(kw['user'])['customer_asked_to_see']
        if subject in self.wrong:
            return {'matches': False, 'shows': 'תותים ועלים ירוקים', 'reason': 'חסר לימון'}
        return {'matches': True, 'shows': subject, 'reason': 'matches'}


def plan_of(*rows):
    return CapabilityPlan(tuple(CapabilityRequirement(rid, G.IMAGE_CAPABILITY, purpose, True, constraints={
        'subject': subject, 'prompt': 'p', 'aspect_ratio': '1:1'}) for rid, purpose, subject in rows), ())


def install(plan, vision):
    store = MemoryStore()
    ev = evidence_for(store, [(r.id, 'VERIFIED', [png(64, 36, n)]) for n, r in enumerate(plan.requirements, 1)])
    core = SimpleNamespace(executor=None, repository_transform=None)
    prompt = G.install(SimpleNamespace(core=core), prompt='אתר', plan=plan, evidence=ev, store=store, vision=vision)
    return prompt, core


BADGE = 'אייקון טבעוני ללימון-נענע ולתות'
MAIN = 'קערת גלידה בטעם לימון-נענע'


class ASecondaryMismatchLeavesThePictureOut(unittest.TestCase):
    def test_the_owners_icon_that_did_not_match_no_longer_stops_the_build(self):
        plan = plan_of((HERO_RID, 'product icon', BADGE))
        prompt, core = install(plan, Vision(wrong={BADGE}))                      # was: ImageDoesNotMatch
        self.assertNotIn('Generated images', prompt)
        (row,) = core.image_match
        self.assertEqual((row['status'], row['left_out'], row['required'], row['why']), ('DROPPED', True, True, 'mismatch'))
        self.assertEqual(row['subject'], BADGE)

    def test_a_picture_of_one_item_that_did_not_match_is_left_out_and_the_rest_stay(self):
        plan = plan_of((HERO_RID, 'hero/brand visual', MAIN), ('cap-media-image-generate-item-1', ITEM_PURPOSE, 'קרמל מלוח'),
                       ('cap-media-image-generate-item-2', ITEM_PURPOSE, 'פיסטוק'))
        prompt, core = install(plan, Vision(wrong={'קרמל מלוח'}))
        self.assertEqual([i.alt for i in core.generated_images], [MAIN, 'פיסטוק'])
        left = [v for v in core.image_match if v.get('left_out')]
        self.assertEqual([v['subject'] for v in left], ['קרמל מלוח'])

    def test_a_secondary_check_that_cannot_run_leaves_it_out_too(self):
        class Down:
            def complete_json(self, **kw):
                raise RuntimeError('no vision route')
        plan = plan_of((HERO_RID, 'product icon', BADGE))
        _, core = install(plan, Down())
        self.assertEqual((core.image_match[0]['status'], core.image_match[0]['why']), ('DROPPED', 'not_checked'))

    def test_the_main_picture_the_customer_asked_for_still_stops_the_build(self):
        plan = plan_of((HERO_RID, 'hero/brand visual', MAIN), ('cap-media-image-generate-item-1', ITEM_PURPOSE, 'פיסטוק'))
        with self.assertRaises(M.ImageDoesNotMatch):
            install(plan, Vision(wrong={MAIN}))

    def test_a_secondary_picture_that_matches_is_kept(self):
        plan = plan_of((HERO_RID, 'hero/brand visual', MAIN), ('cap-media-image-generate-item-1', ITEM_PURPOSE, 'פיסטוק'))
        _, core = install(plan, Vision())
        self.assertEqual(len(core.generated_images), 2)
        self.assertEqual([v['status'] for v in core.image_match], ['MATCH', 'MATCH'])


# --------------------------------------------------------------------------- the real worker path

def run_worker(plan, vision, ev_rows, request=REQUEST):
    from omni_prod import worker_tasks
    from tests.test_m495_worker_capabilities import FakeJobs, passing_engine, platform_for
    store = MemoryStore()
    ev = evidence_for(store, ev_rows(store))
    engine = passing_engine()
    built = []
    build = engine.build
    engine.build = lambda prompt: (built.append(prompt), build(prompt))[1]
    gateway = SimpleNamespace(state=SimpleNamespace(external_spend_usd=Decimal('0'), external_calls=0), events=[],
                              bind_budget=lambda ceiling: {'effective_budget_usd': str(ceiling)},
                              complete_json=vision.complete_json)
    stage = SimpleNamespace(executor=SimpleNamespace(artifact_store=store), prepare=lambda **kw: ev,
                            finalize_native=lambda **kw: {'required_ready': True, 'status': 'VERIFIED',
                                                          'requirements': ev['requirements']})
    jobs = FakeJobs(plan)
    jobs.request['prompt'] = request
    jobs.request['user_id'] = 'usr_GCWlMxENgr9vpwph'
    workspace = MagicMock()
    workspace.commit.return_value = SimpleNamespace(id='v1', artifact_key='a.zip')
    error = None
    try:
        worker_tasks._run_live_build_job(
            'b1', jobs=jobs, platform=platform_for(plan), workspace=workspace,
            components_factory=lambda: (engine, gateway),
            quality_fn=lambda **kw: SimpleNamespace(passed=True, score=100, minimum_score=80, blockers=(), to_dict=lambda: {}),
            security_fn=lambda repo: SimpleNamespace(passed=True, findings=(), to_dict=lambda: {}),
            capability_stage=stage)
    except Exception as exc:
        error = exc
    return SimpleNamespace(jobs=jobs, final=jobs.transitions[-1], built=built, error=error)


class TheOwnersBuildOnTheRealWorkerPath(unittest.TestCase):
    def test_the_badges_reach_the_code_generator_as_svg_instructions_and_the_build_goes_on(self):
        plan = ProductArchitect().compile(BADGES_ONLY, project_id='prj_badges', contract_version=1).capability_plan
        r = run_worker(plan, Vision(), lambda store: [])
        self.assertIsNone(r.error)
        self.assertEqual(len(r.built), 1)
        self.assertIn('INLINE <svg>', r.built[0])
        self.assertIn('ללא גלוטן לכל הטעמים חוץ מקרמל מלוח', r.built[0])
        self.assertEqual([b['label'] for b in r.final['evidence_json']['capabilities']['badge_icons']][0], 'טבעוני ללימון-נענע ולתות')

    def test_a_secondary_mismatch_on_the_worker_path_builds_and_says_what_was_left_out(self):
        plan = plan_of((HERO_RID, 'hero/brand visual', MAIN), (ICON_RID, 'product icon', BADGE))
        r = run_worker(plan, Vision(wrong={BADGE}), lambda store: [(HERO_RID, 'VERIFIED', [png(64, 36, 1)]),
                                                                   (ICON_RID, 'VERIFIED', [png(32, 32, 2)])])
        self.assertIsNone(r.error)
        self.assertEqual(len(r.built), 1)                                        # the build went on to code
        rows = r.final['evidence_json']['capabilities']['image_match']
        self.assertEqual([(x['status'], x.get('left_out')) for x in rows], [('MATCH', None), ('DROPPED', True)])
        self.assertFalse(r.final.get('error_code'))                              # not failed


# --------------------------------------------------------------------------- the customer is told, in plain Hebrew

NODE = shutil.which('node')


class TheCustomerIsToldWhatWasLeftOut(unittest.TestCase):
    def test_the_evidence_panel_names_the_picture_in_plain_hebrew(self):
        self.assertTrue(NODE, 'node is required to execute app.js')
        src = (ROOT / 'omni_prod' / 'assets' / 'app.js').read_text(encoding='utf-8')
        fn = '\n'.join(re.search(rf'^function {n}\(.*?^\}}', src, re.S | re.M).group(0)
                        for n in ('leftOutImageLines', 'leftOutImageRows'))
        he = {k: re.search(rf"{k}:'([^']*)'", src).group(1) for k in ('imagesLeftOut', 'imageLeftOutPre', 'imageLeftOutPost')}
        script = ('const h=(tag,a,...k)=>({tag,a,k:k.flat()});const T=%s;const t=k=>T[k];%s\n'
                  'const ev={capabilities:{image_match:[{status:"MATCH",subject:"x"},'
                  '{status:"DROPPED",left_out:true,subject:%s},{status:"DROPPED",subject:"y"}]}};'
                  'console.log(JSON.stringify([leftOutImageRows(ev),leftOutImageRows({})]));'
                  % (json.dumps(he, ensure_ascii=False), fn, json.dumps(BADGE, ensure_ascii=False)))
        out = subprocess.run([NODE, '-e', script], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        shown, empty = json.loads(out.stdout)
        self.assertEqual(empty, [])
        text = json.dumps(shown, ensure_ascii=False)
        self.assertIn('לא הצלחנו להכין תמונה שמתאימה ל\\"' + BADGE + '\\"', text)
        self.assertIn('ולכן בנינו את האתר בלעדיה', text)
        self.assertNotIn('"y"', text)                                            # only a picture that was left out


# --------------------------------------------------------------------------- review of 800fd24 (REQUEST_CHANGES)

class AnIconInTheSentenceOfTheProductIsTheProductsIcon(unittest.TestCase):
    """Reviewer finding 1: "אייקון עגול לאתר", "אייקון בצורת כוכב לאפליקציה", "אייקון לחנות" were ICON on main and became
    badges on the branch (the qualifier had to follow the icon word directly). Any words may stand between them."""

    def test_a_word_between_the_icon_and_the_product_does_not_make_it_a_badge(self):
        for text in ('אייקון עגול לאתר', 'אייקון בצורת כוכב לאפליקציה', 'אייקון לחנות', 'אייקון קטן וחמוד בצבעי פסטל לחנות שלי',
                     'אייקונים לאתר', 'אני רוצה אייקון מעוגל עם עלה בשביל המותג', 'a round icon for the shop',
                     'Add a company icon.', 'site icon in warm colours', 'an icon in the shape of a star for our app'):
            with self.subTest(text=text):
                self.assertTrue(B.icon_kit_asked(text))
                self.assertEqual(kinds(f'בקשה: {text}'), [])                      # the logo kit's icon: nothing is generated
                self.assertFalse(B.icon_from_logo(f'בקשה: {text}')['generated'])

    def test_a_badge_label_beside_the_icon_stays_a_badge_even_in_a_sentence_about_the_site(self):
        for text in ('אתר לגלידריה, אייקון טבעוני ללימון', 'באתר יהיה אייקון ללא גלוטן', 'the shop has a vegan icon'):
            with self.subTest(text=text):
                self.assertFalse(B.icon_kit_asked(text))
                self.assertEqual(kinds(text), [])

    def test_the_contract_is_ready_for_every_one_of_them(self):
        from omni_prod.build_contract import BuildContractStatus
        for text in ('אייקון עגול לאתר', 'אייקון לחנות', 'Add a company icon.', 'site icon in warm colours'):
            with self.subTest(text=text):
                contract = ProductArchitect().compile(f'{CAFE} {text}', project_id='prj_i', contract_version=1)
                self.assertEqual(contract.status, BuildContractStatus.READY)      # was NEEDS_CLARIFICATION (English)
                self.assertEqual([r for r in contract.capability_plan.requirements if r.key == G.IMAGE_CAPABILITY], [])


class TheNits(unittest.TestCase):
    def test_the_plural_icons_is_a_badge_word_too(self):
        self.assertEqual([b['label'] for b in B.badges('אייקונים כשרים. אייקונים של חיפוש וסל')], ['כשרים', 'חיפוש וסל'])
        self.assertFalse(B.icon_kit_asked('אייקונים כשרים'))

    def test_two_badges_in_one_sentence_are_two_badges(self):
        found = B.badges('אייקון כשר ואייקון חריף')
        self.assertEqual([(b['label'], b['glyph']) for b in found],
                         [('כשר', 'a circle with a check mark'), ('חריף', 'a chili pepper')])

    def test_a_word_that_merely_contains_logo_is_not_a_logo(self):
        for text in ('a logout button', 'analogous colours', 'ecologous', 'the catalogue'):
            with self.subTest(text=text):
                self.assertFalse(B.logo_asked(text))
                self.assertEqual(kinds(f'אתר. {text}'), [])
        for text in ('make a logo', 'הלוגו שלנו', 'לוגו כחול', 'our mascot', 'branding'):
            with self.subTest(text=text):
                self.assertTrue(B.logo_asked(text))

    def test_a_second_take_of_the_main_picture_is_secondary(self):
        plan = plan_of((HERO_RID, 'hero/brand visual', MAIN), (HERO_RID + '-2', 'hero/brand visual', 'קערה שנייה'))
        self.assertEqual(G._main_ids(plan), {HERO_RID})
        _, core = install(plan, Vision(wrong={'קערה שנייה'}))                        # a mismatch of the 2nd take: not fatal
        self.assertEqual([v['status'] for v in core.image_match], ['MATCH', 'DROPPED'])

    def test_the_budget_limit_is_never_an_image_verdict(self):
        from omni_prod.build_control import BuildDeadline
        from omni_prod.intake.budget import LimitReached
        from omni_prod.model_policy import ModelPolicyViolation

        def refusing(exc):
            class Gateway:
                def complete_json(self, **kw):
                    raise exc
            return Gateway()
        img = SimpleNamespace(requirement_id='cap-x', sha256='0', data=png(8, 8), alt='a', purpose='p')
        # the real limits of a build: the intake budget, the model policy's two ('external model budget exceeded',
        # 'external call limit exceeded', model_policy.py) and the build's time limit (build_control.BuildDeadline)
        for exc in (LimitReached('call limit'), ModelPolicyViolation('external model budget exceeded'),
                    ModelPolicyViolation('external call limit exceeded'), BuildDeadline('time')):
            for check in (M.check_optional, M.check_secondary):
                with self.subTest(check=check.__name__, exc=str(exc)):
                    with self.assertRaises(type(exc)):
                        check(refusing(exc), [img], {'cap-x': 'subject'})


class ASecondaryPictureIsNeverLeftOutInSilence(unittest.TestCase):
    """Reviewer finding 3: no subject came back DROPPED with the reason "the customer did not ask" and no subject for the
    screen to show; a mismatch with an empty `shows` was classified as not checked."""

    def test_a_secondary_picture_without_a_subject_is_named_by_its_alt_with_the_true_reason(self):
        plan = plan_of((HERO_RID, 'hero/brand visual', MAIN), ('cap-media-image-generate-item-1', ITEM_PURPOSE, ''))
        _, core = install(plan, Vision())
        (row,) = [v for v in core.image_match if v.get('left_out')]
        self.assertTrue(row['subject'].strip())
        self.assertEqual((row['why'], row['required']), ('no_subject', True))
        self.assertNotIn('did not ask', row['reason'])
        self.assertIn('cannot be checked', row['reason'])

    def test_a_mismatch_with_an_empty_shows_is_a_mismatch(self):
        class Silent:
            def complete_json(self, **kw):
                return {'matches': False, 'shows': '', 'reason': ''}
        img = SimpleNamespace(requirement_id='cap-x', sha256='0', data=png(8, 8), alt='a', purpose='p')
        _, (row,) = M.check_secondary(Silent(), [img], {'cap-x': 'subject'})
        self.assertEqual(row['why'], 'mismatch')

    def test_a_check_that_cannot_run_is_not_checked(self):
        class Down:
            def complete_json(self, **kw):
                raise RuntimeError('no route')
        img = SimpleNamespace(requirement_id='cap-x', sha256='0', data=png(8, 8), alt='a', purpose='p')
        _, (row,) = M.check_secondary(Down(), [img], {'cap-x': 'subject'})
        self.assertEqual(row['why'], 'not_checked')


class TheLeftOutLineIsWired(unittest.TestCase):
    """Reviewer finding 4: removing the call from renderEvidence survived. The functions run under node; the evidence
    panel and the ready message are the two places the customer reads it."""
    SRC = (ROOT / 'omni_prod' / 'assets' / 'app.js').read_text(encoding='utf-8')
    EV = {'gates': {}, 'capabilities': {'image_match': [{'status': 'DROPPED', 'left_out': True, 'subject': BADGE}]}}

    @staticmethod
    def fn(src, name):
        return re.search(rf'^(?:async )?function {name}\(.*?^\}}', src, re.S | re.M).group(0)

    def test_the_evidence_panel_shows_the_line_when_it_renders(self):
        self.assertTrue(NODE)
        src = self.SRC
        he = {k: re.search(rf"{k}:'([^']*)'", src).group(1) for k in ('imagesLeftOut', 'imageLeftOutPre', 'imageLeftOutPost')}
        names = ('leftOutImageLines', 'leftOutImageRows', 'renderEvidence')
        body = '\n'.join(self.fn(src, n) for n in names)
        script = ('const h=(tag,a,...k)=>({tag,a,k:k.flat()});const T=%s;const t=k=>k==="repairs"?(()=>""):(T[k]||k);'
                  'const isTerminal=()=>true;const gateLabel=k=>k;const gateMark=()=>"";const contentUsageRows=()=>[];'
                  'const legalQuestionsRows=()=>[];const panel={hidden:true};const body={kids:null,replaceChildren(...k){this.kids=k}};'
                  'const $=id=>id==="evidencePanel"?panel:body;const S={build:{status:"ready",evidence:%s,repair_rounds:0}};'
                  '%s\nrenderEvidence();console.log(JSON.stringify(body.kids));'
                  % (json.dumps(he, ensure_ascii=False), json.dumps(self.EV, ensure_ascii=False), body))
        out = subprocess.run([NODE, '-e', script], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn('ולכן בנינו את האתר בלעדיה', out.stdout)
        self.assertIn(BADGE, out.stdout)

    def test_the_ready_message_of_the_build_shows_the_line(self):
        body = self.fn(self.SRC, 'renderTrack')
        ready = body[body.index("if (status === 'ready')"):body.index("else if (status === 'cancelled')")]
        self.assertIn('leftOutImageLines(b.evidence)', ready)
        self.assertIn('msg.append', ready)


class TheTermsAreWholeWordsAndJudgedWhereTheyStand(unittest.TestCase):
    """Re-review of a104bfc: 'icon' matched inside 'iconic', 'Silicon' and 'favicon', and the badge test looked at a LATER
    icon word of the sentence instead of the term's own."""

    def test_an_icon_term_is_a_whole_word(self):
        for text in ('an iconic look for the shop', 'Silicon valley shop'):
            with self.subTest(text=text):
                self.assertIsNone(G.describe(text, 'product icon'))

    def test_a_favicon_beside_a_vegan_icon_is_the_logo_kit_and_a_badge_and_the_contract_is_ready(self):
        from omni_prod.build_contract import BuildContractStatus
        text = 'Add a favicon and a vegan icon'
        self.assertTrue(B.icon_kit_asked(text))
        self.assertIsNone(G.describe(text, 'product icon'))                              # no icon word is a logo's subject
        contract = ProductArchitect().compile(f'{CAFE} {text}', project_id='prj_f', contract_version=1)
        self.assertEqual(contract.status, BuildContractStatus.READY)
        self.assertEqual([r for r in contract.capability_plan.requirements if r.key == G.IMAGE_CAPABILITY], [])
        self.assertEqual([b['label'] for b in B.badges(text)], ['vegan'])                # the label is BEFORE the icon word

    def test_a_label_inside_a_product_noun_is_not_the_icons_label(self):
        for text in ('אייקון לחנות סוכריות', 'אייקון לחנות חלב ודבש'):
            with self.subTest(text=text):
                self.assertTrue(B.icon_kit_asked(text))
                self.assertEqual(B.badges(text), [])

    def test_the_label_window_ends_at_the_next_icon_word(self):
        text = 'אייקון לאתר, ואייקון טבעוני לתות'
        self.assertTrue(B.icon_kit_asked(text))                                       # the first icon is the site's
        self.assertEqual([b['label'] for b in B.badges(text)], ['טבעוני לתות'])           # the second one is a badge
        # no product word in the first clause: the neighbouring clause's label does not make it a badge
        crossing = 'אייקון עגול ואייקון טבעוני לאתר'
        self.assertTrue(B.icon_kit_asked(crossing))
        self.assertEqual([b['label'] for b in B.badges(crossing)], ['טבעוני לאתר'])


class AReplayedCheckpointStillPairsItsQuestions(unittest.TestCase):
    """Re-review N4: a picture the check named itself (no subject recorded) asked no question, so its row must not shift the
    pairing of the others (build_checkpoint.ReplayVision pairs the questions with the answered rows in order)."""

    def test_a_named_by_row_is_not_an_answered_question(self):
        from omni_prod.build_checkpoint import ReplayVision
        questions = [{'subject': MAIN, 'sha256': 'a'}, {'subject': 'פיסטוק', 'sha256': 'b'}]
        rows = [{'subject': MAIN, 'status': 'MATCH', 'shows': MAIN, 'reason': ''},
                {'requirement_id': 'cap-x', 'subject': 'תמונה', 'status': 'DROPPED', 'left_out': True,
                 'named_by': 'alt_or_purpose', 'why': 'no_subject'},
                {'subject': 'פיסטוק', 'status': 'MATCH', 'shows': 'פיסטוק', 'reason': ''}]
        replay = ReplayVision(rows, questions)
        self.assertEqual(len(replay.pairs), 2)
        self.assertEqual([v['subject'] for _, v in replay.pairs], [MAIN, 'פיסטוק'])


class TheOwnersDecisionOnTheWordIcon(unittest.TestCase):
    """2026-11-30, chat: a plain "אייקון" (or "אייקון ל<business>") is the app-style icon of the logo kit, derived from the
    business logo; it is not a generated picture and not a badge. Until claude/brand-logo is merged the build marks where
    it comes from and generates nothing."""

    def test_a_plain_icon_is_served_from_the_logo_kit_and_plans_no_picture(self):
        for text in ('אייקון', 'אייקון.', 'אייקון לעסק', 'אייקון לאתר', 'הוסיפו אייקון', 'an icon', 'favicon'):
            with self.subTest(text=text):
                full = f'{CAFE} {text}'
                self.assertEqual(kinds(full), [])
                self.assertEqual(B.badges(full), [])
                self.assertIn(B.icon_from_logo(full)['status'], ('awaiting_brand_logo_capability', 'from_uploaded_logo'))
                from omni_prod.build_contract import BuildContractStatus
                contract = ProductArchitect().compile(full, project_id='prj_k', contract_version=1)
                self.assertEqual(contract.status, BuildContractStatus.READY)
                self.assertEqual([r for r in contract.capability_plan.requirements if r.key == G.IMAGE_CAPABILITY], [])

    def test_the_source_is_the_uploaded_logo_when_there_is_one_else_the_brand_logo_capability(self):
        plain = B.icon_from_logo('אייקון')
        self.assertEqual((plain['source'], plain['status'], plain['generated']), ('brand_logo', 'awaiting_brand_logo_capability', False))
        uploaded = B.icon_from_logo('אייקון\nUploaded logo attachment: att_' + 'a' * 32 + '; sha256=' + 'b' * 64 + '.')
        self.assertEqual((uploaded['source'], uploaded['status'], uploaded['generated']), ('uploaded_logo', 'from_uploaded_logo', False))
        self.assertIsNone(B.icon_from_logo('אתר לחנות'))

    def test_a_dietary_or_attribute_label_makes_it_a_badge_not_the_kit_icon(self):
        for text in ('אייקון טבעוני', 'אייקון ללא גלוטן', 'אייקון חריף', 'אייקון כשר'):
            with self.subTest(text=text):
                self.assertIsNone(B.icon_from_logo(text))
                self.assertEqual(len(B.badges(text)), 1)

    def test_a_logo_beside_an_icon_still_generates_the_logo_only(self):
        from omni_prod.build_contract import BuildContractStatus
        text = 'הוסיפו אייקון ולוגו כחול'
        self.assertEqual(kinds(f'{CAFE} {text}'), [AssetKind.ICON])                      # the LOGO is generated, once
        self.assertEqual(G.describe(text, 'product icon'), 'לוגו כחול')                  # from its own clause, not the icon's
        self.assertIsNotNone(B.icon_from_logo(text))                                      # and the icon is the kit's
        contract = ProductArchitect().compile(f'{CAFE} {text}', project_id='prj_l', contract_version=1)
        self.assertEqual(contract.status, BuildContractStatus.READY)
        self.assertEqual(len([r for r in contract.capability_plan.requirements if r.key == G.IMAGE_CAPABILITY]), 1)

    def test_the_prompt_tells_the_code_generator_to_use_the_logo_and_draw_nothing(self):
        prompt, badges, icon, platforms = B.install('אייקון')
        self.assertIn('App icon and favicon', prompt)
        self.assertIn('Do NOT generate, draw or invent another picture', prompt)
        self.assertEqual((badges, icon['generated']), ([], False))

    def test_on_the_worker_path_the_build_carries_the_instruction_and_says_where_the_icon_comes_from(self):
        request = f'{CAFE} אייקון'
        plan = ProductArchitect().compile(request, project_id='prj_w', contract_version=1).capability_plan
        r = run_worker(plan, Vision(), lambda store: [], request=request)
        self.assertIsNone(r.error)
        self.assertIn('App icon and favicon', r.built[0])
        self.assertEqual(r.final['evidence_json']['capabilities']['icon_from_logo']['status'], 'awaiting_brand_logo_capability')


class TheThirdReview(unittest.TestCase):
    """Round-3 review of 310845b: plurals and compounds of the old terms, the label before the icon word, the customer's line
    about the icon, the word boundaries, and the logo named as a logo."""

    def test_plurals_and_compounds_are_found_as_on_main(self):
        from omni_prod.build_contract import BuildContractStatus
        for phrase in ('banners', 'illustrations', 'posters', 'LOGOS', 'logotype', 'wordmark', 'לוגואים', 'סמלילים'):
            with self.subTest(phrase=phrase):
                contract = ProductArchitect().compile(f'{CAFE} {phrase} בצבעי פסטל', project_id='prj_p', contract_version=1)
                self.assertEqual(contract.status, BuildContractStatus.READY)           # was NEEDS_CLARIFICATION / no image
                images = [r for r in contract.capability_plan.requirements if r.key == G.IMAGE_CAPABILITY]
                self.assertEqual(len(images), 1)
                self.assertIn(phrase, images[0].constraints['subject'])

    def test_the_label_before_the_icon_word_is_the_label(self):
        self.assertEqual([b['label'] for b in B.badges('a vegan icon')], ['vegan'])
        self.assertEqual([b['label'] for b in B.badges('favicon, plus a vegan icon on the menu')], ['vegan'])
        self.assertEqual([b['label'] for b in B.badges('the shop has a spicy icon')], ['spicy'])
        self.assertEqual([b['label'] for b in B.badges('אייקון עגלת קניות')], ['עגלת קניות'])        # no label either side

    def test_the_word_boundaries_of_the_icon_word_are_pinned(self):
        for text in ('iconic cafe', 'an iconic shop', 'Silicon Valley shop', 'Silicon Valley', 'אייקונית חנות'):
            with self.subTest(text=text):
                self.assertFalse(B.icon_kit_asked(text))
                self.assertEqual(B.badges(text), [])
        for text in ('icon', 'the icon.', 'an icon for the shop', 'Icon,'):
            with self.subTest(text=text):
                self.assertTrue(B.icon_kit_asked(text))

    def test_a_left_out_logo_is_called_a_logo(self):
        plan = plan_of((HERO_RID, 'product icon', 'לוגו כחול'))
        _, core = install(plan, Vision(wrong={'לוגו כחול'}))
        (row,) = core.image_match
        self.assertEqual((row['status'], row['picture']), ('DROPPED', 'logo'))
        plan = plan_of((HERO_RID, 'hero/brand visual', MAIN), ('cap-media-image-generate-item-1', ITEM_PURPOSE, 'פיסטוק'))
        _, core = install(plan, Vision(wrong={'פיסטוק'}))
        self.assertEqual([v['picture'] for v in core.image_match if v.get('left_out')], ['picture'])

    def test_the_customers_lines_run_under_node(self):
        self.assertTrue(NODE)
        src = TheLeftOutLineIsWired.SRC
        keys = ('iconFromUploadedLogo', 'iconFromBrandLogo', 'imageLeftOutPre', 'imageLeftOutPost', 'logoLeftOutPre', 'logoLeftOutPost')
        he = {k: re.search(rf"{k}:'([^']*)'", src).group(1) for k in keys}
        body = '\n'.join(TheLeftOutLineIsWired.fn(src, n) for n in ('leftOutImageLines', 'iconFromLogoLine'))
        script = ('const T=%s;const t=k=>T[k]||k;%s\n'
                  'const cap=(row,rows)=>({capabilities:{icon_from_logo:row,image_match:rows||[]}});'
                  'console.log(JSON.stringify([iconFromLogoLine(cap({status:"from_uploaded_logo",generated:false})),'
                  'iconFromLogoLine(cap({status:"awaiting_brand_logo_capability",generated:false})),'
                  'iconFromLogoLine(cap({status:"awaiting_brand_logo_capability",generated:true})),iconFromLogoLine({}),'
                  'leftOutImageLines(cap(null,[{left_out:true,subject:"לוגו כחול",picture:"logo"},'
                  '{left_out:true,subject:"פיסטוק",picture:"picture"}]))]));' % (json.dumps(he, ensure_ascii=False), body))
        out = subprocess.run([NODE, '-e', script], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        uploaded, pending, generated, none, left = json.loads(out.stdout)
        self.assertIn('מהלוגו שהעליתם', uploaded)
        self.assertIn('הלוגו עוד לא מוכן', pending)
        self.assertEqual((generated, none), ('', ''))
        self.assertIn('לא הצלחנו להכין לוגו שמתאים ל"לוגו כחול"', left[0])
        self.assertIn('בלעדיו', left[0])
        self.assertIn('לא הצלחנו להכין תמונה שמתאימה ל"פיסטוק"', left[1])

    def test_the_left_out_line_says_the_real_reason_under_node(self):
        # third review of 7538fca1, SF-C (law 6): over the cap and unjudgeable are not "we could not make it, ask again"
        self.assertTrue(NODE)
        src = TheLeftOutLineIsWired.SRC
        keys = ('imageLeftOutPre', 'imageLeftOutPost', 'logoLeftOutPre', 'logoLeftOutPost', 'imageOverCapPre', 'imageOverCapPost',
                'imageUnjudgeablePre', 'imageUnjudgeablePost')
        he = {k: re.search(rf"{k}:'([^']*)'", src).group(1) for k in keys}
        body = TheLeftOutLineIsWired.fn(src, 'leftOutImageLines')
        rows = [{'left_out': True, 'subject': 'פיסטוק', 'picture': 'dish', 'why': 'over-cap'},
                {'left_out': True, 'subject': 'א', 'picture': 'hero', 'why': 'unjudgeable'},
                {'left_out': True, 'subject': 'קפה', 'picture': 'gallery', 'why': 'mismatch'},
                {'left_out': True, 'subject': 'לחם', 'picture': 'dish', 'why': 'prompt'}]
        script = ('const T=%s;const t=k=>T[k]||k;%s\nconsole.log(JSON.stringify(leftOutImageLines({capabilities:{image_match:%s}})));'
                  % (json.dumps(he, ensure_ascii=False), body, json.dumps(rows, ensure_ascii=False)))
        out = subprocess.run([NODE, '-e', script], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        cap, unjudgeable, mismatch, prompt = json.loads(out.stdout)
        self.assertEqual(cap, 'לא הוספנו תמונה ל"פיסטוק" כי הגענו לתקרה של 50 תמונות באתר.')
        self.assertNotIn('לבקש', cap)                                   # no "ask again": asking again changes nothing
        self.assertIn('לא יצרנו תמונה ל"א" כי אי אפשר לוודא שהיא מתאימה לנושא', unjudgeable)
        self.assertIn('לנסח את הנושא בצורה ברורה יותר בבנייה חדשה', unjudgeable)
        for line in (mismatch, prompt):                                  # a real failure keeps its words
            self.assertIn('לא הצלחנו להכין תמונה שמתאימה ל', line)
            self.assertIn('אפשר לבקש אותה שוב בבנייה חדשה', line)
        # a change request makes no picture and no logo (worker_tasks.execute_modification_job): never promised there, in any language
        for key in ('imageLeftOutPost', 'logoLeftOutPost', 'imageUnjudgeablePost'):
            said = re.findall(rf"""\b{key}: ?(?:'([^']*)'|"([^"]*)")""", src)
            self.assertEqual(len(said), 3, key)                          # he, en, ar
            for (single, double), new_build in zip(said, ('בבנייה חדשה', 'in a new build', 'في بناء جديد')):
                self.assertIn(new_build, single or double)
        for key in ('imageOverCapPre', 'imageOverCapPost', 'imageUnjudgeablePre', 'imageUnjudgeablePost'):
            self.assertEqual(len(re.findall(rf'\b{key}:', src)), 3, key)      # he, en, ar

    def test_the_ready_message_says_where_the_icon_comes_from_in_three_languages(self):
        body = TheLeftOutLineIsWired.fn(TheLeftOutLineIsWired.SRC, 'renderTrack')
        ready = body[body.index("if (status === 'ready')"):body.index("else if (status === 'cancelled')")]
        self.assertIn('iconFromLogoLine(b.evidence)', ready)
        self.assertIn('msg.append', ready)
        for key in ('iconFromUploadedLogo', 'iconFromBrandLogo', 'logoLeftOutPre', 'logoLeftOutPost'):
            self.assertEqual(len(re.findall(rf'\b{key}:', TheLeftOutLineIsWired.SRC)), 3, key)      # he, en, ar


class ThePlatformIconIsTheirOwnReadyMadeIcon(unittest.TestCase):
    """The owner, 2026-11-30: "אייקון וואטסאפ", "facebook icon", ... want the platform's own ready-made icon as a button or a
    link. Never a generated picture, never the business's icon kit, never a text badge."""
    PHRASES = {'אייקון וואטסאפ ליד הטלפון': 'whatsapp', 'facebook icon in the footer': 'facebook', 'אייקון פייסבוק': 'facebook',
               'אייקון וואטסאפ בתחתית האתר': 'whatsapp', 'instagram icon': 'instagram', 'TikTok icon': 'tiktok',
               'אייקון יוטיוב': 'youtube', 'X icon': 'x', 'LinkedIn icon': 'linkedin', 'אייקון טלגרם': 'telegram',
               'אייקון ווייז': 'waze', 'Waze icon': 'waze', 'אייקון גוגל מפות': 'googlemaps', 'google maps icon': 'googlemaps'}

    def test_a_platform_icon_is_none_of_the_other_three(self):
        from omni_prod.build_contract import BuildContractStatus
        for phrase, slug in self.PHRASES.items():
            with self.subTest(phrase=phrase):
                full = f'{CAFE} {phrase}'
                self.assertEqual([p['platform'] for p in B.platform_icons(full)], [slug])
                self.assertEqual(kinds(full), [])                                   # never a generated picture
                self.assertFalse(B.icon_kit_asked(full))                            # never the business's icon kit
                self.assertEqual(B.badges(full), [])                                # never a text badge
                self.assertIsNone(B.icon_from_logo(full))
                contract = ProductArchitect().compile(full, project_id='prj_pl', contract_version=1)
                self.assertEqual(contract.status, BuildContractStatus.READY)
                self.assertEqual([r for r in contract.capability_plan.requirements if r.key == G.IMAGE_CAPABILITY], [])

    def test_a_platform_icon_beside_a_vegan_icon_is_a_link_and_a_badge(self):
        for text, slug, label in (('אייקון וואטסאפ ליד הטלפון ואייקון טבעוני', 'whatsapp', 'טבעוני'),
                                  ('a facebook icon and a vegan icon', 'facebook', 'vegan'),
                                  ('אייקון טבעוני ללימון-נענע. אייקון אינסטגרם', 'instagram', 'טבעוני ללימון-נענע')):
            with self.subTest(text=text):
                self.assertEqual([p['platform'] for p in B.platform_icons(text)], [slug])
                self.assertEqual([b['label'] for b in B.badges(text)], [label])
                self.assertFalse(B.icon_kit_asked(text))
                self.assertEqual(kinds(f'{CAFE} {text}'), [])

    def test_the_code_generator_is_told_to_make_an_accessible_link_button_from_the_platforms_own_glyph(self):
        prompt, badges, icon, platforms = B.install('אייקון וואטסאפ ליד הטלפון. a facebook icon in the footer')
        for words in ('Simple Icons', 'slug "whatsapp"', 'slug "facebook"', 'aria-label="<platform name>"', 'never an invented one',
                      'Never a generated picture', "never the business's own icon", 'never a text badge', 'only to link to them'):
            self.assertIn(words, prompt)
        self.assertEqual([p['platform'] for p in platforms], ['whatsapp', 'facebook'])
        self.assertEqual((badges, icon), ([], None))

    def test_the_rights_source_says_whose_the_trademarks_are(self):
        legal = json.loads((ROOT / 'omni_prod' / 'rights_sources.json').read_text(encoding='utf-8'))['sources']['authored_svg']['legal_review']
        for words in ('Simple Icons', 'CC0', "the trademarks remain the platforms' own", 'only to link to them'):
            self.assertIn(words, legal)

    def test_on_the_worker_path_the_evidence_records_the_platform_icon(self):
        request = f'{CAFE} אייקון וואטסאפ ליד הטלפון'
        plan = ProductArchitect().compile(request, project_id='prj_wp', contract_version=1).capability_plan
        r = run_worker(plan, Vision(), lambda store: [], request=request)
        self.assertIsNone(r.error)
        self.assertIn('platform "WhatsApp"', r.built[0])
        (row,) = r.final['evidence_json']['capabilities']['platform_icons']
        self.assertEqual((row['platform'], row['name'], row['source']), ('whatsapp', 'WhatsApp', 'simple-icons'))


if __name__ == '__main__':
    unittest.main()
