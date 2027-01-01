"""The art director: the first member of the website crew (the owner, 2026-12-11; design `סוכנים טבעיים`, section 3).

One call on the `architecture` stage -- the station the owner decided a strong model leads (task_policy, 2026-12-07) --
reads the customer's own words and writes the design brief (design_brief.py). The brief is validated by a program, and
the director gets ONE correction with the list of problems; a brief still invalid after it raises DesignBriefInvalid.
There is no fallback: a build that asked for the crew never silently takes the table of palettes and directions (the
owner's requirement is a site that is not generic, and a table is what made them generic). The failure is loud, it is
in the build evidence, and its failure code is 'site_content_invalid' (DesignBriefInvalid is a SiteContentInvalid: the
customer's message for that code already says the site's content could not be prepared, and a new code would need the
customer's message in every language of the app).

The director is a designer, not a template selector. Its instructions demand a concrete idea quoted from the customer's
own words, a palette and two fonts chosen for THIS business, and refuse stock phrasing; design_brief.validate holds the
same line in code (an idea with no verbatim quote is refused).

The code builder (the owner, 2026-12-14: "the design crew must be in EVERY build ... ONE route"; site_content/crew_stage.py):
the same director, the same correction and the same failure, on the `code` profile of design_brief: CODE_SYSTEM tells it
that the code generator writes the page from the brief, its sections are the approved screens, and it names no renderer
switch (layout, hero drawing, placement). build_code_payload is what it reads there.

The 2D game builder (the owner, 2026-12-14, of games: "צוות העיצוב יתחיל לעבוד על זה"; site_content/crew_game.py): the same
director, the same correction and the same failure, on the `game` profile (design_brief.validate_game): GAME_SYSTEM tells
it that a game designer writes the game's definition from the brief and the platform locks its six colours, its sound and
its style anchor; build_game_payload is what it reads there. Its pictures are a CHARACTER BIBLE (the owner, 2026-12-14:
"חשוב מאוד שהסוכן ידע לייצר מצב של עקביות בדמויות"): one style anchor, and every role's prompt begins with it. No font and no interface block: the game's schema has neither.

Money: the call goes through the build's routed gateway like every other call, so the reservation, the budget and the
attempt ledger apply unchanged. It asks for an explicit output cap (MAX_TOKENS) and says `exact_cap`: the router keeps
that cap on the owner's stage plan (no stage floor, no widening to the model's maximum; routed_gateway.py).
"""
from __future__ import annotations

import json
import logging
import re

from . import design_brief as DB
from .agents import SiteContentInvalid, _complete

_LOG = logging.getLogger(__name__)
MAX_TOKENS = 16_000            # the brief is one small JSON document; 16,000 tokens leave room for a thinking model
MAX_CORRECTIONS = 1            # one correction, then DesignBriefInvalid (CLAUDE.md section 3: every loop is bounded)

