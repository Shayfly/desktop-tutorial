"""A free design website of three pages on the real path (OMNI_SITE_FREE_PAGES=owner): the conversation and its approval card, the
director's one brief, the pictures, the three writing calls, the gate and the menu in a real Chromium, the stored version.

The harness is test_site_engine_joined's: the only doubles are the model provider's answers and the image provider's transport.
No paid call, no network. FREE_PAGES_SHOTS=<folder> also writes phone and desktop screenshots of the stored pages.
"""
from __future__ import annotations

import copy
import json
import os
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))

import test_led_conversation as L  # noqa: E402
import test_site_reading as S  # noqa: E402

from omni_prod import autonomous_agents as AA, discovery as d  # noqa: E402
from omni_prod.repository_assets import file_bytes  # noqa: E402
from omni_prod.site_content import crew_review as CR  # noqa: E402
from omni_prod.site_content import full_page as FP  # noqa: E402
from omni_prod.site_content import render as R  # noqa: E402
from tests import test_site_engine_joined as J  # noqa: E402
from tests import test_site_full_page as F  # noqa: E402

REQUEST = F.SAMPLE_PROMPT.strip().replace('אתר בעמוד אחד', 'אתר של 3 עמודים')
ON = {'OMNI_SITE_FREE_PAGES': 'owner'}
FILES = ['index.html', 'menu.html', 'contact.html']
PAGES = [('home', [('top', 'הפתיח'), ('boat', 'מהסירה')]), ('menu', [('grill', 'על הפחמים')]),
         ('contact', [('evening', 'ערב על המזח'), ('come', 'להגיע')])]
AT = {section: page for page, sections in PAGES for section, _ in sections}
CLAUSE = 'אתר של 3 עמודים'


def brief() -> dict:
    out = J.brief()
    out['pages'] = [{'id': page, 'job': 'המבקר מוצא את מה שחיפש', 'sections': [
        {'id': i, 'name': n, 'job': f'המבקר מבין את {n} תוך שנייה'} for i, n in sections]} for page, sections in PAGES]
    out['navigation'] = {'kind': 'drawer', 'items': [{'label': 'תפריט', 'to': 'menu'}, {'label': 'צור קשר', 'to': 'contact'}],
                         'why': 'שלושה עמודים, ובטלפון מגירה אחת'}
    out['motion'] = {'intent': 'כל מנה מביאה את התמונה שלה', 'moments': [{'where': 'grill', 'what': 'תמונת המנה מתחלפת'}]}
    for asset in out['assets']:
        section = asset['place'].split('/')[1]
        asset['place'] = f'{AT.get(section, "home")}/{section}'
    return out


STYLE = '''<style data-148-shared>
:root{--color-primary: PRIMARY;--color-bg:#f4efe3;--color-ink:#10201f}
*{box-sizing:border-box;margin:0;padding:0}
body{background:var(--color-bg);color:var(--color-ink);font-family:'Assistant',system-ui,sans-serif;font-size:1.1rem;line-height:1.6}
header{position:sticky;top:0;z-index:5;display:flex;align-items:center;justify-content:space-between;gap:16px;padding:12px 20px;background:var(--color-primary);color:var(--color-bg)}
header a{color:inherit;display:inline-flex;align-items:center;min-height:44px;gap:10px;text-decoration:none}
header img{width:48px;height:48px;border-radius:50%}
nav{display:flex;gap:22px;align-items:center}
a[aria-current="page"]{border-bottom:3px solid var(--color-bg);font-weight:700}
button{font:inherit;min-height:44px;min-width:44px;padding:0 14px;border:2px solid currentColor;background:none;color:inherit;cursor:pointer}
.menu-open,.menu-shut{display:none}
main{display:block}
section{padding:36px 20px;max-width:980px;margin:0 auto}
h1{font-size:clamp(2.2rem,7vw,4.5rem);line-height:1.05;color:var(--color-primary)}
h2{font-size:2rem;color:var(--color-primary);margin-bottom:14px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,240px),1fr));gap:16px;list-style:none}
img{display:block;max-width:100%;height:auto}
.wide img{width:100%}
form{display:grid;gap:12px;max-width:420px}
label{display:grid;gap:6px;font-weight:700}
input,select{font:inherit;min-height:48px;padding:10px;border:2px solid var(--color-primary);width:100%}
.cta{display:inline-flex;align-items:center;justify-content:center;background:var(--color-primary);color:var(--color-bg);border:0;padding:0 20px;min-height:48px;font-weight:700}
footer{background:var(--color-primary);color:var(--color-bg);padding:28px 20px;display:grid;gap:8px}
footer a{color:inherit;display:inline-flex;align-items:center;min-height:44px}
@media (max-width:760px){
  .menu-open,.menu-shut{display:inline-block}
  nav{position:fixed;inset-block:0;inset-inline-start:0;width:min(300px,86%);flex-direction:column;align-items:flex-start;padding:20px;background:var(--color-primary);visibility:hidden;transform:translateX(104%);transition:transform .25s,visibility 0s linear .25s;z-index:8}
  nav.open{visibility:visible;transform:none;transition:transform .25s}
}
@media (prefers-reduced-motion:reduce){*{transition:none !important}}
</style>'''

