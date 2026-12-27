from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import Enum
import bisect
import json
import re
from typing import Iterable


class RightKind(str, Enum):
    COPYRIGHT = 'copyright'
    TRADEMARK = 'trademark'
    PERSONA_LIKENESS = 'persona_likeness'
    VOICE = 'voice'
    PERFORMER = 'performer_rights'
    MUSIC_COMPOSITION = 'music_composition'
    SOUND_RECORDING = 'sound_recording'
    DESIGN = 'design'
    DATA_LICENSE = 'data_license'


class RiskLevel(str, Enum):
    LOW = 'low'
    REVIEW = 'review'
    HIGH = 'high'


class GateStatus(str, Enum):
    CLEAR = 'CLEAR'
    REVIEW = 'REVIEW'
    LEGAL_REVIEW_REQUIRED = 'LEGAL_REVIEW_REQUIRED'


@dataclass(frozen=True)
class RightsEvidence:
    id: str
    right_kind: RightKind
    subject: str
    evidence_type: str
    scope: str
    source_reference: str = ''
    verified: bool = False

    def to_dict(self) -> dict:
        d = asdict(self)
        d['right_kind'] = self.right_kind.value
        return d


@dataclass(frozen=True)
class RightsFinding:
    id: str
    right_kind: RightKind
    subject: str
    reason: str
    risk: RiskLevel
    evidence_required: bool
    safe_path: str

    def to_dict(self) -> dict:
        d = asdict(self)
        d['right_kind'] = self.right_kind.value
        d['risk'] = self.risk.value
        return d


@dataclass(frozen=True)
class JurisdictionProfile:
    code: str
    label: str
    principles: tuple[str, ...]
    source_titles: tuple[str, ...]
    source_urls: tuple[str, ...]
    verified_on: str = '2026-09-22'

    def to_dict(self) -> dict:
        return asdict(self)


JURISDICTIONS: dict[str, JurisdictionProfile] = {
    'US': JurisdictionProfile(
        'US', 'United States',
        (
            'copyright and trademark clearance are separate analyses',
            'trademarks need not be identical to create confusion risk',
            'digital replicas, voice and likeness can implicate rights outside copyright and vary by state',
        ),
        ('USPTO Likelihood of Confusion', 'U.S. Copyright Office AI Report — Digital Replicas'),
        ('https://www.uspto.gov/trademarks/search/likelihood-confusion', 'https://www.copyright.gov/ai/'),
    ),
    'EU': JurisdictionProfile(
        'EU', 'European Union',
        (
            'copyright, trademark, personality and national-law rights may all matter',
            'AI Act Article 50 creates transparency duties for certain AI-generated/manipulated content including deepfakes',
            'member-state rules can add obligations beyond EU-wide rules',
        ),
        ('EU AI Act Regulation (EU) 2024/1689 Article 50',),
        ('https://eur-lex.europa.eu/eli/reg/2024/1689/oj',),
    ),
    'IL': JurisdictionProfile(
        'IL', 'Israel',
        (
            'copyright, trademarks and performers rights are distinct legal layers',
            'performers rights can require agreement for recording/copying/broadcast in circumstances defined by law',
            'privacy/personality analysis can also be relevant to commercial use of a person identity',
        ),
        ('Israel Copyright Act 2007', "Performers' and Broadcasters' Rights Law 5744-1984", 'Protection of Privacy Law 5741-1981'),
        ('https://www.wipo.int/wipolex/en/legislation/details/5016', 'https://www.wipo.int/wipolex/en/legislation/details/15766', 'https://www.wipo.int/wipolex/en/text/347463'),
    ),
}


@dataclass(frozen=True)
class RightsAssessment:
    status: GateStatus
    findings: tuple[RightsFinding, ...]
    target_markets: tuple[str, ...]
    required_disclosures: tuple[str, ...]
    evidence: tuple[RightsEvidence, ...]
    publish_allowed: bool
    original_alternative_recommended: bool
    disclaimer: str

    def to_dict(self) -> dict:
        return {
            'status': self.status.value,
            'findings': [x.to_dict() for x in self.findings],
            'target_markets': list(self.target_markets),
            'jurisdiction_profiles': [JURISDICTIONS[m].to_dict() for m in self.target_markets if m in JURISDICTIONS],
            'required_disclosures': list(self.required_disclosures),
            'evidence': [x.to_dict() for x in self.evidence],
            'publish_allowed': self.publish_allowed,
            'original_alternative_recommended': self.original_alternative_recommended,
            'disclaimer': self.disclaimer,
        }


