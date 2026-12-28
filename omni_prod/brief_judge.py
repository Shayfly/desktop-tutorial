"""The brief judge, stage 1: REPORT ONLY (the owner, 2026-12-28, "כן"; OMNI_BRIEF_JUDGE = off | owner, code default off, HIS account only).

It is not a new reviewer. It asks the reviewers that exist to say, in addition to what they already say, what of the customer's own words they can SEE:

  sites   the design critic (design_review.DesignCritic), which already gets the whole request and the whole pages on both site routes: its one call also lists `asked`
  games   the playtest reviewer (game_free/playtest_review.PlaytestReviewer: its model, its 0.30 USD cap and its durable slots), in a call of its own at the END,
          on the version that ships. NOT inside the look that picture_returns uses to return findings: that look decides what is repaired, and a longer question
          there would change its answers, its length and how many looks the cap leaves it. The return road is byte for byte what it was.

Rules of the `asked` list: a quote counts only when it is literally in the request and not negated there (picture_returns.said_in); "no" is reported only after a
second, blind look says "no" too, otherwise it is cannot_tell. Nothing here is an AcceptanceFailure, a finding or a repair round. An outage, an answer that is not
the shape asked for, no money or no time is "not checked" with its reason, never a pass. The summary the owner reads (lines) holds no free text of a model: his own
words, the names of buttons and fixed sentences.

What it proves and what it does not: two looks of one model on the same pictures can be wrong in the same way, and a still picture cannot show sound, rules or
what happens later. No judgement quality is measured here."""
from __future__ import annotations

import hashlib
import json
import logging
import os

_LOG = logging.getLogger(__name__)
FLAG = 'OMNI_BRIEF_JUDGE'
MODES = ('off', 'owner')
MAX_ITEMS = 12
QUOTE_CHARS = 160
SHOWN_CHARS = 60                   # of a quote in the summary
SHOWN_ITEMS = 5                    # quotes or names in one line of the summary
SEEN = ('yes', 'no', 'cannot_tell')
SITE_MIN_SECONDS_LEFT = 300        # the second look of a site is not started with less of the build's time left
SECOND_LOOK_SECONDS = 60           # one request of the second look: past it the call is given up and the item stays cannot_tell
SECOND_MAX_TOKENS = 1500

ASKED_INSTRUCTION = (
    ' In the same JSON object, also answer "asked": a list with one entry for each concrete thing the customer asked for in customer_request that a visitor could SEE: '
    '{"quote": "<their exact words, copied letter for letter from customer_request>", "seen": "yes"|"no"|"cannot_tell", "picture": "<the picture that shows it, or \\"\\">"}. '
    'Never an entry for something they asked NOT to have. "cannot_tell" for what a still picture cannot show (sound, rules, behaviour, a later screen) and whenever you are '
    f'not sure. At most {MAX_ITEMS} entries. This list is a report: it does not change your findings.')

SECOND_SYSTEM = (
    'You get pictures of a product and a list of requests in a customer\'s own words. For each request say whether it can be SEEN in the pictures. Answer ONE JSON object and '
    'nothing else: {"asked": [{"quote": "<the request, copied exactly as given>", "seen": "yes"|"no"|"cannot_tell", "picture": "<name or \\"\\">"}]}. One entry for each '
    'request. "no" only when anyone would agree it is not there; "cannot_tell" when a still picture cannot show it or you are not sure.')


def mode(env=None) -> str:
    raw = ((os.environ if env is None else env).get(FLAG) or 'off').strip().lower()
    if raw not in MODES:
        raise ValueError(f'{FLAG} must be one of {list(MODES)}, not {raw!r}')
    return raw


def enabled(account_id, env=None) -> bool:
    from .pricing import owner_account
    return mode(env) == 'owner' and owner_account(account_id)


def _flat(text) -> str:
    return ' '.join(str(text or '').split())


