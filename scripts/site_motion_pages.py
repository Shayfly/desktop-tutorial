"""Writes the page set scripts/site_motion_measure.js measures (owner order 2026-12-21, motion pack): the section library's demo page, with and without
the pack, a stand-in hero picture (a plain gradient file made here for the measurement only, never shipped) and the vendored GSAP files the page names.

    python3 scripts/site_motion_pages.py OUT_DIR
"""
from __future__ import annotations

import copy
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from omni_prod import section_library as L  # noqa: E402
from omni_prod.section_library import demo_law_firm as D, open_resources as OR  # noqa: E402


def content(pack: bool, picture: bool = True) -> dict:
    c = copy.deepcopy(D.CONTENT)
    c['motion'] = 'scroll'
    c['layout'] = {'services': 'cards'}
    c['stats'] = [('1,500', 'תיקים'), ('3', 'עורכי דין'), ('98%', 'שביעות רצון'), ('2008', 'פעילים מאז')]
    if picture:
        c['hero']['image'] = {'src': 'assets/hero.jpg', 'alt': 'משרד עורכי דין', 'width': 1600, 'height': 900}
        c['placement'] = 'full'
    if pack:
        c['motion_pack'] = True
    return c


def main(out: Path) -> None:
    from PIL import Image
    out = Path(out)
    (out / 'assets').mkdir(parents=True, exist_ok=True)
    _, contract, _ = D.build()
    pages = {'pack.html': content(True), 'plain.html': content(False), 'pack-nopic.html': content(True, False)}
    for name, c in pages.items():
        html = L.page(c, contract)[0]
        (out / name).write_text(html, encoding='utf-8')
        for path, text in OR.site_files(html).items():
            (out / path.replace('public/', '', 1)).write_text(text, encoding='utf-8')
    from omni_prod import visual_qa as V
    import re
    (out / 'audit.js').write_text(re.search(r'AUDIT = r"""(.*?)"""', V.SCRIPT, re.S).group(1), encoding='utf-8')   # visual_qa's own page audit, as the sandbox runs it
    im = Image.linear_gradient('L').resize((1600, 900)).convert('RGB')
    buf = io.BytesIO()
    im.save(buf, 'JPEG', quality=70)
    (out / 'assets' / 'hero.jpg').write_bytes(buf.getvalue())
    print(sorted(p.name for p in out.rglob('*') if p.is_file()))


if __name__ == '__main__':
    main(Path(sys.argv[1]))
