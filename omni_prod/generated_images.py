"""Generated images go INTO the page (#324, Michael 2026-11-13).

Production build bld_cf406df6 (2026-11-12): the capability stage generated the hero image, verified it and stored it
(media.image.generate VERIFIED), but nothing handed it to code generation. The page showed an illustration the code
model drew itself; the paid, verified image was never used.

Michael's four conditions, each enforced here:
  1. An image is inserted ONLY when the plan asked for it: only media.image.generate requirements of the bound
     capability plan, only VERIFIED ones, only artifacts whose bytes match their recorded sha256.
  2. Dimensions and purpose go to the model: each image is described with its purpose and its real width x height.
  3. alt is mandatory and comes from the brief: the clause of the approved request that describes the image, or the
     product line of the request when the request has no such clause. Never empty.
  4. The blocking check stays, with a non-empty alt on top: until every image is used in a visible <img> with a
     non-empty alt, the build's acceptance fails (repair rounds, then a failed build -- never a silent pass).
Several images are handled, not only one hero: every artifact of every requested image requirement gets its own
marker, 148ai-asset://image/1, /2, ...

Same mechanism as the approved uploaded logo (uploaded_assets.py): the model writes a marker, the worker replaces it
before tests and puts the marker back in anything the model reads again (repair summaries, failure text).
Warehouse 118 (the owner, 2026-11-20): the marker becomes a FILE path, `assets/148ai-image-<n>.<ext>`, and the image
is that file in the repository (repository_assets: a text envelope every point that writes files decodes) -- no longer
a data URI inside the page. The model never sees the image bytes: the file is left out of what it reads.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import re
import tokenize
from dataclasses import dataclass, field
from functools import cached_property

from .autonomous_core import AcceptanceFailure, ExecutionReport

IMAGE_CAPABILITY = 'media.image.generate'
MARKER_PREFIX = '148ai-asset://image/'
ACCEPTANCE_ID = 'generated-image'

# The request's own words for each kind of image (media_pipeline's triggers): the alt is the clause that holds them.
_HERO_TERMS = ('תמונה ראשית', 'תמונת הירו', 'תמונת רקע', 'באנר', 'איור', 'פוסטר', 'hero image', 'hero visual',
               'hero banner', 'cover image', 'illustration', 'banner', 'poster', 'artwork', 'key art')
_ICON_TERMS = ('לוגו', 'סמליל', 'אייקון', 'logo', 'wordmark', 'app icon', 'favicon', 'mascot')
_GALLERY_TERMS = ('גלריה', 'גלריית', 'גלריות', 'gallery', 'galleries')
_PURPOSE_HE = {'hero': 'תמונה ראשית', 'icon': 'סמל המוצר', 'gallery': 'תמונה בגלריה'}
_PURPOSE_EN = {'hero': 'Main image', 'icon': 'Product icon', 'gallery': 'Gallery picture'}
_BRIEF_SPLIT = '--- Approved project brief'
_LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class GeneratedImage:
    index: int
    requirement_id: str
    purpose: str
    mime: str
    width: int | None
    height: int | None
    sha256: str
    alt: str
    data: bytes
    # image weight (2026-11-26): the verified artifact's own (bytes, mime), kept for the page fit, and the record of
    # its conversion (web_rendition.record) for the build log and evidence. Neither takes part in equality.
    source: tuple = field(default=(), repr=False, compare=False)
    rendition: dict = field(default_factory=dict, repr=False, compare=False)

    @property
    def marker(self) -> str:
        return f'{MARKER_PREFIX}{self.index}'

    def refit(self, r: dict) -> None:
        """New bytes from the page fit (web_rendition.fit_page), in the same file: the type, and so the path, stay.
        The page fit is the one writer of a bound image after collect, and it runs before any build round."""
        if r['mime'] != self.mime:
            raise ValueError(f'generated image {self.index}: the page fit made {r["mime"]} of a {self.mime} file')
        from .web_rendition import record
        for name in ('data', 'width', 'height'):
            object.__setattr__(self, name, r[name])          # frozen dataclass: set here, and only here
        self.rendition.clear()
        self.rendition.update(record(r))
        self.carried.rebind(r['data'])

    @cached_property
    def carried(self):
        """The image as a file the page references (warehouse 118). Raises AssetCarryError if it cannot be carried."""
        from .repository_assets import CarriedImage, asset_path
        return CarriedImage(self.marker, asset_path('image', self.index, self.mime), self.data, self.mime)

    @property
    def uri(self) -> str:
        """What the page's <img src> holds after the transform: the image's file path, never its bytes."""
        return self.carried.path


# ------------------------------------------------------------------ condition 3: alt from the brief

def _kind(purpose: str) -> str:
    """'icon', 'gallery' or 'hero': each is its own requirement with its own count (2026-11-30)."""
    from .a4 import GALLERY_PURPOSE
    if purpose == GALLERY_PURPOSE:
        return 'gallery'
    return 'icon' if re.search(r'\bicon\b|logo', purpose or '', re.I) else 'hero'


def aspect_ratio(purpose: str) -> str:
    """The proportions the image is generated in (an icon is square; a main image is wide)."""
    return '1:1' if _kind(purpose) == 'icon' else '16:9'


def _request_text(prompt: str) -> str:
    """The customer's request: the text before the approved-brief block (the block repeats it in English)."""
    return (prompt or '').split(_BRIEF_SPLIT, 1)[0].strip()


def _is_icon_word(term: str) -> bool:
    """The terms that name the logo kit's icon ('app icon', 'favicon', 'אייקון'), never a logo's subject."""
    return 'icon' in term.lower() or 'אייקון' in term


def _find_term(low: str, term: str) -> int:
    """Where `term` stands in `low`. A term is the text it is, so a plural or a compound is found as on main ('banners',
    'LOGOS', 'logotype', 'לוגואים', 'סמלילים'); only the app-icon words are whole words ('app icon' is not in 'zapp iconic').
    There is no bare 'icon' term: an icon word never describes a logo (describe skips it)."""
    t = term.lower()
    if _is_icon_word(term) and t.isascii():
        found = re.search(r'(?<![\w])' + re.escape(t) + r'(?![\w])', low)
        return found.start() if found else -1
    return low.find(t)


# What a clause is when nothing but these is left in it once the picture's own label terms are taken out: the label of
# a picture, not what it shows (production 2026-12-13, bld_85c75f5d: the hero's subject was "תמונה ראשית" -- the label
# itself -- so the image model drew fabrics, and the vision judge, asked "does it show תמונה ראשית", said yes).
_LABEL_FILLER = frozenset((
    # size, position, the page and the request's own verbs
    'גדולה', 'גדול', 'גדולות', 'קטנה', 'קטן', 'רחבה', 'רחב', 'מלאה', 'מלא', 'ראשית', 'ראשי', 'אחת', 'אחד', 'של', 'את', 'כל',
    'לכל', 'ה', 'ו', 'ב', 'ל', 'בראש', 'הדף', 'העמוד', 'באתר', 'האתר', 'בעמוד', 'בדף', 'עמוד', 'דף', 'אתר', 'תמונה',
    'תמונות', 'ברקע', 'עם', 'על', 'מעל', 'מתחת', 'כמו', 'גם', 'לפחות', 'צור', 'תצור', 'תעשה', 'תשים', 'שים', 'יש',
    # generic quality words: they say that the picture is good, not what it shows
    'יפה', 'יפות', 'מרשימה', 'מרשים', 'מרשימות', 'מקצועית', 'מקצועי', 'איכותית', 'איכותי', 'איכותיות', 'מזמינה', 'מזמין',
    'מושכת', 'מושך', 'נהדרת', 'נהדר', 'מעוצבת', 'מעוצב', 'נקייה', 'נקי', 'חדשה', 'חדש', 'מהממת', 'מהמם', 'טובה', 'טוב',
    # what a gallery DOES (behaviour of the page), not what its pictures show
    'הגדלה', 'הגדלת', 'להגדלה', 'בלחיצה', 'לחיצה', 'לחיצת', 'זום', 'קרוסלה', 'סליידר', 'גלילה', 'אנימציה', 'אפקט', 'מעבר',
    'a', 'an', 'the', 'of', 'big', 'large', 'main', 'image', 'images', 'picture', 'pictures', 'photo', 'photos',
    'at', 'top', 'page', 'site', 'website', 'for', 'with', 'one', 'our', 'your', 'my', 'and', 'on', 'in', 'to',
    'professional', 'beautiful', 'nice', 'great', 'good', 'high', 'quality', 'stunning', 'inviting', 'attractive',
    'amazing', 'impressive', 'full', 'wide', 'zoom', 'click', 'enlarge', 'slider', 'carousel', 'hover', 'lightbox'))
