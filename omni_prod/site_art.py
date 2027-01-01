"""Google draws the site's own visuals on the OWNER's account (owner orders 2026-12-20: "גוגל יצייר את הכול" and, for now, everything runs on
his account only). Behind OMNI_SITE_ART=owner and pricing.owner_account, as game_studio_art.art_enabled is; every other account builds exactly as
on main (nothing here runs for it, tests/test_site_art.py::TestOtherAccountsAreMain).

What is asked, at most MAX_SITE_IMAGES pictures per build, each through the platform's one image seam (providers.image_provider.build_image_provider:
Google today, with its durable submission journal, the idempotency key `<build>:site-art:<role>` so a repair or a resumed build pays nothing again,
the spend kill switch model_policy.external_spend_enabled, and the unknown-price rule):

  hero    a site whose page has no main picture (no generated hero, no photo of the customer's, no Unsplash pick, the customer did not say "no
          pictures"). Bound like any generated image (generated_images.add_generated: marker, file under assets/, prompt block), so the section
          library shows it in place of its line-art panel (section_library.ARTS) and the code model is given it instead of drawing an SVG hero.
  symbol  a site with no logo kit and no uploaded logo: a simple brand mark, from which brand_logo.kit.from_upload makes the favicons, the
          apple-touch icon and the app icons (the kit's own code, no second icon maker).
  story   a site whose "our story" section has no picture of the customer's (no upload placed there, no Unsplash pick, the customer did not say
          "no pictures"): an original photograph of the business, bound like the hero but placed by the asset plan in the story section
          (a4.STORY_PURPOSE), so the section library shows it beside the about text and the code model is told where it goes.
  share   the 1200x630 link-preview picture: a generated scene of the business, with the REAL logo (the kit's lockup, or the symbol above)
          composited on top in code, so no letter is drawn by the model.

Kept in code, never asked: the wordmark text, badges, channel glyphs and trademarks, UI icons, the 148AI badge and the team initials. The app
icon tile (brand_logo.kit._pick_tile) stays a solid colour: it is chosen for the symbol's contrast, and a picture behind a 32 px symbol has
no single colour to measure that contrast against.

A build never fails because of art: a provider that is not configured, a closed kill switch, a refused quote, a failed call or a picture that
does not pass game_kit.art.check_image leaves today's code-drawn result, and the report (`core.site_art`, the build evidence `site_art`) names
each fallback and its reason.
"""
from __future__ import annotations

import hashlib
import io
import logging
import os
import re
import threading
import time
from dataclasses import dataclass, field
from decimal import Decimal

from .a4 import STORY_PURPOSE
from .capability_executor import CapabilityProviderFailure
from .image_prompt import IMAGE_CAPABILITY, NEGATIVE, english_for

_LOG = logging.getLogger(__name__)
SITE_ART_MODES = ('off', 'owner')
ROLES = ('hero', 'symbol', 'share', 'story')
# The second pass (PR3b), after the content document is written: one picture per process step and per service/feature card, from the item's own title.
# The owner, 2026-12-22 ("עד 40 תמונות במכה"): up to MAX_SITE_IMAGES pictures a build. The four first-pass roles come first, then the services and the dishes of the
# price list (one pool, FEATURE_ROLES: a dish named like a service shares its picture), then the process steps.
MAX_SITE_IMAGES = 40
STEP_ROLES = tuple(f'step{n}' for n in range(1, 4))
FEATURE_ROLES = tuple(f'feature{n}' for n in range(1, MAX_SITE_IMAGES - len(ROLES) + 1))
ITEM_ROLES = STEP_ROLES + FEATURE_ROLES
ALL_ROLES = ROLES + ITEM_ROLES
STEP_PURPOSE, SERVICE_PURPOSE = 'step picture', 'service picture'
ITEM_SUBJECT_REQUIREMENT = 'site-art-item-subject'        # the English line of one item's title (image_prompt.english_for's store key)
PRICE_REQUIREMENT = 'site-art-price'
PRICE_FILENAME = 'price.txt'
# The cap of this module, per build: at most MAX_SITE_IMAGES pictures. A site on main asks today, per build, one default hero on a content site
# (media_pipeline.DEFAULT_HERO_PROMPT), an icon only when a logo is asked, and the gallery or the items when the customer names them (all under
# capability_planner.MAX_IMAGES_PER_BUILD = 50), plus three logo sketches in the chat (brand_logo SketchCap). The build cap of USD is ONE cap for the
# whole build: `planner_spend` (passed in by the worker, read only, owner account only) says what the planner's own pictures of this build already
# cost and that sum counts as earlier spend. The picture COUNT of 40 (MAX_SITE_IMAGES, above) stays on this module's own pictures; the planner's count is only reported.
PLANNER_SOURCE = 'capability_repository.requirements: image requirements of this build, any status but PLANNED/QUOTED/BLOCKED/SKIPPED/NOT_CONFIGURED; cost = actual, else maximum, else the picture cap'
# Spend caps on the provider's own quote, checked BEFORE each request (fail closed: an unpriced quote is refused). The owner, 2026-12-21: up to 3 USD a
# build and up to 0.35 USD a picture, his account only (this whole module is). They replace 0.50 / 0.125 (0.16 before the story role). Nothing here
# assumes N x picture cap <= build cap any more (MAX_SITE_IMAGES 40 x 0.35 = 14): the build cap is a RUNNING TOTAL, `build_cap_allows`, checked before every
# request that would be paid (what earlier attempts may have paid, at the picture cap, plus what this attempt quoted, plus this quote), so a role whose
# request would cross it is refused before any request: the hero's refusal stops the build, another role's refusal is recorded as a fallback and the
# build goes on. A quote over the picture cap is refused, never trimmed. The worker's configured price is 0.0336 a picture
# (OMNI_GOOGLE_IMAGE_MAXIMUM_USD, infra/worker-host/write-env.sh): this module asks at most MAX_SITE_IMAGES (40) pictures, the four first-pass ROLES and
# the item pictures, so 40 x 0.0336 = 1.344 USD a build at most at that price (corrected 2026-12-25: it said 4 pictures and 0.1344 USD, from before the item
# pass). The 3 USD build cap binds only at a higher price (3 / 40 = 0.075 USD a picture); the tests use 0.12.
MAX_IMAGE_USD, MAX_BUILD_USD = Decimal('0.35'), Decimal('3.00')


def build_cap_allows(earlier: Decimal, quoted: Decimal, price: Decimal) -> bool:
    """May one more paid request of this `price` be sent: the spend so far of this build (`earlier` attempts at the picture cap, `quoted` this
    attempt) plus the price stays within MAX_BUILD_USD. The only thing the build cap rests on."""
    return earlier + quoted + price <= MAX_BUILD_USD
# A wall-clock budget for the whole step (review of 52651b99: three slow calls took about 588 s). No role is started once it is spent, and none after
# the first call whose outcome is unknown; the worst case is the budget plus one call already under way.
STEP_BUDGET_SECONDS = 180.0
# The item pass (services, dishes, steps) is bounded by a budget that grows with its work (the owner, 2026-12-22, relayed: 36 pictures four at a time
# at the measured 16 to 18 s a picture take about 155 s, too close to a fixed 180 s): 30 s plus 25 s for each round of ITEM_WORKERS pictures, never under
# the old 180 s and never over ITEM_BUDGET_CAP_SECONDS. Time only: the count and dollar caps are untouched. It stays far under the 900 s progress window of the
# janitor (queueing.OWNER_BUILD_PROGRESS_WINDOW_SECONDS) and the 5400 s build ceiling (OWNER_BUILD_CEILING_SECONDS): the worst case is this budget plus one call
# under way (the provider's 60 s timeout).
ITEM_BUDGET_CAP_SECONDS = 300.0
ITEM_WORKERS = 4                   # item pictures asked at the same time (the first pass stays one after the other); every cap is one lock inside ask()
SITE_ART_MIN_SIMILARITY = 0.95     # at the 300,000 bound the 780 floor holds and quality gives way, to here (2026-12-24)
MAX_IMAGE_BYTES = 300_000          # game_kit.schema.ART_MAX_BYTES: the bound check_image holds every picture to
OG_SIZE = (1200, 630)
ICON_SIZES = (16, 32, 48)
ART_DIR = 'assets/site-art'
OG_PATH = f'{ART_DIR}/og-image.jpg'
KIT_OG = 'assets/brand/og-image.png'
HERO_PURPOSE = 'hero/brand visual'
HERO_REQUIREMENT = 'site-art-hero'
STORY_REQUIREMENT = 'site-art-story'
SUBJECT_REQUIREMENT = 'site-art-subject'        # the durable English line of a build (image_prompt.english_for's store key)
GENERIC_SUBJECT = 'a welcoming local business'  # the symbol's subject when no business type can be named safely; never the customer's sentence
MAX_TYPE_WORDS = 6
TYPE_SYSTEM = ('Name the TYPE of business or product in the request below, in at most 6 plain English words (for example "yoga studio", '
               '"dental clinic", "invoicing software", "flower shop", "consulting firm"). No names, no places, no people, no quotes, no '
               'punctuation. Answer with the words only.')
# The words a business type may use: the English words of the category catalogue (vertical_palettes) and these common nouns. A word outside
# both (a name, lower-case or transliterated: 'zorblax', 'dana', 'cohen') refuses the type.
TYPE_WORDS = frozenset('''
a an and of for the
agency academy accountant accounting advisor advisory apartment apartments app architect architecture art artisan atelier attorney auto
bakery bar barber barbershop beauty bed bistro boutique boxing brewery bridal builder building business butcher cafe cake cakes camp care
carpenter carpentry catering center centre chiropractor church cinema cleaning clinic clothing club coaching coffee college company
construction consultancy consulting contractor cosmetics counseling course courses craft crossfit dance day delivery deli dental dentist
design designer digital dog doctor driving education electrician engineering event events fashion finance financial firm fitness florist
flower flowers food furniture gallery garage garden gardening gift gifts grocery gym hair hairdresser hardware health home hostel hotel
house ice icecream insurance interior invoicing it jewelry jewellery kindergarten kitchen lab laboratory landscaping language law lawyer
learning legal library local management marketing massage medical moving museum music nail nails nursery nutrition nutritionist office
online optician optics painter painting pastry pet pets pharmacy photo photographer photography physio physiotherapy pilates pizza
pizzeria platform plumber plumbing practice print printing private property psychologist pub real recording repair restaurant retail
salon school security service services shoe shoes shop small software spa sport sports store studio supply surf tailor tattoo taxi tea
tech technology therapist therapy tour tours toy toys training translation travel tutoring university vegan veterinary vet video
village wedding wellness wine winery workshop yoga
bicycle bike book books bookshop bookstore car cars children cosmetic crm cycling dealer dealership erp escape grooming kids room rooms
saas sushi teacher venue wash web website
fish seafood kosher halal grill bbq steak steakhouse burger burgers italian asian mediterranean israeli indian thai chinese japanese mexican
vegetarian dairy diner eatery hummus falafel shawarma ice-cream icecream dessert desserts juice smoothie
'''.split())


def type_vocabulary() -> frozenset:
    """TYPE_WORDS and every one-word English entry of the category catalogue."""
    from . import vertical_palettes as VP
    words = set(TYPE_WORDS)
    for entry in VP.load()['categories'].values():
        for w in entry.get('words', ()):
            words.update(x for x in str(w).lower().split() if x.isascii() and x.isalpha())
    return frozenset(words)


_TYPE_RX = re.compile(r'[a-z]+(?: [a-z]+){0,%d}' % (MAX_TYPE_WORDS - 1))
FALLBACK = {
    'hero': "today's hero: the section library's line-art panel, or the code model's own hero",
    'symbol': 'no favicon, apple-touch icon or app icon (as on main)',
    'story': 'no picture in the story section (as on main)',
    'share': "the logo kit's share image (the logo on a flat colour), or no share image without a kit (as on main)",
    **{r: 'the process step stays without a picture (nothing is drawn in its place)' for r in STEP_ROLES},
    **{r: 'the service card or the dish stays without a picture (nothing is drawn in its place)' for r in FEATURE_ROLES},
}
ITEM_FALLBACK = 'the item stays without a picture (nothing is drawn in its place)'
_NO_PICTURES = re.compile(r'(?:בלי|ללא|אין)\s+(?:אף\s+)?(?:תמונות|תמונה|צילומים)|no (?:images|pictures|photos)|without (?:images|pictures|photos)', re.I)
_SITE_WORDS = re.compile(r'אתר|דף נחיתה|עמוד נחיתה|website|landing page|web site|homepage', re.I)
_CONTENT_SITE = 'Product kind: CONTENT-ONLY website'


ITEM_RETRIES = 1                   # the same for a step or a service picture (and only that: after it the item stays without a picture, the build goes on)
HERO_RETRIES = 1                   # one more try for the hero when the first one provably cost nothing (never a second payment for the same picture)
OWNER_RULE = ('OWNER RULE FOR THIS SITE (overrides the skill sentence that allows an inline SVG or a CSS drawing when no picture is provided): '
              'no picture, hero, illustration or decoration is drawn in code. Where 148AI provides an image, use it in an <img>. Where it provides none, '
              'leave that place without a picture (text only); never an inline SVG or CSS drawing of a scene, an object or an abstract panel. '
              'UI icons, glyphs, badges and text stay in code.')


class SiteArtError(RuntimeError):
    """One picture could not be made or used; the caller records it and keeps the code-drawn result."""


class SiteArtHeroFailed(CapabilityProviderFailure):
    """The owner's site could not get its hero from Google: the build stops loudly (failure code capability_gate_failed, worker_tasks.failure_code)
    and the customer gets the existing capability_gate_failed text (part of the site, the pictures for example, could not be prepared, so it was
    not handed over; there is no 'try again' line). generate() asks for no other picture once the hero failed, so the build pays for no picture it
    will not use; the pictures an earlier attempt paid for are stored under their keys."""


class SiteArtTooFew(SiteArtHeroFailed):
    """More than half of the planned pictures are missing: the writer is not paid for a page without its pictures. The ones made are
    kept under their keys, and trying again asks only for the missing ones."""


