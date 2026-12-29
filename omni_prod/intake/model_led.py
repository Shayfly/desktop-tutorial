"""The model-led intake conversation (OMNI_INTAKE_CONVERSATION=owner_led; the owner's account only). Slice 2 of
docs/design/model_led_intake_2026-12-16.md.

The owner, 2026-12-16: "אני לא רוצה שום דבר רובוטי בשיחה, רק שהמודל יעקוב אחרי הבריף מול הלקוח"; "בכל פעם שהסוכן עושה סיכום וקובע מה שהוא
הבין אין דרך לעדכן אותו באמת… עריכת הבקשה אמורה להיות בשיחה של הסוכן-מודל מול הלקוח, לא כמו חוזה שצריך לחתום עליו"; "ברגע שיש סיכום אי אפשר
לשנות אותו, וכשיש בו משהו שאי אפשר לבנות הוא נתקע עליו".

ONE model call per customer message (the interpretation call that was always made): its reply STANDS (the writer of #778 is not used in a led
turn). What the deterministic layer still decides, and nothing else: that a fact is the customer's own words (the evidence rule of
interpreter.validate_model_output), the declared defaults, what the platform cannot build, the price, the fingerprint, the approve action,
and the bounds below. This module is pure: constants, the system addendum, and the checks the supervisor applies; the supervisor method that
uses them is ConversationSupervisor._led_reply.

Every bound is counted from what was STORED with the earlier replies (`led` in the message's interpretation), never from what the model says
about itself, so a model that under-reports cannot loop:

  LED_ASK_AT_MOST          an item is asked at most this many times; a further ask is stripped and the item gets its declared default
  LED_NO_PROGRESS_AT_MOST  this many consecutive replies that ask and changed nothing close the open items with declared defaults and
                           show the summary (the third reply, not a fourth)
  the money                the owner's own caps for HIS led conversation (LED_CALL_MAX_USD, LED_CONVERSATION_CAP_USD, LED_MAX_CALLS; the
                           owner, 2026-12-17: "שאין הגבלה של מילים ותווים וטוקנים ולא הגבלה של שום דבר. הכל פתוח. שתמיד המודל עונה."),
                           checked BEFORE the call, failing closed, counted from the stored `fc_call` records. They are not limits on a
                           sound conversation; they are the loop's bound (CLAUDE.md section 3) and the owner may remove them
"""
from __future__ import annotations

import logging
import re
from decimal import Decimal

from . import free_conversation as FC

LED_ASK_AT_MOST = 2
LED_NO_PROGRESS_AT_MOST = 3
LED_CONTEXT_CHARS = 4000             # the context the model reads in a led turn (the worst-case quote must fit LED_CALL_MAX_USD)
# The owner, 2026-12-17 (chat, relayed by the orchestrating session): "שאין הגבלה של מילים ותווים וטוקנים ולא הגבלה של שום דבר. הכל פתוח.
# שתמיד המודל עונה." A money decision for HIS account only: the led conversation runs on the owner's account alone (free_conversation.led()),
# and the writer of #778/#783 keeps its own WRITER_* bounds. 700 tokens cut a Hebrew JSON in production (finish_reason=max_tokens, twice).
LED_MAX_TOKENS = 4000                # what a led reply may use; the catalogue's claude-sonnet-5-5 allows 64000 (infra/worker-host/model-catalog.json)
LED_CALL_MAX_USD = Decimal('0.10')   # what a call of unknown cost (a failed one, or one whose price could not be read) counts as against the cap: the worst-case quote of a 4000-token call, 0.0821, rounded up (review of 8c03e2ee, N-3: at 0.50 ten failed calls closed a conversation with nothing spent). It refuses nothing: the quote before a led call blocks nothing (the owner, 2026-12-17: "תבטל את זה"); was the quote bound 0.05
LED_CONVERSATION_CAP_USD = Decimal('5.00')   # was 0.50
LED_MAX_CALLS = 60                   # was 24 (a bound on the loop, whatever the money says)
# The owner, 2026-12-17 (relayed): "תמיד המודל צריך להיות פעיל, אין מצב כזה שלא!!!" When a led call fails or is cut, the MODEL is asked again, silently,
# before anything else is said: at most this many more calls in one turn, each with a higher output allowance than the one before. Every attempt is a
# call of its own (its own reservation, its own settled cost) and is counted against the conversation's bound like any other.
LED_RETRY_TOKENS = (8000, 16000)
# A SLOW call is not a failed one (2026-12-25, reproduced with a mock provider): each led call was waited for OMNI_INTAKE_WAIT_SECONDS (8 s by default),
# then read as a failure and the model was asked again on a new reservation while the first call still ran. One slow answer became three paid calls, and
# the customer was told that the model did not answer. Now the turn keeps waiting for the SAME reservation, and only a call that ended without a usable
# answer is asked again. The one bound of all the calls of a turn: a call by the provider chain ends 75 s after the worker took it
# (provider_chain.CHAIN_DEADLINE_SECONDS), 25 s are left for the queue of the one worker, and 20 s for the rest of the request, which is cut at 120 s
# (vercel.json maxDuration). A picture is read in a request of its own, before this one.
LED_TURN_WAIT_SECONDS = 100.0
LED_RETRY_MIN_SECONDS = 20.0         # an estimate: with less than this left of the turn's wait, a new paid call would hardly be answered in time: it is not made
LED_PROMPT_VERSION = 'intake-prompt/9-led-b'
MAX_CHANGES = 6                      # quotes of one message that change the request
MAX_CHANGE_CHARS = 400
LED_PROSE_CHARS = 700

_LOG = logging.getLogger(__name__)


