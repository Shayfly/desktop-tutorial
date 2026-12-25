"""The owner, 2026-11-25 ("א. צריך שיהיה את כל המגוון"): the font-pair library offers the full range (DECISIONS.md).
What only the network and a browser can show, on the real path:

* the allowed list is what Google Fonts states today: for every family, google/fonts' METADATA.pb names the licence,
  the categories, the classifications and the script subsets the library records, fonts.googleapis.com/css2 serves
  exactly the recorded weights in the family's script subset, and it serves every weight a pair loads for the script's
  sample letters (text=);
* every Hebrew pair, locked into the design contract (typography.contract_fonts) and rendered by the section library
  with the richest content and its headings near the script's length limits, in every art direction the pair serves:
  at 320, 390, 768 and 1440 px the page does not scroll sideways, no heading is wider than its box or runs off the
  screen, the h1-h3 are set in the pair's display face and the text in its body face, no text is set in another face,
  and every face the text uses really loaded (for each family and weight in use, a FontFace of that family and weight,
  status 'loaded', covering the letters set in it) -- never a silent system font.
Arabic and Latin pairs are not rendered on the library's page (it writes its own words in Hebrew only, warehouse 129);
that every one of their faces loads for its script is tests/test_font_pairs_load.py.

These tests need fonts.googleapis.com, fonts.gstatic.com and raw.githubusercontent.com. When one cannot be reached they
FAIL and say so; they never pass on a fallback. CI runs them in browser-python's font-range job.

F2 (release review of 550320c): the allowed list is compared with google/fonts main on every pull request, so an
upstream change that does not touch us (a new classification, a subset, an extra weight) turned every PR red. Now the
test FAILS only on what breaks a page of ours (upstream_findings): a family a pair uses is missing or renamed upstream,
no longer serves a weight a pair loads, or states another licence than the one our rights record cites. Every other
upstream difference is written to NOTICES_FILE as a ::notice line, which the job prints."""
import copy
import http.client
import os
import re
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from omni_prod import section_library as L
from omni_prod import typography as T
from omni_prod.g_apple import contract as C
from tests.test_font_pairs_load import FACES_JS, missing
from tests.test_section_library_conformance import FULL, PALETTES

UA = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36'
METADATA = 'https://raw.githubusercontent.com/google/fonts/main/{}/METADATA.pb'
SAMPLE_PALETTE = {'formal': 'counsel', 'warm': 'hearth', 'bold': 'trade', 'elegant': 'blush'}
WIDTHS = (320, 390, 768, 1440)
LIBRARY_SCRIPTS = ('hebrew', 'arabic', 'latin')
# Headings near the Hebrew limits (scripts.json heading_max_chars: h1 and h2 70, h3 and h4 40), long words included.
H1 = 'מתכננים איתכם ומשפצים בשבילכם דירות ובתים פרטיים בירושלים ובסביבתה'
H2 = 'השירותים המקצועיים שלנו לתכנון, לעיצוב ולשיפוץ של דירות ובתים פרטיים'
CTA = 'מתכננים שיפוץ? דברו איתנו עוד היום ונבנה יחד תוכנית עבודה מסודרת'
H3 = ('תכנון אדריכלי ופיקוח הנדסי צמוד באתר', 'שיפוצים כלליים והתחדשות מטבחים ישנים',
      'ליווי מקצועי מול הרשויות והקבלנים', 'עיצוב פנים והתאמה אישית של חללים')
H4 = 'פגישת תכנון ראשונית בדירה עם האדריכלית'


NOTICES_FILE = os.environ.get('FONT_RANGE_NOTICES', 'font-range-notices.txt')
DRIFT_KEYS = ('categories', 'classifications', 'scripts', 'weights')   # upstream facts that never break our pages


