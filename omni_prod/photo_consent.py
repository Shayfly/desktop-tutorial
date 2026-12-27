"""The question about a photo of a person, asked on the screen before the photo is used in a game, and the answer to it (the coordinator's decision of
2026-12-27 on docs/research/PHOTO_CONSENT_GOOGLE_VIDEO_HE.md, option A; the owner's own account only: game_studio_art.art_enabled).

Three answers: `video` (Google draws the character AND makes its motion clips), `draw` (the drawing only) and `none` (the photo, and whatever was drawn from it,
does not enter the game). The words on the screen and the words kept with the answer come from here, so what was asked is what is recorded.

Where an answer lives: the durable artifact store, beside the hero preview (game_hero_preview), under the project and the digest of the photo: an answer is for one photo
in one game. No database change. Answers are only added (consent-1-video, consent-2-none, ...): the last one holds and the earlier ones stay as the record. The answer is in the name of the key,
so two answers of the same moment do not overwrite one another; of the two the stricter holds.

Everything fails closed: no answer, an answer to other words, or a refusal means that the photo is not sent and not used. An answer that cannot be read RAISES.
The wording has not been read by a lawyer; it must be before anyone but the owner gets it."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from .game_studio_art import ArtError

VERSION = 'v3'          # of the words below: change it with them, and everybody is asked again (v1: the sentence the system wrote by itself, with no screen; v2: named Google alone, never deployed)
VIDEO, DRAW, NONE = 'video', 'draw', 'none'
CHOICES = (VIDEO, DRAW, NONE)
STRICTEST_FIRST = (NONE, DRAW, VIDEO)
MAX_ANSWERS = 200       # one photo in one game: past it a new answer is refused out loud

QUESTION = {
    'he': {'title': 'לפני שמשתמשים בתמונה',
           'lines': ['התמונה תישלח ל-Google כדי לצייר ממנה דמות למשחק הזה. אם הציור לא אושר לפני הבנייה, התמונה נשלחת שוב בזמן הבנייה.',
                     'הדמות המצוירת, לא התמונה, תישלח ל-Google שוב כדי לצייר לה תנוחות וציורים נוספים של המשחק. אם בוחרים גם סרטונים, היא תישלח גם ל-Venice או ל-Google כדי ליצור לה סרטוני תנועה.',
                     'גם צילומי מסך של המשחק, עם הדמות, נשלחים ל-Google כדי לבדוק אותו.',
                     'אם בוחרים "בלי דמות מהתמונה", התמונה וכל מה שצויר ממנה לא ייכנסו למשחק.'],
           'box': 'אני האדם שבתמונה, או שהוא הרשה לי להשתמש בה כך. אם זה ילד: אני ההורה או האפוטרופוס שלו, או שקיבלתי רשות מהם.',
           'choices': {VIDEO: 'ציור וסרטונים', DRAW: 'רק ציור', NONE: 'בלי דמות מהתמונה'}},
    'en': {'title': 'Before the photo is used',
           'lines': ['The photo will be sent to Google to draw a character for this game from it. If the drawing is not approved before the build, the photo is sent again during the build.',
                     'The drawn character, not the photo, will be sent to Google again to draw its poses and more pictures of the game. If you also choose clips, it is also sent to Venice or to Google to make its motion clips.',
                     'Screenshots of the game, with the character in them, are also sent to Google to check it.',
                     'If you choose "No character from this photo", the photo and everything drawn from it stay out of the game.'],
           'box': 'I am the person in the photo, or they allowed me to use it this way. If it is a child: I am their parent or guardian, or I have their permission.',
           'choices': {VIDEO: 'Drawing and clips', DRAW: 'Drawing only', NONE: 'No character from this photo'}},
    'ar': {'title': 'قبل استخدام الصورة',
           'lines': ['ستُرسل الصورة إلى Google لرسم شخصية منها لهذه اللعبة. إذا لم يُعتمد الرسم قبل البناء، تُرسل الصورة مرة أخرى أثناء البناء.',
                     'الشخصية المرسومة، وليست الصورة، ستُرسل إلى Google مرة أخرى لرسم وضعياتها ورسومات أخرى للعبة. إذا اخترتم المقاطع أيضًا، فستُرسل كذلك إلى Venice أو إلى Google لإنشاء مقاطع حركة لها.',
                     'تُرسل أيضًا لقطات شاشة من اللعبة، وفيها الشخصية، إلى Google لفحص اللعبة.',
                     'إذا اخترتم "بدون شخصية من هذه الصورة"، فلن تدخل الصورة ولا أي شيء رُسم منها إلى اللعبة.'],
           'box': 'أنا الشخص الذي في الصورة، أو أنه سمح لي باستخدامها بهذه الطريقة. إذا كان طفلًا: أنا والده أو الوصي عليه، أو حصلت على إذن منهما.',
           'choices': {VIDEO: 'رسم ومقاطع', DRAW: 'رسم فقط', NONE: 'بدون شخصية من هذه الصورة'}},
}
NEEDED = {'he': 'לפני הבנייה צריך לענות על השאלה לגבי התמונה שצירפתם. שום דבר לא התחיל ולא חויב.',
          'en': 'Before the build, please answer the question about the photo you attached. Nothing was started or charged.',
          'ar': 'قبل البناء، يرجى الإجابة عن السؤال المتعلق بالصورة التي أرفقتموها. لم يبدأ أي شيء ولم يُخصم أي مبلغ.'}

UNANSWERED = 'the question about this photo was not answered: it was not sent, no hero was made from it and it is not in the game'
# what the screen says when a yes is not taken (the server's sentence in the language of the screen)
SAID = {'words': {'he': 'נוסח השאלה השתנה מאז שהדף נפתח. צריך לטעון את הדף מחדש ולענות שוב.', 'en': 'The words of the question changed since this page was opened. Load the page again and answer them.',
                  'ar': 'تغيّر نص السؤال منذ فتح الصفحة. يرجى إعادة تحميل الصفحة والإجابة من جديد.'},
        'rejected': {'he': 'הדמות מהתמונה הזאת נדחתה במשחק הזה, ולכן אי אפשר לאשר אותה שוב. אפשר לצרף את התמונה למשחק חדש.', 'en': 'The character of this photo was rejected in this game, so it cannot be allowed again. The photo can be attached to a new game.',
                     'ar': 'رُفضت شخصية هذه الصورة في هذه اللعبة، لذلك لا يمكن الموافقة عليها مجددًا. يمكن إرفاق الصورة بلعبة جديدة.'}}
REFUSED = 'the owner chose no character from this photo: it was not sent, no hero was made from it and it is not in the game'


class AnswerNotTaken(ArtError):
    """A yes that is not taken, with the sentence the screen shows (SAID)."""

    def __init__(self, text: str, said: str):
        super().__init__(text)
        self.messages = SAID[said]


class ConsentNeeded(ArtError):
    """The photo waits for an answer on the screen: nothing was sent."""


def question() -> dict:
    return {'version': VERSION, 'text': QUESTION}


def _words_sha(lang: str) -> str:
    return hashlib.sha256(json.dumps(QUESTION[lang], ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def answer_key(project_id: str, photo_sha: str, n: int, choice: str) -> str:
    return f'game-hero/{project_id}/{photo_sha}/consent-{n}-{choice}.json'


def _answers(store, project_id: str, photo_sha: str) -> tuple:
    """(how many answers there are, the last one or None)."""
    from .game_hero_preview import _get
    last = None
    for n in range(1, MAX_ANSWERS + 2):                 # the one past the limit can only be a refusal (record)
        raw = choice = None
        for choice in STRICTEST_FIRST:
            raw = _get(store, answer_key(project_id, photo_sha, n, choice))
            if raw is not None:
                break
        if raw is None:
            return n - 1, last
        try:
            last = json.loads(raw)
        except ValueError:
            last = None
        if not isinstance(last, dict) or last.get('choice') != choice or last.get('photo_sha256') != photo_sha:
            raise ArtError(f'answer {n} about this photo is not readable: the photo is not used')
    return MAX_ANSWERS + 1, last


def choice_of(store, *, project_id: str, photo_sha: str) -> str | None:
    """The answer that holds for this photo in this game: 'video', 'draw', 'none', or None when the words of today were not answered. A refusal holds whatever words it answered,
    and so does the older "not right, no character from this photo" of the preview card."""
    from .game_hero_preview import is_rejected
    if is_rejected(store, project_id=project_id, photo_sha=photo_sha):
        return NONE
    _n, last = _answers(store, project_id, photo_sha)
    if last is None:
        return None
    if last['choice'] == NONE:
        return NONE
    return last['choice'] if last.get('version') == VERSION and last.get('confirmed') is True else None


def record(store, *, project_id: str, photo_sha: str, account_id: str, choice: str, confirmed: bool, version: str, lang: str, now=None) -> dict:
    """Keep an answer. A yes needs the box ticked (`confirmed`) and the words of today; a refusal needs neither."""
    from .game_hero_preview import is_rejected
    if choice not in CHOICES:
        raise ArtError(f'an answer is one of {list(CHOICES)}, not {choice!r}')
    if lang not in QUESTION:
        raise ArtError(f'the question is asked in {sorted(QUESTION)}, not {lang!r}')
    if choice != NONE:
        if confirmed is not True:
            raise ArtError('the box about the person in the photo was not ticked: nothing was recorded')
        if version != VERSION:
            raise AnswerNotTaken('the words of the question changed since this page was opened: load the page again and answer them', 'words')
        if is_rejected(store, project_id=project_id, photo_sha=photo_sha):
            raise AnswerNotTaken('the character of this photo was rejected: the photo is not used in this game', 'rejected')
    n, last = _answers(store, project_id, photo_sha)
    if n > MAX_ANSWERS and choice == NONE:                     # the refusal past the limit is already kept, and nothing can follow it
        return {'choice': NONE, 'version': last['version']}
    if n >= MAX_ANSWERS and choice != NONE:
        raise ArtError(f'{MAX_ANSWERS} answers were already recorded for this photo: no more are taken')
    kept = {'photo_sha256': photo_sha, 'choice': choice, 'confirmed': confirmed is True, 'version': version if choice == NONE else VERSION, 'lang': lang, 'words_sha256': _words_sha(lang),
            'account_id': str(account_id), 'at': (now or datetime.now(timezone.utc)).isoformat()}
    store.put_bytes(answer_key(project_id, photo_sha, n + 1, choice), json.dumps(kept, sort_keys=True).encode())
    return {'choice': choice, 'version': kept['version']}


def narrower(before: str | None, now: str) -> bool:
    """Does the new answer allow less than what held? A build that started before it is then stopped (investor_app). A refusal after no answer counts too: a picture that was not the chosen person
    is carried without an answer, and a build may have started on a yes to older words."""
    if now == NONE:
        return before != NONE
    return before in CHOICES and STRICTEST_FIRST.index(now) < STRICTEST_FIRST.index(before)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def waiting_photo(prompt: str, *, store, project_id: str) -> str | None:
    """The attachment id of the picture this request would turn into the hero and whose question has no answer yet; None when there is none. Reads only the binding lines of the
    request (their digests are checked when the build reads the pictures)."""
    from .game_studio_art import pick_person
    from .uploaded_assets import _IMAGE_BINDING
    photo, _why, _defaulted = pick_person([(m[3], m[2], m[7], m[6]) for m in _IMAGE_BINDING.finditer(prompt or '')])          # (digest, attachment id, what it shows, role)
    if photo is None or choice_of(store, project_id=project_id, photo_sha=photo[0]) is not None:
        return None
    return photo[1]


def for_build(photos: list, photo: tuple | None, *, store, project_id: str) -> tuple:
    """What a build may use: (the pictures it carries, the photo it draws from or None, its answer, why not). `photo` is the picture pick_person chose of `photos`.
    A picture the owner refused is taken out of the game whatever its role; the chosen one is taken out also when nobody answered about it."""
    if not photos:
        return photos, photo, None, None
    if store is None:
        raise ArtError('the answers about the photos of this request cannot be read (no artifact store): the build does not start')
    choices = {_sha(p[0]): choice_of(store, project_id=project_id, photo_sha=_sha(p[0])) for p in photos}
    out, why, answer = {s for s, c in choices.items() if c == NONE}, None, None
    if photo is not None:
        answer = choices[_sha(photo[0])]
        if answer not in (VIDEO, DRAW):
            out.add(_sha(photo[0]))
            photo, why = None, REFUSED if answer == NONE else UNANSWERED
    return [p for p in photos if _sha(p[0]) not in out], photo, answer, why


def _carried(repository: dict, paths) -> set:
    from .build_checkpoint import CheckpointUnusable
    from .repository_assets import AssetCarryError, decode
    try:
        return {_sha(decode(p, repository[p])) for p in paths}
    except AssetCarryError as exc:
        raise CheckpointUnusable(f'a picture of the saved version cannot be read: {exc}') from exc


def check_continued(engine, resume) -> None:
    """A build that continues from a saved version: refused (CheckpointUnusable, said by name) when that version holds what today's answers do not allow. The saved version is delivered as it is when
    it already passed its checks, so this runs before anything else of the build."""
    from .build_checkpoint import CheckpointUnusable
    from .game_free.builder import art_paths, photo_paths
    from .game_studio_art import strip_photo
    plan = getattr(vars(getattr(engine, 'core', engine)).get('game_state'), 'art_plan', None)
    if plan is None:
        return
    for repository in (resume.repository, resume.best_repository):
        if not isinstance(repository, dict):
            continue
        try:
            art = art_paths(repository)
        except ValueError as exc:
            raise CheckpointUnusable(f'the pictures of the saved version cannot be read: {exc}') from exc
        if art['hero'] and plan.photo is None:
            raise CheckpointUnusable('the saved version has the character drawn from a photo that may not be used: ' + (plan.photo_note or UNANSWERED))
        if plan.photos_allowed is not None and _carried(repository, photo_paths(repository)) - {_sha(strip_photo(p[0], p[1])[0]) for p in plan.photos_allowed}:
            raise CheckpointUnusable('the saved version carries a photo that may not be used: ' + (plan.photo_note or REFUSED))
        try:
            images = ((json.loads(repository.get('.omni/design.json') or '{}').get('generated_art') or {}).get('images')) or []
        except (ValueError, AttributeError) as exc:
            raise CheckpointUnusable(f'the report of the saved version cannot be read: {type(exc).__name__}') from exc
        moving = set(art.get('motions') or {}) & (({'hero'} if art['hero'] else set()) | {i.get('role') for i in images if i.get('from_photo')})
        if moving and not plan.video_consent:
            raise CheckpointUnusable('the saved version has motion clips of the character from the photo, and the answer about the photo does not include clips')
