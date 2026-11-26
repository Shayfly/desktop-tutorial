# כניסה עם Google, ‏Apple, ‏Microsoft ו-Facebook — מדריך הגדרה לבעלים

נכתב: 2026-11-26, ‏Claude Code, לבקשת הבעלים ("אתה יכול לעשות את החיבור הזה בכניסה כמו קישור דרך גוגל, פייסבוק וכל השאר").
הקוד: `omni_prod/social_login.py`, ‏`omni_prod/oidc_tokens.py`, הנתיבים ב-`omni_prod/investor_app.py`, הכפתורים ב-`omni_prod/assets/social-signin.js`.

## בקצרה

- בכרטיס הכניסה יופיע כפתור לכל ספק **שהגדרתם**. ספק שלא הוגדר לא מופיע בכלל. היום אף ספק לא מוגדר, ולכן הכרטיס נראה כמו קודם.
- כל ספק דורש רישום חד-פעמי באתר שלו. הרישום נותן מזהה וסוד. **הסוד נכנס רק ל-Vercel**, אף פעם לא לשיחה, למייל או לקובץ במאגר.
- אחרי שמכניסים משתנים ל-Vercel צריך פריסה חדשה (Redeploy). Vercel מחיל משתנים רק על פריסה חדשה.
- **Apple דורש חשבון Apple Developer בתשלום** (תוכנית Apple Developer, דמי מנוי שנתיים). זו החלטה שלכם. בלי החשבון פשוט לא מגדירים את Apple, והשאר עובדים.

## 1. כתובות החזרה (Redirect URIs) — להעתיק כמו שהן

כל ספק שואל לאן להחזיר את הלקוח אחרי הכניסה. אלה הכתובות המדויקות לכתובת של היום:

| ספק | כתובת החזרה |
|---|---|
| Google | `https://148aiv28.vercel.app/api/v28/auth/oauth/google/callback` |
| Apple | `https://148aiv28.vercel.app/api/v28/auth/oauth/apple/callback` |
| Microsoft | `https://148aiv28.vercel.app/api/v28/auth/oauth/microsoft/callback` |
| Facebook | `https://148aiv28.vercel.app/api/v28/auth/oauth/facebook/callback` |

**כשיהיה דומיין משלכם** (למשל `https://148ailabs.com`): אותו נתיב בדיוק, עם הדומיין החדש. הסדר:
1. מוסיפים אצל כל ספק את הכתובת החדשה, **בלי למחוק את הישנה**.
2. משנים ב-Vercel את `OMNI_PUBLIC_BASE_URL` לכתובת החדשה, ופורסים מחדש.
3. רק אחרי שבדקתם שהכניסה עובדת בדומיין החדש, מוחקים אצל הספקים את הכתובת הישנה.

הקוד בונה את כתובת החזרה **רק** מ-`OMNI_PUBLIC_BASE_URL`, לעולם לא מהבקשה עצמה. כתובת שמגיעה מבחוץ לא יכולה לשנות לאן הלקוח חוזר.

## 2. המשתנים ב-Vercel — השמות המדויקים

איפה: Vercel ← הפרויקט ← Settings ← Environment Variables ← סביבת **Production**.
"סוד" = לסמן כ-Sensitive ב-Vercel, ולא להדביק בשום מקום אחר.

