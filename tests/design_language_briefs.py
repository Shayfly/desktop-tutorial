"""Three customers' requests for the design-language tests, with what the art director and the copywriter answer for each.

Test doubles, written for the tests: no model is called and none of the three is a real build. The first is the law firm of
tests/fixtures/site_content_bld_b0eb47a5.json (its request is a production row). The bakery and the boxing gym are the
same request and document with the trade's own words in place of the law firm's, so every fact, section and picture slot is equal
on the three pages and what differs between them is the design alone.
"""
from __future__ import annotations

import copy
import json

from tests.test_site_content_engine import CONTENT, PROMPT
from tests.test_site_crew_brief import good_brief

# the words that carry the trade, longest first where one holds another; applied to the request and to the document alike
_BAKERY = (
    ('משרד עורכי דין "כהן ושות׳ – דיני עבודה"', 'מאפיית מחמצת "לחם נעמה"'), ('כהן ושות׳', 'לחם נעמה'),
    ('office@cohen-law.co.il', 'hello@lehem-naama.co.il'),
    ('אתר תדמית למשרד עורכי דין דיני עבודה', 'אתר תדמית למאפיית מחמצת'), ('משרד עורכי דין לדיני עבודה', 'מאפיית מחמצת שכונתית'),
    ('מייצגים עובדים ומעסיקים בדיני עבודה מאז 2008', 'אופים לחם מחמצת בתנור אבן מאז 2008'),
    ('פיטורים שלא כדין', 'לחם שאור כפרי'), ('הטרדה במקום העבודה', 'חלות ליום שישי'), ('זכויות סוציאליות', 'עוגות שמרים'),
    ('ייצוג מעסיקים', 'מגשים לאירוח'), ('3 עורכי דין', '3 אופים'), ('1,500 תיקים', '1,500 כיכרות'),
    ('שיחת ייעוץ, בדיקת מסמכים, ליווי עד סיום ההליך', 'בחירת לחם, הזמנה מראש, איסוף חם מהתנור'),
    ('ייעוץ ראשון', 'סדנת לחם'), ('כמה זמן לוקח הליך', 'כמה זמן נשמר הלחם'), ('האם צריך להגיע למשרד', 'האם צריך להזמין מראש'),
    ('נקי ורציני, כחול כהה ולבן, בלי תמונות מלאי של פטישים', 'חם כמו קמח על שולחן עץ, בלי תמונות מלאי של קרואסונים'),
    ('בלי תמונות מלאי של פטישים', 'בלי תמונות מלאי של קרואסונים'), ('פגישת ייעוץ', 'הזמנת לחם'), ('תחומי התמחות', 'שירותים'),
    ('על המשרד', 'אודות'))
_GYM = (
    ('משרד עורכי דין "כהן ושות׳ – דיני עבודה"', 'מועדון אגרוף "פינה כחולה"'), ('כהן ושות׳', 'פינה כחולה'),
    ('office@cohen-law.co.il', 'ring@blue-corner.co.il'),
    ('אתר תדמית למשרד עורכי דין דיני עבודה', 'אתר תדמית למועדון אגרוף'), ('משרד עורכי דין לדיני עבודה', 'מועדון אגרוף'),
    ('מייצגים עובדים ומעסיקים בדיני עבודה מאז 2008', 'מתאמנים אגרוף בזירה אמיתית מאז 2008'),
    ('פיטורים שלא כדין', 'אימון מתחילים'), ('הטרדה במקום העבודה', 'קרבות אימון'), ('זכויות סוציאליות', 'אגרוף לנוער'),
    ('ייצוג מעסיקים', 'אימון אישי'), ('3 עורכי דין', '3 מאמנים'), ('1,500 תיקים', '1,500 מתאמנים'),
    ('שיחת ייעוץ, בדיקת מסמכים, ליווי עד סיום ההליך', 'חבישת ידיים, עבודה על שק, עלייה לזירה'),
    ('ייעוץ ראשון', 'אימון ראשון'), ('כמה זמן לוקח הליך', 'כמה זמן נמשך אימון'), ('האם צריך להגיע למשרד', 'האם צריך ציוד'),
    ('נקי ורציני, כחול כהה ולבן, בלי תמונות מלאי של פטישים', 'חשוך כמו אולם לפני קרב, בלי תמונות מלאי של שרירים'),
    ('בלי תמונות מלאי של פטישים', 'בלי תמונות מלאי של שרירים'), ('פגישת ייעוץ', 'אימון היכרות'), ('תחומי התמחות', 'שירותים'),
    ('על המשרד', 'אודות'))
_DESIGN_LINE = 'primary colour #1e3a5f; palette #1e3a5f, #ffffff; requested colour description \'כחול כהה, לבן\''


def _said(text: str, words) -> str:
    for old, new in words:
        text = text.replace(old, new)
    return text


