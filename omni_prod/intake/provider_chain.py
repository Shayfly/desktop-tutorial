"""The intake model call as an ordered chain of providers (owner decision 2026-12-07).

    1. direct  -- Claude through our routed catalog (CONVERSATION_STATION, anthropic-claude-sonnet-5-5)
    2. venice  -- the existing Venice gateway
    3. openai  -- the OpenAI routes of the catalog: gpt-6.1-sol, then gpt-6-luna as the last leg

Root cause of the incident of 2026-12-07 (the customer saw "the agent is unavailable"): OMNI_INTAKE_PROVIDER=venice made
Venice the ONLY provider (`reservation_worker.build_gateway` returned one VeniceIntakeGateway for a Venice-shaped quote), so
Venice's 402 "insufficient credit" ended the turn. Nothing else was tried although the catalog already holds Claude and OpenAI.

The chain falls over to the next provider ONLY when the provider could not serve the call: credit, auth, 5xx/429, a timeout or
a route that is not configured. It never falls over on our own validation: an answer that is not usable JSON (the provider
answered, was paid, and a second provider would pay again), a request the provider rejects as malformed, a budget that does not
cover the call, a kill switch. Every fallover is one loud log line (provider, reason class; no key, no prompt, no answer text).
When every leg failed, IntakeProvidersExhausted is raised and the existing "agent unavailable" path answers the customer.

Money: every leg is bound to the reservation's own quote (a leg whose worst case exceeds it refuses before any contact and the
chain moves on), no leg retries, and a failed leg that may have been billed (a timeout after the prompt was sent) leaves a
ledger record without usage, so the call is metered COST_UNKNOWN and the quote stays held. No cap is raised.
"""
from __future__ import annotations

import logging
import re
from decimal import Decimal
from types import SimpleNamespace

from ..intelligence.task_policy import CONVERSATION_STATION

_LOG = logging.getLogger(__name__)

# the routed legs, by catalog endpoint name (omni_prod.model_catalog). One endpoint per leg: a routed gateway of the intake is
# bound to ONE external call (the reservation's own limit), so two models in one gateway would refuse the second on the cap.
DIRECT_ENDPOINTS = tuple(CONVERSATION_STATION)
OPENAI_SOL = ('openai-gpt-6-1-sol',)
OPENAI_LUNA = ('openai-gpt-6-luna',)
ORDER = ('direct', 'venice', 'openai', 'openai-luna')


class IntakeProvidersExhausted(RuntimeError):
    """No leg of the chain answered. The message holds each leg's reason class, never a provider's own text."""


# ------------------------------------------------------------------ classifying --

# (status -> reason class) of an HTTP answer that means "this provider could not serve the call". Every other status
# (400, 404, 413, 422 ...) is a request WE sent wrongly: a second provider would get the same request, so no fallover.
_HTTP_FALLOVER = {401: 'auth', 402: 'credit', 403: 'auth', 429: 'unavailable', 500: 'unavailable', 502: 'unavailable',
                  503: 'unavailable', 504: 'unavailable', 529: 'unavailable'}
_ROUTED_PROVIDER_SIDE = ('model request failed', 'empty model response', 'invalid model response shape',
                         'model stream', 'no eligible model route', 'no model route is configured')


def _http_reason(status, text: str = '') -> str | None:
    if status == 400 and 'credit balance' in text.lower():       # Anthropic answers an empty prepaid balance with a 400
        return 'credit'
    return _HTTP_FALLOVER.get(status)


