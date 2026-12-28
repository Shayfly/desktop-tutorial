"""The customer's picture in a real Chromium: shown at its place, with its alt, on a phone and a desktop, before and after
a swap. The pages are changed by the real platform code (own_pictures_page.apply); the picture files are served from the
repository's own bytes. Skipped where Chromium or Playwright is missing, unless A2_REQUIRE_BROWSER=1.
OMNI_SHOTS=<folder> saves screenshots."""
from __future__ import annotations

import io
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from omni_prod import own_pictures as OP
from omni_prod import own_pictures_change as OC
from omni_prod import own_pictures_page as PG
from omni_prod import repository_assets as RA
from tests.own_pictures_support import RESTAURANT, attachment, model, repo

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None

REQUIRED = os.environ.get('A2_REQUIRE_BROWSER') == '1'
CSS = (Path(__file__).resolve().parents[1] / 'omni_prod/section_library/library.css').read_text(encoding='utf-8')


def plate(colour, label: str) -> bytes:
    from PIL import Image, ImageDraw
    im = Image.new('RGB', (900, 700), (238, 230, 214))
    d = ImageDraw.Draw(im)
    d.ellipse((150, 60, 750, 640), fill=(250, 250, 248), outline=(180, 170, 150), width=14)
    d.ellipse((250, 160, 650, 540), fill=colour)
    d.text((30, 30), label, fill=(40, 30, 20), font_size=56)
    out = io.BytesIO()
    im.save(out, format='PNG')
    return out.getvalue()


def chromium():
    pw = sync_playwright().start()
    try:
        return pw, pw.chromium.launch()
    except Exception:
        pw.stop()
        if REQUIRED:
            raise
        raise unittest.SkipTest('no Chromium')


READING = {'he': 'קורא לאן כל תמונה שייכת…', 'en': 'Reading where each picture goes…', 'ar': 'نقرأ أين تذهب كل صورة…'}