def attempts_record(interps) -> dict | None:
    """The `fc_call` record of ONE turn's model calls (the first call and every silent retry): the sum of what they cost (a call of unknown cost counts
    at LED_CALL_MAX_USD, its worst case) and how many were made. None when no paid call was made."""
    cost, calls, last, unknown = Decimal('0'), 0, None, False
    for interp in interps:
        if interp is None or not getattr(interp, 'reservation_id', None):
            continue                  # no reservation, no paid call: a limit or a deterministic reading is not counted as a call
        try:
            one = None if interp.cost_usd is None else Decimal(str(interp.cost_usd))
            if one is not None and (not one.is_finite() or one < 0):
                one = None
        except Exception:
            one = None
        unknown = unknown or one is None
        cost += LED_CALL_MAX_USD if one is None else one
        calls += 1
        last = getattr(interp, 'reservation_id', None) or last
    if not calls:
        return None
    record = {'cost': str(cost), 'mode': 'led', 'state': 'attempted' if unknown else 'made'}
    if calls > 1:
        record['calls'] = calls
    if last:
        record['reservation_id'] = last
    return record


def retry_wanted(interp) -> bool:
    """Did a led call end with nothing to use, so that the model should be asked again (silently, before any text is said)? A call that was made
    (a reservation exists) and gave no usable reply, whose failure is not a refusal of the provider (no credit, a refused key: asking again
    cannot help) and not a limit of the conversation (a budget, a turn cap, the call bound). A call that has not ended yet (PENDING) did not fail:
    its answer is still coming and is already being paid for, so a second call is never opened beside it."""
    if interp is None or getattr(interp, 'limit', None) is not None or not getattr(interp, 'reservation_id', None):
        return False
    if str(getattr(interp, 'interpreter', '')).startswith('model') and str(getattr(interp, 'reply', '') or '').strip():
        return False
    if getattr(interp, 'cost_state', None) == 'PENDING':
        return False
    notes = [str(n) for n in getattr(interp, 'dropped', None) or ()]
    from .worker_route import NOT_TAKEN
    if any(NOT_TAKEN in n for n in notes):               # no worker took the call: another one would wait in the same queue
        return False
    return not any('above the bound' in n for n in notes)


def led_bound(messages) -> Decimal:
    """The writer's fail-closed bound (free_conversation.writer_bound), with the led conversation's own three limits. It decides whether a call may be made (calls, money already spent); the quote of the call is NOT checked against it."""
    return FC.writer_bound(messages, per_call=LED_CALL_MAX_USD, cap=LED_CONVERSATION_CAP_USD, max_calls=LED_MAX_CALLS)

LED_SYSTEM = (
    ' LED MODE: you LEAD this conversation like a person who follows the customer\'s brief; the app only checks you. These rules win over the rules above. '
    '1. Add three JSON keys: "ready" (bool), "asks" (ids copied from context.led.open_items that your reply asks about, [] if none), "changes" (EXACT quotes '
    'from the CURRENT message of anything that changes, adds or removes something about the product; [] if none). '
    '2. Answer what was said, in the customer\'s words. At most ONE question, only about an open item whose asked_out is false; never the same thing twice; '
    'ask nothing when nothing important is open, or about what the request already states. '
    '3. ready=true when nothing important is open or the customer wants to go on: the app then settles open items with declared defaults and shows the summary, '
    'price and button itself; you write 1-3 plain sentences (what is built, the key decisions, the defaults you rely on): no list, no price, no credits. '
    '4. A change, before or after the summary (context.led.summary.shown), goes in "changes" and your reply says in one sentence what changed; never say you '
    'did not recognise a real change. A message that only asks, thanks or agrees changes nothing. '
    '5. Never write a price, credits, duration or status; never say anything was approved, paid or started. '
    '6. What is in context.led.cannot_build_here or context.platform.not_yet is not built here: never promise it; say once that it is not included and the rest '
    'goes on; it never holds the customer. '
    '7. A typed "yes" approves nothing: the button under the summary does; say so once. '
    '8. context.led.not_recorded were refused for lack of the customer\'s words: do not state them as decided. '
    '9. OUTPUT: the whole JSON under 450 tokens (a cut answer is lost): "reply" at most 350 characters; proposals only for facts of the CURRENT message, '
    '"evidence" at most 60 characters; "changes"/"asks" only when needed; no key twice.')


# The owner, 2026-12-19: "הוא בכלל לא קורא את התמונה ומה יש בה ... פשוט שהמודל יקרא את זה, וזהו" -- open, not about a character. A picture the customer
# attaches is given to the model as what the one vision reading (image_reading.py, #803) said it shows, or as "not read" with the reason. Rule 10.
LED_SYSTEM = LED_SYSTEM + (
    ' 10. ATTACHMENTS: context.led.attachments lists the pictures attached to THIS message. Each has "reading" (what the picture shows: subject, style, '
    'colours, layout; made once by a vision model, and it is ALL you know of the picture) or "not_read" (the reason). With a reading, answer like a person who '
    'looked: say what it shows, and use it when the customer points at it ("like this", "in this style"); never ask what is in a picture you have a reading of; '
    'never claim to see more than the reading says. With "not_read", say plainly you could not read it and ask for a few words about it; never pretend.')
LED_PROMPT_VERSION = 'intake-prompt/9-led-c'          # rule 10 (attachments) was added to the led text
# The owner, 2026-12-24: "אם בצ'אט אני אומר לו לשחרר, אז הוא משחרר ... יש מלא אופציות, זה כאילו שיחה חופשית ... תעשה מה שאתה יכול לעשות, ותבנה איך
# שאתה יכול, זה גם אותו דבר". Rule 11: the model says only THAT the message means it (one boolean in the call it already makes, no second call);
# what leaves the plan is decided by capability_dismissal, never by the model.
LED_SYSTEM = LED_SYSTEM + (
    ' 11. RELEASE: context.led.blocking (when present) names the parts that are not built here yet and hold the build. Add "release": true when the '
    'CURRENT message means, in any words, slang or typos, in any language: go on without them, drop or cancel what holds, build what you can. "release": '
    'false when it asks about them, wants them kept or built, or changes something else. When the customer drops some and keeps others, "release" is the '
    'list of the dropped names, copied exactly from context.led.blocking. The app then removes them and says which; your reply must not say they are '
    'still required. Omit the key when context.led.blocking is absent.')
