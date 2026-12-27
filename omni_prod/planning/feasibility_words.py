"""The findings of the feasibility gate, in the customer's words, with the next action (warehouse 132, the owner 2026-11-22).

Root cause (found 2026-11-27 in the conversation route): a finding of `feasibility.assess` is {item, outcome, reason,
alternative} -- the item and the reason are the platform's own English ("product family mobile_app", "code-writing model",
"verification step status BLOCKED"). Four places showed it to a customer, each deriving the words on its own, and each
fell back to the raw item for every language it had no table for: `ConversationSupervisor._finding_message` (a Hebrew
sentence for two items, the raw item for every other item and for every Arabic and English customer), the "cannot be
approved yet" reply (the raw items, joined), the answer to "can you add X?" (the raw reason in English) and the plan tab's
`findingLabel` (the raw item in English and Arabic). Gate 1's blocked reply therefore read like a log line, with no next
action.

One table now says each finding once, in Hebrew, Arabic and English: WHAT is missing, WHY it matters to the customer, and
NEXT, the one thing to do, in the conversation's own terms (write to me here, press the edit button, nothing to do).

Keys, most precise first:
  <item>                  'code-writing model', 'publishing', ... (feasibility.CORE_CHECKS and the fixed items)
  product family          'product family <family>' (the family is the platform's name and is never shown)
  sign-in                 'sign-in (<mode>)'
  integration:<kind>      'integration: <kind>' (feasibility.INTEGRATION_AGENT keys)
  assignment              'assignment: <task id>' (architect.plan: a task nobody can run)
  images                  the supervisor's own probe of image generation

Outcome (review of #565, 2026-11-28): the words are keyed by the item AND the outcome. A verification check that only carries a
constraint says "you can go on"; the same check when it BLOCKS the build (`WORDS_BLOCKED`) says the build cannot start, that
the cause is on our side, that nothing needs to change and nothing is charged -- never "you can approve", which the 409 would
refuse. A finding on our side (`Entry.ours`) opens the reply with an intro that does not blame the request, and promises no
recovery time. `attach` gives a customer's account the outcome and the words only: the item, reason and alternative are the
platform's English and go to the owner's account alone (`founder=True`).

tests/test_feasibility_words.py reads every `Finding(` of the code, every check of CORE_CHECKS and every integration kind,
and fails for one with no words, for words with no next action, for a platform word (customer_words.machine_terms) and for
the wrong script in a language. A finding that reaches `say` with no words raises NoWords -- never a guess; the callers log
it as an error and say the general sentence (`GENERAL`), which names no cause and still gives a next action.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from . import feasibility as F

LANGS = ('he', 'ar', 'en')
MAX_SHOWN = 3                          # more findings than this are counted, not listed
_LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class Entry:
    he: tuple[str, str, str]           # (what, why, next)
    ar: tuple[str, str, str]
    en: tuple[str, str, str]
    ours: bool = False                 # the cause is on the platform's side, not in the customer's request
    shown: bool = False                # said on the plan screen itself, not only inside the closed list of limitations


class NoWords(LookupError):
    """A finding with no customer words: raised, never shown raw and never guessed."""


_OURS = {                              # "this is on our side": the one next action of a gate we could not run.
    # It promises nothing we cannot keep: no time of recovery, no retry that may not work. It says what is true -- the
    # request is saved, nothing is charged, nothing needs to change -- and the one thing the customer can do (ask again;
    # the supervisor checks the gate afresh on every message).
    'he': 'זה אצלנו ולא אצלכם, ואין צורך לשנות את הבקשה. אי אפשר לדעת עדיין מתי זה יסתדר. מה שכתבתם נשמר ולא תחויבו על כלום. '
          'כתבו לי כאן מאוחר יותר ואבדוק שוב',
    'ar': 'هذا من جهتنا وليس من جهتكم، ولا حاجة لتغيير طلبكم. لا يمكن معرفة متى سيُحل ذلك. ما كتبتموه محفوظ ولن يُخصم منكم شيء. '
          'اكتبوا لي هنا لاحقا وسأتحقق مرة أخرى',
    'en': 'This is on our side, not yours, and you do not need to change your request. We cannot tell yet when it will be '
          'fixed. What you wrote is saved and you are charged nothing. Write to me here later and I will check again',
}
_CHAT = {                              # "write it to me here"
    'he': 'כתבו לי כאן', 'ar': 'اكتبوا لي هنا', 'en': 'Write to me here'}


def _integration(name_he: str, name_ar: str, name_en: str) -> Entry:
    return Entry(
        (f'החיבור ל{name_he} עדיין לא זמין', 'מי שיבקר באתר לא יוכל להשתמש בזה',
         'כתבו לי כאן אם תרצו שנבנה את האתר בלי זה בינתיים, ונוסיף את זה כשיהיה זמין'),
        (f'الربط مع {name_ar} غير متاح بعد', 'من يزور الموقع لن يتمكن من استخدام ذلك',
         'اكتبوا لي هنا إن أردتم أن نبني الموقع بدون ذلك في الوقت الحالي ونضيفه عندما يتوفر'),
        (f'The connection to {name_en} is not available yet', 'people who visit the site will not be able to use it',
         'Write to me here if you want us to build the site without it for now, and we will add it when it is available'))


_CHECK = Entry(                        # a verification step that is not proven end to end (a CORE_CHECKS item)
    ('אחד משלבי הבדיקה של האתר עוד לא נבדק אצלנו עד הסוף', 'אנחנו לא מוסרים אתר שלא בדקנו עד הסוף',
     'אפשר להמשיך ולאשר. אם הבנייה תיעצר, נגיד לכם בדיוק מה קרה ומה לעשות'),
    ('إحدى مراحل فحص الموقع لم تُختبر عندنا حتى النهاية', 'نحن لا نسلّم موقعا لم نفحصه حتى النهاية',
     'يمكنكم المتابعة والموافقة. إذا توقف البناء سنخبركم بالضبط بما حدث وبما يجب فعله'),
    ('One of the checks of the site has not been proven all the way on our side', 'we do not hand over a site we have not finished checking',
     'You can go on and approve. If the build stops, we will tell you exactly what happened and what to do'))
_CHECK_BLOCKED = Entry(                # the same checks when one of them BLOCKS the build: the 409 refuses the approval
    ('אחד משלבי הבדיקה של האתר לא פועל אצלנו כרגע', 'אנחנו לא מוסרים אתר שלא בדקנו עד הסוף, ולכן הבנייה לא יכולה להתחיל',
     _OURS['he']),
    ('إحدى مراحل فحص الموقع لا تعمل عندنا حاليا', 'نحن لا نسلّم موقعا لم نفحصه حتى النهاية، ولذلك لا يمكن أن يبدأ البناء',
     _OURS['ar']),
    ('One of the checks of the site is not working on our side right now',
     'we do not hand over a site we have not finished checking, so the build cannot start', _OURS['en']),
    ours=True)
_GENERAL = Entry(
    ('יש משהו בבקשה שאי אפשר לבנות כרגע', 'לכן הבנייה לא יכולה להתחיל',
     f'{_CHAT["he"]} מה חשוב לכם, ונחפש דרך אחרת'),
    ('هناك أمر في الطلب لا يمكن بناؤه حاليا', 'ولذلك لا يمكن أن يبدأ البناء',
     f'{_CHAT["ar"]} ما الأهم بالنسبة لكم وسنبحث عن طريقة أخرى'),
    ('Something in the request cannot be built right now', 'so the build cannot start',
     f'{_CHAT["en"]} what matters most to you and we will look for another way'))
GENERAL = _GENERAL

WORDS: dict[str, Entry] = {
    'unresolved requirement': Entry(
        ('יש בבקשה פרט שעדיין לא ברור לי', 'בלי להבין אותו אני עלול לבנות משהו אחר ממה שרציתם',
         'ענו כאן בצ׳אט על השאלה ששאלתי, ואמשיך משם'),
        ('هناك تفصيل في الطلب لم يتضح لي بعد', 'بدون فهمه قد أبني شيئا مختلفا عمّا أردتموه',
         'أجيبوا هنا في المحادثة عن السؤال الذي طرحته وسأكمل من هناك'),
        ('A detail in the request is still unclear to me', 'without it I could build something different from what you wanted',
         'Answer my question here in the chat and I will go on from there')),
    'product family': Entry(
        ('סוג המוצר שביקשתם עדיין לא נבנה אצלנו', 'בשלב הזה אנחנו בונים אתרים ואפליקציות שנפתחים בדפדפן',
         'כתבו לי כאן אם תרצו גרסה שנפתחת בדפדפן, במחשב ובנייד, ונבנה אותה'),
        ('نوع المنتج الذي طلبتموه لا نبنيه بعد', 'في هذه المرحلة نبني مواقع وتطبيقات تُفتح في المتصفح',
         'اكتبوا لي هنا إن أردتم نسخة تُفتح في المتصفح على الحاسوب والهاتف وسنبنيها'),
        ('The kind of product you asked for is not something we build yet', 'for now we build sites and apps that open in a browser',
         'Write to me here if you want a version that opens in a browser on a computer and a phone, and we will build it')),
    'sign-in': Entry(
        ('התחברות והרשאות באתר שייבנה עדיין אינן זמינות', 'מי שיפתח את האתר לא יוכל להתחבר אליו',
         'כתבו לי כאן אם מתאים לכם שנבנה כלי פנימי בלי התחברות, שנפתח בקישור פרטי, או שנשאיר את זה להמשך'),
        ('تسجيل الدخول والصلاحيات في الموقع الذي سيُبنى غير متاحَين بعد', 'من يفتح الموقع لن يتمكن من الدخول إليه',
         'اكتبوا لي هنا إن كان يناسبكم أن نبني أداة داخلية بدون تسجيل دخول برابط خاص، أو أن نترك ذلك لوقت لاحق'),
        ('Sign-in and permissions on the site we will build are not available yet', 'people who open the site will not be able to sign in',
         'Write to me here if you would like an internal tool without sign-in behind a private link, or if we should leave it for later')),
    'integration:payments': _integration('תשלומים וסליקה', 'المدفوعات', 'payments'),
    'integration:email': _integration('שליחת מיילים', 'إرسال البريد الإلكتروني', 'sending email'),
    'integration:sms': _integration('שליחת הודעות טקסט ווטסאפ', 'إرسال الرسائل النصية وواتساب', 'text messages and WhatsApp'),
    'integration:maps': _integration('מפות', 'الخرائط', 'maps'),
    'integration:calendar': _integration('יומן', 'التقويم', 'a calendar'),
    'integration:ai_model': _integration('בינה מלאכותית בתוך האתר', 'الذكاء الاصطناعي داخل الموقع', 'artificial intelligence inside the site'),
    'code-writing model': Entry(
        ('כרגע אין לנו דרך לבנות את האתר באיכות שאנחנו דורשים', 'ולכן הבנייה לא יכולה להתחיל',
         _OURS['he']),
        ('لا توجد لدينا حاليا طريقة لبناء الموقع بالجودة التي نشترطها', 'ولذلك لا يمكن أن يبدأ البناء',
         _OURS['ar']),
        ('Right now we have no way to build the site at the quality we require', 'so the build cannot start',
         _OURS['en']), ours=True),
    'conversation model': Entry(
        ('השיחה איתי רצה כרגע בצורה פשוטה יותר', 'אבין פחות ניסוחים חופשיים',
         'אפשר להמשיך כרגיל ולענות על השאלות במילים פשוטות'),
        ('المحادثة معي تعمل حاليا بطريقة أبسط', 'سأفهم عددا أقل من الصياغات الحرة',
         'يمكنكم المتابعة كالمعتاد والإجابة عن الأسئلة بكلمات بسيطة'),
        ('Our conversation is running in a simpler way right now', 'I will understand fewer free-form sentences',
         'You can go on as usual and answer the questions in plain words')),
    'independent model review': Entry(
        ('בדיקה נוספת של האתר על ידי מערכת שנייה עדיין לא פעילה אצלנו', 'הבדיקות האוטומטיות כן רצות לפני כל מסירה',
         'אין מה לעשות: אפשר להמשיך'),
        ('فحص إضافي للموقع بواسطة نظام ثانٍ غير مفعّل عندنا بعد', 'الفحوصات الآلية تعمل قبل كل تسليم',
         'لا يلزمكم أي إجراء: يمكنكم المتابعة'),
        ('An extra check of the site by a second system is not running on our side yet', 'the automatic checks still run before every handover',
         'There is nothing to do: you can go on')),
    'publishing': Entry(
        ('פרסום בכתובת קבועה עדיין אינו זמין', 'האתר ייפתח בתצוגה פרטית, ואפשר להוריד אותו',
         'אפשר להמשיך כך ולפרסם כשהאפשרות תהיה זמינה'),
        ('النشر على عنوان دائم غير متاح بعد', 'سيُفتح الموقع في معاينة خاصة ويمكن تنزيله',
         'يمكنكم المتابعة هكذا والنشر عندما يصبح الخيار متاحا'),
        ('Publishing at a permanent address is not available yet', 'the site opens in a private preview and you can download it',
         'You can go on like this and publish when the option opens')),
    'personal data without sign-in': Entry(
        ('פרטים אישיים יהיו גלויים לכל מי שיש לו את הקישור', 'בחרתם בזה במפורש',
         'אם זה לא מה שרציתם, כתבו לי כאן: לא לשמור פרטים אישיים. התחברות עדיין לא זמינה'),
        ('ستكون البيانات الشخصية ظاهرة لكل من لديه الرابط', 'لقد اخترتم ذلك صراحة',
         'إذا لم يكن هذا ما أردتموه فاكتبوا لي هنا: لا تحفظوا البيانات الشخصية. تسجيل الدخول غير متاح بعد'),
        ('Personal details will be visible to anyone who has the link', 'you chose this explicitly',
         'If that is not what you wanted, write to me here: do not keep personal details. Sign-in is not available yet')),
    'personal data without sign-in, not chosen by the customer': Entry(
        ('פרטים אישיים יהיו גלויים לכל מי שיש לו את הקישור', 'אנחנו בחרנו בזה, לא אתם',
         'עדיין אין מסך שבו בעל האתר קורא מה המבקרים מילאו. אם זה לא מתאים לכם, כתבו לי כאן: לא לשמור פרטים אישיים. התחברות עדיין לא זמינה'),
        ('ستكون البيانات الشخصية ظاهرة لكل من لديه الرابط', 'نحن اخترنا ذلك، وليس أنتم',
         'لا توجد بعد شاشة يقرأ فيها صاحب الموقع ما ملأه الزوار. إذا لم يكن هذا مناسبا لكم فاكتبوا لي هنا: لا تحفظوا البيانات الشخصية. تسجيل الدخول غير متاح بعد'),
        ('Personal details will be visible to anyone who has the link', 'we chose this, not you',
         'There is no screen yet where the site owner reads what visitors filled in. If this does not suit you, write to me here: do not keep personal details. Sign-in is not available yet'), shown=True),
    'personal data kept and not shown': Entry(                      # "the plan is": the rule is an instruction to the builder, no check holds the site to it
        ('הפרטים שהמבקרים ימלאו יישמרו, והתוכנית היא לא להציג אותם באתר', 'זו ברירת מחדל שאנחנו קבענו, לא אתם',
         'עדיין אין מסך שבו בעל האתר קורא מה המבקרים מילאו. אם אתם מעדיפים שלא יישמרו, כתבו לי כאן: לא לשמור פרטים אישיים. התחברות לצפייה ברשימה עדיין לא זמינה'),
        ('ستحفظ البيانات التي يملؤها الزوار، والخطة هي عدم عرضها في الموقع', 'هذا إعداد افتراضي حددناه نحن، وليس أنتم',
         'لا توجد بعد شاشة يقرأ فيها صاحب الموقع ما ملأه الزوار. إذا كنتم تفضلون عدم حفظها فاكتبوا لي هنا: لا تحفظوا البيانات الشخصية. تسجيل الدخول لرؤية القائمة غير متاح بعد'),
        ('What visitors fill in will be kept, and the plan is not to show it on the site', 'this is a default we set, not you',
         'There is no screen yet where the site owner reads what visitors filled in. If you prefer that it is not kept, write to me here: do not keep personal details. Signing in to see the list is not available yet'), shown=True),
    'registries': Entry(
        ('לא הצלחנו כרגע לבדוק מה אפשר לבנות', 'אנחנו לא מניחים שאפשר כשלא בדקנו', _OURS['he']),
        ('لم ننجح حاليا في فحص ما يمكن بناؤه', 'نحن لا نفترض أن ذلك ممكن عندما لا نفحص', _OURS['ar']),
        ('We could not check right now what can be built', 'we do not assume it can be done when we have not checked', _OURS['en']), ours=True),
    'assignment': Entry(
        ('חלק מתוכנית העבודה של האתר לא ניתן לביצוע כרגע', 'ולכן הבנייה לא תתחיל', _OURS['he']),
        ('جزء من خطة عمل الموقع لا يمكن تنفيذه حاليا', 'ولذلك لن يبدأ البناء', _OURS['ar']),
        ('Part of the work plan for the site cannot be carried out right now', 'so the build will not start', _OURS['en']), ours=True),
    'images': Entry(
        ('יצירת תמונות עדיין לא זמינה', 'לא נוכל ליצור לכם תמונות', 'אפשר להעלות כאן תמונות משלכם'),
        ('إنشاء الصور غير متاح بعد', 'لن نتمكن من إنشاء صور لكم', 'يمكنكم رفع صوركم الخاصة هنا'),
        ('Creating pictures is not available yet', 'we cannot make pictures for you', 'You can upload your own pictures here')),
}
# every item of feasibility.CORE_CHECKS says the same thing; one entry, listed by the code's own names (the test reads them)
for _name in ('code generation', 'sandbox verification', 'preview smoke', 'behavioural acceptance', 'browser check',
              'visual QA', 'release policy'):
    WORDS[_name] = _CHECK
WORDS_BLOCKED: dict[str, Entry] = {name: _CHECK_BLOCKED for name in F.CORE_CHECKS}   # the same, when the check blocks the build

_INTEGRATION = re.compile(r'^integration: ([a-z_]+)$')
_FAMILY = re.compile(r'^product family \S+$')
_SIGN_IN = re.compile(r'^sign-in \((?:simple|roles)\)$')
_ASSIGNMENT = re.compile(r'^assignment: \S+$')


def key_of(item: str) -> str:
    """The WORDS key of a finding's item, or NoWords. The item is the platform's name and is never shown."""
    item = str(item or '')
    m = _INTEGRATION.match(item)
    if m:
        key = f'integration:{m.group(1)}'
    elif _FAMILY.match(item):
        key = 'product family'
    elif _SIGN_IN.match(item):
        key = 'sign-in'
    elif _ASSIGNMENT.match(item):
        key = 'assignment'
    else:
        key = item
    if key not in WORDS:
        raise NoWords(f'no customer words for the feasibility finding {item!r}')
    return key


_STOPS = (F.BLOCKED, F.UNSUPPORTED, F.UNKNOWN)       # the outcomes that refuse the build (feasibility.BUILDABLE is the rest)


def entry_of(item: str, outcome: str | None = None) -> Entry:
    """The entry that says a finding: by its item AND its outcome. A check that only carries a constraint says "you can go
    on"; the same check when it BLOCKS the build says it cannot start, whose side it is on, and what happens next."""
    key = key_of(item)
    if outcome in _STOPS and key in WORDS_BLOCKED:
        return WORDS_BLOCKED[key]
    return WORDS[key]


