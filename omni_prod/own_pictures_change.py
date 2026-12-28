"""A change after the build that puts the customer's own pictures at named places (own_pictures.py).

The API decides the places against the stored pages of the version and writes a mark into the change's text; the worker
reads the mark, reads each picture again owner-checked (the same digest), and:

  * pictures only, every place on the pages: the platform changes just those parts (own_pictures_page). No model writes
    anything; the change costs no credits and is not billed; everything else is byte for byte.
  * a new place, or a message that asks for more: the normal change road, with the pictures put at their places by the
    platform after every candidate, and checked there.

Either way the result is a candidate version to accept or reject. The mark is the server's: a customer's text that holds
it is refused by the API, and a forged one could only name the customer's own attachments.
"""
from __future__ import annotations

import json
import re

from . import own_pictures as OP
from . import own_pictures_page as PG

MARK = '148ai-own-picture:'
_REPLACE = re.compile(r'תחליף|תחליפי|תחליפו|להחליף|החלף|החליפו|במקום|\breplace\b|\bswap\b|\binstead\b|استبدل|بدل|مكان', re.I)
_ADD = re.compile(r'תוסיף|תוסיפי|תוסיפו|להוסיף|הוסף|גם את|\badd\b|\balso\b|أضف|اضف', re.I)
# words that only say "this picture, there": no trade, product or kind of business is here
_FILLER = frozenset(OP.words(
    'את התמונה התמונות תמונה תמונות הזאת הזו הזה האלה אלה אלו זה זו זאת שלי שלה שלו של על ב ל עם בבקשה תודה כאן לשם פה '
    'תחליף תחליפי תחליפו להחליף החלף תשים תשימי שימו לשים תוסיף תוסיפי הוסף להוסיף במקום בזאת בזו בזה היא הוא הן הם '
    'אזור האזור באזור לאזור איזור קטגוריה קטגוריית מנה מנת במנה למנה עמוד בעמוד תשייך שייך שייכת הולכת הולך לתוך לך לי '
    'אותה אותו אותן רוצה אני תעלה העלה ו גם הבאה הבאות האחרונה חדשה חדש רקע כרקע ברקע '
    'this these that the a an of on in to for with my our please thanks picture pictures photo photos image images one ones '
    'replace swap put add change goes go belongs is are it them here there area section page dish product item instead new '
    'and also as background هذه هذا الصورة الصور صورة صور في على الى من قسم ضع أضف استبدل بدل هي هو لي من فضلك'))


def is_plain(message: str, places: list[str]) -> bool:
    """True when the message says only which picture goes where."""
    named = {w for p in places for w in OP.words(p)}
    left = []
    for w in OP.words(message):
        forms = OP._variants(w)
        if not (w.isdigit() or forms & _FILLER or any(f in named or any(OP._one_typo(f, n) for n in named) for f in forms)):
            left.append(w)
    return len(left) <= 2


def operation(message: str) -> str:
    if _REPLACE.search(message or ''):
        return 'replace'
    return 'add' if _ADD.search(message or '') else 'auto'


def plan(repository: dict, message: str, attachments: list[dict], *, choose=None, picked: str | None = None) -> dict:
    """{'status': 'pass'} -- not about places: the change road as before;
    {'status': 'ask', 'question_count', 'choices'} -- the customer is asked;
    {'status': 'ok', 'items': [...], 'plain': bool}."""
    images = [a for a in attachments if a.get('kind', 'image') == 'image']
    if not images or len(images) != len(attachments) or not PG.pages(repository):
        return {'status': 'pass'}                       # a screenshot, or a product with no page of its own
    places = PG.page_places(repository)
    if picked:
        if not any(OP.same_name(picked, p['name']) for p in places):
            raise ValueError('the chosen place is not one of the site\'s places')
        status, got = 'ok', [{'pictures': list(range(1, len(images) + 1)), 'place': picked, 'new': False,
                             'mode': 'picture', 'quote': message}]
    else:
        status, got = OP.resolve(message, len(images), places, choose)
    if status == 'pass':
        return {'status': 'pass'}
    if status == 'ask':
        return {'status': 'ask', 'count': len(images), 'choices': [p['name'] for p in got][:40]}
    said = operation(message)
    items = []
    for g in got:
        for i in g['pictures']:
            a = images[i - 1]
            items.append({'id': a['id'], 'sha256': a['sha256'], 'place': g['place'], 'new': g['new'], 'mode': g['mode'],
                          'op': said})
    for it in items:                                    # said neither way: one picture for one that is there takes its place
        if it['op'] == 'auto':
            same = [x for x in items if OP.key(x['place']) == OP.key(it['place'])]
            shown = [len(PG.content_pictures(n)) for p in PG.pages(repository) for n in PG._spots_of(repository[p], it['place'])]
            it['op'] = 'replace' if len(same) == 1 and shown and max(shown) == 1 else 'add'
    if said == 'replace':
        for it in items:
            same = [x for x in items if OP.key(x['place']) == OP.key(it['place'])]
            shown = [len(PG.content_pictures(n)) for p in PG.pages(repository) for n in PG._spots_of(repository[p], it['place'])]
            if shown and (max(shown) > 1 or len(same) > 1 and max(shown) > 0):
                return {'status': 'ask_add', 'place': it['place']}
            if shown and max(shown) == 0:
                it['op'] = 'add'                        # nothing to replace there: it is added
    plain = not any(i['new'] for i in items) and is_plain(message, [p['name'] for p in places] + [i['place'] for i in items])
    return {'status': 'ok', 'items': items, 'plain': plain, 'groups': got}


