"""OMNI_INTAKE_CONVERSATION: the free-conversation agent of the intake route (the owner, 2026-12-16: "מאשר לך להתחיל את
הסוכן של השיחה החופשית"). `off` (default), `owner` (the owner's own account, compared exactly as pricing.owner_account does,
never an operator list) or `owner_led` (the same account, and the MODEL leads the conversation: intake/model_led.py, slice 2 of
docs/design/model_led_intake_2026-12-16.md). Any other value raises, an empty one included (CLAUDE.md section 3): a variable set to nothing is a
configuration mistake, not "off". Everyone else keeps the existing intake, byte for byte; everyone later is a separate decision.

What the agent changes, and nothing else (the deterministic layer still decides what is open, what is material and when the brief is
complete; the two approvals stay server-bound buttons):

  1. it opens like a person: one short greeting and ONE open question, not a questionnaire;
  2. a full brief is read, and what it states is answered ("מתוך הבקשה שלכם"; the V2 reader of #767, now also for the game's own
     facts: what the player does, the levels, the controls, the art style, the sound);
  3. at most ONE question per reply, only for a gap the deterministic layer still holds open;
  4. an offer instead of an interrogation, and only of what the platform really builds (`OFFERS`, each one checked against the code
     it names by tests/test_free_conversation.py);
  5. a question is never asked twice in one conversation (SHOW_LIMIT = 1): the second time it would come, the conversation is
     CLOSED, loudly (an error in the log, and the reply says so), never a silent loop;
  6. a sentence that says "this cannot be built" is kept only when the feasibility gate found it (a model's own words never decide
     what the platform builds: the free game studio, for one, has synthesized sound and music);
  7. a sensitive fact (personal details, sign-in, payments) is never guessed: an explicit sentence of the customer counts, otherwise
     the question is asked once, and a question left unanswered is closed with the declared default or "not answered" in the summary
     (supervisor._lead_bound, with this module's limit of one);
  8. every reply ends with one clear next step.

Money (the owner, 2026-12-16: "תחבר", owner account only): with a writer set, a model WORDS every reply of the conversation (one call per
customer turn) from a structured state, and every output is checked here (check_words) before the customer sees it; a refusal, a failure or
a reached cap falls back to the fixed words. No new provider, no schema, no pricing change: the call is a durable intake reservation of the
existing route (free_writer.ReservedFreeWriter), quoted at its worst case before it is made. The cap is per conversation
(WRITER_CONVERSATION_CAP_USD, WRITER_MAX_CALLS), counted from the stored messages (`fc_call`, a failed or refused call at its worst case)
and checked BEFORE each call, failing CLOSED.
"""
from __future__ import annotations

import contextvars
import logging
import os
import re
from decimal import Decimal

FLAG = 'OMNI_INTAKE_CONVERSATION'
VALUES = ('off', 'owner', 'owner_led')       # owner_led (slice 2 of docs/design/model_led_intake_2026-12-16.md): the owner's account only, the model leads

SHOW_LIMIT = 1                     # a question is asked once in a conversation; the second time closes it (loudly)
MAX_QUESTIONS = 1                  # per reply

def mode() -> str:
    raw = os.environ.get(FLAG)
    if raw is None:
        return 'off'
    if raw.strip() not in VALUES:
        raise ValueError(f'{FLAG} must be one of {VALUES} (or unset), not {raw!r}')
    return raw.strip()


def active(account_id) -> bool:
    """On for this account: the flag is `owner` (or `owner_led`) and the account is the owner's. Reads (and so checks) the flag every time."""
    from ..pricing import owner_account
    return mode() in ('owner', 'owner_led') and bool(owner_account(account_id))


_SCOPE: contextvars.ContextVar[bool] = contextvars.ContextVar('free_conversation_scope', default=False)
_LED: contextvars.ContextVar[bool] = contextvars.ContextVar('free_conversation_led', default=False)


def enter(account_id) -> contextvars.Token:
    """Once at the start of a turn, after the turn's own mode() has checked the flag (and raised on a bad value)."""
    from ..pricing import owner_account
    return _SCOPE.set(os.environ.get(FLAG, 'off').strip() == 'owner' and bool(owner_account(account_id)))


def leave(handle: contextvars.Token) -> None:
    _SCOPE.reset(handle)


def enter_led(account_id) -> contextvars.Token:
    """Next to enter(), once per turn: `owner_led` on the owner's account sets led() (the model leads, intake/model_led.py)."""
    from ..pricing import owner_account
    return _LED.set(os.environ.get(FLAG, 'off').strip() == 'owner_led' and bool(owner_account(account_id)))


def leave_led(handle: contextvars.Token) -> None:
    _LED.reset(handle)


def scoped() -> bool:
    """True only inside a turn of the owner's account with the flag on (`owner`, or `owner_led`, which is the same agent led by the model);
    False everywhere else (the existing intake)."""
    return _SCOPE.get() or _LED.get()


def led() -> bool:
    """True only inside a turn of the owner's account with the flag `owner_led`: the model leads the conversation (intake/model_led.py).
    False for `off`, unset, `owner` and every other account: those turns are the existing intake, byte for byte."""
    return _LED.get()


# ---------------------------------------------------------------------------------------------------------- the words
GREETING = {'he': 'היי, אני כאן כדי לעזור לכם לבנות את זה.', 'en': "Hi, I'm here to help you build this."}
OPEN_QUESTION = {'he': 'ספרו לי במילים שלכם: מה אתם רוצים ליצור, ולמי זה מיועד?',
                 'en': 'Tell me in your own words: what would you like to create, and who is it for?'}
NEXT_STEP = {'he': 'כתבו לי מה תרצו לשנות או להוסיף, או שאלו "מה חסר?" ואגיד מה עוד פתוח.',
             'en': 'Tell me what you would like to change or add, or ask "what is missing?" and I will say what is still open.'}
CLOSED_BLOCKER = {'he': 'את זה כבר אמרתי, והוא עדיין חוסם: אין מה להוסיף בלי שתשנו משהו. אני לא חוזר על זה ולא ממשיך לשאול. '
                        'כתבו לי בשיחה מה לשנות, או פתחו את המפרט ותקנו אותו שם.',
                  'en': 'I already said this, and it still blocks: there is nothing to add unless you change something. I will not repeat it or '
                        'keep asking. Tell me in the chat what to change, or open the specification and fix it there.'}
CLOSED = {'he': 'שאלתי את זה כבר, ולא אשאל את אותה שאלה פעם שנייה. אני עוצר כאן ולא ממשיך לשאול. '
                'כתבו לי בשיחה מה חסר, או פתחו את המפרט ותקנו אותו שם.',
          'en': 'I already asked this, and I will not ask the same question twice. I am stopping here and will not keep asking. '
                'Tell me in the chat what is missing, or open the specification and fix it there.'}


def _lang(lang) -> str:
    return lang if lang in ('he', 'ar') else 'en'


# Arabic (review of #775, follow-up 4: Arabic customers got the English wording): the same fixed words, in Arabic
GREETING['ar'] = 'أهلاً، أنا هنا لأساعدكم في بناء هذا.'
OPEN_QUESTION['ar'] = 'أخبروني بكلماتكم: ماذا تريدون أن تنشئوا، ولمن هو موجّه؟'
NEXT_STEP['ar'] = 'اكتبوا لي ما تريدون تغييره أو إضافته، أو اسألوا "ما الناقص؟" وسأقول ما الذي ما زال مفتوحاً.'
CLOSED_BLOCKER['ar'] = ('قلت هذا من قبل، وما زال يمنع المتابعة: لا شيء يمكن إضافته قبل أن تغيّروا شيئاً. لن أكرره ولن أواصل السؤال. '
                        'اكتبوا لي في المحادثة ما الذي يجب تغييره، أو افتحوا المواصفات وعدّلوها هناك.')
CLOSED['ar'] = ('سألت هذا من قبل، ولن أسأل السؤال نفسه مرة ثانية. أتوقف هنا ولن أواصل السؤال. '
                'اكتبوا لي في المحادثة ما الناقص، أو افتحوا المواصفات وعدّلوها هناك.')


def greeting(lang) -> str:
    return GREETING[_lang(lang)]


def open_question(lang) -> str:
    return OPEN_QUESTION[_lang(lang)]


