"""The hero's background video (warehouse 137, released by the owner on 2026-12-04 for background video on sites:
inbox/011 order 3, "כן לשניהם").

A site's hero can play a short, silent, looping video behind its headline. What this module decides, all in code:

  Limits   an MP4 (H.264) file of at most MAX_BYTES, at most MAX_SECONDS long and at most 720p (long side <= 1280 px,
           short side <= 720 px). A file over a limit, of another type or that cannot be read is refused with a
           VideoRefused that names the limit and the measured value (`code`, `reason`, `reason_he`); it is never dropped
           silently and never trimmed or re-encoded here.
  Facts    the limits are read from every place a file states them: the duration from the movie header and from the video
           track's own header (the larger counts), the size from the track header and from the sample entry's coded size
           (the larger counts). A file whose headers disagree is judged by the worst of them.
  Source   the bytes come from the site's own files: `carry` makes the repository entry assets/148ai-video-1.mp4 (the
           envelope of repository_assets, the same carriage as the photos), and the page names that path. A page whose
           video is anything else -- an address with a scheme or a host, a path outside assets/ -- raises: a video is never
           hot-linked. `from_media_store` reads a customer's file from the tenant media store through its rights gate
           (media_store.deliver: a file with no rights record is refused) and checks it the same way.
  Loading  the page never names the file in a `src`: the <source> carries it in data-src, and the page's script (SCRIPT)
           sets it only on a screen at least 768 px wide, without Save-Data and without prefers-reduced-motion. In every
           other case nothing is fetched and the poster (the hero picture) is what the visitor sees. Without JavaScript too.
  Control  a visible pause/play button, keyboard reachable (a real <button>), its accessible name in the page's language
           (LABELS), at the inline end of the hero (the left on a right-to-left page).
  Contrast the headline's card over the video is the page colour at the smallest opacity (`scrim`) at which every text
           colour of the card keeps 4.5:1 over ANY frame: the card is checked over a black and a white pixel, the two
           ends of what a frame can put behind it.

Nothing here calls a provider or the network. Stock footage (Pexels) and generated video are not part of this (a
follow-up: Pexels needs an API key the owner does not have yet; generated video stays off).
"""
from __future__ import annotations

import hashlib
import re
import struct

MAX_BYTES = 2_000_000           # 2 MB
MAX_SECONDS = 10.0
MAX_LONG_SIDE = 1280            # 720p: 1280 x 720, either way up
MAX_SHORT_SIDE = 720
MIN_WIDTH_PX = 768              # below this width the visitor sees the poster only
MIME = 'video/mp4'
H264 = (b'avc1', b'avc3')
MAX_BOXES = 4096                # every walk of the file's boxes has a bound
SCRIM_TEXTS = ('--color-text', '--color-muted', '--color-primary')   # every text colour the hero's card holds
SCRIM_MIN_RATIO = 4.5
LOCAL_SRC = re.compile(r'assets/148ai-video-[0-9]{1,3}\.mp4')
SHA256 = re.compile(r'[0-9a-f]{64}')
META_KEYS = ('src', 'sha256', 'bytes', 'seconds', 'width', 'height', 'codec')

# the button's accessible name, per language of the page (a language code); a language without labels raises
LABELS = {
    'he': {'pause': 'השהיית סרטון הרקע', 'play': 'הפעלת סרטון הרקע'},
    'ar': {'pause': 'إيقاف فيديو الخلفية مؤقتًا', 'play': 'تشغيل فيديو الخلفية'},
    'en': {'pause': 'Pause the background video', 'play': 'Play the background video'},
}


class VideoRefused(ValueError):
    """The video cannot be on the page. `code` is the reason's name, `reason` says it with the numbers, `reason_he` is the
    customer's sentence."""

    def __init__(self, code: str, reason: str, reason_he: str):
        super().__init__(f'{code}: {reason}')
        self.code, self.reason, self.reason_he = code, reason, reason_he


def _refuse(code: str, reason: str, he: str):
    raise VideoRefused(code, reason, he)


