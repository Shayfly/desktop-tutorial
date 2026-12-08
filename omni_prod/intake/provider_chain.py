"""The intake model call as an ordered chain of providers (owner decision 2026-12-07).

    1. direct  -- Claude through our routed catalog (CONVERSATION_STATION, anthropic-claude-sonnet-5-5)
    2. venice  -- the existing Venice gateway
    3. openai  -- the OpenAI routes of the catalog: gpt-6.1-sol, then gpt-6-luna as the last leg

Root cause of the incident of 2026-12-07 (the customer saw "the agent is unavailable"): OMNI_INTAKE_PROVIDER=venice made
Venice the ONLY provider (`reservation_worker.build_gateway` returned one VeniceIntakeGateway for a Venice-shaped quote), so
Venice's 402 "insufficient credit" ended the turn. Nothing else was tried although the catalog already holds Claude and OpenAI.

The chain falls over to the next provider ONLY when the provider could not serve the call, read from the status the TRANSPORT
saw (never from the body text): a refusal (401, 402, 403, 429, and Anthropic's empty-balance 400 as the routed gateway signals it), a 5xx, a timeout or network
failure, or a leg that was never contacted (not configured, dearer than the quote, no time left). It never falls over once a
2xx answer arrived: an empty answer, a wrong shape, a stream error after 200, a content-filter or policy refusal, or an answer
that is not usable JSON are ours to reject, the provider was paid, and a second provider would pay again. A request the provider
rejects as malformed (400, 422), a kill switch and any exception nobody listed are raised as they are.

Every fallover is one loud log line: call id, provider, reason class, error class, the next provider and a redacted 160-character
detail of the provider's own error; no key, no prompt, no answer text. When every leg failed, IntakeProvidersExhausted is raised
(its message holds reason classes only) and the existing "agent unavailable" path answers the customer.

Time (the reservation is claimed with a 90 s lease and its RQ job has a 120 s timeout; neither is changed): the whole chain has
one deadline, CHAIN_DEADLINE_SECONDS from the build of the chain (which is just after the claim). Each request's socket
timeout is min(its normal timeout, time left - LEG_MARGIN_SECONDS), and a leg is skipped, loudly, when less than MIN_LEG_SECONDS
is left, so the call always ends inside the lease and its reply is never lost to a stale claim.

Money: every leg is bound to the reservation's own quote and one call, and no leg retries. A leg that failed WITHOUT being billed
(a refusal, or never contacted) leaves no ledger record, so it is metered as no spend, as the Venice fix of 2026-11-19 does. A leg
that may have been billed (a timeout or a 5xx after the request was sent) leaves a record without usage: the call is metered
COST_UNKNOWN and the quote stays held. Before every leg its worst case plus the worst cases of the earlier possibly-billed legs
must fit in the quote, or the leg is skipped with a log line: total spend across the chain never exceeds the quote. No cap is
raised.
"""
from __future__ import annotations

import logging
import threading
import time
import urllib.error
import urllib.request as request
from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal
from types import SimpleNamespace
from typing import Callable

from ..intelligence.task_policy import CONVERSATION_STATION

_LOG = logging.getLogger(__name__)

# the routed legs, by catalog endpoint name (omni_prod.model_catalog). One endpoint per leg: a routed gateway of the intake is
# bound to ONE external call (the reservation's own limit), so two models in one gateway would refuse the second on the cap.
DIRECT_ENDPOINTS = tuple(CONVERSATION_STATION)
OPENAI_SOL = ('openai-gpt-6-1-sol',)
OPENAI_LUNA = ('openai-gpt-6-luna',)
ORDER = ('direct', 'venice', 'openai', 'openai-luna')

# Seconds. The reservation lease is 90 s (execute_reservation) and the RQ job timeout 120 s; the chain ends well inside the lease.
CHAIN_DEADLINE_SECONDS = 75.0
LEG_MARGIN_SECONDS = 5.0          # kept back from every request's socket timeout, for the meter and the settlement
MIN_LEG_SECONDS = 10.0            # a leg with less than this left is skipped, not started
_Q = Decimal('0.00000001')


class IntakeProvidersExhausted(RuntimeError):
    """No leg of the chain answered. The message holds each leg's reason class, never a provider's own text."""