def next_step(lang) -> str:
    return NEXT_STEP[_lang(lang)]


# What is built when a question was closed without an answer (verified: contract.py builds personal=False when personal_data is skipped).
DEFAULT_BUILT = {'personal_data': {'ar': 'لذلك لن تُحفظ بيانات شخصية للزوّار في الموقع: هذا هو الافتراض الآمن، ويمكن تغييره في تعديل المواصفات.',
                                   'he': 'לכן לא יישמרו פרטים אישיים של מבקרים באתר: זו ברירת המחדל הבטוחה, ואפשר לשנות אותה בעריכת המפרט.',
                                   'en': 'So the site will not store visitors\' personal details: the safe default, which can be changed in the specification.'}}


def stamp(value) -> str | None:
    """A short fingerprint of a stated value (None for none), stored per fact on every reply: what the brief held when a question was asked."""
    import hashlib
    return None if value is None else hashlib.sha1(str(value).encode('utf-8')).hexdigest()[:8]


def default_built(question_id: str, lang) -> str | None:
    entry = DEFAULT_BUILT.get(question_id)
    return entry[_lang(lang)] if entry else None


def closed_words(lang, blocker: bool = False) -> str:
    return (CLOSED_BLOCKER if blocker else CLOSED)[_lang(lang)]


# What the platform really builds, as an offer in place of a question. Each entry names the code it stands on, and
# tests/test_free_conversation.py checks that the code still says it: an offer is never made for something that is not built.
#   logo           -- the catalog's own option `text` of the logo question: the business name in a nice font, replaceable later
# (Sound and music are not an offer: the free game studio synthesizes both, game_free/studio.js and prompt.py "SOUND", so a game
# brief that states them has them, and no sentence says they cannot be built -- `drop_unfounded_claims`.)
OFFERS = {
    'logo': {'ar': 'ليس لديكم شعار، لذلك أستطيع أن أضع اسم النشاط بخط جميل بدل الشعار، ويمكنكم استبداله لاحقاً. هل تريدون أن أجهّز ذلك',
             'he': 'אין לכם לוגו, אז אוכל להכין לכם את שם העסק בכתב יפה במקום לוגו, ותוכלו להחליף אחר כך. רוצים שאכין',
             'en': 'No logo yet, so I can set the business name in nice lettering instead of a logo, and you can replace it later. '
                   'Shall I make that',
             # a plain yes / no to the offer is the catalog's own option (conversation_agent.typed_choice)
             'answers': {'yes': 'text', 'no': 'none'},
             'stands_on': ('omni_prod/discovery.py', "_o('text', 'שם העסק בכתב יפה, במקום לוגו'")},
}
OFFER_QUESTIONS = tuple(OFFERS)            # the question ids that are asked as an offer


def offer_for(question_id: str, lang) -> str | None:
    entry = OFFERS.get(question_id)
    return entry[_lang(lang)] + ('\u061f' if _lang(lang) == 'ar' else '?') if entry else None


def offer_answer(question_id: str, verdict: str | None) -> str | None:
    """The option a plain yes / no to the offer of this question is, or None (no offer, or no plain answer)."""
    entry = OFFERS.get(question_id)
    return (entry['answers'].get(verdict) if entry and verdict else None)


# ------------------------------------------------------------------------------------------------ sentences and questions
_SENTENCE = re.compile(r'[^.!?؟\n]*[?؟]|[^.!?؟\n]+[.!]?')
_ASK = re.compile(r'[?؟]')


def _split(text: str) -> list[str]:
    """The reply's lines, each cut into sentences; a sentence keeps its own end mark. Lines are kept apart (a list stays a list)."""
    out = []
    for line in (text or '').split('\n'):
        parts = [p.strip() for p in re.findall(r'[^.!?؟]*[.!?؟]+|[^.!?؟]+$', line) if p.strip()]
        out.append(parts)
    return out


def question_count(text: str) -> int:
    """How many sentences of this reply ask. A numbered line counts as one question too."""
    return sum(1 for line in _split(text) for s in line if _ASK.search(s))


_UNIT = re.compile(r'(?:\d{1,2}[.)]\s*)?(?:[^.!?\u061f\n;(]|\([^)\n]*\))*[.!?\u061f]+(?:[ \t]*\([^)\n]*\)\.?)?|(?:[^.!?\u061f\n;(]|\([^)\n]*\))+')


def _is_question(unit: str) -> bool:
    """A sentence unit asks when its own end mark is a question mark (a parenthesis after it belongs to it)."""
    core = re.sub(r'\s*\([^)\n]*\)\.?\s*$', '', unit).rstrip()
    return bool(core) and core[-1] in '?\u061f'


def keep_one_question(text: str, prefer: str | None = None) -> str:
    """The reply with at most ONE question sentence, whatever its line breaks and semicolons (review of #775, BL-2). A question sentence
    is cut at its "?" and takes the parenthesis that explains it ("... ? (כי ...)") with it, so no orphan words are left behind. The one
    kept is the sentence that holds `prefer` (the question the deterministic layer recorded as asked), else the last one: the question the
    layer appends comes last, and what the model asked before it is the lead-in. Every sentence that is not a question stays. Never
    empties a reply."""
    if not text:
        return text
    spans = [m for m in _UNIT.finditer(text) if _is_question(m.group(0))]
    if len(spans) <= MAX_QUESTIONS:
        return text
    keep = spans[-1]
    if prefer:
        flat = ' '.join(prefer.split())
        keep = next((m for m in spans if flat and flat in ' '.join(m.group(0).split())), keep)
    out, at = [], 0
    for m in spans:
        if m is keep:
            continue
        out.append(text[at:m.start()])
        at = m.end()
    out.append(text[at:])
    cut = re.sub(r'[ \t]+', ' ', ''.join(out))
    cut = re.sub(r'\s*\n\s*', '\n', cut).strip(' \n;,')
    return cut if cut and FC_QUESTION_MARK.search(cut) else text


FC_QUESTION_MARK = _ASK


def last_question(text: str) -> str:
    """The last sentence of the text that asks (what the layer wants asked, in its own fixed words), or ''."""
    spans = [m.group(0).strip() for m in _UNIT.finditer(text or '') if _is_question(m.group(0))]
    return spans[-1] if spans else ''


def model_question_id(text: str) -> str | None:
    """A stable id for the ONE question a reply asks in words with no catalog id behind it (the model's own): so a repeat of it is seen
    by the never-twice bound. None when the reply asks nothing."""
    import hashlib
    spans = [m.group(0) for m in _UNIT.finditer(text or '') if _is_question(m.group(0))]
    if len(spans) != 1:
        return None
    words = re.sub(r'[^\w\u0590-\u05ff]+', ' ', spans[0].split('(')[0]).strip().lower()
    return 'model:' + hashlib.sha256(words.encode('utf-8')).hexdigest()[:12] if words else None


_EXPLAIN = re.compile(r'מה\s+זאת\s+אומרת|מה\s+זה\s+אומר|מה\s+הכוונה|למה\s+(?:אתה\s+|את\s+|אתם\s+|אתן\s+)?(?:שואל|שואלת|שואלים|שואלות|צריך|צריכה|צריכים)|תסביר|תסבירי|הסבר\b|'
                      r'what\s+do\s+you\s+mean|why\s+(?:do\s+you\s+)?ask|why\s+do\s+you\s+need|explain', re.I)


# The fields a question depends on or covers: a change of any of them since the question was last asked is a reason to ask it again.
_SENSITIVE_GROUP = frozenset({'personal_data', 'content_only', 'access_scope', 'login', 'storage_intent', 'audience'})


def related_fields(question_id: str) -> frozenset:
    return (_SENSITIVE_GROUP | {question_id}) if question_id in _SENSITIVE_GROUP else frozenset({question_id})


def asks_to_explain(message: str) -> bool:
    """The customer asks WHY or WHAT (not "I don't know"): the question is explained, and an explanation is not another ask."""
    return bool(_EXPLAIN.search(message or ''))