SYSTEM = (
    "You are the art director of 148AI, a designer for one small business's website. You are a designer, not a template "
    "selector: the platform has a table of palettes and layouts, and a site built from the table could be any business's. "
    "Your job is the opposite. You write the DESIGN BRIEF as ONE JSON object in the exact shape you are given; the platform "
    "renders the page from it and fills every fact (phone, address, hours, prices) itself. Rules, each one checked by a "
    "program before anything is built:\n"
    "- Read customer_text, the customer's own words. Find ONE concrete thing in it that is true of this business and of no "
    "other -- a detail, a place, a habit, a material, a phrase the customer chose -- and build the whole design on it. "
    "`idea` is one Hebrew sentence saying what the page looks like and why that thing is its reason. `quote` is the "
    "customer's words that idea rests on, copied VERBATIM from customer_text (two words or more, exactly as written). An "
    "idea with no quote from the customer is refused.\n"
    "- Choose a palette (primary, accent, background, ink) and two fonts for THIS business: say it in colours and letters, "
    "not in adjectives. starting_point is only the table's guess: leave it whenever the customer's words point elsewhere. "
    "locked_colours are colours the customer stated: they stay. Every pair must meet the contrast minimum; a colour that "
    "does not is refused, not corrected for you. Fonts are two DIFFERENT families, only from allowed_fonts.\n"
    "- Refuse stock phrasing everywhere: no 'modern and clean', 'professional and reliable', 'quality without compromise', "
    "'tailored solutions', 'welcome', and no Hebrew equivalent (עיצוב נקי ומודרני, שירות מקצועי ואישי, איכות ללא "
    "פשרות, פתרונות מתקדמים, ברוכים הבאים). If a sentence could sit on another business's page, rewrite it.\n"
    "- `sections`: the order of the page and, for each section, the one job it must do for this business's visitor. Use only "
    "sections_offered, every 'required' one included, the hero first. When sections_fixed_order is given the customer "
    "listed the page: keep exactly that order.\n"
    "- `layout` names all five switches, `hero_art` one drawing or 'none', `placement` one way the pictures sit, "
    "`direction` one of the four art directions: each chosen for a reason that comes from the idea, not the first option.\n"
    "- `signature` is the one distinctive element of this site. `voice` is the guide the copywriter reads: how this "
    "business speaks, in Hebrew. `not` lists what this site will not be.\n"
    "- `limits` holds the bounds the program checks, in characters per field, the number of items in `not`, the most "
    "sections, the contrast minimums and the one direction rule: write inside them (a field outside its bounds is "
    "refused). The `not` in `shape` shows two items because the program wants "
    f"{DB.NOT_ITEMS[0]} to {DB.NOT_ITEMS[1]}.\n"
    "- Never write a phone number, e-mail, address, opening hours or price anywhere in the brief.\n"
    "Return only the JSON object."
)

CODE_SYSTEM = (
    "You are the art director of 148AI, a designer for one business's website or web app. You are a designer, not a "
    "template selector. You write the DESIGN BRIEF as ONE JSON object in the exact shape you are given; a code generator "
    "then writes the whole product from it, and the platform locks your palette and fonts as the design contract every page "
    "is checked against. Rules, each one checked by a program before anything is built:\n"
    "- Read customer_text, the customer's own words. Find ONE concrete thing in it that is true of this business and of no "
    "other -- a detail, a place, a habit, a material, a phrase the customer chose -- and build the whole design on it. "
    "`idea` is one sentence in the customer's language saying what the product looks like and why that thing is its reason. "
    "`quote` is the customer's words that idea rests on, copied VERBATIM from customer_text (two words or more, exactly as "
    "written). An idea with no quote from the customer is refused.\n"
    "- Choose a palette (primary, accent, background, ink) and two fonts for THIS business: say it in colours and letters, "
    "not in adjectives. starting_point is only the colours the brief's Design line gave: leave what the customer's words "
    "do not hold. locked_colours are colours the customer stated: they stay. Every pair must meet the contrast minimum; a "
    "colour that does not is refused, not corrected for you. Fonts are two DIFFERENT families, only from allowed_fonts.\n"
    "- Refuse stock phrasing everywhere: no 'modern and clean', 'professional and reliable', 'quality without compromise', "
    "'tailored solutions', 'welcome', and no Hebrew equivalent (עיצוב נקי ומודרני, שירות מקצועי ואישי, איכות ללא "
    "פשרות, פתרונות מתקדמים, ברוכים הבאים). If a sentence could sit on another business's product, rewrite it.\n"
    "- `sections`: one entry per screen, with the one job that screen must do for this business's visitor. When "
    "screens_fixed_order is given the customer approved those screens: use exactly those names, every one, in that order. "
    "When it is null, name the screens yourself.\n"
    "- `direction` is one of the four art directions, chosen for a reason that comes from the idea, not the first option.\n"
    "- `signature` is the one distinctive element of this product. `voice` is how this business speaks, for whoever writes "
    "its copy. `not` lists what this product will not be.\n"
    "- `limits` holds the bounds the program checks (characters per field, the number of items in `not`, the contrast "
    "minimums): write inside them. The `not` in `shape` shows two items because the program wants "
    f"{DB.NOT_ITEMS[0]} to {DB.NOT_ITEMS[1]}.\n"
    "- You never change what the product does: no feature, screen, field or rule is added or removed by the brief.\n"
    "- Never write a phone number, e-mail, address, opening hours or price anywhere in the brief.\n"
    "Return only the JSON object."
)

