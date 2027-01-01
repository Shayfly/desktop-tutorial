"""Per-stage model routing for the owner's measurement builds (the owner, 2026-11-30).

The owner approved one measurement: rebuild a site with a model chosen per stage, then compare quality and cost with the
same request built the normal way. This module is that choice and nothing else. It is OFF unless both hold:

  1. OMNI_STAGE_ROUTING=owner on the worker (off | owner; any other value raises, and there is no `all`), and
  2. the build belongs to the owner's account (pricing.owner_account, the same hard-coded id as the no-limit rule;
     deliberately not OMNI_FOUNDER_ACCOUNT_IDS, so an operator value can not widen it).

The plan is code, not configuration: a reviewed constant, read the same way by every branch (CLAUDE.md section 4).

  architecture  claude-fable-5-2   art direction; Opus is the fallback if it fails
  codegen       claude-opus-5-6    the site code, at effort CODEGEN_EFFORT; claude-opus-5-5 and then claude-fable-5-2 (both at
                                   effort low, as before) are the fallbacks (the owner, 2026-12-22)
  review        claude-opus-5-5    text QA review
                claude-sonnet-5-5  review with images; Gemini 3.8 Flash is the planned fallback
  repair        claude-sonnet-5-6  every call of the first repair ROUND (read, search, edit, submit), with
                                   claude-sonnet-5-5 as its fallback (the owner, 2026-12-22); claude-opus-5-5 from the
                                   second round on (a second round exists only because the first one did not make the
                                   checks pass). The build engine says which round it is in (begin_repair_round); a
                                   loop that does not say is counted by calls, one call being one round there

Rules the plan keeps:
  * A staged task is served ONLY by its named models. No silent default: a model that is missing from the worker's
    catalog, or has no key, raises when the plan is bound (before the first paid call), and a task whose named models all
    fail raises like any other failed call. The local primary and the configured fallbacks do not serve a staged task.
  * The catalog's quality floors are bypassed for the named models only, because Opus and Fable are enrolled with a
    placeholder quality (they are UNMEASURED). They stay below every task's mandatory floor, so without this plan nothing
    ever routes to them. The budget, the call limit, the circuit breaker and the vision filter still apply.
  * Opus writes the code and does the text review. The plan records the owner's waiver of reviewer independence
    in the evidence (`independence_waived`).
  * A thinking model spends its output allowance on thinking first; each stage therefore has an output floor
    (`max_tokens_floor`), capped by the model's own maximum, so the visible answer is not starved.
"""
from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from dataclasses import replace

from .model_gateway import ANTHROPIC_EFFORT_LEVELS

STAGE_ROUTING_MODES = ('off', 'owner')

FABLE = 'anthropic-claude-fable-5-2'
OPUS = 'anthropic-claude-opus-5-5'
SONNET = 'anthropic-claude-sonnet-5-5'
OPUS_5_6 = 'anthropic-claude-opus-5-6'
SONNET_5_6 = 'anthropic-claude-sonnet-5-6'
GEMINI_FLASH = 'gemini-3-8-flash'

# How hard the code writer thinks (the owner, 2026-12-22: from low to medium). THE one place to go back: 'low' here is the
# whole return. An answer that is all thinking is also retried once at low by itself (model_gateway.EXHAUSTED_RETRY_EFFORT).
CODEGEN_EFFORT = 'medium'
# Sonnet 5.5 repairs with its up-front thinking off (between_tools); on 5.6 thinking can not be turned off (a 400), so the
# lowest effort is the nearest to what the first repair did before.
FIRST_REPAIR_EFFORT = 'low'
# Who repairs from the second repair round on. THE one place to change it: OPUS_5_6 here is the whole move (the owner has not
# decided it, 2026-12-22); Opus 5.5 and Sonnet 5.5 then follow it as fallbacks. Opus 5.5 is sent no effort, which is its
# default medium; Opus 5.6 would be sent the same level by name.
LATER_REPAIR_MODEL = OPUS
LATER_REPAIR_EFFORT_5_6 = 'medium'


