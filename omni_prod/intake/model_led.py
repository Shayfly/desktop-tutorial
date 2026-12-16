"""The model-led intake conversation (OMNI_INTAKE_CONVERSATION=owner_led; the owner's account only). Slice 2 of
docs/design/model_led_intake_2026-12-16.md.

The owner, 2026-12-16: "אני לא רוצה שום דבר רובוטי בשיחה, רק שהמודל יעקוב אחרי הבריף מול הלקוח"; "בכל פעם שהסוכן עושה סיכום וקובע מה שהוא
הבין אין דרך לעדכן אותו באמת… עריכת הבקשה אמורה להיות בשיחה של הסוכן-מודל מול הלקוח, לא כמו חוזה שצריך לחתום עליו"; "ברגע שיש סיכום אי אפשר
לשנות אותו, וכשיש בו משהו שאי אפשר לבנות הוא נתקע עליו".

ONE model call per customer message (the interpretation call that was always made): its reply STANDS (the writer of #778 is not used in a led
turn). What the deterministic layer still decides, and nothing else: that a fact is the customer's own words (the evidence rule of
interpreter.validate_model_output), the declared defaults, what the platform cannot build, the price, the fingerprint, the approve action,
and the bounds below. This module is pure: constants, the system addendum, and the checks the supervisor applies; the supervisor method that
uses them is ConversationSupervisor._led_reply.

Every bound is counted from what was STORED with the earlier replies (`led` in the message's interpretation), never from what the model says
about itself, so a model that under-reports cannot loop:

  LED_ASK_AT_MOST          an item is asked at most this many times; a further ask is stripped and the item gets its declared default
  LED_NO_PROGRESS_AT_MOST  this many consecutive replies that ask and changed nothing close the open items with declared defaults and
                           show the summary (the third reply, not a fourth)
  the money                the same caps as the writer of #778/#783 (free_conversation.WRITER_CALL_MAX_USD, _CONVERSATION_CAP_USD,
                           _MAX_CALLS: the author's ESTIMATES, not signed by the owner), checked BEFORE the call, failing closed, counted
                           from the stored `fc_call` records
"""
from __future__ import annotations

import logging
import re

from . import free_conversation as FC

LED_ASK_AT_MOST = 2
LED_NO_PROGRESS_AT_MOST = 3
LED_CONTEXT_CHARS = 4500             # the context the model reads in a led turn (the worst-case quote must fit WRITER_CALL_MAX_USD)
LED_MAX_TOKENS = 900                 # what a led reply may use: short prose + a few proposals / changes (the summary card is the platform's)
LED_PROMPT_VERSION = 'intake-prompt/9-led'
MAX_CHANGES = 6                      # quotes of one message that change the request
MAX_CHANGE_CHARS = 400
LED_PROSE_CHARS = 700

_LOG = logging.getLogger(__name__)

LED_SYSTEM = (
    ' LED MODE (the owner, 2026-12-16): you LEAD this conversation with the customer, like a person who follows their brief; the app only '
    'checks what you write. Where these rules differ from the rules above, these win. '
    '1. Besides the keys above, your JSON has three more: "ready" (bool), "asks" (a list of ids copied from context.led.open_items: the '
    'items your reply asks about, [] when it asks nothing) and "changes" (a list of EXACT quotes copied from the CURRENT customer message: '
    'every part of it that changes, adds or removes something about the product; [] when it does none). '
    '2. Answer what the customer said, in their own words, and follow their brief. At most ONE question per reply, only about an item of '
    'context.led.open_items whose asked_out is false; never the same thing twice in other words; when nothing important is open, ask '
    'nothing. Never ask about something the request already states. '
    '3. Set ready=true when nothing important is open, or when the customer wants to go on. The app then settles every open item with a '
    'declared default and shows the summary, the price and the approve button itself; your reply then is 1-3 plain sentences: what will be '
    'built, the decisions that matter and the defaults you rely on. No list, no price, no credits, no duration. '
    '4. Whoever changes anything, before or after the summary (context.led.summary.shown), puts the exact words in "changes"; the app '
    'updates the request and the summary from them, and your reply says in one sentence what changed. Never answer "I did not recognise a '
    'change" to a real change. A message that only asks, thanks or agrees changes nothing: "changes" is []. '
    '5. Never write a price, credits, a duration or a status; never say that something was approved, paid or started. '
    '6. Whatever is in context.led.cannot_build_here or context.platform.not_yet is not built here: never promise it. Say plainly, once, '
    'that it is not included and that everything else goes on without it; it never holds the customer, and it is never a reason to ask or to '
    'wait. '
    '7. A typed "yes" is not an approval: the button under the summary approves; say that once, never repeat it. '
    '8. context.led.not_recorded are facts you proposed that were refused for lack of the customer\'s own words: do not state them as '
    'decided, and ask only if it is an open item.')