# The website engine's brief /2 (docs/design/site-engine.md): the same director, correction and failure, on the SITE profile. Its rules are the code
# builder's and what /1 lacked.
SITE_SYSTEM = CODE_SYSTEM.replace('Return only the JSON object.', '') + (
    "The brief is schema 148ai.design_brief/2. A writer then writes the page from it and the platform makes its pictures from your picture plan.\n"
    "- `pages`: ONE page, id \"home\", with its sections, each {id, name, job}. The names are the approved screens when screens_fixed_order is given; "
    "the ids are short Latin names.\n"
    "- `navigation` {kind: bar, side, drawer or none; items [{label, to}]; why}: chosen for this business, `to` is a section id. `motion` {intent, "
    "moments [{where, what}]}: what moves and why, never decoration for its own sake.\n"
    "- `components` [{id, name, job, binds}]: this site's OWN parts. `binds` is one of functions or null: you cannot invent a server ability.\n"
    "- `art_direction`: ONE English sentence -- photography or illustration style, light, lens or medium, colour grading in your palette, "
    "composition -- that every picture of this site shares, so that one photographer or illustrator seems to have made them all.\n"
    "- `assets`: the picture plan, between picture_bounds.min_pictures and picture_bounds.max_entries entries, one logo included when "
    "picture_bounds.need_logo, one hero picture when picture_bounds.need_hero, at most one story picture. Each {id, kind: image or logo, role: "
    "hero, story, picture, or symbol for the logo; subject: English, what this picture shows of THIS business, concrete and different from every "
    "other; alt: a short description in the customer's language; quote: the customer's own words it rests on, verbatim; ratio: one of "
    "choices.ratios; place: \"home/<section id>\" (the logo may be \"home/header\"); must: true only for the hero and the logo}. No person "
    "of the business, no face, no award, certificate, rating, sign or text, and nothing the customer did not say.\n"
    "- `palette_source` says where starting_point's colours came from. 'platform': 148AI guessed them from the kind of business "
    "and the customer never saw a reason for them; treat them as one option and choose the palette this idea needs. 'logo': they are the "
    "colours of the customer's own logo, which stands in the header: the palette must sit beside it, in the same family or "
    "a quiet ground for it. 'customer': the customer stated them, and locked_colours holds the ones that stay.\n"
    "- `first_screen`: what a visitor sees before scrolling, described as a photographer would frame it: what is largest, where the "
    "headline stands against the picture, where the name and the main action are, what is cut by the edge, and how it is "
    "recomposed on a phone. Good, for a carpenter: 'One oak plank fills the width and runs off both edges; the headline sits low on "
    "its start side in two lines, the phone button under it; on a phone the plank turns vertical and the headline stands "
    "above it.' Bad: 'A hero with a headline, a subtitle and two buttons.'\n"
    "- `composition` [{where, layout}]: every section id once, each with its own layout, different from its neighbours: its "
    "columns or the lack of them, the size and crop of its pictures, its density, how it meets the section above. Alternate "
    "full and quiet. Let the content choose the form: prices as a list, a place as a large picture, a process as real steps. "
    "Good: 'A narrow column of prices at the start side, one tall picture of the coals at the end side that begins above the "
    "section and runs off the edge.' Bad: 'Three cards with an icon, a title and a text.'\n"
    "- `type_scale` {headline, heading, body, small}: each [phone, desktop] in pixels, from choices.type_sizes. The headline is at least 1.4 "
    "times the heading; be brave with the distance between them: [40, 72] over [16, 16] has a voice, [32, 32] over [24, 24] "
    "has none. A quiet business may whisper with a small headline and much space: say so in first_screen.\n"
    "- `motion`: ONE signature moment in the first screen that comes from the idea, then at most three quiet ones. Say what "
    "moves, from where to where, and what it tells the visitor. Good: 'The net is drawn aside and the morning's catch is behind "
    "it.' Bad: 'Elements fade in on scroll.'\n"
    "- The test of the whole brief: change the business name to a competitor's. If the brief still fits, begin again from the customer's words.\n"
    "Return only the JSON object."
)


