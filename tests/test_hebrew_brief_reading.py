"""How a Hebrew brief is read (planning check of 2026-12-25 on main 6a6a0e8).

Every test goes the real way: the customer's words -> discovery.start (the "you decide" mode) -> requirements_text ->
ProductArchitect.compile. Each pair holds the fault and the reading next to it that must not change."""
from __future__ import annotations

import pytest

from omni_prod import discovery as d
from omni_prod.intake import families as F
from omni_prod.persistence import decision_line
from omni_prod.product_architect import ProductArchitect

ARCHITECT = ProductArchitect()


def plan(text: str, **answers):
    brief = d.start(text, d.RECOMMEND)
    if answers:
        brief = d.answer(brief, answers)
    full = brief.prompt + '\n' + d.requirements_text(brief)
    return brief, full, ARCHITECT.compile(full, project_id='p', contract_version=1)


def kinds(contract):
    return {r.kind for r in contract.infrastructure}


def keys(contract):
    return {r.key for r in contract.capability_plan.requirements}


def sign_in_line(full: str) -> str:
    return next(line for line in full.splitlines() if line.startswith('Sign-in: '))


# ---- 1: a sign-in the customer asked for --------------------------------------------------------
@pytest.mark.parametrize('text', [
    'תבנה לי מערכת לניהול משמרות. כל אחד נכנס עם שם משתמש וסיסמה משלו.',
    'אפליקציה לניהול משימות לצוות, כניסה עם התחברות',
    'מערכת לניהול תורים. צריך להתחבר לפני שרואים את היומן.',
    'Shift planner for my team. Everyone logs in with their own password.',
])
def test_a_sign_in_the_customer_asked_for_is_built(text):
    brief, full, contract = plan(text)
    assert brief.values()['login'] == 'simple'
    assert not sign_in_line(full).startswith('Sign-in: NONE')
    assert 'auth_session' in kinds(contract)


@pytest.mark.parametrize('text', [
    'אתר לחוג שלי בלי התחברות ובלי סיסמאות',
    'אתר לעסק בלי הרשמה, התחברות למערכת וסיסמאות',
    'דף אירוע. אין צורך בהתחברות.',
    'אתר למסעדה, לא צריך להתחבר',
    'אפליקציית רשימת קניות, בלי הרשמה או התחברות',
    'בדף הקפה כתוב: הסיסמה לוויי-פיי נמצאת בדלפק',
    'A menu page, no login and no passwords.',
])
def test_a_refused_or_unasked_sign_in_stays_out(text):
    brief, full, contract = plan(text)
    assert brief.values().get('login') == 'none'
    assert sign_in_line(full).startswith('Sign-in: NONE')
    assert 'auth_session' not in kinds(contract)


# ---- 2: readers without a sign-in do not switch the staff's sign-in off --------------------------
NEWS = 'אתר חדשות. הקוראים קוראים בלי הרשמה, בלי סיסמאות. הכתבים נכנסים עם סיסמה ומפרסמים כתבות.'


def test_readers_without_a_sign_in_keep_the_writers_sign_in():
    brief, full, contract = plan(NEWS)
    assert brief.values()['login'] == 'simple'
    assert 'auth_session' in kinds(contract)
    assert 'everyone else uses the public pages without signing in' in full


def test_the_recorded_add_login_answer_is_not_undone_by_the_customers_words():
    brief, full, contract = plan('אתר לחוג הקרמיקה. ההורים קוראים בלי הרשמה ובלי סיסמאות.',
                                 audience='public', personal_data='yes', access_scope='add_login')
    assert sign_in_line(full).startswith('Sign-in: simple')
    assert 'auth_session' in kinds(contract)


# ---- 3 and 4: paying ----------------------------------------------------------------------------
@pytest.mark.parametrize('text', [
    'אתר להזמנת עוגות. התשלום בביט או במזומן בעת האיסוף, לא דרך האתר.',
    'אתר למספרה. התשלום במספרה בלבד, לא דרך האתר.',
    'חנות שבה לא משלמים באשראי, רק במזומן',
    'אתר לצימר. משלמים באשראי בקופה כשמגיעים.',
])
def test_paying_outside_the_site_plans_no_payment(text):
    _brief, _full, contract = plan(text)
    assert 'payments' not in contract.required_integrations
    assert 'integration.payment' not in keys(contract)


