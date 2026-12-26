# Business kit: users, organisations, permissions, activity log and files in built products

E07 stages 3 to 6. Flag `OMNI_BUSINESS_KIT=off|owner|on`, default off; `owner` is the owner's account only, `on` is every account; any other value stops the build, and stops a deploy before
the workers are drained. With the flag off a build is byte for byte what it was.

## What it does when on
A build gets the kit when its approved text asks for separate organisations, for permissions, or for files that signed-in
users upload. A content-only site, a
game and a product approved with no sign-in do not get it. The decision and its reason are in the build evidence
(`business_kit`).

`business_kit.py` is one file of the Python standard library, placed beside the product's code. It belongs to the
customer like the rest of the product. It holds sign-up, sign-in, sessions, invitations, members, a table of role and
action, and a record store in which every query names the organisation. The generator is given its manual. A product that
does not use it, changes it, or opens the database in another file fails its round with the reason.

## Activity log
Each record created, changed or deleted, each sign-in (a failed one too), and each change of members is one line: who,
what, when, which record, and the names of the changed fields. Lines are numbered in each organisation by itself. Values are never written, so a password, a token or a
customer's phone number cannot reach the log. The line and the change are one transaction: both are kept or neither. The
database refuses an UPDATE and a DELETE of a line. An admin reads it at `/auth/activity` and takes it as a file from
`/auth/activity.csv` (at most 50,000 lines a file; the file says when there are older ones). A product with no screen for
it fails its round. The check looks for the address in the product's pages; it does not judge the screen.

## Requests from other sites
The kit takes JSON only and refuses a change that a page of another site sent, by the browser's `Sec-Fetch-Site`. Such a page
is nobody to `kit.store` as well. A `Store` is made only by `kit.store`: made any other way, it raises an error, and so does a class made from `Kit` or
`Store`.
An old browser without that header is held by the cookie's `SameSite=Lax`.

## Files
Uploaded files are kept in the folder of the product, beside its database. A request for uploads therefore needs no
storage service, unless it names one (S3, Google Drive, Dropbox and the like): the contract says `object_storage: SELF_CONTAINED`, and the build does not stop at
`infrastructure_not_configured`. The flag has to be on where the contract is made (the API) and in the worker, with the same value.
With `owner`, both ask whose build it is; one whose account is not known (a rehearsal) is not the owner's. A contract
made with it on is built with the kit even if the flag is off by then.

- **Who gets a file:** whoever may read the record that holds it. Before a record holds it, only the user who sent it.
- **Never a page:** every file is sent as a download, with `nosniff` and a policy that runs nothing. Pictures still show in
  an `<img>`.
- **What is taken:** pdf, png, jpg, gif, webp, docx, xlsx, pptx, txt, csv. The content has to be what the name says. Office
  files with macros are refused. No virus scan is made.
- **On the disk** a file has a random name. The name its user gave is kept in the database only.
- **Limits:** 7 MB a file, 100 MB of files and 100 MB of records an organisation, 500 MB of files and 500 MB of database a
  product, 30 uploads a minute a user, ten uploads on their way a user, three read at the same moment, 1,000 open invitations
  an organisation. An upload takes its room when it begins. It has five minutes to arrive, any other request 20 seconds. Past
  a limit the answer is 408, 409, 413, 429 or 507, and what was there stays.
- **When there is no more room** in the database (90%) or in the part of an organisation, only signing in, deleting,
  cancelling and changes that save more than their line in the log go on. A line of the log takes about 140 bytes and its
  texts, 200 to 1,000 together, of the 100 MB of its organisation. It is never deleted: 100,000 to 500,000 lines fill that part.
- **Removal:** a file goes when its record goes or gets another file. One that no record took goes after a day.

A form that visitors fill without signing in gets no kit, so uploads in it still need a storage service.

## A new version on existing data
A product keeps its folder between versions, so a new version meets the records of the one before it.

- **What fits:** new tables, new fields, a field that is no longer required, integer to real, and integer or real to text.
  The kit converts the values at the first start, and again when another version wrote in between: two versions may run on
  one folder for a while. All of it is one transaction: done, or the product does not start and
  nothing was changed.
- **What is refused:** a field, table or role that was removed or renamed, a field given another type, a database at another
  path, tables that a later line of the code changes, and a required field with no value
  for the old records (`fill`), and a path of the database that is outside `DATA_DIR` or that its file alone does not tell. The change fails its round with the reason, before the version meets the data.
