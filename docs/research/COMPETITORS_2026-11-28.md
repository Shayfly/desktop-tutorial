# Competitors, 2026-11-28 (research by Claude Code)

Scope: what each competitor builds, how, quality signals, publishing, pricing, weaknesses, and what 148AI could do better.
Method: web search on 2026-11-28. Every claim about a competitor carries a URL. Statements about 148AI and about the owner's GOA build come from this repository (STATUS.md, WAREHOUSE.md) and are not sourced to a file and line here ("not sourced here"). "Unverified" means no source was found or sources conflict.
Many sources are review blogs with affiliate links, or are written by a competitor (emergent.sh, lovable.dev, ludo.ai).
Treat prices as directional and check the vendor's own page before using them. Payments/pricing for 148AI are frozen
by the owner; competitor pricing is described only.

## 1. AI app and site builders

### Lovable
- Builds: full-stack web apps (React front end, Supabase back end); described as the most complete package for MVPs. [dev.to/devtoolpicks](https://dev.to/devtoolpicks/lovable-vs-bolt-vs-replit-vs-v0-in-2026-best-vibe-coding-tool-for-solo-developers-d88)
- Verification: two built-in security scans; Quick scan (about 10-15 s; database config, RLS rules) runs automatically on publish, Deep scan (about 3 min) does not run automatically; opt-in auto-fix; AI pentesting announced. [docs.lovable.dev/features/security](https://docs.lovable.dev/features/security), [lovable.dev/blog/how-lovable-protects-your-apps-automatically](https://lovable.dev/blog/how-lovable-protects-your-apps-automatically), [lovable.dev/blog/announcing-pentesting](https://lovable.dev/blog/announcing-pentesting)
- Quality signal: one test shipped a deployable prototype in 9 minutes (Bolt 12, Replit 28). [dev.to/devtoolpicks](https://dev.to/devtoolpicks/lovable-vs-bolt-vs-replit-vs-v0-in-2026-best-vibe-coding-tool-for-solo-developers-d88)
- Pricing: paid from about $25/month on credits; free about 30 credits/month. [dev.to/jakub_inithouse](https://dev.to/jakub_inithouse/lovable-vs-bolt-vs-v0-vs-cursor-for-shipping-mvps-what-we-learned-running-a-product-studio-625)
- Weaknesses: CVE-2025-48757, missing/permissive RLS; 170 of 1,645 scanned apps exposed data. [sentinelone.com](https://www.sentinelone.com/vulnerability-database/cve-2025-48757/), [superblocks.com](https://www.superblocks.com/blog/lovable-rls-breach). Feb 2026: a Lovable-hosted app exposed 18K users. [theregister.com](https://www.theregister.com/2026/02/27/lovable_app_vulnerabilities). A 2026 audit of 62 apps: 63% critical/high findings (small self-selected sample). [medium.com/@jacobp96](https://medium.com/@jacobp96/i-scanned-over-50-lovable-apps-for-security-vulnerabilities-d05b2ad94006)
- RTL/Hebrew: no source found (unverified).
- 148AI could do better: security as a blocking gate before publish, not an optional deep scan; a deny-by-default data policy proven by a test that queries as an anonymous user.

### Bolt.new (StackBlitz)
- Builds: web apps in a browser container; backend Node.js/Express only. [tech-insider.org](https://tech-insider.org/fi/vibe-coding-lovable-vs-bolt-vs-replit-vs-v0-2026/)
- Pricing: about $25/month for 10M tokens; free 1M tokens/month. [dev.to/jakub_inithouse](https://dev.to/jakub_inithouse/lovable-vs-bolt-vs-v0-vs-cursor-for-shipping-mvps-what-we-learned-running-a-product-studio-625)
- Weaknesses: tokens burned on failed fixes (20-40M tokens on a refresh, one user), error/retry loops, loses track past about a dozen components, weak support. [trustpilot.com/review/bolt.new](https://www.trustpilot.com/review/Bolt.new), [preuve.ai](https://preuve.ai/blog/bolt-new-review). Reported Trustpilot 1.5/5 (202 reviews, 2026-09-01; not verified directly). [zite.com](https://www.zite.com/blog/bolt-ai-reviews)
- 148AI could do better: never charge the customer for a failed repair round; stop a repair loop that changes nothing and say so (WAREHOUSE 102, 103).

### v0 (Vercel)
- Builds: React/Next UI and apps; strongest on UI quality. [digitalapplied.com](https://www.digitalapplied.com/blog/ai-app-builders-v0-lovable-bolt-replit-comparison)
- How: agent; v0 API GA 2026-08-05; live preview in a Vercel Sandbox, iterate, deploy. [infoq.com](https://infoq.com/news/2026/08/vercel-v0-api)
- Publish: choose vercel.app or a connected custom domain at first publish. [v0.app/faq](https://v0.app/faq), [api2.v0.dev/docs/deployments](https://api2.v0.dev/docs/deployments)
- Pricing: about $20/month credits; free $5 credits/month. [dev.to/jakub_inithouse](https://dev.to/jakub_inithouse/lovable-vs-bolt-vs-v0-vs-cursor-for-shipping-mvps-what-we-learned-running-a-product-studio-625)
- 148AI could do better: v0 targets developers; 148AI targets a non-technical customer in Hebrew. Match v0's one-click custom domain.

### Replit Agent
- Builds: full-stack apps with auth, database, checkpoints; Agent 4 (March 2026). [tech-insider.org](https://tech-insider.org/replit-vs-lovable-vs-bolt-new-2026/)
- Verification (the benchmark to beat): App Testing drives the app in a real browser like a user (buttons, forms, APIs, login) and fixes what fails; runs up to 200 minutes; aims to catch "Potemkin interfaces" that look real but do nothing. Off in Free mode; web apps only. [docs.replit.com/features/agent/app-testing](https://docs.replit.com/features/agent/app-testing), [replit.com/blog/automated-self-testing](https://replit.com/blog/automated-self-testing), [replit.com/blog/introducing-agent-3](https://replit.com/blog/introducing-agent-3-our-most-autonomous-agent-yet)
- Pricing: effort-based per checkpoint; Core includes $25/month credits. [tech-insider.org](https://tech-insider.org/replit-vs-lovable-vs-bolt-new-2026/)
- Weaknesses: slowest and most expensive in one test (28 min, $65 first month). [dev.to/devtoolpicks](https://dev.to/devtoolpicks/lovable-vs-bolt-vs-replit-vs-v0-in-2026-best-vibe-coding-tool-for-solo-developers-d88). InfoQ: testing remains the bottleneck. [infoq.com](https://www.infoq.com/news/2025/09/replit-agent-3)
- 148AI could do better: a user-flow test derived from the approved summary (each promised action is clicked and its effect checked), shown to the customer as evidence.

### Base44 (owned by Wix)
- Builds: front end, back end, auth and data models from a prompt; fastest to a clickable demo. [cybernews.com](https://website-builders.cybernews.com/base44-review/), [emergent.sh (competitor-written)](https://emergent.sh/learn/lovable-vs-base44-vs-emergent)
- Wix bought it for $80M (June 2025). [allaboutcookies.org](https://allaboutcookies.org/base44-review)
- Pricing/weaknesses: credits charged for every request including debugging; backend functions and code editing need paid plans; support complaints. [hostadvice.com](https://hostadvice.com/ai-app-builders/base44-review/), [websitebuilderexpert.com](https://www.websitebuilderexpert.com/vibe-coding/base44-review/)

### Emergent
- Builds: web apps and Expo/React Native mobile apps from one workspace; tests front end and back end before saying "done". Sources are mostly Emergent's own pages (biased). [emergent.sh/learn/emergent-vs-base44](https://emergent.sh/learn/emergent-vs-base44), [hostadvice.com](https://hostadvice.com/ai-app-builders/emergent-vs-base44/)

### Anything (formerly Create.xyz)
- Builds: web and mobile apps (Expo, not native Swift). [create.xyz/blog/anything-launch](https://www.create.xyz/blog/anything-launch), [superappp.com](https://www.superappp.com/blog/anything-ai-app-builder-review-2026-pricing-verdic), [neon.com](https://neon.com/blog/anything-the-new-ai-agent-for-building-mobile-and-web-apps)
- Weakness: reported removed from the App Store in spring 2026 under guideline 2.5.2; current status conflicting (unverified). [superappp.com](https://www.superappp.com/blog/anything-ai-app-builder-review-2026-pricing-verdic), [apps.apple.com](https://apps.apple.com/app/id6751247034)

### Google AI Studio Build (and Firebase Studio)
- Build mode got a full-stack coding agent built on the Antigravity harness (March 2026); provisions Firebase database and auth after user approval; multiplayer, libraries, login. [blog.google](https://blog.google/innovation-and-ai/technology/developers-tools/full-stack-vibe-coding-google-ai-studio/), [firebase.blog](https://firebase.blog/posts/2026/03/announcing-ai-studio-integration)
- Firebase Studio is being retired as a standalone product (reported usable until 2027-03-22, unverified). [firebase.blog I/O 2026](https://firebase.blog/posts/2026/05/google-io-2026-announcements)
- Weakness: third-party reports of internal errors and session crashes (unverified). [buttondown.com](https://buttondown.com/verified/archive/google-antigravity-in-ai-studio-the-autonomous)

### Same.new
- No source found in this research (unverified; not covered).

### Cursor / Claude Code style (reference)
- Developer tools, about $20/month. [dev.to/jakub_inithouse](https://dev.to/jakub_inithouse/lovable-vs-bolt-vs-v0-vs-cursor-for-shipping-mvps-what-we-learned-running-a-product-studio-625). They set the bar for code quality but expect the user to read code; not a direct competitor for a non-technical customer.

## 2. AI website builders

| Product | What / how | Publish, pricing | Weaknesses | Source |
|---|---|---|---|---|
| Wix Harmony + Aria | Prompt creation plus Wix's visual editor; Aria agent executes plain-language edits; launched Jan 2026, English only at launch; included even on free tier | Wix hosting and domains | Lock-in; Wix RTL is partial (forms show LTR); AI builder Hebrew support unconfirmed | [petapixel.com](https://petapixel.com/2026/01/21/wix-harmony-lets-you-build-a-website-using-natural-language-prompts/), [wix press](https://www.wix.com/press-room/home/post/wix-launches-wix-harmony-the-ai-website-builder-that-merges-human-and-artificial-intelligence-rein), [support.wix.com RTL](https://support.wix.com/en/article/creating-a-site-with-rtl-text-per-language), [Wix Forms RTL request](https://support.wix.com/en/article/wix-forms-request-rtl-support-for-hebrew) |
| Framer AI (Wireframer) | Prompt to responsive layout; for designers; Framer 3.0 canvas agents reported 2026-06-16 (single secondary source) | Free plan includes Wireframer | Landing-page layouts only (one user) | [framer.com/wireframer](https://framer.com/wireframer), [itechguides.com](https://www.itechguides.com/framer-review-2026-ai-wireframes-and-design-control/) |
| Webflow AI site builder | Multi-page generation (Feb 2026) on Flowkit CSS framework; design system first | Does not consume AI credits | Cannot apply to an existing non-AI site | [webflow.com/updates](https://webflow.com/updates/ai-site-builder-evolved), [help.webflow.com](https://help.webflow.com/hc/en-us/articles/38840145286035) |
| Squarespace Blueprint | Guided six-step setup (brand, sections, colors) | Squarespace hosting | One reviewer: design fit, content unrelated to the business | [gadgetreview.com](https://www.gadgetreview.com/best-website-builders-with-integrated-ai) |
| Hostinger AI | Value pick, low barrier | From $2.99 to $6.99/month (sources conflict) | Less design control | [expertmarket.com](https://www.expertmarket.com/website-builders/best-ai-website-builders) |
| Durable | Site in about 30 seconds | Charged per published site (except Mogul plan) | Limited customization | [techradar.com](https://www.techradar.com/pro/software-services/durable), [tooltester.com](https://www.tooltester.com/en/reviews/durable/) |
| 10Web | WordPress on managed hosting with AI setup | From about $10-20/month | Hard to move off | [dev.to/storm_son](https://dev.to/storm_son_b44db572b250b68/the-best-ai-web-builders-in-2026-playcode-durable-10web-and-why-code-is-making-a-comeback-20o8) |
| Relume | Sitemap/wireframe generator | — | Hebrew sites get LTR templates; images and logos misplaced | [community.relume.io](https://community.relume.io/relume-ai-site-builder-issue-with-rtl-websites-SrPL4pKYrQcs) |
| Dora | — | — | No source found (unverified) | — |

Common failure across website builders: content that does not match the business (Squarespace example above), and
left-to-right templates for Hebrew (Relume, Wix Forms). This is 148AI's clearest opening.

## 3. Games
- **Rosebud AI:** no-code browser game maker; claims prototype to Steam; pricing conflicts ($15/month 100K credits vs. $30 for commercial rights, $50 for code download per a competitor's page). [taskade.com](https://www.taskade.com/blog/ai-game-generators.md), [ludo.ai/compare](https://ludo.ai/compare/best-ai-game-makers)
- **Astrocade:** free app with a swipeable feed of small AI-made games; claims over a million players and 1,000+ new games a day (vendor claim). [manus.im](https://manus.im/hi/blog/best-ai-game-makers-for-beginners), [taskade.com](https://www.taskade.com/blog/ai-game-generators.md)
- **Ludo.ai:** ideation and assets; its own guide says prototypes are for testing, not shipping; about $15/month. [ludo.ai/compare](https://ludo.ai/compare/best-ai-game-makers)
- **GDevelop:** open-source no-code engine, exports to desktop; about 40 AI credits/month; you own the project. [taskade.com](https://www.taskade.com/blog/ai-game-generators.md)
- Trade-off: browser builders share fast but limit export; engines let you keep the project. [app.cinevva.com](https://app.cinevva.com/guides/ai-game-generators-2026)
- 148AI could do better: a game that is verified playable (an automated player reaches a win and a lose state), Hebrew UI, and an exportable project.

## 4. Media
- **Sora:** consumer app and site shut down 2026-04-26; API ends 2026-09-24. [intelligibberish.pages.dev](https://intelligibberish.pages.dev/articles/2026-04-18-ai-creative-tools-sora-dead-splice-pays-elevenlabs-music-galleries-skeptical), [github.com/jayeshmepani/Media-AI](https://github.com/jayeshmepani/Media-AI) (secondary; check OpenAI help center)
- **Suno:** v6 reported 2026-09-09 on licensed WMG/BMG recordings, with UMG and Sony suing over v6; another source lists v5.5 as current (conflict, unverified). [github.com/jayeshmepani/Media-AI](https://github.com/jayeshmepani/Media-AI), [opus.pro](https://www.opus.pro/blog/ai-music-news-april-2026)
- **Udio:** settled with Universal and Warner. [github.com/jayeshmepani/Media-AI](https://github.com/jayeshmepani/Media-AI)
- **ElevenLabs Music:** v2.5 reported 2026-09-11, licensed. [github.com/jayeshmepani/Media-AI](https://github.com/jayeshmepani/Media-AI)
- **Google Veo 3.1 / Flow:** clips with native audio up to 4K in Flow and Gemini; Flow Music launched 2026-07-29. [sourceforge Veo 3.1](https://www.sourceforge.net/software/product/Veo-3.1), [github.com/jayeshmepani/Media-AI](https://github.com/jayeshmepani/Media-AI)
- **Kling, Runway, Pika:** one tier list: Seedance 2.0, Kling 3.0, Veo 3.1 top tier; Runway Gen-4.5 A tier; Pika lower. [beginnersinai.org](https://beginnersinai.org/state-of-ai-video-2026/), [youngju.dev](https://www.youngju.dev/blog/culture/2026-05-14-ai-video-generation-2026-sora-veo-runway-pika-kling-luma-hailuo-comparison-deep-dive.en)
- Implication: providers churn (Sora gone in a year) and licensing is live litigation. 148AI should route media through a provider layer with licensing recorded per asset, not bind to one vendor.

## 5. What the best do that we don't (as far as 148AI's STATUS.md shows)
1. **Click-through self-testing of the real app** (Replit App Testing). 148AI has truth/a11y/visual gates and a browser probe, but a flow test derived from the approved summary is not in place for apps.
2. **Security gate on publish** (Lovable Quick scan on publish, pentesting). Competitors' failures (CVE-2025-48757) show it must block, not advise.
3. **Agent that edits the live design by plain request** (Wix Aria, Framer canvas agents). 148AI has WAREHOUSE 124 (screenshot to targeted edit) pending.
4. **One-click publish to a custom domain** (v0, Wix, Squarespace). 148AI: "publish to a real address" is roadmap.
5. **Mobile app output** (Emergent, Anything via Expo). 148AI: not implemented.
6. **Backend provisioning with approval** (Google AI Studio + Firebase). 148AI routes `web_app` but persistence for generated apps is not shown as verified.
7. **Speed to first preview** (Lovable 9 min, Durable 30 s). 148AI has no published time-to-preview measure.

Where 148AI can already lead: Hebrew/RTL first (competitors document LTR breakage), one approved summary with a
fingerprint (WAREHOUSE 101), honest NOT_RUN reporting (104), and business-truth checks (content that matches the
business, the gap Squarespace reviewers hit).

## 6. Ranked upgrades for 148AI

| # | Gap | Evidence | Capability to build | How to verify | Effort (estimate) | WAREHOUSE |
|---|---|---|---|---|---|---|
| 1 | No user-flow test from the approved summary | Replit App Testing, "Potemkin interfaces" | For each action promised in the summary, generate a browser step (click, fill, expect effect); failures feed repair rounds | Mutation: remove an onClick handler; the flow test must fail and name the criterion | L | new (ties to 106) |
| 2 | Security not a blocking publish gate | CVE-2025-48757; 18K users exposed; Lovable deep scan is optional | Anonymous-access probe on every generated data endpoint plus secret scan; block publish on a finding | Seed a table with permissive policy; probe must block publish | M | new |
| 3 | RTL correctness not measured as a lead feature | Relume and Wix Forms LTR breakage | RTL layout gate: dir=rtl, logical CSS, mirrored icons, mixed Hebrew/English numbers, forms aligned | Mutation: force `direction:ltr` on a section; gate fails | M | new |
| 4 | Content can mismatch the business | Squarespace review; owner's GOA build (smoke shop as law firm) | Domain selection with recorded reason and required facts asked, not invented | 30 domain fixtures; wrong-domain mutation fails | M | 127 (and 69) |
| 5 | Edit by pointing at the page | Wix Aria, Framer agents | Screenshot/selection to a targeted edit block, no full rebuild | Files not touched stay byte-identical | M | 124 |
| 6 | Customers pay for failed repairs | Bolt token-burn complaints | Repair loop stops when no file changes; failed build provider cost not charged | Loop with no diff stops at round 2 with a stated reason | S | 102, 103 |
| 7 | No publish to a real address | v0, Wix, Squarespace | Publish with HTTPS on a 148AI subdomain, then customer custom domain with DNS check | Live URL returns 200 and same sha256 as export | M | new (check WAREHOUSE) |
| 8 | Silent gaps in verification | Replit testing off in Free mode, unstated | Every gate that did not run shows NOT_RUN to the customer | Disable a gate; summary shows NOT_RUN, never pass | S | 104 |
| 9 | 2D games not verified playable | Ludo: prototypes not for shipping | Game profile with an automated player that reaches win and lose states, FPS floor | Remove the win condition; test fails | L | new (needs 69 profile) |
| 10 | No time-to-preview measure | Lovable 9 min, Durable 30 s | Record and publish p50/p90 time from approval to preview | Metric present per build in evidence | S | new |
| 11 | Media providers churn | Sora shutdown; Suno litigation | Provider-agnostic media layer with licence field per asset | Swap provider in config; build still passes | M | new |
| 12 | No mobile output | Emergent, Anything (Expo) | Later: PWA first (installable, offline), native later | Lighthouse PWA installable check | L | new |
| 13 | Image weight / speed | Durable speed positioning | Images as files, not data URIs | Existing acceptance in 118 | S | 118 |
| 14 | Worker outage goes unseen | Google AI Studio crash reports | Alert when no build worker is alive | Existing acceptance in 121 | S | 121 |

Effort: S = days, M = 1-2 weeks, L = several weeks (estimates, not measured).

## 7. Not covered / unverified
- Same.new, Dora, and Relume beyond one forum thread: no usable source found.
- Lovable and Bolt Hebrew/RTL behaviour: no source; needs a hands-on test.
- Suno current version and Firebase Studio end date: sources conflict.
- The WAREHOUSE mapping used only the items visible in WAREHOUSE.md sections read today (69, 101-106, 118, 121, 124, 127);
  items outside those sections were not checked.