def words(item: str, lang: str, outcome: str | None = None) -> dict:
    """{'what', 'why', 'next'} of one finding in one language; raises NoWords (no entry) or ValueError (a language we
    have no words in, or an entry that cannot be said)."""
    if lang not in LANGS:
        raise ValueError(f'no feasibility words in {lang!r}; the languages are {LANGS}')
    return _parts(entry_of(item, outcome), lang)


def _parts(entry: Entry, lang: str) -> dict:
    what, why, nxt = getattr(entry, lang)
    for part in (what, why, nxt):
        if not isinstance(part, str) or not part.strip():
            raise ValueError('a finding needs what, why and a next action in every language')
    return {'what': what, 'why': why, 'next': nxt}


def say(finding: dict, lang: str) -> dict:
    """One finding as the customer reads it: {'what', 'why', 'next', 'worded'}. A finding with no words is logged as an
    error and gets the general sentence (worded False): the customer is told something true and given a next action; the
    platform's own words are not."""
    try:
        return {**words(finding.get('item'), lang, finding.get('outcome')), 'worded': True}
    except NoWords as exc:
        _LOG.error('FEASIBILITY_FINDING_UNWORDED %s', exc)
        return {**_parts(_GENERAL, lang), 'worded': False}


def _as_finding(f) -> dict:
    """A finding as a dict. A graph problem is a string: a part of the work plan that nobody can run."""
    return dict(f) if isinstance(f, dict) else {'item': 'assignment: graph', 'outcome': 'BLOCKED', 'reason': str(f)}


