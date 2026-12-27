# מפת העברת המקל: `claude/turn-on-upgrades` מול `main` (V10, סעיף 4)

מקלאוד קוד, 2026-12-19. מיפוי בלבד: לא מוזג ענף, לא שונה קוד מוצר, לא נגענו בכסף, תמחור, סכמה, ספק או Neon.
הוראה מתזמר: הסשן נוצר על ידי סשן אב; האישור שצוטט בהודעה ("הבעלים אישר") לא נבדק ולא נדרש, כי המשימה היא קריאה וקובץ docs אחד.

## 1. תמצית

**כל התוכן של הענף כבר נמצא ב-main.** הענף נבלע בשלמותו ב-PR #640 (`97d71391`, 2026-12-02, "Restore owner visual review and enable the upgrade bundle"). אין שינוי קוד בענף שחסר ב-main. 32 הקומיטים "ייחודיים" לפי SHA בלבד; לפי תוכן, אפס.
מה שעוד פתוח אינו קוד אלא **הוכחה חיה** (קריאות מטמון, קריאות Opus/Fable) והחלטות בעלים. ראו סעיף 6.

## 2. נתונים מאומתים מחדש (כל פקודה רצה ב-2026-12-19)

| נתון | ערך | פקודה |
|---|---|---|
| main | `ea93f5983a71fcfe42c598a0fbadf0cdf662e49c` | `git rev-parse origin/main` |
| קצה הענף | `9d4eb3a9180af6554f96c7385f08a503d190f8bc` | `git rev-parse origin/claude/turn-on-upgrades` |
| נקודת פיצול (merge-base) | `615a6b8112e4264314fd26888536f46bb646cd2d` | `git merge-base origin/main origin/claude/turn-on-upgrades` |
| main לפני הענף | **229** קומיטים | `git rev-list --count origin/claude/turn-on-upgrades..origin/main` |
| הענף לפני main (ייחודיים לפי SHA) | **32** קומיטים | `git rev-list --count origin/main..origin/claude/turn-on-upgrades` |
| קבצים ששונו בענף | 47 (12 הצהרות מחיקה, 35 אחרים) | `git diff --name-only 615a6b81 origin/claude/turn-on-upgrades` |

**הבהרה לנקודת המוצא ההיסטורית:** `6131088e` (2026-12-01) היא אכן אב קדמון של הקצה (`git merge-base --is-ancestor 6131088e origin/claude/turn-on-upgrades` מחזיר הצלחה) וגם אינה אב קדמון של main. אבל היא **אינה הקצה**: אחריה יש עוד 10 קומיטים (`1486fc93`…`9d4eb3a9`, רובם של Codex, כולל מיזוגי main מ-2026-12-01/02). הקצה הנוכחי הוא `9d4eb3a9`, לא `6131088e`. מי שהניח שהענף נעצר ב-`6131088e` לא ראה את הקומיטים האלה.

### הראיה לכך שהכול כבר ב-main

1. `git cherry origin/main origin/claude/turn-on-upgrades` מסמן את כל 25 הקומיטים שאינם מיזוגים ב-`+` (אין להם patch-id זהה). זה צפוי: #640 הוא squash, ו-cherry אינו מזהה squash. לכן נדרשה בדיקת תוכן:
2. `git show --stat --format= 97d71391` נותן **47 קבצים, 2944 שורות נוספו, 32 נמחקו**. זה אותו מספר בדיוק כמו `git diff --stat 615a6b81 origin/claude/turn-on-upgrades` (47 קבצים, 2944+/32-).
3. `git diff --stat 97d71391 origin/claude/turn-on-upgrades -- <34 הקבצים ששונו, בלי STATUS.md ו-TASKS.md והצהרות>` **לא מחזיר שום הבדל**: עץ הקוד של הקצה זהה ל-#640.
4. כל 12 הצהרות המחיקה של הענף קיימות ב-main (`git cat-file -e origin/main:<path>`: 12 present, 0 missing).
5. שורות שהענף הוסיף ואינן ב-main (ספירה לפי קובץ, סקריפט השוואה בשורות): `credit_alert.py` 4, `stage_routing.py` 9, `routed_gateway.py` 3, `investor_app.py` 1, `model_catalog.py` 1, `worker_tasks.py` 1, `tests/test_stage_routing.py` 28, `owner_visual_review.json` 6, `test_turn_on_upgrades.py` 5, `tenant_isolation_routes.json` 1, `TASKS.md` 1. כולן הוחלפו בנוסח מאוחר יותר ב-main (סעיף 4), פרט לשורת `TASKS.md` שהיא דוח-סטטוס כתוב ביד שכבר מתוקן ב-main (`TASKS.md:55-56`).

