"""Product families and which ones the build engine can execute today.

The classifier is deterministic (keywords in Hebrew and English, tolerant of
common misspellings). `EXECUTABLE` is the truth about the engine: only web
applications/websites have a verified execution path (Golden E2E). Every other
family is recognized and planned, and its plan reports the capability gap
instead of pretending to build it.
"""
from __future__ import annotations

import re

FAMILIES = ('web_app', 'website', 'mobile_app', 'game', 'ai_agent', 'automation', 'api_integration', 'media',
            '3d_experience')
# 'game' (the owner, 2026-11-27, answer 11): executable only together with its profile (output_profile) and only for an
# account the output rollout lets through (feature_flags.output_rollout; OMNI_OUTPUT_GAME, off by default).
EXECUTABLE = {'web_app', 'website', 'game'}
# The families whose execution depends on the output rollout (feature_flags.output_rollout): the ONE list the planner, the
# feasibility check, the A0 router (output_profile.route) and build admission all read. Anything else in EXECUTABLE is
# always executable. `output_profile.executable_for(account)` is the planner's answer for one account: with the rollout
# closed it is exactly the set main had before games (a game: "not executable in this release", outcome UNSUPPORTED, 409
# capability_not_feasible).
ROLLOUT_GATED = frozenset({'game'})
_ALWAYS_EXECUTABLE = frozenset(EXECUTABLE) - ROLLOUT_GATED


OUTPUT_TYPE_PREFIX = 'Output type v1: '


def output_type_line(family: str) -> str | None:
    """The line discovery.requirements_text writes into the approved brief block for a rollout-gated family (a game), and
    for no other: a site's or an app's approved prompt is byte for byte what it was. The m5 build contract reads it back
    (read_output_type) so the family the customer approved travels with the contract to the worker."""
    if family not in ROLLOUT_GATED:
        return None
    import json
    return OUTPUT_TYPE_PREFIX + json.dumps({'version': 1, 'family': family}, separators=(',', ':'))


_OUTPUT_TYPE_LINE = re.compile(re.escape(OUTPUT_TYPE_PREFIX.strip()) + r'\s*(\{[^{}]*\})')


def read_output_type(full_prompt: str) -> str:
    """The rollout-gated family an approved prompt says, '' when it says none. Read ONLY from the line that stands DIRECTLY
    after the last server-written approved-brief marker (discovery.requirements_text writes it first in the block): a
    customer's value further down the block (audience, main action, facts) that contains the same words is not read. A
    marker typed inside a customer's own text can still put a line there; build admission is the backstop for that
    (investor_app._require_output_family compares the contract's family with the one the approved brief classifies to)."""
    import json
    from ..persistence import _MARKER
    flat = ' '.join((full_prompt or '').split())
    markers = list(_MARKER.finditer(flat))
    if not markers:
        return ''
    rest = flat[markers[-1].end():].lstrip()
    m = _OUTPUT_TYPE_LINE.match(rest)
    if m is None:
        return ''
    try:
        family = json.loads(m.group(1)).get('family')
    except ValueError:
        return ''
    return family if family in ROLLOUT_GATED else ''


# "שיר" (a song) as a WORD: alone or after one Hebrew prefix letter ("השיר", "לשיר", "ושיר", "בשיר"), never the tail
# of another word. Production 2026-11-17, "148 דלתות": the owner pasted a full brief for a doors company's site; its
# line "טון: ישיר, מקצועי" (a DIRECT tone) matched "שיר", the request was classified as media and refused with "שיר,
# סרטון או מוזיקה עוד לא" -- and the site was then built from the one word "אתר".
_SONG = r'(?<![א-ת])[הבלו]?שיר(?:ים)?(?![א-ת])'

# The words by which a request names a website or its page. A family the engine cannot build is refused when the
# customer ASKS for it (a request verb, or the product the message opens with) or when nothing in the message names a
# site; a brief that describes a page and mentions a video in passing is a website.
_NAMES_A_SITE = re.compile(r'אתר|דף נחיתה|דף (?:סטטי|מכירה|הבית)|מבנה הדף|landing page|web ?site|web ?page', re.I)