def classify(exc: BaseException) -> str | None:
    """The reason class of a provider-side failure (the chain falls over), or None for anything else (it is raised as it is).
    An exception type nobody listed is None: an unknown bug is never swallowed as "a provider problem"."""
    from ..model_gateway import ModelGatewayError, ModelHTTPError, ModelJSONRejected, ProviderQuotaUnavailable
    from ..model_policy import ModelPolicyViolation
    from ..providers import venice as V
    from ..providers.venice_gateway import VeniceOutputInvalid
    if isinstance(exc, VeniceOutputInvalid) or isinstance(exc, ModelJSONRejected):
        return None                                           # the provider answered: our validation, never a second payment
    if isinstance(exc, V.VeniceInsufficientCredit) or isinstance(exc, ProviderQuotaUnavailable):
        return 'credit'
    if isinstance(exc, (V.VeniceAuthError, V.VeniceKeyMissing)):
        return 'auth'
    if isinstance(exc, V.VeniceUnavailable):
        return 'unavailable'
    if isinstance(exc, V.VeniceBudgetExceeded):
        return 'over_quote'                                   # refused before contact: this leg is dearer than the reservation
    if isinstance(exc, V.NoPrivateModel):                     # includes NoAllowedModel: Venice offers none of the listed models
        return 'no_model'
    if isinstance(exc, V.VeniceError):
        return None
    if isinstance(exc, ModelPolicyViolation):
        # only the budget check is a leg problem (a cheaper leg may fit); a kill switch or any other policy stops the call
        return 'over_quote' if 'budget exceeded' in str(exc) else None
    if isinstance(exc, ModelHTTPError):
        return _http_reason(exc.status, str(exc))
    if isinstance(exc, ModelGatewayError):
        # the routed gateway wraps its per-route failures in one 'all model routes failed' error
        kinds = getattr(exc, 'route_failures', ())
        if any(k is ModelJSONRejected or (isinstance(k, type) and issubclass(k, ModelJSONRejected)) for k in kinds):
            return None
        text = str(exc)
        codes = [int(c) for c in re.findall(r'HTTP (\d{3})', text)]
        reasons = [_http_reason(c, text) for c in codes]
        if any(reasons):
            return next(r for r in reasons if r)
        if codes:
            return None                                       # only requests the provider rejected as ours
        low = text.lower()
        if any(m in low for m in _ROUTED_PROVIDER_SIDE):
            return 'timeout' if 'timed out' in low or 'timeout' in low else 'unavailable'
        if kinds and all(k == 'skipped' for k in kinds):
            return 'no_route'
        return None
    return None


# ---------------------------------------------------------------------- the chain --

class IntakeProviderChain:
    """Same surface as the routed and the Venice gateway (`complete_json(...)` + `recorder.records`, each record carrying its
    call's id), so reservation_worker.meter() and ModelInterpreter use it unchanged. `recorder.records` is ONE list that holds
    every leg's records of the call: a failed leg that may have been billed is metered, never forgotten."""
    accepts_call_id = True
    provider = 'chain'

    def __init__(self, legs):
        legs = tuple(legs)
        if not legs:
            raise ValueError('an intake provider chain needs at least one leg')
        self.legs = legs
        self.recorder = SimpleNamespace(records=[])
        self.fallovers: list[dict] = []

    def __repr__(self):
        return f'IntakeProviderChain({[n for n, _ in self.legs]})'

    def _absorb(self, gateway, before: int) -> None:
        records = getattr(getattr(gateway, 'recorder', None), 'records', None)
        if isinstance(records, list):
            self.recorder.records.extend(records[before:])

    def complete_json(self, *, system: str, user: str, max_tokens: int, call_id: str, task: str = 'conversation') -> dict:
        from ..secret_redaction import redact
        if not call_id:
            raise ValueError('a provider-chain call without a call id cannot be priced per call')
        failed: list[str] = []
        for index, (name, gateway) in enumerate(self.legs):
            own = getattr(getattr(gateway, 'recorder', None), 'records', None)
            before = len(own) if isinstance(own, list) else 0
            try:
                out = gateway.complete_json(system=system, user=user, max_tokens=max_tokens, task=task, call_id=call_id)
            except Exception as exc:
                self._absorb(gateway, before)
                reason = classify(exc)
                if reason is None:
                    raise
                nxt = self.legs[index + 1][0] if index + 1 < len(self.legs) else None
                self.fallovers.append({'leg': name, 'reason': reason, 'error': type(exc).__name__, 'next': nxt})
                failed.append(f'{name}={reason}')
                _LOG.error('INTAKE_PROVIDER_FALLOVER call=%s provider=%s reason=%s error=%s next=%s detail=%s',
                           call_id, name, reason, type(exc).__name__, nxt or 'none', redact(str(exc))[:160])
                continue
            self._absorb(gateway, before)
            return out
        _LOG.error('INTAKE_PROVIDERS_EXHAUSTED call=%s legs=%s', call_id, ','.join(failed))
        raise IntakeProvidersExhausted('every intake provider failed: ' + ', '.join(failed))


