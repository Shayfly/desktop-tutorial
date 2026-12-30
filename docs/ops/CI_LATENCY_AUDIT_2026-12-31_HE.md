# ביקורת ביצועי CI — 148AI
2026-12-31 | מסמך בלבד | בסיס main: 9313e88ad31dcd189c3743e3ce0a078395a937bc

## תמצית
צוואר הבקבוק הנמדד הוא full-page: כ-55 דקות של עבודה, לא רק תור. בתור נראים גם פערי התחלה משמעותיים. מטרת השיפור היא לקצר את הנתיב הקריטי ואת המתנת העבודות בלי לבטל אפילו בדיקה או מוטציה. הנתונים להלן הם GitHub Actions API, לא אומדן מסקריפט. לא הופעלה ריצה חדשה לצורך המדידה.

## 1. ריצות אמיתיות
| Workflow | SHA | Run | זמן קיר (יצירה עד updated_at) | תוצאה |
|---|---|---|---:|---|
| browser-python | 9313e88a | [52608777110](https://github.com/Shayfly/desktop-tutorial/actions/runs/52608777110) | 62:52 | failure |
| browser-python | 4a7ddb7d | [52584257840](https://github.com/Shayfly/desktop-tutorial/actions/runs/52584257840) | 56:05 | success |
| v24-ci | 9313e88a | [52608777355](https://github.com/Shayfly/desktop-tutorial/actions/runs/52608777355) | 35:12 | success |
| v24-ci | 4a7ddb7d | [52584257635](https://github.com/Shayfly/desktop-tutorial/actions/runs/52584257635) | 34:27 | success |
| intake-budget-pg | 9313e88a | [52608777257](https://github.com/Shayfly/desktop-tutorial/actions/runs/52608777257) | 16:52 | success |
| V11 Overlay CI | 9313e88a | [52608777219](https://github.com/Shayfly/desktop-tutorial/actions/runs/52608777219) | 14:14 | success |

כל הריצות בטבלה הן push ל-main ב-29.12.2026. נבחרו שתי ריצות סמוכות עבור שתי החבילות הכבדות. זמני עבודה לפי started_at/completed_at של jobs; זמן התחלה מאז created_at אינו בהכרח זמן תור טהור, כי needs ותזמון יכולים לעכב. updated_at הוא קירוב לסיום workflow. זו דגימה, לא P95. נספח מציג כל job בכל שש הריצות, ללא השמטת השברים.

## 2. הנתיב הקריטי
| עבודה | ריצה אחרונה: התחלה מאז יצירה | זמן עבודה | ראיית שורש |
|---|---:|---:|---|
| full-page | 7:24 | 55:27 | pytest 30:30 + mutations 24:11; בריצה הקודמת 55:55 (30:30 + 24:49) |
| game-free-tests-b | 4:56 | 21:37 | tests 19:44; הקודם 21:55 |
| game-free-controls-a | 0:22 | 16:49 | mutations 14:48; נכשל; לא חקרנו שורש הכשל |
| game-free-controls-b | 9:08 | 17:18 | mutations 7:38 + 5:36 בשני צעדים |
| restaurant-browser | 6:04 | 15:05 | tests 10:25 + mutations 3:41 |
| v24 browser-tests | 16:26 | 18:31 | Node browser tests סדרתיים; logo photos 2:44, site motion 2:33 |
| v24 tests-shard (4) | 0:09 | 18:36 | pytest 18:12; 6 שברים יחד 92:59, טווח 12:53–18:36 |
| v24 negative-controls (54) | 14:26 | 11:16 | mutations 10:58; 56 שברים יחד 336:16, טווח 2:24–11:16 |
| pg-tests (4) | 2:10 | 11:36 | mutations 9:21, בדיקות PG מבודדות 1:40 |
| V11 validate-shard (4) | 0:21 | 13:16 | unit tests 12:58 |

ב-v24 ריצה 52608777355, changes הסתיים ב-0:19; browser-tests (needs: changes, שורות 449–452) התחיל ב-16:26: פער כשירות-להתחלה של כ-16:07. customer-ui ממתין לו ומתחיל ב-35:04. בדיקת test המאחדת שברים סיימה כבר ב-19:34; אינה הנתיב הקריטי של כל ה-workflow. בריצה הקודמת test הסתיים ב-28:27 בעקבות שברים שהתחילו מאוחר. ב-browser-python full-page הוא job ללא needs, ולכן פער התחלה 7:24 מייצג תזמון/המתנה, לא זמן בדיקה. game-free הוא aggregate של ארבע עבודות (629) ולא עוד 27 דקות עבודה: 2 שניות בלבד בריצה האחרונה.

## 3. מה מחכה בתור ולמה
תמונת API שנקראה במהלך הביקורת (לא התחייבות על התור ברגע המיזוג): 178 workflow runs במצב queued, 2 in_progress. שתי עמודות API, 178 מזהים ייחודיים: 166 pull_request, 10 push, 2 workflow_dispatch. טווח created_at: 2026-12-06 16:50:41Z עד 2026-12-30 22:18:07Z. פריטים ישנים חריגים דורשים בירור, לא מניחים שהם צרכו runner כל הזמן.
| Workflow | queued |
|---|---:|
| v24-ci | 18 |
| browser-python | 16 |
| V11 Overlay CI | 16 |
| PR report | 16 |
| intake-budget-pg | 15 |
| Finding attribution | 13 |
| path-ownership | 13 |
| a2-offline | 13 |
| Pipeline identity vs baseline | 12 |
| Gate freeze | 12 |
| intake and architecture regression gates | 12 |
| 148AI V28 Verify | 10 |
| CI fast checks | 10 |
| claude-agents | 2 |

דוגמאות מזהים: 52851516018, 52851515897, 52851515924. אלה runs, לא 178 jobs ולא 178 runners. ב-v24 יש 69 jobs בריצה האחרונה וב-browser-python 39; פתיחת PRים רבים יוצרת עומס מצטבר. הגדרת concurrency בקבצים v24-ci.yml:8–10, browser-python.yml:15–17, intake-budget-pg.yml:13–15, v11-overlay-ci.yml:9–11 מבטלת ריצה קודמת של אותו PR בלבד; אין איחוד בין PRים שונים. עבודות push משתמשות ב-run_id ולכן אינן מבוטלות על ידי push חדש. בדיקות aggregate ממתינות לפי needs. browser-python.yml:23–31 מתעד מעבר ל-private ול-2 vCPU בעבר; לא אימתנו מפרט runner או מכסת חשבון כעת. הסיבה המדויקת ל-queued (runner quota, capacity של GitHub, concurrency, מגבלת חשבון, approval או תקלה) אינה חשופה דרך הרשומות שנקראו. אין גישה לחשבון חיוב/מכסה; לא טוענים שמכסה מוצתה. נדרש dashboard תזמון/job readiness ושעת התחלה, בדיקת מגבלת concurrent jobs וסטטוס GitHub מצד מנהל. לא מבטלים runs ישנים ללא הוראה.

## 4. הצעות לפי סדר ערך — בלי שינוי כיסוי
כל חיסכון הוא תרחיש מותנה, לא מדידה לאחר תיקון ולא סכום מצטבר. שמירת כל בדיקות pytest/JS, כל mutations, reports, required checks, תנאי fail-closed, ו-SHA מדויק. אין להגדיל הוצאה או מספר runners ללא אישור. חוק המחסן 163: איזון שברים מתועד כאן בלבד, לא מוצא מהמחסן ולא מיושם.

| הצעה | בסיס חישוב | חיסכון משוער בזמן קיר |
|---|---|---|
| P0: פיצול full-page לשתי עבודות עצמאיות: suite ו-NC, עם aggregate חובה | 30:30 ו-24:11 כיום סדרתיים; הכנה חוזרת כ-1 דקה | כ-22–24 דקות ב-workflow כשיש שני runners; כל המערכת תיתקל ב-v24 של 35 דקות אם לא ישופר |
| P1: לחלק full-page לשני שברי suite ושני שברי NC לפי זמנים מדודים, כל ארבע העבודות במקביל | אידאל 15:15 ו-12:06, תוספת setup/חוסר איזון 2–6 דקות | לעומת 55:27, כ-34–38 דקות בעבודה זו בלבד; אחרי P0 תוספת 10–14 דקות; עם capacity מוגבלת החיסכון קטן |
| P1: תעדוף פתיחת העבודות הארוכות מוקדם (ללא תור נוסף/הגבלת merge) | full-page התחיל 7:24 לעומת 0:09; v24 browser-tests חיכה כ-16:07 לאחר changes | full-page עד כ-7 דקות, v24 כ-8–16 דקות אם delay נובע מתחרות משאבים; למדוד לפני קביעה |
| P1: לפרק v24 browser-tests לפי קבוצות Node מבודדות ו-aggregate זהה | 18:31 עבודה; חלוקה לשני שברים מאוזנים ~9:15 + setup 1–2 דקות | 6–8 דקות בעבודה, מותנה בתור; לא מורידים אף תרחיש |
| P2: רענון טבלת משקולות לשישה שברי pytest (תכנון בלבד, מחסן 163) | 92:59 / 6 = 15:30, מקסימום 18:36 | עד 3:06 אידאלי; יעד 1–3 דקות, בלי להגדיל שברים תחילה |
| P2: רענון משקולות 56 שברי NC (אותן מוטציות בדיוק) | 336:16 / 56 = 6:00 לעומת 11:16 מקסימום | 2–5 דקות לזנב השברים; עלות וזמן קיר כולל תלויים בתור |
| P2: cache מאומת וגרסאות נעולות ל-Chromium ותלויות; לא cache של תוצאות בדיקה | לדוגמה saved-characters התקנת Chromium 4:00 בריצה אחת מול 0:38 קודמת; בדרך כלל 16–35 שניות | 10–30 שניות לרוב job, עד כ-3 דקות בחריג; לא לסכום על כל jobs כזמן קיר |
| P3: איחוד pushים של אותה משימה לפני פתיחת PR, שימוש בביטול הקיים לאותו PR, לא לדלג על head סופי | 166 queued PR runs ו-10 push; כל SHA סופי עדיין מריץ הכל | 0 דקות ל-job יחיד; אם תזמון עמוס, יעד ניסוי 20% פחות runs מיותרים ו-2–10 דקות פחות המתנה; לא אומדן מוכח |
| P3: שיפור fixtures ותשתית NC: setup משותף רק כשמבודד, אין שיתוף state בין mutants | מוטציות full-page 24:11, pg shard 4 mutations 9:21 | יעד ניסוי 10–20%: 2:25–4:50 ו-0:56–1:52 בהתאמה; לא מאושר לשנות משמעות בדיקה |

תוצאה אפשרית בתנאי capacity: אחרי P0 צוואר הבקבוק נע לכ-35 דקות של v24/תור, מול ~63 דקות היום. יעד ניסוי 35–45 דקות לגל מלא; אחרי P1/P2 למדוד מחדש ולבחון יעד 25–35 דקות. לא מבטיחים; אין לחבר את שורות החיסכון. שיפור capacity בתשלום מחוץ להיקף, קודם למדוד מגבלות ולתכנן במסגרת תקציב מאושר.

## 5. מבחן קבלה לשינוי עתידי
- בסיס: לפחות 5 runs main ו-5 PR לפני ואחרי באותה קבוצת שינויים; P50/P95 job runtime, queue wait מ-ready, end-to-end, runner minutes, false failures וצריכה. לשמור IDs ו-SHA. השוואה על runner size דומה.
- רשימת collected tests ו-control IDs זהה כמולטיסט; כל אחד בדיוק פעם אחת לכל סביבה נדרשת, בלי skip חדש. reports merge נכשל על shard חסר, failed או cancelled. אותו שם required gate נשאר. בדיקות דפדפן מקומיות לפי חוק CLAUDE.md (אין תחרות על אותה מכונה); parallel CI רק ב-runners מבודדים.
- בקרות שליליות מתוכננות: השמטת test/shard/control, duplicate control, missing JUnit, stale artifact SHA, failed shard, cache mismatch — כל אחת חייבת להכשיל aggregate. לא הורצו במסמך בלבד.
- אם אין קיצור מדוד או יש יותר flakiness/עלות בלתי מאושרת — לא למזג. שום שינוי workflow, cost table, schema, ספק או production כאן.
- מסמכי Markdown בלבד עדיין עשויים להפעיל workflows: browser-python.yml:9–13 ו-v24-ci.yml:2–6 אין paths-ignore כולל. לא מבטלים בדיקות כדי לחסוך; לא הפעלנו ידנית jobs. שומרי ההצהרות המלאים לא הורצו בסביבת checkout; אפס מחיקות.

## מה עוד פתוח
מדידת job readiness ו-capacity בפועל, שורש תור הפריטים הישנים, שורש כשל game-free-controls-a (לא נבדק בלוגים), אישור לביצוע והקצאת אחריות. ה-PR מסמך בלבד.

## נספח — כל עבודות שש הריצות
הזמנים בדקות:שניות. התחלה וסיום ביחס ל-created_at של ה-run, לא נתוני חיוב.

### browser-python — [52608777110](https://github.com/Shayfly/desktop-tutorial/actions/runs/52608777110) (9313e88a)
| Job | התחלה מאז יצירת run | זמן עבודה | סיום מאז יצירה | מסקנה |
|---|---:|---:|---:|---|
| browser-python (1) | 9:32 | 15:07 | 24:39 | success |
| browser-python (2) | 6:08 | 9:09 | 15:17 | success |
| browser-python (3) | 10:49 | 10:34 | 21:23 | success |
| browser-python (4) | 5:53 | 13:27 | 19:20 | success |
| channels | 0:20 | 1:17 | 1:37 | success |
| click-flow | 9:02 | 6:00 | 15:02 | success |
| click-flow-controls | 0:07 | 7:18 | 7:25 | success |
| customer-view | 11:18 | 4:49 | 16:07 | success |
| font-range | 4:29 | 1:17 | 5:46 | success |
| full-page | 7:24 | 55:27 | 62:51 | success |
| game-build | 3:58 | 12:40 | 16:38 | success |
| game-clips | 7:38 | 3:57 | 11:35 | success |
| game-continue | 11:42 | 2:37 | 14:19 | success |
| game-drawn | 8:42 | 11:20 | 20:02 | success |
| game-fight-feel-controls | 7:26 | 1:35 | 9:01 | success |
| game-frames | 0:09 | 2:01 | 2:10 | success |
| game-free | 27:00 | 0:02 | 27:02 | failure |
| game-free-controls-a | 0:22 | 16:49 | 17:11 | failure |
| game-free-controls-b | 9:08 | 17:18 | 26:26 | success |
| game-free-playtest | 12:29 | 11:29 | 23:58 | success |
| game-free-tests-a | 10:04 | 16:48 | 26:52 | success |
| game-free-tests-b | 4:56 | 21:37 | 26:33 | success |
| game-kit | 5:40 | 6:30 | 12:10 | success |
| game-kit-controls | 0:26 | 5:52 | 6:18 | success |
| game-rider | 4:47 | 8:26 | 13:13 | success |
| game-roster | 8:45 | 2:46 | 11:31 | success |
| hero-overlay | 0:19 | 1:44 | 2:03 | success |
| legal-chain | 7:07 | 3:13 | 10:20 | success |
| modification-screen | 11:38 | 2:08 | 13:46 | success |
| motion-first-click-controls | 3:29 | 1:05 | 4:34 | success |
| probe-crash | 1:09 | 3:32 | 4:41 | success |
| project-delete | 5:51 | 5:03 | 10:54 | success |
| restaurant-browser | 6:04 | 15:05 | 21:09 | success |
| rtl-verify | 0:09 | 9:48 | 9:57 | success |
| saved-characters | 1:44 | 5:47 | 7:31 | success |
| site-crew-facts | 0:08 | 1:24 | 1:32 | success |
| site-video | 0:27 | 2:25 | 2:52 | success |
| visual-motion | 0:07 | 7:46 | 7:53 | success |
| visual-motion-controls | 7:32 | 5:37 | 13:09 | success |

### browser-python — [52584257840](https://github.com/Shayfly/desktop-tutorial/actions/runs/52584257840) (4a7ddb7d)
| Job | התחלה מאז יצירת run | זמן עבודה | סיום מאז יצירה | מסקנה |
|---|---:|---:|---:|---|
| browser-python (1) | 12:02 | 15:43 | 27:45 | success |
| browser-python (2) | 6:48 | 7:42 | 14:30 | success |
| browser-python (3) | 10:29 | 9:19 | 19:48 | success |
| browser-python (4) | 9:17 | 12:38 | 21:55 | success |
| channels | 0:37 | 1:11 | 1:48 | success |
| click-flow | 0:23 | 6:24 | 6:47 | success |
| click-flow-controls | 1:54 | 7:16 | 9:10 | success |
| customer-view | 13:28 | 4:58 | 18:26 | success |
| font-range | 2:32 | 1:23 | 3:55 | success |
| full-page | 0:09 | 55:55 | 56:04 | success |
| game-build | 6:38 | 12:35 | 19:13 | success |
| game-clips | 0:25 | 3:27 | 3:52 | success |
| game-continue | 0:09 | 3:30 | 3:39 | success |
| game-drawn | 6:31 | 10:34 | 17:05 | success |
| game-fight-feel-controls | 5:06 | 1:28 | 6:34 | success |
| game-frames | 2:41 | 1:54 | 4:35 | success |
| game-free | 34:16 | 0:03 | 34:19 | success |
| game-free-controls-a | 13:08 | 18:59 | 32:07 | success |
| game-free-controls-b | 6:21 | 15:25 | 21:46 | success |
| game-free-playtest | 1:20 | 10:06 | 11:26 | success |
| game-free-tests-a | 0:08 | 16:47 | 16:55 | success |
| game-free-tests-b | 12:07 | 21:55 | 34:02 | success |
| game-kit | 0:15 | 5:44 | 5:59 | success |
| game-kit-controls | 0:08 | 6:23 | 6:31 | success |
| game-rider | 3:20 | 8:41 | 12:01 | success |
| game-roster | 0:07 | 2:36 | 2:43 | success |
| hero-overlay | 0:08 | 2:25 | 2:33 | success |
| legal-chain | 6:57 | 2:58 | 9:55 | success |
| modification-screen | 0:07 | 2:10 | 2:17 | success |
| motion-first-click-controls | 10:02 | 1:11 | 11:13 | success |
| probe-crash | 4:10 | 3:17 | 7:27 | success |
| project-delete | 0:23 | 5:15 | 5:38 | success |
| restaurant-browser | 4:38 | 15:06 | 19:44 | success |
| rtl-verify | 13:08 | 9:48 | 22:56 | success |
| saved-characters | 7:33 | 2:20 | 9:53 | success |
| site-crew-facts | 12:14 | 1:28 | 13:42 | success |
| site-video | 6:50 | 2:03 | 8:53 | success |
| visual-motion | 12:09 | 7:57 | 20:06 | success |
| visual-motion-controls | 6:05 | 6:03 | 12:08 | success |

### v24-ci — [52608777355](https://github.com/Shayfly/desktop-tutorial/actions/runs/52608777355) (9313e88a)
| Job | התחלה מאז יצירת run | זמן עבודה | סיום מאז יצירה | מסקנה |
|---|---:|---:|---:|---|
| browser-tests | 16:26 | 18:31 | 34:57 | success |
| changes | 0:08 | 0:11 | 0:19 | success |
| compose-config | 0:08 | 0:07 | 0:15 | success |
| customer-ui | 35:04 | 0:07 | 35:11 | success |
| light | 0:08 | 0:53 | 1:01 | success |
| negative-controls (1) | 0:18 | 8:20 | 8:38 | success |
| negative-controls (2) | 0:18 | 8:08 | 8:26 | success |
| negative-controls (3) | 0:09 | 10:10 | 10:19 | success |
| negative-controls (4) | 13:42 | 6:59 | 20:41 | success |
| negative-controls (5) | 13:23 | 4:07 | 17:30 | success |
| negative-controls (6) | 15:31 | 4:41 | 20:12 | success |
| negative-controls (7) | 0:28 | 6:52 | 7:20 | success |
| negative-controls (8) | 5:22 | 6:59 | 12:21 | success |
| negative-controls (9) | 12:49 | 5:19 | 18:08 | success |
| negative-controls (10) | 15:10 | 6:20 | 21:30 | success |
| negative-controls (11) | 1:47 | 3:27 | 5:14 | success |
| negative-controls (12) | 0:22 | 3:30 | 3:52 | success |
| negative-controls (13) | 10:26 | 3:57 | 14:23 | success |
| negative-controls (14) | 12:29 | 7:02 | 19:31 | success |
| negative-controls (15) | 2:58 | 5:42 | 8:40 | success |
| negative-controls (16) | 0:12 | 5:33 | 5:45 | success |
| negative-controls (17) | 0:07 | 5:39 | 5:46 | success |
| negative-controls (18) | 0:08 | 5:24 | 5:32 | success |
| negative-controls (19) | 0:08 | 5:48 | 5:56 | success |
| negative-controls (20) | 13:16 | 6:53 | 20:09 | success |
| negative-controls (21) | 13:28 | 5:46 | 19:14 | success |
| negative-controls (22) | 0:44 | 5:17 | 6:01 | success |
| negative-controls (23) | 9:12 | 7:03 | 16:15 | success |
| negative-controls (24) | 0:33 | 5:42 | 6:15 | success |
| negative-controls (25) | 0:09 | 7:08 | 7:17 | success |
| negative-controls (26) | 8:46 | 6:05 | 14:51 | success |
| negative-controls (27) | 14:20 | 2:24 | 16:44 | success |
| negative-controls (28) | 12:28 | 8:12 | 20:40 | success |
| negative-controls (29) | 0:09 | 8:47 | 8:56 | success |
| negative-controls (30) | 10:26 | 6:23 | 16:49 | success |
| negative-controls (31) | 15:44 | 4:36 | 20:20 | success |
| negative-controls (32) | 0:19 | 3:02 | 3:21 | success |
| negative-controls (33) | 0:09 | 9:01 | 9:10 | success |
| negative-controls (34) | 0:09 | 8:56 | 9:05 | success |
| negative-controls (35) | 16:08 | 3:09 | 19:17 | success |
| negative-controls (36) | 15:59 | 3:26 | 19:25 | success |
| negative-controls (37) | 0:10 | 8:25 | 8:35 | success |
| negative-controls (38) | 15:24 | 5:23 | 20:47 | success |
| negative-controls (39) | 0:10 | 6:51 | 7:01 | success |
| negative-controls (40) | 8:00 | 7:25 | 15:25 | success |
| negative-controls (41) | 13:53 | 6:37 | 20:30 | success |
| negative-controls (42) | 14:57 | 4:01 | 18:58 | success |
| negative-controls (43) | 15:11 | 5:36 | 20:47 | success |
| negative-controls (44) | 6:25 | 6:17 | 12:42 | success |
| negative-controls (45) | 7:16 | 3:55 | 11:11 | success |
| negative-controls (46) | 13:19 | 7:32 | 20:51 | success |
| negative-controls (47) | 15:22 | 8:26 | 23:48 | success |
| negative-controls (48) | 14:40 | 3:27 | 18:07 | success |
| negative-controls (49) | 0:21 | 4:21 | 4:42 | success |
| negative-controls (50) | 11:05 | 4:40 | 15:45 | success |
| negative-controls (51) | 16:21 | 5:06 | 21:27 | success |
| negative-controls (52) | 13:50 | 5:48 | 19:38 | success |
| negative-controls (53) | 8:32 | 5:12 | 13:44 | success |
| negative-controls (54) | 14:26 | 11:16 | 25:42 | success |
| negative-controls (55) | 16:15 | 6:51 | 23:06 | success |
| negative-controls (56) | 16:33 | 3:20 | 19:53 | success |
| publish-report | 19:42 | 0:10 | 19:52 | success |
| test | 19:00 | 0:34 | 19:34 | success |
| tests-shard (1) | 0:08 | 16:11 | 16:19 | success |
| tests-shard (2) | 0:09 | 15:29 | 15:38 | success |
| tests-shard (3) | 0:12 | 12:53 | 13:05 | success |
| tests-shard (4) | 0:09 | 18:36 | 18:45 | success |
| tests-shard (5) | 0:24 | 14:42 | 15:06 | success |
| tests-shard (6) | 0:08 | 15:08 | 15:16 | success |

### v24-ci — [52584257635](https://github.com/Shayfly/desktop-tutorial/actions/runs/52584257635) (4a7ddb7d)
| Job | התחלה מאז יצירת run | זמן עבודה | סיום מאז יצירה | מסקנה |
|---|---:|---:|---:|---|
| browser-tests | 15:31 | 17:54 | 33:25 | success |
| changes | 0:15 | 0:13 | 0:28 | success |
| compose-config | 0:07 | 0:07 | 0:14 | success |
| customer-ui | 34:17 | 0:09 | 34:26 | success |
| light | 0:08 | 0:54 | 1:02 | success |
| negative-controls (1) | 0:08 | 6:36 | 6:44 | success |
| negative-controls (2) | 9:07 | 8:41 | 17:48 | success |
| negative-controls (3) | 4:13 | 9:11 | 13:24 | success |
| negative-controls (4) | 10:32 | 10:01 | 20:33 | success |
| negative-controls (5) | 8:59 | 4:01 | 13:00 | success |
| negative-controls (6) | 0:09 | 6:02 | 6:11 | success |
| negative-controls (7) | 10:00 | 6:49 | 16:49 | success |
| negative-controls (8) | 0:08 | 5:23 | 5:31 | success |
| negative-controls (9) | 4:47 | 3:37 | 8:24 | success |
| negative-controls (10) | 0:20 | 4:17 | 4:37 | success |
| negative-controls (11) | 0:07 | 3:13 | 3:20 | success |
| negative-controls (12) | 0:09 | 6:33 | 6:42 | success |
| negative-controls (13) | 5:59 | 5:56 | 11:55 | success |
| negative-controls (14) | 4:01 | 4:10 | 8:11 | success |
| negative-controls (15) | 14:36 | 5:14 | 19:50 | success |
| negative-controls (16) | 11:27 | 3:49 | 15:16 | success |
| negative-controls (17) | 0:08 | 7:30 | 7:38 | success |
| negative-controls (18) | 12:18 | 7:13 | 19:31 | success |
| negative-controls (19) | 7:45 | 5:36 | 13:21 | success |
| negative-controls (20) | 13:54 | 5:11 | 19:05 | success |
| negative-controls (21) | 11:31 | 5:27 | 16:58 | success |
| negative-controls (22) | 14:15 | 4:31 | 18:46 | success |
| negative-controls (23) | 0:07 | 5:45 | 5:52 | success |
| negative-controls (24) | 6:50 | 10:27 | 17:17 | success |
| negative-controls (25) | 5:26 | 4:58 | 10:24 | success |
| negative-controls (26) | 8:19 | 7:36 | 15:55 | success |
| negative-controls (27) | 12:36 | 3:08 | 15:44 | success |
| negative-controls (28) | 13:03 | 7:22 | 20:25 | success |
| negative-controls (29) | 0:08 | 10:28 | 10:36 | success |
| negative-controls (30) | 0:09 | 5:10 | 5:19 | success |
| negative-controls (31) | 0:07 | 4:25 | 4:32 | success |
| negative-controls (32) | 0:20 | 3:45 | 4:05 | success |
| negative-controls (33) | 0:07 | 5:52 | 5:59 | success |
| negative-controls (34) | 0:09 | 6:15 | 6:24 | success |
| negative-controls (35) | 0:12 | 3:08 | 3:20 | success |
| negative-controls (36) | 5:45 | 6:16 | 12:01 | success |
| negative-controls (37) | 14:06 | 6:06 | 20:12 | success |
| negative-controls (38) | 6:54 | 5:16 | 12:10 | success |
| negative-controls (39) | 1:13 | 3:28 | 4:41 | success |
| negative-controls (40) | 8:13 | 7:25 | 15:38 | success |
| negative-controls (41) | 7:44 | 5:38 | 13:22 | success |
| negative-controls (42) | 0:08 | 6:45 | 6:53 | success |
| negative-controls (43) | 0:07 | 4:50 | 4:57 | success |
| negative-controls (44) | 4:59 | 5:27 | 10:26 | success |
| negative-controls (45) | 13:29 | 6:52 | 20:21 | success |
| negative-controls (46) | 6:41 | 10:49 | 17:30 | success |
| negative-controls (47) | 13:04 | 9:15 | 22:19 | success |
| negative-controls (48) | 10:42 | 3:27 | 14:09 | success |
| negative-controls (49) | 14:24 | 8:34 | 22:58 | success |
| negative-controls (50) | 0:08 | 6:34 | 6:42 | success |
| negative-controls (51) | 6:31 | 4:50 | 11:21 | success |
| negative-controls (52) | 0:44 | 7:21 | 8:05 | success |
| negative-controls (53) | 7:01 | 5:55 | 12:56 | success |
| negative-controls (54) | 8:30 | 5:30 | 14:00 | success |
| negative-controls (55) | 11:34 | 7:56 | 19:30 | success |
| negative-controls (56) | 4:44 | 5:25 | 10:09 | success |
| publish-report | 28:34 | 0:12 | 28:46 | success |
| test | 27:56 | 0:31 | 28:27 | success |
| tests-shard (1) | 0:08 | 12:21 | 12:29 | success |
| tests-shard (2) | 13:48 | 12:21 | 26:09 | success |
| tests-shard (3) | 3:45 | 14:16 | 18:01 | success |
| tests-shard (4) | 10:16 | 17:33 | 27:49 | success |
| tests-shard (5) | 0:08 | 15:37 | 15:45 | success |
| tests-shard (6) | 13:31 | 14:16 | 27:47 | success |

### intake-budget-pg — [52608777257](https://github.com/Shayfly/desktop-tutorial/actions/runs/52608777257) (9313e88a)
| Job | התחלה מאז יצירת run | זמן עבודה | סיום מאז יצירה | מסקנה |
|---|---:|---:|---:|---|
| changes | 0:08 | 0:14 | 0:22 | success |
| pg | 16:45 | 0:07 | 16:52 | success |
| pg-tests (1) | 6:04 | 10:11 | 16:15 | success |
| pg-tests (2) | 0:35 | 6:24 | 6:59 | success |
| pg-tests (3) | 6:22 | 9:27 | 15:49 | success |
| pg-tests (4) | 2:10 | 11:36 | 13:46 | success |

### V11 Overlay CI — [52608777219](https://github.com/Shayfly/desktop-tutorial/actions/runs/52608777219) (9313e88a)
| Job | התחלה מאז יצירת run | זמן עבודה | סיום מאז יצירה | מסקנה |
|---|---:|---:|---:|---|
| validate | 14:08 | 0:05 | 14:13 | success |
| validate-checks | 0:07 | 0:30 | 0:37 | success |
| validate-shard (1) | 2:16 | 10:05 | 12:21 | success |
| validate-shard (2) | 4:40 | 8:42 | 13:22 | success |
| validate-shard (3) | 0:09 | 10:32 | 10:41 | success |
| validate-shard (4) | 0:21 | 13:16 | 13:37 | success |