# What makes a request an application rather than a site: something it manages, records or lets users do.
# Whole words only (Hebrew prefixes allowed): "כפתורים" (buttons) is not "תורים" (appointments).
_APP_CUES = re.compile(r'(?<![\w֐-׿])[הובשלמכ]{0,2}(?:ניהול|מערכת(?!\s+ה?(?:שעות|שיעורים))|הרשמה|להירשם|נרשמות|נרשמים|'
                       r'מנויים|מנוי|הזמנות|הזמנה אונליין|תורים|תור|לקבוע תור|רישום|מאגר|טבלה|טופס להוספת|להוסיף|'
                       r'לעדכן|למחוק|לבטל|מבטלות|מבטלים|להשאיל|השאלה|ניקוד|כניסה למשתמשים|התחברות|dashboard|crm|'
                       r'booking|manage|login)(?![\w֐-׿])', re.I)
# A business that gives its phone or street is describing itself for a site ("האטליז של סבא שמעון, רחוב ..., טלפון").
_BUSINESS_FACTS = re.compile(r'(?<!\d)0\d{1,2}[- ]?\d{3}[- ]?\d{4}(?!\d)|(?<![\w֐-׿])(?:רחוב|רח\'|שדרות)\s', re.I)

_NEGATION = re.compile(r'(?:בלי|ללא|אין|לא|without|no)\s+(?:\S+\s+){0,2}$', re.I)


# What only a game that is PLAYED has: a hero that jumps, levels, lives, enemies, things to collect, a goal. Production
# 2026-11-30 22:09Z (prj_1OUkjJ1E02UHlQ): the owner described a platformer in full ("קוף ... קופץ בין פלטפורמות", "5 שלבים",
# "3 לבבות", "נחשים") and ended with "טבלת ניקוד"; "ניקוד" is an app cue (score keeping for a board-game app), so the game
# was skipped, nothing matched, and the request fell to the web-app default: the conversation asked about personal data and
# a content site. A request that names a game AND describes how it is played is a game whatever its app cues say; "ניקוד"
# alone, or "אפליקציה לניהול ניקוד במשחקי לוח", is still not one.
_PLAY_CUES = (
    r'קופץ|קופצת|לקפוץ|קפיצ|jump', r'שלבים|שלב\b|levels?\b|stages?\b', r'לבבות|חיים\b|lives\b|hearts?\b',
    r'נחשים|נחש\b|אויבים|אויב\b|מפלצות|enem(?:y|ies)|snakes?\b|monsters?', r'פלטפורמ|platform',
    r'לאסוף|אוסף|בננות|מטבעות|coins?\b|collect', r'דגל|סוף השלב|boss|בוס\b', r'מכשולים|obstacles?',
    r'הגיבור|דמות|hero\b|player\b|שחקן',
)


def _plays_like_a_game(t: str) -> bool:
    """At least three DIFFERENT kinds of play cue in the text (see _PLAY_CUES)."""
    return sum(1 for rx in _PLAY_CUES if re.search(rx, t, re.I)) >= 3


def _describes_a_game_unnamed(t: str) -> bool:
    """Five DIFFERENT kinds of play cue: a game described in full without ever using a game word."""
    return sum(1 for rx in _PLAY_CUES if re.search(rx, t, re.I)) >= 5


def _asks_for_an_app(t: str) -> bool:
    """An app cue the request asks FOR -- "בלי טופס הרשמה" (no sign-up form) names a cue and asks for none of it."""
    return any(not _NEGATION.search(t[max(0, m.start() - 40):m.start()]) for m in _APP_CUES.finditer(t))


_RULES = (
    ('game', r'(משחק|גיים|game\b|games\b|platformer|multiplayer|מולטיפלייר|שלבים במשחק)'),
    ('3d_experience', r'(תלת[- ]?מימד|\b3d\b|three\.?js|מודל תלת)'),
    ('mobile_app', r'(אפליקציה (?:לנייד|לטלפון|לאייפון|לאנדרואיד)|אפליקצי[הת] מובייל|\bios\b|android|אנדרואיד|app store|play store|mobile app)'),
    ('media', r'(סרטו[ןנ]|וידאו|וידיאו|video|פודקאסט|podcast|מוזיקה|' + _SONG + r'|music|קריינות|voice ?over)'),
    ('automation', r'(אוטומצי|automation|workflow|זרימת עבודה|תזמון אוטומטי|zapier|n8n|כל בוקר שלח)'),
    ('ai_agent', r'(סוכן ai|ai agent|צ\'?אטבוט|chatbot|בוט שעונה|assistant bot)'),
    ('api_integration', r'(\bapi\b(?! key)|webhook|אינטגרציה|integration with|לחבר ל)'),
    ('website', r'(דף נחיתה|landing page|אתר תדמית|אתר אינטרנט|אתר לחברת|אתר של חברת|אתר לעסק|אתר לחנות|portfolio|תיק עבודות|בלוג|blog|website)'),
)

