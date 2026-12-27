"""The products every owner check (omni_prod/skill_checks) is measured on for false alarms: real fixtures and products that
other tests of this repository call good. Two are from production (`owner_build_ab78f528`, `butcher bld_83529c13`); no
production repository of an application is stored in this repository, so false alarms on those are not measured here.

Each product is judged under one request in the language of its own page, which excludes sign-in, payments and a map, so
every check that can judge the product does. A product that has a password field is then a true finding, not a false alarm."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'tests' / 'fixtures'
_BLOCK = ('\n--- Approved project brief (binding; fingerprint 0123456789abcdef) ---\n'
          'Sign-in: NONE. Do not add login, sessions, or accounts.\n{prefix}["integration.payment", "integration.maps"]\n')
REQUESTS = {'Hebrew': 'אתר לעסק קטן בלי התחברות', 'Arabic': 'موقع لعيادة صغيرة في المدينة', None: 'A small business site, no login'}


def request_for(repository: dict) -> str:
    from omni_prod.discovery import CUSTOMER_EXCLUSIONS_PREFIX
    from omni_prod.skill_checks import _language_of
    from omni_prod.skill_units import text_nodes
    from omni_prod.skills_runtime import _pages
    text = ' '.join(t for page in _pages(repository, {}).values() for t in text_nodes(page))
    return REQUESTS[_language_of(text)] + _BLOCK.format(prefix=CUSTOMER_EXCLUSIONS_PREFIX)


def _read(path) -> str:
    return (ROOT / path).read_text(encoding='utf-8')


def _folder(path, *suffixes) -> dict:
    return {p.name: p.read_text(encoding='utf-8') for p in sorted((ROOT / path).iterdir()) if p.suffix in suffixes}


def products() -> dict[str, dict]:
    from omni_prod import browser_fixtures as BF
    from tests import test_app_states, test_behavior_acceptance_in_build, test_click_flow, test_consistency_gate
    from tests import test_t8_resource_overlap
    out = {'production/owner_build_ab78f528': {'app.py': _read('tests/fixtures/owner_build_ab78f528/app.py')},
           'production/butcher bld_83529c13': {'index.html': json.loads(
               _read('tests/fixtures/butcher_served_page_2026_11_14.json'))['page']},
           'repair_repro': {'app.py': _read('tests/fixtures/repair_repro/app.py')}}
    for name in ('good_app', 'pages_app', 'bad_app', 'offscreen_app'):
        out['visual/' + name] = {'app.py': _read(f'tests/fixtures/visual/{name}.py')}
    for group in ('webapp_quality', 'rtl_verify', 'distinctness/good'):
        for p in sorted((FIXTURES / group).glob('*.html')):
            out[f'{group}/{p.name}'] = {'index.html': p.read_text(encoding='utf-8')}
    units = ROOT / 'omni_prod' / 'skill_units'
    for p in sorted(units.glob('*/fixtures/**/*')):
        if p.is_file() and p.suffix in ('.html', '.htm', '.py', '.js'):
            out['unit/' + p.relative_to(units).as_posix()] = {p.name: p.read_text(encoding='utf-8')}
    out['browser_fixture good'] = BF.fixture_repository()
    out['browser_fixture persistent'] = BF.fixture_repository(persistent=True)
    out['browser_fixture named'] = BF.fixture_repository(named=True)
    out['browser_fixture BUG'] = BF.fixture_repository(feedback_bug=True)
    out['view_fixture'] = BF.view_fixture_repository(port=8000)
    for name in BF.HEALTHY_SITES:
        out['healthy/' + name] = BF.healthy_site_repository(name, port=8000)
    out['app_states good'] = test_app_states.app()
    out['consistency good'] = test_consistency_gate.repo()
    out['t8 bookings'] = {'app.py': test_t8_resource_overlap.APP}
    out['behaviour app'] = test_behavior_acceptance_in_build.repository(False)
    for name in ('GOOD', 'LONG', 'DELAYED', 'TICKER', 'CAROUSEL', 'LINKS', 'MISC'):
        out['click_flow ' + name] = getattr(test_click_flow, name)
    out['ui_visual_edit'] = {p: _read('tools/ui_visual_edit/fixture/' + p)
                             for p in ('app.py', 'templates/index.html', 'templates/edit.html')}
    out['148AI console'] = _folder('omni_prod/assets', '.html', '.js')
    out['148AI ui'] = _folder('ui', '.html', '.js')
    return out


def measure(mode: str = 'repair') -> dict[str, dict]:
    """{check: {'judged': n, 'not_judged': n, 'crashed': [...], 'findings': {product: [file]}}} over every product."""
    from omni_prod import skill_checks
    from omni_prod.skills_runtime import WEB_SKILLS
    out: dict[str, dict] = {}
    for product, repository in products().items():
        context = {'request': request_for(repository), 'skill_checks': mode}
        for skill in WEB_SKILLS:
            findings, records = skill_checks.run(skill, repository, context)
            for r in records:
                row = out.setdefault(r['probe'], {'judged': 0, 'not_judged': 0, 'crashed': [], 'findings': {}})
                if r['status'] == skill_checks.NOT_RUN:
                    row['crashed'].append(f"{product}: {r['reason']}")
                elif r['status'] == skill_checks.NOT_JUDGED:
                    row['not_judged'] += 1
                else:
                    row['judged'] += 1
                    if r['findings']:
                        row['findings'][product] = [f.file for f in findings if f.probe == r['probe']]
    return out


if __name__ == '__main__':
    print(json.dumps({'products': len(products()), 'checks': measure()}, ensure_ascii=False, indent=1))
