# מפת ראיות V10: תיקון עצמאי, מעבדת איכות וסתירות פרומפט-שער

מקלאוד קוד (סשן מיפוי, קריאה בלבד). תאריך: 2026-12-19. בסיס: main `ea93f59` (#808).
מסמך זה הוא מיפוי ראיות בלבד. לא שונה קוד מוצר, לא נגעתי בכסף, בתמחור, בסכמה, בספק, ב-Neon או במסד ייצור, ולא במנגנון הבנת הכוונות (מוקפא).

## 0. הסתייגויות שחובה לקרוא

1. **טקסט תוכנית V10 (סעיפים 3, 15, 16) אינו במאגר.** חיפשתי "V10", "8 שכבות", "plan V10" ב-`docs/`, `inbox/` ובקובצי השורש. `V10_RECOVERY_AND_PARITY_HE.md` הוא מסמך אחר. לכן **שמונה שכבות הבדיקה והניקוד של סעיף 16 לא נבדקו מולם**: בסעיף ב' מופיע מצאי שכבות גנרי, והשוואה שורה-מול-שכבה תיעשה כשהבעלים או המתזמר יעבירו את הטקסט. לא המצאתי שכבות.
2. **PR #794 עדיין פתוח (draft, HOLD, לא ממוזג)**, ו-main לא כולל את תיקוניו. "אחרי PR 794" בסעיף ג' פירושו: מה ש-#794 לא מכסה (פריטים 7, 8, 9, 10, 15, 16, 17, 19, 20; פריט 18 רק דווח שם). אם #794 לא ימוזג, הסתירות שלו נשארות פתוחות גם ב-main.
3. **ראיות ייצור נלקחו ממסמכים בלבד** (`STATUS.md`, `TASKS.md`, `smoke/*`, `docs/*`), בלי Neon. מספרי הייצור ב-`STATUS.md` נשלפו בעבר בקריאה בלבד על ידי סשנים אחרים ולא אומתו מחדש כאן. "לא נמצאה ראיה" פירושו שלא נמצאה במסמכים, לא שהתקלה לא קרתה.
4. הממצאים נאספו על ידי שלושה סוכני קריאה; בדקתי בעצמי ידנית את הציטוטים המרכזיים (`autonomous_core.py:252-260`, `worker_tasks.py:1386-1397`, `worker_tasks.py:764`, `model_gateway.py:542-544`, `output_continuation.py:22`, `site_content/agents.py:68`, `page_developer.py:42`, `skills_runtime.py:143,875,894,976`, `quality_gate.py:77`, `autonomous_agents.py:114-115`, `dependency_policy.py:18-19`, `a11y_alt_text/probe.py:10-14`). שאר מספרי השורות נקראו על ידי הסוכנים ויש לאמת אותם לפני שמשימת מימוש נשענת עליהם.

## א. תיקון עצמאי: איפה בנייה נכשלת וכיצד מטופלת

הלולאה החיה: `omni_prod/autonomous_core.py` ‏`_build()` (שורות 521-881). עד 6 סבבי תיקון למוצר (`investor_app.py:991`), למשחקים `OMNI_MAX_REPAIR_ROUNDS` ברירת מחדל 6 (`worker_tasks.py:2227,2256`). `repair_loop.py` ו-`orchestrator.py` הם עוזר גנרי שמיובא רק מ-`acceptance_pipeline.py` ו-`staging_simulation.py`; לא טופל כנתיב חי.

### א1. לולאות תיקון שחוזרות עם אותה שגיאה / בלי החלפת אסטרטגיה

| # | נתיב:שורה | מה קורה | ראיה בייצור (מסמכים) |
|---|---|---|---|
| 1 | `autonomous_core.py:160-208,609-610,688-694`; `worker_tasks.py:1386-1397` | `_strategy_step` / `_other_failures_first` (החלפת יעד) פועלים רק כש-`engine.repair_strategy` דלוק. `install_build_rescue` מדליק אותו רק לחשבון הבעלים עם `OMNI_BUILD_RESCUE=owner`, ברירת מחדל כבוי. לכל לקוח אחר הלולאה חוזרת על אותן כשלים באותו סדר. | `STATUS.md:267` (bld_590d9bc2: `verification_failed` אחרי 6 סבבים, 2610 שנ', ai_cost 8.089495, בכל סבב הכשל הראשון הוא אותה בדיקה A26), `STATUS.md:269`, `TASKS.md:26` |
| 2 | `autonomous_core.py:252-260,852-864` | זיהוי "אותו כשל" משווה frozenset מדויק של (acceptance_id, message), ורק מול הסבב המאומץ הקודם. נוסח הודעה משתנה או שינוי בקבוצה עוקפים את הזיהוי. `no_progress_retries` ברירת מחדל 0 (1 במוצר ובמשחקים: `investor_app.py:993`, `game_free/builder.py:436`, `game_kit/builder.py:553`); "הזדמנות שנייה" רק מוסיפה הערת טקסט ואינה משנה אסטרטגיה. | `STATUS.md:267`; `STATUS.md:1283` (30 ימי ייצור עד 2026-12-04: 48 בניות עם סבבי תיקון: 14 `no_progress_repository_unchanged`, 7 `no_progress_same_failure`, 4 `max_repair_rounds`, 2 `no_progress_repository_cycle`, 20 עברו); `STATUS.md:3432-3435` |
| 3 | `autonomous_core.py:831-851` | מועמד גרוע נזרק, חוזרים לגרסה הטובה, והסבב הבא מקבל אותה רשימת כשלים. עצירה רק אחרי 2 מועמדים נזרקים עם אותה חתימה. | `STATUS.md:269`; `STATUS.md:2232` (bld_cb2d1b90: כל ששת התיקונים נזרקו) |
| 4 | `modifier_engine.py:253-297` (`run_free_repair`) | לולאה חלשה: עוצרת בכשל זהה ראשון (285-287), בלי הזדמנות שנייה, בלי החלפת אסטרטגיה, בלי `repair_trace`; patch ריק ראשון עוצר מיד (256-258). | `STATUS.md:1287` (מעקב פתוח) |
| 5 | `autonomous_core.py:754-776,787-806` | עריכת בדיקה/תוכנית שנדחתה מקבלת סבב אחד נוסף ואז עצירה. אם המודל חוזר על העריכה, הבנייה מסתיימת. | `STATUS.md:1281-1284`; `docs/identity/allowed-identity-changes.json:640` (bld_c64120ec) |
| 6 | `agentic_repair.py:92,205-220,242-249` | שתי תשובות JSON נדחות רצופות, חריגה כלשהי, או `submit` בלי שינוי: יוצאים מהלולאה האייגנטית ועוברים לתיקון הקלאסי. חריגת ניתוב לא-דטרמיניסטית מטופלת כ"עצור סוכן". | `STATUS.md:1284`; הערת קוד `agentic_repair.py:81-83` (99 מתוך 310 תשובות Sonnet נדחו בגלל פרוזה) |
| 7 | `repair_loop.py:11-18`, `error_taxonomy.py:44-60`, `retry.py:6` | `decide_after_failure` בלי זיכרון שגיאה: סיווג לפי מילות מפתח, "model"/"provider" = ניתן לניסיון חוזר. **לא אומת שהמודול בנתיב החי.** | לא נמצאה ראיה |

### א2. בנייה מחדש מיותרת במקום תיקון ממוקד

| # | נתיב:שורה | מה קורה | ראיה |
|---|---|---|---|
| 8 | `autonomous_agents.py:102-107,253-258`; `modifier_engine.py:196` | הפרומפט של המתקן הקלאסי: "החזר כל קובץ ששונה במלואו". כתיבה מחדש של קובץ שלם על כל כשל. בלוקי עריכה `{path,old,new}` קיימים רק במתקן האייגנטי (`repair_edits.py`). | `STATUS.md:2823-2826` (wf_309a64e1-002: כל 14 התשובות נחתכו ב-8,188 טוקנים; שורש: עריכות קובץ שלם) |
| 9 | `worker_tasks.py:760-786` | תיקון אייגנטי (בלוקי עריכה) מותקן רק עם `OMNI_AGENTIC_REPAIR=all`; ברירת מחדל `founder`. כבוי במסלול התוכן ובמשחקים. רוב בניות הלקוחות על תיקון קובץ-שלם. | (כנ"ל) |
| 10 | `game_kit/builder.py:315-327,222,253` | `GameRepairer` מחזיר "את כל ההגדרה המתוקנת" בכל כשל probe, `max_tokens=8000`. | לא נמצאה ראיה |
| 11 | `game_free/builder.py:295-305,52` | `FreeRepairer` שולח את הקוד הנוכחי ומבקש את כל המשחק (עד 60,000 תווים, 120,000 לבעלים), בלי נתיב בלוקי עריכה. | `STATUS.md:31` (משחק הכדורגל של הבעלים, 64,058 תווים, נדחה פעמיים, `worker_exception`) |
| 12 | `site_content/agents.py:264-269,280-296,913-926` | שגיאת ולידציה בתוכן מתוקנת בייצור מחדש של כל מסמך התוכן בגודל פלט מרבי; כתיבה ממוקדת (`ContentRepairAgent.rewrite`) רק ל-copy_check. | לא נמצאה ראיה |
| 13 | `build_checkpoint.py:113-119`; `worker_tasks.py:1773-1796` | בניית תוכן (אתר) אינה ניתנת לחידוש מעבר לנקודת הבדיקה של האפיון; קריסת worker מריצה מחדש את הייצור מהאפיון. | לא נמצאה ראיה |
| 14 | `autonomous_agents.py:221-229` | `GeneratorAgent` מבקש את כל המאגר ב-JSON אחד, `max_tokens=40000`. חיתוך בסבב 0 = אין תיקון בכלל (ראו 17). | הערת קוד: bld_624610bc (2026-11-09) |

### א3. עצירה במקום תיקון

| # | נתיב:שורה | מה קורה | ראיה |
|---|---|---|---|
| 15 | `autonomous_core.py:537,544`; `autonomous_agents.py:171-189`; `worker_tasks.py:2078-2091` | חריגה מ-`create_spec` / `generate` לא נתפסת במנוע; למתכנן קריאת תיקון אחת ואז `ValueError`, ובנייה FAILED סופית. אין סבב תיקון למפרט פגום או לייצור ראשון פגום. | לא נמצאה ראיה למקרה הייצור-קוד |
| 16 | `site_content/agents.py:68,863-878,913-916`; `worker_tasks.py:547-548` | אחרי `MAX_CORRECTIONS = 3` (מאגר משותף לולידציה ול-copy_check) נזרק `SiteContentInvalid` לפני כל sandbox: `site_content_invalid` סופי. | לא נמצאה ראיה |
| 17 | `site_content/page_developer.py:42,339-341`; `site_content/agents.py:1288-1293,1329-1352` | `MAX_REVISIONS = 2` הוא מונה לכל חיי הבנייה, לא לסבב. אחרי שהייצור ניצל אותו, ממצא עיצוב בסבב תיקון מסתיים `RepairDeclined('site_content_invalid')`. | לא נמצאה ראיה |
| 18 | `site_content/agents.py:1186-1211,1285-1296`; `worker_tasks.py:1334-1343` | ליקוי בבעלות הפלטפורמה או ממצא ללא בעלים: `RepairDeclined` בלי קריאת מודל. מכוון, אך סוגר בנייה שהמודל לא ניסה. | לא נמצאה ראיה |
| 19 | `autonomous_core.py:725-742` | כשאף ניתוב לא עונה לתיקון (או `ProviderQuotaUnavailable`): `repair_model_unavailable`, שומר את הגרסה הטובה ועוצר. בלי המתנה, ניסיון חוזר או אסטרטגיה אחרת. | `STATUS.md:3006-3017` (בניות הקצב bld_2b5225d1, bld_6323468a, bld_c0b2b43b: Gemini כתב פרוזה לפני ה-JSON, Flash-Lite נחתך ב-`finish_reason=length`, gpt-6.1-sol CREDIT_EXHAUSTED); `STATUS.md:2926-2943` |
| 20 | `autonomous_core.py:674-690,732-749` | עצירות סופיות נוספות: `time_budget`, `needs_customer_input`, `no_progress_empty_patch` אחרי הזדמנות אחת. | `STATUS.md:1283` (1 `time_budget`) |
| 21 | `shot_fix.py:313-353,692-697` | בלוקי עריכה שלא חלים (`edit_not_applicable`) / `no_edit` / `rebuild_refused`: הסבב נגמר `unreadable`. בניגוד ל-`agentic_repair`, המודל לא מקבל את ההחמצות ואין סבב חוזר. | לא נמצאה ראיה |
| 22 | `autonomous_agents.py:270-271`; `repair_contracts.py:236-257` | עם `OMNI_REPAIR_STRUCTURED_V1=1` (כבוי כברירת מחדל), אין `candidate_files` = `PatchValidationError` שמפיל את כל הבנייה; שיוך קבצים רק מנתיבי traceback, כך שכשל התנהגותי/חזותי נותן רשימה ריקה. | לא נמצאה ראיה |
| 23 | `worker_tasks.py:1322-1327,1350-1353`; `quality_gate.py:120-178` | אחרי מיצוי הסבבים, כשל שער איכות/preview נהיה סופי (`quality_gate_failed`, `preview_not_ready`). | `STATUS.md:2656-2662` (bld_59236dc6, אחרי 3 סבבים, G5 נכשל על קובץ בדיקה שהבונה כתב); `STATUS.md:4944-4948` (bld_78e26994: `preview_not_ready` אחרי 5 סבבים, "/" היה עמוד של 382 תווים) |
| 24 | `game_free/builder.py:156-162`; `game_kit/builder.py:264` | אחרי שתי תשובות נדחות: `GameCodeRejected`; הגדרה לא תקינה שנייה: `ValueError` סופי בלי סבב תיקון. | `STATUS.md:31` |

### א4. פלט שנקטע

| # | נתיב:שורה | מה קורה | ראיה |
|---|---|---|---|
| 25 | `model_gateway.py:542-544` | תשובת Anthropic עם `stop_reason=max_tokens` וללא טקסט זורקת `ModelOutputExhausted` ו**לא** ממשיכים אותה; הנתב עובר למסלול הבא. | הערות קוד `stage_routing.py:73-74`, `model_gateway.py:47-49` (bld_21b7922e, 2026-12-13, Opus 5.5 ו-Fable 5.2, 128000 טוקנים, בלי טקסט; "הסיבה השערה"); `docs/audit/v2-stage-a/tools_models.md:287`; אין רשומה ב-`STATUS.md` |
| 26 | `model_gateway.py:597-642,664-676`; `output_continuation.py:22,50-84` | תשובה חתוכה מומשכת עד 8 המשכים (`OMNI_MODEL_MAX_CONTINUATIONS`, 0..64); כשהגבול מוצה היא חוזרת חתוכה (`MODEL_OUTPUT_TRUNCATED_FINAL`) ו-`complete_json` זורק `ModelJSONRejected`. `stitch` הוא התאמת חפיפה היוריסטית; חיתוך באמצע מחרוזת עלול לשבור JSON. | `STATUS.md:6966-6975`; `STATUS.md:62` (חיתוך בשיחת intake, לא בנייה) |
| 27 | `routed_gateway.py:1016-1101,1113-1120` | אחרי `ModelJSONRejected` הנתב מנסה את המסלול הבא עם אותו פרומפט ואותו `max_tokens`, בלי שינוי אסטרטגיה (בקשה קטנה יותר או בלוקי עריכה). | `STATUS.md:3010-3013` |
| 28 | `agentic_repair.py:38-41`; `repair_edits.py:1-11` | תיקון קובץ-שלם נחתך ב-8,188 על מסלולי 8,192; ההקלה (בלוקי עריכה, `WHOLE_FILE_MAX_CHARS = 12_000`) רק בנתיב האייגנטי. | `STATUS.md:2823-2826`, `STATUS.md:3012` |
| 29 | `routed_gateway.py:849,851-895,1048-1059` | `MIN_FITTED_OUTPUT = {'codegen': 12000, 'repair': 6000, 'modification': 6000}`: בתקציב צפוף הפלט מצטמצם לא מתחת ל-6000 לתיקון; תיקון קובץ-שלם מעל ~6000 טוקנים כנראה ייחתך. | הערת קוד `routed_gateway.py:860-863` (bld_e2698426, 2026-10-09) |
| 30 | `shot_fix.py:564,57` | `max_tokens=2500` לקורא צילומי מסך, בלוקי עריכה עד 6x3000 תווים; חיתוך = `unreadable`, בלי ניסיון חוזר. | לא נמצאה ראיה |
| 31 | `model_gateway.py:130-131`; `routed_gateway.py:906` | גבול הזרמה 3600 שנ'; חיתוך הזרמה בזמן העצירה של הבנייה = `build_timeout` בלי הסלמה. | `TASKS.md:255`; `STATUS.md:648-664` (bld_00440f6f, bld_32051f17) |
| 32 | `agentic_repair.py:35,37,101-102,118` | `_MAX_READ_CHARS = 60_000`: קובץ גדול נראה למתקן חתוך ("<... truncated ...>"). | הערת קוד: bld_624610bc (app.py של 51K תווים) |

### א5. גבולות פלט של מודל (קבועים)

- `max_tokens` לפי אתר-קריאה: מתכנן 6000 (`autonomous_agents.py:171,184`); מחולל 40000 (`:226`); מתקן קלאסי 32000 (`:256`); מתקן מובנה v1 12000 (`:273`); מתקן אייגנטי 32000 (`agentic_repair.py:195`); מסווג שינוי 2000 (`autonomous_agents.py:289`); הגדרת משחק (kit) 8000 (`game_kit/builder.py:222,253`); משחק חופשי 16000, לבעלים 40000 (`game_free/builder.py:52-53,140,150`); צוות אתר: גיליון סגנון 6000 (`page_developer.py:40-41`), בריף 16000 (`art_director.py:40`), סוקר 3000 (`page_reviewer.py:41`); כותב התוכן: מקסימום המודל (`site_content/agents.py:78-91`); קורא צילומים 2500 (`shot_fix.py:564`); intake 4000 (`intake/model_led.py:39`).
- רצפות לפי תפקיד לתוכנית הבעלים: ארכיטקטורה 16000, codegen 32000 (effort low), review 8000, repair 8000 (`stage_routing.py:72-77`); הרמה למקסימום המודל כש-2x המקרה הגרוע נכנס בתקציב (`routed_gateway.py:336-359`).
- ברירת מחדל 8192 כשהקטלוג לא מציין (`model_catalog.py:170`, `floored_output_tokens` `:92-96`); `exact_cap` בקריאות צוות האתר לא מרחיב.
- 128000: `intelligence/inventory.py:159` (`max_out=128_000`). אין קבוע תקרה מפורש בנתיב הבנייה; התקרה היא `max_output_tokens` של הקטלוג. חריגה: ראו 25-27.
- מגבלות חוזה התיקון המובנה: 12 שינויים, 96,000 בייט לקובץ, 240,000 ל-patch, 3,000 תווי זנב לוג (`repair_contracts.py:23-26`); חריגה = חריגה שמפילה את הבנייה (ראו 22).

### א6. ראיות ייצור נוספות מהמסמכים
`smoke/rehearsal-builds.jsonl:1` ו-`smoke/failure-taxonomy.jsonl:1-7`: ריצת חזרה אחת (39313029465, commit 52691cc3f172, 2026-10-19): `outcome: failed`, 3 סבבים, $0.132203; סבב 1 `behavioural_acceptance_failed` לא תוקן; בסבב 3 כשלי `qa_review_*` (data_integrity, form_validation, spec, ui_states) כולם `was_repaired: false`. `docs/FAILED_BUILD_EVIDENCE_EXPORT_HE.md` ו-`docs/evidence/` לא כוללים מחרוזות `no_progress_*` או `model_output_exhausted`.

## ב. מעבדת איכות: מה קיים מול שמונה שכבות הבדיקה והניקוד

**אין כאן השוואה לסעיף 16 של V10 (הטקסט לא במאגר, סעיף 0.1).** להלן מצאי שכבות גנרי.

### ב1. מצאי רכיבים

| רכיב | נתיב:שורה | מה בודק | ביצוע אמיתי או קריאת טקסט | ציון | חוסם |
|---|---|---|---|---|---|
| quality_gate | `quality_gate.py:36` | שישה ממדים משוקללים (עקיבות 30, תחזוקה 15, אבטחה 20, ux_accessibility 15, i18n 10, מסירה 10) | **קריאת טקסט של המאגר בלבד**, regex ו-substring | כן, 0-100, מעבר ב-80 (75 ב-`investor_app.py:838`) | חוסם דרך `QualityAwareExecutor` ובדיקת `quality_score` ב-`release_policy.py` |
| visual_qa | `visual_qa.py:50,106,1133,1143` | ביקורת DOM מדודה ב-Chromium ב-1440x900 ו-390x844 | **אמיתי**, אבל רק "/" במצב התחלתי + סריקת float עד 4 עמודים | אין | רק `DEFAULT_ENFORCED` (no_mobile_viewport, h_overflow, offscreen_control, overlap, broken_image); ניגודיות, console_error ו-touch הם advisory |
| design_review | `design_review.py:51,118,127,136-142` | מודל ראייה מבקר צילומי מסך מול בקשת הלקוח | אמיתי + שיפוט מודל | כן, 0-100 מהמודל, נרשם בלבד | סבב `must_fix` אחד לבנייה; חשבון מייסד בלבד (`OMNI_DESIGN_REVIEW=founder`); לא למשחקים |
| g_apple | `g_apple/__init__.py:81`, `reviewers.py:86`, `static.py`, `render.py` | חוזה עיצוב נעול, רשימת סירוב סטטית, רינדור 390/768/1440/320, שני מבקרי ראייה | סטטי=טקסט, רינדור=דפדפן | חומרה P0/P1/P2, בלי ציון | `APPLE` ב-CALIBRATING: אזהרה |
| product_review | `product_review.py:75` | בדיקות סטטיות של skills על העמוד המוגש + סקירת LLM מול האפיון | טקסט + LLM | בלי ציון | חוסם עד 2 סבבים ואז advisory |
| skills_runtime probes | `skills_runtime.py:1087`; `probe_manifest.py:15` | RTL, טווחי זמן, tel/WhatsApp/רחוב מומצאים, alt, תוויות, טקסט placeholder, alert() ועוד | קריאת טקסט (HTML מוגש או קוד) | לא | חוסם/advisory לפי probe; 4 קריטיים |
| browser_probe | `browser_probe.py:47,202,252` | פותח "/" ושולח כל טופס פעמיים | Playwright אמיתי, viewport יחיד 1280x900 | לא | חוסם על page_error, dead_form, feedback_disappears, server_error |
| click_flow | `click_flow.py:1038,1043` | לוחץ על כל פעולה מובטחת | Chromium אמיתי | לא | `FLOW` ב-CALIBRATING: אזהרה |
| rtl_verify | `rtl_verify.py:566` | RTL מדוד בדפדפן | אמיתי | לא | `RTL` ב-CALIBRATING: אזהרה |
| preview_smoke | `preview_smoke.py:36,240` | האפליקציה עולה, GET / מחזיר HTML אמיתי | הפעלת תהליך אמיתית, HTTP בלי דפדפן | לא | חוסם (`preview_starts`, קריטי) |
| consistency_gate | `consistency_gate.py:391,440,460` | תחביר, imports, routes, קבצים סטטיים, מניפסט, נגישות | **קריאת טקסט** | לא | חוסם חוץ מנגישות (advisory) |
| behavior/web_saas acceptance | `behavior_acceptance.py:185`; `web_saas_acceptance.py:25,291` | תוכנית HTTP לפי personas, auth, CRUD, "responsive" smoke | HTTP אמיתי, בלי דפדפן; **צעדים נכתבים על ידי המודל** | לא | חוסם (`behavioural_acceptance`, קריטי) |
| game_runtime | `game_runtime.py:211` | canvas לא ריק/קפוא, handler רץ, אין שגיאת JS | Chromium אמיתי | לא | `GAME` ב-CALIBRATING: אזהרה |
| game_kit/quality | `game_kit/quality.py:44` | ניגודיות, עקומת קושי, שפה, מבנה | קריאת טקסט של הגדרת המשחק | לא | כבוי כברירת מחדל; הערת הקוד: מודד מבנה "לא כיף" |
| runtime_load | `runtime_load.py:143` | 60 בקשות, p95 ≤ 1500ms, זיכרון | אמיתי | p95/RSS בלי ציון מרוכב | `G8` ב-CALIBRATING: אזהרה |
| security_testing | `security_testing.py:22` | מפתחות, סודות, פקודות shell/מיוחסות במניפסט | טקסט | לא | חוסם (`static_security_scan`) |
| gate_regression / gate_replay | `gate_regression.py:70`; `gate_replay.py:59` | מריצים שערים נוכחיים על בניות מאושרות לאיתור false positives | regression מפעיל מוצר; replay משחזר | לא | כלי CI בלבד |
| release_policy | `release_policy.py:133,195,255,272` | אגרגטור; READY רק אם כל הנדרשים PASS; NOT_RUN/UNKNOWN חוסמים | מאגד | אין ציון מרוכב | ההחלטה הסופית |
| human_evaluation | `human_evaluation.py:5` | שביעות רצון 1..5 | נתונים בלבד | כן | אין צרכן בנתיב הבנייה |
| blind_design_test | `scripts/blind_design_test.py`; `.github/workflows/blind-design-test.yml` | A/B/C עיוור בין שלושה מודלים, הבעלים כשופט | צילומים אמיתיים, שופט אנושי | לא | חד-פעמי, בתשלום, לא הופעל (`STATUS.md:233`) |
| Golden E2E | `docs/GOLDEN_EVIDENCE_GATE.md`; `tools/verify_golden_evidence.py`; `GOLDEN_E2E_MATRIX.json` | ראיות צינור (קלט עברי, R2, preview, חישוב עלות וזמן) | מאמת קובצי ראיות, לא מריץ מוצר | לא | המסמך עצמו: "לא אומת בחי" |

כיול השערים: `skill_units/gate.py:58-85`: 15 שערים ב-`CALIBRATING` (HE, G11, BRAND, SHARE, A4, G8, GAME, APPLE, PRO, SITE_CLAIMS, SITE_PARITY, FLOW, APP_STATES, APP_DESIGN, RTL), כולם `warn` כברירת מחדל; רק G1, G10, G5 כויילו; G3 ו-G6 חוסמים. כלומר רוב מכונת הדפדפן והעיצוב מתעדת ראיות ואינה חוסמת מסירה. **לא אומתו ערכי `OMNI_GATE_*`, `OMNI_DESIGN_REVIEW`, `OMNI_VISUAL_QA_ENFORCE` בייצור (נקראו ברירות מחדל בלבד).**

### ב2. האם הציון מבוסס על קריאת HTML בלבד?

**כן, הציון היחיד שחוסם מסירה כן.** `quality_gate.assess_repository` (`quality_gate.py:36`) מחושב מ-substring ו-regex על טקסט המאגר, בלי דפדפן, sandbox או מודל:
- `ux_accessibility` (~83-93): 40 בסיס, +20 על `aria-` או `<label`, +20 על `viewport`/`@media`/`responsive`, +20 על `lang=`/`locale`/`i18n`. המחרוזות יכולות להופיע בהערה. שם הממד מייפה יתר על המידה: הוא לא רואה עמוד מרונדר ולא יכול לראות עמוד מכוער או שבור.
- `security_hygiene`: regex לסודות ול-`eval|exec` (ראו ג, פריט ג8).
- הציון השני, של `design_review`, מבוסס צילומי מסך אמיתיים ונרשם בלבד; אף אחד לא צורך אותו.

### ב3. שכבות גנריות: קיים / חסר

| שכבה | מצב |
|---|---|
| סטטי / lint / בנייה | קיים חלקית (`consistency_gate`, מדיניות תלויות). **לא רץ linter** (eslint, ruff) על קוד שנוצר |
| בדיקות יחידה/התנהגות | קיים, אך נכתב על ידי המודל (`independent=False`, `release_policy.py:~195`) |
| בדיקות אינטראקציה בדפדפן | קיים (browser_probe, click_flow, game_runtime); click_flow ו-game אזהרה בלבד |
| סקירה חזותית במודל ראייה | קיים אך חסום-חלקית: design_review למייסד בלבד, g_apple אזהרה |
| רספונסיבי רב-viewport | חלקי: שני viewports חוסמים (1440x900, 390x844); אין טאבלט חוסם; Chromium בלבד |
| נגישות | חלקי וחלש: מדידות DOM אמיתיות ב-visual_qa (ניגודיות, תוויות, touch) הן advisory; axe-core רץ רק על ממשק הפלטפורמה (`v24-ci.yml:439-440`) ולא על מוצרים שנבנו |
| ביצועים (CWV / Lighthouse) | **חסר**: לא נמצא lighthouse/LCP/CLS ב-`omni_prod`; רק p95 שרת באזהרה. `STATUS.md:5383`: ארכיטקט כתב קריטריון "Lighthouse >90" שאף בדיקת sandbox לא יכולה לבדוק |
| אבטחה | חלקי: regex בלבד; אין סריקת פגיעויות תלויות ואין בדיקת כותרות על מוצר שנבנה |
| תוכן / מותג | קיים כבדיקות סטטיות (G10, BRAND, fact_canon); השופט הסמנטי היחיד הוא מודל ראייה באזהרה |
| התאמת בריף | קיים (`product_review`), עד 2 סבבים ואז advisory; אין ציון |
| שיפוט בין-מודלי | חלקי: `reviewer_independent_of_author` שורה לא-נדרשת |
| רגרסיה / השוואה לייחוס | **חסר**: אין diff חזותי, אין השוואה לתוצר ייחוס; Golden E2E בודק צינור, 4 מתוך 10 תרחישים NOT_RUN/BLOCKED |
| מדידת "טוב יותר מאיש מקצוע" | **חסרה**. `inbox/016`: "The bar has no measurement yet; measure before claiming". ההשוואה הצד-בצד מול ChatGPT לבריף "קמח וחמאה" אושרה ולא התחילה |

### ב4. פערים (לפי חומרה)
1. אין מדידה ואין קורפוס ייחוס למדד האיכות של הבעלים.
2. הציון החוסם היחיד נקרא-טקסט; 15% ממנו (ux_accessibility) הוא התאמת מחרוזות.
3. אין שכבת ביצועים למוצרים שנבנו.
4. מדידות DOM אמיתיות (ניגודיות, תוויות, console_error) הן advisory; רק פריסה חוסמת.
5. שופט העיצוב (design_review) למייסד בלבד ולא חוסם; ציונו לא נצרך.
6. רוב שערי הדפדפן והעיצוב ב-warn (CALIBRATING).
7. אבטחת מוצר שנבנה היא regex בלבד.
8. בדיקות וצעדי קבלה נכתבים על ידי אותו מודל שבונה (אין עצמאות).
9. משחקים: מבנה בלבד, ללא מדידת כיף/אמנות.

## ג. סתירות פנימיות פרומפט-שער שנותרו אחרי PR 794 (רישום בלבד, לא לתקן)

כיסוי קיים: `tests/prompt_gate_pairs.py` רושם זוגות ל-page_developer, page_reviewer, crew_review, art_director, copywriter, image_prompt, shot_fix, game_kit, agentic_repair, brand-logo, game_free, image_reading. **פטורים** (`tests/prompt_gate_pairs.py:948-962`): autonomous_agents ("אין שער לזווג"), design_review, g_apple.reviewers, image_match, intake.*, logo_picker, photo_picker, product_evolution, product_review, vision_probe. **כשל מבני בסריקה:** `test_prompt_gate_pairs.py:25-40` מחפש רק שמות `*SYSTEM*` ברמת מודול או `system=` בשורה; רוב הסתירות כאן יושבות ב-`Skill(guidance=...)` ב-`skills_runtime.py`, בטקסטי `detail` של שערים וב-`a4.rules`, ולכן שום בדיקה לא רואה אותן. כל הפריטים שלהלן נקראו מקוד בלבד; לא הורץ שער.

| # | פרומפט (נתיב:שורה) | שער (נתיב:שורה) | הסתירה | סימפטום צפוי | ראיה |
|---|---|---|---|---|---|
| ג1 | `skills_runtime.py:875,514-515`: "alt ריק לקישוט" | `skill_units/a11y_alt_text/probe.py:10-14`; `gate.py:85` (G3 חוסם) | alt ריק נכשל אלא אם `role="presentation"` או `aria-hidden="true"` | `<img alt="">` נכשל ב-`gate-G3-a11y_alt_text`; רמז התיקון אומר שזה בסדר, אז המתקן עלול לחזור על אותו דבר | אין בנייה ספציפית; `STATUS.md:267` מראה G3 נכשל בסבב 0 של bld_590d9bc2 (כותרות, לא alt) |
| ג2 | `site_content/agents.py:189`; `skills_runtime.py:901-925`: "בלי מילוי" | `skill_units/copy_filler/probe.py:9-16`; G10 חוסם (`gate.py:81-85`) | רשימה סגורה של ביטויים חסומים ('צוות מקצועי ומנוסה', 'איכות ללא פשרות', 'הכל במקום אחד', 'welcome to our website') שאף פרומפט לא מציין | ביטויי שיווק נפוצים נחסמים בלי שהכותב יכול לדעת | `STATUS.md:3777` מתעד רק את היחידה |
| ג3 | `autonomous_agents.py:114-115` ו-`sandbox_executor.py:337`: "pytest/jest, אחרת הבנייה תידחה" | `dependency_policy.py:18-19,60,306-307,331`: אין Node | המתקן מקבל הוראה לכתוב בדיקות jest; מדיניות התלויות דוחה package.json | `UNSUPPORTED_DEPENDENCY` בכל סבב אם המתקן מוסיף jest. #794 שינה את טקסט הריצה של המחולל, לא שורה זו | grep "jest" ב-`STATUS.md`: אין |
| ג4 | `autonomous_agents.py:106-107`: "החזר כל קובץ ששונה במלואו" | `modifier_engine.py:141-142,151,184-191`: קובץ מעל 16,000 תווים (או מעל 200,000 סך הכל) מוצג בלי תוכן | המודל כותב מחדש קובץ שלא ראה | קובץ שבור | הערה `modifier_engine.py:145` מצטטת ריצת קריסה 37962802899 |
| ג5 | `autonomous_agents.py:233-243` (`_REPAIR_SYSTEM_V1`, `OMNI_REPAIR_STRUCTURED_V1` כבוי): "לעולם אל תשנה בדיקות, מניפסטים; ערוך רק קבצים בראיות" | `quality_gate.py:126-131`, `behavior_acceptance.py:~190`, `project_manifest.py:97-98` מבקשים בדיוק קבצים אלה; `repair_contracts.py:28,73-78` אוסר אותם | אם הדגל יודלק, כל כשל איכות/תוכנית אינו ניתן לתיקון | בלתי ניתן לתיקון | הדגל כבוי (`docs/audit/v2-stage-a/build_chain.md:463`) |
| ג6 | `autonomous_agents.py:37-40,45`: "3 עד 6 קריטריוני קבלה", כל אחד ניתן לבדיקה ב-HTTP | `product_spec.py:65-68`; `product_architect.py:629-638,673,703-704`: כל דרישה חובה צריכה קבלה; הרצפה מוסיפה 8 דרישות פלטפורמה, חלקן לא ניתנות לבדיקת HTTP (deploy נפרד, secrets) | קריאה מילולית נותנת "דרישות חובה ללא קריטריון" | סבב תיקון מיותר | אין |
| ג7 | `autonomous_agents.py:151-156`: system_bug/missing_requirement "חייבים להפנות ל-acceptance IDs קיימים" | `change_policy.py:27-28,31-32` | דרישה חסרה אין לה id; השגיאה או `change_request` שהוא **חיוב** | הלקוח מחויב על תיקון באג | אין |
| ג8 | `skills_runtime.py:783`; `quality_gate.py:128`: "בלי eval/exec" | `quality_gate.py:77`: `\b(eval|exec)\s*\(` על גוף כל הקבצים | תופס `re.exec(` ב-JS ו-`def exec(` ב-Python, בבדיקות וב-README | אבטחה יורדת 30 נק' (~6 נק' כוללות), עלולה להפיל מתחת ל-80 בלי eval אמיתי; ההערה לא מציינת קובץ | אין |
| ג9 | `autonomous_agents.py:96,116`: "לעולם לא alert()/confirm()/prompt()" | `skills_runtime.py:101-104,143`: regex על כל .py/.js, חוסם | תופס גם `def confirm(` / `def prompt(` והמילים בהערות | אפליקציית הזמנות עם פונקציה בשם `confirm` נחסמת; רמז התיקון לא עוזר | אין |
| ג10 | `design_review.py:32-34,40,69,114-124` | אותו קובץ: `_WHOLE_SITE` מחליף רק את משפט הפתיחה | שורה 40 ("לא נראה במסך הראשון" = must_fix) נשארת במצב אתר-שלם | תוכן בעמוד תחתון נקרא must_fix ומבזבז את סבב הליטוש היחיד | אין; השפעה מוגבלת למייסד/בעלים (`:136-142`) |
| ג11 | `skills_runtime.py:669-671`: שלושה סגנונות כפתור (ראשי, משני, danger) | `g_apple/static.py:210-211`: `BUTTON_STYLES` מעל שניים | אזהרה בכל אפליקציה עם כפתור danger | אזהרה (APPLE ב-CALIBRATING) | `STATUS.md:2788` |
| ג12 | `skills_runtime.py:894`: עמוד HTML אחד עם CSS/JS מוטמע עד ~150KB | `skills_runtime.py:976`: "אין קובץ מעל ~600 שורות או 25,000 תווים"; `app_design.py:46-47` (`APPD_FILE_TOO_LARGE`) | המחולל מקיים את הראשון ומגיש עמוד ארוך ממחרוזת ב-app.py | `APPD_FILE_TOO_LARGE` בכל בנייה של הבעלים (אזהרה) | `STATUS.md:7001` |
| ג13 | `skills_runtime.py:674`: "גדלים ידידותיים למגע" ללא מספר | `visual_qa.py:17,153`: 24px; `g_apple/render.py:11,23`: 44px; `game_free/probe.py:6-9,43`: 44px | שלושה ספים שונים | עמוד שעובר 24px מקבל `CONTROL_UNDER_44` באזהרה | אין |
| ג14 | `a4/__init__.py:52-53,150-152`: תמונת hero לפני כל תמונה אחרת (אייקון בכותרת מותר קודם) | `skill_units/perf_lazy_images/probe.py:7`: כל `<img>` אחרי הראשונה lazy; `PAGE_IMAGE_BUDGET_BYTES = 1,500,000` מול 500,000 תווי base64 לתמונה | עם אייקון כותרת ראשון ה-hero שני ו-G4 דורש שיהיה lazy | רעש advisory (G4 warn) | אין |
| ג15 | `g_apple/reviewers.py:27-29`: P0 רק על דחייה במבט ראשון | `g_apple/reviewers.py:133-139`: מוסיף P0 סינתטי כש-`category_marks` ריק | מבקר שעוקב אחרי הפרומפט בבריף דל מקבל P0 | אזהרה | אין |
| ג16 | `intake/interpreter.py:492,495`: "ציטוט מדויק" | `intake/interpreter.py:709,717`: ראיה מעל 500 תווים (או ערך מעל 2000) מפילה את ההצעה | מודל שמצטט פסקה שלמה מאבד את השדה בשקט (נראה רק ב-`dropped`) | אובדן שדה. **שים לב: אזור הבנת כוונות, מוקפא; רשום בלבד** | אין |
| ג17 | `skills_runtime.py:1042-1046` (דגל `OMNI_SITE_AUTH_V2` כבוי): עד 5 בקשות לדקה ללקוח, אחר כך 429 | `web_saas_acceptance.py`: תוכנית הקבלה רצה מ-127.0.0.1 ולא שולחת X-Forwarded-For ולא מנסה שוב על 429 | תוכנית עם הרשמה והתחברויות לשני personas נתקלת ב-429 | רק אם הדגל יודלק | אין |

**נבדק ונמצא עקבי:** viewports 1440x900/390x844; תקרות ממצאים 6 ו-8; timeout בדיקות 180 שנ'; זוגות משחק (`game_free`, `game_kit`) כבר רשומים; `output_continuation` מסיר את רוב הקונפליקטים max_tokens-מול-גודל.
**לא מכוסה ב-#794 (לפי ה-diff):** ג3, מתכנן/מסווג, alt ב-skills_runtime, רשימת G10, `_no_browser_dialogs`.

## ד. סדר עדיפויות מוצע למשימות המימוש

כל משימה היא משימה חדשה בשיחה נפרדת משלה (CLAUDE.md סעיף 2 כלל 8), עם מוטציות ב-`tests/negative_controls/*.json` ובקרה שלילית. כל המשימות כפופות ל-HOLD עד אישור הבעלים; אף אחת לא נוגעת בכסף, תמחור, סכמה, ספק או הבנת כוונות. הסדר לפי: נזק ללקוח x ראיית ייצור x עלות מימוש.

| עדיפות | משימה | ממצאים | מוטציות / בקרות שליליות שנדרשות | הערת סיכון |
|---|---|---|---|---|
| 1 | **זיהוי שגיאה חוזרת והחלפת אסטרטגיה לכל הלקוחות** (לא רק בעלים): חתימת כשל יציבה (בלי טקסט משתנה), השוואה מול כל הסבבים ולא רק הקודם, החלפת יעד אחרי N כשלים זהים | א1: 1, 2, 3, 4 | (M1) חתימה שכוללת הודעה משתנה, ודא שהבדיקה נכשלת; (M2) בדיקה מול הסבב הקודם בלבד, ודא נכשלת על מחזור A-B-A; (M3) `repair_strategy` כבוי ללקוח; (בקרה שלילית) לולאה שמתקדמת באמת לא נעצרת | נוגע בהתנהגות הלולאה החיה; ה-digest הזהות ישתנה (הצהרת זהות לבעלים). ראיה חזקה: bld_590d9bc2 ו-`STATUS.md:1283` (48 בניות, 21 עצירות no_progress) |
| 2 | **תיקון ממוקד (בלוקי עריכה) כברירת מחדל במקום קובץ-שלם**, כולל משחקים ותוכן | א2: 8-12, א4: 28-30,32 | (M1) מתקן קלאסי שוב מחזיר קובץ שלם מעל סף; (M2) בלוק עריכה שלא חל לא מוחזר למודל (`shot_fix`); (M3) קריאה חתוכה ב-60,000 תווים; (בקרה) קובץ קטן עדיין מתקבל בשלמותו | `OMNI_AGENTIC_REPAIR` ברירת מחדל `founder` היום; הרחבה היא החלטת הבעלים (עלות/סיכון), לא להניח |
| 3 | **פלט שנקטע: אסטרטגיה בכשל, לא רק מסלול הבא** (בקשה קטנה יותר, בלוקי עריכה, המשך ל-`ModelOutputExhausted`) | א4: 25, 26, 27, 31 | (M1) `max_tokens` בלי טקסט לא ממשיך; (M2) מעבר למסלול הבא עם אותו פרומפט ואותו גודל; (M3) המשכים מעל הגבול מוחזרים חתוכים בשקט; (בקרה) תשובה שלמה לא מתחלקת | כרוך בעלות מודל; לבדוק מול מדיניות ספקים. bld_21b7922e מתועד רק כהערת קוד |
| 4 | **סגירת פערי כיסוי בזוגות פרומפט-שער** (הרחבת הסריקה ל-`Skill(guidance=)`, `detail`, `a4.rules`, והסרת פטור autonomous_agents) | ג: מבני + ג1, ג3, ג8, ג9 | בדיקת כיסוי שנכשלת על `guidance` בלי זוג; ג1: `<img alt="">` מול G3; ג3: "pytest/jest" מול dependency_policy; ג8: `re.exec(` לא נחשב eval; ג9: `def confirm(` לא נחסם | זולה ובטוחה יחסית; ג8/ג9 משנות שער (אסור להחליש: לדרוש מוטציה שמוכיחה שהמקרה האמיתי עדיין נחסם) |
| 5 | **מעבדת איכות v0: ציון שאינו נקרא-טקסט** | ב: 2, 3, 4, 5 | (M1) `ux_accessibility` מקבל 20 נק' על הערה עם `aria-`; (M2) עמוד שבור חזותית עובר את הציון; (בקרה) עמוד תקין עם aria אמיתי עובר | תלוי בהעברת סעיף 16 של V10 (8 השכבות) לפני תכנון; לא להתחיל בלעדיו |
| 6 | **מדידת איכות מול ייחוס** (ההשוואה הצד-בצד שהבעלים אישר ולא התחילה; "קמח וחמאה") | ב: 1 | הבעלים כותב את הבריף ("אתה לא עושה בריפים"); (בקרה) תוצאה לא מוכרזת "טובה יותר" בלי מדידה | תשלום ספקים: **דורש אישור הבעלים לפני הרצה** (עלות) |
| 7 | **שכבת ביצועים ונגישות למוצרים שנבנו** (Lighthouse/CWV, axe) | ב: 3, 4 | (M1) תמונה כבדה לא נתפסת; (M2) ניגודיות נמוכה נשארת advisory | חדש: מוצע רק אחרי 5 |
| 8 | **שלמות המסירה: מניעת עצירה סופית שמוקדם מדי** (חריגות ב-create_spec/generate, `MAX_CORRECTIONS`, `MAX_REVISIONS` לבנייה) | א3: 15-18, 21, 22, 24 | (M1) חריגת מפרט נופלת ל-FAILED בלי סבב; (M2) `MAX_REVISIONS` נגמר לפני תיקון עיצוב; (בקרה) לולאות נשארות חסומות | "לכל לולאה גבול" (CLAUDE.md סעיף 3): אסור להסיר גבולות, רק לתת סבב תיקון בגבול |

סדר מוצע: 1, 4, 3, 2, 8, ואז 5-7 אחרי העברת טקסט V10 והחלטת הבעלים על עלות. משימה 4 היא הזולה והבטוחה ביותר להתחיל בה במקביל.

## ה. מה לא נבדק

- טקסט V10 סעיפים 3, 15, 16 ושמונה השכבות: לא במאגר.
- הערכים החיים של דגלי הסביבה בייצור (`OMNI_GATE_*`, `OMNI_AGENTIC_REPAIR`, `OMNI_BUILD_RESCUE`, `OMNI_DESIGN_REVIEW`, `OMNI_VISUAL_QA_ENFORCE`): נקראו ברירות מחדל מהקוד בלבד.
- מספרי הייצור ב-`STATUS.md` (בפרט 48 בניות ב-30 ימים) לא אומתו מחדש.
- לא הורצה אף בדיקה, שער או מוצר; כל הממצאים מקריאת קוד ומסמכים.
- אם `repair_loop.py` נמצא בנתיב החי: לא אומת (פריט א1.7).
- הסתירות בסעיף ג לא הוכחו בהרצה; "סימפטום צפוי" הוא הסקה מקריאת הפרומפט והשער.