# Match the requested deliverable immediately after a creation/request verb.
# Feature keywords later in the sentence cannot change this product family.
_REQUEST = (r'(?:\b(?:build|create|make|generate|develop)\b|'
            r'\b(?:i\s+)?want(?:\s+to\s+(?:build|create|make|generate|develop))?\b|'
            r'אני רוצה(?:\s+(?:לבנות|ליצור))?|לבנות|ליצור|בנה|בני|צור|צרי)'
            r'\s+(?:(?:me|a|an|the|new|responsive|simple|modern|public|internal|static|לי)\s+)*')
_PRODUCTS = (
    ('game', r'(?:(?:2d|3d)\s+)?games?\b|משחק'),
    ('website', r'websites?\b|site\b|landing page\b|portfolio\b|blog\b|אתר|דף נחיתה|דף(?![\w֐-׿])|תיק עבודות|בלוג'),
    ('web_app', r'web (?:app(?:lication)?|dashboard)\b|saas\b|אפליקציית ווב|יישום ווב'),
    ('mobile_app', r'(?:mobile|native|ios|android)\s+app(?:lication)?\b|'
                   r'אפליקציה (?:לנייד|לטלפון|לאייפון|לאנדרואיד)|אפליקציית מובייל'),
    ('ai_agent', r'ai agent\b|chatbot\b|assistant bot\b|סוכן\s+ai|צ\'?אטבוט'),
    ('automation', r'automation\b|workflow\b|אוטומציה|זרימת עבודה'),
    ('api_integration', r'(?:api\s+)?integration\b|webhook\b|אינטגרציה'),
    ('media', r'video\b|podcast\b|music\b|image\b|texture\b|audio\b|voice ?over\b|'
              r'סרטון|וידאו|וידיאו|פודקאסט|מוזיקה|' + _SONG + r'|תמונה|טקסטורה|קריינות'),
    ('3d_experience', r'3d\s+(?:scene|model|experience|mesh)\b|'
                      r'(?:מודל|סצנה|חוויה)\s+תלת[- ]?מימד'),
)


def _norm(text: str) -> str:
    t = (text or '').lower()
    t = re.sub(r'(.)\1{2,}', r'\1\1', t)          # "סרטוןןן" -> "סרטוןן"
    return t.replace('אפלקציה', 'אפליקציה').replace('אפליקציא', 'אפליקציה').replace('משחר', 'משחק')


# Greetings and articles a request may open with, before the product it names.
_LEAD = re.compile(r'^\W*(?:(?:שלום|היי|הי|אהלן|בוקר טוב|ערב טוב|hi|hello|hey)\W+)*(?:(?:me|a|an|the|new|simple|לי)\s+)*', re.I)
# The products a request may OPEN with. Media without "image"/"texture": a photo's caption ("תמונה של החנות") is not
# a request for a media product.
_LEADING = tuple((f, p) for f, p in _PRODUCTS if f != 'media') + (
    ('media', r'video\b|podcast\b|music\b|audio\b|voice ?over\b|סרטון|וידאו|וידיאו|פודקאסט|מוזיקה|' + _SONG + r'|קריינות'),)


def _explicit(t: str) -> list[tuple[int, str]]:
    """(position, family) for every product the customer explicitly asked for with a request verb ("תבנה לי משחק",
    "I want a website"). Feature words later in the sentence never count."""
    explicit = []
    for family, product in _PRODUCTS:
        for match in re.finditer(_REQUEST + '(?:' + product + ')', t, re.I):
            clause = re.split(r'[.;!?\n,]|\b(?:and|but|instead)\b|אבל|אלא', t[:match.start()])[-1]
            if re.search(r"\b(?:not|never|don't|dont)\b|(?:^|\s)(?:לא|אל)(?:\s|$)", clause):
                continue
            explicit.append((match.start(), family))
    return explicit


