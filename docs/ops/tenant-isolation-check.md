# Two organisations in a built product (E07 stage 2)

`OMNI_TENANT_ISOLATION_CHECK=off|owner|on`, default `off`. `owner` is the owner's account only, `on` is every account. Any other value fails the deploy check before the workers are drained.

**What it does when on.** When the approved text asks for separate organisations ("כל ארגון רואה רק...", "multi-tenant"),
the behavioural acceptance of every build goes on after the plan's own steps:

1. It runs the plan's steps twice, in the plan's order, as two new organisations with names of their own: the owner and the
   other one. Each creates every record the plan creates, with a mark in its text, and must be able to read its own back.
   What the owner sees may not change when the other one creates its records. When a later user of the plan (a member who was
   added, a customer) creates records of another kind, the check runs again up to the end of that user's steps.
2. The other organisation, signed in and knowing the owner's ids, sends every request of the plan about the owner's records,
   and the usual addresses (`<create path>` and `<create path>/<id>`) even when the plan leaves them out: list, read, change,
   delete. One record of each kind is attacked. A header or an address that names an organisation is tried with the owner's name and with its own.
3. The same requests are sent with no sign-in.
4. After every write the owner reads all its pages and lists again.

| The product answers | Result |
|---|---|
| 403 or 404, and the records are as they were | pass |
| to a read: an empty list, or a page with nothing of the owner in it | pass |
| the owner's record, its e-mail or the name of its organisation, in a refusal too; "done" to a write of the plan about it | the build fails and the repair round gets the request that was sent |
| the record changed, whatever the answer was | the build fails |
| the check cannot be carried out (no sign-up step in the plan, a record its owner cannot read back, out of time) | the build fails with the reason |

A product with no organisations in its approved text is not attacked; its report says `organisations: NOT_REQUIRED`.

**Limits: these are not found.**
- Creating a record inside another organisation at an address the plan does not use; one the plan uses is tried last, and is
  taken for a public form when a visitor with no sign-in may use it too. Moving a record by sending another
  organisation's id in its body, an `?org_id=` the plan never sends, joining an organisation by signing up with its name.
- A link or a code that opens a record to whoever has it: a captured value named token, session, share, api_key, cancel_code
  and the like is taken for a key, unless it is the id of the record.
- A name that is refused because another organisation has it ("already exists").
- Creating records with no sign-in. Permissions of users inside one organisation.
- A deletion or a change on a product that goes on showing the old list every other time (two workers, each with a list of its
  own in memory), when only that list shows the record.
- An unusual address that the plan never names. The plan is written by the model.
- Whether organisations were asked for is read from words in the approved text; an unusual wording is missed.
- A change of another organisation in a field with no mark of its own, on a page where a line comes and goes at random and moves what is under it. In
  runs of such a page (a tip in one of eight reads) this was found in 174 of 240; before the page was read again until it settles, in 28 of 80.
- The same where the owner's own reading makes a list longer (what was opened, and when): from then on only the marks tell on that list.

**Limits: these fail although nothing leaks.**
- Sign-up is not open (an administrator opens the organisations). The reason says so.
- A name that was sent and is repeated in another form in an answer that was given ("no results for ב-Acme").
- A page that lists who opened what and when: the reads of this check are added to it.
- A page that shows one of many records at random, the owner's in far fewer than one in eight of the reads. At one in eight none of 80 runs failed.
  A line that is shown in 3 to 6 of a hundred reads fails a right product in about 4 of a hundred runs, as before this rule (a review measured it).
- A number taken over all customers, such as "120 businesses use us", on a page its owner sees.
- A page about a record that is public by design, such as a business's booking page.
- A refused user who is sent elsewhere with a redirect, when the plan names that address.
- A product that limits sign-ins by the address of the socket and not by `X-Forwarded-For`: this check adds two sign-ups and two sign-ins.

**Cost.** No model call. Two sign-ups, two runs of the plan's steps, and for every write one read of each page of the owner, and up to
ninety more of a page that differs, and one of the others. It stops
at 90 seconds, sign-ups included, or 150 seconds after the sandbox run it is part of began (that run has 180), and says so;
the results of the plan are kept.

**Item 149 (security gate before publishing)** needs the same requests without sign-in for every product, and the secret
scan of `omni_prod/secret_scan.py`. It extends `omni_prod/web_saas_tenant_isolation.py` (the sender `nobody`); it does not
start a second mechanism. It is not built here.

It also runs, whatever this flag says, in every product that holds the business kit (`docs/ops/business-kit.md`). With the flag on for an
account, the daily replay judges the older versions of that account too: a product from before the flag that mixes organisations
turns `postdeploy-checks` red.

**Turn on:** `OMNI_TENANT_ISOLATION_CHECK=owner` (or `on`) in `WORKER_ENV_OVERRIDES`, then deploy the worker. **Turn off:** `off`, deploy.
The model is not told about the rule before it writes the product (stage 3 does that), so with the flag on alone a leaking
product is repaired in a repair round.
