# E5 — direct design-token edits (BLOCKED)
Date: 2026-12-30. Owner scope: server only; color, font, size and spacing from the existing site's values; no protected changes, new engine, schema, model call or production. This is a blocker/acceptance document, not an implemented edit.

## Read-only findings (main 9313e88ad31dcd189c3743e3ce0a078395a937bc)
- omni_prod/site_content/full_page.py:748–774: root_tokens reads the first declaration per custom property in :root; advice explicitly reports literal colors outside :root. A complete, typed color/font/size/spacing token registry is not established for every free page. Repeated declarations, cascade and hard-coded CSS need exact handling.
- full_page.py:1340–1371: change_findings guards the delivered token values and only allows a change when its approved Scope permits that look token.
- full_page.py:1374–1475: guard_modification and written/platform_files update manifest.site.design.tokens from root_tokens and preserve facts, asset records and platform files.
- claims.py:138–185 and full_page.py:1158–1168: the claim verdict is bound to exact HTML bytes. Even changing only an inline CSS declaration changes that digest. An old verdict is not proof of the new version. Do not turn off claims or write a new PASS.
- The E4 shared typed candidate/approval path is blocked (#1076); E5 must not create a second mutation/commit engine to work around it.

## Needed from Claude (protected paths)
Use the existing site_content/full_page.py and claims.py guard to support a deterministic, explicitly scoped design-only candidate. Prove the HTML content/DOM semantics, visible facts, alt/title/description/data blocks, links, functions and assets are unchanged; bind the existing approved claim evidence to the exact verified new artifact only through the authorized gate. If prior evidence cannot be established, do not promote without the existing review. Keep the existing canonical manifest and site tokens consistent, and do not claim a model review occurred. No new schema; existing evidence and version contracts only.
Need typed token inventory from the actual site, including local/global scope and declared value type. Don't invent design tokens where none exist, or silently change hard-coded values outside approved scope.

## Server-only acceptance once unblocked
- Client sends expected version, E1 selection, property, existing approved token/value and scope. Server resolves identity and token from stored source (never trust browser CSS or source coordinates alone).
- Use only typed values from the site's existing design system. Color/font-family/font-size and logical margin/padding properties explicitly allowed; no arbitrary CSS, remote URLs, expressions, selectors or script. Reject ambiguous/incomplete token definitions.
- Local edit targets only the selected component; global edit lists the affected uses and updates the canonical token metadata. No partial global change silently left behind.
- Produce a minimal candidate, not a rebuild; preview before approval, use existing verification/accept/version CAS. No model call.
- Browser evidence at mobile/tablet/desktop: computed style changed as requested, unrelated components unchanged, no overflow, no broken controls, contrast/readability and RTL preserved. No promotion if the gates fail.

## Negative control plan (not run)
1. Mutate token allowlist: a nonexistent token, malformed CSS or URL must fail; wrong token category must fail.
2. Mutate selection/scope guard: same-name ambiguous components and local edits leaking into siblings must fail.
3. Mutate canonical synchronization: CSS value and manifest token mismatch must fail.
4. Mutate content invariant or evidence binding: style edit that changes a price/link/text or reuses a verdict from different unverified HTML must fail.
5. Mutate expected-version CAS or verifier gate: stale version and new overflow/contrast failure cannot promote.
6. Prove all four properties with real local browser and no model calls (spy), and retain before/after source evidence.

## Status
BLOCKED on the existing full-page design/fact gate seam and E4 shared candidate path. No runtime implementation or passed test claimed. No mutation of protected files, no schema, paid calls or production. This draft has 0 deleted lines and must not merge as a claim of completed E5.
