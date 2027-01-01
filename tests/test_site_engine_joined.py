"""The website engine joined, on one request (docs/design/site-engine.md, stage 1): the conversation, the approval card, the
approval, the director's brief /2, the pictures, the page writer, the gate, the look and the stored version.

The real supervisor, the real worker job, the real gate chain in a real Chromium through the local sandbox, the real site_art and
the real Google provider with its journal. The only doubles are the model provider's answers (both sides) and the HTTP
transport of the image provider. The writer is scripted, and it knows only what it was told: it takes every picture's id and
address from its own request. No paid call, no network.
"""
from __future__ import annotations

import base64
import copy
import io
import json
import os
import re
import sys
import tempfile
import unittest
import urllib.error
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))

import test_led_conversation as L  # noqa: E402
import test_site_reading as S  # noqa: E402

from omni_prod import discovery as d, worker_tasks as W  # noqa: E402
from omni_prod import build_announcement as BA
from omni_prod.memory_adapters import MemoryArtifactStore  # noqa: E402
from omni_prod.pricing import OWNER_ACCOUNT_ID  # noqa: E402
from omni_prod.providers import image_provider as IP  # noqa: E402
from omni_prod.repository_assets import file_bytes  # noqa: E402
from omni_prod.site_content import art_director as AD  # noqa: E402
from omni_prod.site_content import crew_review as CR  # noqa: E402
from omni_prod.site_content import crew_stage as CS  # noqa: E402
from omni_prod.site_content import design_brief as DB  # noqa: E402
from omni_prod.site_content import estimate as E  # noqa: E402
from omni_prod.site_content import full_page as FP  # noqa: E402
from omni_prod.site_content import free_page_skills as FPK  # noqa: E402
from omni_prod.site_content.agents import SiteRenderDefect  # noqa: E402
from omni_prod.site_content import reading as SR  # noqa: E402
from tests import test_site_content_engine as CE  # noqa: E402
from tests import test_site_full_page as F  # noqa: E402
from tests.test_site_art import Durable  # noqa: E402
from tests.test_site_art_plan import ENV as ART_ENV  # noqa: E402

REQUEST = F.SAMPLE_PROMPT.strip()
_local_urlopen = CE.local_urlopen
ENGINE = {k: ART_ENV[k] for k in ('OMNI_SITE_ART', 'OMNI_GOOGLE_IMAGE_MAXIMUM_USD', 'OMNI_GOOGLE_IMAGE_PRICE_SOURCE', 'GEMINI_API_KEY',
                                  'OMNI_GOOGLE_IMAGE_MODEL', 'OMNI_GOOGLE_IMAGE_COMMERCIAL_USE', 'OMNI_ZERO_COST_MODE',
                                  'OMNI_ALLOW_EXTERNAL_FALLBACK')}
SECTIONS = [('top', 'הפתיח'), ('boat', 'מהסירה'), ('grill', 'על הפחמים'), ('evening', 'ערב על המזח'), ('come', 'להגיע')]
LAYOUTS = ('one picture across the whole width with the name set low on it', 'a narrow column of text beside a tall picture that runs off the edge',
           'a list of dishes with prices, the picture of the dish beside it', 'two tall pictures and one wide, no text between them',
           'one short line of address in large type and the form under it')
SEEN = ['על הפחמים', 'ערב על המזח', 'דניס שלם על הפחמים']       # words of the page, as the look quotes them
SIZES = {'16:9': (1376, 768), '4:3': (1200, 896), '1:1': (1024, 1024), '3:4': (896, 1200)}
WIDE = (2752, 1536)