def test_a_payment_asked_next_to_a_refused_one_stays():
    _brief, _full, contract = plan('את ההזמנה הראשונה משלמים במזומן ולא דרך האתר. כרטיסים למופע בתשלום באתר.')
    assert 'integration.payment' in keys(contract)
    _brief, _full, contract = plan('את הפיקדון משלמים במזומן ולא דרך האתר, ובאתר יש תשלום')
    assert 'integration.payment' in keys(contract)
    _brief, _full, contract = plan('התשלום לא דרך האתר של הבנק אלא דרך האתר שלנו')
    assert 'integration.payment' in keys(contract)


# ---- 5: "do not send messages" ------------------------------------------------------------------
@pytest.mark.parametrize('text', [
    'אפליקציה לניהול משימות. לא לשלוח הודעות.',
    'מערכת לניהול חוגים, אל תשלחו הודעות ללקוחות.',
    "A task tracker. Don't send any messages.",
])
def test_refused_messages_plan_no_messaging(text):
    _brief, _full, contract = plan(text)
    assert 'messaging' not in contract.required_integrations
    assert 'integration.messaging' not in keys(contract)
    assert 'outbound' not in kinds(contract)


def test_messages_that_need_approval_are_still_messages():
    _brief, _full, contract = plan('אפליקציה לניהול משימות. לא לשלוח הודעות בלי אישור מנהל.')
    assert 'messaging' in contract.required_integrations


# ---- 6: "it must be kept" -----------------------------------------------------------------------
@pytest.mark.parametrize('text', [
    'דף שבו רושמים מה עשינו היום, ושיישמר',
    'לוח שאפשר לכתוב בו והכל יישמר',
])
def test_what_must_be_kept_is_kept(text):
    _brief, _full, contract = plan(text)
    assert contract.persistence == 'records'
    assert 'persistence' not in [q.id for q in contract.unresolved_questions]


def test_a_design_that_stays_the_same_stores_nothing():
    _brief, _full, contract = plan('דף נחיתה, ושהעיצוב יישמר בכל המסכים')
    assert contract.persistence == 'none'


# ---- 7: a shop's orders are not bookings --------------------------------------------------------
def test_a_shops_orders_are_orders():
    _brief, _full, contract = plan('חנות נרות אונליין עם ניהול הזמנות')
    assert 'orders' in contract.data_requirements
    assert 'bookings' not in contract.data_requirements


@pytest.mark.parametrize('text', [
    'מערכת הזמנות שולחן למסעדה',
    'חנות ומספרה: ניהול הזמנות ותורים',
])
def test_bookings_stay_bookings(text):
    _brief, _full, contract = plan(text)
    assert 'bookings' in contract.data_requirements


# ---- 8: "a picture if there is one" -------------------------------------------------------------
def test_a_picture_if_there_is_one_asks_for_no_list():
    _brief, _full, contract = plan('רשימת ספרים שקראתי. לכל ספר שם, מחבר ותמונה של הכריכה אם יש')
    assert 'image_items' not in [q.id for q in contract.unresolved_questions]


def test_a_picture_for_each_item_still_asks_for_the_list():
    _brief, _full, contract = plan('אתר לספרים שלי. לכל ספר תמונה של הכריכה.')
    assert 'image_items' in [q.id for q in contract.unresolved_questions]


# ---- 9: the technician --------------------------------------------------------------------------
def test_the_technician_is_read_next_to_the_customer():
    _brief, _full, contract = plan('מערכת לקריאות שירות. הלקוח פותח קריאה והטכנאי מעדכן סטטוס.')
    assert {'customers', 'jobs'} <= set(contract.data_requirements)
    assert 'team' in ARCHITECT.brain.planner.plan('הלקוח פותח קריאה והטכנאי מעדכן סטטוס').modules


