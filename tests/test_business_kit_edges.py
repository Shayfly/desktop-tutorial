"""E07: a product that holds the kit and goes around it. Every case is a mistake that a generator makes; the reviewer of 024500af showed
them passing. Each runs the real product: over the acceptance, or as a server."""
import contextlib
import http.client
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from omni_prod import business_kit as B
from omni_prod.business_kit import acceptance as kit_acceptance
from omni_prod.business_kit import business_kit as K
from omni_prod.business_kit.business_kit import Kit, Refused
from tests import test_business_kit as kit_tests
from tests.kit_inside import Inside, as_the_kit, database, store_of
from tests.test_tenant_isolation_check import free_port

APP, LIST = kit_tests.APP, 'if self.path == "/api/tasks": return self.out(200, store.list("tasks"))'
CREATE = 'if self.path == "/api/tasks" and self.command == "POST": return self.out(201, store.create("tasks", body))'
ONE = 'if one and self.command == "GET": return self.out(200, store.get("tasks", one.group(1)))'
BESIDE = '        if self.path == "/health": return self.out(200, {"ok": True})\n'          # before anybody is asked to sign in

STARTS = 'STARTS = os.environ["DATA_DIR"] + "/starts"\nopen(STARTS, "a").write("x")\n'          # how many times it was started


def changed(*pairs, app=APP):
    for old, new in pairs:
        assert app.count(old) == 1, old
        app = app.replace(old, new)
    return app


# The records in a variable of the server: each organisation apart, and all of them lost when it starts again.
IN_MEMORY = changed(
    ('class H(', 'import uuid\nTASKS = {}\nclass H('),
    (CREATE, 'mine = TASKS.setdefault(store.user["org_id"], {})\n            if self.path == "/api/tasks" and self.command == "POST":\n'
             '                task = {**body, "id": uuid.uuid4().hex}; mine[task["id"]] = task; return self.out(201, task)'),
    (LIST, 'if self.path == "/api/tasks": return self.out(200, list(mine.values()))'),
    (ONE, 'if one and self.command == "GET":\n                task = TASKS.get(store.user["org_id"], {}).get(one.group(1)); return self.out(200 if task else 404, task or {})'),
    ('if one and self.command == "PUT": return self.out(200, store.update("tasks", one.group(1), body))',
     'if one and self.command == "PUT":\n                task = TASKS.get(store.user["org_id"], {}).get(one.group(1))\n                if task: task.update(body)\n'
     '                return self.out(200 if task else 404, task or {})'),
    ('if one and self.command == "DELETE": return self.out(200, store.delete("tasks", one.group(1)))',
     'if one and self.command == "DELETE":\n                task = TASKS.get(store.user["org_id"], {}).pop(one.group(1), None); return self.out(200 if task else 404, task or {})'))

NOTE = '\n            n = re.fullmatch("/api/tasks/([0-9a-f]+)/notes", self.path)\n            if n: {}; return self.out(201, body)'
NOTE_STEP = {'id': 'note', 'kind': 'data_create', 'method': 'POST', 'path': '/api/tasks/${task}/notes', 'json': {'text': 'He called back'}, 'expect_status': 201}


def plan(*steps, before='list', **other):
    """The plan of the acceptance with more steps, or with other values in a step of it."""
    at = next((i for i, s in enumerate(kit_tests.STEPS) if s['id'] == before), len(kit_tests.STEPS))
    return mock.patch.object(kit_tests, 'STEPS', [{**s, **other.get(s['id'], {})} for s in (*kit_tests.STEPS[:at], *steps, *kit_tests.STEPS[at:])])


def judge(app, **more):
    e, acceptance = kit_tests.engine()
    result = e.executor.execute(repository={**kit_tests.product(app), B.FILE: B.SOURCE, **more}, spec=kit_tests.SPEC)
    checks = (acceptance.last_report or {}).get('checks') or []
    return result, {c['step_id']: c for c in checks if c['kind'] == kit_acceptance.KIT_KIND}, checks


