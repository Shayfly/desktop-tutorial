"""Who reads what visitors send (2026-12-28).

"Only the manager logs in" and "only I see them after signing in with a password" were read as a sign-in for everyone,
and a build with a sign-in had no rule about who reads the contact messages. Every brief goes the real way:
discovery.start (the "you decide" mode) -> requirements_text -> ProductArchitect.compile.

The reading of a brief is one of:
  OWNER   no sign-in for the public; the management sign-in is admin-only (the contract's platform-auth)
  INBOX   others have a sign-in, and what visitors send is still read by the administrator only (platform-inbox)
  ACCOUNTS a sign-in with no rule about messages (nothing is sent by visitors, or the request names who else reads them)
  NOSIGN  no sign-in and no admin rule"""
from __future__ import annotations

import functools
from types import SimpleNamespace

import pytest

from omni_prod import discovery as d
from omni_prod.intent_terms import only_the_owner_signs_in
from omni_prod.product_architect import ProductArchitect

ARCHITECT = ProductArchitect()


@functools.lru_cache(maxsize=None)                # one brief is asked about by several tests; nothing changes what it returns
def built(text: str, **answers):
    brief = d.start(text, d.RECOMMEND)
    if answers:
        brief = d.answer(brief, answers)
    full = d.build_prompt(brief)[0]
    return full, ARCHITECT.compile(full, project_id='p', contract_version=1)


def requirement(contract, rid: str) -> str:
    return next((r.text for r in contract.product_spec.requirements if r.id == rid), '')


def reading(full: str, contract) -> str:
    signed = 'Sign-in: simple sign-in' in full or 'Sign-in: users with different roles' in full
    auth = requirement(contract, 'platform-auth')
    if requirement(contract, 'platform-inbox'):
        return 'INBOX' if signed else 'INBOX-without-sign-in'
    if signed:
        return 'ACCOUNTS'
    return 'OWNER' if 'Admin-only management authentication' in auth else 'NOSIGN'


OWNER = [
    # the two reported sentences and the one that was already right
    'Website for a dentist with a contact form. Not everyone should see the messages, only the manager logs in.',
    'דף עם טופס יצירת קשר. כולם יכולים למלא, רק אני רואה אחרי כניסה עם סיסמה.',
    'אתר עם טופס יצירת קשר, רק אני נכנס עם סיסמה ורואה את הפניות.',
    # the git history's own examples of this function (tests/test_hebrew_brief_reading.py)
    'דף נחיתה עם טופס לידים, הלידים נשמרים ואני נכנסת עם סיסמה לראות אותם',
    'Landing page with contact form, leads are saved, only I log in to see them',
    'A landing page with a contact form. Only I can log in to see the leads.',
    'אתר לעורך דין עם טופס יצירת קשר, רק אני יכול להתחבר למערכת ולראות את הלידים',
    'דף נחיתה עם טופס לידים. המנהל נכנס עם סיסמה לראות את הלידים',
    # Hebrew
    'רק המנהל רואה את הפניות. אתר לרופא שיניים עם טופס יצירת קשר, כולם יכולים למלא.',
    'אתר לגן ילדים עם טופס פנייה. הגישה להודעות רק למנהלת, אחרי התחברות עם סיסמה.',
    'דף לאינסטלטור עם טופס יצירת קשר. רק לי יש גישה לפניות, עם כניסה בסיסמה.',
    'אתר לסטודיו עם טופס צור קשר. אני היחיד שרואה את ההודעות אחרי התחברות למערכת.',
    'לא כולם צריכים לראות את ההודעות. אתר עם טופס יצירת קשר, רק בעל העסק נכנס עם סיסמה.',
    # English
    'Only the manager logs in. The clinic website has a contact form that everyone can fill.',
    'Contact form for my bakery. Everyone can send a message, but only I can read them after I log in with a password.',
    'Site with a contact form. Messages are visible only to me after sign in.',
    'Site with a contact form. Only the business owner can see the messages, behind a password protected page.',
    'Contact form. Nobody but me sees the messages; I log in with a password.',
    'Website for a dentist with a contact form. Only the manager can see the messages.',
    'טופס יצירת קשר באתר, עם התחברות למערכת. רק לי יש גישה לפניות.',
    'Contact form, sign in with a password. Nobody but me sees the messages.',
    'האתר מקבל פניות מלקוחות. רק אני נכנס עם סיסמה.',
    # a form for visitors and no sign-in asked: the management sign-in is admin-only
    'אתר לעסק עם טופס צור קשר.',
    'موقع لمخبزي مع نموذج اتصال.',
    # Arabic
    'فقط المدير يرى الرسائل. نموذج تواصل وتسجيل الدخول.',
    'نموذج اتصال وتسجيل الدخول. لا يرى الرسائل إلا المدير.',
    'نموذج اتصال وتسجيل الدخول. للمدير فقط رؤية الرسائل.',
    'صفحة مع نموذج تواصل. الجميع يمكنهم التعبئة، وأنا فقط أسجل الدخول لرؤية الرسائل.',
    'موقع لطبيب أسنان مع نموذج اتصال. المدير فقط يرى الرسائل بعد تسجيل الدخول.',
    'فقط المدير يرى الرسائل. موقع مع نموذج تواصل يمكن للجميع تعبئته.',
    'صفحة مع نموذج اتصال. أنا فقط أرى الرسائل بعد تسجيل الدخول.',
]