_LIMIT = re.compile(
    r'אי\s+אפשר|לא\s+ניתן|לא\s+נוכל|אין\s+(?:לנו\s+)?(?:אפשרות|תמיכה)|לא\s+(?:מסוגל|מסוגלים|יכול|יכולים|נתמ[כך]|תומ[כך]|בונים|בונה|עושים|מציעים|כלול|כלולה|כלולים|כלולות|זמינ)'
    r'|אינ(?:ו|ה|ם|ן)\s+(?:נתמ[כך]|זמינ|אפשרי|כלול)|עדיין\s+לא|לצערי|unfortunately|(?:can(?:not|\'t)|unable\s+to|not\s+able\s+to)(?!\s+wait\b)'
    r'|אין\s+[ובהלכמש]{0,2}(?:סאונד|מוזיק|תלת|אנימציה|גרפיק)|לא\s+(?:מייצר|מייצרת|מייצרים|נכלל(?:ת|ים|ות)?)|\bnot\s+(?:supported|possible|available|included)\b|\bnot\s+(?:3d|sound|music|audio|animation)\b|out\s+of\s+scope|(?:won\'t|will\s+not)\s+be\s+(?:included|available|supported)'
    r'|(?:is|are)(?:n\'t|\s+not)\s+(?:supported|possible|available|included)|(?:don\'t|do\s+not)\s+(?:support|do|offer|build)|not\s+something\s+we', re.I)
_FUTURE_NO = re.compile(
    r'(?:סאונד|צליל|מוזיק|תלת|אנימציה|גרפיק)\S*\s+(?:\S+\s+){0,2}?לא\s+(?:יכלול|תכלול|ייכלל|תיכלל|ייכללו|יצורף|תצורף)'
    # "will not be" says the platform lacks the topic only when nothing describes it after the verb: "הסאונד לא יהיה חזק מדי" (review of
    # #775, follow-up 3) is a wish about the sound, not a claim; "הסאונד לא יהיה באתר / זמין / כלול" and "לא יהיה." are claims
    r'|(?:סאונד|צליל|מוזיק|תלת|אנימציה|גרפיק)\S*\s+(?:\S+\s+){0,2}?לא\s+(?:יהיה|תהיה|יהיו)'
    r'(?=\s*(?:$|[,.;:!?\u2014])|\s+(?:באתר|במשחק|במוצר|אצלנו|בפרויקט|בבנייה|בכלל|כלל|כאן|בנמצא|זמי[נן]\S*|כלול\S*)(?![\w\u0590-\u05ff]))', re.I)
_CLAUSE = re.compile(r'[,;:\u2014]|\s(?:אבל|אך|but|however)\s', re.I)       # a limit word and a topic must stand in the SAME clause
_TOPICS = {'sound': r'סאונד|צליל|מוזיק|\bsound|\bmusic|\baudio', '3d': r'תלת|\b3d\b', 'animation': r'אנימציה|\banimation',
           'graphics': r'גרפיק|\bgraphics'}
_TOPIC_RX = {k: re.compile(v, re.I) for k, v in _TOPICS.items()}


def _topics(sentence: str) -> set[str]:
    return {k for k, rx in _TOPIC_RX.items() if rx.search(sentence)}


def false_claims(text: str, found: tuple = ()) -> list[str]:
    """The sentences that say sound, music, 3D, graphics or animation cannot be offered: a sentence of limit words (not supported, not
    included, "unfortunately", "אי אפשר"...) that names one of those topics. Whether it is true is the feasibility gate's to say,
    so a topic the gate itself found (`found`: the topics its findings of this turn name) is not a claim, never a model's own words."""
    return [s for line in _split(text) for s in line if _claim(s, set(found))]


def _claim(sentence: str, found: set) -> bool:
    """A limit word and a topic in one clause; or, when the limit stands alone in a short clause ("לצערי", "לא נכללת"), the topic of the
    one or two clauses before it ("מוזיקה, לצערי, לא נכללת"). A limit and a topic in clauses apart ("לא הבנתי, אבל המשחק יכלול סאונד")
    say nothing."""
    if _FUTURE_NO.search(sentence) and (_topics(sentence) - found):
        return True
    clauses = [c for c in _CLAUSE.split(sentence) if c.strip()]
    for i, c in enumerate(clauses):
        if not _LIMIT.search(c):
            continue
        near = [c] + (clauses[max(0, i - 2):i] if len(c.split()) <= 3 else [])
        if any(_topics(x) - found for x in near):
            return True
    return False


def topics_found(items) -> tuple:
    """The topics the gate's findings of this turn name (turn.blocked, turn.unsupported): what it found, in its own words."""
    return tuple(sorted({t for item in (items or ()) for t in _topics(str(item))}))


def drop_unfounded_claims(text: str, *, found: tuple = ()) -> tuple[str, list[str]]:
    """(the reply, the sentences dropped). A claim is kept only for a topic the feasibility gate found in this turn (`found`)."""
    claims = false_claims(text, found)
    if not claims:
        return text, []
    kept = []
    for line in _split(text):
        row = ' '.join(s for s in line if s not in claims)
        if row.strip():
            kept.append(row)
    return ('\n'.join(kept).strip() or text), claims


_AR_STEP = re.compile(r'(?<![\w\u0600-\u06ff])(?:اكتبوا|أخبروني|اضغطوا|أجيبوا|افتحوا|اسألوا|أرسلوا|قولوا)(?![\w\u0600-\u06ff])')


def ends_with_a_step(text: str, *, asks: bool, has_button: bool) -> bool:
    """A reply ends with one clear next step: a question, or a button (the approval), or a sentence that tells what to do."""
    last = (_split(text)[-1] or [''])[-1] if (text or '').strip() else ''     # the LAST sentence tells what to do
    if _AR_STEP.search(last):          # an Arabic next step (review of #778, SF-6)
        return True
    return asks or has_button or bool(re.search(r'(?<![\w\u0590-\u05ff])(?:כתבו|לחצו|ענו|שלחו|פתחו|שאלו|write|press|click|answer|open|tell\s+me|ask)(?![\w\u0590-\u05ff])', last, re.I))


# ------------------------------------------------------------------------------------------------ the model writer (per turn)
# The owner, 2026-12-16: "אני לא רוצה שום דבר רובוטי בשיחה רק שהמודל יעקוב אחרי הבריף מול הלקוח"; asked "approve wiring a model that words
# every reply of the intake conversation, owner account only, behind an off-by-default flag, with a per-conversation cost cap?" -> "תחבר".
# The deterministic layer still decides WHAT is asked and WHEN the brief is complete; the model only WORDS it, from a structured state, and
# every output is checked here before the customer sees it. Anything refused falls back to the fixed words above (never to a silent default).
WRITER_CALL_MAX_USD = Decimal('0.05')          # the most ONE call may be quoted at (worst case). ESTIMATE: a call of ~3k input and 600
WRITER_CONVERSATION_CAP_USD = Decimal('0.50')  # output tokens costs a few cents on the cheapest priced model; unmeasured until the first real run
WRITER_MAX_CALLS = 24                          # and the most calls of one conversation (a bound on the loop, whatever the money says)
WRITER_MAX_TOKENS = 600
MAX_REPLY_CHARS = {'reply': 600, 'lead_in': 360, 'closing': 500}
MAX_STATE_CHARS = 1400
DRAFT_QUESTION = 'draft_question'              # the id of a question the layer asks in its words without a catalog id behind it
CAN_BUILD = ('websites and landing pages', 'browser games, with sound and music the platform makes itself',
             'the business name in nice lettering in place of a logo', 'example pictures the platform makes')

_LOG = logging.getLogger(__name__)


class CallBoundExceeded(Exception):
    """The writer's call is refused before it is made: the conversation's cap or call count is reached, or the count could not be read."""


