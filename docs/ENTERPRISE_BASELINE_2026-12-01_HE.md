# 2026-12-01 — קו בסיס מדוד למנוע הבנייה (Codex)

מקור: פרויקט Neon הייצורי `148ai-db-v2`, שאילתות SELECT מצרפיות. הקבוצה כוללת את כל הבניות שנוצרו מ־2026-11-17 00:00 UTC ועד 2026-12-01 00:00 UTC (גבול עליון בלעדי). זהו חלון קבוע ששחזר את ספירת העברת המקל. הוספת יום 1 בדצמבר מוסיפה כשל אחד. הצלחה ראשונה לפי `evidence_json.first_pass = true`, הצלחה סופית לפי `status = ready`.

- 30 בניות, מהן 1 בסבב הראשון (3.3%), 8 מוכנות (26.7%), 21 נכשלו ו־1 בוטלה.
- לבניות עם תיקונים וחותמות זמן: 258–822 שניות מ־`started_at` ל־`finished_at`. לבניות מוכנות עם תיקונים: 265–637 שניות.
- 611 קריאות ספק מתועדות, $15.3922 עלות מודלים נמדדת. תיקונים: 419 קריאות ו־$9.8904 (64.3%). תיקוני Sonnet לבדם: 182 קריאות, $7.0886, אפס אסימונים ממטמון.
- קודי כשל סופיים: אימות 11, התאמת תמונה 4, מודל לא זמין 3, זכויות 1, מדיניות פרסום 1, תוכן אתר 1. הקודים מסווגים תוצאה סופית; זיהוי שורש הכשל דורש בדיקת ראיות לכל בנייה.
- משך מצטבר בטבלאות הוא סכום זמני ניסיונות, כולל אימות כשקיים, ולכן אינו זמן שעון. העלות היא `metered_cost_usd` מתוך `task_attempts`. מדידת עלות לפי סוכן, איכות חזותית, התאמה לדרישות וכשלי פריסה לפי build עדיין פתוחה.

| שלב | קריאות ספק | עלות מודלים בדולר | שניות מצטברות |
|---|---:|---:|---:|
| architecture | 28 | 0.7827 | 622.7 |
| codegen | 28 | 2.6817 | 1722.8 |
| general | 13 | 0.0009 | 43.4 |
| repair | 419 | 9.8904 | 3758.5 |
| review | 123 | 2.0364 | 989.8 |
| verification | 0 | — | 2567.7 |

| שלב | מודל | קריאות | עלות מודלים בדולר | אסימוני מטמון |
|---|---|---:|---:|---:|
| architecture | claude-sonnet-5-5 | 14 | 0.6362 | 0 |
| architecture | gemini-3.8-flash | 11 | 0.1034 | 2219 |
| architecture | gpt-6-luna | 2 | 0.0043 | 0 |
| architecture | gpt-6.1-sol | 1 | 0.0388 | 0 |
| codegen | claude-sonnet-5-5 | 18 | 2.0941 | 0 |
| codegen | gemini-3.8-flash | 10 | 0.5876 | — |
| general | gemini-3.1-flash-lite | 3 | 0.0002 | — |
| general | gpt-6-luna | 10 | 0.0008 | 0 |
| repair | claude-sonnet-5-5 | 182 | 7.0886 | 0 |
| repair | gemini-3.1-flash-lite | 38 | 0.3266 | 22486 |
| repair | gemini-3.5-flash-lite | 16 | 0.2060 | — |
| repair | gemini-3.8-flash | 178 | 2.1361 | 5328 |
| repair | gpt-6.1-sol | 5 | 0.1332 | 0 |
| review | claude-sonnet-5-5 | 9 | 0.2619 | 0 |
| review | gemini-3.8-flash | 31 | 0.2205 | 3285 |
| review | gpt-6-luna | 3 | 0.0058 | 0 |
| review | gpt-6.1-sol | 80 | 1.5482 | 28160 |

## שחזור

