"""Warehouse 155 (the owner, 2026-11-28: "סט אייקונים מורחב מאוד בבקשה"): the customer's channels with icons.

Real path: the registry (omni_prod/channels.py) and its vendored icons, the fact sheet of the owner's production brief
(tests/fixtures/site_content_bld_b0eb47a5.json, bld_b0eb47a5), the content route's render and the section library's HTML,
the site-content validation, and the intake (page_requirements, discovery.requirements_text, the conversation supervisor).
Nothing here is a double of a boundary. The flag OMNI_SITE_CHANNELS is off by default; with it off the page, the sheet
and the model's view are the ones main produced (pinned below, computed on main 9f1ea59 before this change)."""
import hashlib
import json
import os
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

from omni_prod import channel_icons as ICONS
from omni_prod import channels as CH
from omni_prod import discovery as d
from omni_prod import page_requirements as PR
from omni_prod.site_content import facts as Fx
from omni_prod.site_content import render as R
from omni_prod.site_content import validate as V

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = json.loads((ROOT / 'tests' / 'fixtures' / 'site_content_bld_b0eb47a5.json').read_text(encoding='utf-8'))
PROMPT = FIXTURE['prompt']
TITLES = {'services': 'תחומי התמחות', 'about': 'על המשרד', 'process': 'איך זה עובד', 'faq': 'שאלות נפוצות',
          'contact': 'צור קשר'}
ORDER = ['hero', 'services', 'about', 'process', 'faq', 'contact']
ON = {CH.FLAG: 'on'}
OFF = {CH.FLAG: 'off'}
# computed on main 9f1ea59 (the page of the production fixture, its sheet, and what the model sees), flag-less
MAIN_PAGE_SHA = '14bf0d038270c7bbece062480a5b84b155be30eb7a87e4976054b8da07b5a143'
MAIN_SHEET = 'a79988470eaf233499285e7828d70be434bd113ca915e19b8c04347b27b5d790'
MAIN_FOR_MODEL = '937bf1eed1a112cb49b24408c5adb0cdc0ff45220f22eaa5211eef4a1b785f25'
ASKED = ('whatsapp whatsapp_catalog phone sms email waze google_maps apple_maps moovit facebook messenger instagram threads '
         'tiktok youtube x linkedin telegram signal viber snapchat pinterest reddit discord twitch kick spotify apple_music '
         'apple_podcasts soundcloud bandcamp deezer youtube_music github gitlab behance dribbble medium substack tumblr '
         'vimeo patreon kofi linktree google_review tripadvisor yelp booking airbnb wolt tenbis bit paybox calendly zoom '
         'google_meet teams skype wechat line kakaotalk vk mastodon bluesky etsy ebay amazon app_store google_play steam '
         'itch rss website').split()