LED_PROMPT_VERSION = 'intake-prompt/9-led-d'          # rule 11 (release by meaning) was added to the led text

ATTACH_MAX = 3                       # pictures given to the model in one turn (the rest are listed as not_read: over_limit)
ATTACH_LISTED = 20                   # = attachments.MAX_PER_MESSAGE: the most a message can carry
ATTACH_FIELD_CHARS = 700             # the description of one picture, in all (its own bounds are image_reading.MAX_*)


def attachment_facts(attachments) -> list[dict]:
    """The `led.attachments` section of the context (data only): per picture, the stored reading or the reason it has none. A reading counts only when
    image_reading.saw() says so; everything else is `not_read` with a reason (an image_reading code, `pending`, `no_reading` or `unknown`). Never an
    empty reading, never a guess."""
    import json
    from .. import image_reading as IR
    from .. import picture_understanding
    out = []
    for i, a in enumerate(list(attachments or ())[:ATTACH_LISTED]):
        understood = picture_understanding.of(a)
        if understood is not None and (i >= ATTACH_MAX or not understood['safe']):      # understood by its own reading: never told as "not read"
            out.append({'id': str(a.get('id', ''))[:40], 'kind': str(a.get('kind', ''))[:12], 'understood': picture_understanding.led_item(understood)})
            continue
        if i >= ATTACH_MAX:          # beyond the bound: listed, never read, and the platform says so (over_limit)
            out.append({'id': str(a.get('id', ''))[:40], 'kind': str(a.get('kind', ''))[:12], 'not_read': 'over_limit'})
            continue
        reading = (a.get('annotation') or {}).get('reading') if isinstance(a, dict) else None
        item = {'id': str(a.get('id', ''))[:40], 'kind': str(a.get('kind', ''))[:12]}
        if IR.saw(reading):
            desc = reading['description']
            whole = {k: desc.get(k) for k in ('subject', 'style', 'colours', 'layout')}
            item['reading'] = whole if len(json.dumps(whole, ensure_ascii=False)) <= ATTACH_FIELD_CHARS else {'subject': str(desc.get('subject'))[:ATTACH_FIELD_CHARS]}
        else:
            code = reading.get('code') if isinstance(reading, dict) else None
            status = reading.get('status') if isinstance(reading, dict) else None
            item['not_read'] = code if code in IR.CODES else ('pending' if status == 'pending' else ('no_reading' if not reading else 'unknown'))
        if understood is not None:
            item['understood'] = picture_understanding.led_item(understood)
        out.append(item)
    return out


UNREAD_NOTE = {
    'he': 'לא הצלחתי לקרוא את התמונה ({why}), ולכן מה שאמרתי לא מבוסס עליה. תכתבו לי כמה מילים עליה ואמשיך משם.',
    'en': 'I could not read the picture ({why}), so what I said is not based on it. Tell me a few words about it and I will go on from there.',
    'ar': 'لم أتمكن من قراءة الصورة ({why})، لذلك ما قلته لا يعتمد عليها. اكتبوا لي بضع كلمات عنها وسأتابع من هناك.'}
UNREAD_NOTE_MANY = {            # more than one picture in the message: never "the picture"
    'he': 'לא הצלחתי לקרוא את כל התמונות ({why}), ולכן מה שאמרתי לא מבוסס על כולן. תכתבו לי כמה מילים על מה שלא נקרא ואמשיך משם.',
    'en': 'I could not read all of the pictures ({why}), so what I said is not based on all of them. Tell me a few words about the ones not read and I will go on from there.',
    'ar': 'لم أتمكن من قراءة كل الصور ({why})، لذلك ما قلته لا يعتمد عليها كلها. اكتبوا لي بضع كلمات عن التي لم تُقرأ وسأتابع من هناك.'}
UNREAD_WHY = {
    'he': {'no_reading': 'הקריאה לא פעילה', 'pending': 'היא עדיין נקראת', 'not_connected': 'הקריאה לא מחוברת כרגע', 'cap': 'הגעתי לתקרת הקריאות של הפרויקט',
           'busy': 'הקריאה עסוקה כרגע', 'unreadable': 'היא לא ברורה לי', 'protected': 'היא כוללת שם מוגן שלא אתאר', 'unknown': 'היא לא נקראה', 'over_limit': 'קראתי רק את שלוש הראשונות'},
    'en': {'no_reading': 'reading is not active', 'pending': 'it is still being read', 'not_connected': 'reading is not connected right now',
           'cap': 'the reading cap of the project was reached', 'busy': 'reading is busy right now', 'unreadable': 'it is not clear to me',
           'protected': 'it contains a protected name I will not describe', 'unknown': 'it was not read', 'over_limit': 'I read only the first three'},
    'ar': {'no_reading': 'القراءة غير مفعّلة', 'pending': 'ما زالت قيد القراءة', 'not_connected': 'القراءة غير متصلة حالياً',
           'cap': 'تم بلوغ سقف القراءة للمشروع', 'busy': 'القراءة مشغولة حالياً', 'unreadable': 'غير واضحة لي',
           'protected': 'تحتوي على اسم محمي لن أصفه', 'unknown': 'لم تُقرأ', 'over_limit': 'قرأت الثلاث الأولى فقط'}}


def unread_note(attachments, lang: str) -> str:
    """The sentence the PLATFORM adds to a led reply when a picture of the turn has no reading, whatever the model said: deterministic, so a failed
    reading is never passed off as a look (the model is also told, rule 10, but its words are not what this depends on). '' when every picture was read."""
    lang = lang if lang in ('he', 'ar') else 'en'
    facts = attachment_facts(attachments)
    why = [f['not_read'] for f in facts if 'not_read' in f]
    table = UNREAD_NOTE_MANY if len(facts) > 1 else UNREAD_NOTE
    return table[lang].format(why='; '.join(UNREAD_WHY[lang][w] for w in dict.fromkeys(why))) if why else ''


