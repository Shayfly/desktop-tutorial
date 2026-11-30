"""The legal page of a content site (warehouse 127, acceptance 6; the owner's answer to DECISIONS.md question 13,
2026-11-22, standing release of 2026-11-27).

A site whose business has a domain file gets `public/legal.html`, and a link to it in the home page's footer. The page
holds only what the platform knows, for a visitor:

  * what the site collects -- read from the rendered home page (the fields of the form that hands its text to WhatsApp,
    a cookie window, the fonts loaded from Google), never assumed;
  * who is responsible -- the business name, and the home page, which holds the contact facts the customer gave (this page
    carries no phone or e-mail link of its own, so the gates that judge a business page have nothing to judge on it);
  * the accessibility checks of gate G3 -- named, and what was NOT checked -- only when G3 blocks the delivery (mode block); in
    warn or off mode the page claims nothing;
  * "זה לא ייעוץ משפטי", in plain Hebrew, first on the page. The page speaks about "this site" in the business's voice; advice
    to the owner (that the page is a draft worth a lawyer's reading) is owner-side only (`owner_questions.note`).

The domain's "questions for your lawyer" (section 7 of the domain file) are for the BUSINESS OWNER, not for a visitor (the
owner's decision on the review of #568): they are NOT on the public page. They are kept on the owner's side only, in
`content/legal.json` (which the fixed server does not serve) and in the build evidence, always with the domain file's own
disclaimer: the author is not a lawyer and read no statute, so nothing in them was checked against any law.

It never writes a company number, a regulator, a licence, or the wording of terms, and it says nothing about a fact the
platform does not have (the schema holds no company number, so the page neither gives one nor claims there is none). A domain with no file gets no legal page, and the build evidence says so (`legal.page: null`). Any script but
Hebrew raises LegalNotBuilt: the page's own words exist in Hebrew only (warehouse 129 has not opened another script on
this route).
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Mapping

LEGAL_PAGE = 'public/legal.html'
LEGAL_JSON = 'content/legal.json'
HREF = 'legal.html'
JURISDICTION_BY_SCRIPT = {'hebrew': 'Israel'}
NOT_ADVICE = 'זה לא ייעוץ משפטי.'
# The owner's questions carry the domain files' own disclaimer (docs/domains/*.md, the line that closes section 7).
DISCLAIMER = ('A checklist of questions for the business owner to take to their own lawyer, not legal advice. The author is '
              'not a lawyer and read no statute for it: nothing here was checked against any law, and the items marked '
              '"not verified" in the domain file are not verified either. Each item needs checking by someone qualified '
              'in the business\'s country before it is relied on.')
# The names of the fields the library's contact form renders (section_library.contact), in the customer's words.
# (the labels the visitor reads next to each field)
FORM_FIELDS = {'name': 'שם מלא', 'phone': 'טלפון', 'topic': 'נושא הפנייה', 'message': 'כמה מילים על הפנייה'}
OWNER_NOTE = ('The public legal page is a draft: it only summarises what the site does and what was given about the business, and '
              'is worth going through with a lawyer.')
# The skill units of gate G3 (omni_prod/skill_units): what the page says was checked is this list, in the customer's words.
ACCESSIBILITY_CHECKS = {
    'a11y_alt_text': 'טקסט חלופי לכל תמונה',
    'a11y_contrast': 'ניגודיות מספקת בין הטקסט לרקע',
    'a11y_focus': 'סימון ברור של הרכיב הפעיל כשמנווטים במקלדת',
    'a11y_heading_order': 'סדר תקין של הכותרות',
    'a11y_labels': 'תווית לכל שדה בטופס',
}


class LegalNotBuilt(ValueError):
    """The legal page cannot be written for this script."""


def _units_exist() -> None:
    from ..skill_units import manifest, units
    known = set(units())
    missing = sorted(set(ACCESSIBILITY_CHECKS) - known)
    if missing:
        raise RuntimeError(f'the legal page names accessibility checks that are not skill units: {missing}')
    for unit in ACCESSIBILITY_CHECKS:
        if manifest(unit)['gate'] != 'G3':
            raise RuntimeError(f'the legal page says {unit} is checked by gate G3; its manifest says {manifest(unit)["gate"]}')


_FORM = re.compile(r'<form\b[^>]*\bdata-wa="[^"]*"[^>]*>(.*?)</form>', re.S)
_FIELD = re.compile(r'<(?:input|select|textarea)\b[^>]*\bname="([^"]*)"')


def collects(html: str) -> dict:
    """What the rendered home page does with a visitor's data, read from the page itself: whether it has the form that
    hands its text to WhatsApp (the library's only form) and which fields that form renders (the topic only when the
    business has topics), whether it has the cookie window, and whether it loads fonts from Google (the visitor's browser
    then sends its network address to Google). A field this module has no words for raises: nothing is guessed."""
    form = _FORM.search(html)
    fields = [] if form is None else list(dict.fromkeys(_FIELD.findall(form.group(1))))
    unknown = [f for f in fields if f not in FORM_FIELDS]
    if unknown:
        raise LegalNotBuilt(f'the contact form has fields the legal page has no words for: {unknown}')
    return {'form': form is not None, 'form_fields': fields, 'cookie_window': 'data-148-window="cookie_banner"' in html,
            'osm_map': 'class="map-canvas"' in html,
            'google_fonts': 'fonts.googleapis.com' in html or 'fonts.gstatic.com' in html}


def _groups(domain: dict, script: str | None) -> list[dict]:
    if script not in JURISDICTION_BY_SCRIPT:
        raise LegalNotBuilt(f'the legal page is written in Hebrew only; a {script} page has no jurisdiction mapped')
    from ..domain_registry import LEGAL_EVERYWHERE
    wanted = (LEGAL_EVERYWHERE, JURISDICTION_BY_SCRIPT[script])
    by_heading = {g['heading']: g for g in domain['legal']['groups']}
    missing = [h for h in wanted if h not in by_heading]
    if missing:
        raise LegalNotBuilt(f'{domain["slug"]}: the domain file has no legal group {missing}')
    return [by_heading[h] for h in wanted]


def owner_questions(domain: dict, script: str | None = 'hebrew') -> dict:
    """The domain's questions for the owner's lawyer, for the OWNER only: never rendered on the public page. Carries the
    disclaimer first, and as one block of text to copy."""
    groups = _groups(domain, script)
    lines = [DISCLAIMER, '', f'Questions for my lawyer: {domain["name"]}']
    for g in groups:
        lines += ['', f'{g["heading"]}:'] + [f'- {i}' for i in g['items']]
    return {'for': 'the business owner, not for visitors; not shown on the public page', 'disclaimer': DISCLAIMER,
            'note': OWNER_NOTE,
            'domain_name': domain['name'], 'groups': [{'heading': g['heading'], 'items': list(g['items'])} for g in groups],
            'copy_text': '\n'.join(lines)}


def document(domain: dict, c: dict, html: str, *, script: str = 'hebrew') -> dict:
    """The legal page's public text. `c` is the section library's content (name and the contact facts as the customer
    gave them); `html` is the rendered home page, which says what the site collects. The owner's questions are not in it
    (owner_questions); a script this page has no words for raises, as the questions would."""
    _units_exist()
    _groups(domain, script)                      # the jurisdiction of the script, or LegalNotBuilt: before any text
    seen = collects(html)
    name = c['name']
    paragraphs = []
    if seen['form']:
        shown = ', '.join(FORM_FIELDS[f] for f in seen['form_fields'])
        paragraphs.append(f'באתר הזה יש טופס יצירת קשר. השדות בטופס: {shown}. האתר עצמו לא שומר את מה שנכתב בו. '
                          'כשלוחצים על כפתור השליחה, הדפדפן עובר אל וואטסאפ (שירות של חברת Meta), ומה שנכתב בטופס '
                          'נשלח אליו בכתובת הקישור, כדי לפתוח שיחה עם העסק. גם בלי JavaScript שולח הדפדפן את אותם שדות '
                          'לאותה כתובת.')
    else:
        paragraphs.append('באתר הזה אין טופס ששומר פרטים. מי שרוצה ליצור קשר מתקשר או כותב לפרטים שמופיעים באתר.')
    if seen['cookie_window']:
        paragraphs.append('באתר הזה יש הודעת עוגיות. הבחירה נשמרת בדפדפן של המבקר, לביקור הנוכחי בלבד.')
    if seen['google_fonts']:
        paragraphs.append('האתר הזה טוען גופנים משירות Google Fonts. לכן בכל ביקור הדפדפן פונה לשרתים של Google, וכתובת '
                          'הרשת של המבקר נשלחת אליהם. מה שנעשה בנתון הזה אצל Google נקבע על ידי Google.')
    if seen['osm_map']:
        paragraphs.append('באתר הזה יש מפה. היא נטענת רק אחרי שהמבקר לוחץ על כפתור הצגת המפה, ואז הדפדפן פונה לשרתי '
                          'OpenStreetMap, וכתובת הרשת של המבקר נשלחת אליהם. מה שנעשה בנתון הזה אצל OpenStreetMap נקבע על ידם.')
    paragraphs.append('השרת של האתר הזה רושם כל בקשה אליו ביומן טכני, כולל כתובת הרשת של המבקר. כמה זמן היומן נשמר נקבע '
                      'אצל מי שמארח את האתר.')
    from ..skill_units import gate
    if gate.mode('G3') == 'block':               # the build is not delivered unless every G3 check passed
        access = {'paragraphs': ['האתר הזה עובר, לפני שהוא נמסר, בדיקה אוטומטית של הנקודות האלה, והמסירה נעצרת אם אחת '
                                 'מהן נכשלת:'],
                  'items': list(ACCESSIBILITY_CHECKS.values())
                  + ['לא נבדק: שימוש בקורא מסך, והתאמה מלאה לתקן הנגישות. זו לא הצהרת נגישות רשמית. '
                     'מי שנתקל בקושי בגלישה מוזמן לפנות בפרטי הקשר שבעמוד הבית.']}
    else:                                        # warn or off: nothing blocked the delivery, so nothing is claimed
        access = {'paragraphs': ['העמוד הזה לא טוען שנגישות האתר נבדקה. זו לא הצהרת נגישות רשמית. מי שנתקל בקושי בגלישה '
                                 'מוזמן לפנות בפרטי הקשר שבעמוד הבית.']}
    sections = [
        {'id': 'legal-collected', 'title': 'אילו פרטים האתר אוסף', 'paragraphs': paragraphs},
        {'id': 'legal-responsible', 'title': 'מי אחראי על האתר',
         'paragraphs': [f'האחראי על האתר ועל התוכן שבו הוא {name}. אפשר לפנות אליו בכל נושא שנוגע לפרטים שלכם, '
                        'בפרטי הקשר שבעמוד הבית.']},
        {'id': 'legal-accessibility', 'title': 'נגישות', **access},
    ]
    return {
        'title': 'מידע משפטי ופרטיות',
        'lead': f'מה האתר של {name} אוסף, מי אחראי עליו, ומה נאמר בו על נגישות.',
        'notice': f'{NOT_ADVICE} העמוד הזה מתאר מה שהאתר הזה עושה בפועל ומה שנמסר עליו.',
        'sections': sections,
    }


def files(domain: dict | None, c: dict, html: str, contract: dict, *, script: str = 'hebrew') -> dict[str, str]:
    """{path: text} of the legal page and its data; {} when the business has no domain file. The data file is the owner's
    side: the public document's text, what the site collects, and the owner's questions for a lawyer with their
    disclaimer. The fixed server does not serve it."""
    if domain is None:
        return {}
    from .. import section_library as L
    from ..skill_units import gate
    doc = document(domain, c, html, script=script)
    page = L.legal_page({k: v for k, v in c.items() if k != 'legal_href'}, contract, doc)
    data = {'domain': domain['slug'], 'script': script, 'collects': collects(html), 'document': doc,
            'accessibility_checked': gate.mode('G3') == 'block', 'owner_questions': owner_questions(domain, script),
            'about': 'written by the platform from what the site does and the domain file, at build time; a record of what '
                     'the page was built from, not a file the page reads. The owner_questions are for the business owner '
                     'and are not on the public page.'}
    return {LEGAL_PAGE: page, LEGAL_JSON: json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + '\n'}


def summary(domain: dict | None, produced: Mapping[str, str]) -> dict:
    """For the build evidence: the page, the domain it was derived from, what the site collects, and the owner's
    questions (with their disclaimer), which are not on the page."""
    if domain is None or LEGAL_JSON not in produced:
        return {'page': None, 'why': 'no domain file for this business'}
    data = json.loads(produced[LEGAL_JSON])
    q = data['owner_questions']
    return {'page': LEGAL_PAGE, 'domain': domain['slug'], 'groups': [g['heading'] for g in q['groups']],
            'questions': sum(len(g['items']) for g in q['groups']), 'questions_on_public_page': False,
            'owner_questions': {'file': LEGAL_JSON, 'disclaimer': q['disclaimer'], 'groups': q['groups']},
            'collects': data['collects'],
            'accessibility_checks': sorted(ACCESSIBILITY_CHECKS) if data['accessibility_checked'] else []}


def findings(repository: Mapping[str, str], domain: dict | None, script: str = 'hebrew',
             written: Mapping[str, str] | None = None) -> list[str]:
    """What is wrong with the legal page of a repository, as sentences: a business with a domain and no page, a page
    without the 'not legal advice' line, a page that shows the owner's questions for a lawyer (they are not for visitors),
    a data file without them or without their disclaimer, a home page that does not link to it, a data file that names
    another domain. `written`: the route's own record ({path: sha256}, core.site_legal_written); when it names the page, a page
    with other text is a finding (a model or a repair edited what the platform wrote). A business without a domain must have
    no legal page."""
    page, data = repository.get(LEGAL_PAGE), repository.get(LEGAL_JSON)
    if domain is None:
        return [f'{p} exists but the business has no domain file' for p in (LEGAL_PAGE, LEGAL_JSON) if p in repository]
    out = []
    if not isinstance(page, str):
        out.append(f'{LEGAL_PAGE} is missing: the business reads the domain {domain["slug"]!r}, so its site needs a legal page')
    if not isinstance(data, str):
        out.append(f'{LEGAL_JSON} is missing')
    index = repository.get('public/index.html')
    if isinstance(index, str) and f'href="{HREF}"' not in index:
        out.append(f'the home page does not link to {HREF}')
    from ..section_library import e
    if isinstance(page, str):
        sha = (written or {}).get(LEGAL_PAGE)
        if sha and hashlib.sha256(page.encode('utf-8')).hexdigest() != sha:
            out.append(f'{LEGAL_PAGE} is not the text the platform wrote for this build: it was changed after it was written')
        if NOT_ADVICE not in page:
            out.append(f'{LEGAL_PAGE} does not say {NOT_ADVICE!r}')
        for g in _groups(domain, script):
            leaked = [i for i in g['items'] if e(i) in page]
            if leaked:
                out.append(f'{LEGAL_PAGE} shows the owner\'s question {leaked[0][:60]!r} of the group {g["heading"]!r}: '
                           'the questions for a lawyer are for the business owner, not for visitors')
                break
    if isinstance(data, str):
        try:
            parsed = json.loads(data)
        except ValueError:
            parsed = None
        if not isinstance(parsed, dict):
            out.append(f'{LEGAL_JSON} is not a JSON object')
            return out
        if parsed.get('domain') != domain['slug']:
            out.append(f'{LEGAL_JSON} names the domain {parsed.get("domain")!r}, not {domain["slug"]!r}')
        q = parsed.get('owner_questions')
        if not isinstance(q, dict) or 'not a lawyer' not in str(q.get('disclaimer')) or 'read no statute' not in str(q.get('disclaimer')):
            out.append(f'{LEGAL_JSON} has no owner_questions with the disclaimer (the author is not a lawyer and read no statute)')
        else:
            have = {i for g in q.get('groups') or () for i in g.get('items') or ()}
            for g in _groups(domain, script):
                lacking = [i for i in g['items'] if i not in have]
                if lacking:
                    out.append(f'{LEGAL_JSON} lacks the question {lacking[0][:60]!r} of the group {g["heading"]!r}')
                    break
    return out