WRITER_SYSTEM = (
    'You are the voice of a friendly, capable person who helps a customer describe the website or game they want built. You follow the '
    "customer's brief and never interrogate: you answer what they said, use their own facts, and ask only what is really missing.\n"
    'INPUT: one JSON object "state". OUTPUT: ONLY a JSON object {"reply": "<your words>", "asks": "<the id of the question you ask, or null>"}'
    '.\n'
    'RULES\n'
    '1. Write in state.language, in plain natural speech, as one person to another. Short: one to three sentences. No lists, no headings, no '
    'markdown, no emoji. Greet once, in the first reply only (state.conversation is empty).\n'
    '2. At most ONE question in the whole reply. If state.ask is null, ask nothing and set "asks" to null. If state.ask is set, ask exactly that '
    "(state.ask.meaning), in your own words, as the LAST sentence, and set \"asks\" to state.ask.id. Never ask anything in state.closed or "
    'state.already_asked, and never repeat the wording of an earlier reply (state.conversation).\n'
    '3. Say first what you understood from state.customer_message, using the customer\'s own facts (state.stated). If state.ask.offer is set, '
    'offer it instead of asking a bare question. If the customer asks why you ask or what you mean, explain it in one sentence from '
    'state.ask.why (or state.draft), then ask the same question once more.\n'
    '4. Say that something cannot be built ONLY if it is in state.cannot_build. Everything in state.can_build can be built (games have sound '
    'and music). Never say sound, music, 3D or animation are not supported.\n'
    '5. Never decide or guess sign-in, personal data of visitors or payments. Mention them only if state.stated or state.draft does; if '
    'state.declared_defaults is not empty, say plainly what will be built in its place.\n'
    '6. state.draft is the fixed text the platform would have shown: it holds every fact you may use. Do not add facts, prices or promises.\n'
    '7. End with a question, or with one clear next step for the customer. If state.mode = "lead_in" a summary with its price and buttons '
    'follows your words: write only one or two sentences that lead into it, with no number, price or status (the summary says them), and '
    'do not repeat it. If state.mode = "closing", say kindly that '
    'you will not ask again and where to go on (state.ask is null).')

_FENCE = re.compile(r'```|\*\*|(?m:^\s*#{1,6}\s)|(?m:^\s*(?:[-*•]|\d+[.)])\s)')
_INLINE_LIST = re.compile(r'(?:(?<=\s)|^)\d{1,2}[.)](?=\s)')          # "1) ... 2) ..." in the middle of a line is a list too
_LETTERS = {'he': re.compile(r'[֐-׿]'), 'ar': re.compile(r'[؀-ۿ]'), 'en': re.compile(r'[A-Za-z]')}

# What a model sentence may not say on its own (review of #778, BL-4): sign-in, payment, and what is stored about visitors. A TERM of a topic is
# allowed in the model's words only when the customer's words or the layer's own text carry that topic; and a sentence that ADDS or stores it
# ("נוסיף כניסה למשתמשים", "הטופס ישמור את הפרטים של המבקרים") is allowed only when the layer's own text says the same, unnegated -- the
# customer's "בלי התחברות" is no licence for "אוסיף התחברות". Prefer a false refusal (the fixed words) to a false pass.
_SENSITIVE = {
    'login': re.compile(r'התחברות|הרשמה|להירשם|חשבון|כניסה\s+ל|אזור\s+אישי|משתמשים|סיסמ|\bsign[\s-]?(?:in|up)\b|\blog[\s-]?in\b|\bpassword|\baccount|تسجيل|كلمة\s+مرور|حساب|منطقة\s+شخصية', re.I),
    'payment': re.compile(r'תשלום|תשלומים|לשלם|עגלת\s+קניות|עגלה|חנות|קנייה|רכישה|כרטיס\s+אשראי|סליקה|\bpayments?\b|\bpay\b|\bcheckout\b|\bcart\b|\bshop\b|'
                          r'\bcredit\s+card|الدفع|سلة|متجر|بطاقة', re.I),
    'personal': re.compile(r'פרטים\s+אישיים|מידע\s+אישי|נתונים\s+אישיים|הפרטים\s+של|פרטי\s+(?:ה)?(?:מבקרים|לקוחות|גולשים|פונים)|שם,?\s+טלפון|טלפון\s+ו?מייל|'
                           r'מייל\s+של|\bpersonal\s+(?:data|details|information)\b|\bvisitors?\W+(?:data|details)|بيانات\s+شخصية|بيانات\s+الزوار', re.I),
}
_ADD = re.compile(r'אוסיף|נוסיף|להוסיף|אכלול|נכלול|אבנה|נבנה|נאסוף|אאסוף|יאסוף|אשמור|נשמור|ישמור|שומר(?:ים)?|יישמרו|יישמר|תישמר|יהיה|תהיה|יהיו|'
                  r'ניתן\s+ל|אפשרות|נאפשר|אפשר\s+ל|יוכלו|\badd(?:ing)?\b|\binclude|\bstore|\bsave|\bcollect|\bwill\b|\bcan\b|\ballow|\bbuild|'
                  r'سأضيف|سنضيف|سنبني|سيكون|سنحفظ|سنجمع', re.I)
_NEGATOR = re.compile(r'^[שו]?(?:בלי|אין|ללא|לא|אל)$|^(?:no|not|never|without)$|^[وب]?(?:لا|لن|بدون)$', re.I)
_WORD = re.compile(r'[\w֐-׿؀-ۿ\']+')


def sensitive_topics(text: str) -> set[str]:
    return {k for k, rx in _SENSITIVE.items() if rx.search(text or '')}


def sensitive_additions(text: str) -> set[str]:
    """The sensitive topics a reply ADDS: a sentence with an adding or storing verb and a term of the topic that no negator stands in front of
    (within four words, so a "לא" elsewhere in the sentence -- "זה לא מסובך" -- switches nothing off). "אין התחברות" and "לא יישמרו פרטים אישיים"
    are not additions; "אוסיף התחברות עם סיסמה, זה לא מסובך" is."""
    out: set[str] = set()
    for line in _split(text):
        for sentence in line:
            if not _ADD.search(sentence) or _ASK.search(sentence):        # a question asserts nothing
                continue
            for topic, rx in _SENSITIVE.items():
                for m in rx.finditer(sentence):
                    before = _WORD.findall(sentence[:m.start()])[-4:]
                    if not any(_NEGATOR.match(w) for w in before):
                        out.add(topic)
    return out


_UNSURE_SENTENCE = re.compile(r'לא\s+(?:בטוח|בטוחה|בטוחים|יודע|יודעת|יודעים|החלטתי|החלטנו|ברור|הכרעתי)|עוד\s+לא|אין\s+לי\s+(?:מושג|דעה)|אולי|\bnot\s+sure\b|\bdon\'?t\s+know\b|\bundecided\b|\bmaybe\b|\bperhaps\b', re.I)
_CONTRAST = re.compile(r'\s*(?:,\s*)?(?:אבל|אך|אולם|לעומת\s+זאת|\bbut\b|\bhowever\b)\s+', re.I)


_TOPIC_STEM = {'login': re.compile(r'התחבר|סיסמ|\blog\s?in\b|\bsign\s?in\b', re.I), 'payment': re.compile(r'תשלום|לשלם|\bpay', re.I),
               'personal': re.compile(r'מידע\s+אישי|פרטים\s+אישיים|\bpersonal\b', re.I)}


def excluded_topics(text: str) -> set[str]:
    """The sensitive topics the customer's own words EXPLICITLY exclude ("אין התחברות", "בלי תשלומים", "אין איסוף מידע אישי"): a negator stands within
    four words before a term. A question about one of them is a question the brief already answered (the owner's live run of 2026-12-16: "האם צריך
    התחברות עם סיסמה?" after a brief that said, in a bullet list, that there is no sign-in). Uncertainty is no exclusion ("אני לא בטוח אם צריך
    התחברות", "עוד לא החלטתי", "אין לי מושג לגבי תשלומים"), and neither is a negation a later clause takes back for someone else ("הלקוחות לא צריכים
    התחברות, אבל אני כמנהל צריך להתחבר": the model may still ask about the manager's)."""
    out: set[str] = set()
    for line in _split(text):
        for sentence in line:
            if _UNSURE_SENTENCE.search(sentence):
                continue
            clauses = _CONTRAST.split(sentence)
            for n, clause in enumerate(clauses):
                for topic, rx in _SENSITIVE.items():
                    for m in rx.finditer(clause):
                        if not any(_NEGATOR.match(w) for w in _WORD.findall(clause[:m.start()])[-4:]):
                            continue
                        if any(rx.search(later) or _TOPIC_STEM[topic].search(later) for later in clauses[n + 1:]):
                            continue                  # a later clause speaks of the same topic again: the exclusion is not general
                        out.add(topic)
    return out


