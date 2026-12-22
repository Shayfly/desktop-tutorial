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
STEP_ROLES = tuple(f'step{n}' for n in range(1, 4))
FEATURE_ROLES = tuple(f'feature{n}' for n in range(1, 5))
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
# cost and that sum counts as earlier spend. The picture COUNT of 30 stays on this module's own pictures; the planner's count is only reported.
MAX_SITE_IMAGES = 30
PLANNER_SOURCE = 'capability_repository.requirements: image requirements of this build, any status but PLANNED/QUOTED/BLOCKED/SKIPPED/NOT_CONFIGURED; cost = actual, else maximum, else the picture cap'
# Spend caps on the provider's own quote, checked BEFORE each request (fail closed: an unpriced quote is refused). The owner, 2026-12-21: up to 3 USD a
# build and up to 0.35 USD a picture, his account only (this whole module is). They replace 0.50 / 0.125 (0.16 before the story role). Nothing here
# assumes N x picture cap <= build cap any more (30 x 0.35 = 10.5): the build cap is a RUNNING TOTAL, `build_cap_allows`, checked before every
# request that would be paid (what earlier attempts may have paid, at the picture cap, plus what this attempt quoted, plus this quote), so a role whose
# request would cross it is refused before any request: the hero's refusal stops the build, another role's refusal is recorded as a fallback and the
# build goes on. A quote over the picture cap is refused, never trimmed. The worker's configured price is 0.0336 a picture
# (OMNI_GOOGLE_IMAGE_MAXIMUM_USD, infra/worker-host/write-env.sh): this module asks at most ROLES (4) pictures, so 4 x 0.0336 = 0.1344 USD a build at most
# (the worst case of this module; the 30 pictures and 3 USD are ceilings no real path reaches today); the tests use 0.12.
MAX_IMAGE_USD, MAX_BUILD_USD = Decimal('0.35'), Decimal('3.00')


def build_cap_allows(earlier: Decimal, quoted: Decimal, price: Decimal) -> bool:
    """May one more paid request of this `price` be sent: the spend so far of this build (`earlier` attempts at the picture cap, `quoted` this
    attempt) plus the price stays within MAX_BUILD_USD. The only thing the build cap rests on."""
    return earlier + quoted + price <= MAX_BUILD_USD
# A wall-clock budget for the whole step (review of 52651b99: three slow calls took about 588 s). No role is started once it is spent, and none after
# the first call whose outcome is unknown; the worst case is the budget plus one call already under way.
STEP_BUDGET_SECONDS = 180.0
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
    **{r: 'the service card stays without a picture (nothing is drawn in its place)' for r in FEATURE_ROLES},
}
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


def price_key(project_id, build_id: str, role: str) -> str:
    from .artifact_keys import build_capability_artifact_key
    return build_capability_artifact_key(project_id=str(project_id or 'none'), build_id=build_id, requirement_id=f'{PRICE_REQUIREMENT}-{role}',
                                         filename=PRICE_FILENAME)


def price_recorder(store, project_id, build_id: str):
    """record(role, price): keep the quote of one picture in the durable store, written before the request is sent. Write-once: a second write of
    the same price is the same record (a re-queued attempt); a different price for the same key refuses (fail closed, the sum would be wrong).
    That refusal is the behaviour of the memory store (put_bytes raises KeyError for a key that exists); the production artifact store overwrites
    the object instead and does not refuse. No store (tests, a build without one): None, and the sum falls back to the picture cap per role."""
    if store is None:
        return None

    def record(role: str, price: Decimal) -> None:
        key = price_key(project_id, build_id, role)
        try:
            store.put_bytes(key, str(price).encode('ascii'))
        except KeyError:
            kept = recorded_price(store, project_id, build_id, role)
            if kept != price:
                raise SiteArtError(f'{role} refused before any request: its price record says {kept}, this quote says {price}') from None
    return record


def recorded_price(store, project_id, build_id: str, role: str) -> Decimal | None:
    """The price kept for this role, or None when no record exists, the store has none, or the record cannot be read (_cached turns any read error
    into None): the caller then counts the picture cap, the larger and so the safe number. A record that reads but is not a number in range raises."""
    from .image_prompt import _cached
    text = _cached(store, price_key(project_id, build_id, role))
    if text is None:
        return None
    price = Decimal(text.strip())
    if not price.is_finite() or price < 0 or price > MAX_IMAGE_USD:
        raise SiteArtError(f'{role}: the kept price {text[:20]!r} is not a number between 0 and {MAX_IMAGE_USD}')
    return price


