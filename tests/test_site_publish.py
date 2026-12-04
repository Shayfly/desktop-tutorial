"""Warehouse 131 (publish to a real address), the parts that need no database: the address rules, the snapshot and its
eligibility, the customer's sentences, the flag, the live check and the unconfigured refusal. Real production-row content
(tests/site_publish_fixture.py). The stateful acceptance (200, hashes, failure, unpublish) is tests/test_site_publish_pg.py."""
from __future__ import annotations

import hashlib
import os
import re
import sys
import unittest
from urllib.parse import urlsplit

# the fixture sits beside this file: a run that does not put tests/ on the path (the one-process W run) must still find it
sys.path.insert(0, os.path.dirname(__file__))
from site_publish_fixture import content_repository

from omni_prod.site_publish import config as C
from omni_prod.site_publish import live, names, snapshot
from omni_prod.site_publish import words as W

RESERVED = [('www', 'exact'), ('admin', 'exact'), ('prv-', 'prefix'), ('148ai', 'contains')]


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


class Names(unittest.TestCase):
    def test_reserved_names_are_refused_in_every_spelling(self):
        for raw in ('admin', 'Admin', 'ADMIN.', ' admin ', 'prv-abc', 'PRV-abc', 'my148aishop', 'My148AI-shop.'):
            with self.assertRaises(names.NameRefused, msg=raw) as ctx:
                names.check(raw, RESERVED)
            self.assertEqual(ctx.exception.code, 'reserved', raw)

    def test_the_rules_of_a_name(self):
        for ok in ('noa-hair', 'abc', 'a1b', 'x' * 40):
            self.assertEqual(names.check(ok, RESERVED), ok)
        for bad in ('ab', 'x' * 41, '1abc', '-abc', 'abc-', 'a--b', 'שלום', 'a b', 'a_b', 'xn--abc', ''):
            with self.assertRaises(names.NameRefused, msg=bad) as ctx:
                names.check(bad, RESERVED)
            self.assertEqual(ctx.exception.code, 'not_allowed', bad)

    def test_an_unknown_kind_is_an_error_not_free(self):
        with self.assertRaises(ValueError):
            names.is_reserved('shop', [('shop', 'regex')])


