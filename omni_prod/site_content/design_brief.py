"""The design brief: what the website crew's art director writes before anything is drawn (the owner, 2026-12-11).

The table (vertical_palettes.json, directions.json, the name hash that picks a font pair and a layout) decided the look
of every library site. The art director decides it from the customer's own words instead, and writes the decision as
one JSON document, schema `148ai.design_brief/1`. This module is that document and nothing else: its shape, the checks a
program makes on it, the design contract it locks, and its fingerprint. No model call is made here.

The brief drives only what the renderer already accepts, so the renderer is unchanged:

  idea, quote     one concrete idea in Hebrew, and the words of the customer it rests on -- VERBATIM from the customer's text
                  (validate refuses an idea with no quote: iron law 9, every claim has its source, and the cheapest check
                  there is against a site that could be any business's)
  palette         primary, accent, background, ink: each pair checked for contrast, never silently corrected
  fonts           one display and one body family of the font library's allowed list (omni_prod/typography), both
                  covering the script, the body a text face, both served in the weights the page loads
  sections        the page's order, each with the job it must do; every section the page must have, only sections the
                  platform offers (a section with no basis in the customer's facts is not here)
  layout          the five switches of section_library.LAYOUTS
  hero_art        one of section_library.ARTS, or "none"
  placement       one of section_library.PLACEMENTS (the customer's own words about pictures still win)
  direction       one of the four art directions (formal, warm, bold, elegant)
  signature       the one distinctive element of this site, `voice` the copywriter's guide, `not` what this site will not be

A brief that names a fact the platform fills (a phone, an e-mail, an address, hours) is refused: the brief is read by the
copywriter and recorded in the evidence, and facts reach a page only from the fact sheet.

Two profiles (the owner, 2026-12-14: "the design crew must be in EVERY build ... ONE route"):
  library   the section library's renderer draws the page: every key above
  code      the code builder writes the page (site_content/crew_stage.py): the renderer's switches (layout, hero_art,
            placement) are not part of the brief (no renderer reads them), and `sections` are the approved brief's screens
            (its Screens line), each with the job it must do, in the approved order; with no Screens line the director
            names the screens itself (unique names, bounded)
"""
from __future__ import annotations

import hashlib
import json
import re

SCHEMA = '148ai.design_brief/1'
SCHEMA2 = '148ai.design_brief/2'      # the website engine's brief (docs/design/site-engine.md section 2; SITE profile, validate_site)
CONTRACT_SOURCE = 'art_director'
COLOUR_ROLES = ('primary', 'accent', 'background', 'ink')
LAYOUT_AXES = ('hero', 'services', 'process', 'faq', 'testimonials')
KEYS = ('schema', 'idea', 'quote', 'direction', 'palette', 'fonts', 'sections', 'layout', 'hero_art', 'placement',
        'signature', 'voice', 'not')
# bounds, in characters (CLAUDE.md section 3: every bound is stated)
IDEA = (24, 280)
QUOTE = (8, 200)
GOAL = (8, 220)
SIGNATURE = (12, 240)
VOICE = (24, 400)
NOT_ITEMS = (2, 5)
NOT_TEXT = (6, 140)
MAX_SECTIONS = 12
LIBRARY, CODE = 'library', 'code'
SITE = 'site'                  # the engine's brief /2 (validate_site); not a profile of validate()
PROFILES = (LIBRARY, CODE)
CODE_KEYS = tuple(k for k in KEYS if k not in ('layout', 'hero_art', 'placement'))
SCREEN_NAME = (2, 60)          # a screen's name, when the director names the screens itself (code profile, no Screens line)

_HEX = re.compile(r'#[0-9a-fA-F]{6}')
_HEBREW = re.compile(r'[֐-׿]')
_LETTER = re.compile(r'[^\W\d_]', re.U)
_QUOTES = str.maketrans('', '', '"\'״׳“”‘’`«»')
# Stock phrasing no designer would sign: the art director is told to refuse it, and the check is here too, because a
# prompt is a request and this is a program. Each is a regular expression over the brief's free text.
STOCK = (
    r'פתרונות מתקדמים', r'שירות (?:אישי ומקצועי|מקצועי ואישי)', r'איכות ללא פשרות', r'ברוכים הבאים', r'הבחירה הנכונה',
    r'חוויה ייחודית', r'(?:נקי ומודרני|מודרני ונקי)', r'עיצוב מודרני', r'(?:מקצועיות ואמינות|אמינות ומקצועיות)',
    r'מובילים בתחום', r'פתרון מושלם', r'מצוינות', r'state[- ]of[- ]the[- ]art', r'cutting[- ]edge',
    r'(?:modern and clean|clean and modern)', r'(?:professional and reliable|reliable and professional)',
)
_STOCK = re.compile('|'.join(f'(?:{p})' for p in STOCK), re.I)


def _problem(path: str, code: str, why: str) -> dict:
    return {'path': path, 'code': code, 'why': why}


def squash(text: str) -> str:
    """A text as the quote check reads it: quotation marks removed, white space collapsed, case folded."""
    return ' '.join(str(text or '').translate(_QUOTES).split()).casefold()


