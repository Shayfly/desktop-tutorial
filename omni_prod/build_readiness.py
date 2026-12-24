"""Why a build cannot start -- ONE reason from a CLOSED list, said the same way by the banner and the chat (79).

2026-11-11: a real customer saw the banner "לא ניתן להתחיל בבנייה כרגע" while the chat told him "התוכנית מוכנה,
אשרו את התקציב"; he asked "מה חוסם?" and neither could answer. Now `plan.can_build == False` always carries
`blocked_reason` = {code, family, message, next}, chosen by `primary_blocker` from the preview's own blockers, and the
chat reads the same object before it says "ready". If the two would disagree, the banner wins (the admission gate is
what actually starts or refuses a build).

Three families, each with its own wording and next step:
  requirements   the contract is not READY -- a question is still open
  gate           the approval gate refused (spec not approved, plan not verified, brief changed, unsupported need)
  quote          price, plan allowance or infrastructure (no quote, plan does not cover it, backend not configured)
"""
from __future__ import annotations

# Michael 2026-11-11 (308 condition 2): the list is VERSIONED. Changing the set of codes bumps REASONS_VERSION and
# records the old set in tests/test_build_readiness.py; a removed code goes to RETIRED (old code -> its successor), so a
# stored or in-flight preview carrying it still resolves to live wording -- never dead text.
REASONS_VERSION = 1
RETIRED: dict[str, str] = {}

# code -> (family, he, en, next_he, next_en). Every entry carries a next step (condition 1). Every code a preview can carry MUST be here: a test enumerates the codes
# emitted by creator_plan and the execution-plan gate and fails on any that is missing.
REASONS: dict[str, tuple[str, str, str, str, str]] = {
    'requirements_open': ('requirements',
                          'יש שאלה פתוחה על הבקשה, ולכן אי אפשר עדיין לבנות.',
                          'A question about the request is still open, so the build cannot start yet.',
                          'ענו על השאלה בשיחה.', 'Answer the question in the chat.'),
    'spec_not_approved': ('gate', 'עוד לא אישרתם שהבנתי נכון את הבקשה.', 'You have not confirmed yet that I understood the request.',
                          'לחצו בשיחה על "כן, זה נכון".', 'Press "Yes, that is right" in the chat.'),
    'plan_not_verified': ('gate', 'התוכנית עוד לא מוכנה.', 'The plan is not ready yet.',
                          'לחצו בשיחה על "כן, זה נכון" ואכין אותה.', 'Press "Yes, that is right" in the chat and I will prepare it.'),
    'brief_stale': ('gate', 'הבקשה השתנתה מאז שאישרתם אותה.', 'The request changed after you confirmed it.',
                    'אשרו את הבקשה כמו שהיא עכשיו: לחצו בשיחה על "כן, זה נכון".',
                    'Confirm the request as it is now: press "Yes, that is right" in the chat.'),
    'requirements_invalid': ('gate', 'יש בבקשה משהו שלא ניתן לבנות כפי שהוא כתוב.',
                             'The request has a requirement that cannot be built as written.',
                             'ערכו את מה שסומן.', 'Edit the marked requirement.'),
    'capability_not_feasible': ('gate', 'יש בבקשה יכולת שעדיין לא זמינה.', 'The request needs a capability that is not available yet.',
                                'ערכו את הבקשה בלי היכולת הזו, או המתינו לה.', 'Edit the request without it, or wait for it.'),
    'approval_state_unavailable': ('gate', 'כרגע אי אפשר לבדוק אם אישרתם את הבקשה. זה אצלנו, לא אצלכם.',
                                   'We cannot check right now whether you confirmed the request. This is on our side, not yours.',
                                   'נסו שוב בעוד כמה דקות.', 'Try again in a few minutes.'),
    'cost_quote_unknown': ('quote', 'לחלק מהדרישות אין עדיין מחיר.', 'Part of the request has no price yet.',
                           'ערכו את הבקשה בלי מה שסומן.', 'Edit the request without the marked requirement.'),
    'cost_quote_unavailable': ('quote', 'לא התקבלה הצעת מחיר לבנייה.', 'No price was returned for this build.',
                               'נסו שוב בעוד כמה דקות.', 'Try again in a few minutes.'),
    'plan_cannot_authorize_cost': ('quote', 'הבנייה הזו גדולה ממה שכלול אצלכם.', 'Your plan does not cover this build.',
                                   'אפשר לבקש פחות דברים, ואז הבנייה תיכנס.', 'Upgrade the plan, or make the request smaller.'),
    'qa_budget_denied': ('quote', 'תקציב בדיקות הפיתוח לא מאפשר את הבנייה הזו.', 'The development-test budget does not allow this build.',
                         'בדקו את יתרת תקציב הבדיקות.', 'Check the test budget balance.'),
    # Plain words (owner 2026-11-21): the customer has no "server operator" to turn to and nothing here is theirs to fix,
    # so the three say whose side it is on and the one thing the customer can do -- come back later.
    'durable_backend_not_configured': ('quote', 'כרגע אי אפשר לבנות. זה אצלנו, לא אצלכם.',
                                       'Building is not possible right now. This is on our side, not yours.',
                                       'נסו שוב מאוחר יותר.', 'Try again later.'),
    'infrastructure': ('quote', 'חלק ממה שהאתר שלכם צריך עוד לא מוכן אצלנו.', 'Part of what your site needs is not ready on our side yet.',
                       'נסו שוב מאוחר יותר.', 'Try again later.'),
    'image_provider': ('quote', 'כרגע אנחנו לא יכולים ליצור תמונות לאתר. זה אצלנו, לא אצלכם.',
                       'We cannot create pictures for the site right now. This is on our side, not yours.',
                       'נסו שוב מאוחר יותר.', 'Try again later.'),
}
# Dynamic codes from creator_plan: "infrastructure_<kind>_<readiness>", "image_provider_<status>".
_PREFIXES = ('infrastructure_', 'image_provider_')
# The subscription's own refusal reasons (subscription_store.authorize), said precisely instead of "not covered".
PLAN_REASONS = {
    'cost class not included in plan': ('בנייה בגודל הזה לא כלולה אצלכם.', 'Your plan does not include a build of this size.'),
    'monthly credits exhausted': ('נגמר מה שכלול אצלכם החודש.', 'The monthly credits are used up.'),
    'paid-provider budget exhausted': ('סכום הבנייה של החודש נגמר.', "This month's build budget on your plan is used up."),
}
_ORDER = {'requirements': 0, 'gate': 1, 'quote': 2}