# The model must not promise what the layer is not doing this turn: "עכשיו אני מציג לך סיכום" on a turn that shows none (the owner's live run).
_PROMISE = re.compile(r'(?<![\w\u0590-\u05ff])(?:אציג|מציג|נציג|אכין|נכין|מכין|נעבור)(?![\w\u0590-\u05ff])\s+(?:לך\s+|לכם\s+|ל)?(?:את\s+)?(?:ה)?סיכום(?![\w\u0590-\u05ff])|'
                      r'(?<![\w\u0590-\u05ff])עכשיו\s+(?:אני\s+)?(?:מציג|בונה|מתחיל)(?:\s+(?:לך|לכם))?\s+(?:את\s+)?(?:ה)?(?:סיכום|בנייה|בנית|בניה)(?![\w\u0590-\u05ff])|'
                      r'(?<![\w\u0590-\u05ff])(?:מתחיל|נתחיל|מתחילים|אתחיל)\s+(?:ל)?בנות(?![\w\u0590-\u05ff])|(?<![\w\u0590-\u05ff])(?:מתחיל|נתחיל|מתחילים|אתחיל)\s+בבנייה|'
                      r'\b(?:show|present)\s+(?:you\s+)?the\s+summary|\bstart\s+building|سأعرض\s+لك\s+الملخص', re.I)


def drop_questions(text: str) -> str:
    """The reply without any sentence that asks (a model that asks when the layer holds nothing open)."""
    out, at = [], 0
    for m in _UNIT.finditer(text or ''):
        if _is_question(m.group(0)):
            out.append(text[at:m.start()])
            at = m.end()
    out.append((text or '')[at:])
    return re.sub(r'\s*\n\s*', '\n', re.sub(r'[ \t]+', ' ', ''.join(out))).strip(' \n;,')


def _language_ok(text: str, lang, allowed: str = '') -> bool:
    """The conversation's language: at least 60% of the letters, and, in Hebrew or Arabic, no Latin word the customer or the layer did not use
    ("Sure!" in front of a Hebrew reply passed the ratio: found by the fuzz, seed 11). Names and brands the customer wrote may stay."""
    lg = _lang(lang)
    letters = len(re.findall(r'[A-Za-z\u0590-\u05ff\u0600-\u06ff]', text))
    if not letters or len(_LETTERS[lg].findall(text)) / letters < 0.6:
        return False
    if lg != 'en':
        seen = (allowed or '').lower()
        return all(w.lower() in seen for w in re.findall(r'[A-Za-z]{3,}', text))
    return True


# One question means one: "?" is not the only sign (review of #778, SF-3). An interrogative word that opens a clause counts (two in one
# sentence are two questions), so does "ספרו לי ..." and a list numbered inside a line. Used on the model's words only.
_INTERROG = re.compile(r'(?<![\w֐-׿])ו?(?:מה|מי|איך|איפה|כמה|מתי|למה|האם|איזה|איזו|אילו|מדוע)(?![\w֐-׿])|'
                       r'\b(?:what|which|how|why|when|where|who|do\s+you|are\s+you|would\s+you|can\s+you)\b|'
                       r'(?<![\w؀-ۿ])(?:هل|ماذا|كيف|لماذا|متى|أين|كم)(?![\w؀-ۿ])', re.I)
_ASK_OPEN = re.compile(r'^\s*(?:ו?(?:מה|מי|איך|איפה|כמה|מתי|למה|האם|איזה|איזו|אילו|מדוע)\b|(?:what|which|how|why|when|where|who|do|are|would|can)\b|'
                       r'(?:هل|ماذا|كيف|لماذا|متى|أين|كم)\b)', re.I)
_ASK_TELL = re.compile(r'(?<![\w֐-׿])(?:ספרו|אמרו|תגידו|תאמרו|שלחו)\s+(?:לי|לנו)(?![\w֐-׿])|\btell\s+me\b|\bplease\s+tell\b|أخبروني|قولوا\s+لي', re.I)


# A pleasantry is not a question the customer must answer ("מה קורה?", "how are you?"): a natural opener may carry one beside the real question
# (the owner's first run, 2026-12-16: a greeting reply was refused for "not exactly one question").
_SMALLTALK = re.compile(r'(?<![\w\u0590-\u05ff])(?:מה\s+(?:קורה|נשמע|שלומך|שלומכם|העניינים|המצב)|איך\s+(?:הולך|הולכים|אתה\s+מרגיש|את\s+מרגישה|אתם\s+מרגישים)|'
                        r'how\s+are\s+you|what\'?s\s+up|كيف\s+حالك\S*|ما\s+أخبارك)(?![\w\u0590-\u05ff])\s*[?\u061f]*', re.I)


def drop_smalltalk(text: str) -> str:
    """The text without its pleasantries, and only whole ones (review of #782, SF-2): a sentence that is ONLY "מה קורה?" goes, and so does a
    leading clause that is only a pleasantry ("מה קורה, ספרו לי ..."). A pleasantry that is part of a real question ("מה המצב של האתר הקיים
    שלכם?", "איך הולך העסק?") is not cut out -- that would garble the question; the text stays and is refused on its count."""
    out = []
    for line in _split(text):
        kept = []
        for sentence in line:
            m = _SMALLTALK.match(sentence.strip())
            rest = sentence.strip()[m.end():] if m else sentence
            if m and not re.search(r'[\w\u0590-\u05ff\u0600-\u06ff]', rest):
                continue                                    # the whole sentence is a pleasantry
            if m and re.match(r'\s*[,:\u2013-]\s*\S', rest):
                sentence = rest.lstrip(' ,:\u2013-')         # a leading clause that is only a pleasantry
            kept.append(sentence)
        if kept:
            out.append(' '.join(kept))
    return '\n'.join(out).strip()


def asks_count(text: str) -> int:
    n = 0
    for line in _split(drop_smalltalk(text)):
        for sentence in line:
            if _ASK.search(sentence):
                n += max(1, len(_INTERROG.findall(sentence)))
            elif _ASK_OPEN.match(sentence) or _ASK_TELL.search(sentence):
                n += 1
    return n


_STOP = frozenset('שלכם שלך אתם אתן יש לכם לכן לי זה זאת הוא היא מה מי איך כמה האם אתה את על עם כדי גם או אבל כי אם לא כן ספרו אמרו כתבו אפשר the and you your for that this what how are have'.split())
_PREFIX = re.compile(r'^[ולבהמשכ]{1,2}(?=\w{3})')


def _stems(text: str) -> set[str]:
    out = set()
    for w in re.findall(r'[A-Za-z֐-׿؀-ۿ]{3,}', (text or '').lower()):
        if w in _STOP:
            continue
        out.add(w)
        out.add(_PREFIX.sub('', w))
    return out - _STOP


def asks_the_open_question(text: str, meaning: str) -> bool:
    """The model's question is about what the layer holds open (review of #778, SF-4): its words share a content word with the layer's own
    question. "איזה צבע אתם הכי אוהבים?" for an open "מה שם העסק?" shares none, and burns the question that was never asked."""
    sentence = last_question(text) or text
    return bool(_stems(sentence) & _stems(meaning))


# The open-ended opener (review of #782, BL-2): the question must ASK what the customer wants made or for whom -- a whitelist of goal
# interrogatives over the question as a whole, not a noun ("אתר", "עסק") anywhere in it -- and must not ask for contact data, an address, a name
# (a blacklist as the second rule, over the whole text): "מה הטלפון שלכם בשביל האתר?" mentions the site and is still not the opener.
_GOAL_ASK = re.compile(
    r'(?:מה|על\s+מה|איזה\s+(?:אתר|משחק|אפליקציה|מוצר|פרויקט))\b[^?.!\n]{0,40}?\b(?:רוצים|רוצה|רוצות|תרצו|תרצי|מעוניינים|צריכים|מחפשים|מתכננים|חושבים)\b[^?.!\n]{0,30}?\b(?:ליצור|לבנות|לעשות|לפתח|להקים)|'
    r'\bמה\s+(?:(?:אתם|את|אתה)\s+)?(?:רוצים|רוצה|רוצות|תרצו|תרצי|תרצה)\s+(?:שנבנה|שניצור|שנעשה)|\bמה\s+(?:לבנות|ליצור|נבנה|ניצור)\b|'
    r'\bלמי\s+(?:זה|הוא|היא|האתר|המוצר|המשחק|האפליקציה|הפרויקט)\b[^?.!\n]{0,15}\bמיועד|\bעל\s+מה\s+(?:ה)?(?:אתר|משחק|אפליקציה|פרויקט|מוצר|עסק)\b|\bמה\s+(?:המטרה|הרעיון|הנושא|היעד)\s+של\b|'
    r'\bwhat\s+(?:do|would|are)\s+you\b[^?.!\n]{0,30}\b(?:build|create|make|want\s+to\s+(?:build|create|make))\b|'
    r'\bwho\s+(?:is\s+it|it\'?s|will\s+it\s+be)\s+for\b|\bwhat\s+is\s+it\s+(?:for|about)\b|'
    r'ماذا\s+(?:تريدون|تريد)\s+(?:أن\s+)?(?:تنشئ|تبن|تصنع|إنشاء|بناء)\S*|ما\s+الذي\s+تريد\S*\s+(?:إنشاء|بناء)|لمن\s+(?:هو|هذا|هذه)\b', re.I)
