"""Conversation Supervisor (Unified Conversation OS §1-2, §4).

One persistent conversation per project. Each customer message is routed by
a DETERMINISTIC intent classifier (no model cost for routing) to existing
services:

  requirements    -> intake interpreter + confidence policy -> new brief revision
  answer          -> a quick-reply to an open question (same validated path as discovery)
  missing         -> open material questions / contradictions from the brief
  recommend       -> the recommended defaults and the provisional plan
  cost            -> credits + the plan's authorized model budget (no invented prices)
  feasibility     -> "can we add payments (later)?" -> feasibility gate on that capability
  approve         -> the approval ACTION (the customer still clicks; never auto-builds)
  status          -> durable build/agent task records
  modify          -> an existing version exists: offers the modification pipeline (customer confirms)

After any brief change the Chief Architect re-plans (deterministic, $0) and the
plan is stored as PROPOSED for that brief fingerprint. Nothing paid starts here.
A model is used only for interpretation, only when OMNI_INTAKE_MODEL=1, only
within the per-project conversation budget, and only through the routed
gateway's `conversation` task class (cheap models allowed; never for
architecture). Chat history is not the source of truth: the brief, plans,
builds and versions are.
"""
from __future__ import annotations

import contextvars
import functools
import json
import logging
import os
import re
import uuid
from types import SimpleNamespace
from dataclasses import dataclass, field, replace
from decimal import Decimal

from .. import discovery as d
from ..intake import agent as intake_agent
from ..intake import approval_flow as AF      # the buttons' names, said in the texts below exactly as the buttons carry them
from ..intake import contract as C
from ..intake import lead as L                 # V2 WIP-0: the OMNI_INTAKE_LEAD flag and the meter
from ..intake import free_conversation as FC   # the free-conversation agent: the OMNI_INTAKE_CONVERSATION flag
from ..intake import keep_none as KN            # "do not keep personal details", asked about the change itself
from ..intake import model_led as ML                # the model-led conversation (owner_led): bounds and guards, pure
LEAD_READ_LIMIT = 500                           # the meter's read; a conversation that fills it is recorded `partial`
from ..intake.families import ROLLOUT_GATED
from ..intake import media_reading as MR    # warehouse 128: a file's reading is a draft the customer approves first
from ..intake.interpreter import MAX_MESSAGE_CHARS, DeterministicInterpreter, interpreter_from_env
from . import arabic as AR_
from . import language as LANG


class _AtLimit(DeterministicInterpreter):
    """The pre-check refused the paid call because a conversation limit is reached: the free interpreter answers, and
    the limit is carried as a typed outcome (owner 2026-11-18), never as the "provider is busy" text."""

    def __init__(self, kind: str, reason: str, source: str = 'precheck'):
        self.kind, self.reason, self.source = kind, reason, source

    def interpret(self, message, brief=None):
        out = super().interpret(message, brief)
        out.limit = {'kind': self.kind, 'source': self.source}
        out.dropped.append(f'model not used: {self.reason}')
        return out
from ..planning import feasibility as F
from ..planning import feasibility_words as FW   # warehouse 132: a finding is said in the customer's words, with its next action
from ..planning.architect import ChiefArchitect

# The account of the turn being answered (turn / approve_spec set it). The planner and the feasibility check answer
# "is this family buildable" PER ACCOUNT -- the output rollout (feature_flags.output_rollout) is per account, and the plan
# must say what A0 and build admission say, never a constant.
_TURN_ACCOUNT: contextvars.ContextVar = contextvars.ContextVar('conversation_turn_account', default=None)
# the sensitive value free text only PROPOSED in this turn: (field, value) -- _turn replaces the reply with its confirmation
_OWN_CLAIMED: contextvars.ContextVar = contextvars.ContextVar('conversation_turn_own_pictures', default=frozenset())
_PROPOSAL: contextvars.ContextVar = contextvars.ContextVar('conversation_turn_proposal', default=None)
# the part ids of the one question this turn asks ("להוריד את ... ולבנות בלעדיהם?"): stored on the assistant message, so that a yes to it
# releases exactly those parts and nothing is guessed from the text of the previous message
_OFFER: contextvars.ContextVar = contextvars.ContextVar('conversation_turn_release_offer', default=None)
# the block message this turn wrote, (part ids it may release, the sentence); the parts this turn's removal took
_BLOCK: contextvars.ContextVar = contextvars.ContextVar('conversation_turn_block_said', default=None)
_GONE: contextvars.ContextVar = contextvars.ContextVar('conversation_turn_gone', default=None)


def _platform_truth(account_id) -> dict:
    """What this platform builds for this account today and what it does not yet: the output registry's own answer
    (output_profile.route), given to the model as data so it never offers what cannot be built."""
    from ..intake.families import FAMILIES
    from ..output_profile import route
    now = [f for f in FAMILIES if route(f, account_id).supported]
    return {'builds_now': now, 'not_yet': [f for f in FAMILIES if f not in now]}


def _for_account(fn):
    @functools.wraps(fn)
    def run(self, *args, **kw):
        token = _TURN_ACCOUNT.set(kw.get('account_id'))
        try:
            return fn(self, *args, **kw)
        finally:
            _TURN_ACCOUNT.reset(token)
    return run

def _in_lead_scope(fn):
    """V2 WIP-1 (review of #762, F3): gate 1 (`turn`) and gate 2 (`approve_spec`) must read the same exclusion list. The
    scope is the owner's, with the flag on (lead.enter); outside it, main's list."""
    @functools.wraps(fn)
    def run(self, *args, **kw):
        FC.mode()                                       # a bad value raises here too, before anything is stored
        fc_scope = FC.enter(kw.get('account_id'))       # the free-conversation agent's scope: gate 1 and gate 2 read the same way
        led_scope = FC.enter_led(kw.get('account_id'))  # owner_led: the model leads (the same scope, one more switch)
        scope = L.enter(kw.get('account_id'))
        if FC.scoped():
            L.also_scoped()
        try:
            return fn(self, *args, **kw)
        finally:
            L.leave(scope)
            FC.leave_led(led_scope)
            FC.leave(fc_scope)
    return run


# #330 (Michael 2026-11-12 19:45) set a limit on how often the customer-only question was written out; since
# Michael 2026-11-13 it is never written out (the card asks), so there is no count to keep.
# Michael 2026-11-13 (#339 condition): a limit on how often the SAME card (question + buttons) is shown unanswered.
# After CARD_LIMIT shows: a privacy-safe default where one exists (nothing personal is stored), otherwise a block --
# the card stops repeating, the turn says what is missing, with a direct link to the "Requirements" tab.
CARD_LIMIT = 3
LIST_MAX = 5          # the owner, 2026-11-30: one numbered message, never a form -- at most this many things at once
SAFE_DEFAULT = {'personal_data': 'no', 'access_scope': 'no_personal'}
SAFE_CONFIDENCE = d.SAFE_DEFAULT_CONFIDENCE
INTENTS = ('requirements', 'answer', 'missing', 'recommend', 'cost', 'feasibility', 'approve', 'status', 'modify')
_RX = {
    'status': r'(מה המצב|איפה (זה )?עומד|מה קורה עם הבנייה|סטטוס|how is it going|\bstatus\b|progress|is it done)',
    'cost': r'(כמה (זה )?(יעלה|עולה)|מה המחיר|עלות|קרדיטים|how much|what will it cost|price|cost)',
    'missing': r'(מה חסר|מה עוד צריך|מה אתה צריך ממני|what\'?s missing|what is missing|what do you need)',
    'recommend': r'(מה אתה ממליץ|מה מומלץ|תמליץ|what do you recommend|any recommendation|what would you suggest)',
    'feasibility': r'(אפשר להוסיף|האם אפשר|אפשר גם|תוכלו להוסיף|can (we|you) add|is it possible|could it also|later\?)',
    'approve': r'(תתחיל(ו)? לבנות|תבנה את זה|אפשר להתחיל|מאשר(ת)? (את )?(הבנייה|התוכנית)|go ahead|start (the )?build|build it now|let\'?s build)',
}
_MODIFY_RX = r'(תשנה|תשנו|שנה את|תוסיף|תוסיפו|להוסיף|תוריד|תמחק|הזז|change|add|remove|make the|move the|rename|fix)'
_FEAS_KEYS = (('payments', r'(תשלו[םמ]|סליקה|payment|stripe|checkout)'), ('sign-in', r'(התחברות|לוגין|login|sign ?in)'),
              ('email', r'(מייל|email)'), ('sms', r'(sms|וואטסאפ|whatsapp)'), ('mobile app', r'(אפליקציה|app store|android|ios)'),
              ('publishing', r'(לפרסם|דומיין|כתובת קבועה|publish|domain)'), ('images', r'(תמונות|image|לוגו)'))


# A bare "start" once a brief exists ("תתחיל", "בוא נתחיל", "go") asks for the approval screen. The first message
# of a project ("תבנה לי ...") stays a requirements message because it only matches with a brief and as a full match.
_START_BARE = (r'(?:יאללה\s+)?(?:בוא(?:ו)?\s+)?(?:נתחיל|תתחיל(?:ו)?|תתחילי|תבנה|תבנו|תבני|להתחיל|התחל)'
               r'(?:\s+לבנות)?(?:\s+(?:עכשיו|כבר|בבקשה))*|(?:ok\s+)?(?:go|start|let\'?s start)(?:\s+(?:now|please))*')


QUESTION_MAX_CHARS = 200


def _is_short_question(text: str) -> bool:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    return len(lines) <= 2 and len(text) <= QUESTION_MAX_CHARS


def classify_intent(message: str, *, has_version: bool, has_brief: bool) -> str:
    t = (message or '').strip().lower()
    if has_brief and re.fullmatch(_START_BARE, t.strip(' .!?,'), re.I):
        return 'approve'
    # Production 2026-11-19 (the owner's law-firm brief, project prj_4tizfrqJkgO-Eg): a 14-line request whose FAQ line
    # said "כמה עולה ייעוץ ראשון (250 ₪)" was taken for a cost question; the model was never asked and the customer
    # read "no new details". A question intent is a short question, not a phrase inside a request: a message of
    # several lines or longer than QUESTION_MAX_CHARS is a request (a modification once a version exists).
    if not _is_short_question(t):
        return 'modify' if has_version and re.search(_MODIFY_RX, t, re.I) else 'requirements'
    for intent in ('status', 'approve', 'cost', 'missing', 'recommend', 'feasibility'):
        if re.search(_RX[intent], t, re.I):
            return intent
    if has_version and re.search(_MODIFY_RX, t, re.I):
        return 'modify'
    return 'requirements'


# Content the customer adds after the brief is complete (prices, copy, links, logo text). It is recorded, verbatim,
# in the brief's "content" field as a new revision; the new fingerprint invalidates any earlier approval.
_CONTENT_RX = re.compile(r'(₪|\bnis\b|\bils\b|\$|\d{2,}\s*(ש"ח|שקל|₪)|מחיר|מחירון|מחירים|טקסט|תוכן|קישור|לינק|וואטסאפ|ווטסאפ|whatsapp|wa\.me|'
               r'לוגו|logo|price|prices|copy|link)', re.I)


def _record_content(brief, message: str):
    text = ' '.join((message or '').split())[:1500]
    cur = brief.fields.get('content')
    if cur and cur.get('source') in ('answer', 'message') and text not in str(cur.get('value')):
        text = (str(cur['value']) + ' | ' + text)[:2000]
    return d.answer(brief, {'content': text})


_PICTURE_NOTES = {
    'he': {'items': 'תמונה לכל פריט: {v}.', 'subject': 'מה רואים בתמונה: {v}.',
           'items_default': 'לא קיבלנו רשימת פריטים, ולכן לא תיווצר תמונה לכל פריט. הפריטים יוצגו כטקסט.',
           'subject_default': 'לא קיבלנו תיאור לתמונה, ולכן היא לא תיווצר.',
           'items_again': 'לא הצלחתי לקרוא מההודעה רשימת פריטים. אם גם הפעם לא תהיה רשימה, נבנה בלי תמונה לכל פריט '
                          'והפריטים יוצגו כטקסט.',
           'subject_again': 'לא הצלחתי לקרוא מההודעה מה רואים בתמונה. אם גם הפעם לא יהיה תיאור, נבנה בלי התמונה הזאת.',
           'own': 'התמונות שהעליתם ({n}) יוצגו ליד הפריטים הראשונים: {covered}.', 'own_none': 'התמונות שהעליתם ({n}) יוצגו ליד הפריטים.',
           'gen': 'תמונה תיווצר עבור: {generated}.', 'gen_none': 'לא תיווצר תמונה לפריטים.'},
    'ar': {'items': 'صورة لكل عنصر: {v}.', 'subject': 'ما يظهر في الصورة: {v}.',
           'items_default': 'لم نتلقَّ قائمة العناصر، لذلك لن تُنشأ صورة لكل عنصر. ستُعرض العناصر كنص.',
           'subject_default': 'لم نتلقَّ وصفًا للصورة، لذلك لن تُنشأ.',
           'items_again': 'لم أتمكن من قراءة قائمة عناصر من الرسالة. إذا لم تصل قائمة هذه المرة أيضًا، سنبني دون صورة لكل '
                          'عنصر وستُعرض العناصر كنص.',
           'subject_again': 'لم أتمكن من قراءة ما يظهر في الصورة من الرسالة. إذا لم يصل وصف هذه المرة أيضًا، سنبني دون '
                            'هذه الصورة.',
           'own': 'صوركم ({n}) ستُعرض بجانب العناصر الأولى: {covered}.', 'own_none': 'صوركم ({n}) ستُعرض بجانب العناصر.',
           'gen': 'ستُنشأ صورة لـ: {generated}.', 'gen_none': 'لن تُنشأ صورة للعناصر.'},
    'en': {'items': 'A picture of each item: {v}.', 'subject': 'The picture shows: {v}.',
           'items_default': 'No list of items was given, so no picture is made per item. The items are shown as text.',
           'subject_default': 'No description of the picture was given, so it is left out.',
           'items_again': 'I could not read a list of items in that message. If there is no list this time either, the '
                          'site is built without a picture per item, and the items are shown as text.',
           'subject_again': 'I could not read what the picture shows in that message. If there is no description this '
                            'time either, it is built without that picture.',
           'own': 'Your {n} photo(s) go next to the first items: {covered}.', 'own_none': 'Your {n} photo(s) go next to the items.',
           'gen': 'A picture is made for: {generated}.', 'gen_none': 'No picture is made for the items.'},
}


_ASK_ONE_AR = 'سؤال واحد قبل أن نتابع:'


_GAME_STORAGE_NOTE = {
    'he': 'שמירה של עונה או של התקדמות, על המכשיר, בחשבון, באינטרנט או בין מכשירים, עדיין לא נבנתה, ולכן המשחק ייבנה בלעדיה. המשחק שומר רק את שיא הניקוד, על המכשיר של השחקן.',
    'en': 'Saving a season or progress, on the device, in an account, online or across devices, is not built yet, so the game is built without it. It keeps only the best score, on the player\'s own device.',
    'ar': 'حفظ الموسم أو التقدّم، على الجهاز أو في حساب أو عبر الإنترنت أو بين الأجهزة، لم يُبنَ بعد، لذلك ستُبنى اللعبة بدونه. تحفظ اللعبة أعلى نتيجة فقط، على جهاز اللاعب.',
}
# what asks for more than a best score without saying "save": a shared table, a profile, play against others online
_GAME_ONLINE = re.compile(r'אונליין|באינטרנט|ברשת|טבלת\s+שיאים|פרופיל|התחברות|\bonline\b|\bleaderboard\b|\bprofile\b|عبر\s+الإنترنت', re.I)
# play against other people: the kit builds one player per page (the capability planner knows `game.multiplayer` and the plan still passes admission: said, not asked)
_GAME_MULTI = re.compile(r'מרובה\s+משתתפים|מרובי\s+(?:משתתפים|שחקנים)|שחקנים\s+מרובים|רב[- ]?משתתפים|רב[- ]?משתתפי|בזמן\s+אמת|נגד\s+חברים|\bmulti[- ]?player\b|\breal[- ]?time\b|\bagainst\s+friends\b|متعدد\s+اللاعبين|مع\s+الأصدقاء', re.I)
_GAME_MULTI_NOTE = {
    'he': 'משחק מול שחקנים אחרים, באינטרנט או בזמן אמת, עדיין אי אפשר לבנות, ולכן המשחק ייבנה לשחקן אחד בכל מכשיר.',
    'en': 'Playing against other people, online or in real time, is not available yet, so the game is built for one player on each device.',
    'ar': 'اللعب ضد لاعبين آخرين عبر الإنترنت أو في الوقت الفعلي غير متاح بعد، لذلك ستُبنى اللعبة للاعب واحد على كل جهاز.',
}


# The owner's game "שליח הכוכבים" (2026-12-20): "השיא נשמר בטלפון גם אחרי שסוגרים" asked for the ONE thing the kit saves (the best score, on the
# device), yet its "נשמר" was read as a storing cue and the summary said saving a season or progress "is not built". A sentence that saves only the
# best score is no such request; one that also names progress, a season or a level still is.
_BEST_SCORE = re.compile(r'(?<![א-ת])[הבול]?שיא(?:\s+(?:ה)?אישי)?(?![א-ת])|\bhigh[\s-]?score|\bbest\s+score|أعلى\s+نتيجة', re.I)
# Second review of #840: no list of devices or items (an iPad, a tablet, friends, skins are all "more"). A sentence saves ONLY the best score when,
# after its best score, its saving verb, "on the phone / on the device" and "even after closing" are taken out, no word of its own is left.
_BEST_ONLY_PARTS = re.compile(
    r'(?<![א-ת\w])(?:'
    r'[הבול]?שיא(?:\s+(?:ה)?אישי)?|high[\s-]?score|best\s+score|personal\s+best|record|أعلى\s+نتيجة|'      # the best score
    r'נשמר|נשמרת|נשמרים|יישמר|ישמר|תישמר|נשמור|שומר|שומרת|שומרים|לשמור|נשאר|נשארת|is|are|gets?|stays?|saved|kept|stored|remembered|'
    r'(?:ב|על\s+ה)?(?:טלפון|מכשיר|נייד)(?:\s+(?:שלי|שלו|שלך|של\s+השחקן))?|on\s+(?:the|this|my|your)\s+(?:phone|device)|locally|'
    r'גם|אחרי|ש?סוגרים|סגירה|את|של|ו|even|after|closing|you|close|it|the|game|app|המשחק|האפליקציה|and|بعد|على|الجهاز|يحفظ|تُحفظ'
    r')(?![א-ת\w])', re.I)
_STORAGE_SENTENCE = re.compile(r'[^.!?\n•]+')


def _beyond_best_score(text: str) -> str:
    """`text` without its sentences that save only the best score on the device (which the kit does save: nothing to say about it). Any other
    word left in such a sentence -- a cloud, an account, an iPad, friends, coins, skins -- keeps it, and the storage note is said."""
    def best_only(sentence: str) -> bool:
        return bool(_BEST_SCORE.search(sentence)) and not re.search(r'[א-ت\w]{2,}', _BEST_ONLY_PARTS.sub(' ', sentence).replace('-', ' '))
    return ' '.join(x for x in _STORAGE_SENTENCE.findall(text or '') if not best_only(x))


def _game_storage_note(brief, lang: str) -> list[str]:
    """Review of #783 (B-1, S-3, round 2 S-1): a game's persistence is the platform's fact (one page; the kit keeps ONE best-score key on the device,
    game_free/studio.js; one player per page). A request for a saved season or progress, a shared table, a profile or play online, said with or
    without a word of saving, is said in the spec the customer approves as NOT built -- never asked as a question no answer can change, never passed
    over in silence. What the customer excluded ("אין שחקנים מרובים באינטרנט") is not a request."""
    if not d.is_game(brief):
        return []
    from ..persistence import strong_cues
    from ..intake.contract import strip_negated
    text = d.customer_text(brief)
    kept = strip_negated(text) or ''
    out = []
    if strong_cues(_beyond_best_score(text)) or _GAME_ONLINE.search(kept):
        out.append(_GAME_STORAGE_NOTE[lang if lang in _GAME_STORAGE_NOTE else 'en'])
    if _GAME_MULTI.search(kept):
        out.append(_GAME_MULTI_NOTE[lang if lang in _GAME_MULTI_NOTE else 'en'])
    return out


# The owner, 2026-12-20 ("כרגע המשחק... לא מתעסק בתלת מימד"): a game is built in 2D for now. When the customer's words ask for 3D (a 3D token not
# negated and not said as a look, or first-person play: intake.families.asks_for_3d_game), the summary they approve says it in one line, and the
# build goes on in 2D: never a refusal and never a "cannot be built" line.
_GAME_3D_NOTE = {
    'he': 'כרגע אנחנו בונים משחקים דו־ממדיים; המשחק ייבנה בדו־ממד.',
    'en': 'For now we build 2D games; this game is built in 2D.',
    'ar': 'نبني حاليًا ألعابًا ثنائية الأبعاد؛ ستُبنى هذه اللعبة بالأبعاد الثنائية.',
}


def _game_3d_note(brief, lang: str) -> list[str]:
    if not d.is_game(brief):
        return []
    from ..intake.families import asks_for_3d_game
    return [_GAME_3D_NOTE[lang if lang in _GAME_3D_NOTE else 'en']] if asks_for_3d_game(d.customer_text(brief)) else []


def _picture_notes(brief, lang: str) -> list[str]:
    """S1: what the customer answered to a picture question, or the stated default after two questions -- said in the
    summary they approve (never a silent fallback)."""
    words = _PICTURE_NOTES[lang if lang in _PICTURE_NOTES else 'en']
    out = []
    for qid, key in (('image_items', 'items'), ('image_subject', 'subject')):
        entry = (brief.assets.get('pictures') or {}).get(qid) or {}
        if entry.get('answer'):
            out.append(words[key].format(v=entry['answer']))
        elif entry.get('default'):
            out.append(words[key + '_default'])
    # review SF1: the customer's own photos among the items, and which items they stand for -- said, not assumed
    from ..capability_planner import _picture_per_item, item_pictures
    full = (brief.prompt or '') + '\n' + d.requirements_text(brief)
    split = item_pictures(full)
    if split['own'] and _picture_per_item(full):
        out.append(words['own'].format(n=split['own'], covered=', '.join(split['covered'])) if split['covered']
                   else words['own_none'].format(n=split['own']))
        out.append(words['gen'].format(generated=', '.join(split['generated'])) if split['generated']
                   else words['gen_none'])
    return out


_LEAD_LINES = {
    'he': {'from': 'מתוך הבקשה שלכם: {what}. כפי שכתבתם: «{quote}»',
           'from_plain': 'מתוך הבקשה שלכם: {what}',
           'personal_data': 'האתר שומר את מה שהמבקרים ממלאים בטופס',
           'access_scope': 'רק המנהל נכנס לאתר עם סיסמה, והמבקרים רק ממלאים טופס',
           'image_items': 'כל התמונות נוצרות על ידינו, לפי הרשימה: {value}',
           'image_examples': 'התמונות ({value}) הן דוגמאות שניצור, ואתם מחליפים אותן בתמונות אמיתיות בהמשך',
           'no_payments': 'אין באתר: {value}',
           'no_signin': 'אין באתר: {value}',
           'no_accounts': 'אין באתר: {value}',
           'photos': 'התמונות ({value}) נוצרות על ידינו, בלי לבחור תמונה מספרייה',
           'logo': 'לוגו: שם העסק בכתב יפה (לוגו מעוצב אפשר לבקש בהמשך)'},
    'en': {'from': 'From your request: {what}. As you wrote: «{quote}»',
           'from_plain': 'From your request: {what}',
           'personal_data': 'the site keeps what visitors fill in the form',
           'access_scope': 'only the manager signs in with a password; visitors only fill a form',
           'image_items': 'all the pictures are made by us, from the list: {value}',
           'image_examples': 'the pictures ({value}) are examples we make, and you replace them with real pictures later',
           'no_payments': 'not on the site: {value}',
           'no_signin': 'not on the site: {value}',
           'no_accounts': 'not on the site: {value}',
           'photos': 'the pictures ({value}) are made by us, no library photo to pick',
           'logo': 'logo: the business name in a nice font (a designed logo can be requested later)'}}


from ..intake.conversation_agent import SUBJECT_ID as _SUBJECT_ID     # noqa: E402  (the open question's id)


def _plain_question(q, lang: str) -> str:
    """The question in the customer's words (its own text, one line), never its id."""
    try:
        text = ' '.join(str(q.text(lang)).split())
    except Exception:
        text = ''
    return text[:120] if text and re.search(r'[\u0590-\u05FFA-Za-z]', text) else ''


def _chosen_value(brief, qid: str, lang: str):
    """"The value chosen: <label>" for a declared default the table of the led conversation has no sentence for (the label the card itself shows)."""
    held, q = brief.fields.get(qid) or {}, d.BY_ID.get(qid)
    if q is None or held.get('value') in (None, ''):
        return None
    label = d._label(q, held['value'], lang).split(': ', 1)[-1]
    return ('הערך שנבחר: ' if lang == 'he' else 'The value chosen: ') + label + '.'


def _lead_lines(brief, lang: str) -> list[str]:
    """V2 WIP-5 (D1): the lines of the summary that come from the customer's own request, marked as such, and D11's declared
    default. Empty unless the owner's flagged turn recorded them (brief.assets[lead.KEY]); then main's summary is unchanged."""
    entry = brief.assets.get(L.KEY) or {}
    # the free-conversation agent: what a game brief states (what the player does, the levels, the controls, the art style, the
    # sound) is marked as taken from the request, in the customer's own words -- only inside its flagged turn
    game = FC.game_lines(brief, lang) if FC.scoped() and d.is_game(brief) else []
    out = list(game)
    named = [t for t in d._csv(brief, 'led_not_built') if t in ML.NOT_BUILT_NAMES and t not in ML.CAP_KEYS] if FC.led() else []
    if named:         # review of #788, B-2: what is NOT built is a note of the CARD the customer approves, not only a line of the bubble the card replaces
        out.append(ML.NOT_BUILT_LINE[lang if lang in ('he', 'ar') else 'en'].format(names=', '.join(ML.name_of(t, lang) for t in named)))
    if FC.led():          # round 9: a typed answer to the access / personal-data question is said on the card as what it means for the site
        acc, pd, lg = (brief.fields.get(k) or {} for k in ('access_scope', 'personal_data', 'login'))
        chosen = (ML.chosen_note('access_scope', acc.get('value'), lang) if acc.get('source') == 'answer' else None) or \
            (ML.chosen_note('personal_data', pd.get('value'), lang) if pd.get('source') == 'answer' and pd.get('value') == 'no' else None)
        if chosen:
            out.append(chosen)
        if (acc.get('source') == 'answer' or pd.get('source') == 'answer') and lg.get('value') == 'none' and lg.get('confidence') == 'inferred':
            out.append(ML.LOGIN_NONE_SAID['he' if lang == 'he' else 'en'])
    if not entry:
        return out
    words = _LEAD_LINES['he' if lang == 'he' else 'en']
    for field_, rec in (entry.get('fields') or {}).items():
        key = 'image_examples' if field_ == 'image_items' and rec.get('examples') else field_
        if key in words:
            quote = ' '.join(str(rec.get('quote') or '').split())
            # no quote is shown when the customer's own words are not available: never a line the server built, shown as theirs
            what = words[key].format(value=rec.get('value'))
            if rec.get('form_fields'):      # the fields of the form, as the customer wrote them (2026-12-16)
                what += (': ' if lang == 'he' else ': ') + ', '.join(rec['form_fields'])
            out.append(words['from' if quote else 'from_plain'].format(what=what, quote=quote))
    names = entry.get('closed_names') or {}
    for qid, times in (entry.get('closed') or {}).items():
        # the customer sees the question in words, never its internal id (round 3, N-3)
        name = ((names.get(qid) or {}).get('he' if lang == 'he' else 'en')
                or ('אחת השאלות' if lang == 'he' else 'one of the questions'))
        if times == 'led':                # the model-led conversation closed it with a declared default (never "asked twice": that is not what happened)
            if (brief.fields.get(qid) or {}).get('source') in ('answer', 'message') or qid in (entry.get('defaults') or {}):
                continue                  # answered since, or its own default line says it
            out.append(('על "{q}" לא הוחלט בשיחה, ולכן נבחרה ברירת מחדל מוצהרת, ואפשר לשנות אותה בכל רגע בשיחה.' if lang == 'he'
                        else 'Nothing was decided about "{q}" in the chat, so a declared default was chosen; you can change it at any time in the chat.').format(q=name))
            out.extend(x for x in [FC.default_built(qid, lang), ML.chosen_said(qid, (brief.fields.get(qid) or {}).get('value'), lang) or _chosen_value(brief, qid, lang)] if x)
            continue
        if times == FC.SHOW_LIMIT:        # the free-conversation agent asks a question once
            if (brief.fields.get(qid) or {}).get('source') in ('answer', 'message'):
                continue                  # answered since (the customer's own value stands): no "closed" line, no default said for it
            out.append(('השאלה "{q}" נשאלה פעם אחת ולא נענתה, ולכן נסגרה בלי תשובה ולא תישאל שוב.' if lang == 'he'
                        else 'The question "{q}" was asked once and not answered, so it was closed without an answer and will not be asked again.').format(q=name))
            built = FC.default_built(qid, lang)       # and what will be built in its place, said (never only "closed")
            if built:
                out.append(built)
            continue
        out.append(('לא נענתה השאלה "{q}" אחרי שתי פעמים, ולכן נסגרה בלי תשובה.' if lang == 'he'
                    else 'The question "{q}" went unanswered twice, so it was closed without an answer.').format(q=name))
    for _key, said in (entry.get('defaults') or {}).items():
        if (brief.fields.get(_key) or {}).get('source') in ('answer', 'message'):
            continue            # the customer answered or corrected it since: the default is no longer said (review of #783, B-3)
        out.append(said['he' if lang == 'he' else 'en'].rstrip('.') + '.')
    return out


class _ContractAsk:
    """A question of the build contract (the pictures' items) as one line of the numbered list: the same few fields a
    catalog question has for that, so the list does not care where a question came from."""

    def __init__(self, q):
        self.id = self.field = q.id
        self.he = self.en = q.question
        self.why_he = self.why_en = ''
        self.kind, self.options, self.delegable = 'text', (), True

    # the contract's own sentence, whatever the conversation's language (it is written in the customer's language by the planner)
    def text(self, lang: str = 'he') -> str:
        return self.he

    def why(self, lang: str = 'he') -> str:
        return self.why_he

    def label(self, option, lang: str = 'he') -> str:
        raise KeyError(f'a contract question has no options: {option!r}')


@dataclass
class Turn:
    intent: str
    language: str
    reply: str
    brief_row: object | None = None
    questions: list = field(default_factory=list)
    actions: list = field(default_factory=list)
    plan: dict | None = None
    plan_id: str | None = None
    contract: dict | None = None
    interpretation: dict | None = None
    cost_usd: Decimal | None = Decimal('0')       # None = UNKNOWN / PENDING (see cost_state)
    cost_state: str = 'CONFIRMED_ZERO'
    reservation_id: str | None = None
    explained: bool = False                        # this answer explained why the open question matters
    gaps: dict | None = None                       # WP1: what the artifact still needs, and the one next question
    gate: str | None = None                        # 'spec': this turn asked for gate 1 (approve the spec)
    venice: dict | None = None                     # agent.venice: mode, the visible stage, the cost range
    blocked: list = field(default_factory=list)    # feasibility blockers said in this turn (no plan before gate 1)
    unsupported: str | None = None                 # A0 (warehouse 69): the family refused in this turn (no output profile)
    keep_none: str | None = None                   # "do not keep personal details" (intake/keep_none.py): ask / again / yes / no / left
    look_changed: bool = False                     # the customer changed the look of the game's pictures in this turn (game_look_choice)

    def to_dict(self, lang: str, founder: bool = False) -> dict:
        return {'intent': self.intent, 'language': self.language, 'reply': self.reply,
                'questions': [{**q.to_dict(lang), 'suggested': (self.brief_row.brief.hints.get(q.field) if self.brief_row else None)}
                              for q in self.questions],
                'actions': self.actions, 'plan_id': self.plan_id,
                'plan': _plan_view(self.plan, founder) if self.plan else None, 'contract': self.contract,
                'interpretation': self.interpretation, 'gaps': self.gaps, 'venice': self.venice,
                'unsupported': self.unsupported}


def _plan_view(plan: dict, founder: bool = False) -> dict:
    """What the workspace shows: no provider/model internals by default. A finding of the feasibility gate carries its words;
    its item and reason (the platform's English) go to the owner's account only (`founder`)."""
    return {k: plan[k] for k in ('status', 'product_family', 'complexity', 'architecture', 'feasibility', 'layers',
                                 'critical_path', 'executable', 'budget', 'milestones', 'capability_gaps', 'graph_problems',
                                 'brief_fingerprint', 'spec_gate') if k in plan} | {
        # warehouse 132: each finding carries its words in the three languages, with the next action; the screen shows these
        **({'feasibility': {**plan['feasibility'], 'findings': FW.attach(plan['feasibility'].get('findings'), founder)}}
           if isinstance(plan.get('feasibility'), dict) else {}),
        # the gaps are findings (item, reason, alternative: the platform's English) and the graph problems are its own text:
        # words for a customer, the raw lists for the owner's account
        **({'capability_gaps': FW.attach(plan.get('capability_gaps'), founder)} if 'capability_gaps' in plan else {}),
        **({'graph_problems': []} if not founder and 'graph_problems' in plan else {}),
        'tasks': [{'task_id': t['task_id'], 'task_type': t['task_type'], 'department': t['department'],
                   'agent': t['responsible_agent'], 'dependencies': t['dependencies'], 'stage': t['stage'],
                   'conditional': t['conditional'], 'executable': t['executable']} for t in plan['execution_graph']['tasks']]}


class BlockedPart(str):
    """One reply part that says what blocks the build (warehouse 132). It is the text and, with it, the kind: the closing turn
    keeps the blocker by `isinstance`, in every language, instead of matching the first words of the sentence."""
    __slots__ = ()


_TXT = {
    'he': {'got': 'הבנתי', 'assumed': 'בחרתי בשבילכם, ואפשר לשנות בכל רגע', 'ask': 'כדי להמשיך אני צריך תשובה אחת קטנה',
           'content_saved': 'שמרתי את התוכן שכתבתם בסיכום הפרויקט, בדיוק כפי שנכתב. האישור הקודם בוטל — צריך לאשר את הגרסה המעודכנת.',
           'ready_again': 'התוכנית מעודכנת ומוכנה. כדי להתחיל לבנות לחצו על "' + AF.APPROVE_BUTTON['he'] + '" — שום חיוב לא מתחיל לפני האישור.',
           'ready': 'יש לי תמונה מלאה. הכנתי תוכנית עבודה — אפשר לעבור עליה ולאשר. שום בנייה ושום חיוב לא מתחילים לפני אישור.',
           'blocked': 'יש משהו שביקשתם שאי אפשר לבנות כרגע', 'too_long': 'ההודעה ארוכה מדי: {n:,} תווים, והמקסימום כרגע הוא {limit:,}. ההודעה לא נשמרה ולא נשלחה לשום מודל. אפשר לשלוח את הבקשה בכמה הודעות, כל אחת עד {limit:,} תווים, ואני אחבר אותן לבקשה אחת.',
           'nothing': 'לא זיהיתי פרטים חדשים. ספרו לי עוד על מה שתרצו, או שאלו "מה חסר?".',
           # owner 2026-11-18: an overrun stops the conversation and does not crash it -- said as it is, with the way on
           'limit_budget': 'הגענו לתקרת העלות של השיחה עם הסוכן, ולכן הוא לא ממשיך בשיחה החופשית. מה שכתבתם נשמר.',
           'limit_turns': 'הגענו למספר התורות המרבי של השיחה עם הסוכן, ולכן הוא לא ממשיך בשיחה החופשית. מה שכתבתם נשמר.',
           'limit_daily': 'הסוכן הגיע לתקרת השימוש היומית ויחזור לענות בהמשך. מה שכתבתם נשמר.',
           'limit_busy': 'הסוכן עדיין עונה על ההודעה הקודמת. מה שכתבתם נשמר — שלחו שוב בעוד רגע.',
           'limit_busy_alt': 'התשובה הקודמת עוד בדרך. ההודעה שלכם נשמרה — נסו שוב בעוד רגע.',
           'limit_daily_alt': 'הסוכן עדיין בהפסקה היומית ויחזור לענות בהמשך. גם ההודעה הזאת נשמרה.',
           'limit_ready': 'הנה הסיכום — אפשר לאשר אותו או לתקן:',
           'limit_incomplete': 'עוד חסר: {missing}.',
           'limit_incomplete_any': 'כדי להתקדם, השלימו את הפרטים החסרים: לחצו על "' + AF.EDIT_BUTTON['he'] + '".',
           'limit_ask': 'ענו כאן במילים שלכם, בלי עלות:',
           'limit_still': 'השיחה עם הסוכן הסתיימה. מה שכתבתם נשמר.',
           'limit_still_alt': 'הסוכן כבר לא עונה בשיחה הזאת, אבל ההודעה נשמרה.',
           'model_unavailable': 'הסוכן לא הספיק לענות הפעם (העומס אצל ספק המודל). מה שכתבתם נשמר — שלחו שוב בעוד רגע, או כתבו עוד פרט על המוצר.',
           'model_cut': 'הסוכן התחיל לענות, אבל התשובה שלו נקטעה לפני שהסתיימה (ההודעה שלכם ארוכה ומפורטת). זו תקלה אצלנו, לא אצל ספק המודל. מה שכתבתם נשמר — שלחו שוב, או חלקו את ההודעה לשני חלקים.',
           'model_garbled': 'הסוכן ענה, אבל לא הצלחנו לקרוא את התשובה שלו. זו תקלה אצלנו, לא אצל ספק המודל, ולכן לא הצגנו אותה. מה שכתבתם נשמר — שלחו שוב בעוד רגע.',
           'model_refused': 'הסוכן לא זמין כרגע: ספק המודל סירב לבקשה בגלל החשבון שלנו אצלו, לא בגללכם. מה שכתבתם נשמר, ולא חויב דבר. אפשר להמשיך לפרט כאן, והסוכן יענה כשהחשבון יחודש.',
           'missing_none': 'לא חסר כלום — אפשר לעבור לסיכום ולאשר.', 'missing': 'חסר לי:', 'contra': 'שני דברים שאמרתם לא מסתדרים יחד, ואני צריך שתבחרו:',
           # the owner, 2026-11-30: a friend in plain words. Each check says what was said, what it sounds like now, and
           # what answers it. The yes/no form asks the field's own question, so "כן" and "לא" mean what they say.
           'conflict': 'רק לוודא לפני שאני משנה — {field}: קודם אמרתם "{current}", ועכשיו נשמע ש"{proposed}". מה נכון?',
           'conflict_yn': 'רק לוודא לפני שאני משנה: {question}? (קודם אמרתם "{current}", ועכשיו נשמע ש"{proposed}"). כן או לא?',
           # a card carries the question when the agent is off: this line only says one answer is needed, no category named
           'confirm_sensitive': 'יש שאלה אחת שחייבים לענות עליה כדי להמשיך.',
           'list_intro': 'אני צריך ממך רק כמה דברים:',
           'list_help': 'אפשר לענות בכל דרך: במספרים ("1 כך, 2 כך"), במשפט אחד, או רק על מה שאתם יודעים. מה שלא תכתבו ואפשר להחליט בשבילכם, אבחר בעצמי ואגיד לכם מה בחרתי.',
           'not_caught': 'לא בטוח שהבנתי אתכם, אז אשאל שוב בקצרה.',
           'reask_opts': 'אפשר לענות במילים שלכם, או לבחור אחת מאלה: {opts}.',
           'not_caught_more': 'עדיין חסרה לי תשובה. הכי קל: לכתוב מספר ואז את התשובה, למשל "1 רק אנחנו" או "2 שירותים וצוות".',
           'not_caught_third': 'לא נורא. אפשר גם לענות רק על מה שאתם בטוחים בו, ואשאל שוב על השאר.',
           'corrected': 'עדכנתי',
           'cost': 'הבנייה תוריד {credits} מהיתרה שלכם. שום חיוב לא מתחיל לפני שתאשרו.',
           'canon_ack': 'לפני האישור: כתבו בהודעה את הפרטים החסרים שלמטה, או סמנו את התיבה שמאשרת בנייה בלעדיהם.',
           'cost_unknown': 'את המחיר המדויק אחשב אחרי שתאשרו שהבנתי נכון.', 'approve': 'כדי להתחיל, לחצו על "' + AF.APPROVE_BUTTON['he'] + '".',
           'approve_not_ready': 'עדיין אי אפשר לאשר:', 'status_none': 'עדיין לא התחילה בנייה בפרויקט הזה.',
           'status': 'הבנייה האחרונה: {status}{phase}. משימות: {done} הושלמו, {running} בתהליך, {pending} ממתינות, {failed} נכשלו.',
           'modify': 'הבנתי שתרצו לשנות את המוצר הקיים. אשרו ואשלח את השינוי לצנרת השינויים (תוצג עלות לפני ביצוע).',
           'feas_yes': '{cap}: אפשר כבר עכשיו.', 'feas_no': '{cap}: לא זמין כרגע — {reason}.{alt}',
           'recommend': 'ההמלצות שלי (כבר בתוך הסיכום, ואפשר לשנות כל אחת):', 'alt': ' חלופה: {x}.',
           'ask_one': 'שאלה אחת לפני שממשיכים:', 'decide': 'יש החלטה אחת לפני שממשיכים:',
           'verify': 'רק לוודא — הבנתי מהבקשה: {label}. נכון?',
           'safe_default': 'לא קיבלתי תשובה על {topic}, אז הפעלתי ברירת מחדל בטוחה: {label}. תגידו לי בכל רגע אם אתם רוצים אחרת, פשוט בשיחה.',
           'card_blocked': 'חסרה החלטה על {topic}, ובלעדיה לא ממשיכים. כתבו לי אותה כאן, בשיחה.',
           'image_still': 'עדיין חסרה לי תשובה על {topic} כדי להמשיך. אפשר ללחוץ על אחד הכפתורים, או לכתוב במילים: {opts}.',
           'still_in_words': 'עדיין חסרה לי תשובה על {topic} כדי להמשיך. אפשר לכתוב אחת מאלה, במילים שלכם: {opts}.',
           'image_still_text': 'עדיין חסר לי משפט קצר על התמונה כדי להמשיך — למשל "הדלת של החנות" או "סבא שמעון, הבעלים".',
           'rephrase_q': 'עוד לא קיבלתי תשובה לשאלה הזאת. אפשר ללחוץ על אחת האפשרויות למטה, או לכתוב אותה במילים.',
           'rephrase': 'לא זיהיתי שינוי מההודעה הקודמת. כתבו מה תרצו לשנות או להוסיף, או שאלו "מה חסר?".',
           'safe_suffix': ' (ברירת מחדל בטוחה)',
           'why': 'למה אני שואל: {why}', 'unsure': 'אם לא בטוחים, אפשר ללחוץ "בחרו עבורי" ואבחר {rec}. תמיד אפשר לשנות אחר כך.',
           'unsure_norec': 'אם לא בטוחים, אפשר ללחוץ "בחרו עבורי". תמיד אפשר לשנות אחר כך.',
           'options': '{q} אפשרויות: {opts}.',
           'attached_shown': '📎 {n}',
           'attached_only': 'קיבלתי {n} ושמרתי בפרויקט. עדיין אין ניתוח תמונה אוטומטי (צריך מודל עם יכולת ראייה ואישור תקציב), אז כתבו במשפט מה חשוב בה או מה לשנות.',
           'attached_note': '(שמרתי {n}; היא מועברת כהקשר לשינוי, בלי ניתוח תמונה אוטומטי.)',
           'attached_bound': '(שמרתי {n} בבקשה של הפרויקט.)',
           'image_change': 'שינוי של התמונה עצמה עוד לא זמין אצלנו. אפשר להשתמש בה כמו שהיא, או רק כהשראה.',
           'image_change_defaulted': 'שינוי של התמונה עצמה (למשל קריקטורה) עוד לא זמין, אז כדי להתקדם בחרתי: {choice}. אפשר לשנות בכל רגע.',
           'image_hero_taken': 'כבר יש בדף תמונה ראשית אחת. בחרו לתמונה הזו מקום אחר.',
           'attached_kept': '(שמרתי {n} בפרויקט; מההודעה הזו היא לא נכנסת לבנייה.)',
           'request_cut': '(התחלתי את הבקשה מ-{kept} ההודעות הקודמות שלכם ומההודעה הזו. {chars} תווים מהודעות מוקדמות '
                          'יותר לא נכנסו לבקשה; אם יש בהם משהו חשוב, כתבו אותו שוב.)',
           'request_cut_older': ' (ויש גם הודעות ישנות עוד יותר, מעבר ל-5,000 השורות האחרונות, שלא נקראו.)',
           'images': lambda n: 'תמונה אחת' if n == 1 else f'{n} תמונות'},
    'en': {'safe_default': 'No answer on {topic}, so I chose the safest option: {label}. Tell me any time if you want it differently.',
           'card_blocked': 'A decision on {topic} is missing, and we cannot continue without it. Write it to me here.',
           'image_still': 'I still need an answer about {topic} to continue. Press one of the buttons, or write it in words: {opts}.',
           'still_in_words': 'I still need an answer about {topic} to continue. Write one of these, in your own words: {opts}.',
           'image_still_text': 'I still need a short sentence about the image to continue, for example "the shop door" or "Shimon, the owner".',
           'rephrase_q': 'I have not had an answer to this question yet. Press one of the options below, or write it in words.',
           'rephrase': 'I did not see anything new since the last message. Tell me what to change or add, or ask "what is missing?".',
           'safe_suffix': ' (safe default)',
           'got': 'Got it', 'assumed': 'I chose these for you, and you can change any of them any time', 'ask': 'To continue I need one short answer',
           'content_saved': 'I saved the content you wrote in the project summary, exactly as written. Any earlier approval is cancelled; please approve the updated version.',
           'ready_again': 'The plan is up to date. To start, press "' + AF.APPROVE_BUTTON['en'] + '"; nothing is charged before you approve.',
           'ready': 'I have the full picture and prepared a work plan you can review and approve. Nothing is built or charged before you approve.',
           'blocked': 'Something you asked for cannot be built right now', 'too_long': 'The message is too long: {n:,} characters, and the limit for now is {limit:,}. It was not saved and not sent to any model. Send the spec in several messages of up to {limit:,} characters each; I will join them into one request.',
           'nothing': 'I did not spot new details. Tell me more, or ask "what is missing?".',
           'limit_budget': 'This conversation reached its cost limit, so the assistant stops the open conversation here. What you wrote is saved.',
           'limit_turns': 'This conversation reached its maximum number of turns, so the assistant stops the open conversation here. What you wrote is saved.',
           'limit_daily': 'The assistant reached its daily usage limit and will answer again later. What you wrote is saved.',
           'limit_busy': 'The assistant is still answering your previous message. What you wrote is saved; send it again in a moment.',
           'limit_busy_alt': 'The previous answer is still on its way. Your message is saved; try again in a moment.',
           'limit_daily_alt': 'The assistant is still on its daily pause and will answer again later. This message is saved too.',
           'limit_ready': 'Here is the summary; you can approve it or correct it:',
           'limit_incomplete': 'Still missing: {missing}.',
           'limit_incomplete_any': 'To go on, fill in the missing details: press "' + AF.EDIT_BUTTON['en'] + '".',
           'limit_ask': 'Answer here in your own words, at no cost:',
           'limit_still': 'The conversation with the assistant has ended. What you wrote is saved.',
           'limit_still_alt': 'The assistant no longer answers in this conversation, but your message is saved.',
           'model_unavailable': 'The assistant could not answer in time (the model provider is busy). What you wrote is saved; send it again in a moment, or add another detail about the product.',
           'model_cut': 'The assistant started to answer, but its answer was cut off before it finished (your message is long and detailed). This is a fault on our side, not the model provider\'s. What you wrote is saved; send it again, or split it in two.',
           'model_garbled': 'The assistant answered, but we could not read its answer. This is a fault on our side, not the model provider\'s, so we did not show it. What you wrote is saved; send it again in a moment.',
           'model_refused': 'The assistant is not available right now: the model provider refused the request because of our account with it, not because of you. What you wrote is saved and nothing was charged. You can keep adding details here; the assistant answers again once the account is renewed.',
           'missing_none': 'Nothing is missing: you can review the summary and approve.', 'missing': 'Still missing:',
           'contra': 'Two things you said do not fit together, and I need you to choose:',
           'conflict': 'Just to check before I change it — {field}: you said "{current}" before, and now it sounds like "{proposed}". Which is right?',
           'conflict_yn': 'Just to check before I change it: {question}? (you said "{current}" before, and now it sounds like "{proposed}"). Yes or no?',
           'confirm_sensitive': 'There is one question we have to answer to go on.',
           'list_intro': 'I only need a few things from you:',
           'list_help': 'Answer any way you like: with numbers ("1 this, 2 that"), in one sentence, or only what you know. For anything I can decide for you and you leave out, I will choose and tell you what I chose.',
           'not_caught': 'I could not tell from the answer which one fits, so I will ask again, more simply.',
           'reask_opts': 'You can answer in your own words, or pick one of these: {opts}.',
           'not_caught_more': 'I still need an answer. The easiest way: write a number and then the answer, for example "1 only us" or "2 services and team".',
           'not_caught_third': 'No problem. You can also answer only what you are sure of, and I will ask again about the rest.',
           'corrected': 'Updated',
           'cost': 'This build takes {credits} from your balance. Nothing is charged before you approve.',
           'canon_ack': 'Before approving: send the missing details below in a message, or tick the box to build without them.',
           'cost_unknown': 'I will calculate the exact price once you confirm that I understood you.',
           'approve': 'To start, press "' + AF.APPROVE_BUTTON['en'] + '".',
           'approve_not_ready': 'It cannot be approved yet:', 'status_none': 'No build has started in this project yet.',
           'status': 'Latest build: {status}{phase}. Tasks: {done} done, {running} running, {pending} waiting, {failed} failed.',
           'modify': 'You want to change the existing product. Confirm and I will send it to the change pipeline (cost shown before it runs).',
           'feas_yes': '{cap}: available now.', 'feas_no': '{cap}: not available right now — {reason}.{alt}',
           'recommend': 'My recommendations (already in the summary; change any of them):', 'alt': ' Alternative: {x}.',
           'ask_one': 'One question before we continue:', 'decide': 'One decision before we continue:',
           'verify': 'Just to confirm — from your request I understood: {label}. Right?',
           'why': 'Why I ask: {why}', 'unsure': 'If you are not sure, tap "Choose for me" and I will use {rec}. You can change it later.',
           'unsure_norec': 'If you are not sure, tap "Choose for me". You can change it later.',
           'options': '{q} Options: {opts}.',
           'attached_shown': '📎 {n}',
           'attached_only': 'I saved {n} in the project. Automatic image analysis is not enabled yet (it needs a vision-capable model and an approved budget), so tell me in a sentence what matters in it or what to change.',
           'attached_note': '(I saved {n}; it goes with the change as context, without automatic image analysis.)',
           'attached_bound': '(I saved {n} in the project request.)',
           'image_change': 'Changing the image itself is not available yet. It can be used as is, or as inspiration only.',
           'image_change_defaulted': 'Changing the image itself (a caricature, for example) is not available yet, so to move on I chose: {choice}. You can change it any time.',
           'image_hero_taken': 'The page already has its one main image. Choose another place for this image.',
           'attached_kept': '(I saved {n} in the project; from this message it does not go into the build.)',
           'request_cut': '(I started the request from your {kept} earlier messages and this one. {chars} characters of '
                          'messages before those did not go into it; if anything there matters, write it again.)',
           'request_cut_older': ' (There are older messages too, past the last 5,000 rows, that were not read.)',
           'images': lambda n: 'one image' if n == 1 else f'{n} images'},
}


# Short names for decisions (directive 2026-10-11 "Conversation UX"): the
# reply names the decision in a word or two, not by repeating the question.
SHORT = {
    'he': {'audience': 'קהל', 'goal': 'מטרה', 'login': 'התחברות', 'personal_data': 'פרטים אישיים', 'access_scope': 'גישה',
           'screens': 'מסכים', 'languages': 'שפה', 'content': 'תוכן התחלתי', 'dates': 'תאריכים', 'duplicates': 'כפילויות',
           'style': 'סגנון', 'color': 'צבע', 'font': 'גופן', 'logo': 'לוגו', 'references': 'השראה',
           'content_only': 'אתר תוכן בלבד', 'unavailable': 'יכולת שאינה זמינה כרגע',
           'image_kind': 'מה בתמונה', 'image_identity': 'מי או מה בתמונה', 'image_use': 'מה לעשות עם התמונה',
           'image_place': 'איפה התמונה תופיע'},
    'en': {'audience': 'audience', 'goal': 'goal', 'login': 'sign-in', 'personal_data': 'personal data', 'access_scope': 'access',
           'screens': 'screens', 'languages': 'language', 'content': 'starting content', 'dates': 'dates',
           'duplicates': 'duplicates', 'style': 'style', 'color': 'colour', 'font': 'font', 'logo': 'logo',
           'references': 'references', 'content_only': 'content-only site', 'unavailable': 'an unavailable capability',
           'image_kind': 'what is in the image', 'image_identity': 'who or what is in the image',
           'image_use': 'what to do with the image', 'image_place': 'where the image goes'},
}
_TXT['ar'] = AR_.TXT
SHORT['ar'] = AR_.SHORT
# 2026-12-25: a decision only the customer makes was written out in full in EVERY reply until it had a value (12 replies in a row
# while the customer added pages and colours). After ASK_IN_FULL full asks with nothing new about it, the reply only says that it is still
# open and that the summary waits for it (_quiet_decisions). Only the decisions for which CARD_LIMIT has no way on are here; a question with
# no entry, or with a safe default that may still be used (SAFE_DEFAULT), keeps its existing behaviour.
ASK_IN_FULL = 2
OPEN_TOPIC = {
    'he': {'access_scope': 'מי רואה את הפרטים', 'content_only': 'האם האתר רק מציג מידע או גם שומר נתונים'},
    'en': {'access_scope': 'who sees the details', 'content_only': 'whether the site only shows information or also stores data'},
    'ar': AR_.OPEN_TOPIC,
}
STILL_OPEN = {'he': 'עדיין פתוח: {topics}. אפשר לענות מתי שנוח, לפני הסיכום.',
              'en': 'Still open: {topics}. You can answer whenever it suits you, before the summary.', 'ar': AR_.STILL_OPEN}
# the same message is never sent twice in a row (warehouse 113): when the whole reply would be the previous one again
STILL_OPEN_AGAIN = {'he': 'לפני הסיכום אצטרך את תשובתכם על: {topics}. אפשר מתי שנוח.',
                    'en': 'Before the summary I will need your answer on: {topics}. No rush, whenever it suits you.', 'ar': AR_.STILL_OPEN_AGAIN}
LIST_AS_PICTURES = {'he': 'כדי שאשמור את הרשימה, כתבו כך:\nתמונות: פריט ראשון, פריט שני',
                    'en': 'To save the list, write it like this:\npictures: first item, second item', 'ar': AR_.LIST_AS_PICTURES}
# Words that bring the full question back. They decide only what is SHOWN: nothing is recorded from them, and one too many shows the question once more.
_ASK_IN_FULL_RX = re.compile(
    r'[?؟]|לא הבנתי|לא ברור|תסביר|הסבר|סיכום|סכם|חסר|פתוח|תבנ[הוי]|לבנות|לבנייה|תכין את|קדימה|מאשר|להתחיל'
    r'|explain|understand|unclear|summar|sum it up|missing|\bopen\b|\bbuild\b|let\'?s go|go ahead|\bstart\b|approve|the plan'
    r'|لم أفهم|اشرح|غير واضح|ملخص|لخص|تلخيص|الناقص|ناقص|بقي|ابن|ابدأ|البناء|أوافق'
    r'|^\s*\d+\b.{0,12}$', re.I)
# "I am done" / "go on": the summary is what comes next, so these ask for it too
_GO_ON_RX = re.compile(
    r'סיימ(?:תי|נו)|זה הכו?ל|תמשיך|להמשיך|להתקדם|נתקדם|תתקדם|סיכמנו|מה הבנת|התו?כנית|תשאל שוב|תפרסם|תייצר|^\W*(?:זהו|יאללה|הלאה|מוכן|מוכנה)\W*$'
    r'|\bi\W?a?m (?:done|ready)|that\W?i?s (?:all|it)\b|\bcontinue\b|\bproceed\b|\blaunch\b|wrap up|\brecap\b|ask me again'
    r'|\b(?:make|create) (?:it|the site)\b|^\W*(?:next|done|ready|finish(?:ed)?)\W*$'
    r'|انتهيت|لنبدأ|تابع|نفذ|أنشئ|خلاصة|ماذا تقصد|لماذا تسأل|لا أفهم|^\W*هيا\W*$', re.I)
_ON_TOPIC_RX = {
    'access_scope': re.compile(
        r'סיסמ|התחבר|כניס|נכנס|גיש|לראות|רוא[הי]|יראו|אראה|פרטים|פנימי|קישור|מנהל|הצוות|העובדים|כולם|לבד|רק (?:אני|אנחנו|לי|לנו)|^\s*(?:אני|אנחנו)\W*$'
        r'|password|sign.?in|log.?in|access|\bsee\b|(?:only|just) (?:me|us|my|our)|every(?:one|body)|anyone|private|internal|details|^\s*(?:me|us)\W*$'
        r'|كلمة|دخول|فقط|الجميع|يرى|تفاصيل|^\s*(?:أنا|نحن)\W*$', re.I),
    'content_only': re.compile(
        r'מציג|שומר|נשמר|לשמור|נתונים|מידע|טופס|תוכן|פרטים|\bshows?\b|\bstores?\b|\bsaves?\b|\bkeeps?\b|\bdata\b|information|\bforms?\b|content|details'
        r'|يعرض|يحفظ|بيانات|معلومات|نموذج|محتوى', re.I),
}


def _L(lang) -> str:
    """The key of the text tables for a conversation language: he | ar | en (anything else is English)."""
    return lang if lang in ('he', 'ar', 'en') else 'en'


# "I don't know / what? / why?" -- explain why the open question matters and
# offer the recommendation, instead of repeating the same sentence.
def _why_prefixes():
    from ..intake.gaps import FALLBACK
    return tuple(t['_why'] for t in FALLBACK.values())


_WHY_PREFIXES = _why_prefixes()
AF_FLOW = 'two_gate'      # intake.approval_flow.FLOW (kept in sync by test_the_flow_mark_names_match)

_UNSURE_RX = (r'^\s*(מה\??|מה זה\??|למה\??|לא (יודע|יודעת|בטוח|בטוחה|הבנתי)|אין לי מושג|תסביר|תסבירי|הסבר|'
              r'\?+|what\??|why\??|i don\'?t know|not sure|no idea|what do you mean|explain|'
              r'لماذا\s*[?؟]?|ماذا\s*[?؟]?|لا أعرف|لست متأكد[ًا]*|اشرح)\s*[.!?؟]*\s*$')

# Clarification replies to the question just asked (owner + Matt 2026-10-28), kept apart on purpose:
#   NOT UNDERSTOOD ("what?", "why?", "לא הבנתי") -> the same field once more, explained; then the conversation moves on
#   DON'T KNOW ("לא יודע", "not sure")           -> not asked again: the field's default, visible as an assumption
_NOT_UNDERSTOOD_RX = (r'^\s*(מה\??|מה זה\??|למה\??|לא הבנתי(?: את השאלה)?|לא ברור(?: לי)?|תסביר|תסבירי|הסבר|\?+|'
                      r'what\??|why\??|what do you mean\??|i don\'?t understand|explain|'
                      r'لماذا\s*[?؟]?|ماذا\s*[?؟]?|لم أفهم|اشرح)\s*[.!?؟]*\s*$')
_DONT_KNOW_RX = (r'^\s*(לא (יודע|יודעת|בטוח|בטוחה)|אין לי מושג|i don\'?t know|not sure|no idea|'
                 r'لا أعرف|لست متأكد[ًا]*)\s*[.!?؟]*\s*$')


_REFUSALS = ('VeniceInsufficientCredit', 'VeniceAuthError', 'insufficient credit', 'credit balance is too low')


def _provider_refused(interp) -> str | None:
    """The refusal the model provider gave this turn (no credit, a refused key), from the interpretation's dropped
    notes -- or None when the model was merely slow or unavailable."""
    for note in getattr(interp, 'dropped', None) or ():
        if any(r in str(note) for r in _REFUSALS):
            return str(note)[:160]
    return None


# 2026-11-29 (production, prj_YM5jpbT 18:07Z): the model answered (2,396 output tokens paid) and the customer was told it was
# "the provider's load". The reply says what happened, from the notes the interpretation carries (the worker's error line).
_CUT = ('VeniceOutputTruncated',)
_GARBLED = ('VeniceOutputInvalid', 'model output malformed')


def _model_failure(interp) -> tuple[str, str]:
    """(kind, note) of this turn's model failure: 'refused' | 'cut' | 'garbled' | 'unavailable'. Only 'unavailable' means the
    model gave no answer at all (a provider error, or no answer in time); the others mean it answered and we could not use it."""
    notes = [str(n) for n in getattr(interp, 'dropped', None) or ()]
    for kind, markers in (('refused', _REFUSALS), ('cut', _CUT), ('garbled', _GARBLED)):
        for note in notes:
            if any(m in note for m in markers):
                return kind, note[:200]
    return 'unavailable', next((n[:200] for n in notes if n.startswith(('model reply not available', 'model unavailable',
                                                                       'model not used'))), '')


# Why a turn got no model answer, as a closed code: the nightly smoke check prints it in a public log, so never the note's
# own text (it can carry the provider's words). The first marker found in the note wins; refused / cut / garbled are kinds.
MODEL_FAILURE_NOTES = (('model reply not available in time', 'not_in_time'), ('model reply not available', 'provider_error'),
                       ('model unavailable', 'model_exception'), ('not taken by the worker', 'not_taken'),
                       ('intake queue unavailable', 'queue_unavailable'), ('quote', 'quote_refused'),
                       ('budget', 'budget_exhausted'), ('turn cap', 'turn_cap'), ('model not used', 'not_used'))
MODEL_FAILURE_CODES = frozenset({'refused', 'cut', 'garbled', 'no_note'} | {code for _, code in MODEL_FAILURE_NOTES})


def model_failure_code(interp) -> str:
    kind, note = _model_failure(interp)
    if kind != 'unavailable':
        return kind
    return next((code for marker, code in MODEL_FAILURE_NOTES if marker in note), 'no_note')


def _short(field_: str, lang: str) -> str:
    q = d.BY_ID.get(field_)
    name = SHORT[_L(lang)].get(field_)
    return name or (q.text(lang) if q else field_)


# The owner, 2026-11-30 (a bakery's reply: "תאריכים: תאריכים עתידיים עד שנה קדימה", "כפילויות: לאפשר", "ועוד 2 דברים"): what
# was chosen for the customer is said as a whole sentence in their words, never as "field: value", and ALL of it is said. A
# choice with no sentence here is not shown. Only what a business owner would naturally decide about their own business is
# told (the language, the look, the logo); technical defaults (a date range, repeated entries, the font) are applied, not told
# (the owner, 2026-11-30). The decisions the
# customer must make themselves (sign-in, personal details, who sees what) have no entry: they are asked, never told as chosen.
PLAIN_CHOICE = {
    'he': {
        'audience': {'public': 'האתר פתוח לכל מי שנכנס אליו'},
        'languages': {'he': 'האתר יהיה בעברית', 'he_en': 'האתר יהיה בעברית ובאנגלית', 'en': 'האתר יהיה באנגלית'},
        'style': {'clean': 'העיצוב יהיה נקי ומודרני', 'warm': 'העיצוב יהיה חם ומזמין', 'formal': 'העיצוב יהיה עסקי ורשמי',
                  'playful': 'העיצוב יהיה צבעוני ושמח'},
        'logo': {'text': 'במקום לוגו יופיע שם העסק בכתב יפה', 'none': 'בלי לוגו'},
    },
    'en': {
        'audience': {'public': 'the site is open to anyone who visits'},
        'languages': {'he': 'the site will be in Hebrew', 'he_en': 'the site will be in Hebrew and English',
                      'en': 'the site will be in English'},
        'style': {'clean': 'the look will be clean and modern', 'warm': 'the look will be warm and welcoming',
                  'formal': 'the look will be formal and businesslike', 'playful': 'the look will be colourful and cheerful'},
        'logo': {'text': 'instead of a logo, the business name will appear in nice lettering', 'none': 'no logo'},
    },
}


# What the customer handed to us ("תחליטו אתם") about a decision that is theirs is still told, in a plain sentence: the choice is
# never hidden from them. Only when they delegated it; a default nobody was asked about is not listed.
PLAIN_DELEGATED = {
    'he': {'personal_data': {'no': 'האתר לא ישמור פרטים של אנשים', 'yes': 'האתר ישמור פרטים של אנשים (שם, טלפון, מייל)'},
           'content_only': {'yes': 'האתר רק מציג מידע ולא שומר כלום מהמבקרים', 'no': 'האתר שומר פרטים או נתונים מהמבקרים'},
           'login': {'none': 'אין צורך להתחבר לאתר', 'simple': 'צריך להתחבר לאתר עם סיסמה', 'roles': 'צריך להתחבר, ולכל אחד הרשאות אחרות'}},
    'en': {'personal_data': {'no': 'the site will not keep details of people', 'yes': 'the site will keep details of people (name, phone, email)'},
           'content_only': {'yes': 'the site only shows information and keeps nothing from visitors', 'no': 'the site keeps details or data from visitors'},
           'login': {'none': 'nobody needs to sign in', 'simple': 'people sign in with a password', 'roles': 'people sign in, with different rights'}},
}
PLAIN_CHOICE['ar'] = AR_.PLAIN_CHOICE      # Arabic (warehouse 146, owner 2026-12-06)
PLAIN_DELEGATED['ar'] = AR_.PLAIN_DELEGATED


def _chosen_lines(assumed, lang: str) -> list[str]:
    """Every default chosen for the customer that can be said in plain words, one sentence each, in the order chosen."""
    table = PLAIN_CHOICE[_L(lang)]
    out = []
    for x in assumed or ():
        sentence = (table.get(x['field']) or {}).get(x['value'])
        if not sentence and x.get('source') == 'delegated':
            sentence = (PLAIN_DELEGATED[_L(lang)].get(x['field']) or {}).get(x['value'])
        if sentence and sentence not in out:
            out.append(sentence)
    return out


def _chosen_block(assumed, lang: str, T) -> str:
    """"I chose for you, and you can change any of them any time:" and ALL the sentences; empty when none can be said."""
    lines = _chosen_lines(assumed, lang)
    return f'{T["assumed"]}:' + _lines(lines) if lines else ''


def _lines(items) -> str:
    """Decisions one per line (Michael 2026-11-13): a wrapped "key: value; key: value" line in an RTL bubble read as
    a swapped label and value, a duplicate key and a key without a value."""
    return '\n' + '\n'.join(f'• {x}' for x in items) + '\n'


_SENTENCE = re.compile(r'[^.!?\n]*(?:[.!?]+\)?|$)', re.S)


# Production 2026-12-01 (the owner's platformer): the model wrote "אני צריך ממך רק דבר אחד: 1. <question>? זה משנה איך נבנה ...";
# the question was taken out and its lead-in "...: 1." and its explanation "זה משנה ..." stayed, a dangling stub in the reply.
_LEAD_IN = re.compile(r':\s*\d+[.)]?$')
_POINTS_BACK = re.compile(r'(?:זה|זאת|כך|this|that|it)\s', re.I)


def _no_question(text: str) -> str:
    """The text without any sentence that asks something: used when the question itself is shown as a card, so
    the turn asks it once (Michael 2026-11-13: the model's sentence and the card asked the same thing)."""
    from ..intake.gaps import FALLBACK
    delegate = {t.get('_delegate') for t in FALLBACK.values()}
    out, after_question = [], False
    for m in _SENTENCE.finditer(text or ''):
        x = m.group(0).strip()
        if not x:
            continue
        if '?' in x or '؟' in x:
            after_question = True                   # the question goes ...
            if out and _LEAD_IN.search(out[-1]):
                out.pop()                           # ... and the lead-in whose list it was ("I need one thing: 1.")
        elif after_question and (x.startswith('(') or _POINTS_BACK.match(x)):
            continue                                # ... with its "(I understood: X.)" and "This decides how..." -- orphans
        elif x in delegate:
            continue                                # "you can also say 'you decide'": the card has that button
        else:
            after_question = False
            out.append(x)
    return ' '.join(out).strip()


def _label(field_: str, value, lang: str) -> str:
    q = d.BY_ID.get(field_)
    return f'{_short(field_, lang)}: {d._label(q, value, lang) if q else value}'


def _bindable_images(attachments) -> list[dict]:
    """Owner-checked image attachments (id + digest), one per distinct image (the same bytes twice count once)."""
    out, seen = [], set()
    claimed = _OWN_CLAIMED.get()                        # pictures that already have their own place (own_pictures)
    for a in attachments or ():
        if a.get('id') in claimed:
            continue
        if (a.get('kind', 'image') == 'image' and re.fullmatch(r'att_[a-f0-9]{32}', a.get('id', ''))
                and re.fullmatch(r'[a-f0-9]{64}', a.get('sha256', '')) and a['sha256'] not in seen):
            seen.add(a['sha256'])
            out.append(a)
    return out


# The fields the summary card shows, in this order (the owner, 2026-11-23). The rest is in the brief and the build.
SUMMARY_FIELDS = ('goal', 'screens', 'content', 'color', 'style', 'logo')
# a site that keeps nothing from its visitors says so in plain words, once
_PRIVACY_ROW = {'he': ('מידע מהמבקרים', 'האתר לא שומר שום מידע מהמבקרים', False),
                'en': ('Visitor data', 'The site keeps nothing from its visitors', False),
                'ar': ('بيانات الزوار', 'الموقع لا يحفظ أي معلومات من الزوار', False)}


# A chat answer to "how do we go on?" (the owner, 2026-11-30: the chat is the editor). It counts only when the gate's
# question was the last thing asked, and only in two shapes: a short whole reply that declines ("בלי זה", "תבנו בלי, ונוסיף
# אחר כך"), or a decline that NAMES an item the gate listed ("בלי המפה") -- and then only that item. A negation ("אל תבנו
# בלי המפה"), a cue followed by something else ("בלי קשר", "בלי כחול"), or anything long or a question is the customer
# talking about their site, not an answer.
_CUE = (r'(?:בלי|ללא|בלעדי(?:ו|ה)|תוותרו על|תוותר על|וותרו על|ויתרו על|תורידו את|תוריד את|לא צריך(?: את)?|אין צורך ב|'
        r'לא חייבים|without|skip|drop|remove|no need for|بدون|من دون|بلا)')
_TAIL = r'(?:\s*(?:[,،.!;]|$)|\s+(?:אבל|רק|ו(?:נ|ת)?וסי[פף]|ואחר|אחר כך|בנפרד|עכשיו|בבקשה|תודה|but\b|and\b|now\b|thanks\b))'
_FOLLOW = (r'(?:ו?(?:נ|ת)?וסי[פף]|ואחר|אחר כך|בנפרד|עכשיו|בבקשה|תודה|ואין בעיה|אין בעיה|תבנו|תבנה|בנו|תתחילו|נמשיך|ו?תמשי(?:ך|כי|כו)|'
           r'and\b|now\b|thanks\b|later\b|please\b|no problem\b|go on\b|continue\b|build\b|شكرا|شكرًا)')
_WHOLE = re.compile(r'(?:(?:כן|ok|okay|yes|نعم)[,،.! ]+)?(?:(?:תבנו|תבנה|בנו|תתחילו|תמשיכו|go|build)\s+)?' + _CUE +
                    r'(?:\s+(?:זה|זאת|אותו|אותה|הכל|it|that|هذا|هذه|ذلك))?\s*(?:[,،.!]\s*)?(?P<tail>' + _FOLLOW + r'.*)?[.!]*\s*', re.I)
_NEGATED = re.compile(r'(?:אל|לא|don\'t|do not|never)\s+(?:\S+\s+){0,2}$', re.I)
_LATER_RX = re.compile(r'אחר כך|אחר-כך|בנפרד|מאוחר יותר|\blater\b|\bseparately\b', re.I)
def _chat_declines(row, message: str, asked_unavailable: bool) -> tuple[list[str], bool]:
    """(items, later) the customer declined in this chat message; ([], False) when it is not such an answer."""
    from .. import build_readiness as R
    from .. import discovery as d
    pending = d.pending_unavailable(row.brief)
    text = (message or '').strip()
    if not asked_unavailable or not pending or not text or len(text) > 120 or '?' in text or '؟' in text:
        return [], False
    later = bool(_LATER_RX.search(text))
    if _WHOLE.fullmatch(text):
        return pending, later
    named = []
    for key in pending:
        words = d._DECLINED_WORDS.get(key) or '|'.join(re.escape(R.display_name(key, lang)) for lang in ('he', 'en'))
        rx = re.compile(r'(?<![א-ת\w])' + _CUE + r'\s+(?:את\s+|על\s+|the\s+)?(?:' + words + r')(?=' + _TAIL + r')', re.I)
        for m in rx.finditer(text):
            if not _NEGATED.search(text[:m.start()]):
                named.append(key)
                break
    if any(k.startswith('target.game.') for k in named):    # the 3D parts exist only for the game that was declined
        named += [k for k in pending if k.startswith(('media.3d.', 'media.texture.')) and k not in named]
    return named, later


# What the feasibility check calls blocked, as the capability the customer may build without (#753). Saying it asks the gate's own question
# ("unavailable", two buttons), so there is always a way on, and the answer is recorded by the one path that question already has.
_BLOCKED_CAP = {'integration: payments': 'integration.payment', 'integration: maps': 'integration.maps',
                'integration: email': 'integration.email', 'integration: sms': 'integration.messaging'}
_YES_WITHOUT = re.compile(r'(?:כן|אוקיי|אוקי|בסדר|סבבה|מאשר|מאשרת|yes|ok|okay|sure|نعم|موافق|حسنا|حسنًا|تمام)(?:[,،\s]+(?:תודה|בבקשה|תבנה|תבנו|תמשיך|תמשיכו|thanks|please|go on))?[.! ]*', re.I)
_SPOKEN_OPENING = re.compile(r'^(?:(?:טוב|אז|נו|די|עזוב|עזבו|יאללה|אוקיי|אוקי|בסדר|סבבה|כבר אמרתי|אמרתי(?: כבר)?|well|fine|ok|okay|so)[,.!\s]+)+(?=\S)', re.I)
_BUILD_IT = re.compile(r'^(?:כן[,\s]+)?(?:פשוט\s+)?(?:תבנה|תבנו|תמשיך|תמשיכו|build|go\s+on|continue)\s+(?=(?:בלי|ללא|without)\s)', re.I)


def _blocked_declines(message: str, pending, *, alone: bool) -> tuple[list[str], bool]:
    """(capabilities, later): what the reply to "this is not available yet; build without it?" declines. Only a reply that is a refusal from end to end,
    with thanks, "go on" or "we will add it later" around it; a yes counts when nothing else was asked (`alone`). A reason, a condition, a second wish
    ("לא רוצה סליקה, רוצה שישלמו באתר") decides nothing and is asked again with the two buttons: asking once more costs a tap, dropping what was wanted costs
    the build. Four reviews of #753 each found such a sentence in every reader that guessed."""
    from ..semantic_capabilities import REFUSED_WORDS, courtesies_only, plain_refusal
    said = (message or '').strip()
    text = _SPOKEN_OPENING.sub('', said)
    if not pending or not text or len(text) > 160 or '?' in text or '؟' in text:
        return [], False
    later, whole = bool(_LATER_RX.search(text)), _WHOLE.fullmatch(text)
    # the owner, 2026-12-24: "אם בצ'אט אני אומר לו לשחרר, אז הוא משחרר". "תשחרר", "תבטל", "תעשה מה שאתה יכול" at this very question were answered
    # "עוד לא קיבלתי תשובה לשאלה הזאת" (second review of #979, 2). They are the answer "build without it" to what the question named.
    from . import chat_removal as CR
    plain = CR._plain_removal(said)      # "תוריד את זה ותתחיל": the same answer with "start" after it
    if CR.RELEASE.fullmatch(plain) or CR.GO_ON.fullmatch(plain):
        return list(pending), later
    if (whole and courtesies_only(whole.group('tail') or '')) or (alone and (_YES_WITHOUT.fullmatch(text) or _YES_WITHOUT.fullmatch(said))):
        return list(pending), later
    text = _BUILD_IT.sub('', text)
    return [k for k in pending if k in REFUSED_WORDS and plain_refusal(text, k, reply=True)], later


_WANTS = re.compile(r'(?<![א-ת\w])[ושכ]{0,2}(?:רוצה|רוצים|רוצות|צריך|צריכה|צריכים|צריכות|חייב|חייבת|חייבים|חייבות|תחזיר|תחזירי|תחזירו|החזר|החזירו|תוסיף|תוסיפי|תוסיפו|להוסיף|להחזיר|שיהיה|שיהיו|אשמח|נשמח)(?![א-ת\w])|^\s*(?:כן\s+)?עם\s|(?<!لا )(?:أريد|نريد|أحتاج|نحتاج)|'
                    r'\b(?:want|need|add|must have|bring back|put back|restore|would like)\b', re.I)
_ONLINE = re.compile(r'באתר|אונליין|מקוון|באשראי|\bonline\b|on the (?:web)?site', re.I)
_IN_PERSON = re.compile(r'במזומן|בסטודיו|במקום|בחנות|בקליניקה|אצלנו|\b(?:cash|in person|at the (?:studio|shop|store|clinic))\b', re.I)      # paid there, not on the site
_CANNOT_WITHOUT = re.compile(r'(?:אי[- ]?אפשר|אסור|אין מצב|לא (?:רוצה|מוכן|מוכנה|יכול|יכולה|יעבוד)[^,.;!?]{0,20}|לא)\s+(?:בלי|ללא)\s|\b(?:can.?t|cannot|not|don.?t|impossible|no way)\b[^,.;!?]{0,30}\bwithout\b', re.I)
_NOT_WANTED = re.compile(r'(?<![א-ת\w])[ושה]{0,2}(?:לא|אל|בלי|ללא|אין|להסיר|להוריד|למחוק|לבטל|לוותר|יוסר|יוסרו|יימחק|ימחק|יימחקו|ימחקו|תמחק|תמחקו)(?![א-ת\w])|\b(?:not|no|without|never|remove|removed|delete|deleted|drop|get rid|(?:do|does|did|is|are|was|ca|wo|would|should|could)n[\'\u2019]?t)\b', re.I)


def _asks_back(message: str, declined) -> list[str]:
    """What the customer declined and now asks for in so many words ("התחרטתי, אני כן רוצה תשלום באתר"). Reading one too many only asks again."""
    from ..semantic_capabilities import REFUSED_WORDS
    text = (message or '').strip()
    if not text or '?' in text or '؟' in text:
        return []
    out = []
    for key in declined:
        if key not in REFUSED_WORDS:
            continue
        rx = re.compile(rf'(?<![א-ת\w])[ושהבל]{{0,2}}(?:{REFUSED_WORDS[key]})(?![א-ת\w])', re.I)
        for clause in re.split(r'[,.;!\n]|\s(?:אבל|but)\s', text):
            if rx.search(clause) and not (key == 'integration.payment' and _IN_PERSON.search(clause) and not _ONLINE.search(clause)) and (_CANNOT_WITHOUT.search(clause) or (_WANTS.search(clause) and not _NOT_WANTED.search(clause))):
                out.append(key)
                break
    return out


# S2a (review 2026-12-06): when the customer's pick moves the site's default language, the reply says so in one line, in the conversation's language
_SITE_LANG_NOW = {'he': 'שפת האתר עודכנה ל{language}. אפשר לשנות בכל שלב.',
                  'en': 'The site language is now {language}. You can change it at any time.'}
_SITE_LANG_NAME = {'he': 'עברית', 'en': 'English'}      # only Hebrew and English are site languages, and a pick moves the site to the language picked, which is the conversation's


_PERSISTENCE_ASKS = ('persistence', 'persistence_stale')     # the contract questions that have no reader for a typed answer


class ConversationSupervisor:
    def __init__(self, *, briefs, store, gateway=None, architect: ChiefArchitect | None = None, credits: int | None = None,
                 budget_usd: Decimal = Decimal('0.50'), context=None, worker_interpreter=None,
                 reservations=None, enqueue=None, admission=None, credits_from_plan: bool = False):
        self.briefs = briefs            # brief repository (latest/save) -- the source of truth
        self.store = store              # conversation store (messages, plans)
        self.gateway = gateway
        self.architect = architect or ChiefArchitect()
        self.credits = credits
        # True only when `credits` was read from THIS account's plan. A default is not a price: it is never said as one.
        self.plan_credits = credits if credits_from_plan and credits is not None else None
        self.budget_usd = budget_usd
        self.context = context or (lambda project_id: {})   # durable build/version state (read-only)
        self.worker_interpreter = worker_interpreter           # injected in tests
        self.reservations = reservations                       # intake.budget.ReservationService (migration 037)
        self.enqueue = enqueue                                 # RQ enqueue of a reservation id
        # 79: the build-admission check the banner shows (plan preview: quote, plan allowance, infrastructure, gate).
        # The chat never says "ready, approve" while this says no; if they would disagree, admission wins.
        self.admission = admission                             # (project_id, row, lang) -> preview dict | None
        self.request_cut = None                                # what _whole_request left out of a new brief, if any

    # ------------------------------------------------------------------ helpers
    def _unpriced_gate(self, project_id: str, account_id: str, row, lang: str, turn) -> list[str] | None:
        """77 (Michael 2026-11-11): before gate 1, a capability with no price is never left to the generic banner.
        Exactly three outcomes: it is priced (None: gate 1 as usual); the customer is asked ONE question -- build
        without it? -- and "build without" binds an explicit exclusion into the spec; or, for what cannot be left out
        (infrastructure), the reply says plainly what is missing and what to do, with no approve button."""
        if self.admission is None:
            return None
        from .. import build_readiness as R
        he = lang == 'he'
        known = d.unpriced_keys(row.brief)
        try:
            preview = self.admission(project_id, row, lang) or {}
        except Exception:   # a bug here never silences the conversation; the gate-2 check still stands
            import logging
            logging.getLogger(__name__).warning('unpriced check failed for %s', project_id, exc_info=True)
            return None
        keys = list(dict.fromkeys(k for b in preview.get('blockers') or [] if b.get('code') == 'cost_quote_unknown'
                                  for k in b.get('capability_keys') or []))
        if not keys:
            return None
        declined = set(d.customer_exclusions(row.brief))      # what the customer already chose to build without
        keys = [k for k in keys if k not in declined]
        if not keys:
            return None                                       # declined once: never blocks and never asked again
        ask = [k for k in keys if R.excludable(k)]
        if ask:
            new = d.Brief.from_dict(json.loads(json.dumps(row.brief.to_dict())))
            new.hints['unpriced'] = ','.join(sorted(set(known) | set(ask)))
            new.fields.pop('unavailable', None)          # a new unpriced item is asked again
            saved = self.briefs.save(project_id=project_id, account_id=account_id, brief=new,
                                     expected_revision=row.revision)
            turn.brief_row = saved
            turn.questions = [d.BY_ID['unavailable']]
            names = ', '.join(dict.fromkeys(R.display_name(k, lang) for k in ask))
            # a noun of either gender: no "זמין/זמינה" to agree with it (the owner, 2026-11-30: "הקראה קולית ... זמין")
            # the owner, 2026-11-30: at the FIRST mention, one line -- what cannot be built, why, and the way on (the two
            # buttons start the build now); the customer never has to ask for it
            if lang == 'ar':
                return [f'{names}: لا نستطيع بناء هذا بعد، لأنه جزء غير موجود في نظامنا. يمكننا المتابعة إلى الملخص بدونه '
                        'وتسجيله كخطوة لاحقة. اختاروا في الأسفل، أو اكتبوا هنا "بدون هذا".']
            return [(f'{names}: עדיין אי אפשר לבנות אצלנו, כי זה חלק שעוד לא קיים במערכת. אפשר להמשיך לסיכום בלעדיו, '
                     'ולרשום אותו כהמשך. בחרו למטה, או כתבו כאן "בלי זה".') if he else
                    (f'{names}: we cannot build this yet, because that part does not exist in our system. We can go on to the '
                     'summary without it and note it as a later step. Choose below, or write "without it" here.')]
        names = ', '.join(dict.fromkeys(R.display_name(k, lang) for k in keys))
        login = 'auth_session' in keys
        if lang == 'ar':
            nxt = ('يمكن بناؤه بدون تسجيل دخول: اكتبوا هنا "بدون تسجيل دخول".' if login else
                   'اكتبوا لي هنا ما الذي يجب تغييره في الطلب لنستغني عن ذلك، وسأحدّثه.')
            return [f'لا يمكن بناء هذا الطلب بدون {names}، وهذا جزء غير موجود في نظامنا بعد. {nxt}']
        nxt = (('אפשר לבנות בלי התחברות — כתבו כאן "בלי התחברות".' if login else
                'כתבו לי כאן מה לשנות בבקשה כדי לוותר על זה, ואני אעדכן אותה.') if he else
               ('It can be built without sign-in: write "no sign-in" here.' if login else
                'Tell me here what to change in the request to do without it, and I will update it.'))
        # 2026-12-24: what the customer may remove is said with the exact words that remove it (chat_removal), never "tell me what to change":
        # the owner wrote "בלי", "לא צריך" and "תעדכן את הבקשה בלי" and found no sentence that worked
        from .. import capability_dismissal as CD
        if not login and lang != 'ar' and all(CD.dismissible(k) for k in keys):
            first = R.display_name(keys[0], lang)
            nxt = (f'לא ביקשתם את זה? כתבו כאן "תבנה בלי", או "בלי {first}", או לחצו "לא ביקשתי את זה" במסך התוכנית.' if he else
                   f'Did you not ask for this? Write "build without it" here, or "without {first}", or press "I did not ask for this" on the plan screen.')
            if 'scheduled_http' in keys:        # the words of the request that ordered it, so the customer can find them
                from ..product_architect import scheduled_words
                said = scheduled_words(d.customer_text(row.brief))[:3]
                if said:        # the item is named, so that with several blockers the words are not blamed for the others (N1)
                    item, quoted = R.display_name('scheduled_http', lang), ', '.join(f'"{w}"' for w in said)
                    one = len(said) == 1 and ' ' not in said[0]
                    nxt = (f'{item} נכנסו לתוכנית בגלל {"המילה" if one else "המילים"} {quoted} בבקשה שלכם. ' if he else
                           f'{item[:1].upper() + item[1:]} are in the plan because your request says {quoted}. ') + nxt
        return [self._block_said(preview, (f'בלי {names} אי אפשר לבנות את הבקשה הזאת, וזה חלק שעוד לא קיים אצלנו. {nxt}') if he else
                                 (f'This request cannot be built without {names}, and that part does not exist in our system yet. {nxt}'))]

    def _admission_block(self, project_id: str, row, lang: str) -> str | None:
        """79: the sentence the banner shows, when admission refuses -- or None (no admission check, or it allows).
        A failure of the check itself never blocks the chat; it is logged and the old reply stands."""
        if self.admission is None:
            return None
        try:
            preview = self.admission(project_id, row, lang)
        except Exception:   # an admission bug must not silence the conversation
            import logging
            logging.getLogger(__name__).warning('admission check failed for %s', project_id, exc_info=True)
            return None
        if not preview or preview.get('can_build'):
            return None
        from ..build_readiness import primary_blocker
        reason = preview.get('blocked_reason') or primary_blocker(preview, lang)
        head = {'he': 'לא ניתן להתחיל בבנייה כרגע', 'ar': AR_.INLINE['build_blocked_head']}.get(lang, 'The build cannot start yet')
        return self._block_said(preview, f"{head}: {reason['message']} {reason['next']}")

    @staticmethod
    def _block_said(preview, sentence: str) -> str:
        """The block message of this turn, with the parts it NAMES that may be released: `_stored_release` stores them with the reply."""
        from .. import capability_dismissal as CD
        blocked = CD.blocking(preview)
        from ..build_readiness import display_name
        _BLOCK.set(([k for k in blocked if CD.releasable(k, blocked) and any(display_name(k, lg) in sentence for lg in ('he', 'en', 'ar'))], sentence))
        return sentence

    def intake_mode(self, project_id, account_id=None):
        from ..intake import budget as B
        from ..intake import mode as intake_mode

        def spend():
            if self.reservations is not None and account_id:
                # D10 review: counted() includes quotes still held by calls in flight. A hold is not spend yet --
                # the call may settle far lower -- so the pre-check leaves it to reserve(), which tells 'busy' from
                # 'budget' under the scope locks; otherwise a held quote closed the conversation for good.
                pscope = f'project:{account_id}:{project_id}'
                held = getattr(self.reservations, 'open_held', None)
                project = self.reservations.counted(pscope) - (held(pscope) if held else 0)
                return project, self.reservations.counted(B.DAILY_SCOPE)
            return self.store.conversation_cost(project_id), self.store.daily_cost()
        from ..pricing import owner_account
        if owner_account(account_id):
            # the owner 2026-11-26 ~16:10 UTC ("כן. רק מדידה"): his conversations have no per-project or daily cap --
            # only measurement (intake_reservations keep every call, its tokens and cost; the cost report shows them).
            # The reservation keeps a safety bound (OWNER_INTAKE_SAFETY_USD) so no loop is unbounded (CLAUDE.md §3).
            spend = lambda: (Decimal('0'), Decimal('0'))   # noqa: E731
        worker_route_available = self.worker_interpreter is not None or (
            self.reservations is not None and self.enqueue is not None)
        return intake_mode.resolve_with_spend(spend, has_direct_gateway=self.gateway is not None,
                                              worker_route_available=worker_route_available)

    def _interpreter(self, project_id, account_id=None, request_key=None, task='conversation'):
        """Every paid call goes through a durable reservation (Issue #12); without
        the reservation service, authorization or budget the answer is deterministic."""
        from ..intake import budget as B
        from ..intake import mode as intake_mode
        m = self.intake_mode(project_id, account_id)
        if m.mode != intake_mode.MODEL_WORKER:
            # a reached limit is said as such (owner 2026-11-18), never the "provider is busy" text
            return _AtLimit(m.limit, m.reason) if m.limit else DeterministicInterpreter()
        if self.worker_interpreter is not None:
            if hasattr(self.worker_interpreter, 'task'):
                self.worker_interpreter.task = task
            return self.worker_interpreter
        if self.reservations is None or self.enqueue is None or not account_id:
            return DeterministicInterpreter()
        from ..intake.worker_route import ReservedWorkerInterpreter
        from ..intake import conversation_agent as agent
        caps, profile = B.caps_from_env(), None
        if agent.enabled():                     # the agent's cost cap; no turn cap (owner 2026-11-23: the chat never ends)
            import dataclasses
            from ..providers import venice_gateway as VG
            caps = dataclasses.replace(caps, project_turns=agent.MAX_TURNS,
                                       project_usd=min(caps.project_usd, agent.MAX_COST_USD))
            # Sonnet for the conversation agent only, on Venice (owner 2026-11-18): every other account keeps the
            # global list and ceiling, quoted exactly as before
            profile = agent.venice_profile() if VG.selected() else None
        from ..pricing import owner_account
        if owner_account(account_id):            # the owner 2026-11-26: measurement only, a safety bound per scope
            import dataclasses
            caps = dataclasses.replace(caps, project_usd=B.OWNER_INTAKE_SAFETY_USD,
                                       daily_usd=B.OWNER_INTAKE_SAFETY_USD if caps.daily_usd is not None else None)
        return ReservedWorkerInterpreter(self.reservations, self.enqueue, account_id=account_id,
                                         project_id=project_id, request_key=request_key, caps=caps, task=task,
                                         venice_profile=profile)

    def _feasibility(self, row) -> dict:
        """What can be built from the spec, WITHOUT a plan (gate 1 has not been passed yet)."""
        try:
            return F.assess(C.build(row.brief), _TURN_ACCOUNT.get()).to_dict()
        except C.ContractInvalid:
            return {}

    def _messages(self, project_id):
        try:
            return self.store.messages_for(project_id, limit=500)
        except Exception:
            return []

    def _spec_ok(self, project_id, row) -> bool:
        from ..intake import approval_flow as AF
        # Michael 2026-11-13: an older approval does not stand when the stored messages hold facts the spec lacks, or
        # a needed fact is neither given nor waived (approval_flow.spec_invalid_reason)
        return row is not None and AF.spec_invalid_reason(row.brief, self._messages(project_id), row.fingerprint) is None

    def _collected(self, project_id, account_id, row):
        """The brief with every fact the customer's STORED messages state (Michael 2026-11-13, the cafe: the phone
        and hours were given on 2026-11-12 and lost). Idempotent -- once the brief holds them nothing is written.
        A changed brief is a new revision with a new fingerprint: an older approval no longer matches it."""
        if row is None:
            return row
        row = self._collected_skeleton(project_id, account_id, row)
        brief = d.Brief.from_dict(json.loads(json.dumps(row.brief.to_dict())))
        if d.note_handle_answers(brief, self._messages(project_id)):      # round 6 of #647: the handles of the stored messages
            d.note_customer_texts(brief, d.customer_messages(self._messages(project_id)))
            return self.briefs.save(project_id=project_id, account_id=account_id, brief=brief,
                                    expected_revision=row.revision, request_key=None)
        if not d.note_customer_texts(brief, d.customer_messages(self._messages(project_id))):
            return row
        return self.briefs.save(project_id=project_id, account_id=account_id, brief=brief,
                                expected_revision=row.revision, request_key=None)

    def _site_follows_pick(self, project_id, account_id, row, lang):
        """The customer picked a language inside the project: a site language that is only OUR default follows it (source stays
        'default'); a value the customer stated or chose is never overridden. Hebrew and English are the site languages there are."""
        f = row.brief.fields.get('languages')
        if lang not in ('he', 'en') or not f or f.get('source') != 'default' or f.get('value') == lang:
            return row
        brief = d.Brief.from_dict(json.loads(json.dumps(row.brief.to_dict())))
        brief.fields['languages'] = {**f, 'value': lang}
        return self.briefs.save(project_id=project_id, account_id=account_id, brief=brief,
                                expected_revision=row.revision, request_key=None)

    def _collected_skeleton(self, project_id, account_id, row):
        """Warehouse 128: the skeleton the customer approved from a competitor screenshot is the brief's, by the same
        rule as their facts (idempotent; a changed brief is a new revision, so an older approval no longer matches)."""
        brief = d.Brief.from_dict(json.loads(json.dumps(row.brief.to_dict())))
        if not MR.collect_skeleton(brief, self._messages(project_id)):
            return row
        return self.briefs.save(project_id=project_id, account_id=account_id, brief=brief,
                                expected_revision=row.revision, request_key=None)

    def _approved_plan(self, project_id, row):
        """After gate 1 only: the verified plan saved for this exact spec (None before)."""
        if not self._spec_ok(project_id, row):
            return None, None, None
        saved = self.store.plan_for(project_id, row.fingerprint)
        if saved is None:
            return None, None, None
        try:
            contract = C.build(row.brief).to_dict()
        except C.ContractInvalid:
            contract = None
        return saved['plan'], saved['id'], contract

    # Michael 2026-11-14 (b5): the build contract's open questions that the conversation can ask with a card. The
    # architect's persistence backstop is the discovery question content_only (the same two choices).
    _CONTRACT_CARD = {'persistence': 'content_only', 'persistence_stale': 'content_only'}

    def _contract_open(self, row) -> list:
        """The questions the build contract compiled from THIS brief still has -- the same compile the admission (gate
        2) runs (investor_app._brief_prompt -> ProductArchitect). Butcher, 2026-11-13: discovery had nothing pending,
        gate 1 was shown and approved three times, and gate 2 refused each time with "האם האתר שומר מידע? ענו על
        השאלה בשיחה" and no card. A compile failure is logged at ERROR and gate 2 still refuses on its own."""
        from ..product_architect import ProductArchitect
        try:
            prompt = d.build_prompt(row.brief)[0]          # = investor_app._brief_prompt: the decisions never cut
            contract = ProductArchitect().compile(prompt, project_id='gate1-check', contract_version=1)
        except Exception:
            import logging
            logging.getLogger(__name__).error('GATE1_CONTRACT_CHECK_FAILED revision=%s', row.revision, exc_info=True)
            return []
        return list(contract.unresolved_questions)

    def _open_question_instead_of_gate1(self, turn, row, lang, project_id=None):
        """When the contract still has an open question, gate 1 is not shown: the question is, with its card when the
        conversation has one, else in words. Returns the reply lines, or None when nothing is open."""
        open_qs = self._contract_open(row)
        if not open_qs:
            return None
        T = _TXT[_L(lang)]
        field = self._CONTRACT_CARD.get(open_qs[0].id)
        turn.gate = None
        turn.actions = [a for a in turn.actions if a.get('type') != 'approve_spec']
        turn.interpretation = {**(turn.interpretation or {}), 'gate1_held': [q.id for q in open_qs]}
        card = d.BY_ID.get(field)
        if card is not None and card.ask_if(d._ctx(row.brief)):
            # a card only when its answer can stick: an inapplicable field is dropped again on save, and the same card
            # would come back every turn (an unbounded loop)
            turn.questions = [card]
            return [T['ask_one']]
        turn.questions = []
        turn.actions.append({'type': 'edit_requirements', 'brief_revision': row.revision})
        # S1 (release review of 550320c): the question asked in words is recorded, so the customer's next message is
        # read as its answer (_picture_answer) and the times it was asked are counted (_times_contract_asked)
        turn.interpretation['contract_asked'] = open_qs[0].id
        again = []
        if project_id is not None and open_qs[0].id in d.PICTURE_QUESTIONS and \
                self._times_contract_asked(project_id, open_qs[0].id):
            # asked before and not answered in words the planner reads: said, with what happens after this question
            words = _PICTURE_NOTES[lang if lang in _PICTURE_NOTES else 'en']
            again = [words[{'image_items': 'items', 'image_subject': 'subject'}[open_qs[0].id] + '_again']]
        # nit (review of 49d61d3): an Arabic question gets an Arabic intro (the conversation's lang is he / en)
        intro = _ASK_ONE_AR if re.search(r'[؀-ۿ]', open_qs[0].question) else T['ask_one']
        return again + [intro, open_qs[0].question]

    @staticmethod
    def _main_phone_note(row, lang) -> list[str]:
        """Review I5: when several phones were written and none was chosen as the main one, the call button takes the
        first one written -- said in the spec the customer approves, never only in the build."""
        from .. import discovery as d
        from .. import site_content as SC
        from ..intake import conversation_agent as agent
        if not (agent.enabled() and SC.library_on(agent.current_account()) and d.is_website(row.brief)):
            return []
        first = (agent.phone_main_unclear(d.customer_text(row.brief)) or [None])[0]
        if not first:
            return []
        return [agent.PHONE_MAIN_NOTE[lang if lang in agent.PHONE_MAIN_NOTE else 'en'].format(phone=first['span'])]

    def _gate1(self, turn, row, lang, project_id=None):
        """Step 1 of 2: the spec + the cost range, and the approve-spec control. No plan exists here."""
        held = self._open_question_instead_of_gate1(turn, row, lang, project_id)
        if held is not None:
            return held
        from ..intake import approval_flow as AF
        t, (lo, hi) = AF.text(lang), AF.cost_range(row.brief, self.plan_credits)
        # The owner, 2026-11-23 ("סוכן ... להפוך את המלל לתוצאה מעולה"): the summary leads with what the customer cares
        # about -- what the site is for, its parts, its content (the packages, the prices, "about us"), its look -- and
        # not with "font: Heebo", "dates: none" or "login: none", which stay in the brief and in the build.
        shown = row.brief.shown_values()     # without what the customer declined (goal, screens)
        items = [(k, {**row.brief.fields[k], 'value': shown.get(k, row.brief.fields[k].get('value'))})
                 for k in SUMMARY_FIELDS if k in row.brief.fields and shown.get(k, row.brief.fields[k].get('value'))]
        if row.brief.values().get('content_only') == 'yes':
            items.append(('content_only', row.brief.fields['content_only']))
        turn.gate = 'spec'
        turn.venice = {'agent': 'agent.venice', 'mode': 'understanding', 'stage': t['stage1'],
                       'cost_range_credits': [lo, hi]}
        # Michael 2026-11-10 condition 2: the fact canon is shown here and approved WITH the brief; an empty canon on a
        # business site is a visible warning (CANON_INCOMPLETE), never a silent pass.
        from .. import discovery as d
        canon = d.gate_canon(row.brief, lang)                                            # #335 (c)
        from ..fact_canon import pending_handle_samples
        samples = [n for _, n, _ in pending_handle_samples(d.customer_text(row.brief))]
        if samples:      # round 6 of #647: the reply opens only after this message; the stored message is the record
            turn.interpretation = {**(turn.interpretation or {}), d.GATE1_SAMPLES: samples}
        offer = d.window_offer(row.brief, lang)     # owner 2026-11-16: each window with its benefit, approve or reject
        turn.actions.append({'type': 'approve_spec', 'brief_revision': row.revision, 'brief_fingerprint': row.fingerprint,
                             'canon': {k: canon[k] for k in ('status', 'hash', 'facts')},
                             **({'windows': offer} if offer else {})})       # no offer, no key (an app has no windows)
        from .. import build_readiness as R
        later = set(d.deferred_items(row.brief))
        excluded = []
        said = set()
        for k in dict.fromkeys(d.customer_exclusions(row.brief)):      # 77: said in the spec the customer approves
            name = R.display_name(k, lang)
            if name in said:
                continue                                  # two parts of one thing (the 3D elements) are said once
            said.add(name)
            if lang == 'ar':
                excluded.append(f'لا يمكن بناء {name} بعد، لذلك سيُبنى الموقع بدونه' +
                                (' ويُسجَّل عندنا كخطوة لاحقة منفصلة.' if k in later else '.'))
            elif lang == 'he':
                excluded.append(f'את {name} עדיין אי אפשר לבנות, ולכן זה ייבנה בלעדיו' +
                                (' ונרשם אצלנו כהמשך נפרד.' if k in later else '.'))
            else:
                excluded.append(f'{name} is not available yet, so it is built without it' +
                                (' and noted as a separate later step.' if k in later else '.'))
        from .. import capability_dismissal as CD
        for k in CD.dismissed_keys(row.brief):             # 2026-12-21: what the customer removed with "I did not ask for this" / "בלי": said in the spec they approve
            name = R.display_name(k, lang)
            if k in CD.BUILT_IN:      # released, not removed: the product keeps its own (the same turn said both: second review of #979, 1)
                from . import chat_removal as CR
                excluded.append(CR.own_note(k, lang))
            elif name not in said:
                said.add(name)
                excluded.append(f'أزلتم {name} من الخطة، لذلك لن يُبنى.' if lang == 'ar' else
                                f'את {name} הסרתם מהתוכנית, ולכן זה לא ייבנה.' if lang == 'he' else
                                f'You removed {name} from the plan, so it is not built.')
                if k in CD.SECOND_TARGET:       # what they get instead, in the spec they approve
                    from . import chat_removal as CR
                    excluded[-1] += ' ' + CR.instead_note(lang)
        excluded += _game_storage_note(row.brief, lang)     # a saved season / a shared table: not built, said here
        excluded += _game_3d_note(row.brief, lang)          # a game asked in 3D: built in 2D, said here (the owner, 2026-12-20)
        excluded += _picture_notes(row.brief, lang)     # S1: a picture answer or its stated default, said here
        excluded += _lead_lines(row.brief, lang)        # V2 WIP-5: what came from the request itself, and the declared default
        # the owner's example (2026-11-23, "זה מה שנבנה"): the same parts as a card the screen shows in place of one
        # paragraph; the message below stays the record (spec_card.py)
        from .spec_card import card as spec_card
        from .. import game_look_choice as GLC
        look_row = [GLC.row(row.brief, lang)] if d.is_game(row.brief) and GLC.on(_TURN_ACCOUNT.get()) else []
        card = spec_card(
            stage=t['stage1'], lang=lang, excluded=excluded, canon_lines=list(canon['lines']),
            price=AF.range_line(lang, lo, hi), next_step=t['gate1'],
            rows=[_PRIVACY_ROW[lang if lang in _PRIVACY_ROW else 'en'] if k == 'content_only' else
                  (_short(k, lang), d._label(d.BY_ID[k], v['value'], lang) if k in d.BY_ID else str(v['value']),
                   v.get('confidence') == SAFE_CONFIDENCE) for k, v in items if 'value' in v] + look_row)
        turn.actions[-1]['card'] = card
        # the message says each detail once too: its summary is the card's rows, where a segment that repeats a
        # business detail word for word was already dropped (the detail stays in the canon line below)
        safe = _TXT[_L(lang)]['safe_suffix']
        summary = '; '.join(f"{r['label']}: {r['value']}" + (safe if r['default'] else '') for r in card['rows'])
        # the owner, 2026-11-26: what a bound leaves out of the customer's own page outline is said in the spec they
        # approve (page_outline.outline_notes), never only logged during the build
        from .. import page_outline as PO
        outline_said = PO.notes_message(PO.outline_notes(row.brief.prompt), lang)
        if outline_said:
            notices = list((turn.interpretation or {}).get('notices') or [])
            turn.interpretation = {**(turn.interpretation or {}),
                                   'notices': notices + [{'kind': 'outline_cut', 'message': m} for m in outline_said]}
        return [t['stage1'] + ' —', t['spec'].format(summary=summary or '—'), *excluded, *outline_said,
                *canon['lines'], *self._main_phone_note(row, lang), AF.range_line(lang, lo, hi), t['gate1']]

    def _plan(self, project_id, row):
        try:
            contract = C.build(row.brief)
        except C.ContractInvalid:
            return None, None, None
        plan = self.architect.plan(contract, budget_usd=self.budget_usd,
                                   status='PROPOSED' if row.complete else 'DRAFT', account_id=_TURN_ACCOUNT.get())
        saved = self.store.save_plan(project_id=project_id, brief_revision=row.revision,
                                     brief_fingerprint=row.fingerprint, plan=plan) if row.complete else None
        return plan, (saved or {}).get('id'), contract.to_dict()

    # --------------------------------------------------------------------- turn
    @_for_account
    def turn(self, *, project_id: str, account_id: str, message: str = '', answers: dict | None = None,
             request_key: str | None = None, lang: str | None = None, attachments: list | None = None,
             reading: dict | None = None) -> Turn:
        # the conversation agent is decided per account (OMNI_INTAKE_AGENT=accounts): every check of this turn --
        # here, in the interpreter's context, in the card limit -- reads the account set for this turn
        from ..intake import conversation_agent as agent
        # V2 WIP-0: OMNI_INTAKE_LEAD is read on every turn, for every account, before anything is written -- an unknown
        # value raises here, never a silent default
        L.mode()
        token = agent.for_account(account_id)
        scope = fc_scope = None
        led_scope = None
        try:
            FC.mode()      # the free-conversation flag is read on every turn too: an unknown value raises here, before anything is stored
            fc_scope = FC.enter(account_id)      # first: the conversation agent and V2's reading below both follow it
            led_scope = FC.enter_led(account_id)      # owner_led: the model leads this turn (intake/model_led.py)
            scope = L.enter(account_id)  # V2 WIP-1: the negation rules below read this turn's scope, not an account argument
            if FC.scoped():
                L.also_scoped()          # the free-conversation agent reads the request the way V2 does (explicit sentences are answers)
            return self._turn(project_id=project_id, account_id=account_id, message=message, answers=answers,
                              request_key=request_key, lang=lang, attachments=attachments, reading=reading)
        finally:
            if scope is not None:
                L.leave(scope)
            if led_scope is not None:
                FC.leave_led(led_scope)
            if fc_scope is not None:
                FC.leave(fc_scope)
            agent.release(token)

    def _turn(self, **kw) -> Turn:
        # the conversation's language, once, for the whole turn (review 2026-12-06): the customer's explicit choice, else the one stored
        # on the conversation, else the first request; the site-language default of the catalog reads it too (d.CONVERSATION_LANG)
        stored_messages = self.store.messages_for(kw['project_id'], limit=500)
        # a PICK: an explicit language that differs from the one this conversation already had (a first message has nothing to differ from)
        kw['picked'] = bool(stored_messages) and kw.get('lang') in LANG.LANGS and kw['lang'] != LANG.of_conversation(stored_messages, '', None)
        kw['lang'] = LANG.of_conversation(stored_messages, (kw.get('message') or '').strip()[:2000], kw.get('lang'))
        token = d.CONVERSATION_LANG.set(kw['lang'])
        try:
            return self._turn_in_language(**kw)
        finally:
            d.CONVERSATION_LANG.reset(token)

    def _turn_in_language(self, *, picked: bool = False, project_id: str, account_id: str, message: str = '', answers: dict | None = None,
              request_key: str | None = None, lang: str | None = None, attachments: list | None = None,
              reading: dict | None = None) -> Turn:
        message = (message or '').strip()
        # a message the store cannot keep whole is refused in words, never cut and never left to a database error: the
        # PostgreSQL column takes (store.DB_CONTENT_MAX, migration 053)
        limit = min(MAX_MESSAGE_CHARS, self.store.max_message_chars)
        if len(message) > limit:
            import logging
            logging.getLogger(__name__).warning('MESSAGE_TOO_LONG project=%s chars=%s limit=%s', project_id, len(message), limit)
            return Turn('too_long', lang, _TXT[_L(lang)]['too_long'].format(n=len(message), limit=limit))
        ctx = self.context(project_id) or {}
        row = self._collected(project_id, account_id, self.briefs.latest(project_id))
        site_before = (row.brief.fields.get('languages') or {}).get('value') if row is not None else None
        if picked and row is not None:
            row = self._site_follows_pick(project_id, account_id, row, lang)
        # `lang` was resolved once by `_turn` (language.py): the customer's explicit choice, else the language stored on the conversation
        T = _TXT[_L(lang)]
        shown = message or '; '.join(_label(d.BY_ID[q].field if q in d.BY_ID else q,
                                            v if v != d.DELEGATE else {'he': 'בחרו עבורי', 'ar': AR_.INLINE['choose_for_me']}.get(lang, 'choose for me'), lang)
                                     for q, v in (answers or {}).items())
        attachments = list(attachments or [])
        if attachments and not shown:
            shown = T['attached_shown'].format(n=T['images'](len(attachments)))
        if shown:
            # A quick-reply button is stored with its answers (not only its label), so the conversation can be
            # replayed exactly from the store on any server (_replayed_spec); no schema change (jsonb column).
            said_meta = {'conv_lang': lang, **({'attachments': [{'id': a['id'], 'kind': a['kind']} for a in attachments]} if attachments else {}),
                         **({'answers': dict(answers)} if answers and not message else {}),
                         # warehouse 128: this message is the customer's approval of a reading draft (approve_reading)
                         **({'reading_decision': dict(reading)} if reading else {})}
            # Founder 2026-10-28 (option b): a conversation that STARTS now is on the two-gate flow from its first
            # message -- an explicit, durable mark, not a creation date. A project that already has a brief or a
            # conversation keeps whatever flow it was on (EarlierProjectsKeepWorking).
            # The mark is repeated on every later customer message, so it stays inside any window a reader takes
            # (_bind_execution_plan reads the last 500 messages).
            recent = self.store.messages_for(project_id, limit=2)
            if (row is None and not recent) or any((m.get('interpretation') or {}).get('flow') == AF_FLOW for m in recent):
                said_meta['flow'] = AF_FLOW
            self.store.add_message(project_id=project_id, account_id=account_id, role='customer', content=shown,
                                   brief_revision=row.revision if row else None, request_key=request_key,
                                   interpretation=said_meta or None)
        intent = 'answer' if answers else classify_intent(message, has_version=bool(ctx.get('latest_version_id')),
                                                          has_brief=row is not None)
        if intent == 'recommend' and self.intake_mode(project_id,account_id).paid:
            intent='requirements'
        if (intent == 'approve' and FC.scoped() and row is not None and message and not answers and not ctx.get('latest_version_id')
                and d.is_game(row.brief) and d.pending(row.brief)):
            # review of #783, B-2: "תבנה" before any summary exists is no approval of anything; the build button is the summary's. Answered with
            # the same text for ever it was a loop with no bound (nothing was recorded as asked). It counts as a round without progress on the open
            # question: the same requirements path asks it again once, and closes it with a declared default the second time (see _lead_close).
            intent = 'requirements'
        # An explicit withdrawal refers only to a uniquely identified blocker
        # in the previous reply. Never guess which of several requirements to drop.
        if row and not answers and re.fullmatch(r'(?:אז\s+)?(?:תוותר|וותר|תוריד)\s+(?:על\s+)?זה(?:\s+כרגע)?[.!? ]*|'
                                               r'(?:skip|remove|drop)\s+(?:that|it)(?:\s+for now)?[.!? ]*', message, re.I):
            previous = [m for m in self.store.messages_for(project_id, limit=6) if m.get('role') == 'assistant']
            last_blocked = (previous[-1].get('interpretation') or {}).get('blocked') if previous else None
            blockers = [f for f in self._feasibility(row).get('findings', [])
                        if f['outcome'] in (F.BLOCKED, F.UNSUPPORTED, F.UNKNOWN)]
            if last_blocked and len(blockers) == 1 and blockers[0]['item'].startswith('sign-in'):
                answers = {'login': 'none'}
                intent = 'answer'
        # the owner's live test, 2026-11-30: a customer who answers the "can't be built" question IN CHAT ("בלי זה", "תבנו בלי
        # המפה") gets the same effect as the button -- the chat is the editor, nothing to edit. It is recorded as the
        # customer's own answer for the item(s) the gate named, and the summary that follows says it.
        items: list[str] = []
        if row and not answers and message:
            prev = [m for m in self.store.messages_for(project_id, limit=6) if m.get('role') == 'assistant']
            asked = bool(prev) and 'unavailable' in ((prev[-1].get('interpretation') or {}).get('asked') or ())
            items, later = _chat_declines(row, message, asked)
            meta = (prev[-1].get('interpretation') or {}) if prev else {}
            if asked and meta.get('blocked'):      # #753: the reply to "payments are not available yet; build without them?"
                clear, more_later = _blocked_declines(message, d.pending_unavailable(row.brief), alone=list(meta.get('asked') or ()) == ['unavailable'])
                items = list(dict.fromkeys([k for k in items if k not in _BLOCKED_CAP.values()] + clear))
                later = later or more_later
            if items:
                answers = {'unavailable': ('add_later' if later else 'build_without') + '@' + ','.join(items)}
                intent = 'answer'
            back = [] if items or d._csv(row.brief, 'led_not_built') else _asks_back(message, d.customer_exclusions(row.brief))
            if back:           # they changed their mind: the item is asked for again, and what is not available yet is said again
                again = d.Brief.from_dict(json.loads(json.dumps(row.brief.to_dict())))
                for hint in ('declined', 'deferred'):
                    again.hints[hint] = ','.join(k for k in d._csv(again, hint) if k not in back)
                again.fields.pop('unavailable', None)
                row = self.briefs.save(project_id=project_id, account_id=account_id, brief=again, expected_revision=row.revision)
                intent = 'requirements'
        # the owner, 2026-12-21: "תבנה בלי" in the chat is the plan screen's "I did not ask for this" button (chat_removal.py): the same removal,
        # decided by words alone (no model, no charge), after the old answer to the gate's question had its turn above
        removal_said = None
        _OFFER.set(None)
        _BLOCK.set(None)
        _GONE.set(None)
        without_said = None
        if items and message:      # a release sentence answered "build without it?": said plainly, by name, before anything else
            from . import chat_removal as CR
            plain = CR._plain_removal(message.strip())
            if CR.RELEASE.fullmatch(plain) or CR.GO_ON.fullmatch(plain):
                without_said = CR.without_note(items, lang)
        if row and (not answers or items) and message and not attachments:
            # the release is read FIRST, before the approval path and before any other reader: the stored question's answer, or a whole order
            removed = (self._words_release(project_id, account_id, row, message, lang) if not items
                       else self._chat_removal(project_id, account_id, row, message, lang, decided=answers))
            if removed is not None:
                row, removal_said = removed
                if not items:
                    answers, message, intent = {'unavailable': 'wait'}, '', 'answer'     # 'wait' decides nothing: the turn goes on as the spec of the new revision
        if attachments and not message and not answers:
            intent = 'attachment'
        led_alone = intent == 'attachment' and self._led_typed(project_id, message, answers, attachments, alone=True)    # a picture alone, led
        if intent == 'attachment' and not led_alone and row is not None and not ctx.get('latest_version_id') and _bindable_images(attachments):
            intent = 'requirements'   # an image alone, before anything was built, is part of the request: never dropped
        # own_pictures: after a version exists, pictures with words are a change, however the words are classified
        if ctx.get('latest_version_id') and message and intent in ('requirements', 'attachment') and _bindable_images(attachments):
            from ..own_pictures import enabled as own_enabled, website as own_website
            if own_enabled(account_id) and own_website(row.brief if row is not None else None):
                intent = 'modify'
        # the customer's pictures at the places they name (own_pictures.py), before a first version exists
        from ..own_pictures import turn_unbounded
        turn_unbounded()
        own = None if answers or ctx.get('latest_version_id') else \
            self._own_pictures_read(project_id, account_id, row, message, attachments, request_key)
        _OWN_CLAIMED.set(frozenset(own['claimed']) if own else frozenset())
        turn = Turn(intent, lang, '')
        if own and row is not None:                      # saved first: the normal turn reads the brief with its pictures
            row = self._own_pictures_record(project_id, account_id, row, own, lang)
        if intent == 'attachment':
            turn.brief_row = row
            turn.reply = T['attached_only'].format(n=T['images'](len(attachments)))
            if led_alone:
                # a picture alone in a led conversation (the owner, 2026-12-19): the model reads it and answers; the fixed "no analysis yet" text is
                # not said (it was false once the picture had a reading)
                turn = self._led_picture_alone(project_id, account_id, row, lang, T, attachments, request_key)
            self._keep_none_waits(turn, project_id, account_id, row, intent, lang)
        elif intent in ('answer', 'requirements'):
            turn = self._requirements(project_id, account_id, row, message, answers or {}, request_key, lang, T, attachments)
            removal_said = ' '.join(x for x in (without_said, removal_said) if x) or None
            if removal_said:
                if not any((a or {}).get('type') == 'approve_spec' for a in turn.actions or []):      # the button is promised only where it is
                    from . import chat_removal as CR
                    removal_said = CR.without_button(removal_said, lang)
                turn.reply = removal_said + '\n\n' + (turn.reply or '')
            proposal = _PROPOSAL.get()
            _PROPOSAL.set(None)
            asks_change = turn.keep_none in ('ask', 'again')
            stated_then = KN.stated(row.brief) if row is not None else None
            if asks_change:
                proposal = [('personal_data', 'no')]        # one question, about the change itself; nothing else is asked with it
            if proposal:
                # fail-closed: the words only PROPOSED a sensitive value; this turn says it back as one question
                # (warehouse 122: every value the brief stated is in that one question, with one "yes")
                from ..intake import conversation_agent as agent
                turn.reply = agent.confirm_questions(proposal, lang)
                released_now = asks_change and bool(_GONE.get()) and bool(removal_said)
                if released_now:        # a part was released beside the open question: said by name above it; the question is asked as it was
                    from . import chat_removal as CR
                    turn.reply = CR.without_button(removal_said, lang) + '\n\n' + KN.question('ask', lang)
                elif asks_change:
                    turn.reply = KN.question(turn.keep_none, lang)
                    if stated_then is not None and KN.stated(turn.brief_row.brief) != stated_then:
                        turn.reply = KN.noted(lang) + '\n\n' + turn.reply       # what else the message said is in the brief
                turn.questions, turn.asked_in_words, turn.blocked = [], [], []
                turn.actions = [a for a in turn.actions if a['type'] not in ('approve_spec', 'show_plan', 'edit_requirements',
                                                                              'open_requirements')]
                turn.gate = None
                asked_field = ((turn.gaps or {}).get('question') or {}).get('field')
                if asked_field and asked_field not in {f for f, _ in proposal}:
                    # the question the detector chose is not in this reply: the stored turn must not say it was asked
                    # (`gap_field`, read by _replayed_spec), or the customer's "yes" to THIS question settles that field
                    # too; and a required page field it marked asked is un-marked (warehouse 144, the same defect)
                    gone = self._unmark_listed(turn.brief_row.brief, turn.gaps)
                    if turn.gaps.get('page_marked'):
                        gone = d.unnote_page_asked(turn.brief_row.brief, turn.gaps['page_marked']) or gone
                    turn.gaps = {**turn.gaps, 'question': None, 'page_marked': None, 'page_marked_with': []}
                    if gone:
                        turn.brief_row = self.briefs.save(project_id=project_id, account_id=account_id,
                                                          brief=turn.brief_row.brief, expected_revision=turn.brief_row.revision)
                confirm = {'field': proposal[0][0], 'value': proposal[0][1]}   # a confirmation asks nothing else
                if len(proposal) > 1:
                    confirm['also'] = [{'field': f, 'value': v} for f, v in proposal[1:]]
                if asks_change:
                    confirm['change'] = 1 if turn.keep_none == 'ask' else 2          # how many times it was asked
                    if released_now:                         # a release order is no answer to this question: it is not counted as one
                        confirm['change'] = (self._pending_confirm(project_id) or {}).get('change') or confirm['change']
                    self._keep_none_unsummarised(turn)
                turn.interpretation = {**{k: v for k, v in (turn.interpretation or {}).items() if k != 'contract_asked'},
                                       'confirm': confirm}
            else:
                self._say_still_open(turn, project_id, lang)
                if turn.keep_none:
                    turn.reply = '\n\n'.join(x for x in (KN.said(turn.keep_none, lang), turn.reply) if x)
        else:
            turn.brief_row = row
            if row is not None:
                turn.plan, turn.plan_id, turn.contract = self._approved_plan(project_id, row)
            turn.reply = self._answer(intent, row, turn.plan, ctx, message, T, lang)
            blocked_now = (self._admission_block(project_id, row, lang)
                           if intent == 'approve' and turn.plan and turn.plan.get('executable') and row and row.complete
                           else None)
            if blocked_now:                                # 79: "approve" never gets a button the banner refuses
                turn.reply = blocked_now
            elif intent == 'approve' and turn.plan and turn.plan.get('executable') and row and row.complete:
                turn.actions.append({'type': 'approve_build', 'brief_revision': row.revision,
                                     **({'cost': turn.plan['spec_gate']['cost']} if 'spec_gate' in turn.plan else {})})
            elif intent == 'approve' and row is not None and row.complete and not self._spec_ok(project_id, row) \
                    and self._feasibility(row).get('buildable'):
                from ..intake import approval_flow as AF
                turn.reply = ' '.join([AF.text(lang)['gate1_needed']] + self._gate1(turn, row, lang))
            if intent == 'modify':
                turn.actions.append({'type': 'confirm_modification', 'version_id': ctx.get('latest_version_id'),
                                     'request': message,
                                     **({'attachment_ids': [a['id'] for a in attachments]} if attachments else {})})
            self._keep_none_waits(turn, project_id, account_id, row, intent, lang)
            if row is not None and intent != 'attachment':
                turn.questions = intake_agent.apply(row.brief, DeterministicInterpreter().interpret('', row.brief),
                                                    infer_defaults=False).asked if intent == 'missing' else []
        if own:                                          # what was understood of the pictures is said beside the turn's reply
            attachments = self._own_pictures_say(turn, project_id, account_id, own, lang, attachments)
        _OWN_CLAIMED.set(frozenset())
        if attachments and intent != 'modify':
            # say only what really happened to the image (2026-11-15: "it goes with the change as context" was said
            # while the image went nowhere). The context note stays for a change to a built version only.
            T = {**T, 'attached_note': T['attached_bound' if intent in ('answer', 'requirements')
                                         and _bindable_images(attachments) else 'attached_kept']}
        if attachments and intent != 'attachment':
            self._label_carries_its_question(turn, lang)          # before the note: after it, a label with no question is no longer the last words
            turn.reply = (turn.reply + ' ' + T['attached_note'].format(n=T['images'](len(attachments)))).strip()
            unread = ML.unread_note(attachments, lang) if getattr(turn, 'led', False) else ''
            if unread:                    # a picture with no reading is said so by the platform, whatever the model wrote
                turn.reply = (turn.reply + ' ' + unread).strip()
        if turn.blocked and turn.plan is None:              # blocked before gate 1: edit the spec (there is no plan)
            if not any(a['type'] in ('edit_requirements', 'open_requirements') for a in turn.actions):
                turn.actions.append({'type': 'edit_requirements', 'brief_revision': turn.brief_row.revision})
        elif turn.brief_row and not (turn.plan or {}).get('executable', True):
            for action in ({'type': 'show_plan', 'brief_revision': turn.brief_row.revision},
                           {'type': 'edit_requirements', 'brief_revision': turn.brief_row.revision}):
                if not any(a['type'] == action['type'] for a in turn.actions):
                    turn.actions.append(action)
        self._join_picture_to_facts(turn, project_id, lang)
        self._offer_sketch(turn, project_id, account_id, ctx)
        self._label_carries_its_question(turn, lang)
        turn.reply = self._not_repeated(project_id, turn, T)
        if L.scoped():
            turn.reply = self._lead_consistent(turn)
        if FC.scoped() and not getattr(turn, 'led', False):      # a led turn's reply is the model's own: the writer is not used
            self._fc_finish(project_id, turn, lang, message, row.revision if row is not None else None,
                            self._stated(row.brief) if row is not None else None, request_key)      # the agent's last word on this reply
        # S2d: decided here, on the final value against the value before the pick: a pick together with words that set the site language
        # (the same message) must not announce a language the site does not have
        final = self.briefs.latest(project_id)
        site_after = (final.brief.fields.get('languages') or {}).get('value') if final is not None else None
        if picked and lang in _SITE_LANG_NOW and site_after in _SITE_LANG_NAME and site_after != site_before:
            turn.reply = (_SITE_LANG_NOW[lang].format(language=_SITE_LANG_NAME[site_after]) + '\n\n' + turn.reply).strip()
        shown = [q.id for q in turn.questions] + list(getattr(turn, 'asked_in_words', None) or ())
        if turn.brief_row is not None and set(shown) & set(OPEN_TOPIC['en']) and self._words_only():
            turn.interpretation = {**(turn.interpretation or {}), 'asked_when': self._decision_stamps(turn.brief_row.brief)}
        paid = turn.reservation_id is not None
        usage = (self._conversation_usage(project_id, account_id)
                 if paid or (turn.interpretation or {}).get('limit') else None)
        self.store.add_message(project_id=project_id, account_id=account_id, role='assistant', content=turn.reply,
                               brief_revision=turn.brief_row.revision if turn.brief_row else None,
                               interpretation={'intent': turn.intent, **(turn.interpretation or {}),
                                               **self._stored_release(turn.reply, lang),
                                               'asked': [q.id for q in turn.questions]
                                                        + list(getattr(turn, 'asked_in_words', None) or ()),
                                               # R1/8.6: every time the system asks the persistence decision it is
                                               # counted (the frozen-run report reads it as systemAskedDecisions)
                                               **({'decision_asked': {'field': 'persistence', 'trigger':
                                                   'stale' if (turn.brief_row and (turn.brief_row.brief.hints or {})
                                                               .get('persistence_stale')) else 'discovery'}}
                                                  if any(q.id == 'content_only' for q in turn.questions) else {}),
                                               # the detector's own question, stored for the replay (_replayed_spec):
                                               # `asked` holds catalog ids only and misses a detector-only field
                                               'gap_field': ((turn.gaps or {}).get('question') or {}).get('field'),
                                               'explained': bool(getattr(turn, 'explained', False)),
                                               'actions': turn.actions, 'plan_id': turn.plan_id,
                                               **({'gate': turn.gate} if getattr(turn, 'gate', None) else {}),
                                               **({'blocked': turn.blocked} if getattr(turn, 'blocked', None) else {}),
                                               **({'unsupported': turn.unsupported} if turn.unsupported else {}),
                                               **({'venice': turn.venice} if getattr(turn, 'venice', None) else {}),
                                               # V2 WIP-0 (OMNI_INTAKE_LEAD=owner, the owner's account only): the meter;
                                               # off, the stored message is exactly main's
                                               **({'lead': self._lead_meter(project_id, turn)} if L.active(account_id) else {}),
                                               # owner 2026-11-18: tokens and cost per conversation, stored with the
                                               # message (server side; Turn.to_dict does not send it to the browser)
                                               **({'usage': usage} if usage else {})},
                               interpreter=(turn.interpretation or {}).get('interpreter', 'deterministic'),
                               cost_usd=turn.cost_usd, request_key=request_key,
                               cost_state=turn.cost_state if paid else None, reservation_id=turn.reservation_id)
        return turn

    def _own_pictures_read(self, project_id, account_id, row, message, attachments, request_key) -> dict | None:
        """What this message says about the customer's own pictures and their places, or None (nothing about that).
        Places are read from the customer's own words. Code decides only a click or an exact name; the rest is the one
        model call, verified (own_pictures.py). The normal turn always runs as well."""
        from .. import own_pictures as OP
        if not OP.enabled(account_id):
            return None
        assets = row.brief.assets if row is not None else {}
        pending = assets.get(OP.PENDING_KEY)
        metas = _bindable_images(attachments)
        if not (metas or pending and message) or metas and any(m.get('kind', 'image') != 'image' for m in attachments):
            return None
        # every message the customer wrote, not only the lines the brief keeps: a list sent in a later message is a list of places too
        said = [m['content'] for m in self.store.messages_for(project_id, limit=500) if m.get('role') == 'customer']
        if not OP.website(row.brief if row is not None else None, [*said, message][0]):
            return None                                      # websites only: before any brief, the first request says it
        places = OP.brief_places('\n'.join([*([d.customer_text(row.brief)] if row is not None else []), *said, message]))
        spent: dict = {}
        OP.turn_begins()                                     # the reading and the reply share one deadline
        choose = OP.chooser(self._interpreter(project_id, account_id, request_key), account_id=account_id,
                            project_id=project_id, spent=spent, wait_seconds=OP.reading_seconds())
        own = {'spent': spent, 'groups': [], 'unsure': [], 'cancel': False, 'left': False, 'asked': 1,
               'choices': [p['name'] for p in places], 'mode': 'background' if OP.background(message) else 'picture',
               'quote': message[:200]}
        if metas:
            got = OP.read(message, len(metas), places, choose)
            if not got['groups'] and not got['unsure']:
                return None                                      # not about where they go: the normal turn has them
            own['metas'] = [{k: m.get(k) for k in OP.META} for m in metas]
            own['claimed'] = {own['metas'][n - 1]['id'] for g in got['groups'] for n in g['pictures']} \
                | {own['metas'][n - 1]['id'] for n in got['unsure']}
            own.update(groups=got['groups'], unsure=got['unsure'])
            if got['candidates']:
                own['choices'] = [p['name'] for p in got['candidates']]
            waiting = [m for m in (pending or {}).get('metas', ()) if m['id'] not in {x['id'] for x in own['metas']}]
            if waiting and own['unsure']:                        # an open question's pictures are asked about too
                own['unsure'] += range(len(own['metas']) + 1, len(own['metas']) + len(waiting) + 1)
                own['metas'] += waiting
            elif waiting:
                own['keep'] = True
            return own
        count = len(pending['metas'])
        own.update(metas=pending['metas'], claimed=set(), choices=pending['choices'], mode=pending['mode'],
                   quote=pending['quote'])
        everything = list(range(1, count + 1))
        hit = OP.answer_of(message, pending['choices'], places)
        if hit and hit.get('cancel'):
            own['cancel'] = True
        elif hit and hit.get('no'):                           # "no" to the one place offered: the whole list
            full = [p['name'] for p in places]                # the refused one is all there is: never the same question again
            own.update(unsure=everything, choices=[] if full == pending['choices'] else full, asked=pending['asked'])
        elif hit:
            own['groups'] = [{'pictures': everything, 'mode': pending['mode'], 'quote': pending['quote'], **hit}]
        else:
            if choose is None:
                return None                                      # not a click: the question stays as it is
            got = OP.read(message, count, places, choose, open_question=True,
                          asked=pending['choices'][0] if len(pending['choices']) == 1 else None)
            if got['cancel']:
                own['cancel'] = True
            elif got['rest'] is None or not (got['groups'] or got['unsure']):
                return None                                      # about something else (or no usable reading)
            else:
                own['groups'] = [{**g, 'mode': pending['mode'] if g['mode'] == 'picture' else g['mode']} for g in got['groups']]
                own['unsure'] = got['unsure']
                if own['unsure']:
                    own['asked'] = pending['asked'] + 1
                    own['left'] = pending['asked'] >= 2          # asked twice already: said once, and not asked again
        return own

    def _own_pictures_record(self, project_id, account_id, row, own, lang):
        """The places into the brief, and the open question (or its end)."""
        from .. import own_pictures as OP
        brief = d.Brief.from_dict(json.loads(json.dumps(row.brief.to_dict())))
        OP.record(brief.assets, own['metas'], own['groups'])
        if own['unsure']:                                    # it stays waiting: a picture is never dropped unsaid
            brief.assets[OP.PENDING_KEY] = {'metas': [own['metas'][n - 1] for n in own['unsure']], 'choices': own['choices'],
                                            'quote': own['quote'], 'mode': own['mode'], 'asked': own['asked']}
        elif not own.get('keep'):
            brief.assets.pop(OP.PENDING_KEY, None)
        if (brief.assets.get('image') or {}).get('id') in own['claimed']:
            brief.assets.pop('image')
        own['recorded'] = True
        return self.briefs.save(project_id=project_id, account_id=account_id, brief=brief, expected_revision=row.revision)

    def _own_pictures_say(self, turn, project_id, account_id, own, lang, attachments) -> list:
        """Beside the turn's own reply: where each picture went, or the one question with its buttons. Returns the
        attachments the reply still has to speak of."""
        from .. import own_pictures as OP
        row, late = turn.brief_row, False
        if row is not None and not own.get('recorded'):          # the first message: the turn made the brief
            if not OP.website(row.brief):
                return attachments
            turn.brief_row = row = self._own_pictures_record(project_id, account_id, row, own, lang)
            late = True
        spent = own['spent']
        if spent.get('reservation_id') and not turn.reservation_id:
            turn.reservation_id, turn.cost_usd, turn.cost_state = spent['reservation_id'], spent.get('cost_usd'), spent['cost_state']
        turn.led = True                                  # the platform's words stand: no model rewrites the question
        lines = []
        if own['groups']:
            lines.append(OP.said(lang, own['groups']))
        if own['cancel']:
            lines.append(OP._t(lang)['cancelled'])
        elif own['unsure']:
            partly = len(own['unsure']) < len(own['metas'])
            lines.append(OP._t(lang)['left'] if own['left'] else           # asked twice: not asked again, kept
                         OP.question(lang, len(own['unsure']), own['choices'], own['unsure'] if partly else None))
            turn.actions += [{'type': 'picture_place', 'choice': c}              # the same choice as buttons, and a way out
                             for c in [*own['choices'][:OP.SHOWN], OP.cancel_words(lang)]]
        turn.reply = '\n\n'.join(x for x in (turn.reply, *lines) if x)
        # a changed request is approved again: a button offered before the pictures joined it is for another request
        stale = late and turn.gate == 'spec'
        if stale:
            turn.actions, turn.gate = [a for a in turn.actions if a.get('type') != 'approve_spec'], None
        if row is not None and (own['groups'] or stale) and row.complete and turn.gate != 'spec' \
                and self._feasibility(row).get('buildable'):
            turn.reply = ' '.join([turn.reply, *self._gate1(turn, row, lang)])
        return [a for a in attachments or () if a.get('id') not in own['claimed']]

    def _lead_meter(self, project_id: str, turn) -> dict:
        """V2 WIP-0: what this reply shows (the same keys the stored message gets), counted with every earlier reply of
        the conversation (intake/lead.record). Measures only; the reply is already final."""
        current = {**(turn.interpretation or {}),
                   'asked': [q.id for q in turn.questions] + list(getattr(turn, 'asked_in_words', None) or ()),
                   'gap_field': ((turn.gaps or {}).get('question') or {}).get('field'),
                   'blocked': list(getattr(turn, 'blocked', None) or ())}
        return L.record(self.store.messages_for(project_id, limit=LEAD_READ_LIMIT), current, read_limit=LEAD_READ_LIMIT)

    def _offer_sketch(self, turn, project_id: str, account_id: str, ctx: dict) -> None:
        """S6.3: when a direction sketch is ready and its direction is new, the reply carries the action `direction_sketch`.
        This only OFFERS: it renders nothing, calls no model and writes nothing but the reason in the stored message, and
        a failure of any kind leaves the turn exactly as it was (the card's own route does the rest)."""
        if turn.brief_row is None:
            return
        try:
            from ..direction_sketch import offer as O
            build = ctx.get('latest_build') or {}
            found = O.offer(turn.brief_row, account_id=account_id, has_version=bool(ctx.get('latest_version_id')),
                            has_open_build=str(build.get('status') or '').lower() in ('queued', 'running'),
                            messages=lambda: self.store.messages_for(project_id, limit=200))
            if found['action'] is not None:
                turn.actions.append(found['action'])
            if found['record']:
                turn.interpretation = {**(turn.interpretation or {}), 'sketch': found['record']}
        except Exception as exc:               # never into the turn
            logging.getLogger(__name__).error('SKETCH_OFFER_FAILED %s: %s', type(exc).__name__, str(exc)[:200])

    # ------------------------------------------------------------- gate 1 -> plan -> verifier -> gate 2
    @_for_account
    @_in_lead_scope
    def approve_spec(self, *, project_id: str, account_id: str, brief_fingerprint: str, request_key: str | None = None,
                     lang: str | None = None, canon_ack: bool = False, windows: dict | None = None) -> Turn:
        """Gate 1: the customer approves THIS spec (by fingerprint). Only now is a plan made; the separate verifier
        checks it before the customer sees it; then gate 2 shows the exact cost next to the range said earlier."""
        from ..intake import approval_flow as AF
        row = self._collected(project_id, account_id, self.briefs.latest(project_id))
        lang = LANG.of_conversation(self.store.messages_for(project_id, limit=500), '', lang)
        t, T = AF.text(lang), _TXT[_L(lang)]
        turn = Turn('approve_spec', lang, '', row)
        shown = {'he': AF.CONFIRM_BUTTON['he'], 'ar': 'وافقت على المواصفات'}.get(lang, AF.CONFIRM_BUTTON['en'])
        current = row is not None and row.complete and brief_fingerprint == row.fingerprint
        feasible = current and self._feasibility(row).get('buildable')
        settled = self._picture_default(project_id, account_id, row) if feasible else None
        if settled is not None:              # S1: asked its limit -- the default is recorded and shown as a new spec
            row, current, feasible = settled, False, False
            turn.brief_row = row
        if feasible and self._contract_open(row):
            # b5: an approve button from an earlier turn, for a spec whose contract still asks: the question, not a plan
            feasible = False
        # Michael 2026-11-10 condition 3: a shown warning is read like noise. An incomplete fact canon (a business site
        # with no phone and no address) is approved only when the customer ticked the box that says so.
        if feasible and not canon_ack:
            if d.gate_canon(row.brief, lang)['status'] == 'CANON_INCOMPLETE':                # #335 (c)
                turn.reply = ' '.join([T['canon_ack']] + self._gate1(turn, row, lang))
                return self._finish(project_id, account_id, turn, request_key)
        if feasible and canon_ack and d.missing_facts(row.brief)[0]:
            # Michael 2026-11-13: the tick is recorded -- exactly which facts the customer gave up. Only a recorded
            # waiver puts the omit line in the spec. The waiver is part of the spec, so the approval binds to the
            # fingerprint that includes it.
            brief = d.Brief.from_dict(json.loads(json.dumps(row.brief.to_dict())))
            turn.waived = d.waive_missing(brief)
            row = self.briefs.save(project_id=project_id, account_id=account_id, brief=brief,
                                   expected_revision=row.revision, request_key=None)
            turn.brief_row = row
        if feasible and windows:
            # owner 2026-11-16: the windows the customer approved or rejected on the approval screen are part of the
            # spec (an approved one is built and gated, a rejected one is not built), so the approval binds to the
            # fingerprint that includes them -- the same way as the waiver above.
            brief = d.Brief.from_dict(json.loads(json.dumps(row.brief.to_dict())))
            if d.decide_windows(brief, windows):
                row = self.briefs.save(project_id=project_id, account_id=account_id, brief=brief,
                                       expected_revision=row.revision, request_key=None)
                turn.brief_row = row
        flow = {'flow': AF.FLOW} if any((m.get('interpretation') or {}).get('flow') == AF.FLOW
                                        for m in self.store.messages_for(project_id, limit=2)) else {}
        pending = MR.pending_drafts(self._messages(project_id)) if feasible else []
        if pending:
            # warehouse 128: a draft read from the customer's file waits for their decision. Nothing is approved and no
            # plan is made until they approve it (it enters the request) or discard it -- the same rule build admission
            # applies (approval_flow.spec_invalid_reason).
            self.store.add_message(project_id=project_id, account_id=account_id, role='customer', content=shown,
                                   brief_revision=row.revision, request_key=request_key,
                                   interpretation={'spec_approval_refused': brief_fingerprint,
                                                   'reason': 'reading_draft_pending', **flow})
            turn.reply = MR.text(lang)['pending']
            turn.actions = MR.actions(pending[-1])
            return self._finish(project_id, account_id, turn, request_key)
        self.store.add_message(project_id=project_id, account_id=account_id, role='customer', content=shown,
                               brief_revision=row.revision if row else None, request_key=request_key,
                               interpretation={**({'spec_approved': row.fingerprint} if feasible else
                                                  {'spec_approval_refused': brief_fingerprint}),
                                               # the facts the customer gave up with this approval (the ticked box)
                                               **({'waived': list(turn.waived)} if getattr(turn, 'waived', None) else {}),
                                               **flow})
        if not current or not feasible:        # never plan for a spec the customer did not see as it is now
            if row is None:
                turn.reply = T['nothing']
            elif not row.complete:
                pend = [q.text(lang) for q in d.pending(row.brief)]
                turn.reply = T['approve_not_ready'] + ' ' + '; '.join(pend[:4] or ['—'])
            elif not self._feasibility(row).get('buildable'):
                blocked = [f for f in self._feasibility(row).get('findings', [])
                           if f['outcome'] in (F.BLOCKED, F.UNSUPPORTED, F.UNKNOWN)]
                turn.reply = self._blocked_reply(blocked, lang)
            else:
                held = self._open_question_instead_of_gate1(turn, row, lang) if current else None
                turn.reply = ' '.join(held if held is not None else [t['stale']] + self._gate1(turn, row, lang))
            return self._finish(project_id, account_id, turn, request_key)

        contract = C.build(row.brief)
        cached = self.store.plan_for(project_id, row.fingerprint)

        def make_plan(corrective=False):
            # a plan of a rollout-gated family (a game) is made for the rollout of its moment: not reused, asked again
            if cached is not None and not corrective and cached['plan'].get('product_family') not in ROLLOUT_GATED:
                return cached['plan']
            return self.architect.plan(C.build(row.brief), budget_usd=self.budget_usd, status='PROPOSED',
                                       account_id=_TURN_ACCOUNT.get())
        plan, record = AF.verified_plan(make_plan, row.brief, row.fingerprint)
        lo_hi = AF.cost_range(row.brief, self.plan_credits)
        parts = [t['stage2'] + ' —']
        turn.venice = {'agent': 'agent.venice', 'mode': 'planning', 'stage': t['stage2'], 'cost_range_credits': list(lo_hi)}
        turn.interpretation = {'verification': record}
        if plan is None:                       # the customer never sees a plan the verifier refused
            parts.append(t['refused'].format(what='; '.join(record.get('remaining') or record['problems'])[:400]))
            turn.actions.append({'type': 'edit_requirements', 'brief_revision': row.revision})
            turn.reply = ' '.join(parts)
            return self._finish(project_id, account_id, turn, request_key)
        cmp = AF.compare(lo_hi, self.credits)
        plan = {**plan, AF.GATE_KEY: {'approved_fingerprint': row.fingerprint, 'verification': record, 'cost': cmp}}
        saved = self.store.save_plan(project_id=project_id, brief_revision=row.revision,
                                     brief_fingerprint=row.fingerprint, plan=plan)
        turn.plan, turn.plan_id, turn.contract = plan, saved.get('id'), contract.to_dict()
        parts.append(t['planned'])
        if record['corrected']:
            parts.append(t['fixed'].format(what='; '.join(record['problems'])[:400]))
        blocked_by_admission = self._admission_block(project_id, row, lang) if plan.get('executable') else None
        if blocked_by_admission:
            parts.append(blocked_by_admission)
            turn.actions += [{'type': 'show_plan', 'brief_revision': row.revision},
                             {'type': 'edit_requirements', 'brief_revision': row.revision}]
        elif plan.get('executable'):
            parts.extend(AF.budget_lines(cmp, lang, plan.get('complexity')))
            parts.append(t['gate2'])
            turn.actions += [{'type': 'show_plan', 'brief_revision': row.revision},
                             {'type': 'approve_build', 'brief_revision': row.revision, 'cost': cmp}]
        else:
            blocked = [f for f in plan['feasibility'].get('findings', []) if f['outcome'] in (F.BLOCKED, F.UNSUPPORTED, F.UNKNOWN)]
            parts.append(self._blocked_reply(blocked, lang))
            turn.actions += [{'type': 'show_plan', 'brief_revision': row.revision},
                             {'type': 'edit_requirements', 'brief_revision': row.revision}]
        turn.reply = ' '.join(parts)
        return self._finish(project_id, account_id, turn, request_key)

    # ------------------------------------------------------------- warehouse 128: input by image and voice
    def _customer_says(self, project_id, account_id, row, content, meta, request_key):
        """A customer message of a reading step whose content is a platform LABEL ("📎 a handwritten note", "I approved
        the draft"), not the customer's words: marked so that no new brief starts from it and no replay hears it. The
        two-gate flow mark is carried like on every customer message."""
        meta = {**meta, 'label': True}
        recent = self.store.messages_for(project_id, limit=2)
        if (row is None and not recent) or any((m.get('interpretation') or {}).get('flow') == AF_FLOW for m in recent):
            meta = {**meta, 'flow': AF_FLOW}
        self.store.add_message(project_id=project_id, account_id=account_id, role='customer', content=content,
                               brief_revision=row.revision if row else None, request_key=request_key,
                               interpretation=meta)

    def read_attachment(self, *, project_id: str, account_id: str, attachment: dict, data: bytes, purpose: str,
                        reader, lang: str | None = None, request_key: str | None = None) -> Turn:
        """The customer's stored file is read and becomes a DRAFT they see (an assistant message): never the brief,
        never a build. A reading that fails is one sentence in their language with the next action."""
        MR.check_purpose(purpose)
        row = self.briefs.latest(project_id)
        lang = MR.check_lang(LANG.of_conversation(self.store.messages_for(project_id, limit=500), '', lang))
        evidence = {'id': str((attachment or {}).get('id') or ''), 'kind': str((attachment or {}).get('kind') or ''),
                    'sha256': str((attachment or {}).get('sha256') or '')}
        self._customer_says(project_id, account_id, row, MR.text(lang)['uploaded'][purpose],
                            {'attachments': [{'id': evidence['id'], 'kind': evidence['kind']}],
                             'reading_request': {'purpose': purpose, 'attachment_id': evidence['id'],
                                                 'sha256': evidence['sha256']}}, request_key)
        try:
            source = MR.source_of(purpose, attachment, data)
            answer = MR.read(reader, purpose, data, source['mime'])
            draft = MR.draft_from_reading(purpose, answer, source=source, lang=lang,
                                          reader=getattr(reader, 'name', type(reader).__name__))
        except MR.ReadingFailed as exc:
            logging.getLogger(__name__).warning('MEDIA_READING_NOT_DRAFTED project=%s purpose=%s code=%s detail=%s',
                                                project_id, purpose, exc.code, exc.detail)
            turn = Turn('reading_failed', lang, MR.failure_sentence(exc.code, purpose, lang), row)
            turn.interpretation = {'reading_failed': {'code': exc.code, 'purpose': purpose, 'detail': exc.detail[:300],
                                                      'attachment_id': evidence['id'], 'sha256': evidence['sha256']}}
            return self._finish(project_id, account_id, turn, request_key)
        turn = Turn('reading_draft', draft['language'], MR.draft_reply(draft), row)
        turn.actions = MR.actions(draft)
        turn.interpretation = {'reading_draft': draft}
        return self._finish(project_id, account_id, turn, request_key)

    def _reading_decided(self, project_id, account_id, draft_fingerprint, request_key, lang):
        messages = self._messages(project_id)
        found = MR.find_draft(messages, draft_fingerprint)
        if found is None:
            raise KeyError(draft_fingerprint)
        draft = MR.checked_draft(found)
        row = self.briefs.latest(project_id)
        lang = MR.check_lang(lang or draft['language'])
        if draft_fingerprint in MR.decisions(messages):
            turn = Turn('reading_decided', lang, MR.text(lang)['already'], row)
            return draft, row, lang, self._finish(project_id, account_id, turn, request_key)
        return draft, row, lang, None

    def approve_reading(self, *, project_id: str, account_id: str, draft_fingerprint: str, evidence,
                        lang: str | None = None, request_key: str | None = None) -> Turn:
        """The customer approves a draft. `evidence(attachment_id)` returns the stored attachment (KeyError when it is
        gone): the file the draft was read from must still be saved with the same digest (128.4). A note or a
        recording then enters the conversation as the customer's own message, through the same path as typed text; a
        skeleton enters the brief (collected like the customer's facts). Gate 1 and gate 2 still follow."""
        draft, row, lang, done = self._reading_decided(project_id, account_id, draft_fingerprint, request_key, lang)
        if done is not None:
            return done
        src = draft['source']
        try:
            stored = evidence(src['attachment_id'])
        except KeyError:
            stored = None
        if not stored or stored.get('sha256') != src['sha256']:
            turn = Turn('reading_failed', lang, MR.failure_sentence('evidence_missing', draft['purpose'], lang), row)
            turn.interpretation = {'reading_failed': {'code': 'evidence_missing', 'purpose': draft['purpose'],
                                                      'attachment_id': src['attachment_id'], 'sha256': src['sha256'],
                                                      'draft': draft_fingerprint}}
            return self._finish(project_id, account_id, turn, request_key)
        decision = {'fingerprint': draft_fingerprint, 'decision': 'approved', 'purpose': draft['purpose'],
                    'source': {'attachment_id': src['attachment_id'], 'sha256': src['sha256']}}
        if draft['purpose'] in MR.TEXT_PURPOSES:
            # the approved text IS the customer's message: the brief is written by the same path as typed text
            return self.turn(project_id=project_id, account_id=account_id, message=draft['text'],
                             request_key=request_key, lang=draft['language'], reading=decision)
        T = MR.text(lang)
        self._customer_says(project_id, account_id, row, T['approved_shown'],
                            {'reading_decision': {**decision, 'skeleton': draft['skeleton']}}, request_key)
        row = self._collected(project_id, account_id, self.briefs.latest(project_id))
        turn = Turn('reading_approved', lang, '', row)
        parts = [T['skeleton_in']]
        if row is None:
            parts.append(T['describe'])
        elif row.complete and self._feasibility(row).get('buildable'):
            parts += self._gate1(turn, row, lang)
        else:
            parts.append(T['continue'])
        turn.reply = ' '.join(parts)
        return self._finish(project_id, account_id, turn, request_key)

    def discard_reading(self, *, project_id: str, account_id: str, draft_fingerprint: str, lang: str | None = None,
                        request_key: str | None = None) -> Turn:
        """The customer discards a draft: nothing of it is used; the file stays saved as evidence."""
        draft, row, lang, done = self._reading_decided(project_id, account_id, draft_fingerprint, request_key, lang)
        if done is not None:
            return done
        T = MR.text(lang)
        self._customer_says(project_id, account_id, row, T['discarded_shown'],
                            {'reading_decision': {'fingerprint': draft_fingerprint, 'decision': 'discarded',
                                                  'purpose': draft['purpose'],
                                                  'source': {k: draft['source'][k] for k in ('attachment_id', 'sha256')}}},
                            request_key)
        # the next action is never lost: a draft that held gate 1 is decided, so a complete spec is shown for approval
        # again (the approve button of the earlier message is no longer the last one the customer sees)
        row = self._collected(project_id, account_id, self.briefs.latest(project_id))
        turn = Turn('reading_discarded', lang, '', row)
        parts = [T['discarded']]
        if row is not None and row.complete and self._feasibility(row).get('buildable') \
                and not MR.pending_drafts(self._messages(project_id)):
            parts += self._gate1(turn, row, lang)
        turn.reply = ' '.join(parts)
        return self._finish(project_id, account_id, turn, request_key)

    @staticmethod
    def _label_carries_its_question(turn, lang=None) -> None:
        """The owner, 2026-11-16 ("the empty question"): the chat said "One question before we continue:" and nothing
        after it. The question lived only in the card of the live turn, so the stored message asked nothing: in the
        history, after a reload, or read aloud, the customer saw a label with no question (production 2026-11-16
        11:05-11:09: five such messages in one conversation). The message now carries the question in words; the card
        adds the buttons and does not repeat the text (app.js quickReplies). A label with no question to carry is a
        bug said in the log, and the label is not shown.

        2026-12-11 (production prj_7Z0MdTxNBwh32w, 2026-12-07 20:50-20:53): the "decision" label was never checked, and a
        question put in words leaves `turn.questions` empty (its id is in `asked_in_words`). Two stored messages (rows
        3118 and 3124) ended with "יש החלטה אחת לפני שממשיכים:" and nothing after it, both with access_scope recorded as
        asked. Row 3124 had asked it in the model's own words before the label; row 3118 had not asked it at all (its one
        "?" was the phone question, and the block in `_requirements` that puts a question in words skips it on any "?";
        that block is not changed here, see the pull request's open items). The access question was asked in words in rows 3120, 3124, 3126 and 3128, and the customer answered other
        things each time, so the default of row 3130 is not caused by this label. And a reply that already asked the
        question (row 3122: the conflict check quotes it) logged ASK_LABEL_WITHOUT_QUESTION although nothing was
        missing. Now: a question already in the reply word for word only loses the label; otherwise the question the turn records as asked follows its label; a label with no
        question at all is the bug.
        A question the model asked in words of its own is asked once more under the label. Two reviews of #724 showed that
        judging it by its words drops a decision the customer never saw, and asking twice is the smaller harm."""
        for key, T in _TXT.items():
            reply = (turn.reply or '').rstrip()
            # the decision label before a card is a lead-in the card answers (test_one_question_per_field); with no card
            # (the question was put in words, or none) it must carry its question like the other label
            labels = (T['ask_one'],) if turn.questions else (T['ask_one'], T['decide'])
            label = next((x for x in labels if reply.endswith(x)), None)
            if label is None:
                continue
            q = turn.questions[0] if turn.questions else None
            if q is None:
                q = next((d.BY_ID[x] for x in getattr(turn, 'asked_in_words', None) or () if x in d.BY_ID), None)
            # in the language of the label's own table, which is the reply's: a conversation in a language without a
            # table (ru) is answered from the English one, and its question must be English too (q.text('ru') is Hebrew)
            text = (q.text(key) or '').strip() if q is not None else ''
            if text and text in reply:
                turn.reply = reply[:-len(label)].rstrip()             # asked already: the label alone goes
            elif text:
                turn.reply = reply + ' ' + text
            else:
                logging.getLogger(__name__).error('ASK_LABEL_WITHOUT_QUESTION questions=%s',
                                                  [getattr(x, 'id', None) for x in turn.questions or ()])
                turn.reply = reply[:-len(label)].rstrip() or T['nothing']
            return

    def _finish(self, project_id, account_id, turn, request_key):
        self._label_carries_its_question(turn)
        self.store.add_message(project_id=project_id, account_id=account_id, role='assistant', content=turn.reply,
                               brief_revision=turn.brief_row.revision if turn.brief_row else None,
                               interpretation={'intent': turn.intent, **(turn.interpretation or {}), 'asked': [],
                                               'actions': turn.actions, 'plan_id': turn.plan_id,
                                               **({'gate': turn.gate} if getattr(turn, 'gate', None) else {}),
                                               **({'blocked': turn.blocked} if getattr(turn, 'blocked', None) else {}),
                                               **({'venice': turn.venice} if getattr(turn, 'venice', None) else {})},
                               interpreter='deterministic', cost_usd=Decimal('0'), request_key=request_key)
        return turn

    def _classify(self, project_id, row, message):
        from ..intake import complexity, lanes
        history = [m for m in self.store.messages_for(project_id, limit=10)
                   if not (m.get('interpretation') or {}).get('system')][-9:]
        if history and history[-1].get('role') == 'customer':
            history = history[:-1]                        # the current message was stored at turn start
        confirmed = {k: f['value'] for k, f in (row.brief.fields.items() if row else ())
                     if f.get('source') in intake_agent.CONFIRMED_SOURCES}
        det = DeterministicInterpreter().interpret(message, row.brief if row else None)
        proposed = {p.field: p.value for p in det.proposals if p.confidence == 'high'}
        c = complexity.classify(message, history, confirmed=confirmed, proposed=proposed)
        return c, lanes.choose(c.level)

    # The owner, 2026-11-26 (WAREHOUSE 136, option a): a new brief started from the last 5 earlier messages, at most
    # 12,000 characters, and the oldest were dropped silently (a log line only). Raised, and a drop is said to the
    # customer in the turn's reply and stored with it (interpretation.request_cut).
    MAX_CARRIED_MESSAGES = 20         # earlier customer messages a new brief may start from (was 5)
    MAX_REQUEST_CHARS = d.REQUEST_MAX_CHARS   # the whole request a brief starts from: 48,000 (was 12,000)
    # Review S4 (2026-11-26): a window of the latest 100 rows hid older customer messages from the count, and from the
    # notice. Every earlier message is read back, a page at a time, bounded: CARRY_PAGES pages of CARRY_PAGE rows; past
    # that bound (5,000 rows before any brief exists) the notice says older messages were not read.
    CARRY_PAGE = 100
    CARRY_PAGES = 50

    def _whole_request(self, project_id, message: str) -> str:
        """The text a NEW brief starts from: everything the customer wrote in this project before a brief existed,
        then this message. Production 2026-11-17, "148 דלתות": the owner pasted a full brief, the router refused it
        (a misread word), said "ההודעה שלכם נשמרה בשיחה" -- and the brief was then started from the next message
        alone, the single word "אתר". 3,295 characters of the customer's own words never reached the build.
        A message said to be kept is part of the request. Bounded; whatever the bounds leave out is logged and kept in
        self.request_cut for the turn to say (never silent)."""
        self.request_cut = None
        read, before, older_unread = [], None, False
        for _ in range(self.CARRY_PAGES):
            page = self.store.messages_before(project_id, before, self.CARRY_PAGE)
            read = page + read
            if len(page) < self.CARRY_PAGE:
                break
            before = page[0]['id']
        else:
            older_unread = True                           # the bound was reached: older rows were not read
        # a customer message the model answered as a question (is_request false) is not part of the request: its answer,
        # the next stored row, carries interpretation.question (review of #678)
        asked = {i for i, m in enumerate(read) if m.get('role') == 'customer' and i + 1 < len(read)
                 and read[i + 1].get('role') == 'assistant' and (read[i + 1].get('interpretation') or {}).get('question')}
        earlier = [m.get('content') or '' for i, m in enumerate(read)
                   if m.get('role') == 'customer' and i not in asked and not (m.get('interpretation') or {}).get('system')
                   and not (m.get('interpretation') or {}).get('label')]   # a platform label is not their words (128)
        if earlier and earlier[-1] == message:
            earlier = earlier[:-1]                        # the current message was stored at turn start
        earlier = [e.strip() for e in earlier if e.strip() and e.strip() != message.strip()]
        left_out = earlier[:-self.MAX_CARRIED_MESSAGES] if len(earlier) > self.MAX_CARRIED_MESSAGES else []
        earlier = earlier[-self.MAX_CARRIED_MESSAGES:]
        if not earlier:
            return message
        whole = '\n'.join(earlier + [message]).strip()
        cut_chars = 0
        if len(whole) > self.MAX_REQUEST_CHARS:
            # the newest words win: whole earlier messages are dropped oldest first, and the message being answered
            # is never the part that is cut
            while len(earlier) > 1 and len('\n'.join(earlier + [message])) > self.MAX_REQUEST_CHARS:
                left_out, earlier = left_out + earlier[:1], earlier[1:]
            room = max(0, self.MAX_REQUEST_CHARS - len(message) - 1)
            joined = '\n'.join(earlier)
            cut_chars = max(0, len(joined) - room)
            whole = (joined[:room] + '\n' + message).strip()[:self.MAX_REQUEST_CHARS]
        if left_out or cut_chars or older_unread:
            self.request_cut = {'messages_left_out': len(left_out), 'chars_left_out': sum(map(len, left_out)) + cut_chars,
                                'messages_carried': len(earlier), 'bound_messages': self.MAX_CARRIED_MESSAGES,
                                'bound_chars': self.MAX_REQUEST_CHARS,
                                'older_unread': older_unread}
            import logging
            logging.getLogger(__name__).warning('REQUEST_CUT project=%s %s', project_id, self.request_cut)
        return whole

    @staticmethod
    def _paid(turn, interp):
        """A turn that ends right after the model read the message still carries that call's cost and reservation
        (review of #678: a paid question or refusal was stored as CONFIRMED_ZERO with no reservation)."""
        if interp is not None:
            turn.cost_usd = None if interp.cost_usd is None else Decimal(str(interp.cost_usd))
            turn.cost_state, turn.reservation_id = interp.cost_state, interp.reservation_id
            turn.interpretation = {**(turn.interpretation or {}), 'interpreter': interp.interpreter}
            if getattr(interp, 'led_attempts', None) is not None:
                # a led call (`_led_retry` ran): a question answered by the model, or a refused product type, ends the turn here, BEFORE `_led_reply` records
                # the call, so the conversation's bound would never count it (review of 8c03e2ee, B-1)
                record = ConversationSupervisor._led_call_record(interp, None)
                if record:
                    turn.interpretation = {**turn.interpretation, 'fc_call': record}
        return turn

    def _route_output(self, row, message, lang, account_id=None, model_family=None) -> Turn | None:
        """A0 (warehouse 69, released 2026-11-15): the output type is decided before the interpreter, the model and
        the brief. A type without an output profile is refused in the customer's words -- "not yet; this, yes" --
        with no default chosen, no question asked and no brief saved. Since 2026-12-05 a NEW request is refused only
        after the model read it (its product_family), so that turn carries the model call's cost. The exit is the keyboard:
        the customer describes the site or app instead and the conversation continues as usual.
        A new project reads the whole message (the classifier's rules). A project that already has a brief refuses
        only an EXPLICIT request for another product, so an answer that mentions games in passing never restarts it."""
        if not message:
            return None
        from ..intake.families import classify_family, requested_family
        from ..output_profile import route
        if row is None:
            # the owner, 2026-12-05: a NEW request's type is what the conversation model read in the whole message
            # ("אתר עם סרטון" is a site with a video in it). The rules decide only when no model read it, and say so.
            family = model_family or classify_family(message)
            import logging
            logging.getLogger(__name__).info('INTAKE_FAMILY source=%s family=%s', 'model' if model_family else 'rules',
                                             family)
        else:
            family = requested_family(message)
        if family is None:
            return None
        routing = route(family, account_id)      # a family the registry does not know raises here, never defaults
        if routing.supported:
            return None
        turn = Turn('requirements', lang, routing.not_yet(lang), row, [])
        turn.unsupported = family
        turn.actions.append({'type': 'describe_web_instead', 'family': family})
        return turn

    def _requirements(self, project_id, account_id, row, message, answers, request_key, lang, T, attachments=()) -> Turn:
        """One requirements turn. "Do not keep personal details" is settled first (`_keep_none`): a yes is in the brief before any model reads it."""
        before = row.fingerprint if row is not None else None
        row, state = self._keep_none(project_id, account_id, row, message, answers, attachments)
        return self._requirements_turn(project_id, account_id, row, message, answers, request_key, lang, T, attachments, keep_none=state,
                                       before=before)

    def _keep_none(self, project_id, account_id, row, message, answers, attachments):
        """(row, state). The customer asks to keep no personal details while the brief says they are kept: `ask` once about the change itself, then
        read the answer: `yes` (stored here), `no` (left as it was), `again` (unclear: asked once more), `left` (unclear twice: left, and said)."""
        from ..intake import conversation_agent as agent
        if row is None or not agent.enabled() or d.is_game(row.brief):
            return row, None
        entry = row.brief.assets.get(L.KEY) or {}
        kept = row.brief.values().get('personal_data') or ((entry.get('proposed') or {}).get('personal_data') or {}).get('value')
        if kept != 'yes':
            return row, None
        asked = (self._pending_confirm(project_id) or {}).get('change')
        closed = self._closed(project_id)
        if asked and set(answers) & {'personal_data', 'access_scope'}:
            return row, None                                  # a button of that very decision
        if answers or not message:
            state = ('again' if asked < 2 or _GONE.get() else 'left') if asked else None         # something else was sent: the open question is not dropped
        else:
            state = KN.read_answer(message, asked) if asked else ('ask' if KN.asks(message) else None)
        if closed and state in ('ask', 'again'):
            state = 'left'
        if state != 'yes':
            return row, state
        brief = d.answer(row.brief, {'personal_data': 'no'})
        brief.assets[KN.ASSET] = True                         # discovery.requirements_text: the request's own words about keeping are withdrawn
        if entry:        # what the led conversation declared about keeping details is no longer so
            entry = {k: ({f: v for f, v in x.items() if f not in ('personal_data', 'access_scope')} if k in ('proposed', 'defaults') else x)
                     for k, x in entry.items() if k != 'access_said'}
            brief.assets[L.KEY] = entry
        return self.briefs.save(project_id=project_id, account_id=account_id, brief=brief, expected_revision=row.revision), state

    def _keep_none_waits(self, turn, project_id, account_id, row, intent, lang) -> None:
        """A turn that is no answer in words ("build it", "what does it cost?", a picture alone) while the question about the change is open: it is
        answered and the question is asked once more, never dropped, and nothing is offered for approval beside it. The second time it is left, and said."""
        waits = self._keep_none(project_id, account_id, row, '', {}, ())[1]
        if waits == 'again':
            turn.keep_none = waits
            turn.reply = '\n\n'.join(x for x in ('' if intent == 'approve' else KN.without_questions(turn.reply, bool(turn.gate)), KN.question(waits, lang)) if x)
            turn.actions = [a for a in turn.actions if a['type'] not in ('approve_spec', 'approve_build', 'show_plan', 'edit_requirements',
                                                                          'open_requirements')]
            turn.questions, turn.asked_in_words, turn.gate = [], [], None
            turn.interpretation = {**(turn.interpretation or {}), 'confirm': {'field': 'personal_data', 'value': 'no', 'change': 2}}
            self._keep_none_unsummarised(turn)
        elif waits == 'left':
            turn.reply = '\n\n'.join(x for x in (KN.said(waits, lang), turn.reply) if x)

    @staticmethod
    def _keep_none_unsummarised(turn) -> None:
        """The summary a led turn built is not on the screen beside the question: a later approval may not point at it."""
        if (turn.interpretation or {}).get('led'):
            led = {k: v for k, v in turn.interpretation['led'].items() if k not in ('summary_fp', 'closed', 'asks')}
            turn.interpretation = {**turn.interpretation, 'led': {**led, 'question': True, 'asks': []}}

    def _requirements_turn(self, project_id, account_id, row, message, answers, request_key, lang, T, attachments=(), keep_none=None,
                           before=None) -> Turn:
        from ..intake import lanes
        from .. import game_look_choice as GLC
        typed_message = message                     # what the customer typed, also when it is read below as the answer to a question
        led_typed = self._led_typed(project_id, message, answers, attachments)      # the model leads this turn (owner_led, typed text only)
        led_prev_fp = row.fingerprint if row is not None else None
        if keep_none == 'yes':
            led_prev_fp = before                     # stored before this turn's model: it is this turn's change
        led_messages = self._messages(project_id) if led_typed else []
        led_ctx, led_bound = None, None
        image_defaulted = None
        if row is not None and message and not answers and not attachments:
            # the customer answers "who is in the photo?" by typing: the message IS that answer, not a new request
            asked = d.next_image_question(row.brief)
            awaiting = self._awaiting(project_id)
            if asked is not None and asked.kind == 'text' and (asked.id in awaiting or asked.field in awaiting):
                answers, message = {asked.id: message[:300]}, ''
            elif asked is not None and (asked.id in awaiting or asked.field in awaiting):
                # warehouse 113 (owner 2026-11-16): a typed answer to an image choice ("זאת הדלת של החנות") is read by
                # words -- the loop asked again and again because only a button could answer it
                from ..intake.image_answers import answers_for
                typed = answers_for(asked, message)
                if (typed.get(asked.id) == 'change' and asked.recommended
                        and row.brief.hints.get('image_change') == 'asked'):
                    # the owner, 2026-11-17: a change was already said to be unavailable; asking a third time is the
                    # loop. One question, then the closest available choice -- the question's own recommendation, said.
                    typed, image_defaulted = {asked.id: asked.recommended}, asked.recommended
                if typed:
                    answers, message = typed, ''
        if FC.scoped() and row is not None and message and not answers and not attachments and d.is_game(row.brief):
            # review of #783, S-2: a typed answer to the game's own question just asked is that answer (the deterministic reader took none of it)
            awaiting = self._awaiting(project_id)
            for gq in ('game_play', 'game_levels', 'game_controls'):
                defaulted = (row.brief.fields.get(gq) or {}).get('confidence') == 'declared_default'
                # review of #783, B-3: after a question was closed with a declared default, an explicit answer or correction replaces it at any later turn
                if (gq in awaiting or defaulted) and FC.reads_as_a_game_answer(gq, message):
                    answers, message = {gq: message[:600]}, ''
                    break
        # A0 (warehouse 69): the output type. On a project that has a brief it reads only an explicit request for another
        # product, before any model; a NEW request is decided after the model has read it (below).
        refused = self._route_output(row, message, lang, account_id) if row is not None else None
        if refused is not None:
            return refused
        cls, lane = (self._classify(project_id, row, message) if message else (None, None))
        interp = None
        closed = self._closed(project_id)
        if message:
            # owner 2026-11-18: an overrun stops the conversation. Once it was closed at its budget or its turns, no
            # message pays a model again -- a shorter message would otherwise fit under the cap and run after the
            # closing reply (D10 review). Decided before the lane and the quote.
            if led_typed and not closed:
                try:       # the same bounds as the writer of #778 (estimates), checked BEFORE the call, failing closed
                    led_bound = ML.led_bound(led_messages)
                except FC.CallBoundExceeded as exc:
                    logging.getLogger(__name__).error('LED_CALL_BOUND project=%s %s', project_id, exc)
            led_capped = led_typed and not closed and led_bound is None
            source = (_AtLimit(closed, 'the conversation was closed at its limit', source='closed') if closed else
                      _AtLimit('budget', 'the led conversation reached its call cap', source='led_cap') if led_capped else
                      self._interpreter(project_id, account_id, request_key, task=(lane.get('task') or 'conversation'))
                      if (lane['lane'] in lanes.MODEL_LANES or led_typed) else DeterministicInterpreter())
            source.history = [m for m in self.store.messages_for(project_id, limit=6)[:-1]
                              if not (m.get('interpretation') or {}).get('system')][-4:]   # never the flow mark
            source.platform = _platform_truth(account_id)
            if led_typed and not closed and not led_capped:
                led_ctx = self._led_state(row, led_messages, lang, message)
                holds = self._led_blocking(project_id, row, lang)
                if holds:                                 # rule 11: only when something that may be released holds the build
                    led_ctx['blocking'] = holds[:6]
                if attachments:                           # what each attached picture shows (its one reading), or why it was not read
                    led_ctx['attachments'] = ML.attachment_facts(attachments)
                source.led = led_ctx                      # read by contextual_user, only inside the led turn
                self._led_wait(source)
                # the owner, 2026-12-17: "אני חושב שצריך לבטל כרגע את ההצעת מחיר הזאת ... אם זה משהו שמונע את הבנייה ... תבטל את זה": the quote taken
                # before a led call neither refuses the call nor sets its output allowance (no `max_quote_usd`). The cost of the call is still measured
                # (settled after it, INTAKE_CONVERSATION_USAGE) and the reservation's own budgets and the conversation's bound (`ML.led_bound`, above)
                # stay: they are accounting and the loop's limit, not a refusal of the owner's answer on a quote.
            interp = source.interpret(message, row.brief if row else None)
            if led_typed and not closed and not led_capped:
                interp = self._led_retry(project_id, account_id, request_key, lane, source, interp, message, row.brief if row else None, led_messages)
                row = self._led_release(project_id, account_id, row, interp, message, lang)
        if keep_none and interp is not None:         # settled by its own question, never by a reading of this same message
            interp.proposals = [p for p in interp.proposals if p.field not in ('personal_data', 'access_scope')]
            interp.changes = [x for c in interp.changes or () for x in (KN.rest(str(c)) if KN.asks(str(c)) else [c])]      # the rest is kept
        model_family = None
        if (row is None and message and interp is not None and interp.is_request is False
                and str(interp.interpreter or '').startswith('model') and (interp.reply or '').strip()):
            # the owner, 2026-12-05: "מה אתה יודע לעשות" is a question, not a product. The model answers it; no brief is
            # started and no list of questions about a product nobody asked for is sent.
            turn = Turn('requirements', lang, interp.reply.strip(), None, [])
            turn.interpretation = {'question': True}      # _whole_request never carries it into a later brief
            return self._paid(turn, interp)
        if row is None and message:
            from ..intake.families import FAMILIES
            # a model turn is labelled 'model:<name>+deterministic' (worker_route.merge); a family the model did not give
            # (dropped, replaced by the rules in interpreter._parse) is not the model's reading
            if (interp is not None and str(interp.interpreter or '').startswith('model')
                    and interp.product_family in FAMILIES
                    and not any(str(x).startswith('product_family') for x in interp.dropped)):
                model_family = interp.product_family
            refused = self._route_output(row, message, lang, account_id, model_family=model_family)
            if refused is not None:
                return self._paid(refused, interp)
        if message:
            self._note_required_asked(row, message, interp)
        from ..intake import conversation_agent as agent
        _PROPOSAL.set(None)
        engaged = False        # the customer's words gave a readable value (set, or only proposed): not an ignored question
        if agent.enabled() and row is not None and message and not answers:
            # phase 1 of the conversation agent (the owner, 2026-11-17): no cards, so the customer answers a question
            # by typing. It counts only for the question asked in the previous turn, and only when the words name
            # exactly one option or the model quoted this message for it -- otherwise the question stays open.
            # the owner, 2026-11-30: one message may ask several questions (a numbered list) and is answered in any
            # form, so EVERY question asked last turn is read, each in the customer's own words.
            # FAIL-CLOSED (third review of #615): free text may only PROPOSE a value for a sensitive field; the agent says
            # the proposal back as one question, and only an explicit yes to THAT question sets it.
            ids = [qid for qid in self._awaiting_ordered(project_id) if qid in d.BY_ID]
            ids = [qid for qid in ids if qid in self._answer_ids(project_id, message)]
            awaited = [d.BY_ID[qid] for qid in ids if qid not in {x.id for x in d.IMAGE_QUESTIONS}
                       and (d.BY_ID[qid].kind == 'choice' or len(ids) > 1)]
            confirm = self._pending_confirm(project_id)
            if keep_none is not None:
                confirm = None                      # its question is already read (_keep_none)
            verdict = agent.explicit_yesno(message) if confirm else None
            if (confirm and verdict is None and not attachments
                    and re.fullmatch(r'מעולה(?:,? +קדימה)?[.!]?', message)
                    and d.is_website(row.brief)
                    and self._current_content_confirmation(project_id, row.revision, message, confirm)):
                verdict = 'yes'
            shown_lines = len(self._awaiting_ordered(project_id))     # every line the last message showed, any kind
            shown_lines -= len(self._awaiting_ordered(project_id)) - len(self._answer_ids(project_id, message))      # not one only mentioned
            got = {}
            if confirm and verdict == 'yes':
                got = {f: v for f, v in self._confirm_pairs(confirm)}   # the customer said yes to the one question
                if interp is not None and (interp.reply or '').strip():
                    # the model wrote its words before this answer was applied: the question it asks may be the very one
                    # just answered, so its words are not used; the next open question is asked from the brief
                    import copy
                    interp = copy.copy(interp)
                    interp.reply = ''
            elif confirm and verdict == 'no':
                pass                                                    # not that: the original question comes again
            else:
                got = agent.read_answers(awaited, message, lines=shown_lines)
                for qid, value in agent.labelled_answers(message).items():    # "גישה: ..." answers it, asked or not
                    got.setdefault(qid, value)
                for q in awaited:
                    if q.id not in got and q.kind == 'choice' and interp:
                        value = agent.model_choice(q, interp, message)
                        if value is not None:
                            got[q.id] = value
                engaged = bool(got)
                got, proposal = self._propose_sensitive(got, awaited, message, shown_lines)
                held = self._hold_content_only_yes(got, awaited, message, shown_lines)
                if 'content_only' in got and 'content_only' in self._only_mentioned(project_id):
                    # "לא, תוסיף מפה" after the short line: its yes / no was not on the screen, so the value is said back, never set
                    held = [('content_only', got.pop('content_only'))]
                if proposal or held:
                    _PROPOSAL.set(([proposal] if proposal else []) + held)
            if got:
                answers = got
            # The sentence that answers (or fails to answer) who may see what visitors leave is about THAT, not about who
            # the audience is or whether the site has a sign-in: "זה לא כלי פנימי" is not an internal audience, and
            # "אני לא נכנס עם סיסמה" is not a sign-in (second review of #615). Its audience / login readings are dropped.
            skip = {f for qid in got for f in agent.ANSWER_COVERS.get(qid, ())}
            if 'access_scope' in ids and 'access_scope' not in got:
                skip |= set(agent.ANSWER_COVERS['access_scope']) | {'login'}
            if skip and interp is not None:
                interp.proposals = [p for p in interp.proposals if p.field not in skip]
        brief = row.brief if row else d.start(self._whole_request(project_id, message or ''), d.GUIDED)
        if row is None and model_family is not None:
            from ..intake.families import FAMILY_HINT
            brief.hints[FAMILY_HINT] = model_family      # decided once; every reader takes it from the brief
        elif row is None and FC.scoped():
            # review of #783, B-1: inside the flag the opening-word rule decides 'game' only while the turn's scope is active. Every reader OUTSIDE the
            # turn (the approval and build path over HTTP: _brief_prompt -> build_prompt -> brief_family, the contract, the admission check) would
            # classify the same brief web_app again and build the owner's game as a site, silently. The decision is stored on the brief once.
            from ..intake.families import FAMILY_HINT, classify_family
            if classify_family(brief.prompt) == 'game':
                brief.hints[FAMILY_HINT] = 'game'
        request_cut = None if row else self.request_cut      # a new brief: what its request left out, said below
        for qid, value in answers.items():
            brief = intake_agent.answer_question(brief, qid, value)
        sensitive = bool(lane and lane.get('requires_explicit_confirmation'))
        if L.scoped() and interp is not None and message and L.no_questions(message):
            interp.delegate_rest = True     # V2 WIP-5: "אל תשאל" / "תחליט בעצמך" hands the delegable choices to us (a sensitive one it never covers)
        if led_typed and interp is not None and row is not None:
            # round 8: a message that answers the access question ("רק אני צריך לראות את הרשימה") is about WHO SEES the list: its audience / sign-in readings
            # are dropped, exactly as `main` drops them while that question is awaited (the audience stays what the request said)
            _last = next((str(m.get('content') or '') for m in reversed(led_messages) if m.get('role') == 'assistant'), '')
            _prev = next((rec for rec in reversed(ML.stored(led_messages)) if rec), {})
            if 'access_scope' in (_prev.get('asks') or ()) or d.BY_ID['access_scope'].he[:40] in _last:
                interp.proposals = [p for p in interp.proposals if p.field not in ('audience', 'login')]
        res = intake_agent.apply(brief, interp, require_confirmation=sensitive, message=message) if interp else intake_agent.apply(
            brief, DeterministicInterpreter().interpret('', brief))
        new_brief = res.brief
        mine = [c for c in res.conflicts if (c['field'], c['current'], c['proposed']) == ('personal_data', 'yes', 'no')]
        said_now = mine and message and any(p.field == 'personal_data' and p.value == 'no' and intake_agent._quoted_in(p.evidence, message)
                                            for p in interp.proposals)          # never a restatement of old words
        if said_now and agent.enabled() and not answers and keep_none is None and not self._closed(project_id):
            # the model read the same request in words our own rule does not know: the same question about the change
            keep_none = 'ask'
            res.conflicts = [c for c in res.conflicts if c not in mine]
        if L.scoped() and message and not d.is_game(new_brief):
            changed = self._lead_explicit(new_brief, message, interp)
            changed = self._lead_bound(project_id, new_brief, res, message) or changed     # no question is asked a third time
            if changed:
                res.asked = [q for q in res.asked if q.field not in new_brief.fields and q.id not in new_brief.skipped]
        elif FC.scoped() and message and d.is_game(new_brief) and self._lead_bound(project_id, new_brief, res, message):
            # review of #783, S-2: a game's own question the conversation already asked is closed with a declared default (see _lead_close)
            res.asked = [q for q in res.asked if q.field not in new_brief.fields and q.id not in new_brief.skipped]
        # not on a turn the sensitive path already asks about (res.conflicts); a doubt or any other mixed signal is refused by the reader itself (conversation_agent.mixed_signal); a
        # reply to a question about a sensitive field obeys may_propose, the rule of every other reading of free text
        if (agent.enabled() and message and not answers and d.is_website(new_brief) and not self._closed(project_id)
                and not res.conflicts
                and not (row is not None and set(agent.VOLUNTEERED) & set(self._awaiting(project_id)) and not agent.may_propose(message))
                and self._turn_limit(project_id, interp, answers) is None):      # at a limit the reply says the limit, never a question
            # warehouse 122 (owner 2026-12-06): what the customer's own words already state is not asked. The whole text is
            # read on every message, the first one included; a sensitive reading is only PROPOSED, and every proposal is
            # said back together, once, in one positive question (the single approval of the brief document comes in 101).
            more = [(f, v) for f, v in self._volunteered(project_id, new_brief, message, lang)
                    if f not in {x[0] for x in (_PROPOSAL.get() or ())}]
            if more and not any(f == 'access_scope' for f, _ in (_PROPOSAL.get() or ())):
                _PROPOSAL.set(list(_PROPOSAL.get() or ()) + more)
                engaged = True
        if (agent.enabled() and row is not None and message and not answers
                and agent.SUBJECT_ID in self._awaiting(project_id) and not agent.names_a_subject(new_brief.prompt)):
            # the answer to "what is this about?" is part of the request the build starts from, not a side remark
            new_brief.prompt = (new_brief.prompt.rstrip() + '\n' + message.strip()).strip()
        name_choice, name_unclear = None, False
        if agent.enabled() and message and not answers and d.is_website(new_brief):
            # review SF2/SF3: a statement of the name that names two is asked which one; one whose words are not a name
            # records nothing, and the reply says which name is kept
            statement = agent.name_statement(message)
            name_choice = statement[1] if statement and statement[0] == 'choice' else None
            name_unclear = bool(statement) and statement[0] == 'unclear'
            # the business name the customer stated, recognised once (rehearsals 45702506669 / 45702519795): their answer
            # to the name question, or the one name they quoted, joins the request as their own "שם העסק:" line
            line = agent.name_to_record(d.customer_text(new_brief), message,
                                        answering=row is not None and agent.NAME_ID in self._awaiting(project_id))
            if line:                       # S4: one "שם העסק:" line -- a stated name replaces one read earlier
                new_brief.prompt = agent.with_name_line(new_brief.prompt, line)
        if (agent.enabled() and row is not None and message and not answers and d.is_website(new_brief)
                and agent.PHONE_MAIN_ID in self._awaiting(project_id)):
            # route stage 1: the answer to "which phone is the main one?" is the customer's own line in the request
            line = agent.main_phone_line(d.customer_text(new_brief), message)
            if line:
                new_brief.prompt = (new_brief.prompt.rstrip() + '\n' + line).strip()
        if row is not None and message and (not answers or self._contract_asked(project_id) in d.PICTURE_QUESTIONS):
            # (2026-11-30: also when the same reply answered another line of the numbered list)
            # S1: the answer to the contract's picture question is recorded where the planner reads it; after
            # ASK_PICTURE_AT_MOST questions with no answer it can read, the stated default is recorded instead
            # review B1: a reply the interpreter also took as a change of the request is not the answer
            edited = [x['field'] for x in res.applied + res.corrected + res.conflicts if x.get('field') != 'content']
            self._picture_answer(project_id, new_brief, message, edited=edited)
        if (agent.enabled() and row is not None and message and not answers
                and agent.COLOUR_ID in self._awaiting(project_id) and agent.colour_unknown_business(row.brief)):
            # row.brief, not new_brief: the interpreter already read the colours in the order they were written
            # the answer to the colour question is the customer's "color" answer (source "answer"): their colours, most
            # space first, or "category" when they left it to us -- recorded, never inferred
            chosen = agent.colour_answer(message)
            if chosen:
                new_brief = intake_agent.answer_question(new_brief, 'color', chosen)
                logging.getLogger(__name__).info('COLOUR_CHOICE project=%s choice=%s', project_id, chosen)
        # Persist only schema- and evidence-validated model decisions in the same
        # brief revision. They remain reviewable and bind to the normal approval
        # fingerprint; deterministic fallback cannot silently invent exclusions.
        if interp is not None and getattr(interp, 'semantic_decisions', None) and str(interp.interpreter).startswith('model'):
            from ..semantic_capabilities import updated_decisions
            new_brief.semantic_decisions = updated_decisions(
                new_brief.semantic_decisions, interp.semantic_decisions)
        recorded = False
        whole = message
        if keep_none == 'ask':
            message = '\n'.join(KN.rest(message))          # the words its own question settles are not content of the site
        if (message and row is not None and row.complete and not res.applied and not res.conflicts and not res.corrected
                and not answers and _CONTENT_RX.search(message) and not intake_agent._off_topic('content', message)):
            new_brief, recorded = _record_content(new_brief, message), True
        message = whole
        if message:
            # #335 (Michael 2026-11-13): every fact the customer states (phone, e-mail, address, hours, a closed day) is
            # kept verbatim from EVERY message -- the "מה נכון?" loop lost the cafe's phone and hours from the fields.
            # task 62: read against the question it answers, as customer_messages does for the stored ones
            asked = next((str(m.get('content') or '') for m in reversed(self._messages(project_id))
                          if m.get('role') == 'assistant'), None)
            d.note_customer_texts(new_brief, [d.answer_in_context(message, asked)])
            d.note_handle_answers(new_brief, self._messages(project_id))      # round 6 of #647: from the stored messages
        if len(attachments) == 1 and re.search(r'לוגו|\blogo\b', message, re.I):
            a = attachments[0]
            if re.fullmatch(r'att_[a-f0-9]{32}', a.get('id','')) and re.fullmatch(r'[a-f0-9]{64}',a.get('sha256','')):
                new_brief.assets['logo'] = {k:a[k] for k in ('id','sha256','mime','size_bytes')}
                new_brief = d.answer(new_brief, {'logo':'uploaded'})
        images = _bindable_images(attachments)
        decided = {img.get('sha256') for img in new_brief.assets.get('images') or ()}
        images = [a for a in images if a['sha256'] not in decided]    # an image whose role is decided is not re-asked
        if images and not (len(attachments) == 1 and re.search(r'לוגו|\blogo\b', message, re.I)):
            # Production 2026-11-15 ("סבא שמעון"): any other image was dropped silently. Now it is bound to the brief
            # and the customer is asked what it is for (image_use, never delegated). A NEW image asks again.
            a = images[-1]
            if (new_brief.assets.get('image') or {}).get('sha256') != a['sha256']:
                for f in d.IMAGE_FIELDS:                 # a new image: its role is asked from the start
                    new_brief.fields.pop(f, None)
                new_brief.hints.pop('image_change', None)
            new_brief.assets['image'] = {k: a.get(k) for k in ('id', 'sha256', 'mime', 'size_bytes', 'width', 'height')}
        # QUESTIONS-001: the gap detector decides what is asked. It reads the open discovery questions as candidates,
        # writes the values the request implies into the brief (shown as assumptions), and its ONE ordered question
        # replaces the questionnaire's list. Only a conflict with a confirmed value is still asked back first.
        gaps, gap_q = self._gaps(project_id, message, interp, answers, new_brief, lang,
                                 contested={c['field'] for c in res.conflicts}, two_names=bool(name_choice))
        # C6 (CEO 2026-10-27): the detector decides completeness. Its open material field is recorded in the brief
        # (so the approval gate sees it), a field it asks is never also shown as an assumption, and the catalog is
        # only the fallback: when the detector has nothing material left, a catalog question that may not be assumed
        # (security/privacy, not delegable, no honest default) is still asked in the catalog's words.
        new_brief.detector = True
        # a sensitive field the customer could not settle after one explained repeat stays OPEN (held), not re-asked
        new_brief.open_material = list(dict.fromkeys(([gap_q.field] if gap_q is not None else [])
                                                     + list((gaps or {}).get('held_open') or ())))
        for name, value in ((gaps or {}).get('assumed_now') or {}).items():   # "don't know": the default, shown
            if not any(a['field'] == name for a in res.assumed):
                res.assumed.append({'field': name, 'value': value, 'why': 'not known by the customer',
                                    'source': (new_brief.fields.get(name) or {}).get('source', 'default')})
        if gap_q is not None:                    # asked now, so not also announced as "chosen for you" (the stored
            res.assumed = [a for a in res.assumed if a['field'] != gap_q.field]   # default stays until answered)
        held_open = set((gaps or {}).get('held_open') or ())   # held open: the catalog does not re-ask it either
        fallback = [q for q in d.must_ask(new_brief) if q.field not in held_open and q.id not in held_open] \
            if gap_q is None and not res.conflicts else []
        res.asked = (res.asked[:len(res.conflicts)] if res.conflicts else
                     [d.BY_ID[gap_q.field]] if gap_q is not None and gap_q.field in d.BY_ID else fallback[:1])
        if not res.asked and not res.conflicts and gap_q is None:
            # #330 (Michael 20:11): nothing else is asked, but the brief still waits for a held field the customer must
            # decide (class 2, or class 3 not confirmed): that is the next question, with its buttons -- otherwise
            # the turn says "nothing new" and the brief can never complete (production 2026-11-12, personal_data).
            waiting = [d.BY_ID[f] for f in new_brief.open_material if f in d.BY_ID]
            res.asked = [q for q in waiting if d.needs_customer(q, new_brief)][:1]
        # Michael 2026-11-13 (production, bakery): one field, one question per turn -- personal_data was asked twice
        # (a yes/no line and access_scope's three options). The covering question wins; the covered one waits.
        # Michael 2026-11-15 16:15: the image's role is asked by the conversation, in context, right when it is open --
        # one question per turn, in order (what is in it, who/what, then what to do). A2/A3 never ask the customer.
        image_q = d.next_image_question(new_brief) if not res.conflicts else None
        if image_q is not None:
            res.asked = [image_q]
        res.asked = d.one_question_per_field(res.asked)
        covered = {f for q in res.asked for f in d.COVERS.get(q.field, ())} | {
            f for c in res.conflicts for f in d.COVERS.get(c['field'], ())}
        res.conflicts = [c for i, c in enumerate(res.conflicts) if c['field'] not in covered
                         and c['field'] not in {x['field'] for x in res.conflicts[:i]}]
        look_changed = False
        if typed_message and d.is_game(new_brief) and GLC.on(account_id):
            # a brief whose summary was shown (or approved) before this field existed gets it only when the customer changes the look: its approval is not taken back by our own field
            settled = GLC.held(new_brief) is None and row is not None and row.complete
            look_changed = GLC.settle(new_brief, typed_message, getattr(interp, 'game_look', None),
                                      model_read=str(getattr(interp, 'interpreter', '')).startswith('model'))
            if settled and not look_changed:
                new_brief.assets.pop(GLC.KEY, None)
        expected = row.revision if row else 0
        # C6: a revision when the requirements change (fingerprint), when completeness changes, or when the detector
        # moves to another open field -- so the stored brief never names a stale open field. While the brief is
        # incomplete no approval exists, so a revision with the same fingerprint invalidates nothing.
        if row is None or new_brief.fingerprint() != row.fingerprint or d.complete(new_brief) != row.complete \
                or new_brief.open_material != row.brief.open_material:
            row = self.briefs.save(project_id=project_id, account_id=account_id, brief=new_brief,
                                   expected_revision=expected, request_key=request_key)
        turn = Turn('answer' if answers and not message else 'requirements', lang, '', row, res.asked)
        turn.look_changed = look_changed
        turn.interpretation = interp.to_dict() if interp else None
        if turn.interpretation is not None:
            turn.interpretation.update(complexity=cls.to_dict() if cls else None, lane=lane,
                                       conflicts=res.conflicts, corrected=res.corrected)
            if res.dropped:      # refused by the brief (e.g. technical text as the goal): logged, the turn continues
                turn.interpretation['dropped'] = list(turn.interpretation.get('dropped') or []) + res.dropped
        if interp is not None:
            turn.cost_usd = None if interp.cost_usd is None else Decimal(str(interp.cost_usd))
            turn.cost_state, turn.reservation_id = interp.cost_state, interp.reservation_id
        turn.gaps = gaps
        turn.keep_none = keep_none
        if led_typed:
            return self._led_reply(project_id=project_id, account_id=account_id, row=row, prev_fp=led_prev_fp, message=message, lang=lang, T=T,
                                   request_key=request_key, interp=interp, res=res, turn=turn, answers=answers, messages=led_messages,
                                   led_ctx=led_ctx, bound=led_bound)
        if message and (answers or engaged):
            # the customer answered something this turn (even part of a list, or in words only proposed): not an unanswered show
            turn.interpretation = {**(turn.interpretation or {}), 'answered_prev': True}
        known_name = agent.stated_name(d.customer_text(row.brief)) if agent.enabled() and d.is_website(row.brief) else None
        if known_name and interp is not None and (interp.reply or '').strip():
            # a name the customer stated is never asked again, in the model's words either: the sentence that asks it
            # becomes one that says it (rehearsals 45702506669 / 45702519795). The turn's record keeps the model's reply.
            name_said = agent.without_name_question(interp.reply, known_name, lang)
            if name_said != interp.reply:
                import copy
                interp = copy.copy(interp)
                interp.reply = name_said
        parts = []
        if request_cut:
            # the owner, 2026-11-26: a new brief that could not carry every earlier message says so, in the reply and in
            # the stored message, never only in a log
            said = T['request_cut'].format(n=request_cut['messages_left_out'], chars=f"{request_cut['chars_left_out']:,}",
                                           kept=request_cut['messages_carried'])
            if request_cut.get('older_unread'):
                said += T['request_cut_older']
            notices = list((turn.interpretation or {}).get('notices') or []) + [{'kind': 'request_cut', 'message': said}]
            turn.interpretation = {**(turn.interpretation or {}), 'request_cut': request_cut, 'notices': notices}
            parts.append(said)
        if any(k.startswith('image_place_') for k in answers) and row.brief.hints.get('image_hero_taken') == 'yes':
            parts.append(T['image_hero_taken'])      # one main image per page: the place is asked again
        if any(answers.get(q) == 'change' for q in ('image_use', 'image_use_other')):
            parts.append(T['image_change'])          # not recorded: the question stays open (discovery._settle_image)
        if image_defaulted:
            parts.append(T['image_change_defaulted'].format(choice=_label('image_use', image_defaulted, lang)))
        # The model's conversational advice is not an action: the authoritative
        # questions, changes, blockers and approval controls below still apply.
        if interp is not None and interp.reply and not res.conflicts:
            parts.append(interp.reply)
        kept = agent.stated_name(d.customer_text(row.brief)) if name_unclear else None
        kept_said = agent.NAME_SAID[lang if lang in agent.NAME_SAID else 'en'].format(name=kept) if kept else ''
        stated = [x for x in res.applied if x['field'] not in {c['field'] for c in res.corrected}]
        # the owner, 2026-11-23: when the model already said what it understood in its own words, the list of field
        # labels ("הבנתי: צבע: ...") is not said again under it
        if interp is not None and (interp.reply or '').strip() and str(getattr(interp, 'interpreter', '')).startswith('model'):
            stated = []
        if stated:
            parts.append(f'{T["got"]}: ' + '; '.join(_label(x['field'], x['value'], lang) for x in stated[:6]) + '.')
        if res.corrected:
            parts.append(f'{T["corrected"]}: ' + '; '.join(_label(c['field'], c['new'], lang) for c in res.corrected[:4]) + '.')
        parts.extend(self._conflict_lines(res.conflicts, res.asked, T, lang, agent.enabled()))
        chosen_block = _chosen_block([x for x in res.assumed if d.BY_ID.get(x['field']) and d.BY_ID[x['field']].kind == 'choice'],
                                     lang, T)
        if chosen_block and FC.scoped() and d.is_game(res.brief):
            # review of #783: a game brief is not told "האתר פתוח לכל מי שנכנס אליו"; the same sentences, said about the game
            chosen_block = chosen_block.replace('האתר', 'המשחק').replace('the site', 'the game').replace('الموقع', 'اللعبة')
        if chosen_block:
            parts.append(chosen_block)
        unsure = bool(message and re.search(_UNSURE_RX, message.strip().lower(), re.I))
        # the conversation agent asks what the product is about before anything else, and never offers the approval
        # of a request that does not say it (rehearsal 44126201300: "אתר" alone reached the approval in three turns)
        no_subject = agent.enabled() and not agent.names_a_subject(row.brief.prompt)
        # The owner's first run of the model writer (2026-12-16 17:21, "מה קורה" twice): the greeting's lane is `deterministic` ("greeting: no
        # model needed"), so no model was asked and no reservation exists -- and the branch below took that for "the model did not answer in
        # time", said so in the customer's chat, cleared the question and left the writer nothing to word. Inside the flagged turn a greeting
        # is a greeting: the opener question stays open for the writer (and for the fixed words), and no model failure is claimed. (Outside it
        # the branch is untouched: it is an older behaviour of every account, reported to the owner, not changed here.)
        from ..intake import lanes as _lanes
        fc_greeting = (FC.scoped() and (lane or {}).get('lane') == _lanes.DETERMINISTIC and not answers
                       and not self._fc_subject_named(project_id, row.brief, message))
        no_subject = no_subject or fc_greeting
        turn.fc_greeting = fc_greeting      # a repeated greeting is not another ask of the opener (read by _fc_finish)
        # 2026-11-22: a website is not offered for approval before the customer named the business (see NAME_QUESTION)
        no_name = (agent.enabled() and not no_subject and d.is_website(row.brief)
                   and (not agent.declares_a_name(d.customer_text(row.brief)) or bool(name_choice))
                   and self._times_asked(project_id, agent.NAME_ID) < agent.ASK_NAME_AT_MOST)
        # the owner, 2026-11-22: a business we do not know is asked about colours once (see COLOUR_QUESTION)
        no_colour = (agent.enabled() and not no_subject and not no_name and d.is_website(row.brief)
                     and agent.colour_unknown_business(row.brief)
                     and self._times_asked(project_id, agent.COLOUR_ID) < agent.ASK_COLOUR_AT_MOST)
        # route stage 1: a website with several phones is not offered for approval before the customer said which is the
        # main one (once). The question holds the approval like the colour question; its own reply block comes first.
        from .. import site_content as SC
        no_phone = (agent.enabled() and SC.library_on(account_id) and not no_subject and not no_name and d.is_website(row.brief)
                    and bool(agent.phone_main_unclear(d.customer_text(row.brief)))
                    and self._times_asked(project_id, agent.PHONE_MAIN_ID) < agent.ASK_PHONE_MAIN_AT_MOST)
        no_colour = no_colour or no_phone
        known = (row.complete or d.catalog_complete(row.brief)) and not no_subject and not no_name and not no_colour
        waiting = self._waiting_without(row, known) if not res.conflicts and image_q is None else []
        if waiting:                 # #753: named with its two buttons, and the only question asked, until the customer decides
            turn.blocked = [f['item'] for f in waiting]
            parts.append(self._blocked_reply(waiting, lang))
            parts.append(self._ask_without(project_id, account_id, row, waiting, lang, turn))
        elif row.complete and gap_q is None and not no_subject and not no_name and not no_colour:
            feas = self._feasibility(row)
            if feas.get('buildable'):
                if recorded:
                    parts.append(T['content_saved'])
                if self._spec_ok(project_id, row):         # nothing changed since gate 1: the verified plan stands
                    turn.plan, turn.plan_id, turn.contract = self._approved_plan(project_id, row)
                    parts.append(self._admission_block(project_id, row, lang) or T['ready_again'])
                    turn.actions.append({'type': 'show_plan', 'brief_revision': row.revision})
                else:                                      # gate 1: the spec and the range; no plan yet
                    unpriced = self._unpriced_gate(project_id, account_id, row, lang, turn)   # 77
                    parts.extend(unpriced if unpriced else self._gate1(turn, row, lang, project_id))
            else:
                blocked = [f for f in feas.get('findings', []) if f['outcome'] in (F.BLOCKED, F.UNSUPPORTED, F.UNKNOWN)]
                turn.blocked = [f['item'] for f in blocked]
                parts.append(self._blocked_reply(blocked, lang))
        elif res.asked or gap_q is not None:                # still listening: no plan while a material field is open
            # C6: the detector may still ask while the catalog is already complete; a blocker is known (and said)
            # now, not after the last question -- from the feasibility check, never from a plan (no plan before gate 1)
            if row.complete or d.catalog_complete(row.brief):
                blocked = [f for f in self._feasibility(row).get('findings', [])
                           if f['outcome'] in (F.BLOCKED, F.UNSUPPORTED, F.UNKNOWN)]
                turn.blocked = [f['item'] for f in blocked]
                if blocked and not row.complete:
                    parts.append(self._blocked_reply(blocked, lang))
            if gap_q is not None and not res.conflicts and image_q is None:
                carded = gap_q.field in {q.field for q in res.asked}
                why = gap_q.text.startswith(_WHY_PREFIXES)
                # Michael 2026-11-13: when the field's card is shown, the question comes from the card only; the
                # text is short context (an explanation after "why?", without its question), never the question
                parts.append(gap_q.text if not carded else (_no_question(gap_q.text) or T['ask_one']) if why
                             else T['ask_one'])
                turn.explained = why
            else:                                           # only a conflict with a confirmed value is asked back here
                self._last_reply_was_why = False
                repeated = self._repeats(project_id, res.asked)
                explain = unsure or repeated
                parts.extend(self._ask_line(res, row, lang, T, unsure=explain))
                turn.explained = explain and not self._last_reply_was_why
        limit = self._turn_limit(project_id, interp, answers)
        if limit is not None:
            return self._closing_turn(project_id, turn, row, limit, parts, lang, T)
        if (interp is not None and (interp.reply or '').strip()
                and (any(a.get('type') == 'approve_spec' for a in turn.actions)
                     or (turn.interpretation or {}).get('contract_asked')
                     # the owner, 2026-11-30: the model asked about allergens AND the gate asked "build without it?" in one
                     # unnumbered message, so a bare "כן" answered neither. The blocking question is the only one asked.
                     or any(q.id == 'unavailable' for q in turn.questions))):
            # one message never both asks and shows the summary. The summary comes when nothing is left to ask, so the
            # model's question goes and its other words stay (rehearsals 45702506669 / 45702519795: "...האם תרצו שנתחיל
            # להכין את הסיכום? שלב 1 מתוך 2 — ..." asked a question and showed the summary in one message)
            parts = [p for p in ((_no_question(p) if p == interp.reply else p) for p in parts) if p]
        if not parts:
            parts.append(T['nothing'])
        turn.reply = re.sub(r'\n +', '\n', ' '.join(parts)).strip()
        # CEO 2026-11-08: no questionnaire. While the conversation is still listening (no gate 1, no blocker, no
        # conflict), the customer sees the model's own reply and question, not the detector's question, the
        # "chosen for you" list or quick-reply buttons. The detector still records the brief and decides
        # completeness; the approval gates, cost and blockers above stay authoritative and unchanged.
        listening = (not (row.complete and gap_q is None and not no_subject and not no_name and not no_colour) and not res.conflicts
                     and not turn.blocked)
        model_reply = (interp is not None and str(getattr(interp, 'interpreter', '')).startswith('model')
                       and bool((interp.reply or '').strip()))
        if listening and model_reply:
            turn.reply, turn.questions = interp.reply.strip(), []
            turn.fc_model_words = True      # the reply is the model's own words (not a summary, not a fixed text of the platform)
            # #330 (Michael 2026-11-12): when the NEXT question is for a field only the customer may set
            # (delegable=False: content_only, access_scope, unavailable), the customer sees BOTH the model's reply and
            # that exact question with its buttons. Hiding it left a landing page unable to ever reach the summary:
            # the model asked "anything else?" while the brief waited for an answer no typed text could give.
            # When nothing is asked this turn, the next question is the open field the brief still waits for: a field
            # "held open" after an unsettled repeat is otherwise never asked again, and a customer-only one can then
            # never be set (production 2026-11-12: content_only held open, the summary unreachable).
            nxt = res.asked or [d.BY_ID[f] for f in (row.brief.open_material or ()) if f in d.BY_ID]
            held = self._customer_only_question(nxt, row.brief)
            if held is None and res.asked:
                # the owner, 2026-11-30: a question only the customer can answer never vanishes behind a delegable one
                # the detector put first (the access question was dropped for a turn, then came back unchanged)
                held = next((q_ for q_ in (d.BY_ID[f] for f in (row.brief.open_material or ()) if f in d.BY_ID)
                             if self._customer_only_question([q_], row.brief) is not None), None)
            if held is not None:
                # Michael 2026-11-13: the question comes from the card only. The model's reply keeps its context
                # and loses any sentence that asks (it asked the same field in its own words, then the card again)
                turn.reply = _no_question(turn.reply) or T['ask_one']
                turn.questions = [held]
        elif listening and fc_greeting:
            pass        # a greeting asked no model (its lane is deterministic): no failure is claimed, the opener below is asked
        elif listening and os.getenv('OMNI_INTAKE_MODEL') == '1' and not answers and interp is not None:
            # the model is configured but did not answer in time: say so; never pass the questionnaire off as it.
            # 2026-11-19: a provider that REFUSED the request (no credit, a revoked key) is not "busy" -- sending
            # again changes nothing. Say what happened, and log it loudly for the owner.
            refused = _provider_refused(interp)
            fail_kind, fail_note = _model_failure(interp)
            turn.reply, turn.questions = T[{'refused': 'model_refused', 'cut': 'model_cut', 'garbled': 'model_garbled'}
                                           .get(fail_kind, 'model_unavailable')], []
            turn.interpretation = {**(turn.interpretation or {}), 'model_failure': model_failure_code(interp)}
            if turn.gaps and turn.gaps.get('question'):
                # the question was not put to the customer: the stored turn must not say it was (`gap_field`, read by
                # _replayed_spec), or the next message is taken as the answer to it and the field is settled by default
                turn.gaps = {**turn.gaps, 'question': None}
            if self._unmark_listed(row.brief, gaps):
                # warehouse 122: the facts listed in the same numbered message were not put to the customer either
                row = self.briefs.save(project_id=project_id, account_id=account_id, brief=row.brief,
                                       expected_revision=row.revision)
                turn.brief_row = row
            marked_field = (gaps or {}).get('page_marked')
            if marked_field and d.unnote_page_asked(row.brief, marked_field):
                # warehouse 144 (found 2026-11-28): the detector marked the required field asked, but this turn's reply is
                # the failure message, so the customer never saw the question. It stays unasked and comes back next turn.
                row = self.briefs.save(project_id=project_id, account_id=account_id, brief=row.brief,
                                       expected_revision=row.revision)
                turn.brief_row = row
            if refused:
                logging.getLogger(__name__).error('INTAKE_PROVIDER_REFUSED project=%s reason=%s', project_id, refused)
            # one structured line for every fallback: the cause is in the log, never only in the customer's words (law 6)
            logging.getLogger(__name__).error('INTAKE_MODEL_FALLBACK project=%s kind=%s reservation=%s note=%s',
                                              project_id, fail_kind, getattr(interp, 'reservation_id', None), fail_note)
        if kept_said and kept_said not in turn.reply:      # review SF2: the name kept is said, never silently replaced
            turn.reply = (kept_said + ' ' + turn.reply).strip()
        reply_before_limit = turn.reply
        self._card_limit(project_id, account_id, turn, lang, T, request_key)
        card_limited = turn.reply != reply_before_limit
        if no_subject and not res.conflicts and not turn.blocked:
            base = _no_question(interp.reply.strip()) if model_reply else ''   # the model's own words, never a card list
            turn.reply = ((base or '') + ' ' + agent.SUBJECT_QUESTION[_L(lang)]).strip()
            turn.questions, turn.asked_in_words = [], [agent.SUBJECT_ID]
            return turn
        # never over a model failure: "the model refused / is busy" is the truth of this turn (found by
        # tests/test_venice_refusal_is_not_spend.py on this change)
        model_failed = turn.reply in (T['model_refused'], T['model_unavailable'], T['model_cut'], T['model_garbled'])
        # warehouse 122: a required page field is a gap question that is not a card (it is not in d.BY_ID), so
        # `turn.questions` is empty while its text is in the reply; the name / colour question must not replace that reply
        # (not when the model failed: that reply is already the failure message, and model_failed below guards it)
        page_gap = gap_q is not None and gap_q.field not in d.BY_ID and not model_failed and not name_choice
        if no_name and name_choice and not res.conflicts and not model_failed:
            turn.questions = []      # review SF3: the choice exists only in this message -- asked now, the rest after
        if no_name and not page_gap and not res.conflicts and not turn.blocked and not turn.questions and not model_failed:
            said = _no_question(interp.reply.strip()) if model_reply else ''   # the model's words, never a card list
            # two different names the customer wrote are asked back as a choice, quoting both (agent.name_question)
            question = (agent.NAME_WHICH_QUESTION[lang if lang in agent.NAME_WHICH_QUESTION else 'en'].format(
                a=name_choice[0], b=name_choice[1]) if name_choice else agent.name_question(d.customer_text(row.brief), lang))
            turn.reply = ((said or '') + ' ' + question).strip()
            turn.asked_in_words = [agent.NAME_ID]
            return turn
        if no_phone and not page_gap and not model_failed and not res.conflicts and not turn.blocked and not turn.questions:
            words = _no_question(interp.reply.strip()) if model_reply else ''   # the model's words, never a card list
            turn.reply = ((words or '') + ' ' + agent.phone_main_question(d.customer_text(row.brief), lang)).strip()
            turn.asked_in_words = [agent.PHONE_MAIN_ID]
            return turn
        if no_colour and not page_gap and not model_failed and not no_phone and not res.conflicts and not turn.blocked and not turn.questions:
            words = _no_question(interp.reply.strip()) if model_reply else ''   # the model's words, never a card list
            turn.reply = ((words or '') + ' ' + agent.COLOUR_QUESTION[_L(lang)]).strip()
            turn.asked_in_words = [agent.COLOUR_ID]
            return turn
        # a sensitive value the customer has not confirmed is only a question to ask (its field is in `res.asked`); it is no
        # reason to withhold the list. Only a check against a value already set ("you said X, now it sounds like Y") is
        # said in its own sentence, and it stands alone (the owner, 2026-11-30: a bakery got two lead-ins, one question)
        stands_alone = [c for c in res.conflicts if c['current'] is not None]
        if listening and model_reply and turn.questions:      # the model answered this message: its words, then what is still open
            asking = list(turn.questions) + self._still_open(row.brief, turn.questions, held_open)
            turn.quiet = self._quiet_decisions(project_id, row.brief, asking, message)
        quiet = {q.id for q in getattr(turn, 'quiet', ())}
        if quiet:
            if any(q.id in quiet for q in turn.questions):      # the reply without the full question (the card limit's own included)
                turn.reply, card_limited = _no_question(reply_before_limit.replace(T['ask_one'], '').strip()), False
            turn.questions = [q for q in turn.questions if q.id not in quiet] or [q for q in asking if q.id not in quiet][:1]
            held_open = list(held_open) + sorted(quiet)
            if not turn.questions and self._lists_items(message):
                # a list of items sent while the pictures question waits is not lost in silence: that question is asked again now, in full, with
                # the words that make a list its answer (a list alone may be names of people or "thanks, that is good": never guessed)
                turn.questions = [_ContractAsk(q) for q in self._contract_open(row) if q.id == 'image_items'
                                  and self._times_contract_asked(project_id, q.id)][:1]
        card_limited = card_limited or FC.scoped()      # the free-conversation agent asks ONE question, never the numbered list
        if agent.enabled() and turn.questions and not stands_alone and not card_limited:
            # the owner, 2026-11-30: everything still missing is asked in ONE numbered message -- never one question
            # now and "more such decisions in the Requirements screen" later. The customer answers in any form (read
            # at the top of this function); what is optional is chosen for them, and said.
            more = self._still_open(row.brief, turn.questions, held_open)
            # the owner, 2026-11-30: a question the BUILD waits for (the pictures' items) is in the same list, never
            # left for the plan panel; its answer is read from the customer's reply in the chat
            picture = [q for q in self._contract_open(row) if q.id in d.PICTURE_QUESTIONS][:1] if row is not None else []
            more = more + [_ContractAsk(q) for q in picture]
            if more or len(turn.questions) > 1:
                order = {q.id: i for i, q in enumerate(d.QUESTIONS)}      # the catalog's own order: sign-in, then personal details
                qs = sorted(d.one_question_per_field(list(turn.questions) + more), key=lambda q: order.get(q.id, 99))[:LIST_MAX]
                said = turn.reply
                for leftover in (chosen_block.strip(), T['ask_one'], T['ask'] + ':', T['decide']):
                    if leftover:
                        said = said.replace(leftover, '')       # the list below says the questions, then what was chosen, once
                said = re.sub(r'\s*\n\s*', '\n', said).strip()
                base = _no_question(said) if said else ''
                lines = [agent.numbered_list(qs, lang, T['list_intro'], T['list_help'])]
                if {x.id for x in qs} & set(self._awaiting_ordered(project_id)):
                    # asked a moment ago and not answered: never the same message twice -- it says so, and asks again
                    n_asked = max(self._times_asked(project_id, x.id) for x in qs)
                    lines.insert(0, T[('not_caught', 'not_caught_more', 'not_caught_third')[max(n_asked - 1, 0) % 3]])
                if chosen_block:
                    lines.append(chosen_block.strip())
                if picture and self._times_contract_asked(project_id, picture[0].id):
                    # asked before and not answered in words the planner reads: said, as when it is asked alone
                    words = _PICTURE_NOTES[lang if lang in _PICTURE_NOTES else 'en']
                    lines.insert(0, words[{'image_items': 'items', 'image_subject': 'subject'}[picture[0].id] + '_again'])
                if any(q.id == 'image_items' for q in turn.questions):
                    lines.append(LIST_AS_PICTURES[_L(lang)])
                turn.reply = '\n'.join(([base] if base else []) + lines)
                if picture:
                    # the reply is read as its answer, and the line counts toward the cap of two asks like any ask
                    turn.interpretation = {**(turn.interpretation or {}), 'contract_asked': picture[0].id}
                turn.questions = qs          # recorded as asked by the block below, like any question put in words
        if agent.enabled() and turn.questions:
            # no card: the question is part of the reply, in words; it is still recorded as asked, so the next
            # typed message is read against it (see the top of this function)
            q = turn.questions[0]
            if not agent.has_question(turn.reply) or turn.reply.strip() in (T['ask_one'].strip(), ''):
                base = '' if turn.reply.strip() == T['ask_one'].strip() else turn.reply.strip()
                # an offer instead of an interrogation, only for what the platform builds (free_conversation.OFFERS)
                turn.reply = (base + ' ' + agent.asked_in_words(q, lang)).strip()
                offer = FC.offer_for(q.id, lang) if FC.scoped() else None     # an offer instead of an interrogation (free_conversation.OFFERS)
                if offer:
                    turn.reply = (base + ' ' + offer).strip()
                turn.reply = self._reask(project_id, q, turn.reply, lang, T)
            turn.asked_in_words = [x.id for x in turn.questions]
            turn.questions = []
        return turn

    def _say_still_open(self, turn, project_id, lang) -> None:
        """The short line of the decisions `_requirements` left out of the reply. They stay recorded as asked, after what was asked in full, so a
        late answer is read (_answer_ids)."""
        ids = [q.id for q in getattr(turn, 'quiet', ())]
        if not ids:
            return
        topics = '; '.join(OPEN_TOPIC[_L(lang)][x] for x in ids)
        before = next((str(m.get('content') or '') for m in reversed(self._messages(project_id)) if m.get('role') == 'assistant'), '')
        gap = '\n' if '\n' in turn.reply.strip() else ' '       # a line of its own after a list
        first, other = ((turn.reply.strip() + gap + form[_L(lang)].format(topics=topics)).strip() for form in (STILL_OPEN, STILL_OPEN_AGAIN))
        turn.reply = other if first in before else first       # `in`: a note about a picture may follow it
        turn.asked_in_words = list(getattr(turn, 'asked_in_words', None) or ()) + ids
        turn.interpretation = {**(turn.interpretation or {}), 'still_open': ids}

    @staticmethod
    def _words_only() -> bool:
        """The conversation agent that asks in words, without the free-conversation agent (which has its own bound)."""
        from ..intake import conversation_agent as agent
        return agent.enabled() and not FC.scoped()

    @classmethod
    def _decision_stamps(cls, brief) -> dict:
        """What the customer had said about the decisions of OPEN_TOPIC and the fields they depend on: a later change asks again in full."""
        stated = cls._stated(brief)
        return {f: FC.stamp(stated.get(f)) for f in sorted(set().union(*(FC.related_fields(x) for x in OPEN_TOPIC['en'])))}

    def _quiet_decisions(self, project_id, brief, asking, message) -> list:
        """The open decisions of `asking` this reply only mentions in one short line: asked ASK_IN_FULL times already, with nothing new about
        them since. In full again when the customer changed the decision or a field it depends on, wrote a bare yes / no that settled
        nothing, or used any word of _ASK_IN_FULL_RX / _ON_TOPIC_RX (a question, "explain", "summary", "build", or words about this very
        decision). It only counts, compares fields and looks for words: no value is read here, no default is chosen, nothing new is blocked.
        A reply stored without a stamp is not counted. The free-conversation agent has its own bound (_fc_finish)."""
        from ..intake import conversation_agent as agent
        if not self._words_only():
            return []
        said = message or ''
        if agent.explicit_yesno(said) or _ASK_IN_FULL_RX.search(said) or _GO_ON_RX.search(said):
            return []
        metas = [m.get('interpretation') or {} for m in self._messages(project_id) if m.get('role') == 'assistant']
        now = self._decision_stamps(brief)

        def times(q):       # asks since the last change of a related field
            return sum(1 for m in metas if isinstance(m.get('asked_when'), dict) and m['asked_when'] and q.id in (m.get('asked') or ())
                       and all(m['asked_when'].get(f) == now.get(f) for f in FC.related_fields(q.id)))
        return [q for q in d.one_question_per_field(list(asking))
                if q.id in _ON_TOPIC_RX and not _ON_TOPIC_RX[q.id].search(said) and times(q) >= ASK_IN_FULL
                and (q.field not in SAFE_DEFAULT or self._default_contradicts(brief, q.field))]

    @staticmethod
    def _lists_items(message) -> bool:
        """The message is a plain list of two or more items ("a, b, c"), as the planner reads the answer to the pictures question."""
        from ..capability_planner import read_picture_answer
        return bool(re.search(r'[,،\n]', (message or '').strip())) and read_picture_answer(message, 'image_items')[0] == 'answer'

    def _only_mentioned(self, project_id) -> list:
        """The ids the last reply only mentioned in the short line."""
        last = next((m for m in reversed(self._messages(project_id)) if m.get('role') == 'assistant'), None)
        ids = ((last or {}).get('interpretation') or {}).get('still_open')
        return [x for x in ids if isinstance(x, str)] if isinstance(ids, list) else []

    def _answer_ids(self, project_id, message) -> list:
        """What the last reply asked or blocked on, without a decision it only mentioned when the message cannot be its answer: the short line
        showed no yes / no, and a number belongs to the question that was asked in full beside it."""
        from ..intake import conversation_agent as agent
        ids, short = self._awaiting_ordered(project_id), self._only_mentioned(project_id)
        in_full = [x for x in ids if x in d.BY_ID and x not in short]
        if len(re.findall(r'(?:^|[\s,;.])\d+\s*[.):\-]?\s*[^\W\d]', message or '')) > len(in_full) > 0:
            return ids                  # "1 כן, 2 לא": more numbered parts than full questions, so the mentioned one was answered too
        if short and (agent.explicit_yesno(message) or (in_full and re.search(r'\d', message or ''))):
            return [x for x in ids if x not in short]
        return ids

    # ------------------------------------------------------------------------------ the model-led turn (OMNI_INTAKE_CONVERSATION=owner_led)
    # The model's reply STANDS; this layer checks it (the customer's quotes, the declared defaults, what the platform cannot build, the price, the
    # fingerprint, the approve action, the bounds of intake/model_led.py). Design: docs/design/model_led_intake_2026-12-16.md, slice 2.
    def _led_typed(self, project_id, message, answers, attachments, alone=False) -> bool:
        """A led turn covers typed text, and a picture with or without text (the model reads it: led.attachments), before the first built version.
        A card answer or a built version fall through to the `owner` behaviour, loudly (LED_FALLTHROUGH)."""
        if not FC.led():
            return False
        log = logging.getLogger(__name__)
        if answers or (not message and not alone):
            if answers:        # an attachment no longer falls through (the owner, 2026-12-19): the model reads it (led.attachments)
                log.warning('LED_FALLTHROUGH project=%s reason=%s', project_id, 'answers')
            return False
        try:
            has_version = bool((self.context(project_id) or {}).get('latest_version_id'))
        except Exception:
            has_version = True
        if has_version:
            log.warning('LED_FALLTHROUGH project=%s reason=has_version', project_id)
            return False
        return True

    def _bind_picture_alone(self, project_id, account_id, row, attachments):
        """What `_requirements` does with a picture before anything was built (and what the old path did for a picture alone): bind it to the brief as its
        image, its role to be decided, unless that image is already decided. No brief yet: nothing to bind to, and the picture stays in the conversation."""
        images = _bindable_images(attachments)
        if row is None or not images:
            return row
        decided = {img.get('sha256') for img in row.brief.assets.get('images') or ()}
        fresh = [a for a in images if a['sha256'] not in decided]
        if not fresh:
            return row
        a = fresh[-1]
        brief = d.Brief.from_dict(json.loads(json.dumps(row.brief.to_dict())))
        if (brief.assets.get('image') or {}).get('sha256') != a['sha256']:
            for f in d.IMAGE_FIELDS:
                brief.fields.pop(f, None)
            brief.hints.pop('image_change', None)
            brief.assets['image'] = {k: a.get(k) for k in ('id', 'sha256', 'mime', 'size_bytes', 'width', 'height')}
            return self.briefs.save(project_id=project_id, account_id=account_id, brief=brief, expected_revision=row.revision)
        return row

    def _led_picture_alone(self, project_id, account_id, row, lang, T, attachments, request_key) -> Turn:
        """A picture with no text, in a led conversation: ONE model call (the same bounds, key and cost record as a led turn), the model answers from the
        reading of the picture, and the brief gets nothing but the picture bound to it (`_bind_picture_alone`, as the old path did). The limits are said
        as a led turn says them: the conversation's cost cap by `_led_capped`, a closed or daily-paused conversation by `_closing_turn` (and the limit is
        stored with the reply); a model that gave nothing usable is said as `_led_failed` says it, never as "there is no image analysis"."""
        log = logging.getLogger(__name__)
        turn = Turn('attachment', lang, '')
        turn.led = True
        row = self._bind_picture_alone(project_id, account_id, row, attachments)     # a picture alone is still part of the request, as before
        turn.brief_row = row
        messages = self._messages(project_id)
        closed = self._closed(project_id)
        try:
            bound = None if closed else ML.led_bound(messages)
        except FC.CallBoundExceeded as exc:
            log.error('LED_CALL_BOUND project=%s %s', project_id, exc)
            bound = None
        capped = not closed and bound is None
        source = (_AtLimit(closed, 'the conversation was closed at its limit', source='closed') if closed else
                  _AtLimit('budget', 'the led conversation reached its call cap', source='led_cap') if capped else
                  self._interpreter(project_id, account_id, request_key, task='conversation'))
        source.history = [m for m in self.store.messages_for(project_id, limit=6)[:-1]
                          if not (m.get('interpretation') or {}).get('system')][-4:]
        source.platform = _platform_truth(account_id)
        if not closed and not capped:
            led_ctx = self._led_state(row, messages, lang, '')
            led_ctx['attachments'] = ML.attachment_facts(attachments)
            source.led = led_ctx
            self._led_wait(source)
        interp = source.interpret('', row.brief if row else None)
        if not closed and not capped:
            interp = self._led_retry(project_id, account_id, request_key, {'task': 'conversation'}, source, interp, '', row.brief if row else None, messages)
        record = self._led_call_record(interp, bound)
        turn.interpretation = {'picture_alone': True, **({'fc_call': record} if record else {})}
        turn.cost_usd = None if interp.cost_usd is None else Decimal(str(interp.cost_usd))
        turn.cost_state, turn.reservation_id = interp.cost_state, interp.reservation_id
        limit = self._turn_limit(project_id, interp, {})
        if limit is not None and limit.get('kind') == 'budget':
            # the limit is stored with the reply, as a text turn stores it: `_closed` reads it, and the next message finds the conversation closed
            turn.interpretation = {**turn.interpretation, 'limit': {'kind': 'budget', 'source': limit.get('source', 'led_cap')}}
            return self._led_capped(project_id, account_id, row, lang, T, turn)      # the cost cap: said, with the summary when the request names one
        if limit is not None:
            return self._closing_turn(project_id, turn, row, limit, [], lang, T)      # closed or paused for the day: said, and the limit is stored
        if str(getattr(interp, 'interpreter', '')).startswith('model') and (interp.reply or '').strip():
            turn.reply = interp.reply.strip()
            unread = ML.unread_note(attachments, lang)
            if unread:                    # the same sentence as above: the platform says it, whatever the model wrote
                turn.reply = (turn.reply + ' ' + unread).strip()
        else:
            turn.reply = T['model_refused'] if _provider_refused(interp) else ML.no_answer(lang, messages)
        return turn

    def _led_unbuildable(self, row, lang) -> list:
        """[(token, name)] of what the feasibility gate finds blocked for this request AND the conversation may exclude (sign-in, integrations)."""
        if row is None:
            return []
        out = []
        for f in self._feasibility(row).get('findings', []):
            if f['outcome'] in (F.BLOCKED, F.UNSUPPORTED, F.UNKNOWN):
                token = ML.token_of(f['item'])
                if token and token not in [t for t, _ in out]:
                    out.append((token, ML.name_of(token, lang)))
        return out

    def _led_state(self, row, messages, lang, message='') -> dict:
        """The `led` section of the context the model reads (data only)."""
        said = '\n'.join([str(m.get('content') or '') for m in messages if m.get('role') == 'customer'] + [message or ''])
        excluded = [ML.EXCLUDED_NAMES[t] for t in ML.exclusion_quotes(said)]
        if row is None:
            return {'open_items': [], 'cannot_build_here': [], 'not_recorded': [], 'turns_without_progress': 0, 'customer_excluded': excluded[:4],
                    'summary': {'shown': False, 'current': False}}
        refused = next((rec.get('refused') for rec in reversed(ML.stored(messages)) if rec), None) or []
        return ML.led_context(row.brief, messages, summary_fp=ML.last_summary_fp(messages), current_fp=row.fingerprint,
                              cannot_build=[n for _t, n in self._led_unbuildable(row, lang)], not_recorded=refused,
                              streak=ML.no_progress_streak(messages), ask_counts=ML.ask_counts(messages), excluded=excluded)

    def _led_blocking(self, project_id, row, lang) -> list[str]:
        """The names of what holds the build now and may be released (rule 11's context.led.blocking). [] before there is a plan, and on any failure:
        the model is then not asked about a release at all."""
        if self.admission is None or row is None or not row.complete:
            return []
        from .. import capability_dismissal as CD
        from ..build_readiness import display_name
        try:
            blocked = CD.blocking(self.admission(project_id, row, lang) or {})
        except Exception:
            logging.getLogger(__name__).warning('led blocking check failed for %s', project_id, exc_info=True)
            return []
        return [display_name(k, lang) for k in blocked if CD.releasable(k, blocked)]

    @staticmethod
    def _stored_release(reply, lang) -> dict:
        """What this turn stores for the next message, as state and never as a search in a text: the part ids of the release question the
        FINAL reply shows (a yes can answer only a question the customer saw), or of the block message when the reply is that message and
        nothing else; and the parts this turn's removal took ("בעצם תחזיר")."""
        from . import chat_removal as CR
        reply, offer, block, gone = reply or '', _OFFER.get(), _BLOCK.get(), _GONE.get()
        if offer and CR.ask_note(list(offer), lang) in reply:
            return {'release_offer': list(offer), 'release_asked': True}
        if gone:
            return {'released': list(gone)}
        if block and block[0] and reply.strip() == block[1].strip():
            return {'release_offer': list(block[0])}
        return {}

    def _release_offer(self, project_id) -> tuple[list[str], bool]:
        """(part ids, asked) the previous assistant message stored: with its release question (asked), or with the block message."""
        before = next((m for m in reversed(self.store.messages_for(project_id, limit=6)) if m.get('role') == 'assistant'), None)
        told = (before or {}).get('interpretation') or {}
        offer = told.get('release_offer')
        return ([str(k) for k in offer] if isinstance(offer, list) else []), bool(told.get('release_asked'))

    def _words_release(self, project_id, account_id, row, message, lang):
        """The customer's own words, read before the approval path and before any model (`chat_removal.weigh`): an order that names parts
        releases them with what depends on them; a yes or a pointing form releases exactly the stored list; what is asked is asked
        here, in one question that is stored with its parts. Everything else goes to the reader of whole sentences, which then reads no pointing form. (row, sentence) or None."""
        from . import chat_removal as CR
        from .. import capability_dismissal as CD
        said = (message or '').strip()
        offer, asked = self._release_offer(project_id)
        waiting = bool(d.pending_unavailable(row.brief))      # "build without it?" is open: its own reader answers it
        # "change it so that details are not kept?" is the open question (#1023): a yes, a no, "בלי זה" or "לא צריך" answers IT. Beside it
        # only an order that names its part releases, and no second question is asked
        kept_asked = bool((self._pending_confirm(project_id) or {}).get('change'))
        if self.admission is None or waiting or not row.complete or not said or not (offer or CR.led_candidate(said)):
            return self._chat_removal(project_id, account_id, row, message, lang, pointable=False, only=[] if kept_asked else None)
        try:
            blocked = CD.blocking(self.admission(project_id, row, lang) or {})
        except Exception:
            logging.getLogger(__name__).warning('release order check failed for %s', project_id, exc_info=True)
            return None
        may = [k for k in blocked if CD.releasable(k, blocked)]
        weighed = CR.weigh(said, may, lang, offer=offer, asked=asked)
        if any(k in CR.NOT_BY_NAME and CR._part(k).search(said) for k in weighed.release):      # the words about sign-in itself go to the sign-in question
            return None
        if kept_asked and not (weighed.release and weighed.named):
            return self._chat_removal(project_id, account_id, row, message, lang, pointable=False, only=[])
        if weighed.release and not weighed.named:
            return self._chat_removal(project_id, account_id, row, 'תשחרר', lang, only=weighed.release)
        # a sentence the reader of whole sentences knows is read by it first: it knows the request's own words ("בלי תזכורות")
        # after a stored release question it reads names only: a pointing form there answers the question and nothing else
        first = self._chat_removal(project_id, account_id, row, message, lang, pointable=False, only=[] if offer and asked else None)
        if first or weighed.release:
            return first or self._chat_removal(project_id, account_id, row, 'תשחרר', lang, named=weighed.release)
        if not weighed.ask:
            return None
        _OFFER.set(list(weighed.ask))                        # the one question, in every kind of conversation; stored only if it is shown
        return row, CR.ask_note(weighed.ask, lang, weighed.needs, weighed.more)

    def _led_release(self, project_id, account_id, row, interp, message, lang):
        """A led turn after the model answered. Nothing is released here (the customer's words were read first, `_words_release`) and the
        model's reading (`interp.release`) releases nothing. Its text is never replaced: when it says a part left the plan and nothing
        left, the code's true sentence is added after it. Returns the row to go on with."""
        from . import chat_removal as CR
        from .. import capability_dismissal as CD
        if row is None or self.admission is None or interp is None or not row.complete:
            return row
        reply = getattr(interp, 'reply', None) or ''
        if not CR.claim_word(reply):
            return row                                       # no claim of a removal in the model's text: no plan is computed
        try:
            blocked = CD.blocking(self.admission(project_id, row, lang) or {})
        except Exception:
            logging.getLogger(__name__).warning('led release check failed for %s', project_id, exc_info=True)
            return row
        may = [k for k in blocked if CD.releasable(k, blocked)]
        if may and CR.claims(reply, may):
            interp.reply = reply.rstrip() + ' ' + CR.still_note(may, lang)
        return row

    @staticmethod
    def _led_wait(source) -> None:
        """The calls of a led turn share ONE wait (ML.LED_TURN_WAIT_SECONDS), counted from here: a slow answer is waited for, not asked for again."""
        if hasattr(source, 'wait_until'):                  # the worker route; a source that never waits has no such time
            source.wait_until = source.clock() + ML.LED_TURN_WAIT_SECONDS
            from ..own_pictures import reply_seconds      # a turn that read pictures has one end for both
            source.wait_until = source.clock() + reply_seconds(source.wait_until - source.clock())

    def _led_retry(self, project_id, account_id, request_key, lane, source, interp, message, brief, led_messages):
        """The owner, 2026-12-17: "תמיד המודל צריך להיות פעיל". A led call that gave nothing usable (failed, timed out, cut and nothing whole in it) is NOT
        answered with a ready-made text: the model is asked again, silently, up to `len(ML.LED_RETRY_TOKENS)` more times, each time with a higher output
        allowance and a key of its own (a new reservation, a new settled cost). Every call is counted against the conversation's bound before it is made.
        The returned interpretation is the LAST attempt's; the earlier ones are on `led_attempts` (their cost and number are recorded with the turn)."""
        log = logging.getLogger(__name__)
        tries = [interp]
        for n, tokens in enumerate(ML.LED_RETRY_TOKENS, start=1):
            if not ML.retry_wanted(tries[-1]) or _provider_refused(tries[-1]):
                break
            spent = ML.attempts_record(tries)
            try:
                ML.led_bound([*led_messages, {'role': 'assistant', 'interpretation': {'fc_call': spent}}] if spent else led_messages)
            except FC.CallBoundExceeded as exc:
                log.error('LED_RETRY_BOUND project=%s attempt=%s %s', project_id, n, exc)
                break
            again = self._interpreter(project_id, account_id, f'{request_key}:retry{n}' if request_key else None, task=(lane.get('task') or 'conversation'))
            if again is source or not hasattr(again, 'led_max_tokens'):
                break                                          # the same route object (no key of its own) or a route that cannot take an allowance
            again.history, again.platform, again.led = source.history, source.platform, getattr(source, 'led', None)
            again.led_max_tokens = tokens
            again.wait_until = getattr(source, 'wait_until', None)         # what is left of the turn's one wait, never a new one
            left = None if again.wait_until is None else again.wait_until - again.clock()
            if left is not None and left < ML.LED_RETRY_MIN_SECONDS:
                log.error('LED_RETRY_NO_TIME project=%s attempt=%s left_s=%.1f', project_id, n, left)
                break
            kind, note = _model_failure(tries[-1])
            log.warning('LED_RETRY project=%s attempt=%s after=%s max_tokens=%s note=%s', project_id, n, kind, tokens, note)
            tries.append(again.interpret(message, brief))
        final = tries[-1]
        final.led_attempts = tries[:-1]
        return final

    @staticmethod
    def _led_call_record(interp, bound) -> dict | None:
        """The call(s) this turn made, for the conversation's cap: `fc_call`, the same record the writer keeps, at its settled cost, or at the
        worst case (the bound it was told) when the cost is unknown or the call failed; a turn that asked the model again records them all (`calls`).
        None when no paid call was made."""
        if getattr(interp, 'led_attempts', None):
            return ML.attempts_record([*interp.led_attempts, interp])
        if interp is None or not getattr(interp, 'reservation_id', None):
            return None               # no reservation, no paid call (a turn closed at a limit, or read by the rules, is not counted as a call)
        try:
            cost = None if interp.cost_usd is None else Decimal(str(interp.cost_usd))
            if cost is not None and (not cost.is_finite() or cost < 0):
                cost = None
        except Exception:
            cost = None
        record = {'cost': str(cost if cost is not None else (bound or ML.LED_CALL_MAX_USD)), 'mode': 'led',
                  'state': 'made' if cost is not None else 'attempted'}
        if getattr(interp, 'reservation_id', None):
            record['reservation_id'] = interp.reservation_id
        return record

    def _led_capped(self, project_id, account_id, row, lang, T, turn):
        """The conversation's own bound (its calls or its money, ML.led_bound) was reached: the platform says what happened in one line and, when the
        request names what is wanted, closes with the summary, the price and the button, built from the brief with no model. This is the loop's limit
        being said, never a ready-made text in place of a model answer (that case is `_led_failed`, after the model was asked again)."""
        log = logging.getLogger(__name__)
        log.error('LED_CAPPED project=%s', project_id)
        turn.questions, turn.asked_in_words = [], []
        lines, note = None, None
        if row is not None and self._fc_subject_named(project_id, row.brief, ''):
            row, lines, note = self._led_summary(project_id, account_id, row, lang, T, turn)
        turn.brief_row = row
        said = ML.say(ML.CAP_SAID if lines is not None else ML.CAP_NO_SUMMARY, lang)
        turn.reply = '\n'.join([said, *(lines or [])]).strip()
        carried = lines is not None and (turn.gate == 'spec' or any(a.get('type') == 'show_plan' for a in turn.actions))
        turn.interpretation = {**(turn.interpretation or {}), 'led': {'capped': True, 'question': False, 'progress': False,
                                                                       **({'summary_fp': row.fingerprint} if carried else {}),
                                                                       **({'note': note} if note else {})}}
        return turn

    def _led_failed(self, project_id, turn, row, interp, lang, T):
        """The model gave nothing usable even after it was asked again (`_led_retry`). The owner, 2026-12-17: "תמיד המודל צריך להיות פעיל": no ready-made
        answer, no summary built from rules in its place, no "the provider is busy" and no mode label; ONE true sentence, and the facts the reading half
        validated stand. A refusal of the provider (no credit, a refused key) is said as it is."""
        log = logging.getLogger(__name__)
        refused = _provider_refused(interp)
        kind, note = _model_failure(interp)
        turn.reply = T['model_refused'] if refused else ML.no_answer(lang, self._messages(project_id))
        turn.questions, turn.asked_in_words = [], []
        if os.getenv('OMNI_INTAKE_MODEL') != '1':
            log.error('LED_MODEL_OFF project=%s: the led conversation needs the model route (OMNI_INTAKE_MODEL=1)', project_id)
        if refused:
            log.error('INTAKE_PROVIDER_REFUSED project=%s reason=%s', project_id, refused)
        log.error('INTAKE_MODEL_FALLBACK led=1 project=%s kind=%s reservation=%s attempts=%s note=%s', project_id, kind,
                  getattr(interp, 'reservation_id', None), 1 + len(getattr(interp, 'led_attempts', None) or ()), note)
        turn.interpretation = {**(turn.interpretation or {}), 'led': {'failed': kind, 'question': False, 'progress': False}}
        turn.interpretation['model_failure'] = model_failure_code(interp)
        turn.brief_row = row
        return turn

    def _led_reply(self, *, project_id, account_id, row, prev_fp, message, lang, T, request_key, interp, res, turn, answers, messages,
                   led_ctx, bound) -> Turn:
        """The conducting half of a led turn (the model's reply stands). The reading half of `_requirements` already ran: the validated facts
        are in the saved brief `row`."""
        log = logging.getLogger(__name__)
        _PROPOSAL.set(None)                    # no "רק לוודא" round in a led turn: an unquoted sensitive fact is refused, never asked back
        turn.led = True
        turn.questions, turn.asked_in_words = [], []
        record = self._led_call_record(interp, bound)
        if record:
            turn.interpretation = {**(turn.interpretation or {}), 'fc_call': record}      # counted against the conversation's cap, used or not
        limit = self._turn_limit(project_id, interp, answers)
        over_bound = any('above the bound' in str(n) for n in (getattr(interp, 'dropped', None) or ()))
        if (limit is not None and limit.get('kind') == 'budget') or over_bound:
            return self._led_capped(project_id, account_id, row, lang, T, turn)       # the cost cap or the length of the message: said, with the summary
        if limit is not None:
            return self._closing_turn(project_id, turn, row, limit, [], lang, T)
        if not (interp is not None and str(getattr(interp, 'interpreter', '')).startswith('model') and (interp.reply or '').strip()):
            return self._led_failed(project_id, turn, row, interp, lang, T)

        # 0. the reading half fills defaults the brief then drops again (a game is given an audience, `_drop_inapplicable` takes it away): that
        #    churn is not a change of the request, so it is settled first and the fingerprints below mean what the customer sees
        row = self._led_normalize(project_id, account_id, row)
        said_all = '\n'.join([str(m.get('content') or '') for m in messages if m.get('role') == 'customer'] + [message])
        if turn.keep_none or KN.was_asked(messages):
            said_all = '\n'.join(KN.without_asked(messages, message, turn.keep_none == 'ask'))      # its own question decides those words
        row = self._led_stated(project_id, account_id, row, said_all)
        # 1. what the customer changed, in their own words (a quote of this message): the request, the fingerprint and so the summary follow
        changes = ML.clean_changes(interp.changes, message, row.brief.prompt)
        if changes and len(row.brief.prompt) + sum(len(c) + 1 for c in changes) > d.REQUEST_MAX_CHARS:
            log.error('LED_CHANGE_NOT_RECORDED project=%s: the request would pass its bound of %s characters', project_id, d.REQUEST_MAX_CHARS)
            changes = []
        if changes:
            brief = d.Brief.from_dict(json.loads(json.dumps(row.brief.to_dict())))
            brief.prompt = (brief.prompt.rstrip() + '\n' + '\n'.join(changes)).strip()
            for quote in changes:                # a rename is the business-name line of the request (one line, the newest wins)
                renamed = ML.new_name(quote)
                if renamed and ':' not in renamed:
                    from ..intake import conversation_agent as agent
                    brief.prompt = agent.with_name_line(brief.prompt, f'שם העסק: {renamed}.')
            row = self.briefs.save(project_id=project_id, account_id=account_id, brief=brief, expected_revision=row.revision)
        # 2. a typed answer to the question just asked (or a change of a declared default), with the customer's quote: the persistence decision
        previous = next((rec for rec in reversed(ML.stored(messages)) if rec), {})
        answered = False
        for p in interp.proposals:
            q = d.BY_ID.get(p.field)
            if p.field not in ML.LED_ANSWERABLE or q is None or p.value not in {o.value for o in q.options}:
                continue
            current = row.brief.fields.get(p.field) or {}
            if (p.field in (previous.get('asks') or ()) or current.get('confidence') == 'declared_default') and current.get('value') != p.value:
                row = self.briefs.save(project_id=project_id, account_id=account_id, brief=d.answer(
                    d.Brief.from_dict(json.loads(json.dumps(row.brief.to_dict()))), {p.field: p.value}), expected_revision=row.revision)
                answered = True
        # 2b. a typed answer to a SENSITIVE question just asked (personal data, who may see, a content-only site) is read by the very reader the `owner`
        #     behaviour uses (read_answers + _propose_sensitive): an explicit yes/no to the one question is the customer's decision; any other reading
        #     is only a proposal, kept with the customer's quote so that, if the question is never answered, the declared default follows THEIR words
        #     and never the opposite (review of #788, B-1: a typed "כן" was thrown away and the platform wrote personal_data=no)
        last_reply = next((str(m.get('content') or '') for m in reversed(messages) if m.get('role') == 'assistant'), '')
        row, typed_answered = self._led_typed_answer(project_id, account_id, row, previous, message, last_reply)
        answered = answered or typed_answered or turn.look_changed      # the look of the pictures the customer changed: the summary is said again
        answered = answered or turn.keep_none == 'yes'
        fp_changed = row.fingerprint != prev_fp
        # progress is what the CUSTOMER's words changed (a fact read from them, a quoted change, a typed answer), never the brief's own
        # bookkeeping (the detector marking a fact as asked changes the fingerprint too): the bounds below count this, not the fingerprint
        # review of #788, S-1: a model that declares `changes` every turn must not hold the breaker open: a quote counts as progress only when the
        # customer's words ASK for a change (or the reading half took a fact from them), judged on the words and the brief, never on the report
        progress = bool(res.applied or res.corrected or (changes and ML.looks_like_a_change(message)) or answered)
        low = ML.lowest_open(messages)
        if low is not None and len(ML.led_context(row.brief, messages, summary_fp=None, current_fp=None)['open_items']) < low:
            progress = True                     # the list of open items reached a new low: that is progress too (up and down is not)
        refused = [c['field'] for c in res.conflicts][:6]
        shown_fp, streak = ML.last_summary_fp(messages), ML.no_progress_streak(messages)

        # 3. the model's words, checked
        reply = interp.reply.strip()
        customer_said = '\n'.join([str(m.get('content') or '') for m in messages if m.get('role') == 'customer'] + [message])
        from .. import customer_words as CW
        platform_words = [t for t in CW.machine_terms(reply) if t not in customer_said] if reply else []
        if platform_words:                      # a word of this platform's insides in the model's own reply: the fixed wording, counted as no progress
            log.error('LED_SAY_DROPPED kind=platform_word project=%s n=%s', project_id, len(platform_words))
            reply = ML.say(ML.PLATFORM_WORD, lang)
        reply, money = ML.drop_money_status(reply)
        if money:
            log.error('LED_SAY_DROPPED kind=money_status project=%s sentences=%s', project_id, len(money))
        names = [n for _t, n in self._led_unbuildable(row, lang)]
        if reply:
            cut, claims = FC.drop_unfounded_claims(reply, found=FC.topics_found(names))
            if claims:
                reply = cut if cut != reply else ''
                log.error('LED_SAY_DROPPED kind=unfounded_claim project=%s sentences=%s', project_id, len(claims))
        guessed = FC.sensitive_additions(reply) - FC.sensitive_additions(customer_said) if reply else set()
        if guessed:
            reply = ' '.join(s for s in ML.sentences(reply) if not (FC.sensitive_additions(s) & guessed))
            log.error('LED_SAY_DROPPED kind=sensitive project=%s topics=%s', project_id, ','.join(sorted(guessed)))
        reply = FC.keep_one_question(reply) if reply else reply
        if reply and FC.excluded_topics(customer_said) & FC.sensitive_topics(FC.last_question(reply)):
            reply = FC.drop_questions(reply)    # the customer excluded it in their own words: never asked, whatever the model wrote
            log.error('LED_SAY_DROPPED kind=asks_what_the_customer_excluded project=%s', project_id)
        open_now = ML.led_context(row.brief, messages, summary_fp=shown_fp, current_fp=row.fingerprint)['open_items']
        raw_asks = [x for x in (interp.asks or []) if isinstance(x, str)]
        settled = [x for x in raw_asks if x in d.BY_ID and x not in {i['id'] for i in open_now} and (x in row.brief.fields or x in row.brief.skipped)]
        asked = ML.asks_ids(interp.asks, {i['id'] for i in led_ctx['open_items']} | {i['id'] for i in open_now} | set(raw_asks) & set(ML.ask_counts(messages)))
        reply, over = ML.strip_over_asked(reply, asked, ML.ask_counts(messages), settled)
        out_now = [i['id'] for i in open_now if ML.ask_counts(messages).get(i['id'], 0) >= ML.LED_ASK_AT_MOST]
        if over or out_now:
            if over:
                log.warning('LED_REASK_DROPPED project=%s items=%s', project_id, ','.join(over))
            asked = [a for a in asked if a not in over]
            # an item asked twice is settled NOW with its declared default, and the summary says so: it is not asked a third time, ever
            before = row.fingerprint
            row = self._led_close(project_id, account_id, row, lang, only=set(over) | set(out_now))
            if row.fingerprint != before:
                log.warning('LED_ITEM_SETTLED project=%s items=%s', project_id, ','.join(sorted(set(over) | set(out_now))))
            open_now = ML.led_context(row.brief, messages, summary_fp=shown_fp, current_fp=row.fingerprint)['open_items']

        # 4. does this turn close the open items and show the summary?
        subject = self._fc_subject_named(project_id, row.brief, message)
        asks_now = FC.question_count(reply) > 0
        repeated = bool(reply) and ML.normal(reply) in ML.previous_replies(messages)
        forced = subject and shown_fp is None and ((not progress and streak + 1 >= ML.LED_NO_PROGRESS_AT_MOST) or repeated)
        implied = subject and not asks_now and not open_now and shown_fp is None and interp.ready is not True
        reissue = shown_fp is not None and fp_changed and progress        # the customer's words changed the request: the summary is said again
        if forced:
            log.warning('LED_FORCED_READY project=%s streak=%s repeated=%s', project_id, streak, repeated)
        if interp.ready is True and not subject:
            log.warning('LED_READY_WITHOUT_SUBJECT project=%s', project_id)
        current = shown_fp is not None and shown_fp == row.fingerprint
        # a summary that is already shown for exactly this request is not shown again (a "ready" after it, or "תבנה", only carries the button)
        will_close = subject and not (current and not fp_changed) and (interp.ready is True or implied or forced or reissue)
        if not will_close and reply:
            promise = [s for s in ML.sentences(reply) if FC._PROMISE.search(s)]
            if promise:
                reply = ' '.join(s for s in ML.sentences(reply) if s not in promise)
                log.error('LED_SAY_DROPPED kind=promise project=%s sentences=%s', project_id, len(promise))

        # 5. the summary: declared defaults, what is not built said by name, the price, the approve action -- all from the brief
        lines, note, issued, carried = None, None, False, False
        asks_change = bool(shown_fp is not None and not will_close and not changes and not answered and not progress and not fp_changed
                           and ML.looks_like_a_change(message) and not previous.get('asked_change')
                           and ML.normal(message) not in ML.normal(row.brief.prompt))      # already in the request: nothing to ask
        if asks_change:                         # a change the model did not quote: not claimed as done, the old button is not carried, one question
            log.warning('LED_CHANGE_NOT_QUOTED project=%s', project_id)
            reply = ML.say(ML.ASK_WHICH_CHANGE, lang)
        if asks_change:
            pass
        elif will_close or shown_fp is not None:       # once a summary was shown, every reply carries the button of the CURRENT request
            row, lines, note = self._led_summary(project_id, account_id, row, lang, T, turn)
            carried = lines is not None and (turn.gate == 'spec' or any(a.get('type') == 'show_plan' for a in turn.actions))
            issued = bool(will_close and carried)
        if will_close and lines is not None:
            prose = FC.drop_questions(reply) if reply else ''
            body = lines[2:] if (prose and turn.gate == 'spec' and len(lines) > 2) else lines
            out = '\n'.join(x for x in [prose, *body] if x)
        elif will_close:
            out = '\n'.join(x for x in [FC.drop_questions(reply) if reply else '', ML.note(note, lang) if note in ('incomplete', 'contract') else ''] if x)
        else:
            out = reply
        if asks_change:
            out = reply
        elif lines is not None and not will_close and shown_fp is not None:
            out = reply                         # the summary stands: only the approve action is carried, not the text again
            if repeated:                        # the model said it word for word before: never the same text twice
                other = ML.point_at_button(lang, ML.previous_replies(messages))
                log.warning('LED_REPEATED_REPLY project=%s replaced=%s', project_id, bool(other))
                out = other or reply
        turn.reply = (out or '').strip() or T['nothing']
        turn.questions, turn.asked_in_words = [], []
        turn.brief_row = row
        log.info('INTAKE_PROGRESS turn=%s open=%s asked=%s forced=%s', sum(1 for m in messages if m.get('role') == 'customer'), len(open_now),
                 len(asked), bool(forced))     # one line a turn, no customer text: the loops of production are visible in the log
        turn.interpretation = {**(turn.interpretation or {}), 'led': {
            'asks': asked if FC.question_count(turn.reply) else [], 'question': FC.question_count(turn.reply) > 0, 'progress': progress or issued,
            'ready': interp.ready is True, 'forced': bool(forced), 'closed': bool(will_close), 'refused': refused, 'open': len(ML.led_context(row.brief, messages, summary_fp=None, current_fp=None)['open_items']),
            **({'summary_fp': row.fingerprint} if carried else {}), **({'changes': len(changes)} if changes else {}),
            **({'note': note} if note else {}), **({'asked_change': True} if asks_change else {})}}
        return turn

    _LED_SENSITIVE = ('personal_data', 'access_scope', 'content_only')

    def _led_typed_answer(self, project_id, account_id, row, previous, message, last_reply=''):
        """(row, answered): the customer's typed answer to the sensitive question(s) of the last led reply, read like the `owner` behaviour reads it."""
        from ..intake import conversation_agent as agent
        ids = list(previous.get('asks') or ())
        access = d.BY_ID['access_scope']
        if 'access_scope' not in ids and access.he[:40] in (last_reply or ''):
            ids.append('access_scope')          # the conversation showed the access question in words (the card, the model's own text): it was asked
        awaited = [d.BY_ID[i] for i in ids if i in d.BY_ID and i in self._LED_SENSITIVE]
        if not awaited or not message:
            return row, False
        lines = len(ids)
        got = agent.read_answers(awaited, message, lines=lines)
        for qid, value in agent.labelled_answers(message).items():
            if qid in self._LED_SENSITIVE and qid not in got:
                got[qid] = value
        got = {k: v for k, v in got.items() if k in self._LED_SENSITIVE and v in {o.value for o in d.BY_ID[k].options}}
        if not got:
            if any(q.id == 'access_scope' for q in awaited) and (row.brief.fields.get('access_scope') or {}).get('source') != 'answer':
                # round 8: an answer to the access question that no option reads ("לא יודע", "תחליטו אתם", free words) is not replaced in silence:
                # the declared default that follows says what they wrote
                entry = dict(row.brief.assets.get(L.KEY) or {})
                quote = ' '.join(message.split())[:160]
                if entry.get('access_said') != quote:
                    brief = d.Brief.from_dict(json.loads(json.dumps(row.brief.to_dict())))
                    brief.assets[L.KEY] = {**entry, 'access_said': quote}
                    return self.briefs.save(project_id=project_id, account_id=account_id, brief=brief, expected_revision=row.revision), False
            return row, False
        direct, proposal = self._propose_sensitive({k: v for k, v in got.items() if k != 'access_scope'}, awaited, message, lines)
        if 'access_scope' in got:       # a choice of one of the three options the question itself lists, by its number or its own words: the customer's decision
            direct['access_scope'] = got['access_scope']
        brief = d.Brief.from_dict(json.loads(json.dumps(row.brief.to_dict())))
        entry = dict(brief.assets.get(L.KEY) or {})
        proposed = dict(entry.get('proposed') or {})
        changed = False
        for field_, value in direct.items():
            if (brief.fields.get(field_) or {}).get('value') == value and (brief.fields.get(field_) or {}).get('source') == 'answer':
                continue
            if field_ == 'access_scope' and (brief.fields.get('login') or {}).get('source') not in ('answer', 'message'):
                # round 7: like `main`, a site whose customer never mentioned a sign-in is "no sign-in" (a default) BEFORE the access answer is applied;
                # without it the catalog's own rule (the access question applies only with login none) drops the answer again in silence
                brief.fields['login'] = {'value': 'none', 'source': 'default', 'question_id': 'login', 'confidence': 'inferred'}
            brief = d.answer(brief, {field_: value})
            if field_ == 'access_scope' and 'access_scope' not in brief.fields:
                # a sign-in the customer WANTS keeps the access question not applicable: their answer is not applied, and it is not lost in silence either
                entry = {**entry, 'access_said': ' '.join(message.split())[:160]}
            proposed.pop(field_, None)
            changed = True
        if proposal and proposal[0] not in direct:
            proposed[proposal[0]] = {'value': proposal[1], 'quote': ' '.join(message.split())[:160]}
            changed = True
        if not changed:
            return row, False
        if proposed:
            brief.assets[L.KEY] = {**entry, 'proposed': proposed}
        elif entry:
            brief.assets[L.KEY] = {k: v for k, v in entry.items() if k != 'proposed'}
        logging.getLogger(__name__).info('LED_TYPED_ANSWER project=%s direct=%s proposed=%s', project_id, ','.join(sorted(direct)), proposal[0] if proposal else '')
        return self.briefs.save(project_id=project_id, account_id=account_id, brief=brief, expected_revision=row.revision), bool(direct)

    def _led_stated(self, project_id, account_id, row, said):
        """What the customer's own words EXCLUDE (sign-in, payments, personal data) is read from their quote by the negation reader, and is used for two
        things only: it is not asked, and the platform's declared default says so ("מתוך הבקשה שלכם", with the quote). It is never recorded as the
        customer's decision (that is the button's). A later sentence that says the opposite takes it back, and the item is open again."""
        quotes = ML.exclusion_quotes(said)
        brief = d.Brief.from_dict(json.loads(json.dumps(row.brief.to_dict())))
        entry = dict(brief.assets.get(L.KEY) or {})
        fields = dict(entry.get('fields') or {})
        for topic, key in (('login', 'no_signin'), ('payment', 'no_payments'), ('personal', 'no_accounts')):
            if topic in quotes:
                quote = quotes[topic]
                fields[key] = {'value': ML.EXCLUDED_NAMES[topic], 'quote': quote}
            else:
                fields.pop(key, None)
        for topic, field_, value in (('login', 'login', 'none'), ('personal', 'personal_data', 'no')):
            held = brief.fields.get(field_) or {}
            if topic in quotes:
                if held.get('source') not in ('answer', 'message') and held.get('confidence') != 'safe_default':
                    brief.fields[field_] = {'value': value, 'source': 'default', 'question_id': field_, 'confidence': 'declared_default',
                                            'explicit': quotes[topic], 'led': True}
            elif held.get('led'):
                brief.fields.pop(field_, None)       # the customer said the other way later: the default is withdrawn and the item is open again
        proposed = {k: v for k, v in (entry.get('proposed') or {}).items() if not v.get('words')}
        collects = ML.collect_quote(said)
        if collects and (brief.fields.get('personal_data') or {}).get('source') not in ('answer', 'message'):
            proposed['personal_data'] = {'value': 'yes', 'quote': collects, 'words': True}      # their words say it collects: never defaulted to "no"
            held = brief.fields.get('personal_data') or {}
            if held.get('confidence') in ('safe_default', 'declared_default'):
                brief.fields.pop('personal_data', None)
        entry = {k: v for k, v in entry.items() if k != 'proposed'}
        entry = {**entry, **({'proposed': proposed} if proposed else {})}
        if fields:
            entry['fields'] = fields
        elif entry:
            entry['fields'] = {}
        if entry:
            brief.assets[L.KEY] = entry
        if brief.fingerprint() == row.fingerprint:
            return row
        return self.briefs.save(project_id=project_id, account_id=account_id, brief=brief, expected_revision=row.revision)

    def _led_normalize(self, project_id, account_id, row):
        """The brief as the customer's request really is: what the catalog finds not applicable is dropped (the same step every save of the brief
        takes). A new revision only when something was dropped."""
        brief = d.Brief.from_dict(json.loads(json.dumps(row.brief.to_dict())))
        d._drop_inapplicable(brief)
        if brief.fingerprint() == row.fingerprint:
            return row
        return self.briefs.save(project_id=project_id, account_id=account_id, brief=brief, expected_revision=row.revision)

    def _led_summary(self, project_id, account_id, row, lang, T, turn):
        """(row, lines | None, note | None): close every open item with a declared default, exclude by name what the platform cannot build,
        then the summary (gate 1, built from the brief) with the price and the approve action. Never a question: when the summary cannot be
        shown, the note says why and there is no approve action."""
        log = logging.getLogger(__name__)
        row = self._led_close(project_id, account_id, row, lang)
        turn.brief_row = row
        if not row.complete:
            log.error('LED_NOT_COMPLETE project=%s missing=%s', project_id, d.missing(row.brief))
            return row, None, 'incomplete'
        row = self._led_exclude(project_id, account_id, row, lang)
        row = self._led_close(project_id, account_id, row, lang)        # the exclusion of a sign-in can open the access question or drop a field again; the close is idempotent
        turn.brief_row = row
        feas = self._feasibility(row)
        if not feas.get('buildable'):
            blocked = [f for f in feas.get('findings', []) if f['outcome'] in (F.BLOCKED, F.UNSUPPORTED, F.UNKNOWN)]
            turn.blocked = [f['item'] for f in blocked]
            log.error('LED_BLOCKED_NOT_EXCLUDABLE project=%s items=%s', project_id, turn.blocked)
            return row, [str(self._blocked_reply(blocked, lang))], 'blocked'
        if self._spec_ok(project_id, row):          # nothing changed since gate 1: the verified plan stands
            turn.plan, turn.plan_id, turn.contract = self._approved_plan(project_id, row)
            turn.actions.append({'type': 'show_plan', 'brief_revision': row.revision})
            return row, [self._admission_block(project_id, row, lang) or T['ready_again']], None
        row = self._led_unpriced(project_id, account_id, row, lang)
        turn.brief_row = row
        unpriced = self._unpriced_gate(project_id, account_id, row, lang, turn)
        turn.questions = []
        if unpriced:
            log.error('LED_UNPRICED_NOT_EXCLUDABLE project=%s', project_id)
            return row, [str(x) for x in unpriced], 'unpriced'
        lines = self._gate1(turn, row, lang, project_id)
        if turn.gate != 'spec':                     # the contract still holds a question nothing in the conversation can answer
            log.error('LED_CONTRACT_QUESTION_UNANSWERABLE project=%s ids=%s', project_id, (turn.interpretation or {}).get('gate1_held'))
            turn.questions = []
            turn.actions = [a for a in turn.actions if a.get('type') not in ('edit_requirements', 'approve_spec')]
            (turn.interpretation or {}).pop('contract_asked', None)
            return row, None, 'contract'
        from ..intake import conversation_agent as _agent
        business = _agent.stated_name(d.customer_text(row.brief)) if d.is_website(row.brief) else None
        if business and not any(business in x for x in lines):
            lines.insert(2, ('שם העסק: ' if lang == 'he' else 'Business name: ') + business)      # the card says the name the request now holds
        # what is not built is said by NAME, from the brief: sign-in and what has no capability key of its own (the gate's own line says the rest)
        return row, lines, None

    def _led_close(self, project_id, account_id, row, lang, only=None):
        """Every open item settled, loudly, with a declared default (never silently): the delegable ones by the platform's recommendation, the
        sensitive ones by the privacy-safe value (shown in the summary as such), the persistence decision of the contract by "stores nothing",
        the rest recorded as not answered. Idempotent: a second close of the same brief changes nothing."""
        import dataclasses
        import types
        brief = d.Brief.from_dict(json.loads(json.dumps(row.brief.to_dict())))
        if only is None:
            base = DeterministicInterpreter().interpret('', brief)
            brief = intake_agent.apply(brief, dataclasses.replace(base, delegate_rest=True)).brief
        entry = dict(brief.assets.get(L.KEY) or {})
        closed, defaults, names = dict(entry.get('closed') or {}), dict(entry.get('defaults') or {}), dict(entry.get('closed_names') or {})
        for q in list(d.must_ask(brief)):
            if only is not None and q.id not in only and q.field not in only:
                continue                        # an item asked out settles alone, now; the rest waits for its own turn
            said_so = ((entry.get('proposed') or {}).get(q.field) or {}) if q.field in SAFE_DEFAULT else {}
            if said_so:                         # the customer's own words proposed a value: it is the declared default, never the opposite
                brief.fields[q.field] = {'value': said_so['value'], 'source': 'default', 'question_id': q.id, 'confidence': 'declared_default',
                                         'explicit': said_so['quote'], 'led': True}
                defaults[q.field] = ML.proposed_said(q.field, said_so['value'], said_so['quote'])
            elif q.field in SAFE_DEFAULT and not self._default_contradicts(brief, q.field):
                brief.fields[q.field] = {'value': SAFE_DEFAULT[q.field], 'source': 'default', 'question_id': q.id, 'confidence': SAFE_CONFIDENCE}
                if q.field == 'access_scope' and not d.confirmed(brief, 'personal_data'):
                    brief.fields['personal_data'] = {'value': 'no', 'source': 'default', 'question_id': q.id, 'confidence': SAFE_CONFIDENCE}
            else:
                self._lead_close(project_id, q, brief, closed, defaults, names, 'led')
        # round 5, B-1/B-3: personal data kept + no sign-in + outside visitors is the contradiction `main` settles by ASKING who sees the list and, when the
        # question stays unanswered, by the declared default L.ACCESS_DEFAULT (said in the summary with its value). The led close takes the same default,
        # never a silent one, and only when the customer has not decided it
        vals = brief.values()
        if (vals.get('personal_data') == 'yes' and vals.get('audience') in ('public', 'both') and 'access_scope' not in brief.fields
                and (only is None or 'access_scope' in only or 'personal_data' in only)):
            # round 8: whatever the sign-in decision is (none, excluded, or wanted), kept details + outside visitors + no decision on who sees the list
            # get the declared default, as `main` gives it; an unset sign-in is "none" (inferred) exactly as `main` writes it
            if 'login' not in brief.fields:
                brief.fields['login'] = {'value': 'none', 'source': 'default', 'question_id': 'login', 'confidence': 'inferred'}
            brief.fields['access_scope'] = {'value': L.ACCESS_DEFAULT, 'source': 'default', 'question_id': 'access_scope',
                                            'confidence': 'declared_default', 'explicit': L.ACCESS_DEFAULT_EN}
            defaults['access_scope'] = ML.access_said(entry.get('access_said') or '')
            closed['access_scope'] = 'led'
            names['access_scope'] = {'he': _plain_question(d.BY_ID['access_scope'], 'he'), 'en': _plain_question(d.BY_ID['access_scope'], 'en')}
        if only is not None:
            brief.open_material = [f for f in (brief.open_material or ()) if f not in only]
            brief.assets[L.KEY] = {**entry, 'closed': closed, 'closed_names': names, 'defaults': defaults}
            if brief.fingerprint() == row.fingerprint:
                return row
            return self.briefs.save(project_id=project_id, account_id=account_id, brief=brief, expected_revision=row.revision)
        for f in brief.open_material or ():
            if f not in d.BY_ID and f not in names:
                names[f] = {'he': str(f), 'en': str(f)}
        for _ in range(3):             # a settled question may surface the next one of the contract: bounded
            changed = False
            for oq in self._contract_open(types.SimpleNamespace(brief=brief)):
                field = self._CONTRACT_CARD.get(oq.id)
                card = d.BY_ID.get(field) if field else None
                if oq.id in d.PICTURE_QUESTIONS:       # the contract's picture questions have their own stated default (said in the summary)
                    changed = d.record_picture_answer(brief, oq.id, None) or changed
                elif card is not None and (brief.fields.get(field) or {}).get('source') != 'answer':
                    keeps = (brief.fields.get('personal_data') or {}).get('value') == 'yes'       # round 5: their words keep details -> the site keeps records
                    brief.fields[field] = {'value': 'no' if keeps else 'yes', 'source': 'default', 'question_id': card.id, 'confidence': 'declared_default',
                                           'explicit': ('declared default: the site keeps what visitors fill in, as the request says' if keeps
                                                        else 'declared default: the site stores nothing from visitors')}
                    defaults[field] = ML.DEFAULT_RECORDS if keeps else ML.DEFAULT_PERSISTENCE
                    changed = True
            if not changed:
                break
        brief.open_material, brief.detector = [], True
        brief.assets[L.KEY] = {**entry, 'closed': closed, 'closed_names': names, 'defaults': defaults}
        if not entry and not (closed or defaults or names):
            brief.assets.pop(L.KEY, None)               # nothing was closed: the brief carries no empty record (idempotent)
        if brief.fingerprint() == row.fingerprint and d.complete(brief) == row.complete and not row.brief.open_material:
            return row
        return self.briefs.save(project_id=project_id, account_id=account_id, brief=brief, expected_revision=row.revision)

    def _led_exclude(self, project_id, account_id, row, lang):
        """What the gate finds blocked and the conversation may exclude (sign-in, an integration) is declared NOT included, by name, and the
        request goes on without it: it never holds the approve button (the owner, 2026-12-16). Stored on the brief, so the contract, the
        summary and the build all read the same exclusion."""
        pairs = self._led_unbuildable(row, lang)
        if not pairs:
            return row
        tokens = [t for t, _ in pairs]
        brief = d.Brief.from_dict(json.loads(json.dumps(row.brief.to_dict())))
        brief.hints['led_not_built'] = ','.join(dict.fromkeys(d._csv(brief, 'led_not_built') + tokens))
        if 'login' in tokens:
            brief.fields['login'] = {'value': 'none', 'source': 'default', 'question_id': 'login', 'confidence': 'declared_default',
                                     'explicit': 'declared: sign-in is not built here; the product is built without it'}
        if 'login' in tokens and (brief.fields.get('access_scope') or {}).get('value') == 'add_login':
            # round 8: "(2) you sign in with a password" cannot be built here; it never blocks the button: the access is settled by the declared default and
            # the card says what they chose and why it was not kept
            choice = next(o for o in d.BY_ID['access_scope'].options if o.value == 'add_login')
            brief.fields['access_scope'] = {'value': L.ACCESS_DEFAULT, 'source': 'default', 'question_id': 'access_scope',
                                            'confidence': 'declared_default', 'explicit': L.ACCESS_DEFAULT_EN}
            entry = dict(brief.assets.get(L.KEY) or {})
            entry['defaults'] = {**(entry.get('defaults') or {}), 'access_scope': ML.access_said(d._label(d.BY_ID['access_scope'], 'add_login', lang).split(': ', 1)[-1])}
            brief.assets[L.KEY] = entry
        caps = [ML.CAP_KEYS[t] for t in tokens if t in ML.CAP_KEYS]
        if caps:
            brief.hints['declined'] = ','.join(dict.fromkeys(d._csv(brief, 'declined') + caps))       # the build's own exclusion line
        logging.getLogger(__name__).warning('LED_NOT_BUILT project=%s items=%s', project_id, ','.join(tokens))
        if brief.fingerprint() == row.fingerprint:
            return row
        return self.briefs.save(project_id=project_id, account_id=account_id, brief=brief, expected_revision=row.revision)

    def _waiting_without(self, row, known: bool) -> list:
        """What blocks the build, when some of it may be left out and the customer has not decided on it: once the request is known (the same
        moment the blocker was always said), and from then on until they decide. Else []."""
        pending = set(d.pending_unavailable(row.brief)) & set(_BLOCKED_CAP.values())
        if not pending and not known:
            return []
        blocked = [f for f in self._feasibility(row).get('findings', []) if f['outcome'] in (F.BLOCKED, F.UNSUPPORTED)
                   and f['item'] != 'unresolved requirement']       # an open question, this very one too, is asked in its own turn
        ask = {_BLOCKED_CAP[f['item']] for f in blocked if f['outcome'] == F.BLOCKED and f['item'] in _BLOCKED_CAP}
        return blocked if (ask if known else ask & pending) else []

    def _ask_without(self, project_id, account_id, row, blocked, lang, turn) -> str:
        """What is blocked and may be left out is ASKED, with the gate's own question and its two buttons (as _unpriced_gate does), never only
        said: until #753 the reply was "write to me if you want it built without", nothing recorded the answer, and it came back for ever."""
        keys = {_BLOCKED_CAP[f['item']] for f in blocked if f['item'] in _BLOCKED_CAP and f['outcome'] == F.BLOCKED}
        if not keys <= set(d.pending_unavailable(row.brief)):
            new = d.Brief.from_dict(json.loads(json.dumps(row.brief.to_dict())))
            new.hints['unpriced'] = ','.join(sorted(set(d.unpriced_keys(new)) | keys))
            new.fields.pop('unavailable', None)
            turn.brief_row = self.briefs.save(project_id=project_id, account_id=account_id, brief=new, expected_revision=row.revision)
        turn.questions = [d.BY_ID['unavailable']]
        return {'he': 'בחרו למטה, או כתבו כאן "בלי זה".', 'ar': 'اختاروا في الأسفل، أو اكتبوا هنا "بدون هذا".'}.get(
            lang, 'Choose below, or write "without it" here.')

    def _chat_removal(self, project_id, account_id, row, message, lang, decided=None, only=None, pointable=True, named=None):
        """(row, sentence) when the message is a removal or a way back (chat_removal.read), else None. Writes the same brief revision as the plan
        screen's button (capability_dismissal.with_dismissed); a model is never called. While "build without it?" is open (#753) the plan is read as
        it will be once that is answered; `decided`: this very message answered it, so only what else it removes is added here."""
        from . import chat_removal as CR
        from .. import capability_dismissal as CD
        open_items = d.pending_unavailable(row.brief)
        if self.admission is None or not (row.complete or open_items) or not CR.candidate(message):      # no plan to remove from yet, or not this kind of sentence: no plan is computed
            return None
        view = row
        if open_items:
            brief = d.answer(d.Brief.from_dict(json.loads(json.dumps(row.brief.to_dict()))), decided or {'unavailable': 'build_without'})
            if not (d.complete(brief) or d.catalog_complete(brief)):      # the same moment the question itself is asked (_waiting_without)
                return None
            view = SimpleNamespace(**{**vars(row), 'brief': brief, 'complete': True})
        try:
            preview = self.admission(project_id, view, lang) or {}
        except Exception:      # a bug here never silences the conversation
            logging.getLogger(__name__).warning('chat removal check failed for %s', project_id, exc_info=True)
            return None
        # 2026-12-24: what is not ready on our side blocks too (the plan screen's "חלק מהאפליקציה עוד לא מוכן: משימות מתוזמנות"), and what only
        # the request's words asked for can be removed the same way. One rule of what blocks, shared with the plan screen's button.
        blocked = CD.blocking(preview)
        infra = [i['kind'] for i in preview.get('infrastructure') or [] if i.get('kind') and i.get('required')]
        rows = [c for c in preview.get('capabilities') or [] if c.get('key')]
        plan_keys = [c['key'] for c in rows] + infra
        own = [c['key'] for c in rows if not (c.get('dependency') or str(c.get('purpose') or '').startswith(CD.DEPENDENCY_PURPOSE))] + infra
        have = CD.dismissed_keys(row.brief)
        from ..product_architect import scheduled_words
        reading = CR.read(message, plan_keys=plan_keys, blocked=blocked, dismissed=have, own=own,
                          causes={'scheduled_http': scheduled_words(d.customer_text(view.brief))},
                          built=bool((self.context(project_id) or {}).get('latest_version_id')), only=only,
                          # at "build without it?" a pointing form takes only what main took; the newly releasable kinds leave by name or "תשחרר"
                          pointable=pointable and (not open_items or CR.releases_all(message)), named_keys=named,
                          last=next((t['released'] for m in reversed(self.store.messages_for(project_id, limit=12))
                                     for t in [m.get('interpretation') or {}] if t.get('released')), None))
        if reading is None or (open_items and not reading.keys):
            return None
        if open_items and decided is None:      # what is still open keeps the plan blocked: no approval is promised
            reading = replace(reading, still=list(dict.fromkeys(reading.still + open_items)))
        if reading.keys:
            keys = have + reading.keys if reading.action == 'remove' else [k for k in have if k not in reading.keys]
            row = self.briefs.save(project_id=project_id, account_id=account_id, brief=CD.with_dismissed(row.brief, keys, blocking=blocked),
                                   expected_revision=row.revision)
            _GONE.set(list(reading.keys) if reading.action == 'remove' else None)
        held = False
        if reading.action == 'remove' and reading.keys and not reading.left and not reading.still:
            # the approval is promised only when the plan really opens: with sign-in asked for and not buildable the chat said "approve: the
            # button below" over a plan whose only action was to edit the request (review of #979, 4). A failed check promises nothing.
            after = row
            if open_items:      # this very message also answered "build without it?" (`decided`): the plan is read as it is once that is recorded
                answered = d.answer(d.Brief.from_dict(json.loads(json.dumps(row.brief.to_dict()))), decided)
                after = SimpleNamespace(**{**vars(row), 'brief': answered, 'complete': True})
            try:
                held = bool((self.admission(project_id, after, lang) or {}).get('blockers')) or self._feasibility(after).get('buildable') is False
            except Exception:
                logging.getLogger(__name__).warning('chat removal re-check failed for %s', project_id, exc_info=True)
                held = True
        return row, CR.say(reading, lang, held=held)

    def _led_unpriced(self, project_id, account_id, row, lang):
        """The capabilities the admission check finds unpriced and the conversation may exclude are declared excluded (the same exclusion the
        "build without it" button records), never asked. What cannot be excluded (infrastructure) stays for _unpriced_gate to say."""
        if self.admission is None:
            return row
        from .. import build_readiness as R
        try:
            preview = self.admission(project_id, row, lang) or {}
        except Exception:
            logging.getLogger(__name__).warning('unpriced check failed for %s', project_id, exc_info=True)
            return row
        keys = list(dict.fromkeys(k for b in preview.get('blockers') or [] if b.get('code') == 'cost_quote_unknown'
                                  for k in b.get('capability_keys') or []))
        declined = set(d.customer_exclusions(row.brief))
        ask = [k for k in keys if R.excludable(k) and k not in declined]
        if not ask:
            return row
        brief = d.Brief.from_dict(json.loads(json.dumps(row.brief.to_dict())))
        brief.hints['unpriced'] = ','.join(sorted(set(d.unpriced_keys(brief)) | set(ask)))
        brief.hints['declined'] = ','.join(dict.fromkeys(d._csv(brief, 'declined') + ask))
        logging.getLogger(__name__).warning('LED_NOT_BUILT project=%s items=%s', project_id, ','.join(ask))
        return self.briefs.save(project_id=project_id, account_id=account_id, brief=brief, expected_revision=row.revision)

    def _conversation_usage(self, project_id, account_id) -> dict | None:
        """The conversation's tokens and cost so far, as reported per call (owner 2026-11-18). The reservations are the
        source of truth: a recount by SQL equals this. Never fails the turn: an error is kept as `usage_error`."""
        svc = self.reservations
        if svc is None or not account_id or not hasattr(svc, 'conversation_usage'):
            return None
        from ..intake import conversation_agent as agent
        try:
            u = svc.conversation_usage(f'project:{account_id}:{project_id}')
        except Exception as exc:
            logging.getLogger(__name__).error('INTAKE_CONVERSATION_USAGE_FAILED project=%s: %s: %s', project_id,
                                              type(exc).__name__, str(exc)[:200])
            return {'usage_error': type(exc).__name__}
        u = {**u, 'max_turns': agent.MAX_TURNS if agent.enabled() else None}
        logging.getLogger(__name__).info(
            'INTAKE_CONVERSATION_USAGE project=%s turns=%s input_tokens=%s output_tokens=%s settled_usd=%s held_usd=%s '
            'unknown=%s open=%s models=%s', project_id, u['turns'], u['input_tokens'], u['output_tokens'],
            u['settled_usd'], u['held_usd'], u['unknown_calls'], u['open_calls'], ','.join(u['models']))
        return u

    def _turn_limit(self, project_id, interp, answers) -> dict | None:
        """The conversation limit this turn runs into, or None. The paid call was refused (interp.limit) -- or the message
        took the free lane (a greeting, "תודה") after the conversation had stopped: it never reaches the model, and
        must not read "the provider is busy" (skeptic of the D10 plan, 2026-11-18). A button answer is free and goes on."""
        limit = getattr(interp, 'limit', None) if interp is not None else None
        if limit:
            return dict(limit)
        if answers:
            return None
        if interp is None or str(getattr(interp, 'interpreter', '')).startswith('model') or \
                getattr(interp, 'reservation_id', None):
            # a paid call ran (its reply may be late): its own outcome stands, never a carried 'daily' (D10 review)
            return None
        closed = self._closed(project_id)
        if closed:
            return {'kind': closed, 'source': 'carried'}
        prev = self._last_assistant(project_id)
        carried = ((prev or {}).get('interpretation') or {}).get('limit')
        if carried and carried.get('kind') == 'daily':      # a pause carries to the very next message only
            return {'kind': 'daily', 'source': 'carried'}
        return None

    def _closed(self, project_id) -> str | None:
        """'budget' or 'turns' when the conversation was closed at that limit; 'daily' and 'busy' pass by themselves and
        close nothing. D10 review: read from the last assistant message that CARRIES a limit, not the last message --
        a button answer, an intent reply or an image turn in between stores none and used to reopen the paid path."""
        try:
            msgs = self.store.messages_for(project_id, limit=200)
        except Exception:
            return None
        for m in reversed(msgs):
            if m.get('role') != 'assistant':
                continue
            kind = (((m.get('interpretation') or {}).get('limit')) or {}).get('kind')
            if kind:
                # the owner, 2026-11-23: there is no turn cap, so a conversation closed at the old 8 turns is open again
                return kind if kind == 'budget' else None
        return None

    def _last_assistant(self, project_id) -> dict | None:
        try:
            msgs = self.store.messages_for(project_id, limit=6)
        except Exception:
            return None
        return next((m for m in reversed(msgs) if m.get('role') == 'assistant'), None)

    def _closing_turn(self, project_id, turn, row, limit, parts, lang, T):
        """Owner 2026-11-18: an overrun stops the conversation and does not crash it. No question and no card: the reply
        says why the assistant stopped, keeps what this message recorded, and leads to the way on -- the summary with
        its approval when the spec is ready (gate 1, built above at no model cost), else the specification tab."""
        kind = limit.get('kind') if limit.get('kind') in ('budget', 'turns', 'daily', 'busy') else 'budget'
        prev = self._last_assistant(project_id)
        prev_limit = ((prev or {}).get('interpretation') or {}).get('limit') or {}
        prev_text = (prev or {}).get('content') or ''
        if kind == 'busy':
            # the turn cap is reached only by calls still in flight: not a closing, the next message may go through.
            # Two in a row never repeat (warehouse 113), and a turn that completed the spec keeps its summary and
            # the gate-1 approval it offers (D10 review: the approve button came without the summary or the cost).
            turn.questions, turn.asked_in_words = [], []
            intro = T['limit_busy_alt'] if prev_text.startswith(T['limit_busy']) else T['limit_busy']
            if any(a.get('type') in ('approve_spec', 'show_plan') for a in turn.actions):
                turn.reply = re.sub(r'\n +', '\n', ' '.join(x for x in [intro, *parts] if x)).strip()
            else:
                got = [x for x in parts if x.startswith((T['got'], T['corrected']))]
                turn.reply = ' '.join([intro, *got]).strip()
            turn.interpretation = {**(turn.interpretation or {}), 'limit': {'kind': 'busy',
                                                                           'source': limit.get('source', 'reserve')}}
            return turn
        closing = ('budget', 'turns')
        if kind in closing and prev_limit.get('kind') in closing:
            # warehouse 113: never the same message twice in a row -- the follow-up wording alternates. Only after a
            # closing: after 'busy' a real stop says why it stopped, and 'daily' keeps saying "later" (D10 review)
            intro = T['limit_still_alt'] if prev_text.startswith(T['limit_still']) else T['limit_still']
        elif kind == 'daily' and prev_limit.get('kind') == 'daily':
            intro = T['limit_daily_alt'] if prev_text.startswith(T['limit_daily']) else T['limit_daily']
        else:
            intro = T[f'limit_{kind}']
        from ..intake import conversation_agent as agent
        if not agent.enabled():
            # the questionnaire accounts (no agent): the model stops, the cards go on -- a button answer is free
            turn.reply = re.sub(r'\n +', '\n', ' '.join(x for x in [intro, *parts] if x)).strip()
            turn.interpretation = {**(turn.interpretation or {}), 'limit': {'kind': kind,
                                                                           'source': limit.get('source', 'reserve')}}
            return turn
        turn.questions, turn.asked_in_words = [], []
        ready = any(a.get('type') in ('approve_spec', 'show_plan') for a in turn.actions)
        if ready:
            lines = [intro, T['limit_ready'], *parts]
        else:
            turn.actions = [a for a in turn.actions if a.get('type') != 'approve_spec']
            names = [_short(f, lang) for f in (row.brief.open_material or ()) if f in d.BY_ID] if row is not None else []
            # what was recorded, what was updated (D10 review: a change made at the limit is told), what blocks
            # the blocker is kept by what it IS (a BlockedPart, tagged where it was made), never by the words it starts
            # with: those are the customer's language, and in Arabic they are not T['blocked'] (the English table)
            got = [x for x in parts if isinstance(x, BlockedPart) or x.startswith((T['got'], T['corrected']))]
            lines = [intro, *got, T['limit_incomplete'].format(missing=', '.join(names[:4])) if names
                     else T['limit_incomplete_any']]
            # D10 review (confirmed): the spec tab edits only answered fields and, with no card, a typed answer is
            # read only against a question that was asked -- so naming the gaps alone was a dead end. One open
            # question the words can answer is asked here and recorded as asked; the next typed message is read
            # against it by words, with no model and no cost.
            ask = self._free_question(row)
            if ask is not None:
                lines += [T['limit_ask'], agent.asked_in_words(ask, lang)]
                turn.asked_in_words = [ask.id]
            elif names:
                lines.append(T['limit_incomplete_any'])
            if row is not None and not any(a.get('type') == 'edit_requirements' for a in turn.actions):
                turn.actions.append({'type': 'edit_requirements', 'brief_revision': row.revision})
        turn.reply = re.sub(r'\n +', '\n', ' '.join(x for x in lines if x)).strip()
        turn.interpretation = {**(turn.interpretation or {}), 'limit': {'kind': kind,
                                                                       'source': limit.get('source', 'reserve')}}
        logging.getLogger(__name__).info('INTAKE_CONVERSATION_STOPPED project=%s kind=%s source=%s ready=%s',
                                         project_id, kind, limit.get('source'), ready)
        return turn

    @staticmethod
    def _free_question(row):
        """The first open field whose answer a typed message can give without a model (a choice question with words),
        or None."""
        from ..intake import conversation_agent as agent
        if row is None:
            return None
        images = {x.id for x in d.IMAGE_QUESTIONS}
        for f in row.brief.open_material or ():
            q = d.BY_ID.get(f)
            if q is not None and q.kind == 'choice' and q.id not in images and agent.WORDS.get(q.id):
                return q
        return None

    def _not_repeated(self, project_id, turn, T) -> str:
        """Warehouse 113: the assistant never sends the same message twice in a row. When nothing moved, it says so in
        other words (and, with a question card, points at the card) instead of repeating itself."""
        if _OFFER.get():                 # the one release question may be asked again: a restated order is never answered with silence
            return turn.reply
        try:
            prev = self.store.messages_for(project_id, limit=6)
        except Exception:
            return turn.reply
        last = next((m for m in reversed(prev) if m.get('role') == 'assistant'), None)
        if not last or (last.get('content') or '').strip() != (turn.reply or '').strip():
            return turn.reply
        if list(((last.get('interpretation') or {}).get('asked') or ())) != [q.id for q in turn.questions]:
            return turn.reply                     # the same short line over a NEW question card is progress, not a repeat
        alt = T['rephrase_q'] if turn.questions else T['rephrase']
        return alt if alt.strip() != (last.get('content') or '').strip() else alt + ' (' + T['ask_one'].rstrip(':') + ')'

    def _fc_subject_named(self, project_id, brief, message='') -> bool:
        """Did the customer name WHAT they want made, anywhere in this conversation? (review of #782, BL-1: ONE definition for the opener and for
        the greeting.) Yes when a field carries the customer's own words or answer, or any customer message -- this one included -- names a
        subject once its pleasantries are taken out ("מה קורה" names none, and `names_a_subject` alone says it does). Once a subject was
        named the opener never reopens: a greeting or thanks after a brief is answered from the layer's real next step."""
        from ..intake import conversation_agent as agent
        from ..intake import agent as intake_agent
        if any(isinstance(f, dict) and f.get('source') in intake_agent.CONFIRMED_SOURCES
               for f in ((brief.fields if brief is not None else None) or {}).values()):
            return True
        texts = [message or ''] + [str(m.get('content') or '') for m in self._messages(project_id) if m.get('role') == 'customer']
        return any(agent.names_a_subject(FC.drop_smalltalk(t)) for t in texts if t.strip())

    @staticmethod
    def _stated(brief) -> dict:
        """What the customer themself put in the brief (their words or their answers): never the defaults the system filled in."""
        return {k: str(v.get('value')) for k, v in ((brief.fields if brief is not None else None) or {}).items()
                if isinstance(v, dict) and v.get('source') in ('message', 'answer')}

    def _fc_finish(self, project_id, turn, lang, message, revision_before=None, stated_before=None, request_key=None) -> None:
        """The free-conversation agent (OMNI_INTAKE_CONVERSATION=owner, the owner's account only), applied to the final reply:
          * a question that was already asked in this conversation is never asked again: the conversation is CLOSED, loudly (an error in
            the log, the reply says so, the customer is led to the specification) -- and stays closed;
          * at most one question in the reply; a sentence that says sound / music / 3D / graphics cannot be built stays only when the
            feasibility gate found something this turn (a model's own words never decide what the platform builds);
          * the first reply that asks opens with one short greeting (the extra model call writes it when a writer is set and the
            per-brief bound allows; otherwise the fixed words);
          * the reply ends with one clear next step.
        Nothing here asks, records or approves: it only shapes the words and closes; the stored `fc` says what it did."""
        if turn.keep_none in ('ask', 'again'):
            return                             # one question, asked at most twice (_keep_none): nothing to shape or to close
        log = logging.getLogger(__name__)
        messages = self._messages(project_id)
        try:                                   # `_messages` turns a read error into [], which would read as "no call made yet": the cap needs the truth
            self.store.messages_for(project_id, limit=500)
            read_ok = True
        except Exception:
            read_ok = False
            log.error('FC_MESSAGES_UNREADABLE project=%s: no model call this turn (the cap cannot be counted)', project_id)
        said = [m for m in messages if m.get('role') == 'assistant']
        before = [x for m in said for x in ((m.get('interpretation') or {}).get('asked') or ())]
        asking = [q.id for q in turn.questions] + list(getattr(turn, 'asked_in_words', None) or ())
        contract_q = (turn.interpretation or {}).get('contract_asked')
        if contract_q in _PERSISTENCE_ASKS and contract_q not in asking and not turn.questions:
            # the build contract's own persistence question, asked in words: nothing the customer types is read as its answer (it has no card
            # for a game and nowhere to record one), so it was never counted, and it came back for ever (the owner's live run of
            # 2026-12-16). It is recorded as asked like any question: the second time it would come, the conversation is closed, loudly.
            turn.asked_in_words = list(getattr(turn, 'asked_in_words', None) or ()) + [contract_q]
            asking = asking + [contract_q]
        if len(set(asking)) > FC.MAX_QUESTIONS:
            # ONE question per reply: the first in the catalog's own order (sign-in, then personal details) is the one recorded as
            # asked; the others stay open in the brief and come one at a time, each when it is its turn
            order = {q.id: i for i, q in enumerate(d.QUESTIONS)}
            keep = sorted(dict.fromkeys(asking), key=lambda x: order.get(x, 99))[:FC.MAX_QUESTIONS]
            turn.questions = [q for q in turn.questions if q.id in keep]
            turn.asked_in_words = [x for x in (getattr(turn, 'asked_in_words', None) or ()) if x in keep]
            asking = [q.id for q in turn.questions] + list(turn.asked_in_words)
        if FC.asks_to_explain(message) and said and turn.intent != 'missing' and asking:
            prev = list(((said[-1].get('interpretation') or {}).get('asked') or ()))
            q = d.BY_ID.get(prev[0]) if len(prev) == 1 else None
            if q is not None and q.id not in asking and before.count(q.id) < 2 and q.why(lang):
                turn.reply = (q.why(lang) + ' ' + turn.reply).strip()      # the layer moves on: the question just asked is explained first
        if FC.asks_to_explain(message) and said and turn.intent != 'missing' and not asking:
            # "מה זאת אומרת?" to the last catalog question: it is explained and asked once more (the layer would have moved on to the next
            # fact); a second explain request is not another ask, and a question asked twice already is never asked again
            prev = list(((said[-1].get('interpretation') or {}).get('asked') or ()))
            q = d.BY_ID.get(prev[0]) if len(prev) == 1 else None
            if q is not None and before.count(q.id) < 2:
                from ..intake import conversation_agent as agent
                turn.reply = ' '.join(x for x in (q.why(lang), agent.asked_in_words(q, lang)) if x).strip()
                turn.questions, turn.asked_in_words = [], [q.id]
                asking = [q.id]
                turn.interpretation = {**(turn.interpretation or {}), 'fc': {'explained': q.id}}
        # a turn that offers the approval (the summary, a ready plan) is never closed and never loses its buttons: it is the way on
        ready = bool(turn.gate) or any(a.get('type') in ('approve_spec', 'approve_build', 'show_plan') for a in turn.actions)
        # a repeat is ANY earlier ask of the same question in this conversation (review of #775, BL-1): not only the previous reply's. Not a
        # repeat: a question the customer's words just re-opened by changing the brief; the 'what is missing?' intent (it lists, it does
        # not ask); and a request to explain, once.
        # ... except a clarification the customer asked for ("מה זאת אומרת?"): explained once, not closed. A question the brief already
        # closed (declared default or skipped) is never asked again.
        closed_before = set(((turn.brief_row.brief.assets.get(L.KEY) or {}).get('closed') or ())) if turn.brief_row is not None else set()
        explain = turn.explained or FC.asks_to_explain(message) or bool(getattr(turn, 'fc_greeting', False))
        stated_now = self._stated(turn.brief_row.brief) if turn.brief_row is not None else None

        def reopened(x):      # the customer's own words changed THIS question's field (or one it depends on) since it was last asked
            if stated_now is None:
                return False
            # what the brief held when x was last asked (`fc_stated`, stored on that reply): a change of ANY later turn counts (review of
            # #775, follow-up 1: content_only answered "no" at T5, the personal-data button at T7, a fair re-ask at T8 was closed because
            # only the start of T8 was compared). A reply stored before this record existed falls back to the start of this turn.
            snap = next(((m.get('interpretation') or {}).get('fc_stated') for m in reversed(said)
                         if x in ((m.get('interpretation') or {}).get('asked') or ()) and (m.get('interpretation') or {}).get('fc_stated') is not None), None)
            if snap is not None:
                return any(FC.stamp(stated_now.get(f)) != snap.get(f) for f in FC.related_fields(x))
            return stated_before is not None and any(stated_now.get(f) != stated_before.get(f) for f in FC.related_fields(x))
        repeats = [x for x in asking if turn.intent != 'missing' and (x in closed_before or (
            x in before and not (explain and before.count(x) < 2) and not reopened(x)))]
        # a blocker the platform already said twice, with nothing changed in the brief since: said a third time it would be a loop
        said_blocked = [x for m in said for x in ((m.get('interpretation') or {}).get('blocked') or ())]
        again = bool(turn.blocked and all(said_blocked.count(b) >= 2 for b in turn.blocked) and turn.brief_row is not None
                     and turn.brief_row.revision == revision_before)
        record = {}
        stamps = {f: FC.stamp(v) for f, v in (stated_now or {}).items()}      # what the brief held at this ask (read by reopened())
        if (repeats or again) and not ready:
            why = repeats[0] if repeats else 'blocked:' + ','.join(turn.blocked)
            log.error('FC_REPEAT_CLOSED project=%s question=%s', project_id, why)
            turn.reply = FC.closed_words(lang, blocker=again and not repeats)
            # the closed question stays recorded as the one last asked, so the customer's next typed words are still read against it
            # (a closing does not end the chat: review of #775, SF-1); asked again unanswered, it closes again
            turn.questions, turn.asked_in_words = [], ([repeats[0]] if repeats else [])
            if turn.brief_row is not None and not any(a.get('type') in ('edit_requirements', 'open_requirements') for a in turn.actions):
                turn.actions.append({'type': 'edit_requirements', 'brief_revision': turn.brief_row.revision})
            turn.interpretation = {**(turn.interpretation or {}), 'fc': {'closed': why}, 'fc_stated': stamps}
            c = self._fc_compose(project_id, turn, lang, message, messages, turn.reply, mode='closing', ask_id=None, ready=False,
                                 found=(), before=before, request_key=request_key, read_ok=read_ok)
            if c is not None and c.words:
                turn.reply = c.words          # the closing in the model's words; the fixed words are the fallback
            return
        if asking == [_SUBJECT_ID]:       # the open question of the first reply: one question in the customer's own words
            from ..intake import conversation_agent as agent
            turn.reply = turn.reply.replace(agent.SUBJECT_QUESTION[_L(lang)], FC.open_question(lang))
        from . import chat_removal as CR      # this turn's release question is the one question kept, whatever the block text asks after it
        reply = FC.keep_one_question(turn.reply, prefer=CR.ask_note(list(_OFFER.get()), lang) if _OFFER.get() else None)
        summary = bool(turn.gate) or any(a.get('type') in ('approve_spec', 'approve_build', 'show_plan') for a in turn.actions)
        dropped = []
        if not summary:      # a summary says what the customer asked to leave out, in their words: only chat replies are checked
            reply, dropped = FC.drop_unfounded_claims(reply, found=FC.topics_found(list(turn.blocked or ()) + [turn.unsupported or '']))
        if dropped:
            log.error('FC_CLAIM_DROPPED project=%s sentences=%s', project_id, len(dropped))
            record['dropped_claims'] = len(dropped)
        if getattr(turn, 'fc_model_words', False) and not ready and not asking and FC.question_count(reply):
            # the model's own question about a sign-in, a payment or visitor data the customer EXCLUDED in their own words is a question the
            # brief already answered: it is not asked (the owner's live run: "האם צריך התחברות עם סיסמה?" after "אין התחברות")
            said_by_customer = '\n'.join([m.get('content') or '' for m in messages if m.get('role') == 'customer'] + [message or ''])
            if FC.excluded_topics(said_by_customer) & FC.sensitive_topics(FC.last_question(reply)):
                trimmed = FC.drop_questions(reply)
                if trimmed:
                    reply = trimmed
                    record['dropped_settled_question'] = True
        first = not said
        asks = FC.question_count(reply) > 0
        if asks and not asking and turn.intent != 'missing' and getattr(turn, 'fc_model_words', False) and not ready:
            # a question asked in the model's own words has no catalog id: record it, so asking it again is seen by the bound
            mid = FC.model_question_id(reply)
            if mid:
                if mid in before:
                    log.error('FC_REPEAT_CLOSED project=%s question=%s', project_id, mid)
                    turn.reply, turn.questions, turn.asked_in_words = FC.closed_words(lang), [], [mid]
                    turn.interpretation = {**(turn.interpretation or {}), 'fc': {'closed': mid}, 'fc_stated': stamps}
                    return
                turn.asked_in_words = [mid]
                asking = [mid]
        fixed_reply = reply
        if first and asks and asking == [_SUBJECT_ID] and not reply.startswith(FC.greeting(lang)):
            fixed_reply = (FC.greeting(lang) + ' ' + reply).strip()      # the opening: one greeting and one open question
        # a summary turn's lead-in never asks (its question, if any, stays in the body); another turn asks what the layer holds open: its
        # recorded question, else the one its own words carry (a detector's, with no catalog id), else -- a thin brief with nothing open, as
        # after a bare greeting -- the opener, which the layer now holds open so that the model words it instead of being refused (the
        # owner's first run, 2026-12-16: "a question while none is open"). The opener is recorded as asked only if its words are shown.
        ask_id = None if ready else (asking[0] if asking else (FC.DRAFT_QUESTION if asks else None))
        opener = (ask_id is None and not ready and turn.intent != 'missing' and not turn.blocked and before.count(_SUBJECT_ID) < 2
                  and not self._fc_subject_named(project_id, turn.brief_row.brief if turn.brief_row is not None else None, message))
        if opener:
            ask_id = _SUBJECT_ID
        c = self._fc_compose(project_id, turn, lang, message, messages, reply, mode='lead_in' if ready else 'reply',
                             ask_id=ask_id, ready=ready, before=before,
                             found=FC.topics_found(list(turn.blocked or ()) + [turn.unsupported or '']), request_key=request_key, read_ok=read_ok,
                             meaning=FC.open_question(lang) if ask_id == _SUBJECT_ID else None)
        words = c.words if c is not None else None
        last_said = str((said[-1].get('content') if said else '') or '').strip()
        if words is not None and last_said and not ready and words.strip() == last_said:
            # review of #782, SF-4: the same model-worded text twice in a row is never sent: the fixed words (or the layer's own step) go instead
            log.error('FC_SAME_AS_LAST project=%s: the model worded the previous reply again; the fixed words are shown', project_id)
            record['same_as_last'] = True
            words = None
        if words is not None and c.checked is not None:
            if opener and not getattr(turn, 'asked_in_words', None):
                turn.asked_in_words = [_SUBJECT_ID]          # asked, and shown: recorded
                asking = [_SUBJECT_ID]
            # the model's words: the reply (a summary turn keeps its whole text and its buttons after the lead-in, the declared lines
            # reworded only when each kept its anchors); the fixed greeting, the open question and the next step are the fallback only
            if c.checked.dropped:
                log.error('FC_CLAIM_DROPPED project=%s sentences=%s', project_id, c.checked.dropped)
                record['dropped_claims'] = c.checked.dropped
            if c.checked.cut:
                record['cut_to_one_question'] = True
            if ready:
                reply = (words + '\n\n' + reply).strip()          # the lead-in; the summary, its declared lines and its buttons stay whole
            else:
                reply = words
            record['model_words'] = True
        else:
            reply = fixed_reply
            if not FC.ends_with_a_step(reply, asks=asks, has_button=bool(turn.actions)) and not reply.rstrip().endswith(FC.next_step(lang)):
                reply = (reply + ' ' + FC.next_step(lang)).strip()
                record['next_step_added'] = True
        turn.reply = reply
        if record:
            turn.interpretation = {**(turn.interpretation or {}), 'fc': record}
        turn.interpretation = {**(turn.interpretation or {}), 'fc_stated': stamps}

    def _fc_writer(self, project_id, request_key=None):
        """The writer of this turn, or None (the fixed words). One set on the supervisor wins (the tests); in production it is ONE reserved call
        of the existing intake route (free_writer.ReservedFreeWriter), built from the same reservation service, queue, caps and Venice profile
        as the conversation's own interpretation -- only inside the owner's flagged turn (FC.scoped), never for another account, and only when
        the interpretation itself would pay (review of #778, BL-1): the model switch, the per-project and daily budgets and the worker route
        are read by intake_mode() exactly as for the interpretation call; unset or 0 means no call. Its idempotency key is the turn's own
        request_key (BL-2): a request the client sends again for the same turn reuses the reservation and makes no second call."""
        writer = getattr(self, 'free_writer', None)
        if writer is not None:
            return writer
        account_id = _TURN_ACCOUNT.get()
        if not FC.scoped() or not account_id or self.reservations is None or self.enqueue is None:
            return None
        from ..intake import mode as intake_mode
        if self.intake_mode(project_id, account_id).mode != intake_mode.MODEL_WORKER:
            return None
        import dataclasses
        from ..intake import budget as B
        from ..intake import conversation_agent as agent
        from ..intake.free_writer import ReservedFreeWriter
        from ..providers import venice_gateway as VG
        # the owner's account only (FC.scoped): measurement only, the same safety bound per scope as his interpretation calls
        caps = B.caps_from_env()
        caps = dataclasses.replace(caps, project_usd=B.OWNER_INTAKE_SAFETY_USD,
                                   daily_usd=B.OWNER_INTAKE_SAFETY_USD if caps.daily_usd is not None else None)
        profile = agent.venice_profile() if (agent.enabled() and VG.selected()) else None
        return ReservedFreeWriter(self.reservations, self.enqueue, account_id=account_id, project_id=project_id,
                                  request_key=request_key, caps=caps, venice_profile=profile)

    def _fc_compose(self, project_id, turn, lang, message, messages, draft, *, mode, ask_id, ready, found, before, request_key=None, read_ok=True, meaning=None):
        """The model's words for this reply, checked (free_conversation.compose_reply), or None when no writer is set. The call that was made
        is recorded on the reply (`fc_call`) whatever came of it, so the conversation's cap counts it."""
        writer = self._fc_writer(project_id, request_key) if read_ok else None
        if writer is not None and FC.led():
            writer = None      # a led turn: the model's own reply stands, no second model call words it (it doubled the calls of a question turn, review of 8c03e2ee B-1)
        if writer is None:
            return None
        brief = turn.brief_row.brief if turn.brief_row is not None else None
        stated = self._stated(brief) if brief is not None else {}
        ask = None
        if ask_id is not None:
            q = d.BY_ID.get(ask_id)
            ask = {'id': ask_id, 'meaning': meaning or ' '.join(FC.last_question(draft).split()) or draft[-200:],
                   'why': (q.why(lang) if q is not None else '') or None, 'offer': (FC.offer_for(ask_id, lang) if q is not None else None)}
        entry = ((brief.assets.get(L.KEY) or {}) if brief is not None else {})
        spoken = [(m.get('role', ''), m.get('content') or '') for m in messages if m.get('role') in ('customer', 'assistant')]
        if spoken and spoken[-1][0] == 'customer' and spoken[-1][1].strip() == (message or '').strip():
            spoken = spoken[:-1]            # this turn's message is `customer_message`, not history
        state = FC.writer_state(lang=lang, mode=mode, message=message, history=spoken, stated=stated,
                                statements=FC.game_statements(brief) if brief is not None and d.is_game(brief) else {}, ask=ask, draft=draft,
                                cannot_build=list(turn.blocked or ()) + ([turn.unsupported] if turn.unsupported else []),
                                declared_defaults=[said['he' if lang == 'he' else 'en'] for said in (entry.get('defaults') or {}).values()],
                                closed=list(entry.get('closed') or ()), already_asked=set(before))
        known = '\n'.join([x[1] for x in spoken if x[0] == 'customer'] + [message or ''] + list(stated.values()))
        prior = frozenset(q for q in (FC.model_question_id(x[1]) for x in spoken if x[0] == 'assistant') if q)
        c = FC.compose_reply(writer, state, messages, lang=lang, ask_id=ask_id, found=found, draft=draft, known=known,
                             before=tuple(before), prior_questions=prior, has_button=bool(turn.actions) or ready, meaning=(ask or {}).get('meaning', ''), open_ended=ask_id == _SUBJECT_ID, summary_due=ready)
        if c.call is not None:
            turn.interpretation = {**(turn.interpretation or {}), 'fc_call': c.call}      # every call that was made is counted, used or not
        return c

    @staticmethod
    def _lead_consistent(turn) -> str:
        """V2 WIP-5 (owner screenshots): one message never says "nothing more to ask, moving to the summary" and asks. When the
        turn shows questions, only the CLAIM is removed: the claim clause of a sentence (cut at a comma, a colon, a dash, a "?" or
        "but"), or a whole sentence that is only the claim. A clause with a "?" is NEVER removed, whatever else it says, and a
        question joined to the claim by a colon ("הכל ברור חוץ מדבר אחד: מה מספר הטלפון?") stays as its own clause. Linear."""
        reply = turn.reply or ''
        if not turn.questions or not L.DONE_CLAIM.search(reply):
            return reply
        out = []
        for line in reply.split('\n'):
            if not L.DONE_CLAIM.search(line):
                out.append(line)
                continue
            kept = []
            for sentence in re.split(r'(?<=[.!])\s+', line):
                if not L.DONE_CLAIM.search(sentence):
                    kept.append(sentence)
                    continue
                parts = L.clauses(sentence)
                asks = any('?' in c for c in parts)
                # a claim clause that names what is still missing ("הכל ברור חוץ ממספר הטלפון") is kept, unless the question itself is in the
                # sentence (then the question says it)
                rest = [c for c in parts if '?' in c or not (L.DONE_CLAIM.search(c) and (asks or L.only_a_claim(c)))]
                tail = ' '.join(rest).strip(' ,;:—–')
                if tail:
                    kept.append(tail[0].upper() + tail[1:] if tail[0].isascii() else tail)
            out.append(' '.join(kept))
        logging.getLogger(__name__).error('LEAD_CONTRADICTION_DROPPED questions=%s', [q.id for q in turn.questions])
        return '\n'.join(line for line in out if line.strip()) or reply

    def _times_asked(self, project_id, qid: str) -> int:
        """How many assistant turns of this conversation asked `qid` (their stored `asked`), within the last 60 messages."""
        try:
            prev = self.store.messages_for(project_id, limit=60)
        except Exception:
            # the bound cannot be counted: say so loudly and ask (never close a question on a count that is not there)
            logging.getLogger(__name__).error('LEAD_BOUND_STORE_ERROR project=%s question=%s', project_id, qid, exc_info=True)
            return 0
        return sum(1 for m in prev if m.get('role') == 'assistant' and qid in ((m.get('interpretation') or {}).get('asked') or ()))

    def _join_picture_to_facts(self, turn, project_id, lang) -> None:
        """Warehouse 122 (owner Q4): the numbered message of missing facts also carries the build's open pictures question as
        its last numbered line (at most LIST_MAX lines), and its answer is read by that number like any line of a list."""
        from .. import page_requirements as PR
        gaps = turn.gaps or {}
        qd = gaps.get('question') or {}
        keys = [qd.get('field')] + list(gaps.get('page_marked_with') or ())
        row = turn.brief_row
        if (qd.get('source') != 'combined' or row is None or len(keys) < 2 or len(keys) >= LIST_MAX
                or (turn.interpretation or {}).get('limit') or turn.questions):
            return
        picture = [q for q in self._contract_open(row) if q.id in d.PICTURE_QUESTIONS][:1]
        key = lang if lang in PR.SKIP else 'en'
        footer = PR.SKIP[key]
        if not picture or not (turn.reply or '').rstrip().endswith(footer):
            return
        line = f'{len(keys) + 1}. {_ContractAsk(picture[0]).text(lang)}'
        turn.reply = turn.reply.rstrip()[:-len(footer)].rstrip() + '\n' + line + '\n' + footer
        turn.interpretation = dict(turn.interpretation or {}, contract_asked=picture[0].id)
        turn.asked_in_words = list(keys) + [picture[0].id]

    def _contract_asked(self, project_id) -> str | None:
        """The build contract's question the last assistant turn asked in words (_open_question_instead_of_gate1)."""
        try:
            prev = self.store.messages_for(project_id, limit=6)
        except Exception:
            logging.getLogger(__name__).error('CONTRACT_ASKED_UNREAD project=%s', project_id, exc_info=True)
            return None
        last = next((m for m in reversed(prev) if m.get('role') == 'assistant'), None)
        return ((last or {}).get('interpretation') or {}).get('contract_asked')

    def _times_contract_asked(self, project_id, qid: str) -> int:
        """How many assistant turns asked the contract's question `qid`, within the last 60 messages. A store that
        cannot be read is logged at ERROR and counts as never asked (the question is asked again, never defaulted)."""
        try:
            prev = self.store.messages_for(project_id, limit=60)
        except Exception:
            logging.getLogger(__name__).error('CONTRACT_ASKED_UNCOUNTED project=%s question=%s', project_id, qid,
                                              exc_info=True)
            return 0
        return sum(1 for m in prev if m.get('role') == 'assistant'
                   and (m.get('interpretation') or {}).get('contract_asked') == qid)

    def _picture_answer(self, project_id, brief, message: str, *, edited=()) -> None:
        """S1: when the last turn asked a picture question of the contract, this message may be its answer. Review B1
        (49d61d3): only a reply that reads as one is recorded (capability_planner.read_picture_answer -- not a question,
        a change to the request, a phone / address / labelled field, or an item that is not a short noun phrase), and
        not one the interpreter also took as a change (`edited`: the fields it set). "I don't know / skip / you decide"
        records the stated default at once. Anything else is not recorded: the question is asked once more, at most
        ASK_PICTURE_AT_MOST times in all, and then the stated default is recorded (in the summary and the contract)."""
        from ..capability_planner import ALL_THE_ITEMS, ASK_PICTURE_AT_MOST, read_picture_answer, request_items
        log = logging.getLogger(__name__)
        qid = self._contract_asked(project_id)
        if qid not in d.PICTURE_QUESTIONS:
            # a reply that is plainly the list the plan waits for ("תמונה לכל אחד מאלה: ...") answers it even when the last
            # turn asked something else -- the customer never has to wait for the question to come round again
            head, colon, _ = message.partition(':')
            if not (colon and re.search(r'תמונ|picture|image|photo|صור', head, re.I)
                    and read_picture_answer(message, 'image_items')[0] == 'answer'
                    and any(q.id == 'image_items' for q in self._contract_open(SimpleNamespace(brief=brief, revision=0)))):
                return
            qid = 'image_items'
        # asked as one line of a numbered list: the customer's part for that line is the answer ("1 ..., 2 ...")
        from ..intake import conversation_agent as agent
        order = self._awaiting_ordered(project_id)
        segs = agent.numbered_segments(message, len(order))
        part = segs.get(order.index(qid) + 1) if qid in order else ''
        if qid in order and not part:
            part = agent.numbered_part(message, order.index(qid) + 1, len(order))     # a skipped line: "1 ..., 2 ..., 4 ..."
        numbered = bool(part)
        if numbered:
            message = part
            edited = ()        # what the interpreter set came from the OTHER parts of the reply, not from this line
        elif len(order) > 1 and qid in order and not (
                read_picture_answer(message, qid)[0] == 'answer'
                and re.search(r'תמונ|picture|image|photo|صور', message.partition(':')[0], re.I) and ':' in message):
            return       # one line of a list, and this reply is not a labelled list of pictures ("תמונה לכל אחד מאלה: ..."):
            #              a "no", a "כן", "I don't know" or an answer about another line is not this line's answer
        kind, value = read_picture_answer(message, qid)
        if kind == 'unread' and value == ALL_THE_ITEMS:
            # "כל הפריטים" (review of 81476d27, N4): all of them -- the items the customer listed in the request are the
            # answer, never "no list" (which after the second question became "items as text, no pictures")
            listed = request_items(brief.prompt)
            if listed:
                kind, value, message = 'answer', listed, ', '.join(listed)
                log.info('PICTURE_ANSWER_ALL_ITEMS project=%s items=%d', project_id, len(listed))
        if kind == 'answer' and edited:
            kind, value = 'unread', 'also read as a change of ' + ', '.join(sorted(set(edited)))
        if kind == 'answer':
            said = ' '.join(message.split())
            head, colon, listed = said.partition(':')
            if qid == 'image_items' and colon and re.search(r'תמונ|picture|image|photo|صور', head, re.I):
                said = listed.strip(' .')       # "תמונה לכל אחד מאלה: ..." -- the summary says the list, not the question again
            d.record_picture_answer(brief, qid, said)
            log.info('PICTURE_ANSWER_RECORDED project=%s question=%s', project_id, qid)
        elif kind == 'decline' and qid == 'image_items' and len(request_items(brief.prompt)) >= 2:
            # "מה שהבנת" / "תחליט" (production 2026-12-13, bld_85c75f5d): the customer left the items to us, and the request
            # itself lists them (bullets, or a priced menu): those are the items, never "no list". A record holds 300
            # characters; a longer list is never cut and never recorded, so the question is asked again -- at most
            # ASK_PICTURE_AT_MOST times (the bound of every picture question), then the stated default
            listed = request_items(brief.prompt)
            recordable = len(', '.join(listed)) <= 300
            if recordable:
                d.record_picture_answer(brief, qid, ', '.join(listed))
            else:
                asked_so_far = self._times_contract_asked(project_id, qid)
                if asked_so_far >= ASK_PICTURE_AT_MOST:
                    d.record_picture_answer(brief, qid, None)
            log.info('PICTURE_ANSWER_LEFT_TO_US project=%s items=%d recorded=%s: the request lists them', project_id,
                     len(listed), recordable)
        elif kind == 'decline':
            d.record_picture_answer(brief, qid, None)
            log.info('PICTURE_QUESTION_DECLINED project=%s question=%s: the stated default', project_id, qid)
        elif self._times_contract_asked(project_id, qid) >= ASK_PICTURE_AT_MOST:
            d.record_picture_answer(brief, qid, None)
            log.warning('PICTURE_QUESTION_DEFAULTED project=%s question=%s asked=%d last_reply=%s', project_id, qid,
                        ASK_PICTURE_AT_MOST, value)
        else:
            log.info('PICTURE_ANSWER_UNREAD project=%s question=%s: %s', project_id, qid, value)

    def _picture_default(self, project_id, account_id, row):
        """S1, the approve button of an earlier turn: a picture question the contract still asks after it was asked
        ASK_PICTURE_AT_MOST times gets its stated default, saved as a new revision (returned), else None."""
        from ..capability_planner import ASK_PICTURE_AT_MOST
        due = {qid for qid in d.PICTURE_QUESTIONS if self._times_contract_asked(project_id, qid) >= ASK_PICTURE_AT_MOST}
        if not due:                          # nothing asked its limit: no compile
            return None
        brief = d.Brief.from_dict(json.loads(json.dumps(row.brief.to_dict())))
        changed = False
        for q in self._contract_open(row):
            if q.id in due:
                changed = d.record_picture_answer(brief, q.id, None) or changed
        if not changed:
            return None
        return self.briefs.save(project_id=project_id, account_id=account_id, brief=brief,
                                expected_revision=row.revision, request_key=None)

    def _awaiting(self, project_id) -> set:
        """What the last assistant turn waits for: the question ids it showed (`asked`) and the fields it said were
        blocking (`blocked`). A typed answer is read against these only, never against a question nobody asked."""
        try:
            prev = self.store.messages_for(project_id, limit=6)
        except Exception:
            return set()
        last = next((m for m in reversed(prev) if m.get('role') == 'assistant'), None)
        meta = (last or {}).get('interpretation') or {}
        return set(meta.get('asked') or ()) | set(meta.get('blocked') or ())

    def _reask(self, project_id, q, reply, lang, T) -> str:
        """`reply` ends with the question in words. When the customer already got it once and their reply named no
        option, it is never the same sentence again: it says so, simply, and names the ways to answer (the owner's loop,
        2026-11-30)."""
        from ..intake import conversation_agent as agent
        text = agent.asked_in_words(q, lang)
        if q.id not in self._awaiting_ordered(project_id) or self._times_asked(project_id, q.id) < 1 \
                or not reply.endswith(text):
            return reply
        opts = ' / '.join(q.label(o, lang) for o in q.options)
        hint = T['reask_opts'].format(opts=opts) if opts and '(1)' not in text else ''
        note = T[('not_caught', 'not_caught_more', 'not_caught_third')[max(self._times_asked(project_id, q.id) - 1, 0) % 3]]
        return ' '.join(x for x in (reply[:-len(text)].strip(), note, text, hint) if x)

    @staticmethod
    def _still_open(brief, shown, held_open=()) -> list:
        """The other questions only the customer can answer that the brief still waits for (not an image's role, which
        comes one step at a time, and not one the customer could not settle after an explained repeat)."""
        have = {q.id for q in shown} | {f for q in shown for f in d.COVERS.get(q.field, ())}
        images = {x.id for x in d.IMAGE_QUESTIONS}
        return [q for q in d.pending(brief)
                if q.id not in have and q.id not in images and q.field not in have and q.id not in set(held_open)
                and q.field not in set(held_open) and d.needs_customer(q, brief)]

    @staticmethod
    def _conflict_lines(conflicts, asked, T, lang, agent_on) -> list[str]:
        """The sentences that say what is being checked. A lead-in belongs to ITS question: the one for a field is said
        only when the question of that very field is asked in this turn, never glued onto another question (the owner,
        2026-11-30: the old lead-in about the access topic stood above the question about which items get images). A
        yes/no field asks its own question, so a plain yes or no means what it says. A value not yet confirmed has NO
        lead-in when the agent asks in words: "one question we must answer (about X)" announced a question per field, and
        the reply asked one (a bakery, 2026-11-30). Only a card (agent off) gets one plain line, naming no category."""
        asked_fields = {q.field for q in asked}
        out = []
        for c in conflicts[:3]:
            if c['current'] is None:
                if c['field'] in asked_fields and not agent_on:
                    out.append(T['confirm_sensitive'])
                continue
            # the owner, 2026-11-23: one natural check, not "קודם נקבע ... לא שיניתי — מה נכון?"
            q_ = d.BY_ID.get(c['field'])
            val = (lambda v: d._label(q_, v, lang)) if q_ else str
            yes_no = q_ is not None and {o.value for o in q_.options} == {'yes', 'no'}
            out.append(T['conflict_yn' if yes_no else 'conflict'].format(
                field=_short(c['field'], lang), current=val(c['current']), proposed=val(c['proposed']),
                question=(q_.text(lang) if q_ else '').rstrip('?')))
        return out

    def _pending_confirm(self, project_id) -> dict | None:
        """The sensitive value the last assistant turn said back as one question ({field, value}), or None."""
        try:
            prev = self.store.messages_for(project_id, limit=6)
        except Exception:
            return None
        last = next((m for m in reversed(prev) if m.get('role') == 'assistant'), None)
        c = ((last or {}).get('interpretation') or {}).get('confirm')
        return c if isinstance(c, dict) and c.get('field') and c.get('value') else None

    def _current_content_confirmation(self, project_id, revision, message, confirm) -> bool:
        """A short acknowledgment applies only to the immediately preceding content-site proposal at this revision."""
        pairs = self._confirm_pairs(confirm)
        if (('content_only', 'yes') not in pairs
                or any(pair not in (('personal_data', 'no'), ('content_only', 'yes')) for pair in pairs)):
            return False
        try:
            proposal, reply = self.store.messages_for(project_id, limit=2)
        except Exception:
            return False
        return (proposal.get('role') == 'assistant' and reply.get('role') == 'customer'
                and proposal.get('brief_revision') == reply.get('brief_revision') == revision
                and (proposal.get('interpretation') or {}).get('confirm') == confirm
                and reply.get('content') == message)

    @staticmethod
    def _unmark_listed(brief, gaps) -> bool:
        """Warehouse 122/144: undo the "asked" marks of the facts listed WITH the detector's field in one numbered message, when
        the reply that carries them never reached the customer. True when any mark was removed."""
        return sum(d.unnote_page_asked(brief, f) for f in (gaps or {}).get('page_marked_with') or ()) > 0

    @staticmethod
    def _confirm_pairs(confirm: dict) -> list[tuple[str, str]]:
        """[(field, value)] a stored confirmation asks about: its own field, then those said back in the same message."""
        return [(confirm['field'], confirm['value'])] + [(x['field'], x['value']) for x in confirm.get('also') or ()
                                                         if isinstance(x, dict) and x.get('field') and x.get('value')]

    def _confirm_asked(self, project_id) -> set:
        """The fields this conversation already said back for confirmation (any turn, any answer): a field read from the
        customer's words is proposed ONCE; a "no" asks the original question, it does not propose the same reading again."""
        out = set()
        for m in self._messages(project_id):
            c = (m.get('interpretation') or {}).get('confirm') if m.get('role') == 'assistant' else None
            if isinstance(c, dict) and c.get('field') and c.get('value'):
                out.update(f for f, _ in self._confirm_pairs(c))
        return out

    def _lead_bound(self, project_id, brief, res, message: str = '') -> bool:
        """V2 WIP-5: a hard bound on repeats (the owner, 2026-12-15: a build stuck asking the same thing). A question already asked
        L.SHOW_LIMIT times in this conversation is not asked again: it is CLOSED, loudly -- logged as an error, and said in the
        summary the customer approves. who-sees-the-list (access_scope) gets the declared default of D11; any other question is
        left without a value (skipped) and the summary says it was not answered. Never a silent default."""
        entry = dict(brief.assets.get(L.KEY) or {})
        closed, defaults = dict(entry.get('closed') or {}), dict(entry.get('defaults') or {})
        names = dict(entry.get('closed_names') or {})
        changed = False
        if FC.scoped():
            # the free-conversation agent never asks the same question twice: a question already asked FC.SHOW_LIMIT time is closed
            for q in list(res.asked):
                if q.id in brief.fields or q.id in brief.skipped or self._times_asked(project_id, q.id) < FC.SHOW_LIMIT:
                    continue
                if FC.asks_to_explain(message):
                    continue      # "מה זאת אומרת?" is not an answer and not a new ask: explained (once, in _fc_finish), never closed here
                self._lead_close(project_id, q, brief, closed, defaults, names, FC.SHOW_LIMIT)
                changed = True
                break                 # ONE question is closed by one reply, never two at once (the next waits for its own turn)
        for q in list(res.asked):
            if q.id in brief.fields or q.id in brief.skipped or self._times_asked(project_id, q.id) < L.SHOW_LIMIT:
                continue
            logging.getLogger(__name__).error('LEAD_QUESTION_CLOSED project=%s question=%s asked=%s', project_id, q.id, L.SHOW_LIMIT)
            if q.id == 'access_scope':
                brief.fields['access_scope'] = {'value': L.ACCESS_DEFAULT, 'source': 'default', 'question_id': 'access_scope',
                                                'confidence': 'declared_default', 'explicit': L.ACCESS_DEFAULT_EN}
                defaults['access_scope'] = {'en': L.ACCESS_DEFAULT_EN, 'he': L.ACCESS_DEFAULT_HE}
            else:
                brief.skipped.append(q.id)
            closed[q.id] = L.SHOW_LIMIT
            names[q.id] = {'he': _plain_question(q, 'he'), 'en': _plain_question(q, 'en')}
            changed = True
        if changed:
            brief.assets[L.KEY] = {**entry, 'closed': closed, 'closed_names': names, 'defaults': defaults}
        return changed

    @staticmethod
    def _lead_close(project_id, q, brief, closed: dict, defaults: dict, names: dict, limit: int) -> None:
        """The free-conversation agent's closing of one question that was asked `limit` time (see _lead_bound): loudly, with the
        declared default of D11 for who-sees-the-list and none for any other (the summary says it was not answered)."""
        logging.getLogger(__name__).error('FC_QUESTION_CLOSED project=%s question=%s asked=%s', project_id, q.id, limit)
        if q.id == 'access_scope':
            brief.fields['access_scope'] = {'value': L.ACCESS_DEFAULT, 'source': 'default', 'question_id': 'access_scope',
                                            'confidence': 'declared_default', 'explicit': L.ACCESS_DEFAULT_EN}
            defaults['access_scope'] = {'en': L.ACCESS_DEFAULT_EN, 'he': L.ACCESS_DEFAULT_HE}
        elif q.id in FC.GAME_QUESTIONS and d.is_game(brief):
            # review of #783, S-2: a game's own question that stays unanswered is closed with a declared default in plain words, never left as a
            # blocker the conversation cannot get past: the game is built from the customer's own description, and the summary says so
            said = ' '.join(d.customer_text(brief).split())[:240]
            brief.fields[q.id] = {'value': said, 'source': 'default', 'question_id': q.id, 'confidence': 'declared_default',
                                  'explicit': 'declared default: built from the description the customer wrote'}
            defaults[q.id] = FC.game_default_said(q.id, said)
        else:
            brief.skipped.append(q.id)
        closed[q.id] = limit
        names[q.id] = {'he': _plain_question(q, 'he'), 'en': _plain_question(q, 'en')}

    @staticmethod
    def _lead_explicit(brief, message: str = '', interp=None) -> bool:
        """V2 WIP-5 (D1 = yes, the owner 2026-12-15; only inside the owner's flagged turn): what the customer's own request already
        says is the answer, not a question. A sentence that says the site keeps what a visitor fills in sets `personal_data`
        (source "message", with the quote; the summary marks it "מתוך הבקשה שלכם"); a public sign-up form with no sign-in gets D11's
        declared default for who sees the list, said in the summary; "make all the pictures yourself" with the items listed in the
        request records those items as the picture answer. Nothing is overwritten and nothing is guessed. True when the brief changed."""
        from .. import capability_planner as CP
        entry = dict(brief.assets.get(L.KEY) or {})
        fields, defaults = dict(entry.get('fields') or {}), dict(entry.get('defaults') or {})
        text, changed = brief.prompt or '', False
        said = '\n'.join(t for t in (text, message or '') if t)      # the request and this turn's reply: both are the customer's own words
        found = L.explicit_personal_data(said)
        if found and 'personal_data' not in brief.fields:
            brief.fields['personal_data'] = {'value': found[0], 'source': 'message', 'question_id': 'personal_data',
                                             'confidence': 'stated', 'explicit': found[1]}
            fields['personal_data'] = {'value': found[0], 'quote': found[1]}
            changed = True
        form = None if found else L.explicit_form_fields(said)
        if form and 'personal_data' not in brief.fields:
            # 2026-12-16: "יצירת קשר: טופס עם שם, טלפון והודעה בלבד" / "הטופס לא אוסף שום מידע מעבר לשם, לטלפון ולהודעה": the form
            # keeps exactly these fields (the summary lists them, with the customer's words)
            brief.fields['personal_data'] = {'value': 'yes', 'source': 'message', 'question_id': 'personal_data',
                                             'confidence': 'stated', 'explicit': form[1][0]}
            fields['personal_data'] = {'value': 'yes', 'quote': ' | '.join(form[1]), 'form_fields': list(form[0])}
            changed = True
        # the model's own reading counts as the answer when it QUOTES the customer's words (verbatim, in the request or this
        # reply) and those words do not also say the opposite: the same rule as the regex readers, with the model's reach
        for p in (getattr(interp, 'proposals', None) or ()):
            if (p.field in L.MODEL_READ and getattr(p, 'origin', '') == 'model' and p.confidence == 'high'
                    and p.field not in brief.fields and L.model_quote(p, said, brief)):
                brief.fields[p.field] = {'value': p.value, 'source': 'message', 'question_id': p.field, 'confidence': 'stated',
                                         'explicit': p.evidence}
                fields[p.field] = {'value': p.value, 'quote': p.evidence}
                changed = True
        sees = L.sees_the_list(said)
        if sees and 'personal_data' not in brief.fields:
            brief.fields['personal_data'] = {'value': 'yes', 'source': 'message', 'question_id': 'personal_data',
                                             'confidence': 'stated', 'explicit': sees}
            fields['personal_data'] = {'value': 'yes', 'quote': sees}
            changed = True
        admin = L.explicit_admin_login(said)
        held = brief.fields.get('access_scope') or {}
        # asked in a reply, after our declared default for who sees the list was set: not the request itself, and not the answer
        # to the access question (that stays add_login, as in #767)
        asked = admin or L.owner_signin_request(said)
        later = (bool(asked) and not L.explicit_admin_login(text) and not L.owner_signin_request(text)
                 and ((held.get('source'), held.get('value')) == ('default', L.ACCESS_DEFAULT) if admin
                      else held.get('value') != 'add_login'))      # a natural wording is never recorded, so it is always said
        if later and 'admin_requested' not in defaults:
            # a LATER reply asks for the owner's own sign-in, which the platform cannot build yet (the build is blocked on it: a customer
            # who then cannot get past it is stuck, and no price comes): it is said in the summary and the site is built without one;
            # nothing is recorded as add_login. An admin sentence in the request itself keeps the pre-existing behaviour below.
            defaults['admin_requested'] = {'en': L.ADMIN_REQUEST_EN, 'he': L.ADMIN_REQUEST_HE}
            defaults.pop('admin_login', None)
            changed = True
        if admin and not later and 'access_scope' not in brief.fields and (brief.fields.get('personal_data') or {}).get('value') == 'yes':
            # "כניסה למנהל בלבד": the catalog's own option add_login ("you sign in, visitors only fill a form") IS this sentence
            brief.fields['access_scope'] = {'value': 'add_login', 'source': 'message', 'question_id': 'access_scope',
                                            'confidence': 'stated', 'explicit': admin}
            fields['access_scope'] = {'value': 'add_login', 'quote': admin}
            changed = True
        excluded = L.explicit_exclusions(said)
        withdrawn = set(entry.get('withdrawn') or [])
        if admin:
            excluded.pop('signin', None)       # the customer wrote a sign-in of their own: the default no sign-in is gone
        for kind in withdrawn:
            excluded.pop(kind, None)           # a take-back of an earlier turn is not in this turn's text: it is remembered
        for gone in [k for k, rec in fields.items() if rec.get('excluded') and k[3:] not in excluded]:
            # the text now says the opposite (a later reply): what an earlier turn recorded from it is withdrawn, never kept
            if gone == 'no_signin':
                mine_login = brief.fields.get('login') or {}
                if mine_login.get('source') == 'message' and mine_login.get('explicit') == fields[gone].get('quote'):
                    brief.fields.pop('login', None)
                defaults.pop('admin_login', None)
            fields.pop(gone)
            withdrawn.add(gone[3:])
            changed = True
        for kind, rec in excluded.items():
            if f'no_{kind}' not in fields:
                fields[f'no_{kind}'] = {'value': ', '.join(rec['words']), 'quote': rec['quote'], 'excluded': True}
                changed = True
        signs = [excluded[k] for k in ('signin',) if k in excluded]
        if signs and not admin and 'login' not in brief.fields:
            # 2026-12-16: "אין הרשמה ואין התחברות ללקוחות": nobody signs in. A customer-only sentence says nothing of the owner's own
            # sign-in, so the declared default is the safe one (no sign-in is built) and the summary says so, with how to change it
            brief.fields['login'] = {'value': 'none', 'source': 'message', 'question_id': 'login', 'confidence': 'stated',
                                     'explicit': signs[0]['quote']}
            changed = True
            if all(r['scope'] == 'customers' for r in signs):
                defaults['admin_login'] = {'en': L.ADMIN_LOGIN_DEFAULT_EN, 'he': L.ADMIN_LOGIN_DEFAULT_HE}
        mine = brief.fields.get('personal_data') or {}
        v = brief.values()
        if (mine.get('explicit') and mine.get('value') == 'yes' and v.get('login') == 'none' and v.get('audience') in ('public', 'both')
                and 'access_scope' not in brief.fields):
            # D11: a declared default, not a question. A value outside the catalog's three options on purpose: none of them is
            # true here (add_login builds a sign-in that does not exist, internal_link and no_personal say the opposite)
            brief.fields['access_scope'] = {'value': L.ACCESS_DEFAULT, 'source': 'default', 'question_id': 'access_scope',
                                            'confidence': 'declared_default', 'explicit': L.ACCESS_DEFAULT_EN}
            defaults['access_scope'] = {'en': L.ACCESS_DEFAULT_EN, 'he': L.ACCESS_DEFAULT_HE}
            changed = True
        if ('image_items' not in (brief.assets.get('pictures') or {}) and 'image_items' not in fields
                and (CP._picture_per_item(text) or L.picture_answer_message(message))):
            line = L.picture_answer(text) or L.picture_answer_message(message)
            if line and d.record_picture_answer(brief, 'image_items', line):
                fields['image_items'] = {'value': line, 'quote': L.picture_quote(text + '\n' + (message or '')) or ''}
                changed = True
        examples = (L.example_pictures(said) if 'image_items' not in (brief.assets.get('pictures') or {}) and 'image_items' not in fields
                    and CP._picture_per_item(text) else None)
        if examples and d.record_picture_answer(brief, 'image_items', ', '.join(examples[0])):
            # 2026-12-16: "תמונות הפרויקטים יהיו דוגמאות שתיצרו" with "שישה פרויקטים": six pictures that are ours, not a question
            fields['image_items'] = {'value': ', '.join(examples[0]), 'quote': examples[1], 'examples': True}
            changed = True
        ours = L.all_pictures_ours(said)
        if ours and 'photos' not in fields:
            from .. import photo_picker as pp
            places = [p for p in pp.pending(brief)]
            for place in places:
                pp.generate(brief, place)      # the card of that place comes pre-resolved: the customer said they are all ours
            if places:
                fields['photos'] = {'value': ', '.join(places), 'quote': ours}
                changed = True
        fallback = L.logo_fallback(said)
        if fallback and 'logo' not in fields:
            # the customer asked for a made logo and named the fallback. The logo attempt is not wired in this change: the build gets
            # the text logo (the business name in a nice font), and the summary says exactly that, with the customer's own words next
            # to it. The card stays as on main (nothing is recorded as "the customer chose no thanks")
            fields['logo'] = {'value': 'text', 'quote': fallback}
            changed = True
        if L.uses_new_forms(text) and entry.get('reading') != 'v2':
            entry['reading'] = 'v2'                 # later readers of the approved text use this turn's exclusion list
            changed = True
        if changed:
            brief.assets[L.KEY] = {**entry, 'fields': fields, 'defaults': defaults, **({'withdrawn': sorted(withdrawn)} if withdrawn else {})}
        return changed

    def _volunteered(self, project_id, brief, message: str, lang: str) -> list[tuple[str, str]]:
        """Warehouse 122: the sensitive fields still open that the customer's WHOLE text already states, read clause by clause
        (conversation_agent.volunteered), as [(field, value)] to say back once. Not a field already said back."""
        from ..intake import conversation_agent as agent
        open_q = [q for q in d.pending(brief) if q.id in agent.VOLUNTEERED]
        if not open_q:
            return []
        said = self._confirm_asked(project_id)
        open_q = [q for q in open_q if q.id not in said]     # d.pending holds only unset fields: an answer is never overwritten
        texts = d.customer_messages(self._messages(project_id))
        if message and (not texts or message not in texts[-1]):
            texts.append(message)
        text = '\n'.join(texts + [brief.prompt or ''])
        found = {qid: value for qid, (value, _quote) in agent.volunteered(open_q, text).items()}
        if found.get('content_only') == 'yes' and found.get('personal_data') == 'yes':
            return []                                  # "content only" and "keeps visitors' details" contradict: asked, not guessed
        return list(found.items())

    @staticmethod
    def _hold_content_only_yes(got: dict, awaited, message: str, lines: int | None = None) -> list:
        """Warehouse 122, fourth review (the owner's Q1: a sensitive fact is confirmed, not guessed): `content_only` = yes is never
        recorded straight from free text, whatever reader found it. It leaves `got` and becomes a proposal to say back, and only
        the customer's clean yes to that sentence sets it. The one direct case is the customer's clean "כן" as the whole
        of that line's own part (a numbered line, or the one question asked). `content_only` = no (the site keeps records) stays direct: it keeps the record tests on, the safe direction."""
        from ..intake import conversation_agent as agent
        if got.get('content_only') != 'yes':
            return []
        text = agent.source_text(awaited, 'content_only', message)
        if agent.explicit_yesno(text) == 'yes':
            return []               # the customer's own clean yes, to this line (its numbered part) or to the one question asked
        first = [q.id for q in awaited][:1] == ['content_only'] or text != message
        if first and agent.clean_leading_yes('content_only', text):
            return []               # "כן, אתר תוכן בלבד, ..." answers THIS question with a yes of its own and nothing mixed behind it
        got.pop('content_only')
        return [('content_only', 'yes')]

    @staticmethod
    def _propose_sensitive(got: dict, awaited, message: str, lines: int | None = None):
        """(answers that may be set now, the ONE proposal to say back or None). A sensitive field is set directly only by an
        explicit yes or no to the single question that was asked; any other reading of free text is a proposal, made only
        when the sentence has no negator, and one at a time (the access question also decides personal details)."""
        from ..intake import conversation_agent as agent
        direct, proposals = {}, {}
        for qid, value in got.items():
            if qid not in agent.SENSITIVE:
                direct[qid] = value
                continue
            text = agent.source_text(awaited, qid, message)
            # direct only for an explicit yes/no to the ONE line shown, when that line is itself a yes/no question: for a
            # question with three answers a bare yes means nothing, whoever proposed the value (fourth review of #615)
            sole = (max(lines or 0, len(awaited)) == 1 and len(awaited) == 1 and awaited[0].id == qid
                    and {o.value for o in d.BY_ID[qid].options} == {'yes', 'no'})
            if sole and agent.explicit_yesno(text) is not None:
                direct[qid] = value
            elif agent.may_propose(text):
                proposals[qid] = value
        covered = 'access_scope' in proposals or any(q.id == 'access_scope' for q in awaited)
        if covered:
            proposals.pop('personal_data', None)           # the access question decides it
        for qid in agent.SENSITIVE:
            if qid in proposals:
                return direct, (qid, proposals[qid])
        return direct, None

    def _awaiting_ordered(self, project_id) -> list:
        """The question ids the last assistant turn asked, in the order it asked them (the numbered list's order)."""
        try:
            prev = self.store.messages_for(project_id, limit=6)
        except Exception:
            return []
        last = next((m for m in reversed(prev) if m.get('role') == 'assistant'), None)
        meta = (last or {}).get('interpretation') or {}
        return list(dict.fromkeys(list(meta.get('asked') or ()) + list(meta.get('blocked') or ())))

    def _last_asked(self, project_id) -> str | None:
        """The question id the last assistant turn showed (stored as `asked`), or None."""
        try:
            prev = self.store.messages_for(project_id, limit=6)
        except Exception:
            return None
        last = next((m for m in reversed(prev) if m.get('role') == 'assistant'), None)
        asked = ((last or {}).get('interpretation') or {}).get('asked') or ()
        return asked[0] if asked else None

    @staticmethod
    def _default_contradicts(brief, field) -> bool:
        """The safe default of `field` would say the opposite of an answer the customer gave."""
        given = brief.fields.get('personal_data') or {}
        return (field == 'access_scope' and given.get('source') == 'answer' and given.get('value') == 'yes')

    def _cards_shown(self, project_id, qid) -> int:
        """How many assistant turns of this conversation already showed this question's card (stored as `asked`)."""
        try:
            prev = self.store.messages_for(project_id, limit=200)
        except Exception:
            return 0
        shown = 0
        for m in prev:
            if m.get('role') != 'assistant':
                continue
            meta = m.get('interpretation') or {}
            if meta.get('answered_prev'):
                shown = 0       # the reply before this turn answered something: the earlier shows were not ignored
            if qid in (meta.get('asked') or ()):
                shown += 1
        return shown

    def _card_limit(self, project_id, account_id, turn, lang, T, request_key):
        """Michael 2026-11-13 (#339): the same unanswered card is shown at most CARD_LIMIT times. Then a privacy-safe
        default (said now, in this turn) or a block with a direct link to the Requirements tab."""
        row = turn.brief_row
        if not turn.questions or row is None:
            return
        q = turn.questions[0]
        if not d.needs_customer(q, row.brief) or self._cards_shown(project_id, q.id) < CARD_LIMIT:
            return
        if (turn.interpretation or {}).get('answered_prev'):
            return          # this very reply gave a readable value (set, or proposed): no default is chosen over it
        if q.id == 'unavailable':
            return          # it has no default and no card in another tab: its two buttons are the way on, so they stay (#753)
        topic = _short(q.field, lang)
        from ..intake import conversation_agent as agent
        if agent.enabled() and q.field not in SAFE_DEFAULT and q.options:
            # the conversation agent has no Requirements-tab card to send the customer to: a question it cannot
            # default stays asked, in words, with the choices named (conversation rehearsal 2026-11-17: the doors
            # conversation dead-ended on "choose it in the Requirements tab")
            turn.reply = T['still_in_words'].format(
                topic=topic, opts=' / '.join(q.label(o, lang) for o in q.options))
            return
        if q.field in d.IMAGE_FIELDS:
            # warehouse 113: the image's role has no safe default and is never delegated, so blocking it behind the
            # Requirements tab left the customer with no way forward in the chat. The card stays, with its buttons,
            # and the text says how to answer -- in words or by a button.
            turn.reply = T['image_still'].format(
                topic=topic, opts=' / '.join(q.label(o, lang) for o in q.options)) if q.options else T['image_still_text']
            return
        if q.field in SAFE_DEFAULT and self._default_contradicts(row.brief, q.field):
            # review of #615: "do not store personal details" is never chosen for a customer who ANSWERED that they are
            # stored; the question stays asked, in words, with the choices named
            turn.reply = T['still_in_words'].format(
                topic=topic, opts=' / '.join(q.label(o, lang) for o in q.options))
            return
        if q.field in SAFE_DEFAULT:
            brief = d.Brief.from_dict(json.loads(json.dumps(row.brief.to_dict())))
            value = SAFE_DEFAULT[q.field]
            brief.fields[q.field] = {'value': value, 'source': 'default', 'question_id': q.id,
                                     'confidence': SAFE_CONFIDENCE}
            if q.field == 'access_scope' and not d.confirmed(brief, 'personal_data'):
                brief.fields['personal_data'] = {'value': 'no', 'source': 'default', 'question_id': q.id,
                                                 'confidence': SAFE_CONFIDENCE}
            brief.open_material = [f for f in (brief.open_material or ()) if f not in (q.field, 'personal_data')]
            turn.brief_row = self.briefs.save(project_id=project_id, account_id=account_id, brief=brief,
                                              expected_revision=row.revision, request_key=request_key)
            turn.reply = T['safe_default'].format(topic=topic, label=_label(q.field, value, lang).split(': ', 1)[-1])
            turn.questions = []
        else:
            turn.reply = T['card_blocked'].format(topic=topic)
            turn.questions = []
            turn.blocked = list(dict.fromkeys(list(turn.blocked or ()) + [q.field]))
            turn.actions = [a for a in turn.actions if a['type'] != 'edit_requirements']
            turn.actions.append({'type': 'open_requirements', 'field': q.field,    # the direct link to the tab
                                 'brief_revision': row.revision})

    @staticmethod
    def _still_held(held, spec, brief) -> set:
        """The detector's held-open fields that stay open: answered later (typed or edited) releases one, and
        (#330, Michael 20:11) so does a CONFIRMED value in the brief -- the hold never blocks a confirmed field."""
        return {h for h in held if spec.value(h) is None and not d.confirmed(brief, h)}

    @staticmethod
    def _customer_only_question(asked, brief=None):
        """The next question when the customer must decide it -- a field only they may set (delegable=False) or a
        sensitive one not yet confirmed (d.CONFIRM_REQUIRED) -- else None. Decided by the next question itself, not
        by how many fields are still missing."""
        q = (asked or [None])[0]
        if q is None:
            return None
        if getattr(q, 'delegable', True) is False:
            return q
        return q if brief is not None and d.needs_customer(q, brief) else None

    @staticmethod
    def _heard(message, answers, proposals, lang):
        """(the customer's words, the proposals they carry, typed?) for one customer turn. A quick-reply button's
        label is the customer's words and its value is a stated answer -- but a label is never typed text."""
        from ..intake.interpreter import Proposal
        if message or not answers:
            return message or '', list(proposals or ()), True
        labels = [(q, v, next((d.BY_ID[q].label(o, lang) for o in d.BY_ID[q].options if o.value == v), str(v)))
                  for q, v in answers.items() if q in d.BY_ID]
        said = '; '.join(label for _, _, label in labels)
        props = [Proposal(d.BY_ID[q].field, v, 'high', label) for q, v, label in labels if v != d.DELEGATE]
        if any(v == d.DELEGATE for _, v, _ in labels):
            said += ' ' + {'he': 'תחליט אתה', 'ar': AR_.INLINE['you_decide']}.get(lang, 'you decide')
        return said, props, False

    @staticmethod
    def _closed_in_brief(brief) -> set[str]:
        """Fields the brief has CLOSED to a question; the detector asks only outside this set (its own fields with
        no catalog question are never closed here). A field the customer already decided (answer / message), a skipped
        one, or one that does not apply to this brief (ask_if false) is never asked -- this filters the detector's
        list, it does not bring back the catalog's questionnaire."""
        vals = d._ctx(brief)
        closed = set()
        for q in d.QUESTIONS:
            f = brief.fields.get(q.field)
            if (f and f.get('source') in intake_agent.CONFIRMED_SOURCES) or q.id in brief.skipped or not q.ask_if(vals):
                closed.update((q.field, q.id))
        return closed

    def _gaps(self, project_id, message, interp, answers, brief, lang, contested=(), two_names=False):
        """(gaps evidence, the one next Question or None).

        The spec is rebuilt from the durable conversation on EVERY turn (_replayed_spec): the store is the only
        source of truth, so another server, a restart or a new instance asks exactly what this one would."""
        from ..intake.gaps import Question, Questioner
        from ..intake import conversation_agent as agent_facts
        said, proposals, typed = self._heard(message, answers, getattr(interp, 'proposals', ()), lang)
        if not said:
            return None, None
        stored = self._stored_family(brief)
        spec, previous, held = self._replayed_spec(project_id, stored)
        spec = self._family_for(spec, said, typed, stored)
        settle, unsure, hold, assume = self._clarify(spec, previous, said, typed)
        spec.hear(said, proposals, settle=settle)      # "what?" keeps the question open (explained, not skipped)
        if hold or self._unsettled_sensitive(spec, previous, settle):
            held.add(previous)
        delegated = self._delegated_defaults(spec, previous, held, said, typed, brief=brief)
        held = self._still_held(held, spec, brief)
        assumed_now = dict(delegated)
        for name, value in delegated.items():
            q0 = d.BY_ID[name]
            brief.fields[name] = {'value': value, 'source': 'delegated', 'question_id': q0.id,
                                  'confidence': 'assumed'}
        if assume and spec.value(previous) is not None:   # the default the field now holds, written and shown
            assumed_now[previous] = spec.value(previous)
            q0 = d.BY_ID.get(previous)
            f0 = brief.fields.get(previous)
            if q0 is not None and not (f0 and f0.get('source') in intake_agent.CONFIRMED_SOURCES) \
                    and (q0.kind == 'text' or assumed_now[previous] in {o.value for o in q0.options}):
                brief.fields[previous] = {'value': assumed_now[previous], 'source': 'default', 'question_id': q0.id,
                                          'confidence': 'assumed'}
        pending = [q.field for q in d.pending(brief)]
        g = spec.detect(pending)
        from .. import page_requirements as PR
        d.note_page_answers(brief, PR.answers('\n'.join(spec.ledger.messages), g, spec.value))   # warehouse 122
        for name, imp in g['implied'].items():        # implied by the request: an assumption in the brief, not asked
            q = d.BY_ID.get(name)
            if q is not None and name not in brief.fields and (q.kind == 'text' or imp['value'] in {o.value for o in q.options}):
                brief.fields[name] = {'value': imp['value'], 'source': 'default', 'question_id': q.id, 'confidence': 'inferred'}
        for name, value in g['proposed'].items():     # sensitive: pre-selected, still confirmed by the customer
            brief.hints.setdefault(name, value)
        closed = self._closed_in_brief(brief)
        allowed = self._askable([n for n in g['missing_material'] if n not in held], closed, previous,
                                unsure=unsure, contested=contested)
        # warehouse 122 (a required field is asked at most once): a fact that was listed in an earlier numbered message and
        # that its reply did not give is left off the page, as that message said -- it is not asked in a message of its own
        from ..intake.conversation_agent import LISTED_FACTS
        listed_before = [n for n in d.page_asked(brief) if n in LISTED_FACTS and n != previous]
        allowed = [n for n in allowed if n not in listed_before]
        if self._turn_limit(project_id, interp, answers) is not None:
            # warehouse 122: the page's required-field questions are the agent's (a model reply); at its limit the
            # conversation asks only what a button or a word can answer for free -- the page fields are still read
            # from every message
            allowed = [n for n in allowed if n not in PR.TEXT]
        model_turn = str(getattr(interp, 'interpreter', '')).startswith('model')
        gateway = getattr(self.worker_interpreter, 'gateway', None) if model_turn else None   # one call, same budget
        q = Questioner(getattr(gateway, 'complete_json', None)).next(spec, pending, explain=unsure, allowed=allowed, lang=lang)
        marked, together = False, []
        if (q is not None and not two_names      # two names are asked which first: the page field then stays unasked
                and PR.is_page_reason(next((f.reason for f in spec.fields if f.name == q.field), ''))):
            if q.field in agent_facts.LISTED_FACTS and self._turn_limit(project_id, interp, answers) is None:
                # warehouse 122 (owner 2026-11-30, Q4): two or more missing facts are ONE numbered message, at most LIST_MAX
                rest = [n for n in allowed if n in agent_facts.LISTED_FACTS and n != q.field and n not in d.page_asked(brief)]
                rest = [] if FC.scoped() else rest        # the free-conversation agent: one fact at a time, never the numbered list
                if rest:
                    keys = ([q.field] + rest)[:LIST_MAX]
                    q = Question(q.field, agent_facts.numbered_facts(keys, q.language), q.language, 'combined')
                    together = [k for k in keys[1:] if k not in d.page_asked(brief)]
                    for k in together:
                        d.note_page_asked(brief, k)
            marked = q.field not in d.page_asked(brief)
            d.note_page_asked(brief, q.field)               # warehouse 122: a required field is asked at most once
        return {**spec.detect(pending), 'allowed': allowed, 'previous': previous, 'held_open': sorted(held),
                'assumed_now': assumed_now,
                'page_marked': q.field if marked else None,         # warehouse 144: marked in THIS turn (undone if not said)
                'page_marked_with': together,                       # the other facts of the same numbered message
                'question': None if q is None else q.__dict__, 'metrics': spec.metrics()}, q

    @staticmethod
    def _note_required_asked(row, message, interp) -> None:
        """Warehouse 122: when the model's reply asked, the required page field it was given (context.required_next)
        counts as asked; it is never given again, so a field is asked at most once and a non-answer ends it."""
        from ..intake import conversation_agent as agent
        from ..intake.interpreter import required_question
        if row is None or interp is None or not agent.enabled() or not str(getattr(interp, 'interpreter', '')).startswith('model'):
            return
        if not agent.has_question(getattr(interp, 'reply', '') or ''):
            return
        asked = required_question(row.brief, message)
        if asked and agent.reply_asks(asked['field'], getattr(interp, 'reply', '') or ''):
            # only a question ABOUT that field has asked it: a reply that asks for the business name left the phone unasked
            d.note_page_asked(row.brief, asked['field'])

    @staticmethod
    def _unsettled_sensitive(spec, previous, settle) -> bool:
        """Audit 2026-11-02 finding 5: a reply that settled the question but filled nothing on a sensitive `confirm`
        field leaves it EMPTY (Spec.hear takes no default); it is held OPEN for the approval gate, not re-asked."""
        if not settle or not previous or spec is None or spec.value(previous) is not None:
            return False
        from ..intake.artifact_fields import CONDITIONAL
        f = next((x for x in list(spec.fields) + list(CONDITIONAL.values()) if x.name == previous), None)
        return bool(f is not None and f.confirm)

    @staticmethod
    def _askable(missing, closed, previous, *, unsure=False, contested=()):
        """The detector's ordered list, minus what the brief closed, under the repeat rule (Matt 2026-10-28).

        The repeat rule is state-dependent. The field asked in the previous turn is offered again ONLY when
          (a) `unsure`: the reply asks for a clarification (see _clarify) -- the field comes back ONCE, explained,
              and first; or
          (b) the answer contradicts a value the customer confirmed (`contested`): it may be asked back.
        Clarifications (_clarify, owner + Matt 2026-10-28):
          * "לא הבנתי" / "what?" / "why?"  -> once more, explained; a second "not understood" moves on (the default,
            shown as an assumption -- or, with no valid default, the field is held OPEN);
          * "לא יודע" / "not sure"          -> never repeated: the field's default, written and shown as an assumption;
          * no valid default (a sensitive `confirm` field: privacy, data, who may see it) -> one explained repeat;
            if still unsettled the field is held OPEN (brief.open_material, so the approval gate sees it) and is not
            asked again by itself -- an open field, never a loop.
        Any other reply settles it -- a stated value, "you decide", or words that fill nothing (Spec.hear then
        records the field's default as an assumption the customer can change) -- so the same question never comes
        back by itself."""
        repeat_ok = unsure or previous in set(contested or ())
        allowed = [n for n in missing if n not in closed and (n != previous or repeat_ok)]
        if unsure and previous in allowed:
            allowed.remove(previous)
            allowed.insert(0, previous)
        return allowed

    @staticmethod
    def _clarify(spec, previous, said, typed):
        """(settle, explain again, hold open, assume the default) for a reply to the field just asked. See _askable."""
        from ..intake.artifact_fields import CONDITIONAL
        text = (said or '').strip().lower()
        kind = None
        if typed and previous and spec is not None:
            if re.search(_NOT_UNDERSTOOD_RX, text, re.I):
                kind = 'not_understood'
            elif re.search(_DONT_KNOW_RX, text, re.I):
                kind = 'dont_know'
        if kind is None:
            return True, False, False, False
        f = next((x for x in list(spec.fields) + list(CONDITIONAL.values()) if x.name == previous), None)
        no_default = f is None or f.confirm                  # sensitive: never silently assumed
        last = spec.log[-1] if spec.log else None
        explained = last is not None and last.field == previous and last.mode in ('explain', 'short')
        if kind == 'dont_know' and not no_default:
            return True, False, False, True                  # the default, shown; never repeated
        if not explained:
            return False, True, False, False                 # once more, explained
        if no_default:
            return False, False, True, False                 # held open: not asked again by itself
        return True, False, False, True                      # explained already: move on with the default, shown

    @staticmethod
    def _family_for(spec, said, typed, stored=None):
        """The product family comes from what the customer TYPED. A button label never changes it (the label of
        content_only=yes, "...בלי שמירת נתונים", reads as another family and used to wipe the whole spec).
        2026-12-05 (review of #678): a brief whose family the model decided (hints.output_family) is that family here
        too; the words never override it (the owner's restaurant brief had gaps of 'media' while it was a website)."""
        from ..intake.families import classify_family, named_family
        from ..intake.gaps import Spec
        if stored is not None:
            return spec if spec is not None and spec.kind == stored else Spec(stored, [])
        kind = named_family(said) if typed else None
        if spec is None:
            return Spec(kind or (classify_family(said) if typed else 'website'), [])
        if kind is not None and kind != spec.kind:      # the customer typed a different product: start over
            return Spec(kind, [])
        return spec

    @staticmethod
    def _stored_family(brief):
        from ..intake.families import FAMILY_HINT
        return ((getattr(brief, 'hints', None) or {}).get(FAMILY_HINT)) if brief is not None else None

    def _replayed_spec(self, project_id, stored=None):
        """(spec, the field asked in the last assistant turn, fields held open) rebuilt from the store: every customer turn before
        this one is heard again (buttons with their stored answers, typed text with the deterministic interpreter)
        and every question the assistant asked is logged again from its stored `asked`. (None, None) when there is
        no history yet. Nothing is kept in this process."""
        from ..intake.artifact_fields import CONDITIONAL
        from ..intake.gaps import LogEntry, language_of
        try:
            history = list(self.store.messages_for(project_id, limit=200))
        except Exception:
            return None, None, set()
        if history and history[-1].get('role') == 'customer':
            history = history[:-1]                            # this turn was stored before routing
        spec, previous, held = None, None, set()
        for m in history:
            meta = m.get('interpretation') or {}
            if m.get('role') == 'customer' and meta.get('label'):
                continue                                      # warehouse 128: a platform label, not the customer's words
            if m.get('role') == 'customer':
                text = m.get('content') or ''
                lang = LANG.of_text(text)[0] or 'he'
                answers = meta.get('answers') if isinstance(meta.get('answers'), dict) else None
                typed_text = '' if answers else text
                props = DeterministicInterpreter().interpret(typed_text, None).proposals if typed_text else ()
                said, props, typed = self._heard(typed_text, answers, props, lang)
                said = said or text
                spec = self._family_for(spec, said, typed, stored)
                settle, _, hold, _ = self._clarify(spec, previous, said, typed)   # the same rule as the live turn
                spec.hear(said, props, settle=settle)
                if hold or self._unsettled_sensitive(spec, previous, settle):
                    held.add(previous)
                self._delegated_defaults(spec, previous, held, said, typed)
                held = {h for h in held if spec.value(h) is None}
            elif m.get('role') == 'assistant':
                asked = list(meta.get('asked') or [])
                previous = meta.get('gap_field') or (asked[0] if asked else None)
                if spec is not None and previous is not None:
                    names = {f.name for f in spec.fields} | set(CONDITIONAL)
                    if previous in names:
                        spec.log.append(LogEntry(len(spec.ledger.messages), previous,
                                                 LANG.resolve(spec.ledger.messages[0] if spec.ledger.messages else None, '', None), 'replay',
                                                 spec.fingerprint(), 'explain' if meta.get('explained') else 'ask'))
        return spec, previous, held

    @staticmethod
    def _delegated_defaults(spec, previous, held, said, typed, brief=None):
        """Explicit delegation settles only the asked/held fields, visibly and with provenance.
        Uncertainty alone is not delegation; confirmed requirements are never replaced.
        The same operation is replayed from the durable customer message."""
        from ..intake.gaps import language_of
        from ..intake.artifact_fields import CONDITIONAL
        from ..intake.sources import Requirement, Span, ASSUMED, STATED
        # A mention inside a refusal or a quoted question is not permission.
        explicit = re.fullmatch(
            r'\s*(?:בבקשה\s+|please\s+)?(?:תחליט(?: אתה|י)?|תבחר אתה|תבחרי את|לא משנה לי|'
            r'you decide|your call|up to you|قرر|اختر أنت|اختر انت|لا يهمني)'
            r'(?:\s+(?:בבקשה|please))?\s*[.!؟?]*\s*', said or '', re.I)
        if spec is None or not typed or not explicit:
            return {}
        fields = {f.name: f for f in list(spec.fields) + list(CONDITIONAL.values())}
        defaults = {}
        for name in sorted(set(held) | ({previous} if previous else set())):
            f, q = fields.get(name), d.BY_ID.get(name)
            cur = spec.ledger.current(name)
            confirmed = (brief.fields.get(name) or {}).get('source') in intake_agent.CONFIRMED_SOURCES if brief else False
            if f is None or q is None or confirmed or (cur is not None and cur.status == STATED):
                continue
            value = LANG.resolve(spec.ledger.messages[0] if spec.ledger.messages else None, '', None) if name == 'languages' else f.default
            if q.kind != 'text' and value not in {o.value for o in q.options}:
                continue
            spec.ledger.add(Requirement(name, value, ASSUMED,
                Span(len(spec.ledger.messages) - 1, 0, len(said), said), why='delegated'))
            defaults[name] = value
        return defaults

    @staticmethod
    def _finding_message(f, lang, T=None) -> str:
        """One finding in one sentence of the customer's language: what, why and the next action (warehouse 132)."""
        return FW.sentence(f, lang if lang in FW.LANGS else 'en')

    @staticmethod
    def _blocked_reply(blocked, lang) -> str:
        """What blocks the build, in the customer's language and words, each finding with its next action (warehouse 132).
        One table (planning/feasibility_words.py): this route no longer derives words of its own, and shows no platform
        name of an item to any customer."""
        return BlockedPart(FW.reply(blocked, lang if lang in FW.LANGS else 'en'))

    _last_reply_was_why = False

    def _prev_ready(self, project_id) -> bool:
        """The previous assistant turn already said the plan is ready (do not repeat the same sentence)."""
        try:
            prev = [m for m in self.store.messages_for(project_id, limit=6) if m.get('role') == 'assistant']
        except Exception:
            return False
        return bool(prev) and any(a.get('type') == 'show_plan' for a in ((prev[-1].get('interpretation') or {}).get('actions') or []))

    def _repeats(self, project_id, asked) -> bool:
        """The same open question was already the subject of the previous answer."""
        try:
            prev = [m for m in self.store.messages_for(project_id, limit=6) if m.get('role') == 'assistant']
        except Exception:
            return False
        if not prev:
            return False
        last = prev[-1].get('interpretation') or {}
        self._last_reply_was_why = bool(last.get('explained'))
        return bool(last.get('asked')) and last.get('asked') == [q.id for q in asked]

    def _ask_line(self, res, row, lang, T, *, unsure: bool) -> list[str]:
        """One short line per turn: verify a pre-selected value, explain why on
        "I don't know"/repeats, otherwise just ask. Never the same sentence twice."""
        q = res.asked[0]
        if unsure and self._last_reply_was_why:
            opts = ' / '.join(q.label(o, lang) for o in q.options[:4])
            return [T['options'].format(q=_short(q.field, lang) + ' —', opts=opts) if opts else T['ask_one']]
        if unsure:
            out = [T['why'].format(why=q.why(lang).rstrip('.') + '.')]
            rec = q.recommended if q.recommended and q.recommended != '__from_request__' else None
            out.append(T['unsure'].format(rec=d._label(q, rec, lang)) if rec and q.delegable else
                       (T['unsure_norec'] if q.delegable else ''))
            return [x for x in out if x]
        # Michael 2026-11-13: the card (pre-selected from the request) asks; the text does not repeat a guessed value
        # as "I understood: X. right?" -- only confirmed facts are restated
        if res.contradictions or q.id == 'access_scope':
            return [T['decide']]
        return [T['ask_one'] if len(res.asked) == 1 else T['ask'] + ':']

    def _answer(self, intent, row, plan, ctx, message, T, lang) -> str:
        if intent == 'status':
            b = ctx.get('latest_build')
            if not b:
                return T['status_none']
            c = ctx.get('task_counts') or {}
            return T['status'].format(status=b.get('status'), phase=f' ({b["phase"]})' if b.get('phase') else '',
                                      done=c.get('SUCCEEDED', 0), running=c.get('RUNNING', 0),
                                      pending=c.get('PENDING', 0) + c.get('READY', 0), failed=c.get('FAILED', 0) + c.get('BLOCKED', 0))
        if row is None:
            return T['nothing']
        if intent == 'missing':
            # C6: what is missing is what the detector still asks (then the catalog's fallback), not the catalog list
            pend = (d.must_ask(row.brief) if row.brief.detector else d.pending(row.brief))
            names = [d.BY_ID[f].text(lang) if f in d.BY_ID else f
                     for f in (row.brief.open_material if row.brief.detector else ())]
            names += [q.text(lang) for q in pend if q.field not in row.brief.open_material]
            if not names and not d.contradictions(row.brief):
                return T['missing_none']
            return T['missing'] + ' ' + '; '.join(names[:4])
        if intent == 'recommend':
            assumed = [(k, f['value']) for k, f in row.brief.fields.items() if f.get('source') in ('delegated', 'default')
                       and d.BY_ID.get(k) and d.BY_ID[k].kind == 'choice']
            return T['recommend'] + ' ' + '; '.join(_label(k, v, lang) for k, v in assumed[:8])
        if intent == 'cost':
            if not plan or not row.complete:               # before gate 1 the range is said, never hidden
                from ..intake import approval_flow as AF
                lo, hi = AF.cost_range(row.brief, self.plan_credits)
                return AF.range_line(lang, lo, hi) + ('' if lo == hi else ' ' + T['cost_unknown'])
            return T['cost'].format(credits=self.credits if self.credits is not None else '—',
                                    cap=plan['budget']['graph_authorized_usd'])
        if intent == 'feasibility':
            return self._feasibility_answer(message, row, T, lang)
        if intent == 'approve':
            if plan and plan.get('executable') and row.complete:
                return T['approve']
            blocked = [f for f in ((plan or {}).get('feasibility') or self._feasibility(row)).get('findings', [])
                       if f['outcome'] in (F.BLOCKED, F.UNSUPPORTED, F.UNKNOWN)]
            pend = [q.text(lang) for q in d.pending(row.brief)]
            if blocked:                      # warehouse 132: the reasons are said in words, never as the platform's item names
                return ' '.join(([T['approve_not_ready'] + ' ' + '; '.join(pend[:4])] if pend else []) + [self._blocked_reply(blocked, lang)])
            return T['approve_not_ready'] + ' ' + '; '.join(pend[:4] or ['—'])
        if intent == 'modify':
            return T['modify']
        return T['nothing']

    def _feasibility_answer(self, message, row, T, lang='he') -> str:
        """Answers "can we add X?" from the registries, never from a model."""
        import dataclasses
        from ..product_architect import strip_whatsapp_links
        message = strip_whatsapp_links(message)          # a WhatsApp link is a hyperlink, not an SMS capability
        contract = C.from_brief(row.brief)
        out = []
        for name, rx in _FEAS_KEYS:
            if not re.search(rx, message, re.I):
                continue
            probe = contract
            if name == 'sign-in':
                probe = dataclasses.replace(contract, authentication_requirements={'mode': 'simple', 'source': 'probe'})
            elif name in ('payments', 'email', 'sms'):
                probe = dataclasses.replace(contract, integrations=[{'kind': name, 'detected_from': 'question', 'status': 'probe'}])
            elif name == 'mobile app':
                probe = dataclasses.replace(contract, product_family='mobile_app')
            res = F.assess(probe, _TURN_ACCOUNT.get())
            hit = [f for f in res.findings if name.split()[0] in f.item or (name == 'mobile app' and 'family' in f.item)
                   or (name == 'images' and False)]
            if name == 'publishing':
                hit = [f for f in res.findings if f.item == 'publishing']
            if name == 'images':
                from ..planning import registry_view as R
                st = R.agent_status('image_agent')
                hit = [] if st in R.VERIFIED else [F.Finding('images', F.BLOCKED, f'image generation is {st}', 'upload your own images')]
            lang = lang if lang in FW.LANGS else 'en'
            if hit and hit[0].outcome in (F.BLOCKED, F.UNSUPPORTED, F.WITH_CONSTRAINTS):
                out.append(FW.sentence(hit[0].to_dict(), lang))        # warehouse 132: what, why and the next action
            else:
                out.append(FW.available(name, lang))
        return ' '.join(out) or T['nothing']