def _opening(t: str) -> str | None:
    """The product a request OPENS with, after a greeting ("שלום, אתר לעסק שלי" -> website), or None.

    Warehouse 69 (2026-11-15): "אתר לחנות משחקים" is a website and "אתר לאולפן מוזיקה" is a website, so the router
    never refuses a shop that sells games or a studio that records music. Hebrew requests often have no verb: the
    first word is the deliverable."""
    start = _LEAD.match(t).end()
    for family, product in _LEADING:
        if re.match('(?:' + product + ')', t[start:], re.I):
            return family
    return None


# A brief that opens with the word "משחק" / "game" as its own word (not "משחקי לוח"), after a greeting, a label ("בריף:") or quotes, says its product first.
# The owner's football brief (2026-12-16) opens "משחק: \"ליגת הכוכבים\"" and names a live table; "טבלה" is an app cue, so it was classified web_app and built
# as a site that asked about sign-in. ONLY inside the free-conversation flag (FC owner): a brief such as "משחק כדורגל שכונתי: אפליקציה לניהול הקבוצה,
# רישום שחקנים ותשלומי דמי חבר" is a real app that opens with the same word, and every other account and the flag off stay as they were. The general
# difference between a game and an app that merely opens with the word belongs to the model-led design, not here (open).
_OPENS_WITH_A_GAME = re.compile(r'[\W_]*(?:(?:שלום|היי|הי|אהלן|hi|hello|hey|הנה\s+הבריף|בריף|brief)[\W_]+)*(?:game\b|משחק(?![א-ת]))', re.I)


def _opens_with_a_game(t: str) -> bool:
    from . import free_conversation as _FC
    return _FC.scoped() and bool(_OPENS_WITH_A_GAME.match(t))


def classify_family(text: str) -> str:
    """The family of a request. The owner, 2026-12-20 ("כרגע המשחק... לא מתעסק בתלת מימד"): a 3D request that names PLAY ("3D shooter",
    "יריות בתלת מימד", a 3D platformer) is a game, built in 2D with one line saying so, never the 3D refusal. A 3D scene or model stays 3D."""
    family = _classify_family(text)
    if family == '3d_experience' and _PLAYS_PRODUCT.search(text or ''):
        return 'game'
    return family


def _classify_family(text: str) -> str:
    t = _norm(text)
    explicit = _explicit(t)         # the explicitly requested product wins over incidental feature keywords
    if explicit:
        first = min(explicit, key=lambda match: match[0])[1]
        # "אני רוצה אתר שבו מתאמנות נרשמות לשיעור ומבטלות" asks for a site that RUNS something: an app
        # (classification corpus 2026-11-17)
        return 'web_app' if first == 'website' and _asks_for_an_app(t) else first
    # Production 2026-12-01 14:10Z (prj_wmXPt9IRA23zbg, the owner's "הקופיף והבננות"): a platformer described in full --
    # hero, jump, 5 levels, 3 hearts, snakes, bananas, a flag, a time limit -- and never the word "משחק". No rule matched,
    # the default was web_app, and the chat asked about personal data and a content site. Five different play cues in a
    # text that names no site and asks for no product are a game, whatever word is missing.
    if _describes_a_game_unnamed(t) and not _NAMES_A_SITE.search(t):
        return 'game'
    for family, pattern in _RULES:
        if re.search(pattern, t, re.I):
            if family == 'game' and _opens_with_a_game(t):
                return 'game'          # the brief OPENS with the product ("משחק: ..."): a league table or a list in it does not make it an app
            if family == 'game' and _asks_for_an_app(t) and not _plays_like_a_game(t):
                continue                       # "אפליקציה לניהול ניקוד במשחקי לוח" manages scores; it is no game
            # the product the request opens with resolves a conflict between keyword cues ("אתר לחנות משחקים" is
            # not a game). A request with no cue keeps the web_app default as before: "אתר לניהול ספרייה עם מנויים"
            # stays web_app (tests/test_discovery_and_approval.py relies on it), and both families are built.
            opening = _opening(t)
            if opening is None and family not in _ALWAYS_EXECUTABLE and _NAMES_A_SITE.search(t):
                return 'website'           # a passing word in a text that describes a site is not a request for it
            return opening or family
    # Conversation rehearsal 2026-11-17: "אתר לאטליז "בשר השכונה"..." matched no rule and became a web APP --
    # internal audience, records, CRUD acceptance -- and so did the owner's "אתר" for 148 דלתות. A request that opens
    # with "אתר", or that describes a page ("מבנה הדף", "דף סטטי"), is a website unless it names a system to run.
    if not _asks_for_an_app(t) and (_opening(t) == 'website' or _NAMES_A_SITE.search(t) or _BUSINESS_FACTS.search(t)):
        return 'website'
    return 'web_app'