def said(quote: str, request: str) -> bool:
    """The quote is the customer's own words, not negated there. The same rule a picture finding is held to (picture_returns.said_in)."""
    from .game_free.picture_returns import said_in
    return said_in(quote, request)


def check_asked(rows, request: str, names) -> tuple[list, list] | None:
    """(items, refused) of the model's "asked" list, or None when it is not a list (the answer is not what was asked for: not checked)."""
    if not isinstance(rows, list):
        return None
    from .secret_redaction import redact
    items, refused, had = [], [], set()
    for row in rows[:MAX_ITEMS * 2]:
        quote, seen = (row.get('quote'), row.get('seen')) if isinstance(row, dict) else (None, None)
        if not isinstance(quote, str) or seen not in SEEN:
            refused.append({'why': 'not an entry of the shape asked for'})
            continue
        quote = _flat(quote)[:QUOTE_CHARS]
        if not said(quote, request):
            refused.append({'why': 'the quote is not in the request, or is negated there', 'quote': redact(quote)[:SHOWN_CHARS]})
            continue
        if quote in had or len(items) >= MAX_ITEMS:
            continue
        had.add(quote)
        picture = row.get('picture')
        items.append({'quote': redact(quote), 'seen': seen, 'picture': picture if picture in names else '', 'looks': [seen]})
    return items, refused


def confirm(items: list, second: list | None) -> list:
    """A "no" stays only when the second look says "no" of the same words; a second look that did not answer confirms nothing."""
    other = {i['quote']: i['seen'] for i in (second or [])}
    for item in items:
        if item['looks'][0] != 'no':
            continue
        again = other.get(item['quote'])
        item['looks'] = ['no', again or 'not_checked']
        item['seen'] = 'no' if again == 'no' else 'cannot_tell'
    return items