def system(base: str) -> str:
    """The system text of a led call: the base reading prompt plus the led rules."""
    return base + LED_SYSTEM


def led_context(brief, history_messages, *, summary_fp: str | None, current_fp: str | None, cannot_build=(), not_recorded=(),
                streak: int = 0, ask_counts: dict | None = None) -> dict:
    """The `led` section of the context the model reads (data only): the open items with their plain question and options, what the platform
    does not build for this request, the facts refused last turn, and whether a summary was shown for the current request."""
    from .. import discovery as d
    counts = ask_counts or {}
    items, seen = [], set()
    open_ids = list(dict.fromkeys(list(getattr(brief, 'open_material', None) or []) + [q.field for q in d.must_ask(brief)]))
    for f in open_ids:
        if f in seen:
            continue
        seen.add(f)
        q = d.BY_ID.get(f)
        from .. import page_requirements as PR
        about = q.he if q is not None else ((PR.TEXT.get(f) or {}).get('he') or (f, f, ''))[1]      # a page fact (phone, hours, address) has its own question
        item = {'id': f, 'about': about[:160],
                'asked': counts.get(f, 0), 'asked_out': counts.get(f, 0) >= LED_ASK_AT_MOST,
                'sensitive': bool(q is not None and not q.delegable)}
        if q is not None and q.options:
            item['options'] = [{'id': o.value, 'label': o.he} for o in q.options][:6]
        items.append(item)
    return {'open_items': items[:8], 'cannot_build_here': list(cannot_build)[:6], 'not_recorded': list(not_recorded)[:6],
            'turns_without_progress': streak,
            'summary': {'shown': summary_fp is not None, 'current': summary_fp is not None and summary_fp == current_fp}}


# ------------------------------------------------------------------------------------------ what the stored replies say
def stored(messages) -> list[dict]:
    """The `led` records of the stored assistant messages, oldest first."""
    return [((m.get('interpretation') or {}).get('led') or {}) for m in messages if m.get('role') == 'assistant']


def ask_counts(messages) -> dict:
    """{item id: how many earlier led replies asked it}, from what was stored."""
    out: dict = {}
    for rec in stored(messages):
        for f in rec.get('asks') or ():
            out[f] = out.get(f, 0) + 1
    return out


def no_progress_streak(messages) -> int:
    """How many of the most recent led replies in a row asked a question and changed nothing."""
    n = 0
    for rec in reversed(stored(messages)):
        if not rec:
            break
        if rec.get('question') and not rec.get('progress'):
            n += 1
        else:
            break
    return n


def last_summary_fp(messages) -> str | None:
    for rec in reversed(stored(messages)):
        if rec.get('summary_fp'):
            return rec['summary_fp']
    return None


def previous_replies(messages) -> set:
    """The normalised text of every earlier assistant reply of the conversation (a reply is never sent twice)."""
    return {normal(m.get('content')) for m in messages if m.get('role') == 'assistant' and (m.get('content') or '').strip()}


def normal(text) -> str:
    return re.sub(r'[\W_]+', ' ', str(text or '').lower()).strip()


# --------------------------------------------------------------------------------------------- what the model's words may do
# money and status: the platform's own words (the price card, the buttons). A sentence of the model's that says one is dropped, with an error
# line. Digits are NOT forbidden (the customer's own "14 קבוצות" and "4 דקות" belong in the summary); a digit next to a currency is.
_HE = r'(?<![\u0590-\u05ff])[והשלכב]{0,2}'            # a Hebrew word with its one-letter prefixes (not "מ": "מעולה" is not "עולה")
MONEY_STATUS = re.compile(
    r'[₪$€]|\busd\b|' + _HE + r'(?:שקל|שקלים|דולר|דולרים|מחיר|מחירים|עלות|עולה|קרדיט|קרדיטים|אישרתם|אושר|אישרנו|שולם|חויב)(?![\u0590-\u05ff])|ש"ח|ש״ח|'
    r'הבנייה\s+התחילה|התחלנו\s+לבנות|\bcredits?\b|\bprices?\b|\bcosts?\b|\bapproved|\bstarted\s+building|\bpaid|\bcharged|سعر|تكلفة|اعتمدتم', re.I)
_SPLIT = re.compile(r'(?<=[.!?\u061f])\s+|\n+')


def sentences(text: str) -> list[str]:
    return [s.strip() for s in _SPLIT.split(text or '') if s.strip()]