def _request(words, style: str) -> str:
    text = _said(PROMPT, words)
    assert _DESIGN_LINE in text
    assert 'Design: style formal;' in text
    text = text.replace('Design: style formal;', f'Design: style {style};')
    return text.replace(_DESIGN_LINE, "requested colour description 'לא ציין'")


def _document(words, sections) -> dict:
    doc = json.loads(_said(json.dumps(CONTENT, ensure_ascii=False), words))
    for key, value in sections.items():
        doc['sections'][key].update(copy.deepcopy(value))
    return doc


_BAKERY_COPY = {
    'hero': {'lead': 'כל כיכר תופחת לילה שלם ונאפית על אבן, מהבצק ועד המדף.',
             'panel_label': 'המאפייה בקצרה', 'panel_figure': {'value': '+1,500', 'caption': 'כיכרות מהתנור'}},
    'services': {'title': 'מה יוצא מהתנור', 'items': [
        {'title': 'לחם שאור כפרי', 'desc': 'קמח מלא, מים ומלח, תפיחה של לילה שלם.'},
        {'title': 'חלות ליום שישי', 'desc': 'חלות קלועות, רכות ומתוקות במידה.'},
        {'title': 'עוגות שמרים', 'desc': 'קינמון, שוקולד או פרג, בבצק חמאה.'},
        {'title': 'מגשים לאירוח', 'desc': 'מגש לחמים וממרחים לשולחן שלם.'}]},
    'about': {'title': 'שלושה אופים ותנור אבן אחד', 'paragraphs': [
        'לחם נעמה היא מאפיית מחמצת בתל אביב, ואופה לחם בתנור אבן מאז 2008.', 'במאפייה עובדים 3 אופים, ועד היום יצאו ממנה יותר מ-1,500 כיכרות.'],
        'facts': [{'label': 'אופים', 'value': 'לחם, חלות ועוגות'}]},
    'process': {'title': 'שלושה צעדים עד הלחם', 'steps': [
        {'title': 'בחירת לחם', 'desc': 'בוחרים כיכר מהרשימה, או שואלים אותנו.'},
        {'title': 'הזמנה מראש', 'desc': 'כותבים לנו מה וכמה, ואנחנו מכינים בצק.'},
        {'title': 'איסוף חם מהתנור', 'desc': 'מגיעים למאפייה ולוקחים את הלחם הביתה.'}]},
    'faq': {'title': 'מה שואלים אותנו ליד הדלפק', 'items': [
        {'q': 'כמה עולה סדנת לחם?', 'a': 'סדנת לחם עולה @price:1.'},
        {'q': 'כמה זמן נשמר הלחם?', 'a': 'לחם שאור נשמר כמה ימים בשקית בד.'},
        {'q': 'האם צריך להזמין מראש?', 'a': 'חלות ומגשים כדאי להזמין מראש בוואטסאפ.'}]},
    'contact': {'lead': 'כתבו לנו כמה פרטים, ונמשיך את השיחה בוואטסאפ.', 'topics': ['לחם שאור כפרי', 'חלות ליום שישי', 'עוגות שמרים', 'מגשים לאירוח', 'אחר']},
}
_GYM_COPY = {
    'hero': {'lead': 'זירה, שקים ומאמן שעומד לידך, מהחבישה הראשונה ועד הפעמון.',
             'panel_label': 'המועדון בקצרה', 'panel_figure': {'value': '+1,500', 'caption': 'מתאמנים בזירה'}},
    'services': {'title': 'ארבע דרכים להיכנס לזירה', 'items': [
        {'title': 'אימון מתחילים', 'desc': 'עמידה, תנועה ומכה ישרה, בקצב שלך.'},
        {'title': 'קרבות אימון', 'desc': 'סיבובים מבוקרים עם מגנים ומאמן בפינה.'},
        {'title': 'אגרוף לנוער', 'desc': 'קבוצה קבועה עם משמעת, תנועה וכבוד.'},
        {'title': 'אימון אישי', 'desc': 'שעה אחת, מאמן אחד, מטרה אחת.'}]},
    'about': {'title': 'שלושה מאמנים וזירה אחת', 'paragraphs': [
        'פינה כחולה הוא מועדון אגרוף בתל אביב, ומתאמנים בו בזירה אמיתית מאז 2008.', 'במועדון 3 מאמנים, ועד היום התאמנו בו יותר מ-1,500 מתאמנים.'],
        'facts': [{'label': 'מאמנים', 'value': 'מתחילים, נוער ולוחמים'}]},
    'process': {'title': 'שלושה סיבובים ראשונים', 'steps': [
        {'title': 'חבישת ידיים', 'desc': 'מתחילים בחבישה נכונה ובחימום קצר.'},
        {'title': 'עבודה על שק', 'desc': 'לומדים מכה ישרה, עמידה ותנועת רגליים.'},
        {'title': 'עלייה לזירה', 'desc': 'מסיימים בסיבוב אחד עם המאמן.'}]},
    'faq': {'title': 'לפני שעולים לזירה', 'items': [
        {'q': 'כמה עולה אימון ראשון?', 'a': 'אימון ראשון עולה @price:1.'},
        {'q': 'כמה זמן נמשך אימון?', 'a': 'אורך האימון תלוי בקבוצה, ונגיד לך אותו מראש.'},
        {'q': 'האם צריך ציוד?', 'a': 'לאימון הראשון מגיעים בבגדי ספורט, ואת השאר נסגור כאן.'}]},
    'contact': {'lead': 'כתבו לנו כמה פרטים, ונמשיך את השיחה בוואטסאפ.', 'topics': ['אימון מתחילים', 'קרבות אימון', 'אגרוף לנוער', 'אימון אישי', 'אחר']},
}