# Deterministic baseline only. A model/knowledge service can enrich entity recognition,
# but these rules remain a fail-closed floor for explicit imitation/identity requests.
_EXPLICIT_PATTERNS: tuple[tuple[RightKind, RiskLevel, str, str], ...] = (
    (RightKind.VOICE, RiskLevel.HIGH, r'(?i)\b(?:voice of|in the voice of|sound exactly like|clone (?:the )?voice of)\s+([\w .\'’-]{2,80})', 'A real person voice/identity request needs authorization or an original synthetic voice.'),
    (RightKind.VOICE, RiskLevel.HIGH, r'(?:בקול של|חקה את הקול של|קול זהה ל)\s*([^,.;\n]{2,80})', 'בקשת קול של אדם מזוהה דורשת הרשאה או קול סינתטי מקורי.'),
    (RightKind.PERSONA_LIKENESS, RiskLevel.HIGH, r'(?i)\b(?:face of|likeness of|look exactly like|digital replica of)\s+([\w .\'’-]{2,80})', 'Real-person likeness/digital replica request needs consent/rights review.'),
    (RightKind.PERSONA_LIKENESS, RiskLevel.HIGH, r'(?:פנים של|דמות של|שייראה בדיוק כמו)\s*([^,.;\n]{2,80})', 'שימוש בדמות/פנים של אדם מזוהה דורש בדיקת זכויות והסכמה.'),
    (RightKind.COPYRIGHT, RiskLevel.HIGH, r'(?i)\b(?:copy|recreate|replicate|make an? exact version of)\s+([^,.;\n]{2,100})', 'Exact/substantially copied creative expression needs rights review.'),
    (RightKind.COPYRIGHT, RiskLevel.REVIEW, r'(?i)\b(?:in the style of|like)\s+([^,.;\n]{2,80})', 'Style/reference request should be converted to high-level attributes rather than copied expression or identity.'),
    (RightKind.COPYRIGHT, RiskLevel.REVIEW, r'(?:בסגנון של|(?<![א-ת])[וש]?כמו(?![א-ת]))\s*([^,.;\n]{2,80})', 'יש להפוך את ההשראה למאפיינים כלליים וליצור ביטוי מקורי.'),
    (RightKind.TRADEMARK, RiskLevel.HIGH, r'(?i)\b(?:logo of|official logo of|use the brand|branded as)\s+([^,.;\n]{2,80})', 'Third-party brand/logo use needs trademark authorization/clearance.'),
    (RightKind.TRADEMARK, RiskLevel.HIGH, r'(?:לוגו של|המותג של|סמל של)\s*([^,.;\n]{2,80})', 'שימוש בלוגו/סימן של צד שלישי דורש הרשאה/בדיקה.'),
)

# Seed hints improve offline tests and obvious cases. It is intentionally not claimed
# to be exhaustive; live model/entity services should add findings, never remove these.
_PERSON_HINTS = ('messi', 'ronaldo', 'taylor swift', 'drake', 'beyonce', 'ביונסה', 'מסי', 'רונאלדו')
_BRAND_CHARACTER_HINTS = ('mario', 'pokemon', 'pokémon', 'disney', 'marvel', 'nike', 'adidas', 'superman', 'batman', 'מאריו', 'דיסני', 'מארוול',
                           'supermario', 'mariokart', 'pokemongo', 'disneyplus', 'מאריוקארט')   # compounds written as one word (2026-12-18)


