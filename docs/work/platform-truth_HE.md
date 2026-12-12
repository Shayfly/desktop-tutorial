# רשימת אמת: מה הפלטפורמה בונה באמת (origin/main ac649483, 2026-12-11)

כל הפניה היא `path:line` ב-origin/main (נקרא עם `git show`, בלי checkout). "UNKNOWN" = לא נבדק או לא ניתן לאימות מהקוד. הקוד מראה מה *מתוכנן ומוגדר*; מה שרץ בפועל בייצור תלוי במשתני סביבה שלא נקראו משם (נאמר במפורש בכל מקום רלוונטי). כל מספר שורה של `STATUS.md` במסמך זה נכון ל-`ac649483` בלבד; ה-PR הזה מוסיף 7 שורות בראש `STATUS.md`, ולכן בענף הזה כל מספר כזה גדול ב-7.

## 1. סוגי פלט

הסיווג: `omni_prod/intake/families.py:13` מגדיר 9 משפחות: web_app, website, mobile_app, game, ai_agent, automation, api_integration, media, 3d_experience.
`families.py:17`: `EXECUTABLE = {'web_app','website','game'}`. רק אלה "ניתנים לביצוע". כל השאר מזוהים, מתוכננים, ונדחים.

| סוג | מצב | מקור |
|---|---|---|
| website (אתר תדמית/עסקי) | אמיתי, פתוח לכולם | `families.py:24` (_ALWAYS_EXECUTABLE) |
| web_app (אפליקציית ווב) | אמיתי, פתוח לכולם. מה שהיא יודעת לעשות (התחברות, תשלום וכו') מוגבל, ראו סעיף 2 | `families.py:24` |
| game (משחק 2D) | מוגבל לחשבון הבעלים בלבד. ברירת המחדל `off`; `OMNI_OUTPUT_GAME=off\|owner\|all`. `owner` = חשבון שי המקודד קשיח | `families.py:15-23`, `feature_flags.py:28,41-50`; ב-worker: `infra/worker-host/docker-compose.yml:82` (ברירת מחדל off) ו-`STATUS.md:723,797` (write-env.sh כותב `owner`) |
| game3d | אין. משפחת `3d_experience` נדחית. אין בכלל `game2d`/`game3d` כשמות משפחה: יש `game` אחד, שמיוצר רק כ-2D (KINDS = platformer, shooter, match, runner: `game_kit/schema.py:12`) | `output_profile/__init__.py:129-131` |
| mobile_app / אנדרואיד / iOS | נדחה. אין בנייה נייטיבית, חתימה או חנות | `output_profile/__init__.py:117-119` |
| PWA | אין סוג כזה. ההפניה היחידה בטקסט הדחייה: "אפליקציה שנפתחת בטלפון בלי להתקין, אפשר להוסיף למסך הבית". לא נבדק שנבנה manifest/service worker: UNKNOWN | `output_profile/__init__.py:119` |
| SaaS | אין משפחה כזו. `target.saas` קיים כמפתח ב-`capability_registry.py:23` בלבד. בפועל SaaS = web_app, והתחברות חסומה (סעיף 2) | `capability_registry.py:23` |
| ai_agent / automation / api_integration / media (שיר, וידאו, מוזיקה) | נדחים | `output_profile/__init__.py:114-128` |

**איפה טקסט הדחייה.** שני מקומות, שניהם בעברית/ערבית/אנגלית:
- `omni_prod/output_profile/__init__.py:109-132` (`_UNSUPPORTED`): משפט "X עוד לא. כן: אתר או אפליקציה שנפתחים בטלפון ובמחשב, בלי להתקין כלום". זה מה שהלקוח רואה בתור הראשון (הנתב A0).
- `omni_prod/planning/feasibility_words.py:117-123` ("product family"), `:124-130` ("sign-in"), `:131-136` (אינטגרציות), `:137-` (code-writing model). הטבלה היא "מה חסר / למה / מה הלאה" לכל ממצא של `planning/feasibility.py`.
- שער היתכנות: `planning/feasibility.py:69-73` מחזיר UNSUPPORTED למשפחה שאינה ב-`executable_for(account)`.

חשוב: מילות הדחייה נבחרות לפי regex ב-`families.py:120-146` (למשל 'android', 'תלת מימד'). בהיסטוריה היו שגיאות סיווג (שיר מול "ישיר": `families.py:66-70`), ובסטטוס `STATUS.md:52` מוזכר שהוסר "implicit Android intent" למילה גנרית "אפליקציה". התיקון מוזג כ-#717 (c21a439f), אחרי העוגן `ac649483` (נבדק 2026-12-12 מול origin/main).

## 2. יכולות מול "אין ספק" (provider)

השער `planning/feasibility.py:83-95` בודק סטטוס של סוכן ברישום. מ-`AGENT_OS_REGISTRY.json`:
- `identity_auth_agent`: `NOT_IMPLEMENTED`, "generated-app auth is not generated or verified" (`AGENT_OS_REGISTRY.json:285-300`).
- `integration_agent`: `NOT_IMPLEMENTED`, "no generated-app integration path" (`AGENT_OS_REGISTRY.json:303-318`).

| יכולת באתר/אפליקציה שנבנים | ספק? | מקור |
|---|---|---|
| התחברות / תפקידים (mode simple/roles) | אין. חסום (BLOCKED) | `feasibility.py:83-89`, `feasibility_words.py:124` |
| תשלומים / סליקה | אין. חסום | `feasibility.py:30,90-95`, `feasibility_words.py:131` |
| שליחת מייל | אין | `feasibility_words.py:132` |
| SMS / וואטסאפ (הודעות) | אין. (כפתור קישור וואטסאפ בעמוד כן קיים: `section_library/__init__.py:304`) | `feasibility_words.py:133` |
| מפות | שער אינטגרציה "maps" חסום; אבל ספריית הסקשנים כוללת מפה (Leaflet מקומי, נטען עצלות) | `feasibility_words.py:134`, `section_library/open_resources.py:30-31` |
| יומן | אין | `feasibility_words.py:135` |
| AI בתוך האתר | אין | `feasibility_words.py:136` |
| טפסים / DB באתר שנבנה | UNKNOWN. אתר תוכן בנתיב הספרייה מקבל `app.py` קבוע GET-בלבד (`site_content/__init__.py:5-8`); טופס שמירת נתונים לא אומת. `target.database` קיים כמפתח בלבד (`capability_registry.py:25`) |
| תמונות | יש ספק: `providers/image_provider.py`, `providers/google_image.py`, `providers/unsplash.py`; הפעלה מותנית בתקציב ובמתג עלות חיצונית (`game_kit/art.py:21-24`) |
| וידאו / מוזיקה | אין ספק. `PRODUCTION_PROVIDERS = ()` ריק בכוונה; כל פנייה זורקת `MediaProviderNotConfigured` | `intelligence/media_providers.py:25-27,59` |
| 3D (mesh/texture) | מפתחות קיימים (`capability_planner.py:26-27`, `providers/http_media_provider.py:24-25`), אין ספק מוגדר ואין סביבת הרצה 3D (`output_profile/__init__.py:129`) |
| קול (tts/sfx) | מפתחות קיימים (`capability_planner.py:22-24`). ספק בפועל: UNKNOWN. צליל במשחק מגיע מ-`game_kit/layers/20-sound.js` (קוד קבוע) |

**cost_quote_unknown.** כשלדרישה (capability key) אין מחיר/ספק משויך, `creator_plan.py:96,123,152-155` מחזיר חוסם `cost_quote_unknown` ("BLOCKED_PROVIDER_OR_QUOTE"). הלקוח רואה: "לחלק ממה שביקשתם עוד אין מחיר, ולכן אי אפשר להתחיל לבנות" (`assets/app.js:160`). בהרצה: `capability_executor.py:484` זורק "no provider assignment for required capability". המתכנן: `capability_planner.py:19-28` ממפה סוג נכס לכל מפתח מדיה, ומפעיל אותו רק אם התוכנית היצירתית מבקשת (`:17-18`).

## 3. מאיפה בא הפלט (השאלה המרכזית)

### 3א. אתר עסקי בעברית: שני נתיבים

**נתיב ספרייה (section_library), ברירת המחדל לאתרי תוכן.** `infra/worker-host/docker-compose.yml:78`: `OMNI_SITE_LIBRARY: ${OMNI_SITE_LIBRARY:-on}`. (קוד: ברירת מחדל `off`, `site_content/__init__.py:285`; בייצור ה-worker כותב `on`). `STATUS.md:190,641`: `OMNI_SITE_PAGES=on` בייצור.
`site_content/__init__.py:1-6`: "המודל כבר לא כותב app.py או HTML. הוא כותב את הטקסט כמסמך JSON אחד; הפלטפורמה מרנדרת את ספריית הסקשנים דטרמיניסטית".
`section_library/__init__.py:3-5`: "אתרים עסקיים נכתבו מאפס על ידי המודל בכל פעם ויצאו חשופים... המודל מרכיב סקשנים מעוצבים וממלא בתוכן הלקוח".

מה קבוע (ידני, זהה בין לקוחות):
- **12 סוגי סקשן**: hero, stats, services, pricelist, gallery, about, team, process, cta, testimonials, faq, contact (`section_library/__init__.py:835-837`, `ORDER`).
- **4 כיווני עיצוב** (formal, warm, bold, elegant), משנים hero/panel/cards, "never the structure" (`section_library/directions.json` מפתח `directions`; `section_library/__init__.py:21-23`).
- **10 פלטות** (hearth, retreat, crimson, boutique, counsel, clinic, trade, energy, blush, studio), כל אחת עם: כיוון, מיקום תמונות, גופן כותרת, "voice" (הנחיית טון למודל) ורשימת סקשנים קבועה (`directions.json` מפתח `palettes`). מיפוי כיוון: counsel,clinic=formal; hearth,retreat=warm; trade,energy,crimson=bold; blush,boutique,studio=elegant. דוגמה: `counsel` = formal, split, 'Frank Ruhl Libre', סקשנים: hero, services, about, process, faq, cta, contact.
- **4 מיקומי תמונה**: full, fixed, split, grid (`directions.json` מפתח `placements`). כלומר 10 פלטות x 4 כיוונים נותנים ביחד **רק 10 צירופי כיוון+מיקום+גופן** בפועל (כל פלטה ממופה לכיוון אחד ולמיקום ברירת מחדל אחד).
- **32 קטגוריות עסק -> 10 פלטות** (`omni_prod/vertical_palettes.json`: 10 palettes, 32 categories). "הצבע של אתר שהלקוח לא ציין צבע נקבע מהקטגוריה" (`vertical_palettes.json` `_about`).
- **תוכנית אתר רב-עמודי**: 4 סוגים: restaurant, shop, office (5 עמודים כל אחד), landing (0) (`section_library/site_plans.json` מפתח `kinds`). רק בדגל `OMNI_SITE_PAGES=on` ורק לבקשה שמבקשת כמה עמודים (`site_content/__init__.py:9-14`).
- **זוגות גופנים** (נתיב הספרייה קורא אותם, `site_content/__init__.py:32-33`): `omni_prod/typography/font_pairs.json`: 13 זוגות לעברית (12 לערבית, 12 ללטינית), 4 טונים (formal/warm/bold/elegant), 62 משפחות גופן. בפועל לאתר עברי = בחירה מתוך 13 זוגות.
- CSS אחד (`library.css`) לכל הסקשנים, בנוי על חוזה G-APPLE: טוקנים בלבד, גריד 8, שני משקלים, רדיוס אחד (`section_library/__init__.py:15-17`).
- דף ההדגמה היחיד: `section_library/demo_law_firm.py`.

מה כתוב חופשי על ידי מודל: **רק הטקסט** (JSON של קופי). `site_content/agents.py:159-183` (`_CONTENT_SYSTEM`): "You write COPY ONLY ... the platform designs and renders the page and fills every fact itself". אסור למודל לכתוב טלפון/מייל/כתובת/שעות/קישור/מחיר, שם אדם/תואר/עיר/דירוג שהלקוח לא כתב, מספרים שהלקוח לא כתב, מילות עליונות ("הטוב ביותר"). המטרה (בטיחות עובדתית) היא גם הסיבה שהטקסט חייב להיות זהיר, ולכן גנרי.

**למה התוצאה נראית זהה בין לקוחות** (מסקנה מהקוד, לא נמדדה על פלט בפועל: UNKNOWN כמותית):
1. מבנה דף קבוע מרשימה של 12 סקשנים ו-10 רשימות סקשנים פר-פלטה. עסקים שונים באותה פלטה (למשל מספרה וקוסמטיקה, ושניהם blush) מקבלים אותו שלד, אותו כיוון, אותו גופן כותרת, אותו מיקום תמונה.
2. סט עיצוב סגור: 4 כיווני אמנות, 10 פלטות, 4 מיקומי תמונה.
3. המודל לא מעצב ולא מחליט על מבנה, ובנוסף נאסר עליו להמציא עובדות. הוא מקבל "voice" אחד לכל פלטה (למשל counsel: "ענייני, מדויק ומרגיע: משפטים קצרים, בלי סופרלטיבים..."). כשהלקוח נתן מעט תוכן, הסקשן פשוט לא מרונדר (`section_library/__init__.py:8-10`) והדף מצטמצם.
4. כל קוד האתר קבוע: `app.py` GET-בלבד וטסטים קבועים (`site_content/__init__.py:5-7`).

**נתיב legacy (המודל כותב קוד ו-HTML מאפס).** נבחר כשאחד מהתנאים מתקיים (`site_content/__init__.py:285-361`): דגל כבוי; חשבון לא ברשימה; הבקשה אינה "תוכן בלבד" (כלומר יש אפליקציה); לא עברית; חלון שהספרייה לא מרנדרת; מיקום תמונה שאינו hero/story; יותר מתמונה אחת; בקשה "מעבר לעמוד אחד" (תמונה לכל פריט, עמוד לכל פריט); משחק. כאן הפלט נכתב חופשית על ידי מודל הקוד, ונשפט ע"י ארבעה שערים (QA טקסט, ויזואלי, דפדפן, קבלה התנהגותית: `output_profile/__init__.py:94-96`). מה שלא נמדד: איזה אחוז מהבניות בפועל הולך לכל נתיב. UNKNOWN (דורש שאילתת קריאה-בלבד על `build_jobs.evidence_json`; לא רצה כאן).

### 3ב. משחק (בעלים בלבד)

- **הארכיטקט דטרמיניסטי, בלי מודל** (`game_kit/builder.py:5`).
- **מודל אחד כותב "הגדרת משחק" JSON, לא קוד** (`builder.py:6,36-49`, `_SYSTEM`): מבחר kind מתוך 4, כותרת, שפה, טקסטים, פלטה (6 צבעים), מהירות/קפיצה/חיים, זמן, צליל, seed, ושלבים (platformer: עד 10 מפות של תווים; shooter: גלים; match: רשת 5-8; runner: אורך/קצב מכשולים). "A tested engine plays what you describe".
- **מנוע המשחק קבוע**: `game_kit/runtime.js`, `layers/10-effects.js`, `layers/20-sound.js`, `assemble.py`. כל המשחקים רצים באותו מנוע.
- **5 דוגמאות קבועות** ב-`game_kit/samples/`: platformer ("הקופץ הקטן"), rider ("דוהרים בגבעות"), match ("שלוש בשורה"), runner ("רץ בלי סוף"), shooter ("משמר הכוכבים"). `rider` (schema /3) מנוצח בבדיקה אך המודל לא מתבקש לבחור בו: "the prompt names four", ב-`builder.py:138-139`. כלומר **4 סוגי משחק זמינים** (שלושה עם ז'אנר מוכר + אחד 'match').
- **אמנות**: `OMNI_GAME_ART=procedural` (ברירת מחדל, ב-docker-compose `:83`) = פיקסל-ארט דטרמיניסטי מ-seed ופלטה, בלי מודל ובלי עלות (`game_kit/art.py:9-12`). רק עם `=provider` נקרא ספק התמונות, 5 תפקידים (רקע, שחקן, אויב, פריט, קרקע).
- **בדיקה**: `game_kit/probe.py` משחק את המשחק בדפדפן אמיתי (`game_kit/__init__.py:1-2`).
- המשמעות: כל משחק הוא אחד מ-4 תבניות מנוע עם פרמטרים שהמודל בוחר; הבדלים בין לקוחות = מפה/ערכים/צבעים/כותרות.

## 4. איזה מודל/סוכן עושה כל שלב, ומה נאמר לו

המודל ל**חשבון רגיל** נבחר ב"ניתוב עלות-תחילה": המודל הזול ביותר שעובר רף איכות (`infra/worker-host/README_HE.md:48`, `routed_gateway.py:632-650`). הרף למשימה: conversation 85/70, codegen 85 (70 לקלאס LIGHT), review 85/70 עם דרישת אי-תלות מ-codegen (`intelligence/task_policy.py:116,137,141,156`). הקטלוג (`infra/worker-host/model-catalog.json`) כולל פעילים: gemini-3.1-flash-lite (70), gemini-3.5-flash-lite (70), gemini-3.8-flash (85), gpt-6-luna (70), gpt-6.1-sol (90), claude-sonnet-5-5 (92). מושבתים (quality 0): opus-5-5, fable-5-2, haiku-5-5 ועוד. **איזה מודל קיבל בפועל בנייה מסוימת של לקוח: UNKNOWN** (תלוי במפתחות ובמחיר ברגע הריצה; נשמר ב-evidence של הבנייה).

**חשבון הבעלים בלבד** (`OMNI_STAGE_ROUTING=owner`, `stage_routing.py:1-70`): architecture = Fable-5-2 (fallback Opus); codegen = Opus-5-5 (fallback Fable); review = Opus (טקסט), Sonnet-5-5 (עם תמונות); repair = Sonnet בקריאה הראשונה, Opus מהשנייה. הבעלים ויתר על אי-תלות הסוקר (`stage_routing.py:26-27,94`). שימו לב: כלומר הבעלים רואה איכות אחרת מזו שלקוחות רואים.

| שלב | מי | מה נאמר לו (מקור) |
|---|---|---|
| קבלה/Intake | מפרש LLM (`intake/interpreter.py:430`) + `intake/conversation_agent.py`, מפקח השיחה `conversation/supervisor.py` | "Extract software-product requirements from a customer message. Most customers write Hebrew...". מחזיר JSON: language, product_family (9 משפחות), proposals עם evidence מצוטט, requirements, reply, semantic_decisions (`interpreter.py:430-439`). גרסת פרומפט `intake-prompt/8-json-first` (`:194`) |
| ארכיטקט | `product_architect.py:360` (`ProductArchitect`); בנתיב הספרייה מוחלף בארכיטקט דטרמיניסטי; במשחק `GameArchitect` ללא מודל | נתיב ספרייה: אין שיקול דעת של מודל במבנה. UNKNOWN לפרומפט הארכיטקט של legacy: לא נקרא |
| עיצוב | כיוון/פלטה/גופן: דטרמיניסטי מ-`vertical_palettes.json` + `directions.json` (לא מודל) | הצבע נקבע מהקטגוריה; ציון הלקוח גובר |
| קופי | מודל (`site_content/agents.py:159`) | "COPY ONLY ... one JSON" וכללי העובדות לעיל; תיקון: `_CONTENT_REPAIR_SYSTEM :190` (מחליף מחרוזות מסוימות בלבד) |
| קוד | נתיב ספרייה: אין מודל קוד, `app.py` קבוע. Legacy: מודל codegen. משחק: מודל אחד כותב JSON (`game_kit/builder.py:36`) | |
| QA קוד | `product_review.py:57` | "You are the QA Verifier... You did not write this code... Report only real problems you can point to... blocking/advisory" |
| QA חזותי (מנהל אמנות) | `design_review.py:27` | "Senior product designer... two screenshots (desktop 1440x900, mobile 390x844) of the FIRST SCREEN... as a demanding art director: hierarchy, spacing, typography RTL, colour, imagery"; מחזיר score 0-100 וממצאים |
| סוקרי G-APPLE | `g_apple/reviewers.py:30-53`: typography_layout, brand_category | typography: "one clear hierarchy... any cut/overlap"; brand: "does this page belong to THIS business?... A page that could be any business with the name swapped has no marks". כל אחד רואה רק את המסך הראשון (`:50`) |
| בדיקות לא-מודל | `behavior_acceptance`, `browser_probe`, `visual_qa`, `game_kit/probe` | `output_profile/__init__.py:94-96` |

## 5. באגים חיים ידועים

1. **"עדכן את הבקשה" (updateRequest) / "כן, זה נכון" (actApproveSpec) לא מגיבים.** מקורות הכפתורים:
   - "עדכן את הבקשה": `assets/app.js:2047-2049`. לחיצה: אם `S.disc` אמת, `beginBriefEdit()`; **אחרת רק `chatInput.focus()`**, בלי שום הודעה. אם אין `S.disc`, המשתמש רואה "כלום קרה". זה מועמד לגורם, אך **לא אומת בדפדפן או בייצור: UNKNOWN**. תווית הכפתור: `app.js:2522`.
   - "כן, זה נכון": `app.js:2987-2990` (כרטיס שיחה) ו-`:2037-2042` (בלוק החסימות). שניהם עוברים דרך `sendChat` (`:2873`) ש**חוזרת בשקט** ב-`if (chatBusy || !S.projectId) return;` (`:2874`): אם `chatBusy` תקוע על true, או `projectId` ריק, הלחיצה נבלעת בלי הודעה. `chatBusy` מתאפס רק ב-`finally` (`:2911`), כך שבקשה שלא חוזרת אף פעם מנעילת הכפתור. אין timeout גלוי בקוד שנקרא ב-`sendChat` מעבר ללולאת retry (`:2889-2896`). הקשר לדיווח של הבעלים: UNKNOWN (לא שוחזר).
   - כפתור "כן, זה נכון" גם מושבת (`disabled: incomplete`) כשפסקת עובדות לא שלמה ואין סימון `canonAck` (`:2984,2987`): כפתור אפור נראה "לא מגיב". זו התנהגות מתוכננת.
2. **`ASK_LABEL_WITHOUT_QUESTION`**: `conversation/supervisor.py:1543-1563` (`_label_carries_its_question`). כשהתשובה מסתיימת בתווית "שאלה אחת לפני שנמשיך:" ואין שאלה ב-`turn.questions`, נרשם error ללוג והתווית נחתכת (או מוחלפת ב-`T['nothing']`). זה *המגן* מפני הבאג של 2026-11-16 ("השאלה הריקה", `:1545-1547`), לא הבאג עצמו. הופעת השורה בלוג = השורש (תור בלי שאלה) עדיין קורה. מספר ההופעות בייצור: UNKNOWN (לא נשלף לוג).
3. **תשובה חופשית "מעולה" / "מעולה, קדימה" לא מזוהה**: `STATUS.md:57` (נכתב 2026-12-08): על PR #699 head 4a79e227, אחרי בריף שלם, "yes" עובר לאישור המפרט, אבל "מעולה" ו"מעולה, קדימה" חוזרים על שאלת ה-content-only. `STATUS.md:58-60`: תיקון 436b526b נכתב (מקבל רק לאחר הצעה קודמת באותה גרסה עם content_only=yes), נבדק מקומית (189 טסטים), אך **חסום לשחרור** בגלל כלל בעלות נתיב `supervisor.py` וממתין ל-CI/אישור/פריסה. עדכון 2026-12-12: התיקון 436b526b מוזג לפני העוגן (`git merge-base --is-ancestor 436b526b ac649483` אמת), כך שהסעיף "חסום לשחרור" כבר לא נכון בעוגן.
4. הערה: `STATUS.md:52` מזכיר משימה "הסרת כוונת Android משתמעת ממילה גנרית 'אפליקציה'". סטטוס מיזוג: מוזג כ-#717 (c21a439f) אחרי העוגן `ac649483`.

## הערות/מה לא נבדק
- לא נבדקו משתני סביבה חיים בייצור (Vercel/worker). הערכים לעיל הם ברירות מחדל בקוד/compose ותיעוד ב-STATUS.md.
- לא נשלפו בניות אמיתיות מ-Neon (קריאה-בלבד אסורה בהוראה זו), ולכן "זהות בין לקוחות" היא מסקנה מהמבנה ולא מדידה. מדידה אפשרית: להשוות `build_jobs` של N אתרים באותה פלטה.