_NOT_THE_OPENER = re.compile(
    r'טלפון|נייד|סלולר|פלאפון|מייל|אימייל|דוא["\u05f4]?ל|כתובת|רחוב|איפה\s+(?:אתם|את|אתה)|היכן|(?:מה|איזה)\s+(?:ה)?שם\b|שם\s+(?:ה)?(?:עסק|חברה|מותג|פרטי|משפחה)|'
    r'\bphone\b|\bmobile\b|\be-?mail\b|\baddress\b|where\s+do\s+you\s+live|\b(?:business|company|your)\s+name\b|\bwhat\'?s\s+your\s+name\b|'
    r'هاتف|جوال|بريد|عنوان|اسم', re.I)


def asks_about_the_goal(text: str) -> bool:
    """The opener is open-ended: a question in the model's own words that asks what the customer wants made, or for whom (the whitelist), and
    that asks nothing of the contact-data kind (the blacklist, over the whole text); a bare tag question ("אז מה דעתכם?") is not about the goal."""
    return bool(_GOAL_ASK.search(text)) and not _NOT_THE_OPENER.search(text)


# A sentence about sound, music, 3D, animation or graphics that sets a limit, in words the narrow claim check does not know (SF-2), Arabic too.
_WIDE_TOPICS = {'sound': re.compile(r'סאונד|צליל|מוזיק|שקט\s+לגמרי|\bsound|\bmusic|\baudio|\bsilent|صوت|الصوت|موسيق|أصوات', re.I),
                '3d': re.compile(r'תלת|\b3d\b|three[- ]d\b|ثلاثي\s+الأبعاد|ثلاثية', re.I),
                'animation': re.compile(r'אנימציה|\banimation|رسوم\s+متحركة', re.I),
                'graphics': re.compile(r'גרפיק|\bgraphics|رسوميات', re.I)}
_WIDE_LIMIT = re.compile(r'בלי|ללא|בחוץ|מעבר\s+ל|נוותר|נשמיט|שקט\s+לגמרי|אי\s+אפשר|לא\s+(?:נבנה|נכלול|נוסיף|נעשה|נתמוך)|\bwithout\b|\bbeyond\b|\bleave\s+out|\bleft\s+out|\bsilent\b|'
                         r'\bno\s+(?:sound|music|audio|3d)|\bnot\s+(?:include|support|build)|بدون|خارج|لا\s+(?:يمكن|نستطيع|نبني|ندعم)|غير\s+(?:مدعوم|متاح|ممكن)|لن\s+(?:نبني|نضيف|يكون)', re.I)


def _wide_topics(sentence: str) -> set[str]:
    return {k for k, rx in _WIDE_TOPICS.items() if rx.search(sentence)}


def writer_claims(text: str, found: tuple = (), known: str = '') -> list[str]:
    """The sentences of the model's words that say a topic cannot be built: the narrow check (`false_claims`) and the wide one above, except a
    topic the gate found this turn, and a limit the customer's own words set (they asked for "בלי מוזיקה": saying it back is no claim)."""
    exempt = set(found)
    for line in _split(known):
        for sentence in line:
            if _WIDE_LIMIT.search(sentence):
                exempt |= _wide_topics(sentence) | _topics(sentence)
    out = list(false_claims(text, tuple(exempt)))
    for line in _split(text):
        for sentence in line:
            if sentence not in out and _WIDE_LIMIT.search(sentence) and (_wide_topics(sentence) - exempt):
                out.append(sentence)
            elif sentence not in out and re.search(r'שקט\s+לגמרי', sentence) and 'sound' not in exempt:
                out.append(sentence)
    return out


def drop_writer_claims(text: str, *, found: tuple = (), known: str = '') -> tuple[str, list[str]]:
    claims = writer_claims(text, found, known)
    if not claims:
        return text, []
    kept = []
    for line in _split(text):
        row = ' '.join(s for s in line if s not in claims)
        if row.strip():
            kept.append(row)
    return '\n'.join(kept).strip(), claims


# A summary's lead-in says nothing about money or status (SF-5): the price, the buttons and what was approved are the layer's.
_LEAD_FORBIDDEN = re.compile(r'\d|[₪$€]|שקל|ש"ח|דולר|מחיר|עלות|עולה|קרדיט|\busd\b|\bprice|\bcost|אישרתם|אושר|התחיל|הבנייה|נבנה\b|נבנית|שולם|חויב|'
                             r'\bapproved|\bstarted|\bpaid|\bcharged|سعر|تكلفة|اعتمدتم|بدأ', re.I)
_CLOSING_CUE = re.compile(r'לא\s+(?:אשאל|אחזור|אמשיך|חוזר|שואל)|עוצר|עצרתי|סגרתי|נסגר|סגור|\bnot\s+(?:ask|repeat)|\bstop|\bclosed|لن\s+(?:أسأل|أكرر)|أتوقف|أغلقت', re.I)


_CLASSES = (('envelope', ('not a JSON', 'no reply in', 'asks is not')), ('length', ('too long',)), ('shape', ('a list, markdown',)),
            ('language', ('language',)), ('lead_in', ('summary lead-in',)), ('repeat', ('repeats a question',)), ('closing', ('closing',)),
            ('asks_mismatch', ('asks \'', 'asks None', 'layer holds')), ('question_while_none', ('a question while none',)),
            ('not_one_question', ('not exactly one question',)), ('not_the_open_question', ('not the one the layer holds',)),
            ('claim', ('a claim that cannot',)), ('sensitive', ('guesses a sensitive',)), ('no_step', ('no clear next step',)), ('promise', ('promises a summary',)))


def refusal_class(problem: str) -> str:
    """The class of a refusal, as a slug (never the model's words): what is logged and counted per conversation."""
    return next((name for name, marks in _CLASSES if any(m in problem for m in marks)), 'other')


class Words:
    """What the checks of a model reply decided: `text` (None = refused), what it `asks`, why it was refused, and whether the refusal was a
    repeated question (a refusal like any other: the fixed words are shown, nothing is closed -- review of #778, BL-3)."""
    __slots__ = ('text', 'asks', 'problems', 'repeat', 'dropped', 'cut')

    def __init__(self, text=None, asks=None, problems=(), repeat=False, dropped=0, cut=False):
        self.text, self.asks = text, asks
        self.problems, self.repeat, self.dropped, self.cut = list(problems), repeat, dropped, cut