def system(base: str) -> str:
    """The system text of a led call: the base reading prompt plus the led rules."""
    return base + LED_SYSTEM


def led_context(brief, history_messages, *, summary_fp: str | None, current_fp: str | None, cannot_build=(), not_recorded=(),
                streak: int = 0, ask_counts: dict | None = None, excluded=()) -> dict:
    """The `led` section of the context the model reads (data only): the open items with their plain question and options, what the platform
    does not build for this request, the facts refused last turn, and whether a summary was shown for the current request."""
    from .. import discovery as d
    counts = ask_counts or {}
    items, seen = [], set()
    open_ids = list(dict.fromkeys(list(getattr(brief, 'open_material', None) or []) + [q.field for q in d.must_ask(brief)]))
    for f in open_ids:
        held = (getattr(brief, 'fields', None) or {}).get(f) or {}
        if f in seen or held.get('source') in ('answer', 'message') or held.get('confidence') in ('declared_default', 'safe_default'):
            continue                            # decided already (the customer's words, or a declared default): it is not an open item
        seen.add(f)
        q = d.BY_ID.get(f)
        from .. import page_requirements as PR
        about = q.he if q is not None else ((PR.TEXT.get(f) or {}).get('he') or (f, f, ''))[1]      # a page fact (phone, hours, address) has its own question
        item = {'id': f, 'about': about[:160],
                'asked': counts.get(f, 0), 'asked_out': counts.get(f, 0) >= LED_ASK_AT_MOST,
                'sensitive': bool(q is not None and not q.delegable)}
        if q is not None and q.options:
            item['options'] = [{'id': o.value, 'label': o.he[:40]} for o in q.options][:3]
        items.append(item)
    return {'open_items': items[:5], 'cannot_build_here': list(cannot_build)[:4], 'not_recorded': list(not_recorded)[:4],
            'turns_without_progress': streak, 'customer_excluded': list(excluded)[:4],
            'summary': {'shown': summary_fp is not None, 'current': summary_fp is not None and summary_fp == current_fp}}


# ------------------------------------------------------------------------------------------ what the stored replies say
def stored(messages) -> list[dict]:
    """The `led` records of the stored assistant messages, oldest first."""
    return [((m.get('interpretation') or {}).get('led') or {}) for m in messages if m.get('role') == 'assistant']


def ask_counts(messages) -> dict:
    """{item id: how many earlier led replies asked it}, from what was stored."""
    out: dict = {}
    for rec in stored(messages):
        for f in rec.get('asks') or ():
            out[f] = out.get(f, 0) + 1
    return out


def no_progress_streak(messages) -> int:
    """How many of the most recent led replies in a row asked a question and changed nothing."""
    n = 0
    for rec in reversed(stored(messages)):
        if not rec:
            break
        if not rec.get('progress'):               # counted from what the engine saw, never from what the model said about itself
            n += 1
        else:
            break
    return n


def last_summary_fp(messages) -> str | None:
    for rec in reversed(stored(messages)):
        if rec.get('summary_fp'):
            return rec['summary_fp']
    return None


def previous_replies(messages) -> set:
    """The normalised text of every earlier assistant reply of the conversation (a reply is never sent twice)."""
    return {normal(m.get('content')) for m in messages if m.get('role') == 'assistant' and (m.get('content') or '').strip()}


def normal(text) -> str:
    return re.sub(r'[\W_]+', ' ', str(text or '').lower()).strip()


# --------------------------------------------------------------------------------------------- what the model's words may do
# money and status: the platform's own words (the price card, the buttons). A sentence of the model's that says one is dropped, with an error
# line. Digits are NOT forbidden (the customer's own "14 קבוצות" and "4 דקות" belong in the summary); a digit next to a currency is.
_HE = r'(?<![\u0590-\u05ff])[והשלכב]{0,2}'            # a Hebrew word with its one-letter prefixes (not "מ": "מעולה" is not "עולה")
MONEY_STATUS = re.compile(
    r'[₪$€]|\busd\b|' + _HE + r'(?:שקל|שקלים|דולר|דולרים|קרדיט|קרדיטים|אישרתם|אושר|אישרנו|שולם|חויב)(?![\u0590-\u05ff])|ש"ח|ש״ח|'
    r'הבנייה\s+התחילה|התחלנו\s+לבנות|\bcredits?\b|\bapproved|\bstarted\s+building|\bpaid|\bcharged|سعر|تكلفة|اعتمدتم', re.I)
_PRICE_WORD = re.compile(_HE + r'(?:מחיר|מחירים|עלות|עולה)(?![\u0590-\u05ff])|\bprices?\b|\bcosts?\b', re.I)


def says_money(sentence: str) -> bool:
    """A sum, a currency, credits or a status: always; the word "price" or "cost" only beside a number ("עמוד מחירים" is a page)."""
    return bool(MONEY_STATUS.search(sentence) or (_PRICE_WORD.search(sentence) and re.search(r'\d', sentence)))


_SPLIT = re.compile(r'(?<=[.!?\u061f])\s+|\n+')


def sentences(text: str) -> list[str]:
    return [s.strip() for s in _SPLIT.split(text or '') if s.strip()]


def drop_money_status(text: str) -> tuple[str, list[str]]:
    """(the text without a sentence that says a price, a duration of money or a status, the sentences dropped)."""
    kept, dropped = [], []
    for s in sentences(text):
        (dropped if says_money(s) else kept).append(s)
    return ' '.join(kept).strip(), dropped


