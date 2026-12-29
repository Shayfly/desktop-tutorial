"""What the check of who reads visitors' records found, in the owner's words (design section 15, review M4): what was tried,
what held, what was found open and what was not checked. It is a test of one running copy, never a proof of privacy."""
from __future__ import annotations

_CHECKS = {   # check -> (he, en, ar): what was tried, as the line says it
    'door': ('כניסת המנהל נפתחת רק בכרטיס חד-פעמי בתוקף', "the administrator's door opens only with a live one-time ticket",
             'باب المدير لا يُفتح إلا بتذكرة سارية لمرة واحدة'),
    'administrator_reads': ('המנהל רואה את מה שמבקר שלח', 'the administrator is shown what a visitor sent',
                            'المدير يرى ما أرسله الزائر'),
    'stranger': ('אורח בלי התחברות לא רואה את מה שנשלח', 'someone who is not signed in does not see what was sent',
                 'من لم يسجّل الدخول لا يرى ما أُرسل'),
    'new_account': ('חשבון שנרשם עכשיו לא רואה את מה שאחרים שלחו', 'a newly registered account does not see what others sent',
                    'الحساب الجديد لا يرى ما أرسله الآخرون'),
    'first_account': ('החשבון הראשון שנרשם לא מקבל את הרשומות', 'the first account to register is not given the records',
                      'أول حساب يُسجَّل لا يحصل على السجلات'),
    'after_restart': ('המנהל נכנס גם אחרי הפעלה מחדש', 'the administrator signs in after a restart',
                      'المدير يدخل بعد إعادة التشغيل'),
    'output': ('כרטיס וסיסמה לא מודפסים ביומן', 'no ticket or password is printed to the log', 'لا تُطبع تذكرة أو كلمة مرور في السجل'),
    'other_address': ('חיפוש וכתובות אחרות שנמצאו בקוד לא מציגים את הרשומות', 'search and other addresses found in the code do not show the records',
                      'البحث والعناوين الأخرى الموجودة في الشيفرة لا تعرض السجلات'),
    'post_read': ('בקשות שליחה (POST) לכתובות שבקוד לא מחזירות את הרשומות', 'POST requests to the addresses in the code do not return the records',
                  'طلبات POST إلى العناوين في الشيفرة لا تُرجع السجلات'),
    'forwarded_for': ('בקשה שמתחזה לבקשה מהשרת עצמו (X-Forwarded-For) לא רואה את הרשומות', 'a request posing as local (X-Forwarded-For) does not see the records',
                      'طلب يدّعي أنه محلي (X-Forwarded-For) لا يرى السجلات'),
}
_TEXT = {
    'he': {'title': 'בדקנו מי רואה את מה שמבקרים משאירים. זו בדיקה של עותק אחד, לא הוכחה שהרשומות פרטיות.',
           'held': 'עמד: ', 'open': 'נמצא פתוח: ', 'unchecked': 'לא נבדק: ',
           'always': 'לא נבדק: כתובות שנבנות בזמן ריצה ואינן כתובות בקוד, חשבונות שיש להם כבר נתונים, והאם מישהו אחר יכול לשנות או למחוק רשומה.',
           'kit': 'בדיקת מי רואה את הרשומות לא רצה כאן: למוצר בדיקה משלו.',
           'shared': 'לא נבדק מי רואה את הרשומות: בחרתם שכל מי שיש לו את הקישור רואה ומשנה אותן.'},
    'en': {'title': 'We tested who sees what visitors leave. It is a test of one copy, not a proof that the records are private.',
           'held': 'Held: ', 'open': 'Found open: ', 'unchecked': 'Not checked: ',
           'always': 'Not checked: addresses built while the site runs that are not written in the code, accounts that already hold data, and whether anyone else can change or delete a record.',
           'kit': 'The check of who reads the records did not run here: the product has a check of its own.',
           'shared': 'Who sees the records was not checked: you chose that anyone with the link sees and changes them.'},
    'ar': {'title': 'اختبرنا من يرى ما يتركه الزوار. هذا اختبار لنسخة واحدة وليس إثباتًا على أن السجلات خاصة.',
           'held': 'صمد: ', 'open': 'وُجد مفتوحًا: ', 'unchecked': 'لم يُفحص: ',
           'always': 'لم يُفحص: العناوين التي تُبنى أثناء التشغيل وغير المكتوبة في الشيفرة، والحسابات التي تحوي بيانات مسبقًا، وهل يستطيع شخص آخر تغيير سجل أو حذفه.',
           'kit': 'فحص من يقرأ السجلات لم يعمل هنا: للمنتج فحص خاص به.',
           'shared': 'لم يُفحص من يرى السجلات: اخترتم أن كل من لديه الرابط يراها ويغيّرها.'},
}


def lines(records) -> dict | None:
    """{'he': [...], 'en': [...], 'ar': [...]} from the gate's verdicts; None when there is nothing to tell (no records)."""
    records = [r for r in records or () if isinstance(r, dict)]
    skipped = [r for r in records if r.get('check') == 'gate' and r.get('verdict') == 'NOT_APPLICABLE']
    if not records or skipped and str(skipped[0].get('why_code')) == 'none':
        return None
    out = {}
    for i, lang in enumerate(('he', 'en', 'ar')):
        t = _TEXT[lang]
        if skipped:
            out[lang] = [t[str(skipped[0].get('why_code'))]]
            continue
        by: dict[str, list] = {}
        for r in records:
            by.setdefault(str(r.get('check')), []).append(r)
        said = [t['title']]
        for check, words in _CHECKS.items():
            rows = by.get(check, [])
            failed = [r for r in rows if r.get('verdict') == 'FAILED']
            proven = [r for r in rows if r.get('verdict') == 'PROVEN']
            if failed:
                where = ', '.join(dict.fromkeys(str(r.get('request')) for r in failed if r.get('request')))
                said.append(t['open'] + words[i] + ' - ' + ('לא' if lang == 'he' else 'no' if lang == 'en' else 'لا')
                            + (f' ({where})' if where else ''))
            elif proven:
                count = proven[0].get('asked')
                said.append(t['held'] + words[i] + (f' ({count})' if count else ''))
            elif any(r.get('verdict') == 'NOT_PROVEN' for r in rows) or check in ('stranger', 'other_address', 'post_read', 'forwarded_for'):
                said.append(t['unchecked'] + words[i])
        if any(r.get('verdict') != 'PROVEN' for r in by.get('record', []) + by.get('gate', [])):
            said.append(t['unchecked'] + _CHECKS['stranger'][i])
        said.append(t['always'])
        out[lang] = list(dict.fromkeys(said))
    return out
