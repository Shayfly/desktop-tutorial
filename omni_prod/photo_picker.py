"""The customer picks the photos of their site from Unsplash (the owner, 2026-11-30).

The terms, kept here and in omni_prod/providers/unsplash.py:
- THE CUSTOMER CHOOSES. The platform never picks a photo: `offer` returns candidates, `choose` records the one the
  customer's tap named, `generate` records the customer's explicit "make it for me" for a slot. Nothing in this module
  turns a search result into a choice, and an unanswered slot stays unanswered (it is asked again).
- CREDIT. A chosen photo carries its photographer's name and profile link and the photo's page; the page the build
  renders shows "Photo by <name> on Unsplash" with both links (section_library.footer).
- DOWNLOAD TRACKING. `choose` calls the download endpoint of the chosen photo before it records the choice.

A choice lives in the brief (`brief.assets['photos']`: no new table), so it is part of the fingerprint the customer's
approval binds to. The build reads it back from the approved prompt, where requirements_text writes one line per slot:

    Unsplash photo hero: {"id": ..., "src": ..., "alt": ..., "photographer": ..., ...}
    Photo for gallery: the customer chose to have it generated.

`picks_from_prompt` parses those lines and refuses a line whose address is not an Unsplash photo address or that has no
photographer: a photo without its credit is never shown.
"""
from __future__ import annotations

import json
import re
from html import escape
from urllib import parse

from .providers import unsplash as U

PLACES = ('hero', 'story', 'products', 'gallery')
LABEL = {'hero': ('התמונה הראשית בראש הדף', 'The main image at the top of the page'),
         'story': ('ליד הסיפור שלנו', 'Next to our story'), 'products': ('באזור המוצרים', 'In the products area'),
         'gallery': ('בגלריה', 'In the gallery')}
ORIENTATION = {'hero': 'landscape', 'story': 'landscape', 'products': 'squarish', 'gallery': 'landscape'}
LINE_PREFIX = 'Unsplash photo '
GENERATE_PREFIX = 'Photo for '
_PHOTO_LINE = re.compile(r'^Unsplash photo (hero|story|products|gallery): (\{.*\})\s*$', re.M)
_GENERATE_LINE = re.compile(r'^Photo for (hero|story|products|gallery): the customer chose to have it generated\.\s*$', re.M)
_NON_LATIN = re.compile(r'[^\x00-\x7f]')
MAX_QUERY = 100
SYSTEM = ('Translate the description below into 2 to 5 plain English words to search a stock-photo library for it: the '
          'subject first. Output only those words: no quotes, no labels, no explanations.')
STORED_KEYS = ('id', 'src', 'alt', 'width', 'height', 'photographer', 'photographer_url', 'photo_url')


def _limit():
    from .rate_limits import HOUR, Limit
    return Limit('unsplash_search_account', 15, HOUR, 'account',
                 'One customer sees nine candidates per slot a few times while choosing; 15 searches an hour per account '
                 'keeps one account from spending the 45 requests an hour the whole application has with Unsplash.')


SEARCH_PER_ACCOUNT = _limit()


class PickerError(ValueError):
    """The request cannot be recorded: said with a stable `code`, never repaired silently."""

    def __init__(self, code: str, message: str):
        super().__init__(f'{code}: {message}')
        self.code = code


def _photos(brief) -> dict:
    return brief.assets.setdefault('photos', {})


def slots_for(brief) -> list[str]:
    """The places this site needs a photo for: the main image of a website whose customer has not placed their own
    photo there, and the gallery when the request asks for several pictures."""
    from . import discovery as d
    from .a4 import pictures
    if not d.is_website(brief):
        return []
    slots = []
    if d.main_image(brief) is None:
        slots.append('hero')
    if pictures(brief.prompt)['asked'] > 1:
        slots.append('gallery')
    return slots


def query_source(brief, place: str) -> str:
    """The customer's own words for the photo: the clause of the request that describes it, else the request's start."""
    from .generated_images import describe
    return (describe(brief.prompt, 'hero') or ' '.join((brief.prompt or '').split())[:200]).strip()


def is_english(text: str) -> bool:
    return not _NON_LATIN.search(str(text or ''))