_WORD = re.compile(r'[^\W\d_]+', re.U)
_PREFIX = frozenset('והבלכמש')


def _label_word(word: str) -> bool:
    """A filler word, with or without the Hebrew prefix letters that join it to the next word ("התמונה", "ומזמינה")."""
    if len(word) < 2 or word in _LABEL_FILLER:
        return True
    return any(all(c in _PREFIX for c in word[:k]) and len(word) - k >= 2 and word[k:] in _LABEL_FILLER for k in (1, 2))


def is_label(clause: str, kind: str | None = None) -> bool:
    """True when `clause` says only what KIND of picture it is and nothing a picture could show: after the picture's own
    terms (hero, gallery, icon), numbers, brackets, size and place words, generic quality words ("מרשימה", "מקצועית",
    "beautiful") and words about the page's behaviour ("עם הגדלה בלחיצה") are taken out, nothing concrete is left.
    "תמונה ראשית", "התמונה הראשית מרשימה ומזמינה", "8 תמונות עם הגדלה בלחיצה" are labels; "כיכרות לחם מחמצת על מדף עץ" is
    not."""
    if kind == 'icon':      # a logo's request is its own label ("לוגו"): the logo's subject is the product (brand_logo)
        return False
    text = (clause or '').lower()
    for term in sorted(_HERO_TERMS + _ICON_TERMS + _GALLERY_TERMS, key=len, reverse=True):
        text = text.replace(term.lower(), ' ')
    return all(_label_word(w) for w in _WORD.findall(text))


def _clauses(prompt: str, purpose: str):
    """(clause, is_label) for every clause of the request that names this kind of picture, in the request's order."""
    icon = _kind(purpose) == 'icon'
    terms = _ICON_TERMS if icon else _GALLERY_TERMS if _kind(purpose) == 'gallery' else _HERO_TERMS
    for line in _request_text(prompt).splitlines():           # a line break always ends a description
        text = ' '.join(line.split())
        low = text.lower()
        starts = sorted({(at, t) for t in terms for at in [_find_term(low, t)] if at >= 0})
        for start, term in starts:
            # an icon word is never the subject of the LOGO (the owner, 2026-11-30): "אייקון טבעוני" is a badge and a
            # plain "אייקון" is the logo kit's app icon (badge_icons); neither describes a generated picture
            if icon and _is_icon_word(term):
                continue
            # "8 תמונות גלריה (חלל המסעדה, קפה, מאפים)": what the brackets hold is what the pictures show (the commas
            # inside them are no end of the clause)
            bracket = re.match(r'[^,.;:!?()\n]*\(([^()]*)\)', text[start:])
            if bracket and bracket.group(1).strip(' "\''):
                yield bracket.group(1).strip(' "\''), is_label(bracket.group(1), _kind(purpose))
                continue
            end = re.search(r'[,.;:!?(]|\s-\s|\s—\s', text[start:])
            clause = text[start:start + end.start()] if end else text[start:]
            if end and end.group(0) == ':':
                after = text[start + end.end():]
                stop = re.search(r'[.;!?](\s|$)', after)
                described = (after[:stop.start()] if stop else after).strip(' "\'')
                if described:
                    yield described, is_label(described, _kind(purpose))
                    continue
            clause = clause.strip(' "\'')
            if clause:
                yield clause, is_label(clause, _kind(purpose))


def describe(prompt: str, purpose: str) -> str | None:
    """The clause of the approved request that describes this image, e.g. 'תמונה ראשית גדולה של כוס קפה על שולחן
    עץ ליד חלון'. None when the request has no such clause -- and none when every clause is only a LABEL
    (`is_label`: "תמונה ראשית"), which says what kind of picture it is and nothing it shows; the planner then goes on to
    its other sources (capability_planner._image_subject).

    A heading followed by a colon is a label, and the description is what comes after it (production 2026-11-13,
    "מאפייה": "תמונה ראשית גדולה בראש הדף: כיכרות לחם מחמצת טריות על מדף עץ במאפייה, אור בוקר חם" was cut at the
    colon, FLUX got "A large main image at the top of the page." and drew mountains). After a colon the description
    runs to the end of its sentence or line -- commas belong to it."""
    return next((clause for clause, label in _clauses(prompt, purpose) if not label), None)


def asked_without_subject(prompt: str, purpose: str) -> bool:
    """True when the request names this kind of picture but only as a label, never saying what it shows."""
    found = list(_clauses(prompt, purpose))
    return bool(found) and all(label for _, label in found)


def label_clause(prompt: str, purpose: str) -> str | None:
    """The first clause of the request that names this kind of picture, label or not: the slot's own label when nothing
    better is known (the hero's "תמונה ראשית", as before the 2026-12-13 change). None when the request has no such clause."""
    return next((clause for clause, _ in _clauses(prompt, purpose)), None)


def gallery_subjects(prompt: str) -> tuple[str, ...]:
    """The distinct subjects the request lists in brackets for its gallery ("8 תמונות גלריה (חלל המסעדה, קפה, מאפים)"
    -> three), each once, in order; () when it lists fewer than two. The planner cycles them over the gallery's count,
    so eight pictures are not eight of the same subject (production 2026-12-13, bld_85c75f5d)."""
    for line in _request_text(prompt).splitlines():
        text = ' '.join(line.split())
        low = text.lower()
        for term in _GALLERY_TERMS:
            at = _find_term(low, term)
            bracket = re.match(r'[^,.;:!?()\n]*\(([^()]*)\)', text[at:]) if at >= 0 else None
            if not bracket:
                continue
            parts = [' '.join(p.split()).strip(' "\'') for p in re.split(r'[,،]', bracket.group(1))]
            parts = list(dict.fromkeys(p for p in parts if p and not is_label(p)))
            if len(parts) >= 2:
                return tuple(parts)
    return ()


# The customer's own style and colour words (production 2026-11-13: "סגנון חמים וכפרי, צבעים: חום קרמל, שמנת ולבן"
# never reached the image because the plan's "Design:" line was not in the planner's prompt).
# a Hebrew prefix is part of the word ("בסגנון צילום אוכל אמיתי", "כסגנון", "לסגנון"): production 2026-12-13, bld_85c75f5d
_STYLE_RX = re.compile(r'(?:^|[\s.,;(])(?:[ובכלמש]{0,2}סגנון|style)\s*:?\s*([^.;:\n,()]+)', re.I)
_COLOURS_RX = re.compile(r'(?:^|[\s.,;])(?:צבעים|צבע|colou?rs?)\s*:\s*([^.;\n]+)', re.I)


def stated_style(prompt: str) -> tuple[str | None, str | None]:
    """(style, colours) in the customer's own words, from the request; None where the request says nothing."""
    text = _request_text(prompt)
    style, colours = _STYLE_RX.search(text), _COLOURS_RX.search(text)
    return (style.group(1).strip(' "\'') if style else None), (colours.group(1).strip(' "\'') if colours else None)


def alt_text(prompt: str, purpose: str, *, number: int = 1, of: int = 1, subject: str | None = None) -> str:
    """The alt for one image, from the brief only. Never empty (a request always has a product line).
    `subject` is the clause the image was GENERATED from (the plan's constraint): when present the alt is exactly it,
    so what the image shows and what its alt says come from one source."""
    request = ' '.join(_request_text(prompt).split())
    hebrew = bool(re.search(r'[֐-׿]', request))
    clause = (subject or '').strip() or describe(prompt, purpose)
    if clause is None:
        product = re.split(r'[,.;:!?]', request, maxsplit=1)[0].strip(' "\'')
        if not product:      # nothing in the brief to take an alt from: refuse rather than invent one
            raise ValueError('a generated image needs an alt from the brief, and the brief is empty')
        clause = f'{(_PURPOSE_HE if hebrew else _PURPOSE_EN)[_kind(purpose)]} — {product}'
    if of > 1:
        clause = f'{clause} ({number}/{of})'
    return clause[:300]


# ------------------------------------------------------------------ condition 1: only what the plan asked for

def _requested_ids(plan) -> set[str]:
    return {r.id for r in getattr(plan, 'requirements', ()) or () if r.key == IMAGE_CAPABILITY}


def _purposes(plan) -> dict[str, str]:
    return {r.id: r.purpose for r in getattr(plan, 'requirements', ()) or () if r.key == IMAGE_CAPABILITY}


def _required_ids(plan) -> set:
    """The image requirements the customer actually asked for. The default hero (DECISIONS 5) is required=False."""
    return {r.id for r in getattr(plan, 'requirements', ()) or ()
            if r.key == IMAGE_CAPABILITY and getattr(r, 'required', True)}


