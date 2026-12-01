# העברת מקל — 2026-12-01 (מקלאוד קוד)

קובץ זה מיועד לסשן Claude Code הבא (גם מחשבון אחר), כדי להמשיך בלי לאבד הקשר. קרא קודם CLAUDE.md, AGENTS.md, ‏inbox/ (הקובץ הגבוה), STATUS.md.

## איך לדבר עם הבעלים (שי)
- עברית פשוטה, קצר. כל הודעה מתחילה ב-"מקלאוד קוד" ומסתיימת ב-"מה עוד פתוח".
- הבעלים לא טכני. לא לבקש סודות בצ'אט. מפתחות נכנסים ל-GitHub/Vercel secrets.

## החלטות הבעלים (תקפות)
- **מנוי בלבד:** הלקוח לא רואה מחיר לבנייה, לא היום ולא בעתיד. עלויות נרשמות פנימית בלבד.
- **אישור כללי לכל הרשימה** (2026-12-01): לבצע בלי לעצור, חוץ מכסף חדש ושינויי סכמה במסד.
- **אתר מרובה דפים:** להדליק כשהלקוח מבקש קטלוג מוצרים / כמה דפים. אתר פשוט = עמוד אחד.
- **לוגו:** רק אם הלקוח ביקש שנייצר — לפני הבנייה מציגים 3 אופציות בצ'אט והוא בוחר. בלי טבלה חדשה במסד: עלות הסקיצות נרשמת ביומן/בלוג בלבד ("רק לחשב עלויות כרגע").
- **ניסיון שני לתמונה** שלא תואמת: מאושר, עלות פנימית בלבד.
- **וידאו ושירים:** הבעלים יחזור בערב עם מפתח Google Vertex (Veo/Lyria) ותקרת הוצאה יומית.
- תשלומים/תמחור: קפוא עד שהבעלים יאמר "מפשיר".
- Unsplash: הלקוח בוחר (תנאי ה-API), קרדיט לצלם. UNSPLASH_ACCESS_KEY קיים ב-GitHub וב-Vercel (Production+Preview). תרגום מילות חיפוש מאושר.
- שרתים: CI עצמאי על Oracle — נדחה (הבעלים לא הצליח ליצור מכונה). תקציב GitHub Actions הועלה ל-30$ ("Stop usage" מסומן). לחסוך ריצות: לאחד ענפים, לא לדחוף שוב ושוב.