INBOX = [
    # customers or staff really have accounts: they keep them, and the messages stay the administrator's
    'Gym site. Every customer signs in and sees their own orders. Contact form, only I see the messages.',
    'Shop with customer accounts and a contact form. Only the manager sees the messages, the manager logs in.',
    'Every member logs in to book a class. There is a contact form; only I log in to see the messages.',
    'אתר לחנות, כל לקוח מתחבר ורואה את ההזמנות שלו. טופס יצירת קשר, רק אני רואה את הפניות.',
    'אתר למכון כושר עם אזור אישי ללקוחות וטופס יצירת קשר. רק המנהל רואה את ההודעות.',
    'موقع مع نموذج اتصال. كل عضو يسجل الدخول. أنا فقط أرى الرسائل.',
    'متجر مع نموذج اتصال. كل زبون يسجل الدخول ويرى طلباته. المدير فقط يرى الرسائل.',
    'טופס יצירת קשר, רק אני נכנס עם סיסמה לראות את הפניות. ההורים נרשמים לאתר.',
    'טופס יצירת קשר, רק אני נכנס עם סיסמה לראות את הפניות. יש הרשמת לקוחות.',
    'Contact form, only I log in to see the messages. We want accounts for our customers.',
    'نموذج اتصال، أنا فقط أسجل الدخول لرؤية الرسائل. حساب لكل زبون.',
    'טופס יצירת קשר, רק אני נכנס עם סיסמה לראות את הפניות. כל מטופל רואה את התורים שלו.',
    'Shop site. Customers log in and write to us. Only I see the messages.',
    'טופס יצירת קשר עם התחברות למערכת. לא כל העובדים רואים את הפניות.',
    # ambiguous who reads: the safe reading
    'Website for a clinic with a contact form and sign in with a password.',
    'אתר למשרד עם טופס יצירת קשר וכניסה עם סיסמה.',
    'موقع مع نموذج تواصل وتسجيل الدخول.',
    'Booking website with a contact form. Customers log in to book.',
    'Contact form. The manager logs in, and each worker logs in to see the shifts.',
]

ACCOUNTS = [
    # the request names others who read what is sent
    'موقع مع نموذج تواصل. الموظفون يسجلون الدخول، والجميع يرون الرسائل.',
    'Website with a contact form. The whole team logs in and everyone sees the messages.',
    'אתר עם טופס יצירת קשר. כל העובדים מתחברים וכולם רואים את הפניות.',
    'Contact form. Each agent logs in with their own password; the agents handle the enquiries.',
    'טופס יצירת קשר באתר, עם התחברות למערכת. הפניות פתוחות לכל הצוות.',
    'Website with a contact form and a password protected area. Enquiries are visible to the whole team.',
    # no visitor messages at all
    'Shift planner for my team. Everyone logs in with their own password.',
    'אפליקציה לניהול משימות לצוות, כניסה עם התחברות',
    'תבנה לי מערכת לניהול משמרות. כל אחד נכנס עם שם משתמש וסיסמה משלו.',
    'Fitness app: every customer signs in and sees their own orders.',
]

NOSIGN = [
    'Website for a bakery with our opening hours.',
    'דף נחיתה למאפייה שלי בלי התחברות.',
    'אתר לעסק בלי הרשמה, התחברות למערכת וסיסמאות',
    'صفحة هبوط لمخبزي',
    'موقع لمخبزي للعرض فقط. لا حاجة لتسجيل الدخول.',
    'موقع لمخبزي، بدون تسجيل الدخول.',
]

TABLE = [(t, kind) for kind, texts in (('OWNER', OWNER), ('INBOX', INBOX), ('ACCOUNTS', ACCOUNTS), ('NOSIGN', NOSIGN)) for t in texts]


@pytest.mark.parametrize('text,expected', TABLE)
def test_who_reads_what_visitors_send(text, expected):
    assert reading(*built(text)) == expected


