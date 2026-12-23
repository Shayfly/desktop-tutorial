"""The owner's checks of skills that were prompt text only: ui_states, error_resilience, request_fidelity, performance_basics, landing_conversion
(omni_prod/skill_checks.py, OMNI_SKILL_CHECKS, off by default).

Real path: the real checks read whole repositories; they run inside the real ProductReviewExecutor, installed as the worker
installs them, under the real AutonomousProductEngine, and the production worker job writes the evidence. The generator, the
repairer and the sandbox are fakes (no model, no Docker). False alarms are counted over the products of
tests/skill_checks_corpus.py. No production repository of an application is stored here, so false alarms on real customer
applications are not measured (said in the report). Mutations: tests/negative_controls/skill_checks.json.
"""
from __future__ import annotations

import json
import os
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from omni_prod import probe_manifest as M
from omni_prod import skill_checks as C
from omni_prod import skills_runtime as R
from omni_prod.autonomous_core import AutonomousProductEngine
from omni_prod.browser_fixtures import fixture_repository
from omni_prod.product_review import ProductReviewExecutor, install_review_request
from omni_prod.skill_effect import CHECKS_RAN_CLEAN, FINDING_OPEN, GUIDANCE_ONLY, skill_effects
from tests import skill_checks_corpus as corpus
from tests.test_app_states import APP, HANDLER, _Arch, _Files, _Sandbox, app, changed
from tests.worker_build_source import worker_build_source

ROOT = Path(__file__).resolve().parents[1]
OWNER, OTHER = 'usr_GCWlMxENgr9vpwph', 'usr_someoneelse'
SKILLS = {s.key: s for s in R.WEB_SKILLS if s.owner_checks}
NO_LOGIN = 'אתר תדמית לסטודיו לפילאטיס בחיפה, בלי התחברות.'
WORDS = 'שיעורי פילאטיס מכשירים בקבוצות קטנות, עם ליווי אישי של מדריכה מוסמכת בכל אימון. ' * 5


def judge(check, repository, request=NO_LOGIN, **context):
    return check(repository, {'request': request, 'skill_checks': 'repair', **context})


def page(body='', script='', lang='he', direction='rtl'):
    return {'index.html': f'<!doctype html>\n<html lang="{lang}" dir="{direction}"><head><meta charset="utf-8"><title>x</title></head>\n'
                          f'<body>{body}\n<script>\n{script}\n</script></body></html>'}


def repairing(name):
    """The path a check takes once it is declared `repairs: True`. No check is today."""
    return mock.patch.dict(M.SKILL_CHECK_PROBES, {name: {**M.SKILL_CHECK_PROBES[name], 'repairs': True}})


def not_judged(test, check, repository, request=NO_LOGIN):
    with test.assertRaises(C.NotJudged) as said:
        judge(check, repository, request)
    test.assertTrue(str(said.exception))


class TheFlag(unittest.TestCase):
    def mode(self, value, account):
        with mock.patch.dict(os.environ):
            os.environ.pop('OMNI_SKILL_CHECKS', None)
            if value is not None:
                os.environ['OMNI_SKILL_CHECKS'] = value
            return C.mode(account)

    def test_off_by_default_and_for_everyone_but_the_owner(self):
        self.assertEqual([self.mode(v, OWNER) for v in (None, '', 'off', 'report', 'repair')],
                         ['off', 'off', 'off', 'report', 'repair'])
        for account in (OTHER, None, ''):
            self.assertEqual([self.mode(v, account) for v in ('report', 'repair')], ['off', 'off'])

    def test_an_unknown_value_raises_for_every_account(self):
        for account in (OWNER, OTHER, None):
            for value in ('on', '1', 'true', 'owner', 'repairs'):
                with self.subTest(account=account, value=value), self.assertRaises(ValueError):
                    self.mode(value, account)

    def test_nothing_in_the_deployment_turns_it_on(self):
        for folder in ('.github', 'infra', 'scripts', 'deploy'):
            for path in (ROOT / folder).rglob('*'):
                if path.is_file() and path.suffix in ('.sh', '.yml', '.yaml', '.env', '.json', '.toml', ''):
                    self.assertNotIn('OMNI_SKILL_CHECKS', path.read_text(encoding='utf-8', errors='replace'), path)


class TheDeclaration(unittest.TestCase):
    def test_every_check_is_declared_beside_the_other_probes_and_nowhere_twice(self):
        attached = {c.__name__: s.key for s in R.WEB_SKILLS for c in s.owner_checks}
        self.assertEqual(attached, {n: d['skill'] for n, d in M.SKILL_CHECK_PROBES.items()})
        self.assertEqual(set(SKILLS), {'skill.ui_states', 'skill.error_resilience', 'skill.request_fidelity',
                                       'skill.performance_basics', 'skill.landing_conversion'})
        self.assertFalse(set(attached) & set(M.PROBES))

    def test_report_only_says_why(self):
        report_only = {n for n, d in M.SKILL_CHECK_PROBES.items() if not d['repairs']}
        self.assertEqual(report_only, set(M.SKILL_CHECK_PROBES))       # none repairs until it is calibrated on real builds
        self.assertTrue(all(M.SKILL_CHECK_PROBES[n].get('why') for n in report_only))