def upstream_findings(family: str, recorded: dict, live: dict | None, letters: list[int], weights: set) -> tuple:
    """(breaks, drift) for one family of the allowed list. `live` None: google/fonts has no METADATA.pb at the
    recorded source (the family is gone or moved). A break fails the test; drift is a notice."""
    if live is None:
        return [f'missing upstream: no METADATA.pb at {recorded.get("source", "its recorded source")}'], []
    breaks, drift = [], []
    if live['name'] != family:
        breaks.append(f'renamed upstream: google/fonts names it {live["name"]!r}')
    if not live['weights']:
        breaks.append('missing upstream: fonts.googleapis.com serves no weight of it in its script subset')
    if not set(weights) <= set(letters):
        breaks.append(f'a weight a pair loads is not served for the script\'s letters: loads {sorted(weights)}, '
                      f'served {sorted(letters)}')
    if live['licence'] != recorded['licence']:
        breaks.append(f'licence: our rights record cites {recorded["licence"]}, google/fonts states {live["licence"]}')
    for key in DRIFT_KEYS:
        if live[key] != recorded[key]:
            drift.append(f'{key}: recorded {recorded[key]}, upstream {live[key]}')
    return breaks, drift


def write_notices(notes: list[str], path: str = NOTICES_FILE) -> None:
    """Every upstream difference that is not a break, one ::notice line each, for the job to print."""
    with open(path, 'w', encoding='utf-8') as out:
        for note in notes:
            out.write(f'::notice title=font-range upstream::{note}\n')


class Retries:
    """When a url that could not be read is asked again: after each of `waits` seconds, and only within `budget` seconds of the first
    failure of the whole test. raw.githubusercontent.com answered some of the 62 families with "503 Backend.max_conn reached" and turned
    font-range red (jobs 159881962322 of #949 and 159907966168 of #928, 2026-12-25). The budget is shared, so that a network that is
    down, or times out on every url, still ends in our own words before the step's time limit cuts the test.
    The waits were 17 s together until the same answer stayed for more than a minute on main (job 160129894625, 14:09:50 to 14:10:55)."""

    def __init__(self, waits=(2, 5, 10, 20, 30, 30), budget=110):
        self.waits, self.budget, self.until = waits, budget, None

    def allow(self, wait: float) -> bool:
        now = time.monotonic()
        if self.until is None:
            self.until = now + self.budget
        return now + wait < self.until


REQUEST_SECONDS = 20                                  # the budget starts at the first failure, which may itself come this late
RETRIES = Retries()


def fetch(url: str, absent_ok: bool = False) -> str | None:
    """The body. A server that is busy or out of order (HTTP 429 and 5xx) and a connection that fails are asked again (RETRIES); the
    last answer counts, so a server that stays away still fails."""
    for wait in RETRIES.waits:
        try:
            return fetch_once(url, absent_ok)
        except Unread as exc:
            if not exc.passing or not RETRIES.allow(wait):
                raise
            time.sleep(wait)
    return fetch_once(url, absent_ok)


class Unread(AssertionError):
    """A url that could not be read. `passing`: the reason is one that may be gone at the next request."""

    def __init__(self, url: str, exc: Exception, passing: bool):
        super().__init__(f'{url} could not be read ({exc}): it is NOT shown that the allowed list holds')
        self.passing = passing


def fetch_once(url: str, absent_ok: bool) -> str | None:
    """The body, or None when `absent_ok` and the server answers that it has no such resource (HTTP 400/404: a
    family that is gone). Any other failure -- the host cannot be reached -- fails, never a fallback."""
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    try:
        with urllib.request.urlopen(req, timeout=REQUEST_SECONDS) as r:
            return r.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as exc:
        if absent_ok and exc.code in (400, 404):
            return None
        raise Unread(url, exc, passing=exc.code == 429 or exc.code >= 500) from exc
    except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
        raise Unread(url, exc, passing=True) from exc