# ---- what the owner reads ---------------------------------------------------------------------------------------------
WORDS = {
    'he': {'missing': 'ביקשת ולא ראינו בתמונות: {}', 'unsure': 'ביקשת ולא הצלחנו לשפוט מתמונות: {}', 'style': 'הסגנון שביקשת לא נראה כפי שביקשת: {}',
           'text': 'יש טקסט שקשה לקרוא בתמונה: {}', 'label': 'הכפתור {} לא נראה עושה את מה שכתוב עליו', 'dead_label': 'לחיצה על {} בתחילת המשחק לא שינתה שום דבר',
           'pause_open': 'כפתור ההפסקה לא פתח את מסך ההפסקה', 'pause_back': 'ממסך ההפסקה לא חזרנו למשחק', 'response': 'זמן תגובה (בצעדי משחק, בלי זמן המסך של הטלפון): {}',
           'dead_button': 'כפתור שלא עושה כלום: {}', 'dead_link': 'קישור שלא מוביל לשום מקום: {}', 'dead_menu': 'תפריט שלא נפתח: {}', 'dead_form': 'טופס שלא עושה כלום בשליחה: {}',
           'all_seen': 'כל מה שהצלחנו לבדוק מתוך הבקשה שלך נראה בתמונות.', 'not_checked': 'לא נבדק: {} ({})',
           'asked': 'מה שביקשת', 'style_what': 'הסגנון', 'buttons': 'כפתורי הפעולה', 'pause': 'כפתור ההפסקה', 'clicks': 'הכפתורים והתפריטים', 'timing': 'זמן התגובה',
           'outage': 'הבדיקה לא ענתה', 'invalid': 'התשובה של הבדיקה לא הייתה תקינה', 'budget': 'נגמר התקציב לבדיקה', 'time': 'לא נשאר זמן בבנייה',
           'no_pictures': 'אין תמונות של הגרסה הזאת', 'off': 'הבדיקה הזאת כבויה', 'none': 'לא נמצאה בקשה שאפשר לראות', 'partial': 'חלק לא נבדקו', 'no_browser': 'לא רץ דפדפן',
           'open': 'תחילת המשחק', 'sideways': 'טלפון לרוחב', 'after_taps': 'אחרי לחיצות', 'desktop': 'מחשב', 'mobile': 'טלפון'},
    'ar': {'missing': 'طلبت ولم نره في الصور: {}', 'unsure': 'طلبت ولم نستطع الحكم من الصور: {}', 'style': 'الأسلوب الذي طلبته لا يبدو كما طلبت: {}',
           'text': 'هناك نص تصعب قراءته في الصورة: {}', 'label': 'الزر {} لا يبدو أنه يفعل ما كتب عليه', 'dead_label': 'الضغط على {} في بداية اللعبة لم يغير شيئا',
           'pause_open': 'زر الإيقاف المؤقت لم يفتح شاشة الإيقاف', 'pause_back': 'لم نعد من شاشة الإيقاف إلى اللعبة', 'response': 'زمن الاستجابة (بخطوات اللعبة، دون زمن شاشة الهاتف): {}',
           'dead_button': 'زر لا يفعل شيئا: {}', 'dead_link': 'رابط لا يقود إلى أي مكان: {}', 'dead_menu': 'قائمة لا تفتح: {}', 'dead_form': 'نموذج لا يفعل شيئا عند الإرسال: {}',
           'all_seen': 'كل ما استطعنا فحصه من طلبك يظهر في الصور.', 'not_checked': 'لم يفحص: {} ({})',
           'asked': 'ما طلبته', 'style_what': 'الأسلوب', 'buttons': 'أزرار الحركة', 'pause': 'زر الإيقاف المؤقت', 'clicks': 'الأزرار والقوائم', 'timing': 'زمن الاستجابة',
           'outage': 'الفحص لم يجب', 'invalid': 'جواب الفحص غير صالح', 'budget': 'انتهت ميزانية الفحص', 'time': 'لم يبق وقت في البناء',
           'no_pictures': 'لا توجد صور لهذه النسخة', 'off': 'هذا الفحص متوقف', 'none': 'لم يعثر على طلب يمكن رؤيته', 'partial': 'لم يفحص جزء منها', 'no_browser': 'لم يعمل متصفح',
           'open': 'بداية اللعبة', 'sideways': 'الهاتف بالعرض', 'after_taps': 'بعد الضغطات', 'desktop': 'حاسوب', 'mobile': 'هاتف'},
    'en': {'missing': 'You asked for this and we did not see it in the pictures: {}', 'unsure': 'You asked for this and we could not judge it from pictures: {}',
           'style': 'The style you asked for does not look as you asked: {}', 'text': 'Some text is hard to read in the picture: {}',
           'label': 'The button {} does not look like it does what it says', 'dead_label': 'Pressing {} at the start of the game changed nothing',
           'pause_open': 'The pause button did not open the pause screen', 'pause_back': 'The pause screen did not return to the game',
           'response': 'Response time (in game steps, without the phone\'s own screen delay): {}', 'dead_button': 'A button that does nothing: {}',
           'dead_link': 'A link that leads nowhere: {}', 'dead_menu': 'A menu that does not open: {}', 'dead_form': 'A form that does nothing when sent: {}',
           'all_seen': 'Everything of your request that we could check is seen in the pictures.', 'not_checked': 'Not checked: {} ({})',
           'asked': 'what you asked for', 'style_what': 'the style', 'buttons': 'the action buttons', 'pause': 'the pause button', 'clicks': 'the buttons and menus', 'timing': 'the response time',
           'outage': 'the check did not answer', 'invalid': 'the check gave an answer that could not be used', 'budget': 'the budget of the check was used up', 'time': 'the build had no time left',
           'no_pictures': 'there are no pictures of this version', 'off': 'this check is off', 'none': 'no request that can be seen was found', 'partial': 'some were not checked',
           'no_browser': 'no browser ran', 'open': 'the start of the game', 'sideways': 'the phone held sideways', 'after_taps': 'after tapping', 'desktop': 'computer', 'mobile': 'phone'},
}
REASONS = ('outage', 'invalid', 'budget', 'time', 'no_pictures', 'off', 'none', 'partial', 'no_browser')