class UiStates(unittest.TestCase):
    SHOW = ("function say(text) {{\n  const b = document.getElementById('banner');\n  {first}\n  b.textContent = text;\n"
            "  setTimeout(() => {{ {hide} }}, 3000);\n}}\nsave.addEventListener('click', () => say('נשמר'));")

    def test_the_library_defect_is_found_at_its_line(self):
        found = judge(C._message_never_returns, fixture_repository(feedback_bug=True))
        self.assertEqual([f.file for f in found], ['app.py:15'])
        line = fixture_repository(feedback_bug=True)['app.py'].split('\n')[14]
        self.assertIn("style.display='none'", line)
        self.assertEqual(judge(C._message_never_returns, fixture_repository()), [])

    def test_a_hebrew_message_hidden_by_attribute(self):
        body = '<div id="banner" role="status" hidden></div>'
        broken = page(body, self.SHOW.format(first='', hide='b.hidden = true;'))
        good = page(body, self.SHOW.format(first='b.hidden = false;', hide='b.hidden = true;'))
        self.assertEqual(len(judge(C._message_never_returns, broken)), 1)
        self.assertEqual(judge(C._message_never_returns, good), [])

    def test_shown_again_by_a_function_with_a_name(self):
        script = ("const banner = document.querySelector('#banner');\nfunction hide() { banner.style.display = 'none'; }\n"
                  "function say(t) { %s banner.textContent = t; setTimeout(hide, 2500); }\nf.onsubmit = () => { say('נשמר'); };")
        self.assertEqual(len(judge(C._message_never_returns, page('', script % ''))), 1)
        self.assertEqual(judge(C._message_never_returns, page('', script % "banner.style.display = 'block';")), [])

    def test_a_splash_screen_and_an_element_it_cannot_follow_say_nothing(self):
        splash = "setTimeout(() => { document.getElementById('splash').style.display = 'none'; }, 900);"
        self.assertEqual(judge(C._message_never_returns, page('<div id="splash"></div>', splash)), [])
        passed = "function say(el, t) { el.textContent = t; setTimeout(() => { el.hidden = true; }, 900); }"
        self.assertEqual(judge(C._message_never_returns, page('', passed)), [])
        commented = "// b.hidden = true\nfunction say(t) { const b = document.getElementById('b'); b.textContent = t; }"
        self.assertEqual(judge(C._message_never_returns, page('', commented)), [])
        not_judged(self, C._message_never_returns, {'index.html': '<html><body><p>שלום</p></body></html>'})

    def test_a_second_send(self):
        send = "async function go(e) { %s await fetch('/lead', {method: 'POST', body: '{}'}); }"
        self.assertEqual(len(judge(C._second_send_open, page('', send % ''))), 1)
        for guard in ('e.submitter.disabled = true;', 'if (sending) return; sending = true;'):
            self.assertEqual(judge(C._second_send_open, page('', send % guard)), [])
        not_judged(self, C._second_send_open, page('', "fetch('/items').then(r => r.json());"))

    def test_the_three_states_of_a_screen_that_loads_data(self):
        self.assertEqual(judge(C._data_states_missing, app(), APP), [])
        found = judge(C._data_states_missing, changed('data-state="empty"', 'id="empty"'), APP)
        self.assertEqual([f.problem.split(':')[0] for f in found], ['APP_NO_EMPTY_STATE'])

    def test_states_shown_by_another_file_than_the_one_that_fetches(self):
        api = "export async function items() { const r = await fetch('/items'); if (!r.ok) throw new Error(); return r.json(); }"
        view = ("import {items} from './api.js';\nconst box = document.getElementById('box');\nasync function load() {\n  box.dataset.state = 'loading';\n"
                "  try { const all = await items(); box.dataset.state = all.length ? 'ready' : 'empty'; } catch (e) { box.dataset.state = 'error'; }\n}\nload();")
        inline = {**page('<div id="box"></div>', view), 'api.js': api}
        by_name = {'index.html': '<!doctype html><html lang="he" dir="rtl"><head><title>x</title></head><body><div id="box"></div>'
                                 '<script type="module" src="view.js"></script></body></html>', 'view.js': view, 'api.js': api}
        for name, repository in {'in the page': inline, 'in a file the page loads': by_name}.items():
            with self.subTest(name):
                self.assertEqual(judge(C._data_states_missing, repository), [])
                missing = {p: t.replace(" : 'empty'", " : 'ready'") for p, t in repository.items()}
                self.assertEqual([f.problem.split(':')[0] for f in judge(C._data_states_missing, missing)], ['APP_NO_EMPTY_STATE'])
        module = {**page('<div id="box"></div>', "import {show} from './show.js';\nfetch('/items').then(r => r.json()).then(show);"),
                  'show.js': view.split('\n', 1)[1].replace('await items()', '[]')}
        self.assertEqual(judge(C._data_states_missing, module), [])
        passed_on = view.replace("box.dataset.state = 'loading'", "put('loading')").replace("box.dataset.state = all.length ? 'ready' : 'empty'",
                         "put(all.length ? 'ready' : 'empty')").replace("box.dataset.state = 'error'", "put('error')") + "\nfunction put(s) { box.dataset.state = s; }"
        self.assertEqual(judge(C._data_states_missing, {**page('<div id="box"></div>', passed_on), 'api.js': api}), [])
        two = {**inline, 'other.html': page('<ul id="l"></ul>', "fetch('/other').then(r => r.json());")['index.html']}
        self.assertEqual(len([f for f in judge(C._data_states_missing, two) if f.file.startswith('other.html')]), 3)   # another page's states



class ErrorResilience(unittest.TestCase):
    def test_the_error_text_sent_to_the_visitor(self):
        self.assertEqual(judge(C._server_error_exposed, app(), APP), [])
        broken = changed(HANDLER, '        except Exception as exc:\n            return self._json(500, {"error": str(exc)})\n')
        found = judge(C._server_error_exposed, broken, APP)
        self.assertEqual([f.problem.split(':')[0] for f in found], ['APP_TRACEBACK_TO_CLIENT'])
        path, line = found[0].file.split(':')
        self.assertIn('str(exc)', '\n'.join(broken[path].split('\n')[int(line) - 2:int(line) + 1]))

    def test_a_traceback_written_only_to_a_local_log(self):
        answer = '            return self._json(500, {"error": "לא הצלחנו לשמור, נסו שוב"})\n'
        with_except = lambda body: changed(HANDLER, '        except Exception as exc:\n' + body)
        written = {'with open': '            with open("errors.log", "a") as log_file:\n                log_file.write(traceback.format_exc())\n',
                   'open and write': '            open("errors.log", "a").write(str(exc))\n',
                   'a path': '            Path("errors.log").write_text(traceback.format_exc())\n',
                   'a function of the product': '            write_log(traceback.format_exc())\n'}
        for name, body in written.items():
            with self.subTest(name):
                self.assertEqual(judge(C._server_error_exposed, with_except(body + answer), APP), [])
        sent = {'the log and then the answer': written['with open'] + '            return self._json(500, {"error": str(exc)})\n',
                'the socket': '            self.wfile.write(str(exc).encode())\n' + answer,
                'both on one line': '            write_log(str(exc)); self._json(500, {"error": str(exc)})\n',
                'a name that is also the socket': '            out = open("errors.log", "a")\n            out = self.wfile\n            out.write(str(exc))\n'}
        for name, body in sent.items():
            with self.subTest(name):
                self.assertEqual([f.problem.split(':')[0] for f in judge(C._server_error_exposed, with_except(body), APP)], ['APP_TRACEBACK_TO_CLIENT'])

    def test_a_data_request_nothing_catches(self):
        self.assertEqual(judge(C._failed_request_silent, app(), APP), [])
        broken = page('<ul id="l"></ul>', "async function load() {\n  const r = await fetch('/items');\n  if (r.ok) draw(await r.json());\n}\nload();")
        found = judge(C._failed_request_silent, broken)
        self.assertEqual([f.file for f in found], ['index.html:6'])
        self.assertIn("fetch('/items')", broken['index.html'].split('\n')[5])
        self.assertEqual(judge(C._failed_answer_shown, broken), [])

    def test_a_line_inside_a_page_kept_in_python_is_the_line_of_the_file(self):
        found = judge(C._failed_request_silent, fixture_repository())
        path, line = found[0].file.split(':')
        self.assertIn("await fetch('/items')", fixture_repository()[path].split('\n')[int(line) - 1])

    SERVER = ('import json, sqlite3\nfrom http.server import BaseHTTPRequestHandler\n'
              'def save(body):\n    with sqlite3.connect("d") as c:\n        c.execute("INSERT INTO t VALUES (?)", (body["שם"],))\n'
              'class H(BaseHTTPRequestHandler):\n    def _body(self):\n        return json.loads(self.rfile.read(9))\n'
              '    def do_POST(self):\n{post}\n')

    def test_a_request_that_ends_with_no_answer(self):
        bare = {'app.py': self.SERVER.format(post='        save({"שם": 1})')}
        self.assertEqual([f.file for f in judge(C._request_can_drop, bare)], ['app.py:5'])
        body = {'app.py': self.SERVER.format(post='        b = self._body()')}
        self.assertEqual([f.file for f in judge(C._request_can_drop, body)], ['app.py:8'])
        wrapped = '        try:\n            save(self._body())\n        except Exception:\n            self.send_error(500)'
        self.assertEqual(judge(C._request_can_drop, {'app.py': self.SERVER.format(post=wrapped)}), [])

    def test_a_failure_the_author_named_and_a_rollback_are_not_reported(self):
        named = ('        c = sqlite3.connect("d")\n        try:\n            c.execute("INSERT INTO t VALUES (1)")\n'
                 '        except sqlite3.IntegrityError:\n            c.execute("ROLLBACK")')
        self.assertEqual(judge(C._request_can_drop, {'app.py': self.SERVER.format(post=named)}), [])

    def test_the_wrong_catch_does_not_count_and_another_framework_is_not_judged(self):
        wrong = '        try:\n            save(self._body())\n        except KeyError:\n            self.send_error(400)'
        self.assertEqual(len(judge(C._request_can_drop, {'app.py': self.SERVER.format(post=wrong)})), 1)
        not_judged(self, C._request_can_drop, {'app.py': 'from flask import Flask\napp = Flask(__name__)\n'})


