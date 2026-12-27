from __future__ import annotations
import json
import logging
import dataclasses
from dataclasses import dataclass
from decimal import Decimal
from typing import Callable, Any
import time

from .model_gateway import (ModelEndpoint, OpenAICompatibleGateway, ModelGatewayError, ModelHTTPError,
                            ModelStreamDeadline, ProviderQuotaUnavailable, quota_exhausted, provider_quota_depleted,
                            validate_effort)
from .model_policy import ModelUsePolicy, ModelUseState, authorize_model_call
from .provider_usage import ProviderUsageLedger
from .model_router import RoutingPolicy, estimated_cost
from .model_catalog import floored_output_tokens
from .intelligence.task_policy import SINGLE_REQUEST_TASKS
from .attempt_ledger import (AttemptLedgerUnavailable, AttemptRecord, AttemptRecorder, content_version, metered_cost,
                             new_call_id)
import os


@dataclass(frozen=True)
class ProviderRoute:
    endpoint: ModelEndpoint
    max_estimated_cost_usd: Decimal = Decimal('0')
    # T5: the quality an operator explicitly declares for a configured (non-catalog) route. None = unknown, and an
    # unknown route is never used for any task (every task has a mandatory floor >= 70).
    declared_quality: int | None = None

    def __post_init__(self):
        if self.max_estimated_cost_usd < 0:
            raise ValueError('max_estimated_cost_usd cannot be negative')
        if self.declared_quality is not None and not (isinstance(self.declared_quality, int)
                                                      and 0 <= self.declared_quality <= 100):
            raise ValueError('declared_quality must be an integer 0..100')


@dataclass(frozen=True)
class RouteEvent:
    provider: str
    external: bool
    ok: bool
    elapsed_ms: int
    error: str = ''
    request_id: str | None = None
    # Routing-decision evidence (strings so build evidence stays JSON-safe).
    model: str = ''
    call: str = ''
    max_estimated_cost_usd: str = ''
    reason: str = ''
    call_id: str = ''      # the logical call this event belongs to (same id as its AttemptRecords)


def _effort_note(endpoint) -> str:
    """What was sent as output_config.effort, in the attempt's own selection_reason (no new column): the evidence the next
    build needs to show whether the effort changed what the model spent. Empty when no effort was sent."""
    return f'; effort={endpoint.effort}' if getattr(endpoint, 'effort', None) else ''


class _ContinuationLedger:
    """Authorizes and records ONE continuation request of a cut answer, as its own attempt (owner order 2026-11-29: no
    output limit stops an agent, and every cost is measured). It is the same bookkeeping as RoutedModelGateway._attempt:
    the dollar budget and the call limit are asked first (a refusal ends the continuation loop; no cap is raised), the
    attempt is written ahead and flushed, and the usage the provider reports prices it (catalog price x tokens)."""

    def __init__(self, router, gateway, route, method, kwargs, reason, *, task, option, rank, candidate_set, call_id):
        self.router, self.gateway, self.route = router, gateway, route
        self.method, self.kwargs, self.reason = method, kwargs, reason
        self.task, self.option, self.rank, self.candidate_set, self.call_id = task, option, rank, candidate_set, call_id

    def _estimate(self, system, user, so_far, max_tokens, images) -> Decimal:
        from .output_continuation import CONTINUE_USER
        if self.option is None:                       # a configured route has no catalog price: its own worst case
            return self.route.max_estimated_cost_usd
        size = sum(len((t or '').encode('utf-8')) for t in (system, user, so_far, CONTINUE_USER))
        return estimated_cost(self.option, input_tokens=size + 64 + 3000 * len(images or ()),
                              output_tokens=int(max_tokens))

    def begin(self, n, *, system, user, so_far, max_tokens, images, effort=None):
        from .model_policy import ModelPolicyViolation
        from .output_continuation import ContinuationRefused
        router, route = self.router, self.route
        if router.before_call is not None:
            try:
                router.before_call(self.task)        # the build's stop button reaches a continuation too
            except Exception as stop:
                # Review of #639 (F1): a stop or deadline here (BuildCancelled / BuildDeadline) was wrapped by _attempt
                # into ModelGatewayError and the route loop escalated to the next model -- a fresh paid call after the
                # owner pressed stop. The hook's own exception is marked so _attempt and _route re-raise it unchanged.
                router._stop_signal = stop
                raise
        estimate = self._estimate(system, user, so_far, max_tokens, images)
        paid = ProviderRoute(route.endpoint, estimate)
        try:
            authorize_model_call(endpoint=route.endpoint, policy=router._call_policy(), state=router.state,
                                 estimated_cost_usd=estimate, continuation=True)
        except ModelPolicyViolation as refusal:
            raise ContinuationRefused(str(refusal)) from refusal
        record = AttemptRecord(
            task_type=self.task or 'general', attempt_seq=router.recorder.next_seq(), kind='provider_call',
            outcome='unknown', provider=route.endpoint.name, model=route.endpoint.model,
            policy_version=router.policy_version, routing_policy_version=router.routing_policy_version,
            prompt_version=content_version('prompt', system),
            price_catalog_version=router.price_catalog_version if self.option is not None else None,
            selection_reason=f'{self.reason}; continuation #{n} of an answer cut at the output limit'
                             + (f'; effort={effort} (retry of an answer that was all thinking)' if effort
                                else _effort_note(route.endpoint)),
            selected_candidate=route.endpoint.name, candidate_set=self.candidate_set, fallback_rank=self.rank,
            authorized_cost_usd=estimate, call_id=self.call_id)
        router.recorder.add(record)
        if router.on_attempt_start is not None:
            try:
                router.on_attempt_start()
            except Exception as exc:
                if route.endpoint.external:
                    router.state.external_calls -= 1
                    router.state.continuation_calls -= 1
                    router.state.external_spend_usd -= estimate
                record.outcome = 'error'
                record.metered_cost_usd = Decimal('0')
                record.failure_reason = 'attempt ledger unavailable before a continuation request'
                raise ContinuationRefused(record.failure_reason) from exc    # no paid call without its evidence
        return record, paid, max_tokens

    def end(self, ticket, usage, reason, elapsed_s, exc) -> None:
        router, gateway = self.router, self.gateway
        record, paid, max_tokens = ticket
        elapsed = int(elapsed_s * 1000)
        router.usage.record(usage)
        router._fill(record, gateway, usage, self.option, elapsed)
        router._settle(paid, record)
        maximum = next((int(m.max_output_tokens) for m in router.ranked
                        if getattr(getattr(m, 'endpoint', None), 'name', None) == paid.endpoint.name), None)
        router.attempt_output[record.attempt_seq] = {'finish_reason': reason, 'max_tokens_sent': max_tokens,
                                                     'model_maximum': maximum, 'continuations': 0}
        if exc is None:
            record.outcome = 'ok'
        else:
            if usage is None and isinstance(exc, ModelHTTPError) and not exc.served:   # served: kept (S-1)
                router._release_rejected(paid, record)
            record.outcome = 'error' if usage is not None else router._outcome_of(exc)
            if usage is None and router._served(exc):
                record.outcome = 'unknown'      # review of #645 (S-d): the same rule as a first request's failure
            record.failure_reason = f'{type(exc).__name__}: {exc}'[:500]
        router._record(RouteEvent(paid.endpoint.name, paid.endpoint.external, exc is None, elapsed,
                                  '' if exc is None else str(exc)[:300], request_id=getattr(usage, 'request_id', None),
                                  call_id=self.call_id, **router._decision(paid, self.method, record.selection_reason)))


def _exact_output_tokens(requested: int, model) -> int:
    """The output allowance of a call that states its own cap (`exact_cap`): what it asked, raised to the model's own catalogue
    floor and never above the model's maximum (floored_output_tokens, the one rule). No stage floor, no widening."""
    return floored_output_tokens(requested, getattr(model, 'min_output_tokens', 0), model.max_output_tokens)


