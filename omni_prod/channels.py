"""The customer's channels with icons (warehouse 155; the owner took it out of the warehouse on 2026-11-28:
"סט אייקונים מורחב מאוד בבקשה").

ONE registry for every channel a page may link to -- messengers, phone, mail, navigation, social networks, music, video,
reviews, bookings, payments (links only), meetings, shops, app stores -- and ONE component that draws them. For each
channel the registry holds: an id, the names the page shows (Hebrew and English), the hosts its links may have, a
normaliser (a link, an "@handle", a phone number -> the one canonical address), the words the customer uses for it, and
its icon. Everything that reads or writes a channel -- the intake, the fact sheet, the validation, the section library --
goes through this module; there is no second list.

What a channel address can be (the only forms): an https link whose host fits the channel, tel:, sms: or mailto:.
Never http, never javascript:/data:/vbscript:, never a link with a user name in it. A link the registry does not know is
the generic link: its own label, the generic link icon. A channel the customer names that has no address is reported
(`Found.unresolved`), never guessed and never drawn. Nothing is dropped silently: a rejected address is reported with its
reason (`Found.rejected`).

Icons are inline SVG only: no request, no font, no icon service. A brand mark is the path data of the simple-icons
package (CC0), vendored in channel_icons.py; a brand the package does not carry has a neutral glyph drawn here and the
channel's name beside it -- a brand mark is never invented. Each icon is `currentColor` in a fixed 24x24 viewBox, sized by
the component's CSS, `aria-hidden`; the link carries the accessible name; 44px minimum touch target; visible focus; logical
properties, so it works right-to-left.

Flag (default off): OMNI_SITE_CHANNELS = off | on. Any other value raises. With it off nothing in this module is read by
the content route, and the page is byte-identical to the page without this feature (tests/test_channels.py::TheFlagOff).

Wired: the content-site route (site_content: fact sheet -> section library footer, contact section, navigation links) and
the intake question (page_requirements). The component is `render()`; `CSS` is its stylesheet. Not wired: see STATUS.md.
"""
from __future__ import annotations

import html
import os
import re
from dataclasses import dataclass, field
from urllib.parse import quote, urlsplit

from . import channel_icons as ICONS

FLAG = 'OMNI_SITE_CHANNELS'
MAX_CHANNELS = 24               # a page's icon row; one more is reported, never silently dropped
MAX_TEXT = 20_000               # the longest customer text read for channels
MAX_URL = 600
MAX_LABEL = 40
LANGS = ('he', 'en')


def enabled() -> bool:
    """The flag. An unknown value raises: never a silent off."""
    raw = os.getenv(FLAG, 'off').strip()
    if raw in ('off', 'on'):
        return raw == 'on'
    raise ValueError(f"{FLAG} must be 'off' or 'on', not {raw!r}")


class ChannelError(ValueError):
    """An address that is not a valid address of its channel. `code` says why; the page never shows it."""

    def __init__(self, code: str, why: str):
        super().__init__(f'{code}: {why}')
        self.code = code


# ---- the registry ------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Channel:
    id: str
    he: str
    en: str
    icon: str                       # a key of channel_icons.BRANDS or of GLYPHS
    kind: str = 'web'               # web (https) | tel | sms | mail
    hosts: tuple = ()               # host suffixes a link of this channel may have (closed list); 'host/prefix' = a path prefix
    open_host: bool = False         # any public https host (the generic link, RSS, a federated profile)
    path: str | None = None         # a regex the link's path must match (hosts shared by several channels)
    handle: str | None = None       # a regex for "@name" (the name without the @)
    build: str | None = None        # the link of a handle: {h}
    phone: str | None = None        # the link of a phone number (digits, no +): {n}
    aliases: tuple = ()             # the words the customer uses for it (regex source, any case)
    labelled: bool = False          # an icon row writes its name beside the glyph (a neutral glyph, or a twin icon)
    fragment: bool = False          # the link's #fragment is part of the address
    copy_word: bool = False         # copy that names it needs the channel to be on the page (validate)


def _c(id, he, en, icon, **kw) -> Channel:
    return Channel(id, he, en, icon, **kw)