class RequestFidelity(unittest.TestCase):
    FORM = '<form><label>סיסמה <input name="p" type="password"></label><button>התחברות</button></form>'

    def test_a_password_on_a_page_that_was_to_have_no_sign_in(self):
        found = judge(C._excluded_sign_in_page, page(self.FORM))
        self.assertEqual([f.file for f in found], ['index.html:3'])
        self.assertEqual(judge(C._excluded_sign_in_page, page('<form><input name="phone" type="tel"></form>')), [])

    def test_when_sign_in_was_asked_or_cannot_be_told_nothing_is_said(self):
        for request in ('אתר עם התחברות ללקוחות', 'אתר בלי התחברות לגולשים, עם כניסה למנהל', APP):
            with self.subTest(request):
                not_judged(self, C._excluded_sign_in_page, page(self.FORM), request)

    def test_the_owners_own_briefs_are_read_as_they_were_written(self):
        for name in ('pilates_brief_owner_2026-12-14.txt', 'ofek_studio_brief_owner_2026-12-15.txt',
                     'restaurant_signup_brief_prj_ew8oU7NcHpnytw.txt'):
            text = (ROOT / 'tests' / 'fixtures' / name).read_text(encoding='utf-8')
            with self.subTest(name):
                self.assertEqual(len(judge(C._excluded_sign_in_page, page(self.FORM), text)), 1)

    def test_a_sign_in_route(self):
        server = 'def do_GET(self):\n    if self.path == "/login":\n        pass\n'
        self.assertEqual([f.file for f in judge(C._excluded_sign_in_route, {'app.py': server})], ['app.py:2'])
        self.assertEqual(judge(C._excluded_sign_in_route, {'app.py': '# no /login here\nX = "/lessons"\n'}), [])
        only_a_test = {'app.py': 'X = 1\n', 'tests/test_app.py': 'assert get("/login").status == 404\nR = "/login"\n'}
        self.assertEqual(judge(C._excluded_sign_in_route, only_a_test), [])

    def test_the_language_of_the_request(self):
        english = page('<main><p>' + 'Small group reformer classes with a certified trainer. ' * 6 + '</p></main>', lang='en', direction='ltr')
        hebrew = page(f'<main><h1>Reformer Studio</h1><p>{WORDS}</p></main>')
        arabic = page('<main><p>' + 'دروس بيلاتس في مجموعات صغيرة مع مدربة معتمدة. ' * 6 + '</p></main>', lang='ar')
        self.assertEqual([len(judge(C._page_in_another_language, r)) for r in (english, hebrew, arabic)], [1, 0, 1])
        request = 'موقع لاستوديو بيلاتس في الناصرة'
        self.assertEqual([len(judge(C._page_in_another_language, r, request)) for r in (english, hebrew, arabic)], [1, 1, 0])
        for said in ('אתר לסטודיו, בעברית ובאנגלית', 'אתר באנגלית לסטודיו לפילאטיס בחיפה', 'אתר דו-לשוני לסטודיו', 'אתר דו לשוני לסטודיו',
                     'موقع باللغة الإنجليزية لاستوديو', 'A pilates studio site'):
            not_judged(self, C._page_in_another_language, english, said)
        not_judged(self, C._page_in_another_language, page('<p>Hi</p>'))

    def test_an_integration_the_customer_chose_to_build_without(self):
        request = corpus.request_for(page(WORDS))
        embedded = page('<iframe src="https://www.google.com/maps/embed?pb=1"></iframe>\n<form action="https://www.paypal.com/pay"></form>')
        self.assertEqual([f.file for f in judge(C._excluded_integration_on_page, embedded, request)], ['index.html:4', 'index.html:3'])
        for link in ('<a href="https://maps.google.com/?q=haifa">ניווט</a>', '<a href="https://www.paypal.com/donate/?id=1">תרומה</a>',
                     '<a href="https://stripe.com/docs">איך זה עובד</a>', '<p>שלמו לנו בכתובת https://www.paypal.com/dana</p>'):
            self.assertEqual(judge(C._excluded_integration_on_page, page(link), request), [])
        not_judged(self, C._excluded_integration_on_page, embedded)


ORDERS = """import sqlite3
def items_of(conn, order_id):
    return conn.execute("SELECT * FROM items WHERE order_id = ?", (order_id,)).fetchall()
def orders(conn):
    rows = conn.execute("SELECT * FROM orders ORDER BY id").fetchall()
    out = []
    for row in rows:
        order = dict(row)
        order["items"] = BODY
        out.append(order)
    return out
"""
PER_ROW = '[dict(i) for i in conn.execute("SELECT * FROM items WHERE order_id = ?", (row["id"],))]'


