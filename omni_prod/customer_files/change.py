"""A change to a version that exists (customer_files). Code places the customer's files; no model ever sees them.

The API writes a mark into the change's text; the worker reads it:

* plain (the card's button, or a message that only asks to put a file in or take it off): the files as the customer chose
  them now replace whatever the version carried -- also removing them. No model writes, no credits, a candidate to accept
  or reject.
* a message that asks for more: the normal change road, on the site without the files; they are put back by code.

A typed message is understood by one small model call, the same one that reads where the customer's own pictures go
(own_pictures.read); code only checks its quotes. No list of words decides anything; without an answer the customer is
asked.

Every other change of a version that carries files takes the same road: the model and the checks see the site with one
comment where the section was, and the section and the files are put back exactly as they were. The mark is the
server's: a customer's text that holds it is refused by the API."""
from __future__ import annotations

import hashlib
import json
import logging
import re

from . import site as S
from ..repository_assets import CUSTOMER_FILE

_LOG = logging.getLogger(__name__)
MARK = '148ai-customer-files:'
_SIGNED = re.compile(r'<section data-148ai-files="([0-9a-f]*)"')
SENTENCES = {
    'no_loader': ('הקבצים עוד לא מחוברים בשרת הזה.', 'Files are not connected on this server.', 'الملفات غير متصلة على هذا الخادم.'),
    'nothing_to_change': ('האתר כבר מציג את הקבצים כפי שבחרתם. לא שיניתי כלום.',
                          'The site already shows the files as you chose them. Nothing was changed.',
                          'الموقع يعرض الملفات كما اخترتم. لم أغيّر شيئًا.'),
    'no_page': ('אין באתר עמוד שאפשר להוסיף אליו קובץ. לא שיניתי כלום.',
                'This site has no page a file can be added to. Nothing was changed.',
                'لا توجد في الموقع صفحة يمكن إضافة ملف إليها. لم أغيّر شيئًا.'),
    'server': ('סוג האתר הזה עדיין לא מגיש קבצים. לא שיניתי כלום.',
               'This kind of site cannot serve files yet. Nothing was changed.',
               'هذا النوع من المواقع لا يقدّم الملفات بعد. لم أغيّر شيئًا.'),
    'unreadable': ('לא הצלחתי להכין את הקובץ. לא שיניתי כלום. בדקו את כרטיס הקובץ.',
                   'I could not prepare the file. Nothing was changed. Look at the file card.',
                   'لم أستطع تجهيز الملف. لم أغيّر شيئًا. راجعوا بطاقة الملف.'),
    'pending': ('יש כבר עדכון קבצים שמחכה. אשרו או דחו אותו קודם.', 'A files update is already waiting. Accept or reject it first.',
                'هناك تحديث ملفات بانتظاركم. وافقوا عليه أو ارفضوه أولًا.'),
    'approve_first': ('כדי שהקובץ ייכנס לאתר, אשרו אותו קודם בכרטיס שלו. זה בלי חיוב.',
                      'To put the file in the site, approve it on its card first. It costs nothing.',
                      'لإدخال الملف إلى الموقع وافقوا عليه أولًا في بطاقته. بدون تكلفة.'),
    'which': ('לא הייתי בטוח מה לעשות עם הקבצים, ולכן לא שיניתי כלום. מה תרצו?',
              'I was not sure what to do with the files, so nothing was changed. What would you like?',
              'لم أكن متأكدًا ماذا أفعل بالملفات، لذلك لم أغيّر شيئًا. ماذا تريدون؟'),
}


# the two buttons of the question
BUTTONS = {
    'apply': ('לעדכן את הקבצים באתר לפי הכרטיסים (בלי חיוב)', 'Update the files on the site as on their cards (free)',
              'تحديث الملفات في الموقع حسب بطاقاتها (مجانًا)'),
    'keep': ('הבקשה לא על הקבצים, לבצע אותה', 'My request is not about the files, run it', 'طلبي ليس عن الملفات، نفّذوه'),
}


def button(name: str, lang: str) -> str:
    he, en, ar = BUTTONS[name]
    return {'he': he, 'ar': ar}.get(lang, en)


def sentence(code: str, lang: str) -> str:
    he, en, ar = SENTENCES.get(code, SENTENCES['unreadable'])
    return {'he': he, 'ar': ar}.get(lang, en)


def signature(metas: list[dict]) -> str:
    """What the customer chose now, as one value; '' for nothing chosen."""
    chosen = sorted([m['id'], m.get('sha256'), m.get('use'), m.get('place')] for m in metas
                    if m.get('state') == 'ready' and m.get('use'))
    return hashlib.sha256(json.dumps(chosen, sort_keys=True).encode()).hexdigest()[:16] if chosen else ''


def version_signature(repository: dict) -> str:
    """The choice a version shows; '' when it carries no file."""
    for page in S.PAGES:
        found = _SIGNED.search(repository.get(page) or '')
        if found:
            return found[1]
    return ''


def carries_files(repository: dict) -> bool:
    return any(CUSTOMER_FILE.fullmatch(p) for p in repository) or bool(version_signature(repository))


def without_files(repository: dict) -> dict:
    """The site as it is without the customer's files: what a model, a check or another planner reads."""
    return S.Carried({}, []).remove(repository) if carries_files(repository) else repository


