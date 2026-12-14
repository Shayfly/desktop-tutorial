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

Money: the call goes through the build's routed gateway like every other call, so the reservation, the budget and the
attempt ledger apply unchanged. It asks for an explicit output cap (MAX_TOKENS) and says `exact_cap`: the router keeps
that cap on the owner's stage plan (no stage floor, no widening to the model's maximum; routed_gateway.py).
"""
from __future__ import annotations

import json
import logging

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
    "- You never change what the product does: no feature, screen, field or rule is added or removed by the brief.\n"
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


def brief_shape_guard(data) -> None:
    """A document that is not a design brief is rejected as model output, so the router moves on to its next model."""
    from ..model_gateway import ModelJSONRejected
    if not isinstance(data, dict) or data.get('schema') != DB.SCHEMA:
        raise ModelJSONRejected('not a design brief: no schema', raw='',
                                diagnostic={'reason': 'brief_shape', 'keys': sorted(data)[:12] if isinstance(data, dict) else []})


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
            'allowed_fonts': DB.allowed_fonts(script),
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
                      'not': ['what this site will not be, Hebrew'] }}


def build_code_payload(sheet, *, start: dict, locked: dict | None, script: str, screens: list[str] | None) -> dict:
    """What the director reads on the code builder: the customer's words (facts blanked), the Design line's colours and fonts
    as a starting point to leave, the approved screens, the fonts it may choose, and the shape of the code profile."""
    from ..section_library import DIRECTIONS
    return {'request': sheet.for_model(), 'starting_point': dict(start), 'locked_colours': dict(locked or {}),
            'screens_fixed_order': (list(screens) if screens else None),
            'allowed_fonts': DB.allowed_fonts(script),
            'choices': {'direction': list(DIRECTIONS['directions'])},
            'shape': {'schema': DB.SCHEMA, 'idea': 'one sentence', 'quote': "the customer's words, verbatim",
                      'direction': 'one of choices.direction',
                      'palette': {r: '#rrggbb' for r in DB.COLOUR_ROLES},
                      'fonts': {'display': 'family', 'body': 'family'},
                      'sections': [{'key': 'the screen name', 'goal': 'the one job of this screen'}],
                      'signature': 'one sentence', 'voice': 'how this business speaks',
                      'not': ['what this product will not be']}}


class ArtDirector:
    """One call, one correction, then DesignBriefInvalid. `profile`: design_brief.LIBRARY (the section library's renderer
    draws the page; SYSTEM) or design_brief.CODE (the code builder writes it; CODE_SYSTEM). Any other value raises."""

    def __init__(self, gateway, profile: str = DB.LIBRARY):
        if profile not in DB.PROFILES:
            raise ValueError(f'profile must be one of {DB.PROFILES}, not {profile!r}')
        self.profile = profile
        self.system = SYSTEM if profile == DB.LIBRARY else CODE_SYSTEM
        self.gateway = gateway                    # TaskTaggedGateway(gateway, 'architecture')
        self.calls = 0
        self.usage: list[dict] = []               # every call, measured (site_route.content_usage)
        self.rounds: list[dict] = []              # what the correction was asked, for the evidence

    def _ask(self, user: str, role: str) -> dict:
        self.calls += 1
        return _complete(self.gateway, system=self.system, user=user, max_tokens=MAX_TOKENS, guard=brief_shape_guard,
                         usage=self.usage, role=role, exact_cap=True)

    def direct(self, payload: dict, *, check) -> dict:
        """The validated brief. `check(brief)` is design_brief.validate bound to the build's sheet, sections and colours:
        [] when the brief is valid."""
        brief = self._ask(json.dumps(payload, ensure_ascii=False), 'art_director')
        problems = check(brief)
        for _ in range(MAX_CORRECTIONS):
            if not problems:
                return brief
            self.rounds.append({'round': len(self.rounds) + 1, 'asked': [{'path': p['path'], 'code': p['code']} for p in problems]})
            _LOG.info('DESIGN_BRIEF_CORRECTION problems=%s', len(problems))
            user = json.dumps({**payload, 'instruction': CORRECTION, 'your_brief': brief, 'problems': problems},
                              ensure_ascii=False)
            brief = self._ask(user, 'art_director_correction')
            problems = check(brief)
        if problems:
            raise DesignBriefInvalid(f'{len(problems)} problem(s) after {MAX_CORRECTIONS} correction: '
                                     + '; '.join(f"{p['path']} {p['code']}" for p in problems[:6]), problems)
        return brief