# a real address of every channel that has a host, for the table tests
SAMPLES = {
    'whatsapp': 'https://wa.me/972501234567', 'whatsapp_catalog': 'https://wa.me/c/972501234567',
    'waze': 'https://waze.com/ul?q=Herzl%2012', 'google_maps': 'https://www.google.com/maps/search/?api=1&query=x',
    'apple_maps': 'https://maps.apple.com/?q=x', 'moovit': 'https://moovitapp.com/tel-aviv-1/poi/x',
    'facebook': 'https://www.facebook.com/shopil.page', 'messenger': 'https://m.me/shopil.page',
    'instagram': 'https://www.instagram.com/shop_il/', 'threads': 'https://www.threads.com/@shop',
    'tiktok': 'https://www.tiktok.com/@shop', 'youtube': 'https://www.youtube.com/@shop', 'x': 'https://x.com/shop',
    'linkedin': 'https://www.linkedin.com/company/shop/', 'telegram': 'https://t.me/shop_il',
    'signal': 'https://signal.me/#p/+972501234567', 'viber': 'https://vb.me/shop', 'snapchat': 'https://www.snapchat.com/add/shop',
    'pinterest': 'https://www.pinterest.com/shop/', 'reddit': 'https://www.reddit.com/r/shop/',
    'discord': 'https://discord.gg/abcdef', 'twitch': 'https://www.twitch.tv/shopil', 'kick': 'https://kick.com/shop',
    'spotify': 'https://open.spotify.com/show/abc', 'apple_music': 'https://music.apple.com/il/album/x/1',
    'apple_podcasts': 'https://podcasts.apple.com/il/podcast/x/id1', 'soundcloud': 'https://soundcloud.com/shop',
    'bandcamp': 'https://shop.bandcamp.com/', 'deezer': 'https://www.deezer.com/artist/1',
    'youtube_music': 'https://music.youtube.com/channel/UC1', 'github': 'https://github.com/shop',
    'gitlab': 'https://gitlab.com/shop', 'behance': 'https://www.behance.net/shop', 'dribbble': 'https://dribbble.com/shop',
    'medium': 'https://medium.com/@shop', 'substack': 'https://shop.substack.com/', 'tumblr': 'https://shop.tumblr.com/',
    'vimeo': 'https://vimeo.com/shop', 'patreon': 'https://www.patreon.com/shop', 'kofi': 'https://ko-fi.com/shop',
    'linktree': 'https://linktr.ee/shop', 'google_review': 'https://g.page/r/CabCdEfGhIjKEAE/review',
    'tripadvisor': 'https://www.tripadvisor.co.il/Restaurant_Review-x.html', 'yelp': 'https://www.yelp.com/biz/shop',
    'booking': 'https://www.booking.com/hotel/il/x.html', 'airbnb': 'https://www.airbnb.com/rooms/1',
    'wolt': 'https://wolt.com/he/isr/tel-aviv/restaurant/x', 'tenbis': 'https://www.10bis.co.il/next/restaurants/menu/x',
    'bit': 'https://www.bitpay.co.il/app/me/x', 'paybox': 'https://payboxapp.page.link/x',
    'paypal': 'https://paypal.me/shop', 'calendly': 'https://calendly.com/shop', 'zoom': 'https://us02web.zoom.us/j/123456789',
    'google_meet': 'https://meet.google.com/abc-defg-hij', 'teams': 'https://teams.microsoft.com/l/meetup-join/x',
    'skype': 'https://join.skype.com/x', 'wechat': 'https://u.wechat.com/x', 'line': 'https://line.me/ti/p/~shop',
    'kakaotalk': 'https://open.kakao.com/o/abc', 'vk': 'https://vk.com/shop', 'mastodon': 'https://mastodon.social/@shop',
    'bluesky': 'https://bsky.app/profile/shop.bsky.social', 'etsy': 'https://www.etsy.com/shop/shop',
    'ebay': 'https://www.ebay.com/usr/shop', 'amazon': 'https://www.amazon.com/shop/shop',
    'app_store': 'https://apps.apple.com/il/app/x/id1', 'google_play': 'https://play.google.com/store/apps/details?id=x',
    'steam': 'https://store.steampowered.com/app/1', 'itch': 'https://shop.itch.io/', 'flickr': 'https://www.flickr.com/people/shop',
    'rss': 'https://shop.example.com/feed.xml', 'website': 'https://shop.example.com/', 'link': 'https://shop.example.com/x',
}
SAMPLES_TEL = {'phone': 'tel:+972501234567', 'sms': 'sms:+972501234567', 'email': 'mailto:office@shop.co.il'}


def with_env(**env):
    return mock.patch.dict(os.environ, env)


def customer_prompt(extra: str) -> str:
    head, sep, tail = PROMPT.partition('--- Approved project brief')
    return head + '\n' + extra + '\n' + sep + tail


def render(prompt=PROMPT, sheet=None):
    from tests.test_site_content_render import contract
    c = contract()
    sheet = sheet or Fx.fact_sheet(prompt)
    return R.render(FIXTURE['scripted_content'], sheet, c, expect_fp=c['fingerprint'], direction='formal', year='2026',
                    outline_titles=TITLES, order=ORDER, windows=())[0], sheet


class TheFlag(unittest.TestCase):
    def test_it_is_off_by_default(self):
        env = {k: v for k, v in os.environ.items() if k != CH.FLAG}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertFalse(CH.enabled())

    def test_on_and_off_are_read(self):
        with with_env(**ON):
            self.assertTrue(CH.enabled())
        with with_env(**OFF):
            self.assertFalse(CH.enabled())

    def test_an_unknown_value_raises_loudly_everywhere_it_is_read(self):
        for bad in ('1', 'true', 'On', '', 'accounts'):
            with with_env(**{CH.FLAG: bad}):
                with self.assertRaises(ValueError, msg=repr(bad)):
                    CH.enabled()
                with self.assertRaises(ValueError):
                    Fx.fact_sheet(PROMPT)
                with self.assertRaises(ValueError):
                    PR.profile_of('אתר לעסק')


