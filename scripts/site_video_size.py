"""How heavy is the hero video the platform carries (warehouse 137/153)? Measured, not guessed: synthetic 1280x720 24 fps clips that stand in for what Google returns go
through the PRODUCTION path (site_video.closed_loop, game_motion.platform_mp4, hero_video.check) and the byte count of the file the page would load is printed.

    python3 scripts/site_video_size.py [--portrait] [seconds ...]       # default 5 8

"calm": slow waves of light over a smooth sky-and-sea gradient (the easy case). "busy": the same plus fresh film grain on every frame (the hard case: grain cannot be
predicted, so it is an upper bound for a real, textured clip). Neither is Google's real output, which was NOT measured (no live call), so a real clip lands between them
or above; the limit of 2,000,000 bytes (hero_video.MAX_BYTES) is what decides, and a clip over it is refused and the picture stays.
"""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

W, H, FPS = 1280, 720, 24        # --portrait: 720 x 1280, the 9:16 clip a phone held upright plays


def frames(seconds: int, grain: float):
    from PIL import Image
    n = seconds * FPS
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    rng = np.random.default_rng(7)
    for i in range(n):
        ph = 2 * np.pi * i / n                               # one full cycle: the last frame meets the first
        wave = np.sin(x / 90 + ph) * 0.5 + np.sin(y / 60 - 2 * ph) * 0.5 + np.sin((x + y) / 140 + ph) * 0.5
        base = np.stack([60 + 40 * (y / H) + 18 * wave, 110 + 50 * (y / H) + 22 * wave, 160 + 40 * (1 - y / H) + 26 * wave], -1)
        if grain:
            base = base + rng.normal(0, grain, base.shape)
        yield Image.fromarray(np.clip(base, 0, 255).astype('uint8'))


def google_like(seconds: int, grain: float) -> bytes:
    with tempfile.TemporaryDirectory() as d:
        for i, im in enumerate(frames(seconds, grain)):
            im.save(os.path.join(d, f'f{i:04d}.png'))
        out = os.path.join(d, 'g.mp4')
        subprocess.run([__import__('omni_prod.game_motion', fromlist=['_ffmpeg'])._ffmpeg(), '-hide_banner', '-loglevel', 'error', '-y', '-framerate', str(FPS), '-i', os.path.join(d, 'f%04d.png'), '-f', 'lavfi', '-i',
                        'anullsrc=r=44100:cl=mono', '-shortest', '-c:a', 'aac', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '20', out], check=True)
        return Path(out).read_bytes()


def main(argv) -> None:
    global W, H
    if '--portrait' in argv:
        W, H = 720, 1280
        argv = [a for a in argv if a != '--portrait']
    from omni_prod import site_video as SV
    from omni_prod.section_library import hero_video as HV
    rows = []
    for seconds in [int(a) for a in argv] or [5, 8]:
        for name, grain in (('calm', 0.0), ('busy', 3.0)):
            raw = google_like(seconds, grain)
            looped, note = SV.closed_loop(raw, seconds=seconds)
            from omni_prod import game_motion as M
            try:
                mp4 = M.platform_mp4(looped, seconds=seconds, label='measure')
                rows.append({'ratio': f'{W}x{H}', 'seconds': seconds, 'scene': name, 'google_like_bytes': len(raw), 'platform_bytes': len(mp4), 'fits_2MB': len(mp4) <= HV.MAX_BYTES, 'loop': note})
            except Exception as exc:  # noqa: BLE001 -- a clip over the limit is a result, not a crash
                rows.append({'seconds': seconds, 'scene': name, 'google_like_bytes': len(raw), 'platform_bytes': None, 'refused': str(exc)[:200], 'loop': note})
    print(json.dumps(rows, indent=1))


if __name__ == '__main__':
    main(sys.argv[1:])
