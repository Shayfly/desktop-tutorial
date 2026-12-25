"""The conversation agent, phase 1 (the owner, 2026-11-17: "I don't want the customer talking to a ready-made
questionnaire; the first conversation is with a live model that knows the work").

With OMNI_INTAKE_AGENT=1 the customer never sees a question card. Every question -- the ones only the customer may
answer included (does the site store visitors' details, sign-in, who sees personal details) -- is asked in words, in
the reply, and the customer answers by typing. The deterministic layer is unchanged underneath: it still decides what
is open, what is material and when the brief is complete, and the two approvals (spec, budget) stay server-bound
buttons -- they protect the customer's money, they are not a questionnaire.

A typed answer counts for a question only when that question was asked in the previous turn, and only when:
  1. the customer's words name exactly one of its options (`typed_choice`, closed word lists per option), or
  2. the model proposed that field with high confidence and an evidence quote from this very message
     (the interpreter already drops a quote that is not in the message).
Otherwise nothing is set and the question stays open -- never a guess, never a default.
"""
from __future__ import annotations

import contextvars
import os
import re

FLAG = 'OMNI_INTAKE_AGENT'
ACCOUNTS = 'OMNI_INTAKE_AGENT_ACCOUNTS'
MAX_QUESTION_CHARS = 400
# The owner, 2026-11-23: "לבטל את עניין התורות... הצ'אט לא נגמר לעולם והלקוח תמיד מדבר עם הצ'אט מתי שהוא רוצה".
# No turn cap: the 8-turn cap of 2026-11-18 ended the ShayFly conversation after 8 messages that cost $0.003 in all
# (intake_reservations, prj_5wRH_CceL2aSeQ). What still bounds the spend is money, not turns: the cost cap below per
# conversation (about 390 messages at that conversation's measured cost) and the daily budget, which pauses until the
# next day and closes nothing. None = no cap (budget.Caps.project_turns).
MAX_TURNS = None
# ... and at most $0.50 per conversation (was $0.15): the agent's own cap, never above the global OMNI_INTAKE_MODEL_BUDGET_USD
# (it is the smaller of the two, so the global value must be at least this one for the agent to get all of it), and
# raising the global cap for other accounts never raises the agent's (D10 review).
# The owner, 2026-11-29 ~19:22Z, asked whether to raise it from $0.15 to $0.50 so that late turns on a huge spec are not
# refused (a 20,000-character Hebrew message is quoted at $0.145 on its own turn, $0.163 with the context), verbatim:
# "Raise to $0.50".
from decimal import Decimal as _D
MAX_COST_USD = _D('0.50')
# The owner, 2026-11-18: Sonnet for the conversation agent in production only; decision 10 (2026-11-17): when it is not
# available, the regular model, never below 70. On Venice that is an ordered list -- the first model Venice offers
# within the ceiling wins, chosen before any request (a reservation is one call, so this is not a second call). Both are
# tagged anonymized on Venice (IRON_LAWS א.1: the owner's decision is the explicit founder decision). The ceiling is the
# live list price of the first model, never above it, because every agent turn is quoted at the ceiling: Venice's
# pricing page, read 2026-11-18, claude-sonnet-5-5 $2.00 / $10.00 per 1M tokens (claude-haiku-5-5 $0.10 / $0.50).
# In code, not in an environment variable: the quote (Vercel) and the rehearsal (the worker) read the same source, and
# a change of the agent's model is the owner's decision, made in a reviewed change.
# The owner, 2026-11-19 (after the measurement, runs 44602428561..44616521276): openai-gpt-6-luna first -- 3/3
# conversations, 0 failed calls, $0.0011-0.0016 a conversation (Sonnet $0.029-0.041) -- and Sonnet when Venice does not
# offer luna. The ceiling stays Sonnet's list price so the fallback is never refused; a turn settles at its actual cost.
# Owner 2026-11-24, issue #523 (A1): Gemini Flash-Lite first; Haiku when the primary is ineligible. Measured on the
# deployed worker ac10e94, 2026-11-25, three scripted conversations each (conversation-rehearsal, path=agent):
# Flash-Lite 3/3 passed in 16 turns, $0.0288 in all (run 45702506669); its job log shows one failed call (call 7 of the
# first conversation, VeniceOutputInvalid: the answer was not JSON) and the reply "הסוכן לא הספיק לענות הפעם" in 2 of
# the 16 turns (turns 1 and 4 of that conversation). Haiku 3/3 passed in 15 turns, $0.0059, no failed call
# (run 45702519795). The owner chose this order after the numbers ("א נבדוק אותו", 21:31 UTC).
# Recorded Venice prices, not direct Google prices; the ceiling is Flash-Lite's, above Haiku's ('0.10', '0.50').
# Owner 2026-11-29 (~19:02Z), after the production incidents of that day (18:07Z, 18:08Z, 18:57Z: English reasoning in a
# Hebrew reply, a failed answer to a long brief), verbatim: "אם לונה עושה את העבודה ויודע לפרט אין לי בעיה איתו גם סונט
# מעולה והיקו אתה מחליט אני חושב שלפי עלויות לונה טוב אבל אם סונט נותן תפוקה לעניין כמו שצריך בהרבה יותר מלונה אז סונט
# אם אין הבדל אז לונה". Claude Code's reading (the owner left the choice to it): reliability first, then cost -- Sonnet
# first, Luna when Venice does not offer Sonnet. The owner, 2026-11-29 ~19:08Z, on whether to measure Luna against
# Sonnet first, verbatim: "לא צריך להשוות בין לונה לסונט תשאיר את זה ככה" -- no comparison; the order stays as it is.
# Prices are the recorded Venice list prices (docs/venice_prices_snapshot.md, claude-sonnet-5-5 $2.00 / $10.00; the
# comment of 2026-11-18 above). The ceiling is Sonnet's, above Luna's ('0.10', '0.50'), so neither is refused.
VENICE_MODELS = ('claude-sonnet-5-5', 'openai-gpt-6-luna')
VENICE_CEILING_USD_PER_M = ('2.00', '10.00')


def venice_profile() -> dict:
    """The agent's Venice profile, as budget.quote takes it."""
    from decimal import Decimal
    return {'models': VENICE_MODELS, 'ceiling': tuple(Decimal(x) for x in VENICE_CEILING_USD_PER_M), 'select': 'order'}


def profile_for_sketch() -> dict:
    """The profile of a direction sketch's words (S6.3): the conversation agent's own model list and price ceiling, so the
    sketch takes no new model or provider decision (the design's section 5.4; the owner's answers of 2026-11-27 leave the
    models as they are). One named accessor: tests/test_conversation_agent_sonnet.py still lets only the conversation read
    venice_profile() itself, and tests/test_direction_sketch_offer.py lets only the sketch route read this one."""
    return venice_profile()


# The owner, 2026-11-19: measure cheap Venice models for the conversation agent before choosing one ("a model inside
# Venice that is free or very cheap and good at understanding the customer"). REHEARSAL ONLY: production quotes with
# venice_profile() above, and a change of the agent's model stays the owner's decision. One model per candidate, its
# ceiling = its list price on Venice's pricing page (docs/venice_prices_snapshot.md, read 2026-10-19): if Venice now
# asks more, select_model refuses it before any request -- loud, never a pricier call.
CANDIDATES = {
    'gemini-3-5-flash-lite': ('0.38', '3.13'),
    'deepseek-v4-flash': ('0.14', '0.28'),
    'openai-gpt-oss-120b': ('0.07', '0.30'),
    'qwen3-235b-a22b-instruct-2507': ('0.15', '0.75'),
    'openai-gpt-6-luna': ('0.10', '0.50'),
    'claude-haiku-5-5': ('0.10', '0.50'),
    'claude-sonnet-5-5': ('2.00', '10.00'),     # docs/venice_prices_snapshot.md; the agent's primary since 2026-11-29
}


def candidate_profile(model: str) -> dict:
    """One candidate's Venice profile for a rehearsal. An unknown name raises: never a free-typed model or price."""
    from decimal import Decimal
    if model not in CANDIDATES:
        raise ValueError(f'unknown candidate {model!r}; known: {sorted(CANDIDATES)}')
    return {'models': (model,), 'ceiling': tuple(Decimal(x) for x in CANDIDATES[model]), 'select': 'order'}
# The owner, 2026-11-17: the flag is per account -- the agent runs for the listed accounts only, everyone else keeps
# the conversation as it was, one environment change away. Production is not the laboratory.
_ACCOUNT: contextvars.ContextVar = contextvars.ContextVar('conversation_agent_account', default=None)


def for_account(account_id):
    """Set the account of the turn being answered; returns the token for `release`."""
    return _ACCOUNT.set(str(account_id) if account_id else None)


def current_account() -> str | None:
    """The account of the turn being answered (for_account), or None outside a turn."""
    return _ACCOUNT.get()


def release(token) -> None:
    _ACCOUNT.reset(token)


def enabled(account_id=None) -> bool:
    """The flag: '1' on for everyone, '0' or unset off, 'accounts' on only for the accounts in
    OMNI_INTAKE_AGENT_ACCOUNTS (comma separated). Any other value is an error, never a silent default."""
    from . import free_conversation as FC
    value = os.environ.get(FLAG, '0').strip()
    if value not in ('0', '1', 'accounts'):
        raise ValueError(f'{FLAG} must be 0, 1 or accounts, not {value!r}')
    if FC.scoped():          # the free-conversation agent is the conversation agent, for the owner's account, with the flag on
        return True
    if value != 'accounts':
        return value == '1'
    allowed = {a.strip() for a in os.environ.get(ACCOUNTS, '').split(',') if a.strip()}
    if not allowed:
        raise ValueError(f'{FLAG}=accounts needs {ACCOUNTS}; none is listed')
    account = account_id if account_id is not None else _ACCOUNT.get()
    return account is not None and str(account) in allowed


# per question id: option -> the words that name it. A message naming two different options names none.
_YES = r'(?:^|\W)(?:כן|נכון|בטח|ודאי|כמובן|yes|yep|sure|correct|نعم|أجل|اجل|ايوه|أيوه|صحيح|أكيد|اكيد|طبعا|طبعًا|بالتأكيد)(?:\W|$)'
_NO = r'(?:^|\W)(?:לא|אין|בלי|no|nope|not|لا|كلا|ليس|بدون|من دون)(?:\W|$)'
# the words that name content_only without a bare yes or no (warehouse 122: a pasted brief is read by these, never by a bare "כן")
_CO_YES = r'תוכן בלבד|רק מידע|רק להציג|לא שומר'
_CO_NOUNS = r'טופס|הרשמה|הזמנות|نموذج|طلبات|حجوزات|\bforms?\b|\bbookings?\b|\borders?\b|\bsign-?ups?\b|\bregistration\b'     # what a visitor fills in or books: a negator beside one of these is its own negation
_CO_NO = r'שומר|טופס|הרשמה|הזמנות|نموذج|يحفظ|طلبات|حجوزات'
WORDS: dict[str, dict[str, str]] = {
    'personal_data': {'yes': _YES, 'no': _NO},
    'content_only': {'yes': _YES + '|' + _CO_YES, 'no': r'(?:^|\W)(?:לא|no|لا|كلا)(?:\W|$)|' + _CO_NO},
    'login': {'none': r'בלי (?:התחברות|כניסה|סיסמה)|אין צורך ב(?:התחברות|כניסה)|לא צריך (?:התחברות|כניסה)|no (?:login|sign-?in)',
              'simple': r'כניסה (?:פשוטה|עם סיסמה)|התחברות פשוטה|משתמש אחד|simple (?:login|sign-?in)',
              'roles': r'הרשאות|מנהל ועובד|תפקידים|roles'},
    'audience': {'internal': r'צוות|עובדים|פנימי|רק אני|internal|staff',
                 'public': r'לקוחות|ציבור|כולם|כל אחד|כל מי ש|מבקרים|גולשים|public|customers|visitors|anyone|everyone',
                 'both': r'שניהם|גם וגם|both'},
    'storage_intent': {'business': r'רק פרטי העסק|פרטי העסק|הטלפון שלי|לא נשמר|business',
                       'visitors': r'פרטים של (?:מבקרים|לקוחות|גולשים)|טופס|לשמור פרטים|visitors|form'},
    'access_scope': {'internal_link': r'כלי פנימי|רק אנחנו|רק אנו|פנימי|internal',
                     'add_login': r'(?:להוסיף )?התחברות למנהל|כניסה למנהל|add (?:a )?login',
                     'no_personal': r'לא לשמור פרטים|בלי פרטים אישיים|no personal'},
    'logo': {'none': r'אין (?:לי )?לוגו|בלי לוגו|ללא לוגו|no logo|don\'?t have a logo',
             'text': r'לוגו טקסטואלי|לוגו טקסט|שם העסק בכתב|text logo',
             'later': r'יש לי לוגו|אעלה (?:אותו )?אחר כך|אעלה לוגו|have a logo'},
    'unavailable': {'build_without': r'בלי זה|לבנות בלי|לוותר|build without',
                    'wait': r'לחכות|נחכה|wait'},
}


