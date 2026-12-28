"""The customer's own pictures at the places they name (omni_prod/own_pictures*.py): the words, the pages, the change and
the build. The places come from each site's own headings and lists (or the request's own lines): the businesses here are
test data only. No network, no paid call. Real routes and PostgreSQL: tests/test_own_pictures_pg.py."""
from __future__ import annotations

import hashlib
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from omni_prod import own_pictures as OP
from omni_prod import own_pictures_build as OB
from omni_prod import own_pictures_change as OC
from omni_prod import own_pictures_page as PG
from omni_prod import repository_assets as RA
from omni_prod.autonomous_core import ExecutionReport
from tests.own_pictures_support import SITES, attachment, jpeg_with_exif, model, png, repo

OWNER = 'usr_GCWlMxENgr9vpwph'
ON = {'OMNI_OWN_PICTURES': 'owner'}
PHOTOS = [png(), png((20, 120, 60)), png((30, 40, 200))]


def atts(n=1):
    return [attachment(i + 1, PHOTOS[i]) for i in range(n)]


def loader(data=PHOTOS):
    table = {attachment(i + 1, d)['id']: (d, {**attachment(i + 1, d), 'mime': 'image/png'}) for i, d in enumerate(data)}
    return lambda project, att: table[att]


def names(planned):
    return [i['place'] for i in planned['items']]


class TheFlag(unittest.TestCase):
    def test_the_code_default_is_off(self):
        with mock.patch.dict('os.environ', {}, clear=True):
            self.assertEqual(OP.mode(), 'off')
            self.assertFalse(OP.enabled(OWNER))
            self.assertEqual(OP.screen(OWNER), {})

    def test_owner_means_the_owner_alone(self):
        with mock.patch.dict('os.environ', ON):
            self.assertTrue(OP.enabled(OWNER))
            self.assertFalse(OP.enabled('usr_someone_else'))
            self.assertEqual(OP.screen(OWNER), {'own_pictures': True})

    def test_an_unknown_value_raises(self):
        for bad in ('on', 'all', 'yes', 'Owner '):
            with self.subTest(bad), mock.patch.dict('os.environ', {'OMNI_OWN_PICTURES': bad}):
                if bad.strip().lower() in OP.MODES:
                    continue
                with self.assertRaises(ValueError):
                    OP.enabled(OWNER)

    def test_the_worker_host_writes_owner(self):
        from pathlib import Path
        script = (Path(__file__).resolve().parents[1] / 'infra/worker-host/write-env.sh').read_text(encoding='utf-8')
        self.assertIn('echo "OMNI_OWN_PICTURES=owner" >> .env', script)


# (site, the customer's words, the places in order)
PLAIN = [
    ('restaurant', 'התמונה הזאת זה ספגטי אליו אוליו', ['ספגטי אליו אוליו']),
    ('restaurant', 'תשים את התמונה במנה ספגטי אליו-אוליו', ['ספגטי אליו אוליו']),
    ('restaurant', 'זה הולך לאזור של הפסטות', ['פסטות']),
    ('electric', 'זה הולך לטלוויזיות', ['מסכים וטלוויזיות']),
    ('electric', 'את התמונה הזאת לשים במכונות הכביסה', ['מכונות כביסה']),
    ('blog', 'התמונות מטייוואן', ['טייוואן']),
    ('blog', 'זאת מאבו דאבי', ['אבו דאבי']),
    ('lawyer', 'זו התמונה של עו״ד דנה לוי', ['עו״ד דנה לוי']),
    ('lawyer', 'זה יוסף חורי', ['עו״ד יוסף חורי']),
    ('contractor', 'התמונה הזאת מפרויקט מגדל הזית', ['מגדל הזית']),
    ('clinic', 'זה הסניף בבאר שבע', ['באר שבע']),
    ('falconry', 'this is the barn owl, put it there', ['Barn owl']),
    ('falconry', 'the peregrin falcon', ['Peregrine falcon']),                       # a spelling mistake: the model's to read
    ('bakery', 'هذه الصورة لخبز الطابون', ['خبز الطابون']),
]


def plan(repository, words, atts_, *answers, **over):
    choose = model(*answers, **{k: over.pop(k) for k in ('rest', 'cancel', 'seen') if k in over}) if answers else None
    return OC.plan(repository, words, atts_, choose=choose, **over)


def places_of(*names_):
    return [{'name': n, 'aliases': [], 'within': []} for n in names_]


def outcome(got):
    """('ask', [pictures]) / ('pass',) / ('ok', {picture: place}) of one reading."""
    if got['unsure']:
        return 'ask', got['unsure']
    if not got['groups']:
        return ('pass',)
    return 'ok', {n: g['place'] for g in got['groups'] for n in g['pictures']}


# right readings the checks in code still turn into a question (a refusal word elsewhere in the same part)
ASKED_THOUGH_RIGHT: list = ['אחת לגלריה ולשנייה תפתח מדור חדש בשם מזגנים']     # "אחת" is not read as an order word