class TheRegistry(unittest.TestCase):
    def test_it_holds_every_channel_the_owner_asked_for(self):
        self.assertEqual(sorted(set(ASKED) - set(CH.BY_ID)), [])
        self.assertGreaterEqual(len(CH.CHANNELS), 70)
        self.assertEqual(len({c.id for c in CH.CHANNELS}), len(CH.CHANNELS))

    def test_every_channel_has_names_and_an_inline_svg_icon(self):
        for c in CH.CHANNELS:
            self.assertTrue(c.he and c.en, c.id)
            svg = CH.icon_svg(c.icon)
            self.assertIn('viewBox="0 0 24 24"', svg)
            self.assertIn('aria-hidden="true"', svg)
            self.assertIn('currentColor', svg)
            self.assertNotRegex(svg, r'(?i)href|<image|<use|url\(|https?:')

    def test_a_brand_the_package_does_not_carry_has_a_glyph_never_an_invented_mark(self):
        for cid in ('linkedin', 'wolt', 'tenbis', 'bit', 'paybox', 'teams', 'skype', 'amazon', 'moovit', 'apple_maps'):
            self.assertNotIn(CH.BY_ID[cid].icon, ICONS.BRANDS, cid)
            self.assertIn(CH.BY_ID[cid].icon, CH.GLYPHS, cid)
            self.assertTrue(CH.BY_ID[cid].labelled, f'{cid}: a neutral glyph carries its name')
        self.assertEqual(ICONS.SOURCE['license'], 'CC0-1.0')
        self.assertEqual(ICONS.SOURCE['package'], 'simple-icons')

    def test_an_unknown_icon_raises(self):
        with self.assertRaises(KeyError):
            CH.icon_svg('no-such-icon')