- **Going back** to the version before works as long as the values still fit it. Fields the older version does not know
  stay in the database. If the values do not fit, the older version does not start and the data stays whole.

A project that is built again keeps its folder too: the new product is told of the tables that are there and is compared with
them. A later change to a product that holds the kit is checked the same way, whatever the flag says at that time.
While the flag is on, a project that holds the kit gets it again even when the new text no longer asks for it (not for a game,
a site of content only or a product approved with no sign-in: their records stay in the folder and are not shown). It is
compared with the newest of its last 30 versions that held the kit, also when an older one was restored since. A new field that
has the name of a field of another one of these versions has to fit its type, and a required one in a table that only such a
version had needs `fill`: the values are still in the folder. Where another version made a type wider, the generator is told to use that type. A project first built without the kit opens a new database, `business_kit.db`, beside its old one;
what was in the old one is not carried over.

## What is tested
`tests/test_business_kit.py` runs a real server on the kit through the build's own acceptance. It passes the sign-in
checks of `site_auth_v2` (cookie flags, new token on every login, sign-out on the server, one error text, limits) and the
two-organisation check (`docs/ops/tenant-isolation-check.md`). Mutations: `tests/negative_controls/business_kit*.json`.
Measured on 2026-12-25 in the preview container (512 MB): 120 uploads of 7 MB sent at once peak at 296 MB and the product goes on.
That was before uploads were kept on the disk until their turn; it was not measured again. A request made to fill the memory
(a long list of small things in place of a file) is refused before it is opened: three at once peak at 59 MB outside a container.

## Known limits
- **No password reset.** Products cannot send e-mail. An admin removes a member and invites them again; an organisation
  whose only admin forgot the password has no way in. An invitation ends after its time, when it is cancelled, and with the
  right of the admin who gave it.
- **No real model has built a product with the kit yet.** How well a generator follows the manual is not measured, nor
  what the manual costs in tokens. Do that on test builds before turning the flag on.
- **Preview inside a frame.** The cookie is `SameSite=Lax`, as in `site_auth_v2`. A browser does not send it to a page
  framed by another site, so sign-in is tried in a tab of its own.
- **Anyone can sign up and open an organisation of their own.** It is empty and sees nothing of the others. Someone who opens
  many of them can still fill the room of the whole product. Eight of them that begin uploads and send nothing hold the room for
  files up to five minutes at a time.
- **A file that is refused on a slow line** may end in a network error in place of the reason: the rest of it is read for 20 seconds.
- **Two versions at once:** an older one can delete a record that a new field of the newer one points to.
- **A field that an older version used** and a later one gave another type stops the older version, loudly, when it is started.
- **The activity log is never shortened.** It grows with the product's data, and it keeps the e-mail of a removed member.
- **Limits on sign-in are in memory.** A restart clears them, and 20 attempts an hour on one e-mail lock that e-mail for
  the rest of the hour, whoever made them.
- **A rename or a change of type is not converted.** It needs a new field beside the old one.
- **No copy is made before an update.** That is stage 7. The daily copy is what there is to restore from.
- **The acceptance of a change runs on an empty copy**, not on the real records; the conversion meets them at the start.
- **Connections with no request** hold a thread of the product each, as in any server of Python's `http.server`.
- **The limits on room are the kit's.** Code of the product that writes files by itself passes them; the preview folder of a
  product (`/data`) has no limit of its own on the server.
- **The files are not in the daily copy's per-product restore** until stage 7; today's copy takes the preview folder whole.
- **The check that the database is not opened elsewhere reads imports.** It stops a mistake, not code written to hide.

## Turning it on for the owner alone
Set `OMNI_BUSINESS_KIT=owner` and `OMNI_TENANT_ISOLATION_CHECK=owner` in `WORKER_ENV_OVERRIDES`, and `OMNI_BUSINESS_KIT=owner`
in the API's environment, then deploy both. It is the owner's decision. The deploy check prints `owner: the owner's account
only` for each. It reads the worker's environment only: an unknown value in the API's makes every new contract fail.

## Turning it off
Set `OMNI_BUSINESS_KIT=off` and deploy. Products already built keep working; the kit is in them, and a change keeps
it. **A project that holds the kit and is built again from the start while the flag is off loses it**: its records stay in the
folder and the new product does not show them. So once customers have products with the kit, do not turn it off without a
plan for those.
