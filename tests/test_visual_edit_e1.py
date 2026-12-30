"""E1: existing semantic markers identify an element, never a source line."""
import pytest

from omni_prod import visual_edit as V


PART = {'tag': 'section', 'attrs': {'data-148-part': 'menu'}}


def path_for(item):
    return [PART, {'tag': 'article', 'attrs': {'data-148-item': item}},
            {'tag': 'span', 'attrs': {'data-148-field': 'price'}}]


def card(item, text='48 ש"ח'):
    return f'<article data-148-item="{item}"><span data-148-field="price">{text}</span></article>'


def repository(*cards):
    return {'.omni/project.json': '{"site_route":"full_page/1"}',
            'public/index.html': '<html><body><section data-148-part="menu">' + ''.join(cards) + '</section></body></html>'}


def selection(item, **extra):
    return {'tag': 'span', 'text': '48 ש"ח', 'page': '/', 'marker_path': path_for(item), **extra}


def test_two_same_line_fields_have_distinct_ids_and_offsets():
    repo = repository(card('waffle'), card('crepe'))
    a = V.choose(V.locate(repo, selection('waffle')), None)
    b = V.choose(V.locate(repo, selection('crepe')), None)
    assert a['line'] == b['line'] == 1
    assert a['column'] != b['column']
    assert a['component_id'] != b['component_id']
    src = repo['public/index.html']
    assert src[a['column'] - 1:].startswith('<span data-148-field="price">')
    assert src[b['column'] - 1:].startswith('<span data-148-field="price">')
    assert a['marker_path'] == path_for('waffle')
    assert b['marker_path'] == path_for('crepe')


def test_id_survives_line_text_and_sibling_order_changes():
    repo = repository(card('waffle'), card('crepe'))
    original = V.choose(V.locate(repo, selection('waffle')), None)
    changed = repository(card('crepe'), '\n\n' + card('waffle', '50 ש"ח'))
    new = V.choose(V.locate(changed, selection('waffle', text='50 ש"ח')), None)
    assert new['component_id'] == original['component_id']
    assert new['line'] != original['line']


def test_duplicate_marker_path_on_one_line_has_no_selectable_candidate():
    located = V.locate(repository(card('waffle'), card('waffle')), selection('waffle'))
    assert located['status'] == 'AMBIGUOUS'
    assert located['total'] == 2
    assert located['candidates'] == []
    with pytest.raises(V.SelectionInvalid):
        V.choose(located, {'file': 'public/index.html', 'line': 1})


def test_missing_or_unmarked_free_page_component_never_falls_back_to_text():
    repo = repository(card('waffle'))
    assert V.locate(repo, selection('crepe'))['status'] == 'NOT_FOUND'
    assert V.locate(repo, selection('waffle', marker_path=[]))['status'] == 'NOT_FOUND'
    assert V.locate(repo, {'tag': 'span', 'page': '/', 'text': '48 ש"ח'})['status'] == 'NOT_FOUND'
    assert V.locate(repo, selection('waffle', marker_path=None))['status'] == 'AMBIGUOUS'


def test_page_scope_is_exact_even_with_identical_markers():
    repo = repository(card('waffle'))
    repo['public/legal.html'] = repo['public/index.html']
    home = V.choose(V.locate(repo, selection('waffle')), None)
    legal = V.choose(V.locate(repo, selection('waffle', page='/legal.html')), None)
    assert home['file'] == 'public/index.html'
    assert legal['file'] == 'public/legal.html'
    assert home['component_id'] != legal['component_id']
    assert V.locate(repo, selection('waffle', page='/missing.html'))['status'] == 'NOT_FOUND'