## המצב עכשיו
- **PR #628** (`claude/bundle-2026-11-30`, head `f94fa6c` + תיקונים בעבודה) — 13 ענפים: fix-w17, library-for-all, open-resources, image-tier-up, icons-not-images, hero-badges-rtl, unsplash-picker, brand-logo, games-night, image-retry-icons, wire-logo-photos, roadmap-levels, site-structure. כותרת עם `[release]` בסוף.
- **כשלי CI על f94fa6c — כולם בבדיקות השליליות/מבחנים שלא ציפו לבדיקות החדשות, לא באגים במוצר:**
  - `section_library.json`: NC3, NC13, NC23, NC24 (+ אולי עוד) — צריך להוסיף ל-expect_failed / expect_failed_browser את מבחני site-structure החדשים (test_no_page_scrolls_sideways..., test_on_a_phone_the_menu_opens..., test_the_menu_leads_to_every_page..., test_the_whole_page_capture...). הדרך הנכונה: להריץ מקומית `NC_ENV=browser NC_JOBS=3 NC_COSTS=scripts/nc_browser_costs.json python scripts/run_negative_controls.py section_library` וגם בלי NC_ENV, ולעדכן לפי ה-"extra".
  - `nc_shards.json` NC6, `design_minimum.json` NC8 — תוקנו (נוסף מבחן ל-expect_failed).
  - `tests/test_site_publish_pg.py` — המניפסט כולל עכשיו את /assets/ (GSAP וכו'); המבחן תוקן לבדוק את כל קבצי public/. שורה נמחקה → צריך הצהרת מחיקה (`scripts/declare.py`, חתימת shai לפי האישור העומד עם signature_note וסיבה).
  - התיקונים נשמרו בענף `claude/bundle-fixes-wip` (קומיט WIP). למזג אותו לבאנדל, להשלים section_library, להריץ שומרים (deletions_declared, weakening_declared, system_map --check, test_negative_controls_apply), ואז **דחיפה אחת** ל-#628.
- כשהכל ירוק על ה-SHA המדויק: למזג (`gh api -X PUT repos/Shayfly/desktop-tutorial/pulls/628/merge -f sha=<HEAD> -f merge_method=squash`), לדווח SHA + קומיט מיזוג. `[release]` פורס worker ו-Vercel.

## אחרי המיזוג
1. להדליק flags: `OMNI_SITE_PAGES` (רק כשיש קטלוג/כמה דפים — לבדוק שהתכנון עושה זאת לפי בקשה), `OMNI_REVIEW_FULL_PAGE`, `OMNI_APPLE_COMPLETION`. בנייה ניסיונית אחת לפני.
2. להדליק את כרטיס הלוגו: `_logo_ledger()` מחזיר None היום → לרשום עלות סקיצות ביומן/בלוג (בלי מיגרציה) ולהדליק.
3. ניסיון שני לתמונה: לממן פנימית בתוך תקרת הבנייה (build_cost_plan), בלי להציג ללקוח.
4. להגיד לבעלים "מוכן, תבנה" — לבנות מחדש "גלידה של מאיה" ואת משחק "הקופיף והבננות" (הבריף בצ'אט: פלטפורמה, 5 שלבים, 3 לבבות, 90 שניות). להשוות לבנייה הקודמת = ההוכחה לרמה 5.

## ענפים נוספים בעבודה
- `claude/agents-upgrade` — סוכן שדרוג (מודלים Fable/Opus, מהירות, ביקורת). אם לא נדחף — להתחיל מחדש לפי docs/ROADMAP_LEVELS_HE.md.
- `claude/image-bakeoff` (#625) — יש ממצא פתוח (B1: רשימת artifacts לפי ריצה).
- `claude/model-routing-measure` — ניתוב מודלים לפי שלב, דורש Opus/Fable בקטלוג ה-worker.

## פתוח מהלילה
- LinkedIn: אין גליף רשמי (Simple Icons הסירו). מוצג כטקסט.
- מפה: אין geocoding — לא מופיעה בבנייה אמיתית.
- משחקים: אין סאונד אמיתי (רק צפצופים) ואין ספרייטים מונפשים — הבא בתור (Kenney/Freesound CC0).
- תגים באנגלית ("Vegan icon for mint") לא נקשרים לפריט — החלטת מוצר פתוחה.
- מפת דרכים ורמות: docs/ROADMAP_LEVELS_HE.md (אתרים 4→5 אחרי #628).

## החלטות הבעלים על שדרוג הסוכנים (2026-12-01, בוקר)
- ענף `claude/agents-upgrade` (c0e90f7) נדחף — מטמון פרומפט ללולאת התיקון (`OMNI_PROMPT_CACHE=off|on`).
- **1. מטמון: כן** — להדליק `OMNI_PROMPT_CACHE=on` ב-worker אחרי מיזוג, בנייה אחת, לבדוק `cached_tokens>0` ואין HTTP 400.
- **2. קרדיט ספקים: (ב) התראה**, ועדיף **התראה לפני שנגמר** (לא טעינה אוטומטית). לבנות: התראה לבעלים כשמסלול מחזיר CREDIT_EXHAUSTED, ואזהרה מוקדמת לפי הוצאה מצטברת מול יתרה שהבעלים מזין. בהמשך: עלויות אוטומטיות.
- **3. מודל חזק לכל שלב (Fable/Opus/Sonnet, ~0.4$ לבנייה):** טרם נענה.