class TheAddresses(unittest.TestCase):
    def test_every_sample_is_valid_for_its_channel_and_identified_by_its_host(self):
        self.assertEqual(sorted(set(SAMPLES) | set(SAMPLES_TEL) - set(CH.BY_ID)), sorted(SAMPLES))
        for cid, url in SAMPLES.items():
            self.assertEqual(CH.problems({'id': cid, 'url': url}), [], cid)
            if not CH.BY_ID[cid].open_host:
                self.assertEqual(CH.identify(url), cid, url)
        for cid, url in SAMPLES_TEL.items():
            self.assertEqual(CH.problems({'id': cid, 'url': url}), [], cid)

    def test_handles_numbers_and_bare_links_normalise_to_one_address(self):
        cases = [('instagram', '@shop_il', 'https://www.instagram.com/shop_il/'),
                 ('instagram', 'instagram.com/shop_il', 'https://instagram.com/shop_il'),
                 ('facebook', 'shopil.page', 'https://www.facebook.com/shopil.page'),
                 ('tiktok', '@shop', 'https://www.tiktok.com/@shop'), ('x', '@shop', 'https://x.com/shop'),
                 ('telegram', '050-1234567', 'https://t.me/+972501234567'),
                 ('whatsapp_catalog', '050-1234567', 'https://wa.me/c/972501234567'),
                 ('signal', '050-1234567', 'https://signal.me/#p/+972501234567'),
                 ('phone', '050-123-4567', 'tel:+972501234567'), ('sms', 'sms:0501234567', 'sms:+972501234567'),
                 ('email', 'office@shop.co.il', 'mailto:office@shop.co.il'),
                 ('bandcamp', 'shop', 'https://shop.bandcamp.com'), ('github', 'shop', 'https://github.com/shop'),
                 ('google_meet', 'abc-defg-hij', 'https://meet.google.com/abc-defg-hij')]
        for cid, raw, want in cases:
            self.assertEqual(CH.normalize(cid, raw)['url'], want, (cid, raw))

    def test_a_host_that_does_not_fit_the_channel_is_refused(self):
        for cid, url in (('instagram', 'https://www.facebook.com/shop'), ('instagram', 'https://instagram.com.evil.example/x'),
                         ('instagram', 'https://notinstagram.com/x'), ('facebook', 'https://example.com/shop'),
                         ('whatsapp_catalog', 'https://wa.me/972501234567'), ('google_review', 'https://g.page/x'),
                         ('tiktok', 'https://tiktok.com.attacker.io/@x'), ('waze', 'https://waze.example.org/ul')):
            self.assertIn('host_mismatch' if 'path' not in CH.problems({'id': cid, 'url': url})[0] else 'path_mismatch',
                          CH.problems({'id': cid, 'url': url}), (cid, url))
            with self.assertRaises(CH.ChannelError):
                CH.check({'id': cid, 'url': url})

    def test_only_https_tel_sms_and_mailto_are_addresses(self):
        for url in ('http://www.instagram.com/x', 'ftp://example.com/x', 'javascript:alert(1)', 'data:text/html,<b>x</b>',
                    'vbscript:x', 'file:///etc/passwd', 'viber://chat?number=1', '//www.instagram.com/x'):
            self.assertNotEqual(CH.problems({'id': 'link', 'url': url}), [], url)
        self.assertEqual(CH.problems({'id': 'phone', 'url': 'javascript:alert(1)'}), ['scheme_forbidden'])
        self.assertEqual(CH.problems({'id': 'website', 'url': 'data:text/html,x'}), ['scheme_forbidden'])
        for raw, code in (('http://example.com/x', 'not_https'), ('javascript:alert(1)', 'scheme_forbidden'),
                          ('data:text/html;base64,AAAA', 'scheme_forbidden'), ('tel:0501234567', 'wrong_scheme')):
            with self.assertRaises(CH.ChannelError) as caught:
                CH.normalize('link', raw)
            self.assertEqual(caught.exception.code, code, raw)

    def test_a_link_with_a_user_name_a_port_or_unsafe_characters_is_refused(self):
        for url in ('https://user:pw@www.instagram.com/x', 'https://www.instagram.com:8443/x',
                    'https://www.instagram.com/x"onmouseover="y', 'https://www.instagram.com/<b>', 'https://localhost/x',
                    'https://10.0.0.1/x', 'https://intranet.local/x', 'https://x.example/ y'):
            self.assertNotEqual(CH.problems({'id': 'link', 'url': url}), [], url)

    def test_a_label_is_plain_text(self):
        for label in ('<script>', 'a"b', 'x' * 41, '  ', 'a  b'):
            self.assertIn('label', CH.problems({'id': 'link', 'url': 'https://example.com/', 'label': label}), repr(label))
        self.assertEqual(CH.problems({'id': 'link', 'url': 'https://example.com/', 'label': 'הבלוג שלנו & עוד'}), [])
        self.assertEqual(CH.problems({'id': 'link', 'url': 'https://example.com/', 'extra': 1}), ['shape'])
        self.assertEqual(CH.problems({'id': 'nope', 'url': 'https://example.com/'}), ['unknown_channel'])

    def test_navigation_links_are_built_from_the_address(self):
        for cid in CH.NAVIGATION:
            url = CH.navigation_url(cid, 'דרך מנחם בגין 132, תל אביב')
            self.assertEqual(CH.problems({'id': cid, 'url': url}), [])
            self.assertIn('%D7%93', url)
        with self.assertRaises(KeyError):
            CH.navigation_url('instagram', 'x')