def _main_ids(plan) -> set:
    """The requirements of the page's MAIN picture: the one hero the customer asked for, whose id is the plain
    capability id. A picture of one item (`-item-n`), a second take (`-n`) and an icon are secondary."""
    from .a4 import ITEM_PURPOSE
    return {r.id for r in getattr(plan, 'requirements', ()) or ()
            if r.key == IMAGE_CAPABILITY and _kind(r.purpose) == 'hero' and r.purpose != ITEM_PURPOSE
            and not re.search(r'-(?:item-)?\d+$', r.id)}


def _subjects(plan) -> dict[str, str]:
    return {r.id: str((r.constraints or {}).get('subject') or '') for r in getattr(plan, 'requirements', ()) or ()
            if r.key == IMAGE_CAPABILITY}


def judge_context(plan, prompt: str) -> dict:
    """What the vision judge is told besides the subject (image_match._ask): the business of the page and, per image, its kind (hero, gallery, dish, icon) and a dish's description. The business is what the customer says it
    IS (capability_planner.business_category: the category the request names), never the brief's "Main action:" (what visitors do). A generic
    request ("תמונה ראשית") is then judged for relevance to the business, not passed for being generic."""
    from .a4 import ITEM_PURPOSE
    from .capability_planner import business_category
    images = {}
    for r in getattr(plan, 'requirements', ()) or ():
        if r.key != IMAGE_CAPABILITY:
            continue
        kind = 'dish' if r.purpose == ITEM_PURPOSE else _kind(r.purpose)
        images[r.id] = {'kind': kind, 'detail': str((r.constraints or {}).get('detail') or '')}
    return {'business': business_category(prompt) or '', 'images': images}


LEFT_OUT_NOTE = 'image-left-out:'
LEFT_OUT_UNJUDGEABLE = 'unjudgeable'      # under three letters (subject and description together): nobody can say whether it matches
LEFT_OUT_PROMPT = 'prompt'                # its English prompt could not be made
LEFT_OUT_GAME_ART = 'game-art'            # a free game's art is made by the game's own pipeline, not by the generic hero or icon
LEFT_OUT_GAME_CODE = 'game-code'          # a free game with no art plan (the art flag is off) is drawn in code
LEFT_OUT_OVER_CAP = 'over-cap'            # past the hard cap of pictures in one build (capability_planner.MAX_IMAGES_PER_BUILD)


def left_out_note(*, picture: str, subject: str, why: str) -> str:
    """The plan's note for a picture left out BEFORE anything was paid for it: what it was and why. Read back by
    left_out_rows, which says it to the customer like a rate-limited one."""
    return LEFT_OUT_NOTE + json.dumps({'picture': picture, 'subject': (subject or '')[:120], 'why': why}, ensure_ascii=False)


def left_out_rows(plan) -> list[dict]:
    """The `left_out` rows of the pictures the plan left out before paying (a subject nobody can judge, an English
    prompt that cannot be made, the cap): the customer's evidence view says them in plain words, as it says a rate-limited
    one (assets/app.js leftOutImageLines). `named_by` keeps them out of the checkpoint's vision replay: no question was asked."""
    rows = []
    for note in getattr(plan, 'notes', ()) or ():
        if not str(note).startswith(LEFT_OUT_NOTE):
            continue
        try:
            body = json.loads(str(note)[len(LEFT_OUT_NOTE):])
        except ValueError:
            continue
        rows.append({'requirement_id': f"left-out-{len(rows) + 1}", 'status': 'DROPPED', 'why': body.get('why'), 'required': True,
                     'subject': body.get('subject') or '', 'named_by': 'plan', 'left_out': True,
                     'picture': body.get('picture') or 'picture',
                     'reason': 'this picture was left out before it was made (' + str(body.get('why')) + '); the page is built without it'})
    return rows


def without_free_game_pictures(plan, *, request: dict, prompt: str):
    """The plan the WORKER builds from, with the generic hero and icon (media.image.generate) taken out of it when the build is a
    game made by the free path: the account is known here (game_engine_for's own test: is_game_build and free_enabled), and the
    flags are the worker's, which the contract's compile step on another host does not see. The free game makes its pictures itself
    (game_studio_art with an art plan, else drawn in code) and its page holds no <img>, so a generic picture cannot pass
    acceptance (production 2026-12-17). Each picture left out is a left-out note (why game-art when art_enabled for this account,
    else game-code), a warning log and, through rate_limited_rows, a line in the owner's evidence view; never silent. Any other
    build (a site, an app, the kit game, the free flag off or another account) gets its plan back unchanged, same object."""
    from .game_free.flag import free_enabled
    from .game_kit.builder import is_game_build
    from .game_studio_art import art_enabled
    account = (request or {}).get('user_id')
    images = [r for r in getattr(plan, 'requirements', ()) or () if r.key == IMAGE_CAPABILITY]
    if not images or not is_game_build(request) or not free_enabled(account):
        return plan
    gone = {r.id for r in images}
    needing = [r.id for r in plan.requirements if r.id not in gone and gone & set(r.dependency_ids or ())]
    if needing:
        raise ValueError(f'requirements {needing} depend on an image that a free game leaves out: refused, not guessed')
    from .capability_planner import game_subject
    why = LEFT_OUT_GAME_ART if art_enabled(account) else LEFT_OUT_GAME_CODE
    from .stage_routing import request_is_selftest
    if request_is_selftest(request):
        why = LEFT_OUT_GAME_CODE             # the self-test's game asks for no art (worker_tasks.SELFTEST_NO_PICTURES): drawn in code
    shown = game_subject(prompt or '') or 'המשחק'
    notes = tuple(left_out_note(picture=_kind(r.purpose), subject=shown, why=why) for r in images)
    _LOG.warning('IMAGE_LEFT_OUT_GAME_ART kinds=%s why=%s: the free game makes its own pictures', ','.join(_kind(r.purpose) for r in images), why)
    import dataclasses
    return dataclasses.replace(plan, requirements=tuple(r for r in plan.requirements if r.id not in gone),
                               notes=tuple(plan.notes) + notes)


def without_site_art_item_pictures(plan, *, engine, request: dict, prompt: str = ''):
    """The plan the WORKER builds from, with the capability planner's picture-per-item requirements (ITEM_PURPOSE) taken out when site_art draws
    them (the owner, 2026-12-22): on the owner's account with OMNI_SITE_ART=owner and a build that took the content route (site_content.decide
    set core.site_route), ItemArt draws a picture for each service and each dish of the price list from the customer's words, so the planner's
    own picture of the same dish would be paid a second time (and placed in no row of the library's price list). Any other build -- another
    account, the flag off, the legacy path -- gets its plan back unchanged, the same object. The account is checked FIRST (a typo in the flag
    can fail only the owner's build). Said in a plan note, never silently; the planner's gallery and hero pictures are not touched."""
    from . import site_art
    from .a4 import ITEM_PURPOSE
    every = [r for r in getattr(plan, 'requirements', ()) or () if r.key == IMAGE_CAPABILITY]
    if every and site_art.site_art_enabled((request or {}).get('user_id')) and site_art.is_engine_build(getattr(engine, 'core', engine)):
        # the website engine: no picture is asked before the brief (docs/design/site-engine.md), and the brief's plan holds every picture
        gone = {r.id for r in every}
        needing = [r.id for r in plan.requirements if r.id not in gone and gone & set(r.dependency_ids or ())]
        if needing:
            raise ValueError(f'requirements {needing} depend on a picture the website engine plans itself: refused, not guessed')
        _LOG.warning('IMAGE_TO_SITE_ENGINE count=%d: the engine makes the pictures after its brief', len(every))
        import dataclasses
        return dataclasses.replace(plan, requirements=tuple(r for r in plan.requirements if r.id not in gone),
                                   notes=tuple(plan.notes) + (f'site-engine-draws-pictures: {len(every)} planner picture(s) not asked',))
    images = [r for r in getattr(plan, 'requirements', ()) or () if r.key == IMAGE_CAPABILITY and r.purpose == ITEM_PURPOSE]
    if not images or not site_art.site_art_enabled((request or {}).get('user_id')):
        return plan
    from .stage_routing import request_is_selftest
    if request_is_selftest(request):
        return plan          # site_art asks nothing for a self-test build, so the planner's pictures, which its quote prices, stay
    route = getattr(getattr(engine, 'core', engine), 'site_route', None)
    if getattr(route, 'route', None) != 'section_library':
        return plan
    # a picture for each room, project, article, area... (anything but a dish, a product or a service) or a gallery in the brief: site_art draws
    # none of it, so the planner keeps its own pictures (review of #910; the same allow list as site_content.decide)
    from .site_content.facts import customer_text
    from .site_content.one_page import picture_per_item_in_a_gallery
    if picture_per_item_in_a_gallery(customer_text(prompt or (request or {}).get('prompt') or '')):
        return plan
    gone = {r.id for r in images}
    needing = [r.id for r in plan.requirements if r.id not in gone and gone & set(r.dependency_ids or ())]
    if needing:
        raise ValueError(f'requirements {needing} depend on an item picture that site_art draws instead: refused, not guessed')
    _LOG.warning('IMAGE_ITEMS_TO_SITE_ART count=%d: site_art draws a picture for each service and dish on the content route', len(images))
    import dataclasses
    return dataclasses.replace(plan, requirements=tuple(r for r in plan.requirements if r.id not in gone),
                               notes=tuple(plan.notes) + (f'site-art-draws-item-pictures: {len(images)} planner item picture(s) not asked',))