def followup_of(message: str, project_id: str, planned: dict) -> str:
    ref = {'project': project_id, 'plain': planned['plain'], 'items': planned['items']}
    return f'{message.strip()[:4000]}\n{MARK}{json.dumps(ref, ensure_ascii=False, separators=(",", ":"))}'


def carries_mark(text) -> bool:
    return MARK in str(text or '')


def ref_of(followup: str) -> dict:
    """The mark's content; ValueError when it is not the shape the server writes."""
    lines = [ln for ln in str(followup).split('\n') if ln.startswith(MARK)]
    if len(lines) != 1:
        raise ValueError('not one own-picture mark')
    ref = json.loads(lines[0][len(MARK):])
    items = ref.get('items') if isinstance(ref, dict) else None
    if not (isinstance(items, list) and 0 < len(items) <= OP.MAX_PICTURES and isinstance(ref.get('project'), str)
            and all(isinstance(i, dict) and re.fullmatch(r'att_[a-f0-9]{32}', str(i.get('id')))
                    and re.fullmatch(r'[a-f0-9]{64}', str(i.get('sha256'))) and str(i.get('place') or '').strip()
                    and len(i['place']) <= OP.MAX_NAME and i.get('mode') in ('picture', 'background')
                    and i.get('op') in ('add', 'replace') for i in items)):
        raise ValueError('a malformed own-picture mark')
    return ref


def words_of(followup: str) -> str:
    return '\n'.join(ln for ln in str(followup).split('\n') if not ln.startswith(MARK)).strip()


def pictures(ref: dict, load) -> list[dict]:
    """Each picture read owner-checked (`load(project id, attachment id)` -> (bytes, row)) and prepared for the page."""
    import hashlib
    out = []
    for n, i in enumerate(ref['items'], 1):
        data, row = load(ref['project'], i['id'])
        if hashlib.sha256(data).hexdigest() != i['sha256'] or row['sha256'] != i['sha256']:
            raise PG.PlaceError('picture_changed', i['id'])
        out.append(PG.item(data, row['mime'], attachment=i['id'], place=i['place'], mode=i['mode'], new=bool(i.get('new')),
                           op=i['op'], index=n))
    return out


def instruction(followup: str, items: list[dict]) -> str:
    """What the change model reads: the customer's words, and that the platform itself places the pictures."""
    names = ', '.join(dict.fromkeys(f'"{i["place"]}"' for i in items))
    return (words_of(followup) + f'\n\n[The customer\'s own pictures are put by the platform at: {names}. Keep (or, when the '
            'customer asks for a new one, add) a heading or an entry named exactly that, and do not write, generate or move '
            'any img for them.]')


# what the customer reads for a refusal (`own_picture:<code>`)
SENTENCES = {
    'no_loader': ('התמונות עוד לא מחוברות בשרת הזה.', 'Own pictures are not connected on this server.',
                  'الصور غير متصلة على هذا الخادم.'),
    'switched_off': ('שיבוץ תמונות משלכם כבוי כרגע.', 'Placing your own pictures is switched off.', 'وضع صوركم متوقف حاليًا.'),
    'place_missing': ('המקום הזה כבר לא נמצא בגרסה. לא שיניתי כלום.', 'That place is no longer in this version. Nothing was changed.',
                      'هذا المكان لم يعد موجودًا في هذه النسخة. لم أغيّر شيئًا.'),
    'several_pictures': ('יש שם כמה תמונות. כתבו "תוסיף" כדי להוסיף.', 'There are several pictures there. Write "add" to add yours.',
                         'هناك عدة صور. اكتبوا "أضف" لإضافة صورتكم.'),
    'picture_changed': ('התמונה שצורפה השתנתה. צרפו אותה שוב.', 'The attached picture changed. Attach it again.',
                        'تغيّرت الصورة المرفقة. أرفقوها من جديد.'),
    'invalid': ('לא הצלחתי לקרוא את בקשת התמונה. צרפו שוב.', 'I could not read the picture request. Attach it again.',
                'لم أستطع قراءة طلب الصورة. أرفقوها من جديد.'),
}


def sentence(code: str, lang: str) -> str:
    he, en, ar = SENTENCES.get(code, SENTENCES['invalid'])
    return {'he': he, 'ar': ar}.get(lang, en)