class LegNotConfigured(RuntimeError):
    """This host cannot run this leg (no key, no catalog entry). The only build error that leaves a leg out."""


# ------------------------------------------------------------------ classifying --

# status -> reason class of an HTTP answer that means "this provider could not serve the call". Every other status
# (400, 404, 413, 422 ...) is a request WE sent wrongly: a second provider would get the same request, so no fallover.
_REFUSED = {401: 'auth', 402: 'credit', 403: 'auth', 429: 'unavailable'}      # not billed: nothing was processed
_SERVER = {500: 'unavailable', 502: 'unavailable', 503: 'unavailable', 504: 'unavailable', 529: 'unavailable'}   # may be billed


class Observation:
    """What the transport of ONE leg saw during one call. The decision to fall over is read from here: the status the
    provider's HTTP answer carried, never a scan of its body text."""

    def __init__(self, deadline: 'Deadline'):
        self.deadline = deadline
        self.reset()

    def reset(self) -> None:
        self.statuses: list[int] = []        # status of every completion request that got an HTTP answer
        self.failures: list[str] = []        # 'timeout' | 'network': a completion request that got none
        self.sent = False                    # a completion request left this host

    @property
    def answered(self) -> bool:
        return any(200 <= s < 300 for s in self.statuses)

    def clamp(self, normal) -> float:
        """The request's socket timeout: its own, or what is left of the chain's time, whichever is shorter."""
        left = self.deadline.left() - LEG_MARGIN_SECONDS
        if left <= 0:
            raise TimeoutError('the intake provider chain has no time left')
        return min(float(normal), left) if normal else left

    def urlopen(self, req, timeout=None):
        """`urlopen` of a routed leg's gateway."""
        t = self.clamp(timeout)
        self.sent = True
        try:
            resp = request.urlopen(req, timeout=t)
        except urllib.error.HTTPError as exc:
            self.statuses.append(int(exc.code))
            raise
        except OSError:                       # URLError, socket timeouts, resets
            self.failures.append('timeout')
            raise
        self.statuses.append(int(getattr(resp, 'status', None) or 200))
        return _BoundedResponse(resp, self)

    def wrap_transport(self, inner: Callable) -> Callable:
        """The transport of a Venice leg: (method, url, headers, body, timeout) -> (status, body). The call runs in a helper thread
        that is waited for until the chain's deadline: a socket timeout alone is an idle timeout, which a body that trickles in
        never trips."""
        def transport(method, url, headers, body, timeout):
            t = self.clamp(timeout)
            post = method == 'POST'
            self.sent = self.sent or post
            box: dict = {}

            def run():
                try:
                    box['ok'] = inner(method, url, headers, body, t)
                except BaseException as exc:                      # carried to the caller's thread
                    box['err'] = exc
            worker = threading.Thread(target=run, daemon=True)
            worker.start()
            worker.join(max(self.deadline.left(), 0.0))
            if worker.is_alive():
                if post:
                    self.failures.append('timeout')
                raise TimeoutError('the intake provider chain deadline passed while the provider was answering')
            if 'err' in box:
                if post:
                    self.failures.append('timeout')
                raise box['err']
            status, payload = box['ok']
            if post:
                self.statuses.append(int(status))
            return status, payload
        return transport


class _BoundedResponse:
    """A provider response whose reads end at the chain's deadline (N1, N2). The socket timeout the clamp sets is an IDLE timeout:
    a body that trickles in a byte at a time (or a stream of events that never ends) passes it for ever. Every read and every line
    first checks the deadline and cuts the socket's timeout to what is left, so the request ends by the wall clock."""

    def __init__(self, resp, obs: 'Observation'):
        self._r, self._obs = resp, obs

    def __getattr__(self, name):               # status, headers, fp (the stream reader finds the socket through it) ...
        return getattr(self._r, name)

    def __enter__(self):
        self._r.__enter__()
        return self

    def __exit__(self, *exc):
        return self._r.__exit__(*exc)

    def _bound(self) -> None:
        left = self._obs.deadline.left()
        if left <= 0:
            self._obs.failures.append('timeout')
            raise TimeoutError('the intake provider chain deadline passed while the provider was answering')
        sock = getattr(getattr(getattr(self._r, 'fp', None), 'raw', None), '_sock', None)
        if sock is not None:
            current = sock.gettimeout()
            sock.settimeout(left if current is None else min(current, left))

    def read(self, amt=None):
        if amt is not None:
            self._bound()
            return self._r.read(amt)
        if not hasattr(self._r, 'read1'):        # a test's in-memory body: nothing can trickle
            self._bound()
            return self._r.read()
        chunks = []
        while True:
            self._bound()
            chunk = self._r.read1(65536)
            if not chunk:
                return b''.join(chunks)
            chunks.append(chunk)

    def readline(self, *args):
        self._bound()
        return self._r.readline(*args)


