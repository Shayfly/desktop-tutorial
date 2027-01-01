"""Regression: free-page children without their own marker remain editable."""
import pytest

from omni_prod import visual_edit as V


def repo(body):
    return {'.omni/project.json': '{"site_route":"full_page/1"}',
            'public/index.html': '<html><body><section data-148-part="menu">' + body + '</section></body></html>'}


def pick(tag, text='', **extra):
    return {'tag': tag, 'text': text, 'page': '/', 'marker_path': [], **extra}


def test_unmarked_heading_and_paragraph_are_selectable():
    r = repo('<h2>תפריט</h2><p>הבצק מוכן בבוקר</p>')
    for tag, text in [('h2', 'תפריט'), ('p', 'הבצק מוכן בבוקר')]:
        result = V.locate(r, pick(tag, text))
        assert result['status'] == 'UNIQUE'
        c = V.choose(result, None)
        assert r[c['file']].splitlines()[c['line'] - 1][c['column'] - 1:].startswith('<' + tag + '>')
        assert not c.get('component_id')  # no invented stable identity


def test_unmarked_attribute_anchors_work_without_text():
    r = repo('<img src="waffle.webp" alt="וופל"><input name="phone" placeholder="טלפון">')
    for tag, attrs in [('img', {'src': 'waffle.webp', 'alt': 'וופל'}),
                       ('input', {'name': 'phone', 'placeholder': 'טלפון'})]:
        assert V.locate(r, pick(tag, attrs=attrs))['status'] == 'UNIQUE'


@pytest.mark.parametrize('gap', ['', '\n'])
def test_duplicate_unmarked_anchors_are_blocked_even_on_same_line(gap):
    r = repo('<button class="btn">בחר</button>' + gap + '<button class="btn">בחר</button>')
    result = V.locate(r, pick('button', 'בחר', classes=['btn']))
    assert result['status'] == 'AMBIGUOUS' and result['total'] == 2
    with pytest.raises(V.SelectionInvalid):
        V.choose(result, None)
    if gap:
        assert [c['line'] for c in result['candidates']] == [1, 2]
        assert V.choose(result, {'file': 'public/index.html', 'line': 2})['line'] == 2
    else:
        assert not result['candidates']
        with pytest.raises(V.SelectionInvalid):
            V.choose(result, {'file': 'public/index.html', 'line': 1})


def test_distinct_unmarked_elements_on_same_line_have_exact_columns():
    r = repo('<p>ראשון</p><p>שני</p>')
    a = V.choose(V.locate(r, pick('p', 'ראשון')), None)
    b = V.choose(V.locate(r, pick('p', 'שני')), None)
    assert a['line'] == b['line'] and a['column'] != b['column']
    prompt = V.compose_followup('שנה טקסט', target=b, selection=V.clean_selection(pick('p', 'שני')))
    assert f'source column: {b["column"]}' in prompt


def test_unmarked_lookup_is_page_scoped_and_refuses_marked_or_missing_targets():
    r = repo('<p>ייחודי</p><span data-148-field="price">48</span>')
    r['public/legal.html'] = r['public/index.html']
    assert V.choose(V.locate(r, pick('p', 'ייחודי')), None)['file'] == 'public/index.html'
    assert V.locate(r, pick('p', 'ייחודי', page='/unknown.html'))['status'] == 'NOT_FOUND'
    assert V.locate(r, pick('span', '48'))['status'] == 'NOT_FOUND'
    assert V.locate(r, pick('p', 'ייחודי', marker_path=[{'tag': 'p', 'attrs': {'data-148-field': 'missing'}}]))['status'] == 'NOT_FOUND'
    assert V.locate(r, pick('p', 'ייחודי', marker_path=None))['status'] == 'AMBIGUOUS'


def test_malformed_source_and_partial_text_do_not_guess():
    assert V.locate(repo('<p>ייחודי</article>'), pick('p', 'ייחודי'))['status'] == 'NOT_FOUND'
    assert V.locate(repo('<p>טקסט ייחודי נוסף</p>'), pick('p', 'ייחודי'))['status'] == 'NOT_FOUND'


def test_unmarked_live_duplicate_signal_blocks_even_unique_source():
    result = V.locate(repo('<p>ייחודי</p>'), pick('p', 'ייחודי', fallback_ambiguous=True))
    assert result['status'] == 'AMBIGUOUS' and not result['candidates']


def test_legacy_unique_text_on_shared_line_recovers_exact_element():
    # Same unchanged fixture as test_a_clicked_text_is_one_place_in_the_source.
    from pathlib import Path
    page = (Path(__file__).parent / 'fixtures/site_full_page/page.html').read_text(encoding='utf-8')
    r = {'public/index.html': page}
    text = 'הטרדה במקום העבודה'
    result = V.locate(r, {'tag': 'li', 'text': text, 'classes': [], 'attrs': {}})
    assert result['status'] == 'UNIQUE' and result['total'] == 1
    c = V.choose(result, None)
    assert not c.get('component_id')
    assert page.splitlines()[c['line'] - 1][c['column'] - 1:].startswith('<li>' + text + '</li>')
    # Other items on the same line are distinct targets, not the same location.
    first = V.choose(V.locate(r, {'tag': 'li', 'text': 'פיטורים שלא כדין'}), None)
    assert first['line'] == c['line'] and first['column'] != c['column']


def test_legacy_text_recovery_refuses_uncertain_source():
    selection = {'tag': 'li', 'text': 'Target'}
    for path, body in (
        ('public/index.html', '<ul><li>Target</li><li>Target</li></ul>'),
        ('public/index.html', '<ul><li>Target extra</li><li>Other</li></ul>'),
        ('public/index.html', '<ul><li>Target</li><li>Other</li>'),
        ('public/index.html', '<ul><li data-148-item="one">Target</li><li>Other</li></ul>'),
        ('src/list.jsx', "<ul><li>{'Target'}</li><li>{label}</li></ul>"),
    ):
        result = V.locate({path: body}, selection)
        assert result['status'] == 'AMBIGUOUS' and not result['candidates']
    clean = {'public/index.html': '<ul><li>Target</li><li>Other</li></ul>'}
    result = V.locate(clean, dict(selection, fallback_ambiguous=True))
    assert result['status'] == 'AMBIGUOUS' and not result['candidates']
