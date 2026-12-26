"""The hero's background video (warehouse 137, released by the owner on 2026-12-04 for background video on sites:
inbox/011 order 3, "כן לשניהם").

A site's hero can play a short, silent, looping video behind its headline. What this module decides, all in code:

  One layout  The platform carries exactly ONE MP4 layout: the one `write` produces from a file's facts (timescale, the
              sample durations, the sync samples, the sample sizes, one SPS, one PPS and the slice payload). `check`
              accepts a file only when `write(read(file)) == file` byte for byte. A box a player might read and a
              parser might not (ctts, edts/elst, udta, free, a second track, an audio track, fragments, stz2, pasp, a
              repeated table, a box the reader does not know) is not in that layout, so there is nothing to disagree
              about: the bytes the gate judged are the bytes the player gets. (Review 5 of PR #660 found that a lenient
              parser, however many places it reads, always misses a place a player reads: seven reviews, each with a new
              file that played past a limit. The decision of 2026-12-05 replaced the parser by this form.)
  Facts       the limits are then read from facts that are the file: the length is the sum of the sample durations over the
              timescale; the size is the SPS's, with its cropping. Also checked: the samples tile the mdat box exactly and
              hold only slice NAL units (types 1 and 5) with no start code inside any NAL unit (`00 00 00`, `00 00 01`, `00 00 02`
              are forbidden inside a NAL unit by H.264 7.4.1, and FFmpeg and Chromium restart at one: a second SPS or a B slice
              can hide behind it in an SPS, a PPS or a sample; each is scanned, round 8); the stts
              covers every sample with a duration of at least 1; the sync samples start at 1 and rise; at most
              MAX_SAMPLES samples; one SPS and one PPS of at most MAX_PARAMETER_SET bytes; an SPS of the baseline or main
              profile, progressive, with a square pixel (VUI aspect absent or 1:1) and cropping under 16 pixels per axis.
  Limits      at most MAX_BYTES, at most MAX_SECONDS and at most 720p (long side <= 1280 px, short side <= 720 px), H.264
              (avc1). A file over a limit, of another type or in another layout is refused with a VideoRefused that names
              what is wrong and the measured value (`code`, `reason`, `reason_he`); it is never dropped silently and never
              trimmed or re-encoded here (a normalizer that re-encodes a customer's video into this layout is a follow-up,
              with the upload).
  What stays  the one SPS parser (`_sps_size`) and the decoder's reading of the slices are hand-written and still the
  hand-written  claim of this module: a header byte that changes the picture without leaving the layout (inside the SPS, the
              PPS or the sync table) is accepted when its facts are within the limits, and the tests show that no single byte
              of the header makes the facts go over a limit. Not claimed: that a player agrees with the gate on a file
              that is not in the layout (it does not matter: such a file is refused).
  Pure Python  no external program and no network: it runs at every decode point, in the public function too.
  Source      the bytes come from the site's own files: `carry` makes the repository entry assets/148ai-video-1.mp4 (the
              envelope of repository_assets, the same carriage as the photos), and the page names that path. A page whose
              video is anything else -- an address with a scheme or a host, a path outside assets/ -- raises: a video is never
              hot-linked. `from_media_store` reads a customer's file from the tenant media store through its rights gate
              (media_store.deliver: a file with no rights record is refused) and checks it the same way.
  Loading     the page never names the file in a `src`: the <source> carries it in data-src, and the page's script (SCRIPT)
              sets it only on a screen at least 768 px wide, without Save-Data and without prefers-reduced-motion. In every
              other case nothing is fetched and the poster (the hero picture) is what the visitor sees. Without JavaScript too.
  Control     a visible pause/play button, keyboard reachable (a real <button>), its accessible name in the page's language
              (LABELS), at the inline end of the hero (the left on a right-to-left page).
  Contrast    the headline's card over the video is the page colour at the smallest opacity (`scrim`) at which every text
              colour of the card keeps 4.5:1 over ANY frame: the card is checked over a black and a white pixel, the two
              ends of what a frame can put behind it.

Nothing here calls a provider or the network. Stock footage (Pexels) and generated video are not part of this (a
follow-up: Pexels needs an API key the owner does not have yet; generated video stays off).
"""
from __future__ import annotations