def attach(findings, founder: bool = False) -> list[dict]:
    """The findings, each with `words`: {lang: {what, why, next}} for the three languages (a copy; the input is not
    changed). The workspace and the blocker list read these.

    What a customer's account receives is the outcome and the words, nothing else: `item`, `reason` and `alternative` are
    the platform's own English and stay on the server. Only the owner's account (`founder`) keeps them -- the workspace
    shows them under "technical details" to that account alone."""
    out = []
    for f in findings or []:
        f = _as_finding(f)
        words_of = {lang: {k: v for k, v in say(f, lang).items() if k != 'worded'} for lang in LANGS}
        out.append({**f, 'words': words_of} if founder else {'outcome': f.get('outcome'), 'words': words_of})
        try:
            if entry_of(f.get('item'), f.get('outcome')).shown:
                out[-1]['shown'] = True
        except NoWords:
            pass                       # `say` already logged it
    return out


_INTRO = {'he': 'יש משהו שביקשתם שאי אפשר לבנות כרגע.', 'ar': 'هناك طلب لا يمكن بناؤه حاليا.',
          'en': 'Something you asked for cannot be built right now.'}
# when any finding is on our side the request is not "what cannot be built": each sentence then says whose side it is
_INTRO_STOPPED = {'he': 'הבנייה לא יכולה להתחיל כרגע.', 'ar': 'لا يمكن أن يبدأ البناء حاليا.',
                  'en': 'The build cannot start right now.'}