class _Chromium(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if sync_playwright is None:
            if REQUIRED:
                raise AssertionError('Playwright is required')
            raise unittest.SkipTest('no Playwright')
        cls.pw, cls.browser = chromium()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

class ThePictureIsOnTheScreen(_Chromium):
    def change(self, repository, words, picture, n):
        att = attachment(n, picture)
        planned = OC.plan(repository, words, [att], choose=model(('ספגטי אליו אוליו', None)))
        self.assertEqual(planned['status'], 'ok', planned)
        items = OC.pictures({'project': 'p', 'items': planned['items']},
                            lambda project, i: (picture, {**att, 'mime': 'image/png'}))
        after, missing = PG.apply(repository, items)
        self.assertEqual(missing, [])
        return after, items

    def seen(self, repository, item, shot: str):
        """The picture, on both screens: loaded, visible, sized, inside the entry named like its place."""
        for width, height in ((390, 844), (1280, 800)):
            ctx = self.browser.new_context(viewport={'width': width, 'height': height}, device_scale_factor=2)
            page = ctx.new_page()

            def serve(route):
                path = route.request.url.split('//site.test/', 1)[1]
                if path == '':
                    html = repository['public/index.html'].replace('</head>', f'<style>{CSS}</style></head>')
                    return route.fulfill(status=200, content_type='text/html; charset=utf-8', body=html)
                key = next((p for p in (path, 'public/' + path) if p in repository), None)
                if key is None:
                    return route.fulfill(status=404, body='missing')
                return route.fulfill(status=200, content_type=item['mime'], body=RA.decode(key, repository[key]))
            page.route('**/*', serve)
            try:
                page.goto('http://site.test/')
                img = page.locator(f'li:has(h4:text-is("{item["place"]}")) img[alt="{item["alt"]}"]')
                self.assertEqual(img.count(), 1, width)
                img.scroll_into_view_if_needed()
                page.wait_for_function('() => [...document.images].every(i => i.complete)')
                self.assertGreater(img.evaluate('i => i.naturalWidth'), 0, width)
                self.assertEqual(img.get_attribute('data-148-own'), item['mark'])
                box = img.bounding_box()
                self.assertGreater(min(box['width'], box['height']), 60, (width, box))
                self.assertLessEqual(box['x'] + box['width'], width + 1)
                self.assertGreaterEqual(box['x'], -1)
                self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'), width + 1)
                if os.environ.get('OMNI_SHOTS'):
                    page.locator(f'li:has(h4:text-is("{item["place"]}"))').evaluate('e => e.scrollIntoView({block: "center"})')
                    page.screenshot(path=os.path.join(os.environ['OMNI_SHOTS'], f'{shot}-{width}.png'))
            finally:
                ctx.close()

    def test_the_dish_shows_the_picture_before_and_after_a_swap(self):
        first, items = self.change(repo(RESTAURANT), 'התמונה הזאת זה ספגטי אליו אוליו', plate((214, 176, 74), 'PHOTO 1'), 1)
        self.seen(first, items[0], 'dish-before-swap')
        second, again = self.change(first, 'תחליף את התמונה של ספגטי אליו אוליו בזאת', plate((150, 40, 30), 'PHOTO 2'), 2)
        self.assertNotEqual(again[0]['mark'], items[0]['mark'])
        self.seen(second, again[0], 'dish-after-swap')


ASSETS = Path(__file__).resolve().parents[1] / 'omni_prod/assets'
OWNER = 'usr_GCWlMxENgr9vpwph'
MENU = 'אתר למסעדה. תפריט:\nספגטי אליו אוליו 52 ₪\nספגטי בולונז 58 ₪\nלזניה 64 ₪'
UNCLEAR = model((['ספגטי אליו אוליו', 'ספגטי בולונז'], None))     # the one model call, scripted: it is not sure
SENT = {'he': 'איפה לשים', 'en': 'Where should', 'ar': 'أين نضع'}


class TheShippedScreen(_Chromium):
    """The shipped index.html, app.js and visual-edit.js in Chromium; the API is answered here by the platform's own code:
    the real conversation supervisor before the build, the real change planner and question after it."""

    def open(self, lang: str, *, version: bool = False, fail_upload: int = 0):
        from omni_prod.conversation.store import MemoryConversationStore
        from omni_prod.conversation.supervisor import ConversationSupervisor
        from tests.test_conversation_os import MemoryBriefs
        briefs = MemoryBriefs()
        supervisor = ConversationSupervisor(briefs=briefs, store=MemoryConversationStore())
        seen = {'uploads': 0, 'ids': [], 'sent': [], 'changes': [], 'messages': []}
        picture = plate((214, 176, 74), 'PHOTO')
        page = self.browser.new_page(viewport={'width': 390, 'height': 844})
        page.set_default_timeout(10_000)
        page.add_init_script(f"try {{ localStorage.setItem('148ai_lang', '{lang}'); }} catch (e) {{}}")

        def rows(ids):
            return [{**attachment(int(i[4:], 16), picture), 'id': i} for i in ids]

        def say(words, ids):
            seen['sent'].append((words, ids))
            turn = supervisor.turn(project_id='p1', account_id=OWNER, message=words, lang=lang, attachments=rows(ids))
            seen['messages'] += [{'role': 'customer', 'content': words}, {'role': 'assistant', 'content': turn.reply}]
            return {'language': lang, 'messages': seen['messages'], 'turn': {'actions': turn.actions}}

        def change(body):
            seen['changes'].append(body)
            attached = rows(body['attachment_ids'])
            planned = OC.plan(repo(RESTAURANT), body['followup'], attached, choose=UNCLEAR, picked=body.get('picture_place'))
            if planned['status'] == 'ask':
                return 409, {'detail': {'error': 'picture_place_question', 'choices': planned['choices'],
                                        'message': OP.question(lang, planned['count'], planned['choices'], planned['numbers'])}}
            seen['planned'] = planned
            return 202, {'modification_id': 'm1'}

        def answer(route):
            request = route.request
            path = '/' + request.url.split('?')[0].split('//', 1)[1].split('/', 1)[1]
            j = lambda body, status=200: route.fulfill(status=status, content_type='application/json', body=json.dumps(body))   # noqa: E731
            if path == '/fixture':
                return route.fulfill(content_type='text/html', body=(ASSETS / 'index.html').read_text(encoding='utf-8'))
            if path.startswith('/assets/'):
                f = ASSETS / path[len('/assets/'):]
                ctype = 'application/javascript' if f.suffix == '.js' else 'text/css' if f.suffix == '.css' else None
                return route.fulfill(path=str(f), **({'content_type': ctype} if ctype else {}))
            if path == '/api/v28/me':
                return j({'email': 'owner@example.test', 'own_pictures': True, 'max_images_per_message': 20})
            if path == '/api/v28/m5/status':
                return j({'blockers': []})
            if path == '/api/v28/projects':
                return j({'projects': [{'id': 'p1', 'title': 'Trattoria'}]})
            if path.endswith('/history'):
                return j({'versions': [{'id': 'v1', 'created_at': '2026-12-28T10:00:00Z'}] if version else []})
            if path.endswith('/conversation') and request.method == 'POST':
                body = json.loads(request.post_data)
                if body.get('attachment_ids'):
                    seen['status'] = page.locator('#chatStatus').text_content()      # what stands while it is read
                return j(say(body['message'], body.get('attachment_ids') or []))
            if path.endswith('/conversation'):
                return j({'messages': [], 'turn': {'actions': []}})
            if path.endswith('/builds/latest'):
                return j({'build': None})
            if path.endswith('/modifications') and request.method == 'POST':
                seen['panel'] = page.locator('#modifyState').text_content()
                status, body = change(json.loads(request.post_data))
                return j(body, status)
            if path.endswith('/attachments') and request.method == 'POST':
                seen['uploads'] += 1
                if seen['uploads'] == fail_upload:
                    return j({'detail': {'error': 'storage_failed', 'message': 'the store did not answer'}}, 503)
                seen['ids'].append('att_' + f"{seen['uploads']:032x}")
                return j({'id': seen['ids'][-1]})
            if '/attachments/' in path:
                return route.fulfill(content_type='image/png', body=picture)
            if path.startswith('/api/'):
                return j({})
            return route.fulfill(status=404, body='')

        page.route('**/*', answer)
        page.goto('http://platform.test/fixture#project=p1')
        page.wait_for_function('() => typeof S === "object" && S.signedIn && S.chat && S.me')
        return page, seen, briefs, picture

    def attach(self, page, picture, n):
        page.locator('#attachInput').set_input_files(
            [{'name': f'{i}.png', 'mimeType': 'image/png', 'buffer': picture} for i in range(n)])
        page.wait_for_function('n => VE.pendingCount() === Math.min(n, 20)', arg=n)

    def shot(self, page, name):
        if os.environ.get('OMNI_SHOTS'):
            page.screenshot(path=os.path.join(os.environ['OMNI_SHOTS'], name + '.png'))

    def test_before_the_build_the_unclear_place_is_a_button(self):
        for lang in ('he', 'en', 'ar'):
            with self.subTest(lang), mock.patch.dict('os.environ', {'OMNI_OWN_PICTURES': 'owner'}), \
                    mock.patch.object(OP, 'chooser', lambda *a, **k: UNCLEAR):
                page, seen, briefs, picture = self.open(lang)
                page.locator('#chatInput').fill(MENU)
                page.locator('#chatSend').click()
                page.locator('.bubble.assistant').first.wait_for()
                self.attach(page, picture, 1)
                page.locator('#chatInput').fill('זאת מנת הספגטי')
                page.locator('#chatSend').click()
                button = page.locator('.bubble.assistant .acts').get_by_role('button', name='ספגטי בולונז', exact=True)
                button.wait_for()
                self.assertIn(SENT[lang], page.locator('.bubble.assistant').last.inner_text())
                self.assertEqual(seen['status'], READING[lang])
                self.shot(page, f'before-build-buttons-{lang}')
                if lang == 'ar':                                          # the way out is a button too
                    page.locator('.bubble.assistant .acts').get_by_role('button', name=OP.cancel_words(lang), exact=True).click()
                    page.wait_for_function('() => document.querySelectorAll(".bubble.assistant").length >= 3')
                    assets = briefs.latest('p1').brief.assets
                    self.assertEqual((assets.get(OP.PENDING_KEY), assets.get(OP.ASSET_KEY)), (None, None))
                    page.close()
                    continue
                button.click()
                page.wait_for_function('() => document.querySelectorAll(".bubble.assistant").length >= 3')
                [row] = briefs.latest('p1').brief.assets[OP.ASSET_KEY]
                self.assertEqual(row['place'], 'ספגטי בולונז')
                self.assertEqual(seen['sent'][-1], ('ספגטי בולונז', []))
                self.assertEqual(page.locator('.bubble.assistant .acts').get_by_role('button', name='ספגטי בולונז', exact=True).count(), 0)
                page.close()

    def test_after_the_build_the_unclear_place_is_a_button_in_the_change_panel(self):
        for lang in ('he', 'en', 'ar'):
            with self.subTest(lang):
                page, seen, _, picture = self.open(lang, version=True)
                page.wait_for_function('() => currentVersionId() === "v1"')
                ids = ['att_' + f'{1:032x}']
                page.evaluate('([ids]) => { $("followup").value = "זאת מנת הספגטי"; openTab("change"); '
                              'sendModification({ attachment_ids: ids }); }', [ids])
                button = page.locator('#modifyState').get_by_role('button', name='ספגטי בולונז', exact=True)
                button.wait_for()
                self.assertIn(SENT[lang], page.locator('#modifyState').inner_text())
                self.assertNotIn('picture_place', seen['changes'][0])
                self.assertEqual(seen['panel'], READING[lang])
                self.shot(page, f'after-build-buttons-{lang}')
                button.click()
                page.wait_for_function('() => S.mod && S.mod.id === "m1"')
                self.assertEqual(seen['changes'][1]['picture_place'], 'ספגטי בולונז')
                self.assertEqual([i['place'] for i in seen['planned']['items']], ['ספגטי בולונז'])
                page.close()

    def test_twenty_pictures_go_up_with_their_number_said_and_one_failure_loses_none(self):
        with mock.patch.dict('os.environ', {'OMNI_OWN_PICTURES': 'owner'}):
            page, seen, _, picture = self.open('en', fail_upload=3)
            self.attach(page, picture, 22)
            self.assertEqual(page.locator('#attachTray figure').count(), 20)
            self.assertIn('Up to 20 images', page.locator('#composerMsg').inner_text())
            page.evaluate('() => { window.said = []; new MutationObserver(() => said.push($("composerMsg").textContent))'
                          '.observe($("composerMsg"), { childList: true, characterData: true, subtree: true }); }')
            words = 'these are from Taiwan'
            page.locator('#chatInput').fill(words)
            page.locator('#chatSend').click()
            page.wait_for_function('() => $("composerMsg").textContent.includes("did not upload")')
            self.assertIn('Picture 3 of 20 did not upload', page.locator('#composerMsg').inner_text())
            said = page.evaluate('() => said')
            self.assertIn('Uploading picture 1 of 20…', said)
            self.assertIn('Uploading picture 20 of 20…', said)
            self.assertEqual((seen['uploads'], seen['sent']), (20, []))                  # the other 19 went up; nothing was sent
            captions = page.locator('#attachTray figcaption').all_inner_texts()
            self.assertEqual((len(captions), captions[2], sum('uploaded' in c for c in captions)), (20, 'failed', 19))
            self.assertEqual(page.locator('#chatInput').input_value(), words)
            self.shot(page, 'one-upload-failed')
            page.locator('#chatSend').click()
            page.wait_for_function('() => VE.pendingCount() === 0')
            self.assertEqual(seen['uploads'], 21)                                       # only the one that failed goes again
            [(sent, ids)] = seen['sent']
            first = seen['ids']
            self.assertEqual((sent, ids), (words, first[:2] + first[-1:] + first[2:-1]))           # all twenty, in their order
            page.close()


if __name__ == '__main__':
    unittest.main()