_H = r'[A-Za-z0-9._]{1,30}'
CHANNELS: tuple[Channel, ...] = (
    # messengers and direct contact (phone and e-mail are the sheet's own facts; the registry holds them for the
    # component, and an address typed in free text is never taken for them)
    _c('whatsapp_catalog', 'קטלוג וואטסאפ עסקי', 'WhatsApp Business catalogue', 'whatsapp', hosts=('wa.me',),
       path=r'/c/\d{6,15}/?', phone='wa.me/c/{n}', labelled=True,
       aliases=(r'קטלוג(?: וואטסאפ(?: עסקי)?)?|whatsapp (?:business )?catalou?gue?',)),
    _c('whatsapp', 'וואטסאפ', 'WhatsApp', 'whatsapp', hosts=('wa.me', 'api.whatsapp.com', 'whatsapp.com'),
       aliases=(r'וואטסאפ|ווטסאפ|וואצאפ|ווצאפ|whats\s*app',)),
    _c('phone', 'טלפון', 'Phone', 'phone', kind='tel', aliases=(r'טלפון|phone',)),
    _c('sms', 'הודעת SMS', 'SMS', 'sms', kind='sms', aliases=(r'\bsms\b|הודעת טקסט|אס ?אם ?אס',)),
    _c('email', 'דוא״ל', 'Email', 'mail', kind='mail', aliases=(r'דוא["״]?ל|אימייל|מייל|e-?mail',)),
    # navigation (built from the address: waze, google_maps, apple_maps; a customer's own link is also taken)
    _c('waze', 'Waze', 'Waze', 'waze', hosts=('waze.com',), aliases=(r'waze|ווייז|וויז',)),
    _c('google_maps', 'Google Maps', 'Google Maps', 'googlemaps',
       hosts=('maps.google.com', 'maps.app.goo.gl', 'goo.gl/maps', 'google.com/maps'),
       aliases=(r'google maps|גוגל מפות|גוגל מאפס',)),
    _c('apple_maps', 'Apple Maps', 'Apple Maps', 'navigate', hosts=('maps.apple.com',), labelled=True,
       aliases=(r'apple maps|אפל מפות',)),
    _c('moovit', 'Moovit', 'Moovit', 'bus', hosts=('moovitapp.com', 'moovit.com'), labelled=True,
       aliases=(r'moovit|מוביט',)),
    # social
    _c('messenger', 'מסנג׳ר', 'Messenger', 'messenger', hosts=('m.me', 'messenger.com'), handle=r'[A-Za-z0-9.]{5,50}',
       build='m.me/{h}', aliases=(r'messenger|מסנג[\'׳]?ר',)),
    _c('facebook', 'פייסבוק', 'Facebook', 'facebook', hosts=('facebook.com', 'fb.com', 'fb.me', 'fb.watch'),
       handle=r'[A-Za-z0-9.]{5,50}', build='www.facebook.com/{h}', aliases=(r'facebook|פייסבוק|פיסבוק|פייס בוק',), copy_word=True),
    _c('instagram', 'אינסטגרם', 'Instagram', 'instagram', hosts=('instagram.com', 'instagr.am'), handle=_H,
       build='www.instagram.com/{h}/', aliases=(r'instagram|אינסטגרם|אינסטגראם|אינסטה',), copy_word=True),
    _c('threads', 'Threads', 'Threads', 'threads', hosts=('threads.net', 'threads.com'), handle=_H,
       build='www.threads.com/@{h}', aliases=(r'threads|תרדס|ת[\'׳]רדס',)),
    _c('tiktok', 'טיקטוק', 'TikTok', 'tiktok', hosts=('tiktok.com',), handle=r'[A-Za-z0-9._]{2,24}',
       build='www.tiktok.com/@{h}', aliases=(r'tik\s?tok|טיק ?טוק',), copy_word=True),
    _c('youtube_music', 'YouTube Music', 'YouTube Music', 'youtubemusic', hosts=('music.youtube.com',),
       aliases=(r'youtube music|יוטיוב מיוזיק',)),
    _c('youtube', 'יוטיוב', 'YouTube', 'youtube', hosts=('youtube.com', 'youtu.be'), handle=r'[A-Za-z0-9._-]{3,30}',
       build='www.youtube.com/@{h}', aliases=(r'youtube|יוטיוב|יוטוב',), copy_word=True),
    _c('x', 'X (טוויטר)', 'X (Twitter)', 'x', hosts=('x.com', 'twitter.com'), handle=r'[A-Za-z0-9_]{1,15}',
       build='x.com/{h}', aliases=(r'twitter|טוויטר|(?-i:X)(?=\s*[:：@])|(?<=\bon )(?-i:X)',), copy_word=True),
    _c('linkedin', 'לינקדאין', 'LinkedIn', 'user', hosts=('linkedin.com', 'lnkd.in'), labelled=True,
       handle=r'[A-Za-z0-9-]{3,100}', build='www.linkedin.com/in/{h}/', aliases=(r'linkedin|לינקדאין|לינקדין|לינקדאין',),
       copy_word=True),
    _c('telegram', 'טלגרם', 'Telegram', 'telegram', hosts=('t.me', 'telegram.me', 'telegram.org'),
       handle=r'[A-Za-z0-9_]{5,32}', build='t.me/{h}', phone='t.me/+{n}', aliases=(r'telegram|טלגרם',), copy_word=True),
    _c('signal', 'Signal', 'Signal', 'signal', hosts=('signal.me', 'signal.group'), fragment=True,
       phone='signal.me/#p/+{n}', aliases=(r'signal|סיגנל',)),
    _c('viber', 'Viber', 'Viber', 'viber', hosts=('viber.com', 'vb.me'), aliases=(r'viber|וייבר',)),
    _c('snapchat', 'סנאפצ׳אט', 'Snapchat', 'snapchat', hosts=('snapchat.com',), handle=r'[A-Za-z0-9._-]{3,15}',
       build='www.snapchat.com/add/{h}', aliases=(r'snapchat|סנאפצ[\'׳]?אט|סנפצ[\'׳]?אט',), copy_word=True),
    _c('pinterest', 'פינטרסט', 'Pinterest', 'pinterest', hosts=('pinterest.com', 'pin.it'),
       handle=r'[A-Za-z0-9_]{3,30}', build='www.pinterest.com/{h}/', aliases=(r'pinterest|פינטרסט',), copy_word=True),
    _c('reddit', 'Reddit', 'Reddit', 'reddit', hosts=('reddit.com', 'redd.it'), aliases=(r'reddit|רדיט',)),
    _c('discord', 'Discord', 'Discord', 'discord', hosts=('discord.gg', 'discord.com'), aliases=(r'discord|דיסקורד',), copy_word=True),
    _c('twitch', 'Twitch', 'Twitch', 'twitch', hosts=('twitch.tv',), handle=r'[A-Za-z0-9_]{4,25}',
       build='www.twitch.tv/{h}', aliases=(r'twitch|טוויץ[\'׳]?',), copy_word=True),
    _c('kick', 'Kick', 'Kick', 'kick', hosts=('kick.com',), handle=r'[A-Za-z0-9_-]{3,25}', build='kick.com/{h}',
       aliases=(r'kick\.com',)),
    # music and podcasts
    _c('spotify', 'ספוטיפיי', 'Spotify', 'spotify', hosts=('spotify.com', 'spotify.link'), aliases=(r'spotify|ספוטיפיי',), copy_word=True),
    _c('apple_music', 'Apple Music', 'Apple Music', 'applemusic', hosts=('music.apple.com',),
       aliases=(r'apple music|אפל מיוזיק',)),
    _c('apple_podcasts', 'Apple Podcasts', 'Apple Podcasts', 'applepodcasts', hosts=('podcasts.apple.com',),
       aliases=(r'apple podcasts?|פודקאסטים של אפל',)),
    _c('soundcloud', 'SoundCloud', 'SoundCloud', 'soundcloud', hosts=('soundcloud.com',),
       handle=r'[A-Za-z0-9_-]{3,40}', build='soundcloud.com/{h}', aliases=(r'soundcloud|סאונדקלאוד',)),
    _c('bandcamp', 'Bandcamp', 'Bandcamp', 'bandcamp', hosts=('bandcamp.com',), handle=r'[a-z0-9-]{1,40}',
       build='{h}.bandcamp.com', aliases=(r'bandcamp|בנדקמפ',)),
    _c('deezer', 'Deezer', 'Deezer', 'deezer', hosts=('deezer.com', 'deezer.page.link'), aliases=(r'deezer|דיזר',)),
    # makers and writers
    _c('github', 'GitHub', 'GitHub', 'github', hosts=('github.com',), handle=r'[A-Za-z0-9-]{1,39}',
       build='github.com/{h}', aliases=(r'github|גיטהאב',)),
    _c('gitlab', 'GitLab', 'GitLab', 'gitlab', hosts=('gitlab.com',), handle=r'[A-Za-z0-9._-]{2,255}',
       build='gitlab.com/{h}', aliases=(r'gitlab|גיטלאב',)),
    _c('behance', 'Behance', 'Behance', 'behance', hosts=('behance.net',), handle=r'[A-Za-z0-9_-]{3,40}',
       build='www.behance.net/{h}', aliases=(r'behance|בהאנס',)),
    _c('dribbble', 'Dribbble', 'Dribbble', 'dribbble', hosts=('dribbble.com',), handle=r'[A-Za-z0-9_-]{2,40}',
       build='dribbble.com/{h}', aliases=(r'dribbble|דריבל',)),
    _c('medium', 'Medium', 'Medium', 'medium', hosts=('medium.com',), handle=r'[A-Za-z0-9._-]{2,40}',
       build='medium.com/@{h}', aliases=(r'medium\.com',)),
    _c('substack', 'Substack', 'Substack', 'substack', hosts=('substack.com',), handle=r'[a-z0-9-]{1,40}',
       build='{h}.substack.com', aliases=(r'substack|סאבסטאק',)),
    _c('tumblr', 'Tumblr', 'Tumblr', 'tumblr', hosts=('tumblr.com',), handle=r'[a-z0-9-]{1,40}',
       build='{h}.tumblr.com', aliases=(r'tumblr|טאמבלר',)),
    _c('vimeo', 'Vimeo', 'Vimeo', 'vimeo', hosts=('vimeo.com',), handle=r'[A-Za-z0-9_-]{2,40}', build='vimeo.com/{h}',
       aliases=(r'vimeo|ויימאו',)),
    _c('patreon', 'Patreon', 'Patreon', 'patreon', hosts=('patreon.com',), handle=r'[A-Za-z0-9_-]{2,40}',
       build='www.patreon.com/{h}', aliases=(r'patreon|פטראון',)),
    _c('kofi', 'Ko-fi', 'Ko-fi', 'kofi', hosts=('ko-fi.com',), handle=r'[A-Za-z0-9_-]{2,40}', build='ko-fi.com/{h}',
       aliases=(r'ko-?fi\b',)),
    _c('linktree', 'Linktree', 'Linktree', 'linktree', hosts=('linktr.ee', 'linktree.com'),
       handle=r'[A-Za-z0-9._-]{2,40}', build='linktr.ee/{h}', aliases=(r'linktree|linktr\.ee|לינקטרי',)),
    _c('flickr', 'Flickr', 'Flickr', 'flickr', hosts=('flickr.com', 'flic.kr'), aliases=(r'flickr|פליקר',)),
    # reviews, places, bookings
    _c('google_review', 'ביקורת בגוגל', 'Google review', 'google', hosts=('g.page', 'search.google.com'),
       path=r'/r/[A-Za-z0-9_-]+(?:/review)?/?|/local/writereview', labelled=True,
       aliases=(r'google review|ביקורת בגוגל|ביקורות בגוגל|דירוג בגוגל',)),
    _c('tripadvisor', 'Tripadvisor', 'Tripadvisor', 'tripadvisor', hosts=('tripadvisor.com', 'tripadvisor.co.il'),
       aliases=(r'tripadvisor|טריפאדוויזור|טריפאדווייזר',)),
    _c('yelp', 'Yelp', 'Yelp', 'yelp', hosts=('yelp.com',), aliases=(r'yelp|ילפ',)),
    _c('booking', 'Booking.com', 'Booking.com', 'booking', hosts=('booking.com',), aliases=(r'booking(?:\.com)?|בוקינג',)),
    _c('airbnb', 'Airbnb', 'Airbnb', 'airbnb', hosts=('airbnb.com', 'airbnb.co.il', 'abnb.me'),
       aliases=(r'airbnb|איירבנב|אירביאנבי',)),
    _c('wolt', 'Wolt', 'Wolt', 'bag', hosts=('wolt.com',), labelled=True, aliases=(r'wolt|וולט',)),
    _c('tenbis', 'תן ביס', '10bis', 'fork', hosts=('10bis.co.il',), labelled=True,
       aliases=(r'10\s?bis|תן ?ביס|תנביס',)),
    _c('calendly', 'Calendly', 'Calendly', 'calendly', hosts=('calendly.com',), handle=r'[A-Za-z0-9._-]{2,60}',
       build='calendly.com/{h}', aliases=(r'calendly|קלנדלי',)),
    # payments (links only: nothing here touches a price, a charge or a checkout)
    _c('bit', 'ביט', 'Bit', 'wallet', hosts=('bitpay.co.il', 'bit.co.il'), labelled=True, aliases=(r'ביט\b',)),
    _c('paybox', 'PayBox', 'PayBox', 'wallet', hosts=('payboxapp.page.link', 'paybox.co.il', 'payboxapp.com'),
       labelled=True, aliases=(r'paybox|פיי ?בוקס',)),
    _c('paypal', 'PayPal', 'PayPal', 'paypal', hosts=('paypal.com', 'paypal.me'), handle=r'[A-Za-z0-9]{1,20}',
       build='paypal.me/{h}', aliases=(r'paypal|פייפאל',)),
    # meetings
    _c('zoom', 'Zoom', 'Zoom', 'zoom', hosts=('zoom.us', 'zoom.com'), aliases=(r'\bzoom\b|זום',)),
    _c('google_meet', 'Google Meet', 'Google Meet', 'googlemeet', hosts=('meet.google.com',),
       handle=r'[a-z]{3}-[a-z]{4}-[a-z]{3}', build='meet.google.com/{h}', aliases=(r'google meet|גוגל מיט',)),
    _c('teams', 'Microsoft Teams', 'Microsoft Teams', 'video', hosts=('teams.microsoft.com', 'teams.live.com'),
       labelled=True, aliases=(r'microsoft teams|טימס',)),
    _c('skype', 'Skype', 'Skype', 'chat', hosts=('join.skype.com', 'skype.com'), labelled=True,
       aliases=(r'skype|סקייפ',)),
    # chat apps of other regions
    _c('wechat', 'WeChat', 'WeChat', 'wechat', hosts=('wechat.com', 'weixin.qq.com'), aliases=(r'wechat|וויצ[\'׳]?אט',)),
    _c('line', 'LINE', 'LINE', 'line', hosts=('line.me', 'lin.ee'), handle=r'[A-Za-z0-9._-]{4,20}',
       build='line.me/ti/p/~{h}', aliases=(r'line\.me',)),
    _c('kakaotalk', 'KakaoTalk', 'KakaoTalk', 'kakaotalk', hosts=('kakao.com',), aliases=(r'kakao ?talk|קקאו',)),
    _c('vk', 'VK', 'VK', 'vk', hosts=('vk.com', 'vk.ru'), handle=r'[A-Za-z0-9._]{3,32}', build='vk.com/{h}',
       aliases=(r'vkontakte|vk\.com',)),
    # open networks
    _c('mastodon', 'Mastodon', 'Mastodon', 'mastodon', open_host=True, path=r'/@[A-Za-z0-9_]{1,30}/?',
       aliases=(r'mastodon|מסטודון',)),
    _c('bluesky', 'Bluesky', 'Bluesky', 'bluesky', hosts=('bsky.app',), handle=r'[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+',
       build='bsky.app/profile/{h}', aliases=(r'bluesky|בלו ?סקיי',)),
    # shops and stores
    _c('etsy', 'Etsy', 'Etsy', 'etsy', hosts=('etsy.com',), handle=r'[A-Za-z0-9]{2,40}', build='www.etsy.com/shop/{h}',
       aliases=(r'etsy|אטסי',)),
    _c('ebay', 'eBay', 'eBay', 'ebay', hosts=('ebay.com', 'ebay.co.uk', 'ebay.de', 'ebay.fr', 'ebay.it', 'ebay.es',
                                              'ebay.ca', 'ebay.com.au'),
       handle=r'[A-Za-z0-9._-]{2,40}', build='www.ebay.com/usr/{h}', aliases=(r'ebay|איביי',)),
    _c('amazon', 'Amazon', 'Amazon', 'bag', hosts=('amazon.com', 'amazon.co.uk', 'amazon.de', 'amazon.fr', 'amazon.it',
                                                   'amazon.es', 'amazon.ca', 'amazon.com.au', 'amazon.in',
                                                   'amazon.co.jp', 'amzn.to', 'a.co'),
       labelled=True, aliases=(r'amazon|אמזון',)),
    _c('app_store', 'App Store', 'App Store', 'appstore', hosts=('apps.apple.com', 'itunes.apple.com'),
       aliases=(r'app ?store|אפ ?סטור',)),
    _c('google_play', 'Google Play', 'Google Play', 'googleplay', hosts=('play.google.com',),
       aliases=(r'google play|גוגל פליי',)),
    _c('steam', 'Steam', 'Steam', 'steam', hosts=('store.steampowered.com', 'steamcommunity.com'),
       aliases=(r'steam\b|סטים',)),
    _c('itch', 'itch.io', 'itch.io', 'itch', hosts=('itch.io',), handle=r'[a-z0-9-]{1,40}', build='{h}.itch.io',
       aliases=(r'itch\.io',)),
    _c('rss', 'RSS', 'RSS', 'rss', open_host=True, aliases=(r'\brss\b|פיד',)),
    _c('website', 'אתר', 'Website', 'globe', open_host=True, aliases=(r'אתר|website|site|בלוג|blog',)),
    _c('link', 'קישור', 'Link', 'link', open_host=True),     # a channel the registry does not know: its own label
)
BY_ID = {c.id: c for c in CHANNELS}
GENERIC = ('website', 'link', 'rss')            # shown with the customer's own label
FACT_IDS = ('whatsapp', 'phone', 'email')       # the sheet's own facts: the buttons and the contact rows draw them
NAVIGATION = ('waze', 'google_maps', 'apple_maps')      # built from the address
_NAV_URL = {
    'waze': 'https://waze.com/ul?q={q}',
    'google_maps': 'https://www.google.com/maps/search/?api=1&query={q}',
    'apple_maps': 'https://maps.apple.com/?q={q}',
}

