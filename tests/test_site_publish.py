"""Warehouse 131 (publish to a real address), the parts that need no database: the address rules, the snapshot and its
eligibility, the customer's sentences, the flag, the live check and the unconfigured refusal. Real production-row content
(tests/site_publish_fixture.py). The stateful acceptance (200, hashes, failure, unpublish) is tests/test_site_publish_pg.py."""
from __future__ import annotations

import hashlib
import re
import unittest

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
        self.assertEqual(sorted(self.snap.files), ['/index.html'])         # no app.py, no tests, no .omni, no content/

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

    def test_the_bounds_hold(self):
        many = {f'public/p{i}.txt': 'x' for i in range(snapshot.MAX_FILES + 1)}
        self._refused({**self.repo, **many}, 'too_many_files')
        self._refused({**self.repo, 'public/big.txt': 'x' * (snapshot.MAX_BYTES + 1)}, 'too_large')


class _Stub:
    """Only what serve() reads: one site row. The rule under test is serve's, not the database's."""

    def __init__(self, state, live='rel_x'):
        from omni_prod.site_publish.store import Site
        self.site = Site(id='site_x', project_id='p', account_id='a', name='shop', state=state, live_release_id=live, tier='content')

    def site_by_name(self, name):
        return self.site if name == 'shop' else None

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


class TheSentences(unittest.TestCase):
    BANNED = re.compile(r'\b(deploy\w*|server|domain|dns|hosting|version|build|url|link)\b|שרת|דומיין|אחסון|גרסה|בילד|פריסה|לינק|קישור',
                        re.I)

    def test_no_technical_term_reaches_the_customer_in_either_language(self):
        for code, pair in W.WORDS.items():
            for lang, text in zip(W.LANGS, pair):
                self.assertIsNone(self.BANNED.search(text), f'{code}/{lang}: {text}')

    def test_every_failure_says_what_to_do(self):
        for code in ('failed_nothing_live', 'failed_site_kept', 'busy', 'not_ready', 'not_approved', 'not_a_content_site',
                     'secrets', 'not_configured', 'suspended', 'name_required', 'name_taken', 'name_not_allowed',
                     'name_reserved', 'name_locked'):
            he, en = W.say(code, 'he'), W.say(code, 'en')
            self.assertTrue(he.strip() and en.strip(), code)
        self.assertIn('אפשר לנסות שוב', W.say('failed_nothing_live'))
        self.assertIn('אפשר לנסות שוב', W.say('failed_site_kept'))
        self.assertIn('exactly as it was', W.say('failed_site_kept', 'en'))

    def test_an_unknown_language_is_an_error(self):
        with self.assertRaises(ValueError):
            W.say('published', 'fr')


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
               'OMNI_S3_SECRET_KEY': 's'}
        for bad in ('https://example.net', '*.example.net', 'example.net:443', 'localhost', 'a b.net'):
            with self.assertRaises(ValueError, msg=bad):
                C.load({**env, 'OMNI_SITES_DOMAIN': bad})
        self.assertEqual(C.load({**env, 'OMNI_SITES_DOMAIN': 'Sites.Example.NET.'}).address('shop'),
                         'https://shop.sites.example.net/')


class TheLiveCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.snap = snapshot.build(content_repository(), version_id='v1', repository_sha256='a' * 64)
        cls.page = cls.snap.files['/index.html']

    def run_check(self, fetch, **kw):
        return live.check(self.snap.manifest, 'https://shop.sites.example.net/', fetch, **kw)

    def test_the_address_is_read_back_by_hash(self):
        asked = []

        def fetch(url):
            asked.append(url)
            return 200, self.page
        out = self.run_check(fetch)
        self.assertTrue(out['ok'], out)
        self.assertEqual(asked, ['https://shop.sites.example.net/', 'https://shop.sites.example.net/index.html'])
        self.assertEqual({f['sha256'] for f in out['files']}, {sha(self.page)})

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


if __name__ == '__main__':
    unittest.main()