class TheWords(unittest.TestCase):
    def test_each_business_names_its_own_places(self):
        for key, words, want in PLAIN:
            with self.subTest(words=words):
                planned = plan(repo(SITES[key]), words, atts(), (want[0], None))
                self.assertEqual(planned['status'], 'ok', planned)
                self.assertEqual(names(planned), want)

    def test_code_alone_decides_only_an_exact_full_name(self):
        called = []
        got = OP.read(' לזניה. ', 2, places_of('לזניה', 'טירמיסו'), lambda *a: called.append(1))
        self.assertEqual((outcome(got), called), (('ok', {1: 'לזניה', 2: 'לזניה'}), []))
        for words in ('ללזניה', 'זה לזניה', 'לזניא', 'לזניה וטירמיסו'):
            with self.subTest(words):
                self.assertEqual(outcome(OP.read(words, 1, places_of('לזניה', 'טירמיסו'))), ('ask', [1]))

    def test_no_model_is_a_question_for_every_message_that_is_not_a_name(self):
        from tests.own_pictures_sentences import SENTENCES, SITE_PLACES
        for words, count, *_ in SENTENCES:
            if OP.exact(words, SITE_PLACES):
                continue
            with self.subTest(words):
                self.assertEqual(outcome(OP.read(words, count, SITE_PLACES)), ('ask', list(range(1, count + 1))))

    def test_no_words_at_all_is_asked(self):
        self.assertEqual(plan(repo(SITES['blog']), '', atts(), None)['status'], 'ask')

    def test_a_line_for_each_picture_keeps_the_order(self):
        planned = plan(repo(SITES['restaurant']), '1. לזניה\n2. טירמיסו', atts(2), ('לזניה', 'לזניה'), ('טירמיסו', 'טירמיסו'))
        self.assertEqual([(i['id'], i['place']) for i in planned['items']],
                         [(atts(2)[0]['id'], 'לזניה'), (atts(2)[1]['id'], 'טירמיסו')])

    def test_several_pictures_to_one_place(self):
        planned = plan(repo(SITES['blog']), 'אלה מטייוואן', atts(3), ('טייוואן', None))
        self.assertEqual(names(planned), ['טייוואן'] * 3)

    def test_a_new_place_is_marked_new_and_named_by_the_customers_words(self):
        planned = plan(repo(SITES['blog']), 'עמוד חדש בשם דובאי לתמונות האלה', atts(2), ('+דובאי', None))
        self.assertEqual(planned['status'], 'ok', planned)
        self.assertEqual([(i['place'], i['new']) for i in planned['items']], [('דובאי', True)] * 2)
        self.assertFalse(planned['plain'])

    def test_a_logo_or_a_main_image_is_left_to_the_road_that_has_it(self):
        for words in ('זה הלוגו שלי', 'תשים את זה כתמונה ראשית', 'this is our logo'):
            with self.subTest(words):
                self.assertEqual(plan(repo(SITES['lawyer']), words, atts(), None)['status'], 'pass')

    def test_the_places_of_a_request_before_the_build(self):
        places = OP.brief_places('אתר למסעדה. תפריט:\nספגטי אליו אוליו 52 ₪\nלזניה 64 ₪\nסניפים: חיפה, באר שבע')
        got = [p['name'] for p in places]
        for want in ('ספגטי אליו אוליו', 'לזניה', 'חיפה', 'באר שבע'):
            self.assertIn(want, got)

    def test_no_place_is_cut_silently(self):
        many = [f'מוצר {a}{b}' for a in 'אבגדהוזחטיכלמ' for b in 'אבגדהוזחטי']
        self.assertEqual(len(OP.brief_places('\n'.join(f'{n} {i} ₪' for i, n in enumerate(many, 10)))), 130)
        page = SITES['restaurant'].replace('</main>', '<section><h2>עוד</h2><ul>'
                                           + ''.join(f'<li><h4>{n}</h4></li>' for n in many) + '</ul></section></main>')
        got = {p['name'] for p in PG.page_places(repo(page))}
        self.assertTrue(set(many) <= got)
        asked = OP.question('he', 1, many)
        self.assertIn(f'ועוד {130 - OP.SHOWN} מקומות', asked)
        self.assertEqual(outcome(OP.read(many[128], 1, places_of(*many))), ('ok', {1: many[128]}))

    def test_one_name_in_two_places_is_two_places_and_the_parent_decides(self):
        page = SITES['restaurant'].replace('</main>', '<section><h2>ילדים</h2><ul><li><h4>לזניה</h4><p>קטנה</p></li></ul>'
                                           '</section></main>')
        got = [p['name'] for p in PG.page_places(repo(page))]
        both = [n for n in got if n.endswith('לזניה')]
        self.assertEqual(sorted(both), ['ילדים › לזניה', 'תפריט › לזניה'])
        self.assertNotIn('לזניה', got)
        planned = plan(repo(page), 'לזניה', atts(), '?')
        self.assertEqual(planned['status'], 'ask', planned)
        wrong = plan(repo(page), 'זה ללזניה', atts(), ('ילדים › לזניה', None))          # the parent was not said
        self.assertEqual(wrong['status'], 'ask', wrong)
        said = plan(repo(page), 'זה ללזניה של הילדים', atts(), ('ילדים › לזניה', None))
        self.assertEqual(names(said), ['ילדים › לזניה'], said)
        items = OC.pictures({'project': 'p', 'items': said['items']}, loader())
        after, missing = PG.apply(repo(page), items)
        self.assertEqual((missing, PG.problems(after, items)), ([], []))
        self.assertEqual(after['public/index.html'].count('<img'), 1)
        kids = after['public/index.html'].split('<h2>ילדים</h2>')[1]
        self.assertIn('<img', kids)


