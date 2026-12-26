# מפת האמת של סוכנים וסקילים — מיפוי והצעת תכנון (V10, סעיפים 5-6)

סטטוס: **HOLD**. מסמך מיפוי והצעה בלבד. לא שונה קוד מוצר, לא נגענו בכסף, בתמחור, בסכמה, בספק או ב-Neon.
נכתב על main `ea93f5983a71fcfe42c598a0fbadf0cdf662e49c` (2026-12-19). כל מספר כאן נספר מהקוד בהרצה (פקודות בסעיף 1), לא מתוך מסמך ולא מתוך פרומפט (AGENTS.md חוקים 3 ו-4).

## 0. מה לא היה בידי (נאמר בגלוי)

- **הטקסט של סעיף 6 לא נמצא במאגר** (`parked/INDEX.md`: "הרשימה המילולית ... לא קיימת במאגר"). הוא התקבל מהמתזמר בהודעה בשיחה, כנתון ולא כקובץ במאגר, ולכן סעיף 4.4 ממפה מולו. **המספרים שבטקסט של V10 (למשל 77 לא ממומשים) הם מהביקורת החיצונית ולא אומתו כאן.** המספרים של המסמך הזה נספרו מהקוד, והם עשויים להיות שונים.
- **לא נקראו נתוני ייצור** (`build_jobs`, `agent_tasks`, `evidence_json`). לכן לשאלה "האם סקיל השפיע על תוצר שנמסר" אין כאן תשובה מבנייה אמיתית. נאמר "לא נבדק" ולא "כן".
- לא הורצה חבילת הבדיקות (משימת מסמכים בלבד, CLAUDE.md סעיף 2 כלל 8).

## 1. המספרים בפועל

הספירה: `python3` מול המודולים, מ-root של המאגר (`sys.path.insert(0,'.')`).

| רשימה | קובץ | נספר | מה שנאמר במשימה | הערה |
|---|---|---|---|---|
| סוכנים (Agent OS) | `omni_prod/agent_os/agents.py` (`AGENTS`) | **54** | 54 | תואם. 40 מהם עם `implementation_location`, 14 בלי |
| תפקידים (קטלוג) | `omni_prod/agent_catalog.py` (`CATALOG`) | **61** | 61 | תואם. 8 משפחות |
| סוכנים (MASTER) | `omni_prod/agents_registry.py` → `MASTER_AGENTS_REGISTRY.json` | **27** | לא צוין | רישום שלישי לסוכנים. 11 PARTIAL, 16 NOT_IMPLEMENTED |
| סקילים (קטלוג §9) | `omni_prod/skill_catalog.py` (`CATALOG`) | **137** | 137 | תואם. 97 EXECUTABLE, 32 VALIDATOR, 5 INSTRUCTION, 3 WORKFLOW |
| סקילים (Agent OS) | `omni_prod/agent_os/skills.py` (`SKILLS`) | **427** | לא צוין | **ה-137 אינם ה-427.** 155 מהם עם מימוש |
| סקילים (MASTER) | `omni_prod/skills_registry.py` → `MASTER_SKILLS_REGISTRY.json` | **104** | לא צוין | 19 PARTIAL, 85 NOT_IMPLEMENTED |
| סקילי פרומפט בזמן ריצה | `omni_prod/skills_runtime.py` (`WEB_SKILLS`) | **20** | לא צוין | 7 עם בדיקה סטטית, 13 בלי (הנחיה בלבד) |
| יחידות סקיל בקוד | `omni_prod/skill_units/` | **31** יחידות | לא צוין | שערים: G4×6, G3×5, G6×5, HE×3, G11×3, G5×3, G10×2, G1, BRAND, PRO, SHARE |
| מרשם שערים/קודי כשל | `skills/REGISTRY.md` (+`scripts/skills_registry.py`) | **110** שורות בנוי, **49** יעד (11 בלי שער) | לא צוין | רשימה רביעית-חמישית של "סקילים" |

תוצאה ראשונה: **לא ארבעה רישומי סקילים אלא שישה** (קטלוג §9, Agent OS, MASTER, runtime, יחידות, מרשם שערים), ו**שלושה רישומי סוכנים** (Agent OS, קטלוג תפקידים, MASTER). זה מה ש-AGENTS.md חוק 9 מתאר, פלוס שניים שהחוק לא מונה (`skills_runtime`, `skills/REGISTRY.md`).