class PerformanceBasics(unittest.TestCase):
    def found(self, body=PER_ROW, **swap):
        text = ORDERS.replace('BODY', body)
        for old, new in swap.values():
            self.assertIn(old, text)
            text = text.replace(old, new)
        return judge(C._query_per_row, {'app.py': text})

    def test_a_query_for_each_row(self):
        self.assertEqual([f.file for f in self.found()], ['app.py:9'])
        self.assertEqual([f.file for f in self.found('items_of(conn, order["id"])')], ['app.py:9'])
        inline = 'def f(conn):\n    return [conn.execute("SELECT n FROM c WHERE id=?", (r[0],)).fetchone() for r in conn.execute("SELECT id FROM o")]\n'
        self.assertEqual([f.file for f in judge(C._query_per_row, {'app.py': inline})], ['app.py:2'])

    def test_what_is_not_a_query_for_each_row(self):
        self.assertEqual(self.found('by_id.get(row["id"], [])'), [])
        self.assertEqual(self.found('conn.execute("SELECT 1").fetchone()'), [])
        self.assertEqual(self.found(few=('ORDER BY id', 'ORDER BY id LIMIT 10')), [])
        self.assertEqual(self.found(once=('def orders', 'def migrate_orders')), [])
        self.assertEqual(self.found(lock=('order_id = ?", (row', 'order_id = ? FOR UPDATE", (row')), [])
        self.assertEqual(self.found(stop=('        out.append(order)', '        if order["items"]: break')), [])
        self.assertEqual(self.found(fixed=('in rows:', 'in ({"id": 1}, {"id": 2}):')), [])
        not_judged(self, C._query_per_row, page('שלום'))

    def test_the_platforms_own_queries(self):
        """A larger sample of ordinary code than the corpus has: none of its loops is a query for each row (read one by one)."""
        code = {str(p): p.read_text(encoding='utf-8') for p in sorted((ROOT / 'omni_prod').rglob('*.py'))}
        self.assertEqual(judge(C._query_per_row, code), [])

    def test_a_page_of_code_is_weighed_without_its_pictures(self):
        code, picture = 'x' * 160_000, '<img alt="א" src="data:image/png;base64,' + 'A' * 400_000 + '">'
        self.assertEqual([f.file for f in judge(C._page_code_heavy, page(script=code))], ['index.html'])
        self.assertEqual(judge(C._page_code_heavy, page(picture)), [])
        self.assertEqual([f.file for f in judge(C._page_code_heavy, page('א' * 80_000))], ['index.html'])      # bytes, not letters
        not_judged(self, C._page_code_heavy, {'app.py': 'x = 1'})


class LandingConversion(unittest.TestCase):
    BODY = '<section><h1>סטודיו</h1><a href="tel:+97231234567">חייגו</a></section><section>מחירים</section>'
    GIVEN = 'אתר לסטודיו לפילאטיס. כתובת: רחוב הרצל 10, חיפה. טלפון 04-8123456.'

    def site(self, head, body=BODY, lang='he', direction='rtl'):
        return {'index.html': f'<!doctype html>\n<html lang="{lang}" dir="{direction}"><head>\n{head}</head><body>{body}</body></html>'}

    def test_a_site_with_no_title_of_its_own(self):
        for head in ('', '<title> </title>', '<title>Document</title>', '<title>כותרת</title>'):
            with self.subTest(head):
                self.assertEqual([f.file for f in judge(C._site_without_title, self.site(head))], ['index.html'])
        icon = self.BODY + '<svg><title>טלפון</title></svg>'
        self.assertEqual(len(judge(C._site_without_title, self.site('', icon))), 1)
        for head in ('<title>פילאטיס בחיפה | סטודיו נועה</title>', '<TITLE data-x="1">Noa &amp; Co</TITLE>'):
            self.assertEqual(judge(C._site_without_title, self.site(head)), [])

    def test_an_app_and_a_fragment_are_not_a_website(self):
        for body in ('<section>לקוחות</section><section>תורים</section>', '<a href="tel:+97231234567">דנה</a>',
                     self.BODY + '<input type="password">'):
            not_judged(self, C._site_without_title, self.site('', body))
        not_judged(self, C._site_without_title, {'part.html': self.BODY})

    def test_an_approved_content_only_site_is_judged_without_a_contact_action(self):
        from omni_prod.product_architect import _CONTENT_ONLY_PROMPT
        brief = ('אתר תוכן\n--- Approved project brief (binding; fingerprint 0123456789abcdef) ---\n' + '\n'.join(_CONTENT_ONLY_PROMPT) + '\n')
        self.assertEqual(len(judge(C._site_without_title, self.site('', '<p>שלום</p>'), brief)), 1)

    def test_the_words_of_a_search_result(self):
        good = '<title>פילאטיס בחיפה</title><meta name="description" content="שיעורים בקבוצות קטנות">'
        self.assertEqual(judge(C._search_result_text, self.site(good)), [])
        for head, said in ((good.replace('name="description"', 'property="og:description"'), 'no meta description'),
                           (good.replace('פילאטיס בחיפה', 'א' * 61), '61'), (good.replace('שיעורים', 'א' * 170), 'is cut')):
            with self.subTest(said):
                self.assertIn(said, judge(C._search_result_text, self.site(head))[0].problem)

    def test_structured_data_for_an_address_that_was_given(self):
        data = '<script type="application/ld+json">{"@type": "LocalBusiness"}</script>'
        self.assertEqual(judge(C._business_data_missing, self.site(data), self.GIVEN), [])
        self.assertIn('address', judge(C._business_data_missing, self.site(''), self.GIVEN)[0].problem)
        broken = judge(C._business_data_missing, self.site(data.replace('"}', '",}')))
        self.assertEqual([f.file for f in broken], ['index.html:3'])
        not_judged(self, C._business_data_missing, self.site(''))

    def test_long_input_is_read_in_linear_time(self):
        import time
        start = time.monotonic()
        for text in ('<title>' * 60_000, '<script type="application/ld+json">' * 12_000, '<script ' * 50_000, 'data:a/a;' * 40_000):
            for check in (C._site_without_title, C._search_result_text, C._business_data_missing, C._page_code_heavy):
                judge(check, self.site(text), self.GIVEN)
        self.assertLess(time.monotonic() - start, 20)


class AGameHasNoCheckOfItsOwn(unittest.TestCase):
    """Why skill.game_2d gets none: a game build has no product review, so a check hung on the skill would never run."""

    def test_a_game_build_has_no_product_review(self):
        from omni_prod.behavior_acceptance import find_in_chain
        from omni_prod.investor_app import _verification_executor

        class Play:
            def __init__(self, inner):
                self._inner = inner
        with mock.patch.dict(os.environ, {'OMNI_SANDBOX_RUNNER_URL': 'http://127.0.0.1:1', 'OMNI_SANDBOX_SHARED_SECRET': 'x' * 40}):
            self.assertIsNotNone(find_in_chain(_verification_executor(object()), ProductReviewExecutor))
            self.assertIsNone(find_in_chain(_verification_executor(None, game_stage=Play), ProductReviewExecutor))