import hashlib
import math
import re
import struct

MAX_BYTES = 2_000_000           # 2 MB
MAX_SECONDS = 10.0
MIN_SECONDS = 0.0005            # under half a millisecond the length is 0.000 s: a file with no length to show
MAX_LONG_SIDE = 1280            # 720p: 1280 x 720, either way up
MAX_SHORT_SIDE = 720
MIN_WIDTH_PX = 768              # below this width the visitor sees the poster only
MIME = 'video/mp4'
H264 = (b'avc1',)               # avc3 (parameter sets in the samples) is not carried: the SPS must be the one in avcC
MAX_SAMPLES = 1200              # 10 s at 60 frames a second is 600; every table of the layout is read whole, so it is bounded
MAX_PARAMETER_SET = 128         # bytes of the one SPS and of the one PPS
MAX_TIMESCALE = 90_000
SLICE_NALS = (1, 5)             # the only NAL unit types a sample may hold (non-IDR slice, IDR slice)
PROFILES = (66, 77)             # baseline and main: no chroma block and no scaling matrices in the SPS
LAYOUT = 1                      # the layout's version: a change of `write` is a new number and a new pinned digest in the tests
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


_UNREADABLE_HE = 'לא הצלחנו לקרוא את קובץ הווידאו.'
_LAYOUT_HE = ('הסרטון אינו בפורמט שהפלטפורמה מקבלת: MP4 (H.264) פשוט, בלי שמע, בלי כתוביות ובלי נתונים נוספים. '
              'אפשר לייצא אותו מחדש כך (ffmpeg -an, ללא B-frames), והמרה אוטומטית תתווסף בהמשך.')
_NO_MP4_HE = 'הקובץ אינו סרטון MP4. אפשר להעלות סרטון MP4 (H.264).'


def _seconds(x: float) -> str:
    """A length with the precision of the file's own clock (1 tick of the largest timescale is 0.000011 s), so that a length
    over the limit never reads as the limit."""
    text = f'{x:.6f}'.rstrip('0')
    return text + '0' if text.endswith('.') else text


def _too_long(x: float):
    _refuse('too_long', f'{_seconds(x)} s is over the limit of {MAX_SECONDS:g} s',
            f'הסרטון באורך {_seconds(x)} שניות; המגבלה היא {MAX_SECONDS:g} שניות.')


def _too_short(x: float):
    _refuse('too_short', f'{_seconds(x)} s is under half a millisecond: the video has no length',
            'הסרטון קצר מדי (פחות מחצי אלפית שנייה); אין בו מה להציג.')


START_CODE = re.compile(rb'\x00\x00[\x00-\x02]')   # forbidden inside a NAL unit; a decoder that finds one starts a new NAL unit there


def _no(reason: str):
    """A file that is not in the platform's layout (or states something the layout does not carry)."""
    _refuse('not_canonical', reason, _LAYOUT_HE)


# ---- the one layout --------------------------------------------------------------------------------------------------
_MATRIX = struct.pack('>9I', 0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000)     # the identity matrix of mvhd and tkhd


def _box(kind: bytes, *parts: bytes) -> bytes:
    body = b''.join(parts)
    return struct.pack('>I4s', 8 + len(body), kind) + body


def _full(kind: bytes, version_flags: int, *parts: bytes) -> bytes:
    return _box(kind, struct.pack('>I', version_flags), *parts)


class _Bits:
    """The bits of an H.264 sequence parameter set (emulation-prevention bytes already out). Reading past the end, or an
    Exp-Golomb code longer than 32 bits, is an unreadable file."""

    def __init__(self, data: bytes, what: str = 'sequence parameter set'):
        self.data, self.pos, self.what = data, 0, what

    def bit(self) -> int:
        if self.pos >= len(self.data) * 8:
            _refuse('unreadable', f'the {self.what} ends early', _UNREADABLE_HE)
        v = (self.data[self.pos >> 3] >> (7 - (self.pos & 7))) & 1
        self.pos += 1
        return v

    def bits(self, n: int) -> int:
        v = 0
        for _ in range(n):
            v = (v << 1) | self.bit()
        return v

    def ue(self) -> int:
        zeros = 0
        while self.bit() == 0:
            zeros += 1
            if zeros > 32:
                _refuse('unreadable', f'the {self.what} has an over-long code', _UNREADABLE_HE)
        return (1 << zeros) - 1 + self.bits(zeros)

    def se(self) -> int:
        k = self.ue()
        return (k + 1) // 2 if k & 1 else -(k // 2)