@dataclass(frozen=True)
class Stage:
    first: tuple[str, ...]                       # catalog endpoint names, in order, for the first `escalate_after` repair rounds (or calls)
    max_tokens_floor: int
    after: tuple[str, ...] = ()                  # the order from round (or call) `escalate_after` + 1 on (empty = same as first)
    escalate_after: int = 0
    image_models: tuple[str, ...] = ()           # when set, use this order for calls with images
    effort: str | None = None                    # output_config.effort for every model of the stage; None = not sent
    model_effort: tuple[tuple[str, str], ...] = ()   # (endpoint name, effort): this model's own level, instead of `effort`

    def __post_init__(self):
        if not self.first or self.max_tokens_floor < 1 or self.escalate_after < 0:
            raise ValueError('a stage names at least one model and a positive output floor')
        if self.effort is not None and self.effort not in ANTHROPIC_EFFORT_LEVELS:
            raise ValueError(f'effort must be one of {list(ANTHROPIC_EFFORT_LEVELS)}, not {self.effort!r}')
        if bool(self.after) != bool(self.escalate_after):
            raise ValueError('`after` and `escalate_after` are set together')
        for name, level in self.model_effort:
            if name not in self.all_models() or level not in ANTHROPIC_EFFORT_LEVELS:
                raise ValueError(f'model_effort names a model of the stage and one of {list(ANTHROPIC_EFFORT_LEVELS)}, '
                                 f'not {name!r}: {level!r}')

    def effort_of(self, model: str) -> str | None:
        return dict(self.model_effort).get(model, self.effort)

    def models(self, calls_before: int) -> tuple[str, ...]:
        return self.after if self.after and calls_before >= self.escalate_after else self.first

    def all_models(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(self.first + self.after + self.image_models))


def repair_stage(later: str) -> Stage:
    efforts = ((SONNET_5_6, FIRST_REPAIR_EFFORT),) + (((OPUS_5_6, LATER_REPAIR_EFFORT_5_6),) if later == OPUS_5_6 else ())
    return Stage(first=(SONNET_5_6, SONNET, OPUS), model_effort=efforts,
                 after=tuple(dict.fromkeys((later, OPUS, SONNET))), escalate_after=1, max_tokens_floor=8000)


def boost_first_repair(gateway) -> bool:
    """OMNI_SITE_DESIGN_SAFE_REPAIR=owner on a free page (the caller decides): the FIRST repair round goes to the later
    rounds' model, and a repair call with pictures goes to a model with vision evidence. Only this build's plan changes.
    False = no stage plan is bound: the normal routing stays."""
    plan = getattr(gateway, 'stage_plan', None)
    if plan is None:
        return False
    stage = plan.stages['repair']
    first = tuple(dict.fromkeys(stage.after[:1] + stage.first))
    gateway.stage_plan = replace(plan, stages={**plan.stages, 'repair': replace(
        stage, first=first, image_models=MEASUREMENT_PLAN['review'].image_models)})
    return True


MEASUREMENT_PLAN: dict[str, Stage] = {
    'architecture': Stage(first=(FABLE, OPUS), max_tokens_floor=16000),
    # effort 'low': bld_21b7922e (2026-12-13) ended codegen on Opus 5.5 and then Fable 5.2 with 128000 output tokens and no
    # text (stop_reason=max_tokens). Adaptive thinking can not be turned off on either model; effort is the only lever.
    # The stage's 'low' therefore stays for the two fallbacks; only the 5.6 code writer thinks at CODEGEN_EFFORT.
    'codegen': Stage(first=(OPUS_5_6, OPUS, FABLE), model_effort=((OPUS_5_6, CODEGEN_EFFORT),),
                     max_tokens_floor=32000, effort='low'),
    'review': Stage(first=(OPUS,), max_tokens_floor=8000, image_models=(SONNET, GEMINI_FLASH)),
    'repair': repair_stage(LATER_REPAIR_MODEL),
}


