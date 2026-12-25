"""Warehouse 112 (owner 2026-11-16): CI blindness. Every test file must be run by a CI job; a test file that needs
PostgreSQL must be run by the one job that has it (intake-budget-pg), or be named in tests/pg_not_yet_run.txt with the
reason. Found: tests/test_company_loss_failed_build_pg.py was never run anywhere (#404), and 16 more such files.

A file needs PostgreSQL when its name ends in _pg.py or it reads M4D2_DATABASE_URL. The general job (v24-ci `test`)
runs `python -m pytest -q` with no paths, so it collects every tests/**/test_*.py; this script checks that too.

Browser rule (2026-12-22, #909 review): v24-ci skips every browser test (no Chromium there), so the rule above cannot
see a browser test file or a negative-control spec with a `browser` control that no browser job runs -- the poses tests
and PB1-PB4 ran nowhere for weeks. A test file that is named *_browser.py or mentions
sync_playwright must be named as tests/<file> in a pytest command of a step of some .github/workflows/*.yml; a spec with a
control whose envs holds `browser` must be selected by an argument of scripts/run_negative_controls.py in a step whose
NC_ENV is browser (the runner reads each argument as a file-name prefix). The workflows are read as parsed YAML: an
`echo`, a comment, an `if: false` step or an NC_ENV=pg step is no run (2026-12-23). A known gap goes into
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
GENERAL_RUN = 'python -m pytest -q -p scripts.ci_shard_plugin --ci-shard=${{ matrix.shard }}/5 --junitxml=pytest-report.xml'
SHARDS = [1, 2, 3, 4, 5]   # the value of jobs.tests-shard.strategy.matrix.shard, parsed from the YAML (a comment is not a matrix)


def shard_matrix(workflow_text: str):
    """The parsed matrix of the tests-shard job, or None when the workflow has none (2026-11-28, review of #576: the
    old check looked for a substring, which a comment satisfies while the real matrix lost a shard)."""
    try:
        matrix = yaml.safe_load(workflow_text)['jobs']['tests-shard']['strategy']['matrix']
        if set(matrix) != {'shard'}:   # `exclude` / `include` change the effective set: fail closed, not [1, 2, 3, 4, 5]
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


# a test file needs a browser when it imports playwright (`import playwright`, `from playwright...`), uses sync_playwright, or
# looks for a browser the way the repository's browser tests do (HAVE_BROWSER, OMNI_CHROMIUM, CHROMIUM_PATH, /opt/pw-browsers)
BROWSER_MARK = re.compile(r'^\s*(?:from|import)\s+playwright\b|sync_playwright|\bHAVE_BROWSER\b|OMNI_CHROMIUM|CHROMIUM_PATH|/opt/pw-browsers', re.M)


def needs_browser(path: Path) -> bool:
    text = path.read_text(encoding='utf-8', errors='replace')
    return path.name.endswith('_browser.py') or BROWSER_MARK.search(text) is not None


def spec_needs_browser(path: Path) -> bool:
    """True when one control of the spec runs only where a browser is (`envs` holds "browser"). A spec that does not
    parse counts as needing one: failing closed is cheaper than a control nobody runs."""
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (ValueError, OSError):
        return True
    controls = data if isinstance(data, list) else data.get('controls', []) if isinstance(data, dict) else []
    return any(isinstance(c, dict) and 'browser' in (c.get('envs') or []) for c in controls)


def _segments(run: str):
    """The commands of a step's `run` text: backslash continuations joined, comments cut, split at ; && || and |.
    Each yields (inline_env, words) -- `NC_SCOPE=declared python scripts/x.py a b` gives ({'NC_SCOPE': 'declared'},
    ['python', 'scripts/x.py', 'a', 'b'])."""
    text = re.sub(r'\\\n\s*', ' ', run)
    for line in text.splitlines():
        line = re.sub(r'(^|\s)#.*$', '', line)
        for seg in re.split(r'\s*(?:;|&&|\|\||\|)\s*', line):
            words = seg.split()
            env = {}
            while words and re.fullmatch(r'[A-Za-z_]\w*=\S*', words[0]):
                k, _, v = words.pop(0).partition('=')
                env[k] = v.strip('"\'')
            if words:
                yield env, words


def _is_off(node: dict) -> bool:
    """A job or step with `if: false` (also `${{ false }}`) never runs."""
    return str(node.get('if', '')).strip().lower() in ('false', '${{ false }}', '${{false}}')


_KEYWORDS = ('if', 'then', 'else', 'elif', 'do', 'while', 'until', '!', '{', '(')
_PYTEST_SKIP_VALUE = ('--ignore', '--ignore-glob', '--deselect', '-p', '-c', '--rootdir', '--junitxml', '-k', '-m', '--durations')


def _job_has_chromium(job: dict) -> bool:
    """A job that installs no Chromium (`playwright install`) runs no browser test: they skip there."""
    return any(isinstance(st, dict) and isinstance(st.get('run'), str) and 'playwright install' in st['run']
               for st in job.get('steps') or [])


def _pytest_files(words: list[str]) -> set[str]:
    """tests/<file>.py named in a pytest command; the value of --ignore / --deselect is not a run, and `file.py::Test`
    runs that file's test (the part after :: is cut)."""
    out, skip_next = set(), False
    for w in words:
        if skip_next:
            skip_next = False
            continue
        if w in _PYTEST_SKIP_VALUE:
            skip_next = True
            continue
        m = re.fullmatch(r'(tests/[\w/]+\.py)(?:::\S+)?', w)
        if m:
            out.add(m.group(1))
    return out