class TheSnapshot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = content_repository()
        cls.snap = snapshot.build(cls.repo, version_id='v1', repository_sha256='a' * 64)

    def test_the_served_bytes_are_the_approved_files_bytes(self):
        page = self.repo['public/index.html'].encode('utf-8')
        self.assertEqual(self.snap.files['/index.html'], page)
        entry = {e['path']: e for e in self.snap.manifest['files']}['/index.html']
        self.assertEqual((entry['sha256'], entry['size']), (sha(page), len(page)))
        self.assertEqual(sha(self.snap.manifest_bytes), self.snap.manifest_sha256)

    def test_nothing_but_the_public_folder_is_served(self):
        # no app.py, no tests, no .omni, no content/; the page's own scripts (the route's motion: GSAP, ScrollTrigger and
        # motion.js, under public/assets/) are in the public folder and are served as the approved bytes
        self.assertEqual(sorted(self.snap.files), ['/assets/ScrollTrigger.min.js', '/assets/gsap.min.js', '/assets/menu.css', '/assets/menu.js',
                                                   '/assets/motion.js', '/index.html'])

    def test_the_same_files_give_the_same_manifest(self):
        again = snapshot.build(dict(reversed(list(self.repo.items()))), version_id='v1', repository_sha256='a' * 64)
        self.assertEqual(again.manifest_sha256, self.snap.manifest_sha256)

    def test_a_different_page_is_a_different_manifest(self):
        other = snapshot.build(content_repository(title_suffix=' 2'), version_id='v2', repository_sha256='b' * 64)
        self.assertNotEqual(other.manifest_sha256, self.snap.manifest_sha256)

    def _refused(self, repo, code):
        with self.assertRaises(snapshot.Ineligible) as ctx:
            snapshot.build(repo, version_id='v', repository_sha256='c' * 64)
        self.assertEqual(ctx.exception.code, code)
        return ctx.exception

    def test_a_site_that_is_not_a_content_site_is_refused(self):
        repo = dict(self.repo)
        del repo['content/site.json']
        self._refused(repo, 'not_a_content_site')
        self._refused({'index.html': '<!doctype html><title>x</title>', 'app.py': 'print(1)'}, 'not_a_content_site')

    def test_a_page_that_sends_data_to_its_own_address_is_refused(self):
        page = self.repo['public/index.html']
        for body, code in (('<form method="post" action="/send"><input name="a"></form>', 'form_to_own_address'),
                           ('<form><input name="q"></form>', 'form_to_own_address'),
                           ('<form action="http://example.com/x"></form>', 'form_to_own_address'),
                           ('<script>fetch("/api/x")</script>', 'page_sends_data'),
                           ('<script>var r = new XMLHttpRequest()</script>', 'page_sends_data'),
                           ('<script>navigator.sendBeacon("/b")</script>', 'page_sends_data')):
            self._refused({**self.repo, 'public/index.html': page.replace('</body>', body + '</body>', 1)}, code)

    def test_a_form_to_another_https_address_does_not_touch_ours(self):
        page = self.repo['public/index.html'].replace('</body>', '<form action="https://forms.example.com/f"></form></body>', 1)
        snapshot.build({**self.repo, 'public/index.html': page}, version_id='v', repository_sha256='c' * 64)

    def test_a_reference_to_a_file_the_snapshot_lacks_is_refused(self):
        page = self.repo['public/index.html'].replace('</body>', '<a href="/api/orders">x</a></body>', 1)
        self._refused({**self.repo, 'public/index.html': page}, 'dangling_reference')

    def test_a_missing_page_and_a_file_that_is_not_a_document_are_refused(self):
        repo = {k: v for k, v in self.repo.items() if k != 'public/index.html'}
        self._refused(repo, 'no_page')
        self._refused({**self.repo, 'public/server.py': 'x = 1'}, 'unserved_file_type')
        self._refused({**self.repo, 'public/.env': 'x'}, 'unsafe_path')

    def test_every_refusal_names_the_file_or_reference_at_fault(self):
        """Review 2026-11-28 (finding 5): a dangling reference, an unserved type, an unsafe path, a bound: each carries what the
        customer's sentence names, never a blank."""
        page = self.repo['public/index.html']
        got = {
            'dangling_reference': self._refused({**self.repo, 'public/index.html': page.replace(
                '</body>', '<img src="/img/missing.png"></body>', 1)}, 'dangling_reference'),
            'unserved_file_type': self._refused({**self.repo, 'public/photo.png': 'x'}, 'unserved_file_type'),
            'unsafe_path': self._refused({**self.repo, 'public/.env': 'x'}, 'unsafe_path'),
            'form_to_own_address': self._refused({**self.repo, 'public/index.html': page.replace(
                '</body>', '<form action="/send"></form></body>', 1)}, 'form_to_own_address'),
            'page_sends_data': self._refused({**self.repo, 'public/app.js': 'fetch("/x")'}, 'page_sends_data'),
            'too_many_files': self._refused({**self.repo, **{f'public/p{i}.txt': 'x' for i in range(snapshot.MAX_FILES + 1)}},
                                            'too_many_files'),
            'too_large': self._refused({**self.repo, 'public/big.txt': 'x' * (snapshot.MAX_BYTES + 1)}, 'too_large'),
        }
        self.assertEqual({k: v.what for k, v in got.items()}, {
            'dangling_reference': '/img/missing.png', 'unserved_file_type': '/photo.png', 'unsafe_path': '/.env',
            'form_to_own_address': '/index.html', 'page_sends_data': '/app.js',
            'too_many_files': str(snapshot.MAX_FILES), 'too_large': str(snapshot.MAX_BYTES // (1024 * 1024))})
        for code, exc in got.items():
            for lang in W.LANGS:
                self.assertIn(exc.what, W.say(code, lang, what=exc.what), (code, lang))

    def test_every_code_the_snapshot_can_raise_has_its_own_sentence(self):
        """The codes are read from the source of snapshot.py, so a new Ineligible code without words fails here."""
        import inspect
        raised = set(re.findall(r"Ineligible\('([a-z_]+)'", inspect.getsource(snapshot)))
        self.assertEqual(raised, set(W.INELIGIBLE))
        he = [W.WORDS[c][0] for c in W.INELIGIBLE]
        self.assertEqual(len(set(he)), len(he), 'two codes share one Hebrew sentence')

    def test_the_bounds_hold(self):
        many = {f'public/p{i}.txt': 'x' for i in range(snapshot.MAX_FILES + 1)}
        self._refused({**self.repo, **many}, 'too_many_files')
        self._refused({**self.repo, 'public/big.txt': 'x' * (snapshot.MAX_BYTES + 1)}, 'too_large')


class _Stub:
    """Only what serve() reads: one site row. The rule under test is serve's, not the database's."""

    def __init__(self, state, live='rel_x'):
        from omni_prod.site_publish.store import Site
        self.site = Site(id='site_x', project_id='p', owner_project_id='prj_x', account_id='a', name='shop', state=state,
                         live_release_id=live, tier='content')

    def site_for_serving(self, name):
        return (self.site, False) if name == 'shop' else (None, False)

    def release(self, _id):
        raise AssertionError('a site that is not published must be answered before any release is read')


class WhatAVisitorIsTold(unittest.TestCase):
    def test_a_state_nobody_knows_is_not_read_as_published(self):
        from omni_prod.site_publish import serve
        for state in ('weird', 'draft', 'failed', 'unpublished', 'suspended', 'PUBLISHED', ''):
            status, headers, _ = serve.serve(_Stub(state), None, 'shop.sites.example.net', '/', 'sites.example.net')
            self.assertEqual((status, headers['Cache-Control']), (404, 'no-store'), state)

    def test_a_published_site_without_a_live_release_is_down(self):
        from omni_prod.site_publish import serve
        self.assertEqual(serve.serve(_Stub('published', live=None), None, 'shop.sites.example.net', '/', 'sites.example.net')[0], 404)

    def test_the_host_is_read_with_a_trailing_dot_a_port_and_upper_case(self):
        from omni_prod.site_publish import serve
        for host in ('shop.sites.example.net', 'SHOP.sites.example.net.', 'shop.sites.example.net:443', 'shop.sites.example.net.:8443',
                     ' Shop.Sites.Example.Net:80 '):
            self.assertEqual(serve.label_of(host, 'sites.example.net'), 'shop', host)
        for host in ('', 'sites.example.net', 'a.shop.sites.example.net', 'shop.sites.example.net:x', 'shop.other.net',
                     'shop.sites.example.net.evil.com', '.sites.example.net'):
            self.assertIsNone(serve.label_of(host, 'sites.example.net'), host)

    def test_a_store_failure_is_logged_and_answered_502_but_a_missing_migration_is_not_hidden(self):
        from omni_prod.site_publish import serve
        from omni_prod.site_publish.store import SiteStoreMissing

        class Down:
            def site_for_serving(self, name):
                raise ConnectionError('database unreachable')

        with self.assertLogs('omni_prod.site_publish.serve', 'ERROR') as logs:
            status, headers, _ = serve.serve(Down(), None, 'shop.sites.example.net', '/', 'sites.example.net')
        self.assertEqual((status, headers['Cache-Control']), (502, 'no-store'))
        self.assertTrue(any('ConnectionError' in line for line in logs.output), logs.output)

        class NoTables:
            def site_for_serving(self, name):
                raise SiteStoreMissing('migration 051_published_sites is not applied')

        with self.assertRaises(SiteStoreMissing):
            serve.serve(NoTables(), None, 'shop.sites.example.net', '/', 'sites.example.net')

    def test_a_site_of_a_deleted_project_or_account_is_gone_whatever_its_own_state_says(self):
        from omni_prod.site_publish import serve
        stub = _Stub('published')
        stub.site_for_serving = lambda name: (stub.site, True)
        status, headers, body = serve.serve(stub, None, 'shop.sites.example.net', '/', 'sites.example.net')
        self.assertEqual((status, headers['Cache-Control']), (410, 'no-store'))
        self.assertIn('הוסר'.encode(), body)


class TheSentences(unittest.TestCase):
    BANNED = re.compile(r'\b(deploy\w*|server|domain|dns|hosting|version|build|url|link)\b|שרת|דומיין|אחסון|גרסה|בילד|פריסה|לינק|קישור'
                        r'|خادم|سيرفر|نطاق|دومين|استضافة|إصدار|نسخة|رابط|بناء', re.I)

    def test_no_technical_term_reaches_the_customer_in_any_language(self):
        for code, texts in W.WORDS.items():
            self.assertEqual(len(texts), len(W.LANGS), f'{code}: a sentence is missing in a language')
            for lang, text in zip(W.LANGS, texts):
                self.assertIsNone(self.BANNED.search(text), f'{code}/{lang}: {text}')

    def test_every_code_has_arabic_and_it_is_arabic(self):
        self.assertEqual(W.LANGS, ('he', 'en', 'ar'))
        for code in W.WORDS:
            ar = W.WORDS[code][2]
            self.assertTrue(re.search(r'[\u0600-\u06FF]', ar), code)
            self.assertFalse(re.search(r'[A-Za-z]{4,}', ar.replace('{what}', '').replace('SVG', '')), f'{code}: {ar}')

    def test_a_sentence_that_names_a_file_refuses_a_blank(self):
        with self.assertRaises(ValueError):
            W.say('dangling_reference', 'he')
        self.assertIn('/img/x.png', W.say('dangling_reference', 'ar', what='/img/x.png'))
        self.assertEqual(set(W.both('too_large', '10')), {'message', 'message_en', 'message_ar'})

    def test_every_failure_says_what_to_do(self):
        for code in ('failed_nothing_live', 'failed_site_kept', 'busy', 'not_ready', 'not_approved', 'not_a_content_site',
                     'secrets', 'not_configured', 'suspended', 'name_required', 'name_taken', 'name_not_allowed',
                     'name_reserved', 'name_locked', 'name_taken_none', 'request_invalid', 'project_gone', 'project_archived',
                     'visitor_gone'):
            he, en, ar = W.say(code, 'he'), W.say(code, 'en'), W.say(code, 'ar')
            self.assertTrue(he.strip() and en.strip() and ar.strip(), code)
        self.assertIn('אפשר לנסות שוב', W.say('failed_nothing_live'))
        self.assertIn('אפשר לנסות שוב', W.say('failed_site_kept'))
        self.assertIn('exactly as it was', W.say('failed_site_kept', 'en'))

    def test_an_unknown_language_is_an_error(self):
        with self.assertRaises(ValueError):
            W.say('published', 'fr')

    def test_the_sentence_of_a_dangling_reference_is_not_the_one_about_visitors_details(self):
        for code in W.INELIGIBLE:
            if code in ('form_to_own_address', 'not_a_content_site'):
                continue
            self.assertNotIn('פרטים של מבקרים', W.WORDS[code][0], code)
            self.assertNotIn("visitors' details", W.WORDS[code][1], code)


class TheFlag(unittest.TestCase):
    def test_off_by_default_and_a_value_nobody_knows_raises(self):
        self.assertFalse(C.flag({}))
        self.assertFalse(C.flag({'OMNI_SITE_PUBLISH': 'off'}))
        self.assertTrue(C.flag({'OMNI_SITE_PUBLISH': 'on'}))
        with self.assertRaises(ValueError):
            C.flag({'OMNI_SITE_PUBLISH': 'maybe'})

    def test_unconfigured_names_what_is_missing_and_never_a_value(self):
        with self.assertRaises(C.SitesNotConfigured) as ctx:
            C.load({})
        self.assertEqual(ctx.exception.missing, ['OMNI_SITE_PUBLISH'])
        with self.assertRaises(C.SitesNotConfigured) as ctx:
            C.load({'OMNI_SITE_PUBLISH': '1', 'OMNI_S3_BUCKET': 'secret-bucket-name'})
        self.assertEqual(ctx.exception.missing, ['OMNI_SITES_DOMAIN', 'OMNI_S3_ENDPOINT', 'OMNI_S3_ACCESS_KEY', 'OMNI_S3_SECRET_KEY'])
        self.assertNotIn('secret-bucket-name', str(ctx.exception))

    def test_a_domain_that_is_not_a_plain_host_name_is_refused(self):
        env = {'OMNI_SITE_PUBLISH': '1', 'OMNI_S3_ENDPOINT': 'e', 'OMNI_S3_BUCKET': 'b', 'OMNI_S3_ACCESS_KEY': 'k',
               'OMNI_S3_SECRET_KEY': 's', 'OMNI_ALLOWED_ORIGINS': 'https://app.example.org'}
        for bad in ('https://example.net', '*.example.net', 'example.net:443', 'localhost', 'a b.net'):
            with self.assertRaises(ValueError, msg=bad):
                C.load({**env, 'OMNI_SITES_DOMAIN': bad})
        self.assertEqual(C.load({**env, 'OMNI_SITES_DOMAIN': 'Sites.Example.NET.'}).address('shop'),
                         'https://shop.sites.example.net/')

    ENV = {'OMNI_SITE_PUBLISH': '1', 'OMNI_S3_ENDPOINT': 'e', 'OMNI_S3_BUCKET': 'b', 'OMNI_S3_ACCESS_KEY': 'k',
           'OMNI_S3_SECRET_KEY': 's', 'OMNI_ALLOWED_ORIGINS': 'https://app.example.org'}

    def test_the_guard_does_not_fail_open_when_no_platform_host_is_set(self):
        """Review 2026-11-28: the sites app runs in its own project; with no platform variable the old guard passed
        'sites.148ai.com' and '148ai.com'. The platform's own domains are fixed, and 'nothing known' is a refusal."""
        bare = {k: v for k, v in self.ENV.items() if k != 'OMNI_ALLOWED_ORIGINS'}
        for bad in ('sites.148ai.com', '148ai.com', 'x.148ailabs.com', '148ailabs.com', '148aiv28.vercel.app', 'a.148aiv28.vercel.app'):
            for env in (bare, {**bare, 'OMNI_ALLOWED_ORIGINS': 'https://app.example.org'}):
                with self.assertRaises(ValueError, msg=(bad, env.get('OMNI_ALLOWED_ORIGINS'))):
                    C.load({**env, 'OMNI_SITES_DOMAIN': bad})
        with self.assertRaises(ValueError) as ctx:
            C.load({**bare, 'OMNI_SITES_DOMAIN': 'sites.example.net'})
        self.assertIn('OMNI_ALLOWED_ORIGINS', str(ctx.exception))
        self.assertEqual(C.load({**self.ENV, 'OMNI_SITES_DOMAIN': 'sites.example.net'}).domain, 'sites.example.net')

    def test_a_sites_domain_that_shares_a_site_with_the_platform_is_refused_at_load(self):
        """Review 2026-11-28 (finding 2): customer JavaScript on a sibling subdomain of the platform can set a cookie for the
        shared parent (session fixation). Refused: equal, a parent, a child, a sibling under one registrable domain, a bare
        public suffix, for every platform host variable."""
        platform = {'OMNI_ALLOWED_ORIGINS': 'https://app.148ai.com, https://148ai.vercel.app',
                    'PREVIEW_DOMAIN_TEMPLATE': 'https://{preview_id}.preview.148ai.test'}
        for bad in ('148ai.com', 'sites.148ai.com', 'app.148ai.com', 'x.y.148ai.com', '148ai.vercel.app', 'sites.148ai.vercel.app',
                    'preview.148ai.test', 'sites.148ai.test', 'vercel.app', 'co.il', 'github.io', 'pages.dev', 'netlify.app',
                    'web.app', 'onrender.com'):
            with self.assertRaises(ValueError, msg=bad):
                C.load({**self.ENV, **platform, 'OMNI_SITES_DOMAIN': bad})
        for var, value, bad in (('OMNI_PUBLIC_BASE_URL', 'https://www.example.org/', 'sites.example.org'),
                                ('VERCEL_URL', '148ai-abc.vercel.app', '148ai-abc.vercel.app'),
                                ('OMNI_ALLOWED_ORIGINS', 'https://shop.example.co.il', 'sites.example.co.il')):
            with self.assertRaises(ValueError, msg=bad):
                C.load({**self.ENV, var: value, 'OMNI_SITES_DOMAIN': bad})
        for fine in ('sites.example.net', 'customer-sites.example.net', '148sites.com', 'x.vercel.app'):
            self.assertEqual(C.load({**self.ENV, **platform, 'OMNI_SITES_DOMAIN': fine}).domain, fine)

    def test_the_refusal_names_the_variable_and_prints_no_secret(self):
        with self.assertRaises(ValueError) as ctx:
            C.load({**self.ENV, 'OMNI_ALLOWED_ORIGINS': 'https://app.example.org', 'OMNI_SITES_DOMAIN': 'sites.example.org'})
        self.assertIn('OMNI_ALLOWED_ORIGINS', str(ctx.exception))
        self.assertNotIn('OMNI_S3_SECRET_KEY', str(ctx.exception))

    def test_registrable_reads_the_listed_multi_label_suffixes_longest_first(self):
        for host, want in (('a.b.148ai.vercel.app', '148ai.vercel.app'), ('x.co.il', 'x.co.il'), ('a.b.example.net', 'example.net'),
                           ('vercel.app', 'vercel.app'), ('a.example.co.uk', 'example.co.uk'), ('s.user.github.io', 'user.github.io')):
            self.assertEqual(C.registrable(host), want, host)

    def test_the_public_app_may_use_its_own_read_only_keys_and_a_half_pair_is_an_error(self):
        site = {k: v for k, v in self.ENV.items() if k not in ('OMNI_S3_ACCESS_KEY', 'OMNI_S3_SECRET_KEY')}
        site['OMNI_SITES_DOMAIN'] = 'sites.example.net'
        with self.assertRaises(C.SitesNotConfigured) as ctx:
            C.load(site, role='sites')
        self.assertEqual(ctx.exception.missing, ['OMNI_S3_ACCESS_KEY', 'OMNI_S3_SECRET_KEY'])
        ok = {**site, 'OMNI_SITES_S3_ACCESS_KEY': 'ro', 'OMNI_SITES_S3_SECRET_KEY': 'ro-secret'}
        self.assertEqual(C.load(ok, role='sites').domain, 'sites.example.net')
        self.assertEqual(C.s3_keys(ok, 'sites'), ('ro', 'ro-secret', True))
        self.assertEqual(C.s3_keys({**ok, 'OMNI_S3_ACCESS_KEY': 'rw', 'OMNI_S3_SECRET_KEY': 'rw-secret'}, 'control'),
                         ('rw', 'rw-secret', False))                            # the control plane never takes the narrow key
        with self.assertRaises(C.SitesNotConfigured) as ctx:
            C.load({**site, 'OMNI_SITES_S3_ACCESS_KEY': 'ro'}, role='sites')
        self.assertEqual(ctx.exception.missing, ['OMNI_SITES_S3_SECRET_KEY'])


class TheLiveCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.snap = snapshot.build(content_repository(), version_id='v1', repository_sha256='a' * 64)
        cls.page = cls.snap.files['/index.html']

    def run_check(self, fetch, **kw):
        return live.check(self.snap.manifest, 'https://shop.sites.example.net/', fetch, release_id='rel_' + 'a' * 24, **kw)

    def test_the_address_is_read_back_by_hash(self):
        asked = []

        def fetch(url):
            asked.append(url)
            path = urlsplit(url).path
            return 200, self.snap.files['/index.html' if path == '/' else path]      # the store serves each file's own bytes
        out = self.run_check(fetch)
        self.assertTrue(out['ok'], out)
        q = '?release=rel_' + 'a' * 24
        base = 'https://shop.sites.example.net'
        self.assertEqual(asked, [f'{base}/{q}'] + [f'{base}{path}{q}' for path in sorted(self.snap.files)])   # every file, not only the page
        self.assertEqual({f['sha256'] for f in out['files']}, {sha(b) for b in self.snap.files.values()})

    def test_a_different_byte_a_refusal_and_a_dead_network_are_all_failures(self):
        for fetch, reason in ((lambda u: (200, self.page + b' '), 'bytes_differ'), (lambda u: (404, b'no'), 'status'),
                              (lambda u: (503, self.page), 'status')):
            out = self.run_check(fetch)
            self.assertFalse(out['ok'])
            self.assertEqual(out['reason'], reason)

        def dead(url):
            raise ConnectionError('x')
        out = self.run_check(dead)
        self.assertEqual((out['ok'], out['reason']), (False, 'unreachable'))

    def test_the_check_has_a_deadline(self):
        ticks = iter([0.0, 100.0, 200.0, 300.0])
        out = self.run_check(lambda u: (200, self.page), deadline_s=5, clock=lambda: next(ticks))
        self.assertEqual((out['ok'], out['reason']), (False, 'deadline'))

    def test_only_https_is_fetched(self):
        with self.assertRaises(ValueError):
            live.fetch_https('http://shop.sites.example.net/')


def _have_fastapi():
    import importlib.util
    return importlib.util.find_spec('fastapi') is not None


@unittest.skipUnless(_have_fastapi(), 'needs fastapi (the sites app)')
class TheSitesApp(unittest.TestCase):
    """The public app's own refusals and credentials (review 2026-11-28, findings 3 and the nits): a missing migration and an
    unknown flag value answer 503, never 500; the app logs that it runs with full credentials, and takes narrow ones."""

    def setUp(self):
        import os

        from fastapi.testclient import TestClient

        from omni_prod import sites_app
        self.sites_app, self.os = sites_app, os
        self.saved = dict(os.environ)
        for name in list(os.environ):
            if name.startswith(('OMNI_S3', 'OMNI_SITE', 'OMNI_DATABASE', 'OMNI_ALLOWED', 'OMNI_PUBLIC', 'PREVIEW_DOMAIN', 'VERCEL')):
                del os.environ[name]
        sites_app._state.clear()
        self.client = TestClient(sites_app.app, raise_server_exceptions=False)   # a crash is a 500 answer, not an exception

    def tearDown(self):
        self.sites_app._state.clear()
        self.os.environ.clear()
        self.os.environ.update(self.saved)

    def env(self, **extra):
        self.os.environ.update({'OMNI_SITE_PUBLISH': '1', 'OMNI_SITES_DOMAIN': 'sites.example.net', 'OMNI_S3_ENDPOINT': 'https://s3.example',
                                'OMNI_S3_BUCKET': 'b', 'OMNI_S3_ACCESS_KEY': 'rw-key', 'OMNI_S3_SECRET_KEY': 'rw-secret',
                                'OMNI_DATABASE_URL': 'postgresql://u:p@127.0.0.1:1/x',
                                'OMNI_ALLOWED_ORIGINS': 'https://app.example.org', **extra})

    def test_an_unknown_flag_value_is_a_503_naming_it_not_a_500(self):
        self.os.environ['OMNI_SITE_PUBLISH'] = 'maybe'
        r = self.client.get('/', headers={'host': 'x.sites.example.net'})
        self.assertEqual((r.status_code, r.headers['cache-control']), (503, 'no-store'))
        self.assertIn('OMNI_SITE_PUBLISH', r.text)

    def test_a_sites_domain_shared_with_the_platform_is_a_503_not_a_500(self):
        self.env(OMNI_ALLOWED_ORIGINS='https://app.example.net', OMNI_SITES_DOMAIN='sites.example.net')
        r = self.client.get('/', headers={'host': 'x.sites.example.net'})
        self.assertEqual(r.status_code, 503)
        self.assertIn('registrable domain', r.text)

    def test_a_database_without_migration_051_answers_503_naming_it(self):
        self.env()
        from omni_prod.site_publish.store import SiteStoreMissing

        class NoTables:
            def site_for_serving(self, name):
                raise SiteStoreMissing('migration 051_published_sites is not applied (infra/postgres/051_published_sites.sql)')

        self.sites_app._state.update(store=NoTables(), objects=None, domain='sites.example.net')
        r = self.client.get('/', headers={'host': 'shop.sites.example.net'})
        self.assertEqual((r.status_code, r.headers['cache-control']), (503, 'no-store'))
        self.assertIn('051_published_sites', r.text)

    def test_the_app_says_loudly_that_it_runs_with_full_credentials_until_it_is_given_narrow_ones(self):
        self.env()
        report = self.sites_app.credential_report()
        self.assertEqual(len(report), 2)
        self.assertIn('FULL database credentials', report[0])
        self.assertIn('read/write object-store key', report[1])
        self.assertNotIn('rw-secret', ' '.join(report))
        self.assertNotIn('p@127', ' '.join(report))                          # no value, no DSN, ever
        with self.assertLogs('omni_prod.sites_app', 'WARNING') as logs:
            self.sites_app._log_credentials()
        self.assertEqual(len(logs.output), 2)
        self.env(OMNI_SITES_DATABASE_URL='postgresql://ro:p@127.0.0.1:1/x', OMNI_SITES_S3_ACCESS_KEY='ro', OMNI_SITES_S3_SECRET_KEY='ro-s')
        self.assertEqual(self.sites_app.credential_report(), [])

    def test_startup_logs_the_credential_warning_before_any_visitor(self):
        self.env()
        from fastapi.testclient import TestClient
        with self.assertLogs('omni_prod.sites_app', 'WARNING') as logs:
            with TestClient(self.sites_app.app):
                pass
        self.assertEqual(len(logs.output), 2)

    def test_the_narrow_database_and_key_are_the_ones_used_when_given(self):
        self.env(OMNI_SITES_DATABASE_URL='postgresql://ro:p@127.0.0.1:1/sitesdb', OMNI_SITES_S3_ACCESS_KEY='ro',
                 OMNI_SITES_S3_SECRET_KEY='ro-s')
        seen = {}

        import omni_prod.db as db
        import omni_prod.storage as storage

        class FakePool:
            def __init__(self, url):
                seen['url'] = url

        class FakeStore:
            def __init__(self, **kw):
                seen['s3'] = kw
        saved = db.DatabasePool, storage.S3ArtifactStore
        db.DatabasePool, storage.S3ArtifactStore = FakePool, FakeStore
        try:
            _store, _objects, domain = self.sites_app._wiring()
        finally:
            db.DatabasePool, storage.S3ArtifactStore = saved
        self.assertTrue(seen['url'].endswith('/sitesdb'))
        self.assertEqual((seen['s3']['access_key'], seen['s3']['secret_key']), ('ro', 'ro-s'))
        self.assertEqual(domain, 'sites.example.net')

    def test_without_the_narrow_ones_the_full_ones_are_used_and_that_is_logged(self):
        self.env()
        seen = {}
        import omni_prod.db as db
        import omni_prod.storage as storage
        saved = db.DatabasePool, storage.S3ArtifactStore
        db.DatabasePool = lambda url: seen.setdefault('url', url)
        storage.S3ArtifactStore = lambda **kw: seen.setdefault('s3', kw)
        try:
            with self.assertLogs('omni_prod.sites_app', 'WARNING') as logs:
                self.sites_app._wiring()
        finally:
            db.DatabasePool, storage.S3ArtifactStore = saved
        self.assertTrue(seen['url'].endswith('/x'))
        self.assertEqual(seen['s3']['access_key'], 'rw-key')
        self.assertEqual(len(logs.output), 2)


if __name__ == '__main__':
    unittest.main()
