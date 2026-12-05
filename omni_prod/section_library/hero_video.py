"""The hero's background video (warehouse 137, released by the owner on 2026-12-04 for background video on sites:
inbox/011 order 3, "כן לשניהם").

A site's hero can play a short, silent, looping video behind its headline. What this module decides, all in code:

  Limits   an MP4 (H.264) file of at most MAX_BYTES, at most MAX_SECONDS long and at most 720p (long side <= 1280 px,
           short side <= 720 px). A file over a limit, of another type or that cannot be read is refused with a
           VideoRefused that names the limit and the measured value (`code`, `reason`, `reason_he`); it is never dropped
           silently and never trimmed or re-encoded here.
  Facts    the limits are read from every place a file states them, over EVERY video track (a track is video by its
           sample entry, not by its handler), and the worst counts: the duration from the movie header, each track's
           header, its sample table (stts, and the presentation span of its ctts offsets) and its edit list (elst); the size from the track header, the sample entry's
           coded size, every SPS (in the avcC and in the samples) cropped, and every SPS as coded before cropping. A file
           whose places disagree on the size is refused; so is one of two boxes of a kind in one place, a sample
           description of other than one entry, a fragmented MP4 and avc3 (parameter sets in the samples). The samples
           themselves are walked (stsz, stsc, stco/co64) for SPS NAL units, bounded by MAX_SAMPLES, MAX_NALS and by the file, and
           each distinct SPS is parsed once (at most MAX_SPS of them). The gate is at least as strict as the players: every
           box of the movie is walked at every depth and a fragment box (mvex, moof, trex), compact sample sizes (stz2), a track that is not video and a pixel aspect ratio other than 1:1 (pasp, SPS VUI) are
           refused, as is an stsc whose first_chunk does not increase.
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
import math
import re
import struct

MAX_BYTES = 2_000_000           # 2 MB
MAX_SECONDS = 10.0
MAX_LONG_SIDE = 1280            # 720p: 1280 x 720, either way up
MAX_SHORT_SIDE = 720
MIN_WIDTH_PX = 768              # below this width the visitor sees the poster only
MIME = 'video/mp4'
H264 = (b'avc1',)               # avc3 (parameter sets in the samples) is not carried: the SPS must be the one in avcC
NON_VIDEO = (b'mp4a', b'mebx', b'tx3g', b'Opus', b'ac-3', b'ec-3', b'alac', b'samr', b'text', b'sbtl', b'c608', b'c708')
MAX_SAMPLES = 200_000           # the sample table is walked for its parameter sets: bounded by count and by the file
MAX_BOXES = 4096                # every walk of the file's boxes has a bound
MAX_SPS = 16                    # distinct sequence parameter sets read in one file (each one is parsed once, by its bytes)
MAX_NALS = 50_000               # NAL units walked in the samples of one file (a 10 s clip holds a few thousand)
MAX_DEPTH = 16                  # how deep the box tree of the movie is walked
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
    """The one box of that type between start and end, or None. A second one raises: players disagree on which of two
    copies counts (the first, the last), so a file with two is not judged by either."""
    found = None
    for k, s, e in _boxes(data, start, end):
        if k == kind:
            if found is not None:
                _refuse('unreadable', f'the MP4 has two {kind.decode("latin-1")} boxes in one place', _UNREADABLE_HE)
            found = (s, e)
    return found


def probe(data: bytes) -> dict:
    """{'seconds', 'width', 'height', 'codec'} of an MP4 file, read from its own boxes (no external program): the worst of
    every place every video track states them (see _facts). Raises VideoRefused when the file is not an MP4, has no readable
    video track, or states itself in a way that cannot be trusted."""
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


_UNREADABLE_HE = 'לא הצלחנו לקרוא את קובץ הווידאו.'
_HIGH_PROFILES = (100, 110, 122, 244, 44, 83, 86, 118, 128, 138, 139, 134, 135)   # the SPS profiles that carry a chroma block


class _Bits:
    """The bits of an H.264 sequence parameter set (emulation-prevention bytes already out). Reading past the end, or an
    Exp-Golomb code longer than 32 bits, is an unreadable file."""

    def __init__(self, data: bytes):
        self.data, self.pos = data, 0

    def bit(self) -> int:
        if self.pos >= len(self.data) * 8:
            _refuse('unreadable', 'the sequence parameter set ends early', _UNREADABLE_HE)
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
                _refuse('unreadable', 'the sequence parameter set has an over-long code', _UNREADABLE_HE)
        return (1 << zeros) - 1 + self.bits(zeros)

    def se(self) -> int:
        k = self.ue()
        return (k + 1) // 2 if k & 1 else -(k // 2)


class _Sps:
    """The sequence parameter sets of one file, each parsed once by its bytes, and the NAL units walked so far. The two
    bounds are what keeps a 2 MB file of 27,000 heavy parameter sets (8 s to read, on every decode point of the pipeline)
    from being read at all: more than MAX_SPS distinct sets, or more than MAX_NALS NAL units, is refused."""

    def __init__(self):
        self.seen, self.nals = {}, 0

    def size(self, nal: bytes) -> tuple:
        nal = bytes(nal)
        if nal not in self.seen:
            if len(self.seen) >= MAX_SPS:
                _refuse('too_many_sps', f'the file holds more than {MAX_SPS} different sequence parameter sets',
                        f'בקובץ יותר מ-{MAX_SPS} הגדרות וידאו שונות; קובץ רגיל מחזיק אחת.')
            self.seen[nal] = _sps_size(nal)
        return self.seen[nal]

    def nal(self):
        self.nals += 1
        if self.nals > MAX_NALS:
            _refuse('too_many_nals', f'the samples hold more than {MAX_NALS} NAL units',
                    f'בסרטון יותר מ-{MAX_NALS} יחידות מידע; קובץ של עד 10 שניות מחזיק הרבה פחות.')


_LEAVES = (b'mdat', b'free', b'skip', b'stsd', b'stts', b'stsc', b'stsz', b'stz2', b'stco', b'co64', b'stss', b'ctts',
           b'elst', b'mvhd', b'mdhd', b'tkhd', b'hdlr', b'avcC')   # boxes whose body is a table, not boxes
_FRAGMENT = (b'mvex', b'moof', b'trex')
_PARENT = {b'stsd': b'stbl', b'stts': b'stbl', b'stsc': b'stbl', b'stsz': b'stbl', b'stco': b'stbl', b'co64': b'stbl',
           b'stss': b'stbl', b'ctts': b'stbl', b'elst': b'edts', b'mdhd': b'mdia', b'tkhd': b'trak', b'mvhd': b'moov'}   # where each is read from


def _scan(data: bytes, moov: tuple) -> None:
    """Walk EVERY box under moov, at every depth (a player reads a box wherever it finds it: FFmpeg plays a mvex and a moof
    inside udta, and a stz2 or a stsz anywhere replaces the sample table of the last track), and refuse what the gate does
    not measure: movie fragments (mvex, moof, trex), the compact sample sizes (stz2), a second moov or a track that is not a direct child of moov,
    and a table box that is not where the gate reads it (a sample table box outside its stbl, an elst outside an edts ...).
    A body that is not boxes is a leaf; the walk is bounded in depth and in boxes."""
    stack, seen = [(moov[0], moov[1], 0, b'moov')], 0
    while stack:
        start, end, depth, parent = stack.pop()
        if depth > MAX_DEPTH:
            _refuse('unreadable', f'the boxes of the movie are nested deeper than {MAX_DEPTH}', _UNREADABLE_HE)
        try:
            kids = list(_boxes(data, start, end))
        except VideoRefused:
            if parent == b'moov':
                raise
            continue                      # not boxes after all: a leaf we did not know
        for kind, s, e in kids:
            seen += 1
            if seen > MAX_BOXES:
                _refuse('unreadable', f'more than {MAX_BOXES} boxes in the movie', _UNREADABLE_HE)
            if kind in _FRAGMENT:
                _refuse('fragmented', 'the MP4 is fragmented (movie fragments): its length is not in its headers',
                        'הסרטון בנוי מקטעים (fragmented MP4). אפשר לייצא אותו מחדש כ-MP4 רגיל (faststart).')
            if kind == b'stz2':
                _refuse('compact_sizes', 'the MP4 has a stz2 (compact sample sizes) box: the gate reads stsz only', _UNREADABLE_HE)
            if kind == b'moov' or (kind == b'trak' and parent != b'moov'):
                _refuse('unreadable', f'a {kind.decode("latin-1")} box inside {parent.decode("latin-1")}: a player reads it '
                        'there, the gate does not', _UNREADABLE_HE)
            if kind in _PARENT and parent != _PARENT[kind]:
                _refuse('unreadable', f'a {kind.decode("latin-1")} box inside {parent.decode("latin-1")}, not inside '
                        f'{_PARENT[kind].decode("latin-1")}: a player reads it there, the gate does not', _UNREADABLE_HE)
            if kind not in _LEAVES:
                stack.append((s + 4 if kind == b'meta' else s, e, depth + 1, kind))


def _sps_size(nal: bytes) -> tuple:
    """((width, height) in pixels, cropping applied; (width, height) before cropping) of one H.264 sequence parameter set NAL unit (ISO/IEC 14496-10 7.3.2.1.1)."""
    if len(nal) < 5 or nal[0] & 0x1f != 7:
        _refuse('unreadable', 'the avcC sequence parameter set is not an SPS NAL unit', _UNREADABLE_HE)
    r = _Bits(nal[1:].replace(b'\x00\x00\x03', b'\x00\x00'))
    profile = r.bits(8)
    r.bits(16)                                  # constraint flags, level
    r.ue()                                      # sps id
    chroma = 1
    if profile in _HIGH_PROFILES:
        chroma = r.ue()
        if chroma > 3:
            _refuse('unreadable', f'the SPS has chroma_format_idc {chroma}', _UNREADABLE_HE)
        separate = r.bit() if chroma == 3 else 0
        r.ue(), r.ue(), r.bit()                 # bit depths, qpprime bypass
        if r.bit():                             # scaling matrices
            for i in range(8 if chroma != 3 else 12):
                if r.bit():
                    last = nxt = 8
                    for _ in range(16 if i < 6 else 64):
                        if nxt:
                            nxt = (last + r.se()) % 256
                        last = nxt or last
        if separate:
            chroma = 0
    r.ue()                                      # log2_max_frame_num
    poc = r.ue()
    if poc == 0:
        r.ue()
    elif poc == 1:
        r.bit(), r.se(), r.se()
        for _ in range(min(r.ue(), 255)):
            r.se()
    r.ue(), r.bit()                             # max_num_ref_frames, gaps
    mbs_w, map_h, frame_mbs_only = r.ue() + 1, r.ue() + 1, r.bit()
    if not frame_mbs_only:
        r.bit()
    r.bit()                                     # direct_8x8_inference
    left = right = top = bottom = 0
    if r.bit():
        left, right, top, bottom = r.ue(), r.ue(), r.ue(), r.ue()
    if r.bit() and r.bit():                     # vui_parameters_present_flag, aspect_ratio_info_present_flag
        idc = r.bits(8)                         # 0 unspecified and 1 are square; 255 carries sar_width:sar_height
        square = idc in (0, 1)
        if idc == 255:
            sar_w = r.bits(16)
            sar_h = r.bits(16)
            square = sar_w == sar_h and sar_w > 0
        if not square:
            _refuse('non_square_pixels', f'the SPS states a sample aspect ratio other than 1:1 (aspect_ratio_idc {idc}): '
                    'a player stretches the picture past the size the gate measured',
                    'הסרטון בנוי מפיקסלים לא ריבועיים, והנגן ימתח אותו. אפשר לייצא אותו מחדש עם פיקסלים ריבועיים (1:1).')
    unit_x = 1 if chroma in (0, 3) else 2
    unit_y = (1 if chroma in (0, 2, 3) else 2) * (2 - frame_mbs_only)
    width = mbs_w * 16 - unit_x * (left + right)
    height = (2 - frame_mbs_only) * map_h * 16 - unit_y * (top + bottom)
    if width <= 0 or height <= 0:
        _refuse('unreadable', f'the SPS says a size of {width}x{height}', _UNREADABLE_HE)
    return (width, height), (mbs_w * 16, (2 - frame_mbs_only) * map_h * 16)


def _avc_config(data: bytes, entry: int, sps: '_Sps') -> tuple:
    """(the SPS sizes of the avcC box of the sample entry at `entry`, as _sps_size reads them; the length-field size of the
    NAL units in the samples). No avcC, or none or an unreadable SPS, raises."""
    end = entry + struct.unpack('>I', data[entry:entry + 4])[0]
    if end > len(data) or end < entry + 86:
        _refuse('unreadable', 'the sample entry is shorter than a video sample entry', _UNREADABLE_HE)
    avcc = _child(data, entry + 86, end, b'avcC')
    if avcc is None or avcc[1] - avcc[0] < 7:
        _refuse('unreadable', 'the H.264 sample entry has no avcC box', _UNREADABLE_HE)
    pasp = _child(data, entry + 86, end, b'pasp')       # the pixel aspect ratio of the sample entry
    if pasp is not None:
        if pasp[1] - pasp[0] < 8:
            _refuse('unreadable', 'the pasp box is cut short', _UNREADABLE_HE)
        h_spacing, v_spacing = struct.unpack('>II', data[pasp[0]:pasp[0] + 8])
        if h_spacing != v_spacing or not h_spacing:
            _refuse('non_square_pixels', f'the pasp box states a pixel aspect ratio of {h_spacing}:{v_spacing}, not 1:1: a '
                    'player stretches the picture past the size the gate measured',
                    'הסרטון בנוי מפיקסלים לא ריבועיים, והנגן ימתח אותו. אפשר לייצא אותו מחדש עם פיקסלים ריבועיים (1:1).')
    s, e = avcc
    count, at, sizes = data[s + 5] & 0x1f, s + 6, []
    for _ in range(count):
        if at + 2 > e:
            _refuse('unreadable', 'the avcC box is cut short', _UNREADABLE_HE)
        n = struct.unpack('>H', data[at:at + 2])[0]
        if at + 2 + n > e:
            _refuse('unreadable', 'an SPS runs past the avcC box', _UNREADABLE_HE)
        sizes.append(sps.size(data[at + 2:at + 2 + n]))
        at += 2 + n
    if not sizes:
        _refuse('unreadable', 'the avcC box holds no SPS', _UNREADABLE_HE)
    return sizes, (data[s + 4] & 3) + 1


def _table(data: bytes, box: tuple, name: str, width: int, head: int = 8) -> bytes:
    """The rows of a sample-table box (`head` bytes of version, flags and counts, then rows of `width` bytes): the count
    the box states must fit in the box."""
    if box[1] - box[0] < head:
        _refuse('unreadable', f'the {name} box is cut short', _UNREADABLE_HE)
    n = struct.unpack('>I', data[box[0] + head - 4:box[0] + head])[0]
    if n > (box[1] - box[0] - head) // width or n > MAX_SAMPLES:
        _refuse('unreadable', f'the {name} box says {n} entries and holds fewer (or more than {MAX_SAMPLES})', _UNREADABLE_HE)
    return data[box[0] + head:box[0] + head + n * width]


def _presentation_ticks(data: bytes, stbl: tuple, runs: list) -> int:
    """The presentation span the composition offsets (ctts) give the samples, in the track's timescale: from the earliest
    presentation time to the end of the latest sample, each sample presented at its decode time plus its offset. A player
    runs to that end, not to the sum of the sample durations (offsets that put the last frame 60 s out play for 60 s).
    No ctts: 0. A ctts that does not cover exactly the samples of the stts box is unreadable."""
    ctts = _child(data, *stbl, b'ctts')
    if ctts is None:
        return 0
    if ctts[1] <= ctts[0] or data[ctts[0]] not in (0, 1):
        _refuse('unreadable', 'the ctts box has a version other than 0 or 1', _UNREADABLE_HE)
    offsets = list(struct.iter_unpack('>Ii' if data[ctts[0]] else '>II', _table(data, ctts, 'ctts', 8)))
    i = j = 0
    left_run = left_off = 0
    at, lo, hi = 0, None, 0
    while i < len(runs) or j < len(offsets):
        if not left_run and i < len(runs):
            left_run = runs[i][0]
        if not left_off and j < len(offsets):
            left_off = offsets[j][0]
        if not left_run and i < len(runs):
            i += 1
            continue
        if not left_off and j < len(offsets):
            j += 1
            continue
        if i >= len(runs) or j >= len(offsets):
            _refuse('unreadable', 'the ctts box does not cover the same samples as the stts box', _UNREADABLE_HE)
        n, delta, offset = min(left_run, left_off), runs[i][1], offsets[j][1]
        first, end = at + offset, at + (n - 1) * delta + offset + delta
        lo, hi = (first if lo is None else min(lo, first)), max(hi, end)
        at += n * delta
        left_run, left_off = left_run - n, left_off - n
        i, j = i + (not left_run), j + (not left_off)
    return 0 if lo is None else hi - lo


def _samples_seconds(data: bytes, stbl: tuple, timescale: float) -> float:
    """The video track's length from its own sample table: the sum of count * delta of the stts box, or the presentation
    span the ctts offsets give, whichever is longer, in the track's timescale."""
    stts = _child(data, *stbl, b'stts')
    if stts is None:
        _refuse('unreadable', 'the video track has no stts (time-to-sample) box', _UNREADABLE_HE)
    runs = list(struct.iter_unpack('>II', _table(data, stts, 'stts', 8)))
    return max(sum(c * d for c, d in runs), _presentation_ticks(data, stbl, runs)) / timescale