def gateway_translate(gateway, *, exact_cap: bool = False):
    """One short call through the platform's model gateway (its budget, kill switches and ledger apply). `exact_cap` asks
    the routed gateway for EXACTLY 30 output tokens (without it a catalog route may ask for the model's own maximum)."""
    extra = {'exact_cap': True} if exact_cap else {}

    def translate(text: str) -> str:
        try:
            return gateway.complete(system=SYSTEM, user=text, temperature=0.0, max_tokens=30, task='general', **extra)
        except Exception as exc:
            raise PickerError('translation_failed', f'the search words could not be translated ({type(exc).__name__})') from None
    return translate


def english_query(text: str, translate=None) -> str:
    """The search words in English. Text that is already Latin is used as typed; otherwise `translate` (one model call)
    must return plain English, or this raises: a search made from an untranslated Hebrew line finds nothing."""
    text = ' '.join(str(text or '').split())
    if not text:
        raise PickerError('no_query', 'there are no words to search for')
    if not _NON_LATIN.search(text):
        return text[:MAX_QUERY]
    if translate is None:
        raise PickerError('translation_unavailable', 'the search words are not English and no translation is available')
    english = ' '.join(str(translate(text) or '').split()).strip(' "\'.')
    if not english or _NON_LATIN.search(english):
        raise PickerError('translation_failed', 'the translation did not come back as plain English')
    return english[:MAX_QUERY]


def offer(client, brief, place: str, *, query: str | None = None, translate=None) -> dict:
    """The candidates for one slot (up to 9), for the customer to choose from. Chooses nothing, records nothing."""
    if place not in PLACES:
        raise PickerError('bad_place', f'place must be one of {PLACES}')
    words = english_query(query if query else query_source(brief, place), translate)
    photos = client.search(words, orientation=ORIENTATION[place], per_page=U.MAX_PER_PAGE)
    return {'place': place, 'query': words, 'chosen': None, 'candidates': photos}


def stored(photo: dict, alt: str) -> dict:
    """What the brief keeps of a photo: the hotlink, the credit and a non-empty alt. No key, no bytes."""
    alt = ' '.join(str(alt or photo.get('alt') or '').split())[:160] or f'Photo by {photo["photographer"]}'
    return {'id': photo['id'], 'src': photo['regular'], 'alt': alt, 'width': photo['width'], 'height': photo['height'],
            'photographer': photo['photographer'], 'photographer_url': photo['photographer_url'],
            'photo_url': photo['photo_url']}


def choose(client, brief, place: str, photo_id: str) -> dict:
    """The customer tapped `photo_id` for `place`. The photo is read back from Unsplash by id (the browser sends an id,
    never an address or a name), its download is tracked, and only then is the choice recorded in the brief."""
    if place not in PLACES:
        raise PickerError('bad_place', f'place must be one of {PLACES}')
    photo = client.photo(photo_id)
    client.track_download(photo)                      # a failure here records nothing: no choice without its tracking
    entry = stored(photo, query_source(brief, place))
    _photos(brief)[place] = {'status': 'chosen', **entry}
    return entry


def generate(brief, place: str) -> None:
    """The customer chose, in so many words, to have this slot generated instead (the image path that already exists)."""
    if place not in PLACES:
        raise PickerError('bad_place', f'place must be one of {PLACES}')
    _photos(brief)[place] = {'status': 'generate'}


def pending(brief) -> list[str]:
    """Slots still waiting for the customer's choice. Nothing is chosen for them."""
    decided = brief.assets.get('photos') or {}
    return [p for p in slots_for(brief) if p not in decided]


def chosen(brief) -> dict:
    return {p: v for p, v in (brief.assets.get('photos') or {}).items() if v.get('status') == 'chosen'}


def view(brief, lang: str = 'he') -> dict | None:
    """The card the conversation carries: which slots wait for a choice and what was chosen. None for a brief that
    needs no photo. Carries no candidates (the browser asks the search route) and no key."""
    slots = slots_for(brief)
    decided = brief.assets.get('photos') or {}
    if not slots and not decided:
        return None
    he = lang != 'en'
    return {'slots': [{'place': p, 'label': LABEL[p][0 if he else 1], 'state': (decided.get(p) or {}).get('status', 'pending'),
                       'photo': ({k: decided[p][k] for k in STORED_KEYS} if (decided.get(p) or {}).get('status') == 'chosen' else None)}
                      for p in dict.fromkeys([*slots, *decided])],
            'credit': 'Photo by {name} on Unsplash'}