def _boxes(data: bytes, start: int, end: int):
    """(type, body start, box end) of each box between start and end. A box that runs past its parent raises."""
    i, n = start, 0
    while i + 8 <= end:
        n += 1
        if n > MAX_BOXES:
            _refuse('unreadable', f'more than {MAX_BOXES} boxes', 'לא הצלחנו לקרוא את קובץ הווידאו.')
        size, kind = struct.unpack('>I4s', data[i:i + 8])
        head = 8
        if size == 1:
            if i + 16 > end:
                _refuse('unreadable', f'a box at byte {i} is cut short', 'לא הצלחנו לקרוא את קובץ הווידאו.')
            size, head = struct.unpack('>Q', data[i + 8:i + 16])[0], 16
        elif size == 0:
            size = end - i
        if size < head or i + size > end:
            _refuse('unreadable', f'the box {kind!r} at byte {i} does not fit its file', 'לא הצלחנו לקרוא את קובץ הווידאו.')
        yield kind, i + head, i + size
        i += size


def _child(data: bytes, start: int, end: int, kind: bytes):
    for k, s, e in _boxes(data, start, end):
        if k == kind:
            return s, e
    return None


def probe(data: bytes) -> dict:
    """{'seconds', 'width', 'height', 'codec'} of an MP4 file, read from its own boxes (no external program). The first
    video track counts. Raises VideoRefused when the file is not an MP4 or has no readable video track."""
    if not isinstance(data, (bytes, bytearray)) or not data:
        _refuse('empty', 'the file has no bytes', 'הקובץ ריק.')
    data = bytes(data)
    if len(data) < 12 or data[4:8] != b'ftyp':
        _refuse('not_mp4', 'the file is not an MP4 (no ftyp box)', 'הקובץ אינו סרטון MP4. אפשר להעלות סרטון MP4 (H.264).')
    moov = _child(data, 0, len(data), b'moov')
    if moov is None:
        _refuse('unreadable', 'the MP4 has no moov box', 'לא הצלחנו לקרוא את קובץ הווידאו.')
    mvhd = _child(data, *moov, b'mvhd')
    if mvhd is None:
        _refuse('unreadable', 'the MP4 has no mvhd box', 'לא הצלחנו לקרוא את קובץ הווידאו.')
    try:
        return _facts(data, moov, mvhd)
    except (struct.error, IndexError):      # any box cut short is an unreadable file, never another exception
        _refuse('unreadable', 'a box of the video track is cut short', 'לא הצלחנו לקרוא את קובץ הווידאו.')


def _time(data: bytes, box: tuple, name: str) -> float:
    """Seconds of an mvhd or mdhd box (the same layout): version 0 or 1 only, the body as long as the fields it reads."""
    s, e = box
    if e <= s or data[s] not in (0, 1):
        _refuse('unreadable', f'the {name} box has the version {data[s] if e > s else None}, not 0 or 1',
                'לא הצלחנו לקרוא את קובץ הווידאו.')
    need = 32 if data[s] == 1 else 20
    if e - s < need:
        _refuse('unreadable', f'the {name} box is {e - s} bytes, its fields need {need}',
                'לא הצלחנו לקרוא את קובץ הווידאו.')
    if data[s] == 1:
        timescale, duration = struct.unpack('>IQ', data[s + 20:s + 32])
    else:
        timescale, duration = struct.unpack('>II', data[s + 12:s + 20])
    if not timescale:
        _refuse('unreadable', f'the {name} box has a timescale of 0', 'לא הצלחנו לקרוא את קובץ הווידאו.')
    return duration / timescale