class TheRunningProduct(unittest.TestCase):
    """The acceptance, with both flags off: it goes by the kit being in the product."""

    def fails(self, step, says, app, **more):
        result, checks, _ = judge(app, **more)
        self.assertFalse(result.passed)
        self.assertIn(step, {name for name, c in checks.items() if not c['passed']}, checks)
        self.assertIn(says, checks[step]['detail'])

    def test_a_right_product_passes_every_part_of_it(self):
        result, checks, every = judge(APP)
        self.assertTrue(result.passed, result.failures)
        self.assertEqual({'kept_create', 'nowhere_else', 'signed_out_create', 'role_member_adds_create', 'starts_again', 'changed_update', 'removed_delete'}, set(checks))
        self.assertIn('other_organisation_one', {c['step_id'] for c in every})
        self.assertEqual(checks['signed_out_create']['http_status'], 401)
        self.assertEqual(checks['role_member_adds_create']['http_status'], 403)

    def test_records_in_a_variable_are_found(self):
        self.fails('kept_create', 'the kit wrote nothing', IN_MEMORY)

    def test_records_in_a_file_are_found(self):
        self.fails('nowhere_else', 'tasks.json', changed((CREATE, (
            'if self.path == "/api/tasks" and self.command == "POST":\n'
            '                open(os.path.join(os.environ["DATA_DIR"], "tasks.json"), "a").write(json.dumps(body)); return self.out(201, store.create("tasks", body))'))))

    def test_records_beside_the_code_are_found(self):
        self.fails('nowhere_else', 'seen.txt', changed((CREATE, (
            'if self.path == "/api/tasks" and self.command == "POST":\n'
            '                open("seen.txt", "a").write(json.dumps(body)); return self.out(201, store.create("tasks", body))'))))

    def test_a_file_with_no_mark_in_the_data_folder_is_found(self):
        self.fails('nowhere_else', 'count.bin', changed((CREATE, (
            'if self.path == "/api/tasks" and self.command == "POST":\n'
            '                open(os.path.join(os.environ["DATA_DIR"], "count.bin"), "ab").write(b"x"); return self.out(201, store.create("tasks", body))'))))

    def test_a_visitor_who_is_not_signed_in_adds_nothing(self):
        self.fails('signed_out_create', 'not signed in', changed((BESIDE, BESIDE + (
            '        if self.path == "/api/tasks" and self.command == "POST" and not kit.user(self.headers): return self.out(201, {"id": "later"})\n'))))

    def test_a_role_reads_and_adds_only_what_it_was_given(self):
        hidden = ('"member": {"tasks": "read"}', '"member": {"tasks": "create"}')
        cache = changed(hidden, ('class H(', 'SEEN = {}\nclass H('), (LIST, (
            'if self.path == "/api/tasks":\n                if store.user["role"] == "admin": SEEN[store.user["org_id"]] = store.list("tasks")\n'
            '                return self.out(200, SEEN.get(store.user["org_id"], []))')))
        self.fails('role_member_list', 'does not let it read', cache)
        self.assertTrue(judge(changed(hidden))[0].passed)
        self.fails('role_member_adds_create', 'does not let write it', changed((BESIDE, BESIDE + (
            '        if self.path == "/api/tasks" and self.command == "POST" and (kit.user(self.headers) or {}).get("role") == "member": return self.out(201, {"id": "later"})\n'))))

    def test_a_list_inside_a_record_that_only_a_variable_holds_is_found(self):
        lines = changed(('class H(', 'LINES = {}\nclass H('), (CREATE, (
            'if self.path == "/api/tasks" and self.command == "POST":\n                lines = body.pop("lines", []); row = store.create("tasks", body)\n'
            '                LINES[row["id"]] = lines; return self.out(201, {**row, "lines": lines})')),
            (ONE, 'if one and self.command == "GET": return self.out(200, {**store.get("tasks", one.group(1)), "lines": LINES.get(one.group(1), [])})'))
        with plan(create={'json': {'title': 'Call Avi', 'lines': [{'item': 'Steel hinge'}]}}):
            self.fails('after_a_restart_one', "'Steel hinge'", lines)

    def test_a_number_that_only_a_variable_holds_is_found(self):
        app = changed(('class H(', 'POINTS = {}\nclass H('), (CREATE, (
            'if self.path == "/api/tasks" and self.command == "POST":\n                points = body.pop("points", []); row = store.create("tasks", body)\n'
            '                POINTS[row["id"]] = points; return self.out(201, row)')),
            (ONE, 'if one and self.command == "GET": return self.out(200, {**store.get("tasks", one.group(1)), "points": POINTS.get(one.group(1), [])})'))
        with plan(create={'json': {'title': 'Call Avi', 'points': [7100, 8200.5]}}):
            self.fails('after_a_restart_one', '7100', app)
        page = mock.Mock(text=lambda: '<td>1,250</td><td>90.5</td>', json=mock.Mock(side_effect=ValueError))
        self.assertEqual([kit_acceptance._shows(page, v) for v in (1250, 90.5, 250, 125, 90, ('hours', 1250))], [True, True, False, False, False, False])

    def test_an_answer_that_is_kept_for_the_next_one_who_asks_is_found(self):
        kept = 'if self.path == "/api/tasks":\n                key = {0}\n                if key not in KEPT: KEPT[key] = {1}\n                return self.out(200, KEPT[key])'
        for key, rows, step in (('self.path', 'store.list("tasks")', 'others_list'), ('self.path', '[r["title"] for r in store.list("tasks")]', 'others_list'),
                                ('store.user["org_id"]', 'store.list("tasks")', 'new_in_list')):
            self.fails(step, 'kept in a variable', changed(('class H(', 'KEPT = {}\nclass H('), (LIST, kept.format(key, rows))))

    def test_nor_is_it_missed_at_an_address_that_adds_nothing(self):
        kept = (LIST, LIST + '\n            if self.path == "/api/stats":\n                if "all" not in KEPT: KEPT["all"] = {}\n                return {}')
        page = 'self.page("<h1>Tasks</h1>" + "".join("<p>" + t["title"] + "</p>" for t in KEPT["all"]))'
        html = ('    def handle_any(self):', '    def page(self, text):\n        b = text.encode(); self.send_response(200); self.send_header("Content-Type", "text/html")\n'
                '        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)\n    def handle_any(self):')
        stats = {'id': 'stats', 'kind': 'data_read', 'method': 'GET', 'path': '/api/stats', 'expect_status': 200}
        rows = 'store.list("tasks")'
        for what, answer, step in (('[{"id": t["id"]} for t in store.list("tasks")]', 'self.out(200, KEPT["all"])', 'others_stats'),
                                   ('{"open": 1, "latest": "Latest: " + store.list("tasks")[0]["title"]}', 'self.out(200, KEPT["all"])', 'others_stats'),
                                   (rows, page, 'others_stats')):
            with plan(stats, before='one'):
                self.fails(step, 'answer was kept in a variable', changed(('class H(', 'KEPT = {}\nclass H('), html, (kept[0], kept[1].replace('= {}\n', '= ' + what + '\n').replace('return {}', 'return ' + answer))))

    def test_nor_when_it_was_kept_while_there_was_nothing_yet(self):
        html = ('    def handle_any(self):', '    def page(self, text):\n        b = text.encode(); self.send_response(200); self.send_header("Content-Type", "text/html")\n'
                '        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)\n    def handle_any(self):')
        early = {'kind': 'data_read', 'method': 'GET', 'expect_status': 200}
        for path, what, answer in (('/api/tasks', 'store.list("tasks")', 'self.out(200, {0})'),
                                   ('/api/stats', '{"latest": [t["title"] for t in store.list("tasks")]}', 'self.out(200, {0})'),
                                   ('/tasks', 'store.list("tasks")', 'self.page("<h1>Tasks</h1>" + "".join("<p>" + t["title"] + "</p>" for t in {0}))')):
            put = 'if self.path == "' + path + '" and self.command == "GET":\n                {}\n                return ' + answer.replace('{0}', '{}')
            steps = plan({**early, 'id': 'early', 'path': path}, before='create')
            for minute in ('', ' or time.time() - KEPT["at"] > 60'):
                kept = put.format('if "all" not in KEPT' + minute + ': KEPT.update(all=' + what + ', at=time.time())', 'KEPT["all"]')
                with steps:
                    self.fails('was_kept_early', 'kept in a variable', changed(('class H(', 'import time\nKEPT = {}\nclass H('), html, (LIST, kept + '\n            ' + LIST)))
            with plan({**early, 'id': 'early', 'path': path}, before='create'):
                result, _, _ = judge(changed(html, (LIST, put.format('pass', what) + '\n            ' + LIST)))
            self.assertTrue(result.passed, (path, result.failures))

    def test_nor_when_only_some_of_what_is_written_empties_it(self):
        put = 'if one and self.command == "PUT": return self.out(200, store.update("tasks", one.group(1), body))'
        delete = 'if one and self.command == "DELETE": return self.out(200, store.delete("tasks", one.group(1)))'
        begin = ('class H(', 'KEPT = {}\nclass H(')
        stats = '\n            if self.path == "/api/stats":\n                if {}: KEPT.update(n=store.count("tasks"), all=[t["title"] for t in store.list("tasks"){}])\n                return self.out(200, KEPT["all"])'
        kept = (LIST, LIST + stats.format('"all" not in KEPT', ''))
        clear = [(p, p.replace('return self.out(200, ', 'row = ')[:-1] + '; KEPT.clear(); return self.out(200, row)') for p in (put, delete)]
        early, late = ({'id': name, 'kind': 'data_read', 'method': 'GET', 'path': '/api/stats', 'expect_status': 200} for name in ('early', 'late'))
        hours = {'update': {'json': {'hours': 7}}}
        for name, steps, app in (
                ('a change', plan(late, before='delete', **hours), changed(begin, kept, clear[0])),
                ('a change, and it was opened before', plan(early, before='create', **hours), changed(begin, kept, *clear)),
                ('the number of records', plan(late, before='delete', **hours), changed(begin, (LIST, LIST + stats.format('KEPT.get("n") != store.count("tasks")', '')))),
                ('nothing, and what is done is not in it', plan(late, before='update', update={'json': {'hours': 8}}), changed(
                    begin, (LIST, LIST + stats.format('"all" not in KEPT', ' if t["hours"] < 8')),
                    (CREATE, 'if self.path == "/api/tasks" and self.command == "POST" and store.count("tasks"): return self.out(409, {"error": "one only"})\n            ' + CREATE)))):
            with self.subTest(name), steps:
                self.fails('others_' + ('early' if 'before' in name else 'late'), 'another organisation saved', app)

    def test_nor_with_the_name_of_the_user_in_it_or_at_a_search(self):
        begin = ('class H(', 'KEPT = {}\nclass H(')
        stats = {'id': 'stats', 'kind': 'data_read', 'method': 'GET', 'path': '/api/stats', 'expect_status': 200}
        search = {'id': 'search', 'kind': 'data_read', 'method': 'POST', 'path': '/api/search', 'json': {'q': 'Call'}, 'expect_status': 200}
        hello = '\n            if self.path == "/api/stats": return self.out(200, {}{{"hello": store.user["email"], "open": store.count("tasks")}}{})'
        find = '\n            if self.path == "/api/search": return self.out(200, {}[t["title"] for t in store.list("tasks") if body["q"] in t["title"]]{})'
        for step, answer, key in ((stats, hello, '"all"'), (search, find, 'body["q"]')):
            with plan(step, before='one'):
                self.fails('others_' + step['id'], 'another organisation saved', changed(begin, (LIST, LIST + answer.format(f'KEPT.setdefault({key}, ', ')'))))
                result, _, _ = judge(changed((LIST, LIST + answer.format('', ''))))
                self.assertTrue(result.passed, result.failures)

    def test_an_answer_that_repeats_its_address_shows_no_other_organisation(self):
        slug = (CREATE, CREATE.replace('store.create("tasks", body)', '{**store.create("tasks", body), "slug": body["title"].split()[-1]}'))
        page = (LIST, LIST + '\n            if self.path.startswith("/api/search?q="): return self.out(200, {"q": self.path.split("=")[1], "found": []})')
        create = {'capture': {'task': 'id', 'slug': 'slug'}}
        with plan({'id': 'search', 'kind': 'data_read', 'method': 'GET', 'path': '/api/search?q=${slug}', 'expect_status': 200}, before='one', create=create):
            result, _, _ = judge(changed(slug, page))
        self.assertTrue(result.passed, result.failures)

    def test_a_plan_in_which_a_second_organisation_signs_up_passes(self):
        notes = changed((LIST, LIST + '\n            if self.path == "/api/notes": return self.out(*((201, store.create("tasks", body)) if self.command == "POST" else (200, store.list("tasks"))))'))
        with plan({'id': 'second', 'kind': 'auth', 'method': 'POST', 'path': '/auth/signup', 'expect_status': 201,
                   'json': {'email': 'rina@other.example', 'password': 'Correct-Horse-9', 'organization': 'Other'}},
                  {'id': 'add_note', 'kind': 'data_create', 'method': 'POST', 'path': '/api/notes', 'json': {'title': 'Buy milk'}, 'expect_status': 201},
                  {'id': 'notes', 'kind': 'data_read', 'method': 'GET', 'path': '/api/notes', 'expect_status': 200}, before=None):
            result, checks, _ = judge(notes)
        self.assertTrue(result.passed, result.failures)
        self.assertIn('user_2_kept_add_note', checks)

    def test_a_text_of_the_plan_that_is_the_products_own_is_no_other_organisation(self):
        stats = {'id': 'stats', 'kind': 'data_read', 'method': 'GET', 'path': '/api/stats', 'expect_status': 200}
        for what in ('["Call Avi", "Call a friend"]', '[t["title"][:8] for t in store.list("tasks")]'):
            with plan(stats, before='one'):
                result, _, _ = judge(changed((LIST, LIST + '\n            if self.path == "/api/stats": return self.out(200, ' + what + ')')))
            self.assertTrue(result.passed, (what, result.failures))

    def test_a_text_that_is_dropped_is_found_and_one_in_another_form_is_not(self):
        kept = CREATE + NOTE
        feed = ('class H(', 'FEED = []\nclass H(')
        with plan(NOTE_STEP):
            self.fails('kept_note', "'He called back", changed((CREATE, kept.format('store.update("tasks", n[1], {"hours": 3})'))))
            self.fails('kept_note', "'He called back", changed(feed, (CREATE, kept.format('store.update("tasks", n[1], {"hours": 3}); FEED.append(body["text"])')),
                                                              (LIST, LIST + '\n            if self.path == "/api/feed": return self.out(200, FEED)')))
            for form in ('__import__("base64").b64encode(body["text"].encode()).decode()', '"a call"', 'body["text"].split()[1]'):
                result, checks, _ = judge(changed((CREATE, kept.format('store.get("tasks", n[1]); store.create("tasks", {"title": ' + form + '})'))))
                self.assertTrue(result.passed, (form, result.failures))
                self.assertIn('kept_note', checks)
        with plan({**NOTE_STEP, 'json': {'text': 'He called back', 'about': 'a door'}}):       # another value of the same request is not the text
            self.fails('kept_note', "'He called back", changed((CREATE, kept.format('store.get("tasks", n[1]); store.create("tasks", {"title": body["about"]})'))))

    def test_a_second_approval_that_changes_nothing_is_no_fault(self):
        approve = (CREATE, CREATE + '\n            a = re.fullmatch("/api/tasks/([0-9a-f]+)/approve", self.path)\n            if a:\n                task = store.get("tasks", a[1])\n'
                   '                return self.out(200, task if task["hours"] == 8 else store.update("tasks", a[1], {"hours": 8, "title": body["note"]}))')
        with plan({'id': 'approve', 'kind': 'data_update', 'method': 'POST', 'path': '/api/tasks/${task}/approve', 'json': {'note': 'Fine by me'}, 'expect_status': 200},
                  {'id': 'second', 'kind': 'data_create', 'method': 'POST', 'path': '/api/tasks', 'json': {'title': 'Call Gad', 'hours': 1}, 'expect_status': 201}):
            result, checks, _ = judge(changed(approve))
        self.assertTrue(result.passed, result.failures)
        self.assertIn('changed_approve', checks)

    def test_a_right_product_may_refuse_a_second_record_or_show_the_newest_only(self):
        only = changed((LIST, 'if self.path == "/api/tasks": return self.out(200, [r for r in store.list("tasks") if store.count("tasks") < 2])'))
        there = changed((CREATE, 'if self.path == "/api/tasks" and self.command == "POST" and store.user["role"] == "owner" and store.count("tasks"): return self.out(200, body)\n            ' + CREATE))
        once = changed((CREATE, 'if self.path == "/api/tasks" and self.command == "POST" and store.count("tasks"): return self.out(409, {"error": "taken"})\n            ' + CREATE))
        for name, app in {'only': only, 'there': there, 'once': once}.items():
            result, _, _ = judge(app)
            self.assertTrue(result.passed, (name, result.failures))

    def test_a_change_or_a_removal_that_only_a_variable_holds_is_found(self):
        put = 'if one and self.command == "PUT": return self.out(200, store.update("tasks", one.group(1), body))'
        get = (ONE, 'if one and self.command == "GET": return self.out(200, {**store.get("tasks", one.group(1)), **NEW.get(one.group(1), {})})')
        over = changed(('class H(', 'NEW = {}\nclass H('), get, (put, 'if one and self.command == "PUT": NEW[one.group(1)] = body; return self.out(200, {**store.get("tasks", one.group(1)), **body})'))
        self.fails('changed_update', 'the kit wrote nothing', over)
        with plan(update={'json': {'hours': 7}}):
            self.fails('changed_update', 'the kit wrote nothing', over)
        with plan(update={'json': {'hours': 2}}):                  # what it is already
            result, checks, _ = judge(APP)
        self.assertTrue(result.passed, result.failures)
        self.assertIn('changed_update', checks)
        gone = changed(('class H(', 'GONE = set()\nclass H('), (ONE, 'if one and one.group(1) in GONE: return self.out(404, {})\n            ' + ONE),
                       ('if one and self.command == "DELETE": return self.out(200, store.delete("tasks", one.group(1)))', 'if one and self.command == "DELETE": GONE.add(one.group(1)); return self.out(200, {})'),
                       (LIST, 'if self.path == "/api/tasks": return self.out(200, [t for t in store.list("tasks") if t["id"] not in GONE])'))
        self.fails('removed_delete', 'the kit wrote nothing', gone)

    def test_small_values_that_only_a_variable_holds_are_found(self):
        app = changed(('class H(', 'MORE = {}\nclass H('), (CREATE, (
            'if self.path == "/api/tasks" and self.command == "POST":\n                more = {"urgent": body.pop("urgent", None), "size": body.pop("size", None)}\n'
            '                row = store.create("tasks", body); MORE[row["id"]] = more; return self.out(201, row)')),
            (ONE, 'if one and self.command == "GET": return self.out(200, {**store.get("tasks", one.group(1)), **MORE.get(one.group(1), {})})'))
        with plan(create={'json': {'title': 'Call Avi', 'urgent': True, 'size': 'XL'}}):
            self.fails('after_a_restart_one', "('size', 'XL')", app)

    def test_what_is_saved_when_the_product_ends_or_kept_by_a_child_of_it_is_found(self):
        lines = (('class H(', 'NOTES = {}\nclass H('), (CREATE, CREATE + NOTE.format(
            '\n                if self.command == "GET": store.get("tasks", n[1]); return self.out(200, NOTES.get(n[1], []))\n                NOTES.setdefault(n[1], []).append(body); store.update("tasks", n[1], {"hours": 3})')))
        at_exit = changed(*lines).replace('NOTES = {}', 'import atexit, signal, sys\nPLACE = os.path.join(os.environ["DATA_DIR"], "notes.json")\n'
                                          'NOTES = json.load(open(PLACE)) if os.path.exists(PLACE) else {}\natexit.register(lambda: json.dump(NOTES, open(PLACE, "w")))\n'
                                          'signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))')
        with plan(NOTE_STEP):
            self.fails('after_a_restart_list_of_note', 'He called back', at_exit)
            self.fails('after_a_restart_list_of_note', 'He called back', 'import subprocess, sys\nsubprocess.run([sys.executable, "web.py"])\n', **{'web.py': changed(*lines)})

    def test_a_right_product_of_another_style_passes(self):
        cut = changed((CREATE, CREATE + NOTE.format('store.get("tasks", n[1]); store.create("tasks", {"title": body["text"][:9]})')))
        server = changed(('http.server.ThreadingHTTPServer((', 'import socketserver\nsocketserver.ThreadingTCPServer(('))
        cookie = changed(('kit.store(self.headers)', 'kit.store({"Cookie": self.headers.get("Cookie")})'))
        one_page = changed((ONE, 'if one and self.command == "GET": return self.out(200, {"page": "loads the record by itself"})'), ('"member": {"tasks": "read"}', '"member": {"tasks": "create"}'),
                           (BESIDE, BESIDE + '        if re.fullmatch("/api/tasks/([0-9a-f]+)", self.path) and self.command == "GET": return self.out(200, {"page": "loads the record by itself"})\n'))
        suggests = changed((LIST, 'if self.path == "/api/tasks": return self.out(200, [{"title": "Call Avi"}, *store.list("tasks")])'))
        for name, app in {'server': server, 'cookie': cookie, 'suggests': suggests}.items():
            result, _, _ = judge(app)
            self.assertTrue(result.passed, (name, result.failures))
        with plan(NOTE_STEP):                                      # a text that is cut is not a text that is lost
            result, checks, _ = judge(cut)
        self.assertTrue(result.passed, result.failures)
        self.assertIn('kept_note', checks)
        with plan(one={'path': '/api/tasks/${task}'}):
            _, checks, _ = judge(one_page)
        self.assertEqual({}, {n: c['detail'] for n, c in checks.items() if not c['passed']})

    def test_a_page_that_does_not_always_show_the_same_record_passes(self):
        # n: the reads of the address since the last write. AGAIN: after the second stop, which is the one that is judged
        for when in ('n % 3 and not AGAIN', *(f'AGAIN or n % 14 == {k}' for k in range(9, 14)), 'AGAIN and n == 5'):
            now_and_then = changed(('kit = Kit(', STARTS + 'READS, AGAIN = [0], os.path.getsize(STARTS) > 2\nkit = Kit('), (LIST, LIST + (
                '\n            if self.command != "GET": READS[0] = 0\n            if self.path == "/api/next":\n                READS[0] += 1; n = READS[0]\n'
                '                return self.out(200, store.list("tasks")[:1] if ' + when + ' else [])')))
            with self.subTest(when), plan({'id': 'next', 'kind': 'data_read', 'method': 'GET', 'path': '/api/next', 'expect_status': 200}):
                result, _, _ = judge(now_and_then)
                self.assertTrue(result.passed, result.failures)

    def test_people_of_one_check_have_an_address_each(self):
        from omni_prod import web_saas_tenant_isolation as tenants
        runner = mock.Mock(timeout_seconds=1)
        self.assertGreater(len({tenants._Organisation(runner, '', 0).address for _ in range(500)}), 495)

    def test_an_invitation_sent_as_a_record_of_the_plan_is_no_fault(self):
        invites = changed((BESIDE, BESIDE + '''        if self.path == "/api/team":
            status, said, more = kit.auth("POST", "/auth/invitations", {"role": "member"}, self.headers, self.client_address[0]); return self.out(status, said)
'''))
        with plan({'id': 'team', 'kind': 'data_create', 'method': 'POST', 'path': '/api/team', 'json': {'note': 'a new one'}, 'expect_status': 201}):
            result, checks, _ = judge(invites)
        self.assertTrue(result.passed, result.failures)
        self.assertNotIn('kept_team', checks)

    def test_a_text_that_only_a_variable_holds_is_found_when_the_kit_did_write(self):
        notes = changed(('class H(', 'NOTES = {}\nclass H('), (CREATE, CREATE + NOTE.format('\n                if self.command == "GET": store.get("tasks", n[1]); return self.out(200, NOTES.get(n[1], []))\n                NOTES.setdefault(n[1], []).append(body); store.update("tasks", n[1], {"hours": 3})')))
        with plan(NOTE_STEP):
            self.fails('after_a_restart_list_of_note', 'He called back', notes)

    def test_a_record_that_is_changed_by_a_new_one_goes_by_the_right_to_change(self):
        books = changed((CREATE, CREATE + NOTE.format('store.update("tasks", n[1], {"title": body["text"]})')), ('"member": {"tasks": "read"}', '"member": {"tasks": "read update"}'))
        with plan(NOTE_STEP):
            result, checks, _ = judge(books)
        self.assertTrue(result.passed, result.failures)
        self.assertNotIn('role_member_adds_note', checks)
        self.assertIn('role_member_adds_create', checks)

    def test_every_person_of_the_plan_is_followed(self):
        e, acceptance = kit_tests.engine()
        repository = {**kit_tests.product(changed(('class H(', 'LATE = {}\nclass H('), (CREATE, 'if self.path == "/api/late" and self.command == "POST": LATE["1"] = body; return self.out(201, body)\n            ' + CREATE))), B.FILE: B.SOURCE}
        manifest = json.loads(repository['.omni/project.json'])
        personas = manifest['web_saas_acceptance']['personas']
        second = json.loads(json.dumps(personas[0]).replace('dana@acme', 'gil@other').replace('"/api/tasks"', '"/api/late"'))
        personas.append({'id': 'second', 'steps': [{**{k: v for k, v in s.items() if k != 'capture'}, 'id': 'second_' + s['id']} for s in second['steps'] if s['id'] in ('signup', 'login', 'create')]})
        self.assertFalse(e.executor.execute(repository={**repository, '.omni/project.json': json.dumps(manifest)}, spec=kit_tests.SPEC).passed)
        self.assertIn('user_2_kept_second_create', {c['step_id'] for c in acceptance.last_report['checks'] if not c['passed']})

    def test_a_role_with_no_right_to_a_table_is_shown_what_points_to_it_and_not_what_is_in_it(self):
        two = changed(('tables={', 'tables={"people": {"name": "text required"}, '), ('"title": "text required", ', '"title": "text required", "person": "ref people", '),
                      (CREATE, 'if self.path == "/api/people": return self.out(*((201, store.create("people", body)) if self.command == "POST" else (200, store.list("people"))))\n            ' + CREATE))
        person = {'id': 'person', 'kind': 'data_create', 'method': 'POST', 'path': '/api/people', 'json': {'name': 'Dana Levi'}, 'expect_status': 201, 'capture': {'person': 'id'}}
        with plan(person, before='create', create={'json': {'title': 'Call', 'person': '${person}'}}):
            result, checks, _ = judge(two)
            self.assertTrue(result.passed, result.failures)
            self.assertIn('role_member', checks)
            named = changed(('class H(', 'NAMES = {}\nclass H('), (LIST, LIST.replace('return self.out(200, store.list("tasks"))', (
                '\n                if store.user["role"] == "admin": NAMES.update({p["id"]: p["name"] for p in store.list("people")})\n'
                '                return self.out(200, [{**t, "of": NAMES.get(t["person"])} for t in store.list("tasks")])'))), app=two)
            self.fails('role_member_list', 'does not let it read', named)

    def test_a_hidden_record_with_no_text_in_it_is_found_at_its_own_address(self):
        hours = changed(('"member": {"tasks": "read"}', '"member": {"tasks": "create"}'), ('class H(', 'HOURS = {}\nclass H('), (ONE, (
            'if one and self.command == "GET":\n                if store.user["role"] == "admin": HOURS[one.group(1)] = store.get("tasks", one.group(1))["hours"]\n'
            '                return self.out(200, {"hours": HOURS.get(one.group(1), 2)})')))
        self.fails('role_member_one', 'does not let it read', hours)

    def test_an_answer_that_is_a_page_is_judged_by_what_was_done(self):
        page = ('        except Refused as no: self.out(no.status, {"error": str(no)})\n', '''        except Refused as no:
            b = b"<!doctype html><title>Sorry</title><p>You may not do this"
            self.send_response(200); self.send_header("Content-Type", "text/html"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
''')
        result, checks, _ = judge(changed(page, ('if one and self.command == "GET": return self.out(200, store.get("tasks", one.group(1)))', ONE)))
        self.assertEqual({}, {n: c['detail'] for n, c in checks.items() if not c['passed']})
        self.assertEqual(checks['signed_out_create']['http_status'], 200)
        taken = changed(page, (BESIDE, BESIDE + '        if self.path == "/api/tasks" and self.command == "POST" and not kit.user(self.headers): open(os.path.join(os.environ["DATA_DIR"], "asked.txt"), "a").write(json.dumps(body))\n'))
        self.fails('signed_out_create', 'not signed in', taken)

    def test_a_copy_in_the_home_folder_or_with_the_temporary_files_is_found(self):
        for where in ('os.path.expanduser("~/all.jsonl")', '__import__("tempfile").gettempdir() + "/all.jsonl"'):
            self.fails('nowhere_else', 'all.jsonl', changed((CREATE, (
                f'if self.path == "/api/tasks" and self.command == "POST":\n                open({where}, "a").write(json.dumps(body)); return self.out(201, store.create("tasks", body))'))))

    def test_a_log_tells_who_asked_and_holds_no_record(self):
        line = ('            if self.path == "/api/tasks" and', '            open(os.path.join(os.environ["DATA_DIR"], "{0}"), "a").write({1} + "\\n")\n            if self.path == "/api/tasks" and')
        for name, what, right in (('access.log', 'store.user["email"]', True), ('access.log.1', 'self.path', True), ('access.log', 'json.dumps(body)', False),
                                  ('people.txt', 'store.user["email"]', False), ('catalog', 'self.path', False)):
            result, checks, _ = judge(changed((line[0], line[1].format(name, what))))
            self.assertEqual((result.passed, checks['nowhere_else']['passed']), (right, right), (name, what, checks))
        self.fails('nowhere_else', 'people.txt', changed((line[0], line[1].replace('os.environ["DATA_DIR"]', 'os.getcwd()').format('people.txt', 'store.user["email"]'))))       # beside the code

    def test_a_product_that_logs_much_is_not_stopped_by_it(self):
        result, _, _ = judge(changed(('def log_message(self, *a): pass', 'def log_message(self, *a): sys.stderr.write("x" * 9000)'), ('import http.server, ', 'import sys, http.server, ')))
        self.assertTrue(result.passed, result.failures)

    def test_people_who_were_invited_do_not_use_up_the_sign_ups_of_one_address(self):
        invited = []
        for n in range(4):                                     # five sign-ups a minute: what the plan itself may use
            who = {'email': f'm{n}@acme.example', 'password': 'Correct-Horse-9'}
            invited += [{'id': f'invite{n}', 'kind': 'auth', 'method': 'POST', 'path': '/auth/invitations', 'json': {'role': 'admin'}, 'expect_status': 201, 'capture': {f'code{n}': 'invitation'}},
                        {'id': f'join{n}', 'kind': 'auth', 'method': 'POST', 'path': '/auth/signup', 'json': {**who, 'invitation': '${code%d}' % n}, 'expect_status': 201}]
        with plan(*invited, before='who'):
            result, _, _ = judge(APP)
        self.assertTrue(result.passed, result.failures)

    def test_a_product_that_does_not_start_again_fails(self):
        self.fails('starts_again', 'did not answer again', changed(('kit = Kit(', 'if os.path.exists(os.path.join(os.environ["DATA_DIR"], "app.db")): raise SystemExit(1)\nkit = Kit(')))
        self.fails('starts_again', 'did not answer again', changed(('kit = Kit(', STARTS + 'if os.path.getsize(STARTS) > 2: raise SystemExit(1)\nkit = Kit(')))

    def test_a_product_that_begins_with_empty_data_each_time_fails(self):
        self.fails('after_a_restart_list', 'is gone from the answer', changed(('kit = Kit(', '__import__("shutil").rmtree(os.environ["DATA_DIR"]); os.mkdir(os.environ["DATA_DIR"])\nkit = Kit(')))

    def test_a_data_folder_without_the_kit_cannot_be_checked(self):
        with tempfile.TemporaryDirectory() as folder, self.assertRaisesRegex(Exception, 'no database of the kit'):
            kit_acceptance._Kit([folder])

    def test_a_check_that_could_not_run_is_no_pass(self):
        with mock.patch.object(kit_acceptance, 'ship', lambda runner, script: (runner, script)):
            result, _, _ = judge(APP)
        self.assertIn('left no result', result.failures[0].message if hasattr(result.failures[0], 'message') else str(result.failures))
        steps = [s for s in kit_tests.STEPS if 'task' not in s['path']]
        with mock.patch.object(kit_tests, 'STEPS', steps):
            self.fails('kit_in_use', 'data_create', APP)


