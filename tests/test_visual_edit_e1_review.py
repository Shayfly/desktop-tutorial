"""Regression coverage from the second review of visual editing E1."""
import pytest

from omni_prod import visual_edit as V

from tests.test_visual_edit_e1_unmarked import pick, repo


@pytest.mark.parametrize(('source', 'selection'), [
    ('<h2 class="reveal">On the water</h2>', pick('h2', 'On the water', classes=['reveal', 'in'])),
    ('<h2>On the<br><em>water</em></h2>', pick('h2', 'On the water')),
    ('<h2>On the water</h2>', pick('h2', 'ON THE WATER', text_transform='uppercase')),
    ('<h2>On the water</h2>', pick('h2', 'ON THE WATER')),
    ('<p>' + 'a' * 159 + '&nbsp;more</p>', pick('p', 'a' * 159 + '\u00a0')),
    ('<ul><li>First<li>Second</ul>', pick('li', 'Second')),
    ('<p>First<p>Second', pick('p', 'Second')),
], ids=['live-class', 'line-break', 'uppercase', 'uppercase-older-client', 'space-at-limit', 'optional-li', 'optional-p'])
def test_browser_text_and_optional_html_end_tags(source, selection):
    located = V.locate(repo(source), selection)
    candidate = V.choose(located, None)
    assert candidate['snippet'].startswith('<' + selection['tag'])
    if selection['text'] == 'Second':
        column = candidate['column'] - 1
        assert repo(source)[candidate['file']][column:].startswith(f'<{selection["tag"]}>Second')


@pytest.mark.parametrize(('file', 'source', 'selection', 'opening'), [
    ('public/index.html', '<button id="other">Other</button><button id="save">Save</button>',
     {'tag': 'button', 'id': 'save'}, '<button id="save">'),
    ('public/index.html', '<input name="email"><input name="phone">',
     {'tag': 'input', 'attrs': {'name': 'phone'}}, '<input name="phone">'),
    ('src/form.jsx', 'const Form = () => <><input name="email"/><input name={"phone"}/></>;',
     {'tag': 'input', 'attrs': {'name': 'phone'}}, '<input name={"phone"}/>'),
    ('src/form.tsx', 'const Form = () => <><button>Other</button><button>Save</button></>;',
     {'tag': 'button', 'text': 'Save'}, '<button>'),
    ('public/index.html', '<a href="/other">Other</a><a href="mailto:a@example.test">a@example.test</a>',
     {'tag': 'a', 'text': 'a@example.test', 'attrs': {'href': 'mailto:a@example.test'}}, '<a href="mailto:'),
], ids=['html-id', 'html-name', 'jsx-name', 'tsx-text', 'mailto'])
def test_shared_line_is_resolved_after_narrowing(file, source, selection, opening):
    candidate = V.choose(V.locate({file: source}, selection), None)
    assert source[candidate['column'] - 1:].startswith(opening)
    assert candidate['column'] > 1
    if selection.get('text') == 'Save':
        assert source[candidate['column'] - 1:].startswith('<button>Save</button>')


def test_collision_in_discarded_file_does_not_block_unique_target():
    source = {
        'public/other.html': '<button name="action">Other</button><button name="action">Again</button>',
        'public/index.html': '<button name="action">Save</button>',
    }
    result = V.locate(source, {'tag': 'button', 'text': 'Save', 'attrs': {'name': 'action'}})
    assert V.choose(result, None)['file'] == 'public/index.html'


def price_selection(**extra):
    return pick('span', **{'text': '96 ₪', 'marker_path': [
        {'tag': 'section', 'attrs': {'data-148-part': 'menu'}},
        {'tag': 'li', 'attrs': {'data-148-item': 'dish'}},
        {'tag': 'span', 'attrs': {'data-148-field': 'price'}},
    ], **extra})


def dish(price, attr=''):
    return f'<li data-148-item="dish"><span data-148-field="price"{attr}>{price}</span></li>'


def test_repeatable_marker_uses_source_anchors_without_inventing_identity():
    source = repo('<ul>' + dish('128 ₪', ' title="Lunch"') + dish('96 ₪', ' title="Dinner"') + '</ul>')
    for selection in (price_selection(marker_peers=2), price_selection(text='', attrs={'title': 'Dinner'})):
        result = V.locate(source, selection)
        candidate = V.choose(result, None)
        assert not candidate.get('component_id')
        assert source[candidate['file']][candidate['column'] - 1:].startswith(
            '<span data-148-field="price" title="Dinner">96 ₪')
    duplicate = V.locate(source, price_selection(marker_peers=3))
    assert duplicate['status'] == 'AMBIGUOUS' and not duplicate['candidates']


