from datetime import datetime, timedelta, timezone

from omni_prod.owner_costs import _assemble, render_html


NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


def _build(build_id, status, evidence):
    created = NOW - timedelta(days=1)
    return (build_id, status, None, created, None, None, 0, None, None, evidence, True,
            None, None, None, None, None)


def _report(*builds):
    return _assemble(builds, [], [], [], [], [], [], days=14, scope='owner',
                     since=NOW - timedelta(days=14), now=NOW)


def test_only_recorded_boolean_evidence_confirms_a_first_pass():
    report = _report(
        _build('first-pass', 'ready', {'first_pass': True}),
        _build('no-first-pass', 'ready', {'first_pass': False}),
        _build('inconsistent', 'failed', {'first_pass': True}),
        _build('legacy', 'ready', {}),
        _build('invalid', 'ready', {'first_pass': 'true'}),
        _build('cancelled', 'cancelled', {'first_pass': False}),
        _build('active', 'running', {}),
    )

    assert {b['build_id']: b['first_pass'] for b in report['builds']} == {
        'first-pass': True, 'no-first-pass': False, 'inconsistent': False,
        'legacy': None, 'invalid': None, 'cancelled': False, 'active': None,
    }
    assert report['reliability'] == {
        'terminal_builds': 6, 'first_pass_builds': 1, 'first_pass_evidence_missing': 2,
        'confirmed_first_pass_rate': 0.1667, 'final_success_rate': 0.6667,
    }


def test_an_empty_or_active_only_window_has_no_success_rate():
    for report in (_report(), _report(_build('active', 'running', {}))):
        assert report['reliability'] == {
            'terminal_builds': 0, 'first_pass_builds': 0, 'first_pass_evidence_missing': 0,
            'confirmed_first_pass_rate': None, 'final_success_rate': None,
        }


def test_non_object_evidence_is_unknown_without_breaking_the_report():
    report = _report(_build('array', 'ready', [{'first_pass': True}]),
                     _build('scalar', 'failed', True),
                     _build('null', 'cancelled', 'null'),
                     _build('encoded', 'ready', '{"first_pass": true}'))
    assert all(b['first_pass'] is None for b in report['builds'])
    assert report['reliability']['first_pass_evidence_missing'] == 4


def test_owner_page_shows_both_rates_and_missing_evidence():
    page = render_html(_report(_build('one', 'ready', {'first_pass': True}),
                               _build('two', 'ready', {}),
                               _build('three', 'failed', {'first_pass': False})))
    assert 'הצלחה מאומתת בסבב הראשון: 1 מתוך 3 (33.3%)' in page
    assert 'הצלחה סופית: 2 מתוך 3 (66.7%)' in page
    assert 'ללא ראיית סבב ראשון: 1' in page
    assert 'בניות שנוצרו בתקופה והסתיימו, כולל בניות שבוטלו' in page

    empty_page = render_html(_report())
    assert 'אין בניות שהסתיימו מבין הבניות שנוצרו בתקופה' in empty_page
    assert '(0.0%)' not in empty_page