def script(js, body='<div id="b"></div>'):
    return page(body, js)


SAY = "function say(t) { const b = document.getElementById('b'); b.textContent = t; setTimeout(() => { b.hidden = true; }, 3000); }\ndocument.addEventListener('click', () => say('נשמר'));\n"
SERVER = ErrorResilience.SERVER


class OrdinaryProductsAreNotAccused(unittest.TestCase):
    """Good products on which an earlier version of these checks was wrong (the review of 2026-12-23), one line each. Every
    case is judged beside its broken twin, so a check that says nothing at all does not pass."""

    def test_the_messages(self):
        self.assertEqual(len(judge(C._message_never_returns, script(SAY))), 1)
        body = '<div id="b"></div><button onclick="document.getElementById(\'b\').hidden = false; say(\'נשמר\')">שמור</button>'
        good = {'shown by a loop over elements': script(SAY + "for (const el of document.querySelectorAll('.x')) el.hidden = false;"),
                'shown by an index': script(SAY + 'rows[0].hidden = false;'),
                'shown in an onclick': script(SAY, body),
                'its markup is written again': script(SAY + "main.innerHTML = '<div id=\"b\"></div>';"),
                'the page is left': script(SAY.replace('b.hidden = true;', "b.hidden = true; location.href = '/';")),
                'a fixed text, once': script(SAY.replace('b.textContent = t', "b.textContent = 'טוען'")),
                'shown in another module': {'index.html': '<div id="b"></div><script type="module" src="main.js"></script>', 'toast.js': SAY,
                                            'main.js': "document.getElementById('b').hidden = false; say('x');"}}
        for name, repository in good.items():
            with self.subTest(name):
                self.assertEqual(judge(C._message_never_returns, repository), [])
        for replaced in ("b.replaceWith(c);", "b.style['display'] = 'block';", "Object.assign(b.style, {display: 'block'});"):
            not_judged(self, C._message_never_returns, script(SAY + replaced))

    def test_a_message_that_is_meant_to_be_seen_once(self):
        alone = SAY.split('\n')[0] + '\n'
        for name, js in {'a greeting': alone + "say('ברוכים הבאים');",
                         'a greeting when the page is ready': alone + "addEventListener('DOMContentLoaded', () => { say('שלום'); });",
                         'a flash the server wrote after a full post': alone + "(() => { const f = document.body.dataset.flash; if (f) say(f); })();"}.items():
            with self.subTest(name):
                self.assertEqual(judge(C._message_never_returns, script(js)), [])
        for name, js in {'one answer': alone + "a.addEventListener('click', () => { a.disabled = true; say('נכון'); });",
                         'a listener that runs once': alone + "a.addEventListener('click', () => say('נכון'), {once: true});",
                         'jQuery prop': SAY + "$('#b').prop('hidden', false);", 'jQuery removeAttr': SAY + "$('#b').removeAttr('hidden');",
                         'jQuery css': SAY + "$('#b').css('display', 'block');", 'jQuery css of an object': SAY + "$('#b').css({display: 'block'});",
                         'a part the server sends': SAY + "async function f() { main.innerHTML = await (await fetch('/part')).text(); }"}.items():
            with self.subTest(name):
                not_judged(self, C._message_never_returns, script(js))
        again = alone + "a.addEventListener('click', () => { a.disabled = true; say('נשמר'); a.disabled = false; });"
        self.assertEqual(len(judge(C._message_never_returns, script(again))), 1)
        far = alone + "async function save() { say('נשמר'); }"
        self.assertEqual(len(judge(C._message_never_returns, script(far, '<div id="b"></div><button onclick="save()">שמור</button>'))), 1)

    def test_a_server_whose_methods_are_wrapped_from_outside(self):
        bare = SERVER.format(post='        self._body()')
        self.assertEqual(len(judge(C._request_can_drop, {'app.py': bare})), 1)
        mixin = 'class Safe:\n    def handle_one_request(self):\n        pass\n'
        tries = '        try:\n            self._body()\n        except %s:\n            self.send_error(500)'
        good = {'do_POST is wrapped': bare + 'H.do_POST = safe(H.do_POST)\n', 'wrapped in the class': bare + '    do_POST = safe(do_POST)\n',
                'a setattr loop': bare + 'for n in ("do_GET", "do_POST"):\n    setattr(H, n, safe(getattr(H, n)))\n',
                'a class decorator': bare.replace('class H(', '@safe\nclass H('),
                'a mixin': mixin + bare.replace('class H(', 'class H(Safe, '), 'a class above it': bare + mixin + 'class App(Safe, H):\n    pass\n',
                'a tuple of errors by name': 'ERRORS = (ValueError, KeyError)\n' + SERVER.format(post=tries % 'ERRORS'),
                'json of a constant': SERVER.format(post='        json.loads("{}")')}
        for name, source in good.items():
            with self.subTest(name):
                self.assertEqual(judge(C._request_can_drop, {'app.py': source}), [])

    def test_the_server(self):
        def server(post='        self._post()', extra='', name='do_POST'):
            return {'app.py': SERVER.format(post=post).replace('do_POST', name) + extra}
        for name in ('do_GET', 'do_POST', 'do_PUT', 'do_DELETE'):
            self.assertEqual(len(judge(C._request_can_drop, server('        self._body()', name=name))), 1, name)
        deep = server(extra='    def _post(self):\n        self._two()\n    def _two(self):\n        self._body()\n')
        self.assertEqual(len(judge(C._request_can_drop, deep)), 1)
        in_handler = '        try:\n            pass\n        except Exception:\n            self._body()'
        self.assertEqual(len(judge(C._request_can_drop, server(in_handler))), 1)
        self.assertEqual(len(judge(C._request_can_drop, server('        self._body()', '    do_GET = do_POST\n'))), 2)
        good = {'a decorated helper': server(extra='    @safe\n    def _post(self):\n        self._body()\n'),
                'a decorated method': {'app.py': server('        self._body()')['app.py'].replace('    def do_POST', '    @safe\n    def do_POST')},
                'a guard': server('        with self._guard():\n            self._body()'),
                'suppress': server('        with suppress(ValueError):\n            self._body()'),
                'execute of a game': server('        BOARD.execute("left")'),
                'the whole request is wrapped': server('        self._body()', '    def handle_one_request(self):\n        pass\n')}
        for name, repository in good.items():
            with self.subTest(name):
                self.assertEqual(judge(C._request_can_drop, repository), [])

    def test_a_password_field_that_is_not_a_sign_in(self):
        for label in ('סיסמת ה-Wi-Fi', 'API key', 'כניסה לרשת האורחים', 'התחברו לרשת האורחים', 'סיסמה להצפנת הקובץ'):
            for field in ('<input type="password">', '<input type="password" autocomplete="new-password">'):
                with self.subTest(label=label, field=field):
                    self.assertEqual(judge(C._excluded_sign_in_page, page(f'<form><label>{label} {field}</label></form>')), [])

    def test_an_old_sign_in_address_and_another_service_are_not_a_sign_in(self):
        for name, source in {'sent home': 'def do_GET(self):\n    if self.path == "/login":\n        self.send_response(302)\n        self.send_header("Location", "/")\n',
                             'refused': 'def do_GET(self):\n    if self.path in ("/login", "/admin"):\n        return self.send_error(404)\n',
                             'another service': 'def token():\n    return post(API + "/login", KEY) or post("/login", KEY)\n'}.items():
            with self.subTest(name):
                self.assertEqual(judge(C._excluded_sign_in_route, {'app.py': source}), [])
        for source in ('@app.post("/login")\ndef login():\n    session["u"] = 1\n    return redirect("/", 303)\n',
                       'def do_POST(self):\n    if self.path == "/login":\n        self.set_cookie()\n        self.send_response(303)\n'):
            self.assertEqual(len(judge(C._excluded_sign_in_route, {'app.py': source})), 1)

    def test_a_request_that_gives_the_owner_a_private_area_is_not_judged(self):
        for request in ('תורים למספרה. הלקוחות קובעים בלי התחברות, ובעל המספרה רואה את התורים באזור ניהול.',
                        'Customers book without login; the owner has a private dashboard.',
                        'אתר בלי התחברות, עם טופס יצירת קשר שהפניות ממנו נשמרות.',
                        'תורים בלי התחברות ללקוחות. המנהלת רואה את כל התורים עם קוד.', 'רשימת מלאי בלי הרשמה, רק אני נכנס, עם קוד אישי.',
                        'Orders without login. The back office opens with a PIN.',
                        'אתר בלי התחברות\n--- Approved project brief (binding; fingerprint 0123456789abcdef) ---\n'
                        'Sign-in: NONE. Do not add login, sessions, or accounts.\nFeatures: אזור ניהול עם סיסמה לבעלת העסק\n'):
            for check in (C._excluded_sign_in_page, C._excluded_sign_in_route):
                with self.subTest(request=request, check=check.__name__):
                    not_judged(self, check, {'app.py': 'R = "/login"\n', **page(RequestFidelity.FORM)}, request)

    def test_the_language_said_in_the_request_or_in_the_brief(self):
        english = page('<main><p>' + 'Small group classes with a certified trainer. ' * 8 + '</p></main>')
        for request in ('אתר בגרמנית לסוכנות נסיעות', 'אתר באיטלקית למסעדה', 'موقع باللغة العبرية لمحل', 'موقع باللغة الانجليزية لمكتب',
                        'أريد موقع بالعبري لعيادة', 'אתר לתיירים, בשפה שלהם', 'אתר אנגלי לסטודיו', 'אתר לסטודיו, לשוק האמריקאי',
                        'אתר לסטודיו ב-EN', 'אתר לסטודיו, הכול בלועזית', 'אתר לסטודיו עם כפתור EN/HE'):
            with self.subTest(request):
                not_judged(self, C._page_in_another_language, english, request)
        brief = NO_LOGIN + '\n--- Approved project brief (binding; fingerprint 0123456789abcdef) ---\nLanguage: %s; dates shown as DD/MM/YYYY.\n'
        for said in ('English', 'Hebrew (RTL) with an English switch'):
            not_judged(self, C._page_in_another_language, english, brief % said)
        self.assertEqual(len(judge(C._page_in_another_language, english, brief % 'Hebrew, right-to-left')), 1)
        sheet = page(f'<main><p>{WORDS[:150]}</p><pre>' + 'git commit --amend --no-edit\n' * 30 + '</pre><p>' + WORDS + '</p></main>')
        self.assertEqual(judge(C._page_in_another_language, sheet), [])
        records = page('<main><h1>חנות התקליטים של דנה ביפו</h1><p>תקליטים חדשים ומשומשים, משלוח לכל הארץ</p><ul>'
                       + '<li>The Velvet Underground and Nico, Kind of Blue, Blue Train</li>' * 12 + '</ul></main>')
        self.assertEqual(judge(C._page_in_another_language, records), [])
        half = page('<main><p>' + WORDS[:160] + ' ' + 'Reformer Cadillac Barrel ' * 9 + '</p></main>')
        self.assertEqual(judge(C._page_in_another_language, half), [])

    def test_the_review_judges_the_approved_request_and_not_the_summary_of_the_spec(self):
        review = ProductReviewExecutor(_Sandbox(), request_text=NO_LOGIN)
        review.skill_checks = 'repair'
        self.assertEqual(review._context(_Arch().create_spec(APP))['approved_request'], NO_LOGIN)

    def test_long_input_is_read_in_linear_time(self):
        import time
        started = time.monotonic()
        judge(C._message_never_returns, script("const d = '" + 'ab12' * 20000 + "';\n" + SAY))
        calls = ''.join(f'def f{i}():\n' + f'    f{i + 1}()\n' * 60 for i in range(5)) + 'def f5():\n    pass\n'
        judge(C._request_can_drop, {'app.py': calls + SERVER.format(post='        f0()')})
        self.assertLess(time.monotonic() - started, 5)              # 80,000 characters took over 100 s before

    def test_a_long_list_of_findings_is_cut_and_counted(self):
        names = [f'do_{n}' for n in ('GET', 'POST', 'PUT', 'PATCH', 'DELETE')]
        methods = ''.join(f'    def {n}(self):\n        json.loads(self.rfile.read(9))\n' for n in names)
        source = 'import json\nfrom http.server import BaseHTTPRequestHandler\n' + ''.join(
            f'class H{i}(BaseHTTPRequestHandler):\n{methods}' for i in range(2))
        with repairing('_request_can_drop'):
            found, records = C.run(replace(SKILLS['skill.error_resilience'], owner_checks=(C._request_can_drop,)), {'app.py': source},
                                   {'skill_checks': 'repair'})
        self.assertEqual((len(found), records[0]['findings'], records[0]['blocking']), (6, 10, 6))