def browser_runs(root: Path = ROOT) -> tuple[set[str], set[str]]:
    """What the workflows really run, read from the parsed YAML (#909 follow-up, 2026-12-23: text search counted an echo
    or an NC_ENV=pg step as a run): the set of tests/<file>.py named in a `pytest` command, and the set of spec prefixes
    handed to scripts/run_negative_controls.py by a step whose NC_ENV is browser (step env, job env, workflow env or
    inline), both only in a job that installs Chromium. The runner reads every argument as a file-name PREFIX
    (select_specs), so `click_flow` runs click_flow_port_squatter.json too. Runs nothing: a job or a step that is
    `if: false`, an `echo`, a command after a shell keyword that is an echo (`if x; then echo python ...; fi`), a
    --ignore / --deselect value, and a job without a Chromium install."""
    files, prefixes = set(), set()
    for wf in sorted((root / '.github' / 'workflows').glob('*.yml')):
        try:
            doc = yaml.safe_load(wf.read_text(encoding='utf-8')) or {}
        except yaml.YAMLError:
            continue
        for job in (doc.get('jobs') or {}).values():
            if not isinstance(job, dict) or _is_off(job) or not _job_has_chromium(job):
                continue
            for step in job.get('steps') or []:
                if not isinstance(step, dict) or _is_off(step) or not isinstance(step.get('run'), str):
                    continue
                base = {}
                for scope in (doc.get('env'), job.get('env'), step.get('env')):
                    if isinstance(scope, dict):
                        base.update({str(k): str(v) for k, v in scope.items()})
                for inline, words in _segments(step['run']):
                    while words and words[0] in _KEYWORDS:
                        words = words[1:]
                    if not words or words[0] in ('echo', 'printf', 'true', ':'):
                        continue
                    if 'pytest' in words:
                        files.update(_pytest_files(words))
                    elif any(w.endswith('run_negative_controls.py') for w in words):
                        if {**base, **inline}.get('NC_ENV') == 'browser':
                            i = next(i for i, w in enumerate(words) if w.endswith('run_negative_controls.py'))
                            prefixes.update(w for w in words[i + 1:] if re.fullmatch(r'[\w.-]+', w))
    return files, prefixes


def spec_named(spec_file: str, prefixes: set[str]) -> bool:
    """True when some browser-run argument of run_negative_controls.py is a prefix of the spec's file name (<spec>.json)."""
    return any(spec_file.startswith(prefix) for prefix in prefixes)


def browser_problems(root: Path = ROOT) -> list[str]:
    out = []
    run_files, run_prefixes = browser_runs(root)
    nyr_file = root / 'tests' / 'browser_not_yet_run.txt'
    waived = not_yet(nyr_file.read_text(encoding='utf-8'), nyr_file.name) if nyr_file.exists() else {}
    covered = set()
    for p in sorted((root / 'tests').rglob('test_*.py')):
        rel = str(p.relative_to(root))
        if not needs_browser(p):
            continue
        if rel in run_files:
            covered.add(rel)
        elif rel not in waived:
            out.append(f'{rel} needs a browser but no workflow runs it: add it to a browser job, '
                       f'or to tests/browser_not_yet_run.txt with the reason')
    for p in sorted((root / 'tests' / 'negative_controls').glob('*.json')):
        rel = str(p.relative_to(root))
        if not spec_needs_browser(p):
            continue
        if spec_named(p.name, run_prefixes):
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
        out.append(f'v24-ci tests-shard no longer has the matrix shard: {SHARDS} (every shard of the --ci-shard=I/{len(SHARDS)} run): '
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
