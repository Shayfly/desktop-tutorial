"""A failed build is said in the conversation, with one action (warehouse 77c, owner 2026-11-16).

Found: a customer whose build failed saw nothing in the conversation -- the failure lived only in the build tab, so a
customer who stayed in the chat waited for a build that had already ended. Method document part B section 9: every
state has a screen, a text, an action and a way out; there is no state change without a message in the conversation.

The worker calls `announce_if_failed` after the build job ends. It writes ONE assistant message to the project's
conversation (idempotent on `build-failed:<build_id>`), saying the build failed, whether the credits went back, and
offering exactly one action: "try again" (the approval screen) or, when only the customer can supply what is missing,
"complete the details". The build screen renders the error code's own line (app.js friendlyError).

Warehouse 132 (the owner, 2026-11-22): the message also says WHAT stopped the build, WHY it matters and the next
action, in the customer's words -- one sentence per finding from omni_prod/gate_words (at most MAX_SHOWN, what only
the customer can change first), read from the failed checks the build's evidence carries. The one action follows the
findings: a finding only the customer can fix makes it "edit the request". A finding with no words is logged as an
error (BUILD_FINDING_UNWORDED) and left out; with none worded, the message keeps its general sentence: never a raw
check name, never no message.
"""
from __future__ import annotations

import logging

from .models import BuildStatus

_LOG = logging.getLogger(__name__)

# Plain words (owner 2026-11-21): what happened, what happened to the money (only when the build's record says the
# reservation was released), and the one action -- named as its button is named in assets/app.js (actRetryBuild /
# editAll; tests/test_plain_words_failure_and_approval.py compares the two).
RETRY_BUTTON = {'he': 'לנסות לבנות שוב', 'en': 'Try building again', 'ar': 'محاولة البناء مرة أخرى'}
EDIT_BUTTON = {'he': 'עריכת הבקשה', 'en': 'Edit requirements', 'ar': 'تعديل الطلب'}
TEXT = {
    'he': {'failed': 'לא הצלחנו לבנות את האתר הפעם.', 'refunded': 'לא חויבתם.',
           'retry': 'אפשר לנסות שוב: לחצו על "' + RETRY_BUTTON['he'] + '".',
           'retry_saved': 'נשמר שלב קודם, ואפשר להמשיך ממנו.',
           'read_again': 'שלחו את הבקשה שוב, כדי שנכין כרטיס חדש, ואשרו אותו. לא נקנה כלום.',
           'retry_pictures': 'מה שכבר נוצר ונקנה נשמר, ובניסיון חוזר לא ישולם עליו שוב.',
           'bought': 'עד כאן נקנו תמונות: {k}, בעלות של עד {usd} דולר.',
           'written_anew': 'המשחק שכתבנו נכשל שוב ושוב, ולכן בניסיון הבא נכתוב אותו מחדש.',
           'needs_input': 'חסר פרט שרק אתם יכולים לתת. כתבו אותו בבקשה: לחצו על "' + EDIT_BUTTON['he'] + '".'},
    'en': {'failed': 'We could not build the site this time.', 'refunded': 'You were not charged.',
           'retry': 'You can try again: press "' + RETRY_BUTTON['en'] + '".',
           'retry_saved': 'A completed step was saved, so the build can continue from there.',
           'read_again': 'Send the request again so we prepare a new card, and approve it. Nothing was bought.',
           'retry_pictures': 'What was already made and bought is kept, and trying again does not pay for it again.',
           'bought': 'Pictures bought so far: {k}, at a cost of at most {usd} USD.',
           'written_anew': 'The game we wrote kept failing, so the next try will write it from scratch.',
           'needs_input': 'A detail only you can give is missing. Add it to the request: press "' + EDIT_BUTTON['en'] + '".'},
    # Arabic (warehouse 132): the buttons are named as the Arabic screen names them (app.js T.ar, since #505).
    'ar': {'failed': 'لم نتمكن من بناء الموقع هذه المرة.', 'refunded': 'لم يُخصم منكم أي مبلغ.',
           'retry': 'يمكنكم المحاولة مرة أخرى: اضغطوا على "' + RETRY_BUTTON['ar'] + '".',
           'retry_saved': 'حُفظت خطوة سابقة ويمكن متابعة البناء منها.',
           'read_again': 'أرسلوا الطلب مرة أخرى لنجهّز بطاقة جديدة ثم وافقوا عليها. لم يُشترَ أي شيء.',
           'retry_pictures': 'ما تم إنشاؤه وشراؤه محفوظ، ولن يُدفع ثمنه مرة أخرى عند إعادة المحاولة.',
           'bought': 'الصور التي اشتُريت حتى الآن: {k}، بتكلفة لا تزيد عن {usd} دولار.',
           'written_anew': 'اللعبة التي كتبناها فشلت مرة بعد مرة، لذلك سنكتبها من جديد في المحاولة القادمة.',
           'needs_input': 'ينقص تفصيل لا يستطيع أحد غيركم أن يعطيه. أضيفوه إلى الطلب: اضغطوا على "' + EDIT_BUTTON['ar'] + '".'},
}
# OMNI_BUILD_RESCUE=owner (bld_590d9bc2, 2026-12-14: the owner read "לא הצלחנו לבנות את האתר הפעם" while 17 images had been
# made and six named checks had failed): the first sentence says the site was built and not delivered, and how many checks
# failed -- a check with no customer words is counted too, never dropped from the count -- and how many images were made.
RESCUE_TEXT = {
    'he': {'checks': 'האתר נבנה, אבל לא מסרנו אותו: {n} בדיקות שלנו לא עברו.',
           'one_check': 'האתר נבנה, אבל לא מסרנו אותו: בדיקה אחת שלנו לא עברה.',
           'images': 'התמונות לאתר הוכנו ({k}).'},
    'en': {'checks': 'The site was built, but we did not deliver it: {n} of our checks did not pass.',
           'one_check': 'The site was built, but we did not deliver it: one of our checks did not pass.',
           'images': 'The images for the site were made ({k}).'},
    'ar': {'checks': 'تم بناء الموقع، لكننا لم نسلّمه: {n} من فحوصاتنا لم تنجح.',
           'one_check': 'تم بناء الموقع، لكننا لم نسلّمه: فحص واحد من فحوصاتنا لم ينجح.',
           'images': 'تم إعداد صور الموقع ({k}).'},
}
# More findings than MAX_SHOWN: the rest are counted, not listed.
MORE = {'he': 'ועוד {n} דברים כאלה.', 'en': 'And {n} more like these.', 'ar': 'وهناك {n} أمور أخرى مثلها.'}
MAX_SHOWN = 3
CUSTOMER_FIXES = frozenset({'needs_customer_input', 'site_request_not_read'})