def earlier_spend(provider, store, project_id, build_id: str, roles) -> tuple[set, Decimal]:
    """(the roles an earlier attempt paid or may have paid, the sum of their kept prices). A paid role with no readable record counts at the
    picture cap (the most one picture can cost): the sum is never below what was spent."""
    paid, total = set(), Decimal('0')
    for role in roles:
        if not already_spent(provider, idempotency_key(build_id, role)):
            continue
        paid.add(role)
        try:
            kept = recorded_price(store, project_id, build_id, role) if store is not None else None
        except Exception:  # noqa: BLE001 -- unreadable record: the safe upper bound
            kept = None
        total += kept if kept is not None else MAX_IMAGE_USD
    return paid, total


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


def ask(provider, *, build_id: str, role: str, purpose: str, prompt: str, ratio: str, spend: dict, note: dict) -> tuple[bytes, str]:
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
    if spend['calls'] >= MAX_SITE_IMAGES:
        raise SiteArtError(f'{role} refused before any request: {spend["calls"]} of {MAX_SITE_IMAGES} site pictures of this build are used')
    req = CapabilityRequirement(id=f'site-art-{role}', key=IMAGE_CAPABILITY, purpose=purpose, required=False,
                                constraints={'prompt': prompt, 'aspect_ratio': ratio})
    price = quoted_price(provider, req, role=role, note=note)
    if price > MAX_IMAGE_USD:
        raise SiteArtError(f'{role} refused before any request: its quote {price} USD is over the {MAX_IMAGE_USD} USD cap of one picture')
    fresh = role not in spend.get('earlier_roles', ())  # a role an earlier attempt paid (or may have paid) is already in `earlier`
    if fresh and not build_cap_allows(spend['earlier'], spend['quoted'], price):
        raise SiteArtError(f'{role} refused before any request: {spend["earlier"] + spend["quoted"]} USD of this build so far (earlier attempts '
                           f'and the planner pictures included) plus {price} is over the {MAX_BUILD_USD} USD cap of the pictures of one build')
    note['source'] = 'provider'
    if fresh and spend.get('record') is not None:
        spend['record'](role, price)                 # the price this request may cost is kept BEFORE it is sent: a later attempt sums what was
                                                     # really quoted, not the picture cap per role; a record that cannot be kept sends nothing
    if fresh:
        spend['quoted'] += price                     # counted BEFORE the request (fail closed): a request that was sent, paid and then failed
        spend['calls'] += 1                          # on a later write stays counted, so the caps can never be crossed
    try:
        handle = provider.submit(req, idempotency_key=key)
    except Exception as exc:
        try:
            refund = refused_before_sending(exc)
        except Exception:  # noqa: BLE001 -- the classification itself failed: the request stays counted (fail closed)
            refund = False
        if refund and fresh:                         # only a closed list of refusals that send nothing gives the count back
            spend['quoted'] -= price
            spend['calls'] -= 1
            note['sent'] = False
        raise
    return _collected(provider, handle, role)


def ask_retrying(provider, *, role: str, **kw) -> tuple[bytes, str]:
    """ask(), and for the hero ONE more try (HERO_RETRIES) when the provider failed it definitely and before anything was paid: that is the one error
    ask() gives the count back for (refused_before_sending: type CapabilityProviderFailure exactly), so the retry is the same key at no second cost.
    A picture that came back and was paid for (unknown outcome, a bad picture, a failed poll) is never asked again."""
    tries = 1 + (HERO_RETRIES if role == 'hero' else ITEM_RETRIES if role in ITEM_ROLES else 0)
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


def checked(data: bytes, mime: str, *, role: str, place: str) -> tuple[bytes, str, int, int]:
    """The picture as the page carries it: re-encoded without metadata within MAX_IMAGE_BYTES (web_rendition), then game_kit.art.check_image."""
    from .game_kit.art import check_image
    from .web_rendition import RenditionError, rendition
    if mime not in ('image/png', 'image/jpeg', 'image/webp'):
        raise SiteArtError(f'{role}: a picture of type {mime!r} cannot be carried')
    try:
        r = rendition(data, mime, place=place, max_bytes=MAX_IMAGE_BYTES, label=f'site-art-{role}')
    except (RenditionError, ValueError, OSError) as exc:
        raise SiteArtError(f'{role} is not an image that can be used: {type(exc).__name__}') from exc
    if r.get('over_budget'):
        raise SiteArtError(f'{role} is {r["bytes"]} bytes after fitting; at most {MAX_IMAGE_BYTES}')
    why = check_image('background', r['data'], r['mime'])
    if why:
        raise SiteArtError(f'{role} failed check_image: {why}')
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


