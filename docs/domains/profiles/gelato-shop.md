# Ice-cream and gelato shop

Profile only: no references were loaded for this sector, so it is not a domain file (see `docs/domains/README.md`). Some lines come from search-result snippets of 2026-12-04 (no site was opened, and no URL was kept): the questions of those lines are labelled `snippet-no-url`, and the typical-section reasons that mention what other businesses do are unconfirmed estimates, not observations. Nothing here is verified.
Neighbours: `cafe-bakery.md` covers coffee and bread, not a counter of flavours. The engine has no ice-cream category yet.

## 12. Site profile

### Typical sections

| # | Section | Level | Why | When |
|---|---|---|---|---|
| 1 | Hero with the main order action | must | The visitor wants to order or find the nearest branch at once. | |
| 2 | Flavours with tags and prices | must | The flavours are the product; a visitor checks for a favourite and for what is vegan or sugar-free. | |
| 3 | Allergens table | must | Allergens are a safety fact, not a feature; a dated, versioned list is the pattern to aim for (unconfirmed: no source kept). | |
| 4 | Branches with hours incl. Friday and Saturday night | must | One card per branch: address, phone, hours for Friday and after Shabbat, kashrut, accessibility. | |
| 5 | Order links | must | Delivery and pickup go to Wolt, 10bis, the site's own order page or WhatsApp. | |
| 6 | Kashrut | must | A Jewish Israeli customer decides on it; it differs per branch. | kosher |
| 7 | Accessibility statement | must | Required for a public service in Israel; the exemption threshold is not verified. | |
| 8 | Our story and raw materials | must | Origin of the milk, fruit and chocolate is what separates a gelateria from a chain. | |
| 9 | Flavour of the month | premium | A reason to return (unconfirmed: whether any chain does this was not checked). | |
| 10 | A page per flavour | premium | Useful when there are many flavours (unconfirmed: no source kept for any chain doing this). | |
| 11 | Events cart | premium | A cart for weddings and parties, with a capacity, which the shop states itself (unconfirmed: no source kept for a figure). | |
| 12 | Gift boxes and subscription | premium | Gift cards and shipped boxes are an upsell (unconfirmed). | |
| 13 | Franchise | premium | Only for a business that sells franchises (unconfirmed: no source kept). | |

### Objects

#### flavour

| Field | Type | Required | Note |
|---|---|---|---|
| name | text | yes | The flavour as the customer calls it. |
| description | longtext | no | One line. |
| tags | list | no | Vegan, no added sugar, dairy, sorbet, seasonal. |
| allergens | list | yes | Milk, gluten, nuts, peanuts, eggs, soy, sesame. Never guessed; the owner confirms each flavour. |
| price_by_size | price_map | no | Scoop, cup, kilo, box. The sizes are the shop's own. |
| seasonal | bool | no | Marks a rotating flavour. |
| photo | image | no | The customer's own photo. |

#### branch

| Field | Type | Required | Note |
|---|---|---|---|
| name | text | yes | The branch's name. |
| address | text | yes | Street, number, city. |
| phone | phone | yes | The branch's own number. |
| hours | hours_week | yes | Each day, with Friday and Saturday night (motzash) as separate entries; "half an hour after Shabbat ends" is allowed. |
| kashrut | text | no | The certifying body, if any. Per branch. |
| accessibility | longtext | no | Physical access at this branch. |
| delivery_area | text | no | Where the branch delivers. |

#### order_link

| Field | Type | Required | Note |
|---|---|---|---|
| provider | enum:wolt/tenbis/site/whatsapp | yes | Where the order happens. |
| url | url | yes | The address of the order page or the WhatsApp number as a link. |
| branch | ref:branch | no | Empty means all branches. |
| minimum | money | no | Minimum order. |

### Questions

| # | Question | Fills | Source |
|---|---|---|---|
| 1 | How many fixed flavours do you have, and how many rotate? | section:Flavours with tags and prices | snippet-no-url |
| 2 | Which flavour is the flavour of the month? | section:Flavour of the month | snippet-no-url |
| 3 | For each flavour: a short description and tags (vegan, no added sugar, sorbet)? | flavour.tags | snippet-no-url |
| 4 | What are your prices: scoop, cup, kilo, boxes? | flavour.price_by_size | snippet-no-url |
| 5 | Which allergens does each flavour contain? | flavour.allergens | snippet-no-url |
| 6 | What else do you sell: waffle, crepe, shake? | section:Flavours with tags and prices | snippet-no-url |
| 7 | Where are your branches, and what are the opening hours of each, including Friday and after Shabbat? | branch.hours | snippet-no-url |
| 8 | What is the kashrut of each branch, and who certifies it? | branch.kashrut | snippet-no-url |
| 9 | Is each branch accessible, and what is the accessibility coordinator's contact? | branch.accessibility | snippet-no-url |
| 10 | Where do customers order: Wolt, 10bis, your own page, WhatsApp, or pickup only? | order_link.provider | snippet-no-url |
| 11 | Do you deliver boxes, and what is the minimum order? | order_link.minimum | snippet-no-url |
| 12 | Do you have an events cart, and how many servings can it serve? | section:Events cart | snippet-no-url |
| 13 | Do you offer franchises? | section:Franchise | snippet-no-url |
| 14 | Where do your milk, fruit and chocolate come from? | section:Our story and raw materials | snippet-no-url |
| 15 | Are you open late at night? | branch.hours | snippet-no-url |