def test_a_technicians_page_is_not_a_work_system():
    _brief, _full, contract = plan('דף נחיתה לטכנאי מזגנים בחיפה')
    assert contract.persistence == 'none'
    assert 'jobs' not in contract.data_requirements


# ---- 10: a form that takes a name and a phone ---------------------------------------------------
@pytest.mark.parametrize('text', [
    'אתר לעסק עם טופס שבו משאירים שם וטלפון',
    'דף לקליניקה עם טופס: שם, טלפון והודעה',
])
def test_a_name_and_phone_form_is_leads_behind_a_sign_in(text):
    _brief, _full, contract = plan(text)
    assert 'leads' in contract.data_requirements
    assert contract.persistence == 'records'
    # nobody who holds the link may read what visitors left
    assert 'auth_session' in kinds(contract)


def test_a_page_that_shows_its_own_phone_takes_no_leads():
    _brief, _full, contract = plan('אתר לעסק עם שם וטלפון ליצירת קשר')
    assert 'leads' not in contract.data_requirements


# ---- words inside longer words ------------------------------------------------------------------
@pytest.mark.parametrize('text, forbidden_data, forbidden_keys', [
    ('אתר עם כפתור גדול', 'bookings', ()),
    ('אתר למפרסם עצמאי', None, ('publish.web', 'software.deploy.web')),
    ('אתר על התנהגות כלבים', 'drivers', ()),
    ('אתר על מנהג עתיק', 'drivers', ()),
    ('אתר לחנות שוקולד', 'providers', ()),
    ('אתר לקוסמטיקאית מתקשרת', None, ('target.backend',)),
    ('אתר שנועד לשרת את הקהילה', None, ('target.backend',)),
    ('חנות פרחים ליד הכניסה לקניון', 'leads', ()),
    ('אתר לחנות משחקי קופסה', 'matches', ('target.game.3d',)),
    ('חנות משחקי קופסה', 'matches', ('target.game.3d',)),
])
def test_a_word_inside_another_word_is_not_that_word(text, forbidden_data, forbidden_keys):
    _brief, _full, contract = plan(text)
    modules = ARCHITECT.brain.planner.plan(text).modules
    if forbidden_data:
        assert forbidden_data not in contract.data_requirements and forbidden_data not in modules
    assert not set(forbidden_keys) & keys(contract)
    assert 'driver' not in contract.user_roles


@pytest.mark.parametrize('text, data, key', [
    ('אתר לקביעת תור לספר', 'bookings', None),
    ('אתר שמראה לנהג את הנסיעות', 'drivers', None),
    ('שוק ספקים לחקלאים', 'providers', None),
    ('אפליקציה עם צד שרת', None, 'target.backend'),
    ('בנה דף ואז תפרסם אותו', None, 'publish.web'),
    ('מערכת לניהול לידים', 'leads', None),
])
def test_the_word_itself_is_still_read(text, data, key):
    _brief, _full, contract = plan(text)
    if data:
        modules = ARCHITECT.brain.planner.plan(text).modules
        assert data in contract.data_requirements or data in modules
    if key:
        assert key in keys(contract)


def test_a_board_game_to_play_is_still_a_game():
    assert F.is_game_request('תבנה לי משחק לוח לשני שחקנים')
    assert F.is_game_request('חנות קטנה: משחק שבו מוכרים גלידה')


def test_a_technician_who_signs_in_is_a_role():
    _brief, _full, contract = plan('מערכת קריאות שירות עם התחברות. הלקוח פותח קריאה והטכנאי מעדכן סטטוס.')
    assert {'customer', 'technician'} <= set(contract.user_roles)