# Phrases that decide on their own, checked first: "לא שומרים כלום" contains "לא" and still means content only
# (conversation rehearsal 2026-11-17: "כן, רק להציג מידע ומחירים, לא שומרים כלום" named yes AND no, so nothing was
# set and the doors conversation dead-ended).
DECIDING: dict[str, tuple[tuple[str, str], ...]] = {
    'content_only': (('yes', r'תוכן בלבד|רק (?:להציג|מידע)|(?:לא|בלי) (?:ל)?(?:שמור|שומר|שומרים|נשמר|נשמרים) כלום|לא שומר(?:ים)? (?:נתונים|פרטים)'
                             # warehouse 122: a brief that says what the site does NOT have, in the three languages
                             r'|(?:בלי|ללא|אין)\s+(?:טופס|טפסים|הרשמה|הזמנות)'
                             r'|content[- ]only|(?:only|just)\s+(?:shows?|displays?|presents?)\s+(?:information|info|content)'
                             r'|(?:no|without)\s+(?:(?:online|any)\s+)?(?:forms?|orders?|bookings?|registration|sign-?ups?)'
                             r'|للعرض فقط|يعرض\s+(?:المعلومات|معلومات)\s+فقط|موقع\s+(?:محتوى|عرض)'
                             r'|(?:بدون|بلا)\s+(?:نموذج|نماذج|طلبات|حجوزات|تسجيل)'
                             r'|لا\s+(?:يوجد|توجد)\s+(?:نموذج|نماذج|طلبات|حجوزات|تسجيل)'),
                     ('no', r'(?:יש|צריך|עם) (?:טופס|הרשמה|הזמנות)|שומר(?:ים)? (?:פרטים|נתונים|הזמנות)'
                            r'|(?:with|has|have|needs?|includes?|including|add|want)\s+(?:an?\s+|the\s+)?'
                            r'(?:(?:online|order|booking|contact|registration|sign-?up)\s+)*(?:forms?|registrations?|orders?|bookings?|reservations?)'
                            r'|(?:stores?|saves?|keeps?)\s+(?:the\s+)?(?:orders|bookings|reservations|submissions)'
                            r'|(?:يوجد|فيه|مع|به|يحتوي على|يتضمن)\s+(?:نموذج|نماذج|طلبات|حجوزات|تسجيل)|يحفظ\s+(?:الطلبات|الحجوزات|الطلب)')),
    # Production 2026-11-19 (the owner's law-firm site): "כן, 03-5551234 נכון. לא לשמור פרטים" and "כן, אתר תוכן
    # בלבד ... בלי לשמור כלום" were not read -- "כן" confirmed the phone, "לא/בלי לשמור" answered this question --
    # and the agent asked the same question a third time. A negated "store" decides on its own.
    'personal_data': (('no', r'רק (?:הטלפון|הכתובת|פרטי העסק)|(?:לא|בלי|אל)\s+(?:ל|ת|י)?(?:שמור|שומר|שומרים|נשמר|נשמרים|שמרו|ישמרו|תשמרו)'
                             r'|שלא (?:נשמר|נשמרים|ישמרו|יישמרו|נשמור)'
                             # warehouse 122: the same fact, said in English and in Arabic
                             r'|(?:stores?|saves?|keeps?|collects?)\s+no\s+(?:personal\s+)?(?:details|data|information)'
                             r"|(?:does\s*n[o']?t|do\s*n[o']?t|will\s+not|won'?t|never)\s+(?:store|save|keep|collect)\s+(?:any\s+|the\s+)?(?:(?:customers?|visitors?|users?)'?s?'?\s+)?(?:personal\s+)?(?:details|data|information)"
                             r'|(?:لا|لن)\s+(?:يحفظ|تحفظ|يخزن|تخزن|يجمع|تجمع|نحفظ|نخزن|يسجل)\s+(?:أي|اي|أية|اية)?\s*(?:بيانات|معلومات)'
                             r'|(?:بدون|بلا)\s+(?:حفظ\s+)?(?:بيانات|معلومات)'),
                    ('yes', r'(?:שומר|שומרים|נשמרים|אוספים|אוסף)\s+(?:את\s+)?(?:פרטי|פרטים\s+של)\s+(?:הלקוחות|לקוחות|מבקרים|המבקרים)'
                            r"|(?:stores?|saves?|keeps?|collects?)\s+(?:the\s+)?(?:(?:customers?|visitors?|users?)'?s?\s+)?(?:personal\s+)?(?:details|data|information)"
                            r'|(?:يحفظ|تحفظ|يخزن|تخزن|يجمع|تجمع)\s+(?:بيانات|معلومات|أسماء)')),
}


# A question asked as yes/no ("האם צריך התחברות עם סיסמה?") is answered by a leading "לא" -- but only when the message
# names no option of its own ("לא, צריך הרשאות למנהל ועובד" names roles). The owner, 2026-11-17: "לא אני משנה את האתר
# דרך כאן בעתיד" was not read, the model's guess (roles) stayed and became a blocker. "לא יודע", "לא בטוח" and "לא משנה"
# are not a no.
LEADING_NO = r'^\s*(?:לא(?!\s+(?:יודע|יודעת|בטוח|בטוחה|הבנתי|ברור|משנה))|no(?!\s+idea)|nope|لا(?!\s+(?:أعرف|اعرف|أدري|ادري|فهمت))|كلا)(?:\W|$)'
YES_NO_QUESTIONS = {'login': 'none'}
# A leading no that is a word of its own: the message starts with it and a clause break (comma, full stop, colon, dash) follows
# it at once ("לא, בלי טופס", "no, no booking form"). "לא שומרים כלום" and "no forms" begin with the negator of the phrase
# itself, and "לא בעיה" / "no problem" are idioms: none of them is a bare no.
_BARE_LEADING_NO = re.compile(r'^\s*(?:לא|no|nope|لا|كلا)\s*[,.;:!\u060c\u061b\u2013\u2014-]', re.I)


# What a sentence is ABOUT. A bare "לא" in "לא צריך התחברות" answers the sign-in question, not the one about personal
# details (the owner's real conversation, 2026-11-30: that "לא" was recorded on personal_data, and the check "personal
# details: no, or yes?" then came back every turn). A yes or no that sits in a sentence about ANOTHER topic is that
# topic's answer; it is never read as this question's bare yes or no.
TOPICS = {'login': r'התחברות|להתחבר|סיסמה|סיסמא|(?:log-?in|sign-?in)',
          'personal_data': r'פרטים אישיים|פרטי(?:ם)? (?:של )?(?:מבקרים|לקוחות|אנשים)|personal (?:data|details)',
          'content_only': r'תוכן בלבד|אתר תוכן|content[- ]only'}
OTHER_TOPICS = {'personal_data': ('login',), 'login': ('personal_data',), 'content_only': ('login', 'personal_data'),
                'access_scope': ()}
_BARE = re.compile(r'(?:^|(?<=\W))(?:כן|נכון|בטח|ודאי|כמובן|לא|שניהם|גם וגם|שתיהן|yes|yep|sure|correct|no|nope|both|neither|نعم|أجل|اجل|صحيح|أكيد|طبعا|لا|كلا|كلاهما)(?=\W|$)', re.I)


def _about_another_topic(question_id: str, t: str) -> bool:
    own = TOPICS.get(question_id)
    if own and re.search(own, t, re.I):
        return False
    return any(re.search(TOPICS[o], t, re.I) for o in OTHER_TOPICS.get(question_id, ()))


# Who may see what the visitors leave -- read from the customer's own words (the owner, 2026-11-30: "האתר פתוח לכולם
# לצפייה, בלי התחברות. הפניות מהטופס נשמרות במערכת ורק אני רואה אותן" = a PUBLIC site with no visitor sign-in, the form's
# inquiries seen by him alone). That is `add_login` ("a sign-in for the manager, the public only fills a form"), not
# `internal_link` ("an internal tool, only we get the link"). A sensitive answer is decided only by a CLEAN phrase: when the
# words contradict themselves (a password for me, and no password) or negate the very thing, nothing is decided and the
# question is asked again (review of #615).
_OWNER_SEES = (r'(?:ורק|רק) (?:אני|המנהל|בעל העסק|הבעלים|אנחנו) (?:רואה|רואים|יכול|יכולים|יראה|יראו|אראה|אקבל|מקבל|מקבלים)'
               r'|only (?:i|me|the owner|the admin)(?: can)? (?:see|view|read|get)|only (?:i|the owner) (?:will )?(?:see|view)')
_VISITORS_NO_LOGIN = r'(?:(?:בלי|ללא|אין)\s+(?:צורך\s+ב)?התחברות|(?:without|no)\s+(?:a\s+)?(?:log-?in|sign-?in)(?:\s+for\s+visitors)?)'
_NO_PASSWORD = r'(?:בלי|ללא|אין|לא צריך|לא צריכים)\s+(?:צורך\s+ב)?(?:סיסמה|סיסמא|סיסמאות|כניסה)'
_OWNER_SIGNS_IN = (r'(?:אני|אנחנו) נכנס(?:ים)?(?: עם סיסמה)?|(?:עם|אחרי|דרך)\s+(?:כניסה\s+)?(?:עם\s+)?סיסמה'
                   r'|(?:התחברות|כניסה) למנהל|i (?:log|sign) in|with a password|admin (?:log-?in|sign-?in)')
_FORM_ONLY = (r'(?:ממלאים|ימלאו|מילוי) טופס|(?:הפניות|ההודעות|הלידים) (?:מהטופס|מגיעות|נשמרות)'
              r'|(?:fill|fills|submit|submits) (?:in )?(?:a |the )?form|form submissions')
_INTERNAL = r'כלי פנימי|רק אנחנו|רק אנו|רק (?:העובדים|הצוות)|(?:לשימוש|שימוש) פנימי|internal (?:tool|use)|only us'
_NO_PERSONAL = (r'(?:לא|בלי|אל)\s+(?:ל|ת|י)?(?:שמור|שומר|שומרים|נשמר|נשמרים|ישמרו|יישמרו|נשמור|תשמרו)\s+(?:שום\s+)?'
                r'(?:פרטים|מידע|כלום)|בלי פרטים אישיים|שלא (?:ישמרו|יישמרו|נשמר)'
                r"|(?:do not|don't|dont|never) (?:store|keep|save) (?:any )?(?:personal )?(?:details|data|information)?"
                r'|no personal (?:data|details)')


_NEGATION = r'(?<![\w֐-׿])(?:לא|בלי|ללא|אין|שלא)(?![\w֐-׿])'
_CLAUSE_END = ',.;!?\n'


def _negated(t: str, rx: str) -> bool:
    """Does a negation word (לא / בלי / ללא / אין / שלא, also "לא צריך", "לא רוצה") stand in front of a match of `rx` in the same
    clause? "זה לא כלי פנימי", "אני לא נכנס עם סיסמה", "לא צריך שרק אני אראה". The phrases that are themselves a
    negation ("בלי התחברות", "בלי סיסמה") are taken out first: they belong to their own word, not to the next one."""
    plain = re.sub(_NO_PASSWORD, ' ', re.sub(_VISITORS_NO_LOGIN, ' ', t))
    for m in re.finditer(rx, plain):
        start = max(plain.rfind(c, 0, m.start()) for c in _CLAUSE_END) + 1
        if re.search(_NEGATION, plain[start:m.start()]):
            return True
    return False


def access_scope_choice(text: str) -> str | None:
    """'add_login' | 'internal_link' | 'no_personal' | None. None for anything that is not one clean answer: a negation
    that governs the thing named (or a contradiction) decides nothing and the question is asked again."""
    t = (text or '').lower()
    has = lambda rx: bool(re.search(rx, t))
    if any(_negated(t, rx) for rx in (_OWNER_SEES, _OWNER_SIGNS_IN, _INTERNAL, _FORM_ONLY)):
        return None
    owner, form, signs_in = has(_OWNER_SEES), has(_FORM_ONLY), has(_OWNER_SIGNS_IN)
    no_login, no_pass, internal, no_personal = (has(_VISITORS_NO_LOGIN), has(_NO_PASSWORD), has(_INTERNAL),
                                                has(_NO_PERSONAL))
    if no_pass and (owner or form or signs_in or internal):
        return None                                  # "no password" with "I sign in" / "only I see": it contradicts itself
    if no_personal:
        return 'no_personal' if not (owner or form or signs_in or internal) else None
    if internal:
        return 'internal_link' if not (owner or form or signs_in) else None
    if (owner or form) and (no_login or signs_in or form and owner):
        return 'add_login'                           # the public fills a form, the manager alone sees what arrives
    if signs_in and (form or owner):
        return 'add_login'
    return None