class OneModelCall(unittest.TestCase):
    """Everything but an exact name is the model's to read; code verifies: the real list, every picture once, the
    customer's own words, one quote one place, the order words, no placing out of a refusal."""
    PLACES = places_of('Our birds', 'Hawk walks', 'מקררים', 'מסכים וטלוויזיות', 'מכונות כביסה', 'Shoes', 'Bags')

    def read(self, words, count, *answers, **over):
        return outcome(OP.read(words, count, self.PLACES, model(*answers, **over)))

    def test_a_sure_answer_from_the_list_is_taken_with_one_call(self):
        seen = []
        self.assertEqual(self.read('זה מהטיולים עם הנצים', 1, ('Hawk walks', 'מהטיולים עם הנצים'), seen=seen),
                         ('ok', {1: 'Hawk walks'}))
        self.assertEqual(len(seen), 1)
        self.assertEqual([p['name'] for p in seen[0]['PLACES']], [p['name'] for p in self.PLACES])

    def test_an_unusable_answer_is_asked(self):
        words = 'זה למקררים'
        good = {'n': 1, 'answer': 'place', 'place': 3, 'quote': words}
        bad = [None, 'nonsense', {}, {'pictures': [good]},                                        # no rest
               {'pictures': [], 'rest': []}, {'pictures': [good, good], 'rest': []},              # a picture missed, twice
               {'pictures': [{**good, 'n': 2}], 'rest': []},
               {'pictures': [{**good, 'place': 99}], 'rest': []}, {'pictures': [{**good, 'place': 0}], 'rest': []},
               {'pictures': [{**good, 'place': '3'}], 'rest': []},
               {'pictures': [{**good, 'quote': 'משהו שלא נאמר'}], 'rest': []},                    # not their words
               {'pictures': [{**good, 'quote': 'מקרר'}], 'rest': []},                             # part of a word
               {'pictures': [{**good, 'answer': 'unsure'}], 'rest': []},
               {'pictures': [{'n': 1, 'answer': 'new', 'new_name': 'ויטרינה', 'quote': words}], 'rest': []}]
        for raw in bad:
            with self.subTest(raw=raw):
                self.assertEqual(outcome(OP.read(words, 1, self.PLACES, lambda *a: raw)), ('ask', [1]))
        self.assertEqual(outcome(OP.read(words, 1, self.PLACES, lambda *a: {'pictures': [good], 'rest': []})),
                         ('ok', {1: 'מקררים'}))

    def test_one_quote_for_two_places_is_believed_for_neither(self):
        self.assertEqual(self.read('זה לפה וזה לפה', 2, ('מקררים', 'לפה'), ('Shoes', 'לפה')), ('ask', [1, 2]))
        self.assertEqual(self.read('שתיהן למקררים', 2, ('מקררים', 'למקררים')), ('ok', {1: 'מקררים', 2: 'מקררים'}))

    def test_words_that_name_another_place_are_not_taken(self):
        self.assertEqual(self.read('זה למקררים', 1, ('Shoes', 'למקררים')), ('ask', [1]))

    def test_order_words_are_respected(self):
        for words, count, places in (
                ('הראשונה לטלוויזיות והשנייה למכונות כביסה', 2, ['מסכים וטלוויזיות', 'מכונות כביסה']),
                ('שתי הראשונות למקררים והשלישית לטלוויזיות', 3, ['מקררים', 'מקררים', 'מסכים וטלוויזיות']),
                ('picture 2 is shoes, picture 1 is bags', 2, ['Bags', 'Shoes']),
                ('the last one to the hawk walks, the first to our birds', 2, ['Our birds', 'Hawk walks'])):
            parts = [p.strip() for p in OP._SENTENCE.findall(words)]
            with self.subTest(words):
                quotes = self.quotes(words, places)
                right = [(place, quote) for place, quote in zip(places, quotes)]
                self.assertEqual(self.read(words, count, *right), ('ok', dict(enumerate(places, 1))))
                turned = right[::-1]
                got = self.read(words, count, *turned)
                self.assertEqual(got[0], 'ask', (got, parts))

    @staticmethod
    def quotes(words, places):
        table = {'הראשונה לטלוויזיות והשנייה למכונות כביסה': ['הראשונה לטלוויזיות', 'והשנייה למכונות כביסה'],
                 'שתי הראשונות למקררים והשלישית לטלוויזיות': ['שתי הראשונות למקררים'] * 2 + ['והשלישית לטלוויזיות'],
                 'picture 2 is shoes, picture 1 is bags': ['picture 1 is bags', 'picture 2 is shoes'],
                 'the last one to the hawk walks, the first to our birds': ['the first to our birds',
                                                                            'the last one to the hawk walks']}
        return table[words]

    def test_nothing_is_placed_out_of_a_refusal(self):
        for words in ('אל תשים את התמונה הזאת במקררים', 'לא למקררים', 'ואל תשים במקררים', "don't put it in our birds",
                      'never in the shoes', 'لا تضع هذه الصورة في Shoes', 'בלי זה במקררים'):
            place = 'Our birds' if 'birds' in words else 'Shoes' if 'hoes' in words else 'מקררים'
            with self.subTest(words):
                self.assertEqual(self.read(words, 1, (place, None)), ('ask', [1]))
                self.assertEqual(self.read(words, 1, None), ('pass',))

    def test_a_background_only_when_the_message_says_background(self):
        for words, want in (('זה למקררים ברקע', 'background'), ('זה למקררים', 'picture')):
            got = OP.read(words, 1, self.PLACES, model(('מקררים', None, 'background')))
            self.assertEqual(got['groups'][0]['mode'], want, words)

    def test_a_button_sends_the_listed_name_and_it_is_taken_as_that_place(self):
        names_ = ['ספגטי בולונז', 'A new area for kids', 'אזור חדש לילדים', 'ספגטי']
        for choice in names_:
            with self.subTest(choice):
                self.assertEqual(OP.answer_of(choice, names_, places_of(*names_)), {'place': choice, 'new': False})

    def test_the_open_question_is_answered_by_a_click_a_number_a_name_or_the_way_out(self):
        choices = ['ספגטי בולונז', 'לזניה']
        places = places_of(*choices)
        for said_, want in (('2', 'לזניה'), ('1.', 'ספגטי בולונז'), ('לזניה', 'לזניה')):
            self.assertEqual(OP.answer_of(said_, choices, places), {'place': want, 'new': False}, said_)
        for lang in ('he', 'en', 'ar'):
            self.assertEqual(OP.answer_of(OP.cancel_words(lang), choices, places), {'cancel': True})
        for other in ('0', '3', 'המחיר של לזניה הוא 70', 'הכתובת הרצל 5 חיפה', 'תתחיל לבנות', 'ללזניה', ''):
            self.assertIsNone(OP.answer_of(other, choices, places), other)