# The owner, 2026-12-05: "it is not supposed to be rules, it is supposed to be a free conversation". The family of a NEW
# request is what the conversation model read in the whole message (its product_family), stored once on the brief under
# this hint; every later reader takes it from there instead of guessing again from words. The rules above remain only
# for a brief the model never read (the deterministic route), and that is logged where it is decided.
FAMILY_HINT = 'output_family'


def brief_family(brief) -> str:
    """The brief's product family: the one the model decided when the request arrived, else the rules over its prompt."""
    hints = getattr(brief, 'hints', None) or {}
    stored = hints.get(FAMILY_HINT)
    if stored is not None and stored not in FAMILIES:
        raise ValueError(f'unknown stored output family {stored!r}')
    return stored or classify_family(getattr(brief, 'prompt', '') or '')


def requested_family(text: str) -> str | None:
    """The family the customer explicitly asked to have built: a request verb + product, or the product the message
    opens with. None when products are only mentioned in passing ("המטרה: למכור משחקים לילדים") or the message is a
    photo's caption ("תמונה של החנות"). The router uses it on a project that already has a brief, so a passing word
    never restarts or refuses the project."""
    t = _norm(text)
    explicit = _explicit(t)
    if explicit:
        return min(explicit, key=lambda match: match[0])[1]
    return _opening(t)


def named_family(text: str) -> str | None:
    """The family only when the text actually names a product; None for a follow-up such as an answer.
    A bare "דף" names a product only when it is asked for ("תבנה לי דף") or opens the message: "בראש הדף" in an answer
    is a place on the page, not a new product (found 2026-11-17 when "דף" became a website word)."""
    t = _norm(text)
    named = [p for f, p in _PRODUCTS]
    named[[f for f, _ in _PRODUCTS].index('website')] = _PRODUCTS[[f for f, _ in _PRODUCTS].index('website')][1].replace(
        '|דף(?![\\w֐-׿])', '')
    if (any(re.search(product, t, re.I) for product in named) or any(re.search(p, t, re.I) for _, p in _RULES)
            or _explicit(t) or _opening(t)):
        return classify_family(text)
    return None


_ENGINES = re.compile(r'(?<![\w])(?:unreal|unity|godot)(?![\w])', re.I)


def is_game_request(text: str) -> bool:
    """True only when the text asks for a game or a 3D experience: the classifier says so (an explicit request verb + a
    game, or a game cue in a text that opens with no other product). A site brief that merely MENTIONS a game ("כפתור
    שמוביל לעמוד המשחק", "אחרי שהמשחק ייבנה") is a website and asks for no game, no 3D model, no texture and no audio
    (the owner's live test, 2026-11-30: a content site for an ice-cream shop was refused "3D game target")."""
    family = classify_family(text)
    if family in ('game', '3d_experience'):
        return True
    return family not in ('website',) and bool(_ENGINES.search(text or ''))


_THREE_D = re.compile(r'(?<![\w])3d(?![\w])|תלת[\s\u05be\-]*(?:ממד|מימד)\w*|three\.?js|(?<![\w])3[\s-]?dimension\w*', re.I)


def is_3d_request(text: str) -> bool:
    """True when a text that is not a website asks for something in 3D ("תלת ממדי", "תלת־ממד", "3D"). Kept apart from the
    game test: a model or a scene is 3D without being a game. A site's passing mention is no request (a site is a site)."""
    return classify_family(text) != 'website' and bool(_THREE_D.search(text or ''))


