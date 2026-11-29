"""The phones of a business, as the customer described them (route stage 1, the owner 2026-11-28: "the system must not be
robotic, it must understand a customer with five kinds of phone").

Before this module the content route took exactly ONE phone: a second number, or a WhatsApp link (wa.me/..., api.whatsapp.com/send?phone=...)
that no word named, was a second phone and the build went to the legacy path as `phone_not_one`. Now the sheet holds a LIST
of entries, one per number (the same number in any spelling -- 03-.., +972-3-.., 972.. -- is ONE entry):

  span       the number as the customer first wrote it (the page shows exactly this)
  e164       the canon's value
  roles      the customer's own words next to the number (the clause before it, or a parenthesis right after):
             "המשרד", "נייד של משה", "הזמנות", "سيرفيس" -- verbatim, never a word of ours. A number with no words has none.
  whatsapp   True when the customer made it a WhatsApp number: the word before it, a wa.me / api.whatsapp.com link, or the
             old rule (the one mobile of a brief that asks for a WhatsApp button)
  fax        True when the words say fax: shown, never dialled
  main       True when the customer marked it the main one ("ראשי", "main")
  as_phone   True when at least one mention was a phone, not only a WhatsApp number

`choose_main` picks the number of the call button: the marked one, else the one number left when the WhatsApp-only
numbers are set aside, else -- several equal candidates -- the first the customer wrote, and says so (`unclear`): the
conversation asks which is the main one, once (conversation_agent.PHONE_MAIN_QUESTION). No role is ever invented and no
build goes to the legacy path for having several phones; beyond PHONES_MAX the route says phones_over_cap, loudly.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .. import fact_canon as F

PHONES_MAX = 10               # a stated cap; a brief with more numbers is refused by name (phones_over_cap)
MAX_ROLE_WORDS = 3            # a label ("נייד של משה"), never a sentence (review I3)
MAX_ROLE_CHARS = 40

WA_WORD = re.compile(r'וואטסאפ|ווטסאפ|וואצאפ|ווצאפ|וואטס\s*אפ|whats\s*app|واتساب|واتس\s*اب|وتساب', re.I)
# a link to a WhatsApp chat: the number is a WhatsApp channel of that number, never a second phone
WA_LINK = re.compile(r'(?:https?://)?(?:wa\.me/|(?:api|web)\.whatsapp\.com/send/?\?(?:[^\s"<>]*?&)?phone=|'
                     r'whatsapp://send/?\?(?:[^\s"<>]*?&)?phone=)(\+?[\d][\d\-]{5,17}\d)', re.I)
_MAIN = re.compile(r'(?<![\w֐-׿])(?:ראשי|ראשית|עיקרי|עיקרית|main|primary|رئيسي|أساسي)(?![\w֐-׿])', re.I)
_FAX = re.compile(r'(?<![\w֐-׿])(?:פקס|fax|فاكس)(?![\w֐-׿])', re.I)
_FILLER = {'או', 'or', 'أو', 'טלפון', 'טל', "טל'", 'טל׳', 'טלפונים', 'מספר', 'מס', "מס'", 'מס׳', 'phone', 'tel', 'telephone', 'number', 'no',
           'هاتف', 'رقم', 'ו', 'וגם', 'גם', 'and', 'و', 'us', 'לנו', 'אלינו', 'אצלנו', 'at', 'on', 'the', 'our', 'ב', 'ל'}
# an address or a street in the clause: the words are the address's, not the number's label
_ADDRESS = re.compile(r'רחוב|רח\'|רח׳|שדרות|שד\'|כתובת|נמצאים|נמצא|ממוקמ|street|\bst\b|avenue|address|located|عنوان|شارع', re.I)
_PROSE = re.compile(r'להתקשר|תתקשרו|התקשרו|חייגו|אפשר|ניתן|פנו|צרו|תוכלו|call\s+us|contact|reach|dial|اتصل|تواصل', re.I)
_SPLIT = re.compile(r'[,.;!?\n|•·،؛()\[\]]+')
_MASK = re.compile(r'https?://\S+|www\.\S+|\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+|\bwa\.me/\S+', re.I)


@dataclass
class Entry:
    span: str
    e164: str
    kind: str                                   # mobile | landline | voip
    roles: list = field(default_factory=list)
    whatsapp: bool = False
    fax: bool = False
    main: bool = False
    as_phone: bool = False
    derived: bool = False                       # the number was written only inside a WhatsApp link: no typed span

    def to_dict(self) -> dict:
        return {**({'tel': self.e164} if self.derived else {}), **{'span': self.span, 'e164': self.e164, 'kind': self.kind, 'roles': list(self.roles),
                'whatsapp': self.whatsapp, 'fax': self.fax, 'main': self.main,
                'as_phone': self.as_phone}}


def _local(e164: str) -> str:
    """+972501234567 -> 050-1234567, +97235551234 -> 03-5551234: the form an Israeli number is written in."""
    national = '0' + e164[len('+972'):]
    cut = 3 if national.startswith('05') or national.startswith('07') else 2
    return f'{national[:cut]}-{national[cut:]}'


def _clause_before(masked: str, start: int, floor: int) -> str:
    """The customer's words between the last separator and the number (a link or an e-mail is blanked first)."""
    return _SPLIT.split(masked[max(floor, start - 70):start])[-1]