@dataclass(frozen=True)
class StagePlan:
    stages: dict
    name: str = 'owner_measurement_2026-11-30'

    def covers(self, task: str | None) -> bool:
        return (task or 'general') in self.stages

    def models_for(self, task: str, calls_before: int, *, has_images: bool = False) -> tuple[str, ...]:
        stage = self.stages[task]
        if has_images and stage.image_models:
            return stage.image_models
        return stage.models(calls_before)

    def effort_for(self, task: str, model: str) -> str | None:
        return self.stages[task].effort_of(model)

    def floor_for(self, task: str) -> int:
        return self.stages[task].max_tokens_floor

    def required_models(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(m for s in self.stages.values() for m in s.all_models()))

    def evidence(self) -> dict:
        return {'plan': self.name, 'independence_waived': True,
                'stages': {t: {'models': list(s.first), 'then': list(s.after), 'after_rounds': s.escalate_after,
                               'max_tokens_floor': s.max_tokens_floor,
                               **({'image_models': list(s.image_models)} if s.image_models else {}),
                               **({'effort': s.effort} if s.effort else {}),
                               **({'model_effort': dict(s.model_effort)} if s.model_effort else {})}
                           for t, s in self.stages.items()}}


def begin_repair_round(repairer, number: int | None = None) -> None:
    """Tell the repairer's gateway which repair round of the build starts now, so a plan escalates by rounds and not by the
    calls inside one. `number`: 1 = the first round; 0 = a pre-flight fix before any round, which takes the first round's
    model and uses up no round; None = one more than the last. A gateway without a plan is told too and changes nothing."""
    begin = getattr(getattr(repairer, 'gateway', None), 'begin_repair_round', None)
    if callable(begin):
        begin(number)


def stage_routing_mode() -> str:
    """The validated mode (off | owner) of OMNI_STAGE_ROUTING; any other value raises (never read as off or owner)."""
    mode = (os.getenv('OMNI_STAGE_ROUTING') or 'off').strip().lower()
    if mode not in STAGE_ROUTING_MODES:
        raise ValueError(f'OMNI_STAGE_ROUTING must be one of {list(STAGE_ROUTING_MODES)}, not {mode!r}')
    return mode


def quote_nightly_selftest(components) -> bool:
    """True when the build's admission quote says the nightly self-test admitted it (`nightly_selftest: True`, written by
    investor_app._m5_build_economics_quote inside the self-test's container only, pricing.nightly_selftest_build). The
    worker is a separate process that never has OMNI_NIGHTLY_SELFTEST set, so it can only follow the quote (review of #645,
    B1: reading the environment here was a no-op on the worker). A missing quote or a non-boolean marker raises."""
    if not isinstance(components, Mapping):
        raise TypeError(f'stage_routing needs the build quote components, not {type(components).__name__}')
    value = components.get('nightly_selftest', False)
    if not isinstance(value, bool):
        raise ValueError(f'quote component nightly_selftest must be true or false, not {value!r}')
    return value


def request_is_selftest(request) -> bool:
    """True only on the self-test's own explicit marker, `nightly_selftest: True`, which the admission writes inside the
    self-test's container and nowhere else. A request with no quote, or one that cannot be read, is an ORDINARY request:
    what decides its art must not change because something is missing."""
    quote = (request or {}).get('economics_quote')
    components = quote.get('components') if isinstance(quote, Mapping) else None
    return isinstance(components, Mapping) and components.get('nightly_selftest') is True


def plan_for(account_id, components) -> StagePlan | None:
    """The plan this account's builds follow, or None (the normal routing). Raises on an unknown flag value."""
    # `components` is the build's admission quote components (request['economics_quote']['components']); the flag, the
    # account AND the quote decide (a nightly self-test quote never takes the plan).
    if stage_routing_mode() != 'owner':
        return None
    if quote_nightly_selftest(components):   # the self-test measures the customer path inside a $2 cap: never the owner's plan
        return None
    from .pricing import owner_account
    return StagePlan(dict(MEASUREMENT_PLAN)) if owner_account(account_id) else None


def bind(gateway, account_id, components) -> dict | None:
    """Bind the plan to a build's gateway when the flag and the account allow it. Returns the evidence, or None when the
    build routes normally. A gateway that cannot take the plan raises: the owner asked for a routed build, and getting a
    normal one without a word would void the measurement."""
    plan = plan_for(account_id, components)
    if plan is None:
        return None
    binder = getattr(gateway, 'bind_stage_routing', None)
    if not callable(binder):
        raise PermissionError('stage_routing_unenforceable: the gateway cannot take a stage plan')
    return {'binding': 'stage_routing', **binder(plan)}
