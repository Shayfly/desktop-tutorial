# Design: a model-led intake conversation (owner account first)

Author: chief architect subagent, 2026-12-16. Read on main `3c172a0b` in a private worktree. Nothing was pushed,
nothing run against production, no paid call, no test run. PR #783 was read at `054ff233` (fetch only).
Line numbers are main `3c172a0b`; "≈" marks a line I cite from an earlier read and did not re-open.

**Decision in one paragraph.** Do not build a second conversation engine. On the owner's account the model is already
paid, on every turn its lane sends to a model, to return `{reply, proposals[{field,value,evidence}]}` (`omni_prod/intake/interpreter.py`,
`SYSTEM` ≈440, `validate_model_output` 617-710); the layer then discards that reply in most turns and pays a second
model (the writer) to reword the layer's own decision. Model-led mode keeps that ONE call, extends its contract with
`ready` and `asks`, lets its reply stand, and replaces the whole "conducting half" of
`ConversationSupervisor._requirements` (everything after the brief is saved, ≈2130-2383) with a small bounded
`_led_reply`. The deterministic layer keeps only: quote validation, writing the Brief, declared defaults, capability
truth, price, fingerprint, the approve action, the bounds.

**A Claude design bug, stated plainly.** PR #778 made the model a WRITER that may only word what the layer decided:
`free_conversation.check_words` (548-…) refuses a model reply unless it asks exactly the layer's open question
(`:588` "asks X, the layer holds Y open"). That kept every fixed question, gate and confirmation in charge and only
changed their wording. It was too narrow for what the owner asked ("רק שהמודל יעקוב אחרי הבריף מול הלקוח"). It also
doubled the paid calls per turn on his account (interpreter + writer).

---

## 1. What the turn path does today

Path: POST `/conversation` (`omni_prod/investor_app.py` ≈2873) → `ConversationSupervisor.turn`
(`omni_prod/conversation/supervisor.py:1167`) → `_turn_in_language` (1206): customer message stored (1245),
`classify_intent` (1248, def 151) → `_requirements` (1825) → `_fc_finish` (2556, called ≈1356) → assistant message
stored (1368).

`_requirements` has two halves. Reading half (1825-≈2114): A0 output routing, ONE model call
(`self._interpreter(...).interpret`, ≈1858-1864), `intake_agent.apply`, facts, images, `_gaps`, `briefs.save`
(≈2099-2103). Conducting half (≈2130-2383): decides what is said, asked and gated.

### The places that hold the customer

| # | Hold | Where | How the customer gets out today |
|---|---|---|---|
| a | catalog / detector question (`res.asked`, `gap_q`, `must_ask`, `open_material`, customer-only card) | supervisor ≈2052-2091, 2238-2262, ≈2335-2383 | a card button, or typed words read only against the question asked last turn |
| b | "רק לוודא" confirmation of a sensitive proposal | `_PROPOSAL` ≈1283-1310, `conversation_agent.confirm_questions` :399 | an explicit yes to that exact question |
| c | subject / business name / colour / main phone held before the summary | ≈2163-2178 (`no_subject`, `no_name`, `no_colour`, `no_phone`) | each has its own ask counter |
| d | contract question outside the catalog | `_contract_open` 1018, `_open_question_instead_of_gate1` 1033-1063, `approve_spec:1446`, `planning/feasibility.py:67-68`, `investor_app.py:3634` | only picture questions have a reader (`_picture_answer` 2845); every other id has none |
| e | gate 1 "כן, זה נכון" + canon tick, then gate 2 | `_gate1` 1079, `approve_spec` 1430, `_bind_execution_plan` 3257 (`spec_not_approved` 3293), POST `/approvals` 3467 | two buttons; typed text never approves |
| f | blockers: feasibility, unpriced item, admission | `_blocked_reply` 3696, `_unpriced_gate` 810, `_admission_block` 867 | buttons |
| g | the "עריכת הבקשה" form | action `edit_requirements` (1051) → `beginBriefEdit` (`omni_prod/assets/app.js:1694`) → POST discovery/answers | fill the form |
| h | model reply dropped | kept only while `listening` (2238-2244); writer refused by `check_words` | none |

