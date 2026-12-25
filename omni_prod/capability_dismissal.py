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

# 2026-12-24: the same trap one level down. "תזמון מכות" in a fighting game ordered scheduled jobs -- an INFRASTRUCTURE kind, no capability of
# the registry -- and the customer had no way to remove it. Every infrastructure kind is decided here too, exactly once. Only scheduled work
# may go: only the request's own words ask for it (product_architect._infer_infrastructure), no integration and no capability does. Storage,
# sign-in, files and sending stay, for the reasons the matching integrations stay above.
INFRASTRUCTURE: dict[str, tuple[bool, str]] = {
    'database': (_P, 'data'), 'auth_session': (_P, 'identity'), 'object_storage': (_P, 'data'),
    'scheduled_http': (_D, 'words_only'), 'outbound': (_P, 'outbound'),
}

# The owner, 2026-12-24: "אם יש לו בעיה בבנייה שאנחנו עדיין לא בונים אותה ואנחנו רושמים לו לבנות בלי, הוא מבטל בלי אותה הבעיה".
# What must stay while it WORKS may still go while it BLOCKS ("we do not build this yet"): the customer chooses between a product without
# it and no product. This is the ONE table of that rule; the owner's answer about a row is one line here. What is in neither table
# (the build steps, the product itself, the delivery of the site, the agent's core) is not a feature and nothing releases it.
WHEN_BLOCKING = {
    'integration.payment': 'online payment', 'ecosystem.marketplace': 'a marketplace', 'ecosystem.revenue_share': 'revenue share',
    'integration.email': 'sending mail', 'integration.sms': 'sending SMS', 'integration.messaging': 'sending messages',
    'integration.storage': 'file storage', 'integration.database': 'a database', 'integration.oauth': 'sign-in with another service',
    'publish.android': 'the Android store', 'publish.ios': 'the App Store', 'publish.asset': 'publishing an asset',
    'database': 'a database', 'auth_session': 'sign-in', 'object_storage': 'file storage', 'outbound': 'sending out',
}
# A second form of the product, beside the one that is built: an app for the phone or the desktop next to a website. While it blocks and the
# product's own target works, it may go like any feature (the owner's own brief said "מותאם למובייל" about a website, the plan added an
# Android app we do not build, and nothing could take it out). Alone in the plan it IS the product, and stays; today every real plan
# has the web target beside it (unified_engine), so on a real plan the release leaves the website, and the chat says so.
SECOND_TARGET = {
    'target.android.source': 'an Android app', 'target.android.build': 'an Android install file',
    'target.ios.source': 'an iPhone app', 'target.ios.build': 'an iPhone install file', 'target.desktop.source': 'a desktop program',
}
NOT_A_FEATURE = {
    'floor': 'a build step: without it nothing is built',
    'product': 'the product itself: without it this is another product',
    'publish': 'the delivery of what is built: without it the customer receives nothing',
    'agent_core': 'the agent itself, where the product is an agent',
}


# The kinds every product has inside itself. Releasing one while its managed version blocks does not remove it: the product is built with
# its own built-in version (product_architect._infer_infrastructure). The chat and the build prompt say exactly that, never "not built":
# the prompt told the builder "do not build sign-in" for a site that keeps customers' details (review of #979, blocker 2).
BUILT_IN = ('database', 'auth_session')


def releasable(key, blocking=()) -> bool:
    """May this key leave the plan now: decided dismissible, or it blocks the build right now and is a feature (WHEN_BLOCKING)."""
    if dismissible(key):
        return True
    if key not in blocking:
        return False
    if key in WHEN_BLOCKING:
        return True
    # a second target: only where the plan is known and another target, the product's own, is in it and works (a plain list knows no plan)
    return key in SECOND_TARGET and any(isinstance(k, str) and k.startswith('target.') and k not in SECOND_TARGET and k not in blocking
                                        for k in getattr(blocking, 'plan', ()))


def recorded(key) -> bool:
    """A key the record may hold: it was releasable when the customer released it (a later plan does not bring it back)."""
    return dismissible(key) or key in WHEN_BLOCKING or key in SECOND_TARGET


class Blocking(list):
    """What blocks a plan now, with the keys of that plan (`plan`): the rule of a second target needs to know what else is built."""

    def __init__(self, keys=(), plan=()):
        super().__init__(keys)
        self.plan = tuple(plan)


def not_releasable() -> dict[str, str]:
    """key -> reason, for every capability and infrastructure kind that no sentence and no button ever releases."""
    return {k: NOT_A_FEATURE.get(r, r) for k, (ok, r) in {**DECISIONS, **INFRASTRUCTURE}.items()
            if not ok and k not in WHEN_BLOCKING and k not in SECOND_TARGET}