class TheRecord(unittest.TestCase):
    def run_skill(self, repository, *checks, mode='repair'):
        skill = replace(SKILLS['skill.ui_states'], owner_checks=checks)
        with mock.patch.object(R, 'WEB_SKILLS', (skill,)):
            evidence = []
            found = R.static_findings(repository, {'request': NO_LOGIN, 'skill_checks': mode}, evidence=evidence)
        return found, evidence

    def test_what_was_not_judged_is_not_a_pass(self):
        _, evidence = self.run_skill({'index.html': '<p>שלום</p>'}, *C.UI_STATES)
        self.assertEqual(evidence[0]['status'], 'NO_STATIC_CHECKS')
        self.assertEqual({r['status'] for r in evidence[0]['checks']}, {C.NOT_JUDGED})
        self.assertTrue(all(r['reason'] for r in evidence[0]['checks']))
        effect = skill_effects([{'skill_execution': evidence, 'findings': []}], [{'key': 'skill.ui_states'}])
        self.assertEqual(effect, {'skill.ui_states': GUIDANCE_ONLY})

    def test_a_crash_is_said_and_does_not_end_the_build(self):
        def _message_never_returns(repository, context):
            raise RuntimeError('boom')
        with self.assertLogs('omni_prod.skill_checks', 'ERROR'):
            found, evidence = self.run_skill(fixture_repository(), _message_never_returns)
        self.assertEqual((found, evidence[0]['status']), ([], 'NO_STATIC_CHECKS'))
        self.assertEqual((evidence[0]['checks'][0]['status'], evidence[0]['checks'][0]['reason']), (C.NOT_RUN, 'RuntimeError: boom'))

    def test_report_never_blocks_and_repair_blocks_only_what_is_declared(self):
        bug = fixture_repository(feedback_bug=True)
        with repairing('_message_never_returns'):
            found, _ = self.run_skill(bug, *C.UI_STATES, mode='report')
        self.assertEqual({f.severity for f in found}, {'advisory'})
        found, _ = self.run_skill(bug, *C.UI_STATES)
        self.assertEqual({f.severity for f in found}, {'advisory'})           # as declared today, `repair` acts as `report`
        with repairing('_message_never_returns'):
            found, evidence = self.run_skill(bug, *C.UI_STATES)
        self.assertEqual({f.probe for f in found if f.severity == 'blocking'}, {'_message_never_returns'})
        self.assertTrue({'_second_send_open', '_data_states_missing'} <= {f.probe for f in found})
        self.assertEqual(evidence[0]['status'], 'STATIC_CHECKS_COMPLETED')

    def test_the_anchor_follows_the_code_at_the_finding(self):
        bug = fixture_repository(feedback_bug=True)
        one = self.run_skill(bug, C._message_never_returns)[0][0].anchor
        far = self.run_skill({'app.py': bug['app.py'] + '\n# far away\n'}, C._message_never_returns)[0][0].anchor
        near = self.run_skill({'app.py': bug['app.py'].replace('3000', '4000')}, C._message_never_returns)[0][0].anchor
        self.assertEqual(one, far)
        self.assertNotEqual(one, near)