def clean_changes(raw, message: str, prompt: str) -> list[str]:
    """The customer's own words the model quoted as a change (`changes`): each one an exact quote of THIS message (the same evidence rule as
    a proposal), not already part of the request, a bounded number of bounded quotes. A quote the message does not hold is dropped, loudly
    (the caller logs the count); nothing the customer did not write ever enters the request."""
    from .interpreter import normalize_for_evidence
    if not isinstance(raw, list):
        return []
    said, have, out = normalize_for_evidence(message), normalize_for_evidence(prompt), []
    for item in raw[:MAX_CHANGES * 2]:
        if not isinstance(item, str):
            continue
        quote = ' '.join(item.split())[:MAX_CHANGE_CHARS]
        norm = normalize_for_evidence(quote)
        if len(norm) < 4 or norm not in said or norm in have or any(norm in normalize_for_evidence(x) for x in out):
            continue
        out.append(quote)
        if len(out) >= MAX_CHANGES:
            break
    return out


def asks_ids(raw, allowed) -> list[str]:
    """The item ids the reply says it asks about: only ids the context offered, at most three."""
    if not isinstance(raw, list):
        return []
    return [x for x in dict.fromkeys(i for i in raw if isinstance(i, str)) if x in allowed][:3]


def strip_over_asked(reply: str, asked: list[str], counts: dict, settled=()) -> tuple[str, list[str]]:
    """(the reply, the ids stripped). A question about an item already asked LED_ASK_AT_MOST times is not asked again: its question
    sentences are removed from the reply (the item gets its declared default at the close)."""
    over = [f for f in asked if counts.get(f, 0) >= LED_ASK_AT_MOST or f in settled]
    if not over:
        return reply, []
    cut = FC.drop_questions(reply)
    return (cut or reply), over


# ------------------------------------------------------------------------------- what the platform does not build, by name
# A finding of the feasibility gate that the conversation may EXCLUDE (the customer's request goes on without it, and the summary says so by
# name): sign-in and the integrations of the contract. Anything else the gate finds (an unsupported family, an unresolved requirement) is not
# excludable and is said plainly, with no approve action. One table, in the three languages of the conversation.
NOT_BUILT_NAMES = {
    'login': {'he': 'התחברות וחשבונות משתמשים', 'en': 'sign-in and user accounts', 'ar': 'تسجيل الدخول وحسابات المستخدمين'},
    'payments': {'he': 'תשלומים וסליקה', 'en': 'payments', 'ar': 'المدفوعات'},
    'maps': {'he': 'מפה אינטראקטיבית', 'en': 'an interactive map', 'ar': 'خريطة تفاعلية'},
    'sms': {'he': 'שליחת הודעות', 'en': 'sending messages', 'ar': 'إرسال الرسائل'},
    'email': {'he': 'שליחת מייל', 'en': 'sending email', 'ar': 'إرسال البريد الإلكتروني'},
    'calendar': {'he': 'חיבור ליומן', 'en': 'a calendar connection', 'ar': 'الربط بالتقويم'},
    'ai_model': {'he': 'בינה מלאכותית בתוך המוצר', 'en': 'AI inside the product', 'ar': 'الذكاء الاصطناعي داخل المنتج'},
}
CAP_KEYS = {'payments': 'integration.payment', 'sms': 'integration.messaging', 'email': 'integration.email', 'maps': 'integration.maps'}
NOT_BUILT_LINE = {
    'he': 'את {names} עדיין אי אפשר לבנות אצלנו, ולכן זה לא ייכלל. כל השאר ייבנה כמו שסיכמנו.',
    'en': '{names} cannot be built here yet, so it is not included. Everything else is built as agreed.',
    'ar': 'لا يمكن بناء {names} لدينا بعد، لذلك لن يُضمَّن. وكل ما عدا ذلك يُبنى كما اتفقنا.'}
DEFAULT_PERSISTENCE = {
    'he': 'האתר לא שומר מידע מהמבקרים: זו ברירת מחדל מוצהרת, ואפשר לשנות אותה בשיחה.',
    'en': 'The site stores nothing from visitors: a declared default, which you can change in the chat.',
    'ar': 'الموقع لا يحفظ أي معلومات من الزوار: افتراض معلن، ويمكنكم تغييره في المحادثة.'}
DEFAULT_RECORDS = {
    'he': 'האתר שומר את מה שהמבקרים ממלאים, כמו שכתבתם: זו ברירת מחדל מוצהרת, ואפשר לשנות אותה בשיחה.',
    'en': 'The site keeps what visitors fill in, as you wrote: a declared default, which you can change in the chat.',
    'ar': 'الموقع يحفظ ما يملؤه الزوار كما كتبتم: افتراض معلن، ويمكنكم تغييره في المحادثة.'}
NOTES = {
    'incomplete': {'he': 'עדיין חסר משהו שאי אפשר להשלים לבד, ולכן אין עדיין סיכום. כתבו לי מה לשנות או להוסיף.',
                   'en': 'Something is still missing that cannot be settled by default, so there is no summary yet. Tell me what to change or add.',
                   'ar': 'ما زال هناك ما لا يمكن إكماله تلقائياً، لذلك لا يوجد ملخص بعد. اكتبوا لي ما الذي تريدون تغييره أو إضافته.'},
    'contract': {'he': 'יש החלטה אחת על המוצר שהמערכת לא יכולה להכריע בלעדיכם, ולכן אין עדיין כפתור אישור. כתבו לי כאן מה לשנות בבקשה.',
                 'en': 'There is one decision about the product that cannot be made without you, so there is no approve button yet. Tell me here what to change in the request.',
                 'ar': 'هناك قرار واحد بشأن المنتج لا يمكن اتخاذه بدونكم، لذلك لا يوجد زر موافقة بعد. اكتبوا لي هنا ما الذي تريدون تغييره في الطلب.'}}

# the fields a customer's own typed answer to the question just asked (or a change of a declared default) may set in a led turn, with a quote
LED_ANSWERABLE = ('content_only',)


def token_of(item: str) -> str | None:
    """The excludable token of a feasibility finding's item ('sign-in (simple)' -> login, 'integration: maps' -> maps), or None."""
    text = str(item or '')
    if text.startswith('sign-in'):
        return 'login'
    if text.startswith('integration: '):
        kind = text[len('integration: '):].strip()
        return kind if kind in NOT_BUILT_NAMES else None
    return None


