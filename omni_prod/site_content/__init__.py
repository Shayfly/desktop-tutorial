"""The content-document route (the wiring judges' winner, 2026-11-20; slice 1, the CTO's decisions of 2026-11-21).

For an approved CONTENT-ONLY Hebrew business site, the model no longer writes app.py or HTML. It writes the site's
copy as ONE JSON document, validated before rendering; the platform renders the section library deterministically
with the build's design contract, fills every fact from the fact sheet (fact_canon on the approved prompt), and writes
a fixed GET-only app.py, fixed tests and a manifest that covers every acceptance id. The engine loop, the executor chain
and every gate are unchanged; only the architect, the generator and the repairer of the engine are replaced, and two
route-level executors are added (agents.AdvisoryFilterExecutor, agents.SiteParityExecutor).

  OMNI_SITE_LIBRARY = off | accounts | on   (default off; any other value raises)
  OMNI_SITE_LIBRARY_ACCOUNTS                 comma list of account ids, read when the flag is 'accounts' (an empty
                                             list with 'accounts' raises: never a silent off)

  OMNI_SITE_PAGES   = off | on               (default off; any other value raises) -- the owner, 2026-12-01 ("חלונות,
                                             דפים, סדר"): on the route, a business site is built as several pages from
                                             the same content document (section_library/site_plan.py): no model call
                                             more. Off, the route builds the one page it always built.
                                             On, only a request that asks for a catalogue or several pages gets pages
                                             (site_plans.json multi_page_words); a simple site stays one page.

  OMNI_SITE_CREW    = off | owner            (default off; any other value raises) -- the website crew (the owner, 2026-12-11,
                                             "סוכנים כבני אדם"): on the library route, an art director writes the design brief
                                             first (site_content/art_director.py, design_brief.py): the idea, the palette, two
                                             fonts, the section order, the layout switches, the hero drawing and the voice, all
                                             of it only what the renderer accepts. 'owner' is the owner's account alone
                                             (pricing.owner_account, never OMNI_FOUNDER_ACCOUNT_IDS); there is no 'all'.
                                             A brief that stays invalid after its one correction fails the build loudly:
                                             never a silent fall back to the table of palettes and directions.
                                             Then a page developer (site_content/page_developer.py) writes the page's design layer
                                             as CSS, one small call per group of sections, held to css_guard.py; the look's
                                             findings (contrast, focus, the visual check, right to left, the design gate) go back to
                                             it, at most twice (owners.DESIGN_OWNED). The stylesheet is in content/design.json.
                                             Last, a reviewer on the `review` stage (site_content/page_reviewer.py) judges the
                                             finished page against the brief and returns bounded fixes to the developer, at most
                                             five times (the owner, 2026-12-13), with its own ceilings; the best page ships even
                                             when the reviewer is still unhappy, with what is left in the evidence (crew.review,
                                             leftover_findings); the build does not fail. Its distinctness metric is a seam that
                                             stays NOT_RUN (page_reviewer.measure_distinctness says why).

  OMNI_SITE_CREW_CODE = off | owner        (default off; any other value raises) -- the crew on the code builder (the owner,
                                             2026-12-14: "the design crew must be in EVERY build ... Unify the routes into ONE
                                             route"): a web build that does not take the library route (an app, a form, a
                                             language switch) gets the art director's brief first, on the `code` profile, and
                                             the code builder builds from it (site_content/crew_stage.py). 'owner' also needs
                                             crew_on() (OMNI_SITE_CREW=owner and the owner's account); there is no 'all'.

  OMNI_SITE_CREW_CODE_REVIEW = off | owner (default off; any other value raises) -- the crew's reviewer on the code builder
                                             (one-route PR 2): after the build passed every gate, a vision model judges visual
                                             QA's screenshots of it against the art director's brief and may return it to the
                                             developer at most twice; a revision ships only when it passes every gate again
                                             (site_content/crew_review.py). 'owner' also needs crew_code_on() and the brief.
  OMNI_SITE_FULL_PAGE = off | owner        (default off; any other value raises) -- the owner's account only: where the route
                                             would take a one-page content site, the developer model writes the whole page
                                             instead (full_page.py: the platform keeps the server, tests, manifest, legal
                                             page and gate-FULL_PAGE). Needs OMNI_SITE_CREW_CODE and
                                             OMNI_SITE_CREW_CODE_REVIEW at 'owner'. The nightly self-test and a multi-page
                                             site stay on the library.
  OMNI_SITE_CREW_GAME = off | owner        (default off; any other value raises) -- the crew on the 2D game builder (the owner,
                                             2026-12-14, of games: "צוות העיצוב יתחיל לעבוד על זה"): the art director writes
                                             the game's brief first, on the `game` profile, and the game's definition must hold
                                             its colours, sound and art style (site_content/crew_game.py). 'owner' also needs
                                             crew_on(); there is no 'all'.
  OMNI_SITE_DESIGN_LANGUAGE = off | owner  (default off; any other value raises) -- track E08, 2026-12-24: the art director's brief
                                             also chooses the project's design language (type steps, density, corners, surface,
                                             motion; design_system.LANGUAGE), and the contract writes it as the values of its
                                             own tokens. Read only on a build the crew works on; it never fails one.
  OMNI_SITE_PAGE_WRITER_CEILING = owner | off (default owner; any other value raises) -- the page developer's cost ceiling per
                                             build: 8 USD on the owner's account (the owner, 2026-12-22), 4 USD on every other
                                             account and, with 'off', on his (page_developer.OWNER_MAX_COST_USD, MAX_COST_USD).

With the flag off nothing here touches the engine: install() decides 'legacy' with reason flag_off, logs it, records
it for the evidence and returns -- the build is byte-identical to a build without this module
(tests/test_site_content_route.py). Every other legacy decision names its reason too (decide()); there is no silent
path, and no fallback to the legacy generator once the route was chosen.

Slice 1 scope: Hebrew; content_only_approved; one main phone, at most one address and one e-mail; WhatsApp only when the
customer's own words name it and its number is known; every palette in section_library.DIRECTIONS; no approved
window the library does not render (it renders section_library.RENDERED_WINDOWS: the cookie banner, DECISIONS.md
question 14 (b)); the logo or icon is the header's brand slot; other images only in the hero and story places; the customer's outline only when
every title maps to a library section (OUTLINE_MAP, exact titles, never guessed); no plan-governed approved
criteria. The fonts are a pair from the font-pair library (omni_prod/typography, warehouse 126), not the Design
line's one font.
"""
from __future__ import annotations

import datetime
import logging
import os
import re
from dataclasses import dataclass, field

