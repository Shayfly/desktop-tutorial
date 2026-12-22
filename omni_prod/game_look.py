"""The look of a game's pictures, when the customer asked for one (owner 2026-12-22: "אם לקוח רוצה ציור ארקייד מקצועי בשנות ה-90, גם יעבוד לו. ומי שרוצה
מתחת מימד ריאליסטי, גם יעבוד לו").

LOOKS is the ONE source of the two looks' words: game_studio_art (every picture of a game) and scripts/google_video_sample.py (the sample) read it.
`realistic-3d` is a 2D picture that looks three-dimensional; there is no 3D engine.

`read` finds the look in the customer's own words (Hebrew, English, Arabic), with no model. A customer who named no look gets the pictures of today, byte for byte.
What counts as naming one: "arcade" beside the 90s or beside a word of looks (style, art, graphics), so an "arcade game" alone is a kind of game and not a look;
"realistic" about anything that is seen, so "realistic physics" is not a look. A negation cancels what was
said before it, and a later wish replaces a cancelled one. TWO looks wanted at once are not decided here: `look` is None and `note` says so.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .intake.families import _NEGATOR

LOOKS = {         # `style` opens every picture; `keep` belongs to a clip made from a picture
    'realistic-3d': {
        'title': 'תלת-ממד ריאליסטי',
        'style': 'Photorealistic 3D render of the highest production quality, as in a modern video game: physically based materials, fine surface detail, cinematic light.',
        'keep': 'Keep the photorealistic 3D look of the first image in every frame.'},
    'arcade-90s': {
        'title': 'ארקייד שנות ה-90',
        'style': 'Professional hand-drawn 2D art of a top 1990s arcade game: rich hand painting, sharp dark outlines, cel shading in several clear steps, saturated colors.',
        'keep': 'Keep the hand-drawn 2D arcade look of the first image in every frame: sharp outlines, stepped shading, saturated colors, never a 3D render.'},
}
_ONE_SET = 'One consistent set: light from the top left, the same proportions and rendering in every picture.'


# The looks a hero made from a CUSTOMER'S PHOTO may be drawn in. The recorded consent (game_studio_art.consent_text) is for a cartoon, so a realistic figure of a real person waits for
# the owner's new wording (2026-12-22): until then that hero, and every pose drawn from it, stays in the usual look and the report says so. A drawn arcade figure is a cartoon.
PHOTO_LOOKS = ('arcade-90s',)


@dataclass(frozen=True)
class Asked:
    look: str | None = None        # a key of LOOKS, or None: the pictures of today
    note: str | None = None        # why a named look was not used, for the build's report
    wanted: tuple = ()             # every look the words ask for, in the order of LOOKS


def style(look: str) -> str:
    """The style words that open every picture of a game in `look`. An unknown look raises: it is never drawn as something else."""
    if look not in LOOKS:
        raise ValueError(f'the look must be one of {list(LOOKS)}, not {look!r}')
    return f'{LOOKS[look]["style"]} {_ONE_SET}'


def of_a_photo(look: str | None) -> tuple:
    """(the look a hero made from a customer's photo is drawn in, the note when it is not the one asked for)."""
    if look is None or look in PHOTO_LOOKS:
        return look, None
    return None, f'the hero made from the customer\'s photo stays in the usual cartoon look, not {look}: the recorded consent is for a cartoon'


def _word(*forms: str) -> re.Pattern:
    return re.compile(r'(?:' + '|'.join(forms) + r')', re.I)


_HE = r'[ובהלכמש]{0,3}'
_AR = r'[وبلفك]{0,2}(?:ال|ل)?'
_ARCADE = _word(_HE + r'(?:ארקייד|ארקיד|ארקאד)(?:י|ית|ים|יים|יות)?', r'arcades?', _AR + r'[أاآ]ركيد')
_NINETIES = _word(_HE + r"(?:תשעים|ניינטיז)", r"'?(?:19)?90'?s|1990", r'nineties', _AR + r'تسعين(?:ات|يات)', r'(?:ה|ال)90')
_BARE_90, _DECADE_OF = _word(r"'?90"), _word(_HE + r'שנות', r'ה', _AR + r'(?:سنوات|أعوام)', r'ال')      # "שנות ה-90", never "90 seconds"
_OTHER_DECADE = _word(_HE + r'(?:שבעים|שמונים|אלפיים)', r"'?(?:19)?[78]0'?s?", r"2000'?s?", r'seventies|eighties', _AR + r'(?:سبعين|ثمانين)(?:ات|يات)')
_PHOTOREAL = _word(_HE + r'(?:פוטוריאליסטי|פוטוראליסטי)(?:ת|ים|יים|ות|יות)?', r'photorealis(?:tic|m)')
_REAL = _word(_HE + r'(?:ריאליסטי|ראליסטי)(?:ת|ים|יים|ות|יות)?', _HE + r'ריאליזם', r'realistic(?:ally)?|realism', _AR + r'واقعي(?:ة|ه|ا)?')
_LOOK = _word(_HE + r'(?:סגנון|סגנונות|מראה|לוק|ציור|ציורים|מצויר(?:ת|ים|ות)?|איור|איורים|מאויר(?:ת|ים|ות)?|גרפיקה|גרפי(?:ת|ים|ות)?|עיצוב|אמנות|אומנות|אנימציה|'
              r'נראה|נראית|נראים|נראות|ייראה|יראה|תיראה|תראה|ייראו|יראו)', r'styles?|styled|looks?|looking|art|artwork|graphics?|visuals?|drawn|drawings?|illustrat(?:ed|ions?)|aesthetics?|animation',
              _AR + r'(?:[أا]سلوب|رسم|رسوم|رسومات|مرسومة?|مظهرا?|شكلا?|جرافيك(?:س)?|غرافيك(?:س)?|ستايل|نمط|طابع|تصميم|تبدو|يبدو)')
# what can be realistic and is not seen in a picture (every other noun is: a list of what can be drawn would never end)
_UNSEEN = _word(_HE + r'(?:פיזיקה|תנועה|תנועות|קפיצה|קפיצות|צליל|צלילים|סאונד|קול|קולות|מוזיקה|סיפור|עלילה|דיאלוג|דיאלוגים|שליטה|נהיגה|קצב|מהירות|אלימות|כללים|חוקים|התנהגות|ניקוד|כוח|משקל|אתגר|מטרה|מטרות|יעד|יעדים|לוח|זמן|זמנים|קושי|ציפיות|תקציב|מחיר|מחירים|תוכנית|הערכה|מספר|מספרים|כמות)',
                r'physics|movements?|jumps?|jumping|motion|sounds?|audio|music|voices?|story|stories|plot|dialogues?|controls?|driving|handling|speed|pace|violence|rules|behaviou?r|gameplay|bounce|gravity|scoring|'
                r'goals?|ai|difficulty|time|timing|expectations?|budget|prices?|plan|estimate|deadline|schedule|numbers?|amounts?', _AR + r'(?:فيزياء|حركة|حركات|صوت|[أا]صوات|موسيقى|قصة|تحكم|قيادة|سرعة|عنف|قواعد|سلوك|جاذبية|ميزانية|سعر|توقعات|خطة|صعوبة)')
_LINK = _word(r'יהיה|תהיה|יהיו|שיהיה|שתהיה|שיהיו|מאוד|ממש|יותר|לגמרי|הכי', r'is|are|be|should|must|to|very|more|really|feel|feels', r'(?:ت|ي)كون|جدا|[أا]كثر')      # between a noun and what is said of it
_PARTLY = _word(_HE + r'(?:חצי|סמי|כמעט)', r'semi|half|nearly|almost', r'شبه|نصف')
_REFUSED = re.compile(r'(?:^|\s)(?:במקום|ו?אל|אינו|אינה|אינם|nothing|nor|neither|can\'?t|cannot|instead\s+of|rather\s+than|isn\'?t|aren\'?t|shouldn\'?t|won\'?t|بدلا?|عوضا)(?=\s|$)', re.I)
_TURN = _word(r'אלא|אבל|אך|ועם|כן|רק', r'but|only|just|yes', r'بل|لكن|ولكن|فقط')          # what comes after it is no longer under the negation before it ("not only realistic")
_SENTENCES, _CLAUSES = re.compile(r'[.!?؟;؛\n\r•|]+'), re.compile(r'[,،:()\[\]"״“”]+')
_DECADE_REACH = 6
_REACH = 4                                  # words: how far a negation reaches (the rule of families._WINDOW_WORDS), and how near a word of looks must be


def _near(words: list, i: int, pattern: re.Pattern, *, before: int, after: int) -> bool:
    return any(pattern.fullmatch(w) for w in words[max(0, i - before):i] + words[i + 1:i + 1 + after])


def _of_the_nineties(words: list, n: int) -> bool:
    """Does the word at `n` say the nineties, about something that is seen? ("music of the 90s" is no look)"""
    said = _NINETIES.fullmatch(words[n]) or (_BARE_90.fullmatch(words[n]) and n > 0 and _DECADE_OF.fullmatch(words[n - 1]))
    return bool(said) and not any(_UNSEEN.fullmatch(w) for w in words[max(0, n - 3):n] + words[n + 1:n + 2])


def _negated(words: list, i: int) -> bool:
    before = words[max(0, i - _REACH):i]
    for n in range(len(before) - 1, -1, -1):
        if _TURN.fullmatch(before[n]):
            before = before[n + 1:]
            break
    window = ' ' + ' '.join(before) + ' '
    return bool(_NEGATOR.search(window) or _REFUSED.search(window))


def _named(words: list, i: int, sentence: list, at: int) -> str | None:
    """The look that the word at `i` of its clause (at `at` of its sentence) names; None when it is about something else. The words after it are read in its own clause
    only; what was said before a comma, and the decade, belong to the sentence ("classic arcade, hand-drawn, the nineties")."""
    if _PHOTOREAL.fullmatch(words[i]):
        return 'realistic-3d'
    if _REAL.fullmatch(words[i]):
        n = i - 1
        while n >= 0 and _LINK.fullmatch(words[n]):
            n -= 1
        described = words[max(0, n):i] + (words[i + 1:i + 3] if words[i].isascii() else [])       # the noun it describes: before it, and in English also after it
        return None if any(_UNSEEN.fullmatch(w) for w in described) or _near(words, i, _PARTLY, before=1, after=0) else 'realistic-3d'
    if _ARCADE.fullmatch(words[i]):
        nineties = any(_of_the_nineties(sentence, n) for n in range(max(0, at - _DECADE_REACH), min(len(sentence), at + 1 + _DECADE_REACH)))
        if not nineties and any(_OTHER_DECADE.fullmatch(w) for w in sentence):
            return None                                                                        # the arcade of another decade is not this look
        after = 2 if words[i].isascii() else 0                                                 # "arcade style" in English; the word of looks comes first in Hebrew and Arabic
        if nineties or ((_near(sentence, at, _LOOK, before=_REACH, after=0) or _near(words, i, _LOOK, before=0, after=after)) and not any(_UNSEEN.fullmatch(w) for w in words[i + 1:i + 3])):
            return 'arcade-90s'
    return None


def read(text: str) -> Asked:
    """The look the customer's words ask for. Bounded: one pass over the words of the text."""
    said = re.sub('[\u064b-\u0652]', '', re.sub('[’‘`׳]', "'", text or ''))          # one apostrophe; no Arabic vowel marks
    said = re.sub(r'(?i)\bphoto[\s-]+realis', 'photorealis', said)
    said = re.sub('פוטו[\\s\u05be-]+(?=ר)', 'פוטו', said)
    said = re.sub('[-\u05be–—_/]', ' ', said)
    wanted: dict[str, bool] = {}
    for part in _SENTENCES.split(said):
        clauses = [c.split() for c in _CLAUSES.split(part)]
        sentence, start = [w for c in clauses for w in c], 0
        for words in clauses:
            for i, word in enumerate(words):
                arcade = _ARCADE.fullmatch(word)
                if not (arcade or _REAL.fullmatch(word) or _PHOTOREAL.fullmatch(word)):
                    continue
                refused = _negated(words, i)          # "not arcade" takes back what was said before it, and a later wish may bring it back
                look = 'arcade-90s' if arcade and refused else _named(words, i, sentence, start + i)
                if look:
                    wanted[look] = not refused
            start += len(words)
    found = tuple(look for look in LOOKS if wanted.get(look))
    if len(found) > 1:
        return Asked(None, f'the request asks for {len(found)} looks ({", ".join(found)}): none was chosen, the pictures are drawn in the usual look', found)
    return Asked(found[0] if found else None, None, found)


def asked(full_prompt: str) -> Asked:
    """The look asked for in a build's request: the customer's request (their later changes are added to it by the conversation) and their recorded answer about the
    picture. The rest of the approved brief is written by the platform and is not read."""
    from .capability_planner import recorded_picture_answer
    from .site_content.facts import request_text
    return read('\n'.join(t for t in (request_text(full_prompt), recorded_picture_answer(full_prompt or '')) if t))