# ---- FAIL-CLOSED for the sensitive fields (third review of #615, 2026-11-30)
# What is kept about people, who may sign in, who may see what they leave: free text can only PROPOSE a value for these. The
# agent then asks ONE short question that says the proposal back in plain words, and only an explicit yes (or the button)
# sets the field, with source "answer". A "no" asks the original question again. Any negator in the sentence -- a word list
# can never be complete -- makes no proposal at all. So a phrase the readers misjudge costs one question, never a wrong value.
SENSITIVE = ('access_scope', 'personal_data', 'login')        # + payments: no payments question exists yet
_YES_WORDS = frozenset('כן נכון בדיוק בטח ודאי כמובן בהחלט אוקי אוקיי סבבה yes yep yeah correct right sure ok okay نعم أجل اجل ايوه أيوه صحيح بالضبط أكيد اكيد طبعا طبعًا تمام حسنا'.split())
_NO_WORDS = frozenset('לא no nope nah لا كلا'.split())
_POLITE = frozenset('תודה בבקשה רב thanks thank you please'.split())
_NEGATORS = (r"(?<![\w֐-׿])(?:ו?לא|ו?בלי|ו?ללא|ו?אל|אינו|אינה|אינם|אינן|אינני|איני|איננו|איננה|אין|ואין|שלא|מה פתאום"
             r"|אף|ما\s+في|مش|not|no|nor|none|don'?t|doesn'?t|didn'?t|won'?t|never|without|لا|ولا|بدون|من دون|بلا|ليس|ليست|لن|كلا)(?![\w֐-׿])")
# negations that ARE an answer, taken out before the scan ("no sign-in for the visitors", "do not keep personal details")
# the owner, 2026-11-30 (a bakery): "לא צריך התחברות" is the answer to the SIGN-IN question; it stood in the way of the answer
# "לא שומרים פרטים אישיים" in the same message, because any negator stopped every proposal
# "לא צריך סיסמה" is the sign-in answer only when nothing is offered instead: "לא צריך סיסמה אלא קוד חד פעמי למנהל" and "לא צריך
# סיסמה, רק למנהל" are an alternative or a contradiction, and keep their negator (so they propose nothing)
_OWN_NEGATIONS = (r'(?:(?:בלי|ללא|אין)\s+(?:צורך\s+ב)?התחברות)'
                  r'|(?:לא\s+(?:צורך\s+ב|צריך\s+|צריכה\s+|צריכים\s+)?(?:התחברות|סיסמה|סיסמא)'
                  r'(?!\s*[,،]?\s*(?:אלא|רק|חוץ|מלבד|אבל|למעט)(?![\w֐-׿])))'
                  r'|(?:(?:without|no)\s+(?:a\s+)?(?:log-?in|sign-?in))')


def explicit_yesno(text: str) -> str | None:
    """'yes' | 'no' | None: the WHOLE message is a yes or a no (a polite word may stand with it), nothing else."""
    if '?' in (text or '') or '؟' in (text or ''):
        return None                                  # "כן?" is a question back, not a yes (fourth review of #615)
    tokens = [t for t in re.sub(r'[^\w֐-׿\s]', ' ', (text or '').lower()).split() if t not in _POLITE]
    if not tokens:
        return None
    if tokens == ['לא', 'נכון']:
        return 'no'
    if all(t in _YES_WORDS for t in tokens):
        return 'yes'
    if all(t in _NO_WORDS for t in tokens):
        return 'no'
    return None


def may_propose(text: str) -> bool:
    """May this free text suggest a value for a sensitive field? Not when any negator stands anywhere in it (after the
    negations that are themselves an answer are taken out); a bare yes or no is explicit, so it may."""
    if explicit_yesno(text) is not None:
        return True
    plain = re.sub(_NO_PERSONAL, ' ', re.sub(_OWN_NEGATIONS, ' ', (text or '').lower()))
    return not re.search(_NEGATORS, plain)


def source_text(questions, qid: str, message: str) -> str:
    """The words that gave line `qid` its value: its numbered part of the reply, else the whole message."""
    ids = [q.id for q in questions]
    segs = numbered_segments(message, len(ids))
    if qid in ids and segs.get(ids.index(qid) + 1):
        return segs[ids.index(qid) + 1]
    return message


# The owner, 2026-11-30 22:11Z (production, prj_1OUkjJ1E02UHlQ): "האתר לא ישמור שום פרטים של אנשים. נכון? (כן / לא)". He meant
# "no details are kept" and typed "לא": a "no" to a sentence that itself says "not". The sentence read as "not correct", the
# conversation asked again, and the owner was stuck. Every confirmation below states the fact POSITIVELY, so that "yes"
# means the stated fact and "no" means its opposite (tests/test_confirmation_is_positive.py checks every sentence: no
# negator in the statement itself).
CONFIRM = {
    'access_scope': {
        'add_login': ('רק לוודא: האתר פתוח לכולם לצפייה, הפניות מהטופס נשמרות, ורק אתם רואים אותן אחרי כניסה עם סיסמה. נכון? (כן / לא)',
                      'Just to check: the site is open to everyone to look at, the form inquiries are saved, and only you see them after signing in with a password. Right? (yes / no)'),
        'internal_link': ('רק לוודא: זה כלי פנימי, הקישור נשאר אצלכם, ורק אתם משתמשים בו. פרטים של אנשים נשמרים בו. נכון? (כן / לא)',
                          'Just to check: this is an internal tool, the link stays with you and only you use it. People\'s details are kept in it. Right? (yes / no)'),
        'no_personal': ('רק לוודא: האתר אנונימי לגמרי. המבקרים משתמשים בו, וכל פרט שלהם (שם, טלפון, מייל) נשאר אצלם. נכון? (כן / לא)',
                        'Just to check: the site is fully anonymous. Visitors use it and every detail of theirs (name, phone, email) stays with them. Right? (yes / no)')},
    'personal_data': {
        'yes': ('רק לוודא: האתר ישמור פרטים של אנשים (שם, טלפון, מייל). נכון? (כן / לא)',
                'Just to check: the site will keep details of people (name, phone, email). Right? (yes / no)'),
        'no': ('רק לוודא: האתר אנונימי לגמרי. המבקרים משתמשים בו, וכל פרט שלהם (שם, טלפון, מייל) נשאר אצלם. נכון? (כן / לא)',
               'Just to check: the site is fully anonymous. Visitors use it and every detail of theirs (name, phone, email) stays with them. Right? (yes / no)')},
    # warehouse 122: read from a pasted brief; said back as a statement of what the site IS, so "yes" means that statement
    'content_only': {
        'yes': ('רק לוודא: זה אתר תוכן: הוא מציג מידע, מחירים וקישורים, והמבקרים רק קוראים אותו, וכל מה שהם עושים בו נשאר אצלם. נכון? (כן / לא)',
                'Just to check: this is a content site: it shows information, prices and links, and visitors only read it, and whatever they do there stays with them. Right? (yes / no)'),
        'no': ('רק לוודא: האתר שומר מידע: יש בו טופס, הזמנות או רשימה שמתעדכנת. נכון? (כן / לא)',
               'Just to check: the site keeps information: it has a form, orders or a list that changes. Right? (yes / no)')},
    'login': {
        'none': ('רק לוודא: כל אחד פותח את האתר ומשתמש בו ישר, הכניסה פתוחה לכולם. נכון? (כן / לא)',
                 'Just to check: anyone opens the site and uses it right away; entry is open to everyone. Right? (yes / no)'),
        'simple': ('רק לוודא: צריך כניסה פשוטה עם סיסמה, אותן הרשאות לכולם. נכון? (כן / לא)',
                   'Just to check: a simple sign-in with a password, the same rights for everyone. Right? (yes / no)'),
        'roles': ('רק לוודא: צריך כניסה עם הרשאות שונות, למשל מנהל ועובד. נכון? (כן / לא)',
                  'Just to check: a sign-in with different rights, for example manager and staff. Right? (yes / no)')},
}


def confirm_question(field_: str, value: str, lang: str = 'he') -> str:
    """The one short question that says a proposed sensitive value back, in plain words."""
    pair = CONFIRM.get(field_, {}).get(value)
    if pair is None:
        raise ValueError(f'no confirmation is written for {field_}={value!r}')
    if lang == 'ar':
        return CONFIRM_AR[field_][value]
    return pair[0 if lang == 'he' else 1]


_CONFIRM_OPEN = {'he': 'רק לוודא:', 'en': 'Just to check:', 'ar': 'فقط للتأكد:'}
_CONFIRM_TAIL = {'he': 'נכון? (כן / לא)', 'en': 'Right? (yes / no)', 'ar': 'صحيح؟ (نعم / لا)'}


def confirm_questions(pairs, lang: str = 'he') -> str:
    """ONE short question that says every proposed sensitive value back (warehouse 122: a brief that states several is
    confirmed with one "yes", not one question each). One pair is exactly `confirm_question`; several are their statements
    in one message, each stated positively, under one opening and one "right? (yes / no)"."""
    pairs = list(pairs)
    if not pairs:
        raise ValueError('nothing to confirm')
    if len(pairs) == 1:
        return confirm_question(pairs[0][0], pairs[0][1], lang)
    key = lang if lang in _CONFIRM_OPEN else 'en'
    statements = []
    for field_, value in pairs:
        text = confirm_question(field_, value, lang).strip()
        if not (text.startswith(_CONFIRM_OPEN[key]) and text.endswith(_CONFIRM_TAIL[key])):
            raise ValueError(f'the confirmation of {field_}={value!r} is not in the shape that can be combined')
        body = text[len(_CONFIRM_OPEN[key]):-len(_CONFIRM_TAIL[key])].strip()
        statements.append(body[:1].upper() + body[1:] if key == 'en' else body)
    return f'{_CONFIRM_OPEN[key]} ' + ' '.join(statements) + f' {_CONFIRM_TAIL[key]}'


_OPPOSITE = {'yes': 'no', 'no': 'yes'}


def _deciding_values(qid: str, t: str) -> set[str]:
    """The values the DECIDING phrases of `qid` state in `t`, negation- and question-safe: a phrase under a negator is not
    stated; a phrase asked as a question ("יש טופס? לא") is answered by what follows its question mark: a no turns it round."""
    out: set[str] = set()
    for value, rx in DECIDING.get(qid, ()):
        for m in re.finditer(rx, t, re.I):
            if _KOSHER.match(t, m.start()):
                continue
            if _asks(t, m.end()):
                q = _CLAUSE_BREAK.search(t, m.end())
                tail = t[q.end():] if q else ''
                if re.match(LEADING_NO, tail, re.I):
                    out.add(_OPPOSITE.get(value, value))
                elif re.match(_YES, tail, re.I):
                    out.add(value)
                continue
            if not under_negator(t, m.start(), m.end()):
                out.add(value)
    return out


# the customer's own "כן" at the head of an answer, before a clause break: the yes to the question that was asked
_LEADING_YES = re.compile(r'^\s*(?:כן|yes|yeah|yep|نعم|أجل)\s*[,.;:!\u060c-]', re.I)


def clean_leading_yes(qid: str, text: str) -> bool:
    """The customer's "כן" at the head of an answer that itself STATES the value with a phrase of its own and names nothing else
    a visitor fills in or books: "כן, אתר תוכן בלבד, לא שומרים כלום" is a yes; "yes, there is a booking form" is not (the fourth
    review of #699: a yes recorded from words that say the opposite)."""
    t = (text or '').strip().lower()
    if qid not in VOLUNTEERED or not re.match(_LEADING_YES, t) or mixed_signal(qid, t) or 'yes' not in _deciding_values(qid, t):
        return False
    spans = [m.span() for value, rx in DECIDING.get(qid, ()) if value == 'yes' for m in re.finditer(rx, t, re.I)]
    return not any(not any(a <= m.start() and m.end() <= b for a, b in spans) for m in re.finditer(_CO_NOUNS, t, re.I))


_EXCEPT = (r"(?<![\w\u0590-\u05ff])(?:except|apart\s+from|other\s+than|beyond|חוץ|מלבד|למעט|מעבר|إلا|عدا|بخلاف|باستثناء)"
           r"(?![\w\u0590-\u05ff])")