# ---- the review of 2026-12-25: what the first version of these readers got wrong -------------------
@pytest.mark.parametrize('text', [
    'חנות תכשיטים עם תשלום בביט, איסוף עצמי מהסטודיו ולא דרך האתר',
    'חנות עם עגלה, תשלום וביקורות, ואת ההחזרות עושים בסניף ולא באתר',
    'אתר עם תשלום בעת ההזמנה, כאשר ביטולים מתבצעים טלפונית ולא דרך האתר',
    'אתר לקורס דיגיטלי. ההרשמה והתשלום בפייפאל, השיעורים בזום ולא באתר',
    'חנות עם תשלום בפייפאל, לא באפליקציה נפרדת',
    'A yoga studio with booking and payment, classes in person not online',
])
def test_a_refusal_about_something_else_keeps_the_payment(text):
    _brief, _full, contract = plan(text)
    assert 'integration.payment' in keys(contract)


@pytest.mark.parametrize('text', [
    'Patient records system for my clinic. Staff log in with a password, no sign up.',
    'מערכת לניהול מטופלים. המטפלים נכנסים עם סיסמה, בלי הרשמה עצמית',
    'מערכת פנימית לתיקי לקוחות. התחברות עם סיסמה. אף אחד לא נכנס בלי סיסמה',
])
def test_a_staff_system_is_never_told_its_pages_are_public(text):
    brief = d.answer(d.start(text, d.RECOMMEND), {'login': 'simple', 'audience': 'internal', 'personal_data': 'yes'})
    assert 'Access: sign-in is only' not in d.requirements_text(brief)


@pytest.mark.parametrize('text', [
    'אתר קטלוג. אל תוסיפו התחברות',
    'אתר לעסק, לא תהיה התחברות באתר',
    'אתר לעסק ופתוח לכולם ולא דורש התחברות',
    'אתר לעסק בלי אזור אישי',
    'אתר לעסק, לא צריך מערכת התחברות',
    'אתר בלי כניסה עם סיסמה',
    "A catalogue site. Don't add a login",
    'Visitors should never have to log in',
    'אתר לעסק עם התחברות לאינסטגרם להצגת הפוסטים',
    'חנות עם התחברות לוואטסאפ',
    'דף נחיתה לסדנת התחברות בין אנשים',
    'אתר יוגה: התחברות לגוף ולנפש',
    'A page about sign in language teaching',
    'אתר לצימר, כניסה דרך חשבון גוגל אינה נדרשת',
    'אתר תדמית. הסבר איך להתחבר לאתר הרשות',
])
def test_a_refused_or_unrelated_sign_in_is_not_added(text):
    _brief, full, contract = plan(text)
    assert sign_in_line(full).startswith('Sign-in: NONE')
    assert 'auth_session' not in kinds(contract)


@pytest.mark.parametrize('text', [
    'אתר לעסק, אל תוסיפו סליקה',
    'אתר לעסק. סליקה לא צריך',
    'אתר לקליניקה. משלמים באשראי בקליניקה',
    'אתר למוסך. הלקוחות משלמים באשראי אצלנו במוסך',
    'אתר לפרחים. הלקוחות משלמים לשליח באשראי או במזומן',
    'אתר לעסק. אפשר לשלם אצלי באשראי, לא באתר',
    'אתר השוואת חברות סליקה',
    'דף עם מאמר: איך לשלם באשראי בצורה בטוחה',
    'אתר לחנות בגדים, אפשר לשלם באשראי, בביט ובמזומן בחנות',
])
def test_a_card_taken_elsewhere_or_only_talked_about_plans_no_payment(text):
    _brief, _full, contract = plan(text)
    assert 'integration.payment' not in keys(contract)


@pytest.mark.parametrize('text', [
    'מערכת תזכורות לקליניקה: אחרי 21:00 לא לשלוח הודעות.',
    'מערכת תזכורות. בשבת ובחג לא לשלוח הודעות.',
    'מערכת תורים. למי שביטל לא לשלוח הודעות.',
])
def test_a_condition_on_messages_keeps_messaging(text):
    _brief, _full, contract = plan(text)
    assert 'integration.messaging' in keys(contract)


