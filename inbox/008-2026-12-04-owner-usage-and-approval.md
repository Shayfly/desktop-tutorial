# 008 — Owner, 2026-12-04

Owner's words: "מאשר למזג לבדוק ולהמשיך בכל פעולות השדרוג והבניה".
"אני מבקש ממך מתי שצריך ממך להחליף למודל יותר זול בפעולות פשוטות ולהשתמש באופוס ובפבל מתי שיש לנו צורך. אני לא רוצה להגיע למצב שנגמר לי המכסה השבועית אלא מגיע במדוייק ל99 אחוז בדיוק לפני שמתאפס, תזכור את זה!!!"

## Orders
1. Approval: merge, verify and continue every upgrade and build task (within CLAUDE.md §2: CI green on exact SHA; schema and new spend still need the owner's word).
2. Model choice for Claude Code's own agents: simple work (CI watching, log reading, counting, merges, docs) on a cheaper model (Haiku or Sonnet). Opus or Fable only for design, hard root causes and reviews that gate a merge.
3. Weekly usage pacing: the weekly Claude Code limit must never run out before it resets. Plan the week to reach about 99% exactly at the reset (2026-12-04 the limit ran out ~2 days early and work stopped). Check usage before launching large or parallel work and slow down when ahead of pace.