def _noun_beside_negator(qid: str, t: str, clean: list) -> bool:
    """A cue noun ("טופס", "הזמנות", "نموذج") with a negator ANYWHERE in its clause, before or after it, that is not part of a
    clean deciding phrase: "טופס לא צריך", "הזמנות לא יהיו", "مش محتاجين نموذج" carry their own negation, and the noun alone
    would record the opposite of what the customer means (the fourth review of #699)."""
    bounds, at = [], 0
    for m in _CLAUSE_BREAK.finditer(t):
        bounds.append((at, m.start()))
        at = m.end()
    bounds.append((at, len(t)))
    for rx in ((_CO_NOUNS,) if qid == 'content_only' else ()):
        for m in re.finditer(rx, t, re.I):
            if _KOSHER.match(t, m.start()) or any(a <= m.start() and m.end() <= b for a, b in clean):
                continue
            a0, b0 = next(((a, b) for a, b in bounds if a <= m.start() < b + 1), (0, len(t)))
            masked = ''.join(' ' if any(x <= i < y for x, y in clean) else ch for i, ch in enumerate(t[a0:b0], a0))
            if re.search(_NEGATORS, masked, re.I):
                return True
    return False


def _stated_values(qid: str, t: str) -> set[str]:
    """Every value the clean phrases AND the cue nouns of `qid` state in `t` (the set `volunteered` reads)."""
    out: set[str] = set()
    for value, rx in list(DECIDING.get(qid, ())) + list(_CUES.get(qid, {}).items()):
        for m in re.finditer(rx, t, re.I):
            if not _KOSHER.match(t, m.start()) and not under_negator(t, m.start(), m.end()) and not _asks(t, m.end()):
                out.add(value)
    return out


def mixed_signal(qid: str, text: str) -> bool:
    """THE rule of a sensitive or volunteered field (`VOLUNTEERED`), for every reader of it: a reply with a mixed signal
    records nothing and the field is asked again. Mixed is: a doubt about the topic ("אולי", "לא בטוח"); two values (a phrase
    for each); a negator that touches a deciding phrase ("לא בלי טופס", "לא צריך טופס"); a bare "לא" of its own, before a
    clause break, beside a phrase that says yes ("לא, בלי טופס", "no, no booking form"). One clean value, or nothing, is not
    mixed. Used by `typed_choice` (so by `read_answers`) and by `volunteered`; the phrase lists are not part of it."""
    if qid not in VOLUNTEERED:
        return False
    t = (text or '').strip().lower()
    if not t:
        return False
    if doubts(t):
        return True
    clean, negated = [], []
    for _value, rx in DECIDING.get(qid, ()):
        for m in re.finditer(rx, t, re.I):
            if not _KOSHER.match(t, m.start()):
                (negated if under_negator(t, m.start(), m.end()) else clean).append(m.span())
    # a phrase inside another phrase that stands clean is part of it: "לא שומרים נתונים" holds "שומרים נתונים"
    if any(not any(a <= x and y <= b for a, b in clean) for x, y in negated):
        return True
    if _noun_beside_negator(qid, t, clean):
        return True
    if re.search(_EXCEPT, t, re.I) and (_stated_values(qid, t) or _deciding_values(qid, t)):
        return True                       # "no forms except a contact form", "כן, ושלא נשמור כלום מעבר לזה": a limit is not a clean value
    values = _deciding_values(qid, t)
    if len(values) > 1 or (not values and len(_stated_values(qid, t)) > 1):
        return True            # two values, and no deciding phrase to settle it (cue words on both sides)
    return bool(values) and bool(re.match(_BARE_LEADING_NO, t)) and 'no' not in values


def typed_choice(question, text: str, *, bare: bool = True) -> str | None:
    """The option a typed message names for this question, or None (none named, or two different ones).
    `bare` False: a plain "כן" / "לא" is not an answer to this question (it belongs to the first question asked, or to
    nobody); only words that name an option are."""
    words = WORDS.get(getattr(question, 'id', ''))
    t = (text or '').strip().lower()
    if not words or not t:
        return None
    from . import free_conversation as FC
    if bare and FC.scoped() and question.id in FC.OFFERS and FC.offer_answer(question.id, explicit_yesno(t)):
        return FC.offer_answer(question.id, explicit_yesno(t))     # the free-conversation agent asked it as an offer: yes / no answers it
    if question.id == 'access_scope':
        return access_scope_choice(t)
    if mixed_signal(question.id, t):
        return None
    deciding = _deciding_values(question.id, t)
    if len(deciding) == 1:
        return next(iter(deciding))
    if question.id in VOLUNTEERED and any(_deciding_values(o, t) for o in VOLUNTEERED if o != question.id):
        return None     # a phrase of the OTHER sensitive field stands here: its "בלי" / "no" is not this field's bare answer
    original = t
    if not bare:
        t = _BARE.sub(lambda m: ' ' * len(m.group(0)), t)       # same length: the matches below keep their place in `original`
    if question.id in VOLUNTEERED:
        # warehouse 122: a cue under a negator is not that cue ("זה לא אתר תוכן בלבד" is not "תוכן בלבד")
        hits = {value for value, rx in words.items()
                if any(not under_negator(original, m.start(), m.end()) and not _asks(original, m.end())
                       for m in re.finditer(rx, t, re.I))}
    else:
        hits = {value for value, rx in words.items() if re.search(rx, t, re.I)}
    only_bare = hits <= {'yes', 'no'} and bool(hits) or (not hits and question.id in YES_NO_QUESTIONS)
    if only_bare and _about_another_topic(question.id, t if bare else (text or '').lower()):
        return None                                    # "לא צריך התחברות" is the sign-in answer, not this one's
    if len(hits) == 2 and {'yes', 'no'} <= hits:
        return None                                    # "כן... לא" -- not an answer
    if bare and not hits and question.id in YES_NO_QUESTIONS and re.search(LEADING_NO, t, re.I):
        return YES_NO_QUESTIONS[question.id]
    return hits.pop() if len(hits) == 1 else None


# ---- what a pasted brief already states (warehouse 122, owner 2026-12-06: what the brief already answers is not asked)
# The three readers above answer an AWAITED question. A customer who pastes the whole brief answers questions nobody asked
# yet; `volunteered` reads the customer's own words for them, clause by clause. A reading is clean only when
#   * a phrase that decides, or a cue of the field, stands in the clause and no negator stands in front of it ("בלי טופס" is
#     not the cue "טופס"; "بدون نموذج" is not the cue "نموذج"; "does not store personal data" is not "stores personal data");
#   * every clause that names the field names the same value (two values = the customer said both: asked, not guessed);
#   * it is not a bare yes or no (that answers only an awaited question).
# What it reads for a sensitive field is only a PROPOSAL: the caller says it back once, in one positive message.
VOLUNTEERED = ('personal_data', 'content_only')     # login is read from the message by the interpreter; access_scope is asked
_CUES = {'content_only': {'yes': _CO_YES, 'no': _CO_NO}}
_CLAUSE_BREAK = re.compile(r'[,.;:!?\n\u060c\u061f]|(?<![\w\u0590-\u05ff])(?:אבל|אך|אלא|but|however|لكن|ولكن)(?![\w\u0590-\u05ff])|\u2014|(?<=\s)[-\u2013](?=\s)', re.I)
_KOSHER = re.compile(r'שומר(?:ת|ים|ות)\s+(?:כשרות|שבת|מצוות)')
QUOTE_MAX = 160


def _asks(text: str, end: int) -> bool:
    """The clause that holds the phrase ends in a question mark: "שומרים פרטי לקוחות? לא" asks, it does not state."""
    m = _CLAUSE_BREAK.search(text, end)
    return bool(m and m.group(0) in ('?', '\u061f'))


def under_negator(text: str, start: int, end: int) -> bool:
    """A negator stands in front of text[start:end] in the same clause (a comma, a full stop, a colon, a line end or "אבל" /
    "but" / "لكن" begins a new clause), and the words matched carry none of their own: "בלי טופס" is a cue with its own
    negation (its meaning is the negation), "טופס" after "בלי" is the thing that is not there. A cue that carries its own
    negation after ANOTHER negator is a double negation, neither a yes nor a no: "לא בלי טופס", "I'm not saying we store no
    personal data" (a negator right before it, or "not saying / not that we ...")."""
    before = text[:start]
    last = None
    for m in _CLAUSE_BREAK.finditer(before):
        last = m
    clause = before[last.end():] if last else before
    if re.search(_NEGATORS, text[start:end], re.I):
        return bool(re.search(_NEGATORS + r'\s*$', clause, re.I)
                    or re.search(r"(?:\bnot|n't)\s+(?:saying|claiming|that)\b[^.]*$", clause, re.I))
    return bool(re.search(_NEGATORS, clause, re.I))


def _clause_values(qid: str, text: str) -> dict[str, str]:
    """{value: the clause that states it} for one field, over the whole text; negated cues and bare words excluded."""
    text = text or ''
    if mixed_signal(qid, text):
        return {}
    found: dict[str, str] = {}
    bounds, at = [], 0
    for m in _CLAUSE_BREAK.finditer(text):
        bounds.append((at, m.start()))
        at = m.end()
    bounds.append((at, len(text)))
    patterns = [(value, rx) for value, rx in DECIDING.get(qid, ())] + [(value, rx) for value, rx in _CUES.get(qid, {}).items()]
    for value, rx in patterns:
        for m in re.finditer(rx, text, re.I):
            if _KOSHER.match(text, m.start()):
                continue                                    # "שומרת כשרות" keeps the dietary law, it does not keep records
            if under_negator(text, m.start(), m.end()) or _asks(text, m.end()):
                continue
            clause = next((text[a:b] for a, b in bounds if a <= m.start() < b + 1), m.group(0))
            found.setdefault(value, ' '.join(clause.split())[:QUOTE_MAX] or m.group(0))
    return found


_DOUBT = re.compile(r"לא\s+(?:בטוח|בטוחה|יודע|יודעת)|(?<![\w\u0590-\u05ff])אולי|כנראה|\b(?:maybe|perhaps|probably)\b|not\s+sure|don'?t\s+know|لست\s+متأكد|لا\s+(?:أعرف|اعرف|أدري)|ربما|قد\s+يكون", re.I)


def doubts(text: str) -> bool:
    """The customer says they are not sure: nothing is proposed from that message (the rule of may_propose, for a doubt that
    stands in another clause than the cue). A doubt that is about a page fact ("שעות פתיחה: לא יודע") is not about the
    sensitive topics and does not stop their proposals: it is the answer "left off the page" of that fact."""
    clauses = [c for c in re.split(r'[\n.!?\u061f,;\u060c\u061b]+', text or '') if c.strip()]
    for i, clause in enumerate(clauses):
        m = _DOUBT.search(clause)
        if not m:
            continue
        # "שעות פתיחה, לא יודע": a clause that is only the doubt is about what the clause before it names
        alone = not re.sub(r'\W+', '', clause[:m.start()] + clause[m.end():])
        about = clause if not alone or not i else clauses[i - 1] + ' ' + clause
        if not any(re.search(ASKS_ABOUT[k], about, re.I) for k in ('phone', 'hours', 'address')):
            return True
    return False


def volunteered(questions, text: str) -> dict[str, tuple[str, str]]:
    """{question id: (value, the customer's clause)} for each open question the WHOLE text already answers cleanly. A field
    whose clauses disagree, or that the words do not name, is absent: it stays a question. Never a bare "כן" / "לא"."""
    out: dict[str, tuple[str, str]] = {}
    for q in questions or ():
        qid = getattr(q, 'id', '')
        if qid not in VOLUNTEERED:
            continue
        values = _clause_values(qid, text)
        if len(values) == 1:
            value, quote = next(iter(values.items()))
            out[qid] = (value, quote)
    return out


# ---- free answers to several questions at once (the owner, 2026-11-30)
# One message lists what is missing, numbered. The customer answers in ANY form -- "1 כל אחד, 2 למייל, אין לוגו" -- and
# each answer is mapped to the question it answers. A number marks an answer only inside a run 1, 2, 3 ... that starts
# at 1 ("6 השירותים, 4 אנשי הצוות" is a count, not an answer).
# A marker is a number, then either white space ("1 כן") or one of ). : - – with the answer right behind it ("1.לא", "2:כן") --
# but never a punctuation mark followed by a digit ("1.5", "10:30" are numbers, not answers). A hyphen glued to its answer counts
# only before a non-Latin letter ("1-לא"; "1-on-1 coaching" and "1-stop shop" are phrases). It may follow a comma too
# ("1.לא,2.כן") but not the comma of a decimal ("1,2 מטר"). Owner 2026-12-06: "1.לא 2.כן" was "not understood".
_MARK = re.compile(r'(?:(?<=\s)|(?<=[,;])(?<!\d,)(?<!\d;)|^)(\d{1,2})(?:\s*(?:[).:](?:\s+(?=\S)|(?=[^\d\s]))|[\-–](?:\s+(?=\S)|(?=[^\W\d_A-Za-z])))|\s+(?=\S))')