class FailureWitness:
    """Wraps the jobs repository for one run and remembers the transition to FAILED (with its error code and
    evidence). Every other call passes through unchanged."""

    def __init__(self, jobs):
        self._jobs = jobs
        self.failed: dict | None = None

    def __getattr__(self, name):
        return getattr(self._jobs, name)

    def transition(self, **kw):
        ok = self._jobs.transition(**kw)
        if kw.get('target') == BuildStatus.FAILED and ok is not False:
            self.failed = dict(kw)
        return ok


def message_for(*, build_id: str, error_code: str | None, billing: str | None, lang: str = 'he',
                findings=(), resume_available: bool = False, resume_from_build_id: str | None = None,
                written_anew: bool = False, keeps_pictures: bool = False, bought: tuple | None = None) -> dict:
    """The assistant message for a failed build: text + the one action. `findings`: gate_words keys (gate_words.
    findings), said one sentence each before the action; empty = the general sentence alone, as before."""
    lang = lang if lang in TEXT else 'en'   # #505: an Arabic customer reads English, not Hebrew, until Arabic is written
    T = TEXT[lang]
    customer = error_code in CUSTOMER_FIXES
    parts = [T['failed']]
    final = None
    keys, said = [], []
    if findings:
        from . import gate_words
        for k in findings:
            try:
                said.append(gate_words.words(k, lang))
                keys.append(k)
            except gate_words.NoWords as exc:     # D3: logged and left out, never a crash in the worker's finally
                _LOG.error('BUILD_FINDING_UNWORDED build=%s: %s -- not said', build_id, exc)
    if said:
        customer = customer or any(w['action'] == 'edit' for w in said)
        step = 'edit' if customer else 'retry'
        # D2 (review 2026-11-22): the button is named once, at the end. One finding's own step is said as it is;
        # findings with different steps of the same action share that action's general step.
        steps = list(dict.fromkeys(w['next'] for w in said if w['action'] == step))
        final = steps[0] if len(steps) == 1 else (gate_words.NEXT[lang][step] if steps else None)
        for w in said[:MAX_SHOWN]:
            parts.append(f"{w['what']} — {w['why']}.")
        if len(said) > MAX_SHOWN:
            parts.append(MORE[lang].format(n=len(said) - MAX_SHOWN))
    if bought:                                  # (pictures, the most they cost) bought before the build stopped
        parts.append(T['bought'].format(k=bought[0], usd=bought[1]))
    if billing == 'released':
        parts.append(T['refunded'])
    if not customer and written_anew:           # the saved step is the plan alone: what the next try does is said instead
        parts.append(T['written_anew'])
    elif not customer and resume_available:
        parts.append(T['retry_pictures' if keeps_pictures else 'retry_saved'])
    if error_code == 'site_request_not_read':
        final = T['read_again']
    parts.append(final or (T['needs_input'] if customer else T['retry']))
    action = ({'type': 'edit_requirements', 'build_id': build_id} if customer
              else {'type': 'retry_build', 'build_id': build_id})
    if not customer and resume_available:
        action['resume_from_build_id'] = resume_from_build_id or build_id
    return {'content': ' '.join(parts),
            'interpretation': {'intent': 'build_failed', 'build_failed': build_id, 'error_code': error_code,
                               **({'findings': keys} if keys else {}),
                               'actions': [action]}}