# ---- icons -------------------------------------------------------------------------------------------------------------
_STROKE = ('stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"')
GLYPHS = {       # neutral glyphs, drawn here (not brand marks): a 24x24 line drawing, stroke = currentColor
    'phone': '<path d="M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2"/>',
    'sms': '<path d="M4 5.5A1.5 1.5 0 0 1 5.5 4h13A1.5 1.5 0 0 1 20 5.5v9a1.5 1.5 0 0 1-1.5 1.5H10l-4 4v-4h0A1.5 1.5 0 0 1 4 14.5z"/>'
           '<path d="M8 8.5h8M8 11.5h5"/>',
    'mail': '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 7 9 6 9-6"/>',
    'pin': '<path d="M12 21s7-6.2 7-11.5A7 7 0 0 0 5 9.5C5 14.8 12 21 12 21z"/><circle cx="12" cy="9.5" r="2.5"/>',
    'navigate': '<path d="M4 11.5 20 4l-7.5 16-2-6.5z"/>',
    'link': '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
    'globe': '<circle cx="12" cy="12" r="9"/><path d="M3 12h18"/><path d="M12 3c3.2 3.4 3.2 14.6 0 18"/><path d="M12 3c-3.2 3.4-3.2 14.6 0 18"/>',
    'user': '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4.4 3.6-7 8-7s8 2.6 8 7"/>',
    'bag': '<path d="M5 8h14l-1 12H6z"/><path d="M9 8V6a3 3 0 0 1 6 0v2"/>',
    'fork': '<path d="M7 3v7M4.5 3v4a2.5 2.5 0 0 0 5 0V3M7 10v11"/><path d="M17 21V3c-2.4 1.6-3 4.6-3 8h3"/>',
    'wallet': '<path d="M4 8V6a2 2 0 0 1 2-2h11v4"/><rect x="3" y="8" width="18" height="12" rx="2"/><circle cx="16.5" cy="14" r="1.2"/>',
    'video': '<rect x="3" y="6" width="12" height="12" rx="2"/><path d="m15 11 6-3v8l-6-3"/>',
    'chat': '<path d="M12 4c4.4 0 8 2.9 8 6.5S16.4 17 12 17c-.8 0-1.6-.1-2.3-.3L5 19l1-3.4C4.8 14.4 4 12.6 4 10.5 4 6.9 7.6 4 12 4z"/>',
    'bus': '<rect x="5" y="3" width="14" height="15" rx="2"/><path d="M5 11h14M8 21v-3M16 21v-3"/><circle cx="8.5" cy="14.5" r=".9"/><circle cx="15.5" cy="14.5" r=".9"/>',
}