class TheCustomersWords(unittest.TestCase):
    TEXT = ('אינסטגרם: @cohen_law_il, פייסבוק: cohenlaw.il, https://www.tiktok.com/@cohenlaw, '
            'לינקדאין: https://www.linkedin.com/company/cohen-law/, יוטיוב youtube.com/@cohenlaw, טלגרם: @cohen_law_bot\n'
            'הבלוג שלנו: https://blog.cohen-law.co.il/ ; ויקיפדיה: https://he.wikipedia.org/wiki/x')

    def test_every_form_is_read_in_the_order_written(self):
        found = CH.extract(self.TEXT)
        self.assertEqual([e['id'] for e in found.entries],
                         ['instagram', 'facebook', 'tiktok', 'linkedin', 'youtube', 'telegram', 'website', 'link'])
        self.assertEqual(found.rejected, [])

    def test_a_channel_the_registry_does_not_know_is_the_generic_link_with_its_own_label(self):
        wiki = CH.extract(self.TEXT).entries[-1]
        self.assertEqual(wiki, {'id': 'link', 'url': 'https://he.wikipedia.org/wiki/x', 'label': 'ויקיפדיה'})
        bare = CH.extract('https://unknown-shop.example/page').entries
        self.assertEqual(bare, [{'id': 'link', 'url': 'https://unknown-shop.example/page', 'label': 'unknown-shop.example'}])

    def test_a_channel_named_without_an_address_is_reported_never_drawn_or_guessed(self):
        found = CH.extract('יש לנו אינסטגרם ופייסבוק, ואין לנו טיקטוק')
        self.assertEqual(found.entries, [])
        self.assertEqual(found.unresolved, ['facebook', 'instagram'])        # TikTok is negated: not a channel they have
        self.assertEqual(CH.extract('instagram: yes').entries, [])
        self.assertEqual(CH.extract('we are on instagram and facebook').entries, [])    # a name needs a colon or an @

    def test_a_written_address_that_is_not_valid_is_reported_with_its_reason(self):
        found = CH.extract('http://insecure.example.com/x javascript:alert(1) data:text/html,x')
        self.assertEqual(found.entries, [])
        self.assertEqual(sorted(r['code'] for r in found.rejected), ['not_https', 'scheme_forbidden', 'scheme_forbidden'])

    def test_more_than_the_limit_is_reported_not_dropped_silently(self):
        text = ' '.join(f'https://site{i}.example.com/' for i in range(CH.MAX_CHANNELS + 3))
        found = CH.extract(text)
        self.assertEqual(len(found.entries), CH.MAX_CHANNELS)
        self.assertEqual([r['code'] for r in found.rejected], ['too_many'] * 3)

    def test_what_is_written_back_is_read_back_unchanged(self):
        found = CH.extract(self.TEXT)
        self.assertEqual(CH.extract(CH.serialize(found.entries)).entries, found.entries)

    def test_an_email_address_is_not_taken_for_a_channel_link(self):
        self.assertEqual(CH.extract('office@instagram.com, info@shop.facebook.com').entries, [])

    def test_the_reader_says_none_for_a_business_with_no_channels(self):
        self.assertEqual(CH.reader('אין לנו רשתות חברתיות'), 'none')
        self.assertIsNone(CH.reader('אתר לעסק שלי'))


class TheFlagOff(unittest.TestCase):
    """With the flag off nothing of this feature is read: main's page, sheet and model view, byte for byte."""

    def test_the_page_the_sheet_and_what_the_model_sees_are_main(self):
        with with_env(**OFF):
            html, sheet = render()
            self.assertEqual(hashlib.sha256(html.encode()).hexdigest(), MAIN_PAGE_SHA)
            self.assertEqual(Fx.fingerprint(sheet.to_dict()), MAIN_SHEET)
            self.assertEqual(Fx.fingerprint(sheet.for_model()), MAIN_FOR_MODEL)
            self.assertNotIn('chans', html)

    def test_channel_words_in_the_request_change_nothing_while_it_is_off(self):
        prompt = customer_prompt('אינסטגרם: @cohen_law_il')
        with with_env(**OFF):
            sheet = Fx.fact_sheet(prompt)
            self.assertEqual((sheet.channels, sheet.channels_rejected, sheet.channels_unresolved), ([], [], []))
            self.assertNotIn('channels', sheet.to_dict())
            self.assertNotIn('chans', render(prompt)[0])

    def test_the_intake_is_unchanged_while_it_is_off(self):
        with with_env(**OFF):
            self.assertNotIn('channels', [r.key for r in PR.profile_of('אתר לעסק').required])


