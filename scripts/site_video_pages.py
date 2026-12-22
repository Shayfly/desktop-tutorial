"""Writes the page set tests/site_video_browser.cjs loads (warehouse 137/153, OMNI_SITE_VIDEO=owner): the section library's demo page with the hero video
(the phone variant the owner's build makes, and the variant of #660 that waits for 768 px), the test video of tests/fixtures/hero_video and a stand-in
hero picture (a plain gradient made here for the measurement only, never shipped).

    python3 scripts/site_video_pages.py OUT_DIR
"""
from __future__ import annotations

import copy
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from omni_prod import section_library as L  # noqa: E402
from omni_prod.section_library import demo_law_firm as D, hero_video as HV  # noqa: E402


def content(phones: bool) -> dict:
    c = copy.deepcopy(D.CONTENT)
    c['hero']['image'] = {'src': 'assets/hero.jpg', 'alt': 'משרד עורכי דין', 'width': 1600, 'height': 900}
    c['placement'] = 'full'
    c['hero']['video'] = HV.carry((ROOT / 'tests' / 'fixtures' / 'hero_video' / 'ok.mp4').read_bytes(), 1)[1]
    if phones:
        c['hero']['video_phones'] = True
        c['hero']['video_portrait'] = HV.carry((ROOT / 'tests' / 'fixtures' / 'hero_video' / 'ok.mp4').read_bytes(), 2)[1]
    return c


def main(out: Path) -> None:
    from PIL import Image
    out = Path(out)
    (out / 'assets').mkdir(parents=True, exist_ok=True)
    _, contract, _ = D.build()
    for name, phones in (('phones.html', True), ('wide-only.html', False)):
        (out / name).write_text(L.page(content(phones), contract)[0], encoding='utf-8')
    (out / 'assets' / '148ai-video-1.mp4').write_bytes((ROOT / 'tests' / 'fixtures' / 'hero_video' / 'ok.mp4').read_bytes())
    im = Image.linear_gradient('L').resize((1600, 900)).convert('RGB')
    buf = io.BytesIO()
    im.save(buf, 'JPEG', quality=70)
    (out / 'assets' / '148ai-video-2.mp4').write_bytes((ROOT / 'tests' / 'fixtures' / 'hero_video' / 'ok.mp4').read_bytes())
    (out / 'assets' / 'hero.jpg').write_bytes(buf.getvalue())
    print(sorted(p.name for p in out.rglob('*') if p.is_file()))


if __name__ == '__main__':
    main(Path(sys.argv[1]))