def icon_svg(icon: str) -> str:
    """The inline SVG of an icon key: a brand mark (filled path) or a neutral glyph (line drawing). Decorative: the
    link carries the name. An unknown key raises."""
    if icon in ICONS.BRANDS:
        return (f'<svg viewBox="{ICONS.VIEWBOX}" fill="currentColor" aria-hidden="true" focusable="false">'
                f'<path d="{ICONS.BRANDS[icon]}"/></svg>')
    if icon in GLYPHS:
        return (f'<svg viewBox="{ICONS.VIEWBOX}" fill="none" stroke="currentColor" {_STROKE} aria-hidden="true" '
                f'focusable="false">{GLYPHS[icon]}</svg>')
    raise KeyError(f'no icon {icon!r}: a brand mark of channel_icons.BRANDS or a glyph of channels.GLYPHS')


def _check_registry() -> None:
    ids = [c.id for c in CHANNELS]
    if len(set(ids)) != len(ids):
        raise RuntimeError(f'channel ids repeat: {sorted({i for i in ids if ids.count(i) > 1})}')
    for c in CHANNELS:
        icon_svg(c.icon)
        if c.kind == 'web' and not (c.hosts or c.open_host):
            raise RuntimeError(f'channel {c.id}: a web channel has hosts or is open_host')
        for rx in (c.path, c.handle):
            if rx:
                re.compile(rx)
        for a in c.aliases:
            re.compile(a)
    for must in ('whatsapp', 'link', 'website', 'rss'):
        if must not in BY_ID:
            raise RuntimeError(f'channel {must} is required')


_check_registry()


# ---- addresses ---------------------------------------------------------------------------------------------------------
_HOST = re.compile(r'^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}[a-z0-9]$')
_SAFE_URL = re.compile(r"^[A-Za-z0-9._~:/?#\[\]@!$&'()*+,;=%-]+$")
_PRIVATE_TLD = {'local', 'localhost', 'internal', 'lan', 'test', 'invalid', 'home', 'corp', 'intranet'}
_NUMBER = re.compile(r'^\+?\d{6,15}$')
_EMAIL = re.compile(r"^[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,24}$")
_SCHEME = re.compile(r'^([A-Za-z][A-Za-z0-9+.-]*):')
_FORBIDDEN_SCHEMES = ('javascript', 'data', 'vbscript', 'file', 'blob', 'ftp', 'ws', 'wss')
# control characters, the markup/quoting characters, and the invisible ones that change what a reader sees: zero-width
# characters, bidi marks, embeddings and overrides (U+202A-202E), isolates (U+2066-2069), the BOM, the C1 controls
_CTRL = re.compile('[\\x00-\\x1f\\x7f-\\x9f<>"\\\\`{}|^\\u200b-\\u200f\\u2028\\u2029\\u202a-\\u202e\\u2060-\\u2064\\u2066-\\u2069\\ufeff]')


def _host_fits(c: Channel, host: str, path: str = '/') -> bool:
    """The host (and, for a 'host/prefix' entry, the path prefix) is one of the channel's. A host is its own or a
    subdomain of it: 'instagram.com.evil.example' and 'notinstagram.com' fit nothing."""
    if c.open_host:
        return True
    for h in c.hosts:
        name, _, prefix = h.partition('/')
        if prefix:      # 'google.com/maps': the host itself (or its www), and the prefix as a whole path segment
            p = path or '/'
            if host in (name, 'www.' + name) and (p == '/' + prefix or p.startswith('/' + prefix + '/')):
                return True
        elif host == name or host.endswith('.' + name):
            return True
    return False