התפלגות סטטוסים לפי הקוד (לא ביד):
- Agent OS סוכנים (54): IMPLEMENTED 30, UNIT_TESTED 8, REAL_SERVER_VERIFIED 1, BLOCKED 4, NOT_IMPLEMENTED 11, INTEGRATION_TESTED 0, LIVE 0. (`AGENT_OS_REGISTRY.json` summary)
- Agent OS סקילים (427): NOT_IMPLEMENTED 264, IMPLEMENTED 97, UNIT_TESTED 32, INTEGRATION_TESTED 6, REAL_SERVER_VERIFIED 19, BLOCKED 9. מתוכם 41 משחקי 2D, כולם NOT_IMPLEMENTED.
- קטלוג תפקידים (61): STALE 16, CONNECTED 3, DEFINED 42. קטלוג סקילים (137): VERIFIED 5, STALE 31, TESTED 17, IMPLEMENTED 7, NOT_IMPLEMENTED 77. (`docs/AGENT_SKILL_STATUS.md`, תואם את שורת הסיכום שבו)

## 2. טבלת הבדלים בין הרישומים

### 2.1 סוכנים

| מימד | Agent OS (`agent_os/agents.py`) | קטלוג (`agent_catalog.py`) | MASTER (`agents_registry.py`) |
|---|---|---|---|
| מה זה | חוזה סוכן מלא (`AgentContract`, 36 שדות) | תפקיד עסקי: מפתח, משפחה, אחריות, סקילים כטקסט חופשי, קריטריון קבלה | הגדרה קלה לסוכן (17 שדות) עם סטטוס |
| גודל | 54 | 61 | 27 |
| מפתח | `executive_orchestrator`, `qa_agent` | `request_interpreter`, `qa_verifier` | `agent.chief_orchestrator`, `agent.qa` |
| קישור לרישום אחר | **אין** | `registry_key` → מפתח MASTER, ב-**26 מ-61** תפקידים (18 מפתחות שונים); 35 בלי | אין |
| סטטוס | מחושב (`audit.py`): 7 מצבים | מחושב (`registry_audit.py`): DEFINED/CONNECTED/TESTED/IMPLEMENTED/STALE/VERIFIED/BLOCKED | **כתוב ביד** (PARTIAL/NOT_IMPLEMENTED); AGENTS.md חוק 2: 11 PARTIAL ביד |
| ראיות | `Evidence` מצורפת לחוזה | `runtime_bindings.py` (`Binding`, 19 תפקידים) | אין |
| מי קורא | `audit.py`, `departments`, `system_map` | `registry_audit.py`, בדיקות | `product_architect.py`, `truth_lock.py`, `registry_audit.py`, `tests/test_m495_*` |
| קובץ נגזר | `AGENT_OS_REGISTRY.json`, `TRUTH_MATRIX.json` | `docs/AGENT_SKILL_STATUS.md` | `MASTER_AGENTS_REGISTRY.json` |

חפיפת מפתחות ישירה: **2 בלבד** בין Agent OS לקטלוג (`release_agent`, `repair_agent`), ו-**0** בין Agent OS ל-MASTER. כלומר אין מזהה משותף. חפיפה לפי קוד (אותו `module:symbol` ב-`runtime_bindings` וב-`implementation_location`) נמצאה ל-**15 מתוך 19 תפקידים עם Binding**; ארבעה בלי התאמה (`capability_resolver`, `repository_maintainer`, `registry_auditor`, `provider_evaluator`). הדוגמאות הבולטות: `frontend_developer` ו-`backend_developer` נקשרים לארבעה סוכני Agent OS כל אחד; `security_reviewer` נקשר גם ל-`release_agent`. **הקשר הוא רב-לרב ואי אפשר לגזור מפתח יחיד מהשמות.**

מילון שמות לא יציב: קטלוג `qa_verifier` / Agent OS `qa_agent` / MASTER `agent.qa` הם כנראה אותה אחריות, אך זה ניחוש לפי שם. הקוד לא קובע זאת ולכן המסמך לא קובע.

### 2.2 סקילים

