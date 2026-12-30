# E4 — deterministic text, link and image edits (BLOCKED)
Date: 2026-12-30. Owner scope: server only, branch from E1 #1071, no paid calls, protected site_content/ and UI untouched. This is a blocker/acceptance document, not an implementation or approval.
Base: 867a0a34fdf82a9b458e34f03ca94fc0e80a1736.

## Root cause (read-only source evidence)
- omni_prod/site_content/full_page.py:1374–1475: guard_modification reads content/full_page.json, content/facts.json and the version manifest; Scope is populated by the existing change classifier, and platform_files/written rebuild the canonical facts, assets and design metadata. Changing only the page text would bypass this path.
- omni_prod/site_content/full_page.py:1297–1303: _changed_facts removes an old fact only when the approved scope permits it and it is no longer shown; a new fact is recorded only when shown.
- omni_prod/site_content/claims.py:138–185 and full_page.py:1158–1168: the verdict is keyed to the exact HTML bytes and is in-memory for one build/change; unreviewed changed HTML cannot inherit a PASS. Setting claims=None yields NOT_RUN, not a verified page.
- omni_prod/site_content/change_allows.py:40–94: approved facts/text/assets and quoted request are validated; the current scope is filled from a model answer.
- omni_prod/attachments.py:225–280 and omni_prod/uploaded_assets.py:108–144,239–279: attachment bytes are owner/project-scoped, hash-verified and bound into the product. Replacing an image src with an arbitrary URL or a private attachment URL is not a self-contained export and can bypass rights and asset records.
- omni_prod/modification_engine.py:179–223: the existing exact-edit candidate path runs the same verification/quality/security/rights gates. It is a useful seam, not authorization to set any server-owned shot-fix marker or to bypass the gates.

## Required coordination before implementation
Claude owns omni_prod/site_content/full_page.py, claims.py, change_allows.py and the site-specific asset/fact wiring. Ask for a typed, authenticated, version-bound direct operation seam in the existing guard, preserving the original customer prompt and recording the owner's exact old/new fact with entity/item/field identity. Reuse fact_sheet, _changed_facts, existing quote and item verification, and all existing release gates. For general free-text changes no reliable code-only semantic classification has been demonstrated. If changed content cannot be verified deterministically, reject it or explicitly propose a separately approved AI edit; never claim it was checked. Need a way to persist/rebind the exact approved claims evidence with the candidate; no schema changes approved. For images, reuse existing validated upload binding, served bytes/digest, rights and export paths, not arbitrary URLs.

After that, E4 server-only path: resolve owner and expected version, resolve E1 unique component (or version-specific unique unmarked location), require operation type and exact old value, escape text/attribute values, validate link scheme and same-page anchors, load only authorized image attachment, create minimal candidate and show before/after with the existing candidate/accept pipeline. Update all fact occurrences and canonical metadata atomically only when the explicit fact scope requires it; no wholesale rebuild. Check candidate using the same gates; CAS at accept. No charge for model-free operations; infrastructure cost is separate. Do not introduce a new engine.

## Acceptance and negative controls (not implemented or run)
1. Change only a chosen plain text leaf; markup, siblings, script, unrelated files byte-identical. Inject HTML/script as text; mutation removing escaping must fail.
2. Link change preserves visible text, checks allowed schemes and valid internal target; mutate scheme guard and prove javascript:/unsafe link rejected.
3. Uploaded image is copied/bound using existing owner/project, MIME/digest, rights and export checks; another account or a wrong digest is refused. Mutate each guard to prove the test catches it.
4. Change waffle price 48 -> 52; exact item association, new fact evidence and canon, site manifest and version all agree. Wrong item, stale price, unsupported claim, omitted fact record, or missing review evidence must block. Existing tests/test_site_claims.py:51–105 and tests/negative_controls/site_claims.json are the baseline, not a replacement for E4 tests.
5. Address update updates intended visible text and relevant link/fact representation without touching unrelated business facts; stale version or ambiguous target rejected.
6. Candidate preview does not mutate source; reject preserves current; accept is version-bound and keeps historical ProductSpec. No provider invocation (spy should fail on any call). No fake PASS for a missing checker.
7. Native browser, local PG and exact-head CI evidence required before completion.

## Status
BLOCKED: cannot safely promote direct full_page changes without protected gate/asset coordination or a separately approved review call. No runtime code added, no feature tests or negative controls claimed as run. This draft exists to record the named blocker and keep E1 untouched. 0 deletions; no merge, deploy, schema, paid call or production access.
