"""owner_access.py alone, on a real threading HTTP server (docs/design/owner-access.md sections 4 and 6).

Every password is made at random per run; the ticket file is written as the platform writes it."""
import contextlib
import hashlib
import http.client
import importlib.util
import io
import json
import os
import re
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode

MODULE = Path(__file__).resolve().parents[1] / "omni_prod" / "owner_access" / "owner_access.py"
_spec = importlib.util.spec_from_file_location("owner_access_under_test", MODULE)
M = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(M)


def random_password():
    return secrets.token_urlsafe(12)


class Product:
    """A product that holds the module: two lines in each request method, and one page of its own."""

    def __init__(self, root, lang="he"):
        self.access = access = M.OwnerAccess(root, lang=lang)

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt, *args):
                sys.stderr.write(fmt % args + "\n")

            def answer(self):
                if access.handle(self):
                    return
                if self.command == "POST":
                    self.rfile.read(int(self.headers.get("Content-Length") or 0))
                body = json.dumps(access.user(self)).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_POST = do_HEAD = do_OPTIONS = do_PUT = answer

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


class Client:
    def __init__(self, product):
        self.product, self.cookie = product, None

    def ask(self, method, path, body=None, headers=None, raw=None):
        headers = dict(headers or {})
        if body is not None:
            raw = json.dumps(body).encode()
            headers.setdefault("Content-Type", "application/json")
        if self.cookie:
            headers.setdefault("Cookie", self.cookie)
        connection = http.client.HTTPConnection("127.0.0.1", self.product.port, timeout=30)
        try:
            connection.request(method, path, body=raw, headers=headers)
            answer = connection.getresponse()
            data = answer.read()
            self.last = answer
            given = answer.getheader("Set-Cookie")
            if given:
                pair = given.split(";", 1)[0]
                self.cookie = pair if pair.split("=", 1)[1] else None
            if (answer.getheader("Content-Type") or "").startswith("application/json"):
                return answer.status, json.loads(data or b"null") if data else None
            return answer.status, data.decode()
        finally:
            connection.close()

    def post(self, path, body=None, **kwargs):
        return self.ask("POST", path, {} if body is None else body, **kwargs)

    def get(self, path, **kwargs):
        return self.ask("GET", path, **kwargs)


class Base(unittest.TestCase):
    lang = "he"

    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.root = os.path.join(self.folder, "owner-access")
        self.product = self.start()

    def start(self):
        product = Product(self.root, lang=self.lang)
        self.addCleanup(product.stop)
        return product

    def client(self):
        return Client(self.product)

    def ticket(self, seconds=600, content=None, ticket=None):
        ticket = ticket or secrets.token_urlsafe(32)
        os.makedirs(os.path.join(self.root, "tickets"), exist_ok=True)
        with open(self.ticket_path(ticket), "w") as file:
            file.write(content if content is not None else json.dumps({"v": 1, "expires": int(time.time() + seconds)}))
        return ticket

    def ticket_path(self, ticket):
        return os.path.join(self.root, "tickets", hashlib.sha256(ticket.encode()).hexdigest() + ".json")

    def admin(self, name="Dana", password=None):
        password = password or random_password()
        client = self.client()
        status, body = client.post("/owner/claim", {"ticket": self.ticket(), "name": name, "password": password})
        self.assertEqual(status, 200, body)
        return client, password

    def code_for(self, admin):
        status, body = admin.post("/owner/staff")
        self.assertEqual(status, 201, body)
        return body["code"]