def _ratio(a: str, b: str) -> float:
    """WCAG contrast, unrounded: the design contract moves a colour only when this is below its minimum."""
    from ..g_apple import contract as C
    la, lb = sorted((C.luminance(a), C.luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _fonts_library() -> dict:
    from .. import typography as T
    return T._LIBRARY['families']          # the allowed list; read here, never copied (law 9)


def font_entry(family: str, role: str, script: str) -> tuple[dict | None, str | None]:
    """(the family's allowed-list entry, why it cannot be used for this role) -- one of the two is None. The page loads
    both weights 400 and 700 of a family, except a family the library marks single-weight (directions.json), which loads
    400 only; a family served in neither shape cannot be asked for from the renderer, whatever its looks."""
    from .. import typography as T
    from ..section_library import DIRECTIONS
    entry = _fonts_library().get(family)
    if entry is None:
        return None, f'{family!r} is not on the font library\'s allowed list'
    if script not in entry['scripts']:
        return None, f'{family!r} does not cover the {script} script'
    if role == 'body':
        if not T.text_face(entry):
            return None, f'{family!r} is a display face or is not served in 400 and 700: never body text'
    elif family in DIRECTIONS['single_weight_display']:
        pass
    elif not {400, 700} <= set(entry['weights']):
        return None, f'{family!r} is not served in 400 and 700, which the page asks for'
    return entry, None


def stack(family: str, entry: dict) -> str:
    """A family as a CSS font-family value, with the generic fallback of its category: "'Frank Ruhl Libre', serif"."""
    return f"'{family}', " + ('serif' if 'SERIF' in entry['categories'] else 'system-ui, sans-serif')


def _text(path, value, bounds, out, *, hebrew=False, stock=True) -> str | None:
    if not isinstance(value, str) or not value.strip():
        out.append(_problem(path, 'SCHEMA_SHAPE', 'expected a non-empty string'))
        return None
    text = ' '.join(value.split())
    low, high = bounds
    if not low <= len(text) <= high:
        out.append(_problem(path, 'SCHEMA_SHAPE', f'{len(text)} characters; allowed {low} to {high}'))
    if hebrew and _LETTER.search(text) and len(_HEBREW.findall(text)) * 2 < len(_LETTER.findall(text)):
        out.append(_problem(path, 'NOT_HEBREW', 'this text is written in Hebrew'))
    if stock and _STOCK.search(text):
        out.append(_problem(path, 'STOCK_PHRASE', f'stock phrasing {_STOCK.search(text).group(0)!r}: say what is true of '
                                                  'this business and no other'))
    from . import facts as Fx
    if Fx._fact_spans(text):
        out.append(_problem(path, 'FACT_IN_BRIEF', 'a phone, e-mail, address or opening hours: the platform fills facts, '
                                                   'a brief never writes one'))
    return text


def _idea_uses_quote(idea: str, quote: str) -> bool:
    """The idea rests on its quote: some word of the quote (3 letters or more; a leading Hebrew prefix letter may differ)
    is in the idea."""
    said = squash(idea)
    for word in squash(quote).split():
        word = word.strip('.,;:!?()-–—')
        if len(word) >= 3 and (word in said or (len(word) >= 4 and word[0] in 'הוכלבמש' and word[1:] in said)):
            return True
    return False


def validate(brief, *, sheet, offered: dict | None, script: str, fixed_order: list[str] | None = None,
             locked: dict | None = None, profile: str = LIBRARY, language: bool = False, most_sections: int = 0) -> list[dict]:
    """[] when the brief is valid, else every problem found as {path, code, why}.

    `sheet`: the fact sheet (the quote is searched in the customer's own words, facts blanked as the model reads them).
    `offered`: {section: 'required' | 'optional'} the platform offers (schema.offered_sections). `script`: 'hebrew'.
    `fixed_order`: the customer's own outline as section keys (Route.order) -- the brief then keeps exactly that order.
    `locked`: {palette role: colour} the customer stated and the page must keep.
    `profile`: LIBRARY or CODE (the module's docstring); any other value raises. On CODE, `offered` may be None: no Screens
    line, the screens are the director's own names.
    `language`: the brief may carry the design language (design_system.settle_language fills and never refuses it, so there is
    nothing to check here); False: the key is unknown, as any other."""
    from ..section_library import ARTS, DIRECTIONS, LAYOUTS, PLACEMENTS
    if profile not in PROFILES:
        raise ValueError(f'profile must be one of {PROFILES}, not {profile!r}')
    library = profile == LIBRARY
    allowed_keys = KEYS if library else CODE_KEYS
    known = (*allowed_keys, 'language', 'language_values') if language else allowed_keys
    out: list[dict] = []
    if not isinstance(brief, dict):
        return [_problem('', 'SCHEMA_SHAPE', 'the brief is one JSON object')]
    if brief.get('schema') != SCHEMA:
        out.append(_problem('schema', 'SCHEMA_VERSION', f'schema must be {SCHEMA!r}'))
    for k in sorted(set(brief) - set(known)):
        out.append(_problem(k, 'SCHEMA_SHAPE', f'unknown key {k!r} (allowed: {list(allowed_keys)})'))
    for k in allowed_keys:
        if k not in brief:
            out.append(_problem(k, 'SCHEMA_SHAPE', f'missing {k!r}'))
    hebrew = script == 'hebrew'
    idea = _text('idea', brief.get('idea'), IDEA, out, hebrew=hebrew)
    quote_raw = brief.get('quote')
    quote = _text('quote', quote_raw, QUOTE, out, hebrew=False, stock=False) if 'quote' in brief else None
    if quote is not None:
        said = squash(sheet.model_text(sheet.customer))
        wanted = squash(quote)
        if '«' in quote or '»' in quote or len(wanted.split()) < 2:
            out.append(_problem('quote', 'IDEA_NO_QUOTE', 'the quote is at least two of the customer\'s words, no blanked label'))
        elif wanted not in said:
            out.append(_problem('quote', 'IDEA_NO_QUOTE', 'the quote is not in the customer\'s own words (verbatim, as the '
                                                          'customer wrote it): an idea with no quote from the customer is '
                                                          'refused'))
        elif idea is not None and not _idea_uses_quote(idea, quote):
            out.append(_problem('idea', 'IDEA_IGNORES_QUOTE', 'the idea does not rest on its quote: use the quote\'s words'))
    direction = brief.get('direction')
    if direction not in DIRECTIONS['directions']:
        out.append(_problem('direction', 'DIRECTION_UNKNOWN', f'direction is one of {DIRECTIONS["directions"]}'))
    # ---- palette: four hex colours, every pair at the contract's own minimum, the customer's stated colours kept
    palette = brief.get('palette')
    colours: dict[str, str] = {}
    if not isinstance(palette, dict) or set(palette) != set(COLOUR_ROLES):
        out.append(_problem('palette', 'SCHEMA_SHAPE', f'palette is exactly {list(COLOUR_ROLES)}, each a #rrggbb colour'))
    else:
        for role in COLOUR_ROLES:
            value = palette[role]
            if isinstance(value, str) and _HEX.fullmatch(value):
                colours[role] = value.lower()
            else:
                out.append(_problem(f'palette.{role}', 'SCHEMA_SHAPE', 'a #rrggbb colour'))
    if len(colours) == len(COLOUR_ROLES):
        need = DIRECTIONS['contract']['contrast']
        bg = colours['background']
        checks = (('ink', _ratio(colours['ink'], bg), need['ink_on_background'], 'ink on the background'),
                  ('primary', _ratio(colours['primary'], bg), need['primary_on_background'], 'primary on the background'),
                  ('accent', _ratio(colours['accent'], bg), need['accent_on_background'], 'accent on the background'),
                  ('primary', max(_ratio('#ffffff', colours['primary']), _ratio('#000000', colours['primary'])),
                   need['text_on_primary'], 'the text on a primary button'))
        for role, got, minimum, what in checks:
            # the ink is held to the rounded ratio (contract._readable does), the others to the exact one (_text_primary)
            if (round(got, 2) if role == 'ink' else got) < minimum:
                out.append(_problem(f'palette.{role}', 'CONTRAST', f'{what} reaches {got:.2f}:1, the minimum is '
                                                                   f'{minimum}:1: choose another colour (never corrected for you)'))
        for role, held in (locked or {}).items():
            if role in colours and str(held).lower() != colours[role]:
                out.append(_problem(f'palette.{role}', 'CUSTOMER_COLOUR_CHANGED',
                                    f'the customer stated {held} for the {role}: it stays'))
    # ---- fonts: two different families of the allowed list, each right for its role
    fonts = brief.get('fonts')
    if not isinstance(fonts, dict) or set(fonts) != {'display', 'body'} or not all(isinstance(v, str) for v in fonts.values()):
        out.append(_problem('fonts', 'SCHEMA_SHAPE', 'fonts is exactly {"display": family, "body": family}'))
    else:
        for role in ('display', 'body'):
            entry, why = font_entry(fonts[role], role, script)
            if why:
                out.append(_problem(f'fonts.{role}', 'FONT_NOT_ALLOWED', why))
        if fonts['display'] == fonts['body']:
            out.append(_problem('fonts', 'FONT_SAME', 'two fonts: the display family and the body family differ'))
    # ---- sections
    sections = brief.get('sections')
    keys: list[str] = []
    most = MAX_SECTIONS if library else max(MAX_SECTIONS, len(fixed_order or ()), most_sections)     # the code profile: every approved screen
    if not isinstance(sections, list) or not sections or len(sections) > most:
        out.append(_problem('sections', 'SCHEMA_SHAPE', f'a list of 1 to {most} {{"key", "goal"}}'))
    else:
        for i, s in enumerate(sections):
            path = f'sections[{i}]'
            if not isinstance(s, dict) or set(s) != {'key', 'goal'} or not isinstance(s.get('key'), str):
                out.append(_problem(path, 'SCHEMA_SHAPE', 'exactly {"key", "goal"}'))
                continue
            _text(f'{path}.goal', s['goal'], GOAL, out, hebrew=hebrew)
            if offered is None and not library and not SCREEN_NAME[0] <= len(s['key'].strip()) <= SCREEN_NAME[1]:
                out.append(_problem(f'{path}.key', 'SCHEMA_SHAPE', f'a screen name of {SCREEN_NAME[0]} to {SCREEN_NAME[1]} '
                                                                    'characters'))
            elif offered is not None and s['key'] not in offered:
                out.append(_problem(f'{path}.key', 'SECTION_NOT_OFFERED',
                                    f'{s["key"]!r} is not a section this site is offered ({sorted(offered)})'))
            elif s['key'] in keys:
                out.append(_problem(f'{path}.key', 'SECTION_REPEATED', f'{s["key"]!r} twice'))
            else:
                keys.append(s['key'])
        if library and keys and keys[0] != 'hero':
            out.append(_problem('sections[0]', 'SECTION_ORDER', 'the hero opens the page'))
        missing = [k for k, need in (offered or {}).items() if need == 'required' and k not in keys]
        if missing:
            out.append(_problem('sections', 'SECTION_MISSING', f'required sections left out: {missing}'))
        if fixed_order is not None:
            expect = (['hero'] + [k for k in fixed_order if k != 'hero']) if library else list(fixed_order)
            if keys != expect:
                out.append(_problem('sections', 'SECTION_ORDER', f'the customer listed the page\'s sections: {expect}, in '
                                                                 'that order'))
    # ---- layout, hero drawing, placement (the library's renderer only: the code builder's brief has none of them)
    layout = brief.get('layout')
    if not library:
        pass
    elif not isinstance(layout, dict) or set(layout) != set(LAYOUT_AXES):
        out.append(_problem('layout', 'SCHEMA_SHAPE', f'layout names exactly the axes {list(LAYOUT_AXES)}'))
    else:
        for axis in LAYOUT_AXES:
            if layout[axis] not in LAYOUTS[axis]:
                out.append(_problem(f'layout.{axis}', 'LAYOUT_UNKNOWN', f'{axis} is one of {list(LAYOUTS[axis])}'))
        if direction == 'elegant' and layout.get('hero') != 'split':
            out.append(_problem('layout.hero', 'LAYOUT_UNKNOWN', 'the elegant direction draws its centred hero: hero is "split"'))
    if library and brief.get('hero_art') not in (*ARTS, 'none'):
        out.append(_problem('hero_art', 'ART_UNKNOWN', f'hero_art is one of {[*ARTS, "none"]}'))
    if library and brief.get('placement') not in PLACEMENTS:
        out.append(_problem('placement', 'PLACEMENT_UNKNOWN', f'placement is one of {list(PLACEMENTS)}'))
    # ---- the free text the copywriter reads
    _text('signature', brief.get('signature'), SIGNATURE, out, hebrew=hebrew)
    _text('voice', brief.get('voice'), VOICE, out, hebrew=hebrew)
    nots = brief.get('not')
    if not isinstance(nots, list) or not NOT_ITEMS[0] <= len(nots) <= NOT_ITEMS[1]:
        out.append(_problem('not', 'SCHEMA_SHAPE', f'{NOT_ITEMS[0]} to {NOT_ITEMS[1]} sentences: what this site will not be'))
    else:
        for i, n in enumerate(nots):
            _text(f'not[{i}]', n, NOT_TEXT, out, hebrew=hebrew, stock=False)
    return out



# ---- the website engine's brief, /2 (docs/design/site-engine.md sections 2 to 4; the owner's requirements of 2026-12-28) --------------------
# The same idea, palette, fonts and voice as /1, and what /1 lacked: the pages and their sections, the navigation, the motion, this site's own
# components, the art direction every picture's prompt carries, and the PICTURE PLAN (`assets`).
SITE_KEYS = ('schema', 'idea', 'quote', 'direction', 'palette', 'fonts', 'pages', 'navigation', 'motion', 'components', 'art_direction', 'assets',
             'signature', 'voice', 'not')
# The composition of a free page (the owner, 2027-01-01): what the first screen shows, how each section is laid out, and the sizes. Asked of every
# new brief (validate_site(composed=True)); a brief kept before they existed has none and stays valid.
COMPOSITION_KEYS = ('first_screen', 'composition', 'type_scale')
FIRST_SCREEN = (40, 480)
LAYOUT_TEXT = (20, 280)
TYPE_ROLES = ('headline', 'heading', 'body', 'small')
HEADLINE_RATIO = 1.4           # the h1 against the h2 (skill.visual_hierarchy)
PHONE_HEADLINE_MOST = 56       # a longer step cuts a Hebrew word on a 360px phone
NAV_KINDS = ('bar', 'side', 'drawer', 'none')
ASSET_KINDS = ('image', 'logo')
ASSET_ROLES = ('hero', 'symbol', 'story', 'picture')        # 'symbol' is the logo's role (site_art.py); the share scene is derived from the hero
ASSET_RATIOS = ('16:9', '4:3', '3:4', '1:1', '9:16')
MIN_PICTURES, MAX_ASSETS = 20, 30          # the owner: 20 to 30 pictures; 30 entries at most (site_art.MAX_SITE_IMAGES 40 leaves room for the share scene)
MAX_NAV_ITEMS = 8
MAX_MOMENTS = 8
MAX_COMPONENTS = 10
ART_DIRECTION = (40, 320)
SUBJECT_TEXT = (8, 200)
ALT_TEXT = (6, 120)
ID_RX = re.compile(r'[a-z][a-z0-9-]{0,30}')
STAGE1_PAGE = 'home'           # stage 1 has one page (docs/design/site-engine.md section 4)
HEADER_PLACE = 'header'        # where the logo goes when it is not inside a section
# What no picture may claim: a person the brief does not hold, an award, a certificate, a rating, a sign or a brand. A picture states nothing about
# the business the customer did not say; these are refused in the subject, the alt and the art direction (not corrected).
_CLAIM = re.compile(
    r'\b(?:awards?|award.winning|trophy|trophies|medals?|certificat\w*|diplomas?|licen[cs]e[ds]?|michelin|ratings?|reviews?|testimonials?|'
    r'\d+\s*stars?|five.star|best.selling|portrait of|our (?:chef|team|owner|staff|founder)|the (?:owner|founder|chef|staff|team)|'
    r'brand name|logo of|sign(?:board|age)? (?:reading|that says))\b|'
    r'פרס(?:ים)?(?![א-ת])|תעוד[הת](?![א-ת])|מדלי[הת]|גביע(?![א-ת])|דיפלומה|כוכבים|ביקורות|המלצות לקוחות', re.I)


def _slug(path: str, value, out: list, seen: set) -> str | None:
    if not isinstance(value, str) or not ID_RX.fullmatch(value):
        out.append(_problem(path, 'SCHEMA_SHAPE', 'an id of small Latin letters, digits and "-", starting with a letter, at most 31 characters'))
        return None
    if value in seen:
        out.append(_problem(path, 'ID_REPEATED', f'{value!r} twice'))
        return None
    seen.add(value)
    return value


def _exact(path: str, value, keys: tuple, out: list) -> bool:
    if not isinstance(value, dict) or set(value) != set(keys):
        out.append(_problem(path, 'SCHEMA_SHAPE', f'exactly {list(keys)}'))
        return False
    return True


# The picture's prompt leaves the platform: no contact detail goes with it.
_CONTACT = re.compile(r'\d{3}[\s.-]?\d{3,}|\d{5,}|@|https?:|www\.', re.I)


def _claim(path: str, value, out: list) -> None:
    if isinstance(value, str) and _CONTACT.search(value):
        out.append(_problem(path, 'CONTACT_IN_PICTURE', 'no phone number, address of mail or web address in a picture'))
    if isinstance(value, str) and _CLAIM.search(value):
        out.append(_problem(path, 'CLAIM_IN_PICTURE', f'{_CLAIM.search(value).group(0)!r}: a picture claims nothing the customer did not say (no '
                                                      'person of the business, no award, certificate, rating or sign)'))


def _check_site_pages(pages, wanted: tuple, out: list, page_ids: set, section_ids: set, *, hebrew: bool) -> None:
    ids = [w[0] for w in wanted]
    if not isinstance(pages, list) or [p.get('id') if isinstance(p, dict) else None for p in pages] != ids:
        out.append(_problem('pages', 'PAGES_OF_THE_SITE', f'exactly these pages, in this order: {ids}'))
        return
    for n, page in enumerate(pages):
        if not _exact(f'pages[{n}]', page, ('id', 'job', 'sections'), out):
            continue
        page_ids.add(page['id'])
        _text(f'pages[{n}].job', page['job'], GOAL, out, hebrew=hebrew)
        sections = page['sections']
        if not isinstance(sections, list) or not 1 <= len(sections) <= 4:
            out.append(_problem(f'pages[{n}].sections', 'SCHEMA_SHAPE', 'a list of 1 to 4 {"id", "name", "job"}'))
            continue
        for i, s in enumerate(sections):
            if _exact(f'pages[{n}].sections[{i}]', s, ('id', 'name', 'job'), out):
                _slug(f'pages[{n}].sections[{i}].id', s['id'], out, section_ids)
                _text(f'pages[{n}].sections[{i}].name', s['name'], (2, 60), out, hebrew=hebrew, stock=False)
                _text(f'pages[{n}].sections[{i}].job', s['job'], GOAL, out, hebrew=hebrew)


def _check_asset_pages(assets, pages, out: list) -> None:
    """A picture's place names a section of the page it names, not of another."""
    if not isinstance(pages, list):
        return
    held = {p.get('id'): {s.get('id') for s in p.get('sections') or () if isinstance(s, dict)}
            for p in pages if isinstance(p, dict) and isinstance(p.get('sections'), list)}
    for i, a in enumerate(assets if isinstance(assets, list) else ()):
        if not isinstance(a, dict):
            continue
        page, _, section = str(a.get('place')).partition('/')
        if page in held and section not in held[page] and not (a.get('role') == 'symbol' and section == HEADER_PLACE):
            out.append(_problem(f'assets[{i}].place', 'ASSET_NO_PLACE', f'{section!r} is no section of the page {page!r}'))


def site_sections(brief: dict) -> list[dict]:
    """The sections of a /2 brief, page by page, as [{page, id, name, job}]; malformed entries are left out."""
    out = []
    for page in (brief.get('pages') if isinstance(brief.get('pages'), list) else ()):
        if not isinstance(page, dict) or not isinstance(page.get('sections'), list):
            continue
        for s in page['sections']:
            if isinstance(s, dict):
                out.append({'page': page.get('id'), 'id': s.get('id'), 'name': s.get('name'), 'job': s.get('job')})
    return out


def _check_composition(brief: dict, sections: set, out: list, *, asked: bool) -> None:
    """`first_screen`, `composition` and `type_scale`. Every problem's path starts with its key, so a caller can leave out the one key
    that is still wrong after the correction (art_director.ArtDirector.direct) and build from the rest."""
    from ..g_apple.contract import TYPE_PX
    for key in COMPOSITION_KEYS:
        if asked and key not in brief:
            out.append(_problem(key, 'SCHEMA_SHAPE', f'missing {key!r}'))
    if 'first_screen' in brief:
        _text('first_screen', brief['first_screen'], FIRST_SCREEN, out)
    if 'composition' in brief:
        rows = brief['composition']
        if not isinstance(rows, list) or not rows:
            out.append(_problem('composition', 'SCHEMA_SHAPE', 'a list of {"where", "layout"}, one for each section'))
        else:
            said: list = []
            for i, row in enumerate(rows):
                if _exact(f'composition[{i}]', row, ('where', 'layout'), out):
                    said.append(row['where'])
                    _text(f'composition[{i}].layout', row['layout'], LAYOUT_TEXT, out)
            if sorted(map(str, said)) != sorted(map(str, sections)):
                out.append(_problem('composition', 'COMPOSITION_SECTIONS', f'each section once: {sorted(map(str, sections))}'))
            layouts = [squash(str(row.get('layout'))) for row in rows if isinstance(row, dict)]
            if len(set(layouts)) != len(layouts):
                out.append(_problem('composition', 'COMPOSITION_REPEATED', 'two sections have the same layout: each has its own'))
    if 'type_scale' in brief:
        scale = brief['type_scale']
        if not _exact('type_scale', scale, TYPE_ROLES, out):
            return
        for role in TYPE_ROLES:
            pair = scale[role]
            if (not isinstance(pair, list) or len(pair) != 2 or any(isinstance(n, bool) or n not in TYPE_PX for n in pair)
                    or pair[0] > pair[1]):
                out.append(_problem(f'type_scale.{role}', 'SCHEMA_SHAPE', f'[phone, desktop], each one of {list(TYPE_PX)}, the phone not larger'))
                return
        for at, where in enumerate(('phone', 'desktop')):
            if scale['headline'][at] < HEADLINE_RATIO * scale['heading'][at]:
                out.append(_problem('type_scale.headline', 'HEADLINE_WEAK', f'{where}: the headline is at least {HEADLINE_RATIO} times the heading'))
            if scale['heading'][at] <= scale['body'][at]:
                out.append(_problem('type_scale.heading', 'HEADING_WEAK', f'{where}: the heading is larger than the text'))
        if scale['headline'][0] > PHONE_HEADLINE_MOST:
            out.append(_problem('type_scale.headline', 'HEADLINE_CUT', f'at most {PHONE_HEADLINE_MOST} on a phone: a long word would be cut'))
        if scale['body'][0] < 16:
            out.append(_problem('type_scale.body', 'TEXT_SMALL', 'running text is at least 16'))


def validate_site(brief, *, sheet, offered: dict | None, script: str, fixed_order: list[str] | None = None, locked: dict | None = None,
                  functions=(), min_pictures: int = MIN_PICTURES, no_pictures: bool = False, need_logo: bool = True, need_hero: bool = True,
                  site_pages: tuple = (),
                  language: bool = False, composed: bool = False) -> list[dict]:
    """[] when the /2 brief is valid, else every problem found as {path, code, why}. The look, the quote and the screens are judged by validate()
    itself on the /1 view of the brief (one place holds those rules). `functions`: the ids a component may bind (the platform's own abilities,
    never the designer's). `min_pictures`: pictures the plan must hold (0 when the customer refused pictures or gave their own). `need_logo` /
    `need_hero`: the site lacks them (site_art.needs_for), so the plan must hold each, marked `must`."""
    out: list[dict] = []
    if not isinstance(brief, dict):
        return [_problem('', 'SCHEMA_SHAPE', 'the brief is one JSON object')]
    if brief.get('schema') != SCHEMA2:
        out.append(_problem('schema', 'SCHEMA_VERSION', f'schema must be {SCHEMA2!r}'))
    known = (*SITE_KEYS, 'language', 'language_values') if language else SITE_KEYS
    known = (*known, *COMPOSITION_KEYS)
    for k in sorted(set(brief) - set(known)):
        out.append(_problem(k, 'SCHEMA_SHAPE', f'unknown key {k!r} (allowed: {list(SITE_KEYS)})'))
    for k in SITE_KEYS:
        if k not in brief:
            out.append(_problem(k, 'SCHEMA_SHAPE', f'missing {k!r}'))
    hebrew = script == 'hebrew'
    # ---- pages and sections
    page_ids: set = set()
    section_ids: set = set()
    pages = brief.get('pages')
    if site_pages:          # a free design site of several pages (free_pages.py): each page of the plan, in its order
        _check_site_pages(pages, site_pages, out, page_ids, section_ids, hebrew=hebrew)
        _check_asset_pages(brief.get('assets'), pages, out)
    elif not isinstance(pages, list) or len(pages) != 1:
        out.append(_problem('pages', 'PAGES_STAGE_1', 'exactly one page in this stage, id "home"'))
    else:
        page = pages[0]
        if _exact('pages[0]', page, ('id', 'job', 'sections'), out):
            _slug('pages[0].id', page['id'], out, page_ids)
            if page['id'] != STAGE1_PAGE:
                out.append(_problem('pages[0].id', 'PAGES_STAGE_1', f'the one page is {STAGE1_PAGE!r}'))
            _text('pages[0].job', page['job'], GOAL, out, hebrew=hebrew)
            sections = page['sections']
            if not isinstance(sections, list) or not sections:
                out.append(_problem('pages[0].sections', 'SCHEMA_SHAPE', 'a list of {"id", "name", "job"}'))
            else:
                for i, s in enumerate(sections):
                    if _exact(f'pages[0].sections[{i}]', s, ('id', 'name', 'job'), out):
                        _slug(f'pages[0].sections[{i}].id', s['id'], out, section_ids)
    _check_composition(brief, section_ids, out, asked=composed)
    view = {k: brief.get(k) for k in ('idea', 'quote', 'direction', 'palette', 'fonts', 'signature', 'voice', 'not', 'language', 'language_values')
            if k in brief}
    view['schema'] = SCHEMA
    view['sections'] = [{'key': s['name'], 'goal': s['job']} for s in site_sections(brief)]
    out += validate(view, sheet=sheet, offered=offered, script=script, fixed_order=fixed_order, locked=locked, profile=CODE, language=language,
                    most_sections=4 * len(site_pages))
    # ---- navigation and motion: intent, never a template
    nav = brief.get('navigation')
    if _exact('navigation', nav, ('kind', 'items', 'why'), out):
        if nav['kind'] not in NAV_KINDS:
            out.append(_problem('navigation.kind', 'SCHEMA_SHAPE', f'one of {list(NAV_KINDS)}'))
        items = nav['items']
        if not isinstance(items, list) or len(items) > MAX_NAV_ITEMS or (nav['kind'] == 'none') != (items == []):
            out.append(_problem('navigation.items', 'SCHEMA_SHAPE', f'1 to {MAX_NAV_ITEMS} {{"label", "to"}} (none for kind "none")'))
        else:
            for i, item in enumerate(items):
                if _exact(f'navigation.items[{i}]', item, ('label', 'to'), out):
                    _text(f'navigation.items[{i}].label', item['label'], (2, 30), out, hebrew=hebrew, stock=False)
                    if item['to'] not in section_ids | page_ids:
                        out.append(_problem(f'navigation.items[{i}].to', 'NAV_NOWHERE', f'{item["to"]!r} is no section or page id of this brief'))
        _text('navigation.why', nav['why'], GOAL, out, hebrew=hebrew, stock=False)
    motion = brief.get('motion')
    if _exact('motion', motion, ('intent', 'moments'), out):
        _text('motion.intent', motion['intent'], GOAL, out, hebrew=hebrew, stock=False)
        moments = motion['moments']
        if not isinstance(moments, list) or len(moments) > MAX_MOMENTS:
            out.append(_problem('motion.moments', 'SCHEMA_SHAPE', f'at most {MAX_MOMENTS} {{"where", "what"}}'))
        else:
            for i, m in enumerate(moments):
                if _exact(f'motion.moments[{i}]', m, ('where', 'what'), out):
                    if m['where'] not in section_ids | {'header', 'page'}:
                        out.append(_problem(f'motion.moments[{i}].where', 'MOTION_NOWHERE', 'a section id, "header" or "page"'))
                    _text(f'motion.moments[{i}].what', m['what'], GOAL, out, hebrew=hebrew, stock=False)
    # ---- this site's own components; a function only through the platform's ids
    components = brief.get('components')
    if not isinstance(components, list) or len(components) > MAX_COMPONENTS:
        out.append(_problem('components', 'SCHEMA_SHAPE', f'at most {MAX_COMPONENTS} {{"id", "name", "job", "binds"}}'))
    else:
        ids: set = set()
        for i, c in enumerate(components):
            if _exact(f'components[{i}]', c, ('id', 'name', 'job', 'binds'), out):
                _slug(f'components[{i}].id', c['id'], out, ids)
                _text(f'components[{i}].name', c['name'], (2, 60), out, hebrew=hebrew, stock=False)
                _text(f'components[{i}].job', c['job'], GOAL, out, hebrew=hebrew, stock=False)
                if c['binds'] is not None and c['binds'] not in tuple(functions):
                    out.append(_problem(f'components[{i}].binds', 'BINDS_UNKNOWN',
                                        f'{c["binds"]!r} is not one of the functions {list(functions)} (or null): the designer cannot invent a server ability'))
    # ---- the art direction and the picture plan
    direction = brief.get('art_direction')
    if 'art_direction' in brief:
        _art_text('art_direction', direction, out, ART_DIRECTION)
        _claim('art_direction', direction, out)
    _check_assets(brief.get('assets'), sheet=sheet, pages=page_ids, sections=section_ids, out=out, hebrew=hebrew, min_pictures=min_pictures,
                  no_pictures=no_pictures, need_logo=need_logo, need_hero=need_hero)
    return out


def _check_assets(assets, *, sheet, pages: set, sections: set, out: list, hebrew: bool, min_pictures: int, no_pictures: bool, need_logo: bool,
                  need_hero: bool) -> None:
    if not isinstance(assets, list):
        out.append(_problem('assets', 'SCHEMA_SHAPE', 'a list of pictures, each {"id", "kind", "role", "subject", "alt", "quote", "ratio", "place", "must"}'))
        return
    if len(assets) > MAX_ASSETS:
        out.append(_problem('assets', 'TOO_MANY_PICTURES', f'{len(assets)} entries; at most {MAX_ASSETS}'))
    said = squash(sheet.model_text(sheet.customer))
    ids: set = set()
    roles: dict = {}
    images = 0
    for i, a in enumerate(assets):
        path = f'assets[{i}]'
        if not _exact(path, a, ('id', 'kind', 'role', 'subject', 'alt', 'quote', 'ratio', 'place', 'must'), out):
            continue
        _slug(f'{path}.id', a['id'], out, ids)
        kind, role = a['kind'], a['role']
        if kind not in ASSET_KINDS or role not in ASSET_ROLES or (kind == 'logo') != (role == 'symbol'):
            out.append(_problem(f'{path}.role', 'SCHEMA_SHAPE', f'kind one of {list(ASSET_KINDS)}, role one of {list(ASSET_ROLES)}; a logo has role "symbol"'))
            continue
        roles[role] = roles.get(role, 0) + 1
        images += kind == 'image'
        _art_text(f'{path}.subject', a['subject'], out, SUBJECT_TEXT)
        _claim(f'{path}.subject', a['subject'], out)
        _text(f'{path}.alt', a['alt'], ALT_TEXT, out, hebrew=hebrew, stock=False)
        _claim(f'{path}.alt', a['alt'], out)
        if not isinstance(a['quote'], str) or len(squash(a['quote'])) < 3 or squash(a['quote']) not in said:
            out.append(_problem(f'{path}.quote', 'ASSET_NO_QUOTE', 'the customer\'s own words this picture rests on, verbatim (at least 3 characters)'))
        if a['ratio'] not in ASSET_RATIOS:
            out.append(_problem(f'{path}.ratio', 'SCHEMA_SHAPE', f'one of {list(ASSET_RATIOS)}'))
        place = str(a['place'])
        page, _, section = place.partition('/')
        if page not in pages or (section not in sections and not (role == 'symbol' and section == HEADER_PLACE)):
            out.append(_problem(f'{path}.place', 'ASSET_NO_PLACE', f'{place!r}: "<page id>/<section id>" of this brief (the logo may be "<page>/header")'))
        if not isinstance(a['must'], bool) or (a['must'] and role not in ('hero', 'symbol')):
            out.append(_problem(f'{path}.must', 'SCHEMA_SHAPE', 'true or false; true only for the hero and the logo'))
    for role, many in roles.items():
        if many > 1 and role in ('hero', 'symbol', 'story'):
            out.append(_problem('assets', 'ROLE_REPEATED', f'{many} entries of role {role!r}; one'))
    must = {a.get('role') for a in assets if isinstance(a, dict) and a.get('must') is True}
    for role, needed in (('hero', need_hero and not no_pictures), ('symbol', need_logo)):
        if needed and role not in must:
            out.append(_problem('assets', 'MUST_MISSING', f'the site has no {"main picture" if role == "hero" else "logo"}: plan one, "must": true'))
    if no_pictures and images:
        out.append(_problem('assets', 'PICTURES_REFUSED', 'the customer asked for no pictures: the plan holds the logo only'))
    elif not no_pictures and images < min_pictures:
        out.append(_problem('assets', 'TOO_FEW_PICTURES', f'{images} pictures; the site has {min_pictures} to {MAX_ASSETS}'))

def fingerprint(brief: dict) -> str:
    """16 hex characters of the brief's canonical JSON: the evidence names the brief a page was built from."""
    return hashlib.sha256(json.dumps(brief, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()[:16]


def compile_contract(brief: dict, prompt: str) -> tuple[dict, str]:
    """(the G-APPLE design contract the brief locks, 'art_director'). The contract is built the way the route builds its
    own (g_apple.contract.build over a Design line): a validated brief's colours already meet its minima, so a contract
    that moved one of them (a lightness step on the primary, a step on the ink) is a defect and raises ContractError --
    the art director's palette is never silently another one. `prompt` must be an approved brief, as for every contract."""
    from ..g_apple import BRIEF_MARK
    from ..g_apple import contract as C
    if BRIEF_MARK not in (prompt or ''):
        raise C.ContractError('a raw request has no approved brief to lock a contract for')
    p = {k: v.lower() for k, v in brief['palette'].items()}
    families = _fonts_library()
    body = stack(brief['fonts']['body'], families[brief['fonts']['body']])
    display = stack(brief['fonts']['display'], families[brief['fonts']['display']])
    line = (f"\n--- Approved project brief\nDesign: style {brief['direction']}; primary colour {p['primary']}; palette "
            f"{p['primary']}, {p['accent']}, {p['background']}, {p['ink']} (primary, accent, background, text: art "
            f"director brief {fingerprint(brief)}); font {body} (load it from Google Fonts with a system fallback); "
            f"display font {display}")
    from ..design_system import language_of
    language, values = language_of(brief) if 'language' in brief else (None, None)
    contract = C.build(line, language=language, language_values=values)
    tokens = contract['tokens']
    moved = {role: (p[role], tokens[token]) for role, token in (('primary', '--color-primary'),
                                                               ('background', '--color-bg'), ('ink', '--color-text'))
             if p[role] != tokens[token]}
    if moved:
        raise C.ContractError(f'the contract moved colours the art director chose: {moved}')
    return contract, CONTRACT_SOURCE


def allowed_fonts(script: str) -> dict[str, list[str]]:
    """{'display': [...], 'body': [...]}: every family of the allowed list the renderer can ask for in that role."""
    out: dict[str, list[str]] = {'display': [], 'body': []}
    for family in sorted(_fonts_library()):
        for role in out:
            if font_entry(family, role, script)[1] is None:
                out[role].append(family)
    return out


# ---- the 2D game (site_content/crew_game.py; the owner, 2026-12-14, of games: "צוות העיצוב יתחיל לעבוד על זה") ----------
# The game builder (game_kit/builder.py) draws with the six palette colours of the game definition (game_kit.schema
# PALETTE_KEYS) and pictures of five roles (schema.ART_ROLES). The game's brief is what the definition can hold today, with
# NO schema change: no font and no interface block (the engine has neither; adding them is the owner's decision):
#   idea, quote   as on the other profiles: one concrete idea, resting on the customer's own words, VERBATIM
#   world         where the game happens and its mood, in the customer's language
#   palette       bg, player, enemy, item, ground, text: the text on the background at GAME_TEXT_ON_BG (the score line and the
#                 end screens are drawn on it), each shape at GAME_SHAPE_ON_BG on the background (WCAG 1.4.11, non-text),
#                 six different colours (the match kind draws its gems in five of them); a colour the customer stated is
#                 one of the six, unchanged
#   style_anchor  the CHARACTER BIBLE's anchor (the owner, 2026-12-14: "חשוב מאוד שהסוכן ידע לייצר מצב של עקביות בדמויות"):
#                 one English sentence -- art style, line and shading, lighting, camera angle, level of detail, palette use
#                 -- that every picture of the game shares
#   art           the bible's roles: for each of background, player, enemy, item, ground ONE English image prompt that
#                 BEGINS with style_anchor verbatim and then names that role's own subject; five separate image calls then
#                 carry the same style words (crew_game.art_prompts records them as evidence; no image call reads them yet, only style_anchor reaches the images). Each subject is distinct,
#                 no two prompts are the same, and no prompt names a colour outside the brief's six (colour_family)
#   voice         how the game's texts speak (start, win, lose, score), in the customer's language
#   sound         a bool, as the definition's own `sound`
#   signature, not   as on the other profiles
GAME = 'game'
GAME_KEYS = ('schema', 'idea', 'quote', 'world', 'palette', 'style_anchor', 'art', 'voice', 'sound', 'signature', 'not')
GAME_TEXT_ON_BG = 4.5          # WCAG AA for text: the score line and the end screens are drawn on bg
GAME_SHAPE_ON_BG = 3.0         # WCAG 1.4.11 (non-text contrast): the player, the enemies, the items and the ground on bg
WORLD = (24, 280)
ANCHOR = (24, 200)             # the style anchor, in characters
SUBJECT = (8, 160)             # what one role's prompt says after the anchor: its own subject
ART_TEXT = (ANCHOR[0] + SUBJECT[0], ANCHOR[1] + 2 + SUBJECT[1])     # one whole role prompt
_NOT_LATIN = re.compile(r'[֐-׿؀-ۿ]')      # Hebrew or Arabic letters: an image prompt is English (game_kit/art.prompt_for)


def validate_game(brief, *, customer: str, script: str, locked=()) -> list[dict]:
    """[] when the game brief is valid, else every problem found as {path, code, why} (the shape validate() gives).

    `customer`: the customer's own words (crew_game.customer_words): the quote is searched in them, verbatim. `script`:
    'hebrew' holds the free text to Hebrew. `locked`: the colours the customer stated (#rrggbb): each one is one of the six."""
    from ..game_kit.schema import ART_ROLES, PALETTE_KEYS
    out: list[dict] = []
    if not isinstance(brief, dict):
        return [_problem('', 'SCHEMA_SHAPE', 'the brief is one JSON object')]
    if brief.get('schema') != SCHEMA:
        out.append(_problem('schema', 'SCHEMA_VERSION', f'schema must be {SCHEMA!r}'))
    for k in sorted(set(brief) - set(GAME_KEYS)):
        out.append(_problem(k, 'SCHEMA_SHAPE', f'unknown key {k!r} (allowed: {list(GAME_KEYS)})'))
    for k in GAME_KEYS:
        if k not in brief:
            out.append(_problem(k, 'SCHEMA_SHAPE', f'missing {k!r}'))
    hebrew = script == 'hebrew'
    idea = _text('idea', brief.get('idea'), IDEA, out, hebrew=hebrew)
    quote = _text('quote', brief.get('quote'), QUOTE, out, hebrew=False, stock=False) if 'quote' in brief else None
    if quote is not None:
        wanted = squash(quote)
        if len(wanted.split()) < 2:
            out.append(_problem('quote', 'IDEA_NO_QUOTE', 'the quote is at least two of the customer\'s words'))
        elif wanted not in squash(customer):
            out.append(_problem('quote', 'IDEA_NO_QUOTE', 'the quote is not in the customer\'s own words (verbatim, as the '
                                                          'customer wrote it): an idea with no quote from the customer is '
                                                          'refused'))
        elif idea is not None and not _idea_uses_quote(idea, quote):
            out.append(_problem('idea', 'IDEA_IGNORES_QUOTE', 'the idea does not rest on its quote: use the quote\'s words'))
    _text('world', brief.get('world'), WORLD, out, hebrew=hebrew)
    # ---- palette: the six colours the engine draws with
    palette = brief.get('palette')
    colours: dict[str, str] = {}
    if not isinstance(palette, dict) or set(palette) != set(PALETTE_KEYS):
        out.append(_problem('palette', 'SCHEMA_SHAPE', f'palette is exactly {list(PALETTE_KEYS)}, each a #rrggbb colour'))
    else:
        for role in PALETTE_KEYS:
            value = palette[role]
            if isinstance(value, str) and _HEX.fullmatch(value):
                colours[role] = value.lower()
            else:
                out.append(_problem(f'palette.{role}', 'SCHEMA_SHAPE', 'a #rrggbb colour'))
    if len(colours) == len(PALETTE_KEYS):
        bg = colours['bg']
        for role, minimum, what in (('text', GAME_TEXT_ON_BG, 'the text (score line, end screens) on the background'),
                                    *((r, GAME_SHAPE_ON_BG, f'the {r} on the background')
                                      for r in ('player', 'enemy', 'item', 'ground'))):
            got = _ratio(colours[role], bg)
            if got < minimum:
                out.append(_problem(f'palette.{role}', 'CONTRAST', f'{what} reaches {got:.2f}:1, the minimum is {minimum}:1: '
                                                                   'choose another colour (never corrected for you)'))
        if len(set(colours.values())) != len(colours):
            out.append(_problem('palette', 'PALETTE_REPEATED', 'the six colours are six different colours (the match kind '
                                                               'draws its pieces in them)'))
        for held in locked or ():
            if str(held).lower() not in colours.values():
                out.append(_problem('palette', 'CUSTOMER_COLOUR_CHANGED',
                                    f'the customer stated {held}: it is one of the six colours, unchanged'))
    # ---- the character bible: one style anchor, and every role's prompt built from it (consistency of the characters)
    anchor = _art_text('style_anchor', brief.get('style_anchor'), out, ANCHOR)
    families = {colour_family(c) for c in colours.values()} if len(colours) == len(PALETTE_KEYS) else None
    if anchor is not None and families is not None:
        _colours_inside('style_anchor', anchor, colours, families, out)
    art = brief.get('art')
    if not isinstance(art, dict) or set(art) != set(ART_ROLES):
        out.append(_problem('art', 'SCHEMA_SHAPE', f'art is exactly {list(ART_ROLES)}, each one English image prompt that '
                                                   'begins with style_anchor'))
    else:
        subjects = {}
        for role in ART_ROLES:
            text = _art_text(f'art.{role}', art[role], out, ART_TEXT)
            if text is None:
                continue
            if families is not None:
                _colours_inside(f'art.{role}', text, colours, families, out)
            if anchor is None:
                continue
            if not text.startswith(anchor):
                out.append(_problem(f'art.{role}', 'ART_NO_ANCHOR', 'the prompt begins with style_anchor, verbatim: five '
                                                                    'separate pictures carry the same style words'))
                continue
            subject = text[len(anchor):].strip(' .,;:-–—')
            if not SUBJECT[0] <= len(subject) <= SUBJECT[1]:
                out.append(_problem(f'art.{role}', 'ART_NO_SUBJECT', f'after the anchor, {SUBJECT[0]} to {SUBJECT[1]} '
                                                                     f'characters naming this {role}\'s own subject'))
            else:
                subjects[role] = squash(subject)
        seen: dict[str, str] = {}
        for role, subject in subjects.items():
            if subject in seen:
                out.append(_problem(f'art.{role}', 'ART_REPEATED', f'the same subject as art.{seen[subject]}: each role is '
                                                                   'its own picture'))
            seen.setdefault(subject, role)
    _text('voice', brief.get('voice'), VOICE, out, hebrew=hebrew)
    if not isinstance(brief.get('sound'), bool):
        out.append(_problem('sound', 'SCHEMA_SHAPE', 'sound is true or false'))
    _text('signature', brief.get('signature'), SIGNATURE, out, hebrew=hebrew)
    nots = brief.get('not')
    if not isinstance(nots, list) or not NOT_ITEMS[0] <= len(nots) <= NOT_ITEMS[1]:
        out.append(_problem('not', 'SCHEMA_SHAPE', f'{NOT_ITEMS[0]} to {NOT_ITEMS[1]} sentences: what this game will not be'))
    else:
        for i, n in enumerate(nots):
            _text(f'not[{i}]', n, NOT_TEXT, out, hebrew=hebrew, stock=False)
    return out


def _art_text(path: str, value, out: list, bounds) -> str | None:
    """An image prompt: English (the art path writes English prompts), bounded, no fact."""
    text = _text(path, value, bounds, out, hebrew=False, stock=False)
    if text is not None and _NOT_LATIN.search(text):
        out.append(_problem(path, 'ART_NOT_ENGLISH', 'an image prompt is written in English'))
    return text


# The colour words an image prompt may use, by family. A prompt that names a colour (a word below, or a #rrggbb) whose family
# is not one of the brief's six colours invents a colour: refused (ART_COLOUR_OUTSIDE). A heuristic on purpose, bounded to
# this list; a word outside it is not read as a colour.
COLOUR_WORDS = {
    'red': ('red', 'crimson', 'scarlet', 'maroon', 'ruby', 'cherry'),
    'orange': ('orange', 'amber', 'peach', 'copper', 'rust', 'tangerine', 'coral'),
    'yellow': ('yellow', 'gold', 'golden', 'lemon', 'mustard'),
    'green': ('green', 'lime', 'olive', 'emerald', 'mint', 'jade'),
    'cyan': ('cyan', 'teal', 'turquoise', 'aqua'),
    'blue': ('blue', 'navy', 'azure', 'cobalt', 'sapphire', 'cerulean'),
    'purple': ('purple', 'violet', 'lilac', 'lavender', 'indigo', 'plum', 'mauve'),
    'pink': ('pink', 'magenta', 'fuchsia', 'rose'),
    'brown': ('brown', 'tan', 'beige', 'chocolate', 'bronze', 'sepia'),
    'black': ('black', 'ebony', 'charcoal', 'jet'),
    'white': ('white', 'ivory', 'cream', 'snow'),
    'grey': ('grey', 'gray', 'silver', 'ash'),
}
_COLOUR_WORD = re.compile(r'\b(' + '|'.join(w for ws in COLOUR_WORDS.values() for w in ws) + r')\b', re.I)
_FAMILY_OF = {w: fam for fam, ws in COLOUR_WORDS.items() for w in ws}
_HEX_ANY = re.compile(r'#[0-9a-fA-F]{6}\b')


def colour_family(hex_colour: str) -> str:
    """The family of a #rrggbb colour (the families of COLOUR_WORDS), from its hue, saturation and lightness."""
    import colorsys
    r, g, b = (int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5))
    hue, light, sat = colorsys.rgb_to_hls(r, g, b)
    hue *= 360
    if light < 0.12:
        return 'black'
    if light > 0.92 and sat < 0.5:
        return 'white'
    if sat < 0.15:
        return 'grey'
    if 15 <= hue < 45 and light < 0.4:
        return 'brown'
    for top, family in ((15, 'red'), (45, 'orange'), (75, 'yellow'), (165, 'green'), (195, 'cyan'), (255, 'blue'),
                        (290, 'purple'), (335, 'pink'), (361, 'red')):
        if hue < top:
            return family
    return 'red'


def _colours_inside(path: str, text: str, colours: dict, families: set, out: list) -> None:
    for code in _HEX_ANY.findall(text):
        if code.lower() not in colours.values():
            out.append(_problem(path, 'ART_COLOUR_OUTSIDE', f'{code} is not one of the brief\'s six colours'))
    for word in _COLOUR_WORD.findall(text):
        family = _FAMILY_OF[word.lower()]
        if family not in families:
            out.append(_problem(path, 'ART_COLOUR_OUTSIDE', f'{word!r} ({family}) is not a colour of the brief\'s palette '
                                                            f'(its families: {sorted(families)})'))
