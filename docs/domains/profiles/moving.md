# Moving and transport

Profile only: no references were loaded for this sector, so it is not a domain file (see `docs/domains/README.md`). Written by the author on 2026-12-04 from general knowledge; the research of that date did not cover it. Nothing here is verified.

## 12. Site profile

Draft of 2026-12-04. Nothing in this section is verified; the source column of a question says where it came from.

### Typical sections

| # | Section | Level | Why |
|---|---|---|---|
| 1 | Hero with the quote action | must | The visitor wants a price for a date. |
| 2 | Services | must | Apartment, office, piano, storage, packing. |
| 3 | Quote request form | must | Origin, destination, floor, lift, date and volume set the price. |
| 4 | How it works and what is included | must | Packing, insurance and dismantling are the usual disputes. |
| 5 | Insurance and licence | must | A mover is trusted for the goods; the licence number and the cover must be the customer's own. |
| 6 | Areas served | must | Local, national, international. |
| 7 | Reviews | premium | Trust is the sale. |
| 8 | Price guide | premium | An example price removes the fear of a hidden bill; only with the mover's own numbers. |

### Objects

#### service

| Field | Type | Required | Note |
|---|---|---|---|
| name | text | yes | Service name. |
| description | longtext | no | What is included. |
| price_from | money | no | Starting price or a range. |

#### quote_request

| Field | Type | Required | Note |
|---|---|---|---|
| from_address | text | yes | Origin. |
| to_address | text | yes | Destination. |
| floor_from | number | no | Floor and lift at the origin. |
| floor_to | number | no | Floor and lift at the destination. |
| date | date | yes | Moving date. |
| rooms | number | no | Size of the home. |
| contact | phone | yes | How to reach the customer. |

#### licence

| Field | Type | Required | Note |
|---|---|---|---|
| number | text | yes | The licence number, the customer's own. |
| insurer | text | no | Who insures the goods. |
| cover | text | no | What the cover is. |

### Questions

| # | Question | Fills | Source |
|---|---|---|---|
| 1 | Which moves do you do: home, office, piano, storage? | service.name | author |
| 2 | Which areas do you serve? | section:Areas served | author |
| 3 | How do you price a move: by the hour, by volume, a fixed price? | service.price_from | author |
| 4 | Is packing and dismantling included? | section:How it works and what is included | author |
| 5 | What is your licence number and your insurance? | licence.number | author |
| 6 | How far ahead do customers book? | quote_request.date | author |
| 7 | How should the customer reach you: phone, WhatsApp, form? | quote_request.contact | author |