def check_words(raw, *, lang, mode: str, ask_id: str | None, found: tuple = (), draft: str = '', known: str = '', meaning: str = '',
                before: tuple = (), prior_questions: frozenset = frozenset(), has_button: bool = False, open_ended: bool = False, summary_due: bool = False) -> Words:
    """Every check a model reply must pass. `raw` is the writer's text (a JSON envelope). Refused = Words(text=None, problems=[...]); the
    customer then sees the fixed words of the layer, and NOTHING is closed or recorded as asked that was not shown.
      the envelope  -- {"reply": str, "asks": id|null}; anything else is refused (plain prose is never a reply: 2026-11-29)
      repeat        -- it asks a question already asked (an id in `before`, or its wording equals an earlier question): refused
      one question  -- "?" sentences are cut to one; an interrogative word, "ספרו לי" or a list inside a line counts too (two in one sentence is
                       refused); exactly the open one when the layer holds a question open (it must share a content word with the layer's own
                       question), none when it holds none
      claims        -- a sentence that says sound / music / 3D / graphics cannot be built is dropped unless the gate found it (`found`) or the
                       customer set that limit themself
      silent guess  -- a sign-in, payment or personal-data TERM the customer and the layer never used is refused, and so is a sentence that ADDS
                       or stores one that the layer's own text does not say (a stray "לא" elsewhere in the sentence switches nothing off)
      shape         -- no list, no markdown, the conversation's language, short, one clear next step; a summary's lead-in has no number, price or
                       status word; a closing says it is closed"""
    import json
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return Words(problems=['not a JSON envelope'])
    if not isinstance(data, dict) or not isinstance(data.get('reply'), str) or not data['reply'].strip():
        return Words(problems=['no reply in the envelope'])
    asks = data.get('asks')
    if asks is not None and not isinstance(asks, str):
        return Words(problems=['asks is not an id or null'])
    shown = re.sub(r'[^\w:.\-]', '?', str(asks))[:40] if asks is not None else None       # what the model wrote, as a log-safe token
    text = data['reply'].strip()
    if len(text) > MAX_REPLY_CHARS.get(mode, MAX_REPLY_CHARS['reply']):
        return Words(problems=['too long'])
    if _FENCE.search(text) or len(_INLINE_LIST.findall(text)) >= 2 or '{' in text or '}' in text:
        return Words(problems=['a list, markdown or a JSON leftover'])
    if not _language_ok(text, lang, f'{draft}\n{known}'):
        return Words(problems=['not in the conversation\'s language'])
    promise = _PROMISE.search(text)
    if promise and re.search(r'(?:^|[\s,])(?:כש|כאשר|ברגע\s+ש|אחרי\s+ש|לאחר\s+ש)\S*|\b(?:when|once|after\s+we)\b', text[:promise.start()], re.I):
        promise = None          # "כשנסיים אציג לכם סיכום": a promise for later, not for this turn
    if mode != 'lead_in' and not summary_due and promise:
        return Words(problems=['promises a summary or a build the layer is not doing this turn'])
    if mode == 'lead_in' and (_LEAD_FORBIDDEN.search(text) or sensitive_topics(text)):
        return Words(problems=['a number, a price, a status word or a sensitive topic in a summary lead-in'])
    mid = model_question_id(keep_one_question(text))
    if (asks and asks != ask_id and asks in before) or (mid and mid in prior_questions and ask_id not in before):
        return Words(problems=['repeats a question already asked'], repeat=True)
    if mode == 'closing' and (asks is not None or asks_count(text) or not _CLOSING_CUE.search(text)):
        return Words(problems=['a closing that asks, or does not say that it is closed'])
    if ask_id is not None and asks != ask_id and mode != 'closing':
        return Words(problems=[f'asks {shown!r}, the layer holds {ask_id!r} open'])
    if ask_id is None and asks is not None:
        return Words(problems=[f'asks {shown!r}, the layer holds nothing open'])
    cut = False
    if ask_id is not None and mode != 'closing' and _SMALLTALK.search(text) and asks_count(drop_smalltalk(text)):
        text = drop_smalltalk(text)          # a pleasantry beside the real question: the question stays, the pleasantry goes
    if question_count(text) > MAX_QUESTIONS:
        text, cut = keep_one_question(text), True
    if ask_id is None and asks_count(text):
        text = drop_questions(text)
        if not text or asks_count(text):
            return Words(problems=['a question while none is open'])
    if ask_id is not None and mode != 'closing':
        if asks_count(text) != 1:
            return Words(problems=['not exactly one question'])
        if open_ended:          # the opener is open-ended: any question about what the customer wants made (never a bare tag question)
            if not asks_about_the_goal(text):
                return Words(problems=['the question is not the one the layer holds open'])
            meaning = last_question(text) or text
        if not asks_the_open_question(text, meaning):
            return Words(problems=['the question is not the one the layer holds open'])
    text, claims = drop_writer_claims(text, found=found, known=known)       # in every mode, the closing included (found by the fuzz, seed 10)
    dropped = len(claims)
    if dropped and (not text.strip() or (ask_id is not None and asks_count(text) != 1)):
        return Words(problems=['a claim that cannot be built was all of the reply'], dropped=dropped)
    guessed = (sensitive_topics(text) - sensitive_topics(f'{draft}\n{known}')) | (sensitive_additions(text) - sensitive_additions(draft))
    if guessed:
        return Words(problems=['guesses a sensitive fact: ' + ','.join(sorted(guessed))])
    if not ends_with_a_step(text, asks=asks_count(text) > 0, has_button=has_button):
        return Words(problems=['no clear next step'])
    return Words(text=text, asks=asks, dropped=dropped, cut=cut)


def writer_state(*, lang, mode: str, message: str, history, stated: dict, statements: dict, ask: dict | None, draft: str,
                 cannot_build, declared_defaults, closed, already_asked) -> dict:
    """The structured state the model words a reply from. Nothing else reaches the model (no account, no project id, no other customer)."""
    def cut(v, n):
        return ' '.join(str(v).split())[:n]
    return {'language': _lang(lang), 'mode': mode, 'customer_message': cut(message, MAX_STATE_CHARS),
            'conversation': [{'role': r, 'text': cut(t, 280)} for r, t in list(history)[-6:]],
            'stated': {k: cut(v, 140) for k, v in list(stated.items())[:30]}, 'game_statements': {k: cut(v, 200) for k, v in statements.items()},
            'ask': ask, 'draft': cut(draft, MAX_STATE_CHARS), 'can_build': list(CAN_BUILD), 'cannot_build': [cut(x, 120) for x in cannot_build],
            'declared_defaults': [cut(x, 200) for x in declared_defaults], 'closed': sorted(closed), 'already_asked': sorted(already_asked)}


def calls_made(messages) -> tuple[int, Decimal]:
    """(calls, cost) of the writer's model calls in this conversation, from the stored assistant messages (`fc_call`; a failed or refused
    call is stored at its worst case). Raises when the messages cannot be read: the caller treats that as 'bound reached'."""
    n, cost = 0, Decimal('0')
    for m in messages:
        meta = (m.get('interpretation') or {}).get('fc_call') if m.get('role') == 'assistant' else None
        if meta:
            calls = meta.get('calls', 1)           # a led turn that asked the model again records every call it made (model_led.attempts_record)
            if isinstance(calls, bool) or not isinstance(calls, int) or not 1 <= calls <= 20:
                raise ValueError('a stored count of calls that is not a whole number from 1 to 20')
            n += calls
            c = Decimal(str(meta.get('cost') or '0'))
            if not c.is_finite() or c < 0:
                raise ValueError('a stored cost that is not a non-negative number')
            cost += c
    return n, cost


def writer_bound(messages, *, per_call: Decimal | None = None, cap: Decimal | None = None, max_calls: int | None = None) -> Decimal:
    """BEFORE each call, fail closed: the most the next call may be quoted at (the per-call bound, or what is left of the conversation's
    cap if less). Raises CallBoundExceeded when no call is allowed: the cap or the call count reached, or the count cannot be read.
    The three bounds default to the writer's own (WRITER_*, read at call time); the owner's led conversation passes its own (model_led.led_bound)."""
    per_call = WRITER_CALL_MAX_USD if per_call is None else per_call
    cap = WRITER_CONVERSATION_CAP_USD if cap is None else cap
    max_calls = WRITER_MAX_CALLS if max_calls is None else max_calls
    try:
        n, spent = calls_made(list(messages))
    except Exception as exc:
        raise CallBoundExceeded(f'the count of calls cannot be read: {type(exc).__name__}') from exc
    if n >= max_calls:
        raise CallBoundExceeded(f'{n} calls already made; at most {max_calls} per conversation')
    left = cap - spent
    if left <= 0:
        raise CallBoundExceeded(f'{spent} already spent; at most {cap} per conversation')
    return min(per_call, left)


class Composed:
    __slots__ = ('words', 'call', 'checked')

    def __init__(self, words=None, call=None, checked=None):
        self.words, self.call, self.checked = words, call, checked