_MORE = {'he': 'ויש עוד {n} מלבד אלה.', 'ar': 'وهناك {n} أخرى غير هذه.', 'en': 'There are {n} more besides these.'}


def unique(findings) -> list[dict]:
    """The findings that say different things: several unresolved questions are one sentence to the customer, said once."""
    seen, out = set(), []
    for f in map(_as_finding, findings or []):
        try:
            said = id(entry_of(f.get('item'), f.get('outcome')))      # seven checks that share one entry are one sentence
        except NoWords:
            said = str(f.get('item'))
        if said not in seen:
            seen.add(said)
            out.append(f)
    return out


def _ours(finding: dict) -> bool:
    try:
        return entry_of(finding.get('item'), finding.get('outcome')).ours
    except NoWords:
        return False


def sentence(finding: dict, lang: str) -> str:
    """One finding in one sentence: what, why, and the next action."""
    w = say(finding, lang)
    return f'{w["what"]}: {w["why"]}. {w["next"]}.'


def reply(findings, lang: str) -> str:
    """The reply that says what blocks the build: the intro, the first MAX_SHOWN findings each with its next action, and
    the rest counted. With no finding at all it still says the general sentence, so the customer has a next action. The
    intro "something you asked for" is said only when every finding is about the request; a finding on our side gets the
    intro that does not blame it."""
    findings = unique(findings)
    if lang not in LANGS:
        raise ValueError(f'no feasibility words in {lang!r}; the languages are {LANGS}')
    if not findings:
        what, why, nxt = getattr(_GENERAL, lang)
        return f'{_INTRO[lang]} {what}: {why}. {nxt}.'
    intro = _INTRO_STOPPED if any(_ours(f) for f in findings) else _INTRO
    parts = [intro[lang]] + [sentence(f, lang) for f in findings[:MAX_SHOWN]]
    if len(findings) > MAX_SHOWN:
        parts.append(_MORE[lang].format(n=len(findings) - MAX_SHOWN))
    return ' '.join(parts)