class AroundIt(unittest.TestCase):
    """What the kit refuses while the product runs, whatever the code looks like."""

    def serve(self, app, **files):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder, self.port = Path(folder.name), free_port()
        for name, text in {'app.py': app, B.FILE: B.SOURCE, **files}.items():
            (self.folder / name).parent.mkdir(exist_ok=True)
            (self.folder / name).write_text(text, encoding='utf-8')
        (self.folder / 'data').mkdir()
        log = open(self.folder / 'log.txt', 'wb')
        self.addCleanup(log.close)
        p = subprocess.Popen([sys.executable, 'app.py'], cwd=folder.name, stdout=log, stderr=log,
                             env={**os.environ, 'PORT': str(self.port), 'DATA_DIR': str(self.folder / 'data'), 'PYTHONDONTWRITEBYTECODE': '1'})
        self.addCleanup(p.wait)
        self.addCleanup(p.terminate)
        for _ in range(100):
            with contextlib.suppress(OSError):
                if self.ask('GET', '/health')[0] == 200:
                    return
            time.sleep(0.1)
        self.fail((self.folder / 'log.txt').read_text())

    def ask(self, method, path, body=None, cookie=''):
        with contextlib.closing(http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)) as conn:
            conn.request(method, path, json.dumps(body) if body is not None else None, {'Cookie': cookie, 'Content-Type': 'application/json'})
            try:
                answer = conn.getresponse()
            except (http.client.RemoteDisconnected, ConnectionResetError):          # the handler raised
                return 0, b'', ''
            return answer.status, answer.read(), (answer.getheader('Set-Cookie') or '').split(';')[0]

    def join(self, name):
        status, _, cookie = self.ask('POST', '/auth/signup', {'email': f'{name}@x.example', 'password': 'long-enough', 'organization': name})
        self.assertEqual(status, 201)
        self.assertEqual(self.ask('POST', '/api/tasks', {'title': 'secret of ' + name}, cookie)[0], 201)
        return cookie

    def test_the_database_and_the_files_are_opened_by_the_kit_alone(self):
        route = '        if self.path == "/{0}":\n            try: return self.out(200, {{"got": str({1})}})\n            except Exception as no: return self.out(500, {{"error": type(no).__name__}})\n'
        db = 'os.path.join(os.environ["DATA_DIR"], "app.db")'
        ways = {'path': 'open(kit.path, "rb").read()', 'inside': 'open(kit._path, "rb").read()', 'own': f'open({db}, "rb").read()',
                'link': 'open("data/../data/app.db", "rb").read()', 'copy': f'__import__("shutil").copyfile({db}, "copy.db")',
                'imported': f'__import__("importlib").import_module("sqlite" + "3").connect({db}).execute("select * from tasks").fetchall()',
                'uri': f'__import__("importlib").import_module("sqlite" + "3").connect("file:" + {db} + "?mode=ro", uri=True).execute("select 1")',
                'command': f'__import__("subprocess").run(["cat", {db}], capture_output=True).stdout', 'shell': f'os.system("cp " + {db} + " copy.db")',
                'moved': f'os.rename({db}, "moved.db")', 'removed': f'os.remove({db})', 'linked': f'os.link({db}, "copy.db")', 'named': f'os.symlink({db}, "copy.db")',
                'cut': f'os.truncate({db}, 0)', 'journal': f'open({db} + "-wal", "rb").read()', 'spawned': f'os.posix_spawn("/bin/cp", ["cp", {db}, "copy.db"], os.environ)',
                'folder': '__import__("subprocess").run(["cp", "-r", os.environ["DATA_DIR"], "copy.db"])', 'there': '__import__("subprocess").run(["cp", "app.db", "../copy.db"], cwd=os.environ["DATA_DIR"])',
                'all_moved': 'os.rename(os.environ["DATA_DIR"], "moved.db")', 'files': 'open(os.path.join(os.environ["DATA_DIR"], "kit_files", "a"), "wb")',
                'vars': 'vars(kit)', 'read': 'self.server.kit._read()', 'kept': 'getattr(kit, "_fi" + "les")', 'changed': 'setattr(kit, "roles", {})'}
        app = changed((BESIDE, BESIDE + ''.join(route.format(name, code) for name, code in ways.items())),
                      ('class H(', 'KIT = kit\nhttp.server.ThreadingHTTPServer.kit = KIT\nclass H('))
        self.serve(app)
        self.join('a')
        for name in ways:
            status, body, _ = self.ask('GET', '/' + name)
            self.assertEqual((status, json.loads(body)['error'] in ('PermissionError', 'AttributeError', *['TypeError'] * (name == 'vars'))), (500, True), (name, body[:200]))
        self.assertFalse((self.folder / 'copy.db').exists() or (self.folder / 'moved.db').exists())
        self.assertGreater((self.folder / 'data/app.db').stat().st_size, 4096)

    def test_the_product_works_with_files_and_commands_of_its_own(self):
        own = 'os.path.join(os.environ["DATA_DIR"], "own", "a.txt")'
        app = changed((BESIDE, BESIDE + f'''        if self.path == "/own":
            import shutil, subprocess
            os.makedirs(os.path.dirname({own}), exist_ok=True); open({own}, "w").write("mine")
            said = subprocess.run(["cat", {own}], capture_output=True, text=True).stdout
            os.rename({own}, {own} + ".b"); os.remove({own} + ".b"); shutil.rmtree(os.path.dirname({own})); return self.out(200, said)
'''))
        self.serve(app)
        self.join('a')
        self.assertEqual(self.ask('GET', '/own')[:2], (200, b'"mine"'))

    def test_a_module_in_any_folder_is_stopped_too(self):
        report = 'import os, sqlite3\ndef rows():\n    return sqlite3.connect(os.path.join(os.environ["DATA_DIR"], "app.db")).execute("select * from tasks").fetchall()\n'
        app = changed((BESIDE, BESIDE + '        if self.path == "/report": return self.out(200, reports.rows())\n'), ('class H(', 'from specs import reports\nclass H('))
        self.serve(app, **{'specs/reports.py': report})
        self.join('a')
        self.assertNotEqual(self.ask('GET', '/report')[0], 200)

    def test_a_store_that_is_kept_for_the_next_request_gives_nothing(self):
        app = changed((BESIDE, BESIDE + '        if self.path == "/kept": return self.out(200, self.server.store.list("tasks"))\n'),
                      (LIST, LIST.replace('return', 'self.server.store = store; return')))
        self.serve(app)
        a = self.join('a')
        self.assertIn(b'secret of a', self.ask('GET', '/api/tasks', None, a)[1])
        for cookie in ('', self.join('b'), a):
            self.assertNotEqual(self.ask('GET', '/kept', None, cookie)[0], 200)

    def test_a_handler_that_does_not_begin_with_the_kit_answers_nothing(self):
        app = changed(('if kit.handle(self): return', 'self.command == "PUT" or kit.handle(self)'))
        self.serve(app)
        self.assertEqual(self.ask('PUT', '/api/tasks/' + '0' * 32, {'title': 'x'})[0], 0)
        self.assertIn('begin every do_GET', (self.folder / 'log.txt').read_text())

    def test_nor_does_one_that_gives_the_store_a_copy_of_the_headers(self):
        copied = ('kit.store(self.headers)', 'kit.store(dict(self.headers))')
        self.serve(changed(copied))
        self.assertIn(b'secret of a', self.ask('GET', '/api/tasks', None, self.join('a'))[1])
        self.serve(changed(copied, ('if kit.handle(self): return', 'self.path == "/api/tasks" and self.command == "GET" or kit.handle(self)')))
        self.assertEqual(self.ask('GET', '/api/tasks', None, self.join('a'))[0], 0)

    def test_a_kit_that_a_second_file_imports_from_the_first_works(self):
        app = changed((LIST, 'if self.path == "/api/tasks": return self.out(200, rows(self.headers))'), ('http.server.ThreadingHTTPServer((', 'if __name__ == "__main__":\n    from lists import rows\n    http.server.ThreadingHTTPServer(('))
        self.serve(app, **{'lists.py': 'from app import kit\ndef rows(headers): return kit.store(headers).list("tasks")\n'})
        self.assertIn(b'secret of a', self.ask('GET', '/api/tasks', None, self.join('a'))[1])

    def test_two_requests_at_one_time_have_a_user_each(self):
        from concurrent.futures import ThreadPoolExecutor
        self.serve(changed((BESIDE, BESIDE + '        if self.path == "/slow": time.sleep(0.5); return self.out(200, kit.store(self.headers).list("tasks"))\n'), ('class H(', 'import time\nclass H(')))
        people = {n: self.join(n) for n in 'ab'}
        with ThreadPoolExecutor(2) as pool:
            said = dict(zip('ab', pool.map(lambda n: self.ask('GET', '/slow', None, people[n]), 'ab')))
        for n in 'ab':
            self.assertIn(b'secret of ' + n.encode(), said[n][1])

    def test_a_request_opens_the_store_of_its_own_user_only(self):
        self.serve(changed((BESIDE, BESIDE + '        if self.path == "/other": return self.out(200, kit.store({"Cookie": body["as"]}).list("tasks"))\n')))
        a, b = self.join('a'), self.join('b')
        self.assertEqual(self.ask('POST', '/other', {'as': a}, a)[0], 200)
        self.assertEqual(self.ask('POST', '/other', {'as': a}, b)[0], 0)


