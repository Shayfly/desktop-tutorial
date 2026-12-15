# Shared brief: 148AI Conversational Intelligence V2, code-based map (READ-ONLY)

You are one of three mapping agents. Rules for all of you:
- READ-ONLY. No code edits, no commits, no pushes, no GitHub writes, no paid model calls, no DB access, no network except reading `origin/main` through git. No signing. Use `git show origin/main:<path>` and `git grep <pat> origin/main -- <dir>`; or a temporary read-only worktree you delete afterwards (check `git status` before and after; never enter another agent's worktree).
- Code is at origin/main (618c0b8c at the time of writing; check `git rev-parse origin/main`). Existing prior work you may reuse and must verify, not trust (the scratchpad paths below belong to the authoring session and are not in git): `/tmp/claude-0/s/927359695221/scratchpad/intake/DESIGN.md` (the narrow design for fixing the intake loop; contains verified file:line facts about contract.py, feasibility*.py, supervisor.py, interpreter.py) and the earlier gap map in `/tmp/claude-0/s/927359695221/scratchpad/gapmap/PLAN.md` and A.md/B.md/C.md (these contain known errors, for example provider_router.py is NOT dead; verify before citing).
- Write your report to the file named in your task, in English, max ~170 lines, tables allowed. Then hand back a 12-line summary.
- Every claim has file:line evidence. Say "not verified" with the reason where you could not. Label every number without a source as ESTIMATE. Do not invent files or functions: grep first.
- Wiring levels, use exactly these: (a) code exists; (b) installed in the production path (worker or API) ; (c) switched on by flag/default for the owner or for everyone; (d) proven in a real build/session with an id. Production env values are secret: say "not visible" rather than guess.
- Do NOT propose a parallel system when an existing module can be upgraded (law 9). If two modules overlap, say which one should be the single owner.

## The owner's order (2026-12-14), "Conversational Intelligence V2"
148AI is not a questionnaire system with a language model. The customer has a free conversation with a professional agent that understands them, leads them and hands the requirements to an autonomous build team. Components requested:
1 Conversational Product Manager (main chat agent with product-manager / business-analyst / UX / technical-specification skills)
2 Semantic Intent Engine (meaning, negation, exclusions, contradictions, conditions, decisions, changes; keywords must not be the authority on customer intent)
3 Project State Engine (persistent memory of requirements and decisions: source of decision, versions, status)
4 Dynamic Requirements Engine (extract requirements from conversation, images, files, briefs)
5 Dynamic Specification Engine (spec tailored per project, no uniform business questionnaire)
6 Material Gap Detector (only material gaps, per project)
7 Decision Engine (infer, default, ask, alternative solution, or move to summary)
8 Capability Resolver (real capabilities against code, agents, skills, tools, infrastructure)
9 Alternative Solution Engine (when a requirement is not directly supported)
10 Change Impact Engine (effect of changes on an existing product, no unnecessary rebuild, no damage to working parts)
11 Adaptive Model Router (model by complexity, quality, speed, MEASURED cost)
12 Attachment Intelligence (documents, long briefs, images the customer uploads)
13 Conversation Evaluator (tests of understanding, intent, context, decisions)
14 Specification Verifier (independent check that the spec matches ALL requirements and exclusions)
15 Build Contract (approved spec handed to architect/build team, full traceability from each requirement to its realisation in the product)
Binding behaviour: a full brief must be able to reach the summary with zero questions; never re-ask what was already received; never add capabilities the customer excluded; no fixed business templates or fixed questions per project; when the customer delegates, decide professionally within the delegation; no arbitrary cap on the number of questions but every question must be justified by a real need; never repeat a block without new information, an alternative or a material change; no technology promises unbacked by real capabilities; security, permissions and pricing are NOT part of the customer questionnaire; approval to build, financial enforcement and security stay under DETERMINISTIC control in code; no schema change, pricing change or new spend without explicit owner approval.

## What I need from each of you, per component you own
For each: (1) existing files and functions (file:line); (2) wiring level a/b/c/d with evidence and what is not visible; (3) proven gaps (a failing case, a missing path, a test that does not exist), each with the evidence; (4) what to upgrade in the existing module rather than add; (5) which models, agents, skills, tools the component needs (name the existing ones in omni_prod/intelligence, skills_runtime, agents registries where they exist); (6) input/output contract in 3-6 lines; (7) positive and negative tests that would prove it on the REAL path (name existing test files that already cover part of it and what they stub); (8) measurable acceptance; (9) ESTIMATE of effort in agent-days and of per-turn cost/latency where relevant, and how to measure the real cost/time (is there an existing usage/timing record? name the field); (10) owner decisions it needs (schema, spend, pricing, approval flow) and warehouse items it touches (read /home/user/desktop-tutorial WAREHOUSE.md via `git show origin/main:WAREHOUSE.md`; items 101, 122 released; 166 stays out).
End with a section "Overlaps and duplicates found" and "Facts you could not determine".
