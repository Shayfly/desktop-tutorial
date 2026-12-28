"""A4, the assets agent (plan part A section 4: "which assets, budget, placement"; the owner, 2026-11-16 stage D).

No model and no network. Before A4 the decisions about a page's images were scattered: an uploaded photo had the place
the customer chose, but a GENERATED image had no place at all -- the code model was told "use every one of them" and
chose where (generated_images.prompt_block), and nothing counted how heavy the images made the page together.

A4 makes ONE asset plan per build, from the images the worker already bound:

1. `plan(uploaded, generated)` -- every image gets exactly one place, by stated rules:
   - a customer's photo keeps the place the customer chose (hero / story / products / gallery);
   - a generated icon goes to the header (`icon`);
   - the first generated picture is the hero -- unless the customer's own photo already is, in which case the
     customer's photo keeps the hero and the generated picture goes to the gallery (said in the plan, never silent);
   - a generated picture of one item (ITEM_PURPOSE: the customer asked for a picture of each item) goes to the
     products section, next to the item it shows;
   - every further generated picture goes to the gallery.
   Two images claiming the hero raise AssetPlanError: the build stops before a line of code is paid for. Neither the
   NUMBER of images nor their weight is a reason (the owner, 2026-11-26: "אין דבר כזה תקרת תמונות"; until then more
   than 12 images were refused). Images heavier together than PAGE_IMAGE_BUDGET_BYTES are re-encoded to fit by
   install (web_rendition.fit_page); what still does not fit is carried with a page-weight warning in the build
   evidence (release review S2: the raise came after the pictures were paid for and reached the customer as
   worker_exception, and a retry paid again).
2. `rules(plan)` -- the plan as text for the generator: where each image goes, in the generator's own terms.
3. `check(repository, plan)` -- on the page as built: each image is where the plan put it. The check is a new gate
   (`A4`), so it enters at warn (gate.CALIBRATING): its findings go to the log and the build evidence, and it blocks
   only after it is calibrated on three builds.
4. `report(engine)` -- the plan and the last check, for the build evidence (`asset_plan`).

5. `pictures(prompt)` -- HOW MANY pictures one build generates (the A4 -> planner link; the owner, 2026-11-17: "as
   many as the customer wants while they have credits"; 2026-11-26: "אין דבר כזה תקרת תמונות לבטל מיד", so the
   first "up to 3 per build" is gone). The capability planner asks A4 and plans that many picture requirements, one
   picture each, so the plan's price, the provider calls and the page all see the same number. The customer's own
   photos fill their places first: a request for five pictures with two uploaded generates three. There is no upper
   bound: what bounds the pictures is the build's cost ceiling.

A picture of EACH item the customer named ("ליד כל נושא ... תשים תמונה של הנושא") is one requirement per item, with
that item as its subject (capability_planner._image_requirements). Pictures asked as a number ("5 תמונות") share one
subject. A4 does not choose between candidate images.
"""
from __future__ import annotations

import logging
import re

GATE = 'A4'
ACCEPTANCE_ID = 'asset-plan'
PLACES = ('icon', 'hero', 'story', 'products', 'gallery')
PAGE_IMAGE_BUDGET_BYTES = 1_500_000     # all images of the page together, as carried (web_rendition keeps each light)
ITEM_PURPOSE = 'picture of one item'    # the purpose of a generated picture of one item the customer named
GALLERY_PURPOSE = 'gallery pictures'    # the purpose of the pictures of a gallery the customer asked for ("גלריה של 6 תמונות")
STORY_PURPOSE = 'story picture'         # the purpose of the picture Google draws for the "our story" section (site_art, the owner's account)
_LOG = logging.getLogger(__name__)
_PLACE_EN = {'icon': 'in the header, next to the business name', 'hero': 'the first image of the page, in its top area',
             'story': 'inside the "our story" section', 'products': 'inside the products section',
             'gallery': 'inside the gallery section'}
_IMG = re.compile(r'<img\b[^>]*>', re.I | re.S)
_NUMBER_WORDS = {'שתי': 2, 'שתיים': 2, 'שני': 2, 'שניים': 2, 'שלוש': 3, 'שלושה': 3, 'ארבע': 4, 'ארבעה': 4,
                 'חמש': 5, 'חמישה': 5, 'שש': 6, 'שישה': 6, 'שבע': 7, 'שבעה': 7, 'שמונה': 8, 'תשע': 9, 'תשעה': 9,
                 'עשר': 10, 'עשרה': 10, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7,
                 'eight': 8, 'nine': 9, 'ten': 10}