## 3. הקומיטים הייחודיים לפי נושא

| קבוצה | קומיטים | מה הם עושים | סיווג |
|---|---|---|---|
| ניתוב לפי שלב לבעלים | `fa08c7b7`, `4cb5c8c7` (מיזוג), `1486fc93` | `stage_routing.py`, ניתוב Sonnet לצילומי מסך | הוחלף במימוש מתקדם |
| מטמון פרומפט ללולאת התיקון | `388ed40c`, `b2f58662`, `614160f4`, `f539e074`, `7b162cd8`, `c0e90f7f`, `a93aacc8` (מיזוג) | `cache_blocks`, `OMNI_PROMPT_CACHE`, תמחור טוקנים במטמון | כבר ממומש; מופעל; דורש הוכחה חיה |
| תכנון אתר לפי בקשה | `eb8fa666` | `OMNI_SITE_PAGES`, `site_plans.json` | כבר ממומש |
| לוג הוצאות לוגו | `3314674f` | `brand_logo/spend_log.py`, בלי שורת ספר ובלי סכמה | כבר ממומש |
| התראת קרדיט לבעלים | `36922803`, `78c817f4`, `34f6090a` | `credit_alert.py`, מסלול התראות הבעלים | הוחלף במימוש מתקדם |
| הפעלת שדרוגים בעובד | `79653a44`, `8fb64cc4`, `2b09b8e3`, `b587b5d1`, `416538eb`, `8308edc6`, `e1e35ef7`, `6131088e` | `write-env.sh`, קטלוג (`stage_only`), בקרות, הצהרות, STATUS | כבר ממומש |
| סקירה חזותית של הבעלים וקואורדינציה של Codex | `73c01c48`, `851e1e36`, `1226f880`, `b960ba3d`, `08d2761f`, `041ff91f`, `4e3e4e14`, `37955153`, `9d4eb3a9` | מיזוגי main, בדיקות, בקרות, רישום אימות | כבר ממומש (תיעוד בלבד חלקו) |

## 4. מיפוי לפי נושא (12 הנושאים)

הקישורים הם לקוד ב-`origin/main` (`ea93f598`).

