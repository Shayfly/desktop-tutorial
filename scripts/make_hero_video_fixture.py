#!/usr/bin/env python3
"""Developer tool (not run in CI): make the CANONICAL hero-video fixtures of tests/fixtures/hero_video (PR #660).

The platform's gate (omni_prod/section_library/hero_video.py) accepts one MP4 layout only: what `hero_video.write` makes
of a file's facts. A fixture must therefore be that layout. This script makes the three good fixtures the tests use:

  ok.mp4              1280x720, 4 s at 24 fps, main profile (the page's video; poster.jpg is its first frame)
  crop_322x182.mp4    322x182 (a coded 336x192 picture cropped), 1 s
  crop_1278x718.mp4   1278x718 (a coded 1280x720 picture cropped), 1 s

It runs the local ffmpeg (6.1.1 when the fixtures were made, 2026-12-05) with `-bf 0` (no B-frames, so no ctts and no
edit list), `-profile:v main` and `-bsf:v filter_units=remove_types=6` (no SEI), then REMUXES the encoder's own MP4 into
the platform's layout. The lenient reader of an encoder's output lives here, in `remux`, and nowhere in the product: the
gate never reads an encoder's layout, it only checks that a file is the layout. The other files in tests/fixtures/hero_video
(the review files of rounds 1 to 5) are crafted by hand and are the refusal corpus. So is r6_bframes.mp4 (round 6): ffmpeg testsrc2
160x96 at 24 fps for 1 s, libx264 main `-bf 3 -g 12` (the platform's flags with B-frames on), remuxed by `remux` with its
ctts check skipped, so that the player-visible out-of-order slices are in a file whose layout is otherwise the platform's.

  python3 scripts/make_hero_video_fixture.py            # writes the three videos and poster.jpg
  python3 scripts/make_hero_video_fixture.py --check    # ffprobe-reads each file the gate accepts (needs ffprobe)

Re-running it with another ffmpeg gives other bytes; tests/test_hero_video.py pins `write`'s layout by digest, not these files.
"""
from __future__ import annotations

import argparse
import json
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from omni_prod.section_library import hero_video as HV   # noqa: E402

OUT = ROOT / 'tests' / 'fixtures' / 'hero_video'
# the blue and gold gradient of the demo law firm; the source is generated, so no third-party footage is in the repository
SOURCE = 'gradients=s={w}x{h}:r={fps}:d={sec}:c0=0x1c3a68:c1=0xc9a82a:c2=0x0e1628:nb_colors=3:x0=0:y0={h}:x1={w}:y1=0:speed=0.02:seed=7'
SPECS = {
    'ok.mp4': dict(w=1280, h=720, fps=24, sec=4, vf='', crf=33),
    'crop_322x182.mp4': dict(w=322, h=182, fps=10, sec=1, vf='', crf=28),
    'crop_1278x718.mp4': dict(w=1278, h=718, fps=10, sec=1, vf='', crf=33),
}


def encode(w: int, h: int, fps: int, sec: int, vf: str, crf: int) -> bytes:
    """An MP4 as ffmpeg's muxer writes it: H.264 main, no B-frames, no SEI, one video track."""
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / 'enc.mp4'
        cmd = ['ffmpeg', '-nostdin', '-hide_banner', '-loglevel', 'error', '-y', '-f', 'lavfi', '-i', SOURCE.format(w=w, h=h, fps=fps, sec=sec),
               '-an', '-map_metadata', '-1', '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-profile:v', 'main', '-preset', 'medium',
               '-bf', '0', '-g', str(fps * 2), '-crf', str(crf), '-threads', '2', '-fflags', '+bitexact', '-flags:v', '+bitexact',
               '-bsf:v', 'filter_units=remove_types=6', '-movflags', '+faststart', '-f', 'mp4', str(target)]
        subprocess.run(cmd, check=True)
        return target.read_bytes()


def _find(data: bytes, start: int, end: int, path: tuple):
    """(body start, end) of the box at `path` below start..end: the first box of each name (an encoder's own file is trusted)."""
    for name in path:
        i, hit = start, None
        while i + 8 <= end:
            size, kind = struct.unpack('>I4s', data[i:i + 8])
            if size < 8 or i + size > end:
                raise ValueError('a bad box in the encoder output')
            if kind == name:
                hit = (i + 8, i + size)
                break
            i += size
        if hit is None:
            return None
        start, end = hit
    return start, end


