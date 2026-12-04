# Digital marketing agency or freelancer

Profile only: no references were loaded for this sector, so it is not a domain file (see `docs/domains/README.md`). Written by the author on 2026-12-04 from general knowledge; the research of that date did not cover it. Nothing here is verified.

## 12. Site profile

Draft of 2026-12-04. Nothing in this section is verified; the source column of a question says where it came from.

### Typical sections

| # | Section | Level | Why |
|---|---|---|---|
| 1 | Hero with the offer and the main action | must | A visitor decides in seconds whether this is for their business. |
| 2 | Services | must | Social media, ads, SEO, content: people look for the one they need. |
| 3 | Case studies with numbers | must | Results are the proof; a number needs its source and period. |
| 4 | Process | must | Fear of a long, opaque contract is the main objection. |
| 5 | Pricing or the decision not to show it | must | Hiding is allowed; inventing is not. |
| 6 | Client logos and testimonials | premium | Only with the client's permission. |
| 7 | Free audit | premium | A low-risk first step. |
| 8 | Blog | premium | Shows know-how and brings search traffic. |

### Objects

#### service

| Field | Type | Required | Note |
|---|---|---|---|
| name | text | yes | Service name. |
| description | longtext | yes | What the client gets. |
| price_from | money | no | Starting price. |
| billing | enum:monthly/project/hourly | no | How it is charged. |

#### case_study

| Field | Type | Required | Note |
|---|---|---|---|
| client | text | yes | Client name, with permission. |
| goal | text | yes | What was asked. |
| result | text | yes | A number with its period and source. |
| period | text | no | When. |

#### testimonial

| Field | Type | Required | Note |
|---|---|---|---|
| quote | longtext | yes | The words as given. |
| author | text | yes | Name and role. |
| permission | bool | yes | The client agreed to publication. |

### Questions

| # | Question | Fills | Source |
|---|---|---|---|
| 1 | Who are your clients: small business, e-commerce, B2B? | section:Hero with the offer and the main action | author |
| 2 | Which services do you sell? | service.name | author |
| 3 | Do you want prices or packages on the site? | service.price_from | author |
| 4 | Which results can you publish, with the client's permission? | case_study.result | author |
| 5 | How does a first project start? | section:Process | author |
| 6 | Do you offer a free audit? | section:Free audit | author |
| 7 | Which clients agreed to be named? | testimonial.permission | author |