### Exact cause of each screen

**Screen 1, the same question more than ten times.**
1. `discovery.requirements_text` writes the decision "persistence: none, source: customer" for EVERY game
   (`omni_prod/discovery.py:1534-1535`), whatever the customer said.
2. The brief's words "נשמרת במכשיר" are a strong storing cue (`omni_prod/persistence.py:28`:
   `'נשמרת', 'נשמרים', 'נשמר'`), so `P.resolve` returns `STALE` (`persistence.py:122`).
3. `product_architect.py:517` adds the question `persistence_stale`:
   "הבקשה עכשיו כוללת משהו ששומר מידע. האם האתר שומר מידע?".
4. `_open_question_instead_of_gate1`: the card for it is `content_only`, whose `ask_if` is false for a game
   (line 1045-1049), so it is asked in words and recorded as `contract_asked` (1054).
5. Nothing can answer it: `_picture_answer` reads only `d.PICTURE_QUESTIONS` (2855); a game has no field for it; the
   repeat counter is used only for picture questions (1056-1057). The question returns on every turn. No bound.
   PR #783's replay shows 8 of 8 turns with `contract_asked=persistence_stale` on main.

**Screen 2, the plan screen that cannot be approved.** `renderPlan` (`app.js:1958`) lists
`p.clarification_questions` (2020-2021): the same contract question. The blocker `spec_not_approved`
(`investor_app.py:3458`) prints `b_spec_not_approved` (`app.js:166`) with the yellow "כן, זה נכון" (2052-2055). That
button posts `/spec-approval` → `approve_spec`, which sets `feasible = False` because the contract question is open
(`supervisor.py:1446`) and answers with the same question (1505-1506). So neither typing nor the button can approve.
Typed "כן, זה נכון" is never an approval anywhere: only POST `/spec-approval` (`investor_app.py:3109`) stores
`spec_approved`. "המחיר: מאושר" is the price-quote pill; "לאשר ולהתחיל לבנות" is disabled by `!p.can_build`.

**Screen 3, the form and the raw key `category`.** `_discovery_view` (`investor_app.py:2256`) returns every answered
catalog field; `_WEB_ONLY` (`discovery.py` ≈299) does not exclude goal/screens/languages/content/style/color, so a
game shows 9. The colour question is `kind='text'` with `recommended='category'` (`discovery.py` ≈256-261).
`questionCard` (`app.js:1723`) puts the raw stored value in the textarea (≈1747) and, for a text question, the raw
`q.recommended` in "(נבחר: …)" (1750-1753). The server already sends `value_label`; the form does not use it.

**Screen 4, good model words then a fixed sentence.** The model's reply is the turn's reply only while `listening`
(2238-2244); otherwise fixed parts are appended or replace it, and a customer-only question strips the model's own
question (`_no_question`, 2261). The summary appears only when
`row.complete and gap_q is None and not no_subject and not no_name and not no_colour` (≈2179) and no contract
question is open, so the model's "עכשיו אני מציג סיכום" changes nothing.

### What the build consumes (must still be produced)

- A saved `Brief` with `d.complete(brief)` true (`discovery.py:1023-1026`: for a detector brief, no `open_material`,
  no contradiction, no `must_ask`). `_brief_prompt` refuses otherwise (`investor_app.py:3403` `brief_incomplete`).
- `d.build_prompt(brief)` (customer prompt + `requirements_text` binding block) → `ProductArchitect.compile` → a
  BuildContract with no material `unresolved_questions` (`investor_app.py:3634`).
- `intake.contract.build(brief)` (≈266) → `planning.feasibility.assess` (:61) buildable → architect plan, verified,
  saved per fingerprint; a stored `spec_approved` for that fingerprint (`_bind_execution_plan` 3257-…).
- An approval row binding brief revision + fingerprint, contract fingerprint, budget fingerprint
  (`investor_app.py:3500-3505`), consumed once by POST `/builds` (3604).
- Message metadata `asked` / `answers` / `contract_asked` is conversation state for the legacy readers only. The
  build does not read it.

---