def decide(exc: BaseException, obs: Observation) -> tuple[str | None, bool]:
    """(reason, may_be_billed). reason None: not a provider-side failure, the error is raised as it is (the second tuple item
    is then True: whatever the leg recorded is metered). A reason: the chain may fall over; may_be_billed False means the leg
    cost nothing (a refusal, or never contacted), so its ledger records are dropped and it counts nothing against the quote."""
    from ..model_gateway import ModelGatewayError, ModelJSONRejected, ProviderQuotaUnavailable
    from ..model_policy import ModelPolicyViolation
    from ..providers import venice as V
    from ..providers.venice_gateway import VeniceOutputInvalid
    if obs.answered or isinstance(exc, (VeniceOutputInvalid, ModelJSONRejected)):
        return None, True                      # a 2xx answer arrived: the provider was paid, the rejection is ours
    if obs.statuses:                           # an HTTP error answer, read from the transport's status
        status = obs.statuses[-1]
        if status in _REFUSED:
            return _REFUSED[status], False
        # Anthropic answers an empty prepaid balance with a 400: the routed gateway itself recognises it (provider_quota_depleted)
        # and raises ProviderQuotaUnavailable; the chain reads that signal, never the body text
        if status == 400 and isinstance(exc, ProviderQuotaUnavailable):
            return 'credit', False
        if status in _SERVER:
            return _SERVER[status], True
        return None, True                      # 400, 404, 422 ...: our request
    if obs.failures:                           # sent, nothing came back: it may have been processed
        return 'timeout', True
    # nothing was sent: the leg never contacted its provider
    if isinstance(exc, V.VeniceBudgetExceeded) or (isinstance(exc, ModelPolicyViolation) and 'budget exceeded' in str(exc)):
        return 'over_quote', False
    if isinstance(exc, V.NoPrivateModel):      # includes NoAllowedModel: Venice offers none of the listed models
        return 'no_model', False
    if isinstance(exc, (V.VeniceKeyMissing, V.VeniceAuthError)):
        return 'auth', False
    if isinstance(exc, (V.VeniceInsufficientCredit, ProviderQuotaUnavailable)):
        return 'credit', False
    if isinstance(exc, V.VeniceUnavailable):
        return 'unavailable', False
    if isinstance(exc, ModelGatewayError):
        kinds = getattr(exc, 'route_failures', ())
        text = str(exc).lower()
        if 'no eligible model route' in text or 'no model route is configured' in text or (kinds and all(k == 'skipped' for k in kinds)):
            return 'no_route', False
    return None, True


def classify(exc: BaseException) -> str | None:
    """The reason class of an exception when nothing but the exception is known (no transport observation): used by tests of the
    table; the chain itself decides with `decide`."""
    return decide(exc, Observation(Deadline(CHAIN_DEADLINE_SECONDS)))[0]


class Deadline:
    def __init__(self, seconds: float, clock: Callable[[], float] = time.monotonic):
        self._clock, self._end = clock, clock() + float(seconds)

    def left(self) -> float:
        return self._end - self._clock()


# ---------------------------------------------------------------------- the chain --

@dataclass
class Leg:
    name: str
    gateway: object
    obs: Observation
    worst: Callable[[str, str, int], Decimal]      # worst-case USD of this leg for a call (the gateway's own bound)


def _ceil(x: Decimal) -> Decimal:
    return x.quantize(_Q, rounding=ROUND_CEILING)


