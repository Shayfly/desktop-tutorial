# חוק 8 — פערי סריקת סודות ומידע אישי
148AI | 2026-12-31 | מסמך בלבד | בסיס main 9313e88ad31dcd189c3743e3ce0a078395a937bc

## מסקנה
חוק 8 ב-AGENTS.md:214–226 אוסר חשיפה של מפתח, סוד או מידע אישי של לקוח במאגר, בלוג, ב-artifact או בקובץ ראיות. מצב: PARTIAL. אין להכריז על דליפה פעילה או על מאגר נקי מביקורת סטטית של קוד. לא נשלפו ערכי secrets, תוכני לוגים, נתוני לקוחות או קבצי ייצור; לא הורצה סריקה על היסטוריה/ארכיון. כל הראיות להלן הן נתיבים, שורות, סוגי מנגנונים ומגבלות.

## 1. תיקון תמונת המצב ההיסטורית של AGENTS.md
הטקסט בחוק 8 ישן בחלקו. ב-25.12 נוסף מימוש משמעותי; לא נכון לתאר היום את כלל קובצי Markdown והבדיקות כאילו אינם מכוסים כלל.

| מנגנון | ראיה ב-SHA הנבדק | כיסוי בפועל |
|---|---|---|
| סריקה של העץ הנוכחי | omni_prod/secret_scan.py:109–131; scripts/run_international_gate.py:43–48 | סורק מצומצם לפי סיומות, מוציא tests, .git ו-__pycache__; אינו קורא טקסט שאינו UTF-8. כולל סוגי מפתחות נפוצים, private key, bearer, URL credentials והשמות המוכרים. לא סורק היסטוריה. |
| סריקת שינויים מכל סוגי הקבצים | scripts/changed_files_sane.py:5–16,110–175,209–218 | קורא שורות שנוספו ב-diff, ללא allowlist של סיומות לסודות, ושמות קבצים חדשים. משתמש בתבניות redactor ובכללי התאמה לסודות. Google מכוסה בנתיב זה דרך התבנית המשותפת. |
| מידע אישי בשינויים | scripts/changed_files_sane.py:60–62,136–148,167–176 | דוא״ל, טלפון, כרטיס תשלום ות״ז ישראלית בתיקיות docs/evidence ו-smoke בלבד. שימוש בבדיקות צורה/checksum, לא זיהוי בעלות או אימות אדם. |
| CI | .github/workflows/v24-ci.yml:39–45,95–101; scripts/run_international_gate.py:43–48 | סריקת שינויים ב-light, סריקת עץ ב-International gate של test. חוקי המאגר מציינים ש-light אינו required; לא קיבלנו גישה לאמת branch protection בפועל. חובה לפי תהליך אינה הוכחת אכיפה ב-GitHub. |
| Redaction של לוגים | omni_prod/secret_redaction.py:78–98,105–143 | הסרת ערכי credential בהודעות logging, חריגות ו-stack; fail-closed כשה-redactor נכשל. |
| Evidence export | omni_prod/evidence_export.py:43–65,112–125 | טיפול טקסטואלי עצמאי, כולל עותקי תבניות בגלל הרצה standalone. אין הוכחה שכל חומר בינארי בכל artifact עבר סריקה. |
| בקרות קיימות | tests/test_secret_scan_ci_exemption.py, tests/test_redaction_single_layer.py, tests/test_redaction_fail_closed.py, tests/negative_controls/changed_files_leaks.json, redact_quoted_names.json, redact_stripe_slack.json, workflow_secrets_trust_323.json | קיימות בדיקות ומוטציות בקוד. לא הורצו מחדש כאן. |

