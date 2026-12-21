"""The customer's "I did not ask for this" button on the plan screen (owner approval 2026-12-21).

The planner reads the request with keywords, so it will sometimes add a capability the customer never asked for ("שילובי
מכות" contains "לובי" -> player matchmaking -> no price -> the build is blocked). The customer taps the button; the
capability is removed from the plan and stays removed.

ONE place decides which capabilities may be removed this way: DECISIONS below, every key of the registry exactly once,
with the reason. An unclassified key is an error (tests/test_capability_dismissal.py), never a default. A capability that
must stay for safety, legal, security, money or personal-data reasons, or that is the product itself, is PROTECTED.

How a dismissal is kept (no schema change): brief.hints['dismissed'] (comma list), the same JSON document of the brief
revision as every other decision of the customer. The build prompt carries it as a line (DISMISSED_PREFIX); the planner
reads it as an approved 'not_required' decision BEFORE its dependency closure (CapabilityPlanner.plan), so the planner
stays the only place that decides what exists and what only it pulled in goes with it.
"""
from __future__ import annotations

import json
from collections.abc import Mapping

DISMISSED_PREFIX = 'Customer dismissed v1: '

# key -> (dismissible, reason). Reasons of PROTECTED: floor | product | money | identity | outbound | data | publish | agent_core.
_P = False
_D = True
DECISIONS: dict[str, tuple[bool, str]] = {
    # the software lifecycle every build gets, and the delivery of it
    'software.plan': (_P, 'floor'), 'software.architecture': (_P, 'floor'), 'software.code.generate': (_P, 'floor'),
    'software.code.modify': (_P, 'floor'), 'software.dependencies.install': (_P, 'floor'), 'software.build': (_P, 'floor'),
    'software.test': (_P, 'floor'), 'software.repair': (_P, 'floor'), 'software.preview': (_P, 'floor'),
    'software.export': (_P, 'floor'), 'software.deploy.web': (_P, 'publish'),
    # what the product IS: removing it removes the product
    'target.web': (_P, 'product'), 'target.saas': (_P, 'product'), 'target.backend': (_P, 'product'),
    'target.database': (_P, 'product'), 'target.android.source': (_P, 'product'), 'target.android.build': (_P, 'product'),
    'target.ios.source': (_P, 'product'), 'target.ios.build': (_P, 'product'), 'target.desktop.source': (_P, 'product'),
    'target.agent': (_P, 'product'), 'target.automation': (_P, 'product'), 'target.game.2d': (_P, 'product'),
    'target.game.3d': (_P, 'product'),
    # pictures, sound, video, 3D: optional media the customer can build without
    'media.image.generate': (_D, 'media'), 'media.image.edit': (_D, 'media'), 'media.image.remove_background': (_D, 'media'),
    'media.image.upscale': (_D, 'media'), 'media.vector.generate': (_D, 'media'), 'media.texture.generate': (_D, 'media'),
    'media.sprite.generate': (_D, 'media'),
    'media.3d.mesh.generate': (_D, 'media'), 'media.3d.texture': (_D, 'media'), 'media.3d.multiview': (_D, 'media'),
    'media.3d.retopology': (_D, 'media'), 'media.3d.optimize': (_D, 'media'), 'media.3d.rig': (_D, 'media'),
    'media.3d.animate': (_D, 'media'), 'media.3d.retarget': (_D, 'media'), 'media.3d.export': (_D, 'media'),
    'media.3d.scene.compose': (_D, 'media'),
    'media.audio.sfx': (_D, 'media'), 'media.audio.music': (_D, 'media'), 'media.audio.tts': (_D, 'media'),
    'media.audio.stt': (_D, 'media'), 'media.audio.realtime_voice': (_D, 'media'), 'media.audio.dubbing': (_D, 'media'),
    'media.audio.cleanup': (_D, 'media'),
    'media.video.generate': (_D, 'media'), 'media.video.edit': (_D, 'media'), 'media.video.lipsync': (_D, 'media'),
    'media.video.captions': (_D, 'media'), 'media.video.upscale': (_D, 'media'),
    'media.film.storyboard': (_D, 'media'), 'media.film.shot_plan': (_D, 'media'), 'media.film.render': (_D, 'media'),
    # AI features: the agent's tools are the agent; memory, evaluation, retrieval and embeddings are add-ons
    'ai.embedding': (_D, 'ai_addon'), 'ai.rag.ingest': (_D, 'ai_addon'), 'ai.rag.retrieve': (_D, 'ai_addon'),
    'ai.agent.tools': (_P, 'agent_core'), 'ai.agent.memory': (_D, 'ai_addon'), 'ai.agent.eval': (_D, 'ai_addon'),
    # integrations: payment (money), sign-in (security), messages out (a third party gets the customer's data),
    # storage and database (personal data) stay; maps, analytics, webhooks and source control may go
    'integration.payment': (_P, 'money'), 'integration.email': (_P, 'outbound'), 'integration.sms': (_P, 'outbound'),
    'integration.messaging': (_P, 'outbound'), 'integration.maps': (_D, 'integration'),
    'integration.storage': (_P, 'data'), 'integration.database': (_P, 'data'),
    'integration.source_control': (_D, 'integration'), 'integration.oauth': (_P, 'identity'),
    'integration.analytics': (_D, 'integration'), 'integration.webhook': (_D, 'integration'),
    # publishing
    'publish.web': (_P, 'publish'), 'publish.android': (_P, 'publish'), 'publish.ios': (_P, 'publish'),
    'publish.asset': (_P, 'publish'),
    # social features of a creator ecosystem; the marketplace and the revenue share are money
    'ecosystem.discover': (_D, 'social'), 'ecosystem.creator_profile': (_D, 'social'), 'ecosystem.like': (_D, 'social'),
    'ecosystem.comment': (_D, 'social'), 'ecosystem.follow': (_D, 'social'), 'ecosystem.remix': (_D, 'social'),
    'ecosystem.marketplace': (_P, 'money'), 'ecosystem.revenue_share': (_P, 'money'),
    # games with other players
    'game.multiplayer': (_D, 'game'), 'game.matchmaking': (_D, 'game'),
}