# What the customer asked about, named in each language (the keys are the supervisor's _FEAS_KEYS: "can you add X?").
CAPABILITY = {
    'payments': ('תשלומים', 'المدفوعات', 'Payments'),
    'sign-in': ('התחברות משתמשים', 'تسجيل دخول المستخدمين', 'Sign-in for users'),
    'email': ('שליחת מיילים', 'إرسال البريد الإلكتروني', 'Sending email'),
    'sms': ('הודעות טקסט ווטסאפ', 'الرسائل النصية وواتساب', 'Text messages and WhatsApp'),
    'mobile app': ('אפליקציה לנייד', 'تطبيق للهاتف', 'A phone app'),
    'publishing': ('פרסום לכתובת קבועה', 'النشر على عنوان دائم', 'Publishing at a permanent address'),
    'images': ('יצירת תמונות', 'إنشاء الصور', 'Creating pictures'),
}
_YES = {'he': '{cap}: אפשר כבר עכשיו.', 'ar': '{cap}: متاح الآن.', 'en': '{cap}: available now.'}


def available(name: str, lang: str) -> str:
    """The answer to "can you add X?" when the registries say yes."""
    if lang not in LANGS:
        raise ValueError(f'no feasibility words in {lang!r}; the languages are {LANGS}')
    if name not in CAPABILITY:
        raise NoWords(f'no customer name for the capability {name!r}')
    return _YES[lang].format(cap=CAPABILITY[name][LANGS.index(lang)])