def served(family: str, script: str, text: str | None = None) -> list[int]:
    """The weights (of 400 and 700) fonts.googleapis.com serves: in the script's subset, or for these letters. []
    when it serves the family not at all (it answers 400 for a family it does not have)."""
    q = f"family={urllib.parse.quote(family).replace('%20', '+')}:wght@400;700&display=swap"
    body = fetch('https://fonts.googleapis.com/css2?' + q + (f'&text={urllib.parse.quote(text)}' if text else ''),
                 absent_ok=True) or ''
    if text:
        return sorted({int(w) for w in re.findall(r'font-weight: (\d+);', body)})
    return sorted({int(w) for s, w in re.findall(r'/\* ([\w-]+) \*/\s*@font-face \{[^}]*?font-weight: (\d+);', body)
                   if s == script})


def long_content(direction: str) -> dict:
    c = copy.deepcopy(FULL)
    c['direction'] = direction
    c['hero']['title'] = H1
    c['services']['title'] = H2
    c['services']['items'] = [(t, d) for t, (_, d) in zip(H3, c['services']['items'])]
    c['cta']['title'] = CTA
    c['process']['steps'] = [(H3[i], d) for i, (_, d) in enumerate(c['process']['steps'])]
    c['pricelist']['groups'][0]['items'][0]['name'] = H4
    return c


def contract_for(palette: str, p: dict) -> dict:
    q = PALETTES[palette]
    return C.build(f"\n--- Approved project brief\nDesign: style clean; primary colour {q['primary']}; palette {q['primary']}, "
                   f"{q['accent']}, {q['background']}, {q['ink']} (primary, accent, background, text: test); font 'Heebo', "
                   'system-ui, sans-serif (load it from Google Fonts)', T.contract_fonts(p))


MEASURE = r'''() => {
  const doc = document.documentElement, vw = doc.clientWidth, out = {scroll: doc.scrollWidth - vw, over: []};
  const first = v => v.split(',')[0].trim().replace(/^["']|["']$/g, '');
  for (const el of document.querySelectorAll('h1, h2, h3, h4')) {
    const s = getComputedStyle(el), r = el.getBoundingClientRect();
    if (s.display === 'none' || s.visibility === 'hidden' || !r.width) continue;
    if (el.scrollWidth > el.clientWidth + 1 || r.left < -1 || r.right > vw + 1)
      out.over.push(`${el.tagName.toLowerCase()} ${Math.round(r.left)}..${Math.round(r.right)} of ${vw}, content ` +
                    `${el.scrollWidth} in ${el.clientWidth}: ${el.textContent.trim().slice(0, 30)}`);
  }
  out.display = [...new Set([...document.querySelectorAll('h1, h2, h3')].map(e => first(getComputedStyle(e).fontFamily)))];
  // the text: every paragraph and h4 but the hero panel's big number and a quote, which the library sets as display
  const text = [...document.querySelectorAll('main p, h4')].filter(e => !e.matches('.panel-figure') && !e.closest('blockquote'));
  out.body = [...new Set(text.map(e => first(getComputedStyle(e).fontFamily)))];
  // every face the visible text is set in (family, weight) with the letters it must cover
  const used = {};
  for (const el of document.querySelectorAll('h1, h2, h3, h4, main p, main li, .btn, .brand b')) {
    const s = getComputedStyle(el), r = el.getBoundingClientRect();
    if (s.display === 'none' || s.visibility === 'hidden' || !r.width) continue;
    const key = first(s.fontFamily) + '|' + s.fontWeight;
    used[key] = ((used[key] || '') + ' ' + el.textContent).slice(0, 600);
  }
  out.used = Object.entries(used).map(([k, t]) => [...k.split('|'), t]);
  return out; }'''


def have_browser() -> bool:
    try:
        import playwright.sync_api  # noqa: F401
    except ImportError:  # pragma: no cover
        return False
    return True