SCRIPT = '''<script data-148-shared>
(function () {
  var panel = document.getElementById('menu'), open = document.querySelector('.menu-open'), shut = document.querySelector('.menu-shut');
  function set(on) { panel.classList.toggle('open', on); open.setAttribute('aria-expanded', String(on)); }
  open.addEventListener('click', function () { var on = !panel.classList.contains('open'); set(on); if (on) shut.focus(); });
  shut.addEventListener('click', function () { set(false); open.focus(); });
  panel.querySelectorAll('a').forEach(function (a) { a.addEventListener('click', function () { set(false); }); });
  document.addEventListener('keydown', function (e) {
    if (!panel.classList.contains('open')) return;
    if (e.key === 'Escape') { set(false); open.focus(); return; }
    if (e.key !== 'Tab') return;
    var items = Array.prototype.filter.call(panel.querySelectorAll('a[href], button'), function (el) { return el.getClientRects().length > 0; });
    var first = items[0], last = items[items.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  });
})();
</script>'''

DISHES = (('דניס שלם על הפחמים', '128 ₪'), ('ברבוניות מטוגנות', '96 ₪'), ('פילה לברק על עשבים', '112 ₪'),
          ('קלמארי על הפלנצ׳ה', '74 ₪'), ('מרק דגים של הבית', '58 ₪'))