def _problems_for_url(c: Channel, url: str) -> list[str]:
    """Why a canonical address is not one of this channel (empty when it is)."""
    out: list[str] = []
    if not isinstance(url, str) or not url or len(url) > MAX_URL:
        return ['url_length']
    scheme_m = _SCHEME.match(url)
    scheme = scheme_m.group(1).lower() if scheme_m else ''
    if scheme in _FORBIDDEN_SCHEMES:
        return ['scheme_forbidden']
    if not _SAFE_URL.match(url):
        return ['url_characters']
    if c.kind == 'tel':
        return [] if url.startswith('tel:') and _NUMBER.match(url[4:]) else ['not_tel']
    if c.kind == 'sms':
        return [] if url.startswith('sms:') and _NUMBER.match(url[4:]) else ['not_sms']
    if c.kind == 'mail':
        return [] if url.startswith('mailto:') and _EMAIL.match(url[7:]) else ['not_mailto']
    if scheme == 'http':
        return ['not_https']
    if scheme != 'https' or not url.startswith('https://'):
        return ['not_https']
    try:
        parts = urlsplit(url)
        host = (parts.hostname or '').lower()
    except ValueError:                  # an unbalanced "[" (an IPv6 literal that is not one)
        return ['url_malformed']
    if '@' in parts.netloc:
        out.append('userinfo')
    try:
        port = parts.port
    except ValueError:
        port = -1
    if port not in (None, 443):
        out.append('port')
    if not _HOST.match(host) or host.rsplit('.', 1)[-1] in _PRIVATE_TLD:
        out.append('host_invalid')
    elif not _host_fits(c, host, parts.path):
        out.append('host_mismatch')
    if parts.fragment and not c.fragment:
        out.append('fragment')
    if c.path and not re.fullmatch(c.path, parts.path or '/'):
        # a shared-host channel (the catalogue on wa.me, a review link) must match its own path; a channel without a
        # path pattern accepts any path of its hosts
        out.append('path_mismatch')
    return out


def problems(entry) -> list[str]:
    """Why an entry {id, url, label?} is not valid (empty when it is): the unknown id, a URL whose host does not fit its
    channel, a scheme other than https/tel/sms/mailto, javascript:/data:, a label that is not plain text. This is the
    validation the fact sheet and the renderer both apply."""
    if not isinstance(entry, dict) or not set(entry) <= {'id', 'url', 'label'} or not {'id', 'url'} <= set(entry):
        return ['shape']
    c = BY_ID.get(entry['id'])
    if c is None:
        return ['unknown_channel']
    out = _problems_for_url(c, entry['url'])
    label = entry.get('label')
    if label is not None and (not isinstance(label, str) or not label.strip() or len(label) > MAX_LABEL
                              or _CTRL.search(label) or label != ' '.join(label.split())):
        out.append('label')
    return out


def check(entry) -> dict:
    """The entry, or ChannelError naming the first problem."""
    found = problems(entry)
    if found:
        raise ChannelError(found[0], f'{entry!r}: ' + ', '.join(found))
    return entry


def _canonical(c: Channel, raw: str) -> str:
    """The one https form of an address. It never repairs: an address with a user name (`https://wa.me@evil.com/x` is
    the host evil.com), a port other than 443, or no host at all (`https://#contact`) is refused with its code, so the
    read path records it instead of keeping a different address than the one the customer wrote."""
    try:
        parts = urlsplit(raw)
        host = (parts.hostname or '').lower()
        port = parts.port
    except ValueError as exc:
        raise ChannelError('url_malformed', f'{raw[:60]!r} is not an address') from exc
    if '@' in parts.netloc:
        raise ChannelError('userinfo', f'{raw[:60]!r} has a user name in it: not an address of a channel')
    if port not in (None, 443):
        raise ChannelError('port', f'{raw[:60]!r} has a port: not an address of a channel')
    if not host:
        raise ChannelError('host_missing', f'{raw[:60]!r} has no host')
    path = quote(parts.path, safe="/%:@+,;=~!$&'()*-._") if parts.path else ''
    query = '?' + quote(parts.query, safe="=&%:@+,;/?~!$'()*-._") if parts.query else ''
    frag = '#' + quote(parts.fragment, safe="/%:@+,;=~!$&'()*-._") if parts.fragment and c.fragment else ''
    return f'https://{host}{path}{query}{frag}'


def normalize(channel_id: str, raw: str, label: str | None = None) -> dict:
    """The one canonical entry for what the customer wrote for a channel: a link (with or without https://), an
    "@handle" (or the bare name, where the channel has handles), a phone number (where the channel has number links),
    tel:/sms:/mailto: for those channels. An address that is not the channel's raises ChannelError (never repaired:
    http:// is not upgraded, a host that does not fit is not accepted)."""
    c = BY_ID.get(channel_id)
    if c is None:
        raise ChannelError('unknown_channel', f'no channel {channel_id!r}')
    raw = ' '.join(str(raw or '').split())
    if not raw or len(raw) > 2 * MAX_URL:
        raise ChannelError('empty' if not raw else 'url_length', f'{channel_id}: the address is empty or too long')
    scheme_m = _SCHEME.match(raw)
    scheme = scheme_m.group(1).lower() if scheme_m else ''
    if scheme in _FORBIDDEN_SCHEMES:
        raise ChannelError('scheme_forbidden', f'{scheme}: is not an address of a channel')
    if c.kind in ('tel', 'sms'):
        from .fact_canon import parse_phone
        body = raw[len(scheme) + 1:] if scheme in ('tel', 'sms') else raw
        parsed = parse_phone(body)
        if not parsed.ok:
            raise ChannelError(f'not_{c.kind}', f'{body!r} is not a phone number')
        url = f'{c.kind}:{parsed.e164}'
    elif c.kind == 'mail':
        body = raw[7:] if scheme == 'mailto' else raw
        url = f'mailto:{body}'
    elif scheme == 'http':
        raise ChannelError('not_https', 'an http:// address is not accepted; https only')
    elif scheme == 'https':
        url = _canonical(c, raw)
    elif scheme in ('tel', 'sms', 'mailto'):
        raise ChannelError('wrong_scheme', f'{scheme}: is not an address of {channel_id}')
    elif _looks_like_name(c, raw):
        url = _from_name(c, raw)
    elif re.match(r'^(?:www\.)?[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+(?:[/?#]|$)', raw):
        url = _canonical(c, 'https://' + raw)
    else:
        url = _from_name(c, raw)
    entry = {'id': c.id, 'url': url}
    if label:
        entry['label'] = ' '.join(label.split())
    return check(entry)


def _looks_like_name(c: Channel, raw: str) -> bool:
    """A bare name ("@shop.il", "shop.il" on a channel with handles) is a name, not a host: a name that is also the
    host of a known channel ("instagram.com") stays an address."""
    if not (c.handle and c.build) or '/' in raw or raw.lower().startswith('www.'):
        return False
    name = raw[1:] if raw.startswith('@') else raw
    return bool(re.fullmatch(c.handle, name)) and (raw.startswith('@') or not _known_host(name.lower()))


