"""MP4 / MOV: `scrub` runs on the API host (pure Python: it has no ffmpeg), `transcode` on the worker (ffmpeg from
requirements-video.txt).

scrub: the length and the picture track are read from the boxes; location metadata is blanked in place (same size, so
no offset moves): every `udta`, `meta` and `uuid` box, and the samples of every track that is neither picture nor sound
(phones and action cameras write GPS as such a track). A file that still names a location afterwards is refused."""
from __future__ import annotations

import os
import re
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

from . import FileError

MAX_SECONDS = 60.0
MAX_BOXES = 4000
MAX_SAMPLES = 400_000
MAX_PIXELS = 4096 * 2304                 # 4K; decoding 8192x8192 took 2 GB
TIMEOUT_SECONDS = 180
MEMORY_BYTES = 3 * 1024 ** 3               # ffmpeg's address space: an untrusted file cannot take the worker's memory
_CONTAINERS = (b'moov', b'trak', b'mdia', b'minf', b'stbl', b'moof', b'traf', b'edts')
_PRIVATE = (b'udta', b'meta', b'uuid')
_LOCATION = (b'\xa9xyz', b'com.apple.quicktime.location', b'GPSCoordinates', b'exif:GPS', b'loci')


def _bad(why: str) -> FileError:
    return FileError('unreadable_video', f'the video could not be read ({why})')


def _boxes(data, start: int, end: int, budget: list):
    """(type, box start, payload start, box end) of the boxes in [start, end)."""
    pos = start
    while pos + 8 <= end:
        budget[0] += 1
        if budget[0] > MAX_BOXES:
            raise _bad('too many boxes')
        size, kind = struct.unpack_from('>I4s', data, pos)
        head = 8
        if size == 1:
            if pos + 16 > end:
                raise _bad('a box is cut short')
            size, head = struct.unpack_from('>Q', data, pos + 8)[0], 16
        elif size == 0:
            size = end - pos
        if size < head or pos + size > end:
            raise _bad('a box is cut short')
        yield kind, pos, pos + head, pos + size
        pos += size


def _walk(data, start, end, budget, depth=0):
    for kind, begin, body, stop in _boxes(data, start, end, budget):
        yield kind, begin, body, stop
        if kind in _CONTAINERS and depth < 8:
            yield from _walk(data, body, stop, budget, depth + 1)


def _blank(data: bytearray, begin: int, body: int, stop: int) -> None:
    data[begin + 4:begin + 8] = b'free'
    data[body:stop] = bytes(stop - body)


def _table(data, body: int, stop: int, offset: int, width: int, count: int):
    if count > MAX_SAMPLES or body + offset + count * width > stop:
        raise _bad('a sample table is too long')
    return body + offset


def _zero_samples(data: bytearray, tables: dict, zeroed: list) -> None:
    """Zero the sample bytes of one track, from its own sample tables. `zeroed`: one count for all the file's tracks."""
    if not {b'stsz', b'stsc'} <= set(tables) or not (b'stco' in tables or b'co64' in tables):
        return                                      # no samples of its own to find
    body, stop = tables[b'stsz']
    fixed, count = struct.unpack_from('>II', data, body + 4)
    if count > MAX_SAMPLES:
        raise _bad('a sample table is too long')
    if fixed:
        sizes = [fixed] * count
    else:
        at = _table(data, body, stop, 12, 4, count)
        sizes = list(struct.unpack_from(f'>{count}I', data, at))
    wide = b'stco' not in tables
    body, stop = tables[b'co64' if wide else b'stco']
    n = struct.unpack_from('>I', data, body + 4)[0]
    at = _table(data, body, stop, 8, 8 if wide else 4, n)
    chunks = struct.unpack_from(f'>{n}{"Q" if wide else "I"}', data, at)
    body, stop = tables[b'stsc']
    n = struct.unpack_from('>I', data, body + 4)[0]
    at = _table(data, body, stop, 8, 12, n)
    runs = [struct.unpack_from('>III', data, at + i * 12) for i in range(n)]
    sample = run = per = 0
    for index, offset in enumerate(chunks, 1):
        while run < len(runs) and runs[run][0] <= index:      # the runs are in chunk order (the format): one pass
            per, run = runs[run][1], run + 1
        length = sum(sizes[sample:sample + per])
        zeroed[0] += length
        if zeroed[0] > len(data):
            raise _bad('the sample tables name more bytes than the file has')
        sample += per
        if offset + length > len(data):
            raise _bad('a sample lies outside the file')
        data[offset:offset + length] = bytes(length)


def _too_big_picture() -> FileError:
    return FileError('video_too_large_picture', 'videos up to 4K are accepted; export it smaller', 413)


def scrub(raw: bytes) -> tuple[bytes, dict]:
    try:
        return _scrub(raw)
    except FileError:
        raise
    except (struct.error, IndexError, ValueError, OverflowError) as exc:      # a box shorter than it says
        raise _bad(f'a box is malformed: {type(exc).__name__}') from exc


