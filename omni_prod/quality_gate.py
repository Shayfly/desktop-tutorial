from __future__ import annotations
from dataclasses import dataclass, asdict
import json
import re
from .product_spec import ProductSpec
from .project_manifest import ProjectManifest

_SECRET_RE = re.compile(r'(?i)(api[_-]?key|secret|token|password)\s*[:=]\s*["\'][^"\']{8,}["\']')

@dataclass(frozen=True)
class QualityDimension:
    name: str
    score: int
    weight: int
    notes: tuple[str, ...] = ()

@dataclass(frozen=True)
class QualityAssessment:
    score: int
    passed: bool
    minimum_score: int
    dimensions: tuple[QualityDimension, ...]
    blockers: tuple[str, ...]

    def to_dict(self) -> dict:
        return {
            'score': self.score,
            'passed': self.passed,
            'minimum_score': self.minimum_score,
            'dimensions': [asdict(x) for x in self.dimensions],
            'blockers': list(self.blockers),
        }


def _clamp(value: int) -> int:
    return max(0, min(100, int(value)))


TEST_PASSWORD_MAX = 16      # a quoted value in a TEST file is a throwaway sign-in password only when it is shorter than this
_SECRET_VALUE = re.compile(r"""[:=]\s*["']([^"']*)["']$""")


def _secret_hits(repository: dict[str, str], is_test) -> list[tuple[str, int]]:
    """(path, line) of every possible hard-coded secret, in the repository's order.

    2026-12-17 (audit of prompt against gate): the rule matched any quoted value of 8+ characters after password/token/
    secret/api_key in EVERY file, a sign-in test's `login(password="Passw0rd!x")` included, named no file, and the repairer
    may not edit a test (test_edit_guard), so the build could not leave the blocker. In a TEST file a match is waived only
    when BOTH hold: the quoted value is shorter than TEST_PASSWORD_MAX (16) characters -- the rule the generator's
    guidance states -- and secret_scan.scan_text (the G6 gate) does not flag the same line. secret_scan alone is not enough:
    its assignment pattern needs a word boundary before the name, so DB_PASSWORD="<long value>" or GOOGLE_API_KEY="AIza..."
    is not flagged by it, and the long value stays a blocker here as it was. Application code and config keep the old rule
    exactly."""
    from .secret_scan import scan_text
    out: list[tuple[str, int]] = []
    for path, content in repository.items():
        flagged = {f.line for f in scan_text(content, path=path)} if is_test(path) else None
        for m in _SECRET_RE.finditer(content):
            line = content.count('\n', 0, m.start()) + 1
            if flagged is not None:
                value = _SECRET_VALUE.search(m.group(0))
                if value is not None and len(value.group(1)) < TEST_PASSWORD_MAX and line not in flagged:
                    continue
            out.append((path, line))
    return out


def assess_repository(*, spec: ProductSpec, repository: dict[str, str], minimum_score: int = 80) -> QualityAssessment:
    if not 0 <= minimum_score <= 100:
        raise ValueError('minimum_score must be 0..100')
    blockers: list[str] = []
    dimensions: list[QualityDimension] = []

    # Functional traceability.
    try:
        manifest = ProjectManifest.from_repository(repository)
        referenced = {aid for check in manifest.verify for aid in check.acceptance_ids}
        required = {a.id for a in spec.acceptance}
        coverage = 100 if not required else int(100 * len(required & referenced) / len(required))
        notes = [] if coverage == 100 else [f'acceptance traceability {coverage}%']
        dimensions.append(QualityDimension('functional_traceability', coverage, 30, tuple(notes)))
        if coverage < 100:
            blockers.append('not all acceptance criteria are verified')
    except Exception as exc:
        dimensions.append(QualityDimension('functional_traceability', 0, 30, (str(exc),)))
        blockers.append('invalid or missing .omni/project.json')

    paths = set(repository)
    body = '\n'.join(repository.values())

    # Automated tests / maintainability.
    def _is_test(p: str) -> bool:
        name = p.rsplit('/', 1)[-1]
        return (p.startswith(('tests/', 'test/')) or '/tests/' in p or '/__tests__/' in p or p.startswith('__tests__/')
                or (name.startswith('test_') and name.endswith('.py'))
                or name.endswith(('_test.py', '.test.js', '.spec.js', '.test.ts', '.spec.ts', '.test.tsx', '.spec.tsx')))
    test_files = [p for p in paths if _is_test(p)]
    readme = any(p.lower().startswith('readme') for p in paths)
    config = any(p in paths for p in ('package.json','pyproject.toml','requirements.txt','Cargo.toml','go.mod'))
    maint = 40 + (25 if test_files else 0) + (15 if readme else 0) + (20 if config else 0)
    dimensions.append(QualityDimension('maintainability', _clamp(maint), 15,
        tuple(x for x, ok in [('missing automated tests', bool(test_files)),('missing README', readme),('missing dependency manifest', config)] if not ok)))

    # Security hygiene.
    secret_where = _secret_hits(repository, _is_test)
    secret_hits = len({path for path, _ in secret_where})
    unsafe_eval = bool(re.search(r'\b(eval|exec)\s*\(', body))
    security = 100 - secret_hits * 50 - (30 if unsafe_eval else 0)
    sec_notes = []
    if secret_hits:
        sec_notes.append(f'{secret_hits} possible hard-coded secret(s)')
        blockers.append('possible hard-coded secret in ' + ', '.join(f'{p}:{n}' for p, n in secret_where[:3])
                        + (' ...' if len(secret_where) > 3 else ''))
    if unsafe_eval:
        sec_notes.append('dynamic eval/exec detected')
    dimensions.append(QualityDimension('security_hygiene', _clamp(security), 20, tuple(sec_notes)))

    # Accessibility / responsive UI evidence. Non-UI projects are not punished as hard.
    ui_files = [p for p in paths if p.endswith(('.html','.tsx','.jsx','.vue','.svelte','.css'))]
    if ui_files:
        lower = body.lower()
        accessibility = 40
        accessibility += 20 if ('aria-' in lower or '<label' in lower) else 0
        accessibility += 20 if ('viewport' in lower or '@media' in lower or 'responsive' in lower) else 0
        accessibility += 20 if ('lang=' in lower or 'locale' in lower or 'i18n' in lower) else 0
    else:
        accessibility = 85
    dimensions.append(QualityDimension('ux_accessibility', _clamp(accessibility), 15))

    # Internationalization readiness.
    international = 30
    international += 25 if any('i18n' in p.lower() or 'locale' in p.lower() for p in paths) else 0
    international += 20 if any('rtl' in c.lower() for c in repository.values()) else 0
    international += 25 if any('en' in p.lower() and ('locale' in p.lower() or 'i18n' in p.lower()) for p in paths) else 0
    dimensions.append(QualityDimension('internationalization', _clamp(international), 10))

    # Delivery evidence.
    deploy = 40
    deploy += 20 if any(p.startswith('.github/workflows/') for p in paths) else 0
    deploy += 20 if any(p.lower().startswith('dockerfile') or p.endswith('docker-compose.yml') for p in paths) else 0
    deploy += 20 if '.omni/project.json' in paths else 0
    dimensions.append(QualityDimension('delivery_readiness', _clamp(deploy), 10))

    weighted = sum(d.score * d.weight for d in dimensions)
    total_weight = sum(d.weight for d in dimensions)
    score = int(round(weighted / total_weight)) if total_weight else 0
    passed = score >= minimum_score and not blockers
    return QualityAssessment(score, passed, minimum_score, tuple(dimensions), tuple(blockers))