## 2. Target design

### 2.1 Flag

`OMNI_INTAKE_CONVERSATION` gains a third value: `free_conversation.VALUES = ('off', 'owner', 'owner_led')`
(`omni_prod/intake/free_conversation.py:40`). `mode()` already raises on any other value (45-50). `enter(account_id)`
(63) sets the existing scope for both `owner` and `owner_led` and a new contextvar `_LED` only for `owner_led` and
the owner account; new `led() -> bool`. One flag, so the writer mode and the led mode can never both be chosen and
no second flag system is added. Default stays `off`. Turns that led mode does not cover (below) behave exactly as
`owner` does today.

Covered in v1: typed messages (no card `answers`, no attachments) before the first built version. Anything else
falls through to today's `owner` behaviour with `WARNING LED_FALLTHROUGH reason=<answers|attachment|has_version>`.

### 2.2 The per-turn model contract

One call per customer message, the existing interpreter call, prompt version `intake-prompt/9-led`.

Wire format: the existing keys are kept, two are added. The task's sketch names map as `say` = `reply`,
`facts` = `proposals`, `source_quote` = `evidence`. Renaming would fork `interpreter._parse`,
`validate_model_output` and the deployed worker's `salvage_reply` (`reservation_worker.py:404`, reads `"reply"`).

```json
{"reply": "what the customer reads, in their language, plain text",
 "proposals": [{"field": "<id from state.open or state.known>", "value": "<option id or text>",
                "evidence": "<the customer's own words, verbatim>", "confidence": "high"}],
 "asks": ["<ids from state.open that this reply asks about>"],
 "ready": false,
 "is_request": true, "product_family": "<as today>"}
```

State given to the model (extend `interpreter.contextual_user`, 320-388, under `led()` only; bound
`LED_CONTEXT_CHARS = 9000` through the existing `fit_context`):

| Key | Content | Source |
|---|---|---|
| `request` | the whole request, 2,000 chars | `brief.prompt` (existing `goal`) |
| `conversation` | last 12 messages, 500 chars each | `store.messages_for` |
| `known` | fields the customer set, with labels | existing `confirmed` |
| `defaults_in_effect` | fields holding a default, with labels | existing `assumed_not_confirmed` + `_label` |
| `open` | `[{id, about, options[{id,label}], sensitive, default_if_unanswered, asked, asked_out}]` | `d.must_ask(brief)` + `brief.open_material` + contract questions that have a card that applies or a reader |
| `platform` | `builds_now`, `not_yet` | `_platform_truth` (supervisor 76-82) |
| `cannot_build_here` | names of this request's blocked items | `interpreter._gate_state` (302-318) + feasibility findings |
| `not_recorded` | last turn's refused facts and why | stored `led.refused` |
| `summary` | `{shown, current}` | stored `led.summary_fp` vs `row.fingerprint` |