def name_of(token: str, lang: str) -> str:
    return NOT_BUILT_NAMES[token][lang if lang in ('he', 'ar') else 'en']


def note(kind: str, lang: str) -> str:
    return NOTES[kind][lang if lang in ('he', 'ar') else 'en']


# A reply the model repeated word for word AFTER the summary was shown (nothing is left to close): never the same text twice. The platform points at
# the button in other words, a few ways in turn, and keeps the model's own reply only when every way was used (bounded, and logged by the caller).
POINT_AT_BUTTON = {
    'he': ('אם הסיכום נכון, הכפתור שמתחתיו מאשר אותו. ואם משהו צריך להשתנות, כתבו לי מה.',
           'הסיכום למעלה מעודכן. כתבו לי מה לשנות, או לחצו על הכפתור כשהכול נכון.',
           'אפשר להמשיך לשנות בשיחה כל דבר בסיכום, וכשהוא מוכן לחצו על הכפתור.'),
    'en': ('If the summary is right, the button under it approves it. If something should change, tell me what.',
           'The summary above is up to date. Tell me what to change, or press the button when it is right.',
           'You can keep changing anything in the summary in the chat, and press the button when it is ready.'),
    'ar': ('إذا كان الملخص صحيحاً، فالزر تحته يوافق عليه. وإذا كان شيء يحتاج إلى تغيير، اكتبوا لي ما هو.',
           'الملخص أعلاه محدّث. اكتبوا لي ما تريدون تغييره، أو اضغطوا على الزر عندما يكون صحيحاً.',
           'يمكنكم متابعة تغيير أي شيء في الملخص في المحادثة، وعندما يصبح جاهزاً اضغطوا على الزر.')}


def point_at_button(lang: str, used: set) -> str | None:
    """The first way of pointing at the button that no earlier reply of the conversation used, or None when all were."""
    for text in POINT_AT_BUTTON[lang if lang in ('he', 'ar') else 'en']:
        if normal(text) not in used:
            return text
    return None


# What the customer's own words EXCLUDE ("אין התחברות", "בלי תשלומים", "אין איסוף מידע אישי"): the deterministic negation reader (free_conversation.excluded_topics)
# decides, never the model. The decision is the customer's quote, shown in the summary as "from your request", and it is never asked.
EXCLUDED_NAMES = {'login': 'התחברות', 'payment': 'תשלומים', 'personal': 'איסוף פרטים אישיים'}
_PIECE = re.compile(r'[;\n]+|(?<=[.!?])\s+|\s[-\u2013\u2014]\s')


_UNCLEAN = re.compile(r'(?<![\w\u0590-\u05ff])(?:אבל|אלא|רק|יש|גם|חוץ|בעיה|ש?יהיה|ש?תהיה|ש?יהיו|אסור|צריכ\S*|חייב\S*|עדיין|יעבוד|ישן|הישן|אומר|but|except|only|also|must|need\S*|still)(?![\w\u0590-\u05ff])|(?<![\w\u0590-\u05ff])מה\s+זה(?![\w\u0590-\u05ff])|[?\u061f]', re.I)
_DOUBLE_NEG = re.compile(r'(?<![\w\u0590-\u05ff])(?:לא|אל)\s+(?:\S+\s+)?(?:בלי|אין|ללא)(?![\w\u0590-\u05ff])|(?<![\w\u0590-\u05ff])(?:בלי|ללא)\s+(?:\S+\s+)?לא(?![\w\u0590-\u05ff])')
_POS_PERSONAL = re.compile(r'(?<![\w\u0590-\u05ff])(?:שם|טלפון|מייל|אימייל)\s*(?:,\s*|ו[\u05be-]?)(?:שם|טלפון|מייל|אימייל|הודעה)', re.I)
_TOPIC_KEY = {'login': 'login', 'payment': 'payment', 'personal': 'personal'}


def clean_negation(piece: str) -> bool:
    """A piece that is ONE plain negation: no "but / except / only / there is / also", no question mark, no double negation."""
    return not (_UNCLEAN.search(piece) or _DOUBLE_NEG.search(piece))


def exclusion_quotes(said: str) -> dict:
    """{topic: the customer's own piece of text that excludes it} for login, payment and personal data, read from the customer's text in the order it
    was written. Only a clean negative sentence counts; a LATER piece that says the opposite ("בעצם אני צריך התחברות", "יש טופס הרשמה עם שם
    וטלפון") takes the exclusion back, as the later request wins everywhere else. The quote is only for "do not ask" and for a declared default shown
    as "from your request": it decides nothing the customer's button decides."""
    out: dict = {}
    for piece in _PIECE.split(said or ''):
        piece = ' '.join(piece.split()).lstrip('-\u2013\u2022* ')
        if not piece:
            continue
        excluded = set(FC.excluded_topics(piece))
        if _NO_COLLECT.search(piece):
            excluded.add('personal')
        clean = clean_negation(piece)
        mentioned = set(FC.sensitive_topics(piece))
        if _POS_PERSONAL.search(piece):
            mentioned.add('personal')
        for topic, key in (('login', 'login'), ('payment', 'payment'), ('personal', 'personal')):
            if topic in excluded and clean:
                out[topic] = piece[:160]
            elif key in mentioned or topic in excluded:
                out.pop(topic, None)           # said the other way (or not cleanly): the exclusion is not the customer's any more
    return out


_NO_COLLECT = re.compile(r'(?<![\w\u0590-\u05ff])(?:אין|בלי|ללא|לא)\s+(?:\S+\s+){0,2}?(?:ש?מאסף|ש?אוסף|ש?שומר|שמירת|איסוף)\s+(?:פרטים|מידע|נתונים)')


def lowest_open(messages) -> int | None:
    """The fewest open items any earlier led reply left (None before the first): a list that only moves up and down is no progress, only a new low is."""
    seen = [rec['open'] for rec in stored(messages) if isinstance(rec.get('open'), int)]
    return min(seen) if seen else None