def numbered_part(text: str, number: int, lines: int = 0) -> str:
    """The customer's part for line `number` of a numbered message when the reply skipped lines ("1 ..., 2 ..., 4 ...", or
    "2 ...\n4 ..."): `numbered_segments` needs a run that starts at 1, this reads the marker of that number alone, up to the next
    marker that follows it. A marker counts only when it names a line the message had (`lines`): "12 סוגי סלטים" is text, not
    line 12. Needs at least two markers (one is a count, "6 השירותים"). '' when there is none."""
    marks = [(m.start(), m.end(), int(m.group(1))) for m in _MARK.finditer(text or '')]
    if lines:
        marks = [mk for mk in marks if mk[2] <= lines]
    if len(marks) < 2:
        return ''
    for i, (_start, end, n) in enumerate(marks):
        if n == number:
            nxt = next((st for st, _e, k in marks[i + 1:] if k > number), len(text))
            return text[end:nxt].strip(' ,;\n')
    return ''


def numbered_segments(text: str, lines: int = 0) -> dict[int, str]:
    """{1: 'first answer', 2: 'second'} when `text` numbers its answers 1, 2, ...; {} when it does not. A reply that
    answers one line only ("2 שירותים, צוות") is read the same when `lines` (how many lines the list had) says that
    number is one of them and the reply starts with it."""
    marks = [(m.start(), m.end(), int(m.group(1))) for m in _MARK.finditer(text or '')]
    chain, want = [], 1
    for start, end, n in marks:
        if n == want:
            chain.append((start, end, n))
            want += 1
    if len(chain) < 2:
        first = marks[0] if marks else None
        if not chain and first and lines and first[0] == 0 and 1 <= first[2] <= lines:   # "2 שירותים, צוות"
            return {first[2]: text[first[1]:].strip(' ,;\n')}
        if len(chain) == 1 and lines and chain[0][0] == 0 and chain[0][2] <= lines:
            return {chain[0][2]: text[chain[0][1]:].strip(' ,;\n')}
        return {}
    out = {}
    for i, (start, end, n) in enumerate(chain):
        stop = chain[i + 1][0] if i + 1 < len(chain) else len(text)
        out[n] = text[end:stop].strip(' ,;\n')
    return out


def read_answers(questions, text: str, lines: int | None = None) -> dict[str, str]:
    """{question id: value} for the questions this message answers, read in the customer's own words.

    * numbered ("1 ... 2 ..."): the n-th part answers the n-th question (a text question takes its words as they are);
    * not numbered: each choice question is read against the whole message, and a bare "כן"/"לא" belongs to the FIRST
      question only (it cannot answer two);
    * words left over after a numbered part ("..., אין לוגו") are read against the questions still open.
    A question whose answer the words do not name stays open: nothing is guessed."""
    questions = list(questions or ())
    out: dict[str, str] = {}
    if len(questions) == 1 and getattr(questions[0], 'options', None):
        n = re.fullmatch(r'\s*\(?([1-9])\)?\s*[.):]?\s*', text or '')      # "2": the option the question itself numbered
        if n and int(n.group(1)) <= len(questions[0].options):
            return {questions[0].id: questions[0].options[int(n.group(1)) - 1].value}
    segs = numbered_segments(text, len(questions)) if len(questions) >= 2 else {}
    for i, q in enumerate(questions, 1):
        seg = segs.get(i)
        if seg:
            v = typed_choice(q, seg)
            if v is None and getattr(q, 'kind', 'choice') == 'text':
                # its own words, minus a clause that answers ANOTHER question of the list ("..., אין לוגו")
                others = [o for o in questions if o is not q and getattr(o, 'kind', 'choice') == 'choice']
                clauses = [c for c in re.split(r'\s*[,;]\s*', seg) if c.strip()]
                v = ', '.join(c for c in clauses if not any(typed_choice(o, c, bare=False) for o in others))[:300] or None
            if v is not None:
                out[q.id] = v
    # With two or more open lines a generic "כן", "לא, תודה", "בטח", "ודאי" names none of them: only numbering or words that
    # name an option of a line answer it (review of #615: guessing a sensitive line is worse than asking again). A lone
    # question takes the generic yes or no.
    for i, q in enumerate(questions, 1):
        if q.id in out or getattr(q, 'kind', 'choice') != 'choice':
            continue
        if segs and (segs.get(i) or q.id in VOLUNTEERED):
            continue                    # its own numbered part was read and named nothing: the rest of the message is other lines' words
        v = typed_choice(q, text, bare=(max(lines or 0, len(questions)) == 1))
        if v is not None:
            out[q.id] = v
    return out


# The customer's own habit, in the owner's conversation: "גישה: ..." and "פרטים אישיים: כן" -- the topic, a colon, the answer.
# It answers that question whether or not it was the one asked last (an answer the customer volunteers is an answer).
LABELS = {'access_scope': 'גישה', 'personal_data': 'פרטים אישיים', 'login': 'התחברות', 'audience': 'קהל',
          'content_only': 'אתר תוכן'}
_LABEL_RX = '|'.join(f'(?:{v})' for v in LABELS.values())


def labelled_answers(text: str) -> dict[str, str]:
    """{question id: value} for each "<topic>: <answer>" in the message whose answer names one option of that question."""
    from .. import discovery as d
    out: dict[str, str] = {}
    text = text or ''
    for qid, label in LABELS.items():
        m = re.search(r'(?:^|[.\n]\s*)' + label + r'\s*:\s*(.+?)(?=(?:[.\n]\s*(?:' + _LABEL_RX + r')\s*:)|$)', text, re.S)
        if m and qid in d.BY_ID:
            v = typed_choice(d.BY_ID[qid], m.group(1))
            if v is not None:
                out[qid] = v
    return out


# An answer to one question that already says the answer to another: the sentence "רק אני רואה אותן" that answers who sees
# the details is not also a statement that the audience is internal.
ANSWER_COVERS = {'access_scope': ('audience',)}


LIST_LINES = {   # the question in a list: short, plain, and with its own reason in the same line
    'access_scope': (
        'מי יכול לראות את הפרטים שאנשים משאירים באתר: רק אתם, אתם עם סיסמה והמבקרים רק ממלאים טופס, או שלא נשמור פרטים בכלל? '
        '(בלי סיסמה, כל מי שיש לו את הקישור יכול לראות אותם)',
        'Who can see the details people leave on the site: only you, you with a password while visitors only fill a form, '
        'or should we not keep details at all? (without a password anyone with the link can see them)'),
}

# Arabic (warehouse 146, owner 2026-12-06). Every confirmation states the fact POSITIVELY (no negator in the statement), like the
# Hebrew and English ones above: "نعم" means the stated fact.
LIST_LINES['access_scope'] += ('من يستطيع رؤية البيانات التي يتركها الناس في الموقع: أنتم فقط، أم أنتم بكلمة مرور بينما يملأ الزوار نموذجًا فقط، '
                               'أم ألّا نحفظ بيانات أصلًا؟ (بدون كلمة مرور يستطيع كل من لديه الرابط رؤيتها)',)
_ANON_AR = 'فقط للتأكد: الموقع مجهول تمامًا. الزوار يستخدمونه، وكل بيان لهم (الاسم والهاتف والبريد) يبقى معهم. صحيح؟ (نعم / لا)'
CONFIRM_AR = {
    'access_scope': {
        'add_login': 'فقط للتأكد: الموقع مفتوح للجميع للاطلاع، وطلبات النموذج تُحفظ، وأنتم وحدكم ترونها بعد الدخول بكلمة مرور. صحيح؟ (نعم / لا)',
        'internal_link': 'فقط للتأكد: هذه أداة داخلية، والرابط يبقى عندكم وأنتم وحدكم تستخدمونها. تُحفظ فيها بيانات أشخاص. صحيح؟ (نعم / لا)',
        'no_personal': _ANON_AR},
    'personal_data': {
        'yes': 'فقط للتأكد: سيحفظ الموقع بيانات أشخاص (الاسم والهاتف والبريد). صحيح؟ (نعم / لا)',
        'no': _ANON_AR},
    'content_only': {
        'yes': 'فقط للتأكد: هذا موقع محتوى: يعرض معلومات وأسعارًا وروابط، والزوار يقرؤونه فقط، وكل ما يفعلونه فيه يبقى عندهم. صحيح؟ (نعم / لا)',
        'no': 'فقط للتأكد: الموقع يحفظ معلومات: فيه نموذج أو طلبات أو قائمة تتغير. صحيح؟ (نعم / لا)'},
    'login': {
        'none': 'فقط للتأكد: يفتح أي شخص الموقع ويستخدمه مباشرة؛ الدخول مفتوح للجميع. صحيح؟ (نعم / لا)',
        'simple': 'فقط للتأكد: تسجيل دخول بسيط بكلمة مرور، والصلاحيات نفسها للجميع. صحيح؟ (نعم / لا)',
        'roles': 'فقط للتأكد: تسجيل دخول بصلاحيات مختلفة، مثل مدير وموظف. صحيح؟ (نعم / لا)'},
}


def list_line(question, lang: str) -> str:
    """One question as one line of the numbered list: its own words, then why it matters."""
    if question.id in LIST_LINES:
        return LIST_LINES[question.id][{'he': 0, 'en': 1}[lang] if lang in ('he', 'en') else 2]
    text = question.text(lang).strip()
    why = (question.why(lang) or '').strip().rstrip('.')
    return f'{text} ({why})' if why and why not in text else text


def numbered_list(questions, lang: str, intro: str, help_: str = '') -> str:
    """The one message that asks everything missing: "I only need a few things from you: 1... 2... 3...". """
    lines = [f'{n}. {list_line(q, lang)}' for n, q in enumerate(questions, 1)]
    return '\n'.join([intro, *lines] + ([help_] if help_ else []))


def model_choice(question, interp, message: str | None = None) -> str | None:
    """The model's high-confidence proposal for this question's field, with an evidence quote from this message. With
    `message` the quote must really stand in it (fourth review of #615: a made-up quote is no evidence)."""
    allowed = {o.value for o in getattr(question, 'options', ()) or ()}
    for p in getattr(interp, 'proposals', ()) or ():
        if p.field == question.field and p.confidence == 'high' and (p.evidence or '').strip() and p.value in allowed:
            if message is not None and ' '.join(p.evidence.split()).lower() not in ' '.join(message.split()).lower():
                continue
            return p.value
    return None


def asked_in_words(question, lang: str) -> str:
    """The question as one sentence of the reply."""
    text = question.text(lang).strip()
    return text[:MAX_QUESTION_CHARS]


def has_question(reply: str) -> bool:
    return '?' in (reply or '') or '؟' in (reply or '')      # the Arabic question mark too (an Arabic question was asked twice)