FLAG = 'OMNI_SITE_LIBRARY'
ACCOUNTS = 'OMNI_SITE_LIBRARY_ACCOUNTS'
MODES = ('off', 'accounts', 'on')
SITE_PAGES_FLAG = 'OMNI_SITE_PAGES'
SITE_PAGES_MODES = ('off', 'on')
CREW_FLAG = 'OMNI_SITE_CREW'
CREW_MODES = ('off', 'owner')
ROUTE = 'section_library'
LEGACY = 'legacy'
_LOG = logging.getLogger(__name__)

# The customer's section titles (page_outline.outline) that name a library section, exactly (after spaces and quotes
# are normalised). A title not listed sends the build to the legacy path with that title as the reason.
OUTLINE_MAP = {
    'hero': ('פתיח', 'פתיחה', 'הירו', 'באנר', 'באנר ראשי', 'hero', 'intro', 'introduction', 'opening'),
    'services': ('שירותים', 'השירותים שלנו', 'תחומי התמחות', 'תחומי עיסוק', 'תחומי פעילות', 'מה אנחנו עושים',
                 'הטיפולים שלנו', 'טיפולים'),
    'about': ('על המשרד', 'עלינו', 'אודות', 'על העסק', 'מי אנחנו', 'הסיפור שלנו', 'על הקליניקה', 'על המרפאה',
              'על הסטודיו', 'קצת עלינו'),
    'process': ('איך זה עובד', 'תהליך העבודה', 'איך עובדים', 'שלבי העבודה', 'התהליך', 'איך זה עובד?'),
    'faq': ('שאלות נפוצות', 'שאלות ותשובות', 'שו"ת'),
    'contact': ('צור קשר', 'צרו קשר', 'יצירת קשר', 'פרטי התקשרות', 'דברו איתנו'),
    'testimonials': ('המלצות', 'המלצות לקוחות', 'לקוחות ממליצים', 'מה אומרים עלינו'),
    'pricelist': ('מחירון', 'מחירים', 'תפריט'),
}
_TITLE_TO_KEY = {t: k for k, titles in OUTLINE_MAP.items() for t in titles}

# A palette's own sections are the page structure of ITS trade (counsel, the neutral palette: a process and a FAQ).
# For a business whose category the brief does not name, only the sections the customer's own words fill are
# required; the palette's others are offered as optional ("include it only with real content"), never demanded --
# demanded, the model invents them (bld_3938e570: a fee in sections.process.lead). The customer's outline, when given,
# is still the page (map_outline): this applies only without one.
UNNAMED_REQUIRED = ('hero', 'services', 'about', 'cta', 'contact')


def unnamed_entry(entry: dict) -> dict:
    """A library palette entry for a business with no named category: its required sections cut to UNNAMED_REQUIRED,
    the rest listed in 'optional_sections' (schema.offered_sections offers them as optional)."""
    return {**entry, 'sections': [s for s in entry['sections'] if s in UNNAMED_REQUIRED],
            'optional_sections': [s for s in entry['sections'] if s not in UNNAMED_REQUIRED]}


def mode() -> str:
    """OMNI_SITE_LIBRARY: off | accounts | on. Any other value raises; never a silent default."""
    value = os.environ.get(FLAG, 'off').strip().lower()
    if value not in MODES:
        raise ValueError(f'{FLAG} must be one of {MODES}, not {value!r}')
    return value


def site_pages_mode() -> str:
    """OMNI_SITE_PAGES: off | on. Any other value raises; never a silent default."""
    value = os.environ.get(SITE_PAGES_FLAG, 'off').strip().lower()
    if value not in SITE_PAGES_MODES:
        raise ValueError(f'{SITE_PAGES_FLAG} must be one of {SITE_PAGES_MODES}, not {value!r}')
    return value


PAGE_WRITER_CEILING_FLAG = 'OMNI_SITE_PAGE_WRITER_CEILING'
PAGE_WRITER_CEILING_MODES = ('off', 'owner')


def page_writer_owner_ceiling(account_id) -> bool:
    """OMNI_SITE_PAGE_WRITER_CEILING: owner (default) | off. Whether this account's page developer has the owner's cost ceiling
    (page_developer.OWNER_MAX_COST_USD) in place of MAX_COST_USD: the flag is 'owner' AND the account is the owner's
    (pricing.owner_account, the hard-coded id). The owner approved it for his account on 2026-12-22, so it is the default;
    'off' puts his account back on everyone's ceiling. Any other value raises, whatever the account."""
    value = os.environ.get(PAGE_WRITER_CEILING_FLAG, 'owner').strip().lower()
    if value not in PAGE_WRITER_CEILING_MODES:
        raise ValueError(f'{PAGE_WRITER_CEILING_FLAG} must be one of {PAGE_WRITER_CEILING_MODES}, not {value!r}')
    from .. import pricing
    return value == 'owner' and pricing.owner_account(account_id)


def crew_mode() -> str:
    """OMNI_SITE_CREW: off | owner. Any other value raises; never a silent default (an unknown value is never read as off)."""
    value = os.environ.get(CREW_FLAG, 'off').strip().lower()
    if value not in CREW_MODES:
        raise ValueError(f'{CREW_FLAG} must be one of {CREW_MODES}, not {value!r}')
    return value


def crew_on(account_id) -> bool:
    """Whether the website crew works on this account's builds: the flag is 'owner' AND the account is the owner's
    (pricing.owner_account, the hard-coded id: an operator list cannot widen it). The flag is read first, so a bad value
    raises whatever the account."""
    if crew_mode() != 'owner':
        return False
    from ..pricing import owner_account
    return owner_account(account_id)


def library_on(account_id: str | None) -> bool:
    """Whether the content route is on for this account (the flag's own reading, decide()): the conversation asks the
    questions of the route (the main phone) only then, so flag-off behaviour is unchanged (review I7)."""
    m = mode()
    return m == 'on' or (m == 'accounts' and bool(account_id) and str(account_id) in accounts())


CREW_CODE_FLAG = 'OMNI_SITE_CREW_CODE'
CREW_CODE_MODES = ('off', 'owner')


def crew_code_mode() -> str:
    """OMNI_SITE_CREW_CODE: off | owner. Any other value raises; never a silent default."""
    value = os.environ.get(CREW_CODE_FLAG, 'off').strip().lower()
    if value not in CREW_CODE_MODES:
        raise ValueError(f'{CREW_CODE_FLAG} must be one of {CREW_CODE_MODES}, not {value!r}')
    return value