def pages_from(user: str) -> dict:
    """The three pages, with every picture the writer was told about, by the address it was told."""
    rows, pairs = J.told(user)
    at = {r['id']: r for r in rows}
    assert at and {i: r['src'] for i, r in at.items()} == dict(pairs), (sorted(at), pairs)

    def img(ident):
        r = at[ident]
        lazy = ' loading="lazy"' if r['loading'] == 'lazy' else ''
        return f'<img data-148-asset="{ident}" src="{r["src"]}" alt="{r["alt"]}" width="{r["width"]}" height="{r["height"]}"{lazy}>'

    primary = set(re.findall(r'--color-primary[\\]?"?\s*:\s*[\\]?"?(#[0-9a-fA-F]{6})', user))
    assert len(primary) == 1, primary
    style = STYLE.replace('PRIMARY', primary.pop())
    header = ('<header data-148-part="header"><a href="index.html">' + (img('logo') if 'logo' in at else '') + 'המזח של נוגה</a>'
              '<button class="menu-open" type="button" aria-controls="menu" aria-expanded="false">תפריט</button>'
              '<nav id="menu" data-148-part="nav" data-148-panel aria-label="עמודי האתר">'
              '<button class="menu-shut" type="button" data-148-close>סגירה</button>'
              '<a href="index.html">בית</a><a href="menu.html">תפריט</a><a href="contact.html">צור קשר</a></nav></header>')
    footer = ('<footer data-148-part="footer"><p>המזח של נוגה, שדרות הנמל 12, יפו</p>'
              '<p><bdi dir="ltr">א׳–ה׳ 12:00–23:00</bdi></p>'
              '<a href="tel:+972501234567" data-148-fn="call"><bdi dir="ltr">050-1234567</bdi></a>'
              '<a href="https://wa.me/972501234567" data-148-fn="contact_whatsapp">הודעה בוואטסאפ</a></footer>')

    def page(title, body, head=True):
        shared = (style, header, footer, SCRIPT) if head else ('', '<header data-148-part="header"></header>',
                                                                '<footer data-148-part="footer"></footer>', '')
        return ('<!doctype html>\n<html lang="he" dir="rtl">\n<head>\n<meta charset="utf-8">\n'
                '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
                f'<title>{title}</title>\n{shared[0]}\n</head>\n<body>\n{shared[1]}\n<main>\n{body}\n</main>\n{shared[2]}\n'
                f'{shared[3]}\n</body>\n</html>\n')

    evenings = [f'evening-{k}' for k in range(1, 13)]
    home = ('<section id="top" class="wide">' + img('hero') + '<h1>המזח של נוגה</h1><p>הדגים מגיעים כל בוקר מסירות הדייג של '
            'יפו. הגריל עובד על פחמים. יושבים על המזח, מול המים.</p><a class="cta" href="contact.html">הזמנת שולחן</a></section>'
            '<section id="boat"><h2>מהסירה</h2><div class="grid">' + img('catch') + img('coals') + '</div></section>')
    menu = ('<section id="grill"><h1>על הפחמים</h1><p>הגריל עובד על פחמים, והדגים מגיעים כל בוקר מסירות הדייג של יפו.</p>'
            '<ul class="grid">' + ''.join(
                f'<li data-148-item="dish">{img(i)}<h2 data-148-field="name">{n}</h2><p data-148-field="price">{p}</p></li>'
                for i, (n, p) in zip(('dish-bream', 'dish-mullet', 'dish-bass', 'dish-squid', 'dish-soup'), DISHES)) + '</ul></section>')
    contact = ('<section id="evening"><h1>ערב על המזח</h1><p>יושבים על המזח, מול המים.</p><div class="grid">'
               + ''.join(img(i) for i in evenings) + '</div></section>'
               '<section id="come"><h2>להגיע</h2><p>שדרות הנמל 12, יפו. אפשר להזמין שולחן בוואטסאפ.</p>'
               '<form method="get" action="https://wa.me/972501234567" data-wa="https://wa.me/972501234567" '
               'data-148-fn="contact_whatsapp"><label>שם מלא<input name="name" autocomplete="name"></label>'
               '<label>טלפון<input name="phone" inputmode="tel" autocomplete="tel"></label>'
               '<button class="cta" type="submit">שליחה בוואטסאפ</button></form></section>')
    return {'index.html': page('המזח של נוגה', home), 'menu.html': page('על הפחמים · המזח של נוגה', menu, head=False),
            'contact.html': page('להגיע · המזח של נוגה', contact, head=False)}