| מימד | קטלוג §9 | Agent OS | MASTER | `skills_runtime` | `skill_units` + `skills/REGISTRY.md` |
|---|---|---|---|---|---|
| גודל | 137 | 427 | 104 | 20 | 31 יחידות / 110 קודי כשל / 49 יעד |
| מפתח | `intent.parse` | `intent_classification` | `skill.software.build` | `skill.visual_design` | `skill.a11y.alt_text` / `struct.html_valid` |
| שדה סוג | `kind`: EXECUTABLE/VALIDATOR/INSTRUCTION/WORKFLOW | `category` (33 קטגוריות) | `supported_targets`, `product_families` | `static_checks`, `roles` | `gate` + `failureCode` |
| הנחיה לדגם | לא | `purpose` בלבד | `description` | **כן**, `guidance` מלא | לא |
| בדיקה סטטית שרצה בבנייה | לא | לא | לא | 7 מ-20 | **כן** (G3, G6 חוסמים; G4 מזהיר, לפי `gate.py`) |
| סטטוס | מחושב | מחושב | ביד | נגזר מ-`skill_effect` רק מבנייה שמורה | נגזר מהקוד (`scripts/skills_registry.py`) |
| חפיפת מפתחות עם רשימה אחרת | **0** מול Agent OS ו-MASTER | **0** | **0** | — | — |
| חפיפת מימוש (`module:symbol`) | 41 מ-60 סקילים עם מימוש חולקים מיקום עם Agent OS | — | — | — | — |

77 מתוך 137 בקטלוג הם בלי מימוש בכלל. 13 מ-20 סקילי ה-runtime הם הנחיה בלבד (`static_checks=()`): `request_fidelity`, `ui_states`, `spec_precision`, `acceptance_plan`, `test_design`, `repair_method`, `api_design`, `data_model`, `error_resilience`, `performance_basics`, `landing_conversion`, `game_2d`, `code_structure`.

### 2.3 אוצר מילים של סטטוסים (ארבעה, לא שניים)

Agent OS: 7 מצבים (`NOT_IMPLEMENTED … LIVE, BLOCKED`). קטלוג: `DEFINED/CONNECTED/TESTED/IMPLEMENTED/STALE/VERIFIED/BLOCKED`. MASTER: `PARTIAL/NOT_IMPLEMENTED` (ועוד `CapabilityStatus`). `skill_effect`: `NOT_RUN/GUIDANCE_ONLY/CHECKS_RAN_CLEAN/FINDING_CLEARED/FINDING_OPEN`. `omni_prod/system_map.py` כבר ממפה את הראשונים לשישה מצבי התוכנית, והמיפוי **אינו מכסה** את הרביעי.

## 3. הצעה: מקור אמת אחד, בהרחבת הקיים (חוק 9)

**עיקרון:** לא נוצר רישום רביעי. `agent_os` (החוזה העשיר ביותר, עם ראיות ו-`audit.py`) הופך להיות המקור, והאחרים הופכים לשדות או לקריאות נגזרות ממנו.

### 3.1 חמש ישויות נפרדות

| ישות | מה זה | איפה גרה היום | המלצה |
|---|---|---|---|
| **תפקיד** (Role) | אחריות עסקית, מה הלקוח מצפה לו | `agent_catalog.py` (61) | נשאר כטקסט מוצר. מקבל `agent_keys: tuple` מפורש → סוכני Agent OS שממלאים אותו. זה היחס רב-לרב שהקוד מראה |
| **סוכן** (Agent) | יחידת הרצה עם חוזה, מאמת וראיות | `agent_os/agents.py` (54) | **מקור האמת.** מפתח `agent_key` הוא המזהה |
| **סקיל** (Skill) | יכולת שסוכן מפעיל, עם שער/בדיקה או הנחיה | 6 רשימות | **מקור האמת:** `agent_os/skills.py` (`SkillContract`). מוסיפים שדה `runtime_form`: `gate_unit` / `prompt_guidance` / `code` / `workflow`, ו-`aliases` למפתחות הישנים |
| **כלי** (Tool) | דבר שהסוכן קורא לו (sandbox, router, DB) | מחרוזות חופשיות ב-`allowed_tools` | אוצר מילים סגור אחד ב-`contracts.py`, ובדיקה שכל `allowed_tools` נמצא בו. לא רישום חדש |
| **מודל/ספק** | מה שמריץ הנחיה | `PROVIDER_MATRIX.json`, `omni_prod/intelligence` | לא נוגעים. הסקיל מפנה לפי מפתח בלבד (`providers` כבר קיים ב-`SkillContract`) |

### 3.2 איך הרישומים הקיימים נקלטים, לא נמחקים