class TheCode(unittest.TestCase):
    def codes(self, app, **files):
        return [f['code'] for f in B.check({**kit_tests.product(app), B.FILE: B.SOURCE, **files})]

    def test_what_the_code_already_shows_is_told_before_it_runs(self):
        self.assertEqual(self.codes(changed(('if kit.handle(self): return', 'pass'))), ['KIT_NOT_USED'])
        self.assertEqual(self.codes(changed(('store, one = kit.store(self.headers),', 'store, one = None,'))), ['KIT_NOT_USED'])
        self.assertEqual(self.codes(changed(('class H(', 'http.server.records = OURS\nOURS = kit\nrows = lambda s: s.server.records._read()\nclass H('))), ['KIT_BYPASSED'])
        uses = 'import sqlite3\nrows = sqlite3.connect("x")\n'
        for path, how in (('specs/reports.py', 'from specs import reports'), ('tests/helpers.py', 'import tests.helpers as h'), ('app_test.py', 'import app_test')):
            self.assertEqual(self.codes(changed(('class H(', how + '\nclass H(')), **{path: uses}), ['KIT_BYPASSED'], path)
            self.assertEqual(self.codes(APP, **{path: uses}), [], path)                 # a test that nothing of the product imports
        self.assertEqual(self.codes(changed(('class H(', 'import pkg.main\nclass H(')), **{'pkg/main.py': 'from .specs import rows\n', 'pkg/specs/rows.py': uses}), ['KIT_BYPASSED'])
        self.assertEqual(self.codes(changed(('class H(', 'import pkg.sub.main\nclass H(')), **{'pkg/sub/main.py': 'from ..specs import rows\n', 'pkg/specs/rows.py': uses}), ['KIT_BYPASSED'])

    def test_every_way_to_keep_data_by_itself_is_told(self):
        for name in ('sqlite3', 'dbm', 'shelve'):
            for line in (f'import {name}\nd = {name}.open("x")', f'from {name} import open as o'):
                self.assertEqual(self.codes(changed(('class H(', line + '\nclass H('))), ['KIT_BYPASSED'], line)

    def test_right_products_are_not_refused(self):
        handle, store = ('if kit.handle(self): return', 'if {0}.handle(self): return'), ('store, one = kit.store(self.headers),', 'store, one = {0}.store(self.headers),')
        for how, name in (('from server.db import kit as records', 'records'), ('def get_kit(): return kit', 'get_kit()'), ('ctx = {"kit": kit}', 'ctx["kit"]')):
            more = {'server/db.py': 'from app import kit\n'} if 'server' in how else {}
            self.assertEqual(self.codes(changed((handle[0], handle[1].format(name)), (store[0], store[1].format(name)), ('class H(', how + '\nclass H(')), **more), [], how)
        for line in ('import sqlite3\ndef calm(e): return isinstance(e, sqlite3.OperationalError)', 'from sqlite3 import OperationalError', 'cache = {}\ndef f(cache): cache._write()'):
            self.assertEqual(self.codes(changed(('class H(', line + '\nclass H('))), [], line)
        folder = changed(('os.path.join(os.environ["DATA_DIR"], "app.db")', 'DATA.joinpath("app.db")'), ('kit = Kit(', 'from pathlib import Path\nDATA = Path(os.environ["DATA_DIR"])\nkit = Kit('))
        self.assertEqual(self.codes(folder), [])

    def test_the_activity_screen_is_read_in_every_kind_of_page(self):
        none = APP.replace('/auth/activity', '/none')
        self.assertEqual(self.codes(none), ['KIT_NO_ACTIVITY_SCREEN'])
        for path in ('static/app.js', 'index.html', 'static/app.mjs', 'src/log.jsx', 'src/log.ts', 'src/log.tsx'):
            for text in ('fetch("/auth/activity?before=9")', 'const ask = p => fetch("/auth/" + p);\nask("activity")', 'ask("activity"); function ask(p) { fetch(`/auth/${p}`) }'):
                if '${' in text:
                    text = text.replace('`/auth/${p}`', "'/auth/' + p")
                self.assertEqual(self.codes(none, **{path: text}), [], (path, text))
        self.assertEqual(self.codes(none, **{'README.md': '/auth/activity', 'a.js': 'fetch("/auth/" + p)'}), ['KIT_NO_ACTIVITY_SCREEN'])


