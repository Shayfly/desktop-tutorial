"""The look of a game's pictures, when the customer asked for one (owner 2026-12-22: "אם לקוח רוצה ציור ארקייד מקצועי בשנות ה-90, גם יעבוד לו. ומי שרוצה
מתחת מימד ריאליסטי, גם יעבוד לו").

LOOKS is the ONE source of the two looks' words: game_studio_art (every picture of a game) and scripts/google_video_sample.py (the sample) read it.
`realistic-3d` is a 2D picture that looks three-dimensional; there is no 3D engine.

`read` finds the look in the customer's own words (Hebrew, English, Arabic), with no model. A customer who named no look gets the pictures of today, byte for byte.
What counts as naming one: "arcade" beside the 90s or beside a word of looks (style, art, graphics), so an "arcade game" alone is a kind of game and not a look ("retro arcade" is one);
"realistic" about the pictures, 3D or the game always is one; about a thing that is drawn (a car, a street, a person) only when no other look is asked for; about what happens in the game
("realistic tackles") never. A refusal of the look itself cancels what was
said before it, a refusal of one thing in the game does not, and a later wish replaces a cancelled one. TWO looks wanted at once are not decided here: `look` is None and `note` says so.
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
STRONG, WEAK, UNKNOWN = 'strong', 'weak', 'unknown'          # how surely a word names a look (see _SEEN)
_ONE_SET = 'One consistent set: light from the top left, the same proportions and rendering in every picture.'


# The looks a hero made from a CUSTOMER'S PHOTO may be drawn in. The recorded consent (game_studio_art.consent_text) is for a cartoon, so a realistic figure of a real person waits for
# the owner's new wording (2026-12-22): until then that hero, and every pose drawn from it, stays in the usual look and the report says so. A drawn arcade figure is a cartoon.
PHOTO_LOOKS = ('arcade-90s',)


@dataclass(frozen=True)
class Asked:
    look: str | None = None        # a key of LOOKS, or None: the pictures of today
    note: str | None = None        # why a named look was not used, for the build's report
    wanted: tuple = ()             # every look the words ask for, in the order of LOOKS
    hinted: tuple = ()             # a look that was only said of one thing in the picture, beside another look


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
_NINETIES = _word(_HE + r"(?:תשעים|ניינטיז)", r"'?(?:19)?90'?s|199\d", r'nineties', _AR + r'تسعين(?:ات|يات)', r'(?:ה|ال)90')
_BARE_90, _DECADE_OF = _word(r"'?90"), _word(_HE + r'שנות', r'ה', _AR + r'(?:سنوات|أعوام)', r'ال')      # "שנות ה-90", never "90 seconds"
_OTHER_DECADE = _word(_HE + r'(?:שבעים|שמונים|אלפיים)', r"'?(?:19)?[78]0'?s?", r"2000'?s?", r'seventies|eighties', _AR + r'(?:سبعين|ثمانين)(?:ات|يات)')
_PHOTOREAL = _word(_HE + r'(?:פוטוריאליסטי|פוטוראליסטי)(?:ת|ים|יים|ות|יות)?', r'photorealis(?:tic|m)')
_REAL = _word(_HE + r'(?:ריאליסטי|ראליסטי)(?:ת|ים|יים|ות|יות)?', _HE + r'(?:ריאלסטי|ריאליסתי|ריאלסתי)(?:ת|ים|ות)?', _HE + r'ריאליזם', r'realistic(?:ally)?|realism', _AR + r'واقعي(?:ة|ه|ا)?')
_LOOK = _word(_HE + r'(?:סגנון|סגנונות|מראה|לוק|ציור|ציורים|ציורי|ציורית|גרפיקת|מצויר(?:ת|ים|ות)?|איור|איורים|מאויר(?:ת|ים|ות)?|גרפיקה|גרפי(?:ת|ים|ות)?|עיצוב|אמנות|אומנות|אנימציה|'
              r'נראה|נראית|נראים|נראות|ייראה|יראה|תיראה|תראה|ייראו|יראו)', r'styles?|styled|looks?|looking|art|artwork|graphics?|visuals?|drawn|drawings?|illustrat(?:ed|ions?)|aesthetics?|animation',
              _AR + r'(?:[أا]سلوب|رسم|رسوم|رسومات|مرسومة?|مظهرا?|شكلا?|جرافيك(?:س)?|غرافيك(?:س)?|ستايل|نمط|طابع|تصميم|تبدو|يبدو)')
# what can be realistic and is not seen in a picture (every other noun is: a list of what can be drawn would never end)
_UNSEEN = _word(_HE + r'(?:פיזיקה|פיזיקת|תנועה|תנועת|תנועות|קפיצה|קפיצות|צליל|צלילים|צלילי|סאונד|קול|קולות|מוזיקה|מוזיקת|סיפור|עלילה|דיאלוג|דיאלוגים|שליטה|נהיגה|קצב|מהירות|אלימות|כללים|חוקים|ניקוד|כוח|משקל|אתגר|מטרה|מטרות|'
                r'יעד|יעדים|לוח|זמן|זמנים|קושי|ציפיות|תקציב|מחיר|מחירים|תוכנית|הערכה|מספר|מספרים|כמות|מכה|מכות|בעיטה|בעיטות|אגרוף|אגרופים|פגיעה|פגיעות|נזק|נזקים|התנגשות|התנגשויות|ריבאונד|ריבאונדים|נפילה|נפילות|התנהגות|תגובה|תגובות|'
                r'(?:מ|ת|י|נ)תנהג(?:ת|ים|ות|ו)?|(?:מ|ת|י)גיב(?:ה|ים|ות|ו)?|(?:נ|ת|י)וע|זז(?:ה|ים|ות)?|דם|קרבות|חבטה|חבטות|קומבו|זריקה|זריקות|כלכלי(?:ת|ים|ות)?|כלכלה|ניהול|עסקי(?:ת|ים|ות)?)',
                r'physics|movements?|moves?|moving|jumps?|jumping|motion|sounds?|audio|music|voices?|story|stories|plot|dialogues?|controls?|driving|handling|speed|pace|violence|rules|behaviou?rs?|behaves?|reacts?|reactions?|gameplay|bounces?|'
                r'rebounds?|gravity|scoring|goals?|ai|difficulty|time|timing|expectations?|budget|prices?|plan|estimate|deadline|schedule|numbers?|amounts?|punch(?:es)?|kicks?|hits?|blows?|damage|combat|fights|combos?|tackles?|shots?|injur(?:y|ies)|collisions?|falls?|blood|'
                r'economic|economy|business|management',
                _AR + r'(?:[فق]يزياء|حركة|حركات|صوت|[أا]صوات|موسيقى|قصة|تحكم|قيادة|سرعة|عنف|قواعد|سلوك|جاذبية|ميزانية|سعر|توقعات|خطة|صعوبة|ضرب(?:ة|ات)|لكمات|ركلات|ضرر|[أا]ضرار|دم|دماء|ارتداد|اقتصادي(?:ة)?|يتصرف|تتصرف|يتحرك|تتحرك)')
_DRY = _word(_HE + r'(?:כלכלי(?:ת|ים|ות)?|כלכלה|ניהול|עסקי(?:ת|ים|ות)?)', r'economic|economy|business|management', _AR + r'اقتصادي(?:ة)?')
# "Realistic" is read by what it describes. STRONG: the pictures themselves (_LOOK), 3D, the game, or nothing named ("make it realistic"): it sets the look. WEAK: one thing that is drawn on the
# screen (_SEEN): it sets the look only when the request names no other. UNKNOWN, a noun no list has: the same, and the report says so. What is known to HAPPEN in the game and not to be drawn
# (_UNSEEN: a punch, physics) never sets a look. What was read and set nothing is said in the report.
_GAME = _word(_HE + r'(?:משחק|משחקים|משחקי|סימולטור|סימולציה)', r'games?|simulators?|version', _AR + r'(?:لعبة|[أا]لعاب|محاكاة)')
_3D = _word(_HE + r'(?:תלת|ממד|ממדי|ממדית|ממדיים|ממדיות)', r'3d|three|dimensional', _AR + r'(?:ثلاثية?|[أا]بعاد)')
_SEEN = _word(_HE + r'(?:דמות|דמויות|גיבור(?:ה|ים|ות)?|לוחם|לוחמת|לוחמים|לוחמות|מתאגרף|מתאגרפים|שחקן|שחקנית|שחקנים|שחקני|שוער|שוערים|אויב|אויבים|יריב|יריבים|אדם|אנשים|איש|אישה|ילד|ילדה|ילדים|בן|בת|בני|פנים|פרצוף|פרצופים|קהל|אוהדים|'
              r'חיה|חיות|כלב|כלבים|חתול|חתולים|סוס|סוסים|מפלצת|מפלצות|רקע|רקעים|רקעי|תפאורה|נוף|נופים|עולם|עולמות|סביבה|זירה|אצטדיון|רחוב|רחובות|עיר|כביש|מסלול|מגרש|בית|בתים|בניין|בניינים|דשא|עץ|עצים|שמיים|מים|גשם|שלג|אש|תאורה|אור|אורות|צל|צללים|'
              r'מכונית|מכוניות|רכב|רכבים|אופנוע|אופנועים|מטוס|מטוסים|נשק|נשקים|כלי|בגדים|כדור)',
              r"characters?|heroe?s?|fighters?|boxers?|players?|goalkeepers?|keepers?|enem(?:y|ies)|rivals?|opponents?|people|persons?|humans?|man|men|woman|women|boys?|girls?|son|daughter|child(?:ren)?|kids?|faces?|crowds?|fans|"
              r"animals?|dogs?|cats?|horses?|monsters?|backgrounds?|backdrops?|scenery|scenes?|landscapes?|worlds?|environments?|stadiums?|arenas?|streets?|city|cities|roads?|tracks?|pitch|houses?|buildings?|grass|trees?|sky|water|rain|snow|fire|lighting|lights?|shadows?|"
              r"cars?|vehicles?|motorcycles?|bikes?|planes?|weapons?|swords?|guns?|clothes|balls?",
              _AR + r'(?:شخصي(?:ة|ات)|بطل|[أا]بطال|مقاتل(?:ة|ون|ين)?|لاعب(?:ة|ون|ين)?|حارس|[أا]عداء|خصم|وجه|وجوه|ناس|ابني|ولد|بنت|جمهور|حيوان(?:ات)?|خلفي(?:ة|ات)|عالم|مشهد|مشاهد|ملعب|شارع|مدينة|مبنى|مباني|عشب|مطر|[إا]ضاءة|سيارة|سيارات|سلاح|[أا]سلحة)')
_BREAK = _word(r'עם|ועם|בלי|ובלי|שבו|שבה|שבהם|שיש|כי|עד|כש\S*|על|ליד|מול|כמו', r'with|without|and|or|who|whose|where|when|while|about|on|in|at|for|from|like|because|that|which|by|of|to|as', r'مع|بدون|الذي|التي|حيث|على|في|مثل|عن')
_DRAW = _word(r'[ולש]*(?:צייר|תצייר|תציירו|תציירי|לצייר|יצויר|יצוירו|מצויר(?:ת|ים|ות)?)', r'draw|drawn|paint|painted', r'[وف]?(?:ارسم|ارسمها|ترسم|مرسوم(?:ة)?)')
_LIKE, _FEEL = _word(r'כמו', r'like', r'مثل'), _word(_HE + r'(?:תחושה|תחושת|אווירה|אווירת|וייב)', r'feel|feeling|vibes?|atmosphere', _AR + r'(?:[أا]جواء|[إا]حساس)')
_AROUND = _word(r'ברקע|בפינה|מאחור|בחדר', r'background|corner|behind|room', r'(?:ال|في)?خلفية')
_MACHINE = _word(_HE + r'(?:מכונה|מכונת|מכונות|אולם|אולמות|כפתורי|פינת)', r'machines?|cabinets?|buttons?|halls?|cent(?:er|re)s?|rooms?|corner', _AR + r'(?:آلة|[آأا]لات|جهاز|[أا]جهزة|صالة)')
_RETRO, _PIXEL = _word(_HE + r'רטרו', r'retro', _AR + r'(?:ريترو|رترو)'), _word(_HE + r'(?:פיקסל|פיקסלים)', r'pixels?|pixelated|8', _AR + r'بكسل')
_ADVERB = _word(r'באופן|בצורה|בדרך', r'realistically', r'بشكل|بطريقة')          # "behaves realistically": about pictures only beside a word of looks
_WISH = _word(r'[וש]?(?:רוצה|רוצים|מבקש|מבקשת|מעדיף|מעדיפה|תעשה|תעשו|שיהיה|שתהיה|שיהיו)', r'want|prefer|make|give', r'[وف]?(?:[أا]ريد|نريد|[أا]ريدها|[أا]ريده|[أا]فضل)')
# the words between a description and the thing it describes, that are not the thing
_SKIP = _word(r'שלי|שלו|שלה|שלנו|לי|לנו|לו|לה|יצא|יצאו|נמאס|מעוניין|מעוניינת|מעדיף|מעדיפה|מבקש|מבקשת|אשמח|הייתי|בבקשה|משהו|פה|כאן|תוריד|תורידו|להוריד|תוותר|ממש|מאוד|לגמרי|ככל|האפשר|כמה|זה|הזה|הזאת|זאת|זו|הכל|הכול|את|אני|אנחנו|אותו|אותה|אותם|שום|אף|דבר|שהוא|שהיא|שהם|כלל|בכלל|יותר|פחות|מדי|מידי|כל|כך|קצת|נורא|בעצם|צריך|צריכה|צריכים|חייב|חייבת|רוצה|רוצים|אוהב|אוהבת|שונא|שונאת|להיות|להיראות|מה|מי|אלא|אבל|גם|רק|ו?לא|ו?בלי|ללא|אל|אין|אינו|אינה|אינם|תעשה|תעשו',
              r"would|prefer|love|keep|go|going|possible|everything|everywhere|here|now|today|everyone|remove|drop|avoid|stop|making|tone|tired|sick|down|enough|as|be|it|its|this|that|which|the|a|an|i|we|you|them|anything|nothing|something|any|no|not|non|never|too|less|more|so|much|at|all|don't|doesn't|isn't|aren't|shouldn't|won't|can't|want|like|need|hate|make|do|does|please|look|looks|appear|but|only|just|and|or|if|with|without|in|of|for|my|me|kind|instead",
              r'هذا|هذه|هو|هي|[أا]ي|شيء|لا|ليس|ليست|غير|بدون|[أا]قل|جدا|[أا]ريد(?:ها|ه)?|نريد(?:ها|ه)?|اجعل(?:ها|ه)?|[أا]كره|لكن|بل|و')
_LINK = _word(r'יהיה|תהיה|יהיו|שיהיה|שתהיה|שיהיו|מאוד|ממש|יותר|לגמרי|הכי', r'is|are|be|should|must|to|very|more|really|feel|feels', r'(?:ت|ي)كون|جدا|[أا]كثر')      # between a noun and what is said of it
_PARTLY = _word(_HE + r'(?:חצי|סמי|כמעט)', r'semi|half|nearly|almost', r'شبه|نصف')
_REFUSED = re.compile(r'(?:^|\s)(?:avoid(?:ing)?|drop|remove|no\s+more|tone\s+down|stop|enough|(?:tired|sick)\s+of|[וש]?(?:תוריד|תורידו|תורידי|להוריד|הורד|תוותר|תוותרו|להימנע|תימנע|תימנעו|תפסיק|תפסיקו|להפסיק|נמאס|מיותר)|בלי|(?:[أا]زل|تجنب|توقف|كفى)|במקום|[וש]?פחות|יותר\s+מדי|יותר\s+מידי|[וש]?שונא(?:ת|ים)?|less|too|hates?|dislikes?|[أا]قل|[أا]كره|ו?אל|אינו|אינה|אינם|nothing|nor|neither|can\'?t|cannot|instead\s+of|rather\s+than|isn\'?t|aren\'?t|shouldn\'?t|won\'?t|بدلا?|عوضا)(?=\s|$)', re.I)
_TURN = _word(r'אלא|אבל|אך|ועם|כן|רק', r'but|only|just|yes', r'بل|لكن|ولكن|فقط')          # what comes after it is no longer under the negation before it ("not only realistic")
_CLAUSE_REACH = 12          # words of its own clause that are read around a word
_SENTENCES, _CLAUSES = re.compile(r'[.!?؟;؛\n\r•|]+'), re.compile(r'[,،:()\[\]"״“”]+')
_DECADE_REACH = 6
# "I do not want ... realistic": a wish that is refused reaches to the end of its clause, or to a wish that is not refused
_NOT_WANTED = re.compile(r"(?:^|\s)(?:[וש]?לא\s+(?:רוצה|רוצים|מעוניינ\S*|אוהב\S*|מחפש\S*|צריך|צריכים|מבקש\S*)|(?:don'?t|do\s+not|doesn'?t|never)\s+(?:want|like|need)|not\s+(?:looking|interested)|(?:don'?t|do\s+not|never)\s+(?:make|draw|do|go)|[וש]?אל\s+(?:ת|נ)\S+|لا\s+(?:[أا]ريد|نريد|[أا]حب|نحب|[أا]حتاج))(?=\s|$)", re.I)
# "realistic is not what I want", "ריאליסטי מדי": the refusal comes after the word it is about, with at most two words between
_REFUSED_AFTER = re.compile(r"^(?:\s*\S+){0,2}?\s*(?:(?:בצורה|באופן|ב?דרך)\s+(?:מוגזמ\S*|מופרז\S*)|מוגז\S*|מופרז\S*|too\s+much|overdone|מדי|מידי|יותר\s+מדי|לא\s+(?:מה|מתאי\S*|טוב\S*|בשביל\S*|רוצה|אוהב\S*|מעניינ\S*|מעניין|נראה|יפה|צריך|לי|עבורי)|פחות\s+(?:מתאי\S*|מעניי\S*)|(?:is|are|was|do|does|it's|that's)\s+not|not\s+(?:what|for|good|suitable|right|my|needed|wanted)|"
                            r"isn'?t|aren'?t|doesn'?t\s+(?:fit|suit|work|look)|don'?t\s+(?:fit|suit|work|look)|(?:لا|ليس|ليست|غير)\s+(?:ما|تناسب|يناسب|مناسب\S*|[أا]ريد\S*|مطلوب\S*|تعجبني|يعجبني))(?=\s|$)", re.I)
_REACH = 4                                  # words: how far a negation reaches (the rule of families._WINDOW_WORDS), and how near a word of looks must be


def _near(words: list, i: int, pattern: re.Pattern, *, before: int, after: int) -> bool:
    return any(pattern.fullmatch(w) for w in words[max(0, i - before):i] + words[i + 1:i + 1 + after])


def _of_the_nineties(words: list, n: int) -> bool:
    """Does the word at `n` say the nineties, about something that is seen? ("music of the 90s" is no look)"""
    said = _NINETIES.fullmatch(words[n]) or (_BARE_90.fullmatch(words[n]) and n > 0 and _DECADE_OF.fullmatch(words[n - 1]))
    return bool(said) and not any(_UNSEEN.fullmatch(w) for w in words[max(0, n - 3):n] + words[n + 1:n + 2])


_FROM_TO = _word(r'[וש]?(?:תחליף|תחליפו|להחליף|תשנה|תשנו|לשנות|תעבור|תעברו|לעבור)', r'replace|swap|change|switch|turn|move|from')
_INTO = _word(r'to|into|with|for')


def _replaced(words: list, i: int) -> bool:
    """Is the look at `i` the one to change FROM: "replace the arcade art with realistic 3D", "תחליף את המראה הריאליסטי למצויר", "מארקייד לריאליסטי". Only when both sides are named: the verb
    (or "from") before it, and after it "to", "with" or a Hebrew ל/ב on a word of looks."""
    def look(w):
        return any(p.fullmatch(w) for p in (_ARCADE, _REAL, _PHOTOREAL, _LOOK, _3D)) or w.lower() in ('cartoon', 'pixel')
    def target(run, n):
        return (_INTO.fullmatch(run[n]) and any(look(w) for w in run[n + 1:n + 5])) or (run[n][0] in 'לב' and look(run[n]))
    verbs = [n for n in range(i) if _FROM_TO.fullmatch(words[n])]
    if not verbs and not any(w[0] == 'מ' and look(w) and look(w[1:]) for w in words[max(0, i - 1):i + 1]):
        return False
    start = verbs[-1] + 1 if verbs else max(0, i - 1)
    return not any(target(words[:i + 1], n) for n in range(start, i + 1)) and any(target(words, n) for n in range(i + 1, len(words)))


def _negated(words: list, i: int) -> bool:
    if _replaced(words, i):
        return True
    before = words[:i]
    for n in range(len(before) - 1, -1, -1):
        refused_wish = n and _WISH.fullmatch(before[n]) and _NEGATOR.search(' ' + before[n - 1] + ' ')
        if _TURN.fullmatch(before[n]) or (_WISH.fullmatch(before[n]) and not refused_wish and not re.fullmatch('(?i)אל|not|to', before[n - 1] if n else '')):
            before = before[n + 1:]
            break
    window = ' ' + ' '.join(before[-_REACH:]) + ' '
    after = []
    for w in words[i + 1:]:
        if _TURN.fullmatch(w):
            break
        if not (_NINETIES.fullmatch(w) or _BARE_90.fullmatch(w) or _DECADE_OF.fullmatch(w) or w == 'של'):          # "90s arcade is not what I want", with its decade between
            after.append(w)
    return bool(_NEGATOR.search(window) or _REFUSED.search(window) or _NOT_WANTED.search(' '.join(before)) or _REFUSED_AFTER.match(' '.join(after)))


def _phrase(run, stop_at_and: bool) -> list:
    """The content words of one noun phrase, in the order of `run`: at most four, up to a preposition or a word that opens another phrase."""
    found = []
    for w in run:
        if _TURN.fullmatch(w) or w.lower() in ('and', 'or') or (found and _BREAK.fullmatch(w)):          # "avoid cartoon AND make it realistic": nothing is named after the "and"
            break
        if _SKIP.fullmatch(w) or _LINK.fullmatch(w) or _NINETIES.fullmatch(w) or _BREAK.fullmatch(w):
            continue
        found.append(w)
        if len(found) == 4 or (stop_at_and and re.match('[וو](?!ו)|שה', w) and len(w) > 3):          # "a football game AND-a-goalkeeper": the phrase begins here
            break
    return found


def _many(word: str) -> bool:
    return word.endswith(('ים', 'ות'))


def _level(thing: str) -> str | None:
    return None if _UNSEEN.fullmatch(thing) else STRONG if any(p.fullmatch(thing) for p in (_LOOK, _3D, _GAME)) else WEAK if _SEEN.fullmatch(thing) else UNKNOWN


def _about(words: list, i: int) -> str | None:
    """What the word at `i` ("realistic") describes: STRONG (the pictures, 3D, the game, or nothing named: "make it realistic"), WEAK (one thing that is drawn: a car, a street, a person), UNKNOWN
    (a noun no list has) or None (what is not drawn: physics, a punch). Hebrew and Arabic: the noun before it, the one that agrees with it in number ("the punches of the player are realistic": the punches).
    English: the last word of the phrase after it ("realistic player combos": combos), and with none there the noun before it."""
    word = words[i]
    if word.isascii():
        after = []
        for w in words[i + 1:]:
            if after and w.lower().endswith('ing') and (_SEEN.fullmatch(after[-1]) or _GAME.fullmatch(after[-1])) and not (_UNSEEN.fullmatch(w) or _LOOK.fullmatch(w)):
                break                                                     # "realistic people fighting in a street": the people
            if _TURN.fullmatch(w) or _BREAK.fullmatch(w) or (after and (_SKIP.fullmatch(w) or _LINK.fullmatch(w))):
                break
            if not (_SKIP.fullmatch(w) or _LINK.fullmatch(w) or _NINETIES.fullmatch(w)):
                after.append(w)
        if after:
            if any(_DRY.fullmatch(w) for w in after):
                return None
            return STRONG if any(_LOOK.fullmatch(w) or _3D.fullmatch(w) for w in after[:3]) else _level(after[-1])
    elif any(w[0] == 'ב' and _UNSEEN.fullmatch(w) for w in [w for w in words[i + 1:i + 1 + _REACH] if not _SKIP.fullmatch(w)][:1]):
        return None                                                       # "not too realistic in the violence"
    things = _phrase(reversed(words[:i]), not word.isascii())
    if not things or _LOOK.fullmatch(things[0]):
        return STRONG
    if any(_DRY.fullmatch(w) for w in things):
        return None
    if word.isascii():
        return None if any(_UNSEEN.fullmatch(w) for w in things[:2]) else _level(things[0])
    hebrew = re.search('[א-ת]', word)
    if hebrew:
        if not _many(word) and any(_GAME.fullmatch(w) and not _many(w) for w in things[1:]) and word.endswith('סטי'):
            return STRONG                                                 # "a football game, realistic": the game, whatever its kind
        agree = [w for w in things if _many(w) == _many(word)] or things
        things = agree if not _many(things[0]) == _many(word) else things
    if any(_UNSEEN.fullmatch(w) for w in things[:2]):
        return None
    if not hebrew and any(_GAME.fullmatch(w) for w in things):
        return STRONG                                                     # Arabic: "a football game, realistic"
    levels = [_level(w) for w in things[:2]]
    return next((level for level in (STRONG, WEAK) if level in levels), UNKNOWN)


def _named(words: list, i: int, sentence: list, at: int) -> tuple:
    """(the look that the word at `i` of its clause (at `at` of its sentence) names, STRONG or WEAK); the look is None when the word is about something else. The words after it are read in
    its own clause only; what was said before a comma, and the decade, belong to the sentence ("classic arcade, hand-drawn, the nineties")."""
    word = words[i]
    if _PHOTOREAL.fullmatch(word):
        return 'realistic-3d', STRONG
    if _REAL.fullmatch(word):
        if _near(words, i, _PARTLY, before=1, after=0):
            return None, None
        if _ADVERB.fullmatch(word) or (i and _ADVERB.fullmatch(words[i - 1])):
            return ('realistic-3d', STRONG) if any(_LOOK.fullmatch(w) and not _ADVERB.fullmatch(w) for w in words[max(0, i - _REACH):i]) else (None, None)
        level = _about(words, i)
        return ('realistic-3d' if level else None), level
    beside = (words[i + 1:i + 2] if word.isascii() else []) + words[max(0, i - 1):i]
    if any(_UNSEEN.fullmatch(w) for w in beside + [w for w in words[max(0, i - 2):i - 1] if words[i - 1] == 'של']):
        return None, None                                                                      # arcade sounds, the pace of an arcade
    level = WEAK if any(_FEEL.fullmatch(w) for w in beside) else STRONG                        # "arcade feel" is said of the play as much as of the pictures
    drawn = any(_LOOK.fullmatch(w) or _DRAW.fullmatch(w) for w in sentence[max(0, at - _REACH - 1):at])
    if any(_MACHINE.fullmatch(w) or re.match('ב?אולמ', w) for w in beside):                    # an arcade machine is a thing in the game, unless the pictures are to look like the ones on it
        drawn = drawn or (any(_LIKE.fullmatch(w) for w in sentence[max(0, at - _REACH - 1):at]) and any(_LOOK.fullmatch(w) for w in sentence)) or bool([w for w in _phrase(words[i + 1:], False)[-1:] if _LOOK.fullmatch(w)])
        return ('arcade-90s' if drawn and not any(_AROUND.fullmatch(w) for w in sentence) else None), STRONG
    nineties = any(_of_the_nineties(sentence, n) for n in range(max(0, at - _DECADE_REACH), min(len(sentence), at + 1 + _DECADE_REACH)))
    if not nineties and any(_OTHER_DECADE.fullmatch(w) for w in sentence):
        return None, None                                                                      # the arcade of another decade is not this look
    if _near(words, i, _RETRO, before=1, after=1) and not any(_PIXEL.fullmatch(w) for w in sentence):
        return 'arcade-90s', level
    after = 2 if word.isascii() else 0                                                         # "arcade style" in English; the word of looks comes first in Hebrew and Arabic
    if nineties or ((_near(sentence, at, _LOOK, before=_REACH, after=0) or _near(words, i, _LOOK, before=0, after=after)) and not any(_UNSEEN.fullmatch(w) for w in words[i + 1:i + 3])):
        return 'arcade-90s', level
    return None, None


def _takes_back(words: list, i: int) -> str | None:
    """How much the refused word at `i` takes back: STRONG, the look itself; WEAK, one thing that is drawn ("the street need not be realistic"); None, neither ("no realistic blood")."""
    if not _ARCADE.fullmatch(words[i]):
        return _about(words, i)
    things = _phrase(words[i + 1:] if words[i].isascii() else reversed(words[:i]), False)
    return STRONG if not things or _LOOK.fullmatch(things[0]) else None


def read(text: str) -> Asked:
    """The look the customer's words ask for. Bounded: one pass over the words of the text, each word read with its own clause."""
    said = re.sub('[\u064b-\u0652]', '', re.sub('[’‘`׳]', "'", text or ''))          # one apostrophe; no Arabic vowel marks
    said = re.sub(r'(?i)\b(?:photo|hyper|ultra)[\s-]*realis', 'photorealis', said)
    said = re.sub('(?:פוטו|היפר|אולטרה)[\\s\u05be-]*(?=ר[יא])', 'פוטו', said)
    said = re.sub('[-\u05be–—_/]', ' ', said)
    said = re.sub(r'(ממד(?:י|ית|יים|יות)?\s+)ריאלי(?:ת|ים|ות)?(?!\w)', r'\1ריאליסטי', said.replace('מימד', 'ממד'))
    said = re.sub(r'(?i)\blifelike(?=(?:\s+\w+)?\s+(?:graphics|look|art|visuals|style)\b)', 'realistic', said)
    said = re.sub(r"(?i)\b(?:anything|everything)\s+(?:but|except)\b|(?:הכל|הכול|כל\s+דבר)\s+(?:חוץ|מלבד)(?=\s)", ' not ', said)          # "anything but realistic"
    said = re.sub(r"(?i)\?\s*(?:לא\s*,?\s*תודה|no\s*,?\s*(?:thanks|thank\s+you)|لا\s*[،,]?\s*شكرا)", ' לא רוצה. ', said)                                   # "realistic? no thanks": one sentence
    wanted, things = {}, {}          # look -> is it asked for: by a strong word, by a thing that is drawn
    doubts, weak, unknown = [], [], []
    for part in _SENTENCES.split(said):
        clauses = [c.split() for c in _CLAUSES.split(part)]
        sentence, start = [w for c in clauses for w in c], 0
        for words in clauses:
            for i, word in enumerate(words):
                if not (_ARCADE.fullmatch(word) or _REAL.fullmatch(word) or _PHOTOREAL.fullmatch(word)):
                    continue
                lo, hi = max(0, i - _CLAUSE_REACH), i + 1 + _CLAUSE_REACH          # bounded, however long a clause with no comma is
                near, k = words[lo:hi], i - lo
                if _negated(near, k):          # "not arcade" takes back what was said before it, and a later wish may bring it back
                    name, level = 'arcade-90s' if _ARCADE.fullmatch(word) else 'realistic-3d', _takes_back(near, k)
                    if level in (STRONG, WEAK):
                        things[name] = False
                    if level is STRONG:
                        wanted[name] = False
                    continue
                around = max(0, start + i - _CLAUSE_REACH)
                look, level = _named(near, k, sentence[around:start + i + 1 + _CLAUSE_REACH], start + i - around)
                said_here = ' '.join(near[max(0, k - 2):k + 3])[:80]
                if look:
                    (wanted if level is STRONG else things)[look] = True
                    if level is not STRONG:
                        weak.append((look, said_here))
                    if level is UNKNOWN:
                        unknown.append(said_here)
                elif not _ARCADE.fullmatch(word):
                    doubts.append(said_here)
            start += len(words)
    found = tuple(look for look in LOOKS if wanted.get(look)) or tuple(look for look in LOOKS if things.get(look) and wanted.get(look) is not False)
    hinted = tuple(look for look in LOOKS if things.get(look) and look not in found)
    if len(found) > 1:
        return Asked(None, f'the request asks for {len(found)} looks ({", ".join(found)}): none was chosen, the pictures are drawn in the usual look', found, hinted)
    notes = []
    if hinted:
        notes.append('said of one thing in the picture, so the look asked for in the request stays: ' + '; '.join(dict.fromkeys([w for look, w in weak if look in hinted][:3])))
    if unknown and 'realistic-3d' in found and not wanted.get('realistic-3d'):
        notes.append('the realistic look was chosen by a word about something that is not in the lists: ' + '; '.join(dict.fromkeys(unknown[:3])))
    if doubts and 'realistic-3d' not in found:
        notes.append('not read as a look, because it does not describe the pictures or anything that is drawn: ' + '; '.join(dict.fromkeys(doubts[:3])))
    return Asked(found[0] if found else None, '. '.join(notes) or None, found, hinted)