CREW_CODE_REVIEW_FLAG = 'OMNI_SITE_CREW_CODE_REVIEW'
CREW_CODE_REVIEW_MODES = ('off', 'owner')


def crew_code_review_mode() -> str:
    """OMNI_SITE_CREW_CODE_REVIEW: off | owner. Any other value raises; never a silent default."""
    value = os.environ.get(CREW_CODE_REVIEW_FLAG, 'off').strip().lower()
    if value not in CREW_CODE_REVIEW_MODES:
        raise ValueError(f'{CREW_CODE_REVIEW_FLAG} must be one of {CREW_CODE_REVIEW_MODES}, not {value!r}')
    return value


def crew_code_on(account_id) -> bool:
    """Whether the crew works on this account's code-builder builds: OMNI_SITE_CREW_CODE is 'owner' AND crew_on() (the
    website crew's own flag and the owner's account). Both flags are read first, so a bad value of either raises whatever
    the account."""
    code = crew_code_mode()
    crew = crew_on(account_id)
    return code == 'owner' and crew


FULL_PAGE_FLAG = 'OMNI_SITE_FULL_PAGE'
FULL_PAGE_MODES = ('off', 'owner')


def full_page_mode() -> str:
    """OMNI_SITE_FULL_PAGE: off | owner. Any other value raises; never a silent default."""
    value = os.environ.get(FULL_PAGE_FLAG, 'off').strip().lower()
    if value not in FULL_PAGE_MODES:
        raise ValueError(f'{FULL_PAGE_FLAG} must be one of {FULL_PAGE_MODES}, not {value!r}')
    return value


def full_page_on(account_id) -> bool:
    """Whether this account's one-page content sites are written whole by the developer: OMNI_SITE_FULL_PAGE is 'owner', the
    account is the owner's, and the crew and its reviewer are on for the code builder."""
    if full_page_mode() != 'owner':
        return False
    from .. import pricing
    if not pricing.owner_account(account_id):
        return False
    if crew_code_on(account_id) and crew_code_review_mode() == 'owner':
        return True
    _LOG.warning('SITE_FULL_PAGE_NOT_USED %s=owner needs %s=owner and %s=owner: the library route builds the site',
                 FULL_PAGE_FLAG, CREW_CODE_FLAG, CREW_CODE_REVIEW_FLAG)
    return False


def full_page_takes(account_id, palette: str, prompt: str, *, outline: bool) -> bool:
    """full_page_on, and the site is one page (a multi-page site stays on the library). decide() and the direction sketch
    ask this one function. A request that was read is answered by its approved reading, not by the words."""
    if not full_page_on(account_id):
        return False
    from . import reading
    found = reading.plan_of_prompt(prompt)
    if found is not None:
        return found.mechanism == reading.FREE_PAGE
    if site_pages_mode() != 'on':
        return True
    from ..section_library import site_plan as SP
    from . import facts as Fx
    return SP.kind_for_request(palette, Fx.customer_text(prompt), outline=outline)[0] == SP.LANDING


DESIGN_SAFE_REPAIR_FLAG = 'OMNI_SITE_DESIGN_SAFE_REPAIR'
DESIGN_SAFE_REPAIR_MODES = ('off', 'owner')


def design_safe_repair_mode() -> str:
    """OMNI_SITE_DESIGN_SAFE_REPAIR: off | owner (default off). Any other value raises; never a silent default."""
    value = os.environ.get(DESIGN_SAFE_REPAIR_FLAG, 'off').strip().lower()
    if value not in DESIGN_SAFE_REPAIR_MODES:
        raise ValueError(f'{DESIGN_SAFE_REPAIR_FLAG} must be one of {DESIGN_SAFE_REPAIR_MODES}, not {value!r}')
    return value


def design_safe_repair_on(account_id) -> bool:
    """The paid half of keeping a free page's design while it is repaired (a stronger first repair, a look at the
    screenshots, a return for a lost design, one correction of a rejected return): the owner's account only."""
    if design_safe_repair_mode() != 'owner':
        return False
    from .. import pricing
    return bool(pricing.owner_account(account_id))


DESIGN_LANGUAGE_FLAG = 'OMNI_SITE_DESIGN_LANGUAGE'
DESIGN_LANGUAGE_MODES = ('off', 'owner')


def design_language_mode() -> str:
    """OMNI_SITE_DESIGN_LANGUAGE: off | owner. Any other value raises; never a silent default. Read only where the crew is being
    installed (crew_on or crew_code_on already said yes: the owner's account), so a bad value never touches another account."""
    value = os.environ.get(DESIGN_LANGUAGE_FLAG, 'off').strip().lower()
    if value not in DESIGN_LANGUAGE_MODES:
        raise ValueError(f'{DESIGN_LANGUAGE_FLAG} must be one of {DESIGN_LANGUAGE_MODES}, not {value!r}')
    return value


CREW_GAME_FLAG = 'OMNI_SITE_CREW_GAME'
CREW_GAME_MODES = ('off', 'owner')


def crew_game_mode() -> str:
    """OMNI_SITE_CREW_GAME: off | owner. Any other value raises; never a silent default."""
    value = os.environ.get(CREW_GAME_FLAG, 'off').strip().lower()
    if value not in CREW_GAME_MODES:
        raise ValueError(f'{CREW_GAME_FLAG} must be one of {CREW_GAME_MODES}, not {value!r}')
    return value


def crew_game_on(account_id) -> bool:
    """Whether the crew works on this account's game builds: OMNI_SITE_CREW_GAME is 'owner' AND crew_on() (the website
    crew's own flag and the owner's account). Both flags are read first, so a bad value of either raises whatever the
    account."""
    game = crew_game_mode()
    crew = crew_on(account_id)
    return game == 'owner' and crew


def accounts() -> set[str]:
    listed = {a.strip() for a in os.environ.get(ACCOUNTS, '').split(',') if a.strip()}
    if not listed:
        raise ValueError(f'{FLAG}=accounts needs {ACCOUNTS}; none is listed')
    return listed