# Warehouse 122 (rule 2: a required field is asked at most once). The model's reply may ask something else (the business
# name, a colour); only a question that is ABOUT the field counts as having asked it. The stems are the words a question
# about each field uses, in the three languages; a field with no entry here is never marked from a model's reply.
ASKS_ABOUT = {
    'phone': r'טלפון|התקשר|נייד|וואטסאפ|phone|call|number|whatsapp|هاتف|اتصال|رقم|واتساب',
    'hours': r'שעות|פתוח|פתיחה|סגור|ימים|hours|open|closed|days|ساعات|مفتوح|دوام|أيام',
    'address': r'כתובת|רחוב|ממוקם|address|street|located|location|where|عنوان|العنوان|شارع|أين',
    'kashrut': r'כשר|השגחה|חלאל|kosher|halal|supervis|كوشر|حلال|إشراف',
    'delivery': r'משלוח|שליח|הובל|deliver|shipping|توصيل|شحن',
    'projects': r'פרויקט|עבודות|portfolio|project|مشروع|مشاريع|أعمال',
    'date': r'תאריך|מתי|date|when|تاريخ|متى|موعد',
    'venue': r'מקום|אולם|היכן|איפה|venue|where|location|مكان|أين|قاعة',
    'registration': r'הרשמ|נרשמ|רישום|כרטיס|register|registration|sign-?up|ticket|تسجيل|التسجيل|يسجّل|يسجل|تذكرة',
    'channels': r'ערוצ|רשתות|אינסטגרם|פייסבוק|instagram|facebook|social|channel|قنوات|إنستغرام|فيسبوك',
    'page_type': r'סוג|עמוד|דף|type|kind|page|نوع|صفحة',
    # a decision, not a page field (2026-12-12, production row 3124): who may see the details the site keeps is asked
    # around the password, in the catalogue question and in the model's own words alike
    'access_scope': r'סיסמ|(?<![א-ת])ה?גישה ל(?:פרטים|מידע|נתונים|רשימה)|רשאי(?:ם|ת)? (?:לראות|לצפות)|לראות אות[םן]|password|'
                    r'access to (?:\w+ )?(?:details|data|information|list)|who (?:can|may|should|will) (?:see|view)|'
                    r'كلمة (?:ال)?مرور|الوصول إلى (?:ال)?(?:بيانات|تفاصيل|معلومات)|من يرى|يمكنه رؤيتها|парол|'
                    r'доступ к (?:\w+ )?(?:данн|сведен|информац)|кто (?:может|будет) (?:видеть|просматривать)',
    # the other decisions the "one question / one decision" label can announce (2026-12-12, review of #724: a decision
    # asked in the model's own words was asked a second time under the label). Whole phrases, never a loose part of a word:
    # "wheelchair access", "נגישה", "What is your store name?", "a blog in the site" and "designing" are not decisions, and a
    # stem that takes them for one drops a question the customer never saw (review of ef83959a, 2026-12-25)
    'personal_data': r'פרטים אישיים|פרטים של (?:אנשים|לקוחות|מבקרים)|(?:ישמור|יישמרו|שומר|לשמור)[^.?]*(?:שמות|טלפונ|מייל)|personal (?:details|data|information)|'
                     r'\b(?:stor(?:e|es|ing)|sav(?:e|es|ing)|keep(?:s|ing)?)\b[^.?]*\b(?:names|phones|phone numbers|e-?mails)\b|بيانات شخصية|معلومات شخصية|'
                     r'تفاصيل شخصية|личн\w+ (?:данн|информац)|персональн',
    'login': r'התחברות|להתחבר|סיסמ|\bsign[- ]?in\b|\blog[- ]?in\b|password|تسجيل الدخول|كلمة (?:ال)?مرور|вход (?:по|на сайт|в (?:систему|аккаунт))|логин|парол|авторизац',
    'content_only': r'אתר תוכן|תוכן בלבד|שומר כלום|content[- ]only|stores? nothing|محتوى فقط|لا يحفظ|'
                    r'только контент|ничего не сохран',
    'storage_intent': r'שומר כלום|stores? nothing|nothing from visitors|لا يحفظ|ничего не сохран',
}
# the facts a customer states anywhere in a message (a reader finds them in any text): when two or more are missing they are
# asked in ONE numbered message (the owner, 2026-11-30: never one question per turn); a field whose answer is the customer's reply
# to ITS OWN question (kashrut, delivery) is asked alone, since a numbered reply could not be mapped to it.
LISTED_FACTS = ('phone', 'hours', 'address')
_FACTS_INTRO = {'he': 'כדי שהעמוד לא יהיה כללי, חסרים לי כמה פרטים:',
                'ar': 'حتى لا تكون الصفحة عامة، أحتاج إلى بعض التفاصيل:',
                'en': 'So the page is not generic, I still need a few details:'}


def numbered_facts(keys, lang: str) -> str:
    """The missing required facts as one numbered message, in the customer's language (page_requirements.TEXT)."""
    from .. import page_requirements as PR
    key = lang if lang in _FACTS_INTRO else 'en'
    lines = []
    for i, k in enumerate(keys, 1):
        _label, question, why = PR.TEXT[k][key]
        lines.append(f'{i}. {question} ({why})')
    return '\n'.join([_FACTS_INTRO[key]] + lines + [PR.SKIP[key]])


_QUESTION_SENTENCE = re.compile(r'[^.!?\u061f\n]*[?\u061f]')


_QUESTION_PASSAGE = re.compile(r'[^?\u061f\n]*[?\u061f]')      # one paragraph's text up to a question mark, never across paragraphs
_LAST_SENTENCE = re.compile(r'[^.!\n]*$')
# a question that points back at what was just said ("what suits you?") rather than naming a new subject
_VAGUE_QUESTION = re.compile(r'מתאים|מעדיפ|תעדיפו|נכון|החלטה|suits?|prefer|fits?|right for you|which (?:one|is)|'
                             r'ناسب|تفضل|подходит|предпочит|верно|правильно', re.I)


# ... unless it names a subject of its own ("which colour do you prefer?" after a sentence about a password)
_OWN_SUBJECT = re.compile(r'איז(?:ה|ו) (?!אפשרות|מהן|מהם|מביניהן)[א-ת]|אילו |\b(?:which|what) (?!one|option|is|are|suits?|fits?|works|do|does|would|of)[a-z]|'
                          r'أيّ? (?!خيار)|как(?:ой|ая|ое|ие) (?!вариант)', re.I)


def reply_raises(field_: str, reply: str) -> bool:
    """Does a question of the reply raise this field? The question sentence names it, or (2026-12-12, production row
    3124: the model said why the details need a password in one sentence and asked "מה מתאים לכם?" in the next) the
    sentences before it in the same paragraph do, but only when the question itself points back ("what suits you?"):
    a statement about a password followed by an unrelated question ("what is the phone number?") raises nothing
    (review of #724, F2). A field with no stems is never raised."""
    rx = ASKS_ABOUT.get(field_)
    if not rx:
        return False
    for passage in _QUESTION_PASSAGE.findall(reply or ''):
        sentence = _LAST_SENTENCE.search(passage[:-1]).group(0) + passage[-1]
        if re.search(rx, sentence, re.I):
            return True
        if _VAGUE_QUESTION.search(sentence) and not _OWN_SUBJECT.search(sentence) and re.search(rx, passage, re.I):
            return True
    return False


def reply_asks(field_: str, reply: str) -> bool:
    """Does one of the reply's QUESTIONS ask about this required page field?"""
    rx = ASKS_ABOUT.get(field_)
    return bool(rx) and any(re.search(rx, q, re.I) for q in _QUESTION_SENTENCE.findall(reply or ''))


# Rehearsal 44126201300 (2026-11-17, the live model): a customer who wrote only "אתר" reached the approval in three
# turns -- nobody asked what the site is about, and the build would start from one word. A request names its subject
# when it says what the business or topic is: a quoted name, a catalogue category, or at least two words beyond the
# product word and filler (a phone or a street alone says where, not what).
SUBJECT_ID = 'subject'
_FILLER = frozenset('''
אתר אתרים דף דפים נחיתה אפליקציה אפליקציית מערכת תוכנה אפ app site website page landing
לי לנו את של עם בלי ללא כן לא רק גם זה זאת זו אני אנחנו אתם שלי שלנו שלך רוצה רוצים צריך צריכה צריכים
תבנה תבנו בנה לבנות תעשה תעשו לעשות תכין תכינו חדש חדשה פשוט פשוטה יפה יפים טוב טובה מהר בבקשה היי שלום
אפשר יש בשביל עבור כמו תדמית תדמיתי עסק לעסק העסק עסקי טלפון משהו קצת מאוד ממש איזה בסיסי בסיסית מקצועי מקצועית a an the for my me i we need want build make please
'''.split())
_WORDS = re.compile(r'[א-תA-Za-z]{2,}')
_QUOTED_NAME = re.compile(r'["״“”][^"״“”]{2,40}["״“”]')


def _content_words(text: str) -> list[str]:
    out = []
    for w in _WORDS.findall((text or '').lower()):
        bare = w[1:] if w[0] in 'הובשלמכ' and len(w) > 3 and w[1:] in _FILLER else w
        if w not in _FILLER and bare not in _FILLER:
            out.append(w)
    return out


def names_a_subject(text: str) -> bool:
    """Does the request say what the site or app is about?"""
    text = text or ''
    if _QUOTED_NAME.search(text):
        return True
    from ..vertical_palettes import category_of
    if category_of(text):
        return True
    return len(_content_words(text)) >= 2


# ---- the business name (2026-11-22). The content route builds a site only under a name the CUSTOMER declared -- a
# "שם העסק:" line or a span they quoted (site_content.facts; "the model never chooses the business name"). In 30 days of
# production (292 briefs) the conversation never asked for it, so a name written without quotes ("למורה ... נועה ברק")
# sent the build to the old path as name_not_declared. The agent now asks once, and the answer -- the customer's own
# words, never the model's -- joins the request as a "שם העסק:" line.
NAME_ID = 'business_name'
NAME_QUESTION = {'he': 'איך קוראים לעסק? כתבו את השם בדיוק כמו שהוא צריך להופיע באתר.',
                 'ar': 'ما اسم المصلحة؟ اكتبوا الاسم تمامًا كما يجب أن يظهر في الموقع.',
                 'en': 'What is the business called? Write the name exactly as it should appear on the site.'}
_NAME_LEAD = re.compile(r'^\s*(?:(?:קוראים|קוראות)\s+(?:לו|לה|לנו|לי|לעסק)|השם(?:\s+(?:הוא|שלנו|שלי|של\s+העסק))?|שם\s+העסק(?:\s+הוא)?|'
                        r"(?:it'?s\s+)?called|the\s+name\s+is|name)\s*[:\-–]?\s*", re.I)
_NAME_REFUSED = re.compile(r'[0-9@/\\<>{}\[\]|:]|https?:|www\.')    # ':' -- a label separator, never in a name
# an answer that hands the choice back, or says yes/no, is not a name (found by the conversation test: "תחליטו אתם על
# השאר" became "שם העסק: תחליטו אתם על השאר")
_NOT_A_NAME = re.compile(r'תחליט|תבחר|החליט|בחרו|לא\s+יודע|לא\s+משנה|מה\s+ש(?:בא|תרצו|מתאים)|על\s+השאר|בלי\s+שם|אין\s+(?:לי\s+|לנו\s+)?שם|'
                         r'דלג|^\s*(?:כן|לא|אין|אוקיי?|בסדר|סבבה|נכון|יאללה)\s*[.!]?\s*$|you\s+decide|whatever|'
                         r"^\s*(?:yes|no|none|ok|skip|idk)\s*[.!]?\s*$", re.I)
ASK_NAME_AT_MOST = 2       # then the approval opens without it, and the route says name_not_declared -- never a guess


def declares_a_name(customer_text: str) -> bool:
    """Does the customer's own text state exactly one business name (stated_names)? Two different names are not a
    declaration: the agent asks which one (name_question)."""
    return len(stated_names(customer_text)) == 1


def name_line(answer: str) -> str | None:
    """The "שם העסק:" line for a customer's answer to NAME_QUESTION, or None when the answer is not a name (a long
    sentence, digits, a link, a line break): the agent then asks again in the next turn, never guesses."""
    text = ' '.join((answer or '').split())
    if _NOT_A_NAME.search(text):
        return None
    text = _NAME_LEAD.sub('', text).strip().strip('"״“”\'').rstrip('.!').strip()
    if not 2 <= len(text) <= 40 or len(text.split()) > 6 or _NAME_REFUSED.search(text) or '\n' in (answer or '').strip():
        return None
    return f'שם העסק: {text}.'


# ---- the name the customer stated (rehearsals 45702506669 / 45702519795, 2026-11-25: with the name in the first
# message, the agent asked for it -- twice in one conversation, with Haiku and with Flash-Lite -- and the summary had no
# name). One reading for the whole conversation: the agent's question, the model's context and the summary read the
# same names. A name is stated when it is
#   1. a "שם העסק:" label (fact_canon._NAME, the canon's own reading),
#   2. a quoted span right after the kind of business: 'לאטליז "בשר השכונה"', 'למספרה שלי, "תספורת טובה"',
#      'אתר תדמית למורה פרטית "נועה ברק"' (a catalogue word, or "ל..." after the product word), or
#   3. a quoted span in a naming phrase: 'קוראים לנו "זית ולימון"', 'בשם "X"'.
# A label is the customer's declaration and is what the canon and the content route take, so when there is one a quoted
# span does not compete with it. Any other quoted span -- a hero title, a button -- is not a name.
_QUOTE = r'["״“„]([^"״“”„\n]{2,40}?)["״”]'
_PRODUCT_FOR = (r'(?:אתר|דף|אפליקציה|אפליקציית)(?:\s+(?:תדמית|נחיתה|חדש|קטן|פשוט|אינטרנט))?'
                r'\s+(?:עבור\s+|בשביל\s+|ל|של\s+)[א-ת]{2,}')
_AFTER = r'(?:\s+[^\s"״“„,.;:!?]{2,15}){0,2}\s*[,:\-–]?\s*'
_NAMING = re.compile(r'(?:(?:קוראים|קוראות)\s+(?:לו|לה|לנו|לי|לעסק|למקום)|נקרא(?:ת|ים)?|בשם|שמו|שמה|שמנו|'
                     r'השם\s+(?:שלנו|שלי|שלו|שלה|של\s+העסק|של\s+המקום)(?:\s+(?:הוא|היא))?|השם\s+(?:הוא|היא)|'
                     r'called|named|name\s+is)\s*[:\-–]?\s*' + _QUOTE, re.I)
