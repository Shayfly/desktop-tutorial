"""A2 (Gemini): collect design references and compose directions (docs/spec/gemini-a2.md).

Offline first (Shai 2026-11-15 15:29): every skill here runs against pages served from this machine; a request to
any other host is blocked and counted, never made. Live sites (verify, capture) still wait for a cost decision; live
search was approved as small capped spend (inbox/011 order 4, 2026-12-04) and runs only with OMNI_A2_LIVE=on.

contract -- every output is a document of docs/spec/a2_direction.schema.json (validated, loud on failure)
search   -- 1.1: candidates from a list (offline "library" source), or live from Gemini with Google Search grounding
            (OMNI_A2_LIVE=on; capped at $0.50 a run and $5 a UTC month in the intake reservation ledger; cached 30 days)
verify   -- 1.2: live / fast / light / direction / robots, measured in a real browser
capture  -- 1.3: full-page screenshots at 390 and 1440, stored by sha256
collect  -- one bounded run: search -> verify -> capture, with the funnel

A2 never writes to the customer: no output has a field for customer-facing words.
"""
