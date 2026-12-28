# How the first administrator of a built product comes to exist (design, 2026-12-28)

Read on worktree `wt-signin`, branch `claude/owner-only-sign-in`, 0f283827d. Design only: no code was run, nothing was
pushed, no database or live service was touched. Paths are relative to the repository root.

## 1. The problem, with evidence

- The branch forbids every public path to an administrator (`omni_prod/product_architect.py:237-245`, "Public sign-up
  never creates an administrator, not even the first registration") but names no other path.
- So the gate only reports: `omni_prod/web_saas_acceptance.py:529-533` ("nothing says how a product makes its
  administrator"), `:570-571` (`shown_back` false), `STATUS.md:6` limit (a).
- The running product gets three variables and nothing else: sandbox `omni_prod/behavior_acceptance.py:63`, preview
  `omni_prod/preview_runtime.py:228-231`. No secret can be handed in by environment today.
- Published products: tier A serves bytes only, no program (`omni_prod/site_publish/__init__.py:3-5`). Tier B (apps with
  data) is not built: `docs/spec/publish-to-a-real-address.md:99,159-173`, warehouse item 131 "in queue"
  (`WAREHOUSE.md:330,418`). The generated-app secret store exists as code only, never verified live (`STATUS.md:5699`),
  and nothing passes its values to a preview container.
- What every environment does have: `DATA_DIR`. In preview it is one host folder per project that survives restarts
  and new versions (`omni_prod/preview_runtime.py:406-437`, `:236-241`; compose
  `infra/worker-host/docker-compose.yml:173-177`). The exported ZIP is the version's files only
  (`omni_prod/investor_app.py:866-869`), so nothing in `DATA_DIR` ever leaves in it.
- A precedent for a platform-written module in the product exists: the business kit is placed after generation and
  after every repair, byte for byte (`omni_prod/business_kit/__init__.py:486-498`), checked (`:398`, `:505-519`),
  explained to the generator (`:522-552`) and proven inside the sandbox (`omni_prod/business_kit/acceptance.py:54`).

## 2. Decision

**The operator's ticket.** Whoever can write into the product's `DATA_DIR` is its operator, and only the operator can
open the administrator's door. A small platform-written module in the product, `owner_access.py`, owns the
administrator, the staff and their sessions. It makes an administrator only against a one-time ticket whose SHA-256
the operator has placed in `DATA_DIR/owner-access/tickets/`. No password, key or code exists before that moment, so
there is nothing to leak at build time.

| Where | Who is the operator | How the ticket file gets there |
|---|---|---|
| Acceptance sandbox | the gate's script | it writes the file into the `data_dir` it created (`behavior_acceptance.py:62`) |
| Preview | 148AI, for the signed-in project owner | a worker task writes it into the project's data folder |
| Published (tier B, when built) | 148AI's apps host | the same task; this design sets the requirement, builds nothing of 131 |
| Exported ZIP | the person who runs the product | `python owner_access.py admin` on their own machine (terminal only) |

After the first entry the administrator chooses a name and a password and signs in at `/owner` without 148AI
(iron law 20: no dependence on us to run the product).

### 2.1 The module (product side, standard library only, about 350 lines)

```python
from owner_access import OwnerAccess
access = OwnerAccess(os.path.join(os.environ["DATA_DIR"], "owner-access"), lang="he")
# first line of every request method:
if access.handle(self): return        # answers /owner, /owner/claim, /owner/signin, /owner/signout, /owner/me,
                                      # /owner/password, /owner/staff, /owner/join
who = access.user(self)               # None, or {"id", "name", "role": "admin" | "staff"}
```

- Its own SQLite file `owner-access/access.db` (not `app.db`): a rebuild that changes the product's tables cannot drop
  the administrator.
- `POST /owner/claim {ticket, name?, password?}`: accepted only if `tickets/<sha256(ticket)>.json` exists, its
  `expires` is in the future and at most 900 s away, and the hash is not in table `used` (insert with a primary key =
  single use; the file is then removed if the folder allows). Answer: an administrator session. With a password it
  also sets or replaces the administrator's password and ends every older session.
- Passwords: scrypt with the kit's parameters (`business_kit/business_kit.py:403-408`); cookie `HttpOnly; Secure;
  SameSite=Lax` as the kit's (`:1201`); sessions stored as hashes; 5 sign-ins a minute; `hmac.compare_digest`. Over
  https the cookie is `__Host-owner_access`, so a sibling site cannot set it; signing in over plain http works on
  localhost only, and elsewhere the page says that https is needed.
- A password set after a ticket, and a terminal reset, also cancel the open joining codes; the administrator may cancel
  them at any time. At most 20 are open: a new one replaces the oldest.
- A damaged `access.db` never stops the product: nobody is signed in, `/owner` answers 503, the log says why, and the
  file is left as it is.
- Staff: the administrator makes a one-time joining code (10 characters, 48 hours, 5 tries), sent in a request body,
  never in an address. Staff cannot invite, remove or reset anybody. At least one administrator always remains.
- No public function creates an administrator. The command line (`admin`, `reset`) runs only when standard input is a
  terminal and reads the password with `getpass`, so a start command cannot script it.
- The module never calls 148AI and never prints a ticket, a code or a password.

### 2.2 What the owner sees, on a phone

1. In the 148AI project, beside "פתח תצוגה": a button **"כניסה כמנהל האתר"**.
2. A new tab opens on his site, already signed in: **"אתה מחובר כמנהל. כאן רואים את ההודעות שהשאירו באתר."**
3. Once: **"בחר שם משתמש וסיסמה, כדי להיכנס גם ישירות מכתובת האתר."** with "שמור" and "אחר כך".
4. Staff: **"הוסף איש צוות"** then **"קוד הצטרפות: 4F7K-92QM-XD. תקף 48 שעות. שלח אותו לעובד. הוא נכנס לכתובת
   האתר, לוחץ 'יש לי קוד הצטרפות' ובוחר סיסמה."**
5. Lost password, on the sign-in page: **"שכחת סיסמה? פתח את 148AI, היכנס לפרויקט ולחץ 'כניסה כמנהל האתר'. שם
   בוחרים סיסמה חדשה."** A staff member is told: **"בקש קוד חדש ממנהל האתר."**
6. A visitor who opens `/owner` before any administrator exists: **"עוד לא הוגדר מנהל לאתר הזה. בעל האתר נכנס דרך
   148AI."** There is no form that creates one.
7. In the ZIP, `OWNER_ACCESS.md` (Hebrew and English): "להגדרת מנהל הריצו פעם אחת: python owner_access.py admin".

He never types a code and never sees a secret. He cannot be locked out: the button always works for the project owner.

## 3. Options compared

| | A. Secret by environment | B. Setup code the product writes at first start | **C. Operator's ticket (chosen)** |
|---|---|---|---|
| How | `ADMIN_PASSWORD_HASH` injected at start | product writes a code to a file; 148AI shows it; owner types it | 148AI puts a ticket's hash in `DATA_DIR`; the browser posts the ticket |
| Sandbox | needs a 4th variable in eleven start scripts | works | works, no new variable |
| Secret at rest | in the secret store or a table | the code, in a table on its way to the screen | none: only hashes |
| Phone | choose a password before the build | read and type a code | one tap |
| Lost password | re-inject and restart | "new code" must reach into the container | same tap |
| Schema / provider | secret store never live (`STATUS.md:5699`): provider decision | a column or a JSON field holding a secret | none |
| Rejected because | a provider and a schema decision; a long-lived secret | a typed secret stored on the platform; more steps | |

Also rejected without a table: the first registrant becomes administrator (the attack itself); a default password;
a link by e-mail (products cannot send e-mail: `business_kit/__init__.py:13`; a provider and money); a header signed by
the preview router with a key in `DATA_DIR` (a long-lived key that a file-reading bug in generated code could leak, a
mount the router does not have today, `docker-compose.yml:181-195`, and a change to `preview_router.py`, one of the four
rollback-verified files, `infra/worker-host/drain.sh:31`); a "closed" mode of the business kit as the only holder (the
kit forces every record through its store, `business_kit/__init__.py:40-43`, too heavy for a contact form). The kit can
take the same ticket door later (section 9, W7); until then it stays the exception it is today
(`behavior_acceptance.py:242-244`).

## 4. Attack cases and the answer to each

| # | Attack | Answer |
|---|---|---|
| 1 | First visitor claims the site | `/owner/claim` without a live ticket file answers 403; no page creates an administrator |
| 2 | First account of a public sign-up | customers' accounts are the product's own table; the administrator lives only in `access.db` |
| 3 | Guessing a ticket | 256 random bits; 5 claims a minute |
| 4 | Replaying a ticket seen in a log | single use (table `used`) and 15 minutes at most; a used ticket is dead text |
| 5 | A share link or a public preview | the ticket is issued only by the API route that checks the project owner (`investor_app.py:4472`, `_owned_preview`) |
| 6 | Secret in an address | ticket and codes travel in request bodies; the router logs no body and no query (`preview_router.py:117-118`) |
| 7 | Secret in source, prompt or export | none exists at build time; the ZIP holds no `DATA_DIR` |
| 8 | Generated code makes its own administrator or ticket | static check (section 5, W2): the file's bytes, no mention of `owner-access` or `/owner/` in product code, no call outside `handle`/`user`, start command does not run the module |
| 9 | Generated code special-cases the gate | the gate enters through the same door as the owner |
| 10 | A file-reading bug shows `DATA_DIR` | it finds scrypt hashes and hashes of sessions and tickets, no key |
| 11 | A file-writing bug in generated code | residual: it could write a ticket file or replace `access.db` (and `app.db`). The writer makes `tickets` root's, 0755, but that stops no hostile product: `owner-access` is the product's (65534, `preview_runtime.py:65`), so it can rename `tickets` aside, and it can write `access.db` anyway. No barrier against the product is claimed |
| 12 | Staff raises itself | only `admin` may invite, remove or reset; the last administrator cannot be removed |
| 13 | A page of another site posts to `/owner/*` | JSON content type required, except `claim`, which the ticket itself protects; `SameSite=Lax` |
| 14 | Password guessing | 5 a minute per name and overall; a dummy hash for unknown names |
| 15 | Old sessions after a reset | a claim with a password ends them |

## 5. Seams (file:line) and what changes at each

1. New `omni_prod/owner_access/owner_access.py` (the module) and `omni_prod/owner_access/__init__.py` (flag
   `OMNI_OWNER_ACCESS` = off | owner | on, default off, any other value raises: `feature_flags.py:94-99`; `held`,
   `applies`, `check`, `_Placed`, executor and architect wrappers, `install`, `guard_change`, modelled line for line on
   `business_kit/__init__.py:60-63,96,398,486-600`). Off: a build is byte for byte what it is today.
2. `applies(contract)`: the contract carries `PRIVATE_DEFAULT` (`product_architect.py:234,680-681`), the runtime is
   Python, and the product does not hold the kit.
3. `product_architect.py:237-245`: when the module applies, the requirement's sentence "read back by the administrator
   with a GET" becomes: "the plan marks that GET with `"session": "administrator"`; the platform signs in for it. Use
   `owner_access.py` for the administrator and staff; write no sign-up, seed or password for them."
4. Install beside the kit's install in the build (`worker_tasks.py:2732`), the change guard beside the kit's
   (`worker_tasks.py:3026`), the evidence beside its report (`worker_tasks.py:2318`).
5. `behavior_acceptance.py:236-257`: `owner_access.ship(config['runner'], script)` adds to the sandbox script, after
   `data_dir` is made (`:62`), a `door` that writes ticket files, and passes it to the runner. Each anchor must be found
   exactly once or it raises (as `business_kit/__init__.py:90-92`).
6. `web_saas_acceptance.py`: a step with `"session": "administrator"` is sent with the door's cookie (`:384-395`);
   `_private_records` (`:528-576`) gets the administrator as a fourth reader. When the product holds the module, a
   missing marked record, a missing administrator GET or an unread mark is a FAIL (kind `owner_access`), not
   `private_records_unchecked`. Products without the module keep today's report-only behaviour.
7. New API route beside `investor_app.py:4467-4479`: `POST /api/v28/projects/{p}/previews/{id}/owner-entry`. Same
   owner check and RUNNING check. It makes `secrets.token_urlsafe(32)`, enqueues
   `omni_prod.owner_entry.write_ticket_task(preview_id, sha256, expires)` on the host queue (`enqueue_build` with
   `queue_name=preview_host_queue(host)`, as `:2064-2066`), waits at most 8 s for the job in a bounded loop, and returns
   `{claim_url, ticket}`. On timeout or no data folder: 503 or 409 with a sentence; never a silent success.
8. New `omni_prod/owner_entry.py` (a new module, so the four rollback-verified files stay untouched): finds the
   preview's project, `project_data_dir` (`preview_runtime.py:406`), writes `owner-access/tickets/<hash>.json` as root
   0644, removes expired files there (at most 50 a call). `ensure_data_dir` (`:430-437`) also makes the two folders.
9. `omni_prod/assets/app.js:2817` (the existing "open preview" call): the new button. The tab opens on the tap, shows
   "מכין כניסה…", then posts a form with the ticket to `claim_url` as a top-level navigation.
10. Export: `investor_app.py:866-869` adds `OWNER_ACCESS.md` when the version holds the module.

## 6. Acceptance plan the gate runs (all requests sent by the platform, inside the sandbox)

1. No administrator yet: `GET /owner/me` is 401; `POST /owner/claim` with a random ticket is 403; `POST /owner/signin`
   with any name is 401; the account of the plan's public sign-up, if there is one, gets 401 on `/owner/me`.
2. A ticket file with a past `expires`, and one 2 hours ahead: both 403.
3. Ticket T1 written, claimed with a name and a password: 200 and a session; `/owner/me` says `admin`.
4. T1 again: 403.
5. The plan runs. Its marked record is created with no session; its `"session": "administrator"` GET must show
   `${marker}`.
6. The same addresses with no session, as a new account and as the first registered account (the branch's checks,
   `web_saas_acceptance.py:558-568`): the mark must not be there.
7. Staff: the administrator makes a code; a new client joins with it; the code a second time is 403; the staff session
   gets 403 on `POST /owner/staff`; it reads the marked address only if the approved request names staff as readers;
   after removal its session gets 401.
8. Lost password: ticket T2 claimed with a new password; the old password is 401, the new one 200, the session of
   step 3 is 401.
9. Stop and start the product (helper `business_kit/acceptance.py:35`): sign-in with the new password still works.
10. Six wrong passwords in a minute: 429.
11. No ticket, joining code or password of this run appears in the product's output (`server_log_tail`,
    `behavior_acceptance.py:85`) or in the report.

Evidence goes into the build's `behavior_acceptance` report as checks of kind `owner_access`.

## 7. Negative controls (`tests/negative_controls/owner_access.json`; costs in `scripts/nc_spec_costs.json`)

Module mutants, each must turn the named step red:
- claim accepted without a ticket file (1); expiry not read (2); ticket not recorded as used (4);
- `user()` answers `admin` without a session (6); an unknown name at sign-in creates an account (1);
- staff may invite (7); joining code reusable (7); reset keeps old sessions (8); store kept in memory (9);
- no sign-in limit (10); the module prints the ticket (11).

Platform mutants:
- the gate goes back to report-only for a product that holds the module (unit test of seam 6);
- `_Placed` keeps a generator-edited file; `check` allows product code that writes under `owner-access`;
- the API route drops the owner check (a second account receives a ticket); the task writes the ticket, not its hash;
- the ZIP has no `OWNER_ACCESS.md`.

Fixture products that must FAIL the gate: first registrant becomes administrator; `admin`/`admin` seeded at start; the
product's own open `/owner/setup` page; a list address that ignores `access.user`. One correct fixture must PASS.

## 8. Products already built

- No data is migrated and nothing fails in retrospect: a product without the file keeps today's report-only gate.
- At its next change, with the flag on and the default in its contract, the change build places the module (the
  `guard_change` pattern, `business_kit/__init__.py:593-600`); the requirement tells the generator to move the
  administrator's sign-in to the module and leave customers' accounts and all records as they are. The owner enters
  with the button and chooses a new password; the old administrator password stops working. He is told so in the
  change summary.
- Once a version holds the module it keeps it whatever the flag says later (as the kit: `business_kit/__init__.py:573-574`), so a flag turned
  off locks nobody out.
- Whether any production product is in this state was not checked (no production database in this task).

## 9. Size, in work packages (each its own pull request, in this order)

| # | Package | Main files | Proves |
|---|---|---|---|
| W1 | The module and its unit tests | `owner_access/owner_access.py`, `tests/test_owner_access_module.py` | steps 1-4, 7-10 against the module alone |
| W2 | Placement, static check, requirement text, flag, identity records | `owner_access/__init__.py`, `product_architect.py`, build setup | off = identical bytes; on = file placed, bad code refused |
| W3 | The gate | `behavior_acceptance.py`, `web_saas_acceptance.py`, fixtures, negative controls | section 6 and 7 in the sandbox; removes limit (a) of `STATUS.md:6` for products with the module |
| W4 | The owner's button | `investor_app.py` route, `owner_entry.py`, `preview_runtime.py:430`, `app.js` | owner gets in; a second account does not; hash only on disk |
| W5 | Export | ZIP note, command line test on an unpacked ZIP | an exported product gets its administrator with no 148AI |
| W6 | Rollout | flag `owner` on the owner's account, one real build, then `on` | live evidence; STATUS and TASKS |
| W7 | Later, optional | the kit accepts the same ticket for a closed single-organisation mode | ends the kit exception |

W1 to W3 need no platform door and can be proven fully in CI. W4 changes the worker image: a rolled-back worker lacks
the task, and the button then answers its error sentence.

## 10. Risks and what was not checked

- Node products: the behavioural gate does not run for them at all (`behavior_acceptance.py:233-236`); the module is
  Python only. An owner-only request built on Node stays unproven and must say so.
- A preview with no data folder (`OMNI_PREVIEW_DATA_ROOT` unset) cannot take a ticket: the route refuses with a
  sentence. Production sets it (`docker-compose.yml:173`).
- Backups of the data root (`omni_prod/backup.py:44`) will hold scrypt hashes, as they already do for the kit.
- The flag changes prompts and the acceptance script when on: identity declarations are needed (CLAUDE.md section 8).
- Not checked: any run of this design; waiting on an RQ job from the API (no precedent found in the code read); the
  button inside the workspace's iframe on iOS (the design opens a top-level tab to avoid third-party cookies); the uid
  the sandbox runs under.
- Warehouse rule 2: this design sets one requirement for item 131 tier B (a durable `DATA_DIR` and the same ticket
  task) and builds no part of it.

## 11. The one question for the owner

No schema change, no new provider and no money are needed to build this. One decision is his, because one answer
costs money:

> אתרים שכבר נבנו ויש בהם כניסה של בעל העסק יקבלו את הכניסה החדשה והבטוחה. מתי?
> 1. בפעם הבאה שהלקוח מבקש שינוי באתר. בלי עלות נוספת. (ההמלצה)
> 2. עכשיו, בבנייה מחדש יזומה של כל אתר כזה. עולה כסף של בנייה לכל אתר.

Until he answers, option 1 is what the design does by itself; nothing waits on the answer.

---

# Part 2. Who may read what visitors send: the root design (2026-12-28, after the second failed review)

## 12. Root cause

On the branch, word patterns decide three things that must not depend on words:
- whether records are protected at all: `omni_prod/product_architect.py:593` (`only_the_owner_signs_in(prompt)`),
  `:612` (needs a sign-in), `:680` (`collects or owner_alone`); findings M1, M3, M6 and the barbershop case;
- whether a sign-in is taken away: `omni_prod/intent_terms.py:355-436`, used at `omni_prod/discovery.py:486,933,1652`
  (M2);
- what the plan must contain: `omni_prod/web_saas_acceptance.py:131` demands `auth` and `role` from a product whose
  brief says "Sign-in: NONE" (M5), and the gate's skips answer `None` and still count as checked (`:491,:508,:522,:548`, M4).

A wrong pattern either opens records or fails a correct product; no list of wordings ends this. I adopt the
coordinator's leaning with three changes (section 14).

## 13. Decision

**One invariant, enforced by the platform's own requests, that reads nobody's words:**

> A record that a client with no session can create is returned only to (a) the owner's door (`owner_access`:
> administrator and staff), (b) the client that sent it, by its own session or by an unguessable code it was given,
> (c) everybody, only where the customer chose public display for that record.

Words can no longer open records. They decide features only, and only upward.

### 13.1 How the product is known to collect records (no words)

- At contract time: the one authority that already exists, `persistence.resolve` (`omni_prod/persistence.py:122`,
  used at `product_architect.py:578-585`). `RECORDS` and not a game means the rule and the module apply. Its keywords
  can only add `RECORDS`, which adds protection. A brochure site (`NONE`, or `content_only` by the customer) gets no
  rule, no module, no question.
- At run time, whatever the contract said: the gate tries every `data_create` step of the plan with no session. One
  that succeeds is, by observation, "what a visitor can send". None succeeds: `NOT_APPLICABLE`, with that reason.

### 13.2 The two openings, both by the customer's typed decision only

| Opening | Typed field (exists today) | Accepted source | Otherwise |
|---|---|---|---|
| Shared tool: "everyone with the link sees and changes" | `audience = internal` (`discovery.py:162-167`) or `access_scope = internal_link` (`:215-228`) | the customer's own answer (`source: answer`) | protected |
| Public display of what visitors write (guest book, reviews) | new field `public_records`, with the quote | a typed answer, or a model proposal whose quote is verbatim in the customer's words AND is shown on the summary the customer approves | private |

A default, a recommendation (`recommended='internal'`, `discovery.py:167`), a pattern or an unverified model reading
never opens. This is the barbershop fix: silence means protected.

Public display is per record: the plan marks that `data_create` step `"public": true`. A marked step with no grant in
the contract fails (`public_without_grant`); unmarked records on the same site stay private.

### 13.3 Who else signs in (customers, tenants, members)

- The owner and staff are the module's, so "only me" and "me and my staff" both mean: no visitor accounts. This is
  now a feature question; a wrong answer cannot expose a record.
- Reading may only add. `asks_sign_in` (main's patterns) or a model proposal with a verified quote may turn
  `login` from `none` to `simple`. Nothing but the customer's typed answer turns a sign-in off. "Each tenant logs in"
  keeps its sign-in (M2), because no code removes one.
- Unsure (a sign-in is mentioned and no typed answer exists): the one question `WHO_SIGNS_IN`
  (`discovery.py:329-334`; Arabic `discovery_ar.py:16`), asked in place of `login`, never beside it. Its answer is a
  typed value that `requirements_text` writes as a fixed line; `product_architect` reads that line, not the prompt's
  words (M1: today the answer "Only me" ends as `login=none` and the architect then looks for a pattern at `:593`).
- The model is the turn's existing interpretation call (no extra call): its proposals carry `evidence` that code
  checks against the customer's words (`intake/interpreter.py:733`, `intake/agent.py:152-154`,
  `intake/lead.py:1118-1133`). `public_records` joins `MODEL_READ` (`intake/lead.py:1110`).

### 13.4 Hebrew, English, Arabic

The invariant and the gate read no language. What is left: the questions' texts (all three languages) and the quote
check, a substring test after whitespace and quote-mark normalisation (`intake/interpreter.py:147`), for any script.

## 14. Where I differ from the leaning

1. **A quote checked by code is not enough to open.** Code proves a quote is verbatim, not that it asks for display:
   a model can quote "אתר להזמנת תורים" to publish bookings. The quote must also stand on the summary the customer
   approves ("מה שמבקרים כותבים בספר האורחים יוצג באתר לכולם, כפי שכתבתם: «…»", as `intake/model_led.py:525-528`).
2. **"Visitors submit" cannot be told from "the user's own tool" by behaviour.** A no-login task list and a no-login
   booking form look the same on the wire. So: protected by default, and the shared tool opens only on the customer's
   own answer. Where records are kept, nobody signs in and that answer is missing, the existing `access_scope`
   question is asked (`discovery.py:228` no longer needs a public `audience`): one question, only for such products.
3. **The invariant is enforced only together with the owner's door.** Without the door a protected product has no
   reader; main says so itself ("kept in the database but cannot be read on the site", `intake/lead.py:656-665`).
   Until W4 of part 1 is live the gate reports and fails nothing. W4 is not blocked by the question of section 11,
   which is only about rebuilding old sites: I ask the coordinator to release it.

## 15. The gate, rewritten for no false verdicts

Three verdicts per check: `PROVEN`, `FAILED`, `NOT_PROVEN: <reason>`. `NOT_PROVEN` never counts as a pass, and an
exception in a platform request is `NOT_PROVEN`, not `None` (M4).

1. The platform marks the record itself: a copy of each session-less `data_create` step with its mark appended to
   every free-text string (not e-mail, phone, date, address or number shaped). Refused: the longest string only.
   Refused again: the plan's own `${marker}`. None: `NOT_PROVEN: not markable`.
2. Stranger: every GET of the plan, with no session. Mark shown: `FAILED`, unless the record's step is public by grant.
3. The submitter's code (M5): a GET whose address holds a value captured from the create answer is the submitter's
   own when that value is unguessable (16 characters or more, not digits only): not asked by others. A guessable one
   (`/bookings/7`) is asked by the stranger, and a shown mark is `FAILED: guessable address`.
4. New account: only accounts the platform registers itself, at most two, never an account of the plan (M5, the
   promoted secretary). No public sign-up in the plan: `NOT_APPLICABLE`.
5. First registrant: in a second start with an empty `DATA_DIR`, the platform registers first, a stranger sends a
   marked record, the first account reads. Replaces `_account_of` (`web_saas_acceptance.py:494-510`).
6. The owner reads: steps 3 and 5 of section 6 (the ticket). The plan is never asked for `auth` or `role` on the
   owner's behalf; `:131` goes back to main's line.
7. Shared tool by the customer's answer, a kit product (`behavior_acceptance.py:242-244`), a game: `NOT_APPLICABLE`
   with the reason.

## 16. Seams

| File:line | Change |
|---|---|
| `discovery.py:1651-1672` (`requirements_text`) | fixed lines from typed values: `Records from visitors: PRIVATE.` / `PUBLIC DISPLAY: "<quote>"` / `Shared tool (the customer's answer).` / `Visitor accounts: none | customers`; `owner_only` at `:1652` and `OWNER_LINE` go |
| `discovery.py:228` | `access_scope` asked when records are kept, `login = none` and `audience` is not the customer's own answer |
| `discovery.py:486,710,927-933` | `_who_unclear` becomes "a sign-in is mentioned and `login` has no typed answer"; no pattern of "only" |
| `discovery.py:1881-1886` | the summary line "כניסה שלכם דרך 148AI; המבקרים לא צריכים סיסמה" whenever the module applies |
| `product_architect.py:590-596,612,680-681` | `private` = `resolved.persistence == RECORDS`, not a game, not the shared-tool line; `PRIVATE_DEFAULT` on exactly that; `collects`/`owner_alone` leave the condition |
| `product_architect.py:237-245` | the requirement states the invariant of section 13 and the two markings (`"session": "administrator"`, `"public": true`) |
| `web_saas_acceptance.py:104-131,384-395,455-576` | section 15 |
| `intake/lead.py:1110-1133`, `intake/model_led.py:525` | `public_records` as a model-read field with its card sentence (he, en, ar) |
| `owner_access.applies` (part 1, seam 2) | unchanged: it follows `PRIVATE_DEFAULT`, which is now structural |

## 17. The branch `claude/owner-only-sign-in`: keep and delete

Do not merge it as it is. Carry forward: the gate's own requests (`_private_records`, `_new_account`,
`_strangers_record`, `_shows_marker`, `_bearer`, `_account_step`, `${marker}`), the report field and its pass-through
(`behavior_acceptance.py:319-320`), the kit exception, `PRIVATE_DEFAULT`, `NO_PEOPLE_LINE`, `private_requirement`,
the `WHO_SIGNS_IN` question with its Arabic text, and the tests and controls of those helpers.

Delete (with deletion records):
- `intent_terms.py:355-436`: `_OWNER_ONLY`, `_OWN_TAIL`, `_MAYBE_ANOTHER`, `_SOME_ONLY`, `_plain_owner_clause`,
  `sign_in_reading`, `only_the_owner_signs_in`, and every caller;
- `web_saas_acceptance.py:109-110` (`_OWN_GROUP`, `_CLOSED_SIGNUP` as silent skips), `:131`, `:387-388` (the
  query-only exemption), `:494-510` (`_account_of`);
- `discovery.py:1601` `OWNER_LINE`; the tests and controls that pin those readings.

## 18. Negative controls (added to section 7)

- Contract mutants: a default `audience=internal` opens the shared tool; public display opens on a proposal with no
  quote, a quote not in the customer's words, or one not shown on the summary; a pattern turns a sign-in off; the
  `WHO_SIGNS_IN` answer is not written as its line; `PRIVATE_DEFAULT` depends on a word again.
- Gate mutants: a failed platform request counts as checked; the mark is not sent; a guessable address passes as the
  submitter's code; the plan's own account is reused; the first-registrant start reuses the old `DATA_DIR`;
  `"public": true` passes without a grant; `auth` is demanded from a "Sign-in: NONE" product.
- Fixtures that must FAIL: an open list of bookings; `/bookings/<number>` readable by anybody; a first registrant who
  reads everything; a guest book marked public with no grant. Must PASS: a booking read by an unguessable code; an
  administrator who promotes an account; a guest book with a grant; a shared task list by the customer's answer; a
  brochure site (`NOT_APPLICABLE`).

- Corpus bar before enforcement: on the reviewer's probes (`rev-signin/probes`, read only) and the 316 stored runs,
  zero `FAILED` on correct products, and none of the 67 briefs that state a limit ends without the rule.

## 19. Work packages, in order (replaces the order of section 9)

| # | Package | Gate mode |
|---|---|---|
| P1 | Part 1 W1: the module | none |
| P2 | Part 1 W2 with the structural `private` of section 16; delete the pattern readers (section 17) | none |
| P3 | Typed lines and the two questions (`requirements_text`, `access_scope`, `WHO_SIGNS_IN`, `public_records`), three languages | none |
| P4 | The gate of section 15 with part 1 W3, fixtures, controls, the corpus bar | report only |
| P5 | Part 1 W4: the owner's button | report only |
| P6 | Enforcement: flag `owner`, one real build of a booking site by the owner, then `on` | FAIL |
| P7 | Part 1 W5 (export), then W7 (the kit) | FAIL |

P1 to P4 can be proven in CI. P6 must not come before P5.

## 20. Not checked in part 2

- I did not re-run the probes; M1 to M6 are the reviewer's, matched to the cited lines by reading.
- How many no-login products of the corpus become "protected" and get the `access_scope` question: measure in P4.
- Whether the guided route's summary (not only the led one) can show the public-display sentence.

## 21. For the owner (part 2)

Nothing in part 2 needs money, a provider or a schema change. One choice is his only if the owner's button is held
back, because it trades a known gap against a visible defect:

> עד שהכפתור "כניסה כמנהל האתר" עולה לאוויר, אתר חדש שמבקרים משאירים בו פרטים (תורים, הודעות) ואין בו כניסה:
> 1. נבנה כמו היום: מי שקיבל את הקישור יכול לראות את הרשימה. התצוגה פרטית עד שאתה משתף אותה. (ההמלצה, אם הכפתור עולה בימים הקרובים)
> 2. נבנה כך שהפרטים נשמרים, אבל אף אחד לא רואה אותם באתר עד שהכפתור מוכן.

Basis of the recommendation: a preview is private unless its owner shares it (`omni_prod/preview_access.py:8-12`), and
apps with data cannot be published yet (`docs/spec/publish-to-a-real-address.md:99`).