def _sps_info(nal: bytes) -> tuple:
    """(width, height, macroblocks) of the picture a baseline or main profile, progressive, square-pixel SPS NAL unit describes (its
    macroblocks less its cropping). Any other SPS is refused: another profile (a chroma block, scaling matrices), interlaced
    coding, a pixel that is not square, a crop of 16 pixels or more on an axis, a crop on the left or the top (only right and below), a size coded over 720p."""
    if not 5 <= len(nal) <= MAX_PARAMETER_SET or nal[0] & 0x9f != 7:
        _refuse('unreadable', f'the sequence parameter set is {len(nal)} bytes or not an SPS NAL unit', _UNREADABLE_HE)
    hidden = START_CODE.search(nal)
    if hidden:
        _no(f'the SPS holds the start code 00 00 0{nal[hidden.end() - 1]} at byte {hidden.start()}: a decoder starts another NAL unit there '
            '(a second SPS can sit behind it)')
    r = _Bits(nal[1:].replace(b'\x00\x00\x03', b'\x00\x00'))
    profile = r.bits(8)
    if profile not in PROFILES:
        _no(f'the SPS has the profile {profile}, not baseline (66) or main (77)')
    r.bits(16)
    sps_id, frame_bits = r.ue(), r.ue()
    if sps_id > 31 or frame_bits > 12:          # the ranges of the standard: FFmpeg and Chromium refuse an SPS outside them
        _no(f'the SPS has seq_parameter_set_id {sps_id} (at most 31) and log2_max_frame_num_minus4 {frame_bits} (at most 12)')
    poc = r.ue()
    if poc != 2:                                # type 2: output order is decode order by the standard; types 0 and 1 may reorder
        _no(f'the SPS has pic_order_cnt_type {poc}: only type 2 is carried (types 0 and 1 can have a player show the frames out of '
            'decode order, and their extra fields are what a crafted SPS hides in)')
    refs = r.ue()                               # max_num_ref_frames
    if refs > 16:                               # FFmpeg refuses more than 16: its first parse of the SPS fails where this one succeeds
        _no(f'the SPS has max_num_ref_frames {refs} (at most 16)')
    r.bit()
    mbs_w, mbs_h = r.ue() + 1, r.ue() + 1
    if not r.bit():
        _no('the SPS is interlaced (frame_mbs_only_flag 0)')
    r.bit()
    left = right = top = bottom = 0
    if r.bit():
        left, right, top, bottom = r.ue(), r.ue(), r.ue(), r.ue()
    if left or top:                             # x264 crops the right and the bottom only; FFmpeg drops a left crop that would
        _no(f'the SPS crops on the left ({left}) or the top ({top}): only a crop on the right and below is carried '
            '(a decoder may drop a left crop, so the player would show another width than the gate measured)')
    if r.bit() and r.bit():                     # vui_parameters_present, aspect_ratio_info_present
        idc = r.bits(8)
        extended = (r.bits(16), r.bits(16)) if idc == 255 else (1, 1)
        if idc not in (0, 1, 255) or extended[0] != extended[1] or not extended[0]:
            _refuse('non_square_pixels', f'the SPS has the pixel aspect ratio code {idc} {extended[0]}:{extended[1]}, not 1:1',
                    'הסרטון בנוי מפיקסלים שאינם ריבועיים (יחס 1:1 בלבד).')
    escape = re.search(rb'\x00\x00[\x00-\x03]', nal[1:])
    if escape and r.pos > escape.start() * 8:   # this parse strips `00 00 03`; FFmpeg parses the SPS again with it kept when
        _no(f'the SPS has the bytes 00 00 0{nal[1:][escape.end() - 1]} at byte {escape.start() + 1}, before the last bit this gate '   # its first parse fails
            'reads: the gate and the decoder could read two different SPSs (a crafted one is read as 320x240 and decoded as 1080p)')
    if mbs_w * 16 > MAX_LONG_SIDE + 15 or mbs_h * 16 > MAX_LONG_SIDE + 15:
        _refuse('too_big_resolution', f'{mbs_w * 16}x{mbs_h * 16} as coded (before cropping) is over 720p ({MAX_LONG_SIDE}x{MAX_SHORT_SIDE})',
                f'הסרטון מקודד ברזולוציה {mbs_w * 16}x{mbs_h * 16}; המגבלה היא 720p ({MAX_LONG_SIDE}x{MAX_SHORT_SIDE}).')
    w, h = mbs_w * 16 - 2 * (left + right), mbs_h * 16 - 2 * (top + bottom)
    if w <= 0 or h <= 0 or 2 * (left + right) >= 16 or 2 * (top + bottom) >= 16:
        _no(f'the SPS crops its picture to {w}x{h}: a crop of 16 pixels or more on an axis is not carried')
    return w, h, mbs_w * mbs_h