class Model(J.Model):
    """The model provider of the worker (its only double): one director brief, then one page per writing call."""
    spoil: tuple = ()        # pages left out of the answer

    def complete_json(self, **kw):
        if '`pages`: these 3 pages' in kw['system']:
            Model.log.append({'role': 'art_director', 'user': kw['user'], 'system': kw['system']})
            answer = copy.deepcopy(brief())
            answer['palette'].update(json.loads(kw['user']).get('locked_colours') or {})
            return answer
        if kw['system'].startswith(AA._GENERATOR_BASE):
            asked = re.search(r'NOW write ONLY public/([a-z]+\.html)', kw['user'])
            name = asked.group(1) if asked else 'index.html'
            Model.log.append({'role': 'generator', 'user': kw['user'], 'file': name})
            if name in self.spoil:
                return {'files': [{'path': 'public/other.html', 'content': 'x'}]}
            return {'files': [{'path': f'public/{name}', 'content': pages_from(kw['user'])[name]}]}
        if kw['system'] == CR.SYSTEM:             # it was shown every page, and answers each picture with words of that page
            shown = [r['picture'] for r in json.loads(kw['user'])['pictures']]
            Model.log.append({'role': 'reviewer', 'user': kw['user'], 'pictures': shown})
            words = {'/menu.html': 'ברבוניות מטוגנות', '/contact.html': 'להגיע', '/': 'מהסירה'}
            return {'schema': CR.SCHEMA, 'verdict': 'pass', 'scores': {'identity': 8, 'hierarchy': 8, 'not_a_template': 8},
                    'seen': {label: [words[label.split()[0]]] for label in shown}, 'findings': []}
        return super().complete_json(**kw)


def approved():
    """(the card turn, the reply before the build button, the approved build prompt): the real conversation and approval."""
    by_message = {REQUEST: [S.dec('site.pages.several', 'required', CLAUSE)]}

    def script(n, message, led, b):
        out = L.natural(n, message, led, b)
        out['asks_shop'] = out['asks_booking'] = 'not_asked'
        if by_message.get(message):
            out['semantic_decisions'] = by_message[message]
        return out
    with mock.patch.dict(os.environ, ON):
        turns, sup, _, _ = L.drive([REQUEST, *S.ANSWERS], script, **S.ON)
        card = L.summary_turns(turns)[-1]
        after = L.approve(sup, card, **S.ON)
        return card, after, d.build_prompt(sup.briefs.latest(L.PROJECT).brief)[0]


def setUpModule():
    unittest.enterModuleContext(mock.patch.dict(os.environ, F.NO_WAY_OUT))