@pytest.mark.parametrize('text', [
    'אתר לקוסמטיקאית עם חנות מוצרים וניהול הזמנות לטיפולים',
    'צימר עם חנות יין וניהול הזמנות',
    'מספרה עם מכירת מוצרים וניהול הזמנות',
])
def test_a_booked_business_with_a_shop_keeps_its_bookings(text):
    _brief, _full, contract = plan(text)
    assert 'bookings' in contract.data_requirements


@pytest.mark.parametrize('text', [
    'דף נחיתה. הגולשים לא משאירים פרטים',
    'דף נחיתה בלי לאסוף פרטים. הלקוח לא משאיר טלפון',
    'אתר לעסק. הורדת טופס 101 והטלפון שלנו למעלה',
])
def test_a_refused_or_shown_phone_is_no_leads_form(text):
    _brief, _full, contract = plan(text)
    assert 'leads' not in contract.data_requirements


def test_a_public_system_whose_staff_have_no_sign_up_is_not_told_its_pages_are_public():
    text = 'Booking system for my clinic. Staff log in with a password. No sign up.'
    brief = d.answer(d.start(text, d.RECOMMEND), {'login': 'simple', 'audience': 'both', 'personal_data': 'yes'})
    assert 'Access: sign-in is only' not in d.requirements_text(brief)


def test_paying_on_the_site_too_keeps_the_payment():
    _brief, _full, contract = plan('אתר לסדנה. התשלום בפייפאל או במזומן, לא דרך האפליקציה.')
    assert 'integration.payment' in keys(contract)


# ---- the second review of 2026-12-25 --------------------------------------------------------------
@pytest.mark.parametrize('text', [
    'אתר לקייטרינג. תשלום המקדמה בהעברה, לא דרך האתר. את היתרה אפשר לשלם באתר.',
    'אתר לחנות הקרמיקה שלי. כרגע התשלום בהעברה, לא דרך האתר. צריך להוסיף אפשרות לשלם בביט ובכרטיס.',
    'Online shop. Payment by bank transfer, not through the website. Subscriptions pay with Stripe.',
    'היום התשלום בביט ולא דרך האתר. אני רוצה שהלקוחות ישלמו באתר החדש.',
    'אתר לחוג. התשלום בביט ולא דרך האתר הישן',
    'אתר לחוג. תשלום בביט דרך קישור, לא דרך האתר',
])
def test_a_payment_asked_anywhere_in_the_request_stays(text):
    _brief, _full, contract = plan(text)
    assert 'integration.payment' in keys(contract)


def test_orders_paid_elsewhere_are_still_kept():
    _brief, _full, contract = plan('פיצריה. לקוחות מזמינים מהתפריט ומשאירים כתובת, תשלום במזומן, לא דרך האתר')
    assert 'integration.payment' not in keys(contract)
    assert contract.persistence == 'records'


@pytest.mark.parametrize('text', [
    'Clinic app. Customers get a confirmation email after booking. Do not send SMS.',
    'חנות. הלקוח מקבל אישור הזמנה במייל. לא לשלוח הודעות.',
])
def test_a_refused_channel_keeps_the_requested_one(text):
    _brief, _full, contract = plan(text)
    assert 'email' in contract.required_integrations


def test_everyone_signing_in_is_not_told_others_need_not():
    text = 'פורטל לבית ספר עם הרשאות. ההורים נכנסים עם סיסמה בלי הרשמה ורואים ציונים'
    brief = d.answer(d.start(text, d.RECOMMEND), {'login': 'simple', 'audience': 'both', 'personal_data': 'yes'})
    assert 'Access: sign-in is only' not in d.requirements_text(brief)


@pytest.mark.parametrize('text', [
    "Online bakery. I don't want customers to be forced to log in before ordering.",
    "Event page. Guests shouldn't need to create an account or log in.",
    'אתר להזמנת עוגות. הלקוחות מזמינים כאורחים, התחברות לאתר היא אופציונלית',
    'אתר לצימר. האורחים נכנסים עם קוד אישי ומקבלים הסבר איך להגיע',
    'אתר לסטודיו עם כפתור כניסה עם סיסמה למערכת ארבוקס',
    'אתר תדמית לחברת סייבר, אנחנו עוזרים לעסקים עם התחברות מאובטחת',
    'אתר להזמנת עוגות. מיותר להתחבר לאתר, פשוט ממלאים טופס',
    'אתר לקורס: סיכום איך להגן על חשבון, סיסמה אישית חזקה וטיפים',
])
def test_a_sign_in_that_is_optional_or_somewhere_else_is_not_added(text):
    _brief, full, _contract = plan(text)
    assert sign_in_line(full).startswith('Sign-in: NONE')