def test_named_section_and_asset_use_existing_markers():
    repo = repository('<img data-148-asset="hero" src="a.png" alt="A">')
    pick = {'tag': 'img', 'page': '/', 'marker_path': [PART, {'tag': 'img', 'attrs': {'data-148-asset': 'hero'}}]}
    a = V.choose(V.locate(repo, pick), None)
    repo['public/index.html'] = repo['public/index.html'].replace('a.png', 'b.png').replace('alt="A"', 'alt="B"')
    assert V.choose(V.locate(repo, pick), None)['component_id'] == a['component_id']
    repo['public/index.html'] = '<html><body><section id="hero">Intro</section></body></html>'
    section = V.choose(V.locate(repo, {'tag': 'section', 'page': '/', 'marker_path': [
        {'tag': 'section', 'attrs': {'id': 'hero'}}]}), None)
    assert section['component_id'].startswith('ve1:')


def test_invalid_marker_paths_and_forged_candidate_are_refused():
    repo = repository(card('waffle'))
    for bad in ([{'tag': 'span', 'attrs': {'onclick': 'bad()'}}],
                [{'tag': 'span', 'attrs': {'data-148-field': 'x' * 201}}],
                [{'tag': 'button', 'attrs': {'data-148-field': 'price'}}],
                [PART] * 33):
        with pytest.raises(V.SelectionInvalid):
            V.locate(repo, selection('waffle', marker_path=bad))
    located = V.locate(repo, selection('waffle'))
    cand = V.choose(located, None)
    with pytest.raises(V.SelectionInvalid):
        V.choose(located, {**cand, 'component_id': 'wrong'})
    with pytest.raises(V.SelectionInvalid):
        V.choose(located, {**cand, 'column': cand['column'] + 1})
    assert V.choose(located, {'file': cand['file'], 'line': cand['line']}) == cand


def test_legacy_two_nodes_on_a_line_are_not_a_unique_hit():
    repo = {'templates/index.html': '<button class="btn">Save</button><button class="btn">Save</button>'}
    located = V.locate(repo, {'tag': 'button', 'text': 'Save', 'classes': ['btn']})
    assert located['status'] == 'AMBIGUOUS'
    assert located['candidates'] == []
    with pytest.raises(V.SelectionInvalid):
        V.choose(located, None)


def test_legacy_candidate_cannot_choose_the_first_of_two_same_coordinates():
    located = {'status': 'AMBIGUOUS', 'candidates': [
        {'file': 'x.html', 'line': 1, 'column': 1}, {'file': 'x.html', 'line': 1, 'column': 20}]}
    with pytest.raises(V.SelectionInvalid):
        V.choose(located, {'file': 'x.html', 'line': '1'})


def test_unbalanced_source_and_duplicate_attributes_fail_closed():
    repo = repository(card('waffle'))
    original = repo['public/index.html']
    repo['public/index.html'] = original.replace('</article>', '')
    assert V.locate(repo, selection('waffle'))['status'] == 'NOT_FOUND'
    repo['public/index.html'] = original.replace('data-148-field="price"', 'data-148-field="price" data-148-field="other"')
    assert V.locate(repo, selection('waffle'))['status'] == 'NOT_FOUND'


def test_followup_retains_exact_component_identity_and_offset():
    located = V.locate(repository(card('waffle'), card('crepe')), selection('crepe'))
    cand = V.choose(located, None)
    prompt = V.compose_followup('שנה את הצבע', target=cand, selection=located['selection'])
    assert cand['component_id'] in prompt
    assert f'source column: {cand["column"]}' in prompt
    assert '"data-148-item": "crepe"' in prompt
    assert 'Keep every other part of the product unchanged.' in prompt


def test_section_library_named_page_uses_its_own_source():
    repo = repository(card('waffle'))
    repo['.omni/project.json'] = '{"site_route":"section_library/1"}'
    repo['public/menu.html'] = repo['public/index.html']
    home = V.choose(V.locate(repo, selection('waffle')), None)
    menu = V.choose(V.locate(repo, selection('waffle', page='/menu.html')), None)
    assert home['file'] == 'public/index.html' and menu['file'] == 'public/menu.html'
    assert home['component_id'] != menu['component_id']
    assert V.locate(repo, selection('waffle', page='/unknown.html'))['status'] == 'NOT_FOUND'