QUALITY_FAILURE_ID = 'QUALITY'

# What each dimension rewards, phrased as a concrete instruction for the
# repair agent (the scoring above is the source of truth).
_DIMENSION_GUIDANCE = {
    'functional_traceability': 'list every acceptance id of the spec in the acceptance_ids of a verify entry in .omni/project.json',
    'maintainability': 'add automated tests under tests/, a README.md with setup and usage, and a dependency manifest '
                       '(an empty requirements.txt for standard-library-only Python -- never list pytest or any package in it, the '
                       'dependency policy refuses that; test packages go only in requirements-test.txt -- or package.json)',
    'security_hygiene': 'remove hard-coded secrets (the file and line are in the blocker; read the value from os.environ, and in a '
                        'test use a throwaway password under 16 characters) and eval/exec',
    'ux_accessibility': 'use <label>/aria-* on controls, a viewport meta tag or responsive CSS, and a lang attribute',
    'internationalization': 'add a locales/ (or i18n/) directory with en and he message files and RTL support (dir="rtl")',
    'delivery_readiness': 'add a Dockerfile and a CI workflow under .github/workflows/',
}


def quality_failures(assessment: QualityAssessment) -> tuple:
    """Failed quality as repairable failures (one per weak dimension).

    Golden E2E #1 (2026-10-07): a build passed every acceptance check and was
    then rejected at quality 78/80 (no README, no dependency manifest, tests
    not recognised) with zero repair rounds, because only verification
    failures were ever sent to repair."""
    from .autonomous_core import AcceptanceFailure
    out = []
    for blocker in assessment.blockers:
        out.append(AcceptanceFailure(QUALITY_FAILURE_ID, f'quality blocker: {blocker}',
                                     f'Quality score {assessment.score} must reach {assessment.minimum_score}.'))
    for d in assessment.dimensions:
        if d.score >= 80:
            continue
        missing = '; '.join(d.notes) if d.notes else 'below target'
        out.append(AcceptanceFailure(
            QUALITY_FAILURE_ID, f'quality {d.name} {d.score}/100: {missing}',
            f'Overall quality {assessment.score} must reach {assessment.minimum_score}. To raise {d.name}: '
            f'{_DIMENSION_GUIDANCE.get(d.name, "improve this dimension")}. Keep every acceptance check passing.'))
    return tuple(out)


class QualityAwareExecutor:
    """A verification pass that also meets the quality bar the release gate
    applies, so quality shortfalls go through the same repair loop."""

    def __init__(self, inner, *, quality_fn=None, minimum_score: int = 80):
        self._inner = inner
        self._quality_fn = quality_fn or assess_repository
        self._minimum = minimum_score

    def __getattr__(self, item):
        return getattr(self._inner, item)

    def execute(self, *, repository, spec):
        report = self._inner.execute(repository=repository, spec=spec)
        if not report.passed:
            return report
        assessment = self._quality_fn(spec=spec, repository=repository, minimum_score=self._minimum)
        if assessment.passed:
            return report
        from .autonomous_core import ExecutionReport
        return ExecutionReport(False, quality_failures(assessment), report.build_log)