@pytest.mark.parametrize('text', [
    'אתר לחברת סליקה',
    'בלוג פיננסי עם מאמרים על כרטיסי אשראי, סליקה ועמלות',
    'אפליקציית הוצאות משפחתית, רושמים מי שילם באשראי וכמה',
    'אתר לעסק. קישור התחברות למערכת חיצונית של סליקה וחשבוניות',
    'גלריה. לא מוכרים באתר. הלקוח משלם באשראי אחרי שיחה',
])
def test_cards_as_a_subject_plan_no_payment(text):
    _brief, _full, contract = plan(text)
    assert 'integration.payment' not in keys(contract)


# ---- the third review of 2026-12-25 ---------------------------------------------------------------
@pytest.mark.parametrize('text', [
    'אתר למאפייה. תשלום על הזמנות גדולות במזומן, לא דרך האתר. עוגות קטנות אפשר לקנות באתר בביט.',
    'אתר לעמותה. תשלום דמי חבר בהעברה בנקאית, לא דרך האתר. תרומות באתר.',
    'אתר לסטודיו יוגה. שיעור בודד בתשלום במזומן, לא דרך האתר. כרטיסיות רוכשים באתר.',
])
def test_buying_or_donating_on_the_site_keeps_the_payment(text):
    _brief, _full, contract = plan(text)
    assert 'integration.payment' in keys(contract)


@pytest.mark.parametrize('text', [
    'אתר למספרה. אין תשלום באתר. הלקוח משלם באשראי כשהוא מגיע.',
    'אתר לחנות פרחים. בלי תשלום באתר, הלקוח משלם באשראי כשהוא אוסף.',
    'אתר למסעדה. לא משלמים באתר. במסעדה משלמים באשראי או במזומן.',
    'אתר להסעות. הנוסע משלם לנהג באשראי. אין תשלום באתר.',
])
def test_no_payment_on_the_site_is_not_overridden_by_a_card_in_person(text):
    _brief, _full, contract = plan(text)
    assert 'integration.payment' not in keys(contract)


@pytest.mark.parametrize('text', [
    'אתר לקוסמטיקאית. הלקוחות קובעות תור. התשלום במזומן, לא דרך האתר.',
    'אתר לקייטנה. הורים רושמים ילדים. תשלום בהעברה בנקאית, לא דרך האתר',
    'Yoga studio. People book a class. Payment in cash, not through the site.',
])
def test_bookings_paid_elsewhere_are_still_kept(text):
    _brief, _full, contract = plan(text)
    assert 'integration.payment' not in keys(contract)
    assert contract.persistence == 'records'


# ---- the fourth review of 2026-12-25 --------------------------------------------------------------
@pytest.mark.parametrize('refusal', [
    'קובעים תור באתר. אין תשלום באתר', 'אי אפשר לשלם באתר', 'אין אפשרות לשלם באתר', 'לא צריך תשלום באתר',
    'לא רוצה תשלום באתר', 'בלי תשלום דרך האתר', 'בלי סליקה', 'אין תשלום מקוון', 'בלי תשלום באפליקציה',
])
def test_a_refused_payment_is_not_overridden_by_a_card_in_person(refusal):
    _brief, _full, contract = plan(f'אתר למספרה. {refusal}. הלקוח משלם באשראי כשהוא מגיע.')
    assert 'integration.payment' not in keys(contract)