1. **טבלת צליבה נגזרת** (לא ביד): `{kind, key, aliases}` שנבנית מהקוד, כמו `system_map.py`. כל מפתח ב-`agent_catalog`/`skill_catalog`/MASTER/`skills_runtime`/יחידות שאין לו שורה בצליבה, נכשל בבדיקה. כך נסגרת הבעיה של "0 חפיפת מפתחות" בלי לשנות שמות.
2. **MASTER (`agents_registry`, `skills_registry`)**: קוראים אותו רק דרך הצליבה. הסטטוסים הכתובים ביד (11 סוכנים) מוחלפים בנגזרים מ-`audit.py` (בדיוק מה ש-AGENTS.md חוק 2 מבקש). מחיקה של הקבצים נשארת החלטה של הבעלים.
3. **`skills_runtime`**: מקבל `skill_key` של Agent OS. מה שכבר יש בו (`guidance`, `static_checks`) נשאר, וה-"CONNECTED" נגזר מ-`skill_effect` ולא מ-`vstatus or CONNECTED` (AGENTS.md חוק 4).
4. **`skill_units` ו-`skills/REGISTRY.md`**: כבר נגזרים מהקוד. נקשרים כ-`runtime_form=gate_unit` לשורת סקיל ב-Agent OS.
5. **מילון סטטוסים אחד**: להרחיב את `system_map.py` כך שיכסה גם את אוצר המילים של `skill_effect`, ולא להוסיף רביעי.

### 3.3 מה לא להציע

- לא ממזגים את 427 ו-137 מעל השמות. אין מזהה משותף, והחפיפה לפי מימוש חלקית (41 מ-60).
- לא מוסיפים קובץ רישום חדש. הצליבה היא פלט נגזר שנבדק, לא מקור.
- שינוי סכמה או נתיב נתונים בייצור: **לא** חלק מההצעה, ודורש הבעלים.

### 3.4 שלבים מוצעים (להחלטה, ולא בוצעו)

| שלב | תוכן | סיכון |
|---|---|---|
| A | טבלת צליבה נגזרת + בדיקה שנכשלת על מפתח יתום (אין שינוי התנהגות) | נמוך |
| B | `runtime_form` ו-`aliases` ב-`SkillContract`; `agent_keys` ב-`AgentRole` | בינוני: נוגע בחוזים ובבדיקות `test_agent_os` |
| C | MASTER קורא דרך הצליבה; מסירים סטטוסים ידניים | בינוני: `product_architect` ו-`truth_lock` קוראים אותו |
| D | `applied_skills()` מדווח רק מה שרץ (חוק 4) | נוגע בנתיב בנייה: דורש מדידה לפני ואחרי |

## 4. סקילים מול הרשימות הקיימות, ומול סעיף 6 (4.4)

הסיווג למטה הוא מהקוד בלבד. "קיים" פירושו: יש בדיקה שרצה בבנייה. "מוזכר רק בפרומפט" פירושו: יש `guidance` או `purpose` ואין בדיקה. "חסר" פירושו: אין מימוש. **אף שורה לא מסומנת מאומתת בגלל פרומפט.** האם סקיל שינה תוצר שנמסר: לא נבדק (אין גישה לבניות).

### 4.1 סקילי runtime (20)

| סקיל | בדיקות סטטיות | סיווג |
|---|---|---|
| `form_validation`, `data_integrity`, `visual_design`, `security_basics` | 1 כל אחד | קיים חלקית (בדיקה אחת) + הנחיה |
| `accessibility`, `copy_quality` | 2 כל אחד | קיים חלקית |
| `text_locale` | 4 | קיים חלקית |
| `request_fidelity`, `ui_states`, `spec_precision`, `acceptance_plan`, `test_design`, `repair_method`, `api_design`, `data_model`, `error_resilience`, `performance_basics`, `landing_conversion`, `game_2d`, `code_structure` | 0 | **מוזכר רק בפרומפט** |

### 4.2 יחידות שער (31) וקודי יעד (49)

- **קיים**: 31 יחידות בקוד (a11y×5, links×3, perf×6, rights×3, secrets×5, he×3, copy×2, blocks, brand, design.minimum, share). G3 ו-G6 חוסמים כברירת מחדל, G4 מזהיר (לפי תיעוד `gate.py`; לא הורצה בנייה).
- **חסר** (יעד ב-`skills/REGISTRY.md`, אין יחידה): `struct.*`(3), `asset.image_missing`, `link.*`(4), `truth.*`(7, **ל-7 מהם אין אפילו שער**), `meta.*`(3), `he.*`(5), `a11y.*`(5), `weight.*`(4), `perf.budget`, `run.*`(3), `sec.*`(3), `seo.*`(4, בלי שער), `l1.*`(2), `l2.*`(4).
- סך הכל 49 שורות יעד, 11 בלי שער קיים.

### 4.3 קטלוג §9 לפי התפלגות