def rate_limited_rows(plan, evidence: dict | None) -> list[dict]:
    """One image_match-style row per image requirement the provider left out because it stayed rate limited through every
    bounded retry (capability_executor.DEGRADED_RATE_LIMITED; production 2026-12-02). The page is built without it -- the
    hero without an image is the page's own non-image hero -- and, when the customer asked for the picture, the row is
    `left_out` with its subject, which the customer's evidence view says in plain words (assets/app.js leftOutImageLines).
    `named_by` keeps the row out of the checkpoint's vision replay: no question was asked about it."""
    from .capability_executor import DEGRADED_RATE_LIMITED
    requested = {r.id: r for r in getattr(plan, 'requirements', ()) or () if r.key == IMAGE_CAPABILITY}
    rows = []
    for row in (evidence or {}).get('requirements') or ():
        rid = str(row.get('requirement_id'))
        if rid not in requested or row.get('status') != 'FAILED':
            continue
        if (row.get('verification') or {}).get('degraded') != DEGRADED_RATE_LIMITED:
            continue
        req = requested[rid]
        asked = bool(getattr(req, 'required', True))
        subject = str((req.constraints or {}).get('subject') or '').strip() or req.purpose or rid
        out = {'requirement_id': rid, 'status': 'DROPPED', 'why': DEGRADED_RATE_LIMITED, 'required': asked,
               'subject': subject, 'named_by': 'rate_limit',
               'reason': 'the image provider stayed rate limited through every retry; the page is built without this picture'}
        if asked:
            out.update(left_out=True, picture='logo' if re.search(r'\bicon\b|logo', req.purpose or '', re.I) else 'picture')
        rows.append(out)
    if rows:
        _LOG.error('IMAGE_LEFT_OUT_RATE_LIMITED count=%s requirements=%s', len(rows), [r['requirement_id'] for r in rows])
    return rows + left_out_rows(plan)


def collect(*, plan, evidence: dict | None, store, prompt: str) -> list[GeneratedImage]:
    """The verified images of the plan's image requirements, in order, with their bytes checked again."""
    from .providers.image_provider import sniff_image
    requested, purposes, subjects = _requested_ids(plan), _purposes(plan), _subjects(plan)
    if not requested or not evidence:
        return []
    found: list[tuple[str, str, dict]] = []
    for row in evidence.get('requirements') or ():
        rid = str(row.get('requirement_id'))
        if row.get('capability_key') != IMAGE_CAPABILITY or rid not in requested or row.get('status') != 'VERIFIED':
            continue
        artifacts = list((row.get('verification') or {}).get('artifacts') or ())
        for position, art in enumerate(artifacts):
            key = art.get('artifact_key') or (row.get('artifact_key') if position == 0 else None)
            if key and art.get('verified', True):
                found.append((rid, key, art))
        if not artifacts and row.get('artifact_key'):
            found.append((rid, row['artifact_key'], {}))
    if not found:
        return []
    if store is None:
        raise ValueError('generated images were verified but no artifact store is available to read them')
    per_requirement: dict[str, int] = {}
    for rid, _, _ in found:
        per_requirement[rid] = per_requirement.get(rid, 0) + 1
    seen: dict[str, int] = {}
    images = []
    for index, (rid, key, art) in enumerate(found, start=1):
        data = bytes(store.get_bytes(key))
        digest = hashlib.sha256(data).hexdigest()
        if art.get('sha256') and art['sha256'] != digest:
            raise ValueError(f'generated image {key} does not match its verified sha256')
        mime, width, height = sniff_image(data)
        # warehouse 114 (the butcher, bld_83529c13: the generated hero went into the page as 1,735,408 base64
        # characters): the page carries a web-sized rendition; `sha256` stays the digest of the verified artifact.
        # Image weight (2026-11-26): always a conversion, sized for its place -- an icon for the header, any other
        # picture for the hero, the largest place; the asset plan (a4) may give it a smaller one (fit_page).
        from .web_rendition import MIN_SHORT_SIDE, record, rendition
        source = (data, mime)
        light = rendition(data, mime, place='icon' if _kind(purposes.get(rid, 'image')) == 'icon' else 'hero',
                          label=f'generated {index}',
                          min_short=0 if _kind(purposes.get(rid, 'image')) == 'icon' else MIN_SHORT_SIDE)
        data, mime, width, height = light['data'], light['mime'], light['width'], light['height']
        _LOG.info('GENERATED_IMAGE index=%s changed=%s bytes=%s original_bytes=%s size=%sx%s step=%s', index,
                  light['changed'], len(data), light['original_bytes'], width, height, light['step'])
        seen[rid] = seen.get(rid, 0) + 1
        images.append(GeneratedImage(
            index=index, requirement_id=rid, purpose=purposes.get(rid, 'image'), mime=mime, width=width,
            height=height, sha256=digest, data=data,
            alt=alt_text(prompt, purposes.get(rid, 'image'), number=seen[rid], of=per_requirement[rid],
                         subject=subjects.get(rid)), source=source, rendition=record(light)))
    return images


# ------------------------------------------------------------------ condition 2: what the model is told

