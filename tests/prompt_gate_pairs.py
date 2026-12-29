"""The registry of prompt/gate pairs (tests/test_prompt_gate_pairs.py runs it; tests/prompt_gate_kit.py holds the checks).

A pair is an instruction text given to a model and the real function that judges what the model writes back. Only pairs that
agree on main TODAY are registered here (a test that fails on main is not added; AGENTS.md law 5). A contradiction found while
building a pair is NOT registered as a failing check: it is listed in the pull request and left for the pull request that
fixes it, which then adds the check.

Every number below is read from the gate (a constant or a probe of the gate), never typed into this file as an expectation.
"""
from __future__ import annotations

import copy
import dataclasses
import json
import re
from pathlib import Path

from tests.prompt_gate_kit import (Corpus, Custom, Examples, Handles, Max, Messages, Min, Number, Pair, Phrases, Range, Shape)
from tests.prompt_gate_kit import Mismatch

ROOT = Path(__file__).resolve().parents[1]


def each(labels, make):
    """The checks `make(label)` builds for each prompt label, in one flat tuple."""
    return tuple(check for label in labels for check in make(label))


# =========================================================================================================== 1. page developer
# the prompts of the page developer (CSS of a page's look) against css_guard, through the developer's own check()
def _pd():
    from omni_prod.site_content import page_developer as PD
    return PD


PAGE = ('<!doctype html><html><head><title>x</title></head><body><main><section class="hero" id="top"><h1>Studio</h1>'
        '<p class="phone">050-1234567</p></section></main></body></html>')
BRIEF = {'fonts': {'display': 'Rubik', 'body': 'Heebo'}}


def developer():
    d = _pd().PageDeveloper(None)
    d.bind({'brief': BRIEF, 'pages': {'/': PAGE}, 'spans': ['050-1234567'], 'tokens': []})
    return d


def css_problems(css: str, group: str = 'opening') -> list:
    return developer().check(css, group)


def edit_problems(n: int) -> list:
    css = {'opening': ''.join(f'.r{i}{{color: var(--color-text)}}\n' for i in range(n + 1))}
    edits = [{'group': 'opening', 'old': f'.r{i}{{color: var(--color-text)}}', 'new': f'.r{i}{{color: var(--color-primary)}}'}
             for i in range(n)]
    return developer()._valid(css, edits)[1]


def edits_accepted(n: int) -> bool:
    return not any(p['code'] == 'too_many' for p in edit_problems(n))


def _css_guard():
    from omni_prod.site_content import css_guard
    return css_guard


def group_limit_is_what_check_enforces(_text: str) -> None:
    PD = _pd()
    found = {'opening': {'hero': '<section class="hero" id="top"><h1>Studio</h1></section>'}}
    sent = json.loads(developer()._group_user('opening', found))['character_limit']
    rule = '.a{color: var(--color-text)}'

    def too_long(n):
        return any(p['code'] == 'too_long' for p in css_problems(rule + ' ' * (n - len(rule))))
    if too_long(sent) or not too_long(sent + 1):
        raise AssertionError(f'the developer is told character_limit {sent}, check() enforces another limit')
    from omni_prod.site_content import css_guard as G
    if sent != G.GROUP_MAX_CHARS:
        raise AssertionError(f'character_limit {sent} is not css_guard.GROUP_MAX_CHARS {G.GROUP_MAX_CHARS}')
    if PD.STYLE_MAX_TOKENS * 2 < sent:      # the answer of one group must fit its token budget at two characters a token
        raise AssertionError(f'{PD.STYLE_MAX_TOKENS} tokens cannot hold {sent} characters')


def outline_values_refused(text: str) -> None:
    if 'outline none, 0, hidden or transparent' not in text:
        raise AssertionError('the prompt no longer names the outline values it forbids: update the check')
    for value in ('none', '0', 'hidden', 'transparent'):
        if not any(p['code'] == 'focus_removed' for p in css_problems(f'.a{{outline: {value}}}')):
            raise AssertionError(f'outline: {value} is not refused, and the prompt says it is')


def shadow_refused(spread: str) -> bool:
    return any(p['code'] == 'overlay' for p in css_problems(f'.a{{box-shadow: 0 0 0 {spread} var(--color-text)}}'))


_FAMILY_CSS = {'color': 'color: var(--color-text)', 'text': 'font-size: var(--text-lg)', 'space': 'padding: var(--space-3)',
               'weight': 'font-weight: var(--weight-bold)', 'radius': 'border-radius: var(--radius)',
               'font': 'font-family: var(--font-display)', 'motion': 'transition-duration: var(--motion-fast)'}


def token_family_sample(family: str) -> list:
    css = _FAMILY_CSS.get(family)
    if css is None:
        return [{'why': f'the prompt teaches var(--{family}-*) and this check has no sample for it: add one'}]
    return css_problems('.a{' + css + '}')


_NAMED_TOKEN_PROP = {'weight': 'font-weight', 'font': 'font-family', 'color': 'color', 'text': 'font-size',
                     'space': 'padding', 'motion': 'transition-duration'}


def named_token_sample(token: str) -> list:
    prop = _NAMED_TOKEN_PROP[token.split('-')[2]]
    return css_problems('.a{' + f'{prop}: var({token})' + '}')


def space_properties(text: str) -> list:
    said = re.search(r'var\(--space-\*\) is fine in ([^)]*)\)', text)
    return re.split(r',\s*|\s+and\s+', said.group(1)) if said else []


def ornament_examples(text: str) -> list:
    """The bar and the dot of the prompt's own words ("height:2px with inset-inline:0 and bottom:0"; "a dot up to 4rem across")."""
    said = re.search(r'such as (height:\S+) with (inset-inline:\S+) and (bottom:\S+)\)', text)
    out = []
    if said:
        bar = ';'.join(said.groups())
        out.append(f'.a::after{{content:"";position:absolute;{bar};background:var(--color-primary)}}')
    dot = re.search(r'up to (\d+(?:\.\d+)?rem) across', text)
    if dot:
        size = dot.group(1)
        out.append(f'.a::after{{content:"";position:absolute;width:{size};height:{size};background:var(--color-primary)}}')
    return out


CSS_CORPUS = (
    '.hero{display:grid;grid-template-columns:1.2fr 1fr;gap:var(--space-5);padding-block:var(--space-6);'
    'background:linear-gradient(135deg,var(--color-bg),color-mix(in srgb,var(--color-primary) 12%,var(--color-bg)))}',
    '.hero h1{font-family:var(--font-display);font-size:var(--text-xl);font-weight:var(--weight-bold);line-height:1.1}',
    '@media (max-width: 40rem){.hero{grid-template-columns:1fr}}',
    '@keyframes rise{from{transform:translateY(8px);opacity:0}to{transform:none;opacity:1}}'
    '.hero h1{animation:rise var(--motion-slow) ease-out both}',
    'a:focus-visible{outline:3px solid var(--color-primary);outline-offset:3px}',
    '.card{border:1px solid var(--color-border);border-radius:var(--radius);padding:var(--space-4);'
    'transition:transform var(--motion-fast)}.card:hover{transform:translateY(-2px)}',
    '.hero::before{content:"";position:absolute;z-index:-1;inset:0;background:var(--color-surface)}',
    'ul li::marker{color:var(--color-primary)}',
    '.brand{font-family:Rubik,sans-serif;margin-inline-start:var(--space-2)}',
    '.phone{color:var(--color-primary);font-weight:var(--weight-bold)}',
)

CSS_REFUSALS = (
    ('a hex colour', '.a{color:#fff}', '#fff'),
    ('a named colour', '.a{color:red}', 'red'),
    ('outline none', '.a{outline:none}', 'outline: none'),
    ('a custom property', '.a{--x:1}', '--x'),
    ('a counter', '.a{content:counter(x)}', 'counter(x)'),
    ('a url', '.a{background:url(x)}', 'url('),
    ('var in opacity', '.a{opacity:var(--color-text)}', 'opacity'),
    ('a font off the brief', '.a{font-family: Comic}', 'Comic'),
    ('direction', '.a{direction:ltr}', 'direction'),
    ('a fixed layer', '.a::before{position:fixed;inset:0}', 'fixed'),
    ('a filter on the body', 'body{filter: blur(2px)}', 'filter'),
    ('nesting', '.a{.b{color:red}}', '.a'),
)


def _developer_checks(label):
    return (
        Handles(label, r'var\(--([a-z]+)(?:-\*)?\)', token_family_sample, 6,
                'the token families the developer is taught (var(--color-*) ... var(--motion-*))'),
        Examples(label, space_properties, lambda p: css_problems('.a{' + f'{p}: var(--space-3)' + '}'), 8,
                 'the properties the prompt says take var(--space-*)'),
        Examples(label, ornament_examples, css_problems, 2, 'the bar and the dot the prompt allows as ornament'),
        Min(label, r'spread of (\d+)vmax', lambda n: shadow_refused(f'{n}vmax'), 'the box-shadow spread in vmax that is refused'),
        Min(label, r'(\d+)px is refused', lambda n: shadow_refused(f'{n}px'), 'the box-shadow spread in px that is refused'),
    )


def _developer_only_checks(label):
    # the first prompt alone names the tokens (var(--weight-regular) ...) and the outline values; the revisions say "the same rules"
    return (
        Handles(label, r'var\((--[a-z]+-[a-z]+)\)', named_token_sample, 4, 'the named tokens the developer is taught'),
        Custom(label, outline_values_refused, 'the outline values the prompt forbids'),
    )


def _edits_checks(label):
    return (
        Number(label, r'at most (\d+) edits', lambda: _pd().MAX_EDITS, 'the number of edits the revision may hold'),
        Max(label, r'at most (\d+) edits', edits_accepted, 'the number of edits the real _valid() accepts'),
    )


def _pd_prompts():
    PD = _pd()
    return {'SYSTEM': lambda: PD.SYSTEM, 'REVISE_SYSTEM': lambda: PD.REVISE_SYSTEM,
            'REVIEW_REVISE_SYSTEM': lambda: PD.REVIEW_REVISE_SYSTEM}