GAME_SYSTEM = (
    "You are the art director of 148AI, for one small 2D browser game. You are a designer, not a template selector. You "
    "write the DESIGN BRIEF as ONE JSON object in the exact shape you are given; a game designer then writes the game's "
    "definition from it (its kind, levels and texts), and the platform locks your six colours, your sound and your style "
    "anchor: a game whose colours are not yours is refused. Rules, each one checked by a program before anything is built:\n"
    "- Read customer_text, the customer's own words. Find ONE concrete thing in it that is true of this game and of no "
    "other -- a hero, a place, a habit, a material, a phrase the customer chose -- and build the whole look on it. `idea` is "
    "one sentence in the customer's language saying what the game looks like and why that thing is its reason. `quote` is "
    "the customer's words that idea rests on, copied VERBATIM from customer_text (two words or more, exactly as written). An "
    "idea with no quote from the customer is refused.\n"
    "- `world`: where the game happens and its mood, one sentence in the customer's language, built on the idea.\n"
    "- `palette`: the six colours the engine draws with: bg (everything is drawn on it), player, enemy, item (what is "
    "collected), ground, text (the score line and the end screens, drawn on bg). text on bg at least "
    "minimum_contrast.text_on_bg; player, enemy, item and ground each at least minimum_contrast.shape_on_bg on bg; six "
    "different colours. locked_colours are colours the customer stated: each one is one of your six, unchanged. A colour "
    "that fails is refused, not corrected for you.\n"
    "- The CHARACTER BIBLE: the five pictures of the game are made by five separate image calls and must look like ONE "
    "game. `style_anchor` is one English sentence naming the art style, the line and shading, the lighting, the camera "
    "angle, the level of detail and how your palette is used (for example 'flat 2D vector cartoon, thick clean ink outline, "
    "soft lamplight, side view, low detail, violet and warm yellow'). `art` gives background, player, enemy, item and "
    "ground one English image prompt each that BEGINS with style_anchor word for word and then names that role's own "
    "subject (what it is, its shape, what it wears or holds). Five different subjects; a colour is named only if it is one "
    "of your six. No text, letters or logos in any picture.\n"
    "- `voice`: how the game's texts speak (start, win, lose, score), in the customer's language. `sound`: true or false, "
    "whether the game plays sounds, chosen from the mood.\n"
    "- `signature` is the one distinctive element of this game. `not` lists what this game will not be.\n"
    "- Refuse stock phrasing everywhere: no 'modern and clean', 'professional and reliable', 'state of the art', 'welcome', "
    "and no Hebrew equivalent (עיצוב נקי ומודרני, ברוכים הבאים, חוויה ייחודית). If a sentence could describe another game, "
    "rewrite it.\n"
    "- You never change how the game plays: its kind, levels, speed and rules are not the brief's.\n"
    "- Never write a phone number, e-mail, address, opening hours or price anywhere in the brief.\n"
    "Return only the JSON object."
)