# Warehouse 118: the generated server serves the image files. The preview smoke checks it (preview_smoke._SMOKE).
# 2026-12-21 (the owner's football game): the advice used to end "e.g. mimetypes.guess_type". On python:3.11-slim there is no /etc/mime.types and Python
# 3.11's strict type table (what guess_type uses by default) has no .webp, so guess_type('a.webp') is (None, None) and a server that followed the advice
# answered application/octet-stream, which the preview smoke refuses. The map comes FIRST and guess_type is the fallback (review of #871: a hard index
# of the map raised KeyError for css, js, svg and every other file under assets/, which the smoke does not catch and a customer sees as an unstyled page).
ASSET_TYPES = {'.webp': 'image/webp', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png'}
ASSET_LOOKUP = "ASSET_TYPES.get(os.path.splitext(name)[1].lower()) or mimetypes.guess_type(name)[0] or 'application/octet-stream'"
ASSET_SERVING = ('The images are files under assets/ in the repository. The server must answer GET /assets/<name> '
                 'with the file\'s bytes (open it in binary mode) and its Content-Type (image/webp, image/jpeg or '
                 'image/png). Define '
                 f'`ASSET_TYPES = {ASSET_TYPES!r}` in the server (import os and mimetypes) and take the type of every file under assets/ with '
                 f'`kind = {ASSET_LOOKUP}`. '
                 'The map comes first because Python 3.11\'s strict type table (what mimetypes.guess_type uses by default) has no .webp and the runtime '
                 '(python:3.11-slim) has no system type table, so guess_type alone answers None for a .webp and the preview check refuses '
                 'application/octet-stream; the two fallbacks keep css, js, svg and every other file served with its real type. '
                 'Never inline an image as base64 in the page.')

def prompt_block(images: list[GeneratedImage]) -> str:
    if not images:
        return ''
    lines = ['Generated images (verified by 148AI; already paid for). Use EVERY one of them, each in a visible <img> '
             'element with its exact src marker and its exact alt text. The worker replaces each marker with the '
             'path of the image file (shown below) and puts that file in the repository before tests. Do NOT draw a '
             'replacement for these images (no SVG, canvas or CSS drawing of the subject) and do not use another '
             'image in their place. Size the element to the image proportions given; it must stay responsive '
             '(max-width: 100%; height: auto).', ASSET_SERVING]
    for img in images:
        size = f'{img.width}x{img.height} px' if img.width and img.height else 'size unknown'
        lines.append(f'- image {img.index}: src="{img.marker}"; purpose: {img.purpose}; {size}; {img.mime}; '
                     f'alt="{img.alt}"; file: {img.uri}')
    return '\n'.join(lines)


def add_generated(engine, images: list, prompt: str) -> str:
    """Bind pictures made outside the capability plan (site_art, the owner's account) as install() binds the plan's: the marker, the file under
    assets/, the prompt block and core.generated_images, so the asset plan (a4) places them like any other. No acceptance check is added: these
    pictures are optional, and an optional picture never fails a build (without it the page is as on main)."""
    if not images:
        return prompt
    core = getattr(engine, 'core', engine)
    core.repository_transform = _Transform(getattr(core, 'repository_transform', None), list(images))
    core.generated_images = list(getattr(core, 'generated_images', None) or ()) + list(images)
    return f'{prompt}\n\n{prompt_block(images)}'


# ------------------------------------------------------------------ marker <-> bytes

class _Transform:
    """Markers -> image files after generation and after every repair; the reverse for anything the model reads.
    Wraps the transform already installed (uploaded logo, right-to-left) and keeps its redaction too.
    Warehouse 118: each marker becomes `assets/148ai-image-<n>.<ext>` and that file is (re)written into the repository;
    the page carries no image bytes. An image that cannot be carried raises AssetCarryError here, at install."""

    def __init__(self, inner, images: list[GeneratedImage]):
        self._inner, self._images = inner, images
        self._carried = [img.carried for img in images]       # built now: a failure is loud before any build round
        # OMNI_BUILD_RESCUE=owner (enable_rescue): a marker built at run time is resolved too; every fix is recorded
        self.rescue, self.rescue_rows = False, []

    def __call__(self, repo):
        repo = self._inner(repo) if self._inner is not None else repo
        for carried in self._carried:
            repo = carried.place(repo)
        if self.rescue:
            repo, rows = resolve_runtime_markers(repo, self._images)
            for row in rows:
                if row not in self.rescue_rows:
                    self.rescue_rows.append(row)
        return repo

    def redact(self, repo):
        out = dict(repo)
        for carried in self._carried:
            out = carried.unplace(out)
        inner = getattr(self._inner, 'redact', None)
        return inner(out) if inner else out

    def redact_text(self, text):
        for carried in self._carried:
            text = carried.redact_text(text)
        inner = getattr(self._inner, 'redact_text', None)
        return inner(text) if inner else text

    def __getattr__(self, name):
        if self._inner is None:
            raise AttributeError(name)
        return getattr(self._inner, name)


# ------------------------------------------------------------------ condition 4: the blocking check (+ non-empty alt)

_SOURCES = ('.html', '.htm', '.js', '.jsx', '.ts', '.tsx', '.vue', '.svelte', '.py')
_IMG_TAG = re.compile(r'<img\b[^>]*>', re.I | re.S)
_ALT = re.compile(r'\balt\s*=\s*(?:\{\s*)?(["\'`])(.*?)\1', re.I | re.S)


def _strip_comments(path: str, source: str) -> str:
    if path.endswith('.py'):
        try:
            source = tokenize.untokenize(t for t in tokenize.generate_tokens(io.StringIO(source).readline)
                                         if t.type != tokenize.COMMENT)
        except (tokenize.TokenError, IndentationError):
            return ''
    return re.sub(r'<!--.*?-->|/\*.*?\*/|^\s*//[^\n]*', '', source, flags=re.S | re.M)


def _names_the_image(src: str, img: GeneratedImage) -> bool:
    """True when an <img src> names this image: its marker, or its file path in any form repository_assets.names_file
    accepts ('assets/x', './assets/x', '/assets/x', with or without a query or fragment)."""
    from .repository_assets import names_file
    return src == img.marker or names_file(src, img.uri)


def placement(repo: dict, img: GeneratedImage) -> str:
    """'ok', 'missing' (no visible <img> with this image) or 'no_alt' (used, but every use has an empty alt)."""
    used = False
    for path, source in repo.items():
        if not isinstance(source, str) or not path.lower().endswith(_SOURCES):
            continue
        for tag in _IMG_TAG.findall(_strip_comments(path, source)):
            src = re.search(r'\bsrc\s*=\s*(?:\{\s*)?(["\'`])(.*?)\1', tag, re.I | re.S)
            if not src or not _names_the_image(src.group(2), img):
                continue
            used = True
            alt = _ALT.search(tag)
            if alt and alt.group(2).strip():
                return 'ok'
    return 'no_alt' if used else 'missing'


def rescued_placement(repo: dict, img: GeneratedImage, helpers: dict) -> str:
    """placement(), with the helpers of runtime_helpers (OMNI_BUILD_RESCUE=owner only): an <img> whose src is a call of
    a helper that returns the image's file path, with the image's number as a literal (`src="{img(1)}"`), names the image
    too. A helper that returns the whole <img> tag is NOT credited (round 5 of #755): it behaves as with the flag off."""
    state = placement(repo, img)
    if state == 'ok' or not helpers:
        return state
    used = state == 'no_alt'
    for path, source in repo.items():
        if not isinstance(source, str) or not path.lower().endswith(_SOURCES):
            continue
        for tag in _IMG_TAG.findall(_strip_comments(path, source)):
            src = re.search(r'\bsrc\s*=\s*(?:\{\s*)?(["\'`])(.*?)\1', tag, re.I | re.S)
            if not _helper_src_names(src, tag, img, helpers):
                continue
            used = True
            alt = _ALT.search(tag)
            if alt and alt.group(2).strip():
                return 'ok'
    return 'no_alt' if used else 'missing'


# ------------------------------------------------------------------ OMNI_BUILD_RESCUE=owner: markers built at run time
# The owner's build bld_590d9bc2 (2026-12-14): the model built every image address in a helper of pages.py,
# f'148ai-asset://image/{n}'. CarriedImage.place replaces only a LITERAL marker ('148ai-asset://image/1'), so the page
# served the raw address (visual QA: GET /148ai-asset://image/1 -> 404), the static check found no <img> naming the image
# ('Generated image 1 (hero) is not on the page'), and six repair rounds never touched it. With the flag, the platform
# rewrites such a template to the file path the transform writes (assets/148ai-image-{n}.<ext>), and the placement check
# reads a helper call with a literal number as the image it returns. What cannot be rewritten safely (the images have
# different file types, or the address is glued with +) is recorded and left to the gates, which still fail loudly.
# F2 of the review of #755 (2026-12-14): only a template that really formats the number is rewritten or read as a helper
# -- `{n}` in an f-string, `${n}` in a JS template literal, `%d` followed by the `%` operator, `{}`/`{n}` followed by
# `.format(` -- and only when the template stands alone in its string (after it: the end of the string, a quote, a space,
# `)` or `>`; before it: the start of the string, a quote, `=`, `(` or a space). So the rewritten address can hold no
# `..`, no scheme and no slash outside the fixed prefix. Anything else ('148ai-asset://image/{n}' without the f, `%s`
# with a slug, `{n}/../x`) stays as written, is recorded as not resolved, and the asset-marker gate fails as on main.
_PLACEHOLDER = r'(?P<ph>\{\s*(?P<v1>\w*)\s*\}|\$\{\s*(?P<v2>\w+)\s*\}|%d)'
_RUNTIME_MARKER = re.compile(re.escape(MARKER_PREFIX) + _PLACEHOLDER)
_ANY_RUNTIME_MARKER = re.compile(re.escape(MARKER_PREFIX) + r'(?:\{[^{}\n]{0,60}\}|\$\{[^{}\n]{1,60}\}|%[a-z])')
# a reference to an image file: at the start of the text or after a quote, `(`, `=` or a space, optionally ./ ../ or /
# -- never inside another address (https://cdn.example.com/assets/148ai-image-1.png is not the image; F6 of the review)
_FILE_REF = re.compile(r'(?<![^"\'(=\s])(?P<pre>(?:\.{1,2}/)*/?)assets/148ai-image-(\d{1,3})\.(webp|jpe?g|png)\b')
_TEMPLATE_REF = re.compile(r'assets/148ai-image-' + _PLACEHOLDER + r'\.(?:webp|jpe?g|png)')
_LITERAL = re.compile(r'''(?:(?<![\w])([rRbBuUfF]{1,2})|)("""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'|`(?:\\.|[^`\\])*`|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')''')
_BEFORE_OK, _AFTER_OK = frozenset('"\'=( \t'), frozenset('"\')>')   # no space after: `{n} /../x` is not the path


def _formatted(text: str, pattern, first: str | None = None):
    """(match, body_start, body_end) of every match of `pattern` (with the group 'ph') inside a string literal of `text`
    that really formats it (see _PLACEHOLDER above), standing alone in that string. `first`: the helper's first parameter;
    when given, the template must format exactly that name."""
    for lit in _LITERAL.finditer(text):
        prefix, quoted = (lit.group(1) or '').lower(), lit.group(2)
        q = quoted[:3] if quoted[:3] in ('"""', "'''") else quoted[0]
        start, end = lit.start(2) + len(q), lit.end(2) - len(q)
        after = text[lit.end():lit.end() + 80]
        for m in pattern.finditer(text, start, end):
            ph, var = m.group('ph'), m.group('v1') or m.group('v2')
            if 'b' in prefix:
                continue
            if ph.startswith('${'):
                ok = q == '`'
            elif ph == '%d':
                ok = 'f' not in prefix and q != '`' and re.match(r'\s*%\s*(\w+)', after) is not None
                var = (re.match(r'\s*%\s*(\w+)', after) or [None, None])[1] if ok else None
            elif 'f' in prefix:
                ok = q != '`' and bool(var)
            else:
                fmt = re.match(r'\s*\.format\(\s*(\w+)\s*\)', after)
                ok = q != '`' and fmt is not None and (not var or var == fmt.group(1))
                var = fmt.group(1) if fmt else None
            if not ok or (first is not None and var != first):
                continue
            if m.start() > start and text[m.start() - 1] not in _BEFORE_OK:
                continue
            if m.end() < end and text[m.end()] not in _AFTER_OK:
                continue
            yield m, start, end
_HELPER_CALL = re.compile(r'^\$?\{\s*(\w+)\(\s*(\d+)\s*[,)]')
_JSX_HELPER_SRC = re.compile(r'\bsrc\s*=\s*\{\s*(\w+)\(\s*(\d+)\s*[,)]')
_DEFS = re.compile(r'^[ \t]*def[ \t]+(\w+)[ \t]*\(\s*(\w*)|\bfunction[ \t]+(\w+)[ \t]*\(\s*(\w*)|'
                   r'\b(?:const|let|var)[ \t]+(\w+)[ \t]*=[ \t]*(?:function[ \t]*)?\(?\s*(\w*)[^=\n]*=>|'
                   r'^(\w+)[ \t]*=[ \t]*lambda[ \t]+(\w*)[ \t]*:|'
                   r'\b(?:(?:const|let|var)[ \t]+)?(\w+)[ \t]*=[ \t]*function[ \t]*\(\s*(\w*)', re.M)


def _helper_src_names(src, tag: str, img: GeneratedImage, helpers: dict) -> bool:
    """True when the <img>'s src is a call of a path helper (runtime_helpers kind 'src') with this image's number."""
    call = (_HELPER_CALL.match(src.group(2)) if src else None) or _JSX_HELPER_SRC.search(tag)
    return bool(call) and helpers.get(call.group(1), {}).get('kind') == 'src' and int(call.group(2)) == img.index


def _is_test(path: str) -> bool:
    from .asset_markers import is_test_file
    return is_test_file(path)


def resolve_runtime_markers(repo: dict, images: list[GeneratedImage]) -> tuple[dict, list[dict]]:
    """(repository, rows): every marker template in a served, non-test file that really formats the image number (see
    _formatted) rewritten to the images' file path, and every reference to an image file with the wrong extension
    pointed at the real file. A given non-marker URL is never touched, nor a file name inside one (_FILE_REF). Each change is one row {'file', 'fix', ...}; a template that could not be rewritten is a row too."""
    from .asset_markers import SERVED
    from .repository_assets import is_envelope
    exts = sorted({img.uri.rsplit('.', 1)[-1] for img in images})
    by_index = {img.index: img for img in images}
    out, rows = dict(repo), []
    for path in sorted(repo):
        text = repo[path]
        if not isinstance(text, str) or is_envelope(text) or not path.lower().endswith(SERVED) or _is_test(path):
            continue
        new = text
        spans = [m.span('ph') for m, _, _ in _formatted(new, _RUNTIME_MARKER)]
        if spans and len(exts) == 1:
            for a, b in reversed(spans):                   # the marker prefix ends where the placeholder starts
                p0 = a - len(MARKER_PREFIX)
                new = new[:p0] + 'assets/148ai-image-' + new[a:b] + '.' + exts[0] + new[b:]
            rows.append({'file': path, 'fix': 'runtime_marker_resolved', 'count': len(spans)})
        elif spans:
            rows.append({'file': path, 'fix': 'runtime_marker_not_resolved',
                         'why': f'the images have different file types ({", ".join(exts)})'})
        if _ANY_RUNTIME_MARKER.search(new):                # a template that does not really format the number: kept
            rows.append({'file': path, 'fix': 'runtime_marker_not_resolved',
                         'why': 'the address is not formatted from the image number alone (an f-string {n}, a template '
                                'literal ${n}, % n or .format(n)); it is left as written'})

        def real_file(m):
            img = by_index.get(int(m.group(2)))
            ref = m.group(0)[len(m.group('pre')):]
            if img is None or ref == img.uri:
                return m.group(0)
            rows.append({'file': path, 'fix': 'file_extension', 'from': ref, 'to': img.uri})
            return m.group('pre') + img.uri
        new = _FILE_REF.sub(real_file, new)
        out[path] = new
    return out, rows


# ------------------------------------------------------------------ a path helper: a fail-closed ALLOWLIST
# The same hole (a helper whose return continues, or another function's return credited to it) came back in four reviews
# of #755, so a SRC helper is credited only in the ALLOWLISTED structural forms below, found by its exact NAME, and only
# when that name is bound exactly once in ALL the served files. Anything else is refused: the helper is unknown, the
# placement check says `missing`, and the gates fail as on main. A helper that returns the whole <img> tag is not credited
# at all. What the allowlist does NOT see (known limits, STATUS.md): a JS name shadowed by a parameter, catch, for-of or
# destructuring; a Python rebinding the parser cannot see (star import, globals(), setattr, match-case). Visual QA
# `broken_image` is the remaining production guard and is not verified.
#   Python: a module-level `def NAME(first, ...)` with no decorator, no async, whose whole body is a single Return (after an
#     optional docstring) of exactly the asset string, `'..{}'.format(first)` or `'..%d' % first`; or `NAME = lambda first:`
#     with exactly that value. NAME is bound once in the whole file (no second def, assignment, import, parameter, global),
#     no walrus in it, and the value formats only `first`.
#   JS/JSX/HTML: `function NAME(first) {`, `[const|let|var] NAME = function (first) {` (body: exactly one return) or
#     `[const|let|var] NAME = (first) => ` / `first =>` (a block with exactly one return, or an expression body), whose value is
#     exactly the template literal, in 0-3 balanced pairs of parentheses, then only `;` and a comment before the closing
#     brace, or before a line that does not continue the expression.
_PY_HELPER_NODES = ('FunctionDef', 'AsyncFunctionDef', 'ClassDef')


def _py_value_is(v, first: str, want: tuple, span) -> bool:
    import ast
    if span(v) != want:
        return False
    if isinstance(v, ast.JoinedStr):
        return all(isinstance(x, ast.Constant) or (isinstance(x, ast.FormattedValue) and isinstance(x.value, ast.Name)
                                                  and x.value.id == first and x.conversion == -1 and x.format_spec is None)
                   for x in v.values)
    if isinstance(v, ast.Constant):
        return isinstance(v.value, str)
    return False


def _py_bound_count(tree, name: str) -> int:
    import ast
    bound = 0
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.name == name:
            bound += 1
        elif isinstance(n, ast.Name) and n.id == name and isinstance(n.ctx, (ast.Store, ast.Del)):
            bound += 1
        elif isinstance(n, ast.arg) and n.arg == name:
            bound += 1
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            bound += sum(1 for al in n.names if (al.asname or al.name.split('.')[0]) == name)
        elif isinstance(n, (ast.Global, ast.Nonlocal)) and name in n.names:
            bound += 1
    return bound


def _js_bound_count(text: str, name: str) -> int:
    """Bindings of `name` in JS/TS text, each counted once by the position of the name: `NAME =` (any assignment),
    `function NAME` followed by anything (generics, typed parameters, default parameters with calls), and a method
    `NAME<..>(..): T {`. A `-` before the name (an HTML attribute `data-img=`) is not a binding."""
    n = re.escape(name)
    at = {m.start() for m in re.finditer(r'(?<![\w.$-])' + n + r'\s*(?:\*\*|<<|>>>?|[-+*/%&|^])?=(?![=>])', text)}
    at |= {m.start(1) for m in re.finditer(r'\bfunction\s*\*?\s*(' + n + r')(?![\w$])', text)}
    at |= {m.start() for m in re.finditer(r'(?<![\w.$-])' + n + r'\s*(?:<[^>\n]*>)?\s*\((?:[^()]|\([^()]*\))*\)\s*(?::[^{;=\n]*)?\{', text)}
    return len(at)


def _bound_once_in_repo(repo: dict, name: str) -> bool:
    """Round 5 of #755: the page calls the helper by its bare name, so the name must be bound exactly once in ALL the served,
    non-test files (Python by its parse tree, JS/JSX/HTML by text); a file that does not parse, or a second binding anywhere
    (a foreign `img` in another file), refuses the helper."""
    import ast
    from .asset_markers import SERVED
    total = 0
    for path, source in repo.items():
        if not isinstance(source, str) or not path.lower().endswith(SERVED) or _is_test(path):
            continue
        low = path.lower()
        if low.endswith('.py'):
            try:
                total += _py_bound_count(ast.parse(source), name)         # the RAW source: a comment strip must not hide a def
            except (SyntaxError, ValueError, RecursionError):
                return False
        elif low.endswith(('.js', '.mjs', '.cjs', '.jsx', '.ts', '.tsx', '.vue', '.svelte', '.html', '.htm')):
            total += _js_bound_count(source, name)                    # the RAW text: a commented-out binding refuses (fail closed)
    return total == 1


def _py_src_helper(text: str, name: str, first: str, a: int, b: int) -> bool:
    """Python: NAME is a module-level def or lambda assignment of exactly the form above whose value is text[a:b] (prefix
    included)."""
    import ast
    if not first:
        return False
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return False
    bound = _py_bound_count(tree, name)
    tops = [t for t in tree.body
            if (isinstance(t, ast.FunctionDef) and t.name == name)
            or (isinstance(t, ast.Assign) and len(t.targets) == 1 and isinstance(t.targets[0], ast.Name)
                and t.targets[0].id == name and isinstance(t.value, ast.Lambda))]
    if bound != 1 or len(tops) != 1 or any(isinstance(n, ast.NamedExpr) for n in ast.walk(tops[0])):
        return False
    top = tops[0]
    fn = top if isinstance(top, ast.FunctionDef) else top.value
    args = fn.args
    if (top.decorator_list if isinstance(top, ast.FunctionDef) else []) or args.vararg or args.kwarg or args.kwonlyargs:
        return False
    params = [x.arg for x in args.posonlyargs + args.args]
    if not params or params[0] != first:
        return False
    if isinstance(top, ast.FunctionDef):
        body = list(top.body)
        if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                and isinstance(body[0].value.value, str):
            body = body[1:]
        if len(body) != 1 or not isinstance(body[0], ast.Return) or body[0].value is None:
            return False
        v = body[0].value
    else:
        v = fn.body
    data = text.encode('utf-8')
    starts, off = [0], 0
    for ln in data.split(b'\n')[:-1]:
        off += len(ln) + 1
        starts.append(off)
    want = (len(text[:a].encode('utf-8')), len(text[:b].encode('utf-8')))

    def span(n):
        return (starts[n.lineno - 1] + n.col_offset, starts[n.end_lineno - 1] + n.end_col_offset)
    if _py_value_is(v, first, want, span):
        return True
    if (isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute) and v.func.attr == 'format'
            and isinstance(v.func.value, ast.Constant) and span(v.func.value) == want
            and len(v.args) == 1 and not v.keywords and isinstance(v.args[0], ast.Name) and v.args[0].id == first):
        return True
    return (isinstance(v, ast.BinOp) and isinstance(v.op, ast.Mod) and isinstance(v.left, ast.Constant)
            and span(v.left) == want and isinstance(v.right, ast.Name) and v.right.id == first)


