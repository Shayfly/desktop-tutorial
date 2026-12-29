"""Every blocking finding in the customer's words, with the next action (warehouse 132, the owner 2026-11-22).

The owner's brief (4.5): every finding in a person's language, with the next action -- "a gate that cannot say the
action does not go to production". Until now a failed build told the customer only that it failed: the reason lived
in the check's own words (acceptance ids, unit codes, English repair instructions), which no customer reads.

WORDS maps every way the platform can fail a build to one sentence per language (Hebrew, Arabic, English): WHAT is
missing or wrong, WHY it matters to the customer's business, and NEXT -- the one thing to do, named as its button is
named (build_announcement.RETRY_BUTTON / EDIT_BUTTON, in every language; the Arabic screen has its labels since #505).
Every entry has an ACTION: 'retry' (the cause is on our side, a new build can clear it) or
'edit' (only a change to the request can: a fact only the customer has, a need we cannot build).

Keys, from the most precise to the least:
  <check>:<kind>     a check with a closed list of kinds in its own code: the consistency checks (consistency_gate.
                     CHECKS), the browser kinds (browser_probe.BLOCKING), the static review findings (owners.
                     REVIEW_RULES), the window codes (window_catalog.CODES), the load and game codes (runtime_load.
                     CODES, game_runtime.CODES)
  <acceptance id>    every check id the executor chain produces (tests/test_site_content_owners.produced_ids)
  LAYER<suffix>      a post-build stage that crashed, said nothing, contradicted itself, judged nothing or could
                     not run (owners.LAYER_SUFFIXES)
  SANDBOX:<type>     the product's own acceptance criteria, failed by the sandbox build or its tests; their ids are
                     the spec's (any text), so the sandbox's own message type says what happened (failure_taxonomy)
  <prefix>           accept-, APPROVED-, window-: an id family
  needs:<fact>       a fact only the customer can give (fact_canon._NEEDS), from needs_customer_input

tests/test_gate_words.py walks every id and kind from the code and fails for one with no words, for words with no
action, for a machinery word (customer_words.machine_terms) and for English in a Hebrew or Arabic sentence. A finding
that reaches `key_of` at run time with no words raises NoWords -- never a guess; the announcement logs it as an
error and says the general sentence.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .build_announcement import EDIT_BUTTON, RETRY_BUTTON

LANGS = ('he', 'ar', 'en')
ACTIONS = ('retry', 'edit')

# The next action, said once per action, naming the button exactly as the screen does in that language.
NEXT = {
    'he': {'retry': 'זה אצלנו, לא אצלכם. אפשר לנסות שוב: לחצו על "' + RETRY_BUTTON['he'] + '".',
           'edit': 'כדי שנוכל לבנות, צריך לשנות את הבקשה: לחצו על "' + EDIT_BUTTON['he'] + '".'},
    'ar': {'retry': 'هذا من جهتنا وليس من جهتكم. يمكنكم المحاولة مرة أخرى: اضغطوا على "' + RETRY_BUTTON['ar'] + '".',
           'edit': 'لكي نتمكن من البناء، يجب تعديل الطلب: اضغطوا على "' + EDIT_BUTTON['ar'] + '".'},
    'en': {'retry': 'This is on our side, not yours. You can try again: press "' + RETRY_BUTTON['en'] + '".',
           'edit': 'To build it, the request has to change: press "' + EDIT_BUTTON['en'] + '".'},
}


@dataclass(frozen=True)
class Entry:
    action: str
    he: tuple[str, str]               # (what, why)
    ar: tuple[str, str]
    en: tuple[str, str]
    next: dict | None = None          # a next action of its own, per language; None = NEXT[lang][action]


class NoWords(LookupError):
    """A finding with no customer words: raised, never shown raw and never guessed."""


def _r(he, ar, en, next=None):
    return Entry('retry', he, ar, en, next)


def _e(he, ar, en, next=None):
    return Entry('edit', he, ar, en, next)


_APP_STATES = _r(
    ('המסכים של האפליקציה לא מראים מה קורה כשמשהו נטען, ריק או נכשל', 'מי שמשתמש בה נשאר מול מסך שלא מסביר כלום'),
    ('شاشات التطبيق لا تُظهر ما يحدث عندما يُحمَّل شيء أو يكون فارغا أو يفشل', 'من يستخدمه يبقى أمام شاشة لا تشرح شيئا'),
    ("The app's screens do not show what is happening when something is loading, empty or failing",
     'people using it are left with a screen that explains nothing'))
_APP_DESIGN = _r(
    ('העיצוב והבנייה של האפליקציה לא עומדים בחוזה שקבענו', 'התוצאה תיראה ותרגיש פחות מקצועית ממה שהיא יכולה להיות'),
    ('تصميم التطبيق وبناؤه لا يلتزمان بالعقد الذي حددناه', 'ستبدو النتيجة أقل احترافية مما يمكن أن تكون'),
    ("The app's design and build do not meet the contract we set", 'the result will look and feel less professional than it can'))
_BUSINESS_KIT = _r(
    ('הכניסה למערכת, ההרשאות ושמירת הנתונים לא מחוברות כמו שצריך', 'מידע של העסק עלול להיחשף או ללכת לאיבוד'),
    ('تسجيل الدخول والصلاحيات وحفظ البيانات ليست موصولة كما يجب', 'قد تنكشف معلومات العمل أو تضيع'),
    ('Signing in, permissions and keeping the records are not connected the way they should be',
     'information of the business could be exposed or lost'))
_OWNER_ACCESS = _r(
    ('הכניסה של בעל העסק לרשומות שמבקרים משאירים לא מחוברת כמו שצריך', 'מי שאינו אתם עלול לראות את מה שמבקרים שלחו'),
    ('دخول صاحب العمل إلى ما يتركه الزوار ليس موصولا كما يجب', 'قد يرى غيركم ما أرسله الزوار'),
    ("The owner's sign-in to what visitors leave is not connected the way it should be",
     'someone other than you could see what visitors sent'))
_FLOW = _r(
    ('חלק מהכפתורים והקישורים בעמוד לא עושים מה שהם אמורים לעשות', 'מי שילחץ עליהם יחשוב שהאתר תקול'),
    ('بعض الأزرار والروابط في الصفحة لا تفعل ما يفترض أن تفعله', 'من سيضغط عليها سيظن أن الموقع معطل'),
    ('Some of the buttons and links on the page do not do what they should', 'people who press them will think the site is broken'))
_SECRET_WHY = ('כל מי שנכנס לאתר יכול למצוא את זה ולהשתמש בזה על חשבונכם',
               'أي شخص يدخل الموقع يمكنه أن يجد ذلك ويستخدمه على حسابكم',
               'anyone who opens the site could find it and use it at your expense')
_HE_WHY = ('טעות כזו נראית לא מקצועית בעיני הלקוחות שלכם', 'خطأ كهذا يبدو غير احترافي في عيون زبائنكم',
           'a mistake like that looks unprofessional to your customers')
_RIGHTS_WHY = ('אי אפשר להראות שמותר לכם להשתמש בזה', 'لا يمكن إثبات أنه مسموح لكم استخدامه',
               'there is no way to show you are allowed to use it')
_UNCHECKED_WHY = ('אנחנו לא מוסרים אתר שלא בדקנו עד הסוף', 'نحن لا نسلّم موقعا لم نفحصه حتى النهاية',
                  'we do not hand over a site we have not finished checking')
_NOT_BUILT = _r(('האתר לא נבנה עד הסוף', 'אין עדיין אתר שאפשר לפתוח'),
                ('لم يكتمل بناء الموقع', 'لا يوجد بعد موقع يمكن فتحه'),
                ('The site did not finish building', 'there is no site to open yet'))
_PART_FAILED = _r(('חלק מהאתר לא עבד כשניסינו אותו', 'אנשים שינסו אותו ייתקעו'),
                  ('جزء من الموقع لم يعمل عندما جرّبناه', 'من يجرّبه سيتعثر'),
                  ('Part of the site did not work when we tried it', 'people who try it will get stuck'))
_NO_START_FILE = _r(('חסרה באתר הוראת ההפעלה שלו', 'בלי זה אי אפשר להפעיל אותו'),
                    ('تنقص الموقع تعليمات تشغيله', 'بدون ذلك لا يمكن تشغيله'),
                    ('The site is missing its start instructions', 'without them it cannot be started'))
_SIGN_IN = _r(('אי אפשר להתחבר לאתר בנוחות ממסך קטן', 'שדות בטופס הכניסה לא נכנסים במסך או לא אומרים מה לכתוב בהם'),
              ('لا يمكن تسجيل الدخول إلى الموقع بسهولة من شاشة صغيرة',
               'حقول نموذج الدخول لا تتسع في الشاشة أو لا تقول ماذا يُكتب فيها'),
              ('Signing in to the site is hard on a small screen',
               'the sign-in boxes do not fit the screen or do not say what to write in them'))
_MISSING_FACT = (('פרט שנתתם, כמו טלפון, כתובת או שעות פתיחה, לא מופיע באתר כמו שכתבתם',
                  'אנשים לא יוכלו ליצור איתכם קשר או להגיע אליכם'),
                 ('تفصيل أعطيتموه، مثل الهاتف أو العنوان أو ساعات العمل، لا يظهر في الموقع كما كتبتموه',
                  'لن يتمكن الناس من التواصل معكم أو الوصول إليكم'),
                 ('A detail you gave, like a phone, an address or opening hours, is not on the site as you wrote it',
                  'people will not be able to contact you or find you'))

WORDS: dict[str, Entry] = {
    # ---- the skill gates (skill_units/gate.WORKER_GATES): one entry per unit, one failure code each
    'gate-G3-a11y_alt_text': _r(
        ('לתמונה באתר אין תיאור', 'בלי זה אנשים שלא רואים את המסך לא יודעים מה יש בה'),
        ('صورة في الموقع بلا وصف', 'بدون ذلك لا يعرف من لا يرى الشاشة ما فيها'),
        ('A picture on the site has no description', 'without it, people who cannot see the screen do not know what it shows')),
    'gate-G3-a11y_contrast': _r(
        ('טקסט באתר כמעט לא נראה על הרקע שלו', 'אנשים יתקשו לקרוא אותו, בעיקר בטלפון ובשמש'),
        ('نص في الموقع بالكاد يظهر على خلفيته', 'سيصعب على الناس قراءته، خاصة على الهاتف وفي الشمس'),
        ('Some text on the site is hard to see against its background',
         'people will struggle to read it, especially on a phone in the sun')),
    'gate-G3-a11y_focus': _r(
        ('מי שגולש עם המקלדת לא רואה איפה הוא נמצא בעמוד', 'בלי זה חלק מהאנשים לא יכולים להשתמש באתר'),
        ('من يتصفح بلوحة المفاتيح لا يرى أين هو في الصفحة', 'بدون ذلك لا يستطيع بعض الناس استخدام الموقع'),
        ('People who browse with a keyboard cannot see where they are on the page',
         'without it, some people cannot use the site')),
    'gate-G3-a11y_heading_order': _r(
        ('הכותרות בעמוד לא מסודרות לפי הסדר', 'מנועי חיפוש ומי שמשתמש בהקראה מבינים פחות טוב על מה העמוד'),
        ('العناوين في الصفحة ليست مرتبة', 'محركات البحث ومن يستخدم القراءة الصوتية يفهمون الصفحة بشكل أقل'),
        ('The headings on the page are out of order',
         'search engines and people using a screen reader understand the page less well')),
    'gate-G3-a11y_labels': _r(
        ('לתיבת ההקלדה בטופס אין שם', 'מי שממלא את הטופס לא יודע מה לכתוב בו'),
        ('حقل في النموذج بلا اسم', 'من يملأ النموذج لا يعرف ماذا يكتب فيه'),
        ('A box in a form has no name', 'people filling in the form do not know what to write in it')),
    'gate-G4-perf_blocking_script': _r(
        ('העמוד מתעכב לפני שהוא מופיע על המסך', 'האתר נפתח לאט, ואנשים עוזבים לפני שהם רואים אותו'),
        ('الصفحة تتأخر قبل أن تظهر على الشاشة', 'يُفتح الموقع ببطء، ويغادر الناس قبل أن يروه'),
        ('The page is held back before it appears on the screen', 'the site opens slowly, and people leave before they see it')),
    'gate-G4-perf_font_display': _r(
        ('הטקסט באתר מוסתר עד שהגופן נטען', 'בטלפון איטי אנשים רואים עמוד ריק'),
        ('النص في الموقع مخفي حتى يتم تحميل الخط', 'على هاتف بطيء يرى الناس صفحة فارغة'),
        ('The text is hidden until its font has loaded', 'on a slow phone, people see an empty page')),
    'gate-G4-perf_font_preconnect': _r(
        ('הגופנים של האתר נטענים באיחור', 'הטקסט מופיע לאט וקופץ כשהעמוד נפתח'),
        ('خطوط الموقع تُحمَّل متأخرة', 'يظهر النص ببطء ويقفز عند فتح الصفحة'),
        ("The site's fonts load late", 'the text appears slowly and jumps while the page opens')),
    'gate-G4-perf_hero_eager': _r(
        ('התמונה הראשית נטענת אחרונה', 'החלק הראשון שאנשים רואים מופיע באיחור'),
        ('الصورة الرئيسية تُحمَّل في الأخير', 'أول ما يراه الناس يظهر متأخرا'),
        ('The main picture loads last', 'the first thing people see appears late')),
    'gate-G4-perf_inline_image_weight': _r(
        ('תמונה כבדה מדי נמצאת בתוך העמוד עצמו', 'העמוד כבד ונפתח לאט, בעיקר בטלפון'),
        ('صورة ثقيلة جدا موجودة داخل الصفحة نفسها', 'الصفحة ثقيلة وتُفتح ببطء، خاصة على الهاتف'),
        ('A very heavy picture is packed inside the page itself', 'the page is heavy and opens slowly, especially on a phone')),
    'gate-G4-perf_lazy_images': _r(
        ('כל התמונות נטענות מיד, גם אלה שלמטה', 'העמוד נפתח לאט ומבזבז חבילת גלישה'),
        ('كل الصور تُحمَّل فورا، حتى التي في الأسفل', 'تُفتح الصفحة ببطء وتستهلك باقة الإنترنت'),
        ('Every picture loads at once, even the ones further down', 'the page opens slowly and uses up mobile data')),
    'gate-G5-rights_font_source': _r(
        ('באתר יש גופן שלא ידוע מאיפה הוא בא', _RIGHTS_WHY[0]),
        ('في الموقع خط لا يُعرف مصدره', _RIGHTS_WHY[1]),
        ('The site uses a font from an unknown source', _RIGHTS_WHY[2])),
    'gate-G5-rights_image_source': _r(
        ('באתר יש תמונה שלא ידוע מאיפה היא באה', _RIGHTS_WHY[0]),
        ('في الموقع صورة لا يُعرف مصدرها', _RIGHTS_WHY[1]),
        ('The site shows a picture from an unknown source', _RIGHTS_WHY[2])),
    'gate-G5-rights_media_source': _r(
        ('באתר יש סרטון או צליל שלא ידוע מאיפה הם באים', _RIGHTS_WHY[0]),
        ('في الموقع فيديو أو صوت لا يُعرف مصدره', _RIGHTS_WHY[1]),
        ('The site has a video or a sound from an unknown source', _RIGHTS_WHY[2])),
    'gate-G6-secrets_api_keys': _r(
        ('סיסמה סודית לשירות חיצוני נשארה בתוך האתר', _SECRET_WHY[0]),
        ('كلمة سر سرية لخدمة خارجية بقيت داخل الموقع', _SECRET_WHY[1]),
        ('A secret password for an outside service was left inside the site', _SECRET_WHY[2])),
    'gate-G6-secrets_assignment': _r(
        ('סיסמה נכתבה בתוך האתר עצמו', _SECRET_WHY[0]),
        ('كلمة سر كُتبت داخل الموقع نفسه', _SECRET_WHY[1]),
        ('A password was written into the site itself', _SECRET_WHY[2])),
    'gate-G6-secrets_bearer': _r(
        ('אישור כניסה סודי נשאר בתוך האתר', _SECRET_WHY[0]),
        ('تصريح دخول سري بقي داخل الموقع', _SECRET_WHY[1]),
        ('A secret sign-in pass was left inside the site', _SECRET_WHY[2])),
    'gate-G6-secrets_db_url': _r(
        ('הסיסמה למקום שבו נשמרים הפרטים נשארה בתוך האתר', _SECRET_WHY[0]),
        ('كلمة السر للمكان الذي تُحفظ فيه التفاصيل بقيت داخل الموقع', _SECRET_WHY[1]),
        ('The password to where the details are kept was left inside the site', _SECRET_WHY[2])),
    'gate-G6-secrets_private_key': _r(
        ('מפתח הצפנה סודי נשאר בתוך האתר', _SECRET_WHY[0]),
        ('مفتاح تشفير سري بقي داخل الموقع', _SECRET_WHY[1]),
        ('A secret encryption key was left inside the site', _SECRET_WHY[2])),
    'gate-HE-he_gender': _r(
        ('בטקסט יש טעות בזכר ונקבה', _HE_WHY[0]),
        ('في النص العبري خطأ في التذكير والتأنيث', _HE_WHY[1]),
        ('The Hebrew text mixes up masculine and feminine', _HE_WHY[2])),
    'gate-HE-he_grammar': _r(
        ('בטקסט יש טעות דקדוק', _HE_WHY[0]),
        ('في النص العبري خطأ نحوي', _HE_WHY[1]),
        ('The Hebrew text has a grammar mistake', _HE_WHY[2])),
    'gate-HE-he_translationese': _r(
        ('משפט בטקסט נשמע כמו תרגום מילה במילה', 'זה נשמע זר, ולקוחות מרגישים שזה לא נכתב בשבילם'),
        ('جملة في النص العبري تبدو كترجمة حرفية', 'تبدو غريبة، ويشعر الزبائن أنها لم تُكتب لهم'),
        ('A sentence in the Hebrew text reads like a word-for-word translation',
         'it sounds foreign, and customers feel it was not written for them')),
    'gate-G10-copy_filler': _r(
        ('יש בעמוד משפט כללי שלא אומר כלום על העסק שלכם', 'משפטים כאלה גורמים לאתר להיראות כמו כל אתר אחר'),
        ('في الصفحة جملة عامة لا تقول شيئا عن عملكم', 'جمل كهذه تجعل الموقع يبدو مثل أي موقع آخر'),
        ('The page has a generic sentence that says nothing about your business',
         'sentences like that make the site look like any other site')),
    'gate-G10-copy_placeholder': _r(
        ('נשאר בעמוד טקסט זמני שהיה צריך להחליף', 'אנשים יראו את זה ויחשבו שהאתר לא גמור'),
        ('بقي في الصفحة نص مؤقت كان يجب استبداله', 'سيراه الناس ويظنون أن الموقع غير مكتمل'),
        ('Temporary text that should have been replaced was left on the page',
         'people will see it and think the site is unfinished')),
    'gate-G11-links_address': _r(
        ('הכתובת בעמוד חסרה מספר בית או עיר', 'בלי זה אנשים לא יכולים להגיע אליכם'),
        ('العنوان في الصفحة ينقصه رقم البيت أو المدينة', 'بدون ذلك لا يستطيع الناس الوصول إليكم'),
        ('The address on the page is missing a house number or a city', 'without it, people cannot find you')),
    'gate-G11-links_anchor': _r(
        ('קישור בעמוד מוביל למקום שלא קיים', 'אנשים לוחצים ושום דבר לא קורה'),
        ('رابط في الصفحة يقود إلى مكان غير موجود', 'يضغط الناس ولا يحدث شيء'),
        ('A link on the page leads nowhere', 'people tap it and nothing happens')),
    'gate-G11-links_tel': _r(
        ('מספר הטלפון בעמוד לא מחייג נכון', 'בלי זה אנשים לא יכולים להתקשר אליכם בלחיצה'),
        ('رقم الهاتف في الصفحة لا يتصل بشكل صحيح', 'بدون ذلك لا يستطيع الناس الاتصال بكم بضغطة'),
        ('The phone number on the page does not dial correctly', 'without it, people cannot call you with one tap')),
    'gate-G1-blocks_empty': _r(
        ('יש בעמוד כותרת בלי שום תוכן מתחתיה', 'זה נראה כמו אתר שלא נגמר'),
        ('في الصفحة عنوان بلا أي محتوى تحته', 'يبدو ذلك كموقع غير مكتمل'),
        ('The page has a heading with nothing under it', 'it looks like an unfinished site')),
    'gate-BRAND-brand_name': _r(
        ('שם העסק שלכם לא מופיע בעמוד', 'אנשים לא יודעים של מי האתר'),
        ('اسم عملكم لا يظهر في الصفحة', 'لا يعرف الناس لمن هذا الموقع'),
        ('Your business name is not on the page', 'people do not know whose site it is')),
    'gate-SHARE-share_meta': _r(
        ('כששולחים קישור לאתר, לא מופיעים שם ותיאור', 'בוואטסאפ ובפייסבוק הקישור נראה ריק, ופחות אנשים לוחצים עליו'),
        ('عند إرسال رابط الموقع لا يظهر اسم ولا وصف', 'في واتساب وفيسبوك يبدو الرابط فارغا، فيضغط عليه عدد أقل من الناس'),
        ('When someone shares a link to the site, no name or description shows',
         'on WhatsApp and Facebook the link looks empty, and fewer people tap it')),
    'gate-PRO-design_minimum': _r(
        ('העמוד עוד פשוט מדי בשביל עסק', 'חסרים בו חלקים, תמונה או כפתור יצירת קשר בולט, והוא לא נראה מקצועי'),
        ('الصفحة ما زالت بسيطة جدا لعمل تجاري', 'تنقصها أقسام أو صورة أو زر تواصل واضح، ولا تبدو احترافية'),
        ('The page is still too basic for a business',
         'it is missing sections, a picture or a clear contact button, and does not look professional')),
    # ---- the other gates the worker installs
    'gate-APPLE': _r(
        ('בעיצוב העמוד יש בעיה שרואים על המסך: טקסט חתוך, כפתור קטן מדי או גלילה הצידה',
         'בטלפון זה נראה שבור וקשה להשתמש בזה'),
        ('في تصميم الصفحة مشكلة ظاهرة: نص مقطوع أو زر صغير جدا أو تمرير جانبي', 'على الهاتف يبدو ذلك معطوبا ويصعب استخدامه'),
        ('The page design has a visible problem: cut-off text, a button that is too small, or sideways scrolling',
         'on a phone it looks broken and is hard to use')),
    'gate-G8-runtime-load': _r(
        ('האתר לא עמד בהרבה מבקרים בבת אחת', 'ביום עמוס אנשים יקבלו עמוד שלא נפתח'),
        ('لم يتحمل الموقع زوارا كثيرين في وقت واحد', 'في يوم مزدحم سيصل الناس إلى صفحة لا تُفتح'),
        ('The site could not take many visitors at once', 'on a busy day, people will get a page that does not open')),
    'gate-G8-runtime-load:LOAD_ERRORS': _r(
        ('כשהרבה אנשים נכנסו יחד, חלק מהם לא קיבלו את העמוד', 'ביום עמוס לקוחות יפספסו אתכם'),
        ('عندما دخل كثيرون معا، لم تصل الصفحة إلى بعضهم', 'في يوم مزدحم سيفوتكم زبائن'),
        ('When many people came in together, some of them did not get the page', 'on a busy day, customers will miss you')),
    'gate-G8-runtime-load:RUNTIME_CRASHED': _r(
        ('האתר הפסיק לעבוד כשניסינו אותו', 'אם זה יקרה כשהוא באוויר, אף אחד לא יוכל להיכנס'),
        ('توقف الموقع عن العمل عندما جرّبناه', 'إذا حدث ذلك وهو منشور، فلن يستطيع أحد الدخول'),
        ('The site stopped working while we tried it', 'if that happens while it is online, nobody can get in')),
    'gate-G8-runtime-load:LOAD_SLOW': _r(
        ('האתר נפתח לאט כשהרבה אנשים נכנסים', 'אנשים לא מחכים ועוזבים'),
        ('يُفتح الموقع ببطء عندما يدخل كثيرون', 'الناس لا ينتظرون ويغادرون'),
        ('The site opens slowly when many people come in', 'people do not wait, they leave')),
    'gate-G8-runtime-load:MEMORY_HIGH': _r(
        ('האתר צורך יותר מדי כוח כשהרבה אנשים נכנסים', 'בסוף הוא עלול להפסיק לעבוד'),
        ('يستهلك الموقع قدرة أكثر من اللازم عندما يدخل كثيرون', 'في النهاية قد يتوقف عن العمل'),
        ('The site uses too much power when many people come in', 'in the end it may stop working')),
    'gate-G8-runtime-load:LOAD_NOT_STARTED': _r(
        ('האתר לא עלה כשניסינו לפתוח אותו', 'אי אפשר להראות אותו לאנשים'),
        ('لم يعمل الموقع عندما حاولنا فتحه', 'لا يمكن عرضه على الناس'),
        ('The site did not come up when we tried to open it', 'it cannot be shown to anyone')),
    'gate-GAME-runtime': _r(
        ('המשחק לא עובד כמו שצריך', 'מי שייכנס לא יוכל לשחק'),
        ('اللعبة لا تعمل كما يجب', 'من يدخل لن يستطيع اللعب'),
        ('The game does not work as it should', 'people who open it will not be able to play')),
    'gate-GAME-runtime:GAME_NO_CANVAS': _r(
        ('המשחק לא מופיע על המסך', 'אין במה לשחק'),
        ('اللعبة لا تظهر على الشاشة', 'لا يوجد ما يُلعب به'),
        ('The game does not appear on the screen', 'there is nothing to play')),
    'gate-GAME-runtime:GAME_BLANK': _r(
        ('המסך של המשחק נשאר ריק', 'מי שנכנס רואה מסך ריק ועוזב'),
        ('تبقى شاشة اللعبة فارغة', 'من يدخل يرى شاشة فارغة ويغادر'),
        ("The game's screen stays empty", 'people see an empty screen and leave')),
    'gate-GAME-runtime:GAME_FROZEN': _r(
        ('המשחק קפוא ולא זז', 'אי אפשר לשחק בו'),
        ('اللعبة متجمدة ولا تتحرك', 'لا يمكن اللعب بها'),
        ('The game is frozen and does not move', 'it cannot be played')),
    'gate-GAME-runtime:GAME_IGNORES_INPUT': _r(
        ('המשחק לא מגיב למקשים או למגע', 'אי אפשר לשחק בו'),
        ('اللعبة لا تستجيب للأزرار أو للمس', 'لا يمكن اللعب بها'),
        ('The game does not respond to keys or touch', 'it cannot be played')),
    'gate-GAME-runtime:GAME_ERROR': _r(
        ('המשחק נתקע בגלל תקלה', 'מי שמשחק נתקע באמצע'),
        ('اللعبة تتعطل بسبب خلل', 'من يلعب يتوقف في المنتصف'),
        ('The game breaks down partway', 'players get stuck in the middle')),
    'gate-GAME-runtime:GAME_OFFSCREEN': _r(
        ('המשחק לא נכנס כולו במסך', 'בטלפון חלק מהמשחק לא נראה'),
        ('اللعبة لا تتسع كلها في الشاشة', 'على الهاتف لا يظهر جزء من اللعبة'),
        ('The game does not fit on the screen', 'on a phone, part of the game cannot be seen')),
    'gate-GAME-runtime:GAME_NOT_STARTED': _r(
        ('המשחק לא עלה כשניסינו לפתוח אותו', 'אי אפשר לשחק בו'),
        ('لم تعمل اللعبة عندما حاولنا فتحها', 'لا يمكن اللعب بها'),
        ('The game did not come up when we tried to open it', 'it cannot be played')),
    # ---- warehouse 150, RTL (omni_prod/rtl_verify.py): a Hebrew or Arabic page measured in Chromium. The message is
    # '<CODE>: <what was measured>. <fix>' on the id gate-RTL-verify; the generated code is ours, so: retry.
    'gate-RTL-verify': _r(
        ('הדף בעברית או בערבית לא מוצג כמו שצריך מימין לשמאל', 'מי שקורא אותו יראה סדר הפוך או טקסט במקום הלא נכון'),
        ('الصفحة العبرية أو العربية لا تُعرض من اليمين إلى اليسار كما يجب', 'من يقرؤها سيرى ترتيبا معكوسا أو نصا في مكان خاطئ'),
        ('The Hebrew or Arabic page is not laid out right to left the way it should be', 'readers will see things in the wrong order or in the wrong place')),
    'gate-RTL-verify:RTL_DOC_DIR': _r(
        ('הדף לא מוגדר לקריאה מימין לשמאל', 'כל הדף יוצג הפוך והטקסט יהיה צמוד לצד הלא נכון'),
        ('لم يُضبط اتجاه الصفحة من اليمين إلى اليسار', 'ستظهر الصفحة كلها معكوسة والنص ملتصقا بالجانب الخطأ'),
        ('The page is not set to read right to left', 'the whole page will look mirrored the wrong way and the text will stick to the wrong side')),
    'gate-RTL-verify:RTL_DOC_LANG': _r(
        ('שפת הדף לא מוגדרת נכון', 'הדפדפן, קוראי המסך ומנועי החיפוש לא יידעו באיזו שפה הדף כתוב'),
        ('لغة الصفحة غير مضبوطة بشكل صحيح', 'المتصفح وقارئات الشاشة ومحركات البحث لن تعرف بأي لغة كُتبت الصفحة'),
        ('The language of the page is not set correctly', 'browsers, screen readers and search engines will not know which language the page is written in')),
    'gate-RTL-verify:RTL_BLOCK_LTR': _r(
        ('יש טקסט בעברית או בערבית שמוצג משמאל לימין', 'המשפט נקרא בסדר מבולבל'),
        ('هناك نص بالعبرية أو بالعربية يُعرض من اليسار إلى اليمين', 'تُقرأ الجملة بترتيب مربك'),
        ('Some Hebrew or Arabic text is shown left to right', 'the sentence reads in a confusing order')),
    'gate-RTL-verify:RTL_TEXT_ALIGN': _r(
        ('יש טקסט שצמוד לצד שמאל במקום לצד ימין', 'דף בעברית או בערבית אמור להתחיל מהצד הימני'),
        ('هناك نص ملتصق بالجانب الأيسر بدل الأيمن', 'الصفحة العبرية أو العربية يجب أن تبدأ من الجانب الأيمن'),
        ('Some text sticks to the left side instead of the right', 'a Hebrew or Arabic page should start from the right side')),
    'gate-RTL-verify:RTL_FIELD_DIR': _r(
        ('תיבת הקלדה בטופס מקבלת הקלדה משמאל לימין', 'מי שממלא אותו מקליד בכיוון הלא נכון והטקסט קופץ'),
        ('حقل في النموذج يستقبل الكتابة من اليسار إلى اليمين', 'من يملؤه يكتب في الاتجاه الخطأ ويقفز النص'),
        ('A box in the form takes typing left to right', 'whoever fills it in types in the wrong direction and the text jumps around')),
    'gate-RTL-verify:RTL_FIELD_NOT_LTR': _r(
        ('תיבת טלפון, מייל או מספר מקבלת הקלדה מימין לשמאל', 'המספרים והכתובת יתהפכו ולא יהיו ברורים'),
        ('حقل الهاتف أو البريد أو الأرقام يستقبل الكتابة من اليمين إلى اليسار', 'ستنقلب الأرقام والعنوان ولن تكون واضحة'),
        ('A phone, email or number box takes typing right to left', 'the digits and the address will flip and become unclear')),
    'gate-RTL-verify:RTL_LABEL_SIDE': _r(
        ('כותרת של תיבת הקלדה בטופס לא נמצאת בצד הימני שלה', 'לא ברור איזו כותרת שייכת לאיזו תיבה'),
        ('عنوان حقل في النموذج ليس في جانبه الأيمن', 'لا يتضح أي عنوان يخص أي حقل'),
        ('The title of a form box is not on its right side', 'it is not clear which title belongs to which box')),
    'gate-RTL-verify:RTL_TABLE_ORDER': _r(
        ('העמודה הראשונה בטבלה נמצאת בצד שמאל', 'הטבלה נקראת בסדר הפוך מהצפוי'),
        ('العمود الأول في الجدول في الجانب الأيسر', 'يُقرأ الجدول بترتيب معاكس للمتوقع'),
        ('The first column of a table is on the left', 'the table reads in the opposite order from what people expect')),
    'gate-RTL-verify:RTL_NAV_ORDER': _r(
        ('התפריט מסודר בסדר הפוך', 'הפריט הראשון בתפריט לא נמצא בצד ימין ומי שגולש מתבלבל'),
        ('القائمة مرتبة بترتيب معكوس', 'العنصر الأول في القائمة ليس في الجانب الأيمن فيرتبك من يتصفح الموقع'),
        ('The menu is in reverse order', 'the first item of the menu is not on the right and visitors get confused')),
    'gate-RTL-verify:RTL_LIST_SIDE': _r(
        ('הנקודות או המספרים של רשימה נמצאים בצד שמאל', 'הרשימה נראית הפוכה'),
        ('نقاط القائمة أو أرقامها في الجانب الأيسر', 'تبدو القائمة معكوسة'),
        ('The bullets or numbers of a list are on the left', 'the list looks reversed')),
    'gate-RTL-verify:RTL_NUMBER_REVERSED': _r(
        ('שעות, מספר טלפון או טווח מספרים מוצגים הפוך, למשל \u206619:00–07:00\u2069 במקום \u206607:00–19:00\u2069', 'לקוח יקרא שעות פתיחה או מספר שגויים'),
        ('ساعات أو رقم هاتف أو نطاق أرقام تُعرض معكوسة، مثلا \u206619:00–07:00\u2069 بدل \u206607:00–19:00\u2069', 'سيقرأ الزبون ساعات عمل أو رقما خاطئا'),
        ('Hours, a phone number or a range of numbers is shown backwards, for example \u206619:00–07:00\u2069 instead of \u206607:00–19:00\u2069', 'a customer will read the wrong opening hours or the wrong number')),
    'gate-RTL-verify:RTL_READING_ORDER': _r(
        ('מילים בעברית ובאנגלית באותה שורה מסודרות בסדר קריאה לא נכון', 'המשפט נקרא בצורה מבולבלת'),
        ('كلمات عبرية أو عربية مع كلمات لاتينية في السطر نفسه مرتبة بترتيب قراءة خاطئ', 'تُقرأ الجملة بصورة مربكة'),
        ('Hebrew or Arabic words and Latin words in the same line are in the wrong reading order', 'the sentence reads in a confusing way')),
    'gate-RTL-verify:RTL_LATIN_TOKEN': _r(
        ('כתובת מייל, כינוי באינסטגרם או קישור באנגלית מוצגים הפוך', 'אנשים רואים את הכינוי עם הסימן בקצה השני ולא יודעים למי לפנות'),
        ('عنوان بريد أو اسم مستخدم أو رابط بالإنجليزية يظهر معكوسا', 'يرى الناس الاسم والعلامة في الطرف الخطأ ولا يعرفون كيف يتواصلون'),
        ('An email address, a handle or a link in English is shown backwards', 'people see the handle reversed and do not know whom to contact')),
    'gate-RTL-verify:RTL_ICON_MIRROR': _r(
        ('חץ או סמל מצביע לכיוון הלא נכון', 'החץ שאמור להוביל קדימה מצביע אחורה'),
        ('سهم أو رمز يشير إلى الاتجاه الخطأ', 'السهم الذي يفترض أن يقود إلى الأمام يشير إلى الخلف'),
        ('An arrow or icon points the wrong way', 'the arrow that should lead forward points backwards')),
    'gate-RTL-verify:RTL_H_SCROLL': _r(
        ('הדף רחב מהמסך הקטן וגולל הצידה', 'מי שגולש מהטלפון צריך לגלול הצידה ומפספס תוכן'),
        ('الصفحة أعرض من الشاشة الصغيرة وتتحرك جانبيا', 'من يتصفح من الهاتف يضطر للتمرير جانبيا ويفوته محتوى'),
        ('The page is wider than a small screen and scrolls sideways', 'someone browsing on a phone has to scroll sideways and misses content')),
    'gate-RTL-verify:RTL_CUT_OFF': _r(
        ('חלק מהדף נחתך בקצה הימני של המסך', 'אי אפשר להגיע אליו וחלק מהתוכן לא נראה'),
        ('جزء من الصفحة مقطوع عند الحافة اليمنى للشاشة', 'لا يمكن الوصول إليه ولا يظهر جزء من المحتوى'),
        ('Part of the page is cut off at the right edge of the screen', 'it cannot be reached and part of the content is not seen')),
    'gate-RTL-verify:RTL_PHYSICAL_CSS': _r(
        ('הדף בנוי בצורה שלא מתהפכת לבד בין עברית לאנגלית', 'כל שינוי שפה בהמשך ידרוש תיקון ידני'),
        ('بُنيت الصفحة بطريقة لا تنعكس تلقائيا بين العربية والإنجليزية', 'أي تغيير لاحق في اللغة سيحتاج إلى إصلاح يدوي'),
        ('The page is built in a way that does not flip by itself between Hebrew and English', 'any later change of language will need a manual fix')),
    # ---- warehouse 130, APP_STATES (omni_prod/app_states.py): the failure id is ACCEPTANCE_PREFIX + its code; the
    # requirement APP-STATES and the bare prefix have the family's words. The generated code is ours, so: retry.
    'APP-STATES': _APP_STATES,
    'gate-APP_STATES-': _APP_STATES,
    'gate-APP_STATES-APP_NO_LOADING_STATE': _r(
        ('מסך באפליקציה לא מראה שהוא בטעינה', 'אנשים יחשבו שהוא תקוע ויעזבו'),
        ('شاشة في التطبيق لا تُظهر أنها قيد التحميل', 'سيظن الناس أنها عالقة ويغادرون'),
        ('A screen of the app does not show that it is loading', 'people will think it is stuck and leave')),
    'gate-APP_STATES-APP_NO_EMPTY_STATE': _r(
        ('מסך באפליקציה לא אומר כלום כשאין בו עדיין תוכן', 'מי שנכנס בפעם הראשונה רואה מסך ריק ולא יודע מה לעשות'),
        ('شاشة في التطبيق لا تقول شيئا عندما لا يكون فيها محتوى بعد', 'من يدخل أول مرة يرى شاشة فارغة ولا يعرف ماذا يفعل'),
        ('A screen of the app says nothing while it has no content yet',
         'a first-time visitor sees an empty screen and does not know what to do')),
    'gate-APP_STATES-APP_NO_ERROR_STATE': _r(
        ('מסך באפליקציה לא אומר כלום כשמשהו נכשל', 'אנשים לא יבינו מה קרה ולא ידעו מה לעשות'),
        ('شاشة في التطبيق لا تقول شيئا عندما يفشل شيء', 'لن يفهم الناس ما حدث ولن يعرفوا ماذا يفعلون'),
        ('A screen of the app says nothing when something fails', 'people will not understand what happened or what to do')),
    'gate-APP_STATES-APP_ERROR_WITHOUT_ACTION': _r(
        ('כשמשהו נכשל באפליקציה, לא כתוב מה אפשר לעשות', 'אנשים נתקעים בלי דרך להמשיך'),
        ('عندما يفشل شيء في التطبيق، لا يُكتب ما يمكن فعله', 'يعلق الناس بلا طريق للمتابعة'),
        ('When something fails in the app, it does not say what to do next', 'people get stuck with no way forward')),
    'gate-APP_STATES-APP_FETCH_UNHANDLED': _r(
        ('האפליקציה לא מוכנה למקרה שבו מידע לא מגיע', 'במקרה כזה המסך נתקע'),
        ('التطبيق غير مستعد لحالة لا تصل فيها المعلومات', 'في هذه الحالة تتوقف الشاشة'),
        ('The app is not ready for information that does not arrive', 'when that happens, the screen gets stuck')),
    'gate-APP_STATES-APP_STATUS_UNCHECKED': _r(
        ('האפליקציה מציגה מידע בלי לבדוק שהוא הגיע תקין', 'אנשים עלולים לראות מסך שבור או מידע לא נכון'),
        ('يعرض التطبيق معلومات دون أن يتحقق من أنها وصلت سليمة', 'قد يرى الناس شاشة معطوبة أو معلومات غير صحيحة'),
        ('The app shows information without checking that it arrived intact',
         'people may see a broken screen or wrong information')),
    'gate-APP_STATES-APP_RAW_ERROR_SHOWN': _r(
        ('כשמשהו נכשל, האפליקציה מציגה הודעה שאנשים לא יבינו', 'היא גם חושפת פרטים שלא צריכים להיות גלויים'),
        ('عندما يفشل شيء، يعرض التطبيق رسالة لن يفهمها الناس', 'وهي تكشف أيضا تفاصيل لا يجب أن تُرى'),
        ('When something fails, the app shows a message people will not understand',
         'it also reveals details that should stay hidden')),
    'gate-APP_STATES-APP_TRACEBACK_TO_CLIENT': _r(
        ('כשיש תקלה, האפליקציה שולחת למסך את הפרטים הפנימיים שלה', 'זה מבלבל אנשים וחושף פרטים שלא צריכים להיות גלויים'),
        ('عند حدوث خلل، يرسل التطبيق إلى الشاشة تفاصيله الداخلية', 'هذا يربك الناس ويكشف تفاصيل لا يجب أن تُرى'),
        ('When something breaks, the app sends its internal details to the screen',
         'it confuses people and reveals details that should stay hidden')),
    'gate-APP_STATES-APP_DEBUG_ON': _r(
        ('האפליקציה פועלת במצב ניסיון ולא במצב של אתר חי', 'במצב הזה היא חושפת פרטים שלא צריכים להיות גלויים'),
        ('يعمل التطبيق في وضع التجربة وليس في وضع الموقع المنشور', 'في هذا الوضع يكشف تفاصيل لا يجب أن تُرى'),
        ('The app runs in trial mode, not as a live site', 'in that mode it reveals details that should stay hidden')),
    'gate-APP_STATES-APP_SERVER_ERROR_NOT_JSON': _r(
        ('כשיש תקלה, האפליקציה מקבלת עמוד שגיאה במקום הודעה שהיא יודעת להציג', 'המסך לא יוכל להסביר לאנשים מה קרה'),
        ('عند حدوث خلل، يتلقى التطبيق صفحة خطأ بدل رسالة يعرف كيف يعرضها', 'لن تستطيع الشاشة أن تشرح للناس ما حدث'),
        ('When something breaks, the app gets a broken page instead of a message it can show',
         'the screen cannot tell people what happened')),
    # ---- 2026-12-12, APP_DESIGN (omni_prod/app_design.py): the failure id is ACCEPTANCE_PREFIX + its code; the requirement
    # APP-DESIGN and the bare prefix have the family's words. The generated code is ours, so: retry.
    'BUSINESS-KIT': _BUSINESS_KIT,
    'business-kit:': _BUSINESS_KIT,                    # every check of business_kit.check_kit, by the prefix
    'OWNER-ACCESS': _OWNER_ACCESS,
    'owner-access:': _OWNER_ACCESS,                    # every finding of owner_access.placement.check, by the prefix
    'APP-DESIGN': _APP_DESIGN,
    'gate-APP_DESIGN-': _APP_DESIGN,
    'gate-APP_DESIGN-APPD_TOKENS_DECORATIVE': _r(
        ('צבעי האפליקציה כתובים בנפרד בכל מקום במקום להישען על מערכת עיצוב אחת', 'שינוי צבע בהמשך ידרוש תיקון בעשרות מקומות'),
        ('ألوان التطبيق مكتوبة منفصلة في كل مكان بدل الاعتماد على نظام تصميم واحد', 'أي تغيير لاحق في اللون سيتطلب تعديلا في عشرات الأماكن'),
        ("The app's colours are written separately everywhere instead of relying on one design system", 'changing a colour later will need a fix in dozens of places')),
    'gate-APP_DESIGN-APPD_NO_CONTROL_STATES': _r(
        ('הכפתורים באפליקציה לא נראים אחרת כשמעבירים עליהם עכבר או כשהם כבויים', 'אנשים לא מבינים אם אפשר ללחוץ'),
        ('الأزرار في التطبيق لا تبدو مختلفة عند تمرير الفأرة أو عند تعطيلها', 'لا يفهم الناس إن كان بالإمكان الضغط'),
        ("The app's buttons look the same when hovered or disabled", 'people cannot tell whether they can press them')),
    'gate-APP_DESIGN-APPD_MOTION_UNGUARDED': _r(
        ('באפליקציה יש תנועה בלי אפשרות לכבות אותה', 'אנשים שמרגישים לא טוב מתנועה במסך לא יוכלו להשתמש בה בנוחות'),
        ('في التطبيق حركة دون إمكانية إيقافها', 'من يتضايقون من الحركة على الشاشة لن يستطيعوا استخدامه بارتياح'),
        ('The app has motion with no way to turn it off', 'people who are bothered by motion on screen will not be able to use it comfortably')),
    'gate-APP_DESIGN-APPD_TABLE_NOT_SCROLLABLE': _r(
        ('טבלה באפליקציה לא נגללת בטלפון', 'בטלפון כל הדף יזוז הצידה במקום הטבלה'),
        ('جدول في التطبيق لا يمكن تمريره على الهاتف', 'على الهاتف ستتحرك الصفحة كلها جانبا بدل الجدول'),
        ('A table in the app does not scroll on a phone', 'on a phone the whole page slides sideways instead of the table')),
    'gate-APP_DESIGN-APPD_NO_MAIN_LANDMARK': _r(
        ('במסך באפליקציה לא מסומן איפה התוכן הראשי', 'מי שמשתמש בקורא מסך לא יוכל לקפוץ אליו'),
        ('في شاشة التطبيق لا يوجد تحديد لمكان المحتوى الرئيسي', 'من يستخدم قارئ الشاشة لن يستطيع القفز إليه'),
        ('A screen of the app does not mark where its main content is', 'people using a screen reader cannot jump to it')),
    'gate-APP_DESIGN-APPD_FIELD_TYPE': _r(
        ('המקום להקלדת אימייל או טלפון באפליקציה מוגדר כהקלדה רגילה', 'בטלפון לא תיפתח המקלדת הנכונה והמילוי האוטומטי לא יעבוד'),
        ('مكان كتابة البريد الإلكتروني أو الهاتف في التطبيق معرّف ككتابة عادية', 'على الهاتف لن تظهر لوحة المفاتيح الصحيحة ولن يعمل الملء التلقائي'),
        ('The place to type an e-mail or phone number in the app is set up as ordinary typing', 'on a phone the right keyboard will not open and autofill will not work')),
    'gate-APP_DESIGN-APPD_FILE_TOO_LARGE': _r(
        ('אחד מהקבצים של האפליקציה גדול מדי', 'קובץ כזה קשה לבדוק ולתקן, ותיקונים בעתיד ייקרו יותר'),
        ('أحد ملفات التطبيق كبير جدا', 'ملف كهذا يصعب فحصه وإصلاحه وستكون الإصلاحات المستقبلية أغلى'),
        ("One of the app's files is too large", 'a file like that is hard to check and fix, and future fixes will cost more')),
    # ---- warehouse 148, FLOW (omni_prod/click_flow.py): every action of the page is clicked in a browser; the failure id
    # is ACCEPTANCE_PREFIX + its code. The generated page is ours, so: retry.
    'gate-FLOW-': _FLOW,
    'gate-FLOW-FLOW_DEAD_BUTTON': _r(
        ('לחצנו על כפתור בעמוד ושום דבר לא קרה', 'מי שילחץ עליו יחשוב שהאתר תקול ויעזוב'),
        ('ضغطنا على زر في الصفحة ولم يحدث أي شيء', 'من سيضغط عليه سيظن أن الموقع معطل ويغادر'),
        ('We pressed a button on the page and nothing happened', 'whoever presses it will think the site is broken and leave')),
    'gate-FLOW-FLOW_DEAD_LINK': _r(
        ('לחצנו על קישור בעמוד והוא לא לקח לשום מקום', 'מי שילחץ עליו יישאר באותו מקום בלי להבין למה'),
        ('ضغطنا على رابط في الصفحة ولم يأخذنا إلى أي مكان', 'من سيضغط عليه سيبقى في مكانه دون أن يفهم السبب'),
        ('We pressed a link on the page and it did not lead anywhere',
         'whoever presses it will stay where they are without knowing why')),
    'gate-FLOW-FLOW_ANCHOR_MISSING': _r(
        ('קישור בעמוד אמור להוביל לחלק מסוים בעמוד, והחלק הזה לא קיים או מוסתר', 'מי שילחץ עליו לא יגיע למה שחיפש'),
        ('رابط في الصفحة يجب أن يقود إلى جزء معين منها، وهذا الجزء غير موجود أو مخفي', 'من سيضغط عليه لن يصل إلى ما يبحث عنه'),
        ('A link on the page should lead to a part of the page, and that part does not exist or is hidden',
         'whoever presses it will not reach what they were looking for')),
    'gate-FLOW-FLOW_LINK_BROKEN': _r(
        ('קישור בעמוד פותח עמוד שלא קיים או שלא עובד', 'מי שילחץ עליו יראה הודעת שגיאה במקום האתר שלכם'),
        ('رابط في الصفحة يفتح صفحة غير موجودة أو لا تعمل', 'من سيضغط عليه سيرى رسالة خطأ بدلا من موقعكم'),
        ('A link on the page opens a page that does not exist or does not work',
         'whoever presses it will see a message that something went wrong, instead of your site')),
    'gate-FLOW-FLOW_FORM_NO_ACTION': _r(
        ('מילאנו טופס בעמוד ושלחנו אותו, ושום דבר לא קרה', 'לקוח שישאיר פרטים לא ידע אם הם הגיעו אליכם, ואתם לא תקבלו אותם'),
        ('ملأنا نموذجا في الصفحة وأرسلناه ولم يحدث أي شيء', 'الزبون الذي سيترك بياناته لن يعرف إن وصلت إليكم، ولن تتلقوها'),
        ('We filled in a form on the page and sent it, and nothing happened',
         'a customer who leaves details will not know they arrived, and you will not receive them')),
    'gate-FLOW-FLOW_MENU_DEAD': _r(
        ('כפתור התפריט בעמוד לא פותח שום תפריט', 'מי שנכנס מהטלפון לא יוכל להגיע לשאר חלקי האתר'),
        ('زر القائمة في الصفحة لا يفتح أي قائمة', 'من يدخل من الهاتف لن يتمكن من الوصول إلى باقي أجزاء الموقع'),
        ('The menu button on the page does not open any menu',
         'someone visiting from a phone will not be able to reach the rest of the site')),
    'gate-FLOW-FLOW_CONTACT_MISMATCH': _r(
        ('קישור להתקשרות, לוואטסאפ או למייל מוביל למספר או לכתובת שלא נתתם לנו', 'לקוחות יפנו למי שלא צריך, ולא אליכם'),
        ('رابط للاتصال أو للواتساب أو للبريد يقود إلى رقم أو عنوان لم تعطونا إياه', 'سيتواصل الزبائن مع شخص آخر وليس معكم'),
        ('A link to call, to WhatsApp or to e-mail leads to a number or an address you did not give us',
         'customers will reach someone else, not you')),
    'gate-FLOW-FLOW_CONTACT_MISSING': _r(
        ('נתתם מספר טלפון, וואטסאפ או כתובת מייל, ואין בעמוד קישור שמאפשר להשתמש בהם', 'לקוח שרוצה ליצור קשר יצטרך להעתיק את הפרטים בעצמו'),
        ('أعطيتمونا رقم هاتف أو واتساب أو عنوان بريد، ولا يوجد في الصفحة رابط يتيح استخدامه', 'الزبون الذي يريد التواصل سيضطر إلى نسخ البيانات بنفسه'),
        ('You gave us a phone number, WhatsApp or an e-mail address, and the page has no link that lets people use it',
         'a customer who wants to get in touch will have to copy the details by hand')),
    'gate-FLOW-FLOW_PAGE_ERROR': _r(
        ('בעמוד יש תקלה שמופיעה ברגע שהוא נפתח', 'חלקים בעמוד עלולים לא לעבוד, ומי שנכנס עלול לראות עמוד שבור'),
        ('في الصفحة خلل يظهر بمجرد فتحها', 'قد لا تعمل أجزاء من الصفحة، وقد يرى الزائر صفحة معطلة'),
        ('The page has a fault that appears the moment it opens', 'parts of the page may not work, and a visitor may see a broken page')),
    'gate-SITE_CLAIMS': _r(
        ('בעמוד נכתבה טענה כמו "הכי טוב" או "מספר 1" בלי שום עובדה מאחוריה',
         'טענה כזו פוגעת באמון, ולפעמים אסור לכתוב אותה'),
        ('كُتب في الصفحة ادعاء مثل "الأفضل" أو "رقم 1" بلا أي حقيقة تدعمه', 'ادعاء كهذا يضر بالثقة، وأحيانا يُمنع كتابته'),
        ('The page makes a claim like "the best" or "number 1" with no fact behind it',
         'a claim like that hurts trust, and sometimes it is not allowed')),
    'gate-SITE_PARITY': _r(
        ('העמוד שמוצג לאנשים שונה מהעמוד שהכנו', 'אנשים יראו משהו אחר ממה שאישרתם'),
        ('الصفحة التي تظهر للناس تختلف عن الصفحة التي أعددناها', 'سيرى الناس شيئا غير الذي وافقتم عليه'),
        ('The page people see is different from the page we prepared', 'people would see something other than what you approved')),
    'gate-SITE_LEGAL': _r(
        ('לאתר חסר עמוד המידע המשפטי והפרטיות, או שהוא לא כתוב כמו שצריך', 'אנשים לא יוכלו לדעת מה האתר אוסף עליהם ומי אחראי עליו'),
        ('تنقص الموقع صفحة المعلومات القانونية والخصوصية، أو أنها غير مكتوبة كما يجب', 'لن يستطيع الناس معرفة ما يجمعه الموقع عنهم ومن المسؤول عنه'),
        ('The site is missing its legal and privacy page, or the page is not written the way it should be',
         'people could not tell what the site collects about them or who is responsible for it'),
        next={'he': 'זו תקלה אצלנו והיא חוזרת בכל ניסיון. אנחנו מתקנים אותה בצד שלנו ואין צורך לשנות דבר בבקשה. כשהתיקון שלנו יעלה, "' + RETRY_BUTTON['he'] + '" יבנה את האתר.',
              'ar': 'هذا خلل من جهتنا ويتكرر في كل محاولة. نحن نصلحه من جانبنا ولا حاجة إلى تغيير أي شيء في الطلب. عندما يصل إصلاحنا، سيبني "' + RETRY_BUTTON['ar'] + '" الموقع.',
              'en': 'This is a fault on our side and it repeats on every try. We are fixing it on our side and nothing in your request needs to change. Once our fix is in, "' + RETRY_BUTTON['en'] + '" will build the site.'}),
    'window-': _r(
        ('חלון באתר לא עובד כמו שאישרתם', 'אנשים ייתקעו בו או יפספסו אותו'),
        ('نافذة في الموقع لا تعمل كما وافقتم', 'سيتعثر الناس فيها أو تفوتهم'),
        ('A window on the site does not work the way you approved', 'people will get stuck in it or miss it')),
    'window-:WINDOW_MISSING': _r(
        ('חלון שאישרתם, כמו הודעת עוגיות או סל קניות, לא מופיע באתר', 'אנשים לא יקבלו את מה שהחלון הזה נותן'),
        ('نافذة وافقتم عليها، مثل رسالة ملفات تعريف الارتباط أو سلة المشتريات، لا تظهر في الموقع',
         'لن يحصل الناس على ما تقدمه هذه النافذة'),
        ('A window you approved, like a cookie notice or a shopping cart, is not on the site',
         'people will not get what that window gives them')),
    'window-:WINDOW_RULE': _r(
        ('חלון באתר לא נסגר כמו שצריך או לא נוח לשימוש', 'אנשים ייתקעו בו ולא יגיעו לתוכן'),
        ('نافذة في الموقع لا تُغلق كما يجب أو غير مريحة للاستخدام', 'سيتعثر الناس فيها ولن يصلوا إلى المحتوى'),
        ('A window on the site does not close properly or is awkward to use', 'people will get stuck in it and not reach the content')),
    'window-:WINDOW_ORDER': _r(
        ('החלונות באתר מופיעים בסדר הלא נכון', 'למשל שאלת הגיל צריכה להופיע לפני הודעת העוגיות'),
        ('النوافذ في الموقع تظهر بترتيب خاطئ', 'مثلا سؤال العمر يجب أن يظهر قبل رسالة ملفات تعريف الارتباط'),
        ('The windows on the site appear in the wrong order', 'for example, the age question has to come before the cookie notice')),
    'window-:WINDOW_TWO_OPEN': _r(
        ('שני חלונות נפתחים יחד כשנכנסים לאתר', 'אנשים לא יודעים במה לטפל ראשון ועוזבים'),
        ('نافذتان تُفتحان معا عند دخول الموقع', 'لا يعرف الناس بأيهما يبدؤون فيغادرون'),
        ('Two windows open together when someone comes to the site', 'people do not know which to deal with first, and leave')),
    'window-:WINDOW_REJECTED': _r(
        ('באתר יש חלון שביקשתם לא לשים', 'זה לא מה שאישרתם'),
        ('في الموقع نافذة طلبتم عدم وضعها', 'هذا ليس ما وافقتم عليه'),
        ('The site has a window you asked us to leave out', 'that is not what you approved')),
    'asset-plan': _r(
        ('תמונה באתר לא נמצאת במקום שלה', 'למשל תמונת הצוות לא נמצאת בחלק שמספר עליכם'),
        ('صورة في الموقع ليست في مكانها', 'مثلا صورة الفريق ليست في القسم الذي يعرّف بكم'),
        ('A picture on the site is not in its place', 'for example, the team photo is not in the part about you')),
    'asset-marker': _r(
        ('תמונה באתר לא נטענת ומופיעה שבורה', 'אנשים רואים ריבוע ריק במקום תמונה'),
        ('صورة في الموقع لا تُحمَّل وتظهر معطوبة', 'يرى الناس مربعا فارغا بدل الصورة'),
        ('A picture on the site does not load and shows as broken', 'people see an empty box instead of a picture')),
    'generated-image': _r(
        ('תמונה שהכנו לאתר לא מופיעה בעמוד', 'העמוד נראה ריק בלעדיה'),
        ('صورة أعددناها للموقع لا تظهر في الصفحة', 'تبدو الصفحة فارغة بدونها'),
        ('A picture we made for the site is not on the page', 'the page looks empty without it')),
    'badge-table': _r(
        ('סמל קטן באתר מופיע על מנה שלא ביקשתם, או חסר על מנה שביקשתם', 'למשל סימון "ללא גלוטן" על טעם שמכיל גלוטן'),
        ('رمز صغير في الموقع يظهر على صنف لم تطلبوه، أو ينقص من صنف طلبتموه', 'مثلا علامة "بدون غلوتين" على نكهة تحتوي غلوتين'),
        ('A small badge on the site is on an item you did not ask for, or missing from one you did', 'for example a "gluten free" mark on a flavour that has gluten')),
    'platform-icon': _r(
        ('כפתור של שירות באתר (למשל וואטסאפ) לא מסומן כמו שצריך', 'מי שמשתמש בקורא מסך לא ידע לאן הוא מוביל'),
        ('زر خدمة في الموقع (مثل واتساب) غير موسوم كما يجب', 'من يستخدم قارئ الشاشة لن يعرف إلى أين يقود'),
        ('A service button on the site (for example WhatsApp) is not labelled properly', 'a screen-reader user will not know where it leads')),
    'uploaded-logo': _r(
        ('הלוגו ששלחתם לא מופיע באתר', 'אנשים לא יזהו שזה העסק שלכם'),
        ('الشعار الذي أرسلتموه لا يظهر في الموقع', 'لن يعرف الناس أن هذا عملكم'),
        ('The logo you sent is not on the site', 'people will not recognise it as your business')),
    'uploaded-main-image': _r(
        ('תמונה ששלחתם לא מופיעה באתר, או לא במקום שביקשתם', 'אנשים לא יראו את מה שרציתם להראות'),
        ('صورة أرسلتموها لا تظهر في الموقع، أو ليست في المكان الذي طلبتموه', 'لن يرى الناس ما أردتم أن تعرضوه'),
        ('A picture you sent is not on the site, or not where you asked', 'people will not see what you wanted to show')),
    # ---- what the worker's wrappers add to every spec
    'CUSTOMER-FACTS': _r(*_MISSING_FACT),
    'DESIGN-CONTRACT': _r(
        ('העיצוב יצא שונה מהסגנון שנקבע לאתר', 'האתר ייראה לא אחיד ולא מקצועי'),
        ('خرج التصميم مختلفا عن الأسلوب الذي حُدد للموقع', 'سيبدو الموقع غير متناسق وغير احترافي'),
        ('The design came out different from the style set for the site', 'the site will look uneven and unprofessional')),
    'CUSTOMER-PAGE-STRUCTURE': _r(
        ('מבנה העמוד שביקשתם לא נשמר', 'החלקים לא מופיעים בסדר שביקשתם'),
        ('لم يُحفظ ترتيب الصفحة الذي طلبتموه', 'الأقسام لا تظهر بالترتيب الذي طلبتموه'),
        ('The page layout you asked for was not kept', 'the parts do not appear in the order you asked for')),
    'PLATFORM-CHECKS': _r(
        ('האתר עוד לא עומד בכל מה שאנחנו דורשים מכל אתר', 'אנחנו לא מוסרים אתר עם בעיות שאנשים ירגישו'),
        ('الموقع لا يلبي بعد كل ما نطلبه من كل موقع', 'نحن لا نسلّم موقعا فيه مشاكل سيشعر بها الناس'),
        ('The site does not yet meet everything we require of every site',
         'we do not hand over a site with problems people will notice')),
    'accept-': _r(
        ('חלק מהאתר עוד לא עובד כמו שהבקשה אומרת', 'אנשים שינסו להשתמש בו לא יקבלו את מה שביקשתם'),
        ('جزء من الموقع لا يعمل بعد كما يقول الطلب', 'من يحاول استخدامه لن يحصل على ما طلبتموه'),
        ('Part of the site does not work yet the way the request says', 'people who try to use it will not get what you asked for')),
    'APPROVED-': _r(
        ('משהו שאישרתם שצריך לעבוד באתר עוד לא עובד', 'זה חלק ממה שסיכמנו, ואנחנו לא מוסרים בלעדיו'),
        ('شيء وافقتم على أنه يجب أن يعمل في الموقع لا يعمل بعد', 'هذا جزء مما اتفقنا عليه، ولا نسلّم بدونه'),
        ('Something you approved as working on the site does not work yet',
         'it is part of what we agreed, and we do not hand over without it')),
    'ROUND_unspecified': _r(
        ('הניסיון לבנות נעצר בלי להגיד למה', 'אנחנו עוד לא יודעים מה בדיוק לא עבד'),
        ('توقفت محاولة البناء دون أن تقول السبب', 'لا نعرف بعد ما الذي لم يعمل بالضبط'),
        ('The build attempt stopped without saying why', 'we do not know yet exactly what did not work')),
    # ---- the checks before and after the build
    'CONSISTENCY': _r(
        ('חלקים של האתר לא מתאימים זה לזה', 'האתר לא יעבוד כמו שצריך'),
        ('أجزاء من الموقع لا تتوافق مع بعضها', 'لن يعمل الموقع كما يجب'),
        ('Parts of the site do not fit together', 'the site will not work as it should')),
    'CONSISTENCY:syntax': _r(
        ('יש באתר טעות כתיבה שמונעת ממנו לעבוד', 'האתר לא ייפתח בכלל'),
        ('في الموقع خطأ كتابة يمنعه من العمل', 'لن يُفتح الموقع أبدا'),
        ('The site has a writing mistake that stops it from working', 'the site will not open at all')),
    'CONSISTENCY:imports': _r(
        ('חלק באתר מחפש רכיב שלא קיים', 'האתר לא ייפתח בכלל'),
        ('جزء من الموقع يبحث عن مكوّن غير موجود', 'لن يُفتح الموقع أبدا'),
        ('Part of the site looks for a piece that does not exist', 'the site will not open at all')),
    'CONSISTENCY:routes': _r(
        ('כפתור או טופס באתר שולח לכתובת שלא קיימת', 'אנשים ילחצו ולא יקרה כלום'),
        ('زر أو نموذج في الموقع يرسل إلى عنوان غير موجود', 'سيضغط الناس ولن يحدث شيء'),
        ('A button or a form on the site sends to an address that does not exist', 'people will tap it and nothing will happen')),
    'CONSISTENCY:static': _r(
        ('האתר מנסה לטעון תמונה או קובץ שלא קיימים', 'אנשים יראו חלקים שבורים'),
        ('الموقع يحاول تحميل صورة أو ملف غير موجود', 'سيرى الناس أجزاء معطوبة'),
        ('The site tries to load a picture or a file that does not exist', 'people will see broken parts')),
    'CONSISTENCY:manifest': _NO_START_FILE,
    'CONSISTENCY:offscreen': _r(
        ('חלק מוסתר בעמוד דוחף אותו הצידה, והעמוד נעשה רחב מהמסך', 'בטלפון העמוד נראה מוקטן, ואפשר לגלול אותו לצד'),
        ('جزء مخفي في الصفحة يدفعها إلى الجانب، فتصبح أعرض من الشاشة', 'على الهاتف تبدو الصفحة مصغّرة، ويمكن تمريرها جانبيا'),
        ('A hidden part of the page pushes it sideways, so the page is wider than the screen',
         'on a phone the page looks shrunk, and it can be scrolled sideways')),
    'CONSISTENCY:accessibility': _r(
        ('העמוד לא מסומן נכון לשפה ולכיוון שלו, או שתמונה בו בלי תיאור',
         'הטקסט עלול להופיע הפוך, ומי שלא רואה לא ידע מה יש בתמונה'),
        ('الصفحة غير معلّمة بشكل صحيح للغتها واتجاهها، أو فيها صورة بلا وصف',
         'قد يظهر النص معكوسا، ومن لا يرى لن يعرف ما في الصورة'),
        ('The page is not marked for its language and direction, or a picture on it has no description',
         'the text may show the wrong way round, and people who cannot see will not know what the picture shows')),
    'UNSUPPORTED_DEPENDENCY': _e(
        ('הבקשה צריכה משהו שאנחנו עוד לא יודעים לבנות', 'אם נבנה בלעדיו, האתר לא יעבוד כמו שביקשתם'),
        ('الطلب يحتاج شيئا لا نعرف بناءه بعد', 'إذا بنينا بدونه، فلن يعمل الموقع كما طلبتم'),
        ('The request needs something we cannot build yet', 'built without it, the site would not work the way you asked')),
    'PREVIEW': _r(
        ('האתר לא נפתח כשניסינו להציג אותו', 'אי אפשר להראות אותו לכם או לאנשים'),
        ('لم يُفتح الموقع عندما حاولنا عرضه', 'لا يمكن عرضه عليكم ولا على الناس'),
        ('The site did not open when we tried to show it', 'it cannot be shown to you or to anyone')),
    # rule 78 (Michael 2026-11-11): the site STARTED and served an empty page -- never "did not open". The build card
    # (app.js friendlyError, EMPTY_UI) says the same; review of bundle 2 on 2026-11-24 found the chat contradicting it.
    'PREVIEW:empty': _r(
        ('האתר שנבנה יצא ריק', 'אין בו עדיין מה להראות לכם או לאנשים'),
        ('الموقع الذي بُني خرج فارغاً', 'ليس فيه بعد ما يُعرض عليكم ولا على الناس'),
        ('The site that was built came out empty', 'there is nothing in it yet to show you or anyone')),
    'BEHAVIOR': _r(
        ('משהו שביקשתם לא עבד כשניסינו אותו כמו מבקר באתר', 'אנשים שינסו את אותו דבר ייתקעו'),
        ('شيء طلبتموه لم يعمل عندما جرّبناه كزائر للموقع', 'من يجرّب الشيء نفسه سيتعثر'),
        ('Something you asked for did not work when we tried it as a visitor', 'people who try the same will get stuck')),
    'BROWSER': _r(
        ('האתר לא התנהג כמו שצריך כשהשתמשנו בו כמו מבקר', 'אנשים ייתקעו באמצע'),
        ('لم يتصرف الموقع كما يجب عندما استخدمناه كزائر', 'سيتعثر الناس في المنتصف'),
        ('The site did not behave right when we used it as a visitor', 'people will get stuck partway')),
    'BROWSER:dead_form': _r(
        ('טופס באתר לא עשה כלום כשמילאנו ושלחנו אותו', 'אנשים לא יוכלו להשאיר לכם פרטים'),
        ('نموذج في الموقع لم يفعل شيئا عندما ملأناه وأرسلناه', 'لن يتمكن الناس من ترك تفاصيلهم لكم'),
        ('A form on the site did nothing when we filled it in and sent it', 'people will not be able to leave you their details')),
    'BROWSER:feedback_disappears': _r(
        ('אחרי שליחה שנייה של טופס לא הופיעה שום הודעה', 'אנשים לא יודעים אם הפרטים שלהם נשלחו'),
        ('بعد إرسال النموذج مرة ثانية لم تظهر أي رسالة', 'لا يعرف الناس إن كانت تفاصيلهم قد أُرسلت'),
        ('After a form was sent a second time, no message appeared', 'people cannot tell whether their details were sent')),
    'BROWSER:page_error': _r(
        ('העמוד נתקע בגלל תקלה כשפתחנו אותו', 'חלק מהכפתורים לא יעבדו לאנשים'),
        ('تعطلت الصفحة بسبب خلل عندما فتحناها', 'بعض الأزرار لن تعمل عند الناس'),
        ('The page broke down when we opened it', 'some buttons will not work for people')),
    'BROWSER:server_error': _r(
        ('האתר לא ענה כמו שצריך כשמילאנו בו פרטים', 'אנשים שישאירו פרטים יקבלו הודעת תקלה'),
        ('لم يستجب الموقع كما يجب عندما ملأنا فيه تفاصيل', 'من يترك تفاصيله سيتلقى رسالة خلل'),
        ('The site did not answer properly when we filled in details', 'people who leave their details will see a failure message')),
    'VISUAL': _r(
        ('העמוד נראה שבור על מסך של טלפון או מחשב', 'למשל טקסט חתוך, כפתורים זה על זה או תמונה שלא נטענת'),
        ('تبدو الصفحة معطوبة على شاشة هاتف أو حاسوب', 'مثلا نص مقطوع أو أزرار فوق بعضها أو صورة لا تُحمَّل'),
        ('The page looks broken on a phone or computer screen',
         'for example, cut-off text, buttons on top of each other, or a picture that does not load')),
    'AUTH_FORM': _SIGN_IN,
    'AUTHFORM': _SIGN_IN,
    'REVIEW': _r(
        ('בעמוד יש משהו שלא מתאים למה שביקשתם', 'אנחנו לא מוסרים אתר שאומר משהו שלא אמרתם'),
        ('في الصفحة شيء لا يطابق ما طلبتموه', 'نحن لا نسلّم موقعا يقول شيئا لم تقولوه'),
        ('Something on the page does not match what you asked for', 'we do not hand over a site that says something you did not say')),
    'REVIEW:missing_facts': _r(*_MISSING_FACT),
    'REVIEW:invented_contact': _r(
        ('בעמוד הופיעו פרטי קשר שלא נתתם', 'אנשים עלולים להתקשר למספר שהוא לא שלכם'),
        ('ظهرت في الصفحة تفاصيل تواصل لم تعطوها', 'قد يتصل الناس برقم ليس لكم'),
        ('The page shows contact details you did not give', 'people might call a number that is not yours')),
    'REVIEW:invented_hours': _r(
        ('בעמוד הופיעו שעות פתיחה שלא נתתם', 'אנשים עלולים להגיע כשאתם סגורים'),
        ('ظهرت في الصفحة ساعات عمل لم تعطوها', 'قد يأتي الناس وأنتم مغلقون'),
        ('The page shows opening hours you did not give', 'people might come when you are closed')),
    'REVIEW:contradicted_hours': _r(
        ('שעות הפתיחה בעמוד שונות ממה שכתבתם', 'אנשים עלולים להגיע כשאתם סגורים'),
        ('ساعات العمل في الصفحة تختلف عما كتبتموه', 'قد يأتي الناس وأنتم مغلقون'),
        ('The opening hours on the page differ from what you wrote', 'people might come when you are closed')),
    'REVIEW:invented_counts': _r(
        ('בעמוד הופיעו מספרים של ביקורות או דירוג שלא נתתם', 'מספרים מומצאים פוגעים באמון, ולפעמים אסור לכתוב אותם'),
        ('ظهرت في الصفحة أعداد مراجعات أو تقييم لم تعطوها', 'الأرقام المختلقة تضر بالثقة، وأحيانا يُمنع كتابتها'),
        ('The page shows review or rating numbers you did not give', 'made-up numbers hurt trust, and sometimes they are not allowed')),
    'REVIEW:invented_testimonials': _r(
        ('בעמוד הופיעו המלצות של לקוחות שלא נתתם', 'המלצות מומצאות פוגעות באמון, ולפעמים אסור לפרסם אותן'),
        ('ظهرت في الصفحة توصيات زبائن لم تعطوها', 'التوصيات المختلقة تضر بالثقة، وأحيانا يُمنع نشرها'),
        ('The page shows customer recommendations you did not give',
         'made-up recommendations hurt trust, and sometimes they are not allowed')),
    'REVIEW:placeholder': _r(
        ('נשאר בעמוד טקסט זמני', 'אנשים יחשבו שהאתר לא גמור'),
        ('بقي في الصفحة نص مؤقت', 'سيظن الناس أن الموقع غير مكتمل'),
        ('Temporary text was left on the page', 'people will think the site is unfinished')),
    'QUALITY': _r(
        ('האתר עוד לא מספיק טוב כדי שנמסור אותו לכם', 'אנחנו לא מוסרים אתר שחסרים בו חלקים חשובים'),
        ('الموقع ليس جيدا بما يكفي بعد لنسلّمه لكم', 'نحن لا نسلّم موقعا تنقصه أجزاء مهمة'),
        ('The site is not good enough yet for us to hand it over', 'we do not hand over a site that is missing important parts')),
    'DESIGN': _r(
        ('העיצוב עוד לא מספיק טוב', 'אתר שנראה חובבני מבריח לקוחות'),
        ('التصميم ليس جيدا بما يكفي بعد', 'الموقع الذي يبدو هاويا يُبعد الزبائن'),
        ('The design is not good enough yet', 'a site that looks amateurish drives customers away')),
    # ---- a post-build stage that did not judge (owners.LAYER_SUFFIXES): the check, not the site
    'LAYER_EXCEPTION': _r(
        ('לא הצלחנו לסיים לבדוק את האתר', _UNCHECKED_WHY[0]),
        ('لم نتمكن من إنهاء فحص الموقع', _UNCHECKED_WHY[1]),
        ('We could not finish checking the site', _UNCHECKED_WHY[2])),
    'LAYER_unspecified': _r(
        ('אחד הניסיונות שלנו על האתר נגמר בלי תשובה', _UNCHECKED_WHY[0]),
        ('إحدى تجاربنا على الموقع انتهت بلا جواب', _UNCHECKED_WHY[1]),
        ('One of our tries on the site ended without an answer', _UNCHECKED_WHY[2])),
    'LAYER_contradictory': _r(
        ('קיבלנו תשובות סותרות כשניסינו את האתר', _UNCHECKED_WHY[0]),
        ('حصلنا على أجوبة متناقضة عندما جرّبنا الموقع', _UNCHECKED_WHY[1]),
        ('We got answers that contradict each other when we tried the site', _UNCHECKED_WHY[2])),
    'LAYER_NO_CHECKS': _r(
        ('לא היה בעמוד שום דבר שאפשר לנסות', _UNCHECKED_WHY[0]),
        ('لم يكن في الصفحة أي شيء يمكن تجربته', _UNCHECKED_WHY[1]),
        ('There was nothing on the page we could try', _UNCHECKED_WHY[2])),
    'LAYER_UNVERIFIED': _r(
        ('לא הצלחנו לנסות את האתר כמו מבקר', _UNCHECKED_WHY[0]),
        ('لم نتمكن من تجربة الموقع كزائر', _UNCHECKED_WHY[1]),
        ('We could not try the site as a visitor', _UNCHECKED_WHY[2])),
    # ---- the product's own acceptance criteria (spec ids), by the sandbox's message type (failure_taxonomy)
    'SANDBOX:build_command_failed': _NOT_BUILT,
    'SANDBOX:remote_build_failed': _NOT_BUILT,
    'SANDBOX:verification_failed': _PART_FAILED,
    'SANDBOX:remote_verification_failed': _PART_FAILED,
    'SANDBOX:invalid_omni_project_json': _NO_START_FILE,
    'SANDBOX:no_verification_command_covers_this_acceptance_criterion': _r(
        ('לא הספקנו לנסות חלק ממה שביקשתם', 'אנחנו לא מוסרים משהו שלא ניסינו'),
        ('لم نتمكن من تجربة جزء مما طلبتموه', 'نحن لا نسلّم شيئا لم نجرّبه'),
        ('We did not get to try part of what you asked for', 'we do not hand over something we have not tried')),
    # ---- a fact only the customer can give (fact_canon._NEEDS): the owner's example, word for word
    'needs:phone': _e(
        ('חסר מספר טלפון', 'בלי זה אנשים לא יכולים להתקשר אליכם'),
        ('ينقص رقم الهاتف', 'بدون ذلك لا يستطيع الناس الاتصال بكم'),
        ('The phone number is missing', 'without it, people cannot call you'),
        next={'he': 'כתבו את המספר בבקשה: לחצו על "' + EDIT_BUTTON['he'] + '".',
              'ar': 'أضيفوا الرقم إلى الطلب: اضغطوا على "' + EDIT_BUTTON['ar'] + '".',
              'en': 'Add the number to the request: press "' + EDIT_BUTTON['en'] + '".'}),
    'needs:hours': _e(
        ('חסרות שעות הפתיחה', 'בלי זה אנשים לא יודעים מתי אפשר להגיע'),
        ('تنقص ساعات العمل', 'بدون ذلك لا يعرف الناس متى يمكنهم المجيء'),
        ('The opening hours are missing', 'without them, people do not know when they can come'),
        next={'he': 'כתבו את שעות הפתיחה בבקשה: לחצו על "' + EDIT_BUTTON['he'] + '".',
              'ar': 'أضيفوا ساعات العمل إلى الطلب: اضغطوا على "' + EDIT_BUTTON['ar'] + '".',
              'en': 'Add the opening hours to the request: press "' + EDIT_BUTTON['en'] + '".'}),
}

# The engine's own notes to its repairer (autonomous_core, plan_floor): no defect of the site, nothing to tell a
# customer. Each one is 'advisory' in site_content/owners.OWNER (tests/test_gate_words.py holds the two together).
NOT_A_FINDING = {
    'ALSO_FAILING': 'a summary line listing the other failures',
    'NO_PROGRESS': 'a note that a repair changed nothing',
    'TEST_EDIT_REVERTED': 'a note that a repair edit to a test was undone',
    'REPAIR_REGRESSION': 'a note that a repair made things worse',
    'REPAIR_PLAN_WEAKENED': 'a note that a repair plan dropped a requirement',
    'GAME-PICTURE': 'what the picture reviewer saw in a game that passed every check, sent to its repairer (game_free/picture_returns.py): never a failed check',
    'GAME-DRAWN': 'a world or a character a game with pictures still draws with code, sent to its repairer after every check passed (game_free/drawn_return.py): never a failed check',
    'GAME-SIZE': 'the size of the hero on a phone, in a game that passed every check, sent to its repairer (game_free/size_return.py): never a failed check',
    'GAME-BUTTONS': 'a fault of the action buttons of a game that passed every check, sent to its repairer (game_free/buttons.py): never a failed check',
    'TOOLS_SECURITY_SCAN': 'told to the code writer inside its own loop (codegen_tools); the job reports its scan itself',
}
PREFIXES = ('accept-', 'APPROVED-', 'window-')
PREFIXES += ('business-kit:', 'owner-access:')
LAYER_SUFFIXES = ('_EXCEPTION', '_unspecified', '_contradictory', '_NO_CHECKS', '_UNVERIFIED')
# The message markers of the kinds whose code has no code token in the message. Each marker is the producer's own
# text (browser_probe.PROBE; skills_runtime / owners.REVIEW_RULES); tests/test_gate_words.py reads them there.
BROWSER_KINDS = (('dead_form', 'submitting it sent no request and changed nothing'),
                 ('feedback_disappears', 'the second successful submit showed no message'),
                 ('page_error', 'uncaught JavaScript error'),
                 ('server_error', 'server error during the browser flow'))
# PREVIEW: the same markers as worker_tasks._EMPTY_UI (the site started, the page it served was empty)
PREVIEW_KINDS = (('empty', 'returned a placeholder page'),
                 ('empty', 'did not return an HTML page'))
REVIEW_KINDS = (('missing_facts', 'facts the customer gave are missing from the page'),
                ('invented_contact', 'contact details not in the approved request (invented)'),
                ('invented_hours', 'opening hours the customer never gave (invented)'),
                ('contradicted_hours', 'opening hours contradict what the customer wrote'),
                ('invented_counts', 'review/rating counts not in the approved request'),
                ('invented_testimonials', 'testimonials with no source in the approved request'),
                ('placeholder', 'placeholder text in the product'))
_CONSISTENCY = re.compile(r'^consistency \(([a-z_]+)\):')
_CODE_COLON = re.compile(r'^([A-Z][A-Z0-9_]+):')           # runtime_load, window_catalog: "<CODE>: ..."
_CODE_PAREN = re.compile(r'^([A-Z][A-Z0-9_]+) \(')         # game_runtime: "<CODE> (<viewport>): ..."
_MISSING = re.compile(r'missing from the customer: ([a-z_, ]+)')
MAX_SHOWN = 3


def _kind(aid: str, msg: str) -> tuple[str, str] | None:
    """(family, kind) of a finding whose check has a closed list of kinds, or None when the message names none."""
    m = None
    if aid == 'CONSISTENCY':
        m = _CONSISTENCY.match(msg)
    elif aid in ('gate-G8-runtime-load',) or aid.startswith('window-'):
        m = _CODE_COLON.match(msg)
    elif aid == 'gate-GAME-runtime':
        m = _CODE_PAREN.match(msg)
    elif aid == 'gate-RTL-verify':                    # warehouse 150: "<CODE>: <what was measured>. <fix>"
        m = _CODE_COLON.match(msg)
    elif aid in ('BROWSER', 'REVIEW', 'PREVIEW'):
        kinds = {'BROWSER': BROWSER_KINDS, 'REVIEW': REVIEW_KINDS, 'PREVIEW': PREVIEW_KINDS}[aid]
        for kind, marker in kinds:
            if marker in msg:
                return aid, kind
        return None                  # a finding with no known marker: the check's own words are true for all of them
    if m is None:
        return None
    return ('window-' if aid.startswith('window-') else aid), m.group(1)


def key_of(acceptance_id, message='') -> str | None:
    """The WORDS key of one failed check, or None for an engine note (NOT_A_FINDING). Raises NoWords when the
    platform has no customer words for it -- an id, or a kind its check names, that WORDS does not hold."""
    from .failure_taxonomy import failure_type
    aid, msg = str(acceptance_id or ''), str(message or '')
    if aid in NOT_A_FINDING:
        return None
    kind = _kind(aid, msg)
    if kind is not None:
        key = f'{kind[0]}:{kind[1]}'
        if key not in WORDS:
            raise NoWords(f'no customer words for the kind {key!r} (omni_prod/gate_words.WORDS)')
        return key
    if aid in WORDS:
        return aid
    if aid == 'RESUME_UNVERIFIED':         # the chain could not be run again on a continued build (autonomous_core): no stage of its own, the same words
        return 'LAYER_UNVERIFIED'
    for suffix in LAYER_SUFFIXES:
        if aid.endswith(suffix) and aid[:-len(suffix)] in WORDS:
            return 'LAYER' + suffix
    sandbox = 'SANDBOX:' + failure_type(msg, aid)
    if sandbox in WORDS:
        return sandbox
    for prefix in PREFIXES:
        if aid.startswith(prefix):
            return prefix
    raise NoWords(f'no customer words for the check {aid!r} ({msg[:80]!r}) (omni_prod/gate_words.WORDS)')


def words(key: str, lang: str) -> dict:
    """{'what', 'why', 'next', 'action'} of one key in one language. An unknown key, language or action raises."""
    if lang not in LANGS:
        raise ValueError(f'gate_words: no language {lang!r}; one of {LANGS}')
    if key not in WORDS:
        raise NoWords(f'no customer words for {key!r} (omni_prod/gate_words.WORDS)')
    entry = WORDS[key]
    if entry.action not in ACTIONS:
        raise ValueError(f'gate_words: {key!r} has the action {entry.action!r}; one of {ACTIONS}')
    what, why = getattr(entry, lang)
    nxt = entry.next.get(lang) if entry.next is not None else NEXT[lang][entry.action]
    if not nxt:                      # D3 (review 2026-11-22): a next action of its own, missing in this language
        raise NoWords(f'no next action in {lang!r} for {key!r} (omni_prod/gate_words.WORDS)')
    return {'what': what, 'why': why, 'next': nxt, 'action': entry.action}


def findings(failures, *, error_code=None, error_message=None) -> list[str]:
    """The keys of what stopped a build, each once, in the order the customer reads them: what only the customer can
    change first. A build that waits for a fact from the customer is said by that fact alone (fact_canon); with no
    fact named, [] (the announcement's own sentence asks for the detail). Raises NoWords (see key_of) for the first
    finding with no words; `collect` says the worded ones and lists the rest."""
    keys, unworded = collect(failures, error_code=error_code, error_message=error_message)
    if unworded:
        raise NoWords(unworded[0])
    return keys


def collect(failures, *, error_code=None, error_message=None) -> tuple[list[str], list[str]]:
    """(keys, unworded): the keys of `findings`, and one NoWords reason per finding that has no words. A finding with
    no words is listed, never guessed, and never takes the worded ones down with it (D1, review 2026-11-22: one new
    check with no words used to leave the customer with the general sentence alone)."""
    keys: list[str] = []
    unworded: list[str] = []
    if error_code == 'needs_customer_input':
        m = _MISSING.search(str(error_message or ''))
        for name in (m.group(1).split(',') if m else ()):
            name = name.strip()
            if not name:
                continue
            if 'needs:' + name not in WORDS:
                unworded.append(f'no customer words for the missing fact {name!r} (omni_prod/gate_words.WORDS)')
            elif 'needs:' + name not in keys:
                keys.append('needs:' + name)
        return keys, unworded
    for f in failures or ():
        if not isinstance(f, dict):
            continue
        try:
            key = key_of(f.get('acceptance_id'), f.get('message'))
        except NoWords as exc:
            unworded.append(str(exc))
            continue
        if key is not None and key not in keys:
            keys.append(key)
    return sorted(keys, key=lambda k: WORDS[k].action != 'edit'), unworded      # stable: the checks' order otherwise


def verification_failures(evidence) -> list:
    """The failed checks a build's evidence carries (worker_tasks: evidence.gates.verification.failures)."""
    gates = evidence.get('gates') if isinstance(evidence, dict) else None
    verification = gates.get('verification') if isinstance(gates, dict) else None
    failures = verification.get('failures') if isinstance(verification, dict) else None
    return failures if isinstance(failures, list) else []