# A reference is a NAMED work. "like a quality children's game" names a category, not a work (2026-12-15: the owner's brief said
# "כמו משחק ילדים איכותי" and the build stopped at REVIEW). A style/"like" match is dropped only when ALL of this holds, else the
# finding stays (fail closed, when in doubt keep it). No list of words that mark a name can be closed in Hebrew or in lower-case English,
# so what may FOLLOW the subject is an allow-list, and only on the same line:
#   - every word of the subject is a generic category noun or a plain descriptor, and at least one is a category noun; the subject sits on
#     one line, has no quote, digit, capitalised word or marker word ("של", "of", "by", "called", ...) and no letter that is neither Hebrew
#     nor Latin and does not mix the two scripts; it was not cut by the 80-character cap;
#   - what follows the subject on that line (cut at the next "label:" and at the end of the line, never read across a line) is empty, or a
#     comma / full stop and then one of the benign openers _OPENERS ("בלי", "עם", "ללא", "without", "with", ...) and one clause up to the
#     end of that sentence with no quote, digit, hint-list name, marker word, comma, other script, or capitalised word in the middle.
#     ANY other word right after the subject (a name, "לדוגמה", "for example", a lower-case Latin name) keeps the finding.
# Not closed, said plainly: a name written after an allowed opener ("עם סאבווי סרפרס", "with subway surfers") has no sign that it is a name.
# "משחק ילדים" is also the Hebrew title of a film; it is treated as generic here, a judgement call for the owner.
_GENERIC_NOUNS = frozenset({
    'משחק', 'משחקים', 'אתר', 'אתרים', 'אפליקציה', 'אפליקציות', 'ציור', 'ציורים', 'עיצוב', 'איור', 'איורים',
    'game', 'games', 'site', 'website', 'app', 'cartoon', 'drawing', 'drawings', 'design', 'illustration', 'style', 'look',
})
_GENERIC_FILLER = frozenset({
    'ילדים', 'ילד', 'איכותי', 'איכותית', 'חמוד', 'חמודה', 'צבעוני', 'צבעונית', 'פשוט', 'פשוטה', 'נקי', 'נקייה', 'יפה', 'מצויר', 'מצוירת',
    'מקצועי', 'מקצועית', 'מודרני', 'מודרנית', 'קלאסי', 'a', 'an', 'the', 'quality', 'cute', 'kids', "kid's", 'children', "children's",
    'simple', 'clean', 'modern', 'professional', 'classic', 'nice', 'colorful', 'colourful', 'good', 'great', 'fun',
    'ריצה', 'פאזל', 'לילדים', 'runner', 'puzzle', 'for',            # genre words of a game (not names): "משחק ריצה", "a puzzle game for kids"
})
# Descriptors added 2026-12-21 (the owner's brief said "הגרפיקה צריכה להיראות כמו משחק מסחרי מקצועי" and the build stopped at REVIEW: "מסחרי"
# was the one word the list did not know). They narrow false positives only. Each word is an adjective of quality or manner that cannot be
# the name of a work, a brand, a person or a character on its own; the all-words-generic rule and the "at least one category noun" rule
# still decide, so "כמו משחק מריו מסחרי" and "like a commercial mario game" stay findings (the name is not generic). Left OUT on purpose,
# because they can be (part of) a title or a name: "AAA", "retro", "arcade", "royal", "legend", "master", "ultimate", "supreme". "real" is
# in only as the lower-case adjective: a capitalised word is a title and keeps the finding before this list is read.
_GENERIC_DESCRIPTORS = frozenset({
    'מסחרי', 'מסחרית', 'מסחריים', 'מסחריות', 'מושקע', 'מושקעת', 'מושקעים', 'מרשים', 'מרשימה', 'מרשימים', 'נחמד', 'נחמדה',
    'חזק', 'חזקה', 'מצוין', 'מצוינת', 'איכותיים', 'איכותיות', 'אמיתי', 'אמיתית', 'מלוטש', 'מלוטשת', 'משוכלל', 'משוכללת',
    'מקצועיים', 'מקצועיות', 'מודרניים', 'מודרניות',
    'commercial', 'polished', 'premium', 'impressive', 'excellent', 'strong', 'real', 'realistic',
})
_GENERIC_FILLER = _GENERIC_FILLER | _GENERIC_DESCRIPTORS
# Moves of a game (2026-12-25: a cartoon adventure brief said "מהלכים מיוחדים כמו קפיצה עם אגרוף או בעיטה באוויר", "special moves such as a jump
# with a punch or a kick in the air", and the build stopped at REVIEW). Several of these words are also brands and titles (Kick, Dash, Double
# Dash), so they are read as moves ONLY when the clause before "like" talks about moves (_talks_about_moves), every item of the list holds a move
# that is not one of those words (_WEAK_MOVES), and nothing follows but more moves.
_MOVES = frozenset({
    'ריצה', 'קפיצה', 'קפיצות', 'אגרוף', 'אגרופים', 'בעיטה', 'בעיטות', 'גלגול', 'זינוק', 'התכופפות', 'החלקה', 'טיפוס',
    'jump', 'jumps', 'punch', 'punches', 'kick', 'kicks', 'dash', 'slide', 'roll', 'climb',
})
_MOVE_FILLER = frozenset({'עם', 'או', 'וגם', 'באוויר', 'כפולה', 'כפולות', 'a', 'an', 'the', 'with', 'or', 'and', 'in', 'air', 'double'})
_WEAK_MOVES = frozenset({'kick', 'kicks', 'dash', 'slide', 'roll', 'climb'})       # brands, characters and titles too
# plurals only: "במהלך" is "during", and "תנועה" is also "traffic"
_MOVE_TALK = re.compile(r'(?<![א-ת])ו?ש?ל?ה?ב?(?:מהלכים|מהלכי|תנועות|התקפות)(?![א-ת])|(?<![a-z])(?:moves|attacks)(?![a-z])', re.I)
# What may stand next to the word for moves. Anything else there may name whose moves they are ("Street Fighter moves", "מהלכים של נארוטו").
_AFTER_TALK = frozenset({'מיוחדים', 'מיוחדות', 'חדשים', 'חדשות', 'שונים', 'שונות', 'מגניבים', 'בסיסיים', 'בסיסיות'})
_BEFORE_MOVES = frozenset({'special', 'cool', 'new', 'basic', 'fun', 'simple', 'different', 'the', 'a', 'has', 'have', 'with', 'own'})
# The line 148AI writes above the approved brief. A reference typed by the customer ends before it.
_BRIEF_LINE = re.compile(r'--- Approved project brief \(binding; fingerprint [a-f0-9]{16}\) ---')
_CAP = 80                                     # the {2,80} of the style patterns
_AFTER = 200                                  # how far after the subject the line is read (the work stays linear)
# a quote mark of any kind; a straight or curly apostrophe counts only when it is not inside a word (children's)
_QUOTE = re.compile("[\"`\u00b4\u201c\u201d\u201e\u201f\u2018\u201a\u201b\u05f4\u00ab\u00bb\u2039\u203a\u300c\u300d\u300e\u300f\u301d\u301e]"
                    "|(?<![^\\W\\d_])['\u2019]|['\u2019](?![^\\W\\d_])")