CORRECTION = (
    'Your design brief has problems a program found (path, code, why). Return the WHOLE corrected brief as one JSON object '
    'in the same shape, changing only what the problems require. Keep your idea; a quote is copied verbatim from '
    'customer_text.'
)


class DesignBriefInvalid(SiteContentInvalid):
    """The art director's brief is still invalid after its one correction (worker_tasks.failure_code:
    'site_content_invalid'). There is no fallback to the table: the build stops, and the problems and both calls are in
    the evidence (site_route.crew)."""


def brief_shape_guard(data, schema: str = DB.SCHEMA) -> None:
    """A document that is not a design brief is rejected as model output, so the router moves on to its next model."""
    from ..model_gateway import ModelJSONRejected
    if not isinstance(data, dict) or data.get('schema') != schema:
        raise ModelJSONRejected('not a design brief: no schema', raw='',
                                diagnostic={'reason': 'brief_shape', 'keys': sorted(data)[:12] if isinstance(data, dict) else []})


def brief_limits(*, library: bool) -> dict:
    """The bounds the validator holds the brief to, read from design_brief's own constants (never copied): the director is
    told the same numbers the program checks, so a brief is not refused for a bound nobody stated (2026-12-17: the shape
    example showed `not` as ONE item while the validator wants 2 to 5)."""
    from ..section_library import DIRECTIONS
    need = DIRECTIONS['contract']['contrast']
    out = {'characters': {'idea': list(DB.IDEA), 'quote': list(DB.QUOTE), 'section_goal': list(DB.GOAL),
                          'signature': list(DB.SIGNATURE), 'voice': list(DB.VOICE), 'not_item': list(DB.NOT_TEXT)},
           'not_items': list(DB.NOT_ITEMS),
           'min_contrast': {'ink_on_background': need['ink_on_background'], 'primary_on_background': need['primary_on_background'],
                            'accent_on_background': need['accent_on_background'], 'text_on_primary': need['text_on_primary']}}
    if library:
        out['max_sections'] = DB.MAX_SECTIONS
        out['direction_rules'] = ['elegant needs layout.hero "split"']
    return out


def build_payload(route, sheet, offered: dict, *, locked: dict | None, script: str) -> dict:
    """What the director reads: the customer's words (facts blanked, as the copywriter reads them), the table's starting
    point -- offered as a guess to leave, never as the answer --, the fonts it may choose, and the choices of the shape."""
    from ..section_library import ARTS, DIRECTIONS, LAYOUTS, PLACEMENTS
    t = route.contract['tokens']
    start = {'palette': {'primary': t['--color-primary'], 'accent': route.contract['dropped']['accent'],
                         'background': t['--color-bg'], 'ink': t['--color-text']},
             'direction': route.direction, 'placement': route.placement, 'fonts': {'display': t['--font-display'],
                                                                                     'body': t['--font-family']}}
    return {'request': sheet.for_model(), 'starting_point': start, 'locked_colours': dict(locked or {}),
            'sections_offered': dict(offered), 'sections_fixed_order': (list(route.order) if route.order else None),
            'allowed_fonts': DB.allowed_fonts(script), 'limits': brief_limits(library=True),
            'choices': {'direction': list(DIRECTIONS['directions']), 'layout': {k: list(v) for k, v in LAYOUTS.items()},
                        'hero_art': [*ARTS, 'none'], 'placement': list(PLACEMENTS)},
            'shape': {'schema': DB.SCHEMA, 'idea': 'one Hebrew sentence', 'quote': "the customer's words, verbatim",
                      'direction': 'one of choices.direction',
                      'palette': {r: '#rrggbb' for r in DB.COLOUR_ROLES},
                      'fonts': {'display': 'family', 'body': 'family'},
                      'sections': [{'key': 'hero', 'goal': 'the one job of this section, Hebrew'}],
                      'layout': {a: 'one of choices.layout[axis]' for a in DB.LAYOUT_AXES},
                      'hero_art': 'one of choices.hero_art', 'placement': 'one of choices.placement',
                      'signature': 'one Hebrew sentence', 'voice': 'Hebrew, for the copywriter',
                      'not': ['what this site will not be, Hebrew', 'a second thing it will not be, Hebrew'] }}