@unittest.skipUnless(F.CHROMIUM, 'chromium is not installed')
class ThreePagesOnTheRealPath(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.card, cls.after, cls.prompt = approved()
        with mock.patch.object(J, 'Model', Model):
            cls.world = J.World()
            cls.h, cls.engine, cls.outcome, cls.raised = cls.world.build(cls.prompt, **ON)

    def test_the_card_named_the_pages_and_the_estimate_before_the_approval(self):
        rows = S.rows_of(self.card)
        self.assertIn('3 עמודים (בית · תפריט · צור קשר)', rows['מה תקבלו'])
        self.assertIn('האתר: 3 עמודים (בית, תפריט, צור קשר)', self.after.reply)
        self.assertIn('כל עמוד נוסף', self.after.reply)
        self.assertIn('Free design pages v1: ["home", "menu", "contact"]', self.prompt)    # what the builder holds to

    def test_the_three_pages_are_written_judged_and_stored_as_one_site(self):
        h = self.h
        self.assertIsNone(self.raised)
        evidence = h.final['evidence_json']
        route = evidence['site_route']
        self.assertEqual(self.outcome, 'ready', (h.final.get('error_text'), route.get('full_page')))
        self.assertEqual(route['reason'], 'owner_full_page')
        self.assertEqual(route['full_page']['findings'], [], route['full_page'])
        self.assertEqual(route['full_page']['controls'], {'status': 'RUN', 'findings': 0, 'pages': FILES, 'menu_followed': 6})
        self.assertEqual([c['file'] for c in Model.log if c['role'] == 'generator'], FILES)
        self.assertEqual(sum(c['role'] == 'art_director' for c in Model.log), 1)        # one look for the whole site
        self.assertEqual(route['crew']['review']['status'], 'passed', route['crew']['review'])
        seen = [c['pictures'] for c in Model.log if c['role'] == 'reviewer'][0]
        self.assertEqual({label.split()[0] for label in seen}, {'/', '/menu.html', '/contact.html'})       # every page is judged

        repo = h.workspace.commit.call_args.kwargs['repository']
        pages = {f: repo[f'public/{f}'] for f in FILES}
        self.assertEqual(repo['app.py'], R.app_py(FILES))
        shared = {name: re.search(pattern, pages['index.html'], re.S).group(0) for name, pattern in
                  (('style', r'<style data-148-shared>.*?</style>'), ('footer', r'<footer\b.*?</footer>'))}
        for f, page in pages.items():
            self.assertIn(shared['style'], page, f)
            self.assertIn(shared['footer'].replace(' aria-current="page"', ''), page.replace(' aria-current="page"', ''), f)
            self.assertIn(f'<a href="{f}" aria-current="page">', page, f)
            # 2026-12-30, the owner: no logo was chosen or uploaded, so every header shows the business name alone
            self.assertIn('<a href="index.html">המזח של נוגה</a>', page.replace(' aria-current="page"', ''), f)
            self.assertNotIn('data-148-asset="logo"', page, f)
            self.assertIn('Content-Security-Policy', page, f)
        self.assertIn(FP.form_code('https://wa.me/972501234567'), pages['contact.html'])
        record = json.loads(repo['.omni/project.json'])['site']
        self.assertEqual([(p['id'], p['file']) for p in record['pages']],
                         [('home', 'public/index.html'), ('menu', 'public/menu.html'), ('contact', 'public/contact.html')])
        for asset in record['assets']:
            self.assertTrue(any(asset['file'] in page for page in pages.values()), asset['id'])
            self.assertGreater(len(file_bytes(asset['file'], repo[asset['file']])), 0)
        out = os.environ.get('FREE_PAGES_SHOTS')
        if out:
            _shots(repo, Path(out))


@unittest.skipUnless(F.CHROMIUM, 'chromium is not installed')
class APageTheWriterLeftOut(unittest.TestCase):
    def test_the_build_fails_and_nothing_is_stored(self):
        _, _, prompt = approved()
        with mock.patch.object(J, 'Model', Model), mock.patch.object(Model, 'spoil', ('contact.html',)):
            world = J.World()
            h, _, outcome, raised = world.build(prompt, **ON)
        self.assertNotEqual(outcome, 'ready')
        self.assertIn('public/contact.html', str(raised or h.final.get('error_text')))
        self.assertFalse(h.workspace.commit.called)


def _shots(repo: dict, out: Path) -> None:
    """Phone and desktop pictures of the stored pages, served as their own files (not part of the check)."""
    from playwright.sync_api import sync_playwright
    out.mkdir(parents=True, exist_ok=True)
    types = {'.html': 'text/html; charset=utf-8', '.png': 'image/png', '.webp': 'image/webp', '.jpg': 'image/jpeg'}
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=F.CHROMIUM, args=['--no-sandbox', '--host-resolver-rules=MAP * ~NOTFOUND'])
        for name, size, phone in (('phone', (390, 844), True), ('desktop', (1280, 800), False)):
            page = browser.new_page(viewport={'width': size[0], 'height': size[1]}, is_mobile=phone, has_touch=phone)

            def serve(route):
                path = route.request.url.split('/', 3)[3].split('?')[0].split('#')[0] or 'index.html'
                for candidate in (path, f'public/{path}'):
                    if candidate in repo:
                        return route.fulfill(body=file_bytes(candidate, repo[candidate]),
                                             content_type=types.get(Path(candidate).suffix, 'application/octet-stream'))
                return route.abort()
            page.route('**/*', serve)
            for f in FILES:
                page.goto(f'http://shots.test/{f}', wait_until='load')
                page.wait_for_timeout(600)
                page.screenshot(path=str(out / f'{name}-{f.split(".")[0]}.png'))
            if phone:
                page.goto('http://shots.test/index.html', wait_until='load')
                page.click('.menu-open')
                page.wait_for_timeout(600)
                page.screenshot(path=str(out / 'phone-menu-open.png'))
            page.close()
        browser.close()


if __name__ == '__main__':
    unittest.main()