# S4 (release review of 550320c): 'דף נחיתה למסעדה עם כפתור "הזמינו עכשיו"' gave "שם העסק: הזמינו עכשיו" -- a quote
# right after a word of the page (a button, a slogan, a headline, a gallery) is that part's text, never the name.
_PAGE_PART = re.compile(r'(?<![\w֐-׿])[ובהלשכמ]{0,2}(?:כפתור|כפתורים|לחצן|לחצנים|סלוגן|מוטו|כותרת|כותרות|כותרת\s+משנה|'
                        r'גלריה|גלריית|באנר|הירו|טקסט|משפט|ציטוט|קישור|לינק|תפריט|לשונית|פסקה|מבצע|הודעה|שורה|תגית|'
                        r'קריאה\s+לפעולה)(?![\w֐-׿])|\b(?:buttons?|slogan|motto|headlines?|heading|title|subtitle|'
                        r'tagline|banner|gallery|hero|text|caption|link|menu|cta|label|tab|quote|section|offer|line)\b',
                        re.I)
# S4: a statement of the name ('השם שלנו הוא', 'קוראים לעסק', 'the name is') overrides a name read earlier and replaces
# its "שם העסק:" line (with_name_line); a quoted name after it, else the rest of its sentence when that is a name.
_EXPLICIT = re.compile(r'(?:השם\s+(?:שלנו|שלי|של\s+העסק|של\s+המקום)(?:\s+(?:הוא|היא))?|השם\s+(?:הוא|היא)|'
                       r'(?:קוראים|קוראות)\s+(?:לעסק|לנו|לי|לו|לה|למקום)|שם\s+העסק(?:\s+(?:הוא|היא))?|'
                       r'העסק\s+(?:שלי|שלנו)\s+נקרא(?:ת)?|'
                       r"the\s+name\s+is|(?:our|my|the)\s+(?:business\s+)?name\s+is|we\s+are\s+called|"
                       r"(?:my|our)\s+(?:business|company|shop|store|studio)\s+(?:is\s+called|is\s+named|called|named)|"
                       r"it\s+is\s+called|it'?s\s+called|"
                       r'اسم\s+(?:المصلحة|العمل|المحل|المكان|المتجر|الشركة|المشروع)(?:\s+هو)?|اسمنا(?:\s+هو)?|نحن\s+(?:نسمى|نُسمّى)|'
                       r'(?P<weak>העסק\s+(?:שלי|שלנו)|(?:my|our)\s+(?:business|company|shop|store|studio)\s+is|'
                       r'مصلحتنا|عملنا))\s*[:\-–]?\s*', re.I)
_RECORDED_LINE = re.compile(r'(?m)^שם העסק: [^\n:]*\.[ \t]*\n?')


# Review SF2/SF3 (49d61d3): 'השם שלנו הוא שם דבר בעיר, כולם מכירים אותנו' replaced "השף הקטן" with "שם דבר בעיר"; 'the
# name is not important' gave "not important"; 'השם שלנו הוא "אב" אבל באתר תכתבו "גד"' recorded "אב"; a one-letter quote
# came out as 'א" אבל באתר תכתבו "ב'. A statement now gives a name only when it reads as one (name_statement).
_ANY_QUOTE = re.compile(r'["״“„]([^"״“”„\n]{1,40}?)["״”]')
_NOT_A_NAME_START = re.compile(r'^(?:הוא|היא|is|هو|هي|הכי|מה|כמו|יותר|פחות|ממש|לא|אין|בלי|כל|כולם|סתם|שם\s+דבר|a|an|not|no|very|just|'
                               r'like|what|something|nothing|whatever|لا|ليس)(?:\s|$)', re.I)
_NOT_A_NAME_WORD = re.compile(r'(?<![\wא-ת])(?:אותנו|אותי|כולם|מכירים|חשוב|important|matter|unknown|everyone)'
                              r'(?![\wא-ת])', re.I)
_NEGATION_WORD = re.compile(r'(?<![\wא-ת])(?:לא|אין|בלי)(?![\wא-ת])|\b(?:not|no|none|never)\b|(?<![\wء-ي])لا(?![\wء-ي])',
                            re.I)


def name_statement(message: str) -> tuple[str, object] | None:
    """What a statement of the name in this message ('השם שלנו הוא', 'קוראים לעסק', 'the name is') says, or None when the
    message makes no such statement:
      ('name', X)       -- X reads as a name: the one quoted span after the statement (a quote after a page word --
                           'והסלוגן "טעים"' -- is that part's text), or, unquoted, the rest of the message when it is a
                           short name (name_line's rules, no ':', at most four words, not a negation, not a sentence
                           that goes on, not "הכי ..."/"מה ש..."/"a ...");
      ('choice', [A, B]) -- two different quoted names: asked which one, never guessed;
      ('unclear', None)  -- a statement whose words are not a name (a one-letter quote, a sentence): nothing is
                           recorded; the name the conversation has is kept and said."""
    text = ' '.join((message or '').split())
    m = _EXPLICIT.search(text)
    if not m:
        return None
    weak = bool(m.group('weak'))      # "העסק שלי X": X is often the KIND of business ("מאפייה בתל אביב"), so it must not be one
    spans = []
    for q in _ANY_QUOTE.finditer(text):
        if not _PAGE_PART.search(' '.join(text[:q.start()].split()[-2:])):
            span = ' '.join(q.group(1).split())
            if span not in spans:
                spans.append(span)
    if len(spans) >= 2:
        return 'choice', spans[:2]
    rest = text[m.end():]
    if rest[:1] in '"״“„':
        quoted = _ANY_QUOTE.match(rest)
        if not quoted or len(quoted.group(1).strip()) < 2 or _NAME_REFUSED.search(quoted.group(1)):
            return 'unclear', None
        return 'name', ' '.join(quoted.group(1).split())
    if spans:
        return ('name', spans[0]) if len(spans[0]) >= 2 and not _NAME_REFUSED.search(spans[0]) else ('unclear', None)
    parts = re.split(r'[.!?,;\n]', rest, maxsplit=1)
    candidate, after = parts[0].strip(), (parts[1] if len(parts) > 1 else '')
    line = name_line(candidate)
    if not line or not _plausible_name(candidate, after):
        return 'unclear', None
    if weak:
        return 'unclear', None                # "העסק שלי X" unquoted: X is a kind of business as often as a name (review I2): asked, never guessed
    return 'name', line[len('שם העסק: '):-1]


def _plausible_name(candidate: str, after: str) -> bool:
    """An unquoted name after a statement: at most four words, the message ends with it (no sentence goes on after a
    comma), and it does not start like a phrase ("הכי", "מה ש", "a ..."), hold a word of one, or a negation."""
    return not (re.search(r'[^\W\d_]', after or '') or len(candidate.split()) > 4
                or _NOT_A_NAME_START.search(candidate) or _NOT_A_NAME_WORD.search(candidate)
                or _NEGATION_WORD.search(candidate))


# "X – מאפייה בתל אביב": a message that BEGINS with a short name, a dash and the kind of business says the name by its
# shape. It names only when the first part is no product word / request and the second names a catalogue category, and it
# never replaces a name the customer already gave (name_to_record).
_LEAD_NAME = re.compile(r'^\s*([^\s–—|\-"״“„:,.;!?][^–—|\n:,.;!?"״“„]{1,38}?)\s+[–—|-]\s+([^\n]{3,80})$')
_PRODUCT_WORD = re.compile(r'^(?:אתר|דף|אפליקציה|אפליקציית|מערכת|משחק|פרויקט|site|website|app|page|landing|game)(?:\s|$)|'
                           r'רוצה|צריך|צריכה|בונה|לבנות|תבנה|בנו|want|need|build|make|موقع|تطبيق|أريد|'
                           r'^(?:מחירים|שעות|תפריט|אודות|צור\s+קשר|גלריה|שירותים|prices|hours|menu|about|contact|gallery)(?:\s|$)', re.I)


# Words of a REQUEST or of a product, in any inflection ("בניית", "לבנות", "רוצים", "הזמנת", "עיצוב", "אשמח", "דרוש"): a
# lead part holding one is a sentence start, never a name (review B1: "בניית אתר – מסעדה" named the business "בניית אתר").
_REQUEST_STEMS = ('אתר', 'אפליק', 'מערכת', 'משחק', 'פרויקט', 'דף', 'נחיתה', 'תדמית', 'לוגו', 'חנות', 'קטלוג', 'בני', 'פיתוח', 'עיצוב',
                  'הזמנ', 'רוצ', 'צריכ', 'צריך', 'אשמח', 'דרוש', 'מחפש', 'מעוניינ', 'מבקש', 'בקש', 'עזר', 'שרת', 'ייעוץ', 'תכנו', 'שדרוג',
                  'שיפוץ', 'קידום', 'שיווק', 'להקים', 'הקמ', 'לבנות', 'ליצור', 'יצירת', 'עריכ', 'צילו', 'שולחן',
                  'site', 'website', 'web', 'app', 'page', 'landing', 'build', 'make', 'want', 'need', 'looking', 'order', 'book',
                  'design', 'develop', 'create', 'logo', 'shop', 'store', 'please')
_PREFIX_LETTERS = 'והלבכמש'


def _is_request_word(word: str) -> bool:
    w = re.sub(r'[^\w]', '', word.lower())
    forms = {w} | {w[i:] for i in range(1, min(3, len(w) - 1) + 1) if all(c in _PREFIX_LETTERS for c in w[:i])}
    return any(f.startswith(st) if len(st) > 2 else f == st for f in forms for st in _REQUEST_STEMS)


def lead_name(message: str) -> str | None:
    text = ' '.join((message or '').split())
    m = _LEAD_NAME.match(text) if '\n' not in (message or '').strip() else None
    if not m:
        return None
    name, kind = m.group(1).strip(), m.group(2).strip()
    from ..vertical_palettes import category_of
    if (any(_is_request_word(w) for w in name.split()) or len(name.split()) > 4 or _PRODUCT_WORD.search(name) or _NOT_A_NAME_START.search(name)
            or _NAME_REFUSED.search(name) or _NOT_A_NAME.search(name) or not category_of(kind)):
        return None
    return name


def explicit_name(message: str) -> str | None:
    """The name a statement in this message gives, when it reads as one (name_statement), else None."""
    said = name_statement(message)
    return said[1] if said and said[0] == 'name' else None


def with_name_line(prompt: str, line: str) -> str:
    """The request with `line` as its one "שם העסק:" line: an earlier recorded line (a whole line in that form) is
    replaced, never kept beside it -- two labels would ask "which one?" again (S4). A recorded name never holds ':'
    (name_line refuses it), so the form is exact; a line in any other form raises."""
    if not re.fullmatch(r'שם העסק: [^\n:]+\.', line or ''):
        raise ValueError(f'not a recorded name line: {line!r}')
    return (_RECORDED_LINE.sub('', prompt or '').rstrip() + '\n' + line).strip()


_POINTER = re.compile(r'^\s*(?:ה)?(?:ראשון|ראשונה|שני|שנייה|שניה|אחרון|אחרונה)\b|שניהם|first|second|both|either', re.I)


def _after_the_kind() -> re.Pattern:
    """A quoted span within two words after the kind of business: a catalogue category word (vertical_palettes, with
    its Hebrew prefixes) or "ל..." right after the product word."""
    global _AFTER_KIND
    if _AFTER_KIND is None:
        from ..vertical_palettes import _END, _PRE, load
        words = sorted({w.lower() for e in load()['categories'].values() for w in e['words']}, key=len, reverse=True)
        kind = _PRE + '(?:' + '|'.join(re.escape(w) for w in words) + ')' + _END
        _AFTER_KIND = re.compile('(?:' + kind + '|' + _PRODUCT_FOR + ')' + _AFTER + _QUOTE, re.I)
    return _AFTER_KIND


_AFTER_KIND: re.Pattern | None = None


def stated_names(customer_text: str) -> list[str]:
    """The business names the customer's own text states, each once, in the order written: the "שם העסק:" labels when
    there is one, else the quoted names (after the kind of business, or in a naming phrase)."""
    from ..fact_canon import _NAME
    text = customer_text or ''
    labels = list(dict.fromkeys(' '.join(m.group(1).split()) for m in _NAME.finditer(text)))
    if labels:
        return labels
    from . import lead
    if lead.scoped():                       # V2 WIP-5: the plain label of a brief's first section ("שם: אופק — סטודיו ...")
        plain = lead.plain_name(text)
        if plain:
            return [plain]
    found = sorted((m.start(1), ' '.join(m.group(1).split())) for rx in (_after_the_kind(), _NAMING)
                   for m in rx.finditer(text)
                   if rx is _NAMING or not _PAGE_PART.search(text[m.start():m.start(1)]))   # S4: a page part's text
    return list(dict.fromkeys(name for _, name in found if len(name) >= 2))


def stated_name(customer_text: str) -> str | None:
    """The one business name the customer stated, or None (none, or two different ones)."""
    names = stated_names(customer_text)
    return names[0] if len(names) == 1 else None


