"""Warehouse 155 (the owner, 2026-11-28: "סט אייקונים מורחב מאוד בבקשה"): the customer's channels with icons.

Real path: the registry (omni_prod/channels.py) and its vendored icons, the fact sheet of the owner's production brief
(tests/fixtures/site_content_bld_b0eb47a5.json, bld_b0eb47a5), the content route's render and the section library's HTML,
the site-content validation, and the intake (page_requirements, discovery.requirements_text, the conversation supervisor).
Nothing here is a double of a boundary. The flag OMNI_SITE_CHANNELS is off by default; with it off the page, the sheet
and the model's view are the ones main produced (pinned below, recomputed on main 42ed306, 2026-11-29, after the phones change)."""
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
MAIN_PAGE_SHA = '5e7d2f15eeba4ce7a27d9132509835296ea49a89401aa5a5ee4419c9aca570d4'   # re-pinned 2026-12-04: the menu drawer (menu.js tag, nav id, style); was 77be2c16...
MAIN_SHEET = '9890b58373ef36e522c570b8e16ec020f00e8f5bdb83270adef6bf43954242eb'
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


class TheListsPeopleWrite(unittest.TestCase):
    """Review of #582, B1: a list with one channel per line. A name's value never crosses a line, an address already read
    is not text for the next name to read, and only something that looks like a handle becomes one."""
    LIST = ('Facebook: https://www.facebook.com/shop\nInstagram: https://www.instagram.com/shop/\n'
            'TikTok: https://www.tiktok.com/@shop\nWebsite: https://shop.co.il')

    def test_links_one_to_a_line_are_read_as_written_and_nothing_is_invented(self):
        found = CH.extract(self.LIST)
        self.assertEqual([(e['id'], e['url']) for e in found.entries],
                         [('facebook', 'https://www.facebook.com/shop'), ('instagram', 'https://www.instagram.com/shop/'),
                          ('tiktok', 'https://www.tiktok.com/@shop'), ('website', 'https://shop.co.il')])
        self.assertEqual((found.rejected, found.unresolved), ([], []))

    def test_the_same_list_in_hebrew_and_with_windows_line_ends(self):
        for text in ('פייסבוק: https://www.facebook.com/shop\nאינסטגרם: https://www.instagram.com/shop/\n'
                     'טיקטוק: https://www.tiktok.com/@shop\nאתר: https://shop.co.il',
                     self.LIST.replace('\n', '\r\n')):
            self.assertEqual([e['id'] for e in CH.extract(text).entries], ['facebook', 'instagram', 'tiktok', 'website'], text)

    def test_the_list_reaches_the_sheet_the_same_way(self):
        with with_env(**ON):
            sheet = Fx.fact_sheet(customer_prompt(self.LIST))
        self.assertEqual([e['id'] for e in sheet.channels], ['facebook', 'instagram', 'tiktok', 'website'])
        self.assertEqual(sheet.channels_rejected, [])

    def test_a_value_never_crosses_a_line(self):
        for text in ('Instagram:\nshop_il', 'Instagram\n@shop_il', 'Facebook:\n\nshopfb', 'טיקטוק:\nshop_il'):
            found = CH.extract(text)
            self.assertEqual(found.entries, [], text)
            self.assertEqual(len(found.unresolved), 1, text)
        found = CH.extract('Instagram: shop_il\nFacebook: shopfb')
        self.assertEqual([e['url'] for e in found.entries],
                         ['https://www.instagram.com/shop_il/', 'https://www.facebook.com/shopfb'])

    def test_an_address_already_read_is_not_the_value_of_the_name_before_it(self):
        for text in ('Instagram: https://www.instagram.com/shop/ Website', 'פייסבוק: https://www.facebook.com/shop אתר',
                     'Facebook: https://www.facebook.com/shop shopfb', 'TikTok https://www.tiktok.com/@shop @website'):
            found = CH.extract(text)
            urls = [e['url'] for e in found.entries]
            self.assertEqual(len([u for u in urls if 'tiktok' in u or 'instagram' in u or 'facebook' in u]), 1, (text, urls))
            self.assertNotIn('Website', ''.join(urls), text)
            self.assertNotIn('shopfb', ''.join(urls), text)

    def test_words_are_not_handles_the_channel_is_named_without_an_address(self):
        for text in ('we are on Instagram shop_il', 'Facebook cohenlaw'):
            self.assertEqual(CH.extract(text).entries, [], text)
        for text in ('Instagram: coming soon', 'Facebook: Cohen Law Office', 'Instagram: Shop Name Here',
                     'TikTok: we are still deciding', 'Facebook: our page', 'Instagram: soon!', 'אינסטגרם: בקרוב'):
            found = CH.extract(text)
            self.assertEqual(found.entries, [], text)
            self.assertEqual(found.rejected, [], text)
            self.assertEqual(len(found.unresolved), 1, text)

    def test_what_looks_like_a_handle_is_one(self):
        for text, cid, url in (('Instagram: shop_il', 'instagram', 'https://www.instagram.com/shop_il/'),
                               ('Instagram: @shop_il is ours', 'instagram', 'https://www.instagram.com/shop_il/'),
                               ('Instagram @shop_il', 'instagram', 'https://www.instagram.com/shop_il/'),
                               ('Instagram: shop_il.', 'instagram', 'https://www.instagram.com/shop_il/'),
                               ('Facebook: cohenlaw.il, Instagram: shop', 'facebook', 'https://www.facebook.com/cohenlaw.il'),
                               ('Telegram: @cohen_law_bot', 'telegram', 'https://t.me/cohen_law_bot')):
            self.assertIn({'id': cid, 'url': url}, CH.extract(text).entries, text)
        both = CH.extract('Instagram: shop_il and Facebook: shopfb')
        self.assertEqual([e['id'] for e in both.entries], ['instagram', 'facebook'])