class TheSentences(unittest.TestCase):
    """The adversarial inputs, with the model scripted to read each one right: they come out right or are asked. A model
    that places everything anyway is still stopped where code can check (a refusal, a swapped order)."""

    def test_right_or_asked(self):
        from tests.own_pictures_sentences import SENTENCES, SITE_PLACES
        asked = []
        for words, count, want, *quotes in SENTENCES:
            quoted = quotes[0] if quotes else [words.strip()] * count
            answers = [None if w is None else '?' if w == '?' else (w, q) for w, q in zip(want, quoted)]
            got = OP.read(words, count, SITE_PLACES, model(*answers))
            placed = {n: g['place'] for g in got['groups'] for n in g['pictures']}
            with self.subTest(words):
                if words.strip() in {p['name'] for p in SITE_PLACES}:
                    self.assertEqual(placed, dict(enumerate(want, 1)))
                    continue
                for n, w in enumerate(want, 1):
                    if w in (None, '?'):
                        self.assertNotIn(n, placed)
                    elif n not in got['unsure']:
                        self.assertEqual(placed.get(n), w.lstrip('+'), got)
            if any(w not in (None, '?') and n not in placed for n, w in enumerate(want, 1)):
                asked.append(words)
        self.assertEqual(asked, ASKED_THOUGH_RIGHT)

    def test_a_refusal_stops_a_model_that_places_anyway(self):
        from tests.own_pictures_sentences import SENTENCES, SITE_PLACES
        refusals = [s for s in SENTENCES if s[2] == [None] and OP._REFUSALS & set(
            w for t in OP.words(s[0]) for w in (t, t[1:] if t[:1] in 'וש' else t))]
        self.assertGreaterEqual(len(refusals), 12)
        for words, count, *_ in refusals:
            with self.subTest(words):
                got = OP.read(words, count, SITE_PLACES, model(('גלריה', None)))
                self.assertEqual(outcome(got), ('ask', [1]))


