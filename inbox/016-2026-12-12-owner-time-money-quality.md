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

## Decisions on the open items (2026-12-12, evening)

Owner's words (chat), recorded verbatim, with what each one means:

"אם לא צריך את הענפים האלה שחושפים סודות, ואין בהם משהו שהוא יהיה, תמחוק אותם אם צריך."
- Delete `codex/148ai-verified-intake-2026-10-12` (tip e7c1a0e6017ec203acf607086bd947063f560fde) and `milestone/pre-staging-2026-10-05` (tip b68bbc64ae0254e428135f6cad79a0682005ad3c) if nothing in them is needed. Checked: the first has no file that is missing from main; the second has three one-time diagnostic workflows (founder QA grant, public ingress probe, ssh recover) that already ran. Both tips are also reachable from other branches (Shayfly-patch-1, agent-upgrade/*). A deleted branch can be recreated from the tip SHA above.

"לגבי הגודל המקסימלי אז אני רוצה שתגדיל את מה שצריך. אמרתי לך, מה שחשוב לי זה איכות ומהירות."
- No cut to the architecture call's 128000-token output cap. Quality and speed are the priority.

"האם כרגע אני כבר יכול לבצע את 10 הבריפים של הבדיקה."
- Answered: not yet. Production still runs the old stop (1020 s) until #720 and #712 are merged and deployed.

"כרגע 2 נראה לי שזה לא ממש חשוב, אבל תשמור את זה כי אנחנו עדיין בלי לקוחות."
- Moving NEON_API_KEY and VERCEL_AUTOMATION_BYPASS_SECRET into a GitHub Environment restricted to main is deferred, not dropped. Revisit before the first customer.

"לגבי 6, אם זה לא משהו שהוא חשוב, פשוט תמחוק אותו."
- The drill alerts (#635, #637) are closed as superseded by #718. The Golden E2E alert (#544) stays: AGENTS.md working rule 4 says a critical path that has not run for 7 days is broken, and the daily check reopens it.

"לא כל כך הבנתי את 7."
- One build worker is shared by the owner's long builds and customer builds. No change; to be explained again in plain words. Default: leave as is until there are customers.

## Correction (Claude Code, 2026-12-12)

The line above, "Both tips are also reachable from other branches (Shayfly-patch-1, agent-upgrade/*)", is false for one of the two branches. The owner's quotes above stay as he wrote them.

- `codex/148ai-verified-intake-2026-10-12` (tip e7c1a0e6017ec203acf607086bd947063f560fde): true. The branch is already gone and the tip is reachable from other branches.
- `milestone/pre-staging-2026-10-05` (tip b68bbc64ae0254e428135f6cad79a0682005ad3c): not true. `gh api repos/Shayfly/desktop-tutorial/compare/b68bbc64...Shayfly-patch-1` reports the branches diverged (Shayfly-patch-1 is behind by 8), and the agent-upgrade branches give the same result. The branch holds 8 commits that main lacks: one-time diagnostic workflows for issue #22 (`148ai-ssh-recover.yml`, `148ai-public-ingress-probe.yml`, `148ai-founder-qa-grant-2026-10-13.yml`, and two diagnostic commits). All are one-off and historical, and nothing the product uses; the main session read them. Deleting the branch would make those 8 commits unreachable from any branch.
- The owner's decision to delete `milestone/pre-staging-2026-10-05` rested on the wrong claim. Nothing is deleted until the main session asks him to re-confirm; it has not been deleted by this PR.

## Further decisions, evening of 2026-12-12

Owner's words (chat), verbatim, with the item each one answers. Recorded by Claude Code; the earlier quotes in this file are unchanged.

"כן ולא אחרי"
- Answers: game graphics via Google (a cartoon hero made from the customer's photo, and generated stage backgrounds). The recorder's reading: yes, and do not wait until #734 is merged. The wording is ambiguous ("not after" could also be read as "not afterwards"), so this reading is to be confirmed with the owner before anything is built on it.

"לכל בניה"
- Answers: the 90-minute ceiling. Reading: per build in total, not per run. This matches the ceiling recorded above ("עד תקרה של 90 דקות").

"לאשר"
- Answers: the three named ref exceptions in PR #722. Approved.

The owner confirmed that the failed-build screenshot he sent was "מלפני כמה ימים" (an old build, a few days ago, not a new failure).

"כן, נעשה השוואה צד לצד"
- Answers: whether to compare the restaurant brief "קמח וחמאה" side by side against ChatGPT's result. Yes. Not started.