```sql
SELECT status,count(*),count(*) FILTER(WHERE evidence_json::jsonb->'first_pass'='true'::jsonb) first_pass,min(round(extract(epoch FROM finished_at-started_at))) FILTER(WHERE repair_rounds>0) repaired_min_s,max(round(extract(epoch FROM finished_at-started_at))) FILTER(WHERE repair_rounds>0) repaired_max_s FROM build_jobs WHERE created_at >= '2026-11-17T00:00:00Z' AND created_at < '2026-12-01T00:00:00Z' GROUP BY status;

SELECT task_type,model,count(*) FILTER(WHERE kind='provider_call') calls,round(sum(metered_cost_usd)::numeric,4) metered_usd,sum(cached_tokens) cached_tokens,round(sum(latency_ms)/1000.0,1) cumulative_seconds FROM task_attempts a JOIN (SELECT id FROM build_jobs WHERE created_at >= '2026-11-17T00:00:00Z' AND created_at < '2026-12-01T00:00:00Z') b ON b.id=a.build_id GROUP BY GROUPING SETS ((task_type,model),(task_type),()) ORDER BY task_type NULLS LAST,model NULLS LAST;

SELECT error_code,count(*) FROM build_jobs WHERE created_at >= '2026-11-17T00:00:00Z' AND created_at < '2026-12-01T00:00:00Z' AND status='failed' GROUP BY 1 ORDER BY 2 DESC;
```

## מצב הענפים והבקשות

ענף השדרוגים `6131088e1ad5be097196dcf06c6d1dbd0eb00cc6`. `main` בעת הבדיקה `860276133e75d36527104750fc37d1dad8a9ca0a`. [#628](https://github.com/Shayfly/desktop-tutorial/pull/628) מוזג ב־`5477ef87dd93b82dfe6ffe137444e6cdbcf9f7c5`. 118 בדיקות ממוקדות ו־5 תתי־בדיקות עברו מקומית בענף, בכללן ארבע בדיקות Chromium ב־`tests/test_section_library.py::ASiteOfPages`. בדיקת `test_images_still_go_only_to_a_model_with_vision_evidence_so_opus_review_of_a_screenshot_is_refused` אימתה את דחיית התמונות לפני פנייה לספק ב־[#631](https://github.com/Shayfly/desktop-tutorial/issues/631). [בדיקת CI מהירה](https://github.com/Shayfly/desktop-tutorial/actions/runs/46698772676) ירוקה על הענף. מסירת השדרוגים דורשת תיקון בידי מחבר נפרד מהמדווח, חבילה מלאה, CI על SHA סופי, מיזוג מורשה ואימות חי. לקראת השוואת ביצועים יש לשמור שוב את אותו חתך, את שלב הכשל הראשון ואת דוח עלויות הניסיונות.

| PR | פעולה נדרשת לפי תמונת GitHub ב־2026-12-01 |
|---|---|
| #625 | אבחון CI אדום וממצא B1 מההעברה לפני הרצה בתשלום |
| #611 | פתרון קונפליקטים |
| #609 | פתרון קונפליקטים ואימות מגבלות הספק, כולל השוואה לענף השדרוגים |
| #607 | תיקון בדיקות אדומות ובדיקת אישור להוצאה של WH-120 |
| #605 | פתרון קונפליקטים ואישור מפורש למיגרציה |
| #604 | פתרון קונפליקטים ובדיקת חפיפה מול המחסן הנוכחי |
| #603 | טיוטה במחסן 137/153 |
| #602 | אבחון בדיקות אדומות וביטולים; מסלול בתשלום כפוף להחלטת הבעלים |
| #601 | פתרון קונפליקטים ובדיקת חפיפה עם מדידת השדרוגים |
| #600 | תיקון או אבחון בדיקות אדומות |
| #599 | פתרון קונפליקטים |
| #598 | טיוטה עם קונפליקטים; אישור בעלים לפני מחיקה בייצור |
| #597 | פתרון קונפליקטים ובדיקת חפיפה מול כלי CI הנוכחיים |
| #591 | טיוטה עם קונפליקטים; להשוות מול מדידת השדרוגים |
| #587 | פתרון קונפליקטים ובדיקת ההקפאה על שלב ה־browser probe בפריסה |
| #586 | פתרון קונפליקטים ובדיקת חפיפה מול מימוש ריבוי העמודים ב־#628 |
| #573 | פתרון קונפליקטים ובדיקת חפיפה מול #628 |
| #569 | פתרון קונפליקטים |