def plan() -> list:
    """21 entries: the logo and 20 pictures, each at a section of the page."""
    rows = [('hero', 'hero', 'a wooden pier in Jaffa at dusk with laid tables facing the water', '16:9', 'top', 'יושבים על המזח'),
            ('logo', 'symbol', 'a small fishing boat over two waves', '1:1', 'header', 'מסעדת דגים'),
            ('catch', 'story', 'crates of fish lifted off a fishing boat', '4:3', 'boat', 'מסירות הדייג של יפו'),
            ('coals', 'picture', 'glowing charcoal under an iron grate', '4:3', 'boat', 'הגריל עובד על פחמים')]
    for ident, subject, quote in (('dish-bream', 'a whole bream searing on charcoal', 'דניס שלם על הפחמים'),
                                  ('dish-mullet', 'small fried red mullets with lemon', 'ברבוניות מטוגנות'),
                                  ('dish-bass', 'a sea bass fillet on green herbs', 'פילה לברק על עשבים'),
                                  ('dish-squid', 'calamari rings on a flat grill', 'קלמארי על הפלנצ׳ה'),
                                  ('dish-soup', 'a red fish soup in an iron pot', 'מרק דגים של הבית')):
        rows.append((ident, 'picture', subject, '4:3', 'grill', quote))
    scenes = ('a sunset over the water beside a laid table', 'lamps hanging on ropes over a pier', 'plates of fish and bread from above',
              'coiled ropes on weathered planks', 'fishing nets drying on a stone quay', 'an old brass lantern on a white wall',
              'a lemon cut on a wooden board', 'a blue wooden door by the harbour', 'sea salt in small clay bowls', 'a folded blue cloth by a plate',
              'a wooden oar leaning on a wall', 'the sea surface at sunrise')
    for k, subject in enumerate(scenes):
        rows.append((f'evening-{k + 1}', 'picture', subject, ('4:3', '1:1', '3:4')[k % 3], 'evening', 'מול המים'))
    return [{'id': i, 'kind': 'logo' if role == 'symbol' else 'image', 'role': role, 'subject': subject, 'alt': 'תמונה מהמזח של נוגה',
             'quote': quote, 'ratio': ratio, 'place': f'home/{section}', 'must': role in ('hero', 'symbol')}
            for i, role, subject, ratio, section, quote in rows]


def brief() -> dict:
    return {'schema': DB.SCHEMA2,
            'idea': 'העמוד הוא ערב על המזח ביפו: מהסירה אל הפחמים ואל השולחן שמול המים, כי שם הדגים נבחרים',
            'quote': 'הדגים מגיעים כל בוקר מסירות הדייג של יפו', 'direction': 'warm',
            'palette': {'primary': '#0a3a46', 'accent': '#b23c1c', 'background': '#f4efe3', 'ink': '#10201f'},
            'fonts': {'display': 'Frank Ruhl Libre', 'body': 'Assistant'},
            'pages': [{'id': 'home', 'job': 'המבקר רואה את המזח ומזמין שולחן בוואטסאפ',
                       'sections': [{'id': i, 'name': n, 'job': f'המבקר מבין את {n} תוך שנייה'} for i, n in SECTIONS]}],
            'navigation': {'kind': 'side', 'items': [{'label': 'מהסירה', 'to': 'boat'}, {'label': 'על הפחמים', 'to': 'grill'}],
                           'why': 'תפריט צדדי משאיר את התמונות על כל הרוחב ומוביל ישר למנות'},
            'motion': {'intent': 'כל מנה מביאה את התמונה שלה כשקוראים עליה',
                       'moments': [{'where': 'grill', 'what': 'תמונת המנה מתחלפת עם הקריאה'}]},
            'first_screen': 'The laid pier fills the whole width and runs off both edges; the name stands large and low at the start side, the button under it',
            'composition': [{'where': i, 'layout': how} for (i, _), how in zip(SECTIONS, LAYOUTS)],
            'type_scale': {'headline': [40, 72], 'heading': [24, 40], 'body': [16, 16], 'small': [14, 14]},
            'components': [{'id': 'reserve', 'name': 'מגירת הזמנה', 'job': 'שליחת בקשה לשולחן בוואטסאפ', 'binds': 'contact_whatsapp'}],
            'art_direction': 'warm evening photography on a stone pier, low golden sun from the side, 35mm lens, deep sea and sand grading',
            'assets': plan(),
            'signature': 'פס אלמוג דק מתחת לכל כותרת של אזור', 'voice': 'דייגים מיפו שמדברים קצר וחם ובלי מליצות',
            'not': ['לא תפריט של רשת מזון מהיר', 'לא תמונות של שפים זרים']}


