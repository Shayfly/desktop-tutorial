"""Merge the junit reports of the pytest shards into one (2026-11-28). The regression guardian, the international gate
and the published summary read ONE report; the shards each write their own. Fails loudly (exit 1) when a report is
missing, unreadable or empty, or when fewer than the expected number of reports is found.

  python scripts/merge_junit.py OUT.xml --expect 4 REPORT.xml [REPORT.xml ...]
"""
from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def merge(paths: list[str], expect: int) -> ET.Element:
    if len(paths) != expect:
        raise SystemExit(f'::error title=merge_junit::expected {expect} shard reports, found {len(paths)}: {paths}')
    out = ET.Element('testsuites')
    for p in paths:
        try:
            root = ET.parse(p).getroot()
        except (OSError, ET.ParseError) as exc:
            raise SystemExit(f'::error title=merge_junit::{p}: unreadable ({exc})')
        suites = [root] if root.tag == 'testsuite' else list(root.iter('testsuite'))
        if not suites or sum(int(s.get('tests', 0)) for s in suites) == 0:
            raise SystemExit(f'::error title=merge_junit::{p}: an empty report is not a pass')
        out.extend(suites)
    return out


def main(argv: list[str]) -> int:
    if len(argv) < 5 or argv[2] != '--expect':
        raise SystemExit(__doc__)
    merged = merge(argv[4:], int(argv[3]))
    ET.ElementTree(merged).write(argv[1], encoding='utf-8', xml_declaration=True)
    print(f'merged {len(argv) - 4} reports into {argv[1]}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