def _facts(data: bytes, moov: tuple, mvhd: tuple) -> dict:
    movie = _time(data, mvhd, 'mvhd')
    for kind, ts, te in _boxes(data, *moov):
        if kind != b'trak':
            continue
        mdia = _child(data, ts, te, b'mdia')
        hdlr = mdia and _child(data, *mdia, b'hdlr')
        if not hdlr or data[hdlr[0] + 8:hdlr[0] + 12] != b'vide':
            continue
        tkhd = _child(data, ts, te, b'tkhd')
        mdhd = _child(data, *mdia, b'mdhd')
        minf = _child(data, *mdia, b'minf')
        stbl = minf and _child(data, *minf, b'stbl')
        stsd = stbl and _child(data, *stbl, b'stsd')
        if not tkhd or not mdhd or not stsd or tkhd[1] - tkhd[0] < 84 or stsd[1] - stsd[0] < 8 + 36:
            _refuse('unreadable', 'the video track is missing its headers or sample description',
                    'לא הצלחנו לקרוא את קובץ הווידאו.')
        if struct.unpack('>I', data[stsd[0] + 4:stsd[0] + 8])[0] < 1:
            _refuse('unreadable', 'the sample description has no entry', 'לא הצלחנו לקרוא את קובץ הווידאו.')
        track = _time(data, mdhd, 'mdhd')
        width, height = (v >> 16 for v in struct.unpack('>II', data[tkhd[1] - 8:tkhd[1]]))
        entry = stsd[0] + 8                  # the first sample entry: size, type, 6 + 2 + 16 bytes, then width and height
        coded_w, coded_h = struct.unpack('>HH', data[entry + 32:entry + 36])
        codec = data[entry + 4:entry + 8]
        return {'seconds': round(max(movie, track), 3), 'width': max(width, coded_w), 'height': max(height, coded_h),
                'codec': codec.decode('latin-1')}
    _refuse('no_video_track', 'the MP4 has no video track', 'בקובץ אין רצועת וידאו.')


def check(data: bytes) -> dict:
    """The file's facts ({'bytes', 'sha256', 'seconds', 'width', 'height', 'codec'}) when it is within every limit;
    VideoRefused otherwise, naming the limit and the measured value."""
    size = len(data or b'')
    if size > MAX_BYTES:            # before reading it: a file over the size limit is refused as such
        _refuse('too_large', f'{size:,} bytes is over the limit of {MAX_BYTES:,} bytes (2 MB)',
                f'הסרטון שוקל {size / 1_000_000:.1f} MB; המגבלה היא 2 MB. אפשר לקצר אותו או להקטין את האיכות.')
    meta = probe(data)
    meta.update(bytes=size, sha256=hashlib.sha256(data).hexdigest())
    within(meta)
    return meta


def within(meta: dict) -> None:
    """The limits on a video's facts (what `check` measured, or what a page's content says): VideoRefused when any is over,
    or when a fact is of the wrong type (a codec that is not text, a size that is not a number, a digest that is not
    64 lowercase hex characters): content of a page is data, and a wrong type is refused, never a stray exception."""
    if not isinstance(meta, dict):
        _refuse('bad_facts', f'the video facts are {type(meta).__name__}, not a dict', 'פרטי הסרטון אינם תקינים.')
    for key in ('codec', 'sha256', 'bytes', 'seconds', 'width', 'height'):
        if key not in meta:
            _refuse('bad_facts', f'the video facts have no {key!r}', 'פרטי הסרטון אינם תקינים.')
    if not isinstance(meta['codec'], str):
        _refuse('bad_facts', f'the codec is {type(meta["codec"]).__name__}, not text', 'פרטי הסרטון אינם תקינים.')
    for key in ('bytes', 'seconds', 'width', 'height'):
        v = meta[key]
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            _refuse('bad_facts', f'{key} is {v!r} ({type(v).__name__}), not a number', 'פרטי הסרטון אינם תקינים.')
    if not isinstance(meta['sha256'], str) or not SHA256.fullmatch(meta['sha256']):
        _refuse('bad_facts', f'sha256 {meta["sha256"]!r} is not 64 lowercase hex characters', 'פרטי הסרטון אינם תקינים.')
    if meta['codec'].encode('latin-1', 'replace') not in H264:
        _refuse('not_h264', f'the video is {meta["codec"]!r}, not H.264 (avc1)',
                'הסרטון אינו בקידוד H.264. אפשר לייצא אותו מחדש כ-MP4 (H.264).')
    if meta['bytes'] > MAX_BYTES:
        _refuse('too_large', f'{meta["bytes"]:,} bytes is over the limit of {MAX_BYTES:,} bytes (2 MB)',
                f'הסרטון שוקל {meta["bytes"] / 1_000_000:.1f} MB; המגבלה היא 2 MB.')
    if not 0 < meta['seconds'] <= MAX_SECONDS:
        _refuse('too_long', f'{meta["seconds"]} s is over the limit of {MAX_SECONDS:g} s',
                f'הסרטון באורך {meta["seconds"]:g} שניות; המגבלה היא {MAX_SECONDS:g} שניות.')
    w, h = meta['width'], meta['height']
    if not (0 < max(w, h) <= MAX_LONG_SIDE and 0 < min(w, h) <= MAX_SHORT_SIDE):
        _refuse('too_big_resolution', f'{w}x{h} is over 720p ({MAX_LONG_SIDE}x{MAX_SHORT_SIDE})',
                f'הסרטון ברזולוציה {w}x{h}; המגבלה היא 720p ({MAX_LONG_SIDE}x{MAX_SHORT_SIDE}).')


