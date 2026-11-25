from __future__ import annotations
import json
import dataclasses
from dataclasses import dataclass
from decimal import Decimal
from typing import Callable, Any
import time

from .model_gateway import (ModelEndpoint, OpenAICompatibleGateway, ModelGatewayError, ModelHTTPError,
                            ProviderQuotaUnavailable, quota_exhausted, provider_quota_depleted)
from .model_policy import ModelUsePolicy, ModelUseState, authorize_model_call
from .model_policy import ModelPolicyViolation
from .provider_usage import ProviderUsageLedger
from .model_router import RoutingPolicy, estimated_cost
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


class NoEligibleRoute(ModelGatewayError):
    """No candidate route is left for the task, before any provider was contacted for this call."""


class NoIndependentModel(NoEligibleRoute):
    """Every eligible route of a task whose independence is enforced (task_policy.ENFORCED_INDEPENDENCE) served one of
    its authoring tasks in this build: the call fails before any attempt or reservation."""


class RouteBudgetExhausted(ModelPolicyViolation):
    """Every route of the call was passed over because its worst case does not fit the remaining budget (or was already
    closed): no provider answered it. Raised with the same message as before ('external model budget exceeded')."""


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


class RoutedModelGateway:
    """OpenAI-compatible model gateway: local primary and/or priced catalog routes.

    External routes are never used unless ModelUsePolicy explicitly permits them
    and the conservative per-call cost cap fits the build budget. Every call is
    recorded as an AttemptRecord (task, candidates, selection reason, versions,
    authorized / metered / provider-reported cost).
    """

    accepts_task_tag = True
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
        # Diagnostics only (rehearsal per provider): restrict routing to the
        # named catalog entries. Unset in the worker's normal environment.
        only = {n.strip() for n in os.getenv('OMNI_MODEL_ONLY', '').split(',') if n.strip()}
        if only:
            self.ranked = tuple(m for m in self.ranked if m.endpoint.name in only)
        # Autonomous completion §19: DEV_ONLY / BLOCKED models never take work.
        from .agent_os.providers import filter_routable
        self.ranked = filter_routable(self.ranked)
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
        # ... and which model ids, so the same model under another catalog name or as a configured route is known too
        self.model_ids_by_task: dict[str, set[str]] = {}
        # A7: every visual_review call this build served by the review route instead, with its reason
        self.visual_review_fallbacks: list[str] = []
        self.class_excluded: dict = {}
        # T3: every rejected JSON answer, raw and diagnosed (bounded: the last 10, each up to 200k characters).
        self.rejected_json: list[dict] = []
        self.rejected_json_manifest: list[dict] = []   # every rejection of the build (no raw text): the evidence row
        # M5 Task 8: provider-reported usage for every attempt that got a response.
        self.usage = ProviderUsageLedger()
        self.recorder = recorder or AttemptRecorder()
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
        self.class_unrestricted = unrestricted
        self.class_excluded = {}                   # endpoint name -> the catalog entry the class ceiling dropped
        if unrestricted:
            self.task_only = {}
            return {'cost_class': self.cost_class.value, 'allowed_models': before, 'excluded_models': [],
                    'task_only_models': {}, 'unrestricted': True}
        task_only = m5_task_only_models(self.cost_class)
        self.ranked = tuple(m for m in catalog if m5_model_allowed(self.cost_class, m.option.output_per_million)
                            or m.endpoint.name in task_only)
        self.task_only = {m.endpoint.name: task_only[m.endpoint.name] for m in self.ranked
                          if m.endpoint.name in task_only
                          and not m5_model_allowed(self.cost_class, m.option.output_per_million)}
        kept = [m.endpoint.name for m in self.ranked if m.endpoint.name not in self.task_only]
        routable = {m.endpoint.name for m in self.ranked}
        self.class_excluded = {m.endpoint.name: m for m in catalog if m.endpoint.name not in routable}
        return {'cost_class': self.cost_class.value, 'allowed_models': kept,
                'excluded_models': [n for n in before if n not in kept and n not in self.task_only],
                'task_only_models': {k: sorted(v) for k, v in self.task_only.items()}}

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

    @property
    def last_usage(self):
        return self.usage.last

    def _record(self, event: RouteEvent) -> None:
        self.events.append(event)
        if self.on_event:
            self.on_event(event)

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
                 call_id: str = ''):
        if not call_id:
            raise ValueError('an attempt without a call id cannot be priced per call')
        authorize_model_call(
            endpoint=route.endpoint,
            policy=self.policy,
            state=self.state,
            estimated_cost_usd=route.max_estimated_cost_usd,
        )
        started = time.monotonic()
        gateway = None
        record = AttemptRecord(
            task_type=task or 'general', attempt_seq=self.recorder.next_seq(), kind='provider_call',
            outcome='unknown', provider=route.endpoint.name, model=route.endpoint.model,
            policy_version=self.policy_version, routing_policy_version=self.routing_policy_version,
            prompt_version=content_version('prompt', kwargs.get('system', '')),
            price_catalog_version=self.price_catalog_version if option is not None else None,
            selection_reason=reason, selected_candidate=route.endpoint.name, candidate_set=candidate_set,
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
            value = getattr(gateway, method)(**kwargs)
        except Exception as exc:
            elapsed = int((time.monotonic() - started) * 1000)
            usage = getattr(gateway, 'last_usage', None) if gateway is not None else None
            self.usage.record(usage)
            self._fill(record, gateway, usage, option, elapsed)
            self._settle(route, record)
            if usage is None and isinstance(exc, ModelHTTPError):
                self._release_rejected(route, record)
            record.outcome = 'error' if usage is not None else self._outcome_of(exc)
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
            if isinstance(exc, ModelGatewayError):
                raise
            raise ModelGatewayError(f'{route.endpoint.name} failed: {exc}') from exc
        elapsed = int((time.monotonic() - started) * 1000)
        usage = getattr(gateway, 'last_usage', None)
        self.usage.record(usage)
        self._fill(record, gateway, usage, option, elapsed)
        self._settle(route, record)
        record.outcome = 'ok'
        if route.endpoint.external:
            self.health.record_success(route.endpoint.name)
        self.models_by_task.setdefault(task or 'general', set()).add(route.endpoint.name)
        self.model_ids_by_task.setdefault(task or 'general', set()).add(route.endpoint.model)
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
            record.metered_cost_usd = metered_cost(option, usage.input_tokens, usage.output_tokens)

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
            out_tokens = min(requested, model.max_output_tokens)
            cost = estimated_cost(option, input_tokens=input_tokens, output_tokens=out_tokens)
            order = ((cost, -option.quality, option.latency_ms, model.endpoint.name)
                     if policy.prefer_cost else (-option.quality, cost, option.latency_ms, model.endpoint.name))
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
        return [(route, kw, option) for _, route, kw, option in candidates]

    # Smallest output allowance still useful per task: below it a response is
    # likely truncated and the call is wasted.
    MIN_FITTED_OUTPUT = {'codegen': 12000, 'repair': 6000, 'modification': 6000}

    def fit_to_budget(self, route: ProviderRoute, call_kwargs: dict, option, task: str):
        """A model at or above the task's quality floor whose worst case does
        not fit the remaining budget gets one more try with the largest output
        allowance that does fit (never below MIN_FITTED_OUTPUT), instead of
        dropping straight to a weaker model.

        Paid build bld_e2698426 (2026-10-09): with $0.09 left after code
        generation, the strong model's 20k-token repair reservation ($0.11) did
        not fit, every repair went to Flash-Lite (8k output), and five rounds
        oscillated without converging. Real repair responses were 1-3k tokens.
        Returns (route, kwargs) or None. The cut call is still authorized
        against the budget like any other."""
        minimum = self.MIN_FITTED_OUTPUT.get(task)
        if option is None or minimum is None or option.quality < self.task_quality_floor(task):
            return None
        current = int(call_kwargs.get('max_tokens', 0))
        text = f"{call_kwargs.get('system', '')}{call_kwargs.get('user', '')}"
        # An image (design review, 2026-11-09) costs ~1.6K input tokens at vision providers; 3K keeps an upper bound.
        input_tokens = len(text.encode('utf-8')) + 64 + 3000 * len(call_kwargs.get('images') or ())
        remaining = self.policy.external_budget_usd - self.state.external_spend_usd
        out_price = Decimal(str(option.output_per_million)) / Decimal(1_000_000)
        if out_price <= 0:
            return None
        input_cost = estimated_cost(option, input_tokens=input_tokens, output_tokens=0)
        allowance = int(((remaining - input_cost) / out_price) * Decimal('0.98'))
        if allowance < minimum or allowance >= current:
            return None
        cost = estimated_cost(option, input_tokens=input_tokens, output_tokens=allowance)
        return ProviderRoute(route.endpoint, cost), {**call_kwargs, 'max_tokens': allowance}

    def _independent_routes(self, routes: list, task: str, method: str, call_id: str) -> list:
        """The reviewer is not the author, ENFORCED for the tasks in task_policy.ENFORCED_INDEPENDENCE (#526 review
        finding 2: the A7 critic could grade a site its own model wrote). Every candidate -- configured primary, ranked
        catalog model, configured fallback -- whose endpoint name or model id served one of the task's
        require_independent_of tasks in this build is dropped with an event. None left: NoIndependentModel, before
        any attempt or reservation. Every other task is returned unchanged ('review' keeps its soft sort key)."""
        from .intelligence.task_policy import ENFORCED_INDEPENDENCE, task_class
        if task not in ENFORCED_INDEPENDENCE:
            return routes
        sources = task_class(task, cost_class=self.cost_class).require_independent_of
        names = set().union(*(self.models_by_task.get(t, set()) for t in sources))
        ids = set().union(*(self.model_ids_by_task.get(t, set()) for t in sources))
        kept = []
        for entry in routes:
            endpoint = entry[0].endpoint
            if endpoint.name in names or endpoint.model in ids:
                self._record(RouteEvent(endpoint.name, endpoint.external, False, 0,
                                        f'not contacted: it served {"/".join(sources)} in this build and {task} '
                                        'must be independent of the authors', call_id=call_id,
                                        **self._decision(entry[0], method, 'reviewer independence')))
            else:
                kept.append(entry)
        if routes and not kept:
            authors = ', '.join(sorted({entry[0].endpoint.model for entry in routes}))
            raise NoIndependentModel(f'no model independent of the code authors for {task}: every eligible route '
                                     f'({authors}) served {"/".join(sources)} in this build')
        return kept

    # Directive 2026-10-09 §10: a build's stop/live-log hook (BuildControl).
    # Runs before any provider is contacted; raising here costs nothing.
    before_call: Callable[[str], None] | None = None
    # Called after a provider attempt is written ahead (worker: flush the ledger).
    on_attempt_start: Callable[[], None] | None = None
    # A7: why the last visual_review call was served by the review route (None: it was not), for the reviewer's evidence
    last_visual_fallback: str | None = None
    class_unrestricted = False

    def _route(self, method: str, kwargs: dict, task: str = 'general', validate: Callable | None = None,
               call_id: str | None = None):
        if task == 'visual_review':
            return self._visual_review(method, kwargs, validate, call_id)
        return self._route_task(method, kwargs, task, validate, call_id)

    def _visual_review(self, method: str, kwargs: dict, validate: Callable | None, call_id: str | None):
        """A7 within the build's own limits (2026-11-25: turning OMNI_VISUAL_REVIEW_GEMINI on never costs a build a
        review it gets today). visual_review is tried first, under its own policy (task_policy: gemini-3.8-flash only,
        never a model that wrote this build's code). When THIS build cannot serve it -- its cost class excludes the
        model, every allowed model wrote the code, or the model does not fit the remaining budget -- no provider has
        been contacted for it, and the call is made exactly as with the flag off (task 'review'). The fallback and its
        reason, naming the class and its ceiling, are recorded: a RouteEvent, visual_review_fallbacks, and
        last_visual_fallback for the reviewer's own evidence. A configuration error (no screenshots, no vision
        evidence, the model not in the catalog) and a provider failure are not fallbacks: they stay loud, as before."""
        call_id = call_id or new_call_id()      # one id for the A7 try and, after a fallback, the review call
        self.last_visual_fallback = None
        try:
            return self._route_task(method, kwargs, 'visual_review', validate, call_id)
        except NoIndependentModel as exc:
            why = f'every visual_review model wrote code in this build ({exc})'
        except RouteBudgetExhausted:
            why = 'the visual_review model does not fit the remaining budget'
        except NoEligibleRoute:
            excluded = self._class_excluded_for('visual_review')
            if not excluded:
                raise
            why = 'the cost class excludes ' + ', '.join(excluded)
        why = f'{why}; {self._class_text()}; served by the review route, as with OMNI_VISUAL_REVIEW_GEMINI off'
        self.last_visual_fallback = why
        self.visual_review_fallbacks.append(why)
        self._record(RouteEvent('visual_review', False, False, 0, f'fallback: {why}'[:300], call_id=call_id,
                                call=method, reason='visual review served by the review route'))
        return self._route_task(method, kwargs, 'review', validate, call_id)

    def _class_excluded_for(self, task: str) -> list[str]:
        """The task's allowed models that this build's cost class dropped from its catalog, with their output price."""
        from .intelligence.task_policy import task_class
        allowed = set(task_class(task, cost_class=self.cost_class).allow_models)
        return [f'{name} ({m.option.model}, ${m.option.output_per_million}/M output tokens)'
                for name, m in sorted(self.class_excluded.items())
                if m.option.model in allowed or m.endpoint.model in allowed]

    def _class_text(self) -> str:
        from .pricing import M5_CLASS_MAX_OUTPUT_PER_MILLION
        if self.cost_class is None:
            return 'cost class not bound (no output ceiling applied)'
        if self.class_unrestricted:
            return f'cost class {self.cost_class.value}, unrestricted account (no output ceiling applied)'
        ceiling = M5_CLASS_MAX_OUTPUT_PER_MILLION.get(self.cost_class)
        return (f'cost class {self.cost_class.value} (output ceiling '
                + ('none' if ceiling is None else f'${ceiling}/M tokens') + ')')

    def _route_task(self, method: str, kwargs: dict, task: str = 'general', validate: Callable | None = None,
                    call_id: str | None = None):
        if task == 'visual_review' and not kwargs.get('images'):
            raise ModelGatewayError('visual_review requires actual screenshots')
        # A caller that prices this call names it; any other caller (a build) gets a fresh id per call.
        call_id = call_id or new_call_id()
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
        for rank, (route, call_kwargs, option) in enumerate(self.ranked_routes(kwargs, task)):
            why = (f'{basis} eligible catalog model for {task} (quality>={floor})' if rank == 0
                   else f'catalog escalation #{rank} after earlier route failed')
            routes.append((route, call_kwargs, why, option))
        for route in self.fallback:
            why_not = self._configured_refusal(route, task)
            if why_not:
                refused.append((route, why_not))
            else:
                routes.append((route, kwargs, 'configured fallback', None))
        for route, why_not in refused:
            self._record(RouteEvent(route.endpoint.name, route.endpoint.external, False, 0,
                                    f'not contacted: {why_not}'[:300], call_id=call_id,
                                    **self._decision(route, method, 'below the task quality floor')))
        routes = self._independent_routes(routes, task, method, call_id)
        if kwargs.get('images'):
            # 2026-11-15: a call with images goes only to a model with evidence that it reads them (vision_models).
            from .vision_models import accepts_images
            blind = [r for r in routes if not accepts_images(r[0].endpoint.model)]
            routes = [r for r in routes if accepts_images(r[0].endpoint.model)]
            for route, *_ in blind:
                self._record(RouteEvent(route.endpoint.name, route.endpoint.external, False, 0,
                                        'not contacted: no evidence this model reads images (vision_models)',
                                        call_id=call_id, **self._decision(route, method, 'images need a vision model')))
            if blind and not routes:     # an empty list here is no route at all, said by the line below, not 'no vision'
                raise NoEligibleRoute('no vision-capable model route for a call with images (eligible: '
                                      + ', '.join(r[0].endpoint.model for r in blind) + '; none in vision_models)')
        if not routes:
            detail = '; '.join(f'{r.endpoint.model}: {w}' for r, w in refused)
            raise NoEligibleRoute('no eligible model route for this request' + (f' ({detail})' if detail else ''))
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
            for retry in range(self.transient_retries + 1):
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
                    return result
                except Exception as exc:
                    last_error = exc
                    if isinstance(exc, AttemptLedgerUnavailable):
                        raise
                    if isinstance(exc, ModelPolicyViolation):
                        # A route whose worst case does not fit the remaining
                        # budget is passed over for a cheaper one that does (still
                        # authorized). Every other policy error stops the call
                        # rather than bypassing budget/zero-cost controls.
                        if 'budget exceeded' in str(exc):
                            fitted = self.fit_to_budget(route, call_kwargs, option, task)
                            if fitted is not None:
                                # Same model, smaller output allowance that fits: one attempt.
                                f_route, f_kwargs = fitted
                                try:
                                    fitted_result = self._attempt(f_route, method, f_kwargs,
                                                                  f'{why}; output allowance cut to {f_kwargs["max_tokens"]} '
                                                                  'tokens to fit the remaining budget',
                                                                  task=task, option=option, rank=rank,
                                                                  candidate_set=candidate_set, call_id=call_id)
                                    if validate is not None:
                                        # T6 (#455): the reduced answer is checked like every other answer. An unusable
                                        # one is a failure of this route (below) and the next route is tried; it was
                                        # returned unchecked.
                                        validate(fitted_result)
                                    return fitted_result
                                except Exception as fitted_exc:
                                    last_error = fitted_exc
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
                            failures.append(f'{route.endpoint.model}: does not fit the remaining budget')
                            failure_kinds.append('budget')
                            break
                        raise
                    if isinstance(exc, ModelHTTPError) and route.endpoint.external:
                        from .intelligence import states as HS
                        hs = self.health.classify(exc) if hasattr(self.health, 'classify') else None
                        if hs in (HS.CREDIT_EXHAUSTED, HS.AUTH_INVALID, HS.UNAVAILABLE) or quota_exhausted(exc) \
                                or (hs == HS.RATE_LIMITED and retry == self.transient_retries):
                            self.health.record_failure(name, exc)
                    if quota_exhausted(exc):
                        self.unavailable[name] = f'HTTP {getattr(exc, "status", "?")}: quota or key'
                        if provider_quota_depleted(exc):
                            self.depleted_routes.add(name)
                        failures.append(f'{route.endpoint.model}: {exc}')
                        failure_kinds.append(type(exc))
                        break
                    transient = isinstance(exc, ModelHTTPError) and exc.transient
                    if not transient or retry == self.transient_retries:
                        failures.append(f'{route.endpoint.model}: {exc}')
                        failure_kinds.append(type(exc))
                        break
                    # Every retry is its own recorded, budget-checked attempt.
                    hint = exc.retry_after_seconds
                    delay = self.retry_delays[min(retry, len(self.retry_delays) - 1)]
                    self.sleep(min(self.max_retry_delay, hint if hint is not None else delay))
        if budget_skips and all('remaining budget' in f or 'skipped' in f for f in failures):
            raise RouteBudgetExhausted('external model budget exceeded')
        if self.depleted_routes:
            # This is emitted only when no route served the request. A quota
            # failure in one provider does NOT prevent a valid fallback.
            raise ProviderQuotaUnavailable(self.depleted_routes)
        detail = '; '.join(failures[-4:]) if failures else str(last_error)
        error = ModelGatewayError(f'all model routes failed: {detail}')
        error.route_failures = tuple(failure_kinds)
        raise error

    def complete(self, *, system: str, user: str, temperature: float = 0.1, max_tokens: int = 4096,
                 task: str = 'general', call_id: str | None = None) -> str:
        return self._route('complete', {
            'system': system,
            'user': user,
            'temperature': temperature,
            'max_tokens': max_tokens,
        }, task, call_id=call_id)

    def complete_json(self, *, system: str, user: str, max_tokens: int = 4096, task: str = 'general',
                      validate: Callable | None = None, images: tuple = (), call_id: str | None = None,
                      schema: dict | None = None) -> dict:
        return self._route('complete_json', {
            'system': system,
            'user': user,
            'max_tokens': max_tokens,
            **({'images': tuple(images)} if images else {}),
            **({'schema': schema} if schema is not None else {}),
        }, task, validate=validate, call_id=call_id)
