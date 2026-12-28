# One website engine: design, with stage 1 ready to build

Author: chief architect subagent, 2026-12-28. Read on main `a86acba4` (branch `claude/free-site-engine`). No code changed, nothing pushed, no
production, paid or live call, no test run. Order executed: the owner's requirements of 2026-12-28, relayed by the coordinating session (not yet a
file in `inbox/`; the highest there is 016). `(nv)` = not verified by me. A number called "estimate" was not measured. Line numbers are main
`a86acba4`; a bare `:n` continues the file named before it.

## 0. The owner's requirements (2026-12-28, binding, his words)

> המטרה אינה לבנות מסלול נוסף של אתרים בעמוד אחד, אלא לפתח מנוע בניית אתרים מקצועי ואחוד ברמת Enterprise, שמטרתו להתעלות על Framer, v0 ו־Lovable.
> 1. כל סוגי האתרים והמוצרים העסקיים צריכים ליהנות מאותו מנוע עיצוב ויצירתיות, ללא הבדל ברמת האיכות.
> 2. יש לתכנן את האתר החופשי מראש לתמיכה בעמוד אחד, ריבוי עמודים, קטלוגים, חנויות, מערכות הזמנות, אפליקציות ומערכות עסקיות.
> 3. הפרד בין שכבת העיצוב והיצירתיות לבין שכבת הפונקציונליות, הנתונים וצד השרת.
> 4. המודל צריך להבין את הבריף המלא ואת כוונת הלקוח. אין להסתמך על מילות מפתח בודדות לצורך החלטות ארכיטקטוניות.
> 5. הלקוח מאשר את המוצר שהוא רוצה לקבל. המערכת אחראית לבחירת מנגנון הבנייה המתאים.
> 6. מנוע העיצוב יכלול מיתוג, לוגו, תמונות מקוריות, גרפיקה, אנימציות, טיפוגרפיה, תפריטים, רכיבים מותאמים, וידאו לפי הצורך, התאמה למסכים ועיצוב מקצועי.
> 7. יש לתת למודלים ולסוכנים חופש יצירתי והנדסי, ולא להגביל אותם לתבניות מוכנות.
> 8. יש לחבר את הסוכנים, הסקילים וכלי העבודה הקיימים למנוע החדש ולהוכיח שהם משפיעים על התוצאה.
> 9. יש להבטיח המשכיות עיצובית ויכולת עריכה חזותית גם לאחר הבנייה.
> 10. המסלול הישן יכול להישאר כגיבוי טכני, אך אסור להשתמש בו באופן שמוריד בשקט את רמת התוצר.
> 11. התחל באתר חופשי בעמוד אחד בחשבון הבעלים בלבד, ולאחר אימות איכות אמיתי הרחב את המנוע לריבוי עמודים ולמערכות פונקציונליות.
> 12. השתמש במערכות הקיימות והרחב אותן. אין ליצור כפילות במנוע הבנייה, בניהול הנכסים, בסוכנים או בסקילים.
> 13. הצג את העלות המשוערת לפני כל בניית ניסיון בתשלום. תעד את העלות בפועל, זמני העבודה ואיכות התוצר.
> 14. שמור על כל חוקי הברזל, ההרשאות והאישורים הקיימים. כל שינוי המחייב אישור נפרד יובא לבעלים.

Also his: a different site for every business, with its own identity, original design and real capabilities, "not an upgraded template generator".
Earlier rules that stay: no picture or figure drawn by code; Google pictures up to 3 USD a build and 0.35 a picture (`site_art.py:74`), 20 to 30
pictures, at least 780 px, his account only; "איכות לפני מהירות".

## 1. The decision
There is already one build engine (the code builder: architect, generator, gate chain, repairer) and one design crew (art director, picture maker,
reviewer). **The website engine is those two joined by one written contract; no new engine is built.** `full_page` stops being a third route and
becomes the engine's first page kind. Every product kind gets the same design layer (the crew already wraps the code builder,
`site_content/crew_stage.py:1-30`). Everything that stores, charges or signs in is platform code behind declared bindings. What the customer wants is
read by the intake model that already reads every message, shown with their own quoted words in the screen section that exists, approved with the
brief, and only then turned into a build mechanism by a pure function. The section library is reached only by an explicit, recorded choice. Stage 1
keeps the flag `OMNI_SITE_FULL_PAGE = off | owner` (`site_content/__init__.py:224-248`); no new flag. Naming: in the code `LEGACY` is the code
builder (`:502`); here "the old route" is the section library, as in requirement 10.