class ThePage(unittest.TestCase):
    def put(self, key, words, place, n=1):
        before = repo(SITES[key])
        planned = plan(before, words, atts(n), (place, None))
        self.assertEqual(planned['status'], 'ok', planned)
        items = OC.pictures({'project': 'p', 'items': planned['items']}, loader())
        after, missing = PG.apply(before, items)
        self.assertEqual(missing, [])
        return before, after, items

    def test_every_business_gets_the_picture_at_its_place_and_nothing_else_changes(self):
        for key, words, want in PLAIN:
            with self.subTest(words=words):
                before, after, items = self.put(key, words, want[0])
                self.assertEqual(PG.problems(after, items), [])
                [node] = PG._spots_of(after['public/index.html'], want[0])
                [img] = [i for i in node.walk() if i.tag == 'img']
                self.assertEqual(img.attrs['alt'], want[0])
                self.assertEqual(img.attrs['data-148-asset'], items[0]['asset_id'])
                page = after['public/index.html']
                self.assertEqual(PG.without_own(page), before['public/index.html'])          # only what was added
                changed = {p for p in after if before.get(p) != after[p]}
                self.assertEqual(changed, {'public/index.html', items[0]['file'], PG.RECORDS})

    def test_the_file_is_converted_without_the_cameras_metadata(self):
        data = jpeg_with_exif()
        it = PG.item(data, 'image/jpeg', attachment='att_' + '1' * 32, place='לזניה')
        self.assertIn(b'SecretCamera', data)
        self.assertNotIn(b'SecretCamera', it['data'])
        self.assertLessEqual(max(it['width'], it['height']), 1024)

    def test_replace_keeps_the_record_and_old_bytes_stay_for_the_old_version(self):
        before, first, items = self.put('restaurant', 'התמונה הזאת זה לזניה', 'לזניה')
        planned = plan(first, 'תחליף את התמונה של לזניה בזאת', [attachment(2, PHOTOS[1])], ('לזניה', None))
        self.assertEqual((planned['status'], planned['plain']), ('ok', True), planned)
        again = OC.pictures({'project': 'p', 'items': planned['items']}, loader())
        second, _ = PG.apply(first, again)
        [node] = PG._spots_of(second['public/index.html'], 'לזניה')
        [img] = [i for i in node.walk() if i.tag == 'img']
        self.assertEqual(img.attrs['data-148-asset'], items[0]['asset_id'])
        self.assertEqual(PG.problems(second, again), [])
        self.assertEqual(second[items[0]['file']], first[items[0]['file']])
        self.assertEqual(second['public/styles.css'], before['public/styles.css'])

    def test_adding_beside_one_that_is_there_keeps_both(self):
        _, first, items = self.put('blog', 'התמונה מטייוואן', 'טייוואן')
        planned = plan(first, 'תוסיף גם את התמונה הזאת לטייוואן', [attachment(2, PHOTOS[1])], ('טייוואן', None))
        more = OC.pictures({'project': 'p', 'items': planned['items']}, loader())
        second, _ = PG.apply(first, more)
        self.assertEqual(PG.problems(second, items + more), [])

    def test_a_new_part_is_added_and_a_missing_one_is_not_invented(self):
        before = repo(SITES['blog'])
        it = PG.item(PHOTOS[0], 'image/png', attachment='att_' + '1' * 32, place='דובאי', new=True)
        after, missing = PG.apply(before, [it])
        self.assertEqual(missing, [])
        self.assertEqual(PG.problems(after, [it]), [])
        gone = PG.item(PHOTOS[0], 'image/png', attachment='att_' + '1' * 32, place='דובאי')
        after, missing = PG.apply(before, [gone])
        self.assertEqual((after, missing), (before, [gone]))

    def test_a_missing_or_hidden_or_swapped_picture_fails_loudly(self):
        _, after, items = self.put('restaurant', 'התמונה הזאת זה לזניה', 'לזניה')
        page, path = after['public/index.html'], items[0]['file']
        broken = [{**after, 'public/index.html': SITES['restaurant']},
                  {k: v for k, v in after.items() if k != path},
                  {**after, path: RA.envelope(PG.item(PHOTOS[1], 'image/png', attachment='x', place='p')['data'], items[0]['mime'])},
                  {**after, 'public/index.html': page.replace('alt="לזניה"', 'alt=""')},
                  {**after, 'public/index.html': page.replace('object-fit:cover', 'object-fit:cover;display:none')}]
        for i, bad in enumerate(broken):
            with self.subTest(i):
                self.assertTrue(PG.problems(bad, items))
        inner = SimpleNamespace(execute=lambda **k: ExecutionReport(True, (), ''))
        report = PG.PicturesExecutor(inner, items).execute(repository=broken[0], spec=None)
        self.assertFalse(report.passed)
        self.assertEqual(report.failures[0].acceptance_id, PG.ACCEPTANCE_ID)

    def test_the_engines_record_of_assets_is_kept_up(self):
        before = {**repo(SITES['blog']), PG.PROJECT: json.dumps({'site': {'assets': [{'id': 'a1', 'file': 'x'}]}})}
        it = PG.item(PHOTOS[0], 'image/png', attachment='att_' + '1' * 32, place='טייוואן')
        after, _ = PG.apply(before, [it])
        assets = json.loads(after[PG.PROJECT])['site']['assets']
        self.assertEqual([a['id'] for a in assets], ['a1', it['asset_id']])
        self.assertEqual((assets[1]['source'], assets[1]['alt'], assets[1]['sha256']), ('uploaded', 'טייוואן', it['sha256']))

    def test_the_real_library_page(self):
        from tests.test_site_content_render import render
        page = render()[0]
        office = next(p['name'] for p in PG.page_places(repo(page)) if p['name'] == 'שיחת ייעוץ')
        planned = plan(repo(page), 'התמונה הזאת זה לעמוד על המשרד', atts(), (office, None))
        self.assertEqual(planned['status'], 'ok', planned)
        items = OC.pictures({'project': 'p', 'items': planned['items']}, loader())
        after, missing = PG.apply(repo(page), items)
        self.assertEqual((missing, PG.problems(after, items)), ([], []))
        self.assertEqual(PG.without_own(after['public/index.html']), page)


