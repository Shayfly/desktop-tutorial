# V10: מפת התוכנית אל הקוד

מקלאוד קוד, 2026-12-27. המקור: [GLOBAL_LEADERSHIP_V10_HE.md](GLOBAL_LEADERSHIP_V10_HE.md), כולל תוספת סדר העדיפויות שבסופו. בלי משחקי תלת־ממד בינתיים.
נבדק מול main `26543ca4` ומול רשימת ה-PR הפתוחים באותו יום. מיפוי בלבד: לא שונה קוד, לא נגענו בייצור, לא הורצה החבילה.

## 1. תמצית
1. **באתרי תוכן התבנית עדיין קבועה.** במסלול הספרייה, ברירת המחדל לכל החשבונות, המודל כותב את הטקסט והפלטפורמה מרנדרת מספריית סקשנים. אצל הבעלים המפתח כותב גם שכבת עיצוב ב-CSS, אבל "מבנה כל סקשן נשאר של הפלטפורמה" (`site_content/page_developer.py`). זה סותר "חופש יצירתי במקום תבניות".
2. **סקילי העיצוב נטענים אבל לא מחייבים.** המדידות שלהם לא כופות תיקון עד כיול (`tests/test_crew_design_skills.py`), ו-`OMNI_SKILL_CHECKS` כבוי.
3. **המודלים החזקים מופעלים לחשבון הבעלים בלבד** (`stage_routing.py`). ללקוחות במסלולים הנמוכים יש תקרת מחיר למודל ותקרת עלות לבנייה (`pricing.py`).
4. **הבנייה הלילית האמיתית אדומה** (`golden-rehearsal.yml`): כל ריצה מתוזמנת מ-12-21 עד 12-27 נכשלה. בליל 12-27: בנייה אחת, 0 הצליחו. פתוחים #544 (Golden E2E) ו-#758 (verify-replay).
5. **ללקוח אין פרסום קבוע ואין אירוח עם נתונים.** `site_publish` הוא לאתרים סטטיים בלבד וכבוי.

## 2. סדר העבודה לפי הבעלים
| עדיפות | תחום | מסלולי V10 |
|---|---|---|
| 1 קריטית | איכות ויזואלית ועיצוב | 07, 15, 14, ו-02 כמדד |
| 2 קריטית | פונקציונליות מלאה | 03, 04, 05, 12, 13, 20, 19 |
| 3 קריטית | הבנת בקשת הלקוח | **אין מסלול ב-V10** (סעיף 4) |
| 4 גבוהה מאוד | יצירתיות וייחודיות | 09, 10, 16, וגם 07 |
| 5 | איכות קוד וארכיטקטורה | 11 |
| 6 | המשך פיתוח ועריכה | 06 |
| 7 | בקרת איכות ואמינות | 01 |
| 8 | מהירות | 08 |
| 9 | עלות | 17 |

**כללים מהתוספת:** מותר שזמן הבנייה יגדל בשביל איכות. מהירות ועלות משתפרות אחרי האיכות. בקרת איכות משרתת יצירתיות ולא מגבילה אותה. בדיקות לא מחלישים (דרישה 15); שער שחוסם עיצוב טוב מתקנים עם ראיה ובקרה.
**הערה אחת:** בנייה שנכשלת לא מוסרת שום איכות. לכן 01 רץ במקביל בזרם קטן, ולא כרוב הפיתוח.

## 3. מקרא
| סטטוס | פירוש כאן |
|---|---|
| לא ממומש | אין קוד שעושה את זה |
| חלקי | חלק מהיכולת קיים, או שמטרת המסלול לא מושגת |
| ממומש | קוד בלי בדיקה שמכסה אותו |
| נבדק | יש בדיקות ב-CI של main; היכולת כבויה או לא נראתה פעילה |
| פרוס | ב-main, `Deploy build worker` הצליח על `26543ca4`, ומופעל לפחות לחשבון אחד לפי קבצי הפריסה |
| מאומת בבנייה אמיתית | ראיה לבנייה אמיתית שהצליחה עם היכולת. **לא מצאתי ראיה כזו לשום מסלול שלם** |