System addendum `LED_SYSTEM` (short; the full text is the implementer's, these are its rules):
1. You hold the conversation. Answer what was said. At most one question per reply, only about an item in `open`
   that is not `asked_out`.
2. A fact goes in `proposals` only with the customer's exact words. Never infer sign-in, payments or personal data.
3. When nothing important is open, or the customer wants to go on, set `ready: true` and write the summary yourself:
   what will be built, each decision, each `default_if_unanswered` you are relying on, what will not be built.
4. Never write a price, credits, a duration, a status, or that something was approved or started.
5. Never promise an item in `not_yet` or `cannot_build_here`. Say it is not built here and offer to go on without it.
6. A typed "yes" is not an approval. Say once that the button under the summary approves.

What the model must not do, and what enforces it:

| Must not | Enforced by |
|---|---|
| set a fact without the customer's words | `validate_model_output`: evidence must be a normalised substring (`normalize_for_evidence`) of the current message, or of `d.customer_text(brief)`; an older-message quote may only FILL an open field, never change a field with source `answer`/`message` |
| set `login`, `personal_data`, `access_scope` loosely | `lead.model_quote` (`omni_prod/intake/lead.py:1118`: one whole accepted sentence of the customer); in led mode the set is `lead.MODEL_READ + ('login',)` |
| write money or status | sentence dropped by `free_conversation._LEAD_FORBIDDEN` (:533), `ERROR LED_SAY_DROPPED kind=money_status` |
| promise what cannot be built | see 2.3 "capability note" |
| approve, price, start a build | it has no field for any of them; actions are attached only by the layer |
| ask for ever | bounds in 2.5 |

### 2.3 What the layer still does (and nothing else)

New pure module `omni_prod/intake/led.py` (constants, state builder, guards, history accounting) and one method
`ConversationSupervisor._led_reply`. No worker change: `execute_reservation` is generic
(`reservation_worker.py:155-240`, `complete_json(system=payload['system'], user=payload['user'], …)` at 211).

1. **Money.** The same path as today: `self._interpreter(...)` → `worker_route.ReservedWorkerInterpreter` →
   `budget.quote` worst case (`budget.py:152`) → `reserve` (443, key
   `intake:{account}:{project}:{request_key}:{digest}`) → the `omni-intake` RQ job → settle. Caps unchanged
   (`conversation_agent.MAX_COST_USD` 0.50 per conversation, the owner's `OWNER_INTAKE_SAFETY_USD` 50,
   `budget.py:707`). A retried request key returns the stored reply (`store.find_reply`, `investor_app.py:2903`).
   The writer call is NOT made in a led turn, so a led turn costs one call where an `owner` turn costs two.
   Led mode forces the model lane (no deterministic lane), so every typed message is one paid call.
2. **Write the Brief.** `intake_agent.apply` and `d.answer`, unchanged. Unquoted sensitive proposals are dropped,
   logged (`WARNING LED_FACT_REFUSED field=… why=…`) and returned to the model next turn in `not_recorded`. No
   "רק לוודא" round: nothing is stored that would make `_pending_confirm` or `_awaiting` fire.
3. **Close at `ready`** (`_led_close`): every remaining open item gets a declared default and the brief is saved:
   delegable non-sensitive items through the existing `delegate_rest` (`intake/agent.py:256`); sensitive items with
   the privacy-safe value and `confidence: 'declared_default'` (already honoured under this scope by
   `discovery.needs_customer`, ≈663-664) recorded through `_lead_close` (supervisor 3082) so `requirements_text`
   and the summary already print them; `open_material = []`. After this `d.complete` must be true, else
   `ERROR LED_NOT_COMPLETE missing=…` and failure F7.
4. **Capability truth.** After the save: `self._feasibility(row)` and `_contract_open(row)`.
   - Blocked and excludable items are recorded as exclusions and listed under "לא ייבנה" on the summary card.
   - **Capability note.** If the turn's findings name an item the model's reply does not name (checked against
     `build_readiness.display_name`), the message carries a platform note `led.not_built=[names]`, rendered as a
     labelled line under the bubble, once per item per conversation. It is not appended into the model's words and
     it appears only when the model failed to say it.
   - A contract question that has no card and no reader is a platform defect, never a question:
     `ERROR LED_CONTRACT_QUESTION_UNANSWERABLE id=…`, no approve action, one plain note, once per id (F7).
5. **Summary and actions** (2.4). 6. **Bounds** (2.5). 7. **Failures** (2.6).

### 2.4 Summary, editing, approval

- **Summary.** On accepted `ready`: the reply is the model's own summary prose (after the guards). The platform
  attaches a card built only from the Brief: decisions with labels, declared defaults under their own heading,
  "לא ייבנה", and the price the platform computed. `_gate1` (1079) is called for its fingerprint, canon and action;
  its text lines become the card's rows, and they are the reply only when the model's prose was refused or the
  model is down. The card is what is approved; the caption under the button says so.
- **Editing.** The customer says it in chat. The model returns it as proposals; the brief changes; the fingerprint
  changes; any approval of the old fingerprint is refused by the existing checks (`approve_spec` `current`, 1440;
  `brief_stale`; `approval_stale` `investor_app.py:3482`); `summary.current` becomes false and the model summarises
  again, in the same turn if it sets `ready`. The action `edit_requirements` is not emitted in a led turn. With the
  owner's yes (decision D2) the form becomes a read-only list.
- **End of the conversation.** ready → summary + card + approve. The full card is sent once per fingerprint; later
  replies while that summary is current carry only the approve action.
- **Approval rule (recommended).** One clear button. A typed "כן" never authorises a build. Reasons:
  (1) iron law 15: "אישור הוא פעולה נפרדת מהודעת שיחה, ואידמפוטנטי ללחיצה כפולה";
  (2) consent to spend must bind an exact brief fingerprint, contract fingerprint and price, and a chat word binds
  none of them (`investor_app.py:3500-3505`);
  (3) "כן" is also the most common answer to an ordinary question, so reading it as payment consent would start
  builds by accident. A typed "כן" must not loop either: the model answers once that the button approves, and the
  button is on that reply.
  Until the owner answers D1, slice 2 uses the two existing buttons unchanged. After his yes, slice 3 makes it one
  click (warehouse item 101, released 2026-11-18: `WAREHOUSE.md:27`, conditions and NC1-NC6 at 110-128).

### 2.5 Bounds (every loop)

| Bound | Value | Counted from | When reached |
|---|---|---|---|
| asks per open item | `LED_ASK_AT_MOST = 2` | stored `led.asks` of assistant messages | item marked `asked_out`; a third ask is stripped with `_no_question` and logged `LED_REASK_DROPPED`; the declared default applies |
| turns without progress | `LED_NO_PROGRESS_AT_MOST = 3` consecutive led replies that contain a question and recorded no fact | stored `led` metadata | `ready` is forced (`WARNING LED_FORCED_READY`): defaults closed, summary shown |
| model calls and money | existing caps (0.50 USD per conversation; daily; owner 50 USD) | `intake_reservations` | F5 |
| platform notes | once per item / per question id | stored `led.not_built`, `led.blocked` | not repeated |
| output | existing `MAX_OUTPUT_TOKENS = 5000`, one call, no retry | - | F4 |

The no-progress bound does not trust the model's own `asks`, so a model that under-reports cannot loop.

### 2.6 Failures: a plain message and a way forward, never a question

All reuse the existing texts and log lines of supervisor 2264-2294 (`model_unavailable`, `model_refused`,
`model_cut`, `model_garbled`; `ERROR INTAKE_MODEL_FALLBACK`, `ERROR INTAKE_PROVIDER_REFUSED`). In led mode each
also carries the action `show_summary` when a brief with a subject exists: a deterministic summary from the Brief
with declared defaults (the existing `_gate1` text) and the approve action. No model is needed to reach a build.

| Id | Failure | Reply | Also |
|---|---|---|---|
| F1 | model route off under the led flag (`intake_mode` not paid) | `model_unavailable` | `ERROR LED_MODEL_OFF` |
| F2 | no reply within the wait | `model_unavailable` | the reservation settles on its own; a resend is a new paid call |
| F3 | provider refused (no credit, revoked key) | `model_refused` | `INTAKE_PROVIDER_REFUSED` |
| F4 | not JSON, or the reply empty after the guards | `model_garbled`; validated facts are still applied | - |
| F5 | cap reached (call quoted above what is left, conversation closed) | `_closing_turn` text + the deterministic summary | fail closed before any call |
| F6 | model refusal text | as F4 | - |
| F7 | brief cannot be completed, or an unanswerable contract question | one plain note naming the point, once | ERROR line; no approve action |

---

## 3. Delete, bypass, keep

Nothing is deleted in slices 1-3. Deletion of the writer path (`free_writer.py`, `check_words`) comes only after
led is proven, as a declared deletion (`scripts/declare.py`) that the owner signs.

| Piece | In led mode |
|---|---|
| Reading half of `_requirements`, A0 routing, `apply`, facts, `briefs.save` | keep, unchanged |
| `classify_intent` routing of typed text before the first version | bypass: one line after 1248, `intent = 'requirements'` when `led()` and no `answers` and no version |
| lane choice | bypass: model lane always |
| Conducting half of `_requirements` (holds a, b, c, h) | bypass: `if FC.led(): return self._led_reply(...)` right after the turn's cost fields are set (≈2114), before `parts = []` |
| `_fc_finish` and the writer | bypass for a led turn (`turn.led`) |
| contract questions (hold d) | given to the model as `open` when answerable; else F7. Never `contract_asked` |
| `_gate1`, `approve_spec`, `_bind_execution_plan`, `/approvals`, `/builds` (hold e) | keep. Slice 3 composes them behind one click |
| feasibility, `_unpriced_gate`, `_admission_block` (hold f) | keep the computation; words come from the model, the card and the once-only note |
| edit form (hold g) | not offered; read-only after D2 |
| `Interpretation.to_dict` | add `ready` / `asks` only when set, so stored metadata is unchanged with the flag off |

**Flag-off identity.** Every new branch is behind `FC.led()`, which is false unless the value is `owner_led` AND the
account is the owner's. `off`, unset, `owner`, and any other account under `owner_led` must produce byte-identical
turns and stored metadata to main (test T11 below, in the pattern of
`test_f_off_unset_and_another_account_get_the_existing_intake_byte_for_byte` in `tests/test_free_conversation.py`).

---

## 4. Slices

Each is its own PR and conversation (CLAUDE.md §2 rule 8, 2026-12-12 path: changed-file tests, the negative
controls and the declaration guards locally; CI runs the suite).

### Slice 1: stop the owner's loop and the `category` leak (two small PRs, all accounts, no flag)

These are defects on main for every account, so they are fixed at the root and not behind the flag.

**1a. The unanswerable persistence question.** Take from PR #783 exactly the `product_architect.py` change (a game's
strong cue is not a storing capability: `strong_for_storing = () if _read_output_type(clean) == 'game' else strong`)
with its replay test. Add the class fix in `_open_question_instead_of_gate1` (1033): a question that has no applicable
card and is not in `d.PICTURE_QUESTIONS` is not asked a second time; `ERROR CONTRACT_QUESTION_UNANSWERABLE id=…`
and one plain statement instead. After 1a the yellow button works, because `approve_spec:1446` no longer sees an
open contract question.
- Must also be settled in 1a (capability honesty): `omni_prod/game_free/guard.py:21` forbids generated game code
  from touching `localStorage` and says "best score is kept for you". The owner's brief asks that progress be kept
  on the device. Read what the game kit really keeps. If it keeps only the best score, the summary must say so
  ("נשמר במכשיר: השיא בלבד"), not "לא שומר כלום" and not silence.