def carry(data: bytes, index: int = 1):
    """(CarriedImage of the video at assets/148ai-video-<index>.mp4, the page's `video` content) for a file within the
    limits. The CarriedImage puts the file in the repository (repository_assets: the envelope, its digest, its type)."""
    from ..repository_assets import CarriedImage, asset_path
    meta = check(data)
    carried = CarriedImage(f'148ai-asset://video/{index}', asset_path('video', index, MIME), data, MIME)
    return carried, {'src': carried.path, **{k: meta[k] for k in META_KEYS if k != 'src'}}


def from_media_store(store, ref, index: int = 1):
    """A customer's video from the tenant media store, carried as `carry` does. It is read through `deliver`, the store's
    rights gate (media_store.TenantMediaStore.deliver: this account's own file, its digest and size checked, and only with
    a rights record that allows it): a file with no rights record is refused, never read. The size the reference states
    is checked first, so a file over the limit costs no read. The store's own refusals (MediaNotFound, RightsError) pass
    through."""
    if getattr(ref, 'mime', None) != MIME:
        _refuse('not_mp4', f'the stored file is {getattr(ref, "mime", None)!r}, not {MIME}',
                'הקובץ אינו סרטון MP4. אפשר להעלות סרטון MP4 (H.264).')
    size = getattr(ref, 'size', None)
    if isinstance(size, int) and not isinstance(size, bool) and size > MAX_BYTES:
        _refuse('too_large', f'{size:,} bytes is over the limit of {MAX_BYTES:,} bytes (2 MB)',
                f'הסרטון שוקל {size / 1_000_000:.1f} MB; המגבלה היא 2 MB. אפשר לקצר אותו או להקטין את האיכות.')
    return carry(store.deliver(ref), index)


def page_video(video: dict) -> dict:
    """The page's `video` content, checked: its facts within the limits and its file one of the site's own. Raises."""
    if not isinstance(video, dict) or set(video) != set(META_KEYS):
        raise ValueError(f'hero video needs exactly {sorted(META_KEYS)} (made by hero_video.carry), got {video!r}')
    if not LOCAL_SRC.fullmatch(str(video['src'])):
        _refuse('not_local', f'the video {video["src"]!r} is not one of the site\'s own files (assets/148ai-video-N.mp4)',
                'הסרטון חייב להיות קובץ של האתר עצמו.')
    within(video)
    return video