_PICTURE_NOUNS = r'(?:תמונות|איורים|pictures|images|photos|illustrations)'
_ASKED = re.compile(r'(?<![\w.])(\d{1,3}|' + '|'.join(sorted(_NUMBER_WORDS, key=len, reverse=True)) + r')\s+'
                    + _PICTURE_NOUNS + r'(?!\w)', re.I)
_UPLOAD = re.compile(r'148ai-asset://upload/(\d+)')


class AssetPlanError(ValueError):
    """The images cannot be planned onto one page as they are. The build stops; nothing is dropped in silence."""


def _slot(img, source: str, place: str, why: str) -> dict:
    return {'place': place, 'source': source, 'index': img.index, 'marker': img.marker, 'alt': img.alt,
            'sha256': getattr(img, 'sha256', None), 'bytes': len(getattr(img, 'data', b'') or b''), 'why': why}


def pictures(prompt: str) -> dict:
    """{'asked', 'uploaded', 'count'}: how many pictures this build generates, when it generates any.

    `asked` is the largest number of pictures the customer's request states ("5 תמונות", "three images"); 1 when it
    states none. `uploaded` is how many of the customer's own photos the approved request places. `count` is what is
    generated: the pictures still missing after the customer's photos, at least 1, with no upper bound (the owner,
    2026-11-26). Whether a build generates a picture AT ALL is not decided here (media_pipeline: only when the
    request asks for one)."""
    from ..generated_images import _request_text
    asked = 1
    for m in _ASKED.finditer(_request_text(prompt)):
        word = m.group(1).lower()
        asked = max(asked, int(word) if word.isdigit() else _NUMBER_WORDS[word])
    uploaded = len(set(_UPLOAD.findall(prompt or '')))
    return {'asked': asked, 'uploaded': uploaded, 'count': max(1, asked - uploaded)}


_GALLERY_WORD = re.compile(r'(?<![\w֐-׿])[הובלמכש]{0,2}(?:גלרי(?:ה|ית|ות|יית)|galler(?:y|ies))(?![\w֐-׿])', re.I)


def gallery_asked(prompt: str) -> bool:
    """True when the customer's request asks for a gallery of a stated number of pictures ("גלריה של 6 תמונות", "a
    gallery of five images"): a gallery word and a number of pictures in one line or sentence. The word "gallery"
    alone is a section of the page, not a request to generate pictures (2026-11-30: bld_28fdcdc4 asked for a gallery
    of N pictures and got one)."""
    from ..generated_images import _request_text
    for part in re.split(r'[\n.;!?]+', _request_text(prompt)):
        if _GALLERY_WORD.search(part) and _ASKED.search(part):
            return True
    return False


def plan(uploaded=(), generated=()) -> list[dict]:
    """The asset plan: one slot per image, in the order the page shows them (icon, hero, story, products, gallery)."""
    from ..generated_images import _kind
    slots: list[dict] = []
    for img in uploaded or ():
        place = getattr(img, 'place', None)
        if place not in PLACES or place == 'icon':
            raise AssetPlanError(f'uploaded image {img.index} has no known place: {place!r}')
        slots.append(_slot(img, 'upload', place, 'the place the customer chose'))
    heroes = [s for s in slots if s['place'] == 'hero']
    if len(heroes) > 1:
        raise AssetPlanError('two uploaded images claim the hero: ' + ', '.join(s['marker'] for s in heroes))
    hero_taken = bool(heroes)
    for img in generated or ():
        if _kind(getattr(img, 'purpose', '')) == 'icon':
            slots.append(_slot(img, 'generated', 'icon', 'a generated icon belongs in the header'))
        elif getattr(img, 'purpose', '') == ITEM_PURPOSE:
            slots.append(_slot(img, 'generated', 'products', 'a picture of one item goes next to that item'))
        elif getattr(img, 'purpose', '') == GALLERY_PURPOSE:
            slots.append(_slot(img, 'generated', 'gallery', 'a picture the customer asked for in the gallery'))
        elif getattr(img, 'purpose', '') == STORY_PURPOSE:
            slots.append(_slot(img, 'generated', 'story', 'the picture made for the "our story" section'))
        elif not hero_taken:
            hero_taken = True
            slots.append(_slot(img, 'generated', 'hero', 'the first generated picture is the main image'))
        else:
            slots.append(_slot(img, 'generated', 'gallery',
                               "the main image is already taken; a further picture goes to the gallery"))
    slots.sort(key=lambda s: (PLACES.index(s['place']), s['source'] != 'upload', s['index']))
    return slots