# The owner's 2D game "שליח הכוכבים" (2026-12-20) and the coordinator's rule after two reviews of #840: main's reading is the default -- a
# game request with a 3D token anywhere is 3D -- with exactly these limits, each one a rule and not a word list:
#   - a 3D token that is NEGATED within a few words before it ("לא/בלי/ללא/שלא/אין ... תלת מימד", "not/no/without/don't want ... 3D") is not one;
#   - a 3D token said as an APPEARANCE within a few words before it ("נראה/שנראות ... תלת ממדיות", "במראה של ... 3D", "אפקט תלת ממד", "looks 3D")
#     is not one (kept from the first review: "אסטרואידים נראים כמו כדורים תלת ממדיים" is a 2D game);
#   - a 2D statement wins only when no 3D token remains ("3D game, not a 2D one" and "fully 3D world with 2D menus" are 3D); negation strips 2D too;
#   - first-person is 3D only as a term of play (FPS, first-person shooter / game / view / camera, "יריות / משחק / מבט / מצלמה בגוף ראשון"), never
#     a story told in the first person.
# No game noun is needed: a genre word ("3D shooter", "יריות בתלת מימד") is a game request by itself (is_game_request / is_3d_request decide that).
_3D_WORD = (r'(?:3[\s-]?d|three[\s-]?dimensional|three\s+dimensions|3\s+dimensions|'
            r'[בהול]?תלת[\s\u05be\-]*(?:ממד|מימד)(?:י|ית|יים|יות|ייים)?|[בהול]?שלושה\s+(?:ממדים|מימדים)|'
            # Arabic (the coordinator, 2026-12-20; the words of free_conversation._WIDE_TOPICS): "ثلاثية الأبعاد", "ثلاثي الأبعاد", "بالأبعاد الثلاثية"
            r'ثلاثي(?:ة)?\s+ال[أا]بعاد|ثلاثية|بال[أا]بعاد\s+الثلاثية)')
_3D_TOKEN = re.compile(r'(?<![\w])' + _3D_WORD + r'(?![\w])', re.I)
_NEGATOR = re.compile(r'(?:^|\s)(?:לא|בלי|ללא|שלא|שבלי|אין|ואין|ולא|not|no|without|non|never|don\'?t|doesn\'?t|do\s+not|لا|بدون|ليس|ليست|غير|بلا|دون)(?=\s|$)', re.I)
_APPEARANCE = re.compile(r'(?:^|\s)(?:ש?נרא(?:ה|ים|ית|ות|ת)|במראה|מראה|אפקט|looks?|looking|effect|تبدو|يبدو)(?=\s|$)', re.I)
_FIRST_PERSON = re.compile(r'(?<![\w])fps(?![\w])|first[\s-]?person\s+(?:shooter|game|view|camera|perspective)|'
                           r'(?:יריות|משחק|מבט|מצלמה|תצוגה|נקודת\s+מבט)\s+(?:\S+\s+)?בגוף\s+ראשון', re.I)
_CLAUSE_START = re.compile(r'[.!?;,:()\n]')
_WINDOW_WORDS = 4


def _counted(text: str, match) -> bool:
    """A token that no negation and no appearance word governs, in the few words before it in its own clause."""
    before = _CLAUSE_START.split(text[:match.start()])[-1].split()[-_WINDOW_WORDS:]
    window = ' ' + ' '.join(before) + ' '
    return not (_NEGATOR.search(window) or _APPEARANCE.search(window))


def asks_for_3d_game(text: str) -> bool:
    """True when the customer's words ask for 3D, by the rule above. Bounded: one pass per token over the text."""
    said = text or ''
    if any(_counted(said, m) for m in _3D_TOKEN.finditer(said)) or _FIRST_PERSON.search(said):
        return True                                    # a counted 3D token: 3D, whatever 2D words are there
    return False                                       # no counted 3D token: 2D (a 2D word, a negated or an apparent 3D one, or none)