def _js_src_helper(text: str, name: str, first: str, lit: str, lit_at: int) -> bool:
    """JS/JSX/HTML: NAME is bound once in the file, and text up to the template literal `lit` (at `lit_at`) is exactly one
    of the headers above, and what follows it is exactly the allowed tail."""
    if not first or not re.fullmatch(r'[A-Za-z_$][\w$]*', name):
        return False
    n, f = re.escape(name), re.escape(first)
    if _js_bound_count(text, name) != 1:
        return False
    head_block = re.compile(r'(?:function\s+' + n + r'\s*\(\s*' + f + r'\s*\)'
                            r'|(?:(?:const|let|var)\s+)?' + n + r'\s*=\s*function\s*\(\s*' + f + r'\s*\)'
                            r'|(?:(?:const|let|var)\s+)?' + n + r'\s*=\s*(?:\(\s*' + f + r'\s*\)|' + f + r')\s*=>)\s*\{\s*return\s*')
    head_expr = re.compile(r'(?:(?:const|let|var)\s+)?' + n + r'\s*=\s*(?:\(\s*' + f + r'\s*\)|' + f + r')\s*=>\s*')
    rest = text[lit_at + len(lit):]
    for head, block in ((head_block, True), (head_expr, False)):
        for m in head.finditer(text):
            if m.start() > 0 and (text[m.start() - 1].isalnum() or text[m.start() - 1] in '_$.'):
                continue
            gap = text[m.end():lit_at]
            for k in range(4):                       # k balanced pairs of parentheses around the literal
                if not re.fullmatch(r'(?:\(\s*){%d}' % k, gap):
                    continue
                t = re.match(r'(?:\s*\)){%d}[ \t]*(;?)[ \t]*(?://[^\n]*)?' % k, rest)
                if not t:
                    continue
                after = rest[t.end():]
                if block:
                    if re.match(r'\s*\}', after):
                        return True
                elif t.group(1) or not after.strip():
                    return True
                elif after[:1] in '\r\n':           # no `;`: the next code line must not continue the expression
                    nxt = after.lstrip()
                    if not nxt or (nxt[0] not in ')};' and not _CONTINUES.match(nxt)):
                        return True
    return False