- Tests: the reconstructed football brief of #783 over 8 turns: no turn has `contract_asked`; the contract compiles
  with no `persistence*` question; a website with a storing cue still gets its question (unchanged).
- Negative controls: NC1 revert `strong_for_storing` (loop test fails); NC2 remove the once-only bound.

**1b. Raw option ids in the form.** `app.js` `questionCard` (1723-1756): for a text question whose stored value or
`recommended` is an option id, show the option's label ("לפי סוג העסק") and never the id; leave the textarea empty
with the current choice printed beside it, so saving the form does not turn the label into a new free-text value
(that would change the fingerprint). If an id has no label, show nothing and `console.error`.
- Test: browser test of the edit form on a game brief: the text `category` appears nowhere; saving without edits
  posts nothing. NC: restore `q.recommended`.

PR #782 (greeting/opener for the writer mode): do not extend it; led mode supersedes it on the owner's account.

### Slice 2: the model-led turn, existing two approval buttons (`owner_led`)

Files: `intake/free_conversation.py` (flag value, `led()`), new `intake/led.py`, `intake/interpreter.py` (state,
`LED_SYSTEM`, `ready`/`asks`, evidence rule), `intake/worker_route.py` (system and prompt version by mode),
`conversation/supervisor.py` (the three bypass points of section 3, `_led_reply`, `_led_close`),
`investor_app.py:_conversation_view` (2823: `mode: 'led'`), `assets/app.js` (card rows, once-only note,
`show_summary`).