# ---- the card's opacity over the video ----------------------------------------------------------------------------
def _rgb(h: str) -> tuple:
    h = h.lstrip('#')
    if not re.fullmatch(r'[0-9a-fA-F]{6}', h):
        raise ValueError(f'colour {h!r} is not #rrggbb')
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _lum(rgb) -> float:
    def lin(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _ratio(a: float, b: float) -> float:
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


def card_ok(text: str, bg: str, alpha: float) -> bool:
    """Does `text` keep SCRIM_MIN_RATIO on the page colour `bg` at opacity `alpha` over ANY pixel? The card's colour runs
    between bg over black and bg over white (CSS color-mix in sRGB); the ratio is monotonic in between, so both ends
    passing on the same side of the text's luminance is every frame passing."""
    t, b = _lum(_rgb(text)), _rgb(bg)
    ends = [_lum(tuple(alpha * c + (1 - alpha) * under for c in b)) for under in (0, 255)]
    same_side = (ends[0] - t) * (ends[1] - t) > 0
    return same_side and all(_ratio(t, e) >= SCRIM_MIN_RATIO for e in ends)


def scrim(tokens: dict) -> int:
    """The card's opacity in percent: the smallest whole percent at which every text colour of the card passes
    `card_ok`. A contract with which even the opaque card fails raises (never a default)."""
    bg = tokens['--color-bg']
    texts = [tokens[k] for k in SCRIM_TEXTS]
    for pct in range(1, 101):
        if all(card_ok(t, bg, pct / 100) for t in texts):
            return pct
    raise ValueError(f'no opacity of {bg} keeps {SCRIM_MIN_RATIO}:1 for {texts}')


# ---- the page's script --------------------------------------------------------------------------------------------
# The file is named in data-src only. It is set (and so fetched) only on a wide screen, without Save-Data and without
# reduced motion; the button shows only when the video is there to control. A play() the browser refuses leaves the
# button on "play". A later switch to reduced motion pauses it.
SCRIPT = ('<script>(function(){var v=document.querySelector("video[data-hero-video]"),b=document.querySelector('
          '".hero-video-toggle");if(!v||!b)return;var m=function(q){return window.matchMedia(q).matches;},'
          'c=navigator.connection;if(!m("(min-width: ' + str(MIN_WIDTH_PX) + 'px)")||m("(prefers-reduced-motion: reduce)")'
          '||(c&&c.saveData))return;var s=v.querySelector("source[data-src]");s.src=s.getAttribute("data-src");'
          'v.muted=true;v.load();var set=function(p){b.classList.toggle("is-paused",p);b.setAttribute("aria-label",'
          'p?b.getAttribute("data-play"):b.getAttribute("data-pause"));};b.hidden=false;'
          'b.addEventListener("click",function(){if(v.paused){set(false);var r=v.play();if(r&&r.catch)r.catch('
          'function(){set(true);});}else{v.pause();set(true);}});var r=v.play();if(r&&r.catch)r.catch(function(){'
          'set(true);});var q=window.matchMedia("(prefers-reduced-motion: reduce)"),f=function(e){'
          'if(e.matches){v.pause();set(true);}};if(q.addEventListener)q.addEventListener("change",f);else if(q.addListener)'
          'q.addListener(f);})();</script>')

_PAUSE = ('<svg class="i-pause" width="24" height="24" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true" '
          'focusable="false"><rect x="6" y="4" width="4" height="16"/><rect x="14" y="4" width="4" height="16"/></svg>')
_PLAY = ('<svg class="i-play" width="24" height="24" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true" '
         'focusable="false"><path d="M7 4v16l13-8z"/></svg>')


def markup(video: dict, poster: dict, lang: str, esc) -> tuple[str, str]:
    """(the background: the poster picture and the video over it, the button) of a checked video. `esc` escapes an
    attribute value. A page language without labels raises."""
    if lang not in LABELS:
        raise ValueError(f'the video button has no words for language {lang!r}; it has {sorted(LABELS)}')
    words = LABELS[lang]
    size = ''.join(f' {k}="{int(poster[k])}"' for k in ('width', 'height') if poster.get(k))
    bg = (f'<video class="hero-video" data-hero-video muted playsinline loop autoplay preload="metadata" '
          f'poster="{esc(poster["src"])}" aria-hidden="true" tabindex="-1"{size}>'
          f'<source data-src="{esc(video["src"])}" type="{MIME}"></video>')
    button = (f'<button class="btn btn-secondary hero-video-toggle" type="button" aria-label="{esc(words["pause"])}" '
              f'data-pause="{esc(words["pause"])}" data-play="{esc(words["play"])}" hidden>{_PAUSE}{_PLAY}</button>')
    return bg, button
