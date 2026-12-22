"""Warehouse 112 (owner 2026-11-16): CI blindness. Every test file must be run by a CI job; a test file that needs
PostgreSQL must be run by the one job that has it (intake-budget-pg), or be named in tests/pg_not_yet_run.txt with the
reason. Found: tests/test_company_loss_failed_build_pg.py was never run anywhere (#404), and 16 more such files.

A file needs PostgreSQL when its name ends in _pg.py or it reads M4D2_DATABASE_URL. The general job (v24-ci `test`)
runs `python -m pytest -q` with no paths, so it collects every tests/**/test_*.py; this script checks that too.

Browser rule (2026-12-22, #909 review): v24-ci skips every browser test (no Chromium there), so the rule above cannot
see a browser test file or a negative-control spec with a `browser` control that no browser job runs -- the poses tests
and PB1-PB4 ran nowhere for weeks. A test file that is named *_browser.py or mentions
sync_playwright must be named as tests/<file> in some .github/workflows/*.yml; a spec with a control whose envs holds
`browser` must be named (as <spec> or <spec>.json, whole word) in some workflow. A known gap goes into
tests/browser_not_yet_run.txt with the reason, in the format of tests/pg_not_yet_run.txt.

  python scripts/ci_test_coverage.py        # exit 1 and one ::error per uncovered file
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
PG_JOB = ROOT / '.github' / 'workflows' / 'intake-budget-pg.yml'
GENERAL_JOB = ROOT / '.github' / 'workflows' / 'v24-ci.yml'
NOT_YET = ROOT / 'tests' / 'pg_not_yet_run.txt'
GENERAL_RUN = 'python -m pytest -q -p scripts.ci_shard_plugin --ci-shard=${{ matrix.shard }}/4 --junitxml=pytest-report.xml'
SHARDS = [1, 2, 3, 4]   # the value of jobs.tests-shard.strategy.matrix.shard, parsed from the YAML (a comment is not a matrix)


def shard_matrix(workflow_text: str):
    """The parsed matrix of the tests-shard job, or None when the workflow has none (2026-11-28, review of #576: the
    old check looked for a substring, which a comment satisfies while the real matrix lost a shard)."""
    try:
        matrix = yaml.safe_load(workflow_text)['jobs']['tests-shard']['strategy']['matrix']
        if set(matrix) != {'shard'}:   # `exclude` / `include` change the effective set: fail closed, not [1, 2, 3, 4]
            return None
        return matrix['shard']
    except (KeyError, TypeError, yaml.YAMLError):
        return None


def needs_pg(path: Path) -> bool:
    return path.name.endswith('_pg.py') or 'M4D2_DATABASE_URL' in path.read_text(encoding='utf-8', errors='replace')


def pg_listed(job_text: str) -> set[str]:
    return {m.split('::')[0] for m in re.findall(r'tests/[\w/]+\.py(?:::[\w:\[\]-]+)?', job_text)}


def not_yet(text: str, name: str = NOT_YET.name) -> dict[str, str]:
    """`path # reason` lines of a not-yet-run list (pg and browser); an entry without a reason raises."""
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        path, _, reason = line.partition('#')
        if not reason.strip():
            raise ValueError(f'{name}: {path.strip()} has no reason')
        out[path.strip()] = reason.strip()
    return out


def needs_browser(path: Path) -> bool:
    text = path.read_text(encoding='utf-8', errors='replace')
    return path.name.endswith('_browser.py') or 'sync_playwright' in text


def spec_needs_browser(path: Path) -> bool:
    """True when one control of the spec runs only where a browser is (`envs` holds "browser"). A spec that does not
    parse counts as needing one: failing closed is cheaper than a control nobody runs."""
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (ValueError, OSError):
        return True
    controls = data if isinstance(data, list) else data.get('controls', []) if isinstance(data, dict) else []
    return any(isinstance(c, dict) and 'browser' in (c.get('envs') or []) for c in controls)


def spec_named(spec: str, text: str) -> bool:
    return re.search(r'(?<![\w])' + re.escape(spec) + r'(?:\.json)?(?![\w])', text) is not None


def browser_problems(root: Path = ROOT) -> list[str]:
    out = []
    wf_dir = root / '.github' / 'workflows'
    text = '\n'.join(
        '\n'.join(l for l in p.read_text(encoding='utf-8').splitlines() if not l.lstrip().startswith('#'))
        for p in sorted(wf_dir.glob('*.yml')))
    nyr_file = root / 'tests' / 'browser_not_yet_run.txt'
    waived = not_yet(nyr_file.read_text(encoding='utf-8'), nyr_file.name) if nyr_file.exists() else {}
    covered = set()
    for p in sorted((root / 'tests').rglob('test_*.py')):
        rel = str(p.relative_to(root))
        if not needs_browser(p):
            continue
        if re.search(r'(?<![\w/])' + re.escape(rel) + r'(?![\w])', text):
            covered.add(rel)
        elif rel not in waived:
            out.append(f'{rel} needs a browser but no workflow runs it: add it to a browser job, '
                       f'or to tests/browser_not_yet_run.txt with the reason')
    for p in sorted((root / 'tests' / 'negative_controls').glob('*.json')):
        rel = str(p.relative_to(root))
        if not spec_needs_browser(p):
            continue
        if spec_named(p.stem, text):
            covered.add(rel)
        elif rel not in waived:
            out.append(f'{rel} has a browser control but no workflow runs the spec: add it to a browser job, '
                       f'or to tests/browser_not_yet_run.txt with the reason')
    for f in waived:
        if f in covered:
            out.append(f'{f} is run by a workflow and listed as not yet run: remove it from tests/browser_not_yet_run.txt')
        elif not (root / f).exists():
            out.append(f'tests/browser_not_yet_run.txt names {f}, which does not exist')
    return out


def problems(root: Path = ROOT) -> list[str]:
    out = []
    general = (root / '.github' / 'workflows' / 'v24-ci.yml').read_text(encoding='utf-8')
    if GENERAL_RUN not in general:
        out.append(f'v24-ci no longer runs "{GENERAL_RUN}" (all tests, no paths): the general coverage is unknown')
    if shard_matrix(general) != SHARDS:
        out.append(f'v24-ci tests-shard no longer has the matrix shard: {SHARDS} (every shard of the --ci-shard=I/4 run): '
                   f'a shard that does not run leaves its test files unrun')
    listed = pg_listed((root / '.github' / 'workflows' / 'intake-budget-pg.yml').read_text(encoding='utf-8'))
    nyr_file = root / 'tests' / 'pg_not_yet_run.txt'
    waived = not_yet(nyr_file.read_text(encoding='utf-8')) if nyr_file.exists() else {}
    files = sorted(str(p.relative_to(root)) for p in (root / 'tests').rglob('test_*.py'))
    for f in files:
        if needs_pg(root / f) and f not in listed and f not in waived:
            out.append(f'{f} needs PostgreSQL but no job runs it: add it to intake-budget-pg.yml, '
                       f'or to tests/pg_not_yet_run.txt with the reason')
    for f in listed:
        if not (root / f).exists():
            out.append(f'intake-budget-pg.yml lists {f}, which does not exist')
    for f in waived:
        if f in listed:
            out.append(f'{f} is both run by intake-budget-pg and listed as not yet run: remove it from the list')
        if not (root / f).exists():
            out.append(f'tests/pg_not_yet_run.txt names {f}, which does not exist')
    return out + browser_problems(root)


def main() -> int:
    found = problems()
    for p in found:
        print(f'::error title=CI test coverage::{p}')
    print(f'::notice title=CI test coverage::{"FAIL" if found else "PASS"} ({len(found)} problem(s))')
    return 1 if found else 0


if __name__ == '__main__':
    sys.exit(main())