def item_budget(pictures: int, workers: int) -> float:
    """The wall-clock budget of the item pass for `pictures` requests asked `workers` at a time."""
    rounds = -(-max(int(pictures), 0) // max(int(workers), 1))
    return min(ITEM_BUDGET_CAP_SECONDS, max(STEP_BUDGET_SECONDS, 30.0 + 25.0 * rounds))


def site_art_mode(env=None) -> str:
    raw = ((os.environ if env is None else env).get('OMNI_SITE_ART') or 'off').strip().lower()
    if raw not in SITE_ART_MODES:
        raise ValueError(f'OMNI_SITE_ART must be one of {list(SITE_ART_MODES)}, not {raw!r}')
    return raw


def site_art_enabled(account_id, env=None) -> bool:
    """May THIS account's site get generated visuals? Only the owner's own account (pricing.owner_account, hard-coded), and only with the flag on.
    The account is checked FIRST: the flag is read only for the owner, so a typo in it can fail only the owner's build, never a customer's."""
    from .pricing import owner_account
    if not owner_account(account_id):
        return False
    return site_art_mode(env) != 'off'


def customer_words(prompt: str) -> str:
    return (prompt or '').split('--- Approved project brief')[0]


def is_site(prompt: str) -> bool:
    """A website or a landing page (the LANDING_CONVERSION skill's scope): the brief's content-site line, or the customer's own words."""
    return _CONTENT_SITE in (prompt or '') or bool(_SITE_WORDS.search(customer_words(prompt)))


def subject_of(prompt: str) -> str:
    """What the pictures show: the business as the platform's category catalogue names it, with the first dishes of a menu
    (capability_planner.business_subject), else GENERIC_SUBJECT. The customer's raw sentence is never sent (it can carry a phone, a name or an
    address); that is why the brief's "Main action:" line, which may be the customer's first sentence, is not read here."""
    from .capability_planner import business_subject
    return business_subject(prompt) or GENERIC_SUBJECT


NO_TYPE = 'no business type could be named safely (no catalogue category, and the type was missing, not plain words, or carried a name)'


def valid_type(answer, prompt: str) -> str | None:
    """The business type as it may be sent: lower-case letters and spaces only, 1 to MAX_TYPE_WORDS words, every word in the closed vocabulary
    (type_vocabulary). Anything else: None (and the caller keeps today's code art, with a named fallback)."""
    words = ' '.join(str(answer or '').strip().strip('.').lower().split())
    if not _TYPE_RX.fullmatch(words):
        return None
    if not set(words.split()) <= type_vocabulary():          # a closed vocabulary: a name in lower case or a transliteration is refused
        return None
    # A word of the customer's own name that is also a common noun of the closed vocabulary ('Bakery Cohen' -> 'bakery', 'Golden Spa' ->
    # 'spa') is allowed: the vocabulary is the only word filter (a declared compromise: a family name that is a common noun passes).
    return words


def english_line(prompt: str, *, translate, store, project_id, build_id: str, classify=None) -> tuple[str, str]:
    """(the build's English subject, where it came from: 'category' | 'type' | 'generic'). Made once and kept in the durable store
    (image_prompt.english_for, the key layout of prepare_image_prompts), so a re-queued attempt sends the very same requests and the provider's
    idempotency key finds the pictures already paid for. The subject is the catalogue's category; without one, the business TYPE `classify`
    names (validated: valid_type); without that, GENERIC_SUBJECT, which only the symbol may use."""
    from .artifact_keys import build_capability_artifact_key
    from .image_prompt import FILENAME, _cached
    key = build_capability_artifact_key(project_id=str(project_id or 'none'), build_id=build_id, requirement_id=SUBJECT_REQUIREMENT, filename=FILENAME)
    saved = _cached(store, key)
    if saved is not None:
        return english_for({}, translate=translate, store=store, key=key), ('generic' if saved == GENERIC_SUBJECT else 'stored')
    from .capability_planner import business_subject
    subject, kind = business_subject(prompt), 'category'
    if not subject:
        answer = None
        if classify is not None:
            try:
                answer = classify(customer_words(prompt)[:1200])
            except Exception:  # noqa: BLE001 -- the call failed: no type, the named fallback below
                answer = None
        subject, kind = valid_type(answer, prompt), 'type'
        if not subject:
            subject, kind = GENERIC_SUBJECT, 'generic'
    return english_for({'subject': subject}, translate=translate, store=store, key=key), kind


def gateway_classifier(gateway):
    """One bounded call through the build gateway (budget, kill switches, ledger): the business type, at most a few words."""
    def classify(text: str) -> str:
        return gateway.complete(system=TYPE_SYSTEM, user=text, temperature=0.0, max_tokens=20, task='general')
    return classify


def stored_handle(provider, key: str):
    """The handle of the picture this idempotency key already holds, whatever request made it; None when it holds none. Reading it sends nothing and
    costs nothing. The provider's own `stored` is used when it has one (#842 adds GoogleImageProvider.stored); until then the same manifest is read
    here, the same way (an overlap with #842, said in the PR body: this branch goes once #842 merges)."""
    own = getattr(provider, 'stored', None)
    if callable(own):
        return own(key)
    get = getattr(provider, '_get', None)
    if get is None or getattr(provider, 'store', None) is None:
        return None
    from .provider_contracts import ProviderTaskHandle
    task = hashlib.sha256((provider.name + '\0' + key).encode()).hexdigest()
    if not get('provider-results/google-image/' + task + '/manifest.json'):
        return None
    return ProviderTaskHandle(provider.name, task, 'stored', key)


def idempotency_key(build_id: str, role: str) -> str:
    return f'{build_id}:site-art:{role}'


def price_key(project_id, build_id: str, role: str, asker: str = '') -> str:
    """`asker`: the build that sent the request, when it continues the build that owns the pictures. Each request keeps its own price."""
    from .artifact_keys import build_capability_artifact_key
    return build_capability_artifact_key(project_id=str(project_id or 'none'), build_id=build_id, requirement_id=f'{PRICE_REQUIREMENT}-{role}' + (f'-{asker}' if asker else ''),
                                         filename=PRICE_FILENAME)


def asker_of(provider) -> str:
    """The build whose requests these are when it continues the build that owns the pictures; '' otherwise."""
    return getattr(getattr(provider, 'journal', None), 'asker', '')


def price_recorder(store, project_id, build_id: str, asker: str = ''):
    """record(role, price): keep the quote of one picture in the durable store, written before the request is sent. Write-once: a second write of
    the same price is the same record (a re-queued attempt); a different price for the same key refuses (fail closed, the sum would be wrong).
    That refusal is the behaviour of the memory store (put_bytes raises KeyError for a key that exists); the production artifact store overwrites
    the object instead and does not refuse. No store (tests, a build without one): None, and the sum falls back to the picture cap per role."""
    if store is None:
        return None

    def record(role: str, price: Decimal) -> None:
        key = price_key(project_id, build_id, role, asker)
        try:
            store.put_bytes(key, str(price).encode('ascii'))
        except KeyError:
            kept = recorded_price(store, project_id, build_id, role, asker)
            if kept != price:
                raise SiteArtError(f'{role} refused before any request: its price record says {kept}, this quote says {price}') from None
    return record


def recorded_price(store, project_id, build_id: str, role: str, asker: str = '') -> Decimal | None:
    """The price kept for this role, or None when no record exists, the store has none, or the record cannot be read (_cached turns any read error
    into None): the caller then counts the picture cap, the larger and so the safe number. A record that reads but is not a number in range raises."""
    from .image_prompt import _cached
    text = _cached(store, price_key(project_id, build_id, role, asker))
    if text is None:
        return None
    price = Decimal(text.strip())
    if not price.is_finite() or price < 0 or price > MAX_IMAGE_USD:
        raise SiteArtError(f'{role}: the kept price {text[:20]!r} is not a number between 0 and {MAX_IMAGE_USD}')
    return price


def earlier_requests(provider, build_id: str, roles) -> dict:
    """{role: (the builds that asked for it, may this build ask once more)} of every role that was paid, or may have been, read from the journal's rows:
    one entry a request, '' for one of the build that owns the pictures. A build that continues another may send a request of unknown outcome
    once more (image_provider.ContinuedJournal): that is a new request, and the ones before it stay counted."""
    journal, out = getattr(provider, 'journal', None), {}
    for role in roles:
        key = idempotency_key(build_id, role)
        if not already_spent(provider, key):
            continue
        askers = (journal.askers(key + ':0') if hasattr(journal, 'askers') else []) or ['']       # a stored picture with no row left: one request
        again = hasattr(journal, 'asker') and journal.asker not in askers and stored_handle(provider, key) is None
        out[role] = (askers, again)
    return out


def earlier_spend(provider, store, project_id, build_id: str, roles, requests: dict | None = None) -> tuple[set, Decimal]:
    """(the roles an earlier attempt paid or may have paid, the sum of the kept prices of every request for them). A request with no readable record
    counts at the picture cap (the most one picture can cost): the sum is never below what was spent."""
    requests, total = earlier_requests(provider, build_id, roles) if requests is None else requests, Decimal('0')
    for role, (askers, _) in requests.items():
        for asker in askers:
            try:
                kept = recorded_price(store, project_id, build_id, role, asker) if store is not None else None
            except Exception:  # noqa: BLE001 -- unreadable record: the safe upper bound
                kept = None
            total += kept if kept is not None else MAX_IMAGE_USD
    return set(requests), total


def hero_prompt(english: str) -> str:
    return (f'A premium, original hero image for the website of this business: {english.rstrip(".")}. A wide, calm photographic composition '
            'of the business at its best, natural light, room on one side for a headline, no people\'s faces, no copyrighted logos or characters. '
            + NEGATIVE)


def symbol_prompt(english: str) -> str:
    return (f'A simple, bold brand symbol for this business: {english.rstrip(".")}. One centred emblem, flat colours (two or three), clean '
            'geometric shapes that stay readable at 16 pixels, generous empty margin, on a plain flat white background. ' + NEGATIVE)


def story_prompt(english: str) -> str:
    return (f'An original, warm editorial photograph for the "our story" section of the website of this business: {english.rstrip(".")}. '
            'A real detail of the place or the craft at its best, natural light, a calm composition with one clear subject, no people\'s faces, '
            'no copyrighted logos or characters. ' + NEGATIVE)


def share_prompt(english: str) -> str:
    return (f'A wide, atmospheric brand scene for a link preview of this business: {english.rstrip(".")}. Soft depth of field, the centre '
            'calm and uncluttered (a logo is placed there later), no people\'s faces. ' + NEGATIVE)


def used_images(spend: dict) -> int:
    """The site pictures this BUILD holds or has asked: the roles an earlier attempt paid (or may have paid) and the fresh requests of this attempt. The
    cap of MAX_SITE_IMAGES is per build, not per attempt (review of #910: a restart of a build that had paid 34 asked 9 more, 43)."""
    return spend['calls'] + len(spend.get('earlier_roles', ())) + spend.get('earlier_more', 0)      # + the requests of earlier builds beyond one per role, and those this build may send once more


ITEM_UNKNOWN_STOP = 3     # review of #910: one picture of an unknown outcome (a timeout) stopped all the rest (3 of 23 drawn); now three in a row stop them
SPEND_LOCK = threading.RLock()       # one lock for every picture's caps and counts (item pictures are asked in parallel)


def ask(provider, *, build_id: str, role: str, purpose: str, prompt: str, ratio: str, spend: dict, note: dict, size: str | None = None) -> tuple[bytes, str]:
    """One picture through the provider seam. A picture this build's key already holds is used as it is (no quote, no spend, nothing sent);
    otherwise the count cap and the spend caps first, then submit with `<build>:site-art:<role>`, poll, collect."""
    from .capabilities import CapabilityRequirement
    from .provider_contracts import unpriced
    if role not in ALL_ROLES:
        raise ValueError(f'unknown site art role {role!r}; one of {ALL_ROLES}')
    spend.setdefault('earlier', Decimal('0'))
    key = idempotency_key(build_id, role)
    handle = stored_handle(provider, key)
    if handle is not None:
        note['source'] = 'stored'                  # paid by an earlier attempt of this build: not counted again
        return _collected(provider, handle, role)
    req = CapabilityRequirement(id=f'site-art-{role}', key=IMAGE_CAPABILITY, purpose=purpose, required=False,
                                constraints={'prompt': prompt, 'aspect_ratio': ratio, **({'image_size': size} if size else {})})
    with SPEND_LOCK:                                 # the item pictures are asked ITEM_WORKERS at a time: the count, the running total and the price record are one step
        if used_images(spend) >= MAX_SITE_IMAGES:
            raise SiteArtError(f'{role} refused before any request: {used_images(spend)} of {MAX_SITE_IMAGES} site pictures of this build are used')
        price = quoted_price(provider, req, role=role, note=note)
        if price > MAX_IMAGE_USD:
            raise SiteArtError(f'{role} refused before any request: its quote {price} USD is over the {MAX_IMAGE_USD} USD cap of one picture')
        fresh = role not in spend.get('earlier_roles', ())  # a role an earlier attempt paid (or may have paid) is already in `earlier`
        if fresh and not build_cap_allows(spend['earlier'], spend['quoted'], price):
            raise SiteArtError(f'{role} refused before any request: {spend["earlier"] + spend["quoted"]} USD of this build so far (earlier attempts '
                               f'and the planner pictures included) plus {price} is over the {MAX_BUILD_USD} USD cap of the pictures of one build')
        note['source'] = 'provider'
        if fresh and spend.get('record') is not None:
            spend['record'](role, price)             # the price this request may cost is kept BEFORE it is sent: a later attempt sums what was
                                                     # really quoted, not the picture cap per role; a record that cannot be kept sends nothing
        if fresh:
            spend['quoted'] += price                 # counted BEFORE the request (fail closed): a request that was sent, paid and then failed
            spend['calls'] += 1                      # on a later write stays counted, so the caps can never be crossed
    try:
        handle = provider.submit(req, idempotency_key=key)
    except Exception as exc:
        try:
            refund = refused_before_sending(exc)
        except Exception:  # noqa: BLE001 -- the classification itself failed: the request stays counted (fail closed)
            refund = False
        if refund and fresh:                         # only a closed list of refusals that send nothing gives the count back
            with SPEND_LOCK:
                spend['quoted'] -= price
                spend['calls'] -= 1
            note['sent'] = False
        raise
    return _collected(provider, handle, role)


def ask_retrying(provider, *, role: str, retries: int | None = None, **kw) -> tuple[bytes, str]:
    """ask(), and for the hero ONE more try (HERO_RETRIES) when the provider failed it definitely and before anything was paid: that is the one error
    ask() gives the count back for (refused_before_sending: type CapabilityProviderFailure exactly), so the retry is the same key at no second cost.
    A picture that came back and was paid for (unknown outcome, a bad picture, a failed poll) is never asked again."""
    tries = 1 + (HERO_RETRIES if role == 'hero' else ITEM_RETRIES if role in ITEM_ROLES else 0)
    if retries is not None:                  # the engine's pictures: its own count
        tries = 1 + retries
    for n in range(tries):
        try:
            return ask(provider, role=role, **kw)
        except Exception as exc:  # noqa: BLE001 -- retried once only for the closed case above, else raised to the caller
            if n + 1 < tries and exc.__class__ is CapabilityProviderFailure:
                kw['note']['retried'] = n + 1
                kw['note'].pop('sent', None)       # the first try was given back (sent False); the next one is sent and counted again: the report must not keep the old answer
                continue
            raise
    raise AssertionError('unreachable')


def quoted_price(provider, req, *, role: str, note: dict) -> Decimal:
    """The provider's quote for one picture, read before any request: an unpriced, unreadable, negative or non-finite quote refuses."""
    from .provider_contracts import unpriced
    quote = provider.quote(req)
    if unpriced(quote.pricing_version):
        note['quote'] = 'unknown'
        raise SiteArtError(f'{role} refused before any request: the provider quote carries no price (no spend without a number)')
    try:
        price = Decimal(str(quote.maximum_cost_usd))
    except ArithmeticError as exc:
        note['quote'] = 'unreadable'
        raise SiteArtError(f'{role} refused before any request: the quote {str(quote.maximum_cost_usd)[:40]!r} is not a number') from exc
    if not price.is_finite() or price < 0:
        note['quote'] = 'unreadable'
        raise SiteArtError(f'{role} refused before any request: the quote {price} is not a finite number of at least 0')
    note['quote'] = str(price)
    return price


def already_spent(provider, key: str) -> bool:
    """Did an earlier attempt of this build pay, or perhaps pay, for this key? A stored picture, or a row of the provider's own submission
    journal (the request may have been charged even when nothing came back)."""
    if stored_handle(provider, key) is not None:
        return True
    journal = getattr(provider, 'journal', None)
    return journal is not None and journal.find(key + ':0') is not None


def refused_before_sending(exc) -> bool:
    """True only for the refusals that happen before anything is sent: the spend kill switch, a rate limit, a definite provider failure, a key
    already used for another request. Every other error (an unknown outcome, a write that failed after the provider answered, an ambiguous
    earlier submission that may have been charged) keeps the request counted."""
    from .capability_executor import CapabilityOutcomeUnknown, CapabilityProviderFailure
    from .model_policy import ModelPolicyViolation
    from .providers.image_provider import AmbiguousSubmission, ProviderRateLimited
    if isinstance(exc, CapabilityOutcomeUnknown):
        return False
    if isinstance(exc, AmbiguousSubmission):       # an earlier attempt's request for this key may have been charged
        return False
    if isinstance(exc, (ModelPolicyViolation, ProviderRateLimited)) or type(exc) is CapabilityProviderFailure:
        return True
    return isinstance(exc, ValueError) and 'idempotency key reused' in str(exc)


def _collected(provider, handle, role: str) -> tuple[bytes, str]:
    state = provider.poll(handle)
    if state.status != 'SUCCEEDED':
        raise SiteArtError(f'the image provider ended {role} as {state.status}')
    result = provider.collect(handle)
    if not result.payloads or not result.payloads[0].data:
        raise SiteArtError(f'the image provider returned no picture for {role}')
    p = result.payloads[0]
    return bytes(p.data), p.mime_type


_LAST = threading.local()          # what checked() last said about a picture under its targets, per thread


def _checked_noted(note: dict, data: bytes, mime: str, *, role: str, place: str) -> tuple[bytes, str, int, int]:
    """checked(), with the picture's final size, similarity and bytes written on its row of the build's report (`below_target`
    repeats them when it is under 780 or under similarity 0.98)."""
    _LAST.below = _LAST.picture = None
    out = checked(data, mime, role=role, place=place)
    note['picture'] = _LAST.picture
    if _LAST.below:
        note['below_target'] = _LAST.below
    return out


# A picture is blank when, shrunk to 128x128, fewer than BLANK_SHARE of its pixels differ from the picture's typical colour by
# more than BLANK_LEVELS of 255 in any channel: about 40 pixels of 16,384. A thin line or a small mark on a plain ground is over
# it (a 4px stroke across a 1024px picture alone marks some 128); a flat fill, or a fill with faint grain, is under it. A picture
# with transparency is blank only if it is blank on white AND on black, so a white or a black mark is kept.
BLANK_LEVELS = 12
BLANK_SHARE = 0.0025


def _median(histogram: list) -> int:
    half, seen = sum(histogram) / 2, 0
    for level, count in enumerate(histogram):
        seen += count
        if seen >= half:
            return level
    return 255


def _blank(data: bytes) -> bool:
    from PIL import Image, ImageChops
    im = _open(data).convert('RGBA')

    def flat_on(ground: str) -> bool:
        flat = Image.alpha_composite(Image.new('RGBA', im.size, ground), im).convert('RGB').resize((128, 128), Image.BOX)
        typical = tuple(_median(flat.getchannel(c).histogram()) for c in range(3))
        far = ImageChops.difference(flat, Image.new('RGB', flat.size, typical))
        most = ImageChops.lighter(ImageChops.lighter(far.getchannel(0), far.getchannel(1)), far.getchannel(2))
        return sum(most.histogram()[BLANK_LEVELS + 1:]) < BLANK_SHARE * 128 * 128
    return flat_on('white') and flat_on('black')


def checked(data: bytes, mime: str, *, role: str, place: str) -> tuple[bytes, str, int, int]:
    """The picture as the page carries it: re-encoded without metadata within MAX_IMAGE_BYTES (web_rendition), then game_kit.art.check_image."""
    from .game_kit.art import MAX_SIDE as MAX_ART_SIDE, check_image
    from .web_rendition import MIN_SHORT_SIDE, RenditionError, rendition
    if mime not in ('image/png', 'image/jpeg', 'image/webp'):
        raise SiteArtError(f'{role}: a picture of type {mime!r} cannot be carried')
    try:
        floor = 0 if place == 'icon' else MIN_SHORT_SIDE
        r = rendition(data, mime, place=place, max_bytes=MAX_IMAGE_BYTES, label=f'site-art-{role}', min_short=floor,
                      min_similarity=SITE_ART_MIN_SIMILARITY)
        if floor and (r['over_budget'] or max(r['width'], r['height']) > MAX_ART_SIDE):
            # check_image's bounds stand: the floor comes down only as far as they force it, and it is said
            w, h = r['original_size']
            top = min(floor, MAX_ART_SIDE * min(w, h) // max(w, h))
            for lower in (top, top * 9 // 10, top * 3 // 4, top * 5 // 8, 0):
                if lower == floor:          # tried above: the same conversion would give the same answer
                    continue
                r = rendition(data, mime, place=place, max_bytes=MAX_IMAGE_BYTES, label=f'site-art-{role}', min_short=lower,
                              min_similarity=SITE_ART_MIN_SIMILARITY)
                if not r['over_budget']:
                    break
            if min(r['width'], r['height']) < min(floor, w, h):
                _LOG.warning('SITE_ART_UNDER_MIN_SHORT role=%s size=%sx%s: the %s px floor does not fit the picture bounds',
                             role, r['width'], r['height'], floor)
    except (RenditionError, ValueError, OSError) as exc:
        raise SiteArtError(f'{role} is not an image that can be used: {type(exc).__name__}') from exc
    if r.get('over_budget'):
        raise SiteArtError(f'{role} is {r["bytes"]} bytes after fitting; at most {MAX_IMAGE_BYTES}')
    why = check_image('background', r['data'], r['mime'])
    if why:
        raise SiteArtError(f'{role} failed check_image: {why}')
    if _blank(r['data']):
        raise SiteArtError(f'{role} came back blank or one colour: nothing to show')
    _LAST.picture = {'size': [r['width'], r['height']], 'similarity': r['similarity'], 'bytes': r['bytes']}
    under = floor and min(r['width'], r['height']) < min(floor, *r['original_size'])
    if floor and (under or r['similarity'] < r['threshold']):     # named in the build's report
        _LOG.warning('SITE_ART_BELOW_TARGET role=%s size=%sx%s similarity=%s bytes=%s', role, r['width'], r['height'],
                     r['similarity'], r['bytes'])
        _LAST.below = dict(_LAST.picture)
    return r['data'], r['mime'], r['width'], r['height']


def _open(data: bytes):
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    im.load()
    return im


def share_image(scene: bytes, mark=None, panel: str = '#ffffff') -> bytes:
    """The 1200x630 share picture: the scene cropped to cover, and the real mark (an RGBA image: the kit's lockup or the symbol) on a soft panel
    in the centre. JPEG: a photographic scene as a PNG would be several times the weight."""
    from PIL import Image, ImageDraw
    w, h = OG_SIZE
    im = _open(scene).convert('RGB')
    k = max(w / im.width, h / im.height)
    im = im.resize((max(w, round(im.width * k)), max(h, round(im.height * k))), Image.LANCZOS)
    left, top = (im.width - w) // 2, (im.height - h) // 2
    canvas = im.crop((left, top, left + w, top + h))
    if mark is not None:
        mark = mark.convert('RGBA')
        k = min(w * 0.5 / mark.width, h * 0.4 / mark.height)
        mark = mark.resize((max(1, int(mark.width * k)), max(1, int(mark.height * k))), Image.LANCZOS)
        pad = 36
        box = ((w - mark.width) // 2 - pad, (h - mark.height) // 2 - pad, (w + mark.width) // 2 + pad, (h + mark.height) // 2 + pad)
        rgb = tuple(int(panel[i:i + 2], 16) for i in (1, 3, 5))
        layer = Image.new('RGBA', OG_SIZE, (0, 0, 0, 0))
        ImageDraw.Draw(layer).rounded_rectangle(box, radius=28, fill=rgb + (235,))
        layer.paste(mark, ((w - mark.width) // 2, (h - mark.height) // 2), mark)
        canvas = Image.alpha_composite(canvas.convert('RGBA'), layer).convert('RGB')
    out = io.BytesIO()
    canvas.save(out, 'JPEG', quality=85, optimize=True, progressive=True)
    return out.getvalue()


HEADER_SYMBOL_SIDE = 256                 # the header shows it at 40 px (library.css .brand-logo): 256 px is sharp on a 3x phone screen
HEADER_SYMBOL_INK = (0.03, 0.85)         # the share of the symbol that is not its white ground: under it the tile is blank, over it a block
HEADER_SYMBOL_GROUND = (205, 245)        # a pixel whose darkest channel is above 245 is the white ground (transparent), below 205 the mark (opaque)
HEADER_SYMBOL_CONTRAST = 3.0             # the mark against a white page (WCAG's figure for a graphic); every library palette's page is light
HEADER_SYMBOL_HALO = 2                   # px of white around the mark: invisible on a light header, an outline that keeps it legible on a dark one
HEADER_SYMBOL_PURPOSE = 'brand logo icon'    # generated_images._kind: 'icon' (a4 places it in the header, next to the business name)


def _luminance(rgb) -> float:
    def ch(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = rgb[:3]
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def header_symbol(symbol: bytes) -> tuple[bytes | None, str | None]:
    """(png, None): the paid symbol as the header's logo beside the name (2026-12-25, the restaurant audit: it reached only the favicons). The
    name stays real text beside it; nothing is written into the picture. Its white ground becomes transparent, so the header shows the page's own
    background behind the mark (a white tile on a cream page looked pasted on: the orchestrator's review of the screenshots, 2026-12-25), and a
    thin white halo keeps the mark legible on a dark header. (None, reason): it fails a check (unreadable, too little or too much ink, a mark
    too pale for a light page), and the header shows the name alone, as before."""
    from PIL import Image, ImageChops, ImageFilter, ImageStat
    try:
        im = _open(symbol).convert('RGBA')
    except Exception as exc:  # noqa: BLE001 -- unreadable: the name alone
        return None, f'the symbol could not be read: {type(exc).__name__}'
    if im.width != im.height:                        # a square picture, the mark never stretched: the shorter side is padded with white
        square = Image.new('RGBA', (max(im.size),) * 2, (255, 255, 255, 255))
        square.paste(im, ((square.width - im.width) // 2, (square.height - im.height) // 2))
        im = square
    side = min(im.width, HEADER_SYMBOL_SIDE)
    im = im.resize((side, side), Image.LANCZOS)
    grey = im.convert('L')
    ink = sum(grey.histogram()[:235]) / (side * side)
    if not HEADER_SYMBOL_INK[0] <= ink <= HEADER_SYMBOL_INK[1]:
        return None, f'the symbol is {round(ink * 100)}% ink, outside {round(HEADER_SYMBOL_INK[0] * 100)}-{round(HEADER_SYMBOL_INK[1] * 100)}%: not a readable mark'
    r, g, b, _a = im.split()
    darkest = ImageChops.darker(ImageChops.darker(r, g), b)            # the white ground is white in every channel
    lo, hi = HEADER_SYMBOL_GROUND
    alpha = darkest.point(lambda v: 255 if v <= lo else 0 if v >= hi else round(255 * (hi - v) / (hi - lo)))
    solid = alpha.point(lambda v: 255 if v == 255 else 0)               # the opaque pixels of the mark: its own colours
    mean = _luminance(ImageStat.Stat(im.convert('RGB'), mask=solid).mean) if solid.histogram()[255] else 1.0
    contrast = 1.05 / (mean + 0.05)
    if contrast < HEADER_SYMBOL_CONTRAST:
        return None, f'the mark is {contrast:.1f}:1 against a white page, under {HEADER_SYMBOL_CONTRAST}:1: too pale for a light header'
    halo = alpha.filter(ImageFilter.MaxFilter(2 * HEADER_SYMBOL_HALO + 1))
    out_im = Image.new('RGBA', (side, side), (255, 255, 255, 0))
    out_im.putalpha(halo)                                              # white, only around the mark
    mark = im.copy()
    mark.putalpha(alpha)
    out_im = Image.alpha_composite(out_im, mark)
    out = io.BytesIO()
    out_im.save(out, 'PNG', optimize=True)
    return out.getvalue(), None


def icons_from_symbol(symbol: bytes) -> dict:
    """The favicons, apple-touch and app icons, made by the logo kit's own code (brand_logo.kit.from_upload) from the generated symbol."""
    from .brand_logo import kit
    k = kit.from_upload(data=symbol, mime='image/png', sha256=hashlib.sha256(symbol).hexdigest())
    names = {f'brand/favicon-{n}.png': f'{ART_DIR}/favicon-{n}.png' for n in ICON_SIZES}
    names.update({'brand/icon-180.png': f'{ART_DIR}/apple-touch-icon.png', 'brand/icon-192.png': f'{ART_DIR}/icon-192.png',
                  'brand/icon-512.png': f'{ART_DIR}/icon-512.png'})
    return {site: k.files[name] for name, site in names.items()}


def head_links(files: dict) -> dict:
    """{kind: tag} for the head of a page that has none of them; only for the files that exist."""
    out = {}
    if f'{ART_DIR}/favicon-32.png' in files:
        out['icon'] = ''.join(f'<link rel="icon" href="{ART_DIR}/favicon-{n}.png" type="image/png" sizes="{n}x{n}">' for n in (32, 16))
        out['apple-touch-icon'] = f'<link rel="apple-touch-icon" href="{ART_DIR}/apple-touch-icon.png" sizes="180x180">'
    if OG_PATH in files:
        out['og:image'] = f'<meta property="og:image" content="{OG_PATH}">'
    return out


_HEAD_END = re.compile(r'</head\s*>', re.I)
_TEST_FILE = re.compile(r'(?:^|/)(?:tests?/|test_[^/]*\.py$)|\.test\.[a-z]+$', re.I)
_TAG = re.compile(r'<(link|meta)\b([^>]*)>', re.I)
_ATTR = re.compile(r'([\w:-]+)\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s"\'>]+))')


def present(html: str) -> set:
    """Which of 'icon', 'apple-touch-icon', 'og:image' a page already declares: rel quoted or not, any rel holding the token `icon` ("icon",
    "shortcut icon", "alternate icon"), and og:image as property= or name=. A tag the page has is never added twice."""
    found = set()
    for m in _TAG.finditer(html or ''):
        attrs = {a.lower(): (b or c or d or '') for a, b, c, d in _ATTR.findall(m.group(2))}
        if m.group(1).lower() == 'link':
            tokens = attrs.get('rel', '').lower().split()
            if 'icon' in tokens:
                found.add('icon')
            if 'apple-touch-icon' in tokens or 'apple-touch-icon-precomposed' in tokens:
                found.add('apple-touch-icon')
        elif (attrs.get('property') or attrs.get('name') or '').lower() == 'og:image':
            found.add('og:image')
    return found


def place_files(repo: dict, files: dict, links: dict, *, kit_og: bool) -> dict:
    """The repository with the art files, each served page given the head tags it lacks, and (with a kit) the kit's og:image pointed at the scene."""
    from .repository_assets import envelope
    out = dict(repo)
    for path, text in repo.items():
        if not isinstance(text, str) or _TEST_FILE.search(path) or not path.lower().endswith(('.html', '.htm')):
            continue
        new = text
        if kit_og and OG_PATH in files:
            new = new.replace(f'content="{KIT_OG}"', f'content="{OG_PATH}"')
        has = present(new)
        add = ''.join(tag for kind, tag in links.items() if kind not in has)
        m = _HEAD_END.search(new)
        if add and m:
            new = new[:m.start()] + add + new[m.start():]
        out[path] = new
    for path, (data, mime) in files.items():
        out[path] = envelope(data, mime)
    return out


class SiteArtTransform:
    """After generation and after every repair: the art files and the head tags (the same shape as logo_picker.KitTransform)."""

    def __init__(self, inner, files: dict, *, kit_og: bool):
        self._inner, self.files, self.kit_og = inner, dict(files), kit_og
        self.links = head_links(self.files)

    def __call__(self, repo):
        repo = self._inner(repo) if self._inner is not None else repo
        return place_files(repo, self.files, self.links, kit_og=self.kit_og)

    def redact(self, repo):
        out = {p: t for p, t in repo.items() if p not in self.files}
        inner = getattr(self._inner, 'redact', None)
        return inner(out) if inner else out

    def redact_text(self, text):
        inner = getattr(self._inner, 'redact_text', None)
        return inner(text) if inner else text

    def __getattr__(self, name):
        if self._inner is None:
            raise AttributeError(name)
        return getattr(self._inner, name)


@dataclass
class Needs:
    """What this site lacks today, decided before anything is asked."""
    hero: bool
    symbol: bool
    share: bool
    items: bool = False                # the second pass (steps and services) may ask: False when the customer asked for no pictures
    story: bool = False                # the "our story" picture (a4.STORY_PURPOSE); False unless needs_for finds the slot empty
    lockup: object = None              # the kit's light lockup as RGBA (PIL), when the site carries a kit
    icon: bytes | None = None          # the logo icon the capability plan already made: the symbol, so no second mark is asked
    panel: str = '#ffffff'             # the panel colour behind the mark: the kit's light background
    skipped: list = field(default_factory=list)
    no_new: str | None = None          # why no NEW picture may be asked for (install); the pictures already made are still read


def _story_taken(core, prompt: str) -> bool:
    """Does the "our story" section already have a picture: an upload the customer placed there, or an Unsplash photo they chose for it."""
    from . import photo_picker as PP
    if any(getattr(i, 'place', None) == 'story' for i in getattr(core, 'uploaded_images', None) or ()):
        return True
    return 'story' in PP.picks_from_prompt(prompt)


def engine_no_pictures(prompt: str) -> bool:
    """Did the customer refuse pictures altogether? ONE owner of that decision on an engine build: the approved reading
    (site_content.reading.wants_no_pictures; the customer approved it on the screen, and "no stock photos" is not it). A request
    that was not read keeps the rule of every other site."""
    from .site_content.reading import wants_no_pictures
    found = wants_no_pictures(prompt)
    return bool(_NO_PICTURES.search(customer_words(prompt))) if found is None else found


def needs_for(core, *, prompt: str, no_pictures: bool | None = None) -> Needs:
    from .generated_images import _kind
    skipped = []
    generated = list(getattr(core, 'generated_images', None) or ())
    uploaded = list(getattr(core, 'uploaded_images', None) or ())
    from .a4 import GALLERY_PURPOSE, ITEM_PURPOSE, STORY_PURPOSE
    # a picture of one item or of the gallery is not a main picture (a4.plan places them in products and the gallery)
    has_hero = any(_kind(getattr(i, 'purpose', '')) == 'hero' and getattr(i, 'purpose', '') not in (GALLERY_PURPOSE, ITEM_PURPOSE, STORY_PURPOSE, STEP_PURPOSE, SERVICE_PURPOSE) for i in generated)
    has_hero = has_hero or any(getattr(i, 'place', None) == 'hero' for i in uploaded)
    from . import photo_picker as PP
    has_hero = has_hero or 'hero' in PP.picks_from_prompt(prompt)
    if no_pictures is None:
        no_pictures = bool(_NO_PICTURES.search(customer_words(prompt)))
    hero = not has_hero and not no_pictures
    if has_hero:
        skipped.append({'role': 'hero', 'reason': 'the page already has a main picture'})
    elif no_pictures:
        skipped.append({'role': 'hero', 'reason': 'the customer asked for no pictures'})
    kit_files = getattr(core, 'logo_kit_files', None)
    uploaded_logo = '148ai-asset://logo' in (prompt or '') and not kit_files
    icon = next((getattr(i, 'data', None) for i in generated if _kind(getattr(i, 'purpose', '')) == 'icon' and getattr(i, 'data', None)), None)
    symbol = not kit_files and not uploaded_logo and icon is None
    if icon is not None and not kit_files and not uploaded_logo:
        skipped.append({'role': 'symbol', 'reason': 'the capability plan already made the logo icon: it is the symbol, no second mark is asked'})
    if kit_files:
        skipped.append({'role': 'symbol', 'reason': 'the site carries the logo kit: its own favicons and icons are used'})
    elif uploaded_logo:
        skipped.append({'role': 'symbol', 'reason': 'the customer uploaded a logo: nothing is drawn in its place'})
    lockup, panel = None, '#ffffff'
    if kit_files:
        import json
        from .brand_logo import svgpath
        lockup = svgpath.render(kit_files['brand/logo-light.svg'].decode('utf-8'), 1400)
        panel = json.loads(kit_files['brand/palette.json'])['light']['background']
    share = not uploaded_logo
    if uploaded_logo:
        skipped.append({'role': 'share', 'reason': 'the customer uploaded a logo: the share picture is left as on main'})
    story = not no_pictures and not _story_taken(core, prompt)
    if no_pictures:
        skipped.append({'role': 'story', 'reason': 'the customer asked for no pictures'})
    elif not story:
        skipped.append({'role': 'story', 'reason': 'the story section already has a picture'})
    return Needs(hero=hero, symbol=symbol, share=share, story=story, items=not no_pictures, lockup=lockup, panel=panel, skipped=skipped,
                 icon=icon if not kit_files and not uploaded_logo else None)


def _png_of(data: bytes) -> bytes:
    png = io.BytesIO()
    _open(data).convert('RGB').save(png, 'PNG')
    return png.getvalue()


def read_planner_spend(planner_spend, build_id: str) -> tuple[int, Decimal]:
    """What the capability planner's own pictures of this build already cost: (pictures, USD), from `planner_spend(build_id)`, which the worker
    passes in (this module never reads the capability repository itself). Fail closed: a call that raises, or an answer that is not a pair of a
    non-negative int and a finite non-negative Decimal, is a SiteArtError and nothing new is asked."""
    try:
        got = planner_spend(build_id)
    except Exception as exc:  # noqa: BLE001 -- unreadable spend: nothing new is asked
        raise SiteArtError(f'the planner spend of this build could not be read: {type(exc).__name__}: {str(exc)[:160]}') from exc
    if not (isinstance(got, tuple) and len(got) == 2):
        raise SiteArtError(f'the planner spend of this build is not a (pictures, usd) pair: {type(got).__name__}')
    images, usd = got
    if isinstance(images, bool) or not isinstance(images, int) or images < 0:
        raise SiteArtError(f'the planner spend of this build has an unusable picture count: {images!r}')
    if not isinstance(usd, Decimal) or not usd.is_finite() or usd < 0:
        raise SiteArtError(f'the planner spend of this build has an unusable amount: {usd!r}')
    return images, usd


def generate(provider, *, build_id: str, prompt: str, needs: Needs, translate, planner_spend, store=None, project_id=None,
             clock=time.monotonic, budget: float = STEP_BUDGET_SECONDS, unavailable: str | None = None, classify=None) -> dict:
    """The pictures this site needs, at most MAX_SITE_IMAGES. Returns {'hero': (bytes, mime, w, h) | None, 'files': {path: (bytes, mime)},
    'report': {...}}. Every failure is in report['failed'] and report['fallbacks'] with its reason; nothing replaces a missing picture."""
    rep = {'provider': getattr(provider, 'name', type(provider).__name__), 'images': [], 'failed': [], 'fallbacks': [],
           'skipped': list(needs.skipped), 'cap': {'images': MAX_SITE_IMAGES, 'image_usd': str(MAX_IMAGE_USD), 'build_usd': str(MAX_BUILD_USD)}}
    out = {'hero': None, 'story': None, 'symbol': None, 'files': {}, 'report': rep, 'second': None}
    spend = {'quoted': Decimal('0'), 'calls': 0, 'earlier': Decimal('0')}
    wanted = [r for r in ROLES if getattr(needs, r)]
    started = clock()
    try:
        english, kind = (english_line(prompt, translate=translate, store=store, project_id=project_id, build_id=build_id, classify=classify)
                         if (wanted or needs.items) and not unavailable else ('', None))
    except Exception as exc:  # noqa: BLE001 -- no prompt, no picture: every wanted role falls back, said once each
        for role in wanted:
            rep['failed'].append({'role': role, 'reason': f'no English prompt: {type(exc).__name__}: {str(exc)[:160]}'})
            rep['fallbacks'].append({'role': role, 'kept': FALLBACK[role], 'reason': 'the prompt could not be made'})
        return out
    symbol_png = None
    if needs.icon is not None:                   # the plan's own logo icon is the symbol: its icons are made from it, nothing is asked
        try:
            symbol_png = _png_of(needs.icon)
            out['files'].update({p: (b, 'image/png') for p, b in icons_from_symbol(symbol_png).items()})
            rep['images'].append({'role': 'symbol', 'source': 'capability plan icon', 'sha256': hashlib.sha256(needs.icon).hexdigest()})
        except Exception as exc:  # noqa: BLE001 -- the icon cannot be used: no favicon, as on main
            symbol_png = None
            rep['fallbacks'].append({'role': 'symbol', 'kept': FALLBACK['symbol'], 'reason': f'the plan icon could not be used: {type(exc).__name__}'})
    stop = unavailable
    if stop is None and needs.no_new:            # a finished build that is only being delivered: the pictures it has are read, none is asked for
        stop = needs.no_new
    if stop is None and (wanted or needs.items):                  # a business of a generic subject too: its item pictures cost money under the same caps (review of #910)
        # The cap is per BUILD, not per attempt: every role this build may pay for counts, the ones earlier attempts paid (or may have paid:
        # a stored picture or a journal row) included. Checked once, before anything is asked: roles x price over the cap asks nothing new.
        from .capabilities import CapabilityRequirement
        try:
            price = quoted_price(provider, CapabilityRequirement(id='site-art-price', key=IMAGE_CAPABILITY, purpose='price check', required=False,
                                                                 constraints={'prompt': 'price check', 'aspect_ratio': '1:1'}), role='price', note={})
            spend['price'] = price                                    # the quote the second pass looks at before it pays for a translation
            # The build cap is one cap for the whole build: what the capability planner's pictures of this build already cost counts in it.
            # The picture COUNT of the planner is only reported (a site of 31 to 50 gallery pictures is allowed by the owner's own cap of 50;
            # subtracting it from 30 would stop the hero of such a site).
            planner_images, planner_usd = read_planner_spend(planner_spend, build_id)
            rep['planner'] = {'images': planner_images, 'usd': str(planner_usd), 'source': PLANNER_SOURCE}
            if price * len(wanted) > MAX_BUILD_USD:
                stop = (f'price x roles exceeds the build cap: {len(wanted)} pictures at up to {price} USD is over the {MAX_BUILD_USD} USD cap '
                        'of the site pictures of one build')
            # every role an earlier attempt paid or may have paid, whatever THIS attempt wants, at the price KEPT for it (price_recorder, written
            # before each request); a role with no kept price counts at the picture cap, the most one picture can cost. The planner's pictures
            # of this build count as earlier spend too. Each picture is then decided by the running total (build_cap_allows), the hero first.
            before = earlier_requests(provider, build_id, ALL_ROLES)
            paid_roles, spend['earlier'] = earlier_spend(provider, store, project_id, build_id, ALL_ROLES, before)
            # a role this build may ask once more is a new request (`fresh` in ask()): the requests before it count in the cap, and it is priced again
            spend['earlier_roles'] = {r for r in paid_roles if not before[r][1]}
            spend['earlier_more'] = sum(len(askers) for askers, _ in before.values()) - len(spend['earlier_roles'])
            spend['earlier'] += planner_usd
            spend['record'] = price_recorder(store, project_id, build_id, asker_of(provider))
        except Exception as exc:  # noqa: BLE001 -- no price, or the store/journal cannot be read: nothing new is asked (fail closed)
            stop = f'the price or the earlier spend of this build could not be read: {type(exc).__name__}: {str(exc)[:160]}'
            rep.setdefault('planner', {'read': False, 'error': stop})
    jobs = {'hero': (HERO_PURPOSE, hero_prompt, '16:9', 'hero'), 'symbol': ('brand symbol', symbol_prompt, '1:1', 'icon'),
            'share': ('link preview scene', share_prompt, '16:9', 'hero'), 'story': (STORY_PURPOSE, story_prompt, '4:3', 'story')}
    from .capability_executor import CapabilityOutcomeUnknown
    rep['subject'] = kind
    for role in wanted:
        purpose, make, ratio, place = jobs[role]
        note = {'role': role}
        # a picture this build already paid for is read first, at no cost: the stop and the budget bound NEW requests only
        try:
            paid = unavailable is None and stored_handle(provider, idempotency_key(build_id, role)) is not None
        except Exception as exc:  # noqa: BLE001 -- the store could not be read: nothing is asked for this role, today's result stays
            reason = f'the stored picture could not be read: {type(exc).__name__}: {str(exc)[:160]}'
            rep['failed'].append({'role': role, 'reason': reason})
            rep['fallbacks'].append({'role': role, 'kept': FALLBACK[role], 'reason': reason})
            continue
        if not paid:
            # said before the stop: a stop that only concerns the item pictures of a generic business must not stop the build through the hero (review of #910)
            if kind == 'generic':                    # no business named safely: no hero, no share, and no symbol (a generic mark says nothing)
                rep['fallbacks'].append({'role': role, 'kept': FALLBACK[role], 'reason': NO_TYPE})
                continue
            if stop is None and clock() - started >= budget:
                stop = f'the step used its {budget:.0f} s budget before this picture was asked'
            if stop is not None:
                rep['fallbacks'].append({'role': role, 'kept': FALLBACK[role], 'reason': stop})
                continue
        try:
            data, mime = ask_retrying(provider, build_id=build_id, role=role, purpose=purpose, prompt=make(english), ratio=ratio, spend=spend, note=note)
            data, mime, w, h = _checked_noted(note, data, mime, role=role, place=place)
            if role == 'hero':
                out['hero'] = (data, mime, w, h)
            elif role == 'story':
                out['story'] = (data, mime, w, h)
            elif role == 'symbol':
                symbol_png = _png_of(data)
                out['files'].update({p: (b, 'image/png') for p, b in icons_from_symbol(symbol_png).items()})
                out['symbol'] = symbol_png                   # also the header's logo beside the name (header_symbol; 2026-12-25)
            else:
                mark = needs.lockup if needs.lockup is not None else (_open(symbol_png) if symbol_png else None)
                out['files'][OG_PATH] = (share_image(data, mark, needs.panel), 'image/jpeg')
                note['mark'] = 'kit lockup' if needs.lockup is not None else ('generated symbol' if symbol_png else 'none')
        except Exception as exc:  # noqa: BLE001 -- recorded with its reason; the code-drawn result stays
            reason = f'{type(exc).__name__}: {str(exc)[:200]}'
            charged = False
            if isinstance(exc, CapabilityOutcomeUnknown):
                stop = f'an earlier picture ended with an unknown outcome ({role}); no further picture is asked in this build'
            elif role == 'hero':
                # The hero is the picture the owner's build stops without (install raises SiteArtHeroFailed): once it has failed nothing else is
                # asked, so a build that stops pays for no other picture (the review of #887: 3 pictures paid for a build that stopped).
                stop = 'the hero picture could not be made; no other picture is asked, the build stops with it'
            if role == 'hero':
                # said openly: a hero that was sent and counted (the provider may have charged it) and then failed or was refused is a paid failure
                charged = note.get('source') == 'provider' and note.get('sent') is not False
            rep['failed'].append({'role': role, 'reason': reason, **({'charged': True} if charged else {}),
                                  **({'quote': note['quote']} if 'quote' in note else {})})
            rep['fallbacks'].append({'role': role, 'kept': FALLBACK[role], 'reason': reason})
            continue
        rep['images'].append({**note, 'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)})
    out['second'] = {'english': english, 'kind': kind, 'spend': spend, 'stop': stop, 'unavailable': unavailable}
    rep['seconds'] = round(clock() - started, 3)
    build = spend['earlier'] + spend['quoted']
    known = 'planner' in rep and rep['planner'].get('read', True) is not False        # the planner's spend was read: the bound is a number
    rep['cost'] = {'quoted_usd': str(spend['quoted']) if spend['quoted'] else '0', 'calls': spend['calls'],
                   # the whole build: the planner's pictures (rep['planner']), the kept prices of earlier attempts' pictures (the picture cap for one with no record) plus this attempt
                   'build_upper_bound_usd': ((str(build) if build else '0') if known else 'unknown'),
                   'actual_usd': 'not reported by the provider connector (the quote is its maximum)'}
    return out



# ---- the website engine's pictures (docs/design/site-engine.md sections 2 and 10; the owner, 2026-12-28: 20 to 30 original pictures and a logo,
# at least 780 px, one look, his account only) --------------------------------------------------------------------------------------------
ENGINE_BUDGET_SECONDS = 600.0        # no NEW request starts after it: far under the janitor's 900 s progress window and the 90-minute build ceiling
ENGINE_BRIEF_REQUIREMENT = 'site-art-brief'
ENGINE_BRIEF_FILE = 'brief.json'
# The short side Google's 1K picture has for the ratios where it is under 780 (16:9 is 1376x768); every other ratio we ask is over 780 at 1K.
ONE_K_SHORT = {'16:9': 768, '9:16': 768, '21:9': 672}
ENGINE_PURPOSE = 'site picture'


def is_engine_build(core) -> bool:
    """This build is written by the website engine's free page: the route says so (site_content.full_page.REASON) and the art director is installed
    (without it there is no picture plan, and the pictures are asked as on any other site)."""
    from .site_content.full_page import REASON
    route = getattr(core, 'site_route', None)
    return getattr(route, 'reason', None) == REASON and getattr(core, 'site_crew_director', None) is not None


def engine_size(ratio: str) -> str | None:
    """'2K' for a picture whose 1K short side is under 780 (the size is asked per request; no setting changes); None: the configured 1K."""
    from .web_rendition import MIN_SHORT_SIDE
    return '2K' if ONE_K_SHORT.get(ratio, MIN_SHORT_SIDE) < MIN_SHORT_SIDE else None


def engine_prompt(asset: dict, brief: dict, business: str, exclusions: tuple = ()) -> str:
    """One picture's prompt: the art direction of THIS business first (the same words in every picture, so the set looks made by one hand),
    then what this picture shows. A logo carries the brand's colours and the mood instead of a photographic direction."""
    never = ''
    if exclusions:
        never = f' The picture must not show any of: {", ".join(exclusions)}.'
    look = brief['art_direction'].rstrip(' .')
    subject = asset['subject'].rstrip(' .')
    if asset['kind'] == 'logo':
        palette = brief['palette']
        return (f'A simple, bold brand symbol for this business: {business.rstrip(".")}. It shows: {subject}. One centred emblem, flat colours '
                f'({palette["primary"]}, {palette["accent"]}), clean geometric shapes that stay readable at 16 pixels, generous empty margin, on a plain '
                f'flat white background. Mood of the brand: {look}. No letters, no words.' + never + ' ' + NEGATIVE)
    return (f'Art direction of this whole set: {look}. This picture shows: {subject}. For the website of this business: {business.rstrip(".")}. '
            'One picture of a consistent set made by one photographer or illustrator: the same light, colour treatment, lens and finish as every '
            'other. No people\'s faces, no identifiable real person, no certificates, awards, trophies, ratings, signs or text, no copyrighted logos or '
            'characters.' + never + ' ' + NEGATIVE)


def engine_roles(assets: list) -> list:
    """The journal role of each planned asset, from its place in the plan alone: a restarted worker asks under the same keys."""
    out, n = [], 0
    for a in assets:
        if a['role'] in ('hero', 'symbol', 'story'):
            out.append(a['role'])
        else:
            out.append(FEATURE_ROLES[n])
            n += 1
    return out


class EngineArt:
    """The pictures of an engine build, made from the brief's plan (`assets`): after the brief, before the writer, through the same seam, the
    same `<build>:site-art:<role>` keys, the same caps and price records as every site picture. It binds what was made like any generated picture
    (core.generated_images, a file under assets/) and leaves the records on core.site_assets: id, role, file, sha256, alt, subject, source, width,
    height, place, lazy and bytes. A `must` picture (the hero, the logo) that cannot be made stops the build before the writer is paid; any other
    stays out, with its reason, and nothing is drawn in its place. A restarted worker reads the stored pictures and pays for none twice."""

    def __init__(self, engine, *, provider_factory, build_id: str, store, project_id, prompt: str, planner_spend, report: dict,
                 clock=time.monotonic, workers: int = ITEM_WORKERS, budget: float = ENGINE_BUDGET_SECONDS):
        self.engine, self.core = engine, getattr(engine, 'core', engine)
        self.provider_factory, self.build_id, self.store, self.project_id = provider_factory, build_id, store, project_id
        self.prompt, self.planner_spend, self.report, self.clock = prompt, planner_spend, report, clock
        self.workers, self.budget = max(1, int(workers)), budget
        self.records: list = []
        self._needs = None

    # -- what the site lacks, and the bounds of the plan
    def needs(self) -> Needs:
        if self._needs is None:
            self._needs = needs_for(self.core, prompt=self.prompt, no_pictures=engine_no_pictures(self.prompt))
            if getattr(self.core, 'only_delivering', None) is True:
                self._needs.no_new = 'the pictures of this build are decided (it is only being delivered, or it continues a saved build): no picture is asked for'
        return self._needs

    def bounds(self) -> dict:
        from .site_content.design_brief import MIN_PICTURES
        needs, uploads = self.needs(), len(getattr(self.core, 'uploaded_images', None) or ())
        return {'no_pictures': engine_no_pictures(self.prompt), 'need_logo': needs.symbol, 'need_hero': needs.hero,
                'min_pictures': max(0, MIN_PICTURES - uploads)}

    # -- the brief, kept before the first picture: a restarted worker plans the same pictures and asks the director nothing
    def _brief_key(self) -> str:
        from .artifact_keys import build_capability_artifact_key
        return build_capability_artifact_key(project_id=str(self.project_id or 'none'), build_id=self.build_id,
                                             requirement_id=ENGINE_BRIEF_REQUIREMENT, filename=ENGINE_BRIEF_FILE)

    def stored_brief(self) -> dict | None:
        """The brief this build kept, or None. A store that cannot be read raises: a second brief could ask for pictures that were already paid."""
        if self.store is None:
            return None
        import json
        try:
            data = self.store.get_bytes(self._brief_key())
        except (KeyError, FileNotFoundError):
            return None
        except Exception as exc:  # noqa: BLE001 -- an object store's "no such key" is None, everything else is loud
            detail = getattr(exc, 'response', None)
            if isinstance(detail, dict) and detail.get('Error', {}).get('Code') in {'NoSuchKey', '404', 'NotFound'}:
                return None
            raise SiteArtError(f'the brief kept for this build could not be read: {type(exc).__name__}') from exc
        return json.loads(data)

    def keep_brief(self, brief: dict) -> None:
        if self.store is None:
            _LOG.warning('SITE_ART_BRIEF_NOT_KEPT build=%s: no object store; a restarted worker would plan again', self.build_id)
            return
        import json
        try:
            self.store.put_bytes(self._brief_key(), json.dumps(brief, sort_keys=True, ensure_ascii=False).encode('utf-8'))
        except KeyError:                  # written by an earlier attempt: the same build, the same brief
            pass

    # -- making
    def make(self, brief: dict) -> None:
        """Make every picture of the plan the site lacks, bind them, and leave the records. Raises SiteArtHeroFailed when a `must` picture is missing."""
        self._run(brief, ask=self.needs().no_new is None)

    def restore(self, brief: dict) -> None:
        """A resumed build: the pictures the build already holds are read and placed again; none is asked for."""
        self._run(brief, ask=False)

    def _spend(self, provider) -> dict:
        """The spend of this build so far, read as generate() reads it: earlier attempts at their kept prices, the planner's pictures, the caps."""
        totals = {'quoted': Decimal('0'), 'calls': 0}
        planner_images, planner_usd = read_planner_spend(self.planner_spend, self.build_id)
        self.report['planner'] = {'images': planner_images, 'usd': str(planner_usd), 'source': PLANNER_SOURCE}
        asked = earlier_requests(provider, self.build_id, ALL_ROLES)
        kept_paid, kept_usd = earlier_spend(provider, self.store, self.project_id, self.build_id, ALL_ROLES, asked)
        unsettled = {r for r in kept_paid if not asked[r][1]}
        totals.update(earlier=kept_usd + planner_usd, earlier_roles=unsettled,
                      earlier_more=sum(len(who) for who, _ in asked.values()) - len(unsettled),
                      record=price_recorder(self.store, self.project_id, self.build_id, asker_of(provider)))
        return totals

    def _run(self, brief: dict, *, ask: bool) -> None:
        from .capability_executor import CapabilityOutcomeUnknown
        from .providers.image_provider import ProviderRateLimited
        needs, rep, started = self.needs(), self.report, self.clock()
        no_pictures = engine_no_pictures(self.prompt)
        assets = list(brief['assets'])
        jobs = []
        for position, (asset, role) in enumerate(zip(assets, engine_roles(assets))):
            why = None
            if asset['role'] == 'symbol' and not needs.symbol:
                why = 'the site has a logo already (a kit, an upload or a planned icon): none is drawn'
            elif asset['role'] != 'symbol' and no_pictures:
                why = 'the customer asked for no pictures'
            elif asset['role'] == 'hero' and not needs.hero:
                why = 'the page already has a main picture'
            elif asset['role'] == 'story' and not needs.story:
                why = 'the story section already has a picture'
            if why:
                rep['skipped'].append({'id': asset['id'], 'role': asset['role'], 'reason': why})
                continue
            jobs.append({'asset': asset, 'role': role, 'position': position, 'note': {'role': role, 'id': asset['id']},
                         'must': asset['must'] is True or asset['role'] in ('hero', 'symbol')})
        jobs.sort(key=lambda j: (not j['must'], j['position']))        # the must pictures first, one after the other
        state = {'stop': needs.no_new if ask is False else None, 'unknown_in_a_row': 0}
        if not ask and state['stop'] is None:
            state['stop'] = 'the build was resumed: no new picture is asked for'
        provider, unavailable = None, None
        if jobs:
            try:
                provider = self.provider_factory()
                if provider is None:
                    raise SiteArtError('no image provider is configured')
                rep['provider'] = getattr(provider, 'name', type(provider).__name__)
            except Exception as exc:  # noqa: BLE001 -- not configured: said for every picture, a must one stops the build below
                provider, unavailable = None, f'{type(exc).__name__}: {str(exc)[:200]}'
        spend = {'quoted': Decimal('0'), 'calls': 0, 'earlier': Decimal('0')}
        if provider is not None and state['stop'] is None:
            try:
                spend = self._spend(provider)
            except Exception as exc:  # noqa: BLE001 -- the spend cannot be read: nothing NEW is asked (stored pictures are still read)
                state['stop'] = f'the earlier spend of this build could not be read: {type(exc).__name__}: {str(exc)[:160]}'
        business = subject_of(self.prompt)
        general = dietary_exclusions(self.prompt)

        def fetch(job: dict) -> None:
            asset, role, note = job['asset'], job['role'], job['note']
            job.pop('error', None)
            job.pop('got', None)
            try:
                if provider is None:
                    raise SiteArtError(unavailable or 'no image provider')
                paid = stored_handle(provider, idempotency_key(self.build_id, role)) is not None
                if not paid:
                    if state['stop'] is None and self.clock() - started >= self.budget:
                        state['stop'] = f'the pictures used their {self.budget:.0f} s budget before this one was asked'
                    if state['stop'] is not None:
                        raise SiteArtError(state['stop'])
                ratio = asset['ratio']
                data, mime = ask_retrying(provider, build_id=self.build_id, role=role, retries=1, purpose=ENGINE_PURPOSE,
                                          prompt=engine_prompt(asset, brief, business, item_exclusions(general, asset['subject'], asset['subject'])),
                                          ratio=ratio, size=engine_size(ratio), spend=spend, note=note)
                note['size_asked'] = engine_size(ratio) or '1K'
                arrived = _open(data).size
                note['arrived'] = list(arrived)
                if asset['kind'] == 'image' and min(arrived) < MIN_SHORT_SIDE:
                    note['under_780'] = True
                    _LOG.warning('SITE_ART_UNDER_780 build=%s id=%s arrived=%sx%s', self.build_id, asset['id'], *arrived)
                place = 'icon' if asset['kind'] == 'logo' else {'hero': 'hero', 'story': 'story'}.get(asset['role'], 'gallery')
                job['got'] = _checked_noted(note, data, mime, role=role, place=place)
                with SPEND_LOCK:
                    state['unknown_in_a_row'] = 0
            except Exception as exc:  # noqa: BLE001 -- recorded with its reason by the caller
                job['error'] = exc
                if isinstance(exc, CapabilityOutcomeUnknown):
                    with SPEND_LOCK:
                        state['unknown_in_a_row'] += 1
                        if state['unknown_in_a_row'] >= ITEM_UNKNOWN_STOP and state['stop'] is None:
                            state['stop'] = f'{state["unknown_in_a_row"]} pictures in a row ended with an unknown outcome; no further picture is asked'
        from .web_rendition import MIN_SHORT_SIDE
        musts = [j for j in jobs if j['must']]
        for job in musts:
            fetch(job)
            if 'got' not in job:
                reason = f'{type(job["error"]).__name__}: {str(job["error"])[:200]}'
                rep['failed'].append({'id': job['asset']['id'], 'role': job['role'], 'reason': reason})
                rep['fallbacks'].append({'id': job['asset']['id'], 'role': job['role'], 'kept': 'the build stops: the page writer is not paid', 'reason': reason})
                rep['hero_failed' if job['asset']['role'] == 'hero' else 'logo_failed'] = reason
                self._record_bought(provider, jobs, spend)
                self._keep_for_retry(provider, job)
                raise SiteArtHeroFailed(f'the {"hero picture" if job["asset"]["role"] == "hero" else "logo"} of the site could not be made: {reason}')
        rest = [j for j in jobs if not j['must']]
        if len(rest) > 1 and self.workers > 1:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=self.workers) as pool:
                list(pool.map(fetch, rest))
        else:
            for job in rest:
                fetch(job)
        for job in rest:                  # once more, one at a time, for the rate-limited ones: a 429 created and charged nothing
            if isinstance(job.get('error'), ProviderRateLimited):
                job['note']['retried_after_rate_limit'] = True
                job['note'].pop('sent', None)
                fetch(job)
        missing = [j for j in jobs if 'got' not in j]
        if ask and len(missing) * 2 > len(jobs):       # a resumed or delivering build (ask False) goes on with what it has
            for job in missing:
                reason = f'{type(job["error"]).__name__}: {str(job["error"])[:200]}'
                rep['failed'].append({'id': job['asset']['id'], 'role': job['role'], 'reason': reason})
            reason = f'only {len(jobs) - len(missing)} of {len(jobs)} pictures of the site could be made'
            rep['planned'], rep['delivered'] = len(jobs), len(jobs) - len(missing)
            rep['fallbacks'].append({'kept': 'the build stops: the page writer is not paid', 'reason': reason})
            self._record_bought(provider, jobs, spend)
            self._keep_for_retry(provider, *missing)
            raise SiteArtTooFew(reason)
        self._bind(brief, jobs, spend, started)

    def _record_bought(self, provider, jobs: list, spend: dict) -> None:
        """Before a stop: what this build bought (made, or stored under its key) and what it cost at most, for the evidence and the
        message to the customer."""
        bought = []
        for job in jobs:
            try:
                paid = 'got' in job or (provider is not None and stored_handle(provider, idempotency_key(self.build_id, job['role'])) is not None)
            except Exception:  # noqa: BLE001 -- the store cannot be read: counted as not known to be bought
                paid = False
            if paid:
                bought.append({'id': job['asset']['id'], 'role': job['role']})
        total = spend['earlier'] + spend['quoted']
        self.report['bought'] = bought
        self.report['cost'] = {'quoted_usd': str(spend['quoted']), 'calls': spend['calls'], 'build_upper_bound_usd': str(total),
                               'actual_usd': 'not reported by the provider connector (the quote is its maximum)'}

    def _keep_for_retry(self, provider, *jobs: dict) -> None:
        """Offer "try again" without paying again (build_checkpoint.PICTURES_STAGE). Not when the failed picture arrived and our own
        check refused every missing one: the next attempt would read the same stored pictures and stop on them too."""
        try:
            refused = provider is not None and all(stored_handle(provider, idempotency_key(self.build_id, j['role'])) is not None for j in jobs)
        except Exception:  # noqa: BLE001 -- the store cannot be read: nothing is promised
            return
        hook = getattr(self.core, '_checkpoint', None)
        if not refused and callable(hook):
            from .build_checkpoint import PICTURES_STAGE
            hook(PICTURES_STAGE, {})

    def _bind(self, brief: dict, jobs: list, spend: dict, started: float) -> None:
        """Bind what was made, in the plan's order, under the index its place in the plan gives (the same after a restart), and leave the records."""
        from .generated_images import GeneratedImage, add_generated
        rep, core = self.report, self.core
        first = brief['pages'][0]['sections'][0]['id']
        total = len(brief['assets'])
        base = max((getattr(i, 'index', 0) for i in getattr(core, 'generated_images', None) or ()), default=0)
        bound, records, files, symbol_png, hero_bytes = [], [], {}, None, None
        for job in sorted(jobs, key=lambda j: j['position']):
            asset, role, note = job['asset'], job['role'], job['note']
            if 'got' not in job:
                exc = job.get('error')
                reason = f'{type(exc).__name__}: {str(exc)[:200]}'
                rep['failed'].append({'id': asset['id'], 'role': role, 'reason': reason, **({'quote': note['quote']} if 'quote' in note else {})})
                rep['fallbacks'].append({'id': asset['id'], 'role': role, 'kept': ITEM_FALLBACK, 'reason': reason})
                _LOG.warning('SITE_ART_ITEM_FAILED build=%s id=%s %s', self.build_id, asset['id'], reason)
                continue
            data, mime, w, h = job['got']
            index = base + 1 + job['position']
            purpose = HERO_PURPOSE if asset['role'] == 'hero' else ENGINE_PURPOSE
            if asset['kind'] == 'logo':
                symbol_png = _png_of(data)
                files.update({p: (b, 'image/png') for p, b in icons_from_symbol(symbol_png).items()})
                # 2026-12-30, the owner (the live one-page site): no emblem beside the name unless the customer chose or gave a logo
                rep['header_logo'] = {'used': False, 'reason': 'no logo was chosen or uploaded: the header shows the business name alone'}
                rep['images'].append({**note, 'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data), 'place': 'icons only'})
                continue
            if asset['role'] == 'hero':
                hero_bytes = data
            image = GeneratedImage(index=index, requirement_id=f'site-art-{role}', purpose=purpose, mime=mime, width=w, height=h,
                                   sha256=hashlib.sha256(data).hexdigest(), alt=asset['alt'], data=data)
            bound.append(image)
            section = asset['place'].partition('/')[2]
            records.append({'id': asset['id'], 'kind': asset['kind'], 'role': asset['role'], 'file': image.uri, 'marker': image.marker,
                            'sha256': image.sha256, 'alt': asset['alt'], 'subject': asset['subject'], 'source': 'generated', 'width': w, 'height': h,
                            'bytes': len(data), 'place': asset['place'], 'lazy': not (asset['role'] in ('hero', 'symbol') or section in (first, 'header'))})
            rep['images'].append({**note, 'place': asset['place'], 'sha256': image.sha256, 'bytes': len(data)})
        if bound:
            add_generated(self.engine, bound, self.prompt)
        needs = self.needs()
        if needs.share and hero_bytes is not None:       # the link-preview picture is the hero with the real mark on it: no second request
            mark = needs.lockup if needs.lockup is not None else (_open(symbol_png) if symbol_png else None)
            files[OG_PATH] = (share_image(hero_bytes, mark, needs.panel), 'image/jpeg')
        if files:
            core.repository_transform = SiteArtTransform(getattr(core, 'repository_transform', None), files,
                                                         kit_og=getattr(core, 'logo_kit_files', None) is not None)
            rep['files'] = sorted(files)
        for upload in getattr(core, 'uploaded_images', None) or ():
            data = getattr(upload, 'data', b'') or b''
            records.append({'id': f'upload-{upload.index}', 'kind': 'image', 'role': getattr(upload, 'place', None), 'file': getattr(upload, 'uri', None),
                            'marker': upload.marker, 'sha256': hashlib.sha256(data).hexdigest(), 'alt': getattr(upload, 'alt', ''), 'subject': None,
                            'source': 'uploaded', 'width': getattr(upload, 'width', None), 'height': getattr(upload, 'height', None),
                            'bytes': len(data), 'place': None, 'lazy': getattr(upload, 'place', None) != 'hero'})
        self.records = core.site_assets = records
        asked, made = len(jobs), sum(1 for j in jobs if 'got' in j)
        rep['planned'], rep['delivered'] = asked, made
        if made < asked:
            rep['message'] = f'נמסר עם {made} מתוך {asked} תמונות'
        rep['weight'] = {'total_bytes': sum(r['bytes'] for r in records), 'first_screen_bytes': sum(r['bytes'] for r in records if not r['lazy'])}
        build = spend['earlier'] + spend['quoted']
        rep['cost'] = {'quoted_usd': str(spend['quoted']) if spend['quoted'] else '0', 'calls': spend['calls'],
                       'build_upper_bound_usd': ((str(build) if build else '0') if 'planner' in rep else 'unknown'),
                       'actual_usd': 'not reported by the provider connector (the quote is its maximum)'}
        rep['seconds'] = round(self.clock() - started, 3)
        _LOG.info('SITE_ART_ENGINE build=%s planned=%d delivered=%d bytes=%d first_screen=%d seconds=%s', self.build_id, asked, made,
                  rep['weight']['total_bytes'], rep['weight']['first_screen_bytes'], rep['seconds'])

    def writer_text(self) -> str:
        """What the page writer is told (the spec requirement SITE-ASSETS): the pictures that EXIST, each with its place; never a missing one."""
        import json
        from .site_content.free_page_logo import logos_of
        logo = bool(logos_of(self.core, self.prompt))         # the one picture that is not in this list: FULL-PAGE-RULES gives its address
        rows = [{'id': r['id'], 'src': r['marker'], 'alt': r['alt'], 'width': r['width'], 'height': r['height'], 'role': r['role'], 'place': r['place'],
                 'loading': 'lazy' if r['lazy'] else 'eager'} for r in self.records if r['source'] == 'generated']
        if not rows:
            return ('No picture was made for this page: place no picture of your own and draw none in code.'
                    + (LOGO_EXCEPTION if logo else ''))
        return ('The pictures of this page, already made (JSON). Put each one in an <img> with exactly this src, alt, width and height, with '
                'data-148-asset="<id>", inside the section whose id is the part of `place` after the "/" (the logo in the header), and add '
                'loading="lazy" where `loading` says lazy (never on the others). Use no other picture and draw none in code'
                + (f' ({LOGO_EXCEPTION.strip()})' if logo else '') + ':\n'
                + json.dumps(rows, ensure_ascii=False))


LOGO_EXCEPTION = ' The customer\'s own logo is the exception: show it as FULL-PAGE-RULES says.'
NO_BUILD_ID = 'the build has no id to key its pictures by, so nothing was asked (the worker sets site_art_build_id before the gates)'


def no_build_id(engine, request: dict, prompt: str, env=None) -> None:
    """The owner's flag is on but the worker gave no build id: no picture can be keyed (idempotency key = build + role), so nothing is
    asked. Said in the build's evidence, one fallback per role with the reason, instead of a silent skip (review of #843, 2026-12-21).
    It decides itself whether it applies (review of #856, 2026-12-25): any account but the owner's, or the flag off, writes nothing (as on
    main); a flag it cannot read is said in the report, not raised, because a build with no id went on before this guard existed. A role
    the site does not need (needs_for: the customer asked for no pictures, the page already has one) is listed as skipped, not as a fallback."""
    from .pricing import owner_account
    if not owner_account(request.get('user_id')):
        return
    core = getattr(engine, 'core', engine)
    try:
        if site_art_mode(env) == 'off':
            return
    except ValueError as exc:                     # the build with an id raises on this (site_art_enabled); the build with none never read the flag
        core.site_art = {'skipped': [{'role': r, 'reason': f'no build id, and the flag is unreadable: {exc}'} for r in ROLES]}
        _LOG.warning('SITE_ART_FALLBACK build=None %s', exc)
        return
    from .game_kit.builder import is_game_build
    if is_game_build(request) or not is_site(request.get('prompt') or prompt):     # as install(): a game or an app has no site pictures to fall back from
        core.site_art = {'skipped': [{'role': r, 'reason': 'not a website or landing page'} for r in ROLES]}
        return
    try:
        needs = needs_for(core, prompt=prompt)
        wanted = [r for r in ROLES if getattr(needs, r, False)]
        skipped = list(needs.skipped)
    except Exception as exc:  # noqa: BLE001 -- what the site lacks could not be read: every role is said, as install() does
        wanted, skipped = list(ROLES), []
        needs, unread = None, f'what the site lacks could not be read: {type(exc).__name__}: {str(exc)[:200]}'
        _LOG.warning('SITE_ART_FALLBACK build=None needs unreadable: %s: %s', type(exc).__name__, str(exc)[:200])
    else:
        unread = None
    if needs is not None and not needs.items:                   # as install(): the second pass of a site with no pictures is said too (review of #993)
        skipped.append({'role': 'items', 'reason': 'the customer asked for no pictures'})
    core.site_art = {'skipped': skipped, 'failed': [], 'images': [],
                     'fallbacks': [{'role': r, 'kept': FALLBACK[r], 'reason': NO_BUILD_ID} for r in wanted]}
    if unread:                                                   # the reason in the report, as install() gives it, not only in the log (review of #993)
        core.site_art['needs'] = unread
    _LOG.warning('SITE_ART_FALLBACK build=None %s', NO_BUILD_ID)


# What a picture of food must never show, from what the customer wrote about the kitchen (the owner, 2026-12-22: a kosher or pareve restaurant has no
# shrimp, octopus, seafood, cheese or meat in its pictures; the same for vegan and gluten-free). Review of #910, the rule is now this:
#   * a word counts only when it is affirmed: "לא כשר", "אינו כשר", "ללא תעודת כשרות", "בלי כשרות", "לא טבעוני", "לא חלבי", "not kosher", "non-vegan" are
#     read as nothing, and a Hebrew word that only contains it ("מוכשר", "הכשרה") is not kosher;
#   * it forbids a thing for the WHOLE site only when it describes the business itself ("מסעדה כשרה", "מאפייה ללא גלוטן"). A word that describes one
#     dish or one more offer ("יש גם מנות טבעוניות", "וגם לחם ללא גלוטן", "אפשרות פרווה") forbids nothing for the other dishes; it forbids for the dish
#     whose own name carries it (item_exclusions);
#   * a kosher fish kitchen leaves out meat and poultry only when the text names no meat, and cheese only when it names no dairy;
#   * a dish whose own name holds a forbidden thing is never forbidden that thing (item_exclusions).
# Nothing here is read by a model: it is a closed table.
KOSHER_NOT = ('shellfish', 'shrimp', 'prawns', 'crab', 'lobster', 'octopus', 'squid', 'seafood other than fish', 'pork')
_W = r'(?<![\w\u0590-\u05ff])'                  # a word starts here (not inside a Hebrew or Latin word)
_E = r'(?![\w\u0590-\u05ff])'
_PH = r'[ובלכשה]?'                                    # the same with the definite article ("המסעדה הטבעונית"); kosher keeps _P: "הכשרה" is training, not kosher
_P = r'[ובלכש]?'                                     # one prefix letter: and / in / to / as / that (not "מו" of "מוכשר")
DIETARY_RULES = (            # (the word, what it forbids, whether a negator before it cancels it)
    (re.compile(_W + r'(?:' + _P + r'(?:כשר(?:ה|ים|ות)?|כשרות|kosher)|ה(?:כשר(?:ים|ות)?|כשרות)|ה[א-ת]{2,}\s+הכשרה)' + _E, re.I), KOSHER_NOT, True),
    (re.compile(_W + _PH + r'(?:פרווה|פרוה|pareve|parve)' + _E, re.I), ('meat', 'cheese', 'dairy', 'milk'), True),
    (re.compile(_W + _PH + r'בשרי(?:ת|ים|ות)?' + _E, re.I), ('cheese', 'dairy', 'milk'), True),
    (re.compile(_W + _PH + r'חלבי(?:ת|ים|ות)?' + _E, re.I), ('meat', 'poultry'), True),
    (re.compile(_W + _PH + r'(?:טבעוני(?:ת|ים|ות)?|vegan)' + _E, re.I), ('meat', 'poultry', 'fish', 'seafood', 'cheese', 'dairy', 'milk', 'eggs', 'honey'), True),
    (re.compile(_W + _PH + r'(?:צמחוני(?:ת|ים|ות)?|vegetarian)' + _E, re.I), ('meat', 'poultry', 'fish', 'seafood'), True),
    (re.compile(r'(?:ללא|בלי|ללא-)\s*גלוטן|גלוטן\s*פרי|gluten[- ]free', re.I), ('bread', 'pasta', 'noodles', 'pastry', 'wheat flour products'), False),
    (re.compile(_W + _PH + r'(?:חלאל|halal)' + _E, re.I), ('pork', 'alcohol', 'wine', 'beer'), True),
)
FISH_WORDS = re.compile(r'דגים|דג\b|fish', re.I)
MEAT_WORDS = re.compile(r'בשר|סטייק|אנטריקוט|עוף|הודו|שווארמה|קבב|המבורגר|\bmeat|steak|poultry|chicken|beef|burger', re.I)
DAIRY_WORDS = re.compile(r'חלבי|גבינ|חלב\b|dairy|cheese|milk', re.I)
_NEGATOR = re.compile(r"(?:^|[\s,.;(])(?:לא|אינו|אינה|אינם|אינן|אין|ללא|בלי|not|non|no|without|isn't|never)[\s\-]+(?:\S+[\s\-]+)?$", re.I)
_ONE_DISH = re.compile(r"(?:גם|בנוסף|אפשרות|אפשרויות|אופציה|אופציות|מנה|מנות|מנת|also|as well|option|options|dish|dishes)[\s\-]+(?:\S+[\s\-]+){0,2}$", re.I)
# the kosher rule only: "גם כשרה" (the place itself) is not one more dish, and "מנות דגים כשרות" is not either (review of #910: the other diets keep _ONE_DISH)
_ONE_DISH_KOSHER = re.compile(r"(?:(?:אפשרות|אפשרויות|אופציה|אופציות|מנה|מנת|option|options|dish)[\s\-]+(?:\S+[\s\-]+){0,2}|(?:גם|בנוסף|also|as well)[\s\-]+(?:\S+[\s\-]+){1,2})$", re.I)
_NEGATED_AFTER = re.compile(r"\s*[:\-–]\s*(?:אין|לא|ללא|no|none|n/a)\s*(?:$|[.,;\n])", re.I)       # "כשרות: אין", "kosher: no" -- the label says no; "כשר - לא פתוחים בשבת" does not


_CLAUSE_END = '.,;:!?()\n\u05c3'


def _clause_before(text: str, start: int, width: int) -> str:
    """The words of the SAME clause before `start` (at most `width` characters): a negator or "also" in an earlier sentence, or before a comma, a colon or a
    new line, says nothing about the word that follows (review of #910: "ללא בשר. כשר למהדרין" lost its kosher)."""
    seg = text[max(0, start - width):start]
    cut = max([seg.rfind(c) for c in _CLAUSE_END] + [seg.rfind(' - '), seg.rfind('–'), seg.rfind('—')])      # a spaced dash ends a clause too
    return seg[cut + 1:]


def _affirmed(rx, text: str, negatable: bool = True) -> list:
    """The matches of `rx` in `text` that are neither cancelled by a negator right before them (at most one word between) nor spelled inside a longer word."""
    out = []
    for m in rx.finditer(text or ''):
        before = _clause_before(text, m.start(), 30)
        if negatable and (_NEGATOR.search(before) or _NEGATED_AFTER.match(text, m.end())):
            continue
        out.append(m)
    return out


def dietary_exclusions(text: str) -> tuple:
    """The things a picture of food must not show anywhere on the site, as the customer's own words about the kitchen say (kosher, pareve, meat, dairy,
    vegan, vegetarian, gluten-free, halal): only a word that describes the business, affirmed (see above). A kosher FISH kitchen also leaves out meat and
    cheese (the owner's example, 2026-12-22) unless the text names meat, or dairy. Sorted, no repeat; () when the customer wrote nothing of the kind."""
    text = text or ''
    out: set = set()
    kosher = False
    for rx, things, negatable in DIETARY_RULES:
        for m in _affirmed(rx, text, negatable):
            if (_ONE_DISH_KOSHER if things is KOSHER_NOT else _ONE_DISH).search(_clause_before(text, m.start(), 40)):
                continue                                          # one dish or one more offer, not the kitchen: item_exclusions reads it for that dish
            out.update(things)
            kosher = kosher or things is KOSHER_NOT
    if kosher and FISH_WORDS.search(text):
        if not _affirmed(MEAT_WORDS, text):
            out.update(('meat', 'poultry'))
        if not _affirmed(DAIRY_WORDS, text):
            out.add('cheese')
    return tuple(sorted(out))


# the Hebrew words of a dish that name a thing the kitchen rules may forbid (a dish that is made of it is never forbidden it)
NAMED_THING = {
    'meat': r'בשר|סטייק|אנטריקוט|קציצ|המבורגר|בורגר|שווארמה|קבב|צלי|כבש|עגל|נקניק', 'poultry': r'עוף|שניצל|הודו|כנפיים', 'fish': r'דג|סלמון|טונה|בורי|דניס|לברק|פילה',
    'seafood': r'פירות ים|קלמרי|שרימפס|חסילון', 'shrimp': r'שרימפס|חסילון', 'shellfish': r'פירות ים|שרימפס|חסילון', 'octopus': r'תמנון', 'squid': r'קלמרי',
    'cheese': r'גבינ|מוצרלה|ריקוטה|פיצה', 'dairy': r'חלב|גבינ|יוגורט|שמנת', 'milk': r'חלב|הפוך|לאטה', 'eggs': r'ביצ|שקשוקה|חביתה', 'honey': r'דבש',
    'bread': r'לחם|פיתה|לאפה|חלה|באגט', 'pasta': r'פסטה|ספגטי|ניוקי', 'noodles': r'אטריות', 'pastry': r'מאפה|בורקס|קרואסון|עוגה|עוגיה', 'pork': r'חזיר',
    'alcohol': r'יין|בירה|ויסקי|וודקה', 'wine': r'יין', 'beer': r'בירה', 'prawns': r'שרימפס|חסילון', 'crab': r'סרטן', 'lobster': r'לובסטר',
    'seafood other than fish': r'פירות ים|שרימפס|חסילון|סרטן|לובסטר|קלמרי|תמנון'}


# A dish named by its FORM (a kebab, a patty, a burger, a roast, a steak, a sausage, a schnitzel, a shawarma) is as the customer's menu says: the ban on meat is lifted
# (main's rule, kept). It stays ONLY when the word right after the form word (a leading "ה" allowed) is a WHOLE word of a closed list of unambiguous materials:
# fish and fish names, vegan, vegetarian, soy, tofu, seitan, cauliflower, lentils ("קבב דגים", "קציצת דג", "ההמבורגר הטבעוני", "סטייק טונה"). A dish named
# after anything else ("המבורגר הדגל", "שווארמה צלחת חומוס", "קבב תבשיל עדשים", "סטייק רוטב פטריות") behaves exactly as on main, and a title that names an animal or a cut
# ("קבב דגים וכבש") is meat whatever else it says.
_FORM_WORDS = {'meat': r'קציצ|המבורגר|בורגר|שווארמה|קבב|צלי|סטייק|נקניק', 'poultry': r'שניצל'}
_ANIMAL_OR_CUT = re.compile(r'בקר|טלה|כבש|עגל|אנגוס|אסאדו|אנטריקוט|פרגית|כתף|עוף|הודו|בשר|כבד|צלע|אווז|ברווז|חזיר')
_CLOSED_MATERIAL = re.compile(r'דג|דגים|דגי|טונה|סלמון|לוקוס|לברק|דניס|אמנון|מושט|מוסר|בורי|בקלה|פורל|קרפיון|סרדין|הרינג|טבעוני|טבעונית|טבעוניים|טבעוניות|'
                              r'צמחוני|צמחונית|צמחוניים|צמחוניות|סויה|סוייה|טופו|סייטן|כרובית|עדשים')


def _made_of_another_material(thing: str, title: str) -> bool:
    """True when `title` names `thing` only by a form word ("קבב") and the very next word is a whole word of the closed list above: the dish is not made of
    `thing`, so being named by a form must not lift the ban. Never when the title names an animal or a cut of it, or the thing itself."""
    form = _FORM_WORDS.get(thing)
    if not form or _ANIMAL_OR_CUT.search(title):
        return False
    material = [w for w in NAMED_THING[thing].split('|') if w not in form.split('|')]
    if material and re.search('|'.join(material), title):
        return False
    words = title.replace(',', ' ').split()
    at = next((n for n, w in enumerate(words) if re.search(form, w)), None)
    if at is None or at + 1 >= len(words):
        return False
    after = words[at + 1]
    return bool(_CLOSED_MATERIAL.fullmatch(after) or _CLOSED_MATERIAL.fullmatch(after[1:] if after.startswith('ה') else after))


def item_exclusions(general: tuple, title: str, english: str = '') -> tuple:
    """What one dish's picture must not show: the site's general list, plus what the dish's own name says it is ("פסטה טבעונית"), less every thing the
    dish's name itself holds (an item named after a forbidden thing is not forbidden it: the customer's own menu says what the kitchen serves)."""
    out = set(general)
    for rx, things, negatable in DIETARY_RULES:
        if _affirmed(rx, title or '', negatable):
            out.update(things)
    low = f'{title or ""} {english or ""}'.lower()
    for thing in list(out):
        hebrew = NAMED_THING.get(thing)
        if (hebrew and re.search(hebrew, title or '') and not _made_of_another_material(thing, title or '')) or re.search(r'(?<![a-z])' + re.escape(thing.split(' ')[0]) + r'(?:s|es)?(?![a-z])', low):
            out.discard(thing)
    return tuple(sorted(out))


def item_prompt(business: str, item: str, exclusions: tuple = ()) -> str:
    never = f' The picture must not show any of: {", ".join(exclusions)}.' if exclusions else ''
    return (f'An original, natural photograph that illustrates "{item.rstrip(".")}" for the website of this business: {business.rstrip(".")}. '
            'One clear subject, natural light, a calm composition with room around it, no people\'s faces, no copyrighted logos or characters.'
            + never + ' ' + NEGATIVE)


# The palette categories whose price list is a menu of dishes (vertical_palettes): there a dish's picture comes before a service's (2026-12-25, the
# orchestrator relaying the owner: dishes first only for a food business, read from the route's palette category, never from a model call).
FOOD_CATEGORIES = ('restaurants', 'cafes', 'bakeries', 'delis', 'butcher', 'catering')


def menu_folds(palette_category) -> bool:
    """The owner's menu folds by group only for a food business (the orchestrator, 2026-12-25: the owner's words were about a restaurant's menu;
    a salon's or a lawyer's price list stays open). The small line that repeats a title is left out for every owner business all the same."""
    return palette_category in FOOD_CATEGORIES


def item_list(doc: dict, *, dishes_first: bool = False) -> list:
    """[(kind, place, title)] of the second pass, in the order of priority when there are more items than pictures (the owner, 2026-12-22): the
    services in the customer's order (up to MAX_SERVICE_PICTURES), then the dishes of the price list in the customer's order, then the process steps
    (the first STEP_ROLES). With `dishes_first` (a food business: FOOD_CATEGORIES, 2026-12-25) the dishes come before the services, in the SAME pool
    and the same caps. A service and a dish are one kind ('service': one pool of roles, a title that appears in both is one picture). A title is the
    item's real title (not a template); an item with none is left out."""
    sec = (doc or {}).get('sections') or {}

    def title(item, field):
        return (item.get(field) or '').strip() if isinstance(item, dict) else ''
    services, dishes = [], []
    for n, item in enumerate(((sec.get('services') or {}).get('items') or ())[:MAX_SERVICE_PICTURES]):
        if title(item, 'title'):
            services.append(('service', f'service{n + 1}', title(item, 'title')))
    for gi, group in enumerate((sec.get('pricelist') or {}).get('groups') or ()):
        for ii, item in enumerate((group.get('items') if isinstance(group, dict) else None) or ()):
            if title(item, 'name'):
                dishes.append(('service', f'dish{gi + 1}_{ii + 1}', title(item, 'name')))
    out = []
    for part in ((dishes, services) if dishes_first is True else (services, dishes)):
        out.extend(part)
    for n, item in enumerate(((sec.get('process') or {}).get('steps') or ())[:len(STEP_ROLES)]):
        if title(item, 'title'):
            out.append(('step', f'step{n + 1}', title(item, 'title')))
    return out


MAX_SERVICE_PICTURES = 24          # the services a content page can list (site_content.schema: ('services', 'items'): 2 to 24)
PLACE_RX = re.compile(r'(?:step|service)\d+|dish\d+_\d+')     # the places of the sheet's item pictures: step3, service12, dish2_5 (group 2, item 5 of the price list)
MAX_ITEM_TITLE = 80                # characters of an item title that reach the prompt
TITLE_REQUIREMENT = 'site-art-title'


def _clean_title(text) -> str:
    """No control character, one space between words, at most MAX_ITEM_TITLE characters: what is asked of the translator and the model."""
    t = ' '.join(''.join(c if c.isprintable() else ' ' for c in str(text or '')).split())
    return t[:MAX_ITEM_TITLE].rstrip()


def item_titles(raw, sheet) -> tuple[str, str]:
    """(the title as the page shows it, the title the prompt is made from). A @price:N reference is the customer's own price span in the first
    (the alt of the picture) and is left out of the second (a price is never asked of the model or the translator)."""
    from .site_content.render import _REF

    def span(m):
        try:
            price = sheet.price(m.group(0))
            return str(price['span']) if price else ''
        except Exception:  # noqa: BLE001 -- an unreadable reference is left out of the alt
            return ''
    text = str(raw or '')
    return _clean_title(_REF.sub(span, text)), _clean_title(_REF.sub('', text))


def title_digest(place: str, raw) -> str:
    """The identity of an item's title, per kind (steps and services): the cleaned text as written in the document."""
    kind = 'step' if str(place).startswith('step') else 'service'
    return hashlib.sha256((kind + '\0' + _clean_title(raw)).encode('utf-8')).hexdigest()


def title_key(project_id, build_id: str, role: str) -> str:
    from .artifact_keys import build_capability_artifact_key
    return build_capability_artifact_key(project_id=str(project_id or 'none'), build_id=build_id, requirement_id=f'{TITLE_REQUIREMENT}-{role}',
                                         filename=PRICE_FILENAME)


def record_title(store, project_id, build_id: str, role: str, digest: str) -> None:
    """Keep the title this role is paid for, before the request is sent. On the memory store a second write of the same digest is the same record
    and another digest refuses (KeyError, then the comparison below); the production artifact store overwrites instead of refusing, so a record can
    be replaced there. What keeps a paid picture off a wrong title is that a role with no readable record is neither matched nor free once it was
    paid (already_spent), not the write-once of the store."""
    key = title_key(project_id, build_id, role)
    try:
        store.put_bytes(key, digest.encode('ascii'))
    except KeyError:
        kept = recorded_title(store, project_id, build_id, role)
        if kept != digest:
            raise SiteArtError(f'{role} refused before any request: it is already bound to another title') from None


def recorded_title(store, project_id, build_id: str, role: str):
    """The digest kept for this role, or None when there is none or it cannot be read (_cached turns any read error into None). A paid role with
    no readable record is neither matched nor free: its picture is never placed."""
    if store is None:
        return None
    from .image_prompt import _cached
    text = _cached(store, title_key(project_id, build_id, role))
    return text.strip() if text else None


class ItemArt:
    """The second pass (PR3b): after the content document is written, one picture per process step and per service card, from the item's own
    title, asked through the same seam, the same `<build>:site-art:<role>` keys, the same caps and the same price record as the first pass.
    A picture belongs to its TITLE, not to its place: before a role is paid its title digest is kept (write-once), and every later run places a
    picture only on the item whose title has that digest (wherever the model put it), with the alt of the current title; a title that matches no
    picture takes a role that is free, or has none. Nothing a former run put in the sheet stays: each run places again. At most one role per
    item place is ever paid (at most MAX_SITE_IMAGES - len(ROLES) item pictures a build; it said 7 until 2026-12-25). The prompt is made from the cleaned title (no control characters, at most MAX_ITEM_TITLE
    characters, no price reference). Called by the site content engine (core.site_item_art) with the document and the fact sheet, before the copy
    is judged and rendered; a copy the check then rejects is written again and the pass is run again on the new titles. A repair round (the content
    repairer) writes new text and renders again without a new request: it calls replace(), which places again by title and asks for nothing. It puts each picture in
    the sheet (sheet.images['step2'], ['service1'], ...) and binds it like the hero (add_generated). It never raises: an item that gets no
    picture stays without one -- nothing is drawn in its place -- and the reason is in the build evidence (report failed / fallbacks, and a
    warning in the log). Only the hero fails a build. The item pictures are made after the asset plan's page-fit figure (core.image_fit) was
    computed and are NOT counted in it: each is one checked picture (see checked()), at most seven a build."""

    def __init__(self, engine, provider, *, build_id: str, translate, store, project_id, state: dict, report: dict, prompt: str,
                 clock=time.monotonic, budget: float | None = None, exclusions: tuple = (), workers: int | None = None):
        self.engine, self.provider, self.build_id, self.translate = engine, provider, build_id, translate
        self.store, self.project_id, self.state, self.report, self.prompt = store, project_id, state, report, prompt
        self.clock, self.budget, self.exclusions, self.workers = clock, budget, tuple(exclusions), max(1, int(ITEM_WORKERS if workers is None else workers))
        self.run_budget = STEP_BUDGET_SECONDS if budget is None else budget      # the budget of the run in progress (item_budget of its work when none was given)
        self.made: dict = {}                      # title digest -> the picture made for that title in this process (placed again, by its title, when the document is written again)
        self.local_titles: dict = {}              # role -> title digest, kept when there is no store

    dishes_first = False          # a food business (FOOD_CATEGORIES): the content engine says so on each call; a repair round keeps the last word

    def __call__(self, doc: dict, sheet, *, dishes_first: bool | None = None) -> None:
        if dishes_first is not None:
            self.dishes_first = dishes_first is True
        self._guarded(doc, sheet, ask=True)

    def _guarded(self, doc: dict, sheet, ask: bool) -> None:
        try:
            self._run(doc, sheet, ask)
        except Exception as exc:  # noqa: BLE001 -- the pass itself broke: every item stays without a picture, said once
            reason = f'{type(exc).__name__}: {str(exc)[:200]}'
            self.report.setdefault('failed', []).append({'role': 'items', 'reason': reason})
            self.report.setdefault('fallbacks', []).append({'role': 'items', 'kept': 'the items stay without pictures', 'reason': reason})
            _LOG.warning('SITE_ART_ITEMS_FAILED build=%s %s', self.build_id, reason)

    def _fail(self, role: str, reason: str, note: dict | None = None) -> None:
        rep = self.report
        rep.setdefault('failed', []).append({'role': role, 'reason': reason, **({'quote': note['quote']} if note and 'quote' in note else {})})
        rep.setdefault('fallbacks', []).append({'role': role, 'kept': FALLBACK.get(role, ITEM_FALLBACK), 'reason': reason})
        _LOG.warning('SITE_ART_ITEM_FAILED build=%s role=%s %s', self.build_id, role, reason)

    def _title_of(self, role: str):
        """The digest of the title this role was asked for (kept before the request), or None. A role with a digest is bound to that title for good."""
        if role in self.local_titles:
            return self.local_titles[role]
        return recorded_title(self.store, self.project_id, self.build_id, role)

    def _bind_title(self, role: str, digest: str) -> None:
        """Keep, before the request is sent, which title this role is paid for (write-once). Without a store the process keeps it."""
        if self.store is not None:
            record_title(self.store, self.project_id, self.build_id, role, digest)
        self.local_titles[role] = digest

    def replace(self, doc: dict, sheet) -> None:
        """Place again by title, asking for nothing: a picture already made or paid for goes next to its own title, any other item stays without one."""
        self._guarded(doc, sheet, ask=False)

    def _run(self, doc: dict, sheet, ask: bool = True) -> None:
        from .capability_executor import CapabilityOutcomeUnknown
        from .generated_images import GeneratedImage, add_generated, alt_text
        from .image_prompt import FILENAME, english_for
        from .artifact_keys import build_capability_artifact_key
        st, started = self.state, self.clock()
        spend = st['spend']
        spend['record'] = price_recorder(self.store, self.project_id, self.build_id, asker_of(self.provider))
        for place in [k for k in list(sheet.images) if PLACE_RX.fullmatch(k)]:
            sheet.images.pop(place, None)               # nothing a run before this one put in the sheet stays: a picture is placed again, by its title, or not at all
        groups: dict = {}                               # title digest -> ONE picture: its kind, every place that shows it (a service and a dish of one name share it), what each place shows
        for kind, place, raw in item_list(doc, dishes_first=self.dishes_first):
            shown, prompt_title = item_titles(raw, sheet)
            if prompt_title:
                g = groups.setdefault(title_digest(place, raw), {'kind': kind, 'places': [], 'shown': {}, 'title': prompt_title})
                g['places'].append(place)
                g['shown'][place] = shown
        self.run_budget = self.budget if self.budget is not None else item_budget(len(groups), self.workers)
        pools = {'step': STEP_ROLES, 'service': FEATURE_ROLES}
        kept = {r: self._title_of(r) for r in ITEM_ROLES}        # the title each role is bound to (one read of each)
        chosen, used = {}, set()
        for digest, g in groups.items():                # first: a picture already bound to this very title goes to its item, wherever the order put it
            for r in pools[g['kind']]:
                if r not in used and kept[r] == digest:
                    chosen[digest] = r
                    used.add(r)
                    break
        asked_seconds: list = []                        # the seconds of each request (phase B), for the timing record
        spent: dict = {}

        def free(r: str) -> bool:                       # no title kept and nothing paid: the role can take a new title (unreadable: not free, fail closed)
            if kept[r] is not None:
                return False
            if r not in spent:
                try:
                    spent[r] = already_spent(self.provider, idempotency_key(self.build_id, r))
                except Exception:  # noqa: BLE001 -- the store cannot be read: this role is not free
                    spent[r] = True
            return not spent[r]
        for digest, g in (groups.items() if ask else ()):   # then: a title with no picture takes a free role (its own position first, then the first free one)
            if digest in chosen:
                continue
            pool = pools[g['kind']]
            m = re.fullmatch(r'(?:step|service)(\d+)', g['places'][0])
            for r in ((pool[int(m.group(1)) - 1],) if m and int(m.group(1)) <= len(pool) else ()) + pool:
                if r not in used and free(r):
                    chosen[digest] = r
                    used.add(r)
                    break
        jobs, planned, planned_usd = [], 0, Decimal('0')    # phase A, one after the other: what each title needs (cheap decisions, the translation, the title record); no picture is asked yet
        for digest, g in groups.items():
            role, place, prompt_title = chosen.get(digest), g['places'][0], g['title']
            purpose = STEP_PURPOSE if g['kind'] == 'step' else SERVICE_PURPOSE

            def put(entry: dict, g=g, purpose=purpose) -> None:      # every place of this title shows the picture, with the alt of its own text
                for p in g['places']:
                    sheet.images[p] = {**entry, 'alt': alt_text(self.prompt, purpose, subject=g['shown'][p])}
            if role is None:
                if ask:                                   # (recorded under the item's own place: a limit of the report, said in the PR)
                    self._fail(place, f'{place}: no picture is free for this title: every role of its kind is bound to another title, or was paid for another; the item stays without one')
                continue
            if digest in self.made:
                put(self.made[digest])
                continue
            note = {'role': role}
            bound = self._title_of(role) == digest
            try:
                paid = st['unavailable'] is None and stored_handle(self.provider, idempotency_key(self.build_id, role)) is not None
            except Exception as exc:  # noqa: BLE001 -- the store cannot be read: nothing is asked for this item
                self._fail(role, f'the stored picture could not be read: {type(exc).__name__}: {str(exc)[:160]}')
                continue
            if not paid and not ask:
                continue                                  # a repair round buys nothing
            if not paid:
                if st['stop'] is None and self.clock() - started >= self.run_budget:
                    st['stop'] = f'the step used its {self.run_budget:.0f} s budget before this picture was asked'
                if st['stop'] is not None:
                    self._fail(role, st['stop'])
                    continue
                price = spend.get('price')                   # the caps are looked at BEFORE the translation is paid for (ask() checks them again with the quote); the
                fresh = role not in spend.get('earlier_roles', ())      # pictures of this pass that are already planned count as if they had been asked
                if used_images(spend) + planned >= MAX_SITE_IMAGES or (fresh and price is not None
                                                                   and not build_cap_allows(spend['earlier'], spend['quoted'] + planned_usd, price)):
                    self._fail(role, 'refused before any request: this picture would pass a cap of the build (the count, or the 3 USD of the build with the planner pictures)')
                    continue
            try:
                key = build_capability_artifact_key(project_id=str(self.project_id or 'none'), build_id=self.build_id,
                                                    requirement_id=f'{ITEM_SUBJECT_REQUIREMENT}-{role}-{digest[:12]}', filename=FILENAME)
                english = english_for({'subject': prompt_title}, translate=self.translate, store=self.store, key=key)
                if not bound:
                    self._bind_title(role, digest)             # this role is paid for this title from here on, kept before the request is sent
            except Exception as exc:  # noqa: BLE001 -- recorded with its reason; the item stays without a picture and the build goes on
                self._fail(role, f'{type(exc).__name__}: {str(exc)[:200]}', note)
                continue
            if not paid and fresh:
                planned += 1
                planned_usd += price if price is not None else MAX_IMAGE_USD
            jobs.append({'digest': digest, 'g': g, 'role': role, 'place': place, 'purpose': purpose, 'english': english, 'note': note, 'paid': paid, 'put': put})

        def fetch(job: dict):                           # phase B, ITEM_WORKERS at a time: the request, the poll and the check of one picture (the caps are one lock inside ask())
            role = job['role']
            if not job['paid']:
                if st['stop'] is None and self.clock() - started >= self.run_budget:
                    st['stop'] = f'the step used its {self.run_budget:.0f} s budget before this picture was asked'
                if st['stop'] is not None:
                    return ('stopped', st['stop'])
            began = self.clock()
            try:
                data, mime = ask_retrying(self.provider, build_id=self.build_id, role=role, purpose=job['purpose'],
                                          prompt=item_prompt(st['english'], job['english'], exclusions=item_exclusions(self.exclusions, job['g']['title'], job['english'])),
                                          ratio='4:3', spend=spend,
                                          note=job['note'])
                got = ('ok', _checked_noted(job['note'], data, mime, role=role, place='story'))
                with SPEND_LOCK:
                    st['unknown_in_a_row'] = 0              # a picture that came back: the failures in a row start again
                asked_seconds.append(round(self.clock() - began, 1))
                return got
            except Exception as exc:  # noqa: BLE001 -- handed to phase C, which records it with its reason
                asked_seconds.append(round(self.clock() - began, 1))
                with SPEND_LOCK:
                    if isinstance(exc, CapabilityOutcomeUnknown):
                        st['unknown_in_a_row'] = st.get('unknown_in_a_row', 0) + 1
                        if st['unknown_in_a_row'] >= ITEM_UNKNOWN_STOP and st['stop'] is None:
                            st['stop'] = (f'{st["unknown_in_a_row"]} pictures in a row ended with an unknown outcome (the last: {role}); no further picture is asked '
                                          f'in this build')     # at once: what has not begun is not asked
                return ('error', exc)
        phase_a_done = self.clock()
        if len(jobs) > 1 and self.workers > 1:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=self.workers) as pool:
                results = list(pool.map(fetch, jobs))
        else:
            results = [fetch(j) for j in jobs]
        for job, (state, value) in zip(jobs, results):  # phase C, in the order of priority: the pictures are bound to the build and placed, the failures written down
            g, role, place, purpose, note = job['g'], job['role'], job['place'], job['purpose'], job['note']
            if state == 'stopped':
                self._fail(role, value)
                continue
            if state == 'error':
                self._fail(role, f'{type(value).__name__}: {str(value)[:200]}', note)
                continue
            try:
                data, mime, w, h = value
                index = 1 + max((getattr(i, 'index', 0) for i in getattr(getattr(self.engine, 'core', self.engine), 'generated_images', None) or ()),
                                default=0)
                image = GeneratedImage(index=index, requirement_id=f'site-art-{role}', purpose=purpose, mime=mime, width=w, height=h,
                                       sha256=hashlib.sha256(data).hexdigest(), alt=alt_text(self.prompt, purpose, subject=g['shown'][place]), data=data)
                add_generated(self.engine, [image], self.prompt)
            except Exception as exc:  # noqa: BLE001 -- recorded with its reason; the item stays without a picture and the build goes on
                self._fail(role, f'{type(exc).__name__}: {str(exc)[:200]}', note)
                continue
            entry = {'src': image.marker, **({'width': w} if w else {}), **({'height': h} if h else {})}
            self.made[job['digest']] = entry
            job['put'](entry)
            self.report.setdefault('images', []).append({**note, 'place': place, **({'places': list(g['places'])} if len(g['places']) > 1 else {}),
                                                         'sha256': image.sha256, 'bytes': len(data)})
            self.report.setdefault('items', []).append({'role': role, 'place': place, 'marker': image.marker, 'file': image.uri})
        phase_b_done = self.clock()
        timing = {'budget_seconds': round(self.run_budget, 1), 'workers': self.workers, 'pictures_asked': len(asked_seconds),
                  'prepare_seconds': round(phase_a_done - started, 1), 'requests_seconds': round(phase_b_done - phase_a_done, 1),
                  'total_seconds': round(phase_b_done - started, 1), 'each_request_seconds': sorted(asked_seconds)}
        self.report['timing'] = timing                  # the owner's first real build gives the number the plan was made without (the evidence carries `site_art`)
        _LOG.info('SITE_ART_TIMING build=%s items=%d %s', self.build_id, len(groups), timing)
        drawn = sum(1 for g in groups.values() for p in g['places'] if p in sheet.images)
        total = sum(len(g['places']) for g in groups.values())
        self.report['items_summary'] = {'items': total, 'pictures': len(groups), 'drawn': drawn,
                                        'not_drawn': [p for g in groups.values() for p in g['places'] if p not in sheet.images]}
        spend_now = spend['earlier'] + spend['quoted']
        planner = self.report.get('planner')
        known = planner is not None and planner.get('read', True) is not False        # the planner's spend was read: the bound is a number
        self.report['cost'] = {**(self.report.get('cost') or {}), 'quoted_usd': str(spend['quoted']) if spend['quoted'] else '0',
                               'calls': spend['calls'],
                               'build_upper_bound_usd': ((str(spend_now) if spend_now else '0') if known else 'unknown')}

def install(engine, *, request: dict, prompt: str, build_id: str, translate, provider_factory, planner_spend, env=None, store=None,
            clock=time.monotonic, classify=None) -> str:
    """The worker's one call, before the asset plan (a4.install) so a generated hero is placed like any other. Returns the build prompt (with the
    hero's line when a hero was made). For any account but the owner's, or with the flag off, nothing happens and no provider is built."""
    if not site_art_enabled(request.get('user_id'), env):
        return prompt
    core = getattr(engine, 'core', engine)
    from .game_kit.builder import is_game_build
    if is_engine_build(core) and not is_game_build(request):
        # The website engine (docs/design/site-engine.md): NOTHING is asked here. The art director's brief holds the picture plan, and the
        # pictures are made from it between the brief and the writer (EngineArt.make, called by crew_stage).
        core.site_art = {'engine': True, 'skipped': [], 'failed': [], 'images': [], 'fallbacks': []}
        core.site_engine_art = EngineArt(engine, provider_factory=provider_factory, build_id=build_id, store=store,
                                         project_id=request.get('public_project_id'), prompt=prompt, planner_spend=planner_spend, report=core.site_art, clock=clock)
        from .a4 import install_asset_check
        install_asset_check(engine)
        return f'{prompt}\n\n{OWNER_RULE}'
    if is_game_build(request) or not is_site(request.get('prompt') or prompt):
        core.site_art = {'skipped': [{'role': r, 'reason': 'not a website or landing page'} for r in ROLES]}
        return prompt
    try:
        needs = needs_for(core, prompt=prompt)
    except Exception as exc:  # noqa: BLE001 -- what the site lacks could not be read: nothing is asked, today's result stays
        reason = f'{type(exc).__name__}: {str(exc)[:200]}'
        core.site_art = {'skipped': [], 'failed': [], 'images': [],
                         'fallbacks': [{'role': r, 'kept': FALLBACK[r], 'reason': 'what the site lacks could not be read: ' + reason} for r in ROLES]}
        _LOG.warning('SITE_ART_FALLBACK build=%s %s', build_id, reason)
        return prompt
    if getattr(core, 'only_delivering', None) is True:
        needs.no_new = 'the pictures of this build are decided (it is only being delivered, or it continues a saved build): no picture is asked for'
    provider, unavailable = None, None
    if any((needs.hero, needs.symbol, needs.share, needs.story, needs.items)):
        try:
            provider = provider_factory()
            if provider is None:
                raise SiteArtError('no image provider is configured')
        except Exception as exc:  # noqa: BLE001 -- not configured: every needed role keeps the code-drawn result, said with the reason
            provider, unavailable = None, f'{type(exc).__name__}: {str(exc)[:200]}'
            _LOG.warning('SITE_ART_FALLBACK build=%s %s', build_id, unavailable)
    made = generate(provider, build_id=build_id, prompt=prompt, needs=needs, translate=translate, planner_spend=planner_spend, store=store,
                    project_id=request.get('public_project_id'), clock=clock, unavailable=unavailable, classify=classify)
    core.site_art = made['report']
    if made['files']:
        core.repository_transform = SiteArtTransform(getattr(core, 'repository_transform', None), made['files'],
                                                     kit_og=getattr(core, 'logo_kit_files', None) is not None)
        made['report']['files'] = sorted(made['files'])
    if made.get('symbol') is not None:              # the header's logo beside the name (2026-12-25): only when no kit, upload or plan icon (needs_for); bound before the hero and the story
        logo, why = header_symbol(made['symbol'])
        if logo is None:
            made['report']['header_logo'] = {'used': False, 'reason': why}
        else:
            from .generated_images import GeneratedImage, add_generated
            index = 1 + max((getattr(i, 'index', 0) for i in getattr(core, 'generated_images', None) or ()), default=0)
            side = _open(logo).width                       # square: header_symbol makes it so
            mark = GeneratedImage(index=index, requirement_id='site-art-header-logo', purpose=HEADER_SYMBOL_PURPOSE, mime='image/png',
                                  width=side, height=side, sha256=hashlib.sha256(logo).hexdigest(),
                                  alt='', data=logo)            # decorative: the business name is the text beside it
            prompt = add_generated(engine, [mark], prompt)
            made['report']['header_logo'] = {'used': True, 'marker': mark.marker, 'file': mark.uri}
    if made['hero'] is not None:
        from .generated_images import GeneratedImage, add_generated, alt_text
        data, mime, w, h = made['hero']
        index = 1 + max((getattr(i, 'index', 0) for i in getattr(core, 'generated_images', None) or ()), default=0)
        hero = GeneratedImage(index=index, requirement_id=HERO_REQUIREMENT, purpose=HERO_PURPOSE, mime=mime, width=w, height=h,
                              sha256=hashlib.sha256(data).hexdigest(), alt=alt_text(prompt, HERO_PURPOSE, subject=subject_of(prompt)), data=data)
        prompt = add_generated(engine, [hero], prompt)
        made['report']['hero'] = {'marker': hero.marker, 'file': hero.uri}
    if made['story'] is not None:
        from .generated_images import GeneratedImage, add_generated, alt_text
        data, mime, w, h = made['story']
        index = 1 + max((getattr(i, 'index', 0) for i in getattr(core, 'generated_images', None) or ()), default=0)
        story = GeneratedImage(index=index, requirement_id=STORY_REQUIREMENT, purpose=STORY_PURPOSE, mime=mime, width=w, height=h,
                               sha256=hashlib.sha256(data).hexdigest(), alt=alt_text(prompt, STORY_PURPOSE, subject=subject_of(prompt)), data=data)
        prompt = add_generated(engine, [story], prompt)
        made['report']['story'] = {'marker': story.marker, 'file': story.uri}
    if not needs.items:
        made['report']['skipped'].append({'role': 'items', 'reason': 'the customer asked for no pictures'})
    elif made.get('second') is not None and made['second']['kind'] == 'generic':
        # 2026-12-22 (the owner, relayed): a business no type could name safely is no reason to draw nothing for its services and dishes: the item's own
        # title is what the picture shows, and the business line is the generic one. The hero, the share scene and the symbol still need a type.
        made['report']['items_subject'] = 'generic: the business type could not be named safely; each picture shows only the item named by the customer'
    if needs.items and provider is not None and made.get('second') is not None:
        core.site_item_art = ItemArt(engine, provider, build_id=build_id, translate=translate, store=store, project_id=request.get('public_project_id'),
                                     state=made['second'], report=made['report'], prompt=prompt, clock=clock,
                                     exclusions=dietary_exclusions(prompt))
    _LOG.info('SITE_ART build=%s images=%d failed=%d files=%d', build_id, len(made['report'].get('images', ())),
              len(made['report'].get('failed', ())), len(made['files']))
    if needs.hero and made['hero'] is None:
        why = next((f['reason'] for f in made['report']['fallbacks'] if f['role'] == 'hero'), 'no reason recorded')
        if why != NO_TYPE:          # a business no type could name safely is not asked for a hero at all (said in the report); anything else stops the build
            made['report']['hero_failed'] = why
            raise SiteArtHeroFailed(f'the hero picture of the site could not be made: {why}')
    return prompt + '\n\n' + OWNER_RULE