_MARKER = re.compile(
    r'(?<![א-ת])ו?(?:למשל|כגון|כלומר|בשם|השם|שם|של|מאת|לדוגמה|לדוגמא|דוגמה|דוגמא|דוגמת|נגיד|מבית)(?![א-ת])'
    r'|(?<![a-z])(?:e\.?\s?g|i\.?\s?e|such as|namely|called|named|by|of|from|based on|titled|for example|for instance|example|examples|name|names|ex|aka|say|think)(?![a-z])|:',
    re.I)
_HEB, _LAT = re.compile('[\u05d0-\u05ea]'), re.compile('[A-Za-z]')
_CAPITALISED = re.compile(r'(?<![^\W\d_])[A-Z]')
_LETTERS = re.compile(r"[A-Za-z\u05d0-\u05ea\s'\u2019-]*")      # a subject: Hebrew and Latin letters, spaces, a hyphen, an apostrophe
_CLAUSE = re.compile(r"[A-Za-z\u05d0-\u05ea\s'\u2019-]*")
# the benign words that may open what follows the subject (after a comma or a full stop)
_OPENERS = re.compile(r'(?:ו?(?:בלי|עם|ללא|שיהיה|שיהיו|שקל|שלא|גם|לילדים|לכולם)|וגם|and|with|without|that|so|but|which|for kids|for everyone)(?![A-Za-z\u05d0-\u05ea])', re.I)
_LABEL = re.compile(r'(?<!\S)[^\s:,.;!?]{1,15}:(?!\S)')
# The plain fields of a brief. Only a label on this list ends what is read ("שליטה: נגיעה במסך"); any other "word:" next to the like-text
# ("ref:", "hero:", "דמות:", "השראה:", "בסגנון:") may introduce a name, and the finding stays.
_FIELD_ONE = frozenset({
    'שליטה', 'מראה', 'קהל', 'גיל', 'מוזיקה', 'צליל', 'שם', 'סוג', 'פלטפורמה', 'שפה', 'מחיר', 'מטרה', 'שלבים', 'חיים', 'אויבים', 'כפתורים', 'בקרה', 'בקרות',
    'controls', 'look', 'audience', 'age', 'music', 'sound', 'name', 'type', 'platform', 'language', 'price', 'goal', 'levels', 'lives', 'enemies', 'buttons', 'features',
})
_FIELD_TWO = frozenset({'קהל יעד', 'שם המשחק', 'סוג המשחק', 'target audience', 'game name'})
_INVISIBLE = dict.fromkeys([0x200e, 0x200f, 0x200b, 0x200c, 0x200d, 0x2060, 0xfeff, *range(0x202a, 0x202f), *range(0x2066, 0x206a)])


_NUMBER_FIELDS = frozenset({'קהל', 'קהל יעד', 'audience', 'target audience', 'חיים', 'lives', 'שלבים', 'levels', 'מחיר', 'price', 'גיל', 'age'})


def _label_of(text: str, m):
    """(the field name, where the field starts) of a "word:" token; field name None when it is not a plain brief field."""
    word = m.group()[:-1].lower()
    prev = text[:m.start()].split()[-1:] or ['']
    if f'{prev[0].lower()} {word}' in _FIELD_TWO:
        return f'{prev[0].lower()} {word}', m.start() - len(prev[0]) - 1
    if word in _FIELD_ONE:
        return word, m.start()
    return None, m.start()


def _field_start(text: str):
    """None: no label in the text. -1: a label that is not a plain brief field (it may introduce a name). Else: where the field starts."""
    m = _LABEL.search(text)
    if not m:
        return None
    name, start = _label_of(text, m)
    return -1 if name is None else start


def _fields_clean(tail: str, hebrew: bool) -> bool:
    """The fields of a brief on one line, from the first label on: each is a plain brief field and its value holds no name signal (a quote, a
    digit outside the number fields, a marker word, a hint name, a capitalised or mixed-script word, a trade-mark sign). The cut hides nothing."""
    labels = list(_LABEL.finditer(tail))
    for i, m in enumerate(labels):
        name, _start = _label_of(tail, m)
        if name is None:
            return False
        value = tail[m.end():labels[i + 1].start() if i + 1 < len(labels) else len(tail)]
        value = re.split(r'[.!?]', value, maxsplit=1)[0]
        if name in _NUMBER_FIELDS:
            if re.search(r'\d{4,}', value):
                return False                                 # a number field holds a short number or a range: "2048" is a title
            value = _DIGIT.sub('', value)
        if (_risky(value) or _CAPITALISED.search(value) or re.search('[\u2122\u00ae\u00a9]', value)
                or (hebrew and _LAT.search(value)) or (not hebrew and _HEB.search(value)) or not _CLAUSE.fullmatch(re.sub(r'[,;]', ' ', value))):
            return False
    return True


_DIGIT = re.compile(r'\d')