# The owner, 2026-12-20 ("כרגע המשחק... לא מתעסק בתלת מימד"): for now every GAME is built in 2D. A game is never planned as 3D; when its words ask for
# 3D (asks_for_3d_game, above), the summary says so in one line (conversation.supervisor._game_3d_note) and the game is built in 2D. A 3D
# experience that is no game (a model, a scene, a viewer) keeps is_3d_request.
# Words of PLAY: they name a game wherever they stand, and an object head never cancels them ("a viewer for a racing game" is a game).
_PLAY_WORDS = (r'(?<![\w\u0590-\u05ff])[הבלמו]?משחק|\bgames?\b|shooter|platformer|\bracer\b|\bracing\b|(?<![\w])fps(?![\w])|'
               r'first[\s-]?person|[הבלמו]?יריות|פלטפורמ|'
               r'لعبة|ألعاب')
# game genres that name no play word (the coordinator, 2026-12-20): "3D chess", "פאזל תלת מימדי" are games, built in 2D. A race is one of them
# ("מירוץ", "מרוץ", "מירוצים", "מרוצי"; never "מרוצים", which is "satisfied"; the coordinator, 2026-12-21). A genre word is the PRODUCT unless it is
# the object of a model, viewer or configurator right next to it (_is_object_of_a_head).
_GENRE_WORDS = (r'\bchess\b|\btetris\b|\bpuzzles?\b|\bsnake\b|\bquiz(?:zes)?\b|\bsudoku\b|\btrivia\b|'
                r'[הבלמו]?פאזל|[הבלמו]?שחמט|[הבלמו]?טטריס|[הבלמו]?סנייק|[הבלמו]?חידון|[הבלמו]?סודוקו|[הבלמו]?טריוויה|'
                r'(?<![א-ת])[הבלמו]?מי?רו(?:ץ|צי)(?![א-ת])|(?<![א-ת])[הבלמו]?מירוצים(?![א-ת])|'
                r'شطرنج|تتريس|لغز|ألغاز|ثعبان|سودوكو|مسابقة')
_PLAYS = re.compile(_PLAY_WORDS + '|' + _GENRE_WORDS, re.I)
_PLAY_ONLY = re.compile(_PLAY_WORDS, re.I)
_GENRE_ONLY = re.compile(_GENRE_WORDS, re.I)
# a word that names a model, a viewer or a configurator of something (a head); "role model", "fashion models", "model students", "model railway"
# are not one. Hebrew heads with the prefix ב or ו ("בסצנה", "ומודל") are not heads either: in a scene / and a model.
_HEAD_EN = r'models?|viewers?|configurators?|scenes?|renders?|catalogs?|visuali[sz]\w*'
_HEAD_HE = r'[הל]?(?:מודל|מציג|קונפיגורטור|סצנה|קטלוג)(?:ים|ות)?'
_HEAD_AR = r'(?:ال)?(?:نموذج|عارض)'
_HEAD_TOKEN = re.compile('(?:' + _HEAD_EN + '|' + _HEAD_HE + '|' + _HEAD_AR + ')', re.I)
_GENRE_TOKEN = re.compile('(?:' + _GENRE_WORDS + ')', re.I)
_NOT_A_HEAD_AFTER = frozenset(('role', 'fashion', 'super'))
_NOT_A_HEAD_BEFORE = frozenset(('students', 'student', 'railway', 'railways', 'train', 'trains'))
# The coordinator, 2026-12-21: the default is game, as in main; a genre word is the OBJECT of a head only on strong evidence, and in doubt it stays
# a game. Evidence (a): a head BEFORE the genre word, right next to it or with a preposition (of, for, של, a ל- word) and up to three words between;
# (b): a head AFTER it, as a compound: the genre word, at most one word, the head ("chess set viewer"). A connector or a preposition after the
# genre word ("with", "in", "against", "מול", a word that opens with ש) starts another clause: no evidence. A comma, a semicolon, a full stop, a
# slash, an ampersand or a dash between them ends the phrase. Work is bounded: at most _MAX_GENRE_MATCHES genre words are examined, each in a window of
# _LOCAL characters around it (never a pass over the whole text), so the cost is linear in the length of the text.
_LOCAL = 300
_MAX_GENRE_MATCHES = 6
_BREAK = re.compile(r'[.!?;,:()\n&/\u2014\u2013"]|\s-+\s')
_CONNECTORS = frozenset(('with', 'where', 'that', 'which', 'who', 'about', 'from', 'including', 'plus', 'and', 'or', 'in', 'inside', 'against', 'vs',
                         'on', 'showing', 'at', 'by', 'עם', 'מול', 'בתוך', 'על', 'וגם', 'مع', 'حيث', 'عن', 'التي', 'الذي'))