Tests (`tests/test_led_conversation.py`; the real supervisor, store, brief repository, validator and reservation
path with the fake gateway already used by `tests/test_free_conversation_writer.py`; no permissive double at the
money or approval seam):
- T1 owner replay (the #783 fixture, 8 turns including "כן", "כן, זה נכון", "לא, רק במכשיר"): no two assistant
  messages equal, no `contract_asked`, no `asked`, a summary within 4 turns.
- T2 sign-in fact without a quote: not recorded, in `led.refused`, declared default on the card.
- T3 quote that exists only in an ASSISTANT message: refused.
- T4 older-message quote fills an open field; cannot change a customer-set field.
- T5 reply with a price or "אושר": sentence dropped, ERROR line.
- T6 reply promises sign-in while it is `not_yet`: platform note once; not repeated next turn.
- T7 the model asks the same item three times: third question stripped; no-progress bound forces the summary.
- T8 `ready` with open items: `d.complete` true, contract has no unresolved question, feasibility buildable, and
  after POST `/spec-approval` the real `_bind_execution_plan` passes.
- T9 edit after the summary: fingerprint changes; approving the old fingerprint is refused loudly; new summary.
- T10 F1-F7: plain text, `show_summary`, ERROR line; two failures in a row ask nothing.
- T11 flag identity (above). T12 an unknown flag value raises.
- T13 money: exactly one reservation per turn; same request key → stored reply, no second reservation; a quote
  above what is left → refused before any call.
- T14 typed "כן" after the summary: no `spec_approved` stored, no build, the reply carries the approve action.

Negative controls (`tests/negative_controls/led_conversation.json`, the format of `free_conversation.json`):
NC1 owner check removed from `led()` (T11); NC2 quote check off for sensitive fields (T2, T3); NC3 older quote may
override (T4); NC4 money/status guard off (T5); NC5 ask bound off (T7); NC6 `ready` does not close defaults (T8);
NC7 typed yes stores the approval (T14); NC8 a failure reply loses `show_summary` or asks (T10); NC9 unknown flag
value accepted (T12); NC10 led reply writes `contract_asked` (T1); NC11 stale fingerprint approved (T9).
Add the spec's cost to `scripts/nc_spec_costs.json` and check the shard plan; the 28 shards have little headroom
(AGENTS.md law 5). A 29th shard is not the implementer's call.

Fuzz (in the `test` job, seeded, 2,000 cases, bounded): random model outputs into `_parse` → validator →
`led.guard`: missing keys, wrong types, `ready: "true"`, 50 proposals, 100k-char strings, values outside the
options, quotes with niqqud / bidi marks / gershayim variants, quotes taken from assistant text.
Invariants: never raises; no sensitive field written without a customer quote; no digit or money word survives in
the reply; the fingerprint is unchanged when no proposal validated; at most one question survives.

### Slice 3: one approval (only after the owner's yes to D1)

Action `approve_and_build` on the summary; the client fetches the plan with the existing POST `/build-contracts`
(`investor_app.py` ≈3554) to show the platform's price on the card; unknown cost → no button, the card says why,
never 0. New endpoint POST `/approve-and-build` that only composes existing code in order: `approve_spec` → the
`/approvals` body (3467-3506) for the SAME `build_contract_id` whose price was shown → `/builds` with the client's
idempotency key. Any refusal is returned with its existing code and the summary is issued again. Acceptance and
controls: warehouse 101 conditions 1-6 and NC1-NC6, file `tests/negative_controls/one_approval.json`.
Discrepancy to report: condition 7 there says the 2 USD build cap stays; CLAUDE.md §6 (2026-12-12) removed it for
the owner's account. The later explicit rule governs.

### Slice 4: the form (after D2), then attachments in led mode

Read-only "מה הבנתי" list for led conversations (labels from `value_label`), no inputs. Then images and logo in a
led turn (today they fall through to the `owner` path).

### Real-model evidence before anyone but the owner gets it (needs D3)

Add `path=led` to the existing conversation rehearsal (the one cited in `conversation_agent.py` ≈50-56). Ten
scripted conversations: the football game; three websites, one asking for sign-in, one for payments; a game asking
for spoken commentary; a bare "אתר"; one in English; one edit after the summary; one that types "כן" ten times.
Record per conversation: turns, calls, settled USD summed from the reservations, p50 and p95 reply latency against
the wait, guard drops, refused facts, forced-ready, fall-throughs.
Pass: 10 of 10 reach a summary; no question beyond its bound; 0 money or status words; 0 sensitive facts without a
quote; nothing in `not_yet` promised without the note. The cost per conversation is REPORTED as measured (mean and
max). Today's `WRITER_CALL_MAX_USD` 0.05, `WRITER_CONVERSATION_CAP_USD` 0.50 and `WRITER_MAX_CALLS` 24
(`free_conversation.py:339-341`) are the author's estimates and are marked so in the code.

---

## 5. Risks and what I could not verify

1. **Latency.** The wait is `OMNI_INTAKE_WAIT_SECONDS`, default 8. A led reply is longer than today's (it can be a
   whole summary), so timeouts (F2) may be frequent with the first-choice model. Not measured. If p95 exceeds the
   wait, led needs its own longer bounded wait; I did not re-read how a late reading is picked up after `PENDING`.