class RoutedModelGateway:
    """OpenAI-compatible model gateway: local primary and/or priced catalog routes.

    External routes are never used unless ModelUsePolicy explicitly permits them
    and the conservative per-call cost cap fits the build budget. Every call is
    recorded as an AttemptRecord (task, candidates, selection reason, versions,
    authorized / metered / provider-reported cost).
    """

    accepts_task_tag = True
    accepts_cache_breaks = True          # complete_json(cache_breaks=...): see model_gateway.cache_blocks
    # complete/complete_json take `call_id`: every attempt and route event of that call carries it, so a caller can
    # price ONE call from a ledger that keeps the whole run (reservation_worker.meter; owner 2026-11-18).
    accepts_call_id = True

    def __init__(
        self,
        *,
        primary: ProviderRoute | None = None,
        fallback: tuple[ProviderRoute, ...] = (),
        ranked: tuple = (),
        routing_policy: RoutingPolicy | None = None,
        policy: ModelUsePolicy | None = None,
        state: ModelUseState | None = None,
        gateway_factory: Callable[[ModelEndpoint], Any] = OpenAICompatibleGateway,
        on_event: Callable[[RouteEvent], None] | None = None,
        recorder: AttemptRecorder | None = None,
        transient_retries: int | None = None,
        sleep: Callable[[float], None] = time.sleep,
        health=None,
    ):
        if primary is not None and primary.endpoint.external:
            raise ValueError('primary route must be local/self-hosted')
        # ranked: CatalogModel entries (omni_prod.model_catalog). Only configured
        # entries are routable; order is chosen per call by price and quality.
        self.cost_class = None
        self.ranked = tuple(m for m in ranked if getattr(m, 'endpoint', None) is not None)
        # Entries that only the owner's per-stage plan may call (catalog `stage_only`, omni_prod.stage_routing): never ranked,
        # never chosen by the normal routing, found only by the plan. Same commercial filter as the ranked ones.
        self.stage_models: dict = {}
        for m in ranked:
            if getattr(m, 'stage_endpoint', None) is not None:
                derived = dataclasses.replace(m, endpoint=m.stage_endpoint, stage_endpoint=None,
                                              option=dataclasses.replace(m.option, enabled=True))
                self.stage_models[m.stage_endpoint.name] = derived
        # Diagnostics only (rehearsal per provider): restrict routing to the
        # named catalog entries. Unset in the worker's normal environment.
        only = {n.strip() for n in os.getenv('OMNI_MODEL_ONLY', '').split(',') if n.strip()}
        if only:
            self.ranked = tuple(m for m in self.ranked if m.endpoint.name in only)
        # Autonomous completion §19: DEV_ONLY / BLOCKED models never take work.
        from .agent_os.providers import filter_routable
        self.ranked = filter_routable(self.ranked)
        self.stage_models = {n: m for n, m in self.stage_models.items() if filter_routable((m,))}
        # The owner, 2026-12-07: the architecture stage is led by a strong model for every customer (task_policy.ARCHITECT_LEAD_*).
        # Only the lead is resolved here (a bad OMNI_ARCHITECT_MODEL raises before the first paid call); a worker without the
        # model (no key, not in the catalog, not routable, OMNI_MODEL_ONLY naming others) has no lead and routes as before.
        from .intelligence.task_policy import ARCHITECT_LEAD_MODEL, architect_mode, hard_codegen_mode
        self.strong_lead = None
        self.build_difficulty = None      # bind_difficulty: the plan's complexity of this build (a `complex` one: Opus writes the code)
        modes = (architect_mode(), hard_codegen_mode())       # both validated here: a bad value raises before any paid call
        if 'strong' in modes and (not only or ARCHITECT_LEAD_MODEL in only):
            known = {**{m.endpoint.name: m for m in self.ranked}, **self.stage_models}
            if ARCHITECT_LEAD_MODEL in known and known[ARCHITECT_LEAD_MODEL].option.enabled:
                self.strong_lead = ARCHITECT_LEAD_MODEL
        # E04, docs/design/quality-routing.md (OMNI_QUALITY_ROUTING, off by default; a bad value raises here): a repair round goes first
        # to a model stronger than the ones whose work the last check refused. The strong model is the last step of that ladder.
        from .intelligence.task_policy import quality_routing_mode
        self.quality_routing = quality_routing_mode() == 'on'
        self._writers: set[str] = set()              # who wrote the work the next check will judge
        self._refused_writers: set[str] = set()      # who wrote the work that sent the build into this repair round
        self._quality_round: int | None = None
        self._set_aside = self._held = Decimal('0')  # the usual repair's money (_leave_a_usual_repair); held while the strong model is asked
        if self.quality_routing and self.strong_lead is None and (not only or ARCHITECT_LEAD_MODEL in only):
            known = {**{m.endpoint.name: m for m in self.ranked}, **self.stage_models}
            if ARCHITECT_LEAD_MODEL in known and known[ARCHITECT_LEAD_MODEL].option.enabled:
                self.strong_lead = ARCHITECT_LEAD_MODEL
        self.routing_policy = routing_policy or RoutingPolicy()
        if primary is None and not self.ranked and not fallback:
            raise ValueError('no model route is configured')
        self.primary = primary
        self.fallback = fallback
        self.policy = policy or ModelUsePolicy()
        self.state = state or ModelUseState()
        self.gateway_factory = gateway_factory
        self.on_event = on_event
        # Bounded retries of the SAME route on provider overload (HTTP 429/5xx)
        # before escalating to the next route: each retry is a separate,
        # recorded and budget-checked attempt.
        self.transient_retries = (int(os.getenv('OMNI_MODEL_TRANSIENT_RETRIES', '2'))
                                  if transient_retries is None else int(transient_retries))
        if self.transient_retries < 0:
            raise ValueError('transient_retries cannot be negative')
        self.retry_delays = (2.0, 6.0, 12.0)
        self.max_retry_delay = 20.0
        self.sleep = sleep
        self.events: list[RouteEvent] = []
        # Routes that answered "quota spent" / "key rejected": skipped for the
        # rest of this gateway's life (one build or modification).
        self.unavailable: dict[str, str] = {}
        self.depleted_routes: set[str] = set()  # Named, provider-confirmed quota/credit failures.
        # Wave A: durable provider health (intelligence.health). Without a
        # store it is per-gateway memory, i.e. the previous behaviour.
        from .intelligence.health import HealthBook
        self.health = health if health is not None else HealthBook()
        # Which catalog routes served which task in this build, so the QA
        # reviewer can prefer a model other than the one that wrote the code.
        self.models_by_task: dict[str, set[str]] = {}
        # The owner's per-stage plan (omni_prod.stage_routing), None = the normal routing. `stage_calls` counts the calls
        # of each staged task, so a plan can escalate a task after its first call; repair escalates after its first ROUND (`repair_round`).
        self.stage_plan = None
        self.stage_calls: dict[str, int] = {}
        self.repair_round: int | None = None      # as the engine says it (stage_routing.begin_repair_round); None = not said
        # T3: every rejected JSON answer, raw and diagnosed (bounded: the last 10, each up to 200k characters).
        self.rejected_json: list[dict] = []
        self.rejected_json_manifest: list[dict] = []   # every rejection of the build (no raw text): the evidence row
        # M5 Task 8: provider-reported usage for every attempt that got a response.
        self.usage = ProviderUsageLedger()
        self.recorder = recorder or AttemptRecorder()
        # The owner, 2026-11-26 16:10 ("רק מדידה"): per attempt_seq, why the answer stopped (the provider's
        # finish_reason / stop_reason; 'length' or 'max_tokens' = stopped at max_tokens), the max_tokens actually sent
        # and that model's own maximum (the catalogue's max_output_tokens). Read by the content route.
        self.attempt_output: dict[int, dict] = {}
        catalog_public = [m.to_public_dict() for m in ranked if hasattr(m, 'to_public_dict')]
        self.price_catalog_version = content_version(catalog_public) if catalog_public else None
        p = self.policy
        self.policy_version = content_version('model-use', p.zero_cost_mode, p.allow_external_fallback,
                                              str(p.external_budget_usd), p.max_external_calls_per_build)
        rp = self.routing_policy
        self.routing_policy_version = (os.getenv('OMNI_ROUTING_POLICY_VERSION', '').strip() or
                                       content_version('routing', rp.minimum_quality, rp.maximum_latency_ms,
                                                       rp.prefer_cost, self.price_catalog_version,
                                                       None if primary is None else primary.endpoint.name,
                                                       [r.endpoint.name for r in fallback]))

    def restrict_to_cost_class(self, cost_class, *, unrestricted: bool = False) -> dict:
        """Bind the build class and restrict its catalog by the existing price ceiling.

        CEO 2026-11-08 (b): a model above the class ceiling may still serve the tasks
        pricing.m5_task_only_models names for the class (a strong model for repair and QA
        review on LIGHT/STANDARD). (a): `unrestricted` (a founder account) keeps the whole
        catalog. Either way the class's hard spend cap (bind_budget) is unchanged."""
        from .pricing import _as_cost_class, m5_model_allowed, m5_task_only_models
        self.cost_class = _as_cost_class(cost_class)
        catalog = self.ranked
        before = [m.endpoint.name for m in catalog]
        if unrestricted:
            self.task_only = {}
            return {'cost_class': self.cost_class.value, 'allowed_models': before, 'excluded_models': [],
                    'task_only_models': {}, 'unrestricted': True}
        task_only = m5_task_only_models(self.cost_class)
        # The owner, 2026-12-07: customer tiers do not matter for the architect: the strong lead's fallback, the station's Sonnet,
        # may serve the architecture task in every class but ZERO (which admits no external model). Only that task: Sonnet's other
        # tasks in a class stay what pricing.m5_task_only_models says.
        from .intelligence.task_policy import ARCHITECT_LEAD_TASK, ARCHITECT_STATION, architect_mode
        from .pricing import CostClass
        if architect_mode() == 'strong' and self.cost_class != CostClass.ZERO:
            task_only = {**task_only, ARCHITECT_STATION[0]: frozenset(task_only.get(ARCHITECT_STATION[0], frozenset())
                                                                      | {ARCHITECT_LEAD_TASK})}
        # The owner 2026-11-26: a model whose price is unknown is not left out by the class ceiling (it cannot be
        # compared); its calls are authorized at the stand-in worst case (model_catalog), so the class budget holds.
        self.ranked = tuple(m for m in catalog if m5_model_allowed(self.cost_class, m.option.output_per_million)
                            or m.endpoint.name in task_only or not getattr(m.option, 'price_known', True))
        self.task_only = {m.endpoint.name: task_only[m.endpoint.name] for m in self.ranked
                          if m.endpoint.name in task_only
                          and not m5_model_allowed(self.cost_class, m.option.output_per_million)}
        kept = [m.endpoint.name for m in self.ranked if m.endpoint.name not in self.task_only]
        return {'cost_class': self.cost_class.value, 'allowed_models': kept,
                'excluded_models': [n for n in before if n not in kept and n not in self.task_only],
                'task_only_models': {k: sorted(v) for k, v in self.task_only.items()}}

    def bind_stage_routing(self, plan) -> dict:
        """Route the plan's tasks only to the plan's models (omni_prod.stage_routing). Every model the plan names must be
        in this gateway's catalog with a key, or this raises now, before the first paid call: no half-routed build."""
        have = {**{m.endpoint.name: m for m in self.ranked}, **self.stage_models}
        missing = [n for n in plan.required_models() if n not in have or not have[n].option.enabled]
        if missing:
            raise ModelGatewayError('stage routing needs these catalog models enabled with a key on the worker: '
                                    + ', '.join(missing))
        for task, stage in plan.stages.items():
            for name in stage.all_models():      # a model that takes no effort raises now, not in the middle of the build
                effort = stage.effort_of(name)
                if effort is not None:
                    ep = have[name].endpoint
                    validate_effort(effort, api_style=ep.api_style, model=ep.model)
        self.stage_plan = plan
        self.stage_calls = {}
        self.repair_round = None
        return plan.evidence()

    def begin_repair_round(self, number: int | None = None) -> None:
        if number is None:
            number = (self.stage_calls.get('repair', 0) if self.repair_round is None else self.repair_round) + 1
        if type(number) is not int or number < 0:
            raise ValueError(f'a repair round is a whole number from 0, not {number!r}')
        self.repair_round = number
        if self.quality_routing and number != self._quality_round:
            # The decision holds for the whole round: its pre-flight fixes (the same number) judge nobody. Round 0 is a pre-flight
            # before the first check: nothing was refused yet, and the writers keep adding up.
            self._quality_round = number
            if number:
                self._refused_writers, self._writers = self._writers, set()

    def _note_writer(self, name: str, task: str) -> None:
        """An accepted answer of a writing task. An answer the caller rejected wrote nothing; a model the catalog does not measure
        stays unknown."""
        if self.quality_routing and task in ('codegen', 'repair') and self._strength(name):
            self._writers.add(name)

    def _quality_escalates(self, task: str) -> bool:
        """Whether this call repairs work that a check or the reviewer refused, with OMNI_QUALITY_ROUTING on. A build whose writer
        is unknown (a new worker continues it) escalates from round 2: round 1 of an unknown writer routes as before. The owner's
        stage plan comes first (ranked_routes answers with it before this is asked), and a caller that never names its round (a change to a finished product) is not touched."""
        return (self.quality_routing and task == 'repair' and bool(self._quality_round)
                and (bool(self._refused_writers) or self._quality_round > 1))

    def _strength(self, name: str) -> int:
        """The ladder of quality routing: the catalog's measured quality (0-100), with the strong model above all of them (its catalog
        quality is a placeholder: it is approved for the hardest work, not measured)."""
        if name == self.strong_lead:
            return 101
        return next((m.option.quality for m in self.ranked if m.endpoint.name == name), 0)

    def _stronger_first(self, routes: list[tuple]) -> list[tuple]:
        """The measured models stronger than every refused writer, in the order they already had, then the strong model, then the
        rest as the fallback. `routes` starts with the strong model: when nothing measured is stronger, it stays first."""
        refused = max(map(self._strength, self._refused_writers), default=100)
        above = {r[0].endpoint.name for r in routes if refused < self._strength(r[0].endpoint.name) <= 100}
        return ([r for r in routes if r[0].endpoint.name in above] + [r for r in routes if r[0].endpoint.name not in above])

    def _leave_a_usual_repair(self, routes: list[tuple], kwargs: dict) -> list[tuple]:
        """The strong model (first in `routes`) may use only what is left after the usual model's own repair is set aside: a call that
        times out keeps its whole reservation, and it must not cost the build the repair it would have had without this flag. Its answer
        is cut to fit, to MIN_FITTED_OUTPUT at least; when that does not fit either, it is dropped."""
        (route, call, option), usual = routes[0], routes[1:]
        if not usual:
            return routes
        asked = int(kwargs.get('max_tokens', 4096))
        sent = len(f"{kwargs.get('system', '')}{kwargs.get('user', '')}".encode('utf-8')) + 64 + 3000 * len(kwargs.get('images') or ())
        self._set_aside = estimated_cost(usual[0][2], input_tokens=sent, output_tokens=asked)
        room = self._call_policy().external_budget_usd - self.state.external_spend_usd - self._set_aside
        if route.max_estimated_cost_usd <= room:
            return routes
        price = Decimal(str(option.output_per_million)) / Decimal(1_000_000)
        fits = int((room - estimated_cost(option, input_tokens=sent, output_tokens=0)) / price * Decimal('0.98'))
        if fits < max(min(asked, self.MIN_FITTED_OUTPUT['repair']), self._model_floor(route)):
            return usual
        return [(ProviderRoute(route.endpoint, estimated_cost(option, input_tokens=sent, output_tokens=fits)),
                 {**call, 'max_tokens': fits}, option)] + usual

    def _quality_reason(self, route: ProviderRoute, task: str) -> str | None:
        """What the attempt record says when quality routing chose its first route; None when no stronger model was there to choose."""
        name, refused = route.endpoint.name, self._refused_writers
        if name != self.strong_lead and self._strength(name) <= max(map(self._strength, refused), default=100):
            return None
        return (f"quality routing: {task} round {self._quality_round}, the work of {', '.join(sorted(refused)) or 'an earlier worker'} "
                + ('was refused; the strongest approved model keeps it' if name in refused else 'was refused; a stronger approved model goes first'))

    def _stage_position(self, task: str) -> int:
        """How many rounds (repair, when the engine says its round) or calls of this task came before this one."""
        if task == 'repair' and self.repair_round is not None:
            return max(0, self.repair_round - 1)
        return self.stage_calls.get(task, 0)

    def _staged_routes(self, kwargs: dict, task: str) -> list[tuple]:
        """The plan's models for this call, in the plan's order, with the stage's output floor. The catalog quality floors
        do not apply to them (they are enrolled unmeasured); budget, call limit, health and the vision filter still do."""
        plan = self.stage_plan
        text = f"{kwargs.get('system', '')}{kwargs.get('user', '')}"
        input_tokens = len(text.encode('utf-8')) + 64 + 3000 * len(kwargs.get('images') or ())
        requested = max(int(kwargs.get('max_tokens', 4096)), plan.floor_for(task))
        # exact_cap (the website crew's stages, which state their own cap): the call keeps the cap it asked for -- no stage
        # floor, no widening to the model's maximum below. Only the model's own catalogue floor/maximum still clamp it.
        exact = bool(kwargs.get('exact_cap'))
        if exact:
            requested = int(kwargs.get('max_tokens', 4096))
        have = {**{m.endpoint.name: m for m in self.ranked}, **self.stage_models}
        out = []
        for name in plan.models_for(task, self._stage_position(task), has_images=bool(kwargs.get('images'))):
            model = have.get(name)
            if model is None or not model.option.enabled:
                raise ModelGatewayError(f'stage routing: {name} is not enabled in the catalog (task {task})')
            out_tokens = floored_output_tokens(requested, getattr(model, 'min_output_tokens', 0), model.max_output_tokens)
            if task in ('architecture', 'codegen'):
                maximum_cost = estimated_cost(model.option, input_tokens=input_tokens, output_tokens=model.max_output_tokens)
                remaining = self.policy.external_budget_usd - self.state.external_spend_usd
                if maximum_cost * 2 <= remaining:
                    out_tokens = model.max_output_tokens
            if exact:      # the call keeps the cap it stated (clamped to the model's own floor and maximum only)
                out_tokens = _exact_output_tokens(requested, model)
            cost = estimated_cost(model.option, input_tokens=input_tokens, output_tokens=out_tokens)
            effort = plan.effort_for(task, name)      # per model: a fallback keeps the level it had before
            endpoint = dataclasses.replace(model.endpoint, effort=effort) if effort else model.endpoint
            out.append((ProviderRoute(endpoint, cost), {**kwargs, 'max_tokens': out_tokens}, model.option))
        return out

    def _credit_alert(self, route_name: str, exc, call_id: str) -> None:
        """The owner is told when a route runs out of credit (omni_prod.credit_alert): a structured ERROR log line and a
        CREDIT_ALERT route event in the build's evidence. The route's circuit opens on the same answer, so the next call does not
        reach the route and does not say it again. Telling never changes the call's outcome."""
        try:
            from .credit_alert import on_exhausted
            alert = on_exhausted(route_name, str(exc), call_id=call_id or '')
            self._record(RouteEvent(route_name, True, False, 0, f'CREDIT_ALERT: {route_name} is out of credit'[:300],
                                    call_id=call_id or '', reason=f'credit_alert at {alert["at"]}'))
        except Exception:
            logging.getLogger(__name__).exception('credit alert for %s could not be recorded', route_name)

    def _staged(self, task: str) -> bool:
        return self.stage_plan is not None and self.stage_plan.covers(task)

    def bind_budget(self, ceiling_usd: Decimal) -> dict:
        """Set the whole-build external budget to what was reserved for this
        build at admission (CEO 2026-10-19: the build's class budget decides).

        The reservation is the durable, margin-checked authorization, so it is
        the effective budget in both directions:
        * worker env above it  -> lowered to the reservation (as before);
        * worker env below it  -> raised to the reservation, with a WARNING
          (WORKER_BUDGET_BELOW_CLASS) instead of silently starving the tier.
        Kill switches are unaffected: zero_cost_mode, allow_external_fallback
        and the per-build call limit still apply (model_policy.authorize_model_call)."""
        ceiling = Decimal(str(ceiling_usd))
        if ceiling < 0:
            raise ValueError('budget ceiling cannot be negative')
        before = self.policy.external_budget_usd
        effective = ceiling
        env_below = before < ceiling
        if env_below:
            import logging
            logging.getLogger(__name__).warning(
                'WORKER_BUDGET_BELOW_CLASS worker OMNI_EXTERNAL_BUDGET_USD=%s < reserved class budget=%s; '
                'using the reserved budget', before, ceiling)
        if effective != before:
            self.policy = dataclasses.replace(self.policy, external_budget_usd=effective)
            p = self.policy
            self.policy_version = content_version('model-use', p.zero_cost_mode, p.allow_external_fallback,
                                                  str(p.external_budget_usd), p.max_external_calls_per_build)
        return {'worker_env_budget_usd': str(before), 'reserved_llm_usd': str(ceiling),
                'effective_budget_usd': str(effective), 'worker_env_below_reservation': env_below,
                'policy_version': self.policy_version}

    def bind_call_limit(self, max_calls: int) -> dict:
        """The owner 2026-11-26: a founder build's call bound (pricing.FOUNDER_SAFETY_CALLS_PER_BUILD) replaces the
        worker's OMNI_EXTERNAL_CALLS_PER_BUILD for THIS gateway (one build or change request) only. The kill switches
        and the budget stay as they are; a bound below 1 is refused."""
        if isinstance(max_calls, bool) or not isinstance(max_calls, int) or max_calls < 1:
            raise ValueError('the per-build call limit must be an integer of at least 1')
        before = self.policy.max_external_calls_per_build
        if max_calls != before:
            self.policy = dataclasses.replace(self.policy, max_external_calls_per_build=max_calls)
            p = self.policy
            self.policy_version = content_version('model-use', p.zero_cost_mode, p.allow_external_fallback,
                                                  str(p.external_budget_usd), p.max_external_calls_per_build)
        return {'worker_env_calls_per_build': before, 'effective_calls_per_build': max_calls,
                'policy_version': self.policy_version}

    # A stage of the build with a money limit of its own (codegen_tools): what external_spend_usd may reach while its call
    # runs. Asked before EVERY request, a transient retry and a continuation included, each at its own worst case (its
    # prompt and its output cap). None: only the build's budget. It can lower that budget and never raise it.
    stage_ceiling_usd: Decimal | None = None

    def _call_policy(self) -> ModelUsePolicy:
        if self._held:      # E04: every request of the strong model's repair, its retries and continuations too, leaves this much
            ceiling = self.policy.external_budget_usd if self.stage_ceiling_usd is None else min(self.stage_ceiling_usd, self.policy.external_budget_usd)
            return dataclasses.replace(self.policy, external_budget_usd=max(Decimal('0'), ceiling - self._held))
        if self.stage_ceiling_usd is None or self.stage_ceiling_usd >= self.policy.external_budget_usd:
            return self.policy
        return dataclasses.replace(self.policy, external_budget_usd=max(Decimal('0'), self.stage_ceiling_usd))

    def _note_near_bounds(self, refused: dict | None = None) -> None:
        """One log line per bound when this run passes pricing.SAFETY_NEAR_FRACTION of its call limit or of its model
        budget (the owner 2026-11-26: the founder's safety bounds are logged when a build comes near them; every
        other build gets the same line about its own limits). The list is kept for the build evidence.

        The money value is the AUTHORIZED ledger (calls in flight at their worst case, finished calls at their metered
        cost), not measured spend -- the line and the evidence say so. `refused`: the call that was refused at the
        bound ({'bound', 'requested'}); a run that jumps from under 80% straight to a refusal is logged too."""
        from .pricing import SAFETY_NEAR_FRACTION
        seen = self.__dict__.setdefault('near_bounds', [])
        named = {item['bound'] for item in seen}
        for name, used, limit in (
                ('external_calls', Decimal(self.state.external_calls - self.state.continuation_calls), Decimal(self.policy.max_external_calls_per_build)),
                ('external_authorized_usd', Decimal(str(self.state.external_spend_usd)),
                 Decimal(str(self.policy.external_budget_usd)))):
            wanted = used + Decimal(str((refused or {}).get('requested') or 0)) \
                if refused and refused.get('bound') == name else used
            if name in named or limit <= 0 or wanted < limit * SAFETY_NEAR_FRACTION:
                continue
            item = {'bound': name, 'used': str(used), 'limit': str(limit),
                    'value': 'authorized ledger, not spend' if name == 'external_authorized_usd' else 'calls'}
            if refused and refused.get('bound') == name:
                item['refused_at_the_bound'] = str(wanted)
            seen.append(item)
            import logging
            logging.getLogger(__name__).warning('BOUND_NEAR %s %s of %s (%s%% of the bound%s)%s', name, used, limit,
                                                (wanted * 100 / limit).quantize(Decimal('1')),
                                                '; authorized, not spend' if name == 'external_authorized_usd' else '',
                                                f'; refused: would reach {wanted}' if 'refused_at_the_bound' in item
                                                else '')

    @property
    def last_usage(self):
        return self.usage.last

    def _record(self, event: RouteEvent) -> None:
        self.events.append(event)
        if self.on_event:
            self.on_event(event)

    def _past_build_stop(self, exc: BaseException) -> bool:
        """The failed attempt ended at the build's stop time (a stream bounded by it), or the build has no time left: a
        model contacted now could not answer before the build stops, so no other attempt is made."""
        if isinstance(exc, ModelStreamDeadline) and exc.build_stop:
            return True
        return self.time_left is not None and self.time_left() <= 0

    @staticmethod
    def _served(exc: BaseException) -> bool:
        """The failure came inside a response the provider had accepted (model_gateway marks `served`)."""
        seen = exc
        for _ in range(5):
            if seen is None:
                return False
            if getattr(seen, 'served', False) is True:
                return True
            seen = seen.__cause__ or seen.__context__
        return False

    @staticmethod
    def _outcome_of(exc: BaseException) -> str:
        """'unknown' when the request may have reached the provider without an answer."""
        seen = exc
        for _ in range(5):
            if seen is None:
                break
            if isinstance(seen, TimeoutError) or 'timed out' in str(seen).lower():
                return 'unknown'
            seen = seen.__cause__ or seen.__context__
        return 'error'

    def _attempt(self, route: ProviderRoute, method: str, kwargs: dict, reason: str = '', *,
                 task: str = 'general', option=None, rank: int | None = None, candidate_set=None,
                 accepted: bool = False,        # the caller uses the answer as it is, with no check of its own (E04, _note_writer)
                 call_id: str = ''):
        if not call_id:
            raise ValueError('an attempt without a call id cannot be priced per call')
        from .model_policy import ModelPolicyViolation as _Refused
        self._held = self._set_aside if route.endpoint.name == self.strong_lead else Decimal('0')
        try:
            authorize_model_call(
                endpoint=route.endpoint,
                policy=self._call_policy(),
                state=self.state,
                estimated_cost_usd=route.max_estimated_cost_usd,
            )
        except _Refused as refusal:       # money review S3: a jump straight from under 80% to the bound is said too
            text = str(refusal)
            if 'budget exceeded' in text or 'call limit' in text:
                self._note_near_bounds(refused={'bound': 'external_calls', 'requested': 1} if 'call limit' in text
                                       else {'bound': 'external_authorized_usd',
                                             'requested': route.max_estimated_cost_usd})
            raise
        if route.endpoint.external:
            self._note_near_bounds()
        started = time.monotonic()
        gateway = None
        record = AttemptRecord(
            task_type=task or 'general', attempt_seq=self.recorder.next_seq(), kind='provider_call',
            outcome='unknown', provider=route.endpoint.name, model=route.endpoint.model,
            policy_version=self.policy_version, routing_policy_version=self.routing_policy_version,
            prompt_version=content_version('prompt', kwargs.get('system', '')),
            price_catalog_version=self.price_catalog_version if option is not None else None,
            selection_reason=reason + _effort_note(route.endpoint), selected_candidate=route.endpoint.name,
            candidate_set=candidate_set,
            fallback_rank=rank, authorized_cost_usd=route.max_estimated_cost_usd, call_id=call_id)
        # Write-ahead: the attempt exists (outcome 'unknown', authorized worst
        # case) before the provider is contacted, and is flushed to the ledger.
        self.recorder.add(record)
        if self.on_attempt_start is not None:
            try:
                self.on_attempt_start()
            except Exception as exc:
                # No provider was contacted. Undo only this admission and stop
                # every fallback rather than spending without financial proof.
                if route.endpoint.external:
                    self.state.external_calls -= 1
                    self.state.external_spend_usd -= route.max_estimated_cost_usd
                record.outcome = 'error'
                record.metered_cost_usd = Decimal('0')
                record.failure_reason = 'attempt ledger unavailable before provider dispatch'
                raise AttemptLedgerUnavailable(record.failure_reason) from exc
        try:
            gateway = self.gateway_factory(route.endpoint)
            if self.time_left is not None and hasattr(gateway, 'build_time_left'):
                gateway.build_time_left = self.time_left
            if self.on_progress is not None and hasattr(gateway, 'on_stream_progress'):
                gateway.on_stream_progress = self.on_progress
            if 'cache_breaks' in kwargs and not getattr(gateway, 'accepts_cache_breaks', False):
                # a provider gateway without prompt-cache breakpoints sees no new keyword; the prompt is the same text
                kwargs = {k: v for k, v in kwargs.items() if k != 'cache_breaks'}
            if task in SINGLE_REQUEST_TASKS and hasattr(gateway, 'continuation_bound'):
                gateway.continuation_bound = 0       # one call is one request: a cut answer is returned cut, never continued (task_policy.SINGLE_REQUEST_TASKS)
            if hasattr(gateway, 'continuation_ledger'):
                # a cut answer is continued by the client; each continuation is authorized and written here
                gateway.continuation_ledger = _ContinuationLedger(
                    self, gateway, route, method, kwargs, reason, task=task, option=option, rank=rank,
                    candidate_set=candidate_set, call_id=call_id)
            value = getattr(gateway, method)(**kwargs)
        except Exception as exc:
            elapsed = int((time.monotonic() - started) * 1000)
            usage = getattr(gateway, 'last_usage', None) if gateway is not None else None
            self.usage.record(usage)
            self._fill(record, gateway, usage, option, elapsed)
            self._settle(route, record)
            self._note_output(record, route, gateway, kwargs)
            if usage is None and isinstance(exc, ModelHTTPError) and not exc.served:   # served: kept (S-1)
                self._release_rejected(route, record)
            record.outcome = 'error' if usage is not None else self._outcome_of(exc)
            if usage is None and self._served(exc):
                # Review of #645 (S1): a stream that fails after HTTP 200 may have been billed, and no usage reached us.
                # 'error' + metered NULL read as "nothing spent" to the reconciler's verdict and to
                # prior_worker_metered_cost; 'unknown' is what every reader holds, and charges at the authorized worst
                # case once stale.
                record.outcome = 'unknown'
            record.failure_reason = f'{type(exc).__name__}: {exc}'[:500]
            if hasattr(exc, 'raw') and hasattr(exc, 'diagnostic'):          # ModelJSONRejected: keep what was said
                import hashlib
                raw = exc.raw or ''
                entry = {'model': route.endpoint.name, 'provider_model': route.endpoint.model,
                         'attempt_seq': record.attempt_seq, 'task': task or 'general', 'diagnostic': dict(exc.diagnostic),
                         'raw_sha256': hashlib.sha256(raw.encode('utf-8', 'replace')).hexdigest(),
                         'raw_chars': len(raw), 'raw': raw[:200_000], 'raw_truncated': len(raw) > 200_000}
                # Matt on #105: memory is not evidence. A durable sink (the worker: object storage, per build) gets
                # the FULL raw answer at the moment it is rejected, so it survives the build crashing later.
                sink = getattr(self, 'rejected_json_sink', None)
                if sink is not None:
                    try:
                        entry['key'] = sink(entry, raw)
                    except Exception as sink_exc:            # recorded, never silent: the evidence is then NOT durable
                        entry['store_error'] = f'{type(sink_exc).__name__}: {sink_exc}'[:300]
                self.rejected_json = (self.rejected_json + [entry])[-10:]
                self.rejected_json_manifest.append({k: v for k, v in entry.items() if k != 'raw'})   # all, without raw
            self._record(RouteEvent(route.endpoint.name, route.endpoint.external, False, elapsed, str(exc)[:300],
                                    request_id=getattr(usage, 'request_id', None), call_id=call_id,
                                    **self._decision(route, method, reason)))
            if exc is self._stop_signal:
                raise                                 # a stop from before_call is not a model failure: never wrapped
            if isinstance(exc, ModelGatewayError):
                raise
            raise ModelGatewayError(f'{route.endpoint.name} failed: {exc}') from exc
        elapsed = int((time.monotonic() - started) * 1000)
        usage = getattr(gateway, 'last_usage', None)
        self.usage.record(usage)
        self._fill(record, gateway, usage, option, elapsed)
        self._settle(route, record)
        record.outcome = 'ok'
        self._note_output(record, route, gateway, kwargs)
        if route.endpoint.external:
            self.health.record_success(route.endpoint.name)
        self.models_by_task.setdefault(task or 'general', set()).add(route.endpoint.name)
        if accepted:
            self._note_writer(route.endpoint.name, task)
        self._record(RouteEvent(route.endpoint.name, route.endpoint.external, True, elapsed,
                                request_id=getattr(usage, 'request_id', None), call_id=call_id,
                                **self._decision(route, method, reason)))
        return value

    def _settle(self, route: ProviderRoute, record: AttemptRecord) -> None:
        """Lower this call's reservation to its metered cost.

        Rehearsal 2026-10-08: each call reserved its worst case (max_tokens
        output) and never gave the difference back, so a build that preferred
        the stronger model hit 'external model budget exceeded' after 13 calls.
        When the provider reported tokens, the authorization becomes usage x
        catalog price; without reported usage the worst case stays reserved.
        """
        metered = record.metered_cost_usd
        if not route.endpoint.external or metered is None:
            return
        release = route.max_estimated_cost_usd - metered
        if release > 0:
            self.state.external_spend_usd -= release

    def _release_rejected(self, route: ProviderRoute, record: AttemptRecord) -> None:
        """The provider answered with an HTTP error status: the request was
        refused, not served, and no tokens are billed. Return its whole
        reservation. bld_ccd38bd0 (2026-10-08): ten ~250 ms HTTP 429 quota
        answers each kept a $0.045-0.050 worst case, so the ledger showed
        $0.47 "spent" (provider cost $0) and the build stopped on budget.
        Timeouts and dropped connections are NOT released: those requests may
        have been served and billed."""
        if not route.endpoint.external:
            return
        self.state.external_spend_usd -= route.max_estimated_cost_usd
        if self.state.external_spend_usd < 0:
            self.state.external_spend_usd = Decimal('0')
        record.metered_cost_usd = Decimal('0')

    def _note_output(self, record: AttemptRecord, route: ProviderRoute, gateway, kwargs: dict) -> None:
        maximum = next((int(m.max_output_tokens) for m in self.ranked
                        if getattr(getattr(m, 'endpoint', None), 'name', None) == route.endpoint.name), None)
        self.attempt_output[record.attempt_seq] = {
            'finish_reason': getattr(gateway, 'last_finish_reason', None) if gateway is not None else None,
            'max_tokens_sent': kwargs.get('max_tokens'), 'model_maximum': maximum,
            'continuations': int(getattr(gateway, 'last_continuations', 0) or 0) if gateway is not None else 0}

    @staticmethod
    def _fill(record: AttemptRecord, gateway, usage, option, elapsed: int) -> None:
        record.latency_ms = elapsed
        record.model_version = getattr(gateway, 'last_response_model', None) if gateway is not None else None
        if usage is not None:
            record.provider_request_id = usage.request_id or usage.response_id
            record.input_tokens = usage.input_tokens
            record.output_tokens = usage.output_tokens
            record.cached_tokens = usage.cached_tokens
            record.provider_reported_cost_usd = usage.provider_reported_cost_usd
            record.metered_cost_usd = metered_cost(option, usage.input_tokens, usage.output_tokens, usage=usage)

    @staticmethod
    def _decision(route: ProviderRoute, method: str, reason: str) -> dict:
        return {'model': route.endpoint.model, 'call': method,
                'max_estimated_cost_usd': str(route.max_estimated_cost_usd), 'reason': reason}

    def task_quality_floor(self, task: str) -> int:
        """Minimum model quality preferred for a task type.

        Rehearsal 2026-10-08: with cost-first routing every call, including
        code generation and repair, went to the cheapest Flash-Lite model, and
        repair rounds oscillated (Flask, then `requests`, then a 116-character
        page). Writing and repairing code prefers the stronger model; cheaper
        models stay available as escalation when it is unavailable.
        OMNI_MODEL_TASK_MIN_QUALITY (JSON object) overrides the defaults.
        """
        from .intelligence.task_policy import TASK_CLASSES, task_class
        floors = {k: task_class(k, cost_class=self.cost_class).preferred_floor for k in TASK_CLASSES}
        raw = os.getenv('OMNI_MODEL_TASK_MIN_QUALITY', '').strip()
        if raw:
            try:
                floors.update({str(k): int(v) for k, v in json.loads(raw).items()})
            except (ValueError, AttributeError, TypeError):
                pass
        return max(self.routing_policy.minimum_quality, floors.get(task, floors['general']))

    def configured_quality(self, route: ProviderRoute) -> tuple[str, int] | None:
        """(model id, quality) of a configured route: the routable catalog entry of the same model first, else the
        quality the operator explicitly declared for it. None = no quality metadata: never eligible."""
        ep = route.endpoint
        for m in self.ranked:
            if m.endpoint.model == ep.model or m.option.model == ep.model:
                return m.option.model, int(m.option.quality)
        if route.declared_quality is not None:
            return ep.model, route.declared_quality
        return None

    def _configured_refusal(self, route: ProviderRoute, task: str) -> str | None:
        """Why a configured primary/fallback may not serve this task, or None when it may."""
        from .intelligence.task_policy import eligible, task_class
        known = self.configured_quality(route)
        floor = task_class(task, cost_class=self.cost_class).mandatory_floor
        if known is None:
            return f'quality unknown (no routable catalog entry and none declared); {task} requires >= {floor}'
        model_id, quality = known
        if quality < self.routing_policy.minimum_quality:
            return f'quality {quality} below the routing minimum {self.routing_policy.minimum_quality}'
        if not (eligible(task, model_id=model_id, quality=quality, cost_class=self.cost_class)
                and eligible(task, model_id=route.endpoint.model, quality=quality, cost_class=self.cost_class)):
            return f'{model_id} (quality {quality}) is not eligible for {task} (mandatory floor {floor} / deny list)'
        return None

    def ranked_routes(self, kwargs: dict, task: str = 'general') -> list[tuple]:
        """Cheapest eligible catalog model first, with a conservative per-call cap.

        Input tokens are bounded by the UTF-8 byte length of the prompt (a token
        is never shorter than one byte), output by the requested max_tokens
        clamped to the model limit, so the authorized maximum is never below the
        real billable amount of a successful call.

        Returns (route, call_kwargs, option) tuples in selection order.
        """
        self._set_aside = self._held = Decimal('0')
        if self._staged(task):      # the owner's stage plan decides the models of this task (omni_prod.stage_routing)
            return self._staged_routes(kwargs, task)
        text = f"{kwargs.get('system', '')}{kwargs.get('user', '')}"
        # An image (design review, 2026-11-09) costs ~1.6K input tokens at vision providers; 3K keeps an upper bound.
        input_tokens = len(text.encode('utf-8')) + 64 + 3000 * len(kwargs.get('images') or ())
        requested = int(kwargs.get('max_tokens', 4096))
        policy = self.routing_policy
        candidates = []
        for model in self.ranked:
            option = model.option
            if not option.enabled or option.quality < policy.minimum_quality:
                continue
            only = getattr(self, 'task_only', {}).get(model.endpoint.name)
            if only is not None and task not in only:      # above the class ceiling: only its named tasks
                continue
            # Wave A: below the task's MANDATORY floor a model is never used
            # for it, not even as escalation (no silent downgrade).
            from .intelligence.task_policy import eligible
            if not (eligible(task, model_id=option.model, quality=option.quality, cost_class=self.cost_class)
                    and eligible(task, model_id=model.endpoint.model, quality=option.quality, cost_class=self.cost_class)):
                continue
            if policy.maximum_latency_ms is not None and option.latency_ms > policy.maximum_latency_ms:
                continue
            # Owner order 2026-11-29: no output limit stops an agent. Every route is asked for ITS model's own output
            # maximum (the catalogue's max_output_tokens), whatever the call site requested; a cut answer is continued
            # (model_gateway.complete) and the money cap still holds -- the worst case is authorized at the maximum,
            # and fit_to_budget cuts it back, never below what the call site asked for, when the remaining budget
            # cannot cover it. The ORDER of the routes is still by the cost of what the call site asked for.
            out_tokens = int(model.max_output_tokens)
            cost = estimated_cost(option, input_tokens=input_tokens, output_tokens=out_tokens)
            # The money invariant stays (owner 2026-11-29: dollar caps remain): the model's maximum is asked for only when
            # its worst case is at most HALF of the budget that is left, so one long answer never starves the calls
            # after it and a reservation (a conversation turn's quote) is never exceeded. Otherwise the call keeps the
            # allowance its call site asked for, as before; a cut answer is continued either way.
            left = self.policy.external_budget_usd - self.state.external_spend_usd
            if cost * 2 > left:
                # ... but never below the model's own floor (catalog min_output_tokens): a reasoning model given the
                # call site's 200 spends it all on hidden reasoning and answers empty (finish_reason=length).
                out_tokens = floored_output_tokens(requested, getattr(model, 'min_output_tokens', 0), out_tokens)
                cost = estimated_cost(option, input_tokens=input_tokens, output_tokens=out_tokens)
            if kwargs.get('exact_cap'):      # the call site's own cap, never the model maximum (the website crew's stages)
                out_tokens = _exact_output_tokens(requested, model)
                cost = estimated_cost(option, input_tokens=input_tokens, output_tokens=out_tokens)
            asked_cost = estimated_cost(option, input_tokens=input_tokens, output_tokens=min(requested, out_tokens))
            order = ((asked_cost, -option.quality, option.latency_ms, model.endpoint.name)
                     if policy.prefer_cost else (-option.quality, asked_cost, option.latency_ms, model.endpoint.name))
            candidates.append((order, ProviderRoute(model.endpoint, cost), {**kwargs, 'max_tokens': out_tokens}, option))
        floor = self.task_quality_floor(task)
        # Agent OS spec §4: the reviewer is not the author. Among models that
        # meet the floor, prefer one that did not write or repair the code.
        authors = set()
        if task == 'review':
            for t in ('codegen', 'repair', 'modification'):
                authors |= self.models_by_task.get(t, set())
        # Models meeting the task's floor first (cheapest among them), then the
        # rest as escalation; the base minimum_quality filter above still holds.
        # CEO 2026-11-08: then the station's preferred models in order, then the rest cheapest first.
        from .intelligence.task_policy import task_class as _tc
        prefer = _tc(task, cost_class=self.cost_class).prefer_models
        rank = {name: i for i, name in enumerate(prefer)}
        candidates.sort(key=lambda c: (c[3].quality < floor, c[1].endpoint.name in authors,
                                       rank.get(c[1].endpoint.name, len(rank)), c[0]))
        routes = [(route, kw, option) for _, route, kw, option in candidates]
        lead = self._strong_lead_route(kwargs, task)
        if lead is not None:      # the strong model first; the station (Sonnet, ...) follows as the fallback, in its own order
            routes = [lead] + [r for r in routes if r[0].endpoint.name != lead[0].endpoint.name]
        if self._quality_escalates(task):
            if lead is not None:
                routes = self._leave_a_usual_repair(routes, kwargs)
            routes = self._stronger_first(routes)
        return routes

    def lead_task(self, task: str) -> bool:
        """Whether the strong model leads this task in this build: the architecture of every build (owner 2026-12-07), and the
        code of a `complex` build (the same day, second order). Everything else: never."""
        from .intelligence.task_policy import (ARCHITECT_LEAD_TASK, HARD_CODEGEN_TASK, HARD_COMPLEXITY, architect_mode,
                                               hard_codegen_mode)
        if self._quality_escalates(task):      # E04, OMNI_QUALITY_ROUTING (off by default): the one exception to 'never'
            return True
        if task == ARCHITECT_LEAD_TASK:
            return architect_mode() == 'strong'
        return task == HARD_CODEGEN_TASK and self.build_difficulty == HARD_COMPLEXITY and hard_codegen_mode() == 'strong'

    def _strong_lead_model(self, task: str):
        """The catalog model the strong lead would call for this task, or None. ONE place for every condition, read by the route
        and by the evidence: a lead is configured and enabled, the task is one it leads (lead_task), the cost class admits an
        external model (ZERO admits none, by design) and the owner's stage plan does not decide the task (it comes first)."""
        if not self.strong_lead or not self.lead_task(task) or self._staged(task):
            return None
        from .pricing import CostClass
        if self.cost_class == CostClass.ZERO:
            return None
        model = {**{m.endpoint.name: m for m in self.ranked}, **self.stage_models}.get(self.strong_lead)
        if model is not None and self._quality_escalates(task):
            # E04: the owner approved the strong model above the class's price ceiling for architecture and hard code, not for repairs
            from .pricing import m5_model_allowed
            if self.cost_class is not None and not m5_model_allowed(self.cost_class, model.option.output_per_million):
                return None
        return model if model is not None and model.option.enabled else None

    def bind_difficulty(self, complexity) -> dict:
        """Bind the build's complexity as the plan states it (intake.contract's `complexity`, bound at admission): a `complex`
        build's codegen is led by the strong model. None = the plan carries none (an older build): it routes as an ordinary
        one. An unknown value raises before the first paid call. `strong_model_leads` lists the tasks whose first route really is
        the strong model in THIS build (same conditions as the route: class, stage plan, key, switches)."""
        from .intelligence.task_policy import build_complexity
        self.build_difficulty = build_complexity(complexity)
        return {'complexity': self.build_difficulty or 'unspecified',
                'strong_model_leads': [t for t in ('architecture', 'codegen') if self._strong_lead_model(t) is not None]}

    def _strong_lead_route(self, kwargs: dict, task: str):
        """The strong model's route for a task it leads (_strong_lead_model), or None. Authorized at what the call site asked
        (floored to the model's own floor): budget, call limit and circuit breaker apply as to any route, and a call whose worst
        case does not fit the remaining budget is skipped and the next route serves it (the skip is a route event)."""
        model = self._strong_lead_model(task)
        if model is None:
            return None
        text = f"{kwargs.get('system', '')}{kwargs.get('user', '')}"
        input_tokens = len(text.encode('utf-8')) + 64 + 3000 * len(kwargs.get('images') or ())
        out_tokens = floored_output_tokens(int(kwargs.get('max_tokens', 4096)), getattr(model, 'min_output_tokens', 0),
                                           model.max_output_tokens)
        cost = estimated_cost(model.option, input_tokens=input_tokens, output_tokens=out_tokens)
        return ProviderRoute(model.endpoint, cost), {**kwargs, 'max_tokens': out_tokens}, model.option

    def _model_floor(self, route: ProviderRoute) -> int:
        """The catalog `min_output_tokens` of the model behind this route (0 = none)."""
        for m in (*self.ranked, *getattr(self, 'stage_models', {}).values()):
            if m.endpoint.name == route.endpoint.name:
                return int(getattr(m, 'min_output_tokens', 0) or 0)
        return 0

    # Smallest output allowance still useful per task: below it a response is
    # likely truncated and the call is wasted.
    MIN_FITTED_OUTPUT = {'codegen': 12000, 'repair': 6000, 'modification': 6000}

    def fit_to_budget(self, route: ProviderRoute, call_kwargs: dict, option, task: str, requested: int | None = None):
        return self._fit_to_budget(route, call_kwargs, option, task, requested)[0]

    def _fit_to_budget(self, route: ProviderRoute, call_kwargs: dict, option, task: str, requested: int | None = None):
        """A model at or above the task's quality floor whose worst case does
        not fit the remaining budget gets one more try with the largest output
        allowance that does fit (never below MIN_FITTED_OUTPUT), instead of
        dropping straight to a weaker model.

        Paid build bld_e2698426 (2026-10-09): with $0.09 left after code
        generation, the strong model's 20k-token repair reservation ($0.11) did
        not fit, every repair went to Flash-Lite (8k output), and five rounds
        oscillated without converging. Real repair responses were 1-3k tokens.
        Returns (route, kwargs) or None. The cut call is still authorized
        against the budget like any other. `_fit_to_budget` returns (that, floor): floor is the model's own output
        floor when it is the reason for the refusal, else 0."""
        # `requested`: what the call site asked for. Routes are now authorized at the model's own maximum, so a route
        # whose worst case at that maximum does not fit is cut back to the largest allowance that does -- never below
        # what the call site asked (a below-floor model, which MIN_FITTED_OUTPUT never covered, included).
        minimum = self.MIN_FITTED_OUTPUT.get(task)
        if option is not None and minimum is not None and option.quality < self.task_quality_floor(task):
            minimum = None
        if requested is not None and int(requested) > 0:
            minimum = int(requested) if minimum is None else min(minimum, int(requested))
        if option is None or minimum is None:
            return None, 0
        current = int(call_kwargs.get('max_tokens', 0))
        text = f"{call_kwargs.get('system', '')}{call_kwargs.get('user', '')}"
        # An image (design review, 2026-11-09) costs ~1.6K input tokens at vision providers; 3K keeps an upper bound.
        input_tokens = len(text.encode('utf-8')) + 64 + 3000 * len(call_kwargs.get('images') or ())
        remaining = self._call_policy().external_budget_usd - self.state.external_spend_usd
        out_price = Decimal(str(option.output_per_million)) / Decimal(1_000_000)
        if out_price <= 0:
            return None, 0
        input_cost = estimated_cost(option, input_tokens=input_tokens, output_tokens=0)
        allowance = int(((remaining - input_cost) / out_price) * Decimal('0.98'))
        if allowance < minimum or allowance >= current:
            return None, 0
        # Never fit a reasoning model below its own floor: it would spend the allowance on hidden reasoning, answer empty
        # (finish_reason=length) and the call would still be paid. None moves the router on to the next model.
        floor = self._model_floor(route)
        if allowance < floor:
            return None, floor
        cost = estimated_cost(option, input_tokens=input_tokens, output_tokens=allowance)
        return (ProviderRoute(route.endpoint, cost), {**call_kwargs, 'max_tokens': allowance}), 0

    # Directive 2026-10-09 §10: a build's stop/live-log hook (BuildControl).
    # Runs before any provider is contacted; raising here costs nothing.
    before_call: Callable[[str], None] | None = None
    # Seconds before the build's hard stop (BuildControl.time_left). A streaming call is bounded by it (review of #645, S2).
    time_left: Callable[[], float] | None = None
    # The owner 2026-12-12: BuildControl.progress, passed to a streaming gateway (every streamed line is progress).
    on_progress: Callable[[], None] | None = None
    # BuildControl.log_stopped_in_a_model_step: the live log's line when the build's stop time ends a model's answer.
    on_build_stop: Callable[[], None] | None = None
    # The exception before_call raised inside a continuation (_ContinuationLedger.begin): re-raised as is, no escalation.
    _stop_signal: BaseException | None = None
    # Called after a provider attempt is written ahead (worker: flush the ledger).
    on_attempt_start: Callable[[], None] | None = None

    def _route(self, method: str, kwargs: dict, task: str = 'general', validate: Callable | None = None,
               call_id: str | None = None):
        # A caller that prices this call names it; any other caller (a build) gets a fresh id per call.
        call_id = call_id or new_call_id()
        exact_cap = kwargs.pop('exact_cap', False)      # a routing instruction: it never reaches a provider
        if not isinstance(exact_cap, bool):
            raise ValueError(f'exact_cap must be true or false, not {exact_cap!r}')
        if exact_cap and int(kwargs.get('max_tokens') or 0) < 1:
            raise ValueError('exact_cap needs the explicit positive max_tokens it keeps')
        if self.before_call is not None:
            self.before_call(task)
        last_error: Exception | None = None
        routes = []
        refused = []
        # T5 (Matt HOLD on #107): the task's mandatory quality floor holds on EVERY route, not only the ranked
        # catalog. A configured local primary or fallback has no quality of its own; it takes its quality from the
        # routable catalog entry of the same model, and without one it is unknown and never used (fail closed).
        if self.primary is not None:
            why_not = self._configured_refusal(self.primary, task)
            if why_not:
                refused.append((self.primary, why_not))
            else:
                routes.append((self.primary, kwargs, 'local primary', None))
        basis = 'cheapest' if self.routing_policy.prefer_cost else 'highest quality'
        floor = self.task_quality_floor(task)
        for rank, (route, call_kwargs, option) in enumerate(self.ranked_routes({**kwargs, 'exact_cap': True} if exact_cap else kwargs, task)):
            call_kwargs = {k: v for k, v in call_kwargs.items() if k != 'exact_cap'}
            why = (f'{basis} eligible catalog model for {task} (quality>={floor})' if rank == 0
                   else f'catalog escalation #{rank} after earlier route failed')
            if rank == 0 and route.endpoint.name == self.strong_lead and self.lead_task(task):
                why = (f'strong model leads {task} (owner 2026-12-07'
                       + ('; the plan says this build is complex' if task != 'architecture' else '')
                       + '); the station follows if it fails')
            if rank == 0 and self._quality_escalates(task):
                why = self._quality_reason(route, task) or why
            routes.append((route, call_kwargs, why, option))
        for route in self.fallback:
            why_not = self._configured_refusal(route, task)
            if why_not:
                refused.append((route, why_not))
            else:
                routes.append((route, kwargs, 'configured fallback', None))
        # The owner 2026-11-26 / money review: a catalog model with no known price is marked in the attempt's
        # selection_reason (attempt_ledger.PRICE_UNKNOWN_MARK) -- the one place every reader (settlement, the
        # reconciler, the cost report) tells "price unknown" from "usage not reported" or a configured fallback route.
        from .attempt_ledger import PRICE_UNKNOWN_MARK
        routes = [(r, k, w if o is None or getattr(o, 'price_known', True) else f'{w}; {PRICE_UNKNOWN_MARK}', o)
                  for r, k, w, o in routes]
        if self._staged(task):
            # A staged task is served by the plan's models alone: the local primary and the configured fallbacks (the
            # routes without a catalog option) are dropped, and every route says it is the plan's. The call number is
            # counted here, once per logical call and never per retry.
            number = self.stage_calls.get(task, 0)
            self.stage_calls[task] = number + 1
            said = f' (repair round {self.repair_round})' if task == 'repair' and self.repair_round is not None else ''
            routes = [(r, k, f'stage routing (owner measurement) for {task}, call #{number + 1}{said}: '
                             + ('planned model' if i == 0 else f'planned escalation #{i} after the earlier model failed'), o)
                      for i, (r, k, _, o) in enumerate(x for x in routes if x[3] is not None)]
        for route, why_not in refused:
            self._record(RouteEvent(route.endpoint.name, route.endpoint.external, False, 0,
                                    f'not contacted: {why_not}'[:300], call_id=call_id,
                                    **self._decision(route, method, 'below the task quality floor')))
        if kwargs.get('images'):
            # 2026-11-15: a call with images goes only to a model with evidence that it reads them (vision_models).
            from .vision_models import accepts_images
            blind = [r for r in routes if not accepts_images(r[0].endpoint.model)]
            routes = [r for r in routes if accepts_images(r[0].endpoint.model)]
            for route, *_ in blind:
                self._record(RouteEvent(route.endpoint.name, route.endpoint.external, False, 0,
                                        'not contacted: no evidence this model reads images (vision_models)',
                                        call_id=call_id, **self._decision(route, method, 'images need a vision model')))
            if not routes:
                raise ModelGatewayError('no vision-capable model route for a call with images (eligible: '
                                        + ', '.join(r[0].endpoint.model for r in blind) + '; none in vision_models)')
            # the owner 2026-11-26 (cost per stage): the attempt records say which calls were vision checks
            n_images = len(kwargs.get('images') or ())
            routes = [(r, k, f'{w}; vision call ({n_images} image(s))', o) for r, k, w, o in routes]
        if not routes:
            detail = '; '.join(f'{r.endpoint.model}: {w}' for r, w in refused)
            raise ModelGatewayError('no eligible model route for this request' + (f' ({detail})' if detail else ''))
        candidate_set = [{'name': r.endpoint.name, 'model': r.endpoint.model,
                          'max_cost_usd': str(r.max_estimated_cost_usd)} for r, _, _, _ in routes]
        from .model_policy import ModelPolicyViolation
        failures = []
        # warehouse 70 (2026-11-20): what kind of failure each route had -- 'skipped', 'budget', or the exception's class --
        # so the customer is told the real cause (every model answered in a broken format is not "load or quota")
        failure_kinds = []
        budget_skips = 0
        for rank, (route, call_kwargs, why, option) in enumerate(routes):
            name = route.endpoint.name
            if name in self.unavailable:
                failures.append(f'{route.endpoint.model}: skipped ({self.unavailable[name]})')
                failure_kinds.append('skipped')
                # an event too (2026-11-18): a route closed by an earlier call of this gateway was skipped without one,
                # so every later turn of a rehearsal could not say why the preferred model did not answer
                self._record(RouteEvent(name, route.endpoint.external, False, 0,
                                        f'skipped: {self.unavailable[name]}'[:300], call_id=call_id,
                                        **self._decision(route, method, 'unavailable earlier in this run')))
                continue
            if route.endpoint.external:
                admitted, why_not = self.health.admit(name)
                if not admitted:
                    self.unavailable[name] = why_not
                    failures.append(f'{route.endpoint.model}: skipped (provider health: {why_not})')
                    failure_kinds.append('skipped')
                    self._record(RouteEvent(name, True, False, 0, f'skipped: {why_not}'[:300], call_id=call_id,
                                            **self._decision(route, method, 'circuit open')))
                    continue
            retries = 0 if task in SINGLE_REQUEST_TASKS else self.transient_retries     # a single-request task is never repeated
            for retry in range(retries + 1):
                try:
                    result = self._attempt(route, method, call_kwargs,
                                           why if retry == 0 else f'{why}; transient retry #{retry}',
                                           task=task, option=option, rank=rank, candidate_set=candidate_set,
                                           call_id=call_id)
                    if validate is not None:
                        # A well-formed answer that is unusable for the caller (e.g. code whose indentation was
                        # lost, bld_5b2e8f58) is a model-output failure like invalid JSON: escalate to the next
                        # route instead of spending a repair round on it.
                        validate(result)
                    self._note_writer(name, task)
                    return result
                except Exception as exc:
                    last_error = exc
                    if exc is self._stop_signal:          # a stop is not a route failure: no escalation
                        raise
                    if isinstance(exc, AttemptLedgerUnavailable):
                        raise
                    if self._past_build_stop(exc):
                        # bld_00440f6f / bld_32051f17 (2026-12-09/10): the build's stop time ended the answer, not the
                        # model. No retry and no next route (bld_32051f17 sent the code to Fable with 1 s left: 2.9 s,
                        # 5.80 USD authorized and booked): the build ends as build_timeout, its checkpoint kept.
                        from .build_control import BuildDeadline
                        if self.on_build_stop is not None:      # review of #720 (A, N1): the owner's log says why
                            self.on_build_stop()
                        raise BuildDeadline(f'the build reached its stop time while {route.endpoint.model} was answering '
                                            f'({task}); no other model is contacted: {str(exc)[:300]}') from exc
                    if isinstance(exc, ModelPolicyViolation):
                        # A route whose worst case does not fit the remaining
                        # budget is passed over for a cheaper one that does (still
                        # authorized). Every other policy error stops the call
                        # rather than bypassing budget/zero-cost controls.
                        if 'budget exceeded' in str(exc):
                            fitted, floor_refused = self._fit_to_budget(route, call_kwargs, option, task,
                                                                        requested=kwargs.get('max_tokens'))
                            if fitted is not None:
                                # Same model, smaller output allowance that fits: one attempt.
                                f_route, f_kwargs = fitted
                                try:
                                    return self._attempt(f_route, method, f_kwargs,
                                                         f'{why}; output allowance cut to {f_kwargs["max_tokens"]} tokens '
                                                         'to fit the remaining budget',
                                                         task=task, option=option, rank=rank, candidate_set=candidate_set,
                                                         accepted=True,
                                                         call_id=call_id)
                                except Exception as fitted_exc:
                                    last_error = fitted_exc
                                    if fitted_exc is self._stop_signal:
                                        raise
                                    if isinstance(fitted_exc, AttemptLedgerUnavailable):
                                        raise
                                    if isinstance(fitted_exc, ModelPolicyViolation) and 'budget exceeded' not in str(fitted_exc):
                                        raise
                                    if quota_exhausted(fitted_exc):
                                        self.unavailable[name] = f'HTTP {getattr(fitted_exc, "status", "?")}: quota or key'
                                        if provider_quota_depleted(fitted_exc):
                                            self.depleted_routes.add(name)
                                    failures.append(f'{route.endpoint.model} (fitted output): {fitted_exc}')
                                    failure_kinds.append(type(fitted_exc))
                                    break
                            budget_skips += 1
                            failures.append(f'{route.endpoint.model}: does not fit the remaining budget'
                                            + (f' (below {route.endpoint.model}\'s output floor of {floor_refused} tokens)'
                                               if floor_refused else ''))
                            failure_kinds.append('budget')
                            break
                        raise
                    if isinstance(exc, ModelHTTPError) and route.endpoint.external:
                        from .intelligence import states as HS
                        hs = self.health.classify(exc) if hasattr(self.health, 'classify') else None
                        if hs in (HS.CREDIT_EXHAUSTED, HS.AUTH_INVALID, HS.UNAVAILABLE) or quota_exhausted(exc) \
                                or (hs == HS.RATE_LIMITED and retry == retries and task not in SINGLE_REQUEST_TASKS):      # one 429 of the picture review must not close the model for 15 minutes for every build (review of #900, F2)
                            self.health.record_failure(name, exc)
                        if hs == HS.CREDIT_EXHAUSTED:
                            self._credit_alert(name, exc, call_id)
                    if quota_exhausted(exc):
                        self.unavailable[name] = f'HTTP {getattr(exc, "status", "?")}: quota or key'
                        if provider_quota_depleted(exc):
                            self.depleted_routes.add(name)
                        failures.append(f'{route.endpoint.model}: {exc}')
                        failure_kinds.append(type(exc))
                        break
                    transient = isinstance(exc, ModelHTTPError) and exc.transient
                    if not transient or retry == retries:
                        failures.append(f'{route.endpoint.model}: {exc}')
                        failure_kinds.append(type(exc))
                        break
                    # Every retry is its own recorded, budget-checked attempt.
                    hint = exc.retry_after_seconds
                    delay = self.retry_delays[min(retry, len(self.retry_delays) - 1)]
                    self.sleep(min(self.max_retry_delay, hint if hint is not None else delay))
            if task in SINGLE_REQUEST_TASKS and failures:
                break                                 # and no second route: the one request was the call
        if budget_skips and all('remaining budget' in f or 'skipped' in f for f in failures):
            raise ModelPolicyViolation(f'external model budget exceeded (cap: the build budget ${self._call_policy().external_budget_usd}, '
                                       f'spent or reserved so far ${self.state.external_spend_usd}): ' + '; '.join(failures[-3:]))
        if self.depleted_routes:
            # This is emitted only when no route served the request. A quota
            # failure in one provider does NOT prevent a valid fallback.
            raise ProviderQuotaUnavailable(self.depleted_routes)
        detail = '; '.join(failures[-4:]) if failures else str(last_error)
        error = ModelGatewayError(f'all model routes failed: {detail}')
        error.route_failures = tuple(failure_kinds)
        # the answer of the route that failed on its FORMAT travels with the error (ModelJSONRejected.raw), so a caller that can use part of it
        # (the intake reply cut at max_tokens, 2026-12-17) does not lose it to the aggregate message
        error.last_raw = getattr(last_error, 'raw', None)
        error.last_diagnostic = getattr(last_error, 'diagnostic', None)
        raise error

    def complete(self, *, system: str, user: str, temperature: float = 0.1, max_tokens: int = 4096,
                 task: str = 'general', call_id: str | None = None, exact_cap: bool = False) -> str:
        return self._route('complete', {
            'system': system,
            'user': user,
            'temperature': temperature,
            'max_tokens': max_tokens,
            **({'exact_cap': exact_cap} if exact_cap is not False else {}),
        }, task, call_id=call_id)

    def complete_json(self, *, system: str, user: str, max_tokens: int = 4096, task: str = 'general',
                      validate: Callable | None = None, images: tuple = (), call_id: str | None = None,
                      schema: dict | None = None, cache_breaks: tuple = (), exact_cap: bool = False) -> dict:
        """`cache_breaks`: where the stable start of `user` ends (model_gateway.cache_blocks). The text sent is the same
        with or without it; only a provider gateway that marks prompt-cache breakpoints reads it."""
        return self._route('complete_json', {
            'system': system,
            'user': user,
            'max_tokens': max_tokens,
            **({'images': tuple(images)} if images else {}),
            **({'schema': schema} if schema is not None else {}),
            **({'cache_breaks': tuple(cache_breaks)} if cache_breaks else {}),
            **({'exact_cap': exact_cap} if exact_cap is not False else {}),
        }, task, validate=validate, call_id=call_id)