class TheSheetAndThePage(unittest.TestCase):
    EXTRA = ('ערוצים: אינסטגרם: @cohen_law_il, פייסבוק: cohenlaw.il, https://www.tiktok.com/@cohenlaw, '
             'לינקדאין: https://www.linkedin.com/company/cohen-law/, וייז https://waze.com/ul?q=x, '
             'הבלוג שלנו: https://blog.cohen-law.co.il/ , ויקיפדיה: https://he.wikipedia.org/wiki/x, '
             'javascript:alert(1), http://insecure.example.com/')

    @classmethod
    def setUpClass(cls):
        with with_env(**ON):
            cls.prompt = customer_prompt(cls.EXTRA)
            cls.html, cls.sheet = render(cls.prompt)

    def test_the_sheet_holds_the_valid_channels_and_reports_the_rest(self):
        self.assertEqual([e['id'] for e in self.sheet.channels],
                         ['instagram', 'facebook', 'tiktok', 'linkedin', 'waze', 'website', 'link'])
        self.assertEqual(sorted(r['code'] for r in self.sheet.channels_rejected), ['not_https', 'scheme_forbidden'])
        self.assertEqual(self.sheet.to_dict()['channels']['rejected'], self.sheet.channels_rejected)
        for e in self.sheet.channels:
            self.assertEqual(CH.problems(e), [])

    def test_the_model_is_told_the_platform_shows_channels_and_never_sees_an_address(self):
        with with_env(**ON):
            seen = Fx.fact_sheet(self.prompt).for_model()
        self.assertIn('channels', seen['facts_the_platform_shows'])
        self.assertNotIn('instagram.com', json.dumps(seen, ensure_ascii=False))

    def test_every_given_channel_is_drawn_once_with_its_link_and_a_name(self):
        for e in self.sheet.channels:
            self.assertIn(f'href="{e["url"].replace("&", "&amp;")}"', self.html, e)
        self.assertIn('aria-label="אינסטגרם"', self.html)
        self.assertIn('aria-label="לינקדאין"', self.html)
        self.assertIn('aria-label="הבלוג שלנו"', self.html)
        self.assertEqual(self.html.count('data-channel="instagram"'), 2)         # the footer row and the contact list

    def test_a_channel_that_was_not_given_is_not_drawn(self):
        for cid in ('youtube', 'telegram', 'spotify', 'x', 'pinterest'):
            self.assertNotIn(f'data-channel="{cid}"', self.html)

    def test_the_icons_are_inline_svg_with_no_network_request(self):
        row = re.findall(r'(?s)<ul class="chans.*?</ul>', self.html)
        self.assertTrue(row)
        for block in row:
            self.assertNotRegex(block, r'(?i)<img|<link|<script|@import|url\(|src=')
            for svg in re.findall(r'<svg.*?</svg>', block):
                self.assertIn('aria-hidden="true"', svg)
        css = re.search(r'(?s)<style>(.*?)</style>', self.html).group(1)
        self.assertNotRegex(css[css.index('a.chan'):], r'(?i)@import|url\(|@font-face')

    def test_the_waze_text_link_became_a_channel_with_an_icon_and_the_customers_own_waze_wins(self):
        self.assertNotIn('<span class="directions">', self.html)
        self.assertIn('href="https://waze.com/ul?q=x"', self.html)               # the customer's link, drawn as a channel
        self.assertEqual(self.html.count('data-channel="waze"'), 2)
        self.assertIn('data-channel="google_maps"', self.html)                   # still built from the address
        with with_env(**ON):
            html, _ = render()                                                    # no channels given: all three from the address
        for cid in CH.NAVIGATION:
            self.assertIn(f'data-channel="{cid}"', html)
        self.assertIn('https://waze.com/ul?q=%D7%93', html)

    def test_the_label_and_the_addresses_are_escaped(self):
        entry = {'id': 'link', 'url': 'https://example.com/?a=1&b=2', 'label': 'A & B'}
        out = CH.render([entry])
        self.assertIn('href="https://example.com/?a=1&amp;b=2"', out)
        self.assertIn('A &amp; B', out)
        self.assertNotIn('& B', out)
        for bad in ({'id': 'link', 'url': 'javascript:alert(1)'}, {'id': 'link', 'url': 'https://example.com/"x'},
                    {'id': 'link', 'url': 'https://example.com/', 'label': '<script>'}):
            with self.assertRaises(CH.ChannelError):
                CH.render([bad])

    def test_the_render_refuses_a_sheet_that_holds_an_invalid_channel(self):
        from tests.test_site_content_render import contract
        with with_env(**ON):
            sheet = Fx.fact_sheet(PROMPT)
            sheet.channels = [{'id': 'instagram', 'url': 'https://evil.example/x'}]
            c = contract()
            with self.assertRaises(R.SiteRenderDefect):
                R.render(FIXTURE['scripted_content'], sheet, c, expect_fp=c['fingerprint'], direction='formal',
                         year='2026', outline_titles=TITLES, order=ORDER, windows=())

    def test_the_page_still_passes_every_worker_gate_and_the_design_contract(self):
        from omni_prod.g_apple import static
        from omni_prod.skill_units.gate import WORKER_GATES, check as gate_check
        from tests.test_site_content_render import contract
        failed = {g: gate_check(g, {R.PAGE: self.html}) for g in WORKER_GATES}
        self.assertEqual({g: r['failures'] for g, r in failed.items() if r['status'] != 'pass'}, {})
        self.assertEqual(static.check(self.html, contract()), [])