_PREPOSITIONS = frozenset(('of', 'for', 'to', 'של'))
_ARTICLES = frozenset(('a', 'an', 'the'))


def _words(piece: str) -> list:
    piece = re.sub(r'[-_\u05be]+', ' ', _3D_TOKEN.sub(' ', piece))
    return [w for w in piece.split() if w.lower() not in _ARTICLES]


def _opens_a_clause(word: str) -> bool:
    low = word.lower()
    return low in _CONNECTORS or (word[:1] == 'ש' and len(word) > 1 and low not in _PREPOSITIONS
                                  and not _GENRE_TOKEN.fullmatch(word) and not _HEAD_TOKEN.fullmatch(word))


def _is_head(words: list, i: int) -> bool:
    if not _HEAD_TOKEN.fullmatch(words[i]):
        return False
    if i and words[i - 1].lower() in _NOT_A_HEAD_AFTER:
        return False
    return not (i + 1 < len(words) and words[i + 1].lower() in _NOT_A_HEAD_BEFORE)


def _is_object_of_a_head(text: str, genre) -> bool:
    """True when a head stands next to this genre match on strong evidence (see above); in doubt False (the genre word names the product)."""
    g0, g1 = genre.span()
    if genre.group(0)[:1] == 'ו' and len(genre.group(0)) > 1:
        return False                                      # "ושחמט": "and chess"
    before = _words(_BREAK.split(text[max(0, g0 - _LOCAL):g0])[-1])
    after = _BREAK.split(text[g1:g1 + _LOCAL])[0]
    after = _words(after if (not after or after[:1].isspace()) else after.split(None, 1)[1] if ' ' in after else '')
    if after and _opens_a_clause(after[0]):
        return False
    window = before[-6:]
    for i in range(len(window) - 1, -1, -1):              # (a) a head before the genre word
        if not _is_head(window, i):
            continue
        between = window[i + 1:]
        if not between:
            return True
        if any(_opens_a_clause(w) for w in between):
            return False
        if len(between) <= 4 and (between[0].lower() in _PREPOSITIONS or between[0][:1] in ('ל', 'ل')):
            return True
    if after and _is_head(after, 0):                      # (b) a head right after it
        return True
    return bool(len(after) > 1 and after[0].lower() not in _PREPOSITIONS and _is_head(after, 1))


# a word of play that names the product ("a game studio", "a game company" are not a game)
_NOT_A_GAME_NOUN = r'(?!\s+(?:studios?|company|companies|developers?|engines?|stores?|shops?))'
_PLAYS_PRODUCT_PLAY = re.compile(_PLAY_ONLY.pattern.replace(r'\bgames?\b', r'\bgames?\b' + _NOT_A_GAME_NOUN), re.I)


class _PlaysProduct:
    """search() -> a match when a play word, or a genre word that is not the object of a model/viewer/configurator next to it, names the product."""

    @staticmethod
    def search(text):
        text = text or ''
        play = _PLAYS_PRODUCT_PLAY.search(text)
        if play:
            return play                                   # a play word always wins over a head
        seen = 0
        for genre in _GENRE_ONLY.finditer(text):
            seen += 1
            if seen > _MAX_GENRE_MATCHES or not _is_object_of_a_head(text, genre):
                return genre                              # no evidence (or too many words to weigh): the default, a game
        return None


_PLAYS_PRODUCT = _PlaysProduct()


def is_a_game(text: str) -> bool:
    """A game, by its family or by a word of play (a genre is enough: "3D shooter"); a 3D viewer or scene is not one."""
    return classify_family(text) == 'game' or (is_game_request(text) and bool(_PLAYS_PRODUCT.search(text or '')))


def plans_3d(text: str) -> bool:
    """What the planner reads: never True for a game (2D only, the owner's decision of 2026-12-20); a 3D experience that is no game: is_3d_request."""
    return False if is_a_game(text) else is_3d_request(text)


def executable(family: str) -> bool:
    return family in EXECUTABLE