@pytest.mark.parametrize('text', [
    'אתר לצימר. תשלום היתרה במזומן, לא דרך האתר. את המקדמה גובים דרך האתר בביט.',
    'אתר לקונדיטוריה. תשלום על עוגות חתונה בהעברה בנקאית, לא דרך האתר. לשאר המוצרים יש עגלת קניות וקופה.',
    'אתר לתיאטרון. תשלום של קבוצות בהעברה בנקאית, לא דרך האתר. ליחידים יש רכישת כרטיסים מיידית.',
    'אפליקציה לחוגים. תשלום לחוג שנתי בהעברה בנקאית, לא דרך האפליקציה. סדנה חד פעמית סוגרים באפליקציה בביט.',
])
def test_a_sale_through_the_site_keeps_the_payment(text):
    _brief, _full, contract = plan(text)
    assert 'integration.payment' in keys(contract)


def test_something_else_done_outside_the_site_stores_nothing():
    _brief, _full, contract = plan('אתר תדמית לעורך דין. פניות בטלפון, לא דרך האתר.')
    assert contract.persistence == 'none'


# ---- the fifth review of 2026-12-25 ---------------------------------------------------------------
@pytest.mark.parametrize('text', [
    'אתר למסעדה עם הזמנת שולחן. אי אפשר לשלם באתר באשראי, רק במקום.',
    'אתר לפיצרייה עם הזמנות. שלא יהיה אפשר לשלם באתר באשראי.',
    'אתר לפיצרייה עם הזמנות. סליקה לא נדרשת.',
    'חנות לעוגות. את הסליקה נוסיף אחר כך.',
    'אתר לקוסמטיקאית. הזמנת תור באתר. האתר לא גובה כסף, הלקוחה משלמת באשראי בסוף הטיפול.',
])
def test_card_words_add_nothing_beside_a_no_or_a_later(text):
    _brief, _full, contract = plan(text)
    assert 'integration.payment' not in keys(contract)


def test_a_sale_from_the_site_keeps_the_payment():
    _brief, _full, contract = plan('אתר לאמנית. תשלום על ציורים מקוריים בהעברה בנקאית, לא דרך האתר. הדפסים נמכרים ישירות מהאתר.')
    assert 'integration.payment' in keys(contract)


# ---- the sixth review of 2026-12-25 ---------------------------------------------------------------
@pytest.mark.parametrize('text', [
    "חנות אונליין לתכשיטים. שלב ב': סליקה",
    'חנות אונליין לתכשיטים. סליקה נחבר מאוחר יותר',
    'חנות אונליין לתכשיטים. סליקה בגרסה הבאה',
    'חנות תכשיטים. שלב א: קטלוג ועגלה. שלב ב: סליקה באשראי',
    'מוסך: הזמנת טיפול. הלקוח משלם באשראי בדלפק',
    'פיצרייה: הזמנת משלוח. הלקוח משלם באשראי לנהג',
])
def test_a_deferred_clearing_or_a_card_in_person_plans_no_payment(text):
    _brief, _full, contract = plan(text)
    assert 'integration.payment' not in keys(contract)


@pytest.mark.parametrize('text', ['CRM לסוכנות נדל"ן. אפשר להוסיף ליד ולשייך אותו לסוכן', 'אתר לעורך דין. ליד שמגיע מהטופס נשמר במערכת'])
def test_one_lead_is_still_a_lead(text):
    _brief, _full, contract = plan(text)
    assert 'leads' in contract.data_requirements


# ---- the seventh review of 2026-12-25 -------------------------------------------------------------
@pytest.mark.parametrize('text', [
    'אתר לספר עם קביעת תורים, הלקוח משלם באשראי אחרי הטיפול',
    'צימר: טופס הזמנה. האורח משלם באשראי בהגעה',
    'חנות לתכשיטים. להוסיף סליקה רק בחודש הבא',
    'חנות לתכשיטים. בהתחלה קטלוג בלבד ואחר כך להוסיף סליקה',
    'אתר למסעדה. יש סליקה בחנות. צריך רק תפריט',
])
def test_card_words_about_another_place_or_time_plan_no_payment(text):
    _brief, _full, contract = plan(text)
    assert 'integration.payment' not in keys(contract)


