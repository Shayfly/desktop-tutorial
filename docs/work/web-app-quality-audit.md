# Web app output: quality audit and the first upgrade

**Author:** Claude Code (session on branch `claude/webapp-quality-contract`). **Date:** 2026-12-12. **Checked against:** `origin/main` at `c188539`.
**Order executed:** the owner's of 2026-12-12 (`inbox/016` on branch `claude/owner-order-2026-12-12`): "אנחנו לא מייצרים תוצאות גנריות ... סקילים וכלים ... ברמה הכי גבוהה שיש מבחינת קוד בניה עיצוב".
**Scope:** the output kind `web_app` (an application with screens, data and forms; not the business website, which has its own route).
**Not done here, said first:** no model was called, nothing was written to any database, no real customer build was read. Every
measurement below is on two pages written for this work (marked "constructed"). Nothing in this document says the platform's apps are
worse or better than a professional's: that is not measured.

## 1. The path, from the brief to the files

| Step | What decides | Evidence (`origin/main`) |
|---|---|---|
| Family | a regex on the request; `web_app` is always executable | `omni_prod/intake/families.py:17,24` |
| Spec | the architect model, from a system prompt | `omni_prod/autonomous_agents.py:32-62` (`_ARCHITECT_SYSTEM`) |
| Code | **one model call**, up to 40,000 output tokens, answers `{"files": [...]}` for the whole repository | `autonomous_agents.py:217-226`, the system prompt `:64-96` |
| Design | one sentence inside that call: "Avoid generic AI-template styling; create a coherent design system appropriate to the product" | `autonomous_agents.py:95` |
| Design rules | `skill.visual_design` guidance, a paragraph of CSS advice appended to the generator prompt | `omni_prod/skills_runtime.py:650-704` |
| Structure rules | `skill.code_structure` guidance: "no file over about 600 lines or 25,000 characters", split by responsibility | `skills_runtime.py:970-981` |
| Checks after the build | the QA verifier's static checks, the skill-unit gates, APP_STATES, RTL, G-APPLE, FLOW, the browser probe | `omni_prod/worker_tasks.py:1647-1700`, `omni_prod/product_review.py:236-242` |
| Delivery | the repository the sandbox ran | |

Unlike the website route (`omni_prod/site_content`, `section_library`), a web app has **no design step apart from the code step**: the same call
that writes the SQL and the routes also decides the colours, the spacing and the component states.

## 2. What is generic or low-level, ranked

Ranking: how much of what a customer sees it decides, times how little checks it today. Each row says what was measured and what was not.

### 1. The look of an app is a prompt wish, and the one tool that checks it is satisfied by a bare page (high)
- `_styled_page` (`skills_runtime.py:256-275`) is the only check of an app's look. It asks for 40 CSS declarations (`:265`), the characters `--` somewhere in the CSS (`:267`) and the text `@media` somewhere (`:269`). It does not ask that the tokens are used, that a control has a hover or disabled state, or anything about motion.
- **Measured (constructed page):** `tests/fixtures/webapp_quality/generic_tasks.html` has tokens on `:root` that its rules do not use, 18 hard-coded colours, a `transition: all` button with no hover or disabled style, a table that cannot scroll, no `<main>`, an e-mail and a phone field typed as text. Every check that exists today passes it: `static_findings` returns `[]`, APP_STATES `pass`, and gates G3, G4, G6, HE, G10, G11, G1, PRO all `pass` (`tests/test_app_design.py::TheGapTheAuditFound`).
- **Not measured:** how often real generated apps look like this. No stored web-app repository is in the repository, and the production database was not queried.

### 2. The professional minimum does not apply to an app (high)
- `skill.design.minimum` (gate PRO) judges only a page that has a contact action; its own text says "an app screen or a game is not judged" (`omni_prod/skill_units/design_minimum/probe.py:3,69-70`). The design minimum the owner asked for after the law-firm site (2026-11-19) therefore never reaches a web app.

### 3. Every gate that could judge an app's design only warns (high)
- `CALIBRATING` (`omni_prod/skill_units/gate.py:64-80`) holds `APPLE` (the design gate), `PRO`, `FLOW`, `APP_STATES`, `RTL` and others: they log and write evidence, they do not fail a build or start a repair round.
- G-APPLE needs an approved brief with four colours; for a customer who said less it ends `NOT_RUN` unless `OMNI_APPLE_COMPLETION=on`, which is off by default (`omni_prod/g_apple/__init__.py:21-30`).
- The browser measurement of sideways scrolling, small touch targets and unnamed controls is in "shadow mode until replay shows which rules may block" (`omni_prod/investor_app.py:916-917`, `omni_prod/visual_qa.py:50`).
- So today **no design finding about a web app can stop a build or be sent to the repair model** apart from `_styled_page` and the accessibility units (G3, which block).

### 4. Code structure is advice only (medium-high)
- `skill.code_structure` has no `static_checks` (checked: `CODE_STRUCTURE.static_checks == ()`), so "no file over about 600 lines or 25,000 characters" is never tested.
- The cost of what the advice tries to prevent is in the code: "bld_624610bc (2026-11-09): a 51K-char app.py needs ~15K tokens alone" (`autonomous_agents.py:226`), and the repair loop edits whole files.