DEPENDENCY_PURPOSE = 'dependency required by capability DAG'


class DismissalError(ValueError):
    """Loud, never ignored. `code` is the API error code."""

    def __init__(self, code: str, message: str, **detail):
        super().__init__(message)
        self.code, self.detail = code, detail


# What the API says when it refuses, in the customer's language (he, en, ar): the screen shows it as it is.
MESSAGES = {
    'brief_stale': ('הבקשה השתנתה בינתיים. הסתכלו על התוכנית המעודכנת ולחצו שוב.',
                    'The request changed in the meantime. Look at the updated plan and tap again.',
                    'تغيّر الطلب في هذه الأثناء. راجعوا الخطة المحدّثة واضغطوا مرة أخرى.'),
    'brief_incomplete': ('עוד לא סיימנו לענות על השאלות, ולכן אין עדיין תוכנית להסיר ממנה.',
                         'The questions are not finished yet, so there is no plan to remove anything from.',
                         'لم تنتهِ الأسئلة بعد، لذلك لا توجد خطة يمكن الإزالة منها.'),
    'not_dismissed': ('את זה לא הסרתם, אז אין מה להחזיר.', 'This was not removed, so there is nothing to bring back.',
                      'لم تتم إزالة هذا، لذلك لا يوجد ما يمكن إعادته.'),
    'capability_not_in_plan': ('זה כבר לא בתוכנית.', 'This is no longer in the plan.', 'هذا لم يعد في الخطة.'),
    'capability_still_needed': ('אי אפשר להסיר את זה: משהו אחר בתוכנית צריך את זה.',
                                'This cannot be removed: something else in the plan needs it.',
                                'لا يمكن إزالة هذا: شيء آخر في الخطة يحتاج إليه.'),
    'capability_not_dismissible': ('את זה אי אפשר להסיר: זה חייב להישאר בתוכנית.',
                                   'This cannot be removed: it has to stay in the plan.',
                                   'لا يمكن إزالة هذا: يجب أن يبقى في الخطة.'),
    'unknown_capability': ('לא מצאנו את זה בתוכנית.', 'We could not find this in the plan.', 'لم نجد هذا في الخطة.'),
    'plan_refresh_failed': ('לא הצלחנו לחשב את התוכנית מחדש. רעננו את המסך ונסו שוב.',
                            'We could not recalculate the plan. Refresh the screen and try again.',
                            'تعذّر إعادة حساب الخطة. حدّثوا الشاشة وحاولوا مرة أخرى.'),
}


