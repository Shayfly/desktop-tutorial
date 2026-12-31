"""E1 offline Chromium: the existing full-page fixture, real inspector/locator.

Run explicitly: python -m pytest -q tools/ui_visual_edit/e1_browser_check.py
No production, model, build, database, or external requests. The HTTP transport
is a local Playwright route fixture, not the deployed preview/API gateway.
For a browser with all URL navigation blocked, use the explicit offline test;
it substitutes only message transport and the known fixture route, not picking
or the server-side resolver. The two tests are deliberately separate.
"""
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

from omni_prod import preview_inspector as PI
from omni_prod import visual_edit as V


ROOT = Path(__file__).resolve().parents[2]
WORKSPACE = 'http://127.0.0.1:18341'
PREVIEW = 'http://127.0.0.1:18342'
PARENT = '''<!doctype html><html><body><iframe id="preview" style="width:100%;height:90vh;border:0"></iframe>
<script>
window.messages = [];
const frame = document.querySelector('#preview');
window.addEventListener('message', e => {
  if (e.origin === 'http://127.0.0.1:18342' && e.source === frame.contentWindow) window.messages.push(e.data);
});
frame.src = 'http://127.0.0.1:18342/';
</script></body></html>'''


def full_page():
    # Existing free-page HTML fixture. Mark two repeated entries using the
    # already documented data-148-item/field contract, on the SAME source line.
    source = (ROOT / 'tests/fixtures/site_full_page/page.html').read_text(encoding='utf-8')
    source = source.replace('<section id="services">', '<section id="services" data-148-part="services">')
    source = source.replace('<li>פיטורים שלא כדין</li><li>הטרדה במקום העבודה</li>',
        '<li data-148-item="dismissal"><span data-148-field="label">פיטורים שלא כדין</span></li>'
        '<li data-148-item="harassment"><span data-148-field="label">הטרדה במקום העבודה</span></li>')
    assert 'data-148-item="dismissal"' in source and 'data-148-item="harassment"' in source
    return {'.omni/project.json': '{"site_route":"full_page/1"}', 'public/index.html': source}


def exercise(browser, width, height, touch=False, offline=False):
    repo = full_page()
    original = dict(repo)
    context = browser.new_context(viewport={'width': width, 'height': height}, has_touch=touch,
                                  service_workers='block')
    page = context.new_page()

    def serve(route):
        url = route.request.url
        if url == WORKSPACE + '/':
            route.fulfill(content_type='text/html; charset=utf-8', body=PARENT)
        elif url == PREVIEW + '/':
            route.fulfill(content_type='text/html; charset=utf-8', body=PI.inject(repo['public/index.html'].encode()))
        elif url == PREVIEW + PI.INSPECTOR_PATH:
            route.fulfill(content_type='application/javascript', body=PI.inspector_script([WORKSPACE]))
        else:
            route.abort()  # including the existing fixture's external fonts

    page.route('**/*', serve)
    try:
        if offline:
            page.set_content('<iframe id="preview" style="width:100%;height:90vh;border:0"></iframe>')
            frame = page.frames[1]
            frame.set_content(repo['public/index.html'])
            # about:blank has an opaque origin. No origin policy is changed;
            # the test substitutes transport, since targetOrigin="null" is
            # not valid for native postMessage. The real DOM code is intact.
            page.evaluate("window.messages=[]; window.postMessage=(msg, origin)=>{if(origin==='null') messages.push(msg)}")
            frame.add_script_tag(content=PI.inspector_script(['null']).decode())
            frame.evaluate("window.dispatchEvent(new MessageEvent('message',{origin:'null',source:window.parent,data:{type:'148ai:inspect',enabled:true}}))")
        else:
            page.goto(WORKSPACE + '/')
            frame = page.frame(url=PREVIEW + '/')
            assert frame is not None
            frame.wait_for_function('window.__148aiInspector === true')
            page.evaluate("document.querySelector('#preview').contentWindow.postMessage({type:'148ai:inspect',enabled:true},'http://127.0.0.1:18342')")
        page.wait_for_function("messages.some(m => m.type === '148ai:inspecting' && m.enabled)")
        before = frame.locator('body').inner_html()

        def pick(selector, nth=0):
            previous = page.evaluate("messages.filter(m => m.type === '148ai:selection').length")
            element = frame.locator(selector).nth(nth)
            if touch:
                element.tap()
            else:
                element.click()
            page.wait_for_function("n => messages.filter(m => m.type === '148ai:selection').length > n", arg=previous)
            selected = page.evaluate("messages.filter(m => m.type === '148ai:selection').at(-1).selection")
            if offline:
                assert selected['page'] == 'blank'
                selected['page'] = '/'  # the known route of this offline fixture
            return selected

        first = pick('[data-148-item="dismissal"] [data-148-field="label"]')
        second = pick('[data-148-item="harassment"] [data-148-field="label"]')
        a = V.choose(V.locate(repo, first), None)
        b = V.choose(V.locate(repo, second), None)
        assert a['line'] == b['line'] and a['column'] != b['column']
        assert a['component_id'] != b['component_id']
        assert a['marker_path'][-2]['attrs']['data-148-item'] == 'dismissal'
        assert b['marker_path'][-2]['attrs']['data-148-item'] == 'harassment'
        assert frame.locator('body').inner_html() == before
        assert repo == original
        # E1 regression: most free-page content has no own semantic marker.
        # Report each observed browser selection, not just an aggregate.
        cases = [
            ('hero heading', 'h1', 0),
            ('hero link', 'header .btn', 0),
            ('services heading', '#services h2', 0),
            ('unmarked service', '#services li', 2),
            ('about paragraph', '#about p', 0),
            ('process item', '#process li', 1),
            ('FAQ paragraph', '#faq p', 0),
            ('email link', '#contact a[href^="mailto:"]', 0),
            ('telephone input', 'input[name="phone"]', 0),
            ('footer paragraph', 'footer p', 0),
        ]
        results = [('marked dismissal', 'UNIQUE'), ('marked harassment', 'UNIQUE')]
        for name, selector, nth in cases:
            selected = pick(selector, nth)
            assert selected['marker_path'] == []
            located = V.locate(repo, selected)
            results.append((name, located['status']))
            if located['status'] == 'UNIQUE':
                candidate = V.choose(located, None)
                assert not candidate.get('component_id')
                assert candidate['column'] >= 1
        print(f'VE1-COVERAGE {width}x{height} {results}')
        assert all(status == 'UNIQUE' for _, status in results), results
        assert frame.locator('body').inner_html() == before
        assert repo == original
        # Same unmarked anchor duplicated only in the browser must also fail.
        frame.evaluate("""() => { const el = document.querySelector('h1');
                         el.parentNode.appendChild(el.cloneNode(true)); }""")
        duplicate_heading = V.locate(repo, pick('h1', 1))
        assert duplicate_heading['status'] == 'AMBIGUOUS' and not duplicate_heading['candidates']
        assert repo == original
        # A duplicate in the live DOM, despite one unique node in the source,
        # cannot select the shared source by accident.
        frame.evaluate("""() => { const el = document.querySelector('[data-148-item="dismissal"]');
                         el.parentNode.appendChild(el.cloneNode(true)); }""")
        duplicate = pick('[data-148-item="dismissal"] [data-148-field="label"]', 1)
        result = V.locate(repo, duplicate)
        assert result['status'] == 'AMBIGUOUS' and not result['candidates']
        assert repo == original
    finally:
        context.close()


