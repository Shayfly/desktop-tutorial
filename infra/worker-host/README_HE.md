# שרת הבנייה של 148AI (worker host)

השרת מריץ שני רכיבים:
- **worker**: מושך משימות בנייה מהתור ב־Redis ומבצע אותן.
- **sandbox-runner**: מריץ את הקוד שנוצר בתוך Docker מבודד, בלי גישה לרשת.

כל המידע נשמר בשירותים המנוהלים (Neon, Upstash, R2). השרת עצמו לא מחזיק שום מידע ייחודי, ואפשר למחוק אותו ולהקים מחדש בכל רגע.

אין חיבור נכנס חוץ מ־SSH. הפריסה נעשית דרך GitHub Actions שרץ על השרת עצמו (self-hosted runner, תווית `omni-worker`).

## הקמה חד־פעמית

1. **אסימון רישום ל־runner (בתוקף שעה אחת).** ב־GitHub: Settings ← Actions ← Runners ← New self-hosted runner ← Linux. מהשורה `./config.sh --url ... --token XXXX` מעתיקים רק את הערך של `--token`. לא שולחים אותו בצ'אט.
2. **יצירת השרת — Oracle Cloud Always Free (ההחלטה).**
   - Home region: **Germany Central (Frankfurt)**, קרוב ל־Neon, Upstash ו־R2. אי אפשר לשנות אותו אחרי ההרשמה.
   - Compute ← Instances ← Create instance:
     - Image: **Ubuntu 24.04**.
     - Shape: **VM.Standard.A1.Flex** (Ampere/arm64), עם 2 OCPU ו־12GB RAM. זה בתוך המכסה החינמית.
   - בעמוד היצירה, תחת Show advanced options ← Management ← **Cloud-init script**, מדביקים:
     ```
     #!/bin/bash
     export RUNNER_TOKEN=<האסימון מסעיף 1>
     ```
     ומיד אחר כך את כל התוכן של `bootstrap.sh`. הסקריפט תומך ב־arm64.
   - אם אין קיבולת A1 באזור (קורה לפעמים), החלופה היא Hetzner Cloud CX22 עם Ubuntu 24.04 ואותו cloud-init.
3. **מפתח Gemini.** ב־aistudio.google.com ← Get API key. המפתח נכנס **רק** לסוד `WORKER_ENV` בסעיף הבא, בשורה `GEMINI_API_KEY=`. לא שולחים אותו בצ'אט ולא שומרים אותו ב־Git.
4. **הסוד `WORKER_ENV` ב־GitHub.** ב־Settings ← Secrets and variables ← Actions ← New repository secret יוצרים סוד בשם `WORKER_ENV`.
   - התוכן הוא הקובץ `.env.example` אחרי מילוי הערכים.
   - הערכים זהים לאלה שמוגדרים ב־Vercel Preview, ובנוסף מפתח ספק ה־AI.
   - ערכי R2 (`OMNI_S3_*`) חייבים להיות אותם ערכים שעובדים ב־Preview. כדאי לבדוק אותם קודם ב־`/r2-diagnostics` (התחברות ב־Preview נדרשת).
5. **הפעלה.** ב־GitHub: Actions ← "Deploy build worker" ← Run workflow. הריצה:
   - בונה את ה־images.
   - מריצה את מיגרציות מסד הנתונים באופן אוטומטי (`python -m omni_prod.migrate`).
   - מפעילה את ה־worker.

   בסוף הלוג מופיע `Listening on omni-builds`.
6. **הרשאת QA לבדיקות (פעם אחת, אחרי סעיף 5).** ב־GitHub: Actions ← "Internal entitlement" ← Run workflow:
   - action = `grant`
   - email = כתובת החשבון ב־148AI
   - reason = `Golden E2E #1`

   ההרשאה נקשרת לחשבון, מתועדת, ואפשר לבטל אותה עם `revoke`. היא פעילה רק ב־staging.

## שני תפקידים, אותו cloud-init (החלטת הבעלים, 2026-11-30)

המשתנה `HOST_ROLE` ב־cloud-init (לפני תוכן `bootstrap.sh`) קובע מה השרת:

| `HOST_ROLE` | שרת | משתמש | תווית ה־runner | מה מותקן |
|---|---|---|---|---|
| `worker` (ברירת מחדל) | שרת הבנייה: Hetzner CAX31 (arm64, 8 vCPU, 16GB, Ubuntu 24.04) | `omni` | `omni-worker` | כמו תמיד: סוד ה־sandbox, תיקיות ה־sandbox |
| `ci` | שרתי ה־CI: ה־Oracle A1 הקיים אחרי שה־worker עובר, ו־Oracle A1 חינמי שני (2 OCPU, 12GB) | `omnici` | `omni-ci` | docker, apt, sudo בלי סיסמה (כמו runner של GitHub), בלי סודות של ה־worker |

```
#!/bin/bash
export HOST_ROLE=ci
export RUNNER_TOKEN=<אסימון שהבעלים יצר בעצמו, לכל שרת אסימון נפרד>
```

- כל שרת צריך **אסימון רישום משלו** (בתוקף שעה): GitHub ← Settings ← Actions ← Runners ← New self-hosted runner. הבעלים יוצר אותו, ולא מדביקים אותו בצ'אט.
- שם ה־runner הוא שם המחשב, ולכן שני שרתי CI נרשמים כשני runners עם אותה תווית `omni-ci`, ו־GitHub מחלק להם עבודות.
- עד שה־worker עובר: ה־runner השני על ה־Oracle הקיים מוקם עם `infra/worker-host/ci-runner-setup.sh` (ראו `docs/ops/ci-self-hosted-bridge.md`), לא עם `bootstrap.sh`.
- אחרי המעבר, ה־Oracle הקיים מפסיק להריץ את ה־worker ורק מריץ `omni-ci`: מסירים את ה־runner `omni-worker` מהמכונה (Settings ← Runners ← Remove), ומקימים אותה מחדש עם `HOST_ROLE=ci`.

## ניתוב בין מודלים

הקובץ `model-catalog.json` מכיל את רשימת המודלים, המחירים והאיכות של כל אחד.

לכל בקשה נבחר המודל **הזול ביותר** שעומד ברף האיכות `OMNI_MODEL_MIN_QUALITY`. אם הוא נכשל, הבקשה עוברת למודל הזול הבא.

מודל שהמפתח שלו לא מוגדר לא נבחר בכלל.

תקציב המודלים לבנייה נקבע ונשמר מראש ב־Vercel, לפני שהבנייה נכנסת לתור. ה־worker מוגבל אוטומטית לסכום שנשמר, גם אם ההגדרה בשרת גבוהה יותר.