def drop_money_status(text: str) -> tuple[str, list[str]]:
    """(the text without a sentence that says a price, a duration of money or a status, the sentences dropped)."""
    kept, dropped = [], []
    for s in sentences(text):
        (dropped if MONEY_STATUS.search(s) else kept).append(s)
    return ' '.join(kept).strip(), dropped


def clean_changes(raw, message: str, prompt: str) -> list[str]:
    """The customer's own words the model quoted as a change (`changes`): each one an exact quote of THIS message (the same evidence rule as
    a proposal), not already part of the request, a bounded number of bounded quotes. A quote the message does not hold is dropped, loudly
    (the caller logs the count); nothing the customer did not write ever enters the request."""
    from .interpreter import normalize_for_evidence
    if not isinstance(raw, list):
        return []
    said, have, out = normalize_for_evidence(message), normalize_for_evidence(prompt), []
    for item in raw[:MAX_CHANGES * 2]:
        if not isinstance(item, str):
            continue
        quote = ' '.join(item.split())[:MAX_CHANGE_CHARS]
        norm = normalize_for_evidence(quote)
        if len(norm) < 4 or norm not in said or norm in have or any(norm in normalize_for_evidence(x) for x in out):
            continue
        out.append(quote)
        if len(out) >= MAX_CHANGES:
            break
    return out


def asks_ids(raw, allowed) -> list[str]:
    """The item ids the reply says it asks about: only ids the context offered, at most three."""
    if not isinstance(raw, list):
        return []
    return [x for x in dict.fromkeys(i for i in raw if isinstance(i, str)) if x in allowed][:3]


def strip_over_asked(reply: str, asked: list[str], counts: dict) -> tuple[str, list[str]]:
    """(the reply, the ids stripped). A question about an item already asked LED_ASK_AT_MOST times is not asked again: its question
    sentences are removed from the reply (the item gets its declared default at the close)."""
    over = [f for f in asked if counts.get(f, 0) >= LED_ASK_AT_MOST]
    if not over:
        return reply, []
    cut = FC.drop_questions(reply)
    return (cut or reply), over


# ------------------------------------------------------------------------------- what the platform does not build, by name
# A finding of the feasibility gate that the conversation may EXCLUDE (the customer's request goes on without it, and the summary says so by
# name): sign-in and the integrations of the contract. Anything else the gate finds (an unsupported family, an unresolved requirement) is not
# excludable and is said plainly, with no approve action. One table, in the three languages of the conversation.
NOT_BUILT_NAMES = {
    'login': {'he': 'התחברות וחשבונות משתמשים', 'en': 'sign-in and user accounts', 'ar': 'تسجيل الدخول وحسابات المستخدمين'},
    'payments': {'he': 'תשלומים וסליקה', 'en': 'payments', 'ar': 'المدفوعات'},
    'maps': {'he': 'מפה אינטראקטיבית', 'en': 'an interactive map', 'ar': 'خريطة تفاعلية'},
    'sms': {'he': 'שליחת הודעות', 'en': 'sending messages', 'ar': 'إرسال الرسائل'},
    'email': {'he': 'שליחת מייל', 'en': 'sending email', 'ar': 'إرسال البريد الإلكتروني'},
    'calendar': {'he': 'חיבור ליומן', 'en': 'a calendar connection', 'ar': 'الربط بالتقويم'},
    'ai_model': {'he': 'בינה מלאכותית בתוך המוצר', 'en': 'AI inside the product', 'ar': 'الذكاء الاصطناعي داخل المنتج'},
}
CAP_KEYS = {'payments': 'integration.payment', 'sms': 'integration.messaging', 'email': 'integration.email', 'maps': 'integration.maps'}
NOT_BUILT_LINE = {
    'he': 'את {names} עדיין אי אפשר לבנות אצלנו, ולכן זה לא ייכלל. כל השאר ייבנה כמו שסיכמנו.',
    'en': '{names} cannot be built here yet, so it is not included. Everything else is built as agreed.',
    'ar': 'لا يمكن بناء {names} لدينا بعد، لذلك لن يُضمَّن. وكل ما عدا ذلك يُبنى كما اتفقنا.'}
DEFAULT_PERSISTENCE = {
    'he': 'האתר לא שומר מידע מהמבקרים: זו ברירת מחדל מוצהרת, ואפשר לשנות אותה בשיחה.',
    'en': 'The site stores nothing from visitors: a declared default, which you can change in the chat.',
    'ar': 'الموقع لا يحفظ أي معلومات من الزوار: افتراض معلن، ويمكنكم تغييره في المحادثة.'}
