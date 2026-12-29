"""Synthetic clips of several actions of one figure on green, for tests/test_clip_actions.py and tests/test_venice_clip_sample.py. Drawn with PIL (as
tests/test_game_motion.py draws its figure): no provider, no money. They say nothing about what a video model really draws."""
import io
import math
import os
import subprocess
import tempfile

from PIL import Image, ImageDraw

from omni_prod import game_motion as GM

W, H, FPS = 424, 240, 12
SKIN, SHIRT, TROUSERS, BOOT = (230, 190, 150), (200, 40, 40), (40, 40, 160), (60, 40, 30)


def figure(*, x=190, lean=0, crouch=0, punch=0.0, kick=0.0, up=0.0, legs=0.0, down=0.0, zoom=1.0, mirrored=False):
    """One frame, facing right. punch/kick/up/down are 0..1; `legs` is the half width of the open legs, in pixels."""
    im = Image.new('RGB', (W, H), (0, 255, 0))
    d = ImageDraw.Draw(im)
    floor = 205
    hip = (x, floor - 60 + crouch)
    neck = (x + lean, hip[1] - 55)
    for sign in (-1, 1):
        foot = (x + sign * (14 + legs), floor)
        if sign == 1 and kick:
            foot = (x + 14 + 70 * kick, floor - 75 * kick)
        d.line([hip, foot], fill=TROUSERS, width=14)
        d.rectangle((foot[0] - 7, foot[1] - 8, foot[0] + 13, foot[1]), fill=BOOT)
    d.line([hip, neck], fill=SHIRT, width=26)
    d.ellipse((neck[0] - 16, neck[1] - 32, neck[0] + 16, neck[1]), fill=SKIN)
    d.rectangle((neck[0] + 12, neck[1] - 20, neck[0] + 22, neck[1] - 14), fill=SKIN)         # the nose says which way it faces
    shoulder = (neck[0], neck[1] + 10)
    hand = (shoulder[0] + 22 + 65 * punch + 6 * up, shoulder[1] + 14 - 14 * punch - 70 * up)
    d.line([shoulder, hand], fill=SKIN, width=11)
    d.ellipse((hand[0] - 9, hand[1] - 9, hand[0] + 9, hand[1] + 9), fill=(250, 250, 250))
    if down:          # turned over backwards round the feet, and held on the floor
        im = im.rotate(88 * down, center=(x, floor - 12), fillcolor=(0, 255, 0))
    if mirrored:
        im = im.transpose(Image.FLIP_LEFT_RIGHT)
    if zoom != 1.0:
        big = im.resize((round(W * zoom), round(H * zoom)), Image.BILINEAR)
        im = Image.new('RGB', (W, H), (0, 255, 0))
        im.paste(big, ((W - big.width) // 2, H - big.height))
    return im


def _frames(seconds):
    return max(1, round(seconds * FPS))


def stance(seconds):
    return [{} for _ in range(_frames(seconds))]


def _there_and_back(seconds, key, peak=1.0):
    """Out, held a moment, back."""
    n = _frames(seconds)
    return [{key: peak * min(1.0, 2.2 * math.sin(math.pi * (i + 1) / (n + 1)))} for i in range(n)]


def punch(seconds=1.1):
    return _there_and_back(seconds, 'punch')


def kick(seconds=1.2):
    return _there_and_back(seconds, 'kick')


def special(seconds=1.4):
    n = _frames(seconds)
    return [{'up': min(1.0, 2.2 * math.sin(math.pi * (i + 1) / (n + 1))), 'crouch': 25 * math.sin(2 * math.pi * (i + 1) / (n + 1))} for i in range(n)]


def hit(seconds=1.2):
    n = _frames(seconds)
    return [{'lean': -42 * min(1.0, 2.2 * math.sin(math.pi * (i + 1) / (n + 1))), 'x': 190 - 14 * math.sin(math.pi * (i + 1) / (n + 1))} for i in range(n)]


def fall(seconds=2.4):
    n = _frames(seconds)
    return [{'down': min(1.0, (i + 1) / (n * 0.45))} for i in range(n)]


def walk(seconds=2.0):
    return [{'legs': 3 + 20 * abs(math.sin(math.pi * i / 8)), 'lean': 2} for i in range(1, _frames(seconds) + 1)]          # a step every 8 frames


def run(seconds=2.5):
    return [{'legs': 8 + 30 * abs(math.sin(math.pi * i / 4)), 'lean': 24, 'crouch': 8, 'punch': 0.2} for i in range(1, _frames(seconds) + 1)]          # a step every 4


def poses(*parts):
    out = []
    for p in parts:
        out += p
    return out


def PLAN_A():
    return poses(stance(0.6), punch(), stance(0.6), kick(), stance(0.6), special(), stance(0.6), hit(), stance(0.6), walk(2.4), run(3.4))


def draw(rows, *, pan=0.0, zoom=0.0):
    """`pan`: pixels the camera moves per frame; `zoom`: share it grows over the whole clip."""
    return [figure(**{**p, 'x': p.get('x', 190) + pan * i, 'zoom': 1.0 + zoom * i / len(rows)}) for i, p in enumerate(rows)]


def pngs(images):
    out = []
    for im in images:
        buf = io.BytesIO()
        im.save(buf, format='PNG')
        out.append(buf.getvalue())
    return out


def mp4_of(images, fps=FPS):
    with tempfile.TemporaryDirectory() as d:
        for i, f in enumerate(images):
            f.save(os.path.join(d, f'f{i:04d}.png'), compress_level=1)
        out = os.path.join(d, 'o.mp4')
        subprocess.run([GM._ffmpeg(), '-hide_banner', '-loglevel', 'error', '-y', '-framerate', str(fps), '-i', os.path.join(d, 'f%04d.png'), '-c:v', 'libx264',
                        '-crf', '18', '-pix_fmt', 'yuv420p', '-an', out], check=True, capture_output=True)
        with open(out, 'rb') as f:
            return f.read()