class _Boom:
    """Any model road the plain swap must not take."""

    def __getattr__(self, name):
        raise AssertionError(f'a model road was used: {name}')

    def classify(self, **_):
        raise AssertionError('the change classifier was asked')


class TheChange(unittest.TestCase):
    def engine(self, executor=None, **over):
        from omni_prod.modification_engine import CandidateModificationEngine
        ran = executor or SimpleNamespace(execute=lambda **k: ExecutionReport(True, (), ''))
        engine = CandidateModificationEngine(classifier=_Boom(), repairer=_Boom(), executor=ran, evolver=_Boom(),
                                             own_loader=loader(), user_id=OWNER, quality_fn=None, security_fn=None,
                                             rights_engine=None, **over)
        engine._evaluate_gates = lambda **k: SimpleNamespace(passed=k['report'].passed, blocking_gate='verification',
                                                             detail='x', preview_allowed=True)
        return engine

    def run_change(self, engine, words='התמונה הזאת זה לזניה', before=None, rest=()):
        from omni_prod.product_spec import ProductSpec
        before = before or repo(SITES['restaurant'])
        planned = plan(before, words, atts(), ('לזניה', None), rest=rest)
        followup = OC.followup_of(words, 'p', planned)
        spec = ProductSpec.from_dict({'title': 'T', 'summary': 's', 'stack': ['static'],
                                      'requirements': [{'id': 'R1', 'text': 'menu'}],
                                      'acceptance': [{'id': 'A1', 'requirement_id': 'R1', 'text': 'menu'}]})
        with mock.patch.dict('os.environ', ON):
            return before, engine.propose(spec=spec, repository=before, followup=followup, target_markets=(),
                                          rights_evidence=())

    def test_a_plain_swap_asks_no_model_and_is_not_billed(self):
        before, out = self.run_change(self.engine())
        self.assertEqual((out.status, out.billable, out.kind), ('ready_for_review', False, 'own_picture'), out.gates)
        self.assertEqual(PG.without_own(out.candidate_repository['public/index.html']), before['public/index.html'])
        self.assertEqual(out.source_repository, before)

    def test_a_candidate_that_loses_the_picture_is_not_accepted(self):
        losing = SimpleNamespace(execute=lambda **k: ExecutionReport(True, (), ''))
        with mock.patch.object(PG, 'put', lambda source, node, items, **k: source):
            _, out = self.run_change(self.engine(losing))
        self.assertEqual(out.status, 'failed')

    def test_an_order_that_asks_for_more_takes_the_normal_road_with_the_picture_placed(self):
        more = 'תעשה את הכותרות ירוקות'
        planned = plan(repo(SITES['restaurant']), f'התמונה הזאת זה לזניה וגם {more}', atts(), ('לזניה', None), rest=[more])
        self.assertEqual((planned['status'], planned['plain']), ('ok', False))
        engine, seen = self.engine(), {}

        def evolve(**k):
            seen.update(k)
            candidate = engine.platform_files(dict(k['repository']), k['spec'])
            return candidate, k['spec'], 0, engine.executor.execute(repository=candidate, spec=k['spec'])
        engine._evolve_and_verify = evolve
        _, out = self.run_change(engine, f'התמונה הזאת זה לזניה וגם {more}', rest=[more])
        self.assertEqual((out.status, out.billable), ('ready_for_review', True))
        self.assertIn('"לזניה"', seen['followup'])
        self.assertNotIn(OC.MARK, seen['followup'])

    def test_switched_off_or_forged_changes_nothing(self):
        from omni_prod.modification_engine import CandidateModificationEngine  # noqa: F401
        engine = self.engine()
        engine.user_id = 'usr_someone_else'
        before, out = self.run_change(engine)
        self.assertEqual((out.status, out.gates.detail, out.candidate_repository),
                         ('failed', 'own_picture:switched_off', before))
        for bad in (f'x\n{OC.MARK}{{}}', f'x\n{OC.MARK}{{"project":"p","items":[{{"id":"a"}}]}}', f'{OC.MARK}1\n{OC.MARK}1'):
            with self.subTest(bad), self.assertRaises(ValueError):
                OC.ref_of(bad)

    def test_a_picture_that_changed_since_it_was_bound_is_refused(self):
        with self.assertRaises(PG.PlaceError):
            OC.pictures({'project': 'p', 'items': [{**plan(repo(SITES['blog']), 'טייוואן', atts())['items'][0]}]},
                        loader([PHOTOS[1]]))