NOTES = {
    'incomplete': {'he': 'עדיין חסר משהו שאי אפשר להשלים לבד, ולכן אין עדיין סיכום. כתבו לי מה לשנות או להוסיף.',
                   'en': 'Something is still missing that cannot be settled by default, so there is no summary yet. Tell me what to change or add.',
                   'ar': 'ما زال هناك ما لا يمكن إكماله تلقائياً، لذلك لا يوجد ملخص بعد. اكتبوا لي ما الذي تريدون تغييره أو إضافته.'},
    'contract': {'he': 'יש החלטה אחת על המוצר שהמערכת לא יכולה להכריע בלעדיכם, ולכן אין עדיין כפתור אישור. כתבו לי כאן מה לשנות בבקשה.',
                 'en': 'There is one decision about the product that cannot be made without you, so there is no approve button yet. Tell me here what to change in the request.',
                 'ar': 'هناك قرار واحد بشأن المنتج لا يمكن اتخاذه بدونكم، لذلك لا يوجد زر موافقة بعد. اكتبوا لي هنا ما الذي تريدون تغييره في الطلب.'}}

# the fields a customer's own typed answer to the question just asked (or a change of a declared default) may set in a led turn, with a quote
LED_ANSWERABLE = ('content_only',)


def token_of(item: str) -> str | None:
    """The excludable token of a feasibility finding's item ('sign-in (simple)' -> login, 'integration: maps' -> maps), or None."""
    text = str(item or '')
    if text.startswith('sign-in'):
        return 'login'
    if text.startswith('integration: '):
        kind = text[len('integration: '):].strip()
        return kind if kind in NOT_BUILT_NAMES else None
    return None


def name_of(token: str, lang: str) -> str:
    return NOT_BUILT_NAMES[token][lang if lang in ('he', 'ar') else 'en']


def note(kind: str, lang: str) -> str:
    return NOTES[kind][lang if lang in ('he', 'ar') else 'en']


# A reply the model repeated word for word AFTER the summary was shown (nothing is left to close): never the same text twice. The platform points at
# the button in other words, a few ways in turn, and keeps the model's own reply only when every way was used (bounded, and logged by the caller).
POINT_AT_BUTTON = {
    'he': ('אם הסיכום נכון, הכפתור שמתחתיו מאשר אותו. ואם משהו צריך להשתנות, כתבו לי מה.',
           'הסיכום למעלה מעודכן. כתבו לי מה לשנות, או לחצו על הכפתור כשהכול נכון.',
           'אפשר להמשיך לשנות בשיחה כל דבר בסיכום, וכשהוא מוכן לחצו על הכפתור.'),
    'en': ('If the summary is right, the button under it approves it. If something should change, tell me what.',
           'The summary above is up to date. Tell me what to change, or press the button when it is right.',
           'You can keep changing anything in the summary in the chat, and press the button when it is ready.'),
    'ar': ('إذا كان الملخص صحيحاً، فالزر تحته يوافق عليه. وإذا كان شيء يحتاج إلى تغيير، اكتبوا لي ما هو.',
           'الملخص أعلاه محدّث. اكتبوا لي ما تريدون تغييره، أو اضغطوا على الزر عندما يكون صحيحاً.',
           'يمكنكم متابعة تغيير أي شيء في الملخص في المحادثة، وعندما يصبح جاهزاً اضغطوا على الزر.')}


def point_at_button(lang: str, used: set) -> str | None:
    """The first way of pointing at the button that no earlier reply of the conversation used, or None when all were."""
    for text in POINT_AT_BUTTON[lang if lang in ('he', 'ar') else 'en']:
        if normal(text) not in used:
            return text
    return None


# The model gave nothing usable twice (or more) in a row: the platform's message never repeats word for word, and it never claims "nothing changed".
FAILURE_AGAIN = {
    'he': ('עדיין לא הצלחתי לענות. מה שכתבתם נשמר ושום דבר לא חויב. אפשר לשלוח שוב בעוד רגע.',
           'ניסיתי שוב ועדיין לא הצלחתי. מה שכתבתם נשמר. נסו שוב מאוחר יותר, או כתבו את אותו דבר במילים אחרות.'),
    'en': ('I still could not answer. What you wrote is saved and nothing was charged. You can send it again in a moment.',
           'I tried again and still could not. What you wrote is saved. Try again later, or write the same thing in other words.'),
    'ar': ('ما زلت غير قادر على الرد. ما كتبتموه محفوظ ولم يُحتسب أي شيء. يمكنكم إرساله مرة أخرى بعد قليل.',
           'حاولت مرة أخرى وما زلت غير قادر. ما كتبتموه محفوظ. جرّبوا لاحقاً، أو اكتبوا الشيء نفسه بكلمات أخرى.')}


def failure_variant(lang: str, used: set) -> str | None:
    for text in FAILURE_AGAIN[lang if lang in ('he', 'ar') else 'en']:
        if normal(text) not in used:
            return text
    return None
