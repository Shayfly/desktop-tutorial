# Business kit: users, organisations and permissions in built products

E07 stage 3. Flag `OMNI_BUSINESS_KIT=off|on`, default off; any other value stops the build, and stops a deploy before
the workers are drained. With the flag off a build is byte for byte what it was.

## What it does when on
A build gets the kit when its approved text asks for separate organisations or for permissions. A content-only site, a
game and a product approved with no sign-in do not get it. The decision and its reason are in the build evidence
(`business_kit`).

`business_kit.py` is one file of the Python standard library, placed beside the product's code. It belongs to the
customer like the rest of the product. It holds sign-up, sign-in, sessions, invitations, members, a table of role and
action, and a record store in which every query names the organisation. The generator is given its manual. A product that
does not use it, changes it, or opens the database in another file fails its round with the reason.

A later change to a product that holds the kit is checked the same way, whatever the flag says at that time.

## What is tested
`tests/test_business_kit.py` runs a real server on the kit through the build's own acceptance. It passes the sign-in
checks of `site_auth_v2` (cookie flags, new token on every login, sign-out on the server, one error text, limits) and the
two-organisation check (`docs/ops/tenant-isolation-check.md`). Mutations: `tests/negative_controls/business_kit.json`.

## Known limits
- **No password reset.** Products cannot send e-mail. An admin removes a member and invites them again; an organisation
  whose only admin forgot the password has no way in.
- **No real model has built a product with the kit yet.** How well a generator follows the manual is not measured, nor
  what the manual costs in tokens. Do that on test builds before turning the flag on.
- **Preview inside a frame.** The cookie is `SameSite=Lax`, as in `site_auth_v2`. A browser does not send it to a page
  framed by another site, so sign-in is tried in a tab of its own.
- **Anyone can sign up and open an organisation of their own.** It is empty and sees nothing of the others.
- **Limits on sign-in are in memory.** A restart clears them, and 20 attempts an hour on one e-mail lock that e-mail for
  the rest of the hour, whoever made them.
- **Changing the tables of a product that already has data** is not handled: an existing table stays as it is (stage 6).
- **The check that the database is not opened elsewhere reads imports.** It stops a mistake, not code written to hide.

## Turning it off
Set `OMNI_BUSINESS_KIT=off` and deploy. Products already built keep working; the kit is in them.