2. **Honesty by regex is partial.** `_LEAD_FORBIDDEN` and the name check cannot prove a reply promises nothing
   false. The binding truth is the card and the once-only note, both built from the Brief and the feasibility check.
3. **Device save in games** (slice 1a): what the kit persists was not read. Until it is, a wrong line is possible.
4. **Mixed turns.** A conversation can alternate led turns and fall-through turns (cards, attachments). The
   fall-through turn stores `asked`; the next typed message is then read as its answer by the reading half. That is
   the intended behaviour, but it is not tested yet (add to T-set when slice 4 lands).
5. **`_gaps` in led mode.** It still runs in the reading half and still records `open_material`. I rely on
   `_led_close` clearing it at `ready`. I did not re-read `_gaps` in full; if it makes its own model call, that
   call must be counted in T13.
6. **Every message is a paid call** in led mode (no deterministic lane), with a larger context; one call per turn
   instead of two. The net cost per conversation is unknown until measured. The only numbers in the code are the
   2026-11-19/25 rehearsal figures in `conversation_agent.py` comments, for a different prompt.
7. **Prompt change for the shared interpreter.** `LED_SYSTEM` must be an addendum selected by mode, and the
   flag-off payload must be byte-identical (T11 covers the stored turn; add an assertion on the payload's sha256).
8. **Not available to me:** the owner's exact brief and screenshots (I used the reconstruction in #783), the
   production flag values, real model behaviour. No test was run for this design; every "does" above is from
   reading code.
9. **`category` for a game** means "by the type of business", which is meaningless for a game. Slice 1b fixes the
   leak of the id, not the default itself.
10. PRs #782 and #783 touch `supervisor.py` and `free_conversation.py`; slice 2 will conflict with whichever
    merges first.

---

## 6. Decisions that are the owner's

**D1. One approval instead of two, on your account, in the model-led conversation.** The summary in the chat gets
one button: it confirms the request and spends the credits shown and starts the build. Typing "כן" does not start a
build. Yes / No.
Recommendation: **Yes.** It is your instruction of 2026-11-18 (warehouse 101, already released). The approval stays
a click because money consent must be tied to an exact request and price and must be safe against a double click.
If No: slice 2's two buttons stay ("כן, זה נכון", then "לאשר ולהתחיל לבנות").

**D2. The "עריכת הבקשה" form in this mode becomes a read-only list; changes are made only in the chat.** Yes / No.
Recommendation: **Yes.** Two editors for one request is where the form and the conversation drift apart. If No: the
form stays editable (with slice 1b's label fix) and every form save re-issues the summary.

**D3. A measured run with the real model before anyone else gets this: ten scripted conversations through the
existing paid path.** Worst case 10 × 0.50 USD = 5.00 USD (the existing per-conversation cap); expected far less
(estimate, from the 2026-11 rehearsals: 0.03-0.04 USD per conversation on the first-choice model). Yes / No.
Recommendation: **Yes.** Without it the cost per conversation and the timeout rate stay guesses.

Not asked, because no change is proposed: no new provider, no schema or migration, no pricing change, no deletion.