def message(code: str, lang: str = 'en') -> str:
    row = MESSAGES.get(code)
    if row is None:
        raise DismissalError('unknown_message', f'no words for {code}')
    return row[{'he': 0, 'en': 1, 'ar': 2}.get(lang, 1)]


def unclassified(registry_keys) -> list[str]:
    """Registry keys with no decision here (a test fails on any), and decisions for keys the registry does not have."""
    keys = set(registry_keys)
    return sorted((keys - set(DECISIONS)) | (set(DECISIONS) - keys))


def is_dismissible(key: str) -> bool:
    """True only for a key decided dismissible. A key with no decision is an error, not False: nothing defaults."""
    if key not in DECISIONS:
        raise DismissalError('unknown_capability', f'unknown capability: {key}')
    return DECISIONS[key][0]


def require_dismissible(key: str) -> None:
    if not isinstance(key, str) or key not in DECISIONS:
        raise DismissalError('unknown_capability', f'unknown capability: {key!r}')
    if not DECISIONS[key][0]:
        raise DismissalError('capability_not_dismissible', f'{key} must stay in the plan ({DECISIONS[key][1]})',
                             reason=DECISIONS[key][1])


def dismissed_keys(brief) -> list[str]:
    """What the customer dismissed, in order. Keys no longer dismissible (the table changed) are not honoured."""
    raw = str((getattr(brief, 'hints', None) or {}).get('dismissed') or '')
    return [k for k in dict.fromkeys(raw.split(',')) if k in DECISIONS and DECISIONS[k][0]]


def with_dismissed(brief, keys):
    """A copy of the brief with exactly `keys` dismissed (the caller saves it as the next revision)."""
    from .discovery import Brief
    new = Brief.from_dict(json.loads(json.dumps(brief.to_dict())))
    keys = [k for k in dict.fromkeys(keys)]
    for k in keys:
        require_dismissible(k)
    if keys:
        new.hints['dismissed'] = ','.join(keys)
    else:
        new.hints.pop('dismissed', None)
    return new


def carry_over(new, old) -> None:
    """A request restarted from new text (discovery start) keeps what the customer dismissed."""
    keys = dismissed_keys(old) if old is not None else []
    if keys:
        new.hints['dismissed'] = ','.join(keys)


def read_from_prompt(full_prompt: str) -> list[dict]:
    """The approved decisions of the dismissal line of the LAST generated brief block only (never a sentence the customer
    typed), in the planner's decision shape (semantic_capabilities.overrides)."""
    import re
    from .discovery import BRIEF_MARKER
    markers = list(re.finditer(r'(?m)^' + re.escape(BRIEF_MARKER) + r' \(binding; fingerprint [a-f0-9]{16}\) ---$',
                               full_prompt or ''))
    if not markers:
        return []
    lines = [s for s in full_prompt[markers[-1].end():].splitlines() if s.startswith(DISMISSED_PREFIX)]
    if len(lines) != 1:
        return []
    try:
        keys = json.loads(lines[0][len(DISMISSED_PREFIX):])
    except ValueError:
        return []
    return [{'key': k, 'decision': 'not_required', 'customer': True, 'dismissed': True}
            for k in keys if isinstance(k, str) and k in DECISIONS and DECISIONS[k][0]] if isinstance(keys, list) else []


def prompt_line(brief) -> str | None:
    keys = dismissed_keys(brief)
    return DISMISSED_PREFIX + json.dumps(sorted(keys)) if keys else None


def dependents_in(registry, plan_keys, key: str) -> list[str]:
    """The other capabilities of the plan that need `key` (its removal alone cannot take it out of the plan)."""
    return [k for k in plan_keys if k != key and key in registry.get(k).dependency_keys]


def row_flags(registry, rows: list[Mapping], dismissed: list[str]) -> None:
    """Marks, in place, which rows of the plan the customer may remove: asked for directly (not pulled in as a dependency),
    dismissible, and not needed by another capability that stays."""
    keys = [r['key'] for r in rows]
    for r in rows:
        r['can_dismiss'] = bool(
            DECISIONS.get(r['key'], (False, ''))[0]
            and not str(r.get('purpose') or '').startswith(DEPENDENCY_PURPOSE)
            and not dependents_in(registry, keys, r['key']))