# 77: what the customer reads for an unpriced capability or infrastructure kind -- never the internal key.
NAMES: dict[str, tuple[str, str]] = {
    'integration.payment': ('תשלום באתר', 'online payment'),
    'integration.messaging': ('שליחת הודעות', 'sending messages'),
    'integration.email': ('שליחת מיילים', 'sending email'),
    'integration.maps': ('מפה אינטראקטיבית', 'an interactive map'),
    'integration.webhook': ('חיבור למערכת חיצונית (webhook)', 'a webhook to another system'),
    'integration.oauth': ('התחברות עם חשבון חיצוני', 'sign-in with an outside account'),
    'integration.analytics': ('מדידת תנועה', 'analytics'),
    'integration.storage': ('אחסון קבצים', 'file storage'),
    'integration.database': ('חיבור למאגר מידע קיים', 'an outside database'),
    'integration.source_control': ('חיבור למאגר קוד', 'a source-control connection'),
    # 2026-12-21: the names of the capabilities the plan screen lets the customer remove (capability_dismissal), in their words
    'media.image.generate': ('תמונות שנוצרות במיוחד', 'generated pictures'),
    'media.image.edit': ('עריכת תמונות', 'picture editing'),
    'media.image.remove_background': ('הסרת רקע מתמונות', 'background removal'),
    'media.image.upscale': ('הגדלת תמונות', 'picture enlarging'),
    'media.vector.generate': ('איורים וקטוריים', 'vector illustrations'),
    'media.sprite.generate': ('דמויות ואלמנטים מצוירים למשחק', 'game sprites'),
    'media.3d.export': ('אלמנטים תלת־ממדיים', '3D elements'),
    'media.audio.dubbing': ('דיבוב', 'dubbing'),
    'media.audio.cleanup': ('ניקוי קול', 'audio cleanup'),
    'media.video.edit': ('עריכת וידאו', 'video editing'),
    'media.video.lipsync': ('סנכרון שפתיים בוידאו', 'video lip-sync'),
    'media.video.captions': ('כתוביות לוידאו', 'video captions'),
    'media.video.upscale': ('שיפור איכות וידאו', 'video upscaling'),
    'media.film.storyboard': ('סטוריבורד', 'a storyboard'),
    'media.film.shot_plan': ('תכנון צילומים', 'a shot plan'),
    'media.film.render': ('הפקת סרט', 'film rendering'),
    'ai.embedding': ('חיפוש חכם לפי משמעות', 'meaning-based search'),
    'ai.rag.ingest': ('הזנת מסמכים לחיפוש חכם', 'loading documents for smart search'),
    'ai.rag.retrieve': ('חיפוש חכם במסמכים', 'smart search in documents'),
    'ecosystem.discover': ('גילוי יצירות של אחרים', 'discovering other people\'s work'),
    'ecosystem.creator_profile': ('פרופיל יוצר', 'a creator profile'),
    'ecosystem.like': ('לייקים', 'likes'),
    'ecosystem.comment': ('תגובות', 'comments'),
    'ecosystem.follow': ('מעקב אחרי יוצרים', 'following creators'),
    'ecosystem.remix': ('גרסאות של אחרים על היצירה', 'remixes'),
    'game.multiplayer': ('משחק מרובה משתתפים', 'multiplayer play'),
    'game.matchmaking': ('שידוך שחקנים', 'player matchmaking'),
    'media.video.generate': ('יצירת וידאו', 'video generation'),
    'media.audio.tts': ('הקראה קולית', 'text to speech'),
    'media.audio.stt': ('זיהוי דיבור', 'speech recognition'),
    'media.audio.sfx': ('אפקטים קוליים', 'sound effects'),
    'media.audio.music': ('יצירת מוזיקה', 'music generation'),
    'media.audio.realtime_voice': ('שיחה קולית', 'live voice'),
    'ai.agent.tools': ('סוכן AI', 'an AI agent'),
    'ai.agent.memory': ('זיכרון לסוכן AI', 'AI agent memory'),
    'ai.agent.eval': ('בדיקות לסוכן AI', 'AI agent evaluation'),
    'target.agent': ('סוכן AI', 'an AI agent'),
    'target.mobile': ('אפליקציה לטלפון', 'a phone app'),
    'target.automation': ('אוטומציה', 'automation'),
    'target.game.3d': ('משחק תלת־ממדי', 'a 3D game'),
    'target.game.2d': ('משחק דו־ממדי', 'a 2D game'),
    'media.3d.mesh.generate': ('אלמנטים תלת־ממדיים', '3D elements'),
    'media.3d.texture': ('אלמנטים תלת־ממדיים', '3D elements'),
    'media.3d.multiview': ('אלמנטים תלת־ממדיים', '3D elements'),
    'media.3d.retopology': ('אלמנטים תלת־ממדיים', '3D elements'),
    'media.3d.optimize': ('אלמנטים תלת־ממדיים', '3D elements'),
    'media.3d.rig': ('אלמנטים תלת־ממדיים', '3D elements'),
    'media.3d.animate': ('אלמנטים תלת־ממדיים', '3D elements'),
    'media.3d.retarget': ('אלמנטים תלת־ממדיים', '3D elements'),
    'media.3d.scene.compose': ('אלמנטים תלת־ממדיים', '3D elements'),
    'media.texture.generate': ('אלמנטים תלת־ממדיים', '3D elements'),
    # 2026-12-23: a capability without a name here reached the customer as "an extra capability", which says nothing
    'target.web': ('אתר', 'a website'),
    'target.saas': ('שירות אונליין במנוי', 'an online subscription service'),
    'target.backend': ('חלק שעובד מאחורי האתר', 'a behind-the-scenes service'),
    'target.database': ('מאגר מידע', 'a database'),
    'target.android.source': ('אפליקציית אנדרואיד', 'an Android app'),
    'target.android.build': ('קובץ התקנה לאנדרואיד', 'an installable Android build'),
    'target.ios.source': ('אפליקציית אייפון', 'an iPhone app'),
    'target.ios.build': ('קובץ התקנה לאייפון', 'an installable iPhone build'),
    'target.desktop.source': ('תוכנה למחשב', 'a desktop program'),
    'integration.sms': ('שליחת SMS', 'sending text messages'),
    'publish.web': ('פרסום האתר לאוויר', 'publishing the site'),
    'publish.android': ('פרסום בחנות של אנדרואיד', 'publishing to the Android store'),
    'publish.ios': ('פרסום בחנות של אפל', 'publishing to the Apple store'),
    'publish.asset': ('פרסום קובצי היצירה', 'publishing the created files'),
    'ecosystem.marketplace': ('חנות של יוצרים', 'a creator marketplace'),
    'ecosystem.revenue_share': ('חלוקת הכנסות', 'revenue sharing'),
    **{f'software.{k}': ('בניית התוכנה', 'building the software') for k in (
        'plan', 'architecture', 'code.generate', 'code.modify', 'dependencies.install', 'build', 'test', 'repair', 'preview',
        'export', 'deploy.web')},
    'database': ('שמירת מידע מנוהלת', 'a managed database'),
    'auth_session': ('התחברות', 'sign-in'),
    'object_storage': ('אחסון קבצים', 'file storage'),
    'scheduled_http': ('משימות מתוזמנות', 'scheduled jobs'),
    'outbound': ('שליחה החוצה (מייל / הודעות)', 'outbound email or messages'),
}


