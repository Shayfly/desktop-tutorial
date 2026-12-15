# V2 stage A: synthesis (capability map, one source of truth, connect-now, broken parts, work plan, what is not verified)

מקלאוד קוד. Stage A of the owner's directive "148AI Enterprise Agent OS V2" (2026-12-14), closing document. Docs only: no code, test, flag, registry, production system or database was changed or queried to write it.

Order being executed: the directive "148AI Enterprise Agent OS V2" (owner, chat, 2026-12-14), section 21 stage A, and section 24 for the shape of the work plan. The highest-numbered file in `inbox/` is `016-2026-12-12-owner-time-money-quality.md`; it does not conflict. The directive text itself is not in the repository (the audit files cite its section numbers), and this PR does not add it: nothing is authored in `inbox/`.

---

## 1. סיכום לבעלים (בעברית פשוטה)

**מה עשינו.** עברנו על כל מה שהוראתך ביקשה לבדוק: 54 סוכנים, 61 תפקידים, 262 סקילים (בשלוש רשימות), רישום נוסף של 427 סקילים, כ-134 כלים ומודלים, 297 מתגי הפעלה ו-29 שלבי הבנייה. לכל רכיב שאלנו שאלה אחת: האם הוא באמת עובד בבנייה, או שהוא רק כתוב על הנייר. נתנו לכל אחד ציון מ-0 עד 10 לפי הסולם שלך, ורק כשיש ראיה. זו בדיקה בלבד: לא שינינו קוד ולא נגענו בייצור.

**התמונה במשפט אחד.** זה מטבח של מסעדה שעל הדלת שלו תלויים 54 שלטים ("שף", "קונדיטור", "מרקים"), ובפועל עובד שם מטבח אחד עם סדר קבוע ושלושה עובדים: מי שמתכנן, מי שמבשל ומי שמתקן. חלק מהשלטים מסמנים תחנות שבאמת עובדות, והרישום פשוט לא יודע על זה. חלק אחר מסמן תחנות שלא קיימות. הרישום והמציאות סותרים זה את זה בשני הכיוונים.

**מה המספרים אומרים** (לפי הביקורת):
- רוב מה שעובד מגיע לרמה 5 או 6: פרוס, מופעל, ולפעמים נראה בבנייה אמיתית אחת. **אף רכיב לא הגיע לרמה 7** (אמין בכמה בניות שונות). הסיבה פשוטה: שלוש הבניות האחרונות שלך, ב-13 וב-14 בדצמבר, נכשלו, ובמסלולים של אתרי הספרייה ושל המשחקים אין בכלל בנייה מוצלחת מצוטטת במאגר.
- סוכנים: 2 ברמה 0, 7 ברמה 1, 1 ברמה 2, 1 ברמה 4, 24 ברמה 5, 19 ברמה 6. סקילים: מ-262, 114 הם רק רשומים (רמה 0) ו-76 מופעלים.
- הדברים שחסרים לגמרי: וידאו, קול, מוזיקה, עריכת תמונות, הסרת רקע, אנימציה, אוטומציות, חיבור לשירותים חיצוניים, מסירה ללקוח.