def _story_taken(core, prompt: str) -> bool:
    """Does the "our story" section already have a picture: an upload the customer placed there, or an Unsplash photo they chose for it."""
    from . import photo_picker as PP
    if any(getattr(i, 'place', None) == 'story' for i in getattr(core, 'uploaded_images', None) or ()):
        return True
    return 'story' in PP.picks_from_prompt(prompt)


def needs_for(core, *, prompt: str) -> Needs:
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
    out = {'hero': None, 'story': None, 'files': {}, 'report': rep, 'second': None}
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
    if stop is None and (wanted or needs.items) and kind != 'generic':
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
            spend['earlier_roles'], spend['earlier'] = earlier_spend(provider, store, project_id, build_id, ALL_ROLES)
            spend['earlier'] += planner_usd
            spend['record'] = price_recorder(store, project_id, build_id)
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
            if stop is None and clock() - started >= budget:
                stop = f'the step used its {budget:.0f} s budget before this picture was asked'
            if stop is not None:
                rep['fallbacks'].append({'role': role, 'kept': FALLBACK[role], 'reason': stop})
                continue
            if kind == 'generic':                    # no business named safely: no hero, no share, and no symbol (a generic mark says nothing)
                rep['fallbacks'].append({'role': role, 'kept': FALLBACK[role], 'reason': NO_TYPE})
                continue
        try:
            data, mime = ask_retrying(provider, build_id=build_id, role=role, purpose=purpose, prompt=make(english), ratio=ratio, spend=spend, note=note)
            data, mime, w, h = checked(data, mime, role=role, place=place)
            if role == 'hero':
                out['hero'] = (data, mime, w, h)
            elif role == 'story':
                out['story'] = (data, mime, w, h)
            elif role == 'symbol':
                symbol_png = _png_of(data)
                out['files'].update({p: (b, 'image/png') for p, b in icons_from_symbol(symbol_png).items()})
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


def item_prompt(business: str, item: str) -> str:
    return (f'An original, natural photograph that illustrates "{item.rstrip(".")}" for the website of this business: {business.rstrip(".")}. '
            'One clear subject, natural light, a calm composition with room around it, no people\'s faces, no copyrighted logos or characters. ' + NEGATIVE)


def item_list(doc: dict) -> list:
    """[(role, place, title)] of the second pass: the first STEP_ROLES of the process and the first FEATURE_ROLES of the services, as the
    document wrote them. A title is the item's real title (not a template); an item with none is left out."""
    sec = (doc or {}).get('sections') or {}
    out = []
    for roles, key, field, place in ((STEP_ROLES, 'process', 'steps', 'step'), (FEATURE_ROLES, 'services', 'items', 'service')):
        for n, item in enumerate(((sec.get(key) or {}).get(field) or ())[:len(roles)]):
            title = (item.get('title') or '').strip() if isinstance(item, dict) else ''
            if title:
                out.append((roles[n], f'{place}{n + 1}', title))
    return out