PAGE_DEVELOPER = Pair(
    key='page_developer',
    name='page developer (design CSS) vs css_guard',
    modules=('omni_prod.site_content.page_developer',),
    prompts=_pd_prompts(),
    gate='PageDeveloper.check / _valid (css_guard.check)',
    checks=(*each(('SYSTEM', 'REVISE_SYSTEM', 'REVIEW_REVISE_SYSTEM'), _developer_checks),
            *each(('SYSTEM',), _developer_only_checks),
            *each(('REVISE_SYSTEM', 'REVIEW_REVISE_SYSTEM'), _edits_checks),
            Custom('SYSTEM', group_limit_is_what_check_enforces,
                   'the character limit the developer is given for one group is the one check() enforces'),
            Number('SYSTEM', r'\((\d+) characters, the program', lambda: _css_guard().MAX_CHARS,
                   'the whole-page limit css_guard.check enforces on the assembled stylesheet'),
            Corpus(CSS_CORPUS, css_problems, 'ordinary design CSS passes the CSS guard'),
            Messages(CSS_REFUSALS, css_problems, 'the CSS guard names the offending item')),
    unclaimed=tuple((label, text, reason) for label in ('SYSTEM', 'REVISE_SYSTEM', 'REVIEW_REVISE_SYSTEM') for text, reason in (
        ('up to 4rem', 'a pseudo-element is judged against the size of its element (css_guard._stretched), not a constant; the '
                       'dot of this size is accepted by ornament_examples'),
        ('2px', 'the worked example height:2px of the bar; accepted by ornament_examples'))))


# =========================================================================================================== 2. page reviewer
def _pr():
    from omni_prod.site_content import page_reviewer as PR
    return PR


GROUPS = ['frame', 'opening', 'offer']
FIX = {'group': 'opening', 'problem': 'The hero title and the button have the same weight, so the eye has no first stop.',
       'change': 'Make the title larger and quieter in colour than the button, and give the button more room around it.'}


def verdict(kind='fix', scores=6, fixes=1) -> dict:
    PR = _pr()
    return {'schema': PR.SCHEMA, 'verdict': kind, 'scores': {k: scores for k in PR.SCORES}, 'fixes': [dict(FIX) for _ in range(fixes)]}


def verdict_problems(doc) -> list:
    return _pr().validate(doc, groups=GROUPS)[1]


REVIEWER_CORPUS = (
    verdict('pass', 6, 0), verdict('pass', 10, 0), verdict('fix', 3, 1), verdict('fix', 9, 2),
    {**verdict('fix', 5, 1), 'fixes': [{'group': 'offer', 'problem': 'הכותרת והכפתור באותו משקל, ואין נקודת התחלה לעין.',
                                        'change': 'להגדיל את הכותרת ולהחליש את הכפתור בצבע, עם יותר מרווח סביבו.'}]},
)


def _reviewer_checks(label):
    PR = _pr()
    return (
        Number(label, r'every score is at least (\d+)', lambda: PR.PASS_MIN, 'the lowest score a pass may carry'),
        Min(label, r'every score is at least (\d+)', lambda n: not verdict_problems(verdict('pass', n, 0)),
            'the lowest score the real validator accepts on a pass'),
        Number(label, r'with 1 to (\d+) fixes', lambda: PR.MAX_FIXES, 'the number of fixes a verdict may hold'),
        Range(label, r'with (1) to (\d+) fixes', lambda n: not verdict_problems(verdict('fix', 6, n)),
              'the number of fixes the real validator accepts'),
        Shape(label, r'"(\w+)":', lambda: verdict('fix', 6, 1), verdict_problems, 'the verdict the reviewer is told to write'),
    )


# the crew reviewer (looks at screenshots) against crew_review.validate
def _cr():
    from omni_prod.site_content import crew_review as CR
    return CR


SOURCE_TEXT = 'Fresh bread every morning Order now Our story'


def review(kind='fix', scores=6, findings=1, seen=1, problem=FIX['problem'], change=FIX['change']) -> dict:
    PR = _pr()
    item = {'picture': 'home', 'visible_text': 'Order now', 'brief_point': 'idea', 'problem': problem, 'change': change}
    # two findings differ in their visible text: the same finding twice is refused (REPEATED)
    texts = ['Order now', 'Our story', 'Fresh bread every morning']
    return {'schema': _cr().SCHEMA, 'verdict': kind, 'scores': {k: scores for k in PR.SCORES},
            'seen': {'home': ['Fresh bread every morning'] * seen},
            'findings': [{**item, 'visible_text': texts[i % 3], 'problem': problem + ('' if i < 3 else f' Case {i}.')}
                         for i in range(findings)]}


def review_problems(doc) -> list:
    CR = _cr()
    return CR.validate(doc, pictures=['home'], points=['idea', 'signature'], source=' ' + CR.norm(SOURCE_TEXT) + ' ',
                       sent='')[1]


def generic_finding_refused(phrase: str) -> bool:
    doc = review('fix', 6, 1, problem=phrase)
    return any(p['code'] == 'GENERIC' for p in review_problems(doc))


def _crew_review_checks(label):
    CR, PR = _cr(), _pr()
    return (
        Number(label, r'every score is at least (\d+)', lambda: PR.PASS_MIN, 'the lowest score a pass may carry'),
        Min(label, r'every score is at least (\d+)', lambda n: not review_problems(review('pass', n, 0)),
            'the lowest score the real validator accepts on a pass'),
        Number(label, r'with 1 to (\d+) findings', lambda: CR.MAX_FINDINGS, 'the number of findings a review may hold'),
        Range(label, r'with (1) to (\d+) findings', lambda n: not review_problems(review('fix', 6, n)),
              'the number of findings the real validator accepts'),
        Number(label, r'1 to (\d+) short texts', lambda: CR.MAX_SEEN, 'the number of texts read from one picture'),
        Range(label, r'(1) to (\d+) short texts', lambda n: not review_problems(review('pass', 6, 0, seen=n)),
              'the number of texts per picture the real validator accepts'),
        Phrases(label, ('improve the design', 'make it more modern'), generic_finding_refused,
                'the findings the prompt calls generic'),
        Shape(label, r'"(\w+)":', lambda: review('fix', 6, 1), review_problems, 'the review the crew reviewer is told to write',
              ignore=('home',)),
    )


PAGE_REVIEWER = Pair(
    key='page_reviewer',
    name='page reviewer (design verdict) vs page_reviewer.validate',
    modules=('omni_prod.site_content.page_reviewer',),
    prompts={'SYSTEM': lambda: _pr().SYSTEM},
    gate='page_reviewer.validate',
    checks=(*each(('SYSTEM',), _reviewer_checks),
            Corpus(REVIEWER_CORPUS, verdict_problems, 'ordinary design verdicts pass the verdict validator'),
            Messages((('a fix for a group the page does not have', {**verdict('fix', 6, 1), 'fixes': [{**FIX, 'group': 'zz_group'}]},
                       'fixes[0].group'),
                      ('too many fixes', verdict('fix', 6, 7), 'fixes'),
                      ('a pass with a low score', verdict('pass', 3, 0), 'identity'),
                      ('markup in a fix', {**verdict('fix', 6, 1), 'fixes': [{**FIX, 'change': '<b>bigger</b>'}]}, 'fixes[0].change')),
                     verdict_problems, 'the verdict validator names what it refuses')))

CREW_REVIEWER = Pair(
    key='crew_reviewer',
    name='crew reviewer (screenshot review) vs crew_review.validate',
    modules=('omni_prod.site_content.crew_review',),
    prompts={'SYSTEM': lambda: _cr().SYSTEM},
    gate='crew_review.validate',
    checks=(*each(('SYSTEM',), _crew_review_checks),
            Corpus((review('pass', 7, 0), review('fix', 4, 2), review('fix', 8, 1, problem='The order button and the heading '
                                                                                     'beside it have the same weight.')),
                   review_problems, 'ordinary screenshot reviews pass the review validator'),
            Messages((('a text that is not on the product', {**review('pass', 7, 0), 'seen': {'home': ['Zebra unicorn text']}},
                       'Zebra unicorn text'),
                      ('a generic finding', review('fix', 6, 1, problem='improve the design'), 'findings[0].problem'),
                      ('a pass that carries a finding', review('pass', 7, 1), 'findings')),
                     review_problems, 'the review validator names what it refuses')))


# =========================================================================================================== 3. art director
def _db():
    from omni_prod.site_content import design_brief as DB
    return DB


def stock_refused(phrase: str) -> bool:
    out: list = []
    _db()._text('idea', f'אתר שמבוסס על {phrase} של המאפייה הקטנה בחיפה', (1, 500), out)
    return any(p['code'] == 'STOCK_PHRASE' for p in out)


GAME_CUSTOMER = 'משחק על חתול רחוב בתל אביב שרץ על גגות יפו בלילה. סגול, צהוב'
ANCHOR = 'flat 2D vector cartoon, thick clean ink outline, soft night lamplight, side view, low detail, violet and warm yellow'
GAME_PALETTE = {'bg': '#7c3aed', 'player': '#fed7aa', 'enemy': '#0f172a', 'item': '#facc15', 'ground': '#1a0b2e', 'text': '#ffffff'}
GAME_SUBJECTS = {'background': 'old Jaffa rooftops and the port at night under a violet sky',
                 'player': 'a scrappy orange street cat with a striped scarf, mid-leap',
                 'enemy': 'a dented black garbage bin with its lid half open',
                 'item': 'a small golden fish glowing like a street lamp',
                 'ground': 'a tile of worn clay roof tiles seen from above'}


def game_brief(**changes) -> dict:
    brief = {'schema': _db().SCHEMA,
             'idea': 'חתול רחוב בתל אביב רץ על גגות יפו בלילה סגול, והפנסים הצהובים הם הדגים שהוא רודף אחריהם',
             'quote': 'חתול רחוב בתל אביב', 'world': 'גגות יפו אחרי חצות: שמיים סגולים, פנסי רחוב צהובים ופחים שחורים בסמטאות',
             'palette': dict(GAME_PALETTE), 'style_anchor': ANCHOR, 'art': {r: f'{ANCHOR}: {s}' for r, s in GAME_SUBJECTS.items()},
             'voice': 'קצר ושובב, כמו חבר מהשכונה שצועק עידוד מהמרפסת, בלי מילים גבוהות',
             'sound': True, 'signature': 'זנב החתול משאיר פס צהוב קצר מאחוריו בכל קפיצה',
             'not': ['לא משחק חלל קר וכחול', 'לא דמויות מצוירות מתוקות לפעוטות']}
    brief.update(changes)
    return brief