class TheAddressesThatAreNotAddresses(unittest.TestCase):
    """Review of #582, I1 and I3: an address with no host, a user name or a port is a ChannelError with a code (and a
    reported rejection when read from the customer's words), never a crash and never quietly repaired."""
    HOSTLESS = ('https://#contact', 'https://', 'https:///x', 'https://?q=1', 'https://:80/x', 'https://#', 'https://.',
                'https://[::1', 'https://a@', 'https://@', 'https://[', 'www.', 'https://\u200b/x')

    def test_an_address_with_no_host_is_a_coded_refusal_never_a_crash(self):
        for raw in self.HOSTLESS:
            for cid in ('link', 'facebook', 'whatsapp', 'website', 'rss'):
                with self.assertRaises(CH.ChannelError, msg=(cid, raw)) as caught:
                    CH.normalize(cid, raw)
                self.assertTrue(caught.exception.code, raw)
        with self.assertRaises(CH.ChannelError) as caught:
            CH.normalize('link', 'https://#contact')
        self.assertEqual(caught.exception.code, 'host_missing')

    def test_read_from_the_customers_words_it_is_reported_not_raised(self):
        found = CH.extract('אתר: https://#contact, https://wa.me@evil.com/x')
        self.assertEqual(found.entries, [])
        self.assertEqual([r['code'] for r in found.rejected], ['host_missing', 'userinfo'])
        with with_env(**ON):
            sheet = Fx.fact_sheet(customer_prompt('ערוצים: https://#contact https://www.facebook.com:8443/x'))
        self.assertEqual(sheet.channels, [])
        self.assertEqual(sorted(r['code'] for r in sheet.channels_rejected), ['host_missing', 'port'])

    def test_a_user_name_or_a_port_is_refused_on_the_read_path_and_recorded(self):
        for raw, code in (('https://wa.me@evil.com/x', 'userinfo'), ('https://user:pw@www.instagram.com/x', 'userinfo'),
                          ('https://www.instagram.com@evil.example/x', 'userinfo'), ('https://www.instagram.com:8443/x', 'port'),
                          ('https://www.instagram.com:99999999/x', 'url_malformed'), ('https://www.instagram.com:abc/x', 'url_malformed')):
            with self.assertRaises(CH.ChannelError, msg=raw) as caught:
                CH.normalize('instagram', raw)
            self.assertEqual(caught.exception.code, code, raw)
            self.assertEqual([r['code'] for r in CH.extract('ערוץ ' + raw).rejected], [code], raw)
            self.assertEqual(CH.extract('ערוץ ' + raw).entries, [], raw)
        with self.assertRaises(CH.ChannelError):
            CH.normalize('whatsapp', 'https://wa.me@evil.com/x')
        # the default port is the same address: kept as one, written without it
        self.assertEqual(CH.normalize('instagram', 'https://www.instagram.com:443/shop')['url'], 'https://www.instagram.com/shop')

    def test_no_text_makes_the_reader_or_the_normaliser_crash(self):
        import random
        rnd = random.Random(582)
        pieces = ['https://', 'http://', 'www.', '@', ':', '#', '?', '/', '.', '[', ']', '%', '%zz', ' ', '\n', 'x', 'wa.me',
                  'facebook.com', 'instagram.com', ':443', ':80', ':99999999', 'user:pw', '\u200b', '\u202e', '\x00', 'א',
                  'אינסטגרם', 'Instagram', 'Facebook:', 'X', 'javascript:', 'tel:', 'mailto:', '972501234567', '..', '-']
        cases = [''.join(rnd.choice(pieces) for _ in range(rnd.randint(1, 9))) for _ in range(1500)]
        cases += list(self.HOSTLESS) + ['https://' + '#' * 40, 'https://[' + 'a' * 700, '\n' * 50, 'https://a:b:c@d:e']
        for text in cases:
            try:
                found = CH.extract(text)
                CH.brief_line(CH.serialize(found.entries))
                CH.reader(text)
            except Exception as exc:                                # noqa: BLE001 - the point of the test
                self.fail(f'extract({text!r}) raised {type(exc).__name__}: {exc}')
            for cid in CH.BY_ID:
                try:
                    CH.normalize(cid, text)
                except CH.ChannelError:
                    pass
                except Exception as exc:                            # noqa: BLE001
                    self.fail(f'normalize({cid!r}, {text!r}) raised {type(exc).__name__}: {exc}')
                CH.problems({'id': cid, 'url': text})               # a bad address is a list of codes, never a raise