def test_the_table_is_large_and_in_three_languages():
    assert len(TABLE) >= 40
    for low, high in (('a', 'z'), ('א', 'ת'), ('ء', 'ي')):
        assert sum(any(low <= c <= high for c in t.lower()) and kind != 'NOSIGN' for t, kind in TABLE) >= 8


@pytest.mark.parametrize('text', OWNER)
def test_owner_only_says_no_sign_in_for_the_public_and_admin_only(text):
    full, contract = built(text)
    assert 'Sign-in: NONE' in full
    assert 'Admin-only management authentication' in requirement(contract, 'platform-auth')
    assert 'auth_session' in {r.kind for r in contract.infrastructure}


@pytest.mark.parametrize('text', INBOX)
def test_where_others_sign_in_only_the_administrator_reads_the_messages(text):
    full, contract = built(text)
    rule = requirement(contract, 'platform-inbox')
    assert rule.startswith('Admin-only:') and '403' in rule
    assert 'other accounts and their own records stay as asked' in rule
    assert 'platform-inbox' in {a.requirement_id for a in contract.acceptance}
    assert 'Access: what visitors send through the contact or lead forms is read by the administrator only' in full
    # it is not turned into an admin-only product
    assert 'Admin-only management authentication' not in requirement(contract, 'platform-auth')
    assert any(role != 'admin' for role in contract.user_roles)


@pytest.mark.parametrize('text', [
    'אתר עם טופס יצירת קשר, רק אני נכנס עם סיסמה ורואה את הפניות.',
    'Website for a dentist with a contact form. Only the manager can see the messages.',
])
def test_the_sign_in_added_by_the_access_question_keeps_the_admin_rule(text):
    """"Add sign-in for staff; public only submits a form" used to write "all users have the same rights" and no more."""
    full, contract = built(text, access_scope='add_login')
    assert 'Sign-in: simple sign-in' in full
    assert reading(full, contract) == 'INBOX'


def test_a_brief_that_keeps_no_details_of_people_gets_no_inbox_rule():
    full, contract = built('Website with a contact form and sign in with a password.', personal_data='no')
    assert requirement(contract, 'platform-inbox') == '' and 'Access: what visitors send' not in full


@pytest.mark.parametrize('text,expected', [
    ('Only the manager logs in. Contact form.', True),
    ('Only the manager logs in. Contact form. Customers log in too.', False),
    ('Only the manager logs in. Contact form. Customers do not log in.', True),
    ('No customer accounts. Contact form, only I log in.', True),
    ('טופס יצירת קשר. רק אני נכנס עם סיסמה. לקוחות לא מתחברים.', True),
    ('I want to see the leads on a contact form.', False),
    ('Not only the manager sees the messages. Contact form.', False),
    ('טופס יצירת קשר. לא רק המנהל רואה את הפניות.', False),
])
def test_only_the_owner_signs_in(text, expected):
    assert only_the_owner_signs_in(text) is expected


# ---- the server side of a built product -----------------------------------------------------------------------------
def test_the_business_kit_refuses_the_messages_to_a_signed_in_user_who_is_not_the_administrator(tmp_path):
    """The one server-side role check the platform ships in a product (business_kit). A product that declares no right on
    its messages for the other roles refuses them 403, while the administrator reads them."""
    from omni_prod.business_kit import business_kit as kit_module
    kit = kit_module.Kit(str(tmp_path / 'app.db'), tables={'messages': {'text': 'text required'}, 'orders': {'item': 'text'}},
                         roles={'admin': '*', 'member': {'orders': 'read create'}})

    def post(path, body, cookie=''):
        status, data, headers = kit.auth('POST', path, body, {'Cookie': cookie}, '127.0.0.1')
        return status, data, next((v.split(';')[0] for k, v in headers if k == 'Set-Cookie'), cookie)

    status, _, admin = post('/auth/signup', {'email': 'a@x.example', 'password': 'long-enough', 'organization': 'Clinic'})
    assert status == 201
    invitation = post('/auth/invitations', {'role': 'member'}, admin)[1]['invitation']
    status, _, member = post('/auth/signup', {'email': 'm@x.example', 'password': 'long-enough', 'invitation': invitation})
    assert status == 201
    def of(cookie):                                 # what a handler does: kit.handle(self) first, then kit.store(self.headers)
        headers = {'Cookie': cookie}
        assert kit.handle(SimpleNamespace(headers=headers, path='/', command='GET')) is False
        return kit.store(headers)

    owner = of(admin)
    owner.create('messages', {'text': 'call me back'})
    assert [m['text'] for m in owner.list('messages')] == ['call me back']
    other = of(member)
    assert other.list('orders') == []                              # signed in, and has rights of its own
    with pytest.raises(kit_module.Refused) as no:
        other.list('messages')
    assert no.value.status == 403