| אזור | VERIFIED | STALE | TESTED | IMPLEMENTED | NOT_IMPL |
|---|---|---|---|---|---|
| design (10) | 0 | 0 | 0 | 5 | 5 |
| quality (9) | 1 | 6 | 0 | 0 | 2 |
| code (8) | 1 | 6 | 0 | 0 | 1 |
| delivery (9) | 1 | 2 | 1 | 0 | 5 |
| media/games/automation (12+10+8) | 0 | 0 | 0 | 0 | 30 |

(STALE = אומת בעבר והקוד השתנה מאז; אין לקרוא לזה מאומת.)


### 4.4 מול סעיף 6 של V10 (66 סקילים בחמש קבוצות)

מקור הרשימה: הודעת המתזמר, 2026-12-19. הרשימה אינה מגבלה על סוגי משחקים. חיפשתי לכל סקיל התאמה בשישה הרישומים ובקוד (חיפוש מילות מפתח, ולא קריאת כל מימוש). **התאמה לפי שם היא ניחוש**: הקוד לא קושר סקיל V10 לשורה. המפתחות הם בשפת הרישום; סטטוס `IMPLEMENTED` ב-Agent OS פירושו קוד שמיובא בלי ראיית בדיקה, לא "עובד".

מקרא: **ממומש** = יש קוד וגם בדיקה/שער שרץ בבנייה (לפי הקוד, לא הורצה בנייה). **רשום, מימוש בלי ראיה** = שורה ב-Agent OS בסטטוס IMPLEMENTED/UNIT_TESTED. **רשום, לא ממומש** = NOT_IMPLEMENTED. **הנחיה בלבד** = רק `skills_runtime`. **קוד לא רשום** = קוד קיים בנתיב שאין לו שורה ברישום. **חסר** = לא נמצא דבר.