def compose_reply(writer, state: dict, messages, **checks) -> Composed:
    """Composed(words or None, the `fc_call` record or None, the checks' Words or None). `writer(system, user, max_cost) -> (text, cost_usd)`
    is the existing intake route (a durable reservation, free_writer.ReservedFreeWriter) and is told the most it may cost. A call that was
    made is ALWAYS recorded -- at the worst case (the bound it was told) when it failed or its cost is unknown -- so a failed or refused
    call counts against the cap too. No call is made when a bound is reached or the count cannot be read: nothing recorded, logged.
    Never raises: every refusal is logged as an error with its cause, and the caller uses the fixed words."""
    import json
    if writer is None:
        return Composed()
    try:
        limit = writer_bound(messages)
    except CallBoundExceeded as exc:
        _LOG.error('FC_CALL_BOUND %s', exc)
        return Composed()
    mode = state.get('mode')
    worst = {'cost': str(limit), 'state': 'attempted', 'mode': mode}
    try:
        text, cost = writer(WRITER_SYSTEM, json.dumps(state, ensure_ascii=False, sort_keys=True), limit)
        cost = Decimal(str(cost))
        if not cost.is_finite() or cost < 0:
            raise ValueError(f'a cost that is not a non-negative number: {cost}')
    except Exception as exc:                     # a failed call is a failed call: the fixed words, the worst case counted
        _LOG.error('FC_WRITER_FAILED %s: %s', type(exc).__name__, str(exc)[:200])
        if getattr(writer, 'last_reservation_id', None):
            worst['reservation_id'] = writer.last_reservation_id       # the reservation row that holds the cost (a pending one settles there)
        return Composed(call=worst)
    record = {'cost': str(cost), 'state': 'made', 'mode': mode}
    reservation = getattr(writer, 'last_reservation_id', None)
    if reservation:
        record['reservation_id'] = reservation
    if cost > limit:
        _LOG.error('FC_COST_BOUND cost=%s bound=%s', cost, limit)
        return Composed(call=record)
    checked = check_words(text, mode=mode, **checks)
    if checked.text is None:
        kind = refusal_class(checked.problems[0])
        refusals = 1 + sum(1 for m in messages if m.get('role') == 'assistant' and ((m.get('interpretation') or {}).get('fc_call') or {}).get('refused'))
        _LOG.error('FC_WRITER_REFUSED class=%s refusals_in_conversation=%s', kind, refusals)      # a class and a count, never the text
        record['refused'], record['refusals'] = kind, refusals
        return Composed(call=record, checked=checked)
    return Composed(words=checked.text, call=record, checked=checked)


# --------------------------------------------------------------------------------------------- the game's own facts, quoted
_GAME_STYLE = re.compile(r'סגנון\s+(?:גרפי|ויזואלי|עיצובי)|גרפיקה|קריקטור|פיקסל|ריאליסטי|art\s+style|cartoon|pixel', re.I)
_GAME_SOUND = re.compile(r'סאונד|צלילים|אפקט\S*\s+קול|מוזיקה|שיר\s+רקע|\bsounds?\b|\bmusic\b', re.I)
_STATED = {'game_play': 'מה השחקן עושה, איך מנצחים ואיך מפסידים', 'game_levels': 'השלבים והקושי',
           'game_controls': 'השליטה', 'art_style': 'הסגנון הגרפי', 'sound': 'הסאונד והמוזיקה'}
_STATED_EN = {'game_play': 'what the player does, how they win and lose', 'game_levels': 'the levels and the difficulty',
              'game_controls': 'the controls', 'art_style': 'the art style', 'sound': 'the sound and the music'}


def _sentences_of(text: str) -> list[str]:
    return [s.strip() for s in re.split(r'(?<=[.!?\n])\s+|\n', text or '') if s.strip()]


def game_statements(brief) -> dict[str, str]:
    """{item: the customer's own sentence(s)} for a game brief: the three facts the discovery layer already took from the request
    (source "message", never a default) and the art style and the sound, quoted from the request's own sentences. Nothing invented:
    an item the request does not state is absent, and the conversation asks about it (or offers it)."""
    out: dict[str, str] = {}
    for key in ('game_play', 'game_levels', 'game_controls'):
        rec = (getattr(brief, 'fields', None) or {}).get(key) or {}
        if rec.get('source') == 'message' and str(rec.get('value') or '').strip():
            out[key] = ' '.join(str(rec['value']).split())
    prompt = getattr(brief, 'prompt', '') or ''
    from .. import discovery as d
    units = d.request_units(prompt)            # a heading keeps its bullet items, and no bullet marker is quoted (2026-12-20, "שליח הכוכבים")
    for key, rx in (('art_style', _GAME_STYLE), ('sound', _GAME_SOUND)):
        found = d.quote_units(units, rx)
        if found:
            out[key] = ' '.join(found.split())[:300]
    return out


def game_lines(brief, lang) -> list[str]:
    """The summary lines for a game brief: each stated item, marked as taken from the request, with the customer's own words."""
    he = _lang(lang) == 'he'
    lead = 'מתוך הבקשה שלכם' if he else 'From your request'
    asis = 'כפי שכתבתם' if he else 'As you wrote'
    names = _STATED if he else _STATED_EN
    return [f'{lead}: {names[k]}. {asis}: «{quote}»' for k, quote in game_statements(brief).items()]


# ---- a typed answer to one of the game's own questions (review of #783, S-2): the owner answered "מנצחים כשמסיימים עם יותר שערים מהיריב ומפסידים אם
# היריב הבקיע יותר" three times and the deterministic reader took none of it, so the question closed and the conversation never reached the summary.
_GAME_ANSWER = {
    'game_play': re.compile(r'מנצח|מפסיד|ניצחון|הפסד|לנצח|להפסיד|שערים|נקודות|תוצאה|הכי\s+הרבה|יותר\s+מ|\bwin|\blose|\bscore|\bgoals?\b', re.I),
    'game_levels': re.compile(r'(?:\d+|שני|שתי|שלוש\S*|ארבע\S*|חמש\S*|שש\S*|עשר\S*)\s+(?:שלבים|רמות|levels?)|רמות\s+קושי|רמת\s+קושי|קל\b.*(?:בינוני|קשה)|\blevels?\b|\bdifficulty\b', re.I),
    'game_controls': re.compile(r'ג\'ויסטיק|כפתור|כפתורים|מגע|מקלדת|חצים|עכבר|שליטה|\bjoystick|\bbuttons?\b|\btouch\b|\bkeyboard\b|\bmouse\b', re.I),
}


GAME_QUESTIONS = ('game_play', 'game_levels', 'game_controls')
_GAME_DEFAULT = {
    'game_play': ('לא ענית על "מה עושים במשחק, איך מנצחים ואיך מפסידים", ולכן המשחק ייבנה לפי התיאור שכתבתם בהודעה הראשונה. אפשר לתקן בכל רגע בשיחה',
                  'You did not answer "what do you do in the game, how do you win and lose", so the game is built from the description in your first message. You can correct it at any time in the chat'),
    'game_levels': ('לא ענית על "כמה שלבים ואיך הקושי עולה", ולכן השלבים והקושי ייקבעו לפי התיאור שכתבתם בהודעה הראשונה. אפשר לתקן בכל רגע בשיחה',
                    'You did not answer "how many levels and how the difficulty grows", so the levels and the difficulty follow the description in your first message. You can correct it at any time in the chat'),
    'game_controls': ('לא ענית על "איך שולטים במשחק", ולכן השליטה תיקבע לפי התיאור שכתבתם בהודעה הראשונה. אפשר לתקן בכל רגע בשיחה',
                      'You did not answer "how the game is controlled", so the controls follow the description in your first message. You can correct it at any time in the chat'),
}


def game_default_said(question_id: str, said: str) -> dict:
    he, en = _GAME_DEFAULT[question_id]
    return {'he': he, 'en': en}      # no quote: a cut in the middle of the first message is not what the question was about


def reads_as_a_game_answer(question_id: str, message: str) -> bool:
    """True when a typed message is an answer to the game question just asked: not itself a question, at least three words, and it carries a word of that
    answer ("מנצחים ...", "שלוש רמות קושי", "ג'ויסטיק ושלושה כפתורים"). A bare "כן" or "תבנה" is none: the question stays open and is bounded."""
    rx = _GAME_ANSWER.get(question_id)
    text = ' '.join((message or '').split())
    if rx is None or '?' in text or '\u061f' in text or len(text.split()) < 3:
        return False
    return bool(rx.search(text))