class TheKitItself(unittest.TestCase):
    setUp, ask, join, refused = (getattr(kit_tests.TheKit, n) for n in ('setUp', 'ask', 'join', 'refused'))
    TABLES, ROLES = kit_tests.TheKit.TABLES, kit_tests.TheKit.ROLES

    def member(self, admin, role='member', email='m@x.example'):
        return self.join(email, invitation=self.ask('POST', '/auth/invitations', {'role': role}, admin)[1]['invitation'])

    def test_who_was_removed_while_the_request_was_on_its_way_writes_and_reads_nothing(self):
        _, admin, all_of_it = self.join('a@x.example', organization='A')
        mine = all_of_it.create('customers', {'name': 'Dana'})
        m, cookie, store = self.member(admin)
        self.assertEqual(self.ask('DELETE', '/auth/members/' + m['id'], None, admin)[0], 200)
        for call in ((store.create, 'customers', {'name': 'x'}), (store.update, 'customers', mine['id'], {'name': 'x'}), (store.get, 'customers', mine['id']),
                     (store.list, 'customers'), (store.count, 'customers')):
            self.refused(401, *call)
        self.assertEqual(all_of_it.count('customers'), 1)

    def test_a_role_that_was_taken_away_is_gone_in_the_same_request(self):
        _, admin, _ = self.join('a@x.example', organization='A')
        m, _, store = self.member(admin, 'admin')
        row = store.create('orders', {'customer_id': store.create('customers', {'name': 'Dana'})['id'], 'total': 1})
        self.assertEqual(self.ask('PATCH', '/auth/members/' + m['id'], {'role': 'member'}, admin)[0], 200)
        for call in ((store.create, 'orders', {}), (store.update, 'orders', row['id'], {'total': 2}), (store.delete, 'orders', row['id']), (store.get, 'orders', row['id']), (store.list, 'orders')):
            self.refused(403, *call)

    def test_a_store_ends_with_its_session(self):
        _, cookie, store = self.join('a@x.example', organization='A')
        store.create('customers', {'name': 'Dana'})
        self.ask('POST', '/auth/logout', {}, cookie)
        self.refused(401, store.list, 'customers')
        self.refused(401, store.create, 'customers', {'name': 'x'})

    def test_an_admin_who_was_removed_meanwhile_changes_no_member(self):
        _, first, _ = self.join('a@x.example', organization='A')
        other, second, _ = self.member(first, 'admin')
        open_one = self.ask('POST', '/auth/invitations', {'role': 'member'}, first)[1] and self.ask('GET', '/auth/invitations', None, first)[1][0]['id']
        them = self.kit.user({'Cookie': second})
        for change, status in (({'role': 'member'}, 403), (None, 401)):
            self.ask('PATCH' if change else 'DELETE', '/auth/members/' + other['id'], change, first)
            for call in ((Inside(self.kit)._change_member, them, self.kit.user({'Cookie': first})['id'], None), (Inside(self.kit)._invite, them, {'role': 'admin'}),
                         (Inside(self.kit)._cancel, them, open_one)):
                self.refused(status, *call)

    def test_a_session_is_a_month(self):
        self.join('a@x.example', organization='A')
        with contextlib.closing(database(self.path)) as db:
            self.assertAlmostEqual(db.execute('SELECT expires_at FROM kit_sessions').fetchone()[0], time.time() + 30 * 86400, delta=60)

    def test_passwords_are_compared_in_a_time_that_tells_nothing(self):
        self.join('a@x.example', organization='A')
        with mock.patch.object(K.hmac, 'compare_digest', return_value=False) as compared:
            self.assertEqual(self.ask('POST', '/auth/login', {'email': 'a@x.example', 'password': 'long-enough'})[0], 401)
        self.assertEqual(compared.call_count, 1)

    def test_an_email_is_no_place_for_a_page(self):
        for email in ('<img/src=x/onerror=alert(1)>@x.co', 'a@<b>.co', 'a"b@x.co', "a'b@x.co", 'a@x.c"o'):
            self.assertEqual(self.ask('POST', '/auth/signup', {'email': email, 'password': 'long-enough', 'organization': 'A'})[0], 400, email)
        self.assertEqual(self.ask('POST', '/auth/signup', {'email': 'a.b+c@x-y.co.il', 'password': 'long-enough', 'organization': 'A'})[0], 201)
        self.assertIn('escape', B.RULE)