class Picture:
    """urlopen of the image provider (its only double): a flat picture of the size asked, labelled as fake, one tone per prompt."""

    def __init__(self):
        self.bodies = []

    def __call__(self, req, **kw):
        from PIL import Image, ImageDraw
        body = json.loads(req.data)
        self.bodies.append(body)
        Model.log.append({'role': 'picture'})
        config = body['generationConfig']['imageConfig']
        size = WIDE if config['imageSize'] == '2K' else SIZES[config['aspectRatio']]
        n = len(self.bodies)
        if 'two waves' in json.dumps(body):            # the logo: a dark mark on white, as a symbol arrives
            image = Image.new('RGB', size, (255, 255, 255))
            ImageDraw.Draw(image).ellipse([size[0] // 4, size[1] // 4, size[0] * 3 // 4, size[1] * 3 // 4], fill=(10, 58, 70))
            return self.answer(image)
        image = Image.new('RGB', size, (40 + 37 * n % 160, 60 + 53 * n % 150, 70 + 71 * n % 150))
        draw = ImageDraw.Draw(image)
        for k in range(0, size[0], 160):
            draw.line([(k, 0), (k + size[1] // 2, size[1])], fill=(245, 240, 225), width=6)
        draw.rectangle([size[0] // 8, size[1] // 2 - 60, size[0] * 7 // 8, size[1] // 2 + 60], fill=(20, 30, 40))
        draw.text((size[0] // 8 + 30, size[1] // 2 - 10), f'FAKE PICTURE {n} (test double)', fill=(255, 255, 255))
        return self.answer(image)

    def answer(self, image):
        out = io.BytesIO()
        image.save(out, 'PNG')
        return io.BytesIO(json.dumps({'candidates': [{'content': {'parts': [{'inlineData': {
            'mimeType': 'image/png', 'data': base64.b64encode(out.getvalue()).decode()}}]}}]}).encode())


def told(user: str) -> tuple[list, list]:
    """(the rows of SITE-ASSETS, the `id = address` pairs of the page rules) in the writer's own request."""
    def strings(node):
        if isinstance(node, str):
            yield node
        elif isinstance(node, dict):
            for value in node.values():
                yield from strings(value)
        elif isinstance(node, list):
            for value in node:
                yield from strings(value)
    try:
        texts = list(strings(json.loads(user)))
    except ValueError:
        decoder, texts = json.JSONDecoder(), [user]
        for at in (m.start() for m in re.finditer(r'\{', user)):
            try:
                texts += list(strings(decoder.raw_decode(user[at:])[0]))
                break
            except ValueError:
                continue
    rows, pairs = [], []
    for text in texts:
        if 'The pictures of this page, already made (JSON)' in text:
            rows = json.JSONDecoder().raw_decode(text[text.index('\n[') + 1:])[0]
        pairs += re.findall(r'([\w-]+) = (148ai-asset://image/\d+|assets/[\w./-]+) \(', text)
    return rows, pairs


def page_from(user: str) -> str:
    """The hand-written sample page with every labelled box replaced by the picture the writer was told about."""
    rows, pairs = told(user)
    at = {r['id']: r for r in rows}
    ruled = dict(pairs)
    assert at and ruled and {i: r['src'] for i, r in at.items()} == ruled, (sorted(at), ruled)   # ONE address, said once and the same

    def img(ident):
        r = at[ident]
        lazy = ' loading="lazy"' if r['loading'] == 'lazy' else ''
        return f'<img data-148-asset="{ident}" src="{r["src"]}" alt="{r["alt"]}" width="{r["width"]}" height="{r["height"]}"{lazy}>'

    primary = set(re.findall(r'--color-primary[\\]?"?\s*:\s*[\\]?"?(#[0-9a-fA-F]{6})', user))     # the contract colour it was told
    assert len(primary) == 1, primary
    page = F.SAMPLE.replace('--color-primary: #0a3a46;', f'--color-primary: {primary.pop()};')
    slots = re.compile(r'<div class="(slot[^"]*)" data-148-asset="([\w-]+)"><b>[^<]*</b></div>')
    named = {'evening-sunset': 'evening-1', 'evening-lamps': 'evening-2', 'evening-table': 'evening-3'}
    page = slots.sub(lambda m: f'<div class="{m.group(1)}">{img(named.get(m.group(2), m.group(2)))}</div>', page)
    more = ''.join(f'<li><div class="slot">{img(f"evening-{k}")}</div></li>' for k in range(4, 13))
    page = page.replace('  </ul>\n</section>\n</main>', f'  {more}</ul>\n</section>\n</main>')
    assert 'logo' not in at, 'a generated emblem must not be offered to the page writer'          # 2026-12-30: the name alone
    page = page.replace('<a class="mark" href="#top" data-148-asset="logo">לוגו<br>המסעדה</a>', '')
    page = page.replace('</style>', '.slot img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}\n'
                        '.mark img{width:100%;height:auto}\n.name img{width:40px;height:40px;margin-inline-end:8px}\n</style>')
    page = page.replace('תמונת Google', 'תמונה')
    return page


class Model(F.Provider):
    """The model provider of the worker (its only double)."""
    log: list = []

    def complete_json(self, **kw):
        if kw['system'] == AD.SITE_SYSTEM:
            Model.log.append({'role': 'art_director', 'user': kw['user']})
            answer = copy.deepcopy(brief())
            answer['palette'].update(json.loads(kw['user']).get('locked_colours') or {})
            return answer
        if kw['system'] == FPK.writer_prompt():          # the free page's own writer, never the general generator
            Model.log.append({'role': 'generator', 'user': kw['user']})
            return {'files': [{'path': 'public/index.html', 'content': page_from(kw['user'])}]}
        answer = super().complete_json(**kw)
        Model.log.append(F.Provider.log[-1])
        return answer


def runner_urlopen(req, timeout=None):
    """tests.test_site_content_engine.local_urlopen, writing each file as the real runner does (sandbox_service: file_bytes): a
    carried picture lands as its bytes, never as the text of its envelope."""
    plain = Path.write_text

    def write(target, text, *a, **kw):
        if not text.startswith('148ai-binary:v1;'):
            return plain(target, text, *a, **kw)
        relative = str(target)[str(target).index('/assets/') + 1:] if '/assets/' in str(target) else target.name
        return target.write_bytes(file_bytes(relative, text))
    with mock.patch.object(Path, 'write_text', write):
        return _local_urlopen(req, timeout)


class World:
    def __init__(self):
        self.store, self.journal = MemoryArtifactStore(), Durable()
        Model.log = []
        self.transport = Picture()

    def build(self, prompt: str, **changes):
        """The production worker job on the approved prompt; returns (harness, engine, outcome)."""
        real = IP.build_image_provider

        def provider(env_, journal=None, artifact_store=None, urlopen=None):        # the worker's own journal, wrapper and all
            return real(env_, journal=journal, artifact_store=self.store, urlopen=self.transport)
        review = {'schema': CR.SCHEMA, 'verdict': 'pass', 'scores': {'identity': 8, 'hierarchy': 8, 'not_a_template': 8},
                  'seen': {'desktop': SEEN[:2], 'mobile': SEEN[2:]}, 'findings': []}
        captured = {}
        real_install = CS.install

        def install(engine, **kw):
            captured['engine'] = engine
            return real_install(engine, **kw)
        from tests import test_m3_preview_logic as M3
        store = self.store

        class Harness(M3.BuildHarness):
            def __init__(inner, *a, **kw):
                super().__init__(*a, **kw)
                inner.workspace.storage = store
                captured['harness'] = inner
        outcome, raised = None, None
        F.Provider.log = []
        with mock.patch.object(IP, 'build_image_provider', provider), mock.patch.object(CS, 'install', install), \
                mock.patch.object(IP, 'PostgresSubmissionJournal', lambda pool: self.journal), \
                mock.patch.object(W, '_site_planner_spend', lambda app, build_id, **kw: (0, Decimal('0'))), \
                mock.patch.object(M3, 'BuildHarness', Harness), mock.patch.object(F, 'Provider', Model), \
                mock.patch.object(F, 'PROMPT', prompt), mock.patch.object(CE, 'local_urlopen', runner_urlopen):
            try:
                h, outcome = F.run_worker([None], reviews=[review], **{**ENGINE, **changes})
            except Exception as exc:        # a refusal is the answer some tests want
                raised = exc
        return captured.get('harness'), captured.get('engine'), outcome, raised


def approved():
    """(the card turn, the reply before the build button, the approved build prompt): the real conversation and approval."""
    by_message = {REQUEST: [S.dec('site.pages.several', 'not_required', 'אתר בעמוד אחד')]}

    def script(n, message, led, b):
        out = L.natural(n, message, led, b)
        out['asks_shop'] = out['asks_booking'] = 'not_asked'
        if by_message.get(message):
            out['semantic_decisions'] = by_message[message]
        return out
    turns, sup, _, _ = L.drive([REQUEST, *S.ANSWERS], script, **S.ON)
    card = L.summary_turns(turns)[-1]
    after = L.approve(sup, card, **S.ON)
    return card, after, d.build_prompt(sup.briefs.latest(L.PROJECT).brief)[0]


def setUpModule():
    unittest.enterModuleContext(mock.patch.dict(os.environ, F.NO_WAY_OUT))


@unittest.skipIf(os.environ.get('OMNI_TESTS_NO_BROWSER') == '1', 'NOT_RUN: OMNI_TESTS_NO_BROWSER=1')
@unittest.skipUnless(F.CHROMIUM, 'chromium is not installed')
class TheJoinedPath(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.card, cls.after, cls.prompt = approved()

    def test_from_the_conversation_to_the_stored_version(self):
        rows = S.rows_of(self.card)
        self.assertEqual(rows['מה תקבלו'], 'אתר, עמוד אחד, בלי הזמנות, עם תמונות מקוריות ולוגו')
        self.assertEqual(rows['כמה עמודים'], 'עמוד אחד, כתבתם: "אתר בעמוד אחד"')
        self.assertIn('approve_build', [a['type'] for a in self.after.actions])
        self.assertIn(E.line(E.estimate(), 'he'), self.after.reply)

        world = World()
        h, engine, outcome, raised = world.build(self.prompt)
        self.assertIsNone(raised)
        evidence = h.final['evidence_json']
        route = evidence['site_route']
        self.assertEqual(outcome, 'ready', {k: v for k, v in h.final.items() if k != 'evidence_json'} | {k: evidence.get(k) for k in evidence if k not in ('site_route',)})
        self.assertEqual((route['route'], route['reason'], route['reading']['mechanism']), ('legacy', 'owner_full_page', 'free_page'))
        order = [c['role'] for c in Model.log]
        self.assertEqual(order[0], 'art_director')                                  # no picture before the brief
        self.assertLess(max(i for i, r in enumerate(order) if r == 'picture'), order.index('generator'))
        self.assertLess(order.index('generator'), order.index('reviewer'))
        self.assertEqual(order.count('picture'), len(plan()))
        self.assertEqual(route['full_page']['findings'], [], route['full_page'])
        self.assertEqual(route['full_page']['controls'], {'status': 'RUN', 'findings': 0})
        self.assertEqual(route['crew']['brief']['schema'], DB.SCHEMA2)
        self.assertIsNone(route['crew']['screens'])                                 # the platform's own list names no section
        self.assertEqual(route['crew']['review']['status'], 'passed', route['crew']['review'])
        effects = {r['who']: (r['ran'], r['changed']) for r in route['effects']}
        self.assertEqual((effects['art_director'], effects['picture_plan']), ((True, True), (True, True)), route['effects'])
        self.assertEqual(evidence['asset_plan']['asset_ids'], {'status': 'pass', 'mode': mock.ANY, 'problems': []})

        repo = h.workspace.commit.call_args.kwargs['repository']                    # the stored version
        page = repo['public/index.html']
        self.assertNotIn('148ai-asset://', page)
        record = json.loads(repo['.omni/project.json'])['site']
        self.assertEqual(record['pages'][0]['sections'], [i for i, _ in SECTIONS])
        self.assertEqual(sorted(a['id'] for a in record['assets']), sorted(a['id'] for a in plan() if a['id'] != 'logo'))
        for asset in record['assets']:
            self.assertIn(f'data-148-asset="{asset["id"]}"', page)
            self.assertIn(asset['file'], page)
            self.assertGreater(len(file_bytes(asset['file'], repo[asset['file']])), 0)
        out = os.environ.get('SITE_ENGINE_SHOTS')
        if out:
            _shots(repo, Path(out))

    def test_the_engine_switched_off_on_the_worker_refuses_and_never_takes_the_library(self):
        for flag in ('OMNI_SITE_FULL_PAGE', 'OMNI_SITE_ART'):
            world = World()
            h, engine, outcome, raised = world.build(self.prompt, **{flag: 'off'})
            self.assertIn(f'{flag}=owner', str(raised or h.final.get('error_text')), flag)
            self.assertNotEqual(outcome, 'ready', flag)
            self.assertEqual([c['role'] for c in Model.log if c['role'] in ('generator', 'picture')], [], flag)
            self.assertFalse(h.workspace.commit.called, flag)



class LogoRefused(Picture):
    """The provider refuses the logo (HTTP 400: nothing was made, nothing charged); every other picture arrives."""

    def __call__(self, req, **kw):
        if 'two waves' in req.data.decode():
            self.bodies.append(json.loads(req.data))
            raise urllib.error.HTTPError(req.full_url, 400, 'refused', {}, io.BytesIO(b'{}'))
        return super().__call__(req, **kw)


class AnApiHostWithTheFlagOff(unittest.TestCase):
    """Approved where OMNI_SITE_FULL_PAGE is off, built where it is on: no reading, no estimate on the card, so nothing is bought."""

    def test_the_build_stops_before_any_purchase_and_says_to_send_the_request_again(self):
        turns, sup, _, _ = L.drive([REQUEST, *S.ANSWERS], L.natural)
        L.approve(sup, L.summary_turns(turns)[-1])
        prompt = d.build_prompt(sup.briefs.latest(L.PROJECT).brief)[0]
        self.assertNotIn('Site reading', prompt)
        world = World()
        h, _, outcome, _ = world.build(prompt)
        self.assertEqual(h.final['error_code'], 'site_request_not_read')
        self.assertEqual((world.transport.bodies, Model.log), ([], []))
        msg = BA.message_for(build_id='b', error_code='site_request_not_read', billing='released')
        self.assertIn('שלחו את הבקשה שוב', msg['content'])
        self.assertEqual(msg['interpretation']['actions'][0]['type'], 'edit_requirements')


@unittest.skipIf(os.environ.get('OMNI_TESTS_NO_BROWSER') == '1', 'NOT_RUN: OMNI_TESTS_NO_BROWSER=1')
@unittest.skipUnless(F.CHROMIUM, 'chromium is not installed')
class TheRetryKeepsWhatWasBought(unittest.TestCase):
    def test_a_failed_logo_leaves_the_record_and_the_next_attempt_buys_only_the_logo_and_the_rest(self):
        from omni_prod.autonomous_core import AutonomousProductEngine
        _, _, prompt = approved()
        world, stages = World(), []
        world.transport = LogoRefused()
        real = AutonomousProductEngine._checkpoint

        def checkpoint(engine, stage, payload):
            stages.append(stage)
            return real(engine, stage, payload)
        with mock.patch.object(AutonomousProductEngine, '_checkpoint', checkpoint):
            world.build(prompt)
        self.assertEqual(stages, ['pictures'])
        self.assertNotIn('generator', [c['role'] for c in Model.log])
        bought = [b for b in world.transport.bodies if 'two waves' not in json.dumps(b)]
        self.assertEqual(len(bought), 1, 'the hero was bought before the logo failed')

        Model.log, world.transport = [], Picture()      # the same picture keys, the provider answering again
        h, _, outcome, raised = world.build(prompt)
        self.assertIsNone(raised)
        self.assertEqual(outcome, 'ready')
        self.assertNotIn('art_director', [c['role'] for c in Model.log])          # the kept brief: the director is not paid again
        self.assertEqual(len(world.transport.bodies), len(plan()) - 1)            # the hero is read back, not bought again

class TheSeamsBetweenTheParts(unittest.TestCase):
    ASSET = {'id': 'hero', 'file': 'assets/148ai-image-1.webp', 'marker': '148ai-asset://image/1', 'place': 'home/top', 'subject': 'a pier'}

    def test_the_writer_is_told_one_address_and_the_gate_takes_it(self):
        state = SimpleNamespace(sheet=SimpleNamespace(spans=list), canon={'wa': None}, order_names=[])
        with mock.patch.object(FP, 'functions_of', return_value=[]):
            told_ = FP.rules_text(state, None, [self.ASSET])
        self.assertIn('hero = 148ai-asset://image/1 (', told_)
        self.assertNotIn(self.ASSET['file'], told_)
        page = '<img data-148-asset="hero" src="148ai-asset://image/1" alt="x">'
        self.assertEqual(FP.name_findings(page, [], [self.ASSET]), [])
        missing = FP.name_findings('<p></p>', [], [self.ASSET])
        self.assertIn('src="148ai-asset://image/1"', missing[0])

    def test_one_screen_is_one_point_of_the_look(self):
        read = CS.readers_view(brief())
        self.assertEqual(list(CR.screen_goals(read)), [n for _, n in SECTIONS])
        self.assertEqual(list(CR.screen_goals(brief())), [i for i, _ in SECTIONS])

    def test_an_engine_build_whose_pictures_are_missing_writes_no_page(self):
        with self.assertRaisesRegex(SiteRenderDefect, 'core.site_assets is missing'):
            FP.assets_of(SimpleNamespace(site_engine_art=object()))
        self.assertEqual(FP.assets_of(SimpleNamespace(site_engine_art=object(), site_assets=[])), [])
        self.assertEqual(FP.assets_of(SimpleNamespace()), [])
        built = SimpleNamespace(site_engine_art=object(), full_page=SimpleNamespace(), site_brief=None)
        with self.assertRaises(SiteRenderDefect):
            FP.FullPageTransform(None, built)({})


class TheScreensTheEngineFixes(unittest.TestCase):
    def test_only_the_customers_own_screens_name_sections(self):
        head = '--- Approved project brief (binding; fingerprint 0123456789abcdef) ---\n'
        default = d._website_screens('')
        self.assertIsNone(CS.customer_screens(f'x\n{head}Screens: {default}'))
        chosen = f'x\n{head}Screens: פתיח; צור קשר'
        self.assertEqual(CS.customer_screens(chosen), ['פתיח', 'צור קשר'])
        self.assertIsNone(CS.customer_screens(chosen + "\nChosen by 148AI on the user's behalf (recommended defaults): screens, style."))


def _shots(repo: dict, out: Path) -> None:
    """Phone and desktop pictures of the stored version, served as its own files (not part of the check)."""
    from playwright.sync_api import sync_playwright
    out.mkdir(parents=True, exist_ok=True)
    types = {'.html': 'text/html; charset=utf-8', '.png': 'image/png', '.jpg': 'image/jpeg', '.webp': 'image/webp'}
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=F.CHROMIUM, args=['--no-sandbox', '--host-resolver-rules=MAP * ~NOTFOUND'])
        for name, size, phone in (('phone', (390, 844), True), ('desktop', (1440, 900), False)):
            page = browser.new_page(viewport={'width': size[0], 'height': size[1]}, is_mobile=phone, has_touch=phone)

            def serve(route):
                path = route.request.url.split('/', 3)[3].split('?')[0] or 'public/index.html'
                for candidate in (path, f'public/{path}'):
                    if candidate in repo:
                        return route.fulfill(body=file_bytes(candidate, repo[candidate]),
                                             content_type=types.get(Path(candidate).suffix, 'application/octet-stream'))
                return route.abort()
            page.route('**/*', serve)
            page.goto('http://shots.test/', wait_until='load')
            page.wait_for_timeout(2500)
            page.screenshot(path=str(out / f'{name}-first-screen.png'))
            height = page.evaluate('document.documentElement.scrollHeight')
            for y in range(0, height, size[1] // 2):
                page.evaluate('y => window.scrollTo({top: y, behavior: "instant"})', y)
                page.wait_for_timeout(120)
            page.wait_for_timeout(1500)
            page.evaluate('window.scrollTo({top: 0, behavior: "instant"})')
            page.screenshot(path=str(out / f'{name}-whole-page.png'), full_page=True)
            page.close()
        browser.close()


if __name__ == '__main__':
    unittest.main()