CARTOON_ONLY = '2D cartoon only, never photorealistic.'
# Phrases that ask for the photo itself, or refuse the cartoon the consent is for: never beside a person's picture. A refusal is one only when it ends there: "not drawn too big", "without drawn
# borders" and "not animated yet" are about something else, and taking words out of them would turn their meaning around.
_ENDS = r"(?=\s*(?:[,.;:!?)]|$)|\s+(?:and|but|or)\b)"
_LIKE_A_PHOTO = re.compile(r"(?i)\b(?:not?|never|without|isn'?t|instead\s+of)\s+(?:be\s+)?(?:an?\s+|the\s+|any\s+)?(?:look(?:ing)?\s+(?:like\s+)?(?:an?\s+)?)?"
                           r"(?:cartoon(?:s|ish|y|ed)?(?:[\s-]+(?:look|style|art|graphics|character|figure))?(?:" + _ENDS + r"|(?=\s+(?:in|on|at|with)\b))|(?:drawn|drawings?|illustrat(?:ed|ions?)|animated|anime)(?:[\s-]+(?:look|style|art|graphics|character|figure))?" + _ENDS + r")|"
                           r"(?<![א-ת])ו?(?:לא|בלי)\s+(?:מראה\s+)?(?:מצויר(?:ת|ים|ות)?|קריקטורה|קומיקס)(?=\s*(?:[,.;:!?)]|$))|\b(?:an?\s+)?(?:true|exact|perfect|real)[\s-]+likeness\b|\b(?:exactly|just|looks?|looking)\s+(?:like|as)\s+(?:in\s+)?(?:the|a|his|her|their|my)\s+(?:real\s+)?photo(?:graph)?\b|"
                           r"\bphoto(?:graph)?[\s-]*(?:quality|like|real|accurate)\b|\blive[\s-]action\b|\b(?:an?\s+)?(?:film|movie)\s+still\b|\b(?:shot|taken|photographed)\s+(?:on|with)\s+(?:an?\s+)?(?:dslr|camera|film)\b|\bdslr\b|\breal[\s-]life\b")