@dataclass
class Route:
    route: str
    reason: str
    prompt: str = ''
    palette: str | None = None
    palette_entry: dict = field(default_factory=dict)
    direction: str | None = None
    voice: str = ''
    contract: dict | None = None
    contract_fp: str | None = None
    contract_source: str | None = None
    canon_hash: str | None = None
    order: list[str] | None = None
    outline_titles: dict = field(default_factory=dict)
    title: str = ''
    year: str = ''
    # Warehouse 127: the business category, how it was found ('named' in the brief, or 'nearest' by similarity), and
    # the domain file it reads (None: no domain file for this category yet -- recorded, never a neighbour).
    category: str | None = None
    category_found: str | None = None
    domain: str | None = None
    domain_facts: list = field(default_factory=list)
    domain_words: list = field(default_factory=list)       # the trade's verified Hebrew words (warehouse 127)
    # route-honesty (2026-11-25): `category` is the business, set only when the brief names it ('named'); the palette,
    # art direction and fonts come from `palette_category` ('nearest', or 'none': the neutral NO_SIGNAL palette)
    palette_category: str | None = None
    windows: tuple[str, ...] = ()          # the approved windows the library renders on this route
    # Warehouse 129/126: the page's script and the font pair locked into its contract (None off the route).
    script: str | None = None
    font_pair: str | None = None
    # 2026-11-30: how the page's pictures sit (section_library.PLACEMENTS): the customer's words, else the palette's default
    placement: str | None = None
    # 2026-12-01 (OMNI_SITE_PAGES=on): the kind of site the business gets (section_library.site_plan.KINDS) and why;
    # None with the flag off -- the route then builds its one page and nothing about pages is recorded
    site_kind: str | None = None
    site_why: str | None = None
    # the website crew's design brief (OMNI_SITE_CREW=owner): the hero's drawing; None unless the art director set it
    hero_art: str | None = None
    # 2026-12-21 (OMNI_SITE_MOTION=owner, the owner's account): the page gets the motion pack (site_motion.py); False for every other build
    motion_pack: bool = False
    # 2026-12-25 (the restaurant audit, OMNI_SITE_ART=owner and the owner's account): the price list's groups fold open and closed (section_library.pricelist)
    menu_accordion: bool = False
    # the owner's account with OMNI_SITE_ART=owner (site_art.py; the owner, 2026-12-21: no picture is drawn in code): the hero has no line-art panel.
    # False for every other account and with the flag off, which keep the direction's drawing.
    no_line_art: bool = False
    # the website engine (reading.py): the plan the approved reading gave this build; None when the request was not read (every other build)
    reading: dict | None = None

    def to_dict(self) -> dict:
        out = {'route': self.route, 'reason': self.reason, 'palette': self.palette, 'direction': self.direction,
               'contract': self.contract_fp, 'contract_source': self.contract_source, 'canon_hash': self.canon_hash,
               'order': self.order, 'outline_titles': self.outline_titles, 'category': self.category,
               'category_found': self.category_found, 'domain': self.domain, 'domain_facts': self.domain_facts,
               'palette_category': self.palette_category,
               'windows': list(self.windows),
               'script': self.script, 'font_pair': self.font_pair,
               'fonts': (self.contract or {}).get('fonts')}
        if self.reading is not None:
            out['reading'] = self.reading
        if self.site_kind is not None:
            out.update(site_kind=self.site_kind, site_why=self.site_why)
        if self.hero_art is not None:
            out['hero_art'] = self.hero_art
        if self.motion_pack:            # OMNI_SITE_MOTION=owner: the build's evidence says the pack was on (no key at all for any other build)
            out['motion_pack'] = True
        if self.no_line_art:
            out['no_line_art'] = True
        if self.menu_accordion:         # 2026-12-25: the build's evidence says the menu was folded (no key at all for any other build)
            out['menu_accordion'] = True
            from ..site_art import menu_folds
            if not menu_folds(self.palette_category):      # the owner's art, a price list left open (not a food business)
                out['menu_fold'] = False
        return out


def _norm_title(title: str) -> str:
    return ' '.join(re.sub(r'["\'״׳:.]+$|^["\']+', '', (title or '').strip()).split())


def map_outline(sections: list[tuple[str, str]]) -> tuple[list[str] | None, dict, str | None]:
    """(section keys in the customer's order, {key: the customer's title}, the reason it cannot be mapped or None)."""
    if not sections:
        return None, {}, None
    keys, titles = [], {}
    for title, _ in sections:
        key = _TITLE_TO_KEY.get(_norm_title(title))
        if key is None:
            return None, {}, f'outline_unmapped: {title[:40]}'
        if key in keys:
            return None, {}, f'outline_repeated: {key}'
        keys.append(key)
        if key != 'hero':
            titles[key] = title.strip()
    if 'hero' in keys and keys[0] != 'hero':
        return None, {}, 'outline_hero_not_first'
    return keys, titles, None


def _account(request) -> str | None:
    value = (request or {}).get('user_id')
    return str(value) if value else None


@dataclass(frozen=True)
class Direction:
    """The design direction of one request: what the build and the direction sketch (S6.3) both read, so a sketch shows
    the direction the build takes. `reason` is the first precondition that failed (the build then leaves the library
    route, by name) or None; the fields past the failed step stay empty. It reads no flag, no account and no window:
    those are the route's own preconditions (decide())."""
    reason: str | None = None
    category: str | None = None
    domain_kw: dict = field(default_factory=dict)      # category, category_found, palette_category, domain, ...
    palette: str | None = None
    entry: dict | None = None
    colours: dict | None = None
    script: str | None = None
    sheet: object = None
    business: str | None = None
    pair: dict | None = None
    contract: dict | None = None
    contract_source: str | None = None
    order: list | None = None
    titles: dict = field(default_factory=dict)


