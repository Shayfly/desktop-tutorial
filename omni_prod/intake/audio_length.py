"""How many seconds of sound a recording holds, read from the file itself (the review of #948: the bound of ten minutes was the browser's word
only). No ffprobe on the API host, so the three containers a browser records are walked here; the audio is not decoded. The number is the
largest the file gives: the length in its header, which a browser's recorder often leaves at zero, or the end of its last piece."""
from __future__ import annotations

import struct


def _mp4(data: bytes) -> float:
    scale, default, header, ticks = 0, 0, 0.0, 0
    todo = [(0, len(data))]
    while todo:
        at, end = todo.pop()
        while at + 8 <= end:
            size, kind = struct.unpack_from('>I4s', data, at)
            body = at + 8
            if size == 1:
                size, body = struct.unpack_from('>Q', data, body)[0], at + 16
            stop = end if size == 0 else at + size
            if stop < body or stop > end:              # a box that claims more than there is: a file cut in the middle
                stop = end
            if kind in (b'moov', b'trak', b'mdia', b'mvex', b'moof', b'traf'):
                todo += [(stop, end), (body, stop)]    # inside first, then what follows, in the order of the file
                break
            if kind in (b'mvhd', b'mdhd'):
                units, length = struct.unpack_from('>IQ', data, body + 20) if data[body] else struct.unpack_from('>II', data, body + 12)
                unknown = length in (0xFFFFFFFF, 0xFFFFFFFFFFFFFFFF)
                header = max(header, length / units if units and not unknown else 0.0)
                scale = units if kind == b'mdhd' else scale
            elif kind == b'trex':
                default = struct.unpack_from('>I', data, body + 12)[0]
            elif kind == b'tfhd':
                flags = int.from_bytes(data[body + 1:body + 4], 'big')
                skip = body + 8 + 8 * bool(flags & 1) + 4 * bool(flags & 2)
                own = struct.unpack_from('>I', data, skip)[0] if flags & 8 else default
            elif kind == b'trun':
                flags, count = int.from_bytes(data[body + 1:body + 4], 'big'), struct.unpack_from('>I', data, body + 4)[0]
                first = body + 8 + 4 * bool(flags & 1) + 4 * bool(flags & 4)
                step = 4 * bin(flags & 0xF00).count('1')
                if flags & 0x100 and first + count * step > stop:     # the samples of one box are inside it: the walk stays linear
                    raise ValueError('a run of samples longer than its box')
                ticks += sum(struct.unpack_from('>I', data, first + i * step)[0] for i in range(count)) if flags & 0x100 else count * own
            at = stop
    return max(header, ticks / scale if scale else 0.0)


def _webm(data: bytes) -> float:
    def number(at: int, keep: bool) -> tuple[int, int, bool]:
        width = 9 - data[at].bit_length()
        if width > 8:
            raise ValueError('not EBML')
        value = int.from_bytes(data[at:at + width], 'big')
        bare = value & ((1 << 7 * width) - 1)
        return (value if keep else bare), at + width, bare == (1 << 7 * width) - 1
    at, scale, header, cluster, last = 0, 1_000_000, 0.0, 0, 0
    while at < len(data):
        kind, at, _ = number(at, True)
        size, at, unknown = number(at, False)
        if kind in (0x18538067, 0x1549A966, 0x1F43B675, 0xA0):     # Segment, Info, Cluster, BlockGroup: walked into
            continue
        if unknown:
            raise ValueError('an element without a length')
        body = data[at:at + size]
        if kind in (0x2AD7B1, 0xE7) and size > 8:      # an EBML whole number has 8 bytes at most; a longer one overflows the sum
            raise ValueError('a whole number too long')
        if kind == 0x2AD7B1:
            scale = int.from_bytes(body, 'big')
        elif kind == 0x4489:
            header = struct.unpack('>f' if size == 4 else '>d', body)[0]
        elif kind == 0xE7:
            cluster = int.from_bytes(body, 'big')
        elif kind in (0xA3, 0xA1):
            _, after, _ = number(at, False)
            last = max(last, cluster + struct.unpack_from('>h', data, after)[0])
        at += size
    return max(header, last) * scale / 1e9


def _ogg(data: bytes) -> float:
    if b'OpusHead' not in data[:200]:                   # its granules count at 48,000 a second whatever was recorded
        raise ValueError('not Opus')
    last, at = 0, data.find(b'OggS')
    while at >= 0:
        granule = struct.unpack_from('<q', data, at + 6)[0]
        last = max(last, granule)
        at = data.find(b'OggS', at + 27)
    return last / 48000


def seconds(data: bytes, mime: str) -> float | None:
    """None when the file does not say: another container, or one this cannot walk."""
    read = {'audio/mp4': _mp4, 'audio/webm': _webm, 'audio/ogg': _ogg}.get(mime)
    try:
        found = read(data) if read else 0.0
    except (ValueError, IndexError, struct.error, UnboundLocalError):
        return None
    return found if 0 < found < float('inf') else None