def remux(data: bytes) -> bytes:
    """The platform's layout of an encoder's MP4: its sample tables read leniently, its samples cut to the slice NAL units."""
    stbl = _find(data, 0, len(data), (b'moov', b'trak', b'mdia', b'minf', b'stbl'))
    mdhd = _find(data, 0, len(data), (b'moov', b'trak', b'mdia', b'mdhd'))
    if not stbl or not mdhd or data[mdhd[0]] != 0:
        raise ValueError('the encoder output has no version-0 video track')
    if _find(data, *stbl, (b'ctts',)):
        raise ValueError('the encoder output has B-frames (ctts): encode with -bf 0')
    box = lambda kind: _find(data, *stbl, (kind,))          # noqa: E731
    scale = struct.unpack('>I', data[mdhd[0] + 12:mdhd[0] + 16])[0]
    runs = HV._table(data, box(b'stts'), 8, 8)
    sizes = [x for (x,) in HV._table(data, box(b'stsz'), 12, 4)]
    sync = [x for (x,) in HV._table(data, box(b'stss'), 8, 4)] if box(b'stss') else list(range(1, len(sizes) + 1))
    chunks_per = HV._table(data, box(b'stsc'), 8, 12)
    offsets = [x for (x,) in HV._table(data, box(b'stco'), 8, 4)]
    stsd = box(b'stsd')
    avcc = _find(data, stsd[0] + 8 + 86, stsd[1], (b'avcC',))
    a = data[avcc[0]:avcc[1]]
    n = struct.unpack('>H', a[6:8])[0]
    sps = a[8:8 + n]
    m = struct.unpack('>H', a[9 + n:11 + n])[0]
    pps = a[11 + n:11 + n + m]
    samples, k = [], 0
    for r, (first, per, _) in enumerate(chunks_per):
        last = chunks_per[r + 1][0] - 1 if r + 1 < len(chunks_per) else len(offsets)
        for chunk in range(first, last + 1):
            at = offsets[chunk - 1]
            for _ in range(per):
                if k >= len(sizes):
                    break
                sample, pos, kept = data[at:at + sizes[k]], 0, b''
                while pos < len(sample):
                    length = int.from_bytes(sample[pos:pos + 4], 'big')
                    if sample[pos + 4] & 0x1f in HV.SLICE_NALS:      # an SEI, a delimiter or a repeated parameter set is dropped
                        kept += sample[pos:pos + 4 + length]
                    pos += 4 + length
                samples.append(kept)
                at += sizes[k]
                k += 1
    return HV.write({'timescale': scale, 'runs': runs, 'sync': sync, 'sizes': [len(s) for s in samples], 'sps': sps, 'pps': pps,
                     'payload': b''.join(samples)})


def poster(video: bytes) -> bytes:
    """The first frame of a video as a JPEG (the page's poster)."""
    with tempfile.TemporaryDirectory() as tmp:
        src, jpg = Path(tmp) / 'v.mp4', Path(tmp) / 'p.jpg'
        src.write_bytes(video)
        subprocess.run(['ffmpeg', '-nostdin', '-hide_banner', '-loglevel', 'error', '-y', '-i', str(src), '-frames:v', '1', '-q:v', '5',
                        str(jpg)], check=True)
        return jpg.read_bytes()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--check', action='store_true', help='read each fixture with ffprobe and the gate, write nothing')
    args = ap.parse_args()
    for name, spec in SPECS.items():
        path = OUT / name
        if args.check:
            data = path.read_bytes()
            probed = json.loads(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'stream=profile,width,height,nb_frames,duration',
                                                '-of', 'json', str(path)], check=True, capture_output=True, text=True).stdout)['streams'][0]
            print(name, HV.check(data), probed)
            continue
        data = remux(encode(**spec))
        HV.check(data)          # the gate accepts what this script makes, or the script stops
        path.write_bytes(data)
        print(f'{name}: {len(data):,} bytes', HV.probe(data))
    if not args.check:
        (OUT / 'poster.jpg').write_bytes(poster((OUT / 'ok.mp4').read_bytes()))
        print('poster.jpg written')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