Rejected: **a new engine package** beside `site_content` (a second gate chain, asset store and crew follow at once: AGENTS law 9, requirement 12);
**growing the library until it is free** (it composes fixed parts, `distinctness.py:3-6`; requirement 7); **the model writes every site's server**
(the free page is safe because server, tests, manifest, legal page and CSP are the platform's, `site_content/full_page.py:6-16`, `:269-279`,
`:579-613`; requirement 3); **a new model call that classifies the request** (the interpreter is already paid on every message and already returns
quoted decisions; a second reader would disagree with it).

## 2. A: the two layers and what crosses between them

| Layer | Owns | Existing code it extends |
|---|---|---|
| Design | identity, art direction, pages, navigation, components, pictures and logo, motion, the page's own HTML, CSS and script | `design_brief.py:40-57`, `art_director.py`, `crew_stage.py`, `site_art.py`, the code builder's generator with `codegen_tools.py`, `crew_review.py`, the design language (`design_system.py:50`) |
| Function | server, stored data, where a form goes, accounts, payments, legal page, security policy | `render.APP_PY` and tests, `legal`, the CSP, all pinned by `full_page.pinned` (`full_page.py:579-613`); later the code builder's server with `business_kit` (`business_kit/__init__.py:1-14`). The names `client_accounts`, `admin_auth`, `payments` were not found on main (grep) |

**The artefact that crosses is the site record**: key `site` of `.omni/project.json`, schema `148ai.site/1`. Only the platform writes that file
(`full_page.py:598-613`; the model's copy is discarded, `:654-655`) and it is rewritten on every change (`:844`). It is in the repository, so every
version, edit and export carries it (iron laws 20, 25). No table.

| Field | Content | Written from |
|---|---|---|
| `pages` | `[{id, path, file, sections: [ids]}]`; stage 1 has one: `home`, `/`, `public/index.html` | the design brief |
| `functions` | `[{id, kind, binding, state}]`; stage 1 kinds: `contact_whatsapp`, `call`, `legal_page`, on the `static_get` server | the approved reading (section 3), never the designer |
| `design` | the whole design brief, the locked contract's fingerprint and tokens | `design_brief.compile_contract` (`:305`) |
| `assets` | `[{id, role, file, sha256, alt, subject, source: generated, uploaded or kit, width, height}]` | `site_art`, `uploaded_assets`, the logo kit |

**The design brief becomes `148ai.design_brief/2` on the `code` profile**, the profile of every build the library does not render
(`design_brief.py:27-32`, `:57`). `/1` still validates, so a stored build resumes (`crew_stage.py:239`). It travels where `/1` travels: the spec
requirement `DESIGN-BRIEF-CODE` (`:41`, `:200`), read back by a change (`worker_tasks.py:2997-3000`), and the evidence `site_route.crew`. New keys:
- `pages`: `[{id, job, sections: [{id, name, job}]}]`; the `sections` of `/1` move under a page.
- `navigation`: `{kind: bar | side | drawer | none, items: [{label, to}], why}`; `motion`: `{intent, moments: [{where, what}]}`.
- `components`: `[{id, name, job, binds}]`, this site's own parts; `binds` is a function id or null.
- `assets`: `[{id, kind: image | logo, role, subject, quote, ratio, place: "<page>/<section>", must}]`, the picture plan that is missing today
  (`design_brief.py:44-45`). At most 30; `site_art.MAX_SITE_IMAGES` is 40 (`site_art.py:50`).

**The rule of the boundary.** A page reaches a function only through a binding the record declares: the element carries `data-148-fn="<function id>"`
and the markup the binding fixes. Stage 1's bindings exist as prose: the WhatsApp GET form and its field names (`full_page.py:672`, checked
`:428-436`), `tel:` links (`:461`), the legal link (`:677`). They become a table `BINDINGS` in `full_page.py`: per kind, the writer's rule, the gate's
check, the files the platform pins. The brief validator refuses a `binds` that is not in `functions`: the designer cannot invent a server ability, and
the function layer never touches a token. A later ability (catalogue data, orders, booking, accounts, payments) is one new binding kind with one
owning platform module; the design layer does not change.