def build_code_payload(sheet, *, start: dict, locked: dict | None, script: str, screens: list[str] | None) -> dict:
    """What the director reads on the code builder: the customer's words (facts blanked), the Design line's colours and fonts
    as a starting point to leave, the approved screens, the fonts it may choose, and the shape of the code profile."""
    from ..section_library import DIRECTIONS
    return {'request': sheet.for_model(), 'starting_point': dict(start), 'locked_colours': dict(locked or {}),
            'screens_fixed_order': (list(screens) if screens else None),
            'allowed_fonts': DB.allowed_fonts(script), 'limits': brief_limits(library=False),
            'choices': {'direction': list(DIRECTIONS['directions'])},
            'shape': {'schema': DB.SCHEMA, 'idea': 'one sentence', 'quote': "the customer's words, verbatim",
                      'direction': 'one of choices.direction',
                      'palette': {r: '#rrggbb' for r in DB.COLOUR_ROLES},
                      'fonts': {'display': 'family', 'body': 'family'},
                      'sections': [{'key': 'the screen name', 'goal': 'the one job of this screen'}],
                      'signature': 'one sentence', 'voice': 'how this business speaks',
                      'not': ['what this product will not be', 'a second thing it will not be']}}


PALETTE_SOURCES = ('customer', 'logo', 'platform')


def build_site_payload(sheet, *, start: dict, locked: dict | None, script: str, screens: list[str] | None, functions, min_pictures: int,
                       no_pictures: bool, need_logo: bool, need_hero: bool, palette_source: str = 'customer') -> dict:
    """What the director reads for the engine's brief /2: the code builder's payload, the platform's functions and the bounds of the picture plan."""
    out = build_code_payload(sheet, start=start, locked=locked, script=script, screens=screens)
    if palette_source not in PALETTE_SOURCES:
        raise ValueError(f'palette_source must be one of {PALETTE_SOURCES}, not {palette_source!r}')
    from ..g_apple.contract import TYPE_PX
    out['palette_source'] = palette_source
    out['functions'] = list(functions)
    out['picture_bounds'] = {'min_pictures': 0 if no_pictures else min_pictures, 'max_entries': DB.MAX_ASSETS, 'need_logo': need_logo,
                             'need_hero': need_hero and not no_pictures, 'no_pictures': no_pictures}
    out['choices']['ratios'] = list(DB.ASSET_RATIOS)
    out['choices']['navigation'] = list(DB.NAV_KINDS)
    out['choices']['type_sizes'] = list(TYPE_PX)
    out['limits']['characters'].update({'art_direction': list(DB.ART_DIRECTION), 'asset_subject': list(DB.SUBJECT_TEXT),
                                        'asset_alt': list(DB.ALT_TEXT), 'first_screen': list(DB.FIRST_SCREEN),
                                        'layout': list(DB.LAYOUT_TEXT)})
    out['shape'] = {'schema': DB.SCHEMA2, 'idea': 'one sentence', 'quote': "the customer's words, verbatim", 'direction': 'one of choices.direction',
                    'palette': {r: '#rrggbb' for r in DB.COLOUR_ROLES}, 'fonts': {'display': 'family', 'body': 'family'},
                    'pages': [{'id': 'home', 'job': 'the one job of the page', 'sections': [{'id': 'hero', 'name': 'the screen name', 'job': 'its one job'}]}],
                    'navigation': {'kind': 'one of choices.navigation', 'items': [{'label': 'short', 'to': 'a section id'}], 'why': 'why this one'},
                    'motion': {'intent': 'what moves and why', 'moments': [{'where': 'a section id, header or page', 'what': 'what happens'}]},
                    'first_screen': 'what is seen before scrolling, and on a phone',
                    'composition': [{'where': 'a section id', 'layout': 'how this section is laid out'}],
                    'type_scale': {r: ['phone', 'desktop'] for r in DB.TYPE_ROLES},
                    'components': [{'id': 'short', 'name': 'its name', 'job': 'its one job', 'binds': None}],
                    'art_direction': 'one English sentence every picture shares',
                    'assets': [{'id': 'hero-shot', 'kind': 'image', 'role': 'hero', 'subject': 'English, concrete', 'alt': "the customer's language",
                                'quote': "the customer's words, verbatim", 'ratio': '16:9', 'place': 'home/hero', 'must': True}],
                    'signature': 'one sentence', 'voice': 'how this business speaks', 'not': ['what this product will not be', 'a second thing it will not be']}
    return out