| משתנה | מה שמים בו | סוד? |
|---|---|---|
| `OMNI_PUBLIC_BASE_URL` | `https://148aiv28.vercel.app` (בלי `/` בסוף, בלי נתיב). משמש גם את כתובות החזרה של Stripe | לא |
| `OMNI_OAUTH_GOOGLE_CLIENT_ID` | ה-Client ID של Google (נגמר ב-`.apps.googleusercontent.com`) | לא |
| `OMNI_OAUTH_GOOGLE_CLIENT_SECRET` | ה-Client secret של Google | **כן** |
| `OMNI_OAUTH_APPLE_CLIENT_ID` | ה-Services ID של Apple (למשל `com.148ai.signin`) | לא |
| `OMNI_OAUTH_APPLE_TEAM_ID` | ה-Team ID של Apple (10 תווים) | לא |
| `OMNI_OAUTH_APPLE_KEY_ID` | ה-Key ID של המפתח (10 תווים) | לא |
| `OMNI_OAUTH_APPLE_PRIVATE_KEY` | כל התוכן של קובץ ה-`.p8`, כולל השורות `BEGIN` ו-`END` | **כן** |
| `OMNI_OAUTH_MICROSOFT_CLIENT_ID` | ה-Application (client) ID של Microsoft | לא |
| `OMNI_OAUTH_MICROSOFT_CLIENT_SECRET` | ה-**Value** של ה-Client secret (לא ה-Secret ID) | **כן** |
| `OMNI_OAUTH_FACEBOOK_APP_ID` | ה-App ID של Facebook (ספרות בלבד) | לא |
| `OMNI_OAUTH_FACEBOOK_APP_SECRET` | ה-App Secret של Facebook | **כן** |

כללים:
- ספק נדלק רק כשכל המשתנים שלו מוגדרים ונראים תקינים. חלק מהמשתנים = הספק כבוי, ובדף המצב כתוב מה חסר.
- כניסה עם ספקים צריכה את מאגר החשבונות הקבוע (PostgreSQL), כמו כניסה עם סיסמה. בייצור הוא כבר קיים.
- **להגדיר את המשתנים רק אחרי שהשחרור עם הטבלאות החדשות עבר** (מיגרציה 046, למטה). משתנים לפני המיגרציה = הכפתור יופיע וייכשל.

## 3. Google — Google Cloud Console