def direction(prompt: str, *, lang: str = 'he', phone_optional: bool = False) -> Direction:
    """Category, palette, art direction, font pair, design contract and section order of a request, with the checks in
    the order decide() has always made them. One function for the build and the sketch (S6.3 slice 0): no copy.

    `phone_optional` is for the sketch alone (a sketch is drawn before the customer gave the phone): a request with NO
    phone at all is not a problem then (two phones still are). decide(), the build, never passes it."""
    from . import facts as Fx
    request_text = Fx.request_text(prompt)
    from .. import vertical_palettes as VP
    from ..section_library import DIRECTIONS
    # The business is only a category the brief NAMES; the palette may come from a near one or the neutral one
    # (VP.identify). bld_3938e570 (2026-11-25): a smoke shop with no signal took the neutral palette's category
    # ('lawyers') as its business -- the lawyer domain, its facts and trade words, and the lawyer palette's required
    # process and FAQ sections -- and the build died on an invented fee in sections.process.lead.
    who = VP.identify(request_text)
    category, palette_category = who['category'], who['palette_category']
    from ..domain_registry import domain_for, trade_words
    domain = domain_for(category)
    domain_kw = dict(category=category, category_found=who['found'], palette_category=palette_category,
                     domain=domain['slug'] if domain else None,
                     domain_facts=[f['fact'] for f in domain['mandatory_facts'] if f['when'] is None] if domain else [],
                     domain_words=trade_words(domain))
    palette, colours = VP.palette_for(palette_category)
    if palette not in DIRECTIONS['palettes']:
        return Direction(f'palette_not_in_library: {palette}', category, domain_kw)
    entry = DIRECTIONS['palettes'][palette] if category else unnamed_entry(DIRECTIONS['palettes'][palette])
    # Warehouse 126/129: the page's script follows the customer's language, and its fonts are a pair from the library
    # -- the category's art direction allows two pairs, the business (its name, or the name the customer quoted)
    # picks one -- locked into the design contract in place of the Design line's one font (Heebo by default).
    from .. import typography as T
    script = T.script_for_language(lang)
    sheet = Fx.fact_sheet(prompt)
    business = sheet.name or next(iter(sheet.name_candidates), None)
    # the pair's key is the palette's category: fonts are design, like the colours (the same pair as before this split)
    pair = (T.pair_for(script, category=palette_category, tone=entry['direction'], business=business)
            if business else None)
    from ..g_apple.contract import ContractError
    from .render import render_contract
    part = dict(category=category, domain_kw=domain_kw, palette=palette, entry=entry, colours=colours, script=script,
                sheet=sheet, business=business, pair=pair)
    try:
        contract, source = render_contract(prompt, colours, variants=VP.variants_for(palette),
                                           fonts=T.contract_fonts(pair) if pair else None)
    except ContractError as exc:
        return Direction(f'no_design_contract: {exc}'[:200], **part)
    part.update(contract=contract, contract_source=source)
    problems = list(sheet.problems)
    if phone_optional and 'phone_not_one' in problems and not Fx.F.build_canon(prompt).values('phone'):
        problems.remove('phone_not_one')
    if problems:
        return Direction(problems[0], **part)
    if not sheet.name and not sheet.name_candidates:
        return Direction('name_not_declared', **part)      # the model never chooses the business name
    if pair is None:                                       # unreachable: a business key exists past the line above
        raise RuntimeError('the content route reached its end without a font pair')
    order, titles, why = map_outline(sheet.outline)
    if why:
        return Direction(why, **part)
    from .schema import offered_sections
    try:
        offered_sections(sheet, entry, order, titles)
    except ValueError as exc:
        return Direction(f'outline_without_basis: {exc}'[:200], **part)
    return Direction(None, order=order, titles=titles, **part)


def decide(prompt: str, request=None, *, plan_governed: bool = False, year: str | None = None) -> Route:
    """The route of one build, with its reason. Every precondition that fails names itself. On the owner's account a brief that was
    read (reading.py) is built by the approved reading, not by the word lists below."""
    found = _read_plan(prompt, request)
    if found is not None:
        return _decide_read(found, prompt, request, plan_governed=plan_governed, year=year)
    return _decide_by_rules(prompt, request, plan_governed=plan_governed, year=year)


def _read_plan(prompt: str, request):
    """reading.Plan of the approved block, on the owner's account only: any other account's prompt is never looked at for it."""
    from .. import pricing
    if not pricing.owner_account(_account(request)):
        return None
    from . import reading
    return reading.plan_of_prompt(prompt)


def _decide_read(found, prompt: str, request, *, plan_governed: bool, year: str | None) -> Route:
    """The mechanism of a request the approved reading describes (docs/design/site-engine.md section 3). Never a silent move:
    a reading with no engine to build it is refused before any paid call, and a free page is never built by the library."""
    from . import reading
    from . import free_pages
    account = _account(request)
    free_pages.require_same_pages(found, prompt)         # before anything is bought: the card's page list, or a refusal
    missing = [f'{flag}=owner' for flag, value in ((FULL_PAGE_FLAG, full_page_mode()), (CREW_FLAG, crew_mode()),
                                                   (CREW_CODE_FLAG, crew_code_mode()),
                                                   (CREW_CODE_REVIEW_FLAG, crew_code_review_mode())) if value != 'owner']
    if found.mechanism == reading.FREE_PAGE:       # the pictures and the logo he approved are Google's: without the flag the page would have none
        from .. import site_art
        if site_art.site_art_mode() != 'owner':
            missing.append('OMNI_SITE_ART=owner')
    if missing:             # the account is the owner's (decide() read the line only for him)
        raise reading.SiteEngineNotConfigured('מנוע האתרים לא מוגדר במלואו: חסר ' + ', '.join(missing))
    if found.mechanism == reading.CODE:
        route = Route(LEGACY, ('reading: ' + (', '.join(found.features) or 'not_hebrew'))[:200])
    elif found.mechanism == reading.LIBRARY:
        route = _decide_by_rules(prompt, request, plan_governed=plan_governed, year=year, engine=False)
        from ..section_library import site_plan as SP
        if route.route == ROUTE and route.site_kind in (None, SP.LANDING):
            # the customer approved several pages: the request's words decide nothing here, and one page is never what is built
            kind, why = (SP.kind_for(route.palette, None, outline=route.order is not None)
                         if site_pages_mode() == 'on' else (SP.LANDING, 'OMNI_SITE_PAGES is off'))
            if kind == SP.LANDING:
                route = Route(LEGACY, f'reading_pages: {why}'[:200])
            else:
                route.site_kind, route.site_why = kind, 'the approved reading asks for several pages'
    else:
        route = _free_page(prompt, request, year=year)
    route.reading = found.to_dict()
    return route


def _free_page(prompt: str, request, *, year: str | None) -> Route:
    """The developer writes the page (full_page.py). The library's own preconditions (direction(), windows, picture places) do not
    apply to a page the library does not render; the design contract is the one the crew starts from (crew_stage.table_contract)."""
    from ..worker_tasks import _review_is_nightly
    from . import reading
    if _review_is_nightly(request):
        raise reading.SiteEngineNotConfigured('מנוע האתרים לא מוגדר במלואו: הצעת המחיר של הבנייה חסרה, לא קריאה, או של בדיקה לילית')
    from .. import typography as T
    from ..section_library import DIRECTIONS
    from ..window_catalog import approved_in_prompt
    from . import facts as Fx
    from .crew_stage import table_contract
    from .full_page import REASON
    contract, source, palette, _ = table_contract(prompt)
    entry = DIRECTIONS['palettes'].get(palette) or {}
    d = direction(prompt, lang='he')
    sheet = Fx.fact_sheet(prompt)
    order, titles, why = map_outline(sheet.outline)
    if why:                                       # the customer's own headings, as written: the writer is not bound to our sections
        order = [f'section{i}' for i in range(len(sheet.outline))]
        titles = {key: title.strip() for key, (title, _) in zip(order, sheet.outline)}
    return Route(LEGACY, REASON, prompt=prompt, palette=palette, palette_entry=entry or None, direction=entry.get('direction'),
                 voice=entry.get('voice'), contract=contract, contract_fp=contract['fingerprint'], contract_source=source,
                 canon_hash=sheet.canon_hash, order=order, outline_titles=titles, title=sheet.name or 'אתר תדמית',
                 year=year or str(datetime.date.today().year), windows=tuple(approved_in_prompt(prompt)),
                 script=T.script_for_language('he'), **d.domain_kw)