## 3. B: how intent is understood
**One reading, by the model that already reads every message.** The intake interpreter returns `semantic_decisions`: `{key, decision: required |
not_required | uncertain, evidence, reason}` (`intake/interpreter.py:563-586`). A decision whose evidence is not the customer's own words is dropped
(`semantic_capabilities.py:36-60`). Decisions are stored in the brief and are part of its fingerprint (`discovery.py:598`, `:625-626`, `:644`), shown
on the approval screen under "כך פירשנו את הבקשה" with the quote (`:1886-1899`; `assets/app.js:26`, `:2410-2411`), written into the approved block
(`discovery.py:1720-1722`) and read by the build only from that block (`semantic_capabilities.py:79-110`).

**The change: seven keys join that list**, as a set `SITE_KEYS` of the same module with its own bound (the shared `MAX_DECISIONS` is 16,
`semantic_capabilities.py:17`): `site.pages.several`, `site.catalogue`, `site.shop`, `site.booking`, `site.owner_edits`, `site.pictures.per_item`,
`site.pictures.none`. The interpreter learns them from an addendum sent only when the flag is `owner` and the account is his; for everyone else its
prompt is byte for byte today's.

**What the customer sees and approves.** Rows in the section that exists (label; yes, no or "צריך הבהרה"; their quote) and one plain line of what they
get ("אתר בעמוד אחד, עם תמונות מקוריות ולוגו, בלי הזמנות אונליין"). Same button, same fingerprint (iron laws 12, 15). That is requirement 5: they
approve the product; `site_content.decide` then chooses the mechanism with a pure function, `reading.plan`, and records it (`site_route.reading`).

| Approved reading | Mechanism in stage 1 | Said on the screen before approval |
|---|---|---|
| content only, Hebrew, one page | the engine's free page | "עמוד אחד" |
| several pages or a catalogue, content only | as today, the library's pages (`section_library/site_plan.py:326`), until stage 2 | by name: "כמה עמודים: נבנה במסלול הקודם עד שלב 2" |
| shop, booking, owner edits, sign-in or stored data | as today, the code builder, with the same design brief (`crew_stage`) | by name |
| one of these is `uncertain`, or the guard below disagrees | one question | the question |

**One question when unclear.** An `uncertain` on pages, catalogue, shop or booking opens one item (`Brief.open_material`, `discovery.py:603`, `:1133`;
the exact hook is nv). It is asked at most twice (`intake/model_led.py:33`); then "one page" is written in the summary as a declared default.

**Deterministic checks that stay.** (1) Sign-in, personal data and stored records remain button decisions of the brief
(`product_architect.py:246-261`; the signed rule, `intake/decision.py:8-10`); no `site.*` key can state them. (2) The quote rule. (3) The word lists
(`site_content/one_page.py:1-24`, `site_plan.asks_for_pages`) stop choosing a route on this account and become a guard: words they find that the
decisions do not cover lead to the one question, never to a silent choice (the pattern of `_EXPLICIT_USER_INTENT`, `semantic_capabilities.py:116`).
(4) Hebrew, the owner's account, not the nightly self-test (`site_content/__init__.py:567-568`). (5) The facts and phone rules of the gate.

**Within requirement 4 for websites, and not.** Within: the seven keys, read only by `site_content.decide` and `site_art`, on his account, behind the
flag. They replace `pictures()['asked'] > 1` (`__init__.py:529-530`), `one_page.beyond` (`:541-549`), `kind_for_request` (`:557`) and `_NO_PICTURES`
(`site_art.py:151`, which reads "בלי תמונות מלאי" as no pictures at all). Not within, and untouched: the interpreter's model and its other keys, the
family classifier (`intake/families.py`), the conversation, the persistence cues, games and media, every other account; those belong to the general
upgrade that awaits his approval. A limit: the interpreter quotes one message at a time, so a wish that exists only across two messages is caught by
the guard or by the customer reading the row.