class IntakeProviderChain:
    """Same surface as the routed and the Venice gateway (`complete_json(...)` + `recorder.records`, each record carrying its
    call's id), so reservation_worker.meter() and ModelInterpreter use it unchanged. `recorder.records` is ONE list that holds
    the records of every leg that may have been billed; a leg that cost nothing leaves none."""
    accepts_call_id = True
    provider = 'chain'

    def __init__(self, legs, *, quoted_usd: Decimal, deadline: Deadline | None = None):
        legs = tuple(legs)
        if not legs:
            raise ValueError('an intake provider chain needs at least one leg')
        self.legs = tuple((leg.name, leg.gateway) for leg in legs)
        self._legs = legs
        self.quoted_usd = Decimal(str(quoted_usd))
        self.deadline = deadline or Deadline(CHAIN_DEADLINE_SECONDS)
        self.recorder = SimpleNamespace(records=[])
        self.fallovers: list[dict] = []
        self.skipped: list[dict] = []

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
        at_risk = Decimal('0')                 # worst case of the earlier legs that may have been billed
        for index, leg in enumerate(self._legs):
            nxt = self._legs[index + 1].name if index + 1 < len(self._legs) else None
            worst = leg.worst(system, user, int(max_tokens))
            skip = None
            if self.deadline.left() - LEG_MARGIN_SECONDS < MIN_LEG_SECONDS:
                skip = 'deadline'
            elif worst + at_risk > self.quoted_usd:
                skip = 'over_quote'
            if skip:
                self.skipped.append({'leg': leg.name, 'reason': skip})
                failed.append(f'{leg.name}={skip}')
                _LOG.error('INTAKE_PROVIDER_LEG_SKIPPED call=%s provider=%s reason=%s time_left_s=%.1f worst_usd=%s at_risk_usd=%s '
                           'quote_usd=%s', call_id, leg.name, skip, self.deadline.left(), worst, at_risk, self.quoted_usd)
                continue
            gateway, obs = leg.gateway, leg.obs
            obs.reset()
            own = getattr(getattr(gateway, 'recorder', None), 'records', None)
            before = len(own) if isinstance(own, list) else 0
            try:
                out = gateway.complete_json(system=system, user=user, max_tokens=max_tokens, task=task, call_id=call_id)
            except Exception as exc:
                reason, billed = decide(exc, obs)
                if reason is None or billed:
                    self._absorb(gateway, before)
                if reason is None:
                    raise
                if billed:
                    at_risk += worst
                self.fallovers.append({'leg': leg.name, 'reason': reason, 'error': type(exc).__name__, 'next': nxt,
                                       'billed_possible': billed})
                failed.append(f'{leg.name}={reason}')
                _LOG.error('INTAKE_PROVIDER_FALLOVER call=%s provider=%s reason=%s error=%s next=%s billed_possible=%s detail=%s',
                           call_id, leg.name, reason, type(exc).__name__, nxt or 'none', billed, redact(str(exc))[:160])
                continue
            self._absorb(gateway, before)
            return out
        _LOG.error('INTAKE_PROVIDERS_EXHAUSTED call=%s legs=%s', call_id, ','.join(failed))
        raise IntakeProvidersExhausted('every intake provider failed: ' + ', '.join(failed))


# ----------------------------------------------------------------------- building --

def _routed_leg(quoted_usd: Decimal, endpoints: tuple[str, ...], deadline: Deadline) -> Leg:
    """A routed gateway over the named catalog entry only, bound to the reservation's quote: one external call, no retry."""
    from ..model_catalog import floored_output_tokens
    from ..model_gateway import OpenAICompatibleGateway
    from ..model_policy import ModelUsePolicy
    from ..model_router import RoutingPolicy
    from ..model_runtime_config import ModelRuntimeConfig
    from ..routed_gateway import RoutedModelGateway
    cfg = ModelRuntimeConfig.from_env()
    ranked = tuple(m for m in cfg.catalog if getattr(m, 'endpoint', None) is not None and m.endpoint.name in endpoints)
    if not ranked:
        raise LegNotConfigured(f'no catalog entry with a key for {endpoints}')
    obs = Observation(deadline)
    policy = ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True, external_budget_usd=quoted_usd,
                            max_external_calls_per_build=1)
    try:
        gateway = RoutedModelGateway(ranked=ranked, routing_policy=RoutingPolicy(minimum_quality=70, prefer_cost=True),
                                     policy=policy, transient_retries=0,
                                     gateway_factory=lambda endpoint: OpenAICompatibleGateway(endpoint, urlopen=obs.urlopen))
    except ValueError as exc:
        if 'no model route is configured' in str(exc):
            raise LegNotConfigured(str(exc)) from exc
        raise
    model = ranked[0]

    def worst(system: str, user: str, max_tokens: int) -> Decimal:
        n_in = len(f'{system}{user}'.encode('utf-8')) + 64          # == RoutedModelGateway.ranked_routes, as budget.quote
        n_out = floored_output_tokens(max_tokens, model.min_output_tokens, model.max_output_tokens)
        return _ceil((Decimal(n_in) * model.option.input_per_million + Decimal(n_out) * model.option.output_per_million)
                     / Decimal(1_000_000))
    return Leg(endpoints[0], gateway, obs, worst)