def _from_name(c: Channel, raw: str) -> str:
    """The link of a bare "@name" or a phone number, for the channels that have them."""
    from .fact_canon import _PHONE, parse_phone
    if c.phone and _PHONE.fullmatch(raw):
        parsed = parse_phone(raw)
        if parsed.ok:
            return _canonical(c, 'https://' + c.phone.format(n=parsed.e164.lstrip('+')))
    if c.handle and c.build:
        name = raw[1:] if raw.startswith('@') else raw
        if not c.phone and (name.isdigit() or parse_phone(name).ok):
            raise ChannelError('handle_is_number', f'{raw!r} is a number, not a name on {c.id}')
        if re.fullmatch(c.handle, name):
            return _canonical(c, 'https://' + c.build.format(h=quote(name, safe='@.-_')))
        raise ChannelError('handle_invalid', f'{raw!r} is not a name on {c.id}')
    raise ChannelError('needs_link', f'{c.id} needs a link: a name or a number does not make an address')


def identify(url: str) -> str | None:
    """The id of the closed channel a canonical https address belongs to, by host (and path where hosts are shared);
    None for an address no channel claims (the generic link)."""
    try:
        parts = urlsplit(url)
        host = (parts.hostname or '').lower()
    except ValueError:
        return None
    for c in CHANNELS:
        if c.open_host or c.kind != 'web' or not _host_fits(c, host, parts.path):
            continue
        if c.path and not re.fullmatch(c.path, parts.path or '/'):
            continue
        return c.id
    return None


def navigation_url(channel_id: str, address: str) -> str:
    """The navigation link of an address on a navigation channel; the entry is checked like any other."""
    if channel_id not in _NAV_URL:
        raise KeyError(f'{channel_id!r} is not a navigation channel: {NAVIGATION}')
    if not (address or '').strip():
        raise ValueError('navigation needs an address')
    url = _NAV_URL[channel_id].format(q=quote(' '.join(address.split()), safe=''))
    check({'id': channel_id, 'url': url})
    return url


# ---- reading the customer's words --------------------------------------------------------------------------------------
_PREFIX = r'[ובלמהכש]{0,2}'
_WORDB = r'(?<![\w֐-׿])'
_WORDE = r'(?![\w֐-׿])'
_URL = re.compile(r'(?i)(?:\b(?:https?|ftp)://|\bwww\.)[^\s<>"«»“”]+')
_BAD_SCHEME = re.compile(r'(?i)(?<![\w-])(?:javascript|vbscript|data|file|blob):[^\s<>"«»“”]+')
_BARE = re.compile(r'(?i)(?<![\w@./:-])((?:[a-z0-9-]+\.)+[a-z]{2,24})((?:/[^\s<>"«»“”]*)?)')
_SMS = re.compile(r'(?i)(?<![\w-])sms:(\+?\d{6,15})')
_TRAIL = ' .,;:!?)]}»”\'"׳״…'
_NONE = re.compile(r'(?:אין(?: לנו| לי)?|בלי|ללא|no|without|we don.?t have)\s+(?:שום\s+|any\s+)?'
                   r'(?:רשתות(?: חברתיות)?|ערוצים|רשת חברתית|social(?: media| networks?)?|channels)', re.I)
_STOP_HANDLES = {'yes', 'no', 'none', 'soon', 'na', 'tbd', 'link', 'page', 'profile', 'account', 'available',
                 'here', 'our', 'ours', 'official', 'below', 'above', 'null', 'true', 'false'}
_ALIAS = {c.id: re.compile(_WORDB + _PREFIX + '(?:' + '|'.join(c.aliases) + ')' + _WORDE, re.I)
          for c in CHANNELS if c.aliases}
_LABEL_CLAUSE = re.compile(r'[,.;\n|()]')
# "<channel name>: <value>": the value is on the SAME line as the name (a value never crosses a newline), and is read
# further by _handle_of(): an "@name", or a single bare token that looks like a handle, never the next words of a sentence
_NAMED = {c.id: re.compile(_WORDB + _PREFIX + '(?:' + '|'.join(c.aliases) + r')[ \t]*(?P<sep>[:：]?)[ \t]*(?P<v>[^\n]{1,60})', re.I)
          for c in CHANNELS if c.aliases and (c.handle or c.phone) and c.id not in ('whatsapp', 'phone', 'email')}
_HANDLE_TOKEN = re.compile(r'@?[A-Za-z0-9._~-]+')
# what may follow a bare handle: the end of the line, a clause separator, a closing/opening bracket, "and"/"or"
_AFTER_BARE = re.compile(r'[ \t]*(?:$|[,;|()\u200f]|[.](?:\s|$)|(?:and|or|&|\+|ו|או)(?![A-Za-z0-9\u0590-\u05ff]))', re.I)


def _handle_of(value: str, sep: str) -> str | None:
    """The handle a "<channel name> <value>" line gives, or None when the value is not one. "@name" is a handle wherever
    it stands. A bare name needs the colon, and must be ONE token of handle characters standing alone in its clause:
    "Instagram: shop_il" and "Instagram: shop_il, Facebook: shopfb" are handles; "coming soon", "Cohen Law Office" and
    "Shop Name Here" are words, not handles (the channel is then reported as named without an address)."""
    m = _HANDLE_TOKEN.match(value)
    if not m:
        return None
    token = m.group(0)
    if token.startswith('@'):
        return token.rstrip('._-')
    if not sep:
        return None
    stripped = token.rstrip('._-')
    if stripped != token and token.endswith('.'):           # "shop_il." ends the sentence
        return stripped or None
    return stripped if _AFTER_BARE.match(value, m.end()) else None



@dataclass
class Found:
    """What a customer's words say about channels. `entries` are valid and canonical, in the order written;
    `rejected` are addresses that were written and are not valid ({'text', 'code'}); `unresolved` are channels the
    customer named with no address (ids): reported, never drawn."""
    entries: list = field(default_factory=list)
    rejected: list = field(default_factory=list)
    unresolved: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {'entries': [dict(e) for e in self.entries], 'rejected': list(self.rejected),
                'unresolved': list(self.unresolved)}


def _known_host(host: str) -> bool:
    """A host a closed channel owns (a 'host/prefix' entry owns the host itself and its www, not its subdomains)."""
    for c in CHANNELS:
        if c.open_host:
            continue
        for h in c.hosts:
            name, _, prefix = h.partition('/')
            if (host in (name, 'www.' + name)) if prefix else (host == name or host.endswith('.' + name)):
                return True
    return False


def _label_before(text: str, start: int) -> str | None:
    """The customer's own label for an address: the 1-4 words before "label: <address>" inside the same clause."""
    head = text[max(0, start - 80):start].rstrip()
    if not head.endswith((':', '：', '-', '–', '—')):
        return None
    clause = _LABEL_CLAUSE.split(head[:-1])[-1].strip(' \t-–—:')
    words = clause.split()
    if not 1 <= len(words) <= 4 or len(clause) > MAX_LABEL or _CTRL.search(clause) or re.search(r'\d{3,}', clause):
        return None
    return ' '.join(words)


def _alias_of(label: str) -> str | None:
    return next((cid for cid, rx in _ALIAS.items() if rx.fullmatch(label.strip()) or rx.search(label)), None)