def rules(slots: list[dict]) -> str:
    """The plan in the generator's words. '' when the page has no platform image."""
    if not slots:
        return ''
    lines = ['Asset plan (decided by 148AI; checked on the finished page). Each image has ONE place:']
    for s in slots:
        lines.append(f'- src="{s["marker"]}" ({s["source"]}): {_PLACE_EN[s["place"]]}.')
        if s['source'] == 'generated' and s['place'] == 'products':      # a picture of one item: next to that item
            lines.append(f'  It shows "{s["alt"]}": put it next to that item.')
    if any(s['place'] == 'hero' for s in slots):
        lines.append('The main image comes before every other picture of the page (an icon in the header may come '
                     'first).')
    return '\n'.join(lines)


def _first_use(text: str, img) -> int:
    """The offset of the first <img> that shows this image, or -1."""
    hits = [m.start() for m in _IMG.finditer(text) if img.marker in m.group(0) or img.uri in m.group(0)]
    return hits[0] if hits else -1


def check(repository: dict, slots: list[dict], images: dict) -> list[dict]:
    """[{marker, place, state, why}] for every slot that is not where the plan put it. `images`: marker -> image."""
    from ..skill_units.gate import pages
    from ..uploaded_assets import place_state
    found = pages(repository)
    problems = []
    for s in slots:
        img = images[s['marker']]
        uses = [(path, _first_use(html, img)) for path, html in found]
        uses = [(path, at) for path, at in uses if at >= 0]
        if not uses:
            continue                       # "not on the page" is the image checks' own failure, said once there
        if s['place'] in ('story', 'products', 'gallery'):
            state = place_state(repository, type('Placed', (), {'place': s['place'], 'marker': img.marker,
                                                               'uri': img.uri})())
            if state != 'ok':
                problems.append({'marker': s['marker'], 'place': s['place'], 'state': state,
                                 'why': f'it is not inside the {s["place"]} section'})
        elif s['place'] == 'hero':
            path, at = uses[0]
            html = dict(found)[path]
            earlier = [o['marker'] for o in slots if o is not s and o['place'] != 'icon'
                       and 0 <= _first_use(html, images[o['marker']]) < at]
            if earlier:
                problems.append({'marker': s['marker'], 'place': 'hero', 'state': 'not_first',
                                 'why': 'another picture comes before the main image: ' + ', '.join(earlier)})
    return problems


class AssetPlanExecutor:
    """warn: the findings are recorded and the build goes on. block: each finding is a failed acceptance check."""

    def __init__(self, inner, slots: list[dict], images: dict, mode: str):
        self._inner, self.slots, self.images, self.mode, self.last_check = inner, slots, images, mode, None

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def execute(self, *, repository, spec):
        from ..autonomous_core import AcceptanceFailure, ExecutionReport
        report = self._inner.execute(repository=repository, spec=spec)
        problems = check(repository, self.slots, self.images)
        self.last_check = {'status': 'fail' if problems else 'pass', 'mode': self.mode, 'problems': problems}
        if not problems:
            return report
        _LOG.warning('A4_PLACEMENT mode=%s problems=%s', self.mode, [(p['marker'], p['state']) for p in problems])
        if self.mode != 'block':
            return report
        failures = tuple(AcceptanceFailure(ACCEPTANCE_ID, (
            f'Image {p["marker"]} belongs {_PLACE_EN[p["place"]]}, and {p["why"]}. Move its <img> there; do not '
            'remove or replace the image.')) for p in problems)
        return ExecutionReport(False, tuple(report.failures) + failures, report.build_log)