def _quoted(values) -> str:
    shown = []
    for value in values:
        value = _flat(value)
        value = value if len(value) <= SHOWN_CHARS else value[:SHOWN_CHARS - 1] + '…'
        text = f'"{value}"'
        if value and text not in shown:
            shown.append(text)
    return ', '.join(shown[:SHOWN_ITEMS]) + (f' (+{len(shown) - SHOWN_ITEMS})' if len(shown) > SHOWN_ITEMS else '')


def lines(record: dict, lang: str) -> list[str]:
    """The summary, in the build's language (he / ar / en). Built from the record only."""
    w = WORDS[lang if lang in WORDS else 'en']
    out = []
    items = record.get('asked') or []
    missing, unsure = [i['quote'] for i in items if i['seen'] == 'no'], [i['quote'] for i in items if i['seen'] == 'cannot_tell']
    if missing:
        out.append(w['missing'].format(_quoted(missing)))
    if unsure:
        out.append(w['unsure'].format(_quoted(unsure)))
    style = [s['quote'] for s in record.get('style_not_as_asked') or [] if s.get('seen') == 'no']
    if style:
        out.append(w['style'].format(_quoted(style)))
    text = [w.get(p, p) for p in dict.fromkeys(u['picture'] for u in record.get('unreadable_text') or [])]
    if text:
        out.append(w['text'].format(', '.join(text)))
    for b in record.get('buttons') or []:
        if b.get('changed') is False:
            out.append(w['dead_label'].format(_quoted([b['label']])))
        elif b.get('does_label') == 'no':
            out.append(w['label'].format(_quoted([b['label']])))
    pause = record.get('pause') or {}
    if pause.get('opens') is False:
        out.append(w['pause_open'])
    if pause.get('returns') is False:
        out.append(w['pause_back'])
    for key in ('dead_button', 'dead_link', 'dead_menu', 'dead_form'):
        names = [c['name'] for c in record.get('clicks') or [] if c['kind'] == key]
        if names:
            out.append(w[key].format(_quoted(names)))
    times = [f'{_quoted([r["control"]])} {r["ms"]} ms' for r in record.get('response') or [] if r.get('ms') is not None]
    if times:
        out.append(w['response'].format(', '.join(times[:SHOWN_ITEMS])))
    skipped = record.get('not_checked') or []
    if items and not missing and not unsure and not style and not any(s['what'] in ('asked', 'style_what') for s in skipped):
        out.insert(0, w['all_seen'])
    out += list(dict.fromkeys(w['not_checked'].format(w[s['what']], w[s['why']]) for s in skipped))
    return out


def not_checked(record: dict, what: str, why: str, detail: str = '') -> None:
    if why not in REASONS:
        raise ValueError(f'unknown reason: {why!r}')
    from .secret_redaction import redact
    record.setdefault('not_checked', []).append({'what': what, 'why': why, **({'detail': redact(detail)[:200]} if detail else {})})


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---- sites -------------------------------------------------------------------------------------------------------------
def _click_problems(record: dict, engine) -> None:
    """What the click-through (click_flow, warn mode as before) already found and only logged."""
    from .click_flow import report as click_flow_report
    last = click_flow_report(engine).get('last')
    if not isinstance(last, dict) or last.get('status') == 'NOT_RUN':
        not_checked(record, 'clicks', 'no_browser' if last else 'off', str((last or {}).get('reason') or ''))
        return
    kinds = {'FLOW_DEAD_BUTTON': 'dead_button', 'FLOW_DEAD_LINK': 'dead_link', 'FLOW_MENU_DEAD': 'dead_menu', 'FLOW_FORM_NO_ACTION': 'dead_form'}
    clicks = []
    for f in last.get('findings') or []:
        if f.get('code') in kinds:
            where = str(f.get('where') or '')
            name = where.split('"', 2)[1] if where.count('"') >= 2 else where
            clicks.append({'kind': kinds[f['code']], 'name': name[:SHOWN_CHARS], 'viewport': f.get('viewport')})
    record['clicks'] = clicks
    if last.get('status') == 'partial':
        not_checked(record, 'clicks', 'partial')