def run_browser(offline):
    with sync_playwright() as p:
        executable = os.environ.get('OMNI_CHROMIUM') or next((path for path in (
            '/opt/pw-browsers/chromium', '/usr/bin/chromium') if Path(path).is_file()), None)
        browser = p.chromium.launch(executable_path=executable, headless=True, args=['--no-sandbox'])
        try:
            exercise(browser, 1280, 800, offline=offline)
            exercise(browser, 390, 844, touch=True, offline=offline)
        finally:
            browser.close()


def test_real_full_page_inspector_desktop_and_phone():
    run_browser(offline=False)


def test_offline_full_page_inspector_desktop_and_phone():
    run_browser(offline=True)


def exercise_site_engine_sample(browser, width, height, touch=False):
    sample = (ROOT / 'docs/design/samples/site-engine-sample.html').read_text(encoding='utf-8')
    repo = {'.omni/project.json': '{"site_route":"full_page/1"}', 'public/index.html': sample}
    context = browser.new_context(viewport={'width': width, 'height': height}, has_touch=touch,
                                  service_workers='block')
    try:
        page = context.new_page()

        def serve(route):
            url = route.request.url
            if url == WORKSPACE + '/':
                route.fulfill(content_type='text/html; charset=utf-8', body=PARENT)
            elif url == PREVIEW + '/':
                route.fulfill(content_type='text/html; charset=utf-8', body=PI.inject(sample.encode()))
            elif url == PREVIEW + PI.INSPECTOR_PATH:
                route.fulfill(content_type='application/javascript', body=PI.inspector_script([WORKSPACE]))
            else:
                route.abort()

        page.route('**/*', serve)
        page.goto(WORKSPACE + '/')
        frame = page.frame(url=PREVIEW + '/')
        assert frame is not None
        frame.wait_for_function('window.__148aiInspector && document.documentElement.classList.contains("js")')
        page.evaluate("document.querySelector('#preview').contentWindow.postMessage({type:'148ai:inspect',enabled:true},'http://127.0.0.1:18342')")
        page.wait_for_function("messages.some(m => m.type === '148ai:inspecting' && m.enabled)")

        def pick(element):
            previous = page.evaluate("messages.filter(m => m.type === '148ai:selection').length")
            # Dispatch to the chosen node itself, including dish containers
            # whose clickable pixels otherwise belong to their children.
            element.dispatch_event('click')
            page.wait_for_function("n => messages.filter(m => m.type === '148ai:selection').length > n", arg=previous)
            return page.evaluate("messages.filter(m => m.type === '148ai:selection').at(-1).selection")

        for selector, source_prefix in (
            ('#grill .dish', '<li class="dish" data-148-item="dish">'),
            ('#grill .dish h3', '<h3 data-148-field="name">'),
            ('#grill .dish .price', '<span class="price" data-148-field="price">'),
        ):
            expected = [i for i, line in enumerate(sample.splitlines(), 1) if line.lstrip().startswith(source_prefix)]
            assert len(expected) == frame.locator(selector).count() == 5
            for i, line in enumerate(expected):
                selected = pick(frame.locator(selector).nth(i))
                located = V.locate(repo, selected)
                assert located['status'] == 'UNIQUE', (selector, i, selected, located)
                candidate = V.choose(located, None)
                assert candidate['line'] == line and candidate['snippet'].startswith(source_prefix)
                assert not candidate.get('component_id')

        heading = frame.locator('#boat h2')
        heading.evaluate("el => el.scrollIntoView({block:'center', behavior:'instant'})")
        frame.wait_for_function("document.querySelector('#boat h2').classList.contains('in')")
        heading_selection = pick(heading)
        assert 'in' in heading_selection['classes'] and 'מהסירה ישר לאש' == heading_selection['text']
        candidate = V.choose(V.locate(repo, heading_selection), None)
        assert sample.splitlines()[candidate['line'] - 1].strip().startswith('<h2 class="rise">מהסירה<br>')

        # The page's own IntersectionObserver moves the active plate.
        frame.locator('#grill .dish').last.evaluate("el => el.scrollIntoView({block:'center', behavior:'instant'})")
        frame.wait_for_function("document.querySelector('.plates .slot.on')?.dataset['148Asset'] === 'dish-soup'")
        footer_selection = pick(frame.locator('footer'))
        result = V.locate({'public/index.html': sample}, footer_selection)
        assert V.choose(result, None)['component_id'].startswith('ve1:')
    finally:
        context.close()