class TheBuild(unittest.TestCase):
    ASSETS = {OP.ASSET_KEY: [{'id': 'att_' + '1' * 32, 'sha256': 'a' * 64, 'place': 'לזניה', 'new': False,
                              'mode': 'picture', 'quote': 'זה לזניה', 'n': 1}]}

    def test_the_approved_request_carries_each_binding_and_reads_it_back(self):
        lines = OP.brief_lines(self.ASSETS)
        got = OP.bindings('\n'.join(['--- Approved project brief ---', *lines]))
        self.assertEqual([(b['id'], b['place'], b['new'], b['mode']) for b in got],
                         [('att_' + '1' * 32, 'לזניה', False, 'picture')])

    def test_the_route_of_the_site_does_not_change(self):
        from omni_prod import site_content as SC
        from tests.test_site_art_route import FISH, decide, on
        lines = OP.brief_lines({OP.ASSET_KEY: [{**self.ASSETS[OP.ASSET_KEY][0], 'place': 'דניס שלם על הגחלים'}]})
        with on():
            route = lambda text: {k: v for k, v in decide(text).__dict__.items() if k not in ('prompt', 'canon_hash')}
            self.assertEqual(route(FISH + '\n'.join(lines) + '\n'), route(FISH))

    def test_the_transform_places_repairs_and_hides_from_the_model(self):
        it = PG.item(PHOTOS[0], 'image/png', attachment='att_' + '1' * 32, place='לזניה')
        transform = PG.Transform(None, [it])
        once = transform(repo(SITES['restaurant']))
        self.assertEqual(transform(once), once)
        self.assertEqual(PG.problems(once, [it]), [])
        seen = transform.redact(once)
        self.assertEqual(seen, repo(SITES['restaurant']))
        self.assertEqual(PG.problems(transform(seen), [it]), [])

    def built(self, place, pages=None):
        it = PG.item(PHOTOS[0], 'image/png', attachment='att_' + '1' * 32, place=place)
        inner = SimpleNamespace(execute=lambda **k: ExecutionReport(True, (), ''))
        engine = SimpleNamespace(core=SimpleNamespace(executor=inner, repository_transform=None))
        engine.core.repository_transform = transform = OB._InBuild(None, [it])
        engine.core.executor = PG.PicturesExecutor(inner, [it], transform)
        engine.core.own_picture_items = [it]
        out = transform(repo(SITES['restaurant']) if pages is None else pages)
        return engine, transform, it, out

    def test_a_place_the_build_left_out_gets_its_own_section_under_the_customers_words(self):
        for place in ('קינוחים מהבית', 'the big family table we made for our grandmother last year'):   # the second: no heading rule reads it
            with self.subTest(place):
                engine, transform, it, out = self.built(place)
                page = out['public/index.html']
                self.assertEqual(page.count(f'<h2 dir="auto">{place}</h2>'), 1)
                self.assertEqual(PG.problems(out, [it]), [])
                self.assertTrue(engine.core.executor.execute(repository=out, spec=None).passed)
                self.assertEqual(transform(out), out)                                                     # once, not once a repair
                self.assertEqual(transform.redact(out), repo(SITES['restaurant']))                        # no model reads it
                self.assertEqual(transform(transform.redact(out)), out)
                self.assertEqual(OB.evidence(engine, out),
                                 {'own_pictures': {'placed': 1, 'own_sections': [place], 'not_placed': []}})

    def test_only_a_picture_that_cannot_be_placed_is_reported_and_the_build_goes_on(self):
        engine, transform, it, out = self.built('לזניה', pages={'main.py': 'print(1)\n'})                      # no page at all
        self.assertTrue(engine.core.executor.execute(repository=out, spec=None).passed)
        self.assertEqual(OB.evidence(engine, out), {'own_pictures': {'placed': 0, 'own_sections': [], 'not_placed': ['לזניה']}})
        # a picture that has a place and is not shown there still fails: only the impossible one is let through
        engine, transform, it, out = self.built('לזניה')
        self.assertFalse(engine.core.executor.execute(repository=repo(SITES['restaurant']), spec=None).passed)
        self.assertEqual(OB.evidence(SimpleNamespace(core=SimpleNamespace()), out), {})

    def test_the_built_evidence_carries_it(self):
        from omni_prod import worker_tasks as WT
        engine, _, _, out = self.built('לזניה')
        self.assertEqual(WT._own_pictures_evidence(engine, out)['own_pictures']['placed'], 1)
        source = (Path(WT.__file__)).read_text(encoding='utf-8')
        self.assertIn("**_own_pictures_evidence(engine, getattr(result, 'repository', None)),", source)

    def test_no_picture_is_bought_for_a_place_that_has_the_customers(self):
        from tests.test_site_art_items import engine, run
        eng = engine(story_open=True)
        eng.core.own_picture_places = ('Sourdough bread',)
        r = run(eng=eng)
        asked = json.dumps(r.t.bodies)
        self.assertNotIn('Sourdough bread', asked)
        self.assertIn('Birthday cakes', asked)
        self.assertNotIn('service1', r.sheet.images)