# Every word of realism, whatever it describes and whatever look was read: beside a person's picture there is no weak one. The physics of the game is the one exception.
_REALISM = (r"(?:(?:an?\s+)?(?:(?:photo|hyper|ultra|semi|super)[\s-]*)?realis(?:tic(?:ally)?|m)\b(?!\s+(?:\w+\s+)?physics\b)|\b(?:like\s+)?(?:an?\s+)?real\s+photo(?:graph)?s?\b|\bphotographic\b|\blife[\s-]?like\b|\btrue[\s-]to[\s-]life\b|"
            r"\b(?:cg|cgi|unreal\s+engine)\b|\b(?:3|three)[\s-]*d\s+render(?:ed|ing|s)?\b)")
_ASKS_REALISM = re.compile(r"(?i)\b(?:in\s+)?" + _REALISM)
_REALISTIC_WORDS = re.compile(_ASKS_REALISM.pattern + r"|\b(?:3|three)[\s-]*d(?:imension(?:al|s)?)?\b|\brender(?:ed|ing|s)?\b")
_NOT_BEFORE = re.compile(r"(?i)\b(?:no|not|never|non|without|less|\w+n'?t)[\s-]+(?:(?:an?|the|any|too|very|so|that|overly|fully|be|look|looking)\s+)*$")          # "no realistic blood" agrees with a cartoon, and stays whole