_CONTINUES = re.compile(r"""[-+*/%.?:,|&^=<>!~\[({"'`@]|(?:in|is|if|else|and|or|not|for|instanceof|of|as)\b""")


def _src_helper(path: str, text: str, name: str, first: str, start: int, end: int) -> bool:
    """True when `name` is a path helper of the allowlisted forms whose whole value is the string text[start-q:end+q]."""
    q = 3 if text[start - 3:start] in ('"""', "'''") else 1
    if path.lower().endswith('.py'):
        a = start - q
        while a > 0 and text[a - 1] in 'rRuUfFbB':
            a -= 1
        return _py_src_helper(text, name, first, a, end + q)
    return _js_src_helper(text, name, first, text[start - q:end + q], start - q)


def runtime_helpers(repo: dict) -> dict:
    """{name: {'kind': 'src'|'tag', 'alt': bool}} of every function in a served, non-test file whose first parameter
    fills an image file-path template: 'src' when it returns the path, 'tag' when the template is the src of an <img>
    it writes ('alt': that tag has a non-empty alt, a literal or a placeholder)."""
    from .asset_markers import SERVED
    found: dict = {}
    for path, source in repo.items():
        if not isinstance(source, str) or not path.lower().endswith(SERVED) or _is_test(path):
            continue
        text = _strip_comments(path, source) or source
        defs = [(m.start(), next(g for g in (m.group(1), m.group(3), m.group(5), m.group(7), m.group(9)) if g),
                 next((g for g in (m.group(2), m.group(4), m.group(6), m.group(8), m.group(10)) if g is not None), ''))
                for m in _DEFS.finditer(text)]
        for d_at, name, first in defs:
            nxt = min([d[0] for d in defs if d[0] > d_at] + [len(text)])
            for ref, start, end in _formatted(text[:nxt], _TEMPLATE_REF, first):
                if ref.start() < d_at:
                    continue
                opening = text.rfind('<img', start, ref.start())
                in_tag = opening != -1 and '>' not in text[opening:ref.start()]
                if not in_tag and (ref.start(), ref.end()) == (start, end) \
                        and _src_helper(path, text, name, first, start, end):
                    found.setdefault(name, {'kind': 'src', 'alt': False})
                # a template inside an <img> tag (a helper that returns the whole tag) is not credited: no structural check
    return {name: h for name, h in found.items() if _bound_once_in_repo(repo, name)}


def enable_rescue(engine) -> dict | None:
    """OMNI_BUILD_RESCUE=owner: the transform resolves markers built at run time and the placement check reads helper
    calls. None when this build has no generated images (nothing installed)."""
    from .behavior_acceptance import find_in_chain       # both are wrapped by later installs (asset markers, gates)
    core = getattr(engine, 'core', engine)
    transform = find_in_chain(getattr(core, 'repository_transform', None), _Transform)
    executor = find_in_chain(getattr(core, 'executor', None), GeneratedImagesExecutor)
    if transform is None or executor is None:
        return None
    transform.rescue = True
    executor.helpers = True
    return {'images': len(transform._images), 'fixes': transform.rescue_rows}


_HERO_OPEN = re.compile(r'<(?:header|section|div|figure)\b[^>]*\b(?:class|id)\s*=\s*["\'][^"\']*hero[^"\']*["\'][^>]*>',
                        re.I | re.S)
_HERO_END = re.compile(r'</(?:section|header)\s*>|<section\b', re.I)
_SVG_TAG = re.compile(r'<svg\b([^>]*)>(.*?)</svg\s*>', re.I | re.S)
_SVG_DRAWING_CHARS = 600           # an inline SVG longer than this, or sized from 200px up, is a drawing, not a glyph
_SVG_DRAWING_PX = 200