def test_a_lead_in_a_sales_system_is_still_a_lead():
    _brief, _full, contract = plan('CRM לסוכנות ביטוח. ליד נכנס, משויך לסוכן ומקבל סטטוס')
    assert 'leads' in contract.data_requirements


@pytest.mark.parametrize('text', ['CRM לסוכנות ביטוח. כשהליד נסגר הוא הופך ללקוח', 'מערכת לקבלן שיפוצים. ליד נכנס, אני מתקשר וסוגר'])
def test_a_definite_or_arriving_lead_is_a_lead(text):
    _brief, _full, contract = plan(text)
    assert 'leads' in contract.data_requirements


@pytest.mark.parametrize('text', ['אחרי הטיפול הלקוחה משלמת באשראי.', 'חנות לתכשיטים. בחודש הבא להוסיף סליקה.', 'חנות נרות עם סליקה'])
def test_card_wording_is_read_as_before_this_change(text):
    # deliberately not read: every rule tried planned a payment some customer had not asked for
    _brief, _full, contract = plan(text)
    assert 'integration.payment' not in keys(contract)


# ---- the last review of 2026-12-25 ----------------------------------------------------------------
@pytest.mark.parametrize('text', [
    'Booking website for my salon. Login is not required.',
    'Booking website for my salon. Login not needed.',
    'Booking website for my salon. Please skip the login.',
    'Booking website for my salon. Sign-in is unnecessary.',
])
def test_a_sign_in_refused_in_english_is_not_built(text):
    _brief, full, _contract = plan(text)
    assert sign_in_line(full).startswith('Sign-in: NONE')


@pytest.mark.parametrize('text', [
    'דף נחיתה עם טופס לידים, הלידים נשמרים ואני נכנסת עם סיסמה לראות אותם',
    'Landing page with contact form, leads are saved, only I log in to see them',
    'A landing page with a contact form. Only I can log in to see the leads.',
    'אתר לעורך דין עם טופס יצירת קשר, רק אני יכול להתחבר למערכת ולראות את הלידים',
    'דף נחיתה עם טופס לידים. המנהל נכנס עם סיסמה לראות את הלידים',
])
def test_leads_only_the_owner_opens_stay_admin_only(text):
    _brief, _full, contract = plan(text)
    assert 'auth_session' in kinds(contract)
    assert 'Admin-only management authentication' in str(contract)


# ---- merged with main: the customer's own "nothing is saved" ---------------------------------------
def stores_nothing(text: str, **more):
    fields = {'audience': 'public', 'login': 'none', 'content_only': 'yes', **more}
    brief = d.Brief(prompt=text, fields={k: {'value': v, 'source': 'answer'} for k, v in fields.items()})
    contract = ARCHITECT.compile(d.build_prompt(brief)[0], project_id='p', contract_version=1)
    return contract.status.value, contract.persistence


def test_a_form_with_a_phone_does_not_take_back_a_store_nothing_decision():
    # the shape of an approved production brief (tests/fixtures/site_content_bld_b0eb47a5.json): a contact form in the request,
    # and the customer's "nothing is saved" bound in the block
    approved = ('אתר למשרד. טופס עם שם, טלפון ונושא\n\n--- Approved project brief (binding; fingerprint fa0b92dcaecf5e74) ---\n'
                'Sign-in: NONE. Do not add login, sessions, users or roles.\n' + decision_line('none'))
    contract = ARCHITECT.compile(approved, project_id='p', contract_version=1)
    assert (contract.status.value, contract.persistence) == ('READY', 'none')


@pytest.mark.parametrize('text', [
    'אתר למספרה, הלקוחות נרשמים. תשלום במזומן בלבד ולא דרך האתר',          # money taken elsewhere
    'אתר לקוסמטיקאית, רשימת לקוחות. טלפון של לקוחות יישמר',                              # "will be kept", said of people
])
def test_what_was_withdrawn_is_not_brought_back_by_the_newer_cues(text):
    assert stores_nothing(text, personal_data='no') == ('READY', 'none')