class TheCopyThatClaimsAChannel(unittest.TestCase):
    """Review of #582, I2: CHANNEL_NOT_GIVEN is for copy that tells the reader to find the business on a platform, not for
    copy that has a platform's name as its subject."""
    TOPIC = ('ניהול קמפיינים ממומנים בפייסבוק ובאינסטגרם', 'קורס עריכת וידאו ליוטיוב ולטיקטוק', 'Telegram Café',
             'Instagram-worthy dishes', 'Our Telegram Café opens at nine', 'We run Facebook ads for local shops',
             'הדרכה על שיווק בטיקטוק לעסקים קטנים', 'סדנה: איך לצלם לאינסטגרם')
    CLAIM = (('עקבו אחרינו באינסטגרם', 'instagram'), ('בקרו אותנו בפייסבוק', 'facebook'), ('מצאו אותנו ביוטיוב', 'youtube'),
             ('הצטרפו אלינו לטלגרם', 'telegram'), ('שלחו לנו הודעה בטלגרם', 'telegram'), ('הפייסבוק שלנו', 'facebook'),
             ('Follow us on Instagram', 'instagram'), ('Find us on Facebook', 'facebook'), ('Message us on Telegram', 'telegram'),
             ('Check out our TikTok.', 'tiktok'), ('Our Facebook page is open', 'facebook'),
             ('הצטרפו לקהילה שלנו בפייסבוק', 'facebook'), ('Subscribe on YouTube', 'youtube'),
             ('Hit us up on Instagram', 'instagram'), ('קבלו עדכונים בטלגרם', 'telegram'))

    def test_a_platform_that_is_the_topic_claims_nothing(self):
        for text in self.TOPIC:
            self.assertEqual(CH.copy_claims(text), [], text)

    def test_copy_that_tells_the_reader_where_to_find_the_business_claims_it(self):
        for text, cid in self.CLAIM:
            self.assertEqual(CH.copy_claims(text), [cid], text)

    def test_the_validation_flags_a_claim_and_lets_a_topic_through(self):
        codes = TheModelsCopy().codes
        with with_env(**ON):
            for text in self.TOPIC:
                self.assertEqual(codes(text, PROMPT), [], text)
            for text, _ in self.CLAIM:
                self.assertEqual(codes(text, PROMPT), ['CHANNEL_NOT_GIVEN'], text)
            self.assertEqual(codes('עקבו אחרינו באינסטגרם', customer_prompt('אינסטגרם: @cohen_law_il')), [])
            no_whatsapp = PROMPT.replace('050-5551234', '03-5551234')
            self.assertEqual(set(codes('דברו איתנו בוואטסאפ', no_whatsapp)), {'CHANNEL_NOT_GIVEN'})   # WhatsApp: the sheet's own rule


