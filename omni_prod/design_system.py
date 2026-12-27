from __future__ import annotations
from dataclasses import dataclass, asdict
from hashlib import sha256
from unicodedata import category

@dataclass(frozen=True)
class DesignTokens:
    radius_scale: tuple[int,...]
    spacing_scale: tuple[int,...]
    type_scale: tuple[int,...]
    density: str
    motion: str
    visual_personality: str

    def to_dict(self): return asdict(self)

PERSONALITIES = ('editorial','technical','luxury','playful','minimal','bold','calm','commerce')

def derive_tokens(project_seed: str) -> DesignTokens:
    if not project_seed.strip(): raise ValueError('project_seed required')
    n=int(sha256(project_seed.encode()).hexdigest()[:8],16)
    personality=PERSONALITIES[n % len(PERSONALITIES)]
    density=('compact','balanced','spacious')[n % 3]
    motion=('subtle','standard','expressive')[(n//3)%3]
    radius=((4,8,12,18),(2,6,10,16),(8,14,20,28))[n%3]
    spacing=((4,8,12,16,24,32,48),(4,8,16,24,32,48,64),(6,12,18,24,36,48,72))[n%3]
    type=((12,14,16,20,28,40,56),(13,15,17,22,30,44,64),(12,14,18,24,32,48,72))[n%3]
    return DesignTokens(radius,spacing,type,density,motion,personality)

def anti_template_fingerprint(tokens: DesignTokens) -> str:
    return sha256(repr(tokens).encode()).hexdigest()[:16]


# ---- the design language of one project (track E08, 2026-12-24) ------------------------------------------------------
# Until now two sites differed in their colours and two fonts only: the type scale, the spacing, the corners, the way a surface
# is drawn and the motion were the same constants on every page (g_apple/contract.py). A design brief may now carry a
# `language`: one named choice on each of the five axes below. The art director chooses from the customer's words; the design
# contract writes the choice as the VALUES of the tokens it always had (the names are steps: --text-56 is "the hero's step",
# whatever its size), so the section library, the page developer, its css_guard and the code builder follow without a change.
#
# Bounds that keep a page that passes today passing (tests/test_design_language.py):
#   - a size or a space larger than the contract's own is a clamp() that starts at the contract's value and grows only on a wide
#     screen, so a phone and a tablet never get a larger one than before; the steps that hold body text (12 to 24) never move
#     (a smaller step could cross the "large text" line of the contrast check);
#   - every space a language writes (both ends of a clamp()) is a multiple of 4px, though not always a step of the contract's
#     8-grid (20, 40, 56, 80, 144): the gate takes those for this contract only (g_apple/contract.language_px); --space-64
#     stays above the 48px circle the library draws in it;
#   - no motion is longer than the contract's own 250ms: the checks photograph the page right after it loads;
#   - no axis can fail a build: a choice that is missing or unknown is filled from the brief's direction, and said (settle_language()).
LANGUAGE_AXES = ('type', 'density', 'corners', 'surface', 'motion')
LANGUAGE = {
    'type': {
        'quiet': ('close steps, small headings: the text leads', {'--text-32': '28px', '--text-40': '32px', '--text-56': '44px', '--text-72': '56px'}),
        'balanced': ('even steps', {}),
        'dramatic': ('far steps, very large headings on a wide screen', {
            '--text-32': 'clamp(32px, 2.8vw, 40px)', '--text-40': 'clamp(40px, 3.9vw, 56px)', '--text-56': 'clamp(56px, 5.6vw, 80px)',
            '--text-72': 'clamp(72px, 6.2vw, 88px)'})},
    'density': {
        'compact': ('sections close together, much on one screen', {
            '--space-24': '20px', '--space-32': '24px', '--space-48': '40px', '--space-64': '56px', '--space-96': '64px'}),
        'regular': ('even spacing', {}),
        'airy': ('wide empty space around every section', {
            '--space-24': 'clamp(24px, 2.3vw, 32px)', '--space-32': 'clamp(32px, 2.8vw, 40px)', '--space-48': 'clamp(48px, 4.5vw, 64px)',
            '--space-64': 'clamp(64px, 5.6vw, 80px)', '--space-96': 'clamp(96px, 10vw, 144px)'})},
    'corners': {
        'square': ('sharp corners', {'--radius': '0px'}),
        'soft': ('slightly rounded corners', {}),
        'round': ('clearly rounded corners', {'--radius': '20px'})},
    'surface': {
        'flat': ('no box around a block: no visible border and no shadow', {}),
        'outlined': ('a block is drawn with a thin dark line, no shadow', {}),
        'raised': ('a block has no line and rests on one soft shadow', {})},
    'motion': {
        'still': ('barely moves, answers at once', {'--motion-fast': '80ms', '--motion-base': '120ms'}),
        'gentle': ('settles softly', {}),
        'lively': ('a small spring when it answers', {'--motion-ease': 'cubic-bezier(0.34, 1.3, 0.64, 1)'})},
}
# what an axis is when the art director left it out or named something else: the brief's own direction decides
LANGUAGE_BY_DIRECTION = {
    'formal': {'type': 'quiet', 'density': 'regular', 'corners': 'square', 'surface': 'outlined', 'motion': 'still'},
    'warm': {'type': 'balanced', 'density': 'airy', 'corners': 'round', 'surface': 'raised', 'motion': 'gentle'},
    'bold': {'type': 'dramatic', 'density': 'compact', 'corners': 'soft', 'surface': 'flat', 'motion': 'lively'},
    'elegant': {'type': 'dramatic', 'density': 'airy', 'corners': 'square', 'surface': 'flat', 'motion': 'gentle'},
}
# ... and when the customer approved a style, the style decides instead: discovery's question says that it sets spacing, corners
# and shadows. site_content/language_wishes.py reads it, and what the customer's own words decide.
LANGUAGE_BY_STYLE = {
    'clean': {'type': 'quiet', 'density': 'airy', 'corners': 'soft', 'surface': 'flat', 'motion': 'gentle'},
    'warm': LANGUAGE_BY_DIRECTION['warm'],
    'formal': LANGUAGE_BY_DIRECTION['formal'],
    'playful': {'type': 'dramatic', 'density': 'regular', 'corners': 'round', 'surface': 'raised', 'motion': 'lively'},
}
_PLAIN = {'type': 'balanced', 'density': 'regular', 'corners': 'soft', 'surface': 'outlined', 'motion': 'gentle'}
# the blocks the section library draws as boxes; the page's own rule for them, after the base layer and before the crew's design layer
_BOXES = '.card,.facts,.quote,.member,.form'
SURFACE_CSS = {
    'flat': _BOXES + '{border-color:transparent}',
    'outlined': _BOXES + '{border-color:var(--color-text)}',
    'raised': _BOXES + '{border-color:transparent;box-shadow:0 var(--space-8) var(--space-32) color-mix(in srgb,var(--color-text) 14%,transparent)}',
}
# on a dark page a shadow mixed from the text colour is a light glow, and a darker one is not seen: the block gets a quiet line
RAISED_ON_DARK = ('a block is set apart by a thin quiet line; no shadow, because the page is dark', _BOXES + '{border-color:var(--color-border)}')
LANGUAGE_RULE = (
    'Also write `language`, the design language of THIS project: exactly one name from choices.language for each of type, '
    'density, corners, surface and motion. Each is chosen for a reason that comes from the idea and the customer\'s words, as the '
    'colours and the fonts are; two businesses with different ideas do not get the same five, and the middle name of every axis '
    'is not a safe answer. What the customer asked for about the look of the site wins: in `language_wishes` write, only for an axis '
    'on which they did, `choices` (every name their request leaves open) and `quote` (the words it rests on, copied exactly from the '
    'request), and choose from it in `language`. Read what they mean: of "sharp corners instead of rounded corners" the wish is '
    'sharp, a dislike rules a name out, "no flashy animations" still leaves gentle motion. Words about what the business makes, '
    'sells or does (tables with rounded corners, a lamp with no shadows) are not a wish; with no wish write {}. '
    'What `language_from_customer.stated` names was already read: choose only from it, unless they take it back later in the request '
    '("just kidding, rounded"): then the later words are the wish, and the quote. '
    '`language_from_customer.style` is the style they approved and what it stands for: start there, and leave it on an axis only '
    'for a reason in their words. In `language_why` write for each axis one short reason that quotes or points at the customer\'s words.')


def settle_language(brief: dict, *, style: str | None = None, stated: dict | None = None) -> tuple[dict, dict]:
    """(the five choices, {axis: 'art_director' | 'customer' | 'style' | 'direction'}) of a design brief: a choice the brief names
    stays; one that is missing or unknown is the approved `style`'s, or the direction's when the customer approved none. What the
    customer's own words decide (`stated`: {axis: {'allowed'}}, site_content/language_wishes.py) wins over all of them. Never
    raises, whatever the brief holds: a design language adds no way to fail."""
    given = brief.get('language') if isinstance(brief, dict) else None
    given = given if isinstance(given, dict) else {}
    direction = brief.get('direction') if isinstance(brief, dict) else None
    base = LANGUAGE_BY_DIRECTION.get(direction, _PLAIN) if isinstance(direction, str) else _PLAIN
    base, filled = (LANGUAGE_BY_STYLE[style], 'style') if style in LANGUAGE_BY_STYLE else (base, 'direction')
    picks, source = {}, {}
    for axis in LANGUAGE_AXES:
        named = given.get(axis)
        ok = isinstance(named, str) and named in LANGUAGE[axis]
        picks[axis], source[axis] = (named, 'art_director') if ok else (base[axis], filled)
        allowed = ((stated or {}).get(axis) or {}).get('allowed')
        if allowed and picks[axis] not in allowed:
            picks[axis], source[axis] = (base[axis] if base[axis] in allowed else allowed[0]), 'customer'
    return picks, source


def carry_language(earlier: dict, said: dict) -> dict:
    """A correction's answer with every choice it leaves out (or names badly) taken from the answer before it, with that choice's
    reason: a correction is asked about other problems, and what it does not repeat is not withdrawn."""
    if not isinstance(said, dict):
        return said

    def part(doc, key) -> dict:
        value = doc.get(key) if isinstance(doc, dict) else None
        return value if isinstance(value, dict) else {}

    def named(axis: str, name) -> bool:
        return isinstance(name, str) and name in LANGUAGE[axis]

    language, why = dict(part(said, 'language')), dict(part(said, 'language_why'))
    for axis in LANGUAGE_AXES:
        before = part(earlier, 'language').get(axis)
        if not named(axis, language.get(axis)) and named(axis, before):
            language[axis], why[axis] = before, part(earlier, 'language_why').get(axis)
    wishes = {**part(earlier, 'language_wishes'), **part(said, 'language_wishes')}
    return {**said, 'language': language, 'language_why': why, **({'language_wishes': wishes} if wishes else {})}


def language_tokens(language: dict) -> dict[str, str]:
    """{token: value} the five choices change in the design contract; {} when every choice is the contract's own."""
    if set(language) != set(LANGUAGE_AXES):
        raise ValueError(f'a design language names exactly {LANGUAGE_AXES}, not {sorted(language)}')
    out: dict[str, str] = {}
    for axis in LANGUAGE_AXES:
        out.update(LANGUAGE[axis][language[axis]][1])
    return out


def language_values(language: dict, background: str) -> dict:
    """What the five choices mean on a page of this background: {'tokens': the contract values they change, 'words': the five in
    words, for whoever writes the page's CSS, 'surface_css': the rule the platform draws its boxes with}."""
    from .g_apple.contract import luminance
    raised_on_dark = language['surface'] == 'raised' and luminance(background) <= 0.4      # the contract's own line between the two
    words = {axis: LANGUAGE[axis][language[axis]][0] for axis in LANGUAGE_AXES}
    surface_css = SURFACE_CSS[language['surface']]
    if raised_on_dark:
        words['surface'], surface_css = RAISED_ON_DARK
    return {'tokens': language_tokens(language), 'words': [f'{a}: {language[a]} ({words[a]})' for a in LANGUAGE_AXES],
            'surface_css': surface_css}


def language_of(brief: dict) -> tuple[dict, dict]:
    """(the five choices, their values) of a brief that carries a language. The values it was started with, when it stores them
    (`language_values`, written by the platform and never by the director): a build resumed after a release that edits a value or
    drops a choice keeps the page it began. Else this code's."""
    language, kept = brief.get('language'), brief.get('language_values')
    if (isinstance(language, dict) and set(language) == set(LANGUAGE_AXES) and all(isinstance(v, str) for v in language.values())
            and isinstance(kept, dict) and set(kept) == {'tokens', 'words', 'surface_css'} and isinstance(kept['tokens'], dict)
            and all(isinstance(v, str) for v in kept['tokens'].values()) and isinstance(kept['words'], list)
            and all(isinstance(v, str) for v in kept['words']) and isinstance(kept['surface_css'], str)):
        return dict(language), kept
    picks = settle_language(brief)[0]
    return picks, language_values(picks, brief['palette']['background'])


def language_words(brief: dict) -> dict:
    """{'design_language': the five choices in words} for a call about a brief that carries a language, {} for one that does not."""
    return {'design_language': language_of(brief)[1]['words']} if 'language' in brief else {}


def ask_language(payload: dict, *, style: str | None = None, stated: dict | None = None) -> dict:
    """The art director's payload with the question of the design language (the system prompt is not touched), and what the customer
    already decided about it."""
    decided = {**({'style': {'name': style, 'stands_for': LANGUAGE_BY_STYLE[style]}} if style in LANGUAGE_BY_STYLE else {}),
               **({'stated': stated} if stated else {})}
    return {**payload, 'language_rule': LANGUAGE_RULE, 'language_from_customer': decided,
            'choices': {**payload['choices'], 'language': {a: {k: v[0] for k, v in LANGUAGE[a].items()} for a in LANGUAGE_AXES}},
            'shape': {**payload['shape'], 'language': {a: f'one of choices.language.{a}' for a in LANGUAGE_AXES},
                      'language_wishes': {'an axis the customer asked about': {'choices': ['names from choices.language'],
                                                                               'quote': 'their words, copied exactly'}},
                      'language_why': {a: 'one short reason, from the customer\'s words' for a in LANGUAGE_AXES}}}


def language_evidence(said: dict, source: dict, stated: dict | None = None) -> dict:
    """{axis: {'by', 'why'}} for the build's evidence: who chose, and the reason given ('' when none was): the customer's own words
    where they decided. The reason is a record only: nothing checks it, and it never reaches the page, the contract or the stored brief."""
    why = said.get('language_why') if isinstance(said, dict) else None
    why = why if isinstance(why, dict) else {}
    return {a: {'by': source[a], 'why': _reason(stated[a]['words'] if source[a] == 'customer' else why.get(a))} for a in LANGUAGE_AXES}


def _reason(said) -> str:
    """The director's reason as jsonb evidence can hold it: no control character (NUL) and no lone surrogate."""
    if not isinstance(said, str):
        return ''
    kept = ''.join(' ' if c.isspace() else c for c in said if c.isspace() or category(c) not in ('Cc', 'Cs'))
    return kept.strip()[:200]