def _edit_seconds(data: bytes, trak: tuple, movie_scale: int) -> float:
    """The presentation length the track's edit list states: the sum of every segment_duration (movie timescale), the empty
    edits (media_time -1) included. No edit list: 0."""
    edts = _child(data, *trak, b'edts')
    elst = edts and _child(data, *edts, b'elst')
    if not elst:
        return 0.0
    version = data[elst[0]] if elst[1] > elst[0] else None
    if version not in (0, 1):
        _refuse('unreadable', f'the elst box has the version {version}, not 0 or 1', _UNREADABLE_HE)
    width = 20 if version else 12
    rows = _table(data, elst, 'elst', width, 8)
    fmt = '>QqHH' if version else '>IiHH'
    return sum(row[0] for row in struct.iter_unpack(fmt, rows)) / movie_scale


def _sample_sps(data: bytes, stbl: tuple, length_size: int, sps: '_Sps') -> list:
    """The _sps_size of every SPS NAL unit (type 7) found in the samples themselves, read from where the sample table says
    each sample is (stsz sizes, stsc chunking, stco or co64 offsets). A sample that does not lie in the file, or whose NAL
    units do not fill it, is unreadable. Bounded: MAX_SAMPLES samples, MAX_NALS NAL units, MAX_SPS distinct parameter sets
    (each parsed once), and no more NAL units than the file has bytes."""
    stsz, stsc = _child(data, *stbl, b'stsz'), _child(data, *stbl, b'stsc')
    stco, co64 = _child(data, *stbl, b'stco'), _child(data, *stbl, b'co64')
    if stsz is None or stsc is None or (stco is None) == (co64 is None):
        _refuse('unreadable', 'the video track has no usable sample table (stsz, stsc and one of stco, co64)', _UNREADABLE_HE)
    if stsz[1] - stsz[0] < 12:
        _refuse('unreadable', 'the stsz box is cut short', _UNREADABLE_HE)
    fixed, count = struct.unpack('>II', data[stsz[0] + 4:stsz[0] + 12])
    if count > MAX_SAMPLES:
        _refuse('unreadable', f'{count} samples is more than the {MAX_SAMPLES} read', _UNREADABLE_HE)
    if fixed:
        sizes = [fixed] * count
    else:
        if count > (stsz[1] - stsz[0] - 12) // 4:
            _refuse('unreadable', 'the stsz box says more samples than it holds', _UNREADABLE_HE)
        sizes = list(struct.unpack(f'>{count}I', data[stsz[0] + 12:stsz[0] + 12 + 4 * count]))
    runs = list(struct.iter_unpack('>III', _table(data, stsc, 'stsc', 12)))
    offsets = [o for (o,) in struct.iter_unpack('>I', _table(data, stco, 'stco', 4))] if stco else \
        [o for (o,) in struct.iter_unpack('>Q', _table(data, co64, 'co64', 8))]
    if any(b[0] <= a[0] for a, b in zip(runs, runs[1:])):     # FFmpeg rewrites a repeated first_chunk, so the players split the samples differently
        _refuse('unreadable', 'the stsc box has a first_chunk that does not increase', _UNREADABLE_HE)
    found, nals, sample = [], 0, 0
    for run, (first, per, desc) in enumerate(runs):
        last = runs[run + 1][0] - 1 if run + 1 < len(runs) else len(offsets)
        if desc != 1 or first < 1 or per < 1 or last < first - 1:
            _refuse('unreadable', 'the stsc box points at a sample description other than the first', _UNREADABLE_HE)
        for chunk in range(first, last + 1):
            at = offsets[chunk - 1] if chunk <= len(offsets) else None
            if at is None:
                _refuse('unreadable', 'the stsc box names a chunk the file does not have', _UNREADABLE_HE)
            for _ in range(per):
                if sample >= count:
                    break
                size, end = sizes[sample], at + sizes[sample]
                if end > len(data):
                    _refuse('unreadable', f'sample {sample + 1} runs past the end of the file', _UNREADABLE_HE)
                pos = at
                while pos < end:
                    nals += 1
                    sps.nal()
                    if nals > len(data) or pos + length_size > end:
                        _refuse('unreadable', 'the NAL units of a sample do not fill it', _UNREADABLE_HE)
                    n = int.from_bytes(data[pos:pos + length_size], 'big')
                    pos += length_size
                    if n < 1 or pos + n > end:
                        _refuse('unreadable', 'the NAL units of a sample do not fill it', _UNREADABLE_HE)
                    if data[pos] & 0x1f == 7:
                        found.append(sps.size(data[pos:pos + n]))
                    pos += n
                at, sample = end, sample + 1
    if sample != count:
        _refuse('unreadable', f'the chunks hold {sample} samples and the stsz box says {count}', _UNREADABLE_HE)
    return found