def _decide_by_rules(prompt: str, request=None, *, plan_governed: bool = False, year: str | None = None, engine: bool = True) -> Route:
    """decide() for a request that was not read (every other account, and the flag off): exactly the rules as before. `engine`
    False: a site the approved reading gave several pages is never handed to the one-page developer."""
    m = mode()
    pages_on = site_pages_mode() == 'on'           # a bad value raises here, whatever the route
    if m == 'off':
        return Route(LEGACY, 'flag_off')
    if m == 'accounts' and _account(request) not in accounts():
        return Route(LEGACY, 'account_not_listed')
    from ..product_architect import content_only_approved
    if not content_only_approved(prompt):
        return Route(LEGACY, 'not_content_only')
    from ..page_locale import rtl_language
    lang = rtl_language(prompt)
    if lang != 'he':
        return Route(LEGACY, 'not_hebrew')
    if plan_governed:
        return Route(LEGACY, 'plan_governed')
    from ..uploaded_assets import _IMAGE_BINDING
    # an uploaded logo or a generated icon is a slot of the library's header (2026-11-30, section_library.header), not a
    # reason to leave the route
    from ..section_library import RENDERED_WINDOWS
    from ..window_catalog import approved_in_prompt
    approved = approved_in_prompt(prompt)
    windows = [w for w in approved if w not in RENDERED_WINDOWS]       # approved, and not rendered by the library
    if windows:
        # A window the library does not render still goes to the old path -- by name: the owner's build bld_ab78f528
        # (2026-11-22) went legacy as 'approved_windows' and nobody could tell which window did it (cookie_banner and
        # question_widget are offered to every site). The library renders the cookie banner (DECISIONS.md 14 (b)).
        return Route(LEGACY, 'approved_windows: ' + ', '.join(windows))
    from . import facts as Fx
    request_text = Fx.request_text(prompt)
    places = [m_[5] for m_ in _IMAGE_BINDING.finditer(prompt or '')]
    bad = [p for p in places if p not in ('hero', 'story')] + [p for p in set(places) if places.count(p) > 1]
    if bad:
        return Route(LEGACY, f'image_place_{bad[0]}')
    # a stated number of pictures: the legacy path, for every account, until the gallery of this route (review of #910)
    from ..a4 import pictures
    if pictures(prompt)['asked'] > 1:
        return Route(LEGACY, 'several_pictures')
    # 2026-12-22 (the owner: "אני לא רוצה את המסלול הישן"): on the owner's account with OMNI_SITE_ART=owner, Google draws a picture for
    # each service and each dish on THIS route (site_art.ItemArt), so "a picture per item" is no reason to leave it. Any other account:
    # exactly the old exits, the account is checked first.
    from .. import site_art
    art = site_art.site_art_enabled(_account(request))
    # route-honesty (bld_3938e570): a picture per item, a page per item or separate pages, or the owner adding content
    # later is more than this route's one page holds -- the legacy path writes the site's code (its own routes and
    # pages), so the build goes there, by name, with the customer's words that asked for it (one_page.beyond)
    from .one_page import beyond, page_per_item
    from .one_page import picture_per_item_in_a_gallery
    asked = beyond(Fx.customer_text(prompt))
    if art and not picture_per_item_in_a_gallery(Fx.customer_text(prompt)):
        asked = [(kind, words) for kind, words in asked if kind != 'picture_per_item']      # drawn by site_art on this route
    if pages_on and page_per_item(Fx.customer_text(prompt)) is None:
        # separate pages as such ("עמודים נפרדים", "כמה עמודים") are what a multi-page site is: the route builds them. A
        # page of its own for EACH item is still more than the site's pages hold, and goes on by name as before
        asked = [(kind, words) for kind, words in asked if kind != 'separate_pages']
    if asked:
        return Route(LEGACY, ('beyond_one_page: ' + '; '.join(f'{kind} "{words}"' for kind, words in asked))[:200])
    d = direction(prompt, lang=lang)
    if d.reason:
        return Route(LEGACY, d.reason)
    script = d.script
    site_kind = site_why = None
    if pages_on:
        from ..section_library import site_plan as SP
        site_kind, site_why = SP.kind_for_request(d.palette, Fx.customer_text(prompt), outline=d.order is not None)
    route = Route(ROUTE, 'all preconditions hold', prompt=prompt, palette=d.palette, palette_entry=d.entry,
                 direction=d.entry['direction'], voice=d.entry['voice'], contract=d.contract,
                 contract_fp=d.contract['fingerprint'], contract_source=d.contract_source,
                 canon_hash=d.sheet.canon_hash, order=d.order, outline_titles=d.titles,
                 title=d.sheet.name or 'אתר תדמית', year=year or str(datetime.date.today().year),
                 windows=tuple(approved), script=script,
                 font_pair=d.pair['id'], placement=_placement(d.entry, prompt), site_kind=site_kind,
                 site_why=site_why, **d.domain_kw)
    if engine and full_page_takes(_account(request), d.palette, prompt, outline=d.order is not None):
        from ..worker_tasks import _review_is_nightly     # the nightly self-test (or an unreadable quote) stays on the library
        if not _review_is_nightly(request):
            from . import reading
            from .. import site_art
            # with the engine's pictures on, a request that was never read had no estimate and no picture plan: nothing is bought
            if site_art.site_art_mode() == 'owner' and reading.plan_of_prompt(prompt) is None:
                raise reading.SiteRequestNotRead('the approved request carries no site reading; OMNI_SITE_FULL_PAGE is not the '
                                                 'same on the API host and on the builder')
            from .full_page import REASON
            route.route, route.reason = LEGACY, REASON
    return route


def _placement(entry: dict, prompt: str) -> str:
    """The page's image placement: the customer's own words (the request and the brief lines that quote the customer),
    else the palette's default (directions.json)."""
    from ..section_library import placement_for
    from . import facts as Fx
    return placement_for(entry, Fx.customer_text(prompt))


