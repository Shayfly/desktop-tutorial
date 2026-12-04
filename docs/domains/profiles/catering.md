# Catering and event food

Profile only: no references were loaded for this sector, so it is not a domain file (see `docs/domains/README.md`). Written by the author on 2026-12-04 from general knowledge; the research of that date did not cover it. Nothing here is verified.

## 12. Site profile

Draft of 2026-12-04. Nothing in this section is verified; the source column of a question says where it came from.

### Typical sections

| # | Section | Level | Why | When |
|---|---|---|---|---|
| 1 | Hero with the main action | must | A visitor wants a quote for a date. | |
| 2 | Menus and packages | must | People compare packages by price per guest and by style. | |
| 3 | Quote request form | must | The date, the number of guests and the place decide the price. | |
| 4 | Kashrut | must | The certification decides whether the venue may use the caterer. | kosher |
| 5 | Event types | must | Weddings, corporate, family; each reads differently. | |
| 6 | Photo gallery of past events | premium | Proof of the work. | |
| 7 | Testimonials | premium | A caterer is hired on trust. | |
| 8 | Tasting booking | premium | A tasting turns a lead into a booking. | |

### Objects

#### package

| Field | Type | Required | Note |
|---|---|---|---|
| name | text | yes | The package name. |
| event_type | enum:wedding/corporate/family/other | no | Who it suits. |
| price_per_guest | money | no | Or a range. |
| minimum_guests | number | no | Smallest order. |
| includes | list | yes | Dishes and services. |
| dietary | list | no | Vegan, gluten-free, kids. |

#### inquiry

| Field | Type | Required | Note |
|---|---|---|---|
| date | date | yes | The event date. |
| guests | number | yes | Number of guests. |
| venue | text | no | Where. |
| contact | phone | yes | How to reach the customer. |

#### certification

| Field | Type | Required | Note |
|---|---|---|---|
| body | text | yes | The certifying body. |
| scope | text | no | What it covers. |
| valid_until | date | no | Expiry. |

### Questions

| # | Question | Fills | Source |
|---|---|---|---|
| 1 | What kinds of events do you serve? | section:Event types | author |
| 2 | What are your packages and the price per guest? | package.price_per_guest | author |
| 3 | What is the smallest event you take? | package.minimum_guests | author |
| 4 | How far ahead must a customer book? | section:Quote request form | author |
| 5 | What is your kashrut certification? | certification.body | author |
| 6 | Do you offer vegan, gluten-free or kids menus? | package.dietary | author |
| 7 | Do you offer a tasting? | section:Tasting booking | author |
| 8 | Which areas do you serve? | inquiry.venue | author |