def extract(text: str) -> Found:
    """Every channel address in a customer's words, normalised. The forms read: a link (https://..., www....,
    or a bare host of a known channel), "<channel name>: @handle" / "<channel name> @handle" (a bare name only after a
    colon), "<channel name>: <phone>" for the channels with number links, "sms:<number>". The address of a link no
    channel claims is the generic link, with the customer's own label when they wrote one ("הבלוג שלנו: https://...").
    More than MAX_CHANNELS, an http:// or javascript:/data: address, or a name that is not a name on its channel is
    reported in `rejected`. A channel named with no address is in `unresolved`. Deterministic; no model."""
    from .fact_canon import _PHONE, parse_phone
    src = (text or '')[:MAX_TEXT]
    found = Found()
    spans: list[tuple[int, int]] = []

    ordered: list[tuple[int, dict]] = []             # (position in the words, entry): the page keeps the customer's order

    def add(entry: dict, at: int) -> None:
        if any(e['id'] == entry['id'] and e['url'] == entry['url'] for _, e in ordered):
            return
        if len(ordered) >= MAX_CHANNELS:
            found.rejected.append({'text': entry['url'][:80], 'code': 'too_many'})
            return
        ordered.append((at, entry))

    def reject(span: str, code: str) -> None:
        item = {'text': span[:80], 'code': code}
        if item not in found.rejected and len(found.rejected) < MAX_CHANNELS:
            found.rejected.append(item)

    for m in _BAD_SCHEME.finditer(src):
        spans.append(m.span())
        reject(m.group(0), 'scheme_forbidden')
    candidates = [(m.start(), m.end(), m.group(0)) for m in _URL.finditer(src)]
    taken = [(s, e) for s, e, _ in candidates]
    for m in _BARE.finditer(src):
        host = m.group(1).lower()
        if _known_host(host) and not any(s <= m.start() < e for s, e in taken):
            candidates.append((m.start(), m.end(), m.group(0)))
    for start, end, raw in sorted(candidates):
        if any(s <= start < e for s, e in spans):
            continue
        spans.append((start, end))
        raw = raw.rstrip(_TRAIL)
        low = raw.lower()
        if low.startswith('http://') or low.startswith('ftp://'):
            reject(raw, 'not_https' if low.startswith('http://') else 'scheme_forbidden')
            continue
        if low.startswith('www.'):
            raw = 'https://' + raw
        elif not low.startswith('https://'):
            raw = 'https://' + raw
        try:
            cid = identify(_canonical(BY_ID['link'], raw))
            label = None
            if cid is None:
                label = _label_before(src, start)
                named = _alias_of(label) if label else None
                cid = 'link'
                if named and named not in ('rss', 'website', 'mastodon', 'link'):
                    # the label says "Facebook" and the host is not Facebook's (facebok.com, a look-alike): never drawn as a
                    # generic link that wears the name of a channel it is not
                    reject(raw, 'host_mismatch')
                    continue
                if named in ('rss', 'website', 'mastodon'):
                    try:                                 # the customer's label says what kind of address it is
                        normalize(named, raw)
                        cid = named
                    except ChannelError:
                        cid = 'link'
            if cid in GENERIC:
                label = label or (urlsplit(raw).hostname or '').removeprefix('www.')[:MAX_LABEL]
                if label in (BY_ID[cid].he, BY_ID[cid].en):
                    label = None if cid != 'link' else label
            add(normalize(cid, raw, label if cid in GENERIC else None), start)
        except ChannelError as exc:
            reject(raw, exc.code)
    for m in _SMS.finditer(src):
        try:
            add(normalize('sms', m.group(1)), m.start())
        except ChannelError as exc:
            reject(m.group(0), exc.code)
    masked = list(src)
    for s, e in spans:          # NUL, not a space: a space lets the next word read as the value of the name before it
        masked[s:e] = '\x00' * (e - s)
    flat = ''.join(masked)
    for c in CHANNELS:
        if c.id not in _NAMED:
            continue
        for m in _NAMED[c.id].finditer(flat):
            value = m.group('v').strip()
            sep = m.group('sep')
            phone = _PHONE.match(value)
            if c.phone and sep and phone and parse_phone(phone.group(0)).ok:
                try:
                    add(normalize(c.id, phone.group(0)), m.start())
                except ChannelError as exc:
                    reject(phone.group(0), exc.code)
                continue
            if not (c.handle and c.build):
                continue
            token = _handle_of(value, sep)
            if not token or token.lstrip('@').lower() in _STOP_HANDLES:
                continue
            try:
                add(normalize(c.id, token), m.start())
            except ChannelError as exc:
                reject(token, exc.code)
    found.entries = [e for _, e in sorted(ordered, key=lambda t: t[0])]
    from .site_content.facts import negated
    have = {e['id'] for e in found.entries}
    for cid, rx in _ALIAS.items():
        if cid in FACT_IDS or cid in have or cid in found.unresolved or cid in ('website', 'link', 'rss', 'phone', 'email'):
            continue
        for m in rx.finditer(flat):
            if not negated(flat, m.start()):
                found.unresolved.append(cid)
                break
    return found


def serialize(entries) -> str:
    """The entries as the customer's own addresses, in the one form extract() reads back: 'label: <address>' for a
    labelled generic link, else '<address>'; joined by '; '."""
    out = []
    for e in entries or ():
        check(e)
        out.append((f"{e['label']}: " if e.get('label') else '') + e['url'])
    return '; '.join(out)


def reader(text: str) -> str | None:
    """page_requirements' reader of the field `channels`: the serialised addresses in a customer's words, 'none' when
    they say they have no channels, else None (the field is not stated)."""
    found = extract(text)
    if found.entries:
        return serialize(found.entries)
    return 'none' if _NONE.search(text or '') else None


LINE_PREFIX = "Channels (the customer's own addresses; show exactly these, as icons with links): "
NONE_LINE = 'Channels: the customer said the business has none (draw no channel icons).'


def brief_line(stored: str | None) -> list[str]:
    """The approved brief's line for the stored answer of the intake question (page_requirements.brief_lines)."""
    if not stored:
        return []
    if stored == 'none':
        return [NONE_LINE]
    found = extract(stored)
    return [LINE_PREFIX + serialize(found.entries)] if found.entries else []


def from_prompt(prompt: str, customer: str) -> Found:
    """The sheet's channels: every address in the customer's own words (the request and the brief lines that quote the
    customer) and in the approved brief's channel line (the answer of the intake question), once each."""
    parts = [customer or '']
    for line in (prompt or '').splitlines():
        if line.startswith(LINE_PREFIX):
            parts.append(line[len(LINE_PREFIX):])
    return extract('\n'.join(parts))


# Copy that CLAIMS a channel is copy that tells the reader where to find or reach the business there. Copy that merely has a
# platform's name as its topic ("campaign management on Facebook", "a video-editing course for YouTube", "Telegram Cafe",
# "Instagram-worthy dishes") claims nothing and is not judged. A claim has one of these cues in the same clause as the name:
_CLAUSE_END = re.compile(r'[.!?;\n]')
_CLAIM_BEFORE = re.compile(          # an invitation to the reader, "us" and the channel, in that order
    r'(?:עקבו|עקוב|עוקבים|בקרו|בקר|מצאו|הצטרפו|הצטרף|דברו|כתבו|שלחו|פנו|צרו|הוסיפו|היכנסו|הכירו|קראו|צפו|האזינו)'
    r'(?:\s+\S+){0,3}?\s+(?:אחרינו|אחרי|אותנו|אלינו|לנו|שלנו|איתנו|עמנו|אצלנו|קשר)(?:\s+\S+){0,3}?\s*$'
    r'|(?:קבלו|קבל|תקבלו)\s+עדכונים(?:\s+אצלנו)?\s*$'
    r'|\bsubscribe\s+(?:to\s+us\s+)?on\s*$'
    r'|\b(?:follow|find|message|dm|contact|reach|chat\s+with|talk\s+to|speak\s+to|join|visit|like|friend|add|hit|check\s+us|'
    r'check\s+out|catch|see|watch|listen\s+to)\b(?:\s+\S+){0,3}?\s+(?:us|me)\b(?:\s+\S+){0,3}?\s*$'
    r'|(?:find|follow|join|message|contact)\s+us\s*[:\-]?\s*$', re.I)