def _bought(evidence: dict) -> tuple | None:
    """(how many pictures, the most they cost in USD) the stopped build had bought, from its site_art report; None: none."""
    art = evidence.get('site_art')
    if not isinstance(art, dict) or not art.get('bought'):
        return None
    return len(art['bought']), (art.get('cost') or {}).get('build_upper_bound_usd', '?')


def announce_if_failed(witness: FailureWitness, *, conversation, request: dict | None, build_id: str) -> bool:
    """Write the failure into the conversation when the run ended FAILED. Never changes the build's outcome; a
    failure to write is logged as an error (loud), not swallowed in silence. Returns True when a message was written."""
    if witness.failed is None or conversation is None:
        return False
    request = request or {}
    project_id, account_id = request.get('public_project_id'), request.get('user_id')
    if not project_id or not account_id:
        _LOG.error('BUILD_FAILED_NOT_ANNOUNCED build=%s: the job request has no project or account', build_id)
        return False
    evidence = witness.failed.get('evidence_json') or {}
    from .build_checkpoint import continue_from, keeps_pictures
    source = continue_from(evidence, build_id=build_id, status=BuildStatus.FAILED, error_code=witness.failed.get('error_code'))
    from . import gate_words
    keys, unworded = gate_words.collect(gate_words.verification_failures(evidence),
                                        error_code=witness.failed.get('error_code'),
                                        error_message=witness.failed.get('error_message'))
    for reason in unworded:                   # D1: each one loud; the worded findings are still said
        _LOG.error('BUILD_FINDING_UNWORDED build=%s: %s -- not said', build_id, reason)
    msg = message_for(build_id=build_id, error_code=witness.failed.get('error_code'), written_anew=bool(evidence.get('game_written_anew')),
                      billing=evidence.get('billing'), lang=str(request.get('lang') or 'he'), findings=keys,
                      resume_available=source is not None, resume_from_build_id=source, keeps_pictures=keeps_pictures(evidence), bought=_bought(evidence))
    # the checks that failed, each counted once (F5 of the review of #755: worded keys were de-duplicated and unworded
    # reasons were not, so one check failing twice counted twice and the count was wrong both ways)
    checks = len({str(f.get('acceptance_id')) for f in gate_words.verification_failures(evidence) or ()
                  if isinstance(f, dict) and f.get('acceptance_id')})
    rescue = _rescue_counts(account_id, witness.failed.get('error_code'), evidence, checks, build_id)
    if rescue:                                # OMNI_BUILD_RESCUE=owner: the same message, its first sentence specific
        msg['content'] = rescued_content(msg['content'], str(request.get('lang') or 'he'), rescue)
    try:
        conversation.add_message(project_id=project_id, account_id=str(account_id), role='assistant',
                                 content=msg['content'], interpretation=msg['interpretation'],
                                 request_key=f'build-failed:{build_id}')
    except Exception:
        _LOG.exception('BUILD_FAILED_NOT_ANNOUNCED build=%s: the conversation could not be written', build_id)
        return False
    return True


def _rescue_counts(account_id, error_code, evidence: dict, checks: int, build_id: str) -> dict | None:
    """{'checks', 'images'} for the first sentence, only with OMNI_BUILD_RESCUE=owner on the owner's account and a build
    that failed its checks; None otherwise. An invalid flag value is logged as an error here (the build itself already
    raised on it) and the general sentence is kept: the announcement is never lost to it."""
    from .pricing import build_rescue
    try:
        on = build_rescue(account_id)
    except ValueError as exc:
        _LOG.error('BUILD_RESCUE_FLAG_INVALID build=%s: %s', build_id, exc)
        return None
    if not on or error_code != 'verification_failed' or checks <= 0:
        return None
    images = ((evidence.get('build_rescue') or {}).get('images') or {}) if isinstance(evidence, dict) else {}
    return {'checks': checks, 'images': int(images.get('images') or 0) if isinstance(images, dict) else 0}


def rescued_content(content: str, lang: str, rescue: dict) -> str:
    """The message with its general first sentence (TEXT[lang]['failed']) replaced by the specific one: the site was
    built and not delivered, how many checks failed, how many images were made. Raises when the content does not start
    with the general sentence (never a sentence glued to the wrong place)."""
    lang = lang if lang in TEXT else 'en'
    general, R = TEXT[lang]['failed'], RESCUE_TEXT[lang]
    if not content.startswith(general):
        raise ValueError('rescued_content: the message does not start with the general sentence')
    n = int(rescue['checks'])
    parts = [R['one_check'] if n == 1 else R['checks'].format(n=n)]
    if int(rescue.get('images') or 0) > 0:
        parts.append(R['images'].format(k=int(rescue['images'])))
    return ' '.join(parts) + content[len(general):]
