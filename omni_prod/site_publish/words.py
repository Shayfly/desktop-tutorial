"""The customer's sentences (spec section 2.2), Hebrew, English and Arabic. A failure always carries a sentence that says what
is true and what to do; a code is never shown. Hebrew and Arabic are plural or neutral, never gendered. The banned words of the
spec (deploy, server, domain, DNS, hosting, version, build, URL, link, and their Hebrew and Arabic) appear in none of them
(tests/test_site_publish.py). A sentence that names the file or reference at fault carries `{what}`; `say(code, lang, what=...)`
fills it (always with the real one, never a blank: a code that needs it is given it by the caller)."""
from __future__ import annotations

LANGS = ('he', 'en', 'ar')

WORDS = {
    # success and state
    'published': ('האתר באוויר. זו הכתובת שלו:', 'Your site is live. This is its address:',
                  'موقعكم على الإنترنت الآن. هذا هو عنوانه:'),
    'unpublished': ('האתר ירד מהאוויר. הכתובת שמורה לכם.', 'The site is down. The address is kept for you.',
                    'تم إيقاف الموقع. العنوان محفوظ لكم.'),
    'not_live': ('האתר עוד לא באוויר.', 'The site is not live yet.', 'الموقع ليس على الإنترنت بعد.'),
    'project_gone': ('הפרויקט הזה נמחק, ולכן האתר שלו כבר לא באוויר.',
                     'This project was deleted, so its site is no longer live.',
                     'تم حذف هذا المشروع، لذلك لم يعد موقعه على الإنترنت.'),
    'project_archived': ('הפרויקט הזה בארכיון. מחזירים אותו מהארכיון כדי לשנות את האתר שלו.',
                         'This project is archived. Restore it from the archive to change its site.',
                         'هذا المشروع في الأرشيف. أعيدوه من الأرشيف لتغيير موقعه.'),
    # failures of the publish itself
    'failed_nothing_live': ('הפרסום לא הצליח ושום דבר לא עלה לאוויר. אפשר לנסות שוב.',
                            'Publishing did not work and nothing went live. You can try again.',
                            'لم ينجح النشر ولم يظهر أي شيء على الإنترنت. يمكنكم المحاولة مرة أخرى.'),
    'failed_site_kept': ('הפרסום לא הצליח. האתר שהיה באוויר נשאר בדיוק כמו שהיה. אפשר לנסות שוב.',
                         'Publishing did not work. The site that was live is exactly as it was. You can try again.',
                         'لم ينجح النشر. الموقع الذي كان منشوراً بقي كما كان تماماً. يمكنكم المحاولة مرة أخرى.'),
    'busy': ('פרסום קודם של האתר עוד נמשך. אפשר לנסות שוב בעוד רגע.',
             'An earlier publish of this site is still running. You can try again in a moment.',
             'عملية نشر سابقة لهذا الموقع ما زالت جارية. يمكنكم المحاولة بعد قليل.'),
    'request_invalid': ('הבקשה לא הובנה. אפשר לנסות שוב.', 'That request could not be understood. You can try again.',
                        'تعذّر فهم الطلب. يمكنكم المحاولة مرة أخرى.'),
    # not ready
    'not_ready': ('אי אפשר לפרסם עדיין. צריך לתקן:', 'It cannot be published yet. This needs fixing:',
                  'لا يمكن النشر بعد. هناك ما يجب إصلاحه:'),
    'not_approved': ('אי אפשר לפרסם עדיין. האתר צריך לעבור את הבדיקות לפני הפרסום. אפשר להמשיך לעבוד ולראות אותו כאן.',
                     'It cannot be published yet. The site has to pass its checks first. You can keep working and see it here.',
                     'لا يمكن النشر بعد. يجب أن يجتاز الموقع الفحوصات قبل النشر. يمكنكم متابعة العمل ومشاهدته هنا.'),
    'secrets': ('בעמוד יש סיסמה או מפתח סודי. מסירים אותו ומפרסמים שוב.',
                'The page contains a password or a secret key. Remove it and publish again.',
                'تحتوي الصفحة على كلمة مرور أو مفتاح سري. أزيلوه وانشروا من جديد.'),
    'not_configured': ('פרסום האתר עוד לא פעיל. אפשר להמשיך לעבוד ולראות את האתר כאן.',
                       'Publishing is not switched on yet. You can keep working and see the site here.',
                       'النشر غير مفعّل بعد. يمكنكم متابعة العمل ومشاهدة الموقع هنا.'),
    'suspended': ('האתר הושעה ואי אפשר לפרסם אותו כרגע. אפשר לפנות אלינו.',
                  'The site was suspended and cannot be published right now. Please contact us.',
                  'تم تعليق الموقع ولا يمكن نشره حالياً. يرجى التواصل معنا.'),
    # why a page cannot be published as a document (snapshot.Ineligible codes: one sentence each, what is true)
    'not_a_content_site': ('באתר הזה יש חלקים שצריכים תוכנה שפועלת ברקע, ולכן עוד אי אפשר לפרסם אותו. '
                           'אפשר להמשיך לעבוד עליו ולראות אותו כאן.',
                           'This site has parts that need a program running behind it, so it cannot be published yet. '
                           'You can keep working on it and see it here.',
                           'يحتوي هذا الموقع على أجزاء تحتاج إلى برنامج يعمل في الخلفية، لذلك لا يمكن نشره بعد. '
                           'يمكنكم متابعة العمل عليه ومشاهدته هنا.'),
    'form_to_own_address': ('בעמוד {what} יש טופס ששומר פרטים של מבקרים. אתר כזה עוד אי אפשר לפרסם. '
                            'אפשר להסיר את הטופס ולפרסם שוב, או להמשיך לעבוד ולראות את האתר כאן.',
                            "The page {what} has a form that keeps visitors' details. A site like that cannot be published "
                            'yet. You can remove the form and publish again, or keep working and see the site here.',
                            'تحتوي الصفحة {what} على نموذج يحتفظ ببيانات الزوار. لا يمكن نشر موقع كهذا بعد. '
                            'يمكنكم إزالة النموذج والنشر من جديد، أو متابعة العمل ومشاهدة الموقع هنا.'),
    'page_sends_data': ('בעמוד {what} יש קוד ששולח מידע החוצה בזמן שמבקר גולש. אתר כזה עוד אי אפשר לפרסם. '
                        'מסירים את הקוד ומפרסמים שוב.',
                        'The page {what} has code that sends information out while someone is visiting. A site like that '
                        'cannot be published yet. Remove that code and publish again.',
                        'تحتوي الصفحة {what} على شيفرة ترسل معلومات إلى الخارج أثناء الزيارة. لا يمكن نشر موقع كهذا بعد. '
                        'أزيلوا هذه الشيفرة وانشروا من جديد.'),
    'dangling_reference': ('באתר יש הפניה אל {what}, אבל הקובץ הזה לא נמצא באתר. מוסיפים אותו או מסירים את ההפניה, '
                           'ומפרסמים שוב.',
                           'The site refers to {what}, but that file is not in the site. Add it or remove the reference, '
                           'then publish again.',
                           'يشير الموقع إلى {what}، لكن هذا الملف غير موجود في الموقع. أضيفوه أو أزيلوا الإشارة إليه، '
                           'ثم انشروا من جديد.'),
    'unserved_file_type': ('הקובץ {what} הוא מסוג שעוד אי אפשר לפרסם. כרגע אפשר לפרסם עמודים, עיצוב, טקסט ותמונות מסוג SVG. '
                           'מסירים את הקובץ ומפרסמים שוב.',
                           'The file {what} is of a type that cannot be published yet. For now pages, styling, text and SVG '
                           'images can be published. Remove the file and publish again.',
                           'الملف {what} من نوع لا يمكن نشره بعد. يمكن حالياً نشر الصفحات والتنسيق والنصوص وصور SVG. '
                           'أزيلوا الملف وانشروا من جديد.'),
    'unsafe_path': ('שם הקובץ {what} לא מתאים לפרסום (הוא מתחיל בנקודה או יוצא מהתיקייה של האתר). משנים את השם '
                    'ומפרסמים שוב.',
                    'The file name {what} is not suitable for publishing (it starts with a dot or steps out of the '
                    "site's folder). Rename it and publish again.",
                    'اسم الملف {what} غير مناسب للنشر (يبدأ بنقطة أو يخرج من مجلد الموقع). غيّروا الاسم وانشروا من جديد.'),
    'too_many_files': ('באתר יותר מדי קבצים. אפשר לפרסם עד {what} קבצים. מצמצמים ומפרסמים שוב.',
                       'The site has too many files. Up to {what} files can be published. Reduce them and publish again.',
                       'عدد ملفات الموقع كبير جداً. يمكن نشر حتى {what} ملفاً. قلّلوها وانشروا من جديد.'),
    'too_large': ('האתר גדול מדי. אפשר לפרסם עד {what} מגה-בייט. מקטינים (למשל תמונות כבדות) ומפרסמים שוב.',
                  'The site is too large. Up to {what} megabytes can be published. Make it smaller (heavy images, for '
                  'example) and publish again.',
                  'حجم الموقع كبير جداً. يمكن نشر حتى {what} ميغابايت. صغّروه (مثلاً الصور الثقيلة) وانشروا من جديد.'),
    'no_page': ('באתר אין עמוד ראשי, ולכן אין מה לפרסם. מוסיפים עמוד ראשי ומפרסמים שוב.',
                'The site has no main page, so there is nothing to publish. Add a main page and publish again.',
                'لا توجد في الموقع صفحة رئيسية، لذلك لا يوجد ما يمكن نشره. أضيفوا صفحة رئيسية وانشروا من جديد.'),
    'unreadable_page': ('אי אפשר לקרוא את הקובץ {what}. מתקנים אותו ומפרסמים שוב.',
                        'The file {what} cannot be read. Fix it and publish again.',
                        'تعذّرت قراءة الملف {what}. أصلحوه وانشروا من جديد.'),
    # the address
    'name_required': ('צריך לבחור כתובת לאתר. בכתובת אפשר להשתמש באותיות באנגלית, בספרות ובמקף.',
                      'Please choose an address for the site. An address can use English letters, digits and a hyphen.',
                      'اختاروا عنواناً للموقع. يمكن استخدام أحرف إنجليزية وأرقام وشرطة.'),
    'name_taken': ('הכתובת הזאת תפוסה. הכתובת הפנויה הקרובה:', 'That address is taken. The closest free one:',
                   'هذا العنوان مستخدم. أقرب عنوان متاح:'),
    'name_taken_none': ('הכתובת הזאת תפוסה. אפשר לבחור כתובת אחרת.', 'That address is taken. Please choose another one.',
                        'هذا العنوان مستخدم. يمكنكم اختيار عنوان آخر.'),
    'name_not_allowed': ('בכתובת אפשר להשתמש באותיות באנגלית, בספרות ובמקף.',
                         'An address can use English letters, digits and a hyphen.',
                         'يمكن في العنوان استخدام أحرف إنجليزية وأرقام وشرطة.'),
    'name_reserved': ('הכתובת הזאת שמורה ואי אפשר להשתמש בה. אפשר לבחור כתובת אחרת.',
                      'That address is reserved and cannot be used. Please choose another one.',
                      'هذا العنوان محجوز ولا يمكن استخدامه. يمكنكم اختيار عنوان آخر.'),
    'name_locked': ('הכתובת של האתר כבר נקבעה ואי אפשר להחליף אותה.',
                    'The address of the site is already set and cannot be changed.',
                    'تم تحديد عنوان الموقع ولا يمكن تغييره.'),
    # what a visitor reads
    'visitor_down': ('האתר הזה לא זמין כרגע.', 'This site is not available right now.', 'هذا الموقع غير متاح حالياً.'),
    'visitor_unknown': ('אין אתר בכתובת הזאת.', 'There is no site at this address.', 'لا يوجد موقع في هذا العنوان.'),
    'visitor_gone': ('האתר הזה הוסר ואינו זמין יותר.', 'This site has been removed and is no longer available.',
                     'تمت إزالة هذا الموقع ولم يعد متاحاً.'),
    'visitor_broken': ('האתר הזה לא זמין כרגע. נסו שוב בעוד רגע.',
                       'This site is not available right now. Please try again in a moment.',
                       'هذا الموقع غير متاح حالياً. حاولوا مرة أخرى بعد قليل.'),
}

# the codes of snapshot.Ineligible: each has its own sentence (tests/test_site_publish.py holds the two together)
INELIGIBLE = ('not_a_content_site', 'form_to_own_address', 'page_sends_data', 'dangling_reference', 'unserved_file_type',
              'unsafe_path', 'too_many_files', 'too_large', 'no_page', 'unreadable_page')


def say(code: str, lang: str = 'he', *, what: str = '') -> str:
    if lang not in LANGS:
        raise ValueError(f'unknown language {lang!r}')
    text = WORDS[code][LANGS.index(lang)]
    if '{what}' not in text:
        return text
    if not what:
        raise ValueError(f'the sentence {code!r} names the file at fault: pass what=')
    shown = what if lang == 'en' else f'⁦{what}⁩'       # a file name inside a right-to-left sentence stays whole
    return text.replace('{what}', shown)


def both(code: str, what: str = '') -> dict:
    """{'message': Hebrew, 'message_en': English, 'message_ar': Arabic} for a response body."""
    return {'message': say(code, 'he', what=what), 'message_en': say(code, 'en', what=what),
            'message_ar': say(code, 'ar', what=what)}
