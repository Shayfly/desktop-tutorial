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
             locked: dict | None = None, profile: str = LIBRARY, language: bool = False) -> list[dict]:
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
    most = MAX_SECTIONS if library else max(MAX_SECTIONS, len(fixed_order or ()))     # the code profile: every approved screen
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