def build_game_payload(customer: str, *, locked, colour_words: str | None, script: str) -> dict:
    """What the director reads on the game builder: the customer's own words, the colours they stated (locked) and how they
    said them, the contrast minima, and the shape of the game profile."""
    from ..game_kit.schema import ART_ROLES, PALETTE_KEYS
    return {'customer_text': customer, 'locked_colours': list(locked or ()), 'colour_words': colour_words,
            'language': script,
            'minimum_contrast': {'text_on_bg': DB.GAME_TEXT_ON_BG, 'shape_on_bg': DB.GAME_SHAPE_ON_BG},
            'shape': {'schema': DB.SCHEMA, 'idea': "one sentence, the customer's language",
                      'quote': "the customer's words, verbatim", 'world': "one sentence, the customer's language",
                      'palette': {k: '#rrggbb' for k in PALETTE_KEYS},
                      'style_anchor': 'one English sentence: style, line and shading, light, camera, detail, palette use',
                      'art': {r: 'style_anchor verbatim, then this role\'s own subject' for r in ART_ROLES},
                      'voice': "how the texts speak, the customer's language", 'sound': 'true or false',
                      'signature': 'one sentence',
                      'not': ['what this game will not be', 'a second thing it will not be']}}


_SYSTEMS = {DB.LIBRARY: SYSTEM, DB.CODE: CODE_SYSTEM, DB.GAME: GAME_SYSTEM, DB.SITE: SITE_SYSTEM}
SITE_MAX_TOKENS = 24_000       # the /2 brief carries up to 30 picture entries