def _scrub(raw: bytes) -> tuple[bytes, dict]:
    data = bytearray(raw)
    budget = [0]
    boxes = list(_walk(data, 0, len(data), budget))
    top = [k for k, *_ in _boxes(data, 0, len(data), [0])]
    if not top or top[0] != b'ftyp' or b'moov' not in top:
        raise _bad('it is not a complete MP4 or MOV file')
    seconds = None
    video, fragmented = None, b'moof' in top
    zeroed = [0]
    for kind, begin, body, stop in boxes:
        if kind == b'mvhd':
            if data[body] == 1:
                scale, duration = struct.unpack_from('>IQ', data, body + 20)
            else:
                scale, duration = struct.unpack_from('>II', data, body + 12)
            seconds = duration / scale if scale and duration else None
        if kind != b'trak':
            continue
        inside = list(_walk(data, body, stop, [0]))
        # the track's own handler ('mhlr' in MOV, zero in MP4), not the data handler a MOV writes beside it
        handler = next((bytes(data[b + 8:b + 12]) for k, _, b, _ in inside
                        if k == b'hdlr' and bytes(data[b + 4:b + 8]) != b'dhlr'), None)
        if handler == b'vide':
            entry = next((b for k, _, b, _ in inside if k == b'stsd'), None)
            header = next(((b, e) for k, _, b, e in inside if k == b'tkhd'), None)
            if entry is None or header is None:
                raise _bad('the picture track is incomplete')
            width, height = struct.unpack_from('>II', data, header[1] - 8)
            coded = struct.unpack_from('>HH', data, entry + 40)         # the size the picture is stored at
            if max(coded[0] * coded[1], (width >> 16) * (height >> 16)) > MAX_PIXELS:
                raise _too_big_picture()
            video = {'codec': bytes(data[entry + 12:entry + 16]).decode('latin-1'),
                     'width': width >> 16, 'height': height >> 16}
        elif handler != b'soun':
            if fragmented:
                raise FileError('video_location', 'this video carries a data track that cannot be removed; '
                                                  'export it again as a plain MP4')
            _zero_samples(data, {k: (b, e) for k, _, b, e in inside}, zeroed)
            _blank(data, begin, body, stop)
    for kind, begin, body, stop in boxes:
        if kind in _PRIVATE:
            _blank(data, begin, body, stop)
    if video is None:
        raise _bad('it has no picture track')
    if seconds is None:
        raise FileError('video_no_length', 'the length of the video is not written in it; export it again as MP4')
    if seconds > MAX_SECONDS:
        raise FileError('video_too_long', f'videos of at most {int(MAX_SECONDS)} seconds are accepted '
                                          f'(this one has {seconds:.0f})', 413)
    # the boxes that are read as metadata only: compressed picture bytes may hold any four bytes by chance
    head = b''.join(bytes(data[b:e]) for k, _, b, e in boxes if k in (b'ftyp', b'mvhd', b'tkhd', b'hdlr', b'stsd'))
    if any(mark in head for mark in _LOCATION) or b'com.apple.quicktime.location' in data:
        raise FileError('video_location', 'the location written in this video could not be removed')
    return bytes(data), {'seconds': round(seconds, 2), **video}


def ffmpeg_path() -> str | None:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError):
        return shutil.which('ffmpeg')


def _limit_memory() -> None:
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY_BYTES, MEMORY_BYTES))


def transcode(data: bytes, *, seconds: float, max_bytes: int) -> tuple[bytes, bytes, int, int]:
    """(mp4, jpeg poster, width, height): H.264 + AAC, no metadata, at most max_bytes, or FileError."""
    exe = ffmpeg_path()
    if not exe:
        raise FileError('no_ffmpeg', 'this host cannot prepare a video for a site (no ffmpeg)', 503)
    seconds = max(1.0, min(float(seconds), MAX_SECONDS))
    with tempfile.TemporaryDirectory(prefix='omni-video-') as td:
        source, target, poster = (os.path.join(td, n) for n in ('in.mp4', 'out.mp4', 'poster.jpg'))
        Path(source).write_bytes(data)

        def run(*args):
            try:
                done = subprocess.run([exe, '-nostdin', '-hide_banner', '-loglevel', 'error', '-y',
                                       '-protocol_whitelist', 'file', '-f', 'mov', '-max_pixels', str(MAX_PIXELS), *args],
                                      capture_output=True, timeout=TIMEOUT_SECONDS,
                                      preexec_fn=_limit_memory if os.name == 'posix' else None)
            except subprocess.TimeoutExpired as exc:
                raise _bad('preparing it took too long') from exc
            if done.returncode:
                raise _bad(done.stderr.decode('utf-8', 'replace').strip()[-200:])

        for share in (0.85, 0.6):
            total = int(max_bytes * 8 * share / seconds)
            audio = min(64_000, total // 5)
            rate = max(60_000, total - audio)
            edge = 1280 if rate > 900_000 else 854 if rate > 300_000 else 640
            run('-i', source, '-t', str(MAX_SECONDS), '-map', '0:v:0', '-map', '0:a:0?', '-map_metadata', '-1',
                '-map_chapters', '-1', '-vf',
                f"scale='min({edge},iw)':'min({edge},ih)':force_original_aspect_ratio=decrease:force_divisible_by=2",
                '-c:v', 'libx264', '-preset', 'veryfast', '-pix_fmt', 'yuv420p', '-b:v', str(rate), '-maxrate',
                str(rate), '-bufsize', str(rate * 2), '-c:a', 'aac', '-b:a', str(audio), '-ac', '1',
                '-movflags', '+faststart', target)
            if os.path.getsize(target) <= max_bytes:
                break
        else:
            raise FileError('video_too_heavy', 'the video could not be made small enough for the site; use a shorter one',
                            413)
        run('-ss', str(min(0.5, seconds / 2)), '-i', target, '-frames:v', '1', '-q:v', '6', poster)
        out, info = scrub(Path(target).read_bytes())      # ffmpeg writes its own udta: blanked like any other
        return out, Path(poster).read_bytes(), info['width'], info['height']


def looks_clean_mp4(data: bytes) -> bool:
    """What a version may carry as a customer's video: an H.264 MP4 with nothing left to scrub."""
    try:
        cleaned, info = scrub(data)
    except FileError:
        return False
    return cleaned == data and info['codec'] == 'avc1' and not re.search(rb'com\.apple\.quicktime', data)
