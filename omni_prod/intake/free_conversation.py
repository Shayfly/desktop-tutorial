"""OMNI_INTAKE_CONVERSATION: the free-conversation agent of the intake route (the owner, 2026-12-16: "מאשר לך להתחיל את
הסוכן של השיחה החופשית"). `off` (default) or `owner` (the owner's own account, compared exactly as pricing.owner_account does,
never an operator list). Any other value raises, an empty one included (CLAUDE.md section 3): a variable set to nothing is a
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

Money: no new provider, no schema, no pricing change. The agent's own spend is at most one extra model call per brief
(EXTRA_CALLS_PER_BRIEF), at most EXTRA_COST_USD, counted from the stored messages and failing CLOSED: a count that cannot be read,
a call already made or a cost over the bound means no call, and the fixed words are used instead.
"""
from __future__ import annotations

import contextvars
import logging
import os
import re
from decimal import Decimal

FLAG = 'OMNI_INTAKE_CONVERSATION'
VALUES = ('off', 'owner')

SHOW_LIMIT = 1                     # a question is asked once in a conversation; the second time closes it (loudly)
MAX_QUESTIONS = 1                  # per reply
EXTRA_CALLS_PER_BRIEF = 1          # the agent's own model calls, besides the interpretation every message already pays for
EXTRA_COST_USD = Decimal('0.02')   # and the most they may cost together
MAX_OPENING_CHARS = 400

_LOG = logging.getLogger(__name__)


class CallBoundExceeded(Exception):
    """The agent's own model call is refused: already made, over the cost bound, or the count could not be read."""


def mode() -> str:
    raw = os.environ.get(FLAG)
    if raw is None:
        return 'off'
    if raw.strip() not in VALUES:
        raise ValueError(f'{FLAG} must be one of {VALUES} (or unset), not {raw!r}')
    return raw.strip()


def active(account_id) -> bool:
    """On for this account: the flag is `owner` and the account is the owner's. Reads (and so checks) the flag every time."""
    from ..pricing import owner_account
    return mode() == 'owner' and bool(owner_account(account_id))


_SCOPE: contextvars.ContextVar[bool] = contextvars.ContextVar('free_conversation_scope', default=False)


def enter(account_id) -> contextvars.Token:
    """Once at the start of a turn, after the turn's own mode() has checked the flag (and raised on a bad value)."""
    from ..pricing import owner_account
    return _SCOPE.set(os.environ.get(FLAG, 'off').strip() == 'owner' and bool(owner_account(account_id)))


def leave(handle: contextvars.Token) -> None:
    _SCOPE.reset(handle)


def scoped() -> bool:
    """True only inside a turn of the owner's account with the flag on; False everywhere else (the existing intake)."""
    return _SCOPE.get()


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
    return 'he' if lang == 'he' else 'en'


def greeting(lang) -> str:
    return GREETING[_lang(lang)]


def open_question(lang) -> str:
    return OPEN_QUESTION[_lang(lang)]


def next_step(lang) -> str:
    return NEXT_STEP[_lang(lang)]


# What is built when a question was closed without an answer (verified: contract.py builds personal=False when personal_data is skipped).
DEFAULT_BUILT = {'personal_data': {'he': 'לכן לא יישמרו פרטים אישיים של מבקרים באתר: זו ברירת המחדל הבטוחה, ואפשר לשנות אותה בעריכת המפרט.',
                                   'en': 'So the site will not store visitors\' personal details: the safe default, which can be changed in the specification.'}}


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
    'logo': {'he': 'אין לכם לוגו, אז אוכל להכין לכם את שם העסק בכתב יפה במקום לוגו, ותוכלו להחליף אחר כך. רוצים שאכין',
             'en': 'No logo yet, so I can set the business name in nice lettering instead of a logo, and you can replace it later. '
                   'Shall I make that',
             # a plain yes / no to the offer is the catalog's own option (conversation_agent.typed_choice)
             'answers': {'yes': 'text', 'no': 'none'},
             'stands_on': ('omni_prod/discovery.py', "_o('text', 'שם העסק בכתב יפה, במקום לוגו'")},
}
OFFER_QUESTIONS = tuple(OFFERS)            # the question ids that are asked as an offer


def offer_for(question_id: str, lang) -> str | None:
    entry = OFFERS.get(question_id)
    return entry[_lang(lang)] + '?' if entry else None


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
_FUTURE_NO = re.compile(r'(?:סאונד|צליל|מוזיק|תלת|אנימציה|גרפיק)\S*\s+(?:\S+\s+){0,2}?לא\s+(?:יהיה|תהיה|יהיו|יכלול|תכלול|ייכלל|תיכלל|ייכללו|יצורף|תצורף)', re.I)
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