### 5. The design tokens the platform derives never reach a real build (medium)
- `omni_prod/design_system.py` derives tokens and an "anti-template fingerprint" from the request. Its only caller is `/api/demo/build` (`omni_prod/investor_app.py:835-850`), the legacy path that `_reject_legacy_sync_build` refuses in the durable deployment. A real build gets neither the tokens nor the fingerprint.

### 6. "Responsive" is accepted on a viewport meta tag (medium)
- The acceptance kind `responsive` is a GET asserting the viewport meta (`autonomous_agents.py:24`). It cannot fail on a layout that breaks at 390 px. The measurement that can (the browser's `h_overflow`) is in shadow mode (point 3).

### 7. Not looked at by any tool, static or browser (medium)
- `prefers-reduced-motion` (WCAG 2.3.3): no occurrence in the gates (`grep -rl prefers-reduced-motion omni_prod --include=*.py` on main finds it only in `section_library/hero_video.py` and `channels.py`, neither a gate).
- A button's `:hover` / `:disabled` look, a table that scrolls inside its card, `<main>`, the type of an e-mail or phone field (`type="email"`, `autocomplete`): no check.

### 8. Not found to be broken, so not touched
RTL is measured in Chromium with 17 codes (`omni_prod/rtl_verify.py:76-78`); loading, empty and error states and no stack trace to the client are checked (`omni_prod/app_states.py`); forms without labels, missing alt, focus outline removal and contrast have units (`omni_prod/skill_units/a11y_*`). These are the strong part of the web-app path; what is missing is above.

## 3. The upgrade in this pull request

One deterministic, tool-checked gate, **APP_DESIGN** (`omni_prod/app_design.py`), covering points 1, 4 and 7 with seven codes. It is the first piece, not a design system:

| Code | Fails when |
|---|---|
| `APPD_TOKENS_DECORATIVE` | tokens are declared on `:root` but the rules hold more hard-coded colours (9 or more, black and white excluded) than `var(--...)` uses |
| `APPD_NO_CONTROL_STATES` | a page with a button has no `:hover` rule, or no `:disabled` / `[disabled]` rule |
| `APPD_MOTION_UNGUARDED` | a transition or animation and no `prefers-reduced-motion` rule |
| `APPD_TABLE_NOT_SCROLLABLE` | a `<table>` and no `overflow-x` / `overflow` of `auto` or `scroll` |
| `APPD_NO_MAIN_LANDMARK` | no `<main>` |
| `APPD_FIELD_TYPE` | an e-mail or phone field with type text, search or number |
| `APPD_FILE_TOO_LARGE` | a source file over 600 lines or 25,000 characters (the limit `skill.code_structure` states) |

- It reads the page as served (as APP_STATES does), the stylesheets of the repository and the source files; no model, no network, bounded (400,000 characters per file, 40 findings).
- **Flag:** `OMNI_WEBAPP_QUALITY=off|owner|all` (`omni_prod/feature_flags.py`), **off by default**; any other value raises. `owner` is the owner's account only. Off: nothing is installed, the spec and the build evidence are as they were (tested through the worker harness). The worker host passes the variable with `:-off` and `write-env.sh` DOES write `OMNI_WEBAPP_QUALITY=owner` unless WORKER_ENV or a secret sets it (the owner approved the flag on, chat 2026-12-15); `all` is a separate decision.
- **Mode:** the gate is in `CALIBRATING`, so even when on it warns; the findings go to the build evidence under `app_design`. It also tells the generator the contract (a spec requirement, `APP-DESIGN`), as APP_STATES does.
- **Proof it is not empty:** 39 tests, and 18 negative controls (`tests/negative_controls/app_design.json`), each a mutation that must fail an exact set of tests; run with `scripts/run_negative_controls.py app_design`: 18/18 PASS.

### What this measures and what it does not
- **Measured:** on the two constructed pages, the generic one fails 7 of 7 page codes and the good one passes; every pre-existing gate passes the generic one.
- **Not measured:** that a model told this contract writes better apps (that needs a paid build, not done); that the findings are right on real builds (the gate warns until three builds have shown it; that is the owner's calibration rule, `skill_units/gate.py:58-62`); layout (the codes are static, the real measure is G-APPLE's render step).
- **Known blind spots of the checks, by design:** a page built by JavaScript after load is not in the markup it reads; `overflow-x` anywhere satisfies the table check (it does not prove the wrapper is the table's); colour contrast is `skill.a11y.contrast`'s.

## 4. Open, in the order I would do it

1. Run the gate in warn mode on the owner's next real web-app builds and read `app_design` in the evidence (calibration: three builds, a proven fall on a broken page, then block).
2. Extend the design minimum to app screens (point 2): a header, one filled primary action per view, empty states with an action, a type scale. Needs real pages to calibrate; none are stored in the repository.
3. A design step before the code step for apps (the site route has one): a short design brief (tokens, density, component list) produced first and checked by the tool, then handed to the code call. This is the structural fix for the 40,000-token single call, and it is a design decision for the owner and the architect, not a change to make inside this pull request.
4. Make `_styled_page` ask for used tokens, and decide whether the unused `design_system.py` is to be wired or removed (point 5; removal is the owner's decision).
5. A measurement script over stored builds (SELECT only) that runs APP_DESIGN on the repositories of past web-app builds, so the claim "better than a professional" has a number behind it. Not started; it needs the owner's go-ahead to read customer repositories.