def display_name(key: str, lang: str = 'he') -> str:
    he, en = NAMES.get(key, ('יכולת נוספת', 'an extra capability'))
    return he if lang == 'he' else en


def excludable(key: str) -> bool:
    """A capability the customer may choose to build without (77). Infrastructure kinds and the build floor are not."""
    return key.startswith(('integration.', 'media.', 'ai.agent.', 'target.game.')) or key in ('target.agent', 'target.mobile',
                                                                              'target.automation')


def reason_key(code: str) -> str | None:
    code = RETIRED.get(code, code)
    if code in REASONS:
        return code
    for prefix in _PREFIXES:
        if code.startswith(prefix):
            return prefix[:-1]
    return None


def primary_blocker(preview: dict, lang: str = 'he') -> dict | None:
    """The ONE reason a build cannot start, or None when it can. Precedence: requirements, then the gate, then price."""
    if preview.get('can_build'):
        return None
    candidates: list[tuple[int, int, str, dict]] = []
    if preview.get('status') not in (None, 'READY'):
        candidates.append((0, 0, 'requirements_open', {}))
    for i, b in enumerate(preview.get('blockers') or []):
        key = reason_key(str(b.get('code') or ''))
        if key is None:
            key = 'cost_quote_unavailable'           # an unknown code is never shown raw; the closed list is the rule
        candidates.append((_ORDER[REASONS[key][0]], i + 1, key, b))
    if not candidates:
        candidates.append((2, 0, 'cost_quote_unavailable', {}))
    _, _, key, b = min(candidates)
    family, he, en, next_he, next_en = REASONS[key]
    message = he if lang == 'he' else en
    detail = str(b.get('detail') or '')
    if key == 'plan_cannot_authorize_cost' and detail in PLAN_REASONS:
        message = PLAN_REASONS[detail][0 if lang == 'he' else 1]
    if key == 'cost_quote_unknown' and b.get('capability_keys'):
        message += ' (' + ', '.join(dict.fromkeys(display_name(k, lang) for k in b['capability_keys'])) + ')'
    if key == 'requirements_open':
        qs = [q.get('question') for q in preview.get('clarification_questions') or [] if q.get('question')]
        if qs:
            message += ' ' + qs[0]
    return {'code': str(b.get('code') or key), 'reason': key, 'family': family, 'message': message,
            'next': next_he if lang == 'he' else next_en, 'version': REASONS_VERSION}