def ends_with_a_step(text: str, *, asks: bool, has_button: bool) -> bool:
    """A reply ends with one clear next step: a question, or a button (the approval), or a sentence that tells what to do."""
    last = (_split(text)[-1] or [''])[-1] if (text or '').strip() else ''     # the LAST sentence tells what to do
    return asks or has_button or bool(re.search(r'(?<![\w\u0590-\u05ff])(?:כתבו|לחצו|ענו|שלחו|פתחו|שאלו|write|press|click|answer|open|tell\s+me|ask)(?![\w\u0590-\u05ff])', last, re.I))


# ---------------------------------------------------------------------------------------------------- the extra model call
def calls_made(messages) -> tuple[int, Decimal]:
    """(calls, cost) of the agent's own model calls in this brief, from the stored assistant messages (`fc_call`). Raises when the
    messages cannot be read: the caller treats that as 'bound reached'."""
    n, cost = 0, Decimal('0')
    for m in messages:
        meta = (m.get('interpretation') or {}).get('fc_call') if m.get('role') == 'assistant' else None
        if meta:
            n += 1
            cost += Decimal(str(meta.get('cost') or '0'))
    return n, cost


def check_call_bound(messages) -> None:
    """Fails closed: raises CallBoundExceeded unless one more call stays inside EXTRA_CALLS_PER_BRIEF and EXTRA_COST_USD."""
    try:
        n, cost = calls_made(list(messages))
    except Exception as exc:
        raise CallBoundExceeded(f'the count of calls cannot be read: {type(exc).__name__}') from exc
    if n >= EXTRA_CALLS_PER_BRIEF:
        raise CallBoundExceeded(f'{n} call(s) already made; at most {EXTRA_CALLS_PER_BRIEF} per brief')
    if cost >= EXTRA_COST_USD:
        raise CallBoundExceeded(f'{cost} already spent; at most {EXTRA_COST_USD} per brief')


OPENING_SYSTEM = ('You open a customer conversation for a platform that builds websites and games. Write ONE short greeting and ONE open '
                  'question, in plain Hebrew, about what the customer wants to create. Do not offer or promise anything. No list.')


def valid_opening(text, lang) -> str | None:
    """The writer's words when they pass every check, else None: one question, short, in the conversation's language, no claim about
    what cannot be built, nothing but text."""
    if not isinstance(text, str):
        return None
    words = ' '.join(text.split())
    if not words or len(words) > MAX_OPENING_CHARS or len(text.strip().split('\n')) > 2:
        return None
    if question_count(words) != 1 or false_claims(words):
        return None
    if _lang(lang) == 'he' and not re.search(r'[֐-׿]', words):
        return None
    return words


def compose_opening(writer, request: str, lang, messages) -> tuple[str | None, dict | None]:
    """(words or None, the record to store as `fc_call` or None). `writer(system, user, max_cost) -> (text, cost_usd)` is the existing
    provider route and is told the most it may cost. A call that was made is ALWAYS recorded -- with the worst case (EXTRA_COST_USD)
    when it failed or its cost is unknown -- so a failed or refused call counts against the bound too (review of #775: it was counted
    only when it passed every check). No call is made when the bound is reached or the count cannot be read: (None, None), logged.
    Never raises: every refusal is logged as an error with its cause, and the fixed words are used."""
    if writer is None:
        return None, None
    try:
        check_call_bound(messages)
    except CallBoundExceeded as exc:
        _LOG.error('FC_CALL_BOUND %s', exc)
        return None, None
    worst = {'cost': str(EXTRA_COST_USD), 'state': 'attempted'}
    try:
        text, cost = writer(OPENING_SYSTEM, (request or '')[:1000], EXTRA_COST_USD)
        cost = Decimal(str(cost))
        if not cost.is_finite() or cost < 0:
            raise ValueError(f'a cost that is not a non-negative number: {cost}')
    except Exception as exc:                     # a failed call is a failed call: the fixed words, the worst case counted
        _LOG.error('FC_WRITER_FAILED %s: %s', type(exc).__name__, str(exc)[:200])
        return None, worst
    record = {'cost': str(cost), 'state': 'made'}
    if cost > EXTRA_COST_USD:
        _LOG.error('FC_COST_BOUND cost=%s bound=%s', cost, EXTRA_COST_USD)
        return None, record
    words = valid_opening(text, lang)
    if words is None:
        _LOG.error('FC_WRITER_REFUSED the words did not pass the checks')
        return None, record
    return words, record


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
    for key, rx in (('art_style', _GAME_STYLE), ('sound', _GAME_SOUND)):
        found = [s for s in _sentences_of(prompt) if rx.search(s)]
        if found:
            out[key] = ' '.join(' '.join(found).split())[:300]
    return out


def game_lines(brief, lang) -> list[str]:
    """The summary lines for a game brief: each stated item, marked as taken from the request, with the customer's own words."""
    he = _lang(lang) == 'he'
    lead = 'מתוך הבקשה שלכם' if he else 'From your request'
    asis = 'כפי שכתבתם' if he else 'As you wrote'
    names = _STATED if he else _STATED_EN
    return [f'{lead}: {names[k]}. {asis}: «{quote}»' for k, quote in game_statements(brief).items()]