_CLAIM_AFTER = re.compile(            # the name is the business's own: "הפייסבוק שלנו", "Instagram: @x", "our Instagram page"
    r'\s*(?:שלנו|שלי|של\s+העסק|שלכם)'
    r'|\s*[:：]\s*\S'
    r'|\s+@\w'
    r'|\s+(?:page|profile|channel|account|group|handle|link)\b'
    r'|\s+(?:הרשמי|הרשמית)', re.I)
_OUR_BEFORE = re.compile(r'\b(?:our|my)\s+(?:official\s+)?$', re.I)
_OUR_AFTER = re.compile(r'\s*(?:$|[.,!?:;)]|(?:page|profile|channel|account|group|handle|link)\b)', re.I)


def copy_claims(text: str) -> list[str]:
    """Ids of channels (copy_word) that a model's copy CLAIMS: it tells the reader to find, follow, message or visit the
    business there, or calls the channel the business's own. A platform that is only the topic of the sentence is not a
    claim. site_content.validate flags a claim for a channel the page does not have."""
    src = text or ''
    out: list[str] = []
    for c in CHANNELS:
        if not c.copy_word or c.id not in _ALIAS or c.id in out:
            continue
        for m in _ALIAS[c.id].finditer(src):
            starts = [k.end() for k in _CLAUSE_END.finditer(src, 0, m.start())]
            before = src[(starts[-1] if starts else 0):m.start()]
            after = src[m.end():m.end() + 40]
            if after.startswith('-'):           # "Instagram-worthy": a compound word, the platform is an adjective
                continue
            if (_CLAIM_BEFORE.search(before[-60:]) or _CLAIM_AFTER.match(after)
                    or (_OUR_BEFORE.search(before) and _OUR_AFTER.match(after))):
                out.append(c.id)
                break
    return out


# ---- the component -----------------------------------------------------------------------------------------------------
LIST_LABEL = {'he': 'ערוצים ורשתות', 'en': 'Channels and social networks'}
NAV_LABEL = {'he': 'ניווט', 'en': 'Navigate'}
LAYOUTS = ('row', 'list', 'inline')


def _name(c: Channel, lang: str) -> str:
    return c.he if lang == 'he' else c.en


def link(entry: dict, *, lang: str = 'he', layout: str = 'row') -> str:
    """One channel link: the accessible name on the <a>, the icon decorative. The name is the customer's own label when
    they gave one, else the channel's name. Everything written into the markup is escaped."""
    check(entry)
    if lang not in LANGS:
        raise ValueError(f'language {lang!r} is not one of {LANGS}')
    if layout not in LAYOUTS:
        raise ValueError(f'layout {layout!r} is not one of {LAYOUTS}')
    c = BY_ID[entry['id']]
    name = entry.get('label') or _name(c, lang)
    if entry.get('label') and c.id not in GENERIC:
        name = f'{_name(c, lang)}: {entry["label"]}'
    shown = layout != 'row' or c.labelled or c.id in GENERIC
    web = entry['url'].startswith('https://')
    rel = ' rel="noopener noreferrer"' if web else ''
    text = f'<span class="chan-name">{html.escape(name, quote=True)}</span>' if shown else ''
    klass = 'chan chan--named' if shown else 'chan'
    return (f'<a class="{klass}" href="{html.escape(entry["url"], quote=True)}"{rel} '
            f'aria-label="{html.escape(name, quote=True)}" data-channel="{html.escape(c.id, quote=True)}">'
            f'{icon_svg(c.icon)}{text}</a>')


def render(entries, *, lang: str = 'he', layout: str = 'row') -> str:
    """The icon row / contact list. `layout`: 'row' (icons; a neutral glyph carries its name), 'list' (icon and name,
    one per line: the contact section), 'inline' (small, inside a sentence: the navigation links). No entries -> '':
    a channel that was not given is not rendered. An invalid entry raises (the sheet validated it before)."""
    items = list(entries or ())
    if len(items) > MAX_CHANNELS:
        raise ValueError(f'{len(items)} channels: at most {MAX_CHANNELS} are drawn')
    if not items:
        return ''
    cells = ''.join(f'<li>{link(e, lang=lang, layout=layout)}</li>' for e in items)
    return (f'<ul class="chans chans--{layout}" aria-label="{html.escape(LIST_LABEL[lang], quote=True)}">{cells}</ul>')


def navigation(address: str, *, lang: str = 'he', skip=()) -> str:
    """The navigation links of an address (Waze, Google Maps, Apple Maps), as icons with their names: the former text
    link to Waze, as channels. `skip`: navigation channels the customer gave their own link for (it is drawn in their
    channel list; the address-built one is not drawn beside it). All skipped -> ''."""
    entries = [{'id': cid, 'url': navigation_url(cid, address)} for cid in NAVIGATION if cid not in set(skip)]
    if not entries:
        return ''
    cells = ''.join(f'<li>{link(e, lang=lang, layout="inline")}</li>' for e in entries)
    return (f'<div class="directions">{html.escape(NAV_LABEL[lang])}: '
            f'<ul class="chans chans--inline" aria-label="{html.escape(NAV_LABEL[lang], quote=True)}">{cells}</ul></div>')


# The stylesheet of the component. Colours are `currentColor` (the surrounding component's text colour), sizes follow the
# page's root size, every direction is a logical property. A touch target is 44px at least; the focus ring is visible.
CSS = """
.chans { display: flex; flex-wrap: wrap; align-items: center; gap: .5rem; list-style: none; margin: 0; padding: 0; }
.chans li { margin: 0; padding: 0; }
a.chan { display: inline-flex; align-items: center; justify-content: center; gap: .5rem; box-sizing: border-box;
  min-width: 44px; min-height: 44px; padding: .5rem; border-radius: var(--radius); color: inherit; text-decoration: none;
  border: 1px solid color-mix(in srgb, currentColor 28%, transparent); line-height: 1.2; }
a.chan svg { width: 1.5rem; height: 1.5rem; flex: none; display: block; }
a.chan:hover { background: color-mix(in srgb, currentColor 10%, transparent); }
a.chan:focus-visible { outline: 3px solid currentColor; outline-offset: 2px; }
a.chan--named { padding-inline: .75rem; }
a.chan .chan-name { font-size: .9375rem; font-weight: 400; overflow-wrap: anywhere; }
.chans--list { display: grid; grid-template-columns: repeat(auto-fill, minmax(11rem, 1fr)); gap: .5rem; }
.chans--list a.chan { justify-content: flex-start; width: 100%; }
.chans--inline { display: inline-flex; vertical-align: middle; gap: .375rem; }
.chans--inline a.chan { border-color: transparent; }
.chans--inline a.chan .chan-name { font-size: .875rem; }
div.directions { display: flex; flex-wrap: wrap; align-items: center; gap: .5rem; }
.channels-block { margin-block-start: 1rem; }
@media (prefers-reduced-motion: no-preference) { a.chan { transition: background-color .15s; } }
"""