def _facts(data: bytes, moov: tuple, mvhd: tuple) -> dict:
    """Every video track counts, and each states its facts in several places; the worst of them is what is judged: the
    longest of the movie header, each track's own header, each track's sample table (stts) and each track's edit list
    (elst); the largest width and height of the track header, the sample entry's coded size and every SPS (in the avcC and in
    the samples themselves), and every SPS's size as coded, before its cropping, is held to the same limit. A file whose places disagree on the size, within the limits, is refused
    as `size_mismatch` (the track header may be the SPS size turned a quarter turn). A track is a video track by its
    sample entry, not by its handler: it is left out only when its handler says it is not video AND every entry is a
    known audio, text or metadata kind, and such a track is itself refused: the video is silent and a track the gate does
    not measure must not exist. A sample description of more than one entry is refused. Two boxes of one kind in one
    place are refused. A fragmented MP4 is refused, and so is a file with a box a player reads and the gate does not
    (see _scan), a pixel aspect ratio other than 1:1 and an stsc that does not increase."""
    movie = _time(data, mvhd, 'mvhd')
    movie_scale = struct.unpack('>I', data[mvhd[0] + (20 if data[mvhd[0]] == 1 else 12):][:4])[0]
    if any(k == b'moof' for k, _, _ in _boxes(data, 0, len(data))):
        _refuse('fragmented', 'the MP4 is fragmented (movie fragments): its length is not in its headers',
                'הסרטון בנוי מקטעים (fragmented MP4). אפשר לייצא אותו מחדש כ-MP4 רגיל (faststart).')
    _scan(data, moov)                        # every box of the movie, at every depth, before any of it is read
    sps = _Sps()
    seconds, widths, heights, rw, rh, codec, agree, tracks = movie, [], [], [], [], None, True, 0
    for kind, ts, te in _boxes(data, *moov):
        if kind != b'trak':
            continue
        mdia = _child(data, ts, te, b'mdia')
        if not mdia:
            _refuse('unreadable', 'a track has no mdia box', _UNREADABLE_HE)
        hdlr = _child(data, *mdia, b'hdlr')
        minf = _child(data, *mdia, b'minf')
        stbl = minf and _child(data, *minf, b'stbl')
        stsd = stbl and _child(data, *stbl, b'stsd')
        if not stsd or stsd[1] - stsd[0] < 8:
            _refuse('unreadable', 'a track has no sample description', _UNREADABLE_HE)
        entries = [k for k, _, _ in _boxes(data, stsd[0] + 8, stsd[1])]
        if struct.unpack('>I', data[stsd[0] + 4:stsd[0] + 8])[0] != 1 or len(entries) != 1:
            _refuse('unreadable', f'a sample description holds {len(entries)} entries ({struct.unpack(">I", data[stsd[0] + 4:stsd[0] + 8])[0]} '
                    'stated), not exactly 1', _UNREADABLE_HE)
        if hdlr and data[hdlr[0] + 8:hdlr[0] + 12] != b'vide' and entries[0] in NON_VIDEO:
            _refuse('non_video_track', f'the MP4 has a track that is not video ({entries[0].decode("latin-1")}): the background '
                    'video is silent, and a track the gate does not measure sets how long the player runs',
                    'בקובץ יש רצועה שאינה וידאו (שמע, טקסט או נתונים). הסרטון ברקע מושתק; אפשר לייצא אותו בלי שמע (ffmpeg -an).')
        tkhd = _child(data, ts, te, b'tkhd')
        mdhd = _child(data, *mdia, b'mdhd')
        if not tkhd or not mdhd or tkhd[1] - tkhd[0] < 84 or stsd[1] - stsd[0] < 8 + 36:
            _refuse('unreadable', 'the video track is missing its headers or sample description', _UNREADABLE_HE)
        tracks += 1
        track = _time(data, mdhd, 'mdhd')
        at = mdhd[0] + (20 if data[mdhd[0]] == 1 else 12)
        samples = _samples_seconds(data, stbl, struct.unpack('>I', data[at:at + 4])[0])   # _time found the scale non-zero
        edits = _edit_seconds(data, (ts, te), movie_scale)
        width, height = (v >> 16 for v in struct.unpack('>II', data[tkhd[1] - 8:tkhd[1]]))
        entry = stsd[0] + 8                  # the first sample entry: size, type, 6 + 2 + 16 bytes, then width and height
        coded_w, coded_h = struct.unpack('>HH', data[entry + 32:entry + 36])
        name = data[entry + 4:entry + 8].decode('latin-1')
        sizes, raw = [(width, height), (coded_w, coded_h)], []
        if name.encode('latin-1') in H264:
            config, length_size = _avc_config(data, entry, sps)
            found = config + _sample_sps(data, stbl, length_size, sps)
            sizes += [c for c, _ in found]
            raw = [r for _, r in found]
        seconds = max(seconds, track, samples, edits)
        widths += [w for w, _ in sizes]
        heights += [h for _, h in sizes]
        rw += [w for w, _ in raw]
        rh += [h for _, h in raw]
        spec = sizes[1:]                     # the coded size and every SPS must be the same picture; the track header may be turned
        agree = agree and len(set(spec)) == 1 and (width, height) in (spec[0], spec[0][::-1])
        codec = name if name.encode('latin-1') not in H264 or codec is None else codec   # a track that is not H.264 is named
    if not tracks:
        _refuse('no_video_track', 'the MP4 has no video track', 'בקובץ אין רצועת וידאו.')
    worst = (max(widths), max(heights))
    if rw and _over_size(max(rw), max(rh)) and not _over_size(*worst):   # a small crop of a picture coded over the limit
        _refuse('too_big_resolution', f'{max(rw)}x{max(rh)} as coded (before cropping) is over 720p ({MAX_LONG_SIDE}x{MAX_SHORT_SIDE})',
                f'הסרטון מקודד ברזולוציה {max(rw)}x{max(rh)}; המגבלה היא 720p ({MAX_LONG_SIDE}x{MAX_SHORT_SIDE}).')
    if not agree and not _over_size(*worst):
        _refuse('size_mismatch', 'the video track states its size differently in its track header, its sample entry and its '
                'SPS', 'הקובץ מצהיר על גדלים שונים לסרטון עצמו, ולכן אי אפשר לסמוך עליו.')
    if not seconds:
        _refuse('unreadable', 'the video track has no samples', _UNREADABLE_HE)
    return {'seconds': round(seconds, 3), 'width': worst[0], 'height': worst[1], 'codec': codec}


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
    if not 0 < meta['seconds'] <= MAX_SECONDS:
        _refuse('too_long', f'{meta["seconds"]} s is over the limit of {MAX_SECONDS:g} s',
                f'הסרטון באורך {meta["seconds"]:g} שניות; המגבלה היא {MAX_SECONDS:g} שניות.')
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