LAW, BAKERY, GYM = 'law', 'bakery', 'gym'
REQUESTS = {LAW: PROMPT, BAKERY: _request(_BAKERY, 'warm'), GYM: _request(_GYM, 'clean')}
_TAGLINES = {BAKERY: 'לחם מחמצת · תל אביב', GYM: 'אגרוף · תל אביב'}
DOCUMENTS = {LAW: CONTENT, BAKERY: _document(_BAKERY, _BAKERY_COPY), GYM: _document(_GYM, _GYM_COPY)}
for _name, _line in _TAGLINES.items():
    DOCUMENTS[_name]['tagline'] = _line
BRIEFS = {
    LAW: good_brief(),
    BAKERY: good_brief(
        idea='שולחן עץ עם קמח: דף חם ורחב שבו כל סעיף מונח כמו כיכר, בלי תמונות מלאי', quote='חם כמו קמח על שולחן עץ', direction='warm',
        palette={'primary': '#8a3b12', 'accent': '#6b4f1d', 'background': '#fdf6e9', 'ink': '#2b1a10'},
        fonts={'display': 'Secular One', 'body': 'Rubik'},
        layout={'hero': 'split', 'services': 'cards', 'process': 'steps', 'faq': 'stacked', 'testimonials': 'grid'}, hero_art='none', placement='full',
        signature='כל סעיף הוא משטח רך ומעוגל, כמו כיכר שהונחה על השולחן', voice='חם ופשוט, בגוף ראשון רבים; מתארים בצק, תנור וריח, בלי מילים גדולות',
        **{'not': ['לא אתר עם תמונות קרואסונים', 'לא חנות מקוונת צפופה']}),
    GYM: good_brief(
        idea='אולם חשוך לפני קרב: דף כהה וצפוף שבו הכותרות פוגעות ראשונות', quote='חשוך כמו אולם לפני קרב', direction='bold',
        palette={'primary': '#5cc8ff', 'accent': '#ffb020', 'background': '#0c1016', 'ink': '#f4f7fa'},
        fonts={'display': 'Heebo', 'body': 'Assistant'},
        layout={'hero': 'banner', 'services': 'list', 'process': 'timeline', 'faq': 'aside', 'testimonials': 'grid'}, hero_art='none', placement='grid',
        signature='כותרות ענק בקצה הדף, כמו שם של מתאגרף על כרזה', voice='קצר וישיר, פונים ליחיד; פעלים בתחילת משפט, בלי הבטחות לתוצאה',
        **{'not': ['לא אתר של חדר כושר נוצץ', 'לא תמונות של שרירים']}),
}

# what the art director names for each when OMNI_SITE_DESIGN_LANGUAGE is on
LANGUAGES = {
    LAW: {'type': 'quiet', 'density': 'regular', 'corners': 'square', 'surface': 'outlined', 'motion': 'still'},
    BAKERY: {'type': 'balanced', 'density': 'airy', 'corners': 'round', 'surface': 'raised', 'motion': 'gentle'},
    GYM: {'type': 'dramatic', 'density': 'compact', 'corners': 'square', 'surface': 'flat', 'motion': 'lively'},
}


def brief(name: str, *, language: bool = True) -> dict:
    """The art director's answer for one request, with its design language or without."""
    out = copy.deepcopy(BRIEFS[name])
    return {**out, 'language': dict(LANGUAGES[name])} if language else out


# The page developer's answer, ONE stylesheet for all three pages: it reads the tokens and names no corner, border or shadow, so
# what differs between two pages is the brief's, never the stylesheet's.
STYLE = {
    'frame': 'h1,h2,h3{font-family:var(--font-display);letter-spacing:0}.site-header{background:var(--color-bg)}',
    'opening': '.hero .lead{font-size:var(--text-20)}',
    'offer': '.card p{color:var(--color-text)}',
    'proof': '.steps p{color:var(--color-text)}',
    'contact': '.contact-list dt{color:var(--color-muted)}',
}


def answers(name: str, *, language: bool = True) -> dict:
    """The scripted provider's answers for one request (tests.test_site_crew_route.Provider.reset)."""
    return {'art_director': [brief(name, language=language)], 'content': [DOCUMENTS[name]],
            **{f'developer_{group}': [{'css': css}] for group, css in STYLE.items()}}