def install(engine, *, prompt: str, gateway, request=None, plan_governed: bool = False, year: str | None = None) -> Route:
    """Decide the route and, on the library route, replace the engine's architect, generator and repairer and add the
    route's two executors. Installed right after components_factory(), before any install that wraps the architect.
    The decision is logged (SITE_ROUTE) and kept on the engine for the evidence on every build."""
    core = getattr(engine, 'core', engine)
    if 'game_state' in vars(core):       # a game (canvas_game_v1) has no site content to write; set on the instance by game_engine, never by a double's auto attribute
        if crew_game_on(_account(request)):        # a bad OMNI_SITE_CREW_GAME or OMNI_SITE_CREW value raises here
            # the game builder: the art director's brief is its first stage (crew_game.py), wrapped around the game's
            # architect before any install below wraps it; the route is kept so the evidence carries the crew
            core.site_route = route = Route(LEGACY, 'game')
            from . import crew_game
            crew_game.install(engine, prompt=prompt, gateway=gateway)
            return route
        return Route(LEGACY, 'game')
    crew = crew_on(_account(request))          # a bad OMNI_SITE_CREW value raises here, before anything is installed
    crew_code = crew_code_on(_account(request))      # ... and a bad OMNI_SITE_CREW_CODE value
    crew_review = crew_code_review_mode() == 'owner'     # ... and a bad OMNI_SITE_CREW_CODE_REVIEW value
    language = (crew or crew_code) and design_language_mode() == 'owner'     # ... and a bad OMNI_SITE_DESIGN_LANGUAGE value, for the crew's builds only
    owner_ceiling = page_writer_owner_ceiling(_account(request))     # ... and a bad OMNI_SITE_PAGE_WRITER_CEILING value
    full_page_mode()                                                  # ... and a bad OMNI_SITE_FULL_PAGE value
    design_safe_repair_mode()                                         # ... and a bad OMNI_SITE_DESIGN_SAFE_REPAIR value
    from ..site_motion import site_motion_enabled
    motion_pack = site_motion_enabled(_account(request))      # OMNI_SITE_MOTION=owner and the owner's account; a bad value raises here, for him only
    route = decide(prompt, request, plan_governed=plan_governed, year=year)
    route.motion_pack = motion_pack
    from .. import site_art as _site_art
    route.menu_accordion = _site_art.site_art_enabled(_account(request))      # a bad OMNI_SITE_ART value raises here, for the owner only
    if route.route != ROUTE:
        core.site_route = route
        _LOG.info('SITE_ROUTE route=%s reason=%s palette=%s contract=%s', route.route, route.reason, route.palette,
                  route.contract_fp)
        from . import full_page
        if route.reason == full_page.REASON:        # before the crew wraps the architect, which wraps this one
            full_page.install(engine, prompt=prompt, route=route)
            core.design_safe_repair = design_safe_repair_on(_account(request))
        if crew_code:
            # the code builder: the crew is its first stage (crew_stage.py), wrapped around the architect before any
            # install below wraps it
            from . import crew_stage
            crew_stage.install(engine, prompt=prompt, gateway=gateway)
            if crew_review and core.site_crew_code.get('status') == 'installed':
                # ... and its reviewer looks at the built product after every gate passed (crew_review.py; run by the worker)
                from . import crew_review as review_stage
                review_stage.install(engine, gateway=gateway)
        return route
    # Everything that can raise is resolved before the engine is touched (a bad OMNI_GATE_SITE_PARITY value raises
    # here, and the engine stays exactly as it was: never a half-installed route); then all parts are set together.
    from ..attempt_ledger import TaskTaggedGateway
    from ..behavior_acceptance import find_in_chain
    from ..preview_smoke import PreviewReadyExecutor
    from ..quality_gate import QualityAwareExecutor
    from ..skill_units import gate as G
    from ..verification_group import VerificationGroup
    from . import agents as A
    parity_mode = G.mode('SITE_PARITY')
    writer = A.ContentAgent(TaskTaggedGateway(gateway, 'codegen'))
    rewriter = A.ContentRepairAgent(TaskTaggedGateway(gateway, 'repair'))
    architect = A.ContentSpecArchitect(core, route)
    if crew:
        from .art_director import ArtDirector
        from . import page_developer as PD
        from .page_reviewer import PageReviewer
        generator = A.ContentSiteGenerator(core, writer, rewriter,
                                           art_director=ArtDirector(TaskTaggedGateway(gateway, 'architecture'),
                                                                    language=language),
                                           developer=PD.PageDeveloper(
                                               TaskTaggedGateway(gateway, 'codegen'),
                                               max_cost_usd=PD.OWNER_MAX_COST_USD if owner_ceiling else PD.MAX_COST_USD),
                                           reviewer=PageReviewer(TaskTaggedGateway(gateway, 'review')))
    else:
        generator = A.ContentSiteGenerator(core, writer, rewriter)
    architect.generator = generator
    repairer = A.ContentSiteRepairer(core, rewriter)
    quality = find_in_chain(core.executor, QualityAwareExecutor)
    group = find_in_chain(quality._inner if quality is not None else core.executor, VerificationGroup)
    preview = find_in_chain(core.executor, PreviewReadyExecutor)
    recorder = A.ThresholdRecorder(group._threshold) if group is not None else None
    from .. import site_art
    route.no_line_art = site_art.site_art_enabled(_account(request))      # the owner's account only; any other account: the account is checked first
    core.site_route = route
    _LOG.info('SITE_ROUTE route=%s reason=%s palette=%s contract=%s', route.route, route.reason, route.palette,
              route.contract_fp)
    core.site_report, core.site_feedback, core.site_sheet = {}, [], None
    core.site_legal_written = {}                 # path -> sha256 of the legal page this route wrote (read by the review)
    core.site_rendered = None                    # the last render of a multi-page site (its plan), for the structure gate
    from ..product_review import ProductReviewExecutor
    review = find_in_chain(core.executor, ProductReviewExecutor)
    if review is not None:
        review.engine_written = lambda: dict(core.site_legal_written)
    core.architect, core.generator, core.repairer = architect, generator, repairer
    if preview is not None:
        # the owner, 2026-11-26: a page may now run past the 45,000 characters the preview smoke returns (raised item
        # maxima); the review stage reads it up to its last complete section, never a fact cut in half (served_cut)
        preview.trim_cut = A.R.PAGE
    if group is not None:
        group._threshold = recorder
    if quality is not None:
        # inside the quality gate, around the group: a round turned into a pass still meets the quality assessment
        quality._inner = A.AdvisoryFilterExecutor(quality._inner, core, recorder)
        core.executor = A.SiteParityExecutor(core.executor, core, parity_mode)
    else:
        core.executor = A.SiteParityExecutor(A.AdvisoryFilterExecutor(core.executor, core, recorder), core,
                                             parity_mode)
    return route