מקורות: קישורים ל-[חוק 8](https://github.com/Shayfly/desktop-tutorial/blob/9313e88ad31dcd189c3743e3ce0a078395a937bc/AGENTS.md#L214-L226), [changed_files_sane](https://github.com/Shayfly/desktop-tutorial/blob/9313e88ad31dcd189c3743e3ce0a078395a937bc/scripts/changed_files_sane.py), [secret_scan](https://github.com/Shayfly/desktop-tutorial/blob/9313e88ad31dcd189c3743e3ce0a078395a937bc/omni_prod/secret_scan.py), [redaction](https://github.com/Shayfly/desktop-tutorial/blob/9313e88ad31dcd189c3743e3ce0a078395a937bc/omni_prod/secret_redaction.py), [CI](https://github.com/Shayfly/desktop-tutorial/blob/9313e88ad31dcd189c3743e3ce0a078395a937bc/.github/workflows/v24-ci.yml#L95-L101).

## 2. מה לא מכוסה היום
| עדיפות | פער | ראיה והסבר |
|---|---|---|
| P0 | קומיטים קודמים והיסטוריה | changed_files_sane.py:151–164,209–214 משווה ANCHOR ל-HEAD. סוד שנוסף בקומיט ונמחק לפני HEAD אינו ב-diff; ההיסטוריה עדיין עלולה להכיל אותו. scan_tree:109–131 אינו קורא .git. יש גם branches/tags, commit/PR/issue text ולוגים שאינם קובצי העץ. אין ממצא חשיפה ספציפי חדש. |
| P0 | פער אכיפה לפני merge | changed_files_sane מופעל ב-light; AGENTS.md מתעד ש-light אינו required. אין גישה לדרישות branch protection עכשוויות, bypass/admin או push protection. נדרש אימות הרשאות מנהל לפני טענת אכיפה. |
| P0 | ארטיפקטים ולוגים מחוץ ל-logging | secret_redaction מותקן ב-record factory; stdout/stderr ישיר, shell tracing, subprocess, response dumps, JUnit, screenshots וקובצי upload אינם מכוסים מעצם התקנתו. נדרש שער לפני כל פרסום חומר. |
| P0 | ערך סוד בתוך ממצא | secret_scan.py:99,102 יוצר SecretFinding עם line[:160]. run_international_gate.py:45–46 משתמש רק בסוג/נתיב/שורה — לא מדפיס את הקטע. אך השדה הגולמי נמצא באובייקט וצרכן עתידי עלול להדפיס אותו; גם שם נתיב עלול להכיל מידע. יש לצמצם לראיות בטוחות בלבד. |
| P1 | קבצים קיימים שאינם בסיומות המצומצמות | secret_scan.py:112–113: .md, .js/.ts/.html/.css, קובץ ללא סיומת, קבצי tests ועוד אינם בסריקת העץ המצומצמת. הסורק החדש בודק תוספות בלבד, לא כל תוכן ישן. |
| P1 | קובצי מדיה וארכיונים | changed_files_sane.py:14–16,60,151–164,173–175: קלט בינארי נקרא כטקסט גולמי ב-diff, אינו מפרק ZIP/GZ, אינו מחלץ טקסט מ-PDF/תמונה ואינו מזהה PII במדיה; אין לפרש מעבר כשער נקי. |
| P1 | PII מעבר לתיקיות ולתבניות | personal_in:136–148 ו-leaks:173–175 מוגבלים לתיקיות המוגדרות; שמות וכתובות, מסמכי זהות בתמונה, פרטי הזמנה, מידע רגיש חופשי והקשרים בין שדות אינם מזוהים באופן מלא. אפשר למצוא טקסט אישי גם ב-README, fixtures, reports ולוגים. |
| P1 | התאמות חלקיות והחרגות | _literal:75–99 משתמש באורך, ספרות, תבנית, מילים דמויות placeholder ומזהים; _matches:102–107 מגביל חלונות URL; secrets_in:110–133 רץ על שורות ומקבץ PEM קצר. תבנית סוד לא מוכרת, קידוד או מבנה רב-שורות עשויים להחמיץ. אין לבטל החרגות גורפות בלי לבדוק fixtures; מפת כיסוי מול redactor כוללת גם tuple ופונקציות שאינן re.Pattern ישיר. |
| P1 | redactors מקומיים ב-workflows | נבדקו 11 workflows נבחרים. נמצאו sed מקומיים ב-deploy-worker.yml:295, postdeploy-checks.yml:126, production-smoke.yml:132, golden-rehearsal.yml:119,148,182,236. בחלקם יש upload-artifact (postdeploy:289; production-smoke:146; golden-rehearsal:191,349,405). חוק 8 מזכיר תשעה היסטורית; לא ספרנו מחדש את כל 76. אין להסיק שהקבצים הללו דולפים, אלא שאין הוכחת שימוש אחיד בשער. |
| P2 | ניטור, מפת כיסוי ותגובה | אין ראיה בסקירה זו שכל סוג credential חדש, artifact, ערוץ יציאה ונתיב PII ממופה לבקרה מוכחת. סריקת Git לבדה לא מוכיחה שהסוד הוגן בזמן ביצוע. |

## 3. תוכנית סגירה מדורגת (לא מימוש)
### שלב A — מיידי, קריאה בלבד תחילה
1. מנהל המאגר בודק branch protection/rulesets, secret push protection, מי רשאי לעקוף, ושהשער הקיים של Law 8 מחייב ב-PR. אם אין אכיפה, להציע חיבור של אותה סריקה ל-required gate הקיים; לא להקים שער מקביל, לא לשנות workflow בלי אישור ותיאום.
2. להכין baseline של כל הקבצים והקומיטים ב-refs שהוגדרו, באמצעות הסורק הקיים המורחב ו-scan adapters; לא להריץ כרגע. דוח רק מזהה סוג, commit, locator בטוח וסטטוס; לא להדפיס excerpts, שמות נתיבים חשודים או ערכי secrets. אין לשלוח תוכן לספק חיצוני.
3. מדיניות אירוע: secret שנחשף נחשב לא בטוח; לדווח לבעלים בערוץ בטוח רק סוג/שירות ומיקום מושחר, לבקש אישור להחלפה/ביטול אצל הספק, לבדוק שימוש לא מורשה, ואז לטפל בהיסטוריה בתיאום. מחיקת commit מאוחר אינה תחליף להחלפה. לא מוחקים ענפים או משנים היסטוריה במשימה זו.
4. ליצור מפת required checks מול כיסוי branch/PR/commit/artifact/log, ולקבל ראיית אכיפה. לא לטעון שהשער required עד שהמנהל מאמת.

### שלב B — לחזק את הקיים בלי מערכת שנייה
- להרחיב את secret_scan/changed_files_sane כך שהעץ וה-diff יכסו כל קובץ טקסט וקומיט בטווח, כולל נתיבים ומחרוזות metadata; קריאה bounded, זיהוי קידוד, סיווג unreadable כ-UNVERIFIED ולא PASS. בדיקה גם לשינויים בהגדרות הרשאה. 
- לשתף את משפחות הסודות מ-secret_redaction; להפריד detection strict מ-redaction generous אך לשמור parity. להסיר חשיפת excerpt מהחוזה לאחר בדיקת צרכנים, להציג סוג ומזהה ראיה בלבד. להשתמש ב-fixtures סינתטיים שנוצרו בזמן הבדיקה, לא במפתחות אמיתיים. כל החרגה קשורה לסוג ונתיב מדויק ומבחן שלילי; אין whitelist לתיקייה שלמה.
- להרחיב PII בנתיבים המיועדים לפרסום ובכל artifact/ראיה. דוא״ל/טלפון/תשלום/זהות, שמות-כתובות בהקשר נתונים עסקיים/לקוח, תיעוד גילוי שווא. לא לחסום פרטי דמה חוקיים או תוכן מוצר שאינו מידע אישי; להבדיל ביניהם בהקשר ובמדיניות. ללא סריקת לקוחות בייצור.
- לפתוח ארכיונים באופן מבודד עם מגבלת עומק/גודל ומניעת path traversal; טקסט מתוך PDF וקובצי מסמכים; תמונות או וידאו עם מידע אישי דורשים ראיה מקומית או סיווג ידני, אין להכריז נקי כשאי אפשר לבדוק. לא לשלוח מדיה אישית למודל. אם סורק נכשל — חסימת upload/export של החומר הבלתי מאומת, ללא מסירת הערך.

### שלב C — לוגים וראיות
- לשדרג את redactor המשותף ואת evidence_export כך שכל יציאה לפרסום עוברות אותו חוזה; להחליף בהדרגה את מסנני sed המקומיים רק לאחר הוכחת parity כולל שליליות. להפסיק dump של headers/body/raw exceptions, להשתמש ב-allowlist של שדות בדוח כפי שדורש docs/SECRETS_POLICY.md:46. אין print של env. raw artifacts נשמרים רק בגבול מורשה ומוגדר זמן, לא מעלים אותם ל-GitHub.
- בכל workflow רלוונטי: מפת stdout/stderr, JUnit, screenshots, archive, upload-artifact, PR comments; לפני כל upload יש ראיה של סריקה על אותם bytes, SHA תואם, fail-closed. לא לסמוך על masking של GitHub לבדו; ערך שנגזר/מקודד עלול לא להיות מוסתר.
- לצמצם הרשאות token, למנוע secrets ב-untrusted PR וב-generated product, לאפשר גישה רק בסביבה מורשית. inbox/016:50 דוחה מעבר של שני סודות תפעוליים ל-Environment מוגבל ל-main עד לפני לקוח ראשון. לא משנים ולא מוציאים מהחלטת הדחייה במסגרת המסמך; לתאם מחדש עם הבעלים בנקודת הזמן המוסכמת. WAREHOUSE/החלטות עצירה אחרות נשארות בתוקף.

### שלב D — תפעול וראיות
- baseline inventory של סוגים/ערוצי יציאה, scheduled audit לקריאת היסטוריה/ארטיפקטים רק לאחר אישור; מטריקות של scanned/skipped/unverified, זמן, false positive ו-false negative. אין ערכי סוד בדוחות או בסטטיסטיקה. ממצאים חדשים נשמרים בבטחה ולא נשלחים לצ׳אט. 
- השינויים יהיו PR קטן לכל נושא, CI ירוק על SHA מדויק ובקרות שליליות. לא להפחית כיסוי או להשתמש בסריקה כראיה היחידה להגנת credentials בזמן הרצה.

## 4. מבחני קבלה ובקרות שליליות מוצעים
כל התרחישים מבוססים על נתוני בדיקה סינתטיים שמורכבים בזיכרון. אין ערכי דוגמת מפתח במסמך, אין provider call. לא הורצו — תכנון בלבד.
| קבלה | מוטציה/בקרה שלילית |
|---|---|
| סוד סינתטי נמצא בכל קובץ טקסט, גם Markdown/tests וללא סיומת | החזרת סינון סיומות או tests |
| נמצא ערך שהוסף והוסר בין שני קומיטים | סריקת diff ANCHOR..HEAD בלבד |
| ערוץ detection חדש מכוסה גם ב-redaction | הסרת תבנית אחת מ-redactor או עקיפת parity |
| אי אפשר להדפיס ממצא גולמי, גם שם קובץ חשוד | החזרת excerpt/raw path לדוח |
| טקסט במבנה רב-שורות וקידוד נתמך נסרק | דילוג על parser/decoder |
| PII נמצא גם בראיה מחוץ לתיקייה ההיסטורית וב-PDF/ZIP סינתטיים | דילוג על מסמך/ארכיון או מיקום |
| ארכיון בעייתי/קובץ לא קריא נכשל בבטחה | סימון UNVERIFIED כ-PASS |
| לוג ישיר ו-JSON/traceback עוברים חוזה redaction | השמטת sanitizer באחד מערוצי היציאה |
| artifact שהשתנה לאחר סריקה לא מתפרסם | ביטול התאמת hash |
| בדיקה שלא רצה, ביטול או שגיאת סורק חוסמים gate | החלפת failed/unverified ב-success |
| workflow לא מורשה אינו מקבל secrets | ביטול guard של trusted ref |
| דוחות בטוחים ומוצר דמה לגיטימי נשארים שימושיים | חסימה גורפת או הדפסה של ערכים |

## 5. מה לא בוצע
לא נבדקו ערכי secrets, לא בוצעו סריקת היסטוריה מלאה או עיון בלוגי ייצור, לא הורצה בדיקה חדשה, אין ראיית מיזוג או ראיה שהמערכת נקייה. לא נבדק חשבון GitHub admin או required status checks (גישה לא זמינה). לא שונו scanner, redactor, CI, הרשאות, credentials, ספקים או תשתית. לא נפתחה משימת מחסן. אפס מחיקות. שומרי ההצהרות המלאים לא הורצו מקומית (אין checkout מלא).

## מה עוד פתוח
אימות required gate ומפת הרשאות בידי מנהל; inventory היסטוריה ו-artifacts ללא חשיפת ערכים; אישור מימוש מדורג ותיאום עם Claude; הוכחת בקרות שליליות וראיות runtime; החלטות תשתית/החלפת מפתחות רק לאחר אישור הבעלים. אין טענה על דליפה פעילה.