ITEM_PLACES = tuple(f'step{n}' for n in range(1, 4)) + tuple(f'service{n}' for n in range(1, 5))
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
    item place is ever paid (7 item pictures a build). The prompt is made from the cleaned title (no control characters, at most MAX_ITEM_TITLE
    characters, no price reference). Called by the site content engine (core.site_item_art) with the document and the fact sheet, before the copy
    is judged and rendered; a copy the check then rejects is written again and the pass is run again on the new titles. A repair round (the content
    repairer) writes new text and renders again without a new request: it calls replace(), which places again by title and asks for nothing. It puts each picture in
    the sheet (sheet.images['step2'], ['service1'], ...) and binds it like the hero (add_generated). It never raises: an item that gets no
    picture stays without one -- nothing is drawn in its place -- and the reason is in the build evidence (report failed / fallbacks, and a
    warning in the log). Only the hero fails a build. The item pictures are made after the asset plan's page-fit figure (core.image_fit) was
    computed and are NOT counted in it: each is one checked picture (see checked()), at most seven a build."""

    def __init__(self, engine, provider, *, build_id: str, translate, store, project_id, state: dict, report: dict, prompt: str,
                 clock=time.monotonic, budget: float = STEP_BUDGET_SECONDS):
        self.engine, self.provider, self.build_id, self.translate = engine, provider, build_id, translate
        self.store, self.project_id, self.state, self.report, self.prompt = store, project_id, state, report, prompt
        self.clock, self.budget = clock, budget
        self.made: dict = {}                      # title digest -> the picture made for that title in this process (placed again, by its title, when the document is written again)
        self.local_titles: dict = {}              # role -> title digest, kept when there is no store

    def __call__(self, doc: dict, sheet) -> None:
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
        rep.setdefault('fallbacks', []).append({'role': role, 'kept': FALLBACK[role], 'reason': reason})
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
        spend['record'] = price_recorder(self.store, self.project_id, self.build_id)
        for place in ITEM_PLACES:
            sheet.images.pop(place, None)               # nothing a run before this one put in the sheet stays: a picture is placed again, by its title, or not at all
        items = []                                      # (place, kind roles, digest, the title the page shows, the title the prompt uses)
        for role, place, raw in item_list(doc):
            shown, prompt_title = item_titles(raw, sheet)
            if prompt_title:
                items.append((place, STEP_ROLES if role in STEP_ROLES else FEATURE_ROLES, title_digest(place, raw), shown, prompt_title))
        chosen, used = {}, set()
        for n, (place, roles, digest, _shown, _title) in enumerate(items):      # first: a picture already bound to this very title goes to its item, wherever the order put it
            for r in roles:
                if r not in used and self._title_of(r) == digest:
                    chosen[n] = r
                    used.add(r)
                    break
        for n, (place, roles, digest, _shown, _title) in enumerate(items):      # then: a title with no picture takes a role that is free (no title kept, nothing paid)
            if n in chosen or not ask:
                continue
            first = roles[int(place[len(place.rstrip('0123456789')):]) - 1]
            for r in (first,) + tuple(x for x in roles if x != first):
                try:
                    free = r not in used and self._title_of(r) is None and not already_spent(self.provider, idempotency_key(self.build_id, r))
                except Exception:  # noqa: BLE001 -- the store cannot be read: this role is not free (fail closed)
                    free = False
                if free:
                    chosen[n] = r
                    used.add(r)
                    break
        for n, (place, roles, digest, shown, prompt_title) in enumerate(items):
            role = chosen.get(n)
            if role is None:
                if ask:                                   # (recorded under the role of the item's own place: a limit of the report, said in the PR)
                    self._fail(roles[int(place[len(place.rstrip('0123456789')):]) - 1], f'{place}: no picture is free for this title: every role of its kind is bound to another title, or was paid for another; the item stays without one')
                continue
            if digest in self.made:
                sheet.images[place] = {**self.made[digest], 'alt': alt_text(self.prompt, SERVICE_PURPOSE if role in FEATURE_ROLES else STEP_PURPOSE, subject=shown)}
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
                if st['stop'] is None and self.clock() - started >= self.budget:
                    st['stop'] = f'the step used its {self.budget:.0f} s budget before this picture was asked'
                if st['stop'] is not None:
                    self._fail(role, st['stop'])
                    continue
                if st['kind'] == 'generic':
                    self._fail(role, NO_TYPE)
                    continue
                price = spend.get('price')                   # the caps are looked at BEFORE the translation is paid for (ask() checks them again with the quote)
                if spend['calls'] >= MAX_SITE_IMAGES or (role not in spend.get('earlier_roles', ()) and price is not None
                                                         and not build_cap_allows(spend['earlier'], spend['quoted'], price)):
                    self._fail(role, 'refused before any request: this picture would pass a cap of the build (the count, or the 3 USD of the build with the planner pictures)')
                    continue
            try:
                key = build_capability_artifact_key(project_id=str(self.project_id or 'none'), build_id=self.build_id,
                                                    requirement_id=f'{ITEM_SUBJECT_REQUIREMENT}-{role}-{digest[:12]}', filename=FILENAME)
                english = english_for({'subject': prompt_title}, translate=self.translate, store=self.store, key=key)
                purpose = STEP_PURPOSE if role in STEP_ROLES else SERVICE_PURPOSE
                if not bound:
                    self._bind_title(role, digest)             # this role is paid for this title from here on, kept before the request is sent
                data, mime = ask_retrying(self.provider, build_id=self.build_id, role=role, purpose=purpose,
                                          prompt=item_prompt(st['english'], english), ratio='4:3', spend=spend, note=note)
                data, mime, w, h = checked(data, mime, role=role, place='story')
                index = 1 + max((getattr(i, 'index', 0) for i in getattr(getattr(self.engine, 'core', self.engine), 'generated_images', None) or ()),
                                default=0)
                image = GeneratedImage(index=index, requirement_id=f'site-art-{role}', purpose=purpose, mime=mime, width=w, height=h,
                                       sha256=hashlib.sha256(data).hexdigest(), alt=alt_text(self.prompt, purpose, subject=shown), data=data)
                add_generated(self.engine, [image], self.prompt)
            except Exception as exc:  # noqa: BLE001 -- recorded with its reason; the item stays without a picture and the build goes on
                if isinstance(exc, CapabilityOutcomeUnknown):
                    st['stop'] = f'an earlier picture ended with an unknown outcome ({role}); no further picture is asked in this build'
                self._fail(role, f'{type(exc).__name__}: {str(exc)[:200]}', note)
                continue
            entry = {'src': image.marker, 'alt': image.alt, **({'width': w} if w else {}), **({'height': h} if h else {})}
            self.made[digest] = entry
            sheet.images[place] = dict(entry)
            self.report.setdefault('images', []).append({**note, 'place': place, 'sha256': image.sha256, 'bytes': len(data)})
            self.report.setdefault('items', []).append({'role': role, 'place': place, 'marker': image.marker, 'file': image.uri})
        spend_now = spend['earlier'] + spend['quoted']
        planner = self.report.get('planner')
        known = planner is not None and planner.get('read', True) is not False        # the planner's spend was read: the bound is a number
        self.report['cost'] = {**(self.report.get('cost') or {}), 'quoted_usd': str(spend['quoted']) if spend['quoted'] else '0',
                               'calls': spend['calls'],
                               'build_upper_bound_usd': ((str(spend_now) if spend_now else '0') if known else 'unknown')}

def install(engine, *, request: dict, prompt: str, build_id: str, translate, provider_factory, planner_spend, env=None, store=None,
            clock=time.monotonic, classify=None, video_open=None) -> str:
    """The worker's one call, before the asset plan (a4.install) so a generated hero is placed like any other. Returns the build prompt (with the
    hero's line when a hero was made). For any account but the owner's, or with the flag off, nothing happens and no provider is built."""
    if not site_art_enabled(request.get('user_id'), env):
        return prompt
    core = getattr(engine, 'core', engine)
    from .game_kit.builder import is_game_build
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
    video_wanted = False
    if video_open is not None:
        # OMNI_SITE_VIDEO=owner (site_video.py): read BEFORE the first picture is asked, so that a value the code does not know stops the build here and not after
        # the pictures were paid for. Owner's account only; any other account, or the flag off: no clip and no provider.
        from . import site_video
        video_wanted = site_video.site_video_enabled(request.get('user_id'), env)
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
    if video_wanted and made['hero'] is not None:
        # the hero picture, brought to life by Google, counted inside this build's one cap. Never raises: a clip that could not be made leaves the picture and
        # is said in core.site_video. `stop` is the picture step's own (an unknown outcome, the step's budget): after it no clip is asked either.
        from . import site_video
        planner, second = made['report'].get('planner') or {}, made.get('second') or {}
        made['files'].update(site_video.install(core, hero=made['hero'], spend=second.get('spend'), stop=second.get('stop'), studio_factory=video_open,
                                                build_id=build_id, planner_usd=(planner.get('usd') if planner.get('read', True) is not False else None), env=env))
        made['report']['video'] = core.site_video
    core.site_art = made['report']
    if made['files']:
        core.repository_transform = SiteArtTransform(getattr(core, 'repository_transform', None), made['files'],
                                                     kit_og=getattr(core, 'logo_kit_files', None) is not None)
        made['report']['files'] = sorted(made['files'])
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
        made['report']['skipped'].append({'role': 'items', 'reason': NO_TYPE})
    if needs.items and provider is not None and made.get('second') is not None and made['second']['kind'] != 'generic':
        core.site_item_art = ItemArt(engine, provider, build_id=build_id, translate=translate, store=store, project_id=request.get('public_project_id'),
                                     state=made['second'], report=made['report'], prompt=prompt, clock=clock)
    _LOG.info('SITE_ART build=%s images=%d failed=%d files=%d', build_id, len(made['report'].get('images', ())),
              len(made['report'].get('failed', ())), len(made['files']))
    if needs.hero and made['hero'] is None:
        why = next((f['reason'] for f in made['report']['fallbacks'] if f['role'] == 'hero'), 'no reason recorded')
        if why != NO_TYPE:          # a business no type could name safely is not asked for a hero at all (said in the report); anything else stops the build
            made['report']['hero_failed'] = why
            raise SiteArtHeroFailed(f'the hero picture of the site could not be made: {why}')
    return prompt + '\n\n' + OWNER_RULE