1. נכנסים ל-[console.cloud.google.com](https://console.cloud.google.com) ויוצרים פרויקט (למשל `148AI`).
2. בתפריט: **Google Auth Platform** (בממשק הישן: APIs & Services ← OAuth consent screen).
3. **Branding**: שם האפליקציה `148AI`, מייל תמיכה, ולוגו אם רוצים. קישורים למדיניות פרטיות ולתנאי שימוש.
4. **Audience**: סוג משתמשים **External**. כשמוכנים — **Publish app** (מצב Testing מגביל את הכניסה למשתמשי בדיקה שרשמתם).
5. **Data access**: ההרשאות שהקוד מבקש הן רק `openid` ו-`email`. אלה הרשאות לא רגישות, ולא נדרש עליהן אימות מיוחד של Google.
6. **Clients** ← Create client ← סוג **Web application**:
   - Authorized JavaScript origins: `https://148aiv28.vercel.app`
   - Authorized redirect URIs: `https://148aiv28.vercel.app/api/v28/auth/oauth/google/callback`
7. שומרים. מעתיקים את ה-Client ID ל-`OMNI_OAUTH_GOOGLE_CLIENT_ID`, ואת ה-Client secret ל-`OMNI_OAUTH_GOOGLE_CLIENT_SECRET` (סוד).

## 4. Apple — Sign in with Apple (דורש Apple Developer בתשלום)

1. נרשמים ל-Apple Developer Program ב-[developer.apple.com](https://developer.apple.com) (מנוי שנתי בתשלום — החלטה שלכם).
2. ב-**Membership details** מעתיקים את ה-**Team ID** ל-`OMNI_OAUTH_APPLE_TEAM_ID`.
3. Certificates, Identifiers & Profiles ← **Identifiers** ← "+" ← **App IDs**: יוצרים App ID (למשל `com.148ai.app`) ומסמנים **Sign in with Apple**.
4. Identifiers ← "+" ← **Services IDs**: יוצרים Services ID (למשל `com.148ai.signin`). זה ה-`OMNI_OAUTH_APPLE_CLIENT_ID`.
5. בתוך ה-Services ID: מסמנים **Sign in with Apple** ← Configure:
   - Primary App ID: ה-App ID מסעיף 3.
   - Domains and Subdomains: `148aiv28.vercel.app`
   - Return URLs: `https://148aiv28.vercel.app/api/v28/auth/oauth/apple/callback`
6. **Keys** ← "+": שם (למשל `148AI Sign in`), מסמנים **Sign in with Apple** ← Configure ← בוחרים את ה-App ID ← Register.
7. מורידים את קובץ ה-`.p8`. **Apple נותנת להוריד אותו פעם אחת בלבד.** שומרים אותו במקום בטוח שלכם.
8. מעתיקים את ה-**Key ID** ל-`OMNI_OAUTH_APPLE_KEY_ID`, ואת כל התוכן של קובץ ה-`.p8` ל-`OMNI_OAUTH_APPLE_PRIVATE_KEY` (סוד). אפשר להדביק עם ירידות שורה או עם `\n` במקומן.

מה הקוד עושה עם המפתח: בכל כניסה הוא חותם מחדש "סוד לקוח" קצר (JWT בחתימת ES256, תקף 5 דקות) ושולח אותו ל-Apple. המפתח עצמו לא יוצא מהשרת.
הערה: Apple מחזירה ללקוח בטופס POST (form_post), ולכן נתיב החזרה של Apple מקבל POST ולא GET.

## 5. Microsoft — Microsoft Entra ID (חשבונות עבודה וחשבונות פרטיים)

1. נכנסים ל-[entra.microsoft.com](https://entra.microsoft.com) (או portal.azure.com) ← **App registrations** ← **New registration**.
2. Name: `148AI`.
3. Supported account types: **Accounts in any organizational directory and personal Microsoft accounts** (כל ארגון וגם חשבונות Microsoft פרטיים). זה מה שמתאים לנקודת `common` שהקוד משתמש בה.
4. Redirect URI: פלטפורמה **Web**, כתובת: `https://148aiv28.vercel.app/api/v28/auth/oauth/microsoft/callback` ← Register.
5. בדף הסקירה מעתיקים את **Application (client) ID** ל-`OMNI_OAUTH_MICROSOFT_CLIENT_ID`.
6. **Certificates & secrets** ← New client secret ← בוחרים תוקף ← מעתיקים מיד את ה-**Value** ל-`OMNI_OAUTH_MICROSOFT_CLIENT_SECRET` (סוד). **רושמים ביומן את תאריך התפוגה**: ביום הזה הכניסה עם Microsoft תיפסק עד שמחליפים סוד.
7. **Token configuration** ← Add optional claim ← סוג **ID** ← מסמנים `email` ו-`xms_edov` ← Add.
   - בלי `xms_edov` הכניסה עובדת, אבל כל כניסה עם Microsoft תפתח חשבון נפרד ולא תתחבר לחשבון קיים לפי מייל. הסיבה בסעיף 8.
8. **API permissions**: ההרשאות `openid` ו-`email` (Microsoft Graph, Delegated) מספיקות. `User.Read` שמופיעה כברירת מחדל לא מזיקה.

## 6. Facebook — Meta for Developers

1. נכנסים ל-[developers.facebook.com](https://developers.facebook.com) ← My Apps ← **Create App**.
2. בוחרים את השימוש **Authenticate and request data from users with Facebook Login**.
3. ב-**App settings ← Basic**: מעתיקים את ה-**App ID** ל-`OMNI_OAUTH_FACEBOOK_APP_ID`, ואת ה-**App Secret** (Show) ל-`OMNI_OAUTH_FACEBOOK_APP_SECRET` (סוד). ממלאים באותו דף: Privacy Policy URL, ‏Terms of Service URL, הוראות מחיקת נתונים, אייקון וקטגוריה.
4. **Facebook Login ← Settings**:
   - Client OAuth login: **On**
   - Web OAuth login: **On**
   - Enforce HTTPS: **On**
   - Use Strict Mode for redirect URIs: **On**
   - Valid OAuth Redirect URIs: `https://148aiv28.vercel.app/api/v28/auth/oauth/facebook/callback`
5. ההרשאות שהקוד מבקש: `email` (ו-`public_profile`, שניתנת תמיד).
6. מעבירים את האפליקציה למצב **Live**. במצב Development רק מי שרשום כמפתח או בודק יכול להיכנס.

## 7. בדיקה אחרי ההגדרה

1. נכנסים ל-148AI עם החשבון שלכם.
2. פותחים `https://148aiv28.vercel.app/api/v28/auth/oauth/status`. הדף נפתח רק לחשבון הבעלים.
   הוא מראה לכל ספק: `ON` (דולק), ‏`OFF` (אף משתנה לא הוגדר), ‏`INCOMPLETE` (חסר משתנה — כתוב איזה), ‏`INVALID` (ערך לא נראה נכון — כתוב למה), ואת כתובת החזרה המדויקת. סודות לא מוצגים שם.
3. פותחים חלון גלישה בסתר, ולוחצים פעם אחת על כל כפתור. זו הבדיקה האמיתית הראשונה מול הספק.

## 8. איך חשבונות מתחברים (כלל הקישור)

המטרה: אף אחד לא נכנס לחשבון של מישהו אחר דרך כתובת מייל שלא הוכחה.

1. מי שנכנס עם אותו חשבון Google (או Apple, ‏Microsoft, ‏Facebook) — מגיע תמיד לאותו חשבון 148AI.
2. ספק שמאשר שהמייל **אומת אצלו**, והמייל זהה למייל של חשבון 148AI קיים:
   - אם המייל של החשבון הקיים אומת — החשבונות מתחברים מיד.
   - אם לא אומת (וזה המצב בכל חשבון סיסמה היום, כי עוד לא נשלח מייל אימות): המערכת מבקשת **להיכנס פעם אחת עם הסיסמה של החשבון**, באותו דפדפן ובתוך 10 דקות. אחרי זה החשבונות מחוברים והמייל מסומן כמאומת.
   - **זה יקרה גם לכם**: בפעם הראשונה שתלחצו "המשך עם Google" עם המייל של החשבון שלכם, תתבקשו להקליד את הסיסמה פעם אחת.
3. ספק שלא מאשר אימות מייל — נפתח חשבון חדש ונפרד. החשבון לא מקבל את המייל הזה, כדי שמי שלא הוכיח בעלות על כתובת לא יוכל "לתפוס" אותה.

איך כל ספק נבדק:
- **Google**: ‏`email_verified` חייב להיות אמת.
- **Apple**: ‏`email_verified` חייב להיות אמת (Apple שולחת את המילה "true").
- **Microsoft**: הטענה `email` של חשבון ארגוני יכולה להיות כל מה שמנהל הארגון הקליד (התקיפה הידועה בשם nOAuth). לכן המייל נחשב מאומת **רק** כש-`xms_edov` אמת (סעיף 5.7).
- **Facebook**: ‏Facebook לא אומרת אם המייל אומת. לכן מייל מ-Facebook **אף פעם** לא מחבר לחשבון קיים ואף פעם לא הופך למייל של חשבון. כניסה ראשונה עם Facebook פותחת חשבון נפרד עם כתובת פנימית (`...@users.148ai.invalid`, כתובת שאי אפשר לשלוח אליה), והמייל של Facebook נשמר בצד כ"לא מאומת".

## 9. אבטחה — מה נבנה

- **Authorization Code + PKCE ‏(S256)** לכל ארבעת הספקים, **nonce** של OpenID Connect ל-Google, ‏Apple ו-Microsoft.
- **state** בצד השרת: נשמר רק ה-hash שלו, תקף 10 דקות, נצרך פעם אחת בפקודה אחת, וקשור לדפדפן שהתחיל את הכניסה (עוגייה). כניסה שהוחזרה פעמיים, שפג זמנה, או שהגיעה מדפדפן אחר — נדחית.
- **ID token** נבדק מול מפתחות הספק (JWKS): חתימה (RS256 בלבד), מנפיק, קהל (`aud`), תוקף, ו-nonce.
- העוגיות: HttpOnly, ‏Secure, ‏SameSite. הכניסה מקבלת את אותה עוגיית session של כניסה עם סיסמה.
- הגבלת קצב: עד 20 כניסות שמתחילות מאותו לקוח ב-10 דקות (נספר במסד, כך שכל השרתים רואים), ו-30 חזרות לדקה לכל שרת.
  **ממצא:** לכניסה עם סיסמה (`/api/v28/auth/login`) אין היום הגבלת קצב בכלל. זה לא תוקן כאן; זה פריט נפרד.
- שום token, ‏code, סוד או מייל לא נכתבים ללוג. בלוג נכתבים רק שם הספק ותוצאה במילה אחת.
- הערה: קוד ההרשאה (code) שהספק מחזיר מופיע בכתובת ה-GET (Google, ‏Microsoft, ‏Facebook) ולכן גם בלוג הבקשות של Vercel, כמו בכל אפליקציה שעובדת כך. לבדו הוא חסר ערך: הוא חד-פעמי, ובלי הסוד ובלי PKCE אי אפשר להמיר אותו.

## 10. המסד — מיגרציה 046

- `infra/postgres/046_social_login.sql` מוסיפה שלוש טבלאות חדשות ולא משנה אף טבלה קיימת:
  `creator_oauth_identities` (חשבון ספק ← חשבון 148AI), ‏`creator_oauth_states` (כניסה בדרך), ‏`creator_oauth_pending_links` (המתנה לסיסמה).
- היא רצה בייצור עם שחרור ה-worker (Deploy build worker ← "Apply database migrations"), כמו כל מיגרציה.
- חזרה אחורה: `infra/postgres/rollback/046_social_login.down.sql`, ידנית, רק באישורכם ואחרי ענף גיבוי ב-Neon. היא מוחקת את כל חיבורי הספקים. חשבון שנפתח דרך ספק ואין לו סיסמה יישאר בלי דרך כניסה עד איפוס סיסמה.

## 11. תחזוקה

- **Microsoft**: סוד הלקוח פג בתאריך שבחרתם. לפני התאריך: יוצרים סוד חדש, מחליפים ב-Vercel, פורסים, ורק אז מוחקים את הישן.
- **Apple**: אם קובץ ה-`.p8` דלף — מבטלים (Revoke) את המפתח, יוצרים חדש ומחליפים את שני המשתנים.
- **Google / Facebook**: סוד שדלף — יוצרים סוד חדש באתר הספק, מחליפים ב-Vercel, פורסים.
- סוד לא נשלח בשיחה, גם לא כדי "לבדוק". הבדיקה היא דף המצב (סעיף 7).

## 12. מה לא נבדק

- **לא בוצעה אף קריאה אמיתית לספק.** כל הבדיקות רצו מול ספקים מדומים על המכונה, עם מפתחות שנוצרו מקומית. הבדיקה האמיתית הראשונה היא סעיף 7.3.
- הכתובות של נקודות הקצה וכללי העיצוב של הכפתורים נכתבו לפי התיעוד והכללים של הספקים כפי שהם ידועים לי, ולא נבדקו מחדש היום: הגישה לאתרי התיעוד של Microsoft ו-Meta חסומה מהסביבה הזו.
- לא נבדק אם Apple ו-Facebook מקבלים את פרמטרי ה-PKCE. אם ספק ידחה אותם, הכניסה תיכשל בקול (הודעה ללקוח ושורה בלוג עם קוד השגיאה של הספק), ולא בשקט.