def resume_crew(engine, spec, *, prompt: str | None = None) -> bool:
    """A build resumed from its checkpoint (worker_tasks): the brief the stored spec carries is restored and the gate
    re-locked, with no call (crew_stage.resume), also when the crew is not installed on this run; `prompt` is the approved
    request. False, touching nothing, when the spec carries no brief and the crew is not installed. A game is the game
    crew's (crew_game.resume, its own requirement id): each builder's crew reads only its own brief, never another's."""
    if 'game_state' in vars(getattr(engine, 'core', engine)):
        from .crew_game import resume as resume_game
        return resume_game(engine, spec, prompt=prompt)
    from .crew_stage import resume
    restored = resume(engine, spec, prompt=prompt)
    from . import full_page
    core = getattr(engine, 'core', engine)
    stored = any(r.id == full_page.REQUIREMENT for r in getattr(spec, 'requirements', None) or ())
    if stored or 'full_page' in vars(core):
        from .render import SiteRenderDefect
        if not stored:
            raise SiteRenderDefect('this run installs a full page build, but the stored spec is of another route '
                                   '(OMNI_SITE_FULL_PAGE changed during the build): it cannot be resumed here')
        if 'full_page' not in vars(core):
            raise SiteRenderDefect('the stored spec is a full page build, but this run does not install one '
                                   '(OMNI_SITE_FULL_PAGE or the crew flags changed): its platform files cannot be kept')
        full_page.pin(core, spec)
    return restored


def review_crew(engine, result, *, resumed_stage: str | None = None):
    """The worker's call after engine.build (worker_tasks): the crew's reviewer on the code builder looks at the passed
    product and may return it to the developer (crew_review.run). The same result object back when the reviewer is not
    installed on this build; otherwise the result, replaced only by a revision that passed every gate again."""
    from .crew_review import run
    return run(engine, result, resumed_stage=resumed_stage)


def on_route(engine) -> bool:
    route = getattr(getattr(engine, 'core', engine), 'site_route', None)
    return isinstance(route, Route) and route.route == ROUTE


def _content_usage(core) -> dict | None:
    from .agents import usage_summary
    generator = getattr(core, 'generator', None)
    writer, rewriter = getattr(generator, 'agent', None), getattr(generator, 'repair_agent', None)
    director = getattr(generator, 'art_director', None)          # the website crew (OMNI_SITE_CREW=owner); None otherwise
    developer = getattr(generator, 'developer', None)
    reviewer = getattr(generator, 'reviewer', None)              # the website crew's page reviewer (page_reviewer.py)
    if writer is None and rewriter is None:
        return None
    return usage_summary(list(getattr(director, 'usage', None) or []) + list(getattr(developer, 'usage', None) or [])
                         + list(getattr(reviewer, 'usage', None) or [])
                         + list(getattr(writer, 'usage', None) or []) + list(getattr(rewriter, 'usage', None) or []))


def report(engine) -> dict | None:
    """For the build evidence ('site_route'): the decision and, on the route, what it did."""
    core = getattr(engine, 'core', engine)
    route = getattr(core, 'site_route', None)
    if not isinstance(route, Route):
        return None
    out = route.to_dict()
    if route.route != ROUTE:
        from .crew_stage import report as crew_code_report
        crew = crew_code_report(core)          # None unless the crew was installed on this code-builder build
        if crew is not None:
            from .crew_review import report as crew_review_report
            review = crew_review_report(core)  # None unless the crew's reviewer was installed (OMNI_SITE_CREW_CODE_REVIEW)
            if review is not None:
                crew['review'] = review
            out['crew'] = crew
        from .crew_game import report as crew_game_report
        crew = crew_game_report(core)          # None unless the crew was installed on this game build
        if crew is not None:
            out['crew'] = crew
        state = vars(core).get('full_page') if hasattr(core, '__dict__') else None
        if state is not None:
            out['full_page'] = state.record
    if route.route == ROUTE:
        from .render import RENDERER_VERSION
        # 2026-11-30: a logo or icon word no longer sends the build to legacy, so the customer's own word is recorded
        # here (a "mascot" or a "favicon" the page does not draw is then visible, never silent)
        from ..media_pipeline import _ICON_TERMS
        from . import facts as Fx
        said = ' '.join(Fx.request_text(route.prompt).split()).lower()
        placed = ((getattr(getattr(core, 'site_sheet', None), 'images', None) or {}).get('icon') or {}).get('src')
        out['brand_request'] = {'words': [t for t in _ICON_TERMS if t in said], 'header_image': placed}
        repairer = getattr(core, 'repairer', None)
        out.update(renderer=RENDERER_VERSION, headings=f'the display face of font pair {route.font_pair} (warehouse 126)',
                   **{k: v for k, v in (getattr(core, 'site_report', None) or {}).items()},
                   library_feedback=list(getattr(core, 'site_feedback', None) or [])[:40],
                   repair_trace=list(getattr(repairer, 'trace', None) or [])[-20:],
                   # the owner, 2026-11-26 16:10 ("רק מדידה"): every content call's real tokens and cost, and totals
                   content_usage=_content_usage(core),
                   # warehouse 122: which required fields the page shows in the customer's words, which it leaves off
                   # ("not given"), and which declared category defaults it shows, marked as defaults
                   page_fields=getattr(getattr(getattr(core, 'site_sheet', None), 'page', None), 'to_dict', lambda: None)())
        if getattr(getattr(core, 'generator', None), 'art_director', None) is not None and 'crew' not in out \
                and getattr(core, 'resumed_from', None):
            # a build resumed from a checkpoint skips the spec and the loop's render: the brief written before the stop is not
            # restored (the gate then holds the table's contract and the repairer refuses the page, check_binds), so the
            # palette named here is the table's, not the page's -- said, not left out
            out['crew'] = {'schema': 'not restored', 'brief': None, 'resumed_from': core.resumed_from,
                           'note': 'the design brief written before the stop is not in this record: the palette and contract '
                                   'named here are the table\'s, not the ones the page was rendered with'}
    if route.reading is not None:           # the website engine: what each agent and skill did, from this build's own records
        try:
            from .estimate import effects_of
            out['effects'] = effects_of(core, out)
        except Exception as exc:            # evidence never fails a build; the failure is recorded, not hidden
            _LOG.warning('SITE_EFFECTS_NOT_DERIVED %s: %s', type(exc).__name__, exc)
            out['effects'] = {'error': f'{type(exc).__name__}: {exc}'[:300]}
    return out