def engine(first, repaired, *, value, account=OWNER, prompt=APP):
    rep = _Files(repaired)
    e = AutonomousProductEngine(architect=_Arch(), generator=_Files(first), repairer=rep,
                                executor=ProductReviewExecutor(_Sandbox()), max_repair_rounds=2)
    install_review_request(e, prompt)
    with mock.patch.dict(os.environ, {'OMNI_SKILL_CHECKS': value}):
        installed = C.install(e, account)
    return e, rep, installed


class TheBuild(unittest.TestCase):
    """The real engine and the real review: a finding reaches the repair with its file and line."""

    @staticmethod
    def with_banner(first):
        script = ("function say(t) { const b = document.getElementById('banner'); " + first + " b.textContent = t; "
                  "setTimeout(() => { b.style.display = 'none'; }, 3000); }\ndocument.addEventListener('click', () => say('נשמר'));\n")
        return changed("loadShifts();\n</script>", "loadShifts();\n" + script + "</script>")

    def failures(self, rep):
        return [f for r in rep.failures for f in r if 'skill.' in f['message']]

    def test_in_repair_the_finding_goes_to_the_repair_and_the_next_round_clears_it(self):
        broken, good = self.with_banner(''), self.with_banner("b.style.display = '';")
        e, rep, installed = engine(broken, good, value='repair')
        self.assertEqual(installed, 'repair')
        with repairing('_message_never_returns'):
            result = e.build(APP)
        self.assertEqual((result.status, result.repair_rounds), ('ready', 1))
        sent = json.dumps(self.failures(rep), ensure_ascii=False)
        self.assertIn('skill.ui_states', sent)
        path = next(p for p, t in broken.items() if "b.style.display = 'none'" in t)
        line = broken[path][:broken[path].index("b.style.display = 'none'")].count('\n') + 1
        self.assertIn(f'file: {path}:{line}', sent)
        effects = skill_effects(e.executor.reviews, [{'key': k} for k in SKILLS])
        # `_second_send_open` is report-only and still open, so the skill is not called cleared
        self.assertEqual(effects['skill.ui_states'], FINDING_OPEN)
        self.assertEqual(effects['skill.error_resilience'], CHECKS_RAN_CLEAN)
        by_round = [{f['probe'] for f in r['findings'] if f['skill'] == 'skill.ui_states'} for r in e.executor.reviews]
        self.assertEqual(by_round, [{'_message_never_returns', '_second_send_open'}, {'_second_send_open'}])

    def test_as_declared_today_no_check_asks_for_a_repair(self):
        e, rep, _ = engine(self.with_banner(''), app(), value='repair')
        self.assertEqual((e.build(APP).repair_rounds, self.failures(rep)), (0, []))

    def test_in_report_no_repair_is_asked_for(self):
        e, rep, _ = engine(self.with_banner(''), app(), value='report')
        with repairing('_message_never_returns'):
            result = e.build(APP)
        self.assertEqual((result.status, result.repair_rounds, self.failures(rep)), ('ready', 0, []))
        self.assertIn('_message_never_returns', {f['probe'] for f in e.executor.reviews[0]['findings']})

    def test_another_account_is_judged_as_if_the_flag_were_off(self):
        rounds = []
        for value, account in (('off', OWNER), ('repair', OTHER), ('repair', None)):
            e, _, installed = engine(self.with_banner(''), app(), value=value, account=account)
            self.assertEqual((installed, e.build(APP).repair_rounds), ('off', 0))
            rounds.append(json.dumps(e.executor.reviews, default=str, sort_keys=True))
        self.assertEqual(len(set(rounds)), 1)

    def test_a_finding_the_app_gate_reports_is_not_reported_twice(self):
        from omni_prod import app_states
        silent = changed("  } catch (err) {\n    console.error(err);\n    show('error');\n  }\n", "  } finally {}\n")
        for gate, value, status in (('block', 'repair', C.REPORTED_BY_GATE), ('warn', 'report', C.REPORTED_BY_GATE),
                                    ('warn', 'repair', C.REPORTED_BY_GATE), ('off', 'report', 'FINDINGS')):
            with self.subTest(gate=gate, value=value):
                e, rep, _ = engine(silent, app(), value=value)
                with mock.patch.dict(os.environ, {'OMNI_GATE_APP_STATES': gate}):
                    app_states.install(e, prompt=APP)
                e.build(APP)
                review = next(x for x in (e.executor, getattr(e.executor, '_inner', None)) if isinstance(x, ProductReviewExecutor))
                record = next(c for r in review.reviews[0]['skill_execution'] for c in r['checks']
                              if c['probe'] == '_failed_request_silent')
                self.assertEqual(record['status'], status)
                told = [f for f in (rep.failures or [[]])[0] if 'APP_FETCH_UNHANDLED' in f['message'] + f['acceptance_id']]
                self.assertEqual(len(told), 1 if gate == 'block' else 0)      # the gate asks once, the review never

    def test_an_engine_without_a_review_is_said(self):
        e = AutonomousProductEngine(architect=_Arch(), generator=_Files({}), repairer=_Files({}), executor=_Sandbox())
        with mock.patch.dict(os.environ, {'OMNI_SKILL_CHECKS': 'repair'}), self.assertLogs('omni_prod.skill_checks', 'WARNING'):
            self.assertEqual(C.install(e, OWNER), 'not_installed')