@unittest.skipUnless(have_browser(), 'playwright is required (CI: browser-python, font-range job, where a skip fails)')
class TheAllowedListLive(unittest.TestCase):
    def test_the_allowed_list_is_what_google_fonts_states_today(self):
        wrong, families = {}, T._LIBRARY['families']
        used = {}
        for script in LIBRARY_SCRIPTS:
            for p in T.pairs(script):
                for role in ('display', 'body'):
                    used.setdefault(p[role]['family'], (script, set()))[1].update(p[role]['weights'])
        def observe(family):
            entry, (script, weights) = families[family], used[family]
            recorded = {'name': family, **{k: entry[k] for k in ('licence', 'categories', 'classifications', 'scripts',
                                                                 'weights')}, 'source': entry['source']}
            meta = fetch(METADATA.format(entry['source'].split(' ', 1)[1].rsplit('/', 1)[0]), absent_ok=True)
            if meta is None:
                return family, None, recorded, [], weights
            live = {'name': re.search(r'^name: "([^"]+)"', meta, re.M).group(1),
                    'licence': re.search(r'^license: "([^"]+)"', meta, re.M).group(1),
                    'categories': re.findall(r'^category: "([^"]+)"', meta, re.M),
                    'classifications': re.findall(r'^classifications: "([^"]+)"', meta, re.M),
                    'scripts': [s for s in LIBRARY_SCRIPTS if s in re.findall(r'^subsets: "([^"]+)"', meta, re.M)],
                    'weights': served(family, script)}
            letters = served(family, script, T.script(script)['sample'])
            return family, live, recorded, letters, weights

        # three requests a family, 62 families: eight at a time (measured locally: 21 s to 106 s one after another)
        notes = []
        with ThreadPoolExecutor(max_workers=8) as pool:
            for family, live, recorded, letters, weights in pool.map(observe, sorted(families)):
                breaks, drift = upstream_findings(family, recorded, live, letters, weights)
                if breaks:
                    wrong[family] = breaks
                notes += [f'{family}: {d}' for d in drift]
        write_notices(notes)                             # F2: upstream drift is said, never a red PR
        self.assertEqual(wrong, {})
        self.assertEqual(sorted({e['licence'] for e in families.values()} - set(T.LICENCES)), [])


@unittest.skipUnless(have_browser(), 'playwright is required (CI: browser-python, font-range job, where a skip fails)')
class EveryHebrewPairOnTheLibraryPage(unittest.TestCase):
    def test_every_hebrew_pair_fits_and_loads_in_every_direction_it_serves(self):
        from playwright.sync_api import sync_playwright
        problems, seen = {}, 0
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                ctx = browser.new_context(viewport={'width': 1440, 'height': 900}, reduced_motion='reduce')
                for p in T.pairs('hebrew'):
                    for direction in p['tones']:
                        key, found = f"{p['id']}/{direction}", []
                        doc, _ = L.page(long_content(direction), contract_for(SAMPLE_PALETTE[direction], p))
                        self.assertIn(T.font_link(p), doc, key)
                        page = ctx.new_page()
                        page.set_default_timeout(30_000)
                        page.set_content(doc, wait_until='load')
                        faces = page.evaluate(FACES_JS)
                        seen += len(faces)
                        for width in WIDTHS:
                            page.set_viewport_size({'width': width, 'height': 900})
                            m = page.evaluate(MEASURE)
                            if m['scroll'] > 1:
                                found.append(f'{width}px: the page scrolls sideways by {m["scroll"]}px')
                            found += [f'{width}px: {o}' for o in m['over']]
                        if m['display'] != [p['display']['family']] or m['body'] != [p['body']['family']]:
                            found.append(f"faces in use: headings {m['display']}, text {m['body']}")
                        pair_faces = {p['display']['family'], p['body']['family']}
                        outside = sorted({family for family, _, _ in m['used']} - pair_faces)
                        if outside:
                            found.append(f'text set in a face outside the pair: {outside}')
                        lost = [x for family, weight, text in m['used'] if family in pair_faces
                                for x in missing(faces, [(family, int(weight))], text)]
                        if lost:
                            found.append(f'not loaded: {lost}')
                        page.close()
                        if found:
                            problems[key] = found
            finally:
                browser.close()
        self.assertGreater(seen, 0, 'no font face reached the page: fonts.googleapis.com could not be reached, so it is '
                                    'NOT shown that the pairs load')
        self.assertEqual(problems, {})


if __name__ == '__main__':
    unittest.main()