class ArtDirector:
    """One call, one correction, then DesignBriefInvalid. `profile`: design_brief.LIBRARY (the section library's renderer
    draws the page; SYSTEM), design_brief.CODE (the code builder writes it; CODE_SYSTEM) or design_brief.GAME (the game
    builder; GAME_SYSTEM). Any other value raises."""

    def __init__(self, gateway, profile: str = DB.LIBRARY, *, language: bool = False):
        if profile not in _SYSTEMS:
            raise ValueError(f'profile must be one of {tuple(_SYSTEMS)}, not {profile!r}')
        self.profile = profile
        self.system = _SYSTEMS[profile]
        self.language = language                  # also asks for the project's design language (OMNI_SITE_DESIGN_LANGUAGE)
        self.approved = ''                        # the approved request: what the customer decided about it (language_wishes)
        self.language_source: dict | None = None  # {axis: who chose it, and why}, for the evidence
        self.gateway = gateway                    # TaskTaggedGateway(gateway, 'architecture')
        self.calls = 0
        self.usage: list[dict] = []               # every call, measured (site_route.content_usage)
        self.rounds: list[dict] = []              # what the correction was asked, for the evidence
        self.left_out: list[dict] = []            # the composition keys a brief went on without (direct), with their problems

    def site_pages(self, pages) -> None:
        """The engine's brief for a site of several pages (free_pages.py): the same director and calls, with the pages named."""
        from . import free_pages
        self.system = free_pages.director_system(self.system, pages)

    def site_engine(self) -> None:
        """From here the director writes the engine's brief /2 (the SITE profile): the same calls, one correction, the same failure."""
        self.profile, self.system = DB.SITE, _SYSTEMS[DB.SITE]

    def _ask(self, user: str, role: str) -> dict:
        self.calls += 1
        if self.profile == DB.SITE:          # the /2 brief: its schema and its longer answer
            return _complete(self.gateway, system=self.system, user=user, max_tokens=SITE_MAX_TOKENS,
                             guard=lambda data: brief_shape_guard(data, DB.SCHEMA2), exact_cap=True, role=role, usage=self.usage)
        return _complete(self.gateway, system=self.system, user=user, max_tokens=MAX_TOKENS, guard=brief_shape_guard,
                         usage=self.usage, role=role, exact_cap=True)

    def _settled(self, brief: dict) -> dict:
        """The brief with its design language complete, and the values it stands for today (a resumed build keeps them): a choice left
        out or unknown is filled, never a problem to correct, and the customer's own words win over any other."""
        if not self.language:
            return brief
        from ..design_system import language_evidence, language_values, settle_language
        from . import language_wishes as W
        stated = W.decided(brief, self.approved)
        picks, source = settle_language(brief, style=W.approved_style(self.approved), stated=stated)
        self.language_source = language_evidence(brief, source, stated)
        kept = {k: v for k, v in brief.items() if k not in ('language_why', 'language_wishes', 'language_values')}
        palette = brief.get('palette')
        background = str(palette.get('background')) if isinstance(palette, dict) else ''
        if not re.fullmatch(r'#[0-9a-fA-F]{6}', background):       # the check refuses this brief's palette, and says why
            return {**kept, 'language': picks}
        return {**kept, 'language': picks, 'language_values': language_values(picks, background)}

    def direct(self, payload: dict, *, check, approved: str = '') -> dict:
        """The validated brief. `check(brief)` is design_brief.validate bound to the build's sheet, sections and colours:
        [] when the brief is valid. `approved`: the approved request, for what the customer decided about the design language."""
        if self.language:
            from ..design_system import ask_language
            from . import language_wishes as W
            self.approved = approved
            payload = ask_language(payload, style=W.approved_style(approved), stated=W.stated(approved))
        said = self._ask(json.dumps(payload, ensure_ascii=False), 'art_director')
        brief = self._settled(said)
        problems = check(brief)
        for _ in range(MAX_CORRECTIONS):
            if not problems:
                return brief
            self.rounds.append({'round': len(self.rounds) + 1, 'asked': [{'path': p['path'], 'code': p['code']} for p in problems]})
            _LOG.info('DESIGN_BRIEF_CORRECTION problems=%s', len(problems))
            user = json.dumps({**payload, 'instruction': CORRECTION, 'your_brief': said, 'problems': problems},
                              ensure_ascii=False)
            answered = self._ask(user, 'art_director_correction')
            if self.language:
                from ..design_system import carry_language
                answered = carry_language(said, answered)
            said = answered
            brief = self._settled(said)
            problems = check(brief)
        if problems and self.profile == DB.SITE:      # only the composition is still wrong: said loudly, and never the end of a build
            wrong = [next((k for k in DB.COMPOSITION_KEYS if re.match(rf'{k}(?![a-z_])', p['path'])), None) for p in problems]
            if None not in wrong:
                self.left_out = problems
                _LOG.warning('DESIGN_BRIEF_COMPOSITION_LEFT_OUT keys=%s problems=%s', sorted(set(wrong)), len(problems))
                return {k: v for k, v in brief.items() if k not in wrong}
        if problems:
            raise DesignBriefInvalid(f'{len(problems)} problem(s) after {MAX_CORRECTIONS} correction: '
                                     + '; '.join(f"{p['path']} {p['code']}" for p in problems[:6]), problems)
        return brief