# ---- the engine's picture plan (docs/design/site-engine.md: "the page shows it at the planned place, by asset id") ----------------------------
# The pictures are made after the build's brief (site_art.EngineArt), so this check is installed empty and reads core.site_assets every time.
ENGINE_ACCEPTANCE_ID = 'asset-plan-ids'
_VOID = frozenset({'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'source', 'track', 'wbr'})


def _images_with_context(html: str) -> list[tuple[dict, set]]:
    """(attributes, the ids and part names of the elements around it) of every <img> of a page."""
    from html.parser import HTMLParser

    class P(HTMLParser):
        def __init__(self):
            super().__init__()
            self.open, self.found = [], []

        def handle_starttag(self, tag, attrs):
            a = {k: (v or '') for k, v in attrs}
            names = {a.get('id', ''), a.get('data-148-part', ''), 'header' if tag == 'header' else ''} - {''}
            if tag == 'img':
                self.found.append((a, {n for _, ns in self.open for n in ns} | names))
            elif tag not in _VOID:
                self.open.append((tag, names))

        def handle_endtag(self, tag):
            for i in range(len(self.open) - 1, -1, -1):
                if self.open[i][0] == tag:
                    del self.open[i:]
                    break
    parser = P()
    parser.feed(html)
    parser.close()
    return parser.found


def check_assets(repository: dict, records) -> list[dict]:
    """[{id, state, why}] for every planned picture of the engine that the page does not show where the plan put it: missing, without its
    data-148-asset id, outside its section, or not lazy-loaded below the first screen."""
    from ..skill_units.gate import pages
    images = [(a, around) for _, html in pages(repository) for a, around in _images_with_context(html)]
    problems = []
    for r in records or ():
        if r.get('source') != 'generated' or not r.get('marker'):
            continue
        mine = [(a, around) for a, around in images if r['marker'] == a.get('src') or r['file'] == a.get('src')]
        if not mine:
            problems.append({'id': r['id'], 'state': 'missing', 'why': 'the page does not show it'})
            continue
        attrs, around = mine[0]
        section = str(r.get('place') or '').partition('/')[2]
        if attrs.get('data-148-asset') != r['id']:
            problems.append({'id': r['id'], 'state': 'no_id', 'why': f'its <img> does not carry data-148-asset="{r["id"]}"'})
        elif section and section not in around:
            problems.append({'id': r['id'], 'state': 'misplaced', 'why': f'it is not inside the section "{section}"'})
        elif bool(r.get('lazy')) != (attrs.get('loading') == 'lazy'):
            problems.append({'id': r['id'], 'state': 'loading', 'why': 'it must load lazily' if r.get('lazy') else 'it is on the first screen: no lazy loading'})
    return problems


class EngineAssetExecutor:
    """warn: the findings are recorded and the build goes on. block: each finding is a failed acceptance check. Reads the records when it runs."""

    def __init__(self, inner, core, mode: str):
        self._inner, self.core, self.mode, self.last_check = inner, core, mode, None

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def execute(self, *, repository, spec):
        from ..autonomous_core import AcceptanceFailure, ExecutionReport
        report = self._inner.execute(repository=repository, spec=spec)
        records = getattr(self.core, 'site_assets', None)
        if not records:
            return report
        problems = check_assets(repository, records)
        self.last_check = {'status': 'fail' if problems else 'pass', 'mode': self.mode, 'problems': problems}
        if not problems or self.mode != 'block':
            if problems:
                _LOG.warning('A4_ASSET_IDS mode=%s problems=%s', self.mode, [(p['id'], p['state']) for p in problems])
            return report
        failures = tuple(AcceptanceFailure(ENGINE_ACCEPTANCE_ID, f'Picture "{p["id"]}": {p["why"]}. Fix its <img>; do not remove the picture.')
                         for p in problems)
        return ExecutionReport(False, tuple(report.failures) + failures, report.build_log)


def install_asset_check(engine) -> None:
    """The engine's plan check, in the gate mode of A4 (nothing when the gate is off, said in the log)."""
    from ..skill_units import gate as G
    core = getattr(engine, 'core', engine)
    mode = G.mode(GATE)
    if mode == 'off':
        _LOG.warning('GATE_OFF gate=%s: the engine\'s picture plan is NOT checked', GATE)
        return
    core.executor = core.asset_id_check = EngineAssetExecutor(core.executor, core, mode)


def install(engine, *, prompt: str) -> str:
    """Plan the images the worker bound (raising on a plan that cannot be), keep the plan on the engine, install the
    placement check in its gate mode, and return the prompt with the plan's rules. Unchanged when there is no image.
    Called after the generated images and the customer's photos are installed."""
    from ..skill_units import gate as G
    core = getattr(engine, 'core', engine)
    uploaded = getattr(core, 'uploaded_images', None)
    generated = getattr(core, 'generated_images', None)
    uploaded = uploaded if isinstance(uploaded, (list, tuple)) else ()
    generated = generated if isinstance(generated, (list, tuple)) else ()
    core.image_fit = _fit_page(core, uploaded, generated)      # S2: before the plan; in image_weight.page_fit
    if uploaded:                                               # the fit changed the bytes: the prompt names the final ones
        from ..uploaded_assets import served_digests
        prompt = served_digests(prompt, uploaded)
    slots = plan(uploaded, generated)
    mode = G.mode(GATE)
    modes = dict(getattr(core, 'gate_modes', None) or {})
    modes[GATE] = mode
    core.gate_modes = modes
    core.asset_plan = slots
    _LOG.info('A4_PLAN assets=%d mode=%s places=%s', len(slots), mode, [(s['marker'], s['place']) for s in slots])
    if not slots:
        return prompt
    if mode != 'off':
        images = {img.marker: img for img in (*uploaded, *generated)}
        core.executor = core.asset_plan_check = AssetPlanExecutor(core.executor, slots, images, mode)
    else:
        _LOG.warning('GATE_OFF gate=%s (OMNI_GATE_%s): this build is NOT checked by %s', GATE, GATE, GATE)
    return prompt + '\n\n' + rules(slots)


def report(engine) -> dict:
    """For the build evidence: the plan (no bytes) and the last placement check. The page fit is in image_weight."""
    core = getattr(engine, 'core', engine)
    slots = getattr(core, 'asset_plan', None)
    checker = getattr(core, 'asset_plan_check', None)
    modes = getattr(core, 'gate_modes', None)
    return {'agent': 'A4', 'mode': modes.get(GATE) if isinstance(modes, dict) else None,
            'plan': slots if isinstance(slots, list) else None,
            'check': checker.last_check if isinstance(checker, AssetPlanExecutor) else None,
            **({'asset_ids': engine_check.last_check} if isinstance(engine_check := getattr(core, 'asset_id_check', None), EngineAssetExecutor) else {})}


PAGE_WEIGHT_WARNING = 'PAGE_WEIGHT_OVER_BUDGET'


def _fit_page(core, uploaded, generated) -> dict:
    """S2 (release review of 550320c; the owner, 2026-11-26: no image cap, every image the smallest at the best
    quality): the page's images are fitted to PAGE_IMAGE_BUDGET_BYTES together by the image-weight converter
    (web_rendition.fit_page: each from its source, in its own type and path, its carried file rebound) BEFORE any code
    is paid for. What still does not fit is carried, and the evidence (web_rendition.report -> image_weight.page_fit)
    and the log say so -- the bytes, the count and the budget (PAGE_WEIGHT_WARNING) -- never a failure, never
    worker_exception. A fit that fails is logged at ERROR and recorded as it left the page (review SF4)."""
    import hashlib
    from ..web_rendition import RenditionError, fit_page
    images = [*uploaded, *generated]
    bound = {img.marker: (len(img.data or b''), hashlib.sha256(img.data or b'').hexdigest()) for img in images}
    try:
        out = fit_page(images, budget=PAGE_IMAGE_BUDGET_BYTES)
    except (RenditionError, ValueError) as exc:
        # Review SF4 (49d61d3): the fit may fail half way, after it re-encoded some images. The evidence says what is
        # true after it: each image it changed (by digest, against the bytes as bound), the total as bound, the total
        # now, and fits=False -- a fit that did not finish never says it fits.
        changed = [{'marker': img.marker, 'bytes_before': bound[img.marker][0], 'bytes': len(img.data or b''),
                    'sha256': hashlib.sha256(img.data or b'').hexdigest()} for img in images
                   if hashlib.sha256(img.data or b'').hexdigest() != bound[img.marker][1]]
        now = sum(len(img.data or b'') for img in images)
        out = {'budget': PAGE_IMAGE_BUDGET_BYTES, 'bytes_before': sum(b for b, _ in bound.values()), 'bytes_after': now,
               'fits': False, 'images': changed, 'partial': bool(changed),
               'error': f'{type(exc).__name__}: {exc}'[:300]}
        _LOG.error('PAGE_FIT_FAILED bytes_before=%s bytes_after=%s count=%s changed=%s budget=%s: %s',
                   out['bytes_before'], now, len(images), len(changed), PAGE_IMAGE_BUDGET_BYTES, exc)
    out['count'] = len(images)
    out['warning'] = None if out['fits'] else (
        f'{PAGE_WEIGHT_WARNING}: {len(images)} images weigh {out["bytes_after"]:,} bytes together after the page fit; '
        f'the page budget is {out["budget"]:,}. Carried by the owner\'s order (2026-11-26: no image cap).')
    if out['warning'] and out.get('held_at_floor'):
        out['warning'] += (f' The page is {out["over_bytes"] / 1000:,.0f} KB over; {out["held_at_floor"]} picture(s) stayed above '
                           'their share rather than go under 780 px or similarity 0.98.')
    if out['warning']:
        _LOG.warning('%s', out['warning'])
    return out