class TheModelsCopy(unittest.TestCase):
    def codes(self, text, prompt):
        from omni_prod.section_library import DIRECTIONS
        from omni_prod.site_content import schema as K
        sheet = Fx.fact_sheet(prompt)
        offered, _ = K.offered_sections(sheet, DIRECTIONS['palettes']['counsel'], ORDER, TITLES)
        doc = json.loads(json.dumps(FIXTURE['scripted_content']))
        doc['tagline'] = text
        return [p.code for p in V.validate(doc, sheet, offered, TITLES, claim_mode='warn') if p.code == 'CHANNEL_NOT_GIVEN']

    def test_copy_that_names_a_social_channel_the_page_does_not_have_is_refused(self):
        with with_env(**ON):
            self.assertEqual(self.codes('עקבו אחרינו באינסטגרם', PROMPT), ['CHANNEL_NOT_GIVEN'])
            self.assertEqual(self.codes('עקבו אחרינו באינסטגרם', customer_prompt('אינסטגרם: @cohen_law_il')), [])

    def test_with_the_flag_off_the_copy_is_judged_as_on_main(self):
        with with_env(**OFF):
            self.assertEqual(self.codes('עקבו אחרינו באינסטגרם', PROMPT), [])


class TheIntake(unittest.TestCase):
    """The conversation asks once which channels the business has (page_requirements; no new model call)."""

    def test_the_field_exists_only_with_the_flag_on_and_is_not_a_panel_row(self):
        with with_env(**ON):
            profile = PR.profile_of('אתר לעסק שלי')
            self.assertEqual(profile.required[-1].key, 'channels')
            self.assertEqual(profile.required[-1].kind, 'channels')
            self.assertEqual(PR.page_facts(customer_prompt('אינסטגרם: @x'), 'אינסטגרם: @x', phone='03-5551234',
                                           has_prices=False).said, {})

    def test_it_is_asked_when_missing_once_and_never_when_stated(self):
        with with_env(**ON):
            for said, asked in (('אתר לעסק', True), ('אתר, אינסטגרם: @shop_il', False), ('אתר. אין לנו רשתות חברתיות', False)):
                self.assertEqual('channels' in PR.missing_keys(PR.profile_of(said), said), asked, said)
            self.assertEqual(PR.next_required('אתר שלי', {}, ['channels', 'phone', 'address', 'hours', 'page_type']), None)
            self.assertEqual(PR.agent_context('channels')['asked_once'], True)
            self.assertNotIn('channels', PR.missing_keys(PR.profile_of('אתר'), 'אתר', {'channels': 'none'}))

    def test_a_reply_becomes_the_briefs_own_line_and_the_page_draws_it(self):
        with with_env(**ON, OMNI_INTAKE_AGENT='1', OMNI_INTAKE_MODEL='0'):
            brief = d.start('אני רוצה אתר לעסק שלי "כהן ושות" עו"ד בתל אביב, טלפון 03-5551234')
            d.note_customer_texts(brief, [brief.prompt, 'אינסטגרם: @cohen_law_il ופייסבוק: cohenlaw.il'])
            d.note_page_asked(brief, 'channels')
            text = d.requirements_text(brief)
            self.assertIn(CH.LINE_PREFIX + 'https://www.instagram.com/cohen_law_il/; https://www.facebook.com/cohenlaw.il', text)
            self.assertNotIn('channels=', text)                                  # never cut inside the page-details line
            sheet = Fx.fact_sheet(brief.prompt + '\n' + text)
            self.assertEqual([e['id'] for e in sheet.channels], ['instagram', 'facebook'])

    def test_a_business_with_no_channels_says_so_in_the_brief_and_draws_none(self):
        with with_env(**ON, OMNI_INTAKE_AGENT='1', OMNI_INTAKE_MODEL='0'):
            brief = d.start('אני רוצה אתר לעסק שלי "כהן ושות" עו"ד בתל אביב, טלפון 03-5551234')
            d.note_customer_texts(brief, [brief.prompt, 'אין לנו רשתות חברתיות'])
            text = d.requirements_text(brief)
            self.assertIn(CH.NONE_LINE, text)
            self.assertEqual(Fx.fact_sheet(brief.prompt + '\n' + text).channels, [])

    def test_the_question_is_in_three_languages_and_names_the_channels(self):
        for lang in PR.LANGS:
            label, question, why = PR.TEXT['channels'][lang]
            self.assertTrue(label and question and why)
        self.assertIn('אינסטגרם', PR.TEXT['channels']['he'][1])


if __name__ == '__main__':
    unittest.main()