## 4. C: one page as stage 1 of the whole design
Not built now: several pages, catalogue, shop, booking, accounts, owner editing of content, video. Stages 2 (pages) and 3 (function kinds) start only
after his decision of section 9. What must be right in the first page, because changing it later means rebuilding sites already delivered:
1. **`pages` is a list** in the record and the brief, and every address in the page goes through a page id.
2. **Identity lives in tokens.** Colours, fonts, type steps, spacing, radius and motion timings are custom properties in `:root`, named by the locked
   contract (`full_page.py:659-660`). A second page or a later edit inherits them.
3. **Stable names.** A section's `id` is its brief id; shared parts carry `data-148-part="header | nav | footer"`, a component root
   `data-148-part="<component id>"`, a picture `data-148-asset`, a function hook `data-148-fn`: the attribute family `window_catalog.py:21-22`
   started. Repeated items (dishes, services, products) carry `data-148-item` and `data-148-field`, so stage 2 lifts them into catalogue data.
4. **Pictures are files with records**, never bytes in the page, never drawn by code; a later page reuses a file by id.
5. **Functions are declared, never improvised** (section 2); the CSP enforces it in the browser (`full_page.py:269-279`).
6. **The decisions already name pages, catalogue, shop and booking**, so a brief approved today is readable by stage 2.

## 5. D: creative freedom against safety

| Blocks the build (returned to the writer, bounded rounds) | Only advises (the writer and the evidence read it) |
|---|---|
| Security: the CSP, no network or navigation from script, no external resource but Google Fonts, the secret scan, a form outside a binding | The design critic's taste findings (`design_review.py:9-15`) |
| Facts: an invented number, price, claim, quotation, e-mail, link or phone (`full_page.py:320-331`, `:394-470`) | The crew reviewer, after its two returns (`crew_review.py:62`) |
| Broken controls: a dead button, a menu or drawer that does not open and close, an unnamed control, a field with no label | Section kinds, their number and their order |
| Phone: no viewport, sideways scroll, overlap, a control off screen, right to left (`full_page.py:46-47`) | How much motion; the likeness measure (`distinctness.py`) |
| The record's names: a missing or repeated section id, asset id or function hook; a changed platform file | Token discipline (a colour written outside `:root` is counted); the item marks |
| A picture or figure drawn by code: a model-written SVG file, or inline SVG or canvas shown larger than an icon (64 px, a proposal) | |

No template and no fixed order: the brief's `navigation`, `components` and `motion` are the director's intent for this business. The heading order
rule (`full_page.py:670`) holds only when the outline or the screens are the customer's own words, never a default the platform chose
(`discovery.py:1717-1719` lists those). False refusals to remove, because each costs a repair round and narrows the design: a function named `open()`
(`full_page.py:64`); a lightbox that sets `.src` to a file of the site (`:61`; the CSP already keeps pictures to the site, `:277`); numbers in
attributes that say nothing to a visitor, `data-delay="120"` and `og:image:width` (`:119`, `:190`); step digits (`:75`).

