# Owner order 2026-12-12: time, money, measurement, quality bar, process

Recorded by Claude Code from the owner's messages in the chat. His words are quoted as he wrote them. Whatever is not in quotation marks is the recorder's summary.

## Time and money for the owner's builds (2026-12-12)

"לא מעניין אותי שנגמר הזמן… אני מעדיף שיהיה ללא הגבלת זמן, העיקר שהוא יבנה לי בסוף את מה שצריך."

"סבבה, נמשיך עם ללא הגבלת זמן, עד תקרה של 90 דקות, כמו שאמרת, בשביל הבטיחות."

"גם שלא יהיה הגבלה של בנייה בכסף. אני לא רוצה שבנייה גם של $5 ושל $10 לא תפריע פה. אני רוצה לראות עלויות של זמן ועלויות, אני רוצה לראות מדידה של זמן, כמה לוקח לנו לבנות אתר מסוים וכמה עולה לנו כסף."

Summary: the owner's account only; ceiling 90 minutes; no per-build money limit that stops a legitimate build; the 25 USD / 400-call runaway bound stays (`pricing.FOUNDER_SAFETY_BUILD_USD`) and the owner may remove it. Wanted: a measurement of time and cost per build.
Implemented in #720 (time) and a follow-up measurement PR (not started). Until they merge the old behaviour stands.

## Provider approval (2026-12-11)

"כן, תאשר את Gemini Flash של גוגל כגיבוי" - Gemini Flash by Google (direct, with `GEMINI_API_KEY`) is the image-review fallback after Sonnet. Relayed by Claude Code in the chat; the owner did not write it on the pull request. PR #712.

## Process (2026-12-12)

"שניהם, אבל רק למשימות חדשות לשדרוג התוצאות שרואה הלקוח לגבי הכול"

Summary: both of the proposals, one session per new task and no full local suite (CI runs it), only for new tasks that upgrade what the customer sees. Recorded in CLAUDE.md section 2 rule 8.

## Quality bar (2026-12-12)

"אנחנו לא מייצרים תוצאות גנריות אני רוצה שיהיה לסוכנים סקילים וכלים לדעת לייצר כל הכול ברמה הכי גבוהה שיש מבחינת קוד בניה עיצוב יאני מצפה לתוצאות יותר טובות משל אדם מקצועי"

Summary: no generic output, for everything the platform builds. Agents need skills and tools to produce code, build and design at the highest level. The bar is a result better than a professional person's. The bar has no measurement yet; measure before claiming. The acceptance briefs are written by the owner himself ("אתה לא עושה בריפים").

## Reporting (2026-12-11)

Every pull request number mentioned to the owner comes with a plain-language line on what it does. Saving time: no noisy replies to background or preview notifications; no actions that have no point.
