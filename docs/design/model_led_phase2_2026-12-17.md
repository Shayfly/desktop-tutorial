# Design, phase 2: the model leads the whole conversation, the system watches and keeps limits (owner account first)

Author: Claude Code, 2026-12-17. Status: **plan only (stage A). No code is changed in this branch.**
Read on main `bd3371e` (the release of #789; it contains #788, slice 2). Branch: `claude/intake-model-leads-everything`.
Nothing here was run: no test, no paid call, no database. No production data was read (no Neon access, no customer build or
conversation). Every "does" below is from reading the code; the line numbers are main `bd3371e`. A number without a source is
marked "estimate".

Task: a new task to upgrade the results the customer sees (CLAUDE.md section 2 rule 8, update of 2026-12-12).

## 0. The owner's words and what they mean

Chat, 2026-12-17 (quoted by the coordinator session, not written in `inbox/`; the highest file there is
`inbox/016-2026-12-12-owner-time-money-quality.md`, which does not touch this task):

- "תמיד המודל צריך להיות פעיל, אין מצב כזה שלא!!! עוד לא הבנת את הפלטפורמה 148AI."
- "לא רוצה את כל הדברים הרובוטיים האלה. חוקים, כללים, זה משגע אותי."
- "השיחה הייתה אמורה להיות מול מודל, לא משנה מה."
- Answering the list of fixed rules shown to him: "את הכול להעביר למודל."

Reading, in one sentence: in a conversation of the owner's account, **every decision about what to say and ask is the model's**;
the system keeps the facts honest (the customer's own words, the price, the fingerprint), the money, and the buttons that spend.
At first only the owner account under the flag `owner_led` (account `usr_GCWlMxENgr9vpwph`); other accounts only by his word.

A Claude design fault, stated before the plan: slice 2 (#788) made the model lead the *reply*, but it kept a second layer of
rules that decide *when* the conversation ends and *what the model may keep*: the catalog decides which items are "open", the
rules decide the product type, a rule reads negations, a rule closes defaults after two asks, a rule forces the summary after
three turns, and a rule rewrites the reply when it repeats. The owner sees that layer as "robotic". Section 1 lists each piece.

**Not touched, by the owner's own order and by CLAUDE.md:** no build and no charge before the customer approves the summary and
the price (the approval flow is the owner's decision); the 2 USD cap and the two escape bounds of the owner's builds
(`pricing.FOUNDER_SAFETY_BUILD_USD` 25 USD and `FOUNDER_SAFETY_CALLS_PER_BUILD` 400, `omni_prod/pricing.py:347-348`); other accounts;
other flag values. Identity of `off` and `owner` and of every other account stays byte for byte (the harness
`scripts/intake_lead_identity.py`, 444 cases = 222 for the owner account and 222 for another account, recorded in
`docs/evidence/free_conversation/led_slice2_2026-12-16.txt`).

## 1. Every rule that decides today, where it is, and who decides after

"System" = a deterministic rule. "Model" = the model's own call (the one call per turn that already exists). "Boundary" = a rule
that stays, but only as a check that never writes the customer's reply.

### Rule A: the product type (the owner's "INTAKE_FAMILY source=rules")

| Where | What it does |
|---|---|
| `supervisor.py:1887-1898` (`_route_output`) | A NEW request takes `model_family or classify_family(message)`; the log line `INTAKE_FAMILY source=model\|rules` is at 1892. A project that already has a brief always uses `requested_family(message)` (rules, 1895). |
| `intake/families.py:204-240` (`classify_family`), `:246` (`brief_family`), `:255` (`requested_family`) | The rules: keyword patterns, "opens with", "five play cues are a game". |
| `intake/interpreter.py:686-690` (`validate_model_output`) | The model's `product_family` is kept only if it is in `FAMILIES`; otherwise `classify_family(message)` replaces it, and the drop is listed. |
| `supervisor.py:1987-1991`, `:2054-2063` | A model family counts only when the interpreter's name starts with `model` and nothing was dropped; under the flag a rules-"game" is also written to the brief hint. |
| `output_profile.route(...)` (called at 1898) | Whether a family is buildable at all (a registry; this is **capability truth**, not a decision about the conversation). |

After: **the model decides the family** (it already writes `product_family` in the same call). The rules stay only (1) as the
fallback when the model gave nothing (logged `INTAKE_FAMILY source=rules`, as now) and (2) as a **check that disagreement is
loud**: if the model says `website` and the rules say `game`, log `INTAKE_FAMILY_DISAGREE`, keep the model's, and never ask the
customer about it. For a project that already has a brief, the model's family of the *current* message replaces
`requested_family` (today a word like "משחק" in passing is guarded only by rules, 1882). The registry `output_profile.route`
stays a boundary: a family the platform cannot build is said by the model (it is given `not_yet`) and the platform note.

### Rule B: the fixed catalog of questions per type

| Where | What it does |
|---|---|
| `discovery.py:160-324` (`QUESTIONS`, `GAME_QUESTIONS`, `_WEB_ONLY` at 299) | The catalog: ids, wording (`q.he`), options, `delegable`, `recommended`, `ask_if`. |
| `discovery.py:1006` (`must_ask`), `:969` (`pending`), `:1023` (`complete`) | Which items are open; `complete` is what the build needs (no `open_material`, no contradiction, no `must_ask`). |
| `intake/model_led.py:64-88` (`led_context`) | The model is shown at most **5** open items, with the catalog's wording `about[:160]` and at most 3 options. |
| `supervisor.py:2065-2113` (reading half), `:2738-2743` | The reading half still runs the catalog and the detector before the model's reply is looked at. |
| `supervisor.py:3832-3849` (`_lead_close`), log `FC_QUESTION_CLOSED` at 3835 | The only place that writes the closing of a catalog question. |

After: the catalog stops being **a list of questions to ask** and becomes **a list of facts the build needs** (a checklist the
model reads: field, meaning, allowed values, whether a wrong guess is harmful). The model decides *whether, when and in what
words* to ask, and may ask about something that is not in the catalog (the platform just stores the answer in the request text, as
`changes` already does, `supervisor.py:2659-2671`). The `must_ask`/`complete` computation stays as the **boundary**: the
summary cannot be approved while a fact the build needs has no value; the close at `ready` fills it with a declared default
(Rule C) and says so. The catalog's wording is no longer given as the question; only the meaning is (the model words it).

### Rule C: defaults, bounds and loops

| Where | Value | What it does |
|---|---|---|
| `model_led.py:31` `LED_ASK_AT_MOST = 2`; used at `:81`, `:193-200`; `supervisor.py:2731-2743` | 2 | A third ask of an item is cut from the reply (`LED_REASK_DROPPED`) and the item is settled with its declared default now (`LED_ITEM_SETTLED`). |
| `model_led.py:32` `LED_NO_PROGRESS_AT_MOST = 3`; `supervisor.py:2749` | 3 | Three replies in a row that ask and changed nothing force the summary (`LED_FORCED_READY`). |
| `supervisor.py:2748`, `:2791-2794`; `model_led.py:262-279` (`POINT_AT_BUTTON`), `:282-314` (`FAILURE_AGAIN`, `failure_variant`) | - | A reply equal to an earlier one is replaced by a fixed sentence that points at the button; a repeated failure text is replaced by another fixed text. |
| `free_conversation.py:43` `SHOW_LIMIT = 1`; `lead.py:32` `SHOW_LIMIT = 2`; `supervisor.py:3795-3829` (`_lead_bound`, called at 2082 and 2085) | 1 / 2 | In the reading half, a catalog question asked that many times is closed. |
| `supervisor.py:2962-3034` (`_led_close`), `:123` (`SAFE_DEFAULT`) | - | At `ready` every open item gets a declared default (sensitive ones the privacy-safe value). |
| `supervisor.py:2750-2758` | - | The summary also closes when the model did not say `ready` but asked nothing and nothing is open (`implied`), or the request changed after a summary (`reissue`). |
| `supervisor.py:2707-2727` | - | Rules that edit the model's words: platform words, money/status sentences, unfounded "cannot" claims, sensitive additions, more than one question, a question about an excluded topic. |

After: **the model decides when to stop asking and when to summarise** (`ready` is already read, `interpreter.py:588`, `_LED_KEYS`).
The numbers 2, 3 and the repeat replacement stop deciding and become **a backstop with a high limit**, counted from stored data
as now (section 2). The model is told what is open and what it already asked and gets the chance to close by itself; the
platform acts only when the model has plainly looped (the same open item asked again and again, the same reply again). The
edit rules of `2707-2727` that protect **money and approval wording** stay (Rule F); the ones that only shape style
(`keep_one_question`, platform words) become a **warning in the log plus one retry hint to the model on the next turn**, not a
silent rewrite of the customer's reply.

### Rule D: reading a negation or an exclusion ("בלי התחברות", "אין איסוף פרטים")

| Where | What it does |
|---|---|
| `model_led.py:317-359` (`exclusion_quotes`, `clean_negation`, `_UNCLEAN`, `_DOUBLE_NEG`, `_NO_COLLECT`); `free_conversation.py:450` (`excluded_topics`) | Fixed patterns decide that a sentence excludes sign-in, payment or personal data. |
| `supervisor.py:2868-2907` (`_led_stated`) | Writes the declared defaults `login=none`, `personal_data=no` from those quotes. |
| `model_led.py:415-429` (`collect_quote`); `supervisor.py:2891-2896` | The opposite reading: the customer's words say the site collects details. |
| `supervisor.py:2725-2727` | A model question about an excluded topic is cut. |
| `interpreter.py:617-710`; `lead.py:1118` (`model_quote`) | A model proposal for a sensitive field is accepted only with one whole sentence of the customer that the fixed readers accept. |

After: **the model reads the customer's meaning** (it already returns `proposals` with `evidence` and `changes`). The
**boundary** that stays is the evidence rule: a fact about login, payments or personal data is written only with an
exact quote of the customer's own words (`normalize_for_evidence` substring of the current or earlier customer message), never from
the assistant's text and never inferred. The deterministic phrase lists stop being the reader; they become the **cross-check**
that logs `LED_NEGATION_DISAGREE` when the model's reading and the phrase list differ, and a disagreement on a sensitive
field makes the item an **open item the model must confirm in words** (it asks once, naturally) instead of the platform deciding.

### Rule E: a typed answer to the access question is written at once

| Where | What it does |
|---|---|
| `supervisor.py:2809-2866` (`_led_typed_answer`), `:2689-2690` | The reply is read by the same fixed readers as the `owner` mode (`agent.read_answers`, `_propose_sensitive`, `labelled_answers`) and an option match is written immediately as the customer's decision; an unreadable answer keeps the customer's quote for the declared default. |
| `model_led.py:238` `LED_ANSWERABLE = ('content_only',)`; `supervisor.py:2675-2683` | The model may answer only this one catalog field through `proposals`. |
| `supervisor.py:2676` and 2856-2858 | A "proposal" for a sensitive field waits as `proposed` (never decided) until the close. |

After: **the model decides that the typed text answered the question** and returns the field, value and the customer's quote;
the platform writes it only if the evidence rule holds and the value is one of the field's options. The fixed readers become the
cross-check as in Rule D. The platform still never writes `login`, `personal_data` or `access_scope` without the customer's quote.

### Rule F: failure texts and the summary (words the system writes)

| Where | What it does |
|---|---|
| `supervisor.py:461-561` (`_TXT`: `model_unavailable`, `model_refused`, `model_cut`, `model_garbled`), `:2613-2631` (`_led_failed`) | Fixed failure sentences, no model. |
| `supervisor.py:2595-2611` (`_led_capped`), `model_led.py:369-380` | Fixed sentences for the cost cap, "which change", "let us go on". |
| `supervisor.py:2918-2960` (`_led_summary`), `:1149` (`_gate1`), `discovery.summary` (`:1689`) | The summary card (decisions, defaults, "not built", price range) is built from the brief by rules and attached to the model's short prose. |
| `model_led.py:207-235`, `:401-476` | Fixed texts for "not built", declared defaults, what an answer chose. |

After, in two parts that must not be mixed:

1. **Failure and cap texts:** when the model is available the model words them (a **second** call is not made: the failure
   texts remain the platform's only when no model call succeeded, because there is nothing to ask). This matches "the model is
   always active": the platform text is the **last resort**, not the normal path. It stays one plain sentence plus the action,
   never a question (`supervisor.py:2616-2628`), and it is logged.
2. **The summary:** the model writes the whole summary in its words (what will be built, each decision, each default it relies on,
   what will not be built). The platform still **verifies the summary against the brief** (every decision it names exists with that
   value; every "not built" item the gate finds is named; no money or status word) and **attaches the price card and the buttons**,
   which are never the model's. If the check fails once, the model is told what is missing and writes again (one retry, inside the
   same bound); if it fails again, the existing card from the brief is shown (fail closed), logged `LED_SUMMARY_FALLBACK`.

## 2. Hard limits that remain, as check only

"Check only" = counted from stored data, never trusting what the model says about itself, and it **never writes or rewrites the
customer's reply**; when reached it acts in one fixed way (below) and is logged as an error.

| Limit | Today | After | Counted from | When reached |
|---|---|---|---|---|
| Model turns without progress | 3 (`LED_NO_PROGRESS_AT_MOST`) | proposal: **8** (estimate; see D4) | stored `led.progress` of earlier replies | the platform asks the model **once** to close and summarise (a hint in the context), and only if the next turn also made no progress does it close with declared defaults |
| Asks of one item | 2 (`LED_ASK_AT_MOST`) | proposal: **4** | stored `led.asks` | the item is marked `asked_out` in the context; the model decides how to go on; a fifth ask is cut |
| Total turns of a conversation | none (`MAX_TURNS = None`, `conversation_agent.py:30`) | a high backstop, proposal **60** (estimate) | stored messages | the platform closes with the summary |
| Money of a conversation | 0.50 USD per conversation, 24 calls, 0.05 USD per call (`free_conversation.py:358-360`, the author's estimates) | unchanged (owner decision, D3) | stored `fc_call` records | refused **before** the call (fail closed), then the summary |
| Output of one call | `LED_MAX_TOKENS = 700` (`model_led.py:34`) | raise so a full summary fits; the change belongs to #790, not this phase | the reservation quote | cut turn: #790's handling |
| Identical reply twice | replaced by a fixed sentence | logged only (`LED_REPEATED_REPLY`); the model is told "you already said this" in the next context | stored replies | log + context hint; if the model repeats a **third** time, one fixed sentence that points at the button |
| Build / charge | needs the customer's click on a summary and price bound to the fingerprint | **unchanged, not touched** | `POST /approvals`, `/builds` (`investor_app.py:3467`, `:3604`), `/spec-approval` (`:3109`) | - |

Why numbers at all: the owner's own measure of 2026-11-23 is that there is **no turn cap** and money is the bound
(`conversation_agent.py:30-36`). Money stays the main bound; the turn numbers are only protection against a model that loops
while spending little. They are the author's estimates and are marked as such until measured (section 4).

## 3. Risk of each rule that is removed, and what covers it

| Removed or relaxed | Risk | What covers it (the check that stays) |
|---|---|---|
| A. rules decide the product type | the model calls a game a site, or the reverse (the production case of 2026-12-01 "הקופיף והבננות" was the opposite error of the rules) | `INTAKE_FAMILY_DISAGREE` log; the family registry refuses what is not built; the summary names the type in the customer's words so a wrong type is visible before the click |
| B. catalog decides the questions | the model skips a fact the build needs; or asks something irrelevant | `complete`/`must_ask` still gate the summary; the close at `ready` writes a **declared default and says it**; a build contract question with no answer is `LED_CONTRACT_QUESTION_UNANSWERABLE` (no button), as now |
| C. numbers 2 and 3 become high backstops | a loop lasts longer (more calls, more cost, a tired customer): the exact fault of "the same question more than ten times" (design of 2026-12-16, screen 1) | the money cap (checked before the call); the backstop numbers; the "close once by asking the model" step; `INTAKE_PROGRESS` log per turn |
| C. repeated reply no longer replaced | the customer sees the same sentence twice | the model gets the earlier replies and an instruction not to repeat; a third repeat is replaced |
| D. the model reads negations | a wrong reading writes "no sign-in" or "no personal details" when the customer meant the opposite; personal data is a privacy matter | the exact-quote evidence rule; disagreement with the phrase list makes the item an open item confirmed in words; the summary prints the declared value and the customer's quote |
| E. a typed answer decided by the model | the model treats "כן" as an answer to a question that was not asked | the value must be an option of the field; the quote must be in the current message; the typed word never approves a build |
| F. the model writes failures and the summary | a summary that says something the brief does not hold, or that promises what is not built (price different from the card; "approved" before the click) | the summary check against the brief; money/status words dropped (`says_money`, `model_led.py:145`); the price and buttons are attached by the platform only; one retry then the card from the brief |
| all: the model may ask outside the catalog | the answer is stored only in the request text, so the build may ignore it | stored as `changes` with the customer's quote, appended to the request, so the fingerprint changes and the old approval is refused (`brief_stale`, `approval_stale`) |
| approval before the model summarised | a click on an old card | **not changed**: approval binds the brief fingerprint, the contract and the price; a typed "yes" approves nothing (`supervisor.py` `LED_SYSTEM` rule 7, `model_led.py:55`) |

The three risks the owner named, with the specific stop:

- **Loops:** money cap first; stored counters; the model is told what it already asked (`ask_counts`) and what it asked in total.
- **A price that does not match the summary:** the price is computed by the platform from the brief and printed on the card with the
  fingerprint; the model never writes a number of money (`drop_money_status`); a changed request changes the fingerprint and the
  price card is re-issued.
- **An approval before the model summarised:** the approve action exists only on a turn that carries the platform's card; a
  change after the summary invalidates the old click (existing checks), and the model must summarise again.

## 4. How it is proved with the real model

Measured, not judged by eye (CLAUDE.md section 3). Two layers:

**Layer 1, in CI (no money, deterministic stand-in for the model, but through the real parser, supervisor, store, reservation path):**
the cases that guard each boundary in section 2 and 3, as in `tests/test_led_conversation.py`; one negative control per boundary
(`tests/negative_controls/led_conversation.json` has 60 specs today, `scripts/nc_spec_costs.json` must get each new spec's cost; the
28 shards have little room, AGENTS.md law 5, and a 29th shard is not the implementer's decision). Identity: the 444-case harness must
show 0 differences for `off`, `owner` and the other account.

**Layer 2, real model, the owner's two briefs plus the 14-message persona** (needs the owner's yes, D3):

- The two briefs already exist as fixtures: `tests/fixtures/restaurant_beit_hazait_2026-12-16.txt` ("בית הזית") and
  `tests/fixtures/stars_league_game_brief_2026-12-16.txt` ("ליגת הכוכבים").
- "14 persona messages": the scripted customer of the conversation rehearsal (`omni_prod/conversation_rehearsal.py`, `MAX_TURNS = 14`,
  workflow `.github/workflows/conversation-rehearsal.yml`, `REHEARSAL_PATH=production`, worker host, no database, no credit). **The
  rehearsal does not run the led mode today** (the flag is not read there; I grepped the module), so adding a `led` path to it is part of
  stage B. I did not find the exact fourteen messages the owner means in the repository; the scripted customer types by `TYPED` and
  the scenario lines. If he means a specific persona text he wrote, I need that text (D6).
- Per conversation, recorded and published as an artifact: turns; calls; settled USD summed from the reservations; p50/p95 reply
  latency against the wait (`OMNI_INTAKE_WAIT_SECONDS`, default 8, `design of 2026-12-16 section 5, risk 1`); questions per
  open item; reached a summary (yes/no, turn number); the summary check result; guard drops; forced-ready; fall-throughs; model name.
- Pass criteria (all measured): 10 of 10 conversations reach a summary the platform's check accepts; no item asked more than the limit;
  0 money or status words in a model reply; 0 sensitive facts without a quote; the family chosen by the model equals the family the
  owner expects for each brief (a game, a restaurant site); 0 repeated assistant replies; the price card equals the platform's
  computed range for the fingerprint. The cost per conversation is **reported as measured** (mean and max), not assumed.
- Worst-case money of ten runs: 10 × 0.50 USD = 5.00 USD (the per-conversation cap); expected far less (the 2026-11 rehearsals measured
  0.03-0.04 USD for the first-choice model, for a different prompt; this is an estimate for this one).

## 5. Order of work and the conflict with #790

- **#790** (draft, branch `claude/intake-led-max-tokens`, by another session) edits `supervisor.py` and `model_led.py` for token caps
  and a cut-turn message. Stage B edits the same functions (`_led_reply`, `_led_close`, `_led_summary`, `_led_failed`), so it **starts
  only after #790 is merged**, from the new main, as the task says. I did not touch that branch.
- Slices, each its own PR on its own conversation (rule 8 path of 2026-12-12: changed-file tests, negative controls and declaration
  guards locally, CI runs the suite):
  1. **B1, the family and the cross-checks** (Rules A, D, E): model first, rules as logged cross-check. Smallest, safest.
  2. **B2, the bounds as a backstop** (Rule C): new numbers, the "ask the model to close" step, the repeat logic.
  3. **B3, the model writes the summary and the failures** (Rule F): the summary check against the brief. The largest and the one that
     touches what the customer approves, so it comes last and is the only one that needs a real-model run before the merge.
  4. **B4, the catalog as a checklist** (Rule B): the wording is no longer the question. After B1-B3.
- A separate rehearsal PR adds the `led` path to the conversation rehearsal (needed for layer 2).
- No change to `investor_app.py` approval routes, to `pricing.py`, to schema or migrations, to providers.

## 6. What I did not verify

1. Real model behaviour in any of this (no call was made). The claim that the model "already" returns `product_family`, `ready`, `asks`,
   `changes`, `proposals` is from `interpreter.py:490-501`, `:588`, `:676`; whether it does so well on Hebrew briefs is the layer-2 run.
2. Why the owner saw `source=rules`. From the code it appears (a) when a project already has a brief, always (`supervisor.py:1895`
   does not use the model), and (b) when the model's family was dropped. I did not read production logs (no access), so I cannot say
   which case he saw.
3. Whether `_lead_bound` (called at `supervisor.py:2082`, `:2085`) runs in a led turn in every path; the led close also calls
   `_lead_close` (`:2987`). I did not trace the reading half end to end.
4. The size of the context the model gets when it leads: `LED_CONTEXT_CHARS = 4000` (`model_led.py:33`) and a bound that the worst-case
   quote must fit `WRITER_CALL_MAX_USD` (0.05, an estimate). A model that writes the whole summary needs more output tokens; the
   increase is #790's area, and the cost effect is unknown until layer 2.
5. The latency risk of one call that writes a long summary (`OMNI_INTAKE_WAIT_SECONDS` 8): unmeasured.
6. Every backstop number in section 2 (8, 4, 60) is the author's **estimate**, with no measurement behind it.

## 7. Decisions that are the owner's

**D1. The model also decides the product type and the questions for his own account under `owner_led`; the rules only cross-check
and are logged.** Yes / No. Recommendation: Yes (his instruction). If No: Rules A and B stay as they are.

**D2. The model writes the whole summary and the failure/cap texts; the platform only checks it against the brief, adds the price card
and the buttons, and uses its own words only as a last resort.** Yes / No. Recommendation: Yes, with one condition: the price and the
approve button are never the model's. If No: the card stays fully the platform's and only the short prose is the model's, as in #788.

**D3. A measured run with the real model before anyone else gets this: the two briefs and the 14-message persona, ten
conversations through the existing paid path.** Worst case 5.00 USD (10 × the 0.50 USD conversation cap). Yes / No. Recommendation:
Yes. Without it the cost, the latency and the loop rate stay guesses.

**D4. The backstop numbers.** Proposal: 8 turns without progress, 4 asks of one item, 60 turns in all; the 0.50 USD per conversation
stays. They protect only against a model that loops cheaply. Approve the numbers, or give others. Recommendation: approve as a first
value, then set them from the D3 measurement.

**D5. Other accounts.** Not asked now: the plan changes nothing for them. When the owner says so, the flag can be extended by account;
that is a separate decision and a separate PR, after the D3 numbers.

**D6. The 14 persona messages.** I could not find the owner's fourteen messages in the repository. If they are specific text, send them
(in the chat, not in a file in `inbox/`); otherwise I use the rehearsal's scripted customer and the two briefs above.

Not asked, because nothing in this plan changes it: the approval flow, the price, the 2 USD cap and the owner's escape bounds, schema,
providers, deletions. If stage B finds that one of them must change, that is a new question to the owner and stops the work.

## 8. What stays unchanged, in one list

The evidence rule for sensitive facts; the money bound before every call; the fingerprint, the price, the contract and the approval
binding; "a typed yes approves nothing"; the build gates; the owner's builds' escape bounds; the identity of every account and flag
value other than `owner_led` on the owner account.

## 9. Annex: an uploaded image in the model-led conversation (owner's account only)

Order: the owner, 2026-12-17, relayed by the coordinator session (peer data): yes to reading an image he uploads, in his account only,
and all of it in free conversation, with no fixed wording. He uploaded the cover of a classic game with "תבנה לי משהו בסגנון של המשחק
הזה"; the model answered "מה יש בה: דמות? אדם? מוצר? מקום?" and he was angry that it did not scan the image.

**Root cause (read from main `bd3371e`, nothing run):** the file is stored and bound to the brief as metadata only
(`supervisor.py:2165-2175`); the model's context carries nothing about a file (`interpreter.contextual_user`, `interpreter.py:355-436`); the
question "מה יש בה" is the catalog's `image_kind` (`discovery.py:131`); and a led turn with an attachment falls through to the old
`owner` path (`LED_FALLTHROUGH`, `supervisor.py:2540-2543`). The existing vision route is `screenshot_fix` (`shot_fix.py:548`,
`reservation_worker.py:170-209`, vision models in `vision_models.py`); `media_reading.GatewayReader` is not wired on the API host
(`investor_app.py:4507-4540`).

**What the owner requires, and where it lands in this plan:**
1. The model understands from the conversation that "in the style of / inspired by this image" means the uploaded image. No required
   words, and no `image_kind`/`image_subject` question once the image was read (Rule B, stage B4: the image questions become facts the
   model fills from the reading; until B4 the catalog questions must be skipped when a reading exists).
2. Copyright is the model's, in the conversation. If the request is to copy a protected game or its characters, the model itself says,
   in its own words, that it cannot build exactly that game and offers an original direction (new characters, new story), without
   blocking the conversation and without fixed text. This is Rule F's family (the model words it); the platform keeps no fixed
   sentence for it. `rights_clear` at release (`release_policy.py:307`, `rights_ip.RightsEngine`, `rights_ip.py:382-389`) stays as the
   system's safety net, unchanged.
3. The reading is generic: no names of protected characters or brands, only a description (who/what, style, colours, layout). It is
   given to the model in the context as `attachments: [{id, reading | failed: <code>}]`. The reading text also goes through
   `RightsEngine` as text.

**Boundaries that stay (check only):** one reading per image (by sha256); a recorded consent and metadata stripped before the image
leaves (the policy of #765: `game_studio_art.py:8-10, 76, 173`); the owner's account only; a failed reading is said as a failure
(never "I saw it"), checked deterministically on the model's reply; money through the existing quote and reservation (a real
`B.quote(images=1)` is recorded as evidence **before** it is switched on; the cost per read is not measured today).

**Split (separate PRs; each new task has its own conversation, CLAUDE.md section 2 rule 8):**
- **P1** a reserved vision task (pattern of `screenshot_fix`): `RESERVED_TASKS`, a task class, a budget purpose, the image check of
  `reservation_worker.py:186`; tests with a fake gateway; negative controls. No `supervisor.py`, no `model_led.py`. Draft, off.
- **P2** consent, `strip_photo` and shrink, owner-only gate, one reading per sha256 at upload (`investor_app.py` and `attachments.py`),
  with the real quote in the evidence. Draft, off.
- **P3** (after #790 merges, part of stage B): the reading enters the model's context; the led turn no longer falls through on an
  attachment; the image catalog questions are skipped when a reading exists.
- **P4** the check that "I saw" appears only with a reading, and the IP behaviour proved with the real model on the owner's brief.
- Switching it on only after the owner says so.

Not verified: the reading's cost, the vision provider's privacy terms on the worker, and how `RightsEngine` reacts to such a description.