# S-2/S-3/S-5: what the platform itself says (a few plain lines, never a question except the one change question)
CAP_SAID = {'he': 'הגענו לתקרת העלות של השיחה הזאת, ולכן אני סוגר כאן ומציג את מה שסיכמנו. אפשר עדיין לאשר, או לפתוח שיחה חדשה.',
            'en': 'We reached the cost limit of this conversation, so I stop here and show what we agreed. You can still approve, or start a new conversation.',
            'ar': 'وصلنا إلى حد تكلفة هذه المحادثة، لذلك أتوقف هنا وأعرض ما اتفقنا عليه. ما زال بإمكانكم الموافقة، أو بدء محادثة جديدة.'}
CAP_NO_SUMMARY = {'he': 'הגענו לתקרת העלות של השיחה הזאת, ועדיין אין מספיק כדי לסכם. אפשר לפתוח שיחה חדשה ולתאר שוב בקצרה.',
                  'en': 'We reached the cost limit of this conversation and there is not enough yet to summarise. You can start a new conversation and describe it again briefly.',
                  'ar': 'وصلنا إلى حد تكلفة هذه المحادثة وليس هناك ما يكفي للتلخيص بعد. يمكنكم بدء محادثة جديدة ووصفه مرة أخرى باختصار.'}
ASK_WHICH_CHANGE = {'he': 'איזה שינוי לבצע? כתבו אותו במשפט אחד, והסיכום יתעדכן. הכפתור הקודם כבר לא תקף לשינוי הזה.',
                    'en': 'Which change should I make? Write it in one sentence and the summary will be updated. The previous button no longer covers this change.',
                    'ar': 'ما التغيير الذي يجب إجراؤه؟ اكتبوه في جملة واحدة وسيتم تحديث الملخص. الزر السابق لم يعد يغطي هذا التغيير.'}
PLATFORM_WORD = {'he': 'בואו נמשיך: ספרו לי במילים שלכם מה תרצו לשנות או להוסיף בבקשה.',
                 'en': 'Let us go on: tell me in your own words what you would like to change or add.',
                 'ar': 'لنتابع: أخبروني بكلماتكم ما الذي تريدون تغييره أو إضافته.'}
_CHANGE_VERB = re.compile(r'(?<![\w\u0590-\u05ff])(?:תשנ\S*|שנ[הו]\S*|תוסיפ\S*|תוסיף|הוסיפ\S*|הוסיף|תוריד\S*|הורידו|תחליפ\S*|תחליף|החליפ\S*|תעדכ\S*|עדכנ\S*|במקום|תמחק\S*|מחקו|בלי|רוצה\s+ש|אפשר\s+ש)(?![\w\u0590-\u05ff])|\b(?:change|add|remove|replace|instead|update|delete|rename)\b', re.I)
_RENAME = re.compile(r'שם\s+(?:ה)?(?:עסק|אתר|מסעדה|חנות|משחק)?\s*ל[-\u05be]?\s*["\u201c\u05f4\']?([^"\u201d\u05f4\'\n.:]{2,40})["\u201d\u05f4\']?')


def new_name(quote: str) -> str | None:
    """"תשנה את השם ל"הזית הירוק"" -> the new business name, or None."""
    m = _RENAME.search(quote or '')
    return ' '.join(m.group(1).split()) if m else None


def looks_like_a_change(message: str) -> bool:
    return bool(_CHANGE_VERB.search(message or ''))


def say(table: dict, lang: str) -> str:
    return table[lang if lang in ('he', 'ar') else 'en']


# review of #788, B-1: a sensitive item the customer's own words proposed (and the question was never answered) is settled WITH their words, and the
# summary says the value chosen
PROPOSED_SAID = {
    ('personal_data', 'yes'): {'he': 'האתר יאסוף פרטים אישיים (כפי שכתבתם: "{quote}"), ואם זה לא נכון אפשר לתקן בשיחה.',
                               'en': 'The site will collect personal details (as you wrote: "{quote}"); if that is not right, tell me in the chat.'},
    ('personal_data', 'no'): {'he': 'לא נאסוף פרטים אישיים (כפי שכתבתם: "{quote}").', 'en': 'No personal details will be collected (as you wrote: "{quote}").'},
    ('access_scope', 'no_personal'): {'he': 'הגישה פתוחה ולא נאסוף פרטים אישיים (כפי שכתבתם: "{quote}").',
                                      'en': 'Access is open and no personal details are collected (as you wrote: "{quote}").'},
}


def proposed_said(field: str, value: str, quote: str) -> dict:
    texts = PROPOSED_SAID.get((field, value)) or {'he': 'נקבע לפי דבריכם: "{quote}".', 'en': 'Set from your words: "{quote}".'}
    return {lang: text.format(quote=quote.replace('"', "'")) for lang, text in texts.items()}


def collect_quote(said: str):
    """The customer's own words that say the site COLLECTS personal details ("טופס הרשמה עם שם וטלפון"), the last one if a later piece did not take it
    back, else None. The pieces are cut at "but / except / a comma" so that "אין טופס שמאסף פרטים, אבל יש טופס הרשמה עם שם וטלפון" is read as a
    negation FOLLOWED BY a statement (round 5, B-1): a positive piece is one with the names of details and no negator of its own."""
    found = None
    for piece in _PIECE.split(said or ''):
        for sub in re.split(r'\s*(?:,|(?<![\w\u0590-\u05ff])(?:אבל|אלא|but)(?![\w\u0590-\u05ff]))\s*', piece or ''):
            sub = ' '.join(sub.split()).lstrip('-\u2013\u2022* ')
            if not sub:
                continue
            if _NO_COLLECT.search(sub):
                found = None
            elif _POS_PERSONAL.search(sub) and not _SUB_NEG.search(sub):
                found = sub[:160]
    return found


_SUB_NEG = re.compile(r'(?<![\w\u0590-\u05ff])(?:אין|בלי|ללא|לא|אל)(?![\w\u0590-\u05ff])')