class TheConversationBeforeTheBuild(unittest.TestCase):
    """The real ConversationSupervisor.turn (the in-memory stores stand in for SQL only)."""

    def reads(self, *answers, **over):
        return mock.patch.object(OP, 'chooser', lambda *a, **k: model(*answers, **over))

    def turn(self, s, words, n=0, account=OWNER):
        return s.turn(project_id='p', account_id=account, message=words, lang='he',
                      attachments=[{**a, 'width': 900} for a in atts(n)] if n else [])

    def conversation(self):
        s, briefs = self.fresh()
        with mock.patch.dict('os.environ', ON):
            self.turn(s, 'אתר למסעדה. תפריט:\nספגטי אליו אוליו 52 ₪\nספגטי בולונז 58 ₪\nלזניה 64 ₪')
        return s, briefs

    def fresh(self):
        from omni_prod.conversation.store import MemoryConversationStore
        from omni_prod.conversation.supervisor import ConversationSupervisor
        from tests.test_conversation_os import MemoryBriefs
        briefs = MemoryBriefs()
        return ConversationSupervisor(briefs=briefs, store=MemoryConversationStore()), briefs

    def assets(self, briefs):
        return briefs.latest('p').brief.assets

    def test_the_words_with_the_picture_bind_it_to_the_place(self):
        s, briefs = self.conversation()
        with mock.patch.dict('os.environ', ON), self.reads(('ספגטי אליו אוליו', None)):
            t = self.turn(s, 'התמונה הזאת זה ספגטי אליו אוליו', 1)
        [row] = self.assets(briefs)[OP.ASSET_KEY]
        self.assertEqual((row['id'], row['place']), (atts()[0]['id'], 'ספגטי אליו אוליו'))
        self.assertIn('ספגטי אליו אוליו', t.reply)
        self.assertIsNone(self.assets(briefs).get('image'))              # not asked about as a main image too

    def test_an_unclear_place_is_asked_and_the_answer_in_chat_binds_it(self):
        s, briefs = self.conversation()
        with mock.patch.dict('os.environ', ON):
            t = self.turn(s, 'זאת מנת הספגטי', 1)
            self.assertNotIn(OP.ASSET_KEY, self.assets(briefs))
            self.assertIn('ספגטי בולונז', t.reply)
            choices = [a['choice'] for a in t.actions if a['type'] == 'picture_place']
            self.assertEqual(choices, self.assets(briefs)[OP.PENDING_KEY]['choices'] + [OP.cancel_words('he')])   # and a way out
            self.turn(s, 'ספגטי בולונז')
        [row] = self.assets(briefs)[OP.ASSET_KEY]
        self.assertEqual(row['place'], 'ספגטי בולונז')
        self.assertNotIn(OP.PENDING_KEY, self.assets(briefs))

    def test_the_first_message_can_carry_the_picture(self):
        s, briefs = self.fresh()
        with mock.patch.dict('os.environ', ON), self.reads(('לזניה', 'התמונה הזאת זה לזניה')):
            self.turn(s, 'אתר למסעדה. תפריט:\nלזניה 64 ₪\nטירמיסו 30 ₪\nהתמונה הזאת זה לזניה', 1)
        self.assertEqual([r['place'] for r in self.assets(briefs)[OP.ASSET_KEY]], ['לזניה'])

    def test_off_or_another_account_is_as_before(self):
        import os
        for env, account in (({}, OWNER), (ON, 'usr_someone_else')):
            with self.subTest(env=env, account=account):
                s, briefs = self.conversation()
                with mock.patch.dict('os.environ', env):
                    if not env:
                        os.environ.pop('OMNI_OWN_PICTURES', None)
                    self.turn(s, 'התמונה הזאת זה לזניה', 1, account=account)
                self.assertNotIn(OP.ASSET_KEY, self.assets(briefs))
                self.assertNotIn(OP.PENDING_KEY, self.assets(briefs))

    def test_after_a_version_the_words_and_the_picture_are_offered_as_a_change(self):
        s, _ = self.conversation()
        s.context = lambda project_id: {'latest_version_id': 'v1'}
        with mock.patch.dict('os.environ', ON):
            t = self.turn(s, 'זאת הלזניה', 1)
        [offer] = [a for a in t.actions if a['type'] == 'confirm_modification']
        self.assertEqual((offer['request'], offer['attachment_ids']), ('זאת הלזניה', [atts()[0]['id']]))


if __name__ == '__main__':
    unittest.main()