# The blockers that say "we do not build this yet" about a part of the product. Every other blocker (the customer's credit, our own
# configuration, an approval that is missing) is about no feature, and removing a feature does not answer it.
def blocking(preview) -> Blocking:
    """The capability keys and infrastructure kinds that block this plan now because we do not build them yet."""
    blockers = (preview or {}).get('blockers') or []
    keys = [k for b in blockers if b.get('code') in ('cost_quote_unknown', 'capability_not_feasible') for k in b.get('capability_keys') or []]
    codes = [str(b.get('code') or '') for b in blockers]
    kinds = [i['kind'] for i in (preview or {}).get('infrastructure') or [] if i.get('kind') and i.get('required')]
    keys += [k for k in kinds if any(c.startswith(f'infrastructure_{k}_') for c in codes)]
    plan = [c.get('key') for c in (preview or {}).get('capabilities') or [] if isinstance(c, dict)] + kinds
    return Blocking(dict.fromkeys(k for k in keys if isinstance(k, str)), plan=[k for k in plan if isinstance(k, str)])


DEPENDENCY_PURPOSE = 'dependency required by capability DAG'


def decision(key) -> tuple[bool, str] | None:
    """(dismissible, reason) of a capability or an infrastructure kind; None for a key nobody decided."""
    return (DECISIONS.get(key) or INFRASTRUCTURE.get(key)) if isinstance(key, str) else None


def dismissible(key) -> bool:
    """True only for a key decided dismissible, capability or infrastructure kind; an unknown key is False here (is_dismissible raises)."""
    return bool((decision(key) or (False, ''))[0])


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


def unclassified_infrastructure(kinds) -> list[str]:
    """The same for the infrastructure kinds (infrastructure_registry.INFRASTRUCTURE_KINDS): each exactly once, none left to a default."""
    kinds = set(kinds)
    return sorted((kinds - set(INFRASTRUCTURE)) | (set(INFRASTRUCTURE) - kinds) | (set(INFRASTRUCTURE) & set(DECISIONS)))


def is_dismissible(key: str) -> bool:
    """True only for a key decided dismissible. A key with no decision is an error, not False: nothing defaults."""
    if decision(key) is None:
        raise DismissalError('unknown_capability', f'unknown capability: {key}')
    return decision(key)[0]


def require_dismissible(key: str, blocking=()) -> None:
    decided = decision(key)
    if decided is None:
        raise DismissalError('unknown_capability', f'unknown capability: {key!r}')
    if not decided[0] and not releasable(key, blocking):
        raise DismissalError('capability_not_dismissible', f'{key} must stay in the plan ({decided[1]})', reason=decided[1])


def dismissed_keys(brief) -> list[str]:
    """What the customer dismissed, in order. Keys no longer dismissible (the table changed) are not honoured."""
    raw = str((getattr(brief, 'hints', None) or {}).get('dismissed') or '')
    return [k for k in dict.fromkeys(raw.split(',')) if recorded(k)]


def with_dismissed(brief, keys, blocking=()):
    """A copy of the brief with exactly `keys` dismissed (the caller saves it as the next revision). A key that must stay while it works
    is accepted only while it blocks (`blocking`), or when the record already holds it."""
    from .discovery import Brief
    new = Brief.from_dict(json.loads(json.dumps(brief.to_dict())))
    keys = [k for k in dict.fromkeys(keys)]
    had = set(dismissed_keys(brief))
    for k in keys:
        require_dismissible(k, blocking if k in blocking else Blocking([k] if k in had else [], plan=getattr(blocking, 'plan', ())))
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


def _line_keys(full_prompt: str) -> list[str]:
    """The keys of the dismissal line of the LAST generated brief block only (never a sentence the customer typed)."""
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
    return [k for k in keys if recorded(k)] if isinstance(keys, list) else []


def read_from_prompt(full_prompt: str) -> list[dict]:
    """The approved decisions of that line, in the planner's decision shape (semantic_capabilities.overrides): capabilities only."""
    return [{'key': k, 'decision': 'not_required', 'customer': True, 'dismissed': True} for k in _line_keys(full_prompt) if k in DECISIONS]


def infrastructure_from_prompt(full_prompt: str) -> list[str]:
    """The infrastructure kinds of that line: what the customer removed, read by product_architect._infer_infrastructure."""
    return [k for k in _line_keys(full_prompt) if k in INFRASTRUCTURE]


def prompt_line(brief) -> str | None:
    keys = dismissed_keys(brief)
    return DISMISSED_PREFIX + json.dumps(sorted(keys)) if keys else None


def dependents_in(registry, plan_keys, key: str) -> list[str]:
    """The other capabilities of the plan that need `key` (its removal alone cannot take it out of the plan). An infrastructure kind in
    `plan_keys` is no capability of the registry: it needs nothing and nothing here needs it."""
    return [k for k in plan_keys if k != key and registry.contains(k) and key in registry.get(k).dependency_keys]


def row_flags(registry, rows: list[Mapping], dismissed: list[str], blocking=()) -> None:
    """Marks, in place, which rows of the plan the customer may remove: asked for directly (not pulled in as a dependency),
    dismissible, and not needed by another capability that stays."""
    keys = [r['key'] for r in rows]
    for r in rows:
        # in the plan only because another capability needs it (the caller then replaces the planner's English sentence by the name)
        r['dependency'] = str(r.get('purpose') or '').startswith(DEPENDENCY_PURPOSE)
        r['can_dismiss'] = bool(
            releasable(r['key'], blocking)
            and not r['dependency']
            and not dependents_in(registry, keys, r['key']))