# ----------------------------------------------------------------------- building --

def _routed_leg(quoted_usd: Decimal, endpoints: tuple[str, ...]):
    """A routed gateway over the named catalog entries only, bound to the reservation's quote: one external call, no retry."""
    from ..model_policy import ModelUsePolicy
    from ..model_router import RoutingPolicy
    from ..model_runtime_config import ModelRuntimeConfig
    from ..routed_gateway import RoutedModelGateway
    cfg = ModelRuntimeConfig.from_env()
    ranked = tuple(m for m in cfg.catalog if getattr(m, 'endpoint', None) is not None and m.endpoint.name in endpoints)
    policy = ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True, external_budget_usd=quoted_usd,
                            max_external_calls_per_build=1)
    return RoutedModelGateway(ranked=ranked, routing_policy=RoutingPolicy(minimum_quality=70, prefer_cost=True),
                              policy=policy, transient_retries=0)


def _venice_leg(quoted_usd: Decimal, quote: dict):
    from ..providers import venice_gateway
    cin, cout = quote['venice_ceiling_usd_per_m']
    # the list the reservation was QUOTED with; a quote without one (older) falls back to the worker's OMNI_VENICE_ALLOWED_MODELS
    return venice_gateway.VeniceIntakeGateway(quoted_usd, ceiling=(Decimal(cin), Decimal(cout)),
                                              allowed=tuple(quote.get('venice_allowed_models') or ()) or None,
                                              prefer_order=quote.get('venice_select', 'cheapest') == 'order')


def build_chain(quoted_usd: Decimal, quote: dict) -> IntakeProviderChain:
    """The chain of a Venice-shaped quote. Building contacts no provider. A leg that cannot be built on this host (no key, no
    catalog entry) is left out with a loud log; no leg at all -> IntakeProvidersExhausted, so the reservation is released
    ("no model route") and nobody is charged."""
    select = quote.get('venice_select', 'cheapest')
    if select not in ('cheapest', 'order'):              # a quote the worker does not understand is never guessed
        raise ValueError(f'unknown venice_select {select!r} in the quote')
    makers = (('direct', lambda: _routed_leg(quoted_usd, DIRECT_ENDPOINTS)),
              ('venice', lambda: _venice_leg(quoted_usd, quote)),
              ('openai', lambda: _routed_leg(quoted_usd, OPENAI_SOL)),
              ('openai-luna', lambda: _routed_leg(quoted_usd, OPENAI_LUNA)))
    legs, skipped = [], []
    for name, make in makers:
        try:
            legs.append((name, make()))
        except Exception as exc:
            skipped.append(f'{name}={type(exc).__name__}')
            _LOG.error('INTAKE_PROVIDER_LEG_UNAVAILABLE provider=%s error=%s', name, type(exc).__name__)
    if not legs:
        raise IntakeProvidersExhausted('no intake provider could be built on this host: ' + ', '.join(skipped))
    if len(legs) == 1:      # a host with one key: the leg itself, so its own errors reach the caller unwrapped (nothing to fall over to)
        _LOG.error('INTAKE_PROVIDER_CHAIN_DEGRADED only=%s skipped=%s', legs[0][0], ','.join(skipped))
        return legs[0][1]
    return IntakeProviderChain(legs)