class SiteJudge:
    """Kept on the engine from the gates' installation to the end of the build."""

    def __init__(self, critic, prompt: str):
        self.critic, self.prompt = critic, prompt
        self.record: dict = {'kind': 'site', 'flag': 'owner', 'information_only': True}

    def _shipped(self, engine) -> tuple | None:
        """The hashes of the pictures the critic would be sent for the version that ships (the visual check's own, restored with a refused revision)."""
        from .behavior_acceptance import find_in_chain
        from .visual_qa import VisualQAExecutor
        visual = find_in_chain(getattr(engine, 'executor', None), VisualQAExecutor)
        if visual is None:
            return None
        images = ()
        if getattr(visual, 'last_full_shots', None):
            from .g_apple.reviewers import full_pictures
            images = full_pictures(visual.last_full_shots)[0]
        shots = getattr(visual, 'last_shots', None) or {}
        images = images or tuple(shots[v] for v in ('desktop', 'mobile') if shots.get(v))
        return tuple(sha(i) for i in images) or None

    def _second(self, images: tuple, quotes: list) -> tuple[list | None, str, str, str]:
        """(items, reason, detail, model) of the blind second look."""
        import threading
        from .game_free.picture_returns import _tolerated
        from .verification_verdict import reraise_control
        kwargs = dict(system=SECOND_SYSTEM, user=json.dumps({'requests': quotes}, ensure_ascii=False), max_tokens=SECOND_MAX_TOKENS, images=images)
        gateway, box = self.critic.gateway, {}
        if getattr(gateway, 'accepts_task_tag', False):
            kwargs['task'] = 'review'

        def run():
            try:
                box['value'] = gateway.complete_json(**kwargs)
            except BaseException as exc:        # noqa: BLE001 -- handed to the caller's thread
                box['error'] = exc
        try:
            worker = threading.Thread(target=run, name='brief-judge', daemon=True)
            worker.start()
            worker.join(SECOND_LOOK_SECONDS)
            if worker.is_alive():
                return None, 'outage', f'no answer within {SECOND_LOOK_SECONDS} s', ''
            if 'error' in box:
                raise box['error']
        except Exception as exc:        # noqa: BLE001 -- the build goes on; an owner's stop is not ours to swallow
            if not isinstance(exc, _tolerated()):
                reraise_control(exc)
            from .model_policy import ModelPolicyViolation
            return None, 'budget' if isinstance(exc, ModelPolicyViolation) else 'outage', f'{type(exc).__name__}: {exc}', ''
        data = box.get('value')
        got = check_asked(data.get('asked') if isinstance(data, dict) else None, self.prompt, ())
        model = getattr(getattr(gateway, 'last_usage', None), 'model', None)
        return (got[0], '', '', model) if got else (None, 'invalid', '', model)

    def run(self, engine, result) -> None:
        record = self.record
        record['repository_sha256'] = _repository_sha(result)
        _click_problems(record, engine)
        hashes = self._shipped(engine)
        seen = self.critic.judged.get(hashes) if hashes else None
        if seen is None:
            not_checked(record, 'asked', 'no_pictures', 'the design look did not see the pictures of the version that ships')
            return
        record.update(picture_sha256=list(hashes), model=seen['model'])
        got = check_asked(seen['asked'], self.critic.request_text, seen['names']) if seen['status'] == 'REVIEWED' else None
        if got is None:
            not_checked(record, 'asked', 'invalid' if seen['status'] == 'REVIEWED' else 'outage', seen['reason'])
            return
        items, record['refused'] = got
        record['first_look'] = {'model': seen['model']}
        if not items:
            not_checked(record, 'asked', 'none')
        no = [i['quote'] for i in items if i['seen'] == 'no']
        if no:
            images = seen['images']
            left = getattr(engine, 'time_left', None)
            if callable(left) and left() is not None and left() < SITE_MIN_SECONDS_LEFT:
                second, why, detail, model = None, 'time', '', ''
            else:
                second, why, detail, model = self._second(images, no)
            record['second_look'] = {'model': model, 'answered': second is not None}
            if second is None:
                not_checked(record, 'asked', why, detail)
            confirm(items, second)
        record['asked'] = items


