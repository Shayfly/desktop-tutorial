"""A change to a version that exists (customer_files). Code places the customer's files; no model ever sees them.

The API writes a mark into the change's text; the worker reads it:

* plain (the card's button, or a message that only says to put the file): the files as the customer chose them now replace
  whatever the version carried -- also removing them. No model, no credits, a candidate to accept or reject.
* a message that asks for more: the normal change road, on the site without the files; they are put back by code.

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
_ABOUT = re.compile(r'pdf|פי[ -]?די[ -]?אף|סרטון|וידאו|וידיאו|קובץ|קבצים|מסמך|\bvideos?\b|\bfiles?\b|\bclip\b|فيديو|ملف', re.I)
_REMOVE = re.compile(r'תוריד|להוריד|תסיר|להסיר|תמחק|למחוק|הסר\b|מחק\b|\bremove\b|\bdelete\b|احذف|أزل|ازل', re.I)
_FILLER = frozenset((
    'תוסיף תוסיפי תוסיפו להוסיף הוסף תכניס להכניס הכנס תשים שים לשים תשימו תעלה להעלות העלה עדכן תעדכן לעדכן תציג להציג '
    'את שלי שלנו של על ב ל עם בבקשה תודה לאתר אתר באתר דף בדף עמוד בעמוד אזור באזור בסוף בתחילת למעלה למטה סוף תחילת '
    'pdf פי די אף סרטון וידאו וידיאו קובץ קבצים מסמך תפריט הזה הזאת זה זו גם אותו אותה אותם רוצה אני שהעליתי העליתי '
    'add put insert upload update show the a an my our file files video videos menu document clip to on in of at site '
    'website page please thanks end top bottom section it this that i want uploaded '
    'أضف اضف ضع الملف ملف الفيديو فيديو في على الى إلى الموقع موقع من فضلك قسم').split())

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
    'use_the_card': ('הקובץ כבר באתר, והבינה המלאכותית לא רואה אותו ולא יכולה לשנות אותו. מקום וטקסט משנים בכרטיס הקובץ, '
                     'הסרה במחיקה שם, ואז "להכניס לאתר עכשיו" (בלי חיוב). לשינוי אחר, כתבו אותו בלי להזכיר את הקובץ.',
                     'The file is already on the site, and the AI does not see it and cannot change it. Change its place or text '
                     'on its card, or delete it there, then "Put it in the site now" (free). For another change, write it '
                     'without naming the file.',
                     'الملف موجود في الموقع، والذكاء الاصطناعي لا يراه ولا يستطيع تغييره. غيّروا مكانه أو نصه في بطاقته أو احذفوه '
                     'هناك ثم اضغطوا "إدخاله إلى الموقع الآن" (مجانًا). لتغيير آخر اكتبوه دون ذكر الملف.'),
}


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
    return S.Carried({}, []).remove(repository)


def outdated(metas: list[dict], repository: dict) -> bool:
    return signature(metas) != version_signature(repository)


def is_plain(message: str, metas: list[dict]) -> bool:
    """True when the message only says to put the customer's file in the site."""
    named = {w for m in metas for w in re.findall(r'\w+', f'{m.get("name", "")} {m.get("place", "")}'.casefold())}
    left = 0
    for word in re.findall(r'\w+', str(message or '').casefold()):
        forms = {word} | ({word[1:], word[2:]} if word[:1] in 'הובלמש' else set())
        left += not (word.isdigit() or forms & (_FILLER | named))
    return left <= 1


def route(message: str, metas: list[dict], repository: dict) -> tuple[str, str]:
    """What a typed change means for the files: ('pass', '') -- nothing; ('files', 'plain'|'more') -- code places them;
    ('say', code) -- the customer is told, and nothing is admitted or billed."""
    ready = [m for m in metas if m.get('state') == 'ready']
    names = [m['name'].rsplit('.', 1)[0].casefold() for m in ready]
    low = str(message or '').casefold()
    if not ready and not carries_files(repository):
        return 'pass', ''
    if not (_ABOUT.search(low) or any(len(n) >= 3 and n in low for n in names)):
        return 'pass', ''
    if outdated(metas, repository):
        return 'files', 'plain' if is_plain(message, ready) else 'more'
    if carries_files(repository):
        return 'say', 'use_the_card'
    if ready and is_plain(message, ready) and not _REMOVE.search(low):
        return 'say', 'approve_first'
    return 'pass', ''


def followup_of(message: str, project_id: str, plain: bool) -> str:
    ref = {'project': project_id, 'plain': plain}
    return f'{message.strip()[:4000]}\n{MARK}{json.dumps(ref, separators=(",", ":"))}'


def carries_mark(text) -> bool:
    return MARK in str(text or '')


def ref_of(followup: str) -> dict:
    """The mark's content; ValueError when it is not the shape the server writes."""
    lines = [ln for ln in str(followup).split('\n') if ln.startswith(MARK)]
    ref = json.loads(lines[0][len(MARK):]) if len(lines) == 1 else None
    if not (isinstance(ref, dict) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}', str(ref.get('project')))
            and isinstance(ref.get('plain'), bool)):
        raise ValueError('a malformed customer-files mark')
    return ref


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