def test_repeated_markers_offer_the_distinct_source_lines_for_explicit_choice():
    source = repo('<ul>\n' + dish('96 ₪') + '\n' + dish('96 ₪') + '\n</ul>')
    result = V.locate(source, price_selection(marker_peers=2, fallback_matches=2))
    assert result['status'] == 'AMBIGUOUS' and result['total'] == 2
    assert [c['line'] for c in result['candidates']] == [2, 3]
    with pytest.raises(V.SelectionInvalid):
        V.choose(result, None)
    assert V.choose(result, {'file': 'public/index.html', 'line': 3})['line'] == 3


def test_legacy_browser_duplicates_preserve_candidates_on_separate_lines():
    source = {'public/index.html': '<button>Save</button>\n<button>Save</button>'}
    selected = pick('button', 'Save', fallback_ambiguous=True, fallback_matches=2)
    result = V.locate(source, selected)
    assert result['status'] == 'AMBIGUOUS'
    assert [c['line'] for c in result['candidates']] == [1, 2]
    cloned = V.locate({'public/index.html': '<button>Save</button>'}, selected)
    assert cloned['status'] == 'AMBIGUOUS' and not cloned['candidates']


@pytest.mark.parametrize('manifest', [None, '{"site_route": "another/1"}'])
def test_existing_static_page_is_scoped_with_no_known_manifest_route(manifest):
    source = repo('<ul>' + dish('96 ₪') + '</ul>')
    source['public/menu.html'] = source['public/index.html']
    if manifest is None:
        del source['.omni/project.json']
    else:
        source['.omni/project.json'] = manifest
    result = V.locate(source, price_selection(page='/menu.html'))
    candidate = V.choose(result, None)
    assert candidate['file'] == 'public/menu.html' and candidate['component_id'].startswith('ve1:')


BUTTON_TEMPLATE = '''const rows = ['first', 'second'];
document.getElementById('app').innerHTML = rows.map(row =>
    `<div><button class="save">Save</button></div>`).join('');
'''
APP_SHELL = '<div id="app"></div>'
CLASS_PEERS = ('<div class="dot on" data-148-item="dot"></div>\n'
               '<div class="dot" data-148-item="dot"></div>')
MIXED_LOCATIONS = '<button>Save</button><button>Save</button>\n<button>Save</button>'
JSX_PEERS = ('const Copies = () => [1, 2].map(() => <button>Save</button>);\n'
             'const Single = () => <button>Save</button>;')


def browser_review_cases():
    duplicates = {'fallback_ambiguous': True, 'fallback_matches': 2}
    return {
        'js': ({'public/index.html': APP_SHELL, 'src/app.js': BUTTON_TEMPLATE}, 'button', 1,
               pick('button', 'Save', classes=['save'], **duplicates)),
        'jsx': ({'src/App.jsx': JSX_PEERS}, 'button', 2,
                pick('button', 'Save', **{**duplicates, 'fallback_matches': 3})),
        'class': (repo(CLASS_PEERS), '.dot', 1, pick('div', classes=['dot', 'on'], marker_peers=2,
                   marker_path=[{'tag': 'section', 'attrs': {'data-148-part': 'menu'}},
                                {'tag': 'div', 'attrs': {'data-148-item': 'dot'}}])),
        'id': ({'public/index.html': APP_SHELL, 'src/App.jsx': 'const App = () => <button id="save">Save</button>;'},
               '#save', 0, pick('button', 'Save', id='save', marker_peers=1,
                                 marker_path=[{'tag': 'div', 'attrs': {'id': 'app'}},
                                              {'tag': 'button', 'attrs': {'id': 'save'}}])),
        'mixed': (repo(MIXED_LOCATIONS), 'button', 1,
                  pick('button', 'Save', **{**duplicates, 'fallback_matches': 3})),
    }


def assert_browser_review_case(case, located):
    if case == 'js':
        candidate = V.choose(located, None)
        assert (candidate['file'], candidate['line']) == ('src/app.js', 3)
    elif case == 'id':
        candidate = V.choose(located, None)
        assert (candidate['file'], candidate['line']) == ('src/App.jsx', 1)
    elif case in ('class', 'jsx'):
        assert located['status'] == 'AMBIGUOUS'
        assert [c['line'] for c in located['candidates']] == [1, 2]
        with pytest.raises(V.SelectionInvalid):
            V.choose(located, None)
    else:
        assert located['status'] == 'AMBIGUOUS' and located['total'] == 3
        assert located['candidates'] == []
        with pytest.raises(V.SelectionInvalid):
            V.choose(located, {'file': 'public/index.html', 'line': 2})


@pytest.mark.parametrize('case', ['js', 'jsx', 'class', 'id', 'mixed'])
def test_browser_review_regressions(case):
    repository, _, _, selection = browser_review_cases()[case]
    assert_browser_review_case(case, V.locate(repository, selection))