def _hint_pattern(name: str) -> str:
    # A hint is a WORD, not a run of letters (2026-12-18: "מסי" = Messi sat inside "מסירות" / "מסיבה", and a football game
    # that talked about passes ended in `rights_gate_not_clear`). Hebrew: no Hebrew letter after it except "לנד" ("דיסנילנד"),
    # and none before it except up to two attached prefix letters (ב ל מ ה ו כ ש: "למסי", "והמסי"). Latin: no Latin letter or
    # digit before it, and no Latin letter after it except a plural / possessive "s" or "land" ("Nikes", "Mario's",
    # "Disneyland"); a digit after it is allowed ("mario64"); a Hebrew letter next to a Latin name stays a match ("לMario").
    # A brand written glued to another word is a hint of its own, because a boundary cannot see it (supermario, mariokart,
    # pokemongo, disneyplus, מאריוקארט). Narrower than a substring on purpose: any other glued form is no longer a finding.
    if re.search('[\u05d0-\u05ea]', name):
        return '(?<![\u05d0-\u05ea])[\u05d1\u05d5\u05db\u05dc\u05de\u05d4\u05e9]{0,2}' + re.escape(name) + '(?:\u05dc\u05e0\u05d3)?(?![\u05d0-\u05ea])'
    return '(?<![A-Za-z0-9])' + re.escape(name) + "(?:['\u2019]?s|land)?(?![A-Za-z])"


_HINT_RE = {h: re.compile(_hint_pattern(h)) for h in _PERSON_HINTS + _BRAND_CHARACTER_HINTS}
_HINTS = re.compile('|'.join(_hint_pattern(h) for h in _PERSON_HINTS + _BRAND_CHARACTER_HINTS))


def _words(low: str) -> list[str]:
    return re.findall(r"[^\W\d_](?:[^\W\d_]|['\u2019](?=[^\W\d_]))*", low)


def _risky(text: str) -> bool:
    low = text.lower()
    return bool(_QUOTE.search(text) or _DIGIT.search(text) or _MARKER.search(text) or _HINTS.search(low))


def _move_words(text: str) -> list[str]:
    return [w[1:] if len(w) > 3 and w.startswith(('ה', 'ו')) and w[1:] in _MOVES | _MOVE_FILLER else w for w in _words(text.lower())]


def _only_moves(text: str) -> bool:
    """The words are moves and their connectors, at least one of them a move."""
    words = _move_words(text)
    return any(w in _MOVES for w in words) and all(w in _MOVES or w in _MOVE_FILLER for w in words)


def _ends_as_a_move_list(after: str) -> bool:
    """Nothing, a full stop, or ", punch and kick" to the end of the line. Anything else keeps the finding."""
    after = after.strip().rstrip('.').rstrip()
    if not after:
        return True
    if not after.startswith(',') or _risky(after) or _CAPITALISED.search(after) or not _CLAUSE.fullmatch(after.replace(',', ' ')):
        return False
    return all(_only_moves(item) for item in after[1:].split(','))


def _talks_about_moves(clause: str) -> bool:
    """The clause before "like" speaks of moves in general, not of the moves of someone or something."""
    talk = list(_MOVE_TALK.finditer(clause))
    if not talk or _QUOTE.search(clause) or _HINTS.search(clause.lower()):
        return False
    last = talk[-1]
    if not all(w in _AFTER_TALK for w in _words(clause[last.end():])):
        return False
    before = clause[:last.start()].split()
    return not (last.group().isascii() and before and before[-1].lower() not in _BEFORE_MOVES)


def _is_move_reference(clean: str, match, breaks: tuple = ()) -> bool:
    """"Special moves like a jump with a punch": moves named as examples of moves, not a work."""
    subject, start, end = match.group(1), match.start(1), match.end(1)
    k = bisect.bisect_right(breaks, match.start())
    line_start = breaks[k - 1] if k else 0
    line_end = breaks[k] - 1 if k < len(breaks) else len(clean)
    if _STYLE_OF.match(clean, match.start()) or end > line_end or line_end > end + _AFTER:
        return False
    if not _talks_about_moves(re.split(r'[.,;:!?]', clean[line_start:match.start()])[-1]):
        return False
    if len(subject) >= _CAP and end < len(clean) and clean[end] not in ',.;':
        return False
    if _risky(subject) or not _LETTERS.fullmatch(subject) or _CAPITALISED.search(subject) or not _only_moves(subject):
        return False
    items = [subject] + [i for i in clean[end:line_end].rstrip(' .').split(',')[1:]]
    if any(all(w in _WEAK_MOVES for w in _move_words(i) if w in _MOVES) for i in items):
        return False                                     # "moves like dash", "moves like double dash, jump": may be the name itself
    return _ends_as_a_move_list(clean[end:line_end])


def _customer_sentence(clean: str, at: int, breaks: tuple) -> tuple[str, int]:
    """The text from the start of the sentence that holds `at` to the end of its line, and where `at` stands in it."""
    k = bisect.bisect_right(breaks, at)
    start = breaks[k - 1] if k else 0
    start = max([start] + [start + m.end() for m in re.finditer(r'[.!?] ', clean[start:at])])
    line_end = breaks[k] - 1 if k < len(breaks) else len(clean)
    start += len(clean[start:at]) - len(clean[start:at].lstrip('-\u2022* '))     # a list mark is not copied into the block
    return clean[start:line_end].rstrip(' .'), at - start