def game_problems(brief) -> list:
    return _db().validate_game(brief, customer=GAME_CUSTOMER, script='hebrew', locked=('#7c3aed', '#facc15'))


def anchor_examples(text: str) -> list:
    return re.findall(r"for example '([^']+)'", text)


def anchor_accepted(example: str) -> list:
    out: list = []
    _db()._art_text('style_anchor', example, out, _db().ANCHOR)
    return out


def game_payload_matches_the_gate(text: str) -> None:
    from omni_prod.game_kit.schema import ART_ROLES, PALETTE_KEYS
    from omni_prod.site_content import art_director as AD
    DB = _db()
    payload = AD.build_game_payload(GAME_CUSTOMER, locked=[], colour_words=None, script='hebrew')
    if set(payload['shape']) != set(DB.GAME_KEYS):
        raise AssertionError(f'the shape the game director is shown has keys {sorted(payload["shape"])}, the gate wants {list(DB.GAME_KEYS)}')
    if set(payload['shape']['palette']) != set(PALETTE_KEYS) or set(payload['shape']['art']) != set(ART_ROLES):
        raise AssertionError('the palette or art roles of the shape are not those of the game schema')
    if payload['minimum_contrast'] != {'text_on_bg': DB.GAME_TEXT_ON_BG, 'shape_on_bg': DB.GAME_SHAPE_ON_BG}:
        raise AssertionError('the contrast minima the director reads are not the ones validate_game enforces')
    for role in ART_ROLES:
        if role not in text:
            raise AssertionError(f'the prompt does not name the art role {role}')
    for word, n in (('five', len(ART_ROLES)), ('six', len(PALETTE_KEYS))):
        if f' {word} ' not in text:
            raise AssertionError(f'the prompt no longer says {word!r} ({n} in the schema)')


def _stock_checks(phrases):
    return lambda label: Phrases(label, phrases, stock_refused, 'the stock phrases the prompt says are refused')


ART_DIRECTOR = Pair(
    key='art_director',
    name='art director (design brief) vs design_brief validators',
    modules=('omni_prod.site_content.art_director',),
    prompts={'SYSTEM': lambda: __import__('omni_prod.site_content.art_director', fromlist=['x']).SYSTEM,
             'CODE_SYSTEM': lambda: __import__('omni_prod.site_content.art_director', fromlist=['x']).CODE_SYSTEM,
             'GAME_SYSTEM': lambda: __import__('omni_prod.site_content.art_director', fromlist=['x']).GAME_SYSTEM},
    gate='design_brief._text / validate_game',
    checks=(
        # only the phrases both sides agree on: 'quality without compromise', 'tailored solutions' and 'welcome' are named by the prompt
        # and are NOT refused by STOCK (listed in the pull request)
        Phrases('SYSTEM', ('modern and clean', 'professional and reliable', 'עיצוב נקי ומודרני', 'שירות מקצועי ואישי',
                           'איכות ללא פשרות', 'פתרונות מתקדמים', 'ברוכים הבאים'), stock_refused, 'the stock phrases of the library brief'),
        Phrases('CODE_SYSTEM', ('modern and clean', 'professional and reliable', 'עיצוב נקי ומודרני', 'שירות מקצועי ואישי',
                                'איכות ללא פשרות', 'פתרונות מתקדמים', 'ברוכים הבאים'), stock_refused, 'the stock phrases of the code brief'),
        Phrases('GAME_SYSTEM', ('modern and clean', 'professional and reliable', 'state of the art', 'עיצוב נקי ומודרני',
                                'ברוכים הבאים', 'חוויה ייחודית'), stock_refused, 'the stock phrases of the game brief'),
        Examples('GAME_SYSTEM', anchor_examples, anchor_accepted, 1, 'the style anchor the game director is shown as an example'),
        Custom('GAME_SYSTEM', game_payload_matches_the_gate, 'the game director\'s payload, roles and counts are the gate\'s'),
        Corpus((game_brief(), game_brief(sound=False), game_brief(voice='חם ומשחקי, כמו שכן שמעודד מהחלון בשעת ערב')),
               game_problems, 'ordinary game briefs pass validate_game'),
        Corpus(('אתר שמבוסס על ריח הלחם הטרי שיוצא מהתנור בשש בבוקר', 'חלון ראווה מודרני עם אריחי קרמיקה ישנים מחזית הסמטה',
                'עיצוב שלוקח את צבעי הקיר הכחול של המספרה', 'ברוך ושמעון, שני אחים שפותחים את הדלת בשבע'),
               lambda s: [p for p in (lambda out: (_db()._text('idea', s, (1, 500), out, hebrew=True), out)[1])([])],
               'ordinary Hebrew ideas pass the stock-phrase filter'),
        Messages((('a one-word quote', game_brief(quote='חתול'), 'quote'),
                  ('a picture prompt that does not begin with the anchor', game_brief(art={**game_brief()['art'],
                                                                                          'player': 'a cat in a scarf'}), 'art.player'),
                  ('a text colour below the minimum', game_brief(palette={**GAME_PALETTE, 'text': '#999999'}),
                   f'{_db().GAME_TEXT_ON_BG}:1')),
                 game_problems, 'the game brief validator names what it refuses')))


# =========================================================================================================== 4. content copy
def _facts():
    from omni_prod.site_content import facts as Fx
    return Fx


COPY_REQUEST = 'אתר למשרד עורכי דין לדיני עבודה בחיפה. שירותים: ייעוץ ראשון ב-300 ש"ח, ליווי בהליך פיטורים. טלפון 050-1234567.'


def copy_problems(text: str) -> list:
    from omni_prod.site_content import validate as V
    sheet = _facts().fact_sheet(COPY_REQUEST)
    return [{'path': p.path, 'code': p.code, 'why': p.why} for p in V._text_problems('tagline', text, sheet, 'block')]


def claim_refused(phrase: str) -> bool:
    return any(p['code'] == 'UNVERIFIABLE_CLAIM' for p in copy_problems(f'אנחנו {phrase} בחיפה'))


def anything_refused(phrase: str) -> bool:
    return bool(copy_problems(f'אנחנו זמינים {phrase}'))


def rewrite_example(text: str) -> list:
    from omni_prod.site_content import agents as AG
    if '{"set": {"<path>": "<new text>"}}' not in text:
        return []
    return [{'set': {'sections.hero.title': 'text'}}]


def rewrite_accepted(doc) -> list:
    from omni_prod.model_gateway import ModelJSONRejected
    from omni_prod.site_content import agents as AG
    try:
        AG.rewrite_shape_guard(doc)
    except ModelJSONRejected as exc:
        return [str(exc)]
    return []


def _copy_prompts():
    from omni_prod.site_content import agents as AG
    return {'_CONTENT_SYSTEM': lambda: AG._CONTENT_SYSTEM, '_CONTENT_REPAIR_SYSTEM': lambda: AG._CONTENT_REPAIR_SYSTEM}


CONTENT_COPY = Pair(
    key='content_copy',
    name='content copywriter rules (agents.py) vs validate._text_problems',
    modules=('omni_prod.site_content.agents',),
    prompts=_copy_prompts(),
    gate='validate._text_problems',
    checks=(
        Phrases('_CONTENT_SYSTEM', ('מוביל', 'הטוב ביותר', 'מס׳ 1', 'מובטח'), claim_refused,
                'the superlatives the copywriter is told never to write'),
        Phrases('_CONTENT_SYSTEM', ('24/7',), anything_refused, 'the invented figure the copywriter is told never to add'),
        Examples('_CONTENT_REPAIR_SYSTEM', rewrite_example, rewrite_accepted, 1, 'the rewrite shape the repair call is told to answer'),
        Corpus(('ליווי אישי לכל עובד ועובדת בהליך פיטורים', 'אתם לא לבד: אנחנו מלווים אתכם בכל שלב', 'הצוות שלנו מלווה אתכם כבר שנים',
                'ייעוץ ראשון: @price:1', 'בודקים כל מסמך לפני שמחליטים, ומסבירים לכם מה מגיע לכם לפי החוק',
                'שיחה קצרה, בלי התחייבות, כדי להבין מה קרה ואיך מתקדמים'),
               copy_problems, 'ordinary Hebrew copy passes the copy checks'),
        Messages((('a superlative', 'אנחנו המשרד המוביל בחיפה', 'המוביל'),
                  ('an unsupported person', 'עו"ד דני כהן מלווה אתכם', 'עו"ד דני כהן'),
                  ('a number the customer did not write', 'אנחנו עובדים עם עשרים עורכי דין', 'עשרים'),
                  ('a channel the page does not have', 'נשמח לשוחח בוואטסאפ', 'WhatsApp'),
                  ('a phone number', 'התקשרו 050-1234567', '050')),
                 copy_problems, 'the copy checks name what they refuse')))


# =========================================================================================================== 5. image prompt
def _ip():
    from omni_prod import image_prompt as IP
    return IP


def english_accepted(line: str) -> list:
    IP = _ip()
    try:
        IP.validate_english(line)
    except IP.ImagePromptError as exc:
        return [str(exc)]
    return []