def _sps_size(nal: bytes) -> tuple:
    """(width, height) of the picture an SPS describes (`_sps_info`, which refuses what the gate does not carry)."""
    return _sps_info(nal)[:2]


def write(facts: dict) -> bytes:
    """The one layout the platform carries. `facts`: timescale, runs [(count, delta)] of the sample durations, sync (1-based
    sample numbers), sizes (bytes of each sample), sps and pps (NAL units), payload (the samples, one after the other).
    ftyp; moov{mvhd, trak{tkhd, mdia{mdhd, hdlr, minf{vmhd, dinf{dref}, stbl{stsd{avc1{avcC}}, stts, stss, stsc, stsz,
    stco}}}}}; mdat. Version-0 boxes, identity matrices, one chunk, one sample entry, no ctts, no edts, nothing else."""
    sps, pps = facts['sps'], facts['pps']
    w, h = _sps_size(sps)
    n, scale = len(facts['sizes']), facts['timescale']
    total = sum(c * d for c, d in facts['runs'])
    avcc = _box(b'avcC', bytes([1, sps[1], sps[2], sps[3], 0xff, 0xe1]), struct.pack('>H', len(sps)), sps,
                b'\x01', struct.pack('>H', len(pps)), pps)
    entry = _box(b'avc1', bytes(6), struct.pack('>H', 1), bytes(16), struct.pack('>HHIIIH', w, h, 0x480000, 0x480000, 0, 1),
                 bytes(32), struct.pack('>Hh', 0x18, -1), avcc)

    def moov(chunk_at: int) -> bytes:
        stbl = _box(b'stbl', _full(b'stsd', 0, struct.pack('>I', 1), entry),
                    _full(b'stts', 0, struct.pack('>I', len(facts['runs'])), *(struct.pack('>II', c, d) for c, d in facts['runs'])),
                    _full(b'stss', 0, struct.pack('>I', len(facts['sync'])), *(struct.pack('>I', s) for s in facts['sync'])),
                    _full(b'stsc', 0, struct.pack('>IIII', 1, 1, n, 1)),
                    _full(b'stsz', 0, struct.pack('>II', 0, n), *(struct.pack('>I', s) for s in facts['sizes'])),
                    _full(b'stco', 0, struct.pack('>II', 1, chunk_at)))
        minf = _box(b'minf', _full(b'vmhd', 1, bytes(8)), _box(b'dinf', _full(b'dref', 0, struct.pack('>I', 1), _full(b'url ', 1))), stbl)
        mdia = _box(b'mdia', _full(b'mdhd', 0, struct.pack('>IIIIHH', 0, 0, scale, total, 0x55c4, 0)),
                    _full(b'hdlr', 0, bytes(4), b'vide', bytes(12), b'VideoHandler\x00'), minf)
        trak = _box(b'trak', _full(b'tkhd', 3, struct.pack('>IIIII', 0, 0, 1, 0, total), bytes(8), struct.pack('>HHHH', 0, 0, 0, 0),
                                   _MATRIX, struct.pack('>II', w << 16, h << 16)), mdia)
        mvhd = _full(b'mvhd', 0, struct.pack('>IIIIIH', 0, 0, scale, total, 0x10000, 0x100), bytes(10), _MATRIX, bytes(24),
                     struct.pack('>I', 2))
        return _box(b'moov', mvhd, trak)
    ftyp = _box(b'ftyp', b'isom', struct.pack('>I', 0x200), b'isomiso2avc1mp41')
    head = ftyp + moov(0)
    return ftyp + moov(len(head) + 8) + _box(b'mdat', facts['payload'])