| סקיל V10 | סיווג | התאמה שנמצאה |
|---|---|---|
| **הבנת מוצר** | | |
| Brief Analysis | רשום, מימוש בלי ראיה | `brief.summarize` (TESTED) |
| Intent Understanding | רשום, מימוש בלי ראיה | `intent_classification` (IMPLEMENTED); `intent.parse` (STALE) |
| Requirement Extraction | רשום, מימוש בלי ראיה | `requirement_extraction` (IMPLEMENTED); `requirements.extract` (STALE) |
| Requirement Traceability | רשום, מימוש בלי ראיה | `requirement_traceability_test` (IMPLEMENTED) |
| Constraint Recognition | רשום, מימוש בלי ראיה | `constraint_extraction` (IMPLEMENTED) |
| Domain Understanding | רשום, מימוש בלי ראיה | `domain.classify` (STALE; לפי הפער ברישום: מבוסס מילות מפתח, "משחק" נקרא לא נכון) |
| Acceptance Criteria Generation | רשום, מימוש בלי ראיה | `acceptance_criteria_generation` (IMPLEMENTED) |
| Context Management | רשום, לא ממומש | `context.select` (NOT_IMPLEMENTED) |
| Change Impact Analysis | **חסר** | לא נמצא |
| **פיתוח** | | |
| Architecture Planning | רשום, לא ממומש | 13 שורות `*_architecture` ב-Agent OS (frontend/backend/database/auth/integration/storage ...), חלקן NOT_IMPLEMENTED |
| Code Generation | רשום, מימוש בלי ראיה | `code.generate` (STALE) |
| Code Refactoring | רשום, לא ממומש | `safe_refactor` (NOT_IMPLEMENTED) |
| Dependency Analysis | רשום, מימוש בלי ראיה | `dependency_analysis` (IMPLEMENTED), `dependencies.close` (TESTED) |
| API Integration | רשום, מימוש בלי ראיה | `api_binding`, `api_endpoint_generation` (IMPLEMENTED); `api_connector_generation` ו-`api_key_connector` NOT_IMPLEMENTED |
| Database Design | רשום, מימוש בלי ראיה | `data_model_design`, `schema_generation` (IMPLEMENTED); `database_architecture` NOT_IMPLEMENTED; גיבוי: REAL_SERVER_VERIFIED |
| Authentication | רשום, לא ממומש | `auth_architecture`, `auth_ui` NOT_IMPLEMENTED; Google/Apple OAuth BLOCKED |
| Authorization | רשום, לא ממומש | `authorization_enforcement`, `authorization.verify` (NOT_IMPLEMENTED) |
| Error Handling | רשום, מימוש בלי ראיה | `server_error_handling`, `error_state_design` (IMPLEMENTED); `error_ui` ו-`frontend_error_boundary` NOT_IMPLEMENTED; `error_resilience` הנחיה בלבד |
| State Management | רשום, לא ממומש | `state_management`, `workflow_state` (NOT_IMPLEMENTED); `empty/loading/error_state_design` IMPLEMENTED; `ui_states` הנחיה בלבד |
| Data Validation | ממומש חלקית | `client_validation`, `request_validation` (IMPLEMENTED); `form_validation` ו-`data_integrity` ב-runtime עם בדיקה סטטית אחת כל אחד |
| Responsive Development | רשום, מימוש בלי ראיה | `responsive_layout` (IMPLEMENTED), `responsive_implementation` NOT_IMPLEMENTED, `responsive_test` INTEGRATION_TESTED |
| RTL Development | ממומש חלקית | `rtl_design/implementation/layout` (IMPLEMENTED); שער RTL בקוד (`rtl_verify`, קודי כשל ב-`skills/REGISTRY.md`) |
| Cross-Browser Compatibility | **חסר** | אין סקיל. נמצאו רק אזכורים בקבצי CSS ו-rendition, לא בדיקה |
| **עיצוב** | | |
| Visual Hierarchy | קוד לא רשום | `g_apple.reviewer.typography_layout` (מבקר דגם: היררכיה, גדלי טקסט, מרווח); אין שורה ברישום סקילים |
| Typography | רשום, מימוש בלי ראיה | `typography.select` (IMPLEMENTED); `g_apple.static` אוכף טוקנים |
| Color Theory | רשום, מימוש בלי ראיה | `palette.propose` (IMPLEMENTED) |
| Design Systems | רשום, מימוש בלי ראיה | `design_system_generation`, `design.tokens` (IMPLEMENTED) |
| Layout Composition | רשום, מימוש בלי ראיה | `responsive_layout`, `rtl_layout` (IMPLEMENTED); `mobile_layout`, `ltr_layout` NOT_IMPLEMENTED |
| Brand Identity | רשום, לא ממומש | `brand.profile`, `brand_consistency` (NOT_IMPLEMENTED); יחידה `skill.brand.name` (בדיקת שם); מבקר `brand_category` |
| Art Direction | **חסר** | לא נמצא סקיל בשם או במהות |
| Image Generation | רשום, חסום | `text_to_image` (BLOCKED); `image_quality_check` UNIT_TESTED; `PredictionImageProvider` מסומן בקטלוג "לא על נתיב הבנייה" (נכון ל-`AGENT_SKILL_STATUS.md`) |
| Image Editing | רשום, לא ממומש | `image_edit`, `image.edit` (NOT_IMPLEMENTED) |
| Icon Design | **חסר** | אין סקיל. נבדק רק איסור אימוג'י כאייקון ב-`g_apple.static` |
| Animation | רשום, לא ממומש | `animation_2d` (NOT_IMPLEMENTED) |
| Micro Interactions | **חסר** | אין התאמה בקוד |
| Mobile UX | רשום, מימוש בלי ראיה | `mobile_view_test`, `touch_target_test` (INTEGRATION_TESTED); `mobile_layout` NOT_IMPLEMENTED; בדיקת `CONTROL_UNDER_44` ב-`g_apple.render` |
| Accessibility | ממומש חלקית | 5 יחידות a11y ב-G3 (חוסם כברירת מחדל); `accessibility_design`, `accessibility.check` NOT_IMPLEMENTED; `skill.accessibility` ב-runtime עם 2 בדיקות |
| Hebrew Typography | רשום, מימוש בלי ראיה | `hebrew_localization` (IMPLEMENTED); 3 יחידות HE; יעד: `he.normalise`, `he.mixed_runs`, `he.numbers_dates_currency` |
| **משחקים** | | |
| Gameplay Design | רשום, לא ממומש | `gameplay_test` (NOT_IMPLEMENTED); `skill.game_2d` הנחיה בלבד |
| Physics | רשום, לא ממומש + קוד לא רשום | `physics_2d`, `physics.configure` NOT_IMPLEMENTED; קיים `omni_prod/game_free/physics.js` |
| Collision Detection | רשום, לא ממומש | `collision` (NOT_IMPLEMENTED) |
| AI Opponents | רשום, לא ממומש | `enemy_ai_2d` (NOT_IMPLEMENTED) |
| Character Animation | רשום, לא ממומש | `character_consistency` (NOT_IMPLEMENTED) |
| Sprite Animation | רשום, לא ממומש | `sprite_management` (NOT_IMPLEMENTED) |
| Virtual Joystick | קוד לא רשום | `game_free/probe.py` נכשל כשהבריף מבקש ג'ויסטיק והטלפון בלי בקרת תנועה (`missing_move_control`). אין שורה ברישום |
| Touch Controls | רשום, לא ממומש + קוד לא רשום | `touch_controls` NOT_IMPLEMENTED; הבדיקה למעלה |
| Level Design | רשום, לא ממומש | `level_system`, `levels.generate` (NOT_IMPLEMENTED) |
| Difficulty Balancing | רשום, לא ממומש | `difficulty_system` (NOT_IMPLEMENTED) |
| Game Progression | רשום, לא ממומש | `progression_system` (NOT_IMPLEMENTED); `game_free/save.js` קיים, לא נבדק |
| Scoring Systems | רשום, לא ממומש | `score_system` (NOT_IMPLEMENTED) |
| Game Economy | **חסר** | לא נמצא |
| Audio Integration | רשום, לא ממומש | `audio_game`, `audio_mix` (NOT_IMPLEMENTED); ב-MASTER: sfx/music/tts NOT_IMPLEMENTED |
| Game Performance | רשום, לא ממומש | `game.performance` (NOT_IMPLEMENTED) |
| Football/Fighting/Strategy/Racing/Puzzle | **חסר כסקילים** | אין מכניקה לפי ז'אנר ברישום. קיימים `game_free` ו-`game_kit` (כולל `rider.js`), לא רשומים כסקילים ולא נבדקה כאן יכולתם. נאמר: הרשימה אינה מגבלת סוגים |
| **בדיקות** | | |
| Functional Testing | רשום, מימוש בלי ראיה | `tests.run` (STALE), `behavioral_acceptance_test` (IMPLEMENTED) |
| Browser Automation | רשום, מימוש בלי ראיה | `browser_launch`, `browser_acceptance_test` (IMPLEMENTED); `browser.flow.verify` (STALE) |
| Visual Regression | רשום, לא ממומש | `visual.compare` (NOT_IMPLEMENTED) |
| Screenshot Analysis | רשום, לא ממומש + קוד לא רשום | `visual.inspect` NOT_IMPLEMENTED; קיים `omni_prod/visual_qa.py` ו-`g_apple.render` |
| Mutation Testing | **חסר כסקיל** | יש בקרות שליליות/מוטציות כנוהל CI (CLAUDE.md סעיף 3), לא סקיל בבנייה של המוצר |
| Security Testing | ממומש חלקית | `security.negative_test` (VERIFIED), 5 יחידות G6 (סודות); `security_header_check` NOT_IMPLEMENTED |
| Performance Profiling | רשום, לא ממומש | `frontend/backend/database_performance_test` (NOT_IMPLEMENTED); 6 יחידות G4 הן בדיקות סטטיות, לא פרופיילינג |
| API Testing | רשום, מימוש בלי ראיה | `api_test` (IMPLEMENTED), `api.behavior.verify` (STALE) |
| Mobile Testing | רשום, מימוש בלי ראיה | `mobile_view_test` (INTEGRATION_TESTED) |
| Root Cause Analysis | רשום, לא ממומש | `root_cause_analysis` (NOT_IMPLEMENTED); `skill.repair_method` הנחיה בלבד |
| Autonomous Repair | רשום, מימוש בלי ראיה | `repair_execution` (UNIT_TESTED), `repair.patch` (STALE); `repair_plan_generation`, `regression_after_repair` NOT_IMPLEMENTED |
| Production Smoke Testing | קוד לא רשום | `preview_smoke.py`, `runtime_load` (G8), נתיב `postdeploy-checks`; אין שורת סקיל בשם הזה |