## 6. E: visual editing and design continuity
The road exists: a selected element is located by its anchors (`visual_edit.py:1-12`, `:126`), the change runs through the modification pipeline with
the stored spec (`worker_tasks.py:2997-3000`), and a free page's change meets the same gate (`full_page.py:822`). Stage 1 adds no editor; it makes
pages that this road edits well:
- the names of section 4 give `locate` one answer instead of a guess, and a picture is swapped by its asset id: file and record change, the page not;
- the brief (in the spec and in the record) goes to the change, so a new section is drawn in the same hand (that the modifier's prompt reads it: nv);
- the change gate keeps names and tokens: dropping an id, or rewriting a token nobody asked to change, blocks; a colour or font change is an edit of
  `:root` and a re-lock of the contract, so every page follows.

## 7. F: when the engine fails
Never a silent move to the library. Each case: what he is told and what he can do.

| Failure | Today | On the engine |
|---|---|---|
| The flag is on, the crew flags are not | a log warning, and the library builds (`site_content/__init__.py:244-246`) | refused before any paid call: "מנוע האתרים לא מוגדר במלואו", with the missing setting |
| The reading was approved on the API host, the worker's flag is off | the library builds | the same refusal: `site.*` decisions with no engine is an error, not a route |
| The director's brief is invalid after its one correction | the build fails with the reason (`crew_stage.py:11-13`) | unchanged |
| A planned picture fails | the code-drawn result stays (`site_art.py:24-26`) | nothing is drawn in its place; the writer gets only the pictures that exist; he is told "נמסר עם 24 מתוך 30 תמונות" with each reason; a change can ask for the missing ones, and a paid one is not paid again (`site_art.py:6`) |
| The hero or the logo symbol (`must`) fails after its retry | the build goes on | stop before the page writer is paid; offer: try again, or build without it by his word |
| A blocking gate still fails after the rounds, the 90 minutes or the runaway bound | "the version that passed ships, with the findings open" (`full_page.py:900-919`) | a version that passed every blocking gate ships with its advisory findings listed; one that did not is not delivered (iron law 19): he is told which check failed, in plain words, and offered to continue from the checkpoint with a new estimate |

The library is offered only as a named choice ("לבנות במסלול הקודם, תבנית"), by his word; the evidence then holds `site_route.fallback = {from, to,
by: owner, why}`. A test fails when a request the engine should take is built by the library without that record. Stage 1 adds no fallback button.

## 8. G: proof that agents and skills change the result
One list, `site_route.effects`, derived by code in `site_content.report` (`site_content/__init__.py:738`) from the stored records of real builds,
never written by hand (AGENTS rule 3, laws 3 and 4). It is the trace inside one build; what the site would have been without an agent needs the same
brief built with that agent off: three paid builds, proposed once at the end of stage 1 (section 11, item 8).

| Who | "It ran" | "It changed the result" |
|---|---|---|
| Art director | a valid brief, its contract locked | the page's tokens equal the brief's and differ from the table's starting point (`crew_stage.py:90-101`) |
| Picture plan | each asset asked and checked | the page shows it at the planned place, by asset id (the `a4` check) |
| Writer's tools | `run` and `look` calls (`codegen_tools.py`) | a later edit, and fewer findings in the next run |
| Crew reviewer | a verdict | a `fix` was returned, the candidate passed every gate and was adopted, and the finding is gone at the next look |
| Each skill | its checks completed | `FINDING_CLEARED` only (`skill_effect.py:1-22`); CONNECTED after 3 such builds (`:31`) |

## 9. H: the quality measure, and what "verified quality" means
**The comparison.** Five briefs written by the owner ("אתה לא עושה בריפים", `inbox/016`), different businesses. Each, word for word, is given once to
148AI, Framer, v0 and Lovable, with no follow-up to any. One script takes the same pictures of each: phone 390x844, desktop 1440x900, whole page.
- **His blind ranking.** The four are labelled A to D in random order; he scores 1 to 5 (`human_evaluation.py`, extended) on own identity, typography,
  pictures, motion, phone, and faithfulness to his words and facts.
- **The same machine reading of all four**, advisory: which of his own words can be seen (the brief judge, branch `claude/brief-judge-report`,
  `brief_judge.py`) and the design critic on unlabelled pictures. **Ours only**, reported apart: blocking findings, invented facts, cost, minutes,
  and `distinctness.score` over the five pages (`distinctness.py:419`), the measure of "a different site for every business".
- **Honesty.** Five is few. He may recognise his own product. A model judge can be wrong twice the same way. The competitors change weekly, so each
  run's date and plan are recorded. Their rule breaks (an invented phone, a stock picture) are listed, not scored as looks.

**"Verified quality" (requirement 11) is a decision he takes**, recorded in `inbox/`; no number decides it for him. Proposed bar, his to change: all
five builds delivered with no open blocking finding; in his blind ranking 148AI is first or tied first on at least four of five and never last; the
five pages pass `distinctness.score`; cost and minutes recorded for each. Until he writes it, stage 2 does not start (AGENTS law 10).

## 10. I: stage 1 as work packages
Three implementers, each in its own session and branch (CLAUDE.md section 2 rule 8, 2026-12-12), files disjoint; the keys of sections 2 to 4 are the
contracts between them. Every package: tests on the real path, mutations in `tests/negative_controls/`, and "every other account is byte for byte
main" as a test. Hours are estimates of one agent session with CI.

**P1, implementer A: the reading, the approval rows, the choice of mechanism (8 h).** Files: `semantic_capabilities.py`, `intake/interpreter.py`,
`discovery.py`, `site_content/__init__.py`, new `site_content/reading.py`, their tests, new `tests/negative_controls/site_reading.json`.
- Accept: the seven keys validated with a quote; the rows and the "what you get" line in the summary; `decide` on his account chooses from the
  approved decisions; the library's own preconditions (`direction()`, `__init__.py:426-489`) no longer move an engine page elsewhere (its contract
  comes from `crew_stage.table_contract`, `crew_stage.py:66`); a half-set configuration refuses; "בלי תמונות מלאי" keeps pictures; `uncertain` asks once.
