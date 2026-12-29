"""The screen of a customer's understood picture (omni_prod/picture_understanding.py): the notice beside the upload, the words that go with it, and the control that corrects it.

app.js and visual-edit.js as shipped, their own functions run by node over a small stand-in for the page (no browser, no network): what is sent is what `api` / `sendChat` got."""
import json
import re
import subprocess
import unittest
from pathlib import Path

ASSETS = Path(__file__).resolve().parents[1] / 'omni_prod' / 'assets'
APP = (ASSETS / 'app.js').read_text(encoding='utf-8')
VE = (ASSETS / 'visual-edit.js').read_text(encoding='utf-8')
PAGE = r'''
const text = n => typeof n === 'string' ? n : (n.kids || []).map(text).join('');
function h(tag, attrs, ...kids) { return { tag, ...attrs, kids: kids.flat(), append(x) { this.kids.push(x); }, replaceChildren(...k) { this.kids = k; } }; }
const all = (n, tag) => typeof n === 'string' ? [] : [...(n.tag === tag ? [n] : []), ...(n.kids || []).flatMap(k => all(k, tag))];
const nodes = {}; const $ = id => nodes[id] || (nodes[id] = h('div', {}));
const pid = () => 'prj_1'; const sent = [];
'''


def tables():
    base = APP[APP.index('const T ='):APP.index('const S =')]
    return '\n'.join([base, *re.findall(r'^Object\.assign\(T\.(?:he|en|ar), \{.*?\}\);$', APP, re.S | re.M), 'function t(k) { return T[S.lang][k]; }'])


def node(*parts):
    done = subprocess.run(['node', '--input-type=module', '-'], input='\n'.join(parts), capture_output=True, text=True, timeout=50)
    assert done.returncode == 0, done.stderr[-1500:]
    return json.loads(done.stdout)


def inner(name):
    """One function of visual-edit.js, as shipped."""
    start = re.search(r'^  (?:async )?function ' + name + r'\(', VE, re.M).start()
    line = VE[start:VE.index('\n', start)]
    return line if line.endswith('}') else VE[start:VE.index('\n  }\n', start) + 4]


def upload(understands, lang='he', pictures=2, words='זה הבן שלי'):
    me = json.dumps({'picture_understanding': True} if understands else {})
    return node(f'const S = {{ lang: {json.dumps(lang)}, me: {me}, projectId: "prj_1" }};', tables(), PAGE,
                'const st = { visit: 0, pending: [] }; const b64 = async () => "AA"; const api = async (url, o) => { sent.push(o.body); return { id: "att_" + sent.length }; };',
                inner('upload'), inner('renderTray'), inner('tell'), inner('uploadPending'),
                f'for (let i = 0; i < {pictures}; i++) st.pending.push({{ url: "u", blob: {{ size: 2048 }} }});',
                'renderTray(); const notice = all($("attachTray"), "p").map(text);',
                f'tell(S.me && S.me.picture_understanding ? {json.dumps(words)} : null); const ids = await uploadPending();',
                'await upload({ size: 1 }, "screenshot", { regions: [] });',
                'console.log(JSON.stringify({ notice, ids, sent }));')


ACTION = {'type': 'fix_picture', 'n': 1, 'attachment_id': 'att_1', 'what': 'צלחת פלאפל', 'kind': 'product', 'role': 'products',
          'kinds': [['product', 'מוצר'], ['place', 'מקום']], 'roles': [['products', 'תמונה באזור המוצרים'], ['gallery', 'תמונה בגלריה']]}


def control(steps, action=None, ok=True):
    fix = APP[APP.index('const pictureEdits = {};'):]
    fix = fix[:fix.index('\n}\n') + 3]
    return node('const S = { lang: "he", me: null };', tables(), PAGE, fix,
                f'const sendChat = async (body, shown, path) => {{ sent.push({{ body, path: path() }}); return {json.dumps(ok)}; }};',
                f'const a = {json.dumps(action or ACTION)}; let box = pictureFix(a, false);',
                'const field = tag => all(box, tag); const [save] = field("button"); const out = { before: save.disabled };',
                steps, 'console.log(JSON.stringify({ ...out, sent, kept: Object.keys(pictureEdits) }));')


class TheUpload(unittest.TestCase):
    def test_the_notice_is_said_and_the_words_go_with_each_picture(self):
        got = upload(True)
        self.assertEqual(got['notice'], ['התמונות נשלחות למודל כדי להבין מה יש בהן.'])
        self.assertEqual([(b.get('said'), b.get('picture'), b.get('of')) for b in got['sent']], [('זה הבן שלי', 1, 2), ('זה הבן שלי', 2, 2), (None, None, None)])      # a screenshot is not a customer's picture
        self.assertEqual(upload(True, 'en', 1)['notice'], ['The picture is sent to the model, to understand what is in it.'])
        self.assertRegex(upload(True, 'ar', 1)['notice'][0], r'[؀-ۿ]')

    def test_another_account_sees_no_notice_and_sends_what_it_sent(self):
        got = upload(False)
        self.assertEqual(got['notice'], [])
        self.assertEqual([sorted(b) for b in got['sent']], [['annotation', 'data_base64', 'kind']] * 3)

    def test_the_words_are_given_before_the_pictures_go_up(self):
        send = APP[APP.index('async function submitText('):]
        self.assertLess(send.index('VE.tell(S.me && S.me.picture_understanding ? text : null)'), send.index('VE.uploadPending('))


class TheCorrection(unittest.TestCase):
    def test_only_what_was_changed_is_sent_to_the_pictures_own_route(self):
        got = control('field("select")[1].onchange({ target: { value: "gallery" } }); out.after = save.disabled; await save.onclick();')
        self.assertEqual((got['before'], got['after']), (True, False))
        self.assertEqual(got['sent'], [{'body': {'role': 'gallery'}, 'path': '/api/v28/projects/prj_1/attachments/att_1/understanding'}])
        self.assertEqual(got['kept'], [])

    def test_what_was_typed_stays_when_it_was_not_taken_or_the_page_is_drawn_again(self):
        got = control('field("input")[0].oninput({ target: { value: "המנה של סבתא" } }); await save.onclick(); box = pictureFix(a, false); out.again = field("input")[0].value;', ok=False)
        self.assertEqual((got['sent'][0]['body'], got['again'], got['kept']), ({'words': 'המנה של סבתא'}, 'המנה של סבתא', ['att_1']))

    def test_an_unclear_role_is_an_open_choice(self):
        got = control('out.first = field("select")[1].kids[0]; out.role = field("select")[1].kids.length;', {**ACTION, 'role': 'unclear'})
        self.assertEqual((got['first']['value'], got['first']['selected'], got['role']), ('', True, 3))


if __name__ == '__main__':
    unittest.main()