**מה שבור, ומה השורש.**
1. **הלולאה של בניית הפילאטיס (bld_590d9bc2).** הבדיקה שהמחולל כתב לעצמו קראה תאריך כאילו הוא מספר טלפון, ולא הייתה דרך לומר "הבדיקה עצמה שגויה". שישה סבבי תיקון חזרו על אותה נקודה. התיקון (#755) מוזג, והוא פועל בחשבון שלך בלבד. **עדיין אין הוכחה בבנייה אמיתית**: צריך שתריץ את בריף הפילאטיס מהטלפון אחרי שהעובד מעודכן.
2. **הרישומים סותרים את הקוד.** למשל: 22 מתוך 42 תפקידים שהרישום מכנה "לא קיים" כבר יש להם קוד שהבנייה מפעילה. הסוכן שמייצר תמונות מסומן "חסום", אבל 17 תמונות נוצרו בבנייה שלך. ארבעת סוכני המשחקים מסומנים "לא קיים", וקוד המשחקים פרוס ופועל בחשבון שלך.
3. **אין בודק עצמאי.** כמו טבח שטועם את המנה של עצמו: אותו מודל כותב את הקוד ובודק אותו, והבדיקות שמכריעות הן הבדיקות שהמחולל כתב. זה הפער הגדול ביותר מול הדרישה שלך (סעיף 39).
4. **"מחובר" נרשם גם בלי ראיה.** 14 מתוך 20 הסקילים של זמן ריצה מסומנים "מחובר" בלי שום בדיקה שהם רצו או שינו תוצאה.
5. **מתגי הפעלה שנכשלים לכיוון מסוכן.** כ-30 מתגים מקבלים בשקט ערך לא מוכר. בשלושה מהם טעות הקלדה מכבה הגנה: בדיקת ההיתכנות (`OMNI_FEASIBILITY_GATE`), זיהוי סביבת הייצור (`OMNI_ENV`) ומתג עצירת ההוצאה (`OMNI_ZERO_COST_MODE`). זה כמו מתג אזעקה שטעות בכתיבה שלו מכבה אותה.
6. **תקלה קטנה אחת בקוד:** אם התראת האשראי עצמה נכשלת, חסרה שורת ייבוא (`logging` בקובץ `routed_gateway.py`), והמערכת נעצרת במקום לעבור לספק הגיבוי. התקלה אומתה ב-`f6aa9cff`, ותוקנה מאז ב-main על ידי #759 (`eea95fb4`, שורה 3 של הקובץ היא `import logging`). לא נשאר כאן דבר לתקן.
7. **אבטחה.** סקירה נפרדת מצאה פרצה חמורה אחת שהביקורת פספסה (הבדיקה האוטומטית שלנו עקבה אחרי הפניות לכתובות פנימיות) ותוקנה ב-#757. הביקורת גם הגזימה בטענה על "גישה לכל הסודות": היא לא נובעת מהקוד. **נשארו שלושה ממצאים לשיקולך**: (א) הצגות המקדימות של לקוחות יכולות לצאת לאינטרנט ולהגיע זו לזו (מסקנה מהקוד, לא נבדקה על השרת), (ב) תצוגה אחת יכולה למלא את הדיסק, (ג) תצוגה יכולה לתקוע את הגיבוי הלילי.

**מה אפשר לחבר מיד** (כבר בנוי, לא מחובר או כבוי): בדיקות איכות שאף אחד לא קורא להן; שער השחרור הכפול; תכנית בנייה שכרגע רק נרשמת ולא מנחה (`OMNI_PLAN_DRIVEN`); פרסום אתרים (כבוי; כפתור הפרסום קיים בממשק אך מחובר רק להודעה שהפרסום לא מוגדר); התחברות לאתרים שנבנים (כבויה); וצוות העיצוב, התיקון החכם ומשחקים שפועלים רק אצלך ולא אצל לקוחות. הרשימה המלאה בסעיף 5.

**מה אנחנו מבקשים ממך להחליט** (סעיף 7 מסמן כל החלטה במקומה):
1. להריץ בנייה להוכחה (בריף הפילאטיס) מהטלפון. עולה כסף מהתקרה הקיימת שלך.
2. לאשר שאילתת קריאה בלבד אחת לייצור: כמה ריצות היו לכל סוכן ב-30 הימים האחרונים (בלי טקסט של לקוחות). בלעדיה אי אפשר לאמת בפועל רמה 6 לרוב הרכיבים.
3. האם הצגות מקדימות של לקוחות רשאיות לצאת לאינטרנט (בנייה שדורשת "שליחת הודעות החוצה" מול סיכון לניצול לרעה). זו החלטת מוצר.
4. סדר העבודה: אנחנו ממליצים **קודם הוכחת בנייה אחת מוצלחת (שלב ד'), ובמקביל תיקונים קטנים בטוחים**, ורק אחר כך איחוד הרישומים. ההוראה שלך מציבה את האיחוד לפני ההוכחה, ובמקביל אומרת שהעדיפות המיידית היא מסלול בנייה שעובד. אנחנו מבקשים הכרעה.
5. הפעלת היכולות שכרגע רק בחשבון שלך (צוות עיצוב, תיקון חכם, משחקים) גם ללקוחות: כל אחת מוסיפה עלות לכל בנייה, ולכן דורשת אישור הוצאה ותמחור.
6. אישור עקרוני לאיחוד הרישומים לאחד לכל נושא, כולל מחיקת הכפילויות רק אחרי שהחדש עובד (לא נמחק דבר בלי אישור).

**מה לא נבדק, בגלוי** (פירוט בסעיף 8): לא הרצנו אף בדיקה ולא שאלנו את בסיס הנתונים, ולכן "אומת בבנייה אמיתית" מבוסס בעצם על בנייה אחת שנכשלה. הערכים בפועל של המתגים בשרת ובוורסל לא נקראו. הביקורת בדקה לעומק רק חלק מהשורות: כ-80 מתוך 134 שורות כלים ומודלים, 240 מתוך 297 מתגים ו-10 מתוך 29 שלבי שרשרת לא נבדקו בידי בודק שני. כל מספר שאין לו מקור מסומן "הערכה".

**מה עוד פתוח:** ראו את הסעיף האחרון במסמך.

---

## 2. Scope, method and provenance

- **Audited SHA:** `618c0b8c` (origin/main, "Website crew on the code builder ... (#748)", 2026-12-14). The build worker ran this SHA (deploy-worker run 49337679256); Vercel production ran `bd0b12bc` (#737). Source: the audit files, "Facts used for every row".
- **Raw audit files** (all under `docs/audit/v2-stage-a/`, brought into this PR unchanged from `origin/claude/v2-audit-stage-a`, commits `040fd79`, `0d3d19d`, `a45fa763`):

  | file | covers | rows |
  |---|---|---|
  | `agents.md` | the 54 Agent OS agents | 54 |
  | `roles.md` | the 61 professional roles | 61 |
  | `skills_section9_and_runtime.md` | 137 section-9 skills, 21 runtime prompt skills (20 + site_auth), 104 `skills_registry` entries | 262 ids |
  | `skills_agent_os_427.md` | the 427 Agent OS skills | 427 |
  | `tools_models.md` | tools (36 + 51 rows), models and providers (47 rows), the preview-boundary analysis | 134 rows |
  | `build_chain.md` | the 29-step chain on three routes, nine numbered mechanisms (ten entries, since mechanism 3 is split into 3a and 3b), repair root cause of `bld_590d9bc2` | 29 + 10 entries |
  | `flags.md` | every `OMNI_*` name | 297 |

- **Method of the audit:** read-only. Inventory agents wrote one row per component, then separate verifier agents tried to refute sampled rows and marked them `[verified]` or `[corrected]`. A row without a mark is the inventory author's claim. The coverage of verification is in section 8.
- **Level scale:** directive section 17: 0 defined only, 1 code exists, 2 connected to the execution engine, 3 passes unit and integration tests, 4 deployed to the target environment, 5 enabled and available, 6 verified in a real build, 7 reliable across several scenarios, 8 measured against a professional benchmark, 9 optimised, 10 consistently world-class. A level is the highest rung with evidence for it and for every rung below it.
- **What this synthesis added to the audit files:** nothing was re-audited. It (a) re-checked three facts on current main `f6aa9cff`: the missing `logging` import in `omni_prod/routed_gateway.py` (AST check on `f6aa9cff`: no module-level import; `_credit_alert`, lines 361-371, has no local import; **fixed afterwards on main by #759, `eea95fb4`: `git show origin/main:omni_prod/routed_gateway.py | grep -n '^import logging'` prints `3:import logging`**), the list of commits on main since the audit, and the list of open pull requests; (b) folded in the independent review of the preview boundary (finding F1 to F6, section 6, BP9); (c) mapped the 115 agent and role rows onto the nine departments of directive section 4 with a script that copies each row's level, code entry and reason from the audit file (nothing typed by hand in those tables).
- **Merged since the audited SHA (main is now `f6aa9cff`):** #752 game design crew, #751 Google transparent game art, #757 acceptance client refuses a redirect that leaves the product's origin, #755 build rescue (images reach the page, repair loop changes target; behind `OMNI_BUILD_RESCUE=off|owner`, default off, written as `owner` by `infra/worker-host/write-env.sh:174`), #756 V2 WIP-0 intake meter (flag `OMNI_INTAKE_LEAD`, default `0`). The rows these change were **not re-audited**. Whether main after `e1808a09` has been deployed to the worker was **not verified here**.
- **Line drift:** `worker_tasks.py` line numbers in this document and in the raw files are at the audited `618c0b8c`; #755 moved them. Checked on main `c71cd06b`: `OMNI_PLAN_DRIVEN` `2190` -> `2219`, `install_skill_gate(engine, 'G6')` `1680` -> `1703`. Other `worker_tasks.py` cites were not re-checked.
- **Still open (drafts, not on main):** #749 blind design test, #750 the website crew's reviewer on the code builder, and others that this document does not depend on.

---
## 3. Capability map (directive section 4, plus the classes of section 2)

How to read it. Every level is the audit's, with the audit's evidence; where this document adds a remark it says so. **No component is at level 7 or above, anywhere** (A1, A2, A3). Every level 6 rests on one failed production build (`bld_590d9bc2`, 2026-12-14, owner account, legacy code builder, ended `verification_failed`) or on `STATUS.md` lines; the three owner builds of 12-13/12-14 all failed (A1, A3). The per-build records that would settle level 6 for skills, tools and agents (`skill_execution`, `skills_effect`, `agent_tasks`, `agent_runs`) were not read, because no production query was allowed (A2, A3).

### 3.1 Totals by component class (all numbers from the audit files)

| class | rows | L0 | L1 | L2 | L3 | L4 | L5 | L6 | L7+ | source |
|---|---|---|---|---|---|---|---|---|---|---|
| Agents (Agent OS) | 54 | 2 | 7 | 1 | 0 | 1 | 24 | 19 | 0 | `agents.md`, "Counts by level" |
| Professional roles | 61 | 15 | 5 | 0 | 1 | 3 | 20 | 17 | 0 | `roles.md`, "Counts by level" |
| Skills: section-9 (137) + runtime (21) + `skills_registry` (104) | 262 | 114 | 14 | 51 | 1 | 6 | 76 | 0 | 0 | `skills_section9_and_runtime.md` |
| Agent OS skills | 427 | 140 | 40 | 67 | 0 | 48 | 131 | 1 | 0 | `skills_agent_os_427.md` |
| Tools and models | 134 | 8 | 23 | 0 | 12 | 10 | 50 | 26 | 0 | `tools_models.md`, closing summary (5 more rows are "not levelled") |
| of which tools A (36), tools B (51), models and providers (47) | 87 + 47 | | | | | | | | | `tools_models.md` (87 is computed here as 36 + 51) |
| `OMNI_*` flags | 297 | 1 | 21 | 44 | 38 | 47 | 79 | 20 | 0 | `flags.md`, closing summary (47 more names have no level: markers, prefixes, tooling) |
| Build chain steps (best route) | 29 | 0 | 0 | 0 | 0 | 1 | 15 | 13 | 0 | `build_chain.md` (step 28, publishing, is the only L4) |
| Mechanisms | 10 | 0 | 3 | 2 | 0 | 0 | 3 | 2 | 0 | `build_chain.md`, "Level summary" (computed here from the ten entries) |

Mechanisms, with the audit's level: gate chain 6, evidence record 6; repair engine 5, checkpoint and resume 5, delivery engine 5 (publishing 4, source view 0); team selection 2 (static trio 6, owner-only crew 6, dynamic selection 1), owner control center 2; independent product verifier 1, benchmark and score engine 1 (the per-build quality score itself is 6), learning engine 1.

**Where the level-0 mass is.** Of the 262 skills, 114 are at level 0. From the audit table, computed here: they are mostly entries of the generated `skills_registry` scaffold (for example `skill.media` 31, `skill.target` 12, `skill.integration` 11, `skill.ecosystem` 8, `skill.internal` 8, `skill.ai` 6, `skill.publish` 4) plus the missing media, game, automation and integration skills. A2 notes that about 80 grouped level-0 rows were not read file by file and 16 grouped `skills_registry` rows were not confirmed.

### 3.2 By department (directive section 4)

The nine departments, each with the registry rows of this audit that cover its responsibility. The tables are generated: each row's level, code entry and reason are copied from `agents.md` or `roles.md`. A row appears once (every one of the 54 agents and 61 roles is placed in exactly one department; where the same key exists as an agent and a role, as `repair_agent` and `release_agent`, both are shown). "owner-only" means the code runs for the owner's account only (A1).

#### 1. Executive and product management

| row | registry | level | code entry (file:line, from the audit) | why this level (audit) |
|---|---|---|---|---|
| `executive_orchestrator` | agent | 6 | omni_prod/autonomous_core.py:160 (AutonomousProductEngine; _build :442); omni_prod/worker_tasks.py:1407 (_run_live_build_job); om… | Ran end to end in owner build bld_590d9bc2 (2026-12-14) and stopped with a named reason. Not 7: the three owner builds of 12-13/12-14 all failed; no set of scenarios wit… |
| `discovery_agent` | agent | 5 | omni_prod/discovery.py:564 (start), :859 (answer), :977 (next_group) | Connected, tested, deployed on Vercel bd0b12bc, no flag. Real-build evidence is indirect only -> not 6. |
| `requirements_agent` | agent | 6 | omni_prod/discovery.py:1461 (requirements_text), :1622 (build_prompt); omni_prod/product_architect.py:360/383 (ProductArchitect.c… | Requirements reached and bound a real build (bld_590d9bc2). The same build shows the weakness: one criterion's test could not be satisfied. |
| `intake_agent` | agent | 6 | omni_prod/conversation/supervisor.py:688 (ConversationSupervisor); omni_prod/intake/agent.py (apply, :297); omni_prod/intake/inte… | Real owner conversations produced approved briefs that were built (bld_85c75f5d, bld_590d9bc2). No measured reliability across scenarios. |
| `product_planner` | agent | 6 | omni_prod/creator_plan.py:50 (build_plan_preview); omni_prod/build_cost_plan.py:134 (build_economics_quote) | Every admitted build passes this code; one admitted owner build is evidenced. Quote vs actual (0.30+0.16 USD crew metered) not compared. |
| `request_interpreter` | role | 6 | omni_prod/conversation/supervisor.py:688 (ConversationSupervisor); omni_prod/intake/agent.py (d.answer at :297); omni_prod/produc… | code (autonomous_agents.py:158), call sites above, tests green in run 49304169827, worker deploy 49337679256, no flag on the contract/architect path, architect ran in bl… |
| `product_analyst` | role | 6 | omni_prod/autonomous_agents.py:158 (ArchitectAgent, shared); omni_prod/planning/architect.py (ChiefArchitect) | autonomous_agents.py:158; investor_app.py:986; CI run 49304169827; deploy run 49337679256; ran in bld_590d9bc2 (round 0 failed A26). Not 7: all recent owner builds faile… |
| `capability_resolver` | role | 6 | omni_prod/capability_planner.py (CapabilityPlanner); omni_prod/universal_brain.py:49,77; omni_prod/build_contract.py (BuildContra… | capability_planner.py; call sites above; tests in green run 49304169827; deploy 49337679256; evidence keys asset_capabilities/asset_plan in bld_590d9bc2. Not 7: one scen… |
| `project_orchestrator` | role | 6 | omni_prod/worker_tasks.py:1407 (_run_live_build_job); omni_prod/autonomous_core.py:160,410 (AutonomousProductEngine.build); omni_… | worker_tasks.py:1407; run 49304169827; deploy 49337679256; bld_590d9bc2 (round_snapshots, repair_trace, kept_round present). Not 7: recent real builds end in failure; ca… |
| `discovery_lead` | role | 5 | omni_prod/discovery.py:564 (start), :859 (answer), :967 (panel_group), :977 (next_group); omni_prod/brief_repository.py | discovery.py:859; call sites investor_app.py:2336, supervisor.py:158; tests green in run 49304169827; Vercel bd0b12bc carries discovery.py; no flag. No committed evidenc… |

Levels in this department (rows above): L5 x2, L6 x8 (10 rows).

#### 2. Architecture

| row | registry | level | code entry (file:line, from the audit) | why this level (audit) |
|---|---|---|---|---|
| `chief_architect` | agent | 5 | omni_prod/planning/architect.py (ChiefArchitect.plan); omni_prod/planning/graph.py (ExecutionGraph); omni_prod/planning/feasibili… | Plan is made in the conversation (supervisor.py:1057, :1384) and, when none is saved, at admission (investor_app.py:3312); a build of a project with no current brief row… |
| `architecture_agent` | agent | 6 | omni_prod/autonomous_agents.py:158-189 (ArchitectAgent.create_spec; system prompt :29-60) | Ran in a real owner build; spec accepted by the validator. Quality of the spec is the open problem (A26). |
| `solution_architect` | role | 6 | omni_prod/autonomous_agents.py:158; omni_prod/dependency_policy.py (GENERATION_CONSTRAINTS); omni_prod/planning/architect.py | same call as request_interpreter: autonomous_agents.py:158, investor_app.py:986, run 49304169827, deploy 49337679256, bld_590d9bc2. Not 7. |

Levels in this department (rows above): L5 x1, L6 x2 (3 rows).

#### 3. Development

| row | registry | level | code entry (file:line, from the audit) | why this level (audit) |
|---|---|---|---|---|
| `frontend_agent` | agent | 6 | omni_prod/autonomous_agents.py:217-229 (GeneratorAgent.generate, shared with backend_agent, database_agent, coding_agent). Unname… | Ran in a real owner build; the result failed front-end gates. Two earlier owner builds failed too (max_tokens; missing h1). |
| `backend_agent` | agent | 5 | omni_prod/autonomous_agents.py:217-229 (GeneratorAgent.generate, shared); checks in omni_prod/behavior_acceptance.py (BehaviorAcc… | Shared generator call and BehaviorAcceptanceExecutor are connected (autonomous_core.py:465; investor_app.py:911), tested (LocalSandbox double), deployed (run 49337679256… |
| `database_agent` | agent | 5 | omni_prod/autonomous_agents.py:217 (GeneratorAgent, shared); omni_prod/dependency_policy.py:66-68 (DATA_DIR rule); omni_prod/prev… | Connected, tested, deployed, no flag. No real-build evidence of product data persisting; registry evidence (run 38083312245, 2026-10-10) is a stale claim. |
| `identity_auth_agent` | agent | 4 | omni_prod/feature_flags.py:17 (SITE_AUTH_V2); omni_prod/skills_runtime.py:1066-1067 (guidance); omni_prod/behavior_acceptance.py:… | Code, call site, tests and deployment exist; the flag is off by default, so not enabled. |
| `integration_agent` | agent | 1 | none for connector generation. Nearby: omni_prod/integrations.py:11 (REGISTRY of secret names), omni_prod/integration_center.py,… | Code exists for secret-reference bindings and a catalogue; nothing generates or verifies an integration in a customer's product. |
| `coding_agent` | agent | 6 | omni_prod/autonomous_agents.py:217-229 (GeneratorAgent), :248-279 (RepairAgent); patch parsing omni_prod/repository_patch.py (par… | Ran in real owner builds; did not deliver a passing product in any of the three builds of 12-13/12-14. |
| `product_evolution_agent` | agent | 5 | omni_prod/modification_engine.py:89 (CandidateModificationEngine); omni_prod/autonomous_agents.py:281 (ChangeClassifierAgent); NO… | Connected, tested, deployed, no flag. The only real-run evidence is from 2026-10-08 on older code. |
| `frontend_developer` | role | 6 | omni_prod/autonomous_agents.py:217 (GeneratorAgent, shared); omni_prod/site_content/page_developer.py and render.py (library rout… | autonomous_agents.py:217; investor_app.py:986; run 49304169827; deploy 49337679256; bld_590d9bc2 (ran, output rejected). Not 7: 0 of 3 recent owner builds passed. |
| `backend_developer` | role | 5 | omni_prod/autonomous_agents.py:217 (shared GeneratorAgent); check: omni_prod/behavior_acceptance.py:35,74 | autonomous_agents.py:217; investor_app.py:986; run 49304169827; deploy 49337679256; no flag. Backend behaviour in a recent real build not evidenced -> not 6. |
| `data_engineer` | role | 4 | omni_prod/preview_runtime.py:401 (project_data_dir); omni_prod/infrastructure_provisioner.py; omni_prod/providers/managed_web_saa… | preview_runtime.py:401; worker_tasks.py:2163; run 49304169827; deploy 49337679256. Enablement of the managed data binding not evidenced -> not 5. |
| `identity_access_engineer` | role | 5 | omni_prod/autonomous_agents.py:89 (auth/role kinds in the generator prompt); omni_prod/web_saas_acceptance.py; omni_prod/web_saas… | autonomous_agents.py:89; investor_app.py:911; run 49304169827; deploy 49337679256; baseline has no flag. No real-build evidence -> not 6. |
| `integration_engineer` | role | 1 | omni_prod/product_architect.py:764; omni_prod/integrations.py; omni_prod/integration_center.py; omni_prod/channels.py; omni_prod/… | product_architect.py:764 and integrations.py exist; no call site that performs 'a real authorized call to the provider'. |
| `repository_maintainer` | role | 5 | omni_prod/workspace.py:139 (PostgresProjectWorkspace); omni_prod/storage.py:17 (S3ArtifactStore); omni_prod/spec_repository.py:65 | workspace.py:139; worker_tasks.py:1867; run 49304169827; deploy 49337679256; no flag. Real-build commit not evidenced for today's code -> not 6. |

Levels in this department (rows above): L1 x2, L4 x2, L5 x6, L6 x3 (13 rows).

#### 4. Design

| row | registry | level | code entry (file:line, from the audit) | why this level (audit) |
|---|---|---|---|---|
| `ux_ui_design_agent` | agent | 6 | Named: omni_prod/skills_runtime.py:650 (VISUAL_DESIGN), :573 (UI_STATES), injected by guidance_for (autonomous_agents.py:59, :107… | The art director ran and its brief was applied in one real owner build. Owner-only; no evidence that the page looked better, and the build failed on other gates. |
| `ux_designer` | role | 5 | omni_prod/skills_runtime.py (UI_STATES, VISUAL_DESIGN - prompt only); omni_prod/app_states.py:845; omni_prod/click_flow.py:1125;… | app_states.py:845, click_flow.py:1125; worker_tasks.py:1704-1722; CI click-flow green; deploy 49337679256; always installed. No real-build evidence -> not 6. |
| `brand_design_director` | role | 6 | omni_prod/site_content/art_director.py; omni_prod/site_content/crew_stage.py:108,211; omni_prod/site_content/design_brief.py; omn… | crew_stage.py:211; site_content/__init__.py:444; run 49304169827; deploy 49337679256; flag owner; crew ran in bld_590d9bc2. Not 7: one real build, owner only, no passing… |
| `consistency_director` | role | 1 | none of its own; adjacent omni_prod/image_prompt.py:41, omni_prod/site_content/crew_stage.py, omni_prod/g_apple.py | 1 only: adjacent style-line code image_prompt.py:41-49; no call site for a consistency check, so rung 2 is not reached |

Levels in this department (rows above): L1 x1, L5 x1, L6 x2 (4 rows).

#### 5. Graphics and media

| row | registry | level | code entry (file:line, from the audit) | why this level (audit) |
|---|---|---|---|---|
| `media_orchestrator` | agent | 6 | omni_prod/media_pipeline.py:66 (CreativeDirector.plan); unnamed: omni_prod/capability_planner.py:20-31, omni_prod/a4/__init__.py:… | media_pipeline.py:66; universal_brain.py:59 from worker_tasks.py:1499; tests green; deployed 49337679256; always on; asset_plan present and passing in bld_590d9bc2. One… |
| `image_agent` | agent | 6 | omni_prod/providers/google_image.py:67 (GoogleImageProvider), :52 readiness; omni_prod/providers/image_provider.py:638 build_imag… | google_image.py:67; worker_tasks.py:2295; tests green (fake urlopen); deployed 49337679256; enabled by write-env.sh:131; 17 images in bld_590d9bc2. One real build; place… |
| `video_agent` | agent | 1 | omni_prod/intelligence/media_providers.py:49 (resolve; PRODUCTION_PROVIDERS empty :28); omni_prod/providers/http_media_provider.p… | Code exists (intelligence/media_providers.py, providers/http_media_provider.py) but no production importer and no provider: rung 2 not reached. agents.py:155 implementat… |
| `voice_speech_agent` | agent | 1 | omni_prod/media_pipeline.py:111-112 (request planning), omni_prod/capability_planner.py:24; omni_prod/providers/http_media_provid… | Code exists (media_pipeline.py:111, http_media_provider.py:29); no provider, no production importer of the adapter: rung 2 not reached. agents.py:157 implementation tupl… |
| `audio_music_agent` | agent | 1 | omni_prod/intelligence/media_providers.py:49 (resolve; PRODUCTION_PROVIDERS empty :28); omni_prod/media_pipeline.py:107-108; omni… | Code exists (intelligence/media_providers.py, media_pipeline.py:107) but no provider and no production importer: rung 2 not reached. agents.py:159 implementation tuple i… |
| `asset_planner` | role | 6 | omni_prod/media_pipeline.py:66 (CreativeDirector); omni_prod/capability_planner.py:952 (_image_requirements); omni_prod/a4/__init… | 1 code a4/__init__.py:107; 2 worker_tasks.py:1708; 3 tests/test_a4_asset_plan.py green in CI on 618c0b8c; 4 deploy run 49337679256; 5 always on; 6 one real build (bld_59… |
| `visual_creator` | role | 6 | omni_prod/providers/google_image.py:67 (GoogleImageProvider); omni_prod/providers/image_provider.py:638,683; omni_prod/image_prom… | 1 google_image.py:67; 2 worker_tasks.py:2295; 3 test_google_image_direct.py green on 618c0b8c; 4 deploy run 49337679256; 5 flag set; 6 one real build with 17 images; not… |
| `asset_qa` | role | 6 | omni_prod/capability_verification.py:71,118; omni_prod/image_match.py:176 (verify); omni_prod/asset_markers.py:282 (AssetMarkerEx… | 1 image_match.py:176; 2 worker_tasks.py:1625,1714; 3 tests green on 618c0b8c; 4 deploy run 49337679256; 5 on by default; 6 one real build; not 7 |
| `asset_librarian` | role | 6 | omni_prod/capability_repository.py (PostgresCapabilityRepository); omni_prod/capability_executor.py:88; omni_prod/generated_image… | storage/retrieval only: 1 capability_repository.py; 2 worker_tasks.py:2296; 3 test_generated_images_in_page.py; 4 run 49337679256; 5 always on; 6 one real build. The lib… |
| `media_producer` | role | 0 | none | no code; output_profile/__init__.py:114 states the refusal |
| `scriptwriter` | role | 0 | none | no code found |
| `storyboard_director` | role | 0 | none | no code found |
| `video_creator` | role | 1 | omni_prod/intelligence/media_providers.py:27 (PRODUCTION_PROVIDERS = ()); omni_prod/media_queue.py; omni_prod/section_library/her… | 1 code exists and is tested (site-video job green on 618c0b8c) but has no call site on a build route, so rung 2 is not reached |
| `voice_audio_producer` | role | 1 | omni_prod/game_kit/layers/20-sound.js:12; omni_prod/intake/media_reading.py (voice_recording purpose) | 1 only for the role: 20-sound.js is a fixed effect layer, not audio production; no provider path exists |
| `timeline_editor` | role | 0 | none | no code found |
| `media_qa` | role | 0 | none for the role; adjacent omni_prod/section_library/hero_video.py (check) | no code for the stated responsibility |

Levels in this department (rows above): L0 x5, L1 x5, L6 x6 (16 rows).

#### 6. Games

| row | registry | level | code entry (file:line, from the audit) | why this level (audit) |
|---|---|---|---|---|
| `game_designer_2d_agent` | agent | 5 | omni_prod/game_kit/builder.py:36-51 (_SYSTEM prompt), GameArchitect/GameGenerator classes (builder.py ~:196-228); omni_prod/game_… | builder.py:36-51; worker_tasks.py:2180; tests + game-build job green; deployed 49337679256; enabled for the owner. Real-build evidence is for older code and a build that… |
| `level_designer_2d_agent` | agent | 5 | omni_prod/game_kit/builder.py:44-49 (levels part of _SYSTEM); omni_prod/game_kit/schema.py:25-26 (tiles, level rules); omni_prod/… | schema.py:25; worker_tasks.py:2180; tests green (game-kit, game-rider jobs); deployed 49337679256; owner-enabled. No real build for today's code. |
| `game_engineering_2d_agent` | agent | 5 | omni_prod/game_kit/assemble.py (build_html), omni_prod/game_kit/runtime.js, rider.js, layers/10-effects.js, 20-sound.js; omni_pro… | assemble.py, runtime.js; worker_tasks.py:2180; tests green; deployed 49337679256; owner-enabled. The one cited production build predates today's code and was not ready,… |
| `game_qa_2d_agent` | agent | 5 | omni_prod/game_kit/probe.py:1-22 (checks), omni_prod/game_kit/builder.py:311 (GameProbeExecutor, approx; execute ~:359) | probe.py; worker_tasks.py:2149; tests + game-build job green on 618c0b8c; deployed 49337679256; owner-enabled. Real-build evidence shows the older probe failing at its j… |
| `game_designer` | role | 5 | omni_prod/game_kit/builder.py:220 (GameGenerator), :171 (_definition_from_model); omni_prod/game_kit/schema.py:136 | 1 builder.py:220; 2 worker_tasks.py:2180; 3 game-kit/game-build CI jobs green on 618c0b8c; 4 run 49337679256; 5 on for the owner. 6 not reached: no real game build on to… |
| `game_architect` | role | 5 | omni_prod/game_kit/builder.py:196 (GameArchitect); omni_prod/output_profile/__init__.py:28 (BUILDER_CANVAS_GAME_V1) | 1 builder.py:196; 2 worker_tasks.py:2180; 3 CI game-build green; 4 run 49337679256; 5 owner flag; no real build on today's code |
| `gameplay_developer` | role | 5 | omni_prod/game_kit/runtime.js; omni_prod/game_kit/rider.js; omni_prod/game_kit/assemble.py:85 (build_html) | 1 runtime.js; 2 assemble.py:85 via builder; 3 game-kit and game-rider jobs green on 618c0b8c; 4 run 49337679256; 5 owner flag |
| `level_designer` | role | 5 | omni_prod/game_kit/builder.py:171; omni_prod/game_kit/schema.py:57-120 (level validators); omni_prod/game_kit/probe.py:190 (_solv… | 1 schema.py:57; 2 builder.py:446; 3 CI game-kit green; 4 run 49337679256; 5 owner flag |
| `game_asset_coordinator` | role | 5 | omni_prod/game_kit/art.py:266 (attach), :162 (procedural), :175 (check_image), :225 (ProviderImageSource) | 1 art.py:266; 2 builder.py:190; 3 tests/test_game_art.py green in CI; 4 run 49337679256; 5 owner flag, procedural mode |
| `save_progression_engineer` | role | 0 | none (omni_prod/game_kit/runtime.js:685-691 is the probe's state copy; rider.js:122-123 in-run checkpoint) | no persistence code in game_kit |
| `playtest_agent` | role | 5 | omni_prod/game_kit/probe.py:334 (_run), :190 (_solve); omni_prod/game_kit/builder.py:311 (GameProbeExecutor) | 1 probe.py:334; 2 builder.py:457; 3 game-build job green on 618c0b8c; 4 run 49337679256; 5 owner flag |
| `multiplayer_engineer` | role | 0 | none | no code found |

Levels in this department (rows above): L0 x2, L5 x10 (12 rows).

#### 7. Quality and testing

| row | registry | level | code entry (file:line, from the audit) | why this level (audit) |
|---|---|---|---|---|
| `code_review_agent` | agent | 6 | omni_prod/product_review.py:75 (ProductReviewExecutor); request installed by product_review.py:44 install_review_request | Code product_review.py:75; call site investor_app.py:938; tests in required CI (run 49304169827); deployed run 49337679256; always on; ran in bld_590d9bc2 and found a de… |
| `qa_agent` | agent | 6 | omni_prod/remote_sandbox.py:46 (RemoteSandboxRepositoryExecutor); omni_prod/quality_gate.py:158 (QualityAwareExecutor), :39 asses… | remote_sandbox.py:46; investor_app.py:885; real-boundary test tests/test_sandbox_callers_real_policy.py green in run 49304169827; deployed 49337679256; ran in bld_590d9b… |
| `browser_rehearsal_agent` | agent | 5 | omni_prod/browser_probe.py:252 (BrowserFlowExecutor); unnamed by the registry: omni_prod/click_flow (install at worker_tasks.py:1… | browser_probe.py:252; investor_app.py:916; tests green in required CI; deployed; default on. No direct real-build row seen for today's code (old evidence deploy-worker 3… |
| `behavioral_acceptance_agent` | agent | 5 | omni_prod/behavior_acceptance.py:185 (BehaviorAcceptanceExecutor) | behavior_acceptance.py:185; investor_app.py:911; tests green in required CI; deployed; default on. 2026-10 rehearsal evidence (run 37961193099) is a stale claim. |
| `repair_agent` | agent | 6 | omni_prod/autonomous_agents.py:248 (RepairAgent); omni_prod/worker_tasks.py:757 (_install_agentic_repair); game: omni_prod/game_k… | autonomous_agents.py:248; investor_app.py:988; tests green; deployed 49337679256; ran in bld_590d9bc2 (failed to converge). Not 7: the three latest owner builds all fail… |
| `security_agent` | agent | 5 | omni_prod/security_testing.py:23 (hostile_repository_scan); omni_prod/preview_access.py (PreviewAccess); unnamed by the registry:… | security_testing.py:23; worker_tasks.py:1766; tests green in required CI; deployed; always on. Real-build row not seen directly; FREE/PAID 2026-10 runs are stale claims. |
| `performance_agent` | agent | 5 | omni_prod/skill_units/perf_* (6 units, gate G4); omni_prod/runtime_load.py:197 install; omni_prod/web_rendition (report, worker_t… | skill_units/perf_*; worker_tasks.py:1679/:1696; tests green in CI; deployed 49337679256; enabled in warn. No real-build row seen. |
| `accessibility_agent` | agent | 6 | omni_prod/skill_units/a11y_alt_text, a11y_contrast, a11y_focus, a11y_heading_order, a11y_labels (gate G3); omni_prod/visual_qa.py… | skill_units/a11y_*; worker_tasks.py:1678; tests green; deployed 49337679256; G3 block; fired in bld_590d9bc2 and a 2026-12-13 build. Two builds, one rule: not 7. |
| `localization_rtl_agent` | agent | 5 | omni_prod/page_locale.py:65 install; omni_prod/rtl_verify.py:628 install; omni_prod/skill_units/he_gender, he_grammar, he_transla… | rtl_verify.py:628, page_locale.py:65; worker_tasks.py:1524/:1700; tests + rtl-verify job green; deployed 49337679256; enabled (warn). No real-build rtl_verify row seen;… |
| `regression_guardian` | agent | 6 | omni_prod/agent_os/meta.py:67 (regression_guardian), :239 (main 'regression') | invoked by required CI, unit-tested, on main, always on, and exit 0 inside green run 49304169827. Rung 6 here means a real CI run, not a customer build |
| `golden_path_verifier` | agent | 5 | omni_prod/postdeploy_checks.py (main; agent-graph check :307-312; resume_verdict); unnamed: omni_prod/nightly_selftest.py | invoked by cron, tested, on main, scheduled. The latest known result is red or unidentified, so rung 6 is not claimed |
| `diagnostic_agent` | agent | 2 | .github/workflows/worker-diagnostics.yml, .github/workflows/build-evidence.yml (named); unnamed: omni_prod/build_incidents.py:322… | The named implementation (two workflows) exists and is dispatchable, but has no test: stops at rung 2. The unnamed build_incidents path would be level 5 (connected, test… |
| `system_test_orchestrator` | agent | 1 | omni_prod/agent_os/meta.py:108-132 (LAYER_RULES, required_layers); CLI 'layers' at meta.py:251 | code exists and has a unit test, but nothing invokes it: stops at rung 1 |
| `failure_injection_agent` | agent | 1 | omni_prod/agent_os/meta.py:135-167 (_INJECTIONS, failure_injection); the real injections: tests/test_failure_injection.py, tests/… | code and a hand-typed table exist with unit tests (fake providers, MagicMock); nothing on main invokes the function, so it stops at rung 1. Real host injections live in… |
| `quality_gate_agent` | agent | 1 | omni_prod/agent_os/meta.py:212-229 (quality_gate); CLI 'gate' at meta.py:254-260 prints a notice and returns 0 always | code exists with a unit test; no invocation anywhere: stops at rung 1 |
| `platform_capability_auditor` | agent | 5 | omni_prod/agent_os/audit.py:46 (status_of), audit(), inflation_findings; second auditor omni_prod/registry_audit.py | invoked by required CI, unit-tested, on main, always runs. Rung 6 withheld: its real-run output is contradicted by the code |
| `qa_verifier` | role | 6 | omni_prod/investor_app.py:879-940 (_verification_executor); omni_prod/remote_sandbox.py; omni_prod/preview_smoke.py; omni_prod/be… | investor_app.py:879-940; run 49304169827 plus browser-python 1-4 green; deploy 49337679256; defaults on; findings in bld_590d9bc2. Not 7: the same build spent 6 rounds o… |
| `security_reviewer` | role | 5 | omni_prod/security_testing.py:22 (hostile_repository_scan); omni_prod/skill_units/secrets_* via omni_prod/skill_units/gate.py; om… | security_testing.py:22; worker_tasks.py:1766; run 49304169827; deploy 49337679256; no flag. Security verdict of a real build not evidenced -> not 6. |
| `repair_agent` | role | 6 | omni_prod/autonomous_agents.py:248 (RepairAgent); omni_prod/autonomous_core.py:410 (round loop); omni_prod/agentic_repair.py; omn… | autonomous_agents.py:248; investor_app.py:986; run 49304169827; deploy 49337679256; repair_trace of bld_590d9bc2. Not 7: it failed to converge in the latest real build. |
| `requirements_traceability_auditor` | role | 5 | omni_prod/project_manifest.py:86; omni_prod/autonomous_core.py:273; omni_prod/intake/plan_verifier.py; omni_prod/intake/approval_… | project_manifest.py:86; remote_sandbox.py:115; run 49304169827; deploy 49337679256; no flag. Verdict in a real build not evidenced -> not 6. |
| `accessibility_localization_reviewer` | role | 6 | omni_prod/skill_units/a11y_alt_text, a11y_contrast, a11y_focus, a11y_heading_order, a11y_labels, he_gender, he_grammar, he_transl… | skill_units/gate.py:84,225; worker_tasks.py:1678; run 49304169827 and rtl-verify green; deploy 49337679256; G3 failures in bld_590d9bc2 and a 2026-12-13 build. Not 7: no… |
| `skill_evaluator` | role | 3 | tests/test_skill_units_a11y.py:33,39,47; omni_prod/skill_units/__init__.py; omni_prod/skill_units/gate.py:64-85; scripts/skills_r… | ops rung 2 = invoked by the CI workflow it is meant to run in (v24-ci tests-shard); 3 green on 618c0b8c. No report artefact, so no higher claim |
| `registry_auditor` | role | 5 | omni_prod/registry_audit.py:275 (audit), :201 (audit_role), :361 (main); omni_prod/agent_os/audit.py | ops: 2 invoked by v24-ci.yml:192; 3 tests green; 4 on main; 5 runs every CI. 6 not reached: the file it produces is untruthful for running code |

Levels in this department (rows above): L1 x3, L2 x1, L3 x1, L5 x10, L6 x8 (23 rows).

#### 8. Infrastructure and security

| row | registry | level | code entry (file:line, from the audit) | why this level (audit) |
|---|---|---|---|---|
| `infrastructure_agent` | agent | 5 | omni_prod/maintenance.py:299 (run_once), :218 (recover_lost_running), :137 (redispatch_lost), :372 (main) | invoked by compose, tested on real PostgreSQL, deployed and started in run 49337679256. No evidence of a real recovery on today's code |
| `deployment_agent` | agent | 5 | omni_prod/preview_runtime.py:410 (DockerPreviewProvider); omni_prod/preview_router.py make_handler | connected (worker_tasks.py:2992), tests green, deployed with host probes in run 49337679256, no flag. No recent real preview cited |
| `release_agent` | agent | 6 | omni_prod/worker_tasks.py:1302 (evaluate_release_gates); omni_prod/release_policy.py:321 (enforcement_mode), build_report, persis… | connected, tested, deployed (49337679256), enforced, and it refused bld_590d9bc2. Not 7: no recent READY build cited |
| `observability_agent` | agent | 5 | omni_prod/build_control.py (BuildControl); omni_prod/attempt_ledger.py:292 (persist_attempts), RecordingExecutor, TaskTaggedGatew… | connected (worker_tasks.py:894, :2185-2190, :2247-2255; investor_app.py:984-988), tested, deployed (49337679256), on by default. No output of the journal, the ledger or… |
| `sre_reliability_agent` | agent | 5 | .github/workflows/deploy-worker.yml:207-216 (refuse/drain, infra/worker-host/drain.sh), :281 (recover previous workers); omni_pro… | invoked by the deploy workflow and the janitor, tested on real PostgreSQL, deployed, always on. No real-server proof of 'no work lost' |
| `backup_recovery_agent` | agent | 5 | omni_prod/backup.py (snapshot/upload/fetch/verify/prune CLI) | invoked by cron, tested, on main, scheduled. A recent green run was not available to this audit, so rung 6 is not claimed |
| `migration_agent` | agent | 6 | omni_prod/migrate.py (main); omni_prod/migrations.py (Migration, verify_applied) | invoked by the deploy workflow, tested on real PostgreSQL in CI, and executed in the successful deploy run 49337679256. Rung 6 here means a real deploy run, not a custom… |
| `compliance_ip_agent` | agent | 6 | omni_prod/rights_ip.py:226 (RightsEngine.assess); omni_prod/agent_os/providers.py:29 (commercial_status), :40 filter; unnamed: om… | rights_ip.py:226; worker_tasks.py:1503/:1686; tests green; deployed 49337679256; G5 fired in bld_590d9bc2. Agent OS's own REAL_SERVER_VERIFIED evidence does not assert r… |
| `cost_economics_agent` | agent | 5 | omni_prod/worker_tasks.py:1056 (metered_llm_cost), :1111 (resolve_m5_billing); quote: omni_prod/build_cost_plan.py build_economic… | connected at worker_tasks.py:1954-2071, tests green in CI, deployed (49337679256), no flag. Settlement of a real recent build not evidenced |
| `provider_router_agent` | agent | 6 | omni_prod/routed_gateway.py:154 (RoutedModelGateway; ranked_routes :716, _route :910); omni_prod/stage_routing.py:113; omni_prod/… | code + call site + tests green in CI (test run 49304169827) + deployed (49337679256) + always on + ran in bld_590d9bc2. Not 7: one build seen, and one of three recent ow… |
| `cost_controller` | role | 6 | omni_prod/routed_gateway.py (RoutedModelGateway); omni_prod/model_policy.py:57; omni_prod/subscription_store.py; omni_prod/worker… | worker_tasks.py:1111; run 49304169827 and pg run 49304169847; deploy 49337679256; metered cost in bld_590d9bc2. Not 7. |
| `product_economics_analyst` | role | 5 | omni_prod/build_cost_plan.py (build_economics_quote); omni_prod/owner_costs.py; omni_prod/economics_report.py | build_cost_plan.py; investor_app.py:327; run 49304169827; Vercel bd0b12bc; no flag. No committed evidence of a real quote -> not 6. |
| `preview_operator` | role | 5 | omni_prod/worker_tasks.py:2723 (_run_preview_launch), :2978 (execute_preview_launch); omni_prod/preview_runtime.py (DockerPreview… | worker_tasks.py:2723; investor_app.py:4032; run 49304169827; deploy 49337679256; no flag. No recent real preview evidence -> not 6. |
| `operations_agent` | role | 5 | omni_prod/maintenance.py:299 (run_once), :218 (recover_lost_running), :372 (main); omni_prod/build_incidents.py | maintenance.py:299; docker-compose.yml:187-190 (ops rung 2 = run by its service); pg run 49304169847; deploy 49337679256; always on. No current production evidence -> no… |
| `release_agent` | role | 4 | omni_prod/worker_tasks.py:1302 (evaluate_release_gates); omni_prod/release_policy.py; omni_prod/site_publish/service.py; omni_pro… | Judged on the stated responsibility (publish to a live address): site_publish/service.py, investor_app.py:3083, pg tests green (run 49304169847), code deployed with the… |
| `privacy_ip_steward` | role | 6 | omni_prod/rights_ip.py (RightsEngine); omni_prod/skill_units/rights_font_source, rights_image_source, rights_media_source; omni_p… | rights_ip.py; worker_tasks.py:1503,1686; run 49304169827; deploy 49337679256; G5 result in bld_590d9bc2. Not 7: whether that G5 failure was a true or false positive is n… |
| `integration_secret_steward` | role | 5 | omni_prod/secret_redaction.py; omni_prod/secret_scan.py:90; omni_prod/skill_units/secrets_*/probe.py; omni_prod/secrets_manager.p… | secret-hygiene part: 1 secret_scan.py:90; 2 worker_tasks.py:1680; 3 tests green; 4 run 49337679256; 5 default block. Connection stewardship part is level 0-1 |
| `reliability_recovery_engineer` | role | 5 | omni_prod/build_checkpoint.py (CheckpointWriter, read_claim, FencedBilling, load); omni_prod/maintenance.py (recover_lost_running… | 1 build_checkpoint.py; 2 worker_tasks.py:1739; 3 pg jobs green on 618c0b8c (run 49304169847); 4 run 49337679256; 5 always on. 6 not reached: acceptance 'crash recovery i… |
| `performance_resource_engineer` | role | 5 | omni_prod/skill_units/perf_*/probe.py; omni_prod/runtime_load.py (RuntimeLoadExecutor); omni_prod/a4/__init__.py:257 (_fit_page) | 1 runtime_load.py; 2 worker_tasks.py:1697; 3 tests green (with a sandbox double); 4 run 49337679256; 5 on, warn mode |
| `release_change_coordinator` | role | 6 | .github/workflows/deploy-worker.yml:54 (release_gate.py), :122-123 (snapshot-rollback.sh), :207 (refuse to drain), :214-216 (drai… | ops: 2 invoked by deploy-worker.yml; 3 tests green on 618c0b8c; 4 on main; 5 every deploy; 6 a real deploy run (49337679256) completed with it. Not 7: one cited run, mid… |
| `provider_evaluator` | role | 4 | omni_prod/model_probe.py:25 (probe), :56 (main); omni_prod/rehearsal.py:338 (cost_projection); omni_prod/image_bakeoff.py | ops: 2 invoked by model-probe.yml:26; 3 tests green; 4 in the deployed worker image; 5 not reached: nothing runs it automatically |

Levels in this department (rows above): L4 x2, L5 x12, L6 x7 (21 rows).

#### 9. Delivery and product improvement

| row | registry | level | code entry (file:line, from the audit) | why this level (audit) |
|---|---|---|---|---|
| `support_agent` | agent | 5 | registry: none. Unnamed real code: omni_prod/build_announcement.py (announce_if_failed, FailureWitness), omni_prod/gate_words.py,… | connected at worker_tasks.py:2319, tests and negative controls in CI, deployed, no flag. No production message cited |
| `analytics_agent` | agent | 0 | none for the stated job. omni_prod/product_analytics.py (BuildMetric/ProductMetrics summary of platform builds) exists but is a d… | only the registry row; the one module with 'analytics' in its name is test-only and does another job |
| `automation_agent` | agent | 0 | none for the stated job. Nearest code: omni_prod/providers/qstash_scheduler.py (QStashClient), used only by providers/managed_web… | only registry rows; meta.py Golden 9 says NOT_RUN 'Automation agent NOT_IMPLEMENTED' |
| `seo_web_quality_agent` | agent | 5 | omni_prod/share_preview.py:106 install; omni_prod/skill_units/share_meta (gate SHARE), brand_name (BRAND); omni_prod/section_libr… | share_preview.py:106; worker_tasks.py:1527; tests green in CI; deployed 49337679256; always on. No real-build evidence for the written tags. |
| `customer_success_handover` | role | 0 | none (adjacent: omni_prod/build_announcement.py:115; omni_prod/branding.py:78,111 -> .148ai/parts.json; README.md from site_conte… | grep for handover/handoff/onboarding/usage guide/known limit in omni_prod, scripts, .github/workflows finds no executing handover code; adjacent artifacts only (parts.js… |
| `publishing_operator` | role | 0 | none for media channels; adjacent omni_prod/site_publish/service.py, config.py:98 | no code for media publishing; site_publish is a different responsibility (site release) and is off by default |
| `partner_readiness_reviewer` | role | 0 | none (adjacent: omni_prod/launch_readiness_v28.py) | No executing code found for an acceptance matrix, a cold demo or an evidence review of a customer product. |
| `automation_designer` | role | 0 | none | refusal text is the only code |
| `connector_operator` | role | 0 | none for invocation; adjacent omni_prod/integration_center.py:33 (status catalog) | no invocation code |
| `scheduler_operator` | role | 1 | omni_prod/providers/qstash_scheduler.py; omni_prod/providers/managed_web_saas.py:216, :612 | 1 code + unit tests; no proven call on a build route with deployed config, so rung 2 is not reached |
| `automation_qa` | role | 0 | none | no code found |
| `agent_app_builder` | role | 0 | none | refusal text only |
| `skill_builder` | role | 0 | none (the unit format is defined in omni_prod/skill_units/__init__.py:1-9) | no code |

Levels in this department (rows above): L0 x10, L1 x1, L5 x2 (13 rows).


**Roles named in directive section 4 that have no registry row of their own.** The audit mapped the registered rows only. For each name below, what the audit found nearby (so "no row" does not read as "nothing exists"). A name with no entry here is covered by a row above.

| directive role (department) | what exists, with level and evidence from the audit files |
|---|---|
| Project Memory Manager, Change Impact Analyst (1) | memory: `project_memory.ProjectMemory` is in-memory, demo routes, L1 (`build_chain.md` s8); `conversation.memory.snapshot` is a read-only view, L4-5. Change impact: skills `scope.diff` and `change.classify` L5 (`modification_diff` used at `modification_engine.py:216,267`) |
| Business Analyst, Semantic Intent Agent (1) | intent is `intake_agent` (L6) and the interpreter; semantic upgrade is Conversational Intelligence V2, owner approval pending (stage E) |
| Software, System, Database, API, Cloud and Security Architect (2) | no rows. `api.contract` and `data.schema` skills: L0 "no code" (`skills_section9_and_runtime.md`); the architecture call plans one fixed stack (`solution_architect` role) |
| Full Stack, Mobile, API Integration, Automation, Code Refactoring Engineer (3) | Full stack: one `GeneratorAgent` call (rows `frontend_agent`, `backend_agent`). Mobile: `skill.target.android.*` L0 (the scaffold `mobile_pipeline.py` was not read, `skills_section9_and_runtime.md`). Integration: `integration_agent` L1. Automation: `automation_agent` L0 and four roles at L0. Refactoring: none |
| Creative Director, Art Director, Brand Designer (4) | Art director: the model call of the website crew (#748) is part of `ux_ui_design_agent` L6, owner-only. `brand_design_director` L6 is listed above |
| UX Researcher, Design System Engineer, Interaction, Responsive, Typography, Accessibility Designer, Visual Critic (4) | none as rows. `design_system.py` is not connected to any live route (`agents.md`); `design.tokens` L5; `typography.select` and `palette.propose` L2; `responsive.verify` L5 (`visual_qa.py`, 390x844); `accessibility.check` L5 (gate G3); the visual critic is `design_review.py`, tool row 21, L5, owner-only and fail-open (`tools_models.md`) |
| Image Generation, Image Editing, Asset Director, Character, Illustration, Animation Specialist (5) | generation: `image_agent` L6; editing, background removal, character consistency, animation: tool rows 14a, 15a, 16, 17a at L0 (capability keys only, `capability_registry.py:37-42`) |
| Game Director, Game AI, Physics, Animation, Game UI, Game Audio, Game Performance, Mobile Game Deployment Engineer (6) | no rows. The game route (`game_kit`) is L5 owner-only; `controls.bind` / `physics.configure` L5, `game.performance` L5; sound is fixed oscillator tones (`game_kit/layers/20-sound.js`), `audio_music_agent` L1; PWA install for games is absent, tool row 24a L0 |
| Functional QA, Browser, Visual, Regression, Performance, Accessibility, Security Testing Agent, Root Cause Analysis (7) | covered by `qa_agent`, `browser_rehearsal_agent`, `code_review_agent`, `regression_guardian`, `performance_agent`, `accessibility_agent`, `security_agent`, `diagnostic_agent` above |
| QA Director, Independent Product Verifier (7) | the independent verifier is a mechanism at **L1**: the owner's plan records `independence_waived: True` (`stage_routing.py:25-27,105`) and the builder's own tests decide the verdict (`build_chain.md` s3). `quality_gate_agent`, named as verifier of coding, repair, release, cost and 9 other agents, never executes (L1) |
| DevOps, Observability, Privacy, Security Engineer (8) | `observability_agent` L5 (but `agent_os/recorder.py:7-8` claims an auditor reader that does not exist), `privacy_ip_steward` L6, `security_agent` L5 |
| Product Handover Agent, Publishing Agent, SEO, Product Optimization, Benchmark Evaluation Agent (9) | handover: `customer_success_handover` L0 and skill `handover.generate` L0. Publishing: `publishing_operator` L0; `site_publish/` exists, flag `OMNI_SITE_PUBLISH` off, no UI call (`build_chain.md` s9). SEO: `seo_web_quality_agent` L5. Optimization and benchmark evaluation: no rows; benchmark engine is L1 |

### 3.3 Skills

- **Four lists that do not agree** (section 4 of this document): `skill_catalog` (137 section-9 skills), `skills_runtime` (20 prompt skills plus `skill.site_auth`), `skills_registry` (104 entries) and Agent OS (427).
- **Only `skills_runtime.Skill` has real per-skill text** (instructions, boundaries, checklist; 7 skills carry code probes, 13 of 20 are prompt text only). No list has all eleven fields of directive section 6 with real content: `SkillContract` (427) has every heading filled from one template per category; `skills_registry` fills "Execute capability <key>" for 87 entries; negative tests, input/output contracts and required tools exist in none of them (`skills_section9_and_runtime.md`, "Skill-spec fields").
- **Skills are chosen statically.** `skills_for` filters by role only (`skills_runtime.py:1071-1072`) and the text is concatenated at import (`autonomous_agents.py:63,100,120`, `product_evolution.py:48`); the library builder, the design crew and the game builder import none of it. In Agent OS "the skill key is never used to invoke code": it is a label on `agent_tasks` rows (`recorder.py:20-27,98-100`), and 10 of 90 ids are ever written (`skills_agent_os_427.md`).
- **Effect is recorded and never read.** `skill_effect.split_applied` writes `skills_applied`, `skills_not_executed`, `skills_effect` per build (`worker_tasks.py:494-497,1930`); no registry reads them, and `registry_audit.py:314` (`vstatus or CONNECTED`) still defaults 14 of 20 runtime skills to CONNECTED with verification "none". 13 of 20 are GUIDANCE_ONLY on a real build (`skill_effect.py:36-38`).
- **Under-claims and over-claims** (A2): about 130 skills the registry calls NOT_IMPLEMENTED have real code (games 31 of 41 ids, G3/G5/G6/G8 gates, visual QA, image generation); about 40 "implemented" are ops code with no call site (both figures are estimates: the phrase is not in `skills_agent_os_427.md`, a rough recount of its NOT_IMPLEMENTED rows gave about 132, and the 40 could not be reproduced). All 22 typed run ids exist and 17 used as evidence are green on the cited commit, but all are from 2026-10-08 to 2026-11-08, on the pre-staging worker, none in production.

### 3.4 Tools (directive section 7)

Levels are the audit's, best row of each family (`tools_models.md`, Tools A and B; row numbers in parentheses).

| tool family (section 7) | level | evidence and what is missing |
|---|---|---|
| Read and write code, edit files | write 6 (1), edit 5 (3), read/search 5 (2) | `repository_patch.py:13-20`; read and search exist only for the owner's agentic repairer on route L (`agentic_repair.py:107-136`); the generator, reviewers and crew work from one prompt |
| Isolated command execution | 6 (5, 6) | `remote_sandbox.py:46-74`, `sandbox_service.py:50-89`; no network, caps dropped, tested against the real boundary. The strict argv allowlist is written and off (7, L3, `OMNI_SANDBOX_STRICT_REQUEST_V1`) |
| Install approved dependencies | 6 as a gate, **0 as an install** (10) | `dependency_policy.py:41-42`: nothing can be installed; SBOM and inventory L1 (11) |
| Browser automation, Playwright | 5 (15, 16, 17, 18) | `browser_probe.py`, `click_flow.py`, `rtl_verify.py`, `game_kit/probe.py`; click flow runs in `warn` |
| Screenshots, visual analysis | 6 and 5 (19, 20, 21, 22) | `visual_qa.py` (five rules enforced, `:1133`); the vision design critic is owner-only and fail-open (21); vision probe L1 (23) |
| API tests | 5 (13, 14) | `behavior_acceptance.py`, `web_saas_acceptance.py`; the platform's own API tests are L1 (25) |
| Database tests | **0** for the generated product (26); platform Postgres tests L1, not required in CI (27) | none found for generated products |
| Security tests | 5 (28, 29, 30, 31) | three regex families plus a secrets gate (`security_testing.py:22-41`): no SAST, no injection or XSS check, no dependency scan |
| Accessibility | 6 (33), 5 (34) | gate G3 blocks; rendered rules are advisory |
| Performance | 5 (35) | G4 and G8 are `warn` only |
| Image generation | 6 (13a) | `providers/google_image.py`; 17 images in `bld_590d9bc2` but they did not reach the page (marker bug, fixed by #755, not yet proven in a build) |
| Image editing, background removal, character consistency, animation | **0** (14a, 15a, 16, 17a) | capability keys only |
| Audio, video | 1 (18a, 19b), `PRODUCTION_PROVIDERS = ()` | `intelligence/media_providers.py:27`; platform-written motion and game tones exist |
| Version management | 5 to 6 (20a-e) | history, rollback (UI), restore (no UI call), modifications |
| Deploy and publish | preview 5 (21a); publishing 3 (21b), 1 (21c) | `site_publish/`: flag off, no UI call, no sites project or domain |
| Share link | 5 (22a, 22b) | `previews/{id}/sharing`, `app.js:2381` |
| Export, download | 5 (23a) | ZIP; no source-code viewer (level 0, `build_chain.md` s9) |
| PWA install for games | **0** (24a) | absent |

**Boundary (directive section 34), from `tools_models.md` and the independent review.** The build sandbox is sound: `--network none` (`sandbox.py:47`), read-only, caps dropped, uid 10001. Customer previews run on Docker's default bridge with no `--network` flag (`preview_runtime.py:225-245`). The audit said that a preview shares a host with "docker.sock and all secrets"; the review showed that this does not follow (the socket and `.env` are not mounted, only four non-secret variables are passed), and showed a worse hole the audit missed (F1, fixed by #757). The open findings are in section 6, BP9.

### 3.5 Models and providers (directive sections 14 and 25)

47 rows: L6 18, L5 14, L4 1, L3 6, L1 8 (`tools_models.md`). In plain terms:

- **Routing, authorization, the attempt ledger, price governance, cost metering and bounds are solid (L6):** `routed_gateway.py` (write-ahead ledger before each call, fail-closed budget, fallbacks), `model_policy`, `attempt_ledger`, `provider_usage`, owner safety bounds 25 USD and 400 calls (`pricing.py:347-348`), time ceilings.
- **Model choice is fixed, not measured.** Quality scores in the catalog are hand-typed integers; the two models that write the owner's builds (Opus, Fable) are scored 0 "UNMEASURED". The per-call `task_attempts` ledger is written and nothing reads it back into routing. No scoreboard exists (grep: no hits) (`tools_models.md` s7, G1).
- **Cost is computed, not billed.** `ai_cost` is provider-reported token counts times prices typed in `intelligence/prices.py` (checked 2026-10-11); no code fetches a provider usage or billing API; invoice reconciliation is BLOCKED (`economics_report.py:15,106`).
- **Independence is waived on the owner's plan.** The same model (Opus) writes and reviews the code (G5, `stage_routing.py:26-27,105`).
- **`PROVIDER_MATRIX.json` is stale and it is read at run time** by the planner (`planning/registry_view.py:31`, `planning/feasibility.py:79-99`): it understates Fable, Opus, Sonnet, gpt-6.1-sol and nano-banana, and keeps the gap `review.independent_provider` BLOCKED.
- **Built, not connected (L1):** `model_router.select_model`, `usage.py`, `build_budget.py`, `intelligence/media_providers.py`, `economics_report.py`, `model_probe.py`, the vision probe, `image_bakeoff.py`.

### 3.6 Flags (297 names)

L6 20, L5 79, L4 47, L3 38, L2 44, L1 21, L0 1, no level 47 (`flags.md`; the two halves were levelled by different authors and are not fully consistent: the audit says so itself).

- **Built, tested, switched off:** `OMNI_SITE_PUBLISH` (+4 names), `OMNI_PLAN_DRIVEN`, `OMNI_REPAIR_STRUCTURED_V1`, `OMNI_SANDBOX_STRICT_REQUEST_V1`, `OMNI_SHOT_FIX`, `OMNI_PREVIEW_INSPECTOR`, `OMNI_MEDIA_READER`, `OMNI_SITE_AUTH_V2`, `OMNI_DIRECTION_SKETCH`, `OMNI_INTAKE_AGENT`, `OMNI_GAME_ART=provider`, and 14 calibrating gates in `warn`.
- **On but never proven in a real build:** `OMNI_IMAGE_MATCH=all`, `OMNI_BEHAVIOR_ACCEPTANCE`, `OMNI_BROWSER_CHECK`, `OMNI_AGENT_RECORDER`, `OMNI_STAGE_ROUTING=owner`, `OMNI_OUTPUT_GAME=owner` and every warn-mode gate (list in `flags.md`).
- **Silent parsing against CLAUDE.md section 3:** about 30 mode switches take an unknown value without error. Fail-open on a typo: `OMNI_FEASIBILITY_GATE` (anything but `enforce` turns the gate off, `investor_app.py:3335`), `OMNI_ENV`, `OMNI_ZERO_COST_MODE`. `OMNI_AGENTIC_REPAIR` and `OMNI_DESIGN_REVIEW` read a typo as `founder`.
- **Do nothing in a build:** `config.py` `Settings` fields (consumed only by `diagnostics_app.py` and `production_adapters.py`); names declared and never read (`OMNI_LOCAL_MODEL_BASE_URL`, `OMNI_MEDIA_BASE_URL`, `OMNI_S3_REGION`, `OMNI_OUTPUT_WEBSITE`).
- **Deployed values were not readable** (`WORKER_ENV`, `WORKER_ENV_OVERRIDES`, Vercel env): every "enabled" in this document that rests on a code default assumes no override.

### 3.7 The 29-step build chain (directive section 10)

Best route per step (L legacy code builder, B library builder, G game builder, I intake conversation); full table in `build_chain.md`, "The 29 steps".

| level | steps |
|---|---|
| 6 | 4 dynamic spec, 7 choose the team, 8 choose models and skills and tools, 10 architecture, 11 UX design, 12 design language, 13 graphic assets, 16 isolated run, 19 visual review, 21 accessibility and performance, 22 failure diagnosis, 24 regression, 25 final verification |
| 5 | 1 understand, 2 requirements, 3 exclusions, 5 feasibility, 6 build plan, 9 approval by policy, 14 code, 15 integration, 17 functional tests, 18 browser tests, 20 security tests, 23 autonomous repair, 26 live preview, 27 delivery and download, 29 continued editing |
| 4 | 28 publishing |

Remarks the audit makes that change how to read the table: steps 14, 15, 17 and 23 ran in `bld_590d9bc2` and their output was not accepted, so they stay at 5; steps 1 to 9 live in the conversation and the admission route, not in the worker; step 6 (plan) and step 7 (team) are recorded, not executed (`OMNI_PLAN_DRIVEN` is not set by any file under `infra/worker-host/`, `worker_tasks.py:2190` at the audited `618c0b8c`, `:2219` on main); step 25 is level 6 as a build gate but **not independent**; routes B and G have no passing production build cited. **A step can be skipped while the build is still reported successful** in these cases: performance, load, RTL, click flow, G-APPLE and nine more gates run in `warn`; the model product review stops blocking after `OMNI_MAX_REVIEW_ROUNDS` (2); the plan and its agent assignment are only recorded; the design crew, design critic, stage plan and agentic repair do not run on any non-owner account.


---

## 4. Duplicate registries: a proposal for one source of truth each (not implemented)

Directive section 3: unify the existing sources of truth through an orderly transition; do not build a fourth system next to the existing ones; delete nothing without approval. This section only proposes. The rule of the transition is the same for every row: **generate the old from the new first, prove parity with a test, switch the readers one pull request at a time, and delete the old only after the owner approves** (each deletion row below carries the gate `[DEL]`). Every step needs the evidence required by CLAUDE.md section 3: a negative control that fails when a second source is re-introduced (the missing check named in AGENTS.md law 9: "a declared map from each shared concern to its one module").

| concern | what exists today (evidence) | how they contradict | proposed single source | what becomes of the others |
|---|---|---|---|---|
| **Agents** | `agent_os/agents.py` (54, `AGENT_OS_REGISTRY.json`); `agent_catalog.py` (61 roles) + `runtime_bindings.py` (19 bound); `agents_registry.py` (28 `agent.*` rows); readers: `product_architect._required_agents` (`product_architect.py:861-867`), `registry_audit.py`, `truth_lock` | 22 of 42 roles "DEFINED" have code a build calls; 7 of 11 agents "NOT_IMPLEMENTED" are at L5; same job under 3 to 4 names (`agents.md`, "Duplicates across the registries"); the `agents_registry` statuses are hand-typed and name no code | **Agent OS** (`omni_prod/agent_os/agents.py`): the directive names it as the central system (section 3); it has the contract shape closest to section 5; its recorder is the only run-time writer (`agent_tasks`). Add `department` (section 4) and `roles` (the 61 titles) as fields | `agent_catalog` and `runtime_bindings` become a generated view, then are retired `[DEL]`; `agents_registry` the same `[DEL]`. Parity test first |
| **Section-5 fields** | of 22 fields only id, role, responsibilities, skills, dependencies, verifier name exist per agent; 8 are one template sentence; primary model, fallback models, quality metrics, run time exist nowhere (`agents.md`) | executing code, evidence and cost are hand-typed claims | the same Agent OS record; **derive** instead of typing: primary and fallback model from `task_policy.py` / `stage_routing.py` per task tag; code entry and call site from the import closure (as `omni_prod/pipeline_identity.py` already walks it); cost and time from `agent_tasks` | a new column on `agent_tasks` would be a schema change `[SCHEMA]`; prefer reading existing columns first |
| **Status vocabularies** | Agent OS (`NOT_IMPLEMENTED ... LIVE`), `registry_audit` (`DEFINED / STALE / CONNECTED`), `agents_registry` (`PARTIAL`...), and a third mapping, `system_map.py` (S1.5) | `CONNECTED` means "binding lists a config or a unit test" (`registry_audit.py:223-224`) and, for prompt skills, a default with no evidence (`:314`); a role with no binding is `DEFINED` whatever the code does (`:207-208`) | **one computed level 0-10** (directive section 17) plus the eight booleans D P F C T Dep E V used by the audit; no status is typed | the three vocabularies are generated views, then retired `[DEL]` |
| **Skills** | `skill_catalog.py` (137), `skills_runtime.py` (20 + `site_auth`), `skills_registry.py` (104), `agent_os/skills.py` (427 labels) | four lists contradict each other on the same skill (`skills_section9_and_runtime.md`, "Rows where the lists contradict"); `skills_registry` text is a template for 87 entries; the 427 keys never select code | **`skills_runtime.Skill`** (the only list with real per-skill text, checklist and probes) extended with the 11 fields of section 6; an execution kind per skill (`probe`, `prompt`, `code`, `label`); a template text counts as absent | the 427 keys become aliases of skill ids; `skill_catalog` rows with code migrate in, the rest are derived L0; `skills_registry` is marked generated and retired `[DEL]` |
| **Tools** | no registry. The 87 tool rows live only in `tools_models.md`; call sites are scattered | "can the agent defined for it actually run it" (section 7) cannot be answered from code | a `tools` section **of the same Agent OS record** (directive: "Tool Registry"), seeded from the 87 audited rows: code entry, who may invoke, sandbox policy, route, level | none to retire |
| **Models and providers** | `infra/worker-host/model-catalog.json` (16 entries: 6 enabled, 8 disabled, 2 `stage_only`), `intelligence/prices.py`, `vision_models.py`, `task_policy.py` stations, `stage_routing.py`, `PROVIDER_MATRIX.json` (26 models, `as_of 2026-11-30`); routers: `routed_gateway.py`, `model_router.py` (`select_model` has no production caller), `provider_router.py` | the matrix understates what runs (Fable, Opus, Sonnet, gpt-6.1-sol, nano-banana) and the planner reads it at run time (`planning/feasibility.py:79-99`) | **the model catalog + governed prices** (what routing reads today); vision, stations, stage plan and the matrix are fields or derived views validated against the catalog by a test; evidence per model from `task_attempts` when readable | `PROVIDER_MATRIX.json` is regenerated from the catalog and the wired code, or retired `[DEL]`; `model_router.select_model` is retired `[DEL]` |
| **Flags** | 297 `OMNI_*` names; `feature_flags.py` holds a few; the only committed list of names is dated 2026-11-15 and predates recent features (`tools_models.md`, section 8 of the audit) | about 30 take unknown values silently; 3 fail open (section 6, BP5) | **one typed flag registry** (extend `omni_prod/feature_flags.py`): name, allowed values, default, scope (owner-only or all), fail mode; one `read_flag` that raises on an unknown value; `.env.example` and a flag table generated from it | module-local parsers are switched over gradually, the fail-open three first |
| **Evidence** | typed `Evidence(ref=run id)` in `agent_os/evidence.py`, `agent_os/skills.py`, `runtime_bindings.py`, `skill_catalog.py`; run-time tables `agent_tasks`, `agent_runs` (`infra/postgres/034_agent_runtime.sql`), `build_jobs.evidence_json` | nothing reads the run-time tables for status (`agent_os/recorder.py:7-8` claims otherwise); typed run ids are not looked up in code (A2 did it once by hand: 22 of 22 exist, 17 green on the cited commit, all from 2026-10-08 to 2026-11-08) | one derivation: status = f(call-site closure, tests that ran, deployed SHA, flag state, **build evidence**); typed run ids resolved through the Actions API (the pattern of `tools/drill_runs_from_github.py`) | typed evidence stays only as a pointer that the resolver verifies |
| **Auditors and runners** | `agent_os/audit.py`, `registry_audit.py`, `system_map.py` (three auditors); four end-to-end runners: `nightly_selftest.py` + `golden-rehearsal.yml`, `production-smoke.yml`, `deployment-verify*.yml`, `rehearsal.py` (`agents.md`, `golden_path_verifier`) | two vocabularies, one registry row for four runners | `platform_capability_auditor` (Agent OS) calls the others; the four runners are named under one row each | no deletion proposed |

Not in this audit's scope but recorded by AGENTS.md law 9: nine workflow-local secret redactors beside `secret_redaction.py`.

**Order of the migration (one pull request per step, WIP of one):** (1) derive status for what already exists (stage B, B2); (2) the flag registry (B3); (3) agents (B4); (4) skills (B5); (5) models (B6); (6) tools, seeded from the audit (B7); (7) retire the old ones (B12), one `[DEL]` approval per list.

---

## 5. Connect-now list (built, not connected, or connected and switched off)

Merged from the three audit summaries and the closing sections of each file. "Gate" uses the legend in section 7: `[M]` a normal merge (CI green on the exact head SHA, SHA and merge commit reported); `[SPEND]` new or additional spend (a real build, a provider call); `[PRICING]` a change to what a build quotes or costs a customer; `[PROVIDER]` a new provider; `[SCHEMA]` a migration; `[DEL]` a deletion; `[PROD-READ]` a read-only production query; `[OWNER]` a product or external-account decision.

| # | what | state today, with evidence | what to do | gate | stage |
|---|---|---|---|---|---|
| 1 | `quality_gate_agent`, `system_test_orchestrator`, `failure_injection_agent` | no call site; `meta gate` prints a notice and returns 0 always (`agent_os/meta.py:212-229, 108-132, 135-167, 254-260`) | make `meta gate` fail non-zero and run it as a required CI step, or delete the three rows | `[M]`; deletion `[DEL]` | C |
| 2 | `release_gate.evaluate_release_gate` | no caller; the build uses `worker_tasks.evaluate_release_gates` (`:1302`) | keep one, retire the other | `[M]` `[DEL]` | C |
| 3 | `OMNI_PLAN_DRIVEN` | the plan and the agent assignment are recorded, not executed (`worker_tasks.py:2190`); no file under `infra/worker-host/` sets it | enable for the owner's account only, prove with a real build; the conversational-intelligence plan of 2026-12-14 (`docs/audit/v2-plans/PLAN_V2.md`, decision D7) flags that it can block builds that pass today | `[SPEND]` `[OWNER]` | C |
| 4 | `OMNI_REPAIR_STRUCTURED_V1`, `OMNI_SANDBOX_STRICT_REQUEST_V1` | built and tested, off (`autonomous_agents.py:252`; `sandbox_request_policy.py:90-105`). The runner container has no `env_file`, so the strict flag cannot be set through `WORKER_ENV` | enable the structured repair for the owner; give the runner the flag through compose | `[M]` `[SPEND]` | C |
| 5 | Site publishing (`OMNI_SITE_PUBLISH` +4 names) | `site_publish/` and three routes exist; flag off; the UI shows "Publishing is not configured" unconditionally (`app.js:1226`; the button exists, `index.html:239`); no sites project, domain or read-only role | wire the existing button (`omni_prod/assets/index.html:239` `publishBtn`; `app.js:4100` connects it to `publishNotConfigured`) to the publish route, configure the project and the domain, enable, prove one real publish | `[OWNER]` (domain, project) `[SPEND]` `[M]` | C |
| 6 | Generated-app sign-in (`OMNI_SITE_AUTH_V2`, `identity_auth_agent`, 7 skills) | built and tested at L4, flag off | enable for the owner, prove | `[SPEND]` `[M]` | C |
| 7 | Owner-only features for every account: design crew (`OMNI_SITE_CREW`, `OMNI_SITE_CREW_CODE`), stage model plan (`OMNI_STAGE_ROUTING`), agentic repair, design critic, game route (`OMNI_OUTPUT_GAME`) | on for the owner or founder accounts only (`write-env.sh` on main: `:123` (`OMNI_OUTPUT_GAME`), `:160` (`OMNI_STAGE_ROUTING`), `:166` and `:169` (`OMNI_SITE_CREW`, `OMNI_SITE_CREW_CODE`); an earlier cite of `:151,:157` was wrong and is dropped); some have no `all` value (`stage_routing.py:6`) | add `all`, decide the quote impact, enable per feature after a proof build | `[PRICING]` `[SPEND]` `[OWNER]` | C after D |
| 8 | 14 calibrating gates plus G4 (HE, G11, BRAND, SHARE, A4, G8, GAME, APPLE, PRO, SITE_CLAIMS, SITE_PARITY, FLOW, APP_STATES, RTL) | run in `warn` (`skill_units/gate.py:64-79,84-85`); calibration is manual, with three builds as evidence (`:57-62`) | promote one at a time when its builds exist | `[M]` (builds `[SPEND]`) | G |
| 9 | Recorded evidence that nothing reads | `skill_effect` (`worker_tasks.py:494-497`), `agent_tasks`, `task_attempts`, `failure_taxonomy`, `build_incidents` (fixing half not built, `build_incidents.py:4-6`) | derive `CONNECTED`, scoreboards and learning proposals from them | `[M]`; the first read of production rows `[PROD-READ]` | B, J |
| 10 | Runtime prompt skills reach only the legacy code builder | the library builder, the design crew and the game builder import none of `skills_runtime` (`skills_section9_and_runtime.md`) | inject by route, with the probes | `[M]` | H |
| 11 | Dormant modules: `agent_team.plan_team` (display only), `teams.py`, `repair_loop.py` + `error_taxonomy.py` (reached only through `orchestrator` and `staging_simulation`), `gate_regression.py`, `attestation.py` (unsigned), `verification_contract.py`, `worker_lease.py`, `outbox.py`, `human_evaluation.py`, `training_data.py`, `product_analytics.py`, `failure_replay.py`, `credential_binding.py`, `rollback.py` (0 importers), `requirement_ledger` (only `truth_lock`), `sbom.py` + `dependency_inventory.py` | no production importer (`build_chain.md`, "Built but not connected"; A1 and A2 lists) | for each: connect on the build path with a test, or delete after approval. Connect first: error classification (`error_taxonomy`) into repair, `requirement_ledger` into the build path, SBOM into the release gate | `[M]` `[DEL]` | C, G |
| 12 | Delivery pieces without UI | `POST .../restore`, `.../promote`, `/owner/costs` have no call in `app.js`; no source-code viewer (L0) | add calls and a viewer | `[M]` | I |
| 13 | Built, tested, off: `OMNI_SHOT_FIX`, `OMNI_PREVIEW_INSPECTOR` + `OMNI_WORKSPACE_ORIGINS` (Visual Edit), `OMNI_MEDIA_READER`, `OMNI_SITE_CHANNELS`, `OMNI_DIRECTION_SKETCH`, `OMNI_INTAKE_AGENT`, `OMNI_GAME_ART=provider` | `flags.md`, "Built and tested, but switched off" | per flag: owner decision, then enable with a proof | `[OWNER]` `[SPEND]` | C, F, I |
| 14 | `scheduler_operator` | QStash provider exists, not configured (`providers/qstash_scheduler.py`) | decide whether generated apps get scheduling | `[OWNER]` `[PROVIDER]` | I |
| 15 | `PROVIDER_MATRIX.json` | stale, read by the planner (section 6, BP4) | regenerate from the catalog and the wired code | `[M]` | B |

---

## 6. Broken parts, with root cause

"State" is the state on main `f6aa9cff` unless it says otherwise. Root causes are the audit's, confirmed or marked "inferred".

| id | what is broken | root cause | evidence | state | fix, gate |
|---|---|---|---|---|---|
| BP1 | The owner's pilates build `bld_590d9bc2` ended `verification_failed` after six repair rounds that changed nothing (8.09 USD, 2610 s, no version) | (a) a test the generator wrote (`tests/test_app.py::test_a26_copy_quality`) read the date 2026-12-14 as a phone number; the platform treats a model-written test as ground truth and the repairer may edit only assert literals (`test_edit_guard.py:192-230,301-323`); (b) no channel for "the check is wrong" (`agentic_repair.py:238-249`); (c) every discarded candidate restored round 0, so each round started from the same first failure (`autonomous_core.py:599,688,749`): the repetition is structural; (d) nothing escalates "same failure survived N rounds" | `build_chain.md` s2.2; commit message of #755 | **fixed in code by #755** (`e1808a09`), behind the flag `OMNI_BUILD_RESCUE` (values `off` or `owner`), written as `owner` by `write-env.sh:174`; flag off is byte-identical to main; 20 unit tests and controls NC1 to NC13 per the commit. **Not proven in a real build; worker deployment of `e1808a09` not verified here** | proof build, `[SPEND]` (stage D1) |
| BP2 | 17 images were generated and verified (paid) but did not reach the page | the model wrote every image address through a helper (`f'148ai-asset://image/{n}'`); `CarriedImage.place` replaced only a literal marker, so the raw address was served | `tools_models.md` 13d; commit message of #755 | fixed by #755 in the same flag; same proof | D1 |
| BP3 | If the credit alert itself fails, a `NameError` escapes and the fallback to the next provider is never tried | `_credit_alert` (`omni_prod/routed_gateway.py:361-371`) calls `logging.getLogger` but `logging` is imported only inside two other functions (`:394`, `:446`); the docstring at `:362-364` promises the opposite | AST check on main `f6aa9cff`: no module-level import, no local import in `_credit_alert` (re-run for this document); `tools_models.md` D1 | **fixed on main by #759** (`eea95fb4`; probe: `git show origin/main:omni_prod/routed_gateway.py | grep -n '^import logging'` prints `3:import logging`; `_credit_alert` is now at `:362`, the call at `:372`). Open on `f6aa9cff`, the base this document names | none left; B9 is closed |
| BP4 | `PROVIDER_MATRIX.json` is stale and affects the planner's feasibility findings | the generator's inputs are hand-typed (`inventory.py:45` `LEDGER_OK_CALLS`); the CI test proves only file equals generator output (`tests/test_intelligence_plane.py:156`); `as_of 2026-11-30` | `tools_models.md` s4, G3 | open | B6; `[M]` |
| BP5 | About 30 flags take an unknown value silently; three fail open: `OMNI_FEASIBILITY_GATE` (anything but `enforce` turns the gate off, `investor_app.py:3335`), `OMNI_ENV` (a misspelt `production` reads as non-production), `OMNI_ZERO_COST_MODE` (anything but `1` turns the spend kill switch off, `model_runtime_config.py:41`); also a malformed `OMNI_MODEL_TASK_MIN_QUALITY` is swallowed (`routed_gateway.py:682-687`) | each reads its mode by comparison with one literal; no central reader that raises (CLAUDE.md section 3 requires it) | `flags.md`, "Silent parsing"; `tools_models.md` D2 | open | B3 flag registry. **Risk to plan for:** the deployed values are unreadable here; a raising reader could stop the worker at start if the real value is odd. Read the deploy log's knob notice first (`write-env.sh:170-171`). `[M]` |
| BP6 | Registries contradict the code in both directions; `CONNECTED` is given with no evidence | status is typed, not derived; `registry_audit.py:223-224` (config or unit test = CONNECTED), `:314` (`vstatus or CONNECTED`), `:207-208` (no binding = DEFINED) | `agents.md`, `roles.md`, `skills_*.md` ("Rows where the lists contradict") | open | B2 |
| BP7 | No independent verifier | on the owner's plan the same model (Opus) writes and reviews (`stage_routing.py:25-27,105`, `independence_waived: True`); the builder's own tests decide the verdict at the threshold (`investor_app.py:888-903`); the final step re-computes quality, security and rights in the building process (`worker_tasks.py:1765-1769`) and records no verifier identity; the model review stops blocking after two enforced rounds (`product_review.py:247`) | `build_chain.md` s3 | open | G2; a second model family costs `[SPEND]` |
| BP8 | "Agents are labels on one fixed pipeline" | `OMNI_PLAN_DRIVEN` unset, so the plan is recorded; `agent_os/recorder.py` writes agent names as labels (the recorder maps `codegen` to `coding_agent` only, `recorder.py:22`, so `frontend_agent`, `backend_agent`, `database_agent` never get a row); the recorder's docstring (`:7-8`) says an auditor reads `agent_tasks` and none does | `agents.md` main finding; `skills_agent_os_427.md` | open | C3, B2, F1 |
| BP9 | Preview and host boundary (independent review, read-only, main `618c0b8c`) | **F1 BLOCKER, fixed by #757:** the platform's acceptance client followed redirects inside the host network and showed the answer to the project owner (`web_saas_acceptance.py:170`), so product code could read other customers' private previews. **F2 open (high):** previews run on Docker's default bridge with no `--network` (`preview_runtime.py:225-244`): inter-container reach between customers' previews, possible metadata access, open egress (inferred from Docker defaults; no live host was inspected). **F3 open:** `/data` has no size limit and container logs have no `max-size` (disk shared with the Docker daemon). **F4 open:** the backup digest walk follows symlinks and opens FIFOs (`backup.py:72-80`), so a preview can hang the nightly backup. **F5, F6 nits:** restore-test Postgres on the same bridge; no `--memory-swap`. The audit's claim of "docker.sock and all secrets" is not supported by the code (not mounted, four non-secret env vars) | review of 2026-12-14 (read-only; probes run locally) | F1 closed; F2-F6 open | S lane in section 7: F2 `[OWNER]` (egress is a product decision: outbound-delivery contracts versus abuse), F3 F4 `[M]` |
| BP10 | Critical paths are stale or red | the scheduled `postdeploy-checks` last green `47816891452` on 2026-12-07, failed 2026-12-12, 12-13, 12-14 at the step "Confirm replay completed with successful version evidence" (A2). `provider_health_check` evidence: last model-probe run 2026-11-08 (A2). `checks` and `hygiene` were red on the audited SHA, cause not opened (A1) | `skills_agent_os_427.md`; A1 summary. **The same run id `49354566446` is cited for the red `checks` run (A1) and for the failing `postdeploy-checks` (A2); not resolved here** | open | AGENTS.md rule 4: a path that has not run in 7 days is broken; first task of stage B (B1) is to open these runs |
| BP11 | Typed evidence is old and from the pre-staging worker | all 17 evidence runs are 2026-10-08 to 2026-11-08, most on `milestone/pre-staging-2026-10-05`, none in production; the backup evidence rests on a run of 2026-10-09 with 34 migrations | `skills_section9_and_runtime.md` "Run-id check"; `agents.md` `backup_recovery_agent` | open | B8 resolver with a freshness limit |
| BP12 | The build records no time per stage; cost is computed and never reconciled | `evidence_json` has timestamps only in `build_events` and `task_attempts`, no duration key (`build_chain.md` s5); `ai_cost` is tokens times typed prices; no provider billing export (`economics_report.py:15,106`). The owner asked for time and cost measurement per build (`inbox/016`) | `build_chain.md` s5; `tools_models.md` s5 | open | D4, J6 |
| BP13 | Stale statements in governance text and code comments | AGENTS.md law 4 says `applied_skills()` reports every skill unconditionally, but the build evidence now uses `skill_effect.split_applied` (`worker_tasks.py:494-497`) and its line numbers are stale; CLAUDE.md section 6 says "until #720 is merged the old value holds" though #720 is on main (`2276c87`); `skills_runtime.py:3-4` and `recorder.py:7-8` docstrings | `skills_section9_and_runtime.md`; `tools_models.md` G7 | open | B10 (changes to AGENTS.md and CLAUDE.md follow role ownership: Codex owns governance documents) |
| BP14 | Five tests use a permissive double at a boundary | `tests/test_preview_smoke.py`, `test_browser_probe.py`, `test_visual_qa.py`, `test_behavior_acceptance_in_build.py`, `test_acceptance_coverage.py` (AGENTS.md rule 2); not re-verified in this audit | `tools_models.md` "Not checked"; AGENTS.md | open | G5 |
| BP15 | Resume after a worker restart was never proven in production; a duplicate version on a `finished` resume is a reasoned risk, not a proven one | `STATUS.md:928-930`; `build_chain.md` s4 | `build_chain.md` | open | G6 |
| BP16 | Generic or look-alike results are not measured: the owner's quality bar (`inbox/016`) has no measurement | no benchmark engine (L1), `distinctness.py` is a manual tool used only by `scripts/distinctness_report.py`, `human_evaluation.py` has no importer; #749 (blind design test) is a draft | `build_chain.md` s6 | open | F2, J1 |

---

## 7. Work plan (directive section 21 stages B to J, in the shape that section 24 requires)

Directive section 21 fixes the order of the stages, and section 24 says what every task must carry: the relevant code, the change, the responsible agent, the dependencies, the tests, the acceptance conditions and the evidence. Stage A is this audit. Section 21 also says to adapt the order "to the owner's current orders and the active tasks, without conflicts"; the proposal on order is at the end of this section.

**How to read the tables.**
- *Responsible agent* is the Agent OS key that owns the component today (section 3). The implementer is Claude Code. Most agents are labels (section 6, BP8), so the key says whose responsibility the change belongs to, not who executes it.
- *Tests and acceptance* always include what CLAUDE.md section 3 requires: a negative control in `tests/negative_controls/*.json` that fails when the fix is removed, tests on the real path, and a statement of what was not tested. Directive section 22 applies to every stage exit: **a merged PR is not proof that a capability works; a green CI is not proof that the product is good; a running agent is not proof that it did its job.** A stage exits only with evidence from a real build, read from `build_jobs.evidence_json`, not from a registry.
- WIP is one at a time (directive section 23): the identifiers are a queue. A task that waits for an owner decision does not block an independent task behind it (directive section 24).
- No task signs in the owner's name, writes to the Neon production database, changes pricing, adds a provider, or adds spend by itself.

**Gate legend** (the decision the owner is asked for is stated in the "Owner decisions" table below):

| tag | meaning | basis |
|---|---|---|
| `[M]` | normal merge: CI green on the exact head SHA, the SHA and the merge commit reported | CLAUDE.md section 2 rules 3, 4, 9; OWNERS.md |
| `[SCHEMA]` | schema or data migration | AGENTS.md "CEO approval remains mandatory"; directive 23 |
| `[APPROVAL-FLOW]` | a change to the client approval flow | AGENTS.md "CEO approval remains mandatory"; `PLAN_V2.md` D6 |
| `[SPEND]` | a real build, a provider call or a paid experiment: new or additional spend | directive 7, 19, 23, 37; AGENTS.md |
| `[PRICING]` | changes what a build quotes or costs a customer | directive 14, 23, 35 |
| `[PROVIDER]` | a new provider or a provider replacement | directive 7, 23; AGENTS.md |
| `[DEL]` | deletion of a component, file or registry | directive 3, 23 |
| `[PROD-READ]` | a read-only query of production data | CLAUDE.md section 5; the open owner decision in the session notes |
| `[OWNER]` | a product or external-account decision (domain, credentials, policy) | directive 21 stage E, 23 |

### Stage B: unify the registries and fix the source of truth

Goal: one source of truth per concern (section 4), status derived and not typed, no fail-open flag. **Exit:** the derived levels equal the audit's levels on the contradiction lists of `agents.md`, `roles.md` and the skills files (or the remaining differences are written down with a reason); an unknown flag value raises in a test with a mutation; the red and stale critical paths of BP10 are explained from their logs.

| id | code | change | component (agent key) | depends on | tests and acceptance | evidence | gate |
|---|---|---|---|---|---|---|---|
| B1 | `.github/workflows` runs `49354566446`, `49367433696`, the scheduled `postdeploy-checks`; `omni_prod/postdeploy_checks.py` | open the three red runs, write the root cause with the log line, fix or file; resolve the run-id ambiguity of BP10 | `golden_path_verifier` | none | each red run has a cause and an owner; the 7-day rule of AGENTS.md rule 4 is met or the path is declared broken | run logs, run ids | `[M]` if a workflow changes |
| B2 | `omni_prod/registry_audit.py:207-208,223-224,314`; `agent_os/audit.py`; `agent_os/evidence.py` | compute status from (a) call-site reachability from the production entry points (reuse the closure walker of `pipeline_identity.py`), (b) CI results, (c) build evidence; `CONNECTED` stops being a default | `platform_capability_auditor` | none for (a) and (b); (c) needs B11 | the roles and agents listed under "Registry rows that contradict the code" re-derive to the audit's levels; mutation: restore `vstatus or CONNECTED` and the test fails; generated files regenerated by their commands (AGENTS.md rule 3), never by hand | diff of regenerated registries; CI run | `[M]` |
| B3 | `omni_prod/feature_flags.py`; `investor_app.py:3335`; `model_runtime_config.py:41`; `routed_gateway.py:682-687`; the ~30 silent flags of `flags.md` | one typed flag registry with allowed values and a reader that raises; convert `OMNI_FEASIBILITY_GATE`, `OMNI_ENV`, `OMNI_ZERO_COST_MODE` first, then the malformed `OMNI_MODEL_TASK_MIN_QUALITY`, then the rest | `platform_capability_auditor` | read the deploy log's knob notice (`write-env.sh:170-171`) so a raising reader cannot stop the worker on a real odd value | per flag: unknown value raises; mutation turns the raise into a default; `.env.example` generated from the registry | CI; the deploy log notice | `[M]` |
| B4 | `agent_os/agents.py`, `agent_catalog.py`, `runtime_bindings.py`, `agents_registry.py`; readers `product_architect.py:861-867`, `registry_audit.py`, `truth_lock` | add `department` and `roles` to the Agent OS record; derive model, tools, code entry; generate the other two registries from it with a parity test | `platform_capability_auditor`, `chief_architect` | B2 | parity test old versus new; no importer reads the old module directly; mutation: add a row to an old registry only and the test fails | CI | `[M]`; a new column on `agent_tasks` would be `[SCHEMA]` |
| B5 | `skills_runtime.py`, `skill_catalog.py`, `skills_registry.py`, `agent_os/skills.py` | one skill record with the 11 fields of directive section 6; template text counts as absent; the 427 keys become aliases | `platform_capability_auditor` | B2 | no field filled by a template; `skill_effect` feeds the derived level | CI; regenerated `docs/AGENT_SKILL_STATUS.md` | `[M]` |
| B6 | `infra/worker-host/model-catalog.json`, `intelligence/matrix.py`, `PROVIDER_MATRIX.json`, `planning/registry_view.py:31`, `planning/feasibility.py:79-99` | regenerate the matrix from the catalog and the wired code; validate vision list, stations and stage plan against the catalog | `provider_router_agent` | none | the matrix lists Fable, Opus, Sonnet, gpt-6.1-sol and nano-banana as the audit found them wired; `review.independent_provider` no longer BLOCKED; test compares matrix rows with enabled catalog models | regenerated file; CI | `[M]` |
| B7 | `tools_models.md` (87 rows) | a tools section in the Agent OS record, seeded from the audited rows | `platform_capability_auditor` | B4 | each tool row has code entry, invoker, route, level; a test fails when a row's code entry stops importing | CI | `[M]` |
| B8 | `agent_os/evidence.py`, `tools/drill_runs_from_github.py` | resolve every typed run id through the Actions API; require success, the cited commit and a freshness limit | `platform_capability_auditor` | none | A2's manual result (22 of 22 exist) reproduced by code; mutation: a fabricated id fails | CI run | `[M]` |
| B9 (**done: fixed on main by #759, `eea95fb4`; kept for the record, nothing to build**) | `omni_prod/routed_gateway.py:361-371` (on `f6aa9cff`) | add `import logging` at module level | `provider_router_agent` | none | test: `credit_alert.on_exhausted` raises, the route loop continues to the next provider; mutation removes the import and the test fails | test output | `[M]` |
| B10 | `AGENTS.md` law 4 and law lines; `CLAUDE.md` section 6; `skills_runtime.py:3-4`; `agent_os/recorder.py:7-8` | correct the statements listed in BP13 | `platform_capability_auditor` | none | each corrected sentence cites the line it now matches | diff | `[M]`; governance text follows role ownership (Codex) |
| B11 | read-only query, no customer text | count of runs per agent key for 30 days from `agent_runs` and `agent_tasks`; read `evidence_json` of `bld_590d9bc2` (`agentic_repair.enabled`, `design_review`, `capability_evidence.image_match`: settles four tool rows) | `observability_agent` | owner approval | the query text is shown to the owner before it runs; results go into B2's derivation | query text, row counts, fingerprint of the result | `[PROD-READ]` |
| B12 | the retired registries | delete `agent_catalog`-only and `agents_registry` content, `skills_registry` scaffold, old vocabularies, `PROVIDER_MATRIX` if retired | `platform_capability_auditor` | B4, B5, B6 merged and one real build derived from the new source | no importer left; parity tests green | CI | `[DEL]` |

### Stage C: connect the healthy components that are built and not connected

Goal: each item of section 5 is either connected with proof or removed with approval. **Exit:** items 1 to 6 of section 5 are connected (or consciously deferred) with a recorded effect in a real build.

| id | code | change | component | depends on | tests and acceptance | evidence | gate |
|---|---|---|---|---|---|---|---|
| C1 | `agent_os/meta.py:212-229,254-260` | make `meta gate` fail non-zero; run `meta layers` and `meta gate` as required CI steps; or delete the three rows | `quality_gate_agent`, `system_test_orchestrator`, `failure_injection_agent` | B2 | a planted regression turns the step red; mutation: return 0 again | CI | `[M]`; delete `[DEL]` |
| C2 | `release_gate.py`, `worker_tasks.py:1302` | keep the gate the worker calls; retire the unused one | `release_agent` | none | one importer for the release gate | CI | `[M]` `[DEL]` |
| C3 | `worker_tasks.py:2190`; `infra/worker-host/write-env.sh` | `OMNI_PLAN_DRIVEN` for the owner's account only (line cites `worker_tasks.py:2190` are at `618c0b8c`; on main the flag read is `:2219`) | `executive_orchestrator`, `chief_architect` | D1 (a build that passes today must still pass) | plan governs the executed agent list; evidence shows plan versus executed; flag off identical to main | owner build evidence | `[SPEND]` `[OWNER]` `[M]` |
| C4 | `autonomous_agents.py:252`; `sandbox_request_policy.py:90-105`; `infra/worker-host/docker-compose.yml` | enable structured repair for the owner; pass the strict flag to the runner | `repair_agent`, `provider_router_agent` | D1 | strict mode rejects a command outside the manifest on the real runner; repair request in the new shape in a build | build evidence | `[SPEND]` `[M]` |
| C5 | `feature_flags.py:13-17`, `auth_form_check.py`, `web_saas_acceptance.py` | `OMNI_SITE_AUTH_V2` for the owner | `identity_auth_agent` | D1 | a generated app with sign-in passes the hardened checks in a real build | build evidence | `[SPEND]` `[M]` |
| C6 | `site_publish/`, `investor_app.py:3083-3106`, `assets/app.js:1226` | wire the existing UI button to the route, sites project, domain, read-only role, one real publish | `deployment_agent`, `release_agent` | D1 | a published address serves the version; unpublish and takedown work | URL, run id | `[OWNER]` (domain, project) `[SPEND]` `[M]` |
| C7 | dormant modules of section 5 row 11 | per module: connect on the build path with a test, or propose deletion | owner of each module | B2 | no module remains that only a test imports without a declared reason | CI | `[M]` `[DEL]` |

### Stage D: complete the central build chain and prove a working product

Goal: one real build that ends READY and is read from the evidence, then more scenarios (directive section 21 stage D; the "immediate priority" of the directive's closing paragraph). **Exit:** at least three real builds with different briefs on at least the legacy and the library routes (and a game, on the owner's account) end READY; their evidence records carry what directive section 15 asks; no row is lifted above level 6 without such builds (level 7 needs several scenarios).

| id | code | change | component | depends on | tests and acceptance | evidence | gate |
|---|---|---|---|---|---|---|---|
| D1 | `worker_tasks.py` (`OMNI_BUILD_RESCUE`), deploy of `e1808a09` or later | confirm the worker runs main with #755; the owner runs the pilates brief from his phone | `executive_orchestrator` | worker deployment verified; the owner's action | READY version; preview loads; images on the page; evidence read-only by the main session. If it fails, the failing step is root-caused (D2) | `build_jobs.evidence_json` (`repair_trace`, `capability_evidence`, `gates`), screenshots | `[SPEND]` (the owner's build, existing bounds 25 USD and 400 calls) `[PROD-READ]` for reading it |
| D2 | whatever D1 shows | classify the failure from the evidence, fix the root cause, add a regression test and a mutation (directive 10 and 11: no repeat of an identical failed fix) | `repair_agent` | D1 | the failing check passes on the same brief; no check weakened, no requirement changed | rebuilt build evidence | `[SPEND]` `[M]` |
| D3 | routes B and G; `site_content/__init__.py`, `game_kit/builder.py` | prove a library-route site and a game on real briefs; no production READY build of either is cited in the repository today | `media_orchestrator`, `game_engineering_2d_agent` | D2 | READY, preview, download, share work; game playable by `game_probe` | evidence, screenshots | `[SPEND]` |
| D4 | `worker_tasks.py:1889-1949` (evidence dict) | record time per stage and cost per stage next to the existing totals; keep estimate and provider-reported cost apart (directive 15) | `observability_agent`, `cost_economics_agent` | none | a build's evidence has a duration per stage; the owner's report (`owner_costs.py`) reads it | CI test; a real build | `[M]` |
| D5 | same dict | add what directive section 15 lists and the evidence lacks: team selected, agents and skills and tools actually executed, requirements met | `observability_agent` | B2 | each key is filled from execution, not typed | CI; a real build | `[M]` |
| D6 | preview and host boundary, section 6 BP9 | the S lane below | `security_agent` | none | see S1 to S4 | live probe on the host | see S lane |

**S lane (security, from the independent review of the preview boundary).** Required before any customer other than the owner sees a preview (the repository says there are no customers yet: `inbox/016`).

| id | code | change | tests and acceptance | gate |
|---|---|---|---|---|
| S1 (F2) | `preview_runtime.py:225-244`, `infra/worker-host/` | dedicated Docker network with inter-container traffic disabled; `--network` in the argv; DOCKER-USER rules against metadata and private ranges; the egress policy is a decision | argv test plus mutation; live probe in `deploy-worker.yml`: from one preview, connect to a second preview and to the metadata address must fail, the router path must still return 200 | `[OWNER]` (public egress: outbound-delivery contracts versus abuse) `[M]` |
| S2 (F3) | `preview_runtime.py` (SECURITY_FLAGS), janitor | `--log-opt max-size=10m --log-opt max-file=2`; a size cap on `/data` measured by the janitor | argv test plus mutation; janitor test with an oversized directory | `[M]` |
| S3 (F4) | `backup.py:72-80`, `:170` | `os.lstat`, hash regular files only, record symlinks as links; same rule in `compare_data_archive` | a FIFO and a symlink return within 1 s and the target is not hashed; mutation restores `open(path)` | `[M]` |
| S4 (F5, F6) | `backup-restore.yml:69`, `preview_runtime.py:50-51` | restore-test database off the preview bridge; `--memory-swap` | argv test | `[M]` |

### Stage E: customer understanding (Conversational Intelligence V2)

Starts **only after the owner's approval** (directive section 9, stage E). WIP-0 is merged: #756 (flag `OMNI_INTAKE_LEAD=0|owner`, default 0, and the deterministic meter). The queue below follows the conversational plan of 2026-12-14, which is kept in this PR as `docs/audit/v2-plans/PLAN_V2.md` (decisions D1 to D12 at `PLAN_V2.md:267-278`); its owner decisions are open.

| id | change (from the plan) | tests and acceptance | gate |
|---|---|---|---|
| E1 | "don't build X" and "we won't need X" count as negation (`intake/contract.py:143-150`, `intake/interpreter.py:114-118`) | the meter's `excluded_in_spec` and the identity-when-off harness; flag off identical to main | `[OWNER]` approval to start; `[M]` |
| E2 | what was decided stays decided (declined items reach the requirements contract) | `re_asked_settled` falls to zero on the real restaurant brief | `[OWNER]` `[M]` |
| E3 | read the answer in the format asked | harness cases | `[OWNER]` `[M]` |
| E4 | never repeat the same block (`conversation/supervisor.py:2052-2064`) | `repeated_block` metric | `[OWNER]` `[M]` |
| E5 | a complete brief reaches summary and price without questions; an explicit sentence in the brief counts as the answer to a sensitive question (plan decision D1) | pilates brief reaches the summary with zero extra questions | `[OWNER]` (D1) `[PRICING]` if the quote changes (plan D8) `[SPEND]` for the paid rehearsal (the plan caps it at 6 runs of 0.50 USD) |
| E6 | the second part of the plan (deep understanding, files and images, change impact) | per the plan | `[OWNER]` per item; any item that lets the spec checker block a gate (`PLAN_V2.md` D6) is also `[APPROVAL-FLOW]` (decision 14) |

### Stage F: development and design teams

Goal: the team is composed from the brief (directive section 8), design is original and measured (sections 12 and 30), code meets the enterprise quality bar (section 13). **Exit:** two different briefs produce two different executed rosters recorded in the evidence, and a blind comparison of designs exists.

| id | code | change | component | depends on | tests and acceptance | evidence | gate |
|---|---|---|---|---|---|---|---|
| F1 | `planning/architect.py:162-200` (`responsible_agent`, `agent_requirements`), `agent_team.py`, `worker_tasks.py:2184-2190` | compose the team from the plan and run it (today a fixed trio plus owner-only crews) | `chief_architect`, `executive_orchestrator` | C3 | restaurant site versus game: different executed agents recorded; no extra model call where one suffices (directive 14) | evidence of both builds | `[SPEND]` `[M]` |
| F2 | #750 (reviewer with screenshots), #749 (blind test) | finish and merge #750; run #749 under its cap | `ux_ui_design_agent` | D1 | review at the exact head SHA; blind test results stored with their conditions | PR, run, stored results | `[SPEND]` (the owner approved a 12 USD cap in chat; the dispatch needs a separate approval after the auto-stop is reviewed) `[M]` |
| F3 | `design_system.py` (not connected), `g_apple`, `site_content/design_brief.py` | connect design tokens to the art director's contract; gate tokens in generated CSS | `ux_ui_design_agent` | D3 | two projects get different tokens; a missing token fails a gate | build evidence | `[M]` |
| F4 | `quality_gate.py` (static, builder's own files), click flow, app states | raise the code-quality bar to directive 13: dead buttons, dummy data shown as real, structure, tests, docs; each rule measured on the proof builds before it blocks | `qa_agent`, `quality_gate_agent` | D3 | a seeded dead button fails a gate; mutation removes the rule | CI; builds | `[M]` |
| F5 | routes B and G repair logic (not audited), crew for all accounts | audit route B and G repairers; give the crew to customers after proof | `repair_agent` | D3 | parity of gates across routes | audit file, builds | `[PRICING]` `[SPEND]` `[OWNER]` |

### Stage G: repair engine and independent verification

**Exit:** a build is verified by a process and model family that did not write it, the verifier's identity is recorded, and no failed fix is repeated.

| id | code | change | component | depends on | tests and acceptance | evidence | gate |
|---|---|---|---|---|---|---|---|
| G1 | `autonomous_core.py:584-769`, `error_taxonomy.py`, `repair_loop.py`, `agentic_repair.py:238-249` | connect classification and root-cause recording; add the "the check is wrong" channel; strategy memory across rounds; model rotation beyond one step (`stage_routing.py:77`); platform-written acceptance tests from the approved spec so the builder's own tests do not decide alone | `repair_agent` | D2 | the A26 case, a model-written wrong test, ends in a corrected test or a named stop, never six identical rounds; no weakening of a check; mutation per behaviour | `repair_trace` of builds | `[SPEND]` `[M]` |
| G2 | `stage_routing.py:25-27,105`; `product_review.py`; `worker_tasks.py:1765-1769` | the final verifier uses a different model family and a separate process, and its identity is stored (directive 39) | `quality_gate_agent` (the verifier named by the registry) | B6 | the author cannot be the verifier (mutation); the verifier's verdict is in the evidence | build evidence | `[SPEND]` `[M]` |
| G3 | `skill_units/gate.py:57-85` | promote calibrating gates one by one when their builds exist | `qa_agent` | D3 | each promotion cites three builds | builds | `[M]` |
| G4 | `agent_os/meta.py:69` | read the regression floor from main, not from the branch (CLAUDE.md section 4) | `regression_guardian` | none | mutation: lower the floor on the branch and the check fails | CI | `[M]` |
| G5 | the five tests of BP14 | replace the permissive doubles with the real boundary, or write why not | `qa_agent` | none | real `_run` and `validate_command` in each | CI | `[M]` |
| G6 | `build_checkpoint.py`, `maintenance.py:218-290` | prove resume after a worker restart on a real build; check duplicate versions and assets | `sre_reliability_agent` | D1 | the crash drill ends in one version and one set of assets | drill run, evidence | `[SPEND]` |

### Stage H: missing skills and professional tools

**Exit:** a skill is chosen per task, runs, is tested positively and negatively, and its effect is recorded; each tool named in directive section 7 is runnable by the agent defined for it, or listed as absent.

| id | code | change | component | depends on | tests and acceptance | evidence | gate |
|---|---|---|---|---|---|---|---|
| H1 | `skills_runtime.py`, `skill_effect.py`, route builders | dynamic skill choice and composition; inject by route (library builder, crew, game); per-skill contract and tests; `FINDING_CLEARED` measured | `platform_capability_auditor` | B5, D3 | a skill executed on a real build changes a finding; guidance-only skills labelled as such | `skills_effect` of builds | `[M]` |
| H2 | `agentic_repair.py:21-22`, `autonomous_agents.py` | read and search tools for the generator and the crew; the repairer runs a test inside its loop | `coding_agent` | G1 | a repair uses a test result in one round | evidence | `[M]` |
| H3 | `dependency_policy.py:41-42` | approved dependency install policy (today nothing installs) | `security_agent` | none | only allowlisted packages install; sandbox network rules kept | tests | `[OWNER]` (it widens what customer code may run) `[M]` |
| H4 | generated-app database tests; `tests/test_tenant_isolation_pg.py` | database tests for generated products; tenant isolation | `qa_agent` | D3 | CRUD and isolation asserted by a generated plan | builds | `[M]` |
| H5 | `security_testing.py:22-41`, repair prompts | add injection, XSS and dependency scanning; defend repair prompts against injected sandbox output (`tools_models.md` section 34, output channel) | `security_agent` | none | seeded vulnerable app fails; mutation | CI, builds | `[M]` |
| H6 | `vision_models.py`, `design_review.py` | vision critic available beyond the owner, recorded when it did not run (today fail-open) | `ux_ui_design_agent` | F2 | a skipped critic is visible in the evidence | build evidence | `[PRICING]` `[SPEND]` |
| H7 | new knowledge sources, directive section 26 | versioned, sourced, updatable knowledge libraries per domain, retrievable per task | `requirements_agent` and the owning agents | B5 | each source has version, origin, scope, update path | CI | `[M]` |

### Stage I: media, games, integrations and permissions

**Exit:** each capability the platform advertises works, or is not shown (directive section 38: no download, install or publish ability that does not work).

| id | change | evidence of today's state | gate |
|---|---|---|---|
| I1 | image editing, background removal, character consistency (L0: capability keys only) | `tools_models.md` rows 14a, 15a, 16 | `[PROVIDER]` `[SPEND]` `[OWNER]` |
| I2 | animation, video, voice, music (`PRODUCTION_PROVIDERS = ()`) | rows 17a, 18a, 19a, 19b | `[PROVIDER]` `[SPEND]` `[OWNER]` |
| I3 | games: PWA install (row 24a L0), save and progression, multiplayer (roles at L0), synthesized sound, provider art (`OMNI_GAME_ART`) | `roles.md`; `20-sound.js` | `[SPEND]` `[OWNER]` |
| I4 | integrations: payment, e-mail, connectors, OAuth (`integration_agent` L1; 11 skills at L0) | `agents.md`, `skills_section9_and_runtime.md` | `[OWNER]` (external accounts, credentials) `[PROVIDER]` |
| I5 | permissions and identity for generated apps (sign-in, roles, tenant isolation) | C5, H4 | `[M]` |
| I6 | handover and delivery: handover guide (`customer_success_handover` L0), source-code viewer (L0), restore and promote UI, customer-project backup and restore (the registry names it; nothing restores a project, `skills_agent_os_427.md`) | `build_chain.md` s9 | `[M]` `[SCHEMA]` if new tables |
| I7 | mobile target and automation (`scheduler_operator`, QStash not configured) | `skill.target.android.*` L0 | `[OWNER]` `[PROVIDER]` |

### Stage J: measurement, benchmark and optimisation

**Exit:** the claims of the platform are backed by the chain of directive section 40 (requirement, code, agent, skill, tool, test, SHA, deployment, activation, product, evidence).

| id | change | code today | gate |
|---|---|---|---|
| J1 | the 100-point benchmark engine (directive 18) on independent signals; a critical failure disqualifies | `quality_gate.py` (static, builder's own files, L6 as a gate), `benchmark_suite.py` (catalogue, L1) | `[M]` |
| J2 | model scoreboard by (model, role) from real builds and a rule from it to station order (directive 14) | `task_attempts` written and unread; catalog quality is hand-typed | `[PROD-READ]` `[M]` |
| J3 | comparison against ChatGPT, Claude, Lovable, Bolt, Replit under documented conditions; no claim before proof (directive 19) | none | `[SPEND]` (budget approval) |
| J4 | controlled learning: proposals from `skill_effect`, `failure_taxonomy`, `build_incidents`; every change tested against the previous version (directive 20, 36) | records exist, nothing reads them | `[M]` |
| J5 | Enterprise Control Center on real data (directive 16) | `owner_costs.py`, `diagnostics_app.py`, `economics_report.py`, `system_map.py` have no UI consumer | `[M]` |
| J6 | cost truth: reconcile `ai_cost` with provider invoices | `economics_report.py:15,106` BLOCKED until a billing export exists | `[OWNER]` (billing exports) |
| J7 | optimisation (directive 35): cache, incremental builds, parallel independent tasks, token use | none measured | `[PRICING]` if prices change |
| J8 | controlled experiment lab (directive 37) | `image_bakeoff.py`, `intake/benchmark.py` | `[SPEND]` |

### Owner decisions (the exact decision, per directive section 24)

| # | decision needed | blocks | note |
|---|---|---|---|
| 1 | Approve one read-only production query: count of runs per agent key for 30 days (no customer text) and the named keys of `bld_590d9bc2`'s evidence | B11, B2(c), J2, every L6 claim beyond one build | the query text is shown before it runs |
| 2 | Run the pilates proof build from the phone once the worker runs `e1808a09` or later | D1 onward | the existing bounds apply (25 USD, 400 calls); `inbox/016` says no per-build limit that stops a legitimate build |
| 3 | Public egress for preview containers: allow, deny or allow with limits | S1 | product decision: outbound-delivery contracts versus abuse and metadata exposure |
| 4 | Order: stage D proof first with small safe fixes in parallel (this document's proposal), or stage B first as section 21 lists | everything after | see the paragraph below |
| 5 | Enable owner-only features for all accounts, one at a time (design crew, stage plan, agentic repair, design critic, games) | section 5 item 7, F5, H6 | each adds model spend per build, so `[PRICING]` and `[SPEND]` |
| 6 | Approve retiring the duplicate registries after the new source works | B12 | nothing is deleted before then |
| 7 | Start stage E (intent understanding) and answer the plan's open decisions | E1 to E6 | decision D1 blocks E5 |
| 8 | Domain, sites project and read-only role for publishing | C6 | external account control |
| 9 | Providers for media editing, video, voice, music; payment and e-mail integrations | I1 to I4 | `[PROVIDER]` |
| 10 | Dispatch of the blind design test after its auto-stop is reviewed | F2 | cap approved in chat, dispatch not |
| 11 | Budget for competitor comparison | J3 | |
| 12 | Billing exports from providers | J6 | |

| 13 | **Conditional:** any schema or data migration (`[SCHEMA]`: B4 if it needs a new column on `agent_tasks`, I6 if it adds tables). AGENTS.md: CEO approval is mandatory | B4 column, I6 | none is needed by stages B to D as planned; the decision is raised only if one becomes necessary, and the item waits until then |
| 14 | **Conditional:** a change to the client approval flow (`[APPROVAL-FLOW]`: `PLAN_V2.md` D6, the spec checker may block a gate when a plan drops an exclusion or a requirement, WIP-10). AGENTS.md: CEO approval is mandatory | E-stage items that touch D6 | covered only by the blanket decision 7 until named here |

Decisions 13 and 14 are listed so the table is complete; nothing here asks for them now.

**Proposal on order.** Section 21 puts the unification (B) before the connection (C) and the proof (D), and its closing paragraph says the immediate priority is a real end-to-end build with the existing parts and not to delay it for new infrastructure. Both can hold: the proof build (D1) waits only for the owner and the worker deployment, so while it waits the queue runs the independent small items (B1, B3 for the three fail-open flags, S2, S3; B9 is already done by #759), then B2 and the rest of B, then C and D2 onward, with no item that changes a build's behaviour before D1 has produced evidence. This is a proposal, not a decision (owner decision 4).

---

## 8. What is not verified, and why

Rules used: "not verified" means no evidence was read or run; "inferred" means deduced from code or defaults; any number without a source is labelled "estimate". **This document contains no estimate of time or cost**: none was given because none has a source. Numbers are quoted from the audit files or the preview review, and the few computed here are marked "computed here".

### 8.1 Not run and not queried, by the rules of the audit

- **No test was run.** "T yes" in the audit means a test file exists and CI collects it. The CI facts on `618c0b8c` (required jobs `test` run 49304169827 and `validate` run 49304169849 green; negative-control shards and `pg` green; `checks` and `hygiene` red, cause not opened) are the main session's facts given to the auditors, not re-read from GitHub by them. Whether the Docker and Chromium boundary tests really execute in CI, and whether they are skipped, was not read (`tools_models.md`).
- **No production query.** Therefore level 6 is documented for few rows, and "V unknown" means "needs a read-only production query", not "failed". Not read: `agent_tasks`, `agent_runs`, `skill_execution`, `skills_effect` of any build (including `bld_590d9bc2`), `task_attempts`, `provider_health`, `intake_reservations`, the generated `tests/test_app.py` and the `repair_trace` of `bld_590d9bc2`. The explanation of the six repeated rounds (BP1) is therefore derived from code and the main session's facts; the statement that "the discards had different failure sets" is an inference.
- **Deployed configuration is unreadable:** `WORKER_ENV`, `WORKER_ENV_OVERRIDES`, the Vercel environment. Every "enabled" resting on a code default assumes no override. The deploy log that prints the knobs (`write-env.sh:170-171`, run 49337679256) was not fetched. `OMNI_FOUNDER_ACCOUNT_IDS` could widen the founder treatment by configuration and its deployed value is unknown.
- **Host facts are not in the repository:** Docker daemon settings (`icc`, `userns-remap`, log driver, TCP socket), live firewall rules, the cloud and its metadata settings, disk layout, Caddy admin binding. The review ran no live Docker. **F2 to F6 of BP9 are inferred from the repository and Docker defaults; F1 was demonstrated locally with two servers** (before the fix of #757).
- **Whether the worker runs main after `e1808a09`** (and so whether #755 is active for the owner) was not verified here.

### 8.2 How much of the audit was independently re-checked

| file | what the verifier covered | what remains an author's claim |
|---|---|---|
| `agents.md`, `roles.md` | 99 of 115 rows re-checked: 60 verified, 39 corrected (agents 32 verified, 21 corrected, 1 not re-checked; roles 28, 18, 15) | 16 rows marked `[not re-checked]` |
| `skills_section9_and_runtime.md` | refutation pass on 77 rows (not all of 262 ids) | about 80 grouped level-0 rows were not read file by file; 16 grouped `skills_registry` rows at level 0 unconfirmed, three of which the verifier found wrong and corrected |
| `skills_agent_os_427.md` | refutation pass on 152 of 427 rows: 105 verified, 47 corrected | the other rows carry no mark |
| `tools_models.md` | a sample | about 80 of 134 rows carry no verifier mark |
| `flags.md` | a sample | 240 of 297 rows carry no mark; the two halves were levelled by different authors and are not fully consistent |
| `build_chain.md` | the verifier log | chain rows 1, 2, 3, 5, 10, 11, 12, 14, 15, 18 and the mechanism rows not in the log carry no mark |

Other reservations: A2 and A3 say the work was wound down before a second pass; A2 counted 22 typed run ids and checked them through the Actions API (all exist; 17 green on the cited commit), but evidence that is not a run id (the founder builds, a preview URL, a `STATUS.md` sentence) cannot be checked that way. A1 did not read PRs #749 to #756; they are now partly merged (section 2).

### 8.3 Inconsistencies between the sources that this document did not resolve

- The run id `49354566446` is cited as the red `checks` run (A1 summary) and as the failing scheduled `postdeploy-checks` (A2, `skills_agent_os_427.md`). One of them is wrong or the run is shared; B1 opens it.
- `flags.md` levels: the first half keeps a tested flag whose feature is off at level 3, the second half puts tested code that is on the deployed worker at level 4. The totals in section 3.1 are the audit's closing totals, recomputed by the audit's session, not recounted row by row. The A3 summary line for flags omits the single level-0 flag; the table in section 3.1 follows `flags.md`.
- The audit said "docker.sock and all secrets" are reachable from a preview; the review found this does not follow from the repository (BP9). A row of `build_chain.md` first described visual QA as shadow by default; the verifier corrected it (five rules block when `OMNI_VISUAL_QA_ENFORCE` is unset).

### 8.4 What this synthesis itself did not do

- It did not re-audit the rows changed by #751, #752, #755, #756, #757 (images, repair loop, game route, intake meter, acceptance client).
- It read the three summaries, the closing and summary sections of each raw file, and the rows needed for the tables; it did not read every one of the roughly 1300 audit rows. The department tables copy fields from the audit rows with a script; text is cut at a fixed length (marked with an ellipsis) where a row's reason is long, so the raw file is the full evidence.
- It re-checked only three facts itself (the `logging` import by AST on `f6aa9cff`, since fixed on main by #759, the commit list of main, the list of open pull requests) and read `OMNI_BUILD_RESCUE` in `write-env.sh`.
- Material outside the repository, used for orientation and named where used: the directive text (session notes) and the preview-boundary review. The conversational-intelligence plan of 2026-12-14 is in this PR as `docs/audit/v2-plans/PLAN_V2.md`, with `brief_v2.md` (the prompt given to the mapping agents, not the owner's directive) and `AGENTS_LIST_HE.md`. The directive's section numbers are the only link back; the directive itself should be committed by the owner or the governance owner if it is meant to be referenced by number (nothing was written to `inbox/`).
- **No independent review.** The owner cancelled it (OWNERS.md rule 1). The author's own check is stated in the pull request.

---

## 9. מה עוד פתוח (what is still open)

1. **The proof build.** Nothing in this document shows #755 working in a real build. It needs the owner's run after the worker deployment is confirmed (D1).
2. **Owner decisions 1 to 12** of section 7, in particular the production read (1), the preview egress policy (3) and the order (4).
3. **Open findings of the preview review:** F2 (network policy, waits for decision 3), F3 (disk), F4 (backup symlink and FIFO), F5, F6.
4. **Open defects:** BP5 (fail-open flags, with the risk that a raising reader stops the worker on an odd deployed value), BP4 (stale matrix), BP10 (red or stale critical paths, run-id ambiguity).
5. **Nothing was fixed by this pull request.** It adds documents only.
6. **Production and deployment state** of the worker and of Vercel after the audit SHA is unknown to this document.
7. **Draft pull requests of other agents** (#749, #750 and others) are not touched and not judged here.
8. **This pull request:** draft, status HOLD; CI on its exact head SHA has not yet been read at the time of writing; no merge, no ready mark.