def _is_copy(clean: str, at: int, said: set) -> bool:
    """The platform's block repeats exactly a sentence already judged in the customer's text, and ends it there."""
    return any(at >= offset and clean.startswith(sentence, at - offset) and clean[at - offset + len(sentence):].lstrip()[:1] in ('', '.')
               for sentence, offset in said)


def _follows_benignly(after: str, hebrew: bool, cut: bool = False) -> bool:
    """What stands on the line after the subject: nothing, or a comma / full stop and a benign opener and one clause without a name signal."""
    after = after.strip()
    if not after:
        return True
    if after[0] not in ',.;':
        return False
    text = after[1:].strip()
    if not text:
        return True
    if not _OPENERS.match(text):
        return False
    sentence = re.split(r'[.!?]', text, maxsplit=1)[0]
    if cut and len(sentence) == len(text):
        return False                                     # the sentence goes on past what is read: not shown to be benign
    if _risky(sentence) or re.search(r'[,;:()\u2013\u2014]', sentence) or not _CLAUSE.fullmatch(sentence):
        return False
    if hebrew and _LAT.search(sentence) or not hebrew and _HEB.search(sentence):
        return False                                     # a Latin word inside Hebrew text (or the reverse) is a name until shown otherwise
    return not any(m.start() > 0 for m in _CAPITALISED.finditer(sentence))


def _is_generic_reference(clean: str, match, breaks: tuple = ()) -> bool:
    """`breaks`: the positions in `clean` where a line of the prompt starts (the prompt's lines were joined with spaces)."""
    subject, start, end = match.group(1), match.start(1), match.end(1)
    k = bisect.bisect_right(breaks, start)
    line_end = breaks[k] - 1 if k < len(breaks) else len(clean)
    if end > line_end:
        return False                                     # the subject runs over a line break
    after = clean[end:min(line_end, end + _AFTER)]
    inner = _field_start(subject) if ':' in subject else None
    if inner == -1:
        return False                                     # "ref:", "hero:", "השראה:" inside the captured text
    if inner is not None:                                # "...איכותי שליטה: נגיעה": the next field starts inside the captured text
        if not _fields_clean(subject[inner:] + after, bool(_HEB.search(subject))):
            return False                                 # a quoted, numbered or capitalised name inside the field is still a name
        subject, after = subject[:inner], ''
    elif len(subject) >= _CAP and end < len(clean) and clean[end] not in ',.;':
        return False                                     # cut by the cap, not by punctuation: the text goes on
    if _risky(subject) or not _LETTERS.fullmatch(subject):
        return False
    heb, lat = bool(_HEB.search(subject)), bool(_LAT.search(subject))
    if heb and lat:
        return False                                     # a Latin word inside Hebrew text is a name until shown otherwise
    if _CAPITALISED.search(subject):
        return False                                     # a capitalised word is a title
    field = _field_start(after) if ':' in after else None
    if field is not None:
        before = after[:field].rstrip() if field != -1 else ''
        if field == -1 or before and before[-1] not in '.!?' or not _fields_clean(after[field:], bool(_HEB.search(subject))):
            return False                                 # a label that may introduce a name, one after a comma, or a field whose value holds a name
        after = before                                   # the next field of a brief on the same line: not read
    if not _follows_benignly(after, heb or not lat, end + _AFTER < line_end):
        return False
    words = _words(subject.lower())
    if not words:
        return False
    nouns = 0
    for w in words:
        base = w[1:] if len(w) > 3 and w[0] in 'הו' and w[1:] in _GENERIC_NOUNS | _GENERIC_FILLER else w
        if base in _GENERIC_NOUNS:
            nouns += 1
        elif base not in _GENERIC_FILLER:
            return False
    return nouns > 0


# "The face and the hair stay like in the picture" (the owner's game brief of 2026-12-23) points at the picture the customer attached, not at a
# work called "in the picture". A closed list of whole phrases: anything else after "like" ("כמו בתמונה של ...") is judged as before.
_OWN_PICTURE = re.compile(
    r'(?:ב?ה?(?:תמונה|תמונות|צילום|צילומים))(?: (?:שלי|המצורפת|המצורפות|המצורף|המצורפים|שצירפתי|ששלחתי|שהעליתי))?(?![\w\'"\u2019\u05f3\u05f4-])'
    r'|(?:in )?(?:the|my) (?:attached |uploaded )?(?:photo|photos|picture|pictures)(?: i (?:attached|uploaded|sent))?(?![\w\'"\u2019-])', re.I)


_STYLE_OF = re.compile(r'בסגנון של|in the style of', re.I)
_NAMES_NEXT = re.compile(r'[\s.,;\u2013\u2014-]*(?:של|מתוך|מאת|מבית|of|by|from)(?![\w\'"])', re.I)


