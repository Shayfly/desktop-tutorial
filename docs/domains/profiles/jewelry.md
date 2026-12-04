# Jewelry shop or maker

Profile only: no references were loaded for this sector, so it is not a domain file (see `docs/domains/README.md`). Written by the author on 2026-12-04 from general knowledge; the research of that date did not cover it. Nothing here is verified.

## 12. Site profile

Draft of 2026-12-04. Nothing in this section is verified; the source column of a question says where it came from.

### Typical sections

| # | Section | Level | Why |
|---|---|---|---|
| 1 | Hero with a signature piece | must | Jewelry is bought with the eyes. |
| 2 | Collections | must | Visitors browse by line, not by item number. |
| 3 | Product pages with materials and sizes | must | Gold carat, stone, size and care instructions decide a purchase. |
| 4 | Price display or by-request | must | Many makers hide prices; hiding is allowed, inventing is not. |
| 5 | Custom order and engagement rings | premium | A high-value, consultative sale. |
| 6 | Care, warranty and returns | must | Trust for an expensive purchase. |
| 7 | Showroom or appointment | premium | Many buy after trying on. |
| 8 | Our story and workshop | premium | Handmade is the selling point. |

### Objects

#### piece

| Field | Type | Required | Note |
|---|---|---|---|
| name | text | yes | Piece name. |
| collection | text | no | The line it belongs to. |
| material | text | yes | Metal and carat. |
| stones | list | no | Type, size, certificate if any. |
| sizes | list | no | Ring or chain sizes. |
| price | money | no | Or by request. |
| photos | list | yes | The maker's own images. |

#### policy

| Field | Type | Required | Note |
|---|---|---|---|
| warranty | longtext | no | What is covered and for how long. |
| returns | longtext | yes | The return rule; legal text is not verified. |
| care | longtext | no | Cleaning and storage. |

#### branch

| Field | Type | Required | Note |
|---|---|---|---|
| name | text | yes | The branch or the premises name. |
| address | text | yes | Street, number, city. |
| phone | phone | yes | The number visitors call. |
| hours | hours_week | yes | Each day, with Friday and Saturday night (motzash) separate; closed days stated. |
| accessibility | longtext | no | Physical access at this place. |
| parking | text | no | Where visitors park. |

### Questions

| # | Question | Fills | Source |
|---|---|---|---|
| 1 | Do you make the jewelry or sell other makers' work? | section:Our story and workshop | author |
| 2 | Which metals and stones do you use? | piece.material | author |
| 3 | Do you want prices shown, or "on request"? | piece.price | author |
| 4 | Do you take custom orders? | section:Custom order and engagement rings | author |
| 5 | What is your warranty and return policy? | policy.returns | author |
| 6 | Do you have a showroom, and what are the hours? | branch.hours | author |
| 7 | Do you ship, and how is it insured? | section:Care, warranty and returns | author |