class TheWorker(unittest.TestCase):
    def evidence(self, value, account):
        from tests.test_m3_preview_logic import BuildHarness
        from tests.test_skills_runtime_and_review import _Inner, _spec
        h = BuildHarness(verified=False)
        h.jobs.request.update(prompt=NO_LOGIN, user_id=account)
        review = h.engine.executor = ProductReviewExecutor(_Inner(), max_reviews=6)

        def build(_prompt):
            review.execute(repository=fixture_repository(feedback_bug=True), spec=_spec())
            return h.result
        h.engine.build.side_effect = build
        with mock.patch.dict(os.environ):
            os.environ.pop('OMNI_SKILL_CHECKS', None)
            if value:
                os.environ['OMNI_SKILL_CHECKS'] = value
            h.run()
        return h.final['evidence_json']

    def test_the_job_turns_it_on_for_the_owner_only(self):
        on = {s['key'] for s in self.evidence('repair', OWNER)['skills_applied']}
        off = {s['key'] for s in self.evidence(None, OWNER)['skills_applied']}
        # this product has no SELECT and is not a website, so two skills have nothing to judge and are not called applied
        self.assertEqual(on - off, set(SKILLS) - {'skill.performance_basics', 'skill.landing_conversion'})
        self.assertEqual({s['key'] for s in self.evidence('repair', OTHER)['skills_applied']}, off)

    def test_it_is_installed_before_the_build(self):
        src = worker_build_source()
        self.assertLess(src.index('install_skill_checks(engine'), src.index('engine.build(build_prompt)'))
        self.assertGreater(src.index('install_skill_checks(engine'), src.index('install_review_request(engine, prompt)'))


class OnTheRealFixtures(unittest.TestCase):
    """The count of false alarms per check. A finding below was read in the code of its product: `true` ones are real by the
    text of the skill. A check with a false alarm is report-only."""

    TRUE = {
        '_message_never_returns': {'browser_fixture BUG'},
        '_second_send_open': {'browser_fixture good', 'browser_fixture persistent', 'browser_fixture named', 'browser_fixture BUG',
                              'app_states good'},
        '_failed_request_silent': {'unit/secrets_api_keys/fixtures/ok/ok1.html', 'unit/secrets_bearer/fixtures/broken/broken1.html',
                                   'unit/secrets_bearer/fixtures/ok/ok1.html', 'browser_fixture good', 'browser_fixture persistent',
                                   'browser_fixture named', 'browser_fixture BUG', 'consistency good'},
        '_request_can_drop': {'browser_fixture good', 'browser_fixture persistent', 'browser_fixture named', 'browser_fixture BUG',
                              't8 bookings', 'behaviour app'},
        # '148AI ui' has a sign-up form and is not found: its only sign is new-password, which a Wi-Fi or an encryption page has too
        '_excluded_sign_in_page': {'unit/secrets_assignment/fixtures/ok/ok2.html', '148AI console'},
        '_server_error_exposed': set(), '_excluded_sign_in_route': set(), '_page_in_another_language': set(),
        '_excluded_integration_on_page': set(),
        # one product of the corpus has a SELECT: the platform's own code is the larger sample (test_the_platforms_own_queries)
        '_query_per_row': set(), '_page_code_heavy': set(), '_site_without_title': set(), '_business_data_missing': set(),
        # each has no meta description
        '_search_result_text': {'rtl_verify/hebrew_components.html', 'distinctness/good/yoga-studio.html',
                                'unit/design_minimum/fixtures/broken/icons_only.html', 'unit/design_minimum/fixtures/broken/law_bare.html'},
    }

    @classmethod
    def setUpClass(cls):
        cls.measured = corpus.measure()

    def test_no_check_crashes(self):
        self.assertEqual({n: r['crashed'] for n, r in self.measured.items() if r['crashed']}, {})
        self.assertEqual(set(self.measured), set(M.SKILL_CHECK_PROBES))

    def test_a_check_that_repairs_has_no_finding_that_was_not_read_and_found_true(self):
        for name, true in self.TRUE.items():
            with self.subTest(name):
                self.assertGreater(self.measured[name]['judged'], 0)
                self.assertEqual(set(self.measured[name]['findings']), true)
        self.assertTrue({n for n, d in M.SKILL_CHECK_PROBES.items() if d['repairs']} <= set(self.TRUE))

    def test_the_checks_with_false_alarms_are_report_only(self):
        self.assertIn('148AI console', self.measured['_failed_answer_shown']['findings'])     # explain(e) is a sentence
        self.assertIn('148AI console', self.measured['_data_states_missing']['findings'])     # its states have no marker
        for name in ('_failed_answer_shown', '_data_states_missing'):
            self.assertIs(M.SKILL_CHECK_PROBES[name]['repairs'], False)

    def test_with_the_flag_off_every_product_is_judged_as_without_the_checks(self):
        stripped = tuple(replace(s, owner_checks=()) for s in R.WEB_SKILLS)
        for name, repository in corpus.products().items():
            context, now, before = {'request': corpus.request_for(repository)}, [], []
            found = [f.to_dict() for f in R.static_findings(repository, dict(context), evidence=now)]
            with mock.patch.object(R, 'WEB_SKILLS', stripped):
                old = [f.to_dict() for f in R.static_findings(repository, dict(context), evidence=before)]
            self.assertEqual((found, now), (old, before), name)


if __name__ == '__main__':
    unittest.main()
