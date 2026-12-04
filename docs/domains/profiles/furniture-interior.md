# Furniture and interior design

Profile only: no references were loaded for this sector, so it is not a domain file (see `docs/domains/README.md`). Written by the author on 2026-12-04 from general knowledge; the research of that date did not cover it. Nothing here is verified.

## 12. Site profile

Draft of 2026-12-04. Nothing in this section is verified; the source column of a question says where it came from.

### Typical sections

| # | Section | Level | Why |
|---|---|---|---|
| 1 | Hero with a flagship project | must | Visual work is judged by one strong image. |
| 2 | Projects gallery | must | Before and after, with room type and size. |
| 3 | Services and process | must | Design, supply, installation: the steps and their order. |
| 4 | Showroom and hours | must | Furniture is bought after seeing it; Friday and Saturday night hours matter. |
| 5 | Catalogue | premium | Items with dimensions and materials. |
| 6 | Custom-made request | premium | A brief with measurements starts a custom job. |
| 7 | Quote or consultation booking | must | The main action. |
| 8 | Delivery and assembly terms | premium | Cost and lead time decide the purchase. |

### Objects

#### project

| Field | Type | Required | Note |
|---|---|---|---|
| name | text | yes | Project name. |
| room_type | text | no | Kitchen, living room. |
| area_sqm | number | no | Size. |
| photos | list | yes | Images; the customer's own. |
| year | number | no | When finished. |

#### item

| Field | Type | Required | Note |
|---|---|---|---|
| name | text | yes | Product name. |
| dimensions | text | no | Width, depth, height. |
| materials | list | no | Wood, fabric. |
| price | money | no | Or on request. |
| lead_time_days | number | no | Weeks to deliver. |
| photo | image | no | Product photo. |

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
| 1 | Do you design, sell, or both? | section:Services and process | author |
| 2 | Which projects are your best, to lead with? | project.photos | author |
| 3 | Do you have a showroom, and what are its hours? | branch.hours | author |
| 4 | Do you sell ready items or only custom work? | section:Catalogue | author |
| 5 | What is the lead time for custom work? | item.lead_time_days | author |
| 6 | Do you deliver and assemble, and for how much? | section:Delivery and assembly terms | author |
| 7 | How does a customer start: a call, a visit, a form? | section:Quote or consultation booking | author |