# the value a declared default CHOSE, said next to the line that says it was not decided (review of #788 nit: the sign-in line did not name the value)
CHOSEN = {
    ('login', 'none'): {'he': 'הערך שנבחר: בלי התחברות.', 'en': 'The value chosen: no sign-in.'},
    ('personal_data', 'no'): {'he': 'הערך שנבחר: לא נאסוף פרטים אישיים.', 'en': 'The value chosen: no personal details are collected.'},
    ('personal_data', 'yes'): {'he': 'הערך שנבחר: נאסוף פרטים אישיים.', 'en': 'The value chosen: personal details are collected.'},
    ('access_scope', 'no_personal'): {'he': 'הערך שנבחר: גישה פתוחה, בלי פרטים אישיים.', 'en': 'The value chosen: open access, no personal details.'},
}


def chosen_said(field: str, value, lang: str):
    said = CHOSEN.get((field, value))
    return said['he' if lang == 'he' else 'en'] if said else None


# round 6: the access default as the CARD of the led conversation says it (the same default as main's L.ACCESS_DEFAULT, in the customer's words: no platform word)
ACCESS_SAID = {
    'he': 'ברירת מחדל שקבענו: מה שהמבקרים ממלאים בטופס נשמר אצלנו, והאתר הציבורי לא מציג את רשימת המלאים אותו (ואם יש מקומות, מוצג רק מספר המקומות '
          'הפנויים). הערך שנבחר: בלי רשימה גלויה באתר. אפשר לבחור אחרת בשיחה.',
    # the build prompt (discovery.py, "Access (declared default ...)") cuts the length of "declared default: " from this text: the same prefix as main's
    'en': 'declared default: what visitors fill in the form is kept with us, and the public site never shows the list of who filled it in (where there are '
          'places, only the number of free places). The value chosen: no visible list on the site. You can choose otherwise in the chat'}


def access_said(quote: str = '') -> dict:
    """The access default as the card says it; with the customer's own words when they answered the question in a way no option reads (round 8)."""
    if not quote:
        return dict(ACCESS_SAID)
    q = ' '.join(str(quote).split())[:160].replace('"', "'")
    he = ACCESS_SAID['he'].split(': ', 1)[1]
    en = ACCESS_SAID['en'].split(': ', 1)[1]
    return {'he': f'כתבתם: «{q}», ולכן נבחרה ברירת מחדל: {he}',
            'en': f'declared default: you wrote: "{q}", so a default was chosen: {en}'}


# round 9: what a typed access / personal-data answer chose is a note of the CARD the customer approves, said as what it means for the site (no platform word)
ACCESS_CHOSEN = {
    'internal_link': {'he': 'בחרתם: האתר הוא כלי פנימי, רק אתם מקבלים את הקישור. הערך שנבחר: אין עמודים ציבוריים באתר, גם אם ביקשתם אתר פתוח לציבור.',
                      'en': 'You chose: an internal tool, only you get the link. The value chosen: there are no public pages, even if you asked for a site open to the public.'},
    'no_personal': {'he': 'בחרתם: לא לשמור פרטים אישיים. הערך שנבחר: הפרטים (למשל שם וטלפון) לא יישמרו, גם אם הבקשה כללה טופס הרשמה.',
                    'en': 'You chose: do not keep personal details. The value chosen: the details (for example name and phone) are not kept, even if the request included a sign-up form.'}}
PERSONAL_NO_CHOSEN = ACCESS_CHOSEN['no_personal']
LOGIN_NONE_SAID = {'he': 'בלי התחברות: האתר ייבנה בלי כניסה עם סיסמה.', 'en': 'No sign-in: the site is built without a password sign-in.'}


def chosen_note(field: str, value, lang: str):
    said = {('access_scope', 'internal_link'): ACCESS_CHOSEN['internal_link'], ('access_scope', 'no_personal'): ACCESS_CHOSEN['no_personal'],
            ('personal_data', 'no'): PERSONAL_NO_CHOSEN}.get((field, value))
    return said['he' if lang == 'he' else 'en'] if said else None


# 2026-12-17 (production, the owner's first led turns): the model's JSON was cut at its output allowance, and the owner, "תמיד המודל צריך להיות פעיל".
# The model is asked again, silently (supervisor._led_retry); only when every attempt failed the customer hears ONE true sentence: no ready-made answer,
# no summary built from rules in its place, no "the provider is busy", no mode label.
NO_ANSWER = {'he': ('המודל לא ענה הפעם. שלחו שוב את ההודעה.',
                    'גם הפעם המודל לא ענה. אפשר לשלוח את ההודעה שוב.',
                    'שוב לא הגיעה תשובה מהמודל. נסו לשלוח את ההודעה עוד פעם.'),
             'en': ('The model did not answer this time. Please send your message again.',
                    'The model did not answer this time either. You can send your message again.',
                    'Again no answer came from the model. Please try sending your message once more.'),
             'ar': ('لم يردّ النموذج هذه المرة. أرسلوا رسالتكم مرة أخرى.',
                    'لم يردّ النموذج هذه المرة أيضاً. يمكنكم إرسال رسالتكم مجدداً.',
                    'لم تصل إجابة من النموذج مرة أخرى. جرّبوا إرسال رسالتكم مرة أخرى.')}


def no_answer(lang: str, messages) -> str:
    """The one sentence of a final failure: the first wording not said yet in this conversation; when all were said, the first wording that is not the
    LAST reply (so a failure never repeats the reply before it, however many fail in a row; never numbered). Review of 8c2f930c, S-1: the old rule
    came back to the first wording, `_not_repeated` then replaced it with "no change was recognised", which is false."""
    table = NO_ANSWER[lang if lang in ('he', 'ar') else 'en']
    used = previous_replies(messages)
    unused = [text for text in table if normal(text) not in used]
    if unused:
        return unused[0]
    last = next((normal(str(m.get('content') or '')) for m in reversed(list(messages)) if m.get('role') == 'assistant'), '')
    return next((text for text in table if normal(text) != last), table[0])
