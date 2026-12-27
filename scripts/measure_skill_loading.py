"""Measure the instruction text each build prompt carries, before and after skill selection (omni_prod/skill_selection).

Characters are MEASURED from the real prompt constants and the real selection; tokens are an ESTIMATE (characters / 4,
the usual rule for English text; no tokenizer is installed here), so read the token columns as "estimate".
  python scripts/measure_skill_loading.py            # a table
  python scripts/measure_skill_loading.py --json     # the same, as JSON
"""
from __future__ import annotations

import json
import logging
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from omni_prod import autonomous_agents as AA                    # noqa: E402
from omni_prod import skill_selection as SS                      # noqa: E402

PROMPTS = {'architect': (AA._ARCHITECT_BASE, AA._ARCHITECT_SYSTEM), 'generator': (AA._GENERATOR_BASE, AA._GENERATOR_SYSTEM),
           'repair': (AA._REPAIR_BASE, AA._REPAIR_SYSTEM)}


def measure() -> list[dict]:
    logging.disable(logging.CRITICAL)      # the unknown-kind warning is for real builds, not for this table
    rows = []
    for kind in SS.KINDS:
        for role, (base, whole) in PROMPTS.items():
            ctx = SS.SkillContext(kind=kind)
            after = ctx.system(role, base, whole)
            rows.append({'kind': kind, 'role': role, 'before_chars': len(whole), 'after_chars': len(after),
                         'saved_chars': len(whole) - len(after), 'before_tokens_est': len(whole) // 4,
                         'after_tokens_est': len(after) // 4, 'skipped': [k for k, _ in SS.select(role, kind).skipped]})
    return rows


def main(argv: list[str]) -> int:
    rows = measure()
    if '--json' in argv:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return 0
    print(f"{'kind':13} {'role':10} {'before':>7} {'after':>7} {'saved':>6} {'saved%':>6}  tokens(est) before->after  skipped")
    for r in rows:
        pct = 100 * r['saved_chars'] / r['before_chars']
        print(f"{r['kind']:13} {r['role']:10} {r['before_chars']:7} {r['after_chars']:7} {r['saved_chars']:6} {pct:5.1f}%  "
              f"{r['before_tokens_est']:6} -> {r['after_tokens_est']:6}  {','.join(s.removeprefix('skill.') for s in r['skipped']) or '-'}")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