**דגלים:** "קוד" הוא ברירת המחדל בקוד; "עובד" הוא מה ש-`infra/worker-host/write-env.sh` או `docker-compose.yml` כותבים. הסוד `WORKER_ENV(_OVERRIDES)` וסביבת Vercel גוברים ו**לא נבדקו**.

**מסלולי E:** אין במאגר מסמך מפת דרכים של E. שחזרתי מגופי ה-PR: E02 סוכנים, E03 סקילים וכלים, E04 מודלים, E05 מנוע בנייה, E06 ממשק ושיחה, E07 מערכות עסקיות, E08 עיצוב, E09 משחקי 2D, E10 תלת־ממד, E12 נכסים, E13 מדידה, E14 קיבולת, E15 אבטחה, E16 בדיקות ו-CI, E17 Benchmark. על E01, E11 ו-E18 ואילך לא מצאתי דבר.

## 4. המסלולים, לפי סדר הבעלים
| עד' | # | מסלול | P | E קיים | סטטוס | PR פתוחים |
|---|---|---|---|---|---|---|
| 1 | 07 | עיצוב ושפה ייחודית | P0 | E08 | חלקי | #1007 |
| 1 | 15 | גרפיקה, מדיה, אנימציות | P1 | אין ייעודי | פרוס (לבעלים, חלק) | #1035 #1030 #1027 #971 #948 #911 |
| 1 | 14 | משחקי 2D ו-2.5D | P1 | E09 | פרוס (לבעלים); 2.5D לא ממומש | #1027 #1011 #1005 #997 #975 #965 #945 #942 #797 #736 |
| 1 | 02 | Benchmark מול מתחרים | P0 | E17 | חלקי | אין (#952 מוזג) |
| 2 | 03 | משתמשים, הרשאות, בידוד | P0 | E07 | חלקי | #1031 #967 (#996 גיבוי) |
| 2 | 04 | מסד נתונים ואחסון עמיד | P0 | E07 | חלקי | #1031 #967 |
| 2 | 05 | פרסום קבוע ודומיינים | P0 | אין (פריט מחסן 131) | נבדק | אין |
| 2 | 12 | CMS | P1 | אין | לא ממומש | אין |
| 2 | 13 | אינטגרציות ו-API | P1 | אין | חלקי | אין |
| 2 | 20 | מסחר במוצר הלקוח | באישור | אין | לא ממומש | אין |
| 2 | 19 | אוטומציות וסוכני AI ללקוחות | P2 | אין | לא ממומש | אין |
| 4 | 09 | הפעלת סקילים | P1 | E03 | חלקי | #811 (מסמך) |
| 4 | 10 | סוכנים דינמיים ומקבילים | P1 | E02 | חלקי | אין |
| 4 | 16 | ספריות נכסים ותנועות | P1 | E12 | חלקי | #1027 #970 #986 |
| 5 | 11 | כלי פיתוח לסוכנים | P1 | E02, E03 | פרוס (לבעלים) | #1029 (בדיקה) |
| 6 | 06 | עריכה חזותית והמשך עבודה | P0 | לא מצאתי | נבדק | #938 |
| 7 | 01 | אמינות בנייה | P0 | E05, E16 | חלקי | #1026 #940 #925 #1025 |
| 8 | 08 | האצה ותוצר מוקדם | P1 | E05, E13, E14 | חלקי | #1022 #994 #968 #1025 |
| 9 | 17 | Build Intelligence וניתוב | P2 | E04, E13 | חלקי | #1022 |
| — | 18 | משחקי תלת־ממד | P2 | E10 | לא ממומש, **נדחה** | #969 (מחקר) |

**הבנת הבקשה (עדיפות 3):** קיים `omni_prod/intake/` (`interpreter.py`, `contract.py`, `model_led.py`, `plan_verifier.py`) ו-`discovery.py`; `OMNI_INTAKE_MODEL` נכתב `1` ב-staging. בדיקות: `test_conversation_ux.py`, `test_intake_worker_route.py`. PR פתוחים: #980 (קריאת בריפים בעברית), #979, #792 (תוכנית). סטטוס: חלקי; אין מדד "עמידה בבריף". מוצע להוסיף אותו לתוכנית כמסלול.

#1036, #1028, #1034, #1032, #1033 ו-#731 הם תשתית CI וניקוי.

## 5. מה קיים בכל מסלול
| # | קיים | בדיקות | ראיה לסטטוס | חסר |
|---|---|---|---|---|
| 07 | `g_apple/contract.py` (**חוזה העיצוב הקיים**), `design_system.py` (#947), `design_review.py`, `site_content/` (art director, developer, reviewer), `section_library/`, `brand_logo/` | `test_design_contract.py`, `test_design_language.py`, `test_g_apple.py`, `test_site_crew_design.py` | צוות ו-G-APPLE פרוסים; `OMNI_SITE_DESIGN_LANGUAGE` כבוי | חופש מבנה, השוואה עיוורת, ציון עיצוב |
| 15 | `providers/google_image.py`, `google_video.py`, `google_music.py`, `site_art.py`, `site_motion.py`, `game_video.py`, `media_pipeline.py`, `media_store.py` | `test_media_provider_layer.py`, `test_site_art.py`, `test_game_video_states.py` | `OMNI_SITE_ART`, `OMNI_SITE_MOTION`, `OMNI_GAME_VIDEO` = `owner`; מוזיקה כבויה; מוצר `media` לא נבנה | קריינות, ניתוב מדיה עם חלופה, שער איכות מדיה |
| 14 | `game_free/`, `game_kit/`, `game_pipeline.py`, `game_moves.py`, `game_roster.py` | `test_game_free.py`, `test_game_kit.py` | `OMNI_OUTPUT_GAME`, `OMNI_GAME_FREE*`, `OMNI_GAME_PLAYTEST*` = `owner` | ייצוב המנוע החופשי, 2.5D, עורך משחק |
| 02 | `benchmarks/` (4 בריפים), `benchmark_suite.py`, `scripts/run_planning_benchmark.py`, `scripts/blind_design_test.py`, `human_evaluation.py` | `test_benchmark_pack.py`, `test_blind_design_test.py` | `benchmarks/README.md`: שכבת בניית המוצר "never run" | בניות, תוצרי מתחרים, שיפוט, שער קבלה |
| 03 | `web_saas_tenant_isolation.py`, `preview_network.py`, `web_saas_auth_hardening.py`; ב-#1031: `omni_prod/business_kit/` | `test_tenant_isolation_check.py`, `test_preview_network.py`, `test_site_auth_v2.py` | E07 שלבים 1-2 ב-main וכבויים; 3-6 פתוחים, הצהרות לא חתומות | איפוס סיסמה, אימות מייל, סריקת קבצים, מודל אמיתי |
| 04 | `providers/managed_web_saas.py`, `infrastructure_provisioner.py` (מחוברים ב-`worker_tasks.py`); SQLite בתוך המוצר ב-#1031 | `test_m5_managed_web_saas_profile.py`, `test_demand_driven_infrastructure.py` | קבצי הפריסה לא מגדירים `OMNI_GENAPP_*`; בלי הסוד זה `NOT_CONFIGURED` | מסד אמיתי למוצר, גיבוי נתוני מוצר, אירוח |
| 05 | `omni_prod/site_publish/`, `sites_app.py`, `infra/postgres/051_published_sites.sql`, `/site/publish`, אפיון `docs/spec/publish-to-a-real-address.md` | `test_site_publish.py`, `test_site_publish_pg.py`, `test_site_publish_routes_pg.py` | `OMNI_SITE_PUBLISH` לא מוגדר; בממשק "העלאה לאוויר עוד לא זמינה" | דומיין, Tier B (אפליקציות), ניטור |
| 12 | שינוי דרך `/modifications` בלבד | אין | `cms` מופיע רק בבריפים של `benchmark_suite.py` | ניהול תוכן אחרי פרסום |
| 13 | `channels.py` (קישורי WhatsApp, Waze ועוד), `integrations.py`, `integration_center.py` | `test_channels.py` | קישורים בלבד; הרישום: "the integration agent is not executable" | חיבור API אמיתי, OpenAPI |
| 20 | `stripe_billing.py` הוא החיוב של 148AI, **לא** של מוצר לקוח | לא בדקתי | אין קוד לתשלומי לקוחות | קפוא עד אישור |
| 19 | `providers/qstash_scheduler.py` | `test_qstash_scheduler.py` | הרישום: `automation` ו-`ai_agent` לא נבנים | runtime, טריגרים, ידע |
| 09 | `agent_os/skills.py` (427), `skills_runtime.py`, `skill_checks.py`, `skill_units/`, `skill_effect.py`, `docs/SKILL_CROSSREF.md` | `test_skill_checks.py`, `test_skill_effect.py`, `test_skill_map.py` | 321 לא מוקצים לסוכן הראשי; `OMNI_SKILL_CHECKS`, `OMNI_SKILL_FOCUS` כבויים | הקצאה, השפעה מוכחת לכל סקיל |
| 10 | `planning/` (`architect.py`, `graph.py`, `team.py`, `contracts.py`); #919, #953 מוזגו | `test_plan_driven_execution.py`, `test_plan_team.py` | `OMNI_PLAN_DRIVEN` כבוי; `architect.py`: "no parallel dispatch" | השכבה המקבילה (קומיט `63880ab`, לא ב-PR) |
| 16 | `section_library/`, `reference_catalog.py`, `game_parts.py`, `asset_rights.py` | `test_section_library.py` | `OMNI_SITE_LIBRARY` = `on`; ספריית תנועות ב-#1027; ספריית נכסים היא מסמך (#970) | ספרייה מרכזית עם איכות, עלות, גרסאות |
| 11 | `codegen_tools.py`, `agentic_repair.py` (קריאה, חיפוש, עריכה, run, look), `browser_probe.py`, `visual_qa.py`, `dependency_policy.py` | `test_codegen_tools.py`, `test_agentic_repair.py` | `OMNI_CODEGEN_TOOLS=owner` | DOM, console, network, profiler ככלי סוכן; ראיית שימוש |
| 06 | `visual_edit.py`, `preview_inspector.py`, `assets/visual-edit.js`, `/visual-edit/locate`, `/modifications`, `/rollback` | `test_visual_edit.py`; `docs/evidence/visual_edit/` (23/23 מקומי) | מחובר לממשק. הבורר בעובד רק אם `.env` מגדיר; בהליכה ה-candidate נכתב ידנית | מודל אמיתי, עריכת טקסט בלי מודל, redo, ייבוא קוד, Git |
| 01 | `autonomous_core.py`, `agentic_repair.py`, `attempt_ledger.py`, `build_checkpoint.py`, `build_incidents.py`, `nightly_selftest.py` | `test_build_rescue.py`, `test_crash_resume.py` | המנגנונים פרוסים; הבנייה הלילית אדומה | שיעור הצלחה לפי סוג מוצר; שורש (לא חקרתי) |
| 08 | `build_stages.py`, `build_control.py`, `metrics.py`, מטמון פרומפט, `conversation/progress.py` | `test_build_timing.py`, `test_build_stages.py`, `test_prompt_cache.py` | מדידה ומטמון פרוסים; לא ראיתי P50/P95 | #1022, תצוגה מתקדמת, בנייה הדרגתית |
| 17 | `model_quality.py`, `intelligence/task_policy.py`, `attempt_ledger.py`, `conversation/memory.py` | `test_model_quality.py`, `test_quality_routing.py` | `OMNI_QUALITY_ROUTING` כבוי; `OMNI_PROJECT_MEMORY=record` | למידה שמשפיעה על ניתוב |
| 18 | אין | אין | הרישום: "no 3D runtime" | נדחה |

## 6. דגלים
| דגל | קוד | עובד | מסלול |
|---|---|---|---|
| `OMNI_SITE_CREW*`, `OMNI_SITE_ART`, `OMNI_SITE_MOTION`, `OMNI_WEBAPP_QUALITY`, `OMNI_BUILD_RESCUE`, `OMNI_CODEGEN_TOOLS`, `OMNI_STAGE_ROUTING` | כבוי | `owner` | 07, 11, 15 |
| `OMNI_SITE_PAGES`, `OMNI_REVIEW_FULL_PAGE`, `OMNI_APPLE_COMPLETION`, `OMNI_PROMPT_CACHE` | כבוי | `on` | 07, 08 |
| `OMNI_SITE_LIBRARY` | כבוי | `on` (compose) | 07, 16 |
| `OMNI_OUTPUT_GAME`, `OMNI_GAME_FREE*`, `OMNI_GAME_PLAYTEST*`, `OMNI_GAME_VIDEO`, `OMNI_GAME_ART` | כבוי / procedural | `owner` | 14, 15 |
| `OMNI_SITE_DESIGN_LANGUAGE`, `OMNI_SKILL_CHECKS`, `OMNI_SKILL_FOCUS`, `OMNI_PLAN_DRIVEN`, `OMNI_QUALITY_ROUTING` | כבוי | לא מוגדר | 07, 09, 10, 17 |
| `OMNI_SITE_PUBLISH` (+`OMNI_SITES_DOMAIN`, `OMNI_S3_*`) | כבוי | לא מוגדר | 05 |
| `OMNI_TENANT_ISOLATION_CHECK`, `OMNI_PREVIEW_NETWORK_ISOLATION`, `OMNI_SITE_AUTH_V2` | כבוי | לא מוגדר | 03 |
| `OMNI_BUSINESS_KIT` (#1031) | כבוי | לא ב-main | 03, 04 |
| `OMNI_PREVIEW_INSPECTOR` (+`OMNI_WORKSPACE_ORIGINS`) | כבוי | לפי `.env` בלבד | 06 |
| `OMNI_AGENTIC_REPAIR` | `founder` | לא מוגדר | 01, 11 |

## 7. לא בונים מערכת מקבילה
| הדרישה | מרחיבים את |
|---|---|
| DesignContract, Art Direction | `g_apple/contract.py`, `site_content/art_director.py`, `design_system.py` |
| חופש יצירתי | `page_developer.py`, `site_content/crew_stage.py` (מסלול הקוד) |
| Publish Engine | `site_publish/` |
| עריכה, Undo | `visual_edit.py`, צינור ה-modifications, `/rollback` |
| DAG סוכנים | `planning/`, `ChiefArchitect`, `PlanBoundRecorder` |
| ניקוד 90 | `quality_gate.py` (היום 0-100, סף 80) |
| Benchmark Lab | `benchmarks/`, `benchmark_suite.py`, `blind_design_test.py` |
| סקילים | `agent_os/skills.py`, `skill_checks.py` |
| משחקים | `game_free/` ו-`game_kit/` (שניים קיימים; לא שלישי) |

## 8. תוצרים ראשונים: איכות קודם
לחשבון הבעלים תחילה. כל תוצר: בנייה אמיתית, בדיקות, בקרות שליליות, כיבוי בדגל.

| סדר | תוצר ללקוח | מה מפעילים או מרחיבים | מבחן קבלה | צריך אישור |
|---|---|---|---|---|
| Q1 | שלושה עסקים מקבלים אתרים שונים באמת | art director ו-developer על המודלים שכבר מנותבים לבעלים; `SITE_DESIGN_LANGUAGE=owner` | עורך דין, מסעדה, תיירות: שיפוט עיוור מול הפלט של היום, בנייד ובמחשב; הבעלים בוחר בחדש | בניות אמיתיות (הוצאה); הדלקת הדגל |
| Q2 | מבנה וסקשנים שנכתבים לעסק, לא רק צביעה | המפתח כותב גם מבנה (או מסלול הקוד לאתר), עם אותן הגנות אמת, נגישות ו-RTL | אותם 3 בריפים: מבנה DOM שונה; אפס עובדה מומצאת; עובר בנייד | **החלטה:** משנה את ברירת המחדל מ-2026-11-22 (ספרייה) |
| Q3 | גרפיקה ותנועה מקוריות באתר | `site_art`, `site_motion`; וידאו hero (#911) | כל תמונה ותנועה שייכות לבריף; CLS עד 0.1; השוואה עיוורת | וידאו: הוצאה. ספק חדש או אנימציה חיצונית: אישור |
| Q4 | סקילי עיצוב שמתקנים את התוצר | כיול המדידות, ואז NOT_MET מחזיר תיקון; `SKILL_CHECKS=owner` | בנייה שבה ממצא סקיל תוקן בסבב הבא (ראיה לפני ואחרי); אפס חסימות שווא בקורפוס | בניות כיול (הוצאה) |
| Q5 | הסוכן רואה ומתקן את העיצוב שלו | `codegen_tools` (run, look) ומבקר חזותי; להוסיף DOM ו-console | ליקוי חזותי שנשתל נמצא ומתוקן | יותר סבבים: תקרת עלות או זמן |
| Q6 | המוצר עושה את מה שביקשו | קריאת הבריף (#980), `intake/`, `plan_verifier`; ערכה עסקית (#1031) | כל דרישה בבריף ממופה לבדיקה שעברה; שני ארגונים לא רואים זה את זה | חתימות; מודל אמיתי |
| Q7 | משחק 2D איכותי ויציב | `game_free` (אמנות, וידאו, playtest) | 3 בניות משחק שלמות, משוחקות בטלפון | הוצאה; #1027 (Venice) הוא ספק |

**אחריהם:** 05 (פרסום אתר תוכן: `site_publish/live.py` קורא את אותם bytes, unpublish מוריד), 06 (לוחצים, משנים, משווים; rollback מחזיר bytes זהים), 04 (גרסה חדשה לא מאבדת 10 רשומות).
**במקביל, זרם קטן:** 01 (בנייה לילית ירוקה 3 לילות), 02 (שכבת התכנון החינמית; זה המדד של Q1-Q3).
**אחרון:** 08 ו-17 (מהירות ועלות), אחרי שהאיכות הוכחה.

## 9. תלות
| שלב | עבודה | תלוי ב- |
|---|---|---|
| א | Q1, Q4, Q6; 01 ו-02 בזרם קטן | — |
| ב | Q2, Q3, Q5, Q7 | Q1 (מדד), 01 |
| ג | 05 Tier A, 06 | דומיין; Q1 |
| ד | 03, ואז 04, ואז 05 Tier B | חתימות, החלטת אירוח |
| ה | 12, 13, 16, 10 | 05, 09 |
| ו | 19, 20, 08, 17; 18 נדחה | ד, אישור |

## 10. מה דורש אישור הבעלים
| נושא | סוג |
|---|---|
| בניות אמיתיות מעבר לתקרה הלילית (3$ ליום); Benchmark של מתחרים ומנויים אצלם | הוצאה |
| העלאת תקרת LLM לבנייה ללקוחות (היום LIGHT 0.60$, STANDARD 1.60$, ADVANCED 3$, HEAVY 5.50$) | תקרה, תמחור |
| מודלים חזקים ללקוחות: היום תקרת מחיר פלט LIGHT 1.50$, STANDARD 5$, ADVANCED 8$ למיליון | תמחור, ניתוב |
| זמן בנייה ארוך יותר ללקוחות, אם יחרוג מהמגבלות של היום (לא בדקתי את כולן) | תקרה |
| ספק חדש (אנימציה, קריינות, Venice לווידאו, מייל, SMS, מפות, סליקה) | ספק |
| דומיין לאתרים; PostgreSQL מנוהל; אירוח אפליקציות | ספק, תשתית |
| migration בייצור, אם 051 לא הוחלה (לא בדקתי) | סכמה |
| כל דגל מ-`owner` ללקוחות; `SITE_PUBLISH`, `BUSINESS_KIT`, `PREVIEW_INSPECTOR` | פתיחת יכולת |
| תמחור ותשלומים | קפוא |
| חתימה על ההצהרות של #1031; Benchmark כשער מחייב | חתימה, תהליך |

לחשבון הבעלים אין תקרת 2$; נשארים בלמי בריחה של 25$ ו-400 קריאות לבנייה (`pricing.py`).

## 11. בדיקת הטענות של המסמך
| טענה | ממצא |
|---|---|
| #1031 פתוח וכבוי; Python ו-SQLite; בלי מודל אמיתי, sandbox אמיתי, איפוס סיסמה, סריקה; הצהרות ממתינות | נכון לפי גוף ה-PR (head `53a6befb`, 12 הצהרות) |
| #1020 מוזג; 427, 321, 59 | נכון (`docs/SKILL_CROSSREF.md`). מתוך 321: 289 לאף סוכן, 32 לסוכן אחר |
| #947, #977, #951, #953 מוזגו; #1022, #1027 פתוחים; #969, #970 מסמכים | נכון; #969 ו-#970 עדיין טיוטות |
| כלי כותב הקוד מופעל לחשבון הבעלים | נכון לפי `write-env.sh`; הערך בשרת לא נבדק |
| `visual_edit.py` קיים, "צריך לחבר לממשק" | **לא מדויק:** הממשק, הנתיב וה-rollback מחוברים. חסרים הפעלת הבורר והוכחה עם מודל |
| "להמשיך את #919 ואת #953" | **לא עדכני:** שניהם מוזגו. נותרה השכבה המקבילה |
| "כל תשע ריצות ה-CI על main הצליחו" | **חלקי:** תשע ריצות ה-push הצליחו; על אותו SHA נכשלו אחר כך שתי ריצות מתוזמנות (`Golden build rehearsal`, `Post-deploy checks`) |
| DesignContract ופרסום כדבר שצריך ליצור | **חסר במסמך:** `g_apple/contract.py` ו-`site_publish/` קיימים |
| לאמת ש-`managed_web_saas` מחבר מסד למוצר | מחובר בקוד; בלי תצורה בקבצי הפריסה. לא אומת |
| #1027: שימוש חוזר רק כשדמות, תנועה וגודל זהים | נכון לפי גוף ה-PR |
| 50% הצלחה, 25:19 דקות, 1.71$, 3.06$ | **לא נבדק** (אין גישה למסד) |
| טענות על המתחרים | **לא נבדק** |

## 12. מה לא נבדק
- לא הורצו בדיקות. "נבדק" נשען על קיום קבצי בדיקה ועל CI ירוק על `26543ca4`.
- לא נבדקו ערכי הדגלים החיים בשרת העובד וב-Vercel, ואילו migrations הוחלו בייצור.
- מיומני הבנייה הלילית נקראו רק ההערות של ריצת 12-27; לא נמצא שורש.
- ה-PR הפתוחים שויכו לפי כותרת, חלקם לפי הגוף. ה-diff לא נסקר, חוץ מרשימות הקבצים של #1031 ו-#1027.
- לא צפיתי בתוצרים עצמם, ולכן אין כאן שיפוט איכות של מה שנבנה היום.