- Mutations: a decision with no quote is kept; the guard's disagreement is ignored; the library builds an engine request with no fallback record; the
  flag off changes the interpreter's prompt; a `site.*` key states sign-in. **He sees:** his own brief on his approval screen, the rows with his
  quoted words (a screenshot, the model scripted).

**P2, implementer B: brief `/2`, the pictures and the logo (10 h).** Files: `site_content/design_brief.py`, `art_director.py`, `crew_stage.py`,
`site_art.py`, `generated_images.py`, `a4/__init__.py`, the `site_art.install` call in `worker_tasks.py:2746-2759`, their tests, new
`tests/negative_controls/site_art_plan.json`.
- Accept: the director writes the new keys. On an engine build no picture is asked before the brief (today four are asked before it,
  `worker_tasks.py:2751`, and item pictures only by the library's writer, `site_content/agents.py:908-912`); then every picture goes through the one
  seam with the same keys and caps (`site_art.py:389-413`), its prompt carrying the brief's art direction; 20 to 30 pictures placed by asset id. The
  logo is the `symbol` role and the kit's icons (`site_art.py:12-13`); an uploaded logo or a chosen kit wins and nothing is asked. The planner's item
  pictures are not paid as well (`generated_images.py:393-409` covers the library only). No code drawing for a failed picture; a failed `must` stops.
- Mutations: a `binds` outside `functions` passes; an asset with no place passes; 31 pictures pass; a picture is asked before the brief; one is paid
  twice; the cap is not checked before a request; a missing hero lets the writer start. **He sees:** in the first trial build, the sheet of his
  business's pictures and the logo, each with its place.

**P3, implementer C: the page writer and its gate (10 h).** Files: `site_content/full_page.py`, `codegen_tools.py`, `site_content/crew_review.py`,
`tests/test_site_full_page.py`, `tests/negative_controls/site_full_page.json`.
- Accept: `rules_text` (`full_page.py:650-678`) no longer invites SVG art (`:654`); it gives the director's navigation, components and motion as
  intent, and states the rules of motion (transform and opacity, reduced motion, content readable without script, as `site_motion.py:8-27`) and of a
  side menu and a drawer (keyboard, Escape, focus returns, out of the way when closed at 390 px; a declared component is checked by the window rules,
  not refused, `window_catalog.py:255`, nv). The names of section 4 are written and checked; `BINDINGS`; `pinned` writes the record; the four false
  refusals are gone; the heading order only for the customer's own outline; the writer's `run` knows this gate (`codegen_tools.py:186-188`); a page
  over 45,000 characters is reviewed whole (`preview_smoke.py:270`, `:358`; the library sets `trim_cut`, `site_content/__init__.py:673`, this route
  does not); the reviewer judges against brief `/2`.
- Mutations: one for each blocking row of section 5 (each must fail the build) and one for each advisory row (none may); `open()` refused again; a
  default order enforced; a change that removes a section id passes. **He sees:** the page of the trial build on his phone: his pictures, a side
  menu or drawer, motion.

**P4, implementer A after P1: estimate, record, effects (4 h).** Files: new `site_content/estimate.py`, `site_content/__init__.py` (`report`), new
`scripts/site_engine_trial.py`, tests.
- Accept: before he approves, one line on his account at the budget step (`intake/approval_flow.py:7-8`; exact place nv): dollars and minutes as a
  range with its basis, "caps" until three builds are measured, then their median and maximum. The only honest figures today are bounds: models up to
  the 25 USD runaway bound (`pricing.py:347`), pictures up to 3 USD, 90 minutes. My estimate of one build, unmeasured: 3 to 9 USD, 20 to 45 minutes.
  After the build the script reads the rows read-only (`build_cost_profile.py`) and writes one line: estimate, actual cost by stage, minutes, gates,
  open findings, effects, his score.
- Mutations: an unknown price shown as 0; an estimate with no basis; an effect reported with no adopted change. **He sees:** the estimate before he
  approves, and after each trial one line of cost, time and quality.

Order: P1, P2 and P3 in parallel (two working days, estimate), then P4, one release, then the first paid trial build on his own brief.

## 11. J: what needs the owner, one by one
Stage 1 needs no schema change, no new provider and no change to the approval flow. What is his:
1. **The approval screen.** Stage 1 adds rows to a section that exists and one estimate line, on his account only. No button, gate, order or binding
   changes, so in my reading it is not a change to the approval flow. Opening it to customers will be one. Listed so he can say otherwise.
2. **Turning it on.** `OMNI_SITE_FULL_PAGE=owner` on the worker and on the API host, with a release. Yes or no.
3. **Picture size.** A wide picture comes at 1376x768, under his 780 (`providers/google_image.py:132-134`). (a) Approve the 2K setting: 0.0504 instead
   of 0.0336 USD a picture (`intelligence/prices.py:94`), 30 pictures 1.51 instead of 1.01 USD (computed); it changes games too
   (`google_image.py:138`, `:248`). (b) No new spend: the engine asks the hero at 4:3, like the story picture (`site_art.py:896`), and the page crops
   it (that its short side reaches 780 is nv).
4. **(Released by the owner on 2026-12-28.)** **Warehouse 130** said an app request must not enter the site engine (`WAREHOUSE.md:404-410`); requirement 1 says the opposite. Only he rewrites or
   retires an item. Not needed for stage 1; needed before stage 3.
5. **(Released by the owner on 2026-12-28.)** **Warehouse 137.** A generated video for sites is still in the warehouse (`WAREHOUSE.md:47`); requirement 6 says video as needed. Stage 1 pages
   carry no video (the CSP has `media-src 'none'`, `full_page.py:277`). Release it, or wait?
6. **Warehouse 158** (the library learns the code builder's reasons) is replaced in part by this design. Rewrite or retire?
7. **The comparison** sends his briefs to Framer, v0 and Lovable and needs accounts there, perhaps paid. Who runs it, on which accounts, what budget?
8. **Three ablation builds** for section 8, about three times one build's cost (estimate). Optional.
9. **The bar of section 9**: the five briefs and the numbers are his. **The general intent upgrade** stays his separate decision; not needed here.
10. **Later, not now:** stored data for catalogues and orders (schema), payments (provider), mail and SMS (warehouse 166).

## 12. Risks, and what I did not verify
- `full_page` has never built in production (`STATUS.md:56-61`): the first trial is its first live run; cost is unknown.
- Thirty pictures after the brief lengthen the build, and the 90 minutes may bind (P2 measures it). More names for the writer to keep (section 4) can
  cost repair rounds; the item marks start as advisory for that reason.
- Not verified: which summary surface he sees in the model-led conversation; where the interpreter's addendum attaches; the `open_material` hook; that
  the modifier reads the brief; the 4:3 picture's size; whether the API host sets `OMNI_INTAKE_CONVERSATION`; that the version's spec is stored at
  `worker_tasks.py:1946` (cited from `docs/design/project-memory.md`, not opened).