def for_a_person(look: str | None, *texts: str) -> tuple:
    """(is this request to be a cartoon in so many words, the texts for it). A request that carries a customer's photo, or a drawing made from it, may not bring a realistic look in through the
    description of the game: when the look was refused for the photo (of_a_photo), or any word of the texts asks for realism, those words are taken out and the request says what it is.
    It does not depend on how `read` weighed the words: "a realistic portrait of my son" is enough."""
    if of_a_photo(look)[1] is None and not any(_LIKE_A_PHOTO.search(t) or _ASKS_REALISM.search(t) for t in texts):
        return False, texts
    def clean(t):
        t = _LIKE_A_PHOTO.sub(' ', t)
        t = _REALISTIC_WORDS.sub(lambda m: m.group() if _NOT_BEFORE.search(m.string[:m.start()]) else ' ', t)
        t = re.sub(r'\s+([,.;])', r'\1', re.sub(r'\s{2,}', ' ', t))
        t = re.sub(r'(?i)(?:\s*[,;])+(?=\s*[.;,]|$)|\s+(?:and|or|with|in|but)(?=\s*(?:[,.;]|$))', '', t)          # what stood around a removed word
        t = re.sub(r'(?i)^\s*(?:of|and|or|but)\s+|\s+(?:who|that|which)\s+(?:is|are|looks?)(?=\s*(?:[,.;]|$))', '', t)
        return t.strip(' ,;') or 'a game'
    return True, tuple(clean(t) for t in texts)


def asked(full_prompt: str) -> Asked:
    """The look asked for in a build's request: the customer's request (their later changes are added to it by the conversation) and their recorded answer about the
    picture. The rest of the approved brief is written by the platform and is not read."""
    from .capability_planner import recorded_picture_answer
    from .site_content.facts import request_text
    return read('\n'.join(t for t in (request_text(full_prompt), recorded_picture_answer(full_prompt or '')) if t))