def _kids(data: bytes, start: int, end: int, names: tuple) -> dict:
    """The boxes between start and end: exactly `names`, in that order, filling the span. {name: (body start, end)}."""
    out, i = {}, start
    for name in names:
        if i + 8 > end:
            _no(f'the box {name.decode("latin-1")!r} is missing')
        size, kind = struct.unpack('>I4s', data[i:i + 8])
        if kind != name or size < 8 or i + size > end:
            _no(f'expected the box {name.decode("latin-1")!r} at byte {i}, found {kind!r} of {size} bytes')
        out[name] = (i + 8, i + size)
        i += size
    if i != end:
        _no(f'{end - i} bytes after the last box, at byte {i}')
    return out


def _table(data: bytes, span: tuple, head: int, width: int) -> list:
    """The rows of a table box (version and flags, then `head - 4` bytes up to the 4-byte row count): the box must be exactly
    as long as its rows, and at most MAX_SAMPLES of them. Each row is a tuple of width // 4 unsigned 32-bit numbers."""
    start, end = span
    if end - start < head:
        _no('a table box is cut short')
    rows = struct.unpack('>I', data[start + head - 4:start + head])[0]
    if rows > MAX_SAMPLES or end - start != head + rows * width:
        _no(f'a table of {rows} rows does not fill its box (or has more than {MAX_SAMPLES} rows)')
    return list(struct.iter_unpack('>' + 'I' * (width // 4), data[start + head:end]))


def read(data: bytes) -> dict:
    """The facts of a file in the platform's layout (the inverse of `write`). Loose on purpose: it reads the places `write`
    puts the facts, and what it does not read is left to the byte comparison in `probe`. A file that is not laid out like
    `write` lays it out is refused here or there, as a VideoRefused: every box, table and offset is bounds-checked before it
    is read, so a box cut short is `not_canonical` and no tested file makes this function raise anything else."""
    top = _kids(data, 0, len(data), (b'ftyp', b'moov', b'mdat'))
    moov = _kids(data, *top[b'moov'], (b'mvhd', b'trak'))
    trak = _kids(data, *moov[b'trak'], (b'tkhd', b'mdia'))
    mdia = _kids(data, *trak[b'mdia'], (b'mdhd', b'hdlr', b'minf'))
    minf = _kids(data, *mdia[b'minf'], (b'vmhd', b'dinf', b'stbl'))
    stbl = _kids(data, *minf[b'stbl'], (b'stsd', b'stts', b'stss', b'stsc', b'stsz', b'stco'))
    start, end = mdia[b'mdhd']
    if end - start != 24:
        _no('the mdhd box is not version 0')
    scale = struct.unpack('>I', data[start + 12:start + 16])[0]
    if not 1 <= scale <= MAX_TIMESCALE:
        _no(f'the timescale is {scale}, not between 1 and {MAX_TIMESCALE}')
    runs = _table(data, stbl[b'stts'], 8, 8)
    sync = [x for (x,) in _table(data, stbl[b'stss'], 8, 4)]
    sizes = [x for (x,) in _table(data, stbl[b'stsz'], 12, 4)]
    if (any(c < 1 or d < 1 for c, d in runs) or sum(c for c, _ in runs) != len(sizes) or not sizes):
        _no('the stts box does not give every sample of the stsz box one duration of at least 1 (or a sample count differs)')
    for _, d in runs:                    # a sample longer than the whole limit: the length is what is wrong, not the format
        if d > MAX_SECONDS * scale:
            _too_long(d / scale)
    start, end = stbl[b'stsd']
    if end - start <= 8:
        _no('the stsd box holds no sample entry')
    entry = _kids(data, start + 8, end, (b'avc1',))[b'avc1']
    if entry[1] - entry[0] <= 78:
        _no('the avc1 sample entry is cut short')
    avcc = _kids(data, entry[0] + 78, entry[1], (b'avcC',))[b'avcC']
    a = data[avcc[0]:avcc[1]]
    if len(a) < 11:
        _no('the avcC box is cut short')
    n = struct.unpack('>H', a[6:8])[0]
    sps = a[8:8 + n]
    if len(a) < 11 + n:
        _no('the avcC box is cut short')
    m = struct.unpack('>H', a[9 + n:11 + n])[0]
    pps = a[11 + n:11 + n + m]
    if not 1 <= len(pps) <= MAX_PARAMETER_SET or pps[0] & 0x9f != 8:
        _no('the avcC box does not hold one PPS NAL unit of a sane length')
    return {'timescale': scale, 'runs': runs, 'sync': sync, 'sizes': sizes, 'sps': sps, 'pps': pps,
            'payload': data[top[b'mdat'][0]:top[b'mdat'][1]]}


def probe(data: bytes) -> dict:
    """{'seconds', 'width', 'height', 'codec'} of a file in the platform's layout, read from its own bytes (no external
    program). Raises VideoRefused when the file is not an MP4, cannot be read, or is anything but the layout `write` makes of
    its own facts: the file is read into facts and written back, and the two must be the same bytes. Then the samples must
    tile the mdat box exactly and hold only slice NAL units, and the sync samples must start at 1 and rise."""
    if not isinstance(data, (bytes, bytearray)) or not data:
        _refuse('empty', 'the file has no bytes', 'הקובץ ריק.')
    data = bytes(data)
    if len(data) < 12 or data[4:8] != b'ftyp':
        _refuse('not_mp4', 'the file is not an MP4 (no ftyp box)', _NO_MP4_HE)
    try:
        facts = _verified_facts(data)
    except (struct.error, IndexError):      # defensive: `read` and the tiling are bounds-checked and no tested file reaches this
        _refuse('unreadable', 'a box of the file is cut short', _UNREADABLE_HE)   # (a test patches `read` to prove the translation)
    sync = facts['sync']
    if sync[:1] != [1] or any(b <= a for a, b in zip(sync, sync[1:])) or sync[-1] > len(facts['sizes']):
        _no('the sync samples do not start at 1 and rise within the samples')
    width, height = _sps_size(facts['sps'])
    seconds = sum(c * d for c, d in facts['runs']) / facts['timescale']
    if seconds > MAX_SECONDS:                # the exact length: the rounded one in `within` would let 10.0004 s through
        _too_long(seconds)
    if seconds < MIN_SECONDS:                # `seconds` below rounds to 0.0, which `within` refuses as no length
        _too_short(seconds)
    return {'seconds': round(seconds, 3), 'width': width, 'height': height, 'codec': 'avc1'}


def _slice_head(nal: memoryview) -> tuple:
    """(first_mb_in_slice, slice_type) of a slice NAL unit (its header byte, then both as Exp-Golomb codes)."""
    if len(nal) < 2:
        _no('a slice NAL unit has no slice header (only its NAL header byte)')
    r = _Bits(bytes(nal[1:9]).replace(b'\x00\x00\x03', b'\x00\x00'), 'slice header')
    first = r.ue()
    return first, r.ue()


def _verified_facts(data: bytes) -> dict:
    """`read`, then the file is written back from its facts and must be the same bytes; then the samples must tile the mdat
    box exactly and hold only slice NAL units of the types a player shows in the order it decodes them."""
    facts = read(data)
    again = write(facts)
    if again != data:
        at = next((i for i, (x, y) in enumerate(zip(again, data)) if x != y), min(len(again), len(data)))
        _no(f"the file is not the platform's own layout of its facts (first difference at byte {at}; "
            f'{len(data):,} bytes where the layout has {len(again):,})')
    macroblocks = _sps_info(facts['sps'])[2]
    hidden = START_CODE.search(facts['pps'])
    if hidden:
        _no(f'the PPS holds the start code 00 00 0{facts["pps"][hidden.end() - 1]} at byte {hidden.start()}: a decoder starts another NAL unit there')
    pos, payload = 0, memoryview(facts['payload'])
    for number, size in enumerate(facts['sizes'], 1):
        end = pos + size
        if size < 5 or end > len(payload):
            _no(f'sample {number} does not lie in the mdat box')
        while pos < end:
            length = int.from_bytes(payload[pos:pos + 4], 'big')
            if length < 1 or pos + 4 + length > end:
                _no(f'the NAL units of sample {number} do not fill it')
            hidden = START_CODE.search(facts['payload'], pos + 4, pos + 4 + length)     # per NAL unit: the length prefixes hold zeros
            if hidden:
                _no(f'sample {number} holds the start code 00 00 0{facts["payload"][hidden.end() - 1]} inside a NAL unit, at byte '
                    f'{hidden.start() - pos - 4}: a decoder starts another NAL unit there (an SPS, a PPS or a B slice can hide behind it)')
            kind = payload[pos + 4] & 0x1f
            if payload[pos + 4] & 0x9f not in SLICE_NALS:
                _no(f'sample {number} holds a NAL unit of type {kind}: only slices ({SLICE_NALS[0]} and {SLICE_NALS[1]}) are carried')
            first, kind = _slice_head(payload[pos + 4:pos + 4 + length])
            if first >= macroblocks:             # a slice that starts past the picture: decoders drop it, the page plays another picture
                _no(f'sample {number} holds a slice that starts at macroblock {first} of a picture of {macroblocks}')
            if kind > 9 or kind % 5 in (1, 3, 4):       # B (1, 6), SP (3, 8) and SI (4, 9) slices are shown in another order than decoded
                _no(f'sample {number} holds a slice of slice_type {kind}: only I and P slices are carried (no B-frames: the '
                    'player would show the frames out of order)')
            pos += 4 + length
    if pos != len(payload):
        _no('the mdat box holds bytes that belong to no sample')
    return facts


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


def _over_size(w, h) -> bool:
    return not (0 < max(w, h) <= MAX_LONG_SIDE and 0 < min(w, h) <= MAX_SHORT_SIDE)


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
        if not math.isfinite(v) or v < 0 or (key != 'seconds' and v != int(v)) or (key in ('width', 'height') and v == 0):
            _refuse('bad_facts', f'{key} is {v!r}: {"bytes, width and height are whole numbers" if key != "seconds" else "a length is a finite number"},'
                    f' never negative{", width and height never 0" if key in ("width", "height") else ""}',
                    'פרטי הסרטון אינם תקינים.')
    if not isinstance(meta['sha256'], str) or not SHA256.fullmatch(meta['sha256']):
        _refuse('bad_facts', f'sha256 {meta["sha256"]!r} is not 64 lowercase hex characters', 'פרטי הסרטון אינם תקינים.')
    if meta['codec'].encode('latin-1', 'replace') not in H264:
        _refuse('not_h264', f'the video is {meta["codec"]!r}, not H.264 (avc1)',
                'הסרטון אינו בקידוד H.264. אפשר לייצא אותו מחדש כ-MP4 (H.264).')
    if meta['bytes'] > MAX_BYTES:
        _refuse('too_large', f'{meta["bytes"]:,} bytes is over the limit of {MAX_BYTES:,} bytes (2 MB)',
                f'הסרטון שוקל {meta["bytes"] / 1_000_000:.1f} MB; המגבלה היא 2 MB.')
    if meta['seconds'] > MAX_SECONDS:
        _too_long(meta['seconds'])
    if meta['seconds'] <= 0:
        _too_short(meta['seconds'])
    w, h = meta['width'], meta['height']
    if _over_size(w, h):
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
# reduced motion; the button shows only when the video is there to control, and is hidden again when the video or its source reports an
# error (one capture-phase listener on the video hears both; a file the browser cannot play leaves the poster and no button). A play() the browser refuses leaves the
# button on "play". A later switch to reduced motion pauses it.
SCRIPT = ('<script>(function(){var v=document.querySelector("video[data-hero-video]"),b=document.querySelector('
          '".hero-video-toggle");if(!v||!b)return;var m=function(q){return window.matchMedia(q).matches;},'
          'c=navigator.connection;if(!m("(min-width: ' + str(MIN_WIDTH_PX) + 'px)")||m("(prefers-reduced-motion: reduce)")'
          '||(c&&c.saveData))return;var s=v.querySelector("source[data-src]");s.src=s.getAttribute("data-src");'
          'v.muted=true;v.load();var set=function(p){b.classList.toggle("is-paused",p);b.setAttribute("aria-label",'
          'p?b.getAttribute("data-play"):b.getAttribute("data-pause"));};b.hidden=false;var h=function(){b.hidden=true;};v.addEventListener("error",h,true);'
          'b.addEventListener("click",function(){if(v.paused){set(false);var r=v.play();if(r&&r.catch)r.catch('
          'function(){set(true);});}else{v.pause();set(true);}});var r=v.play();if(r&&r.catch)r.catch(function(){'
          'set(true);});var q=window.matchMedia("(prefers-reduced-motion: reduce)"),f=function(e){'
          'if(e.matches){v.pause();set(true);}};if(q.addEventListener)q.addEventListener("change",f);else if(q.addListener)'
          'q.addListener(f);})();</script>')

# 2026-12-22 (the owner, through the coordinator: "הכל ירגיש חי באתרים", "ברמה הכי גבוהה שיש לסמארטפון"): a site whose video the platform made
# itself (OMNI_SITE_VIDEO=owner, site_video.py) plays on a phone too. The only change is the width condition, taken out of the SAME script (no second
# copy to drift): Save-Data and prefers-reduced-motion still leave the poster alone, and the button still pauses it. A page built without this
# flag has SCRIPT and the width gate exactly as before.
_WIDTH_GATE = '!m("(min-width: ' + str(MIN_WIDTH_PX) + 'px)")||'
# No assert at import time: a module that fails to import takes the whole page library with it (the negative control that removes the width gate
# from SCRIPT must fail the TESTS, not the import). tests/test_site_video.py checks that the gate is in SCRIPT exactly once and out of SCRIPT_PHONES.
SCRIPT_PHONES = SCRIPT.replace(_WIDTH_GATE, '')
# A phone held upright gets the 9:16 clip when the page has one (data-src-portrait); every other screen, and a page without it, gets data-src.
_PICK = 's.src=s.getAttribute("data-src");'
SCRIPT_PHONES = SCRIPT_PHONES.replace(_PICK, 'var q9=s.getAttribute("data-src-portrait");s.src=(q9&&m("(orientation: portrait) and (max-width: 767px)"))?q9:s.getAttribute("data-src");')

_PAUSE = ('<svg class="i-pause" width="24" height="24" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true" '
          'focusable="false"><rect x="6" y="4" width="4" height="16"/><rect x="14" y="4" width="4" height="16"/></svg>')
_PLAY = ('<svg class="i-play" width="24" height="24" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true" '
         'focusable="false"><path d="M7 4v16l13-8z"/></svg>')


def markup(video: dict, poster: dict, lang: str, esc, phones: bool = False, portrait: dict | None = None) -> tuple[str, str]:
    """(the background: the poster picture and the video over it, the button) of a checked video. `esc` escapes an
    attribute value. A page language without labels raises. `phones` (SCRIPT_PHONES): the video plays on a phone as well."""
    if lang not in LABELS:
        raise ValueError(f'the video button has no words for language {lang!r}; it has {sorted(LABELS)}')
    words = LABELS[lang]
    size = ''.join(f' {k}="{int(poster[k])}"' for k in ('width', 'height') if poster.get(k))
    mark = ' data-hero-video-phones' if phones else ''
    tall = f' data-src-portrait="{esc(portrait["src"])}"' if (phones and portrait) else ''
    bg = (f'<video class="hero-video" data-hero-video{mark} muted playsinline loop autoplay preload="metadata" '
          f'poster="{esc(poster["src"])}" aria-hidden="true" tabindex="-1"{size}>'
          f'<source data-src="{esc(video["src"])}"{tall} type="{MIME}"></video>')
    button = (f'<button class="btn btn-secondary hero-video-toggle" type="button" aria-label="{esc(words["pause"])}" '
              f'data-pause="{esc(words["pause"])}" data-play="{esc(words["play"])}" hidden>{_PAUSE}{_PLAY}</button>')
    return bg, button