| # | נושא | סיווג | נימוק | קוד ב-main | ראיה |
|---|---|---|---|---|---|
| 1 | Stage Routing | **הוחלף במימוש מתקדם** (+ כבוי לכולם חוץ מהבעלים) | הענף: `Stage` בלי `effort` ובלי בדיקת "quote" לילית. ב-main: `plan_for(account_id, components)`, `quote_nightly_selftest`, `GEMINI_FLASH` כגיבוי תמונות, `effort='low'` לקודגן, חבילת `bind_stage_routing` על השער | `omni_prod/stage_routing.py:72-77`, `:121`, `:134-155`; `omni_prod/routed_gateway.py:313` | `git grep -n "OMNI_STAGE_ROUTING" -- omni_prod`; `infra/worker-host/write-env.sh:179` מדליק `OMNI_STAGE_ROUTING=owner` |
| 2 | Model Gateway | **הוחלף במימוש מתקדם** | `model_gateway.py` ב-main נושא את כל שינוי הענף ועוד (`effort` ב-`output_config`, תקרת פלט למודל); `model_catalog.py` תומך ב-`stage_only` | `omni_prod/model_gateway.py:292-330`, `:363`; `omni_prod/model_catalog.py:61` | הפרש עץ מול #640 ריק לקבצים אלה; `infra/worker-host/model-catalog.json:172,191` (`"stage_only": true`) |
| 3 | Prompt Cache | **כבר ממומש + מופעל + דורש בדיקות (הוכחה חיה)** | הקוד והבקרות זהים לענף. הדגל `on` בעובד. `STATUS.md:894`: "לא נראה אף `cached_tokens`" ו-`:1446` מגדיר קבלה: `sum(cached_tokens)>0` מהצעד השני בסבב | `omni_prod/model_gateway.py:297-330`; `omni_prod/attempt_ledger.py:58-79`; `write-env.sh:179` | `git diff --stat 97d71391 origin/claude/turn-on-upgrades -- tests/test_prompt_cache.py tests/negative_controls/prompt_cache.json` ריק. **לא נבדק:** ריצה חיה |
| 4 | Agentic Repair | **כבר ממומש** | הענף שינה 30 שורות (`step_prompt` מחזיר טקסט ונקודות שבירה); כולן ב-main | `omni_prod/agentic_repair.py:194-198`, `:262-267` | `absent_in_main = 0` בהשוואת שורות |
| 5 | Site Planning | **כבר ממומש + מופעל** | `OMNI_SITE_PAGES` על בסיס `site_plans.json`, "אתר רב-עמודי רק כשהבקשה מצדיקה"; ב-main כבר גם בצוות האתר | `omni_prod/site_content/__init__.py:14`, `:82`, `:130`; `omni_prod/section_library/site_plan.py:27`, `:122-136` | `git log -S"OMNI_SITE_PAGES"`: ראשון `5477ef87` (#628), אחריו `97d71391` |
| 6 | Visual Review | **הוחלף במימוש מתקדם** | בקרת `owner_visual_review.json` של הענף דורשת `image_models=(SONNET,)`. ב-main `(SONNET, GEMINI_FLASH)` (הבעלים אישר את Gemini 2026-12-11 ב-`inbox/016`), ולכן 6 שורות בקרה שונות ב-main (כנראה בעקבות האישור, לא נבדק קומיט מקשר) | `omni_prod/stage_routing.py:76`; `omni_prod/g_apple/reviewers.py:55-88`; `omni_prod/design_review.py:60` | `inbox/016-2026-12-12-owner-time-money-quality.md`, סעיף "Provider approval" |
| 7 | Attempt Ledger | **כבר ממומש** | הקובץ זהה לענף: ההפרש בין קצה הענף ל-main ריק | `omni_prod/attempt_ledger.py:58-79`, `:110` (`cached_tokens`) | `git diff origin/main origin/claude/turn-on-upgrades -- omni_prod/attempt_ledger.py` ריק |
| 8 | Logo Generation | **כבר ממומש (ללא שינוי סכמה)** | `LogLedger`: הוצאת הסקיצות היא שורת לוג ורישום בבריף, לא שורת ספר. הקובץ זהה לענף | `omni_prod/brand_logo/spend_log.py`; חיווט ב-`omni_prod/investor_app.py:2470-2471` | `git log -S"class LogLedger"`: ראשון `97d71391` |
| 9 | Credit Monitoring | **הוחלף במימוש מתקדם** | הענף: `active_alerts(pool, env, rows, spend)`. ב-main נוסף `cycles` (מחזורי חיוב) ותיקון NameError בלוג (#759). מסלול הבעלים קיים | `omni_prod/credit_alert.py:55`, `:124`; `omni_prod/routed_gateway.py:362-370`; `omni_prod/investor_app.py:4884-4897`; `omni_prod/assets/app.js:1396` | `tests/tenant_isolation_routes.json` מצהיר על המסלול (שורה אחת, נוסח עדכני) |
| 10 | Asset Generation | **אין בענף; ב-main מימוש עצמאי** | אף קומיט בענף אינו נוגע ביצירת נכסים, מלבד לוג ההוצאות של סקיצות הלוגו (סעיף 8). יצירת תמונות/אמנות משחק נבנתה במקום אחר ב-main | `omni_prod/providers/google_image.py`, `omni_prod/brand_logo/sketcher.py`; `write-env.sh:150-162` | `git ls-files \| grep -i asset_gen` ריק (אין מודול בשם זה); אין מה להעביר |
| 11 | Full Page Review | **כבר ממומש + מופעל** | `OMNI_REVIEW_FULL_PAGE=on`: הסוקרים מקבלים כל עמוד באתר שלם | `omni_prod/g_apple/reviewers.py:55`, `:88`; `omni_prod/g_apple/__init__.py:148`; `omni_prod/design_review.py:60`; `omni_prod/investor_app.py:931` | `write-env.sh:179` |
| 12 | Product Completion (G-APPLE) | **כבר ממומש + מופעל** | `OMNI_APPLE_COMPLETION=on` משלים פלטה מתחת לארבעה צבעים | `omni_prod/g_apple/__init__.py:23`, `:42-49`, `:306` | `write-env.sh:179` |

## 5. סיווג הקבצים ששונו (35 קבצים שאינם הצהרות)

| קובץ | הפרש מול main | סיווג |
|---|---|---|
| `omni_prod/attempt_ledger.py`, `provider_usage.py`, `brand_logo/spend_log.py`, `section_library/site_plans.json` | אין | כבר ממומש |
| `tests/test_prompt_cache.py`, `test_logo_spend_log.py`, `test_credit_alert.py`, `test_logo_picker.py`, `test_site_pages_route.py`, `test_m5_llm_usage_evidence.py` | אין | כבר ממומש |
| `tests/negative_controls/prompt_cache.json`, `logo_photos.json` | אין (`logo_photos.json`: שורה אחת שהוסרה בענף קיימת עדיין ב-main) | כבר ממומש |
| `omni_prod/agentic_repair.py`, `model_gateway.py`, `routed_gateway.py`, `model_catalog.py`, `stage_routing.py`, `credit_alert.py`, `worker_tasks.py`, `investor_app.py`, `site_content/__init__.py`, `section_library/site_plan.py` | main מתקדם יותר | הוחלף במימוש מתקדם |
| `infra/worker-host/write-env.sh`, `model-catalog.json` | main מתקדם יותר (דגלי משחקים, Google, צוות אתר) | הוחלף במימוש מתקדם |
| `omni_prod/assets/app.js`, `index.html` | main מתקדם יותר | הוחלף במימוש מתקדם |
| `tests/negative_controls/owner_visual_review.json`, `stage_routing.json`, `turn_on_upgrades.json`, `site_structure.json`, `tests/test_stage_routing.py`, `test_turn_on_upgrades.py`, `tenant_isolation_routes.json` | main מתקדם יותר | הוחלף במימוש מתקדם |
| `STATUS.md` (+30), `TASKS.md` (+3) | main כתב מחדש (הקצה חסר 1493 שורות של STATUS.md שיש ב-main) | תיעוד כתוב ביד; אין העברה |
| 12 קבצי `docs/identity/declarations/deletion-*.json` | כולם קיימים ב-main | כבר ממומש |

הערה: "main מתקדם יותר" נקבע מכך שהשורות שהענף הוסיף ואינן ב-main הן ביחס זעום (סעיף 2 שורה 5), ושההפרש של קצה הענף מול #640 ריק.

## 6. מה שנשאר פתוח (לא קוד שחסר)

| פריט | סיווג | ראיה / מקור |
|---|---|---|
| קריאות מטמון: `cached_tokens>0` בבנייה חיה | **דורש בדיקות (חיות)** | `STATUS.md:894`, `:1336`, `:1446` (שאילתת הקבלה). לא הורצה כאן: אין גישה למסד, וגם אסור |
| קריאות Opus/Fable בבנייה מנותבת | **דורש בדיקות (חיות)** | `STATUS.md:894`, `:1336` (אפס קריאות רשומות בחלון הבדיקה) |
| Fable ו-Opus מסומנים `stage_only` ולא פעילים לכולם | **כבוי לכולם חוץ מהבעלים (בכוונה)** | `infra/worker-host/model-catalog.json:172,191`; `stage_routing.py:6-8` |
| הרחבת ניתוב השלבים מעבר לחשבון הבעלים (`all`) | **ממתין להחלטת בעלים** | הקוד אין בו `all` (`stage_routing.py:6`); `CLAUDE.md` סעיף 6 |
| קבלת "כן ולא אחרי" (אמנות משחק) | **ממתין להחלטת בעלים** | `inbox/016`, סעיף "Further decisions", מסומן שם כדו-משמעי |
| CI של main `ea93f598`: `deploy` נכשל, `test` ו-`browser-tests` בתור | **דורש בדיקות** (לא מצב ירוק) | `gh api repos/Shayfly/desktop-tutorial/commits/ea93f598…/check-runs` |

## 7. המלצה לבעלים

1. **אין מה למזג ואין מה לשחזר** מהענף. אפשר לסגור את `claude/turn-on-upgrades` כמיושן; המחיקה היא החלטת בעלים (CLAUDE.md סעיף 1) ולא בוצעה כאן. הקצה `9d4eb3a9` ניתן לשחזור ממנו.
2. מה שחסר הוא **בנייה חיה אחת** לבעלים, במסגרת תקרת 25$ ו-90 דקות (`inbox/016`), ובה שתי בדיקות: סכום `cached_tokens` בשאילתה של `STATUS.md:1446`, ושורות `task_attempts` עם `claude-opus-5-5`/`claude-fable-5-2`. נקודת הכסף היא החלטת בעלים ולא הופעלה.

## 8. מגבלות המיפוי

- לא הורצו בדיקות מוצר (הוראה: קריאה בלבד); סימון "כבר ממומש" מסתמך על זהות עצים וקוד, לא על ריצה.
- שיבוץ הקומיטים לקבוצות בסעיף 3 לפי נושא ההודעה ולפי הקבצים; אין לו קומיט-אל-קבוצה בדוק פרט לצד קבצים.
- סטטוס הפריסה בפועל לא נבדק; מקור: `STATUS.md:894` (deploy `46832780871`, 2026-12-02). לא אומת מול הפרודקשן.