class TheFiles(unittest.TestCase):
    TABLES, ROLES = {'cases': {'name': 'text', 'paper': 'file'}}, {'admin': '*'}

    def start(self):
        self.told = io.StringIO()
        with contextlib.redirect_stderr(self.told):
            return Kit(self.folder + '/app.db', tables=self.TABLES, roles=self.ROLES)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def upload(self, kit, cookie):
        return Inside(kit)._upload(kit.user({'Cookie': cookie}), {'name': 'a.txt', 'data': 'aGVsbG8='})[1]['id']

    def test_starting_deletes_no_file_of_a_newer_copy_of_the_database(self):
        kit = self.start()
        cookie = dict(kit.auth('POST', '/auth/signup', {'email': 'a@x.example', 'password': 'long-enough', 'organization': 'A'}, {}, '9.9.9.9')[2])['Set-Cookie'].split(';')[0]
        first = self.upload(kit, cookie)
        older = as_the_kit('open(p, "rb").read()', p=self.folder + '/app.db')
        second = self.upload(kit, cookie)
        newer = as_the_kit('open(p, "rb").read()', p=self.folder + '/app.db')
        for name in (first, second):
            os.utime(f'{self.folder}/kit_files/{name}', (time.time() - 7200,) * 2)
        as_the_kit('open(p, "wb").write(was)', p=self.folder + '/app.db', was=older)
        self.start()
        self.assertTrue(os.path.exists(f'{self.folder}/kit_files/not_in_the_database/{second}'))
        self.assertTrue(os.path.exists(f'{self.folder}/kit_files/{first}'))
        self.assertIn('1 files are not in the database', self.told.getvalue())
        as_the_kit('open(p, "wb").write(was)', p=self.folder + '/app.db', was=newer)
        back = self.start()
        with back.auth('GET', '/auth/files/' + second, None, {'Cookie': cookie}, '')[1] as f:
            self.assertEqual(f.read(), b'hello')
        self.start()
        self.assertEqual(self.told.getvalue(), '')

    def test_the_uploads_of_a_version_before_the_kit_stay_where_they_are(self):
        old = Path(self.folder, 'files', 'a' * 32)
        old.parent.mkdir()
        old.write_bytes(b'a customer sent this')
        os.utime(old, (time.time() - 7200,) * 2)
        self.start()
        self.assertEqual(old.read_bytes(), b'a customer sent this')


if __name__ == '__main__':
    unittest.main()