NAME_WHICH_QUESTION = {'he': 'כתבתם שני שמות: "{a}" ו"{b}". איזה מהם יופיע באתר? כתבו אותו בדיוק כמו שהוא צריך להופיע.',
                       'ar': 'كتبتم اسمين: "{a}" و"{b}". أيهما سيظهر في الموقع؟ اكتبوه تمامًا كما يجب أن يظهر.',
                       'en': 'You wrote two names, "{a}" and "{b}". Which one should appear on the site? Write it exactly '
                             'as it should appear.'}


def name_question(customer_text: str, lang: str) -> str:
    """The name question: which of the two names the customer wrote, quoting both; else what the business is called."""
    names = stated_names(customer_text)
    key = lang if lang in NAME_QUESTION else 'en'          # F3: he, ar, en
    if len(names) >= 2:
        return NAME_WHICH_QUESTION[key].format(a=names[0], b=names[1])
    return NAME_QUESTION[key]


def name_to_record(known: str, message: str, *, answering: bool) -> str | None:
    """The "שם העסק:" line this turn adds to the request, or None. `known` is the customer's text so far (the request,
    discovery.customer_text), `message` this turn's message, `answering` whether the last turn asked the name.
      * an answer to the name question: the one stated name the answer names (two names: the customer chose), else the
        answer itself when it is a name (name_line) -- never a pointer ("הראשון") or a handed-back answer;
      * otherwise, the one name the customer quoted, written once as their declared name: from then on the canon, the
        content route and the summary read it, and nothing asks it again."""
    from ..fact_canon import _NAME
    said = name_statement(message)
    if said is not None and said[0] == 'name' and all(n == said[1] for n in stated_names(message)):
        # S4: said outright, and the only name of this message: it replaces a name read earlier (with_name_line)
        return None if stated_names(known) == [said[1]] else f'שם העסק: {said[1]}.'
    if said is not None and not answering:
        return None          # review SF2/SF3: two names are asked which one, words that are not a name record nothing
    whole = (known or '') + '\n' + (message or '')
    names = stated_names(whole)
    lead = None if answering or names or said is not None else lead_name(message)
    if lead:
        return f'שם העסק: {lead}.'
    if answering:
        chosen = [n for n in names if n in (message or '')]
        if len(names) >= 2 and len(chosen) == 1:
            return f'שם העסק: {chosen[0]}.'
        if len(names) >= 2 and _POINTER.search(message or ''):
            return None
        return name_line(message)
    if len(names) == 1 and not _NAME.search(whole):
        return f'שם העסק: {names[0]}.'
    return None


# The model asks a name the customer already gave in its own words ("מה שם האטליז כפי שתרצו שיופיע באתר?"). A sentence
# asks for the business name when it asks (a question mark, a question word, "write / tell me") about a name word and
# the business (a business word, a catalogue category, or "as it should appear on the site").
_ASKS = re.compile(r'[?؟]|(?:^|[\s,:;(])(?:האם|ספרו|כתבו|תכתבו|תגידו|שתפו|נשאר\s+רק\s+לדעת|tell\s+me|write)(?=[\s,:]|$)|'
                   r'(?:^|[,:;(—–-]\s*)(?:מה|מהו|מהי|איך|איזה|אילו|what|how|which)(?=[\s,:]|$)', re.I)
# a request for the name ("מה שם", "איך קוראים", "לקרוא ל"), not any mention of it: "האם להציג את שם העסק בגדול?"
# asks about the page and is kept
_NAME_WORD = re.compile(r'(?:מה|מהו)\s+(?:ה)?שם|(?:מה|מהו)\s+שמ(?:ו|ה|כם|ך)|איך\s+(?:קוראים|נקרא|נקראת|נקראים)|'
                        r'לקרוא\s+ל|(?:כתבו|תכתבו)\s+את\s+השם|what\s+is\s+(?:the|your)\s+(?:business\s+)?name|'
                        r'what\s+is\s+.{0,30}called|name\s+should\s+appear', re.I)
_BUSINESS_WORD = re.compile(r'עסק|מקום|חנות|משרד|סטודיו|קליניקה|מרפאה|מותג|באתר|יופיע|בראש\s+העמוד|כפי\s+ש|בדיוק|'
                            r'\b(?:business|shop|store|studio|brand|site|appear)', re.I)
_SAY_SENTENCE = re.compile(r'[^.!?؟\n]*(?:[.!?؟]+|$)')
NAME_SAID = {'he': 'השם שיופיע באתר: "{name}".', 'ar': 'الاسم الذي سيظهر في الموقع: "{name}".',
             'en': 'The name on the site: "{name}".'}


def asks_for_name(sentence: str) -> bool:
    """Does this sentence ask the customer for the business name?"""
    from ..vertical_palettes import category_of
    s = sentence or ''
    return bool(_ASKS.search(s) and _NAME_WORD.search(s) and (_BUSINESS_WORD.search(s) or category_of(s)))


def without_name_question(reply: str, name: str, lang: str) -> str:
    """The model's reply with every sentence that asks for the business name replaced by one that says it (once), so
    the customer is never asked a name they gave and can still correct it. Unchanged when no sentence asks it."""
    kept, asked = [], False
    for m in _SAY_SENTENCE.finditer(reply or ''):
        s = m.group(0).strip()
        if not s:
            continue
        if asks_for_name(s):
            asked = True
        else:
            kept.append(s)
    if not asked:
        return reply
    return ' '.join(kept + [NAME_SAID[lang if lang in NAME_SAID else 'en'].format(name=name)]).strip()



# ---- the main phone (route stage 1, the owner 2026-11-28: "the system must not be robotic, a customer may have five kinds
# of phone"). A business with several phones keeps them ALL on its page, each with the customer's own words for it
# (site_content.phones). Only the number of the call button needs deciding: the one the customer marked ("ראשי"), else --
# when the customer wrote several and no other rule leaves one -- the agent asks ONCE which is the main one. The answer
# joins the request as a "טלפון ראשי: <the number as written>." line; with no usable answer the first number written
# is the main one and the page still lists every phone. Never a number or a role the customer did not write.
PHONE_MAIN_ID = 'phone_main'
ASK_PHONE_MAIN_AT_MOST = 1
PHONE_MAIN_QUESTION = {'he': 'כתבתם כמה מספרי טלפון: {list}. איזה מהם הראשי, זה שכפתור ההתקשרות באתר יחייג אליו? '
                             'כל המספרים יופיעו באתר.',
                       'ar': 'كتبتم عدة أرقام هاتف: {list}. أيٌّ منها هو الرئيسي، الذي سيتصل به زر الاتصال في الموقع؟ '
                             'ستظهر كل الأرقام في الموقع.',
                       'en': 'You wrote several phone numbers: {list}. Which one is the main one, the one the call button '
                             'on the site dials? Every number will appear on the site.'}


PHONE_MAIN_NOTE = {'he': 'טלפון ראשי: {phone} (לא נבחר — הראשון שנכתב). כפתור ההתקשרות באתר יחייג אליו, וכל המספרים יופיעו באתר.',
                   'ar': 'الهاتف الرئيسي: {phone} (لم يُختَر — أول رقم كُتب). سيتصل به زر الاتصال، وستظهر كل الأرقام في الموقع.',
                   'en': 'Main phone: {phone} (not chosen — the first one written). The call button dials it, and every number appears on the site.'}


def phone_main_unclear(customer_text: str) -> list[dict]:
    """The phones among which the main one is not clear (site_content.phones.unclear), else []."""
    from ..site_content.phones import unclear
    return unclear(customer_text)


def phone_main_question(customer_text: str, lang: str) -> str:
    items = phone_main_unclear(customer_text)
    shown = '; '.join(p['span'] + (f' ({" · ".join(p["roles"])})' if p['roles'] else '') for p in items)
    return PHONE_MAIN_QUESTION[lang if lang in PHONE_MAIN_QUESTION else 'en'].format(list=shown)


def main_phone_line(customer_text: str, answer: str) -> str | None:
    """The "טלפון ראשי:" line for the customer's answer to PHONE_MAIN_QUESTION: the one phone the answer names by its
    digits or by the words the customer wrote next to it; None when it names none, or two (never a guess)."""
    from ..site_content.phones import entries, unclear
    from ..fact_canon import _PHONE, build_canon, parse_phone
    items = entries(customer_text, build_canon(customer_text))
    said = ' '.join((answer or '').split()).lower().strip('.!?" ')
    typed = {parse_phone(m.group(0)).e164 for m in _PHONE.finditer(said) if parse_phone(m.group(0)).ok}
    hits = [i for i in items if i.e164 in typed]
    if not typed:                                         # no number typed: the words the customer wrote beside it
        hits = [i for i in items if any(len(r) >= 2 and (r.lower() in said or (len(said) >= 3 and said in r.lower()))
                                        for r in i.roles)]
    hits = list({i.e164: i for i in hits}.values())
    return f'טלפון ראשי: {hits[0].span}.' if len(hits) == 1 and unclear(customer_text) else None


# ---- colours for a business we do not know (the owner, 2026-11-22, DECISIONS). A recognised category takes its own
# palette (vertical_palettes). For any other business the agent asks once, in plain words: which colours they like,
# which should take the most space and which less -- or to leave it to us. Left to us, the palette is always one we
# have (vertical_palettes.design_colours: the nearest category, else the neutral one). The answer is recorded as the
# brief's "color" field with source "answer", so every choice stays in the build evidence (what a later learning step
# reads). Plural address: registration has no gender field (asked the owner).
COLOUR_ID = 'colour_preference'
COLOUR_QUESTION = {'he': 'יש צבעים שאתם אוהבים לאתר? כתבו איזה צבע יתפוס הכי הרבה מקום ואיזה פחות, '
                         'או כתבו "תבחרו אתם" ואבחר בשבילכם מתוך הצבעים שמתאימים לעסקים כמו שלכם.',
                   'en': 'Are there colours you like for the site? Write which colour should take the most space and '
                         'which less, or write "you choose" and I will pick from the palettes that fit businesses like '
                         'yours.'}
COLOUR_QUESTION['ar'] = ('هل هناك ألوان تحبونها للموقع؟ اكتبوا أي لون يجب أن يأخذ أكبر مساحة وأي لون أقل، '
                         'أو اكتبوا "اخترْ أنت" وسأختار من الألوان المناسبة لمصالح مثلكم.')
ASK_COLOUR_AT_MOST = 1     # one question; with no usable answer the build takes the nearest palette, said as such
_LEAVE_IT_TO_US = re.compile(r'תבחר|תחליט|בחר(?:ו)?\s+(?:לי|לנו|אתם|בשביל)|החליט|לא\s+משנה|לא\s+יודע|מה\s+ש(?:מתאים|תרצו|בא)|'
                             r'אין\s+(?:לי\s+|לנו\s+)?העדפ|בלי\s+העדפ|על\s+דעתכם|you\s+(?:choose|decide|pick)|'
                             r"whatever|no\s+preference|don'?t\s+mind|up\s+to\s+you", re.I)
_LESS = re.compile(r'מעט|קצת|פחות|נגיעו|משני|little|less|touch|accent|hint', re.I)


def colour_answer(answer: str) -> str | None:
    """The "color" field value for a customer's answer to COLOUR_QUESTION: the colours they named, the one that should
    take the most space first (a colour said with "a little / less" goes after the others), or "category" when they
    left it to us. None when the answer is neither: the question is not asked again, and the build takes the nearest
    palette. Never a colour the customer did not write."""
    from ..discovery import colour_palette
    text = ' '.join((answer or '').split())
    named = colour_palette(text, preserve_words=True)
    if not named:
        return 'category' if _LEAVE_IT_TO_US.search(text) else None
    clauses = re.split(r'[,.;\n]|\s+(?:ו?אבל|ועם|but|and)\s+', text)
    minor = {w for c in clauses if _LESS.search(c) for w in colour_palette(c, preserve_words=True)}
    ordered = [w for w in named if w not in minor] + [w for w in named if w in minor]
    return ', '.join(ordered)


def colour_unknown_business(brief) -> bool:
    """A website whose customer stated no colour and whose business is not a catalogue category."""
    from .. import discovery as d
    from ..vertical_palettes import category_of
    field = brief.fields.get('color') or {}
    if field.get('source') in ('answer', 'message'):
        return False
    return category_of(brief.prompt + '\n' + d.customer_text(brief)) is None

SUBJECT_QUESTION = {'he': 'ספרו לי במשפט או שניים על מה זה: שם העסק או הנושא, מה אתם עושים, ולמי זה מיועד?',
                    'en': 'Tell me in a sentence or two what this is about: the business or topic, what you do, and '
                          'who it is for?'}
SUBJECT_QUESTION['ar'] = 'أخبروني في جملة أو جملتين عمّا يدور الأمر: اسم المصلحة أو الموضوع، وماذا تفعلون، ولمن هو موجّه؟'