**סיכום ספירה של הטבלה** (66 שורות, מהסיווג בטבלה ולא מהביקורת החיצונית): רשום, מימוש בלי ראיה 24; רשום, לא ממומש 23 (עוד 3 שגם יש להם קוד לא רשום); ממומש חלקית 4; קוד לא רשום 3; רשום וחסום 1; חסר לגמרי 6 (Change Impact Analysis, Cross-Browser, Art Direction, Icon Design, Micro Interactions, Game Economy) ועוד 2 חסרים כסקיל (ז'אנרים, Mutation Testing). **אף שורה לא "מאומתת" ברמת סקיל V10**: הסטטוסים הגבוהים שנמצאו הם `security.negative_test` ו-`repository.inspect` (VERIFIED בקטלוג) ו-`database_backup` (REAL_SERVER_VERIFIED ב-Agent OS), ואף אחד מהם אינו סקיל מהרשימה, מלבד Security Testing בחלקו.

**ממצא משני:** הרישומים **מצמצמים** את יכולות המשחקים (כל 41 סקילי 2D ב-Agent OS הם NOT_IMPLEMENTED) בזמן שבקוד קיימים `game_free` (בנייה, probe, physics.js, save.js) ו-`game_kit`. כלומר גם הפער ההפוך אמיתי: קוד שפועל ואינו נספר. לא נבדק כאן אם הם עובדים.

## 5. מה משפיע ישירות על איכות המוצר, ומה לממש ראשון

מסנן: האם הלקוח רואה את הכשל בתוצר? עוגן: הוראת הבעלים 2026-12-12 (`inbox/016`): "אנחנו לא מייצרים תוצאות גנריות... ברמה הכי גבוהה". הרף עוד **לא נמדד** (שם עצמו נאמר), לכן הדירוג הוא הערכה לפי חומרת הכשל, ולא מדידה.

הערכות היקף מבוססות על יחידות קיימות: probe סטטי הוא 7-96 שורות (חציון ~15-35) עם manifest, `failure_codes.json`, שני fixtures (ok/broken) ובדיקה. "יחידה" = ~0.5-1 יום עבודה של סוכן. **הערכה, לא מדידה.**

| # | מה | למה משפיע | היקף (הערכה) | תלות |
|---|---|---|---|---|
| 1 | `truth.*` (phone/address/price/testimonial/hours/name): בדיקת עובדות שהומצאו | הלקוח מקבל טלפון/ביקורת/מחיר בדויים באתר שלו. פגיעה באמון ובמשפטי. כרגע: 7 שורות בלי שער | **L**: 7 יחידות + מקור "קאנון" מה-brief (חדש, אין לו מקום אחד היום) | החלטת מוצר: מהו מקור העובדות. דורש הבעלים אם נוגע ב-flow אישור הלקוח |
| 2 | `link.*` + `struct.*` + `asset.image_missing` | קישור שבור/תמונה חסרה נראים מיד | **S-M**: 8 יחידות, סטטיות, בדומה ל-`links_*` | אין |
| 3 | `run.every_route_200`, `console_errors`, `network_404` | אתר שנראה תקין וקורס בריצה | **M**: דורש דפדפן; יש `browser_probe`/`click_flow` | נעילת דפדפן אחד בכל רגע (CLAUDE.md 8א) |
| 4 | הפיכת 13 סקילי הנחיה-בלבד לבעלי בדיקה (קודם: `ui_states`, `error_resilience`, `request_fidelity`) | היום "מחובר" בפרומפט בלבד (AGENTS חוק 3-4) | **M**: ~1-2 בדיקות לכל סקיל | `skill_effect` מוכן; נדרש רק לגזור |
| 5 | `meta.*`, `he.*`, `a11y.*` (יעד) | SEO ועברית ונגישות | **M-L**: ~13 יחידות | יחידות HE קיימות כבסיס |
| 6 | `weight.*`, `perf.budget`, `sec.*` | ביצועים ואבטחה | **M-L**: ~8 יחידות | G4 עדיין במצב warn |
| 7 | `l1/l2` (טון, התאמת תמונה, alt) | "לא גנרי" | **L**: מבוסס דגם, עלות לבנייה | **נוגע בעלות דגם**: דורש הבעלים |
| 8 | צליבה נגזרת (3.4 שלב A) | בסיס לכל השאר, לא משפיע ישירות על לקוח | **S** | אין |

**המלצה:** לממש ראשונים 2, 4, ואז 1 (אחרי החלטת מוצר על מקור העובדות), ו-8 במקביל כי הוא זול ומונע התרחבות. 3 אחרי הבנת עומס הדפדפן.

## 6. מה עוד פתוח

- ההתאמות בסעיף 4.4 הן לפי חיפוש מילות מפתח ושמות, לא לפי קישור בקוד, ומצריכות אישור אנושי לפני שנעשה בהן שימוש כצליבה. מספרי הביקורת החיצונית של V10 לא אומתו.
- אין קריאה מבניות אמיתיות: "האם סקיל השפיע" לא נבדק. נדרש שאילתה קריאה-בלבד על `build_jobs.evidence_json` (לא בוצעה, ולא בסמכות המשימה).
- 4 תפקידים בקטלוג עם Binding אך בלי התאמה ל-Agent OS לפי קוד: `capability_resolver`, `repository_maintainer`, `registry_auditor`, `provider_evaluator`. מי מקבל אותם בצליבה — החלטה לפני שלב A.
- הערכות ההיקף לא נמדדו.
- החלטות של הבעלים הנדרשות לפני שלבים B-D: מקור "קאנון" העובדות ל-`truth.*`; האם למחוק את `MASTER_*_REGISTRY` בסוף שלב C.