# ---- the approved brief's lines, and their reading by the build -----------------------------------------------------
def lines(brief) -> list[str]:
    out = []
    for place in PLACES:
        entry = (brief.assets.get('photos') or {}).get(place)
        if not entry:
            continue
        if entry['status'] == 'chosen':
            body = {k: entry[k] for k in STORED_KEYS}
            out.append(f'{LINE_PREFIX}{place}: ' + json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(', ', ': ')))
        else:
            out.append(f'{GENERATE_PREFIX}{place}: the customer chose to have it generated.')
    return out


def _valid(body: dict) -> dict:
    """One parsed line, checked: Unsplash addresses only, a photographer with a profile link, a non-empty alt."""
    try:
        for key, host in (('src', U.PHOTO_HOST), ('photographer_url', U.SITE_HOST), ('photo_url', U.SITE_HOST)):
            parts = parse.urlsplit(str(body[key]))
            if parts.scheme != 'https' or parts.hostname != host or parts.username or parts.password:
                raise PickerError('bad_photo_line', f'{key} is not an https address on {host}')
        out = {k: body[k] for k in STORED_KEYS}
        if not str(out['photographer']).strip() or not str(out['alt']).strip() or not str(out['id']).strip():
            raise PickerError('bad_photo_line', 'a chosen photo needs its photographer, its id and an alt text')
        out['width'], out['height'] = int(out['width']), int(out['height'])
    except KeyError as exc:
        raise PickerError('bad_photo_line', f'a chosen photo lacks {exc.args[0]}') from None
    except (TypeError, ValueError) as exc:
        if isinstance(exc, PickerError):
            raise
        raise PickerError('bad_photo_line', 'a chosen photo has a field of the wrong type') from None
    return out


_BRIEF_BLOCK = re.compile(r"(?m)^--- Approved project brief \(binding; fingerprint [a-f0-9]{16}\) ---$")


def _decisions(prompt: str) -> str:
    """The LAST generated brief block only: a line the customer typed in their own request is never a choice."""
    blocks = list(_BRIEF_BLOCK.finditer(prompt or ''))
    return (prompt or '')[blocks[-1].end():] if blocks else ''


def picks_from_prompt(prompt: str) -> dict:
    """{place: photo} for every Unsplash photo line of the approved brief block. A malformed line raises (never skipped)."""
    out = {}
    for place, raw in _PHOTO_LINE.findall(_decisions(prompt)):
        try:
            body = json.loads(raw)
        except ValueError:
            raise PickerError('bad_photo_line', f'the line for {place} is not JSON') from None
        if not isinstance(body, dict):
            raise PickerError('bad_photo_line', f'the line for {place} is not an object')
        out[place] = _valid(body)
    return out


def generated_places(prompt: str) -> list[str]:
    return [p for p in _GENERATE_LINE.findall(_decisions(prompt))]


def install(engine, prompt: str) -> list[str]:
    """Tell the build which photo addresses the customer chose (the approved prompt's own lines): the rights gate knows
    exactly these and no other address of the photo host. Returns them. A malformed line raises (never skipped)."""
    core = getattr(engine, 'core', engine)
    urls = [p['src'] for p in picks_from_prompt(prompt).values()]
    core.approved_hotlinks = frozenset(urls)
    return urls


# ---- the credit ---------------------------------------------------------------------------------------------------
def credit_html(photo: dict) -> str:
    """'Photo by <photographer> on Unsplash', both linked, with the referral parameters (the API guidelines)."""
    return (f'<span lang="en" dir="ltr">Photo by <a href="{escape(photo["photographer_url"], quote=True)}" rel="noopener">'
            f'{escape(photo["photographer"])}</a> on <a href="{escape(U.with_utm("https://unsplash.com/"), quote=True)}" '
            f'rel="noopener">Unsplash</a></span>')
