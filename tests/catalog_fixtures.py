"""Briefs of four kinds of business for the catalog tests (tests/test_site_catalog.py): a cafe's menu, an electrical
shop's products, a salon's services, rental listings (English and Arabic names), and one big category. Each is a
customer's request followed by an approved-brief block of the shape discovery writes."""
from __future__ import annotations

BRIEF = '''
--- Approved project brief (binding; fingerprint fa0b92dcaecf5e74) ---
Customer facts (the customer's own words from the conversation; show exactly these values and never other or additional ones): {phone} | {address} | {hours}
Sign-in: NONE. Do not add login, sessions, users or roles.
Do not store personal or contact details of people.
Product kind: CONTENT-ONLY website. Visitors only read the page and nothing from visitors is saved; no accounts, no record-saving forms and no record APIs. Show the content, prices and links exactly as given.
Product decisions v1: {{"version":1,"persistence":"none","source":"customer"}}
Audience: Customers / the public
Main action: {main}
Screens: Home, {label}
Language: Hebrew, right-to-left; dates shown as DD/MM/YYYY.
Design: style warm; primary colour #8a4b2a; palette #8a4b2a, #f6efe6, #fffaf3, #2b1d14; requested colour description 'חום חם, שמנת'; font 'Heebo', system-ui, sans-serif (load it from Google Fonts with a system fallback); define these as CSS custom properties.
Logo: a text logo with the product name in the header.
'''


def prompt(request: str, *, phone='050-1234567', address='הרצל 5, חיפה', hours='א׳–ה׳ 08:00–19:00', main='אתר לעסק',
           label='Catalog') -> str:
    return request.strip() + '\n' + BRIEF.format(phone=phone, address=address, hours=hours, main=main, label=label)


CAFE = prompt('''אני רוצה אתר לבית קפה. שם העסק: קפה נועה. כתובת: הרצל 5, חיפה. טלפון: 050-1234567. שעות: א׳–ה׳ 08:00–19:00.
תפריט:
ארוחות בוקר: שקשוקה 48 ₪ – ביצים ברוטב עגבניות, חביתה 42 ₪, פנקייק 46 ₪ (חדש)
מאפים: קרואסון 14 ₪, בורקס גבינה 16 ₪, רוגלך שוקולד 12 ₪
כריכים: טוסט גבינה 32 ₪ (טבעוני), כריך טונה 36 ₪
פסטות: אליו אוליו 58 ₪, רוזה 58 ₪ (פנה/פטוצ'יני לבחירה)
פיצות: מרגריטה 55 ₪, פטריות 62 ₪
כל קטגוריה בעמוד נפרד.''', label='Menu')

SHOP = prompt('''אני רוצה אתר לחנות חשמל שכונתית. שם העסק: חשמל כהן. כתובת: הרצל 5, חיפה. טלפון: 050-1234567. שעות: א׳–ה׳ 08:00–19:00.
קטלוג מוצרים:
תאורה: נורת לד 15 ₪, פס לד 89 ₪ (לבן/חם לבחירה), זרקור חוץ 120–180 ₪
כבלים ומטענים: כבל USB-C 25 ₪ (1 מטר/2 מטר +10 ₪), מטען מהיר 69 ₪ (אזל)
מפסקים ושקעים: שקע כפול 18 ₪, מפסק תאורה 14 ₪, ממסר חכם מ-95 ₪
לכל קטגוריה עמוד נפרד.''', label='Catalog')

SALON = prompt('''אני רוצה אתר לסלון שיער. שם העסק: סלון רונית. כתובת: הרצל 5, חיפה. טלפון: 050-1234567. שעות: א׳–ה׳ 08:00–19:00.
מחירון שירותים:
תספורת: תספורת נשים 45 דקות 120 ₪, תספורת גברים 30 דקות 70 ₪
צבע: שורשים 90 דקות 250 ₪, גוונים מ-400 ₪ (טבעוני)
טיפולים: החלקה, קרטין, מסכה
עמוד נפרד לכל קטגוריה.''', label='Prices')

RENTAL = prompt('''אני רוצה אתר להשכרת נכסים. שם העסק: נכסי הים. כתובת: הרצל 5, חיפה. טלפון: 050-1234567. שעות: א׳–ה׳ 08:00–19:00.
קטלוג נכסים:
דירות: דירת 3 חדרים בהרצליה 6,500 ₪, פנטהאוז Sea View 12,000 ₪ (חדש), شقة 4 غرف 7,000 ₪
משרדים: משרד 40 מ"ר במרכז העיר 9,800 ₪, חדר ישיבות עד 12 איש (בקרוב)
נפרד לכל קטגוריה עמוד.''', label='Catalog')

BIG = prompt('''אני רוצה אתר לחנות ספרים. שם העסק: ספרי הים. כתובת: הרצל 5, חיפה. טלפון: 050-1234567. שעות: א׳–ה׳ 08:00–19:00.
קטלוג:
רומנים: ''' + ', '.join(f'ספר מספר{chr(1488 + n % 20)}{chr(1488 + n // 20)} {20 + n} ₪' for n in range(30)) + '''
ילדים: ספר צבעים 30 ₪, ספר חיות 35 ₪
כל קטגוריה בעמוד נפרד.''', label='Catalog')

ALL = {'cafe': CAFE, 'shop': SHOP, 'salon': SALON, 'rental': RENTAL, 'big': BIG}
