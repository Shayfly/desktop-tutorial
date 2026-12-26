# The owner's restaurant page, 2026-12-25

Two screenshots of the fish-restaurant brief of `tests/test_site_art_route.py`. It is a test brief: the phone in the test brief and the address are not a
customer's. The page is rendered by the platform's own render (`site_content.render.render`, `menu_accordion=True`) and served as a site:
index.html beside its vendored menu.js, menu.css and motion scripts (`tests/test_site_restaurant.served`). It is opened in Chromium and reached
the way a visitor does it: one scroll, then a click on the menu link "תפריט" (on the phone, through the drawer). Each is a screenshot of the
window, not of an element.

- `phone-390-menu.png`: 390 x 844, right-to-left, device scale 2. Shown:
  - the header logo beside the name;
  - the menu title below the header;
  - the first category open, with one row per dish.
- `desktop-1280-menu.png`: 1280 x 800, scale 1. Shown:
  - the dishes as cards, three a row from 1180 px (two from 900 px), each picture above its dish;
  - the price right after the name;
  - the section title alone: the small line that said the title again is left out.

Revised after the orchestrator's review of the first pair:
- the desktop rows had about 700 px between the name and the price;
- the title was cut under the header;
- there was a band above the header;
- the logo was a white tile;
- the name kept its quotes.

The cut title and the band came from the element screenshots of the first pair: a served page has its header at 0, and a link lands below it
(`test_a_menu_link_lands_with_the_section_title_below_the_header_at_390_and_1280`).

What is NOT a result of a real build:
- the dish pictures are flat test pictures made in the test (`fish_sheet`), not Google's;
- the header logo is `site_art.header_symbol` applied to the test symbol (a red disc on white), not a drawn one.

Found on the way and NOT changed here (main, every account): with the motion scripts on, a visitor's FIRST menu-link click before any scroll
stops after 2 px. `vendor/motion.js` arm() calls `ScrollTrigger.refresh()` on the first scroll event, which cancels the smooth scroll.

sha256:
- desktop-1280-menu.png 0708bf9474c5dc68603f79ec8a775e3ba2c4f1ceeb17a2eb9bb85c3ff4127ce0
- phone-390-menu.png 6c6e6aca8aa0683857b973ee13583232c41dff987725e8023a3b52495d4e09ea
