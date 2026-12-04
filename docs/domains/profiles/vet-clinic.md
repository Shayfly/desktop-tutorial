# Veterinary clinic

Profile only: no references were loaded for this sector, so it is not a domain file (see `docs/domains/README.md`). Written by the author on 2026-12-04 from general knowledge; the research of that date did not cover it. Nothing here is verified.

## 12. Site profile

Draft of 2026-12-04. Nothing in this section is verified; the source column of a question says where it came from.

### Typical sections

| # | Section | Level | Why |
|---|---|---|---|
| 1 | Hero with the main action | must | Book a visit, or call in an emergency. |
| 2 | Emergency information | must | An owner with a sick animal looks for the night number first. |
| 3 | Services | must | Vaccines, surgery, dental, grooming, home visits. |
| 4 | The vets | must | People trust a named, licensed vet. |
| 5 | Hours and location | must | Friday and Saturday night hours decide where an owner goes. |
| 6 | Online booking or call | must | The main action. |
| 7 | Prices guide | premium | A vaccine or neutering price removes a barrier; only the clinic's own numbers. |
| 8 | Pet care articles | premium | Brings search traffic. |

### Objects

#### vet

| Field | Type | Required | Note |
|---|---|---|---|
| name | text | yes | Name as published. |
| license_number | text | no | The licence, the customer's own. |
| specialty | text | no | Species or field. |
| photo | image | no | Own photo. |

#### service

| Field | Type | Required | Note |
|---|---|---|---|
| name | text | yes | Service name. |
| species | list | no | Dogs, cats, exotics. |
| price | money | no | Or on request. |

#### branch

| Field | Type | Required | Note |
|---|---|---|---|
| name | text | yes | The branch or the premises name. |
| address | text | yes | Street, number, city. |
| phone | phone | yes | The number visitors call. |
| hours | hours_week | yes | Each day, with Friday and Saturday night (motzash) separate; closed days stated. |
| accessibility | longtext | no | Physical access at this place. |
| parking | text | no | Where visitors park. |
| emergency_phone | phone | no | The night or emergency number. |

### Questions

| # | Question | Fills | Source |
|---|---|---|---|
| 1 | Which animals do you treat? | service.species | author |
| 2 | Which services do you offer: vaccines, surgery, dental, home visits? | service.name | author |
| 3 | What is your emergency number, and when is it answered? | branch.emergency_phone | author |
| 4 | What are the opening hours, including Friday and after Shabbat? | branch.hours | author |
| 5 | Who are the vets, and what are their licences? | vet.license_number | author |
| 6 | Can a visit be booked online, or only by phone? | section:Online booking or call | author |
| 7 | Do you want prices on the site? | service.price | author |