class TheLookalikeHostAndTheNumber(unittest.TestCase):
    """Re-review of #582: a label that names a channel does not make a foreign host that channel's link, and a number is
    not a name on a channel that has no number links."""

    def test_a_label_naming_a_channel_on_a_look_alike_host_draws_nothing_and_is_recorded(self):
        for text in ('Facebook: https://facebok.com/shop', 'פייסבוק: https://www.faceb00k.com/shop',
                     'Instagram: https://instagram.com.evil.example/x', 'WhatsApp: https://wa.me.evil.com/x',
                     'TikTok: https://tiktok-shop.example/@x'):
            found = CH.extract(text)
            self.assertEqual(found.entries, [], text)
            self.assertEqual([r['code'] for r in found.rejected], ['host_mismatch'], text)
        with with_env(**ON):
            sheet = Fx.fact_sheet(customer_prompt('ערוצים: Facebook: https://facebok.com/shop'))
        self.assertEqual(sheet.channels, [])
        self.assertEqual([r['code'] for r in sheet.channels_rejected], ['host_mismatch'])

    def test_a_label_that_is_not_a_channel_and_a_real_host_are_still_read(self):
        self.assertEqual(CH.extract('הבלוג שלנו: https://blog.cohen-law.co.il/').entries,
                         [{'id': 'website', 'url': 'https://blog.cohen-law.co.il/', 'label': 'הבלוג שלנו'}])
        self.assertEqual(CH.extract('ויקיפדיה: https://he.wikipedia.org/wiki/x').entries[0]['id'], 'link')
        self.assertEqual(CH.extract('Facebook: https://www.facebook.com/shop').entries,
                         [{'id': 'facebook', 'url': 'https://www.facebook.com/shop'}])

    def test_a_number_is_not_a_name_on_a_channel_without_number_links(self):
        for text in ('Facebook: 05012345678', 'Facebook: 050-1234567', 'Instagram: @0501234567', 'TikTok: 972501234567',
                     'Instagram: 12345'):
            found = CH.extract(text)
            self.assertEqual(found.entries, [], text)
            self.assertEqual([r['code'] for r in found.rejected], ['handle_is_number'], text)
        with self.assertRaises(CH.ChannelError) as caught:
            CH.normalize('facebook', '05012345678')
        self.assertEqual(caught.exception.code, 'handle_is_number')

    def test_a_number_is_still_a_number_where_the_channel_has_number_links_and_names_with_digits_are_names(self):
        self.assertEqual(CH.extract('Telegram: 0501234567').entries, [{'id': 'telegram', 'url': 'https://t.me/+972501234567'}])
        self.assertEqual(CH.extract('Instagram: shop2024').entries[0]['url'], 'https://www.instagram.com/shop2024/')


class TheRegistryDetails(unittest.TestCase):
    """Review of #582, nits: the Google Maps hosts, the invisible characters, the X alias."""

    def test_a_google_maps_link_is_google_com_maps_as_a_whole_path_segment(self):
        ok = ('https://www.google.com/maps/search/?api=1&query=x', 'https://google.com/maps', 'https://maps.google.com/?q=x',
              'https://maps.app.goo.gl/abc', 'https://goo.gl/maps/abc', 'https://www.google.com/maps/place/x/')
        for url in ok:
            self.assertEqual(CH.problems({'id': 'google_maps', 'url': url}), [], url)
        for url in ('https://sites.google.com/maps/x', 'https://www.google.com/mapsfoo', 'https://google.com/maps-x',
                    'https://docs.google.com/maps/x', 'https://goo.gl/mapsx', 'https://evil.goo.gl/maps/x',
                    'https://www.google.com/search?q=maps'):
            self.assertIn('host_mismatch', CH.problems({'id': 'google_maps', 'url': url}), url)
        self.assertEqual(CH.identify('https://sites.google.com/maps/x'), None)
        self.assertEqual(CH.identify('https://www.google.com/maps/place/x'), 'google_maps')

    def test_a_label_may_not_hide_text_in_invisible_or_bidi_characters(self):
        for bad in ('shop\u202e', '\u202aShop', 'a\u200bb', 'a\u200eb', 'a\u2066b', 'a\u2069b', '\ufeffshop', 'a\u2060b',
                    'a\u0085b', 'a\u2028b'):
            self.assertIn('label', CH.problems({'id': 'link', 'url': 'https://example.com/', 'label': bad}), repr(bad))
        self.assertEqual(CH.problems({'id': 'link', 'url': 'https://example.com/', 'label': 'הבלוג שלנו'}), [])

    def test_x_is_read_as_a_channel_where_it_is_one_and_nowhere_else(self):
        self.assertEqual(CH.extract('X: @shop_il').entries, [{'id': 'x', 'url': 'https://x.com/shop_il'}])
        self.assertEqual(CH.extract('Find us on X').unresolved, ['x'])
        self.assertEqual(CH.copy_claims('Follow us on X'), ['x'])
        for text in ('Generation X', 'a 5 x 3 table', 'X-ray room', 'the x factor'):
            self.assertEqual(CH.extract(text).unresolved, [], text)
            self.assertEqual(CH.copy_claims(text), [], text)


if __name__ == '__main__':
    unittest.main()
