#!/usr/bin/env python3
"""One table over a folder of HTML pages: how alike is each pair (omni_prod/distinctness.py, plan PR 1).

  python scripts/distinctness_report.py DIR          every *.html in DIR (not recursive), judged as one set
  python scripts/distinctness_report.py --library    the ten fixed briefs (tests/fixtures/distinctness/briefs_he.json)
                                                     rendered by the real section library, offline: the number of today
  python scripts/distinctness_report.py DIR --json   the same result as JSON

Exit 0 when the set passes, 1 when it does not, 2 when there is nothing to read (a missing or empty folder is an error,
never an empty pass). No model, no network, no spend."""
from __future__ import annotations

import argparse
import json
import pathlib
import statistics
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from omni_prod import distinctness as D  # noqa: E402

FIXTURES = ROOT / 'tests' / 'fixtures' / 'distinctness'


def load_dir(folder: pathlib.Path) -> dict:
    if not folder.is_dir():
        print(f'not a folder: {folder}', file=sys.stderr)
        raise SystemExit(2)
    pages = {f.stem: f.read_text(encoding='utf-8') for f in sorted(folder.glob('*.html'))}
    if not pages:
        print(f'no .html page in {folder}', file=sys.stderr)
        raise SystemExit(2)
    return pages


def library() -> dict:
    briefs = json.loads((FIXTURES / 'briefs_he.json').read_text(encoding='utf-8'))['briefs']
    return D.library_pages(briefs)


COLUMNS = (('skeleton', 'skeleton', 9, '.3f'), ('tags', 'tags', 7, '.3f'), ('css', 'css', 7, '.3f'), ('css_blocks', 'blocks', 8, '.3f'),
           ('copy', 'copy*', 7, '.3f'), ('fonts', 'font*', 7, '.2f'), ('palette_delta_e', 'colour dE', 10, '.1f'))


def table(result: dict) -> str:
    rows = [f"{'page a':<20}{'page b':<20}" + ''.join(f'{head:>{w}}' for _, head, w, _ in COLUMNS) + '  verdict']
    for p in result['pairs']:
        verdict = ','.join(p['failed'] + (['palette'] if p['close_palette'] else [])) or 'distinct'
        rows.append(f"{p['a']:<20}{p['b']:<20}" + ''.join(f'{p[key]:>{w}{fmt}}' for key, _, w, fmt in COLUMNS) + f'  {verdict}')
    pairs = result['pairs']
    if pairs:
        rows.append('')
        for key, head, _, _ in COLUMNS:
            v = [p[key] for p in pairs]
            rows.append(f'{head:<10} min {min(v):7.3f}  median {statistics.median(v):7.3f}  max {max(v):7.3f}')
    t = result['thresholds']
    rows.append(f"thresholds: skeleton and tags <= {t['skeleton_max']}, css and blocks <= {t['css_max']}, "
                f"palette close below dE {t['palette_close_delta_e']} (at most {result['close_palette_allowed']} close pairs); "
                "* copy and font are reported, not judged")
    rows.append(f"pairs {len(pairs)}, too alike {len(result['failed'])}, close palette {result['close_palette_pairs']}, "
                f"unparseable {len(result['unparseable'])}")
    for name, why in result['unparseable'].items():
        rows.append(f'  cannot measure {name}: {why}')
    rows.append('RESULT: ' + ('PASS' if result['passed'] else 'FAIL: ' + '; '.join(result['reasons'])))
    return '\n'.join(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('folder', nargs='?')
    ap.add_argument('--library', action='store_true')
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args(argv)
    if bool(a.folder) == a.library:
        ap.error('give a folder, or --library, not both and not neither')
    pages = library() if a.library else load_dir(pathlib.Path(a.folder))
    result = D.score(pages)
    print(json.dumps(result, ensure_ascii=False, indent=1) if a.json else table(result))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    sys.exit(main())
