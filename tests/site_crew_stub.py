"""What a page developer says, as recorded stub answers (a unit-test double of the PROVIDER only; no model is called).

The crew's tests run the real generator, the real section library, the real css_guard, the real G-APPLE and accessibility
gates and the real RoutedModelGateway; the only double is the provider's answer. This module is that answer for the
`codegen` calls of the page developer: one stylesheet per group, written for the law firm of tests/test_site_crew_brief.py
(its palette is the contract's tokens; the fonts Frank Ruhl Libre and Assistant). They are what a competent
developer would return for that brief: a letterhead hairline over every section, serif headings at regular weight, square
buttons. A real model's stylesheet is NOT verified by any test in this repository (the plan's central assumption).
"""
from __future__ import annotations

import copy

STYLE = {
    'frame': (
        'body{background:var(--color-bg);color:var(--color-text);font-family:var(--font-family)}'
        'h1,h2,h3{font-family:var(--font-display);font-weight:var(--weight-regular);letter-spacing:0}'
        '.site-header{border-block-end:1px solid var(--color-text);background:var(--color-bg)}'
        '.brand b{font-family:var(--font-display);font-size:var(--text-24);letter-spacing:.01em}'
        '.nav a{color:var(--color-text);text-decoration:none;border-block-end:1px solid transparent}'
        '.nav a:hover{border-block-end-color:var(--color-primary)}'
        '.btn{border-radius:0;letter-spacing:.02em}'
        '.site-footer{border-block-start:2px solid var(--color-text)}'
        '.section::before{content:"";display:block;inline-size:var(--space-64);block-size:2px;background:var(--color-primary);'
        'margin-inline:auto;margin-block-end:var(--space-24)}'
    ),
    'opening': (
        '.hero{border-block-end:1px solid var(--color-border)}'
        '.hero h1{font-size:var(--text-56);line-height:1.08;max-inline-size:20ch}'
        '.hero .eyebrow{text-transform:none;letter-spacing:.04em}'
        '.panel{border-radius:0}'
        '.panel-figure{font-family:var(--font-display);font-weight:var(--weight-regular)}'
    ),
    'offer': (
        '.svc-list li{border-block-end-color:var(--color-text)}'
        '.svc-list h3{font-family:var(--font-display);font-weight:var(--weight-regular)}'
        '.facts dt{color:var(--color-muted)}'
        '.title{font-weight:var(--weight-regular);font-size:var(--text-40)}'
    ),
    'proof': (
        '.steps li h3{font-family:var(--font-display);font-weight:var(--weight-regular)}'
        '.faq details{border-block-end:1px solid var(--color-border)}'
        '.faq summary{font-family:var(--font-display);font-size:var(--text-20)}'
    ),
    'contact': (
        '.contact-list dt{color:var(--color-muted)}'
        '.form{border:1px solid var(--color-text);border-radius:0;padding:var(--space-24)}'
        '.form input,.form select,.form textarea{border-radius:0}'
    ),
}


def style_answer(group: str) -> dict:
    """The recorded answer to a `style` call for this group."""
    return {'css': STYLE[group]}


def all_styles() -> dict:
    return copy.deepcopy(STYLE)


def review_pass() -> dict:
    """The recorded answer of a reviewer that finds the page good: every score at least the pass line, no fix."""
    return {'schema': '148ai.design_review/1', 'verdict': 'pass',
            'scores': {'identity': 8, 'hierarchy': 8, 'not_a_template': 7}, 'fixes': []}


def review_fix(*, group: str = 'opening', scores=(5, 6, 4), problem: str = 'The hero looks like every other law firm page.',
               change: str = 'Set the hero heading much larger and let it sit against the start edge, with the panel below it.') -> dict:
    """The recorded answer of a reviewer that returns the work: one fix for one group."""
    identity, hierarchy, template = scores
    return {'schema': '148ai.design_review/1', 'verdict': 'fix',
            'scores': {'identity': identity, 'hierarchy': hierarchy, 'not_a_template': template},
            'fixes': [{'group': group, 'problem': problem, 'change': change}]}


def return_edit(group: str = 'opening') -> dict:
    """The recorded answer of the developer to a review return: one edit that applies to stub STYLE[group] and passes the guard."""
    old = STYLE[group].split('}')[0] + '}'
    return {'edits': [{'group': group, 'old': old, 'new': old + '.hero h1{letter-spacing:.01em}'}]}
