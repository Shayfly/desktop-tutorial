# The owner's restaurant page, 2026-12-25

Two screenshots of the fish-restaurant brief of `tests/test_site_art_route.py` (a test brief: the phone 03-9000000 and the address are not a
customer's), rendered by the platform's own render (`site_content.render.render`, `menu_accordion=True`) and opened in Chromium:

- `phone-390-menu.png`: 390 px, right-to-left, device scale 2. The header logo beside the name, the menu folded by category, the first open.
- `desktop-1280-menu.png`: 1280 px, scale 1. The same section.

What is NOT a result of a real build:
- the dish pictures are flat test pictures made in the test (`tests/test_site_restaurant.py`, `fish_sheet`), not Google's;
- the header logo is `site_art.header_symbol` applied to the test symbol of `tests/test_site_art.py` (a red disc on white), not a drawn one.

Seen on the screenshots and NOT changed here: the business name keeps the brief's quotation marks ("מלח ורשת"), from the fact sheet's name
(`site_content.facts`), on main too.

Made by `tests/test_site_restaurant.py`'s page with the script in the pull request body; sha256:
- desktop-1280-menu.png 68ade37eab7ab27f45bd73336ec5e5c14456369981f54eca143cf520303b182a
- phone-390-menu.png 3503820ac6f26e03d2490d4b715d061d7185b7dc339ffe2eb7b1c7245758dc25
