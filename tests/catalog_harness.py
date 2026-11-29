"""Drives the real content route for a catalog brief without a model: decide() -> fact sheet -> a scripted copy document
(the model's part, neutral Hebrew with no number, price or claim) -> validate -> render -> catalog pages -> repository."""
from __future__ import annotations

import os
from types import SimpleNamespace
from unittest import mock

from omni_prod import site_content as SC
from omni_prod.site_content import agents as A
from omni_prod.site_content import facts as Fx
from omni_prod.site_content import render as R
from omni_prod.site_content import validate as V

FILL = {
    'hero': lambda: {'title': 'ברוכים הבאים', 'lead': 'כאן מוצאים את כל מה שאנחנו מציעים, במקום אחד.', 'cta': 'התקשרו אלינו'},
    'services': lambda: {'title': 'מה אנחנו עושים', 'nav': 'מה יש', 'items': [
        {'title': 'שירות אישי', 'desc': 'מקבלים אתכם בחיוך ועוזרים לבחור.'},
        {'title': 'מקום נעים', 'desc': 'מקום שנעים להגיע אליו.'}]},
    'about': lambda: {'title': 'עלינו', 'nav': 'עלינו', 'paragraphs': ['אנחנו עסק קטן שאוהב את מה שהוא עושה.']},
    'process': lambda: {'title': 'איך זה עובד', 'nav': 'איך', 'steps': [{'title': 'מתקשרים', 'desc': 'שיחה קצרה.'},
                                                                           {'title': 'מגיעים', 'desc': 'באים אלינו.'}]},
    'faq': lambda: {'title': 'שאלות נפוצות', 'nav': 'שאלות', 'items': [{'q': 'איפה אתם?', 'a': 'הכתובת בתחתית הדף.'},
                                                                         {'q': 'אפשר להתקשר?', 'a': 'בוודאי, המספר למעלה.'}]},
    'cta': lambda: {'title': 'נשמח לראות אתכם'},
    'contact': lambda: {'title': 'צרו קשר', 'nav': 'קשר'},
}


def route_for(prompt: str):
    with mock.patch.dict(os.environ, {'OMNI_SITE_LIBRARY': 'on'}):
        return SC.decide(prompt, {'user_id': 'usr_test'}, year='2026')


def document(sheet, offered: dict) -> dict:
    doc = {'schema': '148ai.site_content/1', 'tagline': 'מקום שכיף לחזור אליו', 'description': 'האתר של העסק: מה יש ואיך מגיעים.',
           'sections': {k: FILL[k]() for k, need in offered.items() if need == 'required'}}
    if not sheet.name:
        doc['name'] = sorted(sheet.name_candidates)[0]
    return doc


def build(prompt: str, route=None):
    """(route, sheet, doc, html, pages, files): the whole repository the route writes for this brief."""
    route = route or route_for(prompt)
    assert route.route == SC.ROUTE, route.reason
    sheet = Fx.fact_sheet(route.prompt)
    offered, _ = A.offered_for(sheet, route)
    doc = document(sheet, offered)
    problems = V.blocking(V.validate(doc, sheet, offered, route.outline_titles))
    assert not problems, [(p.path, p.code, p.message) for p in problems]
    html, _ = R.render(doc, sheet, route.contract, expect_fp=route.contract_fp, direction=route.direction, year=route.year,
                       outline_titles=route.outline_titles, order=route.order, windows=route.windows)
    pages = R.catalog_files(doc, sheet, route.contract, direction=route.direction, year=route.year,
                            outline_titles=route.outline_titles)
    spec = SimpleNamespace(acceptance=[SimpleNamespace(id='A1')])
    files = R.repository(doc, sheet, html, spec=spec, contract=route.contract, bound=R.binds(sheet, route.contract, route.year),
                         order_names=[], pages=pages)
    return route, sheet, doc, html, pages, files