def _venice_leg(quoted_usd: Decimal, quote: dict, deadline: Deadline) -> Leg:
    from ..providers import venice_gateway
    from ..providers.venice import NoAllowedModel, VeniceKeyMissing
    cin, cout = (Decimal(x) for x in quote['venice_ceiling_usd_per_m'])
    obs = Observation(deadline)
    try:
        # the list the reservation was QUOTED with; a quote without one (older) falls back to the worker's OMNI_VENICE_ALLOWED_MODELS
        gateway = venice_gateway.VeniceIntakeGateway(quoted_usd, ceiling=(cin, cout),
                                                     allowed=tuple(quote.get('venice_allowed_models') or ()) or None,
                                                     prefer_order=quote.get('venice_select', 'cheapest') == 'order')
    except (VeniceKeyMissing, NoAllowedModel) as exc:
        raise LegNotConfigured(type(exc).__name__) from exc
    gateway.client.transport = obs.wrap_transport(gateway.client.transport)

    def worst(system: str, user: str, max_tokens: int) -> Decimal:
        n_in = len(f'{system}{user}'.encode('utf-8')) + 64
        return _ceil((Decimal(n_in) * cin + Decimal(max_tokens) * cout) / Decimal(1_000_000))
    return Leg('venice', gateway, obs, worst)


def build_chain(quoted_usd: Decimal, quote: dict):
    """The chain of a Venice-shaped quote. Building contacts no provider. A leg this host cannot run (no key, no catalog entry:
    LegNotConfigured) is left out with a loud log; any other error raises, as it did before the chain. No leg at all ->
    IntakeProvidersExhausted, so the reservation is released ("no model route") and nobody is charged."""
    select = quote.get('venice_select', 'cheapest')
    if select not in ('cheapest', 'order'):              # a quote the worker does not understand is never guessed
        raise ValueError(f'unknown venice_select {select!r} in the quote')
    deadline = Deadline(CHAIN_DEADLINE_SECONDS)
    makers = (('direct', lambda: _routed_leg(quoted_usd, DIRECT_ENDPOINTS, deadline)),
              ('venice', lambda: _venice_leg(quoted_usd, quote, deadline)),
              ('openai', lambda: _routed_leg(quoted_usd, OPENAI_SOL, deadline)),
              ('openai-luna', lambda: _routed_leg(quoted_usd, OPENAI_LUNA, deadline)))
    legs, skipped = [], []
    for name, make in makers:
        try:
            leg = make()
        except LegNotConfigured as exc:
            skipped.append(f'{name}={exc}')
            _LOG.error('INTAKE_PROVIDER_LEG_UNAVAILABLE provider=%s reason=%s', name, str(exc)[:120])
            continue
        leg.name = name
        legs.append(leg)
    if not legs:
        raise IntakeProvidersExhausted('no intake provider could be built on this host: ' + ', '.join(skipped))
    if len(legs) == 1:      # a host with one key: the leg itself, so its own errors reach the caller unwrapped (nothing to fall over to)
        _LOG.error('INTAKE_PROVIDER_CHAIN_DEGRADED only=%s skipped=%s', legs[0].name, ','.join(skipped))
        return legs[0].gateway
    return IntakeProviderChain(legs, quoted_usd=quoted_usd, deadline=deadline)