def hero_svg_stands_in(repo: dict) -> bool:
    """True when the page's hero block holds an inline <svg> drawing and no <img>: the code model drew a vector hero
    where the platform's image belongs (production 2026-11-30, bld_28fdcdc4). A small glyph (a badge, an icon in the
    hero's own text) is not a drawing: it is told apart by its size, not by its absence."""
    for path, source in repo.items():
        if not isinstance(source, str) or not path.lower().endswith(_SOURCES):
            continue
        text = _strip_comments(path, source)
        for opening in _HERO_OPEN.finditer(text):
            rest = text[opening.end():opening.end() + 8000]
            end = _HERO_END.search(rest)
            block = rest[:end.start()] if end else rest
            if _IMG_TAG.search(block):
                continue
            for svg in _SVG_TAG.finditer(block):
                sizes = [int(n) for n in re.findall(r'(?:width|height)\s*=\s*["\']?(\d{1,4})(?![\d%])', svg.group(1))]
                box = re.search(r'viewBox\s*=\s*["\'][^"\']*?\s([\d.]+)\s+([\d.]+)["\']', svg.group(1), re.I)
                if box:
                    sizes += [int(float(v)) for v in box.groups()] if not sizes else []
                if len(svg.group(0)) > _SVG_DRAWING_CHARS or any(n >= _SVG_DRAWING_PX for n in sizes):
                    return True
    return False


class GeneratedImagesExecutor:
    def __init__(self, inner, images: list[GeneratedImage], main: frozenset = frozenset()):
        self._inner, self.images, self._main = inner, images, frozenset(main)
        self.helpers = False          # OMNI_BUILD_RESCUE=owner (enable_rescue): helper calls name an image too

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def execute(self, *, repository, spec):
        report = self._inner.execute(repository=repository, spec=spec)
        problems = []
        helpers = runtime_helpers(repository) if self.helpers else None
        for img in self.images:
            state = placement(repository, img)
            if helpers is not None and state != 'ok':     # OMNI_BUILD_RESCUE=owner (enable_rescue)
                state = rescued_placement(repository, img, helpers)
            if state == 'missing' and img.requirement_id in self._main and hero_svg_stands_in(repository):
                # a drawn hero in place of the planned image fails the build, never a warning (2026-11-30)
                problems.append(AcceptanceFailure(ACCEPTANCE_ID, (
                    f'Generated image {img.index} ({img.purpose}) is not on the page: the hero holds an inline <svg> '
                    f'drawing in its place. Remove the drawing and add a visible <img src="{img.marker}" '
                    f'alt="{img.alt}">; an inline SVG is for badges and small icons only.')))
            elif state == 'missing':
                problems.append(AcceptanceFailure(ACCEPTANCE_ID, (
                    f'Generated image {img.index} ({img.purpose}) is not on the page. Add a visible <img '
                    f'src="{img.marker}" alt="{img.alt}">; do not draw a replacement.')))
            elif state == 'no_alt':
                problems.append(AcceptanceFailure(ACCEPTANCE_ID, (
                    f'Generated image {img.index} ({img.purpose}) has an empty or missing alt. Use '
                    f'alt="{img.alt}".')))
        if not problems:
            return report
        return ExecutionReport(False, tuple(report.failures) + tuple(problems), report.build_log)


def _without_icon_when_logo_uploaded(engine, prompt: str, images: list) -> list:
    """The customer's uploaded logo is the brand image (it wins over a generated icon). A generated icon is dropped from
    the build -- the page would otherwise be asked for two brand images, and the checker would fail the one the page
    does not show -- and the drop is loud: a warning in the log and `core.generated_icons_dropped` in the evidence."""
    from .uploaded_assets import _BINDING
    if not _BINDING.search(prompt or ''):
        return images
    icons = [i for i in images if _kind(i.purpose) == 'icon']
    if not icons:
        return images
    dropped = [{'marker': i.marker, 'requirement_id': i.requirement_id, 'purpose': i.purpose, 'sha256': i.sha256,
                'why': 'the customer uploaded a logo, which is the header brand image and wins over a generated icon'}
               for i in icons]
    _LOG.warning('GENERATED_ICON_DROPPED_UPLOADED_LOGO count=%s markers=%s', len(dropped), [d['marker'] for d in dropped])
    getattr(engine, 'core', engine).generated_icons_dropped = dropped
    return [i for i in images if i not in icons]


def _verify_saying_retried(verify, retry_rows):
    """image_match.verify, with what a block says about the retry: both verdicts and the retry rows in its evidence, and
    its message naming the retry (the owner, 2026-11-30: a second mismatch is reported loudly)."""
    def checked(vision, images, subjects, context=None):
        try:
            return verify(vision, images, subjects, context)
        except Exception as exc:
            from .image_retry import annotate
            if getattr(exc, 'evidence', None) is not None:
                annotate(exc.evidence.get('image_match') or [], retry_rows)
                exc.evidence['image_retry'] = retry_rows
                if any(r.get('status') == 'REGENERATED' for r in retry_rows):
                    raise type(exc)(f'{exc} -- after one retry with the subject clarified', evidence=exc.evidence) from exc
            raise
    return checked


def install(engine, *, prompt: str, plan, evidence: dict | None, store, vision=None, retrier=None) -> str:
    """Bind the plan's verified images into the build. Returns the prompt the engine builds from (unchanged when
    the plan asked for no image).

    Lens 11 / I-01 (Michael 2026-11-14): with a `vision` gateway, every image is first checked against the subject
    the customer asked for (image_match.verify) -- BEFORE any code is generated, so a wrong picture costs one vision
    call, not a build. A mismatch, or a check that cannot run, raises image_match.ImageDoesNotMatch.

    `retrier` (image_retry.ImageRetrier; the owner, 2026-11-30): a picture the customer asked for that does not match is
    made once more, with the subject clarified, before the check above judges the pictures; a second mismatch is the
    check's loud failure, as before, with both verdicts in the evidence."""
    images = collect(plan=plan, evidence=evidence, store=store, prompt=prompt)
    if not images:
        return prompt
    images = _without_icon_when_logo_uploaded(engine, prompt, images)
    if not images:
        return prompt
    if vision is not None:
        from .image_match import check_optional, check_secondary, verify
        core = getattr(engine, 'core', engine)
        # A picture the customer asked for is judged as before: a mismatch, or a check that cannot run, stops the
        # build. The default hero nobody asked for (DECISIONS 5) is optional by the owner's decision, so it is never
        # a reason to fail: it is kept only if it was checked and matches, and otherwise dropped from the build.
        wanted = _required_ids(plan)
        # The owner, 2026-11-30 (bld_0e1609ea): only the MAIN picture the customer asked for stops the build. An icon, a
        # picture of one item or a second take is secondary: checked, and left out of the page when it does not match.
        main = _main_ids(plan)
        context = judge_context(plan, prompt)
        retry_rows = []
        if retrier is not None:
            from .image_retry import annotate, first_pass
            images, retry_rows, vision = first_pass(vision, images, wanted=wanted, subjects=_subjects(plan),
                                                    retrier=retrier, context=context)      # the new picture stands in its slot
            core.image_retry = retry_rows
        asked_for = [i for i in images if i.requirement_id in wanted and i.requirement_id in main]
        secondary = [i for i in images if i.requirement_id in wanted and i.requirement_id not in main]
        by_default = [i for i in images if i.requirement_id not in wanted]
        if retry_rows:
            verify = _verify_saying_retried(verify, retry_rows)
        verdicts = verify(vision, asked_for, _subjects(plan), context)
        kept_secondary, secondary_verdicts = check_secondary(vision, secondary, _subjects(plan), context)
        verdicts = verdicts + secondary_verdicts
        kept, optional_verdicts = check_optional(vision, by_default, _subjects(plan), context)
        if retry_rows:
            annotate(verdicts, retry_rows)
        core.image_match = verdicts + optional_verdicts
        dropped = [v for v in optional_verdicts if v['status'] == 'DROPPED']
        if dropped:
            _LOG.info('IMAGE_DROPPED_NOT_SHOWN count=%s reasons=%s', len(dropped),
                      '; '.join(str(v.get('reason'))[:80] for v in dropped))
        images = [i for i in images if i in asked_for or i in kept or i in kept_secondary]
        if not images:
            return prompt
    core = getattr(engine, 'core', engine)
    core.repository_transform = _Transform(getattr(core, 'repository_transform', None), images)
    core.executor = GeneratedImagesExecutor(core.executor, images, _main_ids(plan))
    core.generated_images = images
    return f'{prompt}\n\n{prompt_block(images)}'