def _words(clause: str) -> tuple[list[str], bool, bool, bool]:
    """(role words, whatsapp, fax, main) of the words the customer wrote next to a number."""
    wa, fax, main = bool(WA_WORD.search(clause)), bool(_FAX.search(clause)), bool(_MAIN.search(clause))
    rest = _MAIN.sub(' ', _FAX.sub(' ', WA_WORD.sub(' ', clause)))
    words = [w.strip('-–—־:"״“”\'׳') for w in rest.split()]
    if words and len(words[0]) >= 4 and words[0][0] == 'ו':
        words[0] = words[0][1:]                 # "ונייד" -> "נייד": the connector is not part of the label
    words = [w for w in words if w and w.lower() not in _FILLER and not re.fullmatch(r'[\W\d_]+', w)]
    if re.search(r'\d', clause) or _ADDRESS.search(clause) or _PROSE.search(clause) or len(words) > MAX_ROLE_WORDS or len(' '.join(words)) > MAX_ROLE_CHARS:
        words = []                              # a sentence is not a role: the number is shown plainly
    return words, wa, fax, main


def _mentions(text: str):
    """[(match, parsed)] of the phone spans of a text, in order; a span inside a WhatsApp link is marked."""
    out = []
    links = [(m.start(1), m.end(1), F.parse_phone(m.group(1))) for m in WA_LINK.finditer(text)]
    for m in F._PHONE.finditer(text):
        parsed = F.parse_phone(m.group(0))
        if parsed.ok:
            out.append((m, parsed, any(a <= m.start() < b for a, b, _ in links)))
    return out


def entries(prompt_head: str, canon, whatsapp_span: str | None = None) -> list[Entry]:
    """The entries of a brief: every phone of the canon, in the order the canon read them, with the customer's words
    from `prompt_head` (the request, before the approved brief). `whatsapp_span` is the number the older rule chose
    for the WhatsApp button (a mobile the customer asked WhatsApp for)."""
    text = F.decode_entities(prompt_head or '')
    masked = _MASK.sub(lambda m: ' ' * len(m.group(0)), text)
    by_e164: dict[str, Entry] = {}
    for f in canon.facts:
        if f.key == 'phone' and f.value not in by_e164:
            parsed = F.parse_phone(f.source_ref)
            by_e164[f.value] = Entry(span=' '.join(f.source_ref.split()), e164=f.value, kind=parsed.kind or 'landline')
    found = _mentions(text)
    linked = {parsed.e164 for m, parsed, in_link in found if in_link}
    spanned: set = set()
    for i, (m, parsed, in_link) in enumerate(found):
        entry = by_e164.get(parsed.e164)
        if entry is None:
            continue
        floor = found[i - 1][0].end() if i else 0
        clause = _clause_before(masked, m.start(), floor)
        words, wa, fax, main = _words(clause)
        after = re.match(r'\s*[(\[]([^)\]\n]{1,30})[)\]]', text[m.end():])
        if after:                                # "03-5551234 (משרד)"
            w2, wa2, fax2, main2 = _words(after.group(1))
            words, wa, fax, main = words + w2, wa or wa2, fax or fax2, main or main2
        if in_link:
            wa, words = True, []                 # the link's own number: a WhatsApp channel, no role of its own
        if not in_link and entry.e164 not in spanned:   # the number as the customer typed it, not its link's digits
            entry.span, spanned = ' '.join(m.group(0).split()), spanned | {entry.e164}
        role = ' '.join(words).strip()
        if role and role not in entry.roles:
            entry.roles.append(role)
        entry.whatsapp = entry.whatsapp or (wa and entry.kind == 'mobile')
        entry.fax = entry.fax or fax
        entry.main = entry.main or main
        entry.as_phone = entry.as_phone or not (wa or in_link)
    for entry in by_e164.values():
        if entry.e164 not in spanned and entry.e164 in linked:   # only a link carried it (review I4): shown in local form, dialled as +972
            entry.span, entry.derived = _local(entry.e164), True
    chosen = F.parse_phone(whatsapp_span).e164 if whatsapp_span else None
    if chosen in by_e164:
        by_e164[chosen].whatsapp = True
        by_e164[chosen].as_phone = False
    for entry in by_e164.values():
        if not entry.whatsapp and not any(True for _ in entry.roles) and not entry.as_phone and not entry.fax:
            entry.as_phone = True                # a number only the brief's fact line carries is a plain phone
    return list(by_e164.values())


def choose_main(items: list[Entry]) -> tuple[Entry | None, str]:
    """(the entry of the call button, basis). basis: 'none' (no phone) | 'only' | 'marked' | 'left_over' (the WhatsApp-only
    numbers set aside leave one) | 'first_stated' (several equal candidates: the first the customer wrote; the
    conversation asks which is the main one)."""
    if not items:
        return None, 'none'
    callable_ = [e for e in items if not e.fax] or items
    marked = [e for e in callable_ if e.main]
    if len(marked) == 1:
        return marked[0], 'marked'
    pool = marked or callable_
    candidates = [e for e in pool if e.as_phone] or pool
    if len(candidates) == 1:
        return candidates[0], 'only' if len(items) == 1 else 'left_over'
    return candidates[0], 'first_stated'


def ordered(items: list[Entry], main: Entry | None) -> list[Entry]:
    """The main number first, the others as the customer wrote them."""
    return ([main] if main else []) + [e for e in items if e is not main]


def unclear(prompt: str) -> list[dict]:
    """The phones of a prompt among which the main one is not clear: [] when it is, else each as {span, roles}."""
    from .facts import request_text
    canon = F.build_canon(prompt)
    items = entries(request_text(prompt), canon)
    main, basis = choose_main(items)
    return [{'span': e.span, 'roles': list(e.roles)} for e in items if not e.fax] if basis == 'first_stated' else []   # a fax is no candidate
