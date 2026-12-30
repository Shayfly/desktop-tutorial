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
    assert result['status'] == 'AMBIGUOUS' and result['total'] == 2 and not result['candidates']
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
    assert V.locate(repo('<p>ייחודי'), pick('p', 'ייחודי'))['status'] == 'NOT_FOUND'
    assert V.locate(repo('<p>טקסט ייחודי נוסף</p>'), pick('p', 'ייחודי'))['status'] == 'NOT_FOUND'


def test_unmarked_live_duplicate_signal_blocks_even_unique_source():
    result = V.locate(repo('<p>ייחודי</p>'), pick('p', 'ייחודי', fallback_ambiguous=True))
    assert result['status'] == 'AMBIGUOUS' and not result['candidates']