class Claim(Base):
    def test_no_administrator_before_a_ticket(self):
        visitor = self.client()
        self.assertEqual(visitor.get("/owner/me")[0], 401)
        self.assertEqual(visitor.post("/owner/claim", {"ticket": secrets.token_urlsafe(32)})[0], 403)
        self.assertEqual(visitor.post("/owner/signin", {"name": "admin", "password": random_password()})[0], 401)
        self.assertEqual(visitor.get("/")[1], "null")
        page = visitor.get("/owner")[1]
        self.assertIn("עוד לא הוגדר מנהל לאתר הזה", page)
        self.assertNotIn("<form", page)

    def test_expired_and_far_tickets_are_refused(self):
        visitor = self.client()
        for seconds in (-5, 7200, 1000):
            self.assertEqual(visitor.post("/owner/claim", {"ticket": self.ticket(seconds)})[0], 403, seconds)

    def test_malformed_ticket_files_are_refused(self):
        visitor = self.client()
        soon = int(time.time() + 600)
        for content in ("", "[]", "{", json.dumps({"v": 2, "expires": soon}), json.dumps({"v": True, "expires": soon}),
                        json.dumps({"v": 1, "expires": str(soon)}), json.dumps({"v": 1, "expires": soon + 0.5}),
                        json.dumps({"v": 1, "expires": soon}) + " " * 2000):
            ticket = self.ticket(content=content)
            self.product.access._attempts.clear()
            self.assertEqual(visitor.post("/owner/claim", {"ticket": ticket})[0], 403, content[:40])

    def test_a_ticket_that_is_a_path_or_too_short_reads_nothing(self):
        visitor = self.client()
        for ticket in ("../access", "a" * 31, "a" * 129, "x/../" + "a" * 40, None, 7, ["a" * 40]):
            self.product.access._attempts.clear()
            self.assertEqual(visitor.post("/owner/claim", {"ticket": ticket})[0], 403, ticket)

    def test_a_link_or_a_pipe_in_the_tickets_folder_is_not_read(self):
        outside = os.path.join(self.folder, "elsewhere.json")
        with open(outside, "w") as file:
            json.dump({"v": 1, "expires": int(time.time() + 600)}, file)
        os.makedirs(os.path.join(self.root, "tickets"))
        ticket = secrets.token_urlsafe(32)
        os.symlink(outside, self.ticket_path(ticket))
        self.assertEqual(self.client().post("/owner/claim", {"ticket": ticket})[0], 403)
        if hasattr(os, "mkfifo"):
            other = secrets.token_urlsafe(32)
            os.mkfifo(self.ticket_path(other))
            self.assertEqual(self.client().post("/owner/claim", {"ticket": other})[0], 403)

    def test_a_tickets_folder_that_is_a_link_is_not_read(self):
        real = os.path.join(self.folder, "made-by-the-product")
        os.makedirs(real)
        os.symlink(real, os.path.join(self.root, "tickets"))
        self.assertEqual(self.client().post("/owner/claim", {"ticket": self.ticket()})[0], 403)

    def test_a_ticket_opens_once_also_when_the_file_cannot_be_removed(self):
        ticket = self.ticket()
        keep = os.unlink
        M.os.unlink = lambda *a, **k: (_ for _ in ()).throw(PermissionError("read only"))
        self.addCleanup(setattr, M.os, "unlink", keep)
        first, second = self.client(), self.client()
        status, body = first.post("/owner/claim", {"ticket": ticket, "name": "Dana", "password": random_password()})
        self.assertEqual((status, body["user"]["role"]), (200, "admin"))
        self.assertTrue(os.path.exists(self.ticket_path(ticket)))
        self.assertEqual(second.post("/owner/claim", {"ticket": ticket})[0], 403)
        self.assertIsNone(second.cookie)
        self.assertEqual(first.get("/owner/me")[1]["role"], "admin")

    def test_many_claims_of_one_ticket_from_two_processes_give_one_session(self):
        other = self.start()                                     # a second instance over the same folder
        ticket, statuses = self.ticket(), []
        start = threading.Barrier(12)

        def claim(n):
            client = Client(self.product if n % 2 else other)
            start.wait()
            statuses.append(client.post("/owner/claim", {"ticket": ticket, "password": random_password()})[0])

        threads = [threading.Thread(target=claim, args=(n,)) for n in range(12)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(statuses.count(200), 1, statuses)
        self.assertEqual(set(statuses) - {200, 403, 429}, set())
        with contextlib.closing(sqlite3.connect(os.path.join(self.root, "access.db"))) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM users").fetchone()[0], 1)

    def test_used_tickets_are_refused_by_the_database_not_by_a_read_before(self):
        ticket = self.ticket()
        M.os.unlink, keep = (lambda *a, **k: None), os.unlink
        self.addCleanup(setattr, M.os, "unlink", keep)
        self.assertEqual(self.client().post("/owner/claim", {"ticket": ticket})[0], 200)
        with contextlib.closing(sqlite3.connect(os.path.join(self.root, "access.db"))) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM used").fetchone()[0], 1)

    def test_guesses_are_limited_and_the_owner_still_gets_in(self):
        visitor = self.client()
        statuses = [visitor.post("/owner/claim", {"ticket": secrets.token_urlsafe(32)})[0] for _ in range(8)]
        self.assertEqual(statuses, [403] * 5 + [429] * 3)
        self.assertEqual(self.client().post("/owner/claim", {"ticket": self.ticket()})[0], 200)

    def test_the_form_of_the_button_answers_303_with_the_session(self):
        client = self.client()
        ticket = self.ticket()
        status, _ = client.ask("POST", "/owner/claim", raw=urlencode({"ticket": ticket, "password": "ignored-here-x"}),
                               headers={"Content-Type": "application/x-www-form-urlencoded", "Sec-Fetch-Site": "cross-site",
                                        "Sec-Fetch-Mode": "navigate", "Origin": "https://elsewhere.example"})
        self.assertEqual((status, client.last.getheader("Location")), (303, "/owner"))
        cookie = client.last.getheader("Set-Cookie")
        for part in ("HttpOnly", "Secure", "SameSite=Lax", "Path=/"):
            self.assertIn(part, cookie)
        # the browser follows: a navigation that started on another site
        page = client.get("/owner", headers={"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate"})[1]
        self.assertIn('id="first"', page)
        self.assertIn("אתה מחובר כמנהל", page)
        self.assertEqual(page.count("<h1>"), 1, "one heading of the first level on a page (review B1)")
        with contextlib.closing(sqlite3.connect(os.path.join(self.root, "access.db"))) as db:
            self.assertIsNone(db.execute("SELECT password FROM users").fetchone()[0])

    def test_a_bad_form_answers_a_page(self):
        client = self.client()
        kind = {"Content-Type": "application/x-www-form-urlencoded"}
        ticket = self.ticket()
        for raw, expected in ((urlencode({"ticket": secrets.token_urlsafe(32)}), 403), ("", 400),
                              (f"ticket={ticket}&ticket={ticket}", 400), ("ticket=%ff" + "a" * 40, 403)):
            status, page = client.ask("POST", "/owner/claim", raw=raw, headers=kind)
            self.assertEqual(status, expected, raw[:30])
            self.assertIn("<h1>", page)
            self.assertIsNone(client.cookie)

    def test_a_reset_ends_every_older_session(self):
        first, old = self.admin()
        status, _ = self.client().post("/owner/join", {"code": self.code_for(first), "name": "Noa",
                                                       "password": random_password()})
        self.assertEqual(status, 201)
        new, password = self.admin(name="Dana")
        self.assertEqual(first.get("/owner/me")[0], 401)
        self.assertEqual(new.get("/owner/me")[0], 200)
        self.assertEqual(self.client().post("/owner/signin", {"name": "Dana", "password": old})[0], 401)
        self.assertEqual(self.client().post("/owner/signin", {"name": "dana", "password": password})[0], 200)

    def test_the_new_password_of_the_first_entry_page_needs_no_old_one_and_ends_older_sessions(self):
        older, _ = self.admin()
        client = self.client()
        self.assertEqual(client.post("/owner/claim", {"ticket": self.ticket()})[0], 200)
        password = random_password()
        status, body = client.post("/owner/password", {"name": "Boss", "password": password})
        self.assertEqual(status, 200, body)
        self.assertEqual(older.get("/owner/me")[0], 401)
        self.assertEqual(client.get("/owner/me")[1]["name"], "Boss")
        self.assertNotIn('id="first"', client.get("/owner")[1])
        self.assertEqual(self.client().post("/owner/signin", {"name": "Boss", "password": password})[0], 200)
        # not fresh any more: the current password is needed
        self.assertEqual(client.post("/owner/password", {"password": random_password()})[0], 403)
        self.assertEqual(client.post("/owner/password", {"password": random_password(), "current": password})[0], 200)

    def test_an_old_session_cannot_change_the_password_without_the_current_one(self):
        admin, password = self.admin()
        client = self.client()
        self.assertEqual(client.post("/owner/signin", {"name": "Dana", "password": password})[0], 200)
        self.assertEqual(client.post("/owner/password", {"password": random_password()})[0], 403)

    def test_the_fresh_window_closes(self):
        client = self.client()
        self.assertEqual(client.post("/owner/claim", {"ticket": self.ticket()})[0], 200)
        real = self.product.access._clock
        self.product.access._clock = lambda: real() + M.FRESH_SECONDS + 1
        self.assertEqual(client.post("/owner/password", {"password": random_password()})[0], 403)

    def test_sessions_expire(self):
        client, _ = self.admin()
        real = self.product.access._clock
        self.product.access._clock = lambda: real() + M.SESSION_SECONDS + 1
        self.assertEqual(client.get("/owner/me")[0], 401)

    def test_a_restart_keeps_the_administrator(self):
        _, password = self.admin()
        self.product.stop()
        self.product = self.start()
        self.assertEqual(self.client().post("/owner/signin", {"name": "Dana", "password": password})[0], 200)


class Staff(Base):
    def test_a_member_joins_once_and_cannot_raise_themself(self):
        admin, _ = self.admin()
        code = self.code_for(admin)
        self.assertRegex(code, r"^[2-9A-Z]{4}-[2-9A-Z]{4}-[2-9A-Z]{2}$")
        member, password = self.client(), random_password()
        status, body = member.post("/owner/join", {"code": code.lower(), "name": "Noa", "password": password})
        self.assertEqual((status, body["user"]["role"]), (201, "staff"))
        self.assertEqual(self.client().post("/owner/join", {"code": code, "name": "Gil", "password": random_password()})[0], 403)
        self.assertEqual(member.post("/owner/staff")[0], 403)
        self.assertEqual(member.get("/owner/staff")[0], 403)
        self.assertEqual(member.post("/owner/staff", {"remove": body["user"]["id"]})[0], 403)
        self.assertNotIn('data-remove="', member.get("/owner")[1])
        admin_id = admin.get("/owner/me")[1]["id"]
        self.assertEqual(admin.post("/owner/staff", {"remove": admin_id})[0], 404)     # one administrator always remains
        self.assertEqual(admin.get("/owner/me")[0], 200)
        self.assertEqual([p["name"] for p in admin.get("/owner/staff")[1]["staff"]], ["Noa"])
        self.assertEqual(admin.post("/owner/staff", {"remove": body["user"]["id"]})[0], 200)
        self.assertEqual(member.get("/owner/me")[0], 401)
        self.assertEqual(self.client().post("/owner/signin", {"name": "Noa", "password": password})[0], 401)

    def test_a_code_dies_after_five_tries_and_after_48_hours(self):
        admin, _ = self.admin()
        code = self.code_for(admin)
        wrong = code[:5] + ("2222-22" if code[5:] != "2222-22" else "3333-33")
        for _ in range(5):
            self.assertEqual(self.client().post("/owner/join", {"code": wrong, "name": "Gil", "password": random_password()})[0], 403)
        self.assertEqual(self.client().post("/owner/join", {"code": code, "name": "Gil", "password": random_password()})[0], 403)
        late = self.code_for(admin)
        real = self.product.access._clock
        self.product.access._clock = lambda: real() + M.CODE_SECONDS + 1
        self.assertEqual(self.client().post("/owner/join", {"code": late, "name": "Gil", "password": random_password()})[0], 403)

    def test_a_taken_name_costs_no_try_and_keeps_the_code(self):
        admin, _ = self.admin()
        code = self.code_for(admin)
        for _ in range(6):
            self.assertEqual(self.client().post("/owner/join", {"code": code, "name": "DANA", "password": random_password()})[0], 409)
        self.assertEqual(self.client().post("/owner/join", {"code": code, "name": "Gil", "password": random_password()})[0], 201)

    def test_a_name_of_the_staff_does_not_use_up_the_ticket(self):
        admin, _ = self.admin()
        self.assertEqual(self.client().post("/owner/join", {"code": self.code_for(admin), "name": "Noa",
                                                            "password": random_password()})[0], 201)
        ticket = self.ticket()
        self.assertEqual(self.client().post("/owner/claim", {"ticket": ticket, "name": "noa"})[0], 409)
        self.assertEqual(self.client().post("/owner/claim", {"ticket": ticket})[0], 200)

    def test_the_names_are_escaped_and_invisible_ones_refused(self):
        admin, _ = self.admin()
        status, _ = self.client().post("/owner/join", {"code": self.code_for(admin), "name": '<img src=x onerror="a()">',
                                                       "password": random_password()})
        self.assertEqual(status, 201)
        page = admin.get("/owner")[1]
        self.assertNotIn("<img", page)
        self.assertIn("&lt;img", page)
        for name in ("a‮b", "a\x00", " " * 5, "x" * 65, 7):
            self.assertEqual(self.client().post("/owner/join", {"code": self.code_for(admin), "name": name,
                                                                "password": random_password()})[0], 400, repr(name))


class SignIn(Base):
    def test_six_wrong_passwords_are_stopped_and_the_button_still_works(self):
        _, password = self.admin()
        visitor = self.client()
        statuses = [visitor.post("/owner/signin", {"name": "Dana", "password": random_password()})[0] for _ in range(6)]
        self.assertEqual(statuses, [401] * 5 + [429])
        self.assertEqual(visitor.post("/owner/signin", {"name": "dana", "password": password})[0], 429)
        self.assertEqual(visitor.last.getheader("Retry-After"), "60")
        client, password = self.admin()
        self.assertEqual(client.get("/owner/me")[0], 200)
        self.assertEqual(self.client().post("/owner/signin", {"name": "Dana", "password": password})[0], 200)

    def test_the_limit_passes_after_a_minute(self):
        _, password = self.admin()
        for _ in range(6):
            self.client().post("/owner/signin", {"name": "Dana", "password": random_password()})
        real = self.product.access._monotonic
        self.product.access._monotonic = lambda: real() + 61
        self.assertEqual(self.client().post("/owner/signin", {"name": "Dana", "password": password})[0], 200)

    def test_guessing_over_many_names_is_limited_too(self):
        self.product.access._hash = lambda *a, **k: "scrypt$2$1$1$00$00"
        self.product.access._matches = lambda *a: False
        statuses = [self.client().post("/owner/signin", {"name": f"n{i}", "password": random_password()})[0] for i in range(31)]
        self.assertEqual(statuses, [401] * 30 + [429])

    def test_an_unknown_name_costs_a_hash_and_creates_nothing(self):
        self.admin()
        seen = []
        real = self.product.access._matches
        self.product.access._matches = lambda *a: seen.append(1) or real(*a)
        self.assertEqual(self.client().post("/owner/signin", {"name": "nobody", "password": random_password()})[0], 401)
        self.assertEqual(seen, [1])
        with contextlib.closing(sqlite3.connect(os.path.join(self.root, "access.db"))) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM users").fetchone()[0], 1)

    def test_signing_out_ends_the_session(self):
        client, _ = self.admin()
        cookie = client.cookie
        self.assertEqual(client.post("/owner/signout")[0], 200)
        self.assertIsNone(client.cookie)
        client.cookie = cookie
        self.assertEqual(client.get("/owner/me")[0], 401)


class Hardening(Base):
    """The independent security review of 60420aee0 (2026-12-28)."""

    def join(self, admin, name, password=None):
        password = password or random_password()
        member = self.client()
        status, body = member.post("/owner/join", {"code": self.code_for(admin), "name": name, "password": password})
        self.assertEqual(status, 201, body)
        return member, password

    def quick(self):
        """A cheap stand-in for scrypt, for tests that only count."""
        self.product.access._hash = lambda secret, *a, **k: "scrypt$2$1$1$00$" + hashlib.sha256(secret.encode()).hexdigest()
        self.product.access._matches = lambda secret, stored: stored == self.product.access._hash(secret)

    def rows(self, sql, *args):
        with contextlib.closing(sqlite3.connect(os.path.join(self.root, "access.db"))) as db:
            out = db.execute(sql, args).fetchall()
            db.commit()
        return out

    # ---- joining codes
    def test_a_reset_by_ticket_cancels_the_joining_codes(self):
        admin, _ = self.admin()
        for reset in ("claim", "after"):
            code = self.code_for(admin)
            if reset == "claim":
                self.assertEqual(admin.post("/owner/claim", {"ticket": self.ticket(), "password": random_password()})[0], 200)
            else:
                self.assertEqual(admin.post("/owner/claim", {"ticket": self.ticket()})[0], 200)
                self.assertEqual(admin.post("/owner/password", {"password": random_password()})[0], 200)
            self.assertEqual(self.client().post("/owner/join", {"code": code, "name": "Gil",
                                                                "password": random_password()})[0], 403, reset)

    def test_the_administrator_cancels_the_open_codes(self):
        admin, _ = self.admin()
        member, _ = self.join(admin, "Noa")
        code = self.code_for(admin)
        self.assertIn("data-cancel-codes", admin.get("/owner")[1])
        self.assertEqual(member.post("/owner/staff", {"cancel_codes": True})[0], 403)
        self.assertEqual(admin.post("/owner/staff", {"cancel_codes": True})[0], 200)
        self.assertEqual(self.client().post("/owner/join", {"code": code, "name": "Gil", "password": random_password()})[0], 403)

    def test_the_twenty_first_code_replaces_the_oldest_one(self):
        admin, _ = self.admin()
        self.quick()
        codes = [self.code_for(admin) for _ in range(M.MAX_CODES + 1)]
        self.assertEqual(self.rows("SELECT count(*) FROM codes")[0][0], M.MAX_CODES)
        self.assertEqual(self.client().post("/owner/join", {"code": codes[0], "name": "Gil", "password": random_password()})[0], 403)
        self.assertEqual(self.client().post("/owner/join", {"code": codes[-1], "name": "Gil", "password": random_password()})[0], 201)

    def test_a_full_staff_is_said_truly_and_no_more_join(self):
        admin, _ = self.admin()
        M.MAX_STAFF, keep = 1, M.MAX_STAFF
        self.addCleanup(setattr, M, "MAX_STAFF", keep)
        self.join(admin, "Noa")
        status, body = self.client().post("/owner/join", {"code": self.code_for(admin), "name": "Gil",
                                                          "password": random_password()})
        self.assertEqual((status, body["error"]), (409, M._TEXTS["he"]["staff_full"]))

    # ---- cookies
    def test_over_https_the_cookie_is_the_hosts_own_and_junk_cannot_hide_it(self):
        secure = {"X-Forwarded-Proto": "https", "Host": "shop.example"}
        client = self.client()
        self.assertEqual(client.post("/owner/claim", {"ticket": self.ticket()}, headers=secure)[0], 200)
        self.assertTrue(client.cookie.startswith("__Host-owner_access="), client.cookie.split("=")[0])
        set_cookie = client.last.getheader("Set-Cookie")
        for part in ("; Path=/;", "; Secure", "; HttpOnly"):
            self.assertIn(part, set_cookie)
        self.assertNotIn("Domain", set_cookie)
        good = client.cookie
        client.cookie = "; ".join(["owner_access=" + "a" * 43] * 9 + [good])
        self.assertEqual(client.get("/owner/me", headers=secure)[0], 200)
        client.cookie = good.replace("__Host-", "")          # a sibling site can set this name, never the __Host- one
        self.assertEqual(client.get("/owner/me", headers=secure)[0], 401)

    def test_nine_junk_cookies_before_the_real_one_do_not_lock_the_owner_out(self):
        client, _ = self.admin()
        junk = ["owner_access=" + c * 43 for c in "abcdefghi"]
        client.cookie = "; ".join(junk + [client.cookie])
        self.assertEqual(client.get("/owner/me")[0], 200)

    def test_plain_http_says_that_https_is_needed_and_uses_nothing_up(self):
        ticket, plain = self.ticket(), {"Host": "shop.example"}
        client = self.client()
        status, body = client.post("/owner/claim", {"ticket": ticket}, headers=plain)
        self.assertEqual((status, body["error"]), (403, M._TEXTS["he"]["needs_https"]))
        self.assertIsNone(client.cookie)
        status, page = client.get("/owner", headers=plain)
        self.assertIn(M._TEXTS["he"]["needs_https"], page)
        self.assertNotIn("<form", page)
        self.assertEqual(client.ask("POST", "/owner/claim", raw=f"ticket={ticket}".encode(),
                                    headers={"Content-Type": "application/x-www-form-urlencoded", **plain})[0], 403)
        for host in ("localhost:8000", "127.0.0.1", "[::1]:8000", "app.localhost"):
            self.assertNotIn(M._TEXTS["he"]["needs_https"], client.get("/owner", headers={"Host": host})[1], host)
        self.assertEqual(client.post("/owner/claim", {"ticket": ticket})[0], 200)    # not used up over http

    # ---- the limits
    def test_a_password_change_is_limited_before_anything_is_hashed(self):
        admin, _ = self.admin()
        member, _ = self.join(admin, "Noa")
        self.quick()
        real, hashed, new = self.product.access._hash, [], random_password()
        self.product.access._hash = lambda secret, *a, **k: hashed.append(secret) or real(secret, *a, **k)
        for _ in range(3):                                    # a wrong current password: the new one is never hashed
            member.post("/owner/password", {"password": new, "current": random_password()})
        self.assertEqual(hashed.count(new), 0)
        # a fresh session that keeps failing (the name is taken) is still fresh, and is stopped before the eleventh hash
        statuses = [admin.post("/owner/password", {"password": new, "name": "Noa"})[0] for _ in range(12)]
        self.assertEqual(statuses, [409] * 10 + [429] * 2)
        self.assertEqual(hashed.count(new), 10)

    def test_wrong_current_passwords_are_stopped(self):
        admin, password = self.admin()
        member, _ = self.join(admin, "Noa")
        self.quick()
        statuses = [member.post("/owner/password", {"password": random_password(), "current": random_password()})[0]
                    for _ in range(6)]
        self.assertEqual(statuses, [403] * 5 + [429])

    def test_joining_is_limited(self):
        self.admin()
        self.quick()
        statuses = [self.client().post("/owner/join", {"code": "2222-2222-22", "name": "Gil",
                                                       "password": random_password()})[0] for _ in range(11)]
        self.assertEqual(statuses, [403] * 10 + [429])

    # ---- sessions and passwords
    def test_a_member_of_staff_needs_the_current_password(self):
        admin, _ = self.admin()
        member, _ = self.join(admin, "Noa")
        self.assertEqual(member.post("/owner/password", {"password": random_password()})[0], 403)

    def test_an_own_password_change_ends_the_other_sessions(self):
        admin, _ = self.admin()
        member, password = self.join(admin, "Noa")
        other = self.client()
        self.assertEqual(other.post("/owner/signin", {"name": "Noa", "password": password})[0], 200)
        self.assertEqual(member.post("/owner/password", {"password": random_password(), "current": password})[0], 200)
        self.assertEqual((other.get("/owner/me")[0], member.get("/owner/me")[0], admin.get("/owner/me")[0]), (401, 200, 200))

    def test_a_password_changed_while_it_was_checked_signs_nobody_in(self):
        admin, password = self.admin()
        real = self.product.access._matches

        def changed_meanwhile(*args):
            good = real(*args)
            self.rows("UPDATE users SET password = ?", "scrypt$2$1$1$00$00")
            return good
        self.product.access._matches = changed_meanwhile
        self.assertEqual(self.client().post("/owner/signin", {"name": "Dana", "password": password})[0], 401)

    def test_a_session_ended_while_the_new_password_was_hashed_changes_nothing(self):
        admin, _ = self.admin()
        before = self.rows("SELECT password FROM users")
        real = self.product.access._hash

        def signed_out_meanwhile(*args, **kwargs):
            self.rows("DELETE FROM sessions")
            return real(*args, **kwargs)
        self.product.access._hash = signed_out_meanwhile
        self.assertEqual(admin.post("/owner/password", {"password": random_password()})[0], 401)
        self.assertEqual(self.rows("SELECT password FROM users"), before)

    def test_passwords_are_slow_to_guess_and_short_ones_are_refused(self):
        admin, _ = self.admin()
        stored = self.rows("SELECT password FROM users")[0][0].split("$")
        self.assertEqual(stored[:4], ["scrypt", str(2 ** 16), "8", "1"])
        self.assertEqual((len(stored[4]), len(stored[5])), (32, 128))
        for short in ("a", "a" * 7):
            self.assertEqual(admin.post("/owner/password", {"password": short})[0], 400, len(short))

    # ---- pages
    def test_the_owners_own_name_is_escaped_and_no_page_may_be_framed(self):
        self.admin(name='<img src=x onerror="a()">')
        client = self.client()
        self.assertEqual(client.post("/owner/claim", {"ticket": self.ticket()})[0], 200)
        page = client.get("/owner")[1]
        self.assertNotIn("<img", page)
        self.assertIn("&lt;img", page)
        self.assertEqual(client.last.getheader("X-Frame-Options"), "DENY")

    def test_every_other_answer_carries_a_strict_policy(self):
        admin, _ = self.admin()
        for method, path in (("GET", "/owner/me"), ("GET", "/owner/nothing"), ("OPTIONS", "/owner/me")):
            admin.ask(method, path)
            self.assertIn("default-src 'none'", admin.last.getheader("Content-Security-Policy") or "", path)
            self.assertEqual(admin.last.getheader("X-Content-Type-Options"), "nosniff")

    # ---- a damaged store
    def test_a_damaged_store_stops_only_the_owner_address_and_is_not_made_again(self):
        os.makedirs(self.root, exist_ok=True)
        path = os.path.join(self.root, "access.db")
        self.product.stop()
        damaged = b"not a database " * 100
        with open(path, "wb") as file:
            file.write(damaged)
        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            self.product = self.start()
            client = self.client()
            self.assertEqual(client.get("/")[1], "null")                 # the site itself serves
            client.cookie = "owner_access=" + "a" * 43
            self.assertEqual(client.get("/")[1], "null")
            self.assertEqual(client.get("/owner/me")[0], 503)
            self.assertEqual(client.post("/owner/claim", {"ticket": self.ticket()})[0], 503)
        self.assertIn("owner_access: access.db", said.getvalue())
        with open(path, "rb") as file:
            self.assertEqual(file.read(), damaged)


class Transport(Base):
    def test_another_site_cannot_post_to_the_json_addresses_or_use_the_session(self):
        admin, password = self.admin()
        for site in ("cross-site", "same-site"):
            headers = {"Sec-Fetch-Site": site, "Sec-Fetch-Mode": "cors"}
            self.assertEqual(admin.post("/owner/staff", headers=headers)[0], 403)
            self.assertEqual(admin.post("/owner/signin", {"name": "Dana", "password": password}, headers=headers)[0], 403)
            self.assertEqual(admin.ask("POST", "/pages", raw=b"", headers=headers)[1], "null")
        for kind in ("text/plain", "application/x-www-form-urlencoded", "multipart/form-data"):
            self.assertEqual(admin.ask("POST", "/owner/staff", raw=b"{}", headers={"Content-Type": kind})[0], 415, kind)
        status, _ = admin.ask("OPTIONS", "/owner/staff")
        self.assertEqual(status, 204)
        self.assertIsNone(admin.last.getheader("Access-Control-Allow-Origin"))

    def raw(self, request):
        with socket.create_connection(("127.0.0.1", self.product.port), timeout=30) as sock:
            sock.sendall(request)
            sock.shutdown(socket.SHUT_WR)
            answer = b""
            while True:
                piece = sock.recv(65536)
                if not piece:
                    return answer
                answer += piece

    def head(self, extra, body=b""):
        return (b"POST /owner/claim HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\n" + extra + b"\r\n" + body)

    def test_bodies_that_are_chunked_double_missing_large_or_short_are_refused_and_the_connection_closed(self):
        smuggled = b"GET /owner/me HTTP/1.1\r\nHost: x\r\n\r\n"
        cases = [(b"Transfer-Encoding: chunked\r\n", b"2\r\n{}\r\n0\r\n\r\n", b"400"),
                 (b"Content-Length: 2\r\nContent-Length: 40\r\n", b"{}" + smuggled, b"400"),
                 (b"Content-Length: -1\r\n", b"", b"400"), (b"", smuggled, b"400"),
                 (b"Content-Length: 5000\r\n", b"a" * 100 + smuggled, b"413"),
                 (b"Content-Length: 50\r\n", b"{}", b"400")]
        for extra, body, status in cases:
            answer = self.raw(self.head(extra, body))
            self.assertEqual(answer.split(b" ")[1], status, extra)
            self.assertEqual(answer.count(b"HTTP/1.1"), 1, extra)

    def test_a_slow_body_is_cut(self):
        M.BODY_SECONDS, keep = 0.3, M.BODY_SECONDS
        self.addCleanup(setattr, M, "BODY_SECONDS", keep)
        with socket.create_connection(("127.0.0.1", self.product.port), timeout=10) as sock:
            sock.sendall(self.head(b"Content-Length: 20\r\n", b"{"))
            self.assertIn(b" 408 ", sock.recv(100))

    def test_head_methods_and_unknown_addresses(self):
        client = self.client()
        status, body = client.ask("HEAD", "/owner")
        self.assertEqual((status, body), (200, ""))
        self.assertEqual(client.ask("PUT", "/owner/me")[0], 405)
        self.assertEqual(client.get("/owner/claim?ticket=" + "a" * 43)[0], 405)
        self.assertEqual(client.get("/owner/../x")[0], 404)
        self.assertEqual(client.get("/ownership")[1], "null")
        self.assertEqual(client.get("/owner/?next=https://elsewhere.example")[0], 200)

    def test_a_broken_body_is_refused(self):
        for raw in (b"[1]", b"{", b"\xff", b"[" * 3000):
            self.assertEqual(self.client().ask("POST", "/owner/join", raw=raw,
                                               headers={"Content-Type": "application/json"})[0], 400, raw[:5])

    def test_text_that_is_not_unicode_is_refused(self):
        self.admin()
        status, _ = self.client().post("/owner/signin", {"name": "\ud800", "password": random_password()})
        self.assertEqual(status, 400)

    def test_a_cookie_of_another_makes_no_session(self):
        admin, _ = self.admin()
        good = admin.cookie
        admin.cookie = "owner_access=" + "a" * 43 + "; " + good
        self.assertEqual(admin.get("/owner/me")[0], 200)
        admin.cookie = "not_" + good
        self.assertEqual(admin.get("/owner/me")[0], 401)

    def test_pages_in_three_languages_and_no_other(self):
        for lang, word, way in (("he", "כניסה", "rtl"), ("en", "Sign in", "ltr"), ("ar", "دخول", "rtl")):
            root = os.path.join(self.folder, lang)
            product = Product(root, lang=lang)
            self.addCleanup(product.stop)
            with product.access._write() as db:
                product.access._admin(db, "Dana", None)
                db.execute("DELETE FROM sessions")
            client = Client(product)
            status, page = client.get("/owner")
            self.assertEqual(status, 200)
            self.assertIn(f'dir="{way}"', page)
            self.assertIn(word, page)
            self.assertIn('autocomplete="current-password"', page)
            self.assertIn("frame-ancestors 'none'", client.last.getheader("Content-Security-Policy"))
        with self.assertRaises(ValueError):
            M.OwnerAccess(os.path.join(self.folder, "x"), lang="fr")
        for texts in M._TEXTS.values():
            self.assertEqual(set(texts), set(M._TEXTS["he"]))


class Secrets(Base):
    def test_no_ticket_code_or_password_is_printed_or_kept_readable(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            ticket, password, member_password = self.ticket(), random_password(), random_password()
            admin = self.client()
            self.assertEqual(admin.post("/owner/claim", {"ticket": ticket, "name": "Dana", "password": password})[0], 200)
            code = self.code_for(admin)
            self.assertEqual(self.client().post("/owner/join", {"code": code, "name": "Noa", "password": member_password})[0], 201)
            self.client().post("/owner/signin", {"name": "Noa", "password": member_password})
            time.sleep(0.2)
        with open(os.path.join(self.root, "access.db"), "rb") as file:
            stored = file.read()
        self.assertIn("POST /owner/claim", out.getvalue())
        for secret in (ticket, password, member_password, code, code.replace("-", "")[4:], admin.cookie.split("=")[1]):
            self.assertNotIn(secret, out.getvalue())
            self.assertNotIn(secret.encode(), stored)


class CommandLine(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.env = {**os.environ, "DATA_DIR": self.folder}

    def test_a_script_cannot_make_an_administrator(self):
        for word in ("admin", "reset"):
            run = subprocess.run([sys.executable, str(MODULE), word], input="Dana\n" + random_password() + "\n",
                                 capture_output=True, text=True, env=self.env, timeout=60)
            self.assertEqual(run.returncode, 2, run.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.folder, "owner-access")))

    def terminal(self, word, answers):
        """The command in a real terminal: (exit code, what it showed)."""
        import pty
        pid, fd = pty.fork()
        if pid == 0:
            os.execve(sys.executable, [sys.executable, str(MODULE), word], self.env)
        shown, waiting = b"", list(answers)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            try:
                piece = os.read(fd, 1000)
            except OSError:
                break
            if not piece:
                break
            shown += piece
            if waiting and re.search(rb": $", shown):
                time.sleep(0.2)                                   # getpass turns the echo off after its prompt
                os.write(fd, waiting.pop(0).encode() + b"\n")
                shown += b"|"
        _, status = os.waitpid(pid, 0)
        os.close(fd)
        return os.waitstatus_to_exitcode(status), shown.decode(errors="replace")

    def test_the_owner_of_a_copy_makes_and_resets_the_administrator(self):
        first, second = random_password(), random_password()
        code, shown = self.terminal("admin", ["Dana", first, first])
        self.assertEqual(code, 0, shown)
        self.assertNotIn(first, shown)
        self.assertEqual(self.terminal("admin", [])[0], 1)
        code, shown = self.terminal("reset", [second, second])
        self.assertEqual(code, 0, shown)
        access = M.OwnerAccess(os.path.join(self.folder, "owner-access"))
        with access._db() as db:
            stored = db.execute("SELECT password FROM users").fetchone()[0]
        self.assertTrue(access._matches(second, stored))
        self.assertFalse(access._matches(first, stored))


if __name__ == "__main__":
    unittest.main()