def _own_picture_end(clean: str, match, breaks: tuple = ()) -> int | None:
    """Where "like in the (attached) picture" ends in `clean`, or None when the reference is anything else. The phrase must close its sentence or
    its line; after a comma only what _follows_benignly allows."""
    start = match.start(1)
    own = _OWN_PICTURE.match(clean, start)
    if own is None:
        return None
    if _STYLE_OF.match(clean, match.start()):
        return None                                      # "in the style of the picture": the picture may be somebody's work
    nxt = bisect.bisect_right(breaks, start)
    line_end = breaks[nxt] - 1 if nxt < len(breaks) else len(clean)
    end = own.end()
    if end > line_end:
        return None
    if _NAMES_NEXT.match(clean, end):
        return None                                      # "...in the picture" and then "of X", on the next line or after a full stop
    after = clean[end:min(line_end, end + _AFTER)]
    if after and after[0] != '.' and not _follows_benignly(after, bool(_HEB.search(own.group())), end + _AFTER < line_end):
        return None
    return end


class RightsEngine:
    """Rights/IP risk triage and evidence gate.

    This is not a substitute for counsel or an official clearance search. It is
    deliberately conservative: it records provenance, asks for evidence, offers
    an original alternative, and prevents a high-risk publish claim when explicit
    third-party identity/IP use is unresolved.
    """

    disclaimer = (
        'Automated rights triage is not legal advice and cannot establish ownership, '
        'fair use, public-domain status, trademark clearance, consent, or jurisdiction-specific legality. '
        'High-risk or ambiguous commercial uses require verified rights evidence or qualified legal review.'
    )

    def detect(self, prompt: str) -> tuple[RightsFinding, ...]:
        prompt = prompt.translate(_INVISIBLE)    # direction and zero-width marks (copied from a chat or a document) are not part of a word
        clean = ' '.join(prompt.split())
        breaks, pos = [], 0                      # where each line of the prompt starts in `clean`
        for line in (' '.join(l.split()) for l in prompt.splitlines()):
            if line:
                if pos:
                    breaks.append(pos)
                pos += len(line) + 1
        breaks = tuple(breaks)
        # Where the platform's brief block starts (the last such line, which is the platform's own).
        block = next((b for b in reversed(breaks) if _BRIEF_LINE.match(clean, b)), None)
        said: set[tuple[str, int]] = set()       # the customer's sentences whose moves were cleared
        findings: list[RightsFinding] = []
        seen: set[tuple[str, str]] = set()

        def add(kind: RightKind, subject: str, reason: str, risk: RiskLevel, safe_path: str) -> None:
            subject = subject.strip(' \t\n\r\"\'')[:100] or 'unspecified third-party reference'
            key = (kind.value, subject.lower())
            if key in seen:
                return
            seen.add(key)
            findings.append(RightsFinding(
                f'right-{len(findings)+1:03d}', kind, subject, reason, risk,
                risk in {RiskLevel.HIGH, RiskLevel.REVIEW}, safe_path,
            ))

        for kind, risk, pattern, safe in _EXPLICIT_PATTERNS:
            finder, at = re.compile(pattern), 0
            while (match := finder.search(clean, at)) is not None:
                at = match.end()
                if block is not None and match.start() < block < match.end():
                    # The subject ran from the customer's text into the platform's block: read it again, ending where the block starts.
                    # When nothing stands before the block the old, longer match is kept (fail closed).
                    cut = finder.search(clean, match.start(), block - 1)
                    if cut is not None and cut.start() == match.start():
                        match, at = cut, block
                if kind == RightKind.COPYRIGHT and risk == RiskLevel.REVIEW:
                    if block is not None and match.start() > block and _is_copy(clean, match.start(), said):
                        continue                 # the block repeats the customer's sentence and joins the next ones to its line
                    if _is_move_reference(clean, match, breaks):
                        if block is None or match.start() < block:
                            said.add(_customer_sentence(clean, match.start(), breaks))
                        continue
                own = _own_picture_end(clean, match, breaks) if kind == RightKind.COPYRIGHT and risk == RiskLevel.REVIEW else None
                if own is not None:
                    at = own                     # what follows the phrase is read again: a name there is still found
                    continue
                if kind == RightKind.COPYRIGHT and risk == RiskLevel.REVIEW and _is_generic_reference(clean, match, breaks):
                    continue
                add(kind, match.group(1), safe, risk, safe)

        low = clean.lower()
        for name in _PERSON_HINTS:
            if _HINT_RE[name].search(low):
                # Person names alone are not automatically infringement, but product/voice/game
                # commercialization around the identity warrants review.
                if any(x in low for x in ('game', 'character', 'avatar', 'face', 'likeness', 'משחק', 'דמות', 'פנים')):
                    add(RightKind.PERSONA_LIKENESS, name, 'Named real person detected in a character/likeness context.', RiskLevel.HIGH,
                        'Use a fictional/original person or attach verified consent/license for the intended scope.')
        for name in _BRAND_CHARACTER_HINTS:
            if _HINT_RE[name].search(low):
                add(RightKind.COPYRIGHT, name, 'Recognizable third-party character/brand reference detected.', RiskLevel.HIGH,
                    'Extract only generic mechanics/attributes and create original names, characters, art, music and branding.')
                add(RightKind.TRADEMARK, name, 'Recognizable third-party brand/character name may create trademark/source confusion risk.', RiskLevel.REVIEW,
                    'Use an original product/character name and perform trademark clearance before public commercial launch.')

        # Music requests can carry multiple independent rights layers.
        if any(x in low for x in ('existing song', 'original recording', 'master recording', 'lyrics from', 'melody from', 'שיר קיים', 'הקלטה המקורית', 'מילים של')):
            add(RightKind.MUSIC_COMPOSITION, 'referenced song/composition', 'Music can involve composition/lyrics rights distinct from the recording.', RiskLevel.HIGH,
                'Create an original composition or provide verified composition/lyrics rights.')
            add(RightKind.SOUND_RECORDING, 'referenced sound recording', 'A master recording can carry separate rights from the composition.', RiskLevel.HIGH,
                'Use an original recording or provide verified master-use rights.')

        return tuple(findings)

    @staticmethod
    def _evidence_matches(finding: RightsFinding, evidence: RightsEvidence) -> bool:
        if not evidence.verified or evidence.right_kind != finding.right_kind:
            return False
        fs = finding.subject.lower().strip()
        es = evidence.subject.translate(_INVISIBLE).lower().strip()
        return es in {'*', 'all', 'all authorized assets'} or fs == es or (len(es) >= 4 and es in fs) or (len(fs) >= 4 and fs in es)

    def assess(
        self,
        prompt: str,
        *,
        target_markets: Iterable[str] = ('US', 'EU', 'IL'),
        evidence: Iterable[RightsEvidence] = (),
        synthetic_person_media: bool = False,
    ) -> RightsAssessment:
        markets = tuple(dict.fromkeys(m.upper() for m in target_markets if m)) or ('US', 'EU', 'IL')
        evidence_tuple = tuple(evidence)
        findings = self.detect(prompt)
        unresolved = [f for f in findings if f.evidence_required and not any(self._evidence_matches(f, e) for e in evidence_tuple)]
        high = [f for f in unresolved if f.risk == RiskLevel.HIGH]
        review = [f for f in unresolved if f.risk == RiskLevel.REVIEW]
        if high:
            status = GateStatus.LEGAL_REVIEW_REQUIRED
        elif review:
            status = GateStatus.REVIEW
        else:
            status = GateStatus.CLEAR

        disclosures: list[str] = []
        if 'EU' in markets and synthetic_person_media:
            disclosures.append('EU: disclose qualifying AI-generated/manipulated deepfake content in an appropriate clear manner (Article 50 analysis required).')
        if synthetic_person_media:
            disclosures.append('Preserve provenance that image/audio/video was AI-generated or manipulated and record consent/authorization where a real person is implicated.')

        return RightsAssessment(
            status=status,
            findings=findings,
            target_markets=markets,
            required_disclosures=tuple(disclosures),
            evidence=evidence_tuple,
            publish_allowed=status == GateStatus.CLEAR,
            original_alternative_recommended=bool(unresolved),
            disclaimer=self.disclaimer,
        )

    def originalize(self, prompt: str) -> dict:
        """Return a non-evasive original-design brief.

        The goal is not to make a small percentage change. It removes explicit
        third-party identifiers and preserves only generic product mechanics or
        creative attributes that can be independently re-designed.
        """
        findings = self.detect(prompt)
        redacted = ' '.join(prompt.translate(_INVISIBLE).split())
        for f in sorted(findings, key=lambda x: len(x.subject), reverse=True):
            redacted = re.sub(re.escape(f.subject), '[ORIGINAL_ELEMENT]', redacted, flags=re.IGNORECASE)
        return {
            'source_prompt': prompt,
            'original_brief': redacted,
            'rules': [
                'Do not preserve third-party names, logos, character designs, face/voice identity, lyrics, melody, recordings, uniforms or distinctive trade dress.',
                'Keep only generic mechanics, functional requirements, genre and high-level mood/attributes.',
                'Generate new names, visual language, characters, audio, story, UI, worldbuilding and branding from scratch.',
                'Run the resulting names/marks/assets through rights review before commercial publication.',
            ],
            'removed_subjects': [f.subject for f in findings],
            'truth_note': 'Originalization reduces copying risk; it is not a legal safe-harbor and does not replace clearance.',
        }

    def repository_files(self, assessment: RightsAssessment, *, original_prompt: str) -> dict[str, str]:
        manifest = assessment.to_dict()
        manifest['original_prompt'] = original_prompt
        return {
            'rights/rights-manifest.json': json.dumps(manifest, ensure_ascii=False, indent=2),
            'rights/README.md': (
                '# Omni Rights & IP Manifest\n'
                'This is an automated risk/provenance gate, not a legal opinion. '
                'Do not publish unresolved high-risk third-party identity/IP uses.\n'
            ),
            'rights/jurisdictions.json': json.dumps({k: v.to_dict() for k, v in JURISDICTIONS.items()}, ensure_ascii=False, indent=2),
        }