def outdated(metas: list[dict], repository: dict) -> bool:
    return signature(metas) != version_signature(repository)


def entries(metas: list[dict], repository: dict) -> list[dict]:
    """The customer's files as the reading is told of them: those uploaded, and a kind the version still shows after its
    file was deleted."""
    shown = {'video': any(CUSTOMER_FILE.fullmatch(p) and p.endswith('.mp4') for p in repository),
             'pdf': bool(version_signature(repository)) and not any(p.endswith('.mp4') for p in repository)
             or any(CUSTOMER_FILE.fullmatch(p) and p.endswith('.pdf') for p in repository)}
    out = [{'id': m['id'], 'kind': m['kind'], 'name': m['name'], 'approved': bool(m.get('use')), 'place': m.get('place') or '',
            'on_site': bool(m.get('use')) and shown[m['kind']]} for m in metas if m.get('state') == 'ready']
    for kind in ('pdf', 'video'):
        if shown[kind] and not any(e['kind'] == kind for e in out):
            out.append({'id': None, 'kind': kind, 'name': kind, 'approved': False, 'place': '', 'on_site': True})
    return out


def is_whole(reading: dict) -> bool:
    """The message holds nothing but what code does with the files and pictures, and courtesy."""
    return reading.get('rest') == [] and not reading.get('loose')


def decide(reading: dict, listed: list[dict], metas: list[dict], repository: dict, plain: bool) -> tuple[str, object]:
    """What the verified reading means: ('pass', None) -- nothing asked of the files; ('files', [ids to take off]) --
    code places them; ('say', code) -- the customer is told and nothing is admitted or billed. `plain`: the message
    asks nothing else. No word is looked at here."""
    answers = reading.get('files')
    if answers is None or any(a['action'] == 'unsure' for a in answers):
        return 'say', 'which'
    acts = [(listed[a['file'] - 1], a['action']) for a in answers if a['action'] != 'none']
    if not acts:
        return 'pass', None
    if any(action == 'place' and not e['approved'] for e, action in acts):
        return 'say', 'approve_first'
    off = [e['id'] for e, action in acts if action == 'remove' and e['id']]
    after = signature([{**m, 'use': {}} if m['id'] in off else m for m in metas])
    if after == version_signature(repository):
        return ('say', 'nothing_to_change') if plain else ('pass', None)
    return 'files', off


def followup_of(message: str, project_id: str, plain: bool, without=()) -> str:
    ref = {'project': project_id, 'plain': plain, **({'without': list(without)} if without else {})}
    return f'{message.strip()}\n{MARK}{json.dumps(ref, separators=(",", ":"))}'


def carries_mark(text) -> bool:
    return MARK in str(text or '')


def ref_of(followup: str) -> dict:
    """The mark's content; ValueError when it is not the shape the server writes."""
    lines = [ln for ln in str(followup).split('\n') if ln.startswith(MARK)]
    ref = json.loads(lines[0][len(MARK):]) if len(lines) == 1 else None
    if not (isinstance(ref, dict) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}', str(ref.get('project')))
            and isinstance(ref.get('plain'), bool) and isinstance(ref.get('without', []), list)
            and all(re.fullmatch(r'cf_[a-f0-9]{32}', str(i)) for i in ref.get('without', []))):
        raise ValueError('a malformed customer-files mark')
    return ref


def is_plain_mark(followup: str) -> bool:
    try:
        return ref_of(followup)['plain']
    except ValueError:
        return False                    # malformed: refused on the other road


def words_of(followup: str) -> str:
    return '\n'.join(ln for ln in str(followup).split('\n') if not ln.startswith(MARK)).strip()


class Kept:
    """The files a version carries, out of the way while it is changed."""

    def __init__(self, repository: dict):
        self.files = {p: t for p, t in repository.items() if CUSTOMER_FILE.fullmatch(p)}
        self.blocks = {page: S._BLOCK.findall(repository[page]) for page in S.PAGES if page in repository}

    def remove(self, repository: dict) -> dict:
        out = S.Carried({}, []).remove({**repository, **{
            page: S._BLOCK.sub(self._marks(), repository[page]) for page in S.PAGES if page in repository}})
        return out

    def _marks(self):
        count = iter(range(1000))
        return lambda _: f'<!-- 148ai-files-kept:{next(count)} -->\n'

    def place(self, repository: dict) -> dict:
        out = {p: t for p, t in repository.items() if not CUSTOMER_FILE.fullmatch(p)}
        for page, blocks in self.blocks.items():
            if page not in out:
                continue
            text = out[page]
            for n, block in enumerate(blocks):
                mark = f'<!-- 148ai-files-kept:{n} -->\n'
                if mark not in text:                        # the change dropped the comment: at the end of the page
                    end = re.search(r'</main\s*>|<footer\b|</body\s*>', text, re.I)
                    at = end.start() if end else len(text)
                    text = text[:at] + mark + text[at:]
                text = text.replace(mark, block, 1)
            if any(p.endswith('.mp4') for p in self.files):
                text = text.replace(S._NO_MEDIA, S._OWN_MEDIA, 1)
            out[page] = text
        if self.files:
            if 'app.py' not in out or S._APP_MARK not in out['app.py']:
                raise S.FileError('server', 'the changed site no longer serves the customer\'s files')
            out['app.py'] = S._server(out['app.py'], add=True)
            out.update(self.files)
        return out
