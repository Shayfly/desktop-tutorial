# Alcohol shop (wine, spirits, beer)

Profile only: no references were loaded for this sector, so it is not a domain file (see `docs/domains/README.md`). Written by the author on 2026-12-04 from general knowledge; the research of that date did not cover it. Nothing here is verified.

## 12. Site profile

Draft of 2026-12-04. Nothing in this section is verified; the source column of a question says where it came from.

### Typical sections

| # | Section | Level | Why |
|---|---|---|---|
| 1 | Hero with the main action | must | A visitor wants to browse the range or find the shop. |
| 2 | Product range by category | must | Wine, spirits and beer are chosen by type, origin and price. |
| 3 | Age notice and age check | must | Selling alcohol to minors is restricted; the visitor must see the rule before ordering. Exact Israeli rule: not verified. |
| 4 | Opening hours and branches | must | A shop is visited in person; Friday and Saturday night hours matter. |
| 5 | Delivery and order links | must | Many buyers order for an event or a gift. |
| 6 | Tastings and events | premium | A tasting night brings visitors in. |
| 7 | Gift boxes | premium | Gifts are a large share of sales in the sector (estimate). |
| 8 | Our story | premium | Why this shop selects what it sells. |

### Objects

#### product

| Field | Type | Required | Note |
|---|---|---|---|
| name | text | yes | The label name. |
| category | enum:wine/spirits/beer/other | yes | Main grouping. |
| origin | text | no | Country or region. |
| volume_ml | number | no | Bottle size. |
| price | money | no | Shelf price; hidden if the customer wants it hidden. |
| photo | image | no | Bottle photo. |
| kosher | text | no | Certification if any. |

#### branch

| Field | Type | Required | Note |
|---|---|---|---|
| name | text | yes | The branch or the premises name. |
| address | text | yes | Street, number, city. |
| phone | phone | yes | The number visitors call. |
| hours | hours_week | yes | Each day, with Friday and Saturday night (motzash) separate; closed days stated. |
| accessibility | longtext | no | Physical access at this place. |
| parking | text | no | Where visitors park. |

#### order_link

| Field | Type | Required | Note |
|---|---|---|---|
| provider | enum:wolt/tenbis/site/whatsapp | yes | Where the order happens. |
| url | url | yes | The order page, or the WhatsApp number as a link. |
| minimum | money | no | Minimum order. |

### Questions

| # | Question | Fills | Source |
|---|---|---|---|
| 1 | Which categories do you sell: wine, spirits, beer, other? | product.category | author |
| 2 | Do you want prices on the site? | product.price | author |
| 3 | Which bottles are the flagships to photograph? | section:Product range by category | author |
| 4 | What are the opening hours, including Friday and after Shabbat? | branch.hours | author |
| 5 | Do you deliver, and where? | order_link.provider | author |
| 6 | Do you check age at delivery and at pickup? | section:Age notice and age check | author |
| 7 | Do you hold tastings or events? | section:Tastings and events | author |
| 8 | Which kosher certification do your products carry? | product.kosher | author |