def _line_of(n: int) -> str:
    line = ('abcd ' * (n // 5 + 1))[:n]
    return line[:-1] + 'x' if line.endswith(' ') else line


def english_refused_for_script(text: str) -> None:
    if 'Never write a Hebrew or Arabic letter' not in text:
        raise AssertionError('the prompt no longer forbids Hebrew and Arabic letters: update the check')
    for letter in ('א', 'ب'):
        if not english_accepted(f'A bakery counter {letter}'):
            raise AssertionError(f'the gate accepts a prompt with the letter {letter!r}, and the prompt forbids it')


def quotes_are_not_needed(text: str) -> None:
    if 'no quotes' not in text:
        raise AssertionError('the prompt no longer says no quotes: update the check')
    if _ip().validate_english('"A warm bakery counter"') != 'A warm bakery counter':
        raise AssertionError('a line the model wrapped in quotes is not cleaned to the line itself')


IMAGE_PROMPT = Pair(
    key='image_prompt',
    name='image prompt translation vs validate_english',
    modules=('omni_prod.image_prompt',),
    prompts={'SYSTEM': lambda: _ip().SYSTEM},
    gate='image_prompt.validate_english',
    checks=(
        Custom('SYSTEM', english_refused_for_script, 'the scripts the translation is told never to write'),
        Custom('SYSTEM', quotes_are_not_needed, 'the quotes the translation is told never to write'),
        Corpus(('A warm bakery counter with fresh sourdough loaves, soft morning light, cream and brown colours.',
                "The shop's wooden sign above a blue door, 3 bicycles outside", '"A calm studio with plants and soft daylight"',
                _line_of(_ip().MAX_CHARS)),
               english_accepted, 'ordinary English picture lines pass validate_english'),
        Messages((('a line over the limit', _line_of(_ip().MAX_CHARS + 1), str(_ip().MAX_CHARS)),), english_accepted,
                 'the image-prompt gate names its limit')))


# =========================================================================================================== 6. screenshot fix
def _sf():
    from omni_prod import shot_fix as SF
    return SF


def fix_problems(raw) -> list:
    from tests.shot_fix_support import WORK
    SF = _sf()
    try:
        SF.answer_edits(raw, dict(WORK), build_id='bld_abc123', version_id='ver_1')
    except SF.ShotReadFailed as exc:
        return [{'why': f'{exc.code}: {exc.detail}', 'at': exc.detail}]
    return []


def cannot_tell_is_an_answer(text: str) -> None:
    if '{"cannot_tell":' not in text:
        raise AssertionError('the prompt no longer offers {"cannot_tell": ...}: update the check')
    codes = [p['why'].split(':')[0] for p in fix_problems({'cannot_tell': 'Which button do you mean?'})]
    if codes != ['cannot_tell']:
        raise AssertionError(f'a cannot_tell answer is read as {codes}, not as the question it is')


def rebuild_is_refused(text: str) -> None:
    from tests.shot_fix_support import FIX_ANSWER
    if 'Do not send whole files, a new page or a list of files' not in text:
        raise AssertionError('the prompt no longer forbids whole files: update the check')
    for key in ('files', 'page'):
        problems = fix_problems({**FIX_ANSWER, key: {'index.html': '<html></html>'}})
        if not problems or not problems[0]['why'].startswith('rebuild_refused'):
            raise AssertionError(f'an answer carrying {key!r} is not refused as a rebuild: {problems}')


def _fix_answer():
    from tests.shot_fix_support import FIX_ANSWER
    return copy.deepcopy(FIX_ANSWER)


def _two_edit_answer():
    answer = _fix_answer()
    answer['edits'].append({'path': 'app.js', 'old': 'li.tabIndex = 0;', 'new': 'li.tabIndex = 0; li.setAttribute("role", "listitem");'})
    return answer


SHOT_FIX = Pair(
    key='shot_fix',
    name='screenshot fix (shot_fix.SYSTEM) vs answer_edits',
    modules=('omni_prod.shot_fix',),
    prompts={'SYSTEM': lambda: _sf().SYSTEM},
    gate='shot_fix.answer_edits',
    checks=(
        Shape('SYSTEM', r'"(\w+)":', _fix_answer, fix_problems, 'the answer the screenshot fixer is told to write', strict=False,
              alt=('cannot_tell',)),
        Custom('SYSTEM', cannot_tell_is_an_answer, 'the cannot_tell answer the prompt offers'),
        Custom('SYSTEM', rebuild_is_refused, 'the rebuild the prompt forbids'),
        Corpus((_fix_answer(), _two_edit_answer()), fix_problems, 'ordinary exact-edit answers pass answer_edits'),
        Messages((('an edit whose text is not in the file', {**_fix_answer(), 'edits': [{'path': 'style.css', 'old': '.nothing{}', 'new': 'x'}]},
                   'style.css'),),
                 fix_problems, 'answer_edits names the file it could not edit')))


# =========================================================================================================== 7. game kit definition
def _gk():
    from omni_prod.game_kit import builder as B, schema as S
    return B, S


def _sample(kind: str) -> dict:
    return json.loads((ROOT / 'omni_prod' / 'game_kit' / 'samples' / f'{kind}.json').read_text(encoding='utf-8'))


def game_problems_of(defn) -> list:
    B, S = _gk()
    try:
        B.builder_validate(defn)
    except S.InvalidGame as exc:
        return list(exc.problems)
    return []


def plat_level(nrows: int = 8, width: int = 20) -> dict:
    rows = ['.' * width for _ in range(nrows)]
    rows[-2] = 'P' + '.' * (width - 3) + 'F.'
    rows[-1] = '#' * width
    return {'rows': rows}


def _with(kind: str, **changes) -> dict:
    d = _sample(kind)
    d.update(changes)
    return d


def _plat(levels) -> dict:
    return _with('platformer', levels=levels)


def _wave_game(waves) -> dict:
    return _with('shooter', levels=[{'waves': waves}])


def _match(**fields) -> dict:
    d = _sample('match')
    d['levels'][0].update(fields)
    return d


def _runner(**fields) -> dict:
    d = _sample('runner')
    d['time_limit_s'] = 300
    d['levels'][0].update(fields)
    return d


def _player(**fields) -> dict:
    d = _sample('platformer')
    d['player'].update(fields)
    return d


def _ok(defn) -> bool:
    return not game_problems_of(defn)


def _split(total: int, parts: int) -> list[int]:
    base, extra = divmod(total, parts)
    return [base + (1 if i < extra else 0) for i in range(parts)]


def _columns(n: int) -> dict:
    parts = max(1, -(-n // 150))
    return _plat([plat_level(8, w) for w in _split(n, parts)])


def _enemies(n: int) -> dict:
    waves = [{'count': 30, 'speed': 1} for _ in range(n // 30)] + ([{'count': n % 30, 'speed': 1}] if n % 30 else [])
    return _wave_game(waves)


def tile_accepted(tile: str) -> list:
    level = plat_level()
    if tile not in 'PF':
        level['rows'][1] = level['rows'][1][:5] + tile + level['rows'][1][6:]
    return game_problems_of(_plat([level]))


def kind_accepted(kind: str) -> list:
    return game_problems_of(_sample(kind))


def lang_accepted(lang: str) -> list:
    return game_problems_of(_with('platformer', lang=lang))


def definition_keys_taught(text: str) -> None:
    B, S = _gk()
    segment = text[text.index('EXACTLY these keys'):text.index('levels by kind')]
    words = set(re.findall(r'[a-z_][a-z_0-9]*', segment))
    for what, keys in (('top-level', S.TOP_KEYS), ('texts', S.TEXT_KEYS), ('palette', S.PALETTE_KEYS), ('player', {'speed', 'jump', 'lives'})):
        missing = sorted(set(keys) - words)
        if missing:
            raise AssertionError(f'the schema needs {what} keys the prompt does not name: {missing}')
    for open_, close_, keys in (('texts {', '}', S.TEXT_KEYS), ('palette {', '}', S.PALETTE_KEYS)):
        said = re.search(re.escape(open_) + r'([^}]*)' + close_, segment).group(1)
        if set(re.findall(r'[a-z_]+', said)) != set(keys):
            raise AssertionError(f'the prompt lists {open_.strip(" {")} keys {said!r}, the schema has {sorted(keys)}')


def _game_prompts():
    return {'_SYSTEM': lambda: _gk()[0]._SYSTEM}


def _gk_checks():
    B, S = _gk()
    L = '_SYSTEM'
    return (
        Range(L, r'title \((\d+)-(\d+) characters\)', lambda n: _ok(_with('platformer', title='x' * n)), 'the length of a title'),
        Range(L, r'each (\d+)-(\d+) characters', lambda n: _ok({**_sample('platformer'), 'texts': {**_sample('platformer')['texts'],
                                                                                              'start': 'x' * n}}),
              'the length of a text'),
        Range(L, r'speed (\d+)-(\d+), jump', lambda n: _ok(_player(speed=n)), 'the player speed'),
        Range(L, r'jump (\d+)-(\d+), lives', lambda n: _ok(_player(jump=n)), 'the player jump'),
        Range(L, r'lives (\d+)-(\d+)\}', lambda n: _ok(_player(lives=n)), 'the player lives'),
        Range(L, r'time_limit_s \((\d+)-(\d+)\)', lambda n: _ok(_with('platformer', time_limit_s=n)), 'the time limit'),
        Range(L, r'whole number (\d+)-(\d+)', lambda n: _ok(_with('platformer', seed=n)), 'the seed'),
        Range(L, r'platformer = (\d+) to (\d+) of', lambda n: _ok(_plat([plat_level() for _ in range(n)])), 'the number of platformer levels'),
        Range(L, r'\[(\d+)-(\d+) strings', lambda n: _ok(_plat([plat_level(nrows=n)])), 'the rows of a platformer level'),
        Range(L, r'SAME width (\d+)-(\d+),', lambda n: _ok(_plat([plat_level(width=n)])), 'the width of a platformer level'),
        Max(L, r'at most (\d+) columns', lambda n: _ok(_columns(n)), 'the columns of all platformer levels together'),
        Number(L, r'at most (\d+) columns', lambda: B.PLATFORMER_MAX_COLS, 'the builder constant for the columns together'),
        Number(L, r'shooter = exactly (\d+) of', lambda: S._LEVEL['shooter'][1], 'the shooter levels'),
        Number(L, r'match = exactly (\d+) of', lambda: S._LEVEL['match'][1], 'the match levels'),
        Number(L, r'runner = exactly (\d+) of', lambda: S._LEVEL['runner'][1], 'the runner levels'),
        Range(L, r'"waves": \[(\d+)-(\d+) of', lambda n: _ok(_wave_game([{'count': 1, 'speed': 1}] * n)), 'the waves of a shooter'),
        Range(L, r'"count": (\d+)-(\d+),', lambda n: _ok(_wave_game([{'count': n, 'speed': 1}])), 'the enemies of one wave'),
        Range(L, r'"speed": (\d+)-(\d+)\}', lambda n: _ok(_wave_game([{'count': 1, 'speed': n}])), 'the speed of one wave'),
        Number(L, r'"speed": \d+-(\d+)\}', lambda: B.SHOOTER_MAX_SPEED, 'the builder constant for the shooter speed'),
        Max(L, r'at most (\d+) enemies', lambda n: _ok(_enemies(n)), 'the enemies of all waves together'),
        Number(L, r'at most (\d+) enemies', lambda: B.SHOOTER_MAX_ENEMIES, 'the builder constant for the enemies together'),
        Range(L, r'"cols": (\d+)-(\d+),', lambda n: _ok(_match(cols=n)), 'the match columns'),
        Range(L, r'"rows": (\d+)-(\d+), "colors"', lambda n: _ok(_match(rows=n)), 'the match rows'),
        Range(L, r'"colors": (\d+)-(\d+),', lambda n: _ok(_match(colors=n)), 'the match colours'),
        Range(L, r'"moves": (\d+)-(\d+),', lambda n: _ok(_match(moves=n)), 'the match moves'),
        Range(L, r'"target": (\d+)-(\d+)\}', lambda n: _ok(_match(target=n)), 'the match target'),
        Range(L, r'"length_s": (\d+)-(\d+) \(', lambda n: _ok(_runner(length_s=n)), 'the runner length'),
        Range(L, r'"obstacle_rate": (\d+)-(\d+),', lambda n: _ok(_runner(obstacle_rate=n)), 'the runner obstacles'),
        Range(L, r'"coin_rate": (\d+)-(\d+)\}', lambda n: _ok(_runner(coin_rate=n)), 'the runner coins'),
        Examples(L, lambda t: re.search(r'only the tiles ([^\]]+)\]', t).group(1).split(), tile_accepted, 7, 'the tiles of a platformer row'),
        Examples(L, lambda t: re.findall(r"'(\w+)'", re.search(r'kind \(one of \[([^\]]*)\]', t).group(1)), kind_accepted, 4,
                 'the kinds the prompt offers'),
        Examples(L, lambda t: re.findall(r'"(\w\w)"', re.search(r'lang \(([^)]*)\)', t).group(1)), lang_accepted, 3, 'the languages'),
        Custom(L, definition_keys_taught, 'the keys the definition must hold are the keys the schema wants'),
        Corpus(tuple(_sample(k) for k in ('platformer', 'shooter', 'match', 'runner')), game_problems_of,
               'the four reference games pass the builder door'),
        Messages((('a player speed over the limit', _player(speed=11), 'player.speed'),
                  ('a title over the limit', _with('platformer', title='x' * 61), 'title'),
                  ('a shooter wave faster than the solver can prove', _wave_game([{'count': 1, 'speed': 7}]), '7'),
                  ('platformer levels wider together than the solver can prove', _columns(601), '601'),
                  ('more enemies together than the solver can prove', _enemies(201), '201')),
                 game_problems_of, 'the builder door names what it refuses'),
    )


GAME_KIT = Pair(key='game_kit', name='game kit definition (game_kit.builder._SYSTEM) vs builder_validate', modules=('omni_prod.game_kit.builder',),
                prompts=_game_prompts(), gate='game_kit.builder.builder_validate', checks=_gk_checks())


# =========================================================================================================== 8. agentic repair
def _ar():
    from omni_prod import agentic_repair as AR
    return AR


def _schema_keys(node) -> set:
    out = set()
    if isinstance(node, dict):
        for k, v in node.items():
            if k == 'properties':
                out |= set(v)
            out |= _schema_keys(v)
    elif isinstance(node, list):
        for v in node:
            out |= _schema_keys(v)
    return out


def _schema_actions() -> set:
    return {branch['properties']['action']['enum'][0] for branch in _ar().ACTION_SCHEMA['anyOf']}


def actions_and_keys_match_the_schema(text: str) -> None:
    said_actions = set(re.findall(r'"action": "(\w+)"', text))
    if said_actions != _schema_actions():
        raise AssertionError(f'the prompt offers actions {sorted(said_actions)}, the schema decodes {sorted(_schema_actions())}')
    said_keys = set(re.findall(r'"(\w+)":', text))
    if said_keys != _schema_keys(_ar().ACTION_SCHEMA):
        raise AssertionError(f'the prompt names keys {sorted(said_keys)}, the schema has {sorted(_schema_keys(_ar().ACTION_SCHEMA))}')


_ACTION_EXAMPLES = {'read': {'paths': ['app.py']}, 'search': {'pattern': 'def main'},
                    'edit': {'edits': [{'path': 'app.py', 'old': 'x = 1', 'new': 'x = 2'}]},
                    'submit': {'note': 'the cause'}}


def action_examples(text: str) -> list:
    return [{'action': a, **_ACTION_EXAMPLES[a]} for a in sorted(set(re.findall(r'"action": "(\w+)"', text)))] + [
        {'action': 'edit', 'files': [{'path': 'new.py', 'content': 'x = 1\n'}]}]


def action_accepted(doc) -> list:
    from jsonschema import Draft202012Validator
    return [e.message for e in Draft202012Validator(_ar().ACTION_SCHEMA).iter_errors(doc)]


def whole_file_misses(n: int) -> list:
    return _ar().AgenticRepairAgent._proposed({'a.py': 'x' * n}, {'files': [{'path': 'a.py', 'content': 'y = 1\n'}]})[1]


def whole_file_refusal(n: int) -> list:
    return [{'at': m['path'], 'why': m['message']} for m in whole_file_misses(n)]


def edit_answer_misses(data) -> list:
    return [{'at': m.get('path', ''), 'why': m.get('message', str(m))}
            for m in _ar().AgenticRepairAgent._proposed({'a.py': 'x = 1\ny = 2\n'}, data)[1]]


AGENTIC_REPAIR = Pair(
    key='agentic_repair',
    name='agentic repair (agentic_repair._SYSTEM) vs ACTION_SCHEMA and the edit door',
    modules=('omni_prod.agentic_repair',),
    prompts={'_SYSTEM': lambda: _ar()._SYSTEM},
    gate='agentic_repair.ACTION_SCHEMA, AgenticRepairAgent._proposed',
    checks=(
        Custom('_SYSTEM', actions_and_keys_match_the_schema, 'the actions and keys the prompt offers are the schema\'s'),
        Examples('_SYSTEM', action_examples, action_accepted, 5, 'an example of each action the prompt offers'),
        Number('_SYSTEM', r'over (\d+) characters is never sent whole', lambda: _ar().WHOLE_FILE_MAX_CHARS,
               'the size over which a file is never sent whole'),
        Max('_SYSTEM', r'over (\d+) characters is never sent whole', lambda n: not whole_file_misses(n),
            'the size of a file the repair door accepts whole'),
        Corpus(({'edits': [{'path': 'a.py', 'old': 'x = 1', 'new': 'x = 2'}]},
                {'files': [{'path': 'b.py', 'content': 'print(1)\n'}]},
                {'edits': [{'path': 'a.py', 'old': 'x = 1\ny = 2', 'new': 'x = 1\ny = 3'}]}),
               edit_answer_misses, 'ordinary repair edits pass the repair door'),
        Messages((('a whole file over the limit', _ar().WHOLE_FILE_MAX_CHARS + 1, 'a.py'),), whole_file_refusal,
                 'the repair door names the file it refused')))


# =========================================================================================================== 9. brand logo
def _logo():
    from omni_prod.brand_logo import guard, sketcher
    return guard, sketcher


def logo_prompt_problems(brief: dict) -> list:
    guard, sk = _logo()
    try:
        sk.symbol_prompt(sk.LogoBrief(name='מאפיית דוד', category='food', **brief), 'minimal')
    except guard.ScriptToImageModel as exc:
        return [{'why': str(exc), 'at': guard.first_non_ascii(brief) or ''}]
    return []


BRAND_LOGO = Pair(
    key='brand_logo',
    name='brand logo symbol prompt vs the image-model guard',
    modules=(),
    prompts={'symbol_prompt': lambda: _logo()[1].symbol_prompt(_logo()[1].LogoBrief(name='מאפיית דוד', category='food',
                                                                                    field_en='artisan bakery'), 'minimal')},
    gate='brand_logo.guard.assert_ascii (inside symbol_prompt)',
    checks=(
        Corpus(({'field_en': 'artisan bakery'}, {'field_en': "baker's dough and pastry", 'character_en': 'warm, friendly, hand-made'},
                {'field_en': 'kids & toys', 'audience_en': "children's books (ages 3-8)", 'colours': ('deep blue', 'warm yellow')},
                {'field_en': 'hair-salon', 'character_en': 'calm; elegant'}),
               logo_prompt_problems, 'ordinary English logo briefs pass the guard'),
        Messages((('a Hebrew field', {'field_en': 'מאפייה'}, 'U+05DE'),), logo_prompt_problems,
                 'the guard names the character it refused and says what to do')))


# =========================================================================================================== 10. free-form game
def _gf():
    from omni_prod.game_free import guard, prompt
    return guard, prompt


def game_code_problems(code: str) -> list:
    return [{'why': p, 'at': p} for p in _gf()[0].check_code(code)]


def studio_handle_sample(name: str) -> list:
    return game_code_problems('Studio.game({title:"t",lang:"en",init:function(g){var u = Studio.' + name + ';}});')


GAME_FREE = Pair(
    key='game_free', name='free-form game (game_free.prompt) vs game_free.guard.check_code',
    modules=('omni_prod.game_free.prompt',),
    prompts={'SYSTEM': lambda: _gf()[1].SYSTEM},
    gate='game_free.guard.check_code',
    # the genre corpus (twelve games written as a model writes them) is owned by the guard session's branch and is not duplicated here
    checks=(
        Number('SYSTEM', r'about ([\d,]+) characters or fewer', lambda: _gf()[0].PROMPT_TARGET_CHARS, 'the size the game code is asked to keep'),
        Handles('SYSTEM', r'\bStudio\.([a-z][a-zA-Z]+)\b', studio_handle_sample, 8, 'the Studio handles the prompt teaches'),
        Messages((('a clock', 'Studio.game({update:function(){var t = Date.now();}});', 'Date.now'),), game_code_problems,
                 'the guard names the text it refused')),
    unclaimed=tuple(('SYSTEM', m, r) for m, r in (
        ('1-60', 'title length: read by the builder, not by guard.check_code; no pair for the builder yet'),
        ('1-40', 'save key length: judged by the kit in the browser probe, not by the text guard'),
        ('at most 64', 'save size (64 KB): judged by the kit in the browser probe, not by the text guard'),
        ('60-180', 'music bpm: kit option, judged in the browser, not by the text guard'),
        ('3-5', 'design-notes sentence count: guidance, no gate reads it'),
        ('2 sentences', 'start text length: guidance, no gate reads it'),
        ('800-1500', 'world size in units: a description of the screen, not a limit a gate enforces'),
        ('30 seconds', 'how a game is judged: guidance about the player, not a limit'),
        ('5 seconds', 'how a game is judged: guidance about the player, not a limit'),
        ('5-7', 'palette size: design guidance, no gate reads it'),
        ('20 seconds', 'learning-curve guidance, no gate reads it'),
        ('15-20', 'pacing guidance, no gate reads it'),
        ('45-120', 'run length guidance, no gate reads it'))))


def _gf_probe():
    from omni_prod.game_free import probe
    return probe


GAME_DECLARES = ("Studio.game({title:'t',lang:'en',controls:{move:'stick'},init:function(g){g.state.p={x:1,y:2};g.track(g.state.p);},"
                 "update:function(g,dt,input){g.play={x:0,y:0,w:g.W,h:g.H-g.safe.bottom};g.state.p.x+=input.x;}});")


def _must_name(text: str, names: tuple) -> None:
    gone = [n for n in names if n not in text]
    if gone:
        raise Mismatch(f'the prompt no longer names {gone}: the probe still requires them')


# the playing area the prompt asks for is the one the probe measures (probe.MIN_PLAY_AREA), and a game written the way the prompt teaches (g.play, g.track) is accepted by the guard
GAME_FREE = dataclasses.replace(GAME_FREE, checks=GAME_FREE.checks + (
    Number('SYSTEM', r'at least (\d+)% of the screen', lambda: round(_gf_probe().MIN_PLAY_AREA * 100), 'the share of the screen the declared playing area must cover'),
    Number('SYSTEM', r'at least (\d+)% of the whole screen', lambda: round(_gf_probe().MIN_SCREEN_SHARE * 100), 'the share of the WHOLE screen the declared playing area must also cover (#839)'),
    Corpus((GAME_DECLARES,), game_code_problems, 'a game that declares g.play and g.track as the prompt teaches', prompt='SYSTEM'),
    Custom('SYSTEM', lambda text: _must_name(text, ('g.play = {x, y, w, h}', 'g.track(obj)', 'controls.move')), 'the prompt names the declarations the probe requires')))


# =========================================================================================================== the registry
PAIRS = (PAGE_DEVELOPER, PAGE_REVIEWER, CREW_REVIEWER, ART_DIRECTOR, CONTENT_COPY, IMAGE_PROMPT, SHOT_FIX, GAME_KIT, AGENTIC_REPAIR,
         BRAND_LOGO, GAME_FREE)

# A module that owns a prompt (a module-level *SYSTEM* constant or an inline system= text) and is in no pair above. Each carries its
# reason; the coverage test refuses a reason that is empty or short, a module that owns no prompt any more, and a module that is
# in a pair as well. The first pairs were chosen by the audit of 2026-12-17; the modules below have no pair yet.
EXEMPT = {
    'omni_prod.autonomous_agents': 'five code-generation prompts judged by the sandbox, not by a validator of the answer: no gate to pair yet',
    'omni_prod.brief_judge': 'the brief judge of a site (report only, owner account, own flag): its answer is read by its own parser and never fails a build or starts a repair, so there is no gate to pair',
    'omni_prod.design_review': 'a vision review whose answer is read by its own parser; no pair registered yet (follow-up)',
    'omni_prod.g_apple.reviewers': 'reviewer prompts whose answers are read by g_apple.static; no pair registered yet (follow-up)',
    'omni_prod.game_free.judge': 'the brief judge of a game (report only, owner account, own flag): its answer is read by its own parser and never fails a build or starts a repair, so there is no gate to pair',
    'omni_prod.game_free.picture_returns': 'the picture reviewer asked for the kinds a developer can fix (owner account, own flag, off by default): its answer is read by its own parser (ReturnsReviewer._read) and never fails a build; no pair registered yet (follow-up)',
    'omni_prod.game_free.playtest_review': 'the playtest picture review (information only, owner account, own flag): its answer is read by its own parser and never gates a build, a finding or a repair round, so there is no gate to pair',
    'omni_prod.image_match': 'a vision prompt whose answer is a yes/no read by its own parser; no pair registered yet (follow-up)',
    'omni_prod.intake.free_conversation': 'free conversation text: no validator judges its content; the numeric contract is audited in limits',
    'omni_prod.intake.interpreter': 'the intake interpreter: judged by its own parser; no pair registered yet (follow-up)',
    'omni_prod.intake.media_reading': 'a media-reading note whose answer is read by its own parser; no pair registered yet (follow-up)',
    'omni_prod.intake.model_led': 'the model-led intake prompt (another pull request is changing it); registered after it merges',
    'omni_prod.logo_picker': 'logo picker prompts whose answer is a short choice; no pair registered yet (follow-up)',
    'omni_prod.model_probe': 'a fixed probe sentence that checks a route is alive; it is not a task prompt',
    'omni_prod.photo_picker': 'a picker prompt whose answer is an index list read by its own parser; no pair registered yet (follow-up)',
    'omni_prod.product_evolution': 'the evolution planner; judged by product_evolution validation; no pair registered yet (follow-up)',
    'omni_prod.product_review': 'the product review prompt; its answer is read by product_review; no pair registered yet (follow-up)',
    'omni_prod.vision_probe': 'a vision probe whose answer is read by vision_probe; no pair registered yet (follow-up)',
}


# The owner's picture reading (2026-12-17, P1+P2): the instruction to the vision model and the gate that reads its answer
# (image_reading.description_of). The prompt says "up to 8 main colours": the gate keeps 8 and drops the ninth.
def _ir():
    from omni_prod import image_reading as IR
    return IR


def reading_accepted(doc) -> list:
    IR = _ir()
    try:
        IR.description_of(doc)
    except Exception as exc:                      # ShotReadFailed: the answer is not a description
        return [str(exc)]
    return []


def colours_kept(n: int) -> bool:
    doc = {'subject': 'a box', 'style': 'flat', 'colours': [f'colour{i}' for i in range(n)], 'layout': 'centred'}
    return len(_ir().description_of(doc)['colours']) == n


IMAGE_READING = Pair(
    key='image_reading',
    name='the owner\'s picture reading prompt vs image_reading.description_of',
    modules=('omni_prod.image_reading',),
    prompts={'SYSTEM': lambda: _ir().SYSTEM},
    gate='image_reading.description_of',
    checks=(
        Max('SYSTEM', r'up to (\d+) main colours', colours_kept, 'the colours the reading keeps'),
        Corpus(({'subject': 'a retro game box with a figure in a red cap', 'style': 'flat pixel art', 'colours': ['red', 'green'],
                 'layout': 'title on top, figure centred'},
                {'subject': 'a family photo outdoors', 'style': 'photograph', 'colours': [], 'layout': 'three people in the middle'},
                *({'subject': t, 'style': 'flat', 'colours': ['red'], 'layout': 'centred'} for t in (
                    'a smiling cartoon face of a cat', 'a logo of a coffee cup', 'a copy of an old book',
                    'the voice of the crowd as speech bubbles', 'a superhero in a red cape'))),
               reading_accepted, 'a description in the shape the prompt asks for passes description_of')))
PAIRS = PAIRS + (IMAGE_READING,)


# The owner's site art (2026-12-20, #843): the business-type prompt and the gate that judges its answer (site_art.valid_type: plain words,
# at most MAX_TYPE_WORDS, every word in the closed vocabulary). Every example the prompt quotes must pass the gate, and the word limit it
# states is the one the gate holds.
def _sa():
    from omni_prod import site_art as SA
    return SA


def type_accepted(answer) -> list:
    return [] if _sa().valid_type(answer, '') == answer else [f'valid_type refuses {answer!r}']


def type_words_accepted(n: int) -> bool:
    return _sa().valid_type(' '.join(['studio'] * n), '') is not None and _sa().valid_type(' '.join(['studio'] * (n + 1)), '') is None


SITE_ART_TYPE = Pair(
    key='site_art_type',
    name='the site art business-type prompt (site_art.TYPE_SYSTEM) vs site_art.valid_type',
    modules=('omni_prod.site_art',),
    prompts={'TYPE_SYSTEM': lambda: _sa().TYPE_SYSTEM},
    gate='site_art.valid_type',
    checks=(
        Max('TYPE_SYSTEM', r'at most (\d+) plain English words', type_words_accepted, 'the words a business type may have'),
        Examples('TYPE_SYSTEM', lambda text: re.findall(r'"([a-z ]+)"', text), type_accepted, 5, 'the example types the prompt quotes')))
PAIRS = PAIRS + (SITE_ART_TYPE,)


# The code writer's tools (OMNI_CODEGEN_TOOLS): the step prompt against the schema that decodes it and the two edit doors, and the look
# prompt against the gate that refuses an answer that did not come from the pictures (codegen_tools.look_verdict).
def _ct():
    from omni_prod import codegen_tools as CT
    return CT


def tool_actions_and_keys_match_the_schema(text: str) -> None:
    schema = _ct().TOOLS_SCHEMA
    said, decoded = set(re.findall(r'"action": "(\w+)"', text)), {b['properties']['action']['enum'][0] for b in schema['anyOf']}
    if said != decoded:
        raise AssertionError(f'the prompt offers actions {sorted(said)}, the schema decodes {sorted(decoded)}')
    keys = set(re.findall(r'"(\w+)":', text))
    if keys != _schema_keys(schema):
        raise AssertionError(f'the prompt names keys {sorted(keys)}, the schema has {sorted(_schema_keys(schema))}')


def tool_action_examples(text: str) -> list:
    extra = {'run': {}, 'look': {'question': 'is the menu readable?'}}
    return [{'action': a, **{**_ACTION_EXAMPLES, **extra}[a]} for a in sorted(set(re.findall(r'"action": "(\w+)"', text)))]


def tool_action_accepted(doc) -> list:
    from jsonschema import Draft202012Validator
    return [e.message for e in Draft202012Validator(_ct().TOOLS_SCHEMA).iter_errors(doc)]


def look_answer(seen=1, findings=1) -> dict:
    finding = {'picture': 'desktop', 'visible_text': 'fresh bread', 'problem': 'the text is cut', 'change': 'wrap the line'}
    return {'seen': {'desktop': ['fresh bread'] * seen}, 'findings': [finding] * findings, 'answer': 'no'}


def look_problems(doc) -> list:
    try:
        _ct().look_verdict(doc, pictures=['desktop'], source=' fresh bread every morning ', sent=' a bakery ')
    except _ct().LookRefused as exc:
        return [str(exc)]
    return []


def look_keys_taught(text: str) -> None:
    keys = set(re.findall(r'"(\w+)":', text))
    wanted = set(look_answer()) | set(look_answer()['findings'][0])
    if keys != wanted:
        raise AssertionError(f'the look prompt names keys {sorted(keys)}, the gate reads {sorted(wanted)}')


CODEGEN_TOOLS = Pair(
    key='codegen_tools',
    name="the code writer's tools (codegen_tools.TOOLS_SYSTEM, LOOK_SYSTEM) vs TOOLS_SCHEMA, the edit door and look_verdict",
    modules=('omni_prod.codegen_tools',),
    prompts={'TOOLS_SYSTEM': lambda: _ct().TOOLS_SYSTEM, 'LOOK_SYSTEM': lambda: _ct().LOOK_SYSTEM},
    gate='codegen_tools.TOOLS_SCHEMA, AgenticRepairAgent._proposed, codegen_tools.look_verdict',
    checks=(
        Custom('TOOLS_SYSTEM', tool_actions_and_keys_match_the_schema, 'the actions and keys the prompt offers are the schema\'s'),
        Examples('TOOLS_SYSTEM', tool_action_examples, tool_action_accepted, 6, 'an example of each action the prompt offers'),
        Number('TOOLS_SYSTEM', r'over (\d+) characters is never sent whole', lambda: _ar().WHOLE_FILE_MAX_CHARS,
               'the size over which a file is never sent whole'),
        Custom('LOOK_SYSTEM', look_keys_taught, 'the keys the look prompt teaches are the keys the gate reads'),
        Max('LOOK_SYSTEM', r'with 1 to (\d+) short texts', lambda n: not look_problems(look_answer(seen=n)), 'the texts read per picture'),
        Max('LOOK_SYSTEM', r'At most (\d+) findings', lambda n: not look_problems(look_answer(findings=n)), 'the findings of one look'),
        Corpus((look_answer(), look_answer(findings=0)), look_problems, 'an ordinary look, and one with no finding, pass the gate')))
PAIRS = PAIRS + (CODEGEN_TOOLS,)


# ---- the change road: what a change may take away (site_content/change_allows.py) -------------------------------------------
def _ca():
    from omni_prod.site_content import change_allows
    return change_allows


ALLOW_SITE = {'facts': ['03-5551234'], 'sections': [{'id': 'menu'}], 'pictures': [{'id': 'hero'}], 'look': {'--accent': '#8a3b08'},
              'whatsapp': None, 'texts': ['התפריט שלנו']}
ALLOW_SAID = 'תמחקו את התפריט, את התמונה הראשית ואת הטלפון, צבע אחר, והווטסאפ 050-1234567'


def allow_entry(what: str, action: str) -> dict:
    which = {'fact': '03-5551234', 'section': 'menu', 'picture': 'hero', 'look': '--accent', 'whatsapp': _ca().NO_WHATSAPP,
             'text': 'התפריט שלנו'}[what]
    return {'what': what, 'which': which, 'action': action,
            'quote': 'והווטסאפ 050-1234567' if what == 'whatsapp' else 'תמחקו את התפריט'}


def allow_problems(entry) -> list:
    scope = _ca().Scope(ALLOW_SAID, ALLOW_SITE)
    scope.read([entry])
    return [] if len(scope.allows) == 1 else scope.refused or ['not accepted']


def allow_vocabulary_taught(text: str) -> None:
    ca = _ca()
    keys = set(re.findall(r'"(what|which|action|quote)"', text))
    whats = set(re.search(r'\{"what": ([^,]+),', text)[1].replace('"', '').split('|'))
    actions = set(re.search(r'"action": ([^,]+),', text)[1].replace('"', '').split('|'))
    wanted = {a for allowed in ca.ACTIONS.values() for a in allowed}
    if keys != {'what', 'which', 'action', 'quote'} or whats != set(ca.ACTIONS) or actions != wanted:
        raise AssertionError(f'the prompt teaches {sorted(keys)}, {sorted(whats)}, {sorted(actions)}; the code reads '
                             f'{sorted(ca.ACTIONS)} with {sorted(wanted)}')


CHANGE_ALLOWS = Pair(
    key='change_allows',
    name="what a change may take away (change_allows.SYSTEM) vs Scope.read, the code that verifies the answer",
    modules=('omni_prod.site_content.change_allows',),
    prompts={'SYSTEM': lambda: _ca().SYSTEM},
    gate='site_content.change_allows.Scope.read',
    checks=(
        Custom('SYSTEM', allow_vocabulary_taught, 'the keys, kinds and actions the prompt offers are the ones the code reads'),
        Corpus(tuple(allow_entry(what, action) for what, actions in
                     (('fact', ('remove', 'replace')), ('section', ('remove', 'replace')), ('picture', ('remove', 'replace')),
                      ('look', ('restyle', 'replace', 'remove')), ('whatsapp', ('remove', 'replace')), ('text', ('remove', 'replace')))
                     for action in actions),
               allow_problems, 'an ordinary entry of every kind and action is accepted')))
PAIRS = PAIRS + (CHANGE_ALLOWS,)


# The action buttons of a free-form game (2026-12-28, OMNI_GAME_BUTTONS): what the code writer is told to return beside the code and the
# reader that verifies it (game_free.buttons.read). The most buttons, the names and the motions the prompt states are the reader's own.
def _gb():
    from omni_prod.game_free import buttons as GB
    return GB


BUTTONS_REQUEST = 'a fighting game with three action buttons: punch, kick, jump, guard and a slash'


def button_row(name: str, motion=None, quote: str = 'three action buttons') -> dict:
    return {'name': name, 'does': name, 'motion': motion, 'quote': quote}


def buttons_accepted(answer) -> list:
    return [] if _gb().read(answer, BUTTONS_REQUEST) else [f'buttons.read refuses {answer!r}']


def button_list_accepted(n: int) -> bool:
    return not buttons_accepted({'action_buttons': [button_row(f'b{i}') for i in range(n)]})


def button_names_and_motions_are_the_readers(text: str) -> None:
    said = re.search(r'names them ((?:\'\w+\'(?:, )?)+), each', text)
    if not said or tuple(re.findall(r"'(\w+)'", said.group(1))) != _gb().NAMES:
        raise Mismatch('the button names the prompt gives are not buttons.NAMES')
    said = re.search(r'"motion": one of (.+?) or null', text, re.S)
    if not said or tuple(re.findall(r'"(\w+)"', said.group(1))) != _gb().MOTIONS:
        raise Mismatch('the motions the prompt gives are not buttons.MOTIONS')


GAME_BUTTONS = Pair(
    key='game_buttons',
    name='the action buttons a game request asks for (game_free.buttons.SYSTEM_BUTTONS) vs buttons.read',
    modules=('omni_prod.game_free.buttons',),
    prompts={'SYSTEM_BUTTONS': lambda: _gb().SYSTEM_BUTTONS},
    gate='game_free.buttons.read',
    checks=(
        Max('SYSTEM_BUTTONS', r'at most (\d+); when more are asked', button_list_accepted, 'the action buttons one answer may list'),
        Custom('SYSTEM_BUTTONS', button_names_and_motions_are_the_readers, 'the button names and the motions are the reader\'s own'),
        Corpus(({'action_buttons': [button_row('punch', 'punch', 'punch'), button_row('kick', 'kick', 'kick'), button_row('jump', 'jump', 'jump')],
                 'action_button_count': {'number': 3, 'quote': 'three action buttons'}},
                {'action_buttons': [button_row('slash', None, 'a slash')]},
                {'action_buttons': [], 'action_button_count': {'number': 3, 'quote': 'three action buttons'}}),
               buttons_accepted, 'an answer in the shape the prompt asks for passes buttons.read')))
PAIRS = PAIRS + (GAME_BUTTONS,)


# ---- what a full page claims (site_content/claims.py): the reader's prompt and the code that verifies its answer ---------------
def _cl():
    from omni_prod.site_content import claims
    return claims


CLAIM_BLOCKS = ['דניס שלם', '128 ₪', 'יושבים על המזח']
CLAIM_SAID = 'מסעדת דגים. דניס שלם 128 ₪. יושבים על המזח.'


def claim(**changes) -> dict:
    return {'blocks': [1, 2], 'text': 'דניס שלם 128 ₪', 'kind': 'price', 'item': 'דניס שלם', 'quote': 'דניס שלם 128 ₪', **changes}


def claims_answer(*rows, plain=(3,)) -> dict:
    return {'claims': list(rows), 'plain': list(plain)}


def claim_problems(answer) -> list:
    why, findings = _cl().verify(answer, CLAIM_BLOCKS, CLAIM_SAID)
    return [why] if why else findings


def claim_keys_taught(text: str) -> None:
    for key in ('claims', 'plain', 'blocks', 'text', 'kind', 'item', 'quote'):
        if f'"{key}"' not in text and f'`{key}`' not in text:
            raise AssertionError(f'the prompt no longer names the key {key!r} that verify() reads')


CLAIMS = Pair(
    key='page_claims',
    name='the claims of a page (claims.SYSTEM) vs claims.verify, the code that checks the quotes',
    modules=('omni_prod.site_content.claims',),
    prompts={'SYSTEM': lambda: _cl().SYSTEM},
    gate='site_content.claims.verify',
    checks=(
        Custom('SYSTEM', claim_keys_taught, 'every key the code reads is named in the prompt'),
        Corpus((claims_answer(claim()),
                claims_answer(claim(), {'blocks': [3], 'text': 'יושבים על המזח', 'kind': 'fact', 'item': '', 'quote': 'יושבים על המזח'}, plain=()),
                ), claim_problems, 'ordinary answers are accepted'),
        Messages((('a claim nobody wrote', claims_answer(claim(), {'blocks': [3], 'text': 'יושבים על המזח', 'quote': ''}, plain=()),
                   'יושבים על המזח'),
                  ('a price given to another item', claims_answer(claim(quote='יושבים על המזח')), 'דניס שלם')),
                 claim_problems, 'the refusal names the words on the page')))
PAIRS = PAIRS + (CLAIMS,)
# ---- what a request holds of somebody else (rights_meaning.py) -------------------------------------------------------
RIGHTS_REQUEST = 'A game like Pokemon with a knight. Put the logo of my shop on the door and a WhatsApp button.'


def rights_reading_problems(answer) -> list[str]:
    from omni_prod import rights_meaning as RM
    try:
        RM.read(answer, RIGHTS_REQUEST)
        return []
    except RM.BadReading as exc:
        return [str(exc)]


def rights_reference(quote='A game like Pokemon', kind='inspiration', names=('Pokemon',)) -> dict:
    return {'quote': quote, 'names': list(names), 'english': [], 'kind': kind, 'spirit': 'a creature game'}


RIGHTS_WHOLE = [rights_reference(), rights_reference('the logo of my shop', 'own_asset', ()), rights_reference('a WhatsApp button', 'mention', ('WhatsApp',))]


def rights_kinds_are_the_readers(text: str) -> None:
    from omni_prod import rights_meaning as RM
    said = re.findall(r'^     "(\w+)"  ', text, re.M)
    if tuple(said) != RM.KINDS:
        raise Mismatch(f'the kinds the prompt gives are {said}, the reader takes {RM.KINDS}')


RIGHTS_MEANING = Pair(
    key='rights_meaning',
    name='what a request holds of somebody else (rights_meaning.SYSTEM) vs rights_meaning.read',
    modules=('omni_prod.rights_meaning',),
    prompts={'SYSTEM': lambda: __import__('omni_prod.rights_meaning', fromlist=['x']).SYSTEM},
    gate='rights_meaning.read',
    checks=(
        Max('SYSTEM', r'At most (\d+) references', lambda n: not rights_reading_problems({'references': (RIGHTS_WHOLE * n)[:n]}), 'the references one answer may list'),
        Custom('SYSTEM', rights_kinds_are_the_readers, "the kinds are the reader's own"),
        Corpus(({'references': RIGHTS_WHOLE}, {'references': [*RIGHTS_WHOLE, rights_reference('with a knight', 'original', ())]}), rights_reading_problems,
               'an answer in the shape the prompt asks for passes the reader')))
PAIRS = PAIRS + (RIGHTS_MEANING,)


# ---- a picture's description that named what belongs to somebody else (rights_product.py) ----------------------------
def rights_picture_problems(description) -> list[str]:
    from types import SimpleNamespace

    from omni_prod import rights_product as RP
    row = {'digest': '0' * 64, 'basis': 'model', 'references': [{**rights_reference(), 'i': 0}]}
    meaning = RP.Meaning({'meaning': row}, 'k', RIGHTS_REQUEST)
    bought = meaning.described('A Pokemon with moss ears runs through a painted field, seen from the side.', SimpleNamespace(complete=lambda **kw: description))
    return [] if bought == description else ['another description would be bought']


RIGHTS_PICTURE = Pair(
    key='rights_picture',
    name='a picture described again without a borrowed name (rights_product.PICTURE_AGAIN) vs Meaning.described',
    modules=('omni_prod.rights_product',),
    prompts={'PICTURE_AGAIN': lambda: __import__('omni_prod.rights_product', fromlist=['x']).PICTURE_AGAIN},
    gate='rights_product.Meaning.described',
    checks=(Corpus(('A round orange creature with moss ears runs through a painted field, seen from the side.',), rights_picture_problems,
                   'one paragraph without the names is what is bought'),))
PAIRS = PAIRS + (RIGHTS_PICTURE,)


# Which way each character faces (2026-12-28): the prompt of game_free.facing against its own reader (FacingReviewer._read). The ways the prompt names are the reader's.
def _fc():
    from omni_prod.game_free import facing as FC
    return FC


def facing_read(answer, cells: int = 3):
    return _fc().FacingReviewer(None, cells=cells)._read(answer, ('characters',))


def facing_accepted(answer) -> list:
    got, why = facing_read(answer)
    return [] if got is not None else [f'FacingReviewer._read refuses {answer!r}: {why}']


def facing_ways_are_the_readers(text: str) -> None:
    said = re.search(r'"way": "([a-z|]+)"', text)
    if not said or tuple(said.group(1).split('|')) != _fc().WAYS:
        raise Mismatch('the ways the prompt gives are not facing.WAYS')


GAME_FACING = Pair(
    key='game_facing',
    name='which way each character picture faces (game_free.facing.SYSTEM) vs FacingReviewer._read',
    modules=('omni_prod.game_free.facing',),
    prompts={'SYSTEM': lambda: _fc().SYSTEM},
    gate='game_free.facing.FacingReviewer._read',
    checks=(
        Custom('SYSTEM', facing_ways_are_the_readers, 'the ways are the reader\'s own'),
        Corpus(({'facing': [{'n': 1, 'way': 'left'}, {'n': 2, 'way': 'right'}, {'n': 3, 'way': 'front'}]},
                {'facing': [{'n': 3, 'way': 'unsure'}, {'n': 1, 'way': 'right'}, {'n': 2, 'way': 'left'}]}),
               facing_accepted, 'an answer in the shape the prompt asks for passes the reader')))
PAIRS = PAIRS + (GAME_FACING,)


# A game that is continued (owner 2026-12-28): the addition the model is asked to name, and the stages it is asked to write, against the code that reads them
# (continue_game.plan_of on a repository with one role and video, and packs.check_stages).
def _cg():
    from omni_prod.game_free import continue_game as CG
    return CG


_ADD_QUOTE = 'add a bear'


def addition_answer(**changed) -> dict:
    return {'summary': 'more', 'new_stages': 1, 'stages_now': 3, 'stages_quote': _ADD_QUOTE, 'other_changes': [_ADD_QUOTE],
            'backgrounds': [{'about': 'a forest', 'moving': 'leaves', 'quote': _ADD_QUOTE}],
            'roles': [{'role': 'bear', 'kind': 'enemy', 'look': 'a brown bear', 'human': False, 'quote': _ADD_QUOTE}],
            'motions': [{'role': 'bat', 'motion': 'hit', 'quote': _ADD_QUOTE}],
            'stage_changes': [{'stage': 1, 'change': 'darker', 'quote': _ADD_QUOTE}], **changed}


def addition_problems(answer: dict) -> list:
    from types import SimpleNamespace
    CG = _cg()
    repository = {CG.B.CODE_FILE: 'code', CG.B.NOTES_FILE: json.dumps({'lang': 'en', 'title': 't', 'generated_art': {'video': {}}}),
                  'assets/148ai-stage-1.png': 'x', 'assets/148ai-sprite-bat.png': 'x'}
    try:
        CG.plan_of(answer, repository, SimpleNamespace(lang='en'), _ADD_QUOTE)
    except CG.Refused as exc:
        return [str(exc)]
    return []


def addition_keys_taught(text: str) -> None:
    doc = addition_answer()
    wanted = {'addition', 'question', 'quote', *doc} | {k for v in doc.values() if isinstance(v, list) for x in v if isinstance(x, dict) for k in x}
    said = set(re.findall(r'"(\w+)":', text))
    if said - wanted or wanted - said - {'quote'}:
        raise AssertionError(f'the prompt names keys {sorted(said)}, the reader is given {sorted(wanted)}')
    if problems := addition_problems(doc):
        raise AssertionError(f'an answer with every key the prompt teaches is refused: {problems}')


def addition_kinds_and_motions_accepted(text: str) -> None:
    kinds = re.search(r'"kind": "([a-z|]+)"', text).group(1).split('|')
    motions = re.search(r'"motion": "([a-z|-]+)"', text).group(1).split('|')
    for kind in kinds:
        if problems := addition_problems(addition_answer(roles=[{'role': 'bear', 'kind': kind, 'look': 'a bear', 'quote': _ADD_QUOTE}])):
            raise AssertionError(f'the kind {kind!r} is offered and refused: {problems}')
    for motion in motions:
        if problems := addition_problems(addition_answer(motions=[{'role': 'bat', 'motion': motion, 'quote': _ADD_QUOTE}])):
            raise AssertionError(f'the motion {motion!r} is offered and refused: {problems}')


def stage_answers_accepted(text: str) -> None:
    from omni_prod.game_free import packs as PK
    if '{"stages": [' not in text or '"background" is an index from 0 to backgrounds-1' not in text:
        raise AssertionError('the prompt no longer teaches the answer the gate reads: update the check')
    if PK.check_stages([{'background': 0}, {'background': 2}], 2, 3):
        raise AssertionError('the first and last background index the prompt allows are refused')
    if not PK.check_stages([{'background': 3}], 1, 3):
        raise AssertionError('an index past backgrounds-1 is accepted, and the prompt says it is not one')


GAME_ADDITION = Pair(
    key='game_addition',
    name='the prompts of a continued game (continue_game.ASK, PACK_SYSTEM, PACK_EDIT_SYSTEM) vs continue_game.plan_of and packs.check_stages',
    modules=('omni_prod.game_free.continue_game',),
    prompts={'ASK': lambda: _cg().ASK, 'PACK_SYSTEM': lambda: _cg().PACK_SYSTEM, 'PACK_EDIT_SYSTEM': lambda: _cg().PACK_EDIT_SYSTEM},
    gate='continue_game.plan_of, packs.check_stages',
    checks=(
        Custom('ASK', addition_keys_taught, 'the keys the prompt teaches are the keys the reader is given, and such an answer is accepted'),
        Custom('ASK', addition_kinds_and_motions_accepted, 'every kind and motion the prompt offers is accepted'),
        Custom('PACK_SYSTEM', stage_answers_accepted, 'the stages and the background index the prompt teaches pass the gate'),
        Custom('PACK_EDIT_SYSTEM', stage_answers_accepted, 'the changed stages and the background index the prompt teaches pass the gate')))
PAIRS = PAIRS + (GAME_ADDITION,)