def _repository_sha(result) -> str | None:
    repo = getattr(result, 'repository', None)
    if not repo:
        return None
    from .workspace import _checksum
    return _checksum(dict(repo))


def attach(engine, request: dict, prompt: str) -> None:
    """At the gates' installation, after the design critic's. An unknown flag value raises here, before anything is paid for. With the flag off, or on another account, nothing changes."""
    if not enabled((request or {}).get('user_id')):
        return
    from .game_kit.builder import is_game_build
    core = getattr(engine, 'core', engine)
    core.brief_judge_prompt = prompt
    if is_game_build(request):
        core.brief_judge_game = True
        return
    from .behavior_acceptance import find_in_chain
    from .visual_qa import VisualQAExecutor
    visual = find_in_chain(getattr(engine, 'executor', None), VisualQAExecutor)
    critic = getattr(visual, 'design_critic', None)
    core.brief_judge_site = SiteJudge(critic, prompt) if critic is not None else 'no_critic'
    if critic is not None:
        critic.judge_asked = True


def run(engine, result, *, resumed_stage: str | None = None, recovered: bool = False):
    """The worker's call after the last thing that may change the version. It returns `result` itself, always: nothing here changes a build."""
    core = getattr(engine, 'core', engine)
    site, game = getattr(core, 'brief_judge_site', None), getattr(core, 'brief_judge_game', False)
    if not (game is True or site == 'no_critic' or isinstance(site, SiteJudge)):          # only what attach() set: any other value (a stand-in engine) is not attached
        return result
    from .game_free.picture_returns import _tolerated
    from .intake.gaps import language_of
    from .verification_verdict import reraise_control
    record = site.record if isinstance(site, SiteJudge) else {'kind': 'game' if game else 'site', 'flag': 'owner', 'information_only': True}
    core.brief_judge_record = record
    lang = language_of(getattr(core, 'brief_judge_prompt', ''))
    try:
        if resumed_stage == 'finished' or recovered:
            record['repository_sha256'] = _repository_sha(result)
            not_checked(record, 'asked', 'no_pictures' if resumed_stage == 'finished' else 'time', 'a resumed or recovered build is not judged')
        elif game:
            from .game_free.judge import run_game
            lang = run_game(core, result, record) or lang
        elif isinstance(site, SiteJudge):
            site.run(core, result)
        else:
            not_checked(record, 'asked', 'off', 'the design critic is not installed on this build')
            _click_problems(record, core)
    except Exception as exc:        # noqa: BLE001 -- report only: a defect here is "not checked", never a failed build; the owner's stop and the queue's limit go up
        if not isinstance(exc, _tolerated()):
            reraise_control(exc)
        not_checked(record, 'asked', 'outage', f'{type(exc).__name__}: {exc}')
    record['lang'] = lang
    record['lines'] = lines(record, lang)
    _LOG.info('BRIEF_JUDGE kind=%s lines=%s not_checked=%s', record['kind'], len(record['lines']), [s['what'] for s in record.get('not_checked') or []])
    return result


def evidence(engine) -> dict:
    """{'brief_judge': ...}; {} on every build the judge did not run on, so their evidence is what it was."""
    record = getattr(getattr(engine, 'core', engine), 'brief_judge_record', None)
    return {'brief_judge': record} if isinstance(record, dict) else {}