def test_site_engine_sample_inspector_after_page_script():
    with sync_playwright() as p:
        executable = os.environ.get('OMNI_CHROMIUM') or None
        browser = p.chromium.launch(executable_path=executable, headless=True, args=['--no-sandbox'])
        try:
            exercise_site_engine_sample(browser, 1280, 800)
            exercise_site_engine_sample(browser, 390, 844, touch=True)
        finally:
            browser.close()


def test_browser_review_regressions_with_live_selections():
    from tests.test_visual_edit_e1_review import (
        APP_SHELL, BUTTON_TEMPLATE, assert_browser_review_case, browser_review_cases,
        assert_runtime_case, runtime_review_cases,
    )

    rendered = {
        'js': APP_SHELL + '<script>' + BUTTON_TEMPLATE + '</script>',
        'jsx': '<button>Save</button>' * 3,
        'id': APP_SHELL.replace('</div>', '<button id="save">Save</button></div>'),
    }
    runtime_cases = runtime_review_cases()
    cases = {**browser_review_cases(), **{key: (repo, selector, 0, raw)
             for key, (repo, _, selector, raw, _, _) in runtime_cases.items()}}
    rendered.update({key: data[1] for key, data in runtime_cases.items()})
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get('OMNI_CHROMIUM') or None,
                                    headless=True, args=['--no-sandbox'])
        try:
            for case, (repository, selector, nth, _) in cases.items():
                source = rendered.get(case, repository.get('public/index.html', ''))
                if case == 'class':
                    source = source.replace('</body>', '''<script>
                      const dots = document.querySelectorAll('.dot');
                      dots[0].classList.remove('on');
                      dots[1].classList.add('on');
                    </script></body>''')
                page = browser.new_page()
                try:
                    def serve(route):
                        url = route.request.url
                        if url == WORKSPACE + '/':
                            route.fulfill(content_type='text/html; charset=utf-8', body=PARENT)
                        elif url == PREVIEW + '/':
                            route.fulfill(content_type='text/html; charset=utf-8', body=PI.inject(source.encode()))
                        elif url == PREVIEW + PI.INSPECTOR_PATH:
                            route.fulfill(content_type='application/javascript', body=PI.inspector_script([WORKSPACE]))
                        else:
                            route.abort()

                    page.route('**/*', serve)
                    page.goto(WORKSPACE + '/')
                    frame = page.frame(url=PREVIEW + '/')
                    assert frame is not None
                    frame.wait_for_function('window.__148aiInspector')
                    page.evaluate("document.querySelector('#preview').contentWindow.postMessage({type:'148ai:inspect',enabled:true},'http://127.0.0.1:18342')")
                    page.wait_for_function("messages.some(m => m.type === '148ai:inspecting' && m.enabled)")
                    element = frame.locator(selector).nth(nth)
                    if case == 'class':
                        assert 'on' in element.get_attribute('class').split()
                    element.dispatch_event('click')
                    page.wait_for_function("messages.some(m => m.type === '148ai:selection')")
                    selection = page.evaluate("messages.find(m => m.type === '148ai:selection').selection")
                    located = V.locate(repository, selection)
                    if case in runtime_cases:
                        assert_runtime_case(case, located, *runtime_cases[case][-2:])
                    else:
                        assert_browser_review_case(case, located)
                finally:
                    page.close()
        finally:
            browser.close()
